from __future__ import annotations

import hashlib
import json
import re
import uuid
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple
from urllib.parse import quote

from backend.core.config import settings
from backend.modules.interop.terminology import CANONICAL_TO_FHIR_URI, normalize_code_system

FHIR_R4_VERSION = "4.0.1"
UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.IGNORECASE)
FHIR_DATE_RE = re.compile(r"^\d{4}(-\d{2}(-\d{2})?)?$")
FHIR_DATETIME_RE = re.compile(
    r"^\d{4}(-\d{2}(-\d{2}(T\d{2}:\d{2}(:\d{2}(\.\d+)?)?(Z|[+-]\d{2}:\d{2}))?)?)?$"
)
FHIR_INSTANT_RE = re.compile(
    r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?(Z|[+-]\d{2}:\d{2})$"
)

METADATA_ONLY_COLUMNS = {
    "patient_uuid",
    "patient_display",
    "patient_id",
    "org_unit",
    "Record ID",
    "program",
    "first_name",
    "family_name",
    "age",
    "gender",
    "birth_date",
    "death_date",
    "cause_of_death",
    "address1",
    "address2",
    "address3",
    "city_village",
    "state_province",
    "county_district",
    "registration_date",
    "name_in_local_language",
    "family_name_local",
    "middle_name_local",
    "primary_contact",
    "secondary_contact",
    "fathers_husbands_name",
    "secondary_identifier",
    "email_address",
    "visit_date",
    "mother_mrn",
    "mother_record_id",
    "Mother Record ID",
    "mother_uuid",
    "diagnoses",
    "lab_results",
    "orders",
    "medications",
}

VITAL_KEYWORDS = (
    "blood pressure", "systolic", "diastolic", "pulse", "heart rate", "respiratory",
    "temperature", "spo2", "oxygen", "weight", "height", "bmi", "head circumference", "muac",
)
LAB_KEYWORDS = (
    "hemoglobin", "hb", "hematocrit", "wbc", "platelet", "glucose", "bilirubin",
    "crp", "blood group", "rh", "hiv", "syphilis", "vdrl", "hepatitis", "hbsag",
    "urine", "culture", "malaria", "creatinine", "ast", "alt", "lab",
)

UNIT_HINTS: Tuple[Tuple[str, str, str], ...] = (
    ("temperature", "Cel", "Cel"),
    ("weight (kg)", "kg", "kg"),
    ("maternal weight", "kg", "kg"),
    ("mother weight", "kg", "kg"),
    ("birth weight", "g", "g"),
    ("neonate weight", "g", "g"),
    ("weight", "g", "g"),
    ("systolic", "mm[Hg]", "mmHg"),
    ("diastolic", "mm[Hg]", "mmHg"),
    ("blood pressure", "mm[Hg]", "mmHg"),
    ("heart rate", "/min", "/min"),
    ("pulse", "/min", "/min"),
    ("respiratory", "/min", "/min"),
    ("spo2", "%", "%"),
    ("oxygen", "%", "%"),
    ("hemoglobin", "g/dL", "g/dL"),
    ("glucose", "mg/dL", "mg/dL"),
    ("bilirubin", "mg/dL", "mg/dL"),
    ("height", "cm", "cm"),
    ("circumference", "cm", "cm"),
    ("gestational age (days)", "d", "days"),
    ("age in days", "d", "days"),
    ("gestational age", "wk", "weeks"),
)

SECURITY_CONFIDENTIALITY_TAG = {
    "system": "http://terminology.hl7.org/CodeSystem/v3-Confidentiality",
    "code": "R",
    "display": "restricted",
}


def _clean_str(val: Any) -> str:
    if val is None:
        return ""
    s = str(val).strip()
    if s.lower() in ("none", "null", "nan"):
        return ""
    return s


def _encode_if_none_exist_identifier(system: str, value: str) -> str:
    return f"identifier={quote(system, safe='/:')}|{quote(value, safe='')}"


def _ensure_uuid(raw: str, seed: str) -> str:
    candidate = _clean_str(raw)
    if candidate and UUID_RE.match(candidate):
        return candidate.lower()
    return str(uuid.uuid5(uuid.NAMESPACE_URL, seed))


def _normalize_fhir_date(raw: str) -> Optional[str]:
    s = _clean_str(raw)
    if not s:
        return None
    m = re.match(r"^(\d{4}-\d{2}-\d{2})", s)
    if m:
        return m.group(1)
    if FHIR_DATE_RE.match(s):
        return s
    return None


def _normalize_fhir_datetime(raw: str, fallback: Optional[str] = None) -> str:
    s = _clean_str(raw)
    if not s:
        return fallback or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S+00:00")
    if FHIR_DATETIME_RE.match(s):
        return s
    # Convert "YYYY-MM-DD HH:MM:SS" -> "YYYY-MM-DDTHH:MM:SS+00:00"
    m = re.match(r"^(\d{4}-\d{2}-\d{2})[ T](\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?)(Z|[+-]\d{2}:\d{2})?$", s)
    if m:
        date_p, time_p, tz_p = m.group(1), m.group(2), m.group(3)
        if len(time_p) == 5:
            time_p = f"{time_p}:00"
        return f"{date_p}T{time_p}{tz_p or '+00:00'}"
    d = _normalize_fhir_date(s)
    if d:
        return d
    return fallback or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S+00:00")


def _parse_numeric(val: str) -> Optional[float]:
    try:
        # Do not convert leading-zero identifiers/codes like "000123" or phone numbers to float
        if re.match(r"^-?0\d+$", val):
            return None
        if re.match(r"^-?\d+(\.\d+)?$", val):
            return float(val)
    except Exception:
        pass
    return None


def _normalize_gender(raw: str) -> str:
    low = (raw or "").strip().lower()
    if low in ("m", "male"):
        return "male"
    if low in ("f", "female"):
        return "female"
    if low in ("o", "other"):
        return "other"
    return "unknown"


def _parse_standard_code_from_header(header: str) -> Optional[Tuple[str, str]]:
    """Detect optional inline terminology tags like `[CIEL:5085]` or `[LOINC:8480-6]` in column headers."""
    m = re.search(r"\[(CIEL|LOINC|SNOMED-CT|SNOMED|ICD-10|ICD-11):([^\]]+)\]", header, flags=re.IGNORECASE)
    if not m:
        return None
    sys_name = normalize_code_system(m.group(1))
    return (sys_name, m.group(2).strip())


def _infer_observation_category(col_name: str) -> Dict[str, Any]:
    low = (col_name or "").lower()
    if any(k in low for k in VITAL_KEYWORDS):
        code, disp = "vital-signs", "Vital Signs"
    elif any(k in low for k in LAB_KEYWORDS):
        code, disp = "laboratory", "Laboratory"
    else:
        code, disp = "exam", "Exam"
    return {
        "coding": [
            {
                "system": "http://terminology.hl7.org/CodeSystem/observation-category",
                "code": code,
                "display": disp,
            }
        ],
        "text": disp,
    }


