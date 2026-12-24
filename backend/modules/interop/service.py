import csv
import datetime
import json
import logging
import os
import shutil
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

# Ensure interop directory is in sys.path so modules resolve seamlessly
interop_dir = str(Path(__file__).resolve().parent)
if interop_dir not in sys.path:
    sys.path.insert(0, interop_dir)

from backend.core.config import settings
from backend.core.database import (
    get_checkpoint,
    get_server_connection,
    get_watermark,
    list_checkpoints,
    save_checkpoint,
    upsert_watermark,
)
from backend.core.jobs.engine import JobContext, job_engine
from backend.core.tls import resolve_tls_verify
from backend.modules.interop.fhir_bundle import (
    audit_logs_to_fhir_bundle,
    build_capability_statement,
    build_fhir_r4_bundle,
    chunk_fhir_transaction_bundle,
    fhir_bundle_to_export_rows,
    validate_fhir_r4_bundle,
    write_fhir_ndjson_zip,
    write_fhir_r4_bundle,
)
from backend.modules.interop.observability import record_sync_metric
from backend.modules.interop.phi_protection import (
    apply_post_sync_phi_policy,
    decrypt_file_to_temp,
    is_encrypted_artifact,
)

try:
    from clients.openmrs_client import ApiClient, normalize_base_url
except ImportError:
    from backend.modules.interop.clients.openmrs_client import ApiClient, normalize_base_url

try:
    from config import (
        FACILITY_CODES,
        FACILITIES,
        LEARNING_SITE_NAME_ALIASES,
        MATERNAL_PROGRAM,
        NEONATAL_PROGRAM,
        RESOURCES_DIR,
        _norm_facility_key,
        validate_neonatal_target_for_run,
    )
except ImportError:
    from backend.modules.interop.config import (
        FACILITY_CODES,
        FACILITIES,
        LEARNING_SITE_NAME_ALIASES,
        MATERNAL_PROGRAM,
        NEONATAL_PROGRAM,
        RESOURCES_DIR,
        _norm_facility_key,
        validate_neonatal_target_for_run,
    )
try:
    from emr_dhis2_tracker_sync import (
        run_bahmni_sync,
        create_openmrs_api,
        fetch_openmrs_export_rows,
        write_temporary_export_csv,
        pick_bahmni_mapping_files,
    )
except ImportError:
    from backend.modules.interop.emr_dhis2_tracker_sync import (
        run_bahmni_sync,
        create_openmrs_api,
        fetch_openmrs_export_rows,
        write_temporary_export_csv,
        pick_bahmni_mapping_files,
    )

try:
    from export.extractors import (
        sanitize_filename,
        determine_program_from_visit_type,
        normalize_date_filter,
        validate_date_range,
    )
except ImportError:
    from backend.modules.interop.export.extractors import (
        sanitize_filename,
        determine_program_from_visit_type,
        normalize_date_filter,
        validate_date_range,
    )

try:
    from transform.mapping import set_mapping_files
    from transform.pipeline import transform_rows
except ImportError:
    from backend.modules.interop.transform.mapping import set_mapping_files
    from backend.modules.interop.transform.pipeline import transform_rows

try:
    from o3app.sync import (
        create_o3_api,
        load_form_registry,
        pick_o3_mapping_files,
        run_o3_export,
        run_o3_transform,
        run_o3_import,
        run_o3_sync,
    )
except ImportError:
    from backend.modules.interop.o3app.sync import (
        create_o3_api,
        load_form_registry,
        pick_o3_mapping_files,
        run_o3_export,
        run_o3_transform,
        run_o3_import,
        run_o3_sync,
    )

try:
    from import_.importer import import_rows
except ImportError:
    from backend.modules.interop.import_.importer import import_rows

logger = logging.getLogger("imnid.interop")
_VALUE_MAPPING_LOCK = threading.Lock()
_CHECKPOINT_LOCK = threading.Lock()


def _raise_csv_field_limit() -> None:
    limit = sys.maxsize
    while True:
        try:
            csv.field_size_limit(limit)
            return
        except OverflowError:
            limit //= 10


def _read_csv_with_fallback(path: Path) -> Tuple[List[str], List[Dict[str, str]]]:
    _raise_csv_field_limit()
    for enc in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            with path.open("r", encoding=enc, newline="") as f:
                reader = csv.DictReader(f)
                fieldnames = list(reader.fieldnames or [])
                rows = [dict(r) for r in reader]
            return fieldnames, rows
        except UnicodeDecodeError:
            continue
    with path.open("r", encoding="utf-8", errors="replace", newline="") as f:
        reader = csv.DictReader(f)
        return list(reader.fieldnames or []), [dict(r) for r in reader]


def get_checkpoint_path() -> Path:
    return settings.checkpoints_dir / "sync_checkpoint.json"


def resolve_safe_output_dir(
    output_dir: Optional[str],
    fallback_sub: Optional[Path] = None,
    ctx: Optional[JobContext] = None,
) -> Path:
    from backend.core.storage import register_output_dir

    default_dir = (fallback_sub or settings.exports_dir).resolve()
    if not output_dir or not output_dir.strip():
        default_dir.mkdir(parents=True, exist_ok=True)
        return default_dir

    raw = output_dir.strip()
    if raw.lower().startswith("[local"):
        default_dir.mkdir(parents=True, exist_ok=True)
        return default_dir

    expanded = os.path.expanduser(raw)
    norm_slash = expanded.replace("\\", "/")
    if (norm_slash == "/data/exports" or norm_slash.startswith("/data/exports/")) and not Path("/data").exists():
        sub = norm_slash[len("/data/exports"):].lstrip("/")
        target_path = (settings.exports_dir.resolve() / sub) if sub else settings.exports_dir.resolve()
    else:
        target_path = Path(expanded)
        if not target_path.is_absolute():
            target_path = default_dir / target_path

    try:
        target_path.mkdir(parents=True, exist_ok=True)
        test_file = target_path / f".perm_check_{os.getpid()}"
        test_file.touch()
        test_file.unlink()
        resolved = target_path.resolve()
        register_output_dir(resolved)
        return resolved
    except (PermissionError, OSError) as e:
        msg = (
            f"Notice: Output directory '{raw}' cannot be created or written to in the current environment ({e}). "
            f"Saving output safely to '{default_dir}'."
        )
        logger.warning(msg)
        if ctx:
            ctx.log(msg, level="WARNING")
        default_dir.mkdir(parents=True, exist_ok=True)
        return default_dir


def _infer_dhis2_target(url: Optional[str], explicit_target: Optional[str] = None) -> str:
    if explicit_target:
        low = str(explicit_target).strip().lower()
        if "off" in low:
            return "dhis2_offline"
        if "moh" in low:
            return "dhis2_moh"
        return "dhis2_online"
    u = str(url or "").strip().lower()
    if any(tok in u for tok in ("localhost", "127.0.0.1", "host.docker.internal")):
        return "dhis2_offline"
    return "dhis2_online"


def get_dhis2_credentials(server_key: str = "dhis2_online") -> Dict[str, Any]:
    raw_key = (server_key or "dhis2_online").strip().lower()
    if raw_key in ("offline", "dhis2_offline"):
        candidates = ("dhis2_offline",)
        fallback_url = settings.DHIS2_OFFLINE_URL or settings.DHIS2_URL
        fallback_user = settings.DHIS2_OFFLINE_USERNAME or settings.DHIS2_USERNAME
        fallback_pw = settings.DHIS2_OFFLINE_PASSWORD or settings.DHIS2_PASSWORD
    elif raw_key in ("moh", "dhis2_moh", "moh_dhis2"):
        candidates = ("dhis2_moh",)
        fallback_url = settings.DHIS2_MOH_URL or settings.DHIS2_URL
        fallback_user = settings.DHIS2_MOH_USERNAME or settings.DHIS2_USERNAME
        fallback_pw = settings.DHIS2_MOH_PASSWORD or settings.DHIS2_PASSWORD
    else:
        candidates = ("dhis2_online", "dhis2")
        fallback_url = settings.DHIS2_ONLINE_URL or settings.DHIS2_URL
        fallback_user = settings.DHIS2_ONLINE_USERNAME or settings.DHIS2_USERNAME
        fallback_pw = settings.DHIS2_ONLINE_PASSWORD or settings.DHIS2_PASSWORD

    conn = None
    matched_key = candidates[0]
    for cand in candidates:
        found = get_server_connection(cand)
        if found and found.get("base_url"):
            conn = found
            matched_key = cand
            break

    if conn:
        tls_v = resolve_tls_verify(
            verify_tls=conn.get("tls_verify"),
            ca_cert_pem=conn.get("ca_cert_pem"),
            system=matched_key,
        )
        return {
            "base_url": conn.get("base_url") or fallback_url,
            "username": conn.get("username") or fallback_user,
            "password": conn.get("secret") or fallback_pw,
            "tls_verify": tls_v,
            "system": matched_key,
        }
    return {
        "base_url": fallback_url,
        "username": fallback_user,
        "password": fallback_pw,
        "tls_verify": resolve_tls_verify(
            verify_tls=settings.TLS_VERIFY_DEFAULT,
            ca_bundle_path=settings.TLS_CA_BUNDLE,
            system=matched_key,
        ),
        "system": matched_key,
    }


def get_emr_credentials(system: str = "bahmni") -> Dict[str, Any]:
    server_key = "openmrs" if system.lower() in ("o3", "openmrs3") else "bahmni"
    conn = get_server_connection(server_key)
    if conn:
        tls_v = resolve_tls_verify(
            verify_tls=conn.get("tls_verify"),
            ca_cert_pem=conn.get("ca_cert_pem"),
            system=server_key,
        )
        return {
            "base_url": conn.get("base_url") or (settings.OPENMRS_URL if server_key == "openmrs" else settings.BAHMNI_URL),
            "username": conn.get("username") or (settings.OPENMRS_USERNAME if server_key == "openmrs" else settings.BAHMNI_USERNAME),
            "password": conn.get("secret") or (settings.OPENMRS_PASSWORD if server_key == "openmrs" else settings.BAHMNI_PASSWORD),
            "tls_verify": tls_v,
        }
    default_tls = resolve_tls_verify(verify_tls=settings.TLS_VERIFY_DEFAULT, ca_bundle_path=settings.TLS_CA_BUNDLE, system=server_key)
    if server_key == "openmrs":
        return {
            "base_url": settings.OPENMRS_URL,
            "username": settings.OPENMRS_USERNAME,
            "password": settings.OPENMRS_PASSWORD,
            "tls_verify": default_tls,
        }
    return {
        "base_url": settings.BAHMNI_URL,
        "username": settings.BAHMNI_USERNAME,
        "password": settings.BAHMNI_PASSWORD,
        "tls_verify": default_tls,
    }


def get_fhir_shr_credentials() -> Dict[str, Any]:
    conn = get_server_connection("fhir_shr")
    if conn:
        tls_v = resolve_tls_verify(
            verify_tls=conn.get("tls_verify"),
            ca_cert_pem=conn.get("ca_cert_pem"),
            system="fhir_shr",
        )
        return {
            "base_url": conn.get("base_url") or settings.FHIR_SHR_URL,
            "username": conn.get("username") or settings.FHIR_SHR_USERNAME,
            "password": conn.get("secret") or settings.FHIR_SHR_PASSWORD,
            "tls_verify": tls_v,
        }
    return {
        "base_url": settings.FHIR_SHR_URL,
        "username": settings.FHIR_SHR_USERNAME,
        "password": settings.FHIR_SHR_PASSWORD,
        "tls_verify": resolve_tls_verify(verify_tls=settings.TLS_VERIFY_DEFAULT, ca_bundle_path=settings.TLS_CA_BUNDLE, system="fhir_shr"),
    }


def _emit_fhir_export_package(
    *,
    ctx: JobContext,
    csv_path: Path,
    out_dir: Path,
    base_stem: str,
    facility_name: str,
    facility_code: str,
    program_name: str,
    output_format: str,
) -> Dict[str, Any]:
    """Convert exported rows into a strictly validated HL7 FHIR R4 Bundle (.json) and/or Bulk NDJSON (.zip)."""
    fmt = str(output_format or "csv").strip().lower()
    if fmt == "csv":
        return {"output_file": str(csv_path), "filename": csv_path.name, "format": "csv"}

    with csv_path.open("r", encoding="utf-8-sig", newline="") as fh:
        export_rows = list(csv.DictReader(fh))

    bundle = build_fhir_r4_bundle(
        export_rows,
        facility_name=facility_name,
        facility_code=facility_code,
        program_name=program_name,
        bundle_type="transaction",
        actor="imnid-hub-export",
    )
    val = validate_fhir_r4_bundle(bundle)
    ctx.log(
        f"HL7 FHIR R4 Validation: valid={val['valid']} "
        f"(errors={val['errors']}, warnings={val['warnings']}, resources={val['resource_counts']})"
    )

    fhir_json_path = out_dir / f"{base_stem}.fhir.json"
    write_fhir_r4_bundle(bundle, fhir_json_path, facility_code=facility_code)
    ctx.artifacts["fhir_bundle"] = fhir_json_path.name

    if fmt == "fhir_ndjson":
        ndjson_zip = out_dir / f"{base_stem}.fhir.ndjson.zip"
        write_fhir_ndjson_zip(bundle, ndjson_zip)
        try:
            csv_path.unlink(missing_ok=True)
        except Exception:
            pass
        ctx.artifacts["output_file"] = ndjson_zip.name
        ctx.set_result_file(ndjson_zip.name)
        return {
            "output_file": str(ndjson_zip),
            "filename": ndjson_zip.name,
            "fhir_bundle_file": str(fhir_json_path),
            "format": "fhir_ndjson",
            "fhir_validation": {k: val[k] for k in ("valid", "errors", "warnings", "total_entries", "resource_counts")},
        }

    if fmt == "fhir_json":
        try:
            csv_path.unlink(missing_ok=True)
        except Exception:
            pass
        ctx.artifacts["output_file"] = fhir_json_path.name
        ctx.set_result_file(fhir_json_path.name)
        return {
            "output_file": str(fhir_json_path),
            "filename": fhir_json_path.name,
            "format": "fhir_json",
            "fhir_validation": {k: val[k] for k in ("valid", "errors", "warnings", "total_entries", "resource_counts")},
        }

    # "both": keep FHIR R4 JSON as primary + CSV as secondary
    ctx.artifacts["output_file"] = fhir_json_path.name
    ctx.artifacts["output_csv"] = csv_path.name
    ctx.set_result_file(fhir_json_path.name)
    return {
        "output_file": str(fhir_json_path),
        "filename": fhir_json_path.name,
        "csv_file": str(csv_path),
        "format": "both",
        "fhir_validation": {k: val[k] for k in ("valid", "errors", "warnings", "total_entries", "resource_counts")},
    }


