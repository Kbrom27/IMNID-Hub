from __future__ import annotations

import logging
import threading
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union
from urllib.parse import urljoin, urlsplit, urlunsplit

import requests
from requests.adapters import HTTPAdapter
from urllib3.exceptions import SSLError as Urllib3SSLError
from urllib3.util.retry import Retry

logger = logging.getLogger(__name__)

try:
    from backend.core.tls import NoSslRetry, resolve_tls_verify, should_allow_lan_self_signed_fallback
except ImportError:
    class NoSslRetry(Retry):
        def increment(self, method=None, url=None, response=None, error=None, _pool=None, _stacktrace=None):
            if isinstance(error, Urllib3SSLError):
                raise error
            return super().increment(method=method, url=url, response=response, error=error, _pool=_pool, _stacktrace=_stacktrace)
    def resolve_tls_verify(*, verify_tls=None, ca_bundle_path=None, ca_cert_pem=None, system="default"):
        return True if verify_tls is None else verify_tls
    def should_allow_lan_self_signed_fallback(url, *, ca_cert_pem=None, explicit_ca_bundle=None):
        return False


def _install_retries(session: requests.Session) -> None:
    retry = NoSslRetry(
        total=4,
        connect=4,
        read=4,
        backoff_factor=0.8,
        status_forcelist=(429, 502, 503, 504),
        respect_retry_after_header=True,
        allowed_methods=frozenset({"GET", "HEAD", "OPTIONS"}),
    )
    adapter = HTTPAdapter(max_retries=retry, pool_connections=32, pool_maxsize=32)
    session.mount("http://", adapter)
    session.mount("https://", adapter)


def normalize_fhir_base_url(raw: str, *, external_fhir: bool = False) -> str:
    """Derive a FHIR R4 base URL (OpenMRS FHIR2 or any standalone HAPI/SHR FHIR R4 server)."""
    value = str(raw or "").strip().rstrip("/")
    if not value:
        raise ValueError("FHIR server URL is required.")
    if not value.startswith(("http://", "https://")):
        value = f"http://{value}"
    if external_fhir:
        return value
    lower = value.lower()
    if lower.endswith(("/ws/fhir2/r4", "/fhir", "/baser4", "/r4")):
        return value
    if "/ws/fhir2/r4/" in lower:
        idx = lower.find("/ws/fhir2/r4")
        return value[: idx + len("/ws/fhir2/r4")]
    if "/ws/rest/" in lower:
        idx = lower.find("/ws/rest/")
        return f"{value[:idx]}/ws/fhir2/R4"
    if "/openmrs/" in lower:
        idx = lower.find("/openmrs/")
        return f"{value[:idx]}/openmrs/ws/fhir2/R4"
    if lower.endswith("/openmrs"):
        return f"{value}/ws/fhir2/R4"
    return f"{value}/openmrs/ws/fhir2/R4"


def _extract_reference_uuid(reference: str) -> str:
    text = str(reference or "").strip()
    if not text:
        return ""
    return text.rsplit("/", 1)[-1].strip()


def _extract_fhir_obs_value(resource: Dict[str, Any]) -> str:
    if "valueQuantity" in resource and isinstance(resource["valueQuantity"], dict):
        val = resource["valueQuantity"].get("value")
        if val is not None:
            return str(val)
    if "valueCodeableConcept" in resource and isinstance(resource["valueCodeableConcept"], dict):
        cc = resource["valueCodeableConcept"]
        text = str(cc.get("text") or "").strip()
        if text:
            return text
        for coding in cc.get("coding") or []:
            if isinstance(coding, dict):
                disp = str(coding.get("display") or coding.get("code") or "").strip()
                if disp:
                    return disp
    for key in ("valueString", "valueDateTime", "valueTime", "valueInteger", "valueDecimal"):
        if resource.get(key) is not None:
            return str(resource[key]).strip()
    if "valueBoolean" in resource and resource["valueBoolean"] is not None:
        return "true" if resource["valueBoolean"] else "false"
    return ""


