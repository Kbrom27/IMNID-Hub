# -*- coding: utf-8 -*-
"""
openmrs3_tabular_builder.py
===========================

OpenMRS 3 (O3 / React Form Engine `@openmrs/esm-form-engine-lib`) Tabular Form Schema
Builder, Live In-Form Table Engine (`imnid-tabular-o3.js`), and Standalone O3 WHO LCG
Package Builder (CM-18).

Supports BOTH:
  1. **WHO Labour Care Guide (LCG)**: authentic WHO partograph grid (Section 1 header,
     Active First Stage 1-12 + Second Stage 1-3, WHO Alert red circling, Cervix [Plot X]
     10-5 cm, Descent [Plot O] 5/5-0/5, Pushing [P], Medication, Shared Decision-Making).
  2. **ALL Generic Tabular Forms** (Preeclampsia Chart, APH Chart, CPAP Follow-up Sheet,
     Induction & Augmentation Chart, Fluid Balance Chart, TOLAC Chart, etc.): Flowsheet
     grid & Spreadsheet rows views with abnormal normal-range red highlighting.

Design grounded in `@openmrs/esm-form-engine-lib`:
  - `cloneRepeatField` only suffixes direct children of a `rendering: "repeating"`
    `obsGroup`, so all hourly/row observation fields are placed as direct children of
    the repeating `obsGroup` (never multi-level nested obsGroups inside repeating).
  - Native non-blocking WHO / normal-range clinical warnings use `warnsWhenExpression`.
  - `imnid-tabular-o3.js` renders the live auto-updating table directly inside the open
    O3 Form Workspace (`<form class="cds--form">`) — zero external tabs — updating in
    real time as clinicians type, select dropdowns/radios, or add repeating rows, while
    merging prior saved patient encounters from `/openmrs/ws/rest/v1/obs`.

Completely isolated from `bahmni_concept_importer.py` (CM-13).
"""
from __future__ import annotations

import copy
import csv
import datetime
import json
import os
import re
import uuid as uuidlib
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from backend.modules.concepts.bahmni_lcg_builder import (
    LCG_CONCEPT_DEFAULTS,
    is_lcg_package,
)

O3_TABULAR_ENGINE_START = "// === IMNID_O3_TABULAR_ENGINE_START ==="
O3_TABULAR_ENGINE_END = "// === IMNID_O3_TABULAR_ENGINE_END ==="
O3_TABULAR_SCHEMAS_START = "// === IMNID_O3_TABULAR_SCHEMAS_START ==="
O3_TABULAR_SCHEMAS_END = "// === IMNID_O3_TABULAR_SCHEMAS_END ==="
O3_INDEX_HTML_START = "<!-- IMNID_O3_TABULAR_START -->"
O3_INDEX_HTML_END = "<!-- IMNID_O3_TABULAR_END -->"

_O3_FORM_NS = uuidlib.UUID("7e5c31b2-9a14-4d8e-b72c-84a0f129d3e5")
_O3_CONCEPT_NS = uuidlib.UUID("c194a7e3-3f8d-46ab-91d2-5b8871c0a912")

_DECIMAL_NAME_HINTS = (
    "temperature",
    "temp",
    "hours in active",
    "oxytocin",
    "weight",
    "height",
    "bmi",
    "hemoglobin",
    "bilirubin",
    "creatinine",
)

# Canonical ordered field specifications for WHO Labour Care Guide in OpenMRS 3
# (direct children of repeating `LCG Observation` obsGroup so O3 `cloneRepeatField` works cleanly!)
O3_LCG_HEADER_FIELDS: List[Dict[str, Any]] = [
    {"key": "parity", "id": "lcg_parity", "label": "Parity", "rendering": "number", "disallowDecimals": True},
    {"key": "labour_onset", "id": "lcg_labour_onset", "label": "Labour onset", "rendering": "datetime"},
    {"key": "active_diagnosis", "id": "lcg_active_diagnosis", "label": "Active labour diagnosis", "rendering": "datetime"},
    {"key": "ruptured_membranes", "id": "lcg_ruptured_membranes", "label": "Ruptured membranes", "rendering": "datetime"},
    {"key": "risk_factors", "id": "lcg_risk_factors", "label": "Risk factors", "rendering": "textarea"},
]

O3_LCG_ROW_FIELDS: List[Dict[str, Any]] = [
    # Timing & Stage
    {"key": "obs_time", "id": "lcg_obs_time", "section": "Timing", "label": "Time of observation", "rendering": "datetime", "required": True},
    {"key": "hours_active", "id": "lcg_hours_active", "section": "Timing", "label": "Active labour (hours)", "rendering": "number", "step": 0.5},
    {
        "key": "stage_of_labour", "id": "lcg_stage_of_labour", "section": "Timing", "label": "Stage of labour", "rendering": "radio",
        "answers": [("ans_stage_1", "Active first stage"), ("ans_stage_2", "Second stage")],
    },
    # Section 2: Supportive Care
    {
        "key": "companion", "id": "lcg_companion", "section": "Supportive Care", "label": "Supportive Care — Companion", "rendering": "radio",
        "questionInfo": "WHO ALERT if No (N)",
        "answers": [("ans_yes", "Yes"), ("ans_no", "No"), ("ans_declined", "Declined")],
        "warn_answer_keys": ["ans_no"], "warn_msg": "WHO ALERT: No birth companion",
    },
    {
        "key": "pain_relief", "id": "lcg_pain_relief", "section": "Supportive Care", "label": "Supportive Care — Pain relief", "rendering": "radio",
        "questionInfo": "WHO ALERT if No (N)",
        "answers": [("ans_yes", "Yes"), ("ans_no", "No"), ("ans_declined", "Declined")],
        "warn_answer_keys": ["ans_no"], "warn_msg": "WHO ALERT: No pain relief provided",
    },
    {
        "key": "oral_fluid", "id": "lcg_oral_fluid", "section": "Supportive Care", "label": "Supportive Care — Oral fluid", "rendering": "radio",
        "questionInfo": "WHO ALERT if No (N)",
        "answers": [("ans_yes", "Yes"), ("ans_no", "No"), ("ans_declined", "Declined")],
        "warn_answer_keys": ["ans_no"], "warn_msg": "WHO ALERT: No oral fluid intake",
    },
    {
        "key": "posture", "id": "lcg_posture", "section": "Supportive Care", "label": "Supportive Care — Posture", "rendering": "radio",
        "questionInfo": "WHO ALERT if Supine (SP)",
        "answers": [("ans_mobile", "Mobile"), ("ans_supine", "Supine")],
        "warn_answer_keys": ["ans_supine"], "warn_msg": "WHO ALERT: Supine posture — encourage upright/mobile position",
    },
    # Section 3: Baby
    {
        "key": "fhr_baseline", "id": "lcg_fhr_baseline", "section": "Baby", "label": "Baby — Baseline FHR (bpm)", "rendering": "number",
        "disallowDecimals": True, "required": True, "questionInfo": "Normal 110–159 bpm | WHO ALERT <110 or >=160",
        "warn_expr": "myValue !== '' && myValue !== null && myValue !== undefined && (Number(myValue) < 110 || Number(myValue) >= 160)",
        "warn_msg": "WHO ALERT: Abnormal baseline FHR (<110 or >=160 bpm)",
    },
    {
        "key": "fhr_decel", "id": "lcg_fhr_decel", "section": "Baby", "label": "Baby — FHR deceleration", "rendering": "select",
        "questionInfo": "WHO ALERT if Late (L)",
        "answers": [("ans_decel_none", "None"), ("ans_decel_early", "Early"), ("ans_decel_late", "Late"), ("ans_decel_variable", "Variable")],
        "warn_answer_keys": ["ans_decel_late"], "warn_msg": "WHO ALERT: Late FHR deceleration",
    },
    {
        "key": "amniotic_fluid", "id": "lcg_amniotic_fluid", "section": "Baby", "label": "Baby — Amniotic fluid", "rendering": "select",
        "questionInfo": "WHO ALERT if Meconium (M+++) or Blood-stained (B)",
        "answers": [("ans_af_intact", "Intact"), ("ans_af_clear", "Clear"), ("ans_af_meconium", "Meconium"), ("ans_af_blood", "Blood-stained")],
        "warn_answer_keys": ["ans_af_meconium", "ans_af_blood"], "warn_msg": "WHO ALERT: Meconium or blood-stained amniotic fluid",
    },
    {
        "key": "fetal_position", "id": "lcg_fetal_position", "section": "Baby", "label": "Baby — Fetal position", "rendering": "radio",
        "questionInfo": "WHO ALERT if Posterior (P) or Transverse (T)",
        "answers": [("ans_pos_anterior", "Anterior"), ("ans_pos_posterior", "Posterior"), ("ans_pos_transverse", "Transverse")],
        "warn_answer_keys": ["ans_pos_posterior", "ans_pos_transverse"], "warn_msg": "WHO ALERT: Posterior or transverse fetal position",
    },
    {
        "key": "caput", "id": "lcg_caput", "section": "Baby", "label": "Baby — Caput", "rendering": "select",
        "questionInfo": "WHO ALERT if +++",
        "answers": [("ans_grade_0", "0"), ("ans_grade_1", "+"), ("ans_grade_2", "++"), ("ans_grade_3", "+++")],
        "warn_answer_keys": ["ans_grade_3"], "warn_msg": "WHO ALERT: Marked caput (+++)",
    },
    {
        "key": "moulding", "id": "lcg_moulding", "section": "Baby", "label": "Baby — Moulding", "rendering": "select",
        "questionInfo": "WHO ALERT if +++",
        "answers": [("ans_grade_0", "0"), ("ans_grade_1", "+"), ("ans_grade_2", "++"), ("ans_grade_3", "+++")],
        "warn_answer_keys": ["ans_grade_3"], "warn_msg": "WHO ALERT: Marked moulding (+++)",
    },
    # Section 4: Woman
    {
        "key": "pulse", "id": "lcg_pulse", "section": "Woman", "label": "Woman — Pulse (bpm)", "rendering": "number",
        "disallowDecimals": True, "required": True, "questionInfo": "Normal 60–119 bpm | WHO ALERT <60 or >=120",
        "warn_expr": "myValue !== '' && myValue !== null && myValue !== undefined && (Number(myValue) < 60 || Number(myValue) >= 120)",
        "warn_msg": "WHO ALERT: Maternal pulse <60 or >=120 bpm",
    },
    {
        "key": "systolic_bp", "id": "lcg_systolic_bp", "section": "Woman", "label": "Woman — Systolic BP (mmHg)", "rendering": "number",
        "disallowDecimals": True, "required": True, "questionInfo": "Normal 80–139 mmHg | WHO ALERT <80 or >=140",
        "warn_expr": "myValue !== '' && myValue !== null && myValue !== undefined && (Number(myValue) < 80 || Number(myValue) >= 140)",
        "warn_msg": "WHO ALERT: Systolic BP <80 or >=140 mmHg",
    },
    {
        "key": "diastolic_bp", "id": "lcg_diastolic_bp", "section": "Woman", "label": "Woman — Diastolic BP (mmHg)", "rendering": "number",
        "disallowDecimals": True, "required": True, "questionInfo": "Normal <90 mmHg | WHO ALERT >=90",
        "warn_expr": "myValue !== '' && myValue !== null && myValue !== undefined && Number(myValue) >= 90",
        "warn_msg": "WHO ALERT: Diastolic BP >=90 mmHg",
    },
    {
        "key": "temperature", "id": "lcg_temperature", "section": "Woman", "label": "Woman — Temperature (°C)", "rendering": "number",
        "step": 0.1, "questionInfo": "Normal 35.0–37.4 °C | WHO ALERT <35.0 or >=37.5",
        "warn_expr": "myValue !== '' && myValue !== null && myValue !== undefined && (Number(myValue) < 35.0 || Number(myValue) >= 37.5)",
        "warn_msg": "WHO ALERT: Maternal temperature <35.0 or >=37.5 °C",
    },
    {
        "key": "urine_protein", "id": "lcg_urine_protein", "section": "Woman", "label": "Woman — Urine protein", "rendering": "select",
        "questionInfo": "WHO ALERT if ++ or +++",
        "answers": [("ans_negative", "Negative"), ("ans_grade_1", "+"), ("ans_grade_2", "++"), ("ans_grade_3", "+++")],
        "warn_answer_keys": ["ans_grade_2", "ans_grade_3"], "warn_msg": "WHO ALERT: Urine protein ++ or +++",
    },
    {
        "key": "urine_acetone", "id": "lcg_urine_acetone", "section": "Woman", "label": "Woman — Urine acetone", "rendering": "select",
        "questionInfo": "WHO ALERT if ++ or +++",
        "answers": [("ans_negative", "Negative"), ("ans_grade_1", "+"), ("ans_grade_2", "++"), ("ans_grade_3", "+++")],
        "warn_answer_keys": ["ans_grade_2", "ans_grade_3"], "warn_msg": "WHO ALERT: Urine acetone ++ or +++",
    },
    # Section 5: Labour Progress
    {
        "key": "contractions_per_10", "id": "lcg_contractions_per_10", "section": "Labour Progress", "label": "Labour Progress — Contractions (per 10 min)", "rendering": "number",
        "disallowDecimals": True, "questionInfo": "Normal 3–5 | WHO ALERT <=2 or >5",
        "warn_expr": "myValue !== '' && myValue !== null && myValue !== undefined && (Number(myValue) <= 2 || Number(myValue) > 5)",
        "warn_msg": "WHO ALERT: Contractions <=2 or >5 per 10 min",
    },
    {
        "key": "contraction_duration", "id": "lcg_contraction_duration", "section": "Labour Progress", "label": "Labour Progress — Duration of contractions (sec)", "rendering": "number",
        "disallowDecimals": True, "questionInfo": "Normal 20–60 sec | WHO ALERT <20 or >60",
        "warn_expr": "myValue !== '' && myValue !== null && myValue !== undefined && (Number(myValue) < 20 || Number(myValue) > 60)",
        "warn_msg": "WHO ALERT: Contraction duration <20 or >60 sec",
    },
    {
        "key": "cervix", "id": "lcg_cervix", "section": "Labour Progress", "label": "Labour Progress — Cervix dilatation (cm)", "rendering": "number",
        "disallowDecimals": True, "required": True, "min": "0", "max": "10", "questionInfo": "Plot [X] 5–10 cm (WHO lag limits: 5cm>=6h, 6cm>=5h, 7cm>=3h, 8cm>=2.5h, 9cm>=2h)",
    },
    {
        "key": "descent", "id": "lcg_descent", "section": "Labour Progress", "label": "Labour Progress — Descent of head (fifths)", "rendering": "number",
        "disallowDecimals": True, "min": "0", "max": "5", "questionInfo": "Plot [O] 5/5 down to 0/5",
    },
    {
        "key": "pushing", "id": "lcg_pushing", "section": "Labour Progress", "label": "Labour Progress — Pushing began", "rendering": "radio",
        "answers": [("ans_yes", "Yes"), ("ans_no", "No")],
    },
    # Section 6: Medication
    {"key": "oxytocin_conc", "id": "lcg_oxytocin_conc", "section": "Medication", "label": "Medication — Oxytocin conc. (U/L)", "rendering": "number", "step": 0.5},
    {"key": "oxytocin_rate", "id": "lcg_oxytocin_rate", "section": "Medication", "label": "Medication — Oxytocin rate (drops/min)", "rendering": "number", "step": 0.5},
    {"key": "medicine", "id": "lcg_medicine", "section": "Medication", "label": "Medication — Medicine", "rendering": "text"},
    {"key": "iv_fluids", "id": "lcg_iv_fluids", "section": "Medication", "label": "Medication — IV fluids", "rendering": "text"},
    # Section 7: Shared Decision-Making
    {"key": "assessment", "id": "lcg_assessment", "section": "Shared Decision-Making", "label": "Shared Decision — Assessment", "rendering": "textarea"},
    {"key": "plan", "id": "lcg_plan", "section": "Shared Decision-Making", "label": "Shared Decision — Plan", "rendering": "textarea"},
    {"key": "initials", "id": "lcg_initials", "section": "Shared Decision-Making", "label": "Shared Decision — Initials", "rendering": "text"},
]


