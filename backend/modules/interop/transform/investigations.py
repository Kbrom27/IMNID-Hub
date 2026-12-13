from __future__ import annotations

import json
import re
from collections import OrderedDict
from typing import Any, Dict, List, Optional, Tuple

try:
    from config import HEADER_SEPARATOR
except ImportError:
    from backend.modules.interop.config import HEADER_SEPARATOR

try:
    from utils import blank_to_empty, deduplicate, normalize_label
except ImportError:
    from backend.modules.interop.utils import blank_to_empty, deduplicate, normalize_label

INVESTIGATION_STAGE = "Investigation sheet"

CBC_GROUP = "CBC n"
RENAL_GROUP = "Renal function n"
ELECTROLYTE_GROUP = "Serum electrolyte"
LIVER_GROUP = "Liver function n"


def _header(data_element_name: str) -> str:
    return f"{INVESTIGATION_STAGE}{HEADER_SEPARATOR}{data_element_name}"


NEONATAL_INVESTIGATION_HEADERS = [
    _header(name)
    for name in (
        "Date and Time inv n",
        "RBS inv n",
        "CBC n",
        "WBC inv n",
        "Hg inv n",
        "HCT inv n",
        "PLT inv n",
        "ANC inv n",
        "ESR inv n",
        "CRP inv n",
        "Renal function n",
        "BUN inv n",
        "CR inv n",
        "Serum electrolyte",
        "K inv n",
        "Na inv n",
        "Ca inv n",
        "Cl inv n",
        "P inv n",
        "Liver function n",
        "ALP inv n",
        "Direct Bilirubin inv n",
        "Indirect Bilirubin inv n",
        "Total Bilirubin inv n",
        "ALT n",
        "AST n",
        "Blood culture inv n",
        "Cranial u/s inv n",
        "Abdominal u/s inv n",
        "CXR inv n",
        "Echo inv n",
        "other inv n",
    )
]

GROUPED_LAB_TESTS: Dict[str, tuple[str, str]] = {
    "WBC inv n": (CBC_GROUP, "1"),
    "Hg inv n": (CBC_GROUP, "2"),
    "HCT inv n": (CBC_GROUP, "3"),
    "PLT inv n": (CBC_GROUP, "4"),
    "ANC inv n": (CBC_GROUP, "5"),
    "BUN inv n": (RENAL_GROUP, "1"),
    "CR inv n": (RENAL_GROUP, "2"),
    "K inv n": (ELECTROLYTE_GROUP, "1"),
    "Na inv n": (ELECTROLYTE_GROUP, "2"),
    "Ca inv n": (ELECTROLYTE_GROUP, "3"),
    "Cl inv n": (ELECTROLYTE_GROUP, "4"),
    "P inv n": (ELECTROLYTE_GROUP, "5"),
    "ALP inv n": (LIVER_GROUP, "1"),
    "Direct Bilirubin inv n": (LIVER_GROUP, "2"),
    "Indirect Bilirubin inv n": (LIVER_GROUP, "3"),
    "Total Bilirubin inv n": (LIVER_GROUP, "4"),
    "ALT n": (LIVER_GROUP, "5"),
    "AST n": (LIVER_GROUP, "6"),
}

# DHIS2 NCF Investigation sheet DEs whose valueType is INTEGER_ZERO_OR_POSITIVE
_INTEGER_LAB_TESTS = frozenset({
    "RBS inv n",
    "PLT inv n",
    "ESR inv n",
    "CRP inv n",
    "BUN inv n",
    "Na inv n",
    "ALP inv n",
    "Direct Bilirubin inv n",
    "Indirect Bilirubin inv n",
    "Total Bilirubin inv n",
})

