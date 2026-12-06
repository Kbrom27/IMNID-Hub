import re
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

from fastapi import APIRouter, Query

from backend.core.database import get_db_connection, list_server_connections
from backend.core.jobs.engine import job_engine

router = APIRouter(prefix="/api/dashboard", tags=["Dashboard"])

NEWBORN_KEYWORDS = (
    "nicu",
    "neonat",
    "newborn",
    "ncf",
    "nid",
    "baby",
    "infant",
    "qyjkpo",
    "pediatr",
    "paediatr",
)
MATERNAL_KEYWORDS = (
    "maternal",
    "delivery",
    "mid",
    "anc",
    "aloraifnkng",
    "obstetric",
    "labor",
    "labour",
)

# (pathway_id, label, method_group, source_domain)
PATHWAY_SPECS: List[Tuple[str, str, str, str]] = [
    ("o3_full_sync", "OpenMRS 3 → DHIS2 (Full Sync)", "emr_full_sync", "o3"),
    ("o3_export_import", "OpenMRS 3 → DHIS2 (Export / Import)", "emr_export_import", "o3"),
    ("bahmni_full_sync", "Bahmni → DHIS2 (Full Sync)", "emr_full_sync", "bahmni"),
    ("bahmni_export_import", "Bahmni → DHIS2 (Export / Import)", "emr_export_import", "bahmni"),
    ("smartcare_to_o3", "SmartCare → OpenMRS 3 Migration", "smartcare_o3", "smartcare"),
    ("dhis2_offline_to_online", "Offline → Online DHIS2 (Direct Sync)", "dhis2_direct", "data_management"),
    ("dhis2_export_import", "DHIS2 Tracker (Export / Import)", "dhis2_export_import", "data_management"),
    ("ncf_nid_redcap", "NCF → NID & REDCap Sync", "dhis2_export_import", "data_management"),
]

SOURCE_SPECS: List[Tuple[str, str, str]] = [
    ("o3", "OpenMRS 3 Pipeline", "#0d9488"),
    ("bahmni", "Bahmni Pipeline", "#059669"),
    ("smartcare", "SmartCare → O3", "#f59e0b"),
    ("data_management", "Data Management", "#6366f1"),
]

METHOD_SPECS: List[Tuple[str, str, str]] = [
    ("emr_full_sync", "O3 & Bahmni Full Sync", "#0d9488"),
    ("emr_export_import", "O3 & Bahmni Export / Import", "#059669"),
    ("smartcare_o3", "SmartCare → OpenMRS 3", "#f59e0b"),
    ("dhis2_direct", "Offline → Online DHIS2 Sync", "#6366f1"),
    ("dhis2_export_import", "DHIS2 Export / Import & NCF", "#0284c7"),
]

_SPLIT_RE = re.compile(r"(\d+)\s+newborns?,\s*(\d+)\s+maternal", re.IGNORECASE)
_COUNT_RE = re.compile(r"\b(\d+)\s+(?:patients?|rows?|records?|synced|processed)\b", re.IGNORECASE)
_REJECTED_RE = re.compile(r"\brejected\s*:\s*(\d+)\b", re.IGNORECASE)
_DATE_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})")


def _parse_iso_date(val: Optional[str]) -> Optional[date]:
    if not val:
        return None
    m = _DATE_RE.match(str(val).strip())
    if not m:
        return None
    try:
        return date.fromisoformat(m.group(1))
    except ValueError:
        return None


def _row_date_str(created_at: Any, completed_at: Any = None) -> str:
    for candidate in (completed_at, created_at):
        d = _parse_iso_date(str(candidate or ""))
        if d:
            return d.isoformat()
    return datetime.now(timezone.utc).date().isoformat()


def _is_dry_run_text(action: str, message: str) -> bool:
    blob = f"{action or ''} {message or ''}".lower()
    return any(
        tok in blob
        for tok in ("[dry run]", "dry_run", "dry-run", "preview", "_validate", "validate")
    )


