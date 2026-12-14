"""OpenMRS 3 Database Backup, Container Discovery, and Retention Service.

Supports both:
- Local Linux/Windows Docker hosts (e.g., Clonezilla-deployed `/home/<user>/openmrs-production`
  stacks running `openmrs-production-db-1` MariaDB/MySQL)
- Remote Linux servers over SSH (via Paramiko, with optional sudo)
"""

from __future__ import annotations

import gzip
import logging
import os
import re
import shlex
import shutil
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from backend.core.jobs.engine import JobContext

logger = logging.getLogger("imnid.server_management.backup")

DEFAULT_BACKUP_DIR = "/home/backup"
DEFAULT_FILENAME_PREFIX = "openmrs-backup"
VALID_FORMATS = ("sql.gz", "sql")

_CONTAINER_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$")
_DB_NAME_RE = re.compile(r"^[A-Za-z0-9_$-]{1,64}$")
_PREFIX_RE = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")
_BACKUP_FILE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*\.sql(\.gz)?$", re.IGNORECASE)


def normalize_file_format(raw: Any) -> str:
    val = str(raw or "sql.gz").strip().lower().lstrip(".")
    if val in ("sql", "plain", "uncompressed"):
        return "sql"
    return "sql.gz"


def normalize_target_mode(raw: Any) -> str:
    val = str(raw or "local").strip().lower()
    if val in ("ssh", "remote", "remote_ssh"):
        return "ssh"
    return "local"


def sanitize_filename_prefix(raw: Any) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_.-]+", "-", str(raw or "").strip()).strip(".-")
    if not cleaned:
        return DEFAULT_FILENAME_PREFIX
    return cleaned[:64]


def validate_container_name(name: str) -> str:
    clean = str(name or "").strip()
    if not clean or not _CONTAINER_RE.match(clean):
        raise ValueError(f"Invalid Docker container name: {name!r}")
    return clean


def validate_db_name(name: str) -> str:
    clean = str(name or "").strip() or "openmrs"
    if not _DB_NAME_RE.match(clean):
        raise ValueError(f"Invalid database name: {name!r}")
    return clean


def format_bytes(num_bytes: int) -> str:
    n = float(max(0, int(num_bytes or 0)))
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024.0 or unit == "TB":
            return f"{int(n)} B" if unit == "B" else f"{n:.2f} {unit}"
        n /= 1024.0
    return f"{n:.2f} TB"


def resolve_backup_directory(output_dir: Optional[str] = None) -> Path:
    raw = str(output_dir or "").strip()
    if not raw:
        raw = DEFAULT_BACKUP_DIR
    if raw.startswith("[Local"):
        raise ValueError(
            f"Invalid backup folder '{raw}': browser-only '[Local Folder]' selections cannot be used by "
            "the background backup service. Enter or browse a real server path such as /home/backup."
        )
    path = Path(raw).expanduser()
    if not path.is_absolute():
        raise ValueError(
            f"Backup folder '{raw}' must be an absolute server path (for example /home/backup)."
        )
    return path


def list_server_subdirectories(path: Optional[str] = None) -> Dict[str, Any]:
    """Browse real server directories so users in Chrome can pick genuine absolute paths."""
    raw = str(path or "").strip()
    if not raw or raw.startswith("[Local"):
        raw = DEFAULT_BACKUP_DIR if Path(DEFAULT_BACKUP_DIR).is_dir() else "/home"

    target = Path(raw).expanduser()
    if not target.is_absolute():
        target = Path("/home")
    while not target.is_dir() and target != target.parent:
        target = target.parent

    try:
        resolved = target.resolve()
    except OSError:
        resolved = target

    subdirs: List[Dict[str, Any]] = []
    error_msg = ""
    try:
        for entry in sorted(resolved.iterdir(), key=lambda p: p.name.lower()):
            if entry.name.startswith("."):
                continue
            try:
                if entry.is_dir():
                    subdirs.append(
                        {
                            "name": entry.name,
                            "path": str(entry),
                            "writable": os.access(str(entry), os.W_OK),
                        }
                    )
            except OSError:
                continue
    except OSError as exc:
        error_msg = str(exc)

    shortcuts: List[Dict[str, str]] = []
    for label, cand in (
        ("Default (/home/backup)", DEFAULT_BACKUP_DIR),
        ("Home (/home)", "/home"),
        ("Mounted Drives (/media)", "/media"),
        ("External Mounts (/mnt)", "/mnt"),
        ("IMNID Data Exports", "/var/lib/imnid-hub/data/exports"),
    ):
        if Path(cand).is_dir() or cand == DEFAULT_BACKUP_DIR:
            shortcuts.append({"label": label, "path": cand})

    parent_path = str(resolved.parent) if resolved != resolved.parent else None
    return {
        "current_path": str(resolved),
        "parent_path": parent_path,
        "writable": os.access(str(resolved), os.W_OK),
        "directories": subdirs[:200],
        "shortcuts": shortcuts,
        "error": error_msg,
    }