def _norm(s: Optional[str]) -> str:
    return " ".join(str(s or "").strip().split()).casefold()


def _slug_id(prefix: str, text: str, used: Set[str]) -> str:
    toks = re.findall(r"[A-Za-z0-9]+", str(text or ""))
    base = (prefix + "_" + "_".join(t.lower() for t in toks[:6]))[:46] if toks else f"{prefix}_field"
    cand = base
    n = 2
    while cand in used:
        cand = f"{base}_{n}"
        n += 1
    used.add(cand)
    return cand


def _safe_float(val: Any) -> Optional[float]:
    if val is None or val == "":
        return None
    try:
        return float(val)
    except (TypeError, ValueError):
        return None


@dataclass
class O3PackageData:
    """Normalized representation of an OpenMRS 3 tabular package (from O3 JSON or Bahmni CSV)."""

    concepts: List[Dict[str, Any]] = field(default_factory=list)
    concept_sets: List[Dict[str, Any]] = field(default_factory=list)
    bundled_forms: List[Dict[str, Any]] = field(default_factory=list)
    bundled_live_table_schemas: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    source_format: str = "json"  # 'json' | 'csv' | 'form_only'
    is_lcg: bool = False
    decimal_inferred: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)


def _infer_allow_decimal_dict(concept: Dict[str, Any]) -> bool:
    if str(concept.get("datatype") or "").strip().lower() != "numeric":
        return False
    if concept.get("allowDecimal") is True:
        return False
    low = concept.get("lowNormal")
    high = concept.get("hiNormal")
    has_dec_bound = (
        (low is not None and "." in str(low) and not str(low).endswith(".0"))
        or (high is not None and "." in str(high) and not str(high).endswith(".0"))
        or (isinstance(low, str) and "." in low)
        or (isinstance(high, str) and "." in high)
    )
    nm = str(concept.get("fully_specified_name") or concept.get("name") or "").lower()
    if has_dec_bound or any(h in nm for h in _DECIMAL_NAME_HINTS):
        concept["allowDecimal"] = True
        return True
    return False


def _load_bahmni_csv_as_o3_package(folder: Path, auto_allow_decimal: bool = True) -> O3PackageData:
    """Convert a Bahmni/OpenMRS 2.1 tabular CSV package (`concepts.csv` + `concept_sets.csv`)
    directly into normalized OpenMRS 3 JSON concept & set structures."""
    pkg = O3PackageData(source_format="csv")
    concepts_by_norm: Dict[str, Dict[str, Any]] = {}
    sets_by_norm: Dict[str, Dict[str, Any]] = {}

    for csv_path in sorted(folder.rglob("concepts.csv")):
        with csv_path.open("r", encoding="utf-8-sig", newline="") as fh:
            reader = csv.DictReader(fh)
            for row in reader:
                name = (row.get("name") or row.get("Name") or row.get("Fully Specified Name") or "").strip()
                if not name:
                    continue
                uid = (row.get("uuid") or row.get("UUID") or "").strip() or str(uuidlib.uuid5(_O3_CONCEPT_NS, f"c:{name.lower()}"))
                dtype = (row.get("datatype") or row.get("Datatype") or "N/A").strip() or "N/A"
                cclass = (row.get("class") or row.get("Class") or row.get("conceptClass") or "Misc").strip() or "Misc"
                short_name = (row.get("shortname") or row.get("Short Name") or "").strip()
                desc = (row.get("description") or row.get("Description") or "").strip()
                units = (row.get("units") or row.get("Units") or "").strip()
                hi_raw = (row.get("High Normal") or row.get("hiNormal") or "").strip()
                lo_raw = (row.get("Low Normal") or row.get("lowNormal") or "").strip()
                allow_dec_raw = (row.get("Allow Decimal") or row.get("allowDecimal") or "").strip().lower()

                answers: List[str] = []
                for k, v in row.items():
                    if k and k.lower().startswith("answer.") and v and v.strip():
                        answers.append(v.strip())

                entry: Dict[str, Any] = {
                    "uuid": uid,
                    "fully_specified_name": name,
                    "short_name": short_name or None,
                    "description": desc or None,
                    "datatype": dtype,
                    "concept_class": cclass,
                    "locale": "en",
                }
                if units:
                    entry["units"] = units
                if _safe_float(hi_raw) is not None:
                    entry["hiNormal"] = _safe_float(hi_raw)
                if _safe_float(lo_raw) is not None:
                    entry["lowNormal"] = _safe_float(lo_raw)
                if allow_dec_raw in ("true", "1", "yes"):
                    entry["allowDecimal"] = True
                elif auto_allow_decimal and dtype.lower() == "numeric":
                    if ("." in hi_raw) or ("." in lo_raw) or any(h in name.lower() for h in _DECIMAL_NAME_HINTS):
                        entry["allowDecimal"] = True
                        pkg.decimal_inferred.append(name)
                if answers:
                    entry["answers"] = answers

                concepts_by_norm[_norm(name)] = entry

    for csv_path in sorted(folder.rglob("concept_sets.csv")):
        with csv_path.open("r", encoding="utf-8-sig", newline="") as fh:
            reader = csv.DictReader(fh)
            for row in reader:
                name = (row.get("name") or row.get("Name") or "").strip()
                if not name:
                    continue
                uid = (row.get("uuid") or row.get("UUID") or "").strip() or str(uuidlib.uuid5(_O3_CONCEPT_NS, f"s:{name.lower()}"))
                cclass = (row.get("class") or row.get("Class") or "ConvSet").strip() or "ConvSet"
                short_name = (row.get("shortname") or row.get("Short Name") or "").strip()
                desc = (row.get("description") or row.get("Description") or "").strip()
                members: List[str] = []
                child_cols = sorted(
                    [k for k in row.keys() if k and k.lower().startswith("child.")],
                    key=lambda x: int(x.split(".", 1)[1]) if x.split(".", 1)[1].isdigit() else 9999,
                )
                for ck in child_cols:
                    val = (row.get(ck) or "").strip()
                    if val:
                        members.append(val)
                sets_by_norm[_norm(name)] = {
                    "uuid": uid,
                    "fully_specified_name": name,
                    "short_name": short_name or None,
                    "description": desc or None,
                    "datatype": "N/A",
                    "concept_class": cclass,
                    "set": True,
                    "set_members": members,
                    "locale": "en",
                }

    pkg.concepts = list(concepts_by_norm.values())
    pkg.concept_sets = list(sets_by_norm.values())
    all_names = [c["fully_specified_name"] for c in pkg.concepts] + [s["fully_specified_name"] for s in pkg.concept_sets]
    pkg.is_lcg = is_lcg_package(concept_names=all_names)

    # For WHO LCG converted from Bahmni CSV into O3: ensure `LCG Observation` also includes
    # direct leaf concepts (in addition to sub-sections) so O3 1-level repeating obsGroup saves cleanly.
    if pkg.is_lcg:
        obs_key = _norm(LCG_CONCEPT_DEFAULTS["obs_group"]["name"])
        if obs_key in sets_by_norm:
            direct_lcg_leaves = [
                LCG_CONCEPT_DEFAULTS[spec["key"]]["name"]
                for spec in O3_LCG_ROW_FIELDS
                if spec["key"] in LCG_CONCEPT_DEFAULTS
            ]
            existing_m = list(sets_by_norm[obs_key].get("set_members") or [])
            seen_m = {_norm(x) for x in existing_m}
            for lf in direct_lcg_leaves:
                if _norm(lf) not in seen_m:
                    existing_m.append(lf)
                    seen_m.add(_norm(lf))
            sets_by_norm[obs_key]["set_members"] = existing_m
            pkg.concept_sets = list(sets_by_norm.values())

    return pkg


def load_o3_tabular_package(folder: Path, auto_allow_decimal: bool = True) -> O3PackageData:
    """Load an OpenMRS 3 JSON package (`concepts_import.json` + `concept_sets_import.json` +
    optional `*.form.json`), a Bahmni CSV package (`concepts.csv` + `concept_sets.csv`),
    or a standalone O3 Form JSON folder."""
    if not folder.is_dir():
        raise ValueError(f"Package folder does not exist: {folder}")

    json_concepts = sorted(folder.rglob("concepts_import.json"))
    json_sets = sorted(folder.rglob("concept_sets_import.json"))
    csv_concepts = sorted(folder.rglob("concepts.csv"))
    csv_sets = sorted(folder.rglob("concept_sets.csv"))

    # Discover any bundled O3 Form JSON schemas (deduplicated by UUID or normalized name)
    bundled_forms: List[Dict[str, Any]] = []
    seen_form_keys: Set[str] = set()
    for jf in sorted(folder.rglob("*.json")):
        low = jf.name.lower()
        if low in ("concepts_import.json", "concept_sets_import.json"):
            continue
        try:
            data = json.loads(jf.read_text(encoding="utf-8-sig"))
        except Exception:
            continue
        if isinstance(data, dict) and ("pages" in data or data.get("processor") == "EncounterFormProcessor"):
            fk = str(data.get("uuid") or "").strip().lower() or _norm(data.get("name"))
            if fk and fk in seen_form_keys:
                continue
            if fk:
                seen_form_keys.add(fk)
            bundled_forms.append(data)

    # Discover any pre-built live-table o3Schemas bundled in imnid-tabular-o3.js
    bundled_live_table_schemas: Dict[str, Dict[str, Any]] = {}
    for js_file in sorted(folder.rglob("imnid-tabular-o3.js")):
        try:
            js_txt = js_file.read_text(encoding="utf-8-sig")
        except Exception:
            continue
        extracted = _extract_existing_o3_schemas(js_txt)
        for ek, ev in extracted.items():
            if isinstance(ev, dict) and ek not in bundled_live_table_schemas:
                bundled_live_table_schemas[ek] = copy.deepcopy(ev)

    if json_concepts or json_sets:
        pkg = O3PackageData(
            source_format="json",
            bundled_forms=bundled_forms,
            bundled_live_table_schemas=bundled_live_table_schemas,
        )
        seen_c: Dict[str, Dict[str, Any]] = {}
        seen_s: Dict[str, Dict[str, Any]] = {}
        for fp in json_concepts:
            raw = json.loads(fp.read_text(encoding="utf-8-sig"))
            items = raw if isinstance(raw, list) else [raw]
            for item in items:
                if not isinstance(item, dict):
                    continue
                nm = str(item.get("fully_specified_name") or item.get("name") or "").strip()
                if not nm:
                    continue
                c_copy = copy.deepcopy(item)
                c_copy.setdefault("fully_specified_name", nm)
                if auto_allow_decimal and _infer_allow_decimal_dict(c_copy):
                    pkg.decimal_inferred.append(nm)
                seen_c[_norm(nm)] = c_copy
        for fp in json_sets:
            raw = json.loads(fp.read_text(encoding="utf-8-sig"))
            items = raw if isinstance(raw, list) else [raw]
            for item in items:
                if not isinstance(item, dict):
                    continue
                nm = str(item.get("fully_specified_name") or item.get("name") or "").strip()
                if not nm:
                    continue
                s_copy = copy.deepcopy(item)
                s_copy.setdefault("fully_specified_name", nm)
                s_copy["set"] = True
                seen_s[_norm(nm)] = s_copy
        pkg.concepts = list(seen_c.values())
        pkg.concept_sets = list(seen_s.values())
        all_names = (
            [c["fully_specified_name"] for c in pkg.concepts]
            + [s["fully_specified_name"] for s in pkg.concept_sets]
            + [str(f.get("name") or "") for f in bundled_forms]
        )
        pkg.is_lcg = is_lcg_package(concept_names=all_names)
        return pkg

    if csv_concepts or csv_sets:
        pkg = _load_bahmni_csv_as_o3_package(folder, auto_allow_decimal=auto_allow_decimal)
        pkg.bundled_forms = bundled_forms
        pkg.bundled_live_table_schemas = bundled_live_table_schemas
        return pkg

    if bundled_forms:
        all_names = [str(f.get("name") or "") for f in bundled_forms]
        return O3PackageData(
            source_format="form_only",
            bundled_forms=bundled_forms,
            bundled_live_table_schemas=bundled_live_table_schemas,
            is_lcg=is_lcg_package(concept_names=all_names),
        )

    raise ValueError(
        "No supported OpenMRS 3 JSON (`concepts_import.json` / `*.form.json`) or Bahmni CSV "
        "(`concepts.csv` / `concept_sets.csv`) files were found inside the uploaded package."
    )


# ---------------------------------------------------------------------------
# OpenMRS 3 React Form Engine Schema Builders (WHO LCG & Generic Tabular)
# ---------------------------------------------------------------------------
def resolve_o3_lcg_concept_map(
    pkg: Optional[O3PackageData] = None,
    live_uuid_map: Optional[Dict[str, str]] = None,
) -> Dict[str, Dict[str, str]]:
    """Build `{key: {"name": ..., "uuid": ...}}` for WHO LCG using live server UUIDs -> package UUIDs -> defaults."""
    resolved = copy.deepcopy(LCG_CONCEPT_DEFAULTS)
    pkg_uuids: Dict[str, str] = {}
    if pkg is not None:
        for item in list(pkg.concepts) + list(pkg.concept_sets):
            nm = str(item.get("fully_specified_name") or item.get("name") or "").strip()
            uid = str(item.get("uuid") or "").strip()
            if nm and uid:
                pkg_uuids[_norm(nm)] = uid
    live_norm: Dict[str, str] = {_norm(k): str(v).strip() for k, v in (live_uuid_map or {}).items() if k and v}

    for key, meta in resolved.items():
        nm = meta["name"]
        nk = _norm(nm)
        if nk in live_norm and live_norm[nk]:
            meta["uuid"] = live_norm[nk]
        elif nk in pkg_uuids and pkg_uuids[nk]:
            meta["uuid"] = pkg_uuids[nk]
    return resolved


