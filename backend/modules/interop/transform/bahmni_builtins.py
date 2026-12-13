from __future__ import annotations

import json
import re
from collections import OrderedDict
from datetime import datetime
from typing import Any, Dict, List, Optional, Sequence, Tuple

try:
    from config import HEADER_SEPARATOR
except ImportError:
    from backend.modules.interop.config import HEADER_SEPARATOR

try:
    from utils import blank_to_empty, deduplicate, normalize_label
except ImportError:
    from backend.modules.interop.utils import blank_to_empty, deduplicate, normalize_label


REPEATED_EVENTS_COL = "_repeatable_stage_events_json"

MED_STAGE = "Physicians Medication Order"
DIAG_STAGE = "Diagnosis"
LAB_STAGE = "Laboratory"
PARTO_STAGE = "Delivery Monitoring partograph"

_NUM_RE = re.compile(r"[-+]?(?:\d+(?:\.\d+)?|\.\d+)")
_UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.IGNORECASE)
_DIAG_META_NOISE = frozenset({"primary", "secondary", "confirmed", "presumed", "false", "true"})


def _h(stage: str, de: str) -> str:
    return f"{stage}{HEADER_SEPARATOR}{de}"


def _parse_json_list(raw: Any) -> List[Dict[str, Any]]:
    text = str(raw or "").strip()
    if not text or not text.startswith("["):
        return []
    try:
        loaded = json.loads(text)
        if isinstance(loaded, list):
            return [item for item in loaded if isinstance(item, dict)]
    except Exception:
        pass
    return []


def _extract_num(val: Any) -> str:
    m = _NUM_RE.search(str(val or ""))
    return m.group(0) if m else ""


def _parse_float(val: Any) -> Optional[float]:
    s = _extract_num(val)
    if not s:
        return None
    try:
        return float(s)
    except ValueError:
        return None


def _parse_iso_dt(raw: Any) -> Optional[datetime]:
    text = str(raw or "").strip()
    if not text:
        return None
    m = re.match(r"^(\d{4}-\d{2}-\d{2})(?:[T\s](\d{2}:\d{2})(?::(\d{2}))?)?", text)
    if not m:
        return None
    ymd = m.group(1)
    hm = m.group(2) or "00:00"
    sec = m.group(3) or "00"
    try:
        return datetime.strptime(f"{ymd}T{hm}:{sec}", "%Y-%m-%dT%H:%M:%S")
    except ValueError:
        return None


def _set_if_blank(target: Dict[str, str], key: str, value: str) -> None:
    if key in target and not blank_to_empty(target.get(key, "")) and blank_to_empty(value):
        target[key] = str(value).strip()


def _merge_multitext(existing: str, additions: Sequence[str]) -> str:
    items: List[str] = []
    seen = set()
    for part in re.split(r"[;|,]+", str(existing or "")):
        p = part.strip()
        if p and p.casefold() not in seen:
            seen.add(p.casefold())
            items.append(p)
    for add in additions:
        p = str(add or "").strip()
        if p and p.casefold() not in seen:
            seen.add(p.casefold())
            items.append(p)
    return ";".join(items)


# ==============================================================================
# 1. PHYSICIANS MEDICATION ORDER (Bahmni 0.93 built-in Drug Orders -> wdLMvYUxZfR)
# ==============================================================================
_FREQ_PATTERNS: Tuple[Tuple[re.Pattern, str], ...] = (
    (re.compile(r"\b(stat|immediately|immediate|single\s*dose|once\s*only)\b", re.I), "Stat"),
    (re.compile(r"\b(prn|p\.r\.n|as\s*needed|when\s*needed|sos|s\.o\.s)\b", re.I), "Prn"),
    (re.compile(r"\b(q\.?4\.?h|every\s*4\s*h|4\s*hourly|q4)\b", re.I), "Q4H"),
    (re.compile(r"\b(q\.?6\.?h|every\s*6\s*h|6\s*hourly|q6)\b", re.I), "Q6H"),
    (re.compile(r"\b(q\.?i\.?d|four\s*times|4\s*times|4x/d)\b", re.I), "QID"),
    (re.compile(r"\b(t\.?i\.?d|t\.?d\.?s|thrice|three\s*times|3\s*times|every\s*8\s*h|q\.?8\.?h|8\s*hourly)\b", re.I), "TID"),
    (re.compile(r"\b(b\.?i\.?d|b\.?d|twice|two\s*times|2\s*times|every\s*12\s*h|q\.?12\.?h|12\s*hourly)\b", re.I), "BID"),
    (re.compile(r"\b(q\.?o\.?d|every\s*other\s*day|alternate\s*day)\b", re.I), "QOD"),
    (re.compile(r"\b(q\.?d|o\.?d|once\s*a?\s*day|once\s*daily|daily|every\s*24\s*h|q\.?24\.?h|24\s*hourly)\b", re.I), "QD"),
    (re.compile(r"\b(q\.?h|every\s*hour|hourly)\b", re.I), "QH"),
    (re.compile(r"\b(h\.?s|at\s*bedtime|bedtime|nocte|at\s*night|q\.?h\.?s)\b", re.I), "HS"),
    (re.compile(r"\b(a\.?c|before\s*meals?)\b", re.I), "AC"),
    (re.compile(r"\b(p\.?c|after\s*meals?)\b", re.I), "PC"),
)


def normalize_medication_frequency(raw: Any) -> str:
    text = str(raw or "").strip()
    if not text:
        return ""
    for pat, label in _FREQ_PATTERNS:
        if pat.search(text):
            return label
    return ""


def _parse_legacy_medications_text(raw: str, fallback_date: str) -> List[Dict[str, str]]:
    out: List[Dict[str, str]] = []
    for part in str(raw or "").split(" | "):
        entry = part.strip()
        if not entry:
            continue
        freq = normalize_medication_frequency(entry)
        dose_m = re.search(
            r"\b(\d+(?:\.\d+)?\s*(?:mg|g|gm|mcg|ug|ml|mL|iu|IU|units?|tab(?:let)?s?|cap(?:sule)?s?|vial|amp(?:oule)?s?|drops?))\b",
            entry,
            re.IGNORECASE,
        )
        dose = dose_m.group(1).strip() if dose_m else ""
        # Strip trailing route:/qty:/instructions: metadata to get crisp drug name
        name_clean = re.split(r"\b(?:qty:|route:|instructions:)", entry, maxsplit=1, flags=re.I)[0].strip()
        if dose_m:
            name_only = name_clean[: dose_m.start()].strip(" -,:;")
            if name_only:
                name_clean = name_only
        out.append({
            "date": fallback_date,
            "time": "",
            "name": name_clean or entry,
            "dose": dose,
            "frequency": freq,
            "ordered_by": "",
        })
    return out


