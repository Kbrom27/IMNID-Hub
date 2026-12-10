from __future__ import annotations

import json
import logging
import os
import threading
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional
from zoneinfo import ZoneInfo

from backend.core.config import settings
from backend.core.connections import normalize_container_url
from backend.core.database import get_db_connection
from backend.core.jobs.engine import job_engine
from backend.modules.interop.scheduler import cron_matches, validate_cron_expr

logger = logging.getLogger("imnid.data_management.scheduler")


def _local_now() -> datetime:
    """Return timezone-aware current time in the configured facility/app timezone."""
    tz_name = (os.getenv("APP_TIMEZONE") or os.getenv("TZ") or "Africa/Addis_Ababa").strip()
    try:
        return datetime.now(ZoneInfo(tz_name))
    except Exception:
        return datetime.now(timezone.utc)


def _normalize_direction(raw: Any) -> str:
    low = str(raw or "offline_to_online").strip().lower()
    if low in ("online_to_offline", "pull", "online->offline"):
        return "online_to_offline"
    return "offline_to_online"


def _normalize_date_window_mode(raw: Any) -> str:
    low = str(raw or "lookback").strip().lower()
    if low in ("all", "all_time", "full", "none"):
        return "all"
    return "lookback"


def _normalize_program_ids(raw: Any) -> List[str]:
    if isinstance(raw, str):
        stripped = raw.strip()
        if not stripped:
            return []
        try:
            parsed = json.loads(stripped)
            if isinstance(parsed, list):
                raw = parsed
            else:
                raw = [s.strip() for s in stripped.split(",")]
        except Exception:
            raw = [s.strip() for s in stripped.split(",")]
    if not isinstance(raw, (list, tuple, set)):
        return []
    seen = set()
    cleaned: List[str] = []
    for item in raw:
        val = str(item or "").strip()
        if val and val not in seen:
            seen.add(val)
            cleaned.append(val)
    return cleaned


def _row_to_dhis2_schedule(row) -> Dict[str, Any]:
    d = dict(row)
    raw_progs = d.pop("program_ids_json", "[]")
    try:
        parsed_progs = json.loads(raw_progs or "[]")
    except Exception:
        parsed_progs = []
    d["program_ids"] = _normalize_program_ids(parsed_progs)
    d["direction"] = _normalize_direction(d.get("direction"))
    d["date_window_mode"] = _normalize_date_window_mode(d.get("date_window_mode"))
    d["lookback_days"] = max(0, int(0 if d.get("lookback_days") is None else d["lookback_days"]))
    d["dry_run"] = bool(d.get("dry_run", 0))
    d["enabled"] = bool(d.get("enabled", 1))
    d["org_unit_id"] = str(d.get("org_unit_id") or "ALL").strip() or "ALL"
    d["org_unit_name"] = str(d.get("org_unit_name") or ("All Accessible Units" if d["org_unit_id"].upper() == "ALL" else d["org_unit_id"]))

    last_job_id = str(d.get("last_job_id") or "").strip()
    if last_job_id:
        try:
            job = job_engine.get_job(last_job_id)
            if job and job.get("status"):
                d["last_status"] = str(job["status"])
        except Exception:
            pass
    return d


def list_dhis2_schedules() -> List[Dict[str, Any]]:
    conn = get_db_connection()
    rows = conn.execute("SELECT * FROM dhis2_sync_schedules ORDER BY created_at DESC").fetchall()
    conn.close()
    return [_row_to_dhis2_schedule(r) for r in rows]


def get_dhis2_schedule(schedule_id: str) -> Optional[Dict[str, Any]]:
    conn = get_db_connection()
    row = conn.execute("SELECT * FROM dhis2_sync_schedules WHERE id = ?", (schedule_id,)).fetchone()
    conn.close()
    return _row_to_dhis2_schedule(row) if row else None