LAB_TEST_SYNONYMS: Dict[str, List[str]] = {
    "WBC inv n": [
        "wbc",
        "white blood cell",
        "white blood cells",
        "white blood count",
        "total leucocyte count",
        "total leukocyte count",
        "leukocyte count",
        "leucocyte count",
        "leukocyte",
        "leukocytes",
        "leucocyte",
        "leucocytes",
    ],
    "Hg inv n": [
        "hg",
        "hb",
        "hgb",
        "haemoglobin",
        "hemoglobin",
        "haemoglobin blood",
        "hemoglobin blood",
        "haemoglobin concentration",
    ],
    "HCT inv n": [
        "hct",
        "haematocrit",
        "hematocrit",
        "pcv",
        "pcv haematocrit",
        "packed cell volume",
    ],
    "PLT inv n": ["plt", "platelet", "platelets", "platelet count"],
    "ANC inv n": ["anc", "absolute neutrophil count", "granulocyte count"],
    "BUN inv n": ["bun", "blood urea nitrogen", "urea"],
    "CR inv n": ["cr", "creatinine", "serum creatinine"],
    "K inv n": ["k", "potassium", "serum potassium"],
    "Na inv n": ["na", "sodium", "serum sodium"],
    "Ca inv n": ["ca", "calcium", "serum calcium"],
    "Cl inv n": ["cl", "chloride", "serum chloride"],
    "P inv n": ["p", "phosphorus", "phosphate", "serum phosphorus"],
    "ALP inv n": ["alp", "alkaline phosphatase", "alkaline phosphotase", "alkaline phosphate"],
    "Direct Bilirubin inv n": ["direct bilirubin", "bilirubin direct", "conjugated bilirubin"],
    "Indirect Bilirubin inv n": ["indirect bilirubin", "bilirubin indirect", "unconjugated bilirubin"],
    "Total Bilirubin inv n": ["total bilirubin", "serum bilirubin", "bilirubin total"],
    "ALT n": ["alt", "sgpt alt", "alanine aminotransferase", "alanine transaminase", "sgpt"],
    "AST n": ["ast", "sgot ast", "aspartate aminotransferase", "aspartate transaminase", "sgot"],
}

LAB_PANEL_SYNONYMS: Dict[str, List[str]] = {
    CBC_GROUP: ["complete blood count", "cbc", "full blood count", "fbc", "hemogram", "haemogram"],
}

TEXT_LAB_TESTS: Dict[str, List[str]] = {
    "Blood culture inv n": ["blood culture"],
    "Cranial u/s inv n": [
        "cranial ultrasound",
        "cranial us",
        "cranial u s",
        "cranial usg",
        "cranial ultrasonography",
        "transfontanelle ultrasound",
        "transfontanelle us",
        "head ultrasound",
    ],
    "Abdominal u/s inv n": [
        "abdominal ultrasound",
        "abdominal us",
        "abdominal u s",
        "abdominal usg",
        "abdominal ultrasonography",
        "usg abdomen",
    ],
    "CXR inv n": [
        "cxr",
        "chest x ray",
        "chest x-ray",
        "chest xray",
        "chest radiograph",
        "chest 1 view",
        "chest 2 view",
    ],
    "Echo inv n": ["echo", "echocardiography", "echocardiogram"],
}

STANDALONE_LAB_TESTS: Dict[str, List[str]] = {
    "RBS inv n": ["rbs", "fbs rbs", "random blood sugar", "random blood glucose", "blood sugar random", "blood glucose"],
    "ESR inv n": ["esr", "erythrocyte sedimentation rate"],
    "CRP inv n": ["crp", "c reactive protein", "c-reactive protein"],
}

_ALL_SYNONYMS: Dict[str, List[str]] = {
    **LAB_TEST_SYNONYMS,
    **TEXT_LAB_TESTS,
    **STANDALONE_LAB_TESTS,
}

_PANEL_LOOKUP: Dict[str, str] = {}
for _group_name, _synonyms in LAB_PANEL_SYNONYMS.items():
    for _synonym in _synonyms:
        _PANEL_LOOKUP[normalize_label(_synonym)] = _group_name

