import csv
import json
import logging
from pathlib import Path
from typing import Dict, Any, Optional

from backend.core.config import settings
from backend.core.database import get_server_connection
from backend.core.jobs.engine import JobContext
from backend.modules.smartcare.migrator_core import SmartcareOpenmrsMigrator

logger = logging.getLogger("imnid.smartcare")

def get_migrator(base_url: Optional[str] = None, username: Optional[str] = None, password: Optional[str] = None) -> SmartcareOpenmrsMigrator:
    # If not provided, fetch from database server connections
    if not base_url or not username or not password:
        conn = get_server_connection("openmrs")
        if conn:
            base_url = base_url or conn.get("base_url")
            username = username or conn.get("username")
            password = password or conn.get("secret")

    base_url = base_url or settings.OPENMRS_URL
    username = username or settings.OPENMRS_USERNAME
    password = password or settings.OPENMRS_PASSWORD

    return SmartcareOpenmrsMigrator(base_url=base_url, username=username, password=password)

def test_openmrs_connection(base_url: Optional[str] = None, username: Optional[str] = None, password: Optional[str] = None) -> Dict[str, Any]:
    migrator = get_migrator(base_url, username, password)
    return migrator.test_connection()

def validate_smartcare_csv(csv_filepath: str, limit: Optional[int] = None, config: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    migrator = get_migrator()
    return migrator.dry_run(csv_filepath, limit=limit, config=config)

def run_migration_worker(
    ctx: JobContext,
    csv_filepath: str,
    limit: Optional[int] = None,
    config: Optional[Dict[str, Any]] = None,
    base_url: Optional[str] = None,
    username: Optional[str] = None,
    password: Optional[str] = None
):
    migrator = get_migrator(base_url, username, password)
    ctx.log(f"Starting SmartCare migration worker on file: {csv_filepath}")
    
    # Count total rows
    try:
        with open(csv_filepath, "r", encoding="utf-8", errors="ignore") as f:
            total_lines = sum(1 for _ in f) - 1
            total = min(total_lines, limit) if limit else total_lines
            total = max(1, total)
    except Exception as e:
        ctx.add_error(f"Failed to read CSV file: {str(e)}")
        ctx.status = "failed"
        return

    error_report_file = settings.exports_dir / f"smartcare_errors_{ctx.checkpoint_id}.csv"
    created_count = 0
    updated_count = 0
    rejected_count = 0
    fail_count = 0
    errors_list = []

    ckpt = ctx.checkpoint
    done_rows = ckpt.get_done_keys("smartcare_rows")
    saved = ckpt.get_cursor("smartcare")
    if saved:
        # Backwards-compat: if a pre-upgrade checkpoint used monotonic last_row without smartcare_rows keys
        legacy_last = int(saved.get("last_row", 0))
        if legacy_last > 0 and not done_rows:
            done_rows = {str(r_idx) for r_idx in range(1, legacy_last + 1)}
        created_count = int(saved.get("created_count", 0))
        updated_count = int(saved.get("updated_count", 0))
        rejected_count = int(saved.get("rejected_count", 0))
        prev_errs = ckpt.load_records("smartcare_errors")
        if prev_errs:
            errors_list = [e for e in prev_errs if e.get("status") == "REJECTED_DIFFERENT_NAME"]
        if done_rows:
            ctx.log(
                f"Resuming SmartCare migration from checkpoint: {len(done_rows)}/{total} row(s) already completed "
                f"(Created: {created_count}, Updated: {updated_count}, Rejected: {rejected_count}) — retrying any previously failed rows..."
            )

    init_done = len(done_rows)
    init_pct = min(99, int((init_done / max(total, 1)) * 100)) if init_done > 0 else 0
    ctx.update_progress(
        progress=init_pct,
        total=total,
        success_count=created_count + updated_count,
        created_count=created_count,
        updated_count=updated_count,
        rejected_count=rejected_count,
        fail_count=fail_count,
        message=(
            f"Resuming migration from {init_done}/{total} records..."
            if init_done > 0
            else f"Starting migration of {total} records..."
        ),
    )

    i = 0
    with open(csv_filepath, "r", encoding="utf-8", errors="ignore") as f:
        reader = csv.DictReader(f)
        for i, row in enumerate(reader, start=1):
            if str(i) in done_rows:
                if limit and i >= limit:
                    break
                continue
            if ctx.is_canceled():
                ctx.log(f"Migration canceled by operator at row {i} (checkpoint saved for resume)")
                break

            transformed = migrator.transform_row(row, config)
            payload = transformed["payload"]
            meta = transformed["meta"]
            patient_name = meta["full_name"]
            mrn = meta["formatted_mrn"]
            row_error_entry = None
            row_succeeded = False

            # 1. Check if patient with this MRN already exists in OpenMRS
            existing_patient = migrator.find_patient_by_mrn(mrn)
            if existing_patient:
                existing_name = migrator.extract_patient_name(existing_patient)
                if migrator.is_same_patient_name(existing_name, patient_name):
                    # Same patient name -> Update existing patient
                    res = migrator.update_patient(existing_patient, payload)
                    if res.get("success"):
                        updated_count += 1
                        row_succeeded = True
                        ctx.log(f"[UPDATED] Row {i}: {patient_name} (MRN: {mrn}) matched existing patient '{existing_name}'. Demographics updated.")
                    else:
                        fail_count += 1
                        err_msg = f"Row {i} ({mrn}): Update failed: {res.get('error')}"
                        ctx.add_error(err_msg)
                        row_error_entry = {
                            "row": i,
                            "patient_id": meta["raw_patient_id"],
                            "mrn": mrn,
                            "name": patient_name,
                            "status": "FAILED_UPDATE",
                            "error": res.get("error")
                        }
                        errors_list.append(row_error_entry)
                else:
                    # Different patient name -> Reject record, do NOT overwrite, import other records
                    rejected_count += 1
                    row_succeeded = True
                    reject_msg = f"[REJECTED] Row {i}: MRN '{mrn}' already registered to '{existing_name}'. Uploaded record for '{patient_name}' differs. Skipped."
                    ctx.log(reject_msg, level="WARN")
                    with ctx._lock:
                        ctx.errors.append(reject_msg)
                    row_error_entry = {
                        "row": i,
                        "patient_id": meta["raw_patient_id"],
                        "mrn": mrn,
                        "name": patient_name,
                        "status": "REJECTED_DIFFERENT_NAME",
                        "error": f"MRN already assigned to '{existing_name}' in OpenMRS"
                    }
                    errors_list.append(row_error_entry)
            else:
                # Does not exist -> Create new patient in OpenMRS
                res = migrator.import_patient(payload)
                if res.get("success"):
                    created_count += 1
                    row_succeeded = True
                    ctx.log(f"[CREATED] Row {i}: {patient_name} (MRN: {mrn}) imported successfully.")
                else:
                    fail_count += 1
                    err_msg = f"Row {i} ({mrn}): {res.get('error')}"
                    ctx.add_error(err_msg)
                    row_error_entry = {
                        "row": i,
                        "patient_id": meta["raw_patient_id"],
                        "mrn": mrn,
                        "name": patient_name,
                        "status": "FAILED_CREATE",
                        "error": res.get("error")
                    }
                    errors_list.append(row_error_entry)

            effective_total = min(total, limit) if limit else total
            if row_succeeded:
                ckpt.mark_done("smartcare_rows", str(i))
                done_rows.add(str(i))
            if row_error_entry is not None:
                ckpt.append_records("smartcare_errors", [row_error_entry])
            completed_n = len(done_rows)
            ckpt.save_state(
                stage="smartcare_migration",
                namespace="smartcare",
                cursor={
                    "last_row": i,
                    "created_count": created_count,
                    "updated_count": updated_count,
                    "rejected_count": rejected_count,
                    "fail_count": fail_count,
                },
                items_done=completed_n,
                total=effective_total,
            )
            pct = min(99, int((completed_n / max(effective_total, 1)) * 100))
            ctx.update_progress(
                progress=pct,
                total=effective_total,
                message=f"Processing row {i}/{effective_total} - {patient_name} (Created: {created_count}, Updated: {updated_count}, Rejected: {rejected_count})",
                success_count=created_count + updated_count,
                created_count=created_count,
                updated_count=updated_count,
                rejected_count=rejected_count,
                fail_count=fail_count,
                log_update=False,
            )

            if limit and i >= limit:
                break

    # Write error report if any rejections or failures occurred
    if errors_list:
        try:
            with open(error_report_file, "w", newline="", encoding="utf-8") as ef:
                writer = csv.DictWriter(ef, fieldnames=["row", "patient_id", "mrn", "name", "status", "error"])
                writer.writeheader()
                writer.writerows(errors_list)
            ctx.set_result_file(str(error_report_file))
            ctx.log(f"Saved rejected/error audit report to {error_report_file.name}")
        except Exception as ex:
            ctx.log(f"Could not write error file: {ex}", level="WARN")

    if ctx.is_canceled():
        ctx.status = "canceled"
        ctx.message = f"Migration canceled ({len(done_rows)}/{total} completed — click Resume to continue)."
    elif fail_count > 0:
        ctx.status = "failed"
        ctx.message = (
            f"Migration finished with {fail_count} failed row(s) "
            f"(Created: {created_count}, Updated: {updated_count}, Rejected: {rejected_count} — click Resume to retry failed rows)."
        )
    else:
        ctx.log(f"Migration completed. Created: {created_count}, Updated: {updated_count}, Rejected: {rejected_count}, Failed: {fail_count}, Total Processed: {len(done_rows)}")

