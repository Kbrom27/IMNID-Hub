from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Optional, Tuple, Union

import requests

from backend.core.config import settings
from backend.core.database import get_db_connection
from backend.core.tls import request_with_tls_fallback, resolve_tls_verify

logger = logging.getLogger("imnid.interop.terminology")

SYSTEM_URI_TO_CANONICAL = {
    "http://snomed.info/sct": "SNOMED-CT",
    "snomed": "SNOMED-CT",
    "snomed-ct": "SNOMED-CT",
    "snomed ct": "SNOMED-CT",
    "http://loinc.org": "LOINC",
    "loinc": "LOINC",
    "http://hl7.org/fhir/sid/icd-10": "ICD-10",
    "http://hl7.org/fhir/sid/icd-10-cm": "ICD-10",
    "icd-10": "ICD-10",
    "icd-10-who": "ICD-10",
    "http://id.who.int/icd/release/11/mms": "ICD-11",
    "icd-11": "ICD-11",
    "ciel": "CIEL",
    "https://openconceptlab.org/orgs/ciel/sources/ciel": "CIEL",
    "http://openconceptlab.org/orgs/ciel/sources/ciel": "CIEL",
}

CANONICAL_TO_FHIR_URI = {
    "SNOMED-CT": "http://snomed.info/sct",
    "LOINC": "http://loinc.org",
    "ICD-10": "http://hl7.org/fhir/sid/icd-10",
    "ICD-11": "http://id.who.int/icd/release/11/mms",
    "CIEL": "https://openconceptlab.org/orgs/CIEL/sources/CIEL",
}


def normalize_code_system(system: str) -> str:
    raw = (system or "").strip()
    if not raw:
        return "LOCAL"
    low = raw.lower().rstrip("/")
    if low in SYSTEM_URI_TO_CANONICAL:
        return SYSTEM_URI_TO_CANONICAL[low]
    if "ciel" in low:
        return "CIEL"
    if "snomed" in low:
        return "SNOMED-CT"
    if "loinc" in low:
        return "LOINC"
    if "icd-11" in low or "icd/release/11" in low:
        return "ICD-11"
    if "icd-10" in low or "icd10" in low:
        return "ICD-10"
    return raw.upper()


def extract_openmrs_concept_codes(concept_obj: Optional[Dict[str, Any]]) -> List[Tuple[str, str]]:
    """Extract standard terminology (system, code) pairs from an OpenMRS REST concept or FHIR CodeableConcept."""
    if not isinstance(concept_obj, dict):
        return []
    codes: List[Tuple[str, str]] = []
    seen = set()

    # FHIR CodeableConcept.coding
    for coding in concept_obj.get("coding") or []:
        if not isinstance(coding, dict):
            continue
        sys_name = normalize_code_system(str(coding.get("system") or ""))
        code = str(coding.get("code") or "").strip()
        if code and (sys_name, code) not in seen:
            seen.add((sys_name, code))
            codes.append((sys_name, code))

    # OpenMRS REST concept.mappings
    for m in concept_obj.get("mappings") or []:
        if not isinstance(m, dict):
            continue
        ref = m.get("conceptReferenceTerm") or {}
        if isinstance(ref, dict):
            src = ref.get("conceptSource") or {}
            src_name = src.get("name") if isinstance(src, dict) else str(src or "")
            code = str(ref.get("code") or "").strip()
            if code:
                sys_name = normalize_code_system(src_name)
                if (sys_name, code) not in seen:
                    seen.add((sys_name, code))
                    codes.append((sys_name, code))
        else:
            display = str(m.get("display") or "").strip()
            if ":" in display:
                left, right = display.split(":", 1)
                sys_name = normalize_code_system(left)
                code = right.strip().split()[0]
                if code and (sys_name, code) not in seen:
                    seen.add((sys_name, code))
                    codes.append((sys_name, code))

    return codes


