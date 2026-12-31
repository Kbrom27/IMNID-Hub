import os
import sys
import time
import requests
import urllib3
import re
from typing import Dict, Any, Optional, Union
import socket

from backend.core.tls import request_with_tls_fallback, resolve_tls_verify

def is_running_in_docker() -> bool:
    """
    Check if the current process is running inside a Docker container.
    """
    if getattr(sys, 'frozen', False):
        return False
    if sys.platform == "win32":
        return False
    if os.environ.get("IMNID_RUNNING_IN_DOCKER", "").lower() in ("true", "1", "yes"):
        return True
    if os.environ.get("RUNNING_IN_DOCKER", "").lower() in ("true", "1", "yes"):
        return True
    if os.path.exists("/.dockerenv"):
        return True
    try:
        with open("/proc/1/cgroup", "rt") as f:
            c = f.read()
            if "docker" in c or "containerd" in c or "kubepods" in c:
                return True
    except Exception:
        pass
    return False

def can_resolve_host(hostname: str) -> bool:
    """
    Checks if a given hostname can be resolved via DNS.
    """
    try:
        socket.gethostbyname(hostname)
        return True
    except Exception:
        return False

def normalize_container_url(url: str) -> str:
    """
    Normalizes URLs for execution:
    - Fixes missing slashes (e.g. 'http:localhost' -> 'http://localhost')
    - Ensures scheme (e.g. 'localhost:8080' -> 'http://localhost:8080')
    - When running natively (outside Docker), 'host.docker.internal' is rewritten
      to 'localhost' so local services (DHIS2, OpenMRS) connect reliably.
    - When running inside Docker, 'localhost' points to the container itself.
      To reach host services, map localhost to 'host.docker.internal' (or gateway IP).
      Preserves 127.0.0.1 on backend container port (8085) and test mock ports (>10000).
    """
    if not url:
        return url
    url = url.strip()
    if url.lower().startswith("ssh://"):
        if is_running_in_docker():
            m_ssh = re.match(r"^(ssh://(?:[^@]+@)?)(localhost|127\.0\.0\.1)(:\d+)?(/.*)?$", url, re.I)
            if m_ssh:
                prefix, _host, port_str, rest = m_ssh.groups()
                target_host = "host.docker.internal" if can_resolve_host("host.docker.internal") else "172.17.0.1"
                return f"{prefix}{target_host}{port_str or ''}{rest or ''}"
        return url
    if re.match(r"^https?:[^\/]", url):
        url = re.sub(r"^(https?):", r"\1://", url)
    elif not url.startswith("http://") and not url.startswith("https://"):
        url = f"http://{url}"

    # If running natively or host.docker.internal cannot be resolved, rewrite to localhost
    if not is_running_in_docker() or not can_resolve_host("host.docker.internal"):
        if "host.docker.internal" in url:
            url = url.replace("host.docker.internal", "localhost")

    # Only rewrite localhost -> host.docker.internal IF we are inside a Docker container
    if is_running_in_docker():
        m = re.match(r"^(https?://)(localhost|127\.0\.0\.1)(:\d+)?(/.*)?$", url)
        if m:
            scheme, host, port_str, path = m.groups()
            port = int(port_str[1:]) if port_str else (443 if scheme.startswith("https") else 80)
            
            # If it's the backend itself (port 8085), stay on container localhost
            if port == 8085:
                return url

            # If it's a test mock server on dynamic ephemeral port (>10000) on 127.0.0.1, stay on 127.0.0.1
            if host == "127.0.0.1" and port >= 10000:
                return url

            p_str = port_str or ""
            p_path = path or ""
            target_host = "host.docker.internal" if can_resolve_host("host.docker.internal") else "172.17.0.1"
            return f"{scheme}{target_host}{p_str}{p_path}"

    return url

_DHIS2_WEB_SUFFIX_RE = re.compile(r"/dhis-web-[a-z0-9-]+(?:/.*)?$", re.IGNORECASE)


def strip_dhis2_web_suffix(url: str) -> str:
    """Strip DHIS2 web UI suffixes such as ``/dhis-web-login/`` while keeping context paths like ``/dhis``."""
    clean = str(url or "").strip().rstrip("/")
    if not clean:
        return clean
    stripped = _DHIS2_WEB_SUFFIX_RE.sub("", clean).rstrip("/")
    return stripped or clean


def _normalize_dhis2_info_url(norm_base: str) -> str:
    clean = strip_dhis2_web_suffix(norm_base)
    if clean.lower().endswith("/api"):
        return f"{clean}/system/info"
    return f"{clean}/api/system/info"


