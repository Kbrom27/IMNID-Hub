from __future__ import annotations

import csv
import logging
import re
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import requests

logger = logging.getLogger(__name__)


def _is_auth_or_tls_error(exc: BaseException) -> bool:
    if isinstance(exc, requests.exceptions.SSLError):
        return True
    if isinstance(exc, requests.HTTPError) and exc.response is not None:
        return exc.response.status_code in (401, 403)
    return False

try:
    from clients.openmrs_client import ApiClient
except ImportError:
    from backend.modules.interop.clients.openmrs_client import ApiClient

try:
    from config import DETAIL_COLUMNS, MATERNAL_PROGRAM, NEONATAL_PROGRAM, is_patient_eligible_for_program
except ImportError:
    from backend.modules.interop.config import DETAIL_COLUMNS, MATERNAL_PROGRAM, NEONATAL_PROGRAM, is_patient_eligible_for_program

try:
    from utils import clean_csv_cell
except ImportError:
    from backend.modules.interop.utils import clean_csv_cell


def safe_dict(value: object) -> Dict:
    return value if isinstance(value, dict) else {}


def normalize_date_filter(raw: Optional[str]) -> Optional[str]:
    if raw is None:
        return None
    trimmed = str(raw).strip()
    if not trimmed:
        return None
    try:
        return datetime.strptime(trimmed[:10], "%Y-%m-%d").strftime("%Y-%m-%d")
    except ValueError as exc:
        raise ValueError("Dates must use YYYY-MM-DD format.") from exc


def validate_date_range(start_date: Optional[str], end_date: Optional[str]) -> None:
    if start_date and end_date and start_date > end_date:
        raise ValueError("End date must be the same as or later than the start date.")


def sanitize_filename(value: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", value.strip())
    return cleaned.strip("._") or "openmrs_export"


def determine_program_from_visit_type(visit_type_name: Any) -> str:
    try:
        from config import determine_program_from_visit_types
    except ImportError:
        from backend.modules.interop.config import determine_program_from_visit_types
    return determine_program_from_visit_types(visit_type_name=visit_type_name)


def clean_mrn_identifier(raw_mrn: str) -> str:
    """
    Clean OpenMRS MRN identifier by stripping validation/check digits and prefixes,
    returning exactly the first six digits of the MRN (e.g. '000001' from '000001-5').
    Preserves all leading zeros so '000001' is never converted to '1'.
    Also extracts the 6-digit MRN if passed a Record ID (e.g. 'AxRH0000000001' -> '000001').
    """
    cleaned = str(raw_mrn or "").strip()
    if not cleaned:
        return ""

    if " - " in cleaned:
        first_seg, _ = cleaned.split(" - ", 1)
        cleaned = first_seg.strip()

    prefix_stripped = re.sub(r"^(?:mrn|id|no)[\s\-_:/]*", "", cleaned, flags=re.IGNORECASE).strip()

    # 1. 6 digits followed by hyphen/separator and validation digits (e.g. '000001-5', '000001-8', '000001-12')
    m_hyphen = re.match(r"^(\d{6})[-_ /][0-9A-Za-z]+", prefix_stripped)
    if m_hyphen:
        return m_hyphen.group(1)

    # 2. Record ID format: facility code + 4 zeros (or 1000) + 6 digits (e.g. 'AxRH0000000001' -> '000001')
    m_record = re.search(r"^[A-Za-z][A-Za-z0-9_]*?(?:0{4}|10{3})(\d{6})$", prefix_stripped)
    if m_record:
        return m_record.group(1)

    # 3. 10 digits with 4 leading zeros (e.g. '0000000001' -> '000001')
    m_ten = re.match(r"^0{4}(\d{6})$", prefix_stripped)
    if m_ten:
        return m_ten.group(1)

    # 4. Exactly 6 digits (e.g. '000001', '293276')
    if re.fullmatch(r"\d{6}", prefix_stripped):
        return prefix_stripped

    # 5. Starts with 6 digits (e.g. '000001...')
    m_start = re.match(r"^(\d{6})", prefix_stripped)
    if m_start:
        return m_start.group(1)

    # 6. Any 6 consecutive digits anywhere
    m_six = re.search(r"(\d{6})", prefix_stripped)
    if m_six:
        return m_six.group(1)

    # 7. Separator-based split if first part has digits
    if any(sep in prefix_stripped for sep in ("-", "_", "/")):
        parts = re.split(r"[-_/]", prefix_stripped)
        if parts and parts[0]:
            leading_digits = re.sub(r"\D", "", parts[0])
            if len(leading_digits) == 6:
                return leading_digits
            if 0 < len(leading_digits) < 6:
                return leading_digits.zfill(6)

    # 8. Numeric string with 1 to 5 digits: pad with leading zeros to 6 digits (e.g. '1' -> '000001')
    digits_only = re.sub(r"\D", "", prefix_stripped)
    if 0 < len(digits_only) < 6:
        return digits_only.zfill(6)
    if len(digits_only) >= 6:
        return digits_only[:6]

    return prefix_stripped or cleaned


def build_record_id(org_unit_code: str, patient_id: str) -> str:
    cleaned = clean_mrn_identifier(str(patient_id or "").strip())
    if not cleaned:
        return org_unit_code

    if org_unit_code and cleaned.lower().startswith(org_unit_code.lower()):
        remainder = clean_mrn_identifier(cleaned[len(org_unit_code):].lstrip("-_/ "))
        if remainder.isdigit():
            return f"{org_unit_code}{remainder.zfill(10)}"
        return f"{org_unit_code}{remainder}"

    if cleaned.isdigit():
        return f"{org_unit_code}{cleaned.zfill(10)}"

    prefix_stripped = re.sub(r"^(?:mrn|id|no)[\s\-_:/]*", "", cleaned, flags=re.IGNORECASE)
    if prefix_stripped.isdigit():
        return f"{org_unit_code}{prefix_stripped.zfill(10)}"

    alphanumeric = re.sub(r"[^A-Za-z0-9]", "", cleaned)
    digits = re.sub(r"\D", "", alphanumeric)
    if alphanumeric.lower().startswith("mrn") and digits:
        return f"{org_unit_code}{digits.zfill(10)}"

    if not digits:
        return f"{org_unit_code}{alphanumeric}"
    return f"{org_unit_code}{alphanumeric}"


def visit_matches_date_range(
    visit: Dict, visit_start_date: Optional[str], visit_end_date: Optional[str]
) -> bool:
    raw_date = visit.get("startDatetime") or visit.get("startDate")
    visit_date = raw_date[:10] if isinstance(raw_date, str) else None
    if visit_date is None:
        return visit_start_date is None and visit_end_date is None
    if visit_start_date and visit_date < visit_start_date:
        return False
    if visit_end_date and visit_date > visit_end_date:
        return False
    return True


def is_on_or_after_visit(date_val: Optional[str], visit_date: str) -> bool:
    if not visit_date or not date_val:
        return True
    return str(date_val)[:10] >= str(visit_date)[:10]


def is_within_visit_window(
    date_val: Optional[str],
    visit_start: str,
    visit_end: Optional[str] = None,
) -> bool:
    """Enforce bounded temporal visit window [visit_start, visit_end] for multi-visit longitudinal isolation."""
    if not date_val:
        return True
    day = str(date_val)[:10]
    if visit_start and day < str(visit_start)[:10]:
        return False
    if visit_end and day > str(visit_end)[:10]:
        return False
    return True


def split_obs_display(obs: Dict) -> Tuple[str, str]:
    display = str(obs.get("display") or "").strip()
    if not display:
        return "", ""

    for separator in (": ", " = "):
        if separator in display:
            concept, value = display.split(separator, 1)
            return concept.strip(), value.strip()

    return "", ""


def extract_obs_display_value(obs: Dict, concept: str) -> str:
    display = str(obs.get("display") or "").strip()
    if not display:
        return ""

    if concept and display.casefold().startswith(concept.casefold()):
        remainder = display[len(concept):].strip()
        if remainder.startswith(":") or remainder.startswith("="):
            return remainder[1:].strip()
        if not remainder:
            return ""
        return ""

    _display_concept, display_value = split_obs_display(obs)
    return display_value


def extract_obs_concept(obs: Dict) -> str:
    concept = extract_entity_name(obs.get("concept"))
    if concept:
        return concept
    display_concept, _display_value = split_obs_display(obs)
    return display_concept


def extract_obs_value(obs: Dict) -> str:
    concept = extract_entity_name(obs.get("concept"))
    display_value = extract_obs_display_value(obs, concept)
    if display_value:
        return display_value

    value = obs.get("value")
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, (int, float, bool)):
        return str(value)
    if isinstance(value, dict):
        display = value.get("display")
        if isinstance(display, str):
            return display.strip()
        uuid = value.get("uuid")
        if uuid:
            return str(uuid)
        return str(value).strip()
    return ""


