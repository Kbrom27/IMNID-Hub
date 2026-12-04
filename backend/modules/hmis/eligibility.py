"""Form-completion eligibility filters for MoH HMIS reports and registers.

Business rules (strictly scoped to HMIS reports and registers):
  - RMH Report (01.2) and Delivery Register:
      In addition to visit type / program enrollment, only records that have at
      least one non-empty clinical value recorded on the Delivery Summary form
      (regardless of minor naming/casing/suffix variations such as
      "Delivery summary", "Delivery Summary", "Delivery summary form", etc.)
      are eligible and counted.
  - NCH Report (04.2) and NICU Register:
      In addition to visit type / program enrollment, only records that have at
      least one non-empty clinical value recorded on the NICU Admission Care
      Form (regardless of minor naming/casing/suffix variations such as
      "NICU Admission Careform", "NICU Admission Care Form",
      "Neonatal Admission Care Form", "NICU admission form", etc.) are eligible
      and counted.

Checking eligibility BEFORE demographic or cross-form fallbacks (e.g.
visit_date -> admit_date, birth_date -> dob, Labour Management -> del_mode)
ensures mistakenly started visits without the required form filled are never
counted.
"""

from __future__ import annotations

import re
from typing import List, Tuple

import pandas as pd

ELIGIBLE_DELIVERY_SUMMARY_COL = "_hmis_delivery_summary_eligible"
ELIGIBLE_NICU_ADMISSION_COL = "_hmis_nicu_admission_eligible"

_META_SUFFIXES = (
    "_event_id",
    "_event_date",
    "_event_status",
    "_status",
    "_due_date",
    "_scheduled_at",
    "_created_at",
    "_updated_at",
)

_META_FIELD_TOKENS = (
    "event id",
    "event date",
    "event status",
    "due date",
    "scheduled at",
)

_BLANK_STRINGS = frozenset({"", "nan", "none", "null", "nat", "<na>"})


def _norm_form_text(label: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(label or "").lower()).strip()


def is_delivery_summary_label(label: str) -> bool:
    """Return True if a form or DHIS2 program-stage name refers to Delivery Summary."""
    norm = _norm_form_text(label)
    if not norm:
        return False
    tokens = set(norm.split())
    compact = norm.replace(" ", "")
    if "delivery" in tokens and ("summary" in tokens or "summery" in tokens):
        return True
    return "deliverysummary" in compact or "deliverysummery" in compact


def is_nicu_admission_label(label: str) -> bool:
    """Return True if a form or DHIS2 program-stage name refers to NICU / Neonatal Admission Care Form."""
    norm = _norm_form_text(label)
    if not norm:
        return False
    tokens = set(norm.split())
    compact = norm.replace(" ", "")
    has_neo = bool(tokens & {"nicu", "neonatal", "neonate", "newborn", "ncu"}) or any(
        w in compact for w in ("nicu", "neonatal", "neonate", "newborn")
    )
    has_adm = ("admission" in tokens) or ("admit" in tokens) or ("admission" in compact)
    return has_neo and has_adm


def _extract_column_form_label(col_name: str) -> Tuple[str, bool]:
    """Extract `(form_or_stage_label, is_metadata_column)` from a DataFrame column name.

    Supports all HMIS input formats:
      1. Raw Bahmni / OpenMRS 3 exports: ``"<Concept> [<Form Name>]"``
      2. Interop transformed CSVs:        ``"<Stage> :: <Data Element>"``
      3. DHIS2 API / CSV exports:         ``"<Stage>_<Data Element>"``
    """
    col = str(col_name or "").strip()
    if not col:
        return "", False

    # 1. Bracketed form suffix: "<Concept> [<Form Name>]"
    m = re.search(r"\[([^\]]+)\]\s*$", col)
    if m:
        label = m.group(1).strip()
        concept_part = _norm_form_text(col[: m.start()])
        is_meta = any(concept_part.endswith(t) for t in _META_FIELD_TOKENS)
        return label, is_meta

    # 2. Transformed Interop CSV: "<Stage> :: <Data Element>"
    if " :: " in col:
        stage, field = col.split(" :: ", 1)
        field_norm = _norm_form_text(field)
        is_meta = any(field_norm.endswith(t) for t in _META_FIELD_TOKENS)
        return stage.strip(), is_meta

    # 3. DHIS2 flat / CSV format: "<Stage>_<Data Element>"
    if "_" in col:
        stage = col.split("_", 1)[0].strip()
        col_low = col.lower()
        is_meta = col_low.endswith(_META_SUFFIXES)
        return stage, is_meta

    return "", False