def apply_maternal_medication_orders_transform(
    transformed_row: Dict[str, str],
    source_row: Dict[str, str],
    repeatable_events: Dict[str, List[Dict[str, Any]]],
) -> None:
    visit_date = blank_to_empty(source_row.get("visit_date", ""))
    structured = _parse_json_list(source_row.get("_bahmni_med_orders_json"))
    if not structured:
        # Check if IMNID custom [Physicians Medication Order] form already populated the row
        if blank_to_empty(transformed_row.get(_h(MED_STAGE, "Ordered medication name"), "")):
            # Ensure event date is set if custom form populated medication name
            _set_if_blank(transformed_row, _h(MED_STAGE, "Physician Medication order event date"), visit_date)
            _set_if_blank(transformed_row, _h(MED_STAGE, "Medication order date"), visit_date)
            return
        legacy_meds = blank_to_empty(source_row.get("medications", ""))
        if not legacy_meds:
            return
        structured = _parse_legacy_medications_text(legacy_meds, visit_date)

    if not structured:
        return

    built_events: List[Dict[str, Any]] = []
    for order in structured:
        name = blank_to_empty(order.get("name", ""))
        if not name:
            continue
        ev_date = blank_to_empty(order.get("date", "")) or visit_date
        ev_time = blank_to_empty(order.get("time", ""))
        dose = blank_to_empty(order.get("dose", ""))
        freq = normalize_medication_frequency(order.get("frequency", ""))
        ordered_by = blank_to_empty(order.get("ordered_by", ""))

        ev_fields: Dict[str, str] = {
            _h(MED_STAGE, "Ordered medication name"): name,
        }
        if ev_date:
            ev_fields[_h(MED_STAGE, "Physician Medication order event date")] = ev_date
            ev_fields[_h(MED_STAGE, "Medication order date")] = ev_date
        if ev_time:
            ev_fields[_h(MED_STAGE, "Medication order time")] = ev_time
        if dose:
            ev_fields[_h(MED_STAGE, "Ordered medication dose")] = dose
        if freq:
            ev_fields[_h(MED_STAGE, "Ordered medication frequency")] = freq
        if ordered_by:
            ev_fields[_h(MED_STAGE, "Medication ordered by")] = ordered_by

        match_keys: List[List[str]] = [[_h(MED_STAGE, "Ordered medication name"), name]]
        if ev_time:
            match_keys.append([_h(MED_STAGE, "Medication order time"), ev_time])
        elif dose:
            match_keys.append([_h(MED_STAGE, "Ordered medication dose"), dose])

        built_events.append({
            "eventDate": ev_date or visit_date,
            "fields": ev_fields,
            "match_headers": match_keys,
        })

    if not built_events:
        return

    # Capture any explicit custom IMNID [Physicians Medication Order] form entry BEFORE filling flat columns
    existing_custom_name = blank_to_empty(transformed_row.get(_h(MED_STAGE, "Ordered medication name"), ""))
    if existing_custom_name and not any(
        ev["fields"].get(_h(MED_STAGE, "Ordered medication name"), "").casefold() == existing_custom_name.casefold()
        for ev in built_events
    ):
        custom_fields = {
            col: blank_to_empty(transformed_row.get(col, ""))
            for col in (
                _h(MED_STAGE, "Physician Medication order event date"),
                _h(MED_STAGE, "Medication order date"),
                _h(MED_STAGE, "Medication order time"),
                _h(MED_STAGE, "Ordered medication name"),
                _h(MED_STAGE, "Ordered medication dose"),
                _h(MED_STAGE, "Ordered medication frequency"),
                _h(MED_STAGE, "Medication ordered by"),
            )
            if blank_to_empty(transformed_row.get(col, ""))
        }
        if custom_fields:
            built_events.insert(0, {
                "eventDate": custom_fields.get(_h(MED_STAGE, "Medication order date")) or visit_date,
                "fields": custom_fields,
                "match_headers": [[_h(MED_STAGE, "Ordered medication name"), existing_custom_name]],
            })

    # Populate flat row columns from primary/first order (preserving any explicit custom form values)
    first = built_events[0]["fields"]
    for col, val in first.items():
        _set_if_blank(transformed_row, col, val)

    repeatable_events[MED_STAGE] = built_events


# ==============================================================================
# 2. DIAGNOSIS (Bahmni 0.93 built-in Visit Diagnoses -> cBq2rlTwqW9)
# ==============================================================================
_HDP_RE = re.compile(
    r"\b(hdp|pih|hellp|eclampsia|pre[\s-]*eclampsia|gestational\s+hypertension|"
    r"pregnancy[\s-]*induced\s+hypertension|hypertensive\s+disorder|chronic\s+hypertension|"
    r"superimposed\s+pre[\s-]*eclampsia|severe\s+pe|mild\s+pe|pe\s+with\s+severity|pe\s+without\s+severity)\b",
    re.I,
)
_PROM_RE = re.compile(
    r"\b(p?prom|premature\s+rupture\s+of\s+membranes?|pre[\s-]*labo[u]?r\s+rupture\s+of\s+membranes?|"
    r"prolonged\s+rupture\s+of\s+membranes?|rupture\s+of\s+membranes?)\b",
    re.I,
)
_GDM_RE = re.compile(
    r"\b(gdm|gestational\s+diabetes(?:\s+mellitus)?|diabetes\s+mellitus\s+in\s+pregnancy|overt\s+dm\s+in\s+pregnancy)\b",
    re.I,
)
_APH_RE = re.compile(
    r"\b(aph|antepartum\s+ha?emorrhage|placenta\s+pr[ae]evia|placental\s+abruption|abruptio\s+placentae|vasa\s+pr[ae]evia)\b",
    re.I,
)
_OLIGO_RE = re.compile(r"(oligohydramnio|anhydramnio)", re.I)
_POLY_RE = re.compile(r"(polyhydramnio|\bhydramnios\b)", re.I)
_BOH_RE = re.compile(r"\b(boh|bad\s+obstetric\s+history|poor\s+obstetric\s+history)\b", re.I)

_LABOR_PATTERNS: Tuple[Tuple[re.Pattern, str], ...] = (
    (re.compile(r"\b(second\s+stage|2nd\s+stage|ssol)\b", re.I), "Second Stage of Labor"),
    (re.compile(r"\b(afsol|active\s+first\s+stage|active\s+phase(?:\s+of)?\s+labo[u]?r|active\s+labo[u]?r)\b", re.I), "AFSOL"),
    (re.compile(r"\b(lpfsol|lfsol|latent\s+first\s+stage|latent\s+phase(?:\s+of)?\s+labo[u]?r|latent\s+labo[u]?r)\b", re.I), "LPFSOL"),
    (re.compile(r"\b(false\s+labo[u]?r)\b", re.I), "False labor"),
    (re.compile(r"\b(not\s+in\s+labo[u]?r|no\s+labo[u]?r)\b", re.I), "No"),
)


def _is_diag_noise(text: str) -> bool:
    cleaned = str(text or "").strip()
    if not cleaned:
        return True
    norm = normalize_label(cleaned)
    return norm in _DIAG_META_NOISE or bool(_UUID_RE.fullmatch(cleaned))


