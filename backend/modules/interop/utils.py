from __future__ import annotations

import csv
import re
import sys
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple
from xml.etree import ElementTree as ET

try:
    from config import BLANK_MARKERS
except ImportError:
    from backend.modules.interop.config import BLANK_MARKERS


def raise_csv_field_limit() -> None:
    limit = sys.maxsize
    while True:
        try:
            csv.field_size_limit(limit)
            return
        except OverflowError:
            limit //= 10


def blank_to_empty(value: object) -> str:
    text = str(value or "").strip()
    if text.casefold() in BLANK_MARKERS:
        return ""
    return text


def normalize_date(raw_value: str) -> str:
    value = str(raw_value or "").strip()
    if not value:
        return ""
    match = re.search(r"(\d{4}-\d{2}-\d{2})", value)
    if match:
        candidate = match.group(1)
        try:
            return datetime.strptime(candidate, "%Y-%m-%d").strftime("%Y-%m-%d")
        except ValueError:
            pass
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%m/%d/%Y"):
        try:
            return datetime.strptime(value[:10], fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    month_match = re.search(
        r"(January|February|March|April|May|June|July|August|September|October|November|December)[a-z]*"
        r"\s+\d{1,2}[;,]?\s+\d{4}",
        value,
        re.IGNORECASE,
    )
    if month_match:
        try:
            cleaned_m = re.sub(r"\s+", " ", month_match.group(0).replace(";", " ").replace(",", " ")).strip()
            return datetime.strptime(cleaned_m, "%B %d %Y").strftime("%Y-%m-%d")
        except ValueError:
            pass
    return value


def normalize_time(raw_value: str) -> str:
    value = str(raw_value or "").strip()
    if not value:
        return ""
    match = re.search(r"(?:T|\b)(\d{1,2}):(\d{2})(?::\d{2})?(?:\s*(AM|PM))?", value, flags=re.IGNORECASE)
    if match:
        hour = int(match.group(1))
        minute = int(match.group(2))
        ampm = (match.group(3) or "").upper()
        if ampm == "PM" and 1 <= hour <= 11:
            hour += 12
        elif ampm == "AM" and hour == 12:
            hour = 0
        if 0 <= hour <= 23 and 0 <= minute <= 59:
            return f"{hour:02d}:{minute:02d}"
        return ""
    return value


def normalize_label(value: str) -> str:
    cleaned = (
        str(value or "")
        .replace("\u2019", "'")
        .replace("`", "'")
        .replace("\u201c", '"')
        .replace("\u201d", '"')
        .strip()
        .lower()
    )
    cleaned = re.sub(r"'s\b", "", cleaned)
    cleaned = re.sub(r"[^a-z0-9]+", " ", cleaned)
    parts = []
    for part in cleaned.split():
        if len(part) > 4 and part.endswith("s") and not part.endswith("ss"):
            part = part[:-1]
        parts.append(part)
    return " ".join(parts)


def normalized_tokens(value: str) -> Tuple[str, ...]:
    try:
        from config import STOPWORDS
    except ImportError:
        from backend.modules.interop.config import STOPWORDS

    raw_parts = re.split(r"[^A-Za-z0-9]+", str(value or ""))
    tokens: List[str] = []
    for raw in raw_parts:
        token = normalize_token(raw)
        if not token or token in STOPWORDS:
            continue
        tokens.append(token)
    return tuple(tokens)


def normalize_token(token: str) -> str:
    cleaned = (
        token.replace("\u2019", "'")
        .replace("`", "'")
        .replace("\u201c", '"')
        .replace("\u201d", '"')
        .strip()
        .lower()
    )
    cleaned = re.sub(r"'s\b", "", cleaned)
    cleaned = re.sub(r"[^a-z0-9]+", "", cleaned)
    if len(cleaned) > 4 and cleaned.endswith("s") and not cleaned.endswith("ss"):
        cleaned = cleaned[:-1]
    return cleaned


def token_signature(value: str) -> Tuple[str, ...]:
    return tuple(sorted(set(normalized_tokens(value))))


def strip_bracket_suffix(value: str) -> str:
    return re.sub(r"\s*\[[^\]]+\]\s*$", "", value or "").strip()


def extract_bracket_label(value: str) -> str:
    match = re.search(r"\[([^\]]+)\]\s*$", value or "")
    return match.group(1).strip() if match else ""


def strip_bahmni_suffixes(value: object) -> str:
    """Strip trailing CM-13 concept/value collision suffixes ('.', '..', '?', '??', etc.)."""
    text = (
        str(value or "")
        .replace("\u2212", "-")
        .replace("\u2013", "-")
        .replace("\u2019", "'")
        .replace("`", "'")
        .strip()
    )
    text = re.sub(r"\s*[.?]+\s*$", "", text).strip()
    return re.sub(r"\s+", " ", text)


def normalize_form_label(value: str) -> str:
    """Normalize a Bahmni/O3 form or stage bracket label.

    Ignores optional leading hospital prefixes ('MCH', 'NICU') as well as
    repeated trailing 'form'/'set'/'section' suffixes.
    """
    try:
        from backend.core.form_naming import strip_hospital_form_prefix
    except ImportError:
        strip_hospital_form_prefix = lambda s, **_kw: re.sub(r"^\s*(?:mch|nicu)(?:[\s:_\-]+|$)", "", str(s or ""), flags=re.IGNORECASE).strip()

    cleaned = str(value or "").strip()
    stripped_prefix = strip_hospital_form_prefix(cleaned) or cleaned
    base = normalize_label(stripped_prefix)
    if not base:
        base = normalize_label(cleaned)
    if not base:
        return ""
    stripped = re.sub(r"(?:\s+(?:form|set|section)(?:\s+\d+)?)+$", "", base).strip()
    return stripped or base


def read_shared_strings(root: ET.Element) -> List[str]:
    namespace = {"main": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    values: List[str] = []
    for item in root.findall("main:si", namespace):
        text_parts = [node.text or "" for node in item.findall(".//main:t", namespace)]
        values.append("".join(text_parts))
    return values


def column_index_from_ref(cell_ref: str) -> int:
    letters = re.sub(r"\d", "", cell_ref or "")
    index = 0
    for char in letters:
        index = index * 26 + (ord(char.upper()) - ord("A") + 1)
    return max(index - 1, 0)


def require_xlsx_file(path: Path, field_label: str) -> None:
    if not path.is_file():
        raise ValueError(f"Please select a valid {field_label}.")
    if not path.name.lower().endswith(".xlsx") or not zipfile.is_zipfile(path):
        raise ValueError(
            f"The {field_label} must be an Excel .xlsx workbook, but '{path.name}' "
            "is not one. The value-mapping CSV belongs only in the 'Value Mapping CSV' "
            "field; pick the .xlsx mapping workbook instead."
        )


def require_value_mapping_csv(path: Path) -> None:
    if not path.name.lower().endswith(".csv"):
        raise ValueError(
            f"The 'Value Mapping CSV' field expects a .csv file, but '{path.name}' "
            "is not a CSV. Leave the field empty if you have no value mapping file."
        )


def read_xlsx_rows(path: Path) -> List[List[str]]:
    if not path.exists():
        raise FileNotFoundError(f"Required workbook not found: {path}")

    namespace = {"main": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    rows: List[List[str]] = []

    try:
        with zipfile.ZipFile(path) as workbook:
            shared_strings: List[str] = []
            if "xl/sharedStrings.xml" in workbook.namelist():
                shared_root = ET.fromstring(workbook.read("xl/sharedStrings.xml"))
                shared_strings = read_shared_strings(shared_root)

            sheet_name = "xl/worksheets/sheet1.xml"
            if sheet_name not in workbook.namelist():
                raise RuntimeError(f"Workbook is missing {sheet_name}: {path}")

            sheet_root = ET.fromstring(workbook.read(sheet_name))
            for row in sheet_root.findall("main:sheetData/main:row", namespace):
                values: Dict[int, str] = {}
                for cell in row.findall("main:c", namespace):
                    cell_type = cell.attrib.get("t", "")
                    cell_ref = cell.attrib.get("r", "")
                    index = column_index_from_ref(cell_ref)
                    value = ""
                    if cell_type == "inlineStr":
                        value = "".join(
                            node.text or ""
                            for node in cell.findall(".//main:t", namespace)
                        ).strip()
                    else:
                        raw_value = cell.find("main:v", namespace)
                        if raw_value is not None and raw_value.text is not None:
                            if cell_type == "s":
                                shared_index = int(raw_value.text)
                                value = (
                                    shared_strings[shared_index]
                                    if 0 <= shared_index < len(shared_strings)
                                    else ""
                                )
                            else:
                                value = raw_value.text.strip()
                    values[index] = value

                if not values:
                    rows.append([])
                    continue

                max_index = max(values.keys())
                rows.append([values.get(i, "") for i in range(max_index + 1)])
    except PermissionError as exc:
        raise RuntimeError(
            f"Could not open workbook '{path.name}'. Close it in Excel and try again."
        ) from exc
    except zipfile.BadZipFile as exc:
        raise RuntimeError(f"'{path.name}' is not a valid .xlsx workbook.") from exc

    return rows


def row_to_dict(row: Sequence[str], headers: Sequence[str]) -> Dict[str, str]:
    item: Dict[str, str] = {}
    for index, header in enumerate(headers):
        item[header] = row[index].strip() if index < len(row) else ""
    return item


def clean_csv_cell(value: object) -> str:
    text = "" if value is None else str(value)
    text = re.sub(r"[\r\n\t]+", " ", text).strip()
    return text.replace(",", ";")


def deduplicate(values: object) -> List[str]:
    seen = set()
    ordered: List[str] = []
    for value in values:
        if value in seen:
            continue
        seen.add(value)
        ordered.append(value)
    return ordered


def find_mapping_header(headers: Sequence[str], candidates: Sequence[str]) -> str:
    normalized_headers = {normalize_label(header): header for header in headers}
    for candidate in candidates:
        header = normalized_headers.get(normalize_label(candidate))
        if header:
            return header
    return ""


def build_header_info(headers: Sequence[str]) -> List[HeaderInfo]:
    try:
        from models import HeaderInfo
    except ImportError:
        from backend.modules.interop.models import HeaderInfo

    info: List[HeaderInfo] = []
    for header in headers:
        base_name = strip_bracket_suffix(header)
        info.append(
            HeaderInfo(
                header=header,
                base_name=base_name,
                normalized_header=normalize_label(header),
                normalized_base=normalize_label(base_name),
                header_tokens=token_signature(header),
                base_tokens=token_signature(base_name),
                source_label=normalize_label(extract_bracket_label(header)),
            )
        )
    return info


def find_exact_header(candidate: str, header_info: Sequence[HeaderInfo]) -> str:
    if not candidate:
        return ""
    candidate = candidate.strip()
    candidate_base = strip_bracket_suffix(candidate)
    candidate_label = normalize_label(extract_bracket_label(candidate))
    candidate_form_label = normalize_form_label(extract_bracket_label(candidate))
    candidate_norm = normalize_label(candidate)
    candidate_base_norm = normalize_label(candidate_base)
    candidate_stripped_cf = strip_bahmni_suffixes(candidate_base).casefold()

    def _labels_match(item_label: str) -> bool:
        if not candidate_label or not item_label:
            return True
        if item_label == candidate_label:
            return True
        return bool(candidate_form_label) and normalize_form_label(item_label) == candidate_form_label

    def _pick_by_label(items: Sequence[HeaderInfo]) -> str:
        if not items:
            return ""
        if len(items) == 1:
            item = items[0]
            if _labels_match(item.source_label):
                return item.header
            return ""
        if candidate_label:
            exact_lbl = [item for item in items if item.source_label == candidate_label]
            if len(exact_lbl) == 1:
                return exact_lbl[0].header
            if len(exact_lbl) > 1:
                # Prefer exact un-suffixed base name when same form has both 'Concept' and 'Concept?'
                exact_base = [i for i in exact_lbl if i.base_name.casefold() == candidate_base.casefold()]
                if len(exact_base) == 1:
                    return exact_base[0].header
                return exact_lbl[0].header
            form_lbl = [
                item
                for item in items
                if candidate_form_label and normalize_form_label(item.source_label) == candidate_form_label
            ]
            if len(form_lbl) == 1:
                return form_lbl[0].header
            if len(form_lbl) > 1:
                exact_base = [i for i in form_lbl if i.base_name.casefold() == candidate_base.casefold()]
                if len(exact_base) == 1:
                    return exact_base[0].header
                return form_lbl[0].header
        return ""

    exact = [item.header for item in header_info if item.header == candidate]
    if len(exact) == 1:
        return exact[0]

    exact_base_items = [item for item in header_info if item.base_name == candidate_base]
    matched = _pick_by_label(exact_base_items)
    if matched:
        return matched

    if candidate_stripped_cf:
        stripped_items = [
            item
            for item in header_info
            if strip_bahmni_suffixes(item.base_name).casefold() == candidate_stripped_cf
        ]
        matched = _pick_by_label(stripped_items)
        if matched:
            return matched

    normalized_items = [
        item
        for item in header_info
        if item.normalized_header == candidate_norm or item.normalized_base == candidate_base_norm
    ]
    matched = _pick_by_label(normalized_items)
    if matched:
        return matched

    return ""


def is_mapping_source_column(header: str, stage_header: str, data_element_header: str) -> bool:
    if not header or header in {stage_header, data_element_header}:
        return False
    normalized = normalize_label(header)
    ignored = {
        "dhis2 program stage id",
        "program stage id",
        "dhis2 data element id",
        "data element id",
        "stage id",
        "section name",
        "form name",
        "data type",
        "options",
        "notes",
        "remark",
        "remarks",
    }
    return normalized not in ignored