def find_local_openmrs_project_dirs() -> List[str]:
    """Locate Clonezilla-style `/home/*/openmrs-production` or `/opt/openmrs-production` stacks."""
    found: List[str] = []
    candidates: List[Path] = [
        Path.home() / "openmrs-production",
        Path("/opt/openmrs-production"),
    ]
    home_root = Path("/home")
    if home_root.is_dir():
        try:
            for child in sorted(home_root.iterdir()):
                cand = child / "openmrs-production"
                if cand.is_dir():
                    candidates.append(cand)
        except OSError:
            pass

    seen = set()
    for p in candidates:
        try:
            resolved = str(p.resolve())
        except OSError:
            resolved = str(p)
        if resolved in seen:
            continue
        if p.is_dir() and ((p / "docker-compose.yml").is_file() or (p / ".env").is_file()):
            seen.add(resolved)
            found.append(resolved)
    return found


def parse_env_file(env_path: Path) -> Dict[str, str]:
    """Read key=value pairs from an OpenMRS `.env` file without evaluating shell code."""
    values: Dict[str, str] = {}
    if not env_path.is_file():
        return values
    try:
        for raw_line in env_path.read_text(encoding="utf-8", errors="replace").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            k = k.strip()
            v = v.strip()
            if len(v) >= 2 and v[0] == v[-1] and v[0] in ("'", '"'):
                v = v[1:-1]
            if k:
                values[k] = v
    except OSError:
        pass
    return values


def _parse_docker_ps_lines(stdout: str) -> List[Dict[str, Any]]:
    containers: List[Dict[str, Any]] = []
    for line in (stdout or "").splitlines():
        line = line.strip()
        if not line:
            continue
        parts = line.split("\t")
        while len(parts) < 6:
            parts.append("")
        name, image, status, project, service, workdir = [p.strip() for p in parts[:6]]
        running = status.lower().startswith("up")
        healthy = "(healthy)" in status.lower()
        containers.append(
            {
                "name": name,
                "image": image,
                "status": status,
                "running": running,
                "healthy": healthy,
                "project": project,
                "service": service,
                "working_dir": workdir,
            }
        )
    return containers


def _select_openmrs_db_container(
    containers: List[Dict[str, Any]],
    preferred_name: str = "",
) -> Tuple[Optional[Dict[str, Any]], List[Dict[str, Any]]]:
    """Pick the best OpenMRS 3 MariaDB/MySQL container and identify sibling stack containers."""
    pref = str(preferred_name or "").strip()
    if pref:
        for c in containers:
            if c["name"] == pref:
                project = c.get("project")
                stack = [x for x in containers if project and x.get("project") == project] or [c]
                return c, stack

    def _score(c: Dict[str, Any]) -> int:
        name_l = c["name"].lower()
        img_l = c["image"].lower()
        proj_l = c["project"].lower()
        svc_l = c["service"].lower()
        is_sql = ("mariadb" in img_l) or ("mysql" in img_l)
        if not is_sql and svc_l != "db":
            return -1
        score = 0
        if c["running"]:
            score += 100
        if c["healthy"]:
            score += 20
        if name_l == "openmrs-production-db-1":
            score += 80
        if "openmrs" in proj_l or "openmrs" in name_l:
            score += 50
        if svc_l == "db" or name_l.endswith("-db-1") or name_l.endswith("_db_1"):
            score += 30
        if is_sql:
            score += 15
        return score

    ranked = sorted(
        [(c, _score(c)) for c in containers if _score(c) >= 0],
        key=lambda item: item[1],
        reverse=True,
    )
    selected = ranked[0][0] if ranked else None

    if selected and selected.get("project"):
        stack = [c for c in containers if c.get("project") == selected["project"]]
    else:
        stack = [
            c
            for c in containers
            if "openmrs" in c["name"].lower() or "openmrs" in c["project"].lower()
        ]
    return selected, stack


def _inspect_disk_info(target_dir: Path) -> Dict[str, Any]:
    exists = target_dir.exists()
    check_path = target_dir if exists else target_dir.parent
    while not check_path.exists() and check_path != check_path.parent:
        check_path = check_path.parent

    writable = False
    if exists:
        writable = os.access(str(target_dir), os.W_OK)
    elif check_path.exists():
        writable = os.access(str(check_path), os.W_OK)

    disk_free_bytes = 0
    disk_total_bytes = 0
    try:
        usage = shutil.disk_usage(str(check_path))
        disk_free_bytes = int(usage.free)
        disk_total_bytes = int(usage.total)
    except OSError:
        pass

    return {
        "path": str(target_dir),
        "exists": exists,
        "writable": writable,
        "free_bytes": disk_free_bytes,
        "free_human": format_bytes(disk_free_bytes),
        "total_bytes": disk_total_bytes,
        "total_human": format_bytes(disk_total_bytes),
    }


def _open_ssh_client(
    host: str,
    port: int,
    username: str,
    password: str,
    timeout: int = 15,
):
    import paramiko

    clean_host = str(host or "").strip()
    clean_user = str(username or "").strip()
    if not clean_host or not clean_user:
        raise ValueError("SSH host and username are required for remote backup mode.")

    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    client.connect(
        hostname=clean_host,
        port=int(port or 22),
        username=clean_user,
        password=password or None,
        timeout=timeout,
        allow_agent=not bool(password),
        look_for_keys=not bool(password),
    )
    return client


