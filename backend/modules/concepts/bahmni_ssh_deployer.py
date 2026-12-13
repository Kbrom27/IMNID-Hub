# -*- coding: utf-8 -*-
"""
bahmni_ssh_deployer.py
----------------------
Connects to a Bahmni 0.93 / CentOS server over SSH to:
  1. Test SSH connectivity and inspect `/var/www/bahmni_config/openmrs/apps/clinical/`
  2. Read existing `app.json` and `formConditions.js` directly via SSH/SFTP
  3. Create timestamped backups on the CentOS server and deploy merged
     `app.json` and `formConditions.js` in-place (preserving SELinux labels,
     ownership, and permissions), followed by JSON and Apache HTTP verification.

Transport strategy:
  - Uses `paramiko` (cross-platform: Windows, Linux, macOS, Docker) when available.
  - Falls back to native OpenSSH (`ssh` / `scp` via `pty`) on POSIX systems if
    `paramiko` is not installed in a local development environment.

Passwords are never written to disk or logged.
"""
from __future__ import annotations

import base64
import datetime
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
import uuid
from typing import Any, Dict, List, Optional, Tuple

DEFAULT_CLINICAL_DIR = "/var/www/bahmni_config/openmrs/apps/clinical"
DEFAULT_DOCKER_DIR = "/auto"

DOCKER_IN_CONTAINER_CLINICAL_DIRS: Tuple[str, ...] = (
    "/usr/local/apache2/htdocs/bahmni_config/openmrs/apps/clinical",
    "/var/www/bahmni_config/openmrs/apps/clinical",
    "/var/www/html/bahmni_config/openmrs/apps/clinical",
    "/etc/bahmni_config/openmrs/apps/clinical",
    "/bahmni_config/openmrs/apps/clinical",
    "/usr/share/nginx/html/bahmni_config/openmrs/apps/clinical",
)

_DOCKER_PRIORITY_KEYWORDS: Tuple[str, ...] = (
    "bahmni-web",
    "bahmni_web",
    "bahmni-config",
    "bahmni_config",
    "bahmniapps",
    "proxy",
    "httpd",
    "apache",
    "nginx",
    "bahmni",
    "openmrs",
    "emr",
)

try:
    import paramiko  # type: ignore[import-not-found]
except ImportError:
    paramiko = None


def parse_ssh_target(
    raw_url: Optional[str],
    fallback_url: Optional[str] = None,
    default_dir: str = DEFAULT_CLINICAL_DIR,
) -> Tuple[str, int, str]:
    """Parse `(host, port, remote_clinical_dir)` from an SSH URL or host string.

    Supported formats:
      - ssh://172.16.75.128:22/var/www/bahmni_config/openmrs/apps/clinical
      - ssh://172.16.75.128:2222
      - 172.16.75.128:2222
      - 172.16.75.128
      - fallback HTTP(S) Bahmni URL (extracts hostname only; keeps port 22 & default_dir)
    """
    raw = (raw_url or "").strip()
    if raw:
        # Strip accidental http:// wrapper around ssh:// if any
        if raw.lower().startswith("http://ssh://"):
            raw = raw[7:]
        elif raw.lower().startswith("https://ssh://"):
            raw = raw[8:]

        if raw.lower().startswith("ssh://"):
            parsed = urllib.parse.urlparse(raw)
            host = (parsed.hostname or "").strip()
            port = parsed.port or 22
            path = (parsed.path or "").rstrip("/")
            rdir = path if path and path != "/" else default_dir
            return host, port, rdir

        if "://" in raw:
            # HTTP(S) URL passed directly -> take hostname only
            parsed = urllib.parse.urlparse(raw)
            return (parsed.hostname or "").strip(), 22, default_dir

        # Bare host[:port][/path], optionally with user@
        if "@" in raw:
            raw = raw.split("@", 1)[1]
        parsed = urllib.parse.urlparse("ssh://" + raw)
        host = (parsed.hostname or "").strip()
        port = parsed.port or 22
        path = (parsed.path or "").rstrip("/")
        rdir = path if path and path != "/" else default_dir
        return host, port, rdir

    if fallback_url:
        host = parse_ssh_host("", fallback_url)
        return host, 22, default_dir

    return "", 22, default_dir


def normalize_deployment_type(
    deployment_type: Optional[str] = None,
    ssh_url: Optional[str] = None,
    remote_dir: Optional[str] = None,
) -> str:
    """Resolve deployment platform to `'centos'` (default, bare-metal), `'docker'` (Ubuntu Docker),
    or `'windows_docker'` (Windows Docker Desktop / Windows OpenSSH)."""
    raw_mode = (deployment_type or "").strip().lower()
    if raw_mode in ("windows_docker", "windows-docker", "windows", "win_docker", "win-docker", "win"):
        return "windows_docker"
    if raw_mode in ("docker", "ubuntu", "ubuntu_docker", "ubuntu-docker", "container"):
        return "docker"
    if raw_mode in ("centos", "bare_metal", "bare-metal", "baremetal", "host", "legacy"):
        return "centos"

    # Auto-detect from saved SSH URL query (?mode=windows_docker / ?mode=docker) or docker:<container> spec
    for candidate in (ssh_url or "", remote_dir or ""):
        s = candidate.strip()
        if not s:
            continue
        low = s.lower()
        if "mode=windows_docker" in low or "mode=windows" in low or "mode=win_docker" in low:
            return "windows_docker"
        if low.startswith("ssh://"):
            parsed = urllib.parse.urlparse(s)
            qs = urllib.parse.parse_qs(parsed.query)
            if any(v.lower() in ("windows_docker", "windows-docker", "windows", "win_docker") for v in qs.get("mode", [])):
                return "windows_docker"
            if any(v.lower() in ("docker", "ubuntu", "ubuntu_docker") for v in qs.get("mode", [])):
                return "docker"
        if low.startswith("docker:") or low.startswith("/docker:"):
            return "docker"
        if "mode=docker" in low:
            return "docker"
    return "centos"


def sanitize_remote_dir_for_mode(
    remote_dir: Optional[str],
    deploy_mode: str,
    default_dir: Optional[str] = None,
) -> str:
    """Prevent incompatible Docker/Windows paths (`/auto`, `docker:...`, `C:\\...`) from leaking
    into CentOS bare-metal SSH operations when switching platforms from a saved Docker SSH profile."""
    mode = (deploy_mode or "centos").strip().lower()
    raw = (remote_dir or "").strip()
    eff_default = default_dir or (DEFAULT_DOCKER_DIR if mode in ("docker", "windows_docker") else DEFAULT_CLINICAL_DIR)
    if not raw:
        return eff_default
    if mode == "centos":
        low = raw.lower()
        if (
            low in ("auto", "/auto", "docker", "/docker", "windows_docker", "/windows_docker")
            or low.startswith(("docker:", "/docker:"))
            or re.match(r"^/?[A-Za-z]:[\\/]", raw)
            or raw.startswith("\\\\")
        ):
            return DEFAULT_CLINICAL_DIR
    return raw


def parse_docker_remote_spec(remote_dir: Optional[str]) -> Tuple[Optional[str], Optional[str]]:
    """Parse optional `docker:<container>[:<container_path>]` override string."""
    raw = (remote_dir or "").strip()
    if raw.lower().startswith("/docker:"):
        raw = raw[1:]
    if not raw.lower().startswith("docker:"):
        return None, None
    rest = raw[len("docker:"):].strip()
    if not rest:
        return None, None
    if ":" in rest:
        cname, cpath = rest.split(":", 1)
        cname = cname.strip().lstrip("/")
        cpath = cpath.strip().rstrip("/")
        return (cname or None), (cpath or None)
    return rest.strip().lstrip("/") or None, None


def format_ssh_url(
    raw_url: str,
    default_dir: str = DEFAULT_CLINICAL_DIR,
    deployment_type: Optional[str] = None,
) -> str:
    """Normalize an SSH connection string into `ssh://<host>:<port><remote_dir>[?mode=docker|windows_docker]`."""
    mode = normalize_deployment_type(deployment_type, ssh_url=raw_url)
    eff_default = DEFAULT_DOCKER_DIR if mode in ("docker", "windows_docker") else default_dir
    host, port, rdir = parse_ssh_target(raw_url, default_dir=eff_default)
    if not host:
        return (raw_url or "").strip()
    rdir_clean = "/" + rdir.lstrip("/")
    if mode == "windows_docker":
        return f"ssh://{host}:{port}{rdir_clean}?mode=windows_docker"
    if mode == "docker":
        return f"ssh://{host}:{port}{rdir_clean}?mode=docker"
    return f"ssh://{host}:{port}{rdir_clean}"


def parse_ssh_host(ssh_host: Optional[str], base_url: Optional[str] = None) -> str:
    """Extract a clean hostname/IP from `ssh_host` or fallback `base_url`."""
    raw = (ssh_host or "").strip()
    if raw:
        if "://" in raw:
            parsed = urllib.parse.urlparse(raw)
            return (parsed.hostname or "").strip()
        # Strip optional trailing path or user@
        if "@" in raw:
            raw = raw.split("@", 1)[1]
        raw = raw.split("/", 1)[0]
        if ":" in raw and raw.count(":") == 1:
            raw = raw.split(":", 1)[0]
        return raw.strip()

    if base_url:
        b = base_url.strip()
        if "://" not in b:
            b = "https://" + b
        parsed = urllib.parse.urlparse(b)
        return (parsed.hostname or "").strip()

    return ""


def _clean_remote_dir(remote_dir: Optional[str]) -> str:
    d = (remote_dir or DEFAULT_CLINICAL_DIR).strip().rstrip("/")
    return d or DEFAULT_CLINICAL_DIR


def _is_windows_host() -> bool:
    """Return True when IMNID Hub backend is running natively on Windows."""
    return os.name == "nt" or sys.platform == "win32"


def is_local_windows_docker(
    host: Optional[str],
    deployment_type: Optional[str] = None,
    ssh_url: Optional[str] = None,
    remote_dir: Optional[str] = None,
) -> bool:
    """Return True when IMNID Hub runs natively on Windows and targets Windows Docker
    on the same machine (`localhost` / `127.0.0.1` / `::1`).

    In this mode PowerShell and Docker Desktop are accessed directly via local subprocess
    without requiring Windows OpenSSH Server (port 22) or a Windows password.
    Always returns False on Linux/macOS, for CentOS/Ubuntu Docker modes, or for remote hosts.
    """
    if not _is_windows_host():
        return False
    mode = normalize_deployment_type(deployment_type, ssh_url=ssh_url or host, remote_dir=remote_dir)
    if mode != "windows_docker":
        return False
    clean_host = parse_ssh_host(host or ssh_url).lower().strip("[]")
    return clean_host in ("localhost", "127.0.0.1", "::1")


# ---------------------------------------------------------------------------
# Low-level transport abstraction: Paramiko (primary) + POSIX PTY fallback
# ---------------------------------------------------------------------------
class _SSHClient:
    def __init__(
        self,
        host: str,
        username: str,
        password: str,
        port: int = 22,
        timeout: int = 20,
    ) -> None:
        self.host = host
        self.username = username
        self.password = password
        self.port = int(port or 22)
        self.timeout = int(timeout or 20)
        self._client = None
        self._sftp = None

    def __enter__(self) -> "_SSHClient":
        if paramiko is not None:
            cli = paramiko.SSHClient()
            cli.set_missing_host_key_policy(paramiko.AutoAddPolicy())
            cli.connect(
                hostname=self.host,
                port=self.port,
                username=self.username,
                password=self.password,
                timeout=self.timeout,
                banner_timeout=self.timeout,
                auth_timeout=self.timeout,
                look_for_keys=False,
                allow_agent=False,
            )
            self._client = cli
        elif os.name != "posix":
            raise RuntimeError(
                "SSH deployment on Windows requires the 'paramiko' Python package. "
                "Please install paramiko or use an updated release build."
            )
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        if self._sftp is not None:
            try:
                self._sftp.close()
            except Exception:
                pass
            self._sftp = None
        if self._client is not None:
            try:
                self._client.close()
            except Exception:
                pass
            self._client = None

    def _get_sftp(self):
        if self._sftp is None:
            assert self._client is not None
            self._sftp = self._client.open_sftp()
        return self._sftp

    def _run_pty(self, argv: List[str], sudo_password: Optional[str] = None) -> Tuple[int, str]:
        import pty  # POSIX only
        import select

        pid, fd = pty.fork()
        if pid == 0:
            os.execvp(argv[0], argv)
        out = b""
        sent_pw = False
        sent_sudo = False
        exit_status: Optional[int] = None
        deadline = time.time() + self.timeout + 15
        while time.time() < deadline:
            r, _, _ = select.select([fd], [], [], 0.3)
            if fd in r:
                try:
                    chunk = os.read(fd, 8192)
                    if not chunk:
                        break
                    out += chunk
                    low = out.lower()
                    if not sent_pw and b"password:" in low:
                        os.write(fd, (self.password + "\n").encode("utf-8"))
                        sent_pw = True
                    elif sudo_password and sent_pw and not sent_sudo and b"imnid_sudo_pw:" in low:
                        os.write(fd, (sudo_password + "\n").encode("utf-8"))
                        sent_sudo = True
                except OSError:
                    break
            wpid, status = os.waitpid(pid, os.WNOHANG)
            if wpid != 0:
                exit_status = os.waitstatus_to_exitcode(status)
                # Drain any remaining buffered bytes
                while True:
                    r2, _, _ = select.select([fd], [], [], 0.1)
                    if fd not in r2:
                        break
                    try:
                        chunk = os.read(fd, 8192)
                        if not chunk:
                            break
                        out += chunk
                    except OSError:
                        break
                break
        if exit_status is None:
            # Child likely already closed PTY slave (EOF/EIO); reap it cleanly before timing out
            reap_deadline = time.time() + 3.0
            while time.time() < reap_deadline:
                wpid, status = os.waitpid(pid, os.WNOHANG)
                if wpid != 0:
                    exit_status = os.waitstatus_to_exitcode(status)
                    break
                time.sleep(0.05)
        if exit_status is None:
            try:
                os.kill(pid, 9)
                os.waitpid(pid, 0)
            except OSError:
                pass
            raise TimeoutError(f"SSH operation timed out connecting to {self.host}:{self.port}")
        try:
            os.close(fd)
        except OSError:
            pass
        text = out.decode("utf-8", errors="replace")
        # Strip SSH warning banner and password prompt line from captured PTY output
        cleaned_lines = []
        skip_prompt = True
        for ln in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
            if skip_prompt:
                if "password:" in ln.lower():
                    skip_prompt = False
                continue
            cleaned_lines.append(ln)
        cleaned = "\n".join(cleaned_lines).strip() if not skip_prompt else text.strip()
        return exit_status, cleaned

    def exec(
        self,
        command: str,
        stdin_data: Optional[str] = None,
        get_pty: bool = False,
    ) -> Tuple[int, str, str]:
        if self._client is not None:
            stdin, stdout, stderr = self._client.exec_command(
                command, timeout=self.timeout, get_pty=get_pty
            )
            if stdin_data is not None:
                stdin.write(stdin_data)
                stdin.flush()
                if not get_pty:
                    try:
                        stdin.channel.shutdown_write()
                    except Exception:
                        pass
            # Drain stdout/stderr concurrently while waiting for exit status so
            # large files (e.g. app.json / formConditions.js via sudo cat or docker exec)
            # can never deadlock the Paramiko SSH channel window.
            chan = stdout.channel
            chan.settimeout(self.timeout)
            out_chunks: List[bytes] = []
            err_chunks: List[bytes] = []
            deadline = time.time() + max(self.timeout, 30)
            exit_idle_since: Optional[float] = None
            while True:
                got_data = False
                while chan.recv_ready():
                    chunk = chan.recv(65536)
                    if not chunk:
                        break
                    out_chunks.append(chunk)
                    got_data = True
                while chan.recv_stderr_ready():
                    chunk = chan.recv_stderr(65536)
                    if not chunk:
                        break
                    err_chunks.append(chunk)
                    got_data = True
                if got_data:
                    exit_idle_since = None
                if chan.exit_status_ready() and not chan.recv_ready() and not chan.recv_stderr_ready():
                    # Wait for SSH_MSG_CHANNEL_EOF / close before breaking: OpenSSH can deliver
                    # exit-status before the last TCP data packets of multi-MB outputs (e.g. fast
                    # MySQL concept exports) arrive. Keep a 5s idle safety cap in case a remote
                    # background child inherited stdout without closing it.
                    eof_or_closed = bool(getattr(chan, "eof_received", 1) or getattr(chan, "closed", False))
                    if eof_or_closed:
                        break
                    now = time.time()
                    if exit_idle_since is None:
                        exit_idle_since = now
                    elif now - exit_idle_since >= 5.0:
                        break
                if time.time() > deadline:
                    try:
                        chan.close()
                    except Exception:
                        pass
                    raise TimeoutError(
                        f"SSH command timed out after {max(self.timeout, 30)}s on {self.host}:{self.port}"
                    )
                if not got_data:
                    time.sleep(0.01)
            rc = chan.recv_exit_status()
            while chan.recv_ready():
                chunk = chan.recv(65536)
                if not chunk:
                    break
                out_chunks.append(chunk)
            while chan.recv_stderr_ready():
                chunk = chan.recv_stderr(65536)
                if not chunk:
                    break
                err_chunks.append(chunk)
            out = b"".join(out_chunks).decode("utf-8", errors="replace")
            err = b"".join(err_chunks).decode("utf-8", errors="replace")
            return rc, out, err

        argv = [
            "ssh",
            "-o", "StrictHostKeyChecking=no",
            "-o", "UserKnownHostsFile=/dev/null",
            "-o", f"ConnectTimeout={min(self.timeout, 15)}",
            "-o", "PubkeyAuthentication=no",
            "-p", str(self.port),
            f"{self.username}@{self.host}",
            command,
        ]
        rc, combined = self._run_pty(argv, sudo_password=stdin_data.rstrip("\r\n") if stdin_data else None)
        return rc, combined, "" if rc == 0 else combined

    def exec_privileged(self, shell_script: str, use_sudo: bool) -> Tuple[int, str, str]:
        """Run a shell script directly (root/writable) or via `sudo -S` for non-root SSH users."""
        if not use_sudo:
            return self.exec(shell_script)
        prompt = "" if self._client is not None else "IMNID_SUDO_PW:"
        sudo_cmd = f"sudo -S -p {shlex.quote(prompt)} sh -c {shlex.quote(shell_script)}"
        rc, out, err = self.exec(sudo_cmd, stdin_data=self.password + "\n")
        if rc != 0 and self._client is not None and "tty" in (err + out).lower():
            rc, out, err = self.exec(sudo_cmd, stdin_data=self.password + "\n", get_pty=True)
        return rc, out, err

    def read_binary_file(self, remote_path: str) -> Optional[bytes]:
        """Download a remote file as raw bytes via Paramiko SFTP (returns None if unavailable)."""
        if self._client is None:
            return None
        sftp = self._get_sftp()
        try:
            with sftp.open(remote_path, "rb") as rf:
                rf.prefetch()
                return rf.read()
        except (FileNotFoundError, PermissionError, OSError):
            return None

    def read_file(self, remote_path: str) -> Optional[str]:
        if self._client is not None:
            sftp = self._get_sftp()
            try:
                with sftp.open(remote_path, "rb") as rf:
                    return rf.read().decode("utf-8-sig", errors="replace")
            except (FileNotFoundError, PermissionError, OSError):
                return None

        with tempfile.TemporaryDirectory() as td:
            local_tmp = os.path.join(td, "downloaded")
            argv = [
                "scp",
                "-o", "StrictHostKeyChecking=no",
                "-o", "UserKnownHostsFile=/dev/null",
                "-o", f"ConnectTimeout={min(self.timeout, 15)}",
                "-o", "PubkeyAuthentication=no",
                "-P", str(self.port),
                f"{self.username}@{self.host}:{remote_path}",
                local_tmp,
            ]
            rc, _ = self._run_pty(argv)
            if rc != 0 or not os.path.isfile(local_tmp):
                return None
            with open(local_tmp, "r", encoding="utf-8-sig", errors="replace") as fh:
                return fh.read()

    def upload_file(self, local_path: str, remote_path: str) -> None:
        if self._client is not None:
            sftp = self._get_sftp()
            sftp.put(local_path, remote_path)
            return

        argv = [
            "scp",
            "-o", "StrictHostKeyChecking=no",
            "-o", "UserKnownHostsFile=/dev/null",
            "-o", f"ConnectTimeout={min(self.timeout, 15)}",
            "-o", "PubkeyAuthentication=no",
            "-P", str(self.port),
            local_path,
            f"{self.username}@{self.host}:{remote_path}",
        ]
        rc, out = self._run_pty(argv)
        if rc != 0:
            raise RuntimeError(f"SCP upload failed (exit {rc}): {out}")


# ---------------------------------------------------------------------------
# Generic Ubuntu Docker SSH auto-discovery, fetch, backup & deploy helpers
# (Used ONLY when deployment_type == 'docker'; CentOS bare-metal logic below
#  remains completely untouched.)
# ---------------------------------------------------------------------------
def _expand_clinical_candidates(base_path: str) -> List[str]:
    """Expand a host or container directory into candidate `openmrs/apps/clinical` paths.

    More-specific clinical subdirectories are prioritized before the bare mount root
    so unrelated root-level `app.json` files do not shadow `openmrs/apps/clinical/app.json`.
    """
    p = (base_path or "").strip().rstrip("/")
    if not p:
        return []
    if p.endswith("/openmrs/apps/clinical"):
        return [p]
    raw = [
        f"{p}/openmrs/apps/clinical",
        f"{p}/bahmni_config/openmrs/apps/clinical",
        f"{p}/bahmni-config/openmrs/apps/clinical",
        f"{p}/apps/clinical",
        f"{p}/clinical",
        p,
    ]
    out: List[str] = []
    for item in raw:
        norm = item.rstrip("/")
        if norm and norm not in out:
            out.append(norm)
    return out


def _docker_priority_score(name: str, image: str, dest: str = "", source: str = "") -> int:
    """Lower score = higher priority when auto-discovering Bahmni config containers/mounts."""
    blob = f"{name} {image} {dest} {source}".lower()
    for idx, kw in enumerate(_DOCKER_PRIORITY_KEYWORDS):
        if kw in blob:
            return idx
    return len(_DOCKER_PRIORITY_KEYWORDS) + 10


def _docker_probe_host(cli: _SSHClient) -> Dict[str, Any]:
    """Inspect Ubuntu host identity, sudo capability, and Docker CLI availability."""
    probe_cmd = (
        "echo HOST=$(hostname); "
        "echo UID_NUM=$(id -u); "
        "command -v docker >/dev/null 2>&1 && echo HAS_DOCKER=1 || echo HAS_DOCKER=0; "
        "docker ps -q >/dev/null 2>&1 && echo DOCKER_OK=1 || echo DOCKER_OK=0"
    )
    rc, out, err = cli.exec(probe_cmd)
    if rc != 0 and "HOST=" not in out:
        raise RuntimeError(f"SSH command failed (exit {rc}): {(err or out).strip()}")

    kv: Dict[str, str] = {}
    for ln in out.splitlines():
        if "=" in ln:
            k, v = ln.split("=", 1)
            kv[k.strip()] = v.strip()

    uid_num = kv.get("UID_NUM", "")
    is_root = uid_num == "0"
    has_docker = kv.get("HAS_DOCKER") == "1"
    docker_direct = kv.get("DOCKER_OK") == "1"

    can_sudo = is_root
    use_sudo_docker = False
    if not is_root:
        s_rc, _, _ = cli.exec_privileged("true", use_sudo=True)
        can_sudo = (s_rc == 0)
        if has_docker and not docker_direct and can_sudo:
            d_rc, _, _ = cli.exec_privileged("docker ps -q >/dev/null 2>&1", use_sudo=True)
            if d_rc == 0:
                use_sudo_docker = True

    return {
        "hostname": kv.get("HOST", ""),
        "uid_num": uid_num,
        "is_root": is_root,
        "can_sudo": can_sudo,
        "has_docker": has_docker,
        "docker_available": docker_direct or use_sudo_docker,
        "use_sudo_docker": use_sudo_docker,
    }


def _probe_host_clinical_dirs(
    cli: _SSHClient,
    candidates: List[str],
    use_sudo: bool,
) -> Optional[Dict[str, Any]]:
    """Batch-probe candidate host directories in one SSH call and return the best match."""
    uniq: List[str] = []
    for c in candidates:
        nc = (c or "").strip().rstrip("/")
        if nc and nc not in uniq:
            uniq.append(nc)
    if not uniq:
        return None

    lines: List[str] = []
    for idx, cand in enumerate(uniq):
        qc = shlex.quote(cand)
        lines.append(
            f"if [ -d {qc} ]; then "
            f"A=-1; [ -f {qc}/app.json ] && A=$(wc -c < {qc}/app.json 2>/dev/null || echo -1); "
            f"F=-1; [ -f {qc}/formConditions.js ] && F=$(wc -c < {qc}/formConditions.js 2>/dev/null || echo -1); "
            f"W=0; if [ -w {qc} ] && ( [ ! -f {qc}/app.json ] || [ -w {qc}/app.json ] ) && "
            f"( [ ! -f {qc}/formConditions.js ] || [ -w {qc}/formConditions.js ] ); then W=1; fi; "
            f"printf 'HIT\\t%d\\t%s\\t%s\\t%s\\t%s\\n' {idx} {qc} \"$A\" \"$F\" \"$W\"; "
            f"fi"
        )
    script = "; ".join(lines)
    rc, out, _ = cli.exec_privileged(script, use_sudo=use_sudo)
    if rc != 0 and "HIT\t" not in out:
        return None

    hits: List[Dict[str, Any]] = []
    for ln in out.splitlines():
        if not ln.startswith("HIT\t"):
            continue
        parts = ln.split("\t")
        if len(parts) < 6:
            continue
        try:
            idx = int(parts[1])
            path = parts[2].strip()
            app_b = int(parts[3].strip())
            fc_b = int(parts[4].strip())
            can_w = parts[5].strip() == "1"
        except ValueError:
            continue
        hits.append({
            "index": idx,
            "path": path,
            "app_bytes": app_b,
            "fc_bytes": fc_b,
            # When probed via sudo (as root), [ -w ] evaluates root's access rather than
            # the SSH user's direct write access; force False so deploy uses sudo safely.
            "can_write_direct": bool(can_w and not use_sudo),
        })

    if not hits:
        return None

    # Prefer clinical-named directories containing app.json (avoiding unrelated app.json files),
    # then any dir with app.json, then formConditions.js, then .../apps/clinical
    def _clinical_rank(h: Dict[str, Any]) -> Tuple[int, int]:
        p_low = h["path"].rstrip("/").lower()
        if p_low.endswith("/openmrs/apps/clinical"):
            return (0, h["index"])
        if p_low.endswith("/apps/clinical") or p_low.endswith("/clinical"):
            return (1, h["index"])
        return (2, h["index"])

    with_app = [h for h in hits if h["app_bytes"] >= 0]
    if with_app:
        return sorted(with_app, key=_clinical_rank)[0]
    with_fc = [h for h in hits if h["fc_bytes"] >= 0]
    if with_fc:
        return sorted(with_fc, key=_clinical_rank)[0]
    clinical_named = [h for h in hits if h["path"].rstrip("/").endswith("/apps/clinical")]
    if clinical_named:
        return sorted(clinical_named, key=lambda h: h["index"])[0]
    return None


def _probe_container_clinical_dirs(
    cli: _SSHClient,
    container: str,
    candidates: List[str],
    use_sudo_docker: bool,
    allow_find_fallback: bool = True,
) -> Optional[Dict[str, Any]]:
    """Probe candidate paths inside a running Docker container for `app.json` / `formConditions.js`."""
    uniq: List[str] = []
    for c in candidates:
        nc = (c or "").strip().rstrip("/")
        if nc and nc not in uniq:
            uniq.append(nc)

    inner_parts: List[str] = []
    for idx, cand in enumerate(uniq):
        qc = shlex.quote(cand)
        inner_parts.append(
            f"if [ -d {qc} ]; then "
            f"A=-1; [ -f {qc}/app.json ] && A=$(wc -c < {qc}/app.json 2>/dev/null || echo -1); "
            f"F=-1; [ -f {qc}/formConditions.js ] && F=$(wc -c < {qc}/formConditions.js 2>/dev/null || echo -1); "
            f"printf 'CHIT\\t%d\\t%s\\t%s\\t%s\\n' {idx} {qc} \"$A\" \"$F\"; "
            f"fi"
        )
    inner_script = "; ".join(inner_parts) if inner_parts else "true"
    cmd = f"docker exec {shlex.quote(container)} sh -c {shlex.quote(inner_script)} 2>/dev/null || true"
    _, out, _ = cli.exec_privileged(cmd, use_sudo=use_sudo_docker)

    hits: List[Dict[str, Any]] = []
    for ln in out.splitlines():
        if not ln.startswith("CHIT\t"):
            continue
        parts = ln.split("\t")
        if len(parts) < 5:
            continue
        try:
            idx = int(parts[1])
            path = parts[2].strip()
            app_b = int(parts[3].strip())
            fc_b = int(parts[4].strip())
        except ValueError:
            continue
        hits.append({"index": idx, "path": path, "app_bytes": app_b, "fc_bytes": fc_b})

    with_app = [h for h in hits if h["app_bytes"] >= 0]
    if with_app:
        return sorted(with_app, key=lambda h: h["index"])[0]
    with_fc = [h for h in hits if h["fc_bytes"] >= 0]
    if with_fc:
        return sorted(with_fc, key=lambda h: h["index"])[0]

    if allow_find_fallback:
        find_inner = (
            "FOUND=$(find /usr /var /etc /opt /bahmni_config /srv -maxdepth 6 "
            "-path '*/openmrs/apps/clinical/app.json' 2>/dev/null | head -n 1); "
            "if [ -n \"$FOUND\" ]; then "
            "D=$(dirname \"$FOUND\"); "
            "A=$(wc -c < \"$FOUND\" 2>/dev/null || echo -1); "
            "F=-1; [ -f \"$D/formConditions.js\" ] && F=$(wc -c < \"$D/formConditions.js\" 2>/dev/null || echo -1); "
            "printf 'CFIND\\t%s\\t%s\\t%s\\n' \"$D\" \"$A\" \"$F\"; "
            "fi"
        )
        f_cmd = f"docker exec {shlex.quote(container)} sh -c {shlex.quote(find_inner)} 2>/dev/null || true"
        _, fout, _ = cli.exec_privileged(f_cmd, use_sudo=use_sudo_docker)
        for ln in fout.splitlines():
            if ln.startswith("CFIND\t"):
                parts = ln.split("\t")
                if len(parts) >= 4:
                    try:
                        return {
                            "index": 0,
                            "path": parts[1].strip(),
                            "app_bytes": int(parts[2].strip()),
                            "fc_bytes": int(parts[3].strip()),
                        }
                    except ValueError:
                        pass
    return None