def extract_entity_name(value: object) -> str:
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, dict):
        name = value.get("name")
        if isinstance(name, str) and name.strip():
            return name.strip()
        display = value.get("display")
        if isinstance(display, str) and display.strip():
            return display.strip()
        uuid = value.get("uuid")
        if uuid:
            return str(uuid).strip()
    if value is None:
        return ""
    return str(value).strip()


def extract_obs_source_label(
    encounter: Optional[Dict],
    template_label: str = "",
) -> str:
    if template_label:
        return template_label

    if isinstance(encounter, dict):
        form_name = extract_entity_name(encounter.get("form"))
        encounter_type = extract_entity_name(encounter.get("encounterType"))
        if form_name and form_name.lower() != encounter_type.lower():
            return form_name
        if encounter_type:
            return encounter_type

    return ""


def build_obs_column_name(concept: str, source_label: str) -> str:
    if source_label:
        return f"{concept} [{source_label}]"
    return concept


def append_unique_value(values: Dict[str, str], key: str, value: str) -> None:
    existing = values.get(key, "")
    if not existing:
        values[key] = value
        return

    existing_parts = {part.strip() for part in existing.split(" | ") if part.strip()}
    if value not in existing_parts:
        values[key] = f"{existing} | {value}"


def collect_group_member_uuids(obs: object) -> set[str]:
    uuids: set[str] = set()
    if not isinstance(obs, dict):
        return uuids
    group_members = obs.get("groupMembers")
    if not isinstance(group_members, list):
        return uuids

    for member in group_members:
        if not isinstance(member, dict):
            continue
        member_uuid = str(member.get("uuid") or "").strip()
        if member_uuid:
            uuids.add(member_uuid)
        uuids.update(collect_group_member_uuids(member))

    return uuids


