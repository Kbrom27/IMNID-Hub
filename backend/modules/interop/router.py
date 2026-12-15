import os
import platform
import shutil
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional
from fastapi import APIRouter, Depends, HTTPException, Query, Body, Request, UploadFile, File, Form
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, Response
from pydantic import BaseModel, Field

from backend.core.config import settings
from backend.core.database import (
    delete_watermark,
    get_checkpoint,
    get_database_backend_info,
    list_checkpoints,
    list_openhim_audit_logs,
    list_watermarks,
)
from backend.routers.auth import (
    assert_facility_access,
    get_current_user,
    require_admin,
    require_operator,
    user_can_access_facility,
)
from backend.core.jobs.engine import job_engine
from backend.modules.interop.facility_registry import (
    delete_facility as delete_registry_facility,
    list_facilities as list_registry_facilities,
    resolve_facility_code,
    sync_facilities_from_dhis2,
    sync_facilities_from_mfr,
    upsert_facility as upsert_registry_facility,
)
from backend.modules.interop.fhir_bundle import (
    audit_logs_to_fhir_bundle,
    build_capability_statement,
    chunk_fhir_transaction_bundle,
    latest_fhir_bundle_pointer,
    validate_fhir_r4_bundle,
    write_fhir_ndjson_zip,
)
from backend.modules.interop.observability import (
    create_alert_channel,
    delete_alert_channel,
    dispatch_sync_alert,
    get_evaluation_summary,
    list_alert_channels,
    render_prometheus_metrics,
)
from backend.modules.interop.openhim import (
    build_openhim_mediator_config,
    register_openhim_mediator,
    send_openhim_heartbeat,
)
from backend.modules.interop.phi_protection import (
    decrypt_file_bytes,
    get_phi_staging_status,
    is_encrypted_artifact,
    purge_expired_phi_artifacts,
)
from backend.modules.interop.terminology import (
    delete_terminology_binding,
    export_fhir_concept_map,
    import_fhir_concept_map,
    list_terminology_bindings,
    sync_from_ocl,
    upsert_terminology_binding,
)
from backend.modules.interop.scheduler import (
    create_schedule,
    delete_schedule,
    get_schedule,
    list_schedules,
    trigger_schedule_now,
    update_schedule,
)
from backend.modules.interop.service import (
    _infer_dhis2_target,
    get_dhis2_credentials,
    get_emr_credentials,
    get_fhir_shr_credentials,
    get_sync_status,
    get_value_mappings,
    save_value_mappings,
    list_value_mapping_backups,
    restore_value_mapping_backup,
    get_available_mapping_files,
    get_visit_types,
    get_visit_types_with_meta,
    load_sync_checkpoint,
    run_bahmni_export_worker,
    run_bahmni_transform_worker,
    run_bahmni_import_worker,
    run_bahmni_pipeline_worker,
    run_o3_export_worker,
    run_o3_transform_worker,
    run_o3_import_worker,
    run_o3_pipeline_worker,
    run_resume_worker,
)
from backend.modules.interop.config import (
    FACILITIES,
    FACILITY_CODES,
    format_visit_type_label,
    normalize_visit_type_names,
    validate_neonatal_target_for_run,
)

router = APIRouter(prefix="/api/v1/interop", tags=["EMR-DHIS2 Interoperability"])


# ==============================================================================
# Request Models
# ==============================================================================
class ExportRequest(BaseModel):
    emr_base_url: Optional[str] = None
    emr_username: Optional[str] = None
    emr_password: Optional[str] = None
    facility_name: str
    facility_code: Optional[str] = None
    visit_type_name: Optional[str] = None
    visit_type_names: Optional[List[str]] = None
    start_date: str
    end_date: str
    output_dir: Optional[str] = None
    filename: Optional[str] = None
    extraction_mode: str = "auto"  # "auto" (FHIR R4 + REST), "fhir", or "rest"
    output_format: str = "csv"  # "fhir_json", "fhir_ndjson", "both", or "csv"


class TransformRequest(BaseModel):
    input_csv_path: Optional[str] = None
    input_csv: Optional[str] = None
    mapping_path: Optional[str] = None
    mapping_file: Optional[str] = None
    dict_path: Optional[str] = None
    dictionary_file: Optional[str] = None
    value_mapping_path: Optional[str] = None
    value_mapping_file: Optional[str] = None
    custom_mapping: Optional[str] = None
    custom_dict: Optional[str] = None
    custom_value: Optional[str] = None
    mapping_mode: Optional[str] = "upload"  # "system" or "upload"
    output_dir: Optional[str] = None
    filename: Optional[str] = None
    output_format: str = "csv"  # "csv", "dhis2_json", or "both"


class ImportRequest(BaseModel):
    dhis2_target: Optional[str] = "online"  # "online" or "offline"
    target: Optional[str] = None
    dhis2_url: Optional[str] = None
    dhis2_username: Optional[str] = None
    dhis2_password: Optional[str] = None
    input_csv_path: Optional[str] = None
    input_csv: Optional[str] = None
    dry_run: bool = False
    use_tracker_api: bool = True
    batch_size: int = Field(default=50, ge=1, le=200)
    atomic_mode: Literal["OBJECT", "ALL"] = "OBJECT"
    incremental: bool = False
    emit_fhir_bundle: bool = False


class SyncPipelineRequest(BaseModel):
    emr_base_url: Optional[str] = None
    emr_username: Optional[str] = None
    emr_password: Optional[str] = None
    facility_name: str
    facility_code: Optional[str] = None
    visit_type_name: Optional[str] = None
    visit_type_names: Optional[List[str]] = None
    start_date: str
    end_date: str
    target: Optional[str] = None
    dhis2_target: Optional[str] = "online"  # "online" or "offline"
    dhis2_url: Optional[str] = None
    dhis2_username: Optional[str] = None
    dhis2_password: Optional[str] = None
    dry_run: bool = False
    output_dir: Optional[str] = None
    export_filename: Optional[str] = None
    transform_filename: Optional[str] = None
    mapping_path: Optional[str] = None
    dict_path: Optional[str] = None
    value_mapping_path: Optional[str] = None
    mapping_mode: Optional[str] = "upload"  # "system" or "upload"
    extraction_mode: str = "auto"  # "auto", "fhir", or "rest" (O3)
    use_tracker_api: bool = True
    batch_size: int = Field(default=50, ge=1, le=200)
    atomic_mode: Literal["OBJECT", "ALL"] = "OBJECT"
    incremental: bool = False
    emit_fhir_bundle: bool = False
    push_fhir_shr: bool = False
    neonatal_target: str = "ncf"


class ResumeRequest(BaseModel):
    dhis2_target: Optional[str] = None  # "dhis2_online" | "dhis2_offline" | "online" | "offline"
    dhis2_url: Optional[str] = None
    dhis2_username: Optional[str] = None
    dhis2_password: Optional[str] = None
    checkpoint_key: Optional[str] = None
    use_tracker_api: bool = True
    batch_size: int = Field(default=50, ge=1, le=200)


class ScheduleCreateRequest(BaseModel):
    name: str
    system: str = "bahmni"  # "bahmni" or "o3"
    extraction_mode: str = "auto"
    facility_name: str
    facility_code: Optional[str] = ""
    visit_type_name: Optional[str] = None
    visit_type_names: Optional[List[str]] = None
    dhis2_target: str = "online"
    cron_expr: str = "0 2 * * *"
    lookback_days: int = Field(default=1, ge=0, le=365)
    mapping_mode: str = "upload"
    dry_run: bool = False
    use_tracker_api: bool = True
    batch_size: int = Field(default=50, ge=1, le=200)
    atomic_mode: Literal["OBJECT", "ALL"] = "OBJECT"
    incremental: bool = False
    emit_fhir_bundle: bool = False
    push_fhir_shr: bool = False
    neonatal_target: str = "ncf"
    enabled: bool = True


class ScheduleUpdateRequest(BaseModel):
    name: Optional[str] = None
    system: Optional[str] = None
    extraction_mode: Optional[str] = None
    facility_name: Optional[str] = None
    facility_code: Optional[str] = None
    visit_type_name: Optional[str] = None
    visit_type_names: Optional[List[str]] = None
    dhis2_target: Optional[str] = None
    cron_expr: Optional[str] = None
    lookback_days: Optional[int] = Field(default=None, ge=0, le=365)
    mapping_mode: Optional[str] = None
    dry_run: Optional[bool] = None
    use_tracker_api: Optional[bool] = None
    batch_size: Optional[int] = Field(default=None, ge=1, le=200)
    atomic_mode: Optional[Literal["OBJECT", "ALL"]] = None
    incremental: Optional[bool] = None
    emit_fhir_bundle: Optional[bool] = None
    push_fhir_shr: Optional[bool] = None
    neonatal_target: Optional[str] = None
    enabled: Optional[bool] = None