def _list_docker_containers(cli: _SSHClient, use_sudo_docker: bool) -> List[Dict[str, Any]]:
    """Inspect all running Docker containers on the Ubuntu host and parse their mounts."""
    inspect_cmd = (
        "IDS=$(docker ps -q 2>/dev/null); "
        "if [ -n \"$IDS\" ]; then "
        "docker inspect --format '{{.Name}}\t{{.Config.Image}}\t{{json .Mounts}}' $IDS; "
        "fi"
    )
    rc, out, _ = cli.exec_privileged(inspect_cmd, use_sudo=use_sudo_docker)
    if rc != 0 and not out.strip():
        return []

    containers: List[Dict[str, Any]] = []
    for ln in out.splitlines():
        if "\t" not in ln:
            continue
        parts = ln.split("\t", 2)
        if len(parts) < 3:
            continue
        cname = parts[0].strip().lstrip("/")
        image = parts[1].strip()
        mounts_raw = parts[2].strip()
        try:
            mounts = json.loads(mounts_raw) if mounts_raw else []
            if not isinstance(mounts, list):
                mounts = []
        except Exception:
            mounts = []
        if cname:
            containers.append({
                "name": cname,
                "image": image,
                "mounts": mounts,
                "priority": _docker_priority_score(cname, image),
            })
    containers.sort(key=lambda c: (c["priority"], c["name"]))
    return containers


def _discover_docker_target(
    cli: _SSHClient,
    host: str,
    remote_clinical_dir: Optional[str] = None,
    docker_container: Optional[str] = None,
) -> Dict[str, Any]:
    """Generically discover Bahmni clinical config location on an Ubuntu Docker host.

    Resolution order:
      1. Explicit `docker:<container>[:<path>]` or explicit `docker_container` override.
      2. Explicit custom host path override (bind mount / host folder).
      3. Running Docker containers' bind mounts and named volumes (`Mount.Source`).
      4. In-container standard web paths (+ shallow `find` fallback) for baked images.
      5. Last-resort host `/var/www/bahmni_config/openmrs/apps/clinical` check.
    """
    probe = _docker_probe_host(cli)
    hostname = probe["hostname"] or host
    use_sudo_docker = bool(probe["use_sudo_docker"])
    use_sudo_fs = (not probe["is_root"]) and probe["can_sudo"]

    spec_container, spec_path = parse_docker_remote_spec(remote_clinical_dir)
    explicit_container = (docker_container or "").strip() or spec_container
    raw_dir = ((spec_path or "") if spec_container else (remote_clinical_dir or "")).strip().rstrip("/")
    is_auto_dir = raw_dir in ("", "auto", "/auto", DEFAULT_CLINICAL_DIR)

    containers: List[Dict[str, Any]] = []
    if probe["docker_available"]:
        containers = _list_docker_containers(cli, use_sudo_docker)

    def _result(
        *,
        found: bool,
        kind: str,
        host_dir: Optional[str] = None,
        container: Optional[str] = None,
        container_dir: Optional[str] = None,
        app_bytes: int = -1,
        fc_bytes: int = -1,
        can_write_direct: bool = False,
        persistent: bool = True,
        display_target: str = "",
    ) -> Dict[str, Any]:
        return {
            "found": found,
            "kind": kind,
            "host_dir": host_dir,
            "container": container,
            "container_dir": container_dir,
            "app_bytes": app_bytes,
            "fc_bytes": fc_bytes,
            "can_write_direct": can_write_direct,
            "can_sudo": probe["can_sudo"],
            "is_root": probe["is_root"],
            "has_docker": probe["has_docker"],
            "docker_available": probe["docker_available"],
            "use_sudo_docker": use_sudo_docker,
            "use_sudo_fs": (not probe["is_root"]) and (not can_write_direct) and probe["can_sudo"],
            "remote_hostname": hostname,
            "persistent": persistent,
            "display_target": display_target,
            "containers_seen": [c["name"] for c in containers],
        }

    # 1. Explicit custom host path override (not /auto and not docker:...)
    if raw_dir and not is_auto_dir and not spec_container and not explicit_container:
        exp_cands = _expand_clinical_candidates(raw_dir)
        hit = _probe_host_clinical_dirs(cli, exp_cands, use_sudo=False)
        if not hit and use_sudo_fs:
            hit = _probe_host_clinical_dirs(cli, exp_cands, use_sudo=True)
        if hit:
            return _result(
                found=True,
                kind="host_path",
                host_dir=hit["path"],
                app_bytes=hit["app_bytes"],
                fc_bytes=hit["fc_bytes"],
                can_write_direct=probe["is_root"] or hit["can_write_direct"],
                persistent=True,
                display_target=f"Ubuntu host path: {hit['path']}",
            )

    # Filter containers if an explicit container name was specified
    target_containers = containers
    if explicit_container:
        exact = [c for c in containers if c["name"] == explicit_container]
        if exact:
            target_containers = exact
        else:
            partial = [c for c in containers if explicit_container.lower() in c["name"].lower()]
            target_containers = partial if partial else [{"name": explicit_container, "image": "", "mounts": [], "priority": 0}]

    # 2. Generic Docker bind-mount & named-volume discovery (persistent!)
    if target_containers and not spec_container:
        mount_candidates: List[Tuple[int, str, str, str, str]] = []
        # tuple: (priority, host_candidate_path, mount_type, container_name, container_dest)
        for cont in target_containers:
            for m in cont.get("mounts", []):
                mtype = str(m.get("Type") or "").lower()
                src = str(m.get("Source") or "").strip().rstrip("/")
                dst = str(m.get("Destination") or "").strip().rstrip("/")
                if mtype not in ("bind", "volume") or not src:
                    continue
                prio = _docker_priority_score(cont["name"], cont.get("image", ""), dst, src)
                for cand in _expand_clinical_candidates(src):
                    rel_suffix = cand[len(src):]
                    mount_candidates.append((prio, cand, mtype, cont["name"], (dst + rel_suffix) if dst else ""))

        mount_candidates.sort(key=lambda t: t[0])
        # Deduplicate by host candidate path while preserving best priority
        meta_by_host_path: Dict[str, Tuple[int, str, str, str]] = {}
        ordered_paths: List[str] = []
        for prio, cand, mtype, cname, cdest in mount_candidates:
            if cand not in meta_by_host_path:
                meta_by_host_path[cand] = (prio, mtype, cname, cdest)
                ordered_paths.append(cand)

        if ordered_paths:
            # First check without sudo if non-root, then with sudo (for /var/lib/docker/volumes/...)
            # If the non-sudo pass only matched a low-priority non-Bahmni container while higher-priority
            # Bahmni named volumes exist, also probe via sudo so Bahmni volumes are not shadowed.
            hit = _probe_host_clinical_dirs(cli, ordered_paths[:80], use_sudo=False)
            hit_prio = meta_by_host_path.get(hit["path"], (999, "bind", "", ""))[0] if hit else 999
            has_higher_prio_unreadable = any(
                meta_by_host_path[p][0] < hit_prio for p in ordered_paths[:80]
            )
            if use_sudo_fs and (not hit or has_higher_prio_unreadable):
                sudo_hit = _probe_host_clinical_dirs(cli, ordered_paths[:80], use_sudo=True)
                if sudo_hit:
                    sudo_prio = meta_by_host_path.get(sudo_hit["path"], (999, "bind", "", ""))[0]
                    if not hit or sudo_prio < hit_prio:
                        hit = sudo_hit
            if hit:
                _, mtype, cname, cdest = meta_by_host_path.get(hit["path"], (999, "bind", "", ""))
                kind = "docker_volume" if mtype == "volume" else "docker_mount"
                label = "Docker volume" if kind == "docker_volume" else "Docker bind-mount"
                return _result(
                    found=True,
                    kind=kind,
                    host_dir=hit["path"],
                    container=cname or None,
                    container_dir=cdest or None,
                    app_bytes=hit["app_bytes"],
                    fc_bytes=hit["fc_bytes"],
                    can_write_direct=probe["is_root"] or hit["can_write_direct"],
                    persistent=True,
                    display_target=f"{label} ({cname}): {hit['path']}" if cname else f"{label}: {hit['path']}",
                )

    # 3. Generic in-container fallback (for images where bahmni_config is baked into container FS
    #    or docker-group users without host sudo access to /var/lib/docker/volumes)
    if probe["docker_available"] and target_containers:
        c_paths: List[str] = []
        if raw_dir and not is_auto_dir:
            c_paths.extend(_expand_clinical_candidates(raw_dir))
        for std_p in DOCKER_IN_CONTAINER_CLINICAL_DIRS:
            if std_p not in c_paths:
                c_paths.append(std_p)

        # Check top candidates first (up to 10 containers so test stays snappy)
        for idx, cont in enumerate(target_containers[:10]):
            allow_find = bool(explicit_container) or cont["priority"] < len(_DOCKER_PRIORITY_KEYWORDS) or idx < 4
            chit = _probe_container_clinical_dirs(
                cli,
                cont["name"],
                c_paths,
                use_sudo_docker=use_sudo_docker,
                allow_find_fallback=allow_find,
            )
            if chit:
                cdir_hit = chit["path"].rstrip("/")
                is_backed_mount = False
                mount_rw = True
                matched_kind = "docker_container"
                for m in cont.get("mounts", []):
                    mdst = str(m.get("Destination") or "").strip().rstrip("/")
                    mtype = str(m.get("Type") or "").lower()
                    if mdst and (cdir_hit == mdst or cdir_hit.startswith(mdst + "/")):
                        if mtype in ("volume", "bind"):
                            is_backed_mount = True
                            matched_kind = "docker_volume" if mtype == "volume" else "docker_container"
                        mount_rw = bool(m.get("RW", True))
                        break
                return _result(
                    found=True,
                    kind=matched_kind,
                    host_dir=None,
                    container=cont["name"],
                    container_dir=chit["path"],
                    app_bytes=chit["app_bytes"],
                    fc_bytes=chit["fc_bytes"],
                    can_write_direct=(not use_sudo_docker) and mount_rw,
                    persistent=is_backed_mount,
                    display_target=f"Docker container {cont['name']}:{chit['path']}",
                )

    # 4. Last-resort check for standard host /var/www/bahmni_config/openmrs/apps/clinical
    fallback_hit = _probe_host_clinical_dirs(cli, [DEFAULT_CLINICAL_DIR], use_sudo=False)
    if not fallback_hit and use_sudo_fs:
        fallback_hit = _probe_host_clinical_dirs(cli, [DEFAULT_CLINICAL_DIR], use_sudo=True)
    if fallback_hit:
        return _result(
            found=True,
            kind="host_path",
            host_dir=fallback_hit["path"],
            app_bytes=fallback_hit["app_bytes"],
            fc_bytes=fallback_hit["fc_bytes"],
            can_write_direct=probe["is_root"] or fallback_hit["can_write_direct"],
            persistent=True,
            display_target=f"Ubuntu host path: {fallback_hit['path']}",
        )

    return _result(
        found=False,
        kind="not_found",
        display_target=raw_dir or DEFAULT_DOCKER_DIR,
    )


def _read_host_file_with_sudo_fallback(cli: _SSHClient, path: str, use_sudo: bool) -> Optional[str]:
    """Read a host file via SFTP first, falling back to `sudo cat` for root-owned Docker volumes."""
    try:
        content = cli.read_file(path)
        if content is not None:
            return content
    except Exception:
        pass
    if use_sudo:
        qpath = shlex.quote(path)
        rc, out, _ = cli.exec_privileged(f"if [ -f {qpath} ]; then cat {qpath}; else exit 44; fi", use_sudo=True)
        if rc == 0:
            return out
    return None


def _read_container_file(
    cli: _SSHClient,
    container: str,
    container_path: str,
    use_sudo_docker: bool,
) -> Optional[str]:
    """Read a file from inside a running Docker container (with `docker cp` fallback)."""
    qc = shlex.quote(container)
    qp = shlex.quote(container_path)
    rc, out, _ = cli.exec_privileged(
        f"docker exec {qc} sh -c {shlex.quote(f'if [ -f {qp} ]; then cat {qp}; else exit 44; fi')}",
        use_sudo=use_sudo_docker,
    )
    if rc == 0:
        return out
    if rc == 44:
        return None
    # Fallback for minimal containers without sh/cat: docker cp -> temp file -> cat
    tok = uuid.uuid4().hex[:8]
    tmp_f = f"/tmp/imnid_dcp_{tok}"
    cp_cmd = (
        f"docker cp {shlex.quote(f'{container}:{container_path}')} {shlex.quote(tmp_f)} >/dev/null 2>&1 "
        f"&& cat {shlex.quote(tmp_f)}; RC=$?; rm -f {shlex.quote(tmp_f)}; exit $RC"
    )
    rc2, out2, _ = cli.exec_privileged(cp_cmd, use_sudo=use_sudo_docker)
    if rc2 == 0:
        return out2
    return None


_PROXY_CACHE_CONTAINER_KEYWORDS: Tuple[str, ...] = (
    "proxy",
    "bahmni-web",
    "bahmni_web",
    "httpd",
    "apache",
    "nginx",
)
_IMNID_FC_MARKER = "IMNID_FORM_CONDITIONS_START"
_IMNID_SKIP_MARKER = "imnid_managed"


def _file_has_imnid_fc_marker(path: Optional[str]) -> bool:
    """Return True if a local `formConditions.js` file contains the IMNID merged block marker."""
    if not path or not os.path.isfile(path):
        return False
    try:
        with open(path, "r", encoding="utf-8-sig", errors="replace") as fh:
            return _IMNID_FC_MARKER in fh.read()
    except OSError:
        return False


def _file_has_imnid_skip_marker(path: Optional[str]) -> bool:
    """Return True if a local `skipLogics.json` file contains IMNID-managed rules."""
    if not path or not os.path.isfile(path):
        return False
    try:
        with open(path, "r", encoding="utf-8-sig", errors="replace") as fh:
            return _IMNID_SKIP_MARKER in fh.read()
    except OSError:
        return False


def _derive_skip_logics_path(clinical_dir: Optional[str]) -> Optional[str]:
    """Derive Ethiopia MoH `../logicsAndConditions/skipLogics.json` from a `.../openmrs/apps/clinical` path.

    Works for POSIX paths (`/opt/emr/config/openmrs/apps/clinical`) and Windows paths
    (`C:\\bahmni\\openmrs\\apps\\clinical`). Returns `None` if `clinical_dir` is empty or root.
    """
    raw = (clinical_dir or "").strip()
    if not raw:
        return None
    is_win = ("\\" in raw) and ("/" not in raw)
    sep = "\\" if is_win else "/"
    cleaned = raw.rstrip("\\/")
    if not cleaned or cleaned in ("/", "\\"):
        return None
    idx = cleaned.rfind(sep)
    if idx < 0:
        return None
    parent = cleaned[:idx]
    if not parent:
        return None
    return f"{parent}{sep}logicsAndConditions{sep}skipLogics.json"


def _match_proxy_cache_containers(containers_seen: List[str]) -> List[str]:
    """Select running Docker containers likely serving or caching `/bahmni_config` (proxy/web)."""
    out: List[str] = []
    for cname in (containers_seen or []):
        clean = (cname or "").strip()
        if not clean or clean in out:
            continue
        low = clean.lower()
        if any(kw in low for kw in _PROXY_CACHE_CONTAINER_KEYWORDS):
            out.append(clean)
    return out


def _flush_docker_proxy_caches(
    cli: _SSHClient,
    containers_seen: List[str],
    use_sudo_docker: bool,
) -> List[str]:
    """Clear Apache `mod_cache_disk` (`/var/cache/mod_proxy`) inside running Bahmni proxy/web containers.

    Bahmni's official `bahmni-proxy.conf` sets `CacheEnable disk /bahmni`,
    `CacheEnable disk /openmrs/ws/rest/v1/concept`, and `CacheIgnoreCacheControl On`
    with up to 24h expiry. Without clearing `/var/cache/mod_proxy/*`, browsers keep
    receiving stale `formConditions.js` and `app.json` even after Ctrl+Shift+R.
    Safe, zero-downtime operation (does not restart containers).
    """
    targets = _match_proxy_cache_containers(containers_seen)
    if not targets:
        return []
    inner = (
        "FLUSHED=0; "
        "for D in /var/cache/mod_proxy /var/cache/httpd/proxy; do "
        "if [ -d \"$D\" ]; then rm -rf \"$D\"/* 2>/dev/null || true; FLUSHED=1; fi; "
        "done; "
        "[ \"$FLUSHED\" = \"1\" ] && echo __IMNID_CACHE_OK__ || true"
    )
    q_inner = shlex.quote(inner)
    parts: List[str] = []
    for cname in targets:
        qc = shlex.quote(cname)
        parts.append(
            f"OUT=$(docker exec -u 0 {qc} sh -c {q_inner} 2>/dev/null "
            f"|| docker exec {qc} sh -c {q_inner} 2>/dev/null || true); "
            f"case \"$OUT\" in *__IMNID_CACHE_OK__*) printf 'CACHE_FLUSHED=%s\\n' {qc};; esac"
        )
    try:
        _, out, _ = cli.exec_privileged("; ".join(parts), use_sudo=use_sudo_docker)
    except Exception:
        return []
    flushed: List[str] = []
    for ln in (out or "").splitlines():
        if ln.startswith("CACHE_FLUSHED="):
            name = ln.split("=", 1)[1].strip()
            if name and name not in flushed:
                flushed.append(name)
    return flushed


def _build_centos_cache_flush_cmd() -> str:
    """Clear Apache mod_cache_disk cache on CentOS bare-metal if present (safe no-op otherwise)."""
    return (
        "for D in /var/cache/mod_proxy /var/cache/httpd/proxy; do "
        "if [ -d \"$D\" ]; then rm -rf \"$D\"/* 2>/dev/null || true; echo \"CACHE_FLUSHED=host:$D\"; fi; "
        "done"
    )


def _sync_shadow_docker_web_containers(
    cli: _SSHClient,
    tgt: Dict[str, Any],
    local_files: Dict[str, str],
    remote_backup_dir: str,
    token: str,
) -> List[str]:
    """If the live HTTP `/bahmni_config/.../formConditions.js` is still missing the IMNID marker
    after deploying to `host_dir` and flushing proxy cache, detect any running web container
    serving a separate/baked-in clinical config directory and sync the merged files into it."""
    use_sudo_docker = bool(tgt.get("use_sudo_docker"))
    already_container = tgt.get("container") if not tgt.get("host_dir") else None
    web_cands = [
        c for c in _match_proxy_cache_containers(tgt.get("containers_seen") or [])
        if c != already_container
    ]
    if not web_cands or not local_files:
        return []

    staged: Dict[str, str] = {}
    synced: List[str] = []
    try:
        for fn, lp in local_files.items():
            if lp and os.path.isfile(lp):
                tp = f"/tmp/imnid_websync_{token}_{fn}"
                cli.upload_file(lp, tp)
                staged[fn] = tp
        if not staged:
            return []

        for cname in web_cands:
            chit = _probe_container_clinical_dirs(
                cli,
                cname,
                list(DOCKER_IN_CONTAINER_CLINICAL_DIRS),
                use_sudo_docker=use_sudo_docker,
                allow_find_fallback=False,
            )
            if not chit or not chit.get("path"):
                continue
            cdir = chit["path"].rstrip("/")
            qc = shlex.quote(cname)
            # Only sync if this container's clinical formConditions.js or skipLogics.json is genuinely stale
            skip_cpath = _derive_skip_logics_path(cdir)
            check_parts = []
            if "formConditions.js" in staged:
                check_parts.append(
                    f"grep -q {_IMNID_FC_MARKER} {shlex.quote(cdir + '/formConditions.js')} 2>/dev/null && echo HAS_IMNID=1 || echo HAS_IMNID=0"
                )
            if "skipLogics.json" in staged and skip_cpath:
                check_parts.append(
                    f"grep -q {_IMNID_SKIP_MARKER} {shlex.quote(skip_cpath)} 2>/dev/null && echo HAS_SKIP_IMNID=1 || echo HAS_SKIP_IMNID=0"
                )
            if check_parts:
                check_cmd = f"docker exec {qc} sh -c " + shlex.quote("; ".join(check_parts))
                _, chk_out, _ = cli.exec_privileged(check_cmd, use_sudo=use_sudo_docker)
                fc_ok = ("formConditions.js" not in staged) or ("HAS_IMNID=1" in (chk_out or ""))
                skip_ok = ("skipLogics.json" not in staged) or ("HAS_SKIP_IMNID=1" in (chk_out or ""))
                if fc_ok and skip_ok:
                    continue

            sub_bdir = f"{remote_backup_dir}/web_{re.sub(r'[^A-Za-z0-9_.-]+', '_', cname)}"
            qsub = shlex.quote(sub_bdir)
            bk_cmds = [f"mkdir -p {qsub}"]
            cp_cmds: List[str] = []
            for fn, tp in staged.items():
                dest_cpath = skip_cpath if (fn == "skipLogics.json" and skip_cpath) else f"{cdir}/{fn}"
                bk_cmds.append(f"docker cp {shlex.quote(f'{cname}:{dest_cpath}')} {qsub}/{shlex.quote(fn)} 2>/dev/null || true")
                cp_cmds.append(
                    f"chmod 0644 {shlex.quote(tp)} 2>/dev/null || true; "
                    f"docker cp {shlex.quote(tp)} {shlex.quote(f'{cname}:{dest_cpath}')} "
                    f"&& (docker exec -u 0 {qc} chmod 0644 {shlex.quote(dest_cpath)} 2>/dev/null "
                    f"|| docker exec {qc} chmod 0644 {shlex.quote(dest_cpath)} 2>/dev/null || true)"
                )
            cli.exec_privileged("; ".join(bk_cmds), use_sudo=use_sudo_docker)
            rc_cp, _, _ = cli.exec_privileged(" && ".join(cp_cmds), use_sudo=use_sudo_docker)
            if rc_cp == 0:
                synced.append(f"{cname}:{cdir}")
    finally:
        if staged:
            try:
                cli.exec("rm -f " + " ".join(shlex.quote(tp) for tp in staged.values()))
            except Exception:
                pass
    return synced


def _build_docker_verify_curl_cmd(
    verify_base_url: Optional[str] = None,
    include_dashboard: bool = False,
    check_imnid_marker: bool = False,
    check_skip_logics: bool = False,
) -> str:
    """Build a shell snippet checking HTTP(S) reachability of `app.json`, `formConditions.js`,
    and optionally `dashboard.json`, `logicsAndConditions/skipLogics.json`, and live IMNID marker /
    implementation_config override status on CentOS or Ubuntu Docker."""
    candidate_bases: List[str] = []
    if verify_base_url:
        raw = verify_base_url.strip()
        if raw and "://" not in raw:
            raw = "https://" + raw
        parsed = urllib.parse.urlparse(raw)
        port_part = f":{parsed.port}" if parsed.port else ""
        if parsed.scheme in ("http", "https"):
            candidate_bases.append(f"{parsed.scheme}://localhost{port_part}/bahmni_config/openmrs/apps/clinical")
        alt = "http" if parsed.scheme == "https" else "https"
        if port_part:
            candidate_bases.append(f"{alt}://localhost{port_part}/bahmni_config/openmrs/apps/clinical")
    for std in (
        "https://localhost/bahmni_config/openmrs/apps/clinical",
        "http://localhost/bahmni_config/openmrs/apps/clinical",
    ):
        if std not in candidate_bases:
            candidate_bases.append(std)

    bases_list = " ".join(shlex.quote(b) for b in candidate_bases)
    dash_init = "HTTP_DASH=000; " if include_dashboard else ""
    dash_probe = (
        "C3=$(curl -sk --max-time 5 -o /dev/null -w '%{http_code}' \"$B/dashboard.json\" 2>/dev/null || echo 000); "
        if include_dashboard
        else ""
    )
    dash_set = "HTTP_DASH=$C3; " if include_dashboard else ""
    dash_echo = "echo HTTP_DASH=$HTTP_DASH; " if include_dashboard else ""

    skip_init = "HTTP_SKIP=000; HTTP_SKIP_IMNID=0; SKIP_TMP=/tmp/imnid_http_skip_$$.json; " if check_skip_logics else ""
    skip_probe = (
        "SB=\"${B%/clinical}/logicsAndConditions/skipLogics.json\"; "
        "C5=$(curl -sk --max-time 5 -o \"$SKIP_TMP\" -w '%{http_code}' \"$SB\" 2>/dev/null || echo 000); "
        "HTTP_SKIP=$C5; "
        f"if [ \"$C5\" = \"200\" ] && grep -q '{_IMNID_SKIP_MARKER}' \"$SKIP_TMP\" 2>/dev/null; then HTTP_SKIP_IMNID=1; fi; "
        if check_skip_logics
        else ""
    )
    skip_rm = "rm -f \"$SKIP_TMP\"; " if check_skip_logics else ""
    skip_echo = "echo HTTP_SKIP=$HTTP_SKIP; echo HTTP_SKIP_IMNID=$HTTP_SKIP_IMNID; " if check_skip_logics else ""

    if not check_imnid_marker and not check_skip_logics:
        return (
            "if command -v curl >/dev/null 2>&1; then "
            f"HTTP_APP=000; HTTP_FC=000; {dash_init}"
            f"for B in {bases_list}; do "
            "C1=$(curl -sk --max-time 5 -o /dev/null -w '%{http_code}' \"$B/app.json\" 2>/dev/null || echo 000); "
            "C2=$(curl -sk --max-time 5 -o /dev/null -w '%{http_code}' \"$B/formConditions.js\" 2>/dev/null || echo 000); "
            f"{dash_probe}"
            f"if [ \"$C1\" = \"200\" ] || [ \"$C2\" = \"200\" ]; then HTTP_APP=$C1; HTTP_FC=$C2; {dash_set}break; fi; "
            f"if [ \"$HTTP_APP\" = \"000\" ] && [ \"$C1\" != \"000\" ]; then HTTP_APP=$C1; HTTP_FC=$C2; {dash_set}fi; "
            "done; "
            f"echo HTTP_APP=$HTTP_APP; echo HTTP_FC=$HTTP_FC; {dash_echo}"
            "fi"
        )

    return (
        "if command -v curl >/dev/null 2>&1; then "
        f"HTTP_APP=000; HTTP_FC=000; HTTP_FC_IMNID=0; HTTP_IMPL_FC=000; HTTP_IMPL_FC_OVERRIDES=0; {dash_init}{skip_init}"
        "FC_TMP=/tmp/imnid_http_fc_$$.js; IMPL_TMP=/tmp/imnid_http_impl_$$.js; "
        f"for B in {bases_list}; do "
        "C1=$(curl -sk --max-time 5 -o /dev/null -w '%{http_code}' \"$B/app.json\" 2>/dev/null || echo 000); "
        "C2=$(curl -sk --max-time 5 -o \"$FC_TMP\" -w '%{http_code}' \"$B/formConditions.js\" 2>/dev/null || echo 000); "
        f"{dash_probe}"
        "if [ \"$C1\" = \"200\" ] || [ \"$C2\" = \"200\" ]; then "
        f"HTTP_APP=$C1; HTTP_FC=$C2; {dash_set}"
        f"if [ \"$C2\" = \"200\" ] && grep -q '{_IMNID_FC_MARKER}' \"$FC_TMP\" 2>/dev/null; then HTTP_FC_IMNID=1; fi; "
        "IB=\"${B%/bahmni_config/*}/implementation_config/openmrs/apps/clinical\"; "
        "C4=$(curl -sk --max-time 5 -o \"$IMPL_TMP\" -w '%{http_code}' \"$IB/formConditions.js\" 2>/dev/null || echo 000); "
        "HTTP_IMPL_FC=$C4; "
        "if [ \"$C4\" = \"200\" ] && grep -Eq 'FormConditions\\.rules[[:space:]]*=' \"$IMPL_TMP\" 2>/dev/null "
        f"&& ! grep -q '{_IMNID_FC_MARKER}' \"$IMPL_TMP\" 2>/dev/null; then HTTP_IMPL_FC_OVERRIDES=1; fi; "
        f"{skip_probe}"
        "break; fi; "
        f"if [ \"$HTTP_APP\" = \"000\" ] && [ \"$C1\" != \"000\" ]; then HTTP_APP=$C1; HTTP_FC=$C2; {dash_set}fi; "
        "done; "
        f"rm -f \"$FC_TMP\" \"$IMPL_TMP\"; {skip_rm}"
        f"echo HTTP_APP=$HTTP_APP; echo HTTP_FC=$HTTP_FC; echo HTTP_FC_IMNID=$HTTP_FC_IMNID; "
        f"echo HTTP_IMPL_FC=$HTTP_IMPL_FC; echo HTTP_IMPL_FC_OVERRIDES=$HTTP_IMPL_FC_OVERRIDES; {dash_echo}{skip_echo}"
        "fi"
    )


def _posix_json_check_cmd(qpath: str) -> str:
    """Validate a UTF-8 JSON file on Linux (CentOS 6/7/8, Ubuntu) even under `LANG=C`."""
    return (
        f"(LC_ALL=C.UTF-8 PYTHONIOENCODING=utf-8 python3 -m json.tool {qpath} >/dev/null 2>&1 "
        f"|| LC_ALL=en_US.UTF-8 PYTHONIOENCODING=utf-8 python3 -m json.tool {qpath} >/dev/null 2>&1 "
        f"|| PYTHONIOENCODING=utf-8 python -m json.tool {qpath} >/dev/null 2>&1 "
        f"|| jq empty {qpath} >/dev/null 2>&1)"
    )


def _posix_host_rollback(
    cli: _SSHClient,
    target_dir: str,
    backup_dir: str,
    files: List[str],
    use_sudo: bool,
    extra_file_targets: Optional[Dict[str, str]] = None,
) -> bool:
    """Restore backed-up files on a Linux host (CentOS or Ubuntu bind-mount/volume) after deploy/verify failure."""
    qdir = shlex.quote(target_dir)
    qbdir = shlex.quote(backup_dir)
    extra = extra_file_targets or {}
    cmds = []
    for fn in files:
        qfn = shlex.quote(fn)
        qdest = shlex.quote(extra[fn]) if fn in extra else f"{qdir}/{qfn}"
        cmds.append(
            f"if [ -f {qbdir}/{qfn} ]; then cat {qbdir}/{qfn} > {qdest}; "
            f"elif [ -f {qdest} ]; then rm -f {qdest}; fi"
        )
    if not cmds:
        return False
    try:
        rc, _, _ = cli.exec_privileged("; ".join(cmds), use_sudo=use_sudo)
        return rc == 0
    except Exception:
        return False


def _posix_container_rollback(
    cli: _SSHClient,
    container: str,
    container_dir: str,
    backup_dir: str,
    files: List[str],
    use_sudo_docker: bool,
    extra_file_targets: Optional[Dict[str, str]] = None,
) -> bool:
    """Restore backed-up files into a Docker container after deploy/verify failure."""
    qc = shlex.quote(container)
    qbdir = shlex.quote(backup_dir)
    extra = extra_file_targets or {}
    cmds = []
    for fn in files:
        qfn = shlex.quote(fn)
        dest_in_c = extra[fn] if fn in extra else f"{container_dir}/{fn}"
        cpath = f"{container}:{dest_in_c}"
        cmds.append(
            f"if [ -f {qbdir}/{qfn} ]; then "
            f"chmod 0644 {qbdir}/{qfn} 2>/dev/null || true; "
            f"docker cp {qbdir}/{qfn} {shlex.quote(cpath)} >/dev/null 2>&1 && "
            f"(docker exec -u 0 {qc} chmod 0644 {shlex.quote(dest_in_c)} 2>/dev/null || "
            f"docker exec {qc} chmod 0644 {shlex.quote(dest_in_c)} 2>/dev/null || true); "
            f"else docker exec -u 0 {qc} rm -f {shlex.quote(dest_in_c)} 2>/dev/null || true; fi"
        )
    if not cmds:
        return False
    try:
        rc, _, _ = cli.exec_privileged("; ".join(cmds), use_sudo=use_sudo_docker)
        return rc == 0
    except Exception:
        return False


