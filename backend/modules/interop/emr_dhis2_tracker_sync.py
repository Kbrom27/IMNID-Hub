from __future__ import annotations

import csv
import datetime
import json
import tempfile
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

import requests

try:
    from clients.openmrs_client import ApiClient, normalize_base_url
except ImportError:
    from backend.modules.interop.clients.openmrs_client import ApiClient, normalize_base_url

try:
    from config import (
        BLANK_MARKERS,
        DETAIL_COLUMNS,
        FACILITIES,
        FACILITY_CODES,
        MATERNAL_PROGRAM,
        NEONATAL_PROGRAM,
        RESOURCES_DIR,
        canonical_visit_type_key,
        determine_program_from_visit_types,
        format_visit_type_label,
        normalize_visit_type_names,
    )
except ImportError:
    from backend.modules.interop.config import (
        BLANK_MARKERS,
        DETAIL_COLUMNS,
        FACILITIES,
        FACILITY_CODES,
        MATERNAL_PROGRAM,
        NEONATAL_PROGRAM,
        RESOURCES_DIR,
        canonical_visit_type_key,
        determine_program_from_visit_types,
        format_visit_type_label,
        normalize_visit_type_names,
    )
try:
    from export.extractors import (
        build_patient_row,
        clean_csv_cell,
        determine_program_from_visit_type,
        get_merged_patients_by_visit_types,
        get_patients_by_visit_type,
        normalize_date_filter,
        sanitize_filename,
        validate_date_range,
    )
except ImportError:
    from backend.modules.interop.export.extractors import (
        build_patient_row,
        clean_csv_cell,
        determine_program_from_visit_type,
        get_merged_patients_by_visit_types,
        get_patients_by_visit_type,
        normalize_date_filter,
        sanitize_filename,
        validate_date_range,
    )

try:
    from import_.importer import import_rows
except ImportError:
    from backend.modules.interop.import_.importer import import_rows

try:
    from transform.mapping import set_mapping_files
    from transform.pipeline import transform_rows
except ImportError:
    from backend.modules.interop.transform.mapping import set_mapping_files
    from backend.modules.interop.transform.pipeline import transform_rows

try:
    from utils import require_value_mapping_csv, require_xlsx_file
except ImportError:
    from backend.modules.interop.utils import require_value_mapping_csv, require_xlsx_file


def _save_chk(path: Path, data: Dict[str, Any], *, job_key: Optional[str] = None) -> None:
    import os
    import tempfile
    path.parent.mkdir(parents=True, exist_ok=True)
    data["updated_at"] = datetime.datetime.now().isoformat()
    fd, tmp_name = tempfile.mkstemp(prefix=".chk_", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2)
        os.chmod(tmp_name, 0o644)
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise
    if job_key:
        try:
            from backend.core.database import save_checkpoint
            save_checkpoint("interop", str(job_key), data)
        except Exception:
            pass


def create_openmrs_api(
    base_url: str,
    username: str,
    password: str,
    *,
    tls_verify=None,
) -> ApiClient:
    api = ApiClient(
        base_url=normalize_base_url(base_url),
        username=username,
        password=password,
        tls_verify=tls_verify,
    )
    try:
        api.session_ok = api.login_session()
    except Exception:
        api.session_ok = False
        api.get_json(f"{api.base_url}/session")
    return api


