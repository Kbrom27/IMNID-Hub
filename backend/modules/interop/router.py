import os
import platform
import shutil
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query, Body, Request, UploadFile, File, Form
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from backend.core.config import settings
from backend.core.database import list_checkpoints, list_openhim_audit_logs
from backend.routers.auth import get_current_user, require_admin, require_operator
from backend.core.jobs.engine import job_engine
from backend.modules.interop.openhim import build_openhim_mediator_config, register_openhim_mediator
from backend.modules.interop.scheduler import (
    create_schedule,
    delete_schedule,
    get_schedule,
    list_schedules,
    trigger_schedule_now,
    update_schedule,
)
from backend.modules.interop.service import (
    get_dhis2_credentials,
    get_emr_credentials,
    get_sync_status,
    get_value_mappings,
    save_value_mappings,
    list_value_mapping_backups,
    restore_value_mapping_backup,
    get_available_mapping_files,
    get_visit_types,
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
from backend.modules.interop.config import FACILITIES, FACILITY_CODES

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
    visit_type_name: str
    start_date: str
    end_date: str
    output_dir: Optional[str] = None
    filename: Optional[str] = None
    extraction_mode: str = "auto"  # "auto" (FHIR R4 + REST), "fhir", or "rest"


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
    batch_size: int = 50
    atomic_mode: str = "OBJECT"


class SyncPipelineRequest(BaseModel):
    emr_base_url: Optional[str] = None
    emr_username: Optional[str] = None
    emr_password: Optional[str] = None
    facility_name: str
    facility_code: Optional[str] = None
    visit_type_name: str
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
    batch_size: int = 50
    atomic_mode: str = "OBJECT"


class ResumeRequest(BaseModel):
    dhis2_target: Optional[str] = None  # "dhis2_online" | "dhis2_offline" | "online" | "offline"
    dhis2_url: Optional[str] = None
    dhis2_username: Optional[str] = None
    dhis2_password: Optional[str] = None
    checkpoint_key: Optional[str] = None
    use_tracker_api: bool = True
    batch_size: int = 50


class ScheduleCreateRequest(BaseModel):
    name: str
    system: str = "bahmni"  # "bahmni" or "o3"
    extraction_mode: str = "auto"
    facility_name: str
    facility_code: Optional[str] = ""
    visit_type_name: str
    dhis2_target: str = "online"
    cron_expr: str = "0 2 * * *"
    lookback_days: int = 1
    mapping_mode: str = "upload"
    dry_run: bool = False
    use_tracker_api: bool = True
    enabled: bool = True


class ScheduleUpdateRequest(BaseModel):
    name: Optional[str] = None
    system: Optional[str] = None
    extraction_mode: Optional[str] = None
    facility_name: Optional[str] = None
    facility_code: Optional[str] = None
    visit_type_name: Optional[str] = None
    dhis2_target: Optional[str] = None
    cron_expr: Optional[str] = None
    lookback_days: Optional[int] = None
    mapping_mode: Optional[str] = None
    dry_run: Optional[bool] = None
    use_tracker_api: Optional[bool] = None
    enabled: Optional[bool] = None


class OpenHIMRegisterRequest(BaseModel):
    core_url: Optional[str] = None
    username: Optional[str] = None
    password: Optional[str] = None
    verify_tls: Optional[bool] = True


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
def list_facilities(current_user: Dict = Depends(get_current_user)):
    return {
        "facilities": [{"name": f[0], "code": f[1]} for f in FACILITIES]
    }


@router.get("/visit-types")
def fetch_visit_types(
    system: str = Query(default="bahmni", description="bahmni or o3"),
    url: Optional[str] = Query(default=None),
    username: Optional[str] = Query(default=None),
    password: Optional[str] = Query(default=None),
    current_user: Dict = Depends(get_current_user),
):
    try:
        types = get_visit_types(system=system, url=url, username=username, password=password)
        return {"status": "success", "visit_types": types}
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Failed to load visit types: {str(e)}")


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

    with open(dest_path, "wb") as buffer:
        shutil.copyfileobj(file.file, buffer)

    return {
        "status": "success",
        "filename": safe_name,
        "filepath": str(dest_path),
        "size": dest_path.stat().st_size,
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

    # Linux desktop (only when graphical display is active)
    if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        return {"available": False, "path": "", "canceled": False}

    zenity = shutil.which("zenity")
    if zenity:
        try:
            cmd = [zenity, "--file-selection", "--directory", "--title=Select Output Folder"]
            if start_dir:
                cmd.append(f"--filename={start_dir.rstrip('/')}/")
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
            if proc.returncode == 0:
                selected = (proc.stdout or "").strip()
                return {"available": True, "path": selected, "canceled": not bool(selected)}
            if proc.returncode == 1:
                return {"available": True, "path": "", "canceled": True}
        except Exception:
            pass

    kdialog = shutil.which("kdialog")
    if kdialog:
        try:
            cmd = [kdialog, "--getexistingdirectory", start_dir or str(Path.home()), "--title", "Select Output Folder"]
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
            if proc.returncode == 0:
                selected = (proc.stdout or "").strip()
                return {"available": True, "path": selected, "canceled": not bool(selected)}
            if proc.returncode == 1:
                return {"available": True, "path": "", "canceled": True}
        except Exception:
            pass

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

    fac_code = req.facility_code or FACILITY_CODES.get(req.facility_name, "")
    job_title = f"Bahmni Export: {req.facility_name} ({req.visit_type_name})"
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
            "visit_type_name": req.visit_type_name,
            "start_date": req.start_date,
            "end_date": req.end_date,
            "output_dir": req.output_dir,
            "filename": req.filename,
        },
        user_id=current_user.get("username", "system"),
    )
    return {"job_id": job_id, "title": job_title, "status": "submitted"}


