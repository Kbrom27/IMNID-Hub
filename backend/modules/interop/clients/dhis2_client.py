from __future__ import annotations

import json
import logging
import re
import time
from decimal import Decimal, InvalidOperation
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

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

try:
    from config import BLANK_MARKERS
except ImportError:
    from backend.modules.interop.config import BLANK_MARKERS

try:
    from models import ImportValueIssue, ProgramConfig
except ImportError:
    from backend.modules.interop.models import ImportValueIssue, ProgramConfig

try:
    from utils import blank_to_empty, normalize_date
except ImportError:
    from backend.modules.interop.utils import blank_to_empty, normalize_date


def _install_connection_retries(session: requests.Session) -> None:
    retry = NoSslRetry(
        total=5,
        connect=5,
        read=5,
        backoff_factor=1.0,
        status_forcelist=(429, 502, 503, 504),
        respect_retry_after_header=True,
        allowed_methods=frozenset({"GET", "HEAD", "OPTIONS", "TRACE", "PUT", "DELETE"}),
    )
    adapter = HTTPAdapter(max_retries=retry)
    session.mount("http://", adapter)
    session.mount("https://", adapter)


EVENT_DATE_HINTS = (
    "event date",
    "admission date",
    "date and time of admission",
    "date of delivery",
    "date of birth",
    "evaluation date",
    "date of referral",
    "discharge date",
    "date of visit",
    "date form filled",
)


class Dhis2RequestError(RuntimeError):
    def __init__(self, method: str, url: str, status_code: int, payload: object) -> None:
        self.method = method
        self.url = url
        self.status_code = status_code
        self.payload = payload
        super().__init__(f"{method} {url} failed: {payload}")


def normalize_dhis2_base_url(raw: str) -> str:
    value = str(raw or "").strip().rstrip("/")
    if not value:
        raise ValueError("DHIS2 URL is required.")
    if not value.startswith(("http://", "https://")):
        value = f"http://{value}"
    # Strip pasted DHIS2 web UI paths (e.g. /dhis-web-login/) while preserving valid context paths (e.g. /dhis)
    value = re.sub(r"/dhis-web-[a-z0-9-]+(?:/.*)?$", "", value, flags=re.IGNORECASE).rstrip("/")
    lower = value.lower()
    if lower.endswith("/api"):
        return value
    if "/api/" in lower:
        return value.rstrip("/")
    return f"{value}/api"


def today_date() -> str:
    import os
    from datetime import datetime, timedelta, timezone
    tz_name = os.environ.get("APP_TIMEZONE") or os.environ.get("TZ") or "Africa/Addis_Ababa"
    try:
        from zoneinfo import ZoneInfo
        return datetime.now(ZoneInfo(tz_name)).strftime("%Y-%m-%d")
    except Exception:
        if tz_name == "Africa/Addis_Ababa":
            return datetime.now(timezone(timedelta(hours=3))).strftime("%Y-%m-%d")
        return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def normalize_time_value(value: str) -> str:
    raw = str(value or "").strip()
    match = re.search(r"(?:\b|T|\s)(\d{1,2}):(\d{2})(?::\d{2})?(?:\s*(AM|PM))?", raw, flags=re.IGNORECASE)
    if not match:
        return ""
    hour = int(match.group(1))
    minute = match.group(2)
    ampm = (match.group(3) or "").upper()
    if ampm == "PM" and 1 <= hour <= 11:
        hour += 12
    elif ampm == "AM" and hour == 12:
        hour = 0
    if hour > 23 or int(minute) > 59:
        return ""
    return f"{hour:02d}:{minute}"


def normalize_datetime_value(value: str) -> str:
    date_value = normalize_date(value)
    if not date_value or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date_value):
        return ""
    time_value = normalize_time_value(value)
    if time_value:
        return f"{date_value}T{time_value}:00"
    return f"{date_value}T00:00:00"


def normalize_numeric_value(value: str, integer_only: bool) -> str:
    cleaned = str(value or "").strip().replace(",", "")
    if not cleaned:
        return ""
    # Extract the first signed decimal/integer token so "3.5 kg" -> 3.5 (not 35!) and "120/80" -> 120
    token_match = re.search(r"[-+]?\d+(?:\.\d+)?", cleaned)
    if not token_match:
        return ""
    token = token_match.group(0)
    try:
        dec = Decimal(token)
    except (InvalidOperation, ValueError, TypeError):
        return ""
    if integer_only:
        return str(int(dec))
    # Preserve clean normalized decimal string without scientific notation
    return format(dec.normalize(), "f") if "." in token else str(int(dec))


def normalize_label(value: str) -> str:
    cleaned = (
        str(value or "")
        .replace("\u2019", "'")
        .replace("`", "'")
        .replace("\u201c", '"')
        .replace("\u201d", '"')
        .strip()
        .lower()
    )
    cleaned = re.sub(r"'s\b", "", cleaned)
    cleaned = re.sub(r"[^a-z0-9]+", " ", cleaned)
    parts = []
    for part in cleaned.split():
        if len(part) > 4 and part.endswith("s") and not part.endswith("ss"):
            part = part[:-1]
        parts.append(part)
    return " ".join(parts)


def option_tokens(value: str) -> tuple[str, ...]:
    normalized = normalize_label(value)
    if not normalized:
        return ()
    return tuple(sorted(set(normalized.split())))