def fetch_openmrs_export_rows(
    api: ApiClient,
    visit_types: Sequence[Dict[str, Any]],
    visit_type_name: Any,
    start_date: Optional[str],
    end_date: Optional[str],
    org_unit_code: str,
    log_callback: Optional[Callable[[str], None]] = None,
    progress_callback: Optional[Callable[[int, int, str], None]] = None,
    cancel_event=None,
    visit_type_names: Optional[Sequence[str]] = None,
) -> Tuple[List[str], List[Dict[str, str]]]:
    from concurrent.futures import ThreadPoolExecutor, as_completed

    requested_names = normalize_visit_type_names(
        visit_type_name=visit_type_name,
        visit_type_names=visit_type_names,
    )
    if not requested_names:
        raise RuntimeError("At least one visit type must be selected.")

    visit_type_by_low = {
        str(vt.get("name") or vt.get("display") or "").strip().lower(): vt
        for vt in visit_types
        if isinstance(vt, dict)
    }
    selected_visits: List[Dict[str, Any]] = []
    missing_names: List[str] = []
    for req_name in requested_names:
        matched = visit_type_by_low.get(req_name.strip().lower())
        if matched:
            selected_visits.append(matched)
        else:
            missing_names.append(req_name)
    if missing_names:
        raise RuntimeError(
            f"Visit type(s) {', '.join(repr(n) for n in missing_names)} were not found on the current server."
        )

    visit_label = format_visit_type_label(visit_type_names=requested_names)
    if log_callback:
        log_callback(f"Loading visits for '{visit_label}'...")

    all_visits: List[Dict[str, Any]] = []
    seen_visit_uuids = set()
    for sv in selected_visits:
        sv_uuid = str(sv.get("uuid") or "").strip()
        sv_visits = api.get_visits(
            visit_start_date=start_date,
            visit_end_date=end_date,
            visit_type_uuid=sv_uuid,
        )
        for v in sv_visits or []:
            if not isinstance(v, dict):
                continue
            v_uuid = str(v.get("uuid") or "").strip()
            if v_uuid:
                if v_uuid in seen_visit_uuids:
                    continue
                seen_visit_uuids.add(v_uuid)
            all_visits.append(v)

    selected_uuids = [str(sv.get("uuid") or "").strip() for sv in selected_visits]
    merged_patients, matched_visit_count = get_merged_patients_by_visit_types(
        visits=all_visits,
        visit_type_uuids=selected_uuids,
        visit_start_date=start_date,
        visit_end_date=end_date,
    )
    if not merged_patients:
        headers = [clean_csv_cell(column) for column in DETAIL_COLUMNS]
        return headers, []

    multi_visit_patients = sum(1 for p in merged_patients if int(p.get("visit_count") or 0) > 1)
    if log_callback:
        if len(requested_names) > 1 or multi_visit_patients > 0:
            log_callback(
                f"Matched {len(merged_patients)} unique patient(s) across {matched_visit_count} visit(s) "
                f"for [{visit_label}] ({multi_visit_patients} multi-visit patient(s) merged without duplication). "
                f"Fetching full patient details..."
            )
        else:
            log_callback(f"Matched {len(merged_patients)} bounded visit(s). Fetching full patient details...")

    program_value = determine_program_from_visit_types(visit_type_names=requested_names)
    all_obs_columns: List[str] = []
    seen_obs_columns = set()
    buffered_rows: List[Tuple[List[str], Dict[str, str]]] = []

    try:
        from backend.core.jobs.resume import get_active_checkpoint, make_stream_key
        ckpt = get_active_checkpoint()
    except Exception:
        ckpt = None
        make_stream_key = None  # type: ignore

    vt_canon = canonical_visit_type_key(visit_type_names=requested_names)
    ns = (
        f"bahmni_sync_exp_{make_stream_key(org_unit_code, program_value, vt_canon, start_date, end_date)}"
        if (ckpt and make_stream_key)
        else ""
    )
    done_uuids = set()
    if ckpt:
        done_uuids = ckpt.get_done_keys(ns)
        for rec in ckpt.load_records(ns):
            if isinstance(rec, dict) and rec.get("fixed_row"):
                fixed_r = rec["fixed_row"]
                obs_v = rec.get("obs_values") or {}
                for column in obs_v:
                    if column not in seen_obs_columns:
                        seen_obs_columns.add(column)
                        all_obs_columns.append(column)
                buffered_rows.append((fixed_r, obs_v))
        if done_uuids and log_callback:
            log_callback(
                f"Resuming Bahmni extraction from checkpoint: {len(done_uuids)}/{len(merged_patients)} patient(s) already extracted."
            )

    concurrency = min(8, max(1, len(merged_patients)))
    executor = ThreadPoolExecutor(max_workers=concurrency)
    cancelled = False
    failed_patients: List[Tuple[str, str]] = []
    filtered_out = 0
    try:
        futures = {}
        for item in merged_patients:
            patient_uuid = item["patient_uuid"]
            display = item["display"]
            visit_date = item["visit_date"]
            visit_end = item["stop_date"] or end_date
            ckpt_item_key = f"{patient_uuid}|{visit_date}"
            if ckpt and (ckpt_item_key in done_uuids or str(patient_uuid) in done_uuids):
                continue
            fut = executor.submit(
                build_patient_row,
                api,
                patient_uuid,
                display,
                org_unit_code,
                program_value,
                visit_date,
                visit_end,
                visit_windows=item["visit_windows"],
                visit_uuids=item["visit_uuids"],
            )
            futures[fut] = (patient_uuid, display, ckpt_item_key)
        total_p = len(merged_patients)
        completed = len(done_uuids)
        if progress_callback:
            progress_callback(completed, total_p, f"Extracting {completed}/{total_p} patients from EMR...")
        for future in as_completed(futures):
            if cancel_event is not None and cancel_event.is_set():
                cancelled = True
                try:
                    from core.context import PipelineCancelledError
                except ImportError:
                    from backend.modules.interop.core.context import PipelineCancelledError
                raise PipelineCancelledError("Bahmni extraction cancelled by operator.")
            p_uuid, _disp, ckpt_item_key = futures[future]
            completed += 1
            try:
                fixed_row, obs_values = future.result()
            except Exception as exc:
                is_fatal = isinstance(exc, requests.exceptions.SSLError) or (
                    isinstance(exc, requests.HTTPError)
                    and exc.response is not None
                    and exc.response.status_code in (401, 403)
                )
                if is_fatal:
                    cancelled = True
                    raise
                failed_patients.append((p_uuid, f"{type(exc).__name__}: {exc}"))
                if log_callback:
                    log_callback(f"Warning: skipped patient {p_uuid} due to extraction error: {exc}")
                continue
            if fixed_row:
                for column in obs_values:
                    if column not in seen_obs_columns:
                        seen_obs_columns.add(column)
                        all_obs_columns.append(column)
                buffered_rows.append((fixed_row, obs_values))
                if ckpt:
                    ckpt.append_records(ns, [{"fixed_row": fixed_row, "obs_values": obs_values}])
            else:
                filtered_out += 1
            if ckpt:
                ckpt.mark_done(ns, ckpt_item_key)
                done_now = ckpt.done_count(ns)
                if done_now % 10 == 0 or done_now >= total_p:
                    ckpt.save_state(
                        stage="bahmni_sync_export",
                        namespace=ns,
                        items_done=done_now,
                        total=total_p,
                    )
            if progress_callback:
                progress_callback(
                    completed,
                    total_p,
                    f"Extracting patient {completed}/{total_p} ({len(buffered_rows)} eligible)...",
                )
            if log_callback and (completed % 10 == 0 or completed == total_p):
                log_callback(f"Fetched details for {completed}/{total_p} patients ({len(buffered_rows)} eligible)...")
    finally:
        executor.shutdown(wait=not cancelled, cancel_futures=cancelled)
        if ckpt:
            ckpt.save_state(
                stage="bahmni_sync_export",
                namespace=ns,
                items_done=ckpt.done_count(ns),
                total=len(merged_patients),
            )

    if log_callback and merged_patients:
        log_callback(
            f"Bahmni extraction summary: {len(buffered_rows)} exported, "
            f"{filtered_out} filtered (eligibility/required form), "
            f"{len(failed_patients)} failed (from {len(merged_patients)} patient(s))."
        )
    if merged_patients and len(buffered_rows) == 0 and failed_patients:
        sample_uuid, sample_err = failed_patients[0]
        raise RuntimeError(
            f"All {len(failed_patients)} attempted Bahmni patient extraction(s) failed "
            f"(first failure on {sample_uuid}: {sample_err})."
        )

    headers = [clean_csv_cell(column) for column in DETAIL_COLUMNS + all_obs_columns]
    rows: List[Dict[str, str]] = []
    for fixed_row, obs_values in buffered_rows:
        row_values = [clean_csv_cell(value) for value in fixed_row]
        for column in all_obs_columns:
            raw_v = obs_values.get(column, "")
            if column.startswith("_") and column.endswith("_json"):
                row_values.append(str(raw_v or "").replace("\r", " ").replace("\n", " "))
            else:
                row_values.append(clean_csv_cell(raw_v))
        rows.append(dict(zip(headers, row_values)))

    return headers, rows