def _test_ssh_connection_docker(
    host: str,
    username: str,
    password: str,
    port: int = 22,
    remote_clinical_dir: Optional[str] = None,
    docker_container: Optional[str] = None,
    timeout: int = 20,
) -> Dict[str, Any]:
    clean_host = parse_ssh_host(host)
    if not clean_host:
        raise ValueError("SSH host/IP is required.")
    if not (username or "").strip():
        raise ValueError("SSH username is required.")
    if not password:
        raise ValueError("SSH password is required.")

    with _SSHClient(clean_host, username.strip(), password, port=port, timeout=timeout) as cli:
        tgt = _discover_docker_target(
            cli,
            clean_host,
            remote_clinical_dir=remote_clinical_dir,
            docker_container=docker_container,
        )

    found = bool(tgt["found"])
    app_bytes = int(tgt["app_bytes"])
    fc_bytes = int(tgt["fc_bytes"])
    can_write_direct = bool(tgt["can_write_direct"])
    can_sudo = bool(tgt["can_sudo"])

    if not found:
        if not tgt["has_docker"]:
            detail = "Docker CLI was not found on this host, and no Bahmni clinical config folder was found."
        elif not tgt["docker_available"]:
            detail = (
                f"Docker is installed, but SSH user '{username.strip()}' cannot run 'docker ps' "
                "(add user to the 'docker' group or grant sudo privileges)."
            )
        else:
            seen = ", ".join(tgt["containers_seen"][:8]) or "none"
            detail = (
                f"Connected, but could not auto-locate openmrs/apps/clinical/app.json across Docker containers/mounts "
                f"(running containers: {seen}). Enter a host path or docker:<container>:<path> override."
            )
    else:
        perm_note = (
            ""
            if can_write_direct
            else (" (will deploy using sudo)." if can_sudo else " (WARNING: read-only user without sudo — cannot overwrite configs).")
        )
        persist_note = (
            ""
            if tgt["persistent"]
            else " [Note: in-container path without host volume mount]."
        )
        detail = (
            f"Detected {tgt['display_target']} — "
            f"app.json ({app_bytes if app_bytes >= 0 else 0} B), "
            f"formConditions.js ({fc_bytes if fc_bytes >= 0 else 0} B){perm_note or '.'}{persist_note}"
        )

    effective_dir = (
        tgt["host_dir"]
        or (f"docker:{tgt['container']}:{tgt['container_dir']}" if tgt["container"] and tgt["container_dir"] else (remote_clinical_dir or DEFAULT_DOCKER_DIR))
    )

    return {
        "ok": True,
        "deployment_type": "docker",
        "target_kind": tgt["kind"],
        "host": clean_host,
        "port": int(port or 22),
        "username": username.strip(),
        "remote_hostname": tgt["remote_hostname"],
        "remote_clinical_dir": effective_dir,
        "docker_container": tgt["container"],
        "container_dir": tgt["container_dir"],
        "persistent": tgt["persistent"],
        "display_target": tgt["display_target"],
        "containers_seen": tgt["containers_seen"],
        "dir_exists": found,
        "can_write_direct": can_write_direct,
        "can_sudo": can_sudo,
        "app_json_exists": app_bytes >= 0,
        "app_json_bytes": app_bytes if app_bytes >= 0 else 0,
        "form_conditions_exists": fc_bytes >= 0,
        "form_conditions_bytes": fc_bytes if fc_bytes >= 0 else 0,
        "message": f"Connected to {tgt['remote_hostname']} ({clean_host}:{port}) [Ubuntu Docker]. {detail}",
    }


_LAST_FETCHED_SKIP_LOGICS = threading.local()


def pop_fetched_skip_logics() -> Optional[str]:
    """Return and clear any Ethiopia MoH `skipLogics.json` read during the most recent `fetch_configs_via_ssh` call."""
    val = getattr(_LAST_FETCHED_SKIP_LOGICS, "text", None)
    _LAST_FETCHED_SKIP_LOGICS.text = None
    return val


def _set_fetched_skip_logics(text: Optional[str]) -> None:
    _LAST_FETCHED_SKIP_LOGICS.text = _validate_skip_logics_text(text)


def _fetch_configs_via_ssh_docker(
    host: str,
    username: str,
    password: str,
    port: int = 22,
    remote_clinical_dir: Optional[str] = None,
    docker_container: Optional[str] = None,
    timeout: int = 25,
) -> Tuple[Optional[str], Optional[str], List[str]]:
    clean_host = parse_ssh_host(host)
    warnings: List[str] = []
    _set_fetched_skip_logics(None)

    with _SSHClient(clean_host, username.strip(), password, port=port, timeout=timeout) as cli:
        tgt = _discover_docker_target(
            cli,
            clean_host,
            remote_clinical_dir=remote_clinical_dir,
            docker_container=docker_container,
        )
        if not tgt["found"]:
            seen = ", ".join(tgt["containers_seen"][:8]) or "none"
            warnings.append(
                f"Could not locate Bahmni clinical configs on Docker host {clean_host} "
                f"(containers seen: {seen})."
            )
            return None, None, warnings

        if tgt["host_dir"]:
            hdir = tgt["host_dir"]
            use_sudo = bool(tgt["use_sudo_fs"] or (not tgt["is_root"] and tgt["can_sudo"]))
            app_text = _read_host_file_with_sudo_fallback(cli, f"{hdir}/app.json", use_sudo=use_sudo)
            if app_text is None:
                warnings.append(f"app.json not found at {hdir}/app.json on {clean_host}")
            fc_text = _read_host_file_with_sudo_fallback(cli, f"{hdir}/formConditions.js", use_sudo=use_sudo)
            if fc_text is None:
                warnings.append(f"formConditions.js not found at {hdir}/formConditions.js on {clean_host}")
            skip_p = _derive_skip_logics_path(hdir)
            if skip_p:
                _set_fetched_skip_logics(_read_host_file_with_sudo_fallback(cli, skip_p, use_sudo=use_sudo))
            return app_text, fc_text, warnings

        cname = tgt["container"]
        cdir = tgt["container_dir"]
        assert cname and cdir
        app_text = _read_container_file(cli, cname, f"{cdir}/app.json", use_sudo_docker=tgt["use_sudo_docker"])
        if app_text is None:
            warnings.append(f"app.json not found at {cname}:{cdir}/app.json on {clean_host}")
        fc_text = _read_container_file(cli, cname, f"{cdir}/formConditions.js", use_sudo_docker=tgt["use_sudo_docker"])
        if fc_text is None:
            warnings.append(f"formConditions.js not found at {cname}:{cdir}/formConditions.js on {clean_host}")
        skip_p = _derive_skip_logics_path(cdir)
        if skip_p:
            _set_fetched_skip_logics(_read_container_file(cli, cname, skip_p, use_sudo_docker=tgt["use_sudo_docker"]))
        return app_text, fc_text, warnings


def _deploy_configs_via_ssh_docker(
    host: str,
    username: str,
    password: str,
    merged_app_path: Optional[str] = None,
    merged_fc_path: Optional[str] = None,
    port: int = 22,
    remote_clinical_dir: Optional[str] = None,
    docker_container: Optional[str] = None,
    verify_base_url: Optional[str] = None,
    timeout: int = 30,
    merged_skip_logics_path: Optional[str] = None,
) -> Dict[str, Any]:
    """Back up existing Ubuntu Docker Bahmni configs, deploy merged files safely, and verify."""
    clean_host = parse_ssh_host(host)
    if not clean_host:
        raise ValueError("SSH host/IP is required.")
    if not merged_app_path and not merged_fc_path and not merged_skip_logics_path:
        raise ValueError("No merged config files to deploy.")

    # Pre-validate local merged app.json, formConditions.js & optional skipLogics.json before touching remote server
    _validate_local_deploy_files({
        "app.json": merged_app_path,
        "formConditions.js": merged_fc_path,
        "skipLogics.json": merged_skip_logics_path,
    })

    ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    token = uuid.uuid4().hex[:8]
    backup_dir_expr = f"$HOME/bahmni_config_backup_{ts}"
    deployed_files: List[str] = []

    with _SSHClient(clean_host, username.strip(), password, port=port, timeout=timeout) as cli:
        tgt = _discover_docker_target(
            cli,
            clean_host,
            remote_clinical_dir=remote_clinical_dir,
            docker_container=docker_container,
        )
        if not tgt["found"]:
            seen = ", ".join(tgt["containers_seen"][:8]) or "none"
            raise RuntimeError(
                f"Could not locate Bahmni clinical config directory on Ubuntu Docker server {clean_host} "
                f"(running containers: {seen}). Provide a Remote Clinical Dir or Docker Container override."
            )

        # Resolve user's real HOME backup directory on the Ubuntu host
        rc_b, out_b, err_b = cli.exec(f"BDIR={backup_dir_expr}; mkdir -p \"$BDIR\" && echo BACKUP_DIR=$BDIR")
        if rc_b != 0:
            raise RuntimeError(f"Failed to create host backup directory on {clean_host}: {(err_b or out_b).strip()}")
        remote_backup_dir = f"~/bahmni_config_backup_{ts}"
        for ln in out_b.splitlines():
            if ln.startswith("BACKUP_DIR="):
                remote_backup_dir = ln.split("=", 1)[1].strip()
        qbdir = shlex.quote(remote_backup_dir)

        tmp_app = f"/tmp/imnid_deploy_{token}_app.json"
        tmp_fc = f"/tmp/imnid_deploy_{token}_formConditions.js"
        tmp_skip = f"/tmp/imnid_deploy_{token}_skipLogics.json"
        if merged_app_path and os.path.isfile(merged_app_path):
            cli.upload_file(merged_app_path, tmp_app)
            deployed_files.append("app.json")
        if merged_fc_path and os.path.isfile(merged_fc_path):
            cli.upload_file(merged_fc_path, tmp_fc)
            deployed_files.append("formConditions.js")
        if merged_skip_logics_path and os.path.isfile(merged_skip_logics_path):
            cli.upload_file(merged_skip_logics_path, tmp_skip)
            deployed_files.append("skipLogics.json")

        used_sudo = False
        persistence_warning = ""
        fc_has_imnid_marker = _file_has_imnid_fc_marker(merged_fc_path)
        skip_has_imnid_marker = _file_has_imnid_skip_marker(merged_skip_logics_path)
        verify_curl = _build_docker_verify_curl_cmd(
            verify_base_url,
            check_imnid_marker=fc_has_imnid_marker,
            check_skip_logics=("skipLogics.json" in deployed_files),
        )
        proxy_cache_flushed: List[str] = []
        synced_web_containers: List[str] = []
        rm_tmps_cmd = (
            f"rm -f {shlex.quote(tmp_app)} {shlex.quote(tmp_fc)}"
            + (f" {shlex.quote(tmp_skip)}" if "skipLogics.json" in deployed_files else "")
        )

        if tgt["host_dir"]:
            # Host bind-mount or Docker named volume: backup + in-place write preserves inode for mounts!
            hdir = tgt["host_dir"]
            qhdir = shlex.quote(hdir)
            used_sudo = (not tgt["is_root"]) and (not tgt["can_write_direct"])
            skip_host_path = _derive_skip_logics_path(hdir) if "skipLogics.json" in deployed_files else None
            extra_rb = {"skipLogics.json": skip_host_path} if skip_host_path else None

            backup_parts = [
                f"[ -f {qhdir}/app.json ] && cp -p {qhdir}/app.json {qbdir}/app.json 2>/dev/null || true",
                f"[ -f {qhdir}/formConditions.js ] && cp -p {qhdir}/formConditions.js {qbdir}/formConditions.js 2>/dev/null || true",
            ]
            if skip_host_path:
                qskip = shlex.quote(skip_host_path)
                backup_parts.append(f"[ -f {qskip} ] && cp -p {qskip} {qbdir}/skipLogics.json 2>/dev/null || true")
            cli.exec_privileged("; ".join(backup_parts), use_sudo=used_sudo)

            install_cmds: List[str] = []
            if "app.json" in deployed_files:
                install_cmds.append(
                    f"if [ -f {qhdir}/app.json ]; then cat {shlex.quote(tmp_app)} > {qhdir}/app.json; "
                    f"else cp {shlex.quote(tmp_app)} {qhdir}/app.json && chmod 0644 {qhdir}/app.json; fi"
                )
            if "formConditions.js" in deployed_files:
                install_cmds.append(
                    f"if [ -f {qhdir}/formConditions.js ]; then cat {shlex.quote(tmp_fc)} > {qhdir}/formConditions.js; "
                    f"else cp {shlex.quote(tmp_fc)} {qhdir}/formConditions.js && chmod 0644 {qhdir}/formConditions.js && "
                    f"(chown --reference={qhdir}/app.json {qhdir}/formConditions.js 2>/dev/null || chown --reference={qhdir} {qhdir}/formConditions.js 2>/dev/null || true); fi"
                )
            if skip_host_path:
                qskip = shlex.quote(skip_host_path)
                qskip_dir = shlex.quote(os.path.dirname(skip_host_path))
                install_cmds.append(
                    f"if [ -f {qskip} ]; then cat {shlex.quote(tmp_skip)} > {qskip}; "
                    f"else mkdir -p {qskip_dir} && cp {shlex.quote(tmp_skip)} {qskip} && chmod 0644 {qskip} && "
                    f"(chown --reference={qhdir}/app.json {qskip} 2>/dev/null || chown --reference={qhdir} {qskip} 2>/dev/null || true); fi"
                )
            install_cmds.append(rm_tmps_cmd)
            rc_inst, out_inst, err_inst = cli.exec_privileged(" && ".join(install_cmds), use_sudo=used_sudo)
            if rc_inst != 0:
                rolled = _posix_host_rollback(
                    cli, hdir, remote_backup_dir, deployed_files, use_sudo=used_sudo, extra_file_targets=extra_rb
                )
                try:
                    cli.exec(rm_tmps_cmd)
                except Exception:
                    pass
                hint = (
                    f" Ensure SSH user '{username.strip()}' has sudo privileges or write access to {hdir}."
                    if used_sudo
                    else ""
                )
                rb_note = " Automatic rollback restored original files." if rolled else ""
                raise RuntimeError(
                    f"Ubuntu Docker config deployment failed (exit {rc_inst}): {(err_inst or out_inst).strip()}.{hint}{rb_note}"
                )

            # Clear Apache mod_cache_disk (/var/cache/mod_proxy) inside proxy/web containers so browsers
            # immediately receive the updated configs instead of stale cached copies.
            proxy_cache_flushed = _flush_docker_proxy_caches(
                cli, tgt.get("containers_seen") or [], use_sudo_docker=bool(tgt.get("use_sudo_docker"))
            )

            verify_cmds = [
                f"ls -la {qhdir}/app.json {qhdir}/formConditions.js 2>/dev/null || true",
                f"{_posix_json_check_cmd(f'{qhdir}/app.json')} && echo JSON_VALID=1 || echo JSON_VALID=0",
            ]
            if skip_host_path:
                qskip = shlex.quote(skip_host_path)
                verify_cmds.append(f"{_posix_json_check_cmd(qskip)} && echo SKIP_JSON_VALID=1 || echo SKIP_JSON_VALID=0")
            verify_cmds.append(verify_curl)
            rc2, out2, err2 = cli.exec_privileged("; ".join(verify_cmds), use_sudo=used_sudo)
            if rc2 != 0 and "JSON_VALID=" not in out2:
                rolled = _posix_host_rollback(
                    cli, hdir, remote_backup_dir, deployed_files, use_sudo=used_sudo, extra_file_targets=extra_rb
                )
                rb_note = " Automatic rollback restored original files." if rolled else ""
                raise RuntimeError(f"Remote verification failed (exit {rc2}): {(err2 or out2).strip()}.{rb_note}")
            if "app.json" in deployed_files and "JSON_VALID=1" not in out2:
                rolled = _posix_host_rollback(
                    cli, hdir, remote_backup_dir, deployed_files, use_sudo=used_sudo, extra_file_targets=extra_rb
                )
                rb_note = " Automatic rollback restored original files." if rolled else ""
                raise RuntimeError(
                    f"Deployed app.json failed JSON validation on {clean_host}. "
                    f"Original backup is preserved at {remote_backup_dir}.{rb_note}"
                )
            if skip_host_path and "SKIP_JSON_VALID=1" not in out2:
                rolled = _posix_host_rollback(
                    cli, hdir, remote_backup_dir, deployed_files, use_sudo=used_sudo, extra_file_targets=extra_rb
                )
                rb_note = " Automatic rollback restored original files." if rolled else ""
                raise RuntimeError(
                    f"Deployed skipLogics.json failed JSON validation on {clean_host}. "
                    f"Original backup is preserved at {remote_backup_dir}.{rb_note}"
                )
            effective_dir = hdir
        else:
            # In-container fallback via docker cp
            cname = tgt["container"]
            cdir = tgt["container_dir"]
            assert cname and cdir
            used_sudo = bool(tgt["use_sudo_docker"])
            qc = shlex.quote(cname)
            skip_cpath = _derive_skip_logics_path(cdir) if "skipLogics.json" in deployed_files else None
            extra_rb = {"skipLogics.json": skip_cpath} if skip_cpath else None

            backup_parts = [
                f"docker cp {shlex.quote(f'{cname}:{cdir}/app.json')} {qbdir}/app.json 2>/dev/null || true",
                f"docker cp {shlex.quote(f'{cname}:{cdir}/formConditions.js')} {qbdir}/formConditions.js 2>/dev/null || true",
            ]
            if skip_cpath:
                backup_parts.append(
                    f"docker cp {shlex.quote(f'{cname}:{skip_cpath}')} {qbdir}/skipLogics.json 2>/dev/null || true"
                )
            cli.exec_privileged("; ".join(backup_parts), use_sudo=used_sudo)

            install_cmds = []
            if "app.json" in deployed_files:
                install_cmds.append(
                    f"chmod 0644 {shlex.quote(tmp_app)} 2>/dev/null || true; "
                    f"docker cp {shlex.quote(tmp_app)} {shlex.quote(f'{cname}:{cdir}/app.json')} "
                    f"&& (docker exec -u 0 {qc} chmod 0644 {shlex.quote(f'{cdir}/app.json')} 2>/dev/null "
                    f"|| docker exec {qc} chmod 0644 {shlex.quote(f'{cdir}/app.json')} 2>/dev/null || true)"
                )
            if "formConditions.js" in deployed_files:
                install_cmds.append(
                    f"chmod 0644 {shlex.quote(tmp_fc)} 2>/dev/null || true; "
                    f"docker cp {shlex.quote(tmp_fc)} {shlex.quote(f'{cname}:{cdir}/formConditions.js')} "
                    f"&& (docker exec -u 0 {qc} chmod 0644 {shlex.quote(f'{cdir}/formConditions.js')} 2>/dev/null "
                    f"|| docker exec {qc} chmod 0644 {shlex.quote(f'{cdir}/formConditions.js')} 2>/dev/null || true)"
                )
            if skip_cpath:
                install_cmds.append(
                    f"chmod 0644 {shlex.quote(tmp_skip)} 2>/dev/null || true; "
                    f"docker cp {shlex.quote(tmp_skip)} {shlex.quote(f'{cname}:{skip_cpath}')} "
                    f"&& (docker exec -u 0 {qc} chmod 0644 {shlex.quote(skip_cpath)} 2>/dev/null "
                    f"|| docker exec {qc} chmod 0644 {shlex.quote(skip_cpath)} 2>/dev/null || true)"
                )
            install_cmds.append(rm_tmps_cmd)
            rc_inst, out_inst, err_inst = cli.exec_privileged(" && ".join(install_cmds), use_sudo=used_sudo)
            if rc_inst != 0:
                rolled = _posix_container_rollback(
                    cli, cname, cdir, remote_backup_dir, deployed_files, use_sudo_docker=used_sudo, extra_file_targets=extra_rb
                )
                try:
                    cli.exec(rm_tmps_cmd)
                except Exception:
                    pass
                rb_note = " Automatic rollback restored original files." if rolled else ""
                raise RuntimeError(
                    f"Docker container deployment ('docker cp') failed (exit {rc_inst}): {(err_inst or out_inst).strip()}.{rb_note}"
                )

            proxy_cache_flushed = _flush_docker_proxy_caches(
                cli, tgt.get("containers_seen") or [], use_sudo_docker=bool(tgt.get("use_sudo_docker"))
            )

            # Verify JSON inside host by reading back from container into /tmp check
            vtmp = f"/tmp/imnid_verify_{token}_app.json"
            vtmp_skip = f"/tmp/imnid_verify_{token}_skipLogics.json"
            verify_cmds = [
                f"docker exec {qc} ls -la {shlex.quote(f'{cdir}/app.json')} {shlex.quote(f'{cdir}/formConditions.js')} 2>/dev/null || true",
                (
                    f"if docker cp {shlex.quote(f'{cname}:{cdir}/app.json')} {shlex.quote(vtmp)} >/dev/null 2>&1; then "
                    f"{_posix_json_check_cmd(shlex.quote(vtmp))} "
                    f"&& echo JSON_VALID=1 || echo JSON_VALID=0; rm -f {shlex.quote(vtmp)}; else echo JSON_VALID=0; fi"
                ),
            ]
            if skip_cpath:
                verify_cmds.append(
                    f"if docker cp {shlex.quote(f'{cname}:{skip_cpath}')} {shlex.quote(vtmp_skip)} >/dev/null 2>&1; then "
                    f"{_posix_json_check_cmd(shlex.quote(vtmp_skip))} "
                    f"&& echo SKIP_JSON_VALID=1 || echo SKIP_JSON_VALID=0; rm -f {shlex.quote(vtmp_skip)}; else echo SKIP_JSON_VALID=0; fi"
                )
            verify_cmds.append(verify_curl)
            rc2, out2, err2 = cli.exec_privileged("; ".join(verify_cmds), use_sudo=used_sudo)
            if rc2 != 0 and "JSON_VALID=" not in out2:
                rolled = _posix_container_rollback(
                    cli, cname, cdir, remote_backup_dir, deployed_files, use_sudo_docker=used_sudo, extra_file_targets=extra_rb
                )
                rb_note = " Automatic rollback restored original files." if rolled else ""
                raise RuntimeError(f"Docker container verification failed (exit {rc2}): {(err2 or out2).strip()}.{rb_note}")
            if "app.json" in deployed_files and "JSON_VALID=1" not in out2:
                rolled = _posix_container_rollback(
                    cli, cname, cdir, remote_backup_dir, deployed_files, use_sudo_docker=used_sudo, extra_file_targets=extra_rb
                )
                rb_note = " Automatic rollback restored original files." if rolled else ""
                raise RuntimeError(
                    f"Deployed app.json failed JSON validation on {clean_host}. "
                    f"Original backup is preserved at {remote_backup_dir}.{rb_note}"
                )
            if skip_cpath and "SKIP_JSON_VALID=1" not in out2:
                rolled = _posix_container_rollback(
                    cli, cname, cdir, remote_backup_dir, deployed_files, use_sudo_docker=used_sudo, extra_file_targets=extra_rb
                )
                rb_note = " Automatic rollback restored original files." if rolled else ""
                raise RuntimeError(
                    f"Deployed skipLogics.json failed JSON validation on {clean_host}. "
                    f"Original backup is preserved at {remote_backup_dir}.{rb_note}"
                )
            effective_dir = f"docker:{cname}:{cdir}"
            if not tgt["persistent"]:
                persistence_warning = (
                    f"Deployed directly into container '{cname}' ({cdir}) because no host bind-mount or named volume "
                    "was detected. Changes take effect immediately, but recreating this container without a volume would reset them."
                )

        # Self-healing check: if live HTTP formConditions.js or skipLogics.json returned 200
        # WITHOUT its IMNID marker even after flushing proxy caches, the web container
        # (e.g. bahmni-web) is serving a separate/baked-in copy instead of the discovered host mount.
        # Sync our merged files into that web container, re-flush proxy cache, and re-verify HTTP.
        fc_stale = fc_has_imnid_marker and "HTTP_FC=200" in out2 and "HTTP_FC_IMNID=0" in out2
        skip_stale = skip_has_imnid_marker and "HTTP_SKIP=200" in out2 and "HTTP_SKIP_IMNID=0" in out2
        if fc_stale or skip_stale:
            local_sync_map: Dict[str, str] = {}
            if merged_app_path and os.path.isfile(merged_app_path):
                local_sync_map["app.json"] = merged_app_path
            if merged_fc_path and os.path.isfile(merged_fc_path):
                local_sync_map["formConditions.js"] = merged_fc_path
            if merged_skip_logics_path and os.path.isfile(merged_skip_logics_path):
                local_sync_map["skipLogics.json"] = merged_skip_logics_path
            synced_web_containers = _sync_shadow_docker_web_containers(
                cli, tgt, local_sync_map, remote_backup_dir, token
            )
            if synced_web_containers:
                extra_flushed = _flush_docker_proxy_caches(
                    cli, tgt.get("containers_seen") or [], use_sudo_docker=bool(tgt.get("use_sudo_docker"))
                )
                for fc_name in extra_flushed:
                    if fc_name not in proxy_cache_flushed:
                        proxy_cache_flushed.append(fc_name)
                _, out_recheck, _ = cli.exec_privileged(verify_curl, use_sudo=used_sudo)
                if out_recheck:
                    out2 = out2.rstrip() + "\n" + out_recheck

    kv: Dict[str, str] = {}
    ls_lines: List[str] = []
    for ln in out2.splitlines():
        if ln.startswith((
            "JSON_VALID=",
            "SKIP_JSON_VALID=",
            "HTTP_APP=",
            "HTTP_FC=",
            "HTTP_FC_IMNID=",
            "HTTP_SKIP=",
            "HTTP_SKIP_IMNID=",
            "HTTP_IMPL_FC=",
            "HTTP_IMPL_FC_OVERRIDES=",
        )):
            k, v = ln.split("=", 1)
            kv[k.strip()] = v.strip()
        elif ln.strip():
            ls_lines.append(ln.strip())

    json_valid = (kv.get("JSON_VALID") == "1") if "app.json" in deployed_files else (kv.get("SKIP_JSON_VALID") == "1")
    if "app.json" in deployed_files and kv.get("JSON_VALID") != "1":
        raise RuntimeError(
            f"Deployed app.json failed JSON validation on {clean_host}. "
            f"Original backup is preserved at {remote_backup_dir}."
        )
    if "skipLogics.json" in deployed_files and kv.get("SKIP_JSON_VALID") != "1":
        raise RuntimeError(
            f"Deployed skipLogics.json failed JSON validation on {clean_host}. "
            f"Original backup is preserved at {remote_backup_dir}."
        )

    http_fc_imnid_verified: Optional[bool] = None
    if "HTTP_FC_IMNID" in kv:
        http_fc_imnid_verified = kv.get("HTTP_FC_IMNID") == "1"
    http_skip_imnid_verified: Optional[bool] = None
    if "HTTP_SKIP_IMNID" in kv:
        http_skip_imnid_verified = kv.get("HTTP_SKIP_IMNID") == "1"

    fc_warnings: List[str] = []
    if fc_has_imnid_marker and kv.get("HTTP_FC") == "200" and http_fc_imnid_verified is False:
        fc_warnings.append(
            "Live HTTP /bahmni_config/openmrs/apps/clinical/formConditions.js returned HTTP 200 "
            "but did NOT contain IMNID_FORM_CONDITIONS_START. Another container, volume, or reverse-proxy "
            "cache may still be serving an older copy of formConditions.js."
        )
    if skip_has_imnid_marker and kv.get("HTTP_SKIP") == "200" and http_skip_imnid_verified is False:
        fc_warnings.append(
            "Live HTTP /bahmni_config/openmrs/apps/logicsAndConditions/skipLogics.json returned HTTP 200 "
            "but did NOT contain IMNID-managed rules. Another container, volume, or reverse-proxy "
            "cache may still be serving an older copy of skipLogics.json."
        )
    if kv.get("HTTP_IMPL_FC_OVERRIDES") == "1":
        fc_warnings.append(
            "Server also serves /implementation_config/openmrs/apps/clinical/formConditions.js which "
            "reassigns Bahmni.ConceptSet.FormConditions.rules after /bahmni_config loads and may hide IMNID skip patterns."
        )
    fc_verification_warning = " ".join(fc_warnings)

    return {
        "ok": True,
        "deployment_type": "docker",
        "target_kind": tgt["kind"],
        "docker_container": tgt["container"],
        "container_dir": tgt["container_dir"],
        "persistent": tgt["persistent"],
        "persistence_warning": persistence_warning,
        "display_target": tgt["display_target"],
        "host": clean_host,
        "port": int(port or 22),
        "remote_clinical_dir": effective_dir,
        "remote_backup_dir": remote_backup_dir,
        "deployed_files": deployed_files,
        "used_sudo": used_sudo,
        "json_valid": json_valid,
        "http_app_status": kv.get("HTTP_APP", ""),
        "http_fc_status": kv.get("HTTP_FC", ""),
        "http_fc_imnid_verified": http_fc_imnid_verified,
        "http_skip_status": kv.get("HTTP_SKIP", ""),
        "http_skip_imnid_verified": http_skip_imnid_verified,
        "proxy_cache_flushed": proxy_cache_flushed,
        "synced_web_containers": synced_web_containers,
        "fc_verification_warning": fc_verification_warning,
        "ls_output": "\n".join(ls_lines),
    }


# ---------------------------------------------------------------------------
# Generic Windows Docker Desktop SSH auto-discovery, fetch, backup & deploy
# (Used ONLY when deployment_type == 'windows_docker'; CentOS bare-metal and
#  Ubuntu Docker code paths remain completely untouched.)
# ---------------------------------------------------------------------------
def _encode_powershell(script: str) -> str:
    """Encode a PowerShell script as UTF-16LE Base64 for `powershell -EncodedCommand`.

    Works identically whether the Windows OpenSSH default shell is cmd.exe,
    Windows PowerShell, or PowerShell 7 (pwsh), with zero shell-escaping issues.
    """
    return base64.b64encode(script.encode("utf-16-le")).decode("ascii")


def _ps_quote(value: str) -> str:
    """Single-quote a string safely for PowerShell."""
    return "'" + str(value or "").replace("'", "''") + "'"


def _exec_powershell(cli: _SSHClient, script: str) -> Tuple[int, str, str]:
    """Run a PowerShell script on a Windows OpenSSH host via `-EncodedCommand`.

    Automatically switches to a temporary `.ps1` file uploaded via SFTP/local copy whenever
    the encoded command line would exceed `cmd.exe`'s 8,191-character limit (threshold: 7,600 chars).
    """
    encoded = _encode_powershell(script)
    cmd = f"powershell -NoProfile -NonInteractive -ExecutionPolicy Bypass -EncodedCommand {encoded}"
    if len(cmd) > 7600 and hasattr(cli, "upload_file"):
        ps_name = f"imnid_ps_{uuid.uuid4().hex[:10]}.ps1"
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".ps1", delete=False) as tf:
            tf.write(script)
            local_ps = tf.name
        try:
            cli.upload_file(local_ps, ps_name)
        finally:
            try:
                os.unlink(local_ps)
            except OSError:
                pass
        wrapper = (
            f"$n={_ps_quote(ps_name)};$p=$null;"
            "foreach($r in @($env:USERPROFILE,(Get-Location).Path,$env:TEMP)){"
            "if($r){$c=Join-Path $r $n;if(Test-Path -LiteralPath $c -PathType Leaf){$p=$c;break}}};"
            "if(-not $p){throw \"Script not found: $n\"};"
            "try{& $p;$ec=$LASTEXITCODE}finally{Remove-Item -LiteralPath $p -Force -ErrorAction SilentlyContinue};"
            "if($ec){exit $ec}"
        )
        encoded = _encode_powershell(wrapper)
        cmd = f"powershell -NoProfile -NonInteractive -ExecutionPolicy Bypass -EncodedCommand {encoded}"
    rc, out, err = cli.exec(cmd)
    if rc != 0 and ("not recognized" in (err + out).lower() or "not found" in (err + out).lower()):
        pwsh_cmd = f"pwsh -NoProfile -NonInteractive -EncodedCommand {encoded}"
        rc2, out2, err2 = cli.exec(pwsh_cmd)
        if rc2 == 0 or ("not found" not in (err2 + out2).lower() and "not recognized" not in (err2 + out2).lower()):
            return rc2, out2, err2
    return rc, out, err


