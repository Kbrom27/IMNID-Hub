import hmac
from fastapi import APIRouter, HTTPException, Depends, Header, Query, Request
from pydantic import BaseModel
from typing import Callable, List, Optional, Dict, Any
from backend.core.config import settings
from backend.core.database import (
    create_user_account,
    delete_user_account,
    get_db_connection,
    get_live_user_auth_state,
    list_users_summary,
    parse_allowed_facilities,
    record_audit_event,
    update_user_account,
    update_user_allowed_facilities,
)
from backend.core.permissions import (
    MODULE_LABELS,
    has_module_access,
    infer_module_from_path,
    normalize_module_permissions,
)
from backend.core.security import (
    verify_password,
    create_access_token,
    decode_access_token,
    decode_access_token_with_reason,
)
from backend.core.version import get_app_version, get_build_id

router = APIRouter(prefix="/api/auth", tags=["Authentication"])

class LoginRequest(BaseModel):
    username: str
    password: str

class LoginResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    must_change_password: bool = False
    user: Dict[str, Any]

class ChangePasswordRequest(BaseModel):
    current_password: str
    new_password: str


class UpdateUserFacilitiesRequest(BaseModel):
    allowed_facilities: List[str]


class CreateUserRequest(BaseModel):
    username: str
    password: str
    role: str = "operator"
    allowed_facilities: List[str] = ["*"]
    module_permissions: Optional[Dict[str, str]] = None
    must_change_password: bool = True


class UpdateUserRequest(BaseModel):
    role: Optional[str] = None
    allowed_facilities: Optional[List[str]] = None
    module_permissions: Optional[Dict[str, str]] = None
    new_password: Optional[str] = None
    must_change_password: Optional[bool] = None


def get_current_user(
    authorization: Optional[str] = Header(None),
    token: Optional[str] = Query(None),
    x_openhim_clientid: Optional[str] = Header(None, alias="X-OpenHIM-ClientID"),
    x_openhim_secret: Optional[str] = Header(None, alias="X-OpenHIM-Secret"),
    x_openhim_role: Optional[str] = Header(None, alias="X-OpenHIM-Role"),
    x_openhim_facilities: Optional[str] = Header(None, alias="X-OpenHIM-Facilities"),
) -> Dict[str, Any]:
    raw_token = None
    if authorization and authorization.startswith("Bearer "):
        raw_token = authorization.split(" ")[1]
    elif token:
        raw_token = token

    if raw_token:
        payload, err_reason = decode_access_token_with_reason(raw_token)
        if not payload:
            if err_reason == "version_mismatch":
                raise HTTPException(
                    status_code=401,
                    detail=f"IMNID Hub was updated to {get_app_version()}. Please sign in again.",
                )
            raise HTTPException(status_code=401, detail="Session expired or invalid token")
        enriched = dict(payload)
        live = get_live_user_auth_state(enriched.get("id"), enriched.get("username"))
        if live:
            enriched["role"] = live["role"]
            enriched["allowed_facilities"] = live["allowed_facilities"]
            enriched["module_permissions"] = live["module_permissions"]
            enriched["must_change_password"] = live["must_change_password"]
        else:
            enriched["module_permissions"] = normalize_module_permissions(
                enriched.get("role", "viewer"),
                enriched.get("module_permissions"),
            )
        return enriched

    # OpenHIM channel shared-secret authentication (for automated HIE mediation channels)
    configured_secret = (settings.OPENHIM_SHARED_SECRET or "").strip()
    if configured_secret and x_openhim_clientid and x_openhim_secret:
        if hmac.compare_digest(x_openhim_secret.strip(), configured_secret):
            assigned_role = (x_openhim_role or "operator").strip().lower()
            if assigned_role not in ("admin", "operator", "viewer"):
                assigned_role = "operator"
            return {
                "id": 0,
                "username": f"openhim:{x_openhim_clientid.strip()}",
                "role": assigned_role,
                "auth_source": "openhim_channel",
                "client_id": x_openhim_clientid.strip(),
                "allowed_facilities": parse_allowed_facilities(x_openhim_facilities),
                "module_permissions": normalize_module_permissions(assigned_role),
            }
        raise HTTPException(status_code=401, detail="Invalid OpenHIM channel credentials")

    raise HTTPException(status_code=401, detail="Authentication credentials missing or invalid")


