"""
=============================================================================
  PROJECT  : IMNID Hub — HMIS Bahmni (OpenMRS 2.x) Reporting Integration
  FILE     : bahmni_service.py
  PURPOSE  : Fetch and normalize Bahmni / OpenMRS 2.x maternal and neonatal
             records (using the built-in IMNID Bahmni System Mapping so
             '.' / '..', '?' / '??', 'form' / 'form form', and vital-sign
             concept reuse are handled automatically) into the canonical
             DataFrame expected by the MoH HMIS RMH/NCH report and Delivery /
             NICU register generators.
=============================================================================
"""
from __future__ import annotations

import json
import re
import sys
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd
from openpyxl import Workbook

from backend.core.config import settings
from backend.core.connections import normalize_container_url
from backend.core.database import get_server_connection
from backend.core.jobs.engine import JobContext
from backend.core.storage import resolve_output_dir

from backend.modules.hmis.rmh_delivery_register import (
    build_register as build_rmh_register,
    compute_tally as compute_rmh_tally,
    filter_df as filter_rmh_df,
    write_sheet as write_rmh_sheet,
    write_tally_sheet as write_rmh_tally_sheet,
    RAW as RMH_RAW,
)
from backend.modules.hmis.rmh_aggregate_report import (
    compute_indicators as compute_rmh_indicators,
    write_preview_excel as write_rmh_preview_excel,
)
from backend.modules.hmis.nh_neonatal_register import (
    build_register as build_nh_register,
    compute_tally as compute_nh_tally,
    filter_df as filter_nh_df,
    write_sheet as write_nh_sheet,
    write_tally_sheet as write_nh_tally_sheet,
    RAW as NH_RAW,
)
from backend.modules.hmis.nh_aggregate_report import (
    compute_indicators as compute_nh_indicators,
    write_preview_excel as write_nh_preview_excel,
)
from backend.modules.hmis.eligibility import (
    filter_delivery_summary_df,
    filter_nicu_admission_df,
)

interop_dir = str(Path(__file__).resolve().parent.parent / "interop")
if interop_dir not in sys.path:
    sys.path.insert(0, interop_dir)

from backend.modules.interop.config import (
    DETAIL_COLUMNS,
    HEADER_SEPARATOR,
    MATERNAL_PROGRAM,
    NEONATAL_PROGRAM,
)
from backend.modules.interop.emr_dhis2_tracker_sync import (
    create_openmrs_api,
    pick_bahmni_system_mapping_files,
)
from backend.modules.interop.export.extractors import (
    build_patient_row,
    clean_csv_cell,
    get_patients_by_visit_type,
    normalize_date_filter,
    validate_date_range,
)
from backend.modules.interop.transform.mapping import (
    load_program_fields,
    set_mapping_files,
)
from backend.modules.interop.transform.matcher import (
    order_mapping_fields,
    resolve_program_sources,
)
from backend.modules.interop.transform.normalizers import normalize_tracker_value
from backend.modules.interop.transform.pipeline import (
    apply_maternal_diagnosis_transform,
)
from backend.modules.interop.utils import (
    extract_bracket_label,
    normalize_form_label,
)

_MAPPING_LOCK = threading.Lock()


def resolve_bahmni_creds(
    req_url: Optional[str] = None,
    req_user: Optional[str] = None,
    req_pw: Optional[str] = None,
) -> Dict[str, str]:
    conn = get_server_connection("bahmni") or {}
    return {
        "base_url": req_url or conn.get("base_url") or settings.BAHMNI_URL,
        "username": req_user or conn.get("username") or settings.BAHMNI_USERNAME,
        "password": req_pw or conn.get("secret") or settings.BAHMNI_PASSWORD,
    }


def _safe_mode(series: Any, default: str = "") -> str:
    if series is None:
        return default
    try:
        s = pd.Series(series).dropna()
        s = s[s.astype(str).str.strip() != ""]
        m = s.mode()
        if not m.empty:
            return str(m.iloc[0])
    except Exception:
        pass
    return default


def _safe_date_range(series: Any) -> Tuple[str, str]:
    if series is None:
        return ("—", "—")
    try:
        dt_series = pd.to_datetime(series, errors="coerce").dropna()
        if not dt_series.empty:
            return (str(dt_series.min().date()), str(dt_series.max().date()))
    except Exception:
        pass
    return ("—", "—")


def _find_col(df: pd.DataFrame, candidates: List[str]) -> Optional[str]:
    df_cols = list(df.columns)
    df_cols_lower = [str(c).strip().lower() for c in df_cols]

    for cand in candidates:
        if cand in df.columns:
            return cand

    for cand in candidates:
        cl = cand.strip().lower()
        if cl in df_cols_lower:
            return df_cols[df_cols_lower.index(cl)]

    try:
        from backend.core.form_naming import expand_header_candidates, strip_hospital_prefix_from_key
        expanded = expand_header_candidates(candidates)
        stripped_cols = [strip_hospital_prefix_from_key(str(c)).strip().lower() for c in df_cols]
        for cand in expanded:
            cl = cand.strip().lower()
            if cl in df_cols_lower:
                return df_cols[df_cols_lower.index(cl)]
            if cl in stripped_cols:
                return df_cols[stripped_cols.index(cl)]
    except Exception:
        pass

    for cand in candidates:
        cand_clean = re.sub(r"[^\w\s]", "", cand).strip().lower()
        if not cand_clean:
            continue
        for col_name in df_cols:
            clean_col = re.sub(r"[^\w\s]", "", str(col_name)).strip().lower()
            if cand_clean and clean_col and (cand_clean == clean_col or cand_clean in clean_col):
                return col_name
    return None


def _blank_to_nan(series: pd.Series) -> pd.Series:
    return series.replace(r"^\s*$", np.nan, regex=True)


