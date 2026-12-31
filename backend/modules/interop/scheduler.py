from __future__ import annotations

import logging
import os
import threading
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Set
from zoneinfo import ZoneInfo

from backend.core.config import settings
from backend.core.database import get_db_connection
from backend.core.jobs.engine import job_engine

logger = logging.getLogger("imnid.interop.scheduler")

_CRON_MACROS = {
    "@hourly": "0 * * * *",
    "@daily": "0 0 * * *",
    "@midnight": "0 0 * * *",
    "@weekly": "0 0 * * 0",
    "@monthly": "0 0 1 * *",
}

_MONTH_NAMES = {
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
    "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12,
}
_DOW_NAMES = {
    "sun": 0, "mon": 1, "tue": 2, "wed": 3, "thu": 4, "fri": 5, "sat": 6,
}


def _parse_cron_atom(token: str, names: Optional[Dict[str, int]] = None) -> int:
    clean = token.strip().lower()
    if names and clean in names:
        return names[clean]
    return int(clean)


def _parse_cron_field(field: str, min_val: int, max_val: int, names: Optional[Dict[str, int]] = None) -> Set[int]:
    values: Set[int] = set()
    for part in field.split(","):
        part = part.strip()
        if not part:
            continue
        step = 1
        if "/" in part:
            base, step_str = part.split("/", 1)
            step = int(step_str)
            if step <= 0:
                raise ValueError(f"Invalid cron step '{part}'")
        else:
            base = part

        if base == "*":
            start, end = min_val, max_val
        elif "-" in base:
            s_str, e_str = base.split("-", 1)
            start, end = _parse_cron_atom(s_str, names), _parse_cron_atom(e_str, names)
            if start < min_val or end > max_val or start > end:
                raise ValueError(f"Cron range out of bounds: '{part}'")
        else:
            num = _parse_cron_atom(base, names)
            if num < min_val or num > max_val:
                raise ValueError(f"Cron value out of bounds: '{part}'")
            start, end = num, max_val if "/" in part else num

        values.update(range(start, end + 1, step))
    if not values:
        raise ValueError(f"Empty cron field: '{field}'")
    return values


def validate_cron_expr(expr: str) -> str:
    """Validate a standard 5-field cron expression (or @hourly/@daily/@weekly/@monthly macro)."""
    cleaned = (expr or "").strip()
    expanded = _CRON_MACROS.get(cleaned.lower(), cleaned)
    parts = expanded.split()
    if len(parts) != 5:
        raise ValueError("Cron expression must have 5 fields: 'minute hour day_of_month month day_of_week'.")
    _parse_cron_field(parts[0], 0, 59)
    _parse_cron_field(parts[1], 0, 23)
    _parse_cron_field(parts[2], 1, 31)
    _parse_cron_field(parts[3], 1, 12, names=_MONTH_NAMES)
    _parse_cron_field(parts[4], 0, 7, names=_DOW_NAMES)
    return cleaned


def cron_matches(expr: str, dt: datetime) -> bool:
    """Return True if the 5-field POSIX cron expression matches the given datetime (minute granularity)."""
    cleaned = (expr or "").strip()
    expanded = _CRON_MACROS.get(cleaned.lower(), cleaned)
    parts = expanded.split()
    if len(parts) != 5:
        return False
    try:
        mins = _parse_cron_field(parts[0], 0, 59)
        hours = _parse_cron_field(parts[1], 0, 23)
        doms = _parse_cron_field(parts[2], 1, 31)
        months = _parse_cron_field(parts[3], 1, 12, names=_MONTH_NAMES)
        dows = _parse_cron_field(parts[4], 0, 7, names=_DOW_NAMES)
    except ValueError:
        return False

    # Normalize Sunday (both 0 and 7 mean Sunday in POSIX cron; Python weekday(): Mon=0..Sun=6)
    if 7 in dows:
        dows.add(0)
    cron_dow = (dt.weekday() + 1) % 7

    # Standard POSIX cron rule: when BOTH day-of-month and day-of-week are restricted (not '*'),
    # a match occurs if EITHER DOM OR DOW matches.
    dom_restricted = not parts[2].startswith("*")
    dow_restricted = not parts[4].startswith("*")
    if dom_restricted and dow_restricted:
        day_ok = (dt.day in doms) or (cron_dow in dows)
    else:
        day_ok = (dt.day in doms) and (cron_dow in dows)

    return (
        dt.minute in mins
        and dt.hour in hours
        and dt.month in months
        and day_ok
    )