def require_roles(*allowed_roles: str) -> Callable[..., Dict[str, Any]]:
    """FastAPI RBAC dependency enforcing role authorization (e.g., admin, operator)."""
    normalized_allowed = {r.strip().lower() for r in allowed_roles}

    def _dependency(current_user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
        role = str(current_user.get("role") or "viewer").strip().lower()
        if role not in normalized_allowed:
            raise HTTPException(
                status_code=403,
                detail=f"Insufficient permissions: role '{role}' cannot perform this operation (required: {', '.join(sorted(normalized_allowed))}).",
            )
        return current_user

    return _dependency


def require_operator(
    request: Request,
    current_user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    """Allow admins or any account granted 'edit' access for the target API module."""
    role = str(current_user.get("role") or "viewer").strip().lower()
    if role == "admin":
        return current_user
    mod = infer_module_from_path(request.url.path)
    if mod and mod in MODULE_LABELS:
        if has_module_access(current_user, mod, "edit"):
            return current_user
        raise HTTPException(
            status_code=403,
            detail=f"Insufficient permissions: edit access to '{MODULE_LABELS[mod]}' is required.",
        )
    if role == "operator":
        return current_user
    raise HTTPException(
        status_code=403,
        detail=f"Insufficient permissions: role '{role}' cannot perform this operation.",
    )


require_admin = require_roles("admin")


def user_can_access_facility(
    user: Dict[str, Any],
    facility_name: Optional[str] = None,
    facility_code: Optional[str] = None,
) -> bool:
    """Enforce multi-facility tenant scoping (admins and wildcard '*' users access all facilities)."""
    role = str(user.get("role") or "viewer").strip().lower()
    if role == "admin":
        return True
    allowed = parse_allowed_facilities(user.get("allowed_facilities"))
    if "*" in allowed:
        return True
    allowed_lower = {a.strip().lower() for a in allowed if a.strip()}
    if facility_name and facility_name.strip().lower() in allowed_lower:
        return True
    if facility_code and facility_code.strip().lower() in allowed_lower:
        return True
    return False


def assert_facility_access(
    user: Dict[str, Any],
    facility_name: Optional[str] = None,
    facility_code: Optional[str] = None,
) -> None:
    if not (facility_name or facility_code):
        return
    if not user_can_access_facility(user, facility_name=facility_name, facility_code=facility_code):
        label = facility_name or facility_code or "requested facility"
        raise HTTPException(
            status_code=403,
            detail=f"Facility access denied: account '{user.get('username')}' is not authorized for '{label}'.",
        )

@router.post("/login", response_model=LoginResponse)
def login(req: LoginRequest):
    conn = get_db_connection()
    row = conn.execute("SELECT * FROM users WHERE username = ?", (req.username.strip(),)).fetchone()
    conn.close()

    if not row or not verify_password(req.password, row["password_hash"]):
        record_audit_event(
            actor=req.username.strip() or "unknown",
            category="auth",
            action="login_failed",
            target="session",
            status="failed",
            details="Invalid username or password",
        )
        raise HTTPException(status_code=401, detail="Invalid username or password")

    must_change = bool(row["must_change_password"]) if "must_change_password" in row.keys() else False
    allowed_facs = parse_allowed_facilities(
        row["allowed_facilities"] if "allowed_facilities" in row.keys() else '["*"]'
    )
    mod_perms = normalize_module_permissions(
        row["role"],
        row["module_permissions"] if "module_permissions" in row.keys() else None,
    )

    user_data = {
        "id": row["id"],
        "username": row["username"],
        "role": row["role"],
        "must_change_password": must_change,
        "allowed_facilities": allowed_facs,
        "module_permissions": mod_perms,
    }
    token = create_access_token(user_data)
    record_audit_event(
        actor=row["username"],
        role=row["role"],
        category="auth",
        action="login_success",
        target="session",
        status="success",
        details="User authenticated",
    )
    return LoginResponse(access_token=token, must_change_password=must_change, user=user_data)

@router.post("/change-password")
def change_password(req: ChangePasswordRequest, current_user: Dict[str, Any] = Depends(get_current_user)):
    user_id = current_user.get("id")
    if not user_id:
        raise HTTPException(status_code=400, detail="Invalid user token payload")

    if len(req.new_password) < 8:
        raise HTTPException(status_code=400, detail="New password must be at least 8 characters long")

    conn = get_db_connection()
    row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    conn.close()

    if not row or not verify_password(req.current_password, row["password_hash"]):
        raise HTTPException(status_code=400, detail="Current password verification failed")

    from backend.core.database import update_user_password
    update_user_password(user_id, req.new_password)
    record_audit_event(
        actor=str(current_user.get("username") or user_id),
        role=str(current_user.get("role") or ""),
        category="auth",
        action="password_changed",
        target=str(current_user.get("username") or user_id),
        status="success",
        details="User updated their password",
    )
    return {"ok": True, "message": "Password changed successfully"}

@router.get("/me")
def get_me(user: Dict[str, Any] = Depends(get_current_user)):
    return {
        "user": user,
        "app_version": get_app_version(),
        "build_id": get_build_id(),
    }

@router.post("/refresh", response_model=LoginResponse)
def refresh_token(current_user: Dict[str, Any] = Depends(get_current_user)):
    user_data = {
        "id": current_user.get("id"),
        "username": current_user.get("username"),
        "role": current_user.get("role", "viewer"),
        "must_change_password": bool(current_user.get("must_change_password", False)),
        "allowed_facilities": parse_allowed_facilities(current_user.get("allowed_facilities")),
        "module_permissions": normalize_module_permissions(
            current_user.get("role", "viewer"),
            current_user.get("module_permissions"),
        ),
    }
    new_token = create_access_token(user_data)
    return LoginResponse(
        access_token=new_token,
        must_change_password=user_data["must_change_password"],
        user=user_data
    )

@router.post("/logout")
def logout():
    return {"ok": True, "message": "Logged out successfully"}


@router.get("/users")
def get_users(current_user: Dict[str, Any] = Depends(require_admin)):
    return {"users": list_users_summary()}


@router.put("/users/{user_id}/facilities")
def set_user_facilities(
    user_id: int,
    req: UpdateUserFacilitiesRequest,
    current_user: Dict[str, Any] = Depends(require_admin),
):
    updated = update_user_allowed_facilities(user_id, req.allowed_facilities)
    if not updated:
        raise HTTPException(status_code=404, detail=f"User {user_id} not found")
    return {"ok": True, "user_id": user_id, "allowed_facilities": req.allowed_facilities}


@router.post("/users")
def create_user(
    req: CreateUserRequest,
    current_user: Dict[str, Any] = Depends(require_admin),
):
    try:
        user = create_user_account(
            username=req.username,
            password=req.password,
            role=req.role,
            allowed_facilities=req.allowed_facilities,
            module_permissions=req.module_permissions,
            must_change_password=req.must_change_password,
        )
        perms_summary = ",".join(
            f"{k}:{v}" for k, v in (user.get("module_permissions") or {}).items() if v != "none"
        )
        record_audit_event(
            actor=str(current_user.get("username") or "admin"),
            role=str(current_user.get("role") or "admin"),
            category="users",
            action="user_created",
            target=user["username"],
            status="success",
            details=f"role={user['role']}, facilities={','.join(user.get('allowed_facilities') or ['*'])}, modules={perms_summary}",
        )
        return {"ok": True, "user": user}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.put("/users/{user_id}")
def update_user(
    user_id: int,
    req: UpdateUserRequest,
    current_user: Dict[str, Any] = Depends(require_admin),
):
    try:
        user = update_user_account(
            user_id,
            role=req.role,
            allowed_facilities=req.allowed_facilities,
            module_permissions=req.module_permissions,
            new_password=req.new_password,
            must_change_password=req.must_change_password,
        )
        if not user:
            raise HTTPException(status_code=404, detail=f"User {user_id} not found")
        changes = []
        if req.role is not None:
            changes.append(f"role={user['role']}")
        if req.allowed_facilities is not None:
            changes.append(f"facilities={','.join(user.get('allowed_facilities') or ['*'])}")
        if req.module_permissions is not None:
            perms_summary = ",".join(
                f"{k}:{v}" for k, v in (user.get("module_permissions") or {}).items() if v != "none"
            )
            changes.append(f"modules={perms_summary}")
        if req.new_password:
            changes.append("password_reset=yes")
        if req.must_change_password is not None:
            changes.append(f"must_change_password={bool(req.must_change_password)}")
        record_audit_event(
            actor=str(current_user.get("username") or "admin"),
            role=str(current_user.get("role") or "admin"),
            category="users",
            action="user_updated",
            target=user["username"],
            status="success",
            details=", ".join(changes) or "Account updated",
        )
        return {"ok": True, "user": user}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.delete("/users/{user_id}")
def delete_user(
    user_id: int,
    current_user: Dict[str, Any] = Depends(require_admin),
):
    if int(current_user.get("id") or -1) == int(user_id):
        raise HTTPException(status_code=400, detail="You cannot delete your own active account.")
    try:
        if not delete_user_account(user_id):
            raise HTTPException(status_code=404, detail=f"User {user_id} not found")
        record_audit_event(
            actor=str(current_user.get("username") or "admin"),
            role=str(current_user.get("role") or "admin"),
            category="users",
            action="user_deleted",
            target=f"user_id:{user_id}",
            status="success",
            details="User account permanently removed",
        )
        return {"ok": True, "deleted_id": user_id}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
