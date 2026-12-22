from __future__ import annotations

import io
import os
import time
from collections.abc import AsyncIterator
from pathlib import Path
from uuid import uuid4

import openpyxl
import pytest
from conftest import make_pdf, make_zip
from httpx import ASGITransport, AsyncClient

from app import main
from app.config import FILENAME

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture
async def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[AsyncClient]:
    monkeypatch.setattr(main, "JOB_ROOT", tmp_path)
    async with AsyncClient(transport=ASGITransport(app=main.app), base_url="http://test") as client:
        yield client


async def test_api(client: AsyncClient, tmp_path: Path, sample: bytes) -> None:
    assert (await client.get("/api/health")).json()["status"] == "ok"
    files = [
        ("files", ("example.pdf", sample, "application/pdf")),
        ("files", ("other.pdf", make_pdf("Second", "RAM: 7 GB"), "application/pdf")),
    ]
    res = await client.post("/api/ingest", files=files)
    assert res.status_code == 200, res.text
    job = res.json()
    assert job["filename"] == FILENAME
    assert len(job["products"]) == 2
    assert job["products"][1]["memory_gb"] == 7
    result = await client.get(job["download_url"])
    assert result.status_code == 200
    assert result.headers["content-disposition"] == f'attachment; filename="{job["filename"]}"'
    assert openpyxl.load_workbook(io.BytesIO(result.content))["Products"].max_row == 3
    archive = make_zip({"folder/in.pdf": sample, "copy.pdf": sample})
    second = (await client.post("/api/ingest", files={"files": ("example.zip", archive)})).json()
    assert second["job_id"] != job["job_id"]
    assert len(second["products"]) == 1 and second["issues"]
    folder = tmp_path / job["job_id"]
    assert list(folder.iterdir()) == [folder / FILENAME]
    old = time.time() - main.TTL - 1
    os.utime(folder / FILENAME, (old, old))
    assert (await client.get(job["download_url"])).status_code == 404
    main.purge_expired()
    assert not folder.exists()
    assert (await client.get(second["download_url"])).status_code == 200


async def test_rejections(client: AsyncClient, tmp_path: Path, sample: bytes) -> None:
    assert (await client.get("/api/download/invalid")).status_code == 422
    assert (await client.get(f"/api/download/{uuid4()}")).status_code == 404
    assert (await client.post("/api/ingest")).status_code == 422
    for filename, data in (
        ("bad.txt", sample),
        ("bad.pdf", b"bad"),
        ("bad.pdf", b"%PDF-bad"),
        ("bad.zip", b"bad"),
        ("x.zip", make_zip({"../x.pdf": sample})),
    ):
        result = await client.post("/api/ingest", files={"files": (filename, data)})
        assert result.status_code == 400
    assert not list(tmp_path.iterdir())
