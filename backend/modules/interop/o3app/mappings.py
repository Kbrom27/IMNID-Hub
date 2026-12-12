from __future__ import annotations

import csv
import re
import zipfile
from difflib import SequenceMatcher
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

try:
    from o3app.config import (
        HEADER_SEPARATOR,
        MATERNAL_PROGRAM,
        NEONATAL_PROGRAM,
        O3_METADATA_PATH,
        RESOURCES_DIR,
        WORKSPACE_METADATA_PATH,
        normalize_stage_name,
    )
    from o3app.schemas import Form, FormRegistry, load_forms_from_directories
    from o3app.utils import (
        find_mapping_header,
        is_mapping_source_column,
        normalize_label,
        read_xlsx_rows,
        row_to_dict,
    )
except ImportError:
    from backend.modules.interop.o3app.config import (
        HEADER_SEPARATOR,
        MATERNAL_PROGRAM,
        NEONATAL_PROGRAM,
        O3_METADATA_PATH,
        RESOURCES_DIR,
        WORKSPACE_METADATA_PATH,
        normalize_stage_name,
    )
    from backend.modules.interop.o3app.schemas import Form, FormRegistry, load_forms_from_directories
    from backend.modules.interop.o3app.utils import (
        find_mapping_header,
        is_mapping_source_column,
        normalize_label,
        read_xlsx_rows,
        row_to_dict,
    )

DEFAULT_O3_OUTPUT_DIR = RESOURCES_DIR / "O3"

MATERNAL_SCHEMA_DIR = "Maternal Inpatient Data"
NEONATAL_SCHEMA_DIR = "Neonatal Care Form"

DEFAULT_DICTIONARY_JSON = O3_METADATA_PATH if O3_METADATA_PATH.is_file() else WORKSPACE_METADATA_PATH
DEFAULT_MATERNAL_DICTIONARY = DEFAULT_DICTIONARY_JSON if DEFAULT_DICTIONARY_JSON.is_file() else RESOURCES_DIR / "MID data disctionary.xlsx"
DEFAULT_NEONATAL_DICTIONARY = DEFAULT_DICTIONARY_JSON if DEFAULT_DICTIONARY_JSON.is_file() else RESOURCES_DIR / "NCF data disctionary.xlsx"

MATERNAL_MAPPING_FILENAME = "EMR-DHIS2 Tracker O3 Maternal Mapping.xlsx"
NEONATAL_MAPPING_FILENAME = "EMR-DHIS2 Tracker O3 Neonatal Mapping.xlsx"
VALUE_MAPPING_FILENAME = "EMR-DHIS2 Tracker O3 Value Mappings.csv"

VALUE_MAPPING_COLUMNS = [
    "program",
    "target_header",
    "stage_name",
    "data_element_name",
    "source_value",
    "dhis2_value",
    "transform",
    "notes",
    "org_unit",
    "source_concept_name",
    "source_concept_uuid",
]

MAPPING_HEADERS = [
    "DHIS2 Program Stage Name",
    "EMR Concept Name",
    "DHIS2 Data Element Name",
]

O3_TEA_SOURCE_COLUMNS = {
    "mother record id": "Record ID",
    "neonate record id": "Record ID",
    "record id": "Record ID",
    "mother first name": "first_name",
    "mothers first name": "first_name",
    "mother father name": "family_name",
    "mothers father name": "family_name",
    "mother grandfather name": "family_name",
    "mothers grandfather name": "family_name",
    "age": "age",
    "maternal age": "age",
    "education level": "education_details",
    "occupation": "occupation",
    "mother phone number": "primary_contact",
    "mothers phone number": "primary_contact",
    "mrn": "patient_id",
    "mother adress": "address1",
    "mothers adress": "address1",
    "mothers address": "address1",
    "neonate first name": "first_name",
    "neonate last name": "family_name",
    "neonate mrn": "patient_id",
    "neonate sex": "gender",
}

# Trailing tokens added by DHIS2 dictionary to disambiguate the same concept
# across forms (e.g. "Dose n", "Abortion (Induced) ref", "Reason for referral
# adm", "Temperature ref prog", "Temperature kmc f", "Date APH",
# "Blood pressure diastolic DMP"). They are stripped when fuzzy-matching O3
# question labels against dictionary data element names.
DATA_ELEMENT_DISAMBIGUATOR_TOKENS = {"n", "ref", "prog", "adm", "f", "aph", "dmp"}


def strip_data_element_disambiguators(name: str) -> str:
    parts = str(name or "").split()
    while parts and parts[-1].casefold() in DATA_ELEMENT_DISAMBIGUATOR_TOKENS:
        parts.pop()
    return " ".join(parts)


