from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple, TYPE_CHECKING

if TYPE_CHECKING:
    from backend.modules.interop.core.context import PipelineContext

try:
    from clients.dhis2_client import (
        EVENT_DATE_HINTS,
        add_import_value_issue,
        invalid_value_reason,
        normalize_boolean_token,
        normalize_datetime_value,
        normalize_numeric_value,
        normalize_time_value,
        today_date,
    )
except ImportError:
    from backend.modules.interop.clients.dhis2_client import (
        EVENT_DATE_HINTS,
        add_import_value_issue,
        invalid_value_reason,
        normalize_boolean_token,
        normalize_datetime_value,
        normalize_numeric_value,
        normalize_time_value,
        today_date,
    )

try:
    from config import BLANK_MARKERS, HEADER_SEPARATOR, RESOURCES_DIR
except ImportError:
    from backend.modules.interop.config import BLANK_MARKERS, HEADER_SEPARATOR, RESOURCES_DIR
try:
    from export.extractors import clean_mrn_identifier
except ImportError:
    from backend.modules.interop.export.extractors import clean_mrn_identifier

try:
    from backend.modules.interop.models import AttributeField, ImportValueIssue, ProgramConfig, StageField
except ImportError:
    from models import AttributeField, ImportValueIssue, ProgramConfig, StageField

try:
    from rules.tracker_mapping_rules import (
        apply_field_alias,
        get_field_transform,
        resolve_configured_option_value,
        should_suppress_value,
    )
except ImportError:
    from backend.modules.interop.rules.tracker_mapping_rules import (
        apply_field_alias,
        get_field_transform,
        resolve_configured_option_value,
        should_suppress_value,
    )

try:
    from utils import blank_to_empty, normalize_date, normalize_label, read_xlsx_rows, row_to_dict, strip_bahmni_suffixes
except ImportError:
    from backend.modules.interop.utils import blank_to_empty, normalize_date, normalize_label, read_xlsx_rows, row_to_dict, strip_bahmni_suffixes


METADATA_PATH = RESOURCES_DIR / "metadata.json"
LEGACY_METADATA_PATH = RESOURCES_DIR / "Old" / "metadata.json"


def load_metadata(path: Path) -> Dict:
    resolved_path = path
    if not resolved_path.exists() and path == METADATA_PATH and LEGACY_METADATA_PATH.exists():
        resolved_path = LEGACY_METADATA_PATH
    if not resolved_path.exists():
        raise FileNotFoundError(f"Required metadata file not found: {path}")
    with resolved_path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def read_dictionary_rows(path: Path, program_label: str = "") -> List[Dict[str, str]]:
    if path.suffix.lower() == ".json":
        try:
            from transform.mapping import read_dictionary_fields
        except ImportError:
            from backend.modules.interop.transform.mapping import read_dictionary_fields
        fields = read_dictionary_fields(path, program_value=program_label, normalize_o3_stages=True)
        return [
            {
                "Stage Name": f.stage_name,
                "Data Element Name": f.data_element_name,
                "Data Element ID": f.data_element_id,
                "Form Name": f.form_name,
                "Data Type": f.data_type,
                "Options": f.options_text,
            }
            for f in fields.values()
        ]
    rows = read_xlsx_rows(path)
    if not rows:
        raise RuntimeError(f"No rows were found in {path.name}.")
    headers = rows[0]
    return [row_to_dict(row, headers) for row in rows[1:]]


