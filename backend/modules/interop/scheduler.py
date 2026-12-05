from __future__ import annotations

import logging
import threading
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Set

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


def _parse_cron_field(field: str, min_val: int, max_val: int) -> Set[int]:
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
            start, end = int(s_str), int(e_str)
            if start < min_val or end > max_val or start > end:
                raise ValueError(f"Cron range out of bounds: '{part}'")
        else:
            num = int(base)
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
    _parse_cron_field(parts[3], 1, 12)
    _parse_cron_field(parts[4], 0, 7)
    return cleaned


def cron_matches(expr: str, dt: datetime) -> bool:
    """Return True if the 5-field cron expression matches the given datetime (minute granularity)."""
    cleaned = (expr or "").strip()
    expanded = _CRON_MACROS.get(cleaned.lower(), cleaned)
    parts = expanded.split()
    if len(parts) != 5:
        return False
    try:
        mins = _parse_cron_field(parts[0], 0, 59)
        hours = _parse_cron_field(parts[1], 0, 23)
        doms = _parse_cron_field(parts[2], 1, 31)
        months = _parse_cron_field(parts[3], 1, 12)
        dows = _parse_cron_field(parts[4], 0, 7)
    except ValueError:
        return False

    # Normalize Sunday (both 0 and 7 mean Sunday in POSIX cron; Python weekday(): Mon=0..Sun=6)
    if 7 in dows:
        dows.add(0)
    cron_dow = (dt.weekday() + 1) % 7
    return (
        dt.minute in mins
        and dt.hour in hours
        and dt.day in doms
        and dt.month in months
        and cron_dow in dows
    )


