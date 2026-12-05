from __future__ import annotations

import hashlib
import os
from pathlib import Path
from typing import Optional, Union

import urllib3

from backend.core.config import settings


def certs_dir() -> Path:
    d = Path(settings.DATA_DIR) / "certs"
    d.mkdir(parents=True, exist_ok=True)
    return d


def persist_ca_bundle(system: str, ca_cert_pem: str) -> Optional[Path]:
    """Persist a facility or central CA certificate PEM bundle into the managed certs store."""
    cleaned = (ca_cert_pem or "").strip()
    if not cleaned:
        return None
    safe_sys = "".join(ch if ch.isalnum() or ch in ("_", "-") else "_" for ch in (system or "custom").lower())
    digest = hashlib.sha256(cleaned.encode("utf-8")).hexdigest()[:12]
    target = certs_dir() / f"{safe_sys}_{digest}.pem"
    if not target.is_file() or target.read_text(encoding="utf-8") != cleaned:
        target.write_text(cleaned + "\n", encoding="utf-8")
        try:
            os.chmod(target, 0o600)
        except OSError:
            pass
    return target


def resolve_tls_verify(
    *,
    verify_tls: Optional[bool] = None,
    ca_bundle_path: Optional[Union[str, Path]] = None,
    ca_cert_pem: Optional[str] = None,
    system: str = "default",
) -> Union[bool, str]:
    """
    Resolve the `requests` `verify` argument using CA-verified TLS by default.

    Priority:
    1. Explicit `verify_tls=False` -> False (explicit admin opt-in for uncertified LAN hosts).
    2. Explicit `ca_cert_pem` -> persisted PEM path.
    3. Explicit `ca_bundle_path` (if file exists) -> string path.
    4. Environment `TLS_CA_BUNDLE` / `REQUESTS_CA_BUNDLE` / `SSL_CERT_FILE` (if file exists).
    5. Environment `TLS_ALLOW_INSECURE_LAN=true` (when `verify_tls` is None) -> False.
    6. Default -> True (system CA trust store verification enabled).
    """
    if verify_tls is False:
        urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
        return False

    if ca_cert_pem and ca_cert_pem.strip():
        persisted = persist_ca_bundle(system, ca_cert_pem)
        if persisted and persisted.is_file():
            return str(persisted)

    if ca_bundle_path:
        p = Path(str(ca_bundle_path)).expanduser()
        if p.is_file():
            return str(p)

    for env_key in ("TLS_CA_BUNDLE", "REQUESTS_CA_BUNDLE", "SSL_CERT_FILE"):
        env_val = (os.getenv(env_key) or "").strip()
        if env_val and Path(env_val).is_file():
            return env_val

    if verify_tls is None and (os.getenv("TLS_ALLOW_INSECURE_LAN") or "").strip().lower() in ("1", "true", "yes"):
        urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
        return False

    return True
