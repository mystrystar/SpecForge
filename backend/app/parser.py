"""Normalize table cells and labelled lines, retaining evidence through every derivation."""

from __future__ import annotations

import re
from collections.abc import Iterator
from pathlib import Path

from .guardrails import issue, sha256_file, validate_min_max_pair, validate_numeric_field
from .models import Fact, Page, Row
from .schema import (
    ALIASES,
    COLUMNS,
    COUNTS,
    MODE_COLUMNS,
    MODE_PATTERN,
    NUMBER,
    RANGE_PATTERN,
    RANGES,
    UNITS,
)


def clean(value: str | None) -> str:
    return " ".join((value or "").replace("−", "-").split())


def key(value: str) -> str:
    return re.sub(r"[\W_]+", "", value.casefold())


LABELS = {
    key(label): field
    for field in (*COLUMNS["Products"], *ALIASES)
    for label in [field, *ALIASES.get(field, "").split("|")]
    if label
}
UNKNOWN = {"", "unknown", "n/a", "not specified", "-", "—", "–", "na", "none specified", "tbd"}
BASE = "Base"


def label_info(label: str) -> tuple[str | None, str]:
    mode = BASE
    if match := re.search(MODE_PATTERN, label):
        mode = match[1].title()
        label = label[: match.start()] + " " + label[match.end() :]
    if key(label) in LABELS:
        return LABELS[key(label)], mode
    label = re.sub(r"\s*\((?:mm|°?c|gb|w|v|g)\)$", "", label, flags=re.I)
    return LABELS.get(key(label)), mode


def text_pair(line: str) -> tuple[str, str] | None:
    if match := re.fullmatch(r"([^:=|]{1,80}?)\s*[:=|]\s*(.+)", line):
        return match[1], match[2]
    # Also handle borderless text such as "Input voltage 9-24 V".
    match = re.fullmatch(r"(.{1,60}?)\s+([+-]?\d[\d.,\s°a-zA-Z/+–—~×-]{0,60})", line)
    if match:
        field, _ = label_info(match[1])
        if field in UNITS or field in RANGES or field in COUNTS or field == "dimensions":
            return match[1], match[2]
    return None


def table_pairs(page: Page) -> Iterator[tuple[str, str, str]]:
    for table in page.tables:
        if not table:
            continue
        headers = [clean(c) for c in table[0]]
        # A mode matrix has a label column and explicitly named mode columns.
        matrix = len(headers) > 2 and all(
            re.fullmatch(r"(?i)(?:base|default|\w[\w -]* mode)", h) for h in headers[1:]
        )
        for i, row in enumerate(table):
            cells = [clean(c) for c in row]
            if len(cells) < 2:
                continue
            evidence = " | ".join(cells)
            if matrix:
                if i:
                    for header, value in zip(headers[1:], cells[1:], strict=False):
                        mode = re.sub(r"(?i)\s+mode$", "", header)
                        if mode.casefold() == "default":
                            mode = BASE
                        yield cells[0] + ", " + mode + " mode", value, header + " | " + evidence
            else:
                yield cells[-2], cells[-1], evidence


def attributes(page: Page) -> Iterator[tuple[str, str, Fact]]:
    found: set[tuple[str, str]] = set()
    for label, value, evidence in table_pairs(page):
        field, mode = label_info(label)
        if field and value.casefold() not in UNKNOWN:
            found.add((field, mode))
            yield (
                field,
                mode,
                Fact(value=value, page=page.number, method="table", evidence=evidence),
            )
    for line in page.text.splitlines():
        pair = text_pair(clean(line))
        if pair:
            field, mode = label_info(pair[0])
            value = clean(pair[1])
            if field and (field, mode) not in found and value.casefold() not in UNKNOWN:
                yield (
                    field,
                    mode,
                    Fact(value=value, page=page.number, method="regex", evidence=line),
                )


def derived(source: Fact, value: str | int | float, reason: str) -> Fact:
    return Fact(
        value=value, page=source.page, method="derived", evidence=f"{reason}. {source.evidence}"
    )


def number(raw: str) -> int | float:
    n = float(raw.replace(",", ""))
    return int(n) if n.is_integer() else n