class VisitTypesRequest(BaseModel):
    system: str = "bahmni"
    url: Optional[str] = None
    username: Optional[str] = None
    password: Optional[str] = None


class OpenHIMRegisterRequest(BaseModel):
    core_url: Optional[str] = None
    username: Optional[str] = None
    password: Optional[str] = None
    verify_tls: Optional[bool] = True
    client_cert_pem: Optional[str] = None
    client_key_pem: Optional[str] = None


class FacilityUpsertRequest(BaseModel):
    name: str
    code: str = ""
    dhis2_org_unit_id: str = ""
    mfr_code: str = ""
    active: bool = True


class FacilityDhis2SyncRequest(BaseModel):
    dhis2_target: str = "dhis2_online"
    level: Optional[int] = None
    name_filter: Optional[str] = None
    leaf_only: bool = False


class FacilityMfrSyncRequest(BaseModel):
    mfr_url: Optional[str] = None
    api_key: Optional[str] = None


class TerminologyBindingRequest(BaseModel):
    source_system: str
    source_code: str
    dhis2_data_element_uid: str
    source_display: str = ""
    dhis2_stage: str = ""
    dhis2_field_name: str = ""
    value_map: Optional[Dict[str, Any]] = None


class OclSyncRequest(BaseModel):
    org: str
    source: str
    ocl_url: Optional[str] = None
    token: Optional[str] = None
    resource_type: str = "sources"


class PhiPurgeRequest(BaseModel):
    retention_hours: Optional[float] = None
    force_all: bool = False
    preserve_resumable_checkpoint: bool = True


class AlertChannelCreateRequest(BaseModel):
    name: str
    channel_type: str  # webhook | telegram | smtp
    target: str
    secret: str = ""
    on_failure: bool = True
    on_high_error_rate: bool = True
    error_rate_threshold: float = 0.2
    enabled: bool = True


class ValueMappingUpdateRequest(BaseModel):
    system: str = "bahmni"
    program: str = "maternal"
    mappings: List[Dict[str, str]]
    custom_filename: Optional[str] = None


class RestoreBackupRequest(BaseModel):
    system: str = "bahmni"
    program: str = "maternal"
    backup_filename: str


# ==============================================================================
# Common & Metadata Endpoints
# ==============================================================================
@router.get("/facilities")
def list_facilities(
    include_inactive: bool = Query(default=False),
    current_user: Dict = Depends(get_current_user),
):
    all_facs = list_registry_facilities(include_inactive=include_inactive)
    scoped = [
        f for f in all_facs
        if user_can_access_facility(current_user, facility_name=f.get("name"), facility_code=f.get("code"))
    ]
    return {"facilities": scoped}


@router.post("/facilities")
def create_or_update_facility(
    req: FacilityUpsertRequest,
    current_user: Dict = Depends(require_admin),
):
    try:
        fac = upsert_registry_facility(
            name=req.name,
            code=req.code,
            dhis2_org_unit_id=req.dhis2_org_unit_id,
            mfr_code=req.mfr_code,
            source="manual",
            active=req.active,
        )
        return {"status": "saved", "facility": fac}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.delete("/facilities/{code}")
def remove_facility(
    code: str,
    current_user: Dict = Depends(require_admin),
):
    if not delete_registry_facility(code):
        raise HTTPException(status_code=404, detail=f"Facility '{code}' not found.")
    return {"status": "deleted", "code": code}


@router.post("/facilities/sync-dhis2")
def sync_facilities_dhis2(
    req: FacilityDhis2SyncRequest,
    current_user: Dict = Depends(require_admin),
):
    creds = get_dhis2_credentials(req.dhis2_target or "dhis2_online")
    if not creds.get("base_url"):
        raise HTTPException(status_code=400, detail="DHIS2 target connection is not configured.")
    try:
        return sync_facilities_from_dhis2(
            base_url=creds["base_url"],
            username=creds["username"],
            password=creds["password"],
            level=req.level,
            name_filter=req.name_filter,
            leaf_only=req.leaf_only,
            tls_verify=creds.get("tls_verify"),
        )
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"DHIS2 facility sync failed: {exc}")


@router.post("/facilities/sync-mfr")
def sync_facilities_mfr(
    req: FacilityMfrSyncRequest,
    current_user: Dict = Depends(require_admin),
):
    try:
        return sync_facilities_from_mfr(mfr_url=req.mfr_url, api_key=req.api_key)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"MFR facility sync failed: {exc}")


@router.get("/visit-types")
def fetch_visit_types(
    system: str = Query(default="bahmni", description="bahmni or o3"),
    url: Optional[str] = Query(default=None),
    username: Optional[str] = Query(default=None),
    password: Optional[str] = Query(default=None),
    current_user: Dict = Depends(get_current_user),
):
    try:
        types, source = get_visit_types_with_meta(system=system, url=url, username=username, password=password)
        return {"status": "success", "source": source, "visit_types": types}
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Failed to load visit types: {str(e)}")


@router.post("/visit-types")
def fetch_visit_types_post(
    req: VisitTypesRequest,
    current_user: Dict = Depends(get_current_user),
):
    """POST variant so optional EMR override credentials are passed in request body rather than URL query params."""
    try:
        types, source = get_visit_types_with_meta(
            system=req.system,
            url=req.url,
            username=req.username,
            password=req.password,
        )
        return {"status": "success", "source": source, "visit_types": types}
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Failed to load visit types: {str(e)}")


MAX_UPLOAD_BYTES = 250 * 1024 * 1024  # 250 MB safety cap


@router.post("/upload")
async def upload_interop_file(
    file: UploadFile = File(...),
    current_user: Dict = Depends(require_operator),
):
    safe_name = Path(file.filename or "upload.bin").name
    if not safe_name or safe_name in (".", ".."):
        raise HTTPException(status_code=400, detail="Invalid upload filename.")
    upload_dir = settings.uploads_dir
    upload_dir.mkdir(parents=True, exist_ok=True)
    dest_path = (upload_dir / safe_name).resolve()
    if dest_path.parent != upload_dir.resolve():
        raise HTTPException(status_code=400, detail="Upload destination escapes sandbox directory.")

    written = 0
    try:
        with open(dest_path, "wb") as buffer:
            while True:
                chunk = await file.read(1024 * 1024)
                if not chunk:
                    break
                written += len(chunk)
                if written > MAX_UPLOAD_BYTES:
                    raise HTTPException(status_code=413, detail="Uploaded file exceeds 250 MB limit.")
                buffer.write(chunk)
    except HTTPException:
        dest_path.unlink(missing_ok=True)
        raise

    return {
        "status": "success",
        "filename": safe_name,
        "filepath": str(dest_path),
        "size": written,
    }


@router.get("/directories")
def list_export_directories(current_user: Dict = Depends(get_current_user)):
    base_data = Path(settings.DATA_DIR)
    std_dirs = [
        str(base_data / "schemas"),
        str(base_data / "schemas" / "Maternal Inpatient Data"),
        str(base_data / "schemas" / "Neonatal Care Form"),
        str(base_data / "schemas" / "enhanced"),
        str(base_data / "exports"),
        str(base_data / "exports" / "form-concepts"),
        str(base_data / "exports" / "bahmni"),
        str(base_data / "exports" / "o3"),
        str(base_data / "exports" / "data-export"),
        str(base_data / "exports" / "analysis"),
        str(base_data / "exports" / "archive"),
        str(base_data / "uploads"),
    ]
    if Path("/data").exists():
        docker_dirs = [
            "/data/schemas",
            "/data/schemas/Maternal Inpatient Data",
            "/data/schemas/Neonatal Care Form",
            "/data/schemas/enhanced",
            "/data/exports",
            "/data/exports/form-concepts",
            "/data/exports/bahmni",
            "/data/exports/o3",
            "/data/exports/data-export",
            "/data/exports/analysis",
            "/data/exports/archive",
            "/data/uploads",
        ]
        std_dirs = docker_dirs + std_dirs

    for d in std_dirs:
        try:
            Path(d).mkdir(parents=True, exist_ok=True)
        except Exception:
            pass
    discovered = []
    bases_to_check = [base_data / "schemas", base_data / "exports"]
    if Path("/data").exists():
        bases_to_check.extend([Path("/data/schemas"), Path("/data/exports")])
    for base in bases_to_check:
        if base.exists():
            try:
                for item in sorted(base.iterdir()):
                    if item.is_dir() and not item.name.startswith("."):
                        discovered.append(str(item))
            except Exception:
                pass
    all_dirs = list(dict.fromkeys(std_dirs + discovered))
    return {"directories": all_dirs}


