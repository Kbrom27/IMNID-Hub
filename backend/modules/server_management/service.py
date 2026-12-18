"""OpenMRS 3 & Bahmni Database Backup, Restore, Discovery, and Retention Service.

Supports:
- OpenMRS 3 (Docker MariaDB/MySQL, e.g. Clonezilla `/home/<user>/openmrs-production`)
- Bahmni 0.93 / 2.x (CentOS/Linux bare-metal MySQL/MariaDB via `openmrs-runtime.properties`
  or root socket, AND Bahmni Docker `openmrsdb` containers)
- Both Local server execution and Remote Linux servers via SSH (including saved `bahmni_ssh` vault)
- Full Database Restore with pre-restore safety snapshot, service stop/restart, and verification
"""

from __future__ import annotations

import base64
import gzip
import logging
import os
import re
import shlex
import shutil
import socket
import string
import subprocess
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from backend.core.config import settings
from backend.core.jobs.engine import JobContext

logger = logging.getLogger("imnid.server_management.backup")

WINDOWS_DRIVES_ROOT = "__DRIVES__"
_WINDOWS_DRIVE_RE = re.compile(r"^[A-Za-z]:(?:[\\/]|$)")
_WINDOWS_UNC_RE = re.compile(r"^\\\\[^\\]+\\[^\\]+")


def get_host_fs_root() -> Optional[Path]:
    """Return the container mount that exposes the Docker host root filesystem (e.g. /host).

    Native installs return None and use the real host filesystem directly.
    """
    raw = (os.environ.get("HOST_FS_ROOT") or os.environ.get("IMNID_HOST_FS_ROOT") or "").strip()
    if not raw:
        return None
    try:
        root = Path(raw)
        if root.is_absolute() and root.is_dir():
            return root
    except OSError:
        pass
    return None


def _container_internal_prefixes() -> Tuple[Path, ...]:
    prefixes: List[Path] = [Path("/app"), Path("/tmp"), Path("/var/tmp"), Path("/home/appuser")]
    try:
        prefixes.append(Path(settings.DATA_DIR))
    except Exception:
        prefixes.append(Path("/data"))
    return tuple(prefixes)


def _is_container_internal_path(path: Path) -> bool:
    try:
        cand = Path(path)
    except (TypeError, ValueError):
        return False
    if not cand.is_absolute():
        return False
    for pref in _container_internal_prefixes():
        try:
            pref = Path(pref)
            if cand == pref or pref in cand.parents:
                return True
        except (TypeError, ValueError):
            continue
    return False


def _to_fs_path(logical_path: Path) -> Path:
    """Translate a user-facing host path (e.g. /home/backup) to its container filesystem path."""
    p = Path(logical_path)
    root = get_host_fs_root()
    if root is None or _is_container_internal_path(p):
        return p
    try:
        rel = p.relative_to("/")
    except (ValueError, AttributeError):
        return p
    return root / rel


def _fs_to_logical(fs_path: Path) -> Path:
    """Translate a container filesystem path back to the host-facing logical path."""
    p = Path(fs_path)
    root = get_host_fs_root()
    if root is not None:
        try:
            rel = p.resolve().relative_to(root.resolve())
            return Path("/") / rel if str(rel) != "." else Path("/")
        except (ValueError, OSError):
            try:
                rel = p.relative_to(root)
                return Path("/") / rel if str(rel) != "." else Path("/")
            except (ValueError, OSError):
                return p
    return p


def get_host_home_dir() -> Path:
    """Return the home directory of the computer running IMNID Hub (host home when mounted)."""
    root = get_host_fs_root()
    if root is None:
        return Path.home()
    env_home = (os.environ.get("HOST_HOME") or os.environ.get("IMNID_HOST_HOME") or "").strip()
    if env_home.startswith("/"):
        return Path(env_home)
    try:
        host_home_root = root / "home"
        if host_home_root.is_dir():
            candidates = sorted(
                p.name for p in host_home_root.iterdir() if p.is_dir() and not p.name.startswith(".")
            )
            if candidates:
                return Path("/home") / candidates[0]
    except OSError:
        pass
    return Path("/root")


def get_host_hostname() -> str:
    """Return the real host hostname, reading it from the mounted host root when available."""
    root = get_host_fs_root()
    if root is not None:
        try:
            hn = (root / "etc" / "hostname").read_text(encoding="utf-8", errors="ignore").strip()
            if hn:
                return hn
        except OSError:
            pass
    try:
        return socket.gethostname() or "this-host"
    except Exception:
        return "this-host"


def get_host_os() -> str:
    """Return normalized OS identifier ('windows', 'macos', or 'linux') of the host running IMNID Hub."""
    if os.name == "nt" or sys.platform == "win32":
        return "windows"
    if sys.platform == "darwin":
        return "macos"
    return "linux"


def get_default_backup_dir() -> str:
    """Return the default absolute backup folder appropriate for the host OS where IMNID Hub runs."""
    if get_host_os() == "linux":
        return "/home/backup"
    return str(Path.home() / "IMNID-Backups")


DEFAULT_BACKUP_DIR = get_default_backup_dir()
DEFAULT_FILENAME_PREFIX = "openmrs-backup"
DEFAULT_BAHMNI_PREFIX = "bahmni-backup"
VALID_FORMATS = ("sql.gz", "sql")
VALID_EMR_SYSTEMS = ("openmrs3", "bahmni")
VALID_DEPLOYMENTS = ("auto", "docker", "bare_metal")

_CONTAINER_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$")
_DB_NAME_RE = re.compile(r"^[A-Za-z0-9_$-]{1,64}$")
_BACKUP_FILE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*\.sql(\.gz)?$", re.IGNORECASE)

_NON_OPENMRS_DB_KEYWORDS: Tuple[str, ...] = (
    "postgres",
    "pgsql",
    "odoo",
    "openerp",
    "openelis",
    "elis",
    "mart",
    "metabase",
    "reports",
    "crater",
    "dcm4chee",
    "pacs",
    "atomfeed",
    "proxy",
    "httpd",
    "apache",
    "nginx",
)


def normalize_emr_system(raw: Any) -> str:
    val = str(raw or "openmrs3").strip().lower()
    if "bahmni" in val or val in ("legacy", "legacy21", "openmrs2", "2.1", "0.93"):
        return "bahmni"
    return "openmrs3"


def normalize_deployment_type(raw: Any, emr_system: str = "openmrs3") -> str:
    val = str(raw or "auto").strip().lower().replace("-", "_")
    if val in ("bare_metal", "baremetal", "centos", "centos_bare_metal", "native", "host"):
        return "bare_metal"
    if val in ("docker", "container"):
        return "docker"
    return "auto"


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


def sanitize_filename_prefix(raw: Any, emr_system: str = "openmrs3") -> str:
    fallback = DEFAULT_BAHMNI_PREFIX if normalize_emr_system(emr_system) == "bahmni" else DEFAULT_FILENAME_PREFIX
    cleaned = re.sub(r"[^A-Za-z0-9_.-]+", "-", str(raw or "").strip()).strip(".-")
    if not cleaned:
        return fallback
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


def _strip_matching_quotes(raw: str) -> str:
    s = str(raw or "").strip()
    if len(s) >= 2 and s[0] == s[-1] and s[0] in ('"', "'"):
        return s[1:-1].strip()
    return s


def _assert_dir_writable(dest_dir: Path, display_dir: Optional[Path] = None) -> None:
    """Verify genuine write permission on Linux, macOS, and Windows (including NTFS/UNC/ACLs)."""
    probe = dest_dir / f".imnid_write_check_{os.getpid()}_{uuid.uuid4().hex[:8]}"
    try:
        with open(probe, "wb") as fh:
            fh.write(b"ok")
        probe.unlink(missing_ok=True)
    except OSError as exc:
        try:
            probe.unlink(missing_ok=True)
        except OSError:
            pass
        shown = display_dir if display_dir is not None else _fs_to_logical(dest_dir)
        raise PermissionError(f"Output directory is not writable by IMNID Hub: {shown} ({exc})")


def _list_windows_drives() -> List[Dict[str, Any]]:
    """Return all mounted drive letters on Windows hosts (e.g. C:\\, D:\\, E:\\)."""
    drives: List[Dict[str, Any]] = []
    if get_host_os() != "windows":
        return drives

    bitmask = 0
    try:
        import ctypes
        bitmask = int(ctypes.windll.kernel32.GetLogicalDrives())
    except Exception:
        bitmask = 0

    for idx, letter in enumerate(string.ascii_uppercase):
        if bitmask:
            present = bool(bitmask & (1 << idx))
        else:
            try:
                present = Path(f"{letter}:\\").exists()
            except OSError:
                present = False
        if present:
            drive_path = f"{letter}:\\"
            drives.append(
                {
                    "name": f"Local Disk ({letter}:)",
                    "path": drive_path,
                    "writable": True,
                    "is_drive": True,
                }
            )
    return drives


def _discover_mounted_drives_posix(host_os: str) -> List[Dict[str, str]]:
    """Discover mounted external drives / USB volumes on Linux or macOS."""
    mounts: List[Dict[str, str]] = []
    seen = set()
    base = get_host_fs_root() or Path("/")
    logical_roots = [Path("/Volumes")] if host_os == "macos" else [Path("/media"), Path("/mnt")]
    for logical_root in logical_roots:
        root = _to_fs_path(logical_root)
        if not root.is_dir():
            continue
        try:
            for child in sorted(root.iterdir(), key=lambda p: p.name.lower()):
                if child.name.startswith(".") or not child.is_dir():
                    continue
                child_logical = _fs_to_logical(child)
                # On Ubuntu/Desktop Linux, USB drives mount at /media/<user>/<drive>
                if host_os == "linux" and logical_root == Path("/media"):
                    sub_found = False
                    try:
                        for sub in sorted(child.iterdir(), key=lambda p: p.name.lower()):
                            if not sub.name.startswith(".") and sub.is_dir():
                                sp = str(_fs_to_logical(sub))
                                if sp not in seen:
                                    seen.add(sp)
                                    mounts.append({"label": f"Drive: {sub.name}", "path": sp})
                                    sub_found = True
                    except OSError:
                        pass
                    if sub_found:
                        continue
                cp = str(child_logical)
                if cp not in seen:
                    seen.add(cp)
                    mounts.append({"label": f"Mount: {child.name}", "path": cp})
                if len(mounts) >= 6:
                    return mounts
        except OSError:
            continue
    return mounts