def create_dhis2_schedule(
    *,
    name: str,
    direction: str = "offline_to_online",
    program_ids: Optional[List[str]] = None,
    org_unit_id: str = "ALL",
    org_unit_name: str = "",
    cron_expr: str = "0 2 * * *",
    date_window_mode: str = "lookback",
    lookback_days: int = 7,
    dry_run: bool = False,
    enabled: bool = True,
    created_by: str = "system",
) -> Dict[str, Any]:
    clean_name = (name or "").strip()
    if not clean_name:
        raise ValueError("Schedule name is required.")
    validate_cron_expr(cron_expr)
    clean_programs = _normalize_program_ids(program_ids or [])
    if not clean_programs:
        raise ValueError("Select at least one DHIS2 tracker program to schedule.")

    clean_ou = (org_unit_id or "ALL").strip() or "ALL"
    if clean_ou.upper() == "ALL":
        clean_ou = "ALL"
        clean_ou_name = "All Accessible Units"
    else:
        clean_ou_name = (org_unit_name or "").strip() or clean_ou

    norm_mode = _normalize_date_window_mode(date_window_mode)
    lb_days = max(0, int(7 if lookback_days is None else lookback_days))
    sid = f"dsched_{uuid.uuid4().hex[:8]}"
    now = datetime.now(timezone.utc).isoformat()

    conn = get_db_connection()
    conn.execute(
        """
        INSERT INTO dhis2_sync_schedules (
            id, name, direction, program_ids_json, org_unit_id, org_unit_name,
            cron_expr, date_window_mode, lookback_days, dry_run, enabled,
            created_by, created_at, updated_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            sid,
            clean_name,
            _normalize_direction(direction),
            json.dumps(clean_programs),
            clean_ou,
            clean_ou_name,
            cron_expr.strip(),
            norm_mode,
            lb_days,
            int(bool(dry_run)),
            int(bool(enabled)),
            created_by,
            now,
            now,
        ),
    )
    conn.commit()
    conn.close()
    return get_dhis2_schedule(sid) or {}


def update_dhis2_schedule(schedule_id: str, updates: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    existing = get_dhis2_schedule(schedule_id)
    if not existing:
        return None
    if "cron_expr" in updates and updates["cron_expr"] is not None:
        validate_cron_expr(str(updates["cron_expr"]))
    if "name" in updates and updates["name"] is not None and not str(updates["name"]).strip():
        raise ValueError("Schedule name cannot be empty.")

    sets: List[str] = []
    vals: List[Any] = []

    if "name" in updates and updates["name"] is not None:
        sets.append("name = ?")
        vals.append(str(updates["name"]).strip())
    if "direction" in updates and updates["direction"] is not None:
        sets.append("direction = ?")
        vals.append(_normalize_direction(updates["direction"]))
    if "program_ids" in updates and updates["program_ids"] is not None:
        clean_programs = _normalize_program_ids(updates["program_ids"])
        if not clean_programs:
            raise ValueError("Select at least one DHIS2 tracker program to schedule.")
        sets.append("program_ids_json = ?")
        vals.append(json.dumps(clean_programs))
    if "org_unit_id" in updates and updates["org_unit_id"] is not None:
        ou_val = str(updates["org_unit_id"]).strip() or "ALL"
        if ou_val.upper() == "ALL":
            ou_val = "ALL"
        sets.append("org_unit_id = ?")
        vals.append(ou_val)
        if ou_val == "ALL" and not updates.get("org_unit_name"):
            sets.append("org_unit_name = ?")
            vals.append("All Accessible Units")
    if "org_unit_name" in updates and updates["org_unit_name"] is not None:
        ou_name = str(updates["org_unit_name"]).strip()
        if ou_name:
            sets.append("org_unit_name = ?")
            vals.append(ou_name)
    if "cron_expr" in updates and updates["cron_expr"] is not None:
        sets.append("cron_expr = ?")
        vals.append(str(updates["cron_expr"]).strip())
    if "date_window_mode" in updates and updates["date_window_mode"] is not None:
        sets.append("date_window_mode = ?")
        vals.append(_normalize_date_window_mode(updates["date_window_mode"]))
    if "lookback_days" in updates and updates["lookback_days"] is not None:
        sets.append("lookback_days = ?")
        vals.append(max(0, int(updates["lookback_days"])))
    for bool_col in ("dry_run", "enabled"):
        if bool_col in updates and updates[bool_col] is not None:
            sets.append(f"{bool_col} = ?")
            vals.append(int(bool(updates[bool_col])))

    if not sets:
        return existing

    sets.append("updated_at = ?")
    vals.append(datetime.now(timezone.utc).isoformat())
    vals.append(schedule_id)

    conn = get_db_connection()
    conn.execute(f"UPDATE dhis2_sync_schedules SET {', '.join(sets)} WHERE id = ?", vals)
    conn.commit()
    conn.close()
    return get_dhis2_schedule(schedule_id)


def delete_dhis2_schedule(schedule_id: str) -> bool:
    conn = get_db_connection()
    cur = conn.execute("DELETE FROM dhis2_sync_schedules WHERE id = ?", (schedule_id,))
    conn.commit()
    conn.close()
    return cur.rowcount > 0


def _resolve_instance_creds(server_key: str) -> Dict[str, str]:
    from backend.modules.data_management.service import get_dhis2_credentials

    creds = get_dhis2_credentials(server_key)
    raw_url = (creds.get("base_url") or "").strip()
    user = (creds.get("username") or "").strip()
    pw = (creds.get("password") or "").strip()

    if server_key == "dhis2_offline":
        raw_url = raw_url or (settings.DHIS2_OFFLINE_URL or "").strip()
        user = user or (settings.DHIS2_OFFLINE_USERNAME or "").strip()
        pw = pw or (settings.DHIS2_OFFLINE_PASSWORD or "").strip()
    elif server_key == "dhis2_online":
        raw_url = raw_url or (settings.DHIS2_ONLINE_URL or "").strip()
        user = user or (settings.DHIS2_ONLINE_USERNAME or "").strip()
        pw = pw or (settings.DHIS2_ONLINE_PASSWORD or "").strip()

    return {
        "base_url": normalize_container_url(raw_url) if raw_url else "",
        "username": user,
        "password": pw,
    }


def trigger_dhis2_schedule_now(schedule_id: str, triggered_by: str = "dhis2_scheduler") -> Dict[str, Any]:
    """Dispatch a scheduled DHIS2-to-DHIS2 sync job immediately via job_engine."""
    from backend.modules.data_management.service import run_dhis2_sync_worker

    sched = get_dhis2_schedule(schedule_id)
    if not sched:
        raise KeyError(f"DHIS2 schedule not found: {schedule_id}")

    prev_job_id = str(sched.get("last_job_id") or "").strip()
    if prev_job_id and triggered_by == "cron_scheduler":
        prev_job = job_engine.get_job(prev_job_id)
        if prev_job and prev_job.get("status") in ("running", "pending"):
            logger.info(
                "Skipping overlapping DHIS2 cron run for '%s' (job %s still %s).",
                sched["name"],
                prev_job_id,
                prev_job.get("status"),
            )
            return {"schedule_id": schedule_id, "job_id": prev_job_id, "skipped_overlapping": True}

    offline_creds = _resolve_instance_creds("dhis2_offline")
    online_creds = _resolve_instance_creds("dhis2_online")
    direction = _normalize_direction(sched.get("direction"))
    if direction == "online_to_offline":
        src_creds, tgt_creds = online_creds, offline_creds
    else:
        src_creds, tgt_creds = offline_creds, online_creds

    if sched.get("date_window_mode") == "all":
        start_date = ""
        end_date = ""
        window_label = "all time"
    else:
        today = _local_now().date()
        lb = max(0, int(sched.get("lookback_days") or 0))
        start_date = (today - timedelta(days=lb)).isoformat()
        end_date = today.isoformat()
        window_label = f"{start_date}..{end_date}"

    progs = _normalize_program_ids(sched.get("program_ids") or [])
    dry_run = bool(sched.get("dry_run"))
    job_type = "dhis2_sync_dry_run" if dry_run else "dhis2_sync_commit"

    job = job_engine.submit_job(
        job_type=job_type,
        description=f"[Scheduled DHIS2 Sync] {sched['name']} ({direction}, {window_label})",
        module="data_management",
        worker_fn=run_dhis2_sync_worker,
        source_url=src_creds["base_url"],
        source_user=src_creds["username"],
        source_pass=src_creds["password"],
        target_url=tgt_creds["base_url"],
        target_user=tgt_creds["username"],
        target_pass=tgt_creds["password"],
        org_unit_id=sched.get("org_unit_id") or "ALL",
        program_id=progs[0] if progs else "",
        program_ids=progs,
        start_date=start_date,
        end_date=end_date,
        dry_run=dry_run,
    )
    job_id = str(job.job_id)

    now_iso = datetime.now(timezone.utc).isoformat()
    conn = get_db_connection()
    conn.execute(
        "UPDATE dhis2_sync_schedules SET last_run_at = ?, last_job_id = ?, last_status = ?, updated_at = ? WHERE id = ?",
        (now_iso, job_id, "submitted", now_iso, schedule_id),
    )
    conn.commit()
    conn.close()
    return {
        "schedule_id": schedule_id,
        "job_id": job_id,
        "direction": direction,
        "start_date": start_date,
        "end_date": end_date,
    }


class Dhis2SyncScheduler:
    """Isolated cron scheduler for automated DHIS2-to-DHIS2 direct synchronizations."""

    def __init__(self, poll_seconds: int = 30) -> None:
        self.poll_seconds = max(5, int(poll_seconds))
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._last_fired_minute: Dict[str, str] = {}

    def start(self) -> None:
        if not settings.SCHEDULER_ENABLED:
            return
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._loop, name="dhis2-sync-cron-scheduler", daemon=True)
        self._thread.start()
        logger.info("IMNID DHIS2 Direct Sync Cron Scheduler started (poll=%ss).", self.poll_seconds)

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=3)

    def tick(self, now: Optional[datetime] = None) -> List[Dict[str, Any]]:
        """Evaluate all enabled DHIS2 sync cron schedules for the given minute."""
        current = now or _local_now()
        minute_key = current.strftime("%Y-%m-%d %H:%M")
        dispatched: List[Dict[str, Any]] = []
        for sched in list_dhis2_schedules():
            if not sched.get("enabled"):
                continue
            sid = sched["id"]
            if self._last_fired_minute.get(sid) == minute_key:
                continue
            if cron_matches(sched["cron_expr"], current):
                self._last_fired_minute[sid] = minute_key
                try:
                    res = trigger_dhis2_schedule_now(sid, triggered_by="cron_scheduler")
                    if not res.get("skipped_overlapping"):
                        dispatched.append(res)
                        logger.info("Dispatched scheduled DHIS2 sync '%s' -> job %s", sched["name"], res["job_id"])
                except Exception as exc:
                    logger.error("Scheduled DHIS2 sync '%s' failed to dispatch: %s", sched["name"], exc)
        return dispatched

    def _loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                self.tick()
            except Exception as exc:
                logger.warning("DHIS2 sync scheduler tick error: %s", exc)
            self._stop_event.wait(self.poll_seconds)


dhis2_sync_scheduler = Dhis2SyncScheduler(poll_seconds=settings.SCHEDULER_POLL_SECONDS)
