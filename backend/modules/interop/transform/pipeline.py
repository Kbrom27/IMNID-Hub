from __future__ import annotations

import csv
import logging
import re
from collections import OrderedDict
from itertools import chain
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple, TYPE_CHECKING

logger = logging.getLogger(__name__)

if TYPE_CHECKING:
    from backend.modules.interop.core.context import PipelineContext

try:
    from config import (
        CONTEXT_COLUMNS,
        MATERNAL_COMPUTED_DIAGNOSIS_HEADERS,
        MATERNAL_DIAGNOSIS_SOURCE_HEADERS,
        MATERNAL_PROGRAM,
        NEONATAL_PROGRAM,
        PROGRAM_SPECS,
        SPECIAL_COLUMNS,
        is_patient_eligible_for_program,
    )
except ImportError:
    from backend.modules.interop.config import (
        CONTEXT_COLUMNS,
        MATERNAL_COMPUTED_DIAGNOSIS_HEADERS,
        MATERNAL_DIAGNOSIS_SOURCE_HEADERS,
        MATERNAL_PROGRAM,
        NEONATAL_PROGRAM,
        PROGRAM_SPECS,
        SPECIAL_COLUMNS,
        is_patient_eligible_for_program,
    )

try:
    from o3app.config import normalize_o3_record_id_for_facility
except ImportError:
    from backend.modules.interop.o3app.config import normalize_o3_record_id_for_facility

try:
    from models import MappingField
except ImportError:
    from backend.modules.interop.models import MappingField

try:
    from transform.investigations import (
        NEONATAL_INVESTIGATION_HEADERS,
        apply_neonatal_investigation_transform,
    )
    from transform.mapping import load_program_fields
    from transform.matcher import (
        build_target_field_index,
        order_mapping_fields,
        order_mapping_fields_from_index,
        resolve_program_sources,
        select_mapping_field,
    )
    from transform.normalizers import normalize_tracker_value
except ImportError:
    from backend.modules.interop.transform.investigations import (
        NEONATAL_INVESTIGATION_HEADERS,
        apply_neonatal_investigation_transform,
    )
    from backend.modules.interop.transform.mapping import load_program_fields
    from backend.modules.interop.transform.matcher import (
        build_target_field_index,
        order_mapping_fields,
        order_mapping_fields_from_index,
        resolve_program_sources,
        select_mapping_field,
    )
    from backend.modules.interop.transform.normalizers import normalize_tracker_value

try:
    from transform.bahmni_builtins import (
        REPEATED_EVENTS_COL,
        apply_maternal_builtin_diagnosis_transform,
        apply_maternal_laboratory_transform,
        apply_maternal_medication_orders_transform,
        apply_maternal_partograph_transform,
    )
except ImportError:
    from backend.modules.interop.transform.bahmni_builtins import (
        REPEATED_EVENTS_COL,
        apply_maternal_builtin_diagnosis_transform,
        apply_maternal_laboratory_transform,
        apply_maternal_medication_orders_transform,
        apply_maternal_partograph_transform,
    )

try:
    from utils import (
        blank_to_empty,
        deduplicate,
        normalize_label,
        raise_csv_field_limit,
    )
except ImportError:
    from backend.modules.interop.utils import (
        blank_to_empty,
        deduplicate,
        normalize_label,
        raise_csv_field_limit,
    )


DIAGNOSIS_METADATA_VALUES = {
    "primary", "secondary", "confirmed", "presumed", "false", "true",
}
UUID_PATTERN = __import__("re").compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$",
    __import__("re").IGNORECASE,
)
DIAGNOSIS_OBSTETRIC_COMPLICATIONS_HEADER = "Diagnosis :: Obstetric complications"
DIAGNOSIS_AMNIOTIC_FLUID_HEADER = "Diagnosis :: Amniotic fluid abnormalities"
DIAGNOSIS_OBSTETRIC_COMPLICATIONS_OTHER_HEADER = "Diagnosis :: Obstetric complications Others"


def is_diagnosis_metadata_value(value: str) -> bool:
    import re
    cleaned = str(value or "").strip()
    if not cleaned:
        return True
    normalized = normalize_label(cleaned)
    return normalized in DIAGNOSIS_METADATA_VALUES or bool(UUID_PATTERN.fullmatch(cleaned))


def split_diagnosis_values(raw_value: str) -> List[str]:
    values: List[str] = []
    for part in str(raw_value or "").split(" | "):
        value = blank_to_empty(part)
        if not value or is_diagnosis_metadata_value(value):
            continue
        values.append(value)
    return values