def _normalize_openmrs_session_url(norm_base: str) -> str:
    clean = norm_base.rstrip("/")
    lower = clean.lower()
    if lower.endswith("/ws/rest/v1/session"):
        return clean
    if lower.endswith("/ws/rest/v1"):
        return f"{clean}/session"
    if "/ws/rest/" in lower:
        return f"{clean}/session"
    if lower.endswith("/openmrs"):
        return f"{clean}/ws/rest/v1/session"
    return f"{clean}/openmrs/ws/rest/v1/session"


def test_dhis2(
    base_url: str,
    username: Optional[str],
    password: Optional[str],
    *,
    tls_verify: Optional[Union[bool, str]] = None,
    ca_cert_pem: Optional[str] = None,
) -> Dict[str, Any]:
    norm_base = normalize_container_url(base_url)
    url = _normalize_dhis2_info_url(norm_base)
    start = time.time()
    verify_arg = tls_verify if isinstance(tls_verify, str) else resolve_tls_verify(
        verify_tls=tls_verify, ca_cert_pem=ca_cert_pem, system="dhis2"
    )
    try:
        auth = (username, password) if username and password else None
        res, used_self_signed = request_with_tls_fallback(
            lambda v: requests.get(url, auth=auth, timeout=8, headers={"Accept": "application/json"}, verify=v),
            url,
            verify_arg=verify_arg,
            ca_cert_pem=ca_cert_pem,
        )
        elapsed = round((time.time() - start) * 1000, 1)
        if res.status_code == 200:
            if "application/json" in res.headers.get("content-type", "").lower():
                try:
                    data = res.json()
                    return {
                        "ok": True,
                        "status": "connected",
                        "latency_ms": elapsed,
                        "details": {
                            "version": data.get("version", "OK"),
                            "buildTime": data.get("buildTime", ""),
                            "systemName": data.get("systemName", "DHIS2"),
                            "tls": "self_signed_lan" if used_self_signed else "verified",
                        }
                    }
                except Exception:
                    pass
            # Status 200 with HTML login page
            return {
                "ok": False,
                "status": "unauthorized",
                "latency_ms": elapsed,
                "error": "DHIS2 returned HTML login page. Authentication required."
            }
        elif res.status_code in (401, 403):
            return {"ok": False, "status": "unauthorized", "latency_ms": elapsed, "error": f"Invalid DHIS2 credentials (HTTP {res.status_code})"}
        elif res.status_code == 302:
            return {"ok": False, "status": "unauthorized", "latency_ms": elapsed, "error": "DHIS2 redirected to login page. Authentication required."}
        else:
            body_snippet = res.text[:300].strip().replace("\n", " ")
            return {
                "ok": False,
                "status": "error",
                "latency_ms": elapsed,
                "error": f"DHIS2 HTTP {res.status_code}",
                "response_body": body_snippet
            }
    except requests.exceptions.SSLError as e:
        return {"ok": False, "status": "tls_error", "latency_ms": 0, "error": f"TLS certificate verification failed: {e}"}
    except requests.exceptions.ConnectionError:
        return {"ok": False, "status": "unreachable", "latency_ms": 0, "error": "Connection refused or server host unreachable"}
    except Exception as e:
        return {"ok": False, "status": "error", "latency_ms": 0, "error": str(e)}