def _row_to_schedule(row) -> Dict[str, Any]:
    d = dict(row)
    d["dry_run"] = bool(d.get("dry_run", 0))
    d["use_tracker_api"] = bool(d.get("use_tracker_api", 1))
    d["incremental"] = bool(d.get("incremental", 0))
    d["emit_fhir_bundle"] = bool(d.get("emit_fhir_bundle", 0))
    d["enabled"] = bool(d.get("enabled", 1))
    return d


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
    visit_type_name: str,
    cron_expr: str,
    facility_code: str = "",
    extraction_mode: str = "auto",
    dhis2_target: str = "online",
    lookback_days: int = 1,
    mapping_mode: str = "upload",
    dry_run: bool = False,
    use_tracker_api: bool = True,
    incremental: bool = False,
    emit_fhir_bundle: bool = False,
    enabled: bool = True,
    created_by: str = "system",
) -> Dict[str, Any]:
    validate_cron_expr(cron_expr)
    norm_sys = "o3" if system.lower() in ("o3", "openmrs3") else "bahmni"
    sid = f"sched_{uuid.uuid4().hex[:8]}"
    now = datetime.now(timezone.utc).isoformat()
    conn = get_db_connection()
    conn.execute(
        """
        INSERT INTO interop_schedules (
            id, name, system, extraction_mode, facility_name, facility_code, visit_type_name,
            dhis2_target, cron_expr, lookback_days, mapping_mode, dry_run, use_tracker_api,
            incremental, emit_fhir_bundle, enabled, created_by, created_at, updated_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            sid,
            name.strip(),
            norm_sys,
            (extraction_mode or "auto").strip().lower(),
            facility_name.strip(),
            (facility_code or "").strip(),
            visit_type_name.strip(),
            "offline" if str(dhis2_target).lower() == "offline" else "online",
            cron_expr.strip(),
            max(1, int(lookback_days or 1)),
            (mapping_mode or "upload").strip().lower(),
            int(bool(dry_run)),
            int(bool(use_tracker_api)),
            int(bool(incremental)),
            int(bool(emit_fhir_bundle)),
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
    allowed = {
        "name", "system", "extraction_mode", "facility_name", "facility_code",
        "visit_type_name", "dhis2_target", "cron_expr", "lookback_days",
        "mapping_mode", "dry_run", "use_tracker_api", "incremental", "emit_fhir_bundle", "enabled",
    }
    sets = []
    vals = []
    for k, v in updates.items():
        if k not in allowed or v is None:
            continue
        if k in ("dry_run", "use_tracker_api", "incremental", "emit_fhir_bundle", "enabled"):
            v = int(bool(v))
        elif k == "lookback_days":
            v = max(1, int(v))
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
        get_dhis2_credentials,
        get_emr_credentials,
        run_bahmni_pipeline_worker,
        run_o3_pipeline_worker,
    )

    sched = get_schedule(schedule_id)
    if not sched:
        raise KeyError(f"Schedule not found: {schedule_id}")

    today = datetime.now(timezone.utc).date()
    start_date = (today - timedelta(days=int(sched.get("lookback_days", 1)))).isoformat()
    end_date = today.isoformat()

    is_o3 = sched["system"] == "o3"
    emr_creds = get_emr_credentials("o3" if is_o3 else "bahmni")
    target_key = "dhis2_offline" if sched["dhis2_target"] == "offline" else "dhis2_online"
    dhis2_creds = get_dhis2_credentials(target_key)
    fac_code = sched.get("facility_code") or resolve_facility_code(sched["facility_name"])

    worker_args: Dict[str, Any] = {
        "emr_base_url": emr_creds["base_url"],
        "emr_username": emr_creds["username"],
        "emr_password": emr_creds["password"],
        "facility_name": sched["facility_name"],
        "facility_code": fac_code,
        "visit_type_name": sched["visit_type_name"],
        "start_date": start_date,
        "end_date": end_date,
        "dhis2_url": dhis2_creds["base_url"],
        "dhis2_username": dhis2_creds["username"],
        "dhis2_password": dhis2_creds["password"],
        "dry_run": bool(sched["dry_run"]),
        "use_tracker_api": bool(sched.get("use_tracker_api", True)),
        "incremental": bool(sched.get("incremental", False)),
        "emit_fhir_bundle": bool(sched.get("emit_fhir_bundle", False)),
    }
    if is_o3:
        worker_args["extraction_mode"] = sched.get("extraction_mode", "auto")
        worker_fn = run_o3_pipeline_worker
        mod_name = "interop_o3_scheduled"
    else:
        worker_args["mapping_mode"] = sched.get("mapping_mode", "upload")
        worker_fn = run_bahmni_pipeline_worker
        mod_name = "interop_bahmni_scheduled"

    job_title = f"[Scheduled] {sched['name']} ({start_date}..{end_date})"
    job_id = str(
        job_engine.submit_job(
            title=job_title,
            module=mod_name,
            worker_func=worker_fn,
            worker_args=worker_args,
            user_id=triggered_by,
        )
    )

    now_iso = datetime.now(timezone.utc).isoformat()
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

    def tick(self, now: Optional[datetime] = None) -> List[Dict[str, Any]]:
        """Evaluate all enabled cron schedules for the given minute and run periodic PHI TTL cleanup."""
        current = now or datetime.now(timezone.utc)
        hour_key = current.strftime("%Y-%m-%d %H")
        if int(settings.PHI_RETENTION_HOURS or 0) > 0 and self._last_phi_purge_hour != hour_key:
            self._last_phi_purge_hour = hour_key
            try:
                from backend.modules.interop.phi_protection import purge_expired_phi_artifacts
                purge_expired_phi_artifacts()
            except Exception as exc:
                logger.debug("Scheduled PHI retention purge skipped: %s", exc)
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
                    dispatched.append(res)
                    logger.info("Dispatched scheduled sync '%s' -> job %s", sched["name"], res["job_id"])
                except Exception as exc:
                    logger.error("Scheduled sync '%s' failed to dispatch: %s", sched["name"], exc)
        return dispatched

    def _loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                self.tick()
            except Exception as exc:
                logger.warning("Interop scheduler tick error: %s", exc)
            self._stop_event.wait(self.poll_seconds)


interop_scheduler = InteropScheduler(poll_seconds=settings.SCHEDULER_POLL_SECONDS)