_NUMERIC_LAB_TESTS = frozenset(GROUPED_LAB_TESTS) | frozenset(STANDALONE_LAB_TESTS)
_NUMBER_PATTERN = re.compile(r"[-+]?(?:\d+(?:\.\d+)?|\.\d+)")
_BOOLEAN_PATTERN = re.compile(r"^(true|false|yes|no|t|f|y|n|1|0)$", re.IGNORECASE)

_CULTURE_ORGANISM_PATTERNS: Tuple[Tuple[re.Pattern, str], ...] = (
    (re.compile(r"\b(staph(?:ylococcus)?\s*aureus|s\.?\s*aureus|mrsa)\b", re.I), "Staphylococcus aureus"),
    (re.compile(r"\b(klebsiella)\b", re.I), "Klebsiella spp."),
    (re.compile(r"\b(pseudomonas)\b", re.I), "Pseudomonas spp."),
    (re.compile(r"\b(escherichia\s*coli|e\.?\s*coli)\b", re.I), "Escherichia coli"),
    (re.compile(r"\b(acinetobacter)\b", re.I), "Acinetobacter spp."),
    (re.compile(r"\b(enterobacter)\b", re.I), "Enterobacter spp."),
    (re.compile(r"\b(group\s*b\s*strep|streptococcus\s*agalactiae|gbs)\b", re.I), "Group B Streptococcus"),
    (re.compile(r"\b(streptococcus\s*pneumoniae|s\.?\s*pneumoniae|pneumococc)\b", re.I), "Streptococcus pneumoniae"),
    (re.compile(r"\b(candida)\b", re.I), "Candida spp."),
    (re.compile(r"\b(coagulase\s*negative\s*staph|cons|staph(?:ylococcus)?\s*epidermidis)\b", re.I), "Coagulase Negative Staphylococcus"),
)

_AST_ANTIBIOTIC_HEADERS: Tuple[Tuple[re.Pattern, str, str], ...] = (
    (re.compile(r"\bbenzathine\s*penicillin\b", re.I), "Benzathine Penicillin?", "Benzathine Penicillin CSF?"),
    (re.compile(r"\bcrystalline\s*penicillin\b", re.I), "Crystalline Penicillin?", "Crystalline Penicillin CSF?"),
    (re.compile(r"\bgentam[iy]cin\b", re.I), "Gentamicin?", "Gentamicin CSF?"),
    (re.compile(r"\bamikacin\b", re.I), "Amikacin?", "Amikacin CSF?"),
    (re.compile(r"\bceftriaxone\b", re.I), "Ceftriaxone?", "Ceftriaxone CSF?"),
    (re.compile(r"\bceftazidime\b", re.I), "Ceftazidime?", "Ceftazidime CSF?"),
    (re.compile(r"\bcefotaxime\b", re.I), "Cefotaxime?", "Cefotaxime CSF?"),
    (re.compile(r"\bpipera(?:zine|cillin)\b", re.I), "Piperazine?", "Piperazine CSF?"),
    (re.compile(r"\bmetronidazole\b", re.I), "Metronidazole?", "Metronidazole CSF?"),
    (re.compile(r"\bvancomycin\b", re.I), "Vancomycin?", "Vancomycin CSF?"),
    (re.compile(r"\bclindamycin\b", re.I), "Clindamycin?", "Clindamycin CSF?"),
    (re.compile(r"\bampicillin\b", re.I), "Ampicillin?", "Ampicillin CSF?"),
    (re.compile(r"\bamox[iy]cillin\b", re.I), "Amoxycillin?", "Amoxycillin CSF?"),
    (re.compile(r"\bflucloxacillin\b", re.I), "Flucloxacillin?", "Flucloxacillin CSF?"),
    (re.compile(r"\bmeropenem\b", re.I), "Meropenem?", "Meropenem CSF?"),
    (re.compile(r"\blevofloxacin\b", re.I), "Levofloxacin?", "Levofloxacin CSF?"),
)