def _is_non_empty_series(series: pd.Series) -> pd.Series:
    """Boolean mask that is True for rows with a genuine non-blank value."""
    if series.empty:
        return pd.Series(dtype=bool, index=series.index)
    notna = series.notna()
    cleaned = series.astype(str).str.strip().str.lower()
    return notna & ~cleaned.isin(_BLANK_STRINGS)


def _matching_form_columns(df: pd.DataFrame, matcher) -> List[str]:
    cols: List[str] = []
    for col in df.columns:
        if col in (ELIGIBLE_DELIVERY_SUMMARY_COL, ELIGIBLE_NICU_ADMISSION_COL):
            continue
        label, is_meta = _extract_column_form_label(str(col))
        if not is_meta and label and matcher(label):
            cols.append(col)
    return cols


def has_delivery_summary_mask(df: pd.DataFrame) -> pd.Series:
    """Return a boolean Series marking rows with a filled Delivery Summary form."""
    if df is None or df.empty:
        return pd.Series(dtype=bool, index=df.index if df is not None else None)
    if ELIGIBLE_DELIVERY_SUMMARY_COL in df.columns:
        return df[ELIGIBLE_DELIVERY_SUMMARY_COL].fillna(False).astype(bool)

    cols = _matching_form_columns(df, is_delivery_summary_label)
    mask = pd.Series(False, index=df.index, dtype=bool)
    for col in cols:
        mask |= _is_non_empty_series(df[col])
    return mask


def has_nicu_admission_mask(df: pd.DataFrame) -> pd.Series:
    """Return a boolean Series marking rows with a filled NICU Admission Care Form."""
    if df is None or df.empty:
        return pd.Series(dtype=bool, index=df.index if df is not None else None)
    if ELIGIBLE_NICU_ADMISSION_COL in df.columns:
        return df[ELIGIBLE_NICU_ADMISSION_COL].fillna(False).astype(bool)

    cols = _matching_form_columns(df, is_nicu_admission_label)
    mask = pd.Series(False, index=df.index, dtype=bool)
    for col in cols:
        mask |= _is_non_empty_series(df[col])
    return mask


def filter_delivery_summary_df(
    df: pd.DataFrame,
    *,
    mark_eligible: bool = False,
    drop_marker: bool = False,
) -> Tuple[pd.DataFrame, int]:
    """Filter DataFrame to rows with a filled Delivery Summary form.

    Returns ``(filtered_df, excluded_count)``.
    """
    if df is None or df.empty:
        out = pd.DataFrame(columns=df.columns if df is not None else [])
        if drop_marker and ELIGIBLE_DELIVERY_SUMMARY_COL in out.columns:
            out = out.drop(columns=[ELIGIBLE_DELIVERY_SUMMARY_COL])
        return out, 0

    mask = has_delivery_summary_mask(df)
    total = len(df)
    filtered = df[mask].copy().reset_index(drop=True)
    excluded = total - len(filtered)
    if mark_eligible:
        filtered[ELIGIBLE_DELIVERY_SUMMARY_COL] = True
    elif drop_marker and ELIGIBLE_DELIVERY_SUMMARY_COL in filtered.columns:
        filtered = filtered.drop(columns=[ELIGIBLE_DELIVERY_SUMMARY_COL])
    return filtered, excluded


def filter_nicu_admission_df(
    df: pd.DataFrame,
    *,
    mark_eligible: bool = False,
    drop_marker: bool = False,
) -> Tuple[pd.DataFrame, int]:
    """Filter DataFrame to rows with a filled NICU Admission Care Form.

    Returns ``(filtered_df, excluded_count)``.
    """
    if df is None or df.empty:
        out = pd.DataFrame(columns=df.columns if df is not None else [])
        if drop_marker and ELIGIBLE_NICU_ADMISSION_COL in out.columns:
            out = out.drop(columns=[ELIGIBLE_NICU_ADMISSION_COL])
        return out, 0

    mask = has_nicu_admission_mask(df)
    total = len(df)
    filtered = df[mask].copy().reset_index(drop=True)
    excluded = total - len(filtered)
    if mark_eligible:
        filtered[ELIGIBLE_NICU_ADMISSION_COL] = True
    elif drop_marker and ELIGIBLE_NICU_ADMISSION_COL in filtered.columns:
        filtered = filtered.drop(columns=[ELIGIBLE_NICU_ADMISSION_COL])
    return filtered, excluded