def _ssh_exec_capture(
    client,
    command: str,
    *,
    use_sudo: bool = False,
    sudo_password: str = "",
    timeout: int = 20,
) -> Tuple[int, str, str]:
    full_cmd = f"sudo -S -p '' {command}" if use_sudo else command
    stdin, stdout, stderr = client.exec_command(full_cmd, timeout=timeout)
    if use_sudo and sudo_password:
        stdin.write(f"{sudo_password}\n")
        stdin.flush()
    try:
        stdin.channel.shutdown_write()
    except Exception:
        pass
    out_text = stdout.read().decode("utf-8", errors="replace")
    err_text = stderr.read().decode("utf-8", errors="replace")
    exit_code = stdout.channel.recv_exit_status()
    return exit_code, out_text, err_text


def _container_probe_shell_snippet() -> str:
    return (
        'DUMP_BIN=$(command -v mariadb-dump || command -v mysqldump || true); '
        'GZIP_BIN=$(command -v gzip || true); '
        'DB_NAME="${MYSQL_DATABASE:-${MARIADB_DATABASE:-openmrs}}"; '
        'DB_USER="${MYSQL_USER:-${MARIADB_USER:-}}"; '
        'if [ -n "${MYSQL_PASSWORD:-}${MYSQL_ROOT_PASSWORD:-}${MARIADB_PASSWORD:-}${MARIADB_ROOT_PASSWORD:-}" ]; '
        'then HAS_PW=1; else HAS_PW=0; fi; '
        'printf "DUMP_BIN=%s\\nGZIP_BIN=%s\\nDB_NAME=%s\\nDB_USER=%s\\nHAS_PW=%s\\n" '
        '"$DUMP_BIN" "$GZIP_BIN" "$DB_NAME" "$DB_USER" "$HAS_PW"'
    )


def _parse_probe_kv(text: str) -> Dict[str, str]:
    res: Dict[str, str] = {}
    for line in (text or "").splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            res[k.strip()] = v.strip()
    return res


def detect_openmrs_environment(
    *,
    target_mode: str = "local",
    container_name: str = "",
    output_dir: str = DEFAULT_BACKUP_DIR,
    ssh_host: str = "",
    ssh_port: int = 22,
    ssh_username: str = "",
    ssh_password: str = "",
    ssh_use_sudo: bool = False,
) -> Dict[str, Any]:
    """Auto-detect the hospital's OpenMRS 3 Docker stack, MariaDB container, and backup directory."""
    mode = normalize_target_mode(target_mode)
    backup_dir = resolve_backup_directory(output_dir)
    disk_info = _inspect_disk_info(backup_dir)

    ps_fmt = '{{.Names}}\t{{.Image}}\t{{.Status}}\t{{.Label "com.docker.compose.project"}}\t{{.Label "com.docker.compose.service"}}\t{{.Label "com.docker.compose.project.working_dir"}}'

    docker_available = False
    docker_error = ""
    containers: List[Dict[str, Any]] = []
    probe_info: Dict[str, str] = {}

    if mode == "local":
        docker_bin = shutil.which("docker")
        if not docker_bin:
            docker_error = "Docker CLI was not found on this machine."
        else:
            try:
                proc = subprocess.run(
                    [docker_bin, "ps", "-a", "--format", ps_fmt],
                    capture_output=True,
                    text=True,
                    timeout=12,
                )
                if proc.returncode == 0:
                    docker_available = True
                    containers = _parse_docker_ps_lines(proc.stdout)
                else:
                    docker_error = (proc.stderr or proc.stdout or "Failed to query Docker daemon.").strip()
            except Exception as exc:
                docker_error = str(exc)

        db_container, stack = _select_openmrs_db_container(containers, preferred_name=container_name)
        if docker_available and db_container and db_container.get("running"):
            try:
                p_probe = subprocess.run(
                    [docker_bin, "exec", db_container["name"], "sh", "-c", _container_probe_shell_snippet()],
                    capture_output=True,
                    text=True,
                    timeout=10,
                )
                if p_probe.returncode == 0:
                    probe_info = _parse_probe_kv(p_probe.stdout)
            except Exception:
                pass
        env_dirs = find_local_openmrs_project_dirs()
    else:
        env_dirs = []
        client = None
        try:
            client = _open_ssh_client(ssh_host, ssh_port, ssh_username, ssh_password)
            rc, out, err = _ssh_exec_capture(
                client,
                f"docker ps -a --format {shlex.quote(ps_fmt)}",
                use_sudo=ssh_use_sudo,
                sudo_password=ssh_password,
            )
            if rc == 0:
                docker_available = True
                containers = _parse_docker_ps_lines(out)
            else:
                docker_error = (err or out or "Failed to query Docker over SSH.").strip()

            db_container, stack = _select_openmrs_db_container(containers, preferred_name=container_name)
            if docker_available and db_container and db_container.get("running"):
                rc_p, out_p, _ = _ssh_exec_capture(
                    client,
                    f"docker exec {shlex.quote(db_container['name'])} sh -c {shlex.quote(_container_probe_shell_snippet())}",
                    use_sudo=ssh_use_sudo,
                    sudo_password=ssh_password,
                )
                if rc_p == 0:
                    probe_info = _parse_probe_kv(out_p)
        except Exception as exc:
            docker_error = str(exc)
            db_container, stack = None, []
        finally:
            if client is not None:
                try:
                    client.close()
                except Exception:
                    pass

    existing_backups = list_backup_files(str(backup_dir))["files"] if backup_dir else []
    return {
        "target_mode": mode,
        "docker_available": docker_available,
        "docker_error": docker_error,
        "db_container": db_container,
        "stack_containers": stack,
        "all_db_candidates": [
            c
            for c in containers
            if any(k in c["image"].lower() for k in ("mariadb", "mysql"))
            or c["service"].lower() == "db"
        ],
        "detected_db_name": probe_info.get("DB_NAME") or "openmrs",
        "detected_db_user": probe_info.get("DB_USER") or "openmrs",
        "has_container_password": probe_info.get("HAS_PW") == "1",
        "dump_tool": probe_info.get("DUMP_BIN") or "",
        "gzip_available": True,  # Python built-in gzip handles compression locally for both local & SSH
        "project_dir": (db_container or {}).get("working_dir") or (env_dirs[0] if env_dirs else ""),
        "env_dirs_found": env_dirs,
        "backup_directory": disk_info,
        "existing_backup_count": len(existing_backups),
        "latest_backup": existing_backups[0] if existing_backups else None,
    }