def build_program_configs(pipeline_ctx: Optional["PipelineContext"] = None) -> Dict[str, ProgramConfig]:
    from collections import defaultdict

    try:
        from config import PROGRAM_SPECS
    except ImportError:
        from backend.modules.interop.config import PROGRAM_SPECS

    try:
        from core.context import normalize_stage_name
    except ImportError:
        from backend.modules.interop.core.context import normalize_stage_name

    meta_path = pipeline_ctx.metadata_path if pipeline_ctx is not None else METADATA_PATH
    specs = pipeline_ctx.program_specs() if pipeline_ctx is not None else PROGRAM_SPECS
    normalize_o3 = bool(pipeline_ctx and pipeline_ctx.is_o3)

    metadata = load_metadata(meta_path)
    programs_by_id = {item["id"]: item for item in metadata.get("programs", [])}
    stages_by_program: Dict[str, Dict[str, str]] = defaultdict(dict)
    stage_repeatable_by_id: Dict[str, bool] = {}

    for stage in metadata.get("programStages", []):
        program = stage.get("program") or {}
        program_id = str(program.get("id") or "").strip()
        raw_stage_name = str(stage.get("name") or "").strip()
        stage_id = str(stage.get("id") or "").strip()
        is_repeatable = bool(stage.get("repeatable", False))
        if stage_id:
            stage_repeatable_by_id[stage_id] = is_repeatable
        if program_id and raw_stage_name and stage_id:
            stages_by_program[program_id][raw_stage_name] = stage_id
            stages_by_program[program_id][raw_stage_name.casefold()] = stage_id
            norm_name = normalize_stage_name(raw_stage_name)
            if norm_name:
                stages_by_program[program_id].setdefault(norm_name, stage_id)
                stages_by_program[program_id].setdefault(norm_name.casefold(), stage_id)

    configs: Dict[str, ProgramConfig] = {}
    for program_label, spec in specs.items():
        program_uid = program_label.split("/")[-1]
        program_meta = programs_by_id.get(program_uid)
        if not program_meta:
            raise RuntimeError(f"Program metadata for {program_uid} was not found in metadata.json.")

        tracked_entity_type = str(program_meta.get("trackedEntityType", {}).get("id") or "").strip()
        dictionary_rows = read_dictionary_rows(spec["dictionary_path"], program_label=program_label)
        attributes: Dict[str, AttributeField] = {}
        stages: Dict[str, List[StageField]] = defaultdict(list)
        stage_repeatable: Dict[str, bool] = {}
        stage_ids: Dict[str, str] = {}
        record_id_attribute_id = ""

        for item in dictionary_rows:
            stage_name = str(item.get("Stage Name", "")).strip()
            if normalize_o3:
                stage_name = normalize_stage_name(stage_name)
            data_element_name = str(item.get("Data Element Name", "")).strip()
            data_element_id = str(item.get("Data Element ID", "")).strip()
            data_type = str(item.get("Data Type", "")).strip()
            options_text = str(item.get("Options", "")).strip()

            if not stage_name or not data_element_name or not data_element_id:
                continue

            header = f"{stage_name}{HEADER_SEPARATOR}{data_element_name}"
            if stage_name == "Tracked Entity Attributes":
                attributes[header] = AttributeField(
                    header=header,
                    attribute_id=data_element_id,
                    attribute_name=data_element_name,
                    data_type=data_type,
                    options_text=options_text,
                )
                if data_element_name.casefold().endswith("record id"):
                    record_id_attribute_id = data_element_id
                continue

            prog_stages = stages_by_program[program_uid]
            stage_id = (
                prog_stages.get(stage_name)
                or prog_stages.get(stage_name.casefold())
                or prog_stages.get(normalize_stage_name(stage_name))
                or prog_stages.get(normalize_stage_name(stage_name).casefold())
            )
            if not stage_id:
                continue
            is_rep = bool(stage_repeatable_by_id.get(stage_id, False))
            stage_repeatable[stage_id] = is_rep
            stage_ids[stage_name] = stage_id
            stages[stage_name].append(
                StageField(
                    header=header,
                    stage_name=stage_name,
                    stage_id=stage_id,
                    data_element_id=data_element_id,
                    data_element_name=data_element_name,
                    data_type=data_type,
                    options_text=options_text,
                    repeatable=is_rep,
                )
            )

        if not tracked_entity_type:
            raise RuntimeError(f"Tracked entity type is missing for program {program_uid}.")
        if not record_id_attribute_id:
            raise RuntimeError(f"Record ID attribute could not be found for program {program_uid}.")

        configs[program_label] = ProgramConfig(
            program_label=program_label,
            program_uid=program_uid,
            tracked_entity_type=tracked_entity_type,
            record_id_attribute_id=record_id_attribute_id,
            attributes=attributes,
            stages=dict(stages),
            stage_repeatable=stage_repeatable,
            stage_ids=stage_ids,
        )

    return configs


