from __future__ import annotations

import datetime
import logging
import threading
from typing import Dict, List, Optional, Tuple, Union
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


def _install_connection_retries(session: requests.Session) -> None:
    retry = NoSslRetry(
        total=5,
        connect=5,
        read=5,
        backoff_factor=1.0,
        status_forcelist=(429, 502, 503, 504),
        respect_retry_after_header=True,
        allowed_methods=frozenset({"GET", "HEAD", "OPTIONS", "TRACE"}),
    )
    adapter = HTTPAdapter(max_retries=retry, pool_connections=32, pool_maxsize=32)
    session.mount("http://", adapter)
    session.mount("https://", adapter)


def _is_fatal_auth_or_tls_error(exc: BaseException) -> bool:
    if isinstance(exc, requests.exceptions.SSLError):
        return True
    if isinstance(exc, requests.HTTPError) and exc.response is not None:
        return exc.response.status_code in (401, 403)
    return False


def normalize_base_url(raw: str) -> str:
    value = raw.strip().rstrip("/")
    if not value:
        raise ValueError("OpenMRS server/IP is required.")
    if not value.startswith(("http://", "https://")):
        value = f"http://{value}"
    lower = value.lower()
    if lower.endswith("/ws/rest/v1"):
        return value
    if "/ws/rest/" in lower:
        return value.rstrip("/")
    if "/openmrs/" in lower:
        idx = lower.find("/openmrs/")
        return f"{value[:idx]}/openmrs/ws/rest/v1"
    if lower.endswith("/openmrs"):
        return f"{value}/ws/rest/v1"
    return f"{value}/openmrs/ws/rest/v1"


def _shift_iso_date(date_str: str, delta_days: int) -> str:
    try:
        d = datetime.date.fromisoformat(str(date_str).strip()[:10])
        return (d + datetime.timedelta(days=delta_days)).isoformat()
    except Exception:
        return str(date_str).strip()[:10]