def map_bahmni_maternal_diagnoses(
    diag_texts: Sequence[str],
) -> Dict[str, str]:
    complications: List[str] = []
    amniotic: List[str] = []
    others: List[str] = []
    labor_val = ""
    boh_val = ""

    def _add(lst: List[str], item: str) -> None:
        if item and item not in lst:
            lst.append(item)

    for raw in diag_texts:
        val = str(raw or "").strip()
        if not val or _is_diag_noise(val):
            continue
        recognized = False

        if _HDP_RE.search(val):
            _add(complications, "HDP")
            recognized = True
        if _GDM_RE.search(val):
            _add(complications, "GDM")
            recognized = True
        if _APH_RE.search(val):
            _add(complications, "APH")
            recognized = True
        if _PROM_RE.search(val):
            _add(complications, "PROM")
            recognized = True
        if _OLIGO_RE.search(val):
            _add(complications, "Amniotic fluid abnormalities")
            _add(amniotic, "Oligohydramnios")
            recognized = True
        if _POLY_RE.search(val):
            _add(complications, "Amniotic fluid abnormalities")
            _add(amniotic, "Polyhydramnios")
            recognized = True
        if _BOH_RE.search(val):
            boh_val = "Yes"
            recognized = True

        for pat, l_code in _LABOR_PATTERNS:
            if pat.search(val):
                # Prefer more advanced labor stage if multiple diagnoses exist across Gyn -> Labour
                if not labor_val:
                    labor_val = l_code
                recognized = True
                break

        if not recognized:
            _add(others, val)

    if others:
        _add(complications, "Others (specify)")

    if not complications and (labor_val or boh_val):
        # Obstetric complications (Hn4o3dCqqyT) is compulsory on Diagnosis stage
        complications = ["None"]

    return {
        "complications": ";".join(complications),
        "amniotic": ";".join(amniotic),
        "others": "; ".join(others),
        "labor": labor_val,
        "boh": boh_val,
    }


def apply_maternal_builtin_diagnosis_transform(
    transformed_row: Dict[str, str],
    source_row: Dict[str, str],
) -> None:
    visit_date = blank_to_empty(source_row.get("visit_date", ""))
    structured = _parse_json_list(source_row.get("_bahmni_diagnoses_json"))
    diag_texts: List[str] = []
    diag_date = ""

    if structured:
        for d in structured:
            name = blank_to_empty(d.get("name", ""))
            if name:
                diag_texts.append(name)
            if not diag_date and blank_to_empty(d.get("date", "")):
                diag_date = blank_to_empty(d.get("date", ""))
    else:
        for hdr in (
            "diagnoses",
            "Coded Diagnosis [Visit Diagnoses]",
            "Non-coded Diagnosis [Visit Diagnoses]",
            "Coded Diagnosis [Consultation]",
            "Non-coded Diagnosis [Consultation]",
            "Coded Diagnosis",
            "Non-coded Diagnosis",
        ):
            raw_v = blank_to_empty(source_row.get(hdr, ""))
            if raw_v:
                diag_texts.extend(p.strip() for p in raw_v.split(" | ") if p.strip())
                break

    if not diag_texts:
        return

    mapped = map_bahmni_maternal_diagnoses(diag_texts)

    comp_h = _h(DIAG_STAGE, "Obstetric complications")
    amn_h = _h(DIAG_STAGE, "Amniotic fluid abnormalities")
    oth_h = _h(DIAG_STAGE, "Obstetric complications Others")
    lab_h = _h(DIAG_STAGE, "Labor")
    boh_h = _h(DIAG_STAGE, "Bad Obstetric History")
    dt_h = _h(DIAG_STAGE, "Diagnosis event date")

    # Preserve explicit custom IMNID [Diagnosis] form selections; merge built-in diagnoses cleanly!
    existing_comp = blank_to_empty(transformed_row.get(comp_h, ""))
    if mapped["complications"]:
        if not existing_comp:
            transformed_row[comp_h] = mapped["complications"]
        elif existing_comp.casefold() != "none" and mapped["complications"].casefold() != "none":
            transformed_row[comp_h] = _merge_multitext(existing_comp, mapped["complications"].split(";"))
        elif existing_comp.casefold() == "none" and mapped["complications"].casefold() != "none":
            transformed_row[comp_h] = mapped["complications"]

    if mapped["amniotic"]:
        existing_amn = blank_to_empty(transformed_row.get(amn_h, ""))
        transformed_row[amn_h] = _merge_multitext(existing_amn, mapped["amniotic"].split(";"))

    if mapped["others"]:
        existing_oth = blank_to_empty(transformed_row.get(oth_h, ""))
        if not existing_oth:
            transformed_row[oth_h] = mapped["others"]
        elif mapped["others"].casefold() not in existing_oth.casefold():
            transformed_row[oth_h] = f"{existing_oth}; {mapped['others']}"

    _set_if_blank(transformed_row, lab_h, mapped["labor"])
    _set_if_blank(transformed_row, boh_h, mapped["boh"])

    if any(blank_to_empty(transformed_row.get(h, "")) for h in (comp_h, amn_h, oth_h, lab_h, boh_h)):
        _set_if_blank(transformed_row, dt_h, diag_date or visit_date)


# ==============================================================================
# 3. MATERNAL LABORATORY (Bahmni 0.93 OpenELIS / Lab Orders -> cwj0mP0aAjw)
# ==============================================================================
_MATERNAL_NUMERIC_LAB_SYNONYMS: Dict[str, Tuple[str, ...]] = {
    "WBC": ("total leucocyte count", "total leukocyte count", "wbc", "white blood cell", "white blood count", "leucocyte count", "leukocyte count"),
    "Granulocyte": ("granulocyte count", "granulocyte", "granulocytes", "gran %", "neutrophil %", "neutrophils %"),
    "Hemoglobin": ("haemoglobin", "hemoglobin", "hgb", "hb"),
    "Platelet": ("platelet count", "platelet", "platelets", "plt"),
    "Creatinine": ("serum creatinine", "creatinine", "cr"),
    "BUN": ("blood urea nitrogen", "bun", "urea"),
    "AST": ("sgot/ast", "sgot", "ast", "aspartate aminotransferase", "aspartate transaminase"),
    "ALT": ("sgpt/alt", "sgpt", "alt", "alanine aminotransferase", "alanine transaminase"),
    "ALP": ("alkaline phosphate", "alkaline phosphatase", "alp"),
    "PT": ("prothrombin time", "pt"),
    "PTT": ("activated partial thromboplastin", "partial thromboplastin", "aptt", "ptt"),
    "INR": ("inr", "international normalized ratio"),
    "LDH": ("ldh", "lactate dehydrogenase"),
    "RBS Level": ("random blood sugar", "random blood glucose", "fbs/rbs", "rbs", "fbs", "blood sugar", "blood glucose"),
}

_MATERNAL_LAB_GROUPS: Dict[str, Tuple[str, str]] = {
    "WBC": ("CBC", "WBC"),
    "Granulocyte": ("CBC", "Granulocyte"),
    "Hemoglobin": ("CBC", "Hemoglobin"),
    "Platelet": ("CBC", "Platelet"),
    "Creatinine": ("Renal Function test", "Creatinine"),
    "BUN": ("Renal Function test", "BUN"),
    "AST": ("Liver function test", "AST"),
    "ALT": ("Liver function test", "ALT"),
    "ALP": ("Liver function test", "ALP"),
    "PT": ("Coagulation profile", "PT"),
    "PTT": ("Coagulation profile", "PTT"),
    "INR": ("Coagulation profile", "INR"),
    "HBsAg": ("Other Laboratory Investigations", "HBsAg"),
    "PIHCT": ("Other Laboratory Investigations", "PIHCT"),
    "LDH": ("Other Laboratory Investigations", "LDH"),
    "Peripheral Morphology": ("Other Laboratory Investigations", "Peripheral Morphology"),
    "Blood film": ("Other Laboratory Investigations", "Blood film"),
    "RBS Level": ("Other Laboratory Investigations", "RBS Level"),
    "Stool Exam": ("Other Laboratory Investigations", "Stool Exam"),
}

