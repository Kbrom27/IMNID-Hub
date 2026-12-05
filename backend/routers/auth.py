import hmac
from fastapi import APIRouter, HTTPException, Depends, Header, Query
from pydantic import BaseModel
from typing import Callable, Optional, Dict, Any
from backend.core.config import settings
from backend.core.database import get_db_connection
from backend.core.security import verify_password, create_access_token, decode_access_token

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

def get_current_user(
    authorization: Optional[str] = Header(None),
    token: Optional[str] = Query(None),
    x_openhim_clientid: Optional[str] = Header(None, alias="X-OpenHIM-ClientID"),
    x_openhim_secret: Optional[str] = Header(None, alias="X-OpenHIM-Secret"),
    x_openhim_role: Optional[str] = Header(None, alias="X-OpenHIM-Role"),
) -> Dict[str, Any]:
    raw_token = None
    if authorization and authorization.startswith("Bearer "):
        raw_token = authorization.split(" ")[1]
    elif token:
        raw_token = token

    if raw_token:
        payload = decode_access_token(raw_token)
        if not payload:
            raise HTTPException(status_code=401, detail="Session expired or invalid token")
        return payload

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


require_operator = require_roles("admin", "operator")
require_admin = require_roles("admin")

@router.post("/login", response_model=LoginResponse)
def login(req: LoginRequest):
    conn = get_db_connection()
    row = conn.execute("SELECT * FROM users WHERE username = ?", (req.username.strip(),)).fetchone()
    conn.close()

    if not row or not verify_password(req.password, row["password_hash"]):
        raise HTTPException(status_code=401, detail="Invalid username or password")

    must_change = bool(row["must_change_password"]) if "must_change_password" in row.keys() else False

    user_data = {
        "id": row["id"],
        "username": row["username"],
        "role": row["role"],
        "must_change_password": must_change
    }
    token = create_access_token(user_data)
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
    return {"ok": True, "message": "Password changed successfully"}

@router.get("/me")
def get_me(user: Dict[str, Any] = Depends(get_current_user)):
    return {"user": user}

@router.post("/refresh", response_model=LoginResponse)
def refresh_token(current_user: Dict[str, Any] = Depends(get_current_user)):
    user_data = {
        "id": current_user.get("id"),
        "username": current_user.get("username"),
        "role": current_user.get("role", "viewer"),
        "must_change_password": bool(current_user.get("must_change_password", False))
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