def test_openmrs_backup_connection(
    *,
    target_mode: str = "local",
    container_name: str = "",
    project_dir: str = "",
    db_name: str = "openmrs",
    db_user: str = "",
    db_password: str = "",
    ssh_host: str = "",
    ssh_port: int = 22,
    ssh_username: str = "",
    ssh_password: str = "",
    ssh_use_sudo: bool = False,
) -> Dict[str, Any]:
    """Verify Docker access, dump binary, and live MariaDB/MySQL query connectivity without writing a dump."""
    mode = normalize_target_mode(target_mode)
    env = detect_openmrs_environment(
        target_mode=mode,
        container_name=container_name,
        ssh_host=ssh_host,
        ssh_port=ssh_port,
        ssh_username=ssh_username,
        ssh_password=ssh_password,
        ssh_use_sudo=ssh_use_sudo,
    )
    if not env["docker_available"]:
        return {"ok": False, "detail": env["docker_error"] or "Docker is not reachable.", "environment": env}

    chosen = env.get("db_container")
    if not chosen:
        return {
            "ok": False,
            "detail": "No OpenMRS 3 MariaDB/MySQL container found. Specify the container name manually.",
            "environment": env,
        }
    if not chosen.get("running"):
        return {
            "ok": False,
            "detail": f"Container '{chosen['name']}' is not running ({chosen['status']}).",
            "environment": env,
        }

    target_container = validate_container_name(chosen["name"])
    target_db = validate_db_name(db_name or env.get("detected_db_name") or "openmrs")

    resolved_user, resolved_pw = _resolve_optional_credentials(
        mode=mode,
        project_dir=project_dir or env.get("project_dir") or "",
        db_user=db_user,
        db_password=db_password,
    )

    check_script = _build_db_ping_script(target_db, explicit_user=resolved_user, has_explicit_pw=bool(resolved_pw))

    if mode == "local":
        docker_bin = shutil.which("docker") or "docker"
        cmd = [docker_bin, "exec"]
        if resolved_pw:
            cmd.extend(["-e", f"IMNID_EXPLICIT_PWD={resolved_pw}"])
        if resolved_user:
            cmd.extend(["-e", f"IMNID_EXPLICIT_USER={resolved_user}"])
        cmd.extend([target_container, "sh", "-c", check_script])
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
        if proc.returncode != 0:
            return {
                "ok": False,
                "detail": (proc.stderr or proc.stdout or "Database authentication test failed.").strip(),
                "environment": env,
            }
        table_count = proc.stdout.strip().splitlines()[-1] if proc.stdout.strip() else "?"
        return {
            "ok": True,
            "detail": f"Connected to '{target_container}' database '{target_db}' ({table_count} tables verified, dump tool ready).",
            "container_name": target_container,
            "db_name": target_db,
            "table_count": table_count,
            "environment": env,
        }

    client = None
    try:
        client = _open_ssh_client(ssh_host, ssh_port, ssh_username, ssh_password)
        env_flags = []
        if resolved_pw:
            env_flags.append(f"-e IMNID_EXPLICIT_PWD={shlex.quote(resolved_pw)}")
        if resolved_user:
            env_flags.append(f"-e IMNID_EXPLICIT_USER={shlex.quote(resolved_user)}")
        env_part = (" " + " ".join(env_flags)) if env_flags else ""
        remote_cmd = f"docker exec{env_part} {shlex.quote(target_container)} sh -c {shlex.quote(check_script)}"
        rc, out, err = _ssh_exec_capture(
            client,
            remote_cmd,
            use_sudo=ssh_use_sudo,
            sudo_password=ssh_password,
            timeout=20,
        )
        if rc != 0:
            return {
                "ok": False,
                "detail": (err or out or "Remote database test failed.").strip(),
                "environment": env,
            }
        table_count = out.strip().splitlines()[-1] if out.strip() else "?"
        return {
            "ok": True,
            "detail": f"SSH connected to {ssh_host} -> '{target_container}' database '{target_db}' ({table_count} tables verified).",
            "container_name": target_container,
            "db_name": target_db,
            "table_count": table_count,
            "environment": env,
        }
    except Exception as exc:
        return {"ok": False, "detail": str(exc), "environment": env}
    finally:
        if client is not None:
            try:
                client.close()
            except Exception:
                pass


