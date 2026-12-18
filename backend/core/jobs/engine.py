import importlib
import json
import logging
import queue
import threading
import time
import uuid
from collections import deque
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Any, Optional, Callable, Generator, List, Set

from backend.core.config import settings
from backend.core.database import get_db_connection
from backend.core.jobs.resume import (
    JobCheckpoint,
    active_checkpoint_context,
    has_persisted_worker_spec,
    load_job_checkpoint_summary,
)

logger = logging.getLogger("imnid.jobs")

class JobContext:
    def __init__(
        self,
        job_id: str,
        module: str,
        action: str,
        *,
        checkpoint_id: Optional[str] = None,
        resumed_from_job_id: Optional[str] = None,
    ):
        self.job_id = job_id
        self.module = module
        self.action = action
        self.checkpoint_id = checkpoint_id or job_id
        self.resumed_from_job_id = resumed_from_job_id
        self.checkpoint = JobCheckpoint(
            self.checkpoint_id,
            module=module,
            action=action,
            job_id=job_id,
            resumed=bool(resumed_from_job_id),
        )
        self.cancel_event = threading.Event()
        self.log_queue: queue.Queue = queue.Queue(maxsize=1000)
        self._log_history: deque = deque(maxlen=2000)
        self._subscribers: Set[queue.Queue] = set()
        self.log_file_path = settings.logs_dir / f"{job_id}.log"
        self._lock = threading.Lock()

        # In-memory tracking
        self.status = "pending"
        self.progress = 0
        self.total = 0
        self.success_count = 0
        self.fail_count = 0
        self.message = "Initialized"
        self.errors: List[str] = []
        self.result_file: Optional[str] = None
        self.artifacts: Dict[str, Any] = {}
        self.meta: Dict[str, Any] = {}
        self.job = self
        self.created_at = datetime.now(timezone.utc).isoformat()
        self.started_at: Optional[str] = None
        self.completed_at: Optional[str] = None
        self._last_persist_ts: float = 0.0
        self._last_logged_msg: str = ""
        self._last_logged_pct: int = -100

    def is_cancelled(self) -> bool:
        return self.is_canceled()

    def subscribe_logs(self) -> tuple[List[Dict[str, Any]], queue.Queue]:
        """Register an independent SSE subscriber queue and return a snapshot of existing logs."""
        sub_q: queue.Queue = queue.Queue(maxsize=1000)
        with self._lock:
            history = list(self._log_history)
            self._subscribers.add(sub_q)
        return history, sub_q

    def unsubscribe_logs(self, sub_q: queue.Queue) -> None:
        with self._lock:
            self._subscribers.discard(sub_q)

    def log(self, text: str, level: str = "INFO"):
        timestamp = datetime.now(timezone.utc).strftime("%H:%M:%S")
        log_line = f"[{timestamp}] [{level}] {text}"
        item = {"timestamp": timestamp, "level": level, "text": text}
        with self._lock:
            self._log_history.append(item)
            subscribers = list(self._subscribers)
        for sub_q in subscribers:
            try:
                sub_q.put_nowait(item)
            except queue.Full:
                pass
        try:
            self.log_queue.put_nowait(item)
        except queue.Full:
            pass
        try:
            with open(self.log_file_path, "a", encoding="utf-8") as f:
                f.write(log_line + "\n")
        except Exception:
            pass

    def update_progress(self, progress: Optional[int] = None, total: Optional[int] = None, message: Optional[str] = None,
                        success_count: Optional[int] = None, fail_count: Optional[int] = None,
                        log_update: bool = True, force_persist: bool = False, **kwargs):
        now = time.monotonic()
        should_log = False
        should_persist = force_persist
        with self._lock:
            prev_pct = self.progress
            prev_msg = self.message
            if progress is not None:
                self.progress = max(0, min(100, int(round(progress))))
            if total is not None:
                self.total = total
            if message is not None:
                self.message = message
            if success_count is not None:
                self.success_count = success_count
            if fail_count is not None:
                self.fail_count = fail_count
            for k, v in kwargs.items():
                self.artifacts[k] = v

            if log_update and (
                self.message != prev_msg
                or self.progress in (0, 100)
                or abs(self.progress - self._last_logged_pct) >= 10
            ):
                if self.message != self._last_logged_msg or self.progress != self._last_logged_pct:
                    should_log = True
                    self._last_logged_msg = self.message
                    self._last_logged_pct = self.progress

            if (
                should_persist
                or self.progress in (0, 100)
                or prev_pct != self.progress and (now - self._last_persist_ts) >= 0.4
                or (now - self._last_persist_ts) >= 1.0
            ):
                should_persist = True
                self._last_persist_ts = now

        if should_log:
            self.log(f"Progress {self.progress}% - {self.message}")
        if should_persist:
            self._persist()

    def set_step_progress(
        self,
        done: int,
        total: int,
        start_pct: int = 0,
        end_pct: int = 100,
        message: Optional[str] = None,
        success_count: Optional[int] = None,
        fail_count: Optional[int] = None,
        log_update: bool = False,
    ):
        """Map item-level progress (done / total) smoothly onto [start_pct, end_pct]."""
        if total and total > 0:
            ratio = max(0.0, min(1.0, float(done) / float(total)))
            pct = int(round(start_pct + ratio * (end_pct - start_pct)))
        else:
            pct = int(start_pct)
        if end_pct < 100:
            pct = min(pct, end_pct)
        self.update_progress(
            progress=pct,
            total=total if total and total > 0 else None,
            message=message,
            success_count=success_count,
            fail_count=fail_count,
            log_update=log_update,
        )

    def add_error(self, error: str):
        with self._lock:
            self.errors.append(error)
            self.fail_count += 1
        self.log(error, level="ERROR")
        self._persist()

    def set_result_file(self, file_path: str):
        with self._lock:
            self.result_file = str(file_path) if file_path is not None else None
        self._persist()

    def is_canceled(self) -> bool:
        return self.cancel_event.is_set()

    def cancel(self):
        self.cancel_event.set()
        with self._lock:
            self.status = "canceled"
            self.message = "Job canceled by operator"
            self.completed_at = datetime.now(timezone.utc).isoformat()
        self.log("Job cancellation requested by user", level="WARN")
        self._persist()

    def _persist(self):
        try:
            conn = get_db_connection()
            conn.execute(
                """
                INSERT INTO jobs (id, module, action, status, progress, total, success_count, fail_count,
                                 message, errors, result_file, created_at, started_at, completed_at,
                                 checkpoint_id, resumed_from_job_id)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    status = excluded.status,
                    progress = excluded.progress,
                    total = excluded.total,
                    success_count = excluded.success_count,
                    fail_count = excluded.fail_count,
                    message = excluded.message,
                    errors = excluded.errors,
                    result_file = excluded.result_file,
                    started_at = excluded.started_at,
                    completed_at = excluded.completed_at,
                    checkpoint_id = excluded.checkpoint_id,
                    resumed_from_job_id = excluded.resumed_from_job_id
                """,
                (
                    self.job_id, self.module, self.action, self.status, self.progress, self.total,
                    self.success_count, self.fail_count, self.message, json.dumps(self.errors),
                    self.result_file, self.created_at, self.started_at, self.completed_at,
                    self.checkpoint_id or self.job_id, self.resumed_from_job_id or "",
                )
            )
            conn.commit()
            conn.close()
        except Exception as e:
            logger.error(f"Failed to persist job {self.job_id}: {e}")

    def to_dict(self) -> Dict[str, Any]:
        with self._lock:
            status = self.status
            is_terminal_fail = status in ("failed", "canceled")
            ckpt_sum = self.checkpoint.summary() if self.checkpoint else None
            return {
                "id": self.job_id,
                "module": self.module,
                "action": self.action,
                "status": status,
                "progress": self.progress,
                "total": self.total,
                "success_count": self.success_count,
                "fail_count": self.fail_count,
                "message": self.message,
                "errors": list(self.errors),
                "result_file": self.result_file,
                "artifacts": dict(self.artifacts),
                "meta": dict(self.meta),
                "result": dict(self.artifacts),
                "created_at": self.created_at,
                "started_at": self.started_at,
                "completed_at": self.completed_at,
                "can_resume": bool(is_terminal_fail and self.meta.get("_resumable", True)),
                "checkpoint_id": self.checkpoint_id,
                "resumed_from_job_id": self.resumed_from_job_id,
                "checkpoint_summary": ckpt_sum,
            }