def _infer_ucum_unit(col_name: str) -> Optional[Tuple[str, str]]:
    low = (col_name or "").lower()
    for kw, ucum_code, disp in UNIT_HINTS:
        if kw in low:
            return ucum_code, disp
    return None


def _split_pipe_items(raw: Any) -> List[str]:
    s = _clean_str(raw)
    if not s:
        return []
    return [part.strip() for part in re.split(r"\s*\|\s*|\s*;\s*", s) if part.strip()]


def _make_entry(
    resource: Dict[str, Any],
    *,
    bundle_type: str,
    if_none_exist: Optional[str] = None,
) -> Dict[str, Any]:
    rid = str(resource["id"])
    entry: Dict[str, Any] = {
        "fullUrl": f"urn:uuid:{rid}",
        "resource": resource,
    }
    if bundle_type == "transaction":
        req: Dict[str, Any] = {
            "method": "POST",
            "url": resource["resourceType"],
        }
        if if_none_exist:
            req["ifNoneExist"] = if_none_exist
        entry["request"] = req
    return entry


def build_fhir_r4_bundle(
    rows: Sequence[Dict[str, Any]],
    *,
    facility_name: str,
    facility_code: str,
    program_name: str = "",
    bundle_type: str = "transaction",
    actor: str = "imnid-hub",
    terminology_by_field: Optional[Dict[str, Dict[str, Any]]] = None,
    concept_codes_by_column: Optional[Dict[str, List[Tuple[str, str]]]] = None,
) -> Dict[str, Any]:
    """
    Build a strictly validator-clean HL7 FHIR R4 Bundle containing:
      - Organization, Patient, RelatedPerson, Encounter, Observation,
        Condition, MedicationRequest, DiagnosticReport, and Provenance (with SHA-256).

    Complies with FHIR R4 invariants:
      - Valid RFC 4122 UUIDs on every `urn:uuid:` fullUrl
      - Matching `urn:uuid:<uuid>` internal References (§2.36.4.1 offline resolution)
      - No `Bundle.total` on `collection`/`transaction` bundles (invariant bdl-1)
      - `entry.request` with `ifNoneExist` conditional upsert on `transaction` bundles (bdl-3)
      - Strict ISO-8601 dateTime/instant formats, Observation.category, UCUM units, meta.security
    """
    btype = "transaction" if str(bundle_type or "").lower() == "transaction" else "collection"
    now_instant = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S+00:00")
    org_uuid = str(uuid.uuid5(uuid.NAMESPACE_URL, f"imnid:org:{facility_code or facility_name}"))
    org_ref = f"urn:uuid:{org_uuid}"
    mfr_system = "https://mfr.moh.gov.et/facility-code"
    mfr_val = facility_code or facility_name or "UNKNOWN"

    org_res: Dict[str, Any] = {
        "resourceType": "Organization",
        "id": org_uuid,
        "meta": {"security": [SECURITY_CONFIDENTIALITY_TAG]},
        "identifier": [{"system": mfr_system, "value": mfr_val}],
        "active": True,
        "name": facility_name or mfr_val,
    }
    entries: List[Dict[str, Any]] = [
        _make_entry(
            org_res,
            bundle_type=btype,
            if_none_exist=_encode_if_none_exist_identifier(mfr_system, mfr_val),
        )
    ]

    record_id_system = "https://imnid.mohdigitalhealth.gov.et/identifier/record-id"
    related_link_system = "https://imnid.mohdigitalhealth.gov.et/identifier/mother-neonate-link"
    provenance_targets: List[Dict[str, str]] = [{"reference": org_ref}]
    emitted_patient_refs: set = set()
    emitted_related_refs: set = set()

    for idx, row in enumerate(rows):
        if not isinstance(row, dict):
            continue
        record_id = _clean_str(row.get("Record ID")) or _clean_str(row.get("patient_id")) or f"REC-{idx + 1}"
        patient_uuid = _ensure_uuid(
            _clean_str(row.get("patient_uuid")),
            f"imnid:patient:{facility_code}:{record_id}",
        )
        pat_ref = f"urn:uuid:{patient_uuid}"
        mrn = _clean_str(row.get("patient_id")) or record_id
        visit_dt = _normalize_fhir_datetime(_clean_str(row.get("visit_date")), fallback=now_instant[:10])
        mrn_system = f"https://imnid.mohdigitalhealth.gov.et/facility/{facility_code or 'unknown'}/mrn"

        if pat_ref not in emitted_patient_refs:
            emitted_patient_refs.add(pat_ref)
            patient_res: Dict[str, Any] = {
                "resourceType": "Patient",
                "id": patient_uuid,
                "meta": {"security": [SECURITY_CONFIDENTIALITY_TAG]},
                "identifier": [
                    {"system": record_id_system, "value": record_id},
                    {"system": mrn_system, "value": mrn},
                ],
                "active": True,
                "gender": _normalize_gender(_clean_str(row.get("gender"))),
                "managingOrganization": {"reference": org_ref, "display": facility_name},
            }
            first_name = _clean_str(row.get("first_name"))
            family_name = _clean_str(row.get("family_name"))
            if first_name or family_name:
                name_obj: Dict[str, Any] = {}
                if family_name:
                    name_obj["family"] = family_name
                if first_name:
                    name_obj["given"] = [first_name]
                patient_res["name"] = [name_obj]
            birth_date = _normalize_fhir_date(_clean_str(row.get("birth_date")))
            if birth_date:
                patient_res["birthDate"] = birth_date
            phone = _clean_str(row.get("primary_contact"))
            if phone:
                patient_res["telecom"] = [{"system": "phone", "value": phone}]
            address_lines = [
                _clean_str(row.get(k))
                for k in ("address1", "address2", "address3")
                if _clean_str(row.get(k))
            ]
            city = _clean_str(row.get("city_village"))
            district = _clean_str(row.get("county_district"))
            state = _clean_str(row.get("state_province"))
            if address_lines or city or district or state:
                addr_obj: Dict[str, Any] = {}
                if address_lines:
                    addr_obj["line"] = address_lines
                if city:
                    addr_obj["city"] = city
                if district:
                    addr_obj["district"] = district
                if state:
                    addr_obj["state"] = state
                patient_res["address"] = [addr_obj]

            entries.append(
                _make_entry(
                    patient_res,
                    bundle_type=btype,
                    if_none_exist=_encode_if_none_exist_identifier(record_id_system, record_id),
                )
            )
            provenance_targets.append({"reference": pat_ref})

        # Mother-Newborn RelatedPerson link (unique per mother-child pair so twins do not overwrite each other)
        mother_rec = _clean_str(row.get("Mother Record ID") or row.get("mother_record_id") or row.get("mother_mrn"))
        if mother_rec:
            rp_uuid = str(uuid.uuid5(uuid.NAMESPACE_URL, f"imnid:related:{patient_uuid}:{mother_rec}"))
            rp_ref = f"urn:uuid:{rp_uuid}"
            if rp_ref not in emitted_related_refs:
                emitted_related_refs.add(rp_ref)
                pair_key = f"{mother_rec}:{record_id}"
                rp_res: Dict[str, Any] = {
                    "resourceType": "RelatedPerson",
                    "id": rp_uuid,
                    "meta": {"security": [SECURITY_CONFIDENTIALITY_TAG]},
                    "active": True,
                    "patient": {"reference": pat_ref},
                    "identifier": [
                        {"system": record_id_system, "value": mother_rec},
                        {"system": related_link_system, "value": pair_key},
                    ],
                    "relationship": [
                        {
                            "coding": [
                                {
                                    "system": "http://terminology.hl7.org/CodeSystem/v3-RoleCode",
                                    "code": "MTH",
                                    "display": "mother",
                                }
                            ],
                            "text": "Mother",
                        }
                    ],
                }
                entries.append(
                    _make_entry(
                        rp_res,
                        bundle_type=btype,
                        if_none_exist=_encode_if_none_exist_identifier(related_link_system, pair_key),
                    )
                )

        # Encounter resource
        enc_uuid = str(uuid.uuid5(uuid.NAMESPACE_URL, f"imnid:enc:{patient_uuid}:{visit_dt}:{idx}"))
        enc_ref = f"urn:uuid:{enc_uuid}"
        encounter_res: Dict[str, Any] = {
            "resourceType": "Encounter",
            "id": enc_uuid,
            "meta": {"security": [SECURITY_CONFIDENTIALITY_TAG]},
            "status": "finished",
            "class": {
                "system": "http://terminology.hl7.org/CodeSystem/v3-ActCode",
                "code": "IMP",
                "display": "inpatient encounter",
            },
            "subject": {"reference": pat_ref},
            "serviceProvider": {"reference": org_ref, "display": facility_name},
            "period": {"start": visit_dt},
        }
        prog_label = _clean_str(row.get("program")) or program_name
        if prog_label:
            encounter_res["type"] = [{"text": prog_label}]
        entries.append(_make_entry(encounter_res, bundle_type=btype))
        provenance_targets.append({"reference": enc_ref})

        # Condition resources (from diagnoses column)
        for diag_idx, diag_text in enumerate(_split_pipe_items(row.get("diagnoses"))):
            cond_uuid = str(uuid.uuid5(uuid.NAMESPACE_URL, f"imnid:cond:{enc_uuid}:{diag_idx}:{diag_text}"))
            cond_codings = []
            inline_c = _parse_standard_code_from_header(diag_text)
            if inline_c:
                cond_codings.append(
                    {
                        "system": CANONICAL_TO_FHIR_URI.get(inline_c[0], inline_c[0]),
                        "code": inline_c[1],
                        "display": diag_text,
                    }
                )
            cond_res: Dict[str, Any] = {
                "resourceType": "Condition",
                "id": cond_uuid,
                "meta": {"security": [SECURITY_CONFIDENTIALITY_TAG]},
                "clinicalStatus": {
                    "coding": [
                        {
                            "system": "http://terminology.hl7.org/CodeSystem/condition-clinical",
                            "code": "active",
                        }
                    ]
                },
                "verificationStatus": {
                    "coding": [
                        {
                            "system": "http://terminology.hl7.org/CodeSystem/condition-ver-status",
                            "code": "confirmed",
                        }
                    ]
                },
                "category": [
                    {
                        "coding": [
                            {
                                "system": "http://terminology.hl7.org/CodeSystem/condition-category",
                                "code": "encounter-diagnosis",
                                "display": "Encounter Diagnosis",
                            }
                        ]
                    }
                ],
                "code": {"text": diag_text, **({"coding": cond_codings} if cond_codings else {})},
                "subject": {"reference": pat_ref},
                "encounter": {"reference": enc_ref},
                "recordedDate": visit_dt,
            }
            entries.append(_make_entry(cond_res, bundle_type=btype))

        # MedicationRequest resources (from medications / orders columns)
        med_items = _split_pipe_items(row.get("medications"))
        for med_idx, med_text in enumerate(med_items):
            med_uuid = str(uuid.uuid5(uuid.NAMESPACE_URL, f"imnid:med:{enc_uuid}:{med_idx}:{med_text}"))
            med_res: Dict[str, Any] = {
                "resourceType": "MedicationRequest",
                "id": med_uuid,
                "meta": {"security": [SECURITY_CONFIDENTIALITY_TAG]},
                "status": "active",
                "intent": "order",
                "medicationCodeableConcept": {"text": med_text},
                "subject": {"reference": pat_ref},
                "encounter": {"reference": enc_ref},
                "authoredOn": visit_dt,
            }
            entries.append(_make_entry(med_res, bundle_type=btype))

        # DiagnosticReport resources (from lab_results column)
        lab_items = _split_pipe_items(row.get("lab_results"))
        if lab_items:
            dr_uuid = str(uuid.uuid5(uuid.NAMESPACE_URL, f"imnid:dr:{enc_uuid}:labs"))
            dr_res: Dict[str, Any] = {
                "resourceType": "DiagnosticReport",
                "id": dr_uuid,
                "meta": {"security": [SECURITY_CONFIDENTIALITY_TAG]},
                "status": "final",
                "category": [
                    {
                        "coding": [
                            {
                                "system": "http://terminology.hl7.org/CodeSystem/v2-0074",
                                "code": "LAB",
                                "display": "Laboratory",
                            }
                        ]
                    }
                ],
                "code": {"text": "Clinical Laboratory Panel"},
                "subject": {"reference": pat_ref},
                "encounter": {"reference": enc_ref},
                "effectiveDateTime": visit_dt,
                "conclusion": " | ".join(lab_items),
            }
            entries.append(_make_entry(dr_res, bundle_type=btype))

        # Observation resources for clinical fields
        for col_name, raw_val in row.items():
            if col_name in METADATA_ONLY_COLUMNS or str(col_name).startswith("_"):
                continue
            val = _clean_str(raw_val)
            if not val:
                continue
            obs_uuid = str(uuid.uuid5(uuid.NAMESPACE_URL, f"imnid:obs:{enc_uuid}:{col_name}"))
            codings: List[Dict[str, Any]] = []
            seen_codings = set()

            inline_code = _parse_standard_code_from_header(str(col_name))
            if inline_code:
                sys_uri = CANONICAL_TO_FHIR_URI.get(inline_code[0], inline_code[0])
                codings.append({"system": sys_uri, "code": inline_code[1], "display": str(col_name)})
                seen_codings.add((sys_uri, inline_code[1]))

            if concept_codes_by_column and str(col_name) in concept_codes_by_column:
                for sys_name, code_val in concept_codes_by_column[str(col_name)]:
                    sys_uri = CANONICAL_TO_FHIR_URI.get(normalize_code_system(sys_name), sys_name)
                    if code_val and (sys_uri, code_val) not in seen_codings:
                        codings.append({"system": sys_uri, "code": code_val, "display": str(col_name)})
                        seen_codings.add((sys_uri, code_val))

            if terminology_by_field and str(col_name).lower() in terminology_by_field:
                b = terminology_by_field[str(col_name).lower()]
                sys_name = normalize_code_system(b.get("source_system", ""))
                sys_uri = CANONICAL_TO_FHIR_URI.get(sys_name, sys_name)
                cval = str(b.get("source_code") or "").strip()
                if cval and (sys_uri, cval) not in seen_codings:
                    codings.append(
                        {"system": sys_uri, "code": cval, "display": b.get("source_display") or str(col_name)}
                    )

            obs_res: Dict[str, Any] = {
                "resourceType": "Observation",
                "id": obs_uuid,
                "meta": {"security": [SECURITY_CONFIDENTIALITY_TAG]},
                "status": "final",
                "category": [_infer_observation_category(str(col_name))],
                "code": {"text": str(col_name), **({"coding": codings} if codings else {})},
                "subject": {"reference": pat_ref},
                "encounter": {"reference": enc_ref},
                "effectiveDateTime": visit_dt,
            }
            num = _parse_numeric(val)
            if num is not None:
                qty: Dict[str, Any] = {"value": num}
                ucum = _infer_ucum_unit(str(col_name))
                if ucum:
                    qty["unit"] = ucum[1]
                    qty["system"] = "http://unitsofmeasure.org"
                    qty["code"] = ucum[0]
                obs_res["valueQuantity"] = qty
            else:
                obs_res["valueString"] = val

            entries.append(_make_entry(obs_res, bundle_type=btype))

    # Provenance resource (chain-of-custody + SHA-256 payload digest for offline LAN/USB integrity)
    payload_digest = hashlib.sha256(
        json.dumps([e["resource"] for e in entries], sort_keys=True, ensure_ascii=False).encode("utf-8")
    ).hexdigest()
    prov_uuid = str(uuid.uuid5(uuid.NAMESPACE_URL, f"imnid:prov:{org_uuid}:{payload_digest[:16]}"))
    prov_res: Dict[str, Any] = {
        "resourceType": "Provenance",
        "id": prov_uuid,
        "meta": {"security": [SECURITY_CONFIDENTIALITY_TAG]},
        "target": provenance_targets,
        "recorded": now_instant,
        "activity": {
            "coding": [
                {
                    "system": "http://terminology.hl7.org/CodeSystem/v3-DataOperation",
                    "code": "CREATE",
                    "display": "create",
                }
            ],
            "text": f"IMNID Hub FHIR R4 Export (sha256:{payload_digest})",
        },
        "agent": [
            {
                "type": {
                    "coding": [
                        {
                            "system": "http://terminology.hl7.org/CodeSystem/provenance-participant-type",
                            "code": "assembler",
                            "display": "Assembler",
                        }
                    ]
                },
                "who": {"reference": org_ref, "display": f"IMNID Hub ({actor} @ {facility_name})"},
            }
        ],
    }
    entries.append(_make_entry(prov_res, bundle_type=btype))

    # Per HL7 FHIR R4 invariant bdl-1, `total` MUST NOT be present on collection/transaction bundles!
    bundle: Dict[str, Any] = {
        "resourceType": "Bundle",
        "id": str(uuid.uuid4()),
        "meta": {
            "lastUpdated": now_instant,
            "security": [SECURITY_CONFIDENTIALITY_TAG],
        },
        "type": btype,
        "timestamp": now_instant,
        "entry": entries,
    }
    return bundle