def extract_row_value(row: Dict[str, str], header: str) -> str:
    return str(row.get(header, "") or "").strip()


@lru_cache(maxsize=4096)
def parse_option_codes(
    options_text: str,
) -> tuple[Dict[str, str], Dict[str, str], Tuple[tuple[tuple[str, ...], str], ...]]:
    code_map: Dict[str, str] = {}
    label_map: Dict[str, str] = {}
    token_map: List[tuple[tuple[str, ...], str]] = []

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
        if not code and not label:
            continue
        canonical_code = code or label
        canonical_label = label or code
        if code:
            code_map[code.casefold()] = canonical_code
        sym_label = canonical_label.replace("\u2212", "-").replace("\u2013", "-").casefold()
        if sym_label:
            code_map.setdefault(sym_label, canonical_code)
        stripped_label = strip_bahmni_suffixes(canonical_label).casefold()
        if stripped_label:
            code_map.setdefault(stripped_label, canonical_code)
        norm_code = normalize_label(canonical_code)
        norm_label = normalize_label(canonical_label)
        if norm_code:
            label_map.setdefault(norm_code, canonical_code)
        if norm_label:
            label_map.setdefault(norm_label, canonical_code)
        token_map.append((option_tokens(canonical_label), canonical_code))

    return code_map, label_map, tuple(token_map)


def option_tokens(value: str) -> tuple[str, ...]:
    normalized = normalize_label(value)
    if not normalized:
        return ()
    return tuple(sorted(set(normalized.split())))


def split_option_parts(value: str, multi_value: bool) -> List[str]:
    text = str(value or "").strip()
    if not text:
        return []
    if not multi_value:
        return [text]
    parts = re.split(r"\s*[|;,]\s*", text)
    return [part.strip() for part in parts if part.strip()]


def resolve_option_code(
    part: str,
    code_map: Dict[str, str],
    label_map: Dict[str, str],
    token_map: Sequence[tuple[tuple[str, ...], str]],
) -> str:
    from difflib import SequenceMatcher

    sym_cf = part.strip().replace("\u2212", "-").replace("\u2013", "-").casefold()
    exact_code = code_map.get(sym_cf) or code_map.get(part.casefold())
    if exact_code:
        return exact_code

    stripped_cf = strip_bahmni_suffixes(part).casefold()
    if stripped_cf:
        stripped_code = code_map.get(stripped_cf)
        if stripped_code:
            return stripped_code

    normalized = normalize_label(part)
    mapped = label_map.get(normalized) if normalized else None
    if mapped:
        return mapped

    boolean_value = normalize_boolean_token(part)
    if boolean_value == "true" and "1" in code_map:
        return code_map["1"]
    if boolean_value == "false" and "0" in code_map:
        return code_map["0"]

    if normalized in {"m", "male", "boy"} and "male" in label_map:
        return label_map["male"]
    if normalized in {"f", "female", "girl"} and "female" in label_map:
        return label_map["female"]

    part_token_set = set(option_tokens(part))
    best_code = ""
    best_score = 0.0
    for option_token_tuple, option_code in token_map:
        option_token_set = set(option_token_tuple)
        if not option_token_set:
            continue
        if part_token_set and option_token_set.issubset(part_token_set):
            score = 0.9 + (len(option_token_set) / max(len(part_token_set), 1)) * 0.05
        else:
            score = SequenceMatcher(None, normalized, normalize_label(" ".join(option_token_tuple))).ratio()
        if score > best_score:
            best_score = score
            best_code = option_code

    return best_code if best_score >= 0.84 else ""


def normalize_import_option_value(
    value: str,
    data_type: str,
    options_text: str,
    target_header: str,
    discarded_parts: Optional[List[str]] = None,
) -> str:
    code_map, label_map, token_map = parse_option_codes(options_text)
    multi_value = data_type == "MULTI_TEXT"
    parts = split_option_parts(value, multi_value=multi_value)
    if not parts:
        return ""

    resolved_values: List[str] = []
    for part in parts:
        configured = resolve_configured_option_value(
            raw_value=part,
            options_text=options_text,
            target_header=target_header,
            return_codes=True,
        )
        if configured:
            resolved_values.append(configured)
            continue

        resolved = resolve_option_code(part, code_map, label_map, token_map)
        if resolved:
            resolved_values.append(resolved)
        elif discarded_parts is not None:
            discarded_parts.append(part.strip())
        else:
            resolved_values.append(part.strip())

    deduped: List[str] = []
    for item in resolved_values:
        if item and item not in deduped:
            deduped.append(item)

    if not deduped:
        return ""
    return ",".join(deduped) if multi_value else deduped[-1]