def test_openmrs(
    base_url: str,
    username: Optional[str],
    password: Optional[str],
    *,
    tls_verify: Optional[Union[bool, str]] = None,
    ca_cert_pem: Optional[str] = None,
) -> Dict[str, Any]:
    norm_base = normalize_container_url(base_url)
    url = _normalize_openmrs_session_url(norm_base)
    start = time.time()
    verify_arg = tls_verify if isinstance(tls_verify, str) else resolve_tls_verify(
        verify_tls=tls_verify, ca_cert_pem=ca_cert_pem, system="openmrs"
    )
    try:
        auth = (username, password) if username and password else None
        res, used_self_signed = request_with_tls_fallback(
            lambda v: requests.get(url, auth=auth, timeout=8, verify=v),
            url,
            verify_arg=verify_arg,
            ca_cert_pem=ca_cert_pem,
        )
        elapsed = round((time.time() - start) * 1000, 1)
        if res.status_code == 200:
            try:
                data = res.json()
            except ValueError:
                return {
                    "ok": False,
                    "status": "error",
                    "latency_ms": elapsed,
                    "error": "Server returned HTML or non-JSON instead of OpenMRS REST API. Verify the OpenMRS URL and port.",
                }
            if data.get("authenticated") is True:
                user_obj = data.get("user", {})
                return {
                    "ok": True,
                    "status": "connected",
                    "latency_ms": elapsed,
                    "details": {
                        "user": user_obj.get("display", user_obj.get("username", "Authenticated")),
                        "sessionId": data.get("sessionId", ""),
                        "tls": "self_signed_lan" if used_self_signed else "verified",
                    }
                }
            else:
                return {"ok": False, "status": "unauthorized", "latency_ms": elapsed, "error": "Invalid OpenMRS credentials (unauthenticated session)"}
        elif res.status_code == 401:
            return {"ok": False, "status": "unauthorized", "latency_ms": elapsed, "error": "Invalid OpenMRS credentials (401)"}
        else:
            return {"ok": False, "status": "error", "latency_ms": elapsed, "error": f"OpenMRS HTTP {res.status_code}"}
    except requests.exceptions.SSLError as e:
        return {"ok": False, "status": "tls_error", "latency_ms": 0, "error": f"TLS certificate verification failed: {e}"}
    except requests.exceptions.ConnectionError:
        return {"ok": False, "status": "unreachable", "latency_ms": 0, "error": "Connection refused or server host unreachable"}
    except Exception as e:
        return {"ok": False, "status": "error", "latency_ms": 0, "error": str(e)}

def test_bahmni(
    base_url: str,
    username: Optional[str],
    password: Optional[str],
    *,
    tls_verify: Optional[Union[bool, str]] = None,
    ca_cert_pem: Optional[str] = None,
) -> Dict[str, Any]:
    # Bahmni shares OpenMRS REST session endpoint
    return test_openmrs(base_url, username, password, tls_verify=tls_verify, ca_cert_pem=ca_cert_pem)

def test_bahmni_ssh(base_url: str, username: Optional[str], password: Optional[str]) -> Dict[str, Any]:
    from backend.modules.concepts.bahmni_ssh_deployer import (
        DEFAULT_CLINICAL_DIR,
        DEFAULT_DOCKER_DIR,
        is_local_windows_docker,
        normalize_deployment_type,
        parse_ssh_target,
        test_ssh_connection,
    )

    deploy_mode = normalize_deployment_type(None, ssh_url=base_url)
    is_docker_mode = deploy_mode in ("docker", "windows_docker")
    default_dir = DEFAULT_DOCKER_DIR if is_docker_mode else DEFAULT_CLINICAL_DIR
    host, port, remote_dir = parse_ssh_target(base_url, default_dir=default_dir)
    if not host:
        return {"ok": False, "status": "not_configured", "latency_ms": 0, "error": "SSH host/IP not configured"}
    local_win = is_local_windows_docker(host, deploy_mode, ssh_url=base_url, remote_dir=remote_dir)
    if not password and not local_win:
        return {
            "ok": False,
            "status": "not_configured",
            "latency_ms": 0,
            "error": "SSH password is required for Bahmni Server (SSH). Enter your SSH password, click Save Changes, then click Test Connection.",
        }

    default_user = "Administrator" if deploy_mode == "windows_docker" else "root"
    start = time.time()
    try:
        info = test_ssh_connection(
            host=host,
            username=(username or default_user).strip() or default_user,
            password=password or "",
            port=port,
            remote_clinical_dir=remote_dir,
            timeout=20 if deploy_mode == "windows_docker" else (15 if deploy_mode == "docker" else 10),
            deployment_type=deploy_mode,
        )
        elapsed = round((time.time() - start) * 1000, 1)
        if not info.get("dir_exists"):
            return {
                "ok": False,
                "status": "error",
                "latency_ms": elapsed,
                "error": info.get("message")
                or f"SSH login succeeded on {info.get('remote_hostname')}, but directory not found: {remote_dir}",
            }
        platform_name = (
            "Windows (Docker)"
            if deploy_mode == "windows_docker"
            else ("Ubuntu (Docker)" if deploy_mode == "docker" else "CentOS (Bare-Metal)")
        )
        can_write = bool(info.get("can_write_direct")) or bool(info.get("can_sudo"))
        details: Dict[str, Any] = {
            "platform": platform_name,
            "hostname": info.get("remote_hostname", host),
            "clinical_dir": info.get("remote_clinical_dir") or remote_dir,
            "app_json_bytes": info.get("app_json_bytes", 0),
            "formConditions_js_bytes": info.get("form_conditions_bytes", 0),
            "writable": can_write,
        }
        if not can_write:
            details["warning"] = (
                "Connected read-only: user cannot write clinical configs directly and does not have sudo."
            )
        if info.get("transport") == "local_windows":
            details["transport"] = "Local Windows (no SSH)"
        if is_docker_mode:
            if info.get("docker_container"):
                details["docker_container"] = info["docker_container"]
            if info.get("target_kind"):
                details["target_kind"] = info["target_kind"]
            details["persistent"] = info.get("persistent", True)
        return {
            "ok": True,
            "status": "connected",
            "latency_ms": elapsed,
            "details": details,
        }
    except Exception as e:
        return {"ok": False, "status": "unreachable", "latency_ms": 0, "error": str(e)}