def get_host_platform_info() -> Dict[str, Any]:
    """Return host OS, hostname, default backup folder, and quick presets for the machine running IMNID Hub."""
    host_os = get_host_os()
    os_label = {"windows": "Windows", "macos": "macOS", "linux": "Linux"}.get(host_os, host_os.title())
    default_dir = get_default_backup_dir()
    home = get_host_home_dir()
    exports_str = str(settings.exports_dir.resolve())
    hostname = get_host_hostname()

    presets: List[Dict[str, str]] = []
    seen = set()

    def _add_preset(label: str, path_val: str) -> None:
        key = path_val.lower() if host_os == "windows" else path_val
        if path_val and key not in seen:
            seen.add(key)
            presets.append({"label": label, "path": path_val})

    def _host_dir_exists(p: Path) -> bool:
        try:
            return _to_fs_path(p).is_dir()
        except OSError:
            return False

    if host_os == "windows":
        _add_preset("IMNID-Backups", default_dir)
        if _host_dir_exists(home / "Desktop"):
            _add_preset("Desktop", str(home / "Desktop"))
        if _host_dir_exists(home / "Documents"):
            _add_preset("Documents", str(home / "Documents"))
        _add_preset("IMNID Exports", exports_str)
    elif host_os == "macos":
        _add_preset("IMNID-Backups", default_dir)
        if _host_dir_exists(home / "Desktop"):
            _add_preset("Desktop", str(home / "Desktop"))
        _add_preset("IMNID Exports", exports_str)
    else:
        _add_preset("/home/backup", "/home/backup")
        if str(home) not in ("/", "/root") and _host_dir_exists(home):
            _add_preset(f"Home ({home.name})", str(home))
        _add_preset("IMNID Exports", exports_str)

    return {
        "os": host_os,
        "os_label": os_label,
        "is_windows": host_os == "windows",
        "hostname": hostname,
        "path_sep": os.sep,
        "home_dir": str(home),
        "default_backup_dir": default_dir,
        "exports_dir": exports_str,
        "host_fs_mounted": get_host_fs_root() is not None,
        "presets": presets,
    }


def resolve_backup_directory(output_dir: Optional[str] = None) -> Path:
    host_os = get_host_os()
    default_dir = get_default_backup_dir()
    raw = _strip_matching_quotes(str(output_dir or "").strip())
    if not raw:
        raw = default_dir
    if raw.lower().startswith("[local"):
        raise ValueError(
            f"Invalid backup folder '{raw}': browser-only '[Local Folder]' selections cannot be used by "
            f"the background backup service. Enter or browse a real server path on this computer (for example {default_dir})."
        )
    if host_os == "windows":
        if raw == "/home/backup":
            raw = default_dir
        elif re.match(r"^[A-Za-z]:$", raw):
            raw = f"{raw}\\"

    if host_os != "windows" and (raw == "~" or raw.startswith("~/") or raw.startswith("~\\")):
        home_prefix = str(get_host_home_dir())
        raw = home_prefix + raw[1:]

    expanded = os.path.expandvars(raw)
    path = Path(expanded).expanduser()
    if not path.is_absolute():
        if host_os != "windows" and (_WINDOWS_DRIVE_RE.match(raw) or _WINDOWS_UNC_RE.match(raw)):
            host_name = get_host_hostname()
            raise ValueError(
                f"Backup folder '{raw}' is a Windows path, but IMNID Hub is running on {host_os.title()} ({host_name}). "
                f"Scheduled backups save directly to the computer where IMNID Hub is installed — enter a folder on this host "
                f"(for example {default_dir}) or install IMNID Hub on the Windows computer."
            )
        raise ValueError(
            f"Backup folder '{raw}' must be an absolute path on this host (for example {default_dir})."
        )
    return path


def create_host_directory(path: str) -> Dict[str, Any]:
    """Create a directory anywhere on the host running IMNID Hub and verify it is writable."""
    target = resolve_backup_directory(path)
    target_fs = _to_fs_path(target)

    # Remember the nearest existing parent owner so folders created while running as
    # root inside Docker remain owned by the host user (when not in a root-owned dir).
    parent_owner: Optional[Tuple[int, int]] = None
    existing_ancestor: Optional[Path] = None
    try:
        probe = target_fs.parent
        while probe != probe.parent and not probe.exists():
            probe = probe.parent
        if probe.exists():
            existing_ancestor = probe
            st = probe.stat()
            parent_owner = (int(st.st_uid), int(st.st_gid))
    except OSError:
        parent_owner = None

    target_fs.mkdir(parents=True, exist_ok=True)

    if parent_owner is not None and existing_ancestor is not None and hasattr(os, "geteuid") and os.geteuid() == 0:
        try:
            cur = target_fs
            while cur != existing_ancestor and cur != cur.parent:
                os.chown(str(cur), parent_owner[0], parent_owner[1])
                cur = cur.parent
        except OSError:
            pass

    _assert_dir_writable(target_fs, display_dir=target)
    return {
        "created": True,
        "path": str(target),
        "writable": True,
    }


def get_restore_upload_dir() -> Path:
    p = settings.uploads_dir / "db_restores"
    p.mkdir(parents=True, exist_ok=True)
    return p


def get_bahmni_ssh_vault_summary() -> Dict[str, Any]:
    """Return non-secret summary of the saved `bahmni_ssh` connection from Settings Vault."""
    try:
        from backend.core.database import get_server_connection
        from backend.modules.concepts.bahmni_ssh_deployer import parse_ssh_target

        conn = get_server_connection("bahmni_ssh")
        if not conn:
            return {"configured": False, "host": "", "port": 22, "username": ""}
        raw_url = str(conn.get("raw_base_url") or conn.get("base_url") or "").strip()
        host, port, _ = parse_ssh_target(raw_url)
        username = str(conn.get("username") or "").strip()
        return {
            "configured": bool(host and username),
            "host": host or "",
            "port": int(port or 22),
            "username": username,
            "has_password": bool(conn.get("secret")),
        }
    except Exception:
        return {"configured": False, "host": "", "port": 22, "username": ""}


def resolve_ssh_credentials(
    *,
    emr_system: str = "openmrs3",
    use_vault_ssh: bool = False,
    ssh_host: str = "",
    ssh_port: int = 22,
    ssh_username: str = "",
    ssh_password: str = "",
) -> Tuple[str, int, str, str]:
    """Resolve effective SSH credentials, optionally falling back to saved `bahmni_ssh` vault."""
    host = str(ssh_host or "").strip()
    port = int(ssh_port or 22)
    user = str(ssh_username or "").strip()
    pw = str(ssh_password or "")

    if use_vault_ssh or (normalize_emr_system(emr_system) == "bahmni" and not host):
        try:
            from backend.core.database import get_server_connection
            from backend.modules.concepts.bahmni_ssh_deployer import parse_ssh_target

            saved = get_server_connection("bahmni_ssh")
            if saved:
                raw_url = str(saved.get("raw_base_url") or saved.get("base_url") or "").strip()
                v_host, v_port, _ = parse_ssh_target(raw_url)
                if not host and v_host:
                    host = v_host
                if (not ssh_port or ssh_port == 22) and v_port:
                    port = int(v_port)
                if not user and saved.get("username"):
                    user = str(saved.get("username") or "").strip()
                if not pw and saved.get("secret"):
                    pw = str(saved.get("secret") or "")
        except Exception:
            pass

    return host, port, user, pw


def list_server_subdirectories(
    path: Optional[str] = None,
    show_hidden: bool = False,
) -> Dict[str, Any]:
    """Browse ANY directory (or drive on Windows) on the host where IMNID Hub is installed."""
    host_info = get_host_platform_info()
    host_os = host_info["os"]
    default_dir = host_info["default_backup_dir"]
    home = get_host_home_dir()

    def _is_dir_logical(p: Any) -> bool:
        try:
            return _to_fs_path(Path(p)).is_dir()
        except OSError:
            return False

    # Build rich OS-appropriate shortcuts so users can reach ANY location in 1 click
    shortcuts: List[Dict[str, str]] = []
    seen_sc = set()

    def _add_sc(label: str, sc_path: str, must_exist: bool = True) -> None:
        key = sc_path.lower() if host_os == "windows" else sc_path
        if not sc_path or key in seen_sc:
            return
        if must_exist and sc_path != WINDOWS_DRIVES_ROOT:
            if not _is_dir_logical(sc_path):
                return
        seen_sc.add(key)
        shortcuts.append({"label": label, "path": sc_path})

    if host_os == "windows":
        _add_sc("All Drives", WINDOWS_DRIVES_ROOT, must_exist=False)
        _add_sc("IMNID-Backups", default_dir, must_exist=False)
        _add_sc(f"Home ({home.name})", str(home))
        _add_sc("Desktop", str(home / "Desktop"))
        _add_sc("Documents", str(home / "Documents"))
        _add_sc("IMNID Exports", host_info["exports_dir"])
        for drv in _list_windows_drives():
            _add_sc(drv["path"], drv["path"], must_exist=False)
    elif host_os == "macos":
        _add_sc("Root (/)", "/")
        _add_sc("IMNID-Backups", default_dir, must_exist=False)
        _add_sc(f"Home ({home.name})", str(home))
        _add_sc("Desktop", str(home / "Desktop"))
        _add_sc("Documents", str(home / "Documents"))
        _add_sc("Volumes (/Volumes)", "/Volumes")
        for m in _discover_mounted_drives_posix("macos"):
            _add_sc(m["label"], m["path"])
        _add_sc("IMNID Exports", host_info["exports_dir"])
    else:
        _add_sc("Root (/)", "/")
        _add_sc("Default (/home/backup)", "/home/backup", must_exist=False)
        if _is_dir_logical(home):
            _add_sc(f"Home ({home.name})", str(home))
        if _is_dir_logical("/home") and str(home) != "/home":
            _add_sc("Users (/home)", "/home")
        if _is_dir_logical(home / "Desktop"):
            _add_sc("Desktop", str(home / "Desktop"))
        if _is_dir_logical(home / "Documents"):
            _add_sc("Documents", str(home / "Documents"))
        _add_sc("Media (/media)", "/media")
        _add_sc("Mounts (/mnt)", "/mnt")
        for m in _discover_mounted_drives_posix("linux"):
            _add_sc(m["label"], m["path"])
        _add_sc("IMNID Exports", host_info["exports_dir"])

    raw = _strip_matching_quotes(str(path or "").strip())

    # Special virtual root on Windows showing all available drives (C:\, D:\, E:\, ...)
    if host_os == "windows" and raw == WINDOWS_DRIVES_ROOT:
        drives = _list_windows_drives()
        return {
            "current_path": WINDOWS_DRIVES_ROOT,
            "display_path": f"All Drives on {host_info['hostname']}",
            "parent_path": None,
            "is_virtual_root": True,
            "writable": False,
            "directories": drives,
            "shortcuts": shortcuts,
            "requested_path": WINDOWS_DRIVES_ROOT,
            "requested_exists": True,
            "host_info": host_info,
            "error": "",
        }

    if not raw or raw.lower().startswith("[local") or (host_os == "windows" and raw == "/home/backup"):
        if _is_dir_logical(default_dir):
            raw = default_dir
        elif _is_dir_logical(home):
            raw = str(home)
        else:
            raw = "C:\\" if host_os == "windows" else "/"
    elif host_os == "windows" and re.match(r"^[A-Za-z]:$", raw):
        raw = f"{raw}\\"
    elif host_os != "windows" and (raw == "~" or raw.startswith("~/") or raw.startswith("~\\")):
        raw = str(home) + raw[1:]

    requested_target = Path(os.path.expandvars(raw)).expanduser()
    if not requested_target.is_absolute():
        requested_target = home if _is_dir_logical(home) else (Path("C:\\") if host_os == "windows" else Path("/"))

    requested_str = str(requested_target)
    requested_exists = _is_dir_logical(requested_target)

    target = requested_target
    while not _is_dir_logical(target) and target != target.parent:
        target = target.parent

    if not _is_dir_logical(target):
        target = home if _is_dir_logical(home) else (Path("C:\\") if host_os == "windows" else Path("/"))

    target_fs = _to_fs_path(target)
    try:
        resolved_fs = target_fs.resolve()
    except OSError:
        resolved_fs = target_fs

    host_root = get_host_fs_root()
    is_container_area = _is_container_internal_path(target)
    if host_root is not None and not is_container_area:
        try:
            resolved_fs.relative_to(host_root.resolve())
        except (ValueError, OSError):
            resolved_fs = target_fs
    resolved_logical = target if (host_root is not None and not is_container_area) else _fs_to_logical(resolved_fs)
    if host_root is not None and not is_container_area:
        if resolved_fs != target_fs:
            resolved_logical = _fs_to_logical(resolved_fs)
        else:
            resolved_logical = target

    subdirs: List[Dict[str, Any]] = []
    error_msg = ""
    try:
        for entry in sorted(resolved_fs.iterdir(), key=lambda p: p.name.lower()):
            if not show_hidden and entry.name.startswith("."):
                continue
            try:
                if entry.is_dir():
                    if host_root is not None and not is_container_area:
                        try:
                            entry.relative_to(host_root.resolve())
                            entry_path = str(_fs_to_logical(entry))
                        except (ValueError, OSError):
                            entry_path = str(resolved_logical / entry.name)
                    else:
                        entry_path = str(entry)
                    subdirs.append(
                        {
                            "name": entry.name,
                            "path": entry_path,
                            "writable": os.access(str(entry), os.W_OK),
                        }
                    )
            except OSError:
                continue
    except OSError as exc:
        error_msg = str(exc)

    if resolved_logical != resolved_logical.parent:
        parent_path: Optional[str] = str(resolved_logical.parent)
    elif host_os == "windows":
        # From a Windows drive root (e.g. C:\), "Up" opens the All Drives view
        parent_path = WINDOWS_DRIVES_ROOT
    else:
        parent_path = None

    return {
        "current_path": str(resolved_logical),
        "display_path": str(resolved_logical),
        "parent_path": parent_path,
        "is_virtual_root": False,
        "writable": os.access(str(resolved_fs), os.W_OK),
        "directories": subdirs[:500],
        "shortcuts": shortcuts,
        "requested_path": requested_str,
        "requested_exists": requested_exists,
        "host_info": host_info,
        "error": error_msg,
    }


