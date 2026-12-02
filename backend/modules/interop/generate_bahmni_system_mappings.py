#!/usr/bin/env python3
"""
Generate the built-in Bahmni System Mapping files in
``backend/modules/interop/Resources/Bahmni/`` from DHIS2 ``metadata.json``.

Generates:
  - MID System Dictionary.xlsx
  - NCF System Dictionary.xlsx
  - EMR-DHIS2 Tracker Bahmni Maternal Mapping.xlsx
  - EMR-DHIS2 Tracker Bahmni Neonatal Mapping.xlsx
  - EMR-DHIS2 Tracker Bahmni Maternal Value Mappings.csv
  - EMR-DHIS2 Tracker Bahmni Neonatal Value Mappings.csv

The generated mappings cover all 23 Maternal Inpatient Data stages (454 DEs + 16 TEAs)
and all 10 Neonatal Care Form stages (691 DEs + 5 TEAs), including Bahmni vital-sign
server concept reuse and explicit `.` / `..` answer variants. Combined with the Bahmni
matcher/normalizer suffix rules, they handle:
  - Values: exact DHIS2 option name, + `.`, + `..`, + `...`, + `?`, + `??`
  - Concepts: exact concept name, + `?`, + `??`, + `???`, + `.`, + `..`
  - Forms: exact form name, + ` form`, + ` form form`, + ` form N`, + ` set`, + ` Section`
"""
from __future__ import annotations

import csv
import json
import re
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import openpyxl

RESOURCES_DIR = Path(__file__).resolve().parent / "Resources"
METADATA_PATH = RESOURCES_DIR / "metadata.json"
BAHMNI_DIR = RESOURCES_DIR / "Bahmni"

MATERNAL_UID = "aLoraiFNkng"
NEONATAL_UID = "QYJKpoUeg9F"

MATERNAL_PROGRAM_LABEL = f"Maternal Inpatient Data/{MATERNAL_UID}"
NEONATAL_PROGRAM_LABEL = f"Neonatal Care Form/{NEONATAL_UID}"

# Standard vital-sign concepts reused across Bahmni IMNID forms when imported via CM-13
# (from dhis2_to_bahmni_concepts.py / vital_signs_mapping.csv).
VITAL_SIGNS_BY_DE: Dict[str, str] = {}
_VITAL_SIGN_GROUPS = {
    "Systolic blood pressure": [
        "Blood Pressure Systolic",
        "Blood pressure Systolic DMP",
        *(f"BP systolic {x}" for x in ("APH", "IA", "LPF", "PECL", "VBAC")),
    ],
    "Diastolic": [
        "Blood Pressure Diastolic",
        "Blood pressure diastolic DMP",
        *(f"BP diastolic {x}" for x in ("APH", "IA", "LPF", "PECL", "VBAC")),
    ],
    "Pulse Rate": [
        "PR",
        "Maternal Pulse DMP",
        "Neonate PR PM",
        "PR n dis",
        *(f"PR {x}" for x in ("APH", "IA", "LPF", "PECL", "PM", "PROM", "VBAC")),
    ],
    "Respiratory Rate": [
        "RR",
        "Respiratory Rate",
        "RR at admission",
        "Neonate RR PM",
        "Vital signs on referral RR",
        *(f"RR {x}" for x in ("APH", "LPF", "mgso4", "PECL", "PM", "PROM", "VBAC", "kmc f", "n", "n dis", "ref prog")),
    ],
    "Temperature": [
        "Temperature",
        "Temperature (°C) DMP",
        "Temperature PM",
        "Temperature kmc f",
        "Temperature n",
        "Temperature ref prog",
        "Temp at admission",
        "Neonate Temperature PM",
        "Vital signs on referral Temp (c)",
        *(f"Temp {x}" for x in ("APH", "IA", "LPF", "PECL", "pp", "PROM", "VBAC", "n", "n dis")),
    ],
    "FHB": [
        "FHB",
        "Fhr PROM",
        *(f"FHB {x}" for x in ("APH", "IA", "LPF", "PECL", "VBAC")),
    ],
}
for _server_name, _de_names in _VITAL_SIGN_GROUPS.items():
    for _de in _de_names:
        VITAL_SIGNS_BY_DE[" ".join(_de.split()).lower()] = _server_name

