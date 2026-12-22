"""Shared pipeline for the CLI and upload jobs."""

from __future__ import annotations

import argparse
import logging
import tempfile
from collections.abc import Sequence
from pathlib import Path

from .config import FILENAME, ROOT, configure_logging, settings
from .guardrails import (
    atomic_save_and_verify_workbook,
    collect_files,
    collect_pdfs_from_dir,
    issue,
    safe_extract_pdfs,
    validate_pdf_readable,
    verify_provenance,
)
from .models import Catalog, Row
from .parser import parse_pdf
from .workbook import build_workbook

logger = logging.getLogger(__name__)


def collect(inputs: Sequence[Path], temp: Path, issues: list[Row]) -> list[Path]:
    if len(inputs) == 1:
        if inputs[0].is_dir():
            return collect_pdfs_from_dir(inputs[0], issues)
        if inputs[0].suffix.casefold() == ".zip":
            return safe_extract_pdfs(inputs[0], temp, issues)
    if not inputs or any(p.suffix.casefold() != ".pdf" for p in inputs):
        raise ValueError("Provide one directory, one ZIP, or one or more PDFs.")
    return collect_files(inputs, issues)


def ingest(inputs: Sequence[Path], output_path: Path) -> Catalog:
    products: list[Row] = []
    sources: list[Row] = []
    modes: list[Row] = []
    documents: list[Row] = []
    issues: list[Row] = []
    remaining = settings.max_pages
    with tempfile.TemporaryDirectory(prefix="specforge-input-") as temp:
        for path in collect(inputs, Path(temp), issues):
            pages = validate_pdf_readable(path, issues, remaining)
            remaining -= len(pages)
            if not pages:
                continue
            if not any(p.text.strip() for p in pages):
                issue(issues, "Image-only document", path.name, "Skipped file.", "High")
                continue
            product, citations, docs, rows = parse_pdf(path, pages, issues)
            products.append(product)
            sources.extend(citations)
            documents.extend(docs)
            modes.extend(rows)
    if not products:
        raise ValueError("No readable PDFs with selectable text were found.")
    catalog = Catalog(
        products=products, sources=sources, documents=documents, modes=modes, issues=issues
    )
    if missing := verify_provenance(products, sources):
        raise RuntimeError(f"Missing provenance for {missing[0]}")
    atomic_save_and_verify_workbook(build_workbook(catalog), output_path)
    logger.info(
        "event=catalog_verified products=%d modes=%d sources=%d issues=%d",
        len(products),
        len(modes),
        len(sources),
        len(issues),
    )
    return catalog


def main() -> int:
    configure_logging()
    parser = argparse.ArgumentParser(description="Build a verified SpecForge catalog.")
    parser.add_argument("inputs", nargs="+", type=Path, help="PDF files, one ZIP or one directory")
    args = parser.parse_args()
    output = ROOT / "output" / FILENAME
    try:
        ingest(args.inputs, output)
    except (ValueError, RuntimeError, OSError) as exc:
        logger.error("event=ingest_failed detail=%s", exc)
        return 1
    logger.info("event=published path=%s", output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
