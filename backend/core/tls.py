from __future__ import annotations

import hashlib
import ipaddress
import logging
import os
from pathlib import Path
from typing import Callable, Optional, Tuple, TypeVar, Union
from urllib.parse import urlsplit

import requests
import urllib3
from urllib3.exceptions import SSLError as Urllib3SSLError
from urllib3.util.retry import Retry

from backend.core.config import settings

logger = logging.getLogger("imnid.tls")
T = TypeVar("T")


def certs_dir() -> Path:
    d = Path(settings.DATA_DIR) / "certs"
    d.mkdir(parents=True, exist_ok=True)
    return d


def is_private_lan_host(url: Optional[str]) -> bool:
    """
    Return True if the target URL points to a private hospital LAN, loopback,
    or local Docker host (where self-signed TLS certificates are standard).
    Public internet domains (e.g. imnid.mohdigitalhealth.gov.et, dhis.moh.gov.et)
    always return False and strictly require CA-verified TLS.
    """
    raw = str(url or "").strip()
    if not raw:
        return False
    if "://" not in raw:
        raw = f"http://{raw}"
    try:
        host = (urlsplit(raw).hostname or "").strip().lower().rstrip(".")
    except Exception:
        return False
    if not host:
        return False
    if host in ("localhost", "host.docker.internal", "mediator", "backend") or host.endswith(
        (".local", ".lan", ".internal", ".home", ".localdomain")
    ):
        return True
    try:
        ip = ipaddress.ip_address(host)
        return bool(ip.is_private or ip.is_loopback or ip.is_link_local)
    except ValueError:
        return False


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


def persist_client_cert_pair(system: str, client_cert_pem: str, client_key_pem: str) -> Optional[Tuple[str, str]]:
    """Persist an mTLS X.509 client certificate and private key pair with 0600 permissions."""
    cert_clean = (client_cert_pem or "").strip()
    key_clean = (client_key_pem or "").strip()
    if not cert_clean or not key_clean:
        return None
    safe_sys = "".join(ch if ch.isalnum() or ch in ("_", "-") else "_" for ch in (system or "mtls").lower())
    digest = hashlib.sha256((cert_clean + key_clean).encode("utf-8")).hexdigest()[:12]
    cert_path = certs_dir() / f"{safe_sys}_client_{digest}.crt"
    key_path = certs_dir() / f"{safe_sys}_client_{digest}.key"
    if not cert_path.is_file() or cert_path.read_text(encoding="utf-8").strip() != cert_clean:
        cert_path.write_text(cert_clean + "\n", encoding="utf-8")
        try:
            os.chmod(cert_path, 0o600)
        except OSError:
            pass
    if not key_path.is_file() or key_path.read_text(encoding="utf-8").strip() != key_clean:
        key_path.write_text(key_clean + "\n", encoding="utf-8")
        try:
            os.chmod(key_path, 0o600)
        except OSError:
            pass
    return (str(cert_path), str(key_path))


def resolve_mtls_cert(
    *,
    cert_path: Optional[Union[str, Path]] = None,
    key_path: Optional[Union[str, Path]] = None,
    client_cert_pem: Optional[str] = None,
    client_key_pem: Optional[str] = None,
    system: str = "openhim",
) -> Optional[Union[str, Tuple[str, str]]]:
    """Resolve optional mutual TLS (mTLS) client certificate argument for `requests(..., cert=...)`."""
    if client_cert_pem and client_key_pem:
        pair = persist_client_cert_pair(system, client_cert_pem, client_key_pem)
        if pair:
            return pair
    cpath = Path(str(cert_path)).expanduser() if cert_path else None
    kpath = Path(str(key_path)).expanduser() if key_path else None
    if cpath and cpath.is_file():
        if kpath and kpath.is_file():
            return (str(cpath), str(kpath))
        return str(cpath)
    return None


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
    1. Explicit `verify_tls=False` -> False (explicit admin opt-in).
    2. Explicit `ca_cert_pem` -> persisted PEM path (strictly pinned).
    3. Explicit `ca_bundle_path` (if file exists) -> string path.
    4. Environment `TLS_CA_BUNDLE` (if file exists) -> string path.
    5. Environment `TLS_ALLOW_INSECURE_LAN=true` (when `verify_tls` is None) -> False.
    6. Default -> True (system CA trust store verification enabled; requests also honors
       `REQUESTS_CA_BUNDLE` / `CURL_CA_BUNDLE` automatically).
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

    env_val = (os.getenv("TLS_CA_BUNDLE") or "").strip()
    if env_val and Path(env_val).is_file():
        return env_val

    if verify_tls is None and (os.getenv("TLS_ALLOW_INSECURE_LAN") or "").strip().lower() in ("1", "true", "yes"):
        urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
        return False

    # Guard against stale REQUESTS_CA_BUNDLE / CURL_CA_BUNDLE env vars on Windows desktops
    # (which otherwise cause requests to crash with OSError instead of using certifi).
    for ca_var in ("REQUESTS_CA_BUNDLE", "CURL_CA_BUNDLE"):
        raw_ca = (os.getenv(ca_var) or "").strip()
        if raw_ca and not Path(raw_ca).is_file():
            try:
                import certifi
                ca_file = certifi.where()
                if ca_file and Path(ca_file).is_file():
                    return ca_file
            except Exception:
                pass
            break

    return True


