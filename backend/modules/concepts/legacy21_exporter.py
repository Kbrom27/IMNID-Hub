"""OpenMRS 2.1 Concept Exporter (Legacy CM-11).

Exports concepts, answer options, and associated form metadata from legacy OpenMRS 2.1 instances
via REST pagination into standardized CSV format exactly matching the original OpenMRS 2.1 Concept Exporter.
"""

from __future__ import annotations

import csv
import os
import time
import traceback
from pathlib import Path
from typing import Callable, Optional
import requests
from requests.auth import HTTPBasicAuth
import urllib3

from backend.core.jobs.resume import get_active_checkpoint

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

MAX_RETRIES = 3
PAGE_LIMIT = 100
DEFAULT_CONCEPT_PAGE_LIMIT = 250
DEFAULT_DELAY_MS = 500
MIN_PAGE_LIMIT = 50
MAX_PAGE_LIMIT = 500

# Capture original requests.get so production uses persistent requests.Session()
# (avoiding hundreds of leaked OpenMRS Tomcat HttpSessions), while existing tests
# that monkeypatch `requests.get` continue to work seamlessly.
_ORIG_REQUESTS_GET = requests.get

# Lean custom representation (omits unused conceptClass to reduce Hibernate joins)
CONCEPT_REPRESENTATION = (
    "custom:(uuid,display,datatype:(uuid,name),"
    "names:(uuid,display,conceptNameType),answers:(uuid,display),conceptId)"
)

# Ordered fallback representations for GET /ws/rest/v1/form across OpenMRS 1.9+/2.1/Bahmni servers.
# Note: org.openmrs.FormField does NOT have a direct `concept` property — concepts live on `field.concept`.
# Omitting `v` (None) uses OpenMRS's default ref representation (explicit `?v=ref` is rejected by OpenMRS).
FORM_REPRESENTATIONS: tuple[Optional[str], ...] = (
    "custom:(uuid,name,resources:(uuid,name),formFields:(uuid,field:(concept:(uuid))))",
    "custom:(uuid,name,formFields:(uuid,field:(concept:(uuid))))",
    "custom:(uuid,name)",
    None,
)


def _sleep_cancelable(seconds: float, is_canceled_fn: Callable[[], bool]) -> None:
    """Sleep politely in short slices so user cancellation is immediate."""
    if seconds <= 0:
        return
    deadline = time.monotonic() + seconds
    while True:
        if is_canceled_fn():
            return
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return
        time.sleep(min(0.2, remaining))


def _compute_adaptive_pause_seconds(
    elapsed_s: float,
    delay_ms: int,
    adaptive_throttle: bool,
) -> tuple[float, bool]:
    """Calculate clinician-safe pause duration between OpenMRS REST batches.

    Returns `(pause_seconds, is_heavy_load)` so callers can log back-pressure notices
    when OpenMRS becomes sluggish under live hospital traffic.
    """
    base_s = max(0.0, float(delay_ms) / 1000.0)
    if not adaptive_throttle:
        return base_s, False
    if elapsed_s >= 4.0:
        return min(15.0, max(base_s, elapsed_s * 1.5)), True
    if elapsed_s >= 1.5:
        return min(10.0, max(base_s, elapsed_s * 1.0)), False
    return base_s, False


def _http_get(
    session: Optional[requests.Session],
    url: str,
    auth: HTTPBasicAuth,
    params: Optional[dict] = None,
    timeout: object = (10, 120),
    headers: Optional[dict] = None,
) -> requests.Response:
    """Perform HTTP GET using a persistent Session in production (reusing JSESSIONID),
    falling back to `requests.get` if unit tests have monkeypatched `requests.get`."""
    hdrs = headers or {"Accept": "application/json"}
    if session is not None and requests.get is _ORIG_REQUESTS_GET:
        return session.get(
            url,
            params=params,
            verify=False,
            timeout=timeout,
            headers=hdrs,
        )
    return requests.get(
        url,
        auth=auth,
        params=params,
        verify=False,
        timeout=timeout,
        headers=hdrs,
    )