def _pick_native_os_directory(initial_dir: str = "") -> Dict[str, Any]:
    """Open a native OS folder selection dialog on local desktop environments."""
    system = platform.system()
    start_dir = ""
    if initial_dir:
        try:
            p = Path(os.path.expanduser(initial_dir))
            if p.is_dir():
                start_dir = str(p)
        except Exception:
            pass

    if system == "Windows":
        ps_script = (
            "Add-Type -AssemblyName System.Windows.Forms; "
            "$dlg = New-Object System.Windows.Forms.FolderBrowserDialog; "
            "$dlg.Description = 'Select Output Folder'; "
            "$dlg.ShowNewFolderButton = $true; "
        )
        if start_dir:
            escaped = start_dir.replace("'", "''")
            ps_script += f"$dlg.SelectedPath = '{escaped}'; "
        ps_script += (
            "$top = New-Object System.Windows.Forms.Form; "
            "$top.TopMost = $true; $top.StartPosition = 'CenterScreen'; "
            "$res = $dlg.ShowDialog($top); "
            "if ($res -eq [System.Windows.Forms.DialogResult]::OK) { Write-Output $dlg.SelectedPath }"
        )
        for shell in ("powershell", "pwsh"):
            exe = shutil.which(shell)
            if not exe:
                continue
            try:
                proc = subprocess.run(
                    [exe, "-NoProfile", "-STA", "-Command", ps_script],
                    capture_output=True,
                    text=True,
                    timeout=300,
                )
                selected = (proc.stdout or "").strip()
                return {"available": True, "path": selected, "canceled": not bool(selected)}
            except Exception:
                continue
        return {"available": False, "path": "", "canceled": False}

    if system == "Darwin":
        if shutil.which("osascript"):
            try:
                proc = subprocess.run(
                    ["osascript", "-e", 'POSIX path of (choose folder with prompt "Select Output Folder")'],
                    capture_output=True,
                    text=True,
                    timeout=300,
                )
                if proc.returncode == 0:
                    selected = (proc.stdout or "").strip().rstrip("/") or "/"
                    return {"available": True, "path": selected, "canceled": False}
                return {"available": True, "path": "", "canceled": True}
            except Exception:
                pass
        return {"available": False, "path": "", "canceled": False}

    # Linux desktop (supports both interactive user sessions and root systemd services on desktop hosts)
    linux_env: Optional[Dict[str, str]] = None
    run_user: Optional[int] = None
    run_group: Optional[int] = None

    if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        # If running under systemd (imnid-hub.service as root) on an Ubuntu/Linux desktop,
        # attach to the active local graphical desktop session via loginctl.
        if hasattr(os, "geteuid") and os.geteuid() == 0 and shutil.which("loginctl"):
            try:
                import glob
                import pwd

                sess_proc = subprocess.run(
                    ["loginctl", "list-sessions", "--no-legend"],
                    capture_output=True,
                    text=True,
                    timeout=5,
                )
                for raw_line in (sess_proc.stdout or "").splitlines():
                    parts = raw_line.strip().split()
                    if not parts:
                        continue
                    sid = parts[0]
                    info_proc = subprocess.run(
                        [
                            "loginctl",
                            "show-session",
                            sid,
                            "-p",
                            "Name",
                            "-p",
                            "Type",
                            "-p",
                            "State",
                            "-p",
                            "Active",
                            "-p",
                            "Display",
                            "-p",
                            "Seat",
                        ],
                        capture_output=True,
                        text=True,
                        timeout=5,
                    )
                    meta: Dict[str, str] = {}
                    for kv in (info_proc.stdout or "").splitlines():
                        if "=" in kv:
                            k, v = kv.split("=", 1)
                            meta[k.strip()] = v.strip()
                    if (
                        meta.get("Type") in ("x11", "wayland")
                        and meta.get("Seat")
                        and (meta.get("Active") == "yes" or meta.get("State") == "active")
                        and meta.get("Name")
                    ):
                        pw = pwd.getpwnam(meta["Name"])
                        runtime_dir = f"/run/user/{pw.pw_uid}"
                        env_map = dict(os.environ)
                        env_map["HOME"] = pw.pw_dir
                        env_map["USER"] = pw.pw_name
                        env_map["LOGNAME"] = pw.pw_name
                        if Path(runtime_dir).is_dir():
                            env_map["XDG_RUNTIME_DIR"] = runtime_dir
                            bus_sock = Path(runtime_dir) / "bus"
                            if bus_sock.exists():
                                env_map["DBUS_SESSION_BUS_ADDRESS"] = f"unix:path={bus_sock}"
                            for wl in ("wayland-0", "wayland-1"):
                                if (Path(runtime_dir) / wl).exists():
                                    env_map["WAYLAND_DISPLAY"] = wl
                                    break
                        disp = meta.get("Display") or ""
                        if not disp:
                            x_socks = sorted(glob.glob("/tmp/.X11-unix/X*"))
                            if x_socks:
                                disp = f":{Path(x_socks[0]).name[1:]}"
                        if disp:
                            env_map["DISPLAY"] = disp
                        xauth_cands = [
                            f"{runtime_dir}/gdm/Xauthority",
                            *sorted(glob.glob(f"{runtime_dir}/.mutter-Xwaylandauth.*")),
                            *sorted(glob.glob(f"{runtime_dir}/xauth_*")),
                            str(Path(pw.pw_dir) / ".Xauthority"),
                        ]
                        for cand in xauth_cands:
                            if cand and Path(cand).is_file():
                                env_map["XAUTHORITY"] = cand
                                break
                        if env_map.get("DISPLAY") or env_map.get("WAYLAND_DISPLAY"):
                            linux_env = env_map
                            run_user = pw.pw_uid
                            run_group = pw.pw_gid
                            break
            except Exception:
                linux_env = None

        if linux_env is None:
            return {"available": False, "path": "", "canceled": False}

    sub_kwargs: Dict[str, Any] = {"capture_output": True, "text": True, "timeout": 300}
    if linux_env is not None:
        sub_kwargs["env"] = linux_env
    if run_user is not None:
        sub_kwargs["user"] = run_user
    if run_group is not None:
        sub_kwargs["group"] = run_group

    def _is_display_error(stderr_text: str) -> bool:
        low = (stderr_text or "").lower()
        return any(tok in low for tok in ("cannot open display", "unable to initialize", "no display", "could not connect to display"))

    zenity = shutil.which("zenity")
    if zenity:
        try:
            cmd = [zenity, "--file-selection", "--directory", "--title=Select Output Folder"]
            if start_dir:
                cmd.append(f"--filename={start_dir.rstrip('/')}/")
            proc = subprocess.run(cmd, **sub_kwargs)
            if proc.returncode == 0:
                selected = (proc.stdout or "").strip()
                return {"available": True, "path": selected, "canceled": not bool(selected)}
            if proc.returncode == 1 and not _is_display_error(proc.stderr or ""):
                return {"available": True, "path": "", "canceled": True}
        except Exception:
            pass

    kdialog = shutil.which("kdialog")
    if kdialog:
        try:
            cmd = [kdialog, "--getexistingdirectory", start_dir or str(Path.home()), "--title", "Select Output Folder"]
            proc = subprocess.run(cmd, **sub_kwargs)
            if proc.returncode == 0:
                selected = (proc.stdout or "").strip()
                return {"available": True, "path": selected, "canceled": not bool(selected)}
            if proc.returncode == 1 and not _is_display_error(proc.stderr or ""):
                return {"available": True, "path": "", "canceled": True}
        except Exception:
            pass

    if run_user is not None:
        # Don't run tkinter in-process as root if we needed to drop privileges for a desktop session
        return {"available": False, "path": "", "canceled": False}

    try:
        import tkinter as tk
        from tkinter import filedialog

        root = tk.Tk()
        root.withdraw()
        try:
            root.attributes("-topmost", True)
        except Exception:
            pass
        selected = filedialog.askdirectory(title="Select Output Folder", initialdir=start_dir or str(Path.home()))
        root.destroy()
        return {"available": True, "path": str(selected or "").strip(), "canceled": not bool(selected)}
    except Exception:
        return {"available": False, "path": "", "canceled": False}


@router.post("/browse-local-folder")
def browse_local_folder(
    request: Request,
    body: Optional[Dict[str, Any]] = Body(default=None),
    current_user: Dict = Depends(get_current_user),
):
    """
    Open the native OS folder picker when IMNID-Hub is running directly on the user's
    computer (non-Docker localhost), allowing output to be saved anywhere on the machine.
    """
    from backend.core.database import is_running_in_docker
    from backend.core.storage import register_output_dir

    client_host = (request.client.host if request.client else "") or ""
    is_local_client = client_host in ("127.0.0.1", "::1", "localhost")
    if is_running_in_docker() or not is_local_client:
        return {"available": False, "path": "", "canceled": False}

    initial_dir = str((body or {}).get("initial_dir") or "").strip()
    result = _pick_native_os_directory(initial_dir=initial_dir)
    if result.get("path"):
        register_output_dir(Path(result["path"]))
    return result


@router.get("/sync/status")
def sync_status(current_user: Dict = Depends(get_current_user)):
    return get_sync_status()


