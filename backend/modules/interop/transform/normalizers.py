from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation
from difflib import SequenceMatcher
from functools import lru_cache
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

try:
    from config import BLANK_MARKERS, HEADER_SEPARATOR
except ImportError:
    from backend.modules.interop.config import BLANK_MARKERS, HEADER_SEPARATOR

try:
    from export.extractors import clean_mrn_identifier
except ImportError:
    from backend.modules.interop.export.extractors import clean_mrn_identifier

try:
    from rules.tracker_mapping_rules import (
        apply_field_alias,
        get_external_field_transform,
        get_field_transform,
        resolve_configured_option_value,
        resolve_external_value_mapping,
        should_suppress_value,
    )
except ImportError:
    from backend.modules.interop.rules.tracker_mapping_rules import (
        apply_field_alias,
        get_external_field_transform,
        get_field_transform,
        resolve_configured_option_value,
        resolve_external_value_mapping,
        should_suppress_value,
    )

try:
    from utils import (
        blank_to_empty,
        deduplicate,
        normalize_label,
        normalize_token,
        normalized_tokens,
        strip_bahmni_suffixes,
        token_signature,
    )
except ImportError:
    from backend.modules.interop.utils import (
        blank_to_empty,
        deduplicate,
        normalize_label,
        normalize_token,
        normalized_tokens,
        strip_bahmni_suffixes,
        token_signature,
    )


def split_export_values(raw_value: str) -> List[str]:
    text = str(raw_value or "").strip()
    if not text:
        return []
    parts = [part.strip() for part in text.split(" | ")]
    return [part for part in parts if part]


def last_export_value(raw_value: str) -> str:
    values = [blank_to_empty(v) for v in split_export_values(raw_value)]
    values = [v for v in values if v]
    return values[-1] if values else blank_to_empty(raw_value)


def _is_configured_option(value: str, options_text: str) -> bool:
    if not options_text:
        return False
    code_map, label_map, _ = parse_options(options_text)
    val_clean = str(value or "").strip()
    if not val_clean:
        return False
    sym_cf = val_clean.replace("\u2212", "-").replace("\u2013", "-").casefold()
    stripped_cf = strip_bahmni_suffixes(val_clean).casefold()
    norm = normalize_label(val_clean)
    return (
        val_clean.casefold() in code_map
        or sym_cf in code_map
        or (bool(stripped_cf) and (stripped_cf in code_map or stripped_cf in label_map))
        or (bool(norm) and norm in label_map)
    )


@lru_cache(maxsize=4096)
def parse_options(options_text: str) -> Tuple[Dict[str, str], Dict[str, str], Tuple[Tuple[Tuple[str, ...], str], ...]]:
    code_map: Dict[str, str] = {}
    label_map: Dict[str, str] = {}
    token_map: List[Tuple[Tuple[str, ...], str]] = []
    for option in str(options_text or "").split(";"):
        option = option.strip()
        if not option:
            continue
        if ":" in option:
            code, label = option.split(":", 1)
        else:
            code = option
            label = option
        code = code.strip()
        label = label.strip()
        canonical = label or code
        if not canonical:
            continue
        if code:
            code_map[code.casefold()] = canonical
            label_map[code.casefold()] = canonical
        canonical_norm_sym = canonical.replace("\u2212", "-").replace("\u2013", "-").casefold()
        code_map.setdefault(canonical_norm_sym, canonical)
        stripped_sym = strip_bahmni_suffixes(canonical).casefold()
        if stripped_sym:
            code_map.setdefault(stripped_sym, canonical)
        label_map[canonical.casefold()] = canonical
        norm_code = normalize_label(code)
        norm_canon = normalize_label(canonical)
        if norm_code:
            label_map.setdefault(norm_code, canonical)
        if norm_canon:
            label_map.setdefault(norm_canon, canonical)
        token_map.append((token_signature(canonical), canonical))
    return code_map, label_map, tuple(token_map)


def normalize_boolean_token(value: str) -> Optional[str]:
    normalized = normalize_label(value)
    if normalized in {"1", "true", "t", "yes", "y"}:
        return "true"
    if normalized in {"0", "false", "f", "no", "n"}:
        return "false"
    return None


def resolve_option_name(
    part: str,
    code_map: Dict[str, str],
    label_map: Dict[str, str],
    token_map: Sequence[Tuple[Tuple[str, ...], str]],
) -> str:
    sym_cf = part.strip().replace("\u2212", "-").replace("\u2013", "-").casefold()
    exact_code = code_map.get(sym_cf) or code_map.get(part.casefold())
    if exact_code:
        return exact_code

    stripped_cf = strip_bahmni_suffixes(part).casefold()
    if stripped_cf:
        stripped_match = code_map.get(stripped_cf) or label_map.get(stripped_cf)
        if stripped_match:
            return stripped_match

    exact_label = label_map.get(part.casefold())
    if exact_label:
        return exact_label

    normalized = normalize_label(part)
    mapped = label_map.get(normalized) if normalized else None
    if mapped:
        return mapped

    boolean_value = normalize_boolean_token(part)
    if boolean_value == "true" and "1" in code_map:
        return code_map["1"]
    if boolean_value == "false" and "0" in code_map:
        return code_map["0"]

    part_tokens = set(token_signature(part))
    best_label = ""
    best_score = 0.0
    part_normalized = normalize_label(part)
    for option_tokens, option_label in token_map:
        if not option_tokens:
            continue
        option_token_set = set(option_tokens)
        if part_tokens and option_token_set.issubset(part_tokens):
            score = 0.9 + (len(option_token_set) / max(len(part_tokens), 1)) * 0.05
        else:
            score = SequenceMatcher(None, part_normalized, normalize_label(option_label)).ratio()
        if score > best_score:
            best_score = score
            best_label = option_label

    return best_label if best_score >= 0.84 else ""