def find_local_openmrs_project_dirs() -> List[str]:
    """Locate Clonezilla-style `/home/*/openmrs-production` or `/opt/openmrs-production` stacks."""
    found: List[str] = []
    home = get_host_home_dir()
    candidates: List[Path] = [
        home / "openmrs-production",
        Path("/opt/openmrs-production"),
    ]
    home_root = Path("/home")
    try:
        home_root_fs = _to_fs_path(home_root)
        if home_root_fs.is_dir():
            for child in sorted(home_root_fs.iterdir()):
                if child.name.startswith("."):
                    continue
                cand = home_root / child.name / "openmrs-production"
                if _to_fs_path(cand).is_dir():
                    candidates.append(cand)
    except OSError:
        pass

    seen = set()
    for p in candidates:
        logical = p
        p_fs = _to_fs_path(p)
        try:
            resolved = str(logical.resolve())
        except OSError:
            resolved = str(logical)
        if resolved in seen:
            continue
        try:
            if p_fs.is_dir() and ((p_fs / "docker-compose.yml").is_file() or (p_fs / ".env").is_file()):
                seen.add(resolved)
                found.append(resolved)
        except OSError:
            continue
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
    emr_system: str = "openmrs3",
) -> Tuple[Optional[Dict[str, Any]], List[Dict[str, Any]]]:
    """Pick the best OpenMRS 3 or Bahmni MariaDB/MySQL container and sibling stack containers."""
    pref = str(preferred_name or "").strip()
    if pref:
        for c in containers:
            if c["name"] == pref:
                project = c.get("project")
                stack = [x for x in containers if project and x.get("project") == project] or [c]
                return c, stack

    emr = normalize_emr_system(emr_system)

    def _score(c: Dict[str, Any]) -> int:
        name_l = c["name"].lower()
        img_l = c["image"].lower()
        proj_l = c["project"].lower()
        svc_l = c["service"].lower()
        is_sql = any(k in img_l for k in ("mariadb", "mysql", "percona", "openmrsdb"))
        for bad in _NON_OPENMRS_DB_KEYWORDS:
            if bad in name_l or (bad in img_l and not is_sql):
                return -1
        if not is_sql and svc_l not in ("db", "openmrsdb", "mysql"):
            return -1

        score = 0
        if c["running"]:
            score += 100
        if c["healthy"]:
            score += 20

        if emr == "bahmni":
            if "bahmni" in name_l or "bahmni" in proj_l:
                score += 90
            if "openmrsdb" in name_l or svc_l == "openmrsdb":
                score += 80
            if "openmrs-production" in name_l or proj_l == "openmrs-production":
                # Deprioritize O3 stack when specifically searching for Bahmni Docker
                score -= 60
        else:
            if name_l == "openmrs-production-db-1":
                score += 90
            if "openmrs" in proj_l or "openmrs" in name_l:
                score += 50
            if "bahmni" in name_l or "bahmni" in proj_l:
                score -= 40

        if svc_l in ("db", "openmrsdb") or name_l.endswith("-db-1") or name_l.endswith("_db_1"):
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
        kw = "bahmni" if emr == "bahmni" else "openmrs"
        stack = [c for c in containers if kw in c["name"].lower() or kw in c["project"].lower()]
    return selected, stack


def _find_sibling_app_container(
    stack_containers: List[Dict[str, Any]],
    db_container_name: str,
    emr_system: str = "openmrs3",
) -> Optional[str]:
    """Locate the OpenMRS/Bahmni backend application container to pause/restart during restore."""
    for c in stack_containers:
        if c["name"] == db_container_name or not c.get("running"):
            continue
        svc = c.get("service", "").lower()
        name_l = c["name"].lower()
        if emr_system == "bahmni":
            if svc == "openmrs" or ("openmrs" in name_l and "db" not in name_l and "web" not in name_l and "proxy" not in name_l):
                return c["name"]
        else:
            if svc == "backend" or name_l.endswith("-backend-1") or "openmrs-reference-application-3-backend" in c.get("image", "").lower():
                return c["name"]
    return None


def _inspect_disk_info(target_dir: Path) -> Dict[str, Any]:
    target_fs = _to_fs_path(target_dir)
    exists = target_fs.exists()
    check_path = target_fs if exists else target_fs.parent
    while not check_path.exists() and check_path != check_path.parent:
        check_path = check_path.parent

    writable = False
    if exists:
        writable = os.access(str(target_fs), os.W_OK)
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
        raise ValueError("SSH host and username are required for remote mode.")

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
        'DB_NAME="${OPENMRS_DB_NAME:-${MYSQL_DATABASE:-${MARIADB_DATABASE:-openmrs}}}"; '
        'DB_USER="${OPENMRS_DB_USERNAME:-${MYSQL_USER:-${MARIADB_USER:-}}}"; '
        'if [ -n "${MYSQL_PASSWORD:-}${MYSQL_ROOT_PASSWORD:-}${MARIADB_PASSWORD:-}${MARIADB_ROOT_PASSWORD:-}${OPENMRS_DB_PASSWORD:-}" ]; '
        'then HAS_PW=1; else HAS_PW=0; fi; '
        'printf "DUMP_BIN=%s\\nGZIP_BIN=%s\\nDB_NAME=%s\\nDB_USER=%s\\nHAS_PW=%s\\n" '
        '"$DUMP_BIN" "$GZIP_BIN" "$DB_NAME" "$DB_USER" "$HAS_PW"'
    )


def _bare_metal_probe_shell_snippet() -> str:
    return (
        'DUMP_BIN=$(command -v mysqldump || command -v mariadb-dump || true); '
        'MYSQL_BIN=$(command -v mysql || command -v mariadb || true); '
        'PROP_FOUND=""; '
        'for PROP in /opt/openmrs/etc/openmrs-runtime.properties /home/bahmni/.OpenMRS/openmrs-runtime.properties '
        '/etc/openmrs/openmrs-runtime.properties /opt/openmrs/openmrs-runtime.properties; do '
        'if [ -r "$PROP" ]; then PROP_FOUND="$PROP"; break; fi; done; '
        'printf "DUMP_BIN=%s\\nMYSQL_BIN=%s\\nPROP_FOUND=%s\\n" "$DUMP_BIN" "$MYSQL_BIN" "$PROP_FOUND"'
    )


def _parse_probe_kv(text: str) -> Dict[str, str]:
    res: Dict[str, str] = {}
    for line in (text or "").splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            res[k.strip()] = v.strip()
    return res