def parse_lab_entries(raw_value: Optional[str]) -> List[str]:
    entries: List[str] = []
    for part in str(raw_value or "").split(" | "):
        entry = str(part or "").strip()
        if not entry:
            continue
        cleaned_tokens = [
            token
            for token in entry.split()
            if not re.match(r"^(instructions|comment):", token, re.IGNORECASE)
        ]
        cleaned = " ".join(cleaned_tokens).strip()
        if cleaned:
            entries.append(cleaned)
    return entries


def parse_raw_lab_entries(raw_value: Optional[str]) -> List[str]:
    return [part.strip() for part in str(raw_value or "").split(" | ") if part.strip()]


def _is_number(value: object) -> bool:
    return bool(re.fullmatch(r"[-+]?(?:\d+(?:\.\d+)?|\.\d+)", str(value or "").strip()))


def _format_numeric_for_test(test_name: str, raw_num: str) -> str:
    if not raw_num or not _is_number(raw_num):
        return ""
    if test_name in _INTEGER_LAB_TESTS:
        try:
            rounded = int(round(float(raw_num)))
            if rounded < 0:
                return ""
            return str(rounded)
        except ValueError:
            return ""
    return raw_num


def _best_matching_test(entry: str, *, panel: str = "") -> str:
    # Avoid misclassifying urinalysis WBC/sugar/protein as blood CBC/RBS
    panel_low = str(panel or "").casefold()
    entry_low = str(entry or "").casefold()
    if any(u in f"{panel_low} {entry_low}" for u in ("urine", "urinalysis", "dipstick")):
        return ""

    combined = f"{entry} {panel}".strip() if panel else entry
    entry_tokens = set(normalize_label(entry).split())
    combined_tokens = set(normalize_label(combined).split())
    if not entry_tokens:
        return ""
    best_test = ""
    best_length = 0
    for test_name, synonyms in _ALL_SYNONYMS.items():
        for synonym in synonyms:
            synonym_tokens = set(normalize_label(synonym).split())
            if not synonym_tokens:
                continue
            # Single-letter symbols (K, P) must match the test name directly (not panel noise)
            target_toks = entry_tokens if (len(synonym_tokens) == 1 and len(next(iter(synonym_tokens))) <= 2) else combined_tokens
            if not synonym_tokens.issubset(target_toks):
                continue
            length = sum(len(token) for token in synonym_tokens)
            if length > best_length:
                best_test = test_name
                best_length = length
    return best_test


def _extract_numeric_value(entry: str) -> str:
    match = _NUMBER_PATTERN.search(entry)
    return match.group(0) if match else ""


def _ensure_valid_numeric_values(transformed_row: Dict[str, str]) -> None:
    for test_name in _NUMERIC_LAB_TESTS:
        header = _header(test_name)
        if header not in transformed_row:
            continue
        current = str(transformed_row.get(header, "") or "").strip()
        if current and not _is_number(current):
            transformed_row[header] = ""


def _clear_boolean_text_values(transformed_row: Dict[str, str]) -> None:
    for test_name in TEXT_LAB_TESTS:
        header = _header(test_name)
        if header not in transformed_row:
            continue
        current = str(transformed_row.get(header, "") or "").strip()
        if current and _BOOLEAN_PATTERN.fullmatch(current):
            transformed_row[header] = ""


def _normalize_ast_result(raw_val: str) -> str:
    low = str(raw_val or "").strip().lower()
    if not low:
        return ""
    if low in ("s", "sens", "sensitive", "susceptible"):
        return "Sensitive"
    if low in ("r", "res", "resistant"):
        return "Resistant"
    if low in ("i", "int", "intermediate"):
        return "Intermediate"
    if "not done" in low:
        return "Not Done"
    return ""