def _apply_bahmni_system_mapping(df: pd.DataFrame, program_value: str) -> pd.DataFrame:
    """Apply the built-in Bahmni System Mapping to a raw Bahmni export DataFrame.

    Adds canonical ``<Stage>_<Data Element>`` and TEA columns while preserving all
    original Bahmni demographic and raw observation columns. Handles ``.``/``..``,
    ``?``/``??``, ``form``/``form form``/``Section``, and Bahmni vital-sign reuse.
    """
    if df is None or df.empty:
        return pd.DataFrame() if df is None else df.copy()

    out = df.copy()
    headers = [str(c) for c in out.columns]

    # If the DataFrame already contains `Stage :: DE` (transformed CSV), mirror to `Stage_DE` directly
    has_colon_cols = any(HEADER_SEPARATOR in h for h in headers)
    if has_colon_cols:
        for h in headers:
            if HEADER_SEPARATOR in h:
                stage, de = h.split(HEADER_SEPARATOR, 1)
                if stage == "Tracked Entity Attributes":
                    if de not in out.columns or out[de].isna().all():
                        out[de] = _blank_to_nan(out[h])
                else:
                    us_col = f"{stage}_{de}"
                    if us_col not in out.columns or out[us_col].isna().all():
                        out[us_col] = _blank_to_nan(out[h])
        return out

    # Run the built-in Bahmni System Mapping resolver & value normalizer in-memory
    with _MAPPING_LOCK:
        m_path, d_path, v_path = pick_bahmni_system_mapping_files(program_value)
        set_mapping_files(m_path, d_path, v_path, system_mapping=True, program=program_value)
        program_fields = load_program_fields([program_value])
        resolved_fields, _missing = resolve_program_sources(
            program_fields,
            headers,
            [program_value],
        )
        fields_for_prog = resolved_fields.get(program_value, [])

        # Group resolved mapping fields by target_header
        targets: Dict[str, List] = {}
        for f in fields_for_prog:
            targets.setdefault(f.target_header, []).append(f)

        records = out.to_dict(orient="records")
        new_cols: Dict[str, List[Any]] = {}
        for target_header in targets:
            new_cols[target_header] = []

        # Also track maternal computed diagnoses if maternal
        computed_dx_cols = [
            "Diagnosis :: Obstetric complications",
            "Diagnosis :: Amniotic fluid abnormalities",
            "Diagnosis :: Obstetric complications Others",
        ]
        if program_value == MATERNAL_PROGRAM:
            for c in computed_dx_cols:
                new_cols.setdefault(c, [])

        for rec in records:
            row_org = str(rec.get("org_unit") or "").strip()
            str_rec = {k: ("" if pd.isna(v) else str(v)) for k, v in rec.items()}
            dx_scratch: Dict[str, str] = {}

            for target_header, t_fields in targets.items():
                ordered = order_mapping_fields(t_fields, row_org, target_header)
                raw_val = ""
                chosen = ordered[0] if ordered else None
                for fld in ordered:
                    cand = str_rec.get(fld.source_header, "").strip()
                    if cand:
                        raw_val = cand
                        chosen = fld
                        break
                if raw_val and chosen is not None:
                    norm_val = normalize_tracker_value(
                        raw_value=raw_val,
                        data_type=chosen.data_type,
                        options_text=chosen.options_text,
                        target_header=chosen.target_header,
                        program=program_value,
                    )
                    new_cols[target_header].append(norm_val if norm_val != "" else np.nan)
                else:
                    new_cols[target_header].append(np.nan)

            if program_value == MATERNAL_PROGRAM:
                apply_maternal_diagnosis_transform(dx_scratch, str_rec)
                for c in computed_dx_cols:
                    # Only append if not already filled by targets loop; otherwise merge non-empty
                    val = dx_scratch.get(c, "")
                    if c in targets:
                        if pd.isna(new_cols[c][-1]) and val:
                            new_cols[c][-1] = val
                    else:
                        new_cols[c].append(val if val else np.nan)

    # Materialize canonical `<Stage>_<DE>` and TEA columns onto `out`
    add_frame: Dict[str, List[Any]] = {}
    for target_header, vals in new_cols.items():
        if HEADER_SEPARATOR not in target_header:
            continue
        stage, de = target_header.split(HEADER_SEPARATOR, 1)
        if stage == "Tracked Entity Attributes":
            if de not in add_frame:
                add_frame[de] = vals
        else:
            us_col = f"{stage}_{de}"
            add_frame[us_col] = vals
            # Also expose single-space stage alias when DHIS2 stage has double space (e.g. PREECLAMPSIA  CHART)
            single_sp = re.sub(r"\s+", " ", stage).strip()
            if single_sp != stage:
                add_frame.setdefault(f"{single_sp}_{de}", vals)

    if add_frame:
        mapped_df = pd.DataFrame(add_frame, index=out.index)
        for col in mapped_df.columns:
            if col in out.columns:
                out[col] = mapped_df[col].combine_first(_blank_to_nan(out[col]))
            else:
                out[col] = mapped_df[col]

    return out


def _detect_stage_presence(df: pd.DataFrame, stage_keywords: List[str]) -> pd.Series:
    """Return a Series with 'present' on rows where any column belonging to the given form/stage is non-empty."""
    try:
        from backend.core.form_naming import strip_hospital_prefix_from_key
    except ImportError:
        strip_hospital_prefix_from_key = lambda s, **_kw: str(s or "")  # noqa: E731

    target_forms = {normalize_form_label(k) for k in stage_keywords if k}
    mask = pd.Series(False, index=df.index)
    for col in df.columns:
        col_str = str(col)
        col_canonical = strip_hospital_prefix_from_key(col_str)
        br = extract_bracket_label(col_str)
        matched = False
        if br and normalize_form_label(br) in target_forms:
            matched = True
        else:
            for kw in stage_keywords:
                if (
                    col_str.startswith(f"{kw}_")
                    or col_str.startswith(f"{kw} :: ")
                    or col_canonical.startswith(f"{kw}_")
                    or col_canonical.startswith(f"{kw} :: ")
                ):
                    matched = True
                    break
        if matched:
            s = _blank_to_nan(df[col])
            mask |= s.notna()
    return pd.Series(["present" if bool(m) else None for m in mask], index=df.index, dtype=object)