_MATERNAL_BLOOD_GROUP_MAP = {
    "a+": "A+",
    "a-": "A-",
    "b+": "B+",
    "b-": "B\u2212",
    "ab+": "AB+",
    "ab-": "AB\u2212",
    "o+": "O+",
    "o-": "O\u2212",
}


def normalize_blood_group_rh(raw: Any) -> str:
    text = str(raw or "").strip().lower().replace("\u2212", "-")
    if not text:
        return ""
    if "not done" in text:
        return "Not Done"
    m = re.match(r"^(ab|a|b|o)\s*(.*)$", text)
    if not m:
        return ""
    abo = m.group(1)
    rest = m.group(2).strip()
    if "+" in rest or "pos" in rest or "post" in rest:
        return _MATERNAL_BLOOD_GROUP_MAP.get(f"{abo}+", "")
    if "-" in rest or "neg" in rest:
        return _MATERNAL_BLOOD_GROUP_MAP.get(f"{abo}-", "")
    return ""


def normalize_pos_neg(raw: Any, *, allow_not_done: bool = True) -> str:
    text = str(raw or "").strip().lower()
    if not text or text in ("na", "n/a", "none"):
        return ""
    if allow_not_done and "not done" in text:
        return "Not Done"
    if re.search(r"\b(non[\s-]*reactive|neg(?:ative)?|nr|nil|absent|normal)\b", text) or text in ("-ve", "-", "neg"):
        return "Negative"
    if re.search(r"\b(reactive|pos(?:itive)?|detected|seen|present)\b", text) or text in ("+ve", "+", "pos", "++", "+++"):
        return "Positive"
    return ""


def normalize_urine_semiquant(raw: Any) -> str:
    text = str(raw or "").strip().lower()
    if not text:
        return ""
    if re.search(r"\b(neg(?:ative)?|nil|absent|normal|none)\b", text) or text in ("-", "-ve", "0"):
        return "Negative"
    if "trace" in text or "tr" == text:
        return "Trace"
    if "++++" in text or "+4" in text or "4+" in text or "+++" in text or "+3" in text or "3+" in text:
        return "+++"
    if "++" in text or "+2" in text or "2+" in text:
        return "++"
    if "+" in text or "+1" in text or "1+" in text or "pos" in text:
        return "+"
    return ""


def _match_maternal_lab_test(panel: str, test: str, value: str, notes: str = "") -> Optional[Tuple[str, str]]:
    """Map a single Bahmni/OpenELIS lab result to (Laboratory DE name, normalized value)."""
    p_low = str(panel or "").strip().casefold()
    t_low = str(test or "").strip().casefold()
    combined_label = f"{t_low} {p_low}".strip()
    val_str = str(value or "").strip()
    if not val_str:
        return None

    is_urine = any(k in combined_label for k in ("urine", "urinalysis", "dipstick"))

    # 1. Urinalysis tests (must check BEFORE blood WBC / RBS / Protein!)
    if is_urine:
        if any(k in t_low for k in ("albumin", "protein")):
            norm = normalize_urine_semiquant(val_str)
            return ("Protein", norm) if norm else None
        if any(k in t_low for k in ("sugar", "glucose")):
            norm = normalize_urine_semiquant(val_str)
            return ("Sugar", norm) if norm else None
        if "ketone" in t_low or "acetone" in t_low:
            norm = normalize_urine_semiquant(val_str)
            return ("Ketone", norm) if norm else None
        if any(k in t_low for k in ("leucocyte", "leukocyte")):
            norm = normalize_pos_neg(val_str, allow_not_done=False)
            return ("Leucocyte esterase", norm) if norm else None
        if "nitrite" in t_low or "nitrate" in t_low:
            norm = normalize_pos_neg(val_str, allow_not_done=False)
            return ("Nitrate", norm) if norm else None
        if "bacteria" in t_low:
            norm = normalize_pos_neg(val_str, allow_not_done=False)
            return ("Bacteria", norm) if norm else None
        if "wbc" in t_low or "pus" in t_low or ("microscop" in combined_label and "wbc" in val_str.casefold()):
            norm = normalize_pos_neg(val_str, allow_not_done=False)
            if not norm and re.search(r"(many|seen|\d)", val_str, re.I):
                norm = "Positive"
            return ("WBC urinalysis", norm) if norm else None
        return None

    # 2. Blood Group & Rh
    if "blood group" in combined_label or ("rh" in t_low and "blood" in combined_label):
        norm = normalize_blood_group_rh(val_str)
        return ("Blood Group and Rh", norm) if norm else None

    # 3. Serology (VDRL, HBsAg, PIHCT/HIV)
    if "vdrl" in combined_label or "rpr" in t_low or "syphilis" in t_low:
        norm = normalize_pos_neg(val_str)
        return ("VDRL", norm) if norm else None
    if "hbsag" in combined_label or "hepatitis b" in combined_label:
        norm = normalize_pos_neg(val_str)
        return ("HBsAg", norm) if norm else None
    if any(k in combined_label for k in ("pihct", "pitc", "hiv rapid", "hiv test", "hiv serology")):
        norm = normalize_pos_neg(val_str)
        return ("PIHCT", norm) if norm else None

    # 4. Text Other Labs (Peripheral Morphology, Blood Film, Stool Exam)
    if "peripheral morphology" in combined_label or "peripheral blood film" in t_low:
        return ("Peripheral Morphology", val_str)
    if "blood film" in combined_label or "(bf)" in t_low or t_low == "bf":
        return ("Blood film", val_str)
    if "stool" in combined_label or "helminth" in t_low or "protozo" in t_low:
        full_val = f"{val_str} ({notes})" if notes else val_str
        return ("Stool Exam", full_val)

    # 5. Numeric CBC / Renal / Liver / Coagulation / LDH / RBS
    t_norm = normalize_label(t_low)
    t_tokens = set(t_norm.split())
    best_de = ""
    best_len = 0
    for de_name, synonyms in _MATERNAL_NUMERIC_LAB_SYNONYMS.items():
        for syn in synonyms:
            syn_norm = normalize_label(syn)
            syn_tokens = set(syn_norm.split())
            if syn_tokens and syn_tokens.issubset(t_tokens):
                score = sum(len(tok) for tok in syn_tokens)
                if score > best_len:
                    best_len = score
                    best_de = de_name
    if best_de:
        num = _extract_num(val_str)
        if num:
            return (best_de, num)
    return None


