"""FastAPI Router for the Server Management module (/api/server-management)."""

from __future__ import annotations

import shutil
import uuid
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from backend.core.jobs.engine import job_engine
from backend.routers.auth import get_current_user
from backend.modules.server_management.scheduler import (
    create_backup_schedule,
    delete_backup_schedule,
    get_backup_schedule,
    list_backup_schedules,
    trigger_backup_schedule_now,
    update_backup_schedule,
)
from backend.modules.server_management.service import (
    DEFAULT_BACKUP_DIR,
    DEFAULT_FILENAME_PREFIX,
    create_host_directory,
    delete_backup_file,
    detect_openmrs_environment,
    format_bytes,
    get_bahmni_ssh_vault_summary,
    get_default_backup_dir,
    get_restore_upload_dir,
    list_backup_files,
    list_server_subdirectories,
    normalize_deployment_type,
    normalize_emr_system,
    normalize_file_format,
    normalize_target_mode,
    resolve_backup_directory,
    resolve_safe_backup_file,
    resolve_ssh_credentials,
    run_emr_restore_worker,
    run_openmrs_backup_worker,
    sanitize_filename_prefix,
    test_openmrs_backup_connection,
    _verify_backup_file,
)

router = APIRouter(
    prefix="/api/server-management",
    tags=["Server Management"],
    dependencies=[Depends(get_current_user)],
)


class BackupConnectionTestRequest(BaseModel):
    emr_system: str = Field(default="openmrs3")
    deployment_type: str = Field(default="auto")
    target_mode: str = Field(default="local")
    use_vault_ssh: bool = Field(default=False)
    container_name: str = Field(default="")
    project_dir: str = Field(default="")
    db_name: str = Field(default="openmrs")
    db_user: str = Field(default="")
    db_password: str = Field(default="")
    ssh_host: str = Field(default="")
    ssh_port: int = Field(default=22)
    ssh_username: str = Field(default="")
    ssh_password: str = Field(default="")
    ssh_use_sudo: bool = Field(default=False)


class ManualBackupRequest(BackupConnectionTestRequest):
    output_dir: str = Field(default=DEFAULT_BACKUP_DIR)
    filename_prefix: str = Field(default=DEFAULT_FILENAME_PREFIX)
    file_format: str = Field(default="sql.gz")
    retention_count: int = Field(default=30, ge=0, le=3650)


class DatabaseRestoreRequest(BackupConnectionTestRequest):
    source_type: str = Field(default="backup_dir")  # 'backup_dir' | 'uploaded'
    backup_dir: str = Field(default=DEFAULT_BACKUP_DIR)
    filename: str = Field(..., min_length=1)
    create_safety_backup: bool = Field(default=True)
    safety_backup_dir: str = Field(default=DEFAULT_BACKUP_DIR)
    restart_emr_service: bool = Field(default=True)
    confirm_text: str = Field(..., min_length=1)


class BackupScheduleCreateRequest(ManualBackupRequest):
    name: str = Field(..., min_length=1, max_length=160)
    cron_expr: str = Field(default="0 2 * * *")
    catch_up_missed: bool = Field(default=True)
    enabled: bool = Field(default=True)


class BackupScheduleUpdateRequest(BaseModel):
    name: Optional[str] = None
    emr_system: Optional[str] = None
    deployment_type: Optional[str] = None
    target_mode: Optional[str] = None
    use_vault_ssh: Optional[bool] = None
    container_name: Optional[str] = None
    project_dir: Optional[str] = None
    db_name: Optional[str] = None
    db_user: Optional[str] = None
    db_password: Optional[str] = None
    clear_db_credentials: Optional[bool] = None
    ssh_host: Optional[str] = None
    ssh_port: Optional[int] = None
    ssh_username: Optional[str] = None
    ssh_password: Optional[str] = None
    ssh_use_sudo: Optional[bool] = None
    output_dir: Optional[str] = None
    filename_prefix: Optional[str] = None
    file_format: Optional[str] = None
    retention_count: Optional[int] = Field(default=None, ge=0, le=3650)
    catch_up_missed: Optional[bool] = None
    cron_expr: Optional[str] = None
    enabled: Optional[bool] = None


class DeleteBackupFileRequest(BaseModel):
    output_dir: str = Field(default=DEFAULT_BACKUP_DIR)
    filename: str = Field(..., min_length=1)


class CreateHostDirectoryRequest(BaseModel):
    path: str = Field(..., min_length=1)


class NativeFolderPickerRequest(BaseModel):
    initial_dir: str = Field(default="")