def upsert_terminology_binding(
    *,
    source_system: str,
    source_code: str,
    dhis2_data_element_uid: str,
    source_display: str = "",
    dhis2_stage: str = "",
    dhis2_field_name: str = "",
    value_map: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    norm_sys = normalize_code_system(source_system)
    clean_code = str(source_code or "").strip()
    clean_uid = str(dhis2_data_element_uid or "").strip()
    if not clean_code or not clean_uid:
        raise ValueError("source_code and dhis2_data_element_uid are required.")
    now = datetime.now(timezone.utc).isoformat()
    conn = get_db_connection()
    conn.execute(
        """
        INSERT INTO interop_terminology_bindings (
            source_system, source_code, source_display, dhis2_data_element_uid,
            dhis2_stage, dhis2_field_name, value_map_json, updated_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(source_system, source_code, dhis2_data_element_uid) DO UPDATE SET
            source_display = excluded.source_display,
            dhis2_stage = excluded.dhis2_stage,
            dhis2_field_name = excluded.dhis2_field_name,
            value_map_json = excluded.value_map_json,
            updated_at = excluded.updated_at
        """,
        (
            norm_sys,
            clean_code,
            (source_display or "").strip(),
            clean_uid,
            (dhis2_stage or "").strip(),
            (dhis2_field_name or "").strip(),
            json.dumps(value_map or {}),
            now,
        ),
    )
    conn.commit()
    row = conn.execute(
        "SELECT * FROM interop_terminology_bindings WHERE source_system = ? AND source_code = ? AND dhis2_data_element_uid = ?",
        (norm_sys, clean_code, clean_uid),
    ).fetchone()
    conn.close()
    return _row_to_binding(row) if row else {}


def _row_to_binding(row: Any) -> Dict[str, Any]:
    d = dict(row)
    try:
        d["value_map"] = json.loads(d.pop("value_map_json", "{}") or "{}")
    except Exception:
        d["value_map"] = {}
    return d


def list_terminology_bindings(source_system: Optional[str] = None) -> List[Dict[str, Any]]:
    conn = get_db_connection()
    if source_system:
        rows = conn.execute(
            "SELECT * FROM interop_terminology_bindings WHERE source_system = ? ORDER BY source_system, source_code",
            (normalize_code_system(source_system),),
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT * FROM interop_terminology_bindings ORDER BY source_system, source_code"
        ).fetchall()
    conn.close()
    return [_row_to_binding(r) for r in rows]


def delete_terminology_binding(binding_id: int) -> bool:
    conn = get_db_connection()
    cur = conn.execute("DELETE FROM interop_terminology_bindings WHERE id = ?", (int(binding_id),))
    conn.commit()
    ok = cur.rowcount > 0
    conn.close()
    return ok


def build_terminology_lookup() -> Dict[Tuple[str, str], List[Dict[str, Any]]]:
    """Build an in-memory O(1) lookup dictionary keyed by (CANONICAL_SYSTEM, CODE) preserving multi-target bindings."""
    lookup: Dict[Tuple[str, str], List[Dict[str, Any]]] = {}
    try:
        for b in list_terminology_bindings():
            key = (normalize_code_system(b["source_system"]), str(b["source_code"]).strip())
            lookup.setdefault(key, []).append(b)
    except Exception as exc:
        logger.debug("Terminology lookup unavailable: %s", exc)
    return lookup


def lookup_binding_for_codes(
    codes: Iterable[Tuple[str, str]],
    lookup: Optional[Dict[Tuple[str, str], Any]] = None,
) -> Optional[Dict[str, Any]]:
    table = lookup if lookup is not None else build_terminology_lookup()
    for sys_name, code in codes:
        hit = table.get((normalize_code_system(sys_name), str(code).strip()))
        if isinstance(hit, list):
            if hit:
                return hit[0]
        elif hit:
            return hit
    return None


def import_fhir_concept_map(concept_map: Dict[str, Any]) -> Dict[str, Any]:
    """Import an HL7 FHIR R4 ConceptMap JSON resource into interop_terminology_bindings."""
    if not isinstance(concept_map, dict) or concept_map.get("resourceType") != "ConceptMap":
        raise ValueError("Payload must be a valid HL7 FHIR R4 ConceptMap resource (resourceType='ConceptMap').")

    imported = 0
    for group in concept_map.get("group") or []:
        source_sys = normalize_code_system(str(group.get("source") or "LOCAL"))
        for elem in group.get("element") or []:
            src_code = str(elem.get("code") or "").strip()
            src_display = str(elem.get("display") or "").strip()
            if not src_code:
                continue
            for target in elem.get("target") or []:
                eq = str(target.get("equivalence") or "equivalent").lower()
                if eq == "unmatched":
                    continue
                target_code = str(target.get("code") or "").strip()
                target_display = str(target.get("display") or "").strip()
                stage_hint = ""
                for prod in target.get("product") or []:
                    if isinstance(prod, dict) and prod.get("property") == "programStage":
                        stage_hint = str(prod.get("value") or "").strip()
                if not target_code:
                    continue
                upsert_terminology_binding(
                    source_system=source_sys,
                    source_code=src_code,
                    source_display=src_display,
                    dhis2_data_element_uid=target_code,
                    dhis2_stage=stage_hint,
                    dhis2_field_name=target_display or src_display,
                )
                imported += 1

    return {"imported": imported, "total_bindings": len(list_terminology_bindings())}


def export_fhir_concept_map(
    *,
    concept_map_url: str = "https://imnid.mohdigitalhealth.gov.et/fhir/ConceptMap/imnid-emr-to-dhis2",
    name: str = "IMNIDEmrToDhis2ConceptMap",
    version: str = "1.0.0",
) -> Dict[str, Any]:
    """Export all saved terminology bindings as a valid HL7 FHIR R4 ConceptMap resource."""
    bindings = list_terminology_bindings()
    grouped: Dict[str, List[Dict[str, Any]]] = {}
    for b in bindings:
        grouped.setdefault(b["source_system"], []).append(b)

    groups: List[Dict[str, Any]] = []
    for sys_name, items in sorted(grouped.items()):
        elements = []
        for item in items:
            target_entry: Dict[str, Any] = {
                "code": item["dhis2_data_element_uid"],
                "display": item.get("dhis2_field_name") or item.get("source_display") or item["dhis2_data_element_uid"],
                "equivalence": "equivalent",
            }
            if item.get("dhis2_stage"):
                target_entry["product"] = [{"property": "programStage", "value": item["dhis2_stage"]}]
            elements.append(
                {
                    "code": item["source_code"],
                    "display": item.get("source_display") or item["source_code"],
                    "target": [target_entry],
                }
            )
        groups.append(
            {
                "source": CANONICAL_TO_FHIR_URI.get(sys_name, sys_name),
                "target": "https://imnid.mohdigitalhealth.gov.et/dhis2/dataElements",
                "element": elements,
            }
        )

    return {
        "resourceType": "ConceptMap",
        "id": "imnid-emr-to-dhis2",
        "url": concept_map_url,
        "version": version,
        "name": name,
        "title": "IMNID Hub Standard Clinical Terminology to DHIS2 Tracker ConceptMap",
        "status": "active",
        "date": datetime.now(timezone.utc).isoformat(),
        "publisher": "IMNID Hub Interoperability Engine",
        "group": groups,
    }


def sync_from_ocl(
    *,
    org: str,
    source: str,
    ocl_url: Optional[str] = None,
    token: Optional[str] = None,
    resource_type: str = "sources",
    tls_verify: Optional[Union[bool, str]] = None,
) -> Dict[str, Any]:
    """Import active SAME-AS / MAPS-TO concept mappings from an Open Concept Lab (OCL) source or collection (paginated)."""
    base = (ocl_url or settings.OCL_BASE_URL or "https://api.openconceptlab.org").strip().rstrip("/")
    clean_org = org.strip()
    clean_src = source.strip()
    if not clean_org or not clean_src:
        raise ValueError("OCL organization and source/collection name are required.")
    res_type = "collections" if str(resource_type).strip().lower().startswith("coll") else "sources"
    base_mappings_url = f"{base}/orgs/{clean_org}/{res_type}/{clean_src}/mappings/"

    headers = {"Accept": "application/json"}
    tok = (token or settings.OCL_API_TOKEN or "").strip()
    if tok:
        headers["Authorization"] = f"Token {tok}"

    verify_arg = tls_verify if isinstance(tls_verify, str) else resolve_tls_verify(verify_tls=tls_verify, system="ocl")
    page_limit = 200
    max_pages = 100
    all_mappings: List[Dict[str, Any]] = []
    for page in range(1, max_pages + 1):
        page_url = f"{base_mappings_url}?limit={page_limit}&page={page}&includeRetired=false"
        resp, _ = request_with_tls_fallback(
            lambda v, _u=page_url: requests.get(_u, headers=headers, timeout=(15, 45), verify=v),
            page_url,
            verify_arg=verify_arg,
        )
        resp.raise_for_status()
        raw_page = resp.json()
        page_items = raw_page if isinstance(raw_page, list) else (raw_page.get("results") or raw_page.get("mappings") or [])
        if not isinstance(page_items, list) or not page_items:
            break
        all_mappings.extend(page_items)
        if isinstance(raw_page, dict) and not raw_page.get("next") and len(page_items) < page_limit:
            break
        if len(page_items) < page_limit:
            break

    imported = 0
    for m in all_mappings:
        if not isinstance(m, dict):
            continue
        if m.get("retired") is True:
            continue
        from_src = str(m.get("from_source_name") or m.get("owner") or clean_src)
        from_code = str(m.get("from_concept_code") or "").strip()
        from_name = str(m.get("from_concept_name") or "").strip()
        to_code = str(m.get("to_concept_code") or "").strip()
        to_name = str(m.get("to_concept_name") or "").strip()
        if not from_code or not to_code:
            continue
        upsert_terminology_binding(
            source_system=from_src,
            source_code=from_code,
            source_display=from_name,
            dhis2_data_element_uid=to_code,
            dhis2_field_name=to_name or from_name,
        )
        imported += 1

    return {
        "ocl_url": base_mappings_url,
        "imported": imported,
        "total_bindings": len(list_terminology_bindings()),
    }
