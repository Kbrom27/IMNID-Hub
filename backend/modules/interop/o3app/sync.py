from __future__ import annotations

import csv
import datetime
import json
import tempfile
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple
import sys

_interop_dir = str(Path(__file__).resolve().parent.parent)
if _interop_dir not in sys.path:
    sys.path.insert(0, _interop_dir)

try:
    from backend.modules.interop.clients.fhir_client import FhirR4Client
    from backend.modules.interop.clients.openmrs_client import ApiClient, normalize_base_url
    from backend.modules.interop.core.context import build_pipeline_context
    from backend.modules.interop.import_.importer import import_rows
    from backend.modules.interop.transform.pipeline import transform_rows
except ImportError:
    from clients.fhir_client import FhirR4Client
    from clients.openmrs_client import ApiClient, normalize_base_url
    from core.context import build_pipeline_context
    from import_.importer import import_rows
    from transform.pipeline import transform_rows

try:
    from o3app.config import (
        FACILITIES,
        FACILITY_CODES,
        MATERNAL_PROGRAM,
        NEONATAL_PROGRAM,
        O3_METADATA_PATH,
        O3_SCHEMA_ROOT,
        RESOURCES_DIR,
        normalize_program_value,
    )
except ImportError:
    from backend.modules.interop.o3app.config import (
        FACILITIES,
        FACILITY_CODES,
        MATERNAL_PROGRAM,
        NEONATAL_PROGRAM,
        O3_METADATA_PATH,
        O3_SCHEMA_ROOT,
        RESOURCES_DIR,
        normalize_program_value,
    )

try:
    from o3app.export.extractors import sanitize_filename
    from o3app.extract import (
        determine_program_from_visit_type,
        get_patients_by_visit_type,
        normalize_date_filter,
        validate_date_range,
        write_o3_patients_csv,
    )
    from o3app.mappings import DEFAULT_MATERNAL_DICTIONARY, DEFAULT_NEONATAL_DICTIONARY
    from o3app.schemas import FormRegistry, load_default_forms
    from o3app.utils import read_xlsx_rows
except ImportError:
    from backend.modules.interop.o3app.export.extractors import sanitize_filename
    from backend.modules.interop.o3app.extract import (
        determine_program_from_visit_type,
        get_patients_by_visit_type,
        normalize_date_filter,
        validate_date_range,
        write_o3_patients_csv,
    )
    from backend.modules.interop.o3app.mappings import DEFAULT_MATERNAL_DICTIONARY, DEFAULT_NEONATAL_DICTIONARY
    from backend.modules.interop.o3app.schemas import FormRegistry, load_default_forms
    from backend.modules.interop.o3app.utils import read_xlsx_rows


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