def _extract_fhir_concept(code_obj: Optional[Dict[str, Any]]) -> Dict[str, str]:
    if not isinstance(code_obj, dict):
        return {"uuid": "", "name": "", "display": ""}
    text = str(code_obj.get("text") or "").strip()
    uuid_val = ""
    display_val = text
    for coding in code_obj.get("coding") or []:
        if not isinstance(coding, dict):
            continue
        code = str(coding.get("code") or "").strip()
        disp = str(coding.get("display") or "").strip()
        if not display_val and disp:
            display_val = disp
        # OpenMRS FHIR2 puts the concept UUID in coding.code when system is empty or openmrs
        if not uuid_val and len(code) >= 32 and "-" in code:
            uuid_val = code
    return {"uuid": uuid_val, "name": display_val, "display": display_val}


class FhirR4Client:
    """
    Read-only FHIR R4 client for OpenMRS 3.x (fhir2 module: /ws/fhir2/R4).
    Supports paginated Bundle traversal for Patient, Encounter, Observation, and RelatedPerson,
    normalizing resources into OpenMRS-compatible structures for the unified IMNID ETL pipeline.
    """

    def __init__(
        self,
        base_url: str,
        username: str = "",
        password: str = "",
        *,
        tls_verify: Optional[Union[bool, str]] = None,
        timeout: int = 90,
        external_fhir: bool = False,
        bearer_token: str = "",
    ) -> None:
        self.base_url = normalize_fhir_base_url(base_url, external_fhir=external_fhir)
        self.username = username
        self.password = password
        self.timeout = (15, int(timeout)) if isinstance(timeout, (int, float)) else timeout
        self._pinned_ca = isinstance(tls_verify, str)
        self._lock = threading.RLock()
        self.session = requests.Session()
        if isinstance(tls_verify, str):
            self.session.verify = tls_verify
        else:
            self.session.verify = resolve_tls_verify(verify_tls=tls_verify, system="fhir")
        if bearer_token:
            self.session.headers["Authorization"] = f"Bearer {bearer_token}"
        elif username or password:
            self.session.auth = (username, password)
        self.session.headers.update({"Accept": "application/fhir+json, application/json"})
        _install_retries(self.session)

    def _rebase_next_url(self, raw_next: str) -> str:
        resolved = urljoin(self.base_url + "/", raw_next.strip())
        base_parts = urlsplit(self.base_url)
        next_parts = urlsplit(resolved)
        if base_parts.scheme and base_parts.netloc:
            return urlunsplit((base_parts.scheme, base_parts.netloc, next_parts.path, next_parts.query, ""))
        return resolved

    def get_json(self, url: str, params: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        try:
            resp = self.session.get(url, params=params, timeout=self.timeout)
        except requests.exceptions.SSLError:
            with self._lock:
                if self.session.verify is True and not self._pinned_ca and should_allow_lan_self_signed_fallback(url):
                    import urllib3
                    urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
                    self.session.verify = False
                    resp = self.session.get(url, params=params, timeout=self.timeout)
                else:
                    raise
        resp.raise_for_status()
        return resp.json() if resp.text.strip() else {}

    def post_json(
        self,
        url: str,
        payload: Dict[str, Any],
        *,
        params: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        headers = {
            "Content-Type": "application/fhir+json; charset=utf-8",
            "Accept": "application/fhir+json, application/json",
        }
        try:
            resp = self.session.post(url, json=payload, params=params, headers=headers, timeout=self.timeout)
        except requests.exceptions.SSLError:
            with self._lock:
                if self.session.verify is True and not self._pinned_ca and should_allow_lan_self_signed_fallback(url):
                    import urllib3
                    urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
                    self.session.verify = False
                    resp = self.session.post(url, json=payload, params=params, headers=headers, timeout=self.timeout)
                else:
                    raise
        if resp.status_code >= 400:
            try:
                err_body = resp.json()
            except ValueError:
                err_body = {"text": resp.text[:400]}
            raise requests.HTTPError(
                f"FHIR POST {url} returned HTTP {resp.status_code}: {err_body}",
                response=resp,
            )
        return resp.json() if resp.text.strip() else {}

    def post_transaction_bundle(self, bundle: Dict[str, Any]) -> Dict[str, Any]:
        """POST an HL7 FHIR R4 transaction Bundle to this FHIR server / Shared Health Record."""
        return self.post_json(self.base_url, bundle)

    def validate_bundle_remote(self, bundle: Dict[str, Any]) -> Dict[str, Any]:
        """Invoke FHIR R4 `$validate` operation on this FHIR server and return its OperationOutcome."""
        return self.post_json(f"{self.base_url}/Bundle/$validate", bundle)

    def probe_capability(self) -> Tuple[bool, List[str]]:
        """Query /metadata CapabilityStatement and return (reachable, supported_resource_types)."""
        try:
            cap = self.get_json(f"{self.base_url}/metadata")
            if cap.get("resourceType") != "CapabilityStatement":
                return False, []
            supported: List[str] = []
            for rest_block in cap.get("rest") or []:
                for res in rest_block.get("resource") or []:
                    rtype = str(res.get("type") or "").strip()
                    if rtype:
                        supported.append(rtype)
            return True, supported
        except Exception as exc:
            logger.warning("FHIR R4 CapabilityStatement probe failed (%s): %s", self.base_url, exc)
            return False, []

    def search_bundle(
        self,
        resource_type: str,
        params: Optional[Dict[str, Any]] = None,
        count: int = 100,
        max_pages: int = 500,
    ) -> List[Dict[str, Any]]:
        """Follow FHIR R4 Bundle pagination via link[rel=next] with proxy URL rebasing & cycle guard."""
        next_url: Optional[str] = f"{self.base_url}/{resource_type.lstrip('/')}"
        query = dict(params or {})
        query.setdefault("_count", str(count))
        resources: List[Dict[str, Any]] = []
        seen_urls: set[str] = set()
        pages = 0

        while next_url and (max_pages <= 0 or pages < max_pages):
            if pages == 0:
                init_key = self._rebase_next_url(requests.Request("GET", next_url, params=query).prepare().url or next_url)
                seen_urls.add(init_key)
            else:
                next_url = self._rebase_next_url(next_url)
                if next_url in seen_urls:
                    break
                seen_urls.add(next_url)
            bundle = self.get_json(next_url, params=query if pages == 0 else None)
            pages += 1
            for entry in bundle.get("entry") or []:
                res = entry.get("resource")
                if isinstance(res, dict):
                    resources.append(res)
            next_link = None
            for link in bundle.get("link") or []:
                if isinstance(link, dict) and link.get("relation") == "next" and link.get("url"):
                    next_link = str(link["url"]).strip()
                    break
            next_url = next_link

        if next_url and max_pages > 0 and pages >= max_pages:
            logger.warning(
                "FHIR search_bundle(%s) reached max_pages=%d with more pages remaining (%d resources loaded).",
                resource_type,
                max_pages,
                len(resources),
            )

        return resources

    def get_patient_resource(self, patient_uuid: str) -> Dict[str, Any]:
        if not patient_uuid:
            return {}
        return self.get_json(f"{self.base_url}/Patient/{patient_uuid}")

    def get_patient_as_openmrs_person(self, patient_uuid: str) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
        """Fetch FHIR R4 Patient and map to (person_dict, identifiers_list) compatible with O3 extractor."""
        pat = self.get_patient_resource(patient_uuid)
        if not pat:
            return {}, []

        names = pat.get("name") or []
        pref_name = names[0] if names else {}
        given_list = pref_name.get("given") or []
        given_name = str(given_list[0]).strip() if given_list else ""
        middle_name = str(given_list[1]).strip() if len(given_list) > 1 else ""
        family_name = str(pref_name.get("family") or "").strip()

        addrs = pat.get("address") or []
        addr = addrs[0] if addrs else {}
        lines = addr.get("line") or []

        gender_raw = str(pat.get("gender") or "").strip().lower()
        gender = "F" if gender_raw.startswith("f") else ("M" if gender_raw.startswith("m") else gender_raw.upper())

        attributes: List[Dict[str, Any]] = []
        for tel in pat.get("telecom") or []:
            if isinstance(tel, dict) and tel.get("value"):
                system_val = str(tel.get("system") or "").lower()
                attr_name = "email" if system_val == "email" else "primaryContact"
                attributes.append({"attributeType": {"display": attr_name}, "value": str(tel["value"]).strip()})

        person = {
            "uuid": pat.get("id") or patient_uuid,
            "gender": gender,
            "birthdate": str(pat.get("birthDate") or ""),
            "deathDate": str(pat.get("deceasedDateTime") or ""),
            "preferredName": {
                "givenName": given_name,
                "middleName": middle_name,
                "familyName": family_name,
            },
            "preferredAddress": {
                "address1": str(lines[0]).strip() if len(lines) > 0 else "",
                "address2": str(lines[1]).strip() if len(lines) > 1 else "",
                "address3": str(lines[2]).strip() if len(lines) > 2 else "",
                "cityVillage": str(addr.get("city") or ""),
                "stateProvince": str(addr.get("state") or ""),
                "countyDistrict": str(addr.get("district") or ""),
            },
            "attributes": attributes,
            "auditInfo": {"dateCreated": str((pat.get("meta") or {}).get("lastUpdated") or "")},
        }

        identifiers: List[Dict[str, Any]] = []
        for ident in pat.get("identifier") or []:
            if not isinstance(ident, dict) or not ident.get("value"):
                continue
            type_obj = ident.get("type") or {}
            type_text = str(type_obj.get("text") or "").strip()
            if not type_text:
                for coding in type_obj.get("coding") or []:
                    if isinstance(coding, dict) and (coding.get("display") or coding.get("code")):
                        type_text = str(coding.get("display") or coding.get("code")).strip()
                        break
            identifiers.append(
                {
                    "uuid": str(ident.get("id") or ""),
                    "identifier": str(ident.get("value") or "").strip(),
                    "identifierType": {"name": type_text, "display": type_text},
                    "preferred": str(ident.get("use") or "").lower() == "official",
                    "voided": False,
                }
            )
        return person, identifiers

    def get_patient_encounters(
        self,
        patient_uuid: str,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
        updated_since: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        params: Dict[str, Any] = {"subject": patient_uuid}
        date_filters: List[str] = []
        if start_date:
            date_filters.append(f"ge{start_date[:10]}")
        if end_date:
            date_filters.append(f"le{end_date[:10]}")
        if date_filters:
            params["date"] = date_filters
        if updated_since:
            params["_lastUpdated"] = f"ge{str(updated_since).strip()}"

        raw_encounters = self.search_bundle("Encounter", params=params)
        converted: List[Dict[str, Any]] = []
        for enc in raw_encounters:
            enc_id = str(enc.get("id") or "")
            period = enc.get("period") or {}
            enc_dt = str(period.get("start") or "")
            enc_type_name = ""
            enc_type_uuid = ""
            for t in enc.get("type") or []:
                if isinstance(t, dict):
                    c = _extract_fhir_concept(t)
                    enc_type_name = c["display"]
                    enc_type_uuid = c["uuid"]
                    if enc_type_name:
                        break
            converted.append(
                {
                    "uuid": enc_id,
                    "encounterDatetime": enc_dt,
                    "encounterType": {"uuid": enc_type_uuid, "display": enc_type_name, "name": enc_type_name},
                    "form": {},
                    "obs": [],
                    "orders": [],
                }
            )
        return converted

    def get_patient_observations(
        self,
        patient_uuid: str,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
        encounter_map: Optional[Dict[str, Dict[str, Any]]] = None,
    ) -> List[Dict[str, Any]]:
        params: Dict[str, Any] = {"subject": patient_uuid}
        date_filters: List[str] = []
        if start_date:
            date_filters.append(f"ge{start_date[:10]}")
        if end_date:
            date_filters.append(f"le{end_date[:10]}")
        if date_filters:
            params["date"] = date_filters

        raw_obs = self.search_bundle("Observation", params=params)
        by_id: Dict[str, Dict[str, Any]] = {}
        idless: List[Dict[str, Any]] = []
        child_ids: set[str] = set()

        for obs in raw_obs:
            oid = str(obs.get("id") or "")
            concept = _extract_fhir_concept(obs.get("code"))
            val = _extract_fhir_obs_value(obs)
            enc_ref = _extract_reference_uuid((obs.get("encounter") or {}).get("reference", ""))
            enc_obj = (encounter_map or {}).get(enc_ref, {"uuid": enc_ref}) if enc_ref else None
            obs_dt = str(obs.get("effectiveDateTime") or obs.get("issued") or "")
            converted = {
                "uuid": oid,
                "obsDatetime": obs_dt,
                "concept": concept,
                "value": val,
                "display": f"{concept['display']}: {val}" if (concept["display"] and val) else concept["display"],
                "encounter": enc_obj,
                "groupMembers": [],
                "_hasMemberIds": [
                    _extract_reference_uuid(m.get("reference", ""))
                    for m in (obs.get("hasMember") or [])
                    if isinstance(m, dict) and m.get("reference")
                ],
            }
            for comp in obs.get("component") or []:
                if isinstance(comp, dict):
                    c_concept = _extract_fhir_concept(comp.get("code"))
                    c_val = _extract_fhir_obs_value(comp)
                    if c_concept["display"] and c_val:
                        converted["groupMembers"].append(
                            {
                                "uuid": f"{oid}_comp_{len(converted['groupMembers'])}",
                                "obsDatetime": obs_dt,
                                "concept": c_concept,
                                "value": c_val,
                                "display": f"{c_concept['display']}: {c_val}",
                                "encounter": enc_obj,
                                "groupMembers": [],
                            }
                        )
            if oid:
                by_id[oid] = converted
            else:
                converted.pop("_hasMemberIds", None)
                idless.append(converted)

        for oid, node in by_id.items():
            for member_id in node.pop("_hasMemberIds", []):
                if member_id == oid:
                    continue
                member = by_id.get(member_id)
                if member is not None:
                    node["groupMembers"].append(member)
                    child_ids.add(member_id)

        roots = [node for oid, node in by_id.items() if oid not in child_ids]
        roots.extend(idless)
        return roots

    def search_encounters_since(
        self,
        updated_since: str,
        *,
        limit_pages: int = 200,
    ) -> List[Dict[str, Any]]:
        """Incremental delta query using FHIR R4 `_lastUpdated=ge<iso>` to capture late clinical edits."""
        params: Dict[str, Any] = {"_lastUpdated": f"ge{str(updated_since).strip()}"}
        return self.search_bundle("Encounter", params=params, max_pages=limit_pages)

    def get_patient_relationships(self, patient_uuid: str) -> List[Dict[str, Any]]:
        """
        Query FHIR R4 RelatedPerson resources for a newborn/patient and normalize them into
        OpenMRS relationship dicts compatible with `find_mother_uuid_from_relationships`.
        """
        if not patient_uuid:
            return []
        try:
            related = self.search_bundle("RelatedPerson", params={"patient": patient_uuid})
        except requests.exceptions.SSLError:
            raise
        except requests.HTTPError as exc:
            if exc.response is not None and exc.response.status_code in (401, 403):
                raise
            logger.warning("FHIR R4 RelatedPerson lookup failed for %s: %s", patient_uuid, exc)
            return []
        except Exception as exc:
            logger.warning("FHIR R4 RelatedPerson lookup failed for %s: %s", patient_uuid, exc)
            return []

        relationships: List[Dict[str, Any]] = []
        for rp in related:
            rp_id = str(rp.get("id") or "").strip()
            rel_labels: List[str] = []
            for rel_cc in rp.get("relationship") or []:
                c = _extract_fhir_concept(rel_cc)
                if c["display"]:
                    rel_labels.append(c["display"])
            rel_label = " / ".join(rel_labels) or "Parent"

            # OpenMRS FHIR2 maps RelatedPerson.id to relationship or related person UUID,
            # and may also carry the related Patient/Person reference in extension/identifier.
            mother_uuid = ""
            for ext in rp.get("extension") or []:
                if isinstance(ext, dict):
                    ref = (ext.get("valueReference") or {}).get("reference")
                    if ref:
                        mother_uuid = _extract_reference_uuid(ref)
                        break
            if not mother_uuid:
                mother_uuid = rp_id

            if mother_uuid and mother_uuid != patient_uuid:
                relationships.append(
                    {
                        "uuid": rp_id,
                        "personA": {"uuid": mother_uuid},
                        "personB": {"uuid": patient_uuid},
                        "relationshipType": {
                            "aIsToB": rel_label,
                            "bIsToA": "Child",
                            "display": f"{rel_label}/Child",
                        },
                    }
                )
        return relationships