def _resolve_optional_credentials(
    *,
    mode: str,
    project_dir: str,
    db_user: str,
    db_password: str,
) -> Tuple[str, str]:
    """Return explicit credentials if provided; otherwise attempt local `.env` fallback only if needed."""
    clean_u = str(db_user or "").strip()
    clean_p = str(db_password or "")
    if clean_u or clean_p:
        return clean_u, clean_p
    # Container's own env vars are always preferred first; `.env` is only needed if explicit override requested
    if mode == "local" and project_dir:
        env_map = parse_env_file(Path(project_dir) / ".env")
        if env_map.get("OMRS_DB_PASSWORD"):
            return env_map.get("OMRS_DB_USER", "openmrs"), env_map["OMRS_DB_PASSWORD"]
    return "", ""


def _build_db_ping_script(db_name: str, *, explicit_user: str, has_explicit_pw: bool) -> str:
    safe_db = validate_db_name(db_name)
    return (
        'set -e; '
        'DUMP_BIN=$(command -v mariadb-dump || command -v mysqldump); '
        'CLI_BIN=$(command -v mariadb || command -v mysql); '
        'if [ -z "$DUMP_BIN" ]; then echo "Neither mariadb-dump nor mysqldump found in container" >&2; exit 12; fi; '
        'U="${IMNID_EXPLICIT_USER:-${MYSQL_USER:-${MARIADB_USER:-root}}}"; '
        'P="${IMNID_EXPLICIT_PWD:-${MYSQL_PASSWORD:-${MARIADB_PASSWORD:-${MYSQL_ROOT_PASSWORD:-${MARIADB_ROOT_PASSWORD:-}}}}}"; '
        'MYSQL_PWD="$P" "$CLI_BIN" -N -B -u "$U" '
        f"-e \"SELECT COUNT(*) FROM information_schema.tables WHERE table_schema = '{safe_db}';\""
    )


def _build_dump_script(db_name: str) -> str:
    quoted_db = shlex.quote(db_name)
    return (
        'set -e; '
        'DUMP_BIN=$(command -v mariadb-dump || command -v mysqldump); '
        'if [ -z "$DUMP_BIN" ]; then echo "Neither mariadb-dump nor mysqldump found in container" >&2; exit 12; fi; '
        'U="${IMNID_EXPLICIT_USER:-${MYSQL_USER:-${MARIADB_USER:-root}}}"; '
        'P="${IMNID_EXPLICIT_PWD:-${MYSQL_PASSWORD:-${MARIADB_PASSWORD:-${MYSQL_ROOT_PASSWORD:-${MARIADB_ROOT_PASSWORD:-}}}}}"; '
        'if [ -z "$P" ]; then echo "Database password not available in container environment or backup settings" >&2; exit 13; fi; '
        'exec env MYSQL_PWD="$P" "$DUMP_BIN" '
        '-u "$U" '
        '--single-transaction '
        '--quick '
        '--routines '
        '--triggers '
        '--events '
        '--hex-blob '
        '--add-drop-table '
        '--default-character-set=utf8mb4 '
        f'{quoted_db}'
    )


def _verify_backup_file(path: Path, file_format: str) -> Tuple[bool, str]:
    if not path.is_file():
        return False, "Backup file was not created."
    size = path.stat().st_size
    if size < 256:
        return False, f"Backup file is suspiciously small ({size} bytes)."

    try:
        if file_format == "sql.gz":
            with gzip.open(path, "rb") as gz:
                head = gz.read(4096)
        else:
            with open(path, "rb") as fh:
                head = fh.read(4096)
    except Exception as exc:
        return False, f"Backup archive verification failed: {exc}"

    head_text = head.decode("utf-8", errors="ignore")
    markers = ("MariaDB dump", "MySQL dump", "CREATE TABLE", "SET @OLD_", "DROP TABLE")
    if not any(m in head_text for m in markers):
        return False, "Backup output does not appear to be a valid MariaDB/MySQL SQL dump."
    return True, f"Verified valid {file_format.upper()} dump ({format_bytes(size)})."


def _match_owner_to_dir(file_path: Path, parent_dir: Path) -> None:
    """When running as root (systemd service), match file owner to parent directory (e.g. kbrom:kbrom)."""
    try:
        if hasattr(os, "geteuid") and os.geteuid() == 0:
            st = parent_dir.stat()
            if st.st_uid != 0 or st.st_gid != 0:
                os.chown(str(file_path), st.st_uid, st.st_gid)
    except Exception:
        pass


def prune_old_backups(
    output_dir: Path,
    filename_prefix: str,
    retention_count: int,
) -> List[str]:
    """Delete oldest backups matching `<prefix>-*.sql[.gz]` beyond `retention_count`."""
    keep = int(retention_count or 0)
    if keep <= 0 or not output_dir.is_dir():
        return []

    prefix = sanitize_filename_prefix(filename_prefix)
    pattern = re.compile(rf"^{re.escape(prefix)}-\d{{8}}-\d{{6}}\.sql(\.gz)?$", re.IGNORECASE)
    matching: List[Path] = []
    for entry in output_dir.iterdir():
        if entry.is_file() and pattern.match(entry.name):
            matching.append(entry)

    matching.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    deleted: List[str] = []
    for old_file in matching[keep:]:
        try:
            old_file.unlink()
            deleted.append(old_file.name)
        except OSError as exc:
            logger.warning("Failed to prune old backup %s: %s", old_file, exc)
    return deleted