def escape_xml(value: str) -> str:
    return (
        value.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
        .replace("'", "&apos;")
    )


def _sheet_xml(rows: Sequence[Sequence[str]]) -> str:
    sheet_rows: List[str] = []
    for row_index, row in enumerate(rows, start=1):
        cells = []
        for column_index, value in enumerate(row):
            column_letter = _column_letter(column_index)
            cell_ref = f"{column_letter}{row_index}"
            text = escape_xml(str(value or ""))
            cells.append(
                f'<c r="{cell_ref}" t="inlineStr"><is><t xml:space="preserve">{text}</t></is></c>'
            )
        sheet_rows.append(f'<row r="{row_index}">{"".join(cells)}</row>')

    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f'<sheetData>{"".join(sheet_rows)}</sheetData></worksheet>'
    )


def write_xlsx_sheets(path: Path, sheets: Sequence[Tuple[str, Sequence[Sequence[str]]]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)

    sheet_count = len(sheets)
    sheet_xmls = [_sheet_xml(rows) for _name, rows in sheets]
    sheet_names = [escape_xml(name) for name, _rows in sheets]

    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        + "".join(
            f'<Override PartName="/xl/worksheets/sheet{index}.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
            for index in range(1, sheet_count + 1)
        )
        + "</Types>"
    )

    root_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
        'Target="xl/workbook.xml"/>'
        "</Relationships>"
    )

    sheet_defs = "".join(
        f'<sheet name="{sheet_names[index]}" sheetId="{index + 1}" r:id="rId{index + 1}"/>'
        for index in range(sheet_count)
    )
    workbook_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        f"<sheets>{sheet_defs}</sheets></workbook>"
    )

    rels_defs = "".join(
        f'<Relationship Id="rId{index + 1}" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
        f'Target="worksheets/sheet{index + 1}.xml"/>'
        for index in range(sheet_count)
    )
    workbook_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        f"{rels_defs}</Relationships>"
    )

    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", content_types)
        archive.writestr("_rels/.rels", root_rels)
        archive.writestr("xl/workbook.xml", workbook_xml)
        archive.writestr("xl/_rels/workbook.xml.rels", workbook_rels)
        for index, sheet_xml in enumerate(sheet_xmls, start=1):
            archive.writestr(f"xl/worksheets/sheet{index}.xml", sheet_xml)


def write_xlsx_rows(path: Path, rows: Sequence[Sequence[str]]) -> None:
    write_xlsx_sheets(path, [("Mapping", rows)])


def _column_letter(index: int) -> str:
    letters = ""
    index = index + 1
    while index:
        index, remainder = divmod(index - 1, 26)
        letters = chr(65 + remainder) + letters
    return letters