def numeric(field: str, raw: str) -> int | float | None:
    unit = UNITS.get(field)
    match = re.fullmatch(rf"(?i)(?:up to\s+|gen\s*|\$)?({NUMBER})\s*([a-z°/$]*)", raw)
    if not match:
        return None
    value = number(match[1])
    suffix = match[2].casefold()
    if field in COUNTS:
        return value if isinstance(value, int) and 0 <= value <= 10000000 and not suffix else None
    if not suffix or (unit and unit.casefold() == suffix):
        return value
    if (unit, suffix) in {("GB", "tb"), ("g", "kg")}:
        return value * 1000
    if (unit, suffix) in {("GB", "mb"), ("TFLOPS", "gflops"), ("W", "mw")}:
        return value / 1000
    if (unit, suffix) in {("Gb/s", "gbe"), ("Gb/s", "gbps"), ("V", "vdc"), ("°C", "c")}:
        return value
    return None


def parse_value(field: str, fact: Fact) -> dict[str, Fact]:
    raw = str(fact.value)
    if field in RANGES:
        lo, hi = RANGES[field]
        m = re.fullmatch(RANGE_PATTERN, raw)
        allowed = {"°C": {"°c", "c"}, "W": {"w"}, "V": {"v", "vdc"}}[UNITS[lo]]
        if m and all(not u or u.strip().casefold() in allowed for u in (m[2], m[4])):
            return {
                lo: fact.model_copy(update={"value": number(m[1])}),
                hi: fact.model_copy(update={"value": number(m[3])}),
            }
        single = numeric(hi, raw)
        if single is not None and (field == "voltage" or raw.lower().startswith("up to")):
            result = {hi: fact.model_copy(update={"value": single})}
            if field == "voltage" and not raw.lower().startswith("up to"):
                result[lo] = result[hi]
            return result
        return {}
    if field == "dimensions":
        m = re.fullmatch(rf"(?i)({NUMBER})\s*[x×]\s*({NUMBER})(?:\s*[x×]\s*({NUMBER}))?\s*mm", raw)
        if not m:
            return {}
        return {
            axis: fact.model_copy(update={"value": number(val)})
            for axis, val in zip(("length_mm", "width_mm", "height_mm"), m.groups(), strict=True)
            if val
        }
    if field in UNITS or field in COUNTS:
        val = numeric(field, raw)
        return {} if val is None else {field: fact.model_copy(update={"value": val})}
    if field == "jetpack_version" and "sdk support" in fact.evidence.lower():
        if not (m := re.search(r"(?i)jetpack\s*([\d.]+)", raw)):
            return {}
        return {field: fact.model_copy(update={"value": m[1]})}
    return {field: fact}