def _extract_count(success_count: Any, total: Any, message: str) -> int:
    sc = int(success_count or 0)
    if sc > 0:
        return sc
    m = _COUNT_RE.search(message or "")
    if m:
        return int(m.group(1))
    tot = int(total or 0)
    if tot > 0 and tot != 100:
        return tot
    return 0


def _extract_rejected(fail_count: Any, message: str) -> int:
    fc = int(fail_count or 0)
    m = _REJECTED_RE.search(message or "")
    rej = int(m.group(1)) if m else 0
    return max(fc, rej)


def _classify_newborn_split(count: int, text_blob: str, *, force_newborn: bool = False) -> Tuple[int, int]:
    if count <= 0:
        return 0, 0
    m = _SPLIT_RE.search(text_blob or "")
    if m:
        nb = int(m.group(1))
        mat = int(m.group(2))
        if nb + mat > 0:
            if nb + mat == count:
                return nb, mat
            ratio = nb / (nb + mat)
            nb_adj = min(count, int(round(count * ratio)))
            return nb_adj, max(0, count - nb_adj)

    low = (text_blob or "").lower()
    if force_newborn or any(tok in low for tok in NEWBORN_KEYWORDS):
        return count, 0
    if any(tok in low for tok in MATERNAL_KEYWORDS):
        return 0, count
    return 0, count


def _empty_pathway_bucket(pid: str, label: str, mgroup: str, sdomain: str) -> Dict[str, Any]:
    return {
        "id": pid,
        "label": label,
        "method_group": mgroup,
        "source_domain": sdomain,
        "newborns": 0,
        "maternal_or_other": 0,
        "errors": 0,
        "runs": 0,
        "imported_newborns": 0,
        "imported_other": 0,
        "exported_newborns": 0,
        "exported_other": 0,
        "imported_runs": 0,
        "exported_runs": 0,
    }


def _resolve_date_window(
    start_date: Optional[str],
    end_date: Optional[str],
    days: Optional[int],
) -> Tuple[Optional[date], Optional[date]]:
    today = datetime.now(timezone.utc).date()
    sd = _parse_iso_date(start_date)
    ed = _parse_iso_date(end_date)
    if sd or ed:
        if sd and not ed:
            ed = today
        elif ed and not sd:
            sd = ed - timedelta(days=max((days or 30) - 1, 0))
        if sd and ed and sd > ed:
            sd, ed = ed, sd
        return sd, ed
    if days and days > 0:
        return today - timedelta(days=days - 1), today
    return None, None


