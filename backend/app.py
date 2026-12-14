import logging
from contextlib import asynccontextmanager
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, FileResponse, PlainTextResponse

from backend.core.config import settings
from backend.core.database import init_db
from backend.routers import auth, connections, settings as settings_router, dashboard, jobs

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s"
)
logger = logging.getLogger("imnid.backend")

@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("Initializing IMNID Hub database and storage directories...")
    # Ensure all data directories exist
    _ = settings.uploads_dir
    _ = settings.exports_dir
    _ = settings.logs_dir
    _ = settings.checkpoints_dir
    _ = settings.db_path
    init_db()
    from backend.core.version import record_installed_version_in_db
    record_installed_version_in_db()
    from backend.modules.interop.scheduler import interop_scheduler
    from backend.modules.data_management.scheduler import dhis2_sync_scheduler
    from backend.modules.server_management.scheduler import db_backup_scheduler
    interop_scheduler.start()
    dhis2_sync_scheduler.start()
    db_backup_scheduler.start()
    logger.info("IMNID Hub backend initialized successfully.")
    try:
        yield
    finally:
        interop_scheduler.stop()
        dhis2_sync_scheduler.stop()
        db_backup_scheduler.stop()

app = FastAPI(
    title="IMNID Hub API",
    version="1.0.0",
    description="Unified Backend API for IMNID Hub data interoperability and health information management.",
    lifespan=lifespan
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

from backend.modules.interop.openhim import OpenHIMAuditMiddleware
from backend.core.permissions import ModulePermissionMiddleware
app.add_middleware(OpenHIMAuditMiddleware)
app.add_middleware(ModulePermissionMiddleware)

@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    logger.error(f"Unhandled error on {request.url.path}: {exc}", exc_info=True)
    return JSONResponse(
        status_code=500,
        content={"error": "Internal server error", "detail": str(exc)}
    )

@app.get("/api/health", tags=["System"])
def health_check():
    from backend.core.database import get_database_backend_info
    from backend.core.version import get_app_version, get_build_id
    return {
        "status": "healthy",
        "service": "IMNID Hub Backend",
        "version": get_app_version(),
        "build_id": get_build_id(),
        "app_env": settings.APP_ENV,
        "database": get_database_backend_info(),
    }


@app.get("/metrics", tags=["Observability"], response_class=PlainTextResponse)
def prometheus_metrics():
    from backend.modules.interop.observability import render_prometheus_metrics
    return PlainTextResponse(
        content=render_prometheus_metrics(),
        media_type="text/plain; version=0.0.4; charset=utf-8",
    )

from backend.modules.smartcare import router as smartcare_router
from backend.modules.data_management import router as data_management_router
from backend.modules.interop import router as interop_router
from backend.modules.concepts import router as concepts_router
from backend.modules.hmis import router as hmis_router
from backend.modules.server_management import router as server_management_router
from fastapi.staticfiles import StaticFiles
from pathlib import Path

# Mount core routers
app.include_router(auth.router)
app.include_router(connections.router)
app.include_router(settings_router.router)
app.include_router(dashboard.router)
app.include_router(jobs.router)
app.include_router(smartcare_router.router)
app.include_router(data_management_router.router)
app.include_router(interop_router.router)
app.include_router(concepts_router.router)
app.include_router(hmis_router.router)
app.include_router(server_management_router.router)

# Mount static frontend if available (for native desktop / standalone installations)
def setup_frontend_serving(application: FastAPI):
    import sys
    candidates = []
    if getattr(sys, "frozen", False):
        base_dir = Path(getattr(sys, "_MEIPASS", ""))
        candidates.append(base_dir / "frontend" / "dist")
        candidates.append(base_dir / "dist")
        exe_dir = Path(sys.executable).resolve().parent
        candidates.append(exe_dir / "frontend" / "dist")
        candidates.append(exe_dir / "dist")
    candidates.extend([
        Path(__file__).resolve().parent.parent / "frontend" / "dist",
        Path.cwd() / "frontend" / "dist",
        Path.cwd() / "dist",
        Path(__file__).resolve().parent / "dist",
    ])
    dist_dir = None
    for cand in candidates:
        if cand.is_dir() and (cand / "index.html").is_file():
            dist_dir = cand
            break

    if dist_dir:
        assets_dir = dist_dir / "assets"
        if assets_dir.is_dir():
            application.mount("/assets", StaticFiles(directory=str(assets_dir)), name="frontend_assets")

        @application.get("/{full_path:path}", include_in_schema=False)
        async def serve_frontend(request: Request, full_path: str):
            if full_path.startswith("api/") or full_path in ("api", "docs", "redoc", "openapi.json", "metrics"):
                return JSONResponse(status_code=404, content={"detail": "Not found"})
            file_path = dist_dir / full_path
            if file_path.is_file() and file_path.name != "index.html":
                return FileResponse(file_path)
            return FileResponse(
                dist_dir / "index.html",
                headers={
                    "Cache-Control": "no-cache, no-store, must-revalidate",
                    "Pragma": "no-cache",
                    "Expires": "0",
                },
            )

setup_frontend_serving(app)

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=settings.BACKEND_PORT)