def build_o3_lcg_form_schema(
    concept_map: Dict[str, Dict[str, str]],
    *,
    encounter_type_uuid: str = "",
    form_name: str = "WHO Labour Care Guide",
    published: bool = True,
) -> Dict[str, Any]:
    """Generate a complete, 100% valid OpenMRS 3 React Form Engine JSON schema for WHO Labour Care Guide.

    - Section 1: Identifying Information & Labour Characteristics (Parity, Labour onset,
      Active labour diagnosis, Ruptured membranes, Risk factors).
    - Section 2: Repeating `obsGroup` (`LCG Observation`, `rendering: "repeating"`,
      `repeatOptions.addText = "Add Hourly Observation"`) with all 31 direct WHO LCG fields
      (1-level flat inside repeating group so O3 `cloneRepeatField` suffixes every field cleanly)
      and built-in non-blocking WHO Alert `warnsWhenExpression` validators.
    """
    header_qs: List[Dict[str, Any]] = []
    for hf in O3_LCG_HEADER_FIELDS:
        c = concept_map[hf["key"]]
        q_opts: Dict[str, Any] = {
            "concept": c["uuid"],
            "rendering": hf["rendering"],
        }
        if hf.get("disallowDecimals"):
            q_opts["disallowDecimals"] = True
        q: Dict[str, Any] = {
            "id": hf["id"],
            "label": hf["label"],
            "type": "obs",
            "required": False,
            "questionOptions": q_opts,
        }
        if hf["rendering"] == "datetime":
            q["datePickerFormat"] = "both"
        header_qs.append(q)

    row_qs: List[Dict[str, Any]] = []
    for spec in O3_LCG_ROW_FIELDS:
        c = concept_map[spec["key"]]
        q_opts = {
            "concept": c["uuid"],
            "rendering": spec["rendering"],
        }
        if spec.get("disallowDecimals"):
            q_opts["disallowDecimals"] = True
        if spec.get("step") is not None:
            q_opts["step"] = spec["step"]
        if spec.get("min") is not None:
            q_opts["min"] = str(spec["min"])
        if spec.get("max") is not None:
            q_opts["max"] = str(spec["max"])
        if spec.get("answers"):
            q_opts["answers"] = [
                {"concept": concept_map[ak]["uuid"], "label": albl}
                for ak, albl in spec["answers"]
            ]

        q = {
            "id": spec["id"],
            "label": spec["label"],
            "type": "obs",
            "required": bool(spec.get("required", False)),
            "questionOptions": q_opts,
        }
        if spec["rendering"] == "datetime":
            q["datePickerFormat"] = "both"
        if spec.get("questionInfo"):
            q["questionInfo"] = spec["questionInfo"]

        validators: List[Dict[str, Any]] = []
        if spec.get("warn_expr"):
            validators.append({
                "type": "js_expression",
                "warnsWhenExpression": spec["warn_expr"],
                "message": spec.get("warn_msg") or "WHO Alert threshold reached",
            })
        elif spec.get("warn_answer_keys"):
            conds = " || ".join(
                f"myValue === '{concept_map[ak]['uuid']}'"
                for ak in spec["warn_answer_keys"]
            )
            validators.append({
                "type": "js_expression",
                "warnsWhenExpression": conds,
                "message": spec.get("warn_msg") or "WHO Alert threshold reached",
            })
        if validators:
            q["validators"] = validators
        row_qs.append(q)

    obs_grp = concept_map["obs_group"]
    form_uuid = str(uuidlib.uuid5(_O3_FORM_NS, form_name.lower()))
    schema: Dict[str, Any] = {
        "name": form_name,
        "uuid": form_uuid,
        "version": "1.0",
        "published": bool(published),
        "retired": False,
        "description": "WHO Labour Care Guide (LCG) — Interactive hourly monitoring table and repeating observation form for OpenMRS 3.",
        "processor": "EncounterFormProcessor",
        "encounterType": encounter_type_uuid or "",
        "referencedForms": [],
        "pages": [
            {
                "label": "WHO Labour Care Guide",
                "sections": [
                    {
                        "label": "Section 1: Identifying Information & Labour Characteristics",
                        "isExpanded": "true",
                        "questions": header_qs,
                    },
                    {
                        "label": "Hourly Labour Care Guide Observations",
                        "isExpanded": "true",
                        "questions": [
                            {
                                "id": "lcg_observation_group",
                                "label": "Hourly Observation Entry",
                                "type": "obsGroup",
                                "questionOptions": {
                                    "concept": obs_grp["uuid"],
                                    "rendering": "repeating",
                                    "repeatOptions": {
                                        "addText": "Add Hourly Observation",
                                    },
                                },
                                "questions": row_qs,
                            }
                        ],
                    },
                ],
            }
        ],
    }
    return schema


def _find_top_level_sets(pkg: O3PackageData) -> List[Dict[str, Any]]:
    referenced: Set[str] = set()
    for s in pkg.concept_sets:
        for m in (s.get("set_members") or []):
            referenced.add(_norm(m))
    roots = [s for s in pkg.concept_sets if _norm(s.get("fully_specified_name") or s.get("name")) not in referenced]
    return roots or list(pkg.concept_sets)


def _find_repeating_row_set(
    root_set: Dict[str, Any],
    sets_by_norm: Dict[str, Dict[str, Any]],
) -> Dict[str, Any]:
    members = root_set.get("set_members") or []
    child_sets = [sets_by_norm[_norm(m)] for m in members if _norm(m) in sets_by_norm]
    if not child_sets:
        return root_set
    for cs in child_sets:
        nm = str(cs.get("fully_specified_name") or cs.get("name") or "").lower()
        if any(tok in nm for tok in ("observation", "section", "monitoring", "entry", "row", "record", "followup", "follow up")):
            return cs
    return child_sets[-1]


def build_o3_generic_tabular_forms_and_schemas(
    pkg: O3PackageData,
    *,
    live_uuid_map: Optional[Dict[str, str]] = None,
    encounter_type_uuid: str = "",
    published: bool = True,
) -> List[Tuple[Dict[str, Any], Dict[str, Any]]]:
    """Build `(o3_form_json, o3_live_table_schema)` pairs for ALL non-LCG tabular forms in `pkg`."""
    concepts_by_norm: Dict[str, Dict[str, Any]] = {
        _norm(c.get("fully_specified_name") or c.get("name")): c for c in pkg.concepts
    }
    sets_by_norm: Dict[str, Dict[str, Any]] = {
        _norm(s.get("fully_specified_name") or s.get("name")): s for s in pkg.concept_sets
    }
    live_norm: Dict[str, str] = {_norm(k): str(v).strip() for k, v in (live_uuid_map or {}).items() if k and v}

    def _uid(name: str, default_uuid: str = "") -> str:
        nk = _norm(name)
        if nk in live_norm and live_norm[nk]:
            return live_norm[nk]
        if default_uuid:
            return default_uuid
        if nk in concepts_by_norm and concepts_by_norm[nk].get("uuid"):
            return str(concepts_by_norm[nk]["uuid"])
        if nk in sets_by_norm and sets_by_norm[nk].get("uuid"):
            return str(sets_by_norm[nk]["uuid"])
        return str(uuidlib.uuid5(_O3_CONCEPT_NS, nk))

    def _collect_leaves(set_obj: Dict[str, Any], section_lbl: str, seen: Set[str]) -> List[Tuple[Dict[str, Any], str]]:
        sn = _norm(set_obj.get("fully_specified_name") or set_obj.get("name"))
        if sn in seen:
            return []
        seen.add(sn)
        out: List[Tuple[Dict[str, Any], str]] = []
        for m in (set_obj.get("set_members") or []):
            mk = _norm(m)
            if mk in sets_by_norm:
                sub = sets_by_norm[mk]
                sub_lbl = str(sub.get("short_name") or sub.get("fully_specified_name") or sub.get("name") or "")
                out.extend(_collect_leaves(sub, sub_lbl, seen))
            elif mk in concepts_by_norm:
                out.append((concepts_by_norm[mk], section_lbl))
        return out

    def _make_o3_question_and_col(c: Dict[str, Any], sec_lbl: str, prefix: str, used_ids: Set[str]) -> Tuple[Dict[str, Any], Dict[str, Any]]:
        cname = str(c.get("fully_specified_name") or c.get("name") or "")
        short = str(c.get("short_name") or cname)
        cuid = _uid(cname, str(c.get("uuid") or ""))
        dtype = str(c.get("datatype") or "Text")
        dl = dtype.lower()
        units = str(c.get("units") or "")
        lo = _safe_float(c.get("lowNormal"))
        hi = _safe_float(c.get("hiNormal"))
        allow_dec = bool(c.get("allowDecimal"))

        fid = _slug_id(prefix, short or cname, used_ids)
        disp_lbl = f"{sec_lbl} — {short}" if sec_lbl and sec_lbl.lower() != short.lower() else short
        if units and f"({units})" not in disp_lbl:
            disp_lbl = f"{disp_lbl} ({units})"

        q_opts: Dict[str, Any] = {"concept": cuid}
        answers_meta: List[Dict[str, str]] = []
        if dl == "coded":
            ans_list = c.get("answers") or []
            for a_raw in ans_list:
                if isinstance(a_raw, dict):
                    anm = str(a_raw.get("fully_specified_name") or a_raw.get("name") or a_raw.get("label") or "")
                    asn = str(a_raw.get("short_name") or a_raw.get("label") or anm)
                    auid = _uid(anm, str(a_raw.get("uuid") or a_raw.get("concept") or ""))
                else:
                    anm = str(a_raw)
                    ac = concepts_by_norm.get(_norm(anm), {})
                    asn = str(ac.get("short_name") or anm)
                    auid = _uid(anm, str(ac.get("uuid") or ""))
                if anm:
                    answers_meta.append({"name": anm, "shortName": asn, "uuid": auid})
            q_opts["rendering"] = "radio" if 1 <= len(answers_meta) <= 3 else "select"
            q_opts["answers"] = [{"concept": a["uuid"], "label": a["shortName"] or a["name"]} for a in answers_meta]
        elif dl == "numeric":
            q_opts["rendering"] = "number"
            if not allow_dec:
                q_opts["disallowDecimals"] = True
            else:
                q_opts["step"] = 0.1
        elif dl == "datetime":
            q_opts["rendering"] = "datetime"
        elif dl == "date":
            q_opts["rendering"] = "date"
        elif dl == "boolean":
            q_opts["rendering"] = "toggle"
        else:
            q_opts["rendering"] = "textarea" if any(w in cname.lower() for w in ("note", "comment", "assessment", "plan", "remark")) else "text"

        q: Dict[str, Any] = {
            "id": fid,
            "label": disp_lbl,
            "type": "obs",
            "required": False,
            "questionOptions": q_opts,
        }
        if dl == "datetime":
            q["datePickerFormat"] = "both"
        elif dl == "date":
            q["datePickerFormat"] = "calendar"

        if dl == "numeric" and (lo is not None or hi is not None):
            parts = []
            if lo is not None:
                parts.append(f"Number(myValue) < {lo}")
            if hi is not None:
                parts.append(f"Number(myValue) > {hi}")
            rng_txt = f"{lo if lo is not None else ''}–{hi if hi is not None else ''}".strip("–")
            q["questionInfo"] = f"Normal range: {rng_txt}{(' ' + units) if units else ''}"
            q["validators"] = [{
                "type": "js_expression",
                "warnsWhenExpression": f"myValue !== '' && myValue !== null && myValue !== undefined && ({' || '.join(parts)})",
                "message": f"Out of normal range ({rng_txt}{(' ' + units) if units else ''})",
            }]

        col_meta: Dict[str, Any] = {
            "key": fid,
            "fieldId": fid,
            "name": cname,
            "shortName": short,
            "uuid": cuid,
            "datatype": dtype,
            "rendering": q_opts["rendering"],
            "units": units,
            "lowNormal": lo,
            "hiNormal": hi,
            "section": sec_lbl,
            "answers": answers_meta,
        }
        return q, col_meta

    results: List[Tuple[Dict[str, Any], Dict[str, Any]]] = []
    roots = _find_top_level_sets(pkg)

    for root in roots:
        form_name = str(root.get("fully_specified_name") or root.get("name") or "Tabular Form")
        form_title = str(root.get("short_name") or form_name)
        form_uuid = _uid(form_name, str(root.get("uuid") or ""))
        row_set = _find_repeating_row_set(root, sets_by_norm)
        row_set_name = str(row_set.get("fully_specified_name") or row_set.get("name") or form_name)
        row_set_uuid = _uid(row_set_name, str(row_set.get("uuid") or ""))

        used_ids: Set[str] = set()
        prefix = re.sub(r"[^a-z0-9]+", "", form_title.lower())[:8] or "tab"

        header_qs: List[Dict[str, Any]] = []
        header_cols: List[Dict[str, Any]] = []
        if _norm(row_set_name) != _norm(form_name):
            seen_h: Set[str] = {_norm(form_name), _norm(row_set_name)}
            for m in (root.get("set_members") or []):
                mk = _norm(m)
                if mk == _norm(row_set_name):
                    continue
                if mk in sets_by_norm:
                    for c, sl in _collect_leaves(sets_by_norm[mk], "", seen_h):
                        q, col = _make_o3_question_and_col(c, sl, prefix, used_ids)
                        header_qs.append(q)
                        header_cols.append(col)
                elif mk in concepts_by_norm:
                    q, col = _make_o3_question_and_col(concepts_by_norm[mk], "", prefix, used_ids)
                    header_qs.append(q)
                    header_cols.append(col)

        row_leaves = _collect_leaves(row_set, "", set())
        if not row_leaves:
            continue
        row_qs: List[Dict[str, Any]] = []
        row_cols: List[Dict[str, Any]] = []
        for c, sl in row_leaves:
            q, col = _make_o3_question_and_col(c, sl, prefix, used_ids)
            row_qs.append(q)
            row_cols.append(col)

        time_key = ""
        for col in row_cols:
            if col["datatype"].lower() in ("datetime", "date"):
                time_key = col["key"]
                break

        sections: List[Dict[str, Any]] = []
        if header_qs:
            sections.append({
                "label": f"{form_title} — Header",
                "isExpanded": "true",
                "questions": header_qs,
            })
        sections.append({
            "label": f"{form_title} — Tabular Entries",
            "isExpanded": "true",
            "questions": [
                {
                    "id": f"{prefix}_row_group",
                    "label": f"{form_title} Entry",
                    "type": "obsGroup",
                    "questionOptions": {
                        "concept": row_set_uuid,
                        "rendering": "repeating",
                        "repeatOptions": {
                            "addText": f"Add {form_title} Row",
                        },
                    },
                    "questions": row_qs,
                }
            ],
        })

        o3_form = {
            "name": form_title,
            "uuid": str(uuidlib.uuid5(_O3_FORM_NS, form_title.lower())),
            "version": "1.0",
            "published": bool(published),
            "retired": False,
            "description": f"{form_title} — Tabular repeating observation form for OpenMRS 3.",
            "processor": "EncounterFormProcessor",
            "encounterType": encounter_type_uuid or "",
            "referencedForms": [],
            "pages": [{"label": form_title, "sections": sections}],
        }

        live_schema = {
            "kind": "tabular",
            "title": form_title,
            "formName": form_title,
            "formConceptName": form_name,
            "formUuid": form_uuid,
            "rowSetName": row_set_name,
            "rowSetUuid": row_set_uuid,
            "rowGroupId": f"{prefix}_row_group",
            "addButtonText": f"Add {form_title} Row",
            "timeColumnKey": time_key,
            "defaultOrientation": "flowsheet" if len(row_cols) > 8 else "rows",
            "headerFields": header_cols,
            "columns": row_cols,
        }
        results.append((o3_form, live_schema))

    return results


