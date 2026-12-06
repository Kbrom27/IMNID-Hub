from fastapi import APIRouter
from pydantic import BaseModel
from typing import Optional, Dict, Any, List
from backend.core.database import list_server_connections, get_server_connection
from backend.core.connections import test_system_connection, normalize_container_url
from backend.core.config import settings

router = APIRouter(prefix="/api/connections", tags=["Connections"])

class TestConnectionRequest(BaseModel):
    system: str
    base_url: Optional[str] = ""
    username: Optional[str] = ""
    secret: Optional[str] = ""
    tls_verify: Optional[bool] = None
    ca_cert_pem: Optional[str] = None

def _get_env_url(system: str) -> str:
    s = system.lower()
    if s in ("openmrs", "openmrs3"):
        return settings.OPENMRS_URL
    elif s == "bahmni":
        return settings.BAHMNI_URL
    elif s == "bahmni_ssh":
        return settings.BAHMNI_SSH_URL
    elif s == "dhis2_online":
        return settings.DHIS2_ONLINE_URL or settings.DHIS2_URL
    elif s == "dhis2_offline":
        return settings.DHIS2_OFFLINE_URL
    elif s in ("dhis2_moh", "moh", "moh_dhis2"):
        return settings.DHIS2_MOH_URL
    elif s == "dhis2":
        return settings.DHIS2_URL
    elif s == "redcap":
        return settings.REDCAP_URL
    elif s in ("fhir", "fhir_shr", "shr"):
        return settings.FHIR_SHR_URL
    elif s == "mediator":
        return settings.MEDIATOR_URL
    return ""

def _not_configured_reason(
    url: Optional[str],
    secret: Optional[str] = None,
    system: str = "",
    display_name: Optional[str] = None,
) -> Optional[str]:
    label = display_name or system or "Server"
    if not url or not url.strip():
        return f"{label} is not configured or uses a placeholder URL"
    u = url.lower()
    if "example.org" in u or "example.com" in u:
        return f"{label} is not configured or uses a placeholder URL"
    if secret and "yourdhis2passwordhere" in secret.lower():
        return f"{label} is not configured or uses a placeholder URL"
    if system.lower() == "bahmni_ssh":
        from backend.modules.concepts.bahmni_ssh_deployer import is_local_windows_docker
        if is_local_windows_docker(url, None, ssh_url=url):
            return None
        if not (secret or "").strip():
            return (
                f"SSH password is required for {label}. "
                "Enter your SSH password, click Save Changes, then click Test Connection."
            )
    return None

def _is_configured(url: Optional[str], secret: Optional[str] = None, system: str = "") -> bool:
    return _not_configured_reason(url, secret, system) is None

@router.get("/status")
def get_all_connection_statuses():
    conns = list_server_connections()
    results = {}
    for c in conns:
        sys_key = c["system"]
        full = get_server_connection(sys_key)
        if full:
            raw_url = full.get("raw_base_url") or c.get("base_url") or ""
            eff_url = full.get("base_url") or normalize_container_url(raw_url)
            secret_val = full.get("secret")
            reason = _not_configured_reason(raw_url, secret_val, sys_key, full["name"])
            is_conf = reason is None

            env_val = _get_env_url(sys_key)
            env_url = env_val if (env_val and env_val.rstrip("/") != raw_url.rstrip("/")) else None

            if not is_conf:
                res = {
                    "ok": False,
                    "status": "not_configured",
                    "latency_ms": 0,
                    "error": reason or f"{full['name']} is not configured or uses a placeholder URL",
                }
                status_state = "not_configured"
            else:
                res = test_system_connection(
                    system=sys_key,
                    base_url=eff_url,
                    username=full.get("username"),
                    secret=secret_val,
                    tls_verify=full.get("tls_verify"),
                    ca_cert_pem=full.get("ca_cert_pem"),
                )
                status_state = "connected" if res.get("ok") else "unreachable"

            results[sys_key] = {
                "name": full["name"],
                "base_url": eff_url,
                "username": full.get("username"),
                "result": res,
                # Additive fields per UI specification
                "configured_url": raw_url,
                "effective_url": eff_url,
                "source": "vault",
                "env_url": env_url,
                "configured": is_conf,
                "status": status_state,
            }
    if "dhis2_online" in results and "dhis2" not in results:
        results["dhis2"] = results["dhis2_online"]
    return results

@router.post("/test")
def test_single_connection(req: TestConnectionRequest):
    saved = get_server_connection(req.system)

    # 1. Base URL resolution: if empty, use saved URL
    base_url_to_use = req.base_url.strip() if req.base_url else ""
    if not base_url_to_use:
        if saved and saved.get("base_url"):
            base_url_to_use = saved["base_url"]
        else:
            env_val = _get_env_url(req.system)
            if env_val:
                base_url_to_use = normalize_container_url(env_val)

    # 2. Secret resolution (Never return or log secret)
    secret_to_use = req.secret
    if not (secret_to_use or "").strip() or "•" in (secret_to_use or ""):
        if saved:
            secret_to_use = saved.get("secret", "")

    # If still no URL, placeholder, or missing required SSH secret, return status "not_configured"
    display_name = (saved.get("name") if saved else None) or req.system
    reason = _not_configured_reason(base_url_to_use, secret_to_use, req.system, display_name)
    if not base_url_to_use or reason is not None:
        return {
            "ok": False,
            "status": "not_configured",
            "latency_ms": 0,
            "error": reason or f"{display_name} is not configured or uses a placeholder URL",
        }

    # 3. Username resolution: if empty, use saved username
    username_to_use = req.username if (req.username is not None and req.username != "") else (saved.get("username", "") if saved else "")

    res = test_system_connection(
        system=req.system,
        base_url=base_url_to_use,
        username=username_to_use,
        secret=secret_to_use,
        tls_verify=req.tls_verify if req.tls_verify is not None else (saved.get("tls_verify") if saved else None),
        ca_cert_pem=req.ca_cert_pem if req.ca_cert_pem is not None else (saved.get("ca_cert_pem") if saved else None),
    )
    return res