def _build_bahmni_bare_metal_cred_prelude(
    db_name: str,
    *,
    explicit_user: str = "",
    explicit_pw: str = "",
) -> str:
    """POSIX shell prelude that resolves Bahmni CentOS/Linux bare-metal MySQL credentials cleanly."""
    safe_db = validate_db_name(db_name)
    ov_user = shlex.quote(explicit_user or "")
    ov_pw_b64 = shlex.quote(base64.b64encode((explicit_pw or "").encode("utf-8")).decode("ascii"))
    return (
        "set -e\n"
        f"DB_NAME={shlex.quote(safe_db)}\n"
        f"DB_USER={ov_user}\n"
        f"OV_PW_B64={ov_pw_b64}\n"
        'DB_HOST=""\n'
        'DB_PORT=""\n'
        'DB_PW=""\n'
        'if [ -n "$OV_PW_B64" ]; then DB_PW=$(printf "%s" "$OV_PW_B64" | base64 -d 2>/dev/null || true); fi\n'
        'if [ -z "$DB_USER" ] || [ -z "$DB_PW" ]; then\n'
        '  for PROP in \\\n'
        '    /opt/openmrs/etc/openmrs-runtime.properties \\\n'
        '    /home/bahmni/.OpenMRS/openmrs-runtime.properties \\\n'
        '    /etc/openmrs/openmrs-runtime.properties \\\n'
        '    /opt/openmrs/openmrs-runtime.properties; do\n'
        '    if [ -r "$PROP" ] && grep -q "connection\\." "$PROP" 2>/dev/null; then\n'
        '      if [ -z "$DB_USER" ]; then\n'
        '        DB_USER=$(grep -E "^[[:space:]]*connection\\.username[[:space:]]*=" "$PROP" | tail -n 1 | cut -d= -f2- | tr -d "\\r" | sed "s/^[[:space:]]*//;s/[[:space:]]*$//")\n'
        '      fi\n'
        '      if [ -z "$DB_PW" ]; then\n'
        '        DB_PW=$(grep -E "^[[:space:]]*connection\\.password[[:space:]]*=" "$PROP" | tail -n 1 | cut -d= -f2- | tr -d "\\r" | sed "s/^[[:space:]]*//;s/[[:space:]]*$//")\n'
        '      fi\n'
        '      CONN_URL=$(grep -E "^[[:space:]]*connection\\.url[[:space:]]*=" "$PROP" | tail -n 1 | cut -d= -f2- | tr -d "\\r" | sed "s/^[[:space:]]*//;s/[[:space:]]*$//")\n'
        '      if [ -n "$CONN_URL" ]; then\n'
        "        URL_UNESC=$(printf '%s' \"$CONN_URL\" | sed 's/\\\\:/:/g')\n"
        "        URL_CLEAN=$(printf '%s' \"$URL_UNESC\" | sed 's#^jdbc:mysql://##;s#^jdbc:mariadb://##')\n"
        '        HOSTPORT=$(printf "%s" "$URL_CLEAN" | cut -d/ -f1)\n'
        '        if [ -n "$HOSTPORT" ]; then\n'
        '          DB_HOST=$(printf "%s" "$HOSTPORT" | cut -d: -f1)\n'
        '          P_MAYBE=$(printf "%s" "$HOSTPORT" | awk -F: "{if (NF>1) print \\$2}")\n'
        '          if [ -n "$P_MAYBE" ]; then DB_PORT="$P_MAYBE"; fi\n'
        '        fi\n'
        '      fi\n'
        '      break\n'
        '    fi\n'
        '  done\n'
        'fi\n'
        'if [ -n "$DB_PW" ]; then export MYSQL_PWD="$DB_PW"; fi\n'
        'MYSQL_CONN_ARGS=""\n'
        'build_conn_args() {\n'
        '  set --\n'
        '  if [ -n "$DB_HOST" ] && [ "$DB_HOST" != "localhost" ] && [ "$DB_HOST" != "127.0.0.1" ]; then set -- "$@" -h "$DB_HOST"; fi\n'
        '  if [ -n "$DB_PORT" ] && [ "$DB_PORT" != "3306" ]; then set -- "$@" -P "$DB_PORT"; fi\n'
        '  if [ -n "$DB_USER" ]; then set -- "$@" -u "$DB_USER"; fi\n'
        '}\n'
    )


def _build_bare_metal_ping_script(db_name: str, *, explicit_user: str = "", explicit_pw: str = "") -> str:
    safe_db = validate_db_name(db_name)
    prelude = _build_bahmni_bare_metal_cred_prelude(safe_db, explicit_user=explicit_user, explicit_pw=explicit_pw)
    return (
        prelude
        + 'DUMP_BIN=$(command -v mysqldump || command -v mariadb-dump || true)\n'
        + 'CLI_BIN=$(command -v mysql || command -v mariadb || true)\n'
        + 'if [ -z "$DUMP_BIN" ] || [ -z "$CLI_BIN" ]; then echo "mysqldump/mysql not found on server" >&2; exit 12; fi\n'
        + 'set -- -N -B\n'
        + 'if [ -n "$DB_HOST" ] && [ "$DB_HOST" != "localhost" ] && [ "$DB_HOST" != "127.0.0.1" ]; then set -- "$@" -h "$DB_HOST"; fi\n'
        + 'if [ -n "$DB_PORT" ] && [ "$DB_PORT" != "3306" ]; then set -- "$@" -P "$DB_PORT"; fi\n'
        + 'if [ -n "$DB_USER" ]; then set -- "$@" -u "$DB_USER"; fi\n'
        + f'"$CLI_BIN" "$@" -e "SELECT COUNT(*) FROM information_schema.tables WHERE table_schema = \'{safe_db}\';"\n'
    )


def _build_bare_metal_dump_script(db_name: str, *, explicit_user: str = "", explicit_pw: str = "") -> str:
    safe_db = validate_db_name(db_name)
    prelude = _build_bahmni_bare_metal_cred_prelude(safe_db, explicit_user=explicit_user, explicit_pw=explicit_pw)
    return (
        prelude
        + 'DUMP_BIN=$(command -v mysqldump || command -v mariadb-dump || true)\n'
        + 'if [ -z "$DUMP_BIN" ]; then echo "Neither mysqldump nor mariadb-dump found on server" >&2; exit 12; fi\n'
        + 'set -- --single-transaction --quick --routines --triggers --hex-blob --add-drop-table --default-character-set=utf8mb4\n'
        + 'if [ -n "$DB_HOST" ] && [ "$DB_HOST" != "localhost" ] && [ "$DB_HOST" != "127.0.0.1" ]; then set -- "$@" -h "$DB_HOST"; fi\n'
        + 'if [ -n "$DB_PORT" ] && [ "$DB_PORT" != "3306" ]; then set -- "$@" -P "$DB_PORT"; fi\n'
        + 'if [ -n "$DB_USER" ]; then set -- "$@" -u "$DB_USER"; fi\n'
        + 'PRIO=""\n'
        + 'if command -v ionice >/dev/null 2>&1; then PRIO="ionice -c 3"; fi\n'
        + 'if command -v nice >/dev/null 2>&1; then PRIO="$PRIO nice -n 19"; fi\n'
        + 'exec $PRIO "$DUMP_BIN" "$@" "$DB_NAME"\n'
    )


def _build_bare_metal_restore_script(db_name: str, *, explicit_user: str = "", explicit_pw: str = "") -> str:
    safe_db = validate_db_name(db_name)
    prelude = _build_bahmni_bare_metal_cred_prelude(safe_db, explicit_user=explicit_user, explicit_pw=explicit_pw)
    return (
        prelude
        + 'CLI_BIN=$(command -v mysql || command -v mariadb || true)\n'
        + 'if [ -z "$CLI_BIN" ]; then echo "Neither mysql nor mariadb client found on server" >&2; exit 12; fi\n'
        + 'set -- --default-character-set=utf8mb4\n'
        + 'if [ -n "$DB_HOST" ] && [ "$DB_HOST" != "localhost" ] && [ "$DB_HOST" != "127.0.0.1" ]; then set -- "$@" -h "$DB_HOST"; fi\n'
        + 'if [ -n "$DB_PORT" ] && [ "$DB_PORT" != "3306" ]; then set -- "$@" -P "$DB_PORT"; fi\n'
        + 'if [ -n "$DB_USER" ]; then set -- "$@" -u "$DB_USER"; fi\n'
        + 'exec "$CLI_BIN" "$@" "$DB_NAME"\n'
    )


def detect_openmrs_environment(
    *,
    emr_system: str = "openmrs3",
    deployment_type: str = "auto",
    target_mode: str = "local",
    use_vault_ssh: bool = False,
    container_name: str = "",
    output_dir: str = DEFAULT_BACKUP_DIR,
    ssh_host: str = "",
    ssh_port: int = 22,
    ssh_username: str = "",
    ssh_password: str = "",
    ssh_use_sudo: bool = False,
) -> Dict[str, Any]:
    """Auto-detect OpenMRS 3 or Bahmni DB deployment (Docker or CentOS bare-metal) and backup folder."""
    emr = normalize_emr_system(emr_system)
    dep = normalize_deployment_type(deployment_type, emr)
    mode = normalize_target_mode(target_mode)
    backup_dir = resolve_backup_directory(output_dir)
    disk_info = _inspect_disk_info(backup_dir)

    ps_fmt = '{{.Names}}\t{{.Image}}\t{{.Status}}\t{{.Label "com.docker.compose.project"}}\t{{.Label "com.docker.compose.service"}}\t{{.Label "com.docker.compose.project.working_dir"}}'

    docker_available = False
    docker_error = ""
    containers: List[Dict[str, Any]] = []
    probe_info: Dict[str, str] = {}
    bare_metal_info: Dict[str, str] = {}

    eff_host, eff_port, eff_user, eff_pw = (
        resolve_ssh_credentials(
            emr_system=emr,
            use_vault_ssh=use_vault_ssh,
            ssh_host=ssh_host,
            ssh_port=ssh_port,
            ssh_username=ssh_username,
            ssh_password=ssh_password,
        )
        if mode == "ssh"
        else ("", 22, "", "")
    )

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

        db_container, stack = _select_openmrs_db_container(containers, preferred_name=container_name, emr_system=emr)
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

        if emr == "bahmni" or dep == "bare_metal":
            try:
                p_bm = subprocess.run(
                    ["sh", "-c", _bare_metal_probe_shell_snippet()],
                    capture_output=True,
                    text=True,
                    timeout=8,
                )
                if p_bm.returncode == 0:
                    bare_metal_info = _parse_probe_kv(p_bm.stdout)
            except Exception:
                pass
        env_dirs = find_local_openmrs_project_dirs()
    else:
        env_dirs = []
        client = None
        try:
            client = _open_ssh_client(eff_host, eff_port, eff_user, eff_pw)
            if dep != "bare_metal":
                rc, out, err = _ssh_exec_capture(
                    client,
                    f"docker ps -a --format {shlex.quote(ps_fmt)}",
                    use_sudo=ssh_use_sudo,
                    sudo_password=eff_pw,
                )
                if rc == 0:
                    docker_available = True
                    containers = _parse_docker_ps_lines(out)
                else:
                    docker_error = (err or out or "Failed to query Docker over SSH.").strip()

            db_container, stack = _select_openmrs_db_container(containers, preferred_name=container_name, emr_system=emr)
            if docker_available and db_container and db_container.get("running"):
                rc_p, out_p, _ = _ssh_exec_capture(
                    client,
                    f"docker exec {shlex.quote(db_container['name'])} sh -c {shlex.quote(_container_probe_shell_snippet())}",
                    use_sudo=ssh_use_sudo,
                    sudo_password=eff_pw,
                )
                if rc_p == 0:
                    probe_info = _parse_probe_kv(out_p)

            if emr == "bahmni" or dep == "bare_metal":
                rc_bm, out_bm, _ = _ssh_exec_capture(
                    client,
                    f"sh -c {shlex.quote(_bare_metal_probe_shell_snippet())}",
                    use_sudo=ssh_use_sudo,
                    sudo_password=eff_pw,
                )
                if rc_bm == 0:
                    bare_metal_info = _parse_probe_kv(out_bm)
        except Exception as exc:
            docker_error = str(exc)
            db_container, stack = None, []
        finally:
            if client is not None:
                try:
                    client.close()
                except Exception:
                    pass

    # Determine resolved deployment strategy
    bare_metal_ready = bool(bare_metal_info.get("DUMP_BIN") and bare_metal_info.get("MYSQL_BIN"))
    if dep == "bare_metal":
        effective_deployment = "bare_metal"
    elif dep == "docker":
        effective_deployment = "docker"
    elif emr == "bahmni":
        if db_container and db_container.get("running") and "openmrs-production" not in db_container["name"].lower():
            effective_deployment = "docker"
        elif bare_metal_ready:
            effective_deployment = "bare_metal"
        else:
            effective_deployment = "bare_metal" if not docker_available else "docker"
    else:
        effective_deployment = "docker"

    existing_backups = list_backup_files(str(backup_dir))["files"] if backup_dir else []
    return {
        "emr_system": emr,
        "deployment_type": dep,
        "effective_deployment": effective_deployment,
        "target_mode": mode,
        "docker_available": docker_available,
        "docker_error": docker_error,
        "bare_metal_ready": bare_metal_ready,
        "bare_metal_properties_file": bare_metal_info.get("PROP_FOUND") or "",
        "db_container": db_container,
        "stack_containers": stack,
        "all_db_candidates": [
            c
            for c in containers
            if any(k in c["image"].lower() for k in ("mariadb", "mysql", "percona"))
            or c["service"].lower() in ("db", "openmrsdb")
        ],
        "detected_db_name": probe_info.get("DB_NAME") or "openmrs",
        "detected_db_user": probe_info.get("DB_USER") or "openmrs",
        "has_container_password": probe_info.get("HAS_PW") == "1",
        "dump_tool": probe_info.get("DUMP_BIN") or bare_metal_info.get("DUMP_BIN") or "",
        "gzip_available": True,
        "project_dir": (db_container or {}).get("working_dir") or (env_dirs[0] if env_dirs else ""),
        "env_dirs_found": env_dirs,
        "backup_directory": disk_info,
        "existing_backup_count": len(existing_backups),
        "latest_backup": existing_backups[0] if existing_backups else None,
        "bahmni_ssh_vault": get_bahmni_ssh_vault_summary(),
        "host_info": get_host_platform_info(),
    }


