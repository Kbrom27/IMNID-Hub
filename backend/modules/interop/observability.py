from __future__ import annotations

import logging
import smtplib
import uuid
from datetime import datetime, timezone
from email.message import EmailMessage
from typing import Any, Dict, List, Optional

import requests

from backend.core.config import settings
from backend.core.database import get_db_connection
from backend.core.security import decrypt_secret, encrypt_secret
from backend.core.tls import request_with_tls_fallback, resolve_tls_verify

logger = logging.getLogger("imnid.interop.observability")


def record_sync_metric(
    *,
    job_id: str,
    system: str,
    facility_name: str,
    visit_type: str,
    status: str,
    dry_run: bool = False,
    patients_extracted: int = 0,
    transformed_rows: int = 0,
    imported_ok: int = 0,
    row_errors: int = 0,
    conflicts_healed: int = 0,
    relationships_linked: int = 0,
    duration_seconds: float = 0.0,
    completeness_pct: float = 0.0,
) -> Dict[str, Any]:
    now = datetime.now(timezone.utc).isoformat()
    dur = max(float(duration_seconds or 0.0), 0.001)
    total_attempted = int(imported_ok or 0) + int(row_errors or 0)
    throughput = round(total_attempted / dur, 3) if total_attempted > 0 else 0.0
    if completeness_pct <= 0 and patients_extracted > 0:
        completeness_pct = round((float(transformed_rows or patients_extracted) / float(patients_extracted)) * 100.0, 2)

    try:
        conn = get_db_connection()
        conn.execute(
            """
            INSERT INTO interop_sync_metrics (
                job_id, system, facility_name, visit_type, status, dry_run,
                patients_extracted, transformed_rows, imported_ok, row_errors,
                conflicts_healed, relationships_linked, duration_seconds,
                throughput_rps, completeness_pct, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                str(job_id or ""),
                str(system or ""),
                str(facility_name or ""),
                str(visit_type or ""),
                str(status or "completed"),
                1 if dry_run else 0,
                int(patients_extracted or 0),
                int(transformed_rows or 0),
                int(imported_ok or 0),
                int(row_errors or 0),
                int(conflicts_healed or 0),
                int(relationships_linked or 0),
                round(float(duration_seconds or 0.0), 3),
                throughput,
                round(float(completeness_pct or 0.0), 2),
                now,
            ),
        )
        conn.commit()
        conn.close()
    except Exception as exc:
        logger.warning("Failed to record sync metric: %s", exc)

    metric = {
        "job_id": job_id,
        "system": system,
        "facility_name": facility_name,
        "visit_type": visit_type,
        "status": status,
        "dry_run": dry_run,
        "patients_extracted": patients_extracted,
        "transformed_rows": transformed_rows,
        "imported_ok": imported_ok,
        "row_errors": row_errors,
        "conflicts_healed": conflicts_healed,
        "relationships_linked": relationships_linked,
        "duration_seconds": round(float(duration_seconds or 0.0), 3),
        "throughput_rps": throughput,
        "completeness_pct": round(float(completeness_pct or 0.0), 2),
        "created_at": now,
    }

    # Evaluate alert rules automatically (non-blocking best effort)
    if not dry_run:
        error_rate = (float(row_errors) / float(total_attempted)) if total_attempted > 0 else 0.0
        if status in ("failed", "interrupted"):
            dispatch_sync_alert(
                event_type="sync_failure",
                summary=f"IMNID Sync Failed: {facility_name} ({system} / {visit_type})",
                details=metric,
            )
        elif error_rate >= float(settings.ALERT_ERROR_RATE_THRESHOLD) and row_errors > 0:
            dispatch_sync_alert(
                event_type="high_error_rate",
                summary=f"IMNID High Error Rate ({round(error_rate * 100, 1)}%): {facility_name} ({visit_type})",
                details={**metric, "error_rate": round(error_rate, 4)},
            )

    return metric


def list_sync_metrics(limit: int = 100) -> List[Dict[str, Any]]:
    conn = get_db_connection()
    rows = conn.execute(
        "SELECT * FROM interop_sync_metrics ORDER BY id DESC LIMIT ?",
        (int(limit),),
    ).fetchall()
    conn.close()
    out: List[Dict[str, Any]] = []
    for r in rows:
        d = dict(r)
        d["dry_run"] = bool(d.get("dry_run"))
        out.append(d)
    return out


def get_evaluation_summary() -> Dict[str, Any]:
    """Generate MOH / conference-ready quantitative interoperability analytics summary."""
    rows = list_sync_metrics(limit=1000)
    live_rows = [r for r in rows if not r.get("dry_run")]
    total_runs = len(live_rows)
    successful_runs = sum(1 for r in live_rows if r.get("status") in ("completed", "completed_with_errors"))
    failed_runs = sum(1 for r in live_rows if r.get("status") in ("failed", "interrupted"))
    total_extracted = sum(int(r.get("patients_extracted") or 0) for r in live_rows)
    total_imported = sum(int(r.get("imported_ok") or 0) for r in live_rows)
    total_errors = sum(int(r.get("row_errors") or 0) for r in live_rows)
    total_conflicts_healed = sum(int(r.get("conflicts_healed") or 0) for r in live_rows)
    total_relationships = sum(int(r.get("relationships_linked") or 0) for r in live_rows)
    avg_duration = round(
        sum(float(r.get("duration_seconds") or 0.0) for r in live_rows) / total_runs, 2
    ) if total_runs else 0.0
    avg_throughput = round(
        sum(float(r.get("throughput_rps") or 0.0) for r in live_rows) / total_runs, 2
    ) if total_runs else 0.0
    rejection_rate_pct = round(
        (total_errors / max(total_imported + total_errors, 1)) * 100.0, 2
    ) if (total_imported + total_errors) else 0.0

    by_system: Dict[str, Dict[str, Any]] = {}
    by_facility: Dict[str, Dict[str, Any]] = {}
    for r in live_rows:
        sys_key = str(r.get("system") or "unknown")
        fac_key = str(r.get("facility_name") or "unknown")
        for bucket, key in ((by_system, sys_key), (by_facility, fac_key)):
            entry = bucket.setdefault(
                key,
                {
                    "runs": 0,
                    "patients_extracted": 0,
                    "imported_ok": 0,
                    "row_errors": 0,
                    "relationships_linked": 0,
                },
            )
            entry["runs"] += 1
            entry["patients_extracted"] += int(r.get("patients_extracted") or 0)
            entry["imported_ok"] += int(r.get("imported_ok") or 0)
            entry["row_errors"] += int(r.get("row_errors") or 0)
            entry["relationships_linked"] += int(r.get("relationships_linked") or 0)

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "totals": {
            "live_sync_runs": total_runs,
            "dry_run_validations": len(rows) - total_runs,
            "successful_runs": successful_runs,
            "failed_runs": failed_runs,
            "patients_extracted": total_extracted,
            "records_imported_ok": total_imported,
            "row_errors": total_errors,
            "conflicts_self_healed": total_conflicts_healed,
            "mother_neonate_relationships_linked": total_relationships,
            "rejection_rate_pct": rejection_rate_pct,
            "avg_duration_seconds": avg_duration,
            "avg_throughput_records_per_sec": avg_throughput,
        },
        "by_emr_generation": by_system,
        "by_facility": by_facility,
        "recent_runs": rows[:20],
    }


def _prom_escape(val: str) -> str:
    return str(val or "").replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ")


def render_prometheus_metrics() -> str:
    """Render Prometheus text exposition format metrics for /metrics scraping."""
    from backend.core.jobs.engine import job_engine

    rows = list_sync_metrics(limit=2000)
    with job_engine._lock:
        active_interop = sum(
            1
            for ctx in job_engine.jobs.values()
            if ctx.module.startswith("interop") and ctx.status in ("running", "pending")
        )

    lines: List[str] = [
        "# HELP imnid_interop_active_jobs Currently active interoperability jobs",
        "# TYPE imnid_interop_active_jobs gauge",
        f"imnid_interop_active_jobs {active_interop}",
        "# HELP imnid_interop_sync_runs_total Total interoperability sync runs by system, facility, status",
        "# TYPE imnid_interop_sync_runs_total counter",
    ]

    run_counts: Dict[tuple, int] = {}
    extracted_counts: Dict[tuple, int] = {}
    imported_counts: Dict[tuple, int] = {}
    error_counts: Dict[tuple, int] = {}
    rel_counts: Dict[tuple, int] = {}
    dur_sums: Dict[tuple, float] = {}

    for r in rows:
        if r.get("dry_run"):
            continue
        sys_k = _prom_escape(r.get("system", "unknown"))
        fac_k = _prom_escape(r.get("facility_name", "unknown"))
        st_k = _prom_escape(r.get("status", "unknown"))
        rk = (sys_k, fac_k, st_k)
        fk = (sys_k, fac_k)
        run_counts[rk] = run_counts.get(rk, 0) + 1
        extracted_counts[fk] = extracted_counts.get(fk, 0) + int(r.get("patients_extracted") or 0)
        imported_counts[fk] = imported_counts.get(fk, 0) + int(r.get("imported_ok") or 0)
        error_counts[fk] = error_counts.get(fk, 0) + int(r.get("row_errors") or 0)
        rel_counts[fk] = rel_counts.get(fk, 0) + int(r.get("relationships_linked") or 0)
        dur_sums[fk] = dur_sums.get(fk, 0.0) + float(r.get("duration_seconds") or 0.0)

    for (sys_k, fac_k, st_k), cnt in sorted(run_counts.items()):
        lines.append(f'imnid_interop_sync_runs_total{{system="{sys_k}",facility="{fac_k}",status="{st_k}"}} {cnt}')

    lines.extend([
        "# HELP imnid_interop_patients_extracted_total Total patients extracted from EMRs",
        "# TYPE imnid_interop_patients_extracted_total counter",
    ])
    for (sys_k, fac_k), cnt in sorted(extracted_counts.items()):
        lines.append(f'imnid_interop_patients_extracted_total{{system="{sys_k}",facility="{fac_k}"}} {cnt}')

    lines.extend([
        "# HELP imnid_interop_records_imported_total Total tracker records successfully imported to DHIS2",
        "# TYPE imnid_interop_records_imported_total counter",
    ])
    for (sys_k, fac_k), cnt in sorted(imported_counts.items()):
        lines.append(f'imnid_interop_records_imported_total{{system="{sys_k}",facility="{fac_k}"}} {cnt}')

    lines.extend([
        "# HELP imnid_interop_row_errors_total Total tracker import row errors",
        "# TYPE imnid_interop_row_errors_total counter",
    ])
    for (sys_k, fac_k), cnt in sorted(error_counts.items()):
        lines.append(f'imnid_interop_row_errors_total{{system="{sys_k}",facility="{fac_k}"}} {cnt}')

    lines.extend([
        "# HELP imnid_interop_relationships_linked_total Total DHIS2 mother-neonate relationships linked",
        "# TYPE imnid_interop_relationships_linked_total counter",
    ])
    for (sys_k, fac_k), cnt in sorted(rel_counts.items()):
        lines.append(f'imnid_interop_relationships_linked_total{{system="{sys_k}",facility="{fac_k}"}} {cnt}')

    lines.extend([
        "# HELP imnid_interop_sync_duration_seconds_total Cumulative sync execution duration in seconds",
        "# TYPE imnid_interop_sync_duration_seconds_total counter",
    ])
    for (sys_k, fac_k), val in sorted(dur_sums.items()):
        lines.append(f'imnid_interop_sync_duration_seconds_total{{system="{sys_k}",facility="{fac_k}"}} {round(val, 3)}')

    return "\n".join(lines) + "\n"


# ------------------------------------------------------------------------------
# Automated Alert Channels (Webhook / Telegram / SMTP)
# ------------------------------------------------------------------------------
def create_alert_channel(
    *,
    name: str,
    channel_type: str,
    target: str,
    secret: str = "",
    on_failure: bool = True,
    on_high_error_rate: bool = True,
    error_rate_threshold: float = 0.2,
    enabled: bool = True,
) -> Dict[str, Any]:
    ctype = (channel_type or "").strip().lower()
    if ctype not in ("webhook", "telegram", "smtp"):
        raise ValueError("channel_type must be 'webhook', 'telegram', or 'smtp'.")
    if not (name or "").strip() or not (target or "").strip():
        raise ValueError("name and target are required.")
    cid = f"alert_{uuid.uuid4().hex[:10]}"
    now = datetime.now(timezone.utc).isoformat()
    conn = get_db_connection()
    conn.execute(
        """
        INSERT INTO interop_alert_channels (
            id, name, channel_type, target, secret_encrypted,
            on_failure, on_high_error_rate, error_rate_threshold, enabled, created_at, updated_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            cid,
            name.strip(),
            ctype,
            target.strip(),
            encrypt_secret(secret) if secret else "",
            1 if on_failure else 0,
            1 if on_high_error_rate else 0,
            float(error_rate_threshold),
            1 if enabled else 0,
            now,
            now,
        ),
    )
    conn.commit()
    row = conn.execute("SELECT * FROM interop_alert_channels WHERE id = ?", (cid,)).fetchone()
    conn.close()
    return _format_alert_row(row)


