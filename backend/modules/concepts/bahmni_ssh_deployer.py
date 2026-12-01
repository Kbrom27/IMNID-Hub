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
import os
import shlex
import tempfile
import time
import urllib.parse
import uuid
from typing import Any, Dict, List, Optional, Tuple

DEFAULT_CLINICAL_DIR = "/var/www/bahmni_config/openmrs/apps/clinical"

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


def format_ssh_url(raw_url: str, default_dir: str = DEFAULT_CLINICAL_DIR) -> str:
    """Normalize an SSH connection string into `ssh://<host>:<port><remote_dir>`."""
    host, port, rdir = parse_ssh_target(raw_url, default_dir=default_dir)
    if not host:
        return (raw_url or "").strip()
    rdir_clean = "/" + rdir.lstrip("/")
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
# High-level SSH operations for Bahmni clinical configs
# ---------------------------------------------------------------------------
def test_ssh_connection(
    host: str,
    username: str,
    password: str,
    port: int = 22,
    remote_clinical_dir: str = DEFAULT_CLINICAL_DIR,
    timeout: int = 15,
) -> Dict[str, Any]:
    """Verify SSH login and inspect the remote Bahmni clinical config directory."""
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
) -> Tuple[Optional[str], Optional[str], List[str]]:
    """Read existing `app.json` and `formConditions.js` from the Bahmni server over SSH/SFTP."""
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
) -> Dict[str, Any]:
    """Back up existing CentOS configs, deploy merged files in-place (SELinux-safe), and verify."""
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
