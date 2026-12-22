"""
guardrails.py
Deterministic input, parsing, value, and output guardrails for SpecForge.
Supports both local PDF folders (e.g. datasheets/) and .zip archives.
"""

from __future__ import annotations

import hashlib
import os
import re
import stat
import tempfile
import zipfile
import zlib
from collections.abc import Sequence
from pathlib import Path, PureWindowsPath
from typing import cast

import openpyxl
import pdfplumber
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE

from .config import MIB, ROOT, settings
from .models import Cell, Page, Row
from .schema import COLUMNS, SHEETS

MAX_SINGLE_FILE_BYTES = settings.max_pdf_mb * MIB
MAX_TOTAL_EXTRACT_BYTES = settings.max_batch_mb * MIB
MIN_TEXT_CHARS_PER_PAGE = 50
REQUIRED_SHEETS = list(SHEETS)

NUMERIC_BOUNDS: dict[str, tuple[float, float]] = {
    "memory_gb": (0.1, 2048.0),
    "ai_tops_max": (0.1, 100000.0),
    "memory_bandwidth_max_gbs": (0.01, 100000.0),
    "reported_envelope_min_w": (0.5, 5000),
    "reported_envelope_max_w": (0.5, 5000),
    "storage_gb": (0, 10000000),
    "poe_budget_w": (0, 5000),
    "ethernet_max_gbps": (0.001, 100000),
    "module_ttp_max_c": (-60, 200),
    "module_junction_max_c": (-60, 250),
    "fp16_tflops": (0, 100000),
    "fp32_tflops_max": (0, 100000),
    "module_power_max_default_w": (0.5, 1000),
    "price_usd": (0, 100000000),
    "fp4_tflops": (0.1, 100000.0),
    "module_power_min_w": (0.5, 1000.0),
    "module_power_max_w": (0.5, 1000.0),
    "system_max_power_w": (0.5, 5000.0),
    "input_voltage_min_v": (0.5, 500.0),
    "input_voltage_max_v": (0.5, 500.0),
    "temp_min_c": (-60.0, 150.0),
    "temp_max_c": (-60.0, 150.0),
    "weight_g": (1.0, 100000.0),
    "length_mm": (5.0, 2000.0),
    "width_mm": (5.0, 2000.0),
    "height_mm": (1.0, 2000.0),
}


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _validate_pdf_file(
    pdf_path: Path,
    seen_hashes: dict[str, str],
    dq_log: list[Row],
) -> bool:
    """Validate magic bytes and SHA-256 uniqueness for a single PDF on disk."""
    with pdf_path.open("rb") as f:
        header = f.read(5)
    if header != b"%PDF-":
        dq_log.append(
            {
                "issue_id": f"ING-{len(dq_log) + 1:03d}",
                "product_ids": "N/A",
                "issue": "Invalid PDF magic bytes",
                "risk": "High",
                "original_issue": pdf_path.name,
                "catalog_action": "Quarantined; not ingested.",
                "remaining_action": "Replace with valid PDF datasheet.",
            }
        )
        return False

    file_hash = sha256_file(pdf_path)
    if file_hash in seen_hashes:
        dq_log.append(
            {
                "issue_id": f"ING-{len(dq_log) + 1:03d}",
                "product_ids": "N/A",
                "issue": "Duplicate PDF content",
                "risk": "Medium",
                "original_issue": f"{pdf_path.name} duplicates {seen_hashes[file_hash]}",
                "catalog_action": "Skipped duplicate to avoid duplicate SKU row.",
                "remaining_action": "Verify input files.",
            }
        )
        return False

    seen_hashes[file_hash] = pdf_path.name
    return True


def issue(
    log: list[Row],
    title: str,
    detail: str,
    action: str,
    risk: str = "Medium",
    pid: str | None = None,
    follow_up: str = "Review the source PDF.",
) -> None:
    log.append(
        dict(
            issue_id=f"DQ-{len(log) + 1:03d}",
            product_ids=pid,
            issue=title,
            risk=risk,
            original_issue=detail,
            catalog_action=action,
            remaining_action=follow_up,
        )
    )


def validate_name(name: str) -> str:
    """Accept only portable leaf names, including on Windows."""
    if (
        not name
        or len(name) > 240
        or name.endswith((" ", "."))
        or re.search(r'[\\/:*?"<>|\x00-\x1f]', name)
        or re.fullmatch(r"(?i)(con|prn|aux|nul|com[1-9]|lpt[1-9]) *(\..*)?", name)
    ):
        raise ValueError("Unsafe or unsupported filename")
    return name


def check_size(size: int, total: int) -> int:
    if size > MAX_SINGLE_FILE_BYTES:
        raise ValueError(f"PDF exceeds max single file size ({settings.max_pdf_mb} MiB).")
    if size + total > MAX_TOTAL_EXTRACT_BYTES:
        raise ValueError(f"Batch exceeds max total size ({settings.max_batch_mb} MiB).")
    return total + size


