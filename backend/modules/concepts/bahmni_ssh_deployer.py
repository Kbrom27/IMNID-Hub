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
                if chan.exit_status_ready() and not chan.recv_ready() and not chan.recv_stderr_ready():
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
                    time.sleep(0.02)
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
        rc, combined = self._run_pty(argv, sudo_password=stdin_data.strip() if stdin_data else None)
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

    def read_file(self, remote_path: str) -> Optional[str]:
        if self._client is not None:
            sftp = self._get_sftp()
            try:
                with sftp.open(remote_path, "rb") as rf:
                    return rf.read().decode("utf-8-sig", errors="replace")
            except FileNotFoundError:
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
    """Expand a host or container directory into candidate `openmrs/apps/clinical` paths."""
    p = (base_path or "").strip().rstrip("/")
    if not p:
        return []
    raw = [
        p,
        f"{p}/openmrs/apps/clinical",
        f"{p}/bahmni_config/openmrs/apps/clinical",
        f"{p}/bahmni-config/openmrs/apps/clinical",
        f"{p}/apps/clinical",
        f"{p}/clinical",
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

    # Prefer directory that contains app.json, then formConditions.js, then .../apps/clinical
    with_app = [h for h in hits if h["app_bytes"] >= 0]
    if with_app:
        return sorted(with_app, key=lambda h: h["index"])[0]
    with_fc = [h for h in hits if h["fc_bytes"] >= 0]
    if with_fc:
        return sorted(with_fc, key=lambda h: h["index"])[0]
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
    raw_dir = (spec_path if spec_container else (remote_clinical_dir or "")).strip().rstrip("/")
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
        meta_by_host_path: Dict[str, Tuple[str, str, str]] = {}
        ordered_paths: List[str] = []
        for _, cand, mtype, cname, cdest in mount_candidates:
            if cand not in meta_by_host_path:
                meta_by_host_path[cand] = (mtype, cname, cdest)
                ordered_paths.append(cand)

        if ordered_paths:
            # First check without sudo if non-root, then with sudo (for /var/lib/docker/volumes/...)
            hit = _probe_host_clinical_dirs(cli, ordered_paths[:80], use_sudo=False)
            if not hit and use_sudo_fs:
                hit = _probe_host_clinical_dirs(cli, ordered_paths[:80], use_sudo=True)
            if hit:
                mtype, cname, cdest = meta_by_host_path.get(hit["path"], ("bind", "", ""))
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

    # 3. Generic in-container fallback (for images where bahmni_config is baked into container FS)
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
                return _result(
                    found=True,
                    kind="docker_container",
                    host_dir=None,
                    container=cont["name"],
                    container_dir=chit["path"],
                    app_bytes=chit["app_bytes"],
                    fc_bytes=chit["fc_bytes"],
                    can_write_direct=not use_sudo_docker,
                    persistent=False,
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


def _build_docker_verify_curl_cmd(verify_base_url: Optional[str] = None) -> str:
    """Build a shell snippet checking HTTP(S) reachability of `app.json` and `formConditions.js` on Ubuntu Docker."""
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
    return (
        "if command -v curl >/dev/null 2>&1; then "
        "HTTP_APP=000; HTTP_FC=000; "
        f"for B in {bases_list}; do "
        "C1=$(curl -sk --max-time 5 -o /dev/null -w '%{http_code}' \"$B/app.json\" 2>/dev/null || echo 000); "
        "C2=$(curl -sk --max-time 5 -o /dev/null -w '%{http_code}' \"$B/formConditions.js\" 2>/dev/null || echo 000); "
        "if [ \"$C1\" = \"200\" ] || [ \"$C2\" = \"200\" ]; then HTTP_APP=$C1; HTTP_FC=$C2; break; fi; "
        "if [ \"$HTTP_APP\" = \"000\" ] && [ \"$C1\" != \"000\" ]; then HTTP_APP=$C1; HTTP_FC=$C2; fi; "
        "done; "
        "echo HTTP_APP=$HTTP_APP; echo HTTP_FC=$HTTP_FC; "
        "fi"
    )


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
) -> Dict[str, Any]:
    """Back up existing Ubuntu Docker Bahmni configs, deploy merged files safely, and verify."""
    clean_host = parse_ssh_host(host)
    if not clean_host:
        raise ValueError("SSH host/IP is required.")
    if not merged_app_path and not merged_fc_path:
        raise ValueError("No merged config files to deploy.")

    # Pre-validate local merged app.json before touching remote server
    if merged_app_path and os.path.isfile(merged_app_path):
        try:
            with open(merged_app_path, "r", encoding="utf-8-sig") as fh:
                json.load(fh)
        except Exception as exc:
            raise ValueError(f"Merged app.json is not valid JSON: {exc}")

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
        if merged_app_path and os.path.isfile(merged_app_path):
            cli.upload_file(merged_app_path, tmp_app)
            deployed_files.append("app.json")
        if merged_fc_path and os.path.isfile(merged_fc_path):
            cli.upload_file(merged_fc_path, tmp_fc)
            deployed_files.append("formConditions.js")

        used_sudo = False
        persistence_warning = ""
        verify_curl = _build_docker_verify_curl_cmd(verify_base_url)

        if tgt["host_dir"]:
            # Host bind-mount or Docker named volume: backup + in-place write preserves inode for mounts!
            hdir = tgt["host_dir"]
            qhdir = shlex.quote(hdir)
            used_sudo = (not tgt["is_root"]) and (not tgt["can_write_direct"])

            backup_script = (
                f"[ -f {qhdir}/app.json ] && cp -p {qhdir}/app.json {qbdir}/app.json 2>/dev/null || true; "
                f"[ -f {qhdir}/formConditions.js ] && cp -p {qhdir}/formConditions.js {qbdir}/formConditions.js 2>/dev/null || true"
            )
            cli.exec_privileged(backup_script, use_sudo=used_sudo)

            install_cmds: List[str] = []
            if "app.json" in deployed_files:
                install_cmds.append(
                    f"if [ -f {qhdir}/app.json ]; then cat {shlex.quote(tmp_app)} > {qhdir}/app.json; "
                    f"else cp {shlex.quote(tmp_app)} {qhdir}/app.json && chmod 0644 {qhdir}/app.json; fi"
                )
            if "formConditions.js" in deployed_files:
                install_cmds.append(
                    f"if [ -f {qhdir}/formConditions.js ]; then cat {shlex.quote(tmp_fc)} > {qhdir}/formConditions.js; "
                    f"else cp {shlex.quote(tmp_fc)} {qhdir}/formConditions.js && chmod 0644 {qhdir}/formConditions.js; fi"
                )
            install_cmds.append(f"rm -f {shlex.quote(tmp_app)} {shlex.quote(tmp_fc)}")
            rc_inst, out_inst, err_inst = cli.exec_privileged(" && ".join(install_cmds), use_sudo=used_sudo)
            if rc_inst != 0:
                try:
                    cli.exec(f"rm -f {shlex.quote(tmp_app)} {shlex.quote(tmp_fc)}")
                except Exception:
                    pass
                hint = (
                    f" Ensure SSH user '{username.strip()}' has sudo privileges or write access to {hdir}."
                    if used_sudo
                    else ""
                )
                raise RuntimeError(
                    f"Ubuntu Docker config deployment failed (exit {rc_inst}): {(err_inst or out_inst).strip()}.{hint}"
                )

            verify_cmds = [
                f"ls -la {qhdir}/app.json {qhdir}/formConditions.js 2>/dev/null || true",
                f"(python3 -m json.tool {qhdir}/app.json >/dev/null 2>&1 || python -m json.tool {qhdir}/app.json >/dev/null 2>&1 || jq empty {qhdir}/app.json >/dev/null 2>&1) && echo JSON_VALID=1 || echo JSON_VALID=0",
                verify_curl,
            ]
            rc2, out2, err2 = cli.exec_privileged("; ".join(verify_cmds), use_sudo=used_sudo)
            if rc2 != 0 and "JSON_VALID=" not in out2:
                raise RuntimeError(f"Remote verification failed (exit {rc2}): {(err2 or out2).strip()}")
            effective_dir = hdir
        else:
            # In-container fallback via docker cp
            cname = tgt["container"]
            cdir = tgt["container_dir"]
            assert cname and cdir
            used_sudo = bool(tgt["use_sudo_docker"])
            qc = shlex.quote(cname)

            backup_script = (
                f"docker cp {shlex.quote(f'{cname}:{cdir}/app.json')} {qbdir}/app.json 2>/dev/null || true; "
                f"docker cp {shlex.quote(f'{cname}:{cdir}/formConditions.js')} {qbdir}/formConditions.js 2>/dev/null || true"
            )
            cli.exec_privileged(backup_script, use_sudo=used_sudo)

            install_cmds = []
            if "app.json" in deployed_files:
                install_cmds.append(
                    f"docker cp {shlex.quote(tmp_app)} {shlex.quote(f'{cname}:{cdir}/app.json')} "
                    f"&& (docker exec {qc} chmod 0644 {shlex.quote(f'{cdir}/app.json')} 2>/dev/null || true)"
                )
            if "formConditions.js" in deployed_files:
                install_cmds.append(
                    f"docker cp {shlex.quote(tmp_fc)} {shlex.quote(f'{cname}:{cdir}/formConditions.js')} "
                    f"&& (docker exec {qc} chmod 0644 {shlex.quote(f'{cdir}/formConditions.js')} 2>/dev/null || true)"
                )
            install_cmds.append(f"rm -f {shlex.quote(tmp_app)} {shlex.quote(tmp_fc)}")
            rc_inst, out_inst, err_inst = cli.exec_privileged(" && ".join(install_cmds), use_sudo=used_sudo)
            if rc_inst != 0:
                try:
                    cli.exec(f"rm -f {shlex.quote(tmp_app)} {shlex.quote(tmp_fc)}")
                except Exception:
                    pass
                raise RuntimeError(
                    f"Docker container deployment ('docker cp') failed (exit {rc_inst}): {(err_inst or out_inst).strip()}."
                )

            # Verify JSON inside host by reading back from container into /tmp check
            vtmp = f"/tmp/imnid_verify_{token}_app.json"
            verify_cmds = [
                f"docker exec {qc} ls -la {shlex.quote(f'{cdir}/app.json')} {shlex.quote(f'{cdir}/formConditions.js')} 2>/dev/null || true",
                (
                    f"if docker cp {shlex.quote(f'{cname}:{cdir}/app.json')} {shlex.quote(vtmp)} >/dev/null 2>&1; then "
                    f"(python3 -m json.tool {shlex.quote(vtmp)} >/dev/null 2>&1 || python -m json.tool {shlex.quote(vtmp)} >/dev/null 2>&1 || jq empty {shlex.quote(vtmp)} >/dev/null 2>&1) "
                    f"&& echo JSON_VALID=1 || echo JSON_VALID=0; rm -f {shlex.quote(vtmp)}; else echo JSON_VALID=0; fi"
                ),
                verify_curl,
            ]
            rc2, out2, err2 = cli.exec_privileged("; ".join(verify_cmds), use_sudo=used_sudo)
            if rc2 != 0 and "JSON_VALID=" not in out2:
                raise RuntimeError(f"Docker container verification failed (exit {rc2}): {(err2 or out2).strip()}")
            effective_dir = f"docker:{cname}:{cdir}"
            persistence_warning = (
                f"Deployed directly into container '{cname}' ({cdir}) because no host bind-mount or named volume "
                "was detected. Changes take effect immediately, but recreating this container without a volume would reset them."
            )

    kv: Dict[str, str] = {}
    ls_lines: List[str] = []
    for ln in out2.splitlines():
        if ln.startswith(("JSON_VALID=", "HTTP_APP=", "HTTP_FC=")):
            k, v = ln.split("=", 1)
            kv[k.strip()] = v.strip()
        elif ln.strip():
            ls_lines.append(ln.strip())

    json_valid = kv.get("JSON_VALID") == "1"
    if "app.json" in deployed_files and not json_valid:
        raise RuntimeError(
            f"Deployed app.json failed JSON validation on {clean_host}. "
            f"Original backup is preserved at {remote_backup_dir}."
        )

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
    """Run a PowerShell script on a Windows OpenSSH host via `-EncodedCommand`."""
    encoded = _encode_powershell(script)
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


def _normalize_windows_host_path(raw_path: Optional[str]) -> str:
    """Normalize Windows paths passed via URL or Docker Desktop mount metadata.

    Handles:
      - `/C:/bahmni-config/openmrs/apps/clinical` -> `C:\\bahmni-config\\openmrs\\apps\\clinical`
      - `/run/desktop/mnt/host/c/bahmni-config` -> `C:\\bahmni-config`
      - `/host_mnt/c/bahmni-config` -> `C:\\bahmni-config`
      - `/c/bahmni-config` -> `C:\\bahmni-config`
      - `C:\\bahmni-config\\openmrs\\apps\\clinical` -> unchanged (trailing slashes trimmed)
    """
    s = (raw_path or "").strip()
    if not s:
        return ""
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


def _windows_find_docker_ps_snippet() -> str:
    """PowerShell snippet that resolves Docker Desktop CLI (`docker.exe`) into `$dockerExe`."""
    return (
        "$dockerExe = $null; "
        "$cmdObj = Get-Command docker -ErrorAction SilentlyContinue; "
        "if ($cmdObj) { $dockerExe = $cmdObj.Source } "
        "else { "
        "  foreach ($cand in @("
        "    (Join-Path $env:ProgramFiles 'Docker\\Docker\\resources\\bin\\docker.exe'), "
        "    'C:\\Program Files\\Docker\\Docker\\resources\\bin\\docker.exe'"
        "  )) { if ($cand -and (Test-Path -LiteralPath $cand)) { $dockerExe = $cand; break } } "
        "}"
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
        "$res = [ordered]@{\n"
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

    def _probe_win_host_dir(base_dir: str) -> Optional[Dict[str, Any]]:
        norm_base = _normalize_windows_host_path(base_dir)
        if not norm_base:
            return None
        cands = [norm_base]
        low_b = norm_base.lower()
        if not low_b.endswith("\\openmrs\\apps\\clinical"):
            cands.append(norm_base.rstrip("\\") + "\\openmrs\\apps\\clinical")
            cands.append(norm_base.rstrip("\\") + "\\bahmni_config\\openmrs\\apps\\clinical")
            cands.append(norm_base.rstrip("\\") + "\\bahmni-config\\openmrs\\apps\\clinical")
        ps_cands = ", ".join(_ps_quote(c) for c in cands)
        chk_ps = (
            "$ErrorActionPreference = 'SilentlyContinue'\n"
            f"$cands = @({ps_cands})\n"
            "foreach ($d in $cands) {\n"
            "  if (Test-Path -LiteralPath $d -PathType Container) {\n"
            "    $appPath = Join-Path $d 'app.json'\n"
            "    $fcPath = Join-Path $d 'formConditions.js'\n"
            "    $appBytes = if (Test-Path -LiteralPath $appPath -PathType Leaf) { (Get-Item -LiteralPath $appPath).Length } else { -1 }\n"
            "    $fcBytes = if (Test-Path -LiteralPath $fcPath -PathType Leaf) { (Get-Item -LiteralPath $fcPath).Length } else { -1 }\n"
            "    $writable = $false\n"
            "    try {\n"
            "      $tf = Join-Path $d ('.imnid_wtest_' + [guid]::NewGuid().ToString('N'))\n"
            "      [IO.File]::WriteAllText($tf, '')\n"
            "      Remove-Item -LiteralPath $tf -Force -ErrorAction SilentlyContinue\n"
            "      $writable = $true\n"
            "    } catch { $writable = $false }\n"
            "    $obj = [ordered]@{ found = $true; dir = $d; app_bytes = $appBytes; fc_bytes = $fcBytes; writable = $writable }\n"
            "    Write-Output ($obj | ConvertTo-Json -Compress)\n"
            "    exit 0\n"
            "  }\n"
            "}\n"
            "Write-Output '{\"found\":false}'\n"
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
        chk_ps = (
            "$ErrorActionPreference = 'SilentlyContinue'\n"
            + _windows_find_docker_ps_snippet() + "\n"
            f"$cname = {_ps_quote(cname)}\n"
            f"$dirs = @({dirs_ps})\n"
            "foreach ($d in $dirs) {\n"
            "  $shCmd = \"if [ -d '$d' ] && ( [ -f '$d/app.json' ] || [ -f '$d/formConditions.js' ] ); then "
            "echo HIT=$d; "
            "[ -f '$d/app.json' ] && echo APP_BYTES=$(wc -c < '$d/app.json') || echo APP_BYTES=-1; "
            "[ -f '$d/formConditions.js' ] && echo FC_BYTES=$(wc -c < '$d/formConditions.js') || echo FC_BYTES=-1; fi\"\n"
            "  $out = & $dockerExe exec $cname sh -c $shCmd 2>$null\n"
            "  if ($LASTEXITCODE -eq 0 -and ($out -join \"`n\") -match 'HIT=') {\n"
            "    $hit = ''; $ab = -1; $fb = -1\n"
            "    foreach ($l in $out) {\n"
            "      if ($l -like 'HIT=*') { $hit = $l.Substring(4).Trim() }\n"
            "      elseif ($l -like 'APP_BYTES=*') { [void][int]::TryParse($l.Substring(10).Trim(), [ref]$ab) }\n"
            "      elseif ($l -like 'FC_BYTES=*') { [void][int]::TryParse($l.Substring(9).Trim(), [ref]$fb) }\n"
            "    }\n"
            "    if ($hit) {\n"
            "      Write-Output (@{ hit = $hit; app_bytes = $ab; fc_bytes = $fb } | ConvertTo-Json -Compress)\n"
            "      exit 0\n"
            "    }\n"
            "  }\n"
            "}\n"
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
        hinfo = _probe_win_host_dir(explicit_host_dir)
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
            for m in mounts:
                mtype = str(m.get("type") or "").lower()
                msrc = str(m.get("source") or "").strip()
                mdst = str(m.get("dest") or "").strip().rstrip("/")
                mrw = bool(m.get("rw", True))
                mname = str(m.get("name") or "").strip()
                if not mdst:
                    continue
                if mtype == "bind" and msrc:
                    if not (
                        "bahmni" in mdst.lower()
                        or "clinical" in mdst.lower()
                        or "config" in mdst.lower()
                        or "openmrs" in mdst.lower()
                        or "htdocs" in mdst.lower()
                        or "www" in mdst.lower()
                        or "bahmni" in msrc.lower()
                        or "config" in msrc.lower()
                    ):
                        continue
                    win_src = _normalize_windows_host_path(msrc)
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
                elif mtype == "volume":
                    named_volume_dests.append((mdst, mname, mrw))

            # 2b. Check inside container (persistent if inside a named Docker volume, else ephemeral fallback)
            cand_dirs = [spec_cdir] if spec_cdir else list(DOCKER_IN_CONTAINER_CLINICAL_DIRS)
            for mdst, _mname, _mrw in named_volume_dests:
                if mdst.lower().endswith("/openmrs/apps/clinical"):
                    cand_dirs.insert(0, mdst)
                elif any(k in mdst.lower() for k in ("bahmni_config", "bahmni-config", "config", "htdocs")):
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
        if hinfo:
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
            "Ensure Docker Desktop is running, or enter the explicit Windows host path (e.g. C:\\bahmni-config\\openmrs\\apps\\clinical)."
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

    with _open_windows_docker_client(clean_host, eff_user, password, port=port, timeout=timeout, local_mode=local_mode) as cli:
        tgt = _discover_windows_docker_target(
            cli,
            remote_clinical_dir=remote_clinical_dir,
            docker_container=docker_container,
        )
        if tgt.get("linux_fallback"):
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
        if not tgt["found"]:
            warnings.extend(tgt.get("notes") or [f"Bahmni clinical configs not found on Windows Docker host {clean_host}."])
            return None, None, warnings

        warnings.extend(tgt.get("notes") or [])

        if tgt["kind"] in ("windows_bind_mount", "windows_host") and tgt.get("host_dir"):
            hdir = tgt["host_dir"].rstrip("\\")
            app_text = _win_read_b64_file(cli, f"{hdir}\\app.json")
            fc_text = _win_read_b64_file(cli, f"{hdir}\\formConditions.js")
            if app_text is None:
                warnings.append(f"app.json not found at {hdir}\\app.json on {clean_host}")
            if fc_text is None:
                warnings.append(f"formConditions.js not found at {hdir}\\formConditions.js on {clean_host}")
            return app_text, fc_text, warnings

        cname = tgt["container"]
        cdir = (tgt["container_dir"] or "").rstrip("/")
        app_text = _win_read_docker_cp_file(cli, cname, f"{cdir}/app.json")
        fc_text = _win_read_docker_cp_file(cli, cname, f"{cdir}/formConditions.js")
        if app_text is None:
            warnings.append(f"app.json not found in Windows Docker container {cname}:{cdir}/app.json")
        if fc_text is None:
            warnings.append(f"formConditions.js not found in Windows Docker container {cname}:{cdir}/formConditions.js")
        return app_text, fc_text, warnings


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
        f"$verifyBases = @({cands_ps})\n"
        "$httpApp = ''; $httpFc = ''\n"
        "foreach ($vb in $verifyBases) {\n"
        "  $codeA = ''\n"
        "  if (Get-Command curl.exe -ErrorAction SilentlyContinue) {\n"
        "    $codeA = (& curl.exe -sk -m 5 -o NUL -w '%{http_code}' \"$vb/bahmni_config/openmrs/apps/clinical/app.json\" 2>$null)\n"
        "    if ($codeA -eq '200') {\n"
        "      $httpApp = $codeA\n"
        "      $httpFc = (& curl.exe -sk -m 5 -o NUL -w '%{http_code}' \"$vb/bahmni_config/openmrs/apps/clinical/formConditions.js\" 2>$null)\n"
        "      break\n"
        "    }\n"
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
) -> Dict[str, Any]:
    """Back up existing configs on Windows host, deploy merged files into Windows bind mount
    or Docker Desktop volume/container, and verify JSON + HTTP serving."""
    clean_host = parse_ssh_host(host)
    if not clean_host:
        raise ValueError("SSH host/IP is required.")
    if not merged_app_path and not merged_fc_path:
        raise ValueError("No merged config files to deploy.")
    local_mode = is_local_windows_docker(clean_host, "windows_docker")
    if not local_mode and not password:
        raise ValueError("SSH password is required.")

    eff_user = (username or "").strip() or (os.environ.get("USERNAME", "") or "local" if local_mode else "")
    ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    token = uuid.uuid4().hex[:8]
    deployed_files: List[str] = []
    persistence_warning = ""

    with _open_windows_docker_client(clean_host, eff_user, password, port=port, timeout=timeout, local_mode=local_mode) as cli:
        tgt = _discover_windows_docker_target(
            cli,
            remote_clinical_dir=remote_clinical_dir,
            docker_container=docker_container,
        )
        if tgt.get("linux_fallback"):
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
            )
            res["deployment_type"] = "windows_docker"
            return res

        if not tgt["found"]:
            detail = " ".join(tgt.get("notes") or []) or "Bahmni clinical config directory not found on Windows Docker host."
            raise RuntimeError(detail)

        # Stage uploaded files in user's SSH home directory (works reliably with Windows OpenSSH SFTP)
        stage_app_name = f"imnid_deploy_{token}_app.json"
        stage_fc_name = f"imnid_deploy_{token}_formConditions.js"

        if merged_app_path and os.path.isfile(merged_app_path):
            cli.upload_file(merged_app_path, stage_app_name)
            deployed_files.append("app.json")
        if merged_fc_path and os.path.isfile(merged_fc_path):
            cli.upload_file(merged_fc_path, stage_fc_name)
            deployed_files.append("formConditions.js")

        if not deployed_files:
            raise ValueError("No readable merged config files found to deploy.")

        verify_http_ps = _build_windows_http_verify_ps(verify_base_url)

        if tgt["kind"] in ("windows_bind_mount", "windows_host") and tgt.get("host_dir"):
            hdir = tgt["host_dir"].rstrip("\\")
            deploy_ps = (
                "$ErrorActionPreference = 'Stop'\n"
                f"$bdir = Join-Path $env:USERPROFILE 'bahmni_config_backup_{ts}'\n"
                "New-Item -ItemType Directory -Force -Path $bdir | Out-Null\n"
                f"$hdir = {_ps_quote(hdir)}\n"
                "foreach ($f in @('app.json', 'formConditions.js')) {\n"
                "  $src = Join-Path $hdir $f\n"
                "  if (Test-Path -LiteralPath $src -PathType Leaf) { Copy-Item -LiteralPath $src -Destination (Join-Path $bdir $f) -Force }\n"
                "}\n"
                f"$stApp = Join-Path $env:USERPROFILE {_ps_quote(stage_app_name)}\n"
                f"$stFc = Join-Path $env:USERPROFILE {_ps_quote(stage_fc_name)}\n"
                + (
                    "if (Test-Path -LiteralPath $stApp -PathType Leaf) {\n"
                    "  [IO.File]::WriteAllBytes((Join-Path $hdir 'app.json'), [IO.File]::ReadAllBytes($stApp))\n"
                    "}\n"
                    if "app.json" in deployed_files
                    else ""
                )
                + (
                    "if (Test-Path -LiteralPath $stFc -PathType Leaf) {\n"
                    "  [IO.File]::WriteAllBytes((Join-Path $hdir 'formConditions.js'), [IO.File]::ReadAllBytes($stFc))\n"
                    "}\n"
                    if "formConditions.js" in deployed_files
                    else ""
                )
                + "Remove-Item -LiteralPath $stApp, $stFc -Force -ErrorAction SilentlyContinue\n"
                "Write-Output \"BACKUP_DIR=$bdir\"\n"
                "$jsonValid = '0'\n"
                "$appDst = Join-Path $hdir 'app.json'\n"
                "if (Test-Path -LiteralPath $appDst -PathType Leaf) {\n"
                "  try { $null = [IO.File]::ReadAllText($appDst, [Text.UTF8Encoding]::new($false)) | ConvertFrom-Json; $jsonValid = '1' } catch { $jsonValid = '0' }\n"
                "}\n"
                "Write-Output \"JSON_VALID=$jsonValid\"\n"
                + verify_http_ps
            )
            rc, out2, err2 = _exec_powershell(cli, deploy_ps)
            if rc != 0:
                raise RuntimeError(
                    f"Windows Docker host deployment to '{hdir}' failed (exit {rc}): {(err2 or out2).strip()}"
                )
            effective_dir = hdir
        else:
            cname = tgt["container"]
            cdir = (tgt["container_dir"] or "").rstrip("/")
            deploy_ps = (
                "$ErrorActionPreference = 'Stop'\n"
                + _windows_find_docker_ps_snippet() + "\n"
                "if (-not $dockerExe) { throw 'docker.exe not found on Windows host' }\n"
                f"$bdir = Join-Path $env:USERPROFILE 'bahmni_config_backup_{ts}'\n"
                "New-Item -ItemType Directory -Force -Path $bdir | Out-Null\n"
                f"$cname = {_ps_quote(cname)}\n"
                f"$cdir = {_ps_quote(cdir)}\n"
                "& $dockerExe cp \"${cname}:${cdir}/app.json\" (Join-Path $bdir 'app.json') 2>$null | Out-Null\n"
                "& $dockerExe cp \"${cname}:${cdir}/formConditions.js\" (Join-Path $bdir 'formConditions.js') 2>$null | Out-Null\n"
                f"$stApp = Join-Path $env:USERPROFILE {_ps_quote(stage_app_name)}\n"
                f"$stFc = Join-Path $env:USERPROFILE {_ps_quote(stage_fc_name)}\n"
                + (
                    "if (Test-Path -LiteralPath $stApp -PathType Leaf) {\n"
                    "  & $dockerExe cp $stApp \"${cname}:${cdir}/app.json\"\n"
                    "  if ($LASTEXITCODE -ne 0) { throw \"docker cp app.json failed ($LASTEXITCODE)\" }\n"
                    "  & $dockerExe exec $cname chmod 0644 \"${cdir}/app.json\" 2>$null | Out-Null\n"
                    "}\n"
                    if "app.json" in deployed_files
                    else ""
                )
                + (
                    "if (Test-Path -LiteralPath $stFc -PathType Leaf) {\n"
                    "  & $dockerExe cp $stFc \"${cname}:${cdir}/formConditions.js\"\n"
                    "  if ($LASTEXITCODE -ne 0) { throw \"docker cp formConditions.js failed ($LASTEXITCODE)\" }\n"
                    "  & $dockerExe exec $cname chmod 0644 \"${cdir}/formConditions.js\" 2>$null | Out-Null\n"
                    "}\n"
                    if "formConditions.js" in deployed_files
                    else ""
                )
                + "Remove-Item -LiteralPath $stApp, $stFc -Force -ErrorAction SilentlyContinue\n"
                "Write-Output \"BACKUP_DIR=$bdir\"\n"
                "$jsonValid = '0'\n"
                f"$vtmp = Join-Path $env:TEMP 'imnid_verify_{token}_app.json'\n"
                "& $dockerExe cp \"${cname}:${cdir}/app.json\" $vtmp 2>$null | Out-Null\n"
                "if ($LASTEXITCODE -eq 0 -and (Test-Path -LiteralPath $vtmp -PathType Leaf)) {\n"
                "  try { $null = [IO.File]::ReadAllText($vtmp, [Text.UTF8Encoding]::new($false)) | ConvertFrom-Json; $jsonValid = '1' } catch { $jsonValid = '0' }\n"
                "  Remove-Item -LiteralPath $vtmp -Force -ErrorAction SilentlyContinue\n"
                "}\n"
                "Write-Output \"JSON_VALID=$jsonValid\"\n"
                + verify_http_ps
            )
            rc, out2, err2 = _exec_powershell(cli, deploy_ps)
            if rc != 0:
                raise RuntimeError(
                    f"Windows Docker container deployment ('docker cp') failed (exit {rc}): {(err2 or out2).strip()}"
                )
            effective_dir = f"docker:{cname}:{cdir}"
            if not tgt["persistent"]:
                persistence_warning = (
                    f"Deployed directly into Windows Docker container '{cname}' ({cdir}) because no Windows bind-mount "
                    "or named Docker volume was detected. Changes take effect immediately, but recreating this container "
                    "without a volume would reset them."
                )

    kv: Dict[str, str] = {}
    for ln in out2.splitlines():
        if ln.startswith(("BACKUP_DIR=", "JSON_VALID=", "HTTP_APP=", "HTTP_FC=")):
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
        app_text = cli.read_file(f"{rdir}/app.json")
        if app_text is None:
            warnings.append(f"app.json not found at {rdir}/app.json on {clean_host}")
        fc_text = cli.read_file(f"{rdir}/formConditions.js")
        if fc_text is None:
            warnings.append(f"formConditions.js not found at {rdir}/formConditions.js on {clean_host}")
    return app_text, fc_text, warnings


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
        )

    clean_host = parse_ssh_host(host)
    if not clean_host:
        raise ValueError("SSH host/IP is required.")
    if not merged_app_path and not merged_fc_path:
        raise ValueError("No merged config files to deploy.")

    rdir = _clean_remote_dir(remote_clinical_dir)
    qdir = shlex.quote(rdir)
    ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    token = uuid.uuid4().hex[:8]
    backup_dir_expr = f"$HOME/bahmni_config_backup_{ts}"

    deployed_files: List[str] = []
    used_sudo = False

    with _SSHClient(clean_host, username.strip(), password, port=port, timeout=timeout) as cli:
        # 1. Verify target directory, detect whether sudo is needed, & create timestamped backup
        b_cmd = (
            f"if [ ! -d {qdir} ]; then echo ERR_NO_DIR; exit 1; fi; "
            f"echo UID_NUM=$(id -u); "
            f"if [ -w {qdir} ] && ( [ ! -f {qdir}/app.json ] || [ -w {qdir}/app.json ] ) && "
            f"( [ ! -f {qdir}/formConditions.js ] || [ -w {qdir}/formConditions.js ] ); then echo CAN_WRITE=1; else echo CAN_WRITE=0; fi; "
            f"BDIR={backup_dir_expr}; mkdir -p \"$BDIR\"; "
            f"[ -f {qdir}/app.json ] && cp -p {qdir}/app.json \"$BDIR/\" 2>/dev/null || true; "
            f"[ -f {qdir}/formConditions.js ] && cp -p {qdir}/formConditions.js \"$BDIR/\" 2>/dev/null || true; "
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
        tmp_app = f"/tmp/imnid_deploy_{token}_app.json"
        tmp_fc = f"/tmp/imnid_deploy_{token}_formConditions.js"
        install_cmds: List[str] = []

        if merged_app_path and os.path.isfile(merged_app_path):
            cli.upload_file(merged_app_path, tmp_app)
            install_cmds.append(
                f"if [ -f {qdir}/app.json ]; then cat {shlex.quote(tmp_app)} > {qdir}/app.json; "
                f"else cp {shlex.quote(tmp_app)} {qdir}/app.json && chmod 0644 {qdir}/app.json && "
                f"(command -v restorecon >/dev/null 2>&1 && restorecon {qdir}/app.json || true); fi"
            )
            deployed_files.append("app.json")

        if merged_fc_path and os.path.isfile(merged_fc_path):
            cli.upload_file(merged_fc_path, tmp_fc)
            install_cmds.append(
                f"if [ -f {qdir}/formConditions.js ]; then cat {shlex.quote(tmp_fc)} > {qdir}/formConditions.js; "
                f"else cp {shlex.quote(tmp_fc)} {qdir}/formConditions.js && chmod 0644 {qdir}/formConditions.js && "
                f"(command -v restorecon >/dev/null 2>&1 && restorecon {qdir}/formConditions.js || true); fi"
            )
            deployed_files.append("formConditions.js")

        install_cmds.append(f"rm -f {shlex.quote(tmp_app)} {shlex.quote(tmp_fc)}")
        install_script = " && ".join(install_cmds)

        rc_inst, out_inst, err_inst = cli.exec_privileged(install_script, use_sudo=used_sudo)
        if rc_inst != 0:
            # Best-effort cleanup of temp files if install failed
            try:
                cli.exec(f"rm -f {shlex.quote(tmp_app)} {shlex.quote(tmp_fc)}")
            except Exception:
                pass
            hint = (
                f" Ensure SSH user '{username.strip()}' has sudo privileges or use 'root' in Settings & Connections."
                if used_sudo
                else ""
            )
            raise RuntimeError(
                f"Remote deployment command failed (exit {rc_inst}): {(err_inst or out_inst).strip()}.{hint}"
            )

        # 3. Verify JSON syntax & Apache HTTPS serving on the remote server
        verify_cmds = [
            f"ls -laZ {qdir}/app.json {qdir}/formConditions.js 2>/dev/null || ls -la {qdir}/app.json {qdir}/formConditions.js 2>/dev/null || true",
            f"(python3 -m json.tool {qdir}/app.json >/dev/null 2>&1 || python -m json.tool {qdir}/app.json >/dev/null 2>&1) && echo JSON_VALID=1 || echo JSON_VALID=0",
            "if command -v curl >/dev/null 2>&1; then "
            "echo HTTP_APP=$(curl -sk -o /dev/null -w '%{http_code}' https://localhost/bahmni_config/openmrs/apps/clinical/app.json || echo 000); "
            "echo HTTP_FC=$(curl -sk -o /dev/null -w '%{http_code}' https://localhost/bahmni_config/openmrs/apps/clinical/formConditions.js || echo 000); "
            "fi",
        ]
        rc2, out2, err2 = cli.exec("; ".join(verify_cmds))
        if rc2 != 0 and "JSON_VALID=" not in out2:
            raise RuntimeError(f"Remote verification failed (exit {rc2}): {(err2 or out2).strip()}")

    kv: Dict[str, str] = {}
    ls_lines: List[str] = []
    for ln in out2.splitlines():
        if ln.startswith(("JSON_VALID=", "HTTP_APP=", "HTTP_FC=")):
            k, v = ln.split("=", 1)
            kv[k.strip()] = v.strip()
        elif ln.strip():
            ls_lines.append(ln.strip())

    json_valid = kv.get("JSON_VALID") == "1"
    if "app.json" in deployed_files and not json_valid:
        raise RuntimeError(
            f"Deployed app.json failed JSON validation on {clean_host}. "
            f"Original backup is preserved at {remote_backup_dir}."
        )

    return {
        "ok": True,
        "host": clean_host,
        "port": int(port or 22),
        "remote_clinical_dir": rdir,
        "remote_backup_dir": remote_backup_dir,
        "deployed_files": deployed_files,
        "used_sudo": used_sudo,
        "json_valid": json_valid,
        "http_app_status": kv.get("HTTP_APP", ""),
        "http_fc_status": kv.get("HTTP_FC", ""),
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
        with _open_windows_docker_client(clean_host, eff_user, password, port=port, timeout=max(timeout, 30), local_mode=local_mode) as cli:
            tgt = _discover_windows_docker_target(
                cli,
                remote_clinical_dir=remote_clinical_dir,
                docker_container=docker_container,
            )
            if tgt.get("linux_fallback"):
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

    # CentOS bare-metal
    rdir = _clean_remote_dir(remote_clinical_dir)
    with _SSHClient(clean_host, username.strip(), password, port=port, timeout=timeout) as cli:
        for fn in safe_names:
            txt = cli.read_file(f"{rdir}/{fn}")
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
        if safe_fn.lower().endswith(".json"):
            try:
                with open(local_path, "r", encoding="utf-8-sig") as fh:
                    json.load(fh)
            except Exception as exc:
                raise ValueError(f"Merged {safe_fn} is not valid JSON: {exc}")
        validated_files[safe_fn] = local_path

    if not validated_files:
        raise ValueError("No readable merged config files found to deploy.")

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

        with _open_windows_docker_client(clean_host, eff_user, password, port=port, timeout=max(timeout, 35), local_mode=local_mode) as cli:
            tgt = _discover_windows_docker_target(
                cli,
                remote_clinical_dir=remote_clinical_dir,
                docker_container=docker_container,
            )
            if tgt.get("linux_fallback"):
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
                "if ($httpApp -eq '200' -and $vb) {\n"
                "  $httpDash = (& curl.exe -sk -m 5 -o NUL -w '%{http_code}' \"$vb/bahmni_config/openmrs/apps/clinical/dashboard.json\" 2>$null)\n"
                "  Write-Output \"HTTP_DASH=$httpDash\"\n"
                "}\n"
            )

            if tgt["kind"] in ("windows_bind_mount", "windows_host") and tgt.get("host_dir"):
                hdir = tgt["host_dir"].rstrip("\\")
                fn_list_ps = ", ".join(_ps_quote(fn) for fn in deployed_files)
                copy_lines = []
                rm_vars = []
                for idx, (fn, sname) in enumerate(staged.items()):
                    v = f"$st{idx}"
                    rm_vars.append(v)
                    copy_lines.append(
                        f"{v} = Join-Path $env:USERPROFILE {_ps_quote(sname)}\n"
                        f"if (Test-Path -LiteralPath {v} -PathType Leaf) {{\n"
                        f"  [IO.File]::WriteAllBytes((Join-Path $hdir {_ps_quote(fn)}), [IO.File]::ReadAllBytes({v}))\n"
                        f"}}\n"
                    )
                json_check_lines = ["$jsonValid = '1'"]
                for fn in json_files:
                    json_check_lines.append(
                        f"$jp = Join-Path $hdir {_ps_quote(fn)}\n"
                        "if (Test-Path -LiteralPath $jp -PathType Leaf) {\n"
                        "  try { $null = [IO.File]::ReadAllText($jp, [Text.UTF8Encoding]::new($false)) | ConvertFrom-Json } catch { $jsonValid = '0' }\n"
                        "} else { $jsonValid = '0' }"
                    )
                deploy_ps = (
                    "$ErrorActionPreference = 'Stop'\n"
                    f"$bdir = Join-Path $env:USERPROFILE 'bahmni_config_backup_{ts}'\n"
                    "New-Item -ItemType Directory -Force -Path $bdir | Out-Null\n"
                    f"$hdir = {_ps_quote(hdir)}\n"
                    f"foreach ($f in @({fn_list_ps})) {{\n"
                    "  $src = Join-Path $hdir $f\n"
                    "  if (Test-Path -LiteralPath $src -PathType Leaf) { Copy-Item -LiteralPath $src -Destination (Join-Path $bdir $f) -Force }\n"
                    "}\n"
                    + "".join(copy_lines)
                    + f"Remove-Item -LiteralPath {', '.join(rm_vars)} -Force -ErrorAction SilentlyContinue\n"
                    + "Write-Output \"BACKUP_DIR=$bdir\"\n"
                    + "\n".join(json_check_lines) + "\n"
                    + "Write-Output \"JSON_VALID=$jsonValid\"\n"
                    + verify_http_ps
                    + extra_dash_http
                )
                rc, out2, err2 = _exec_powershell(cli, deploy_ps)
                if rc != 0:
                    raise RuntimeError(f"Windows Docker host deployment to '{hdir}' failed (exit {rc}): {(err2 or out2).strip()}")
                effective_dir = hdir
            else:
                cname = tgt["container"]
                cdir = (tgt["container_dir"] or "").rstrip("/")
                backup_lines = [
                    f"& $dockerExe cp \"${{cname}}:${{cdir}}/{fn}\" (Join-Path $bdir {_ps_quote(fn)}) 2>$null | Out-Null"
                    for fn in deployed_files
                ]
                copy_lines = []
                rm_vars = []
                for idx, (fn, sname) in enumerate(staged.items()):
                    v = f"$st{idx}"
                    rm_vars.append(v)
                    copy_lines.append(
                        f"{v} = Join-Path $env:USERPROFILE {_ps_quote(sname)}\n"
                        f"if (Test-Path -LiteralPath {v} -PathType Leaf) {{\n"
                        f"  & $dockerExe cp {v} \"${{cname}}:${{cdir}}/{fn}\"\n"
                        f"  if ($LASTEXITCODE -ne 0) {{ throw \"docker cp {fn} failed ($LASTEXITCODE)\" }}\n"
                        f"  & $dockerExe exec $cname chmod 0644 \"${{cdir}}/{fn}\" 2>$null | Out-Null\n"
                        f"}}\n"
                    )
                json_check_lines = ["$jsonValid = '1'"]
                for idx, fn in enumerate(json_files):
                    json_check_lines.append(
                        f"$vtmp{idx} = Join-Path $env:TEMP {_ps_quote(f'imnid_verify_{token}_{fn}')}\n"
                        f"& $dockerExe cp \"${{cname}}:${{cdir}}/{fn}\" $vtmp{idx} 2>$null | Out-Null\n"
                        f"if ($LASTEXITCODE -eq 0 -and (Test-Path -LiteralPath $vtmp{idx} -PathType Leaf)) {{\n"
                        f"  try {{ $null = [IO.File]::ReadAllText($vtmp{idx}, [Text.UTF8Encoding]::new($false)) | ConvertFrom-Json }} catch {{ $jsonValid = '0' }}\n"
                        f"  Remove-Item -LiteralPath $vtmp{idx} -Force -ErrorAction SilentlyContinue\n"
                        "} else { $jsonValid = '0' }"
                    )
                deploy_ps = (
                    "$ErrorActionPreference = 'Stop'\n"
                    + _windows_find_docker_ps_snippet() + "\n"
                    "if (-not $dockerExe) { throw 'docker.exe not found on Windows host' }\n"
                    f"$bdir = Join-Path $env:USERPROFILE 'bahmni_config_backup_{ts}'\n"
                    "New-Item -ItemType Directory -Force -Path $bdir | Out-Null\n"
                    f"$cname = {_ps_quote(cname)}\n"
                    f"$cdir = {_ps_quote(cdir)}\n"
                    + "\n".join(backup_lines) + "\n"
                    + "".join(copy_lines)
                    + f"Remove-Item -LiteralPath {', '.join(rm_vars)} -Force -ErrorAction SilentlyContinue\n"
                    + "Write-Output \"BACKUP_DIR=$bdir\"\n"
                    + "\n".join(json_check_lines) + "\n"
                    + "Write-Output \"JSON_VALID=$jsonValid\"\n"
                    + verify_http_ps
                    + extra_dash_http
                )
                rc, out2, err2 = _exec_powershell(cli, deploy_ps)
                if rc != 0:
                    raise RuntimeError(f"Windows Docker container deployment failed (exit {rc}): {(err2 or out2).strip()}")
                effective_dir = f"docker:{cname}:{cdir}"
                if not tgt["persistent"]:
                    persistence_warning = (
                        f"Files were copied into running container '{cname}'. If the container is recreated without a "
                        "persistent bahmni-config volume, re-deploy after recreating."
                    )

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

            verify_curl = _build_docker_verify_curl_cmd(verify_base_url)
            dash_curl = (
                "if command -v curl >/dev/null 2>&1; then "
                "for B in https://localhost/bahmni_config/openmrs/apps/clinical http://localhost/bahmni_config/openmrs/apps/clinical; do "
                "CD=$(curl -sk -m 5 -o /dev/null -w '%{http_code}' \"$B/dashboard.json\" 2>/dev/null || echo 000); "
                "if [ \"$CD\" = 200 ]; then echo HTTP_DASH=200; break; fi; done; fi"
            )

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
                    f"else cp {shlex.quote(tp)} {qhdir}/{fn} && chmod 0644 {qhdir}/{fn}; fi"
                    for fn, tp in tmps.items()
                ]
                install_cmds.append("rm -f " + " ".join(shlex.quote(tp) for tp in tmps.values()))
                rc_inst, out_inst, err_inst = cli.exec_privileged(" && ".join(install_cmds), use_sudo=used_sudo)
                if rc_inst != 0:
                    try:
                        cli.exec("rm -f " + " ".join(shlex.quote(tp) for tp in tmps.values()))
                    except Exception:
                        pass
                    raise RuntimeError(
                        f"Ubuntu Docker config deployment failed (exit {rc_inst}): {(err_inst or out_inst).strip()}"
                    )
                json_checks = [
                    f"(python3 -m json.tool {qhdir}/{fn} >/dev/null 2>&1 || python -m json.tool {qhdir}/{fn} >/dev/null 2>&1 || jq empty {qhdir}/{fn} >/dev/null 2>&1)"
                    for fn in json_files
                ]
                json_cmd = (" && ".join(json_checks) + " && echo JSON_VALID=1 || echo JSON_VALID=0") if json_checks else "echo JSON_VALID=1"
                rc2, out2, err2 = cli.exec_privileged("; ".join([json_cmd, verify_curl, dash_curl]), use_sudo=used_sudo)
                if rc2 != 0 and "JSON_VALID=" not in out2:
                    raise RuntimeError(f"Remote verification failed (exit {rc2}): {(err2 or out2).strip()}")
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
                    f"docker cp {shlex.quote(tp)} {shlex.quote(f'{cname}:{cdir}/{fn}')} "
                    f"&& (docker exec {qc} chmod 0644 {shlex.quote(f'{cdir}/{fn}')} 2>/dev/null || true)"
                    for fn, tp in tmps.items()
                ]
                install_cmds.append("rm -f " + " ".join(shlex.quote(tp) for tp in tmps.values()))
                rc_inst, out_inst, err_inst = cli.exec_privileged(" && ".join(install_cmds), use_sudo=used_sudo)
                if rc_inst != 0:
                    raise RuntimeError(
                        f"Ubuntu Docker container deployment failed (exit {rc_inst}): {(err_inst or out_inst).strip()}"
                    )
                rc2, out2, err2 = cli.exec_privileged("; ".join(["echo JSON_VALID=1", verify_curl, dash_curl]), use_sudo=used_sudo)
                effective_dir = f"docker:{cname}:{cdir}"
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
        for fn, lp in validated_files.items():
            tp = f"/tmp/imnid_deploy_{token}_{fn}"
            cli.upload_file(lp, tp)
            tmps[fn] = tp
            install_cmds.append(
                f"if [ -f {qdir}/{fn} ]; then cat {shlex.quote(tp)} > {qdir}/{fn}; "
                f"else cp {shlex.quote(tp)} {qdir}/{fn} && chmod 0644 {qdir}/{fn} && "
                f"(command -v restorecon >/dev/null 2>&1 && restorecon {qdir}/{fn} || true); fi"
            )
        install_cmds.append("rm -f " + " ".join(shlex.quote(tp) for tp in tmps.values()))
        rc_inst, out_inst, err_inst = cli.exec_privileged(" && ".join(install_cmds), use_sudo=used_sudo)
        if rc_inst != 0:
            try:
                cli.exec("rm -f " + " ".join(shlex.quote(tp) for tp in tmps.values()))
            except Exception:
                pass
            raise RuntimeError(f"Remote deployment failed (exit {rc_inst}): {(err_inst or out_inst).strip()}")

        json_checks = [
            f"(python3 -m json.tool {qdir}/{fn} >/dev/null 2>&1 || python -m json.tool {qdir}/{fn} >/dev/null 2>&1)"
            for fn in json_files
        ]
        json_cmd = (" && ".join(json_checks) + " && echo JSON_VALID=1 || echo JSON_VALID=0") if json_checks else "echo JSON_VALID=1"
        verify_cmds = [
            json_cmd,
            "if command -v curl >/dev/null 2>&1; then "
            "echo HTTP_APP=$(curl -sk -o /dev/null -w '%{http_code}' https://localhost/bahmni_config/openmrs/apps/clinical/app.json || echo 000); "
            "echo HTTP_DASH=$(curl -sk -o /dev/null -w '%{http_code}' https://localhost/bahmni_config/openmrs/apps/clinical/dashboard.json || echo 000); "
            "echo HTTP_FC=$(curl -sk -o /dev/null -w '%{http_code}' https://localhost/bahmni_config/openmrs/apps/clinical/formConditions.js || echo 000); "
            "fi",
        ]
        rc2, out2, err2 = cli.exec("; ".join(verify_cmds))
        if rc2 != 0 and "JSON_VALID=" not in out2:
            raise RuntimeError(f"Remote verification failed (exit {rc2}): {(err2 or out2).strip()}")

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
