from __future__ import annotations

import json
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from backend.core.config import settings
from backend.modules.interop.terminology import CANONICAL_TO_FHIR_URI, normalize_code_system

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
}


def _clean_str(val: Any) -> str:
    return str(val or "").strip()


def _parse_numeric(val: str) -> Optional[float]:
    try:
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


def build_fhir_r4_bundle(
    rows: Sequence[Dict[str, Any]],
    *,
    facility_name: str,
    facility_code: str,
    program_name: str = "",
    bundle_type: str = "collection",
    terminology_by_field: Optional[Dict[str, Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """
    Build a canonical HL7 FHIR R4 Bundle (Organization + Patient + RelatedPerson + Encounter + Observation)
    from extracted OpenMRS 2.x (Bahmni) or OpenMRS 3.x clinical rows.
    """
    now_iso = datetime.now(timezone.utc).isoformat()
    org_id = f"org-{re.sub(r'[^a-zA-Z0-9_-]', '', facility_code or 'facility').lower() or 'facility'}"

    entries: List[Dict[str, Any]] = [
        {
            "fullUrl": f"urn:uuid:{org_id}",
            "resource": {
                "resourceType": "Organization",
                "id": org_id,
                "identifier": [
                    {
                        "system": "https://mfr.moh.gov.et/facility-code",
                        "value": facility_code or facility_name,
                    }
                ],
                "active": True,
                "name": facility_name,
            },
        }
    ]

    for idx, row in enumerate(rows):
        if not isinstance(row, dict):
            continue
        patient_uuid = _clean_str(row.get("patient_uuid")) or str(uuid.uuid5(uuid.NAMESPACE_URL, f"{facility_code}:{idx}:{row.get('Record ID')}"))
        record_id = _clean_str(row.get("Record ID")) or _clean_str(row.get("patient_id")) or patient_uuid
        mrn = _clean_str(row.get("patient_id")) or record_id
        visit_date = _clean_str(row.get("visit_date")) or now_iso[:10]

        patient_res: Dict[str, Any] = {
            "resourceType": "Patient",
            "id": patient_uuid,
            "identifier": [
                {
                    "system": "https://imnid.mohdigitalhealth.gov.et/identifier/record-id",
                    "value": record_id,
                },
                {
                    "system": f"https://imnid.mohdigitalhealth.gov.et/facility/{facility_code or 'unknown'}/mrn",
                    "value": mrn,
                },
            ],
            "active": True,
            "gender": _normalize_gender(_clean_str(row.get("gender"))),
            "managingOrganization": {"reference": f"Organization/{org_id}", "display": facility_name},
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
        birth_date = _clean_str(row.get("birth_date"))
        if birth_date:
            patient_res["birthDate"] = birth_date[:10]
        phone = _clean_str(row.get("primary_contact"))
        if phone:
            patient_res["telecom"] = [{"system": "phone", "value": phone}]

        entries.append({"fullUrl": f"urn:uuid:{patient_uuid}", "resource": patient_res})

        # Mother-Newborn RelatedPerson link if available
        mother_rec = _clean_str(row.get("Mother Record ID") or row.get("mother_record_id") or row.get("mother_mrn"))
        if mother_rec:
            rp_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f"rel:{patient_uuid}:{mother_rec}"))
            entries.append(
                {
                    "fullUrl": f"urn:uuid:{rp_id}",
                    "resource": {
                        "resourceType": "RelatedPerson",
                        "id": rp_id,
                        "patient": {"reference": f"Patient/{patient_uuid}"},
                        "identifier": [
                            {
                                "system": "https://imnid.mohdigitalhealth.gov.et/identifier/record-id",
                                "value": mother_rec,
                            }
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
                    },
                }
            )

        # Encounter resource
        enc_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f"enc:{patient_uuid}:{visit_date}:{idx}"))
        encounter_res: Dict[str, Any] = {
            "resourceType": "Encounter",
            "id": enc_id,
            "status": "finished",
            "class": {
                "system": "http://terminology.hl7.org/CodeSystem/v3-ActCode",
                "code": "IMP",
                "display": "inpatient encounter",
            },
            "subject": {"reference": f"Patient/{patient_uuid}"},
            "serviceProvider": {"reference": f"Organization/{org_id}", "display": facility_name},
            "period": {"start": visit_date},
        }
        if program_name:
            encounter_res["type"] = [{"text": program_name}]
        entries.append({"fullUrl": f"urn:uuid:{enc_id}", "resource": encounter_res})

        # Observation resources for clinical fields
        for col_name, raw_val in row.items():
            if col_name in METADATA_ONLY_COLUMNS or str(col_name).startswith("_"):
                continue
            val = _clean_str(raw_val)
            if not val:
                continue
            obs_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f"obs:{enc_id}:{col_name}"))
            codings: List[Dict[str, Any]] = []
            inline_code = _parse_standard_code_from_header(str(col_name))
            if inline_code:
                sys_name, code_val = inline_code
                codings.append(
                    {
                        "system": CANONICAL_TO_FHIR_URI.get(sys_name, sys_name),
                        "code": code_val,
                        "display": str(col_name),
                    }
                )
            elif terminology_by_field and str(col_name).lower() in terminology_by_field:
                b = terminology_by_field[str(col_name).lower()]
                sys_name = normalize_code_system(b.get("source_system", ""))
                codings.append(
                    {
                        "system": CANONICAL_TO_FHIR_URI.get(sys_name, sys_name),
                        "code": b["source_code"],
                        "display": b.get("source_display") or str(col_name),
                    }
                )

            obs_res: Dict[str, Any] = {
                "resourceType": "Observation",
                "id": obs_id,
                "status": "final",
                "code": {"text": str(col_name), **({"coding": codings} if codings else {})},
                "subject": {"reference": f"Patient/{patient_uuid}"},
                "encounter": {"reference": f"Encounter/{enc_id}"},
                "effectiveDateTime": visit_date,
            }
            num = _parse_numeric(val)
            if num is not None:
                obs_res["valueQuantity"] = {"value": num}
            else:
                obs_res["valueString"] = val

            entries.append({"fullUrl": f"urn:uuid:{obs_id}", "resource": obs_res})

    return {
        "resourceType": "Bundle",
        "id": str(uuid.uuid4()),
        "meta": {
            "lastUpdated": now_iso,
            "profile": ["http://hl7.org/fhir/StructureDefinition/Bundle"],
        },
        "type": bundle_type,
        "timestamp": now_iso,
        "total": len(entries),
        "entry": entries,
    }


def latest_fhir_bundle_pointer() -> Path:
    return settings.checkpoints_dir / "latest_fhir_bundle.json"


def write_fhir_r4_bundle(bundle: Dict[str, Any], output_path: Path) -> Path:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    rendered = json.dumps(bundle, indent=2, ensure_ascii=False)
    output_path.write_text(rendered, encoding="utf-8")
    try:
        ptr = latest_fhir_bundle_pointer()
        ptr.parent.mkdir(parents=True, exist_ok=True)
        ptr.write_text(
            json.dumps(
                {
                    "bundle_path": str(output_path),
                    "bundle_id": bundle.get("id"),
                    "total_resources": bundle.get("total", 0),
                    "timestamp": bundle.get("timestamp"),
                },
                indent=2,
            ),
            encoding="utf-8",
        )
    except Exception:
        pass
    return output_path
