import sqlite3
import json
from datetime import datetime, timezone
from typing import Dict, Any, List, Optional
from backend.core.config import settings
from backend.core.security import hash_password, encrypt_secret, decrypt_secret
from backend.core.connections import normalize_container_url, is_running_in_docker
import re

def clean_base_url(url: str, system: Optional[str] = None) -> str:
    if not url:
        return url
    url = url.strip()
    if (system or "").lower() == "bahmni_ssh" or url.lower().startswith("ssh://"):
        from backend.modules.concepts.bahmni_ssh_deployer import format_ssh_url
        return format_ssh_url(url)
    if re.match(r"^https?:[^\/]", url):
        url = re.sub(r"^(https?):", r"\1://", url)
    elif not url.startswith("http://") and not url.startswith("https://"):
        url = f"http://{url}"
    return url

class _HybridRow(dict):
    """Row wrapper supporting both dict-key and positional index access (matches sqlite3.Row)."""

    def __init__(self, columns: List[str], values: Any):
        super().__init__(zip(columns, values))
        self._values = tuple(values)

    def __getitem__(self, key):
        if isinstance(key, int):
            return self._values[key]
        return super().__getitem__(key)


def translate_sqlite_sql_to_postgres(sql: str) -> str:
    """Translate SQLite DDL/DML dialect conventions into PostgreSQL syntax."""
    translated = sql
    translated = re.sub(
        r"\bINTEGER\s+PRIMARY\s+KEY\s+AUTOINCREMENT\b",
        "SERIAL PRIMARY KEY",
        translated,
        flags=re.IGNORECASE,
    )
    translated = translated.replace("?", "%s")
    return translated


class _PostgresCursorAdapter:
    def __init__(self, raw_cursor):
        self._cur = raw_cursor

    def execute(self, sql: str, params: Any = ()):
        pg_sql = translate_sqlite_sql_to_postgres(sql)
        if params:
            self._cur.execute(pg_sql, params)
        else:
            self._cur.execute(pg_sql)
        return self

    def executemany(self, sql: str, seq_of_params: Any):
        pg_sql = translate_sqlite_sql_to_postgres(sql)
        self._cur.executemany(pg_sql, seq_of_params)
        return self

    def _wrap(self, row):
        if row is None:
            return None
        cols = [d[0] for d in (self._cur.description or [])]
        return _HybridRow(cols, row)

    def fetchone(self):
        return self._wrap(self._cur.fetchone())

    def fetchall(self):
        rows = self._cur.fetchall()
        cols = [d[0] for d in (self._cur.description or [])]
        return [_HybridRow(cols, r) for r in rows]

    @property
    def rowcount(self) -> int:
        return self._cur.rowcount

    def close(self):
        self._cur.close()


class _PostgresConnectionAdapter:
    """Lightweight sqlite3-compatible facade over psycopg/psycopg2 for optional PostgreSQL deployments."""

    def __init__(self, raw_conn):
        self._conn = raw_conn

    def cursor(self) -> _PostgresCursorAdapter:
        return _PostgresCursorAdapter(self._conn.cursor())

    def execute(self, sql: str, params: Any = ()):
        if sql.strip().upper().startswith("PRAGMA "):
            return self.cursor()
        cur = self.cursor()
        cur.execute(sql, params)
        return cur

    def commit(self):
        self._conn.commit()

    def rollback(self):
        self._conn.rollback()

    def close(self):
        self._conn.close()


def get_database_backend_info() -> Dict[str, Any]:
    url = (settings.DATABASE_URL or "").strip()
    if url.lower().startswith(("postgresql://", "postgres://")):
        safe_host = url.split("@")[-1] if "@" in url else url
        return {"engine": "postgresql", "target": safe_host}
    return {"engine": "sqlite", "target": str(settings.db_path)}


def get_db_connection():
    db_url = (settings.DATABASE_URL or "").strip()
    if db_url.lower().startswith(("postgresql://", "postgres://")):
        try:
            import psycopg  # type: ignore
            return _PostgresConnectionAdapter(psycopg.connect(db_url))
        except ImportError:
            try:
                import psycopg2  # type: ignore
                return _PostgresConnectionAdapter(psycopg2.connect(db_url))
            except ImportError as exc:
                raise RuntimeError(
                    "DATABASE_URL specifies PostgreSQL, but neither 'psycopg' nor 'psycopg2' is installed."
                ) from exc
    conn = sqlite3.connect(str(settings.db_path), timeout=20)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode = WAL")
    return conn