def write_temporary_export_csv(
    path: Path,
    headers: Sequence[str],
    rows: Sequence[Dict[str, str]],
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(headers), quoting=csv.QUOTE_ALL, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def pick_bahmni_system_mapping_files(
    program_value: str,
    resources_dir: Optional[Path] = None,
) -> Tuple[Path, Path, Path]:
    """Return the built-in IMNID Bahmni System Mapping files from ``Resources/Bahmni``."""
    res = resources_dir or RESOURCES_DIR
    bahmni_dir = res / "Bahmni"
    is_maternal = (
        program_value == MATERNAL_PROGRAM
        or "maternal" in str(program_value).lower()
        or "mid" in str(program_value).lower()
    )
    if is_maternal:
        mapping_path = bahmni_dir / "EMR-DHIS2 Tracker Bahmni Maternal Mapping.xlsx"
        dict_path = bahmni_dir / "MID System Dictionary.xlsx"
        value_path = bahmni_dir / "EMR-DHIS2 Tracker Bahmni Maternal Value Mappings.csv"
    else:
        mapping_path = bahmni_dir / "EMR-DHIS2 Tracker Bahmni Neonatal Mapping.xlsx"
        dict_path = bahmni_dir / "NCF System Dictionary.xlsx"
        value_path = bahmni_dir / "EMR-DHIS2 Tracker Bahmni Neonatal Value Mappings.csv"

    for p in (mapping_path, dict_path, value_path):
        if not p.is_file():
            raise RuntimeError(f"Required Bahmni system mapping file not found: {p}")

    return mapping_path, dict_path, value_path


def pick_bahmni_mapping_files(
    program_value: str,
    custom_mapping: Optional[Path] = None,
    custom_dict: Optional[Path] = None,
    custom_value: Optional[Path] = None,
    resources_dir: Optional[Path] = None,
    use_system_mapping: bool = False,
) -> Tuple[Path, Path, Path]:
    if use_system_mapping:
        return pick_bahmni_system_mapping_files(program_value, resources_dir=resources_dir)

    res = resources_dir or RESOURCES_DIR
    is_maternal = (
        program_value == MATERNAL_PROGRAM
        or "maternal" in str(program_value).lower()
        or "mid" in str(program_value).lower()
    )
    if custom_mapping and Path(custom_mapping).is_file():
        mapping_path = Path(custom_mapping)
    else:
        if is_maternal:
            mapping_path = res / "EMR-DHIS2 Tracker Maternal Mapping.xlsx"
            if not mapping_path.is_file():
                mapping_path = res / "EMR-DHIS2 Tracker MID Mapping.xlsx"
        else:
            mapping_path = res / "EMR-DHIS2 Tracker Neonatal Mapping.xlsx"
            if not mapping_path.is_file():
                mapping_path = res / "EMR-DHIS2 Tracker NID Mapping.xlsx"

    if custom_dict and Path(custom_dict).is_file():
        dict_path = Path(custom_dict)
    else:
        if is_maternal:
            dict_path = res / "MID data disctionary.xlsx"
        else:
            dict_path = res / "NCF data disctionary.xlsx"

    if custom_value and Path(custom_value).is_file():
        value_path = Path(custom_value)
    else:
        if is_maternal:
            value_path = res / "EMR-DHIS2 Tracker Maternal Value Mappings.csv"
            if not value_path.is_file() or value_path.stat().st_size < 200:
                mid_val = res / "Axum Value Mapping" / "MID" / "EMR-DHIS2 Tracker Maternal Value Mappings.csv"
                if mid_val.is_file() and mid_val.stat().st_size > 200:
                    value_path = mid_val
                elif (res / "EMR-DHIS2 Tracker Value Mappings_Tula.csv").is_file():
                    value_path = res / "EMR-DHIS2 Tracker Value Mappings_Tula.csv"
                elif (res / "EMR-DHIS2 Tracker Value Mappings.csv").is_file():
                    value_path = res / "EMR-DHIS2 Tracker Value Mappings.csv"
        else:
            value_path = res / "EMR-DHIS2 Tracker Neonatal Value Mappings.csv"
            if not value_path.is_file() or value_path.stat().st_size < 200:
                ncf_val = res / "Axum Value Mapping" / "NCF" / "EMR-DHIS2 Tracker Neonatal Value Mappings.csv"
                if ncf_val.is_file() and ncf_val.stat().st_size > 200:
                    value_path = ncf_val
                elif (res / "EMR-DHIS2 Tracker Value Mappings_ax_old.csv").is_file():
                    value_path = res / "EMR-DHIS2 Tracker Value Mappings_ax_old.csv"
                elif (res / "EMR-DHIS2 Tracker Value Mappings.csv").is_file():
                    value_path = res / "EMR-DHIS2 Tracker Value Mappings.csv"

    for p in (mapping_path, dict_path, value_path):
        if not p.is_file():
            raise RuntimeError(f"Required mapping file not found: {p}")

    return mapping_path, dict_path, value_path


def run_bahmni_sync(
    emr_base_url: str,
    emr_username: str,
    emr_password: str,
    facility_name: str,
    facility_code: str,
    visit_type_name: Any,
    start_date: str,
    end_date: str,
    dhis2_url: str,
    dhis2_username: str,
    dhis2_password: str,
    mapping_path: Optional[Path] = None,
    dict_path: Optional[Path] = None,
    value_mapping_path: Optional[Path] = None,
    use_system_mapping: bool = False,
    output_dir: Optional[Path] = None,
    checkpoint_file: Optional[Path] = None,
    dry_run: bool = False,
    log_callback: Optional[Callable[[str], None]] = None,
    progress_callback: Optional[Callable[..., None]] = None,
    *,
    visit_type_names: Optional[Sequence[str]] = None,
    job_id: Optional[str] = None,
    cancel_event=None,
    use_tracker_api: bool = True,
    batch_size: int = 50,
    atomic_mode: str = "OBJECT",
    emr_tls_verify=None,
    dhis2_tls_verify=None,
) -> Dict[str, Any]:
    start_time = time.time()
    try:
        from backend.core.config import settings
        default_export_base = Path("/data/exports") if Path("/data/exports").exists() else settings.exports_dir
    except Exception:
        default_export_base = Path("/data/exports") if Path("/data/exports").exists() else Path("exports").resolve()
    work_dir = Path(output_dir) if output_dir else (default_export_base / f"job_bahmni_{int(time.time() * 1000)}")
    work_dir.mkdir(parents=True, exist_ok=True)

    norm_start = normalize_date_filter(start_date)
    norm_end = normalize_date_filter(end_date)
    validate_date_range(norm_start, norm_end)

    if not facility_name.strip() and not facility_code.strip():
        raise ValueError("Facility name or code is required.")
    resolved_fac_code = facility_code.strip() or FACILITY_CODES.get(facility_name.strip(), facility_name.strip())

    selected_visit_types = normalize_visit_type_names(
        visit_type_name=visit_type_name,
        visit_type_names=visit_type_names,
    )
    if not selected_visit_types:
        raise ValueError("At least one visit type is required.")
    visit_type_label = format_visit_type_label(visit_type_names=selected_visit_types)

    program_value = determine_program_from_visit_types(visit_type_names=selected_visit_types)
    if not program_value:
        raise ValueError(f"Cannot determine DHIS2 program from visit type '{visit_type_label}'.")

    try:
        from core.context import build_pipeline_context
    except ImportError:
        from backend.modules.interop.core.context import build_pipeline_context

    pipeline_ctx = build_pipeline_context(
        system="bahmni",
        program_value=program_value,
        custom_mapping=None if use_system_mapping else mapping_path,
        custom_dict=None if use_system_mapping else dict_path,
        custom_value=None if use_system_mapping else value_mapping_path,
        use_system_mapping=use_system_mapping,
        use_tracker_api=use_tracker_api,
        batch_size=batch_size,
        atomic_mode=atomic_mode,
        tls_verify=True if dhis2_tls_verify is None else dhis2_tls_verify,
        dry_run=dry_run,
        job_id=job_id,
        cancel_event=cancel_event,
    )
    resolved_map = pipeline_ctx.mapping_path
    resolved_dict = pipeline_ctx.dictionary_path
    resolved_val = pipeline_ctx.value_mapping_path
    if log_callback:
        mode_lbl = "System Mapping (Resources/Bahmni)" if use_system_mapping else "Custom / Uploaded Mapping"
        log_callback(f"Mapping mode: {mode_lbl} [PipelineContext {pipeline_ctx.job_id}]")
        log_callback(f"  Mapping: {resolved_map.name} | Dictionary: {resolved_dict.name} | Values: {resolved_val.name if resolved_val else 'default'}")

    if progress_callback:
        progress_callback(5, 100, f"Step 1/3: Connecting to Bahmni EMR and loading '{visit_type_label}' visits...")
    if log_callback:
        log_callback(f"Connecting to EMR at {emr_base_url}...")
    api = create_openmrs_api(emr_base_url, emr_username, emr_password, tls_verify=emr_tls_verify)
    visit_types = api.get_visit_types()

    def _on_extract_progress(done: int, total: int, msg: str) -> None:
        if progress_callback:
            pct = 8 + int(round((done / max(total, 1)) * 32))
            progress_callback(min(pct, 40), total, f"Step 1/3: {msg}")

    headers, export_rows = fetch_openmrs_export_rows(
        api=api,
        visit_types=visit_types,
        visit_type_name=visit_type_label,
        visit_type_names=selected_visit_types,
        start_date=norm_start,
        end_date=norm_end,
        org_unit_code=resolved_fac_code,
        log_callback=log_callback,
        progress_callback=_on_extract_progress,
        cancel_event=cancel_event,
    )

    export_path = work_dir / "openmrs_export.csv"
    write_temporary_export_csv(export_path, headers, export_rows)
    if log_callback:
        log_callback(f"Saved EMR export with {len(export_rows)} patient rows to {export_path}")
    if progress_callback:
        progress_callback(42, len(export_rows), f"Step 2/3: Transforming {len(export_rows)} patient(s) to DHIS2 schema...")

    def _on_transform_progress(done: int, total: int, msg: str) -> None:
        if progress_callback:
            pct = 42 + int(round((done / max(total, 1)) * 13))
            progress_callback(min(pct, 55), total, f"Step 2/3: {msg}")

    transformed_path = work_dir / "dhis2_tracker_import.csv"
    row_count, transform_counts, missing = transform_rows(
        export_path,
        transformed_path,
        progress_callback=_on_transform_progress,
        pipeline_ctx=pipeline_ctx,
    )
    if log_callback:
        log_callback(f"Transformed {row_count} rows. Missing fields: {missing}")

    counts: Dict[str, Any] = {
        "processed": 0,
        "created_entities": 0,
        "updated_entities": 0,
        "created_enrollments": 0,
        "upserted_events": 0,
        "unsynced_values": 0,
        "row_errors": 0,
        "skipped": 0,
        "log_file": str(work_dir / "dhis2_import_value_issues.csv"),
    }

    _inferred_target = (
        "dhis2_offline"
        if any(tok in str(dhis2_url or "").lower() for tok in ("localhost", "127.0.0.1", "host.docker.internal"))
        else "dhis2_online"
    )
    checkpoint_data = {
        "job_id": pipeline_ctx.job_id,
        "status": "in_progress",
        "system": "Bahmni (OpenMRS 2.x)",
        "system_key": "bahmni",
        "use_system_mapping": bool(use_system_mapping),
        "mapping_path": str(resolved_map),
        "dict_path": str(resolved_dict),
        "value_mapping_path": str(resolved_val) if resolved_val else "",
        "dhis2_url": dhis2_url,
        "dhis2_target": _inferred_target,
        "facility_name": facility_name,
        "facility_code": resolved_fac_code,
        "program": program_value,
        "visit_type": visit_type_label,
        "visit_type_names": selected_visit_types,
        "start_date": norm_start,
        "end_date": norm_end,
        "patients_extracted": len(export_rows),
        "transformed_rows": row_count,
        "dhis2_import_stats": counts,
        "artifacts": {
            "work_dir": str(work_dir),
            "export_csv": str(export_path),
            "transformed_csv": str(transformed_path),
            "import_log_csv": counts.get("log_file", ""),
        },
        "updated_at": datetime.datetime.now().isoformat(),
        "can_resume": True,
    }
    if checkpoint_file and not dry_run:
        try:
            _save_chk(checkpoint_file, checkpoint_data, job_key=pipeline_ctx.job_id)
        except Exception:
            pass

    if progress_callback:
        progress_callback(56, max(row_count, 1), f"Step 3/3: {'[DRY RUN] ' if dry_run else ''}Importing {row_count} patient(s) to DHIS2...")
    if log_callback:
        log_callback(f"{'[DRY RUN] ' if dry_run else ''}Importing {row_count} rows to DHIS2 at {dhis2_url}...")

    def _on_import_progress(done, total, msg, succ=0, errs=0) -> None:
        if progress_callback:
            pct = 56 + int(round((float(done) / max(float(total), 1.0)) * 43))
            progress_callback(min(pct, 99), int(total), f"Step 3/3: {msg}", succ, errs)

    counts = import_rows(
        base_url=dhis2_url,
        username=dhis2_username,
        password=dhis2_password,
        input_path=transformed_path,
        log_path=Path(counts["log_file"]),
        dry_run=dry_run,
        log_callback=log_callback,
        progress_callback=_on_import_progress,
        pipeline_ctx=pipeline_ctx,
        checkpoint_file=None if dry_run else checkpoint_file,
        checkpoint_key=pipeline_ctx.job_id,
        cancel_event=cancel_event,
    )

    elapsed = round(time.time() - start_time, 2)
    checkpoint_data = {
        "job_id": pipeline_ctx.job_id,
        "status": "completed" if counts.get("row_errors", 0) == 0 else "completed_with_errors",
        "system": "Bahmni (OpenMRS 2.x)",
        "system_key": "bahmni",
        "use_system_mapping": bool(use_system_mapping),
        "mapping_path": str(resolved_map),
        "dict_path": str(resolved_dict),
        "value_mapping_path": str(resolved_val) if resolved_val else "",
        "dhis2_url": dhis2_url,
        "dhis2_target": _inferred_target,
        "facility_name": facility_name,
        "facility_code": resolved_fac_code,
        "program": program_value,
        "visit_type": visit_type_label,
        "visit_type_names": selected_visit_types,
        "start_date": norm_start,
        "end_date": norm_end,
        "patients_extracted": len(export_rows),
        "transformed_rows": row_count,
        "dhis2_import_stats": counts,
        "cursor": {
            "last_row_index": row_count,
            "total_rows": row_count,
            "processed_keys": counts.get("cursor_processed_keys", []),
            "failed_keys": counts.get("cursor_failed_keys", []),
        },
        "artifacts": {
            "work_dir": str(work_dir),
            "export_csv": str(export_path),
            "transformed_csv": str(transformed_path),
            "import_log_csv": counts.get("log_file", ""),
        },
        "updated_at": datetime.datetime.now().isoformat(),
        "can_resume": counts.get("row_errors", 0) > 0,
    }

    if checkpoint_file and not dry_run:
        try:
            _save_chk(checkpoint_file, checkpoint_data, job_key=pipeline_ctx.job_id)
        except Exception as e:
            if log_callback:
                log_callback(f"Warning saving checkpoint: {e}")

    return {
        "job_id": pipeline_ctx.job_id,
        "status": checkpoint_data["status"],
        "execution_time_seconds": elapsed,
        "patients_extracted": len(export_rows),
        "transformed_rows": row_count,
        "transform_counts": transform_counts,
        "missing_fields": missing,
        "dhis2_import_stats": counts,
        "checkpoint": checkpoint_data,
        "dry_run": dry_run,
        "export_csv": str(export_path),
        "transformed_csv": str(transformed_path),
        "import_log_csv": counts.get("log_file", ""),
    }