def load_dictionary_fields(path: Path, program_value: str = "") -> Dict[str, Dict[str, Dict[str, str]]]:
    if path.suffix.lower() == ".json":
        import json
        with path.open("r", encoding="utf-8") as f:
            meta = json.load(f)
        de_map = {de["id"]: de for de in meta.get("dataElements", [])}
        stage_map = {ps["id"]: ps for ps in meta.get("programStages", [])}
        opt_lookup = {o["id"]: o for o in meta.get("options", [])}
        optset_map = {os["id"]: os for os in meta.get("optionSets", [])}

        ALLOWED_PROGRAM_IDS = {"aLoraiFNkng", "QYJKpoUeg9F"}
        ALLOWED_PROGRAM_NAMES = {"maternal inpatient data", "neonatal care form"}
        prog = None
        target_name = program_value.split("/")[0].strip().lower() if program_value else ""
        target_id = program_value.split("/")[1].strip() if "/" in program_value else ""
        for p in meta.get("programs", []):
            p_id = p.get("id", "")
            p_name = p.get("name", "").lower()
            if p_id not in ALLOWED_PROGRAM_IDS and not any(allowed in p_name for allowed in ALLOWED_PROGRAM_NAMES):
                continue
            if target_id and p_id == target_id:
                prog = p
                break
            if target_name and (target_name in p_name or p_name in target_name):
                prog = p
                break
        if not prog:
            return {}

        stages: Dict[str, Dict[str, Dict[str, str]]] = {}
        for ps_ref in prog.get("programStages", []):
            stage = stage_map.get(ps_ref["id"], {})
            stage_name = normalize_stage_name(stage.get("name", ""))
            if not stage_name:
                continue
            stages[stage_name] = {}
            for ps_de in stage.get("programStageDataElements", []):
                de_id = ps_de.get("dataElement", {}).get("id")
                de = de_map.get(de_id, {})
                name = de.get("name", "").strip()
                if not name:
                    continue
                form_name = de.get("formName", "") or name
                data_type = de.get("valueType", "")
                opt_set = de.get("optionSet")
                options_str = ""
                if opt_set:
                    os_obj = optset_map.get(opt_set.get("id"), {})
                    opt_parts = []
                    for o_ref in os_obj.get("options", []):
                        o_obj = opt_lookup.get(o_ref.get("id"), {})
                        c = str(o_obj.get("code") or "").strip()
                        n = str(o_obj.get("name") or "").strip()
                        if c and n and c != n:
                            opt_parts.append(f"{c}:{n}")
                        elif c or n:
                            opt_parts.append(c or n)
                    options_str = "; ".join(opt_parts)
                stages[stage_name][name] = {
                    "data_element_id": de_id,
                    "form_name": form_name,
                    "data_type": data_type,
                    "options_text": options_str,
                }

        tea_lookup = {tea["id"]: tea for tea in meta.get("trackedEntityAttributes", [])}
        tea_stage: Dict[str, Dict[str, str]] = {}
        for p_tea in prog.get("programTrackedEntityAttributes", []):
            tea_ref = p_tea.get("trackedEntityAttribute", {})
            t_id = tea_ref.get("id", "")
            full_tea = tea_lookup.get(t_id, {})
            t_name = full_tea.get("name") or tea_ref.get("name") or p_tea.get("displayName") or ""
            for prefix in ("neonatal care form", "maternal inpatient data"):
                if t_name.lower().startswith(prefix):
                    t_name = t_name[len(prefix):].strip()
            if not t_name:
                continue

            form_name = full_tea.get("formName") or t_name
            data_type = full_tea.get("valueType") or tea_ref.get("valueType", "TEXT")
            opt_set = full_tea.get("optionSet") or tea_ref.get("optionSet")
            options_str = ""
            if opt_set:
                os_obj = optset_map.get(opt_set.get("id"), {})
                opt_parts = []
                for o_ref in os_obj.get("options", []):
                    o_obj = opt_lookup.get(o_ref.get("id"), {})
                    c = str(o_obj.get("code") or "").strip()
                    n = str(o_obj.get("name") or "").strip()
                    if c and n and c != n:
                        opt_parts.append(f"{c}:{n}")
                    elif c or n:
                        opt_parts.append(c or n)
                options_str = "; ".join(opt_parts)

            tea_stage[t_name] = {
                "data_element_id": t_id,
                "form_name": form_name,
                "data_type": data_type,
                "options_text": options_str,
            }
        stages["Tracked Entity Attributes"] = tea_stage
        return stages

    rows = read_xlsx_rows(path)
    if not rows:
        raise RuntimeError(f"No rows were found in {path.name}.")
    headers = rows[0]
    stages: Dict[str, Dict[str, Dict[str, str]]] = {}
    for row in rows[1:]:
        item = row_to_dict(row, headers)
        stage_name = normalize_stage_name(str(item.get("Stage Name", "")).strip())
        data_element_name = str(item.get("Data Element Name", "")).strip()
        if not stage_name or not data_element_name:
            continue
        stages.setdefault(stage_name, {})[data_element_name] = {
            "data_element_id": str(item.get("Data Element ID", "")).strip(),
            "form_name": str(item.get("Form Name", "")).strip(),
            "data_type": str(item.get("Data Type", "")).strip(),
            "options_text": str(item.get("Options", "")).strip(),
        }
    return stages


def match_stage_name(form_name: str, dictionary_stages: Dict[str, Dict[str, Dict[str, str]]]) -> str:
    try:
        from backend.core.form_naming import form_label_variants
    except ImportError:
        form_label_variants = lambda s, **_kw: [str(s or "").strip()]  # noqa: E731

    candidates = [
        normalize_label(normalize_stage_name(v))
        for v in form_label_variants(form_name)
    ]
    candidates = [c for c in dict.fromkeys(candidates) if c]
    if not candidates:
        return ""

    for normalized_form in candidates:
        for stage_name in dictionary_stages:
            if normalize_label(stage_name) == normalized_form:
                return stage_name

    aliases = {
        "maternal discharge summary": "discharge summary",
        "maternal medication administration record": "medication administration record",
        "maternal history": "maternal history",
        "history": "maternal history",
        "pain management": "pain management",
        "neonatal discharge care form": "discharge care form",
        "discharge care form": "discharge care form",
        "neonatal intervention sheet": "medication and intervention",
        "intervention sheet": "medication and intervention",
        "neonatal medication adminstration sheet": "medication and intervention",
        "medication adminstration sheet": "medication and intervention",
        "neonatal nurse followup sheet": "nurse followup sheet",
        "nurse followup sheet": "nurse followup sheet",
        "admission careform": "nicu admission careform",
        "progress care form": "nicu progress care form",
    }
    for normalized_form in candidates:
        alias = aliases.get(normalized_form)
        if alias:
            for stage_name in dictionary_stages:
                if normalize_label(stage_name) == alias:
                    return stage_name

    best_stage = ""
    best_score = 0.0
    for normalized_form in candidates:
        for stage_name in dictionary_stages:
            score = SequenceMatcher(None, normalized_form, normalize_label(stage_name)).ratio()
            if score > best_score:
                best_score = score
                best_stage = stage_name
    return best_stage if best_score >= 0.9 else ""