def _collect_flattened_lab_entries_from_row(source_row: Dict[str, str], fallback_date: str) -> List[Dict[str, str]]:
    """Fallback lab scanner for flattened CSV columns (e.g. 'Haemoglobin (Blood) [CBC]')."""
    out: List[Dict[str, str]] = []
    bracket_re = re.compile(r"^(.*?)\s*\[([^\]]+)\]\s*$")
    try:
        from export.bahmni_builtins_extract import _is_lab_or_imaging_panel, _OPENELIS_NOISE_CONCEPTS, _looks_like_image_attachment
    except ImportError:
        from backend.modules.interop.export.bahmni_builtins_extract import (
            _OPENELIS_NOISE_CONCEPTS,
            _is_lab_or_imaging_panel,
            _looks_like_image_attachment,
        )

    for col, raw_val in source_row.items():
        val = blank_to_empty(raw_val)
        if not val or col.startswith("_"):
            continue
        m = bracket_re.match(str(col or "").strip())
        if not m:
            continue
        concept = m.group(1).strip()
        panel = m.group(2).strip()
        if concept.casefold() in _OPENELIS_NOISE_CONCEPTS:
            continue
        if panel.casefold() in ("laboratory", "mch laboratory", "investigation sheet", "nicu investigation sheet"):
            # Dedicated IMNID form columns are already handled by primary mapping
            continue
        if not (_is_lab_or_imaging_panel(panel) or _is_lab_or_imaging_panel(concept)):
            continue
        # Take latest pipe-delimited value
        last_val = [p.strip() for p in val.split(" | ") if p.strip()][-1]
        if _looks_like_image_attachment(last_val):
            continue
        out.append({
            "date": fallback_date,
            "datetime": fallback_date,
            "panel": panel,
            "test": concept,
            "value": last_val,
            "notes": "",
        })
    return out


def _apply_maternal_lab_panel_gates(fields: Dict[str, str]) -> None:
    """Populate DHIS2 MULTI_TEXT parent panel gates & Urinalysis summary when child tests are populated."""
    panel_selected: Dict[str, List[str]] = {}
    for de_name, (gate_de, option_label) in _MATERNAL_LAB_GROUPS.items():
        if blank_to_empty(fields.get(_h(LAB_STAGE, de_name), "")):
            panel_selected.setdefault(gate_de, []).append(option_label)
    for gate_de, labels in panel_selected.items():
        gate_h = _h(LAB_STAGE, gate_de)
        existing = blank_to_empty(fields.get(gate_h, ""))
        if existing.casefold() in ("not done", "0"):
            existing = ""
        fields[gate_h] = _merge_multitext(existing, labels)

    # Urinalysis gate: Positive findings if any urine finding != Negative, else Nonrevealing
    urine_des = ("Protein", "Sugar", "Ketone", "Leucocyte esterase", "Nitrate", "Bacteria", "WBC urinalysis")
    urine_vals = [blank_to_empty(fields.get(_h(LAB_STAGE, u), "")) for u in urine_des]
    non_empty_urine = [v for v in urine_vals if v]
    if non_empty_urine and not blank_to_empty(fields.get(_h(LAB_STAGE, "Urinalysis"), "")):
        has_pos = any(v.casefold() != "negative" for v in non_empty_urine)
        fields[_h(LAB_STAGE, "Urinalysis")] = "Positive findings" if has_pos else "Nonrevealing"


def apply_maternal_laboratory_transform(
    transformed_row: Dict[str, str],
    source_row: Dict[str, str],
    repeatable_events: Dict[str, List[Dict[str, Any]]],
) -> None:
    visit_date = blank_to_empty(source_row.get("visit_date", ""))
    lab_entries = _parse_json_list(source_row.get("_bahmni_lab_results_json"))
    if not lab_entries:
        lab_entries = _collect_flattened_lab_entries_from_row(source_row, visit_date)

    # Even if no built-in lab entries exist, make sure panel gates are set if IMNID [Laboratory] form filled values
    if not lab_entries:
        _apply_maternal_lab_panel_gates(transformed_row)
        return

    by_date: "OrderedDict[str, Dict[str, str]]" = OrderedDict()
    for item in lab_entries:
        mapped = _match_maternal_lab_test(
            item.get("panel", ""),
            item.get("test", ""),
            item.get("value", ""),
            item.get("notes", ""),
        )
        if not mapped:
            continue
        de_name, norm_val = mapped
        ev_date = blank_to_empty(item.get("date", "")) or visit_date
        bucket = by_date.setdefault(ev_date, {})
        hdr = _h(LAB_STAGE, de_name)
        bucket[hdr] = norm_val

    if not by_date:
        _apply_maternal_lab_panel_gates(transformed_row)
        return

    # Merge combined latest results onto flat transformed_row (preserving explicit IMNID [Laboratory] form values,
    # while normalizing any raw non-canonical OpenELIS strings like 'Nil'/'-VE'/'O POSETIVE' matched directly)
    latest_date = list(by_date.keys())[-1]
    for ev_date, bucket in by_date.items():
        for hdr, val in bucket.items():
            cur = blank_to_empty(transformed_row.get(hdr, ""))
            if not cur:
                if hdr in transformed_row:
                    transformed_row[hdr] = val
            elif hdr in transformed_row:
                # Re-normalize raw OpenELIS terms if primary matcher copied them verbatim (e.g. 'Nil' -> 'Negative')
                de_short = hdr.split(HEADER_SEPARATOR, 1)[1] if HEADER_SEPARATOR in hdr else hdr
                if de_short in ("Protein", "Sugar", "Ketone") and cur not in ("Negative", "Trace", "+", "++", "+++"):
                    re_norm = normalize_urine_semiquant(cur)
                    if re_norm:
                        transformed_row[hdr] = re_norm
                elif de_short in ("Leucocyte esterase", "Nitrate", "Bacteria", "WBC urinalysis") and cur not in ("Negative", "Positive"):
                    re_norm = normalize_pos_neg(cur, allow_not_done=False)
                    if re_norm:
                        transformed_row[hdr] = re_norm
                elif de_short in ("VDRL", "HBsAg", "PIHCT") and cur not in ("Positive", "Negative", "Not Done"):
                    re_norm = normalize_pos_neg(cur)
                    if re_norm:
                        transformed_row[hdr] = re_norm
                elif de_short == "Blood Group and Rh" and cur not in _MATERNAL_BLOOD_GROUP_MAP.values() and cur != "Not Done":
                    re_norm = normalize_blood_group_rh(cur)
                    if re_norm:
                        transformed_row[hdr] = re_norm
    _apply_maternal_lab_panel_gates(transformed_row)
    _set_if_blank(transformed_row, _h(LAB_STAGE, "Laboratory event date"), latest_date or visit_date)

    # If multiple distinct lab dates exist, emit repeatable Laboratory events per lab date!
    if len(by_date) > 1:
        ev_list: List[Dict[str, Any]] = []
        for ev_date, bucket in by_date.items():
            ev_fields = dict(bucket)
            _apply_maternal_lab_panel_gates(ev_fields)
            if ev_date:
                ev_fields[_h(LAB_STAGE, "Laboratory event date")] = ev_date
            ev_list.append({
                "eventDate": ev_date or visit_date,
                "fields": ev_fields,
                "match_headers": [[_h(LAB_STAGE, "Laboratory event date"), ev_date or visit_date]],
            })
        repeatable_events[LAB_STAGE] = ev_list


# ==============================================================================
# 4. DUAL DELIVERY MONITORING PARTOGRAPH (IMNID Standard + WHO LCG + Hospital Tabular -> gtOzhz7eBfF)
# ==============================================================================
def _round_fhr_option(raw: Any) -> str:
    val = _parse_float(raw)
    if val is None or val < 50 or val > 240:
        return ""
    rounded = int(round(val / 10.0) * 10)
    clamped = max(80, min(200, rounded))
    return str(clamped)