# ==============================================================================
# Bahmni Maternal / Delivery Data Normalizer
# ==============================================================================
def normalize_bahmni_maternal_df(df: pd.DataFrame, default_facility: str = "") -> pd.DataFrame:
    """Normalize a raw or transformed Bahmni maternal DataFrame for RMH Register & Report.

    Enforces Delivery Summary form completion BEFORE demographic or cross-form
    fallbacks so mistakenly started Delivery visits are excluded.
    """
    if df is None or df.empty:
        return pd.DataFrame(columns=list(RMH_RAW.values()))

    df, _excluded = filter_delivery_summary_df(df, mark_eligible=True)
    if df.empty:
        return pd.DataFrame(columns=list(RMH_RAW.values()))

    try:
        from backend.core.form_naming import alias_prefixed_stage_columns
        df = alias_prefixed_stage_columns(df, program=MATERNAL_PROGRAM)
    except Exception:
        pass
    df = _apply_bahmni_system_mapping(df, MATERNAL_PROGRAM)

    alias_rules: Dict[str, List[str]] = {
        "facility": ["org_unit", "location", "facility", "facility_name"],
        "region": ["parent_org_unit", "state_province", "region", "county_district"],
        "enroll_date": [
            "enrollment_date",
            "Delivery summary_Date of Delivery",
            "Delivery summary_Date of Delivery:",
            "Delivery summary_Delivery summary event date",
            "visit_date",
            "registration_date",
        ],
        "mrn": ["MRN", "patient_id", "Record ID", "secondary_identifier", "patient_display"],
        "address": ["Mothers adress", "city_village", "address1", "address2"],
        "age": ["Age", "age"],
        "del_date": [
            "Delivery summary_Date of Delivery",
            "Delivery summary_Date of Delivery:",
            "Delivery summary_Delivery summary event date",
            "visit_date",
        ],
        "del_time": [
            "Delivery summary_Time of Delivery:",
            "Delivery summary_Time of Delivery",
        ],
        "del_mode": [
            "Delivery summary_Mode of Delivery maternal",
            "Delivery summary_Mode of Delivery",
            "Labour Management_Mode of delivery",
            "Labour Management _Mode of delivery",
        ],
        "vacuum": [
            "Delivery summary_Vacuum/Forceps",
            "Instrumental Delivery form_Type of Instrument",
        ],
        "episiotomy": [
            "Delivery summary_Episiotomy performed:",
            "Delivery summary_Episiotomy performed",
        ],
        "cct": [
            "Delivery summary_Controlled Cord Traction (CCT):",
            "Delivery summary_Controlled Cord Traction (CCT)",
        ],
        "uterotonics": [
            "Delivery summary_Uterotonics given",
        ],
        "obs_cond": [
            "Delivery summary_Obstetric condition at delivery",
        ],
        "outcome": [
            "Delivery summary_birth outcome",
            "Delivery summary_Outcome",
        ],
        "stillbirth": [
            "Delivery summary_Stillbirth:",
            "Delivery summary_Stillbirth",
        ],
        "apgar1": ["Delivery summary_Apgar Score 1st min"],
        "apgar5": ["Delivery summary_Apgar Score 5th min"],
        "sex": ["Delivery summary_Sex", "gender"],
        "birth_weight": [
            "Delivery summary_Birth Weight (grams):",
            "Delivery summary_Birth Weight (grams)",
        ],
        "nb_immun": ["Delivery summary_Newborn Immunizations and Interventions"],
        "hiv_accept": [
            "Delivery summary_HIV Testing Accepted:",
            "Delivery summary_HIV Testing Accepted",
        ],
        "hiv_result": [
            "Delivery summary_HIV Result:",
            "Delivery summary_HIV Result",
        ],
        "art_mother": [
            "Delivery summary_ARV Rx for Mother: (by type)",
            "Delivery summary_ARV Rx for Mother",
        ],
        "art_newborn": [
            "Delivery summary_ARV Px for Newborn (by type):",
            "Delivery summary_ARV Px for Newborn",
        ],
        "feeding_opt": ["Delivery summary_Feeding Option"],
        "labour_mode": [
            "Labour Management _Mode of delivery",
            "Labour Management_Mode of delivery",
        ],
        "dx_complications": [
            "Diagnosis_Obstetric complications",
            "diagnoses",
        ],
        "pp_uterus": ["Postpartum care_Uterus Contracted / Look for PPH"],
        "pp_bf": ["Postpartum care_Baby Breastfeeding"],
        "pp_bcg": ["Postpartum care_Immunization (BCG)"],
        "pp_hiv_test": ["Postpartum care_HIV Tested"],
        "pp_hiv_result": ["Postpartum care_HIV Test Result"],
        "pp_fp": [
            "Postpartum care_FP Counseling and Method Provided pp",
            "Postpartum care_FP Counseling and Method Provided",
        ],
        "pp_action": ["Postpartum care_Action Taken"],
        "gest_age": [
            "Maternal History_Current Gestational Age (From LMP in weeks)",
            "Maternal History_Gestational Age (From LMP in weeks)",
        ],
        "dc_condition": ["Discharge Summary_Condition of Discharge"],
    }

    for raw_key, candidates in alias_rules.items():
        canonical = RMH_RAW.get(raw_key)
        if not canonical:
            continue
        series = _blank_to_nan(df[canonical]) if canonical in df.columns else pd.Series(np.nan, index=df.index)
        for cand in candidates:
            if cand == canonical:
                continue
            found = cand if cand in df.columns else _find_col(df, [cand])
            if found and found in df.columns:
                series = series.combine_first(_blank_to_nan(df[found]))
        df[canonical] = series

    # Stage presence markers used by Delivery Register
    if RMH_RAW["partograph_id"] not in df.columns or _blank_to_nan(df[RMH_RAW["partograph_id"]]).isna().all():
        df[RMH_RAW["partograph_id"]] = _detect_stage_presence(df, ["Delivery Monitoring partograph"])
    if RMH_RAW["preeclampsia_id"] not in df.columns or _blank_to_nan(df[RMH_RAW["preeclampsia_id"]]).isna().all():
        df[RMH_RAW["preeclampsia_id"]] = _detect_stage_presence(df, ["PREECLAMPSIA  CHART", "PREECLAMPSIA CHART"])

    # Guarantee all RMH_RAW columns exist
    for col in RMH_RAW.values():
        if col not in df.columns:
            df[col] = np.nan

    if default_facility and (df[RMH_RAW["facility"]].isna().all()):
        df[RMH_RAW["facility"]] = default_facility

    # Ensure enrollment_date is valid datetime
    if df[RMH_RAW["enroll_date"]].isna().all():
        if "visit_date" in df.columns and _blank_to_nan(df["visit_date"]).notna().any():
            df[RMH_RAW["enroll_date"]] = _blank_to_nan(df["visit_date"])
        else:
            df[RMH_RAW["enroll_date"]] = pd.Timestamp.now()
    df[RMH_RAW["enroll_date"]] = pd.to_datetime(df[RMH_RAW["enroll_date"]], errors="coerce")

    # Align columns expected specifically by rmh_aggregate_report.py
    agg_aliases = {
        "Delivery summary_Mode of Delivery maternal": RMH_RAW["del_mode"],
        "Delivery summary_Mode of Delivery": RMH_RAW["del_mode"],
        "Delivery summary_birth outcome": RMH_RAW["outcome"],
        "Delivery summary_Outcome": RMH_RAW["outcome"],
        "Delivery summary_Obstetric condition at delivery": RMH_RAW["obs_cond"],
        "Delivery summary_Uterotonics given": RMH_RAW["uterotonics"],
        "Delivery summary_Stillbirth": RMH_RAW["stillbirth"],
        "Delivery summary_Date of Delivery": RMH_RAW["del_date"],
        "Delivery summary_event_date": RMH_RAW["del_date"],
        "Maternal History_Gestational Age (From LMP in weeks)": RMH_RAW["gest_age"],
        "Postpartum care_FP Counseling and Method Provided pp": RMH_RAW["pp_fp"],
        "Postpartum care_FP Counseling and Method Provided": RMH_RAW["pp_fp"],
        "Discharge Summary_Condition of Discharge": RMH_RAW["dc_condition"],
    }
    for target_col, src_col in agg_aliases.items():
        if target_col not in df.columns or _blank_to_nan(df[target_col]).isna().all():
            df[target_col] = df[src_col]

    if "Postpartum care_event_date" not in df.columns or _blank_to_nan(df["Postpartum care_event_date"]).isna().all():
        pp_evt = _find_col(df, ["Postpartum care_Postpartum care event date", "Postpartum care_Date pp"])
        if pp_evt:
            df["Postpartum care_event_date"] = _blank_to_nan(df[pp_evt])
        else:
            pp_present = _detect_stage_presence(df, ["Postpartum care"]).notna()
            enroll_str = df[RMH_RAW["enroll_date"]].astype(str)
            df["Postpartum care_event_date"] = pd.Series(
                [val if bool(flag) else None for val, flag in zip(enroll_str, pp_present)],
                index=df.index,
                dtype=object,
            )

    if "Laboratory_VDRL" not in df.columns or _blank_to_nan(df["Laboratory_VDRL"]).isna().all():
        vdrl_col = _find_col(df, ["Laboratory_VDRL", "Laboratory_Syphilis", "VDRL"])
        df["Laboratory_VDRL"] = _blank_to_nan(df[vdrl_col]) if vdrl_col else np.nan
    if "Laboratory_HBsAg" not in df.columns or _blank_to_nan(df["Laboratory_HBsAg"]).isna().all():
        hbsag_col = _find_col(df, ["Laboratory_HBsAg", "Laboratory_Hepatitis B", "HBsAg"])
        df["Laboratory_HBsAg"] = _blank_to_nan(df[hbsag_col]) if hbsag_col else np.nan

    return df