def _field_label_variants(name: str, field: Dict[str, str]) -> List[str]:
    variants = {name, strip_data_element_disambiguators(name)}
    form_name = str(field.get("form_name", "") or "").strip()
    if form_name:
        variants.add(form_name)
        variants.add(strip_data_element_disambiguators(form_name))
    return [variant for variant in variants if variant]


def match_data_element(
    question_label: str,
    stage_elements: Dict[str, Dict[str, str]],
) -> Tuple[str, Dict[str, str]]:
    normalized_label_text = normalize_label(question_label)
    if not normalized_label_text:
        return "", {}

    exact_matches = [
        name
        for name in stage_elements
        if normalize_label(name) == normalized_label_text
    ]
    if len(exact_matches) == 1:
        return exact_matches[0], stage_elements[exact_matches[0]]

    base_label = normalized_label_text.rstrip(":")
    if base_label != normalized_label_text:
        exact_matches = [name for name in stage_elements if normalize_label(name) == base_label]
        if len(exact_matches) == 1:
            return exact_matches[0], stage_elements[exact_matches[0]]

    form_matches = [
        name
        for name, field in stage_elements.items()
        if normalize_label(str(field.get("form_name", "") or "")) == normalized_label_text
    ]
    if len(form_matches) == 1:
        return form_matches[0], stage_elements[form_matches[0]]
    if base_label != normalized_label_text:
        form_matches = [
            name
            for name, field in stage_elements.items()
            if normalize_label(str(field.get("form_name", "") or "")) == base_label
        ]
        if len(form_matches) == 1:
            return form_matches[0], stage_elements[form_matches[0]]

    best_name = ""
    best_field = {}
    best_score = 0.0
    for name, field in stage_elements.items():
        for variant in _field_label_variants(name, field):
            score = SequenceMatcher(
                None, normalized_label_text, normalize_label(variant)
            ).ratio()
            if score > best_score:
                best_score = score
                best_name = name
                best_field = field
    if best_score >= 0.88:
        return best_name, best_field
    return "", {}


def parse_ordered_options(options_text: str) -> List[Tuple[str, str]]:
    options: List[Tuple[str, str]] = []
    for raw_option in str(options_text or "").split(";"):
        option = raw_option.strip()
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
        options.append((label or code, code))
    return options