def list_backup_files(output_dir: Optional[str] = None) -> Dict[str, Any]:
    """List `.sql` and `.sql.gz` backup files inside the target backup directory."""
    target = resolve_backup_directory(output_dir)
    disk = _inspect_disk_info(target)
    files: List[Dict[str, Any]] = []
    if target.is_dir():
        try:
            for entry in target.iterdir():
                if not entry.is_file() or entry.name.startswith("."):
                    continue
                if not _BACKUP_FILE_RE.match(entry.name):
                    continue
                try:
                    st = entry.stat()
                except OSError:
                    continue
                low = entry.name.lower()
                fmt = "sql.gz" if low.endswith(".sql.gz") else "sql"
                files.append(
                    {
                        "filename": entry.name,
                        "path": str(entry.resolve()),
                        "size_bytes": int(st.st_size),
                        "size_human": format_bytes(st.st_size),
                        "file_format": fmt,
                        "modified_at": datetime.fromtimestamp(st.st_mtime, tz=timezone.utc).isoformat(),
                    }
                )
        except OSError as exc:
            logger.warning("Failed to list backup directory %s: %s", target, exc)

    files.sort(key=lambda item: item["modified_at"], reverse=True)
    total_size = sum(f["size_bytes"] for f in files)
    return {
        "output_dir": str(target),
        "directory": disk,
        "files": files,
        "count": len(files),
        "total_size_bytes": total_size,
        "total_size_human": format_bytes(total_size),
    }


def resolve_safe_backup_file(output_dir: str, filename: str) -> Path:
    """Resolve `<output_dir>/<filename>` safely, blocking path traversal or non-SQL targets."""
    clean_name = str(filename or "").strip()
    if (
        not clean_name
        or "/" in clean_name
        or "\\" in clean_name
        or ".." in clean_name
        or not _BACKUP_FILE_RE.match(clean_name)
    ):
        raise ValueError("Invalid backup filename.")

    base_dir = resolve_backup_directory(output_dir).resolve()
    candidate = (base_dir / clean_name).resolve()
    if candidate.parent != base_dir:
        raise ValueError("Invalid backup path.")
    if not candidate.is_file():
        raise FileNotFoundError(f"Backup file not found: {clean_name}")
    return candidate


def delete_backup_file(output_dir: str, filename: str) -> Dict[str, Any]:
    path = resolve_safe_backup_file(output_dir, filename)
    size = path.stat().st_size
    path.unlink()
    return {"deleted": True, "filename": path.name, "freed_bytes": size, "freed_human": format_bytes(size)}


