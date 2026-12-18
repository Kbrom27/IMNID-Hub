"""Background Cron Scheduler for OpenMRS 3 Automated Database Backups.

Features:
- Uses local host timezone (`get_local_now`) matching the other IMNID Hub schedulers.
- Optional missed-run catch-up (`catch_up_missed=True`): if a hospital server or desktop PC
  was turned off at the scheduled backup hour (e.g. 2:00 AM), the missed backup runs
  automatically as soon as IMNID Hub starts up.
- Overlap guard prevents concurrent dumps for the same schedule.
"""

from __future__ import annotations

import logging
import threading
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from backend.core.config import settings
from backend.core.database import get_db_connection
from backend.core.jobs.engine import job_engine
from backend.core.security import decrypt_secret, encrypt_secret
from backend.modules.interop.scheduler import cron_matches, get_local_now, validate_cron_expr
from backend.modules.server_management.service import (
    DEFAULT_BACKUP_DIR,
    DEFAULT_FILENAME_PREFIX,
    format_bytes,
    normalize_deployment_type,
    normalize_emr_system,
    normalize_file_format,
    normalize_target_mode,
    resolve_backup_directory,
    resolve_ssh_credentials,
    run_openmrs_backup_worker,
    sanitize_filename_prefix,
)

logger = logging.getLogger("imnid.server_management.scheduler")


def _parse_iso_to_local(ts_str: Optional[str]) -> Optional[datetime]:
    raw = str(ts_str or "").strip()
    if not raw:
        return None
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        local_tz = get_local_now().tzinfo
        if dt.tzinfo is None:
            return dt.replace(tzinfo=local_tz)
        return dt.astimezone(local_tz)
    except Exception:
        return None


def compute_next_run(cron_expr: str, now: Optional[datetime] = None, max_days: int = 35) -> Optional[str]:
    """Return ISO timestamp for the next scheduled minute matching `cron_expr`."""
    try:
        validate_cron_expr(cron_expr)
    except Exception:
        return None
    base = (now or get_local_now()).replace(second=0, microsecond=0) + timedelta(minutes=1)
    max_minutes = max(60, int(max_days) * 1440)
    # Fast path: scan minute-by-minute within 48h, then check hourly/day boundaries if needed
    for offset in range(max_minutes):
        cand = base + timedelta(minutes=offset)
        if cron_matches(cron_expr, cand):
            return cand.isoformat()
    return None


def compute_previous_due_run(
    cron_expr: str,
    now: Optional[datetime] = None,
    max_lookback_days: int = 7,
) -> Optional[datetime]:
    """Return the most recent scheduled minute strictly before `now` (within `max_lookback_days`)."""
    try:
        validate_cron_expr(cron_expr)
    except Exception:
        return None
    base = (now or get_local_now()).replace(second=0, microsecond=0) - timedelta(minutes=1)
    max_minutes = max(60, int(max_lookback_days) * 1440)
    for offset in range(max_minutes):
        cand = base - timedelta(minutes=offset)
        if cron_matches(cron_expr, cand):
            return cand
    return None


def _row_to_schedule(row, *, include_secrets: bool = False) -> Dict[str, Any]:
    d = dict(row)
    enc_db_pw = str(d.pop("encrypted_db_password", "") or "")
    enc_ssh_pw = str(d.pop("encrypted_ssh_password", "") or "")

    d["emr_system"] = normalize_emr_system(d.get("emr_system"))
    d["deployment_type"] = normalize_deployment_type(d.get("deployment_type"), d["emr_system"])
    d["target_mode"] = normalize_target_mode(d.get("target_mode"))
    d["use_vault_ssh"] = bool(d.get("use_vault_ssh", 0))
    d["file_format"] = normalize_file_format(d.get("file_format"))
    d["filename_prefix"] = sanitize_filename_prefix(
        d.get("filename_prefix") or DEFAULT_FILENAME_PREFIX,
        emr_system=d["emr_system"],
    )
    d["output_dir"] = str(d.get("output_dir") or DEFAULT_BACKUP_DIR).strip() or DEFAULT_BACKUP_DIR
    d["ssh_port"] = int(d.get("ssh_port") or 22)
    d["ssh_use_sudo"] = bool(d.get("ssh_use_sudo", 0))
    d["retention_count"] = max(0, int(0 if d.get("retention_count") is None else d["retention_count"]))
    d["catch_up_missed"] = bool(d.get("catch_up_missed", 1))
    d["enabled"] = bool(d.get("enabled", 1))
    d["has_db_password"] = bool(enc_db_pw)
    d["has_ssh_password"] = bool(enc_ssh_pw)
    d["last_backup_size_bytes"] = int(d.get("last_backup_size_bytes") or 0)
    d["last_backup_size_human"] = (
        format_bytes(d["last_backup_size_bytes"]) if d["last_backup_size_bytes"] > 0 else ""
    )
    d["next_run_at"] = compute_next_run(d.get("cron_expr", "")) if d["enabled"] else None
    d.setdefault("last_job_message", None)

    last_job_id = str(d.get("last_job_id") or "").strip()
    if last_job_id:
        try:
            job = job_engine.get_job(last_job_id)
            if job:
                if job.get("message"):
                    d["last_job_message"] = str(job["message"])
                if job.get("status"):
                    d["last_status"] = str(job["status"]).lower()
        except Exception:
            pass

    if include_secrets:
        d["_db_password"] = decrypt_secret(enc_db_pw) if enc_db_pw else ""
        d["_ssh_password"] = decrypt_secret(enc_ssh_pw) if enc_ssh_pw else ""
    return d