# ==============================================================================
# Bahmni Workflows: 1. Export, 2. Transform, 3. Import, 4. Sync
# ==============================================================================
@router.post("/bahmni/export")
def trigger_bahmni_export(req: ExportRequest, current_user: Dict = Depends(require_operator)):
    emr_creds = get_emr_credentials("bahmni")
    resolved_emr_url = req.emr_base_url or emr_creds["base_url"]
    resolved_emr_user = req.emr_username or emr_creds["username"]
    resolved_emr_pass = req.emr_password or emr_creds["password"]

    if not resolved_emr_url or not resolved_emr_user:
        raise HTTPException(status_code=400, detail="OpenMRS / Bahmni URL and username are required.")

    selected_vtypes = normalize_visit_type_names(
        visit_type_name=req.visit_type_name,
        visit_type_names=req.visit_type_names,
    )
    if not selected_vtypes:
        raise HTTPException(status_code=400, detail="At least one visit type is required.")
    visit_type_label = format_visit_type_label(visit_type_names=selected_vtypes)

    fac_code = req.facility_code or resolve_facility_code(req.facility_name)
    assert_facility_access(current_user, facility_name=req.facility_name, facility_code=fac_code)
    job_title = f"Bahmni Export: {req.facility_name} ({visit_type_label})"
    job_id = job_engine.submit_job(
        title=job_title,
        module="interop_bahmni_export",
        worker_func=run_bahmni_export_worker,
        worker_args={
            "emr_base_url": resolved_emr_url,
            "emr_username": resolved_emr_user,
            "emr_password": resolved_emr_pass,
            "facility_name": req.facility_name,
            "facility_code": fac_code,
            "visit_type_name": visit_type_label,
            "visit_type_names": selected_vtypes,
            "start_date": req.start_date,
            "end_date": req.end_date,
            "output_dir": req.output_dir,
            "filename": req.filename,
            "output_format": req.output_format,
        },
        user_id=current_user.get("username", "system"),
    )
    return {"job_id": job_id, "title": job_title, "status": "submitted"}


@router.post("/bahmni/transform")
def trigger_bahmni_transform(req: TransformRequest, current_user: Dict = Depends(require_operator)):
    input_csv = req.input_csv_path or req.input_csv
    if not input_csv:
        raise HTTPException(status_code=400, detail="Input file path (.json or .csv) is required.")

    job_title = "Bahmni Transform Export"
    job_id = job_engine.submit_job(
        title=job_title,
        module="interop_bahmni_transform",
        worker_func=run_bahmni_transform_worker,
        worker_args={
            "input_csv_path": input_csv,
            "mapping_path": req.mapping_path or req.mapping_file or req.custom_mapping,
            "dict_path": req.dict_path or req.dictionary_file or req.custom_dict,
            "value_mapping_path": req.value_mapping_path or req.value_mapping_file or req.custom_value,
            "mapping_mode": req.mapping_mode or "upload",
            "output_dir": req.output_dir,
            "filename": req.filename,
            "output_format": req.output_format,
        },
        user_id=current_user.get("username", "system"),
    )
    return {"job_id": job_id, "title": job_title, "status": "submitted"}


@router.get("/bahmni/verify-mappings")
def verify_bahmni_system_mappings(current_user: Dict = Depends(get_current_user)):
    import openpyxl
    from backend.modules.interop.config import RESOURCES_DIR

    bahmni_dir = RESOURCES_DIR / "Bahmni"
    mat_map = bahmni_dir / "EMR-DHIS2 Tracker Bahmni Maternal Mapping.xlsx"
    neo_map = bahmni_dir / "EMR-DHIS2 Tracker Bahmni Neonatal Mapping.xlsx"
    mat_dict = bahmni_dir / "MID System Dictionary.xlsx"
    neo_dict = bahmni_dir / "NCF System Dictionary.xlsx"
    mat_val = bahmni_dir / "EMR-DHIS2 Tracker Bahmni Maternal Value Mappings.csv"
    neo_val = bahmni_dir / "EMR-DHIS2 Tracker Bahmni Neonatal Value Mappings.csv"

    all_files = (mat_map, neo_map, mat_dict, neo_dict, mat_val, neo_val)
    missing = [p.name for p in all_files if not p.is_file()]
    if missing:
        raise HTTPException(status_code=404, detail=f"Missing Bahmni system mapping file(s): {', '.join(missing)}")

    def _xlsx_count(p: Path) -> int:
        wb = openpyxl.load_workbook(p, read_only=True)
        cnt = max(0, sum(1 for _ in wb.active.iter_rows(values_only=True)) - 1) if wb.active else 0
        wb.close()
        return cnt

    def _csv_count(p: Path) -> int:
        with p.open("r", encoding="utf-8", errors="ignore") as f:
            return max(0, sum(1 for _ in f) - 1)

    return {
        "status": "verified",
        "directory": str(bahmni_dir),
        "maternal_mapping": {"filename": mat_map.name, "rows": _xlsx_count(mat_map)},
        "neonatal_mapping": {"filename": neo_map.name, "rows": _xlsx_count(neo_map)},
        "maternal_dictionary": {"filename": mat_dict.name, "rows": _xlsx_count(mat_dict)},
        "neonatal_dictionary": {"filename": neo_dict.name, "rows": _xlsx_count(neo_dict)},
        "maternal_value_mapping": {"filename": mat_val.name, "rows": _csv_count(mat_val)},
        "neonatal_value_mapping": {"filename": neo_val.name, "rows": _csv_count(neo_val)},
    }


@router.post("/bahmni/import")
def trigger_bahmni_import(req: ImportRequest, current_user: Dict = Depends(require_operator)):
    input_csv = req.input_csv_path or req.input_csv
    if not input_csv:
        raise HTTPException(status_code=400, detail="Input transformed file path (.dhis2.json or .csv) is required.")

    target_val = getattr(req, "target", None) or getattr(req, "dhis2_target", "online")
    target_key = _infer_dhis2_target(req.dhis2_url, explicit_target=target_val)
    dhis2_creds = get_dhis2_credentials(target_key)
    resolved_dhis2_url = req.dhis2_url or dhis2_creds["base_url"]
    resolved_dhis2_user = req.dhis2_username or dhis2_creds["username"]
    resolved_dhis2_pass = req.dhis2_password or dhis2_creds["password"]

    job_title = f"{'[DRY RUN] ' if req.dry_run else ''}Bahmni Import to DHIS2 ({'Offline' if target_key == 'dhis2_offline' else ('MOH' if target_key == 'dhis2_moh' else 'Online')})"
    job_id = job_engine.submit_job(
        title=job_title,
        module="interop_bahmni_import",
        worker_func=run_bahmni_import_worker,
        worker_args={
            "dhis2_url": resolved_dhis2_url,
            "dhis2_username": resolved_dhis2_user,
            "dhis2_password": resolved_dhis2_pass,
            "input_csv_path": input_csv,
            "dry_run": req.dry_run,
            "use_tracker_api": req.use_tracker_api,
            "batch_size": req.batch_size,
            "atomic_mode": req.atomic_mode,
            "dhis2_tls_verify": dhis2_creds.get("tls_verify", True),
        },
        user_id=current_user.get("username", "system"),
    )
    return {"job_id": job_id, "title": job_title, "status": "submitted"}