def _is_linux_shell_fallback(rc: int, out: str, err: str) -> bool:
    """Detect if the SSH endpoint is actually a POSIX/WSL2 Linux shell (no powershell.exe)."""
    if rc == 0:
        return False
    combined = (err + "\n" + out).lower()
    return rc == 127 or ("powershell" in combined and ("not found" in combined or "no such file" in combined))


def _validate_local_deploy_files(files_map: Dict[str, Optional[str]]) -> None:
    """Pre-validate local JSON and JS config files BEFORE touching any live Bahmni server.

    Ensures a malformed app.json, dashboard.json, or formConditions.js is rejected locally
    before any remote server file is ever opened or modified.
    """
    from backend.modules.concepts.bahmni_config_merger import validate_js_syntax

    for fname, local_path in files_map.items():
        if not local_path or not os.path.isfile(local_path):
            continue
        low = str(fname).lower()
        if low.endswith(".json"):
            try:
                with open(local_path, "r", encoding="utf-8-sig") as fh:
                    parsed = json.load(fh)
                if low.endswith("skiplogics.json"):
                    if not isinstance(parsed, list):
                        raise ValueError("root JSON value must be an array")
                elif not isinstance(parsed, dict):
                    raise ValueError("root JSON value must be an object")
            except Exception as exc:
                raise ValueError(f"Merged {fname} failed local JSON validation (server not modified): {exc}")
        elif low.endswith(".js"):
            js_err = validate_js_syntax(local_path)
            if js_err:
                raise ValueError(
                    f"Merged {fname} failed local JavaScript syntax validation (server not modified): {js_err}"
                )


def _ps_json_validator_fn() -> str:
    """Compact PowerShell helper `Test-ImnidJson($p)` that validates strict UTF-8 JSON on both
    Windows PowerShell 5.1 (.NET Framework) and PowerShell 7+ (.NET Core) WITHOUT falsely failing
    on valid OpenMRS conceptSetUI keys that differ only by case (e.g. 'Temperature' vs 'temperature')."""
    return (
        "function Test-ImnidJson([string]$p){if(!(Test-Path -Lit $p -PathType Leaf)){return $false};"
        "try{$b=[IO.File]::ReadAllBytes($p);if(!$b.Length){return $false};"
        "$t=[Text.UTF8Encoding]::new($false).GetString($b).TrimStart([char]0xFEFF);"
        "if([Type]::GetType('System.Text.Json.JsonDocument, System.Text.Json')){$d=[System.Text.Json.JsonDocument]::Parse($t);$ok=($d.RootElement.ValueKind -eq 1);$d.Dispose();return $ok};"
        "Add-Type -Assembly System.Runtime.Serialization -EA Stop;"
        "$r=[Runtime.Serialization.Json.JsonReaderWriterFactory]::CreateJsonReader([Text.Encoding]::UTF8.GetBytes($t),[Xml.XmlDictionaryReaderQuotas]::Max);"
        "try{while($r.Read()){}}finally{$r.Close()};return $t.TrimStart().StartsWith('{')}catch{return $false}}"
    )


def _ps_resolve_stage_fn() -> str:
    """Resolve an SFTP-uploaded staging file across %USERPROFILE%, current SFTP/SSH dir, or %TEMP%."""
    return (
        "function Resolve-ImnidStage([string]$n){"
        "foreach($r in @($env:USERPROFILE,(gl).Path,$env:TEMP)){"
        "if($r){$c=Join-Path $r $n;if(Test-Path -Lit $c -PathType Leaf){return $c}}};"
        "throw \"Staged file '$n' missing.\"}"
    )


def _normalize_windows_host_path(raw_path: Optional[str]) -> str:
    """Normalize Windows paths passed via URL or Docker Desktop mount metadata.

    Handles:
      - `/C:/bahmni-config/openmrs/apps/clinical` -> `C:\\bahmni-config\\openmrs\\apps\\clinical`
      - `/run/desktop/mnt/host/c/bahmni-config` -> `C:\\bahmni-config`
      - `/run/desktop/mnt/host/wsl/Ubuntu/home/...` -> `\\\\wsl.localhost\\Ubuntu\\home\\...`
      - `/host_mnt/c/bahmni-config` -> `C:\\bahmni-config`
      - `/c/bahmni-config` -> `C:\\bahmni-config`
      - `\\\\wsl.localhost\\Ubuntu\\...` / `\\\\wsl$\\Ubuntu\\...` -> preserved UNC path
      - `C:\\bahmni-config\\openmrs\\apps\\clinical` -> unchanged (trailing slashes trimmed)
    """
    s = (raw_path or "").strip()
    if not s:
        return ""
    # Preserve Windows UNC paths (including \\wsl.localhost\<distro>\... and \\wsl$\<distro>\...)
    if s.startswith("\\\\") or s.startswith("//"):
        unc = "\\\\" + s.lstrip("\\/").replace("/", "\\")
        unc = "\\\\" + re.sub(r"\\{2,}", r"\\", unc[2:])
        return unc.rstrip("\\")
    m_wsl = re.match(r"^/run/desktop/mnt/host/wsl/([^/]+)(/.*)?$", s, re.I)
    if m_wsl:
        distro = m_wsl.group(1)
        rest = (m_wsl.group(2) or "").replace("/", "\\")
        return f"\\\\wsl.localhost\\{distro}{rest}".rstrip("\\")
    if re.match(r"^/[A-Za-z]:", s):
        s = s[1:]
    for pat in (
        r"^/run/desktop/mnt/host/([A-Za-z])(/.*)?$",
        r"^/host_mnt/([A-Za-z])(/.*)?$",
        r"^/mnt/([A-Za-z])(/.*)?$",
        r"^/([A-Za-z])(/.*)$",
    ):
        m = re.match(pat, s)
        if m:
            drive = m.group(1).upper()
            rest = (m.group(2) or "").replace("/", "\\")
            s = f"{drive}:{rest}" if rest else f"{drive}:\\"
            break
    if re.match(r"^[A-Za-z]:", s):
        s = s[0].upper() + s[1:].replace("/", "\\")
        s = re.sub(r"\\{2,}", r"\\", s)
        if len(s) > 3:
            s = s.rstrip("\\")
    return s


def _is_windows_filesystem_path(path: str) -> bool:
    """True if path is a Windows drive path (C:\\...) or UNC path (\\\\server\\share\\...)."""
    s = (path or "").strip()
    return bool(re.match(r"^[A-Za-z]:[\\/]", s) or s.startswith("\\\\"))


def _windows_find_docker_ps_snippet() -> str:
    """PowerShell snippet that resolves Docker Desktop CLI (`docker.exe`) into `$dockerExe`."""
    return (
        "$dockerExe=$null;$c=Get-Command docker -EA SilentlyContinue;if($c){$dockerExe=$c.Source}"
        "else{foreach($k in @((Join-Path $env:ProgramFiles 'Docker\\Docker\\resources\\bin\\docker.exe'),'C:\\Program Files\\Docker\\Docker\\resources\\bin\\docker.exe')){"
        "if($k -and (Test-Path -LiteralPath $k)){$dockerExe=$k;break}}}"
    )


def _discover_windows_docker_target(
    cli: _SSHClient,
    remote_clinical_dir: Optional[str] = None,
    docker_container: Optional[str] = None,
) -> Dict[str, Any]:
    """Auto-discover Bahmni clinical configs on a Windows host running Docker Desktop over OpenSSH.

    Discovery priority:
      1. Explicit Windows host path (e.g. `C:\\bahmni-config\\openmrs\\apps\\clinical`) or
         explicit `docker:<container>[:<path>]`.
      2. Running Docker containers via `docker ps` + `docker inspect`:
         a. Writable Windows host bind mount (translates `/run/desktop/mnt/host/c/...`, `/host_mnt/c/...`, `C:\\...`).
         b. Named Docker volume mounted into container (persistent via `docker cp`).
         c. In-container clinical dir fallback (works immediately via `docker cp`; emits persistence warning).
      3. Common Windows host directories (`C:\\bahmni-config\\...`, `C:\\bahmni_config\\...`).
    """
    raw_spec = (remote_clinical_dir or "").strip()
    spec_container, spec_cdir = parse_docker_remote_spec(raw_spec)
    explicit_container = (docker_container or "").strip() or spec_container

    is_auto = (
        not raw_spec
        or raw_spec.lower() in ("auto", "/auto", "docker", "/docker", "windows_docker", "/windows_docker")
        or bool(spec_container)
        or raw_spec == DEFAULT_CLINICAL_DIR
    )
    explicit_host_dir = "" if is_auto else _normalize_windows_host_path(raw_spec)

    # Probe host info & Docker availability in one PowerShell round-trip
    probe_ps = (
        "$ErrorActionPreference = 'SilentlyContinue'\n"
        + _windows_find_docker_ps_snippet() + "\n"
        "$isWin = [bool]($env:OS -eq 'Windows_NT' -or ($null -ne $IsWindows -and $IsWindows))\n"
        "$res = [ordered]@{\n"
        "  is_windows = $isWin\n"
        "  hostname = $env:COMPUTERNAME\n"
        "  user = $env:USERNAME\n"
        "  home = $env:USERPROFILE\n"
        "  docker_ok = $false\n"
        "  containers = @()\n"
        "}\n"
        "if ($dockerExe) {\n"
        "  $lines = & $dockerExe ps --format '{{.Names}}|{{.Image}}|{{.Ports}}' 2>$null\n"
        "  if ($LASTEXITCODE -eq 0) {\n"
        "    $res.docker_ok = $true\n"
        "    foreach ($ln in $lines) { if ($ln -and $ln.Trim()) { $res.containers += $ln.Trim() } }\n"
        "  }\n"
        "}\n"
        "Write-Output ($res | ConvertTo-Json -Compress -Depth 4)\n"
    )
    rc, out, err = _exec_powershell(cli, probe_ps)
    if _is_linux_shell_fallback(rc, out, err):
        return {"linux_fallback": True}
    if rc != 0:
        raise RuntimeError(f"Windows SSH PowerShell probe failed (exit {rc}): {(err or out).strip()}")

    probe_json_line = ""
    for ln in reversed(out.splitlines()):
        s = ln.strip()
        if s.startswith("{") and s.endswith("}"):
            probe_json_line = s
            break
    try:
        probe = json.loads(probe_json_line) if probe_json_line else {}
    except json.JSONDecodeError:
        probe = {}

    # Guard against Linux PowerShell (`pwsh`) installed inside Ubuntu/WSL2 SSH endpoints
    if probe.get("is_windows") is False and not probe.get("home") and not probe.get("hostname"):
        return {"linux_fallback": True}

    hostname = str(probe.get("hostname") or cli.host)
    docker_ok = bool(probe.get("docker_ok"))
    raw_containers = probe.get("containers") or []
    if isinstance(raw_containers, str):
        raw_containers = [raw_containers] if raw_containers.strip() else []

    containers: List[Tuple[str, str, str]] = []
    for ln in raw_containers:
        parts = str(ln).split("|", 2)
        if parts and parts[0].strip():
            containers.append((
                parts[0].strip(),
                parts[1].strip() if len(parts) > 1 else "",
                parts[2].strip() if len(parts) > 2 else "",
            ))
    containers.sort(key=lambda t: (_docker_priority_score(t[0], t[1]), t[0]))

    def _probe_win_host_dir(base_dir: str, allow_empty: bool = False) -> Optional[Dict[str, Any]]:
        norm_base = _normalize_windows_host_path(base_dir)
        if not norm_base or not _is_windows_filesystem_path(norm_base):
            return None
        low_b = norm_base.lower()
        # Check specific clinical subdirectories BEFORE the bare mount root so bind mounts like
        # `C:\bahmni-docker\bahmni-config` resolve to `...\openmrs\apps\clinical` rather than
        # exiting early on the parent directory!
        cands: List[str] = []
        if not low_b.endswith("\\openmrs\\apps\\clinical"):
            cands.append(norm_base.rstrip("\\") + "\\openmrs\\apps\\clinical")
            cands.append(norm_base.rstrip("\\") + "\\bahmni_config\\openmrs\\apps\\clinical")
            cands.append(norm_base.rstrip("\\") + "\\bahmni-config\\openmrs\\apps\\clinical")
        cands.append(norm_base)
        ps_cands = ", ".join(_ps_quote(c) for c in cands)
        allow_empty_ps = "$true" if allow_empty else "$false"
        chk_ps = (
            "$ErrorActionPreference = 'SilentlyContinue'\n"
            f"$cands = @({ps_cands})\n"
            f"$allowEmpty = {allow_empty_ps}\n"
            "$best = $null; $firstDir = $null\n"
            "foreach ($d in $cands) {\n"
            "  if (Test-Path -LiteralPath $d -PathType Container) {\n"
            "    $appPath = Join-Path $d 'app.json'\n"
            "    $fcPath = Join-Path $d 'formConditions.js'\n"
            "    $appBytes = if (Test-Path -LiteralPath $appPath -PathType Leaf) { (Get-Item -LiteralPath $appPath).Length } else { -1 }\n"
            "    $fcBytes = if (Test-Path -LiteralPath $fcPath -PathType Leaf) { (Get-Item -LiteralPath $fcPath).Length } else { -1 }\n"
            "    $hasCfg = ($appBytes -ge 0 -or $fcBytes -ge 0)\n"
            "    if (-not $hasCfg -and (-not $allowEmpty -or $null -ne $firstDir)) { continue }\n"
            "    $writable = $false\n"
            "    try {\n"
            "      $tf = Join-Path $d ('.imnid_wtest_' + [guid]::NewGuid().ToString('N'))\n"
            "      [IO.File]::WriteAllText($tf, '')\n"
            "      Remove-Item -LiteralPath $tf -Force -ErrorAction SilentlyContinue\n"
            "      $writable = $true\n"
            "      if ($appBytes -ge 0 -and ((Get-Item -LiteralPath $appPath).Attributes -band [IO.FileAttributes]::ReadOnly)) { $writable = $false }\n"
            "    } catch { $writable = $false }\n"
            "    $obj = [ordered]@{ found = $true; dir = $d; app_bytes = $appBytes; fc_bytes = $fcBytes; writable = $writable }\n"
            "    if ($hasCfg) { $best = $obj; break }\n"
            "    if ($null -eq $firstDir) { $firstDir = $obj }\n"
            "  }\n"
            "}\n"
            "$pick = if ($null -ne $best) { $best } elseif ($allowEmpty -and $null -ne $firstDir) { $firstDir } else { $null }\n"
            "if ($null -ne $pick) { Write-Output ($pick | ConvertTo-Json -Compress) }\n"
            "else { Write-Output '{\"found\":false}' }\n"
        )
        rc_d, out_d, _ = _exec_powershell(cli, chk_ps)
        if rc_d != 0:
            return None
        for ln in reversed(out_d.splitlines()):
            s = ln.strip()
            if s.startswith("{") and s.endswith("}"):
                try:
                    info = json.loads(s)
                    if info.get("found"):
                        return {
                            "dir": str(info.get("dir") or norm_base),
                            "app_bytes": int(info.get("app_bytes", -1)),
                            "fc_bytes": int(info.get("fc_bytes", -1)),
                            "writable": bool(info.get("writable", False)),
                        }
                except (ValueError, TypeError):
                    pass
                break
        return None

    def _probe_win_container_dir(cname: str, candidate_dirs: List[str]) -> Optional[Tuple[str, int, int]]:
        dirs_ps = ", ".join(_ps_quote(d) for d in candidate_dirs)
        # Use a SINGLE-QUOTED PowerShell template + .Replace() so POSIX `$(wc -c < ...)` is NEVER
        # parsed as a PowerShell subexpression (which previously caused a fatal `<` ParserError).
        chk_ps = (
            "$ErrorActionPreference='SilentlyContinue'\n"
            + _windows_find_docker_ps_snippet() + "\n"
            f"$cname={_ps_quote(cname)};$dirs=@({dirs_ps})\n"
            "function Parse-Hit($o){$h='';$a=-1;$f=-1;foreach($l in $o){"
            "if($l -like 'HIT=*'){$h=$l.Substring(4).Trim()}"
            "elseif($l -like 'APP_BYTES=*'){[void][int]::TryParse($l.Substring(10).Trim(),[ref]$a)}"
            "elseif($l -like 'FC_BYTES=*'){[void][int]::TryParse($l.Substring(9).Trim(),[ref]$f)}};"
            "if($h){Write-Output(@{hit=$h;app_bytes=$a;fc_bytes=$f}|ConvertTo-Json -Compress);exit 0}}\n"
            "$tpl='d=\"__DIR__\";if [ -d \"$d\" ] && ([ -f \"$d/app.json\" ] || [ -f \"$d/formConditions.js\" ]);then "
            "echo \"HIT=$d\";[ -f \"$d/app.json\" ] && echo \"APP_BYTES=$(wc -c < \"$d/app.json\"|tr -d \" \")\" || echo APP_BYTES=-1;"
            "[ -f \"$d/formConditions.js\" ] && echo \"FC_BYTES=$(wc -c < \"$d/formConditions.js\"|tr -d \" \")\" || echo FC_BYTES=-1;fi'\n"
            "foreach($d in $dirs){$o=& $dockerExe exec $cname sh -c ($tpl.Replace('__DIR__',$d)) 2>$null;if($LASTEXITCODE -eq 0 -and ($o -join \"`n\") -match 'HIT='){Parse-Hit $o}}\n"
            "$fc='p=$(find /usr/local/apache2/htdocs /var/www /etc/bahmni /bahmni_config /openmrs /opt -maxdepth 6 -path \"*/openmrs/apps/clinical/app.json\" 2>/dev/null|head -n 1);"
            "if [ -n \"$p\" ];then d=$(dirname \"$p\");echo \"HIT=$d\";echo \"APP_BYTES=$(wc -c < \"$d/app.json\"|tr -d \" \")\";"
            "[ -f \"$d/formConditions.js\" ] && echo \"FC_BYTES=$(wc -c < \"$d/formConditions.js\"|tr -d \" \")\" || echo FC_BYTES=-1;fi'\n"
            "$o2=& $dockerExe exec $cname sh -c $fc 2>$null;if($LASTEXITCODE -eq 0 -and ($o2 -join \"`n\") -match 'HIT='){Parse-Hit $o2}\n"
            "Write-Output '{}'\n"
        )
        rc_c, out_c, _ = _exec_powershell(cli, chk_ps)
        if rc_c != 0:
            return None
        for ln in reversed(out_c.splitlines()):
            s = ln.strip()
            if s.startswith("{") and s.endswith("}"):
                try:
                    info = json.loads(s)
                    if info.get("hit"):
                        return str(info["hit"]), int(info.get("app_bytes", -1)), int(info.get("fc_bytes", -1))
                except (ValueError, TypeError):
                    pass
                break
        return None

    # 1. Explicit Windows host path override
    if explicit_host_dir:
        hinfo = _probe_win_host_dir(explicit_host_dir, allow_empty=True)
        if hinfo:
            return {
                "found": True,
                "kind": "windows_host",
                "host_dir": hinfo["dir"],
                "container": explicit_container,
                "container_dir": None,
                "persistent": True,
                "can_write": hinfo["writable"],
                "app_bytes": hinfo["app_bytes"],
                "fc_bytes": hinfo["fc_bytes"],
                "hostname": hostname,
                "docker_ok": docker_ok,
                "containers": [c[0] for c in containers],
                "display_target": hinfo["dir"],
                "notes": [],
            }
        return {
            "found": False,
            "kind": "windows_host",
            "host_dir": explicit_host_dir,
            "container": explicit_container,
            "container_dir": None,
            "persistent": True,
            "can_write": False,
            "app_bytes": -1,
            "fc_bytes": -1,
            "hostname": hostname,
            "docker_ok": docker_ok,
            "containers": [c[0] for c in containers],
            "display_target": explicit_host_dir,
            "notes": [f"Explicit Windows directory '{explicit_host_dir}' was not found on {hostname}."],
        }

    notes: List[str] = []

    # 2. Docker Desktop container & mount auto-discovery
    if docker_ok and containers:
        scan_containers = containers
        if explicit_container:
            matched = [c for c in containers if c[0] == explicit_container or explicit_container.lower() in c[0].lower()]
            if not matched:
                return {
                    "found": False,
                    "kind": "windows_docker_container",
                    "host_dir": None,
                    "container": explicit_container,
                    "container_dir": spec_cdir,
                    "persistent": False,
                    "can_write": False,
                    "app_bytes": -1,
                    "fc_bytes": -1,
                    "hostname": hostname,
                    "docker_ok": True,
                    "containers": [c[0] for c in containers],
                    "display_target": f"docker:{explicit_container}",
                    "notes": [
                        f"Docker container '{explicit_container}' is not running on {hostname}. "
                        f"Running containers: {', '.join(c[0] for c in containers[:10])}"
                    ],
                }
            scan_containers = matched

        in_container_fallback: Optional[Dict[str, Any]] = None

        for cname, cimg, _cports in scan_containers:
            # Inspect mounts natively via PowerShell ConvertFrom-Json
            insp_ps = (
                "$ErrorActionPreference = 'SilentlyContinue'\n"
                + _windows_find_docker_ps_snippet() + "\n"
                f"$raw = & $dockerExe inspect {_ps_quote(cname)} 2>$null\n"
                "if ($LASTEXITCODE -eq 0 -and $raw) {\n"
                "  $obj = ($raw -join \"`n\") | ConvertFrom-Json\n"
                "  $mounts = @()\n"
                "  foreach ($m in $obj[0].Mounts) {\n"
                "    $mounts += [ordered]@{ type = [string]$m.Type; source = [string]$m.Source; dest = [string]$m.Destination; rw = [bool]$m.RW; name = [string]$m.Name }\n"
                "  }\n"
                "  Write-Output (@{ mounts = $mounts } | ConvertTo-Json -Compress -Depth 4)\n"
                "} else { Write-Output '{\"mounts\":[]}' }\n"
            )
            rc_i, out_i, _ = _exec_powershell(cli, insp_ps)
            mounts: List[Dict[str, Any]] = []
            if rc_i == 0:
                for ln in reversed(out_i.splitlines()):
                    s = ln.strip()
                    if s.startswith("{") and s.endswith("}"):
                        try:
                            parsed_m = json.loads(s).get("mounts") or []
                            if isinstance(parsed_m, dict):
                                parsed_m = [parsed_m]
                            mounts = parsed_m
                        except ValueError:
                            pass
                        break

            # 2a. Prefer writable Windows host bind mounts
            named_volume_dests: List[Tuple[str, str, bool]] = []
            wsl_bind_dests: List[Tuple[str, str, bool]] = []
            for m in mounts:
                mtype = str(m.get("type") or "").lower()
                msrc = str(m.get("source") or "").strip()
                mdst = str(m.get("dest") or "").strip().rstrip("/")
                mrw = bool(m.get("rw", True))
                mname = str(m.get("name") or "").strip()
                if not mdst:
                    continue
                if mtype == "bind" and msrc:
                    win_src = _normalize_windows_host_path(msrc)
                    if _is_windows_filesystem_path(win_src):
                        hinfo = _probe_win_host_dir(win_src)
                        if hinfo and (hinfo["app_bytes"] >= 0 or hinfo["fc_bytes"] >= 0):
                            if not mrw:
                                notes.append(
                                    f"Container '{cname}' mounts '{hinfo['dir']}' as read-only (:ro) inside container, "
                                    "editing Windows host path directly so changes persist."
                                )
                            return {
                                "found": True,
                                "kind": "windows_bind_mount",
                                "host_dir": hinfo["dir"],
                                "container": cname,
                                "container_dir": mdst,
                                "persistent": True,
                                "can_write": hinfo["writable"],
                                "app_bytes": hinfo["app_bytes"],
                                "fc_bytes": hinfo["fc_bytes"],
                                "hostname": hostname,
                                "docker_ok": True,
                                "containers": [c[0] for c in containers],
                                "display_target": f"{hinfo['dir']} (Windows bind mount of {cname})",
                                "notes": notes,
                            }
                    # Bind mount resides inside WSL2 Linux filesystem (e.g. /home/ubuntu/bahmni-config)
                    # or wasn't directly readable via Windows path -> track destination for Step 2b.
                    wsl_bind_dests.append((mdst, msrc, mrw))
                elif mtype == "volume":
                    named_volume_dests.append((mdst, mname, mrw))

            # 2b. Check inside container (persistent if inside a named Docker volume or WSL2 bind mount, else ephemeral fallback)
            cand_dirs = [spec_cdir] if spec_cdir else list(DOCKER_IN_CONTAINER_CLINICAL_DIRS)
            for mdst, _mname, _mrw in (named_volume_dests + wsl_bind_dests):
                if mdst.lower().endswith("/openmrs/apps/clinical"):
                    cand_dirs.insert(0, mdst)
                elif any(k in mdst.lower() for k in ("bahmni_config", "bahmni-config", "config", "htdocs", "www")):
                    cand_dirs.insert(0, mdst + "/openmrs/apps/clinical")
                    cand_dirs.insert(1, mdst + "/bahmni_config/openmrs/apps/clinical")
            # Deduplicate preserving priority
            seen_d: set = set()
            uniq_dirs = [d for d in cand_dirs if d and not (d in seen_d or seen_d.add(d))]

            cprobe = _probe_win_container_dir(cname, uniq_dirs)
            if cprobe:
                hit_dir, ab, fb = cprobe
                matched_vol = None
                for mdst, mname, mrw in named_volume_dests:
                    if hit_dir == mdst or hit_dir.startswith(mdst.rstrip("/") + "/"):
                        matched_vol = (mdst, mname, mrw)
                        break
                if matched_vol is not None:
                    vol_name = matched_vol[1] or matched_vol[0]
                    return {
                        "found": True,
                        "kind": "windows_docker_volume",
                        "host_dir": None,
                        "container": cname,
                        "container_dir": hit_dir,
                        "persistent": True,
                        "can_write": bool(matched_vol[2]),
                        "app_bytes": ab,
                        "fc_bytes": fb,
                        "hostname": hostname,
                        "docker_ok": True,
                        "containers": [c[0] for c in containers],
                        "display_target": f"docker:{cname}:{hit_dir} (Docker volume '{vol_name}')",
                        "notes": notes,
                    }
                matched_wsl_bind = None
                for mdst, msrc, mrw in wsl_bind_dests:
                    if hit_dir == mdst or hit_dir.startswith(mdst.rstrip("/") + "/"):
                        matched_wsl_bind = (mdst, msrc, mrw)
                        break
                if matched_wsl_bind is not None:
                    wsl_notes = list(notes)
                    if not matched_wsl_bind[2]:
                        wsl_notes.append(
                            f"Container '{cname}' mounts WSL2 path '{matched_wsl_bind[1]}' as read-only (:ro). "
                            "Make the mount read-write (:rw) or connect via Ubuntu Docker SSH to edit the WSL2 path directly."
                        )
                    return {
                        "found": True,
                        "kind": "windows_docker_volume",
                        "host_dir": None,
                        "container": cname,
                        "container_dir": hit_dir,
                        "persistent": True,
                        "can_write": bool(matched_wsl_bind[2]),
                        "app_bytes": ab,
                        "fc_bytes": fb,
                        "hostname": hostname,
                        "docker_ok": True,
                        "containers": [c[0] for c in containers],
                        "display_target": f"docker:{cname}:{hit_dir} (WSL2 bind mount '{matched_wsl_bind[1]}')",
                        "notes": wsl_notes,
                    }
                if in_container_fallback is None:
                    in_container_fallback = {
                        "found": True,
                        "kind": "windows_docker_container",
                        "host_dir": None,
                        "container": cname,
                        "container_dir": hit_dir,
                        "persistent": False,
                        "can_write": True,
                        "app_bytes": ab,
                        "fc_bytes": fb,
                        "hostname": hostname,
                        "docker_ok": True,
                        "containers": [c[0] for c in containers],
                        "display_target": f"docker:{cname}:{hit_dir} (in-container on Windows Docker)",
                        "notes": notes + [
                            f"No Windows host bind-mount or named volume detected for '{cname}:{hit_dir}'. "
                            "Files will be copied into the running container via 'docker cp' "
                            "(takes effect immediately, but recreating the container without a volume would reset it)."
                        ],
                    }

        if in_container_fallback is not None:
            return in_container_fallback

    # 3. Fallback: common Windows host clinical config directories
    for fallback_win in (
        "C:\\bahmni-docker\\bahmni-config\\openmrs\\apps\\clinical",
        "C:\\bahmni-config\\openmrs\\apps\\clinical",
        "C:\\bahmni_config\\openmrs\\apps\\clinical",
    ):
        hinfo = _probe_win_host_dir(fallback_win)
        if hinfo and (hinfo["app_bytes"] >= 0 or hinfo["fc_bytes"] >= 0):
            return {
                "found": True,
                "kind": "windows_host",
                "host_dir": hinfo["dir"],
                "container": None,
                "container_dir": None,
                "persistent": True,
                "can_write": hinfo["writable"],
                "app_bytes": hinfo["app_bytes"],
                "fc_bytes": hinfo["fc_bytes"],
                "hostname": hostname,
                "docker_ok": docker_ok,
                "containers": [c[0] for c in containers],
                "display_target": hinfo["dir"],
                "notes": notes,
            }

    if not docker_ok:
        notes.append(
            "Docker Desktop CLI ('docker.exe') was not reachable or Docker Desktop is not running for this Windows user. "
            "Ensure Docker Desktop is running, switch to 'Ubuntu (Docker)' if running native Docker Engine inside WSL2 Ubuntu, "
            "or enter the explicit Windows host path (e.g. C:\\bahmni-config\\openmrs\\apps\\clinical)."
        )
    elif not containers:
        notes.append(f"Docker Desktop is reachable on {hostname}, but no running containers were found.")
    else:
        notes.append(
            f"Scanned {len(containers)} running container(s) on {hostname} ({', '.join(c[0] for c in containers[:8])}) "
            "but could not locate openmrs/apps/clinical/app.json. Specify the Windows host path or container name."
        )

    return {
        "found": False,
        "kind": "windows_docker",
        "host_dir": None,
        "container": explicit_container,
        "container_dir": spec_cdir,
        "persistent": False,
        "can_write": False,
        "app_bytes": -1,
        "fc_bytes": -1,
        "hostname": hostname,
        "docker_ok": docker_ok,
        "containers": [c[0] for c in containers],
        "display_target": raw_spec or "auto",
        "notes": notes,
    }