@router.post("/bahmni/transform")
def trigger_bahmni_transform(req: TransformRequest, current_user: Dict = Depends(require_operator)):
    input_csv = req.input_csv_path or req.input_csv
    if not input_csv:
        raise HTTPException(status_code=400, detail="Input CSV file path is required.")

    job_title = "Bahmni Transform CSV"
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
        raise HTTPException(status_code=400, detail="Input CSV file path is required.")

    target_val = getattr(req, "target", None) or getattr(req, "dhis2_target", "online")
    target_key = "dhis2_offline" if target_val == "offline" else "dhis2_online"
    dhis2_creds = get_dhis2_credentials(target_key)
    resolved_dhis2_url = req.dhis2_url or dhis2_creds["base_url"]
    resolved_dhis2_user = req.dhis2_username or dhis2_creds["username"]
    resolved_dhis2_pass = req.dhis2_password or dhis2_creds["password"]

    job_title = f"{'[DRY RUN] ' if req.dry_run else ''}Bahmni Import to DHIS2 ({'Offline' if target_val == 'offline' else 'Online'})"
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
    target_key = "dhis2_offline" if target_val == "offline" else "dhis2_online"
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

    fac_code = req.facility_code or FACILITY_CODES.get(req.facility_name, "")

    job_title = f"{'[DRY RUN] ' if req.dry_run else ''}Bahmni Sync: {req.facility_name} ({req.visit_type_name})"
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
            "visit_type_name": req.visit_type_name,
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

    fac_code = req.facility_code or FACILITY_CODES.get(req.facility_name, "")
    job_title = f"OpenMRS 3 Export: {req.facility_name} ({req.visit_type_name})"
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
            "visit_type_name": req.visit_type_name,
            "start_date": req.start_date,
            "end_date": req.end_date,
            "output_dir": req.output_dir,
            "filename": req.filename,
            "extraction_mode": req.extraction_mode,
        },
        user_id=current_user.get("username", "system"),
    )
    return {"job_id": job_id, "title": job_title, "status": "submitted"}