def _format_alert_row(row: Any, include_secret: bool = False) -> Dict[str, Any]:
    d = dict(row)
    enc = d.pop("secret_encrypted", "") or ""
    d["has_secret"] = bool(enc)
    if include_secret:
        d["secret"] = decrypt_secret(enc) if enc else ""
    d["on_failure"] = bool(d.get("on_failure"))
    d["on_high_error_rate"] = bool(d.get("on_high_error_rate"))
    d["enabled"] = bool(d.get("enabled"))
    return d


def list_alert_channels(*, include_secret: bool = False) -> List[Dict[str, Any]]:
    conn = get_db_connection()
    rows = conn.execute("SELECT * FROM interop_alert_channels ORDER BY created_at DESC").fetchall()
    conn.close()
    return [_format_alert_row(r, include_secret=include_secret) for r in rows]


def delete_alert_channel(channel_id: str) -> bool:
    conn = get_db_connection()
    cur = conn.execute("DELETE FROM interop_alert_channels WHERE id = ?", (channel_id,))
    conn.commit()
    ok = cur.rowcount > 0
    conn.close()
    return ok


def _deliver_single_alert(channel: Dict[str, Any], event_type: str, summary: str, details: Dict[str, Any]) -> Dict[str, Any]:
    ctype = channel["channel_type"]
    target = channel["target"]
    secret = channel.get("secret") or ""

    if ctype == "webhook":
        headers = {"Content-Type": "application/json"}
        if secret:
            headers["Authorization"] = f"Bearer {secret}"
        verify_arg = resolve_tls_verify(system="alert_webhook")
        resp, _ = request_with_tls_fallback(
            lambda v: requests.post(
                target,
                json={"event": event_type, "summary": summary, "details": details, "timestamp": datetime.now(timezone.utc).isoformat()},
                headers=headers,
                timeout=10,
                verify=v,
            ),
            target,
            verify_arg=verify_arg,
        )
        return {"ok": resp.status_code < 400, "status_code": resp.status_code}

    if ctype == "telegram":
        # target = chat_id, secret = bot_token
        if not secret:
            return {"ok": False, "error": "Telegram bot token secret is required"}
        url = f"https://api.telegram.org/bot{secret}/sendMessage"
        resp = requests.post(
            url,
            json={"chat_id": target, "text": f"[IMNID Hub Alert] {summary}\nEvent: {event_type}"},
            timeout=10,
            verify=resolve_tls_verify(system="telegram"),
        )
        return {"ok": resp.status_code < 400, "status_code": resp.status_code}

    if ctype == "smtp":
        # target = "smtp.host:587|from@host|to@host", secret = "username:password"
        parts = [p.strip() for p in target.split("|")]
        if len(parts) < 3:
            return {"ok": False, "error": "SMTP target must be 'host:port|from_email|to_email'"}
        host_port, from_addr, to_addr = parts[0], parts[1], parts[2]
        host, _, port_str = host_port.partition(":")
        port = int(port_str or "587")
        msg = EmailMessage()
        msg["Subject"] = f"[IMNID Hub] {summary}"
        msg["From"] = from_addr
        msg["To"] = to_addr
        msg.set_content(f"{summary}\n\nEvent: {event_type}\nDetails: {details}")
        with smtplib.SMTP(host, port, timeout=10) as smtp:
            try:
                smtp.starttls()
            except Exception:
                pass
            if ":" in secret:
                u, p = secret.split(":", 1)
                smtp.login(u, p)
            smtp.send_message(msg)
        return {"ok": True, "status_code": 250}

    return {"ok": False, "error": f"Unsupported channel_type: {ctype}"}


def dispatch_sync_alert(
    *,
    event_type: str,
    summary: str,
    details: Optional[Dict[str, Any]] = None,
    channel_id: Optional[str] = None,
) -> List[Dict[str, Any]]:
    channels = list_alert_channels(include_secret=True)
    results: List[Dict[str, Any]] = []
    for ch in channels:
        if channel_id and ch["id"] != channel_id:
            continue
        if not channel_id and not ch["enabled"]:
            continue
        if not channel_id:
            if event_type == "sync_failure" and not ch["on_failure"]:
                continue
            if event_type == "high_error_rate" and not ch["on_high_error_rate"]:
                continue
        try:
            res = _deliver_single_alert(ch, event_type, summary, details or {})
            results.append({"channel_id": ch["id"], "name": ch["name"], **res})
        except Exception as exc:
            logger.warning("Alert delivery failed on channel %s: %s", ch["id"], exc)
            results.append({"channel_id": ch["id"], "name": ch["name"], "ok": False, "error": str(exc)})
    return results