class _LocalWindowsClient:
    """Direct local Windows PowerShell/Docker transport when IMNID Hub runs on the same
    Windows host as Docker Desktop (`localhost` / `127.0.0.1` / `::1`).

    Implements the same minimal interface used by the Windows Docker helpers
    (`host`, `username`, `exec`, `upload_file`), avoiding any need for Windows
    OpenSSH Server or a Windows login password.
    """

    def __init__(self, host: str = "127.0.0.1", username: str = "", timeout: int = 25) -> None:
        self.host = host or "127.0.0.1"
        self.username = (username or "").strip() or os.environ.get("USERNAME", "") or "local"
        self.timeout = int(timeout or 25)

    def __enter__(self) -> "_LocalWindowsClient":
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        return None

    def exec(self, command: str, get_pty: bool = False) -> Tuple[int, str, str]:
        args = command.split()
        if not args:
            return 1, "", "Empty command"
        if args[0].lower() == "powershell" and not shutil.which("powershell") and not shutil.which("powershell.exe"):
            sys_ps = os.path.join(
                os.environ.get("SystemRoot", r"C:\Windows"),
                "System32",
                "WindowsPowerShell",
                "v1.0",
                "powershell.exe",
            )
            if os.path.isfile(sys_ps):
                args[0] = sys_ps
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            proc = subprocess.run(
                args,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=self.timeout,
                creationflags=creationflags,
            )
            return proc.returncode, proc.stdout or "", proc.stderr or ""
        except FileNotFoundError as exc:
            return 127, "", f"{args[0]}: not found ({exc})"
        except subprocess.TimeoutExpired:
            raise RuntimeError(f"Local Windows PowerShell command timed out after {self.timeout}s.")

    def upload_file(self, local_path: str, remote_path: str) -> None:
        home_dir = os.environ.get("USERPROFILE") or os.path.expanduser("~")
        dest_path = remote_path if os.path.isabs(remote_path) else os.path.join(home_dir, remote_path)
        if os.path.abspath(local_path) != os.path.abspath(dest_path):
            shutil.copy2(local_path, dest_path)


def _open_windows_docker_client(
    clean_host: str,
    username: str,
    password: str,
    port: int,
    timeout: int,
    local_mode: bool,
):
    if local_mode:
        return _LocalWindowsClient(host=clean_host, username=username, timeout=timeout)
    return _SSHClient(clean_host, username, password, port=port, timeout=timeout)


def _test_ssh_connection_windows_docker(
    host: str,
    username: str,
    password: str,
    port: int = 22,
    remote_clinical_dir: Optional[str] = None,
    docker_container: Optional[str] = None,
    timeout: int = 20,
) -> Dict[str, Any]:
    clean_host = parse_ssh_host(host)
    if not clean_host:
        raise ValueError("SSH host/IP is required.")
    local_mode = is_local_windows_docker(clean_host, "windows_docker")
    if not local_mode:
        if not (username or "").strip():
            raise ValueError("SSH username is required.")
        if not password:
            raise ValueError("SSH password is required.")

    eff_user = (username or "").strip() or (os.environ.get("USERNAME", "") or "local" if local_mode else "")
    with _open_windows_docker_client(clean_host, eff_user, password, port=port, timeout=timeout, local_mode=local_mode) as cli:
        tgt = _discover_windows_docker_target(
            cli,
            remote_clinical_dir=remote_clinical_dir,
            docker_container=docker_container,
        )

    if tgt.get("linux_fallback"):
        if local_mode:
            raise RuntimeError("Local PowerShell executable (powershell.exe / pwsh) was not found on this Windows machine.")
        res = _test_ssh_connection_docker(
            host=host,
            username=username,
            password=password,
            port=port,
            remote_clinical_dir=remote_clinical_dir,
            docker_container=docker_container,
            timeout=timeout,
        )
        res["deployment_type"] = "windows_docker"
        return res

    app_b = tgt["app_bytes"]
    fc_b = tgt["fc_bytes"]
    found = bool(tgt["found"])
    note_suffix = (" " + " ".join(tgt["notes"])) if tgt.get("notes") else ""

    if found:
        effective_dir = (
            tgt["host_dir"]
            if tgt["kind"] in ("windows_bind_mount", "windows_host") and tgt.get("host_dir")
            else f"docker:{tgt['container']}:{tgt['container_dir']}"
        )
        if local_mode:
            msg = (
                f"Connected locally to Windows Docker host {tgt['hostname']} (direct local mode — no SSH required). "
                f"Discovered {tgt['display_target']} with app.json ({app_b if app_b >= 0 else 'missing'} B) "
                f"and formConditions.js ({fc_b if fc_b >= 0 else 'missing'} B).{note_suffix}"
            )
        else:
            msg = (
                f"Connected to Windows Docker host {tgt['hostname']} ({clean_host}:{port}). "
                f"Discovered {tgt['display_target']} with app.json ({app_b if app_b >= 0 else 'missing'} B) "
                f"and formConditions.js ({fc_b if fc_b >= 0 else 'missing'} B).{note_suffix}"
            )
    else:
        effective_dir = tgt.get("display_target") or (remote_clinical_dir or "auto")
        if local_mode:
            msg = (
                f"Connected locally to Windows host {tgt['hostname']} (direct local mode), "
                f"but Bahmni clinical configs were not located.{note_suffix}"
            )
        else:
            msg = (
                f"SSH login succeeded on Windows host {tgt['hostname']} ({clean_host}:{port}), "
                f"but Bahmni clinical configs were not located.{note_suffix}"
            )

    return {
        "ok": True,
        "deployment_type": "windows_docker",
        "transport": "local_windows" if local_mode else "ssh",
        "target_kind": tgt["kind"],
        "docker_container": tgt["container"],
        "container_dir": tgt["container_dir"],
        "persistent": tgt["persistent"],
        "display_target": tgt["display_target"],
        "containers": tgt.get("containers", []),
        "host": clean_host,
        "port": int(port or 22),
        "username": eff_user,
        "remote_hostname": tgt["hostname"],
        "remote_clinical_dir": effective_dir,
        "dir_exists": found,
        "can_write_direct": bool(tgt["can_write"]),
        "can_sudo": False,
        "app_json_exists": app_b >= 0,
        "app_json_bytes": app_b if app_b >= 0 else 0,
        "form_conditions_exists": fc_b >= 0,
        "form_conditions_bytes": fc_b if fc_b >= 0 else 0,
        "message": msg.strip(),
    }


def _win_read_b64_file(cli: _SSHClient, win_path: str) -> Optional[str]:
    ps = (
        "$ErrorActionPreference = 'SilentlyContinue'\n"
        f"$p = {_ps_quote(win_path)}\n"
        "if (Test-Path -LiteralPath $p -PathType Leaf) {\n"
        "  $b = [IO.File]::ReadAllBytes($p)\n"
        "  Write-Output ('IMNID_B64:' + [Convert]::ToBase64String($b))\n"
        "}\n"
    )
    rc, out, _ = _exec_powershell(cli, ps)
    if rc != 0:
        return None
    for ln in out.splitlines():
        if ln.startswith("IMNID_B64:"):
            raw = base64.b64decode(ln[len("IMNID_B64:"):].strip())
            return raw.decode("utf-8-sig", errors="replace")
    return None


def _win_read_docker_cp_file(cli: _SSHClient, cname: str, container_path: str) -> Optional[str]:
    token = uuid.uuid4().hex[:8]
    ps = (
        "$ErrorActionPreference = 'SilentlyContinue'\n"
        + _windows_find_docker_ps_snippet() + "\n"
        f"$tmp = Join-Path $env:TEMP ('imnid_read_{token}_' + [guid]::NewGuid().ToString('N'))\n"
        f"& $dockerExe cp {_ps_quote(f'{cname}:{container_path}')} $tmp 2>$null | Out-Null\n"
        "if ($LASTEXITCODE -eq 0 -and (Test-Path -LiteralPath $tmp -PathType Leaf)) {\n"
        "  $b = [IO.File]::ReadAllBytes($tmp)\n"
        "  Remove-Item -LiteralPath $tmp -Force -ErrorAction SilentlyContinue\n"
        "  Write-Output ('IMNID_B64:' + [Convert]::ToBase64String($b))\n"
        "} else {\n"
        "  Remove-Item -LiteralPath $tmp -Force -ErrorAction SilentlyContinue\n"
        "}\n"
    )
    rc, out, _ = _exec_powershell(cli, ps)
    if rc != 0:
        return None
    for ln in out.splitlines():
        if ln.startswith("IMNID_B64:"):
            raw = base64.b64decode(ln[len("IMNID_B64:"):].strip())
            return raw.decode("utf-8-sig", errors="replace")
    return None


def _fetch_configs_via_ssh_windows_docker(
    host: str,
    username: str,
    password: str,
    port: int = 22,
    remote_clinical_dir: Optional[str] = None,
    docker_container: Optional[str] = None,
    timeout: int = 25,
) -> Tuple[Optional[str], Optional[str], List[str]]:
    clean_host = parse_ssh_host(host)
    local_mode = is_local_windows_docker(clean_host, "windows_docker")
    eff_user = (username or "").strip() or (os.environ.get("USERNAME", "") or "local" if local_mode else "")
    warnings: List[str] = []

    linux_fallback = False
    with _open_windows_docker_client(clean_host, eff_user, password, port=port, timeout=timeout, local_mode=local_mode) as cli:
        tgt = _discover_windows_docker_target(
            cli,
            remote_clinical_dir=remote_clinical_dir,
            docker_container=docker_container,
        )
        if tgt.get("linux_fallback"):
            linux_fallback = True
        else:
            if not tgt["found"]:
                warnings.extend(tgt.get("notes") or [f"Bahmni clinical configs not found on Windows Docker host {clean_host}."])
                return None, None, warnings

            warnings.extend(tgt.get("notes") or [])

            if tgt["kind"] in ("windows_bind_mount", "windows_host") and tgt.get("host_dir"):
                hdir = tgt["host_dir"].rstrip("\\")
                app_text = _win_read_b64_file(cli, f"{hdir}\\app.json")
                fc_text = _win_read_b64_file(cli, f"{hdir}\\formConditions.js")
                skip_p = _derive_skip_logics_path(hdir)
                if skip_p:
                    _set_fetched_skip_logics(_win_read_b64_file(cli, skip_p))
                if app_text is None:
                    warnings.append(f"app.json not found at {hdir}\\app.json on {clean_host}")
                if fc_text is None:
                    warnings.append(f"formConditions.js not found at {hdir}\\formConditions.js on {clean_host}")
                return app_text, fc_text, warnings

            cname = tgt["container"]
            cdir = (tgt["container_dir"] or "").rstrip("/")
            app_text = _win_read_docker_cp_file(cli, cname, f"{cdir}/app.json")
            fc_text = _win_read_docker_cp_file(cli, cname, f"{cdir}/formConditions.js")
            skip_p = _derive_skip_logics_path(cdir)
            if skip_p:
                _set_fetched_skip_logics(_win_read_docker_cp_file(cli, cname, skip_p))
            if app_text is None:
                warnings.append(f"app.json not found in Windows Docker container {cname}:{cdir}/app.json")
            if fc_text is None:
                warnings.append(f"formConditions.js not found in Windows Docker container {cname}:{cdir}/formConditions.js")
            return app_text, fc_text, warnings

    if linux_fallback:
        if local_mode:
            raise RuntimeError("Local PowerShell executable (powershell.exe / pwsh) was not found on this Windows machine.")
        return _fetch_configs_via_ssh_docker(
            host=host,
            username=username,
            password=password,
            port=port,
            remote_clinical_dir=remote_clinical_dir,
            docker_container=docker_container,
            timeout=timeout,
        )
    return None, None, warnings


def _build_windows_http_verify_ps(verify_base_url: Optional[str]) -> str:
    """Build a PowerShell snippet that checks HTTP(S) status for app.json and formConditions.js."""
    candidates: List[str] = []
    if verify_base_url:
        raw = verify_base_url.strip()
        if "://" not in raw:
            raw = "https://" + raw
        p = urllib.parse.urlparse(raw)
        if p.netloc:
            port_part = f":{p.port}" if p.port else ""
            sc = p.scheme.lower() or "https"
            candidates.append(f"{sc}://localhost{port_part}")
            other = "http" if sc == "https" else "https"
            candidates.append(f"{other}://localhost{port_part}")
    for default_c in ("https://localhost", "http://localhost", "http://localhost:8080", "https://localhost:8443"):
        if default_c not in candidates:
            candidates.append(default_c)

    cands_ps = ", ".join(_ps_quote(c) for c in candidates[:6])
    return (
        "$ErrorActionPreference = 'Continue'\n"
        + _windows_find_docker_ps_snippet() + "\n"
        "if ($dockerExe) {\n"
        "  $pNames = @(& $dockerExe ps --format '{{.Names}}' 2>$null | Where-Object { $_ -match '(?i)(proxy|bahmni[-_]web|httpd|apache|nginx)' })\n"
        "  foreach ($pn in $pNames) {\n"
        "    if (-not $pn) { continue }\n"
        "    $fOut = [string](& $dockerExe exec -u 0 $pn sh -c 'F=0; for D in /var/cache/mod_proxy /var/cache/httpd/proxy; do if [ -d \"$D\" ]; then rm -rf \"$D\"/* 2>/dev/null || true; F=1; fi; done; [ \"$F\" = \"1\" ] && echo __OK__ || true' 2>$null)\n"
        "    if ($fOut -match '__OK__') { Write-Output \"CACHE_FLUSHED=$pn\" }\n"
        "  }\n"
        "}\n"
        f"$verifyBases = @({cands_ps})\n"
        "$httpApp = ''; $httpFc = ''; $hitVb = ''\n"
        "$hasCurl = [bool](Get-Command curl.exe -ErrorAction SilentlyContinue)\n"
        "foreach ($vb in $verifyBases) {\n"
        "  $codeA = ''\n"
        "  if ($hasCurl) {\n"
        "    $codeA = [string](& curl.exe -sk -m 5 -o NUL -w '%{http_code}' \"$vb/bahmni_config/openmrs/apps/clinical/app.json\" 2>$null)\n"
        "  } else {\n"
        "    try { [Net.ServicePointManager]::ServerCertificateValidationCallback = {$true}; $rA = Invoke-WebRequest -Uri \"$vb/bahmni_config/openmrs/apps/clinical/app.json\" -UseBasicParsing -TimeoutSec 5 -ErrorAction Stop; $codeA = [string]$rA.StatusCode } catch { $codeA = '' }\n"
        "  }\n"
        "  if ($codeA -eq '200') {\n"
        "    $httpApp = $codeA; $hitVb = $vb\n"
        "    if ($hasCurl) {\n"
        "      $httpFc = [string](& curl.exe -sk -m 5 -o NUL -w '%{http_code}' \"$vb/bahmni_config/openmrs/apps/clinical/formConditions.js\" 2>$null)\n"
        "    } else {\n"
        "      try { $rF = Invoke-WebRequest -Uri \"$vb/bahmni_config/openmrs/apps/clinical/formConditions.js\" -UseBasicParsing -TimeoutSec 5 -ErrorAction Stop; $httpFc = [string]$rF.StatusCode } catch { $httpFc = '' }\n"
        "    }\n"
        "    break\n"
        "  }\n"
        "}\n"
        "Write-Output \"HTTP_APP=$httpApp\"\n"
        "Write-Output \"HTTP_FC=$httpFc\"\n"
    )


def _deploy_configs_via_ssh_windows_docker(
    host: str,
    username: str,
    password: str,
    merged_app_path: Optional[str] = None,
    merged_fc_path: Optional[str] = None,
    port: int = 22,
    remote_clinical_dir: Optional[str] = None,
    docker_container: Optional[str] = None,
    verify_base_url: Optional[str] = None,
    timeout: int = 30,
    merged_skip_logics_path: Optional[str] = None,
) -> Dict[str, Any]:
    """Back up existing configs on Windows host, deploy merged files into Windows bind mount
    or Docker Desktop volume/container, verify JSON + HTTP serving, and auto-rollback on error."""
    clean_host = parse_ssh_host(host)
    if not clean_host:
        raise ValueError("SSH host/IP is required.")
    if not merged_app_path and not merged_fc_path and not merged_skip_logics_path:
        raise ValueError("No merged config files to deploy.")
    local_mode = is_local_windows_docker(clean_host, "windows_docker")
    if not local_mode and not password:
        raise ValueError("SSH password is required.")

    _validate_local_deploy_files({
        "app.json": merged_app_path,
        "formConditions.js": merged_fc_path,
        "skipLogics.json": merged_skip_logics_path,
    })

    eff_user = (username or "").strip() or (os.environ.get("USERNAME", "") or "local" if local_mode else "")
    ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    token = uuid.uuid4().hex[:8]
    deployed_files: List[str] = []
    persistence_warning = ""
    linux_fallback = False
    out2 = ""
    effective_dir = ""
    tgt: Dict[str, Any] = {}

    with _open_windows_docker_client(clean_host, eff_user, password, port=port, timeout=timeout, local_mode=local_mode) as cli:
        tgt = _discover_windows_docker_target(
            cli,
            remote_clinical_dir=remote_clinical_dir,
            docker_container=docker_container,
        )
        if tgt.get("linux_fallback"):
            linux_fallback = True
        else:
            if not tgt["found"]:
                detail = " ".join(tgt.get("notes") or []) or "Bahmni clinical config directory not found on Windows Docker host."
                raise RuntimeError(detail)

            stage_app_name = f"imnid_deploy_{token}_app.json"
            stage_fc_name = f"imnid_deploy_{token}_formConditions.js"
            stage_skip_name = f"imnid_deploy_{token}_skipLogics.json"

            if merged_app_path and os.path.isfile(merged_app_path):
                cli.upload_file(merged_app_path, stage_app_name)
                deployed_files.append("app.json")
            if merged_fc_path and os.path.isfile(merged_fc_path):
                cli.upload_file(merged_fc_path, stage_fc_name)
                deployed_files.append("formConditions.js")
            if merged_skip_logics_path and os.path.isfile(merged_skip_logics_path):
                cli.upload_file(merged_skip_logics_path, stage_skip_name)
                deployed_files.append("skipLogics.json")

            if not deployed_files:
                raise ValueError("No readable merged config files found to deploy.")

            verify_http_ps = _build_windows_http_verify_ps(verify_base_url)

            if tgt["kind"] in ("windows_bind_mount", "windows_host") and tgt.get("host_dir"):
                hdir = tgt["host_dir"].rstrip("\\")
                skip_win_path = _derive_skip_logics_path(hdir) if "skipLogics.json" in deployed_files else None
                write_steps = []
                if "app.json" in deployed_files:
                    write_steps.append(
                        f"  $stApp = Resolve-ImnidStage {_ps_quote(stage_app_name)}\n"
                        "  $stList += $stApp\n"
                        "  [IO.File]::WriteAllBytes((Join-Path $hdir 'app.json'), [IO.File]::ReadAllBytes($stApp))\n"
                        "  $written += 'app.json'\n"
                    )
                if "formConditions.js" in deployed_files:
                    write_steps.append(
                        f"  $stFc = Resolve-ImnidStage {_ps_quote(stage_fc_name)}\n"
                        "  $stList += $stFc\n"
                        "  [IO.File]::WriteAllBytes((Join-Path $hdir 'formConditions.js'), [IO.File]::ReadAllBytes($stFc))\n"
                        "  $written += 'formConditions.js'\n"
                    )
                if skip_win_path:
                    skip_win_dir = skip_win_path.rsplit("\\", 1)[0]
                    write_steps.append(
                        f"  $stSkip = Resolve-ImnidStage {_ps_quote(stage_skip_name)}\n"
                        "  $stList += $stSkip\n"
                        f"  if (!(Test-Path -LiteralPath {_ps_quote(skip_win_dir)})) {{ New-Item -ItemType Directory -Force -Path {_ps_quote(skip_win_dir)} | Out-Null }}\n"
                        f"  [IO.File]::WriteAllBytes({_ps_quote(skip_win_path)}, [IO.File]::ReadAllBytes($stSkip))\n"
                        "  $written += 'skipLogics.json'\n"
                    )
                skip_backup_ps = (
                    f"$skipSrc = {_ps_quote(skip_win_path)}\n"
                    "if (Test-Path -LiteralPath $skipSrc -PathType Leaf) { Copy-Item -LiteralPath $skipSrc -Destination (Join-Path $bdir 'skipLogics.json') -Force; $backed['skipLogics.json'] = $true }\n"
                    if skip_win_path
                    else ""
                )
                skip_validate_ps = (
                    f"  if (-not (Test-ImnidJson {_ps_quote(skip_win_path)})) {{ $jsonValid = '0'; throw 'Deployed skipLogics.json failed JSON validation.' }}\n"
                    if skip_win_path
                    else ""
                )
                skip_dst_expr = (
                    f"if ($wf -eq 'skipLogics.json') {{ $dst = {_ps_quote(skip_win_path)} }} else {{ $dst = Join-Path $hdir $wf }}"
                    if skip_win_path
                    else "$dst = Join-Path $hdir $wf"
                )
                deploy_ps = (
                    "$ErrorActionPreference = 'Stop'\n"
                    + _ps_json_validator_fn() + "\n"
                    + _ps_resolve_stage_fn() + "\n"
                    f"$bdir = Join-Path $env:USERPROFILE 'bahmni_config_backup_{ts}'\n"
                    "New-Item -ItemType Directory -Force -Path $bdir | Out-Null\n"
                    f"$hdir = {_ps_quote(hdir)}\n"
                    "$backed = @{}; $written = @(); $stList = @()\n"
                    "foreach ($f in @('app.json', 'formConditions.js')) {\n"
                    "  $src = Join-Path $hdir $f\n"
                    "  if (Test-Path -LiteralPath $src -PathType Leaf) { Copy-Item -LiteralPath $src -Destination (Join-Path $bdir $f) -Force; $backed[$f] = $true }\n"
                    "}\n"
                    + skip_backup_ps
                    + "$jsonValid = '1'\n"
                    "try {\n"
                    + "".join(write_steps)
                    + (
                        "  if (-not (Test-ImnidJson (Join-Path $hdir 'app.json'))) { $jsonValid = '0'; throw 'Deployed app.json failed JSON validation.' }\n"
                        if "app.json" in deployed_files
                        else ""
                    )
                    + skip_validate_ps
                    + "} catch {\n"
                    "  foreach ($wf in $written) {\n"
                    f"    {skip_dst_expr}; $bk = Join-Path $bdir $wf\n"
                    "    try {\n"
                    "      if ($backed.ContainsKey($wf) -and (Test-Path -LiteralPath $bk -PathType Leaf)) { [IO.File]::WriteAllBytes($dst, [IO.File]::ReadAllBytes($bk)) }\n"
                    "      elseif (-not $backed.ContainsKey($wf)) { Remove-Item -LiteralPath $dst -Force -ErrorAction SilentlyContinue }\n"
                    "    } catch {}\n"
                    "  }\n"
                    "  Write-Output 'ROLLED_BACK=1'\n"
                    "  Write-Output \"BACKUP_DIR=$bdir\"\n"
                    "  throw\n"
                    "} finally {\n"
                    "  foreach ($sf in $stList) { Remove-Item -LiteralPath $sf -Force -ErrorAction SilentlyContinue }\n"
                    "}\n"
                    "Write-Output \"BACKUP_DIR=$bdir\"\n"
                    "Write-Output \"JSON_VALID=$jsonValid\"\n"
                )
                rc, out2, err2 = _exec_powershell(cli, deploy_ps)
                if rc != 0:
                    rb_note = " Automatic rollback restored original files." if "ROLLED_BACK=1" in out2 else ""
                    raise RuntimeError(
                        f"Windows Docker host deployment to '{hdir}' failed (exit {rc}): {(err2 or out2).strip()}.{rb_note}"
                    )
                if "HTTP_APP=" not in out2:
                    _, http_out, _ = _exec_powershell(cli, verify_http_ps)
                    if http_out:
                        out2 = out2.rstrip() + "\n" + http_out
                effective_dir = hdir
            else:
                cname = tgt["container"]
                cdir = (tgt["container_dir"] or "").rstrip("/")
                skip_cpath = _derive_skip_logics_path(cdir) if "skipLogics.json" in deployed_files else None
                staged_pairs = []
                if "app.json" in deployed_files:
                    staged_pairs.append(f"@('app.json',{_ps_quote(stage_app_name)})")
                if "formConditions.js" in deployed_files:
                    staged_pairs.append(f"@('formConditions.js',{_ps_quote(stage_fc_name)})")
                if skip_cpath:
                    staged_pairs.append(f"@('skipLogics.json',{_ps_quote(stage_skip_name)},{_ps_quote(skip_cpath)})")
                verify_json_step = (
                    f"$vt=Join-Path $env:TEMP 'imnid_v_{token}.json';"
                    "$null=DCp \"${cname}:${cdir}/app.json\" $vt;"
                    "if($LASTEXITCODE -or !(Test-ImnidJson $vt)){$jv='0';throw 'app.json invalid'}\n"
                    if "app.json" in deployed_files
                    else ""
                )
                skip_bk_c = (
                    f"$ds=Join-Path $bdir 'skipLogics.json';$null=DCp \"${{cname}}:{skip_cpath}\" $ds;"
                    "if(!$LASTEXITCODE -and(Test-Path -Lit $ds -PathType Leaf)){$bk['skipLogics.json']=1}\n"
                    if skip_cpath
                    else ""
                )
                if skip_cpath:
                    loop_body = (
                        "$fn=$pr[0];$sp=Resolve-ImnidStage $pr[1];$dp=if($pr.Length -gt 2){$pr[2]}else{\"${cdir}/$fn\"};$st+=$sp;$co=DCp $sp \"${cname}:$dp\";"
                        "if($LASTEXITCODE){throw \"docker cp $fn failed: $co\"};$wr+=,@($fn,$dp);"
                        "$null=DEx -u 0 $cname chmod 0644 $dp;if($LASTEXITCODE){$null=DEx $cname chmod 0644 $dp}"
                    )
                    rb_body = (
                        "foreach($w in $wr){$wfn=$w[0];$wdp=$w[1];$bf=Join-Path $bdir $wfn;if($bk[$wfn]){$null=DCp $bf \"${cname}:$wdp\";$null=DEx -u 0 $cname chmod 0644 $wdp}else{$null=DEx -u 0 $cname rm -f $wdp}};"
                    )
                else:
                    loop_body = (
                        "$fn=$pr[0];$sp=Resolve-ImnidStage $pr[1];$st+=$sp;$co=DCp $sp \"${cname}:${cdir}/$fn\";"
                        "if($LASTEXITCODE){throw \"docker cp $fn failed: $co\"};$wr+=$fn;"
                        "$null=DEx -u 0 $cname chmod 0644 \"${cdir}/$fn\";if($LASTEXITCODE){$null=DEx $cname chmod 0644 \"${cdir}/$fn\"}"
                    )
                    rb_body = (
                        "foreach($w in $wr){$bf=Join-Path $bdir $w;if($bk[$w]){$null=DCp $bf \"${cname}:${cdir}/$w\";$null=DEx -u 0 $cname chmod 0644 \"${cdir}/$w\"}else{$null=DEx -u 0 $cname rm -f \"${cdir}/$w\"}};"
                    )
                deploy_ps = (
                    "$ErrorActionPreference='Stop'\n"
                    + _windows_find_docker_ps_snippet() + "\n"
                    + _ps_json_validator_fn() + "\n"
                    + _ps_resolve_stage_fn() + "\n"
                    "function DCp($a,$b){$ErrorActionPreference='Continue';& $dockerExe cp $a $b 2>&1}\n"
                    "function DEx{$ErrorActionPreference='Continue';& $dockerExe exec @args 2>$null}\n"
                    "if(!$dockerExe){throw 'docker.exe not found'}\n"
                    f"$bdir=Join-Path $env:USERPROFILE 'bahmni_config_backup_{ts}';$null=mkdir -Force $bdir\n"
                    f"$cname={_ps_quote(cname)};$cdir={_ps_quote(cdir)};$bk=@{{}};$wr=@();$st=@();$vt=$null;$jv='1'\n"
                    "foreach($f in @('app.json','formConditions.js')){$d=Join-Path $bdir $f;$null=DCp \"${cname}:${cdir}/$f\" $d;if(!$LASTEXITCODE -and(Test-Path -Lit $d -PathType Leaf)){$bk[$f]=1}}\n"
                    + skip_bk_c
                    + "try{\n"
                    f"foreach($pr in @({','.join(staged_pairs)})){{"
                    + loop_body
                    + "}\n"
                    + verify_json_step
                    + "}catch{"
                    + rb_body
                    + "echo ROLLED_BACK=1;echo \"BACKUP_DIR=$bdir\";throw}"
                    "finally{foreach($s in $st){ri -Lit $s -Force -EA SilentlyContinue};if($vt){ri -Lit $vt -Force -EA SilentlyContinue}}\n"
                    "echo \"BACKUP_DIR=$bdir\";echo \"JSON_VALID=$jv\"\n"
                )
                rc, out2, err2 = _exec_powershell(cli, deploy_ps)
                if rc != 0:
                    rb_note = " Automatic rollback restored original files." if "ROLLED_BACK=1" in out2 else ""
                    raise RuntimeError(
                        f"Windows Docker container deployment ('docker cp') failed (exit {rc}): {(err2 or out2).strip()}.{rb_note}"
                    )
                if "HTTP_APP=" not in out2:
                    _, http_out, _ = _exec_powershell(cli, verify_http_ps)
                    if http_out:
                        out2 = out2.rstrip() + "\n" + http_out
                effective_dir = f"docker:{cname}:{cdir}"
                if not tgt["persistent"]:
                    persistence_warning = (
                        f"Deployed directly into Windows Docker container '{cname}' ({cdir}) because no Windows bind-mount "
                        "or named Docker volume was detected. Changes take effect immediately, but recreating this container "
                        "without a volume would reset them."
                    )

    if linux_fallback:
        if local_mode:
            raise RuntimeError("Local PowerShell executable (powershell.exe / pwsh) was not found on this Windows machine.")
        res = _deploy_configs_via_ssh_docker(
            host=host,
            username=username,
            password=password,
            merged_app_path=merged_app_path,
            merged_fc_path=merged_fc_path,
            port=port,
            remote_clinical_dir=remote_clinical_dir,
            docker_container=docker_container,
            verify_base_url=verify_base_url,
            timeout=timeout,
            merged_skip_logics_path=merged_skip_logics_path,
        )
        res["deployment_type"] = "windows_docker"
        return res

    kv: Dict[str, str] = {}
    proxy_cache_flushed: List[str] = []
    for ln in out2.splitlines():
        if ln.startswith("CACHE_FLUSHED="):
            cn = ln.split("=", 1)[1].strip()
            if cn and cn not in proxy_cache_flushed:
                proxy_cache_flushed.append(cn)
        elif ln.startswith(("BACKUP_DIR=", "JSON_VALID=", "HTTP_APP=", "HTTP_FC=")):
            k, v = ln.split("=", 1)
            kv[k.strip()] = v.strip()

    remote_backup_dir = kv.get("BACKUP_DIR") or f"%USERPROFILE%\\bahmni_config_backup_{ts}"
    json_valid = kv.get("JSON_VALID") == "1"
    if "app.json" in deployed_files and not json_valid:
        raise RuntimeError(
            f"Deployed app.json failed JSON validation on Windows host {clean_host}. "
            f"Original backup is preserved at {remote_backup_dir}."
        )

    return {
        "ok": True,
        "deployment_type": "windows_docker",
        "transport": "local_windows" if local_mode else "ssh",
        "target_kind": tgt["kind"],
        "docker_container": tgt["container"],
        "container_dir": tgt["container_dir"],
        "persistent": tgt["persistent"],
        "persistence_warning": persistence_warning,
        "display_target": tgt["display_target"],
        "host": clean_host,
        "port": int(port or 22),
        "remote_clinical_dir": effective_dir,
        "remote_backup_dir": remote_backup_dir,
        "deployed_files": deployed_files,
        "used_sudo": False,
        "json_valid": json_valid,
        "http_app_status": kv.get("HTTP_APP", ""),
        "http_fc_status": kv.get("HTTP_FC", ""),
        "proxy_cache_flushed": proxy_cache_flushed,
        "ls_output": "",
    }