@router.get("/openmrs/status")
def get_openmrs_server_status(
    output_dir: str = Query(default=""),
    container_name: str = Query(default=""),
    emr_system: str = Query(default="openmrs3"),
    deployment_type: str = Query(default="auto"),
):
    """Auto-detect local OpenMRS 3 or Bahmni stack, DB target, host platform, and backup folder status."""
    default_dir = get_default_backup_dir()
    safe_dir = default_dir if (not output_dir or str(output_dir).strip().lower().startswith("[local")) else output_dir
    try:
        resolved_dir = str(resolve_backup_directory(safe_dir))
    except ValueError:
        resolved_dir = default_dir
    return detect_openmrs_environment(
        emr_system=emr_system,
        deployment_type=deployment_type,
        target_mode="local",
        container_name=container_name,
        output_dir=resolved_dir,
    )


@router.get("/vault/bahmni-ssh")
def get_bahmni_ssh_vault_info():
    """Return non-secret summary of the saved `bahmni_ssh` server connection from Settings."""
    return get_bahmni_ssh_vault_summary()


@router.get("/filesystem/list")
def browse_server_filesystem(
    path: str = Query(default=""),
    show_hidden: bool = Query(default=False),
):
    """List directories (and Windows drives) anywhere on the host computer where IMNID Hub is installed."""
    return list_server_subdirectories(path or None, show_hidden=show_hidden)


@router.post("/filesystem/mkdir")
def make_host_directory(req: CreateHostDirectoryRequest):
    """Create a new backup directory anywhere writable on the host running IMNID Hub."""
    try:
        return create_host_directory(req.path)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except OSError as exc:
        raise HTTPException(status_code=400, detail=f"Could not create directory: {exc}")


@router.post("/filesystem/pick-native")
def pick_native_host_directory(
    request: Request,
    req: Optional[NativeFolderPickerRequest] = None,
):
    """Open the native OS folder dialog when IMNID Hub runs on a local desktop (Windows/macOS/Linux GUI)."""
    from backend.core.database import is_running_in_docker
    from backend.modules.interop.router import _pick_native_os_directory

    client_host = (request.client.host if request.client else "") or ""
    is_local_client = client_host in ("127.0.0.1", "::1", "localhost")
    if is_running_in_docker() or not is_local_client:
        return {"available": False, "path": "", "canceled": False}

    init_dir = str((req.initial_dir if req else "") or "").strip()
    return _pick_native_os_directory(initial_dir=init_dir)