def collect_files(paths: Sequence[Path], dq_log: list[Row]) -> list[Path]:
    seen: dict[str, str] = {}
    names: set[str] = set()
    valid: list[Path] = []
    total = 0
    count = 0
    for item in sorted(paths, key=lambda p: (p.name.casefold(), str(p))):
        if item.is_symlink() or not item.is_file():
            raise ValueError(f"Expected a regular file: {item.name}")
        if item.suffix.lower() != ".pdf":
            issue(dq_log, "Skipped non-PDF file", item.name, "Ignored during scan.", "Low")
            continue
        count += 1
        if count > settings.max_files:
            raise ValueError("Too many input files.")
        total = check_size(item.stat().st_size, total)
        if _validate_pdf_file(item, seen, dq_log):
            key = item.name.casefold()
            if key in names:
                raise ValueError("Different PDFs must have distinct filenames.")
            names.add(key)
            valid.append(item)
    if not valid:
        raise ValueError("No valid PDFs found. Check PDF magic bytes and file types.")
    return valid


def collect_pdfs_from_dir(input_dir: Path, dq_log: list[Row]) -> list[Path]:
    if not input_dir.is_dir():
        raise ValueError("Input directory does not exist.")
    files = [
        p
        for p in input_dir.rglob("*")
        if p.is_file()
        and not p.is_symlink()
        and not any(part.startswith(".") for part in p.relative_to(input_dir).parts)
    ]
    return collect_files(files, dq_log)


def safe_extract_pdfs(zip_path: Path, dest_dir: Path, dq_log: list[Row]) -> list[Path]:
    """Preflight all paths and sizes before writing to isolated numbered directories."""
    if not zip_path.is_file() or not zipfile.is_zipfile(zip_path):
        raise ValueError("Input is not a valid ZIP archive.")
    if zip_path.stat().st_size > MAX_TOTAL_EXTRACT_BYTES:
        raise ValueError("ZIP archive too large.")
    paths: list[Path] = []
    try:
        with zipfile.ZipFile(zip_path) as archive:
            entries = archive.infolist()
            if len(entries) > settings.max_files * 4:
                raise ValueError("Too many archive entries.")
            accepted: list[tuple[zipfile.ZipInfo, str]] = []
            total = 0
            for entry in sorted(entries, key=lambda e: e.filename.casefold()):
                path = PureWindowsPath(entry.filename)
                if (
                    path.anchor
                    or ".." in path.parts
                    or ":" in entry.filename
                    or stat.S_ISLNK(entry.external_attr >> 16)
                    or (entry.orig_filename != entry.filename and "\x00" in entry.orig_filename)
                ):
                    raise ValueError("Unsafe archive path (zip-slip).")
                if entry.is_dir():
                    continue
                total = check_size(entry.file_size, total)
                if entry.file_size > settings.max_zip_ratio * max(entry.compress_size, 1):
                    raise ValueError("Suspicious ZIP compression ratio.")
                if any(x.startswith(".") or x == "__MACOSX" for x in path.parts):
                    continue
                if path.suffix.lower() != ".pdf":
                    issue(
                        dq_log, "Skipped non-PDF file", path.name, "Skipped archive entry.", "Low"
                    )
                    continue
                if entry.flag_bits & 1:
                    raise ValueError("Encrypted archives are unsupported.")
                accepted.append((entry, validate_name(path.name)))
            if len(accepted) > settings.max_files:
                raise ValueError("Too many PDFs in ZIP.")
            for index, (entry, name) in enumerate(accepted):
                folder = dest_dir / str(index)
                folder.mkdir(parents=True, exist_ok=False)
                target = folder / name
                written = 0
                with archive.open(entry) as src, target.open("xb") as dst:
                    while block := src.read(65536):
                        written += len(block)
                        if written > entry.file_size:
                            raise ValueError("Unexpected ZIP entry size.")
                        dst.write(block)
                if written != entry.file_size:
                    raise ValueError("Truncated ZIP entry.")
                paths.append(target)
    except (zipfile.BadZipFile, NotImplementedError, EOFError, zlib.error) as exc:
        raise ValueError("Damaged or unsupported ZIP archive.") from exc
    return collect_files(paths, dq_log)


def validate_pdf_readable(
    pdf_path: Path, dq_log: list[Row], remaining: int | None = None
) -> list[Page]:
    pages: list[Page] = []
    limit = settings.max_pages if remaining is None else remaining
    try:
        with pdfplumber.open(pdf_path) as pdf:
            if len(pdf.pages) > limit:
                raise OverflowError
            for index, page in enumerate(pdf.pages, 1):
                text = page.extract_text() or ""
                if len(text.strip()) < MIN_TEXT_CHARS_PER_PAGE:
                    issue(
                        dq_log,
                        "Low/no selectable text on PDF page",
                        f"{pdf_path.name} p.{index}",
                        "Flagged for manual review.",
                        "High",
                        follow_up="Provide searchable text or run OCR offline.",
                    )
                pages.append(Page(number=index, text=text, tables=page.extract_tables()))
                page.close()
    except OverflowError as exc:
        raise ValueError("Batch exceeds the configured page limit.") from exc
    except Exception:
        issue(
            dq_log,
            "Unreadable or encrypted PDF",
            pdf_path.name,
            "Skipped file.",
            "High",
            follow_up="Decrypt or repair the PDF.",
        )
        return []
    return pages