# ---------------------------------------------------------------------------
# High-level SSH operations for Bahmni clinical configs
# ---------------------------------------------------------------------------
def test_ssh_connection(
    host: str,
    username: str,
    password: str,
    port: int = 22,
    remote_clinical_dir: str = DEFAULT_CLINICAL_DIR,
    timeout: int = 15,
    deployment_type: Optional[str] = None,
    docker_container: Optional[str] = None,
) -> Dict[str, Any]:
    """Verify SSH login and inspect the remote Bahmni clinical config directory."""
    mode = normalize_deployment_type(deployment_type, ssh_url=host, remote_dir=remote_clinical_dir)
    if mode == "windows_docker":
        return _test_ssh_connection_windows_docker(
            host=host,
            username=username,
            password=password,
            port=port,
            remote_clinical_dir=remote_clinical_dir,
            docker_container=docker_container,
            timeout=max(timeout, 25),
        )
    if mode == "docker":
        return _test_ssh_connection_docker(
            host=host,
            username=username,
            password=password,
            port=port,
            remote_clinical_dir=remote_clinical_dir,
            docker_container=docker_container,
            timeout=max(timeout, 20),
        )

    clean_host = parse_ssh_host(host)
    if not clean_host:
        raise ValueError("SSH host/IP is required.")
    if not (username or "").strip():
        raise ValueError("SSH username is required.")
    if not password:
        raise ValueError("SSH password is required.")

    rdir = _clean_remote_dir(remote_clinical_dir)
    qdir = shlex.quote(rdir)
    cmd = (
        f"echo HOST=$(hostname); "
        f"echo UID_NUM=$(id -u); "
        f"if [ -d {qdir} ]; then echo DIR_OK=1; else echo DIR_OK=0; fi; "
        f"if [ -f {qdir}/app.json ]; then echo APP_BYTES=$(wc -c < {qdir}/app.json); else echo APP_BYTES=-1; fi; "
        f"if [ -f {qdir}/formConditions.js ]; then echo FC_BYTES=$(wc -c < {qdir}/formConditions.js); else echo FC_BYTES=-1; fi; "
        f"if [ -w {qdir} ] && ( [ ! -f {qdir}/app.json ] || [ -w {qdir}/app.json ] ) && "
        f"( [ ! -f {qdir}/formConditions.js ] || [ -w {qdir}/formConditions.js ] ); then echo CAN_WRITE=1; else echo CAN_WRITE=0; fi"
    )

    can_sudo = False
    with _SSHClient(clean_host, username.strip(), password, port=port, timeout=timeout) as cli:
        rc, out, err = cli.exec(cmd)
        if rc != 0:
            raise RuntimeError(f"SSH command failed (exit {rc}): {(err or out).strip()}")
        kv_probe: Dict[str, str] = {}
        for line in out.splitlines():
            if "=" in line:
                k, v = line.split("=", 1)
                kv_probe[k.strip()] = v.strip()
        if kv_probe.get("UID_NUM") != "0" and kv_probe.get("CAN_WRITE") != "1":
            s_rc, _, _ = cli.exec_privileged("true", use_sudo=True)
            can_sudo = (s_rc == 0)

    kv: Dict[str, str] = {}
    for line in out.splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            kv[k.strip()] = v.strip()

    dir_exists = kv.get("DIR_OK") == "1"
    can_write_direct = kv.get("UID_NUM") == "0" or kv.get("CAN_WRITE") == "1"
    app_bytes = int(kv.get("APP_BYTES", "-1")) if kv.get("APP_BYTES", "-1").lstrip("-").isdigit() else -1
    fc_bytes = int(kv.get("FC_BYTES", "-1")) if kv.get("FC_BYTES", "-1").lstrip("-").isdigit() else -1

    perm_note = (
        ""
        if can_write_direct
        else (" (will deploy using sudo)." if can_sudo else " (WARNING: read-only user without sudo — cannot overwrite clinical configs).")
    )

    return {
        "ok": True,
        "deployment_type": "centos",
        "host": clean_host,
        "port": int(port or 22),
        "username": username.strip(),
        "remote_hostname": kv.get("HOST", clean_host),
        "remote_clinical_dir": rdir,
        "dir_exists": dir_exists,
        "can_write_direct": can_write_direct,
        "can_sudo": can_sudo,
        "app_json_exists": app_bytes >= 0,
        "app_json_bytes": app_bytes if app_bytes >= 0 else 0,
        "form_conditions_exists": fc_bytes >= 0,
        "form_conditions_bytes": fc_bytes if fc_bytes >= 0 else 0,
        "message": (
            f"Connected to {kv.get('HOST', clean_host)} ({clean_host}:{port}). "
            + (
                f"Found clinical dir with app.json ({app_bytes} B) and formConditions.js ({fc_bytes} B){perm_note or '.'}"
                if dir_exists
                else f"Connected, but directory '{rdir}' was not found."
            )
        ),
    }


def fetch_configs_via_ssh(
    host: str,
    username: str,
    password: str,
    port: int = 22,
    remote_clinical_dir: str = DEFAULT_CLINICAL_DIR,
    timeout: int = 20,
    deployment_type: Optional[str] = None,
    docker_container: Optional[str] = None,
) -> Tuple[Optional[str], Optional[str], List[str]]:
    """Read existing `app.json` and `formConditions.js` from the Bahmni server over SSH/SFTP."""
    _set_fetched_skip_logics(None)
    mode = normalize_deployment_type(deployment_type, ssh_url=host, remote_dir=remote_clinical_dir)
    if mode == "windows_docker":
        return _fetch_configs_via_ssh_windows_docker(
            host=host,
            username=username,
            password=password,
            port=port,
            remote_clinical_dir=remote_clinical_dir,
            docker_container=docker_container,
            timeout=max(timeout, 30),
        )
    if mode == "docker":
        return _fetch_configs_via_ssh_docker(
            host=host,
            username=username,
            password=password,
            port=port,
            remote_clinical_dir=remote_clinical_dir,
            docker_container=docker_container,
            timeout=max(timeout, 25),
        )

    clean_host = parse_ssh_host(host)
    rdir = _clean_remote_dir(remote_clinical_dir)
    warnings: List[str] = []

    with _SSHClient(clean_host, username.strip(), password, port=port, timeout=timeout) as cli:
        app_text = _read_host_file_with_sudo_fallback(cli, f"{rdir}/app.json", use_sudo=True)
        if app_text is None:
            warnings.append(f"app.json not found at {rdir}/app.json on {clean_host}")
        fc_text = _read_host_file_with_sudo_fallback(cli, f"{rdir}/formConditions.js", use_sudo=True)
        if fc_text is None:
            warnings.append(f"formConditions.js not found at {rdir}/formConditions.js on {clean_host}")
        skip_p = _derive_skip_logics_path(rdir)
        if skip_p:
            # On CentOS bare-metal, probe optional Ethiopia MoH skipLogics.json via SFTP only
            # (never invoke `sudo` on standard CentOS servers just to confirm this file is absent).
            _set_fetched_skip_logics(_read_host_file_with_sudo_fallback(cli, skip_p, use_sudo=False))
    return app_text, fc_text, warnings


def _validate_skip_logics_text(text: Optional[str]) -> Optional[str]:
    if not text:
        return None
    try:
        parsed = json.loads(text.lstrip("\ufeff"))
        return text if isinstance(parsed, list) else None
    except ValueError:
        return None


def fetch_skip_logics_via_ssh(
    host: str,
    username: str,
    password: str,
    port: int = 22,
    remote_clinical_dir: str = DEFAULT_CLINICAL_DIR,
    timeout: int = 20,
    deployment_type: Optional[str] = None,
    docker_container: Optional[str] = None,
) -> Optional[str]:
    """Optionally read Ethiopia MoH `../logicsAndConditions/skipLogics.json` over SSH/SFTP.

    Returns the raw JSON array text only when the file exists and parses as a JSON list.
    Silently returns `None` on standard Bahmni servers (no `logicsAndConditions/skipLogics.json`).
    """
    mode = normalize_deployment_type(deployment_type, ssh_url=host, remote_dir=remote_clinical_dir)
    clean_host = parse_ssh_host(host)
    if not clean_host:
        return None

    if mode == "windows_docker":
        local_mode = is_local_windows_docker(clean_host, "windows_docker")
        eff_user = (username or "").strip() or (os.environ.get("USERNAME", "") or "local" if local_mode else "")
        linux_fallback = False
        with _open_windows_docker_client(clean_host, eff_user, password, port=port, timeout=max(timeout, 25), local_mode=local_mode) as cli:
            tgt = _discover_windows_docker_target(
                cli,
                remote_clinical_dir=remote_clinical_dir,
                docker_container=docker_container,
            )
            if tgt.get("linux_fallback"):
                linux_fallback = True
            elif tgt.get("found"):
                if tgt["kind"] in ("windows_bind_mount", "windows_host") and tgt.get("host_dir"):
                    sp = _derive_skip_logics_path(tgt["host_dir"])
                    return _validate_skip_logics_text(_win_read_b64_file(cli, sp)) if sp else None
                cname = tgt.get("container")
                cdir = (tgt.get("container_dir") or "").rstrip("/")
                sp = _derive_skip_logics_path(cdir)
                if cname and sp:
                    return _validate_skip_logics_text(_win_read_docker_cp_file(cli, cname, sp))
                return None
        if not linux_fallback:
            return None
        mode = "docker"

    if mode == "docker":
        with _SSHClient(clean_host, username.strip(), password, port=port, timeout=max(timeout, 25)) as cli:
            tgt = _discover_docker_target(
                cli,
                clean_host,
                remote_clinical_dir=remote_clinical_dir,
                docker_container=docker_container,
            )
            if not tgt.get("found"):
                return None
            if tgt.get("host_dir"):
                sp = _derive_skip_logics_path(tgt["host_dir"])
                if not sp:
                    return None
                use_sudo = bool(tgt["use_sudo_fs"] or (not tgt["is_root"] and tgt["can_sudo"]))
                return _validate_skip_logics_text(_read_host_file_with_sudo_fallback(cli, sp, use_sudo=use_sudo))
            cname = tgt.get("container")
            cdir = tgt.get("container_dir")
            sp = _derive_skip_logics_path(cdir)
            if cname and sp:
                return _validate_skip_logics_text(
                    _read_container_file(cli, cname, sp, use_sudo_docker=bool(tgt.get("use_sudo_docker")))
                )
            return None

    rdir = _clean_remote_dir(remote_clinical_dir)
    sp = _derive_skip_logics_path(rdir)
    if not sp:
        return None
    with _SSHClient(clean_host, username.strip(), password, port=port, timeout=timeout) as cli:
        return _validate_skip_logics_text(_read_host_file_with_sudo_fallback(cli, sp, use_sudo=True))


def deploy_configs_via_ssh(
    host: str,
    username: str,
    password: str,
    merged_app_path: Optional[str] = None,
    merged_fc_path: Optional[str] = None,
    port: int = 22,
    remote_clinical_dir: str = DEFAULT_CLINICAL_DIR,
    timeout: int = 25,
    deployment_type: Optional[str] = None,
    docker_container: Optional[str] = None,
    verify_base_url: Optional[str] = None,
    merged_skip_logics_path: Optional[str] = None,
) -> Dict[str, Any]:
    """Back up existing Bahmni configs, deploy merged files safely, and verify."""
    mode = normalize_deployment_type(deployment_type, ssh_url=host, remote_dir=remote_clinical_dir)
    if mode == "windows_docker":
        return _deploy_configs_via_ssh_windows_docker(
            host=host,
            username=username,
            password=password,
            merged_app_path=merged_app_path,
            merged_fc_path=merged_fc_path,
            port=port,
            remote_clinical_dir=remote_clinical_dir,
            docker_container=docker_container,
            verify_base_url=verify_base_url,
            timeout=max(timeout, 35),
            merged_skip_logics_path=merged_skip_logics_path,
        )
    if mode == "docker":
        return _deploy_configs_via_ssh_docker(
            host=host,
            username=username,
            password=password,
            merged_app_path=merged_app_path,
            merged_fc_path=merged_fc_path,
            port=port,
            remote_clinical_dir=remote_clinical_dir,
            docker_container=docker_container,
            verify_base_url=verify_base_url,
            timeout=max(timeout, 30),
            merged_skip_logics_path=merged_skip_logics_path,
        )

    clean_host = parse_ssh_host(host)
    if not clean_host:
        raise ValueError("SSH host/IP is required.")
    if not merged_app_path and not merged_fc_path and not merged_skip_logics_path:
        raise ValueError("No merged config files to deploy.")

    _validate_local_deploy_files({
        "app.json": merged_app_path,
        "formConditions.js": merged_fc_path,
        "skipLogics.json": merged_skip_logics_path,
    })

    rdir = _clean_remote_dir(remote_clinical_dir)
    qdir = shlex.quote(rdir)
    skip_rpath = _derive_skip_logics_path(rdir) if (merged_skip_logics_path and os.path.isfile(merged_skip_logics_path)) else None
    extra_rb = {"skipLogics.json": skip_rpath} if skip_rpath else None
    ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    token = uuid.uuid4().hex[:8]
    backup_dir_expr = f"$HOME/bahmni_config_backup_{ts}"

    deployed_files: List[str] = []
    used_sudo = False

    with _SSHClient(clean_host, username.strip(), password, port=port, timeout=timeout) as cli:
        # 1. Verify target directory, detect whether sudo is needed, & create timestamped backup
        skip_bk_part = (
            f"[ -f {shlex.quote(skip_rpath)} ] && cp -p {shlex.quote(skip_rpath)} \"$BDIR/skipLogics.json\" 2>/dev/null || true; "
            if skip_rpath
            else ""
        )
        b_cmd = (
            f"if [ ! -d {qdir} ]; then echo ERR_NO_DIR; exit 1; fi; "
            f"echo UID_NUM=$(id -u); "
            f"if [ -w {qdir} ] && ( [ ! -f {qdir}/app.json ] || [ -w {qdir}/app.json ] ) && "
            f"( [ ! -f {qdir}/formConditions.js ] || [ -w {qdir}/formConditions.js ] ); then echo CAN_WRITE=1; else echo CAN_WRITE=0; fi; "
            f"BDIR={backup_dir_expr}; mkdir -p \"$BDIR\"; "
            f"[ -f {qdir}/app.json ] && cp -p {qdir}/app.json \"$BDIR/\" 2>/dev/null || true; "
            f"[ -f {qdir}/formConditions.js ] && cp -p {qdir}/formConditions.js \"$BDIR/\" 2>/dev/null || true; "
            f"{skip_bk_part}"
            f"echo BACKUP_DIR=$BDIR"
        )
        rc, out, err = cli.exec(b_cmd)
        if rc != 0:
            raise RuntimeError(f"Failed to prepare remote backup in {rdir}: {(err or out).strip()}")

        remote_backup_dir = f"~/bahmni_config_backup_{ts}"
        uid_num = ""
        can_write = "0"
        for ln in out.splitlines():
            if ln.startswith("BACKUP_DIR="):
                remote_backup_dir = ln.split("=", 1)[1].strip()
            elif ln.startswith("UID_NUM="):
                uid_num = ln.split("=", 1)[1].strip()
            elif ln.startswith("CAN_WRITE="):
                can_write = ln.split("=", 1)[1].strip()

        used_sudo = (uid_num != "0" and can_write != "1")

        # 2. Upload merged files to /tmp and write in-place (preserves SELinux httpd_sys_content_t!)
        # If sudo is needed, include a backup-if-missing step at the start of the single sudo script
        # so even non-world-readable (0600) hospital files are backed up before any modification.
        tmp_app = f"/tmp/imnid_deploy_{token}_app.json"
        tmp_fc = f"/tmp/imnid_deploy_{token}_formConditions.js"
        tmp_skip = f"/tmp/imnid_deploy_{token}_skipLogics.json"
        install_cmds: List[str] = []
        if used_sudo:
            qbdir = shlex.quote(remote_backup_dir)
            sudo_bk_parts = [
                f"([ -f {qdir}/app.json ] && [ ! -f {qbdir}/app.json ] && cp -p {qdir}/app.json {qbdir}/app.json 2>/dev/null || true)",
                f"([ -f {qdir}/formConditions.js ] && [ ! -f {qbdir}/formConditions.js ] && cp -p {qdir}/formConditions.js {qbdir}/formConditions.js 2>/dev/null || true)",
            ]
            if skip_rpath:
                qskip = shlex.quote(skip_rpath)
                sudo_bk_parts.append(
                    f"([ -f {qskip} ] && [ ! -f {qbdir}/skipLogics.json ] && cp -p {qskip} {qbdir}/skipLogics.json 2>/dev/null || true)"
                )
            install_cmds.append("; ".join(sudo_bk_parts))

        if merged_app_path and os.path.isfile(merged_app_path):
            cli.upload_file(merged_app_path, tmp_app)
            install_cmds.append(
                f"if [ -f {qdir}/app.json ]; then cat {shlex.quote(tmp_app)} > {qdir}/app.json; "
                f"else cp {shlex.quote(tmp_app)} {qdir}/app.json && chmod 0644 {qdir}/app.json && "
                f"(chown --reference={qdir} {qdir}/app.json 2>/dev/null || true) && "
                f"(command -v restorecon >/dev/null 2>&1 && restorecon {qdir}/app.json || true); fi"
            )
            deployed_files.append("app.json")

        if merged_fc_path and os.path.isfile(merged_fc_path):
            cli.upload_file(merged_fc_path, tmp_fc)
            install_cmds.append(
                f"if [ -f {qdir}/formConditions.js ]; then cat {shlex.quote(tmp_fc)} > {qdir}/formConditions.js; "
                f"else cp {shlex.quote(tmp_fc)} {qdir}/formConditions.js && chmod 0644 {qdir}/formConditions.js && "
                f"(chown --reference={qdir}/app.json {qdir}/formConditions.js 2>/dev/null || chown --reference={qdir} {qdir}/formConditions.js 2>/dev/null || true) && "
                f"(command -v restorecon >/dev/null 2>&1 && restorecon {qdir}/formConditions.js || true); fi"
            )
            deployed_files.append("formConditions.js")

        if skip_rpath and merged_skip_logics_path and os.path.isfile(merged_skip_logics_path):
            cli.upload_file(merged_skip_logics_path, tmp_skip)
            qskip = shlex.quote(skip_rpath)
            qskip_dir = shlex.quote(os.path.dirname(skip_rpath))
            install_cmds.append(
                f"if [ -f {qskip} ]; then cat {shlex.quote(tmp_skip)} > {qskip}; "
                f"else mkdir -p {qskip_dir} && cp {shlex.quote(tmp_skip)} {qskip} && chmod 0644 {qskip} && "
                f"(chown --reference={qdir}/app.json {qskip} 2>/dev/null || chown --reference={qdir} {qskip} 2>/dev/null || true) && "
                f"(command -v restorecon >/dev/null 2>&1 && restorecon {qskip} || true); fi"
            )
            deployed_files.append("skipLogics.json")

        rm_tmps_cmd = (
            f"rm -f {shlex.quote(tmp_app)} {shlex.quote(tmp_fc)}"
            + (f" {shlex.quote(tmp_skip)}" if "skipLogics.json" in deployed_files else "")
        )
        install_cmds.append(rm_tmps_cmd)
        install_script = " && ".join(install_cmds)

        rc_inst, out_inst, err_inst = cli.exec_privileged(install_script, use_sudo=used_sudo)
        if rc_inst != 0:
            rolled = _posix_host_rollback(
                cli, rdir, remote_backup_dir, deployed_files, use_sudo=used_sudo, extra_file_targets=extra_rb
            )
            try:
                cli.exec(rm_tmps_cmd)
            except Exception:
                pass
            hint = (
                f" Ensure SSH user '{username.strip()}' has sudo privileges or use 'root' in Settings & Connections."
                if used_sudo
                else ""
            )
            rb_note = " Automatic rollback restored original files." if rolled else ""
            raise RuntimeError(
                f"Remote deployment command failed (exit {rc_inst}): {(err_inst or out_inst).strip()}.{hint}{rb_note}"
            )

        # 3. Clear Apache mod_cache_disk if present & verify JSON syntax + live HTTP serving
        fc_has_imnid_marker = _file_has_imnid_fc_marker(merged_fc_path)
        skip_has_imnid_marker = _file_has_imnid_skip_marker(merged_skip_logics_path)
        verify_curl = _build_docker_verify_curl_cmd(
            verify_base_url,
            check_imnid_marker=fc_has_imnid_marker,
            check_skip_logics=("skipLogics.json" in deployed_files),
        )
        verify_cmds = [
            _build_centos_cache_flush_cmd(),
            f"ls -laZ {qdir}/app.json {qdir}/formConditions.js 2>/dev/null || ls -la {qdir}/app.json {qdir}/formConditions.js 2>/dev/null || true",
            f"{_posix_json_check_cmd(f'{qdir}/app.json')} && echo JSON_VALID=1 || echo JSON_VALID=0",
        ]
        if skip_rpath:
            verify_cmds.append(f"{_posix_json_check_cmd(shlex.quote(skip_rpath))} && echo SKIP_JSON_VALID=1 || echo SKIP_JSON_VALID=0")
        verify_cmds.append(verify_curl)
        rc2, out2, err2 = cli.exec("; ".join(verify_cmds))
        if used_sudo and "app.json" in deployed_files and "JSON_VALID=1" not in out2:
            # Retry read-check via sudo if existing app.json kept 0600 permissions on in-place overwrite
            rc2_s, out2_s, err2_s = cli.exec_privileged("; ".join(verify_cmds), use_sudo=True)
            if "JSON_VALID=" in out2_s:
                rc2, out2, err2 = rc2_s, out2_s, err2_s
        if rc2 != 0 and "JSON_VALID=" not in out2:
            rolled = _posix_host_rollback(
                cli, rdir, remote_backup_dir, deployed_files, use_sudo=used_sudo, extra_file_targets=extra_rb
            )
            rb_note = " Automatic rollback restored original files." if rolled else ""
            raise RuntimeError(f"Remote verification failed (exit {rc2}): {(err2 or out2).strip()}.{rb_note}")
        if "app.json" in deployed_files and "JSON_VALID=1" not in out2:
            rolled = _posix_host_rollback(
                cli, rdir, remote_backup_dir, deployed_files, use_sudo=used_sudo, extra_file_targets=extra_rb
            )
            rb_note = " Automatic rollback restored original files." if rolled else ""
            raise RuntimeError(
                f"Deployed app.json failed JSON validation on {clean_host}. "
                f"Original backup is preserved at {remote_backup_dir}.{rb_note}"
            )
        if skip_rpath and "SKIP_JSON_VALID=1" not in out2:
            rolled = _posix_host_rollback(
                cli, rdir, remote_backup_dir, deployed_files, use_sudo=used_sudo, extra_file_targets=extra_rb
            )
            rb_note = " Automatic rollback restored original files." if rolled else ""
            raise RuntimeError(
                f"Deployed skipLogics.json failed JSON validation on {clean_host}. "
                f"Original backup is preserved at {remote_backup_dir}.{rb_note}"
            )

    kv: Dict[str, str] = {}
    ls_lines: List[str] = []
    proxy_cache_flushed: List[str] = []
    for ln in out2.splitlines():
        if ln.startswith("CACHE_FLUSHED="):
            cname = ln.split("=", 1)[1].strip()
            if cname and cname not in proxy_cache_flushed:
                proxy_cache_flushed.append(cname)
        elif ln.startswith((
            "JSON_VALID=",
            "SKIP_JSON_VALID=",
            "HTTP_APP=",
            "HTTP_FC=",
            "HTTP_FC_IMNID=",
            "HTTP_SKIP=",
            "HTTP_SKIP_IMNID=",
            "HTTP_IMPL_FC=",
            "HTTP_IMPL_FC_OVERRIDES=",
        )):
            k, v = ln.split("=", 1)
            kv[k.strip()] = v.strip()
        elif ln.strip():
            ls_lines.append(ln.strip())

    json_valid = (kv.get("JSON_VALID") == "1") if "app.json" in deployed_files else (kv.get("SKIP_JSON_VALID") == "1")
    if "app.json" in deployed_files and kv.get("JSON_VALID") != "1":
        raise RuntimeError(
            f"Deployed app.json failed JSON validation on {clean_host}. "
            f"Original backup is preserved at {remote_backup_dir}."
        )
    if "skipLogics.json" in deployed_files and kv.get("SKIP_JSON_VALID") != "1":
        raise RuntimeError(
            f"Deployed skipLogics.json failed JSON validation on {clean_host}. "
            f"Original backup is preserved at {remote_backup_dir}."
        )

    http_fc_imnid_verified: Optional[bool] = None
    if "HTTP_FC_IMNID" in kv:
        http_fc_imnid_verified = kv.get("HTTP_FC_IMNID") == "1"
    http_skip_imnid_verified: Optional[bool] = None
    if "HTTP_SKIP_IMNID" in kv:
        http_skip_imnid_verified = kv.get("HTTP_SKIP_IMNID") == "1"
    fc_warnings: List[str] = []
    if fc_has_imnid_marker and kv.get("HTTP_FC") == "200" and http_fc_imnid_verified is False:
        fc_warnings.append(
            "Live HTTP /bahmni_config/openmrs/apps/clinical/formConditions.js returned HTTP 200 "
            "but did NOT contain IMNID_FORM_CONDITIONS_START."
        )
    if skip_has_imnid_marker and kv.get("HTTP_SKIP") == "200" and http_skip_imnid_verified is False:
        fc_warnings.append(
            "Live HTTP /bahmni_config/openmrs/apps/logicsAndConditions/skipLogics.json returned HTTP 200 "
            "but did NOT contain IMNID-managed rules."
        )
    if kv.get("HTTP_IMPL_FC_OVERRIDES") == "1":
        fc_warnings.append(
            "Server also serves /implementation_config/openmrs/apps/clinical/formConditions.js which "
            "reassigns Bahmni.ConceptSet.FormConditions.rules after /bahmni_config loads."
        )

    return {
        "ok": True,
        "deployment_type": "centos",
        "host": clean_host,
        "port": int(port or 22),
        "remote_clinical_dir": rdir,
        "remote_backup_dir": remote_backup_dir,
        "deployed_files": deployed_files,
        "used_sudo": used_sudo,
        "json_valid": json_valid,
        "http_app_status": kv.get("HTTP_APP", ""),
        "http_fc_status": kv.get("HTTP_FC", ""),
        "http_fc_imnid_verified": http_fc_imnid_verified,
        "http_skip_status": kv.get("HTTP_SKIP", ""),
        "http_skip_imnid_verified": http_skip_imnid_verified,
        "proxy_cache_flushed": proxy_cache_flushed,
        "synced_web_containers": [],
        "fc_verification_warning": " ".join(fc_warnings),
        "ls_output": "\n".join(ls_lines),
    }


# ---------------------------------------------------------------------------
# Generic Multi-File Clinical Config Fetch & Deploy (supports dashboard.json)
# ---------------------------------------------------------------------------
_SAFE_CLINICAL_FILE_RE = re.compile(r"^[A-Za-z0-9_.-]+$")


def _validate_clinical_filename(name: str) -> str:
    clean = (name or "").strip()
    if not clean or "/" in clean or "\\" in clean or ".." in clean or not _SAFE_CLINICAL_FILE_RE.match(clean):
        raise ValueError(f"Invalid Bahmni clinical config filename: {name!r}")
    return clean


def fetch_clinical_files_via_ssh(
    host: str,
    username: str,
    password: str,
    filenames: Tuple[str, ...] = ("app.json", "dashboard.json", "formConditions.js"),
    port: int = 22,
    remote_clinical_dir: str = DEFAULT_CLINICAL_DIR,
    timeout: int = 25,
    deployment_type: Optional[str] = None,
    docker_container: Optional[str] = None,
) -> Tuple[Dict[str, Optional[str]], List[str]]:
    """Read arbitrary Bahmni clinical config files (`app.json`, `dashboard.json`, `formConditions.js`, ...)
    across CentOS Bare-Metal, Ubuntu Docker, and Windows Docker (local or remote SSH)."""
    safe_names = [_validate_clinical_filename(fn) for fn in filenames]
    mode = normalize_deployment_type(deployment_type, ssh_url=host, remote_dir=remote_clinical_dir)
    clean_host = parse_ssh_host(host)
    warnings: List[str] = []
    results: Dict[str, Optional[str]] = {fn: None for fn in safe_names}

    if mode == "windows_docker":
        local_mode = is_local_windows_docker(clean_host, "windows_docker")
        eff_user = (username or "").strip() or (os.environ.get("USERNAME", "") or "local" if local_mode else "")
        linux_fallback = False
        with _open_windows_docker_client(clean_host, eff_user, password, port=port, timeout=max(timeout, 30), local_mode=local_mode) as cli:
            tgt = _discover_windows_docker_target(
                cli,
                remote_clinical_dir=remote_clinical_dir,
                docker_container=docker_container,
            )
            if tgt.get("linux_fallback"):
                linux_fallback = True
            else:
                if not tgt["found"]:
                    warnings.extend(tgt.get("notes") or [f"Bahmni clinical configs not found on Windows Docker host {clean_host}."])
                    return results, warnings
                warnings.extend(tgt.get("notes") or [])
                if tgt["kind"] in ("windows_bind_mount", "windows_host") and tgt.get("host_dir"):
                    hdir = tgt["host_dir"].rstrip("\\")
                    for fn in safe_names:
                        txt = _win_read_b64_file(cli, f"{hdir}\\{fn}")
                        results[fn] = txt
                        if txt is None:
                            warnings.append(f"{fn} not found at {hdir}\\{fn} on {clean_host}")
                    return results, warnings
                cname = tgt["container"]
                cdir = (tgt["container_dir"] or "").rstrip("/")
                for fn in safe_names:
                    txt = _win_read_docker_cp_file(cli, cname, f"{cdir}/{fn}")
                    results[fn] = txt
                    if txt is None:
                        warnings.append(f"{fn} not found in Windows Docker container {cname}:{cdir}/{fn}")
                return results, warnings
        if linux_fallback:
            if local_mode:
                raise RuntimeError("Local PowerShell executable (powershell.exe / pwsh) was not found on this Windows machine.")
            return fetch_clinical_files_via_ssh(
                host=host,
                username=username,
                password=password,
                filenames=tuple(safe_names),
                port=port,
                remote_clinical_dir=remote_clinical_dir,
                timeout=timeout,
                deployment_type="docker",
                docker_container=docker_container,
            )
        return results, warnings

    if mode == "docker":
        with _SSHClient(clean_host, username.strip(), password, port=port, timeout=timeout) as cli:
            tgt = _discover_docker_target(
                cli,
                clean_host,
                remote_clinical_dir=remote_clinical_dir,
                docker_container=docker_container,
            )
            if not tgt["found"]:
                seen = ", ".join(tgt["containers_seen"][:8]) or "none"
                warnings.append(
                    f"Could not locate Bahmni clinical configs on Docker host {clean_host} (containers seen: {seen})."
                )
                return results, warnings
            if tgt["host_dir"]:
                hdir = tgt["host_dir"]
                use_sudo = bool(tgt["use_sudo_fs"] or (not tgt["is_root"] and tgt["can_sudo"]))
                for fn in safe_names:
                    txt = _read_host_file_with_sudo_fallback(cli, f"{hdir}/{fn}", use_sudo=use_sudo)
                    results[fn] = txt
                    if txt is None:
                        warnings.append(f"{fn} not found at {hdir}/{fn} on {clean_host}")
                return results, warnings
            cname = tgt["container"]
            cdir = tgt["container_dir"]
            assert cname and cdir
            for fn in safe_names:
                txt = _read_container_file(cli, cname, f"{cdir}/{fn}", use_sudo_docker=tgt["use_sudo_docker"])
                results[fn] = txt
                if txt is None:
                    warnings.append(f"{fn} not found at {cname}:{cdir}/{fn} on {clean_host}")
            return results, warnings

    # CentOS bare-metal (with sudo cat read fallback for non-world-readable files)
    rdir = _clean_remote_dir(remote_clinical_dir)
    with _SSHClient(clean_host, username.strip(), password, port=port, timeout=timeout) as cli:
        for fn in safe_names:
            txt = _read_host_file_with_sudo_fallback(cli, f"{rdir}/{fn}", use_sudo=True)
            results[fn] = txt
            if txt is None:
                warnings.append(f"{fn} not found at {rdir}/{fn} on {clean_host}")
    return results, warnings