@router.post("/bahmni/sync")
@router.post("/sync/bahmni")
def trigger_bahmni_sync(req: SyncPipelineRequest, current_user: Dict = Depends(require_operator)):
    target_val = getattr(req, "target", None) or getattr(req, "dhis2_target", "online")
    target_key = _infer_dhis2_target(req.dhis2_url, explicit_target=target_val)
    dhis2_creds = get_dhis2_credentials(target_key)
    emr_creds = get_emr_credentials("bahmni")

    resolved_emr_url = req.emr_base_url or emr_creds["base_url"]
    resolved_emr_user = req.emr_username or emr_creds["username"]
    resolved_emr_pass = req.emr_password or emr_creds["password"]

    resolved_dhis2_url = req.dhis2_url or dhis2_creds["base_url"]
    resolved_dhis2_user = req.dhis2_username or dhis2_creds["username"]
    resolved_dhis2_pass = req.dhis2_password or dhis2_creds["password"]

    if not resolved_emr_url or not resolved_emr_user:
        raise HTTPException(status_code=400, detail="OpenMRS / Bahmni URL and username are required.")
    if not resolved_dhis2_url or not resolved_dhis2_user:
        raise HTTPException(status_code=400, detail="DHIS2 URL and username are required.")

    selected_vtypes = normalize_visit_type_names(
        visit_type_name=req.visit_type_name,
        visit_type_names=req.visit_type_names,
    )
    if not selected_vtypes:
        raise HTTPException(status_code=400, detail="At least one visit type is required.")
    visit_type_label = format_visit_type_label(visit_type_names=selected_vtypes)

    fac_code = req.facility_code or resolve_facility_code(req.facility_name)
    assert_facility_access(current_user, facility_name=req.facility_name, facility_code=fac_code)
    try:
        norm_neonatal_target = validate_neonatal_target_for_run(
            req.neonatal_target,
            facility_code=fac_code,
            facility_name=req.facility_name,
            visit_type_name=visit_type_label,
            visit_type_names=selected_vtypes,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    target_tag = " (EMR -> NID)" if norm_neonatal_target == "nid" else ""
    job_title = f"{'[DRY RUN] ' if req.dry_run else ''}Bahmni Sync{target_tag}: {req.facility_name} ({visit_type_label})"
    job_id = job_engine.submit_job(
        title=job_title,
        module="interop_bahmni",
        worker_func=run_bahmni_pipeline_worker,
        worker_args={
            "emr_base_url": resolved_emr_url,
            "emr_username": resolved_emr_user,
            "emr_password": resolved_emr_pass,
            "facility_name": req.facility_name,
            "facility_code": fac_code,
            "visit_type_name": visit_type_label,
            "visit_type_names": selected_vtypes,
            "start_date": req.start_date,
            "end_date": req.end_date,
            "dhis2_url": resolved_dhis2_url,
            "dhis2_username": resolved_dhis2_user,
            "dhis2_password": resolved_dhis2_pass,
            "dry_run": req.dry_run,
            "output_dir": req.output_dir,
            "export_filename": req.export_filename,
            "transform_filename": req.transform_filename,
            "mapping_path": req.mapping_path,
            "dict_path": req.dict_path,
            "value_mapping_path": req.value_mapping_path,
            "mapping_mode": req.mapping_mode or "upload",
            "use_tracker_api": req.use_tracker_api,
            "batch_size": req.batch_size,
            "atomic_mode": req.atomic_mode,
            "emr_tls_verify": emr_creds.get("tls_verify", True),
            "dhis2_tls_verify": dhis2_creds.get("tls_verify", True),
            "incremental": req.incremental,
            "emit_fhir_bundle": req.emit_fhir_bundle,
            "push_fhir_shr": req.push_fhir_shr,
            "neonatal_target": norm_neonatal_target,
        },
        user_id=current_user.get("username", "system"),
    )
    return {"job_id": job_id, "title": job_title, "status": "submitted"}



# ==============================================================================
# OpenMRS 3 Workflows: 1. Export, 2. Transform, 3. Import, 4. Sync
# ==============================================================================
@router.post("/o3/export")
def trigger_o3_export(req: ExportRequest, current_user: Dict = Depends(require_operator)):
    emr_creds = get_emr_credentials("o3")
    resolved_emr_url = req.emr_base_url or emr_creds["base_url"]
    resolved_emr_user = req.emr_username or emr_creds["username"]
    resolved_emr_pass = req.emr_password or emr_creds["password"]

    if not resolved_emr_url or not resolved_emr_user:
        raise HTTPException(status_code=400, detail="OpenMRS 3 URL and username are required.")

    o3_vtypes = normalize_visit_type_names(
        visit_type_name=req.visit_type_name,
        visit_type_names=req.visit_type_names,
    )
    if not o3_vtypes:
        raise HTTPException(status_code=400, detail="Visit type is required.")
    o3_vtype = o3_vtypes[0]

    fac_code = req.facility_code or resolve_facility_code(req.facility_name)
    assert_facility_access(current_user, facility_name=req.facility_name, facility_code=fac_code)
    job_title = f"OpenMRS 3 Export: {req.facility_name} ({o3_vtype})"
    job_id = job_engine.submit_job(
        title=job_title,
        module="interop_o3_export",
        worker_func=run_o3_export_worker,
        worker_args={
            "emr_base_url": resolved_emr_url,
            "emr_username": resolved_emr_user,
            "emr_password": resolved_emr_pass,
            "facility_name": req.facility_name,
            "facility_code": fac_code,
            "visit_type_name": o3_vtype,
            "start_date": req.start_date,
            "end_date": req.end_date,
            "output_dir": req.output_dir,
            "filename": req.filename,
            "extraction_mode": req.extraction_mode,
            "output_format": req.output_format,
        },
        user_id=current_user.get("username", "system"),
    )
    return {"job_id": job_id, "title": job_title, "status": "submitted"}


@router.post("/o3/transform")
def trigger_o3_transform(req: TransformRequest, current_user: Dict = Depends(require_operator)):
    input_csv = req.input_csv_path or req.input_csv
    if not input_csv:
        raise HTTPException(status_code=400, detail="Input file path (.json or .csv) is required.")

    job_title = "OpenMRS 3 Transform Export"
    job_id = job_engine.submit_job(
        title=job_title,
        module="interop_o3_transform",
        worker_func=run_o3_transform_worker,
        worker_args={
            "input_csv_path": input_csv,
            "output_dir": req.output_dir,
            "filename": req.filename,
            "custom_mapping": req.custom_mapping or req.mapping_file or req.mapping_path,
            "custom_dict": req.custom_dict or req.dictionary_file or req.dict_path,
            "custom_value": req.custom_value or req.value_mapping_file or req.value_mapping_path,
            "output_format": req.output_format,
        },
        user_id=current_user.get("username", "system"),
    )
    return {"job_id": job_id, "title": job_title, "status": "submitted"}


@router.get("/o3/verify-mappings")
def verify_o3_mappings(current_user: Dict = Depends(get_current_user)):
    import openpyxl
    from backend.modules.interop.o3app.config import RESOURCES_DIR, O3_METADATA_PATH

    o3_dir = RESOURCES_DIR / "O3"
    mat_path = o3_dir / "EMR-DHIS2 Tracker O3 Maternal Mapping.xlsx"
    neo_path = o3_dir / "EMR-DHIS2 Tracker O3 Neonatal Mapping.xlsx"
    val_path = o3_dir / "EMR-DHIS2 Tracker O3 Value Mappings.csv"

    missing = [p.name for p in (mat_path, neo_path, val_path) if not p.is_file()]
    if missing:
        raise HTTPException(status_code=404, detail=f"Missing O3 mapping file(s): {', '.join(missing)}")

    wb_mat = openpyxl.load_workbook(mat_path, read_only=True)
    mat_rows = max(0, sum(1 for _ in wb_mat.active.iter_rows(values_only=True)) - 1) if wb_mat.active else 0
    wb_mat.close()

    wb_neo = openpyxl.load_workbook(neo_path, read_only=True)
    neo_rows = max(0, sum(1 for _ in wb_neo.active.iter_rows(values_only=True)) - 1) if wb_neo.active else 0
    wb_neo.close()

    with val_path.open("r", encoding="utf-8", errors="ignore") as f:
        val_rows = max(0, sum(1 for _ in f) - 1)

    meta_ok = O3_METADATA_PATH.is_file()

    return {
        "status": "verified",
        "directory": str(o3_dir),
        "maternal_mapping": {"filename": mat_path.name, "rows": mat_rows},
        "neonatal_mapping": {"filename": neo_path.name, "rows": neo_rows},
        "value_mapping": {"filename": val_path.name, "rows": val_rows},
        "metadata_json": {"filename": O3_METADATA_PATH.name, "exists": meta_ok},
    }


@router.post("/o3/import")
def trigger_o3_import(req: ImportRequest, current_user: Dict = Depends(require_operator)):
    input_csv = req.input_csv_path or req.input_csv
    if not input_csv:
        raise HTTPException(status_code=400, detail="Input transformed file path (.dhis2.json or .csv) is required.")

    target_val = getattr(req, "target", None) or getattr(req, "dhis2_target", "online")
    target_key = _infer_dhis2_target(req.dhis2_url, explicit_target=target_val)
    dhis2_creds = get_dhis2_credentials(target_key)
    resolved_dhis2_url = req.dhis2_url or dhis2_creds["base_url"]
    resolved_dhis2_user = req.dhis2_username or dhis2_creds["username"]
    resolved_dhis2_pass = req.dhis2_password or dhis2_creds["password"]

    job_title = f"{'[DRY RUN] ' if req.dry_run else ''}OpenMRS 3 Import to DHIS2 ({'Offline' if target_key == 'dhis2_offline' else ('MOH' if target_key == 'dhis2_moh' else 'Online')})"
    job_id = job_engine.submit_job(
        title=job_title,
        module="interop_o3_import",
        worker_func=run_o3_import_worker,
        worker_args={
            "dhis2_url": resolved_dhis2_url,
            "dhis2_username": resolved_dhis2_user,
            "dhis2_password": resolved_dhis2_pass,
            "input_csv_path": input_csv,
            "dry_run": req.dry_run,
            "use_tracker_api": req.use_tracker_api,
            "batch_size": req.batch_size,
            "atomic_mode": req.atomic_mode,
            "dhis2_tls_verify": dhis2_creds.get("tls_verify", True),
        },
        user_id=current_user.get("username", "system"),
    )
    return {"job_id": job_id, "title": job_title, "status": "submitted"}


@router.post("/o3/sync")
@router.post("/sync/o3")
def trigger_o3_sync(req: SyncPipelineRequest, current_user: Dict = Depends(require_operator)):
    target_val = getattr(req, "target", None) or getattr(req, "dhis2_target", "online")
    target_key = _infer_dhis2_target(req.dhis2_url, explicit_target=target_val)
    dhis2_creds = get_dhis2_credentials(target_key)
    emr_creds = get_emr_credentials("o3")

    resolved_emr_url = req.emr_base_url or emr_creds["base_url"]
    resolved_emr_user = req.emr_username or emr_creds["username"]
    resolved_emr_pass = req.emr_password or emr_creds["password"]

    resolved_dhis2_url = req.dhis2_url or dhis2_creds["base_url"]
    resolved_dhis2_user = req.dhis2_username or dhis2_creds["username"]
    resolved_dhis2_pass = req.dhis2_password or dhis2_creds["password"]

    if not resolved_emr_url or not resolved_emr_user:
        raise HTTPException(status_code=400, detail="OpenMRS 3 URL and username are required.")
    if not resolved_dhis2_url or not resolved_dhis2_user:
        raise HTTPException(status_code=400, detail="DHIS2 URL and username are required.")

    o3_vtypes = normalize_visit_type_names(
        visit_type_name=req.visit_type_name,
        visit_type_names=req.visit_type_names,
    )
    if not o3_vtypes:
        raise HTTPException(status_code=400, detail="Visit type is required.")
    o3_vtype = o3_vtypes[0]

    fac_code = req.facility_code or resolve_facility_code(req.facility_name)
    assert_facility_access(current_user, facility_name=req.facility_name, facility_code=fac_code)
    try:
        norm_neonatal_target = validate_neonatal_target_for_run(
            req.neonatal_target,
            facility_code=fac_code,
            facility_name=req.facility_name,
            visit_type_name=o3_vtype,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    target_tag = " (EMR -> NID)" if norm_neonatal_target == "nid" else ""
    job_title = f"{'[DRY RUN] ' if req.dry_run else ''}OpenMRS 3 Sync{target_tag}: {req.facility_name} ({o3_vtype})"
    job_id = job_engine.submit_job(
        title=job_title,
        module="interop_o3",
        worker_func=run_o3_pipeline_worker,
        worker_args={
            "emr_base_url": resolved_emr_url,
            "emr_username": resolved_emr_user,
            "emr_password": resolved_emr_pass,
            "facility_name": req.facility_name,
            "facility_code": fac_code,
            "visit_type_name": o3_vtype,
            "start_date": req.start_date,
            "end_date": req.end_date,
            "dhis2_url": resolved_dhis2_url,
            "dhis2_username": resolved_dhis2_user,
            "dhis2_password": resolved_dhis2_pass,
            "dry_run": req.dry_run,
            "output_dir": req.output_dir,
            "export_filename": req.export_filename,
            "transform_filename": req.transform_filename,
            "mapping_path": req.mapping_path,
            "dict_path": req.dict_path,
            "value_mapping_path": req.value_mapping_path,
            "extraction_mode": req.extraction_mode,
            "use_tracker_api": req.use_tracker_api,
            "batch_size": req.batch_size,
            "atomic_mode": req.atomic_mode,
            "emr_tls_verify": emr_creds.get("tls_verify", True),
            "dhis2_tls_verify": dhis2_creds.get("tls_verify", True),
            "incremental": req.incremental,
            "emit_fhir_bundle": req.emit_fhir_bundle,
            "push_fhir_shr": req.push_fhir_shr,
            "neonatal_target": norm_neonatal_target,
        },
        user_id=current_user.get("username", "system"),
    )
    return {"job_id": job_id, "title": job_title, "status": "submitted"}



# ==============================================================================
# Resume, Checkpoints, Schedules, OpenHIM Governance & Mappings Endpoints
# ==============================================================================
@router.post("/sync/resume")
def trigger_resume_sync(req: ResumeRequest, current_user: Dict = Depends(require_operator)):
    chk = get_checkpoint("interop", req.checkpoint_key) if req.checkpoint_key else load_sync_checkpoint()
    if isinstance(chk, dict) and (chk.get("facility_name") or chk.get("facility_code")):
        assert_facility_access(
            current_user,
            facility_name=chk.get("facility_name"),
            facility_code=chk.get("facility_code"),
        )
    job_title = "Resume Interrupted Direct Sync"
    job_id = job_engine.submit_job(
        title=job_title,
        module="interop_resume",
        worker_func=run_resume_worker,
        worker_args={
            "dhis2_target": req.dhis2_target,
            "dhis2_url": req.dhis2_url,
            "dhis2_username": req.dhis2_username,
            "dhis2_password": req.dhis2_password,
            "checkpoint_key": req.checkpoint_key,
            "use_tracker_api": req.use_tracker_api,
            "batch_size": req.batch_size,
        },
        user_id=current_user.get("username", "system"),
    )
    return {"job_id": job_id, "title": job_title, "status": "submitted"}


@router.get("/checkpoints")
def get_interop_checkpoints(
    limit: int = Query(default=25, ge=1, le=200),
    current_user: Dict = Depends(get_current_user),
):
    rows = list_checkpoints("interop", limit=limit)
    scoped = []
    for item in rows:
        data = item.get("data") if isinstance(item, dict) and isinstance(item.get("data"), dict) else item
        fname = (data or {}).get("facility_name") if isinstance(data, dict) else None
        fcode = (data or {}).get("facility_code") if isinstance(data, dict) else None
        if not fname and not fcode:
            scoped.append(item)
        elif user_can_access_facility(current_user, facility_name=fname, facility_code=fcode):
            scoped.append(item)
    return {"checkpoints": scoped}


@router.get("/schedules")
def get_interop_schedules(current_user: Dict = Depends(get_current_user)):
    all_scheds = list_schedules()
    scoped = [
        s for s in all_scheds
        if user_can_access_facility(current_user, facility_name=s.get("facility_name"), facility_code=s.get("facility_code"))
    ]
    return {"schedules": scoped}


@router.post("/schedules")
def create_interop_schedule(
    req: ScheduleCreateRequest,
    current_user: Dict = Depends(require_operator),
):
    fac_code = req.facility_code or resolve_facility_code(req.facility_name)
    assert_facility_access(current_user, facility_name=req.facility_name, facility_code=fac_code)
    try:
        sched = create_schedule(
            name=req.name,
            system=req.system,
            extraction_mode=req.extraction_mode,
            facility_name=req.facility_name,
            facility_code=fac_code,
            visit_type_name=req.visit_type_name or "",
            visit_type_names=req.visit_type_names,
            dhis2_target=req.dhis2_target,
            cron_expr=req.cron_expr,
            lookback_days=req.lookback_days,
            mapping_mode=req.mapping_mode,
            dry_run=req.dry_run,
            use_tracker_api=req.use_tracker_api,
            batch_size=req.batch_size,
            atomic_mode=req.atomic_mode,
            incremental=req.incremental,
            emit_fhir_bundle=req.emit_fhir_bundle,
            push_fhir_shr=req.push_fhir_shr,
            neonatal_target=req.neonatal_target,
            enabled=req.enabled,
            created_by=current_user.get("username", "system"),
        )
        return {"status": "created", "schedule": sched}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.put("/schedules/{schedule_id}")
def update_interop_schedule(
    schedule_id: str,
    req: ScheduleUpdateRequest,
    current_user: Dict = Depends(require_operator),
):
    existing = get_schedule(schedule_id)
    if not existing:
        raise HTTPException(status_code=404, detail="Schedule not found.")
    assert_facility_access(
        current_user,
        facility_name=existing.get("facility_name"),
        facility_code=existing.get("facility_code"),
    )
    if req.facility_name is not None or req.facility_code is not None:
        new_fname = req.facility_name or existing.get("facility_name") or ""
        new_fcode = req.facility_code or resolve_facility_code(new_fname)
        assert_facility_access(current_user, facility_name=new_fname, facility_code=new_fcode)
    try:
        updated = update_schedule(schedule_id, req.model_dump(exclude_none=True))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if not updated:
        raise HTTPException(status_code=404, detail="Schedule not found.")
    return {"status": "updated", "schedule": updated}


@router.delete("/schedules/{schedule_id}")
def delete_interop_schedule(
    schedule_id: str,
    current_user: Dict = Depends(require_operator),
):
    existing = get_schedule(schedule_id)
    if not existing:
        raise HTTPException(status_code=404, detail="Schedule not found.")
    assert_facility_access(
        current_user,
        facility_name=existing.get("facility_name"),
        facility_code=existing.get("facility_code"),
    )
    if not delete_schedule(schedule_id):
        raise HTTPException(status_code=404, detail="Schedule not found.")
    return {"status": "deleted", "schedule_id": schedule_id}


@router.post("/schedules/{schedule_id}/run")
def run_interop_schedule_now(
    schedule_id: str,
    current_user: Dict = Depends(require_operator),
):
    existing = get_schedule(schedule_id)
    if not existing:
        raise HTTPException(status_code=404, detail="Schedule not found.")
    assert_facility_access(
        current_user,
        facility_name=existing.get("facility_name"),
        facility_code=existing.get("facility_code"),
    )
    try:
        res = trigger_schedule_now(schedule_id, triggered_by=current_user.get("username", "operator"))
        return {"status": "submitted", **res}
    except KeyError:
        raise HTTPException(status_code=404, detail="Schedule not found.")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/openhim/config")
def get_openhim_descriptor(current_user: Dict = Depends(get_current_user)):
    return {
        "mediator": build_openhim_mediator_config(mediator_port=settings.BACKEND_PORT),
        "tls_verify_default": settings.TLS_VERIFY_DEFAULT,
        "openhim_core_configured": bool((settings.OPENHIM_CORE_URL or "").strip()),
        "channel_auth_configured": bool((settings.OPENHIM_SHARED_SECRET or "").strip()),
        "mtls_configured": bool((settings.OPENHIM_CLIENT_CERT_PATH or "").strip()),
        "database_backend": get_database_backend_info(),
    }


@router.post("/openhim/register")
def trigger_openhim_register(
    req: OpenHIMRegisterRequest,
    current_user: Dict = Depends(require_admin),
):
    try:
        return register_openhim_mediator(
            core_url=req.core_url,
            username=req.username,
            password=req.password,
            verify_tls=req.verify_tls,
            client_cert_pem=req.client_cert_pem,
            client_key_pem=req.client_key_pem,
        )
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"OpenHIM registration failed: {exc}")


@router.post("/openhim/heartbeat")
def trigger_openhim_heartbeat(current_user: Dict = Depends(require_operator)):
    ok = send_openhim_heartbeat(uptime_seconds=60.0)
    return {"ok": ok, "openhim_core_configured": bool((settings.OPENHIM_CORE_URL or "").strip())}


@router.get("/openhim/audit")
def get_openhim_audit_trail(
    limit: int = Query(default=100, ge=1, le=500),
    current_user: Dict = Depends(get_current_user),
):
    return {"logs": list_openhim_audit_logs(limit=limit)}


# ==============================================================================
# Watermarks, PHI Protection, Terminology/OCL, FHIR Bundles, Analytics & Alerts
# ==============================================================================
@router.get("/watermarks")
def get_interop_watermarks(current_user: Dict = Depends(get_current_user)):
    wms = [
        w for w in list_watermarks()
        if user_can_access_facility(current_user, facility_name=w.get("facility_name"), facility_code=w.get("facility_code"))
    ]
    return {"watermarks": wms}


@router.delete("/watermarks/{watermark_key:path}")
def reset_interop_watermark(
    watermark_key: str,
    current_user: Dict = Depends(require_operator),
):
    target_wm = next((w for w in list_watermarks() if w.get("watermark_key") == watermark_key), None)
    if not target_wm:
        raise HTTPException(status_code=404, detail="Watermark not found.")
    assert_facility_access(
        current_user,
        facility_name=target_wm.get("facility_name"),
        facility_code=target_wm.get("facility_code"),
    )
    if not delete_watermark(watermark_key):
        raise HTTPException(status_code=404, detail="Watermark not found.")
    return {"status": "deleted", "watermark_key": watermark_key}


@router.get("/phi/status")
def phi_staging_status(current_user: Dict = Depends(get_current_user)):
    return get_phi_staging_status()


@router.post("/phi/purge")
def phi_staging_purge(
    req: PhiPurgeRequest,
    current_user: Dict = Depends(require_admin),
):
    return purge_expired_phi_artifacts(
        retention_hours=req.retention_hours,
        force_all=req.force_all,
        preserve_resumable_checkpoint=req.preserve_resumable_checkpoint,
    )


@router.get("/terminology")
def get_terminology_bindings(
    source_system: Optional[str] = Query(default=None),
    current_user: Dict = Depends(get_current_user),
):
    return {"bindings": list_terminology_bindings(source_system=source_system)}


@router.post("/terminology")
def save_terminology_binding(
    req: TerminologyBindingRequest,
    current_user: Dict = Depends(require_operator),
):
    try:
        b = upsert_terminology_binding(
            source_system=req.source_system,
            source_code=req.source_code,
            source_display=req.source_display,
            dhis2_data_element_uid=req.dhis2_data_element_uid,
            dhis2_stage=req.dhis2_stage,
            dhis2_field_name=req.dhis2_field_name,
            value_map=req.value_map,
        )
        return {"status": "saved", "binding": b}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.delete("/terminology/{binding_id}")
def remove_terminology_binding(
    binding_id: int,
    current_user: Dict = Depends(require_operator),
):
    if not delete_terminology_binding(binding_id):
        raise HTTPException(status_code=404, detail="Terminology binding not found.")
    return {"status": "deleted", "id": binding_id}


@router.get("/terminology/concept-map")
def get_fhir_concept_map(current_user: Dict = Depends(get_current_user)):
    return export_fhir_concept_map()


@router.post("/terminology/concept-map")
def upload_fhir_concept_map(
    concept_map: Dict[str, Any] = Body(...),
    current_user: Dict = Depends(require_operator),
):
    try:
        return import_fhir_concept_map(concept_map)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/terminology/sync-ocl")
def trigger_ocl_sync(
    req: OclSyncRequest,
    current_user: Dict = Depends(require_operator),
):
    try:
        return sync_from_ocl(
            org=req.org,
            source=req.source,
            ocl_url=req.ocl_url,
            token=req.token,
            resource_type=req.resource_type,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"OCL terminology sync failed: {exc}")


def _load_latest_fhir_bundle(current_user: Optional[Dict] = None) -> tuple[Dict[str, Any], Path, Dict[str, Any]]:
    import json as _json

    ptr = latest_fhir_bundle_pointer()
    if not ptr.is_file():
        raise HTTPException(status_code=404, detail="No canonical FHIR R4 Bundle has been emitted yet.")
    meta = _json.loads(ptr.read_text(encoding="utf-8"))
    if current_user is not None and meta.get("facility_code"):
        assert_facility_access(current_user, facility_code=meta.get("facility_code"))
    bpath = Path(meta.get("bundle_path", ""))
    if not bpath.is_file():
        raise HTTPException(status_code=404, detail="Latest FHIR R4 Bundle file is no longer on disk.")
    if is_encrypted_artifact(bpath):
        raw_text = decrypt_file_bytes(bpath).decode("utf-8")
    else:
        raw_text = bpath.read_text(encoding="utf-8")
    bundle = _json.loads(raw_text)
    return bundle, bpath, meta


@router.get("/fhir/metadata")
def get_fhir_capability_statement(request: Request):
    """Standard HL7 FHIR R4 CapabilityStatement endpoint (/metadata)."""
    cap = build_capability_statement(base_url=str(request.base_url))
    return JSONResponse(content=cap, media_type="application/fhir+json")


@router.get("/fhir/bundle/latest")
def download_latest_fhir_bundle(current_user: Dict = Depends(get_current_user)):
    bundle, bpath, _meta = _load_latest_fhir_bundle(current_user=current_user)
    if is_encrypted_artifact(bpath):
        import json as _json
        return Response(
            content=_json.dumps(bundle, indent=2, ensure_ascii=False).encode("utf-8"),
            media_type="application/fhir+json",
            headers={"Content-Disposition": f'attachment; filename="{bpath.name}"'},
        )
    return FileResponse(path=str(bpath), filename=bpath.name, media_type="application/fhir+json")


@router.get("/fhir/bundle/latest/info")
def get_latest_fhir_bundle_info(current_user: Dict = Depends(get_current_user)):
    import json as _json

    ptr = latest_fhir_bundle_pointer()
    if not ptr.is_file():
        return {"available": False}
    try:
        meta = _json.loads(ptr.read_text(encoding="utf-8"))
        if meta.get("facility_code") and not user_can_access_facility(current_user, facility_code=meta.get("facility_code")):
            return {"available": False}
        bpath = Path(meta.get("bundle_path", ""))
        return {
            "available": bpath.is_file(),
            "filename": bpath.name if bpath.is_file() else "",
            **meta,
        }
    except Exception:
        return {"available": False}


@router.get("/fhir/bundle/latest/ndjson")
def download_latest_fhir_ndjson(current_user: Dict = Depends(get_current_user)):
    bundle, bpath, _meta = _load_latest_fhir_bundle(current_user=current_user)
    zip_path = bpath.with_name(f"{bpath.stem}.ndjson.zip")
    write_fhir_ndjson_zip(bundle, zip_path)
    return FileResponse(path=str(zip_path), filename=zip_path.name, media_type="application/zip")


@router.post("/fhir/validate")
def validate_fhir_bundle_endpoint(
    payload: Optional[Dict[str, Any]] = Body(default=None),
    remote: bool = Query(default=False, description="Also invoke $validate on configured external FHIR SHR"),
    current_user: Dict = Depends(get_current_user),
):
    from backend.modules.interop.clients.fhir_client import FhirR4Client

    if payload and isinstance(payload, dict) and payload.get("resourceType") == "Bundle":
        bundle = payload
        source = "request_body"
    elif payload and isinstance(payload, dict) and isinstance(payload.get("bundle"), dict):
        bundle = payload["bundle"]
        source = "request_body"
    else:
        bundle, bpath, _meta = _load_latest_fhir_bundle(current_user=current_user)
        source = bpath.name

    result = validate_fhir_r4_bundle(bundle)
    response: Dict[str, Any] = {**result, "source": source}

    if remote:
        if current_user.get("role") not in ("admin", "operator"):
            raise HTTPException(status_code=403, detail="Operator or Admin role required for remote SHR $validate.")
        shr_creds = get_fhir_shr_credentials()
        if not shr_creds.get("base_url"):
            response["remote_validation"] = {
                "attempted": False,
                "error": "External FHIR SHR server is not configured in Settings.",
            }
        else:
            try:
                client = FhirR4Client(
                    base_url=shr_creds["base_url"],
                    username=shr_creds.get("username") or "",
                    password=shr_creds.get("password") or "",
                    tls_verify=shr_creds.get("tls_verify", True),
                    external_fhir=True,
                )
                remote_oo = client.validate_bundle_remote(bundle)
                response["remote_validation"] = {
                    "attempted": True,
                    "target_url": client.base_url,
                    "operation_outcome": remote_oo,
                }
            except Exception as exc:
                response["remote_validation"] = {
                    "attempted": True,
                    "target_url": shr_creds["base_url"],
                    "error": str(exc),
                }

    return response


@router.post("/fhir/push")
def push_fhir_bundle_to_shr(
    payload: Optional[Dict[str, Any]] = Body(default=None),
    current_user: Dict = Depends(require_operator),
):
    from backend.modules.interop.clients.fhir_client import FhirR4Client

    opts = payload if isinstance(payload, dict) else {}
    if opts.get("resourceType") == "Bundle":
        bundle = dict(opts)
        source = "request_body"
    elif isinstance(opts.get("bundle"), dict):
        bundle = dict(opts["bundle"])
        source = "request_body"
    else:
        bundle, bpath, _meta = _load_latest_fhir_bundle(current_user=current_user)
        bundle = dict(bundle)
        source = bpath.name

    # Upgrade a collection Bundle to a transaction Bundle automatically if needed for SHR ingestion
    if bundle.get("type") != "transaction":
        upgraded_entries = []
        for entry in bundle.get("entry") or []:
            if not isinstance(entry, dict):
                continue
            new_e = dict(entry)
            res = new_e.get("resource") if isinstance(new_e.get("resource"), dict) else {}
            rt = str(res.get("resourceType") or "")
            rid = str(res.get("id") or "")
            if rt and not new_e.get("request"):
                if rid:
                    new_e["request"] = {"method": "PUT", "url": f"{rt}/{rid}"}
                else:
                    new_e["request"] = {"method": "POST", "url": rt}
            upgraded_entries.append(new_e)
        bundle["type"] = "transaction"
        bundle.pop("total", None)
        bundle["entry"] = upgraded_entries

    validation = validate_fhir_r4_bundle(bundle)
    if not validation["valid"] and not opts.get("skip_validation"):
        raise HTTPException(
            status_code=422,
            detail={
                "message": f"FHIR R4 Bundle failed validation with {validation['errors']} error(s).",
                "validation": validation,
            },
        )

    shr_creds = get_fhir_shr_credentials()
    target_url = str(opts.get("base_url") or shr_creds.get("base_url") or "").strip()
    target_user = str(opts.get("username") if opts.get("username") is not None else (shr_creds.get("username") or ""))
    target_pass = str(opts.get("password") if opts.get("password") is not None else (shr_creds.get("password") or ""))
    bearer_token = str(opts.get("bearer_token") or "")

    if not target_url:
        raise HTTPException(
            status_code=400,
            detail="External FHIR R4 Server / Shared Health Record (fhir_shr) is not configured in Settings.",
        )

    try:
        client = FhirR4Client(
            base_url=target_url,
            username=target_user,
            password=target_pass,
            bearer_token=bearer_token,
            tls_verify=shr_creds.get("tls_verify", True),
            external_fhir=True,
        )
        chunks = chunk_fhir_transaction_bundle(bundle, max_patients=25)
        shr_resps = [client.post_transaction_bundle(ch_b) for ch_b in chunks]
        shr_resp = shr_resps[0] if len(shr_resps) == 1 else {"chunks": len(shr_resps), "responses": shr_resps}
        return {
            "status": "pushed",
            "source": source,
            "target_url": client.base_url,
            "bundle_id": bundle.get("id"),
            "total_entries": len(bundle.get("entry") or []),
            "chunks_sent": len(chunks),
            "validation": {
                "valid": validation["valid"],
                "errors": validation["errors"],
                "warnings": validation["warnings"],
                "resource_counts": validation["resource_counts"],
            },
            "shr_response": shr_resp,
        }
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"FHIR SHR transaction push failed: {exc}")