def sanitize_excel_text(value: Cell) -> Cell:
    if not isinstance(value, str):
        return value
    clean = ILLEGAL_CHARACTERS_RE.sub("", value).replace("\ufffe", "").replace("\uffff", "")
    if clean.lstrip().lstrip("\ufeff").lstrip().startswith(("=", "+", "-", "@")):
        clean = "'" + clean
    if len(clean) > 32767:
        raise ValueError("A field exceeds Excel's text limit.")
    return clean or None


def validate_numeric_field(
    field: str,
    value: float | int | None,
    product_id: str,
    source_file: str,
    page: int,
    dq_log: list[Row],
) -> float | int | None:
    """Enforce realistic numeric bounds; keep None on out-of-range values."""
    if value is None:
        return None
    if field in NUMERIC_BOUNDS:
        lo, hi = NUMERIC_BOUNDS[field]
        if not (lo <= float(value) <= hi):
            dq_log.append(
                {
                    "issue_id": f"VAL-{len(dq_log) + 1:03d}",
                    "product_ids": product_id,
                    "issue": f"Out-of-range numeric value for {field}",
                    "risk": "High",
                    "original_issue": f"{field}={value} from {source_file} p.{page}",
                    "catalog_action": "Left cell blank (None) to avoid corrupting filters.",
                    "remaining_action": "Inspect datasheet regex match.",
                }
            )
            return None
    return value


def validate_min_max_pair(
    product_row: Row,
    min_col: str,
    max_col: str,
    dq_log: list[Row],
) -> None:
    """Ensure min <= max for range columns (voltage, temperature, power)."""
    lo = product_row.get(min_col)
    hi = product_row.get(max_col)
    if lo is not None and hi is not None and float(lo) > float(hi):
        dq_log.append(
            {
                "issue_id": f"VAL-{len(dq_log) + 1:03d}",
                "product_ids": product_row.get("product_id", "UNKNOWN"),
                "issue": f"Inverted range: {min_col} > {max_col}",
                "risk": "High",
                "original_issue": f"{min_col}={lo}, {max_col}={hi}",
                "catalog_action": "Cleared both values to prevent bad filter results.",
                "remaining_action": "Verify regex order on source datasheet.",
            }
        )
        product_row[min_col] = None
        product_row[max_col] = None


def verify_provenance(products_rows: list[Row], sources_rows: list[Row]) -> list[str]:
    """Require exact values and complete evidence, including derived fields and IDs."""
    cited = {
        (s.get("product_id"), s.get("field"), s.get("value"), s.get("source_file"))
        for s in sources_rows
        if isinstance(s.get("page"), int)
        and int(s.get("page") or 0) > 0
        and all(
            str(s.get(k) or "").strip()
            for k in ("source_file", "extraction_method", "source_text_or_explanation")
        )
    }
    return [
        f"{p['product_id']}.{k}"
        for p in products_rows
        for k, v in p.items()
        if v is not None
        and v != ""
        and (p["product_id"], k, v, p.get("datasheet_file")) not in cited
    ]


def atomic_save_and_verify_workbook(wb: openpyxl.Workbook, output_path: Path) -> None:
    # Root references stay read-only even when the configured output name changes.
    if output_path.resolve().parent == ROOT:
        raise ValueError("The reference workbook is read-only.")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(suffix=".xlsx", dir=output_path.parent)
    os.close(fd)
    tmp_path = Path(tmp_name)
    try:
        wb.save(tmp_path)
        check = openpyxl.load_workbook(tmp_path)
        try:
            if tuple(check.sheetnames) != SHEETS:
                raise RuntimeError("Workbook sheet order mismatch.")
            records: dict[str, list[Row]] = {}
            for name, headers in COLUMNS.items():
                rows = check[name].iter_rows(values_only=True)
                if next(rows) != headers or check[name].max_row != wb[name].max_row:
                    raise RuntimeError(f"Workbook layout mismatch in {name}.")
                if name in ("Products", "Sources"):
                    records[name] = [
                        dict(zip(headers, cast(tuple[Cell, ...], row), strict=True)) for row in rows
                    ]
            if not records["Products"] or verify_provenance(
                records["Products"], records["Sources"]
            ):
                raise RuntimeError("Saved workbook has missing citations.")
        finally:
            check.close()
        os.replace(tmp_path, output_path)
    finally:
        tmp_path.unlink(missing_ok=True)