def _resolve_transform_input_to_csv(in_path: Path, ctx: JobContext) -> Tuple[Path, Optional[Path]]:
    """
    Accept either a CSV file or an HL7 FHIR R4 Bundle (.json) (encrypted or plaintext).
    Returns `(csv_path_to_read, temp_path_to_cleanup)`.
    """
    import tempfile as _tf

    source_path = in_path
    decrypted_tmp: Optional[Path] = None
    if is_encrypted_artifact(in_path):
        decrypted_tmp = decrypt_file_to_temp(in_path)
        source_path = decrypted_tmp

    is_json = source_path.suffix.lower() == ".json"
    if not is_json:
        try:
            head = source_path.read_text(encoding="utf-8-sig")[:64].lstrip()
            if head.startswith("{"):
                is_json = True
        except Exception:
            pass

    if not is_json:
        return source_path, decrypted_tmp

    raw_data = json.loads(source_path.read_text(encoding="utf-8-sig"))
    if decrypted_tmp and decrypted_tmp.is_file():
        decrypted_tmp.unlink(missing_ok=True)

    if isinstance(raw_data, dict) and raw_data.get("resourceType") == "Bundle":
        val = validate_fhir_r4_bundle(raw_data)
        ctx.log(
            f"Loaded HL7 FHIR R4 Bundle input ({val['total_entries']} entries, "
            f"valid={val['valid']}, errors={val['errors']}, resources={val['resource_counts']})"
        )
        headers, rows = fhir_bundle_to_export_rows(raw_data)
        fd, tmp_csv = _tf.mkstemp(prefix="imnid_fhir_in_", suffix=".csv")
        os.close(fd)
        tmp_path = Path(tmp_csv)
        with tmp_path.open("w", encoding="utf-8-sig", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=headers, quoting=csv.QUOTE_ALL)
            w.writeheader()
            w.writerows(rows)
        return tmp_path, tmp_path

    raise ValueError(f"Unsupported JSON input '{in_path.name}': expected an HL7 FHIR R4 Bundle (resourceType='Bundle').")