def intro(pages: list[Page]) -> Iterator[tuple[str, str, Fact]]:
    page = next(p for p in pages if p.text.strip())
    lines = [clean(line) for line in page.text.splitlines() if clean(line)]
    if not lines:
        return
    title = lines[0]
    if (
        not text_pair(title)
        and not re.search(r"[:=|]", title)
        and key(title)
        not in {
            "datasheet",
            "specifications",
            "technicalspecifications",
            "spectypeattributevalue",
        }
    ):
        yield (
            "product_name",
            BASE,
            Fact(value=title, page=page.number, method="regex", evidence=f"First heading: {title}"),
        )
    desc = []
    for line in lines[1:]:
        if re.match(r"(?i)^(?:technical )?specifications?\b|^spec type\b|^page \d", line) or (
            (pair := text_pair(line)) and label_info(pair[0])[0]
        ):
            break
        desc.append(line)
    text = " ".join(desc)
    if not text or len(text) > 4096:
        return
    origin = Fact(page=page.number, method="regex", value=text, evidence=text)
    yield "product_description", BASE, origin
    patterns = {
        "part_number": r"\bP/N\s+([\w.-]+)",
        "cpu_model": r"\b\d+-core\s+((?:Cortex|Neoverse|Carmel|Xeon|Ryzen)[\w-]*)",
        "ai_tops_basis": r"\b((?:INT|FP)\d+\s+TOPS(?:\s+\((?:sparse|dense)\))?)",
        "fp4_basis": r"\b(FP4\s+TFLOPS(?:\s+\((?:sparse|dense)\))?)",
        "price_usd": rf"\$({NUMBER})",
        "lifecycle_end_year": r"lifecycle\s*\(?(?:until|through)\s+(\d{4})",
        "pcie_max_gen": r"\bPCIe\s+Gen\s*(\d+)",
        "memory_ecc": r"\b(with(?:out)? ECC)\b",
        "discrete_gpu_support": r"\b((?:no )?dGPU support)\b",
        "functional_safety": r"\b((?:optional )?functional safety|safety MCU)\b",
        "bmc": r"\b(BMC)\b",
        "poe_availability": r"\b(PoE opt(?:ional)?)\b",
        "poe_direction": r"\bPoE\s+(PSE|PD)\b",
        "hdmi_details": r"\b(HDMI\s+\d+\.\d+)",
        "serial_details": r"\b(RS-?\d+(?:/\d+)+)",
        "camera_interface_details": (
            r"\b(\d+x\s+[\d-]+lane\s+MIPI\s+CSI-\d+|\d+\s+GMSL\d*\s+[\w-]+)"
        ),
        "usb_details": r"\b(\d+x\s+USB\s+Type-\w(?:\s*\+\s*OTG\s+Type-\w)?)",
        "safety_qualification": r"\b((?:optional|integrated)\s+functional safety)\b",
        "can_details": r"\b(CAN FD)\b",
        "wifi_details": r"\b(Wi-Fi\s+[\w-]+)",
        "storage_details": r"\b([\d.]+\s*GB\s+(?:NVMe|eMMC|SSD))",
        "module_network_links": r"\b(\d+\s*x\s*\d+\s*GbE)",
        "network_details": r"\b((?:dual\s+)?\d+Gb/s\s+[\w-]+)",
        "compatibility_note": r"((?:a separate SKU from|pin-compatible|compatible with)\b[^.;]+)",
        "module_inside": r"built on (?:the )?([\w -]+?) module\b",
        "board_form_factor": r"\b((?:Micro|Mini)?(?:ATX|ITX))\b",
    }
    for field, pattern in patterns.items():
        if m := re.search(pattern, text, re.I):
            mode = BASE
            if field == "ai_tops_basis" and (
                tag := re.match(MODE_PATTERN, text[m.end() :].strip())
            ):
                mode = tag[1].title()
            yield field, mode, origin.model_copy(update={"value": m[1]})
    if m := re.search(rf"(?i)({NUMBER})\s*([GT]FLOPS)\s*FP16", text):
        yield "fp16_tflops", BASE, origin.model_copy(update={"value": m[1] + m[2]})
    if re.search(r"(?i)\b(?:kit|system|computer)\b", text) and (
        m := re.search(rf"(?i)\bup to\s+({NUMBER})\s*W\b", text)
    ):
        yield "system_max_power_w", BASE, origin.model_copy(update={"value": m[1]})
    if m := re.search(rf"(?i)\b({NUMBER})\s*(?:INT\d+\s+)?TOPS\s*(?:\()?(\w+ mode)?", text):
        mode = m[2].split()[0].title() if m[2] else BASE
        yield "ai_tops_max", mode, origin.model_copy(update={"value": m[1]})
    if m := re.search(rf"(?i)\b({NUMBER})\s+FP4 TFLOPS", text):
        yield "fp4_tflops", BASE, origin.model_copy(update={"value": m[1]})