def _get_with_retry(
    url: str,
    auth: HTTPBasicAuth,
    params: dict,
    description: str,
    log_fn: Callable[[str], None],
    session: Optional[requests.Session] = None,
    is_canceled_fn: Optional[Callable[[], bool]] = None,
) -> Optional[requests.Response]:
    """GET with retries on network errors and 5xx. Returns the last Response,
    or None if the request could not be completed at all."""
    is_canceled = is_canceled_fn or (lambda: False)
    last_error = None
    for attempt in range(1, MAX_RETRIES + 1):
        if is_canceled():
            return None
        try:
            response = _http_get(
                session=session,
                url=url,
                auth=auth,
                params=params,
                timeout=(10, 120),
                headers={"Accept": "application/json"},
            )
            # A 500 mentioning fromIndex/toIndex is the normal end-of-list signal on older OpenMRS versions
            if (
                response.status_code >= 500
                and attempt < MAX_RETRIES
                and "fromIndex" not in response.text
            ):
                wait_s = 3 * attempt
                log_fn(
                    f"{description}: HTTP {response.status_code}, cooling down {wait_s}s before retry "
                    f"({attempt + 1}/{MAX_RETRIES})..."
                )
                _sleep_cancelable(wait_s, is_canceled)
                continue
            return response
        except requests.exceptions.RequestException as e:
            last_error = str(e)
            if attempt < MAX_RETRIES:
                wait_s = 3 * attempt
                log_fn(
                    f"{description}: {last_error}, cooling down {wait_s}s before retry "
                    f"({attempt + 1}/{MAX_RETRIES})..."
                )
                _sleep_cancelable(wait_s, is_canceled)
    if last_error is not None:
        log_fn(f"{description} failed after {MAX_RETRIES} attempts: {last_error}")
    return None


_ORIG_GET_WITH_RETRY = _get_with_retry