# ---------------------------------------------------------------------------
# OpenMRS 3 Live Auto-Updating In-Form Table Script (`imnid-tabular-o3.js`)
# ---------------------------------------------------------------------------
def _o3_live_table_css() -> str:
    return """
.imnid-o3-host {
  font-family: "IBM Plex Sans", -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Arial, sans-serif;
  color: #1e293b;
  background: #ffffff;
  border: 1px solid #cbd5e1;
  border-radius: 6px;
  padding: 10px 12px;
  margin: 0 0 14px 0;
  font-size: 12px;
  line-height: 1.35;
  box-sizing: border-box;
  width: 100%;
  flex-shrink: 0;
}
.imnid-o3-topbar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  border-bottom: 2px solid #0f766e;
  padding-bottom: 7px;
  margin-bottom: 8px;
}
.imnid-o3-title { font-size: 15px; font-weight: 700; color: #0f4c5c; margin: 0; }
.imnid-o3-sub { font-size: 11px; color: #475569; margin-top: 2px; }
.imnid-o3-badge {
  display: inline-block; padding: 1px 6px; border-radius: 999px;
  background: #ccfbf1; color: #0f766e; font-weight: 700; margin-right: 5px;
}
.imnid-o3-actions { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; }
.imnid-o3-btn {
  display: inline-flex; align-items: center; gap: 4px;
  padding: 4px 10px; border-radius: 4px; border: 1px solid #cbd5e1;
  background: #f8fafc; color: #0f172a; font-size: 11.5px; font-weight: 600; cursor: pointer;
}
.imnid-o3-btn:hover { background: #e2e8f0; }
.imnid-o3-btn-primary { background: #0f766e; border-color: #0f766e; color: #ffffff; }
.imnid-o3-btn-primary:hover { background: #115e59; }
.imnid-o3-alert-banner {
  padding: 6px 10px; border-radius: 4px; margin-bottom: 8px;
  background: #fff1f2; border: 1px solid #f43f5e; color: #9f1239; font-size: 11.5px; font-weight: 600;
}
.imnid-o3-hgrid {
  display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
  gap: 6px 10px; padding: 7px 9px; background: #f8fafc;
  border: 1px solid #cbd5e1; border-radius: 4px; margin-bottom: 8px;
}
.imnid-o3-hlbl { font-size: 10px; font-weight: 700; text-transform: uppercase; color: #475569; }
.imnid-o3-hval { font-size: 12px; font-weight: 600; color: #0f172a; margin-top: 1px; }
.imnid-o3-twrap { width: 100%; overflow-x: auto; border: 1px solid #64748b; }
table.imnid-o3-lcg-tbl {
  width: 100%; min-width: 840px; border-collapse: collapse; table-layout: fixed; background: #ffffff;
}
table.imnid-o3-lcg-tbl th, table.imnid-o3-lcg-tbl td {
  border: 1px solid #94a3b8 !important; padding: 3px 4px !important;
  text-align: center !important; vertical-align: middle !important;
  font-size: 11px !important; word-wrap: break-word;
}
table.imnid-o3-lcg-tbl thead tr th { background: #f1f5f9 !important; color: #0f172a !important; font-weight: 700 !important; }
table.imnid-o3-lcg-tbl td.imnid-o3-sec-col {
  width: 26px !important; background: #f1f5f9 !important; font-weight: 800 !important;
  font-size: 9px !important; color: #0f4c5c !important; writing-mode: vertical-rl;
  transform: rotate(180deg); letter-spacing: 0.5px; padding: 6px 2px !important; white-space: nowrap;
}
table.imnid-o3-lcg-tbl th.imnid-o3-param-col, table.imnid-o3-lcg-tbl td.imnid-o3-param-col {
  width: 134px; text-align: left !important; font-weight: 600 !important;
  background: #f8fafc !important; color: #0f172a !important; padding-left: 7px !important;
  word-break: normal !important; overflow-wrap: normal !important;
}
table.imnid-o3-lcg-tbl th.imnid-o3-alert-col, table.imnid-o3-lcg-tbl td.imnid-o3-alert-col {
  width: 72px; background: #fef2f2 !important; color: #991b1b !important; font-weight: 700 !important; font-size: 9.5px !important;
}
table.imnid-o3-lcg-tbl th.imnid-o3-hr-col, table.imnid-o3-lcg-tbl td.imnid-o3-hr-col { width: 42px; }
table.imnid-o3-lcg-tbl thead tr th.imnid-o3-s1 { background: #0f766e !important; color: #ffffff !important; }
table.imnid-o3-lcg-tbl thead tr th.imnid-o3-s2 { background: #0369a1 !important; color: #ffffff !important; }
.imnid-o3-s2-sep { border-left: 3px solid #0f172a !important; }
.imnid-o3-sec-div td { border-top: 2px solid #475569 !important; }
.imnid-o3-cell-alert { background: #fee2e2 !important; color: #991b1b !important; font-weight: 800 !important; }
.imnid-o3-circle {
  display: inline-block; min-width: 20px; padding: 1px 4px;
  border: 2px solid #dc2626; border-radius: 999px; background: #ffffff; color: #b91c1c; font-weight: 800;
}
.imnid-o3-plot-x { color: #0f4c5c; font-weight: 900; font-size: 13px; }
.imnid-o3-plot-o { color: #0369a1; font-weight: 900; font-size: 13px; }
.imnid-o3-plot-p { color: #7c3aed; font-weight: 900; font-size: 11px; margin-left: 2px; }
table.imnid-o3-gen-tbl { width: 100%; border-collapse: collapse; background: #ffffff; }
table.imnid-o3-gen-tbl th, table.imnid-o3-gen-tbl td {
  border: 1px solid #cbd5e1 !important; padding: 5px 7px !important; font-size: 11.5px !important; text-align: left !important;
}
table.imnid-o3-gen-tbl thead tr th { background: #0f766e !important; color: #ffffff !important; font-weight: 700 !important; white-space: nowrap; }
table.imnid-o3-gen-tbl tbody tr:nth-child(even) td { background: #f8fafc; }
.imnid-o3-divider {
  margin-top: 9px; padding: 5px 9px; background: #f0fdfa;
  border: 1px solid #99f6e4; border-left: 4px solid #0f766e; border-radius: 4px;
  font-size: 11px; font-weight: 700; color: #0f4c5c;
}
.imnid-o3-legend { margin-top: 6px; font-size: 10.5px; color: #475569; }
@media print {
  .imnid-o3-actions, .imnid-o3-divider { display: none !important; }
  .imnid-o3-host { border: none; padding: 0; }
}
""".strip()