# ==============================================================================
# Strict HL7 FHIR R4 Bundle & Resource Validator + OperationOutcome Builder
# ==============================================================================
def build_operation_outcome(issues: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    """Construct a standard HL7 FHIR R4 OperationOutcome resource."""
    formatted = list(issues) if issues else [
        {
            "severity": "information",
            "code": "informational",
            "diagnostics": "All HL7 FHIR R4 structural, invariant, and reference checks passed.",
        }
    ]
    return {
        "resourceType": "OperationOutcome",
        "id": str(uuid.uuid4()),
        "issue": formatted,
    }


def _collect_references(obj: Any, path: str = "") -> List[Tuple[str, str]]:
    refs: List[Tuple[str, str]] = []
    if isinstance(obj, dict):
        if "reference" in obj and isinstance(obj["reference"], str) and obj["reference"].strip():
            refs.append((f"{path}.reference" if path else "reference", obj["reference"].strip()))
        for k, v in obj.items():
            if k == "reference":
                continue
            refs.extend(_collect_references(v, f"{path}.{k}" if path else k))
    elif isinstance(obj, list):
        for i, item in enumerate(obj):
            refs.extend(_collect_references(item, f"{path}[{i}]"))
    return refs


def validate_fhir_r4_bundle(bundle: Dict[str, Any]) -> Dict[str, Any]:
    """
    Validate a FHIR R4 Bundle against HL7 FHIR R4 structural rules, Bundle invariants
    (bdl-1, bdl-3, bdl-5), RFC 4122 urn:uuid fullUrl rules, internal Reference resolution,
    required resource fields, and strict ISO-8601 date/dateTime/instant formats.

    Returns `{valid, errors, warnings, resource_counts, total_entries, operation_outcome}`.
    """
    issues: List[Dict[str, Any]] = []
    resource_counts: Dict[str, int] = {}

    def _add(severity: str, code: str, diag: str, expr: str = "Bundle") -> None:
        issues.append(
            {
                "severity": severity,
                "code": code,
                "diagnostics": diag,
                "expression": [expr],
            }
        )

    if not isinstance(bundle, dict) or bundle.get("resourceType") != "Bundle":
        _add("error", "invalid", "Root resource must be a FHIR R4 Bundle (resourceType='Bundle').")
        return {
            "valid": False,
            "errors": 1,
            "warnings": 0,
            "resource_counts": {},
            "total_entries": 0,
            "operation_outcome": build_operation_outcome(issues),
        }

    btype = str(bundle.get("type") or "")
    valid_types = {
        "document", "message", "transaction", "transaction-response",
        "batch", "batch-response", "history", "searchset", "collection",
    }
    if btype not in valid_types:
        _add("error", "value", f"Invalid Bundle.type '{btype}'.", "Bundle.type")

    # HL7 FHIR R4 invariant bdl-1: total only allowed on searchset or history
    if "total" in bundle and btype not in ("searchset", "history"):
        _add("error", "invariant", f"bdl-1 violation: Bundle.total is not allowed when Bundle.type is '{btype}'.", "Bundle.total")

    ts = bundle.get("timestamp")
    if ts is not None and not FHIR_INSTANT_RE.match(str(ts)):
        _add("error", "value", f"Bundle.timestamp '{ts}' is not a valid FHIR instant.", "Bundle.timestamp")

    entries = bundle.get("entry")
    if not isinstance(entries, list) or len(entries) == 0:
        _add("warning", "incomplete", "Bundle.entry is empty.", "Bundle.entry")
        entries = []

    known_full_urls = set()
    known_relative_refs = set()
    for idx, entry in enumerate(entries):
        if not isinstance(entry, dict):
            _add("error", "structure", f"Bundle.entry[{idx}] must be an object.", f"Bundle.entry[{idx}]")
            continue
        full_url = str(entry.get("fullUrl") or "").strip()
        if full_url:
            if full_url.startswith("urn:uuid:"):
                raw_uuid = full_url[len("urn:uuid:"):]
                if not UUID_RE.match(raw_uuid):
                    _add(
                        "error",
                        "value",
                        f"fullUrl '{full_url}' must contain a valid RFC 4122 UUID.",
                        f"Bundle.entry[{idx}].fullUrl",
                    )
            if full_url in known_full_urls:
                _add(
                    "error",
                    "duplicate",
                    f"Duplicate Bundle entry fullUrl '{full_url}'.",
                    f"Bundle.entry[{idx}].fullUrl",
                )
            known_full_urls.add(full_url)
        res = entry.get("resource")
        if isinstance(res, dict) and res.get("resourceType") and res.get("id"):
            known_relative_refs.add(f"{res['resourceType']}/{res['id']}")

    for idx, entry in enumerate(entries):
        if not isinstance(entry, dict):
            continue
        expr_base = f"Bundle.entry[{idx}]"
        if btype in ("transaction", "batch"):
            req = entry.get("request")
            if not isinstance(req, dict) or not req.get("method") or not req.get("url"):
                _add(
                    "error",
                    "invariant",
                    f"bdl-3 violation: transaction/batch entry[{idx}] requires request.method and request.url.",
                    f"{expr_base}.request",
                )

        res = entry.get("resource")
        if not isinstance(res, dict) or not res.get("resourceType"):
            _add("error", "required", f"Entry {idx} is missing resource.resourceType.", f"{expr_base}.resource")
            continue

        rtype = str(res["resourceType"])
        resource_counts[rtype] = resource_counts.get(rtype, 0) + 1

        # Resource-specific required elements & formats
        if rtype == "Patient":
            if res.get("gender") and res["gender"] not in ("male", "female", "other", "unknown"):
                _add("error", "code-invalid", f"Invalid Patient.gender '{res['gender']}'.", f"{expr_base}.resource.gender")
            if res.get("birthDate") and not FHIR_DATE_RE.match(str(res["birthDate"])):
                _add("error", "value", f"Invalid Patient.birthDate '{res['birthDate']}'.", f"{expr_base}.resource.birthDate")
        elif rtype == "Organization":
            if not res.get("name") and not res.get("identifier"):
                _add("error", "invariant", "org-1 violation: Organization must have a name or identifier.", f"{expr_base}.resource")
        elif rtype == "RelatedPerson":
            if not res.get("patient"):
                _add("error", "required", "RelatedPerson.patient is required.", f"{expr_base}.resource.patient")
        elif rtype == "Encounter":
            for req_f in ("status", "class"):
                if not res.get(req_f):
                    _add("error", "required", f"Encounter.{req_f} is required.", f"{expr_base}.resource.{req_f}")
            pstart = (res.get("period") or {}).get("start")
            if pstart and not FHIR_DATETIME_RE.match(str(pstart)):
                _add("error", "value", f"Invalid Encounter.period.start '{pstart}'.", f"{expr_base}.resource.period.start")
        elif rtype == "Observation":
            for req_f in ("status", "code"):
                if not res.get(req_f):
                    _add("error", "required", f"Observation.{req_f} is required.", f"{expr_base}.resource.{req_f}")
            eff = res.get("effectiveDateTime")
            if eff and not FHIR_DATETIME_RE.match(str(eff)):
                _add("error", "value", f"Invalid Observation.effectiveDateTime '{eff}'.", f"{expr_base}.resource.effectiveDateTime")
            code_obj = res.get("code") or {}
            if not code_obj.get("coding"):
                _add("warning", "code-invalid", f"Observation '{code_obj.get('text')}' has free-text code without standard coding.", f"{expr_base}.resource.code")
        elif rtype == "Condition":
            if not res.get("subject"):
                _add("error", "required", "Condition.subject is required.", f"{expr_base}.resource.subject")
        elif rtype == "MedicationRequest":
            for req_f in ("status", "intent", "subject"):
                if not res.get(req_f):
                    _add("error", "required", f"MedicationRequest.{req_f} is required.", f"{expr_base}.resource.{req_f}")
            if not res.get("medicationCodeableConcept") and not res.get("medicationReference"):
                _add("error", "required", "MedicationRequest.medication[x] is required.", f"{expr_base}.resource")
        elif rtype == "DiagnosticReport":
            for req_f in ("status", "code"):
                if not res.get(req_f):
                    _add("error", "required", f"DiagnosticReport.{req_f} is required.", f"{expr_base}.resource.{req_f}")
        elif rtype == "Provenance":
            for req_f in ("target", "recorded", "agent"):
                if not res.get(req_f):
                    _add("error", "required", f"Provenance.{req_f} is required.", f"{expr_base}.resource.{req_f}")
            rec = res.get("recorded")
            if rec and not FHIR_INSTANT_RE.match(str(rec)):
                _add("error", "value", f"Invalid Provenance.recorded instant '{rec}'.", f"{expr_base}.resource.recorded")

        # Reference integrity check (FHIR R4 §2.36.4.1)
        for ref_path, ref_val in _collect_references(res, f"{expr_base}.resource"):
            if ref_val.startswith(("http://", "https://", "#")):
                continue
            if ref_val.startswith("urn:uuid:"):
                if ref_val not in known_full_urls:
                    _add("error", "not-found", f"Unresolved internal Bundle reference '{ref_val}'.", ref_path)
            elif "/" in ref_val:
                if ref_val not in known_relative_refs:
                    _add("error", "not-found", f"Unresolved relative reference '{ref_val}'.", ref_path)
                elif any(u.startswith("urn:uuid:") for u in known_full_urls):
                    _add(
                        "error",
                        "invariant",
                        f"Reference '{ref_val}' uses relative syntax inside a urn:uuid Bundle; must use matching urn:uuid: fullUrl.",
                        ref_path,
                    )

    errors = sum(1 for i in issues if i["severity"] in ("fatal", "error"))
    warnings = sum(1 for i in issues if i["severity"] == "warning")
    return {
        "valid": errors == 0,
        "fhir_version": FHIR_R4_VERSION,
        "bundle_type": btype,
        "errors": errors,
        "warnings": warnings,
        "total_entries": len(entries),
        "resource_counts": resource_counts,
        "operation_outcome": build_operation_outcome(issues),
    }


# ==============================================================================
# FHIR R4 Bundle -> Structured Rows Reader (for Offline LAN Transform from JSON)
# ==============================================================================
def fhir_bundle_to_export_rows(bundle: Dict[str, Any]) -> Tuple[List[str], List[Dict[str, str]]]:
    """
    Parse an HL7 FHIR R4 Bundle (resolving urn:uuid: and relative References across
    Organization, Patient, RelatedPerson, Encounter, Observation, Condition,
    MedicationRequest, and DiagnosticReport) into structured rows consumable by the
    IMNID Transform pipeline.
    """
    if not isinstance(bundle, dict) or bundle.get("resourceType") != "Bundle":
        raise ValueError("Input JSON is not a valid HL7 FHIR R4 Bundle.")

    by_ref: Dict[str, Dict[str, Any]] = {}
    patients: List[Tuple[str, Dict[str, Any]]] = []
    encounters_by_pat: Dict[str, List[Tuple[str, Dict[str, Any]]]] = {}
    obs_by_pat: Dict[str, List[Dict[str, Any]]] = {}
    conds_by_pat: Dict[str, List[Dict[str, Any]]] = {}
    meds_by_pat: Dict[str, List[Dict[str, Any]]] = {}
    drs_by_pat: Dict[str, List[Dict[str, Any]]] = {}
    related_by_pat: Dict[str, List[Dict[str, Any]]] = {}

    def _canonical_ref(entry: Dict[str, Any], res: Dict[str, Any]) -> str:
        fu = _clean_str(entry.get("fullUrl"))
        if fu:
            return fu
        return f"{res.get('resourceType')}/{res.get('id')}"

    for entry in bundle.get("entry") or []:
        if not isinstance(entry, dict):
            continue
        res = entry.get("resource")
        if not isinstance(res, dict) or not res.get("resourceType"):
            continue
        cref = _canonical_ref(entry, res)
        by_ref[cref] = res
        if res.get("id"):
            by_ref[f"{res['resourceType']}/{res['id']}"] = res
            by_ref[f"urn:uuid:{res['id']}"] = res

    def _resolve_pat_key(ref_obj: Optional[Dict[str, Any]]) -> str:
        raw_r = _clean_str((ref_obj or {}).get("reference"))
        target = by_ref.get(raw_r)
        if target and target.get("id"):
            return str(target["id"])
        return raw_r.replace("urn:uuid:", "").replace("Patient/", "")

    for entry in bundle.get("entry") or []:
        if not isinstance(entry, dict):
            continue
        res = entry.get("resource")
        if not isinstance(res, dict):
            continue
        rt = res.get("resourceType")
        if rt == "Patient":
            patients.append((str(res.get("id") or ""), res))
        elif rt == "Encounter":
            pk = _resolve_pat_key(res.get("subject"))
            encounters_by_pat.setdefault(pk, []).append((_canonical_ref(entry, res), res))
        elif rt == "Observation":
            pk = _resolve_pat_key(res.get("subject"))
            obs_by_pat.setdefault(pk, []).append(res)
        elif rt == "Condition":
            pk = _resolve_pat_key(res.get("subject"))
            conds_by_pat.setdefault(pk, []).append(res)
        elif rt == "MedicationRequest":
            pk = _resolve_pat_key(res.get("subject"))
            meds_by_pat.setdefault(pk, []).append(res)
        elif rt == "DiagnosticReport":
            pk = _resolve_pat_key(res.get("subject"))
            drs_by_pat.setdefault(pk, []).append(res)
        elif rt == "RelatedPerson":
            pk = _resolve_pat_key(res.get("patient"))
            related_by_pat.setdefault(pk, []).append(res)

    rows: List[Dict[str, str]] = []
    header_order: List[str] = []
    seen_headers = set()

    def _track_col(col: str) -> None:
        if col not in seen_headers:
            seen_headers.add(col)
            header_order.append(col)

    base_cols = [
        "patient_uuid", "patient_display", "patient_id", "org_unit", "Record ID", "program",
        "first_name", "family_name", "gender", "birth_date", "primary_contact",
        "address1", "city_village", "county_district", "state_province",
        "visit_date", "diagnoses", "lab_results", "medications",
    ]
    for c in base_cols:
        _track_col(c)

    for pid, pat in patients:
        org_ref = _clean_str((pat.get("managingOrganization") or {}).get("reference"))
        org_res = by_ref.get(org_ref) or {}
        org_unit = ""
        for ident in org_res.get("identifier") or []:
            if isinstance(ident, dict) and ident.get("value"):
                if "facility-code" in _clean_str(ident.get("system")).lower():
                    org_unit = _clean_str(ident["value"])
                    break
                if not org_unit:
                    org_unit = _clean_str(ident["value"])
        if not org_unit:
            org_unit = _clean_str(org_res.get("name")) or _clean_str((pat.get("managingOrganization") or {}).get("display"))
        rec_id = ""
        mrn = ""
        for ident in pat.get("identifier") or []:
            sys_v = _clean_str(ident.get("system")).lower()
            val_v = _clean_str(ident.get("value"))
            if not val_v:
                continue
            if "record-id" in sys_v and not rec_id:
                rec_id = val_v
            elif "mrn" in sys_v and not mrn:
                mrn = val_v
            elif not rec_id:
                rec_id = val_v
        if not mrn:
            mrn = rec_id

        names = pat.get("name") or []
        first_name = _clean_str(((names[0].get("given") or [""])[0]) if names else "")
        family_name = _clean_str(names[0].get("family") if names else "")
        telecom = pat.get("telecom") or []
        phone = _clean_str(telecom[0].get("value") if telecom else "")
        addrs = pat.get("address") or []
        addr0 = addrs[0] if addrs else {}

        mother_rec_val = ""
        for rp in related_by_pat.get(pid) or []:
            for ident in rp.get("identifier") or []:
                if isinstance(ident, dict) and ident.get("value"):
                    sys_v = _clean_str(ident.get("system")).lower()
                    if "mother-neonate-link" in sys_v:
                        continue
                    mother_rec_val = _clean_str(ident["value"])
                    break
            if mother_rec_val:
                break

        encs = encounters_by_pat.get(pid) or [("", {})]
        pat_obs_all = obs_by_pat.get(pid) or []
        pat_conds_all = conds_by_pat.get(pid) or []
        pat_meds_all = meds_by_pat.get(pid) or []
        pat_drs_all = drs_by_pat.get(pid) or []

        def _matches_enc(res_obj: Dict[str, Any], enc_ref_key: str, enc_id: str, single_enc: bool) -> bool:
            if single_enc or not enc_ref_key:
                return True
            ref_str = _clean_str((res_obj.get("encounter") or {}).get("reference"))
            if not ref_str:
                return True
            return ref_str == enc_ref_key or (enc_id and ref_str in (f"urn:uuid:{enc_id}", f"Encounter/{enc_id}"))

        single_enc = len(encs) <= 1
        for enc_ref_key, enc_obj in encs:
            enc_id = _clean_str(enc_obj.get("id"))
            visit_date = _clean_str((enc_obj.get("period") or {}).get("start"))
            prog_name = ""
            for t in enc_obj.get("type") or []:
                if isinstance(t, dict) and t.get("text"):
                    prog_name = _clean_str(t["text"])
                    break

            enc_conds = [c for c in pat_conds_all if _matches_enc(c, enc_ref_key, enc_id, single_enc)]
            enc_drs = [dr for dr in pat_drs_all if _matches_enc(dr, enc_ref_key, enc_id, single_enc)]
            enc_meds = [m for m in pat_meds_all if _matches_enc(m, enc_ref_key, enc_id, single_enc)]
            enc_obs = [o for o in pat_obs_all if _matches_enc(o, enc_ref_key, enc_id, single_enc)]

            row: Dict[str, str] = {
                "patient_uuid": pid,
                "patient_display": f"{first_name} {family_name}".strip() or rec_id,
                "patient_id": mrn,
                "org_unit": org_unit,
                "Record ID": rec_id,
                "program": prog_name,
                "first_name": first_name,
                "family_name": family_name,
                "gender": _clean_str(pat.get("gender")),
                "birth_date": _clean_str(pat.get("birthDate")),
                "primary_contact": phone,
                "address1": _clean_str((addr0.get("line") or [""])[0]),
                "city_village": _clean_str(addr0.get("city")),
                "county_district": _clean_str(addr0.get("district")),
                "state_province": _clean_str(addr0.get("state")),
                "visit_date": visit_date[:10] if visit_date else "",
                "diagnoses": " | ".join(
                    _clean_str((c.get("code") or {}).get("text"))
                    for c in enc_conds
                    if _clean_str((c.get("code") or {}).get("text"))
                ),
                "lab_results": " | ".join(
                    _clean_str(dr.get("conclusion"))
                    for dr in enc_drs
                    if _clean_str(dr.get("conclusion"))
                ),
                "medications": " | ".join(
                    _clean_str((m.get("medicationCodeableConcept") or {}).get("text"))
                    for m in enc_meds
                    if _clean_str((m.get("medicationCodeableConcept") or {}).get("text"))
                ),
            }

            if mother_rec_val:
                _track_col("Mother Record ID")
                row["Mother Record ID"] = mother_rec_val

            for obs in enc_obs:
                code_obj = obs.get("code") or {}
                col = _clean_str(code_obj.get("text"))
                if not col:
                    codings = code_obj.get("coding") or []
                    if codings:
                        col = _clean_str(codings[0].get("display") or codings[0].get("code"))
                if not col:
                    continue
                val = ""
                if "valueQuantity" in obs and isinstance(obs["valueQuantity"], dict):
                    v = obs["valueQuantity"].get("value")
                    val = str(int(v)) if isinstance(v, float) and v.is_integer() else str(v)
                elif "valueString" in obs:
                    val = _clean_str(obs["valueString"])
                elif "valueCodeableConcept" in obs and isinstance(obs["valueCodeableConcept"], dict):
                    vcc = obs["valueCodeableConcept"]
                    val = _clean_str(vcc.get("text")) or _clean_str(((vcc.get("coding") or [{}])[0]).get("display"))
                elif "valueBoolean" in obs:
                    val = "Yes" if obs["valueBoolean"] else "No"
                elif "valueDateTime" in obs:
                    val = _clean_str(obs["valueDateTime"])
                if val:
                    _track_col(col)
                    if row.get(col) and val not in [p.strip() for p in row[col].split("|")]:
                        row[col] = f"{row[col]} | {val}"
                    elif not row.get(col):
                        row[col] = val

            rows.append(row)

    return header_order, rows


def chunk_fhir_transaction_bundle(
    bundle: Dict[str, Any],
    *,
    max_patients: int = 25,
) -> List[Dict[str, Any]]:
    """
    Split a large FHIR R4 transaction Bundle into self-contained patient-scoped sub-bundles
    (each including the shared Organization and all dependent Encounter/Observation/Condition/
    MedicationRequest/DiagnosticReport/RelatedPerson entries) so 1,000+ patient SHR pushes
    never hit server timeouts or HTTP body size limits.
    """
    entries = list(bundle.get("entry") or [])
    patient_entries = [
        e for e in entries
        if isinstance(e, dict) and (e.get("resource") or {}).get("resourceType") == "Patient"
    ]
    if len(patient_entries) <= max(1, int(max_patients)):
        return [bundle]

    org_entries = [
        e for e in entries
        if isinstance(e, dict) and (e.get("resource") or {}).get("resourceType") == "Organization"
    ]
    pat_ref_to_entries: Dict[str, List[Dict[str, Any]]] = {}
    ordered_pat_refs: List[str] = []
    other_entries: List[Dict[str, Any]] = []

    for e in patient_entries:
        fu = _clean_str(e.get("fullUrl")) or f"Patient/{(e.get('resource') or {}).get('id', '')}"
        ordered_pat_refs.append(fu)
        pat_ref_to_entries[fu] = [e]

    for e in entries:
        if not isinstance(e, dict):
            continue
        res = e.get("resource") or {}
        rt = res.get("resourceType")
        if rt in ("Organization", "Patient", "Provenance"):
            continue
        ref = ""
        if rt == "RelatedPerson":
            ref = _clean_str((res.get("patient") or {}).get("reference"))
        else:
            ref = _clean_str((res.get("subject") or {}).get("reference"))
        if ref in pat_ref_to_entries:
            pat_ref_to_entries[ref].append(e)
        else:
            other_entries.append(e)

    chunks: List[Dict[str, Any]] = []
    step = max(1, int(max_patients))
    for i in range(0, len(ordered_pat_refs), step):
        batch_refs = ordered_pat_refs[i:i + step]
        sub_entries: List[Dict[str, Any]] = list(org_entries)
        for pr in batch_refs:
            sub_entries.extend(pat_ref_to_entries.get(pr, []))
        if i == 0 and other_entries:
            sub_entries.extend(other_entries)
        sub_bundle: Dict[str, Any] = {
            "resourceType": "Bundle",
            "id": str(uuid.uuid4()),
            "meta": bundle.get("meta") or {"security": [SECURITY_CONFIDENTIALITY_TAG]},
            "type": bundle.get("type", "transaction"),
            "timestamp": bundle.get("timestamp") or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S+00:00"),
            "entry": sub_entries,
        }
        chunks.append(sub_bundle)
    return chunks or [bundle]


def latest_fhir_bundle_pointer() -> Path:
    return settings.checkpoints_dir / "latest_fhir_bundle.json"


def _extract_bundle_facility_code(bundle: Dict[str, Any]) -> str:
    for entry in bundle.get("entry") or []:
        res = entry.get("resource") if isinstance(entry, dict) else None
        if isinstance(res, dict) and res.get("resourceType") == "Organization":
            for ident in res.get("identifier") or []:
                if isinstance(ident, dict) and ident.get("value"):
                    return _clean_str(ident["value"])
            return _clean_str(res.get("name"))
    return ""


def write_fhir_r4_bundle(bundle: Dict[str, Any], output_path: Path, facility_code: str = "") -> Path:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    rendered = json.dumps(bundle, indent=2, ensure_ascii=False)
    output_path.write_text(rendered, encoding="utf-8")
    validation = validate_fhir_r4_bundle(bundle)
    resolved_fac = (facility_code or "").strip() or _extract_bundle_facility_code(bundle)
    try:
        ptr = latest_fhir_bundle_pointer()
        ptr.parent.mkdir(parents=True, exist_ok=True)
        ptr.write_text(
            json.dumps(
                {
                    "bundle_path": str(output_path),
                    "bundle_id": bundle.get("id"),
                    "bundle_type": bundle.get("type"),
                    "facility_code": resolved_fac,
                    "total_resources": len(bundle.get("entry") or []),
                    "resource_counts": validation.get("resource_counts", {}),
                    "valid": validation.get("valid", False),
                    "errors": validation.get("errors", 0),
                    "warnings": validation.get("warnings", 0),
                    "timestamp": bundle.get("timestamp"),
                },
                indent=2,
            ),
            encoding="utf-8",
        )
    except Exception:
        pass
    return output_path


def write_fhir_ndjson_zip(bundle: Dict[str, Any], zip_path: Path) -> Path:
    """Export a FHIR R4 Bundle as official Bulk Data NDJSON files grouped by resourceType in a .zip archive."""
    grouped: Dict[str, List[str]] = {}
    for entry in bundle.get("entry") or []:
        res = entry.get("resource") if isinstance(entry, dict) else None
        if isinstance(res, dict) and res.get("resourceType"):
            grouped.setdefault(str(res["resourceType"]), []).append(json.dumps(res, ensure_ascii=False))

    zip_path.parent.mkdir(parents=True, exist_ok=True)
    manifest = {
        "transactionTime": bundle.get("timestamp") or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S+00:00"),
        "requiresAccessToken": False,
        "output": [
            {"type": rtype, "url": f"{rtype}.ndjson", "count": len(lines)}
            for rtype, lines in sorted(grouped.items())
        ],
    }
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("manifest.json", json.dumps(manifest, indent=2))
        for rtype, lines in sorted(grouped.items()):
            zf.writestr(f"{rtype}.ndjson", "\n".join(lines) + "\n")
    return zip_path


def build_capability_statement(base_url: str = "") -> Dict[str, Any]:
    """Return a valid HL7 FHIR R4 CapabilityStatement describing IMNID Hub's FHIR R4 capabilities."""
    now_instant = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S+00:00")
    return {
        "resourceType": "CapabilityStatement",
        "id": "imnid-hub-fhir-r4-mediator",
        "url": f"{base_url.rstrip('/')}/api/v1/interop/fhir/metadata" if base_url else "https://imnid.mohdigitalhealth.gov.et/fhir/metadata",
        "version": "1.3.0",
        "name": "IMNIDHubFHIRR4Mediator",
        "title": "IMNID Hub HL7 FHIR R4 Interoperability Mediator CapabilityStatement",
        "status": "active",
        "experimental": False,
        "date": now_instant,
        "publisher": "IMNID Hub Interoperability Team",
        "kind": "instance",
        "software": {"name": "IMNID Hub", "version": "1.3.0"},
        "fhirVersion": FHIR_R4_VERSION,
        "format": ["application/fhir+json", "application/fhir+ndjson"],
        "rest": [
            {
                "mode": "server",
                "documentation": "FHIR R4 Bundle exchange, ConceptMap terminology, AuditEvent export, and OperationOutcome validation.",
                "resource": [
                    {"type": rt, "interaction": [{"code": "read"}, {"code": "search-type"}]}
                    for rt in (
                        "Organization", "Patient", "RelatedPerson", "Encounter",
                        "Observation", "Condition", "MedicationRequest", "DiagnosticReport",
                        "Provenance", "ConceptMap", "AuditEvent",
                    )
                ],
                "interaction": [{"code": "transaction"}],
                "operation": [
                    {"name": "validate", "definition": "http://hl7.org/fhir/OperationDefinition/Resource-validate"}
                ],
            }
        ],
    }


def audit_logs_to_fhir_bundle(audit_logs: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    """Convert OpenHIM audit log rows into a standards-compliant HL7 FHIR R4 AuditEvent Bundle."""
    now_instant = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S+00:00")
    entries: List[Dict[str, Any]] = []
    for log in audit_logs:
        aid = str(uuid.uuid5(uuid.NAMESPACE_URL, f"imnid:audit:{log.get('id')}:{log.get('transaction_id')}"))
        recorded = _normalize_fhir_datetime(_clean_str(log.get("created_at")), fallback=now_instant)
        if not FHIR_INSTANT_RE.match(recorded):
            recorded = now_instant
        status_code = int(log.get("status_code") or 200)
        outcome = "0" if status_code < 400 else ("4" if status_code < 500 else "8")
        ae = {
            "resourceType": "AuditEvent",
            "id": aid,
            "type": {
                "system": "http://terminology.hl7.org/CodeSystem/audit-event-type",
                "code": "rest",
                "display": "RESTful Operation",
            },
            "action": "R" if str(log.get("method") or "GET").upper() == "GET" else "E",
            "recorded": recorded,
            "outcome": outcome,
            "outcomeDesc": f"HTTP {status_code} ({log.get('duration_ms', 0)} ms)",
            "agent": [
                {
                    "name": _clean_str(log.get("actor") or log.get("client_id") or "anonymous"),
                    "requestor": True,
                }
            ],
            "source": {
                "observer": {"display": "IMNID Hub OpenHIM Mediator"},
            },
            "entity": [
                {
                    "name": f"{log.get('method', 'GET')} {log.get('path', '')}",
                    "description": f"tx={log.get('transaction_id', '')}",
                }
            ],
        }
        entries.append({"fullUrl": f"urn:uuid:{aid}", "resource": ae})

    return {
        "resourceType": "Bundle",
        "id": str(uuid.uuid4()),
        "type": "collection",
        "timestamp": now_instant,
        "entry": entries,
    }