def _round_cervix_cm_option(raw: Any) -> str:
    val = _parse_float(raw)
    if val is None:
        return ""
    rounded = int(round(val))
    if rounded < 4:
        return ""
    return str(min(10, rounded))


def _round_cervix_hours_option(raw: Any) -> str:
    val = _parse_float(raw)
    if val is None or val < 0:
        return ""
    return str(min(12, int(round(val))))


def _round_contraction_option(raw: Any) -> str:
    text = str(raw or "").strip()
    if not text:
        return ""
    # Handle "3/10min", "3 in 10", "4"
    val = _parse_float(text)
    if val is None or val <= 0:
        return ""
    return str(max(1, min(5, int(round(val)))))


def _normalize_amniotic_fluid_dmp(raw: Any) -> str:
    text = str(raw or "").strip().lower().rstrip(".")
    if not text:
        return ""
    if text in ("i", "intact") or "intact" in text:
        return "I"
    if text in ("c", "clear") or "clear" in text:
        return "C"
    if text in ("m", "meconium", "msl") or "meconium" in text:
        return "M"
    if text in ("b", "blood", "bloody") or "blood" in text:
        return "B"
    if text in ("a", "absent", "dry") or "absent" in text:
        return "A"
    return ""


def _normalize_moulding_dmp(raw: Any) -> str:
    text = str(raw or "").strip().lower().rstrip(".")
    if not text:
        return ""
    if text in ("0", "none", "absent", "grade 0", "lcg grade 0"):
        return "0"
    if text in ("+3", "3+", "+++", "3", "grade 3", "grade 3+", "lcg grade 3+"):
        return "+3"
    if text in ("+2", "2+", "++", "2", "grade 2", "grade 2+", "lcg grade 2+"):
        return "+2"
    if text in ("+1", "1+", "+", "1", "grade 1", "grade 1+", "lcg grade 1+"):
        return "+1"
    return ""


def _normalize_urine_protein_dmp(raw: Any) -> str:
    text = str(raw or "").strip().lower().rstrip(".")
    if not text:
        return ""
    if any(k in text for k in ("neg", "nil", "absent", "normal", "none")) or text in ("0", "-"):
        return "Negative"
    if "trace" in text:
        return "Trace"
    if "4+" in text or "+4" in text or "++++" in text:
        return "4+"
    if "3+" in text or "+3" in text or "+++" in text:
        return "3+"
    if "2+" in text or "+2" in text or "++" in text:
        return "2+"
    if "1+" in text or "+1" in text or "+" in text or "pos" in text:
        return "1+"
    return ""


def _normalize_ruptured_membranes_dmp(raw: Any) -> str:
    text = str(raw or "").strip().lower().rstrip(".")
    if not text:
        return ""
    if text in ("no", "0", "false", "intact", "membranes intact", "lcg membranes intact"):
        return "No"
    if (
        text in ("yes", "1", "true", "ruptured", "spontaneous", "arm", "artificial", "srom", "arom")
        or "ruptur" in text
        or "spontaneous" in text
        or re.match(r"^\d{4}-\d{2}-\d{2}", text)
    ):
        return "Yes"
    return ""