def build_program_rows(
    forms: List[Form],
    dictionary_path: Path,
    program_value: str,
) -> Tuple[List[List[str]], List[Dict[str, str]]]:
    dictionary_stages = load_dictionary_fields(dictionary_path, program_value)

    mapping_rows: List[List[str]] = []
    value_rows: List[Dict[str, str]] = []
    seen_mappings = set()
    seen_values = set()

    for form in forms:
        stage_name = match_stage_name(form.name, dictionary_stages)
        if not stage_name:
            continue
        stage_elements = dictionary_stages[stage_name]

        for question in form.questions:
            if not question.label:
                continue
            data_element_name, data_element_field = match_data_element(
                question.label, stage_elements
            )
            if not data_element_name:
                continue

            source_name = f"{question.label} [{form.name}]"
            mapping_key = (stage_name, source_name, data_element_name)
            if mapping_key not in seen_mappings:
                seen_mappings.add(mapping_key)
                mapping_rows.append([stage_name, source_name, data_element_name])

            options_text = data_element_field.get("options_text", "")
            if not options_text or not question.answers:
                continue
            dhis2_options = parse_ordered_options(options_text)

            for answer in question.answers:
                if not answer.label or not answer.concept:
                    continue
                matched_option = _match_dhis2_option(answer.label, dhis2_options)
                if matched_option is None:
                    continue
                target_header = f"{stage_name}{HEADER_SEPARATOR}{data_element_name}"
                value_key = (program_value, target_header, answer.concept, answer.label)
                if value_key in seen_values:
                    continue
                seen_values.add(value_key)
                value_rows.append(
                    {
                        "program": program_value,
                        "target_header": target_header,
                        "stage_name": stage_name,
                        "data_element_name": data_element_name,
                        "source_value": answer.label,
                        "dhis2_value": matched_option,
                        "transform": "",
                        "notes": "",
                        "org_unit": "",
                        "source_concept_name": question.label,
                        "source_concept_uuid": question.concept,
                    }
                )

        for elem_name, elem_field in stage_elements.items():
            elem_lower = elem_name.casefold()
            stage_lower = stage_name.casefold()
            if elem_lower.endswith("event date") or elem_lower == f"{stage_lower} event date":
                event_key = (stage_name, f"Event Date [{form.name}]", elem_name)
                if event_key not in seen_mappings:
                    seen_mappings.add(event_key)
                    mapping_rows.append([stage_name, f"Event Date [{form.name}]", elem_name])
            elif elem_lower == "date of admission n":
                adm_key = (stage_name, f"Date of Admission [{form.name}]", elem_name)
                if adm_key not in seen_mappings:
                    seen_mappings.add(adm_key)
                    mapping_rows.append([stage_name, f"Date of Admission [{form.name}]", elem_name])
            elif elem_lower == "time of admission n":
                adm_time_key = (stage_name, f"Time of Admission [{form.name}]", elem_name)
                if adm_time_key not in seen_mappings:
                    seen_mappings.add(adm_time_key)
                    mapping_rows.append([stage_name, f"Time of Admission [{form.name}]", elem_name])
            elif elem_lower == "date and time of discharge":
                dis_key = (stage_name, f"Date and time of discharge [{form.name}]", elem_name)
                if dis_key not in seen_mappings:
                    seen_mappings.add(dis_key)
                    mapping_rows.append([stage_name, f"Date and time of discharge [{form.name}]", elem_name])
            elif elem_lower == "date progress":
                prg_key = (stage_name, f"Date progress [{form.name}]", elem_name)
                if prg_key not in seen_mappings:
                    seen_mappings.add(prg_key)
                    mapping_rows.append([stage_name, f"Date progress [{form.name}]", elem_name])
            elif elem_lower == "date of referral":
                ref_key = (stage_name, f"Date of referral [{form.name}]", elem_name)
                if ref_key not in seen_mappings:
                    seen_mappings.add(ref_key)
                    mapping_rows.append([stage_name, f"Date of referral [{form.name}]", elem_name])

    if program_value == NEONATAL_PROGRAM:
        maternal_pairs = [
            ("NICU Admission Careform", "Maternal MRN [NICU Admission Careform]", "Maternal MRN n"),
            ("NICU Admission Careform", "Maternal MRN n [NICU Admission Careform]", "Maternal MRN n"),
            ("NICU Admission Careform", "Mother’s Name [NICU Admission Careform]", "Mothers Name"),
            ("NICU Admission Careform", "Mother's Name [NICU Admission Careform]", "Mothers Name"),
            ("NICU Admission Careform", "Mothers Name [NICU Admission Careform]", "Mothers Name"),
            ("NICU Admission Careform", "Mother's Age [NICU Admission Careform]", "Mother's Age"),
            ("NICU Admission Careform", "Mother’s Age [NICU Admission Careform]", "Mother's Age"),
            ("NICU Admission Careform", "Last Name of Mother [NICU Admission Careform]", "Last Name of Mother:"),
            ("NICU Admission Careform", "Last Name of Mother: [NICU Admission Careform]", "Last Name of Mother:"),
            ("NICU Admission Careform", "Phone number [NICU Admission Careform]", "Phone number n"),
            ("NICU Admission Careform", "Phone Number 2: [NICU Admission Careform]", "Phone Number 2:"),
            ("NICU Admission Careform", "Mother's educational status [NICU Admission Careform]", "Mothers educational status"),
            ("NICU Admission Careform", "Mother's occupation [NICU Admission Careform]", "Mothers occupation"),
            ("NICU Admission Careform", "Mother's Religion [NICU Admission Careform]", "Mothers religion n"),
            ("NICU Admission Careform", "Region [NICU Admission Careform]", "Region"),
            ("NICU Admission Careform", "Zone [NICU Admission Careform]", "Address of the mother Zone"),
            ("NICU Admission Careform", "Wereda [NICU Admission Careform]", "Address of the mother Wereda"),
            ("NICU Admission Careform", "Kebele [NICU Admission Careform]", "Address of the mother Kebele"),
            ("NICU Admission Careform", "Mode of delivery [NICU Admission Careform]", "Mode of delivery n"),
            ("NICU Admission Careform", "Antenatal Corticosteroids [NICU Admission Careform]", "Antenatal Corticosteroids"),
            ("NICU Admission Careform", "Date of delivery [NICU Admission Careform]", "Date of delivery"),
            ("NICU Admission Careform", "Time of birth [NICU Admission Careform]", "Time of birth"),
            ("NICU Admission Careform", "APGAR score 1st min [NICU Admission Careform]", "APGAR score 1st min"),
            ("NICU Admission Careform", "APGAR score 5th min [NICU Admission Careform]", "APGAR score 5th min"),
            ("NICU Admission Careform", "APGAR score 10th min [NICU Admission Careform]", "APGAR score 10th min"),
            ("NICU Admission Careform", "APGAR score known? [NICU Admission Careform]", "APGAR score known"),
            ("NICU Admission Careform", "Multiple Births: [NICU Admission Careform]", "Multiple Births:"),
            ("NICU Admission Careform", "Is the newborn from a singleton delivery [NICU Admission Careform]", "Is the newborn from a singleton delivery"),
            ("NICU Admission Careform", "Mother HIV status [NICU Admission Careform]", "Mother HIV status n"),
            ("NICU Admission Careform", "HIV Treatment for Mother: [NICU Admission Careform]", "HIV Treatment for Mother:"),
            ("NICU Admission Careform", "HIV Treatment for Baby: [NICU Admission Careform]", "HIV Treatment for Baby:"),
            ("NICU Admission Careform", "on HAART [NICU Admission Careform]", "on HAART"),
            ("NICU Admission Careform", "Infant given prophylaxis [NICU Admission Careform]", "Infant given prophylaxis"),
            ("NICU Admission Careform", "Vitamin K given [NICU Admission Careform]", "Vitamin K given birth"),
            ("NICU Admission Careform", "Cord Chlorhexidine Administered [NICU Admission Careform]", "Cord Chlorhexidine Administered"),
            ("NICU Admission Careform", "TTC eye ointment [NICU Admission Careform]", "TTC eye ointment"),
            ("NICU Admission Careform", "Breastfeeding initiated within 1 hr of birth [NICU Admission Careform]", "Breastfeeding initiated within 1 hr of birth"),
            ("NICU Admission Careform", "Placed skin-to-skin at birth [NICU Admission Careform]", "Placed skin to skin at birth"),
            ("NICU Admission Careform", "Maternal Status [NICU Admission Careform]", "Maternal Status"),
            ("NICU Admission Careform", "Para [NICU Admission Careform]", "Para"),
            ("NICU Admission Careform", "Abortion(Spontaneous) [NICU Admission Careform]", "Abortion(Spontaneous)"),
            ("NICU Admission Careform", "Abortion(Induced) [NICU Admission Careform]", "Abortion(Induced)"),
            ("NICU Admission Careform", "LNMP known? [NICU Admission Careform]", "LNMP known n"),
            ("NICU Admission Careform", "LNMP [NICU Admission Careform]", "LNMP n"),
            ("NICU Admission Careform", "Gestational Age [NICU Admission Careform]", "Gestational Age"),
            ("NICU Admission Careform", "Weeks: [NICU Admission Careform]", "Weeks:"),
            ("NICU Admission Careform", "Gestational age at delivery weeks [NICU Admission Careform]", "Gestational age at delivery weeks"),
            ("NICU Admission Careform", "Gestational age at delivery remaining days [NICU Admission Careform]", "Gestational age at delivery remaining days"),
            ("NICU Admission Careform", "Days of the Gestational Age [NICU Admission Careform]", "Days:"),
            ("NICU Admission Careform", "Days [NICU Admission Careform]", "Days:"),
            ("NICU Admission Careform", "GA by U/S [NICU Admission Careform]", "GA by U/S"),
            ("NICU Admission Careform", "ANC visit [NICU Admission Careform]", "ANC visit"),
            ("NICU Admission Careform", "Number of ANC visits [NICU Admission Careform]", "Number of ANC visits n"),
            ("NICU Admission Careform", "Place of ANC follow up [NICU Admission Careform]", "Place of ANC follow up"),
            ("NICU Admission Careform", "TT Vaccine [NICU Admission Careform]", "TT Vaccine n"),
            ("NICU Admission Careform", "Maternal Chronic Conditions: [NICU Admission Careform]", "Maternal Chronic Conditions:"),
            ("NICU Admission Careform", "Type of Diabetes [NICU Admission Careform]", "Type of Diabetes"),
            ("NICU Admission Careform", "Type of Hypertension [NICU Admission Careform]", "Type of Hypertension"),
            ("NICU Admission Careform", "Significant events during current or previous pregnancy: [NICU Admission Careform]", "Significant events during current or previous pregnancy"),
            ("NICU Admission Careform", "Number of stillbirths [NICU Admission Careform]", "Number of stillbirths n"),
            ("NICU Admission Careform", "Membrane ruptured [NICU Admission Careform]", "Membrane ruptured"),
            ("NICU Admission Careform", "Duration of rapture of membrane (in hrs) [NICU Admission Careform]", "Duration of rapture of membrane"),
            ("NICU Admission Careform", "hours prior to delivery [NICU Admission Careform]", "hours prior to delivery"),
            ("NICU Admission Careform", "Amniotic fluid was [NICU Admission Careform]", "Amniotic fluid was"),
            ("NICU Admission Careform", "Labor was [NICU Admission Careform]", "Labor was"),
            ("NICU Admission Careform", "Blood group and Rh [NICU Admission Careform]", "Blood group and Rh n"),
            ("NICU Admission Careform", "VDRL [NICU Admission Careform]", "VDRL n"),
            ("NICU Admission Careform", "HBsAg [NICU Admission Careform]", "HBsAg n"),
        ]
        for s_target, src_name, de_name in maternal_pairs:
            key = (s_target, src_name, de_name)
            if key not in seen_mappings:
                seen_mappings.add(key)
                mapping_rows.append([s_target, src_name, de_name])

        existing_mapping_path = DEFAULT_O3_OUTPUT_DIR / NEONATAL_MAPPING_FILENAME
        if existing_mapping_path.exists():
            try:
                old_rows = read_xlsx_rows(existing_mapping_path)
                if old_rows:
                    old_headers = old_rows[0]
                    for row in old_rows[1:]:
                        item = row_to_dict(row, old_headers)
                        s_name = item.get("DHIS2 Program Stage Name", "").strip()
                        src_name = item.get("EMR Concept Name", "").strip()
                        de_name = item.get("DHIS2 Data Element Name", "").strip()
                        if s_name == "NICU Admission Careform" and src_name and de_name:
                            key = (s_name, src_name, de_name)
                            if key not in seen_mappings:
                                seen_mappings.add(key)
                                mapping_rows.append([s_name, src_name, de_name])
            except Exception:
                pass

        existing_val_path = DEFAULT_O3_OUTPUT_DIR / VALUE_MAPPING_FILENAME
        if existing_val_path.exists():
            try:
                with existing_val_path.open("r", newline="", encoding="utf-8") as h:
                    v_reader = csv.DictReader(h)
                    for v_row in v_reader:
                        if v_row.get("stage_name") == "NICU Admission Careform":
                            v_key = (
                                program_value,
                                v_row.get("target_header", ""),
                                v_row.get("source_concept_uuid", ""),
                                v_row.get("source_value", ""),
                            )
                            if v_key not in seen_values:
                                seen_values.add(v_key)
                                value_rows.append(v_row)
            except Exception:
                pass

    tea_rows = build_tea_rows(dictionary_stages)
    for tea_row in tea_rows:
        mapping_key = ("Tracked Entity Attributes", tea_row[1], tea_row[2])
        if mapping_key not in seen_mappings:
            seen_mappings.add(mapping_key)
            mapping_rows.append(tea_row)

    mapping_rows.sort(key=lambda row: (row[0].casefold(), row[1].casefold()))
    value_rows.sort(
        key=lambda row: (
            row["stage_name"].casefold(),
            row["data_element_name"].casefold(),
            row["source_value"].casefold(),
        )
    )
    return mapping_rows, value_rows