class ApiClient:
    def __init__(
        self,
        base_url: str,
        username: str,
        password: str,
        *,
        tls_verify: Optional[Union[bool, str]] = None,
        ca_bundle_path: Optional[str] = None,
        ca_cert_pem: Optional[str] = None,
    ) -> None:
        self.base_url = normalize_base_url(base_url)
        self.username = username
        self.password = password
        self._pinned_ca = bool((ca_cert_pem or "").strip() or ca_bundle_path or isinstance(tls_verify, str))
        self.session = requests.Session()
        if isinstance(tls_verify, str):
            self.session.verify = tls_verify
        else:
            self.session.verify = resolve_tls_verify(
                verify_tls=tls_verify,
                ca_bundle_path=ca_bundle_path,
                ca_cert_pem=ca_cert_pem,
                system="openmrs",
            )
        self.session_ok = False
        self._lock = threading.RLock()
        _install_connection_retries(self.session)

    def _session_get(self, url: str, **kwargs) -> requests.Response:
        try:
            return self.session.get(url, **kwargs)
        except requests.exceptions.SSLError:
            with self._lock:
                if self.session.verify is True and not self._pinned_ca and should_allow_lan_self_signed_fallback(url):
                    import urllib3
                    urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
                    self.session.verify = False
                    return self.session.get(url, **kwargs)
            raise

    def _sync_base_url_from_response(self, response: requests.Response) -> None:
        final_url = response.url
        if not final_url:
            return
        parts = urlsplit(final_url)
        path = parts.path.rstrip("/")
        marker = "/ws/rest/v1"
        lower_path = path.lower()
        marker_index = lower_path.find(marker)
        if marker_index == -1:
            return
        rest_path = path[: marker_index + len(marker)]
        with self._lock:
            self.base_url = f"{parts.scheme}://{parts.netloc}{rest_path}"

    def _rebase_next_link(self, raw_next: str) -> str:
        resolved = urljoin(self.base_url + "/", raw_next.strip())
        base_parts = urlsplit(self.base_url)
        next_parts = urlsplit(resolved)
        if base_parts.scheme and base_parts.netloc:
            return urlunsplit((base_parts.scheme, base_parts.netloc, next_parts.path, next_parts.query, ""))
        return resolved

    @staticmethod
    def _extract_next_link(raw: Dict) -> Optional[str]:
        for link in raw.get("links") or []:
            if isinstance(link, dict) and str(link.get("rel") or "").lower() == "next":
                uri = str(link.get("uri") or link.get("url") or "").strip()
                if uri:
                    return uri
        return None

    def login_session(self) -> bool:
        url = f"{self.base_url}/session"
        response = self._session_get(url, auth=(self.username, self.password), timeout=(15, 60))
        response.raise_for_status()
        self._sync_base_url_from_response(response)
        payload = response.json()
        authenticated = bool(payload.get("authenticated"))
        with self._lock:
            self.session_ok = authenticated
        return authenticated

    def get_json(self, url: str, params: Optional[Dict[str, str]] = None) -> Dict:
        with self._lock:
            has_session = self.session_ok
            creds = (self.username, self.password)
        kwargs = {"params": params, "timeout": (15, 120)}
        if not has_session:
            kwargs["auth"] = creds
        response = self._session_get(url, **kwargs)
        # Auto re-authenticate once if a long-running Tomcat JSESSIONID expired mid-sync
        if response.status_code == 401 and has_session and creds[0]:
            with self._lock:
                self.session_ok = False
                try:
                    self.login_session()
                except Exception as exc:
                    logger.warning("OpenMRS session re-authentication failed: %s", exc)
            retry_kwargs = {"params": params, "timeout": (15, 120), "auth": creds}
            response = self._session_get(url, **retry_kwargs)
        response.raise_for_status()
        self._sync_base_url_from_response(response)
        return response.json()

    def get_all_results_by_params(
        self, resource: str, params: Dict[str, str], limit: int = 100
    ) -> List[Dict]:
        start_index = 0
        all_results: List[Dict] = []
        next_url: Optional[str] = None
        seen_urls: set[str] = set()

        while True:
            if next_url:
                rebased = self._rebase_next_link(next_url)
                if rebased in seen_urls:
                    break
                seen_urls.add(rebased)
                raw = self.get_json(rebased)
            else:
                page_params = dict(params)
                page_params["limit"] = str(limit)
                page_params["startIndex"] = str(start_index)
                url = f"{self.base_url}/{resource.lstrip('/')}"
                if start_index == 0:
                    seen_urls.add(self._rebase_next_link(requests.Request("GET", url, params=page_params).prepare().url or url))
                raw = self.get_json(url, params=page_params)
            results = raw.get("results") or []
            if not results:
                break
            all_results.extend(results)
            next_link = self._extract_next_link(raw)
            if next_link:
                next_url = next_link
                continue
            next_url = None
            total_count = raw.get("totalCount")
            has_more_by_total = isinstance(total_count, int) and len(all_results) < total_count
            if not has_more_by_total and len(results) < limit:
                break
            start_index += len(results)

        return all_results

    def get_all_results(self, path: str, limit: int = 100) -> List[Dict]:
        start_index = 0
        all_results: List[Dict] = []
        separator = "&" if "?" in path else "?"
        next_url: Optional[str] = None
        seen_urls: set[str] = set()

        while True:
            if next_url:
                rebased = self._rebase_next_link(next_url)
                if rebased in seen_urls:
                    break
                seen_urls.add(rebased)
                raw = self.get_json(rebased)
            else:
                url = f"{self.base_url}/{path}{separator}limit={limit}&startIndex={start_index}"
                if start_index == 0:
                    seen_urls.add(self._rebase_next_link(url))
                raw = self.get_json(url)
            results = raw.get("results") or []
            if not results:
                break
            all_results.extend(results)
            next_link = self._extract_next_link(raw)
            if next_link:
                next_url = next_link
                continue
            next_url = None
            total_count = raw.get("totalCount")
            has_more_by_total = isinstance(total_count, int) and len(all_results) < total_count
            if not has_more_by_total and len(results) < limit:
                break
            start_index += len(results)

        return all_results

    def get_visit_types(self) -> List[Dict]:
        return self.get_all_results("visittype?v=default")

    def get_visits(
        self,
        visit_start_date: Optional[str] = None,
        visit_end_date: Optional[str] = None,
        page_size: int = 100,
        visit_type_uuid: Optional[str] = None,
    ) -> List[Dict]:
        v_rich = (
            "custom:(uuid,startDatetime,stopDatetime,"
            "patient:(uuid,display,identifiers:(uuid,identifier,identifierType:(uuid,name,display),preferred,voided)),"
            "visitType:(uuid,name))"
        )
        v_bounded = "custom:(uuid,startDatetime,stopDatetime,patient:(uuid,display),visitType:(uuid,name))"
        v_basic = "custom:(uuid,startDatetime,patient:(uuid,display),visitType:(uuid,name))"

        last_err: Optional[Exception] = None
        for v_rep in (v_rich, v_bounded, v_basic):
            params = {
                "includeInactive": "true",
                "v": v_rep,
            }
            if visit_start_date:
                # Pad by -1 day so UTC 'Z' conversion never drops 00:00-02:59 local-timezone visits;
                # client-side visit_matches_date_range still enforces the exact requested date bounds.
                padded_start = _shift_iso_date(visit_start_date, -1)
                params["fromStartDate"] = f"{padded_start}T00:00:00.000Z"
            if visit_end_date:
                padded_end = _shift_iso_date(visit_end_date, 1)
                params["toStartDate"] = f"{padded_end}T23:59:59.999Z"

            if visit_type_uuid:
                params["visitType"] = visit_type_uuid

            try:
                return self.get_all_results_by_params("visit", params=params, limit=page_size)
            except (requests.HTTPError, requests.exceptions.RequestException) as exc:
                status = exc.response.status_code if isinstance(exc, requests.HTTPError) and exc.response is not None else 0
                if _is_fatal_auth_or_tls_error(exc) or status == 429:
                    raise
                if isinstance(exc, requests.exceptions.RetryError):
                    raise
                last_err = exc
                logger.warning("OpenMRS /visit query failed for rep=%s (status=%s): %s", v_rep, status, exc)
                if v_rep == v_basic:
                    raise
                continue
        if last_err is not None:
            raise last_err
        return []

    def get_patient_identifiers(self, patient_uuid: str) -> List[Dict]:
        if not patient_uuid:
            return []
        for rep in (
            "custom:(uuid,identifier,identifierType:(uuid,name,display),preferred,voided)",
            "full",
            "default",
        ):
            try:
                results = self.get_all_results_by_params(
                    f"patient/{patient_uuid}/identifier",
                    params={"v": rep},
                )
                if isinstance(results, list) and results:
                    return results
            except (requests.HTTPError, requests.exceptions.RequestException) as exc:
                status = exc.response.status_code if isinstance(exc, requests.HTTPError) and exc.response is not None else 0
                if _is_fatal_auth_or_tls_error(exc) or status == 429:
                    raise
                logger.warning("OpenMRS identifier lookup failed for patient %s (rep=%s): %s", patient_uuid, rep, exc)
                continue

        patient_url = urljoin(self.base_url + "/", f"patient/{patient_uuid}")
        for rep in (
            "custom:(uuid,display,identifiers:(uuid,identifier,identifierType:(uuid,name,display),preferred,voided))",
            "full",
        ):
            try:
                data = self.get_json(patient_url, params={"v": rep})
                ids = data.get("identifiers")
                if isinstance(ids, list) and ids:
                    return ids
            except (requests.HTTPError, requests.exceptions.RequestException) as exc:
                status = exc.response.status_code if isinstance(exc, requests.HTTPError) and exc.response is not None else 0
                if _is_fatal_auth_or_tls_error(exc) or status == 429:
                    raise
                logger.warning("OpenMRS patient identifier fallback failed for %s (rep=%s): %s", patient_uuid, rep, exc)
                continue
        return []

    def get_patient_person(self, patient_uuid: str) -> Dict:
        person_url = urljoin(self.base_url + "/", f"person/{patient_uuid}")
        reps = (
            (
                "custom:(age,gender,birthdate,deathDate,causeOfDeath,"
                "preferredName:(givenName,middleName,familyName),"
                "preferredAddress:(address1,address2,address3,cityVillage,stateProvince,countyDistrict),"
                "auditInfo:(dateCreated),attributes:(attributeType:(display),value))"
            ),
            (
                "custom:(age,gender,birthdate,deathDate,"
                "preferredName:(givenName,middleName,familyName),"
                "preferredAddress:(address1,address2,address3,cityVillage,stateProvince,countyDistrict),"
                "attributes:(attributeType:(display),value))"
            ),
            "default",
        )
        last_err: Optional[Exception] = None
        for rep in reps:
            try:
                return self.get_json(person_url, params={"v": rep})
            except (requests.HTTPError, requests.exceptions.RequestException) as exc:
                status = exc.response.status_code if isinstance(exc, requests.HTTPError) and exc.response is not None else 0
                if _is_fatal_auth_or_tls_error(exc) or status in (404, 429, 502, 503, 504):
                    raise
                last_err = exc
                logger.warning("OpenMRS person lookup failed for %s (rep=%s): %s", patient_uuid, rep, exc)
                continue
        if last_err is not None:
            raise last_err
        return {}

    def get_patient_relationships(self, patient_uuid: str) -> List[Dict]:
        preferred_paths = [
            f"relationship?person={patient_uuid}&v=full",
            f"relationship?person={patient_uuid}&v=default",
            f"relationship?person={patient_uuid}",
        ]
        for path in preferred_paths:
            try:
                results = self.get_all_results(path)
                if isinstance(results, list):
                    return results
            except (requests.HTTPError, requests.exceptions.RequestException) as exc:
                status = exc.response.status_code if isinstance(exc, requests.HTTPError) and exc.response is not None else 0
                if _is_fatal_auth_or_tls_error(exc) or status == 429:
                    raise
                logger.warning("OpenMRS relationship lookup failed for %s (%s): %s", patient_uuid, path, exc)
                continue
        return []

    def get_patient_obs(self, patient_uuid: str) -> List[Dict]:
        preferred_paths = [
            (
                f"obs?patient={patient_uuid}"
                "&v=custom:(uuid,display,obsDatetime,voided,concept:(uuid,name,display),value,"
                "order:(uuid,orderNumber,orderType:(display),concept:(uuid,display)),"
                "encounter:(uuid,encounterDatetime,visit:(uuid),encounterType:(uuid,display),form:(name,display,uuid)),"
                "groupMembers:(uuid,display,obsDatetime,voided,concept:(uuid,name,display),value,order:(uuid,orderType:(display),concept:(display)),"
                "groupMembers:(uuid,display,obsDatetime,voided,concept:(uuid,name,display),value,"
                "groupMembers:(uuid,display,obsDatetime,voided,concept:(uuid,name,display),value,"
                "groupMembers:(uuid,display,obsDatetime,voided,concept:(uuid,name,display),value)))))"
            ),
            (
                f"obs?patient={patient_uuid}"
                "&v=custom:(uuid,display,obsDatetime,voided,concept:(uuid,name,display),value,"
                "encounter:(uuid,encounterDatetime,visit:(uuid),encounterType:(uuid,display),form:(name,display,uuid)),"
                "groupMembers:(uuid,display,obsDatetime,voided,concept:(uuid,name,display),value,"
                "groupMembers:(uuid,display,obsDatetime,voided,concept:(uuid,name,display),value,"
                "groupMembers:(uuid,display,obsDatetime,voided,concept:(uuid,name,display),value,"
                "groupMembers:(uuid,display,obsDatetime,voided,concept:(uuid,name,display),value)))))"
            ),
            (
                f"obs?patient={patient_uuid}"
                "&v=custom:(uuid,display,obsDatetime,concept:(uuid,name,display),value,"
                "encounter:(uuid,encounterDatetime,visit:(uuid),encounterType:(uuid,display),form:(name,display,uuid)),"
                "groupMembers:(uuid,display,obsDatetime,concept:(uuid,name,display),value,groupMembers:(uuid,display,obsDatetime,concept:(uuid,name,display),value,groupMembers:(uuid,display,obsDatetime,concept:(uuid,name,display),value,groupMembers:(uuid,display,obsDatetime,concept:(uuid,name,display),value)))))"
            ),
            (
                f"obs?patient={patient_uuid}"
                "&v=custom:(uuid,display,obsDatetime,concept:(uuid,name,display),value,"
                "encounter:(uuid,encounterDatetime,encounterType:(uuid,display),form:(name,display,uuid)),"
                "groupMembers:(uuid,display,obsDatetime,concept:(uuid,name,display),value,groupMembers:(uuid,display,obsDatetime,concept:(uuid,name,display),value,groupMembers:(uuid,display,obsDatetime,concept:(uuid,name,display),value,groupMembers:(uuid,display,obsDatetime,concept:(uuid,name,display),value)))))"
            ),
            (
                f"obs?patient={patient_uuid}"
                "&v=custom:(uuid,display,obsDatetime,concept:(uuid,name,display),value,groupMembers:(uuid,display,obsDatetime,concept:(uuid,name,display),value,groupMembers:(uuid,display,obsDatetime,concept:(uuid,name,display),value,groupMembers:(uuid,display,obsDatetime,concept:(uuid,name,display),value))))"
            ),
            f"obs?patient={patient_uuid}&v=default",
        ]
        last_err: Optional[Exception] = None
        for path in preferred_paths:
            try:
                return self.get_all_results(path)
            except (requests.HTTPError, requests.exceptions.RequestException) as exc:
                status = exc.response.status_code if isinstance(exc, requests.HTTPError) and exc.response is not None else 0
                if _is_fatal_auth_or_tls_error(exc) or status in (429, 502, 503, 504):
                    raise
                last_err = exc
                logger.warning("OpenMRS /obs fallback triggered for %s (status=%s): %s", patient_uuid, status, exc)
                continue
        if last_err is not None:
            raise last_err
        return []

    def get_patient_orders(self, patient_uuid: str) -> List[Dict]:
        # Do NOT pass status=any without careSetting: OpenMRS 2.x/3.x raises HTTP 500
        # ("CareSetting is required" in OrderServiceImpl:586).
        preferred_paths = [
            (
                f"order?patient={patient_uuid}"
                "&v=custom:(uuid,display,action,voided,instructions,dosingInstructions,commentToFulfiller,"
                "dateActivated,dateCreated,dateStopped,autoExpireDate,scheduledDate,"
                "orderer:(display,person:(display)),orderType:(display),type,"
                "concept:(uuid,display),drug:(display,name,strength),dose,"
                "doseUnits:(display),frequency:(display,name),duration,durationUnits:(display),"
                "quantity,quantityUnits:(display),route:(display),asNeeded)"
            ),
            (
                f"order?patient={patient_uuid}"
                "&v=custom:(uuid,display,action,voided,instructions,dosingInstructions,commentToFulfiller,"
                "dateActivated,dateCreated,orderer:(display,person:(display)),"
                "orderType:(display),type,concept:(display),drug:(display),dose,"
                "doseUnits:(display),frequency:(display),duration,durationUnits:(display),"
                "quantity,route:(display))"
            ),
            (
                f"order?patient={patient_uuid}"
                "&v=custom:(display,action,instructions,commentToFulfiller,dateActivated,dateCreated,"
                "orderType:(display),type,concept:(display),drug:(display),dose,"
                "doseUnits:(display),frequency:(display),duration,durationUnits:(display),"
                "quantity,route:(display))"
            ),
            (
                f"order?patient={patient_uuid}"
                "&v=custom:(display,dateActivated,dateCreated,orderType:(display),concept:(display),drug:(display))"
            ),
            f"order?patient={patient_uuid}&v=default",
        ]
        last_err: Optional[Exception] = None
        for path in preferred_paths:
            try:
                return self.get_all_results(path)
            except (requests.HTTPError, requests.exceptions.RequestException) as exc:
                status = exc.response.status_code if isinstance(exc, requests.HTTPError) and exc.response is not None else 0
                if _is_fatal_auth_or_tls_error(exc) or status in (429, 502, 503, 504):
                    raise
                if status == 404:
                    return []
                last_err = exc
                logger.warning("OpenMRS /order fallback triggered for %s (status=%s): %s", patient_uuid, status, exc)
                continue
        if last_err is not None:
            logger.warning("OpenMRS /order unavailable for %s after fallbacks; continuing without direct orders: %s", patient_uuid, last_err)
        return []

    def get_patient_encounters(self, patient_uuid: str) -> List[Dict]:
        preferred_paths = [
            (
                f"encounter?patient={patient_uuid}"
                "&v=custom:(uuid,encounterDatetime,visit:(uuid),encounterType:(uuid,display),form:(name,display,uuid),"
                "obs:(uuid,display,obsDatetime,voided,concept:(uuid,name,display),value,"
                "order:(uuid,orderType:(display),concept:(display)),"
                "groupMembers:(uuid,display,obsDatetime,voided,concept:(uuid,name,display),value,"
                "groupMembers:(uuid,display,obsDatetime,voided,concept:(uuid,name,display),value,"
                "groupMembers:(uuid,display,obsDatetime,voided,concept:(uuid,name,display),value,"
                "groupMembers:(uuid,display,obsDatetime,voided,concept:(uuid,name,display),value))))),"
                "orders:(uuid,display,action,voided,instructions,dosingInstructions,commentToFulfiller,"
                "dateActivated,dateCreated,dateStopped,autoExpireDate,scheduledDate,"
                "orderer:(display,person:(display)),orderType:(display),type,"
                "concept:(display),drug:(display,name,strength),dose,doseUnits:(display),"
                "frequency:(display,name),duration,durationUnits:(display),quantity,route:(display),asNeeded))"
            ),
            (
                f"encounter?patient={patient_uuid}"
                "&v=custom:(uuid,encounterDatetime,visit:(uuid),encounterType:(uuid,display),form:(name,display,uuid),"
                "obs:(uuid,display,obsDatetime,voided,concept:(uuid,name,display),value,"
                "groupMembers:(uuid,display,obsDatetime,voided,concept:(uuid,name,display),value,"
                "groupMembers:(uuid,display,obsDatetime,voided,concept:(uuid,name,display),value,"
                "groupMembers:(uuid,display,obsDatetime,voided,concept:(uuid,name,display),value,"
                "groupMembers:(uuid,display,obsDatetime,voided,concept:(uuid,name,display),value))))),"
                "orders:(display,action,instructions,commentToFulfiller,dateActivated,dateCreated,orderType:(display),type,"
                "concept:(display),drug:(display),dose,doseUnits:(display),frequency:(display),"
                "duration,durationUnits:(display),quantity,route:(display)))"
            ),
            (
                f"encounter?patient={patient_uuid}"
                "&v=custom:(uuid,encounterDatetime,visit:(uuid),encounterType:(uuid,display),form:(name,display,uuid),"
                "obs:(uuid,display,obsDatetime,concept:(uuid,name,display),value,groupMembers:(uuid,display,obsDatetime,concept:(uuid,name,display),value,groupMembers:(uuid,display,obsDatetime,concept:(uuid,name,display),value,groupMembers:(uuid,display,obsDatetime,concept:(uuid,name,display),value)))),"
                "orders:(display,dateActivated,dateCreated,orderType:(display),concept:(display)))"
            ),
            (
                f"encounter?patient={patient_uuid}"
                "&v=custom:(uuid,encounterDatetime,visit:(uuid),encounterType:(uuid,display),form:(name,display,uuid),"
                "obs:(uuid,display,obsDatetime,concept:(uuid,name,display),value,groupMembers:(uuid,display,obsDatetime,concept:(uuid,name,display),value,groupMembers:(uuid,display,obsDatetime,concept:(uuid,name,display),value,groupMembers:(uuid,display,obsDatetime,concept:(uuid,name,display),value)))))"
            ),
            f"encounter?patient={patient_uuid}&v=full",
            f"encounter?patient={patient_uuid}&v=default",
        ]
        last_err: Optional[Exception] = None
        for path in preferred_paths:
            try:
                results = self.get_all_results(path)
                if isinstance(results, list):
                    return results
            except (requests.HTTPError, requests.exceptions.RequestException) as exc:
                status = exc.response.status_code if isinstance(exc, requests.HTTPError) and exc.response is not None else 0
                if _is_fatal_auth_or_tls_error(exc) or status in (429, 502, 503, 504):
                    raise
                last_err = exc
                logger.warning("OpenMRS /encounter fallback triggered for %s (status=%s): %s", patient_uuid, status, exc)
                continue
        if last_err is not None:
            raise last_err
        return []

    def get_bahmni_diagnoses(self, patient_uuid: str) -> List[Dict]:
        """Fetch Bahmni 0.93 built-in patient diagnoses (gracefully returns [] if endpoint unavailable)."""
        for path in (
            f"bahmnicore/diagnosis/search?patientUuid={patient_uuid}",
            f"bahmnicore/diagnosis?patientUuid={patient_uuid}",
        ):
            try:
                payload = self.get_json(f"{self.base_url}/{path.lstrip('/')}")
                if isinstance(payload, list):
                    return [d for d in payload if isinstance(d, dict)]
                if isinstance(payload, dict):
                    for key in ("results", "diagnoses", "data"):
                        val = payload.get(key)
                        if isinstance(val, list):
                            return [d for d in val if isinstance(d, dict)]
            except (requests.HTTPError, requests.exceptions.RequestException) as exc:
                status = exc.response.status_code if isinstance(exc, requests.HTTPError) and exc.response is not None else 0
                if _is_fatal_auth_or_tls_error(exc) or status in (429, 502, 503, 504):
                    raise
                if status not in (400, 404, 501):
                    logger.warning("Bahmni diagnoses endpoint %s failed for %s (status=%s): %s", path, patient_uuid, status, exc)
                continue
        return []

    def get_bahmni_drug_orders(self, patient_uuid: str) -> List[Dict]:
        """Fetch Bahmni 0.93 built-in prescribed & active drug orders (gracefully returns [] if unavailable)."""
        for path in (
            f"bahmnicore/drugOrders/prescribedAndActive?patientUuid={patient_uuid}",
            f"bahmnicore/drugOrders/active?patientUuid={patient_uuid}",
        ):
            try:
                payload = self.get_json(f"{self.base_url}/{path.lstrip('/')}")
                if isinstance(payload, list):
                    return [d for d in payload if isinstance(d, dict)]
                if isinstance(payload, dict):
                    out: List[Dict] = []
                    for key in ("prescribedDrugOrders", "activeDrugOrders", "results", "drugOrders"):
                        val = payload.get(key)
                        if isinstance(val, list):
                            out.extend(d for d in val if isinstance(d, dict))
                    if out:
                        return out
            except (requests.HTTPError, requests.exceptions.RequestException) as exc:
                status = exc.response.status_code if isinstance(exc, requests.HTTPError) and exc.response is not None else 0
                if _is_fatal_auth_or_tls_error(exc) or status in (429, 502, 503, 504):
                    raise
                if status not in (400, 404, 501):
                    logger.warning("Bahmni drugOrders endpoint %s failed for %s (status=%s): %s", path, patient_uuid, status, exc)
                continue
        return []

    def get_bahmni_lab_order_results(self, patient_uuid: str) -> List[Dict]:
        """Fetch Bahmni 0.93 built-in OpenELIS lab order results (gracefully returns [] if unavailable)."""
        for path in (
            f"bahmnicore/labOrderResults?patientUuid={patient_uuid}",
        ):
            try:
                payload = self.get_json(f"{self.base_url}/{path.lstrip('/')}")
                if isinstance(payload, list):
                    return [d for d in payload if isinstance(d, dict)]
                if isinstance(payload, dict):
                    results = payload.get("results") or payload.get("labOrderResults")
                    if isinstance(results, list):
                        return [d for d in results if isinstance(d, dict)]
            except (requests.HTTPError, requests.exceptions.RequestException) as exc:
                status = exc.response.status_code if isinstance(exc, requests.HTTPError) and exc.response is not None else 0
                if _is_fatal_auth_or_tls_error(exc) or status in (429, 502, 503, 504):
                    raise
                if status not in (400, 404, 501):
                    logger.warning("Bahmni labOrderResults endpoint %s failed for %s (status=%s): %s", path, patient_uuid, status, exc)
                continue
        return []