def render_o3_live_table_engine_block(template_version: Optional[str] = None) -> str:
    """Render the zero-dependency ES5 live table engine for OpenMRS 3 SPA (`imnid-tabular-o3.js`)."""
    ver = template_version or datetime.datetime.now().strftime("%Y%m%d%H%M%S")
    css_json = json.dumps(_o3_live_table_css(), ensure_ascii=False)
    lcg_header_spec = json.dumps([{"key": f["key"], "id": f["id"], "rendering": f["rendering"]} for f in O3_LCG_HEADER_FIELDS])
    lcg_row_spec = json.dumps([{"key": f["key"], "id": f["id"], "rendering": f["rendering"]} for f in O3_LCG_ROW_FIELDS])
    return f"""{O3_TABULAR_ENGINE_START}
;(function () {{
    'use strict';

    var _g = typeof globalThis !== 'undefined' ? globalThis : (typeof window !== 'undefined' ? window : this);
    var IMNID_O3_VERSION = {json.dumps(ver)};
    var IMNID_O3_CSS = {css_json};
    var LCG_HEADER_SPEC = {lcg_header_spec};
    var LCG_ROW_SPEC = {lcg_row_spec};

    var SHORT_CODES = {{
        ans_yes: 'Y', ans_no: 'N', ans_declined: 'D',
        ans_supine: 'SP', ans_mobile: 'MO',
        ans_decel_none: 'N', ans_decel_early: 'E', ans_decel_late: 'L', ans_decel_variable: 'V',
        ans_af_intact: 'I', ans_af_clear: 'C', ans_af_meconium: 'M', ans_af_blood: 'B',
        ans_pos_anterior: 'A', ans_pos_posterior: 'P', ans_pos_transverse: 'T',
        ans_grade_0: '0', ans_grade_1: '+', ans_grade_2: '++', ans_grade_3: '+++',
        ans_negative: 'Neg', ans_stage_1: '1st', ans_stage_2: '2nd'
    }};

    var ANSWER_ALIASES = {{
        'yes': 'ans_yes', 'no': 'ans_no', 'declined': 'ans_declined',
        'supine': 'ans_supine', 'mobile': 'ans_mobile',
        'none': 'ans_decel_none', 'no deceleration': 'ans_decel_none',
        'early': 'ans_decel_early', 'early deceleration': 'ans_decel_early',
        'late': 'ans_decel_late', 'late deceleration': 'ans_decel_late',
        'variable': 'ans_decel_variable', 'variable deceleration': 'ans_decel_variable',
        'intact': 'ans_af_intact', 'membranes intact': 'ans_af_intact',
        'clear': 'ans_af_clear', 'clear liquor': 'ans_af_clear',
        'meconium': 'ans_af_meconium', 'meconium liquor': 'ans_af_meconium',
        'blood': 'ans_af_blood', 'blood-stained': 'ans_af_blood', 'blood-stained liquor': 'ans_af_blood',
        'anterior': 'ans_pos_anterior', 'posterior': 'ans_pos_posterior', 'transverse': 'ans_pos_transverse',
        '0': 'ans_grade_0', 'grade 0': 'ans_grade_0',
        '1+': 'ans_grade_1', '+': 'ans_grade_1', 'grade 1+': 'ans_grade_1',
        '2+': 'ans_grade_2', '++': 'ans_grade_2', 'grade 2+': 'ans_grade_2',
        '3+': 'ans_grade_3', '+++': 'ans_grade_3', 'grade 3+': 'ans_grade_3',
        'negative': 'ans_negative',
        'active first stage': 'ans_stage_1', 'second stage': 'ans_stage_2'
    }};

    var CODED_LCG_KEYS = {{
        companion: true, pain_relief: true, oral_fluid: true, posture: true,
        fhr_decel: true, amniotic_fluid: true, fetal_position: true, caput: true,
        moulding: true, urine_protein: true, urine_acetone: true, stage_of_labour: true, pushing: true
    }};

    var CERVIX_LAG = {{ 5: 6.0, 6: 5.0, 7: 3.0, 8: 2.5, 9: 2.0 }};

    function normStr(s) {{ return String(s || '').replace(/\\s+/g, ' ').trim().toLowerCase(); }}
    function pad2(n) {{ return (n < 10 ? '0' : '') + n; }}
    function escHtml(s) {{
        return String(s === undefined || s === null ? '' : s)
            .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
    }}

    function parseDateSafe(v) {{
        if (!v) return null;
        if (v instanceof Date) return isNaN(v.getTime()) ? null : v;
        var s = String(v).trim();
        if (!s) return null;
        // Handle DD/MM/YYYY [HH:MM] common in O3 Carbon DatePicker
        var dm = s.match(/^(\\d{{1,2}})\\/(\\d{{1,2}})\\/(\\d{{4}})(?:\\s+(\\d{{1,2}}):(\\d{{2}}))?/);
        if (dm) {{
            var d1 = new Date(Number(dm[3]), Number(dm[2]) - 1, Number(dm[1]), Number(dm[4] || 0), Number(dm[5] || 0), 0);
            if (!isNaN(d1.getTime())) return d1;
        }}
        if (/^\\d{{4}}-\\d{{2}}-\\d{{2}} \\d{{2}}:\\d{{2}}/.test(s)) s = s.replace(' ', 'T');
        var d2 = new Date(s);
        return isNaN(d2.getTime()) ? null : d2;
    }}

    function fmtDateTime(v) {{
        if (!v) return '-';
        var d = parseDateSafe(v);
        if (!d) return String(v);
        return d.getFullYear() + '-' + pad2(d.getMonth() + 1) + '-' + pad2(d.getDate()) + ' ' + pad2(d.getHours()) + ':' + pad2(d.getMinutes());
    }}

    function fmtTimeOnly(v) {{
        if (!v) return ':';
        var s = String(v).trim();
        var hm = s.match(/^(\\d{{1,2}}):(\\d{{2}})$/);
        if (hm) return pad2(Number(hm[1])) + ':' + hm[2];
        var d = parseDateSafe(s);
        if (!d) return ':';
        return pad2(d.getHours()) + ':' + pad2(d.getMinutes());
    }}

    function buildLcgLookup(cmap) {{
        var byUuid = {{}}, byName = {{}};
        Object.keys(cmap || {{}}).forEach(function (k) {{
            var item = cmap[k];
            if (!item) return;
            if (item.uuid) byUuid[normStr(item.uuid)] = k;
            if (item.name) byName[normStr(item.name)] = k;
        }});
        return {{ byUuid: byUuid, byName: byName }};
    }}

    function resolveLcgKey(obj, maps, allowAlias) {{
        if (obj === null || obj === undefined || obj === '') return null;
        if (typeof obj === 'string' || typeof obj === 'number') {{
            var s = normStr(obj);
            return maps.byUuid[s] || maps.byName[s] || (allowAlias ? ANSWER_ALIASES[s] || null : null);
        }}
        if (obj.uuid && maps.byUuid[normStr(obj.uuid)]) return maps.byUuid[normStr(obj.uuid)];
        var cands = [];
        if (obj.name && typeof obj.name === 'object' && obj.name.name) cands.push(obj.name.name);
        else if (typeof obj.name === 'string') cands.push(obj.name);
        if (obj.display) cands.push(obj.display);
        if (obj.shortName) cands.push(obj.shortName);
        for (var i = 0; i < cands.length; i++) {{
            var n = normStr(cands[i]);
            if (n && maps.byName[n]) return maps.byName[n];
            if (allowAlias && n && ANSWER_ALIASES[n]) return ANSWER_ALIASES[n];
        }}
        return null;
    }}

    function evaluateLcgAlerts(entry, allEntries) {{
        var alerts = {{}};
        var v = entry.values || {{}};
        var num = function (k) {{
            var x = v[k];
            if (x === undefined || x === null || x === '') return null;
            var n = Number(x);
            return isNaN(n) ? null : n;
        }};
        if (v.companion === 'ans_no') alerts.companion = 'Supportive care: No companion';
        if (v.pain_relief === 'ans_no') alerts.pain_relief = 'Supportive care: No pain relief';
        if (v.oral_fluid === 'ans_no') alerts.oral_fluid = 'Supportive care: No oral fluid';
        if (v.posture === 'ans_supine') alerts.posture = 'Supportive care: Supine posture';
        var fhr = num('fhr_baseline');
        if (fhr !== null && (fhr < 110 || fhr >= 160)) alerts.fhr_baseline = 'Baseline FHR alert (<110 or >=160): ' + fhr;
        if (v.fhr_decel === 'ans_decel_late') alerts.fhr_decel = 'FHR deceleration: Late';
        if (v.amniotic_fluid === 'ans_af_meconium' || v.amniotic_fluid === 'ans_af_blood') {{
            alerts.amniotic_fluid = 'Amniotic fluid: ' + (v.amniotic_fluid === 'ans_af_blood' ? 'Blood-stained' : 'Meconium');
        }}
        if (v.fetal_position === 'ans_pos_posterior' || v.fetal_position === 'ans_pos_transverse') {{
            alerts.fetal_position = 'Fetal position: ' + (v.fetal_position === 'ans_pos_posterior' ? 'Posterior' : 'Transverse');
        }}
        if (v.caput === 'ans_grade_3') alerts.caput = 'Caput: +++';
        if (v.moulding === 'ans_grade_3') alerts.moulding = 'Moulding: +++';
        var pulse = num('pulse');
        if (pulse !== null && (pulse < 60 || pulse >= 120)) alerts.pulse = 'Pulse alert (<60 or >=120): ' + pulse;
        var sbp = num('systolic_bp');
        if (sbp !== null && (sbp < 80 || sbp >= 140)) alerts.systolic_bp = 'Systolic BP alert (<80 or >=140): ' + sbp;
        var dbp = num('diastolic_bp');
        if (dbp !== null && dbp >= 90) alerts.diastolic_bp = 'Diastolic BP alert (>=90): ' + dbp;
        var temp = num('temperature');
        if (temp !== null && (temp < 35.0 || temp >= 37.5)) alerts.temperature = 'Temperature alert (<35.0 or >=37.5): ' + temp;
        if (v.urine_protein === 'ans_grade_2' || v.urine_protein === 'ans_grade_3' ||
            v.urine_acetone === 'ans_grade_2' || v.urine_acetone === 'ans_grade_3') {{
            alerts.urine = 'Urine alert (P++ / A++)';
        }}
        var c10 = num('contractions_per_10');
        if (c10 !== null && (c10 <= 2 || c10 > 5)) alerts.contractions_per_10 = 'Contractions alert (<=2 or >5): ' + c10;
        var dur = num('contraction_duration');
        if (dur !== null && (dur < 20 || dur > 60)) alerts.contraction_duration = 'Duration alert (<20 or >60s): ' + dur;
        var cx = num('cervix');
        if (cx !== null && entry.obsTimeMs && Array.isArray(allEntries)) {{
            var rCx = Math.round(cx), limitH = CERVIX_LAG[rCx];
            if (limitH) {{
                var earliest = entry.obsTimeMs;
                for (var i = 0; i < allEntries.length; i++) {{
                    var o = allEntries[i];
                    if (!o || !o.obsTimeMs || o.obsTimeMs > entry.obsTimeMs) continue;
                    var oCx = o.values && o.values.cervix !== undefined && o.values.cervix !== '' ? Math.round(Number(o.values.cervix)) : null;
                    if (oCx === rCx && o.obsTimeMs < earliest) earliest = o.obsTimeMs;
                    else if (oCx !== null && oCx < rCx) earliest = entry.obsTimeMs;
                }}
                var hrs = (entry.obsTimeMs - earliest) / 3600000.0;
                if (hrs >= limitH) alerts.cervix = 'Cervix lag alert: ' + rCx + 'cm for ' + hrs.toFixed(1) + 'h';
            }}
        }}
        return alerts;
    }}

    function buildLcgDisplay(entry) {{
        var v = entry.values || {{}}, d = {{}};
        ['companion', 'pain_relief', 'oral_fluid', 'posture', 'fhr_decel', 'amniotic_fluid', 'fetal_position', 'caput', 'moulding'].forEach(function (k) {{
            if (v[k]) d[k] = SHORT_CODES[v[k]] || v[k];
        }});
        ['fhr_baseline', 'pulse', 'systolic_bp', 'diastolic_bp', 'temperature', 'contractions_per_10', 'contraction_duration', 'medicine', 'iv_fluids', 'assessment', 'plan', 'initials'].forEach(function (k) {{
            if (v[k] !== undefined && v[k] !== null && v[k] !== '') d[k] = String(v[k]);
        }});
        var u = [];
        if (v.urine_protein === 'ans_negative') u.push('P-');
        else if (v.urine_protein) u.push('P' + (SHORT_CODES[v.urine_protein] || v.urine_protein));
        if (v.urine_acetone === 'ans_negative') u.push('A-');
        else if (v.urine_acetone) u.push('A' + (SHORT_CODES[v.urine_acetone] || v.urine_acetone));
        if (u.length) d.urine = u.join(' ');
        var ox = [];
        if (v.oxytocin_conc !== undefined && v.oxytocin_conc !== null && v.oxytocin_conc !== '') ox.push(v.oxytocin_conc + 'U/L');
        if (v.oxytocin_rate !== undefined && v.oxytocin_rate !== null && v.oxytocin_rate !== '') ox.push(v.oxytocin_rate + 'd/m');
        if (ox.length) d.oxytocin = ox.join(' / ');
        return d;
    }}

    function parseSavedObsToLcg(obsList, cmap) {{
        var maps = buildLcgLookup(cmap);
        var header = {{ parity: '', labour_onset: '', active_diagnosis: '', ruptured_membranes: '', risk_factors: '' }};
        var entries = [];
        function collect(node, target) {{
            if (!node || node.voided) return;
            var gms = node.groupMembers || [];
            if (gms.length) {{ for (var i = 0; i < gms.length; i++) collect(gms[i], target); return; }}
            var k = resolveLcgKey(node.concept, maps, false);
            if (!k) return;
            var raw = node.value;
            if (raw === undefined || raw === null || raw === '') return;
            if (CODED_LCG_KEYS[k] || (typeof raw === 'object' && !(raw instanceof Date))) {{
                var ak = resolveLcgKey(raw, maps, true);
                target[k] = ak || (typeof raw === 'object' ? (raw.display || (raw.name && raw.name.name) || '') : String(raw));
            }} else {{
                target[k] = raw;
            }}
        }}
        function visit(node) {{
            if (!node || node.voided) return;
            var k = resolveLcgKey(node.concept, maps, false);
            if (k === 'root_form') {{
                (node.groupMembers || []).forEach(visit);
                return;
            }}
            if (k === 'obs_group') {{
                var vals = {{}};
                collect(node, vals);
                if (Object.keys(vals).length === 0) return;
                var ts = vals.obs_time || node.obsDatetime || '';
                var dt = parseDateSafe(ts);
                entries.push({{
                    origIndex: entries.length,
                    obsUuid: node.uuid || null,
                    obs_time: ts,
                    obsTimeMs: dt ? dt.getTime() : 0,
                    stage: vals.stage_of_labour === 'ans_stage_2' ? 2 : 1,
                    pushingYes: vals.pushing === 'ans_yes',
                    values: vals
                }});
                return;
            }}
            if (k === 'parity' || k === 'labour_onset' || k === 'active_diagnosis' || k === 'ruptured_membranes' || k === 'risk_factors') {{
                if (node.value !== undefined && node.value !== null && node.value !== '') header[k] = node.value;
            }}
        }}
        (obsList || []).forEach(visit);
        return {{ header: header, entries: entries }};
    }}

    // Extract live O3 Form Engine field value for a specific fieldId (e.g. 'lcg_fhr_baseline' or 'lcg_fhr_baseline_1')
    function readO3FieldFromDom(formEl, fieldId, rendering) {{
        if (!formEl || !fieldId) return '';
        var escId = fieldId.replace(/"/g, '\\"');

        // 1. Radio group: input[type="radio"][name="<fieldId>"]:checked -> value is answer concept UUID!
        if (rendering === 'radio') {{
            var checked = formEl.querySelector('input[type="radio"][name="' + escId + '"]:checked');
            if (checked) return checked.value || '';
            return '';
        }}

        // 2. Toggle / Checkbox
        if (rendering === 'toggle') {{
            var tgl = formEl.querySelector('input[id="' + escId + '"], button[id="' + escId + '"]');
            if (!tgl) return '';
            if (tgl.type === 'checkbox') return tgl.checked ? 'true' : 'false';
            if (tgl.getAttribute('aria-checked') !== null) return tgl.getAttribute('aria-checked') === 'true' ? 'true' : 'false';
            return '';
        }}

        // 3. Date / Datetime (O3 Carbon DatePicker + TimePicker share id=field.id!)
        if (rendering === 'datetime' || rendering === 'date') {{
            var matches = formEl.querySelectorAll('[id="' + escId + '"]');
            var dateStr = '', timeStr = '';
            for (var i = 0; i < matches.length; i++) {{
                var el = matches[i];
                var tag = (el.tagName || '').toLowerCase();
                if (tag === 'input') {{
                    var tp = (el.getAttribute('type') || 'text').toLowerCase();
                    var v = (el.value || '').trim();
                    if (tp === 'time') {{ if (v) timeStr = v; }}
                    else {{ if (v) dateStr = v; }}
                }}
            }}
            if (dateStr && timeStr) return dateStr + ' ' + timeStr;
            return dateStr || timeStr || '';
        }}

        // 4. Select / Carbon Dropdown (<div id=field.id><button><span class="cds--list-box__label">...</span></button></div> or <select>)
        if (rendering === 'select') {{
            var sel = formEl.querySelector('[id="' + escId + '"]');
            if (!sel) return '';
            var stag = (sel.tagName || '').toLowerCase();
            if (stag === 'select') {{
                if (sel.selectedIndex >= 0 && sel.options && sel.options[sel.selectedIndex]) {{
                    var ov = sel.options[sel.selectedIndex].value;
                    var ot = (sel.options[sel.selectedIndex].text || '').trim();
                    return ov || (/^choose|^select/i.test(ot) ? '' : ot);
                }}
                return sel.value || '';
            }}
            var lbl = sel.querySelector('.cds--list-box__label, [role="combobox"], button');
            var txt = lbl ? (lbl.textContent || '').trim() : '';
            if (!txt || /^choose an option$|^select an option$/i.test(txt)) return '';
            return txt;
        }}

        // 5. Number / Text / Textarea
        var inp = formEl.querySelector('input[id="' + escId + '"], textarea[id="' + escId + '"], input[name="' + escId + '"], textarea[name="' + escId + '"]');
        if (!inp) return '';
        return (inp.value || '').trim();
    }}

    // Discover all repeat suffixes present in DOM for a repeating field prefix (returns ['', '_1', '_2', ...])
    function discoverRepeatSuffixes(formEl, sampleBaseIds) {{
        var suffixSet = {{ '': true }};
        if (!formEl || !sampleBaseIds || !sampleBaseIds.length) return [''];
        var allEls = formEl.querySelectorAll('[id], input[name]');
        for (var i = 0; i < allEls.length; i++) {{
            var idv = allEls[i].getAttribute('id') || allEls[i].getAttribute('name') || '';
            if (!idv) continue;
            for (var j = 0; j < sampleBaseIds.length; j++) {{
                var base = sampleBaseIds[j];
                if (idv === base) {{ suffixSet[''] = true; break; }}
                if (idv.indexOf(base + '_') === 0) {{
                    var rest = idv.slice(base.length + 1);
                    if (/^\\d+$/.test(rest)) {{ suffixSet['_' + rest] = true; break; }}
                }}
            }}
        }}
        return Object.keys(suffixSet).sort(function (a, b) {{
            var na = a ? Number(a.slice(1)) : 0;
            var nb = b ? Number(b.slice(1)) : 0;
            return na - nb;
        }});
    }}

    // Pure extraction function (exposed on globalThis for Node.js VM tests!)
    function extractLiveLcgFromDom(formEl, cmap) {{
        var maps = buildLcgLookup(cmap);
        var header = {{ parity: '', labour_onset: '', active_diagnosis: '', ruptured_membranes: '', risk_factors: '' }};
        LCG_HEADER_SPEC.forEach(function (hf) {{
            var v = readO3FieldFromDom(formEl, hf.id, hf.rendering);
            if (v !== '') header[hf.key] = v;
        }});

        var suffixes = discoverRepeatSuffixes(formEl, ['lcg_obs_time', 'lcg_fhr_baseline', 'lcg_cervix', 'lcg_pulse', 'lcg_companion']);
        var entries = [];
        suffixes.forEach(function (sfx, idx) {{
            var vals = {{}};
            LCG_ROW_SPEC.forEach(function (rf) {{
                var raw = readO3FieldFromDom(formEl, rf.id + sfx, rf.rendering);
                if (raw === '' || raw === null || raw === undefined) return;
                if (CODED_LCG_KEYS[rf.key]) {{
                    var ak = resolveLcgKey(raw, maps, true);
                    if (ak) vals[rf.key] = ak;
                }} else {{
                    vals[rf.key] = raw;
                }}
            }});
            if (Object.keys(vals).length === 0) return;
            var ts = vals.obs_time || '';
            var dt = parseDateSafe(ts);
            entries.push({{
                origIndex: idx,
                obsUuid: null,
                obs_time: ts,
                obsTimeMs: dt ? dt.getTime() : 0,
                stage: vals.stage_of_labour === 'ans_stage_2' ? 2 : 1,
                pushingYes: vals.pushing === 'ans_yes',
                values: vals,
                _isLive: true
            }});
        }});
        return {{ header: header, entries: entries }};
    }}

    function finalizeLcgModel(savedData, liveData) {{
        var header = {{
            parity: (liveData.header && liveData.header.parity) || (savedData.header && savedData.header.parity) || '',
            labour_onset: (liveData.header && liveData.header.labour_onset) || (savedData.header && savedData.header.labour_onset) || '',
            active_diagnosis: (liveData.header && liveData.header.active_diagnosis) || (savedData.header && savedData.header.active_diagnosis) || '',
            ruptured_membranes: (liveData.header && liveData.header.ruptured_membranes) || (savedData.header && savedData.header.ruptured_membranes) || '',
            risk_factors: (liveData.header && liveData.header.risk_factors) || (savedData.header && savedData.header.risk_factors) || ''
        }};
        var entries = (savedData.entries || []).concat(liveData.entries || []).map(function (e, i) {{
            return {{
                origIndex: i,
                obsUuid: e.obsUuid || null,
                obs_time: e.obs_time || '',
                obsTimeMs: e.obsTimeMs || 0,
                stage: e.stage === 2 ? 2 : 1,
                pushingYes: Boolean(e.pushingYes),
                values: e.values || {{}},
                display: {{}},
                alerts: {{}}
            }};
        }});
        entries.sort(function (a, b) {{
            var am = a.obsTimeMs || Number.MAX_SAFE_INTEGER;
            var bm = b.obsTimeMs || Number.MAX_SAFE_INTEGER;
            if (am !== bm) return am - bm;
            return a.origIndex - b.origIndex;
        }});
        var alertSummary = [];
        for (var i = 0; i < entries.length; i++) {{
            entries[i].display = buildLcgDisplay(entries[i]);
            entries[i].alerts = evaluateLcgAlerts(entries[i], entries);
            var aks = Object.keys(entries[i].alerts);
            for (var j = 0; j < aks.length; j++) {{
                if (alertSummary.indexOf(entries[i].alerts[aks[j]]) === -1) alertSummary.push(entries[i].alerts[aks[j]]);
            }}
        }}
        return {{ header: header, entries: entries, alertSummary: alertSummary }};
    }}

    function renderLcgTableHtml(model, state) {{
        var s1 = model.entries.filter(function (e) {{ return e.stage !== 2; }});
        var s2 = model.entries.filter(function (e) {{ return e.stage === 2; }});
        var slots = [];
        for (var i = 0; i < 12; i++) slots.push({{ stage: 1, hr: i + 1, sep: false, entry: s1[i] || null }});
        for (var j = 0; j < 3; j++) slots.push({{ stage: 2, hr: j + 1, sep: j === 0, entry: s2[j] || null }});

        var html = [];
        html.push('<div class="imnid-o3-topbar"><div>');
        html.push('<h3 class="imnid-o3-title">WHO LABOUR CARE GUIDE (LCG)</h3>');
        html.push('<div class="imnid-o3-sub"><span class="imnid-o3-badge">Live in Form</span>' + model.entries.length + ' observation(s) recorded');
        if (model.alertSummary.length) html.push(' &bull; <strong style="color:#dc2626;">' + model.alertSummary.length + ' ACTIVE WHO ALERT(S)</strong>');
        html.push('</div></div><div class="imnid-o3-actions">');
        html.push('<button type="button" class="imnid-o3-btn imnid-o3-btn-primary" data-imnid-action="add">+ Add Hour</button>');
        html.push('<button type="button" class="imnid-o3-btn" data-imnid-action="fields">Fields &#8595;</button>');
        html.push('<button type="button" class="imnid-o3-btn" data-imnid-action="print">Print LCG</button>');
        html.push('<button type="button" class="imnid-o3-btn" data-imnid-action="toggle">' + (state.collapsed ? 'Show Table' : 'Hide Table') + '</button>');
        html.push('</div></div>');

        if (model.alertSummary.length) {{
            html.push('<div class="imnid-o3-alert-banner">WHO ALERT TRIGGERED: ' + escHtml(model.alertSummary.join(' | ')) + ' &mdash; Circle observation, alert senior midwife/doctor, document Assessment &amp; Plan.</div>');
        }}
        if (state.collapsed) return html.join('');

        var h = model.header || {{}};
        html.push('<div class="imnid-o3-hgrid">');
        html.push('<div><div class="imnid-o3-hlbl">Parity</div><div class="imnid-o3-hval">' + escHtml(h.parity || '-') + '</div></div>');
        html.push('<div><div class="imnid-o3-hlbl">Labour Onset</div><div class="imnid-o3-hval">' + escHtml(fmtDateTime(h.labour_onset)) + '</div></div>');
        html.push('<div><div class="imnid-o3-hlbl">Active Labour Diagnosis</div><div class="imnid-o3-hval">' + escHtml(fmtDateTime(h.active_diagnosis)) + '</div></div>');
        html.push('<div><div class="imnid-o3-hlbl">Ruptured Membranes</div><div class="imnid-o3-hval">' + escHtml(fmtDateTime(h.ruptured_membranes)) + '</div></div>');
        html.push('<div><div class="imnid-o3-hlbl">Risk Factors</div><div class="imnid-o3-hval">' + escHtml(h.risk_factors || 'None recorded') + '</div></div>');
        html.push('</div>');

        html.push('<div class="imnid-o3-twrap"><table class="imnid-o3-lcg-tbl"><colgroup><col style="width:26px;"/><col style="width:134px;"/><col style="width:72px;"/>');
        for (var c = 0; c < 15; c++) html.push('<col style="width:42px;"/>');
        html.push('</colgroup><thead>');
        html.push('<tr><th colspan="2" class="imnid-o3-param-col">Time</th><th class="imnid-o3-alert-col">HH:MM</th>');
        slots.forEach(function (sl) {{
            html.push('<th class="imnid-o3-hr-col' + (sl.sep ? ' imnid-o3-s2-sep' : '') + '">' + escHtml(sl.entry ? fmtTimeOnly(sl.entry.obs_time) : ':') + '</th>');
        }});
        html.push('</tr><tr><th colspan="2" class="imnid-o3-param-col">Hours</th><th class="imnid-o3-alert-col">Hr</th>');
        slots.forEach(function (sl) {{
            html.push('<th class="imnid-o3-hr-col' + (sl.sep ? ' imnid-o3-s2-sep' : '') + '">' + sl.hr + '</th>');
        }});
        html.push('</tr><tr><th colspan="2" class="imnid-o3-param-col">Parameter</th><th class="imnid-o3-alert-col">ALERT</th><th colspan="12" class="imnid-o3-s1">ACTIVE FIRST STAGE</th><th colspan="3" class="imnid-o3-s2 imnid-o3-s2-sep">SECOND STAGE</th></tr></thead><tbody>');

        function addSectionRows(secLabel, rows, extraRowspan) {{
            rows.forEach(function (r, idx) {{
                html.push('<tr' + (idx === 0 ? ' class="imnid-o3-sec-div"' : '') + '>');
                if (idx === 0) html.push('<td rowspan="' + (rows.length + (extraRowspan || 0)) + '" class="imnid-o3-sec-col">' + escHtml(secLabel) + '</td>');
                html.push('<td class="imnid-o3-param-col">' + escHtml(r.label) + '</td>');
                html.push('<td class="imnid-o3-alert-col">' + escHtml(r.alert || '—') + '</td>');
                slots.forEach(function (sl) {{
                    var isAl = sl.entry && sl.entry.alerts && sl.entry.alerts[r.key];
                    var val = sl.entry && sl.entry.display && sl.entry.display[r.key] ? sl.entry.display[r.key] : '';
                    var cls = 'imnid-o3-hr-col' + (sl.sep ? ' imnid-o3-s2-sep' : '') + (isAl ? ' imnid-o3-cell-alert' : '');
                    html.push('<td class="' + cls + '" title="' + escHtml(isAl || '') + '">');
                    if (val) html.push(isAl ? '<span class="imnid-o3-circle">' + escHtml(val) + '</span>' : escHtml(val));
                    html.push('</td>');
                }});
                html.push('</tr>');
            }});
        }}

        addSectionRows('SUPPORTIVE CARE', [
            {{ key: 'companion', label: 'Companion', alert: 'N' }},
            {{ key: 'pain_relief', label: 'Pain relief', alert: 'N' }},
            {{ key: 'oral_fluid', label: 'Oral fluid', alert: 'N' }},
            {{ key: 'posture', label: 'Posture', alert: 'SP' }}
        ]);
        addSectionRows('BABY', [
            {{ key: 'fhr_baseline', label: 'Baseline FHR', alert: '<110, >=160' }},
            {{ key: 'fhr_decel', label: 'FHR deceleration', alert: 'L' }},
            {{ key: 'amniotic_fluid', label: 'Amniotic fluid', alert: 'M+++, B' }},
            {{ key: 'fetal_position', label: 'Fetal position', alert: 'P, T' }},
            {{ key: 'caput', label: 'Caput', alert: '+++' }},
            {{ key: 'moulding', label: 'Moulding', alert: '+++' }}
        ]);
        addSectionRows('WOMAN', [
            {{ key: 'pulse', label: 'Pulse', alert: '<60, >=120' }},
            {{ key: 'systolic_bp', label: 'Systolic BP', alert: '<80, >=140' }},
            {{ key: 'diastolic_bp', label: 'Diastolic BP', alert: '>=90' }},
            {{ key: 'temperature', label: 'Temperature C', alert: '<35.0, >=37.5' }},
            {{ key: 'urine', label: 'Urine', alert: 'P++, A++' }}
        ]);
        addSectionRows('LABOUR PROGRESS', [
            {{ key: 'contractions_per_10', label: 'Contractions / 10 min', alert: '<=2, >5' }},
            {{ key: 'contraction_duration', label: 'Duration (sec)', alert: '<20, >60' }}
        ], 12);

        [{{ v: 10, a: '' }}, {{ v: 9, a: '>= 2h' }}, {{ v: 8, a: '>= 2.5h' }}, {{ v: 7, a: '>= 3h' }}, {{ v: 6, a: '>= 5h' }}, {{ v: 5, a: '>= 6h' }}].forEach(function (cm, idx) {{
            html.push('<tr><td class="imnid-o3-param-col">' + (idx === 0 ? '<strong>Cervix [Plot X]</strong> &mdash; ' : '') + cm.v + ' cm</td><td class="imnid-o3-alert-col">' + escHtml(cm.a) + '</td>');
            slots.forEach(function (sl) {{
                var hit = sl.entry && sl.entry.values && sl.entry.values.cervix !== undefined && sl.entry.values.cervix !== '' && Math.round(Number(sl.entry.values.cervix)) === cm.v;
                var isAl = hit && sl.entry.alerts && sl.entry.alerts.cervix;
                var cls = 'imnid-o3-hr-col' + (sl.sep ? ' imnid-o3-s2-sep' : '') + (isAl ? ' imnid-o3-cell-alert' : '');
                html.push('<td class="' + cls + '">');
                if (hit) html.push('<span class="' + (isAl ? 'imnid-o3-circle' : 'imnid-o3-plot-x') + '">X</span>');
                if (sl.entry && cm.v === 10 && sl.entry.pushingYes) html.push('<span class="imnid-o3-plot-p">P</span>');
                html.push('</td>');
            }});
            html.push('</tr>');
        }});

        [5, 4, 3, 2, 1, 0].forEach(function (dv, idx) {{
            html.push('<tr><td class="imnid-o3-param-col">' + (idx === 0 ? '<strong>Descent [Plot O]</strong> &mdash; ' : '') + dv + '/5</td><td class="imnid-o3-alert-col" style="background:#f8fafc !important;color:#64748b !important;">&mdash;</td>');
            slots.forEach(function (sl) {{
                var hit = sl.entry && sl.entry.values && sl.entry.values.descent !== undefined && sl.entry.values.descent !== '' && Math.round(Number(sl.entry.values.descent)) === dv;
                html.push('<td class="imnid-o3-hr-col' + (sl.sep ? ' imnid-o3-s2-sep' : '') + '">' + (hit ? '<span class="imnid-o3-plot-o">O</span>' : '') + '</td>');
            }});
            html.push('</tr>');
        }});

        addSectionRows('MEDICATION', [
            {{ key: 'oxytocin', label: 'Oxytocin (U/L, drops/min)' }},
            {{ key: 'medicine', label: 'Medicine' }},
            {{ key: 'iv_fluids', label: 'IV fluids' }}
        ]);
        addSectionRows('SHARED DECISION', [
            {{ key: 'assessment', label: 'ASSESSMENT' }},
            {{ key: 'plan', label: 'PLAN' }},
            {{ key: 'initials', label: 'INITIALS' }}
        ]);

        html.push('</tbody></table></div>');
        html.push('<div class="imnid-o3-legend"><strong>LIVE MODE:</strong> Values entered below update this WHO Labour Care Guide table immediately. Click <em>+ Add Hour</em> (or <em>Add Hourly Observation</em>) for the next hour, then click <strong>Save and close</strong>.</div>');
        html.push('<div class="imnid-o3-divider">Form Entry Fields &mdash; changes below update the live WHO Labour Care Guide table above immediately</div>');
        return html.join('');
    }}

    // Generic Tabular Form live DOM extraction & HTML renderer for OpenMRS 3
    function formatGenericVal(col, raw) {{
        if (raw === undefined || raw === null || raw === '') return '';
        var dl = String(col.datatype || '').toLowerCase();
        if (dl === 'boolean') return (raw === true || raw === 'true') ? 'Yes' : 'No';
        if (dl === 'coded' && Array.isArray(col.answers)) {{
            var n = normStr(raw);
            for (var i = 0; i < col.answers.length; i++) {{
                var a = col.answers[i];
                if (normStr(a.uuid) === n || normStr(a.name) === n || normStr(a.shortName) === n) return a.shortName || a.name;
            }}
        }}
        return String(raw);
    }}

    function evalGenericAlert(col, raw) {{
        if (!col || String(col.datatype || '').toLowerCase() !== 'numeric') return '';
        if (raw === undefined || raw === null || raw === '') return '';
        var n = Number(raw);
        if (isNaN(n)) return '';
        if (col.lowNormal !== undefined && col.lowNormal !== null && n < Number(col.lowNormal)) return (col.shortName || col.name) + ' low (<' + col.lowNormal + '): ' + n;
        if (col.hiNormal !== undefined && col.hiNormal !== null && n > Number(col.hiNormal)) return (col.shortName || col.name) + ' high (>' + col.hiNormal + '): ' + n;
        return '';
    }}

    function extractLiveGenericFromDom(formEl, schema) {{
        var headerDisp = {{}};
        (schema.headerFields || []).forEach(function (hf) {{
            var raw = readO3FieldFromDom(formEl, hf.fieldId || hf.key, hf.rendering);
            if (raw !== '') headerDisp[hf.key] = formatGenericVal(hf, raw);
        }});
        var baseIds = (schema.columns || []).slice(0, 6).map(function (c) {{ return c.fieldId || c.key; }});
        var suffixes = discoverRepeatSuffixes(formEl, baseIds);
        var entries = [];
        suffixes.forEach(function (sfx, idx) {{
            var vals = {{}}, disp = {{}}, alerts = {{}};
            (schema.columns || []).forEach(function (col) {{
                var raw = readO3FieldFromDom(formEl, (col.fieldId || col.key) + sfx, col.rendering);
                if (raw === '' || raw === null || raw === undefined) return;
                vals[col.key] = raw;
                disp[col.key] = formatGenericVal(col, raw);
                var al = evalGenericAlert(col, raw);
                if (al) alerts[col.key] = al;
            }});
            if (Object.keys(vals).length === 0) return;
            var ts = (schema.timeColumnKey && vals[schema.timeColumnKey]) || '';
            var dt = parseDateSafe(ts);
            entries.push({{
                origIndex: idx,
                obsDatetime: ts,
                obsTimeMs: dt ? dt.getTime() : 0,
                values: vals,
                display: disp,
                alerts: alerts
            }});
        }});
        return {{ headerDisplay: headerDisp, entries: entries }};
    }}

    function renderGenericTableHtml(schema, model, state) {{
        var entries = model.entries || [];
        var orient = state.orientation || schema.defaultOrientation || 'rows';
        var html = [];
        html.push('<div class="imnid-o3-topbar"><div>');
        html.push('<h3 class="imnid-o3-title">' + escHtml(schema.title || schema.formName) + '</h3>');
        html.push('<div class="imnid-o3-sub"><span class="imnid-o3-badge">Live in Form</span>' + entries.length + ' entry(ies) recorded</div></div>');
        html.push('<div class="imnid-o3-actions">');
        html.push('<button type="button" class="imnid-o3-btn imnid-o3-btn-primary" data-imnid-action="add">+ Add Row</button>');
        html.push('<button type="button" class="imnid-o3-btn" data-imnid-action="fields">Fields &#8595;</button>');
        html.push('<button type="button" class="imnid-o3-btn" data-imnid-action="orient">' + (orient === 'flowsheet' ? 'Switch to Rows Table' : 'Switch to Flowsheet Grid') + '</button>');
        html.push('<button type="button" class="imnid-o3-btn" data-imnid-action="print">Print</button>');
        html.push('<button type="button" class="imnid-o3-btn" data-imnid-action="toggle">' + (state.collapsed ? 'Show Table' : 'Hide Table') + '</button>');
        html.push('</div></div>');
        if (state.collapsed) return html.join('');

        if ((schema.headerFields || []).length) {{
            html.push('<div class="imnid-o3-hgrid">');
            schema.headerFields.forEach(function (hf) {{
                html.push('<div><div class="imnid-o3-hlbl">' + escHtml(hf.shortName || hf.name) + '</div><div class="imnid-o3-hval">' + escHtml((model.headerDisplay && model.headerDisplay[hf.key]) || '-') + '</div></div>');
            }});
            html.push('</div>');
        }}

        html.push('<div class="imnid-o3-twrap"><table class="imnid-o3-gen-tbl">');
        if (orient === 'flowsheet') {{
            html.push('<thead><tr><th>Parameter</th>');
            if (!entries.length) html.push('<th>#1 (Live)</th>');
            else entries.forEach(function (e, i) {{ html.push('<th>#' + (i + 1) + (e.obsDatetime ? '<br/><span style="font-weight:400;font-size:10px;">' + escHtml(String(e.obsDatetime).slice(0, 16)) + '</span>' : '') + '</th>'); }});
            html.push('</tr></thead><tbody>');
            (schema.columns || []).forEach(function (col) {{
                html.push('<tr><td style="font-weight:700;background:#f1f5f9;">' + escHtml(col.shortName || col.name) + (col.units ? ' (' + escHtml(col.units) + ')' : '') + '</td>');
                if (!entries.length) {{ html.push('<td style="text-align:center;color:#94a3b8;">&mdash;</td>'); }}
                else entries.forEach(function (e) {{
                    var al = e.alerts && e.alerts[col.key];
                    var val = e.display && e.display[col.key] ? e.display[col.key] : '';
                    html.push('<td class="' + (al ? 'imnid-o3-cell-alert' : '') + '" title="' + escHtml(al || '') + '">' + (val ? (al ? '<span class="imnid-o3-circle">' + escHtml(val) + '</span>' : escHtml(val)) : '') + '</td>');
                }});
                html.push('</tr>');
            }});
            html.push('</tbody>');
        }} else {{
            html.push('<thead><tr><th>#</th>');
            (schema.columns || []).forEach(function (col) {{
                html.push('<th>' + escHtml(col.shortName || col.name) + (col.units ? ' (' + escHtml(col.units) + ')' : '') + '</th>');
            }});
            html.push('</tr></thead><tbody>');
            if (!entries.length) {{
                html.push('<tr><td colspan="' + ((schema.columns || []).length + 1) + '" style="text-align:center;color:#64748b;padding:10px;">Enter values in the form fields below &mdash; this table updates automatically as you type.</td></tr>');
            }} else {{
                entries.forEach(function (e, i) {{
                    html.push('<tr><td style="font-weight:700;text-align:center;">' + (i + 1) + '</td>');
                    (schema.columns || []).forEach(function (col) {{
                        var al = e.alerts && e.alerts[col.key];
                        var val = e.display && e.display[col.key] ? e.display[col.key] : '';
                        html.push('<td class="' + (al ? 'imnid-o3-cell-alert' : '') + '" title="' + escHtml(al || '') + '">' + (val ? (al ? '<span class="imnid-o3-circle">' + escHtml(val) + '</span>' : escHtml(val)) : '') + '</td>');
                    }});
                    html.push('</tr>');
                }});
            }}
            html.push('</tbody>');
        }}
        html.push('</table></div>');
        html.push('<div class="imnid-o3-divider">Form Entry Fields &mdash; changes below update the live table above immediately</div>');
        return html.join('');
    }}

    // Expose pure engine for Node.js automated tests & schema registry registration
    _g.__IMNID_O3_TABULAR_REGISTRY__ = _g.__IMNID_O3_TABULAR_REGISTRY__ || [];
    _g.__IMNID_O3_REGISTER_SCHEMA__ = function (entry) {{
        if (!entry || !entry.kind) return;
        var reg = _g.__IMNID_O3_TABULAR_REGISTRY__;
        var key = normStr(entry.formName || entry.title || entry.kind);
        for (var i = 0; i < reg.length; i++) {{
            if (reg[i].kind === entry.kind && normStr(reg[i].formName || reg[i].title || reg[i].kind) === key) {{
                reg[i] = entry;
                return;
            }}
        }}
        reg.push(entry);
    }};

    _g.__IMNID_O3_TABULAR_ENGINE__ = {{
        version: IMNID_O3_VERSION,
        evaluateLcgAlerts: evaluateLcgAlerts,
        buildLcgDisplay: buildLcgDisplay,
        parseSavedObsToLcg: parseSavedObsToLcg,
        extractLiveLcgFromDom: extractLiveLcgFromDom,
        finalizeLcgModel: finalizeLcgModel,
        renderLcgTableHtml: renderLcgTableHtml,
        extractLiveGenericFromDom: extractLiveGenericFromDom,
        renderGenericTableHtml: renderGenericTableHtml
    }};

    if (typeof document === 'undefined' || typeof window === 'undefined') return;

    function injectCssOnce() {{
        if (!document.head) return;
        var st = document.getElementById('imnid-o3-tabular-css');
        if (st) {{ st.textContent = IMNID_O3_CSS; return; }}
        st = document.createElement('style');
        st.id = 'imnid-o3-tabular-css';
        st.type = 'text/css';
        st.appendChild(document.createTextNode(IMNID_O3_CSS));
        document.head.appendChild(st);
    }}

    function getPatientUuidFromUrl() {{
        var href = (window.location && (window.location.pathname + ' ' + window.location.hash)) || '';
        var m = href.match(/patient\\/([0-9a-f-]{{36}})/i);
        return m ? m[1] : null;
    }}

    function matchFormElement(formEl) {{
        var reg = _g.__IMNID_O3_TABULAR_REGISTRY__ || [];
        for (var i = 0; i < reg.length; i++) {{
            var entry = reg[i];
            if (entry.kind === 'lcg') {{
                if (formEl.querySelector('[id="lcg_fhr_baseline"], [id="lcg_obs_time"], [id="lcg_cervix"], [id="lcg_parity"]')) {{
                    return entry;
                }}
            }} else if (entry.tableSchema && Array.isArray(entry.tableSchema.columns)) {{
                var cols = entry.tableSchema.columns;
                var hits = 0;
                for (var c = 0; c < Math.min(cols.length, 6); c++) {{
                    var fid = cols[c].fieldId || cols[c].key;
                    if (fid && formEl.querySelector('[id="' + fid.replace(/"/g, '\\"') + '"], input[name="' + fid.replace(/"/g, '\\"') + '"]')) {{
                        hits++;
                    }}
                }}
                if (hits >= Math.min(2, cols.length)) return entry;
            }}
        }}
        return null;
    }}

    function findScrollableMountTarget(formEl) {{
        var anchor = formEl.querySelector(
            '[class*="page-renderer__pageHeader"], [class*="pageTitle"], [class*="pageContent"], .cds--accordion, input, textarea, select'
        );
        var btnBar = formEl.querySelector('[class*="minifiedButtons"], [class*="formButtons"], [class*="actionButtons"]');
        var banner = formEl.querySelector('[class*="patient-banner"]');

        var cur = anchor ? anchor.parentElement : null;
        var scrollCandidate = null;
        var bestInner = null;
        while (cur && cur !== formEl && cur !== document.body) {{
            var containsChrome = (btnBar && cur.contains(btnBar)) || (banner && cur.contains(banner));
            if (containsChrome) break;
            bestInner = cur;
            try {{
                var cs = (typeof window !== 'undefined' && window.getComputedStyle) ? window.getComputedStyle(cur) : null;
                var oy = cs ? (cs.overflowY || cs.overflow || '') : '';
                if (oy === 'auto' || oy === 'scroll' || oy === 'overlay') {{
                    scrollCandidate = cur;
                }}
            }} catch (e) {{}}
            cur = cur.parentElement;
        }}
        if (scrollCandidate) return {{ container: scrollCandidate, beforeNode: scrollCandidate.firstChild }};
        if (bestInner) return {{ container: bestInner, beforeNode: bestInner.firstChild }};
        if (anchor && anchor.parentElement && formEl.contains(anchor.parentElement)) {{
            return {{ container: anchor.parentElement, beforeNode: anchor }};
        }}
        return {{ container: formEl, beforeNode: formEl.firstChild }};
    }}

    function attachLiveTableToForm(formEl, entry) {{
        if (formEl.__imnidO3Attached) return;
        formEl.__imnidO3Attached = true;
        injectCssOnce();

        var host = document.createElement('div');
        host.className = 'imnid-o3-host';
        var mount = findScrollableMountTarget(formEl);
        mount.container.insertBefore(host, mount.beforeNode || null);

        var state = {{ collapsed: false, orientation: (entry.tableSchema && entry.tableSchema.defaultOrientation) || 'rows' }};
        var savedData = entry.kind === 'lcg' ? {{ header: {{}}, entries: [] }} : {{ headerDisplay: {{}}, entries: [] }};
        var lastFp = '';
        var syncTimer = null;

        function renderNow(force) {{
            if (!document.body.contains(formEl)) {{
                cleanup();
                return;
            }}
            var html = '', fp = '';
            if (entry.kind === 'lcg') {{
                var live = extractLiveLcgFromDom(formEl, entry.conceptMap || {{}});
                var model = finalizeLcgModel(savedData, live);
                fp = JSON.stringify({{ s: state, h: model.header, e: model.entries.map(function (x) {{ return [x.stage, x.obs_time, x.pushingYes, x.values]; }}) }});
                if (!force && fp === lastFp) return;
                lastFp = fp;
                html = renderLcgTableHtml(model, state);
            }} else {{
                var liveG = extractLiveGenericFromDom(formEl, entry.tableSchema || {{}});
                var mergedEntries = (savedData.entries || []).concat(liveG.entries || []);
                var mergedHdr = Object.assign({{}}, savedData.headerDisplay || {{}}, liveG.headerDisplay || {{}});
                fp = JSON.stringify({{ s: state, h: mergedHdr, e: mergedEntries.map(function (x) {{ return [x.obsDatetime, x.display]; }}) }});
                if (!force && fp === lastFp) return;
                lastFp = fp;
                html = renderGenericTableHtml(entry.tableSchema, {{ headerDisplay: mergedHdr, entries: mergedEntries }}, state);
            }}
            host.innerHTML = html;
        }}

        function scheduleSync() {{
            if (syncTimer) clearTimeout(syncTimer);
            syncTimer = setTimeout(function () {{ syncTimer = null; renderNow(false); }}, 120);
        }}

        host.addEventListener('click', function (ev) {{
            var btn = ev.target && ev.target.closest ? ev.target.closest('[data-imnid-action]') : null;
            if (!btn) return;
            ev.preventDefault();
            ev.stopPropagation();
            var act = btn.getAttribute('data-imnid-action');
            if (act === 'toggle') {{ state.collapsed = !state.collapsed; renderNow(true); }}
            else if (act === 'fields') {{
                var fldTarget = host.nextElementSibling || formEl.querySelector('.cds--accordion, [id="lcg_parity"], [id="lcg_obs_time"], input, textarea');
                if (fldTarget) {{
                    if (mount && mount.container && mount.container.scrollTo && typeof fldTarget.getBoundingClientRect === 'function') {{
                        var topOffset = fldTarget.getBoundingClientRect().top - mount.container.getBoundingClientRect().top + mount.container.scrollTop - 8;
                        mount.container.scrollTo({{ top: Math.max(0, topOffset), behavior: 'smooth' }});
                    }} else if (fldTarget.scrollIntoView) {{
                        fldTarget.scrollIntoView({{ behavior: 'smooth', block: 'start' }});
                    }}
                }}
            }}
            else if (act === 'orient') {{ state.orientation = (state.orientation === 'flowsheet') ? 'rows' : 'flowsheet'; renderNow(true); }}
            else if (act === 'print') {{ window.print(); }}
            else if (act === 'add') {{
                var wantTxt = entry.kind === 'lcg' ? 'add hourly observation' : normStr((entry.tableSchema && entry.tableSchema.addButtonText) || 'add');
                var btns = formEl.querySelectorAll('button');
                var targetBtn = null;
                for (var b = 0; b < btns.length; b++) {{
                    if (host.contains(btns[b])) continue;
                    var bt = normStr(btns[b].textContent);
                    if (bt === wantTxt || bt.indexOf(wantTxt) !== -1 || bt === 'add') targetBtn = btns[b];
                }}
                if (targetBtn) {{
                    targetBtn.click();
                    setTimeout(function () {{ renderNow(true); }}, 220);
                }}
            }}
        }});

        // Load prior saved encounters for this patient via OpenMRS 3 session cookie
        var patUuid = getPatientUuidFromUrl();
        if (patUuid && typeof fetch === 'function') {{
            var conceptUuid = entry.kind === 'lcg'
                ? (entry.conceptMap && entry.conceptMap.obs_group && entry.conceptMap.obs_group.uuid)
                : (entry.tableSchema && entry.tableSchema.rowSetUuid);
            if (conceptUuid) {{
                var rep = 'custom:(uuid,obsDatetime,voided,concept:(uuid,display,name:(name)),value,groupMembers:(uuid,obsDatetime,voided,concept:(uuid,display,name:(name)),value,groupMembers:(uuid,obsDatetime,voided,concept:(uuid,display,name:(name)),value)))';
                fetch('/openmrs/ws/rest/v1/obs?patient=' + encodeURIComponent(patUuid) + '&concept=' + encodeURIComponent(conceptUuid) + '&v=' + encodeURIComponent(rep), {{ credentials: 'same-origin' }})
                    .then(function (r) {{ return r.ok ? r.json() : null; }})
                    .then(function (data) {{
                        if (!data || !Array.isArray(data.results) || !data.results.length) return;
                        // Only merge prior encounters when NOT editing an existing encounter already loaded in DOM
                        var hasExistingLive = entry.kind === 'lcg'
                            ? extractLiveLcgFromDom(formEl, entry.conceptMap || {{}}).entries.length > 0
                            : extractLiveGenericFromDom(formEl, entry.tableSchema || {{}}).entries.length > 0;
                        if (entry.kind === 'lcg' && !hasExistingLive) {{
                            savedData = parseSavedObsToLcg(data.results, entry.conceptMap || {{}});
                            renderNow(true);
                        }}
                    }})
                    .catch(function () {{ /* non-fatal */ }});
            }}
        }}

        formEl.addEventListener('input', scheduleSync, true);
        formEl.addEventListener('change', scheduleSync, true);
        formEl.addEventListener('click', scheduleSync, true);
        var pollTimer = setInterval(function () {{ renderNow(false); }}, 500);
        var innerObs = typeof MutationObserver !== 'undefined' ? new MutationObserver(scheduleSync) : null;
        if (innerObs) innerObs.observe(formEl, {{ childList: true, subtree: true, characterData: true }});

        function cleanup() {{
            if (syncTimer) clearTimeout(syncTimer);
            clearInterval(pollTimer);
            if (innerObs) innerObs.disconnect();
            formEl.removeEventListener('input', scheduleSync, true);
            formEl.removeEventListener('change', scheduleSync, true);
            formEl.removeEventListener('click', scheduleSync, true);
        }}

        renderNow(true);
    }}

    function scanOpenO3Forms() {{
        var forms = document.querySelectorAll('form');
        for (var i = 0; i < forms.length; i++) {{
            if (forms[i].__imnidO3Attached) continue;
            var match = matchFormElement(forms[i]);
            if (match) attachLiveTableToForm(forms[i], match);
        }}
    }}

    if (!_g.__IMNID_O3_OBSERVER_STARTED__) {{
        _g.__IMNID_O3_OBSERVER_STARTED__ = true;
        if (typeof MutationObserver !== 'undefined') {{
            var rootObs = new MutationObserver(function () {{ scanOpenO3Forms(); }});
            var startObs = function () {{
                if (document.body) {{
                    rootObs.observe(document.body, {{ childList: true, subtree: true }});
                    scanOpenO3Forms();
                }} else {{
                    setTimeout(startObs, 250);
                }}
            }};
            startObs();
        }}
        setInterval(scanOpenO3Forms, 1200);
    }}
}})();
{O3_TABULAR_ENGINE_END}
"""


