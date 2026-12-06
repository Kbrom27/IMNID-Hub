import re
from typing import Any, Dict, List, Tuple

from fastapi import APIRouter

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

PATHWAY_SPECS: List[Tuple[str, str, str]] = [
    ("o3_full_sync", "OpenMRS 3 → DHIS2 (Full Sync)", "emr_full_sync"),
    ("o3_export_import", "OpenMRS 3 → DHIS2 (Export / Import)", "emr_export_import"),
    ("bahmni_full_sync", "Bahmni → DHIS2 (Full Sync)", "emr_full_sync"),
    ("bahmni_export_import", "Bahmni → DHIS2 (Export / Import)", "emr_export_import"),
    ("smartcare_to_o3", "SmartCare → OpenMRS 3 Migration", "smartcare_o3"),
    ("dhis2_offline_to_online", "Offline → Online DHIS2 (Direct Sync)", "dhis2_direct"),
    ("dhis2_export_import", "DHIS2 Tracker (Export / Import)", "dhis2_export_import"),
    ("ncf_nid_redcap", "NCF → NID & REDCap Sync", "dhis2_export_import"),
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
    # Ignore 100 when it was only a generic percentage progress bar denominator
    if tot > 0 and tot != 100:
        return tot
    return 0


def _classify_newborn_split(count: int, text_blob: str, *, force_newborn: bool = False) -> Tuple[int, int]:
    if count <= 0:
        return 0, 0
    m = _SPLIT_RE.search(text_blob or "")
    if m:
        nb = int(m.group(1))
        mat = int(m.group(2))
        if nb + mat > 0:
            # Cap or align proportionally to actual synced count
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
    # Unlabeled cohort (e.g. generic SmartCare or unspecified CSV import)
    return 0, count


def compute_sync_analytics(conn) -> Dict[str, Any]:
    """
    Aggregate synced newborn and patient counts across all IMNID Hub pathways:
    OpenMRS 3 / Bahmni (Full Sync vs. Export/Import), SmartCare -> OpenMRS 3,
    Offline -> Online DHIS2 Direct Sync, DHIS2 Tracker Export/Import, and NCF/REDCap.
    """
    buckets: Dict[str, Dict[str, Any]] = {}
    for pid, label, mgroup in PATHWAY_SPECS:
        buckets[pid] = {
            "id": pid,
            "label": label,
            "method_group": mgroup,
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

    seen_job_ids = set()

    # 1. Authoritative interoperability metrics table (O3 & Bahmni Full Sync)
    try:
        metric_rows = conn.execute(
            """
            SELECT job_id, system, visit_type, status, dry_run, imported_ok, row_errors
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
        sys_low = str(r["system"] or "").lower()
        pid = "o3_full_sync" if ("o3" in sys_low or "openmrs 3" in sys_low) else "bahmni_full_sync"
        cnt = int(r["imported_ok"] or 0)
        errs = int(r["row_errors"] or 0)
        nb, other = _classify_newborn_split(cnt, str(r["visit_type"] or ""))
        b = buckets[pid]
        b["newborns"] += nb
        b["maternal_or_other"] += other
        b["errors"] += errs
        b["runs"] += 1

    # 2. Unified jobs table covering all other pathways (Export/Import, SmartCare, DHIS2 Sync, NCF/REDCap)
    try:
        job_rows = conn.execute(
            """
            SELECT id, module, action, status, total, success_count, fail_count, message, result_file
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
        mod = str(j["module"] or "").strip().lower()
        action = str(j["action"] or "").strip()
        action_low = action.lower()
        msg = str(j["message"] or "")
        res_file = str(j["result_file"] or "")

        if _is_dry_run_text(action, msg):
            continue

        cnt = _extract_count(j["success_count"], j["total"], msg)
        errs = int(j["fail_count"] or 0)
        blob = f"{action} {msg} {res_file}"

        if mod == "interop_o3":
            nb, other = _classify_newborn_split(cnt, blob)
            b = buckets["o3_full_sync"]
            b["newborns"] += nb
            b["maternal_or_other"] += other
            b["errors"] += errs
            b["runs"] += 1
        elif mod == "interop_o3_import":
            nb, other = _classify_newborn_split(cnt, blob)
            b = buckets["o3_export_import"]
            b["imported_newborns"] += nb
            b["imported_other"] += other
            b["errors"] += errs
            b["imported_runs"] += 1
        elif mod == "interop_o3_export":
            nb, other = _classify_newborn_split(cnt, blob)
            b = buckets["o3_export_import"]
            b["exported_newborns"] += nb
            b["exported_other"] += other
            b["exported_runs"] += 1
        elif mod == "interop_bahmni":
            nb, other = _classify_newborn_split(cnt, blob)
            b = buckets["bahmni_full_sync"]
            b["newborns"] += nb
            b["maternal_or_other"] += other
            b["errors"] += errs
            b["runs"] += 1
        elif mod == "interop_bahmni_import":
            nb, other = _classify_newborn_split(cnt, blob)
            b = buckets["bahmni_export_import"]
            b["imported_newborns"] += nb
            b["imported_other"] += other
            b["errors"] += errs
            b["imported_runs"] += 1
        elif mod == "interop_bahmni_export":
            nb, other = _classify_newborn_split(cnt, blob)
            b = buckets["bahmni_export_import"]
            b["exported_newborns"] += nb
            b["exported_other"] += other
            b["exported_runs"] += 1
        elif mod == "smartcare":
            nb, other = _classify_newborn_split(cnt, blob)
            b = buckets["smartcare_to_o3"]
            b["newborns"] += nb
            b["maternal_or_other"] += other
            b["errors"] += errs
            b["runs"] += 1
        elif mod == "data_management":
            if action_low == "dhis2_sync_commit":
                nb, other = _classify_newborn_split(cnt, blob)
                b = buckets["dhis2_offline_to_online"]
                b["newborns"] += nb
                b["maternal_or_other"] += other
                b["errors"] += errs
                b["runs"] += 1
            elif action_low == "csv_import_commit":
                nb, other = _classify_newborn_split(cnt, blob)
                b = buckets["dhis2_export_import"]
                b["imported_newborns"] += nb
                b["imported_other"] += other
                b["errors"] += errs
                b["imported_runs"] += 1
            elif action_low == "tracker_data_export":
                nb, other = _classify_newborn_split(cnt, blob)
                b = buckets["dhis2_export_import"]
                b["exported_newborns"] += nb
                b["exported_other"] += other
                b["exported_runs"] += 1
            elif action_low in ("ncf_nid_sync_commit", "redcap_sync_commit"):
                nb, other = _classify_newborn_split(cnt, blob, force_newborn=True)
                b = buckets["ncf_nid_redcap"]
                b["newborns"] += nb
                b["maternal_or_other"] += other
                b["errors"] += errs
                b["runs"] += 1

    # Finalize Export/Import pathways without double-counting Export + Import on the same Hub
    pathways_out: List[Dict[str, Any]] = []
    method_totals: Dict[str, Dict[str, Any]] = {
        mid: {"id": mid, "label": mlabel, "color": mcolor, "newborns": 0, "maternal_or_other": 0, "total": 0}
        for mid, mlabel, mcolor in METHOD_SPECS
    }

    total_newborns = 0
    total_other = 0
    total_errors = 0
    total_runs = 0

    for pid, _label, mgroup in PATHWAY_SPECS:
        b = buckets[pid]
        if pid in ("o3_export_import", "bahmni_export_import", "dhis2_export_import"):
            imp_tot = b["imported_newborns"] + b["imported_other"]
            exp_tot = b["exported_newborns"] + b["exported_other"]
            use_export_only = imp_tot == 0 and exp_tot > 0
            eff_nb = b["exported_newborns"] if use_export_only else b["imported_newborns"]
            eff_other = b["exported_other"] if use_export_only else b["imported_other"]
            eff_runs = b["imported_runs"] + b["exported_runs"]
        else:
            imp_tot = b["newborns"] + b["maternal_or_other"]
            exp_tot = 0
            use_export_only = False
            eff_nb = b["newborns"]
            eff_other = b["maternal_or_other"]
            eff_runs = b["runs"]

        eff_tot = eff_nb + eff_other
        total_newborns += eff_nb
        total_other += eff_other
        total_errors += b["errors"]
        total_runs += eff_runs

        mt = method_totals[mgroup]
        mt["newborns"] += eff_nb
        mt["maternal_or_other"] += eff_other
        mt["total"] += eff_tot

        pathways_out.append(
            {
                "id": b["id"],
                "label": b["label"],
                "method_group": mgroup,
                "newborns": eff_nb,
                "maternal_or_other": eff_other,
                "total": eff_tot,
                "errors": b["errors"],
                "runs": eff_runs,
                "imported_records": imp_tot,
                "exported_records": exp_tot,
                "export_only": use_export_only,
            }
        )

    return {
        "totals": {
            "newborns_synced": total_newborns,
            "maternal_or_other_synced": total_other,
            "total_records_synced": total_newborns + total_other,
            "total_errors": total_errors,
            "total_sync_runs": total_runs,
        },
        "pathways": pathways_out,
        "by_method": list(method_totals.values()),
    }


@router.get("/stats")
def get_dashboard_stats():
    conn = get_db_connection()
    total_jobs = conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0]
    completed_jobs = conn.execute("SELECT COUNT(*) FROM jobs WHERE status = 'completed'").fetchone()[0]
    running_jobs = conn.execute("SELECT COUNT(*) FROM jobs WHERE status = 'running'").fetchone()[0]
    failed_jobs = conn.execute("SELECT COUNT(*) FROM jobs WHERE status IN ('failed', 'canceled')").fetchone()[0]
    sync_analytics = compute_sync_analytics(conn)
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