def create_o3_api(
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


def load_form_registry(schema_root: Optional[Path] = None, log_callback: Optional[Callable[[str], None]] = None) -> FormRegistry:
    root = schema_root or O3_SCHEMA_ROOT
    if not root.is_dir():
        if log_callback:
            log_callback(
                f"Warning: O3 form schemas folder not found at {root}; "
                "obs columns will use backend concept names instead of form labels."
            )
        return FormRegistry([])
    registry = load_default_forms(root)
    if log_callback:
        log_callback(f"Loaded {len(registry.forms)} form schemas from {root}.")
    return registry


def pick_o3_mapping_files(
    program_value: str,
    custom_mapping: Optional[Path] = None,
    custom_dict: Optional[Path] = None,
    custom_value: Optional[Path] = None,
    mapping_dir: Optional[Path] = None,
) -> Tuple[Path, Path, Path]:
    o3_dir = mapping_dir or (RESOURCES_DIR / "O3")
    metadata_json = O3_METADATA_PATH if O3_METADATA_PATH.is_file() else (RESOURCES_DIR.parent / "Metadata" / "metadata.json")

    if custom_mapping and Path(custom_mapping).is_file():
        mapping_path = Path(custom_mapping)
    else:
        if program_value == MATERNAL_PROGRAM:
            mapping_path = o3_dir / "EMR-DHIS2 Tracker O3 Maternal Mapping.xlsx"
        else:
            mapping_path = o3_dir / "EMR-DHIS2 Tracker O3 Neonatal Mapping.xlsx"

    if custom_dict and Path(custom_dict).is_file():
        dictionary_path = Path(custom_dict)
    else:
        if program_value == MATERNAL_PROGRAM:
            dictionary_path = metadata_json if metadata_json.is_file() else DEFAULT_MATERNAL_DICTIONARY
            if not dictionary_path.is_file():
                dictionary_path = RESOURCES_DIR / "MID data disctionary.xlsx"
        else:
            dictionary_path = metadata_json if metadata_json.is_file() else DEFAULT_NEONATAL_DICTIONARY
            if not dictionary_path.is_file():
                dictionary_path = RESOURCES_DIR / "NCF data disctionary.xlsx"

    if custom_value and Path(custom_value).is_file():
        value_path = Path(custom_value)
    else:
        value_path = o3_dir / "EMR-DHIS2 Tracker O3 Value Mappings.csv"

    for path in (mapping_path, dictionary_path, value_path):
        if not path.is_file():
            raise RuntimeError(f"Required file not found: {path}")

    return mapping_path, dictionary_path, value_path


def run_o3_export(
    api: ApiClient,
    visit_types: Sequence[Dict[str, Any]],
    visit_type_name: str,
    facility_name: str,
    facility_code: str,
    start_date: str,
    end_date: str,
    output_path: Path,
    schema_root: Optional[Path] = None,
    log_callback: Optional[Callable[[str], None]] = None,
    progress_callback: Optional[Callable[..., None]] = None,
    *,
    extraction_mode: str = "auto",
    fhir_client: Optional[FhirR4Client] = None,
    cancel_event=None,
) -> Tuple[Path, str, int]:
    norm_start = normalize_date_filter(start_date)
    norm_end = normalize_date_filter(end_date)
    validate_date_range(norm_start, norm_end)

    resolved_code = facility_code.strip() or FACILITY_CODES.get(facility_name.strip(), facility_name.strip())
    if not resolved_code:
        raise ValueError("Please provide a valid facility name or code.")

    target_vt_low = str(visit_type_name or "").strip().lower()
    selected_visit = next(
        (
            vt
            for vt in visit_types
            if str(vt.get("name") or vt.get("display") or "").strip().lower() == target_vt_low
        ),
        None,
    )
    if not selected_visit:
        raise RuntimeError(f"Visit type '{visit_type_name}' was not found on the server.")

    program_value = determine_program_from_visit_type(visit_type_name) or "Unknown"

    output_path.parent.mkdir(parents=True, exist_ok=True)
    registry = load_form_registry(schema_root=schema_root, log_callback=log_callback)

    mode = (extraction_mode or "auto").strip().lower()
    active_fhir = fhir_client
    if active_fhir is None and mode in ("auto", "fhir"):
        candidate_fhir = FhirR4Client(
            base_url=api.base_url,
            username=api.username,
            password=api.password,
            tls_verify=api.session.verify,
        )
        reachable, res_types = candidate_fhir.probe_capability()
        if reachable:
            active_fhir = candidate_fhir
            if log_callback:
                log_callback(
                    f"FHIR R4 endpoint active ({len(res_types)} resource types); extracting with mode='{mode}'."
                )
        elif mode == "fhir":
            active_fhir = candidate_fhir

    visits = api.get_visits(
        visit_start_date=norm_start,
        visit_end_date=norm_end,
        visit_type_uuid=selected_visit["uuid"],
    )
    patients = get_patients_by_visit_type(
        visits=visits,
        visit_type_uuid=selected_visit["uuid"],
        visit_start_date=norm_start,
        visit_end_date=norm_end,
        visit_type_name=visit_type_name,
    )
    if not patients:
        write_o3_patients_csv(
            api=api,
            registry=registry,
            patients=[],
            output_filename=output_path,
            org_unit_code=resolved_code,
            program_value=program_value,
            fetch_concurrency=1,
        )
        return output_path, program_value, 0

    if log_callback:
        log_callback(f"Matched {len(patients)} bounded visit(s) for '{visit_type_name}'.")

    count = write_o3_patients_csv(
        api=api,
        registry=registry,
        patients=patients,
        output_filename=output_path,
        org_unit_code=resolved_code,
        program_value=program_value,
        fetch_concurrency=4,
        progress_callback=progress_callback,
        fhir_client=active_fhir,
        extraction_mode=mode,
        cancel_event=cancel_event,
        log_callback=log_callback,
    )
    return output_path, program_value, count


def run_o3_transform(
    input_path: Path,
    output_path: Optional[Path] = None,
    custom_mapping: Optional[Path] = None,
    custom_dict: Optional[Path] = None,
    custom_value: Optional[Path] = None,
    log_callback: Optional[Callable[[str], None]] = None,
    progress_callback: Optional[Callable[..., None]] = None,
    *,
    job_id: Optional[str] = None,
    cancel_event=None,
) -> Tuple[Path, int, Dict[str, int], Dict[str, List[str]]]:
    with input_path.open("r", newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames is None or "program" not in reader.fieldnames:
            raise RuntimeError("The O3 export does not contain a 'program' column.")
        row = next(reader, None)
        if row is None:
            raise RuntimeError("The O3 export has no data rows.")
        program_value = normalize_program_value(row.get("program", ""))

    pipeline_ctx = build_pipeline_context(
        system="o3",
        program_value=program_value,
        custom_mapping=custom_mapping,
        custom_dict=custom_dict,
        custom_value=custom_value,
        job_id=job_id,
        cancel_event=cancel_event,
    )

    out_path = output_path or input_path.with_name("dhis2_tracker_import.csv")
    out_path.parent.mkdir(parents=True, exist_ok=True)

    row_count, counts, missing = transform_rows(
        input_path,
        out_path,
        progress_callback=progress_callback,
        pipeline_ctx=pipeline_ctx,
        log_callback=log_callback,
    )

    if log_callback:
        log_callback(f"Transformed {row_count} row(s) via unified PipelineContext ({pipeline_ctx.job_id}) to {out_path.name}")
        for prog, fields in missing.items():
            if fields:
                log_callback(f"  {prog}: {len(fields)} mapped field(s) could not be matched.")

    return out_path, row_count, counts, missing


def run_o3_import(
    dhis2_url: str,
    dhis2_username: str,
    dhis2_password: str,
    input_path: Path,
    log_path: Optional[Path] = None,
    log_callback: Optional[Callable[[str], None]] = None,
    dry_run: bool = False,
    progress_callback: Optional[Callable[..., None]] = None,
    *,
    pipeline_ctx=None,
    use_tracker_api: bool = True,
    batch_size: int = 50,
    atomic_mode: str = "OBJECT",
    tls_verify=None,
    checkpoint_file: Optional[Path] = None,
    checkpoint_key: Optional[str] = None,
    cancel_event=None,
) -> Dict[str, Any]:
    resolved_log = log_path or (input_path.parent / "dhis2_import_value_issues.csv")
    if pipeline_ctx is None:
        with input_path.open("r", newline="", encoding="utf-8-sig") as fh:
            reader = csv.DictReader(fh)
            if not reader.fieldnames or "program" not in reader.fieldnames:
                raise RuntimeError(f"Transformed CSV '{input_path.name}' is missing required 'program' column.")
            first = next(reader, None)
            if first is None:
                raise RuntimeError(f"Transformed CSV '{input_path.name}' contains no data rows to import.")
            prog_val = normalize_program_value(first.get("program", ""))
            if not prog_val:
                raise RuntimeError(f"Transformed CSV '{input_path.name}' has an unrecognized or blank 'program' value.")
        pipeline_ctx = build_pipeline_context(
            system="o3",
            program_value=prog_val,
            use_tracker_api=use_tracker_api,
            batch_size=batch_size,
            atomic_mode=atomic_mode,
            tls_verify=True if tls_verify is None else tls_verify,
            dry_run=dry_run,
            cancel_event=cancel_event,
        )
    if log_callback:
        log_callback(f"{'[DRY RUN] ' if dry_run else ''}Importing {input_path.name} to DHIS2...")
    counts = import_rows(
        base_url=dhis2_url,
        username=dhis2_username,
        password=dhis2_password,
        input_path=input_path,
        log_path=resolved_log,
        dry_run=dry_run,
        log_callback=log_callback,
        progress_callback=progress_callback,
        pipeline_ctx=pipeline_ctx,
        use_tracker_api=use_tracker_api,
        batch_size=batch_size,
        atomic_mode=atomic_mode,
        tls_verify=tls_verify,
        checkpoint_file=checkpoint_file,
        checkpoint_key=checkpoint_key,
        cancel_event=cancel_event,
    )
    if log_callback:
        log_callback(f"{'[DRY RUN] ' if dry_run else ''}Import complete: {counts.get('processed', 0)} processed, errors: {counts.get('row_errors', 0)}")
    return counts


def run_o3_sync(
    emr_base_url: str,
    emr_username: str,
    emr_password: str,
    facility_name: str,
    facility_code: str,
    visit_type_name: str,
    start_date: str,
    end_date: str,
    dhis2_url: str,
    dhis2_username: str,
    dhis2_password: str,
    custom_mapping: Optional[Path] = None,
    custom_dict: Optional[Path] = None,
    custom_value: Optional[Path] = None,
    output_dir: Optional[Path] = None,
    checkpoint_file: Optional[Path] = None,
    dry_run: bool = False,
    log_callback: Optional[Callable[[str], None]] = None,
    progress_callback: Optional[Callable[..., None]] = None,
    *,
    job_id: Optional[str] = None,
    cancel_event=None,
    extraction_mode: str = "auto",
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
    work_dir = Path(output_dir) if output_dir else (default_export_base / f"job_o3_{int(time.time() * 1000)}")
    work_dir.mkdir(parents=True, exist_ok=True)
    resolved_code = facility_code.strip() or FACILITY_CODES.get(facility_name.strip(), facility_name.strip())

    if progress_callback:
        progress_callback(5, 100, f"Step 1/3: Connecting to OpenMRS 3 and loading '{visit_type_name}' visits...")
    if log_callback:
        log_callback(f"Step 1/3: Connecting to OpenMRS 3 (mode={extraction_mode}) and exporting patients...")
    api = create_o3_api(emr_base_url, emr_username, emr_password, tls_verify=emr_tls_verify)
    visit_types = api.get_visit_types()

    def _on_o3_extract(done, total, msg):
        if progress_callback:
            pct = 8 + int(round((done / max(total, 1)) * 32))
            progress_callback(min(pct, 40), total, f"Step 1/3: {msg}")

    export_path = work_dir / "openmrs3_export.csv"
    export_path, program_value, count = run_o3_export(
        api=api,
        visit_types=visit_types,
        visit_type_name=visit_type_name,
        facility_name=facility_name,
        facility_code=facility_code,
        start_date=start_date,
        end_date=end_date,
        output_path=export_path,
        log_callback=log_callback,
        progress_callback=_on_o3_extract,
        extraction_mode=extraction_mode,
        cancel_event=cancel_event,
    )

    if count == 0:
        if checkpoint_file and not dry_run:
            _save_chk(
                checkpoint_file,
                {
                    "job_id": job_id or "",
                    "status": "no_patients_found",
                    "system": "OpenMRS 3.x (O3)",
                    "system_key": "o3",
                    "facility_name": facility_name,
                    "facility_code": resolved_code,
                    "visit_type": visit_type_name,
                    "program": program_value,
                    "start_date": start_date,
                    "end_date": end_date,
                    "can_resume": False,
                },
                job_key=job_id,
            )
        return {
            "status": "success",
            "message": "No patients matched the selected visit type and date range.",
            "program": program_value,
            "facility_code": resolved_code,
            "patients_extracted": 0,
            "eligible_records_exported": 0,
            "transformed_rows": 0,
            "dhis2_import_stats": {},
            "artifacts": {},
            "export_csv": str(export_path),
        }

    pipeline_ctx = build_pipeline_context(
        system="o3",
        program_value=program_value,
        custom_mapping=custom_mapping,
        custom_dict=custom_dict,
        custom_value=custom_value,
        extraction_mode=extraction_mode,
        use_tracker_api=use_tracker_api,
        batch_size=batch_size,
        atomic_mode=atomic_mode,
        tls_verify=True if dhis2_tls_verify is None else dhis2_tls_verify,
        dry_run=dry_run,
        job_id=job_id,
        cancel_event=cancel_event,
    )

    if progress_callback:
        progress_callback(42, count, f"Step 2/3: Transforming {count} exported O3 patient(s)...")
    if log_callback:
        log_callback(f"Step 2/3: Transforming exported patients via unified PipelineContext ({pipeline_ctx.job_id})...")

    def _on_o3_transform(done, total, msg):
        if progress_callback:
            pct = 42 + int(round((done / max(total, 1)) * 13))
            progress_callback(min(pct, 55), total, f"Step 2/3: {msg}")

    transformed_path = work_dir / "dhis2_tracker_import.csv"
    row_count, transform_counts, missing = transform_rows(
        export_path,
        transformed_path,
        progress_callback=_on_o3_transform,
        pipeline_ctx=pipeline_ctx,
        log_callback=log_callback,
    )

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

    resolved_fac_code = facility_code.strip() or FACILITY_CODES.get(facility_name.strip(), facility_name.strip())
    _inferred_target = (
        "dhis2_offline"
        if any(tok in str(dhis2_url or "").lower() for tok in ("localhost", "127.0.0.1", "host.docker.internal"))
        else "dhis2_online"
    )
    if checkpoint_file and not dry_run:
        try:
            intermediate_checkpoint = {
                "job_id": pipeline_ctx.job_id,
                "status": "in_progress",
                "system": "OpenMRS 3.x (O3)",
                "system_key": "o3",
                "mapping_path": str(pipeline_ctx.mapping_path) if pipeline_ctx.mapping_path else "",
                "dict_path": str(pipeline_ctx.dictionary_path) if pipeline_ctx.dictionary_path else "",
                "value_mapping_path": str(pipeline_ctx.value_mapping_path) if pipeline_ctx.value_mapping_path else "",
                "dhis2_url": dhis2_url,
                "dhis2_target": _inferred_target,
                "facility_name": facility_name,
                "facility_code": resolved_fac_code,
                "program": program_value,
                "visit_type": visit_type_name,
                "start_date": start_date,
                "end_date": end_date,
                "patients_extracted": count,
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
            _save_chk(checkpoint_file, intermediate_checkpoint, job_key=pipeline_ctx.job_id)
        except Exception:
            pass

    # Cross-generation dry-run parity: execute full pre-flight DHIS2 validation even when dry_run=True!
    if progress_callback:
        progress_callback(
            56,
            max(row_count, 1),
            f"Step 3/3: {'[DRY RUN] Validating' if dry_run else 'Importing'} {row_count} O3 patient(s) against DHIS2...",
        )
    if log_callback:
        log_callback(
            f"Step 3/3: {'[DRY RUN] Running live pre-flight DHIS2 validation (no writes)' if dry_run else 'Importing transformed records via DHIS2 2.41 Tracker API'}..."
        )

    def _on_o3_import(done, total, msg, succ=0, errs=0):
        if progress_callback:
            pct = 56 + int(round((float(done) / max(float(total), 1.0)) * 43))
            progress_callback(min(pct, 99), int(total), f"Step 3/3: {msg}", succ, errs)

    counts = run_o3_import(
        dhis2_url=dhis2_url,
        dhis2_username=dhis2_username,
        dhis2_password=dhis2_password,
        input_path=transformed_path,
        log_path=Path(counts["log_file"]),
        dry_run=dry_run,
        log_callback=log_callback,
        progress_callback=_on_o3_import,
        pipeline_ctx=pipeline_ctx,
        use_tracker_api=use_tracker_api,
        batch_size=batch_size,
        atomic_mode=atomic_mode,
        tls_verify=dhis2_tls_verify,
        checkpoint_file=None if dry_run else checkpoint_file,
        checkpoint_key=pipeline_ctx.job_id,
        cancel_event=cancel_event,
    )

    elapsed = round(time.time() - start_time, 2)
    resolved_fac_code = facility_code.strip() or FACILITY_CODES.get(facility_name.strip(), facility_name.strip())

    checkpoint_data = {
        "job_id": pipeline_ctx.job_id,
        "status": "completed" if counts.get("row_errors", 0) == 0 else "completed_with_errors",
        "system": "OpenMRS 3.x (O3)",
        "system_key": "o3",
        "mapping_path": str(pipeline_ctx.mapping_path) if pipeline_ctx.mapping_path else "",
        "dict_path": str(pipeline_ctx.dictionary_path) if pipeline_ctx.dictionary_path else "",
        "value_mapping_path": str(pipeline_ctx.value_mapping_path) if pipeline_ctx.value_mapping_path else "",
        "dhis2_url": dhis2_url,
        "dhis2_target": _inferred_target,
        "facility_name": facility_name,
        "facility_code": resolved_fac_code,
        "program": program_value,
        "visit_type": visit_type_name,
        "start_date": start_date,
        "end_date": end_date,
        "patients_extracted": count,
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
        "patients_extracted": count,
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
