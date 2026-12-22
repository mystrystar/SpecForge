from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Sequence
from typing import cast

import pandas as pd
from openpyxl import Workbook
from openpyxl.chart import BarChart, Reference
from openpyxl.formatting.rule import Rule
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.styles.differential import DifferentialStyle
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet

from .guardrails import sanitize_excel_text
from .models import Catalog, Cell, Row
from .schema import (
    BENCHMARK,
    COLUMNS,
    COUNTS,
    DEFINITIONS,
    DEMO,
    PANES,
    PRIORITY_ONE,
    RULES,
    START,
    UNITS,
    WIDTHS,
)

NAVY = "1B365D"
WHITE = "FFFFFF"
EDGE = Side(style="thin", color="D0D7DE")
GRID = Border(left=EDGE, right=EDGE, top=EDGE, bottom=EDGE)
CENTER = Alignment(horizontal="center", vertical="center", wrap_text=True)
WRAP = Alignment(vertical="top", wrap_text=True)


def font(size: int = 10, color: str = "1F2328", bold: bool = False) -> Font:
    return Font(name="Calibri", size=size, color=color, bold=bold)


def fill(color: str) -> PatternFill:
    return PatternFill("solid", fgColor=color)


def field_guide(products: list[Row]) -> Iterable[Sequence[Cell]]:
    for field in COLUMNS["Products"]:
        unit = UNITS.get(field)
        kind = "integer" if field in COUNTS else "number" if unit else "text"
        priority = (
            "P1"
            if field in PRIORITY_ONE
            else "P3"
            if field.endswith(
                (
                    "details",
                    "note",
                    "notes",
                    "summary",
                    "description",
                    "features",
                    "programs",
                    "listings",
                )
            )
            else "P2"
        )
        role = (
            "Identity"
            if field in COLUMNS["Products"][:13]
            else ("Measurement" if unit else "Context" if priority == "P3" else "Specification")
        )
        usage = {
            "P1": "Check before selection",
            "P2": "Compare stated constraints",
            "P3": "Read alongside primary evidence",
        }[priority]
        label = field
        definition = DEFINITIONS.get(field, label.replace("_", " ").capitalize())
        yield (
            field,
            priority,
            role,
            kind,
            unit,
            definition,
            usage,
            sum(p.get(field) is not None for p in products),
        )


def frames(catalog: Catalog) -> dict[str, pd.DataFrame]:
    def frame(name: str, rows: Iterable[Sequence[Cell]]) -> pd.DataFrame:
        return pd.DataFrame(list(rows), columns=list(COLUMNS[name]), dtype=object)

    result = {
        "START.HERE": frame("START.HERE", START),
        "Field_Guide": frame("Field_Guide", field_guide(catalog.products)),
        "Selection_Rules": frame("Selection_Rules", ((i, *r) for i, r in enumerate(RULES, 1))),
        "Market_Benchmark": frame(
            "Market_Benchmark",
            (
                (
                    p["product_name"],
                    BENCHMARK[0],
                    p["product_description"],
                    BENCHMARK[1],
                    None,
                    None,
                )
                for p in catalog.products
                if p["product_description"]
            ),
        ),
        "Demo_Checks": frame(
            "Demo_Checks",
            (
                (
                    f"T-{i:02d}",
                    intent,
                    q,
                    expected,
                    ", ".join(
                        str(p["product_id"]) for p in catalog.products if p[field] is not None
                    ),
                    "Sources / " + field,
                )
                for i, (intent, q, expected, field) in enumerate(DEMO, 1)
            ),
        ),
    }
    for name, records in (
        ("Products", catalog.products),
        ("Mode_Specs", catalog.modes),
        ("Sources", catalog.sources),
        ("Documents", catalog.documents),
        ("Data_Quality", catalog.issues),
    ):
        result[name] = frame(name, ([r.get(h) for h in COLUMNS[name]] for r in records))
    return result


def widths(sheet: Worksheet) -> None:
    for index, width in enumerate(WIDTHS[sheet.title], 1):
        sheet.column_dimensions[get_column_letter(index)].width = width