def _option_value_present(value: str, options_text: str) -> bool:
    if not options_text:
        return False
    code_map, label_map, _ = parse_option_codes(options_text)
    val_clean = str(value or "").strip()
    if not val_clean:
        return False
    sym_cf = val_clean.replace("\u2212", "-").replace("\u2013", "-").casefold()
    stripped_cf = strip_bahmni_suffixes(val_clean).casefold()
    normalized = normalize_label(val_clean)
    return (
        val_clean.casefold() in code_map
        or sym_cf in code_map
        or (bool(stripped_cf) and stripped_cf in code_map)
        or (bool(normalized) and normalized in label_map)
    )


def normalize_import_value(
    value: str,
    data_type: str,
    options_text: str = "",
    target_header: str = "",
    discarded_parts: Optional[List[str]] = None,
) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    if text.casefold() in BLANK_MARKERS and not _option_value_present(text, options_text):
        return ""
    if should_suppress_value(text, target_header):
        return ""

    norm_target = normalize_label(target_header)
    if "mrn" in norm_target:
        cleaned_mrn = clean_mrn_identifier(text)
        if data_type in {"INTEGER", "INTEGER_ZERO_OR_POSITIVE", "INTEGER_POSITIVE", "INTEGER_NEGATIVE"}:
            return normalize_numeric_value(cleaned_mrn, integer_only=True)
        return cleaned_mrn

    configured_transform = get_field_transform(target_header)
    if configured_transform == "date":
        normalized = normalize_date(text)
        return normalized if re.fullmatch(r"\d{4}-\d{2}-\d{2}", normalized) else ""

    if configured_transform == "time":
        return normalize_time_value(text)

    if configured_transform == "datetime":
        return normalize_datetime_value(text)

    if options_text:
        return normalize_import_option_value(
            text,
            data_type,
            options_text,
            target_header,
            discarded_parts=discarded_parts,
        )

    if data_type in {"BOOLEAN", "TRUE_ONLY"}:
        bool_val = normalize_boolean_token(text)
        if data_type == "TRUE_ONLY":
            return "true" if bool_val == "true" else ""
        return bool_val or ""

    if data_type == "DATE":
        normalized = normalize_date(text)
        return normalized if re.fullmatch(r"\d{4}-\d{2}-\d{2}", normalized) else ""

    if data_type == "TIME":
        return normalize_time_value(text)

    if data_type == "DATETIME":
        return normalize_datetime_value(text)

    if data_type in {"INTEGER", "INTEGER_ZERO_OR_POSITIVE", "INTEGER_POSITIVE", "INTEGER_NEGATIVE"}:
        int_str = normalize_numeric_value(text, integer_only=True)
        if not int_str:
            return ""
        try:
            int_val = int(int_str)
        except ValueError:
            return ""
        if data_type == "INTEGER_POSITIVE" and int_val <= 0:
            return ""
        if data_type == "INTEGER_ZERO_OR_POSITIVE" and int_val < 0:
            return ""
        if data_type == "INTEGER_NEGATIVE" and int_val >= 0:
            return ""
        return int_str

    if data_type in {"NUMBER", "PERCENTAGE", "UNIT_INTERVAL"}:
        return normalize_numeric_value(text, integer_only=False)

    configured_text = apply_field_alias(text, target_header)
    return configured_text or text