def run_openmrs_backup_worker(
    ctx: JobContext,
    *,
    target_mode: str = "local",
    container_name: str = "",
    project_dir: str = "",
    db_name: str = "openmrs",
    db_user: str = "",
    db_password: str = "",
    ssh_host: str = "",
    ssh_port: int = 22,
    ssh_username: str = "",
    ssh_password: str = "",
    ssh_use_sudo: bool = False,
    output_dir: str = DEFAULT_BACKUP_DIR,
    filename_prefix: str = DEFAULT_FILENAME_PREFIX,
    file_format: str = "sql.gz",
    retention_count: int = 30,
    schedule_id: Optional[str] = None,
) -> None:
    """Job engine worker that executes an OpenMRS 3 MariaDB/MySQL dump to disk."""
    mode = normalize_target_mode(target_mode)
    fmt = normalize_file_format(file_format)
    prefix = sanitize_filename_prefix(filename_prefix)
    dest_dir = resolve_backup_directory(output_dir)
    started_ts = time.time()

    ctx.log("=" * 65)
    ctx.log(f"Starting OpenMRS 3 Database Backup ({mode.upper()}, format=.{fmt})")
    ctx.log(f" • Output Directory: {dest_dir}")
    ctx.log(f" • Retention Policy: {'Keep last ' + str(retention_count) + ' backups' if int(retention_count or 0) > 0 else 'Keep all backups'}")
    if mode == "ssh":
        ctx.log(f" • Remote Server: {ssh_username}@{ssh_host}:{ssh_port} (sudo={'yes' if ssh_use_sudo else 'no'})")
    ctx.log("=" * 65)
    ctx.update_progress(5, 100, "Detecting OpenMRS 3 database container...", log_update=False)

    part_path: Optional[Path] = None
    try:
        dest_dir.mkdir(parents=True, exist_ok=True)
        if not os.access(str(dest_dir), os.W_OK):
            raise PermissionError(f"Output directory is not writable: {dest_dir}")

        target_container = str(container_name or "").strip()
        detected_project_dir = str(project_dir or "").strip()
        target_db = str(db_name or "").strip()

        if not target_container:
            env = detect_openmrs_environment(
                target_mode=mode,
                output_dir=str(dest_dir),
                ssh_host=ssh_host,
                ssh_port=ssh_port,
                ssh_username=ssh_username,
                ssh_password=ssh_password,
                ssh_use_sudo=ssh_use_sudo,
            )
            if not env["docker_available"]:
                raise RuntimeError(env["docker_error"] or "Docker daemon is not reachable.")
            chosen = env.get("db_container")
            if not chosen:
                raise RuntimeError(
                    "Could not auto-detect an OpenMRS 3 MariaDB/MySQL container. "
                    "Verify OpenMRS 3 is running or enter the container name explicitly."
                )
            if not chosen.get("running"):
                raise RuntimeError(f"Detected container '{chosen['name']}' is not running ({chosen['status']}).")
            target_container = chosen["name"]
            if not detected_project_dir:
                detected_project_dir = env.get("project_dir") or ""
            if not target_db:
                target_db = env.get("detected_db_name") or "openmrs"
            ctx.log(f"Auto-detected OpenMRS 3 DB container: {target_container} ({chosen['image']})")
        else:
            ctx.log(f"Using configured DB container: {target_container}")

        target_container = validate_container_name(target_container)
        target_db = validate_db_name(target_db or "openmrs")

        resolved_user, resolved_pw = _resolve_optional_credentials(
            mode=mode,
            project_dir=detected_project_dir,
            db_user=db_user,
            db_password=db_password,
        )
        if resolved_pw:
            ctx.log(f"Database credentials resolved (user={resolved_user or 'auto'}, source=override/.env).")
        else:
            ctx.log("Using MariaDB credentials directly from running container environment.")

        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        ext = ".sql.gz" if fmt == "sql.gz" else ".sql"
        filename = f"{prefix}-{stamp}{ext}"
        final_path = dest_dir / filename
        part_path = dest_dir / f".{filename}.part"

        dump_script = _build_dump_script(target_db)
        ctx.update_progress(15, 100, f"Streaming dump from {target_container} ({target_db})...", log_update=False)
        ctx.log(f"Running consistent dump (`--single-transaction --routines --triggers --events`) -> {final_path}")

        raw_bytes = 0
        if mode == "local":
            raw_bytes = _stream_local_docker_dump(
                ctx=ctx,
                container_name=target_container,
                dump_script=dump_script,
                explicit_user=resolved_user,
                explicit_pw=resolved_pw,
                part_path=part_path,
                file_format=fmt,
            )
        else:
            raw_bytes = _stream_ssh_docker_dump(
                ctx=ctx,
                container_name=target_container,
                dump_script=dump_script,
                explicit_user=resolved_user,
                explicit_pw=resolved_pw,
                ssh_host=ssh_host,
                ssh_port=ssh_port,
                ssh_username=ssh_username,
                ssh_password=ssh_password,
                ssh_use_sudo=ssh_use_sudo,
                part_path=part_path,
                file_format=fmt,
            )

        if ctx.is_canceled():
            if part_path.exists():
                part_path.unlink(missing_ok=True)
            ctx.status = "canceled"
            ctx.message = "OpenMRS 3 database backup canceled by user."
            _notify_schedule(schedule_id, ctx.job_id, "canceled", None, 0)
            return

        ctx.update_progress(88, 100, "Verifying SQL dump integrity...", log_update=False)
        ok, verify_msg = _verify_backup_file(part_path, fmt)
        if not ok:
            raise RuntimeError(verify_msg)
        ctx.log(verify_msg)

        os.replace(str(part_path), str(final_path))
        part_path = None
        try:
            os.chmod(str(final_path), 0o644)
        except OSError:
            pass
        _match_owner_to_dir(final_path, dest_dir)

        final_size = final_path.stat().st_size
        pruned: List[str] = []
        if int(retention_count or 0) > 0:
            ctx.update_progress(94, 100, f"Applying retention policy (keep last {retention_count})...", log_update=False)
            pruned = prune_old_backups(dest_dir, prefix, int(retention_count))
            if pruned:
                ctx.log(f"Retention pruned {len(pruned)} older backup(s): {', '.join(pruned)}")
            else:
                ctx.log(f"Retention check complete (0 older files exceeded limit of {retention_count}).")

        elapsed = round(time.time() - started_ts, 2)
        ratio_note = ""
        if fmt == "sql.gz" and raw_bytes > 0:
            saved_pct = max(0.0, (1.0 - (final_size / float(raw_bytes))) * 100.0)
            ratio_note = f" (compressed {saved_pct:.0f}% from {format_bytes(raw_bytes)} raw SQL)"

        ctx.meta["backup_result"] = {
            "filename": filename,
            "path": str(final_path),
            "output_dir": str(dest_dir),
            "file_format": fmt,
            "size_bytes": final_size,
            "size_human": format_bytes(final_size),
            "raw_sql_bytes": raw_bytes,
            "container_name": target_container,
            "db_name": target_db,
            "pruned_files": pruned,
            "duration_seconds": elapsed,
        }
        ctx.artifacts["backup_file"] = filename
        ctx.artifacts["backup_dir"] = str(dest_dir)
        ctx.set_result_file(str(final_path))

        summary_msg = f"Backup complete: {filename} ({format_bytes(final_size)}) in {elapsed}s"
        ctx.log("=" * 65)
        ctx.log(f"{summary_msg}{ratio_note}")
        ctx.log(f"Saved at: {final_path}")
        ctx.log("=" * 65)

        ctx.update_progress(
            progress=100,
            total=1,
            success_count=1,
            fail_count=0,
            message=summary_msg,
        )
        ctx.status = "completed"
        _notify_schedule(schedule_id, ctx.job_id, "completed", str(final_path), final_size)

    except Exception as exc:
        if part_path and part_path.exists():
            try:
                part_path.unlink()
            except OSError:
                pass
        ctx.add_error(f"OpenMRS 3 database backup failed: {exc}")
        ctx.status = "failed"
        _notify_schedule(schedule_id, ctx.job_id, "failed", None, 0)