def table(sheet: Worksheet, df: pd.DataFrame) -> None:
    widths(sheet)
    sheet.freeze_panes = PANES[sheet.title]
    sheet.append(list(df.columns))
    regular = font()
    strong = font(bold=True)
    band = fill("EEF2F6")
    for cell in sheet[1]:
        cell.font = font(11, WHITE, True)
        cell.fill = fill(NAVY)
        cell.alignment = CENTER
        cell.border = GRID
    for i, row in enumerate(df.itertuples(index=False, name=None), 2):
        for j, value in enumerate(row, 1):
            cell = sheet.cell(i, j)
            cell.value = sanitize_excel_text(value)
            if isinstance(cell.value, str):
                cell.data_type = "s"
            cell.font = strong if j == 1 else regular
            cell.border = GRID
            if i % 2 == 0:
                cell.fill = band
            if isinstance(value, str) and j > 1:
                cell.alignment = WRAP
    sheet.auto_filter.ref = sheet.dimensions
    if sheet.title == "Products":
        for status, fg, bg in (("Active", "137333", "E6F4EA"), ("EOL", "C5221F", "FCE8E6")):
            sheet.conditional_formatting.add(
                f"P2:P{sheet.max_row}",
                Rule(
                    type="cellIs",
                    operator="equal",
                    formula=[f'"{status}"'],
                    dxf=DifferentialStyle(fill=fill(bg), font=font(10, fg, True)),
                ),
            )


def dashboard(sheet: Worksheet, catalog: Catalog, guide: pd.DataFrame) -> None:
    widths(sheet)
    sheet.sheet_view.showGridLines = False
    sheet.merge_cells("A1:H1")
    sheet.row_dimensions[1].height = 36
    title = sheet["A1"]
    title.value = "Industrial Edge AI Agent Catalog — Master (v3)"
    title.font = font(16, WHITE, True)
    title.fill = fill(NAVY)
    title.alignment = Alignment(horizontal="left", vertical="center", indent=1)
    statuses = Counter(p["lifecycle_status"] for p in catalog.products)
    metrics: list[tuple[int, int, str, str | int]] = [
        (1, 2, "Total Products", len(catalog.products)),
        (3, 4, "Verified Source Rows", len(catalog.sources)),
        (5, 5, "Mode_Specs Rows", len(catalog.modes)),
        (6, 7, "Active / EOL Products", f"{statuses['Active']} Active / {statuses['EOL']} EOL"),
        (8, 8, "Demo Checks", len(DEMO)),
    ]
    for start, end, label, value in metrics:
        for i, content in ((3, label), (4, value)):
            if start < end:
                sheet.merge_cells(start_row=i, end_row=i, start_column=start, end_column=end)
            metric = sheet.cell(i, start, content)
            metric.font = font(9, "57606A", True) if i == 3 else font(15, NAVY, True)
            metric.fill = fill("F4F6F9")
            metric.alignment = CENTER
            sheet.row_dimensions[i].height = 30
    for address, heading in (
        ("A6", "Catalog Breakdown by Category"),
        ("E6", "Field_Guide Ingestion Priorities"),
    ):
        sheet[address] = heading
        sheet[address].font = font(12, NAVY, True)
    categories = Counter(str(p["category"] or "Unspecified") for p in catalog.products)
    priorities = Counter(guide["ingestion_priority"])
    for col, labels, counts, heading, axis in (
        (1, ("Category", "Count", "Share %"), categories, "Products by Category", "Count"),
        (5, ("Priority", "Fields"), priorities, "Field_Guide Columns by Priority", "Fields"),
    ):
        for j, header in enumerate(labels, col):
            cell = sheet.cell(8, j, header)
            cell.fill = fill("3B5B84")
            cell.font = font(11, WHITE, True)
            cell.alignment = CENTER
        for i, (item, count) in enumerate(sorted(counts.items()), 9):
            sheet.cell(i, col, sanitize_excel_text(item))
            sheet.cell(i, col + 1, count)
            if col == 1:
                sheet.cell(i, 3, count / len(catalog.products)).number_format = "0.0%"
            for j in range(col, col + len(labels)):
                sheet.cell(i, j).border = GRID
                sheet.cell(i, j).font = font(bold=j == 5)
        chart = BarChart()
        chart.title = heading
        chart.y_axis.title = axis
        chart.width, chart.height = 14, 8.5
        chart.add_data(
            Reference(sheet, min_col=col + 1, min_row=8, max_row=8 + len(counts)),
            titles_from_data=True,
        )
        chart.set_categories(Reference(sheet, min_col=col, min_row=9, max_row=8 + len(counts)))
        sheet.add_chart(chart, f"{get_column_letter(col)}{max(13, 10 + len(categories))}")


def build_workbook(catalog: Catalog) -> Workbook:
    data = frames(catalog)
    wb = Workbook()
    main = cast(Worksheet, wb.active)
    main.title = "Dashboard"
    dashboard(main, catalog, data["Field_Guide"])
    for name in COLUMNS:
        table(wb.create_sheet(name), data[name])
    return wb