def test_redcap(
    base_url: str,
    token: Optional[str],
    *,
    tls_verify: Optional[Union[bool, str]] = None,
    ca_cert_pem: Optional[str] = None,
) -> Dict[str, Any]:
    norm_base = normalize_container_url(base_url)
    start = time.time()
    verify_arg = tls_verify if isinstance(tls_verify, str) else resolve_tls_verify(
        verify_tls=tls_verify, ca_cert_pem=ca_cert_pem, system="redcap"
    )
    try:
        if not token:
            return {"ok": False, "status": "not_configured", "latency_ms": 0, "error": "REDCap API token not configured"}
        payload = {
            "token": token,
            "content": "version",
            "format": "json"
        }
        res, _ = request_with_tls_fallback(
            lambda v: requests.post(norm_base, data=payload, timeout=8, verify=v),
            norm_base,
            verify_arg=verify_arg,
            ca_cert_pem=ca_cert_pem,
        )
        elapsed = round((time.time() - start) * 1000, 1)
        if res.status_code == 200 and res.text:
            return {
                "ok": True,
                "status": "connected",
                "latency_ms": elapsed,
                "details": {"version": res.text.strip()}
            }
        else:
            return {"ok": False, "status": "error", "latency_ms": elapsed, "error": f"REDCap response: {res.text[:100]}"}
    except requests.exceptions.SSLError as e:
        return {"ok": False, "status": "tls_error", "latency_ms": 0, "error": f"TLS certificate verification failed: {e}"}
    except requests.exceptions.ConnectionError:
        return {"ok": False, "status": "unreachable", "latency_ms": 0, "error": "REDCap server host unreachable"}
    except Exception as e:
        return {"ok": False, "status": "error", "latency_ms": 0, "error": str(e)}

def test_fhir_server(
    base_url: str,
    username: Optional[str] = None,
    password: Optional[str] = None,
    *,
    tls_verify: Optional[Union[bool, str]] = None,
    ca_cert_pem: Optional[str] = None,
) -> Dict[str, Any]:
    norm_base = normalize_container_url(base_url).rstrip("/")
    url = f"{norm_base}/metadata"
    start = time.time()
    verify_arg = tls_verify if isinstance(tls_verify, str) else resolve_tls_verify(
        verify_tls=tls_verify, ca_cert_pem=ca_cert_pem, system="fhir_shr"
    )
    try:
        headers = {"Accept": "application/fhir+json, application/json"}
        auth = None
        if username and password:
            auth = (username, password)
        elif password and not username:
            headers["Authorization"] = f"Bearer {password}"
        res, used_self_signed = request_with_tls_fallback(
            lambda v: requests.get(url, auth=auth, headers=headers, timeout=10, verify=v),
            url,
            verify_arg=verify_arg,
            ca_cert_pem=ca_cert_pem,
        )
        elapsed = round((time.time() - start) * 1000, 1)
        if res.status_code == 200:
            try:
                data = res.json()
            except ValueError:
                return {"ok": False, "status": "error", "latency_ms": elapsed, "error": "Server did not return FHIR CapabilityStatement JSON."}
            if data.get("resourceType") == "CapabilityStatement":
                return {
                    "ok": True,
                    "status": "connected",
                    "latency_ms": elapsed,
                    "details": {
                        "fhirVersion": data.get("fhirVersion", "R4"),
                        "software": (data.get("software") or {}).get("name", "FHIR Server"),
                        "tls": "self_signed_lan" if used_self_signed else "verified",
                    },
                }
            return {"ok": False, "status": "error", "latency_ms": elapsed, "error": f"Unexpected FHIR resourceType: {data.get('resourceType')}"}
        if res.status_code in (401, 403):
            return {"ok": False, "status": "unauthorized", "latency_ms": elapsed, "error": f"FHIR server authentication failed (HTTP {res.status_code})"}
        return {"ok": False, "status": "error", "latency_ms": elapsed, "error": f"FHIR HTTP {res.status_code}"}
    except requests.exceptions.SSLError as e:
        return {"ok": False, "status": "tls_error", "latency_ms": 0, "error": f"TLS certificate verification failed: {e}"}
    except requests.exceptions.ConnectionError:
        return {"ok": False, "status": "unreachable", "latency_ms": 0, "error": "FHIR server host unreachable"}
    except Exception as e:
        return {"ok": False, "status": "error", "latency_ms": 0, "error": str(e)}