@router.post("/o3/transform")
def trigger_o3_transform(req: TransformRequest, current_user: Dict = Depends(require_operator)):
    input_csv = req.input_csv_path or req.input_csv
    if not input_csv:
        raise HTTPException(status_code=400, detail="Input CSV file path is required.")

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
        raise HTTPException(status_code=400, detail="Input CSV file path is required.")

    target_val = getattr(req, "target", None) or getattr(req, "dhis2_target", "online")
    target_key = "dhis2_offline" if target_val == "offline" else "dhis2_online"
    dhis2_creds = get_dhis2_credentials(target_key)
    resolved_dhis2_url = req.dhis2_url or dhis2_creds["base_url"]
    resolved_dhis2_user = req.dhis2_username or dhis2_creds["username"]
    resolved_dhis2_pass = req.dhis2_password or dhis2_creds["password"]

    job_title = f"{'[DRY RUN] ' if req.dry_run else ''}OpenMRS 3 Import to DHIS2 ({'Offline' if target_val == 'offline' else 'Online'})"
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
    target_key = "dhis2_offline" if target_val == "offline" else "dhis2_online"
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

    fac_code = req.facility_code or FACILITY_CODES.get(req.facility_name, "")

    job_title = f"{'[DRY RUN] ' if req.dry_run else ''}OpenMRS 3 Sync: {req.facility_name} ({req.visit_type_name})"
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
            "visit_type_name": req.visit_type_name,
            "start_date": req.start_date,
            "end_date": req.end_date,
            "dhis2_url": resolved_dhis2_url,
            "dhis2_username": resolved_dhis2_user,
            "dhis2_password": resolved_dhis2_pass,
            "dry_run": req.dry_run,
            "output_dir": req.output_dir,
            "export_filename": req.export_filename,
            "transform_filename": req.transform_filename,
            "extraction_mode": req.extraction_mode,
            "use_tracker_api": req.use_tracker_api,
            "batch_size": req.batch_size,
            "atomic_mode": req.atomic_mode,
            "emr_tls_verify": emr_creds.get("tls_verify", True),
            "dhis2_tls_verify": dhis2_creds.get("tls_verify", True),
        },
        user_id=current_user.get("username", "system"),
    )
    return {"job_id": job_id, "title": job_title, "status": "submitted"}



# ==============================================================================
# Resume, Checkpoints, Schedules, OpenHIM Governance & Mappings Endpoints
# ==============================================================================
@router.post("/sync/resume")
def trigger_resume_sync(req: ResumeRequest, current_user: Dict = Depends(require_operator)):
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
    return {"checkpoints": list_checkpoints("interop", limit=limit)}


@router.get("/schedules")
def get_interop_schedules(current_user: Dict = Depends(get_current_user)):
    return {"schedules": list_schedules()}


@router.post("/schedules")
def create_interop_schedule(
    req: ScheduleCreateRequest,
    current_user: Dict = Depends(require_operator),
):
    try:
        sched = create_schedule(
            name=req.name,
            system=req.system,
            extraction_mode=req.extraction_mode,
            facility_name=req.facility_name,
            facility_code=req.facility_code or "",
            visit_type_name=req.visit_type_name,
            dhis2_target=req.dhis2_target,
            cron_expr=req.cron_expr,
            lookback_days=req.lookback_days,
            mapping_mode=req.mapping_mode,
            dry_run=req.dry_run,
            use_tracker_api=req.use_tracker_api,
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
    if not delete_schedule(schedule_id):
        raise HTTPException(status_code=404, detail="Schedule not found.")
    return {"status": "deleted", "schedule_id": schedule_id}


@router.post("/schedules/{schedule_id}/run")
def run_interop_schedule_now(
    schedule_id: str,
    current_user: Dict = Depends(require_operator),
):
    try:
        res = trigger_schedule_now(schedule_id, triggered_by=current_user.get("username", "operator"))
        return {"status": "submitted", **res}
    except KeyError:
        raise HTTPException(status_code=404, detail="Schedule not found.")


@router.get("/openhim/config")
def get_openhim_descriptor(current_user: Dict = Depends(get_current_user)):
    return {
        "mediator": build_openhim_mediator_config(mediator_port=settings.BACKEND_PORT),
        "tls_verify_default": settings.TLS_VERIFY_DEFAULT,
        "openhim_core_configured": bool((settings.OPENHIM_CORE_URL or "").strip()),
        "channel_auth_configured": bool((settings.OPENHIM_SHARED_SECRET or "").strip()),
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
        )
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"OpenHIM registration failed: {exc}")


@router.get("/openhim/audit")
def get_openhim_audit_trail(
    limit: int = Query(default=100, ge=1, le=500),
    current_user: Dict = Depends(get_current_user),
):
    return {"logs": list_openhim_audit_logs(limit=limit)}


@router.get("/mappings/values")
def get_values(
    system: str = Query(default="bahmni", description="bahmni or o3"),
    program: str = Query(default="maternal", description="maternal or neonatal"),
    custom_path: Optional[str] = Query(default=None),
    current_user: Dict = Depends(get_current_user),
):
    return get_value_mappings(system, program, custom_path=custom_path)


@router.put("/mappings/values")
def update_values(
    payload: ValueMappingUpdateRequest,
    current_user: Dict = Depends(require_operator),
):
    return save_value_mappings(
        payload.system,
        payload.program,
        payload.mappings,
        payload.custom_filename,
    )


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