def _apply_microbiology_entry(
    target: Dict[str, str],
    panel: str,
    test: str,
    value: str,
    ev_date: str,
) -> bool:
    """Map Bahmni/OpenELIS Blood Culture & CSF Culture + AST results into NCF Investigation Sheet DEs."""
    combined = f"{panel} {test}".casefold()
    is_blood_culture = "blood culture" in combined or "blood c/s" in combined
    is_csf_culture = "csf" in combined and any(k in combined for k in ("culture", "c/s", "sensitivity", "susceptibility", "meningitis"))
    if not is_blood_culture and not is_csf_culture:
        return False

    val_str = str(value or "").strip()
    if not val_str:
        return False
    val_low = val_str.casefold()

    def _set_if_present(de_name: str, val: str) -> None:
        hdr = _header(de_name)
        if hdr in target and not blank_to_empty(target.get(hdr, "")) and val:
            target[hdr] = val

    # Check if this entry is an Antibiotic Susceptibility Testing (AST) row
    ast_res = _normalize_ast_result(val_str)
    if ast_res:
        for pat, blood_de, csf_de in _AST_ANTIBIOTIC_HEADERS:
            if pat.search(test):
                _set_if_present(csf_de if is_csf_culture else blood_de, ast_res)
                if is_csf_culture:
                    _set_if_present("If culture positive - is antibiotic susceptibility testing done CSF", "Yes")
                else:
                    _set_if_present("If culture positive - is antibiotic susceptibility testing done", "Yes")
                return True

    # Culture outcome & organism
    is_neg = bool(re.search(r"\b(no\s*growth|negative|sterile|ng|nil)\b", val_low))
    if is_blood_culture:
        _set_if_present("Blood culture inv n", val_str)
        if ev_date:
            _set_if_present("Date blood culture result received", ev_date)
        if is_neg:
            _set_if_present("Blood culture for suspected sepsis", "Done - Culture Negative")
        else:
            _set_if_present("Blood culture for suspected sepsis", "Done - Culture Positive")
            matched_org = ""
            for pat, org_label in _CULTURE_ORGANISM_PATTERNS:
                if pat.search(val_str):
                    matched_org = org_label
                    break
            if matched_org:
                _set_if_present("Culture Positive Organism (Blood)", matched_org)
                _set_if_present("If full name available - full species/genus of microorganism:", val_str)
            else:
                _set_if_present("Culture Positive Organism (Blood)", "Other")
                _set_if_present("If other - full species/genus of microorganism:", val_str)
        return True

    if is_csf_culture:
        if ev_date:
            _set_if_present("Date CSF culture result received", ev_date)
        if is_neg:
            _set_if_present("CSF culture for suspected meningitis", "Done - Culture Negative")
        else:
            _set_if_present("CSF culture for suspected meningitis", "Done - Culture Positive")
            matched_org = ""
            for pat, org_label in _CULTURE_ORGANISM_PATTERNS:
                if pat.search(val_str):
                    matched_org = org_label
                    break
            if matched_org:
                _set_if_present("Culture Positive Organism (CSF)", matched_org)
                _set_if_present("If full name available - full species/genus of microorganism CSF:", val_str)
            else:
                _set_if_present("Culture Positive Organism (CSF)", "Other")
                _set_if_present("If other - full species/genus of microorganism CSF:", val_str)
        return True
    return False


def _fill_structured_lab_entry(
    target: Dict[str, str],
    panel: str,
    test: str,
    value: str,
    notes: str,
    ev_date: str,
    unrecognized: List[str],
) -> bool:
    """Populate a single Bahmni/OpenELIS lab/imaging result into target dict. Returns True if matched."""
    if _apply_microbiology_entry(target, panel, test, value, ev_date):
        return True

    test_name = _best_matching_test(test, panel=panel)
    if not test_name:
        if panel:
            test_name = _best_matching_test(panel)
    if not test_name:
        full = f"{test}: {value}".strip(": ")
        if full:
            unrecognized.append(full)
        return False

    header = _header(test_name)
    if target.get(header, ""):
        return True

    if test_name in _NUMERIC_LAB_TESTS:
        num = _extract_numeric_value(value)
        formatted = _format_numeric_for_test(test_name, num)
        if formatted:
            target[header] = formatted
            return True
        return False

    if test_name in TEXT_LAB_TESTS:
        text_val = f"{value} ({notes})" if notes else value
        text_val = str(text_val or "").strip()
        if text_val and not _BOOLEAN_PATTERN.fullmatch(text_val):
            target[header] = text_val
            return True
    return False