def test_mediator(
    base_url: str,
    *,
    tls_verify: Optional[Union[bool, str]] = None,
    ca_cert_pem: Optional[str] = None,
) -> Dict[str, Any]:
    norm_base = normalize_container_url(base_url).rstrip("/")
    candidates = [f"{norm_base}/health"]
    embedded_url = None
    if not is_running_in_docker():
        low = norm_base.lower()
        if "mediator:8000" in low or low in ("http://localhost:8000", "http://127.0.0.1:8000"):
            from backend.core.config import settings as _app_settings
            if "mediator:8000" in low:
                candidates.append("http://127.0.0.1:8000/health")
            embedded_url = f"http://127.0.0.1:{_app_settings.BACKEND_PORT}/api/health"
            if embedded_url not in candidates:
                candidates.append(embedded_url)

    verify_arg = tls_verify if isinstance(tls_verify, str) else resolve_tls_verify(
        verify_tls=tls_verify, ca_cert_pem=ca_cert_pem, system="mediator"
    )
    last_err = "Mediator service not responding or offline"
    for url in candidates:
        start = time.time()
        try:
            res, _ = request_with_tls_fallback(
                lambda v: requests.get(url, timeout=4, verify=v),
                url,
                verify_arg=verify_arg,
                ca_cert_pem=ca_cert_pem,
            )
            elapsed = round((time.time() - start) * 1000, 1)
            if res.status_code == 200:
                details = res.json() if res.headers.get("content-type", "").startswith("application/json") else {"status": "healthy"}
                if embedded_url and url == embedded_url and isinstance(details, dict):
                    details = {**details, "mode": "embedded_unified_mediator"}
                return {
                    "ok": True,
                    "status": "connected",
                    "latency_ms": elapsed,
                    "details": details,
                }
            last_err = f"Mediator HTTP {res.status_code}"
        except requests.exceptions.SSLError as e:
            return {"ok": False, "status": "tls_error", "latency_ms": 0, "error": f"TLS certificate verification failed: {e}"}
        except requests.exceptions.ConnectionError:
            continue
        except Exception as e:
            last_err = str(e)
            continue
    return {"ok": False, "status": "unreachable", "latency_ms": 0, "error": last_err}

def test_system_connection(
    system: str,
    base_url: str,
    username: Optional[str] = None,
    secret: Optional[str] = None,
    *,
    tls_verify: Optional[Union[bool, str]] = None,
    ca_cert_pem: Optional[str] = None,
) -> Dict[str, Any]:
    norm_url = normalize_container_url(base_url)
    sys_lower = system.lower()
    if sys_lower in ("dhis2", "dhis2_online", "dhis2_offline", "dhis2_moh", "moh", "moh_dhis2"):
        return test_dhis2(norm_url, username, secret, tls_verify=tls_verify, ca_cert_pem=ca_cert_pem)
    elif sys_lower in ("openmrs", "openmrs3"):
        return test_openmrs(norm_url, username, secret, tls_verify=tls_verify, ca_cert_pem=ca_cert_pem)
    elif sys_lower == "bahmni":
        return test_bahmni(norm_url, username, secret, tls_verify=tls_verify, ca_cert_pem=ca_cert_pem)
    elif sys_lower == "bahmni_ssh":
        return test_bahmni_ssh(base_url, username, secret)
    elif sys_lower == "redcap":
        return test_redcap(norm_url, secret, tls_verify=tls_verify, ca_cert_pem=ca_cert_pem)
    elif sys_lower in ("fhir", "fhir_shr", "shr"):
        return test_fhir_server(norm_url, username, secret, tls_verify=tls_verify, ca_cert_pem=ca_cert_pem)
    elif sys_lower == "mediator":
        return test_mediator(norm_url, tls_verify=tls_verify, ca_cert_pem=ca_cert_pem)
    else:
        return {"ok": False, "status": "unsupported", "error": f"Unknown system {system}"}