def split_option_parts(value: str, multi_value: bool) -> List[str]:
    text = str(value or "").strip()
    if not text:
        return []
    if not multi_value:
        return [text]
    parts = re.split(r"\s*[|;,]\s*", text)
    return [part.strip() for part in parts if part.strip()]


def parse_option_codes(
    options_text: str,
) -> tuple[Dict[str, str], Dict[str, str], List[tuple[tuple[str, ...], str]]]:
    code_map: Dict[str, str] = {}
    label_map: Dict[str, str] = {}
    token_map: List[tuple[tuple[str, ...], str]] = []

    for option in str(options_text or "").split(";"):
        option = option.strip()
        if not option:
            continue
        if ":" in option:
            code, label = option.split(":", 1)
        else:
            code = option
            label = option
        code = code.strip()
        label = label.strip()
        if not code and not label:
            continue
        canonical_code = code or label
        canonical_label = label or code
        if code:
            code_map[code.casefold()] = canonical_code
        label_map[normalize_label(canonical_code)] = canonical_code
        label_map[normalize_label(canonical_label)] = canonical_code
        token_map.append((option_tokens(canonical_label), canonical_code))

    return code_map, label_map, token_map


def normalize_boolean_token(value: str) -> Optional[str]:
    normalized = normalize_label(value)
    if normalized in {"1", "true", "t", "yes", "y"}:
        return "true"
    if normalized in {"0", "false", "f", "no", "n"}:
        return "false"
    return None


def resolve_option_code(
    part: str,
    code_map: Dict[str, str],
    label_map: Dict[str, str],
    token_map: Sequence[tuple[tuple[str, ...], str]],
) -> str:
    from difflib import SequenceMatcher

    exact_code = code_map.get(part.casefold())
    if exact_code:
        return exact_code

    normalized = normalize_label(part)
    mapped = label_map.get(normalized)
    if mapped:
        return mapped

    boolean_value = normalize_boolean_token(part)
    if boolean_value == "true" and "1" in code_map:
        return code_map["1"]
    if boolean_value == "false" and "0" in code_map:
        return code_map["0"]

    part_token_set = set(option_tokens(part))
    best_code = ""
    best_score = 0.0
    for option_token_tuple, option_code in token_map:
        option_token_set = set(option_token_tuple)
        if not option_token_set:
            continue
        if part_token_set and option_token_set.issubset(part_token_set):
            score = 0.9 + (len(option_token_set) / max(len(part_token_set), 1)) * 0.05
        else:
            score = SequenceMatcher(None, normalized, normalize_label(" ".join(option_token_tuple))).ratio()
        if score > best_score:
            best_score = score
            best_code = option_code

    return best_code if best_score >= 0.84 else ""


def looks_like_uid(value: str) -> bool:
    return bool(re.fullmatch(r"[A-Za-z][A-Za-z0-9]{10}", value or ""))


def reference_id(value: object) -> str:
    if isinstance(value, dict):
        for key in ("id", "uid", "programStage", "program", "trackedEntityInstance", "enrollment"):
            candidate = str(value.get(key) or "").strip()
            if candidate:
                return candidate
        return ""
    return str(value or "").strip()


def patient_label(row: Dict[str, str]) -> str:
    candidates = [
        "Patient",
        "patient",
        "Patient Name",
        "Full Name",
        "Name",
        "MRN",
        "Record ID",
    ]
    for column in candidates:
        value = blank_to_empty(row.get(column, ""))
        if value:
            return value
    return ""


def format_dhis2_error(exc: Exception) -> str:
    if isinstance(exc, Dhis2RequestError):
        payload = exc.payload
        if isinstance(payload, (dict, list)):
            return json.dumps(payload, ensure_ascii=True)
        return str(payload)
    return str(exc)


def invalid_value_reason(data_type: str, options_text: str) -> str:
    if options_text:
        return "Value is not a configured DHIS2 option and was discarded."
    if data_type in {"DATE", "TIME", "DATETIME"}:
        return f"Value could not be converted to DHIS2 {data_type} format and was discarded."
    if data_type in {
        "INTEGER", "INTEGER_ZERO_OR_POSITIVE", "INTEGER_POSITIVE",
        "INTEGER_NEGATIVE", "NUMBER", "PERCENTAGE", "UNIT_INTERVAL",
    }:
        return f"Value could not be converted to DHIS2 {data_type} format and was discarded."
    return "Value could not be normalized for DHIS2 and was discarded."


def add_import_value_issue(
    issues: Optional[List[ImportValueIssue]],
    row: Dict[str, str],
    config: ProgramConfig,
    stage: str,
    column: str,
    field_name: str,
    field_id: str,
    value: str,
    reason: str,
    *,
    allow_blank_value: bool = False,
) -> None:
    cleaned_val = blank_to_empty(value)
    if issues is None:
        return
    if not cleaned_val and not allow_blank_value:
        # Still record blank values when DHIS2 specifically rejected a missing mandatory/required field
        low_reason = str(reason or "").lower()
        if not any(tok in low_reason for tok in ("mandatory", "required", "missing", "compulsory", "error")):
            return
    issues.append(
        ImportValueIssue(
            record_id=blank_to_empty(row.get("Record ID", "")),
            patient=patient_label(row),
            program=config.program_label,
            stage=stage,
            column=column,
            field_name=field_name,
            field_id=field_id,
            value=cleaned_val,
            reason=reason,
        )
    )