class JobEngine:
    def __init__(self):
        self.jobs: Dict[str, JobContext] = {}
        self._replay_registry: Dict[str, Dict[str, Any]] = {}
        self._lock = threading.Lock()
        self._cleanup_stale_jobs_on_startup()

    def _cleanup_stale_jobs_on_startup(self):
        try:
            from backend.core.database import init_db
            init_db()
            conn = get_db_connection()
            now = datetime.now(timezone.utc).isoformat()
            cursor = conn.cursor()
            cursor.execute(
                """
                UPDATE jobs
                SET status = 'failed',
                    message = 'Interrupted: service restarted',
                    completed_at = ?
                WHERE status IN ('running', 'pending')
                """,
                (now,),
            )
            affected = cursor.rowcount
            conn.commit()
            conn.close()
            if affected > 0:
                logger.info(f"Marked {affected} interrupted stale job(s) as failed on startup.")
        except Exception as e:
            logger.warning(f"Could not perform startup cleanup of stale jobs: {e}")


    _NON_RESUMABLE_MODULES = frozenset({"server_management"})
    _NON_RESUMABLE_ACTIONS = frozenset(
        {
            "openmrs3_db_backup",
            "bahmni_db_backup",
            "openmrs3_db_restore",
            "bahmni_db_restore",
        }
    )

    @classmethod
    def _is_non_resumable_job(
        cls,
        module: Optional[str] = None,
        action: Optional[str] = None,
    ) -> bool:
        mod = str(module or "").strip().lower()
        act = str(action or "").strip().lower()
        return mod in cls._NON_RESUMABLE_MODULES or act in cls._NON_RESUMABLE_ACTIONS

    def submit_job(self, *args, **kwargs):
        job_type = kwargs.pop("job_type", None) or kwargs.pop("action", None) or (args[0] if len(args) > 0 else "general")
        description = kwargs.pop("description", None) or kwargs.pop("title", None) or (args[1] if len(args) > 1 else job_type)
        worker_fn = kwargs.pop("worker_fn", None) or kwargs.pop("worker_func", None) or (args[2] if len(args) > 2 else None)
        module = kwargs.pop("module", "data_management")
        worker_args = kwargs.pop("worker_args", None)
        explicit_resumable = kwargs.pop("resumable", None)
        _ = kwargs.pop("user_id", None)

        call_kwargs = worker_args if isinstance(worker_args, dict) else kwargs
        is_resumable = (
            bool(explicit_resumable)
            if explicit_resumable is not None
            else (not self._is_non_resumable_job(module, job_type))
        )
        engine_ref = self

        class _JobRef(str):
            @property
            def job_id(self) -> str:
                return str(self)

            @property
            def id(self) -> str:
                return str(self)

            @property
            def status(self) -> str:
                jid_str = str(self)
                with engine_ref._lock:
                    ctx_obj = engine_ref.jobs.get(jid_str)
                    if ctx_obj is not None:
                        return str(ctx_obj.status)
                info = engine_ref.get_job(jid_str)
                return str((info or {}).get("status") or "pending")

        def target(ctx: JobContext):
            if not is_resumable:
                ctx.meta["_resumable"] = False
            if worker_fn:
                return worker_fn(ctx, **call_kwargs)

        worker_spec = None
        if is_resumable and worker_fn and getattr(worker_fn, "__module__", "").startswith("backend.modules."):
            worker_spec = {
                "module_path": worker_fn.__module__,
                "func_name": worker_fn.__name__,
                "kwargs": dict(call_kwargs),
            }

        jid = self.start_job(
            module=module,
            action=job_type,
            target=target,
            worker_spec=worker_spec,
        )
        if not is_resumable:
            with self._lock:
                ctx_obj = self.jobs.get(jid)
                if ctx_obj is not None:
                    ctx_obj.meta["_resumable"] = False
                self._replay_registry.pop(jid, None)
        return _JobRef(jid)

    def start_job(
        self,
        module: str,
        action: str,
        target: Callable[[JobContext], None],
        *,
        checkpoint_id: Optional[str] = None,
        resumed_from_job_id: Optional[str] = None,
        worker_spec: Optional[Dict[str, Any]] = None,
    ) -> str:
        job_id = str(uuid.uuid4())[:8]
        resolved_ckpt_id = checkpoint_id or job_id
        ctx = JobContext(
            job_id=job_id,
            module=module,
            action=action,
            checkpoint_id=resolved_ckpt_id,
            resumed_from_job_id=resumed_from_job_id,
        )
        ctx.meta["_resumable"] = True
        if resumed_from_job_id:
            ctx.meta["resumed_from_job_id"] = resumed_from_job_id

        with self._lock:
            self.jobs[job_id] = ctx
            self._replay_registry[job_id] = {
                "module": module,
                "action": action,
                "target": target,
                "checkpoint_id": resolved_ckpt_id,
                "worker_spec": worker_spec,
            }

        if worker_spec:
            try:
                ctx.checkpoint.save_worker_spec(
                    module_path=worker_spec["module_path"],
                    func_name=worker_spec["func_name"],
                    job_module=module,
                    job_action=action,
                    kwargs=worker_spec.get("kwargs") or {},
                )
            except Exception as exc:
                logger.debug(f"Could not persist worker spec for {job_id}: {exc}")

        ctx._persist()

        def runner():
            ctx.started_at = datetime.now(timezone.utc).isoformat()
            ctx.status = "running"
            if resumed_from_job_id:
                ckpt_sum = ctx.checkpoint.summary() or {}
                done_n = ckpt_sum.get("items_done", 0)
                ctx.log(
                    f"Resumed job {job_id} from previous job {resumed_from_job_id} "
                    f"(checkpoint {resolved_ckpt_id}, items_done={done_n})"
                )
            else:
                ctx.log(f"Started job {job_id} ({module}: {action})")
            ctx._persist()
            with active_checkpoint_context(ctx.checkpoint):
                try:
                    ret = target(ctx)
                    if isinstance(ret, dict):
                        for k, v in ret.items():
                            if k not in ctx.artifacts and v is not None:
                                ctx.artifacts[k] = v
                    if "counters" in ctx.meta and "counters" not in ctx.artifacts:
                        ctx.artifacts["counters"] = ctx.meta["counters"]
                    elif "counters" in ctx.artifacts and "counters" not in ctx.meta:
                        ctx.meta["counters"] = ctx.artifacts["counters"]

                    if ctx.is_canceled():
                        with ctx._lock:
                            ctx.status = "canceled"
                            if not ctx.message or ctx.message == "Processing..." or "completed" in ctx.message.lower():
                                ctx.message = "Job canceled by operator"
                    elif ctx.status != "failed":
                        ctx.log("Job finished successfully.")
                        if not ctx.meta.get("_preserve_checkpoint"):
                            ctx.checkpoint.clear()
                        with ctx._lock:
                            ctx.status = "completed"
                            ctx.progress = 100
                            if not ctx.message or ctx.message == "Processing...":
                                ctx.message = "Job finished successfully"
                            if not ctx.result_file and "output_file" in ctx.artifacts:
                                ctx.result_file = str(ctx.artifacts["output_file"])
                except Exception as ex:
                    canceled = ctx.is_canceled() or type(ex).__name__ == "PipelineCancelledError"
                    if canceled:
                        ctx.log(f"Execution stopped cleanly after cancellation: {ex}", level="WARN")
                    else:
                        ctx.add_error(f"Unhandled exception: {str(ex)}")
                        ctx.log(f"Execution aborted: {ex}", level="ERROR")
                    if ctx.meta.get("_resumable", True):
                        try:
                            cur_st = ctx.checkpoint.get_state()
                            ctx.checkpoint.save_state(
                                stage=cur_st.get("stage") or "interrupted",
                                items_done=max(
                                    int(cur_st.get("items_done") or 0),
                                    int(ctx.success_count or 0),
                                ),
                                total=max(
                                    int(cur_st.get("total") or 0),
                                    int(ctx.total or 0),
                                ),
                            )
                        except Exception:
                            pass
                    with ctx._lock:
                        ctx.status = "canceled" if canceled else "failed"
                        ctx.message = "Job canceled by operator" if canceled else f"Execution error: {str(ex)}"
                finally:
                    with ctx._lock:
                        if not ctx.completed_at:
                            ctx.completed_at = datetime.now(timezone.utc).isoformat()
                        final_status = ctx.status
                    if final_status in ("failed", "canceled") and ctx.meta.get("_resumable", True):
                        try:
                            cur_st = ctx.checkpoint.get_state()
                            ctx.checkpoint.save_state(
                                stage=cur_st.get("stage") or "interrupted",
                                items_done=max(
                                    int(cur_st.get("items_done") or 0),
                                    int(ctx.success_count or 0),
                                ),
                                total=max(
                                    int(cur_st.get("total") or 0),
                                    int(ctx.total or 0),
                                ),
                            )
                        except Exception:
                            pass
                    ctx._persist()

        thread = threading.Thread(target=runner, name=f"job-{job_id}", daemon=True)
        thread.start()
        return job_id

    def can_resume_job(
        self,
        job_id: str,
        status: Optional[str] = None,
        checkpoint_id: Optional[str] = None,
        module: Optional[str] = None,
        action: Optional[str] = None,
    ) -> bool:
        if status and status not in ("failed", "canceled"):
            return False
        if self._is_non_resumable_job(module, action):
            return False
        with self._lock:
            live_ctx = self.jobs.get(job_id)
            if live_ctx is not None:
                if live_ctx.meta.get("_resumable") is False or self._is_non_resumable_job(
                    live_ctx.module, live_ctx.action
                ):
                    return False
            if job_id in self._replay_registry:
                return True
        if module is None and action is None:
            try:
                conn = get_db_connection()
                row = conn.execute("SELECT module, action FROM jobs WHERE id = ?", (job_id,)).fetchone()
                conn.close()
                if row and self._is_non_resumable_job(row["module"], row["action"]):
                    return False
            except Exception:
                pass
        resolved_ckpt = (checkpoint_id or "").strip() or job_id
        return has_persisted_worker_spec(resolved_ckpt) or (
            resolved_ckpt != job_id and has_persisted_worker_spec(job_id)
        )

    def resume_job(self, job_id: str) -> Dict[str, Any]:
        """
        Resume a failed or canceled job from its saved checkpoint cursor without
        repeating already-completed items/pages/batches.
        """
        old_info = self.get_job(job_id)
        if not old_info:
            raise KeyError(f"Job '{job_id}' not found.")
        if old_info.get("status") not in ("failed", "canceled"):
            raise ValueError(f"Job '{job_id}' has status '{old_info.get('status')}' and cannot be resumed.")

        with self._lock:
            reg = self._replay_registry.get(job_id)

        if reg:
            ckpt_id = reg["checkpoint_id"]
            ckpt_summary = load_job_checkpoint_summary(ckpt_id)
            new_job_id = self.start_job(
                module=reg["module"],
                action=reg["action"],
                target=reg["target"],
                checkpoint_id=ckpt_id,
                resumed_from_job_id=job_id,
                worker_spec=reg.get("worker_spec"),
            )
            return {
                "job_id": new_job_id,
                "resumed_from": job_id,
                "checkpoint_id": ckpt_id,
                "checkpoint_summary": ckpt_summary,
                "module": reg["module"],
                "action": reg["action"],
            }

        # Fallback after backend restart: reconstruct worker from encrypted worker_spec
        ckpt_id = str(old_info.get("checkpoint_id") or job_id)
        ckpt = JobCheckpoint(ckpt_id)
        spec = ckpt.load_worker_spec()
        if not spec:
            raise ValueError(
                f"Job '{job_id}' has no persisted replay descriptor (server restarted after an in-memory-only job). "
                f"Re-trigger the operation from its tool page."
            )

        mod_path = str(spec.get("module_path") or "")
        func_name = str(spec.get("func_name") or "")
        if not mod_path.startswith("backend.modules.") or not func_name.startswith("run_"):
            raise ValueError(f"Refusing to dynamically resume untrusted worker '{mod_path}.{func_name}'.")

        mod = importlib.import_module(mod_path)
        worker_fn = getattr(mod, func_name)
        kwargs = dict(spec.get("kwargs") or {})

        def _replayed_target(ctx: JobContext):
            return worker_fn(ctx, **kwargs)

        ckpt_summary = ckpt.summary()
        new_job_id = self.start_job(
            module=str(spec.get("job_module") or old_info.get("module") or "general"),
            action=str(spec.get("job_action") or old_info.get("action") or "resume"),
            target=_replayed_target,
            checkpoint_id=ckpt_id,
            resumed_from_job_id=job_id,
            worker_spec={
                "module_path": mod_path,
                "func_name": func_name,
                "kwargs": kwargs,
            },
        )
        return {
            "job_id": new_job_id,
            "resumed_from": job_id,
            "checkpoint_id": ckpt_id,
            "checkpoint_summary": ckpt_summary,
            "module": str(spec.get("job_module") or old_info.get("module") or "general"),
            "action": str(spec.get("job_action") or old_info.get("action") or "resume"),
        }

    def get_job(self, job_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            if job_id in self.jobs:
                return self.jobs[job_id].to_dict()

        conn = get_db_connection()
        row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        conn.close()
        if row:
            d = dict(row)
            d["errors"] = json.loads(d.get("errors") or "[]")
            ckpt_id = str(d.get("checkpoint_id") or "").strip() or job_id
            resumed_from = str(d.get("resumed_from_job_id") or "").strip() or None
            d["checkpoint_id"] = ckpt_id
            d["resumed_from_job_id"] = resumed_from
            d["can_resume"] = self.can_resume_job(job_id, status=d.get("status"), checkpoint_id=ckpt_id)
            d["checkpoint_summary"] = load_job_checkpoint_summary(ckpt_id) if d["can_resume"] else None
            return d
        return None

    def list_jobs(self, limit: int = 50, module: Optional[str] = None) -> List[Dict[str, Any]]:
        conn = get_db_connection()
        query = "SELECT * FROM jobs"
        params = []
        if module:
            query += " WHERE module = ?"
            params.append(module)
        query += " ORDER BY created_at DESC LIMIT ?"
        params.append(limit)
        rows = conn.execute(query, params).fetchall()
        conn.close()

        result = []
        for r in rows:
            d = dict(r)
            d["errors"] = json.loads(d.get("errors") or "[]")
            jid = str(d.get("id") or "")
            db_ckpt = str(d.get("checkpoint_id") or "").strip()
            db_resumed = str(d.get("resumed_from_job_id") or "").strip() or None
            with self._lock:
                live_ctx = self.jobs.get(jid)
                ckpt_id = live_ctx.checkpoint_id if live_ctx else (db_ckpt or jid)
                resumed_from = live_ctx.resumed_from_job_id if live_ctx else db_resumed
            d["checkpoint_id"] = ckpt_id
            d["resumed_from_job_id"] = resumed_from
            d["can_resume"] = self.can_resume_job(
                jid,
                status=d.get("status"),
                checkpoint_id=ckpt_id,
                module=d.get("module"),
                action=d.get("action"),
            )
            d["checkpoint_summary"] = load_job_checkpoint_summary(ckpt_id) if d["can_resume"] else None
            result.append(d)
        return result

    def cancel_job(self, job_id: str) -> bool:
        with self._lock:
            if job_id in self.jobs:
                self.jobs[job_id].cancel()
                return True
        conn = get_db_connection()
        conn.execute("UPDATE jobs SET status = 'canceled', message = 'Canceled' WHERE id = ?", (job_id,))
        conn.commit()
        conn.close()
        return False

    def stream_job_events(self, job_id: str) -> Generator[str, None, None]:
        with self._lock:
            ctx = self.jobs.get(job_id)

        if not ctx:
            data = self.get_job(job_id)
            if data:
                yield f"event: status\ndata: {json.dumps(data)}\n\n"
                yield f"data: {json.dumps({'type': 'state', 'data': data})}\n\n"
            return

        history, sub_q = ctx.subscribe_logs()
        try:
            for log_item in history:
                line = log_item.get("text", "") if isinstance(log_item, dict) else str(log_item)
                yield f"event: log\ndata: {json.dumps({'line': line, 'item': log_item})}\n\n"
                yield f"data: {json.dumps({'type': 'log', 'data': log_item})}\n\n"

            last_snapshot = None
            while True:
                while True:
                    try:
                        log_item = sub_q.get_nowait()
                        line = log_item.get("text", "") if isinstance(log_item, dict) else str(log_item)
                        yield f"event: log\ndata: {json.dumps({'line': line, 'item': log_item})}\n\n"
                        yield f"data: {json.dumps({'type': 'log', 'data': log_item})}\n\n"
                    except queue.Empty:
                        break

                with ctx._lock:
                    current_snapshot = (
                        ctx.progress,
                        ctx.status,
                        ctx.message,
                        ctx.success_count,
                        ctx.fail_count,
                        ctx.total,
                    )
                if current_snapshot != last_snapshot:
                    last_snapshot = current_snapshot
                    state_data = ctx.to_dict()
                    yield f"event: progress\ndata: {json.dumps({'progress': state_data['progress'], 'total': state_data['total'], 'message': state_data['message'], 'success_count': state_data['success_count'], 'fail_count': state_data['fail_count']})}\n\n"
                    yield f"event: status\ndata: {json.dumps(state_data)}\n\n"
                    yield f"data: {json.dumps({'type': 'state', 'data': state_data})}\n\n"

                if ctx.status in ("completed", "failed", "canceled"):
                    while True:
                        try:
                            log_item = sub_q.get_nowait()
                            line = log_item.get("text", "") if isinstance(log_item, dict) else str(log_item)
                            yield f"event: log\ndata: {json.dumps({'line': line, 'item': log_item})}\n\n"
                            yield f"data: {json.dumps({'type': 'log', 'data': log_item})}\n\n"
                        except queue.Empty:
                            break
                    state_data = ctx.to_dict()
                    yield f"event: status\ndata: {json.dumps(state_data)}\n\n"
                    yield f"data: {json.dumps({'type': 'state', 'data': state_data})}\n\n"
                    break

                time.sleep(0.15)
        finally:
            ctx.unsubscribe_logs(sub_q)

job_engine = JobEngine()