def get_root_obs(obs_list: Sequence[object]) -> List[Dict]:
    child_uuids: set[str] = set()
    for obs in obs_list:
        child_uuids.update(collect_group_member_uuids(obs))

    dict_obs = [obs for obs in obs_list if isinstance(obs, dict)]
    if not child_uuids:
        return dict_obs

    roots: List[Dict] = []
    for obs in dict_obs:
        obs_uuid = str(obs.get("uuid") or "").strip()
        if obs_uuid and obs_uuid in child_uuids:
            continue
        roots.append(obs)

    return roots or dict_obs


def flatten_obs(
    obs_list: Sequence[Dict],
    default_encounter: Optional[Dict] = None,
) -> List[Tuple[str, str, str]]:
    flattened: List[Tuple[str, str, str]] = []

    def visit_obs(
        obs: Dict,
        inherited_encounter: Optional[Dict],
        template_label: str = "",
    ) -> None:
        if not isinstance(obs, dict) or obs.get("voided"):
            return
        encounter = obs.get("encounter")
        if not isinstance(encounter, dict) or not encounter:
            encounter = inherited_encounter

        current_template_label = template_label
        group_members = obs.get("groupMembers")
        has_group_members = isinstance(group_members, list) and bool(group_members)
        if has_group_members:
            grp_concept = extract_obs_concept(obs)
            if not current_template_label:
                current_template_label = grp_concept
            elif grp_concept:
                # Allow an inner Delivery Summary / NICU Admission obsGroup to override a generic outer wrapper
                try:
                    from backend.modules.hmis.eligibility import is_delivery_summary_label, is_nicu_admission_label
                    if is_delivery_summary_label(grp_concept) or is_nicu_admission_label(grp_concept):
                        current_template_label = grp_concept
                except ImportError:
                    pass

        concept = extract_obs_concept(obs)
        value = extract_obs_value(obs)
        if concept and value and not has_group_members:
            column = build_obs_column_name(
                concept,
                extract_obs_source_label(encounter, current_template_label),
            )
            flattened.append((concept, column, value))
        if has_group_members:
            for member in group_members:
                visit_obs(member, encounter, current_template_label)

    for obs in get_root_obs(obs_list):
        visit_obs(obs, default_encounter)

    return flattened


def flatten_encounter_obs(encounters: Sequence[Dict]) -> List[Tuple[str, str, str]]:
    flattened: List[Tuple[str, str, str]] = []
    for encounter in encounters:
        encounter_obs = encounter.get("obs")
        if not isinstance(encounter_obs, list):
            continue
        flattened.extend(flatten_obs(encounter_obs, default_encounter=encounter))
    return flattened


def is_diagnosis_concept(concept_name: str) -> bool:
    concept_upper = concept_name.upper()
    markers = (
        "DIAGNOSIS",
        "VISIT DIAGNOSES",
        "CODED DIAGNOSIS",
        "NON-CODED DIAGNOSIS",
        "PRIMARY DIAGNOSIS",
        "SECONDARY DIAGNOSIS",
        "PROVISIONAL DIAGNOSIS",
        "FINAL DIAGNOSIS",
    )
    return any(marker in concept_upper for marker in markers)


def extract_diagnoses(obs_entries: Sequence[Tuple[str, str, str]]) -> List[str]:
    diagnoses: List[str] = []
    seen = set()
    for concept, _column, value in obs_entries:
        if not is_diagnosis_concept(concept):
            continue
        if value not in seen:
            seen.add(value)
            diagnoses.append(value)
    return diagnoses


def attr_value(person: Dict, key: str) -> str:
    attributes = person.get("attributes")
    if not isinstance(attributes, list):
        return ""

    for attribute in attributes:
        attribute_type = str(safe_dict(attribute.get("attributeType")).get("display", ""))
        if attribute_type.lower() != key.lower():
            continue
        value = attribute.get("value")
        if isinstance(value, str):
            return value
        if isinstance(value, (int, float, bool)):
            return str(value)
        if isinstance(value, dict):
            display = value.get("display")
            if isinstance(display, str):
                return display
        if value is not None:
            return str(value)

    return ""


def describe_order(order: Dict) -> Tuple[Optional[str], Optional[str]]:
    order_type = str(
        safe_dict(order.get("orderType")).get("display")
        or order.get("type")
        or order.get("typeOfOrder")
        or ""
    ).strip()
    concept_name = str(safe_dict(order.get("concept")).get("display") or "").strip()
    drug_name = str(safe_dict(order.get("drug")).get("display") or "").strip()
    instructions = str(order.get("instructions") or "").strip()
    comment = str(order.get("commentToFulfiller") or "").strip()
    action = str(order.get("action") or "").strip()
    frequency = str(safe_dict(order.get("frequency")).get("display") or "").strip()
    route = str(safe_dict(order.get("route")).get("display") or "").strip()
    dose = str(order.get("dose") or "").strip()
    dose_units = str(safe_dict(order.get("doseUnits")).get("display") or "").strip()
    duration = str(order.get("duration") or "").strip()
    duration_units = str(safe_dict(order.get("durationUnits")).get("display") or "").strip()
    quantity = str(order.get("quantity") or "").strip()
    display = str(order.get("display") or "").strip()

    medication_name = drug_name or concept_name
    med_parts = [medication_name]
    if dose:
        med_parts.append(dose)
    if dose_units:
        med_parts.append(dose_units)
    if frequency:
        med_parts.append(frequency)
    if duration:
        med_parts.append(duration)
    if duration_units:
        med_parts.append(duration_units)
    if quantity:
        med_parts.append(f"qty:{quantity}")
    if route:
        med_parts.append(f"route:{route}")
    if instructions:
        med_parts.append(f"instructions:{instructions}")

    order_parts = [concept_name or drug_name or display]
    if order_type:
        order_parts.append(f"type:{order_type}")
    if action:
        order_parts.append(f"action:{action}")
    if instructions:
        order_parts.append(f"instructions:{instructions}")
    if comment:
        order_parts.append(f"comment:{comment}")

    medication_text = " ".join(part for part in med_parts if part).strip()
    order_text = " ".join(part for part in order_parts if part).strip()

    is_drug_order = bool(drug_name) or "drug" in order_type.lower()
    order_type_lower = order_type.lower()
    is_lab_order = any(
        marker in order_type_lower
        for marker in ("lab", "test", "radiology", "imaging", "pathology", "specimen")
    )

    if is_drug_order:
        return (None, medication_text or display or None, None)
    if is_lab_order:
        lab_parts = [concept_name or display]
        if instructions:
            lab_parts.append(f"instructions:{instructions}")
        if comment:
            lab_parts.append(f"comment:{comment}")
        lab_text = " ".join(part for part in lab_parts if part).strip()
        return (None, None, lab_text or display or None)
    return (order_text or display or None, None, None)