def fetch_all_concepts(
    base_url: str,
    auth: HTTPBasicAuth,
    log_fn: Callable[[str], None],
    progress_fn: Callable[[float], None],
    is_canceled_fn: Callable[[], bool],
    session: Optional[requests.Session] = None,
    page_limit: int = PAGE_LIMIT,
    delay_ms: int = DEFAULT_DELAY_MS,
    adaptive_throttle: bool = True,
) -> Optional[list[dict]]:
    """Fetch all concepts from OpenMRS with clinician-safe session reuse & adaptive pacing."""
    all_concepts: list[dict] = []
    start_index = 0
    effective_limit = max(MIN_PAGE_LIMIT, min(MAX_PAGE_LIMIT, int(page_limit or PAGE_LIMIT)))
    effective_delay_ms = max(0, int(delay_ms if delay_ms is not None else DEFAULT_DELAY_MS))

    ckpt = get_active_checkpoint()
    if ckpt:
        saved = ckpt.get_cursor("legacy21_concepts")
        if saved:
            all_concepts = ckpt.load_records("legacy21_concepts")
            if saved.get("done"):
                log_fn(
                    f"Resuming from checkpoint: all {len(all_concepts)} concepts already fetched."
                )
                return all_concepts
            start_index = int(saved.get("start_index", len(all_concepts)))
            if start_index > 0:
                log_fn(
                    f"Resuming concept export from checkpoint: {len(all_concepts)} concepts saved, "
                    f"continuing from startIndex={start_index}..."
                )

    log_fn(
        f"Fetching concepts from {base_url}/concept "
        f"(Clinician-Safe REST: batch={effective_limit}, delay={effective_delay_ms}ms, "
        f"adaptive_throttle={'ON' if adaptive_throttle else 'OFF'})"
    )

    while True:
        if is_canceled_fn():
            log_fn("Concept export stopped by user (checkpoint saved for resume).")
            break

        params = {
            "v": CONCEPT_REPRESENTATION,
            "limit": effective_limit,
            "startIndex": start_index,
        }

        try:
            log_fn(f"Fetching concepts batch: startIndex={start_index} (limit={effective_limit})")
            batch_t0 = time.monotonic()
            if _get_with_retry is _ORIG_GET_WITH_RETRY:
                response = _get_with_retry(
                    f"{base_url}/concept",
                    auth,
                    params,
                    f"Fetching concepts (startIndex={start_index})",
                    log_fn,
                    session=session,
                    is_canceled_fn=is_canceled_fn,
                )
            else:
                response = _get_with_retry(
                    f"{base_url}/concept",
                    auth,
                    params,
                    f"Fetching concepts (startIndex={start_index})",
                    log_fn,
                )
            elapsed_s = time.monotonic() - batch_t0

            if response is None:
                if is_canceled_fn():
                    break
                # Step down batch size once if server timed out or dropped connection under heavy load
                if effective_limit > 100:
                    next_limit = max(MIN_PAGE_LIMIT, effective_limit // 2)
                    log_fn(
                        f"[THROTTLE] Batch timed out/failed at limit={effective_limit}; "
                        f"stepping down to limit={next_limit} and cooling down 5s to protect EMR..."
                    )
                    effective_limit = next_limit
                    _sleep_cancelable(5.0, is_canceled_fn)
                    continue
                return None

            log_fn(f"Response status: {response.status_code} ({elapsed_s:.2f}s)")

            if response.status_code in (401, 403):
                log_fn(
                    "Authentication/permission error. Check username/password and that the user has access to concepts."
                )
                return None

            if response.status_code == 500:
                error_text = response.text
                if "fromIndex" in error_text and "toIndex" in error_text:
                    log_fn("Reached end of concepts list (500 error indicates no more data)")
                    if ckpt:
                        ckpt.save_state(
                            stage="legacy21_fetch_concepts",
                            namespace="legacy21_concepts",
                            cursor={"start_index": start_index, "done": True},
                            items_done=len(all_concepts),
                        )
                    break
                elif effective_limit > 100:
                    next_limit = max(MIN_PAGE_LIMIT, effective_limit // 2)
                    log_fn(
                        f"[THROTTLE] OpenMRS returned HTTP 500 at limit={effective_limit}; "
                        f"stepping down to limit={next_limit} and pausing 5s..."
                    )
                    effective_limit = next_limit
                    _sleep_cancelable(5.0, is_canceled_fn)
                    continue
                else:
                    error_msg = f"Error fetching concepts: {response.status_code}"
                    if response.text:
                        error_msg += f"\nResponse: {response.text[:500]}"
                    log_fn(error_msg)
                    return None

            if response.status_code != 200:
                error_msg = f"Error fetching concepts: {response.status_code}"
                if response.text:
                    error_msg += f"\nResponse: {response.text[:500]}"
                log_fn(error_msg)
                return None

            try:
                data = response.json()
            except ValueError:
                log_fn(f"Server returned a non-JSON response: {response.text[:300]}")
                return None

            results = data.get("results", [])
            log_fn(f"Fetched {len(results)} concepts in this batch")

            if not results:
                log_fn("No more concepts to fetch (empty batch)")
                if ckpt:
                    ckpt.save_state(
                        stage="legacy21_fetch_concepts",
                        namespace="legacy21_concepts",
                        cursor={"start_index": start_index, "done": True},
                        items_done=len(all_concepts),
                    )
                break

            all_concepts.extend(results)
            start_index += len(results)

            # Respect OpenMRS `webservices.rest.maxResultsAbsolute` server-side caps (commonly 50 or 100):
            # never stop early if `links` advertises `rel="next"`, or if we requested >100 and the server
            # returned an exact standard cap size (50 or 100).
            links = data.get("links") or []
            has_next_link = any(
                isinstance(lk, dict) and str(lk.get("rel") or "").lower() == "next"
                for lk in links
            )
            hit_server_cap = (
                len(results) < effective_limit
                and (has_next_link or (effective_limit > 100 and len(results) in (50, 100)))
            )
            if hit_server_cap:
                if len(results) < effective_limit:
                    log_fn(
                        f"Detected OpenMRS server page cap at {len(results)} items (requested {effective_limit}); "
                        f"calibrating batch size to {len(results)}."
                    )
                    effective_limit = len(results)
                reached_batch_end = False
            else:
                reached_batch_end = len(results) < effective_limit
            if ckpt:
                ckpt.append_records("legacy21_concepts", results)
                ckpt.save_state(
                    stage="legacy21_fetch_concepts",
                    namespace="legacy21_concepts",
                    cursor={"start_index": start_index, "done": reached_batch_end},
                    items_done=len(all_concepts),
                )

            progress = min(40, (start_index / (start_index + effective_limit)) * 40)
            progress_fn(progress)

            if reached_batch_end:
                log_fn(f"Got fewer than {effective_limit} results, reached end of list")
                break

            # Clinician-safe pacing between batches so live EMR users get CPU/DB priority
            pause_s, heavy_load = _compute_adaptive_pause_seconds(
                elapsed_s=elapsed_s,
                delay_ms=effective_delay_ms,
                adaptive_throttle=adaptive_throttle,
            )
            if heavy_load:
                log_fn(
                    f"[THROTTLE] OpenMRS batch took {elapsed_s:.1f}s — pausing {pause_s:.1f}s "
                    "to protect live EMR clinicians and allow JVM GC recovery..."
                )
            _sleep_cancelable(pause_s, is_canceled_fn)

        except requests.exceptions.Timeout:
            if effective_limit > 100:
                next_limit = max(MIN_PAGE_LIMIT, effective_limit // 2)
                log_fn(
                    f"[THROTTLE] Timeout at limit={effective_limit}; stepping down to limit={next_limit} "
                    "and pausing 5s..."
                )
                effective_limit = next_limit
                _sleep_cancelable(5.0, is_canceled_fn)
                continue
            log_fn("Timeout while fetching concepts")
            return None
        except Exception as e:
            log_fn(f"Error fetching concepts: {str(e)}")
            return None

    log_fn(f"Total concepts fetched: {len(all_concepts)}")
    return all_concepts


def _extract_concept_uuids_from_form(form_obj: dict) -> list[str]:
    """Extract unique concept UUIDs linked to an OpenMRS form across supported JSON shapes."""
    concept_uuids: list[str] = []

    def _add_concept(c) -> None:
        if isinstance(c, dict) and c.get("uuid"):
            concept_uuids.append(c["uuid"])
        elif isinstance(c, str) and c:
            concept_uuids.append(c)

    # Standard OpenMRS 2.x shape: formField -> field -> concept (plus defensive direct concept)
    for ff in (form_obj.get("formFields") or []):
        if isinstance(ff, dict):
            field = ff.get("field")
            if isinstance(field, dict):
                _add_concept(field.get("concept"))
            _add_concept(ff.get("concept"))

    # Also inspect resources for any concept associations
    for item in (form_obj.get("resources") or []):
        if isinstance(item, dict):
            _add_concept(item.get("concept"))

    return list(set(concept_uuids))


def fetch_forms(
    base_url: str,
    auth: HTTPBasicAuth,
    log_fn: Callable[[str], None],
    is_canceled_fn: Callable[[], bool],
    session: Optional[requests.Session] = None,
    delay_ms: int = DEFAULT_DELAY_MS,
) -> Optional[dict[str, dict]]:
    """Fetch all forms from OpenMRS with pagination and representation fallbacks."""
    all_forms: dict[str, dict] = {}
    start_index = 0
    active_rep_idx = 0
    forms_page_limit = PAGE_LIMIT

    ckpt = get_active_checkpoint()
    if ckpt:
        saved_f = ckpt.get_cursor("legacy21_forms")
        if saved_f:
            for item in ckpt.load_records("legacy21_forms"):
                if isinstance(item, dict) and item.get("uuid"):
                    all_forms[item["uuid"]] = {
                        "name": item.get("name", ""),
                        "concepts": item.get("concepts", []),
                    }
            if saved_f.get("done"):
                log_fn(
                    f"Resuming from checkpoint: all {len(all_forms)} forms already fetched."
                )
                return all_forms
            start_index = int(saved_f.get("start_index", len(all_forms)))
            active_rep_idx = int(saved_f.get("active_rep_idx", 0))
            if start_index > 0:
                log_fn(
                    f"Resuming forms fetch from checkpoint: {len(all_forms)} forms saved, "
                    f"continuing from startIndex={start_index}..."
                )

    log_fn(f"Fetching forms from {base_url}/form")

    while True:
        if is_canceled_fn():
            log_fn("Forms fetch stopped by user.")
            break

        try:
            log_fn(f"Fetching forms batch: startIndex={start_index}")
            response = None
            reached_end = False

            for rep_idx in range(active_rep_idx, len(FORM_REPRESENTATIONS)):
                if is_canceled_fn():
                    log_fn("Forms fetch stopped by user.")
                    return all_forms

                rep_value = FORM_REPRESENTATIONS[rep_idx]
                params: dict[str, object] = {
                    "limit": forms_page_limit,
                    "startIndex": start_index,
                }
                if rep_value:
                    params["v"] = rep_value

                if _get_with_retry is _ORIG_GET_WITH_RETRY:
                    response = _get_with_retry(
                        f"{base_url}/form",
                        auth,
                        params,
                        f"Fetching forms (startIndex={start_index})",
                        log_fn,
                        session=session,
                        is_canceled_fn=is_canceled_fn,
                    )
                else:
                    response = _get_with_retry(
                        f"{base_url}/form",
                        auth,
                        params,
                        f"Fetching forms (startIndex={start_index})",
                        log_fn,
                    )

                if response is None:
                    return all_forms if all_forms else None

                log_fn(f"Response status: {response.status_code}")

                if response.status_code in (401, 403):
                    log_fn("Authentication/permission error fetching forms.")
                    return all_forms if all_forms else None

                if response.status_code == 500:
                    error_text = response.text or ""
                    if "fromIndex" in error_text and "toIndex" in error_text:
                        log_fn("Reached end of forms list (500 error indicates no more data)")
                        reached_end = True
                        break

                if response.status_code == 200:
                    if rep_idx > active_rep_idx and start_index == 0:
                        active_rep_idx = rep_idx
                    break

                if response.status_code in (400, 500) and rep_idx + 1 < len(FORM_REPRESENTATIONS):
                    log_fn(
                        f"Forms batch (startIndex={start_index}) returned HTTP {response.status_code} "
                        f"with representation #{rep_idx + 1}; retrying with simpler form representation..."
                    )
                    continue

                error_msg = f"Error fetching forms: {response.status_code}"
                if response.text:
                    error_msg += f"\nResponse: {response.text[:500]}"
                log_fn(error_msg)
                return all_forms if all_forms else None

            if reached_end:
                if ckpt:
                    ckpt.save_state(
                        stage="legacy21_fetch_forms",
                        namespace="legacy21_forms",
                        cursor={
                            "start_index": start_index,
                            "active_rep_idx": active_rep_idx,
                            "done": True,
                        },
                    )
                break

            if response is None or response.status_code != 200:
                return all_forms if all_forms else None

            try:
                data = response.json()
            except ValueError:
                log_fn(f"Server returned a non-JSON response: {response.text[:300]}")
                return all_forms if all_forms else None

            results = data.get("results", [])
            log_fn(f"Fetched {len(results)} forms in this batch")

            if not results:
                log_fn("No more forms to fetch (empty batch)")
                if ckpt:
                    ckpt.save_state(
                        stage="legacy21_fetch_forms",
                        namespace="legacy21_forms",
                        cursor={
                            "start_index": start_index,
                            "active_rep_idx": active_rep_idx,
                            "done": True,
                        },
                    )
                break

            batch_forms_to_save = []
            for f in results:
                if not isinstance(f, dict):
                    continue
                form_uuid = f.get("uuid")
                if not form_uuid:
                    continue
                form_name = f.get("name") or f.get("display") or ""
                entry = {
                    "name": form_name,
                    "concepts": _extract_concept_uuids_from_form(f),
                }
                all_forms[form_uuid] = entry
                batch_forms_to_save.append({"uuid": form_uuid, **entry})

            start_index += len(results)
            forms_done = len(results) < forms_page_limit
            if ckpt:
                ckpt.append_records("legacy21_forms", batch_forms_to_save)
                ckpt.save_state(
                    stage="legacy21_fetch_forms",
                    namespace="legacy21_forms",
                    cursor={
                        "start_index": start_index,
                        "active_rep_idx": active_rep_idx,
                        "done": forms_done,
                    },
                )
            if forms_done:
                log_fn(f"Got fewer than {forms_page_limit} forms, reached end of list")
                break
            _sleep_cancelable(max(0.0, float(delay_ms or 0) / 1000.0), is_canceled_fn)

        except requests.exceptions.Timeout:
            log_fn("Timeout while fetching forms")
            return all_forms if all_forms else None
        except Exception as e:
            log_fn(f"Error fetching forms: {str(e)}")
            return all_forms if all_forms else None

    log_fn(f"Total forms fetched: {len(all_forms)}")
    return all_forms


def export_legacy21_concepts(
    base_url: str,
    username: str,
    password: str,
    out_dir: str | Path,
    filename: str = "concepts.csv",
    log_fn: Optional[Callable[[str], None]] = None,
    progress_fn: Optional[Callable[[int, int, str], None]] = None,
    is_canceled_fn: Optional[Callable[[], bool]] = None,
    deployment_type: str = "centos",
    page_limit: int = DEFAULT_CONCEPT_PAGE_LIMIT,
    delay_ms: int = DEFAULT_DELAY_MS,
    adaptive_throttle: bool = True,
) -> dict:
    """Exports concepts from OpenMRS 2.1/Bahmni (CentOS bare-metal, Ubuntu Docker, or Windows Docker) into standardized CSV."""
    log = log_fn or (lambda msg: None)
    prog = progress_fn or (lambda cur, tot, msg: None)
    is_canceled = is_canceled_fn or (lambda: False)
    raw_dep = (deployment_type or "centos").strip().lower()
    is_win_docker = raw_dep in ("windows_docker", "windows-docker", "windows", "win_docker", "win-docker", "win")
    is_docker = is_win_docker or raw_dep in ("docker", "ubuntu", "ubuntu_docker", "ubuntu-docker")

    base = base_url.rstrip("/")
    if is_docker:
        # Docker Bahmni users sometimes paste .../bahmni or .../home — strip UI suffix cleanly
        for ui_suffix in ("/bahmni/home", "/bahmni/clinical", "/bahmni", "/home"):
            if base.lower().endswith(ui_suffix):
                base = base[: -len(ui_suffix)].rstrip("/")
                break
    if not base.endswith("/ws/rest/v1"):
        if not base.endswith("/openmrs"):
            base = f"{base}/openmrs/ws/rest/v1"
        else:
            base = f"{base}/ws/rest/v1"

    auth = HTTPBasicAuth(username, password)
    headers = {"Accept": "application/json"}

    docker_tag = " [Windows Docker]" if is_win_docker else (" [Ubuntu Docker]" if is_docker else "")
    log(f"Exporting from: {base}{docker_tag}")
    log(f"Username: {username}")

    def internal_progress(pct: float):
        prog(int(pct), 100, f"Progress: {int(pct)}%")

    session = requests.Session()
    session.auth = auth
    session.verify = False
    session.headers.update(headers)

    try:
        # Step 0: Test connection & establish single reusable JSESSIONID
        try:
            try:
                r = _http_get(
                    session=session,
                    url=f"{base}/session",
                    auth=auth,
                    headers=headers,
                    timeout=15 if is_docker else 10,
                )
            except requests.exceptions.RequestException as first_err:
                if is_docker and (base.startswith("https://") or base.startswith("http://")):
                    alt_base = (
                        "http://" + base[len("https://") :]
                        if base.startswith("https://")
                        else "https://" + base[len("http://") :]
                    )
                    log(f"Docker fallback: retrying session check over alternate scheme ({alt_base})...")
                    r = _http_get(
                        session=session,
                        url=f"{alt_base}/session",
                        auth=auth,
                        headers=headers,
                        timeout=15,
                    )
                    base = alt_base
                else:
                    raise first_err
            if r.status_code == 200:
                if r.url and r.url.startswith("https://") and base.startswith("http://"):
                    base = "https://" + base[len("http://") :]
                    log(f"Auto-upgraded connection to HTTPS: {base}")

                s_data = r.json() if r.text else {}
                if not s_data.get("authenticated"):
                    raise RuntimeError(
                        "Server reached, but authentication failed (check username/password)."
                    )
                user = s_data.get("user", {})
                if user:
                    log(f"Authenticated as: {user.get('display', 'unknown')} (reusing single session)")
            else:
                raise RuntimeError(f"Connection failed with status: {r.status_code}")
        except Exception as e:
            log(f"Connection error: {str(e)}")
            raise

        # Step 1: Fetch all concepts
        all_concepts = fetch_all_concepts(
            base,
            auth,
            log,
            internal_progress,
            is_canceled,
            session=session,
            page_limit=page_limit,
            delay_ms=delay_ms,
            adaptive_throttle=adaptive_throttle,
        )
        if all_concepts is None:
            raise RuntimeError("Failed to fetch concepts from OpenMRS 2.1.")

        if is_canceled():
            return {"status": "canceled", "total_concepts": 0, "output_file": ""}

        internal_progress(40)

        # Step 2: Fetch forms (best-effort so a /form issue never discards already-fetched concepts)
        forms_dict = fetch_forms(
            base,
            auth,
            log,
            is_canceled,
            session=session,
            delay_ms=delay_ms,
        )
        if is_canceled():
            return {"status": "canceled", "total_concepts": 0, "output_file": ""}
        if forms_dict is None:
            log(
                "[WARN] Could not fetch forms from OpenMRS 2.1; continuing concept export without form mappings."
            )
            forms_dict = {}
    finally:
        # Cleanly terminate the OpenMRS Tomcat session so zero sessions leak in JVM heap
        try:
            if requests.get is _ORIG_REQUESTS_GET:
                session.delete(f"{base}/session", verify=False, timeout=5)
        except Exception:
            pass
        try:
            session.close()
        except Exception:
            pass

    internal_progress(70)

    # Reverse index: concept uuid -> [(form name, form uuid), ...]
    concept_to_forms: dict[str, list[tuple[str, str]]] = {}
    for form_uuid, fdata in forms_dict.items():
        for cuuid in fdata.get("concepts", []):
            if cuuid:
                concept_to_forms.setdefault(cuuid, []).append(
                    (fdata.get("name", ""), form_uuid)
                )

    # Prepare file path
    fn = filename.strip() or "concepts.csv"
    if not fn.endswith(".csv"):
        fn += ".csv"

    out_path = Path(out_dir)
    out_path.mkdir(parents=True, exist_ok=True)
    file_path = out_path / fn

    log(f"Writing {len(all_concepts)} concepts to CSV: {file_path}")

    # Write CSV with exact 8 columns from original script
    with open(file_path, "w", newline="", encoding="utf-8") as csvfile:
        writer = csv.writer(csvfile)
        writer.writerow(
            [
                "EMR Concept Fully Specified Name",
                "EMR Concept short name",
                "EMR Concept UUID",
                "EMR Concept ID",
                "EMR concept Data Type",
                "EMR Options (Answers)",
                "EMR Form Name",
                "EMR Form UUID",
            ]
        )

        total_concepts = len(all_concepts)

        for i, c in enumerate(all_concepts):
            if is_canceled():
                break

            # Datatype
            datatype = c.get("datatype", {})
            datatype_name = datatype.get("name", "") if datatype else ""

            # Names
            names_list = c.get("names") or []
            fully_specified_name = ""
            short_name = ""

            for n in names_list:
                if isinstance(n, dict):
                    concept_name_type = n.get("conceptNameType", "")
                    if concept_name_type == "FULLY_SPECIFIED":
                        fully_specified_name = n.get("display", "")
                    elif concept_name_type == "SHORT":
                        short_name = n.get("display", "")

            # Concept ID
            concept_id = c.get("conceptId", "")

            # Options/answers
            options = []
            answers = c.get("answers", [])
            if isinstance(answers, list):
                for a in answers:
                    if isinstance(a, dict):
                        options.append(a.get("display", ""))
            options_str = "; ".join(filter(None, options))

            # Forms containing this concept
            form_names = []
            form_uuids = []
            concept_uuid = c.get("uuid", "")

            if concept_uuid:
                matched = concept_to_forms.get(concept_uuid, [])
                form_names = [name for name, _ in matched]
                form_uuids = [fuuid for _, fuuid in matched]

            form_names_str = "; ".join(filter(None, form_names))
            form_uuids_str = "; ".join(filter(None, form_uuids))

            writer.writerow(
                [
                    fully_specified_name,
                    short_name,
                    concept_uuid,
                    concept_id,
                    datatype_name,
                    options_str,
                    form_names_str,
                    form_uuids_str,
                ]
            )

            if total_concepts > 0:
                prog_pct = 70 + (i / total_concepts) * 30
                if i % 100 == 0 or i == total_concepts - 1:
                    internal_progress(prog_pct)
                    if i % 500 == 0 and i > 0:
                        log(f"Processed {i}/{total_concepts} concepts")

    internal_progress(100)
    log("Export completed successfully!")
    log(f"Total concepts exported: {total_concepts}")
    log(f"Total forms found: {len(forms_dict)}")

    return {
        "status": "completed",
        "export_method": "rest_safe",
        "total_concepts": total_concepts,
        "total_forms": len(forms_dict),
        "output_file": str(file_path),
        "filename": fn,
    }