def should_allow_lan_self_signed_fallback(
    url: str,
    *,
    ca_cert_pem: Optional[str] = None,
    explicit_ca_bundle: Optional[Union[str, Path]] = None,
) -> bool:
    """
    Allow automatic self-signed certificate fallback ONLY for private LAN / hospital intranet
    hosts when no custom CA certificate has been explicitly pinned.
    Public internet endpoints NEVER downgrade TLS verification.
    """
    if (ca_cert_pem or "").strip() or explicit_ca_bundle or (os.getenv("TLS_CA_BUNDLE") or "").strip():
        return False
    return is_private_lan_host(url)


def request_with_tls_fallback(
    request_fn: Callable[[Union[bool, str]], T],
    url: str,
    *,
    verify_arg: Union[bool, str],
    ca_cert_pem: Optional[str] = None,
    explicit_ca_bundle: Optional[Union[str, Path]] = None,
) -> Tuple[T, bool]:
    """
    Execute an HTTP request using CA-verified TLS first. If a private LAN host presents
    a self-signed certificate (and no custom CA PEM was pinned), retry seamlessly once
    with `verify=False` and return `(result, used_self_signed_lan)`.
    """
    try:
        return request_fn(verify_arg), False
    except requests.exceptions.SSLError:
        if verify_arg is True and should_allow_lan_self_signed_fallback(
            url, ca_cert_pem=ca_cert_pem, explicit_ca_bundle=explicit_ca_bundle
        ):
            urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
            logger.warning(
                "Private LAN host '%s' presented a self-signed TLS certificate; "
                "continuing in self-signed LAN mode (upload a facility CA PEM in Settings for strict pinning).",
                urlsplit(url).hostname or url,
            )
            return request_fn(False), True
        raise


class NoSslRetry(Retry):
    """urllib3 Retry that fails immediately on TLS/SSL errors instead of retrying 30+ seconds."""

    def increment(self, method=None, url=None, response=None, error=None, _pool=None, _stacktrace=None):
        if isinstance(error, Urllib3SSLError):
            raise error
        return super().increment(
            method=method,
            url=url,
            response=response,
            error=error,
            _pool=_pool,
            _stacktrace=_stacktrace,
        )


class LanAwareSession(requests.Session):
    """requests.Session that enforces CA-verified TLS by default and retries once with
    verify=False ONLY on unpinned private LAN hosts presenting self-signed certificates."""

    def __init__(self, *, pinned_ca: bool = False) -> None:
        super().__init__()
        self._pinned_ca = pinned_ca

    def request(self, method, url, *args, **kwargs):
        try:
            return super().request(method, url, *args, **kwargs)
        except requests.exceptions.SSLError:
            explicit_verify = kwargs.get("verify", self.verify)
            if (
                explicit_verify is True
                and not self._pinned_ca
                and should_allow_lan_self_signed_fallback(str(url))
            ):
                urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
                self.verify = False
                kwargs["verify"] = False
                return super().request(method, url, *args, **kwargs)
            raise