def get_local_now() -> datetime:
    """Return timezone-aware current time in the configured app/server timezone (default Africa/Addis_Ababa)."""
    tz_name = (os.getenv("APP_TIMEZONE") or os.getenv("TZ") or "Africa/Addis_Ababa").strip()
    try:
        return datetime.now(ZoneInfo(tz_name))
    except Exception:
        if tz_name == "Africa/Addis_Ababa":
            return datetime.now(timezone(timedelta(hours=3)))
        return datetime.now().astimezone()


def _local_today():
    return get_local_now().date()


def _normalize_dhis2_target_label(raw: Any) -> str:
    low = str(raw or "online").strip().lower()
    if "offline" in low or "local" in low:
        return "offline"
    if "moh" in low:
        return "moh"
    return "online"


def _derive_effective_job_status(job_status: str, success_count: int, fail_count: int) -> str:
    norm = str(job_status or "").strip().lower()
    if norm == "completed":
        if fail_count > 0:
            return "failed" if success_count <= 0 else "completed_with_errors"
        return "completed"
    return norm or "submitted"


def _row_to_schedule(row) -> Dict[str, Any]:
    import json
    from backend.modules.interop.config import format_visit_type_label, normalize_visit_type_names

    d = dict(row)
    raw_vt_json = str(d.get("visit_type_names_json") or "").strip()
    parsed_vts: List[str] = []
    if raw_vt_json:
        try:
            loaded = json.loads(raw_vt_json)
            if isinstance(loaded, list):
                parsed_vts = normalize_visit_type_names(visit_type_names=loaded)
        except Exception:
            parsed_vts = []
    if not parsed_vts:
        parsed_vts = normalize_visit_type_names(visit_type_name=d.get("visit_type_name"))
    d["visit_type_names"] = parsed_vts
    d["visit_type_name"] = format_visit_type_label(visit_type_names=parsed_vts) if parsed_vts else str(d.get("visit_type_name") or "")
    d["dry_run"] = bool(d.get("dry_run", 0))
    d["use_tracker_api"] = bool(d.get("use_tracker_api", 1))
    try:
        d["batch_size"] = max(1, min(200, int(d.get("batch_size") or 50)))
    except (TypeError, ValueError):
        d["batch_size"] = 50
    raw_atomic = str(d.get("atomic_mode") or "OBJECT").strip().upper()
    d["atomic_mode"] = raw_atomic if raw_atomic in ("OBJECT", "ALL") else "OBJECT"
    d["incremental"] = bool(d.get("incremental", 0))
    d["emit_fhir_bundle"] = bool(d.get("emit_fhir_bundle", 0))
    d["push_fhir_shr"] = bool(d.get("push_fhir_shr", 0))
    d["enabled"] = bool(d.get("enabled", 1))
    d["neonatal_target"] = str(d.get("neonatal_target") or "ncf").strip().lower() or "ncf"

    d["last_success_count"] = None
    d["last_fail_count"] = None
    d["last_job_message"] = ""
    last_job_id = str(d.get("last_job_id") or "").strip()
    if last_job_id:
        try:
            job = job_engine.get_job(last_job_id)
            if job:
                succ = int(job.get("success_count") or 0)
                errs = int(job.get("fail_count") or 0)
                d["last_status"] = _derive_effective_job_status(job.get("status"), succ, errs)
                d["last_success_count"] = succ
                d["last_fail_count"] = errs
                d["last_job_message"] = str(job.get("message") or "")
        except Exception:
            pass
    return d


def sync_schedule_last_status(job_id: str, status: str) -> None:
    """Persist terminal status on any schedule linked to the given job_id."""
    jid = str(job_id or "").strip()
    norm_status = str(status or "").strip().lower()
    if not jid or not norm_status:
        return
    try:
        now_iso = get_local_now().isoformat()
        conn = get_db_connection()
        conn.execute(
            "UPDATE interop_schedules SET last_status = ?, updated_at = ? WHERE last_job_id = ?",
            (norm_status, now_iso, jid),
        )
        conn.commit()
        conn.close()
    except Exception as exc:
        logger.debug("Could not sync schedule status for job %s: %s", jid, exc)


