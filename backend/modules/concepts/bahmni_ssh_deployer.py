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

import datetime
import json
import os
import shlex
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
    """Resolve deployment platform to `'centos'` (default, bare-metal) or `'docker'` (Ubuntu Docker)."""
    raw_mode = (deployment_type or "").strip().lower()
    if raw_mode in ("docker", "ubuntu", "ubuntu_docker", "ubuntu-docker", "container"):
        return "docker"
    if raw_mode in ("centos", "bare_metal", "bare-metal", "baremetal", "host", "legacy"):
        return "centos"

    # Auto-detect from saved SSH URL query (?mode=docker) or docker:<container> spec
    for candidate in (ssh_url or "", remote_dir or ""):
        s = candidate.strip()
        if not s:
            continue
        low = s.lower()
        if low.startswith("docker:") or low.startswith("/docker:"):
            return "docker"
        if "mode=docker" in low:
            return "docker"
        if low.startswith("ssh://"):
            parsed = urllib.parse.urlparse(s)
            qs = urllib.parse.parse_qs(parsed.query)
            if any(v.lower() in ("docker", "ubuntu", "ubuntu_docker") for v in qs.get("mode", [])):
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
    """Normalize an SSH connection string into `ssh://<host>:<port><remote_dir>[?mode=docker]`."""
    mode = normalize_deployment_type(deployment_type, ssh_url=raw_url)
    eff_default = DEFAULT_DOCKER_DIR if mode == "docker" else default_dir
    host, port, rdir = parse_ssh_target(raw_url, default_dir=eff_default)
    if not host:
        return (raw_url or "").strip()
    rdir_clean = "/" + rdir.lstrip("/")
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
            rc = stdout.channel.recv_exit_status()
            out = stdout.read().decode("utf-8", errors="replace")
            err = stderr.read().decode("utf-8", errors="replace")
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
            "can_write_direct": can_w,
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
        hit = _probe_host_clinical_dirs(cli, _expand_clinical_candidates(raw_dir), use_sudo=use_sudo_fs)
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
    fallback_hit = _probe_host_clinical_dirs(cli, [DEFAULT_CLINICAL_DIR], use_sudo=use_sudo_fs)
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