# Tracked Entity Attribute source columns from Bahmni export DETAIL_COLUMNS
MATERNAL_TEA_SOURCES: Dict[str, Tuple[str, str, str]] = {
    "Mother record ID": ("Record ID", "", ""),
    "Mothers First Name": ("first_name", "", ""),
    "Mothers Father Name": ("family_name", "middle_name_local", "fathers_husbands_name"),
    "Mothers Grandfather Name": ("family_name_local", "family_name", ""),
    "Marital Status": ("Marital Status", "", ""),
    "Mothers adress": ("address1", "city_village", "address2"),
    "Religion": ("Religion", "", ""),
    "Age": ("age", "", ""),
    "Mothers phone number": ("primary_contact", "secondary_contact", ""),
    "MRN": ("patient_id", "Record ID", ""),
    "Education level": ("education_details", "", ""),
    "Partners Education": ("Partners Education", "", ""),
    "Occupation": ("occupation", "", ""),
    "Other Occupation Mother": ("Other Occupation Mother", "", ""),
    "Partners Occupation": ("Partners Occupation", "", ""),
    "Other Occupation Partner": ("Other Occupation Partner", "", ""),
}

NEONATAL_TEA_SOURCES: Dict[str, Tuple[str, str, str]] = {
    "Neonate record ID": ("Record ID", "", ""),
    "Neonate First Name": ("first_name", "", ""),
    "Neonate Last Name": ("family_name", "", ""),
    "Neonate MRN": ("patient_id", "Record ID", ""),
    "Neonate sex": ("gender", "", ""),
}


def _clean_ws(text: object) -> str:
    return " ".join(str(text or "").split()).strip()


def _format_options_text(options: List[Tuple[str, str]]) -> str:
    parts: List[str] = []
    for code, name in options:
        c = str(code or "").strip()
        n = str(name or "").strip()
        if c and n:
            parts.append(f"{c}:{n}")
        elif n or c:
            parts.append(n or c)
    return "; ".join(parts)


def _write_xlsx(path: Path, headers: List[str], rows: List[List[object]]) -> None:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(headers)
    for row in rows:
        ws.append(row)
    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)