def build_tea_rows(
    dictionary_stages: Dict[str, Dict[str, Dict[str, str]]],
) -> List[List[str]]:
    tea_stage = dictionary_stages.get("Tracked Entity Attributes", {})
    tea_rows: List[List[str]] = []
    if not tea_stage:
        return tea_rows
    for data_element_name, _field in tea_stage.items():
        if data_element_name.casefold().endswith("record id") or data_element_name.casefold() == "record id":
            tea_rows.append(["Tracked Entity Attributes", "Record ID", data_element_name])
            continue
        norm_name = normalize_label(data_element_name)
        if norm_name in ("mother father name", "mothers father name"):
            tea_rows.append(["Tracked Entity Attributes", "middle_name_local", data_element_name])
            tea_rows.append(["Tracked Entity Attributes", "family_name", data_element_name])
            continue
        source_column = O3_TEA_SOURCE_COLUMNS.get(norm_name)
        if not source_column:
            for k, col in O3_TEA_SOURCE_COLUMNS.items():
                if k in norm_name or norm_name in k:
                    source_column = col
                    break
        if not source_column:
            continue
        tea_rows.append(["Tracked Entity Attributes", source_column, data_element_name])
    return tea_rows


def _match_dhis2_option(answer_label: str, dhis2_options: Sequence[Tuple[str, str]]) -> Optional[str]:
    normalized = normalize_label(answer_label)
    if not normalized:
        return None
    for label, _code in dhis2_options:
        if normalize_label(label) == normalized:
            return label
    for label, _code in dhis2_options:
        if normalize_label(label).rstrip(":") == normalized.rstrip(":"):
            return label
    best_label = ""
    best_score = 0.0
    for label, _code in dhis2_options:
        score = SequenceMatcher(None, normalized, normalize_label(label)).ratio()
        if score > best_score:
            best_score = score
            best_label = label
    return best_label if best_score >= 0.9 else None