def _stream_local_docker_dump(
    *,
    ctx: JobContext,
    container_name: str,
    dump_script: str,
    explicit_user: str,
    explicit_pw: str,
    part_path: Path,
    file_format: str,
) -> int:
    docker_bin = shutil.which("docker")
    if not docker_bin:
        raise RuntimeError("Docker CLI not found on host.")

    cmd = [docker_bin, "exec"]
    if explicit_pw:
        cmd.extend(["-e", f"IMNID_EXPLICIT_PWD={explicit_pw}"])
    if explicit_user:
        cmd.extend(["-e", f"IMNID_EXPLICIT_USER={explicit_user}"])
    cmd.extend([container_name, "sh", "-c", dump_script])

    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        bufsize=65536,
    )
    assert proc.stdout is not None and proc.stderr is not None

    raw_bytes = 0
    last_log_mb = 0
    out_fh = gzip.open(part_path, "wb", compresslevel=6) if file_format == "sql.gz" else open(part_path, "wb")
    try:
        while True:
            if ctx.is_canceled():
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                return raw_bytes
            chunk = proc.stdout.read(65536)
            if not chunk:
                break
            out_fh.write(chunk)
            raw_bytes += len(chunk)
            mb = raw_bytes // (5 * 1024 * 1024)
            if mb > last_log_mb:
                last_log_mb = mb
                pct = min(82, 20 + int((raw_bytes / (raw_bytes + 25 * 1024 * 1024)) * 62))
                ctx.update_progress(
                    pct,
                    100,
                    f"Streaming SQL dump ({format_bytes(raw_bytes)} read)...",
                    log_update=False,
                )
    finally:
        out_fh.close()

    stderr_bytes = proc.stderr.read()
    ret = proc.wait()
    stderr_text = stderr_bytes.decode("utf-8", errors="replace").strip()
    if ret != 0:
        raise RuntimeError(stderr_text or f"mariadb-dump exited with code {ret}")
    if stderr_text:
        for line in stderr_text.splitlines()[:8]:
            ctx.log(f"  [dump note] {line}")
    return raw_bytes


def _stream_ssh_docker_dump(
    *,
    ctx: JobContext,
    container_name: str,
    dump_script: str,
    explicit_user: str,
    explicit_pw: str,
    ssh_host: str,
    ssh_port: int,
    ssh_username: str,
    ssh_password: str,
    ssh_use_sudo: bool,
    part_path: Path,
    file_format: str,
) -> int:
    client = _open_ssh_client(ssh_host, ssh_port, ssh_username, ssh_password)
    try:
        env_flags = []
        if explicit_pw:
            env_flags.append(f"-e IMNID_EXPLICIT_PWD={shlex.quote(explicit_pw)}")
        if explicit_user:
            env_flags.append(f"-e IMNID_EXPLICIT_USER={shlex.quote(explicit_user)}")
        env_part = (" " + " ".join(env_flags)) if env_flags else ""
        docker_cmd = f"docker exec{env_part} {shlex.quote(container_name)} sh -c {shlex.quote(dump_script)}"
        remote_cmd = f"sudo -S -p '' {docker_cmd}" if ssh_use_sudo else docker_cmd

        stdin, stdout, stderr = client.exec_command(remote_cmd)
        if ssh_use_sudo and ssh_password:
            stdin.write(f"{ssh_password}\n")
            stdin.flush()
        try:
            stdin.channel.shutdown_write()
        except Exception:
            pass

        raw_bytes = 0
        last_log_mb = 0
        out_fh = gzip.open(part_path, "wb", compresslevel=6) if file_format == "sql.gz" else open(part_path, "wb")
        try:
            while True:
                if ctx.is_canceled():
                    try:
                        stdout.channel.close()
                    except Exception:
                        pass
                    return raw_bytes
                chunk = stdout.read(65536)
                if not chunk:
                    break
                out_fh.write(chunk)
                raw_bytes += len(chunk)
                mb = raw_bytes // (5 * 1024 * 1024)
                if mb > last_log_mb:
                    last_log_mb = mb
                    pct = min(82, 20 + int((raw_bytes / (raw_bytes + 25 * 1024 * 1024)) * 62))
                    ctx.update_progress(
                        pct,
                        100,
                        f"Streaming remote SQL dump over SSH ({format_bytes(raw_bytes)} read)...",
                        log_update=False,
                    )
        finally:
            out_fh.close()

        err_text = stderr.read().decode("utf-8", errors="replace").strip()
        exit_code = stdout.channel.recv_exit_status()
        if exit_code != 0:
            raise RuntimeError(err_text or f"Remote mariadb-dump exited with code {exit_code}")
        if err_text:
            for line in err_text.splitlines()[:8]:
                ctx.log(f"  [remote note] {line}")
        return raw_bytes
    finally:
        try:
            client.close()
        except Exception:
            pass


def _notify_schedule(
    schedule_id: Optional[str],
    job_id: str,
    status: str,
    backup_file: Optional[str],
    size_bytes: int,
) -> None:
    if not schedule_id:
        return
    try:
        from backend.modules.server_management.scheduler import sync_backup_schedule_last_result
        sync_backup_schedule_last_result(schedule_id, job_id, status, backup_file, size_bytes)
    except Exception:
        pass