def _map_partograph_entry_fields(
    entry: Dict[str, Any],
    base_dt: Optional[datetime],
    fallback_date: str,
) -> Tuple[str, Dict[str, str]]:
    fields = entry.get("fields") or {}
    if not isinstance(fields, dict):
        return fallback_date, {}

    ev_dt_str = str(entry.get("datetime") or entry.get("date") or "").strip()
    ev_dt = _parse_iso_dt(ev_dt_str)
    ev_date = (ev_dt_str[:10] if len(ev_dt_str) >= 10 and re.match(r"^\d{4}-\d{2}-\d{2}", ev_dt_str) else "") or fallback_date

    # Calculate elapsed hours/minutes from admission / active labour start if available
    elapsed_hours: Optional[int] = None
    elapsed_mins: Optional[int] = None
    if base_dt is not None and ev_dt is not None and ev_dt >= base_dt:
        diff_sec = (ev_dt - base_dt).total_seconds()
        elapsed_mins = int(round(diff_sec / 60.0))
        elapsed_hours = int(round(diff_sec / 3600.0))

    mapped: Dict[str, str] = {}
    explicit_hours_in_active: Optional[int] = None
    ruptured_dt: Optional[datetime] = None
    adm_dt_str = ""

    for raw_k, raw_v in fields.items():
        val = blank_to_empty(raw_v)
        if not val:
            continue
        kl = normalize_label(raw_k)

        # Admission / Active labour onset datetime
        if kl in ("date of admission dmp", "admission date") or "lcg active labour diagnosis" in kl or "lcg labour onset" in kl:
            if not adm_dt_str:
                adm_dt_str = val
            dt_obj = _parse_iso_dt(val)
            if dt_obj:
                mapped.setdefault(_h(PARTO_STAGE, "Date of admission DMP"), dt_obj.strftime("%Y-%m-%d"))
                if "T" in val or " " in val:
                    mapped.setdefault(_h(PARTO_STAGE, "Time of Admission DMP"), dt_obj.strftime("%H:%M"))
            continue
        if kl in ("time of admission dmp", "admission time"):
            m_t = re.search(r"(\d{2}:\d{2})", val)
            if m_t:
                mapped[_h(PARTO_STAGE, "Time of Admission DMP")] = m_t.group(1)
            continue

        # Ruptured membranes & hours
        if "ruptured membrane" in kl or "membrane rupture" in kl:
            rm = _normalize_ruptured_membranes_dmp(val)
            if rm:
                mapped[_h(PARTO_STAGE, "Ruptured Membranes DMP")] = rm
            rdt = _parse_iso_dt(val)
            if rdt:
                ruptured_dt = rdt
            continue
        if kl in ("hours dmp", "hours since rupture", "duration of rupture"):
            num = _parse_float(val)
            if num is not None and num >= 0:
                mapped[_h(PARTO_STAGE, "Hours DMP")] = str(int(round(num)))
            continue

        # LCG Hours in active first stage
        if "hours in active" in kl:
            num = _parse_float(val)
            if num is not None and num >= 0:
                explicit_hours_in_active = int(round(num))
            continue

        # Fetal Heart Rate
        if any(tok in kl for tok in ("fetal heart rate", "fetal heart beat", "foetal heart", "fhr baseline", "fhr", "fhb")) and "after" not in kl and "minute" not in kl and "deceleration" not in kl:
            fhr = _round_fhr_option(val)
            if fhr:
                mapped[_h(PARTO_STAGE, "Fetal Heart Rate DMP")] = fhr
            continue
        if "after how many minutes" in kl and ("fetal" in kl or "featl" in kl or "fhr" in kl):
            num = _parse_float(val)
            if num is not None and num >= 0:
                mapped[_h(PARTO_STAGE, "After How many minutes Featl Heart Rate Measured")] = str(int(round(num)))
            continue

        # Amniotic fluid
        if ("amniotic fluid" in kl or "liquor" in kl) and "after" not in kl and "hour" not in kl:
            af = _normalize_amniotic_fluid_dmp(val)
            if af:
                mapped[_h(PARTO_STAGE, "Amniotic fluid DMP")] = af
            continue
        if "after how many hours" in kl and "amniotic" in kl:
            num = _parse_float(val)
            if num is not None and num >= 0:
                mapped[_h(PARTO_STAGE, "After how many Hours Amniotic fluid measured DMP")] = str(int(round(num)))
            continue

        # Moulding
        if ("moulding" in kl or "molding" in kl) and "after" not in kl and "hour" not in kl:
            mld = _normalize_moulding_dmp(val)
            if mld:
                mapped[_h(PARTO_STAGE, "Moulding DMP")] = mld
            continue
        if "after how many hours" in kl and ("moulding" in kl or "molding" in kl):
            num = _parse_float(val)
            if num is not None and num >= 0:
                mapped[_h(PARTO_STAGE, "After how many Hours Moulding measured DMP")] = str(int(round(num)))
            continue

        # Cervix dilatation & hours
        if ("cervix cm" in kl or "cervical dilatation" in kl or "cervical dilation" in kl or "cervix dilatation" in kl or "cervix dilation" in kl) and "hour" not in kl:
            cx = _round_cervix_cm_option(val)
            if cx:
                mapped[_h(PARTO_STAGE, "Cervix cm DMP")] = cx
            continue
        if "cervix hours" in kl:
            ch = _round_cervix_hours_option(val)
            if ch:
                mapped[_h(PARTO_STAGE, "Cervix hours DMP")] = ch
            continue

        # Contraction
        if "contraction" in kl and "after" not in kl and "hour" not in kl and "duration" not in kl:
            ct = _round_contraction_option(val)
            if ct:
                mapped[_h(PARTO_STAGE, "Contraction DMP")] = ct
            continue
        if "after how many hours" in kl and "contraction" in kl:
            num = _parse_float(val)
            if num is not None and num >= 0:
                mapped[_h(PARTO_STAGE, "After how many hours contraction measured")] = str(int(round(num)))
            continue

        # Maternal Pulse
        if ("maternal pulse" in kl or kl in ("pulse", "pulse rate", "lcg pulse", "heart rate")) and "after" not in kl and "hour" not in kl and "fetal" not in kl:
            num = _parse_float(val)
            if num is not None and 20 <= num <= 250:
                mapped[_h(PARTO_STAGE, "Maternal Pulse DMP")] = str(int(round(num)))
            continue
        if "after how many hours" in kl and "pulse" in kl:
            num = _parse_float(val)
            if num is not None and num >= 0:
                mapped[_h(PARTO_STAGE, "After how many hours Maternal pulse measured DMP")] = str(int(round(num)))
            continue

        # Blood Pressure Systolic & Diastolic
        if ("systolic" in kl or kl == "sbp") and "after" not in kl:
            num = _parse_float(val)
            if num is not None and 40 <= num <= 300:
                mapped[_h(PARTO_STAGE, "Blood pressure Systolic DMP")] = str(int(round(num)))
            continue
        if ("diastolic" in kl or kl == "dbp") and "after" not in kl:
            num = _parse_float(val)
            if num is not None and 20 <= num <= 200:
                mapped[_h(PARTO_STAGE, "Blood pressure diastolic DMP")] = str(int(round(num)))
            continue
        if kl in ("bp", "blood pressure") and "/" in val:
            parts = val.split("/", 1)
            s_v, d_v = _parse_float(parts[0]), _parse_float(parts[1])
            if s_v is not None and 40 <= s_v <= 300:
                mapped[_h(PARTO_STAGE, "Blood pressure Systolic DMP")] = str(int(round(s_v)))
            if d_v is not None and 20 <= d_v <= 200:
                mapped[_h(PARTO_STAGE, "Blood pressure diastolic DMP")] = str(int(round(d_v)))
            continue
        if "after how many hours" in kl and ("bp" in kl or "blood pressure" in kl):
            num = _parse_float(val)
            if num is not None and num >= 0:
                mapped[_h(PARTO_STAGE, "After how many hours BP measured DMP")] = str(int(round(num)))
            continue

        # Urine Protein
        if ("protein in urine" in kl or "urine protein" in kl or "urine albumin" in kl) and "after" not in kl and "hour" not in kl:
            up = _normalize_urine_protein_dmp(val)
            if up:
                mapped[_h(PARTO_STAGE, "Protein in Urine DMP")] = up
            continue
        if "after how many hours" in kl and ("u a" in kl or "u/a" in raw_k.lower() or "urine" in kl):
            num = _parse_float(val)
            if num is not None and num >= 0:
                mapped[_h(PARTO_STAGE, "After how many hours U/A measured DMP")] = str(int(round(num)))
            continue

        # Temperature
        if ("temperature" in kl or kl == "temp") and "after" not in kl and "hour" not in kl:
            num = _parse_float(val)
            if num is not None and 30.0 <= num <= 44.0:
                mapped[_h(PARTO_STAGE, "Temperature (°C) DMP")] = f"{num:.1f}" if num % 1 else str(int(num))
            continue
        if "after how many hours" in kl and "temperature" in kl:
            num = _parse_float(val)
            if num is not None and num >= 0:
                mapped[_h(PARTO_STAGE, "After how many hours temperature measured DMP")] = str(int(round(num)))
            continue

    # Derive elapsed offsets from LCG hours / timestamps when not explicitly recorded
    eff_hours = explicit_hours_in_active if explicit_hours_in_active is not None else elapsed_hours
    eff_mins = elapsed_mins if elapsed_mins is not None else (eff_hours * 60 if eff_hours is not None else None)

    if ruptured_dt is not None and ev_dt is not None and ev_dt >= ruptured_dt:
        mapped.setdefault(_h(PARTO_STAGE, "Hours DMP"), str(int(round((ev_dt - ruptured_dt).total_seconds() / 3600.0))))

    if eff_mins is not None and _h(PARTO_STAGE, "Fetal Heart Rate DMP") in mapped:
        mapped.setdefault(_h(PARTO_STAGE, "After How many minutes Featl Heart Rate Measured"), str(max(0, eff_mins)))
    if eff_hours is not None:
        if _h(PARTO_STAGE, "Cervix cm DMP") in mapped:
            mapped.setdefault(_h(PARTO_STAGE, "Cervix hours DMP"), str(min(12, max(0, eff_hours))))
        if _h(PARTO_STAGE, "Amniotic fluid DMP") in mapped:
            mapped.setdefault(_h(PARTO_STAGE, "After how many Hours Amniotic fluid measured DMP"), str(max(0, eff_hours)))
        if _h(PARTO_STAGE, "Moulding DMP") in mapped:
            mapped.setdefault(_h(PARTO_STAGE, "After how many Hours Moulding measured DMP"), str(max(0, eff_hours)))
        if _h(PARTO_STAGE, "Contraction DMP") in mapped:
            mapped.setdefault(_h(PARTO_STAGE, "After how many hours contraction measured"), str(max(0, eff_hours)))
        if _h(PARTO_STAGE, "Maternal Pulse DMP") in mapped:
            mapped.setdefault(_h(PARTO_STAGE, "After how many hours Maternal pulse measured DMP"), str(max(0, eff_hours)))
        if _h(PARTO_STAGE, "Blood pressure Systolic DMP") in mapped or _h(PARTO_STAGE, "Blood pressure diastolic DMP") in mapped:
            mapped.setdefault(_h(PARTO_STAGE, "After how many hours BP measured DMP"), str(max(0, eff_hours)))
        if _h(PARTO_STAGE, "Protein in Urine DMP") in mapped:
            mapped.setdefault(_h(PARTO_STAGE, "After how many hours U/A measured DMP"), str(max(0, eff_hours)))
        if _h(PARTO_STAGE, "Temperature (°C) DMP") in mapped:
            mapped.setdefault(_h(PARTO_STAGE, "After how many hours temperature measured DMP"), str(max(0, eff_hours)))

    if mapped:
        mapped.setdefault(_h(PARTO_STAGE, "Delivery Monitoring Partograph event date"), ev_date)

    return ev_date, mapped