# ==============================================================================
# Bahmni Neonatal / NICU Data Normalizer
# ==============================================================================
def normalize_bahmni_neonatal_df(df: pd.DataFrame, default_facility: str = "") -> pd.DataFrame:
    """Normalize a raw or transformed Bahmni neonatal DataFrame for NICU Register & NCH Report.

    Enforces NICU Admission Care Form completion BEFORE demographic or visit_date
    fallbacks so mistakenly started NICU visits are excluded.
    """
    if df is None or df.empty:
        return pd.DataFrame(columns=list(NH_RAW.values()))

    df, _excluded = filter_nicu_admission_df(df, mark_eligible=True)
    if df.empty:
        return pd.DataFrame(columns=list(NH_RAW.values()))

    try:
        from backend.core.form_naming import alias_prefixed_stage_columns
        df = alias_prefixed_stage_columns(df, program=NEONATAL_PROGRAM)
    except Exception:
        pass
    df = _apply_bahmni_system_mapping(df, NEONATAL_PROGRAM)

    alias_rules: Dict[str, List[str]] = {
        "facility": ["org_unit", "location", "facility", "facility_name"],
        "region": ["parent_org_unit", "state_province", "region", "county_district"],
        "enroll_date": [
            "enrollment_date",
            "NICU Admission Careform_Date of Admission n",
            "visit_date",
            "registration_date",
        ],
        "mrn": ["Neonate MRN", "patient_id", "Record ID", "patient_display"],
        "first_name": ["Neonate First Name", "first_name"],
        "last_name": ["Neonate Last Name", "family_name"],
        "sex": ["Neonate sex", "gender"],
        "maternal_name": ["NICU Admission Careform_Mothers Name", "fathers_husbands_name"],
        "zone": ["NICU Admission Careform_Address of the mother Zone", "state_province"],
        "woreda": ["NICU Admission Careform_Address of the mother Wereda", "county_district"],
        "gote": ["NICU Admission Careform_Address of the mother Gote", "address2"],
        "kebele": ["NICU Admission Careform_Address of the mother Kebele", "city_village", "address1"],
        "admit_date": ["NICU Admission Careform_Date of Admission n", "visit_date"],
        "admit_time": ["NICU Admission Careform_Time of Admission n"],
        "admit_weight": ["NICU Admission Careform_Weight at admission n"],
        "temperature": ["NICU Admission Careform_Temp at admission"],
        "temp_unit": ["NICU Admission Careform_Temperature measured in (°C) or (°F)?"],
        "resp_rate": ["NICU Admission Careform_RR at admission"],
        "heart_rate": ["NICU Admission Careform_HR at admission"],
        "ga_weeks": ["NICU Admission Careform_Gestational age at delivery weeks"],
        "dob": ["NICU Admission Careform_Date of delivery", "birth_date"],
        "time_birth": ["NICU Admission Careform_Time of birth"],
        "mode_delivery": ["NICU Admission Careform_Mode of delivery n"],
        "place_delivery": ["NICU Admission Careform_Place of delivery"],
        "apgar1": ["NICU Admission Careform_APGAR score 1st min"],
        "apgar5": ["NICU Admission Careform_APGAR score 5th min"],
        "birth_weight": ["NICU Admission Careform_Birth Weight n"],
        "bw_category": ["NICU Admission Careform_Birth weight category"],
        "mother_hiv": ["NICU Admission Careform_Mother HIV status n"],
        "hep_b": ["NICU Admission Careform_HBsAg n"],
        "vdrl": ["NICU Admission Careform_VDRL n"],
        "ga_cat": ["NICU Admission Careform_Gestational Age"],
        "chx": ["NICU Admission Careform_Cord Chlorhexidine Administered"],
        "asphyxia": ["NICU Admission Careform_Asphyxia"],
        "asphyxia_stage": ["NICU Admission Careform_Asphyxia stage"],
        "jaundice": ["NICU Progress Care Form_Jaundice"],
        "meconium": ["Neonatal referral form_Meconium sucked from oropharynx"],
        "blood_culture": ["Investigation sheet_Blood culture for suspected sepsis"],
        "reason1": ["NICU Admission Careform_First Reason for Admission"],
        "reason2": ["NICU Admission Careform_Second Reason for Admission"],
        "reason3": ["NICU Admission Careform_Third Reason for Admission"],
        "cpap": ["CPAP Followup sheet_CPAP Administered"],
        "resus_room": [
            "NICU Admission Careform_Resuscitation  in delivery room",
            "NICU Admission Careform_Resuscitation in delivery room",
        ],
        "resus_done": ["NICU Admission Careform_If Resuscitated, tick what was done"],
        "resus_survived": [
            "KMC ward follow up sheet_Able to breathe spontaneously (after resuscitation) at 60 minutes after birth?"
        ],
        "kmc_done": ["Nurse followup Sheet_Kmc done"],
        "antibiotics": ["Medication and Intervention_Antibiotics administered?"],
        "anticonvulsants": ["Nurse followup Sheet_Anticonvulsants administered?"],
        "phototherapy": ["Medication and Intervention_Phototherapy Administered?"],
        "o2_therapy": ["Medication and Intervention_Oxygen Therapy Administered?"],
        "glucose": ["NICU Admission Careform_Blood sugar level at admission"],
        "transfusion": ["Medication and Intervention_Transfusion given?"],
        "dis_date": ["Discharge care form_Date and time of discharge"],
        "dis_weight": ["Discharge care form_Weight on discharge"],
        "dis_age": ["Discharge care form_Age at discharge"],
        "dis_status": ["Discharge care form_Newborn status at discharge n"],
        "dis_outcome": ["Discharge care form_Discharge Outcome n"],
        "dx_primary": ["Discharge care form_Final Discharge Diagnosis/Cause of Death (primary)"],
        "dx_specify": ["Discharge care form_If Other Cause of Death or Final Diagnosis - Specify n"],
        "feeding_disch": ["Discharge care form_Type of feeding on discharge"],
        "bf_1hr": ["NICU Admission Careform_Breastfeeding initiated within 1 hr of birth"],
        "referred_from": ["NICU Admission Careform_Referring health facility"],
        "referral_adm": ["NICU Admission Careform_Reason for referral adm"],
        "referred_to": ["Neonatal referral form_Transferred to"],
        "referral_reason": ["Neonatal referral form_Reason for NICU referral"],
        "kmc_date": ["KMC ward follow up sheet_KMC intiation date"],
    }

    for raw_key, candidates in alias_rules.items():
        canonical = NH_RAW.get(raw_key)
        if not canonical:
            continue
        series = _blank_to_nan(df[canonical]) if canonical in df.columns else pd.Series(np.nan, index=df.index)
        for cand in candidates:
            if cand == canonical:
                continue
            found = cand if cand in df.columns else _find_col(df, [cand])
            if found and found in df.columns:
                series = series.combine_first(_blank_to_nan(df[found]))
        df[canonical] = series

    for col in NH_RAW.values():
        if col not in df.columns:
            df[col] = np.nan

    if default_facility and df[NH_RAW["facility"]].isna().all():
        df[NH_RAW["facility"]] = default_facility

    if df[NH_RAW["enroll_date"]].isna().all():
        if "visit_date" in df.columns and _blank_to_nan(df["visit_date"]).notna().any():
            df[NH_RAW["enroll_date"]] = _blank_to_nan(df["visit_date"])
        else:
            df[NH_RAW["enroll_date"]] = pd.Timestamp.now()
    df[NH_RAW["enroll_date"]] = pd.to_datetime(df[NH_RAW["enroll_date"]], errors="coerce")

    if "NICU Admission Careform_event_date" not in df.columns or _blank_to_nan(df["NICU Admission Careform_event_date"]).isna().all():
        df["NICU Admission Careform_event_date"] = df[NH_RAW["admit_date"]].combine_first(
            df[NH_RAW["enroll_date"]].astype(str)
        )

    return df