def _fill_values_from_lab_results(
    transformed_row: Dict[str, str],
    lab_entries: List[str],
) -> List[str]:
    unrecognized: List[str] = []
    for entry in lab_entries:
        normalized = normalize_label(entry)
        if not normalized:
            continue
        if _PANEL_LOOKUP.get(normalized):
            continue
        test_name = _best_matching_test(entry)
        if not test_name:
            unrecognized.append(entry)
            continue
        header = _header(test_name)
        if transformed_row.get(header, ""):
            continue
        if test_name in _NUMERIC_LAB_TESTS:
            value = _format_numeric_for_test(test_name, _extract_numeric_value(entry))
            if value and _is_number(value):
                transformed_row[header] = value
        elif test_name in TEXT_LAB_TESTS:
            # Extract text after ':' if present, else use entry
            val_text = entry.split(":", 1)[1].strip() if ":" in entry else entry.strip()
            if val_text and not _BOOLEAN_PATTERN.fullmatch(val_text):
                transformed_row[header] = val_text
    return unrecognized


def _apply_group_codes(transformed_row: Dict[str, str]) -> None:
    group_codes: Dict[str, List[str]] = {}
    for test_name, (group, code) in GROUPED_LAB_TESTS.items():
        header = _header(test_name)
        if transformed_row.get(header, "") and _is_number(transformed_row.get(header, "")):
            group_codes.setdefault(group, []).append(code)
    for group, codes in group_codes.items():
        group_header = _header(group)
        if group_header in transformed_row:
            transformed_row[group_header] = ";".join(sorted(set(codes), key=int))


def _unrecognized_lab_entries(cleaned_entries: List[str]) -> List[str]:
    unrecognized: List[str] = []
    for entry in cleaned_entries:
        normalized = normalize_label(entry)
        if not normalized:
            continue
        if _PANEL_LOOKUP.get(normalized):
            continue
        if _best_matching_test(entry):
            continue
        unrecognized.append(entry)
    return unrecognized


def _parse_structured_labs(source_row: Dict[str, str], fallback_date: str) -> List[Dict[str, str]]:
    raw = str(source_row.get("_bahmni_lab_results_json", "") or "").strip()
    if raw.startswith("["):
        try:
            loaded = json.loads(raw)
            if isinstance(loaded, list):
                items = [i for i in loaded if isinstance(i, dict)]
                if items:
                    return items
        except Exception:
            pass
    # Fallback: extract Bahmni/OpenELIS lab & radiology columns from flattened CSV
    try:
        from transform.bahmni_builtins import _collect_flattened_lab_entries_from_row
    except ImportError:
        from backend.modules.interop.transform.bahmni_builtins import _collect_flattened_lab_entries_from_row
    return _collect_flattened_lab_entries_from_row(source_row, fallback_date)