def _write_value_csv(path: Path, rows: List[Dict[str, str]]) -> None:
    fieldnames = [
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
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def _append_option_value_rows(
    out_rows: List[Dict[str, str]],
    seen: set,
    program_label: str,
    stage_name: str,
    de_name: str,
    source_concept_name: str,
    options: List[Tuple[str, str]],
) -> None:
    target_header = f"{stage_name} :: {de_name}"

    def _add(src: str, dst: str, note: str = "") -> None:
        src_clean = str(src or "").strip()
        dst_clean = str(dst or "").strip()
        if not src_clean or not dst_clean:
            return
        key = (program_label, target_header, src_clean.casefold())
        if key in seen:
            return
        seen.add(key)
        out_rows.append(
            {
                "program": program_label,
                "target_header": target_header,
                "stage_name": stage_name,
                "data_element_name": de_name,
                "source_value": src_clean,
                "dhis2_value": dst_clean,
                "transform": "",
                "notes": note,
                "org_unit": "",
                "source_concept_name": source_concept_name,
                "source_concept_uuid": "",
            }
        )

    for code, name in options:
        opt_name = str(name or "").strip()
        opt_code = str(code or "").strip()
        if not opt_name:
            continue

        # Exact DHIS2 option name + CM-13 '.' and '..' collision variants
        _add(opt_name, opt_name)
        if not opt_name.endswith("."):
            _add(f"{opt_name}.", opt_name, "CM-13 single-dot answer suffix")
            _add(f"{opt_name}..", opt_name, "CM-13 double-dot answer suffix")

        # ASCII hyphen fallback for Unicode minus (e.g., B−, AB−, O−)
        if "\u2212" in opt_name or "\u2013" in opt_name:
            ascii_opt = opt_name.replace("\u2212", "-").replace("\u2013", "-")
            _add(ascii_opt, opt_name, "ASCII minus variant")
            _add(f"{ascii_opt}.", opt_name, "ASCII minus + single-dot variant")
            _add(f"{ascii_opt}..", opt_name, "ASCII minus + double-dot variant")

        # Explicit gender shorthand (Bahmni person.gender emits M / F)
        low = opt_name.lower()
        if low == "male":
            _add("M", opt_name, "Bahmni person gender shorthand")
        elif low == "female":
            _add("F", opt_name, "Bahmni person gender shorthand")

        # HIV Result common synonyms
        if de_name.lower() == "hiv result" and low == "+ve":
            for syn in ("Positive", "Positive.", "Positive..", "Reactive", "Reactive."):
                _add(syn, opt_name, "HIV positive synonym")
        elif de_name.lower() == "hiv result" and low == "-ve":
            for syn in ("Negative", "Negative.", "Negative..", "Non-Reactive", "Non-Reactive."):
                _add(syn, opt_name, "HIV negative synonym")

    # Add DHIS2 option code mapping as well when non-conflicting
    for code, name in options:
        opt_name = str(name or "").strip()
        opt_code = str(code or "").strip()
        if opt_code and opt_name and opt_code.casefold() != opt_name.casefold():
            _add(opt_code, opt_name, "DHIS2 option code")


def generate_program_files(
    meta: Dict,
    program_uid: str,
    program_label: str,
    tea_sources: Dict[str, Tuple[str, str, str]],
    dict_out: Path,
    map_out: Path,
    val_out: Path,
) -> Dict[str, int]:
    programs_by_id = {p["id"]: p for p in meta.get("programs", [])}
    ps_by_id = {ps["id"]: ps for ps in meta.get("programStages", [])}
    de_by_id = {de["id"]: de for de in meta.get("dataElements", [])}
    tea_by_id = {t["id"]: t for t in meta.get("trackedEntityAttributes", [])}
    os_by_id = {o["id"]: o for o in meta.get("optionSets", [])}
    opt_by_id = {o["id"]: o for o in meta.get("options", [])}
    sec_by_id = {s["id"]: s for s in meta.get("programStageSections", [])}

    def get_options(os_ref: Optional[Dict]) -> List[Tuple[str, str]]:
        if not isinstance(os_ref, dict) or not os_ref.get("id"):
            return []
        os_obj = os_by_id.get(os_ref["id"])
        if not os_obj:
            return []
        opts: List[Tuple[str, str]] = []
        for oref in os_obj.get("options", []):
            o = opt_by_id.get(oref["id"])
            if o:
                opts.append((str(o.get("code") or "").strip(), str(o.get("name") or "").strip()))
        return opts

    prog = programs_by_id[program_uid]
    dict_headers = [
        "Stage Name",
        "Section Name",
        "Data Element ID",
        "Data Element Name",
        "Form Name",
        "Data Type",
        "Compulsory",
        "Min Value",
        "Max Value",
        "Pattern",
        "Options",
        "Program Rule",
    ]
    map_headers = [
        "DHIS2 Program Stage Name",
        "EMR Concept Name",
        "EMR Concept",
        "Concept Name",
        "DHIS2 Data Element Name",
    ]

    dict_rows: List[List[object]] = []
    map_rows: List[List[object]] = []
    val_rows: List[Dict[str, str]] = []
    seen_vals: set = set()

    # 1. Tracked Entity Attributes
    for ptea in prog.get("programTrackedEntityAttributes", []):
        tea = tea_by_id.get(ptea["trackedEntityAttribute"]["id"])
        if not tea:
            continue
        tea_name = str(tea.get("name") or "").strip()
        tea_id = str(tea.get("id") or "").strip()
        val_type = str(tea.get("valueType") or "TEXT").strip()
        compulsory = bool(ptea.get("mandatory", False))
        options = get_options(tea.get("optionSet"))
        options_text = _format_options_text(options)

        dict_rows.append([
            "Tracked Entity Attributes",
            "",
            tea_id,
            tea_name,
            str(tea.get("formName") or "").strip(),
            val_type,
            compulsory,
            "",
            "",
            "",
            options_text,
            "",
        ])

        src1, src2, src3 = tea_sources.get(tea_name, (tea_name, "", ""))
        map_rows.append([
            "Tracked Entity Attributes",
            src1,
            src2,
            src3,
            tea_name,
        ])

        if options:
            _append_option_value_rows(
                val_rows, seen_vals, program_label, "Tracked Entity Attributes", tea_name, src1, options
            )

    # 2. Program Stages & Data Elements
    for ps_ref in prog.get("programStages", []):
        ps = ps_by_id.get(ps_ref["id"])
        if not ps:
            continue
        # Match payload_builder.py: str(stage.get("name") or "").strip()
        stage_name = str(ps.get("name") or "").strip()
        clean_form = _clean_ws(stage_name)

        # Map dataElementId -> section name
        de_to_section: Dict[str, str] = {}
        for sec_ref in ps.get("programStageSections", []):
            sec = sec_by_id.get(sec_ref["id"])
            if not sec:
                continue
            sec_name = str(sec.get("name") or "").strip()
            for dref in sec.get("dataElements", []):
                if dref.get("id"):
                    de_to_section[dref["id"]] = sec_name

        for psde in ps.get("programStageDataElements", []):
            de = de_by_id.get(psde["dataElement"]["id"])
            if not de:
                continue
            de_id = str(de.get("id") or "").strip()
            de_name = str(de.get("name") or "").strip()
            form_name = str(de.get("formName") or "").strip()
            val_type = str(de.get("valueType") or "TEXT").strip()
            compulsory = bool(psde.get("compulsory", False))
            options = get_options(de.get("optionSet"))
            options_text = _format_options_text(options)
            section_name = de_to_section.get(de_id, "")

            dict_rows.append([
                stage_name,
                section_name,
                de_id,
                de_name,
                form_name,
                val_type,
                compulsory,
                "",
                "",
                "",
                options_text,
                "",
            ])

            clean_de = _clean_ws(de_name)
            clean_fn = _clean_ws(form_name)
            vital_concept = VITAL_SIGNS_BY_DE.get(clean_de.lower(), "")

            # Primary: exact IMNID Bahmni concept name in this form
            src1 = f"{clean_de} [{clean_form}]"
            # Secondary: Bahmni reused vital-sign concept OR DHIS2 formName (shortname)
            src2 = ""
            src3 = ""
            if vital_concept and vital_concept.lower() != clean_de.lower():
                src2 = f"{vital_concept} [{clean_form}]"
                if clean_fn and clean_fn.lower() not in (clean_de.lower(), vital_concept.lower()):
                    src3 = f"{clean_fn} [{clean_form}]"
            elif clean_fn and clean_fn.lower() != clean_de.lower():
                src2 = f"{clean_fn} [{clean_form}]"

            map_rows.append([
                stage_name,
                src1,
                src2,
                src3,
                de_name,
            ])

            if options:
                _append_option_value_rows(
                    val_rows, seen_vals, program_label, stage_name, de_name, clean_de, options
                )

    _write_xlsx(dict_out, dict_headers, dict_rows)
    _write_xlsx(map_out, map_headers, map_rows)
    _write_value_csv(val_out, val_rows)

    return {
        "dictionary_rows": len(dict_rows),
        "mapping_rows": len(map_rows),
        "value_rows": len(val_rows),
    }


def main() -> None:
    meta = json.loads(METADATA_PATH.read_text(encoding="utf-8"))
    BAHMNI_DIR.mkdir(parents=True, exist_ok=True)

    mid_stats = generate_program_files(
        meta=meta,
        program_uid=MATERNAL_UID,
        program_label=MATERNAL_PROGRAM_LABEL,
        tea_sources=MATERNAL_TEA_SOURCES,
        dict_out=BAHMNI_DIR / "MID System Dictionary.xlsx",
        map_out=BAHMNI_DIR / "EMR-DHIS2 Tracker Bahmni Maternal Mapping.xlsx",
        val_out=BAHMNI_DIR / "EMR-DHIS2 Tracker Bahmni Maternal Value Mappings.csv",
    )
    ncf_stats = generate_program_files(
        meta=meta,
        program_uid=NEONATAL_UID,
        program_label=NEONATAL_PROGRAM_LABEL,
        tea_sources=NEONATAL_TEA_SOURCES,
        dict_out=BAHMNI_DIR / "NCF System Dictionary.xlsx",
        map_out=BAHMNI_DIR / "EMR-DHIS2 Tracker Bahmni Neonatal Mapping.xlsx",
        val_out=BAHMNI_DIR / "EMR-DHIS2 Tracker Bahmni Neonatal Value Mappings.csv",
    )

    print("Generated Bahmni System Mapping files in:", BAHMNI_DIR)
    print("  Maternal:", mid_stats)
    print("  Neonatal:", ncf_stats)


if __name__ == "__main__":
    main()