def classify(facts: dict[str, Fact], path: Path) -> None:
    device = facts.get("device_type")
    vendor = facts.get("vendor")
    platform = facts.get("platform")
    if not vendor and platform:
        brand = str(platform.value).split()[0]
        if key(path.stem).startswith(key(brand)) and len(str(platform.value).split()) > 1:
            facts["vendor"] = derived(platform, brand, f"Platform prefix also starts {path.name}")
    if device:
        kind = str(device.value)
        if "module" in kind.lower() or kind.lower() == "som":
            facts.setdefault(
                "category", derived(device, "Module", "Device type indicates a module")
            )
        elif "kit" in kind.lower():
            prefix = f"{facts['vendor'].value} " if "vendor" in facts else ""
            facts.setdefault("category", derived(device, prefix + "Kit", "Kit type and vendor"))
        facts.setdefault("integration_type", derived(device, kind, "Explicit device type"))
    elif vendor and platform and key(str(vendor.value)) not in key(str(platform.value)):
        facts.setdefault(
            "category",
            derived(
                vendor,
                "Partner Product",
                f"Manufacturer differs from platform brand ({platform.value}, p.{platform.page})",
            ),
        )
    if (form := facts.get("board_form_factor")) and (
        m := re.search(r"^(\d+-pin [^(]+)\s*\((.+)\)", str(form.value))
    ):
        facts.setdefault("connector", derived(form, m[1].strip(), "Connector in form factor"))
        if facts.get("category") and facts["category"].value == "Module":
            for k, v in parse_value("dimensions", derived(form, m[2], "Module size")).items():
                facts.setdefault(k, v)
    if "ethernet_ports" in facts:
        facts.setdefault("ethernet_scope", derived(facts["ethernet_ports"], "Ports", "Port count"))
    if "temp_condition" in facts:
        facts.setdefault("temp_range_qualification", facts["temp_condition"])


def aggregate(facts: dict[str, Fact], modes: dict[str, dict[str, Fact]]) -> None:
    for field in MODE_COLUMNS:
        candidates = [(mode, values[field]) for mode, values in modes.items() if field in values]
        if not candidates:
            continue
        if field.endswith("basis"):
            continue
        choose = min if field.endswith("_min_w") else max
        name, selected = choose(candidates, key=lambda item: float(item[1].value))
        facts[field] = (
            selected
            if len(candidates) == 1
            else derived(selected, selected.value, f"Selected across reported modes ({name})")
        )
        basis = {"ai_tops_max": "ai_tops_basis", "fp4_tflops": "fp4_basis"}.get(field)
        if basis and basis in modes[name]:
            facts[basis] = modes[name][basis]
        if field == "ai_tops_max":
            facts["ai_tops_peak_mode"] = derived(selected, name, "Mode for highest reported TOPS")
    base = modes.get(BASE, {})
    for key_name, target in (
        ("ai_tops_max", "ai_tops_default"),
        ("reported_envelope_max_w", "reported_envelope_base_max_w"),
    ):
        if key_name in base:
            facts[target] = derived(base[key_name], base[key_name].value, "Unqualified base row")
    module = "category" in facts and facts["category"].value == "Module"
    if module:
        for suffix in ("min_w", "max_w"):
            if envelope := facts.get("reported_envelope_" + suffix):
                facts["module_power_" + suffix] = derived(
                    envelope, envelope.value, "Module envelope"
                )
        if value := base.get("reported_envelope_max_w"):
            facts["module_power_max_default_w"] = derived(
                value, value.value, "Base module envelope"
            )
    if "system_max_power_w" in facts:
        facts.setdefault(
            "power_scope", derived(facts["system_max_power_w"], "System", "System limit")
        )
    elif "module_power_max_w" in facts:
        facts.setdefault(
            "power_scope", derived(facts["module_power_max_w"], "Module", "Module limit")
        )
    elif "reported_envelope_max_w" in facts:
        facts.setdefault(
            "power_scope",
            derived(
                facts["reported_envelope_max_w"], "Reported envelope", "No explicit module scope"
            ),
        )


def validate_group(group: dict[str, Fact], pid: str, path: Path, issues: list[Row]) -> None:
    for field, fact in list(group.items()):
        if (
            isinstance(fact.value, (float, int))
            and validate_numeric_field(field, fact.value, pid, path.name, fact.page, issues) is None
        ):
            del group[field]
    row: Row = {"product_id": pid, **{k: v.value for k, v in group.items()}}
    for lo, hi in RANGES.values():
        validate_min_max_pair(row, lo, hi, issues)
        if lo in group and row[lo] is None:
            del group[lo], group[hi]