def init_db():
    conn = get_db_connection()
    cursor = conn.cursor()

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        username TEXT UNIQUE NOT NULL,
        password_hash TEXT NOT NULL,
        role TEXT NOT NULL DEFAULT 'viewer',
        must_change_password INTEGER DEFAULT 0,
        created_at TEXT NOT NULL
    );
    """
    )

    for _user_col in (
        "ALTER TABLE users ADD COLUMN must_change_password INTEGER DEFAULT 0",
        "ALTER TABLE users ADD COLUMN allowed_facilities TEXT DEFAULT '[\"*\"]'",
        "ALTER TABLE users ADD COLUMN module_permissions TEXT DEFAULT NULL",
    ):
        try:
            cursor.execute(_user_col)
        except Exception:
            pass

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS server_connections (
        system TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        base_url TEXT NOT NULL,
        username TEXT,
        encrypted_secret TEXT,
        is_active INTEGER DEFAULT 1,
        tls_verify INTEGER DEFAULT 1,
        ca_cert_pem TEXT DEFAULT '',
        updated_at TEXT NOT NULL
    );
    """
    )

    for _col_ddl in (
        "ALTER TABLE server_connections ADD COLUMN tls_verify INTEGER DEFAULT 1",
        "ALTER TABLE server_connections ADD COLUMN ca_cert_pem TEXT DEFAULT ''",
    ):
        try:
            cursor.execute(_col_ddl)
        except Exception:
            pass

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS jobs (
        id TEXT PRIMARY KEY,
        module TEXT NOT NULL,
        action TEXT NOT NULL,
        status TEXT NOT NULL,
        progress INTEGER DEFAULT 0,
        total INTEGER DEFAULT 0,
        success_count INTEGER DEFAULT 0,
        fail_count INTEGER DEFAULT 0,
        message TEXT,
        errors TEXT,
        result_file TEXT,
        created_at TEXT NOT NULL,
        started_at TEXT,
        completed_at TEXT,
        checkpoint_id TEXT DEFAULT '',
        resumed_from_job_id TEXT DEFAULT ''
    );
    """
    )

    for _job_col_ddl in (
        "ALTER TABLE jobs ADD COLUMN checkpoint_id TEXT DEFAULT ''",
        "ALTER TABLE jobs ADD COLUMN resumed_from_job_id TEXT DEFAULT ''",
    ):
        try:
            cursor.execute(_job_col_ddl)
        except Exception:
            pass

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS app_metadata (
        key TEXT PRIMARY KEY,
        value TEXT NOT NULL,
        updated_at TEXT NOT NULL
    );
    """
    )

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS checkpoints (
        module TEXT NOT NULL,
        checkpoint_key TEXT NOT NULL,
        data_json TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        PRIMARY KEY (module, checkpoint_key)
    );
    """
    )

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS interop_schedules (
        id TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        system TEXT NOT NULL,
        extraction_mode TEXT NOT NULL DEFAULT 'auto',
        facility_name TEXT NOT NULL,
        facility_code TEXT DEFAULT '',
        visit_type_name TEXT NOT NULL,
        dhis2_target TEXT NOT NULL DEFAULT 'online',
        cron_expr TEXT NOT NULL,
        lookback_days INTEGER NOT NULL DEFAULT 1,
        mapping_mode TEXT NOT NULL DEFAULT 'upload',
        dry_run INTEGER NOT NULL DEFAULT 0,
        use_tracker_api INTEGER NOT NULL DEFAULT 1,
        batch_size INTEGER NOT NULL DEFAULT 50,
        atomic_mode TEXT NOT NULL DEFAULT 'OBJECT',
        enabled INTEGER NOT NULL DEFAULT 1,
        last_run_at TEXT,
        last_job_id TEXT,
        last_status TEXT,
        created_by TEXT DEFAULT 'system',
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    );
    """
    )

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS openhim_audit_logs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        transaction_id TEXT,
        client_id TEXT,
        channel_name TEXT,
        method TEXT NOT NULL,
        path TEXT NOT NULL,
        actor TEXT,
        role TEXT,
        status_code INTEGER NOT NULL,
        duration_ms REAL DEFAULT 0.0,
        remote_addr TEXT,
        metadata_json TEXT DEFAULT '{}',
        created_at TEXT NOT NULL
    );
    """
    )

    for _sched_col in (
        "ALTER TABLE interop_schedules ADD COLUMN incremental INTEGER NOT NULL DEFAULT 0",
        "ALTER TABLE interop_schedules ADD COLUMN emit_fhir_bundle INTEGER NOT NULL DEFAULT 0",
        "ALTER TABLE interop_schedules ADD COLUMN push_fhir_shr INTEGER NOT NULL DEFAULT 0",
        "ALTER TABLE interop_schedules ADD COLUMN neonatal_target TEXT NOT NULL DEFAULT 'ncf'",
        "ALTER TABLE interop_schedules ADD COLUMN batch_size INTEGER NOT NULL DEFAULT 50",
        "ALTER TABLE interop_schedules ADD COLUMN atomic_mode TEXT NOT NULL DEFAULT 'OBJECT'",
        "ALTER TABLE interop_schedules ADD COLUMN visit_type_names_json TEXT NOT NULL DEFAULT ''",
    ):
        try:
            cursor.execute(_sched_col)
        except Exception:
            pass

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS dhis2_sync_schedules (
        id TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        task_type TEXT NOT NULL DEFAULT 'dhis2_sync',
        source_system TEXT NOT NULL DEFAULT 'dhis2_offline',
        direction TEXT NOT NULL DEFAULT 'offline_to_online',
        program_ids_json TEXT NOT NULL DEFAULT '[]',
        org_unit_id TEXT NOT NULL DEFAULT 'ALL',
        org_unit_name TEXT DEFAULT 'All Accessible Units',
        cron_expr TEXT NOT NULL DEFAULT '0 2 * * *',
        date_window_mode TEXT NOT NULL DEFAULT 'lookback',
        lookback_days INTEGER NOT NULL DEFAULT 7,
        verbose INTEGER NOT NULL DEFAULT 0,
        template_path TEXT DEFAULT '',
        dry_run INTEGER NOT NULL DEFAULT 0,
        enabled INTEGER NOT NULL DEFAULT 1,
        last_run_at TEXT,
        last_job_id TEXT,
        last_status TEXT,
        created_by TEXT DEFAULT 'system',
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    );
    """)

    for _dm_sched_col in (
        "ALTER TABLE dhis2_sync_schedules ADD COLUMN task_type TEXT NOT NULL DEFAULT 'dhis2_sync'",
        "ALTER TABLE dhis2_sync_schedules ADD COLUMN source_system TEXT NOT NULL DEFAULT 'dhis2_offline'",
        "ALTER TABLE dhis2_sync_schedules ADD COLUMN verbose INTEGER NOT NULL DEFAULT 0",
        "ALTER TABLE dhis2_sync_schedules ADD COLUMN template_path TEXT DEFAULT ''",
    ):
        try:
            cursor.execute(_dm_sched_col)
        except Exception:
            pass

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS db_backup_schedules (
        id TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        emr_system TEXT NOT NULL DEFAULT 'openmrs3',
        deployment_type TEXT NOT NULL DEFAULT 'auto',
        target_mode TEXT NOT NULL DEFAULT 'local',
        use_vault_ssh INTEGER NOT NULL DEFAULT 0,
        container_name TEXT DEFAULT '',
        project_dir TEXT DEFAULT '',
        db_name TEXT DEFAULT 'openmrs',
        db_user TEXT DEFAULT '',
        encrypted_db_password TEXT DEFAULT '',
        ssh_host TEXT DEFAULT '',
        ssh_port INTEGER NOT NULL DEFAULT 22,
        ssh_username TEXT DEFAULT '',
        encrypted_ssh_password TEXT DEFAULT '',
        ssh_use_sudo INTEGER NOT NULL DEFAULT 0,
        output_dir TEXT NOT NULL DEFAULT '/home/backup',
        filename_prefix TEXT NOT NULL DEFAULT 'openmrs-backup',
        file_format TEXT NOT NULL DEFAULT 'sql.gz',
        retention_count INTEGER NOT NULL DEFAULT 30,
        catch_up_missed INTEGER NOT NULL DEFAULT 1,
        cron_expr TEXT NOT NULL DEFAULT '0 2 * * *',
        enabled INTEGER NOT NULL DEFAULT 1,
        last_run_at TEXT,
        last_job_id TEXT,
        last_status TEXT,
        last_backup_file TEXT,
        last_backup_size_bytes INTEGER DEFAULT 0,
        created_by TEXT DEFAULT 'system',
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    );
    """)

    for _bkp_sched_col in (
        "ALTER TABLE db_backup_schedules ADD COLUMN emr_system TEXT NOT NULL DEFAULT 'openmrs3'",
        "ALTER TABLE db_backup_schedules ADD COLUMN deployment_type TEXT NOT NULL DEFAULT 'auto'",
        "ALTER TABLE db_backup_schedules ADD COLUMN use_vault_ssh INTEGER NOT NULL DEFAULT 0",
    ):
        try:
            cursor.execute(_bkp_sched_col)
        except Exception:
            pass

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS security_audit_logs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        actor TEXT NOT NULL,
        role TEXT DEFAULT '',
        category TEXT NOT NULL,
        action TEXT NOT NULL,
        target TEXT DEFAULT '',
        status TEXT DEFAULT 'success',
        details TEXT DEFAULT '',
        created_at TEXT NOT NULL
    );
    """)

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS interop_facilities (
        code TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        dhis2_org_unit_id TEXT DEFAULT '',
        mfr_code TEXT DEFAULT '',
        source TEXT DEFAULT 'builtin',
        active INTEGER DEFAULT 1,
        updated_at TEXT NOT NULL
    );
    """)

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS interop_watermarks (
        watermark_key TEXT PRIMARY KEY,
        system TEXT NOT NULL,
        facility_name TEXT NOT NULL,
        facility_code TEXT DEFAULT '',
        visit_type TEXT NOT NULL,
        last_synced_at TEXT NOT NULL,
        last_job_id TEXT DEFAULT '',
        records_synced INTEGER DEFAULT 0,
        updated_at TEXT NOT NULL
    );
    """)

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS interop_terminology_bindings (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        source_system TEXT NOT NULL,
        source_code TEXT NOT NULL,
        source_display TEXT DEFAULT '',
        dhis2_data_element_uid TEXT NOT NULL,
        dhis2_stage TEXT DEFAULT '',
        dhis2_field_name TEXT DEFAULT '',
        value_map_json TEXT DEFAULT '{}',
        updated_at TEXT NOT NULL,
        UNIQUE(source_system, source_code, dhis2_data_element_uid)
    );
    """)

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS interop_sync_metrics (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        job_id TEXT,
        system TEXT NOT NULL,
        facility_name TEXT NOT NULL,
        visit_type TEXT NOT NULL,
        status TEXT NOT NULL,
        dry_run INTEGER DEFAULT 0,
        patients_extracted INTEGER DEFAULT 0,
        transformed_rows INTEGER DEFAULT 0,
        imported_ok INTEGER DEFAULT 0,
        row_errors INTEGER DEFAULT 0,
        conflicts_healed INTEGER DEFAULT 0,
        relationships_linked INTEGER DEFAULT 0,
        duration_seconds REAL DEFAULT 0.0,
        throughput_rps REAL DEFAULT 0.0,
        completeness_pct REAL DEFAULT 0.0,
        created_at TEXT NOT NULL
    );
    """)

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS interop_alert_channels (
        id TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        channel_type TEXT NOT NULL,
        target TEXT NOT NULL,
        secret_encrypted TEXT DEFAULT '',
        on_failure INTEGER DEFAULT 1,
        on_high_error_rate INTEGER DEFAULT 1,
        error_rate_threshold REAL DEFAULT 0.2,
        enabled INTEGER DEFAULT 1,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    );
    """)

    conn.commit()

    # Seed admin user if empty
    cursor.execute("SELECT COUNT(*) FROM users")
    if cursor.fetchone()[0] == 0:
        now = datetime.now(timezone.utc).isoformat()
        initial_pwd = (settings.ADMIN_INITIAL_PASSWORD or "").strip() or "admin123"
        cursor.execute(
            "INSERT INTO users (username, password_hash, role, must_change_password, created_at) VALUES (?, ?, ?, ?, ?)",
            ("admin", hash_password(initial_pwd), "admin", 1, now)
        )
        conn.commit()

    now = datetime.now(timezone.utc).isoformat()
    online_url = settings.DHIS2_ONLINE_URL or settings.DHIS2_URL or "https://imnid.aau.edu.et/dhis"
    online_user = settings.DHIS2_ONLINE_USERNAME or settings.DHIS2_USERNAME or "admin"
    online_pwd = settings.DHIS2_ONLINE_PASSWORD or settings.DHIS2_PASSWORD or "district"

    offline_url = settings.DHIS2_OFFLINE_URL or "http://localhost:8080/dhis"
    offline_user = settings.DHIS2_OFFLINE_USERNAME or "admin"
    offline_pwd = settings.DHIS2_OFFLINE_PASSWORD or "district"

    moh_url = settings.DHIS2_MOH_URL or "https://dhis.moh.gov.et"
    moh_user = settings.DHIS2_MOH_USERNAME or "kbrom"
    moh_pwd = settings.DHIS2_MOH_PASSWORD or ""

    # Seed default server connections if empty
    cursor.execute("SELECT COUNT(*) FROM server_connections")
    if cursor.fetchone()[0] == 0:
        default_conns = [
            ("dhis2_online", "DHIS2 Online (Central Server)", online_url, online_user, encrypt_secret(online_pwd), 1, now),
            ("dhis2_offline", "DHIS2 Offline (Local Instance)", offline_url, offline_user, encrypt_secret(offline_pwd), 1, now),
            ("dhis2_moh", "DHIS2 MOH (National Aggregate Server)", moh_url, moh_user, encrypt_secret(moh_pwd), 1, now),
            ("openmrs", "OpenMRS 3.x", settings.OPENMRS_URL, settings.OPENMRS_USERNAME, encrypt_secret(settings.OPENMRS_PASSWORD), 1, now),
            ("bahmni", "Bahmni 0.93", settings.BAHMNI_URL, settings.BAHMNI_USERNAME, encrypt_secret(settings.BAHMNI_PASSWORD), 1, now),
            ("bahmni_ssh", "Bahmni Server (SSH)", settings.BAHMNI_SSH_URL, settings.BAHMNI_SSH_USERNAME, encrypt_secret(settings.BAHMNI_SSH_PASSWORD), 1, now),
            ("redcap", "REDCap", settings.REDCAP_URL, "token_auth", encrypt_secret(settings.REDCAP_TOKEN), 1, now),
            ("fhir_shr", "FHIR R4 Server / Shared Health Record (SHR)", settings.FHIR_SHR_URL, settings.FHIR_SHR_USERNAME, encrypt_secret(settings.FHIR_SHR_PASSWORD), 1, now),
            ("mediator", "Mediator", settings.MEDIATOR_URL, "", encrypt_secret(""), 1, now)
        ]
        cursor.executemany(
            """
            INSERT INTO server_connections (system, name, base_url, username, encrypted_secret, is_active, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            default_conns
        )
        conn.commit()
    else:
        # Migration: Ensure dhis2_online, dhis2_offline, and dhis2_moh exist if database was already seeded
        legacy_dhis2 = conn.execute("SELECT * FROM server_connections WHERE system = 'dhis2'").fetchone()
        if legacy_dhis2:
            online_url = legacy_dhis2["base_url"] or online_url
            online_user = legacy_dhis2["username"] or online_user
            online_pwd = decrypt_secret(legacy_dhis2["encrypted_secret"]) if legacy_dhis2["encrypted_secret"] else online_pwd
            cursor.execute("DELETE FROM server_connections WHERE system = 'dhis2'")

        has_online = conn.execute("SELECT 1 FROM server_connections WHERE system = 'dhis2_online'").fetchone()
        if not has_online:
            cursor.execute(
                """
                INSERT INTO server_connections (system, name, base_url, username, encrypted_secret, is_active, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                ("dhis2_online", "DHIS2 Online (Central Server)", online_url, online_user, encrypt_secret(online_pwd), 1, now)
            )

        has_offline = conn.execute("SELECT 1 FROM server_connections WHERE system = 'dhis2_offline'").fetchone()
        if not has_offline:
            cursor.execute(
                """
                INSERT INTO server_connections (system, name, base_url, username, encrypted_secret, is_active, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                ("dhis2_offline", "DHIS2 Offline (Local Instance)", offline_url, offline_user, encrypt_secret(offline_pwd), 1, now)
            )

        has_moh = conn.execute("SELECT 1 FROM server_connections WHERE system = 'dhis2_moh'").fetchone()
        if not has_moh:
            cursor.execute(
                """
                INSERT INTO server_connections (system, name, base_url, username, encrypted_secret, is_active, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                ("dhis2_moh", "DHIS2 MOH (National Aggregate Server)", moh_url, moh_user, encrypt_secret(moh_pwd), 1, now)
            )

        has_bahmni_ssh = conn.execute("SELECT 1 FROM server_connections WHERE system = 'bahmni_ssh'").fetchone()
        if not has_bahmni_ssh:
            cursor.execute(
                """
                INSERT INTO server_connections (system, name, base_url, username, encrypted_secret, is_active, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                ("bahmni_ssh", "Bahmni Server (SSH)", settings.BAHMNI_SSH_URL, settings.BAHMNI_SSH_USERNAME, encrypt_secret(settings.BAHMNI_SSH_PASSWORD), 1, now)
            )

        has_fhir_shr = conn.execute("SELECT 1 FROM server_connections WHERE system = 'fhir_shr'").fetchone()
        if not has_fhir_shr:
            cursor.execute(
                """
                INSERT INTO server_connections (system, name, base_url, username, encrypted_secret, is_active, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                ("fhir_shr", "FHIR R4 Server / Shared Health Record (SHR)", settings.FHIR_SHR_URL, settings.FHIR_SHR_USERNAME, encrypt_secret(settings.FHIR_SHR_PASSWORD), 1, now)
            )

        # Clean up legacy host.docker.internal in existing installations running natively
        if not is_running_in_docker():
            cursor.execute("UPDATE server_connections SET base_url = REPLACE(base_url, 'host.docker.internal', 'localhost') WHERE base_url LIKE '%host.docker.internal%'")

        conn.commit()

    conn.close()

def get_server_connection(system: str) -> Optional[Dict[str, Any]]:
    conn = get_db_connection()
    row = conn.execute("SELECT * FROM server_connections WHERE system = ?", (system,)).fetchone()
    # Backwards compatibility: fall back to dhis2_online when 'dhis2' is requested
    if not row and system in ("dhis2", "dhis2_online"):
        row = conn.execute("SELECT * FROM server_connections WHERE system = 'dhis2_online'").fetchone()
        if not row:
            row = conn.execute("SELECT * FROM server_connections WHERE system = 'dhis2'").fetchone()
    if not row and system == "dhis2_offline":
        row = conn.execute("SELECT * FROM server_connections WHERE system = 'dhis2_offline'").fetchone()
    if not row and system in ("dhis2_moh", "moh", "moh_dhis2"):
        row = conn.execute("SELECT * FROM server_connections WHERE system = 'dhis2_moh'").fetchone()
    conn.close()
    if not row:
        return None
    d = dict(row)
    d["secret"] = decrypt_secret(d.get("encrypted_secret", ""))
    d["raw_base_url"] = d.get("base_url", "")
    d["base_url"] = normalize_container_url(d.get("base_url", ""))
    d["tls_verify"] = bool(d.get("tls_verify", 1)) if d.get("tls_verify") is not None else True
    d["ca_cert_pem"] = str(d.get("ca_cert_pem") or "")
    return d

def update_server_connection(
    system: str,
    base_url: str,
    username: Optional[str],
    secret: Optional[str],
    name: Optional[str] = None,
    tls_verify: Optional[bool] = None,
    ca_cert_pem: Optional[str] = None,
):
    conn = get_db_connection()
    now = datetime.now(timezone.utc).isoformat()
    clean_url = clean_base_url(base_url, system=system)
    existing = conn.execute("SELECT * FROM server_connections WHERE system = ?", (system,)).fetchone()
    if existing:
        enc = encrypt_secret(secret) if secret is not None else existing["encrypted_secret"]
        u_name = name or existing["name"]
        u_user = username if username is not None else existing["username"]
        u_tls = int(bool(tls_verify)) if tls_verify is not None else (existing["tls_verify"] if "tls_verify" in existing.keys() and existing["tls_verify"] is not None else 1)
        u_ca = ca_cert_pem if ca_cert_pem is not None else (existing["ca_cert_pem"] if "ca_cert_pem" in existing.keys() and existing["ca_cert_pem"] is not None else "")
        conn.execute(
            """
            UPDATE server_connections
            SET base_url = ?, username = ?, encrypted_secret = ?, name = ?, tls_verify = ?, ca_cert_pem = ?, updated_at = ?
            WHERE system = ?
            """,
            (clean_url, u_user, enc, u_name, u_tls, u_ca, now, system)
        )
    else:
        conn.execute(
            """
            INSERT INTO server_connections (system, name, base_url, username, encrypted_secret, is_active, tls_verify, ca_cert_pem, updated_at)
            VALUES (?, ?, ?, ?, ?, 1, ?, ?, ?)
            """,
            (system, name or system.upper(), clean_url, username or "", encrypt_secret(secret or ""), int(True if tls_verify is None else bool(tls_verify)), ca_cert_pem or "", now)
        )
    conn.commit()
    conn.close()

def list_server_connections() -> List[Dict[str, Any]]:
    conn = get_db_connection()
    rows = conn.execute("SELECT system, name, base_url, username, is_active, tls_verify, ca_cert_pem, updated_at FROM server_connections ORDER BY system").fetchall()
    conn.close()
    out = []
    for r in rows:
        d = dict(r)
        d["tls_verify"] = bool(d.get("tls_verify", 1)) if d.get("tls_verify") is not None else True
        d["has_custom_ca"] = bool((d.get("ca_cert_pem") or "").strip())
        out.append(d)
    return out

def save_checkpoint(module: str, checkpoint_key: str, data: Dict[str, Any]):
    conn = get_db_connection()
    now = datetime.now(timezone.utc).isoformat()
    conn.execute(
        """
        INSERT INTO checkpoints (module, checkpoint_key, data_json, updated_at)
        VALUES (?, ?, ?, ?)
        ON CONFLICT(module, checkpoint_key) DO UPDATE SET data_json = excluded.data_json, updated_at = excluded.updated_at
        """,
        (module, checkpoint_key, json.dumps(data), now)
    )
    conn.commit()
    conn.close()

def get_checkpoint(module: str, checkpoint_key: str) -> Optional[Dict[str, Any]]:
    conn = get_db_connection()
    row = conn.execute("SELECT data_json FROM checkpoints WHERE module = ? AND checkpoint_key = ?", (module, checkpoint_key)).fetchone()
    conn.close()
    if row:
        try:
            return json.loads(row["data_json"])
        except Exception:
            return None
    return None

def update_user_password(user_id: int, new_password: str):
    conn = get_db_connection()
    conn.execute(
        "UPDATE users SET password_hash = ?, must_change_password = 0 WHERE id = ?",
        (hash_password(new_password), user_id)
    )
    conn.commit()
    conn.close()


def list_checkpoints(module: str, limit: int = 25) -> List[Dict[str, Any]]:
    conn = get_db_connection()
    rows = conn.execute(
        "SELECT checkpoint_key, data_json, updated_at FROM checkpoints WHERE module = ? ORDER BY updated_at DESC LIMIT ?",
        (module, limit),
    ).fetchall()
    conn.close()
    out: List[Dict[str, Any]] = []
    for r in rows:
        try:
            payload = json.loads(r["data_json"])
        except Exception:
            payload = {}
        out.append({"checkpoint_key": r["checkpoint_key"], "updated_at": r["updated_at"], **payload})
    return out


def record_openhim_audit(
    *,
    method: str,
    path: str,
    status_code: int,
    duration_ms: float = 0.0,
    transaction_id: str = "",
    client_id: str = "",
    channel_name: str = "",
    actor: str = "",
    role: str = "",
    remote_addr: str = "",
    metadata: Optional[Dict[str, Any]] = None,
) -> None:
    try:
        conn = get_db_connection()
        now = datetime.now(timezone.utc).isoformat()
        conn.execute(
            """
            INSERT INTO openhim_audit_logs (
                transaction_id, client_id, channel_name, method, path,
                actor, role, status_code, duration_ms, remote_addr, metadata_json, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                transaction_id or "",
                client_id or "",
                channel_name or "",
                method,
                path,
                actor or "",
                role or "",
                int(status_code),
                round(float(duration_ms), 2),
                remote_addr or "",
                json.dumps(metadata or {}),
                now,
            ),
        )
        conn.commit()
        conn.close()
    except Exception:
        pass


def list_openhim_audit_logs(limit: int = 100) -> List[Dict[str, Any]]:
    conn = get_db_connection()
    rows = conn.execute(
        "SELECT * FROM openhim_audit_logs ORDER BY id DESC LIMIT ?",
        (limit,),
    ).fetchall()
    conn.close()
    out: List[Dict[str, Any]] = []
    for r in rows:
        d = dict(r)
        try:
            d["metadata"] = json.loads(d.pop("metadata_json", "{}") or "{}")
        except Exception:
            d["metadata"] = {}
        out.append(d)
    return out


def parse_allowed_facilities(raw_val: Any) -> List[str]:
    if isinstance(raw_val, list):
        cleaned = [str(x).strip() for x in raw_val if str(x).strip()]
        return cleaned or ["*"]
    if isinstance(raw_val, str) and raw_val.strip():
        try:
            parsed = json.loads(raw_val)
            if isinstance(parsed, list):
                cleaned = [str(x).strip() for x in parsed if str(x).strip()]
                return cleaned or ["*"]
        except Exception:
            parts = [p.strip() for p in raw_val.split(",") if p.strip()]
            if parts:
                return parts
    return ["*"]


def get_live_user_auth_state(user_id: Any, username: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """Fetch live role, facility scope, and module permissions for an authenticated DB user."""
    if not user_id:
        return None
    try:
        uid = int(user_id)
    except (TypeError, ValueError):
        return None
    if uid <= 0:
        return None
    from backend.core.permissions import normalize_module_permissions

    conn = get_db_connection()
    try:
        row = conn.execute(
            "SELECT id, username, role, must_change_password, allowed_facilities, module_permissions FROM users WHERE id = ?",
            (uid,),
        ).fetchone()
    finally:
        conn.close()
    if not row:
        return None
    if username and str(row["username"]) != str(username):
        return None
    return {
        "id": row["id"],
        "username": row["username"],
        "role": row["role"],
        "must_change_password": bool(row["must_change_password"]),
        "allowed_facilities": parse_allowed_facilities(row["allowed_facilities"]),
        "module_permissions": normalize_module_permissions(row["role"], row["module_permissions"]),
    }


def list_users_summary() -> List[Dict[str, Any]]:
    from backend.core.permissions import normalize_module_permissions

    conn = get_db_connection()
    rows = conn.execute(
        "SELECT id, username, role, must_change_password, allowed_facilities, module_permissions, created_at FROM users ORDER BY id ASC"
    ).fetchall()
    conn.close()
    out: List[Dict[str, Any]] = []
    for r in rows:
        d = dict(r)
        d["must_change_password"] = bool(d.get("must_change_password"))
        d["allowed_facilities"] = parse_allowed_facilities(d.get("allowed_facilities"))
        d["module_permissions"] = normalize_module_permissions(d.get("role"), d.get("module_permissions"))
        out.append(d)
    return out


def update_user_allowed_facilities(user_id: int, allowed_facilities: List[str]) -> bool:
    cleaned = [str(x).strip() for x in (allowed_facilities or []) if str(x).strip()] or ["*"]
    conn = get_db_connection()
    cur = conn.execute(
        "UPDATE users SET allowed_facilities = ? WHERE id = ?",
        (json.dumps(cleaned), int(user_id)),
    )
    conn.commit()
    changed = cur.rowcount > 0
    conn.close()
    return changed


def create_user_account(
    *,
    username: str,
    password: str,
    role: str = "operator",
    allowed_facilities: Optional[List[str]] = None,
    module_permissions: Optional[Dict[str, str]] = None,
    must_change_password: bool = True,
) -> Dict[str, Any]:
    from backend.core.permissions import VALID_ROLES, normalize_module_permissions

    clean_username = str(username or "").strip()
    if len(clean_username) < 3:
        raise ValueError("Username must be at least 3 characters.")
    if len(password or "") < 8:
        raise ValueError("Password must be at least 8 characters.")
    clean_role = str(role or "operator").strip().lower()
    if clean_role not in VALID_ROLES:
        raise ValueError("Role must be 'admin', 'operator', 'viewer', or 'custom'.")
    cleaned_facs = [str(x).strip() for x in (allowed_facilities or []) if str(x).strip()] or ["*"]
    resolved_perms = normalize_module_permissions(clean_role, module_permissions)
    stored_perms_json = None if clean_role == "admin" else json.dumps(resolved_perms)

    conn = get_db_connection()
    try:
        existing = conn.execute("SELECT id FROM users WHERE LOWER(username) = LOWER(?)", (clean_username,)).fetchone()
        if existing:
            raise ValueError(f"Username '{clean_username}' already exists.")
        now = datetime.now(timezone.utc).isoformat()
        conn.execute(
            """
            INSERT INTO users (username, password_hash, role, must_change_password, allowed_facilities, module_permissions, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                clean_username,
                hash_password(password),
                clean_role,
                1 if must_change_password else 0,
                json.dumps(cleaned_facs),
                stored_perms_json,
                now,
            ),
        )
        conn.commit()
        row = conn.execute(
            "SELECT id, username, role, must_change_password, allowed_facilities, module_permissions, created_at FROM users WHERE username = ?",
            (clean_username,),
        ).fetchone()
    finally:
        conn.close()

    return {
        "id": row["id"],
        "username": row["username"],
        "role": row["role"],
        "must_change_password": bool(row["must_change_password"]),
        "allowed_facilities": parse_allowed_facilities(row["allowed_facilities"]),
        "module_permissions": normalize_module_permissions(row["role"], row["module_permissions"]),
        "created_at": row["created_at"],
    }


def update_user_account(
    user_id: int,
    *,
    role: Optional[str] = None,
    allowed_facilities: Optional[List[str]] = None,
    module_permissions: Optional[Dict[str, str]] = None,
    new_password: Optional[str] = None,
    must_change_password: Optional[bool] = None,
) -> Optional[Dict[str, Any]]:
    from backend.core.permissions import VALID_ROLES, normalize_module_permissions

    conn = get_db_connection()
    try:
        existing = conn.execute(
            "SELECT id, username, role, must_change_password, allowed_facilities, module_permissions, created_at FROM users WHERE id = ?",
            (int(user_id),),
        ).fetchone()
        if not existing:
            return None

        next_role = existing["role"]
        if role is not None:
            clean_role = str(role).strip().lower()
            if clean_role not in VALID_ROLES:
                raise ValueError("Role must be 'admin', 'operator', 'viewer', or 'custom'.")
            if existing["role"] == "admin" and clean_role != "admin":
                admin_count = conn.execute("SELECT COUNT(*) AS c FROM users WHERE role = 'admin'").fetchone()["c"]
                if int(admin_count) <= 1:
                    raise ValueError("Cannot demote the last remaining administrator.")
            next_role = clean_role

        next_facs = (
            json.dumps([str(x).strip() for x in allowed_facilities if str(x).strip()] or ["*"])
            if allowed_facilities is not None
            else existing["allowed_facilities"]
        )

        if next_role == "admin":
            next_perms_json = None
        elif module_permissions is not None:
            next_perms_json = json.dumps(normalize_module_permissions(next_role, module_permissions))
        elif role is not None and next_role != existing["role"]:
            next_perms_json = json.dumps(normalize_module_permissions(next_role, None))
        else:
            next_perms_json = existing["module_permissions"]

        next_must_change = (
            (1 if must_change_password else 0)
            if must_change_password is not None
            else int(existing["must_change_password"] or 0)
        )

        if new_password is not None and new_password != "":
            if len(new_password) < 8:
                raise ValueError("Password must be at least 8 characters.")
            conn.execute(
                """
                UPDATE users
                SET role = ?, allowed_facilities = ?, module_permissions = ?, password_hash = ?, must_change_password = ?
                WHERE id = ?
                """,
                (next_role, next_facs, next_perms_json, hash_password(new_password), next_must_change, int(user_id)),
            )
        else:
            conn.execute(
                """
                UPDATE users
                SET role = ?, allowed_facilities = ?, module_permissions = ?, must_change_password = ?
                WHERE id = ?
                """,
                (next_role, next_facs, next_perms_json, next_must_change, int(user_id)),
            )
        conn.commit()
        row = conn.execute(
            "SELECT id, username, role, must_change_password, allowed_facilities, module_permissions, created_at FROM users WHERE id = ?",
            (int(user_id),),
        ).fetchone()
    finally:
        conn.close()

    return {
        "id": row["id"],
        "username": row["username"],
        "role": row["role"],
        "must_change_password": bool(row["must_change_password"]),
        "allowed_facilities": parse_allowed_facilities(row["allowed_facilities"]),
        "module_permissions": normalize_module_permissions(row["role"], row["module_permissions"]),
        "created_at": row["created_at"],
    }


def delete_user_account(user_id: int) -> bool:
    conn = get_db_connection()
    try:
        existing = conn.execute("SELECT id, role FROM users WHERE id = ?", (int(user_id),)).fetchone()
        if not existing:
            return False
        if existing["role"] == "admin":
            admin_count = conn.execute("SELECT COUNT(*) AS c FROM users WHERE role = 'admin'").fetchone()["c"]
            if int(admin_count) <= 1:
                raise ValueError("Cannot delete the last remaining administrator.")
        cur = conn.execute("DELETE FROM users WHERE id = ?", (int(user_id),))
        conn.commit()
        return cur.rowcount > 0
    finally:
        conn.close()


def make_watermark_key(system: str, facility_key: str, visit_type: str) -> str:
    raw_vt = str(visit_type or "").strip()
    if "," in raw_vt or ";" in raw_vt:
        parts = sorted({p.strip().lower() for p in re.split(r"[,;]+", raw_vt) if p.strip()})
        norm_vt = ",".join(parts)
    else:
        norm_vt = raw_vt.lower()
    return f"{system.strip().lower()}:{facility_key.strip().lower()}:{norm_vt}"


def get_watermark(system: str, facility_key: str, visit_type: str) -> Optional[Dict[str, Any]]:
    wkey = make_watermark_key(system, facility_key, visit_type)
    conn = get_db_connection()
    row = conn.execute("SELECT * FROM interop_watermarks WHERE watermark_key = ?", (wkey,)).fetchone()
    conn.close()
    return dict(row) if row else None


def upsert_watermark(
    *,
    system: str,
    facility_name: str,
    facility_code: str,
    visit_type: str,
    last_synced_at: str,
    last_job_id: str = "",
    records_synced: int = 0,
) -> Dict[str, Any]:
    wkey = make_watermark_key(system, facility_code or facility_name, visit_type)
    now = datetime.now(timezone.utc).isoformat()
    conn = get_db_connection()
    conn.execute(
        """
        INSERT INTO interop_watermarks (
            watermark_key, system, facility_name, facility_code, visit_type,
            last_synced_at, last_job_id, records_synced, updated_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(watermark_key) DO UPDATE SET
            facility_name = excluded.facility_name,
            facility_code = excluded.facility_code,
            last_synced_at = excluded.last_synced_at,
            last_job_id = excluded.last_job_id,
            records_synced = excluded.records_synced,
            updated_at = excluded.updated_at
        """,
        (
            wkey,
            system.strip().lower(),
            facility_name,
            facility_code or "",
            visit_type,
            last_synced_at,
            last_job_id or "",
            int(records_synced or 0),
            now,
        ),
    )
    conn.commit()
    row = conn.execute("SELECT * FROM interop_watermarks WHERE watermark_key = ?", (wkey,)).fetchone()
    conn.close()
    return dict(row) if row else {"watermark_key": wkey, "last_synced_at": last_synced_at}


def list_watermarks() -> List[Dict[str, Any]]:
    conn = get_db_connection()
    rows = conn.execute("SELECT * FROM interop_watermarks ORDER BY updated_at DESC").fetchall()
    conn.close()
    return [dict(r) for r in rows]


def delete_watermark(watermark_key: str) -> bool:
    conn = get_db_connection()
    cur = conn.execute("DELETE FROM interop_watermarks WHERE watermark_key = ?", (watermark_key,))
    conn.commit()
    ok = cur.rowcount > 0
    conn.close()
    return ok


def record_audit_event(
    *,
    actor: str,
    role: str = "",
    category: str = "system",
    action: str,
    target: str = "",
    status: str = "success",
    details: str = "",
) -> None:
    """Append an immutable administrative/security audit trail record."""
    try:
        conn = get_db_connection()
        try:
            conn.execute(
                """
                INSERT INTO security_audit_logs (actor, role, category, action, target, status, details, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    str(actor or "system")[:120],
                    str(role or "")[:40],
                    str(category or "system")[:60],
                    str(action or "")[:120],
                    str(target or "")[:200],
                    str(status or "success")[:32],
                    str(details or "")[:1000],
                    datetime.now(timezone.utc).isoformat(),
                ),
            )
            conn.commit()
        finally:
            conn.close()
    except Exception:
        # Never break primary request flow if audit logging hits a transient lock
        pass


def list_audit_events(
    *,
    category: Optional[str] = None,
    actor: Optional[str] = None,
    search: Optional[str] = None,
    limit: int = 200,
) -> List[Dict[str, Any]]:
    conn = get_db_connection()
    try:
        clauses: List[str] = []
        params: List[Any] = []
        if category and category.strip() and category.strip().lower() != "all":
            clauses.append("LOWER(category) = ?")
            params.append(category.strip().lower())
        if actor and actor.strip():
            clauses.append("LOWER(actor) LIKE ?")
            params.append(f"%{actor.strip().lower()}%")
        if search and search.strip():
            q = f"%{search.strip().lower()}%"
            clauses.append(
                "(LOWER(actor) LIKE ? OR LOWER(action) LIKE ? OR LOWER(target) LIKE ? OR LOWER(details) LIKE ?)"
            )
            params.extend([q, q, q, q])
        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        lim = max(1, min(int(limit or 200), 1000))
        params.append(lim)
        rows = conn.execute(
            f"SELECT * FROM security_audit_logs {where_sql} ORDER BY id DESC LIMIT ?",
            tuple(params),
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()