def deploy_clinical_files_via_ssh(
    host: str,
    username: str,
    password: str,
    files: Dict[str, str],
    port: int = 22,
    remote_clinical_dir: str = DEFAULT_CLINICAL_DIR,
    timeout: int = 30,
    deployment_type: Optional[str] = None,
    docker_container: Optional[str] = None,
    verify_base_url: Optional[str] = None,
) -> Dict[str, Any]:
    """Back up, deploy, and verify an arbitrary set of Bahmni clinical config files
    (e.g., `app.json`, `dashboard.json`, `formConditions.js`) across CentOS, Ubuntu Docker, and Windows Docker."""
    clean_host = parse_ssh_host(host)
    if not clean_host:
        raise ValueError("SSH host/IP is required.")
    if not files:
        raise ValueError("No merged config files to deploy.")

    validated_files: Dict[str, str] = {}
    for fname, local_path in files.items():
        safe_fn = _validate_clinical_filename(fname)
        if not local_path or not os.path.isfile(local_path):
            continue
        validated_files[safe_fn] = local_path

    if not validated_files:
        raise ValueError("No readable merged config files found to deploy.")
    _validate_local_deploy_files(validated_files)

    mode = normalize_deployment_type(deployment_type, ssh_url=host, remote_dir=remote_clinical_dir)
    ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    token = uuid.uuid4().hex[:8]
    deployed_files = list(validated_files.keys())
    json_files = [fn for fn in deployed_files if fn.lower().endswith(".json")]
    persistence_warning = ""
    used_sudo = False

    # ---- Windows Docker (local PowerShell or remote OpenSSH) ----
    if mode == "windows_docker":
        local_mode = is_local_windows_docker(clean_host, "windows_docker")
        if not local_mode and not password:
            raise ValueError("SSH password is required.")
        eff_user = (username or "").strip() or (os.environ.get("USERNAME", "") or "local" if local_mode else "")
        linux_fallback = False
        out2 = ""
        effective_dir = ""

        with _open_windows_docker_client(clean_host, eff_user, password, port=port, timeout=max(timeout, 35), local_mode=local_mode) as cli:
            tgt = _discover_windows_docker_target(
                cli,
                remote_clinical_dir=remote_clinical_dir,
                docker_container=docker_container,
            )
            if tgt.get("linux_fallback"):
                linux_fallback = True
            else:
                if not tgt["found"]:
                    detail = " ".join(tgt.get("notes") or []) or "Bahmni clinical config directory not found on Windows Docker host."
                    raise RuntimeError(detail)

                staged: Dict[str, str] = {}
                for fn, lp in validated_files.items():
                    sname = f"imnid_deploy_{token}_{fn}"
                    cli.upload_file(lp, sname)
                    staged[fn] = sname

                verify_http_ps = _build_windows_http_verify_ps(verify_base_url)
                extra_dash_http = (
                    "if ($httpApp -eq '200' -and $hitVb) {\n"
                    "  if ($hasCurl) { $httpDash = [string](& curl.exe -sk -m 5 -o NUL -w '%{http_code}' \"$hitVb/bahmni_config/openmrs/apps/clinical/dashboard.json\" 2>$null) }\n"
                    "  else { try { $rD = Invoke-WebRequest -Uri \"$hitVb/bahmni_config/openmrs/apps/clinical/dashboard.json\" -UseBasicParsing -TimeoutSec 5 -ErrorAction Stop; $httpDash = [string]$rD.StatusCode } catch { $httpDash = '' } }\n"
                    "  Write-Output \"HTTP_DASH=$httpDash\"\n"
                    "}\n"
                )

                fn_list_ps = ", ".join(_ps_quote(fn) for fn in deployed_files)
                json_list_ps = ", ".join(_ps_quote(fn) for fn in json_files)
                staged_pairs_ps = ", ".join(f"@({_ps_quote(fn)}, {_ps_quote(sn)})" for fn, sn in staged.items())

                if tgt["kind"] in ("windows_bind_mount", "windows_host") and tgt.get("host_dir"):
                    hdir = tgt["host_dir"].rstrip("\\")
                    deploy_ps = (
                        "$ErrorActionPreference = 'Stop'\n"
                        + _ps_json_validator_fn() + "\n"
                        + _ps_resolve_stage_fn() + "\n"
                        f"$bdir = Join-Path $env:USERPROFILE 'bahmni_config_backup_{ts}'\n"
                        "New-Item -ItemType Directory -Force -Path $bdir | Out-Null\n"
                        f"$hdir = {_ps_quote(hdir)}\n"
                        "$backed = @{}; $written = @(); $stList = @()\n"
                        f"foreach ($f in @({fn_list_ps})) {{\n"
                        "  $src = Join-Path $hdir $f\n"
                        "  if (Test-Path -LiteralPath $src -PathType Leaf) { Copy-Item -LiteralPath $src -Destination (Join-Path $bdir $f) -Force; $backed[$f] = $true }\n"
                        "}\n"
                        "$jsonValid = '1'\n"
                        "try {\n"
                        f"  foreach ($pair in @({staged_pairs_ps})) {{\n"
                        "    $fn = $pair[0]; $sp = Resolve-ImnidStage $pair[1]; $stList += $sp\n"
                        "    [IO.File]::WriteAllBytes((Join-Path $hdir $fn), [IO.File]::ReadAllBytes($sp))\n"
                        "    $written += $fn\n"
                        "  }\n"
                        + (
                            f"  foreach ($jf in @({json_list_ps})) {{\n"
                            "    if (-not (Test-ImnidJson (Join-Path $hdir $jf))) { $jsonValid = '0'; throw \"Deployed $jf failed JSON validation.\" }\n"
                            "  }\n"
                            if json_files
                            else ""
                        )
                        + "} catch {\n"
                        "  foreach ($wf in $written) {\n"
                        "    $dst = Join-Path $hdir $wf; $bk = Join-Path $bdir $wf\n"
                        "    try {\n"
                        "      if ($backed.ContainsKey($wf) -and (Test-Path -LiteralPath $bk -PathType Leaf)) { [IO.File]::WriteAllBytes($dst, [IO.File]::ReadAllBytes($bk)) }\n"
                        "      elseif (-not $backed.ContainsKey($wf)) { Remove-Item -LiteralPath $dst -Force -ErrorAction SilentlyContinue }\n"
                        "    } catch {}\n"
                        "  }\n"
                        "  Write-Output 'ROLLED_BACK=1'; Write-Output \"BACKUP_DIR=$bdir\"; throw\n"
                        "} finally {\n"
                        "  foreach ($sf in $stList) { Remove-Item -LiteralPath $sf -Force -ErrorAction SilentlyContinue }\n"
                        "}\n"
                        "Write-Output \"BACKUP_DIR=$bdir\"\n"
                        "Write-Output \"JSON_VALID=$jsonValid\"\n"
                    )
                    rc, out2, err2 = _exec_powershell(cli, deploy_ps)
                    if rc != 0:
                        rb_note = " Automatic rollback restored original files." if "ROLLED_BACK=1" in out2 else ""
                        raise RuntimeError(f"Windows Docker host deployment to '{hdir}' failed (exit {rc}): {(err2 or out2).strip()}.{rb_note}")
                    if "HTTP_APP=" not in out2:
                        _, http_out, _ = _exec_powershell(cli, verify_http_ps + extra_dash_http)
                        if http_out:
                            out2 = out2.rstrip() + "\n" + http_out
                    effective_dir = hdir
                else:
                    cname = tgt["container"]
                    cdir = (tgt["container_dir"] or "").rstrip("/")
                    deploy_ps = (
                        "$ErrorActionPreference='Stop'\n"
                        + _windows_find_docker_ps_snippet() + "\n"
                        + _ps_json_validator_fn() + "\n"
                        + _ps_resolve_stage_fn() + "\n"
                        "function DCp($a,$b){$ErrorActionPreference='Continue';& $dockerExe cp $a $b 2>&1}\n"
                        "function DEx{$ErrorActionPreference='Continue';& $dockerExe exec @args 2>$null}\n"
                        "if(!$dockerExe){throw 'docker.exe not found'}\n"
                        f"$bdir=Join-Path $env:USERPROFILE 'bahmni_config_backup_{ts}';$null=mkdir -Force $bdir\n"
                        f"$cname={_ps_quote(cname)};$cdir={_ps_quote(cdir)};$bk=@{{}};$wr=@();$st=@();$vts=@();$jv='1'\n"
                        f"foreach($f in @({fn_list_ps})){{$d=Join-Path $bdir $f;$null=DCp \"${{cname}}:${{cdir}}/$f\" $d;if(!$LASTEXITCODE -and(Test-Path -Lit $d -PathType Leaf)){{$bk[$f]=1}}}}\n"
                        "try{\n"
                        f"foreach($pr in @({staged_pairs_ps})){{"
                        "$fn=$pr[0];$sp=Resolve-ImnidStage $pr[1];$st+=$sp;$co=DCp $sp \"${cname}:${cdir}/$fn\";"
                        "if($LASTEXITCODE){throw \"docker cp $fn failed: $co\"};$wr+=$fn;"
                        "$null=DEx -u 0 $cname chmod 0644 \"${cdir}/$fn\";if($LASTEXITCODE){$null=DEx $cname chmod 0644 \"${cdir}/$fn\"}}\n"
                        + (
                            f"foreach($jf in @({json_list_ps})){{"
                            f"$vt=Join-Path $env:TEMP ('imnid_v_{token}_'+$jf);$vts+=$vt;$null=DCp \"${{cname}}:${{cdir}}/$jf\" $vt;"
                            "if($LASTEXITCODE -or !(Test-ImnidJson $vt)){$jv='0';throw \"$jf invalid\"}}\n"
                            if json_files
                            else ""
                        )
                        + "}catch{"
                        "foreach($w in $wr){$bf=Join-Path $bdir $w;if($bk[$w]){$null=DCp $bf \"${cname}:${cdir}/$w\";$null=DEx -u 0 $cname chmod 0644 \"${cdir}/$w\"}else{$null=DEx -u 0 $cname rm -f \"${cdir}/$w\"}};"
                        "echo ROLLED_BACK=1;echo \"BACKUP_DIR=$bdir\";throw}"
                        "finally{foreach($s in ($st+$vts)){ri -Lit $s -Force -EA SilentlyContinue}}\n"
                        "echo \"BACKUP_DIR=$bdir\";echo \"JSON_VALID=$jv\"\n"
                    )
                    rc, out2, err2 = _exec_powershell(cli, deploy_ps)
                    if rc != 0:
                        rb_note = " Automatic rollback restored original files." if "ROLLED_BACK=1" in out2 else ""
                        raise RuntimeError(f"Windows Docker container deployment failed (exit {rc}): {(err2 or out2).strip()}.{rb_note}")
                    if "HTTP_APP=" not in out2:
                        _, http_out, _ = _exec_powershell(cli, verify_http_ps + extra_dash_http)
                        if http_out:
                            out2 = out2.rstrip() + "\n" + http_out
                    effective_dir = f"docker:{cname}:{cdir}"
                    if not tgt["persistent"]:
                        persistence_warning = (
                            f"Files were copied into running container '{cname}'. If the container is recreated without a "
                            "persistent bahmni-config volume, re-deploy after recreating."
                        )

        if linux_fallback:
            if local_mode:
                raise RuntimeError("Local PowerShell executable (powershell.exe / pwsh) was not found on this Windows machine.")
            res = deploy_clinical_files_via_ssh(
                host=host,
                username=username,
                password=password,
                files=validated_files,
                port=port,
                remote_clinical_dir=remote_clinical_dir,
                timeout=timeout,
                deployment_type="docker",
                docker_container=docker_container,
                verify_base_url=verify_base_url,
            )
            res["deployment_type"] = "windows_docker"
            return res

        kv = {}
        remote_backup_dir = f"%USERPROFILE%\\bahmni_config_backup_{ts}"
        for ln in out2.splitlines():
            if ln.startswith(("BACKUP_DIR=", "JSON_VALID=", "HTTP_APP=", "HTTP_FC=", "HTTP_DASH=")):
                k, v = ln.split("=", 1)
                kv[k.strip()] = v.strip()
        if kv.get("BACKUP_DIR"):
            remote_backup_dir = kv["BACKUP_DIR"]
        json_valid = kv.get("JSON_VALID", "1") == "1" if json_files else True
        if json_files and not json_valid:
            raise RuntimeError(f"Deployed JSON failed validation on {clean_host}. Backup at {remote_backup_dir}.")
        return {
            "ok": True,
            "deployment_type": "windows_docker",
            "host": clean_host,
            "port": int(port or 22),
            "remote_clinical_dir": effective_dir,
            "remote_backup_dir": remote_backup_dir,
            "deployed_files": deployed_files,
            "used_sudo": False,
            "json_valid": json_valid,
            "http_app_status": kv.get("HTTP_APP", ""),
            "http_dashboard_status": kv.get("HTTP_DASH", ""),
            "http_fc_status": kv.get("HTTP_FC", ""),
            "persistence_warning": persistence_warning,
        }

    # ---- Ubuntu Docker ----
    if mode == "docker":
        with _SSHClient(clean_host, username.strip(), password, port=port, timeout=timeout) as cli:
            tgt = _discover_docker_target(
                cli,
                clean_host,
                remote_clinical_dir=remote_clinical_dir,
                docker_container=docker_container,
            )
            if not tgt["found"]:
                seen = ", ".join(tgt["containers_seen"][:8]) or "none"
                raise RuntimeError(
                    f"Could not locate Bahmni clinical config directory on Ubuntu Docker server {clean_host} "
                    f"(running containers: {seen})."
                )
            rc_b, out_b, err_b = cli.exec(f"BDIR=$HOME/bahmni_config_backup_{ts}; mkdir -p \"$BDIR\" && echo BACKUP_DIR=$BDIR")
            if rc_b != 0:
                raise RuntimeError(f"Failed to create host backup directory on {clean_host}: {(err_b or out_b).strip()}")
            remote_backup_dir = f"~/bahmni_config_backup_{ts}"
            for ln in out_b.splitlines():
                if ln.startswith("BACKUP_DIR="):
                    remote_backup_dir = ln.split("=", 1)[1].strip()
            qbdir = shlex.quote(remote_backup_dir)

            tmps: Dict[str, str] = {}
            for fn, lp in validated_files.items():
                tp = f"/tmp/imnid_deploy_{token}_{fn}"
                cli.upload_file(lp, tp)
                tmps[fn] = tp

            verify_curl = _build_docker_verify_curl_cmd(verify_base_url, include_dashboard=True)

            if tgt["host_dir"]:
                hdir = tgt["host_dir"]
                qhdir = shlex.quote(hdir)
                used_sudo = (not tgt["is_root"]) and (not tgt["can_write_direct"])
                backup_cmds = [
                    f"[ -f {qhdir}/{fn} ] && cp -p {qhdir}/{fn} {qbdir}/{fn} 2>/dev/null || true"
                    for fn in deployed_files
                ]
                cli.exec_privileged("; ".join(backup_cmds), use_sudo=used_sudo)

                install_cmds = [
                    f"if [ -f {qhdir}/{fn} ]; then cat {shlex.quote(tp)} > {qhdir}/{fn}; "
                    f"else cp {shlex.quote(tp)} {qhdir}/{fn} && chmod 0644 {qhdir}/{fn} && "
                    f"(chown --reference={qhdir}/app.json {qhdir}/{fn} 2>/dev/null || chown --reference={qhdir} {qhdir}/{fn} 2>/dev/null || true); fi"
                    for fn, tp in tmps.items()
                ]
                install_cmds.append("rm -f " + " ".join(shlex.quote(tp) for tp in tmps.values()))
                rc_inst, out_inst, err_inst = cli.exec_privileged(" && ".join(install_cmds), use_sudo=used_sudo)
                if rc_inst != 0:
                    rolled = _posix_host_rollback(cli, hdir, remote_backup_dir, deployed_files, use_sudo=used_sudo)
                    try:
                        cli.exec("rm -f " + " ".join(shlex.quote(tp) for tp in tmps.values()))
                    except Exception:
                        pass
                    rb_note = " Automatic rollback restored original files." if rolled else ""
                    raise RuntimeError(
                        f"Ubuntu Docker config deployment failed (exit {rc_inst}): {(err_inst or out_inst).strip()}.{rb_note}"
                    )
                _flush_docker_proxy_caches(
                    cli, tgt.get("containers_seen") or [], use_sudo_docker=bool(tgt.get("use_sudo_docker"))
                )
                json_checks = [
                    _posix_json_check_cmd(f"{qhdir}/{fn}")
                    for fn in json_files
                ]
                json_cmd = (" && ".join(json_checks) + " && echo JSON_VALID=1 || echo JSON_VALID=0") if json_checks else "echo JSON_VALID=1"
                rc2, out2, err2 = cli.exec_privileged("; ".join([json_cmd, verify_curl]), use_sudo=used_sudo)
                if rc2 != 0 and "JSON_VALID=" not in out2:
                    rolled = _posix_host_rollback(cli, hdir, remote_backup_dir, deployed_files, use_sudo=used_sudo)
                    rb_note = " Automatic rollback restored original files." if rolled else ""
                    raise RuntimeError(f"Remote verification failed (exit {rc2}): {(err2 or out2).strip()}.{rb_note}")
                if json_files and "JSON_VALID=1" not in out2:
                    rolled = _posix_host_rollback(cli, hdir, remote_backup_dir, deployed_files, use_sudo=used_sudo)
                    rb_note = " Automatic rollback restored original files." if rolled else ""
                    raise RuntimeError(f"Deployed JSON failed validation on {clean_host}. Backup at {remote_backup_dir}.{rb_note}")
                effective_dir = hdir
            else:
                cname = tgt["container"]
                cdir = tgt["container_dir"]
                assert cname and cdir
                used_sudo = bool(tgt["use_sudo_docker"])
                qc = shlex.quote(cname)
                backup_cmds = [
                    f"docker cp {shlex.quote(f'{cname}:{cdir}/{fn}')} {qbdir}/{fn} 2>/dev/null || true"
                    for fn in deployed_files
                ]
                cli.exec_privileged("; ".join(backup_cmds), use_sudo=used_sudo)
                install_cmds = [
                    f"(chmod 0644 {shlex.quote(tp)} 2>/dev/null || true) && "
                    f"docker cp {shlex.quote(tp)} {shlex.quote(f'{cname}:{cdir}/{fn}')} "
                    f"&& (docker exec -u 0 {qc} chmod 0644 {shlex.quote(f'{cdir}/{fn}')} 2>/dev/null "
                    f"|| docker exec {qc} chmod 0644 {shlex.quote(f'{cdir}/{fn}')} 2>/dev/null || true)"
                    for fn, tp in tmps.items()
                ]
                install_cmds.append("rm -f " + " ".join(shlex.quote(tp) for tp in tmps.values()))
                rc_inst, out_inst, err_inst = cli.exec_privileged(" && ".join(install_cmds), use_sudo=used_sudo)
                if rc_inst != 0:
                    rolled = _posix_container_rollback(cli, cname, cdir, remote_backup_dir, deployed_files, use_sudo_docker=used_sudo)
                    try:
                        cli.exec("rm -f " + " ".join(shlex.quote(tp) for tp in tmps.values()))
                    except Exception:
                        pass
                    rb_note = " Automatic rollback restored original files." if rolled else ""
                    raise RuntimeError(
                        f"Ubuntu Docker container deployment failed (exit {rc_inst}): {(err_inst or out_inst).strip()}.{rb_note}"
                    )
                v_checks = []
                for idx_j, fn in enumerate(json_files):
                    vtmp = f"/tmp/imnid_verify_{token}_{idx_j}_{fn}"
                    qvtmp = shlex.quote(vtmp)
                    v_checks.append(
                        f"(docker cp {shlex.quote(f'{cname}:{cdir}/{fn}')} {qvtmp} >/dev/null 2>&1 "
                        f"&& {_posix_json_check_cmd(qvtmp)}; RC=$?; rm -f {qvtmp}; [ \"$RC\" = 0 ])"
                    )
                json_cmd = (" && ".join(v_checks) + " && echo JSON_VALID=1 || echo JSON_VALID=0") if v_checks else "echo JSON_VALID=1"
                rc2, out2, err2 = cli.exec_privileged("; ".join([json_cmd, verify_curl]), use_sudo=used_sudo)
                if rc2 != 0 and "JSON_VALID=" not in out2:
                    rolled = _posix_container_rollback(cli, cname, cdir, remote_backup_dir, deployed_files, use_sudo_docker=used_sudo)
                    rb_note = " Automatic rollback restored original files." if rolled else ""
                    raise RuntimeError(f"Docker container verification failed (exit {rc2}): {(err2 or out2).strip()}.{rb_note}")
                if json_files and "JSON_VALID=1" not in out2:
                    rolled = _posix_container_rollback(cli, cname, cdir, remote_backup_dir, deployed_files, use_sudo_docker=used_sudo)
                    rb_note = " Automatic rollback restored original files." if rolled else ""
                    raise RuntimeError(f"Deployed JSON failed validation on {clean_host}. Backup at {remote_backup_dir}.{rb_note}")
                effective_dir = f"docker:{cname}:{cdir}"
                if not tgt["persistent"]:
                    persistence_warning = (
                        f"Files were copied into running container '{cname}'. Re-deploy if container is recreated without a mounted config volume."
                    )

        kv = {}
        for ln in out2.splitlines():
            if ln.startswith(("JSON_VALID=", "HTTP_APP=", "HTTP_FC=", "HTTP_DASH=")):
                k, v = ln.split("=", 1)
                kv[k.strip()] = v.strip()
        json_valid = kv.get("JSON_VALID", "1") == "1"
        if json_files and not json_valid:
            raise RuntimeError(f"Deployed JSON failed validation on {clean_host}. Backup at {remote_backup_dir}.")
        return {
            "ok": True,
            "deployment_type": "docker",
            "host": clean_host,
            "port": int(port or 22),
            "remote_clinical_dir": effective_dir,
            "remote_backup_dir": remote_backup_dir,
            "deployed_files": deployed_files,
            "used_sudo": used_sudo,
            "json_valid": json_valid,
            "http_app_status": kv.get("HTTP_APP", ""),
            "http_dashboard_status": kv.get("HTTP_DASH", ""),
            "http_fc_status": kv.get("HTTP_FC", ""),
            "persistence_warning": persistence_warning,
        }

    # ---- CentOS Bare-Metal ----
    rdir = _clean_remote_dir(remote_clinical_dir)
    qdir = shlex.quote(rdir)
    with _SSHClient(clean_host, username.strip(), password, port=port, timeout=timeout) as cli:
        w_checks = " && ".join(f"( [ ! -f {qdir}/{fn} ] || [ -w {qdir}/{fn} ] )" for fn in deployed_files)
        b_copies = "; ".join(f"[ -f {qdir}/{fn} ] && cp -p {qdir}/{fn} \"$BDIR/\" 2>/dev/null || true" for fn in deployed_files)
        b_cmd = (
            f"if [ ! -d {qdir} ]; then echo ERR_NO_DIR; exit 1; fi; "
            f"echo UID_NUM=$(id -u); "
            f"if [ -w {qdir} ] && {w_checks}; then echo CAN_WRITE=1; else echo CAN_WRITE=0; fi; "
            f"BDIR=$HOME/bahmni_config_backup_{ts}; mkdir -p \"$BDIR\"; {b_copies}; echo BACKUP_DIR=$BDIR"
        )
        rc, out, err = cli.exec(b_cmd)
        if rc != 0:
            raise RuntimeError(f"Failed to prepare remote backup in {rdir}: {(err or out).strip()}")

        remote_backup_dir = f"~/bahmni_config_backup_{ts}"
        uid_num, can_write = "", "0"
        for ln in out.splitlines():
            if ln.startswith("BACKUP_DIR="):
                remote_backup_dir = ln.split("=", 1)[1].strip()
            elif ln.startswith("UID_NUM="):
                uid_num = ln.split("=", 1)[1].strip()
            elif ln.startswith("CAN_WRITE="):
                can_write = ln.split("=", 1)[1].strip()
        used_sudo = (uid_num != "0" and can_write != "1")

        tmps = {}
        install_cmds = []
        if used_sudo:
            qbdir = shlex.quote(remote_backup_dir)
            install_cmds.append(
                "; ".join(
                    f"([ -f {qdir}/{fn} ] && [ ! -f {qbdir}/{fn} ] && cp -p {qdir}/{fn} {qbdir}/{fn} 2>/dev/null || true)"
                    for fn in deployed_files
                )
            )
        for fn, lp in validated_files.items():
            tp = f"/tmp/imnid_deploy_{token}_{fn}"
            cli.upload_file(lp, tp)
            tmps[fn] = tp
            install_cmds.append(
                f"if [ -f {qdir}/{fn} ]; then cat {shlex.quote(tp)} > {qdir}/{fn}; "
                f"else cp {shlex.quote(tp)} {qdir}/{fn} && chmod 0644 {qdir}/{fn} && "
                f"(chown --reference={qdir}/app.json {qdir}/{fn} 2>/dev/null || chown --reference={qdir} {qdir}/{fn} 2>/dev/null || true) && "
                f"(command -v restorecon >/dev/null 2>&1 && restorecon {qdir}/{fn} || true); fi"
            )
        install_cmds.append("rm -f " + " ".join(shlex.quote(tp) for tp in tmps.values()))
        rc_inst, out_inst, err_inst = cli.exec_privileged(" && ".join(install_cmds), use_sudo=used_sudo)
        if rc_inst != 0:
            rolled = _posix_host_rollback(cli, rdir, remote_backup_dir, deployed_files, use_sudo=used_sudo)
            try:
                cli.exec("rm -f " + " ".join(shlex.quote(tp) for tp in tmps.values()))
            except Exception:
                pass
            rb_note = " Automatic rollback restored original files." if rolled else ""
            raise RuntimeError(f"Remote deployment failed (exit {rc_inst}): {(err_inst or out_inst).strip()}.{rb_note}")

        json_checks = [_posix_json_check_cmd(f"{qdir}/{fn}") for fn in json_files]
        json_cmd = (" && ".join(json_checks) + " && echo JSON_VALID=1 || echo JSON_VALID=0") if json_checks else "echo JSON_VALID=1"
        verify_curl = _build_docker_verify_curl_cmd(verify_base_url, include_dashboard=True)
        verify_cmds = [json_cmd, verify_curl]
        rc2, out2, err2 = cli.exec("; ".join(verify_cmds))
        if used_sudo and json_files and "JSON_VALID=1" not in out2:
            rc2_s, out2_s, err2_s = cli.exec_privileged("; ".join(verify_cmds), use_sudo=True)
            if "JSON_VALID=" in out2_s:
                rc2, out2, err2 = rc2_s, out2_s, err2_s
        if rc2 != 0 and "JSON_VALID=" not in out2:
            rolled = _posix_host_rollback(cli, rdir, remote_backup_dir, deployed_files, use_sudo=used_sudo)
            rb_note = " Automatic rollback restored original files." if rolled else ""
            raise RuntimeError(f"Remote verification failed (exit {rc2}): {(err2 or out2).strip()}.{rb_note}")
        if json_files and "JSON_VALID=1" not in out2:
            rolled = _posix_host_rollback(cli, rdir, remote_backup_dir, deployed_files, use_sudo=used_sudo)
            rb_note = " Automatic rollback restored original files." if rolled else ""
            raise RuntimeError(f"Deployed JSON failed validation on {clean_host}. Original backup at {remote_backup_dir}.{rb_note}")

    kv = {}
    for ln in out2.splitlines():
        if ln.startswith(("JSON_VALID=", "HTTP_APP=", "HTTP_DASH=", "HTTP_FC=")):
            k, v = ln.split("=", 1)
            kv[k.strip()] = v.strip()
    json_valid = kv.get("JSON_VALID", "1") == "1"
    if json_files and not json_valid:
        raise RuntimeError(f"Deployed JSON failed validation on {clean_host}. Original backup at {remote_backup_dir}.")

    return {
        "ok": True,
        "deployment_type": "centos",
        "host": clean_host,
        "port": int(port or 22),
        "remote_clinical_dir": rdir,
        "remote_backup_dir": remote_backup_dir,
        "deployed_files": deployed_files,
        "used_sudo": used_sudo,
        "json_valid": json_valid,
        "http_app_status": kv.get("HTTP_APP", ""),
        "http_dashboard_status": kv.get("HTTP_DASH", ""),
        "http_fc_status": kv.get("HTTP_FC", ""),
    }