def get_maternal_diagnosis_source(row: Dict[str, str]) -> str:
    for header in MATERNAL_DIAGNOSIS_SOURCE_HEADERS:
        value = row.get(header, "")
        if blank_to_empty(value):
            return value
    return ""


def append_deduped(values: List[str], value: str) -> None:
    if value and value not in values:
        values.append(value)


def map_maternal_diagnosis_values(raw_value: str) -> tuple[str, str, str]:
    import re

    obstetric_complications: List[str] = []
    amniotic_fluid_abnormalities: List[str] = []
    other_values: List[str] = []

    for value in split_diagnosis_values(raw_value):
        normalized = normalize_label(value)
        recognized = False

        if re.search(r"\bgdm\b", normalized):
            append_deduped(obstetric_complications, "GDM")
            recognized = True
        if re.search(r"\baph\b", normalized):
            append_deduped(obstetric_complications, "APH")
            recognized = True
        if re.search(r"\bprom\b", normalized):
            append_deduped(obstetric_complications, "PROM")
            recognized = True
        if "oligohydramnio" in normalized:
            append_deduped(obstetric_complications, "Amniotic fluid abnormalities")
            append_deduped(amniotic_fluid_abnormalities, "Oligohydramnios")
            recognized = True
        if "polyhydramnio" in normalized:
            append_deduped(obstetric_complications, "Amniotic fluid abnormalities")
            append_deduped(amniotic_fluid_abnormalities, "Polyhydramnios")
            recognized = True

        if not recognized:
            append_deduped(other_values, value)

    if other_values:
        append_deduped(obstetric_complications, "Others (specify)")

    return (
        ";".join(obstetric_complications),
        ";".join(amniotic_fluid_abnormalities),
        "; ".join(other_values),
    )


def apply_maternal_diagnosis_transform(
    transformed_row: "OrderedDict[str, str]",
    source_row: Dict[str, str],
) -> None:
    raw_diagnoses = get_maternal_diagnosis_source(source_row)
    if not blank_to_empty(raw_diagnoses):
        return

    complications, amniotic_abnormalities, others = map_maternal_diagnosis_values(raw_diagnoses)
    transformed_row[DIAGNOSIS_OBSTETRIC_COMPLICATIONS_HEADER] = complications
    transformed_row[DIAGNOSIS_AMNIOTIC_FLUID_HEADER] = amniotic_abnormalities
    transformed_row[DIAGNOSIS_OBSTETRIC_COMPLICATIONS_OTHER_HEADER] = others