@router.post("/openmrs/test-connection")
def test_openmrs_db_backup_connection(req: BackupConnectionTestRequest):
    """Test local or remote SSH connectivity to the OpenMRS 3 or Bahmni database."""
    try:
        return test_openmrs_backup_connection(
            emr_system=req.emr_system,
            deployment_type=req.deployment_type,
            target_mode=req.target_mode,
            use_vault_ssh=req.use_vault_ssh,
            container_name=req.container_name,
            project_dir=req.project_dir,
            db_name=req.db_name,
            db_user=req.db_user,
            db_password=req.db_password,
            ssh_host=req.ssh_host,
            ssh_port=req.ssh_port,
            ssh_username=req.ssh_username,
            ssh_password=req.ssh_password,
            ssh_use_sudo=req.ssh_use_sudo,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/backups/run")
def run_manual_backup(req: ManualBackupRequest):
    """Start an immediate OpenMRS 3 or Bahmni database backup background job."""
    emr = normalize_emr_system(req.emr_system)
    dep = normalize_deployment_type(req.deployment_type, emr)
    mode = normalize_target_mode(req.target_mode)
    fmt = normalize_file_format(req.file_format)
    prefix = sanitize_filename_prefix(req.filename_prefix, emr_system=emr)
    try:
        out_dir = str(resolve_backup_directory(req.output_dir))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    if mode == "ssh":
        eff_host, _, eff_user, _ = resolve_ssh_credentials(
            emr_system=emr,
            use_vault_ssh=req.use_vault_ssh,
            ssh_host=req.ssh_host,
            ssh_port=req.ssh_port,
            ssh_username=req.ssh_username,
            ssh_password=req.ssh_password,
        )
        if not eff_host or not eff_user:
            raise HTTPException(
                status_code=400,
                detail="SSH host and username are required for Remote SSH mode (or configure Bahmni SSH in Settings).",
            )
        target_label = eff_host
    else:
        target_label = req.container_name.strip() or ("Bahmni Local DB" if emr == "bahmni" else "Auto-detected OpenMRS 3 DB")

    emr_label = "Bahmni" if emr == "bahmni" else "OpenMRS 3"
    job_type = "bahmni_db_backup" if emr == "bahmni" else "openmrs3_db_backup"
    job = job_engine.submit_job(
        job_type=job_type,
        description=f"{emr_label} DB Backup ({target_label}, .{fmt} -> {out_dir})",
        module="server_management",
        worker_fn=run_openmrs_backup_worker,
        resumable=False,
        emr_system=emr,
        deployment_type=dep,
        target_mode=mode,
        use_vault_ssh=req.use_vault_ssh,
        container_name=req.container_name,
        project_dir=req.project_dir,
        db_name=req.db_name,
        db_user=req.db_user,
        db_password=req.db_password,
        ssh_host=req.ssh_host,
        ssh_port=req.ssh_port,
        ssh_username=req.ssh_username,
        ssh_password=req.ssh_password,
        ssh_use_sudo=req.ssh_use_sudo,
        output_dir=out_dir,
        filename_prefix=prefix,
        file_format=fmt,
        retention_count=req.retention_count,
    )
    return {
        "job_id": job.job_id,
        "status": job.status,
        "emr_system": emr,
        "file_format": fmt,
        "output_dir": out_dir,
    }


@router.post("/backups/upload")
async def upload_backup_for_restore(file: UploadFile = File(...)):
    """Upload a `.sql` or `.sql.gz` dump file from the user's computer for database restore."""
    orig_name = Path(file.filename or "").name
    low = orig_name.lower()
    if not (low.endswith(".sql") or low.endswith(".sql.gz")):
        raise HTTPException(status_code=400, detail="Only .sql and .sql.gz database backup files are supported.")

    ext = ".sql.gz" if low.endswith(".sql.gz") else ".sql"
    safe_stem = sanitize_filename_prefix(orig_name[: -len(ext)], emr_system="openmrs3")
    saved_name = f"upload-{uuid.uuid4().hex[:8]}-{safe_stem}{ext}"
    upload_dir = get_restore_upload_dir()
    dest_path = upload_dir / saved_name

    try:
        with open(dest_path, "wb") as out_f:
            shutil.copyfileobj(file.file, out_f)
    finally:
        await file.close()

    ok, msg = _verify_backup_file(dest_path, "sql.gz" if ext == ".sql.gz" else "sql")
    if not ok:
        dest_path.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail=msg)

    size = dest_path.stat().st_size
    return {
        "filename": saved_name,
        "original_filename": orig_name,
        "size_bytes": size,
        "size_human": format_bytes(size),
        "file_format": "sql.gz" if ext == ".sql.gz" else "sql",
        "detail": msg,
    }


@router.post("/backups/restore")
def run_database_restore(req: DatabaseRestoreRequest):
    """Restore an `.sql` or `.sql.gz` backup into OpenMRS 3 or Bahmni with safety snapshot & typed confirmation."""
    if str(req.confirm_text or "").strip().upper() != "RESTORE":
        raise HTTPException(status_code=400, detail='Type "RESTORE" to confirm overwriting the target database.')

    emr = normalize_emr_system(req.emr_system)
    dep = normalize_deployment_type(req.deployment_type, emr)
    mode = normalize_target_mode(req.target_mode)
    src_type = str(req.source_type or "backup_dir").strip().lower()

    try:
        if src_type == "uploaded":
            src_path = resolve_safe_backup_file(str(get_restore_upload_dir()), req.filename)
        else:
            src_path = resolve_safe_backup_file(req.backup_dir, req.filename)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))

    try:
        safety_dir = str(resolve_backup_directory(req.safety_backup_dir or req.backup_dir or DEFAULT_BACKUP_DIR))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    if mode == "ssh":
        eff_host, _, eff_user, _ = resolve_ssh_credentials(
            emr_system=emr,
            use_vault_ssh=req.use_vault_ssh,
            ssh_host=req.ssh_host,
            ssh_port=req.ssh_port,
            ssh_username=req.ssh_username,
            ssh_password=req.ssh_password,
        )
        if not eff_host or not eff_user:
            raise HTTPException(
                status_code=400,
                detail="SSH host and username are required for Remote SSH restore.",
            )

    emr_label = "Bahmni" if emr == "bahmni" else "OpenMRS 3"
    job = job_engine.submit_job(
        job_type="bahmni_db_restore" if emr == "bahmni" else "openmrs3_db_restore",
        description=f"{emr_label} DB Restore ({src_path.name} -> {req.db_name or 'openmrs'})",
        module="server_management",
        worker_fn=run_emr_restore_worker,
        resumable=False,
        emr_system=emr,
        deployment_type=dep,
        target_mode=mode,
        use_vault_ssh=req.use_vault_ssh,
        container_name=req.container_name,
        project_dir=req.project_dir,
        db_name=req.db_name,
        db_user=req.db_user,
        db_password=req.db_password,
        ssh_host=req.ssh_host,
        ssh_port=req.ssh_port,
        ssh_username=req.ssh_username,
        ssh_password=req.ssh_password,
        ssh_use_sudo=req.ssh_use_sudo,
        backup_file_path=str(src_path),
        create_safety_backup=bool(req.create_safety_backup),
        safety_backup_dir=safety_dir,
        restart_emr_service=bool(req.restart_emr_service),
    )
    return {
        "job_id": job.job_id,
        "status": job.status,
        "emr_system": emr,
        "source_file": src_path.name,
    }