def infer_stage_date(stage_fields: Sequence[StageField], row: Dict[str, str], fallback: str) -> str:
    preferred: List[str] = []
    generic: List[str] = []

    for field in stage_fields:
        if field.data_type not in {"DATE", "DATETIME"}:
            continue
        value = extract_row_value(row, field.header)
        if not value:
            continue
        date_value = normalize_date(value)
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date_value) or date_value > today_date():
            continue
        field_name = field.data_element_name.casefold()
        if any(hint in field_name for hint in EVENT_DATE_HINTS):
            preferred.append(date_value)
        elif "lnmp" not in field_name and "edd" not in field_name:
            generic.append(date_value)

    if preferred:
        return preferred[-1]
    if generic:
        return generic[-1]
    visit_date = normalize_date(extract_row_value(row, "visit_date"))
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", visit_date) and visit_date <= today_date():
        return visit_date
    return fallback


def infer_enrollment_date(config: ProgramConfig, row: Dict[str, str]) -> str:
    import re

    visit_date = normalize_date(extract_row_value(row, "visit_date"))
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", visit_date):
        return visit_date

    dates: List[str] = []
    for stage_fields in config.stages.values():
        stage_date = infer_stage_date(stage_fields, row, "")
        if stage_date:
            dates.append(stage_date)
    return min(dates) if dates else today_date()


def build_attribute_payload(
    config: ProgramConfig,
    row: Dict[str, str],
    issues: Optional[List[ImportValueIssue]] = None,
) -> List[Dict[str, str]]:
    values_by_attribute: Dict[str, str] = {
        config.record_id_attribute_id: extract_row_value(row, "Record ID")
    }

    for header, field in config.attributes.items():
        raw_value = extract_row_value(row, header)
        norm_attr = normalize_label(field.attribute_name)
        if "mrn" in norm_attr or "mrn" in normalize_label(header):
            raw_value = clean_mrn_identifier(raw_value or extract_row_value(row, "patient_id"))
        elif not raw_value:
            if norm_attr in ("neonate first name", "mothers first name", "first name"):
                raw_value = extract_row_value(row, "first_name")
            elif norm_attr in ("neonate last name", "mothers father name", "mothers grandfather name", "family name"):
                raw_value = extract_row_value(row, "family_name")
            elif norm_attr in ("neonate mrn", "mrn", "patient id"):
                raw_value = clean_mrn_identifier(extract_row_value(row, "patient_id"))
            elif norm_attr in ("neonate sex", "sex", "gender"):
                raw_value = extract_row_value(row, "gender")
            elif norm_attr in ("age", "maternal age"):
                raw_value = extract_row_value(row, "age")
            elif norm_attr in ("mothers phone number", "mother phone number", "primary contact"):
                raw_value = extract_row_value(row, "primary_contact")
            elif "adress" in norm_attr or "address" in norm_attr:
                raw_value = (
                    extract_row_value(row, "address1")
                    or extract_row_value(row, "city_village")
                    or extract_row_value(row, "address2")
                    or extract_row_value(row, "address3")
                    or extract_row_value(row, "county_district")
                    or extract_row_value(row, "state_province")
                )
        discarded_parts: List[str] = []
        value = normalize_import_value(
            raw_value,
            field.data_type,
            field.options_text,
            header,
            discarded_parts=discarded_parts,
        )
        for discarded in discarded_parts:
            add_import_value_issue(
                issues,
                row,
                config,
                "Tracked Entity Attributes",
                header,
                field.attribute_name,
                field.attribute_id,
                discarded,
                invalid_value_reason(field.data_type, field.options_text),
            )
        if raw_value and not value and not discarded_parts:
            add_import_value_issue(
                issues,
                row,
                config,
                "Tracked Entity Attributes",
                header,
                field.attribute_name,
                field.attribute_id,
                raw_value,
                invalid_value_reason(field.data_type, field.options_text),
            )
        if not value:
            continue
        values_by_attribute[field.attribute_id] = value

    return [
        {"attribute": attribute_id, "value": value}
        for attribute_id, value in values_by_attribute.items()
        if value
    ]