def rollback_configs_via_ssh(
    host: str,
    username: str,
    password: str,
    backup_dir: str,
    *,
    filenames: Tuple[str, ...] = ("app.json", "formConditions.js", "dashboard.json"),
    port: int = 22,
    remote_clinical_dir: str = DEFAULT_CLINICAL_DIR,
    timeout: int = 30,
    deployment_type: Optional[str] = None,
    docker_container: Optional[str] = None,
) -> Dict[str, Any]:
    """Restore previously backed-up Bahmni clinical configs from a timestamped remote backup directory
    across CentOS Bare-Metal, Ubuntu Docker, and Windows Docker (local or remote SSH)."""
    bdir = (backup_dir or "").strip()
    if not bdir or "bahmni_config_backup_" not in bdir:
        raise ValueError("backup_dir must point to a valid IMNID 'bahmni_config_backup_<timestamp>' directory.")
    safe_names = [_validate_clinical_filename(fn) for fn in filenames]
    mode = normalize_deployment_type(deployment_type, ssh_url=host, remote_dir=remote_clinical_dir)
    clean_host = parse_ssh_host(host)
    if not clean_host:
        raise ValueError("SSH host/IP is required.")

    if mode == "windows_docker":
        local_mode = is_local_windows_docker(clean_host, "windows_docker")
        if not local_mode and not password:
            raise ValueError("SSH password is required.")
        eff_user = (username or "").strip() or (os.environ.get("USERNAME", "") or "local" if local_mode else "")
        linux_fallback = False
        restored: List[str] = []
        with _open_windows_docker_client(clean_host, eff_user, password, port=port, timeout=timeout, local_mode=local_mode) as cli:
            tgt = _discover_windows_docker_target(cli, remote_clinical_dir=remote_clinical_dir, docker_container=docker_container)
            if tgt.get("linux_fallback"):
                linux_fallback = True
            else:
                if not tgt["found"]:
                    raise RuntimeError("Could not locate Bahmni clinical configs on Windows Docker host.")
                fn_list_ps = ", ".join(_ps_quote(fn) for fn in safe_names)
                if tgt["kind"] in ("windows_bind_mount", "windows_host") and tgt.get("host_dir"):
                    hdir = tgt["host_dir"].rstrip("\\")
                    rb_ps = (
                        "$ErrorActionPreference = 'Stop'\n"
                        f"$bdir = {_ps_quote(bdir)}; $hdir = {_ps_quote(hdir)}\n"
                        "if (-not (Test-Path -LiteralPath $bdir -PathType Container)) { throw \"Backup directory not found: $bdir\" }\n"
                        f"foreach ($f in @({fn_list_ps})) {{\n"
                        "  $src = Join-Path $bdir $f\n"
                        "  if (Test-Path -LiteralPath $src -PathType Leaf) {\n"
                        "    [IO.File]::WriteAllBytes((Join-Path $hdir $f), [IO.File]::ReadAllBytes($src))\n"
                        "    Write-Output \"RESTORED=$f\"\n"
                        "  }\n"
                        "}\n"
                    )
                    rc, out, err = _exec_powershell(cli, rb_ps)
                    if rc != 0:
                        raise RuntimeError(f"Windows host rollback failed (exit {rc}): {(err or out).strip()}")
                    effective_dir = hdir
                else:
                    cname = tgt["container"]
                    cdir = (tgt["container_dir"] or "").rstrip("/")
                    rb_ps = (
                        "$ErrorActionPreference = 'Stop'\n"
                        + _windows_find_docker_ps_snippet() + "\n"
                        "if (-not $dockerExe) { throw 'docker.exe not found on Windows host' }\n"
                        f"$bdir = {_ps_quote(bdir)}; $cname = {_ps_quote(cname)}; $cdir = {_ps_quote(cdir)}\n"
                        "if (-not (Test-Path -LiteralPath $bdir -PathType Container)) { throw \"Backup directory not found: $bdir\" }\n"
                        f"foreach ($f in @({fn_list_ps})) {{\n"
                        "  $src = Join-Path $bdir $f\n"
                        "  if (Test-Path -LiteralPath $src -PathType Leaf) {\n"
                        "    $ErrorActionPreference = 'Continue'\n"
                        "    & $dockerExe cp $src \"${cname}:${cdir}/$f\" 2>&1 | Out-Null; $cpRc = $LASTEXITCODE\n"
                        "    if ($cpRc -ne 0) { throw \"docker cp restore $f failed ($cpRc)\" }\n"
                        "    & $dockerExe exec -u 0 $cname chmod 0644 \"${cdir}/$f\" 2>$null | Out-Null\n"
                        "    $ErrorActionPreference = 'Stop'\n"
                        "    Write-Output \"RESTORED=$f\"\n"
                        "  }\n"
                        "}\n"
                    )
                    rc, out, err = _exec_powershell(cli, rb_ps)
                    if rc != 0:
                        raise RuntimeError(f"Windows Docker rollback failed (exit {rc}): {(err or out).strip()}")
                    effective_dir = f"docker:{cname}:{cdir}"
                restored = [ln.split("=", 1)[1].strip() for ln in out.splitlines() if ln.startswith("RESTORED=")]
        if linux_fallback:
            res = rollback_configs_via_ssh(
                host=host, username=username, password=password, backup_dir=backup_dir,
                filenames=tuple(safe_names), port=port, remote_clinical_dir=remote_clinical_dir,
                timeout=timeout, deployment_type="docker", docker_container=docker_container,
            )
            res["deployment_type"] = "windows_docker"
            return res
        return {
            "ok": True,
            "deployment_type": "windows_docker",
            "host": clean_host,
            "remote_clinical_dir": effective_dir,
            "backup_dir": bdir,
            "restored_files": restored,
        }

    with _SSHClient(clean_host, username.strip(), password, port=port, timeout=timeout) as cli:
        qbdir = shlex.quote(bdir)
        if mode == "docker":
            tgt = _discover_docker_target(cli, clean_host, remote_clinical_dir=remote_clinical_dir, docker_container=docker_container)
            if not tgt["found"]:
                raise RuntimeError(f"Could not locate Bahmni clinical configs on Ubuntu Docker host {clean_host}.")
            if tgt["host_dir"]:
                hdir = tgt["host_dir"]
                qhdir = shlex.quote(hdir)
                use_sudo = (not tgt["is_root"]) and (not tgt["can_write_direct"])
                cmds = [f"if [ ! -d {qbdir} ]; then echo ERR_NO_BDIR; exit 1; fi"]
                for fn in safe_names:
                    qfn = shlex.quote(fn)
                    cmds.append(f"if [ -f {qbdir}/{qfn} ]; then cat {qbdir}/{qfn} > {qhdir}/{qfn} && echo RESTORED={fn}; fi")
                rc, out, err = cli.exec_privileged("; ".join(cmds), use_sudo=use_sudo)
                if rc != 0 or "ERR_NO_BDIR" in out:
                    raise RuntimeError(f"Ubuntu Docker rollback failed (exit {rc}): {(err or out).strip()}")
                effective_dir = hdir
            else:
                cname, cdir = tgt["container"], tgt["container_dir"]
                assert cname and cdir
                qc = shlex.quote(cname)
                use_sudo = bool(tgt["use_sudo_docker"])
                cmds = [f"if [ ! -d {qbdir} ]; then echo ERR_NO_BDIR; exit 1; fi"]
                for fn in safe_names:
                    qfn = shlex.quote(fn)
                    cmds.append(
                        f"if [ -f {qbdir}/{qfn} ]; then chmod 0644 {qbdir}/{qfn} 2>/dev/null || true; "
                        f"docker cp {qbdir}/{qfn} {shlex.quote(f'{cname}:{cdir}/{fn}')} && "
                        f"(docker exec -u 0 {qc} chmod 0644 {shlex.quote(f'{cdir}/{fn}')} 2>/dev/null || true) && echo RESTORED={fn}; fi"
                    )
                rc, out, err = cli.exec_privileged("; ".join(cmds), use_sudo=use_sudo)
                if rc != 0 or "ERR_NO_BDIR" in out:
                    raise RuntimeError(f"Ubuntu Docker container rollback failed (exit {rc}): {(err or out).strip()}")
                effective_dir = f"docker:{cname}:{cdir}"
        else:
            rdir = _clean_remote_dir(remote_clinical_dir)
            qdir = shlex.quote(rdir)
            rc_p, out_p, _ = cli.exec(f"echo UID_NUM=$(id -u); [ -w {qdir} ] && echo CAN_WRITE=1 || echo CAN_WRITE=0")
            use_sudo = ("UID_NUM=0" not in out_p and "CAN_WRITE=1" not in out_p)
            cmds = [f"if [ ! -d {qbdir} ]; then echo ERR_NO_BDIR; exit 1; fi"]
            for fn in safe_names:
                qfn = shlex.quote(fn)
                cmds.append(f"if [ -f {qbdir}/{qfn} ]; then cat {qbdir}/{qfn} > {qdir}/{qfn} && echo RESTORED={fn}; fi")
            rc, out, err = cli.exec_privileged("; ".join(cmds), use_sudo=use_sudo)
            if rc != 0 or "ERR_NO_BDIR" in out:
                raise RuntimeError(f"CentOS rollback failed (exit {rc}): {(err or out).strip()}")
            effective_dir = rdir

    restored = [ln.split("=", 1)[1].strip() for ln in out.splitlines() if ln.startswith("RESTORED=")]
    return {
        "ok": True,
        "deployment_type": mode,
        "host": clean_host,
        "remote_clinical_dir": effective_dir,
        "backup_dir": bdir,
        "restored_files": restored,
    }


# ---------------------------------------------------------------------------
# CM-17 Isolated Helpers: Bahmni `customDisplayControl/` SSH Fetch & Deploy
# ---------------------------------------------------------------------------
def _parse_kv_output(text: Optional[str]) -> Dict[str, str]:
    out: Dict[str, str] = {}
    for ln in (text or "").splitlines():
        if "=" in ln:
            k, v = ln.split("=", 1)
            out[k.strip()] = v.strip()
    return out


def _derive_custom_display_control_dir(clinical_dir: Optional[str]) -> Optional[str]:
    """Derive `.../openmrs/apps/customDisplayControl` from a `.../openmrs/apps/clinical` directory.

    Supports POSIX paths (`/var/www/bahmni_config/openmrs/apps/clinical`) and Windows paths
    (`C:\\bahmni-config\\openmrs\\apps\\clinical`).
    """
    raw = (clinical_dir or "").strip()
    if not raw:
        return None
    is_win = ("\\" in raw) and ("/" not in raw)
    sep = "\\" if is_win else "/"
    cleaned = raw.rstrip("\\/")
    if not cleaned or cleaned in ("/", "\\"):
        return None
    idx = cleaned.rfind(sep)
    if idx < 0:
        return None
    parent = cleaned[:idx]
    if not parent:
        return None
    return f"{parent}{sep}customDisplayControl"


def _validate_custom_control_relpath(relpath: str) -> str:
    """Allow safe relative paths inside `customDisplayControl/` (e.g. `js/customControl.js`, `views/whoLabourCareGuide.html`)."""
    cleaned = str(relpath or "").replace("\\", "/").strip().lstrip("/")
    if not cleaned or ".." in cleaned.split("/"):
        raise ValueError(f"Invalid customDisplayControl relative path: {relpath!r}")
    parts = cleaned.split("/")
    if len(parts) != 2 or parts[0] not in ("js", "views"):
        raise ValueError(f"customDisplayControl file must live under js/ or views/: {relpath!r}")
    if not re.match(r"^[A-Za-z0-9._-]+$", parts[1]):
        raise ValueError(f"Invalid customDisplayControl filename: {relpath!r}")
    return cleaned


def fetch_custom_display_control_via_ssh(
    host: str,
    username: str,
    password: str,
    relpaths: Tuple[str, ...] = ("js/customControl.js",),
    port: int = 22,
    remote_clinical_dir: str = DEFAULT_CLINICAL_DIR,
    timeout: int = 25,
    deployment_type: Optional[str] = None,
    docker_container: Optional[str] = None,
) -> Tuple[Dict[str, Optional[str]], List[str]]:
    """Read existing `openmrs/apps/customDisplayControl/<relpath>` files (e.g. `js/customControl.js`)
    across CentOS Bare-Metal, Ubuntu Docker, and Windows Docker without failing if absent."""
    safe_rels = [_validate_custom_control_relpath(rp) for rp in relpaths]
    mode = normalize_deployment_type(deployment_type, ssh_url=host, remote_dir=remote_clinical_dir)
    clean_host = parse_ssh_host(host)
    warnings: List[str] = []
    results: Dict[str, Optional[str]] = {rp: None for rp in safe_rels}

    if mode == "windows_docker":
        local_mode = is_local_windows_docker(clean_host, "windows_docker")
        eff_user = (username or "").strip() or (os.environ.get("USERNAME", "") or "local" if local_mode else "")
        linux_fallback = False
        with _open_windows_docker_client(clean_host, eff_user, password, port=port, timeout=max(timeout, 30), local_mode=local_mode) as cli:
            tgt = _discover_windows_docker_target(cli, remote_clinical_dir=remote_clinical_dir, docker_container=docker_container)
            if tgt.get("linux_fallback"):
                linux_fallback = True
            elif tgt.get("found"):
                if tgt["kind"] in ("windows_bind_mount", "windows_host") and tgt.get("host_dir"):
                    cdc_dir = _derive_custom_display_control_dir(tgt["host_dir"])
                    if cdc_dir:
                        for rp in safe_rels:
                            win_rp = rp.replace("/", "\\")
                            results[rp] = _win_read_b64_file(cli, f"{cdc_dir}\\{win_rp}")
                elif tgt.get("container") and tgt.get("container_dir"):
                    cdc_dir = _derive_custom_display_control_dir(tgt["container_dir"])
                    if cdc_dir:
                        for rp in safe_rels:
                            results[rp] = _win_read_docker_cp_file(cli, tgt["container"], f"{cdc_dir}/{rp}")
        if linux_fallback and not local_mode:
            return fetch_custom_display_control_via_ssh(
                host=host, username=username, password=password, relpaths=tuple(safe_rels),
                port=port, remote_clinical_dir=remote_clinical_dir, timeout=timeout,
                deployment_type="docker", docker_container=docker_container,
            )
        return results, warnings

    if mode == "docker":
        with _SSHClient(clean_host, username.strip(), password, port=port, timeout=timeout) as cli:
            tgt = _discover_docker_target(cli, clean_host, remote_clinical_dir=remote_clinical_dir, docker_container=docker_container)
            if not tgt["found"]:
                return results, warnings
            if tgt["host_dir"]:
                cdc_dir = _derive_custom_display_control_dir(tgt["host_dir"])
                use_sudo = bool(tgt["use_sudo_fs"] or (not tgt["is_root"] and tgt["can_sudo"]))
                if cdc_dir:
                    for rp in safe_rels:
                        results[rp] = _read_host_file_with_sudo_fallback(cli, f"{cdc_dir}/{rp}", use_sudo=use_sudo)
            elif tgt.get("container") and tgt.get("container_dir"):
                cdc_dir = _derive_custom_display_control_dir(tgt["container_dir"])
                if cdc_dir:
                    for rp in safe_rels:
                        results[rp] = _read_container_file(cli, tgt["container"], f"{cdc_dir}/{rp}", use_sudo_docker=tgt["use_sudo_docker"])
        return results, warnings

    # CentOS bare-metal (SFTP-only probe so root never executes unnecessary sudo on absent file)
    rdir = _clean_remote_dir(remote_clinical_dir)
    cdc_dir = _derive_custom_display_control_dir(rdir)
    if cdc_dir:
        with _SSHClient(clean_host, username.strip(), password, port=port, timeout=timeout) as cli:
            for rp in safe_rels:
                results[rp] = _read_host_file_with_sudo_fallback(cli, f"{cdc_dir}/{rp}", use_sudo=False)
    return results, warnings


def deploy_custom_display_control_via_ssh(
    host: str,
    username: str,
    password: str,
    files: Dict[str, str],
    port: int = 22,
    remote_clinical_dir: str = DEFAULT_CLINICAL_DIR,
    timeout: int = 30,
    deployment_type: Optional[str] = None,
    docker_container: Optional[str] = None,
    verify_base_url: Optional[str] = None,
) -> Dict[str, Any]:
    """Back up and deploy `openmrs/apps/customDisplayControl/` files (e.g. `js/customControl.js`,
    `views/whoLabourCareGuide.html`) across CentOS Bare-Metal, Ubuntu Docker, and Windows Docker."""
    clean_host = parse_ssh_host(host)
    if not clean_host:
        raise ValueError("SSH host/IP is required.")
    if not files:
        raise ValueError("No customDisplayControl files to deploy.")

    validated: Dict[str, str] = {}
    for rel, lp in files.items():
        safe_rel = _validate_custom_control_relpath(rel)
        if not lp or not os.path.isfile(lp):
            continue
        if os.path.getsize(lp) == 0:
            raise ValueError(f"Refusing to deploy empty customDisplayControl file: {safe_rel}")
        if safe_rel.endswith(".js"):
            from backend.modules.concepts.bahmni_config_merger import validate_js_syntax
            js_err = validate_js_syntax(lp)
            if js_err:
                raise ValueError(f"Refusing to deploy {safe_rel}: JS syntax error: {js_err}")
        validated[safe_rel] = lp

    if not validated:
        raise ValueError("No readable customDisplayControl files found to deploy.")

    mode = normalize_deployment_type(deployment_type, ssh_url=host, remote_dir=remote_clinical_dir)
    ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    token = uuid.uuid4().hex[:8]
    deployed_rels = list(validated.keys())
    used_sudo = False
    flushed_caches: List[str] = []

    if mode == "windows_docker":
        local_mode = is_local_windows_docker(clean_host, "windows_docker")
        if not local_mode and not password:
            raise ValueError("SSH password is required.")
        eff_user = (username or "").strip() or (os.environ.get("USERNAME", "") or "local" if local_mode else "")
        linux_fallback = False
        effective_dir = ""
        remote_backup_dir = ""
        with _open_windows_docker_client(clean_host, eff_user, password, port=port, timeout=max(timeout, 35), local_mode=local_mode) as cli:
            tgt = _discover_windows_docker_target(cli, remote_clinical_dir=remote_clinical_dir, docker_container=docker_container)
            if tgt.get("linux_fallback"):
                linux_fallback = True
            else:
                if not tgt.get("found"):
                    raise RuntimeError("Could not locate Bahmni clinical configs on Windows Docker host.")
                staged: Dict[str, str] = {}
                for rel, lp in validated.items():
                    sname = f"imnid_cdc_{token}_{rel.replace('/', '_')}"
                    cli.upload_file(lp, sname)
                    staged[rel] = sname
                pairs_ps = ", ".join(f"@({_ps_quote(rel)}, {_ps_quote(sn)})" for rel, sn in staged.items())
                if tgt["kind"] in ("windows_bind_mount", "windows_host") and tgt.get("host_dir"):
                    cdc_dir = _derive_custom_display_control_dir(tgt["host_dir"])
                    if not cdc_dir:
                        raise RuntimeError(f"Could not derive customDisplayControl dir from {tgt['host_dir']}")
                    ps = (
                        "$ErrorActionPreference = 'Stop'\n"
                        + _ps_resolve_stage_fn() + "\n"
                        f"$bdir = Join-Path $env:USERPROFILE 'bahmni_config_backup_{ts}\\customDisplayControl'\n"
                        "New-Item -ItemType Directory -Force -Path $bdir | Out-Null\n"
                        f"$cdir = {_ps_quote(cdc_dir)}\n"
                        f"foreach ($pair in @({pairs_ps})) {{\n"
                        "  $rel = $pair[0] -replace '/', '\\\\'; $sp = Resolve-ImnidStage $pair[1]\n"
                        "  $dst = Join-Path $cdir $rel; $bk = Join-Path $bdir $rel\n"
                        "  New-Item -ItemType Directory -Force -Path (Split-Path $dst -Parent) | Out-Null\n"
                        "  New-Item -ItemType Directory -Force -Path (Split-Path $bk -Parent) | Out-Null\n"
                        "  if (Test-Path -LiteralPath $dst -PathType Leaf) { Copy-Item -LiteralPath $dst -Destination $bk -Force }\n"
                        "  [IO.File]::WriteAllBytes($dst, [IO.File]::ReadAllBytes($sp))\n"
                        "  Remove-Item -LiteralPath $sp -Force -ErrorAction SilentlyContinue\n"
                        "}\n"
                        "Write-Output \"BACKUP_DIR=$bdir\"\n"
                    )
                    rc, out, err = _exec_powershell(cli, ps)
                    if rc != 0:
                        raise RuntimeError(f"Windows customDisplayControl deploy failed (exit {rc}): {(err or out).strip()}")
                    effective_dir = cdc_dir
                    kv = _parse_kv_output(out)
                    remote_backup_dir = kv.get("BACKUP_DIR", "")
                else:
                    cname = tgt["container"]
                    cdc_dir = _derive_custom_display_control_dir(tgt["container_dir"])
                    if not cname or not cdc_dir:
                        raise RuntimeError("Could not derive container customDisplayControl path.")
                    ps = (
                        "$ErrorActionPreference = 'Stop'\n"
                        + _ps_resolve_stage_fn() + "\n"
                        + _windows_find_docker_ps_snippet() + "\n"
                        f"$bdir = Join-Path $env:USERPROFILE 'bahmni_config_backup_{ts}\\customDisplayControl'\n"
                        "New-Item -ItemType Directory -Force -Path $bdir | Out-Null\n"
                        f"$cname = {_ps_quote(cname)}; $cdir = {_ps_quote(cdc_dir)}\n"
                        f"foreach ($pair in @({pairs_ps})) {{\n"
                        "  $rel = $pair[0]; $sp = Resolve-ImnidStage $pair[1]; $sub = ($rel -split '/')[0]\n"
                        "  $ErrorActionPreference = 'Continue'\n"
                        "  & $dockerExe exec -u 0 $cname mkdir -p \"${cdir}/$sub\" 2>$null | Out-Null\n"
                        "  & $dockerExe cp $sp \"${cname}:${cdir}/$rel\" 2>&1 | Out-Null; $cpRc = $LASTEXITCODE\n"
                        "  if ($cpRc -ne 0) { throw \"docker cp $rel failed ($cpRc)\" }\n"
                        "  & $dockerExe exec -u 0 $cname chmod 0644 \"${cdir}/$rel\" 2>$null | Out-Null\n"
                        "  $ErrorActionPreference = 'Stop'\n"
                        "  Remove-Item -LiteralPath $sp -Force -ErrorAction SilentlyContinue\n"
                        "}\n"
                        "Write-Output \"BACKUP_DIR=$bdir\"\n"
                    )
                    rc, out, err = _exec_powershell(cli, ps)
                    if rc != 0:
                        raise RuntimeError(f"Windows Docker container customDisplayControl deploy failed: {(err or out).strip()}")
                    effective_dir = f"docker:{cname}:{cdc_dir}"
                    kv = _parse_kv_output(out)
                    remote_backup_dir = kv.get("BACKUP_DIR", "")
        if linux_fallback:
            res = deploy_custom_display_control_via_ssh(
                host=host, username=username, password=password, files=validated,
                port=port, remote_clinical_dir=remote_clinical_dir, timeout=timeout,
                deployment_type="docker", docker_container=docker_container, verify_base_url=verify_base_url,
            )
            res["deployment_type"] = "windows_docker"
            return res
        return {
            "ok": True,
            "deployment_type": "windows_docker",
            "host": clean_host,
            "remote_custom_dir": effective_dir,
            "remote_backup_dir": remote_backup_dir,
            "deployed_files": deployed_rels,
            "used_sudo": False,
        }

    with _SSHClient(clean_host, username.strip(), password, port=port, timeout=timeout) as cli:
        staged_linux: Dict[str, str] = {}
        for rel, lp in validated.items():
            tmp_p = f"/tmp/imnid_cdc_{token}_{rel.replace('/', '_')}"
            cli.upload_file(lp, tmp_p)
            staged_linux[rel] = tmp_p

        if mode == "docker":
            tgt = _discover_docker_target(cli, clean_host, remote_clinical_dir=remote_clinical_dir, docker_container=docker_container)
            if not tgt["found"]:
                raise RuntimeError(f"Could not locate Bahmni clinical configs on Docker host {clean_host}.")
            rc_b, out_b, _ = cli.exec(f"BDIR=\"$HOME/bahmni_config_backup_{ts}/customDisplayControl\"; mkdir -p \"$BDIR/js\" \"$BDIR/views\"; echo BACKUP_DIR=$BDIR")
            remote_backup_dir = _parse_kv_output(out_b).get("BACKUP_DIR", f"/tmp/bahmni_config_backup_{ts}/customDisplayControl")
            qbdir = shlex.quote(remote_backup_dir)

            if tgt["host_dir"]:
                cdc_dir = _derive_custom_display_control_dir(tgt["host_dir"])
                if not cdc_dir:
                    raise RuntimeError(f"Could not derive customDisplayControl dir from {tgt['host_dir']}")
                qcdc = shlex.quote(cdc_dir)
                qhdir = shlex.quote(tgt["host_dir"])
                use_sudo = (not tgt["is_root"]) and (not tgt["can_write_direct"])
                used_sudo = use_sudo
                cmds = [
                    f"mkdir -p {qcdc}/js {qcdc}/views {qbdir}/js {qbdir}/views",
                    f"chmod 0755 {qcdc} {qcdc}/js {qcdc}/views 2>/dev/null || true",
                ]
                for rel, tmp_p in staged_linux.items():
                    qrel = shlex.quote(rel)
                    qtmp = shlex.quote(tmp_p)
                    cmds.append(
                        f"if [ -f {qcdc}/{qrel} ]; then cp -a {qcdc}/{qrel} {qbdir}/{qrel} 2>/dev/null || true; fi; "
                        f"cat {qtmp} > {qcdc}/{qrel} && chmod 0644 {qcdc}/{qrel} 2>/dev/null || true; "
                        f"(chown --reference={qhdir} {qcdc}/{qrel} 2>/dev/null || true); "
                        f"rm -f {qtmp}"
                    )
                rc_d, out_d, err_d = cli.exec_privileged("; ".join(cmds), use_sudo=use_sudo)
                if rc_d != 0:
                    raise RuntimeError(f"Ubuntu Docker customDisplayControl deploy failed (exit {rc_d}): {(err_d or out_d).strip()}")
                effective_dir = cdc_dir
            else:
                cname = tgt["container"]
                cdc_dir = _derive_custom_display_control_dir(tgt["container_dir"])
                if not cname or not cdc_dir:
                    raise RuntimeError("Could not derive container customDisplayControl dir.")
                qc = shlex.quote(cname)
                qcdc = shlex.quote(cdc_dir)
                use_sudo = bool(tgt["use_sudo_docker"])
                used_sudo = use_sudo
                cmds = [
                    f"docker exec -u 0 {qc} mkdir -p {qcdc}/js {qcdc}/views",
                    f"(docker exec -u 0 {qc} chmod 0755 {qcdc} {qcdc}/js {qcdc}/views 2>/dev/null || true)",
                ]
                for rel, tmp_p in staged_linux.items():
                    qtmp = shlex.quote(tmp_p)
                    cmds.append(
                        f"docker cp {shlex.quote(f'{cname}:{cdc_dir}/{rel}')} {shlex.quote(f'{remote_backup_dir}/{rel}')} 2>/dev/null || true; "
                        f"chmod 0644 {qtmp} 2>/dev/null || true; "
                        f"docker cp {qtmp} {shlex.quote(f'{cname}:{cdc_dir}/{rel}')} && "
                        f"(docker exec -u 0 {qc} chmod 0644 {shlex.quote(f'{cdc_dir}/{rel}')} 2>/dev/null || true); "
                        f"rm -f {qtmp}"
                    )
                rc_d, out_d, err_d = cli.exec_privileged("; ".join(cmds), use_sudo=use_sudo)
                if rc_d != 0:
                    raise RuntimeError(f"Ubuntu Docker container customDisplayControl deploy failed (exit {rc_d}): {(err_d or out_d).strip()}")
                effective_dir = f"docker:{cname}:{cdc_dir}"

            flushed_caches = _flush_docker_proxy_caches(cli, tgt.get("containers_seen") or [], bool(tgt.get("use_sudo_docker")))
            http_cdc = ""
            if verify_base_url:
                try:
                    p_u = urllib.parse.urlparse(verify_base_url)
                    scheme = p_u.scheme or "https"
                    netloc = p_u.netloc or clean_host
                    cdc_url = f"{scheme}://{netloc}/bahmni_config/openmrs/apps/customDisplayControl/js/customControl.js"
                    _, out_v, _ = cli.exec(
                        f"curl -sk -o /dev/null -w '%{{http_code}}' --max-time 8 {shlex.quote(cdc_url)} 2>/dev/null || true"
                    )
                    http_cdc = (out_v or "").strip()[:10]
                except Exception:
                    http_cdc = ""
            return {
                "ok": True,
                "deployment_type": "docker",
                "host": clean_host,
                "remote_custom_dir": effective_dir,
                "remote_backup_dir": remote_backup_dir,
                "deployed_files": deployed_rels,
                "used_sudo": used_sudo,
                "proxy_cache_flushed": flushed_caches,
                "http_custom_control_status": http_cdc,
            }

        # CentOS Bare-Metal
        rdir = _clean_remote_dir(remote_clinical_dir)
        cdc_dir = _derive_custom_display_control_dir(rdir)
        if not cdc_dir:
            raise RuntimeError(f"Could not derive customDisplayControl dir from {rdir}")
        qdir = shlex.quote(rdir)
        qcdc = shlex.quote(cdc_dir)
        rc_p, out_p, _ = cli.exec(
            f"echo UID_NUM=$(id -u); [ -w {qdir} ] && echo CAN_WRITE=1 || echo CAN_WRITE=0; "
            f"BDIR=\"$HOME/bahmni_config_backup_{ts}/customDisplayControl\"; mkdir -p \"$BDIR/js\" \"$BDIR/views\"; echo BACKUP_DIR=$BDIR"
        )
        kv_p = _parse_kv_output(out_p)
        remote_backup_dir = kv_p.get("BACKUP_DIR", f"/root/bahmni_config_backup_{ts}/customDisplayControl")
        qbdir = shlex.quote(remote_backup_dir)
        use_sudo = (kv_p.get("UID_NUM") != "0") and (kv_p.get("CAN_WRITE") != "1")
        used_sudo = use_sudo

        cmds = [
            f"mkdir -p {qcdc}/js {qcdc}/views {qbdir}/js {qbdir}/views",
            f"chmod 0755 {qcdc} {qcdc}/js {qcdc}/views 2>/dev/null || true",
            f"(chown --reference={qdir} {qcdc} {qcdc}/js {qcdc}/views 2>/dev/null || true)",
        ]
        for rel, tmp_p in staged_linux.items():
            qrel = shlex.quote(rel)
            qtmp = shlex.quote(tmp_p)
            cmds.append(
                f"if [ -f {qcdc}/{qrel} ]; then cp -a {qcdc}/{qrel} {qbdir}/{qrel} 2>/dev/null || true; fi; "
                f"cat {qtmp} > {qcdc}/{qrel} && chmod 0644 {qcdc}/{qrel} 2>/dev/null || true; "
                f"(chown --reference={qdir} {qcdc}/{qrel} 2>/dev/null || true); "
                f"rm -f {qtmp}"
            )
        cmds.append(f"command -v restorecon >/dev/null 2>&1 && restorecon -RF {qcdc} 2>/dev/null || true")
        cmds.append(_build_centos_cache_flush_cmd())
        rc_d, out_d, err_d = cli.exec_privileged("; ".join(cmds), use_sudo=use_sudo)
        if rc_d != 0:
            raise RuntimeError(f"CentOS customDisplayControl deploy failed (exit {rc_d}): {(err_d or out_d).strip()}")

        http_cdc = ""
        if verify_base_url:
            try:
                p_u = urllib.parse.urlparse(verify_base_url)
                scheme = p_u.scheme or "https"
                netloc = p_u.netloc or clean_host
                cdc_url = f"{scheme}://{netloc}/bahmni_config/openmrs/apps/customDisplayControl/js/customControl.js"
                _, out_v, _ = cli.exec(
                    f"curl -sk -o /dev/null -w '%{{http_code}}' --max-time 8 {shlex.quote(cdc_url)} 2>/dev/null || true"
                )
                http_cdc = (out_v or "").strip()[:10]
            except Exception:
                http_cdc = ""

        return {
            "ok": True,
            "deployment_type": "centos",
            "host": clean_host,
            "remote_custom_dir": cdc_dir,
            "remote_backup_dir": remote_backup_dir,
            "deployed_files": deployed_rels,
            "used_sudo": used_sudo,
            "http_custom_control_status": http_cdc,
        }