@router.get("/fhir/audit-events")
def export_fhir_audit_events(
    limit: int = Query(default=100, ge=1, le=1000),
    current_user: Dict = Depends(get_current_user),
):
    logs = list_openhim_audit_logs(limit=limit)
    bundle = audit_logs_to_fhir_bundle(logs)
    return JSONResponse(content=bundle, media_type="application/fhir+json")


@router.get("/analytics")
def get_interop_analytics(current_user: Dict = Depends(get_current_user)):
    return get_evaluation_summary()


@router.get("/metrics", response_class=PlainTextResponse)
def get_interop_prometheus_metrics():
    return PlainTextResponse(
        content=render_prometheus_metrics(),
        media_type="text/plain; version=0.0.4; charset=utf-8",
    )


@router.get("/alerts")
def get_interop_alerts(current_user: Dict = Depends(get_current_user)):
    return {"channels": list_alert_channels()}


@router.post("/alerts")
def add_interop_alert(
    req: AlertChannelCreateRequest,
    current_user: Dict = Depends(require_admin),
):
    try:
        ch = create_alert_channel(
            name=req.name,
            channel_type=req.channel_type,
            target=req.target,
            secret=req.secret,
            on_failure=req.on_failure,
            on_high_error_rate=req.on_high_error_rate,
            error_rate_threshold=req.error_rate_threshold,
            enabled=req.enabled,
        )
        return {"status": "created", "channel": ch}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.delete("/alerts/{channel_id}")