def _build_event_values_for_stage(
    config: ProgramConfig,
    stage_name: str,
    stage_fields: Sequence[StageField],
    source_row: Dict[str, str],
    issues: Optional[List[ImportValueIssue]] = None,
) -> Tuple[List[Dict[str, str]], Dict[str, Dict[str, str]]]:
    data_values: List[Dict[str, str]] = []
    data_value_fields: Dict[str, Dict[str, str]] = {}
    for field in stage_fields:
        raw_value = extract_row_value(source_row, field.header)
        discarded_parts: List[str] = []
        value = normalize_import_value(
            raw_value,
            field.data_type,
            field.options_text,
            field.header,
            discarded_parts=discarded_parts,
        )
        for discarded in discarded_parts:
            add_import_value_issue(
                issues,
                source_row,
                config,
                stage_name,
                field.header,
                field.data_element_name,
                field.data_element_id,
                discarded,
                invalid_value_reason(field.data_type, field.options_text),
            )
        if raw_value and not value and not discarded_parts:
            add_import_value_issue(
                issues,
                source_row,
                config,
                stage_name,
                field.header,
                field.data_element_name,
                field.data_element_id,
                raw_value,
                invalid_value_reason(field.data_type, field.options_text),
            )
        if not value:
            continue
        if field.data_element_id in data_value_fields:
            for dv in data_values:
                if dv["dataElement"] == field.data_element_id:
                    dv["value"] = value
                    break
        else:
            data_values.append({"dataElement": field.data_element_id, "value": value})
        data_value_fields[field.data_element_id] = {
            "column": field.header,
            "field_name": field.data_element_name,
        }
    return data_values, data_value_fields


def build_stage_payloads(
    config: ProgramConfig,
    row: Dict[str, str],
    default_date: str,
    issues: Optional[List[ImportValueIssue]] = None,
) -> List[Dict[str, object]]:
    repeated_by_stage: Dict[str, List[Dict[str, Any]]] = {}
    raw_rep = str(row.get("_repeatable_stage_events_json") or "").strip()
    if raw_rep.startswith("{"):
        try:
            loaded = json.loads(raw_rep)
            if isinstance(loaded, dict):
                repeated_by_stage = {
                    str(k): v for k, v in loaded.items() if isinstance(v, list) and v
                }
        except Exception:
            repeated_by_stage = {}

    payloads: List[Dict[str, object]] = []
    for stage_name, stage_fields in config.stages.items():
        if not stage_fields:
            continue
        stage_id = stage_fields[0].stage_id
        is_repeatable = bool(config.stage_repeatable.get(stage_id, stage_fields[0].repeatable))

        # Structured repeatable events (e.g. multiple Bahmni Drug Orders, Partograph hours, multi-day Labs)
        if is_repeatable and stage_name in repeated_by_stage:
            header_to_field = {f.header: f for f in stage_fields}
            built_for_stage: List[Dict[str, object]] = []
            for rep_entry in repeated_by_stage[stage_name]:
                if not isinstance(rep_entry, dict):
                    continue
                ev_fields = rep_entry.get("fields")
                if not isinstance(ev_fields, dict) or not ev_fields:
                    continue
                # Carry Record ID / org_unit / program / visit_date for issue logging & date inference
                scoped_row: Dict[str, str] = {
                    "Record ID": str(row.get("Record ID") or ""),
                    "org_unit": str(row.get("org_unit") or ""),
                    "program": str(row.get("program") or ""),
                    "visit_date": str(row.get("visit_date") or ""),
                }
                for fk, fv in ev_fields.items():
                    scoped_row[str(fk)] = str(fv or "")
                data_values, data_value_fields = _build_event_values_for_stage(
                    config, stage_name, stage_fields, scoped_row, issues
                )
                if not data_values:
                    continue
                dv_by_uid = {dv["dataElement"]: dv["value"] for dv in data_values}
                match_keys: List[Tuple[str, str]] = []
                for pair in rep_entry.get("match_headers") or []:
                    if not isinstance(pair, (list, tuple)) or len(pair) < 2:
                        continue
                    mh_hdr = str(pair[0] or "")
                    mf = header_to_field.get(mh_hdr)
                    if mf and mf.data_element_id in dv_by_uid:
                        match_keys.append((mf.data_element_id, str(dv_by_uid[mf.data_element_id])))

                raw_ev_dt = normalize_date(str(rep_entry.get("eventDate") or ""))
                explicit_date = raw_ev_dt if re.fullmatch(r"\d{4}-\d{2}-\d{2}", raw_ev_dt) else ""
                stage_date = explicit_date or infer_stage_date(stage_fields, scoped_row, default_date)
                ev_payload: Dict[str, object] = {
                    "stage_name": stage_name,
                    "programStage": stage_id,
                    "repeatable": True,
                    "eventDate": stage_date or default_date,
                    "dataValues": data_values,
                    "data_value_fields": data_value_fields,
                }
                if match_keys:
                    ev_payload["match_keys"] = match_keys
                built_for_stage.append(ev_payload)

            if built_for_stage:
                payloads.extend(built_for_stage)
                continue

        data_values, data_value_fields = _build_event_values_for_stage(
            config, stage_name, stage_fields, row, issues
        )
        if not data_values:
            continue

        stage_date = infer_stage_date(stage_fields, row, default_date)
        payloads.append(
            {
                "stage_name": stage_name,
                "programStage": stage_id,
                "repeatable": is_repeatable,
                "eventDate": stage_date or default_date,
                "dataValues": data_values,
                "data_value_fields": data_value_fields,
            }
        )
    return payloads