def apply_neonatal_investigation_transform(
    transformed_row: Dict[str, str],
    source_row: Dict[str, str],
    repeatable_events: Optional[Dict[str, List[Dict[str, Any]]]] = None,
) -> None:
    _ensure_valid_numeric_values(transformed_row)
    _clear_boolean_text_values(transformed_row)

    visit_date = blank_to_empty(source_row.get("visit_date", ""))
    structured_labs = _parse_structured_labs(source_row, visit_date)
    unrecognized_structured: List[str] = []
    by_date: "OrderedDict[str, Dict[str, str]]" = OrderedDict()

    if structured_labs:
        for item in structured_labs:
            ev_date = blank_to_empty(item.get("date", "")) or visit_date
            ev_dt = blank_to_empty(item.get("datetime", "")) or ev_date
            panel = str(item.get("panel", "") or "")
            test = str(item.get("test", "") or "")
            value = str(item.get("value", "") or "")
            notes = str(item.get("notes", "") or "")

            # Fill flat transformed_row (preserving explicit IMNID [Investigation sheet] form values)
            _fill_structured_lab_entry(
                transformed_row, panel, test, value, notes, ev_date, unrecognized_structured
            )

            # Also track per-date buckets for multi-day repeatable Investigation Sheet events
            bucket = by_date.setdefault(ev_date, {h: "" for h in transformed_row if h.startswith(f"{INVESTIGATION_STAGE}{HEADER_SEPARATOR}")})
            bucket_unrec: List[str] = []
            if _fill_structured_lab_entry(bucket, panel, test, value, notes, ev_date, bucket_unrec):
                if ev_dt and not bucket.get(_header("Date and Time inv n")):
                    bucket[_header("Date and Time inv n")] = ev_dt if "T" in ev_dt else f"{ev_dt}T00:00:00"
            elif bucket_unrec:
                cur_oth = bucket.get(_header("other inv n"), "")
                bucket[_header("other inv n")] = "; ".join(deduplicate([p for p in (cur_oth, *bucket_unrec) if p]))
                if ev_dt and not bucket.get(_header("Date and Time inv n")):
                    bucket[_header("Date and Time inv n")] = ev_dt if "T" in ev_dt else f"{ev_dt}T00:00:00"

    lab_results = str(source_row.get("lab_results", "") or "")
    if lab_results:
        _fill_values_from_lab_results(transformed_row, parse_raw_lab_entries(lab_results))

    other_header = _header("other inv n")
    if not transformed_row.get(other_header, ""):
        other_values = list(unrecognized_structured)
        if not structured_labs and lab_results:
            other_values.extend(_unrecognized_lab_entries(parse_lab_entries(lab_results)))
        if other_values:
            transformed_row[other_header] = "; ".join(deduplicate(other_values))

    _apply_group_codes(transformed_row)

    # Set Date and Time inv n ONLY when at least one real investigation DE is populated (prevents empty events)
    dt_hdr = _header("Date and Time inv n")
    has_any_inv = any(
        blank_to_empty(transformed_row.get(k, ""))
        for k in transformed_row
        if k.startswith(f"{INVESTIGATION_STAGE}{HEADER_SEPARATOR}") and k != dt_hdr
    )
    if has_any_inv and dt_hdr in transformed_row and not blank_to_empty(transformed_row.get(dt_hdr, "")):
        latest_dt = ""
        if structured_labs:
            latest_dt = blank_to_empty(structured_labs[-1].get("datetime") or structured_labs[-1].get("date") or "")
        if not latest_dt and visit_date:
            latest_dt = f"{visit_date}T00:00:00"
        if latest_dt:
            transformed_row[dt_hdr] = latest_dt if "T" in latest_dt else f"{latest_dt}T00:00:00"

    # Emit multi-date repeatable Investigation sheet events when labs occurred across multiple distinct dates
    if repeatable_events is not None and len(by_date) > 1:
        ev_list: List[Dict[str, Any]] = []
        for ev_date, bucket in by_date.items():
            _apply_group_codes(bucket)
            cleaned_fields = {k: v for k, v in bucket.items() if blank_to_empty(v)}
            non_date = [k for k in cleaned_fields if k != dt_hdr]
            if not non_date:
                continue
            ev_list.append({
                "eventDate": ev_date or visit_date,
                "fields": cleaned_fields,
                "match_headers": [[dt_hdr, cleaned_fields.get(dt_hdr, ev_date)]] if cleaned_fields.get(dt_hdr) else [],
            })
        if len(ev_list) > 1:
            repeatable_events[INVESTIGATION_STAGE] = ev_list