def collect_orders_and_medications(
    direct_orders: Sequence[Dict], encounters: Sequence[Dict]
) -> Tuple[List[str], List[str], List[str]]:
    orders: List[str] = []
    medications: List[str] = []
    lab_results: List[str] = []
    seen_orders = set()
    seen_meds = set()
    seen_labs = set()

    def add(order_text: Optional[str], med_text: Optional[str], lab_text: Optional[str] = None) -> None:
        if order_text and order_text not in seen_orders:
            seen_orders.add(order_text)
            orders.append(order_text)
        if med_text and med_text not in seen_meds:
            seen_meds.add(med_text)
            medications.append(med_text)
        if lab_text and lab_text not in seen_labs:
            seen_labs.add(lab_text)
            lab_results.append(lab_text)

    for order in direct_orders:
        if isinstance(order, dict):
            add(*describe_order(order))

    for encounter in encounters:
        if not isinstance(encounter, dict):
            continue
        for order in encounter.get("orders") or []:
            if isinstance(order, dict):
                add(*describe_order(order))

    return orders, medications, lab_results


def get_patients_by_visit_type(
    visits: Sequence[Dict],
    visit_type_uuid: str,
    visit_start_date: Optional[str],
    visit_end_date: Optional[str],
    include_visit_end: bool = False,
) -> List[Tuple]:
    patients: List[Tuple] = []
    seen = set()

    for visit in visits:
        if safe_dict(visit.get("visitType")).get("uuid") != visit_type_uuid:
            continue
        if not visit_matches_date_range(visit, visit_start_date, visit_end_date):
            continue
        patient = visit.get("patient") or {}
        patient_uuid = patient.get("uuid")
        if not patient_uuid:
            continue
        raw_date = visit.get("startDatetime") or visit.get("startDate") or ""
        visit_date = raw_date[:10] if isinstance(raw_date, str) else ""
        raw_stop = visit.get("stopDatetime") or visit.get("stopDate") or ""
        stop_date = raw_stop[:10] if isinstance(raw_stop, str) and raw_stop else (visit_end_date or "")
        # Support multi-visit longitudinal patients keyed on (patient_uuid, visit_date)
        visit_key = (patient_uuid, visit_date)
        if visit_key not in seen:
            seen.add(visit_key)
            if include_visit_end:
                patients.append((patient_uuid, patient.get("display", ""), visit_date, stop_date))
            else:
                patients.append((patient_uuid, patient.get("display", ""), visit_date))

    return patients


def get_merged_patients_by_visit_types(
    visits: Sequence[Dict],
    visit_type_uuids: Sequence[str],
    visit_start_date: Optional[str],
    visit_end_date: Optional[str],
) -> Tuple[List[Dict[str, Any]], int]:
    """Group matching visits across one or more visit types by patient_uuid.

    If a patient appears in multiple selected visit types (e.g., Gyn and Labour)
    within [visit_start_date, visit_end_date], they are emitted ONCE with the union
    of their matched visit UUIDs and visit date windows so clinical forms from all
    matched visits merge onto a single patient record without duplicating enrollments.

    Returns ``(merged_patients, matched_visit_count)``.
    """
    target_uuids = {str(u).strip() for u in visit_type_uuids if str(u or "").strip()}
    grouped: "OrderedDict[str, Dict[str, Any]]" = OrderedDict()
    matched_visit_count = 0

    for visit in visits:
        if not isinstance(visit, dict):
            continue
        vt_dict = safe_dict(visit.get("visitType"))
        vt_uuid = str(vt_dict.get("uuid") or "").strip()
        if target_uuids and vt_uuid not in target_uuids:
            continue
        if not visit_matches_date_range(visit, visit_start_date, visit_end_date):
            continue
        patient = visit.get("patient") or {}
        patient_uuid = str(patient.get("uuid") or "").strip()
        if not patient_uuid:
            continue

        matched_visit_count += 1
        raw_date = visit.get("startDatetime") or visit.get("startDate") or ""
        visit_date = raw_date[:10] if isinstance(raw_date, str) else ""
        raw_stop = visit.get("stopDatetime") or visit.get("stopDate") or ""
        stop_date = raw_stop[:10] if isinstance(raw_stop, str) and raw_stop else (visit_end_date or "")
        visit_uuid = str(visit.get("uuid") or "").strip()
        vt_name = str(vt_dict.get("name") or vt_dict.get("display") or "").strip()
        display = str(patient.get("display") or "").strip()

        entry = grouped.get(patient_uuid)
        if entry is None:
            entry = {
                "patient_uuid": patient_uuid,
                "display": display,
                "visit_date": visit_date,
                "stop_date": stop_date,
                "visit_windows": [],
                "visit_uuids": set(),
                "visit_types": [],
                "visit_count": 0,
            }
            grouped[patient_uuid] = entry

        if display and not entry["display"]:
            entry["display"] = display
        if visit_uuid:
            entry["visit_uuids"].add(visit_uuid)
        if vt_name and vt_name not in entry["visit_types"]:
            entry["visit_types"].append(vt_name)
        entry["visit_count"] += 1

        win = (visit_date, stop_date)
        if win not in entry["visit_windows"]:
            entry["visit_windows"].append(win)

        # Canonical visit_date = earliest start across merged visits; stop_date = latest stop
        if visit_date and (not entry["visit_date"] or visit_date < entry["visit_date"]):
            entry["visit_date"] = visit_date
        if not stop_date:
            # Open visit extends through end of query window
            entry["stop_date"] = visit_end_date or ""
        elif entry["stop_date"] and stop_date > entry["stop_date"]:
            entry["stop_date"] = stop_date

    for entry in grouped.values():
        entry["visit_windows"].sort(key=lambda w: (w[0] or "", w[1] or ""))

    return list(grouped.values()), matched_visit_count


