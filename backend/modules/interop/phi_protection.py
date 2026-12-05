from __future__ import annotations

import base64
import hashlib
import logging
import os
import shutil
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

from cryptography.fernet import Fernet

from backend.core.config import settings

logger = logging.getLogger("imnid.interop.phi")

ENCRYPTED_MAGIC = b"IMNID_PHI_ENC_V1:"


def _get_phi_fernet() -> Fernet:
    key_material = hashlib.sha256((settings.APP_SECRET_KEY + ":phi-at-rest").encode("utf-8")).digest()
    return Fernet(base64.urlsafe_b64encode(key_material))


def is_encrypted_artifact(path: Path) -> bool:
    try:
        if not path.is_file():
            return False
        with open(path, "rb") as f:
            head = f.read(len(ENCRYPTED_MAGIC))
        return head == ENCRYPTED_MAGIC
    except Exception:
        return False


def encrypt_file_at_rest(path: Path) -> Path:
    """Encrypt a staging PHI CSV/JSON artifact in-place using Fernet (AES-128-CBC + HMAC-SHA256)."""
    if not path.is_file() or is_encrypted_artifact(path):
        return path
    raw = path.read_bytes()
    token = _get_phi_fernet().encrypt(raw)
    tmp = path.with_suffix(path.suffix + ".enc.tmp")
    tmp.write_bytes(ENCRYPTED_MAGIC + token)
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        pass
    tmp.replace(path)
    return path


def decrypt_file_bytes(path: Path) -> bytes:
    raw = path.read_bytes()
    if raw.startswith(ENCRYPTED_MAGIC):
        return _get_phi_fernet().decrypt(raw[len(ENCRYPTED_MAGIC):])
    return raw


def decrypt_file_to_temp(path: Path) -> Path:
    """Return a readable path for a possibly encrypted PHI file (decrypting to a private temp file if needed)."""
    if not is_encrypted_artifact(path):
        return path
    plaintext = decrypt_file_bytes(path)
    fd, tmp_name = tempfile.mkstemp(prefix="imnid_phi_", suffix=path.suffix)
    try:
        os.chmod(tmp_name, 0o600)
    except OSError:
        pass
    with os.fdopen(fd, "wb") as f:
        f.write(plaintext)
    return Path(tmp_name)


def secure_delete_file(path: Path) -> int:
    """Overwrite small PHI staging files before unlinking, returning freed bytes."""
    if not path.is_file():
        return 0
    try:
        size = path.stat().st_size
        if 0 < size <= 20 * 1024 * 1024:
            with open(path, "r+b") as f:
                f.write(b"\x00" * size)
                f.flush()
        path.unlink(missing_ok=True)
        return size
    except Exception:
        try:
            size = path.stat().st_size if path.exists() else 0
            path.unlink(missing_ok=True)
            return size
        except Exception:
            return 0


def _protected_checkpoint_paths() -> Set[Path]:
    protected: Set[Path] = set()
    chk_file = settings.checkpoints_dir / "sync_checkpoint.json"
    if chk_file.is_file():
        try:
            import json
            data = json.loads(chk_file.read_text(encoding="utf-8"))
            if data.get("can_resume"):
                arts = data.get("artifacts") or {}
                for k in ("transformed_csv", "import_log_csv"):
                    p = arts.get(k)
                    if p:
                        protected.add(Path(p).resolve())
        except Exception:
            pass
    return protected


def get_phi_staging_status(exports_dir: Optional[Path] = None) -> Dict[str, Any]:
    root = (exports_dir or settings.exports_dir).resolve()
    total_files = 0
    encrypted_files = 0
    plaintext_files = 0
    total_bytes = 0
    oldest_mtime: Optional[float] = None

    if root.is_dir():
        for dirpath, _dirnames, filenames in os.walk(root):
            for fname in filenames:
                if not fname.lower().endswith((".csv", ".json", ".xlsx")):
                    continue
                p = Path(dirpath) / fname
                try:
                    st = p.stat()
                except OSError:
                    continue
                total_files += 1
                total_bytes += st.st_size
                if oldest_mtime is None or st.st_mtime < oldest_mtime:
                    oldest_mtime = st.st_mtime
                if is_encrypted_artifact(p):
                    encrypted_files += 1
                else:
                    plaintext_files += 1

    return {
        "exports_dir": str(root),
        "total_files": total_files,
        "encrypted_files": encrypted_files,
        "plaintext_files": plaintext_files,
        "total_bytes": total_bytes,
        "oldest_file_at": datetime.fromtimestamp(oldest_mtime, tz=timezone.utc).isoformat() if oldest_mtime else None,
        "policy": {
            "encrypt_staging": bool(settings.PHI_ENCRYPT_STAGING),
            "retention_hours": int(settings.PHI_RETENTION_HOURS),
            "auto_purge_on_success": bool(settings.PHI_AUTO_PURGE_ON_SUCCESS),
        },
    }


def purge_expired_phi_artifacts(
    *,
    exports_dir: Optional[Path] = None,
    retention_hours: Optional[float] = None,
    force_all: bool = False,
    preserve_resumable_checkpoint: bool = True,
) -> Dict[str, Any]:
    """
    Purge staging PHI files (job_* directories and CSV/JSON exports) older than retention_hours.
    When force_all=True, purges all non-protected staging files immediately.
    """
    root = (exports_dir or settings.exports_dir).resolve()
    ttl_hours = float(settings.PHI_RETENTION_HOURS if retention_hours is None else retention_hours)
    cutoff = time.time() - (ttl_hours * 3600.0)
    protected = _protected_checkpoint_paths() if preserve_resumable_checkpoint else set()

    purged_files = 0
    freed_bytes = 0
    skipped_protected = 0

    if root.is_dir():
        for dirpath, _dirnames, filenames in os.walk(root, topdown=False):
            dpath = Path(dirpath)
            for fname in filenames:
                if not fname.lower().endswith((".csv", ".json", ".xlsx")):
                    continue
                p = dpath / fname
                try:
                    resolved = p.resolve()
                    if resolved in protected:
                        skipped_protected += 1
                        continue
                    st = p.stat()
                    if force_all or st.st_mtime < cutoff:
                        freed_bytes += secure_delete_file(p)
                        purged_files += 1
                except OSError:
                    continue

            # Remove empty job_* subdirectories
            if dpath != root and dpath.name.startswith("job_"):
                try:
                    if not any(dpath.iterdir()):
                        shutil.rmtree(dpath, ignore_errors=True)
                except OSError:
                    pass

    return {
        "purged_files": purged_files,
        "freed_bytes": freed_bytes,
        "skipped_protected": skipped_protected,
        "retention_hours": ttl_hours,
        "force_all": force_all,
    }


def apply_post_sync_phi_policy(
    artifact_paths: List[Optional[Path]],
    *,
    succeeded_cleanly: bool,
    keep_for_resume: bool = False,
) -> Dict[str, Any]:
    """Apply configured post-sync PHI policy (auto-purge or encrypt-at-rest)."""
    purged = 0
    encrypted = 0
    for p in artifact_paths:
        if not p or not Path(p).is_file():
            continue
        path = Path(p)
        if settings.PHI_AUTO_PURGE_ON_SUCCESS and succeeded_cleanly and not keep_for_resume:
            secure_delete_file(path)
            purged += 1
        elif settings.PHI_ENCRYPT_STAGING:
            encrypt_file_at_rest(path)
            encrypted += 1
    return {"purged": purged, "encrypted": encrypted}