def _extract_existing_o3_schemas(js_text: str) -> Dict[str, Dict[str, Any]]:
    if not js_text:
        return {}
    pat = re.compile(
        re.escape(O3_TABULAR_SCHEMAS_START) + r"(.*?)" + re.escape(O3_TABULAR_SCHEMAS_END),
        re.S,
    )
    m = pat.search(js_text)
    if not m:
        return {}
    jm = re.search(r"var\s+o3Schemas\s*=\s*(\{.*?\});", m.group(1), re.S)
    if not jm:
        return {}
    try:
        parsed = json.loads(jm.group(1))
        return parsed if isinstance(parsed, dict) else {}
    except Exception:
        return {}


def render_o3_schemas_registry_block(schemas_map: Dict[str, Dict[str, Any]]) -> str:
    payload = json.dumps(schemas_map, indent=2, ensure_ascii=False)
    return f"""{O3_TABULAR_SCHEMAS_START}
;(function () {{
    'use strict';
    var _g = typeof globalThis !== 'undefined' ? globalThis : (typeof window !== 'undefined' ? window : this);
    if (!_g || !_g.__IMNID_O3_REGISTER_SCHEMA__) return;
    var o3Schemas = {payload};
    Object.keys(o3Schemas).forEach(function (k) {{
        var entry = o3Schemas[k];
        if (entry && typeof entry === 'object') {{
            _g.__IMNID_O3_REGISTER_SCHEMA__(entry);
        }}
    }});
}})();
{O3_TABULAR_SCHEMAS_END}
"""