def transform_rows(
    input_path: Path,
    output_path: Path,
    progress_callback=None,
    pipeline_ctx: Optional["PipelineContext"] = None,
    log_callback=None,
) -> tuple[int, Dict[str, int], Dict[str, List[str]]]:
    try:
        from config import normalize_program_value
    except ImportError:
        from backend.modules.interop.config import normalize_program_value

    raise_csv_field_limit()
    if pipeline_ctx is not None:
        pipeline_ctx.check_cancelled()

    # Detect input encoding gracefully (UTF-8 with optional BOM, fallback to cp1252/replacement)
    input_encoding = "utf-8-sig"
    try:
        with input_path.open("r", newline="", encoding="utf-8-sig") as _probe:
            _probe.read(65536)
    except UnicodeDecodeError:
        input_encoding = "cp1252"

    with input_path.open("r", newline="", encoding=input_encoding, errors="replace") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames is None:
            raise RuntimeError("The selected CSV file does not have a header row.")
        input_headers = reader.fieldnames
        required_columns = [column for column in SPECIAL_COLUMNS if column not in input_headers]
        if required_columns:
            missing_text = ", ".join(required_columns)
            raise RuntimeError(
                f"The export file is missing required column(s): {missing_text}. "
                "Please export again with the updated OpenMRS exporter."
            )

        first_row = next(reader, None)
        if first_row is None:
            output_path.parent.mkdir(parents=True, exist_ok=True)
            with output_path.open("w", newline="", encoding="utf-8") as empty_handle:
                writer = csv.DictWriter(
                    empty_handle,
                    fieldnames=SPECIAL_COLUMNS,
                    quoting=csv.QUOTE_ALL,
                )
                writer.writeheader()
            return 0, {MATERNAL_PROGRAM: 0, NEONATAL_PROGRAM: 0, "skipped": 0}, {}

        selected_program = (
            pipeline_ctx.program
            if pipeline_ctx is not None
            else normalize_program_value(first_row.get("program", ""))
        )
        if pipeline_ctx is None and selected_program not in PROGRAM_SPECS:
            raise RuntimeError(
                "The first data row has an unknown program value: "
                f"{first_row.get('program', '')!r}."
            )
        program_fields = load_program_fields([selected_program], pipeline_ctx=pipeline_ctx)
        resolved_fields, missing_fields = resolve_program_sources(
            program_fields,
            input_headers,
            [selected_program],
            pipeline_ctx=pipeline_ctx,
        )
        # Pre-index resolved fields by target_header for O(1) per-cell dispatch
        target_indexes = {
            prog: build_target_field_index(fields)
            for prog, fields in resolved_fields.items()
        }
        val_map_path = pipeline_ctx.value_mapping_path if pipeline_ctx is not None else None

        rows_to_write: List[OrderedDict[str, str]] = []
        counts = {MATERNAL_PROGRAM: 0, NEONATAL_PROGRAM: 0, "skipped": 0}
        ordered_target_headers = deduplicate(
            field.target_header for field in program_fields[selected_program]
        )
        if selected_program == MATERNAL_PROGRAM:
            ordered_target_headers = deduplicate(
                tuple(ordered_target_headers) + MATERNAL_COMPUTED_DIAGNOSIS_HEADERS
            )
        elif selected_program == NEONATAL_PROGRAM:
            ordered_target_headers = deduplicate(
                tuple(ordered_target_headers) + tuple(NEONATAL_INVESTIGATION_HEADERS)
            )

        all_input_rows = [first_row] + list(reader)
        total_input_rows = len(all_input_rows)
        if progress_callback:
            progress_callback(0, total_input_rows, f"Transforming {total_input_rows} row(s)...")

        # Load standard terminology lookup and compile regex ONCE per transform run (not per row)
        try:
            from backend.modules.interop.terminology import build_terminology_lookup, normalize_code_system
            _term_lookup = build_terminology_lookup()
        except Exception:
            _term_lookup = {}
            normalize_code_system = lambda s: str(s or "").upper()  # noqa: E731
        _code_tag_re = re.compile(r"\[(CIEL|LOINC|SNOMED-CT|SNOMED|ICD-10|ICD-11):([^\]]+)\]", re.IGNORECASE)

        for row_idx, row in enumerate(all_input_rows, start=1):
            if pipeline_ctx is not None:
                pipeline_ctx.check_cancelled()
            try:
                program_value = normalize_program_value(row.get("program", ""))
                gender = row.get("gender", "")
                age = row.get("age")
                if not is_patient_eligible_for_program(
                    gender=gender,
                    age_val=age,
                    program_value=program_value,
                    birthdate=row.get("birth_date") or row.get("birthdate"),
                    visit_date=row.get("visit_date"),
                ):
                    counts["skipped"] += 1
                    continue
                if program_value in (MATERNAL_PROGRAM, NEONATAL_PROGRAM):
                    from backend.modules.hmis.eligibility import has_required_form_in_row
                    if not has_required_form_in_row(row, program_value):
                        counts["skipped"] += 1
                        continue
                if program_value not in resolved_fields:
                    counts["skipped"] += 1
                    continue

                row_org_unit = blank_to_empty(row.get("org_unit", ""))
                prog_target_index = target_indexes[program_value]

                transformed_row: OrderedDict[str, str] = OrderedDict()
                is_o3_ctx = bool(pipeline_ctx is not None and pipeline_ctx.is_o3)
                for column in SPECIAL_COLUMNS:
                    col_val = blank_to_empty(row.get(column, ""))
                    if is_o3_ctx and column == "Record ID":
                        col_val = normalize_o3_record_id_for_facility(row_org_unit, col_val)
                    transformed_row[column] = col_val
                for column in CONTEXT_COLUMNS:
                    if column in input_headers:
                        transformed_row[column] = blank_to_empty(row.get(column, ""))
                if "Mother Record ID" in input_headers:
                    mom_rec = blank_to_empty(row.get("Mother Record ID", ""))
                    if is_o3_ctx:
                        mom_rec = normalize_o3_record_id_for_facility(row_org_unit, mom_rec)
                    transformed_row["Mother Record ID"] = mom_rec
                for target_header in ordered_target_headers:
                    transformed_row[target_header] = ""

                _term_by_de: Dict[str, Tuple[str, Dict[str, Any]]] = {}
                if _term_lookup:
                    for col_h, col_v in row.items():
                        val_s = str(col_v or "").strip()
                        if not val_s:
                            continue
                        m_code = _code_tag_re.search(str(col_h or ""))
                        if m_code:
                            raw_b = _term_lookup.get((normalize_code_system(m_code.group(1)), m_code.group(2).strip()))
                            bindings_list = raw_b if isinstance(raw_b, list) else ([raw_b] if isinstance(raw_b, dict) else [])
                            for b in bindings_list:
                                if b and b.get("dhis2_data_element_uid"):
                                    _term_by_de[b["dhis2_data_element_uid"]] = (val_s, b)

                for target_header in ordered_target_headers:
                    source_fields = order_mapping_fields_from_index(
                        prog_target_index,
                        row_org_unit,
                        target_header,
                    )
                    if not source_fields:
                        continue

                    raw_value = ""
                    selected_field = source_fields[0]
                    for field in source_fields:
                        candidate_value = str(row.get(field.source_header, "") or "").strip()
                        if candidate_value:
                            raw_value = candidate_value
                            selected_field = field
                            break

                    if not raw_value and _term_by_de:
                        # Fallback: match DHIS2 UID or exact normalized field name via standard terminology binding
                        th_low = target_header.lower()
                        th_field_low = target_header.split(" :: ", 1)[-1].strip().lower()
                        for de_uid, (bound_val, binding_obj) in _term_by_de.items():
                            fname_low = str(binding_obj.get("dhis2_field_name") or "").strip().lower()
                            if de_uid.lower() in th_low or (fname_low and fname_low == th_field_low):
                                vmap = binding_obj.get("value_map") or {}
                                raw_value = str(vmap.get(bound_val, bound_val))
                                break

                    if not raw_value:
                        continue
                    transformed_row[target_header] = normalize_tracker_value(
                        raw_value=raw_value,
                        data_type=selected_field.data_type,
                        options_text=selected_field.options_text,
                        target_header=selected_field.target_header,
                        program=program_value,
                        value_mapping_path=val_map_path,
                    )

                repeatable_events: Dict[str, List[Dict[str, Any]]] = {}
                if program_value == MATERNAL_PROGRAM:
                    apply_maternal_builtin_diagnosis_transform(transformed_row, row)
                    apply_maternal_medication_orders_transform(transformed_row, row, repeatable_events)
                    apply_maternal_laboratory_transform(transformed_row, row, repeatable_events)
                    apply_maternal_partograph_transform(transformed_row, row, repeatable_events)
                elif program_value == NEONATAL_PROGRAM:
                    apply_neonatal_investigation_transform(transformed_row, row, repeatable_events=repeatable_events)

                if repeatable_events:
                    import json as _json
                    transformed_row[REPEATED_EVENTS_COL] = _json.dumps(repeatable_events, ensure_ascii=False)

                rows_to_write.append(transformed_row)
                counts[program_value] += 1
            except Exception as exc:
                counts["skipped"] += 1
                msg = f"Warning: skipped malformed row #{row_idx} during transform: {exc}"
                logger.warning(msg)
                cb = log_callback or (getattr(pipeline_ctx, "log_callback", None) if pipeline_ctx is not None else None)
                if cb:
                    cb(msg)
            if progress_callback and (row_idx == total_input_rows or row_idx == 1 or row_idx % 25 == 0):
                progress_callback(
                    row_idx,
                    total_input_rows,
                    f"Transformed {row_idx}/{total_input_rows} patient(s)...",
                )

    import os
    import tempfile

    output_path.parent.mkdir(parents=True, exist_ok=True)
    extra_context = [column for column in CONTEXT_COLUMNS if any(column in row for row in rows_to_write)]
    if any("Mother Record ID" in row for row in rows_to_write):
        extra_context.append("Mother Record ID")
    if any(REPEATED_EVENTS_COL in row for row in rows_to_write):
        extra_context.append(REPEATED_EVENTS_COL)
    tmp_fd, tmp_name = tempfile.mkstemp(prefix=f".{output_path.stem}_", suffix=".tmp", dir=str(output_path.parent))
    try:
        with os.fdopen(tmp_fd, "w", newline="", encoding="utf-8") as out_handle:
            writer = csv.DictWriter(
                out_handle,
                fieldnames=SPECIAL_COLUMNS + extra_context + ordered_target_headers,
                quoting=csv.QUOTE_ALL,
            )
            writer.writeheader()
            writer.writerows(rows_to_write)
        os.chmod(tmp_name, 0o644)
        os.replace(tmp_name, output_path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise

    return len(rows_to_write), counts, missing_fields
