"""Shared helpers for hospital form-name prefix normalization (`MCH` / `NICU`).

Hospitals frequently customize standard OpenMRS / Bahmni clinical forms with
program prefixes so maternal and neonatal forms remain unambiguous across shared
clinics (for example ``MCH Physical Examination`` or ``NICU CPAP Followup sheet``),
or retain the unprefixed canonical stage name. This module provides a single
source of truth shared across Interoperability sync and HMIS reports/registers.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

_BLANK_STRINGS = frozenset({"", "nan", "none", "null", "nat", "<na>"})
_MCH_PREFIX_RE = re.compile(r"^\s*mch(?:[\s:_\-]+|$)", re.IGNORECASE)
_NICU_PREFIX_RE = re.compile(r"^\s*nicu(?:[\s:_\-]+|$)", re.IGNORECASE)
_ANY_PREFIX_RE = re.compile(r"^\s*(?:mch|nicu)(?:[\s:_\-]+|$)", re.IGNORECASE)

_CANONICAL_NICU_PREFIXED_ROOTS = (
    "admission care",
    "progress care",
)


def _program_kind(program: Optional[str]) -> Optional[str]:
    low = str(program or "").strip().casefold()
    if not low:
        return None
    if any(tok in low for tok in ("maternal", "alorai", "rmh", "delivery")):
        return "maternal"
    if any(tok in low for tok in ("neonatal", "qyjk", "nicu", "nch", "newborn", "ncf")):
        return "neonatal"
    return None


def strip_hospital_form_prefix(label: str, *, program: Optional[str] = None) -> str:
    """Strip optional leading ``MCH`` or ``NICU`` hospital prefixes from a form/stage name."""
    cleaned = re.sub(r"\s+", " ", str(label or "")).strip()
    if not cleaned:
        return ""

    kind = _program_kind(program)
    pattern = (
        _MCH_PREFIX_RE
        if kind == "maternal"
        else (_NICU_PREFIX_RE if kind == "neonatal" else _ANY_PREFIX_RE)
    )

    candidate = cleaned
    while True:
        updated = pattern.sub("", candidate, count=1).strip()
        if not updated or updated == candidate:
            break
        candidate = updated
    return candidate


def form_label_variants(label: str, *, program: Optional[str] = None) -> List[str]:
    """Return ordered deduplicated variants accounting for optional ``MCH`` / ``NICU`` prefixes."""
    cleaned = re.sub(r"\s+", " ", str(label or "")).strip()
    if not cleaned:
        return []

    variants: List[str] = []
    seen = set()

    def _add(v: str) -> None:
        s = re.sub(r"\s+", " ", str(v or "")).strip()
        if s and s.casefold() not in seen:
            seen.add(s.casefold())
            variants.append(s)

    _add(cleaned)
    stripped = strip_hospital_form_prefix(cleaned, program=program)
    _add(stripped)

    # Forms whose official DHIS2 stage name already starts with "NICU "
    # (e.g., "NICU Admission Careform", "NICU Progress Care Form") must also resolve
    # when hospitals either double-prefix ("NICU NICU Admission Careform") or omit it.
    kind = _program_kind(program)
    stripped_low = stripped.casefold()
    if kind in (None, "neonatal") and any(
        stripped_low.startswith(root) for root in _CANONICAL_NICU_PREFIXED_ROOTS
    ):
        _add(f"NICU {stripped}")

    if kind == "maternal" and stripped:
        _add(f"MCH {stripped}")
    elif kind == "neonatal" and stripped:
        _add(f"NICU {stripped}")

    return variants


def strip_hospital_prefix_from_key(
    key: str,
    *,
    program: Optional[str] = None,
    preserve_canonical_nicu: bool = True,
) -> str:
    """Normalize form/stage prefixes inside structured header keys.

    Supports ``"Concept [Form]"``, ``"Stage :: DE"``, and ``"Stage_DE"`` keys.
    """
    raw = str(key or "").strip()
    if not raw:
        return ""

    kind = _program_kind(program)

    def _clean_stage(stage_part: str) -> str:
        s_clean = re.sub(r"\s+", " ", stage_part).strip()
        stripped = strip_hospital_form_prefix(s_clean, program=program)
        if not stripped:
            return s_clean
        if preserve_canonical_nicu and kind in (None, "neonatal"):
            if any(stripped.casefold().startswith(root) for root in _CANONICAL_NICU_PREFIXED_ROOTS):
                # Prefer canonical "NICU Admission Careform" / "NICU Progress Care Form" casing if present
                if s_clean.casefold().startswith("nicu ") and not s_clean[5:].lstrip().casefold().startswith("nicu "):
                    return s_clean
                return f"NICU {stripped}"
        return stripped

    # 1. Bracketed: "<Concept> [<Form Name>]"
    m = re.search(r"^(.*?)\[([^\]]+)\]\s*$", raw)
    if m:
        concept = m.group(1).rstrip()
        form = _clean_stage(m.group(2))
        return f"{concept} [{form}]" if concept else f"[{form}]"

    # 2. Transformed Interop: "<Stage> :: <Data Element>"
    if " :: " in raw:
        stage, de = raw.split(" :: ", 1)
        return f"{_clean_stage(stage)} :: {de.strip()}"

    # 3. DHIS2 flat / CSV: "<Stage>_<Data Element>" or "<MCH|NICU>_<Stage>_<DE>"
    if "_" in raw:
        first, rest = raw.split("_", 1)
        first_cf = first.strip().casefold()
        if (
            (first_cf == "mch" and kind in (None, "maternal"))
            or (first_cf == "nicu" and kind in (None, "neonatal"))
        ) and "_" in rest:
            second, de = rest.split("_", 1)
            return f"{_clean_stage(f'{first} {second}')}_{de}"
        return f"{_clean_stage(first)}_{rest}"

    return raw


def expand_header_candidates(
    candidates: List[str],
    *,
    program: Optional[str] = None,
) -> List[str]:
    """Expand candidate column headers with optional ``MCH`` / ``NICU`` stage/form prefixes."""
    out: List[str] = []
    seen = set()

    def _add(val: str) -> None:
        if val and val.casefold() not in seen:
            seen.add(val.casefold())
            out.append(val)

    kind = _program_kind(program)
    prefixes = (
        ("MCH",)
        if kind == "maternal"
        else (("NICU",) if kind == "neonatal" else ("MCH", "NICU"))
    )

    for cand in candidates:
        c = str(cand or "").strip()
        if not c:
            continue
        _add(c)
        canonical = strip_hospital_prefix_from_key(c, program=program)
        _add(canonical)

        m = re.search(r"^(.*?)\[([^\]]+)\]\s*$", c)
        if m:
            base = m.group(1).rstrip()
            form = m.group(2).strip()
            for fv in form_label_variants(form, program=program):
                _add(f"{base} [{fv}]" if base else f"[{fv}]")
            stripped_form = strip_hospital_form_prefix(form, program=program)
            for pfx in prefixes:
                _add(f"{base} [{pfx} {stripped_form}]")
                _add(f"{base} [{pfx} {form}]")
            continue

        if " :: " in c:
            stage, de = c.split(" :: ", 1)
            for sv in form_label_variants(stage, program=program):
                _add(f"{sv} :: {de}")
            stripped_stage = strip_hospital_form_prefix(stage, program=program)
            for pfx in prefixes:
                _add(f"{pfx} {stripped_stage} :: {de}")
            continue

        if "_" in c:
            stage, de = c.split("_", 1)
            for sv in form_label_variants(stage, program=program):
                _add(f"{sv}_{de}")
            stripped_stage = strip_hospital_form_prefix(stage, program=program)
            for pfx in prefixes:
                _add(f"{pfx} {stripped_stage}_{de}")
                _add(f"{pfx}_{stripped_stage}_{de}")

    return out


def alias_prefixed_stage_columns(df: Any, *, program: Optional[str] = None) -> Any:
    """Return a copy of ``df`` with canonical unprefixed aliases added for prefixed columns.

    Preserves all original columns untouched and uses a single concat pass to avoid
    DataFrame fragmentation warnings.
    """
    if df is None or getattr(df, "empty", False) and len(getattr(df, "columns", [])) == 0:
        return df

    import pandas as pd

    out = df.copy()
    existing = set(str(c) for c in out.columns)
    to_add: Dict[str, Any] = {}

    for col in list(out.columns):
        col_str = str(col)
        canonical = strip_hospital_prefix_from_key(col_str, program=program, preserve_canonical_nicu=True)
        # Also provide un-NICU alias if canonical kept NICU (e.g. "NICU Admission Careform" vs "Admission Careform")
        alt_unprefixed = strip_hospital_prefix_from_key(col_str, program=program, preserve_canonical_nicu=False)
        for target in (canonical, alt_unprefixed):
            if not target or target == col_str:
                continue
            if target in existing:
                # Non-destructively backfill nulls only if target already exists
                series = out[col]
                cur = out[target]
                cur_blank = cur.isna() | cur.astype(str).str.strip().str.lower().isin(_BLANK_STRINGS)
                if cur_blank.any():
                    out[target] = cur.where(~cur_blank, series)
            elif target not in to_add:
                to_add[target] = out[col]

    if to_add:
        out = pd.concat([out, pd.DataFrame(to_add, index=out.index)], axis=1)
    return out