def list_schedules() -> List[Dict[str, Any]]:
    conn = get_db_connection()
    rows = conn.execute("SELECT * FROM interop_schedules ORDER BY created_at DESC").fetchall()
    conn.close()
    return [_row_to_schedule(r) for r in rows]


def get_schedule(schedule_id: str) -> Optional[Dict[str, Any]]:
    conn = get_db_connection()
    row = conn.execute("SELECT * FROM interop_schedules WHERE id = ?", (schedule_id,)).fetchone()
    conn.close()
    return _row_to_schedule(row) if row else None


def create_schedule(
    *,
    name: str,
    system: str,
    facility_name: str,
    visit_type_name: str = "",
    visit_type_names: Optional[List[str]] = None,
    cron_expr: str,
    facility_code: str = "",
    extraction_mode: str = "auto",
    dhis2_target: str = "online",
    lookback_days: int = 1,
    mapping_mode: str = "system",
    dry_run: bool = False,
    use_tracker_api: bool = True,
    batch_size: int = 50,
    atomic_mode: str = "OBJECT",
    incremental: bool = False,
    emit_fhir_bundle: bool = False,
    push_fhir_shr: bool = False,
    neonatal_target: str = "ncf",
    enabled: bool = True,
    created_by: str = "system",
) -> Dict[str, Any]:
    import json
    from backend.modules.interop.config import (
        format_visit_type_label,
        normalize_visit_type_names,
        validate_neonatal_target_for_run,
    )

    validate_cron_expr(cron_expr)
    norm_sys = "o3" if str(system or "").strip().lower() in ("o3", "openmrs3", "openmrs 3.x") else "bahmni"
    selected_vtypes = normalize_visit_type_names(
        visit_type_name=visit_type_name,
        visit_type_names=visit_type_names,
    )
    if not selected_vtypes:
        raise ValueError("At least one visit type is required for a sync schedule.")
    if norm_sys == "o3" and len(selected_vtypes) > 1:
        selected_vtypes = [selected_vtypes[0]]
    visit_label = format_visit_type_label(visit_type_names=selected_vtypes)
    norm_neonatal_target = validate_neonatal_target_for_run(
        neonatal_target,
        facility_code=facility_code,
        facility_name=facility_name,
        visit_type_name=visit_label,
        visit_type_names=selected_vtypes,
    )
    sid = f"sched_{uuid.uuid4().hex[:8]}"
    now = datetime.now(timezone.utc).isoformat()
    lb_days = max(0, int(1 if lookback_days is None else lookback_days))
    norm_batch = max(1, min(200, int(50 if batch_size is None else batch_size)))
    norm_atomic = str(atomic_mode or "OBJECT").strip().upper()
    if norm_atomic not in ("OBJECT", "ALL"):
        norm_atomic = "OBJECT"
    conn = get_db_connection()
    conn.execute(
        """
        INSERT INTO interop_schedules (
            id, name, system, extraction_mode, facility_name, facility_code, visit_type_name,
            visit_type_names_json,
            dhis2_target, cron_expr, lookback_days, mapping_mode, dry_run, use_tracker_api,
            batch_size, atomic_mode,
            incremental, emit_fhir_bundle, push_fhir_shr, neonatal_target, enabled, created_by, created_at, updated_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            sid,
            name.strip(),
            norm_sys,
            (extraction_mode or "auto").strip().lower(),
            facility_name.strip(),
            (facility_code or "").strip(),
            visit_label,
            json.dumps(selected_vtypes),
            _normalize_dhis2_target_label(dhis2_target),
            cron_expr.strip(),
            lb_days,
            (mapping_mode or "upload").strip().lower(),
            int(bool(dry_run)),
            int(bool(use_tracker_api)),
            norm_batch,
            norm_atomic,
            int(bool(incremental)),
            int(bool(emit_fhir_bundle)),
            int(bool(push_fhir_shr)),
            norm_neonatal_target,
            int(bool(enabled)),
            created_by,
            now,
            now,
        ),
    )
    conn.commit()
    conn.close()
    return get_schedule(sid) or {}


def update_schedule(schedule_id: str, updates: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    existing = get_schedule(schedule_id)
    if not existing:
        return None
    if "cron_expr" in updates and updates["cron_expr"] is not None:
        validate_cron_expr(str(updates["cron_expr"]))
    import json
    from backend.modules.interop.config import (
        format_visit_type_label,
        normalize_visit_type_names,
        validate_neonatal_target_for_run,
    )

    allowed = {
        "name", "system", "extraction_mode", "facility_name", "facility_code",
        "visit_type_name", "visit_type_names_json", "dhis2_target", "cron_expr", "lookback_days",
        "mapping_mode", "dry_run", "use_tracker_api", "batch_size", "atomic_mode",
        "incremental", "emit_fhir_bundle", "push_fhir_shr", "neonatal_target", "enabled",
    }
    norm_updates = dict(updates)
    if "visit_type_names" in norm_updates or "visit_type_name" in norm_updates:
        raw_list = norm_updates.pop("visit_type_names", None)
        raw_str = norm_updates.get("visit_type_name")
        if raw_list is not None or raw_str is not None:
            selected_vtypes = normalize_visit_type_names(
                visit_type_name=raw_str,
                visit_type_names=raw_list,
            )
            if not selected_vtypes:
                raise ValueError("At least one visit type is required for a sync schedule.")
            eff_sys = str(norm_updates.get("system") or existing.get("system") or "bahmni").strip().lower()
            if eff_sys in ("o3", "openmrs3", "openmrs 3.x") and len(selected_vtypes) > 1:
                selected_vtypes = [selected_vtypes[0]]
            norm_updates["visit_type_name"] = format_visit_type_label(visit_type_names=selected_vtypes)
            norm_updates["visit_type_names_json"] = json.dumps(selected_vtypes)

    if "facility_name" in norm_updates and norm_updates["facility_name"] is not None and not norm_updates.get("facility_code"):
        try:
            from backend.modules.interop.facility_registry import resolve_facility_code
            norm_updates["facility_code"] = resolve_facility_code(str(norm_updates["facility_name"]))
        except Exception:
            pass

    eff_target = (
        norm_updates["neonatal_target"]
        if norm_updates.get("neonatal_target") is not None
        else existing.get("neonatal_target", "ncf")
    )
    eff_fcode = (
        norm_updates["facility_code"]
        if norm_updates.get("facility_code") is not None
        else existing.get("facility_code", "")
    )
    eff_fname = (
        norm_updates["facility_name"]
        if norm_updates.get("facility_name") is not None
        else existing.get("facility_name", "")
    )
    eff_vtype = (
        norm_updates["visit_type_name"]
        if norm_updates.get("visit_type_name") is not None
        else existing.get("visit_type_name", "")
    )
    eff_vtypes_list = normalize_visit_type_names(
        visit_type_name=eff_vtype,
        visit_type_names=(
            json.loads(norm_updates["visit_type_names_json"])
            if norm_updates.get("visit_type_names_json")
            else existing.get("visit_type_names")
        ),
    )
    validated_target = validate_neonatal_target_for_run(
        eff_target,
        facility_code=str(eff_fcode or ""),
        facility_name=str(eff_fname or ""),
        visit_type_name=str(eff_vtype or ""),
        visit_type_names=eff_vtypes_list,
    )
    if "neonatal_target" in norm_updates and norm_updates["neonatal_target"] is not None:
        norm_updates["neonatal_target"] = validated_target

    sets = []
    vals = []
    for k, v in norm_updates.items():
        if k not in allowed or v is None:
            continue
        if k in ("dry_run", "use_tracker_api", "incremental", "emit_fhir_bundle", "push_fhir_shr", "enabled"):
            v = int(bool(v))
        elif k == "lookback_days":
            v = max(0, int(v))
        elif k == "batch_size":
            v = max(1, min(200, int(v)))
        elif k == "atomic_mode":
            raw_at = str(v).strip().upper()
            v = raw_at if raw_at in ("OBJECT", "ALL") else "OBJECT"
        elif k == "system":
            v = "o3" if str(v).strip().lower() in ("o3", "openmrs3", "openmrs 3.x") else "bahmni"
        elif k == "dhis2_target":
            v = _normalize_dhis2_target_label(v)
        elif k in ("extraction_mode", "mapping_mode", "neonatal_target"):
            v = str(v).strip().lower()
        elif isinstance(v, str):
            v = v.strip()
        sets.append(f"{k} = ?")
        vals.append(v)
    if not sets:
        return existing
    sets.append("updated_at = ?")
    vals.append(datetime.now(timezone.utc).isoformat())
    vals.append(schedule_id)
    conn = get_db_connection()
    conn.execute(f"UPDATE interop_schedules SET {', '.join(sets)} WHERE id = ?", vals)
    conn.commit()
    conn.close()
    return get_schedule(schedule_id)


def delete_schedule(schedule_id: str) -> bool:
    conn = get_db_connection()
    cur = conn.execute("DELETE FROM interop_schedules WHERE id = ?", (schedule_id,))
    conn.commit()
    conn.close()
    return cur.rowcount > 0


def trigger_schedule_now(schedule_id: str, triggered_by: str = "scheduler") -> Dict[str, Any]:
    """Dispatch a scheduled synchronization immediately via the unified job engine."""
    from backend.modules.interop.facility_registry import resolve_facility_code
    from backend.modules.interop.service import (
        _infer_dhis2_target,
        get_dhis2_credentials,
        get_emr_credentials,
        run_bahmni_pipeline_worker,
        run_o3_pipeline_worker,
    )

    sched = get_schedule(schedule_id)
    if not sched:
        raise KeyError(f"Schedule not found: {schedule_id}")

    # Prevent overlapping cron executions when the prior scheduled job is still active
    prev_job_id = str(sched.get("last_job_id") or "").strip()
    if prev_job_id and triggered_by == "cron_scheduler":
        prev_job = job_engine.get_job(prev_job_id)
        if prev_job and prev_job.get("status") in ("running", "pending"):
            logger.info("Skipping overlapping cron run for schedule '%s' (job %s still %s).", sched["name"], prev_job_id, prev_job.get("status"))
            return {"schedule_id": schedule_id, "job_id": prev_job_id, "skipped_overlapping": True}

    today = _local_today()
    lb = max(0, int(1 if sched.get("lookback_days") is None else sched.get("lookback_days")))
    start_date = (today - timedelta(days=lb)).isoformat()
    end_date = today.isoformat()

    is_o3 = sched["system"] == "o3"
    emr_creds = get_emr_credentials("o3" if is_o3 else "bahmni")
    target_key = _infer_dhis2_target("", explicit_target=sched.get("dhis2_target"))
    dhis2_creds = get_dhis2_credentials(target_key)
    fac_code = sched.get("facility_code") or resolve_facility_code(sched["facility_name"])

    from backend.modules.interop.config import normalize_visit_type_names, validate_neonatal_target_for_run

    sched_vtypes = normalize_visit_type_names(
        visit_type_name=sched.get("visit_type_name"),
        visit_type_names=sched.get("visit_type_names"),
    )
    norm_neonatal_target = validate_neonatal_target_for_run(
        sched.get("neonatal_target", "ncf"),
        facility_code=fac_code,
        facility_name=sched["facility_name"],
        visit_type_name=sched["visit_type_name"],
        visit_type_names=sched_vtypes,
    )

    worker_args: Dict[str, Any] = {
        "emr_base_url": emr_creds["base_url"],
        "emr_username": emr_creds["username"],
        "emr_password": emr_creds["password"],
        "emr_tls_verify": emr_creds.get("tls_verify", True),
        "facility_name": sched["facility_name"],
        "facility_code": fac_code,
        "visit_type_name": sched_vtypes[0] if (is_o3 and sched_vtypes) else sched["visit_type_name"],
        "start_date": start_date,
        "end_date": end_date,
        "dhis2_url": dhis2_creds["base_url"],
        "dhis2_username": dhis2_creds["username"],
        "dhis2_password": dhis2_creds["password"],
        "dhis2_tls_verify": dhis2_creds.get("tls_verify", True),
        "dry_run": bool(sched["dry_run"]),
        "use_tracker_api": bool(sched.get("use_tracker_api", True)),
        "batch_size": max(1, min(200, int(sched.get("batch_size") or 50))),
        "atomic_mode": str(sched.get("atomic_mode") or "OBJECT").upper(),
        "incremental": bool(sched.get("incremental", False)),
        "emit_fhir_bundle": bool(sched.get("emit_fhir_bundle", False)),
        "push_fhir_shr": bool(sched.get("push_fhir_shr", False)),
        "neonatal_target": norm_neonatal_target,
    }
    if is_o3:
        worker_args["extraction_mode"] = sched.get("extraction_mode", "auto")
        worker_fn = run_o3_pipeline_worker
        mod_name = "interop_o3_scheduled"
    else:
        worker_args["mapping_mode"] = sched.get("mapping_mode", "upload")
        worker_args["visit_type_names"] = sched_vtypes
        worker_fn = run_bahmni_pipeline_worker
        mod_name = "interop_bahmni_scheduled"

    nid_tag = " [EMR -> NID]" if norm_neonatal_target == "nid" else ""
    job_title = f"[Scheduled]{nid_tag} {sched['name']} ({start_date}..{end_date})"
    job_id = str(
        job_engine.submit_job(
            title=job_title,
            module=mod_name,
            worker_func=worker_fn,
            worker_args=worker_args,
            user_id=triggered_by,
        )
    )

    now_iso = get_local_now().isoformat()
    conn = get_db_connection()
    conn.execute(
        "UPDATE interop_schedules SET last_run_at = ?, last_job_id = ?, last_status = ?, updated_at = ? WHERE id = ?",
        (now_iso, job_id, "submitted", now_iso, schedule_id),
    )
    conn.commit()
    conn.close()
    return {"schedule_id": schedule_id, "job_id": job_id, "start_date": start_date, "end_date": end_date}


class InteropScheduler:
    """Lightweight, PyInstaller- and Docker-safe cron scheduler for automated EMR-DHIS2 sync."""

    def __init__(self, poll_seconds: int = 30) -> None:
        self.poll_seconds = max(5, int(poll_seconds))
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._last_fired_minute: Dict[str, str] = {}
        self._last_phi_purge_hour: str = ""

    def start(self) -> None:
        if not settings.SCHEDULER_ENABLED:
            return
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._loop, name="interop-cron-scheduler", daemon=True)
        self._thread.start()
        logger.info("IMNID Interop Cron Scheduler started (poll=%ss).", self.poll_seconds)

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=3)

    def _run_phi_purge_bg(self) -> None:
        try:
            from backend.modules.interop.phi_protection import purge_expired_phi_artifacts
            purge_expired_phi_artifacts()
        except Exception as exc:
            logger.debug("Scheduled PHI retention purge skipped: %s", exc)

    def tick(self, now: Optional[datetime] = None) -> List[Dict[str, Any]]:
        """Evaluate all enabled cron schedules for the given minute and run periodic PHI TTL cleanup."""
        current = now or get_local_now()
        hour_key = current.strftime("%Y-%m-%d %H")
        if int(settings.PHI_RETENTION_HOURS or 0) > 0 and self._last_phi_purge_hour != hour_key:
            self._last_phi_purge_hour = hour_key
            threading.Thread(
                target=self._run_phi_purge_bg,
                name="imnid-phi-ttl-purge",
                daemon=True,
            ).start()
        minute_key = current.strftime("%Y-%m-%d %H:%M")
        dispatched: List[Dict[str, Any]] = []
        for sched in list_schedules():
            if not sched.get("enabled"):
                continue
            sid = sched["id"]
            if self._last_fired_minute.get(sid) == minute_key:
                continue
            if cron_matches(sched["cron_expr"], current):
                self._last_fired_minute[sid] = minute_key
                try:
                    res = trigger_schedule_now(sid, triggered_by="cron_scheduler")
                    if not res.get("skipped_overlapping"):
                        dispatched.append(res)
                        logger.info("Dispatched scheduled sync '%s' -> job %s", sched["name"], res["job_id"])
                except Exception as exc:
                    logger.error("Scheduled sync '%s' failed to dispatch: %s", sched["name"], exc)
                    try:
                        now_iso = get_local_now().isoformat()
                        conn = get_db_connection()
                        conn.execute(
                            "UPDATE interop_schedules SET last_run_at = ?, last_status = ?, updated_at = ? WHERE id = ?",
                            (now_iso, "failed", now_iso, sid),
                        )
                        conn.commit()
                        conn.close()
                    except Exception as db_exc:
                        logger.debug("Could not persist failed dispatch status for %s: %s", sid, db_exc)
        return dispatched

    def _loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                self.tick()
            except Exception as exc:
                logger.warning("Interop scheduler tick error: %s", exc)
            wait_secs = min(self.poll_seconds, max(1.0, 60.0 - get_local_now().second))
            self._stop_event.wait(wait_secs)


interop_scheduler = InteropScheduler(poll_seconds=settings.SCHEDULER_POLL_SECONDS)
