import base64
import hashlib
from datetime import datetime, timedelta, timezone
from typing import Optional, Dict, Any

import bcrypt
import jwt
from cryptography.fernet import Fernet
from backend.core.config import settings

def _get_fernet() -> Fernet:
    # Derive a valid 32-byte url-safe base64 key from APP_SECRET_KEY
    digest = hashlib.sha256(settings.APP_SECRET_KEY.encode()).digest()
    key = base64.urlsafe_b64encode(digest)
    return Fernet(key)

def encrypt_secret(plain_text: str) -> str:
    if not plain_text:
        return ""
    f = _get_fernet()
    return f.encrypt(plain_text.encode("utf-8")).decode("utf-8")

def decrypt_secret(cipher_text: str) -> str:
    if not cipher_text:
        return ""
    try:
        f = _get_fernet()
        return f.decrypt(cipher_text.encode("utf-8")).decode("utf-8")
    except Exception:
        return ""

def mask_secret(secret: str) -> str:
    if not secret:
        return ""
    return "••••••••"

def hash_password(password: str) -> str:
    salt = bcrypt.gensalt()
    return bcrypt.hashpw(password.encode("utf-8"), salt).decode("utf-8")

def verify_password(plain_password: str, hashed_password: str) -> bool:
    try:
        return bcrypt.checkpw(plain_password.encode("utf-8"), hashed_password.encode("utf-8"))
    except Exception:
        return False

def create_access_token(data: Dict[str, Any], expires_delta: Optional[timedelta] = None) -> str:
    from backend.core.version import get_session_version_tag

    to_encode = data.copy()
    if expires_delta:
        expire = datetime.now(timezone.utc) + expires_delta
    else:
        expire = datetime.now(timezone.utc) + timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    to_encode.update({"exp": expire, "app_ver": get_session_version_tag()})
    encoded_jwt = jwt.encode(to_encode, settings.JWT_SECRET, algorithm=settings.JWT_ALGORITHM)
    return encoded_jwt


def decode_access_token_with_reason(token: str) -> tuple[Optional[Dict[str, Any]], Optional[str]]:
    """Decode JWT and enforce current app version binding.

    Returns `(payload, None)` on success, or `(None, reason)` where `reason` is
    `'version_mismatch'` if the token was signed for an older IMNID Hub release,
    or `'invalid'` if expired/corrupt.
    """
    from backend.core.version import get_session_version_tag

    try:
        payload = jwt.decode(token, settings.JWT_SECRET, algorithms=[settings.JWT_ALGORITHM])
    except (jwt.PyJWTError, Exception):
        return None, "invalid"

    if not isinstance(payload, dict):
        return None, "invalid"

    token_ver = str(payload.get("app_ver") or "").strip()
    if token_ver != get_session_version_tag():
        return None, "version_mismatch"
    return payload, None


def decode_access_token(token: str) -> Optional[Dict[str, Any]]:
    payload, _reason = decode_access_token_with_reason(token)
    return payload