def _emit_dhis2_transform_outputs(
    *,
    ctx: JobContext,
    csv_path: Path,
    out_dir: Path,
    base_stem: str,
    output_format: str,
) -> Dict[str, Any]:
    """Optionally emit a structured DHIS2 Tracker JSON artifact alongside or instead of transformed CSV."""
    fmt = str(output_format or "csv").strip().lower()
    if fmt == "csv":
        ctx.artifacts["output_file"] = csv_path.name
        ctx.set_result_file(csv_path.name)
        return {"output_file": str(csv_path), "filename": csv_path.name, "format": "csv"}

    with csv_path.open("r", encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        fieldnames = list(reader.fieldnames or [])
        records = [dict(r) for r in reader]

    dhis2_json_path = out_dir / f"{base_stem}.dhis2.json"
    dhis2_json_path.write_text(
        json.dumps(
            {
                "format": "imnid_dhis2_tracker_v1",
                "generated_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
                "record_count": len(records),
                "fieldnames": fieldnames,
                "records": records,
            },
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    if fmt == "dhis2_json":
        try:
            csv_path.unlink(missing_ok=True)
        except Exception:
            pass
        ctx.artifacts["output_file"] = dhis2_json_path.name
        ctx.set_result_file(dhis2_json_path.name)
        return {"output_file": str(dhis2_json_path), "filename": dhis2_json_path.name, "format": "dhis2_json"}

    ctx.artifacts["output_file"] = dhis2_json_path.name
    ctx.artifacts["output_csv"] = csv_path.name
    ctx.set_result_file(dhis2_json_path.name)
    return {
        "output_file": str(dhis2_json_path),
        "filename": dhis2_json_path.name,
        "csv_file": str(csv_path),
        "format": "both",
    }


def _resolve_import_input_to_csv(in_path: Path, ctx: JobContext) -> Tuple[Path, Optional[Path]]:
    """Accept transformed CSV or IMNID DHIS2 Tracker JSON (.dhis2.json) for import."""
    import tempfile as _tf

    source_path = in_path
    decrypted_tmp: Optional[Path] = None
    if is_encrypted_artifact(in_path):
        decrypted_tmp = decrypt_file_to_temp(in_path)
        source_path = decrypted_tmp

    is_json = source_path.suffix.lower() == ".json"
    if not is_json:
        return source_path, decrypted_tmp

    payload = json.loads(source_path.read_text(encoding="utf-8-sig"))
    if decrypted_tmp and decrypted_tmp.is_file():
        decrypted_tmp.unlink(missing_ok=True)

    if isinstance(payload, dict) and payload.get("format") == "imnid_dhis2_tracker_v1":
        records = payload.get("records") or []
        fieldnames = payload.get("fieldnames") or (list(records[0].keys()) if records else [])
        ctx.log(f"Loaded DHIS2 Tracker JSON import package ({len(records)} record(s)).")
        fd, tmp_csv = _tf.mkstemp(prefix="imnid_dhis2_in_", suffix=".csv")
        os.close(fd)
        tmp_path = Path(tmp_csv)
        with tmp_path.open("w", encoding="utf-8-sig", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=fieldnames, quoting=csv.QUOTE_ALL)
            w.writeheader()
            w.writerows(records)
        return tmp_path, tmp_path

    raise ValueError(
        f"JSON file '{in_path.name}' is not a transformed DHIS2 Tracker JSON package. "
        "If this is a raw HL7 FHIR R4 Bundle, run Step 2 (Transform) first or use Push to FHIR SHR."
    )


INTEROP_JOB_MODULES = (
    "interop_bahmni",
    "interop_bahmni_export",
    "interop_bahmni_transform",
    "interop_bahmni_import",
    "interop_bahmni_scheduled",
    "interop_o3",
    "interop_o3_export",
    "interop_o3_transform",
    "interop_o3_import",
    "interop_o3_scheduled",
    "interop_resume",
    "interop_mediator",
    "interop",
)


def _list_interop_jobs(limit: int = 10) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Return (active_jobs, recent_jobs) across all interoperability modules with live in-memory state."""
    live_by_id: Dict[str, Dict[str, Any]] = {}
    with job_engine._lock:
        for jid, ctx in job_engine.jobs.items():
            if ctx.module in INTEROP_JOB_MODULES:
                live_by_id[jid] = ctx.to_dict()

    persisted: List[Dict[str, Any]] = []
    try:
        for mod in INTEROP_JOB_MODULES:
            persisted.extend(job_engine.list_jobs(limit=limit, module=mod))
    except Exception as e:
        logger.warning(f"Failed to list persisted interop jobs: {e}")

    merged: Dict[str, Dict[str, Any]] = {}
    for row in persisted:
        jid = row.get("id")
        if jid:
            merged[jid] = row
    for jid, live in live_by_id.items():
        merged[jid] = live

    all_jobs = sorted(
        merged.values(),
        key=lambda j: str(j.get("created_at") or ""),
        reverse=True,
    )
    active_jobs = [j for j in all_jobs if j.get("status") in ("running", "pending")]
    return active_jobs, all_jobs[:limit]


def get_sync_status() -> Dict[str, Any]:
    checkpoint_file = get_checkpoint_path()
    checkpoint: Dict[str, Any] = {}
    if checkpoint_file.is_file():
        try:
            checkpoint = json.loads(checkpoint_file.read_text(encoding="utf-8"))
        except Exception as e:
            logger.error(f"Failed to read checkpoint file: {e}")

    active_jobs, recent_jobs = _list_interop_jobs(limit=10)
    active_job = active_jobs[0] if active_jobs else None

    effective_checkpoint = dict(checkpoint)
    if active_job:
        effective_checkpoint["active_job_id"] = active_job.get("id")
        effective_checkpoint["live_progress"] = active_job.get("progress", 0)
        effective_checkpoint["live_total"] = active_job.get("total", 100)
        effective_checkpoint["live_success_count"] = active_job.get("success_count", 0)
        effective_checkpoint["live_fail_count"] = active_job.get("fail_count", 0)
        if active_job.get("message"):
            effective_checkpoint["live_message"] = active_job.get("message")
        # If the checkpoint corresponds to this active job (or is currently in progress), keep status/message fresh
        if effective_checkpoint.get("job_id") == active_job.get("id") or effective_checkpoint.get("status") == "in_progress":
            effective_checkpoint["status"] = "in_progress"
            if active_job.get("message"):
                effective_checkpoint["message"] = active_job.get("message")

    failed_records: List[Dict[str, Any]] = []
    failed_total = 0
    max_failed_detail = 500
    log_file = effective_checkpoint.get("artifacts", {}).get("import_log_csv", "")
    if log_file and Path(log_file).is_file():
        log_path = Path(log_file)
        dec_tmp: Optional[Path] = None
        try:
            read_target = log_path
            if is_encrypted_artifact(log_path):
                dec_tmp = decrypt_file_to_temp(log_path)
                read_target = dec_tmp
            _raise_csv_field_limit()
            with open(read_target, "r", encoding="utf-8-sig", newline="") as f:
                reader = csv.DictReader(f)
                for row in reader:
                    failed_total += 1
                    if len(failed_records) < max_failed_detail:
                        failed_records.append(dict(row))
        except Exception as e:
            logger.error(f"Failed to read import log file: {e}")
        finally:
            if dec_tmp and dec_tmp.is_file():
                try:
                    dec_tmp.unlink(missing_ok=True)
                except OSError:
                    pass

    return {
        "checkpoint": effective_checkpoint,
        "is_syncing": bool(active_jobs),
        "active_job": active_job,
        "active_jobs": active_jobs,
        "recent_jobs": recent_jobs,
        "failed_records_count": failed_total,
        "failed_records_detail": failed_records,
        "failed_records_truncated": failed_total > max_failed_detail,
        "checkpoint_file": str(checkpoint_file),
    }


def get_visit_types_with_meta(
    system: str = "bahmni",
    url: Optional[str] = None,
    username: Optional[str] = None,
    password: Optional[str] = None,
) -> Tuple[List[Dict[str, str]], str]:
    default_types = [
        {"name": "Delivery", "uuid": "delivery"},
        {"name": "NICU", "uuid": "nicu"},
        {"name": "ANC", "uuid": "anc"},
        {"name": "Labour and Delivery", "uuid": "labour"},
        {"name": "Facility Visit", "uuid": "facility"},
        {"name": "OPD Visit", "uuid": "opd"},
    ]
    try:
        creds = get_emr_credentials(system)
        base_url = url or creds["base_url"]
        user = username or creds["username"]
        pw = password or creds["password"]
        emr_tls = creds.get("tls_verify", True)
        if system.lower() in ("o3", "openmrs3"):
            api = create_o3_api(base_url, user, pw, tls_verify=emr_tls)
        else:
            api = create_openmrs_api(base_url, user, pw, tls_verify=emr_tls)
        vts = api.get_visit_types()
        results = [{"name": vt.get("name", ""), "uuid": vt.get("uuid", "")} for vt in vts if vt.get("name")]
        if results:
            return results, "live"
        return default_types, "fallback"
    except Exception as exc:
        logger.warning(f"Failed to fetch live visit types for {system}: {exc}. Using standard defaults.")
        return default_types, "fallback"


def get_visit_types(
    system: str = "bahmni",
    url: Optional[str] = None,
    username: Optional[str] = None,
    password: Optional[str] = None,
) -> List[Dict[str, str]]:
    results, _source = get_visit_types_with_meta(system=system, url=url, username=username, password=password)
    return results


def resolve_optional_file(p_str: Optional[str]) -> Optional[Path]:
    if not p_str or not str(p_str).strip():
        return None
    p = Path(str(p_str).strip())
    if p.is_file():
        return p
    cand = settings.uploads_dir / p.name
    if cand.is_file():
        return cand
    cand2 = settings.exports_dir / p.name
    if cand2.is_file():
        return cand2
    return p


# ==============================================================================
# Bahmni Workflows: 1. Export, 2. Transform, 3. Import, 4. Sync
# ==============================================================================
def run_bahmni_export_worker(
    ctx: JobContext,
    emr_base_url: str,
    emr_username: str,
    emr_password: str,
    facility_name: str,
    facility_code: str,
    visit_type_name: Any,
    start_date: str,
    end_date: str,
    output_dir: Optional[str] = None,
    filename: Optional[str] = None,
    output_format: str = "csv",
    visit_type_names: Optional[List[str]] = None,
) -> Dict[str, Any]:
    from backend.modules.interop.config import format_visit_type_label, normalize_visit_type_names

    norm_start = normalize_date_filter(start_date)
    norm_end = normalize_date_filter(end_date)
    validate_date_range(norm_start, norm_end)

    selected_vtypes = normalize_visit_type_names(
        visit_type_name=visit_type_name,
        visit_type_names=visit_type_names,
    )
    if not selected_vtypes:
        raise ValueError("Please select at least one visit type.")
    visit_label = format_visit_type_label(visit_type_names=selected_vtypes)

    resolved_code = facility_code.strip() or FACILITY_CODES.get(facility_name.strip(), facility_name.strip())
    if not resolved_code:
        raise ValueError("Please provide a valid facility name or code.")

    out_dir = resolve_safe_output_dir(output_dir, settings.exports_dir, ctx=ctx)
    raw_stem = Path(filename.strip()).stem if filename and filename.strip() else f"openmrs_export_{sanitize_filename(visit_label)}_{ctx.job_id}"
    raw_stem = raw_stem[:-5] if raw_stem.lower().endswith(".fhir") else raw_stem
    out_path = out_dir / f"{raw_stem}.csv"

    ctx.log(f"Connecting to OpenMRS (Bahmni) at {emr_base_url}...")
    ctx.update_progress(5, 100, "Connecting to Bahmni EMR...")
    emr_tls = get_emr_credentials("bahmni").get("tls_verify", True)
    api = create_openmrs_api(emr_base_url, emr_username, emr_password, tls_verify=emr_tls)
    visit_types = api.get_visit_types()

    ctx.update_progress(12, 100, f"Loading '{visit_label}' visits...")
    headers, rows = fetch_openmrs_export_rows(
        api=api,
        visit_types=visit_types,
        visit_type_name=visit_label,
        visit_type_names=selected_vtypes,
        start_date=norm_start,
        end_date=norm_end,
        org_unit_code=resolved_code,
        log_callback=lambda msg: ctx.log(msg),
        progress_callback=lambda done, total, msg: ctx.set_step_progress(done, total, 15, 95, msg),
        cancel_event=ctx.cancel_event,
    )

    ctx.update_progress(96, len(rows), f"Writing {len(rows)} rows...", log_update=False)
    write_temporary_export_csv(out_path, headers, rows)
    pkg = _emit_fhir_export_package(
        ctx=ctx,
        csv_path=out_path,
        out_dir=out_dir,
        base_stem=raw_stem,
        facility_name=facility_name,
        facility_code=resolved_code,
        program_name=visit_label,
        output_format=output_format,
    )
    if pkg.get("format") == "csv":
        ctx.artifacts["output_file"] = out_path.name
        ctx.set_result_file(out_path.name)
    ctx.log(f"Export complete. {len(rows)} patient rows written to {pkg['filename']} (format={pkg['format']})")
    ctx.update_progress(
        progress=100,
        total=len(rows),
        success_count=len(rows),
        message=f"Export complete ({len(rows)} rows, {visit_label}, {pkg['format']}).",
    )
    return {**pkg, "rows": len(rows)}


def run_bahmni_transform_worker(
    ctx: JobContext,
    input_csv_path: str,
    mapping_path: Optional[str] = None,
    dict_path: Optional[str] = None,
    value_mapping_path: Optional[str] = None,
    mapping_mode: str = "upload",
    output_dir: Optional[str] = None,
    filename: Optional[str] = None,
    output_format: str = "csv",
) -> Dict[str, Any]:
    in_path = Path(input_csv_path)
    if not in_path.is_file():
        cand = settings.uploads_dir / input_csv_path
        if cand.is_file():
            in_path = cand
        else:
            cand2 = settings.exports_dir / input_csv_path
            if cand2.is_file():
                in_path = cand2
            else:
                raise FileNotFoundError(f"Input file not found: {input_csv_path}")

    out_dir = resolve_safe_output_dir(output_dir, settings.exports_dir, ctx=ctx)
    raw_stem = Path(filename.strip()).stem if filename and filename.strip() else f"dhis2_tracker_import_{ctx.job_id}"
    raw_stem = raw_stem[:-6] if raw_stem.lower().endswith(".dhis2") else raw_stem
    out_path = out_dir / f"{raw_stem}.csv"

    use_sys = str(mapping_mode or "").strip().lower() == "system"
    ctx.log(f"Transforming {in_path.name} -> {raw_stem} (output_format={output_format})")
    ctx.update_progress(10, 100, "Reading input (FHIR R4 Bundle JSON or CSV)...")

    readable_csv, tmp_cleanup = _resolve_transform_input_to_csv(in_path, ctx)
    try:
        program_val = MATERNAL_PROGRAM
        try:
            with readable_csv.open("r", newline="", encoding="utf-8-sig") as h:
                reader = csv.DictReader(h)
                first_row = next(reader, {}) or {}
                program_val = first_row.get("program", "") or MATERNAL_PROGRAM
        except Exception:
            pass

        if use_sys:
            m_path, d_path, v_path = pick_bahmni_mapping_files(
                program_value=program_val,
                use_system_mapping=True,
            )
            ctx.log("Mapping mode: Built-in Bahmni System Mapping")
        else:
            custom_val = resolve_optional_file(value_mapping_path)
            if not custom_val or not custom_val.is_file():
                expected_val_name = (
                    "EMR-DHIS2 Tracker Maternal Value Mappings.csv" if program_val == MATERNAL_PROGRAM
                    else "EMR-DHIS2 Tracker Neonatal Value Mappings.csv"
                )
                storage_file = get_mappings_storage_dir() / expected_val_name
                if storage_file.is_file():
                    custom_val = storage_file

            custom_map = resolve_optional_file(mapping_path)
            custom_dict_p = resolve_optional_file(dict_path)

            m_path, d_path, v_path = pick_bahmni_mapping_files(
                program_value=program_val,
                custom_mapping=custom_map,
                custom_dict=custom_dict_p,
                custom_value=custom_val,
                use_system_mapping=False,
            )
            ctx.log("Mapping mode: Custom / Uploaded Mapping Files")

        ctx.log(f"Using mapping: {m_path.name}")
        ctx.log(f"Using dictionary: {d_path.name}")
        ctx.log(f"Using value mapping: {v_path.name}")

        from backend.modules.interop.core.context import build_pipeline_context
        pipeline_ctx = build_pipeline_context(
            system="bahmni",
            program_value=program_val,
            custom_mapping=m_path,
            custom_dict=d_path,
            custom_value=v_path,
            use_system_mapping=use_sys,
            job_id=ctx.job_id,
            cancel_event=ctx.cancel_event,
        )
        ctx.update_progress(15, 100, "Transforming rows to DHIS2 Tracker schema...")
        row_count, counts, missing_fields = transform_rows(
            readable_csv,
            out_path,
            progress_callback=lambda done, total, msg: ctx.set_step_progress(done, total, 15, 96, msg),
            pipeline_ctx=pipeline_ctx,
        )
    finally:
        if tmp_cleanup and tmp_cleanup.is_file():
            tmp_cleanup.unlink(missing_ok=True)

    out_pkg = _emit_dhis2_transform_outputs(
        ctx=ctx,
        csv_path=out_path,
        out_dir=out_dir,
        base_stem=raw_stem,
        output_format=output_format,
    )
    ctx.log(f"Transformation complete. {row_count} row(s) written to {out_pkg['filename']}.")
    ctx.update_progress(100, 100, f"Transform complete ({row_count} rows).")
    return {
        **out_pkg,
        "rows": row_count,
        "counts": counts,
        "missing_fields": missing_fields,
    }


def run_bahmni_import_worker(
    ctx: JobContext,
    dhis2_url: str,
    dhis2_username: str,
    dhis2_password: str,
    input_csv_path: str,
    dry_run: bool = False,
    use_tracker_api: bool = True,
    batch_size: int = 50,
    atomic_mode: str = "OBJECT",
    dhis2_tls_verify=None,
) -> Dict[str, Any]:
    in_path = Path(input_csv_path)
    if not in_path.is_file():
        cand = settings.uploads_dir / input_csv_path
        if cand.is_file():
            in_path = cand
        else:
            cand2 = settings.exports_dir / input_csv_path
            if cand2.is_file():
                in_path = cand2
            else:
                raise FileNotFoundError(f"Input transformed file not found: {input_csv_path}")

    ctx.log(f"Starting DHIS2 import from {in_path.name} to {dhis2_url} (dry_run={dry_run}, tracker_api={use_tracker_api})...")
    ctx.update_progress(10, 100, "Preparing DHIS2 Tracker import package...")

    readable_csv, tmp_cleanup = _resolve_import_input_to_csv(in_path, ctx)
    try:
        from backend.modules.interop.core.context import build_pipeline_context
        prog_key = MATERNAL_PROGRAM
        use_sys_dict = False
        try:
            with readable_csv.open("r", newline="", encoding="utf-8-sig") as fh:
                rdr = csv.DictReader(fh)
                hdrs = rdr.fieldnames or []
                first = next(rdr, {}) or {}
            prog_raw = str(first.get("program") or "")
            is_neo = (prog_raw == NEONATAL_PROGRAM) or ("neonatal" in prog_raw.lower())
            prog_key = NEONATAL_PROGRAM if is_neo else MATERNAL_PROGRAM
            use_sys_dict = any(
                h.startswith(("CPAP Followup sheet :: ", "Medication and Intervention :: "))
                for h in hdrs
            )
        except Exception:
            pass

        resolved_tls = dhis2_tls_verify if dhis2_tls_verify is not None else get_dhis2_credentials(_infer_dhis2_target(dhis2_url)).get("tls_verify", True)
        pipeline_ctx = build_pipeline_context(
            system="bahmni",
            program_value=prog_key,
            use_system_mapping=use_sys_dict,
            use_tracker_api=use_tracker_api,
            batch_size=batch_size,
            atomic_mode=atomic_mode,
            tls_verify=resolved_tls,
            dry_run=dry_run,
            job_id=ctx.job_id,
            cancel_event=ctx.cancel_event,
        )

        log_path = in_path.with_name(f"dhis2_import_log_{ctx.job_id}.csv")
        ctx.update_progress(12, 100, "Connecting to DHIS2 Tracker...")
        import_stats = import_rows(
            base_url=dhis2_url,
            username=dhis2_username,
            password=dhis2_password,
            input_path=readable_csv,
            log_path=log_path,
            dry_run=dry_run,
            log_callback=lambda msg: ctx.log(msg),
            progress_callback=lambda done, total, msg, succ=0, errs=0: ctx.set_step_progress(
                done, total, 12, 99, msg, success_count=succ, fail_count=errs
            ),
            pipeline_ctx=pipeline_ctx,
            checkpoint_file=get_checkpoint_path(),
            checkpoint_key=ctx.job_id,
            cancel_event=ctx.cancel_event,
        )
    finally:
        if tmp_cleanup and tmp_cleanup.is_file():
            tmp_cleanup.unlink(missing_ok=True)

    if log_path.is_file() and log_path.stat().st_size > 0:
        ctx.artifacts["import_log"] = log_path.name

    errs = int(import_stats.get("row_errors", 0) or 0)
    succ = int(import_stats.get("processed", 0) or 0)
    total_attempted = succ + errs
    ctx.log(
        f"DHIS2 Import finished: {succ} synced, "
        f"{import_stats.get('created_entities', 0)} created, "
        f"{import_stats.get('updated_entities', 0)} updated, "
        f"{import_stats.get('created_enrollments', 0)} enrollments, "
        f"{import_stats.get('upserted_events', 0)} events upserted, "
        f"{errs} row errors."
    )
    dry_prefix = "[DRY RUN] " if dry_run else ""
    ctx.update_progress(
        progress=100,
        total=total_attempted,
        success_count=succ,
        fail_count=errs,
        message=f"{dry_prefix}DHIS2 Import complete ({succ} synced, {errs} errors, {prog_key}).",
    )
    return {"import_stats": import_stats}


def _resolve_incremental_start_date(
    *,
    system: str,
    facility_name: str,
    facility_code: str,
    visit_type_name: str,
    start_date: str,
    end_date: Optional[str] = None,
    incremental: bool,
    ctx: JobContext,
) -> Tuple[str, Optional[str]]:
    if not incremental:
        return start_date, None
    wm = get_watermark(system, facility_code or facility_name, visit_type_name)
    if not wm or not wm.get("last_synced_at"):
        ctx.log(f"Incremental delta mode enabled: no prior watermark for {facility_code or facility_name}/{visit_type_name}; using {start_date}.")
        return start_date, None
    if int(wm.get("records_synced") or 0) <= 0:
        ctx.log(
            f"Incremental delta mode: prior watermark for {facility_code or facility_name}/{visit_type_name} "
            f"recorded 0 synced records; keeping requested start date {start_date}."
        )
        return start_date, None
    last_iso = str(wm["last_synced_at"])
    try:
        wm_dt = datetime.datetime.fromisoformat(last_iso.replace("Z", "+00:00"))
        # 1-day safety overlap prevents timezone-edge misses while idempotent upsert prevents duplicates
        effective_start_date_obj = wm_dt.date() - datetime.timedelta(days=1)
        effective_start = effective_start_date_obj.isoformat()
    except Exception:
        effective_start = last_iso[:10] or start_date
        try:
            effective_start_date_obj = datetime.date.fromisoformat(effective_start[:10])
        except Exception:
            effective_start_date_obj = None

    if end_date and effective_start_date_obj is not None:
        try:
            req_end_obj = datetime.date.fromisoformat(str(end_date).strip()[:10])
            if effective_start_date_obj > req_end_obj:
                ctx.log(
                    f"Incremental delta mode: watermark ({last_iso[:10]}) is after requested end date ({end_date}); "
                    f"keeping requested start date {start_date} for this historical window."
                )
                return start_date, None
        except Exception:
            pass

    ctx.log(f"Incremental delta mode: resuming from watermark {last_iso} (effective start={effective_start}).")
    return effective_start, last_iso


def _post_process_sync_run(
    *,
    ctx: JobContext,
    system_key: str,
    system_label: str,
    facility_name: str,
    facility_code: str,
    visit_type_name: str,
    dry_run: bool,
    incremental: bool,
    emit_fhir_bundle: bool,
    push_fhir_shr: bool = False,
    end_date: Optional[str] = None,
    work_dir: Path,
    res: Dict[str, Any],
    run_started_mono: float,
) -> None:
    export_csv = Path(res["export_csv"]) if res.get("export_csv") else None
    transformed_csv = Path(res["transformed_csv"]) if res.get("transformed_csv") else None
    import_log_csv = Path(res["import_log_csv"]) if res.get("import_log_csv") else (
        Path((res.get("dhis2_import_stats") or {}).get("log_file"))
        if (res.get("dhis2_import_stats") or {}).get("log_file")
        else None
    )
    bundle_path: Optional[Path] = None

    if (emit_fhir_bundle or push_fhir_shr) and export_csv and export_csv.is_file():
        try:
            with export_csv.open("r", encoding="utf-8-sig", newline="") as fh:
                export_rows = list(csv.DictReader(fh))
            bundle = build_fhir_r4_bundle(
                export_rows,
                facility_name=facility_name,
                facility_code=facility_code,
                program_name=visit_type_name,
                bundle_type="transaction",
                actor=f"imnid-{system_key}-sync",
            )
            val = validate_fhir_r4_bundle(bundle)
            bundle_path = write_fhir_r4_bundle(bundle, work_dir / "fhir_r4_bundle.json", facility_code=facility_code)
            ctx.artifacts["fhir_bundle"] = bundle_path.name
            res["fhir_bundle_path"] = str(bundle_path)
            res["fhir_bundle_resources"] = len(bundle.get("entry") or [])
            res["fhir_validation"] = {k: val[k] for k in ("valid", "errors", "warnings", "resource_counts")}
            ctx.log(
                f"Emitted HL7 FHIR R4 transaction Bundle ({len(bundle.get('entry') or [])} resources, "
                f"valid={val['valid']}, errors={val['errors']}) -> {bundle_path.name}"
            )
            if push_fhir_shr and not dry_run and val["valid"]:
                shr = get_fhir_shr_credentials()
                if shr.get("base_url") and "example.org" not in str(shr["base_url"]).lower():
                    from backend.modules.interop.clients.fhir_client import FhirR4Client
                    fhir_shr_client = FhirR4Client(
                        shr["base_url"],
                        username=shr.get("username") or "",
                        password=shr.get("password") or "",
                        tls_verify=shr.get("tls_verify", True),
                        external_fhir=True,
                    )
                    chunks = chunk_fhir_transaction_bundle(bundle, max_patients=25)
                    shr_resps = []
                    for ci, ch_bundle in enumerate(chunks, start=1):
                        shr_resps.append(fhir_shr_client.post_transaction_bundle(ch_bundle))
                        if len(chunks) > 1:
                            ctx.log(f"Pushed FHIR R4 transaction chunk {ci}/{len(chunks)} ({len(ch_bundle.get('entry') or [])} entries).")
                    last_resp = shr_resps[-1] if shr_resps else {}
                    res["fhir_shr_response"] = {"ok": True, "chunks": len(chunks), "resourceType": last_resp.get("resourceType", "Bundle")}
                    ctx.log(f"Pushed FHIR R4 transaction Bundle to external SHR ({shr['base_url']}).")
                else:
                    ctx.log("FHIR SHR push skipped: configure External FHIR R4 Server in Settings.", level="WARNING")
        except Exception as exc:
            ctx.log(f"Warning: FHIR R4 Bundle emission/push encountered an issue: {exc}", level="WARNING")

    import_stats = res.get("dhis2_import_stats", {}) or {}
    # In importer.py, `processed` counts succeeded rows and `row_errors` counts failed rows (mutually exclusive)
    succ = int(import_stats.get("processed", 0) or 0)
    errs = int(import_stats.get("row_errors", 0) or 0)
    rels = int(import_stats.get("relationships_linked", 0) or 0)
    duration_sec = round(time.monotonic() - run_started_mono, 3)

    if not dry_run and not ctx.is_canceled():
        if succ <= 0:
            ctx.log("Watermark unchanged: 0 records synced in this window (earlier unsynced dates remain eligible).")
        elif errs > 0:
            ctx.log(f"Watermark held: {errs} row error(s) occurred; next incremental sync will retry this window.")
        else:
            try:
                now_utc = datetime.datetime.now(datetime.timezone.utc)
                candidate_iso = now_utc.isoformat()
                if end_date:
                    try:
                        end_d = datetime.date.fromisoformat(str(end_date).strip()[:10])
                        if end_d < now_utc.date():
                            candidate_iso = f"{end_d.isoformat()}T23:59:59+00:00"
                    except Exception:
                        pass

                existing_wm = get_watermark(system_key, facility_code or facility_name, visit_type_name)
                should_upsert = True
                if existing_wm and int(existing_wm.get("records_synced") or 0) > 0 and existing_wm.get("last_synced_at"):
                    try:
                        existing_dt = datetime.datetime.fromisoformat(str(existing_wm["last_synced_at"]).replace("Z", "+00:00"))
                        candidate_dt = datetime.datetime.fromisoformat(candidate_iso.replace("Z", "+00:00"))
                        if existing_dt > candidate_dt:
                            should_upsert = False
                            ctx.log(
                                f"Watermark preserved at {existing_wm['last_synced_at']} "
                                f"(historical backfill ended {str(end_date)[:10]})."
                            )
                    except Exception:
                        pass

                if should_upsert:
                    upsert_watermark(
                        system=system_key,
                        facility_name=facility_name,
                        facility_code=facility_code,
                        visit_type=visit_type_name,
                        last_synced_at=candidate_iso,
                        last_job_id=ctx.job_id,
                        records_synced=succ,
                    )
            except Exception as exc:
                logger.warning("Failed to advance watermark: %s", exc)

    record_sync_metric(
        job_id=ctx.job_id,
        system=system_label,
        facility_name=facility_name,
        visit_type=visit_type_name,
        status="cancelled" if ctx.is_canceled() else (res.get("status") or ("completed" if errs == 0 else "completed_with_errors")),
        dry_run=dry_run,
        patients_extracted=int(res.get("patients_extracted", 0) or 0),
        transformed_rows=int(res.get("transformed_rows", 0) or 0),
        imported_ok=succ,
        row_errors=errs,
        conflicts_healed=int(import_stats.get("unsynced_values", 0) or 0),
        relationships_linked=rels,
        duration_seconds=duration_sec,
    )

    apply_post_sync_phi_policy(
        [export_csv, transformed_csv, bundle_path, import_log_csv],
        succeeded_cleanly=(errs == 0 and not ctx.is_canceled()),
        keep_for_resume=(errs > 0 or ctx.is_canceled()),
    )


def _record_stage_failure(
    *,
    ctx: JobContext,
    system_label: str,
    facility_name: str,
    visit_type_name: str,
    dry_run: bool,
    res: Dict[str, Any],
    run_started_mono: float,
    error_message: str,
    fail_count: Optional[int] = None,
) -> None:
    """Persist failed sync telemetry and quarantine/retain artifacts without advancing watermarks."""
    import_stats = (res or {}).get("dhis2_import_stats", {}) or {}
    succ = int(import_stats.get("processed", 0) or 0)
    errs = int(import_stats.get("row_errors", 0) or 0)
    if fail_count is not None:
        errs = max(errs, int(fail_count))
    elif errs == 0:
        errs = 1

    if not dry_run:
        chk = load_sync_checkpoint()
        chk["status"] = "cancelled" if ctx.is_canceled() else "failed"
        chk["error"] = error_message
        chk["message"] = error_message
        chk["updated_at"] = datetime.datetime.now().isoformat()
        save_sync_checkpoint(chk)

    record_sync_metric(
        job_id=ctx.job_id,
        system=system_label,
        facility_name=facility_name,
        visit_type=visit_type_name,
        status="cancelled" if ctx.is_canceled() else "failed",
        dry_run=dry_run,
        patients_extracted=int((res or {}).get("patients_extracted", 0) or 0),
        transformed_rows=int((res or {}).get("transformed_rows", 0) or 0),
        imported_ok=succ,
        row_errors=int(import_stats.get("row_errors", 0) or 0),
        conflicts_healed=int(import_stats.get("unsynced_values", 0) or 0),
        relationships_linked=int(import_stats.get("relationships_linked", 0) or 0),
        duration_seconds=round(time.monotonic() - run_started_mono, 3),
    )

    apply_post_sync_phi_policy(
        [
            (res or {}).get("export_csv") or "",
            (res or {}).get("transformed_csv") or "",
            (res or {}).get("import_log_csv") or import_stats.get("log_file") or "",
        ],
        succeeded_cleanly=False,
        keep_for_resume=True,
    )
    ctx.update_progress(
        progress=99,
        total=max(succ + errs, 1),
        success_count=succ,
        fail_count=errs,
        message=error_message,
    )


def _resolve_facility_dhis2_org_unit_uid(
    ncf_client: Any,
    *,
    facility_code: str,
    facility_name: str,
) -> str:
    """Resolve the exact 11-char DHIS2 Organisation Unit UID for Stage 2 NCF -> NID sync."""
    code_candidates: List[str] = []
    for raw_c in (
        facility_code,
        LEARNING_SITE_NAME_ALIASES.get(_norm_facility_key(facility_name), ""),
        FACILITY_CODES.get(str(facility_name or "").strip(), ""),
    ):
        c = str(raw_c or "").strip()
        if c and c.upper() not in {x.upper() for x in code_candidates}:
            code_candidates.append(c)

    accepted_codes_upper = {c.upper() for c in code_candidates}
    accepted_names = {_norm_facility_key(facility_name)} - {""}
    for fac_n, fac_c in FACILITIES:
        if fac_c.strip().upper() in accepted_codes_upper:
            accepted_names.add(_norm_facility_key(fac_n))
    for alias_n, alias_c in LEARNING_SITE_NAME_ALIASES.items():
        if alias_c.upper() in accepted_codes_upper:
            accepted_names.add(alias_n)

    # 1. Live lookup on the target DHIS2 instance by code
    for cand_code in code_candidates:
        data = ncf_client.get(
            "organisationUnits.json",
            {"filter": f"code:ilike:{cand_code}", "fields": "id,code,name", "paging": "false"},
        )
        for ou in data.get("organisationUnits", []) or []:
            if str(ou.get("code") or "").strip().upper() == cand_code.upper() and ou.get("id"):
                return str(ou["id"]).strip()

    # 2. Live lookup on the target DHIS2 instance by name / alias
    tried_names: set = set()
    for cand_name in [facility_name] + [k for k, v in LEARNING_SITE_NAME_ALIASES.items() if v.upper() in accepted_codes_upper]:
        clean_n = str(cand_name or "").strip()
        if not clean_n or clean_n.lower() in tried_names:
            continue
        tried_names.add(clean_n.lower())
        data = ncf_client.get(
            "organisationUnits.json",
            {"filter": f"name:ilike:{clean_n}", "fields": "id,code,name", "paging": "false"},
        )
        for ou in data.get("organisationUnits", []) or []:
            ou_code_u = str(ou.get("code") or "").strip().upper()
            ou_name_n = _norm_facility_key(str(ou.get("name") or ""))
            if ou.get("id") and (ou_code_u in accepted_codes_upper or ou_name_n in accepted_names):
                return str(ou["id"]).strip()

    # 3. Registry or bundled metadata fallback verified against target DHIS2
    fallback_uids: List[str] = []
    try:
        from backend.modules.interop.facility_registry import resolve_facility_org_unit_id

        for key in [facility_code, facility_name]:
            uid = str(resolve_facility_org_unit_id(key or "") or "").strip()
            if uid and uid not in fallback_uids:
                fallback_uids.append(uid)
    except Exception:
        pass

    meta_file = RESOURCES_DIR / "metadata.json"
    if meta_file.is_file():
        try:
            meta = json.loads(meta_file.read_text(encoding="utf-8"))
            for ou in meta.get("organisationUnits", []) or []:
                ou_id = str(ou.get("id") or "").strip()
                ou_code_u = str(ou.get("code") or "").strip().upper()
                ou_name_n = _norm_facility_key(str(ou.get("name") or ""))
                if ou_id and (ou_code_u in accepted_codes_upper or ou_name_n in accepted_names):
                    if ou_id not in fallback_uids:
                        fallback_uids.append(ou_id)
        except Exception:
            pass

    for uid in fallback_uids:
        try:
            verify_ou = ncf_client.get(f"organisationUnits/{uid}.json", {"fields": "id,code,name"})
            if verify_ou and verify_ou.get("id"):
                return str(verify_ou["id"]).strip()
        except Exception as exc:
            resp = getattr(exc, "response", None)
            if resp is not None and getattr(resp, "status_code", None) == 404:
                continue
            raise

    raise RuntimeError(
        f"Could not resolve DHIS2 Organisation Unit UID for Learning Site '{facility_name}' "
        f"({facility_code or 'no code'}); refusing unbounded NCF -> NID sync."
    )


def _run_emr_to_nid_stage(
    *,
    ctx: JobContext,
    facility_name: str,
    facility_code: str,
    start_date: str,
    end_date: str,
    dhis2_url: str,
    dhis2_username: str,
    dhis2_password: str,
    dhis2_tls_verify: Any,
    dry_run: bool,
    work_dir: Path,
) -> Dict[str, Any]:
    """Execute Stage 2 (NCF -> NID) scoped to the Learning Site facility & sync window."""
    from backend.modules.data_management import ncf_nid_sync as _ncf_nid_mod

    ctx.log(f"Stage 2/2 (NCF -> NID): Resolving DHIS2 Organisation Unit for '{facility_name}' ({facility_code})...")
    ctx.update_progress(85, 100, f"Stage 2/2: Connecting to DHIS2 for NCF -> NID ({facility_code or facility_name})...")

    clean_server = str(dhis2_url or "").strip().rstrip("/")
    if clean_server.lower().endswith("/api"):
        clean_server = clean_server[:-4].rstrip("/")

    target_key = _infer_dhis2_target(dhis2_url)
    dhis2_creds = get_dhis2_credentials(target_key)
    effective_tls = dhis2_tls_verify if dhis2_tls_verify is not None else dhis2_creds.get("tls_verify", True)
    verify_val = resolve_tls_verify(
        verify_tls=effective_tls,
        ca_cert_pem=dhis2_creds.get("ca_cert_pem") or None,
        system="dhis2",
    )

    ncf_client = _ncf_nid_mod.DHIS2Client(server=clean_server, username=dhis2_username, password=dhis2_password)
    if hasattr(ncf_client, "session") and ncf_client.session is not None:
        ncf_client.session.verify = verify_val

    ou_uid = _resolve_facility_dhis2_org_unit_uid(
        ncf_client,
        facility_code=facility_code,
        facility_name=facility_name,
    )
    ctx.log(
        f"Stage 2/2 (NCF -> NID): Syncing OU={ou_uid} ({facility_name}), "
        f"window={str(start_date)[:10]}..{str(end_date)[:10]}, dry_run={dry_run}..."
    )

    class _Stage2LogHandler(logging.Handler):
        def emit(self, record):
            try:
                ctx.log(self.format(record))
            except Exception:
                pass

    log_handler = _Stage2LogHandler()
    log_handler.setFormatter(logging.Formatter("%(asctime)s [NCF->NID] %(levelname)s %(message)s", datefmt="%H:%M:%S"))
    sync_logger = logging.getLogger("backend.modules.data_management.ncf_nid_sync")
    old_level = sync_logger.level
    sync_logger.setLevel(logging.INFO)
    sync_logger.addHandler(log_handler)

    def _on_stage2_progress(pct: int, msg: str, counters: dict) -> None:
        mapped_pct = 86 + int(round((min(max(float(pct), 0.0), 100.0) / 100.0) * 13.0))
        ctx.update_progress(
            progress=min(mapped_pct, 99),
            total=max(int(counters.get("updated", 0)) + int(counters.get("created", 0)) + int(counters.get("skipped", 0)) + int(counters.get("errors", 0)), 1),
            message=f"Stage 2/2 (NCF -> NID): {msg}",
            log_update=False,
        )

    try:
        nid_res = _ncf_nid_mod.sync_all(
            client=ncf_client,
            ou=ou_uid,
            start_date=str(start_date or "")[:10] or None,
            end_date=str(end_date or "")[:10] or None,
            dry_run=dry_run,
            progress_callback=_on_stage2_progress,
            stop_check=lambda: ctx.is_canceled(),
        )
    finally:
        sync_logger.removeHandler(log_handler)
        sync_logger.setLevel(old_level)

    report_path = work_dir / f"ncf_nid_sync_{ctx.job_id}.json"
    report_path.write_text(
        json.dumps(
            {
                "job_id": ctx.job_id,
                "completed_at": datetime.datetime.now().isoformat(),
                "dry_run": dry_run,
                "facility_name": facility_name,
                "facility_code": facility_code,
                "org_unit_id": ou_uid,
                "start_date": str(start_date or "")[:10],
                "end_date": str(end_date or "")[:10],
                "result": nid_res,
            },
            indent=2,
            default=str,
        ),
        encoding="utf-8",
    )
    ctx.artifacts["ncf_to_nid_report"] = report_path.name

    nid_stats = dict(nid_res or {})
    nid_stats["org_unit_id"] = ou_uid
    ctx.meta["ncf_to_nid_stats"] = nid_stats

    nid_errs = int(nid_stats.get("errors", 0) or 0)
    if ctx.is_canceled():
        raise RuntimeError("Stage 2 (NCF -> NID) cancelled by operator.")
    if nid_errs > 0:
        raise RuntimeError(f"Stage 2 (NCF -> NID) failed with {nid_errs} error(s).")
    return nid_stats


def _finalize_pipeline_run(
    *,
    ctx: JobContext,
    system_key: str,
    system_label: str,
    short_label: str,
    facility_name: str,
    facility_code: str,
    visit_type_name: str,
    dry_run: bool,
    incremental: bool,
    emit_fhir_bundle: bool,
    push_fhir_shr: bool,
    effective_start_date: str,
    end_date: str,
    dhis2_url: str,
    dhis2_username: str,
    dhis2_password: str,
    dhis2_tls_verify: Any,
    work_dir: Path,
    res: Dict[str, Any],
    run_started_mono: float,
    neonatal_target: str,
) -> Dict[str, Any]:
    """Post-process Stage 1 and, when neonatal_target == 'nid', chain Stage 2 (NCF -> NID)."""
    import_stats = res.get("dhis2_import_stats", {}) or {}
    succ = int(import_stats.get("processed", 0) or 0)
    errs = int(import_stats.get("row_errors", 0) or 0)

    if neonatal_target == "nid":
        stage1_status = str(res.get("status") or "").strip().lower()
        if ctx.is_canceled() or stage1_status in ("failed", "interrupted", "cancelled") or errs > 0:
            fail_reason = (
                "Sync cancelled during Stage 1 (EMR -> NCF); Stage 2 (NCF -> NID) skipped."
                if ctx.is_canceled()
                else f"Stage 1 (EMR -> NCF) failed with {errs} row error(s); Stage 2 (NCF -> NID) aborted."
            )
            _record_stage_failure(
                ctx=ctx,
                system_label=system_label,
                facility_name=facility_name,
                visit_type_name=visit_type_name,
                dry_run=dry_run,
                res=res,
                run_started_mono=run_started_mono,
                error_message=fail_reason,
                fail_count=max(errs, 1),
            )
            try:
                from backend.modules.interop.scheduler import sync_schedule_last_status
                sync_schedule_last_status(ctx.job_id, "canceled" if ctx.is_canceled() else "failed")
            except Exception:
                pass
            raise RuntimeError(fail_reason)

        try:
            nid_stats = _run_emr_to_nid_stage(
                ctx=ctx,
                facility_name=facility_name,
                facility_code=facility_code,
                start_date=effective_start_date,
                end_date=end_date,
                dhis2_url=dhis2_url,
                dhis2_username=dhis2_username,
                dhis2_password=dhis2_password,
                dhis2_tls_verify=dhis2_tls_verify,
                dry_run=dry_run,
                work_dir=work_dir,
            )
        except Exception as exc:
            _record_stage_failure(
                ctx=ctx,
                system_label=system_label,
                facility_name=facility_name,
                visit_type_name=visit_type_name,
                dry_run=dry_run,
                res=res,
                run_started_mono=run_started_mono,
                error_message=str(exc),
                fail_count=max(int((ctx.meta.get("ncf_to_nid_stats") or {}).get("errors", 0) or 0), 1),
            )
            try:
                from backend.modules.interop.scheduler import sync_schedule_last_status
                sync_schedule_last_status(ctx.job_id, "canceled" if ctx.is_canceled() else "failed")
            except Exception:
                pass
            raise

        res["ncf_to_nid_stats"] = nid_stats
        res["neonatal_target"] = "nid"

    _post_process_sync_run(
        ctx=ctx,
        system_key=system_key,
        system_label=system_label,
        facility_name=facility_name,
        facility_code=facility_code,
        visit_type_name=visit_type_name,
        dry_run=dry_run,
        incremental=incremental,
        emit_fhir_bundle=emit_fhir_bundle,
        push_fhir_shr=push_fhir_shr,
        end_date=end_date,
        work_dir=work_dir,
        res=res,
        run_started_mono=run_started_mono,
    )

    total_attempted = succ + errs
    if neonatal_target == "nid":
        nid_s = res.get("ncf_to_nid_stats") or {}
        nid_c = int(nid_s.get("created", 0) or 0)
        nid_u = int(nid_s.get("updated", 0) or 0)
        nid_k = int(nid_s.get("skipped", 0) or 0)
        completion_msg = (
            f"{'[DRY RUN] ' if dry_run else ''}{short_label} EMR -> NID Sync Completed "
            f"(EMR->NCF: {succ} processed; NCF->NID: {nid_c} created, {nid_u} updated, {nid_k} skipped)."
        )
    else:
        completion_msg = f"{short_label} Direct Sync Completed ({succ} processed, {errs} errors)."

    ctx.update_progress(
        progress=100,
        total=total_attempted or 100,
        success_count=succ,
        fail_count=errs,
        message=completion_msg,
    )
    try:
        from backend.modules.interop.scheduler import _derive_effective_job_status, sync_schedule_last_status
        sync_schedule_last_status(ctx.job_id, _derive_effective_job_status("completed", succ, errs))
    except Exception:
        pass
    return res


def run_bahmni_pipeline_worker(
    ctx: JobContext,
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
    dry_run: bool = False,
    output_dir: Optional[str] = None,
    export_filename: Optional[str] = None,
    transform_filename: Optional[str] = None,
    mapping_path: Optional[str] = None,
    dict_path: Optional[str] = None,
    value_mapping_path: Optional[str] = None,
    mapping_mode: str = "upload",
    use_tracker_api: bool = True,
    batch_size: int = 50,
    atomic_mode: str = "OBJECT",
    emr_tls_verify=None,
    dhis2_tls_verify=None,
    incremental: bool = False,
    emit_fhir_bundle: bool = False,
    push_fhir_shr: bool = False,
    neonatal_target: str = "ncf",
    visit_type_names: Optional[List[str]] = None,
) -> Dict[str, Any]:
    from backend.modules.interop.config import (
        determine_program_from_visit_types,
        format_visit_type_label,
        normalize_visit_type_names,
    )

    run_started_mono = time.monotonic()
    selected_vtypes = normalize_visit_type_names(
        visit_type_name=visit_type_name,
        visit_type_names=visit_type_names,
    )
    if not selected_vtypes:
        raise ValueError("Please select at least one visit type.")
    visit_type_label = format_visit_type_label(visit_type_names=selected_vtypes)
    norm_neonatal_target = validate_neonatal_target_for_run(
        neonatal_target,
        facility_code=facility_code,
        facility_name=facility_name,
        visit_type_name=visit_type_label,
        visit_type_names=selected_vtypes,
    )
    use_sys = str(mapping_mode or "").strip().lower() == "system"
    effective_start_date, _wm_iso = _resolve_incremental_start_date(
        system="bahmni",
        facility_name=facility_name,
        facility_code=facility_code,
        visit_type_name=visit_type_label,
        start_date=start_date,
        end_date=end_date,
        incremental=incremental,
        ctx=ctx,
    )
    ctx.log(f"Starting Bahmni direct sync for visit type '{visit_type_label}' ({effective_start_date} to {end_date})")
    ctx.update_progress(2, 100, "Initializing Bahmni sync pipeline...")

    work_dir = resolve_safe_output_dir(output_dir, settings.exports_dir / f"job_{ctx.job_id}", ctx=ctx)
    checkpoint_file = get_checkpoint_path()

    if not use_sys and not value_mapping_path:
        inferred_prog = determine_program_from_visit_types(visit_type_names=selected_vtypes)
        expected_val_name = (
            "EMR-DHIS2 Tracker Maternal Value Mappings.csv" if inferred_prog == MATERNAL_PROGRAM
            else "EMR-DHIS2 Tracker Neonatal Value Mappings.csv"
        )
        storage_file = get_mappings_storage_dir() / expected_val_name
        if storage_file.is_file():
            value_mapping_path = str(storage_file)

    initial_checkpoint = {
        "job_id": ctx.job_id,
        "status": "in_progress",
        "system": "Bahmni (OpenMRS 2.x)",
        "system_key": "bahmni",
        "use_system_mapping": bool(use_sys),
        "mapping_path": str(resolve_optional_file(mapping_path) or "") if not use_sys else "",
        "dict_path": str(resolve_optional_file(dict_path) or "") if not use_sys else "",
        "value_mapping_path": str(resolve_optional_file(value_mapping_path) or "") if not use_sys else "",
        "dhis2_url": dhis2_url,
        "dhis2_target": _infer_dhis2_target(dhis2_url),
        "facility_name": facility_name,
        "facility_code": facility_code,
        "visit_type": visit_type_label,
        "visit_type_names": selected_vtypes,
        "start_date": effective_start_date,
        "end_date": end_date,
        "patients_extracted": 0,
        "transformed_rows": 0,
        "dhis2_import_stats": {},
        "artifacts": {"work_dir": str(work_dir)},
        "updated_at": datetime.datetime.now().isoformat(),
        "can_resume": False,
        "message": "Step 1/3: Extracting patients from Bahmni...",
    }
    if not dry_run:
        save_sync_checkpoint(initial_checkpoint)

    def _on_bahmni_sync_progress(pct, total, msg, succ=None, errs=None):
        ctx.update_progress(
            progress=pct,
            total=total,
            message=msg,
            success_count=succ,
            fail_count=errs,
            log_update=False,
        )

    try:
        res = run_bahmni_sync(
            emr_base_url=emr_base_url,
            emr_username=emr_username,
            emr_password=emr_password,
            facility_name=facility_name,
            facility_code=facility_code,
            visit_type_name=visit_type_label,
            visit_type_names=selected_vtypes,
            start_date=effective_start_date,
            end_date=end_date,
            dhis2_url=dhis2_url,
            dhis2_username=dhis2_username,
            dhis2_password=dhis2_password,
            mapping_path=None if use_sys else resolve_optional_file(mapping_path),
            dict_path=None if use_sys else resolve_optional_file(dict_path),
            value_mapping_path=None if use_sys else resolve_optional_file(value_mapping_path),
            use_system_mapping=use_sys,
            output_dir=work_dir,
            checkpoint_file=checkpoint_file,
            dry_run=dry_run,
            log_callback=lambda msg: ctx.log(msg),
            progress_callback=_on_bahmni_sync_progress,
            job_id=ctx.job_id,
            cancel_event=ctx.cancel_event,
            use_tracker_api=use_tracker_api,
            batch_size=batch_size,
            atomic_mode=atomic_mode,
            emr_tls_verify=emr_tls_verify if emr_tls_verify is not None else get_emr_credentials("bahmni").get("tls_verify", True),
            dhis2_tls_verify=dhis2_tls_verify if dhis2_tls_verify is not None else get_dhis2_credentials(_infer_dhis2_target(dhis2_url)).get("tls_verify", True),
        )
    except Exception as exc:
        if not dry_run:
            chk = load_sync_checkpoint()
            chk["status"] = "cancelled" if ctx.is_canceled() else "interrupted"
            chk["error"] = str(exc)
            chk["message"] = "Sync cancelled by operator" if ctx.is_canceled() else f"Sync interrupted: {exc}"
            chk["updated_at"] = datetime.datetime.now().isoformat()
            save_sync_checkpoint(chk)
        record_sync_metric(
            job_id=ctx.job_id,
            system="Bahmni (OpenMRS 2.x)",
            facility_name=facility_name,
            visit_type=visit_type_label,
            status="cancelled" if ctx.is_canceled() else "failed",
            dry_run=dry_run,
            duration_seconds=round(time.monotonic() - run_started_mono, 3),
        )
        try:
            from backend.modules.interop.scheduler import sync_schedule_last_status
            sync_schedule_last_status(ctx.job_id, "canceled" if ctx.is_canceled() else "failed")
        except Exception:
            pass
        raise

    if ctx.is_canceled() and not dry_run:
        chk = load_sync_checkpoint()
        chk["status"] = "cancelled"
        chk["message"] = "Sync cancelled by operator"
        chk["updated_at"] = datetime.datetime.now().isoformat()
        save_sync_checkpoint(chk)

    if res.get("export_csv"):
        ctx.artifacts["export_file"] = Path(res["export_csv"]).name
    if res.get("transformed_csv"):
        ctx.artifacts["output_file"] = Path(res["transformed_csv"]).name
        ctx.set_result_file(Path(res["transformed_csv"]).name)
    log_csv = res.get("import_log_csv") or (res.get("dhis2_import_stats") or {}).get("log_file")
    if log_csv and Path(log_csv).is_file() and Path(log_csv).stat().st_size > 0:
        ctx.artifacts["import_log"] = Path(log_csv).name

    return _finalize_pipeline_run(
        ctx=ctx,
        system_key="bahmni",
        system_label="Bahmni (OpenMRS 2.x)",
        short_label="Bahmni",
        facility_name=facility_name,
        facility_code=facility_code,
        visit_type_name=visit_type_label,
        dry_run=dry_run,
        incremental=incremental,
        emit_fhir_bundle=emit_fhir_bundle,
        push_fhir_shr=push_fhir_shr,
        effective_start_date=effective_start_date,
        end_date=end_date,
        dhis2_url=dhis2_url,
        dhis2_username=dhis2_username,
        dhis2_password=dhis2_password,
        dhis2_tls_verify=dhis2_tls_verify,
        work_dir=work_dir,
        res=res,
        run_started_mono=run_started_mono,
        neonatal_target=norm_neonatal_target,
    )


# ==============================================================================
# OpenMRS 3 Workflows: 1. Export, 2. Transform, 3. Import, 4. Sync
# ==============================================================================
def run_o3_export_worker(
    ctx: JobContext,
    emr_base_url: str,
    emr_username: str,
    emr_password: str,
    facility_name: str,
    facility_code: str,
    visit_type_name: str,
    start_date: str,
    end_date: str,
    output_dir: Optional[str] = None,
    filename: Optional[str] = None,
    extraction_mode: str = "auto",
    output_format: str = "csv",
) -> Dict[str, Any]:
    out_dir = resolve_safe_output_dir(output_dir, settings.exports_dir, ctx=ctx)
    raw_stem = Path(filename.strip()).stem if filename and filename.strip() else f"openmrs3_export_{sanitize_filename(visit_type_name)}_{ctx.job_id}"
    raw_stem = raw_stem[:-5] if raw_stem.lower().endswith(".fhir") else raw_stem
    out_path = out_dir / f"{raw_stem}.csv"

    ctx.log(f"Connecting to OpenMRS 3 at {emr_base_url} (mode={extraction_mode}, output_format={output_format})...")
    ctx.update_progress(5, 100, "Connecting to OpenMRS 3...")
    emr_tls = get_emr_credentials("o3").get("tls_verify", True)
    api = create_o3_api(emr_base_url, emr_username, emr_password, tls_verify=emr_tls)
    visit_types = api.get_visit_types()

    ctx.update_progress(12, 100, f"Loading O3 patients for '{visit_type_name}'...")
    output_path, program_val, count = run_o3_export(
        api=api,
        visit_types=visit_types,
        visit_type_name=visit_type_name,
        facility_name=facility_name,
        facility_code=facility_code,
        start_date=start_date,
        end_date=end_date,
        output_path=out_path,
        log_callback=lambda msg: ctx.log(msg),
        progress_callback=lambda done, total, msg: ctx.set_step_progress(done, total, 15, 95, msg),
        extraction_mode=extraction_mode,
        cancel_event=ctx.cancel_event,
    )

    pkg = _emit_fhir_export_package(
        ctx=ctx,
        csv_path=out_path,
        out_dir=out_dir,
        base_stem=raw_stem,
        facility_name=facility_name,
        facility_code=facility_code or FACILITY_CODES.get(facility_name.strip(), ""),
        program_name=visit_type_name,
        output_format=output_format,
    )
    if pkg.get("format") == "csv":
        ctx.artifacts["output_file"] = out_path.name
        ctx.set_result_file(out_path.name)
    ctx.log(f"Export complete. {count} O3 patient rows written to {pkg['filename']} (format={pkg['format']})")
    ctx.update_progress(
        progress=100,
        total=count,
        success_count=count,
        message=f"Export complete ({count} patients, {visit_type_name}, {pkg['format']}).",
    )
    return {**pkg, "rows": count}


def run_o3_transform_worker(
    ctx: JobContext,
    input_csv_path: str,
    output_dir: Optional[str] = None,
    filename: Optional[str] = None,
    custom_mapping: Optional[str] = None,
    custom_dict: Optional[str] = None,
    custom_value: Optional[str] = None,
    output_format: str = "csv",
) -> Dict[str, Any]:
    in_path = Path(input_csv_path)
    if not in_path.is_file():
        cand = settings.uploads_dir / input_csv_path
        if cand.is_file():
            in_path = cand
        else:
            cand2 = settings.exports_dir / input_csv_path
            if cand2.is_file():
                in_path = cand2
            else:
                raise FileNotFoundError(f"Input O3 file not found: {input_csv_path}")

    out_dir = resolve_safe_output_dir(output_dir, settings.exports_dir, ctx=ctx)
    raw_stem = Path(filename.strip()).stem if filename and filename.strip() else f"dhis2_tracker_import_o3_{ctx.job_id}"
    raw_stem = raw_stem[:-6] if raw_stem.lower().endswith(".dhis2") else raw_stem
    out_path = out_dir / f"{raw_stem}.csv"

    ctx.log(f"Transforming O3 input: {in_path.name} -> {raw_stem} (output_format={output_format})")
    ctx.update_progress(10, 100, "Reading O3 input (FHIR R4 Bundle JSON or CSV)...")

    readable_csv, tmp_cleanup = _resolve_transform_input_to_csv(in_path, ctx)
    resolved_value_file = resolve_optional_file(custom_value)
    if not resolved_value_file or not resolved_value_file.is_file():
        o3_val = Path(get_mappings_storage_dir() / "EMR-DHIS2 Tracker O3 Value Mappings.csv")
        resolved_value_file = o3_val if o3_val.is_file() else None
    try:
        output_path, row_count, counts, missing = run_o3_transform(
            input_path=readable_csv,
            output_path=out_path,
            custom_mapping=resolve_optional_file(custom_mapping),
            custom_dict=resolve_optional_file(custom_dict),
            custom_value=resolved_value_file,
            log_callback=lambda msg: ctx.log(msg),
            progress_callback=lambda done, total, msg: ctx.set_step_progress(done, total, 15, 96, msg),
            job_id=ctx.job_id,
            cancel_event=ctx.cancel_event,
        )
    finally:
        if tmp_cleanup and tmp_cleanup.is_file():
            tmp_cleanup.unlink(missing_ok=True)

    out_pkg = _emit_dhis2_transform_outputs(
        ctx=ctx,
        csv_path=out_path,
        out_dir=out_dir,
        base_stem=raw_stem,
        output_format=output_format,
    )
    ctx.log(f"O3 Transformation complete. {row_count} row(s) written to {out_pkg['filename']}.")
    ctx.update_progress(100, 100, f"Transform complete ({row_count} rows).")
    return {
        **out_pkg,
        "rows": row_count,
        "counts": counts,
        "missing_fields": missing,
    }


def run_o3_import_worker(
    ctx: JobContext,
    dhis2_url: str,
    dhis2_username: str,
    dhis2_password: str,
    input_csv_path: str,
    dry_run: bool = False,
    use_tracker_api: bool = True,
    batch_size: int = 50,
    atomic_mode: str = "OBJECT",
    dhis2_tls_verify=None,
) -> Dict[str, Any]:
    in_path = Path(input_csv_path)
    if not in_path.is_file():
        cand = settings.uploads_dir / input_csv_path
        if cand.is_file():
            in_path = cand
        else:
            cand2 = settings.exports_dir / input_csv_path
            if cand2.is_file():
                in_path = cand2
            else:
                raise FileNotFoundError(f"Input transformed file not found: {input_csv_path}")

    ctx.log(f"Starting DHIS2 import from {in_path.name} to {dhis2_url} (dry_run={dry_run}, tracker_api={use_tracker_api})...")
    ctx.update_progress(10, 100, "Connecting to DHIS2 Tracker...")

    readable_csv, tmp_cleanup = _resolve_import_input_to_csv(in_path, ctx)
    o3_prog_label = ""
    log_path = in_path.with_name(f"dhis2_import_log_{ctx.job_id}.csv")
    try:
        try:
            with readable_csv.open("r", newline="", encoding="utf-8-sig") as fh:
                first_row = next(csv.DictReader(fh), {}) or {}
                o3_prog_label = str(first_row.get("program") or "")
        except Exception:
            pass
        import_stats = run_o3_import(
            input_path=readable_csv,
            dhis2_url=dhis2_url,
            dhis2_username=dhis2_username,
            dhis2_password=dhis2_password,
            log_path=log_path,
            dry_run=dry_run,
            log_callback=lambda msg: ctx.log(msg),
            progress_callback=lambda done, total, msg, succ=0, errs=0: ctx.set_step_progress(
                done, total, 10, 99, msg, success_count=succ, fail_count=errs
            ),
            use_tracker_api=use_tracker_api,
            batch_size=batch_size,
            atomic_mode=atomic_mode,
            tls_verify=dhis2_tls_verify if dhis2_tls_verify is not None else get_dhis2_credentials(_infer_dhis2_target(dhis2_url)).get("tls_verify", True),
            checkpoint_file=None if dry_run else get_checkpoint_path(),
            checkpoint_key=ctx.job_id,
            cancel_event=ctx.cancel_event,
        )
    finally:
        if tmp_cleanup and tmp_cleanup.is_file():
            tmp_cleanup.unlink(missing_ok=True)

    if log_path.is_file() and log_path.stat().st_size > 0:
        ctx.artifacts["import_log"] = log_path.name

    errs = int(import_stats.get("row_errors", 0) or 0)
    succ = int(import_stats.get("processed", 0) or 0)
    total_attempted = succ + errs
    ctx.log(
        f"DHIS2 Import finished: {succ} synced, "
        f"{import_stats.get('created_entities', 0)} created, "
        f"{import_stats.get('updated_entities', 0)} updated, "
        f"{import_stats.get('created_enrollments', 0)} enrollments, "
        f"{import_stats.get('upserted_events', 0)} events upserted, "
        f"{errs} row errors."
    )
    dry_prefix = "[DRY RUN] " if dry_run else ""
    prog_suffix = f", {o3_prog_label}" if o3_prog_label else ""
    ctx.update_progress(
        progress=100,
        total=total_attempted,
        success_count=succ,
        fail_count=errs,
        message=f"{dry_prefix}DHIS2 Import complete ({succ} synced, {errs} errors{prog_suffix}).",
    )
    return {"import_stats": import_stats}


def run_o3_pipeline_worker(
    ctx: JobContext,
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
    dry_run: bool = False,
    output_dir: Optional[str] = None,
    export_filename: Optional[str] = None,
    transform_filename: Optional[str] = None,
    mapping_path: Optional[str] = None,
    dict_path: Optional[str] = None,
    value_mapping_path: Optional[str] = None,
    extraction_mode: str = "auto",
    use_tracker_api: bool = True,
    batch_size: int = 50,
    atomic_mode: str = "OBJECT",
    emr_tls_verify=None,
    dhis2_tls_verify=None,
    incremental: bool = False,
    emit_fhir_bundle: bool = False,
    push_fhir_shr: bool = False,
    neonatal_target: str = "ncf",
) -> Dict[str, Any]:
    run_started_mono = time.monotonic()
    norm_neonatal_target = validate_neonatal_target_for_run(
        neonatal_target,
        facility_code=facility_code,
        facility_name=facility_name,
        visit_type_name=visit_type_name,
    )
    effective_start_date, _wm_iso = _resolve_incremental_start_date(
        system="o3",
        facility_name=facility_name,
        facility_code=facility_code,
        visit_type_name=visit_type_name,
        start_date=start_date,
        end_date=end_date,
        incremental=incremental,
        ctx=ctx,
    )
    ctx.log(f"Starting OpenMRS 3 direct sync for visit type '{visit_type_name}' ({effective_start_date} to {end_date})")
    ctx.update_progress(2, 100, "Initializing OpenMRS 3 sync pipeline...")

    work_dir = resolve_safe_output_dir(output_dir, settings.exports_dir / f"job_{ctx.job_id}", ctx=ctx)
    checkpoint_file = get_checkpoint_path()

    custom_map = resolve_optional_file(mapping_path)
    custom_dict_p = resolve_optional_file(dict_path)
    custom_val = resolve_optional_file(value_mapping_path)
    if not custom_val or not custom_val.is_file():
        o3_val = Path(get_mappings_storage_dir() / "EMR-DHIS2 Tracker O3 Value Mappings.csv")
        custom_val = o3_val if o3_val.is_file() else None

    initial_checkpoint = {
        "job_id": ctx.job_id,
        "status": "in_progress",
        "system": "OpenMRS 3.x (O3)",
        "system_key": "o3",
        "mapping_path": str(custom_map) if custom_map else "",
        "dict_path": str(custom_dict_p) if custom_dict_p else "",
        "value_mapping_path": str(custom_val) if custom_val else "",
        "dhis2_url": dhis2_url,
        "dhis2_target": _infer_dhis2_target(dhis2_url),
        "facility_name": facility_name,
        "facility_code": facility_code,
        "visit_type": visit_type_name,
        "start_date": effective_start_date,
        "end_date": end_date,
        "patients_extracted": 0,
        "transformed_rows": 0,
        "dhis2_import_stats": {},
        "artifacts": {"work_dir": str(work_dir)},
        "updated_at": datetime.datetime.now().isoformat(),
        "can_resume": False,
        "message": "Step 1/3: Extracting patients from OpenMRS 3...",
    }
    if not dry_run:
        save_sync_checkpoint(initial_checkpoint)

    def _on_o3_sync_progress(pct, total, msg, succ=None, errs=None):
        ctx.update_progress(
            progress=pct,
            total=total,
            message=msg,
            success_count=succ,
            fail_count=errs,
            log_update=False,
        )

    try:
        res = run_o3_sync(
            emr_base_url=emr_base_url,
            emr_username=emr_username,
            emr_password=emr_password,
            facility_name=facility_name,
            facility_code=facility_code,
            visit_type_name=visit_type_name,
            start_date=effective_start_date,
            end_date=end_date,
            dhis2_url=dhis2_url,
            dhis2_username=dhis2_username,
            dhis2_password=dhis2_password,
            custom_mapping=custom_map,
            custom_dict=custom_dict_p,
            custom_value=custom_val,
            output_dir=work_dir,
            checkpoint_file=checkpoint_file,
            dry_run=dry_run,
            log_callback=lambda msg: ctx.log(msg),
            progress_callback=_on_o3_sync_progress,
            job_id=ctx.job_id,
            cancel_event=ctx.cancel_event,
            extraction_mode=extraction_mode,
            use_tracker_api=use_tracker_api,
            batch_size=batch_size,
            atomic_mode=atomic_mode,
            emr_tls_verify=emr_tls_verify if emr_tls_verify is not None else get_emr_credentials("o3").get("tls_verify", True),
            dhis2_tls_verify=dhis2_tls_verify if dhis2_tls_verify is not None else get_dhis2_credentials(_infer_dhis2_target(dhis2_url)).get("tls_verify", True),
        )
    except Exception as exc:
        if not dry_run:
            chk = load_sync_checkpoint()
            chk["status"] = "cancelled" if ctx.is_canceled() else "interrupted"
            chk["error"] = str(exc)
            chk["message"] = "Sync cancelled by operator" if ctx.is_canceled() else f"Sync interrupted: {exc}"
            chk["updated_at"] = datetime.datetime.now().isoformat()
            save_sync_checkpoint(chk)
        record_sync_metric(
            job_id=ctx.job_id,
            system="OpenMRS 3.x (O3)",
            facility_name=facility_name,
            visit_type=visit_type_name,
            status="cancelled" if ctx.is_canceled() else "failed",
            dry_run=dry_run,
            duration_seconds=round(time.monotonic() - run_started_mono, 3),
        )
        try:
            from backend.modules.interop.scheduler import sync_schedule_last_status
            sync_schedule_last_status(ctx.job_id, "canceled" if ctx.is_canceled() else "failed")
        except Exception:
            pass
        raise

    if ctx.is_canceled() and not dry_run:
        chk = load_sync_checkpoint()
        chk["status"] = "cancelled"
        chk["message"] = "Sync cancelled by operator"
        chk["updated_at"] = datetime.datetime.now().isoformat()
        save_sync_checkpoint(chk)

    if res.get("export_csv"):
        ctx.artifacts["export_file"] = Path(res["export_csv"]).name
    if res.get("transformed_csv"):
        ctx.artifacts["output_file"] = Path(res["transformed_csv"]).name
        ctx.set_result_file(Path(res["transformed_csv"]).name)
    log_csv = res.get("import_log_csv") or (res.get("dhis2_import_stats") or {}).get("log_file")
    if log_csv and Path(log_csv).is_file() and Path(log_csv).stat().st_size > 0:
        ctx.artifacts["import_log"] = Path(log_csv).name

    return _finalize_pipeline_run(
        ctx=ctx,
        system_key="o3",
        system_label="OpenMRS 3.x (O3)",
        short_label="OpenMRS 3",
        facility_name=facility_name,
        facility_code=facility_code,
        visit_type_name=visit_type_name,
        dry_run=dry_run,
        incremental=incremental,
        emit_fhir_bundle=emit_fhir_bundle,
        push_fhir_shr=push_fhir_shr,
        effective_start_date=effective_start_date,
        end_date=end_date,
        dhis2_url=dhis2_url,
        dhis2_username=dhis2_username,
        dhis2_password=dhis2_password,
        dhis2_tls_verify=dhis2_tls_verify,
        work_dir=work_dir,
        res=res,
        run_started_mono=run_started_mono,
        neonatal_target=norm_neonatal_target,
    )


def run_resume_worker(
    ctx: JobContext,
    dhis2_target: Optional[str] = None,
    dhis2_url: Optional[str] = None,
    dhis2_username: Optional[str] = None,
    dhis2_password: Optional[str] = None,
    checkpoint_key: Optional[str] = None,
    use_tracker_api: bool = True,
    batch_size: int = 50,
) -> Dict[str, Any]:
    run_started_mono = time.monotonic()
    checkpoint_file = get_checkpoint_path()
    checkpoint: Optional[Dict[str, Any]] = None
    if checkpoint_key:
        checkpoint = get_checkpoint("interop", checkpoint_key)
    if not checkpoint:
        if not checkpoint_file.is_file():
            raise RuntimeError("No sync checkpoint found to resume from.")
        checkpoint = json.loads(checkpoint_file.read_text(encoding="utf-8"))

    transformed_csv = checkpoint.get("artifacts", {}).get("transformed_csv")
    if not transformed_csv or not Path(transformed_csv).is_file():
        raise RuntimeError(f"Checkpoint transformed CSV not found: {transformed_csv}")

    resolved_log = checkpoint.get("artifacts", {}).get("import_log_csv") or str(
        Path(transformed_csv).parent / "dhis2_import_value_issues.csv"
    )

    resolved_target = _infer_dhis2_target(
        dhis2_url or checkpoint.get("dhis2_url"),
        explicit_target=dhis2_target or checkpoint.get("dhis2_target"),
    )
    creds = get_dhis2_credentials(resolved_target)
    if dhis2_target:
        target_url = dhis2_url or creds["base_url"] or checkpoint.get("dhis2_url")
        target_user = dhis2_username or creds["username"] or checkpoint.get("dhis2_username")
        target_pass = dhis2_password or creds["password"] or checkpoint.get("dhis2_password")
    else:
        target_url = dhis2_url or checkpoint.get("dhis2_url") or creds["base_url"]
        target_user = dhis2_username or checkpoint.get("dhis2_username") or creds["username"]
        target_pass = dhis2_password or checkpoint.get("dhis2_password") or creds["password"]
    prior_processed = list((checkpoint.get("cursor") or {}).get("processed_keys") or [])

    # Reconstruct exact PipelineContext from persisted checkpoint metadata (O3 vs Bahmni System Mapping vs Custom)
    from backend.modules.interop.core.context import build_pipeline_context
    sys_raw = str(checkpoint.get("system_key") or checkpoint.get("system") or "bahmni").lower()
    norm_sys_key = "o3" if ("o3" in sys_raw or "openmrs 3" in sys_raw or "openmrs3" in sys_raw) else "bahmni"
    system_label = checkpoint.get("system") or ("OpenMRS 3.x (O3)" if norm_sys_key == "o3" else "Bahmni (OpenMRS 2.x)")
    prog_val = str(checkpoint.get("program") or "") or (
        determine_program_from_visit_type(str(checkpoint.get("visit_type") or "")) or MATERNAL_PROGRAM
    )
    use_sys_map = bool(checkpoint.get("use_system_mapping", False))
    chk_map = resolve_optional_file(checkpoint.get("mapping_path"))
    chk_dict = resolve_optional_file(checkpoint.get("dict_path"))
    chk_val = resolve_optional_file(checkpoint.get("value_mapping_path"))

    pipeline_ctx = build_pipeline_context(
        system=norm_sys_key,
        program_value=prog_val,
        custom_mapping=chk_map if (chk_map and chk_map.is_file() and not use_sys_map) else None,
        custom_dict=chk_dict if (chk_dict and chk_dict.is_file() and not use_sys_map) else None,
        custom_value=chk_val if (chk_val and chk_val.is_file() and not use_sys_map) else None,
        use_system_mapping=use_sys_map,
        use_tracker_api=use_tracker_api,
        batch_size=batch_size,
        tls_verify=creds.get("tls_verify", True),
        job_id=ctx.job_id,
        cancel_event=ctx.cancel_event,
    )

    orig_key = checkpoint_key or checkpoint.get("job_id") or ctx.job_id
    checkpoint["job_id"] = ctx.job_id
    checkpoint["dhis2_url"] = target_url
    checkpoint["dhis2_target"] = resolved_target
    checkpoint["status"] = "in_progress"
    checkpoint["message"] = "Resuming DHIS2 Tracker import from per-row cursor..."
    checkpoint["updated_at"] = datetime.datetime.now().isoformat()
    save_sync_checkpoint(checkpoint)
    save_checkpoint("interop", orig_key, checkpoint)

    ctx.log(
        f"Resuming {system_label} sync from {transformed_csv} into DHIS2 ({target_url}) "
        f"[skipping {len(prior_processed)} previously committed record(s)]..."
    )
    ctx.update_progress(10, 100, "Resuming DHIS2 Tracker import from per-row cursor...")

    try:
        import_stats = import_rows(
            base_url=target_url,
            username=target_user,
            password=target_pass,
            input_path=Path(transformed_csv),
            log_path=Path(resolved_log),
            log_callback=lambda msg: ctx.log(msg),
            progress_callback=lambda done, total, msg, succ=0, errs=0: ctx.set_step_progress(
                done, total, 10, 99, msg, success_count=succ, fail_count=errs
            ),
            pipeline_ctx=pipeline_ctx,
            use_tracker_api=use_tracker_api,
            batch_size=batch_size,
            tls_verify=creds.get("tls_verify", True),
            checkpoint_file=checkpoint_file,
            checkpoint_key=orig_key,
            resume_processed_keys=prior_processed,
            cancel_event=ctx.cancel_event,
        )
    except Exception as exc:
        chk = load_sync_checkpoint()
        chk["status"] = "cancelled" if ctx.is_canceled() else "interrupted"
        chk["error"] = str(exc)
        chk["message"] = "Resumption cancelled by operator" if ctx.is_canceled() else f"Resumption interrupted: {exc}"
        chk["can_resume"] = True
        chk["updated_at"] = datetime.datetime.now().isoformat()
        save_sync_checkpoint(chk)
        save_checkpoint("interop", orig_key, chk)
        raise

    checkpoint["status"] = "completed" if import_stats.get("row_errors", 0) == 0 else "completed_with_errors"
    checkpoint["dhis2_import_stats"] = import_stats
    checkpoint["cursor"] = {
        "processed_keys": import_stats.get("cursor_processed_keys", prior_processed),
        "failed_keys": import_stats.get("cursor_failed_keys", []),
    }
    checkpoint["can_resume"] = import_stats.get("row_errors", 0) > 0
    checkpoint["updated_at"] = datetime.datetime.now().isoformat()
    save_sync_checkpoint(checkpoint)
    save_checkpoint("interop", orig_key, checkpoint)

    res_summary: Dict[str, Any] = {
        "status": checkpoint["status"],
        "patients_extracted": int(checkpoint.get("patients_extracted") or 0),
        "transformed_rows": int(checkpoint.get("transformed_rows") or 0),
        "dhis2_import_stats": import_stats,
        "export_csv": (checkpoint.get("artifacts") or {}).get("export_csv"),
        "transformed_csv": transformed_csv,
        "import_log_csv": resolved_log,
    }
    _post_process_sync_run(
        ctx=ctx,
        system_key=norm_sys_key,
        system_label=system_label,
        facility_name=str(checkpoint.get("facility_name") or ""),
        facility_code=str(checkpoint.get("facility_code") or ""),
        visit_type_name=str(checkpoint.get("visit_type") or ""),
        dry_run=False,
        incremental=False,
        emit_fhir_bundle=False,
        push_fhir_shr=False,
        end_date=checkpoint.get("end_date"),
        work_dir=Path(transformed_csv).parent,
        res=res_summary,
        run_started_mono=run_started_mono,
    )

    succ = int(import_stats.get("processed", 0) or 0)
    errs = int(import_stats.get("row_errors", 0) or 0)
    ctx.update_progress(
        100,
        max(succ + errs, 1),
        f"Resumption complete: {succ} processed, {import_stats.get('resumed_skipped', 0)} already synced, {errs} errors.",
        success_count=succ,
        fail_count=errs,
    )
    return {
        "status": "resumed_success",
        "dhis2_import_stats": import_stats,
        "checkpoint": checkpoint,
    }


def load_sync_checkpoint() -> Dict[str, Any]:
    checkpoint_file = get_checkpoint_path()
    if not checkpoint_file.is_file():
        return {"status": "idle", "can_resume": False, "message": "No sync checkpoint recorded yet."}
    try:
        return json.loads(checkpoint_file.read_text(encoding="utf-8"))
    except Exception:
        return {"status": "unknown", "can_resume": False}


def save_sync_checkpoint(data: Dict[str, Any]) -> None:
    checkpoint_file = get_checkpoint_path()
    checkpoint_file.parent.mkdir(parents=True, exist_ok=True)
    data["updated_at"] = datetime.datetime.now().isoformat()
    payload = json.dumps(data, indent=2)
    with _CHECKPOINT_LOCK:
        fd, tmp_name = tempfile.mkstemp(prefix=".chk_", suffix=".tmp", dir=str(checkpoint_file.parent))
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(payload)
            os.chmod(tmp_name, 0o644)
            os.replace(tmp_name, checkpoint_file)
        except Exception:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            raise


def run_bahmni_pipeline(
    emr_base_url: str,
    emr_username: str,
    emr_password: str,
    facility_code: str,
    visit_type_name: str,
    start_date: str,
    end_date: str,
    dhis2_url: str,
    dhis2_username: str,
    dhis2_password: str,
    facility_name: str = "",
    work_dir: Optional[Path] = None,
    dry_run: bool = False,
) -> Dict[str, Any]:
    return run_bahmni_sync(
        emr_base_url=emr_base_url,
        emr_username=emr_username,
        emr_password=emr_password,
        facility_name=facility_name,
        facility_code=facility_code,
        visit_type_name=visit_type_name,
        start_date=start_date,
        end_date=end_date,
        dhis2_url=dhis2_url,
        dhis2_username=dhis2_username,
        dhis2_password=dhis2_password,
        output_dir=work_dir,
        checkpoint_file=get_checkpoint_path(),
        dry_run=dry_run,
    )


def run_o3_pipeline(
    emr_base_url: str,
    emr_username: str,
    emr_password: str,
    facility_code: str,
    visit_type_name: str,
    start_date: str,
    end_date: str,
    dhis2_url: str,
    dhis2_username: str,
    dhis2_password: str,
    facility_name: str = "",
    work_dir: Optional[Path] = None,
    dry_run: bool = False,
) -> Dict[str, Any]:
    return run_o3_sync(
        emr_base_url=emr_base_url,
        emr_username=emr_username,
        emr_password=emr_password,
        facility_name=facility_name,
        facility_code=facility_code,
        visit_type_name=visit_type_name,
        start_date=start_date,
        end_date=end_date,
        dhis2_url=dhis2_url,
        dhis2_username=dhis2_username,
        dhis2_password=dhis2_password,
        output_dir=work_dir,
        checkpoint_file=get_checkpoint_path(),
        dry_run=dry_run,
    )


def resume_sync(
    dhis2_url: Optional[str] = None,
    dhis2_username: Optional[str] = None,
    dhis2_password: Optional[str] = None,
) -> Dict[str, Any]:
    checkpoint_file = get_checkpoint_path()
    if not checkpoint_file.is_file():
        raise RuntimeError("No sync checkpoint found to resume from.")
    checkpoint = json.loads(checkpoint_file.read_text(encoding="utf-8"))
    transformed_csv = checkpoint.get("artifacts", {}).get("transformed_csv")
    if not transformed_csv or not Path(transformed_csv).is_file():
        raise RuntimeError(f"Checkpoint transformed CSV not found: {transformed_csv}")
    resolved_log = checkpoint.get("artifacts", {}).get("import_log_csv") or str(
        Path(transformed_csv).parent / "dhis2_import_value_issues.csv"
    )
    creds = get_dhis2_credentials()
    target_url = dhis2_url or checkpoint.get("dhis2_url") or creds["base_url"]
    target_user = dhis2_username or checkpoint.get("dhis2_username") or creds["username"]
    target_pass = dhis2_password or checkpoint.get("dhis2_password") or creds["password"]
    target_tls = get_dhis2_credentials(_infer_dhis2_target(target_url)).get("tls_verify", True)

    import_stats = import_rows(
        base_url=target_url,
        username=target_user,
        password=target_pass,
        input_path=Path(transformed_csv),
        log_path=Path(resolved_log),
        tls_verify=target_tls,
    )
    checkpoint["status"] = "completed" if import_stats.get("row_errors", 0) == 0 else "completed_with_errors"
    checkpoint["dhis2_import_stats"] = import_stats
    checkpoint["can_resume"] = import_stats.get("row_errors", 0) > 0
    checkpoint["updated_at"] = datetime.datetime.now().isoformat()
    checkpoint_file.write_text(json.dumps(checkpoint, indent=2), encoding="utf-8")
    return {
        "status": "resumed_success",
        "dhis2_import_stats": import_stats,
        "checkpoint": checkpoint,
    }


def get_mappings_storage_dir() -> Path:
    if Path("/data").is_dir() and os.access("/data", os.W_OK):
        base = Path("/data/mappings")
    else:
        base = Path(settings.DATA_DIR) / "mappings"
    base.mkdir(parents=True, exist_ok=True)
    return base


def get_mappings_backups_dir() -> Path:
    b = get_mappings_storage_dir() / "backups"
    b.mkdir(parents=True, exist_ok=True)
    return b


def resolve_value_mapping_file(system: str = "bahmni", program: str = "maternal") -> Tuple[Path, Path, str]:
    from backend.modules.interop.config import RESOURCES_DIR
    res_dir = RESOURCES_DIR
    if system.lower() in ("o3", "openmrs3"):
        filename = "EMR-DHIS2 Tracker O3 Value Mappings.csv"
        bundled_path = res_dir / "O3" / filename
    else:
        if program.lower() == "maternal":
            filename = "EMR-DHIS2 Tracker Maternal Value Mappings.csv"
            bundled_path = res_dir / filename
            # Fallback to the real mappings if root file is missing or a 1-row placeholder (< 200 bytes)
            if not bundled_path.is_file() or bundled_path.stat().st_size < 200:
                mid_path = res_dir / "Axum Value Mapping" / "MID" / filename
                if mid_path.is_file() and mid_path.stat().st_size > 200:
                    bundled_path = mid_path
                elif (res_dir / "EMR-DHIS2 Tracker Value Mappings_Tula.csv").is_file():
                    bundled_path = res_dir / "EMR-DHIS2 Tracker Value Mappings_Tula.csv"
        else:
            filename = "EMR-DHIS2 Tracker Neonatal Value Mappings.csv"
            bundled_path = res_dir / filename
            if not bundled_path.is_file() or bundled_path.stat().st_size < 200:
                ncf_path = res_dir / "Axum Value Mapping" / "NCF" / filename
                if ncf_path.is_file() and ncf_path.stat().st_size > 200:
                    bundled_path = ncf_path
                elif (res_dir / "EMR-DHIS2 Tracker Value Mappings_ax_old.csv").is_file():
                    bundled_path = res_dir / "EMR-DHIS2 Tracker Value Mappings_ax_old.csv"

    storage_path = get_mappings_storage_dir() / filename
    if storage_path.is_file():
        return storage_path, bundled_path, filename
    return bundled_path, bundled_path, filename


def is_placeholder_rows(rows: List[Dict[str, str]]) -> bool:
    if not rows:
        return True
    if len(rows) == 1:
        first = rows[0]
        vals = [str(v).strip().lower() for v in first.values() if str(v).strip()]
        if not vals or all(v == "string" for v in vals):
            return True
    return False


def _resolve_sandboxed_mapping_path(raw_path: str) -> Path:
    """Resolve a user-supplied value-mapping path strictly within mappings_storage_dir or interop Resources."""
    from backend.modules.interop.config import RESOURCES_DIR
    storage_root = get_mappings_storage_dir().resolve()
    res_root = RESOURCES_DIR.resolve()
    candidate = Path(raw_path).resolve()
    for root in (storage_root, res_root):
        try:
            candidate.relative_to(root)
            if candidate.suffix.lower() != ".csv":
                raise ValueError("Value mapping file must be a .csv file.")
            return candidate
        except ValueError:
            continue
    raise ValueError("Requested mapping file path is outside allowed mapping directories.")


def _sanitize_mapping_filename(raw_filename: str) -> str:
    base = Path(str(raw_filename or "").strip()).name
    if not base or base in (".", "..") or "/" in str(raw_filename) or "\\" in str(raw_filename):
        raise ValueError("Invalid mapping filename.")
    if not base.lower().endswith(".csv"):
        base = f"{base}.csv"
    return base


def get_value_mappings(system: str = "bahmni", program: str = "maternal", custom_path: Optional[str] = None) -> Dict[str, Any]:
    storage_root = get_mappings_storage_dir().resolve()
    if custom_path and str(custom_path).strip():
        val_path = _resolve_sandboxed_mapping_path(custom_path)
        if not val_path.is_file():
            raise FileNotFoundError(f"Mapping file not found: {val_path.name}")
        filename = val_path.name
        try:
            val_path.relative_to(storage_root)
            is_storage = True
        except ValueError:
            is_storage = False
    else:
        effective_path, bundled_path, filename = resolve_value_mapping_file(system, program)
        val_path = effective_path
        is_storage = (effective_path.resolve() == (storage_root / filename).resolve())

    rows: List[Dict[str, str]] = []
    fieldnames: List[str] = []
    if val_path.is_file():
        fieldnames, rows = _read_csv_with_fallback(val_path)
    else:
        fieldnames = ["program", "target_header", "source_value", "dhis2_value", "transform"]

    is_placeholder = is_placeholder_rows(rows)

    return {
        "file_path": str(val_path),
        "filename": filename,
        "is_custom_saved": is_storage,
        "is_placeholder": is_placeholder,
        "fieldnames": fieldnames,
        "count": len(rows),
        "mappings": rows,
    }


def save_value_mappings(
    system: str,
    program: str,
    rows: List[Dict[str, str]],
    custom_filename: Optional[str] = None,
) -> Dict[str, Any]:
    effective_path, bundled_path, default_filename = resolve_value_mapping_file(system, program)
    filename = _sanitize_mapping_filename(custom_filename) if custom_filename else default_filename
    storage_dir = get_mappings_storage_dir().resolve()
    backups_dir = get_mappings_backups_dir().resolve()

    dest_path = (storage_dir / filename).resolve()
    if dest_path.parent != storage_dir:
        raise ValueError("Mapping destination escapes allowed mappings storage directory.")

    with _VALUE_MAPPING_LOCK:
        # Copy current active file to backups before saving
        backup_source = dest_path if dest_path.is_file() else (bundled_path if bundled_path.is_file() else None)
        backup_path = None
        if backup_source and backup_source.is_file():
            timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S_%f")[:18]
            stem = Path(filename).stem
            backup_path = backups_dir / f"{stem}.{timestamp}.csv"
            shutil.copyfile(backup_source, backup_path)

        # Compute union of fieldnames across ALL rows so extra keys are never dropped or crash DictWriter
        fieldnames: List[str] = []
        seen_f: set = set()
        for r in rows:
            if isinstance(r, dict):
                for k in r.keys():
                    if k is not None and k not in seen_f:
                        seen_f.add(k)
                        fieldnames.append(str(k))
        if not fieldnames and dest_path.is_file():
            fieldnames, _ = _read_csv_with_fallback(dest_path)
        elif not fieldnames and bundled_path.is_file():
            fieldnames, _ = _read_csv_with_fallback(bundled_path)
        if not fieldnames:
            fieldnames = ["program", "target_header", "source_value", "dhis2_value", "transform"]

        fd, tmp_name = tempfile.mkstemp(prefix=".valmap_", suffix=".tmp", dir=str(storage_dir))
        try:
            with os.fdopen(fd, "w", newline="", encoding="utf-8") as f:
                writer = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore", quoting=csv.QUOTE_ALL)
                writer.writeheader()
                writer.writerows(rows)
            os.chmod(tmp_name, 0o644)
            os.replace(tmp_name, dest_path)
        except Exception:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            raise

    return {
        "status": "success",
        "saved_count": len(rows),
        "file_path": str(dest_path),
        "backup_path": str(backup_path) if backup_path else None,
        "filename": filename,
    }


def list_value_mapping_backups(system: str, program: str) -> List[Dict[str, Any]]:
    _, _, filename = resolve_value_mapping_file(system, program)
    stem = Path(filename).stem
    backups_dir = get_mappings_backups_dir()
    backups = []
    if backups_dir.exists():
        _raise_csv_field_limit()
        for p in sorted(backups_dir.glob(f"{stem}.*.csv"), reverse=True):
            count = 0
            try:
                with p.open("r", encoding="utf-8-sig", newline="") as f:
                    reader = csv.reader(f)
                    next(reader, None)
                    count = sum(1 for _ in reader)
            except Exception:
                pass
            backups.append({
                "filename": p.name,
                "path": str(p),
                "created_at": datetime.datetime.fromtimestamp(p.stat().st_mtime).isoformat(),
                "count": count,
                "size": p.stat().st_size,
            })
    return backups


def restore_value_mapping_backup(system: str, program: str, backup_filename: str) -> Dict[str, Any]:
    _, _, filename = resolve_value_mapping_file(system, program)
    stem = Path(filename).stem
    backups_dir = get_mappings_backups_dir().resolve()
    storage_dir = get_mappings_storage_dir().resolve()

    safe_backup_name = Path(str(backup_filename or "").strip()).name
    if not safe_backup_name or not safe_backup_name.startswith(f"{stem}."):
        raise ValueError(f"Backup '{safe_backup_name}' does not match target mapping '{filename}'.")

    backup_path = (backups_dir / safe_backup_name).resolve()
    if backup_path.parent != backups_dir or not backup_path.is_file():
        raise FileNotFoundError(f"Backup file not found: {backup_filename}")

    dest_path = (storage_dir / filename).resolve()
    with _VALUE_MAPPING_LOCK:
        if dest_path.is_file():
            timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S_%f")[:18]
            pre_restore_backup = backups_dir / f"{dest_path.stem}.pre_restore_{timestamp}.csv"
            shutil.copyfile(dest_path, pre_restore_backup)

        # Atomic copyfile via temp+replace so st_mtime refreshes cleanly (triggers mapping cache invalidation)
        fd, tmp_name = tempfile.mkstemp(prefix=".valmap_restore_", suffix=".tmp", dir=str(storage_dir))
        os.close(fd)
        try:
            shutil.copyfile(backup_path, tmp_name)
            os.chmod(tmp_name, 0o644)
            os.replace(tmp_name, dest_path)
        except Exception:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            raise

    return {
        "status": "success",
        "restored_from": backup_path.name,
        "restored_to": str(dest_path),
    }


def get_available_mapping_files() -> List[Dict[str, Any]]:
    from backend.modules.interop.config import RESOURCES_DIR
    res_dir = RESOURCES_DIR
    files = []
    candidates = list(res_dir.rglob("*.csv"))
    storage_dir = get_mappings_storage_dir()
    if storage_dir.exists():
        candidates.extend(list(storage_dir.glob("*.csv")))

    _raise_csv_field_limit()
    seen_paths = set()
    for c in candidates:
        if "backups" in c.parts:
            continue
        canon = str(c.resolve())
        if canon in seen_paths:
            continue
        seen_paths.add(canon)
        count = 0
        try:
            with c.open("r", encoding="utf-8-sig", newline="") as f:
                reader = csv.reader(f)
                next(reader, None)
                count = sum(1 for _ in reader)
        except Exception:
            pass

        display_name = c.name
        if c.parent.resolve() == storage_dir.resolve():
            display_name = f"Saved / {c.name}"
        elif c.parent != res_dir:
            display_name = f"{c.parent.name} / {c.name}"

        files.append({
            "name": display_name,
            "filename": c.name,
            "path": str(c),
            "count": count,
            "is_placeholder": count <= 1,
        })
    return files

