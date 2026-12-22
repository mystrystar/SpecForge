from __future__ import annotations

import io
from pathlib import Path
from typing import cast

import openpyxl
import pytest
from conftest import make_pdf, make_zip
from openpyxl import Workbook

from app import guardrails
from app.config import FILENAME, ROOT
from app.guardrails import (
    atomic_save_and_verify_workbook,
    collect_pdfs_from_dir,
    safe_extract_pdfs,
    sanitize_excel_text,
    validate_min_max_pair,
    validate_numeric_field,
    verify_provenance,
)
from app.ingest import ingest
from app.models import Row
from app.schema import COLUMNS, PANES, SHEETS


@pytest.mark.parametrize(
    "name",
    [
        "../bad.pdf",
        r"..\bad.pdf",
        "/tmp/bad.pdf",
        r"C:\bad.pdf",
        "child/../../bad.pdf",
        "../ignore.txt",
        "con.pdf",
    ],
)
def test_zip_slip(tmp_path: Path, name: str, sample: bytes) -> None:
    src = tmp_path / "source.zip"
    src.write_bytes(make_zip({name: sample}))
    with pytest.raises(ValueError):
        safe_extract_pdfs(src, tmp_path / "extract", [])
    assert not (tmp_path / "bad.pdf").exists()


def test_zip_bomb(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    src = tmp_path / "source.zip"
    src.write_bytes(make_zip({"a.pdf": b"%PDF-" + b"0" * 300000}))
    with pytest.raises(ValueError, match="compression ratio"):
        safe_extract_pdfs(src, tmp_path / "extract", [])
    monkeypatch.setattr(guardrails, "MAX_TOTAL_EXTRACT_BYTES", 1000)
    src.write_bytes(make_zip({"a.pdf": b"%PDF-" + b"a" * 600, "b.pdf": b"%PDF-" + b"b" * 600}))
    with pytest.raises(ValueError, match="total"):
        safe_extract_pdfs(src, tmp_path / "extract", [])
    assert not (tmp_path / "extract").exists()


def test_folder_magic_and_dedupe(tmp_path: Path, sample: bytes) -> None:
    nested = tmp_path / "sub"
    nested.mkdir()
    (nested / "ALPHA.PDF").write_bytes(sample)
    (tmp_path / "z.pdf").write_bytes(sample)
    (tmp_path / "bad.pdf").write_bytes(b"not a pdf")
    (tmp_path / "note.txt").write_text("skip")
    issues: list[Row] = []
    assert collect_pdfs_from_dir(tmp_path, issues) == [nested / "ALPHA.PDF"]
    assert {r["issue"] for r in issues} == {
        "Invalid PDF magic bytes",
        "Skipped non-PDF file",
        "Duplicate PDF content",
    }


def test_bounds_and_inversion() -> None:
    issues: list[Row] = []
    assert validate_numeric_field("memory_gb", 999999, "x", "f", 1, issues) is None
    assert validate_numeric_field("temp_min_c", 0, "x", "f", 1, issues) == 0
    row: Row = {"temp_min_c": 52, "temp_max_c": 1}
    validate_min_max_pair(row, "temp_min_c", "temp_max_c", issues)
    assert all(v is None for v in row.values())
    assert len(issues) == 2


@pytest.mark.parametrize("raw", ["  =1+1", "+1", "@SUM(A1)", "-1", "\t=1", "\x00=1"])
def test_excel_sanitization(raw: str) -> None:
    assert str(sanitize_excel_text(raw)).startswith("'")
    assert sanitize_excel_text(-7) == -7


def test_citation_checks() -> None:
    products: list[Row] = [
        {
            "product_id": "q",
            "datasheet_file": "q.pdf",
            "agent_search_summary": "abc",
            "memory_gb": None,
        }
    ]
    source: Row = dict(
        product_id="q",
        field="product_id",
        value="q",
        source_file="q.pdf",
        page=1,
        extraction_method="metadata",
        source_text_or_explanation="id",
    )
    assert verify_provenance(products, [source]) == ["q.datasheet_file", "q.agent_search_summary"]
    for field in (
        "page",
        "value",
        "source_file",
        "extraction_method",
        "source_text_or_explanation",
    ):
        assert "q.product_id" in verify_provenance(products, [{**source, field: None}])


def test_atomic_failure(tmp_path: Path) -> None:
    path = tmp_path / FILENAME
    path.write_bytes(b"previous")
    with pytest.raises(RuntimeError):
        atomic_save_and_verify_workbook(Workbook(), path)
    assert path.read_bytes() == b"previous"
    assert list(tmp_path.iterdir()) == [path]
    with pytest.raises(ValueError, match="read-only"):
        atomic_save_and_verify_workbook(Workbook(), ROOT / FILENAME)
    with pytest.raises(ValueError, match="read-only"):
        atomic_save_and_verify_workbook(Workbook(), ROOT / "other-reference.xlsx")


def test_changed_pdf(tmp_path: Path) -> None:
    f = tmp_path / "test.pdf"
    f.write_bytes(
        make_pdf(
            "New Widget",
            "Vendor: New Corp",
            "Memory: 29 GB",
            "Input Voltage: 33-11 V",
            "Operating Temperature: -90 to 30 C",
        )
    )
    catalog = ingest([f], tmp_path / FILENAME)
    product = catalog.products[0]
    assert product["memory_gb"] == 29
    assert product["temp_min_c"] is None
    assert product["input_voltage_min_v"] is product["input_voltage_max_v"] is None
    assert len(catalog.issues) == 2


def test_roundtrip(tmp_path: Path, sample: bytes) -> None:
    f = tmp_path / "example.pdf"
    f.write_bytes(sample)
    output = tmp_path / FILENAME
    catalog = ingest([f], output)
    p = catalog.products[0]
    assert p["memory_gb"] == 13 and p["tensor_cores"] == 0 and p["poe"] is None
    assert p["temp_min_c"] == -16 and p["temp_max_c"] == 47
    assert p["ai_tops_max"] == 59 and p["ai_tops_default"] == 32
    assert len(catalog.modes) == 2
    assert not verify_provenance(catalog.products, catalog.sources)
    assert len(catalog.sources) == sum(v is not None for v in p.values())
    book = openpyxl.load_workbook(io.BytesIO(output.read_bytes()))
    assert tuple(book.sheetnames) == SHEETS
    for name, headers in COLUMNS.items():
        sheet = book[name]
        assert tuple(c.value for c in sheet[1]) == headers
        assert sheet.freeze_panes == PANES[name] and sheet.auto_filter.ref == sheet.dimensions
        assert sheet["A1"].fill.fgColor.rgb.endswith("1B365D")
        assert all(c.data_type != "f" for row in sheet for c in row)
    assert len(book["Products"].conditional_formatting) == 1
    row = cast(Row, dict(zip(COLUMNS["Products"], list(book["Products"].values)[1], strict=True)))
    assert row["notes"] == "'=SUM(1,2)"
    assert row["poe"] is None
    archive = tmp_path / "input.zip"
    archive.write_bytes(make_zip({"nested/example.pdf": sample}))
    second = ingest([archive], output)
    assert second == catalog
    repeated = openpyxl.load_workbook(io.BytesIO(output.read_bytes()))
    for name in SHEETS:
        assert list(book[name].values) == list(repeated[name].values)


def test_unruled_and_mode_matrix(tmp_path: Path) -> None:
    from app.models import Page
    from app.parser import parse_pdf

    f = tmp_path / "matrix.pdf"
    f.write_bytes(make_pdf("Matrix"))
    page = Page(
        number=1,
        text="Matrix\nInput voltage 9-22 V\nRAM 10 GB\nWeight: 1.2 kg",
        tables=[
            [
                ["Attribute", "Base mode", "Turbo mode"],
                ["TOPS", "33", "57"],
                ["Power Envelope", "5-15 W", "7-23 W"],
            ]
        ],
    )
    p, sources, _, modes = parse_pdf(f, [page], [])
    assert p["input_voltage_min_v"] == 9 and p["weight_g"] == 1200 and p["memory_gb"] == 10
    assert p["ai_tops_max"] == 57 and p["ai_tops_peak_mode"] == "Turbo"
    assert p["reported_envelope_max_w"] == 23 and p["module_power_max_w"] is None
    assert modes[0]["power_envelope_min_W"] == 5 and len(modes) == 2
    assert not verify_provenance([p], sources)


def test_supplied_folder_is_repeatable(tmp_path: Path) -> None:
    inputs = ROOT / "datasheets"
    if not inputs.is_dir():
        pytest.skip("No local datasheet folder")
    pdfs = sorted(inputs.glob("*.pdf"))
    original = ingest([inputs], tmp_path / FILENAME)
    saved = openpyxl.load_workbook(io.BytesIO((tmp_path / FILENAME).read_bytes()))
    assert len(original.products) == len(pdfs)
    archive = tmp_path / "sample.zip"
    archive.write_bytes(make_zip({f"batch/{p.name}": p.read_bytes() for p in reversed(pdfs)}))
    repeated = ingest([archive], tmp_path / FILENAME)
    assert original == repeated
    other = openpyxl.load_workbook(io.BytesIO((tmp_path / FILENAME).read_bytes()))
    assert all(list(saved[s].values) == list(other[s].values) for s in SHEETS)
