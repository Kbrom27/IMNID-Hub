"""Granular module-level RBAC permission catalog, helpers, and FastAPI enforcement middleware."""

from __future__ import annotations

import json
from typing import Any, Dict, Optional, Tuple

from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

MODULE_KEYS: Tuple[str, ...] = (
    "dashboard",
    "jobs",
    "smartcare",
    "data_management",
    "interop",
    "concepts",
    "hmis",
    "server_management",
    "settings",
)

OPERATIONAL_MODULES: Tuple[str, ...] = (
    "smartcare",
    "data_management",
    "interop",
    "concepts",
    "hmis",
    "server_management",
)

VALID_ACCESS_LEVELS: Tuple[str, ...] = ("none", "view", "edit")
VALID_ROLES: Tuple[str, ...] = ("admin", "operator", "viewer", "custom")

_LEVEL_RANK: Dict[str, int] = {"none": 0, "view": 1, "edit": 2}

MODULE_LABELS: Dict[str, str] = {
    "dashboard": "Dashboard & Telemetry",
    "jobs": "Job Monitor & History",
    "smartcare": "SmartCare to OpenMRS 3 Migration",
    "data_management": "Data Management & Syncing",
    "interop": "EMR–DHIS2 Interoperability Pipelines",
    "concepts": "Concepts & Forms Tools",
    "hmis": "HMIS Reporting & Inpatient Registers",
    "server_management": "Server Management & Backups",
    "settings": "Settings & Server Connections",
}


def default_module_permissions(role: str) -> Dict[str, str]:
    """Return canonical module permissions for a built-in role when no explicit matrix is stored."""
    clean = str(role or "viewer").strip().lower()
    if clean == "admin":
        return {k: "edit" for k in MODULE_KEYS}
    if clean == "operator":
        return {k: ("view" if k == "settings" else "edit") for k in MODULE_KEYS}
    if clean == "custom":
        return {
            "dashboard": "view",
            "jobs": "view",
            "smartcare": "none",
            "data_management": "none",
            "interop": "none",
            "concepts": "none",
            "hmis": "none",
            "server_management": "none",
            "settings": "none",
        }
    # Legacy viewer: read-only across operational/analytics modules, no settings access
    return {k: ("none" if k == "settings" else "view") for k in MODULE_KEYS}


def normalize_module_permissions(role: str, raw: Any = None) -> Dict[str, str]:
    """Normalize stored JSON or request dict into a complete MODULE_KEYS -> none|view|edit map."""
    clean_role = str(role or "viewer").strip().lower()
    if clean_role == "admin":
        return {k: "edit" for k in MODULE_KEYS}

    parsed: Optional[Dict[str, Any]] = None
    if isinstance(raw, dict):
        parsed = raw
    elif isinstance(raw, str) and raw.strip():
        try:
            loaded = json.loads(raw)
            if isinstance(loaded, dict):
                parsed = loaded
        except Exception:
            parsed = None

    if not parsed:
        return default_module_permissions(clean_role)

    out: Dict[str, str] = {}
    for key in MODULE_KEYS:
        val = str(parsed.get(key, "none") or "none").strip().lower()
        out[key] = val if val in VALID_ACCESS_LEVELS else "none"
    return out


def get_module_access(user: Dict[str, Any], module_key: str) -> str:
    if not user:
        return "none"
    role = str(user.get("role") or "viewer").strip().lower()
    if role == "admin":
        return "edit"
    perms = normalize_module_permissions(role, user.get("module_permissions"))
    return perms.get(module_key, "none")


def has_module_access(user: Dict[str, Any], module_key: str, required: str = "view") -> bool:
    current = get_module_access(user, module_key)
    return _LEVEL_RANK.get(current, 0) >= _LEVEL_RANK.get(required, 1)


def has_any_module_access(user: Dict[str, Any], module_keys: Tuple[str, ...], required: str = "view") -> bool:
    return any(has_module_access(user, key, required) for key in module_keys)


