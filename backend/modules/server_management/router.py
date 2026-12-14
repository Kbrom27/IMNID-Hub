"""FastAPI Router for the Server Management module (/api/server-management)."""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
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
    delete_backup_file,
    detect_openmrs_environment,
    list_backup_files,
    list_server_subdirectories,
    normalize_file_format,
    normalize_target_mode,
    resolve_backup_directory,
    resolve_safe_backup_file,
    run_openmrs_backup_worker,
    sanitize_filename_prefix,
    test_openmrs_backup_connection,
)

router = APIRouter(
    prefix="/api/server-management",
    tags=["Server Management"],
    dependencies=[Depends(get_current_user)],
)


class BackupConnectionTestRequest(BaseModel):
    target_mode: str = Field(default="local")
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


class BackupScheduleCreateRequest(ManualBackupRequest):
    name: str = Field(..., min_length=1, max_length=160)
    cron_expr: str = Field(default="0 2 * * *")
    catch_up_missed: bool = Field(default=True)
    enabled: bool = Field(default=True)


class BackupScheduleUpdateRequest(BaseModel):
    name: Optional[str] = None
    target_mode: Optional[str] = None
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


@router.get("/openmrs/status")
def get_openmrs_server_status(
    output_dir: str = Query(default=DEFAULT_BACKUP_DIR),
    container_name: str = Query(default=""),
):
    """Auto-detect local OpenMRS 3 Docker stack, MariaDB container, and backup folder status."""
    safe_dir = DEFAULT_BACKUP_DIR if str(output_dir or "").strip().startswith("[Local") else output_dir
    try:
        resolved_dir = str(resolve_backup_directory(safe_dir))
    except ValueError:
        resolved_dir = DEFAULT_BACKUP_DIR
    return detect_openmrs_environment(
        target_mode="local",
        container_name=container_name,
        output_dir=resolved_dir,
    )


@router.get("/filesystem/list")
def browse_server_filesystem(path: str = Query(default=DEFAULT_BACKUP_DIR)):
    """List subdirectories on the server so users can browse real absolute backup folders from any browser."""
    return list_server_subdirectories(path)


@router.post("/openmrs/test-connection")
def test_openmrs_db_backup_connection(req: BackupConnectionTestRequest):
    """Test local Docker or remote SSH connectivity to the OpenMRS 3 database container."""
    try:
        return test_openmrs_backup_connection(
            target_mode=req.target_mode,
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
    """Start an immediate OpenMRS 3 database backup background job."""
    mode = normalize_target_mode(req.target_mode)
    fmt = normalize_file_format(req.file_format)
    prefix = sanitize_filename_prefix(req.filename_prefix)
    try:
        out_dir = str(resolve_backup_directory(req.output_dir))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    if mode == "ssh" and (not req.ssh_host.strip() or not req.ssh_username.strip()):
        raise HTTPException(status_code=400, detail="SSH host and username are required for Remote SSH mode.")

    target_label = f"{req.ssh_host.strip()}" if mode == "ssh" else (req.container_name.strip() or "Auto-detected OpenMRS 3 DB")
    job = job_engine.submit_job(
        job_type="openmrs3_db_backup",
        description=f"OpenMRS 3 DB Backup ({target_label}, .{fmt} -> {out_dir})",
        module="server_management",
        worker_fn=run_openmrs_backup_worker,
        target_mode=mode,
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
        "file_format": fmt,
        "output_dir": out_dir,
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
    """List all automated OpenMRS 3 database backup schedules."""
    return {"schedules": list_backup_schedules()}


@router.post("/backups/schedules")
def create_schedule(
    req: BackupScheduleCreateRequest,
    current_user: dict = Depends(get_current_user),
):
    """Create a new automated OpenMRS 3 database backup schedule."""
    try:
        sched = create_backup_schedule(
            name=req.name,
            target_mode=req.target_mode,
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
    """Update an existing automated OpenMRS 3 database backup schedule."""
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
    """Delete an automated OpenMRS 3 database backup schedule."""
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