def _resolve_optional_credentials(
    *,
    mode: str,
    project_dir: str,
    db_user: str,
    db_password: str,
) -> Tuple[str, str]:
    clean_u = str(db_user or "").strip()
    clean_p = str(db_password or "")
    if clean_u or clean_p:
        return clean_u, clean_p
    if mode == "local" and project_dir:
        try:
            env_path = _to_fs_path(Path(project_dir)) / ".env"
            if not env_path.is_file():
                env_path = Path(project_dir) / ".env"
        except OSError:
            env_path = Path(project_dir) / ".env"
        env_map = parse_env_file(env_path)
        if env_map.get("OMRS_DB_PASSWORD"):
            return env_map.get("OMRS_DB_USER", "openmrs"), env_map["OMRS_DB_PASSWORD"]
    return "", ""


def _build_db_ping_script(db_name: str) -> str:
    safe_db = validate_db_name(db_name)
    return (
        'set -e; '
        'DUMP_BIN=$(command -v mariadb-dump || command -v mysqldump); '
        'CLI_BIN=$(command -v mariadb || command -v mysql); '
        'if [ -z "$DUMP_BIN" ]; then echo "Neither mariadb-dump nor mysqldump found in container" >&2; exit 12; fi; '
        'U="${IMNID_EXPLICIT_USER:-${OPENMRS_DB_USERNAME:-${MYSQL_USER:-${MARIADB_USER:-root}}}}"; '
        'P="${IMNID_EXPLICIT_PWD:-${OPENMRS_DB_PASSWORD:-${MYSQL_PASSWORD:-${MARIADB_PASSWORD:-${MYSQL_ROOT_PASSWORD:-${MARIADB_ROOT_PASSWORD:-}}}}}}"; '
        'MYSQL_PWD="$P" "$CLI_BIN" -N -B -u "$U" '
        f"-e \"SELECT COUNT(*) FROM information_schema.tables WHERE table_schema = '{safe_db}';\""
    )


def _build_dump_script(db_name: str, *, include_events: bool = True) -> str:
    safe_db = validate_db_name(db_name)
    events_flag = "--events " if include_events else ""
    return (
        'set -e; '
        'DUMP_BIN=$(command -v mariadb-dump || command -v mysqldump); '
        'if [ -z "$DUMP_BIN" ]; then echo "Neither mariadb-dump nor mysqldump found in container" >&2; exit 12; fi; '
        'U="${IMNID_EXPLICIT_USER:-${OPENMRS_DB_USERNAME:-${MYSQL_USER:-${MARIADB_USER:-root}}}}"; '
        'P="${IMNID_EXPLICIT_PWD:-${OPENMRS_DB_PASSWORD:-${MYSQL_PASSWORD:-${MARIADB_PASSWORD:-${MYSQL_ROOT_PASSWORD:-${MARIADB_ROOT_PASSWORD:-}}}}}}"; '
        'if [ -z "$P" ]; then echo "Database password not available in container environment or backup settings" >&2; exit 13; fi; '
        'exec env MYSQL_PWD="$P" "$DUMP_BIN" '
        '-u "$U" '
        '--single-transaction '
        '--quick '
        '--routines '
        '--triggers '
        f'{events_flag}'
        '--hex-blob '
        '--add-drop-table '
        '--default-character-set=utf8mb4 '
        f'{shlex.quote(safe_db)}'
    )


def _build_container_restore_script(db_name: str) -> str:
    safe_db = validate_db_name(db_name)
    return (
        'set -e; '
        'CLI_BIN=$(command -v mariadb || command -v mysql); '
        'if [ -z "$CLI_BIN" ]; then echo "Neither mariadb nor mysql client found in container" >&2; exit 12; fi; '
        'U="${IMNID_EXPLICIT_USER:-${OPENMRS_DB_USERNAME:-${MYSQL_USER:-${MARIADB_USER:-root}}}}"; '
        'P="${IMNID_EXPLICIT_PWD:-${OPENMRS_DB_PASSWORD:-${MYSQL_PASSWORD:-${MARIADB_PASSWORD:-${MYSQL_ROOT_PASSWORD:-${MARIADB_ROOT_PASSWORD:-}}}}}}"; '
        'if [ -z "$P" ]; then echo "Database password not available in container environment or restore settings" >&2; exit 13; fi; '
        'exec env MYSQL_PWD="$P" "$CLI_BIN" --default-character-set=utf8mb4 -u "$U" '
        f'{shlex.quote(safe_db)}'
    )


