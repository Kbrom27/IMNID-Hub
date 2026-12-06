"""
Universal, Non-Invasive Resumable Checkpoint Manager for IMNID Hub Jobs.

Provides atomic state persistence, O(1) append-only JSONL partial-record streaming
(e.g. flushing every 100 concepts or 1,000 DHIS2 TEIs as they arrive), and O(1)
append-only completed-key tracking so any interrupted Export, Import, Sync, or
Migration can resume from the exact item/page/row where it stopped without
altering any underlying clinical, mapping, or transformation logic.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set

from backend.core.config import settings
from backend.core.security import decrypt_secret, encrypt_secret

_THREAD_LOCAL = threading.local()


def _safe_id(raw: str) -> str:
    cleaned = "".join(ch for ch in str(raw or "") if ch.isalnum() or ch in ("-", "_"))
    return cleaned[:64] or "default"


def _json_safe(obj: Any) -> Any:
    if obj is None or isinstance(obj, (str, int, float, bool)):
        return obj
    if isinstance(obj, Path):
        return str(obj)
    if isinstance(obj, dict):
        return {str(k): _json_safe(v) for k, v in obj.items() if not callable(v)}
    if isinstance(obj, (list, tuple, set)):
        return [_json_safe(v) for v in obj if not callable(v)]
    return str(obj)


class JobCheckpoint:
    """Per-operation durable checkpoint stored under `<DATA_DIR>/checkpoints/jobs/<checkpoint_id>/`."""

    def __init__(
        self,
        checkpoint_id: str,
        *,
        module: str = "",
        action: str = "",
        job_id: str = "",
        resumed: bool = False,
    ) -> None:
        self.checkpoint_id = _safe_id(checkpoint_id)
        self.module = module
        self.action = action
        self.job_id = job_id or self.checkpoint_id
        self.resumed = resumed
        self._lock = threading.Lock()
        self._done_cache: Dict[str, Set[str]] = {}
        self.dir_path = settings.checkpoints_dir / "jobs" / self.checkpoint_id
        self.state_path = self.dir_path / "state.json"
        self.spec_path = self.dir_path / "worker_spec.enc"

    def exists(self) -> bool:
        return self.state_path.is_file()

    def _ensure_dir(self) -> None:
        self.dir_path.mkdir(parents=True, exist_ok=True)

    # ------------------------------------------------------------------
    # State & cursor persistence (atomic temp-file + os.replace)
    # ------------------------------------------------------------------
    def get_state(self) -> Dict[str, Any]:
        if not self.state_path.is_file():
            return {}
        try:
            return json.loads(self.state_path.read_text(encoding="utf-8"))
        except Exception:
            return {}

    def get_cursor(self, namespace: str = "default") -> Dict[str, Any]:
        st = self.get_state()
        cursors = st.get("cursors")
        if isinstance(cursors, dict) and isinstance(cursors.get(namespace), dict):
            return dict(cursors[namespace])
        if namespace == "default" and isinstance(st.get("cursor"), dict):
            return dict(st["cursor"])
        return {}

    def save_state(
        self,
        *,
        stage: Optional[str] = None,
        cursor: Optional[Dict[str, Any]] = None,
        namespace: str = "default",
        items_done: Optional[int] = None,
        total: Optional[int] = None,
        counters: Optional[Dict[str, Any]] = None,
        extra: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        with self._lock:
            self._ensure_dir()
            st = self.get_state()
            st.setdefault("checkpoint_id", self.checkpoint_id)
            if self.module:
                st["module"] = self.module
            if self.action:
                st["action"] = self.action
            if self.job_id:
                st["job_id"] = self.job_id
            if stage is not None:
                st["stage"] = stage
            if cursor is not None:
                cursors = st.get("cursors") if isinstance(st.get("cursors"), dict) else {}
                cursors[namespace] = _json_safe(cursor)
                st["cursors"] = cursors
                if namespace == "default":
                    st["cursor"] = cursors[namespace]
            if items_done is not None:
                st["items_done"] = int(items_done)
            if total is not None:
                st["total"] = int(total)
            if counters is not None:
                merged = dict(st.get("counters") or {})
                merged.update(_json_safe(counters))
                st["counters"] = merged
            if extra is not None:
                ex = dict(st.get("extra") or {})
                ex.update(_json_safe(extra))
                st["extra"] = ex
            st["updated_at"] = datetime.now(timezone.utc).isoformat()

            tmp = self.state_path.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(st, indent=2, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, self.state_path)
            return st

    def summary(self) -> Optional[Dict[str, Any]]:
        st = self.get_state()
        if not st:
            return None
        return {
            "checkpoint_id": self.checkpoint_id,
            "stage": st.get("stage") or "",
            "items_done": int(st.get("items_done") or 0),
            "total": int(st.get("total") or 0),
            "updated_at": st.get("updated_at"),
        }

    # ------------------------------------------------------------------
    # Incremental JSONL record streaming (for Exports & Fetches)
    # ------------------------------------------------------------------
    def _stream_path(self, stream_name: str) -> Path:
        return self.dir_path / f"stream_{_safe_id(stream_name)}.jsonl"

    def append_records(self, stream_name: str, records: Sequence[Any]) -> int:
        if not records:
            return 0
        with self._lock:
            self._ensure_dir()
            spath = self._stream_path(stream_name)
            with spath.open("a", encoding="utf-8") as fh:
                for rec in records:
                    fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
                fh.flush()
            return len(records)

    def load_records(self, stream_name: str) -> List[Any]:
        spath = self._stream_path(stream_name)
        if not spath.is_file():
            return []
        out: List[Any] = []
        with spath.open("r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    out.append(json.loads(line))
                except json.JSONDecodeError:
                    # Safely ignore a truncated final line if process crashed mid-flush
                    continue
        return out

    def clear_stream(self, stream_name: str) -> None:
        spath = self._stream_path(stream_name)
        if spath.is_file():
            try:
                spath.unlink()
            except Exception:
                pass

    # ------------------------------------------------------------------
    # Append-only completed-key tracking (for Imports, Syncs & Migrations)
    # ------------------------------------------------------------------
    def _keys_path(self, namespace: str) -> Path:
        return self.dir_path / f"keys_{_safe_id(namespace)}.txt"

    def get_done_keys(self, namespace: str = "default") -> Set[str]:
        with self._lock:
            if namespace in self._done_cache:
                return set(self._done_cache[namespace])
            kpath = self._keys_path(namespace)
            keys: Set[str] = set()
            if kpath.is_file():
                try:
                    with kpath.open("r", encoding="utf-8") as fh:
                        for line in fh:
                            k = line.strip()
                            if k:
                                keys.add(k)
                except Exception:
                    pass
            self._done_cache[namespace] = keys
            return set(keys)

    def is_done(self, namespace: str, key: str) -> bool:
        k = str(key or "").strip()
        if not k:
            return False
        if namespace not in self._done_cache:
            self.get_done_keys(namespace)
        return k in self._done_cache.get(namespace, set())

    def mark_done(self, namespace: str, key: str) -> None:
        k = str(key or "").strip()
        if not k:
            return
        with self._lock:
            if namespace not in self._done_cache:
                self._done_cache[namespace] = set()
                kpath = self._keys_path(namespace)
                if kpath.is_file():
                    try:
                        for line in kpath.read_text(encoding="utf-8").splitlines():
                            if line.strip():
                                self._done_cache[namespace].add(line.strip())
                    except Exception:
                        pass
            if k in self._done_cache[namespace]:
                return
            self._ensure_dir()
            self._done_cache[namespace].add(k)
            with self._keys_path(namespace).open("a", encoding="utf-8") as fh:
                fh.write(k.replace("\n", " ") + "\n")
                fh.flush()

    def mark_done_many(self, namespace: str, keys: Iterable[str]) -> int:
        added = 0
        for k in keys:
            if not self.is_done(namespace, k):
                self.mark_done(namespace, k)
                added += 1
        return added

    def done_count(self, namespace: str = "default") -> int:
        return len(self.get_done_keys(namespace))

    # ------------------------------------------------------------------
    # Encrypted Worker Spec persistence (allows Resume even after restart!)
    # ------------------------------------------------------------------
    def save_worker_spec(
        self,
        *,
        module_path: str,
        func_name: str,
        job_module: str,
        job_action: str,
        kwargs: Dict[str, Any],
    ) -> None:
        with self._lock:
            self._ensure_dir()
            payload = {
                "module_path": module_path,
                "func_name": func_name,
                "job_module": job_module,
                "job_action": job_action,
                "kwargs": _json_safe(kwargs),
            }
            enc = encrypt_secret(json.dumps(payload, ensure_ascii=False))
            tmp = self.spec_path.with_suffix(".enc.tmp")
            tmp.write_text(enc, encoding="utf-8")
            os.replace(tmp, self.spec_path)

    def load_worker_spec(self) -> Optional[Dict[str, Any]]:
        if not self.spec_path.is_file():
            return None
        try:
            raw = decrypt_secret(self.spec_path.read_text(encoding="utf-8"))
            data = json.loads(raw)
            return data if isinstance(data, dict) else None
        except Exception:
            return None

    def has_worker_spec(self) -> bool:
        return self.spec_path.is_file()

    def clear(self) -> None:
        with self._lock:
            self._done_cache.clear()
            if self.dir_path.exists():
                shutil.rmtree(self.dir_path, ignore_errors=True)


def set_active_checkpoint(ckpt: Optional[JobCheckpoint]) -> None:
    _THREAD_LOCAL.checkpoint = ckpt


def get_active_checkpoint() -> Optional[JobCheckpoint]:
    return getattr(_THREAD_LOCAL, "checkpoint", None)


@contextmanager
def active_checkpoint_context(ckpt: Optional[JobCheckpoint]):
    prev = get_active_checkpoint()
    set_active_checkpoint(ckpt)
    try:
        yield ckpt
    finally:
        set_active_checkpoint(prev)


def make_stream_key(*parts: Any) -> str:
    raw = "|".join(str(p or "") for p in parts)
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]


def load_job_checkpoint_summary(checkpoint_id: str) -> Optional[Dict[str, Any]]:
    ckpt = JobCheckpoint(checkpoint_id)
    return ckpt.summary()


def has_persisted_worker_spec(checkpoint_id: str) -> bool:
    return JobCheckpoint(checkpoint_id).has_worker_spec()