class Dhis2Client:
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
        self.base_url = normalize_dhis2_base_url(base_url)
        self._pinned_ca = bool((ca_cert_pem or "").strip() or ca_bundle_path or isinstance(tls_verify, str))
        self.session = requests.Session()
        if isinstance(tls_verify, str):
            self.session.verify = tls_verify
        else:
            self.session.verify = resolve_tls_verify(
                verify_tls=tls_verify,
                ca_bundle_path=ca_bundle_path,
                ca_cert_pem=ca_cert_pem,
                system="dhis2",
            )
        self.session.auth = (username, password)
        self.org_unit_cache: Dict[str, str] = {}
        self._mother_neonate_rel_type: Optional[str] = None
        _install_connection_retries(self.session)

    def _request(self, method: str, path: str, **kwargs) -> Dict:
        url = f"{self.base_url}/{path.lstrip('/')}"
        kwargs.setdefault("timeout", (15, 120))
        try:
            response = self.session.request(method, url, **kwargs)
        except requests.exceptions.SSLError:
            if self.session.verify is True and not self._pinned_ca and should_allow_lan_self_signed_fallback(url):
                import urllib3
                urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
                self.session.verify = False
                response = self.session.request(method, url, **kwargs)
            else:
                raise
        if response.status_code >= 400:
            try:
                payload = response.json()
            except ValueError:
                payload = response.text
            raise Dhis2RequestError(method, url, response.status_code, payload)
        if not response.text.strip():
            return {}
        try:
            return response.json()
        except ValueError:
            snippet = response.text.strip()[:300]
            raise Dhis2RequestError(
                method,
                url,
                response.status_code,
                f"Expected JSON from DHIS2 but received non-JSON response (possible login redirect/proxy error): {snippet}",
            )

    def validate_credentials(self) -> None:
        self._request("GET", "me.json", params={"fields": "id,displayName,username"})

    def _request_retry_connection(
        self,
        method: str,
        path: str,
        *,
        verify,
        attempts: int = 3,
        backoff: float = 1.5,
        **kwargs,
    ) -> object:
        last_error: Optional[Exception] = None
        for attempt in range(attempts):
            try:
                return self._request(method, path, **kwargs)
            except (requests.ConnectionError, requests.Timeout, Dhis2RequestError) as exc:
                if isinstance(exc, requests.exceptions.RetryError):
                    raise
                if isinstance(exc, Dhis2RequestError) and exc.status_code not in (429, 502, 503, 504):
                    raise
                last_error = exc
                if attempt == attempts - 1:
                    break
                applied = None
                try:
                    applied = verify()
                except Exception:
                    applied = None
                if applied:
                    return applied
                time.sleep(backoff * (attempt + 1))
        assert last_error is not None
        raise last_error

    @staticmethod
    def _extract_import_reference(payload: Dict) -> str:
        response = payload.get("response") if isinstance(payload, dict) else None
        candidates = []
        if isinstance(response, dict):
            candidates.append(str(response.get("reference") or "").strip())
            import_summaries = response.get("importSummaries") or []
            if import_summaries:
                candidates.append(str(import_summaries[0].get("reference") or "").strip())
        import_summaries = payload.get("importSummaries") if isinstance(payload, dict) else None
        if isinstance(import_summaries, list) and import_summaries:
            candidates.append(str(import_summaries[0].get("reference") or "").strip())
        candidates.append(str(payload.get("reference") or "").strip() if isinstance(payload, dict) else "")

        for candidate in candidates:
            if looks_like_uid(candidate):
                return candidate
        return ""

    @staticmethod
    def _extract_conflicting_data_elements(error: Dhis2RequestError) -> List[str]:
        payload = error.payload if isinstance(error.payload, dict) else {}
        conflicts: List[Dict] = []

        def collect_conflicts(value: object) -> None:
            if isinstance(value, dict):
                if any(
                    key in value
                    for key in (
                        "object", "uid", "dataElement", "attribute",
                        "message", "errorMessage", "errorCode",
                    )
                ):
                    conflicts.append(value)
                nested = value.get("conflicts")
                if isinstance(nested, list):
                    conflicts.extend(item for item in nested if isinstance(item, dict))
                for key in (
                    "response", "importSummaries", "importSummary",
                    "validationReport", "validationReports",
                    "trackerTypeReport", "objectReports", "errorReports",
                ):
                    if key in value:
                        collect_conflicts(value[key])
            elif isinstance(value, list):
                for item in value:
                    collect_conflicts(item)

        collect_conflicts(payload)

        data_elements: List[str] = []
        for conflict in conflicts:
            object_id = str(
                conflict.get("object")
                or conflict.get("uid")
                or conflict.get("dataElement")
                or conflict.get("attribute")
                or ""
            ).strip()
            raw_value_text = str(
                conflict.get("value")
                or conflict.get("message")
                or conflict.get("errorMessage")
                or conflict.get("errorCode")
                or ""
            ).strip()
            value_code = raw_value_text.casefold()
            value_rejected = (
                value_code.startswith("value_not_valid")
                or "not valid" in value_code
                or "not a valid" in value_code
                or "invalid" in value_code
                or "option" in value_code
                or "value_type" in value_code
                or "positive" in value_code
                or "negative" in value_code
                or "future" in value_code
                or "boolean" in value_code
                or "integer" in value_code
                or "number" in value_code
                or "format" in value_code
            )
            if value_rejected:
                candidates = [object_id]
                # Extract 11-char DHIS2 UIDs from ORIGINAL-CASE text (not lowercased!)
                candidates.extend(re.findall(r"\b[A-Za-z][A-Za-z0-9]{10}\b", raw_value_text))
                args = conflict.get("args")
                if isinstance(args, list):
                    candidates.extend(str(item or "").strip() for item in args)
                for candidate in candidates:
                    if looks_like_uid(candidate):
                        data_elements.append(candidate)
        return data_elements

    @staticmethod
    def _extract_conflict_messages(error: Dhis2RequestError) -> List[str]:
        payload = error.payload if isinstance(error.payload, dict) else {}
        messages: List[str] = []

        def collect_conflicts(value: object) -> None:
            if isinstance(value, dict):
                conflict_value = str(value.get("value") or "").strip()
                message = str(
                    value.get("message")
                    or value.get("errorMessage")
                    or value.get("errorCode")
                    or ""
                ).strip()
                if conflict_value and (
                    "option" in conflict_value.casefold()
                    or "value" in conflict_value.casefold()
                    or "invalid" in conflict_value.casefold()
                    or "not valid" in conflict_value.casefold()
                    or "positive" in conflict_value.casefold()
                    or "future" in conflict_value.casefold()
                ):
                    messages.append(conflict_value)
                elif message:
                    messages.append(message)
                nested = value.get("conflicts")
                if isinstance(nested, list):
                    for item in nested:
                        collect_conflicts(item)
                for key in (
                    "response", "importSummaries", "importSummary",
                    "validationReport", "validationReports",
                    "trackerTypeReport", "objectReports", "errorReports",
                ):
                    if key in value:
                        collect_conflicts(value[key])
            elif isinstance(value, list):
                for item in value:
                    collect_conflicts(item)

        collect_conflicts(payload)

        seen: set[str] = set()
        unique: List[str] = []
        for message in messages:
            if message and message.casefold() not in seen:
                seen.add(message.casefold())
                unique.append(message)
        return unique

    def resolve_org_unit(self, org_unit_code: str) -> str:
        code = blank_to_empty(org_unit_code)
        if not code:
            raise RuntimeError("org_unit is blank in the transformed CSV row.")
        if code in self.org_unit_cache:
            return self.org_unit_cache[code]

        if looks_like_uid(code):
            try:
                payload = self._request("GET", f"organisationUnits/{code}.json", params={"fields": "id"})
                org_unit_id = str(payload.get("id") or "").strip()
                if org_unit_id:
                    self.org_unit_cache[code] = org_unit_id
                    return org_unit_id
            except Exception:
                pass

        payload = self._request(
            "GET",
            "organisationUnits.json",
            params={
                "filter": f"code:eq:{code}",
                "fields": "id,code,name",
                "paging": "false",
            },
        )
        organisation_units = payload.get("organisationUnits") or []
        if not organisation_units:
            raise RuntimeError(f"No DHIS2 organisation unit was found for org_unit code '{code}'.")

        org_unit_id = str(organisation_units[0].get("id") or "").strip()
        if not org_unit_id:
            raise RuntimeError(f"Organisation unit lookup for '{code}' returned no UID.")

        self.org_unit_cache[code] = org_unit_id
        return org_unit_id

    def search_tracked_entity(
        self,
        record_attribute_id: str,
        record_id: str,
        tracked_entity_type: str = "",
        program_uid: str = "",
        org_unit_id: str = "",
    ) -> Optional[Dict]:
        params = {
            "filter": f"{record_attribute_id}:EQ:{record_id}",
            "fields": (
                "trackedEntityInstance,orgUnit,attributes[attribute,value],"
                "enrollments[enrollment,program,status,events[event,programStage,eventDate,status,dataValues[dataElement,value]]]"
            ),
            "paging": "false",
        }
        if tracked_entity_type:
            params["trackedEntityType"] = tracked_entity_type
        if program_uid:
            params["program"] = program_uid
        if org_unit_id:
            params["ou"] = org_unit_id
        else:
            params["ouMode"] = "ACCESSIBLE"

        payload = self._request(
            "GET",
            "trackedEntityInstances.json",
            params=params,
        )
        instances = payload.get("trackedEntityInstances") or []
        return instances[0] if instances else None

    def _discard_conflicting_attributes(
        self,
        error: Dhis2RequestError,
        attributes: List[Dict[str, str]],
        config: ProgramConfig,
        row: Optional[Dict[str, str]] = None,
        issues: Optional[List[ImportValueIssue]] = None,
    ) -> List[Dict[str, str]]:
        conflicting_ids = {uid.casefold() for uid in self._extract_conflicting_data_elements(error)}
        conflicting_ids.discard(config.record_id_attribute_id.casefold())
        if not conflicting_ids:
            return attributes

        conflict_messages = self._extract_conflict_messages(error)
        reason_detail = " ".join(conflict_messages) if conflict_messages else format_dhis2_error(error)

        attribute_fields = {field.attribute_id: field for field in config.attributes.values()}
        for item in attributes:
            attribute_id = str(item.get("attribute") or "")
            if attribute_id.casefold() not in conflicting_ids or row is None:
                continue
            field = attribute_fields.get(attribute_id)
            add_import_value_issue(
                issues,
                row,
                config,
                "Tracked Entity Attributes",
                field.header if field else attribute_id,
                field.attribute_name if field else attribute_id,
                attribute_id,
                str(item.get("value") or ""),
                f"DHIS2 rejected this attribute value during import, so the value was discarded and the tracked entity was retried. ({reason_detail})",
            )

        return [
            item
            for item in attributes
            if str(item.get("attribute") or "").casefold() not in conflicting_ids
        ]

    def get_tracked_entity(self, tei_id: str) -> Dict:
        return self._request(
            "GET",
            f"trackedEntityInstances/{tei_id}.json",
            params={
                "fields": (
                    "trackedEntityInstance,orgUnit,attributes[attribute,value],"
                    "enrollments[enrollment,program,status,events[event,programStage,eventDate,status,dataValues[dataElement,value]]]"
                )
            },
        )

    def create_tracked_entity(
        self,
        config: ProgramConfig,
        org_unit_id: str,
        attributes: List[Dict[str, str]],
        row: Optional[Dict[str, str]] = None,
        issues: Optional[List[ImportValueIssue]] = None,
    ) -> str:
        submitted_attributes = list(attributes)
        record_id = next(
            (
                value["value"]
                for value in attributes
                if value["attribute"] == config.record_id_attribute_id
            ),
            "",
        )

        def _already_created() -> str:
            created = self.search_tracked_entity(
                record_attribute_id=config.record_id_attribute_id,
                record_id=record_id,
                tracked_entity_type=config.tracked_entity_type,
            )
            return str(created.get("trackedEntityInstance") or "").strip() if created else ""

        while True:
            try:
                payload = self._request_retry_connection(
                    "POST",
                    "trackedEntityInstances",
                    verify=_already_created,
                    json={
                        "trackedEntityType": config.tracked_entity_type,
                        "orgUnit": org_unit_id,
                        "attributes": submitted_attributes,
                    },
                )
                break
            except Dhis2RequestError as exc:
                filtered = self._discard_conflicting_attributes(
                    error=exc,
                    attributes=submitted_attributes,
                    config=config,
                    row=row,
                    issues=issues,
                )
                if len(filtered) == len(submitted_attributes):
                    raise
                submitted_attributes = filtered

        created_id = (
            payload
            if isinstance(payload, str) and looks_like_uid(payload)
            else self._extract_import_reference(payload)
        )
        if created_id:
            return created_id

        record_id = next(
            (
                value["value"]
                for value in attributes
                if value["attribute"] == config.record_id_attribute_id
            ),
            "",
        )
        created = self.search_tracked_entity(
            record_attribute_id=config.record_id_attribute_id,
            record_id=record_id,
            tracked_entity_type=config.tracked_entity_type,
        )
        if not created:
            raise RuntimeError(f"Tracked entity '{record_id}' was created but could not be looked up afterwards.")
        return str(created.get("trackedEntityInstance") or "").strip()

    def update_tracked_entity(
        self,
        tei_id: str,
        config: ProgramConfig,
        org_unit_id: str,
        attributes: List[Dict[str, str]],
        row: Optional[Dict[str, str]] = None,
        issues: Optional[List[ImportValueIssue]] = None,
    ) -> None:
        submitted_attributes = list(attributes)
        while True:
            try:
                self._request(
                    "PUT",
                    f"trackedEntityInstances/{tei_id}",
                    json={
                        "trackedEntityInstance": tei_id,
                        "trackedEntityType": config.tracked_entity_type,
                        "orgUnit": org_unit_id,
                        "attributes": submitted_attributes,
                    },
                )
                return
            except Dhis2RequestError as exc:
                filtered = self._discard_conflicting_attributes(
                    error=exc,
                    attributes=submitted_attributes,
                    config=config,
                    row=row,
                    issues=issues,
                )
                if len(filtered) == len(submitted_attributes):
                    raise
                submitted_attributes = filtered

    def ensure_enrollment(
        self,
        tei: Dict,
        config: ProgramConfig,
        org_unit_id: str,
        enrollment_date: str,
        status: str = "ACTIVE",
    ) -> Dict:
        target_status = "COMPLETED" if str(status or "").strip().upper() == "COMPLETED" else "ACTIVE"
        enrollments = tei.get("enrollments") or []
        for enrollment in enrollments:
            if reference_id(enrollment.get("program")) == config.program_uid:
                existing_status = str(enrollment.get("status") or "ACTIVE").strip().upper()
                if target_status == "COMPLETED" and existing_status != "COMPLETED":
                    enr_uid = str(enrollment.get("enrollment") or "").strip()
                    if enr_uid:
                        self._request(
                            "PUT",
                            f"enrollments/{enr_uid}",
                            json={
                                "enrollment": enr_uid,
                                "trackedEntityInstance": tei["trackedEntityInstance"],
                                "program": config.program_uid,
                                "orgUnit": str(enrollment.get("orgUnit") or org_unit_id),
                                "enrollmentDate": enrollment.get("enrollmentDate") or enrollment_date,
                                "incidentDate": enrollment.get("incidentDate") or enrollment_date,
                                "status": "COMPLETED",
                            },
                        )
                        enrollment["status"] = "COMPLETED"
                return enrollment

        self._request(
            "POST",
            "enrollments",
            json={
                "trackedEntityInstance": tei["trackedEntityInstance"],
                "program": config.program_uid,
                "orgUnit": org_unit_id,
                "enrollmentDate": enrollment_date,
                "incidentDate": enrollment_date,
                "status": target_status,
            },
        )

        refreshed = self.get_tracked_entity(tei["trackedEntityInstance"])
        for enrollment in refreshed.get("enrollments") or []:
            if reference_id(enrollment.get("program")) == config.program_uid:
                return enrollment
        raise RuntimeError(
            f"Enrollment for program {config.program_uid} could not be found after creation."
        )

    @staticmethod
    def match_existing_event(
        existing_events: Sequence[Dict],
        program_stage_id: str,
        event_date: str,
        *,
        repeatable: bool = False,
        match_keys: Optional[Sequence[Tuple[str, str]]] = None,
        claimed_event_uids: Optional[set] = None,
    ) -> Optional[Dict]:
        """
        Match an existing event in DHIS2:
        - Non-repeatable stage: match by programStage UID.
        - Repeatable stage without match_keys: match by (programStage, eventDate[:10]),
          skipping UIDs already claimed by earlier events in the same sync run.
        - Repeatable stage with match_keys (e.g. multiple Drug Orders or hourly Partograph
          observations on the same calendar day): match strictly by (programStage, eventDate[:10],
          dataElement match_keys) so distinct same-day events coexist without overwriting each other
          and repeat syncs update idempotently.
        """
        target_stage = str(program_stage_id or "").strip()
        target_day = str(event_date or "")[:10]
        claimed = claimed_event_uids or set()
        stage_matches = [
            ev for ev in (existing_events or [])
            if reference_id(ev.get("programStage")) == target_stage
            and str(ev.get("event") or "").strip() not in claimed
        ]
        if not stage_matches:
            return None
        if not repeatable:
            return stage_matches[-1]

        same_day = [
            ev for ev in stage_matches
            if (
                str(ev.get("occurredAt") or ev.get("eventDate") or "")[:10] == target_day
                and bool(target_day)
            )
        ]
        if not same_day:
            return None

        norm_keys = [
            (str(de).strip(), str(val).strip().casefold())
            for de, val in (match_keys or [])
            if str(de).strip() and str(val).strip()
        ]
        if norm_keys:
            for ev in reversed(same_day):
                ev_dvs = {
                    str(dv.get("dataElement") or "").strip(): str(dv.get("value") if dv.get("value") is not None else "").strip().casefold()
                    for dv in (ev.get("dataValues") or [])
                    if isinstance(dv, dict)
                }
                if all(ev_dvs.get(de) == val for de, val in norm_keys):
                    return ev
            return None

        return same_day[-1]

    def search_tracked_entities_batch(
        self,
        *,
        record_attribute_id: str,
        record_ids: Sequence[str],
        tracked_entity_type: str = "",
        program_uid: str = "",
        org_unit_id: str = "",
    ) -> Dict[str, Dict]:
        """
        Batch-resolve existing DHIS2 2.41 tracked entities by Record ID attribute using
        GET /api/tracker/trackedEntities (falling back to per-record legacy lookup if needed).
        Returns {record_id: normalized_tei_dict}.
        """
        unique_ids = list(dict.fromkeys(str(r).strip() for r in record_ids if str(r).strip()))
        if not unique_ids:
            return {}

        found: Dict[str, Dict] = {}
        # Try DHIS2 2.41 /api/tracker/trackedEntities batch IN filter in <=40-ID chunks with explicit pagination
        # (DHIS2 2.41 ignores paging=false and defaults to pageSize=50; chunking also avoids HTTP 414 URI limits).
        try:
            chunk_size = 40
            page_size = 50
            for start in range(0, len(unique_ids), chunk_size):
                id_chunk = unique_ids[start : start + chunk_size]
                page = 1
                while True:
                    params: Dict[str, str] = {
                        "filter": f"{record_attribute_id}:IN:{';'.join(id_chunk)}",
                        "fields": (
                            "trackedEntity,orgUnit,trackedEntityType,attributes[attribute,value],"
                            "enrollments[enrollment,program,status,enrolledAt,events[event,programStage,occurredAt,status,dataValues[dataElement,value]]]"
                        ),
                        "page": str(page),
                        "pageSize": str(page_size),
                    }
                    if program_uid:
                        params["program"] = program_uid
                    elif tracked_entity_type:
                        params["trackedEntityType"] = tracked_entity_type
                    if org_unit_id:
                        params["orgUnit"] = org_unit_id
                        params["orgUnitMode"] = "SELECTED"
                    else:
                        params["orgUnitMode"] = "ACCESSIBLE"

                    payload = self._request("GET", "tracker/trackedEntities", params=params)
                    instances = payload.get("trackedEntities") or payload.get("instances") or []
                    for inst in instances:
                        tei_uid = str(inst.get("trackedEntity") or inst.get("trackedEntityInstance") or "").strip()
                        if not tei_uid:
                            continue
                        normalized = dict(inst)
                        normalized.setdefault("trackedEntity", tei_uid)
                        normalized.setdefault("trackedEntityInstance", tei_uid)
                        for attr in inst.get("attributes") or []:
                            if str(attr.get("attribute") or "") == record_attribute_id:
                                rid = str(attr.get("value") or "").strip()
                                if rid:
                                    found[rid] = normalized
                                    break
                    next_page = payload.get("nextPage")
                    pager = payload.get("pager") if isinstance(payload.get("pager"), dict) else {}
                    try:
                        page_count = int(payload.get("pageCount") or pager.get("pageCount") or 0)
                    except (TypeError, ValueError):
                        page_count = 0
                    if next_page or (page_count > page) or (len(instances) >= page_size):
                        page += 1
                        if page > 20:
                            break
                    else:
                        break
            return found
        except Dhis2RequestError as exc:
            if exc.status_code not in (400, 404, 405, 409, 414):
                raise
            logger.warning("DHIS2 batch TEI lookup returned HTTP %s; falling back to per-record search.", exc.status_code)
        except (requests.exceptions.SSLError, requests.exceptions.RetryError):
            raise
        except Exception as exc:
            logger.warning("DHIS2 batch TEI lookup failed (%s); falling back to per-record search.", exc)

        # Fallback: legacy per-record lookup
        for rid in unique_ids:
            existing = self.search_tracked_entity(
                record_attribute_id=record_attribute_id,
                record_id=rid,
                tracked_entity_type=tracked_entity_type,
                program_uid=program_uid,
                org_unit_id=org_unit_id,
            )
            if existing:
                tei_uid = str(existing.get("trackedEntityInstance") or existing.get("trackedEntity") or "").strip()
                existing.setdefault("trackedEntity", tei_uid)
                found[rid] = existing
        return found

    def post_tracker_bundle(
        self,
        tracked_entities: Sequence[Dict[str, Any]],
        *,
        import_strategy: str = "CREATE_AND_UPDATE",
        atomic_mode: str = "OBJECT",
        verify=None,
    ) -> Dict[str, Any]:
        """
        Submit a batched DHIS2 2.41 Tracker bundle via
        POST /api/tracker?async=false&importStrategy=CREATE_AND_UPDATE&atomicMode=OBJECT.
        """
        params = {
            "async": "false",
            "importStrategy": import_strategy,
            "atomicMode": atomic_mode,
        }
        body = {"trackedEntities": list(tracked_entities)}
        if verify is not None:
            result = self._request_retry_connection(
                "POST",
                "tracker",
                verify=verify,
                params=params,
                json=body,
            )
            return result if isinstance(result, dict) else {}
        return self._request("POST", "tracker", params=params, json=body)

    @staticmethod
    def extract_tracker_error_reports(payload: Any) -> List[Dict[str, Any]]:
        """Extract DHIS2 2.41 validationReport.errorReports entries from either a 200 or 4xx Tracker response."""
        if not isinstance(payload, dict):
            return []
        reports: List[Dict[str, Any]] = []
        vr = payload.get("validationReport")
        if isinstance(vr, dict) and isinstance(vr.get("errorReports"), list):
            reports.extend(r for r in vr["errorReports"] if isinstance(r, dict))
        resp = payload.get("response")
        if isinstance(resp, dict):
            vr2 = resp.get("validationReport")
            if isinstance(vr2, dict) and isinstance(vr2.get("errorReports"), list):
                reports.extend(r for r in vr2["errorReports"] if isinstance(r, dict))
        return reports

    def upsert_event(
        self,
        tei_id: str,
        enrollment_id: str,
        org_unit_id: str,
        event_payload: Dict[str, object],
        existing_enrollment: Dict,
        program_uid: str,
        config: Optional[ProgramConfig] = None,
        row: Optional[Dict[str, str]] = None,
        issues: Optional[List[ImportValueIssue]] = None,
        status: str = "ACTIVE",
        claimed_event_uids: Optional[set] = None,
    ) -> bool:
        existing_events = existing_enrollment.get("events") or []
        is_repeatable = bool(event_payload.get("repeatable", False))
        match_keys = event_payload.get("match_keys")
        existing_event = self.match_existing_event(
            existing_events,
            str(event_payload["programStage"]),
            str(event_payload.get("eventDate") or ""),
            repeatable=is_repeatable,
            match_keys=match_keys,  # type: ignore[arg-type]
            claimed_event_uids=claimed_event_uids,
        )
        if existing_event and existing_event.get("event") and claimed_event_uids is not None:
            claimed_event_uids.add(str(existing_event["event"]).strip())

        def _event_applied() -> bool:
            current = self.get_tracked_entity(tei_id)
            for enrollment in current.get("enrollments") or []:
                if reference_id(enrollment.get("program")) == program_uid:
                    matched = self.match_existing_event(
                        enrollment.get("events") or [],
                        str(event_payload["programStage"]),
                        str(event_payload.get("eventDate") or ""),
                        repeatable=is_repeatable,
                        match_keys=match_keys,  # type: ignore[arg-type]
                    )
                    if matched is not None:
                        return True
            return False

        existing_ev_status = str((existing_event or {}).get("status") or "").strip().upper()
        desired_status = "COMPLETED" if (
            existing_ev_status == "COMPLETED"
            or str(status or "").strip().upper() == "COMPLETED"
        ) else "ACTIVE"
        base_payload = {
            "program": program_uid,
            "programStage": event_payload["programStage"],
            "trackedEntityInstance": tei_id,
            "orgUnit": org_unit_id,
            "enrollment": enrollment_id,
            "eventDate": event_payload["eventDate"],
            "status": desired_status,
        }
        data_values = list(event_payload["dataValues"])
        data_value_fields = event_payload.get("data_value_fields") or {}

        while data_values:
            try:
                if existing_event and existing_event.get("event"):
                    self._request(
                        "PUT",
                        f"events/{existing_event['event']}",
                        json={
                            "event": existing_event["event"],
                            **base_payload,
                            "dataValues": data_values,
                        },
                    )
                    return True

                self._request_retry_connection(
                    "POST",
                    "events",
                    verify=_event_applied,
                    json={**base_payload, "dataValues": data_values},
                )
                return True
            except Dhis2RequestError as exc:
                conflicting_ids = {uid.casefold() for uid in self._extract_conflicting_data_elements(exc)}
                conflict_messages = self._extract_conflict_messages(exc)
                reason_detail = (
                    " ".join(conflict_messages) if conflict_messages else format_dhis2_error(exc)
                )
                if not conflicting_ids:
                    if config and row is not None:
                        for item in data_values:
                            data_element_id = str(item.get("dataElement") or "")
                            field_info = (
                                data_value_fields.get(data_element_id)
                                if isinstance(data_value_fields, dict)
                                else {}
                            ) or {}
                            add_import_value_issue(
                                issues,
                                row,
                                config,
                                str(event_payload.get("stage_name") or ""),
                                str(field_info.get("column") or data_element_id),
                                str(field_info.get("field_name") or data_element_id),
                                data_element_id,
                                str(item.get("value") or ""),
                                f"DHIS2 rejected the event but did not identify a single bad value; this value was not synced. ({reason_detail})",
                            )
                    return False
                for item in data_values:
                    data_element_id = str(item.get("dataElement") or "")
                    if data_element_id.casefold() not in conflicting_ids or not config or row is None:
                        continue
                    field_info = (
                        data_value_fields.get(data_element_id)
                        if isinstance(data_value_fields, dict)
                        else {}
                    ) or {}
                    add_import_value_issue(
                        issues,
                        row,
                        config,
                        str(event_payload.get("stage_name") or ""),
                        str(field_info.get("column") or data_element_id),
                        str(field_info.get("field_name") or data_element_id),
                        data_element_id,
                        str(item.get("value") or ""),
                        f"DHIS2 rejected this value during import, so the value was discarded and the event was retried. ({reason_detail})",
                    )
                filtered = [
                    item
                    for item in data_values
                    if str(item.get("dataElement") or "").casefold() not in conflicting_ids
                ]
                if len(filtered) == len(data_values):
                    if config and row is not None:
                        for item in data_values:
                            data_element_id = str(item.get("dataElement") or "")
                            field_info = (
                                data_value_fields.get(data_element_id)
                                if isinstance(data_value_fields, dict)
                                else {}
                            ) or {}
                            add_import_value_issue(
                                issues,
                                row,
                                config,
                                str(event_payload.get("stage_name") or ""),
                                str(field_info.get("column") or data_element_id),
                                str(field_info.get("field_name") or data_element_id),
                                data_element_id,
                                str(item.get("value") or ""),
                                f"DHIS2 rejected the event and conflicting UIDs did not match submitted data elements. ({reason_detail})",
                            )
                    return False
                data_values = filtered
                continue

        return False

    def discover_mother_neonate_relationship_type(self) -> str:
        """Discover the DHIS2 'Mother - Neonate' relationshipType UID (fallback Mym9LgC6uWZ)."""
        if self._mother_neonate_rel_type:
            return self._mother_neonate_rel_type
        try:
            payload = self._request(
                "GET",
                "relationshipTypes.json",
                params={"fields": "id,displayName,name", "paging": "false"},
            )
            for rt in payload.get("relationshipTypes") or []:
                label = f"{rt.get('displayName') or ''} {rt.get('name') or ''}".lower()
                if "mother" in label and ("neonat" in label or "newborn" in label or "child" in label):
                    self._mother_neonate_rel_type = str(rt["id"])
                    return self._mother_neonate_rel_type
        except Exception:
            pass
        self._mother_neonate_rel_type = "Mym9LgC6uWZ"
        return self._mother_neonate_rel_type

    def link_mother_neonate_relationship(
        self,
        *,
        mother_tei: str,
        neonate_tei: str,
        relationship_type_uid: Optional[str] = None,
    ) -> str:
        """
        Idempotently link a Mother TEI -> Newborn TEI in DHIS2 2.41 Tracker.
        Returns 'created', 'existing', or 'failed'.
        """
        if not mother_tei or not neonate_tei or mother_tei == neonate_tei:
            return "failed"
        rel_type = relationship_type_uid or self.discover_mother_neonate_relationship_type()

        try:
            existing_payload = self._request(
                "GET",
                f"tracker/trackedEntities/{neonate_tei}",
                params={"fields": "relationships[relationship,relationshipType,from[trackedEntity[trackedEntity]],to[trackedEntity[trackedEntity]]]"},
            )
            for rel in existing_payload.get("relationships") or []:
                if rel.get("relationshipType") != rel_type:
                    continue
                from_id = ((rel.get("from") or {}).get("trackedEntity") or {}).get("trackedEntity")
                to_id = ((rel.get("to") or {}).get("trackedEntity") or {}).get("trackedEntity")
                if {from_id, to_id} == {mother_tei, neonate_tei}:
                    return "existing"
        except Exception:
            pass

        payload = {
            "relationships": [
                {
                    "relationshipType": rel_type,
                    "from": {"trackedEntity": {"trackedEntity": mother_tei}},
                    "to": {"trackedEntity": {"trackedEntity": neonate_tei}},
                }
            ]
        }
        try:
            resp = self._request(
                "POST",
                "tracker",
                params={"async": "false", "importStrategy": "CREATE_AND_UPDATE"},
                json=payload,
            )
            if isinstance(resp, dict):
                status_val = str(resp.get("status") or "").upper()
                val_errors = ((resp.get("validationReport") or {}).get("errorReports")) or []
                if status_val == "ERROR" or val_errors:
                    logger.warning("DHIS2 mother-neonate link failed (%s -> %s): status=%s errors=%s", mother_tei, neonate_tei, status_val, val_errors[:3])
                    return "failed"
            return "created"
        except Exception as exc:
            logger.warning("DHIS2 mother-neonate link request failed (%s -> %s): %s", mother_tei, neonate_tei, exc)
            return "failed"