@router.get("/backups/files")
def get_backup_files(output_dir: str = Query(default=DEFAULT_BACKUP_DIR)):
    """List `.sql` and `.sql.gz` backups inside the configured backup folder."""
    try:
        resolved_dir = str(resolve_backup_directory(output_dir))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return list_backup_files(resolved_dir)


@router.get("/backups/download")
def download_backup_file(
    filename: str = Query(..., min_length=1),
    output_dir: str = Query(default=DEFAULT_BACKUP_DIR),
):
    """Download a backup archive from the configured backup directory."""
    try:
        path = resolve_safe_backup_file(output_dir, filename)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))

    media_type = "application/gzip" if path.name.lower().endswith(".gz") else "application/sql"
    return FileResponse(path=str(path), filename=path.name, media_type=media_type)


@router.delete("/backups/file")
def remove_backup_file(req: DeleteBackupFileRequest):
    """Delete a specific backup file from the backup directory."""
    try:
        return delete_backup_file(req.output_dir, req.filename)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.get("/backups/schedules")
def get_schedules():
    """List all automated OpenMRS 3 and Bahmni database backup schedules."""
    return {"schedules": list_backup_schedules()}


@router.post("/backups/schedules")
def create_schedule(
    req: BackupScheduleCreateRequest,
    current_user: dict = Depends(get_current_user),
):
    """Create a new automated OpenMRS 3 or Bahmni database backup schedule."""
    try:
        sched = create_backup_schedule(
            name=req.name,
            emr_system=req.emr_system,
            deployment_type=req.deployment_type,
            target_mode=req.target_mode,
            use_vault_ssh=req.use_vault_ssh,
            container_name=req.container_name,
            project_dir=req.project_dir,
            db_name=req.db_name,
            db_user=req.db_user,
            db_password=req.db_password,
            ssh_host=req.ssh_host,
            ssh_port=req.ssh_port,
            ssh_username=req.ssh_username,
            ssh_password=req.ssh_password,
            ssh_use_sudo=req.ssh_use_sudo,
            output_dir=req.output_dir,
            filename_prefix=req.filename_prefix,
            file_format=req.file_format,
            retention_count=req.retention_count,
            catch_up_missed=req.catch_up_missed,
            cron_expr=req.cron_expr,
            enabled=req.enabled,
            created_by=current_user.get("username", "admin"),
        )
        return {"schedule": sched}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.put("/backups/schedules/{schedule_id}")
def edit_schedule(schedule_id: str, req: BackupScheduleUpdateRequest):
    """Update an existing automated OpenMRS 3 or Bahmni database backup schedule."""
    payload = req.model_dump(exclude_unset=True) if hasattr(req, "model_dump") else req.dict(exclude_unset=True)
    try:
        sched = update_backup_schedule(schedule_id, payload)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if not sched:
        raise HTTPException(status_code=404, detail=f"Backup schedule '{schedule_id}' not found.")
    return {"schedule": sched}


@router.delete("/backups/schedules/{schedule_id}")
def remove_schedule(schedule_id: str):
    """Delete an automated database backup schedule."""
    if not delete_backup_schedule(schedule_id):
        raise HTTPException(status_code=404, detail=f"Backup schedule '{schedule_id}' not found.")
    return {"deleted": True, "schedule_id": schedule_id}


@router.post("/backups/schedules/{schedule_id}/run-now")
def run_schedule_immediately(schedule_id: str):
    """Trigger an existing backup schedule immediately."""
    if not get_backup_schedule(schedule_id):
        raise HTTPException(status_code=404, detail=f"Backup schedule '{schedule_id}' not found.")
    try:
        return trigger_backup_schedule_now(schedule_id, triggered_by="manual")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
