from __future__ import annotations

import io
import zipfile

import pytest
from reportlab.pdfgen.canvas import Canvas


def make_pdf(*lines: str) -> bytes:
    buffer = io.BytesIO()
    canvas = Canvas(buffer, invariant=1)
    for index, line in enumerate(lines):
        canvas.drawString(24, 770 - index * 20, line)
    canvas.save()
    return buffer.getvalue()


def make_zip(entries: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, body in entries.items():
            archive.writestr(name, body)
    return buffer.getvalue()


@pytest.fixture
def sample() -> bytes:
    return make_pdf(
        "Test Widget",
        "Vendor: Demo Corp",
        "RAM: 13 GB",
        "Power Input: 6-12 V",
        "Max AI performance (TOPS): 32 TOPS",
        "Max AI performance, Boost mode (TOPS): 59 TOPS",
        "Operating Temperature: -16 to +47 C",
        "Tensor Cores: 0",
        "Notes: =SUM(1,2)",
    )