def merge_o3_live_table_js(
    existing_js: Optional[str],
    *,
    lcg_concept_map: Optional[Dict[str, Dict[str, str]]] = None,
    generic_schemas: Optional[Sequence[Dict[str, Any]]] = None,
    extra_schema_entries: Optional[Dict[str, Dict[str, Any]]] = None,
    template_version: Optional[str] = None,
) -> Tuple[str, str]:
    """Idempotently create or update `imnid-tabular-o3.js`, preserving all previously registered O3 forms."""
    cleaned = (existing_js or "").lstrip("\ufeff")
    engine_block = render_o3_live_table_engine_block(template_version=template_version)

    schemas_map = _extract_existing_o3_schemas(cleaned)
    if lcg_concept_map:
        schemas_map["lcg:who labour care guide"] = {
            "kind": "lcg",
            "title": "WHO Labour Care Guide",
            "formName": "WHO Labour Care Guide",
            "conceptMap": copy.deepcopy(lcg_concept_map),
        }
    for sc in (generic_schemas or []):
        if isinstance(sc, dict) and (sc.get("formName") or sc.get("title")):
            skey = "tabular:" + _norm(sc.get("formName") or sc.get("title"))
            schemas_map[skey] = {
                "kind": "tabular",
                "title": sc.get("title") or sc.get("formName"),
                "formName": sc.get("formName") or sc.get("title"),
                "tableSchema": copy.deepcopy(sc),
            }
    for ek, entry in (extra_schema_entries or {}).items():
        if ek and isinstance(entry, dict) and entry.get("kind"):
            schemas_map[ek] = copy.deepcopy(entry)
    schemas_block = render_o3_schemas_registry_block(schemas_map) if schemas_map else ""

    if not cleaned.strip():
        out = "'use strict';\n\n" + engine_block
        if schemas_block:
            out = out.rstrip("\n") + "\n\n" + schemas_block
        return out, "CREATED"

    eng_pat = re.compile(
        re.escape(O3_TABULAR_ENGINE_START) + r".*?" + re.escape(O3_TABULAR_ENGINE_END) + r"\s*",
        re.S,
    )
    if eng_pat.search(cleaned):
        updated = eng_pat.sub(lambda _m: engine_block, cleaned, count=1)
        action = "UPDATED"
    else:
        updated = cleaned.rstrip("\n") + "\n\n" + engine_block
        action = "ADDED"

    if schemas_block:
        sc_pat = re.compile(
            re.escape(O3_TABULAR_SCHEMAS_START) + r".*?" + re.escape(O3_TABULAR_SCHEMAS_END) + r"\s*",
            re.S,
        )
        if sc_pat.search(updated):
            updated = sc_pat.sub(lambda _m: schemas_block, updated, count=1)
        else:
            updated = updated.rstrip("\n") + "\n\n" + schemas_block

    if not updated.endswith("\n"):
        updated += "\n"
    return updated, action