def load_forms_for_program(schema_root: Path, subdir_name: str) -> List[Form]:
    directory = schema_root / subdir_name
    if not directory.is_dir():
        return []
    return load_forms_from_directories([directory]).forms


def generate_o3_mappings(
    schema_root: Path,
    maternal_dictionary: Path,
    neonatal_dictionary: Path,
    output_dir: Path,
) -> Dict[str, object]:
    output_dir.mkdir(parents=True, exist_ok=True)

    metadata_json_candidate = O3_METADATA_PATH if O3_METADATA_PATH.is_file() else WORKSPACE_METADATA_PATH
    if metadata_json_candidate.exists():
        if maternal_dictionary == DEFAULT_MATERNAL_DICTIONARY or not maternal_dictionary.exists():
            maternal_dictionary = metadata_json_candidate
        if neonatal_dictionary == DEFAULT_NEONATAL_DICTIONARY or not neonatal_dictionary.exists():
            neonatal_dictionary = metadata_json_candidate

    maternal_forms = load_forms_for_program(schema_root, MATERNAL_SCHEMA_DIR)
    neonatal_forms = load_forms_for_program(schema_root, NEONATAL_SCHEMA_DIR)

    if not maternal_forms and not neonatal_forms:
        raise RuntimeError(
            f"No OpenMRS 3 form schemas were found under {schema_root}. "
            "Select the folder that contains 'Maternal Inpatient Data' and "
            "'Neonatal Care Form' subfolders with .json schemas."
        )

    maternal_mapping_path = output_dir / MATERNAL_MAPPING_FILENAME
    neonatal_mapping_path = output_dir / NEONATAL_MAPPING_FILENAME
    value_mapping_path = output_dir / VALUE_MAPPING_FILENAME

    maternal_mapping_rows: List[List[str]] = []
    maternal_value_rows: List[Dict[str, str]] = []
    if maternal_forms:
        maternal_mapping_rows, maternal_value_rows = build_program_rows(
            maternal_forms, maternal_dictionary, MATERNAL_PROGRAM
        )

    neonatal_mapping_rows: List[List[str]] = []
    neonatal_value_rows: List[Dict[str, str]] = []
    if neonatal_forms:
        neonatal_mapping_rows, neonatal_value_rows = build_program_rows(
            neonatal_forms, neonatal_dictionary, NEONATAL_PROGRAM
        )

    if maternal_mapping_rows:
        write_xlsx_rows(
            maternal_mapping_path,
            [MAPPING_HEADERS] + maternal_mapping_rows,
        )
    if neonatal_mapping_rows:
        write_xlsx_rows(
            neonatal_mapping_path,
            [MAPPING_HEADERS] + neonatal_mapping_rows,
        )

    all_value_rows = maternal_value_rows + neonatal_value_rows
    with value_mapping_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=VALUE_MAPPING_COLUMNS,
            extrasaction="ignore",
            quoting=csv.QUOTE_ALL,
        )
        writer.writeheader()
        writer.writerows(all_value_rows)

    return {
        "maternal_forms": len(maternal_forms),
        "neonatal_forms": len(neonatal_forms),
        "maternal_mapping_rows": len(maternal_mapping_rows),
        "neonatal_mapping_rows": len(neonatal_mapping_rows),
        "value_mapping_rows": len(all_value_rows),
        "maternal_mapping_path": str(maternal_mapping_path),
        "neonatal_mapping_path": str(neonatal_mapping_path),
        "value_mapping_path": str(value_mapping_path),
    }


if __name__ == "__main__":
    from o3app.config import O3_SCHEMA_ROOT

    result = generate_o3_mappings(
        schema_root=O3_SCHEMA_ROOT,
        maternal_dictionary=DEFAULT_MATERNAL_DICTIONARY,
        neonatal_dictionary=DEFAULT_NEONATAL_DICTIONARY,
        output_dir=DEFAULT_O3_OUTPUT_DIR,
    )
    print("Mappings generated successfully:")
    for k, v in result.items():
        print(f"  {k}: {v}")

