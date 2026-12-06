import os
from pathlib import Path
from pydantic_settings import BaseSettings

def _default_data_dir() -> str:
    env_val = os.getenv("DATA_DIR")
    if env_val:
        return env_val
    import sys
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        candidate = exe_dir / "data"
        try:
            candidate.mkdir(parents=True, exist_ok=True)
            test_file = candidate / ".write_test"
            test_file.touch()
            test_file.unlink()
            return str(candidate)
        except Exception:
            if sys.platform == "win32":
                local_app_data = os.getenv("LOCALAPPDATA") or os.getenv("APPDATA") or str(Path.home())
                fallback = Path(local_app_data) / "IMNID-Hub" / "data"
            else:
                fallback = Path.home() / ".imnid-hub" / "data"
            fallback.mkdir(parents=True, exist_ok=True)
            return str(fallback)
    return str(Path(__file__).resolve().parent.parent.parent / "data")

class Settings(BaseSettings):
    # Application & Server Ports
    FRONTEND_PORT: int = 3000
    BACKEND_PORT: int = 8085
    MEDIATOR_PORT: int = 8000

    # Application Environment
    APP_ENV: str = "production"

    # Initial Admin Password (must be configured in .env; forced change on first login)
    ADMIN_INITIAL_PASSWORD: str = ""

    # Security & Encryption
    JWT_SECRET: str = "imnid-hub-default-jwt-secret-key-32chars"
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 1440
    APP_SECRET_KEY: str = "imnid-hub-encryption-secret-key-32chars!"

    # DHIS2 Online Server (Central / Target Server)
    DHIS2_ONLINE_URL: str = ""
    DHIS2_ONLINE_USERNAME: str = ""
    DHIS2_ONLINE_PASSWORD: str = ""

    # DHIS2 Offline Server (Local / Facility / Source Server)
    DHIS2_OFFLINE_URL: str = "http://localhost:8080/dhis"
    DHIS2_OFFLINE_USERNAME: str = "admin"
    DHIS2_OFFLINE_PASSWORD: str = "district"

    # DHIS2 MOH Aggregate Server (National Central Server)
    DHIS2_MOH_URL: str = "https://dhis.moh.gov.et"
    DHIS2_MOH_USERNAME: str = "kbrom"
    DHIS2_MOH_PASSWORD: str = ""

    # Default DHIS2 Tracker Server (Legacy / Alias)
    DHIS2_URL: str = ""
    DHIS2_USERNAME: str = ""
    DHIS2_PASSWORD: str = ""

    OPENMRS_URL: str = "http://localhost/openmrs"
    OPENMRS_USERNAME: str = ""
    OPENMRS_PASSWORD: str = ""

    BAHMNI_URL: str = "http://localhost:8080/openmrs"
    BAHMNI_USERNAME: str = ""
    BAHMNI_PASSWORD: str = ""

    BAHMNI_SSH_URL: str = "ssh://172.16.75.128:22/var/www/bahmni_config/openmrs/apps/clinical"
    BAHMNI_SSH_USERNAME: str = "root"
    BAHMNI_SSH_PASSWORD: str = ""

    REDCAP_URL: str = "https://redcap.example.org/api/"
    REDCAP_TOKEN: str = ""

    FHIR_SHR_URL: str = "https://fhir.example.org/fhir"
    FHIR_SHR_USERNAME: str = ""
    FHIR_SHR_PASSWORD: str = ""

    MEDIATOR_URL: str = "http://mediator:8000"
    BACKEND_URL: str = "http://backend:8085"

    # Enterprise Security, TLS, OpenHIM, Standards & Persistence Settings
    DATABASE_URL: str = ""  # Optional PostgreSQL URL (postgresql://...); defaults to local SQLite when empty
    TLS_VERIFY_DEFAULT: bool = True
    TLS_CA_BUNDLE: str = ""
    OPENHIM_CORE_URL: str = ""
    OPENHIM_USERNAME: str = ""
    OPENHIM_PASSWORD: str = ""
    OPENHIM_SHARED_SECRET: str = ""
    OPENHIM_STRICT_CHANNEL_AUTH: bool = False
    OPENHIM_CLIENT_CERT_PATH: str = ""
    OPENHIM_CLIENT_KEY_PATH: str = ""
    MFR_BASE_URL: str = ""
    MFR_API_KEY: str = ""
    OCL_BASE_URL: str = "https://api.openconceptlab.org"
    OCL_API_TOKEN: str = ""
    PHI_ENCRYPT_STAGING: bool = False
    PHI_RETENTION_HOURS: int = 24
    PHI_AUTO_PURGE_ON_SUCCESS: bool = False
    ALERT_ERROR_RATE_THRESHOLD: float = 0.2
    SCHEDULER_ENABLED: bool = True
    SCHEDULER_POLL_SECONDS: int = 30

    # Storage Paths
    DATA_DIR: str = _default_data_dir()

    class Config:
        env_file = ".env"
        env_file_encoding = "utf-8"
        extra = "ignore"

    @property
    def uploads_dir(self) -> Path:
        p = Path(self.DATA_DIR) / "uploads"
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def exports_dir(self) -> Path:
        p = Path(self.DATA_DIR) / "exports"
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def logs_dir(self) -> Path:
        p = Path(self.DATA_DIR) / "logs"
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def checkpoints_dir(self) -> Path:
        p = Path(self.DATA_DIR) / "checkpoints"
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def db_path(self) -> Path:
        db_dir = Path(self.DATA_DIR) / "db"
        db_dir.mkdir(parents=True, exist_ok=True)
        return db_dir / "imnid.db"

settings = Settings()