def compute_sync_analytics(
    conn,
    *,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    days: Optional[int] = None,
    source: Optional[str] = "all",
) -> Dict[str, Any]:
    """
    Aggregate date-filtered synced newborn, successful, and rejected counts across
    all 4 domains (OpenMRS 3, Bahmni, SmartCare -> O3, Data Management) and 8 pathways,
    plus a day-by-day chronological ledger (`daily_series`).
    """
    source_filter = str(source or "all").strip().lower()
    if source_filter not in ("all", "o3", "bahmni", "smartcare", "data_management"):
        source_filter = "all"

    win_start, win_end = _resolve_date_window(start_date, end_date, days)

    def _in_window(d_iso: str) -> bool:
        d_obj = _parse_iso_date(d_iso)
        if not d_obj:
            return False
        if win_start and d_obj < win_start:
            return False
        if win_end and d_obj > win_end:
            return False
        return True

    # Collect normalized event records:
    # (day_iso, pathway_id, kind['direct'|'import'|'export'], newborns, other, rejected)
    events: List[Tuple[str, str, str, int, int, int]] = []
    seen_job_ids = set()

    # 1. Authoritative interop_sync_metrics rows (O3 & Bahmni Full Sync)
    try:
        metric_rows = conn.execute(
            """
            SELECT job_id, system, visit_type, status, dry_run, imported_ok, row_errors, created_at
            FROM interop_sync_metrics
            WHERE COALESCE(dry_run, 0) = 0
              AND status IN ('completed', 'completed_with_errors')
            """
        ).fetchall()
    except Exception:
        metric_rows = []

    for r in metric_rows:
        jid = str(r["job_id"] or "")
        if jid:
            seen_job_ids.add(jid)
        day_iso = _row_date_str(r["created_at"])
        if not _in_window(day_iso):
            continue
        sys_low = str(r["system"] or "").lower()
        pid = "o3_full_sync" if ("o3" in sys_low or "openmrs 3" in sys_low) else "bahmni_full_sync"
        cnt = int(r["imported_ok"] or 0)
        rej = int(r["row_errors"] or 0)
        nb, other = _classify_newborn_split(cnt, str(r["visit_type"] or ""))
        events.append((day_iso, pid, "direct", nb, other, rej))

    # 2. Unified jobs table (all other pathways + fallback for interop full sync)
    try:
        job_rows = conn.execute(
            """
            SELECT id, module, action, status, total, success_count, fail_count,
                   message, result_file, created_at, completed_at
            FROM jobs
            WHERE status = 'completed'
            """
        ).fetchall()
    except Exception:
        job_rows = []

    for j in job_rows:
        jid = str(j["id"] or "")
        if jid in seen_job_ids:
            continue
        day_iso = _row_date_str(j["created_at"], j["completed_at"])
        if not _in_window(day_iso):
            continue

        mod = str(j["module"] or "").strip().lower()
        action = str(j["action"] or "").strip()
        action_low = action.lower()
        msg = str(j["message"] or "")
        res_file = str(j["result_file"] or "")

        if _is_dry_run_text(action, msg):
            continue

        cnt = _extract_count(j["success_count"], j["total"], msg)
        rej = _extract_rejected(j["fail_count"], msg)
        blob = f"{action} {msg} {res_file}"

        if mod == "interop_o3":
            nb, other = _classify_newborn_split(cnt, blob)
            events.append((day_iso, "o3_full_sync", "direct", nb, other, rej))
        elif mod == "interop_o3_import":
            nb, other = _classify_newborn_split(cnt, blob)
            events.append((day_iso, "o3_export_import", "import", nb, other, rej))
        elif mod == "interop_o3_export":
            nb, other = _classify_newborn_split(cnt, blob)
            events.append((day_iso, "o3_export_import", "export", nb, other, rej))
        elif mod == "interop_bahmni":
            nb, other = _classify_newborn_split(cnt, blob)
            events.append((day_iso, "bahmni_full_sync", "direct", nb, other, rej))
        elif mod == "interop_bahmni_import":
            nb, other = _classify_newborn_split(cnt, blob)
            events.append((day_iso, "bahmni_export_import", "import", nb, other, rej))
        elif mod == "interop_bahmni_export":
            nb, other = _classify_newborn_split(cnt, blob)
            events.append((day_iso, "bahmni_export_import", "export", nb, other, rej))
        elif mod == "smartcare":
            nb, other = _classify_newborn_split(cnt, blob)
            events.append((day_iso, "smartcare_to_o3", "direct", nb, other, rej))
        elif mod == "data_management":
            if action_low == "dhis2_sync_commit":
                nb, other = _classify_newborn_split(cnt, blob)
                events.append((day_iso, "dhis2_offline_to_online", "direct", nb, other, rej))
            elif action_low == "csv_import_commit":
                nb, other = _classify_newborn_split(cnt, blob)
                events.append((day_iso, "dhis2_export_import", "import", nb, other, rej))
            elif action_low == "tracker_data_export":
                nb, other = _classify_newborn_split(cnt, blob)
                events.append((day_iso, "dhis2_export_import", "export", nb, other, rej))
            elif action_low in ("ncf_nid_sync_commit", "redcap_sync_commit"):
                nb, other = _classify_newborn_split(cnt, blob, force_newborn=True)
                events.append((day_iso, "ncf_nid_redcap", "direct", nb, other, rej))

    pathway_meta = {pid: (label, mgroup, sdomain) for pid, label, mgroup, sdomain in PATHWAY_SPECS}

    # Aggregate raw events per (day, pathway) first so Export/Import deduplication is exact per day
    by_day_pathway: Dict[str, Dict[str, Dict[str, Any]]] = {}
    for day_iso, pid, kind, nb, other, rej in events:
        label, mgroup, sdomain = pathway_meta[pid]
        day_map = by_day_pathway.setdefault(day_iso, {})
        b = day_map.get(pid)
        if b is None:
            b = _empty_pathway_bucket(pid, label, mgroup, sdomain)
            day_map[pid] = b
        if kind == "import":
            b["imported_newborns"] += nb
            b["imported_other"] += other
            b["imported_runs"] += 1
        elif kind == "export":
            b["exported_newborns"] += nb
            b["exported_other"] += other
            b["exported_runs"] += 1
        else:
            b["newborns"] += nb
            b["maternal_or_other"] += other
            b["runs"] += 1
        b["errors"] += rej

    # Determine calendar days to render in daily_series
    today = datetime.now(timezone.utc).date()
    if win_start and win_end:
        span_days = (win_end - win_start).days + 1
        if span_days <= 90:
            series_dates = [(win_start + timedelta(days=i)).isoformat() for i in range(span_days)]
        else:
            series_dates = sorted(by_day_pathway.keys())
    else:
        if by_day_pathway:
            min_d = _parse_iso_date(min(by_day_pathway.keys())) or today
            max_d = max(_parse_iso_date(max(by_day_pathway.keys())) or today, today)
            if (max_d - min_d).days <= 30:
                start_plot = min(min_d, today - timedelta(days=13))
                span = (max_d - start_plot).days + 1
                series_dates = [(start_plot + timedelta(days=i)).isoformat() for i in range(span)]
            else:
                series_dates = sorted(by_day_pathway.keys())[-60:]
        else:
            series_dates = [(today - timedelta(days=i)).isoformat() for i in range(13, -1, -1)]

    # Build period-level aggregates for:
    # - by_source (ALWAYS across all 4 sources in the date window so scorecards stay populated!)
    # - pathways, by_method, daily_series, totals (respecting source_filter!)
    source_totals: Dict[str, Dict[str, Any]] = {
        sid: {
            "id": sid,
            "label": slabel,
            "color": scolor,
            "newborns": 0,
            "mothers": 0,
            "maternal_or_other": 0,
            "successful": 0,
            "rejected": 0,
            "runs": 0,
            "success_rate_pct": 100.0,
        }
        for sid, slabel, scolor in SOURCE_SPECS
    }

    pathway_totals: Dict[str, Dict[str, Any]] = {
        pid: {
            "id": pid,
            "label": label,
            "method_group": mgroup,
            "source_domain": sdomain,
            "newborns": 0,
            "mothers": 0,
            "maternal_or_other": 0,
            "total": 0,
            "errors": 0,
            "runs": 0,
            "imported_records": 0,
            "exported_records": 0,
            "export_only": False,
        }
        for pid, label, mgroup, sdomain in PATHWAY_SPECS
    }

    method_totals: Dict[str, Dict[str, Any]] = {
        mid: {
            "id": mid,
            "label": mlabel,
            "color": mcolor,
            "newborns": 0,
            "mothers": 0,
            "maternal_or_other": 0,
            "total": 0,
            "rejected": 0,
        }
        for mid, mlabel, mcolor in METHOD_SPECS
    }

    def _effective_bucket_counts(pid: str, b: Dict[str, Any]) -> Tuple[int, int, int, int, int, int]:
        if pid in ("o3_export_import", "bahmni_export_import", "dhis2_export_import"):
            imp_tot = b["imported_newborns"] + b["imported_other"]
            exp_tot = b["exported_newborns"] + b["exported_other"]
            use_exp = imp_tot == 0 and exp_tot > 0
            eff_nb = b["exported_newborns"] if use_exp else b["imported_newborns"]
            eff_other = b["exported_other"] if use_exp else b["imported_other"]
            eff_runs = b["imported_runs"] + b["exported_runs"]
            return eff_nb, eff_other, b["errors"], eff_runs, imp_tot, exp_tot
        eff_nb = b["newborns"]
        eff_other = b["maternal_or_other"]
        return eff_nb, eff_other, b["errors"], b["runs"], eff_nb + eff_other, 0

    daily_by_iso: Dict[str, Dict[str, Any]] = {}
    for d_iso in series_dates:
        d_obj = _parse_iso_date(d_iso)
        lbl = d_obj.strftime("%b %d") if d_obj else d_iso
        daily_by_iso[d_iso] = {
            "date": d_iso,
            "label": lbl,
            "newborns_synced": 0,
            "mothers_synced": 0,
            "maternal_or_other_synced": 0,
            "successful": 0,
            "rejected": 0,
            "runs": 0,
            "by_source": {
                sid: {"newborns": 0, "mothers": 0, "maternal_or_other": 0, "successful": 0, "rejected": 0, "runs": 0}
                for sid, _sl, _sc in SOURCE_SPECS
            },
        }

    # Roll up every active day cleanly
    for d_iso in sorted(by_day_pathway.keys()):
        day_map = by_day_pathway[d_iso]
        if d_iso not in daily_by_iso:
            d_obj = _parse_iso_date(d_iso)
            daily_by_iso[d_iso] = {
                "date": d_iso,
                "label": d_obj.strftime("%b %d") if d_obj else d_iso,
                "newborns_synced": 0,
                "mothers_synced": 0,
                "maternal_or_other_synced": 0,
                "successful": 0,
                "rejected": 0,
                "runs": 0,
                "by_source": {
                    sid: {"newborns": 0, "mothers": 0, "maternal_or_other": 0, "successful": 0, "rejected": 0, "runs": 0}
                    for sid, _sl, _sc in SOURCE_SPECS
                },
            }
        day_entry = daily_by_iso[d_iso]

        for pid, b in day_map.items():
            eff_nb, eff_other, eff_rej, eff_runs, imp_tot, exp_tot = _effective_bucket_counts(pid, b)
            eff_succ = eff_nb + eff_other
            sdomain = b["source_domain"]
            mgroup = b["method_group"]

            # Source scorecards always track all 4 domains for the selected date range
            st = source_totals[sdomain]
            st["newborns"] += eff_nb
            st["mothers"] += eff_other
            st["maternal_or_other"] += eff_other
            st["successful"] += eff_succ
            st["rejected"] += eff_rej
            st["runs"] += eff_runs

            # Per-day source breakdown always populated for tooltip/ledger drilldown
            ds = day_entry["by_source"][sdomain]
            ds["newborns"] += eff_nb
            ds["mothers"] += eff_other
            ds["maternal_or_other"] += eff_other
            ds["successful"] += eff_succ
            ds["rejected"] += eff_rej
            ds["runs"] += eff_runs

            if source_filter != "all" and sdomain != source_filter:
                continue

            day_entry["newborns_synced"] += eff_nb
            day_entry["mothers_synced"] += eff_other
            day_entry["maternal_or_other_synced"] += eff_other
            day_entry["successful"] += eff_succ
            day_entry["rejected"] += eff_rej
            day_entry["runs"] += eff_runs

            pt = pathway_totals[pid]
            pt["newborns"] += eff_nb
            pt["mothers"] += eff_other
            pt["maternal_or_other"] += eff_other
            pt["total"] += eff_succ
            pt["errors"] += eff_rej
            pt["runs"] += eff_runs
            pt["imported_records"] += imp_tot
            pt["exported_records"] += exp_tot

            mt = method_totals[mgroup]
            mt["newborns"] += eff_nb
            mt["mothers"] += eff_other
            mt["maternal_or_other"] += eff_other
            mt["total"] += eff_succ
            mt["rejected"] += eff_rej

    for pt in pathway_totals.values():
        pt["export_only"] = pt["imported_records"] == 0 and pt["exported_records"] > 0

    for st in source_totals.values():
        denom = st["successful"] + st["rejected"]
        st["success_rate_pct"] = round((st["successful"] / denom) * 100.0, 1) if denom > 0 else 100.0

    filtered_pathways = [
        pt
        for pt in pathway_totals.values()
        if source_filter == "all" or pt["source_domain"] == source_filter
    ]

    total_nb = sum(pt["newborns"] for pt in filtered_pathways)
    total_other = sum(pt["maternal_or_other"] for pt in filtered_pathways)
    total_succ = total_nb + total_other
    total_rej = sum(pt["errors"] for pt in filtered_pathways)
    total_runs = sum(pt["runs"] for pt in filtered_pathways)
    denom_all = total_succ + total_rej
    success_rate_pct = round((total_succ / denom_all) * 100.0, 1) if denom_all > 0 else 100.0

    ordered_daily = [daily_by_iso[k] for k in sorted(daily_by_iso.keys())]

    return {
        "date_range": {
            "start_date": win_start.isoformat() if win_start else None,
            "end_date": win_end.isoformat() if win_end else None,
            "source": source_filter,
            "total_days": len(ordered_daily),
        },
        "totals": {
            "newborns_synced": total_nb,
            "mothers_synced": total_other,
            "maternal_or_other_synced": total_other,
            "total_records_synced": total_succ,
            "successful_records": total_succ,
            "rejected_records": total_rej,
            "success_rate_pct": success_rate_pct,
            "total_errors": total_rej,
            "total_sync_runs": total_runs,
        },
        "by_source": list(source_totals.values()),
        "pathways": filtered_pathways,
        "by_method": list(method_totals.values()),
        "daily_series": ordered_daily,
    }