def list_backup_schedules(*, include_secrets: bool = False) -> List[Dict[str, Any]]:
    conn = get_db_connection()
    rows = conn.execute("SELECT * FROM db_backup_schedules ORDER BY created_at DESC").fetchall()
    conn.close()
    return [_row_to_schedule(r, include_secrets=include_secrets) for r in rows]


def get_backup_schedule(schedule_id: str, *, include_secrets: bool = False) -> Optional[Dict[str, Any]]:
    conn = get_db_connection()
    row = conn.execute("SELECT * FROM db_backup_schedules WHERE id = ?", (schedule_id,)).fetchone()
    conn.close()
    return _row_to_schedule(row, include_secrets=include_secrets) if row else None


def create_backup_schedule(
    *,
    name: str,
    emr_system: str = "openmrs3",
    deployment_type: str = "auto",
    target_mode: str = "local",
    use_vault_ssh: bool = False,
    container_name: str = "",
    project_dir: str = "",
    db_name: str = "openmrs",
    db_user: str = "",
    db_password: str = "",
    ssh_host: str = "",
    ssh_port: int = 22,
    ssh_username: str = "",
    ssh_password: str = "",
    ssh_use_sudo: bool = False,
    output_dir: str = DEFAULT_BACKUP_DIR,
    filename_prefix: str = DEFAULT_FILENAME_PREFIX,
    file_format: str = "sql.gz",
    retention_count: int = 30,
    catch_up_missed: bool = True,
    cron_expr: str = "0 2 * * *",
    enabled: bool = True,
    created_by: str = "admin",
) -> Dict[str, Any]:
    clean_name = str(name or "").strip()
    if not clean_name:
        raise ValueError("Schedule name is required.")

    clean_cron = validate_cron_expr(cron_expr)
    emr = normalize_emr_system(emr_system)
    dep = normalize_deployment_type(deployment_type, emr)
    mode = normalize_target_mode(target_mode)
    fmt = normalize_file_format(file_format)
    prefix = sanitize_filename_prefix(filename_prefix, emr_system=emr)
    clean_out = str(resolve_backup_directory(output_dir))

    if mode == "ssh":
        eff_host, _, eff_user, _ = resolve_ssh_credentials(
            emr_system=emr,
            use_vault_ssh=use_vault_ssh,
            ssh_host=ssh_host,
            ssh_port=ssh_port,
            ssh_username=ssh_username,
            ssh_password=ssh_password,
        )
        if not eff_host or not eff_user:
            raise ValueError(
                "SSH host and username are required when target mode is Remote SSH "
                "(or configure Bahmni Server SSH in Settings)."
            )

    sid = str(uuid.uuid4())[:12]
    now = get_local_now().isoformat()
    enc_db_pw = encrypt_secret(db_password) if db_password else ""
    enc_ssh_pw = encrypt_secret(ssh_password) if ssh_password else ""

    conn = get_db_connection()
    conn.execute(
        """
        INSERT INTO db_backup_schedules (
            id, name, emr_system, deployment_type, target_mode, use_vault_ssh,
            container_name, project_dir, db_name, db_user,
            encrypted_db_password, ssh_host, ssh_port, ssh_username, encrypted_ssh_password,
            ssh_use_sudo, output_dir, filename_prefix, file_format, retention_count,
            catch_up_missed, cron_expr, enabled, created_by, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            sid,
            clean_name,
            emr,
            dep,
            mode,
            1 if use_vault_ssh else 0,
            str(container_name or "").strip(),
            str(project_dir or "").strip(),
            str(db_name or "openmrs").strip() or "openmrs",
            str(db_user or "").strip(),
            enc_db_pw,
            str(ssh_host or "").strip(),
            int(ssh_port or 22),
            str(ssh_username or "").strip(),
            enc_ssh_pw,
            1 if ssh_use_sudo else 0,
            clean_out,
            prefix,
            fmt,
            max(0, int(retention_count or 0)),
            1 if catch_up_missed else 0,
            clean_cron,
            1 if enabled else 0,
            created_by or "admin",
            now,
            now,
        ),
    )
    conn.commit()
    conn.close()
    return get_backup_schedule(sid) or {}


def update_backup_schedule(schedule_id: str, updates: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    existing = get_backup_schedule(schedule_id, include_secrets=True)
    if not existing:
        return None

    name = str(updates.get("name", existing["name"]) or "").strip()
    if not name:
        raise ValueError("Schedule name cannot be empty.")

    cron_expr = validate_cron_expr(updates.get("cron_expr", existing["cron_expr"]))
    emr = normalize_emr_system(updates.get("emr_system", existing.get("emr_system", "openmrs3")))
    dep = normalize_deployment_type(updates.get("deployment_type", existing.get("deployment_type", "auto")), emr)
    mode = normalize_target_mode(updates.get("target_mode", existing["target_mode"]))
    use_vault_ssh = bool(updates.get("use_vault_ssh", existing.get("use_vault_ssh", False)))
    fmt = normalize_file_format(updates.get("file_format", existing["file_format"]))
    prefix = sanitize_filename_prefix(updates.get("filename_prefix", existing["filename_prefix"]), emr_system=emr)
    if "output_dir" in updates and updates["output_dir"] is not None:
        output_dir = str(resolve_backup_directory(updates["output_dir"]))
    else:
        output_dir = str(existing["output_dir"] or DEFAULT_BACKUP_DIR).strip() or DEFAULT_BACKUP_DIR
    ssh_host = str(updates.get("ssh_host", existing.get("ssh_host") or "")).strip()
    ssh_username = str(updates.get("ssh_username", existing.get("ssh_username") or "")).strip()

    if mode == "ssh":
        eff_host, _, eff_user, _ = resolve_ssh_credentials(
            emr_system=emr,
            use_vault_ssh=use_vault_ssh,
            ssh_host=ssh_host,
            ssh_port=int(updates.get("ssh_port", existing.get("ssh_port") or 22) or 22),
            ssh_username=ssh_username,
        )
        if not eff_host or not eff_user:
            raise ValueError("SSH host and username are required when target mode is Remote SSH.")

    clear_db_creds = bool(updates.get("clear_db_credentials", False))
    if clear_db_creds:
        db_user_val = ""
        enc_db_pw = ""
    else:
        db_user_val = str(updates.get("db_user", existing.get("db_user") or "")).strip()
        new_db_pw = updates.get("db_password")
        if new_db_pw is not None and str(new_db_pw) != "":
            enc_db_pw = encrypt_secret(str(new_db_pw))
        else:
            enc_db_pw = encrypt_secret(existing["_db_password"]) if existing.get("_db_password") else ""

    new_ssh_pw = updates.get("ssh_password")
    if new_ssh_pw is not None and str(new_ssh_pw) != "":
        enc_ssh_pw = encrypt_secret(str(new_ssh_pw))
    else:
        enc_ssh_pw = encrypt_secret(existing["_ssh_password"]) if existing.get("_ssh_password") else ""

    now = get_local_now().isoformat()
    conn = get_db_connection()
    conn.execute(
        """
        UPDATE db_backup_schedules
        SET name = ?, emr_system = ?, deployment_type = ?, target_mode = ?, use_vault_ssh = ?,
            container_name = ?, project_dir = ?,
            db_name = ?, db_user = ?, encrypted_db_password = ?,
            ssh_host = ?, ssh_port = ?, ssh_username = ?, encrypted_ssh_password = ?,
            ssh_use_sudo = ?, output_dir = ?, filename_prefix = ?, file_format = ?,
            retention_count = ?, catch_up_missed = ?, cron_expr = ?, enabled = ?, updated_at = ?
        WHERE id = ?
        """,
        (
            name,
            emr,
            dep,
            mode,
            1 if use_vault_ssh else 0,
            str(updates.get("container_name", existing.get("container_name") or "")).strip(),
            str(updates.get("project_dir", existing.get("project_dir") or "")).strip(),
            str(updates.get("db_name", existing.get("db_name") or "openmrs")).strip() or "openmrs",
            db_user_val,
            enc_db_pw,
            ssh_host,
            int(updates.get("ssh_port", existing.get("ssh_port") or 22) or 22),
            ssh_username,
            enc_ssh_pw,
            1 if updates.get("ssh_use_sudo", existing.get("ssh_use_sudo", False)) else 0,
            output_dir,
            prefix,
            fmt,
            max(0, int(updates.get("retention_count", existing.get("retention_count", 30)) or 0)),
            1 if updates.get("catch_up_missed", existing.get("catch_up_missed", True)) else 0,
            cron_expr,
            1 if updates.get("enabled", existing.get("enabled", True)) else 0,
            now,
            schedule_id,
        ),
    )
    conn.commit()
    conn.close()
    return get_backup_schedule(schedule_id)


def delete_backup_schedule(schedule_id: str) -> bool:
    conn = get_db_connection()
    cur = conn.execute("DELETE FROM db_backup_schedules WHERE id = ?", (schedule_id,))
    conn.commit()
    deleted = cur.rowcount > 0
    conn.close()
    return deleted


def sync_backup_schedule_last_result(
    schedule_id: str,
    job_id: str,
    status: str,
    backup_file: Optional[str],
    size_bytes: int,
) -> None:
    clean_id = str(schedule_id or "").strip()
    if not clean_id:
        return
    try:
        conn = get_db_connection()
        now = get_local_now().isoformat()
        if backup_file:
            conn.execute(
                """
                UPDATE db_backup_schedules
                SET last_status = ?, last_backup_file = ?, last_backup_size_bytes = ?, updated_at = ?
                WHERE id = ? AND (last_job_id = ? OR last_job_id IS NULL)
                """,
                (status, backup_file, int(size_bytes or 0), now, clean_id, job_id),
            )
        else:
            conn.execute(
                """
                UPDATE db_backup_schedules
                SET last_status = ?, updated_at = ?
                WHERE id = ? AND (last_job_id = ? OR last_job_id IS NULL)
                """,
                (status, now, clean_id, job_id),
            )
        conn.commit()
        conn.close()
    except Exception:
        pass


def trigger_backup_schedule_now(
    schedule_id: str,
    *,
    triggered_by: str = "manual",
) -> Dict[str, Any]:
    sched = get_backup_schedule(schedule_id, include_secrets=True)
    if not sched:
        raise ValueError(f"Backup schedule '{schedule_id}' not found.")

    # Overlap guard
    prev_job_id = str(sched.get("last_job_id") or "").strip()
    if prev_job_id:
        try:
            prev_job = job_engine.get_job(prev_job_id)
            if prev_job and str(prev_job.get("status") or "").lower() in ("pending", "running"):
                return {
                    "schedule_id": schedule_id,
                    "job_id": prev_job_id,
                    "skipped_overlapping": True,
                    "message": f"Previous backup job {prev_job_id} is still running.",
                }
        except Exception:
            pass

    tag = "[Catch-Up Backup]" if triggered_by == "catch_up" else "[Scheduled Backup]"
    emr = normalize_emr_system(sched.get("emr_system", "openmrs3"))
    job_type = "bahmni_db_backup" if emr == "bahmni" else "openmrs3_db_backup"
    job = job_engine.submit_job(
        job_type=job_type,
        description=f"{tag} {sched['name']} ({emr.upper()}, .{sched['file_format']} -> {sched['output_dir']})",
        module="server_management",
        worker_fn=run_openmrs_backup_worker,
        resumable=False,
        emr_system=emr,
        deployment_type=sched.get("deployment_type") or "auto",
        target_mode=sched["target_mode"],
        use_vault_ssh=bool(sched.get("use_vault_ssh", False)),
        container_name=sched.get("container_name") or "",
        project_dir=sched.get("project_dir") or "",
        db_name=sched.get("db_name") or "openmrs",
        db_user=sched.get("db_user") or "",
        db_password=sched.get("_db_password") or "",
        ssh_host=sched.get("ssh_host") or "",
        ssh_port=sched.get("ssh_port") or 22,
        ssh_username=sched.get("ssh_username") or "",
        ssh_password=sched.get("_ssh_password") or "",
        ssh_use_sudo=bool(sched.get("ssh_use_sudo", False)),
        output_dir=sched["output_dir"],
        filename_prefix=sched["filename_prefix"],
        file_format=sched["file_format"],
        retention_count=sched["retention_count"],
        schedule_id=schedule_id,
    )

    job_id = str(job.job_id)
    now_iso = get_local_now().isoformat()
    conn = get_db_connection()
    conn.execute(
        "UPDATE db_backup_schedules SET last_run_at = ?, last_job_id = ?, last_status = ?, updated_at = ? WHERE id = ?",
        (now_iso, job_id, "submitted", now_iso, schedule_id),
    )
    conn.commit()
    conn.close()
    return {
        "schedule_id": schedule_id,
        "job_id": job_id,
        "triggered_by": triggered_by,
        "file_format": sched["file_format"],
        "output_dir": sched["output_dir"],
    }


class DbBackupScheduler:
    """Background cron scheduler for OpenMRS 3 automated database backups with missed-run catch-up."""

    def __init__(self, poll_seconds: int = 30) -> None:
        self.poll_seconds = max(5, int(poll_seconds))
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._last_fired_minute: Dict[str, str] = {}
        self._last_catchup_due: Dict[str, str] = {}

    def start(self) -> None:
        if not settings.SCHEDULER_ENABLED:
            return
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._loop, name="db-backup-cron-scheduler", daemon=True)
        self._thread.start()
        logger.info("IMNID Server Management DB Backup Scheduler started (poll=%ss).", self.poll_seconds)

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=3)

    def tick(self, now: Optional[datetime] = None) -> List[Dict[str, Any]]:
        """Evaluate enabled backup schedules for the current minute (and catch up missed runs)."""
        current = now or get_local_now()
        minute_key = current.strftime("%Y-%m-%d %H:%M")
        dispatched: List[Dict[str, Any]] = []

        for sched in list_backup_schedules():
            if not sched.get("enabled"):
                continue
            sid = sched["id"]
            if self._last_fired_minute.get(sid) == minute_key:
                continue

            if cron_matches(sched["cron_expr"], current):
                self._last_fired_minute[sid] = minute_key
                try:
                    res = trigger_backup_schedule_now(sid, triggered_by="cron_scheduler")
                    if not res.get("skipped_overlapping"):
                        dispatched.append(res)
                        logger.info("Dispatched scheduled DB backup '%s' -> job %s", sched["name"], res["job_id"])
                except Exception as exc:
                    logger.error("Scheduled DB backup '%s' failed to dispatch: %s", sched["name"], exc)
                continue

            # Missed-run catch-up for hospital PCs that were powered off at the scheduled backup time
            if sched.get("catch_up_missed"):
                prev_due = compute_previous_due_run(sched["cron_expr"], current, max_lookback_days=7)
                baseline = _parse_iso_to_local(sched.get("last_run_at") or sched.get("created_at"))
                if prev_due is not None and baseline is not None and prev_due > baseline:
                    due_key = prev_due.strftime("%Y-%m-%d %H:%M")
                    if self._last_catchup_due.get(sid) != due_key:
                        self._last_catchup_due[sid] = due_key
                        self._last_fired_minute[sid] = minute_key
                        try:
                            res = trigger_backup_schedule_now(sid, triggered_by="catch_up")
                            if not res.get("skipped_overlapping"):
                                dispatched.append(res)
                                logger.info(
                                    "Dispatched catch-up DB backup '%s' (missed %s) -> job %s",
                                    sched["name"],
                                    due_key,
                                    res["job_id"],
                                )
                        except Exception as exc:
                            logger.error("Catch-up DB backup '%s' failed to dispatch: %s", sched["name"], exc)
        return dispatched

    def _loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                self.tick()
            except Exception as exc:
                logger.warning("DB backup scheduler tick error: %s", exc)
            wait_secs = min(self.poll_seconds, max(1.0, 60.0 - get_local_now().second))
            self._stop_event.wait(wait_secs)


db_backup_scheduler = DbBackupScheduler(poll_seconds=settings.SCHEDULER_POLL_SECONDS)
