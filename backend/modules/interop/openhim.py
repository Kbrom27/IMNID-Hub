from __future__ import annotations

import json
import logging
import time
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from urllib.parse import parse_qsl, urlencode

import requests
from fastapi import Request
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse

from backend.core.config import settings
from backend.core.database import record_openhim_audit
from backend.core.security import decode_access_token
from backend.core.tls import resolve_mtls_cert, resolve_tls_verify

logger = logging.getLogger("imnid.openhim")

DEFAULT_MEDIATOR_URN = "urn:mediator:imnid-hub-emr-dhis2-interop"
OPENHIM_MEDIATOR_MIME = "application/vnd.openhim.mediator-response+json"


def build_openhim_mediator_response(
    *,
    http_status: int,
    body: Any,
    orchestrations: Optional[List[Dict[str, Any]]] = None,
    properties: Optional[Dict[str, Any]] = None,
    status_label: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Build an official OpenHIM Mediator Response JSON envelope
    (Content-Type: application/vnd.openhim.mediator-response+json) so OpenHIM Console
    displays full transaction status, orchestrations, and custom properties.
    """
    now_iso = datetime.now(timezone.utc).isoformat()
    if status_label:
        resolved_status = status_label
    elif http_status < 400:
        resolved_status = "Successful"
    else:
        resolved_status = "Failed"

    body_str = body if isinstance(body, str) else json.dumps(body, default=str)
    return {
        "x-mediator-urn": DEFAULT_MEDIATOR_URN,
        "status": resolved_status,
        "response": {
            "status": int(http_status),
            "headers": {"content-type": "application/json"},
            "body": body_str,
            "timestamp": now_iso,
        },
        "orchestrations": list(orchestrations or []),
        "properties": {k: str(v) for k, v in (properties or {}).items()},
    }


def build_openhim_mediator_config(
    *,
    mediator_host: str = "imnid_hub_backend",
    mediator_port: int = 8085,
    version: str = "2.0.0",
) -> Dict[str, Any]:
    """Build standard OpenHIM mediator registration descriptor with default channel definitions."""
    return {
        "urn": DEFAULT_MEDIATOR_URN,
        "version": version,
        "name": "IMNID Hub EMR-DHIS2 Interoperability Mediator",
        "description": (
            "Unified enterprise ETL mediator synchronizing Bahmni (OpenMRS 2.x) and OpenMRS 3.x "
            "(REST v1 + FHIR R4) to central DHIS2 2.41 Tracker."
        ),
        "defaultChannelConfig": [
            {
                "name": "IMNID Hub Interoperability Pipeline",
                "urlPattern": "^/api/v1/interop/.*$",
                "routes": [
                    {
                        "name": "IMNID Hub FastAPI Mediator",
                        "host": mediator_host,
                        "port": mediator_port,
                        "primary": True,
                        "type": "http",
                    }
                ],
                "allow": ["imnid-facility-client", "imnid-scheduler"],
                "methods": ["GET", "POST", "PUT", "DELETE"],
                "type": "http",
            }
        ],
        "endpoints": [
            {
                "name": "IMNID Hub FastAPI Mediator",
                "host": mediator_host,
                "port": mediator_port,
                "primary": True,
                "type": "http",
            }
        ],
    }


def register_openhim_mediator(
    *,
    core_url: Optional[str] = None,
    username: Optional[str] = None,
    password: Optional[str] = None,
    ca_bundle_path: Optional[str] = None,
    verify_tls: Optional[bool] = None,
    client_cert_path: Optional[str] = None,
    client_key_path: Optional[str] = None,
    client_cert_pem: Optional[str] = None,
    client_key_pem: Optional[str] = None,
) -> Dict[str, Any]:
    """Register this mediator with an OpenHIM Core server using CA-verified TLS and optional mTLS."""
    base = (core_url or settings.OPENHIM_CORE_URL or "").strip().rstrip("/")
    if not base:
        return {"registered": False, "reason": "OPENHIM_CORE_URL not configured"}
    user = username or settings.OPENHIM_USERNAME
    pwd = password or settings.OPENHIM_PASSWORD
    tls_verify = resolve_tls_verify(
        verify_tls=verify_tls if verify_tls is not None else settings.TLS_VERIFY_DEFAULT,
        ca_bundle_path=ca_bundle_path or settings.TLS_CA_BUNDLE,
        system="openhim",
    )
    mtls_cert = resolve_mtls_cert(
        cert_path=client_cert_path or settings.OPENHIM_CLIENT_CERT_PATH,
        key_path=client_key_path or settings.OPENHIM_CLIENT_KEY_PATH,
        client_cert_pem=client_cert_pem,
        client_key_pem=client_key_pem,
        system="openhim",
    )
    payload = build_openhim_mediator_config(mediator_port=settings.BACKEND_PORT)
    resp = requests.post(
        f"{base}/mediators",
        json=payload,
        auth=(user, pwd) if user else None,
        verify=tls_verify,
        cert=mtls_cert,
        timeout=15,
    )
    resp.raise_for_status()
    return {
        "registered": True,
        "urn": DEFAULT_MEDIATOR_URN,
        "status_code": resp.status_code,
        "mtls_enabled": bool(mtls_cert),
    }


def send_openhim_heartbeat(
    *,
    uptime_seconds: float,
    core_url: Optional[str] = None,
    username: Optional[str] = None,
    password: Optional[str] = None,
    client_cert_path: Optional[str] = None,
    client_key_path: Optional[str] = None,
) -> bool:
    base = (core_url or settings.OPENHIM_CORE_URL or "").strip().rstrip("/")
    if not base:
        return False
    user = username or settings.OPENHIM_USERNAME
    pwd = password or settings.OPENHIM_PASSWORD
    tls_verify = resolve_tls_verify(
        verify_tls=settings.TLS_VERIFY_DEFAULT,
        ca_bundle_path=settings.TLS_CA_BUNDLE,
        system="openhim",
    )
    mtls_cert = resolve_mtls_cert(
        cert_path=client_cert_path or settings.OPENHIM_CLIENT_CERT_PATH,
        key_path=client_key_path or settings.OPENHIM_CLIENT_KEY_PATH,
        system="openhim",
    )
    try:
        resp = requests.post(
            f"{base}/mediators/{DEFAULT_MEDIATOR_URN}/heartbeat",
            json={"uptime": round(uptime_seconds, 2)},
            auth=(user, pwd) if user else None,
            verify=tls_verify,
            cert=mtls_cert,
            timeout=10,
        )
        return resp.status_code < 400
    except Exception as exc:
        logger.debug("OpenHIM heartbeat skipped/failed: %s", exc)
        return False


_SENSITIVE_QUERY_KEYS = {
    "password", "passwd", "pwd", "secret", "token", "access_token",
    "refresh_token", "api_key", "apikey", "auth", "authorization",
    "emr_password", "dhis2_password", "ocl_token",
}
_SKIP_AUDIT_POLL_PATHS = {
    "/api/v1/interop/sync/status",
    "/api/v1/interop/metrics",
    "/api/v1/interop/openhim/audit",
}


def _scrub_query_string(raw_query: str) -> str:
    if not raw_query:
        return ""
    try:
        pairs = parse_qsl(raw_query, keep_blank_values=True)
        scrubbed = [
            (k, "[REDACTED]" if k.strip().lower() in _SENSITIVE_QUERY_KEYS or any(s in k.strip().lower() for s in ("password", "secret", "token")) else v)
            for k, v in pairs
        ]
        return urlencode(scrubbed)
    except Exception:
        return ""


class OpenHIMAuditMiddleware(BaseHTTPMiddleware):
    """
    Captures OpenHIM channel metadata (X-OpenHIM-TransactionID, X-OpenHIM-ClientID,
    X-OpenHIM-Channel), RBAC actor/role, status code, and latency for every
    interoperability API call and records an immutable audit trail entry.
    """

    async def dispatch(self, request: Request, call_next):
        path = request.url.path or ""
        if not path.startswith("/api/v1/interop"):
            return await call_next(request)

        start = time.monotonic()
        req_timestamp = datetime.now(timezone.utc).isoformat()
        safe_query = _scrub_query_string(str(request.url.query or ""))
        tx_id = (
            request.headers.get("X-OpenHIM-TransactionID")
            or request.headers.get("X-Request-ID")
            or str(uuid.uuid4())
        )
        client_id = request.headers.get("X-OpenHIM-ClientID") or "direct-ui"
        channel_name = request.headers.get("X-OpenHIM-Channel") or "imnid-interop"
        remote_addr = (
            request.headers.get("X-Forwarded-For", "").split(",")[0].strip()
            or (request.client.host if request.client else "")
        )

        actor = ""
        role = ""
        auth_hdr = request.headers.get("Authorization") or ""
        if auth_hdr.startswith("Bearer "):
            claims = decode_access_token(auth_hdr.split(" ", 1)[1])
            if isinstance(claims, dict):
                actor = str(claims.get("username") or "")
                role = str(claims.get("role") or "")
        elif request.headers.get("X-OpenHIM-ClientID"):
            actor = f"openhim:{client_id}"
            role = request.headers.get("X-OpenHIM-Role") or "operator"

        try:
            response = await call_next(request)
        except Exception as exc:
            duration_ms = (time.monotonic() - start) * 1000.0
            try:
                record_openhim_audit(
                    method=request.method,
                    path=path,
                    status_code=500,
                    duration_ms=duration_ms,
                    transaction_id=tx_id,
                    client_id=client_id,
                    channel_name=channel_name,
                    actor=actor,
                    role=role,
                    remote_addr=remote_addr,
                    metadata={"query": safe_query, "error": type(exc).__name__},
                )
            except Exception:
                pass
            raise

        duration_ms = (time.monotonic() - start) * 1000.0
        response.headers["X-OpenHIM-TransactionID"] = tx_id
        response.headers["X-IMNID-Mediator-URN"] = DEFAULT_MEDIATOR_URN

        should_audit = not (request.method == "GET" and path in _SKIP_AUDIT_POLL_PATHS and not request.headers.get("X-OpenHIM-TransactionID"))
        if should_audit:
            record_openhim_audit(
                method=request.method,
                path=path,
                status_code=response.status_code,
                duration_ms=duration_ms,
                transaction_id=tx_id,
                client_id=client_id,
                channel_name=channel_name,
                actor=actor,
                role=role,
                remote_addr=remote_addr,
                metadata={"query": safe_query},
            )

        accept_hdr = (request.headers.get("Accept") or "").lower()
        wants_envelope = (
            OPENHIM_MEDIATOR_MIME in accept_hdr
            or str(request.query_params.get("openhim_envelope") or "").lower() in ("1", "true", "yes")
        )
        if wants_envelope and "application/json" in (response.headers.get("content-type") or "").lower():
            raw_chunks = []
            async for chunk in response.body_iterator:
                raw_chunks.append(chunk)
            raw_body = b"".join(raw_chunks).decode("utf-8", errors="replace")
            envelope = build_openhim_mediator_response(
                http_status=response.status_code,
                body=raw_body,
                orchestrations=[
                    {
                        "name": f"IMNID Hub {request.method} {path}",
                        "request": {
                            "method": request.method,
                            "path": path,
                            "querystring": safe_query,
                            "timestamp": req_timestamp,
                        },
                        "response": {
                            "status": response.status_code,
                            "body": raw_body[:4000],
                            "timestamp": datetime.now(timezone.utc).isoformat(),
                        },
                    }
                ],
                properties={
                    "transactionId": tx_id,
                    "clientId": client_id,
                    "actor": actor or "anonymous",
                    "role": role or "unknown",
                    "durationMs": round(duration_ms, 2),
                },
            )
            return JSONResponse(
                content=envelope,
                status_code=response.status_code,
                media_type=OPENHIM_MEDIATOR_MIME,
                headers={
                    "X-OpenHIM-TransactionID": tx_id,
                    "X-IMNID-Mediator-URN": DEFAULT_MEDIATOR_URN,
                },
            )
        return response