DISCHARGE_COMPULSORY_DE_BY_STAGE: Dict[str, Tuple[str, ...]] = {
    "DLVsIxjhwMj": ("yqemWQzbYE6", "TjQOcW6tm8k"),  # Maternal Discharge Summary: Date + Condition of Discharge
    "CbH1hYxJdL7": ("ZkeSH8X8MKK", "XITh8vyfqaR"),  # Neonatal Discharge care form: Weight + Newborn status
}


def resolve_enrollment_completion_status(
    config: ProgramConfig,
    stage_payloads: Sequence[Dict[str, object]],
    existing_tei: Optional[Dict[str, Any]] = None,
) -> str:
    """Return 'COMPLETED' if already completed or all compulsory discharge fields are filled, else 'ACTIVE'."""
    existing_enrollment = None
    if existing_tei:
        for enr in existing_tei.get("enrollments") or []:
            if str(enr.get("program") or "").split("/")[-1] == config.program_uid or (
                isinstance(enr.get("program"), dict) and enr["program"].get("id") == config.program_uid
            ):
                existing_enrollment = enr
                break

    if existing_enrollment and str(existing_enrollment.get("status") or "").strip().upper() == "COMPLETED":
        return "COMPLETED"

    target_stage_id = ""
    for stage_id in DISCHARGE_COMPULSORY_DE_BY_STAGE:
        if stage_id in config.stage_ids.values():
            target_stage_id = stage_id
            break
    if not target_stage_id:
        low_prog = f"{config.program_label} {config.program_uid}".casefold()
        if "maternal" in low_prog or "aloraifnkng" in low_prog:
            target_stage_id = "DLVsIxjhwMj"
        elif "neonatal" in low_prog or "qyjk" in low_prog:
            target_stage_id = "CbH1hYxJdL7"

    if not target_stage_id:
        return "ACTIVE"

    required_des = DISCHARGE_COMPULSORY_DE_BY_STAGE.get(target_stage_id, ())
    if not required_des:
        return "ACTIVE"

    filled_des: Dict[str, str] = {}
    if existing_enrollment:
        for ev in existing_enrollment.get("events") or []:
            ev_stage = ev.get("programStage")
            ev_stage_id = ev_stage.get("id") if isinstance(ev_stage, dict) else str(ev_stage or "").strip()
            if ev_stage_id == target_stage_id:
                for dv in ev.get("dataValues") or []:
                    de_id = str(dv.get("dataElement") or "").strip()
                    val = str(dv.get("value") if dv.get("value") is not None else "").strip()
                    if de_id and val:
                        filled_des[de_id] = val

    for sp in stage_payloads:
        if str(sp.get("programStage") or "").strip() == target_stage_id:
            for dv in sp.get("dataValues") or []:  # type: ignore[union-attr]
                de_id = str(dv.get("dataElement") or "").strip()
                val = str(dv.get("value") if dv.get("value") is not None else "").strip()
                if de_id and val:
                    filled_des[de_id] = val

    if all(de_id in filled_des and str(filled_des[de_id]).strip() != "" for de_id in required_des):
        return "COMPLETED"
    return "ACTIVE"