def _matches_any_visit_window(
    raw_dt: Any,
    windows: Sequence[Tuple[str, str]],
) -> bool:
    if not windows:
        return True
    for ws, we in windows:
        if is_within_visit_window(raw_dt, ws, we):
            return True
    return False


def _obs_visit_uuid(obs: Dict[str, Any]) -> str:
    enc = obs.get("encounter")
    if isinstance(enc, dict):
        vis = enc.get("visit")
        if isinstance(vis, dict):
            return str(vis.get("uuid") or "").strip()
    return ""


def build_patient_row(
    api: ApiClient,
    patient_uuid: str,
    display: str,
    org_unit_code: str,
    program_value: str,
    visit_date: str = "",
    visit_end_date: Optional[str] = None,
    require_form_completion: bool = True,
    *,
    visit_windows: Optional[Sequence[Tuple[str, str]]] = None,
    visit_uuids: Optional[Sequence[str]] = None,
) -> Tuple[List[str], Dict[str, str]]:
    patient_id = clean_mrn_identifier(display.split(" - ", 1)[0].strip())
    record_id = build_record_id(org_unit_code, patient_id)

    person = api.get_patient_person(patient_uuid)
    if not is_patient_eligible_for_program(
        gender=person.get("gender"),
        age_val=person.get("age"),
        program_value=program_value,
        birthdate=person.get("birthdate"),
        visit_date=visit_date,
    ):
        return [], {}

    obs_list = api.get_patient_obs(patient_uuid)
    encounters = api.get_patient_encounters(patient_uuid)
    try:
        direct_orders = api.get_patient_orders(patient_uuid) or []
    except Exception as exc:
        if _is_auth_or_tls_error(exc):
            raise
        logger.warning("Skipping direct orders for Bahmni patient %s: %s", patient_uuid, exc)
        direct_orders = []

    effective_windows: List[Tuple[str, str]] = []
    if visit_windows:
        effective_windows = [(str(ws or ""), str(we or "")) for ws, we in visit_windows if ws or we]
    elif visit_date or visit_end_date:
        effective_windows = [(str(visit_date or ""), str(visit_end_date or ""))]
    matched_visit_uuids = {str(u).strip() for u in (visit_uuids or []) if str(u or "").strip()}

    if effective_windows or matched_visit_uuids:
        filtered_encounters = []
        for enc in encounters:
            if not isinstance(enc, dict):
                continue
            enc_v_uuid = str(safe_dict(enc.get("visit")).get("uuid") or "").strip()
            enc_dt = enc.get("encounterDatetime") or enc.get("encounterDate")
            if (matched_visit_uuids and enc_v_uuid and enc_v_uuid in matched_visit_uuids) or _matches_any_visit_window(enc_dt, effective_windows):
                filtered_encounters.append(enc)
        encounters = filtered_encounters

        filtered_obs = []
        for obs in obs_list:
            if not isinstance(obs, dict):
                continue
            obs_v_uuid = _obs_visit_uuid(obs)
            obs_dt = obs.get("obsDatetime")
            if not obs_dt and isinstance(obs.get("encounter"), dict):
                obs_dt = obs.get("encounter", {}).get("encounterDatetime")
            if (matched_visit_uuids and obs_v_uuid and obs_v_uuid in matched_visit_uuids) or _matches_any_visit_window(obs_dt, effective_windows):
                filtered_obs.append(obs)
        obs_list = filtered_obs

        direct_orders = [
            ord_item for ord_item in direct_orders
            if isinstance(ord_item, dict) and _matches_any_visit_window(
                ord_item.get("dateActivated") or ord_item.get("dateCreated") or ord_item.get("scheduledDate"),
                effective_windows,
            )
        ]

    # Sort chronologically ascending so merged forms from later visits (e.g. Gyn -> Labour) append deterministically
    encounters = sorted(
        encounters,
        key=lambda e: str((e or {}).get("encounterDatetime") or (e or {}).get("encounterDate") or ""),
    )
    obs_list = sorted(
        obs_list,
        key=lambda o: str(
            (o or {}).get("obsDatetime")
            or safe_dict((o or {}).get("encounter")).get("encounterDatetime")
            or ""
        ),
    )
    direct_orders = sorted(
        direct_orders,
        key=lambda o: str((o or {}).get("dateActivated") or (o or {}).get("dateCreated") or (o or {}).get("scheduledDate") or ""),
    )

    encounter_obs_entries = flatten_encounter_obs(encounters)
    seen_encounter_pairs = {(concept, value) for concept, _column, value in encounter_obs_entries}
    standalone_obs_entries: List[Tuple[str, str, str]] = []
    for concept, column, value in flatten_obs(obs_list):
        if (concept, value) in seen_encounter_pairs:
            continue
        standalone_obs_entries.append((concept, column, value))

    combined_obs_entries = encounter_obs_entries + standalone_obs_entries
    if require_form_completion and program_value in (MATERNAL_PROGRAM, NEONATAL_PROGRAM):
        from backend.modules.hmis.eligibility import has_required_form_obs
        if not has_required_form_obs(combined_obs_entries, program_value):
            return [], {}
    diagnoses = extract_diagnoses(combined_obs_entries)
    orders, medications, lab_results = collect_orders_and_medications(direct_orders, encounters)

    # Bahmni 0.93 built-in structured extraction (Medications, Diagnoses, Lab Results, Dual Partograph)
    bahmni_med_orders: List[Dict[str, str]] = []
    bahmni_diagnoses: List[Dict[str, str]] = []
    bahmni_lab_results: List[Dict[str, str]] = []
    bahmni_partograph_entries: List[Dict[str, Any]] = []
    try:
        try:
            from export.bahmni_builtins_extract import (
                BAHMNI_DIAGNOSES_COL,
                BAHMNI_LAB_RESULTS_COL,
                BAHMNI_MED_ORDERS_COL,
                BAHMNI_PARTOGRAPH_ENTRIES_COL,
                extract_structured_diagnoses,
                extract_structured_drug_orders,
                extract_structured_lab_results,
                extract_structured_partograph_entries,
            )
        except ImportError:
            from backend.modules.interop.export.bahmni_builtins_extract import (
                BAHMNI_DIAGNOSES_COL,
                BAHMNI_LAB_RESULTS_COL,
                BAHMNI_MED_ORDERS_COL,
                BAHMNI_PARTOGRAPH_ENTRIES_COL,
                extract_structured_diagnoses,
                extract_structured_drug_orders,
                extract_structured_lab_results,
                extract_structured_partograph_entries,
            )
        import json as _json

        raw_b_diags = api.get_bahmni_diagnoses(patient_uuid) if hasattr(api, "get_bahmni_diagnoses") else []
        raw_b_drugs = api.get_bahmni_drug_orders(patient_uuid) if hasattr(api, "get_bahmni_drug_orders") else []
        raw_b_labs = api.get_bahmni_lab_order_results(patient_uuid) if hasattr(api, "get_bahmni_lab_order_results") else []

        bahmni_med_orders = extract_structured_drug_orders(
            direct_orders, encounters, raw_b_drugs, windows=effective_windows or None
        )
        bahmni_diagnoses = extract_structured_diagnoses(
            encounters, obs_list, raw_b_diags, windows=effective_windows or None
        )
        bahmni_lab_results = extract_structured_lab_results(
            encounters, obs_list, raw_b_labs, windows=effective_windows or None
        )
        if program_value == MATERNAL_PROGRAM:
            bahmni_partograph_entries = extract_structured_partograph_entries(encounters, obs_list)

        # Keep legacy text summary columns enriched with non-revised built-in diagnoses & actual lab results
        if bahmni_diagnoses:
            diag_names = [d["name"] for d in bahmni_diagnoses if d.get("name")]
            if diag_names:
                diagnoses = list(dict.fromkeys(diag_names))
        if bahmni_med_orders:
            for mo in bahmni_med_orders:
                txt = " ".join(p for p in (mo.get("name"), mo.get("dose"), mo.get("frequency")) if p).strip()
                if txt and txt not in medications:
                    medications.append(txt)
        if bahmni_lab_results:
            for lr in bahmni_lab_results:
                txt = f"{lr['test']}: {lr['value']}".strip()
                if txt and txt not in lab_results:
                    lab_results.append(txt)
    except Exception:
        BAHMNI_MED_ORDERS_COL = "_bahmni_med_orders_json"
        BAHMNI_DIAGNOSES_COL = "_bahmni_diagnoses_json"
        BAHMNI_LAB_RESULTS_COL = "_bahmni_lab_results_json"
        BAHMNI_PARTOGRAPH_ENTRIES_COL = "_bahmni_partograph_entries_json"
        _json = None  # type: ignore

    preferred_name = person.get("preferredName") or {}
    preferred_address = person.get("preferredAddress") or {}
    cause_of_death = person.get("causeOfDeath", {})
    if isinstance(cause_of_death, dict):
        cause_of_death = cause_of_death.get("display", "")

    row = [
        patient_uuid,
        display,
        patient_id,
        org_unit_code,
        record_id,
        program_value,
        str(preferred_name.get("givenName") or ""),
        str(preferred_name.get("familyName") or ""),
        "" if person.get("age") is None else str(person.get("age")),
        str(person.get("gender") or ""),
        str(person.get("birthdate") or ""),
        str(person.get("deathDate") or ""),
        str(cause_of_death or ""),
        str(preferred_address.get("address1") or ""),
        str(preferred_address.get("address2") or ""),
        str(preferred_address.get("address3") or ""),
        str(preferred_address.get("cityVillage") or ""),
        str(preferred_address.get("stateProvince") or ""),
        str(preferred_address.get("countyDistrict") or ""),
        str(safe_dict(person.get("auditInfo")).get("dateCreated") or ""),
        attr_value(person, "givenNameLocal"),
        attr_value(person, "familyNameLocal"),
        attr_value(person, "middleNameLocal"),
        attr_value(person, "caste"),
        attr_value(person, "class"),
        attr_value(person, "Education Details"),
        attr_value(person, "occupation"),
        attr_value(person, "primaryContact"),
        attr_value(person, "secondaryContact"),
        attr_value(person, "Father/Husband Name"),
        attr_value(person, "Secondary Identifier"),
        attr_value(person, "landHolding"),
        attr_value(person, "debt"),
        attr_value(person, "distanceFromCenter"),
        attr_value(person, "isUrban"),
        attr_value(person, "cluster"),
        attr_value(person, "Ration Card Type"),
        attr_value(person, "familyIncome"),
        attr_value(person, "email"),
        attr_value(person, "Payment Method"),
        attr_value(person, "CBHI ID"),
        attr_value(person, "Expiry Date"),
        visit_date,
        " | ".join(diagnoses),
        " | ".join(lab_results),
        " | ".join(orders),
        " | ".join(medications),
    ]

    obs_values: Dict[str, str] = OrderedDict()
    for _concept, column, value in combined_obs_entries:
        append_unique_value(obs_values, column, value)

    if _json is not None:
        if bahmni_med_orders:
            obs_values[BAHMNI_MED_ORDERS_COL] = _json.dumps(bahmni_med_orders, ensure_ascii=False)
        if bahmni_diagnoses:
            obs_values[BAHMNI_DIAGNOSES_COL] = _json.dumps(bahmni_diagnoses, ensure_ascii=False)
        if bahmni_lab_results:
            obs_values[BAHMNI_LAB_RESULTS_COL] = _json.dumps(bahmni_lab_results, ensure_ascii=False)
        if bahmni_partograph_entries:
            obs_values[BAHMNI_PARTOGRAPH_ENTRIES_COL] = _json.dumps(bahmni_partograph_entries, ensure_ascii=False)

    # Bahmni 2.x parity: resolve mother relationship for neonatal records to enable native DHIS2 TEI linking
    if program_value == NEONATAL_PROGRAM and hasattr(api, "get_patient_relationships"):
        try:
            rels = api.get_patient_relationships(patient_uuid) or []
            mother_uuid = ""
            for rel in rels:
                if not isinstance(rel, dict):
                    continue
                rt = rel.get("relationshipType") or {}
                a_to_b = str(rt.get("aIsToB") or "").lower()
                b_to_a = str(rt.get("bIsToA") or "").lower()
                pa = (rel.get("personA") or {}).get("uuid") or ""
                pb = (rel.get("personB") or {}).get("uuid") or ""
                if pa == patient_uuid and pb and any(k in b_to_a for k in ("mother", "parent", "mom")):
                    mother_uuid = pb
                    break
                if pb == patient_uuid and pa and any(k in a_to_b for k in ("mother", "parent", "mom")):
                    mother_uuid = pa
                    break
            if mother_uuid and hasattr(api, "get_patient_identifiers"):
                mom_ids = api.get_patient_identifiers(mother_uuid) or []
                mom_mrn = ""
                for ident in mom_ids:
                    if not isinstance(ident, dict) or ident.get("voided"):
                        continue
                    raw_val = str(ident.get("identifier") or "").strip()
                    if not raw_val:
                        continue
                    id_type = safe_dict(ident.get("identifierType"))
                    type_label = f"{id_type.get('name') or ''} {id_type.get('display') or ''}".lower()
                    if ident.get("preferred") or any(tok in type_label for tok in ("mrn", "patient identifier", "openmrs id", "bahmni")):
                        mom_mrn = clean_mrn_identifier(raw_val)
                        break
                if not mom_mrn:
                    for ident in mom_ids:
                        if isinstance(ident, dict) and not ident.get("voided") and ident.get("identifier"):
                            mom_mrn = clean_mrn_identifier(str(ident["identifier"]).strip())
                            break
                if mom_mrn:
                    obs_values["Mother Record ID"] = build_record_id(org_unit_code, mom_mrn)
        except Exception:
            pass

    return row, obs_values