@router.get("/stats")
def get_dashboard_stats(
    start_date: Optional[str] = Query(default=None, description="Inclusive start date (YYYY-MM-DD)"),
    end_date: Optional[str] = Query(default=None, description="Inclusive end date (YYYY-MM-DD)"),
    days: Optional[int] = Query(default=None, ge=1, le=365, description="Rolling lookback window in days"),
    source: str = Query(default="all", description="Filter by source: all | o3 | bahmni | smartcare | data_management"),
):
    conn = get_db_connection()
    total_jobs = conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0]
    completed_jobs = conn.execute("SELECT COUNT(*) FROM jobs WHERE status = 'completed'").fetchone()[0]
    running_jobs = conn.execute("SELECT COUNT(*) FROM jobs WHERE status = 'running'").fetchone()[0]
    failed_jobs = conn.execute("SELECT COUNT(*) FROM jobs WHERE status IN ('failed', 'canceled')").fetchone()[0]
    sync_analytics = compute_sync_analytics(
        conn,
        start_date=start_date,
        end_date=end_date,
        days=days,
        source=source,
    )
    conn.close()

    recent_jobs = job_engine.list_jobs(limit=5)
    systems = list_server_connections()

    from backend.core.config import settings

    return {
        "app_env": settings.APP_ENV,
        "job_stats": {
            "total": total_jobs,
            "completed": completed_jobs,
            "running": running_jobs,
            "failed": failed_jobs,
        },
        "sync_analytics": sync_analytics,
        "configured_systems_count": len(systems),
        "recent_jobs": recent_jobs,
    }