def _detect_o3_spa_public_path(index_html: str) -> str:
    """Detect the public SPA base path (e.g. '/openmrs/spa') from OpenMRS 3 index.html."""
    m = re.search(r"""spaPath\s*:\s*["']([^"']+)["']""", index_html or "")
    if m and m.group(1).strip():
        return m.group(1).strip().rstrip("/")
    m2 = re.search(r"""(?:src|href)\s*=\s*["'](/[^"']+)/(?:openmrs\.[^"']+\.js|importmap\.json|favicon\.ico)["']""", index_html or "", re.I)
    if m2 and m2.group(1).strip():
        return m2.group(1).strip().rstrip("/")
    return "/openmrs/spa"


def inject_o3_index_html_script(
    existing_index_html: str,
    *,
    script_src: Optional[str] = None,
    version: Optional[str] = None,
) -> Tuple[str, str]:
    """Idempotently inject marker-wrapped `<script src="/openmrs/spa/imnid-tabular-o3.js?v=...">` into O3 SPA `index.html`."""
    ver = version or datetime.datetime.now().strftime("%Y%m%d%H%M%S")
    if not script_src:
        spa_base = _detect_o3_spa_public_path(existing_index_html)
        script_src = f"{spa_base}/imnid-tabular-o3.js"
    snippet = f'{O3_INDEX_HTML_START}\n    <script src="{script_src}?v={ver}" defer></script>\n    {O3_INDEX_HTML_END}'

    pat = re.compile(re.escape(O3_INDEX_HTML_START) + r".*?" + re.escape(O3_INDEX_HTML_END), re.S)
    if pat.search(existing_index_html):
        updated = pat.sub(lambda _m: snippet, existing_index_html, count=1)
        return updated, "UPDATED"

    body_pat = re.compile(r"</body\s*>", re.I)
    if body_pat.search(existing_index_html):
        updated = body_pat.sub(lambda m: f"    {snippet}\n  {m.group(0)}", existing_index_html, count=1)
        return updated, "INJECTED"

    return existing_index_html.rstrip() + "\n" + snippet + "\n", "APPENDED"


# ---------------------------------------------------------------------------
# Standalone OpenMRS 3 WHO LCG ZIP Package Generator
# ---------------------------------------------------------------------------
def build_o3_lcg_package_folder_and_zip(
    source_lcg_csv_dir: Path,
    dest_dir: Path,
    zip_filename: str = "LCG_openmrs3_import.zip",
) -> Tuple[Path, Path]:
    """Build a complete, self-contained OpenMRS 3 WHO Labour Care Guide package folder + ZIP."""
    pkg = _load_bahmni_csv_as_o3_package(source_lcg_csv_dir, auto_allow_decimal=True)
    cmap = resolve_o3_lcg_concept_map(pkg=pkg)
    o3_form = build_o3_lcg_form_schema(cmap, encounter_type_uuid="", published=True)
    live_js, _ = merge_o3_live_table_js(None, lcg_concept_map=cmap)

    dest_dir.mkdir(parents=True, exist_ok=True)
    root_folder = dest_dir / "LCG_O3"
    forms_dir = root_folder / "forms"
    live_dir = root_folder / "o3_live_table"
    forms_dir.mkdir(parents=True, exist_ok=True)
    live_dir.mkdir(parents=True, exist_ok=True)

    (root_folder / "concepts_import.json").write_text(
        json.dumps(pkg.concepts, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    (root_folder / "concept_sets_import.json").write_text(
        json.dumps(pkg.concept_sets, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    (forms_dir / "WHO_Labour_Care_Guide.form.json").write_text(
        json.dumps(o3_form, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    (live_dir / "imnid-tabular-o3.js").write_text(live_js, encoding="utf-8")
    (root_folder / "README.txt").write_text(
        "WHO Labour Care Guide (LCG) — OpenMRS 3 (O3) Import Package\n"
        "===========================================================\n\n"
        "Contents:\n"
        "  - concepts_import.json             : 59 WHO LCG concepts (with Allow Decimal & normal bounds)\n"
        "  - concept_sets_import.json         : 8 WHO LCG ConvSets (with direct O3 repeating members)\n"
        "  - forms/WHO_Labour_Care_Guide.form.json : OpenMRS 3 React Form Engine schema (repeating + WHO alerts)\n"
        "  - o3_live_table/imnid-tabular-o3.js     : Live auto-updating WHO LCG table inside O3 Form Workspace\n\n"
        "Recommended Import (IMNID-Hub CM-18):\n"
        "  1. Open Concepts & Forms -> OpenMRS 3.x Tools -> CM-18: OpenMRS 3 Tabular Form & Live Table Importer.\n"
        "  2. Upload LCG_openmrs3_import.zip.\n"
        "  3. Check Live Apply + Auto-Publish O3 Form (+ Deploy Live In-Form Table to O3 SPA via SSH/Docker if SSH is configured).\n"
        "  4. Refresh OpenMRS 3 (Ctrl+Shift+R) and open Patient Chart -> Forms -> WHO Labour Care Guide.\n\n"
        "Manual O3 SPA Live Table Install (if auto-deploy is not enabled):\n"
        "  1. Copy o3_live_table/imnid-tabular-o3.js into your OpenMRS 3 SPA folder (next to index.html, e.g. /usr/share/nginx/html/).\n"
        "  2. Add before </body> in index.html:\n"
        "       <!-- IMNID_O3_TABULAR_START -->\n"
        '       <script src="/openmrs/spa/imnid-tabular-o3.js" defer></script>\n'
        "       <!-- IMNID_O3_TABULAR_END -->\n",
        encoding="utf-8",
    )

    zip_path = dest_dir / zip_filename
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for fp in sorted(root_folder.rglob("*")):
            if fp.is_file():
                zf.write(fp, arcname=fp.relative_to(dest_dir).as_posix())
    return root_folder, zip_path