# ==============================================================================
# Live Bahmni (OpenMRS 2.x) Data Extraction
# ==============================================================================
def _resolve_visit_type(
    visit_types: List[Dict[str, Any]],
    requested_name: str,
    target_program: str,
) -> Dict[str, Any]:
    req_low = (requested_name or "").strip().lower()
    if req_low:
        for vt in visit_types:
            nm = str(vt.get("name") or vt.get("display") or "").strip()
            if nm.lower() == req_low:
                return vt

    markers = (
        ("delivery", "labour", "labor", "matern", "obs")
        if target_program == MATERNAL_PROGRAM
        else ("nicu", "neonat", "ncu")
    )
    for vt in visit_types:
        nm = str(vt.get("name") or vt.get("display") or "").strip().lower()
        if any(m in nm for m in markers):
            return vt

    available = [str(v.get("name") or v.get("display") or "") for v in visit_types]
    raise RuntimeError(
        f"Visit type '{requested_name}' was not found on Bahmni. Available visit types: {available}"
    )


def fetch_bahmni_df(
    base_url: str,
    username: str,
    password: str,
    visit_type_name: str,
    target_program: str,
    facility_name: str = "Bahmni Facility",
    facility_code: str = "FAC",
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    log_fn: Optional[Callable[[str], None]] = None,
    progress_callback: Optional[Callable[[int, int, str], None]] = None,
) -> pd.DataFrame:
    """Fetch patient visits and observations directly from Bahmni (OpenMRS 2.x) into a DataFrame."""
    log = log_fn or print
    norm_url = normalize_container_url(base_url)
    log(f"Connecting to Bahmni API: {norm_url} (user: {username})")
    if progress_callback:
        progress_callback(0, 100, "Connecting to Bahmni API...")

    api = create_openmrs_api(norm_url, username, password)
    visit_types = api.get_visit_types()
    log(f"Available visit types in Bahmni: {[v.get('name') or v.get('display') for v in visit_types]}")

    selected_vt = _resolve_visit_type(visit_types, visit_type_name, target_program)
    vt_label = str(selected_vt.get("name") or selected_vt.get("display") or visit_type_name)
    log(f"Selected Bahmni visit type: '{vt_label}'")

    norm_start = normalize_date_filter(start_date or "") if start_date else None
    norm_end = normalize_date_filter(end_date or "") if end_date else None
    validate_date_range(norm_start, norm_end)

    log(f"Loading visits for '{vt_label}' ({norm_start or 'all'} to {norm_end or 'all'})...")
    if progress_callback:
        progress_callback(5, 100, f"Loading '{vt_label}' visits from Bahmni...")
    visits = api.get_visits(
        visit_start_date=norm_start,
        visit_end_date=norm_end,
        visit_type_uuid=selected_vt["uuid"],
    )
    patients = get_patients_by_visit_type(
        visits=visits,
        visit_type_uuid=selected_vt["uuid"],
        visit_start_date=norm_start,
        visit_end_date=norm_end,
    )
    if not patients:
        log("No matching patient visits found in Bahmni for the selected criteria.")
        if progress_callback:
            progress_callback(1, 1, "No matching patient visits found in Bahmni.")
        return pd.DataFrame()

    log(f"Matched {len(patients)} patient(s) in Bahmni. Fetching full clinical observations...")
    if progress_callback:
        progress_callback(0, len(patients), f"Fetching clinical observations for 0/{len(patients)} patient(s)...")
    all_obs_columns: List[str] = []
    seen_obs_columns = set()
    buffered_rows: List[Tuple[List[str], Dict[str, str]]] = []
    org_code = (facility_code or facility_name or "FAC").strip()

    concurrency = min(8, max(1, len(patients)))
    with ThreadPoolExecutor(max_workers=concurrency) as executor:
        # Pass program_value="" during extraction so 10-14yo RMH patients are not dropped prematurely;
        # we tag the target_program cleanly on the resulting DataFrame.
        futures = {
            executor.submit(
                build_patient_row,
                api,
                patient_uuid,
                display,
                org_code,
                "",
                visit_date,
            ): (patient_uuid, display)
            for patient_uuid, display, visit_date in patients
        }
        total_p = len(patients)
        completed = 0
        for future in as_completed(futures):
            completed += 1
            fixed_row, obs_values = future.result()
            if progress_callback:
                progress_callback(completed, total_p, f"Fetching Bahmni patient {completed}/{total_p}...")
            if not fixed_row:
                continue
            for col in obs_values:
                if col not in seen_obs_columns:
                    seen_obs_columns.add(col)
                    all_obs_columns.append(col)
            buffered_rows.append((fixed_row, obs_values))
            if completed % 10 == 0 or completed == total_p:
                log(f"Fetched clinical details for {completed}/{total_p} patient(s)...")

    if not buffered_rows:
        return pd.DataFrame()

    headers = [clean_csv_cell(col) for col in DETAIL_COLUMNS + all_obs_columns]
    rows: List[Dict[str, str]] = []
    for fixed_row, obs_values in buffered_rows:
        row_vals = [clean_csv_cell(v) for v in fixed_row]
        for col in all_obs_columns:
            row_vals.append(clean_csv_cell(obs_values.get(col, "")))
        rec = dict(zip(headers, row_vals))
        rec["program"] = target_program
        if facility_name and facility_name.strip():
            rec["org_unit"] = facility_name.strip()
        rows.append(rec)

    log(f"Extracted {len(rows)} patient record(s) from Bahmni.")
    return pd.DataFrame(rows)


def _load_input_csv(input_file: str) -> pd.DataFrame:
    file_path = Path(input_file)
    if not file_path.is_file():
        file_path = settings.uploads_dir / input_file
    if not file_path.is_file():
        file_path = settings.exports_dir / input_file
    if not file_path.is_file():
        raise FileNotFoundError(f"Input Bahmni CSV not found: {input_file}")
    return pd.read_csv(file_path, dtype=str, keep_default_na=True)


