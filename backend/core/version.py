"""Application version and build fingerprint resolution.

Provides a deterministic build/version tag (`get_session_version_tag()`) that
stays constant across normal restarts of the SAME installed version, but changes
automatically whenever IMNID Hub is updated to a new release or rebuilt binary,
allowing backend JWT verification to invalidate sessions from older versions.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Optional

logger = logging.getLogger("imnid.version")

_CACHE: Optional[Dict[str, str]] = None


def _read_bundled_build_info() -> Dict[str, str]:
    candidates = [
        Path(__file__).resolve().parent / "_build_info.json",
    ]
    if getattr(sys, "frozen", False):
        meipass = getattr(sys, "_MEIPASS", "")
        if meipass:
            candidates.insert(0, Path(meipass) / "backend" / "core" / "_build_info.json")
        exe_dir = Path(sys.executable).resolve().parent
        candidates.append(exe_dir / "_build_info.json")

    for p in candidates:
        if p.is_file():
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
                if isinstance(data, dict) and (data.get("version") or data.get("build_id")):
                    return {
                        "version": str(data.get("version") or "").strip(),
                        "build_id": str(data.get("build_id") or "").strip(),
                    }
            except Exception:
                pass
    return {}


def _frontend_index_hash() -> str:
    candidates = []
    if getattr(sys, "frozen", False):
        meipass = getattr(sys, "_MEIPASS", "")
        if meipass:
            candidates.append(Path(meipass) / "frontend" / "dist" / "index.html")
        exe_dir = Path(sys.executable).resolve().parent
        candidates.append(exe_dir / "frontend" / "dist" / "index.html")
    repo_root = Path(__file__).resolve().parent.parent.parent
    candidates.extend([
        repo_root / "frontend" / "dist" / "index.html",
        Path.cwd() / "frontend" / "dist" / "index.html",
    ])
    for p in candidates:
        if p.is_file():
            try:
                return hashlib.sha256(p.read_bytes()).hexdigest()[:10]
            except Exception:
                pass
    return ""


def _git_version_and_sha() -> tuple[str, str]:
    repo_root = Path(__file__).resolve().parent.parent.parent
    tag = ""
    sha = ""
    try:
        r_tag = subprocess.run(
            ["git", "describe", "--tags", "--abbrev=0", "--match", "v*"],
            cwd=str(repo_root),
            capture_output=True,
            text=True,
            timeout=3,
        )
        if r_tag.returncode == 0:
            tag = r_tag.stdout.strip()
    except Exception:
        pass
    try:
        r_sha = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=str(repo_root),
            capture_output=True,
            text=True,
            timeout=3,
        )
        if r_sha.returncode == 0:
            sha = r_sha.stdout.strip()
    except Exception:
        pass
    return tag, sha


def _resolve_build_info() -> Dict[str, str]:
    global _CACHE
    if _CACHE is not None:
        return _CACHE

    bundled = _read_bundled_build_info()
    env_ver = (os.getenv("IMNID_APP_VERSION") or "").strip()
    env_bid = (os.getenv("IMNID_BUILD_ID") or "").strip()

    version = env_ver or bundled.get("version") or ""
    build_id = env_bid or bundled.get("build_id") or ""

    if not version or not build_id:
        git_tag, git_sha = _git_version_and_sha()
        fe_hash = _frontend_index_hash()
        if not version:
            version = git_tag or "v2.4.5"
        if not build_id:
            parts = [version]
            if git_sha:
                parts.append(git_sha)
            if fe_hash:
                parts.append(fe_hash)
            build_id = "-".join(parts)

    _CACHE = {
        "version": version,
        "build_id": build_id,
        "session_tag": f"{version}:{build_id}",
    }
    return _CACHE


def reset_version_cache() -> None:
    """Reset cached version info (used by tests simulating an upgrade)."""
    global _CACHE
    _CACHE = None


def get_app_version() -> str:
    return _resolve_build_info()["version"]


def get_build_id() -> str:
    return _resolve_build_info()["build_id"]


def get_session_version_tag() -> str:
    """Return the version/build tag bound into every JWT for this installed version."""
    return _resolve_build_info()["session_tag"]


def record_installed_version_in_db() -> Dict[str, Optional[str]]:
    """Record the running version/build in SQLite `app_metadata` and detect upgrades."""
    from backend.core.database import get_db_connection

    cur_ver = get_app_version()
    cur_bid = get_build_id()
    cur_tag = get_session_version_tag()
    now = datetime.now(timezone.utc).isoformat()
    prev_ver: Optional[str] = None
    prev_tag: Optional[str] = None
    upgraded = False

    try:
        conn = get_db_connection()
        rows = conn.execute(
            "SELECT key, value FROM app_metadata WHERE key IN ('app_version', 'session_version_tag')"
        ).fetchall()
        existing = {str(r["key"]): str(r["value"]) for r in rows}
        prev_ver = existing.get("app_version")
        prev_tag = existing.get("session_version_tag")
        upgraded = bool(prev_tag and prev_tag != cur_tag)

        for k, v in (
            ("app_version", cur_ver),
            ("build_id", cur_bid),
            ("session_version_tag", cur_tag),
        ):
            conn.execute(
                """
                INSERT INTO app_metadata (key, value, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
                """,
                (k, v, now),
            )
        conn.commit()
        conn.close()
        if upgraded:
            logger.info(
                f"IMNID Hub upgraded from {prev_ver or prev_tag} to {cur_ver} ({cur_bid}) — "
                "all sessions from previous versions have been invalidated."
            )
    except Exception as exc:
        logger.warning(f"Could not record installed app version in metadata table: {exc}")

    return {
        "previous_version": prev_ver,
        "current_version": cur_ver,
        "build_id": cur_bid,
        "upgraded": upgraded,
    }