def infer_module_from_path(path: str) -> Optional[str]:
    """Map an API path prefix to its IMNID Hub module key."""
    p = str(path or "").strip()
    if p.startswith("/api/dashboard"):
        return "dashboard"
    if p.startswith("/api/jobs"):
        return "jobs"
    if p.startswith("/api/smartcare"):
        return "smartcare"
    if p.startswith("/api/data-management"):
        return "data_management"
    if p.startswith("/api/v1/interop") or p.startswith("/api/interop"):
        return "interop"
    if p.startswith("/api/concepts"):
        return "concepts"
    if p.startswith("/api/hmis"):
        return "hmis"
    if p.startswith("/api/server-management"):
        return "server_management"
    if p.startswith("/api/settings"):
        return "settings"
    if p.startswith("/api/connections"):
        return "connections"
    return None


def check_request_module_permission(user: Dict[str, Any], path: str, method: str) -> Optional[str]:
    """Return an error detail string if the user lacks permission for (path, method), else None."""
    role = str(user.get("role") or "viewer").strip().lower()
    if role == "admin":
        return None

    m = str(method or "GET").upper()
    is_read = m in ("GET", "HEAD", "OPTIONS")
    required = "view" if is_read else "edit"

    # Shared non-secret lookup endpoints required by permitted operational pages
    if is_read and (
        path.startswith("/api/v1/interop/facilities")
        or path == "/api/settings/connections"
        or path.startswith("/api/connections")
    ):
        return None

    mod = infer_module_from_path(path)
    if not mod:
        return None

    if mod == "connections":
        # Testing live connections is allowed for anyone with edit access on dashboard, settings, or a pipeline module
        if has_any_module_access(user, ("dashboard", "settings") + OPERATIONAL_MODULES, "edit"):
            return None
        return "Insufficient permissions: edit access to Dashboard, Settings, or an operational module is required to test connections."

    if mod == "jobs":
        if is_read:
            if has_any_module_access(user, ("jobs", "dashboard") + OPERATIONAL_MODULES, "view"):
                return None
            return "Access denied: you do not have permission to view background jobs."
        if has_any_module_access(user, ("jobs",) + OPERATIONAL_MODULES, "edit"):
            return None
        return "Insufficient permissions: edit access to Job Monitor or an operational module is required to manage jobs."

    if has_module_access(user, mod, required):
        return None

    label = MODULE_LABELS.get(mod, mod)
    if required == "view":
        return f"Access denied: you do not have view permission for {label}."
    return f"Insufficient permissions: edit/sync permission for {label} is required for this action."


class ModulePermissionMiddleware(BaseHTTPMiddleware):
    """Enforces per-module view/edit RBAC across all authenticated /api/* endpoints."""

    async def dispatch(self, request: Request, call_next):
        path = request.url.path or ""
        if (
            not path.startswith("/api/")
            or path.startswith("/api/auth/")
            or path == "/api/health"
        ):
            return await call_next(request)

        auth_header = request.headers.get("authorization") or ""
        raw_token = ""
        if auth_header.startswith("Bearer "):
            raw_token = auth_header.split(" ", 1)[1].strip()
        elif request.query_params.get("token"):
            raw_token = str(request.query_params.get("token") or "").strip()

        if not raw_token:
            return await call_next(request)

        from backend.core.security import decode_access_token
        from backend.core.database import get_live_user_auth_state

        payload = decode_access_token(raw_token)
        if not payload:
            return await call_next(request)

        user = dict(payload)
        live = get_live_user_auth_state(user.get("id"), user.get("username"))
        if live:
            user["role"] = live["role"]
            user["module_permissions"] = live["module_permissions"]
            user["allowed_facilities"] = live["allowed_facilities"]

        denied_reason = check_request_module_permission(user, path, request.method)
        if denied_reason:
            return JSONResponse(status_code=403, content={"detail": denied_reason})

        return await call_next(request)