# ==============================================================================
# WORKER 1: Delivery Register from Bahmni
# ==============================================================================
def run_rmh_delivery_register_bahmni_worker(
    ctx: JobContext,
    input_file: Optional[str] = None,
    bahmni_url: Optional[str] = None,
    username: Optional[str] = None,
    password: Optional[str] = None,
    visit_type: Optional[str] = "Delivery",
    start: Optional[str] = None,
    end: Optional[str] = None,
    facility_name: Optional[str] = None,
    facility_code: Optional[str] = None,
    output_filename: Optional[str] = None,
    output_dir: Optional[str] = None,
    sheet_per_facility: bool = False,
) -> dict:
    ctx.log("Starting Delivery Register generation from Bahmni...")
    ctx.update_progress(5, 100, "Preparing Bahmni maternal data...", log_update=False)

    if input_file:
        ctx.update_progress(15, 100, f"Loading Bahmni export CSV: {Path(input_file).name}", log_update=False)
        ctx.log(f"Loading Bahmni export CSV: {Path(input_file).name}")
        df = _load_input_csv(input_file)
        ctx.update_progress(55, 100, f"Loaded {len(df):,} raw records from CSV.", log_update=False)
    else:
        creds = resolve_bahmni_creds(bahmni_url, username, password)
        df = fetch_bahmni_df(
            base_url=creds["base_url"],
            username=creds["username"],
            password=creds["password"],
            visit_type_name=visit_type or "Delivery",
            target_program=MATERNAL_PROGRAM,
            facility_name=facility_name or "Bahmni Hospital",
            facility_code=facility_code or "FAC",
            start_date=start,
            end_date=end,
            log_fn=ctx.log,
            progress_callback=lambda done, total, msg: ctx.set_step_progress(done, total, 8, 58, msg),
        )

    raw_count = len(df)
    ctx.log(f"Raw Bahmni maternal records: {raw_count:,}")
    ctx.update_progress(60, 100, "Filtering eligible Delivery Summary visits & applying Bahmni System Mapping...")
    df = normalize_bahmni_maternal_df(df, default_facility=facility_name or "Bahmni Hospital")
    ctx.log(
        f"Eligible visits with Delivery Summary filled: {len(df):,} "
        f"(excluded {max(raw_count - len(df), 0):,} visit(s) without Delivery Summary)."
    )

    ctx.update_progress(68, 100, "Filtering deliveries by date and facility...", log_update=False)
    effective_facility = None
    if facility_name and not df.empty and RMH_RAW["facility"] in df.columns:
        fac_norm = facility_name.strip().lower()
        if (df[RMH_RAW["facility"]].fillna("").astype(str).str.strip().str.lower() == fac_norm).any():
            effective_facility = facility_name
    df = filter_rmh_df(df, start=start, end=end, facility=effective_facility)
    ctx.log(f"Deliveries after date/facility filtering: {len(df):,}")

    wb = Workbook()
    wb.remove(wb.active)
    all_tallies = []

    if sheet_per_facility and RMH_RAW["facility"] in df:
        facilities = sorted(df[RMH_RAW["facility"]].dropna().unique())
        ctx.log(f"Generating {len(facilities)} facility sheet(s)...")
        for idx, fac in enumerate(facilities, start=1):
            ctx.set_step_progress(idx - 1, max(len(facilities), 1), 72, 92, f"Building Delivery Register sheet ({idx}/{len(facilities)}): {fac}")
            grp = df[df[RMH_RAW["facility"]] == fac]
            reg_name = _safe_mode(grp[RMH_RAW["region"]]) if RMH_RAW["region"] in grp else ""
            d_from, d_to = _safe_date_range(grp[RMH_RAW["enroll_date"]]) if RMH_RAW["enroll_date"] in grp else ("—", "—")

            reg = build_rmh_register(grp)
            sheet_name = str(fac)[:28].strip() or "Delivery Register"
            ws = wb.create_sheet(title=sheet_name)
            write_rmh_sheet(ws, reg, fac, reg_name, d_from, d_to)

            t = compute_rmh_tally(reg)
            t["_facility"] = sheet_name
            all_tallies.append(t)
            ctx.set_step_progress(idx, max(len(facilities), 1), 72, 92, f"Built sheet {idx}/{len(facilities)}: {fac}")
    else:
        fac_list = df[RMH_RAW["facility"]].dropna().unique() if RMH_RAW["facility"] in df else []
        fac_label = str(fac_list[0]) if len(fac_list) == 1 else (facility_name or "Bahmni Facility")
        reg_name = _safe_mode(df[RMH_RAW["region"]]) if RMH_RAW["region"] in df else ""
        d_from, d_to = _safe_date_range(df[RMH_RAW["enroll_date"]]) if RMH_RAW["enroll_date"] in df else ("—", "—")

        ctx.log(f"Building Delivery Register for {len(df):,} deliveries...")
        ctx.update_progress(75, 100, f"Building Delivery Register for {len(df):,} deliveries...", log_update=False)
        reg = build_rmh_register(df)
        ctx.update_progress(84, 100, "Formatting Delivery Register worksheet...", log_update=False)
        ws = wb.create_sheet(title="Delivery Register")
        write_rmh_sheet(ws, reg, fac_label, str(reg_name), d_from, d_to)

        t = compute_rmh_tally(reg)
        t["_facility"] = fac_label
        all_tallies.append(t)

    ctx.update_progress(92, 100, "Writing Tally Summary and saving workbook...", log_update=False)
    ws_tally = wb.create_sheet(title="Tally Summary")
    write_rmh_tally_sheet(ws_tally, all_tallies)

    target_dir = resolve_output_dir(output_dir, settings.exports_dir)
    target_dir.mkdir(parents=True, exist_ok=True)
    out_name = (output_filename or "delivery_register_bahmni.xlsx").strip()
    if not out_name.lower().endswith(".xlsx"):
        out_name = f"{out_name}.xlsx"
    out_path = target_dir / out_name
    wb.save(out_path)
    ctx.log(f"Successfully generated Delivery Register from Bahmni: {out_path.name}")
    ctx.update_progress(100, 100, "Delivery Register generated.")

    combined_tallies = {}
    if all_tallies:
        combined_tallies = {
            k: sum(t.get(k, 0) for t in all_tallies if isinstance(t.get(k), (int, float)))
            for k in all_tallies[0]
            if not k.startswith("_")
        }

    res = {
        "status": "success",
        "source": "Bahmni",
        "total_records": len(df),
        "output_file": str(out_path),
        "output_dir": str(target_dir),
        "filename": out_path.name,
        "tallies": combined_tallies,
    }
    ctx.result_file = str(out_path)
    ctx.artifacts.update(res)
    return res


