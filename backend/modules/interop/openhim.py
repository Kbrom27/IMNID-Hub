from __future__ import annotations

import logging
import time
import uuid
from typing import Any, Dict, Optional

import requests
from fastapi import Request
from starlette.middleware.base import BaseHTTPMiddleware

from backend.core.config import settings
from backend.core.database import record_openhim_audit
from backend.core.security import decode_access_token
from backend.core.tls import resolve_tls_verify

logger = logging.getLogger("imnid.openhim")

DEFAULT_MEDIATOR_URN = "urn:mediator:imnid-hub-emr-dhis2-interop"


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
) -> Dict[str, Any]:
    """Register this mediator with an OpenHIM Core server using CA-verified TLS."""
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
    payload = build_openhim_mediator_config(mediator_port=settings.BACKEND_PORT)
    resp = requests.post(
        f"{base}/mediators",
        json=payload,
        auth=(user, pwd) if user else None,
        verify=tls_verify,
        timeout=15,
    )
    resp.raise_for_status()
    return {"registered": True, "urn": DEFAULT_MEDIATOR_URN, "status_code": resp.status_code}


def send_openhim_heartbeat(
    *,
    uptime_seconds: float,
    core_url: Optional[str] = None,
    username: Optional[str] = None,
    password: Optional[str] = None,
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
    try:
        resp = requests.post(
            f"{base}/mediators/{DEFAULT_MEDIATOR_URN}/heartbeat",
            json={"uptime": round(uptime_seconds, 2)},
            auth=(user, pwd) if user else None,
            verify=tls_verify,
            timeout=10,
        )
        return resp.status_code < 400
    except Exception as exc:
        logger.debug("OpenHIM heartbeat skipped/failed: %s", exc)
        return False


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

        response = await call_next(request)
        duration_ms = (time.monotonic() - start) * 1000.0
        response.headers["X-OpenHIM-TransactionID"] = tx_id
        response.headers["X-IMNID-Mediator-URN"] = DEFAULT_MEDIATOR_URN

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
            metadata={"query": str(request.url.query or "")},
        )
        return response