def write_patients_csv(
    api: ApiClient,
    patients: Sequence[Tuple],
    output_filename: Path,
    org_unit_code: str,
    program_value: str,
    fetch_concurrency: int = 12,
    cancel_event=None,
    progress_callback=None,
    log_callback=None,
) -> int:
    all_obs_columns: List[str] = []
    seen_obs_columns = set()
    buffered_rows: List[Tuple[List[str], Dict[str, str]]] = []
    filtered_out = 0
    failed_patients: List[Tuple[str, str]] = []

    try:
        from backend.core.jobs.resume import get_active_checkpoint, make_stream_key
        ckpt = get_active_checkpoint()
    except Exception:
        ckpt = None
        make_stream_key = None  # type: ignore

    # Namespace must NOT include output_filename (which changes per resumed job_id);
    # the active JobCheckpoint directory is already isolated per checkpoint_id.
    ns = f"bahmni_exp_{make_stream_key(org_unit_code, program_value)}" if (ckpt and make_stream_key) else ""
    done_keys = set()
    if ckpt:
        done_keys = ckpt.get_done_keys(ns)
        for rec in ckpt.load_records(ns):
            if isinstance(rec, dict) and rec.get("fixed_row"):
                fixed_r = rec["fixed_row"]
                obs_v = rec.get("obs_values") or {}
                for column in obs_v:
                    if column not in seen_obs_columns:
                        seen_obs_columns.add(column)
                        all_obs_columns.append(column)
                buffered_rows.append((fixed_r, obs_v))

    executor = ThreadPoolExecutor(max_workers=max(1, fetch_concurrency))
    cancelled = False
    try:
        futures = {}
        for item in patients:
            patient_uuid = item[0]
            display = item[1]
            visit_date = item[2] if len(item) > 2 else ""
            visit_end_date = item[3] if len(item) > 3 else None
            ckpt_item_key = f"{patient_uuid}|{visit_date}"
            if ckpt and (ckpt_item_key in done_keys or str(patient_uuid) in done_keys):
                continue
            fut = executor.submit(
                build_patient_row,
                api,
                patient_uuid,
                display,
                org_unit_code,
                program_value,
                visit_date,
                visit_end_date,
            )
            futures[fut] = (patient_uuid, display, ckpt_item_key)

        total_patients = len(patients)
        processed_now = len(done_keys)
        for future in as_completed(futures):
            if cancel_event is not None and cancel_event.is_set():
                cancelled = True
                try:
                    from core.context import PipelineCancelledError
                except ImportError:
                    from backend.modules.interop.core.context import PipelineCancelledError
                raise PipelineCancelledError("Extraction cancelled by operator.")
            p_uuid, _disp, ckpt_item_key = futures[future]
            processed_now += 1
            try:
                fixed_row, obs_values = future.result()
            except Exception as exc:
                if _is_auth_or_tls_error(exc):
                    cancelled = True
                    raise
                err_msg = f"{type(exc).__name__}: {exc}"
                failed_patients.append((p_uuid, err_msg))
                logger.warning("Skipped Bahmni patient %s due to extraction error: %s", p_uuid, err_msg)
                if log_callback and len(failed_patients) <= 10:
                    log_callback(f"Warning: skipped Bahmni patient {p_uuid} due to extraction error: {err_msg}")
                # Do not abort an entire hospital extraction if one patient fails
                if progress_callback and (processed_now % 5 == 0 or processed_now >= total_patients):
                    progress_callback(processed_now, max(total_patients, 1), f"Extracted {processed_now}/{total_patients} patient(s) ({len(failed_patients)} errors)...")
                continue
            if fixed_row:
                for column in obs_values:
                    if column not in seen_obs_columns:
                        seen_obs_columns.add(column)
                        all_obs_columns.append(column)
                buffered_rows.append((fixed_row, obs_values))
                if ckpt:
                    ckpt.append_records(ns, [{"fixed_row": fixed_row, "obs_values": obs_values}])
            else:
                filtered_out += 1
            if progress_callback and (processed_now % 5 == 0 or processed_now >= total_patients):
                progress_callback(processed_now, max(total_patients, 1), f"Extracted {processed_now}/{total_patients} patient(s)...")
            if ckpt:
                ckpt.mark_done(ns, ckpt_item_key)
                done_now = ckpt.done_count(ns)
                if done_now % 10 == 0 or done_now >= len(patients):
                    ckpt.save_state(
                        stage="bahmni_export",
                        namespace=ns,
                        items_done=done_now,
                        total=len(patients),
                    )
    finally:
        executor.shutdown(wait=not cancelled, cancel_futures=cancelled)
        if ckpt:
            ckpt.save_state(
                stage="bahmni_export",
                namespace=ns,
                items_done=ckpt.done_count(ns),
                total=len(patients),
            )

    if log_callback and total_patients > 0:
        log_callback(
            f"Bahmni extraction summary: {len(buffered_rows)} exported, "
            f"{filtered_out} filtered (eligibility/required form), "
            f"{len(failed_patients)} failed (from {total_patients} visit(s))."
        )
    if total_patients > 0 and len(buffered_rows) == 0 and failed_patients:
        sample_uuid, sample_err = failed_patients[0]
        raise RuntimeError(
            f"All {len(failed_patients)} attempted Bahmni patient extraction(s) failed "
            f"(first failure on {sample_uuid}: {sample_err})."
        )

    import os
    import tempfile

    output_filename.parent.mkdir(parents=True, exist_ok=True)
    tmp_fd, tmp_name = tempfile.mkstemp(prefix=f".{output_filename.stem}_", suffix=".tmp", dir=str(output_filename.parent))
    try:
        with os.fdopen(tmp_fd, "w", newline="", encoding="utf-8-sig") as handle:
            writer = csv.writer(handle, quoting=csv.QUOTE_ALL, lineterminator="\n")
            header = [clean_csv_cell(column) for column in DETAIL_COLUMNS + all_obs_columns]
            writer.writerow(header)
            for fixed_row, obs_values in buffered_rows:
                row = [clean_csv_cell(value) for value in fixed_row]
                for column in all_obs_columns:
                    raw_v = obs_values.get(column, "")
                    if column.startswith("_") and column.endswith("_json"):
                        row.append(str(raw_v or "").replace("\r", " ").replace("\n", " "))
                    else:
                        row.append(clean_csv_cell(raw_v))
                writer.writerow(row)
        os.chmod(tmp_name, 0o644)
        os.replace(tmp_name, output_filename)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise

    return len(buffered_rows)