def extract_facts(
    path: Path, pages: list[Page], issues: list[Row]
) -> tuple[dict[str, Fact], dict[str, dict[str, Fact]]]:
    pid = "P-" + sha256_file(path)[:16]
    facts = {
        "product_id": Fact(
            value=pid, page=1, method="metadata", evidence="SHA-256 prefix of " + path.name
        ),
        "datasheet_file": Fact(
            value=path.name, page=1, method="metadata", evidence="Input: " + path.name
        ),
        "datasheet_pages": Fact(
            value=len(pages), page=1, method="metadata", evidence=f"Counted {len(pages)} PDF pages"
        ),
    }
    modes: dict[str, dict[str, Fact]] = {}
    matches = [item for page in pages for item in attributes(page)]
    matches.sort(key=lambda item: item[2].method != "table")
    explicit_tops = any(field == "ai_tops_max" for field, _, _ in matches)
    matches.extend(item for item in intro(pages) if item[0] != "ai_tops_max" or not explicit_tops)
    for field, mode, original in matches:
        parsed = parse_value(field, original)
        if not parsed:
            issue(
                issues,
                "Unrecognized value or unit",
                original.evidence,
                "Skipped value.",
                "Medium",
                pid,
            )
        for k, v in parsed.items():
            target = modes.setdefault(mode, {}) if k in MODE_COLUMNS else facts
            if k in target:
                if target[k].value != v.value and target[k].method == v.method == "table":
                    issue(
                        issues,
                        "Conflicting table values",
                        original.evidence,
                        f"Kept first value for {k}.",
                        "High",
                        pid,
                    )
                continue
            target[k] = v
    if "product_name" not in facts:
        facts["product_name"] = derived(facts["datasheet_file"], path.stem, "Filename fallback")
        issue(issues, "Missing title", path.name, "Used file stem.", "Medium", pid)
    if not modes and not (
        set(facts)
        - {
            "datasheet_pages",
            "product_name",
            "product_description",
            "datasheet_file",
            "product_id",
            "vendor",
        }
    ):
        issue(
            issues,
            "No recognized specifications",
            path.name,
            "Kept document metadata.",
            "High",
            pid,
        )
    classify(facts, path)
    for group in modes.values():
        validate_group(group, pid, path, issues)
    aggregate(facts, modes)
    validate_group(facts, pid, path, issues)
    summary = " · ".join(
        str(facts[k].value) for k in ("vendor", "product_name", "product_description") if k in facts
    )
    facts["agent_search_summary"] = derived(
        facts.get("product_description", facts["product_name"]),
        summary,
        "Joined cited vendor, title and description where available",
    )
    return facts, modes


def parse_pdf(
    path: Path, pages: list[Page], issues: list[Row]
) -> tuple[Row, list[Row], list[Row], list[Row]]:
    facts, modes = extract_facts(path, pages, issues)
    pid = str(facts["product_id"].value)
    name = str(facts["product_name"].value)
    product: Row = {k: facts[k].value if k in facts else None for k in COLUMNS["Products"]}
    common: Row = dict(product_id=pid, product_name=name, source_file=path.name)
    sources: list[Row] = []
    for field in COLUMNS["Products"]:
        if field in facts:
            fact = facts[field]
            sources.append(
                {
                    **common,
                    "field": field,
                    "value": fact.value,
                    "unit": UNITS.get(field),
                    "evidence_class": "Derived"
                    if fact.method in {"derived", "metadata"}
                    else "Direct",
                    "extraction_method": fact.method,
                    "page": fact.page,
                    "source_text_or_explanation": fact.evidence,
                }
            )
    documents: list[Row] = []
    for page in pages:
        for start in range(0, max(len(page.text), 1), 32000):
            documents.append(
                {
                    **common,
                    "page": page.number,
                    "document_status": "Text" if page.text.strip() else "No selectable text",
                    "page_text": page.text[start : start + 32000],
                }
            )
    rows: list[Row] = []
    for mode, values in sorted(modes.items(), key=lambda item: item[0] != BASE):
        if not any(not k.endswith("basis") for k in values):
            continue
        row: Row = {
            **common,
            "mode_id": f"{pid}-{len(rows) + 1}",
            "reported_mode": mode,
            "page": min(v.page for v in values.values()),
            "qualification": "Unqualified values" if mode == BASE else "Explicit mode",
            "evidence": "\n".join(
                dict.fromkeys(f"p.{v.page} {v.evidence}" for v in values.values())
            ),
        }
        if "reported_envelope_max_w" in values:
            row["power_scope"] = product["power_scope"]
        row.update({MODE_COLUMNS[k]: v.value for k, v in values.items()})
        rows.append(row)
    return product, sources, documents, rows