def test_openmrs_backup_connection(
    *,
    emr_system: str = "openmrs3",
    deployment_type: str = "auto",
    target_mode: str = "local",
    use_vault_ssh: bool = False,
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
    """Verify Docker or bare-metal access, dump binary, and live DB connectivity without writing a dump."""
    emr = normalize_emr_system(emr_system)
    dep = normalize_deployment_type(deployment_type, emr)
    mode = normalize_target_mode(target_mode)
    eff_host, eff_port, eff_user, eff_pw = (
        resolve_ssh_credentials(
            emr_system=emr,
            use_vault_ssh=use_vault_ssh,
            ssh_host=ssh_host,
            ssh_port=ssh_port,
            ssh_username=ssh_username,
            ssh_password=ssh_password,
        )
        if mode == "ssh"
        else ("", 22, "", "")
    )

    env = detect_openmrs_environment(
        emr_system=emr,
        deployment_type=dep,
        target_mode=mode,
        use_vault_ssh=use_vault_ssh,
        container_name=container_name,
        ssh_host=eff_host,
        ssh_port=eff_port,
        ssh_username=eff_user,
        ssh_password=eff_pw,
        ssh_use_sudo=ssh_use_sudo,
    )
    eff_dep = env["effective_deployment"]
    target_db = validate_db_name(db_name or env.get("detected_db_name") or "openmrs")

    # Path A: Native / Bare-Metal MySQL (Bahmni 0.93 CentOS 7 or local host MySQL)
    if eff_dep == "bare_metal":
        ping_script = _build_bare_metal_ping_script(target_db, explicit_user=db_user, explicit_pw=db_password)
        if mode == "local":
            proc = subprocess.run(["sh", "-c", ping_script], capture_output=True, text=True, timeout=15)
            if proc.returncode != 0:
                return {
                    "ok": False,
                    "detail": (proc.stderr or proc.stdout or "Local Bahmni/MySQL connection test failed.").strip(),
                    "environment": env,
                }
            table_count = proc.stdout.strip().splitlines()[-1] if proc.stdout.strip() else "?"
            return {
                "ok": True,
                "detail": f"Connected to local host MySQL/MariaDB database '{target_db}' ({table_count} tables verified, mysqldump ready).",
                "deployment": "bare_metal",
                "db_name": target_db,
                "table_count": table_count,
                "environment": env,
            }

        client = None
        try:
            client = _open_ssh_client(eff_host, eff_port, eff_user, eff_pw)
            rc, out, err = _ssh_exec_capture(
                client,
                f"sh -c {shlex.quote(ping_script)}",
                use_sudo=ssh_use_sudo,
                sudo_password=eff_pw,
                timeout=20,
            )
            if rc != 0:
                return {
                    "ok": False,
                    "detail": (err or out or "Remote Bahmni bare-metal DB test failed.").strip(),
                    "environment": env,
                }
            table_count = out.strip().splitlines()[-1] if out.strip() else "?"
            return {
                "ok": True,
                "detail": f"SSH connected to Bahmni server {eff_host} -> MySQL database '{target_db}' ({table_count} tables verified).",
                "deployment": "bare_metal",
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

    # Path B: Docker MariaDB/MySQL (OpenMRS 3 or Bahmni Docker)
    if not env["docker_available"]:
        return {"ok": False, "detail": env["docker_error"] or "Docker is not reachable.", "environment": env}

    chosen = env.get("db_container")
    if not chosen:
        return {
            "ok": False,
            "detail": f"No {'Bahmni' if emr == 'bahmni' else 'OpenMRS 3'} MariaDB/MySQL container found. Specify the container name or switch to Bare-Metal mode.",
            "environment": env,
        }
    if not chosen.get("running"):
        return {
            "ok": False,
            "detail": f"Container '{chosen['name']}' is not running ({chosen['status']}).",
            "environment": env,
        }

    target_container = validate_container_name(chosen["name"])
    resolved_user, resolved_pw = _resolve_optional_credentials(
        mode=mode,
        project_dir=project_dir or env.get("project_dir") or "",
        db_user=db_user,
        db_password=db_password,
    )
    check_script = _build_db_ping_script(target_db)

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
            "deployment": "docker",
            "container_name": target_container,
            "db_name": target_db,
            "table_count": table_count,
            "environment": env,
        }

    client = None
    try:
        client = _open_ssh_client(eff_host, eff_port, eff_user, eff_pw)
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
            sudo_password=eff_pw,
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
            "detail": f"SSH connected to {eff_host} -> '{target_container}' database '{target_db}' ({table_count} tables verified).",
            "deployment": "docker",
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


def _verify_backup_file(path: Path, file_format: Optional[str] = None) -> Tuple[bool, str]:
    if not path.is_file():
        return False, f"Backup file not found: {path.name}"
    fmt = file_format or ("sql.gz" if path.name.lower().endswith(".sql.gz") else "sql")
    size = path.stat().st_size
    if size < 128:
        return False, f"Backup file is suspiciously small ({size} bytes)."

    try:
        if fmt == "sql.gz":
            with gzip.open(path, "rb") as gz:
                head = gz.read(4096)
        else:
            with open(path, "rb") as fh:
                head = fh.read(4096)
    except Exception as exc:
        return False, f"Backup archive verification failed: {exc}"

    head_text = head.decode("utf-8", errors="ignore")
    markers = ("MariaDB dump", "MySQL dump", "CREATE TABLE", "SET @OLD_", "DROP TABLE", "INSERT INTO", "LOCK TABLES")
    if not any(m in head_text for m in markers):
        return False, "File does not appear to be a valid MariaDB/MySQL SQL dump."
    return True, f"Verified valid {fmt.upper()} dump ({format_bytes(size)})."


def _match_owner_to_dir(file_path: Path, parent_dir: Path) -> None:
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
    keep = int(retention_count or 0)
    output_fs = _to_fs_path(output_dir)
    if keep <= 0 or not output_fs.is_dir():
        return []

    prefix = sanitize_filename_prefix(filename_prefix)
    pattern = re.compile(rf"^{re.escape(prefix)}-\d{{8}}-\d{{6}}\.sql(\.gz)?$", re.IGNORECASE)
    matching: List[Path] = []
    for entry in output_fs.iterdir():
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
    target = resolve_backup_directory(output_dir)
    target_fs = _to_fs_path(target)
    disk = _inspect_disk_info(target)
    files: List[Dict[str, Any]] = []
    if target_fs.is_dir():
        try:
            for entry in target_fs.iterdir():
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
                        "path": str(_fs_to_logical(entry)),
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
    clean_name = str(filename or "").strip()
    if (
        not clean_name
        or "/" in clean_name
        or "\\" in clean_name
        or ".." in clean_name
        or not _BACKUP_FILE_RE.match(clean_name)
    ):
        raise ValueError("Invalid backup filename.")

    base_dir = _to_fs_path(resolve_backup_directory(output_dir)).resolve()
    candidate = (base_dir / clean_name).resolve()
    if candidate.parent != base_dir:
        raise ValueError("Invalid backup path.")
    if not candidate.is_file():
        raise FileNotFoundError(f"Backup file not found: {clean_name}")
    return candidate


def delete_backup_file(output_dir: str, filename: str) -> Dict[str, Any]:
    try:
        path = resolve_safe_backup_file(output_dir, filename)
    except FileNotFoundError:
        return {"deleted": True, "already_missing": True, "filename": str(filename), "freed_bytes": 0, "freed_human": "0 B"}
    size = path.stat().st_size
    path.unlink(missing_ok=True)
    return {"deleted": True, "filename": path.name, "freed_bytes": size, "freed_human": format_bytes(size)}


def _execute_backup_to_path(
    *,
    ctx: JobContext,
    emr_system: str,
    deployment_type: str,
    target_mode: str,
    use_vault_ssh: bool,
    container_name: str,
    project_dir: str,
    db_name: str,
    db_user: str,
    db_password: str,
    ssh_host: str,
    ssh_port: int,
    ssh_username: str,
    ssh_password: str,
    ssh_use_sudo: bool,
    dest_dir: Path,
    filename_prefix: str,
    file_format: str,
) -> Dict[str, Any]:
    """Core atomic dump helper shared by normal backups and pre-restore safety snapshots."""
    emr = normalize_emr_system(emr_system)
    dep = normalize_deployment_type(deployment_type, emr)
    mode = normalize_target_mode(target_mode)
    fmt = normalize_file_format(file_format)
    prefix = sanitize_filename_prefix(filename_prefix, emr_system=emr)

    eff_host, eff_port, eff_user, eff_pw = (
        resolve_ssh_credentials(
            emr_system=emr,
            use_vault_ssh=use_vault_ssh,
            ssh_host=ssh_host,
            ssh_port=ssh_port,
            ssh_username=ssh_username,
            ssh_password=ssh_password,
        )
        if mode == "ssh"
        else ("", 22, "", "")
    )

    dest_logical = Path(dest_dir)
    dest_fs = _to_fs_path(dest_logical)
    dest_fs.mkdir(parents=True, exist_ok=True)
    _assert_dir_writable(dest_fs, display_dir=dest_logical)

    target_container = str(container_name or "").strip()
    detected_project_dir = str(project_dir or "").strip()
    target_db = str(db_name or "").strip()
    eff_dep = dep
    if eff_dep == "auto" and target_container:
        eff_dep = "docker"

    if eff_dep == "auto" or (eff_dep == "docker" and not target_container):
        env = detect_openmrs_environment(
            emr_system=emr,
            deployment_type=dep,
            target_mode=mode,
            use_vault_ssh=use_vault_ssh,
            container_name=target_container,
            output_dir=str(dest_logical),
            ssh_host=eff_host,
            ssh_port=eff_port,
            ssh_username=eff_user,
            ssh_password=eff_pw,
            ssh_use_sudo=ssh_use_sudo,
        )
        eff_dep = env["effective_deployment"]
        if eff_dep == "docker":
            if not env["docker_available"]:
                raise RuntimeError(env["docker_error"] or "Docker daemon is not reachable.")
            chosen = env.get("db_container")
            if not chosen:
                raise RuntimeError(
                    f"Could not auto-detect a {'Bahmni' if emr == 'bahmni' else 'OpenMRS 3'} MariaDB/MySQL container."
                )
            if not chosen.get("running"):
                raise RuntimeError(f"Detected container '{chosen['name']}' is not running ({chosen['status']}).")
            target_container = chosen["name"]
            if not detected_project_dir:
                detected_project_dir = env.get("project_dir") or ""
            if not target_db:
                target_db = env.get("detected_db_name") or "openmrs"
            ctx.log(f"Auto-detected {emr.upper()} DB container: {target_container} ({chosen['image']})")
        else:
            if env.get("bare_metal_properties_file"):
                ctx.log(f"Auto-detected Bahmni bare-metal properties: {env['bare_metal_properties_file']}")
            else:
                ctx.log("Using host native MySQL/MariaDB (bare-metal mode).")

    target_db = validate_db_name(target_db or "openmrs")
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    ext = ".sql.gz" if fmt == "sql.gz" else ".sql"
    filename = f"{prefix}-{stamp}{ext}"
    final_path = dest_fs / filename
    part_path = dest_fs / f".{filename}.part"

    try:
        if eff_dep == "bare_metal":
            dump_script = _build_bare_metal_dump_script(target_db, explicit_user=db_user, explicit_pw=db_password)
            ctx.log(f"Streaming native MySQL/MariaDB dump ({target_db}) -> {final_path}")
            if mode == "local":
                raw_bytes = _stream_local_shell_dump(ctx=ctx, shell_script=dump_script, part_path=part_path, file_format=fmt)
            else:
                raw_bytes = _stream_ssh_command_dump(
                    ctx=ctx,
                    remote_command=f"sh -c {shlex.quote(dump_script)}",
                    ssh_host=eff_host,
                    ssh_port=eff_port,
                    ssh_username=eff_user,
                    ssh_password=eff_pw,
                    ssh_use_sudo=ssh_use_sudo,
                    part_path=part_path,
                    file_format=fmt,
                )
            source_label = "host-mysql"
        else:
            target_container = validate_container_name(target_container)
            resolved_user, resolved_pw = _resolve_optional_credentials(
                mode=mode,
                project_dir=detected_project_dir,
                db_user=db_user,
                db_password=db_password,
            )
            if resolved_pw:
                ctx.log(f"Database credentials resolved (user={resolved_user or 'auto'}, source=override/.env).")
            else:
                ctx.log("Using MariaDB/MySQL credentials directly from running container environment.")

            dump_script = _build_dump_script(target_db, include_events=(emr != "bahmni"))
            ctx.log(f"Running consistent dump (`--single-transaction --routines --triggers`) -> {final_path}")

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
                env_flags = []
                if resolved_pw:
                    env_flags.append(f"-e IMNID_EXPLICIT_PWD={shlex.quote(resolved_pw)}")
                if resolved_user:
                    env_flags.append(f"-e IMNID_EXPLICIT_USER={shlex.quote(resolved_user)}")
                env_part = (" " + " ".join(env_flags)) if env_flags else ""
                docker_cmd = f"docker exec{env_part} {shlex.quote(target_container)} sh -c {shlex.quote(dump_script)}"
                raw_bytes = _stream_ssh_command_dump(
                    ctx=ctx,
                    remote_command=docker_cmd,
                    ssh_host=eff_host,
                    ssh_port=eff_port,
                    ssh_username=eff_user,
                    ssh_password=eff_pw,
                    ssh_use_sudo=ssh_use_sudo,
                    part_path=part_path,
                    file_format=fmt,
                )
            source_label = target_container

        if ctx.is_canceled():
            if part_path.exists():
                part_path.unlink(missing_ok=True)
            return {"canceled": True}

        ok, verify_msg = _verify_backup_file(part_path, fmt)
        if not ok:
            raise RuntimeError(verify_msg)
        ctx.log(verify_msg)

        os.replace(str(part_path), str(final_path))
        try:
            os.chmod(str(final_path), 0o644)
        except OSError:
            pass
        _match_owner_to_dir(final_path, dest_fs)
        final_size = final_path.stat().st_size
        return {
            "canceled": False,
            "filename": filename,
            "path": str(dest_logical / filename),
            "output_dir": str(dest_logical),
            "file_format": fmt,
            "size_bytes": final_size,
            "size_human": format_bytes(final_size),
            "raw_sql_bytes": raw_bytes,
            "emr_system": emr,
            "deployment": eff_dep,
            "container_name": source_label,
            "db_name": target_db,
        }
    except Exception:
        if part_path.exists():
            try:
                part_path.unlink()
            except OSError:
                pass
        raise


def run_openmrs_backup_worker(
    ctx: JobContext,
    *,
    emr_system: str = "openmrs3",
    deployment_type: str = "auto",
    target_mode: str = "local",
    use_vault_ssh: bool = False,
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
    """Job engine worker that executes an OpenMRS 3 or Bahmni database dump to disk."""
    emr = normalize_emr_system(emr_system)
    emr_label = "Bahmni" if emr == "bahmni" else "OpenMRS 3"
    mode = normalize_target_mode(target_mode)
    fmt = normalize_file_format(file_format)
    prefix = sanitize_filename_prefix(filename_prefix, emr_system=emr)
    started_ts = time.time()

    try:
        dest_dir = resolve_backup_directory(output_dir)
        ctx.log("=" * 65)
        ctx.log(f"Starting {emr_label} Database Backup ({mode.upper()}, deployment={deployment_type}, format=.{fmt})")
        ctx.log(f" • Output Directory: {dest_dir}")
        ctx.log(f" • Retention Policy: {'Keep last ' + str(retention_count) + ' backups' if int(retention_count or 0) > 0 else 'Keep all backups'}")
        if mode == "ssh":
            eff_h, eff_p, eff_u, _ = resolve_ssh_credentials(
                emr_system=emr,
                use_vault_ssh=use_vault_ssh,
                ssh_host=ssh_host,
                ssh_port=ssh_port,
                ssh_username=ssh_username,
                ssh_password=ssh_password,
            )
            ctx.log(f" • Remote Server: {eff_u}@{eff_h}:{eff_p} (sudo={'yes' if ssh_use_sudo else 'no'})")
        ctx.log("=" * 65)
        ctx.update_progress(8, 100, f"Detecting {emr_label} database target...", log_update=False)

        result = _execute_backup_to_path(
            ctx=ctx,
            emr_system=emr,
            deployment_type=deployment_type,
            target_mode=mode,
            use_vault_ssh=use_vault_ssh,
            container_name=container_name,
            project_dir=project_dir,
            db_name=db_name,
            db_user=db_user,
            db_password=db_password,
            ssh_host=ssh_host,
            ssh_port=ssh_port,
            ssh_username=ssh_username,
            ssh_password=ssh_password,
            ssh_use_sudo=ssh_use_sudo,
            dest_dir=dest_dir,
            filename_prefix=prefix,
            file_format=fmt,
        )

        if result.get("canceled"):
            ctx.status = "canceled"
            ctx.message = f"{emr_label} database backup canceled by user."
            _notify_schedule(schedule_id, ctx.job_id, "canceled", None, 0)
            return

        pruned: List[str] = []
        if int(retention_count or 0) > 0:
            ctx.update_progress(94, 100, f"Applying retention policy (keep last {retention_count})...", log_update=False)
            pruned = prune_old_backups(dest_dir, prefix, int(retention_count))
            if pruned:
                ctx.log(f"Retention pruned {len(pruned)} older backup(s): {', '.join(pruned)}")
            else:
                ctx.log(f"Retention check complete (0 older files exceeded limit of {retention_count}).")

        elapsed = round(time.time() - started_ts, 2)
        final_size = int(result["size_bytes"])
        raw_bytes = int(result.get("raw_sql_bytes") or 0)
        ratio_note = ""
        if fmt == "sql.gz" and raw_bytes > 0:
            saved_pct = max(0.0, (1.0 - (final_size / float(raw_bytes))) * 100.0)
            ratio_note = f" (compressed {saved_pct:.0f}% from {format_bytes(raw_bytes)} raw SQL)"

        result["pruned_files"] = pruned
        result["duration_seconds"] = elapsed
        ctx.meta["backup_result"] = result
        ctx.artifacts["backup_file"] = result["filename"]
        ctx.artifacts["backup_dir"] = result["output_dir"]
        ctx.set_result_file(result["path"])

        summary_msg = f"{emr_label} backup complete: {result['filename']} ({result['size_human']}) in {elapsed}s"
        ctx.log("=" * 65)
        ctx.log(f"{summary_msg}{ratio_note}")
        ctx.log(f"Saved at: {result['path']}")
        ctx.log("=" * 65)

        ctx.update_progress(
            progress=100,
            total=1,
            success_count=1,
            fail_count=0,
            message=summary_msg,
        )
        ctx.status = "completed"
        _notify_schedule(schedule_id, ctx.job_id, "completed", result["path"], final_size)

    except Exception as exc:
        err_msg = f"{emr_label} database backup failed: {exc}"
        ctx.add_error(err_msg)
        with ctx._lock:
            ctx.status = "failed"
            ctx.message = err_msg
        _notify_schedule(schedule_id, ctx.job_id, "failed", None, 0)


def run_emr_restore_worker(
    ctx: JobContext,
    *,
    emr_system: str = "openmrs3",
    deployment_type: str = "auto",
    target_mode: str = "local",
    use_vault_ssh: bool = False,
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
    backup_file_path: str = "",
    create_safety_backup: bool = True,
    safety_backup_dir: str = DEFAULT_BACKUP_DIR,
    restart_emr_service: bool = True,
) -> None:
    """Safely restore an `.sql` or `.sql.gz` dump into OpenMRS 3 or Bahmni (Local or SSH)."""
    emr = normalize_emr_system(emr_system)
    emr_label = "Bahmni" if emr == "bahmni" else "OpenMRS 3"
    dep = normalize_deployment_type(deployment_type, emr)
    mode = normalize_target_mode(target_mode)
    started_ts = time.time()

    src_path = Path(str(backup_file_path or "").strip())
    src_display = str(_fs_to_logical(src_path))
    stopped_container: Optional[str] = None
    stopped_bare_metal_service: bool = False
    ssh_client = None

    try:
        ctx.log("=" * 65)
        ctx.log(f"Starting {emr_label} Database RESTORE ({mode.upper()}, deployment={dep})")
        ctx.log(f" • Source Backup File: {src_display}")
        ctx.log(f" • Pre-Restore Safety Backup: {'ENABLED' if create_safety_backup else 'Disabled'}")
        ctx.log(f" • Pause & Restart App Service: {'ENABLED' if restart_emr_service else 'Disabled'}")
        ctx.log("=" * 65)

        ctx.update_progress(6, 100, "Validating backup file integrity...", log_update=False)
        fmt = "sql.gz" if src_path.name.lower().endswith(".sql.gz") else "sql"
        ok, verify_msg = _verify_backup_file(src_path, fmt)
        if not ok:
            raise ValueError(f"Source backup validation failed: {verify_msg}")
        ctx.log(verify_msg)

        eff_host, eff_port, eff_user, eff_pw = (
            resolve_ssh_credentials(
                emr_system=emr,
                use_vault_ssh=use_vault_ssh,
                ssh_host=ssh_host,
                ssh_port=ssh_port,
                ssh_username=ssh_username,
                ssh_password=ssh_password,
            )
            if mode == "ssh"
            else ("", 22, "", "")
        )

        ctx.update_progress(12, 100, f"Verifying live {emr_label} database target...", log_update=False)
        env = detect_openmrs_environment(
            emr_system=emr,
            deployment_type=dep,
            target_mode=mode,
            use_vault_ssh=use_vault_ssh,
            container_name=container_name,
            output_dir=safety_backup_dir or DEFAULT_BACKUP_DIR,
            ssh_host=eff_host,
            ssh_port=eff_port,
            ssh_username=eff_user,
            ssh_password=eff_pw,
            ssh_use_sudo=ssh_use_sudo,
        )
        eff_dep = env["effective_deployment"]
        target_db = validate_db_name(db_name or env.get("detected_db_name") or "openmrs")
        target_container = str(container_name or "").strip()

        if eff_dep == "docker":
            if not env["docker_available"]:
                raise RuntimeError(env["docker_error"] or "Docker daemon is not reachable.")
            if not target_container:
                chosen = env.get("db_container")
                if not chosen or not chosen.get("running"):
                    raise RuntimeError(f"No running {emr_label} MariaDB/MySQL container detected.")
                target_container = chosen["name"]
            target_container = validate_container_name(target_container)
            ctx.log(f"Target DB container: {target_container} (database={target_db})")
        else:
            ctx.log(f"Target host MySQL/MariaDB database: {target_db} (bare-metal)")

        # Step 1: Pre-restore safety snapshot
        safety_result = None
        if create_safety_backup:
            ctx.update_progress(18, 100, "Creating automatic pre-restore safety backup...", log_update=False)
            safety_dir = resolve_backup_directory(safety_backup_dir or DEFAULT_BACKUP_DIR)
            safety_result = _execute_backup_to_path(
                ctx=ctx,
                emr_system=emr,
                deployment_type=eff_dep,
                target_mode=mode,
                use_vault_ssh=use_vault_ssh,
                container_name=target_container,
                project_dir=project_dir or env.get("project_dir") or "",
                db_name=target_db,
                db_user=db_user,
                db_password=db_password,
                ssh_host=eff_host,
                ssh_port=eff_port,
                ssh_username=eff_user,
                ssh_password=eff_pw,
                ssh_use_sudo=ssh_use_sudo,
                dest_dir=safety_dir,
                filename_prefix=f"pre-restore-{emr}",
                file_format="sql.gz",
            )
            if safety_result.get("canceled"):
                ctx.status = "canceled"
                ctx.message = "Database restore canceled before modifying the database."
                return
            ctx.log(f"Pre-restore safety snapshot saved: {safety_result['path']} ({safety_result['size_human']})")

        if ctx.is_canceled():
            ctx.status = "canceled"
            ctx.message = "Database restore canceled before modifying the database."
            return

        if mode == "ssh":
            ssh_client = _open_ssh_client(eff_host, eff_port, eff_user, eff_pw)

        # Step 2: Optionally stop EMR application backend to prevent lock/cache conflicts
        if restart_emr_service:
            ctx.update_progress(35, 100, f"Pausing {emr_label} application service during restore...", log_update=False)
            if eff_dep == "docker":
                app_ctr = _find_sibling_app_container(env.get("stack_containers") or [], target_container, emr)
                if app_ctr:
                    ctx.log(f"Stopping sibling application container '{app_ctr}' before restore...")
                    if mode == "local":
                        subprocess.run([shutil.which("docker") or "docker", "stop", app_ctr], capture_output=True, text=True, timeout=60)
                    else:
                        _ssh_exec_capture(ssh_client, f"docker stop {shlex.quote(app_ctr)}", use_sudo=ssh_use_sudo, sudo_password=eff_pw, timeout=60)
                    stopped_container = app_ctr
            else:
                ctx.log("Stopping Bahmni/OpenMRS service before restore...")
                stop_cmd = "sh -c 'if command -v systemctl >/dev/null 2>&1 && systemctl list-unit-files openmrs.service >/dev/null 2>&1; then systemctl stop openmrs || true; elif [ -x /etc/init.d/openmrs ]; then service openmrs stop || true; fi'"
                if mode == "local":
                    subprocess.run(["sh", "-c", stop_cmd], capture_output=True, text=True, timeout=60)
                else:
                    _ssh_exec_capture(ssh_client, stop_cmd, use_sudo=ssh_use_sudo, sudo_password=eff_pw, timeout=60)
                stopped_bare_metal_service = True

        # Step 3: Stream SQL dump into target DB
        ctx.update_progress(45, 100, f"Restoring {src_path.name} into '{target_db}'...", log_update=False)
        if eff_dep == "bare_metal":
            restore_script = _build_bare_metal_restore_script(target_db, explicit_user=db_user, explicit_pw=db_password)
            if mode == "local":
                _stream_local_restore(
                    ctx=ctx,
                    cmd=["sh", "-c", restore_script],
                    src_path=src_path,
                    file_format=fmt,
                )
            else:
                _stream_ssh_sftp_restore(
                    ctx=ctx,
                    client=ssh_client,
                    src_path=src_path,
                    file_format=fmt,
                    target_shell_cmd=f"sh -c {shlex.quote(restore_script)}",
                    use_sudo=ssh_use_sudo,
                    sudo_password=eff_pw,
                )
        else:
            resolved_user, resolved_pw = _resolve_optional_credentials(
                mode=mode,
                project_dir=project_dir or env.get("project_dir") or "",
                db_user=db_user,
                db_password=db_password,
            )
            restore_script = _build_container_restore_script(target_db)
            if mode == "local":
                docker_bin = shutil.which("docker") or "docker"
                cmd = [docker_bin, "exec", "-i"]
                if resolved_pw:
                    cmd.extend(["-e", f"IMNID_EXPLICIT_PWD={resolved_pw}"])
                if resolved_user:
                    cmd.extend(["-e", f"IMNID_EXPLICIT_USER={resolved_user}"])
                cmd.extend([target_container, "sh", "-c", restore_script])
                _stream_local_restore(ctx=ctx, cmd=cmd, src_path=src_path, file_format=fmt)
            else:
                env_flags = []
                if resolved_pw:
                    env_flags.append(f"-e IMNID_EXPLICIT_PWD={shlex.quote(resolved_pw)}")
                if resolved_user:
                    env_flags.append(f"-e IMNID_EXPLICIT_USER={shlex.quote(resolved_user)}")
                env_part = (" " + " ".join(env_flags)) if env_flags else ""
                target_cmd = f"docker exec -i{env_part} {shlex.quote(target_container)} sh -c {shlex.quote(restore_script)}"
                _stream_ssh_sftp_restore(
                    ctx=ctx,
                    client=ssh_client,
                    src_path=src_path,
                    file_format=fmt,
                    target_shell_cmd=target_cmd,
                    use_sudo=ssh_use_sudo,
                    sudo_password=eff_pw,
                )

        # Step 4: Verify restored tables
        ctx.update_progress(90, 100, "Verifying restored database tables...", log_update=False)
        verify_res = test_openmrs_backup_connection(
            emr_system=emr,
            deployment_type=eff_dep,
            target_mode=mode,
            use_vault_ssh=use_vault_ssh,
            container_name=target_container,
            project_dir=project_dir or env.get("project_dir") or "",
            db_name=target_db,
            db_user=db_user,
            db_password=db_password,
            ssh_host=eff_host,
            ssh_port=eff_port,
            ssh_username=eff_user,
            ssh_password=eff_pw,
            ssh_use_sudo=ssh_use_sudo,
        )
        tables_verified = verify_res.get("table_count", "?") if verify_res.get("ok") else "?"
        if verify_res.get("ok"):
            ctx.log(f"Post-restore verification passed: {verify_res['detail']}")
        else:
            ctx.log(f"Post-restore ping note: {verify_res.get('detail')}")

        elapsed = round(time.time() - started_ts, 2)
        ctx.meta["restore_result"] = {
            "emr_system": emr,
            "deployment": eff_dep,
            "db_name": target_db,
            "source_file": src_path.name,
            "tables_verified": tables_verified,
            "safety_backup_file": safety_result["filename"] if safety_result else None,
            "safety_backup_path": safety_result["path"] if safety_result else None,
            "restarted_service": stopped_container or ("openmrs" if stopped_bare_metal_service else None),
            "duration_seconds": elapsed,
        }
        summary = f"{emr_label} database '{target_db}' restored from {src_path.name} ({tables_verified} tables verified) in {elapsed}s."
        ctx.log("=" * 65)
        ctx.log(summary)
        ctx.log("=" * 65)
        ctx.update_progress(progress=100, total=1, success_count=1, fail_count=0, message=summary)
        ctx.status = "completed"

    except Exception as exc:
        err_msg = f"{emr_label} database restore failed: {exc}"
        ctx.add_error(err_msg)
        with ctx._lock:
            ctx.status = "failed"
            ctx.message = err_msg
    finally:
        # Always restart stopped EMR backend service even if restore failed
        try:
            if stopped_container:
                ctx.log(f"Starting sibling application container '{stopped_container}'...")
                if mode == "local":
                    subprocess.run([shutil.which("docker") or "docker", "start", stopped_container], capture_output=True, text=True, timeout=60)
                elif ssh_client is not None:
                    _ssh_exec_capture(ssh_client, f"docker start {shlex.quote(stopped_container)}", use_sudo=ssh_use_sudo, sudo_password=eff_pw, timeout=60)
            elif stopped_bare_metal_service:
                ctx.log("Starting Bahmni/OpenMRS service...")
                start_cmd = "sh -c 'if command -v systemctl >/dev/null 2>&1 && systemctl list-unit-files openmrs.service >/dev/null 2>&1; then systemctl start openmrs || true; elif [ -x /etc/init.d/openmrs ]; then service openmrs start || true; fi'"
                if mode == "local":
                    subprocess.run(["sh", "-c", start_cmd], capture_output=True, text=True, timeout=60)
                elif ssh_client is not None:
                    _ssh_exec_capture(ssh_client, start_cmd, use_sudo=ssh_use_sudo, sudo_password=eff_pw, timeout=60)
        except Exception as restart_exc:
            ctx.log(f"Warning: could not automatically restart application service: {restart_exc}")
        if ssh_client is not None:
            try:
                ssh_client.close()
            except Exception:
                pass


def _stream_local_shell_dump(
    *,
    ctx: JobContext,
    shell_script: str,
    part_path: Path,
    file_format: str,
) -> int:
    proc = subprocess.Popen(["sh", "-c", shell_script], stdout=subprocess.PIPE, stderr=subprocess.PIPE, bufsize=65536)
    return _drain_popen_dump(ctx, proc, part_path, file_format)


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

    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, bufsize=65536)
    return _drain_popen_dump(ctx, proc, part_path, file_format)


def _drain_popen_dump(ctx: JobContext, proc: subprocess.Popen, part_path: Path, file_format: str) -> int:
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
                ctx.update_progress(pct, 100, f"Streaming SQL dump ({format_bytes(raw_bytes)} read)...", log_update=False)
    finally:
        out_fh.close()

    stderr_bytes = proc.stderr.read()
    ret = proc.wait()
    stderr_text = stderr_bytes.decode("utf-8", errors="replace").strip()
    if ret != 0:
        raise RuntimeError(stderr_text or f"mysqldump/mariadb-dump exited with code {ret}")
    if stderr_text:
        for line in stderr_text.splitlines()[:8]:
            ctx.log(f"  [dump note] {line}")
    return raw_bytes


def _stream_ssh_command_dump(
    *,
    ctx: JobContext,
    remote_command: str,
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
        full_cmd = f"sudo -S -p '' {remote_command}" if ssh_use_sudo else remote_command
        stdin, stdout, stderr = client.exec_command(full_cmd)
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
            raise RuntimeError(err_text or f"Remote dump exited with code {exit_code}")
        if err_text:
            for line in err_text.splitlines()[:8]:
                ctx.log(f"  [remote note] {line}")
        return raw_bytes
    finally:
        try:
            client.close()
        except Exception:
            pass


def _stream_local_restore(
    *,
    ctx: JobContext,
    cmd: List[str],
    src_path: Path,
    file_format: str,
) -> None:
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, bufsize=65536)
    assert proc.stdin is not None and proc.stdout is not None and proc.stderr is not None

    total_src = max(1, src_path.stat().st_size)
    sent_bytes = 0
    last_pct = 45
    src_fh = gzip.open(src_path, "rb") if file_format == "sql.gz" else open(src_path, "rb")
    try:
        while True:
            chunk = src_fh.read(65536)
            if not chunk:
                break
            try:
                proc.stdin.write(chunk)
            except BrokenPipeError:
                break
            sent_bytes += len(chunk)
            if file_format == "sql":
                pct = min(86, 45 + int((sent_bytes / total_src) * 41))
            else:
                pct = min(86, 45 + int((sent_bytes / (sent_bytes + 25 * 1024 * 1024)) * 41))
            if pct >= last_pct + 5:
                last_pct = pct
                ctx.update_progress(pct, 100, f"Importing SQL ({format_bytes(sent_bytes)} streamed)...", log_update=False)
        try:
            proc.stdin.close()
        except Exception:
            pass
    finally:
        src_fh.close()

    out_bytes = proc.stdout.read()
    err_bytes = proc.stderr.read()
    rc = proc.wait()
    if rc != 0:
        err_text = (err_bytes or out_bytes).decode("utf-8", errors="replace").strip()
        raise RuntimeError(err_text or f"Database restore command exited with code {rc}")


def _stream_ssh_sftp_restore(
    *,
    ctx: JobContext,
    client,
    src_path: Path,
    file_format: str,
    target_shell_cmd: str,
    use_sudo: bool,
    sudo_password: str,
) -> None:
    """Upload backup via SFTP to `/tmp` on remote host, apply cleanly (sudo-safe), and delete temp file."""
    ext = ".sql.gz" if file_format == "sql.gz" else ".sql"
    remote_tmp = f"/tmp/imnid_restore_{uuid.uuid4().hex[:10]}{ext}"
    sftp = client.open_sftp()
    try:
        ctx.log(f"Uploading {src_path.name} ({format_bytes(src_path.stat().st_size)}) to remote server via SFTP...")
        ctx.update_progress(55, 100, f"Uploading {src_path.name} to remote server...", log_update=False)
        sftp.put(str(src_path), remote_tmp)
    finally:
        sftp.close()

    try:
        ctx.update_progress(70, 100, "Executing SQL import on remote server...", log_update=False)
        if file_format == "sql.gz":
            pipe_cmd = f"gzip -dc {shlex.quote(remote_tmp)} | {target_shell_cmd}"
        else:
            pipe_cmd = f"{target_shell_cmd} < {shlex.quote(remote_tmp)}"
        wrapped = f"sh -c {shlex.quote(pipe_cmd)}"
        rc, out, err = _ssh_exec_capture(
            client,
            wrapped,
            use_sudo=use_sudo,
            sudo_password=sudo_password,
            timeout=3600,
        )
        if rc != 0:
            raise RuntimeError((err or out or f"Remote SQL restore exited with code {rc}").strip())
    finally:
        try:
            _ssh_exec_capture(client, f"rm -f {shlex.quote(remote_tmp)}", use_sudo=False, timeout=10)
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