def normalize_option_value(
    raw_value: str,
    data_type: str,
    options_text: str,
    target_header: str,
    program: str = "",
    value_mapping_path: Optional[Path] = None,
) -> str:
    code_map, label_map, token_map = parse_options(options_text)
    parts = split_export_values(raw_value)
    if not parts:
        return ""

    multi_value = data_type == "MULTI_TEXT"
    mapped_values: List[str] = []

    for part in parts if multi_value else [parts[-1]]:
        if part.casefold() in BLANK_MARKERS and not _is_configured_option(part, options_text):
            continue
        ext_part = resolve_external_value_mapping(part, target_header, program, value_mapping_path=value_mapping_path)
        if ext_part:
            mapped_values.append(ext_part)
            continue

        configured = resolve_configured_option_value(
            raw_value=part,
            options_text=options_text,
            target_header=target_header,
            return_codes=False,
        )
        if configured:
            mapped_values.append(configured)
            continue

        mapped = resolve_option_name(part, code_map, label_map, token_map)
        if mapped:
            mapped_values.append(mapped)
            continue

        mapped_values.append(part.strip())

    mapped_values = deduplicate(value for value in mapped_values if value)
    if not mapped_values:
        return ""
    if multi_value:
        return ";".join(mapped_values)
    return mapped_values[-1]


def normalize_integer(raw_value: str) -> str:
    value = last_export_value(raw_value).replace(",", "")
    if not value:
        return ""
    try:
        decimal_value = Decimal(value)
    except InvalidOperation:
        fallback = re.sub(r"[^0-9+-]", "", value)
        if fallback and fallback not in {"+", "-"}:
            return fallback
        return value
    return str(int(decimal_value))


def normalize_number(raw_value: str) -> str:
    value = last_export_value(raw_value).replace(",", "")
    if not value:
        return ""
    try:
        decimal_value = Decimal(value)
    except InvalidOperation:
        fallback = re.sub(r"[^0-9+-.]", "", value)
        if fallback and fallback not in {"+", "-", ".", "+.", "-."}:
            value = fallback
            try:
                decimal_value = Decimal(value)
            except InvalidOperation:
                return value
        else:
            return value
    normalized = format(decimal_value.normalize(), "f")
    if "." in normalized:
        normalized = normalized.rstrip("0").rstrip(".")
    return normalized or "0"


def normalize_date(raw_value: str) -> str:
    from datetime import datetime

    value = last_export_value(raw_value)
    if not value:
        return ""
    match = re.search(r"(\d{4}-\d{2}-\d{2})", value)
    if match:
        return match.group(1)
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%m/%d/%Y"):
        try:
            return datetime.strptime(value, fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    return value


def normalize_time(raw_value: str) -> str:
    value = last_export_value(raw_value)
    if not value:
        return ""
    match = re.search(r"(?:\b|T|\s)(\d{1,2}):(\d{2})(?::\d{2})?", value)
    if match:
        hour = int(match.group(1))
        minute = match.group(2)
        if hour <= 23 and int(minute) <= 59:
            return f"{hour:02d}:{minute}"
    return ""


def normalize_datetime_value(raw_value: str) -> str:
    value = last_export_value(raw_value)
    if not value:
        return ""
    date_value = normalize_date(value)
    if not date_value or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date_value):
        return ""
    time_value = normalize_time(value)
    if time_value:
        return f"{date_value}T{time_value}:00"
    return f"{date_value}T00:00:00"


def normalize_text_value(raw_value: str) -> str:
    return last_export_value(raw_value)


def normalize_tracker_value(
    raw_value: str,
    data_type: str,
    options_text: str,
    target_header: str = "",
    program: str = "",
    value_mapping_path: Optional[Path] = None,
) -> str:
    value = str(raw_value or "").strip()
    if not value:
        return ""
    if value.casefold() in BLANK_MARKERS and not _is_configured_option(value, options_text):
        return ""
    if should_suppress_value(value, target_header):
        return ""

    external_value = resolve_external_value_mapping(value, target_header, program, value_mapping_path=value_mapping_path)
    if external_value:
        return external_value

    norm_target = normalize_label(target_header)
    if "mrn" in norm_target:
        return clean_mrn_identifier(value)

    configured_transform = (
        get_external_field_transform(target_header, program, value_mapping_path=value_mapping_path)
        or get_field_transform(target_header)
    )
    if configured_transform == "date":
        return normalize_date(value)
    if configured_transform == "time":
        return normalize_time(value)
    if configured_transform == "datetime":
        return normalize_datetime_value(value)
    if configured_transform == "all_text":
        return value

    if options_text:
        return normalize_option_value(
            value,
            data_type,
            options_text,
            target_header,
            program=program,
            value_mapping_path=value_mapping_path,
        )

    if data_type in {"BOOLEAN", "TRUE_ONLY"}:
        normalized = normalize_boolean_token(value)
        if data_type == "TRUE_ONLY":
            return "true" if normalized == "true" else ""
        return normalized or last_export_value(value)

    if data_type in {"INTEGER", "INTEGER_ZERO_OR_POSITIVE", "INTEGER_POSITIVE", "INTEGER_NEGATIVE"}:
        return normalize_integer(value)

    if data_type in {"NUMBER", "PERCENTAGE", "UNIT_INTERVAL"}:
        return normalize_number(value)

    if data_type == "DATE":
        return normalize_date(value)

    if data_type == "TIME":
        return normalize_time(value)

    if data_type == "DATETIME":
        return normalize_datetime_value(value)

    configured_text = apply_field_alias(normalize_text_value(value), target_header)
    if configured_text:
        return configured_text

    return normalize_text_value(value)