# ==============================================================================
# WORKER 2: HMIS RMH Report (01.2) from Bahmni
# ==============================================================================
def run_rmh_aggregate_report_bahmni_worker(
    ctx: JobContext,
    input_file: Optional[str] = None,
    bahmni_url: Optional[str] = None,
    username: Optional[str] = None,
    password: Optional[str] = None,
    visit_type: Optional[str] = "Delivery",
    period: str = "201702",
    start: Optional[str] = None,
    end: Optional[str] = None,
    facility_name: Optional[str] = None,
    output_filename: Optional[str] = None,
    preview_filename: Optional[str] = None,
    json_filename: Optional[str] = None,
    output_dir: Optional[str] = None,
) -> dict:
    ctx.log(f"Starting 01.2 RMH Monthly Report calculation from Bahmni ({period})...")
    ctx.update_progress(5, 100, "Preparing Bahmni maternal records...", log_update=False)

    if input_file:
        ctx.update_progress(15, 100, f"Loading Bahmni export CSV: {Path(input_file).name}", log_update=False)
        ctx.log(f"Loading Bahmni export CSV: {Path(input_file).name}")
        df = _load_input_csv(input_file)
        ctx.update_progress(55, 100, f"Loaded {len(df):,} raw records from CSV.", log_update=False)
    else:
        creds = resolve_bahmni_creds(bahmni_url, username, password)
        df = fetch_bahmni_df(
            base_url=creds["base_url"],
            username=creds["username"],
            password=creds["password"],
            visit_type_name=visit_type or "Delivery",
            target_program=MATERNAL_PROGRAM,
            facility_name=facility_name or "Bahmni Hospital",
            start_date=start,
            end_date=end,
            log_fn=ctx.log,
            progress_callback=lambda done, total, msg: ctx.set_step_progress(done, total, 8, 58, msg),
        )

    raw_count = len(df)
    ctx.log(f"Loaded {raw_count:,} maternal records from Bahmni.")
    ctx.update_progress(60, 100, "Filtering eligible Delivery Summary visits & applying Bahmni System Mapping...")
    df = normalize_bahmni_maternal_df(df, default_facility=facility_name or "Bahmni Hospital")
    ctx.log(
        f"Eligible visits with Delivery Summary filled: {len(df):,} "
        f"(excluded {max(raw_count - len(df), 0):,} visit(s) without Delivery Summary)."
    )

    ctx.update_progress(68, 100, "Filtering deliveries for reporting period...", log_update=False)
    effective_facility = None
    if facility_name and not df.empty and RMH_RAW["facility"] in df.columns:
        fac_norm = facility_name.strip().lower()
        if (df[RMH_RAW["facility"]].fillna("").astype(str).str.strip().str.lower() == fac_norm).any():
            effective_facility = facility_name
    df = filter_rmh_df(df, start=start, end=end, facility=effective_facility)
    ctx.log(f"Deliveries within reporting period: {len(df):,}")

    ctx.log("Computing MoH 01.2 indicators from Bahmni data...")
    ctx.update_progress(75, 100, "Computing MoH 01.2 indicators...")
    agg_df = df.astype(object).where(df.notna(), None)
    computed_values = compute_rmh_indicators(agg_df)
    non_null_count = sum(1 for v in computed_values.values() if isinstance(v, (int, float)))
    not_avail_count = sum(1 for v in computed_values.values() if v == "Not available")
    ctx.log(f"Computed {non_null_count} indicators with valid values ({not_avail_count} marked Not available).")
    ctx.update_progress(88, 100, "Writing RMH Report workbook and JSON...", log_update=False)

    target_dir = resolve_output_dir(output_dir, settings.exports_dir)
    target_dir.mkdir(parents=True, exist_ok=True)
    out_name = (output_filename or preview_filename or f"rmh_{period}_bahmni.xlsx").strip()
    if not out_name.lower().endswith(".xlsx"):
        out_name = f"{out_name}.xlsx"
    prev_path = target_dir / out_name
    fac_label = facility_name or (str(df[RMH_RAW["facility"]].iloc[0]) if len(df) and RMH_RAW["facility"] in df else "Bahmni Facility")
    write_rmh_preview_excel(computed_values, period, fac_label, str(prev_path))
    ctx.log(f"Saved filled RMH Report workbook: {prev_path.name}")
    json_path = target_dir / f"{prev_path.stem}.json"
    ctx.log(f"Saved filled RMH Report JSON: {json_path.name}")

    if json_filename:
        summary_path = target_dir / json_filename
        summary_path.write_text(json.dumps(computed_values, indent=2), encoding="utf-8")

    ctx.update_progress(100, 100, "RMH Report complete.")
    res = {
        "status": "success",
        "source": "Bahmni",
        "period": period,
        "facility": fac_label,
        "total_records": len(df),
        "computed_indicators_count": non_null_count,
        "values": computed_values,
        "preview_file": str(prev_path),
        "output_file": str(prev_path),
        "json_file": str(json_path),
        "output_dir": str(target_dir),
        "filename": prev_path.name,
        "json_filename": json_path.name,
    }
    ctx.result_file = str(prev_path)
    ctx.artifacts.update(res)
    return res


# ==============================================================================
# WORKER 3: NICU Register from Bahmni
# ==============================================================================
def run_nh_neonatal_register_bahmni_worker(
    ctx: JobContext,
    input_file: Optional[str] = None,
    bahmni_url: Optional[str] = None,
    username: Optional[str] = None,
    password: Optional[str] = None,
    visit_type: Optional[str] = "NICU",
    start: Optional[str] = None,
    end: Optional[str] = None,
    facility_name: Optional[str] = None,
    facility_code: Optional[str] = None,
    output_filename: Optional[str] = None,
    output_dir: Optional[str] = None,
    sheet_per_facility: bool = False,
) -> dict:
    ctx.log("Starting NICU Register generation from Bahmni...")
    ctx.update_progress(5, 100, "Preparing Bahmni neonatal records...", log_update=False)

    if input_file:
        ctx.update_progress(15, 100, f"Loading Bahmni export CSV: {Path(input_file).name}", log_update=False)
        ctx.log(f"Loading Bahmni export CSV: {Path(input_file).name}")
        df = _load_input_csv(input_file)
        ctx.update_progress(55, 100, f"Loaded {len(df):,} raw records from CSV.", log_update=False)
    else:
        creds = resolve_bahmni_creds(bahmni_url, username, password)
        df = fetch_bahmni_df(
            base_url=creds["base_url"],
            username=creds["username"],
            password=creds["password"],
            visit_type_name=visit_type or "NICU",
            target_program=NEONATAL_PROGRAM,
            facility_name=facility_name or "Bahmni Hospital",
            facility_code=facility_code or "FAC",
            start_date=start,
            end_date=end,
            log_fn=ctx.log,
            progress_callback=lambda done, total, msg: ctx.set_step_progress(done, total, 8, 58, msg),
        )

    raw_count = len(df)
    ctx.log(f"Raw Bahmni neonatal records: {raw_count:,}")
    ctx.update_progress(60, 100, "Filtering eligible NICU Admission Care Form visits & applying Bahmni System Mapping...")
    df = normalize_bahmni_neonatal_df(df, default_facility=facility_name or "Bahmni Hospital")
    ctx.log(
        f"Eligible visits with NICU Admission Care Form filled: {len(df):,} "
        f"(excluded {max(raw_count - len(df), 0):,} visit(s) without NICU Admission Care Form)."
    )

    ctx.update_progress(68, 100, "Filtering admissions by date and facility...", log_update=False)
    effective_facility = None
    if facility_name and not df.empty and NH_RAW["facility"] in df.columns:
        fac_norm = facility_name.strip().lower()
        if (df[NH_RAW["facility"]].fillna("").astype(str).str.strip().str.lower() == fac_norm).any():
            effective_facility = facility_name
    df = filter_nh_df(df, start=start, end=end, facility=effective_facility)
    ctx.log(f"Admissions after date/facility filtering: {len(df):,}")

    wb = Workbook()
    wb.remove(wb.active)
    all_tallies = []

    if sheet_per_facility and NH_RAW["facility"] in df:
        facilities = sorted(df[NH_RAW["facility"]].dropna().unique())
        ctx.log(f"Generating {len(facilities)} facility sheet(s)...")
        for idx, fac in enumerate(facilities, start=1):
            ctx.set_step_progress(idx - 1, max(len(facilities), 1), 72, 92, f"Building NICU Register sheet ({idx}/{len(facilities)}): {fac}")
            grp = df[df[NH_RAW["facility"]] == fac]
            reg_name = _safe_mode(grp[NH_RAW["region"]]) if NH_RAW["region"] in grp else ""
            d_from, d_to = _safe_date_range(grp[NH_RAW["enroll_date"]]) if NH_RAW["enroll_date"] in grp else ("—", "—")

            reg = build_nh_register(grp)
            sheet_name = str(fac)[:28].strip() or "NICU Register"
            ws = wb.create_sheet(title=sheet_name)
            write_nh_sheet(ws, reg, fac, reg_name, d_from, d_to)

            t = compute_nh_tally(reg)
            t["_facility"] = sheet_name
            all_tallies.append(t)
            ctx.set_step_progress(idx, max(len(facilities), 1), 72, 92, f"Built sheet {idx}/{len(facilities)}: {fac}")
    else:
        fac_list = df[NH_RAW["facility"]].dropna().unique() if NH_RAW["facility"] in df else []
        fac_label = str(fac_list[0]) if len(fac_list) == 1 else (facility_name or "Bahmni Facility")
        reg_name = _safe_mode(df[NH_RAW["region"]]) if NH_RAW["region"] in df else ""
        d_from, d_to = _safe_date_range(df[NH_RAW["enroll_date"]]) if NH_RAW["enroll_date"] in df else ("—", "—")

        ctx.log(f"Building NICU Register for {len(df):,} admissions...")
        ctx.update_progress(75, 100, f"Building NICU Register for {len(df):,} admissions...", log_update=False)
        reg = build_nh_register(df)
        ctx.update_progress(84, 100, "Formatting NICU Register worksheet...", log_update=False)
        ws = wb.create_sheet(title="NICU Register")
        write_nh_sheet(ws, reg, fac_label, str(reg_name), d_from, d_to)

        t = compute_nh_tally(reg)
        t["_facility"] = fac_label
        all_tallies.append(t)

    ctx.update_progress(92, 100, "Writing Tally Summary and saving workbook...", log_update=False)
    ws_tally = wb.create_sheet(title="Tally Summary")
    write_nh_tally_sheet(ws_tally, all_tallies)

    target_dir = resolve_output_dir(output_dir, settings.exports_dir)
    target_dir.mkdir(parents=True, exist_ok=True)
    out_name = (output_filename or "nicu_register_bahmni.xlsx").strip()
    if not out_name.lower().endswith(".xlsx"):
        out_name = f"{out_name}.xlsx"
    out_path = target_dir / out_name
    wb.save(out_path)
    ctx.log(f"Successfully generated NICU Register from Bahmni: {out_path.name}")
    ctx.update_progress(100, 100, "NICU Register generated.")

    combined_tallies = {}
    if all_tallies:
        combined_tallies = {
            k: sum(t.get(k, 0) for t in all_tallies if isinstance(t.get(k), (int, float)))
            for k in all_tallies[0]
            if not k.startswith("_")
        }

    res = {
        "status": "success",
        "source": "Bahmni",
        "total_records": len(df),
        "output_file": str(out_path),
        "output_dir": str(target_dir),
        "filename": out_path.name,
        "tallies": combined_tallies,
    }
    ctx.result_file = str(out_path)
    ctx.artifacts.update(res)
    return res


