from __future__ import annotations

import asyncio
import logging
import shutil
import tempfile
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from .config import FILENAME, MIB, ROOT, configure_logging, settings
from .guardrails import MAX_TOTAL_EXTRACT_BYTES, check_size, validate_name
from .ingest import ingest
from .models import JobResult

logger = logging.getLogger(__name__)
JOBS = tempfile.TemporaryDirectory(prefix="specforge-jobs-")
JOB_ROOT = Path(JOBS.name)
TTL = settings.job_ttl_minutes * 60
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def purge_expired() -> None:
    for book in JOB_ROOT.glob(f"*/{FILENAME}"):
        try:
            if time.time() - book.stat().st_mtime >= TTL:
                shutil.rmtree(book.parent)
        except OSError:
            logger.warning("event=cleanup_deferred")


async def janitor() -> None:
    while True:
        await asyncio.sleep(60)
        await run_in_threadpool(purge_expired)


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    configure_logging()
    task = asyncio.create_task(janitor())
    try:
        yield
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


class UploadLimit:
    """Bound multipart bodies before spooling, including chunked requests."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app
        self.active = 0

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["method"] != "POST":
            await self.app(scope, receive, send)
            return
        if self.active >= settings.max_concurrent_jobs:
            await JSONResponse({"detail": "Server busy. Retry shortly."}, 503)(scope, receive, send)
            return
        remaining = MAX_TOTAL_EXTRACT_BYTES + MIB

        async def limited_receive() -> Message:
            nonlocal remaining
            message = await receive()
            remaining -= len(message.get("body", b""))
            if remaining < 0:
                raise HTTPException(413, "Upload exceeds batch limit.")
            return message

        self.active += 1
        try:
            await self.app(scope, limited_receive, send)
        finally:
            self.active -= 1


app = FastAPI(title="SpecForge", lifespan=lifespan)
app.add_middleware(UploadLimit)


@app.get("/api/health")
def health() -> dict[str, str | int]:
    return {
        "status": "ok",
        "max_pdf_mb": settings.max_pdf_mb,
        "max_batch_mb": settings.max_batch_mb,
        "max_files": settings.max_files,
    }


def build_job(files: list[UploadFile]) -> JobResult:
    if not files or len(files) > settings.max_files:
        raise ValueError("Invalid number of files.")
    names = [validate_name(f.filename or "") for f in files]
    zip_only = len(names) == 1 and names[0].casefold().endswith(".zip")
    if not zip_only and not all(name.casefold().endswith(".pdf") for name in names):
        raise ValueError("Upload PDF files or one ZIP archive.")
    job_id = str(uuid4())
    folder = JOB_ROOT / job_id
    folder.mkdir()
    try:
        with tempfile.TemporaryDirectory(dir=folder) as tmp:
            paths = []
            total = 0
            for i, (name, upload) in enumerate(zip(names, files, strict=True)):
                size = upload.size
                if size is None or size > MAX_TOTAL_EXTRACT_BYTES:
                    raise ValueError("Invalid upload size.")
                if not zip_only:
                    total = check_size(size, total)
                path = Path(tmp) / str(i) / name
                path.parent.mkdir()
                with path.open("xb") as dest:
                    shutil.copyfileobj(upload.file, dest, length=65536)
                paths.append(path)
            catalog = ingest(paths, folder / FILENAME)
        return JobResult(
            job_id=job_id,
            download_url=f"/api/download/{job_id}",
            filename=FILENAME,
            products=catalog.products,
            issues=catalog.issues,
            source_count=len(catalog.sources),
            mode_count=len(catalog.modes),
            page_count=sum(int(p["datasheet_pages"] or 0) for p in catalog.products),
            expires_in_minutes=settings.job_ttl_minutes,
        )
    except Exception:
        shutil.rmtree(folder, ignore_errors=True)
        raise


@app.post("/api/ingest")
def create_catalog(files: Annotated[list[UploadFile], File()]) -> JobResult:
    try:
        return build_job(files)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except (RuntimeError, OSError) as exc:
        logger.exception("event=publish_failed")
        raise HTTPException(500, "Workbook verification or storage failed.") from exc


@app.get("/api/download/{job_id}")
def download(job_id: UUID) -> FileResponse:
    book = JOB_ROOT / str(job_id) / FILENAME
    if not book.is_file() or time.time() - book.stat().st_mtime >= TTL:
        raise HTTPException(404, "Download missing or expired. Run the upload again.")
    return FileResponse(
        book, media_type=XLSX, filename=FILENAME, headers={"Cache-Control": "private, no-store"}
    )


dist = ROOT / "frontend" / "dist"
if (dist / "index.html").is_file():
    app.mount("/", StaticFiles(directory=dist, html=True), name="frontend")