def _collect_flattened_partograph_fallback(source_row: Dict[str, str], fallback_date: str) -> List[Dict[str, Any]]:
    """Fallback for CSV-only transforms (no _bahmni_partograph_entries_json) covering split DMP, LCG, & hospital tabular forms."""
    bracket_re = re.compile(r"^(.*?)\s*\[([^\]]+)\]\s*$")
    try:
        from export.bahmni_builtins_extract import _classify_partograph_source
    except ImportError:
        from backend.modules.interop.export.bahmni_builtins_extract import _classify_partograph_source

    by_kind: Dict[str, Dict[str, str]] = {}
    by_form: Dict[str, Dict[str, str]] = {}
    for col, raw_val in source_row.items():
        val = blank_to_empty(raw_val)
        if not val or col.startswith("_"):
            continue
        m = bracket_re.match(str(col or "").strip())
        if not m:
            continue
        concept = m.group(1).strip()
        form_label = m.group(2).strip()
        by_form.setdefault(form_label, {})[concept] = val

    for form_label, fdict in by_form.items():
        kind = _classify_partograph_source(form_label, fdict)
        if not kind:
            continue
        target = by_kind.setdefault(kind, {})
        for k, v in fdict.items():
            # For pipe-separated multi-readings in CSV fallback, split later if lengths align, else take last
            if k not in target:
                target[k] = v

    if not by_kind:
        return []

    # Priority: IMNID Standard Partograph > IMNID WHO LCG > Hospital Tabular Partograph
    chosen_kind = (
        "imnid_partograph"
        if "imnid_partograph" in by_kind
        else ("imnid_lcg" if "imnid_lcg" in by_kind else "hospital_tabular")
    )
    raw_fields = by_kind[chosen_kind]

    # Expand aligned pipe-delimited multi-observations (e.g. Sabian chart: 2 Date & Time + 2 FHR readings!)
    split_lists = {k: [p.strip() for p in v.split(" | ") if p.strip()] for k, v in raw_fields.items()}
    max_len = max((len(vals) for vals in split_lists.values()), default=0)
    if max_len <= 1:
        single = {k: vals[0] for k, vals in split_lists.items() if vals}
        dt_val = single.get("Date & Time") or single.get("LCG Time of observation") or fallback_date
        return [{"source_kind": chosen_kind, "form": chosen_kind, "date": fallback_date, "datetime": dt_val, "fields": single}]

    entries: List[Dict[str, Any]] = []
    for idx in range(max_len):
        snap: Dict[str, str] = {}
        for k, vals in split_lists.items():
            if len(vals) == 1:
                snap[k] = vals[0]
            elif idx < len(vals):
                snap[k] = vals[idx]
        dt_val = snap.get("Date & Time") or snap.get("LCG Time of observation") or fallback_date
        entries.append({"source_kind": chosen_kind, "form": chosen_kind, "date": fallback_date, "datetime": dt_val, "fields": snap})
    return entries


def apply_maternal_partograph_transform(
    transformed_row: Dict[str, str],
    source_row: Dict[str, str],
    repeatable_events: Dict[str, List[Dict[str, Any]]],
) -> None:
    visit_date = blank_to_empty(source_row.get("visit_date", ""))
    raw_entries = _parse_json_list(source_row.get("_bahmni_partograph_entries_json"))
    if not raw_entries:
        raw_entries = _collect_flattened_partograph_fallback(source_row, visit_date)
    if not raw_entries:
        return

    # Select best available partograph source per patient without losing hospital or IMNID data:
    # Priority: IMNID Standard Partograph > IMNID WHO LCG > Hospital Tabular Partograph
    by_kind: Dict[str, List[Dict[str, Any]]] = {}
    for e in raw_entries:
        by_kind.setdefault(str(e.get("source_kind") or "hospital_tabular"), []).append(e)

    if by_kind.get("imnid_partograph"):
        chosen = by_kind["imnid_partograph"]
    elif by_kind.get("imnid_lcg"):
        chosen = by_kind["imnid_lcg"]
    else:
        chosen = by_kind.get("hospital_tabular", [])

    if not chosen:
        return

    # Determine baseline admission/start datetime across chosen entries for elapsed hour/minute computation
    base_dt: Optional[datetime] = None
    for e in chosen:
        f = e.get("fields") or {}
        for cand_k in ("Date of admission DMP", "LCG Active labour diagnosis", "LCG Labour onset"):
            if f.get(cand_k):
                dt_obj = _parse_iso_dt(f[cand_k])
                if dt_obj and (base_dt is None or dt_obj < base_dt):
                    base_dt = dt_obj
        if base_dt is None:
            dt_obj = _parse_iso_dt(e.get("datetime") or e.get("date"))
            if dt_obj:
                base_dt = dt_obj

    built_events: List[Dict[str, Any]] = []
    for idx, entry in enumerate(chosen):
        ev_date, mapped = _map_partograph_entry_fields(entry, base_dt, visit_date)
        # Skip events that only contain the event date with zero clinical partograph readings
        clinical_keys = [
            k for k in mapped
            if k != _h(PARTO_STAGE, "Delivery Monitoring Partograph event date")
        ]
        if not clinical_keys:
            continue

        # Discriminating match keys so multiple hourly rows on the same calendar day stay distinct & idempotent
        match_headers: List[List[str]] = []
        for mk in (
            "After How many minutes Featl Heart Rate Measured",
            "Cervix hours DMP",
            "After how many hours BP measured DMP",
            "Fetal Heart Rate DMP",
            "Cervix cm DMP",
            "Blood pressure Systolic DMP",
            "Maternal Pulse DMP",
        ):
            mh = _h(PARTO_STAGE, mk)
            if mapped.get(mh):
                match_headers.append([mh, mapped[mh]])
                if len(match_headers) >= 2:
                    break

        built_events.append({
            "eventDate": ev_date or visit_date,
            "fields": mapped,
            "match_headers": match_headers,
            "seq": idx,
        })

    if not built_events:
        return

    # Populate flat CSV columns from latest entry (never overwriting explicit IMNID form values already mapped!)
    latest_fields = built_events[-1]["fields"]
    for col, val in latest_fields.items():
        _set_if_blank(transformed_row, col, val)

    # Emit repeatable events when multiple partograph observations exist (e.g. hourly tabular / LCG rows)
    # OR when primary mapping left the stage empty (hospital tabular / LCG / split DMP)
    has_primary_partograph = any(
        blank_to_empty(transformed_row.get(k, ""))
        and k not in latest_fields
        for k in transformed_row
        if k.startswith(f"{PARTO_STAGE}{HEADER_SEPARATOR}")
    )
    if len(built_events) > 1 or not has_primary_partograph:
        repeatable_events[PARTO_STAGE] = built_events