# ==============================================================================
# WORKER 4: HMIS NCH Report (04.2) from Bahmni
# ==============================================================================
def run_nh_aggregate_report_bahmni_worker(
    ctx: JobContext,
    input_file: Optional[str] = None,
    bahmni_url: Optional[str] = None,
    username: Optional[str] = None,
    password: Optional[str] = None,
    visit_type: Optional[str] = "NICU",
    period: str = "201702",
    start: Optional[str] = None,
    end: Optional[str] = None,
    facility_name: Optional[str] = None,
    output_filename: Optional[str] = None,
    preview_filename: Optional[str] = None,
    json_filename: Optional[str] = None,
    output_dir: Optional[str] = None,
) -> dict:
    ctx.log(f"Starting 04.2 NCH Monthly Report calculation from Bahmni ({period})...")
    ctx.update_progress(5, 100, "Preparing Bahmni neonatal records...", log_update=False)

    if input_file:
        ctx.update_progress(15, 100, f"Loading Bahmni export CSV: {Path(input_file).name}", log_update=False)
        ctx.log(f"Loading Bahmni export CSV: {Path(input_file).name}")
        df = _load_input_csv(input_file)
        ctx.update_progress(55, 100, f"Loaded {len(df):,} raw records from CSV.", log_update=False)
    else:
        creds = resolve_bahmni_creds(bahmni_url, username, password)
        df = fetch_bahmni_df(
            base_url=creds["base_url"],
            username=creds["username"],
            password=creds["password"],
            visit_type_name=visit_type or "NICU",
            target_program=NEONATAL_PROGRAM,
            facility_name=facility_name or "Bahmni Hospital",
            start_date=start,
            end_date=end,
            log_fn=ctx.log,
            progress_callback=lambda done, total, msg: ctx.set_step_progress(done, total, 8, 58, msg),
        )

    raw_count = len(df)
    ctx.log(f"Loaded {raw_count:,} neonatal records from Bahmni.")
    ctx.update_progress(60, 100, "Filtering eligible NICU Admission Care Form visits & applying Bahmni System Mapping...")
    df = normalize_bahmni_neonatal_df(df, default_facility=facility_name or "Bahmni Hospital")
    ctx.log(
        f"Eligible visits with NICU Admission Care Form filled: {len(df):,} "
        f"(excluded {max(raw_count - len(df), 0):,} visit(s) without NICU Admission Care Form)."
    )

    ctx.update_progress(68, 100, "Filtering admissions for reporting period...", log_update=False)
    effective_facility = None
    if facility_name and not df.empty and NH_RAW["facility"] in df.columns:
        fac_norm = facility_name.strip().lower()
        if (df[NH_RAW["facility"]].fillna("").astype(str).str.strip().str.lower() == fac_norm).any():
            effective_facility = facility_name
    df = filter_nh_df(df, start=start, end=end, facility=effective_facility)
    ctx.log(f"Admissions within reporting period: {len(df):,}")

    ctx.log("Computing MoH 04.2 indicators from Bahmni data...")
    ctx.update_progress(75, 100, "Computing MoH 04.2 indicators...")
    agg_df = df.astype(object).where(df.notna(), None)
    computed_values = compute_nh_indicators(agg_df)
    non_null_count = sum(1 for v in computed_values.values() if isinstance(v, (int, float)))
    not_avail_count = sum(1 for v in computed_values.values() if v == "Not available")
    ctx.log(f"Computed {non_null_count} indicators with valid values ({not_avail_count} marked Not available).")
    ctx.update_progress(88, 100, "Writing NCH Report workbook and JSON...", log_update=False)

    target_dir = resolve_output_dir(output_dir, settings.exports_dir)
    target_dir.mkdir(parents=True, exist_ok=True)
    out_name = (output_filename or preview_filename or f"nh_{period}_bahmni.xlsx").strip()
    if not out_name.lower().endswith(".xlsx"):
        out_name = f"{out_name}.xlsx"
    prev_path = target_dir / out_name
    fac_label = facility_name or (str(df[NH_RAW["facility"]].iloc[0]) if len(df) and NH_RAW["facility"] in df else "Bahmni Facility")
    write_nh_preview_excel(computed_values, period, fac_label, str(prev_path))
    ctx.log(f"Saved filled NCH Report workbook: {prev_path.name}")
    json_path = target_dir / f"{prev_path.stem}.json"
    ctx.log(f"Saved filled NCH Report JSON: {json_path.name}")

    if json_filename:
        summary_path = target_dir / json_filename
        summary_path.write_text(json.dumps(computed_values, indent=2), encoding="utf-8")

    ctx.update_progress(100, 100, "NCH Report complete.")
    res = {
        "status": "success",
        "source": "Bahmni",
        "period": period,
        "facility": fac_label,
        "total_records": len(df),
        "computed_indicators_count": non_null_count,
        "values": computed_values,
        "preview_file": str(prev_path),
        "output_file": str(prev_path),
        "json_file": str(json_path),
        "output_dir": str(target_dir),
        "filename": prev_path.name,
        "json_filename": json_path.name,
    }
    ctx.result_file = str(prev_path)
    ctx.artifacts.update(res)
    return res