def remove_interop_alert(
    channel_id: str,
    current_user: Dict = Depends(require_admin),
):
    if not delete_alert_channel(channel_id):
        raise HTTPException(status_code=404, detail="Alert channel not found.")
    return {"status": "deleted", "id": channel_id}


@router.post("/alerts/{channel_id}/test")
def test_interop_alert(
    channel_id: str,
    current_user: Dict = Depends(require_admin),
):
    results = dispatch_sync_alert(
        event_type="test_alert",
        summary="IMNID Hub Alert Channel Test Notification",
        details={"triggered_by": current_user.get("username", "admin")},
        channel_id=channel_id,
    )
    if not results:
        raise HTTPException(status_code=404, detail="Alert channel not found.")
    return {"results": results}


@router.get("/mappings/values")
def get_values(
    system: str = Query(default="bahmni", description="bahmni or o3"),
    program: str = Query(default="maternal", description="maternal or neonatal"),
    custom_path: Optional[str] = Query(default=None),
    current_user: Dict = Depends(get_current_user),
):
    try:
        return get_value_mappings(system, program, custom_path=custom_path)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.put("/mappings/values")
def update_values(
    payload: ValueMappingUpdateRequest,
    current_user: Dict = Depends(require_operator),
):
    try:
        return save_value_mappings(
            payload.system,
            payload.program,
            payload.mappings,
            payload.custom_filename,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/mappings/values/backups")
def get_backups(
    system: str = Query(default="bahmni"),
    program: str = Query(default="maternal"),
    current_user: Dict = Depends(get_current_user),
):
    return {"backups": list_value_mapping_backups(system, program)}


@router.post("/mappings/values/restore")
def restore_backup(
    payload: RestoreBackupRequest,
    current_user: Dict = Depends(require_operator),
):
    try:
        return restore_value_mapping_backup(payload.system, payload.program, payload.backup_filename)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.get("/mappings/values/files")
def list_available_files(current_user: Dict = Depends(get_current_user)):
    return {"files": get_available_mapping_files()}


@router.get("/download/{filename:path}")
async def download_artifact(
    filename: str,
    current_user: Dict = Depends(get_current_user),
):
    from backend.core.storage import resolve_export_file, build_file_response

    file_path = resolve_export_file(filename)
    if not file_path or not file_path.exists():
        raise HTTPException(status_code=404, detail="File not found")

    return build_file_response(file_path)

