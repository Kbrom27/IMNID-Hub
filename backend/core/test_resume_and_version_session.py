"""Regression tests for CM-13 / chained / SmartCare / CM-02 resumption and version-bound JWT sessions."""

from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Any, Dict, List
from unittest.mock import MagicMock

import jwt
from fastapi.testclient import TestClient

from backend.app import app
from backend.core.config import settings
from backend.core.database import init_db
from backend.core.jobs.engine import JobContext, JobEngine
from backend.core.security import create_access_token, decode_access_token_with_reason
from backend.core.version import get_app_version, record_installed_version_in_db, reset_version_cache


def _wait_for_terminal(engine: JobEngine, job_id: str, timeout: float = 8.0) -> Dict[str, Any]:
    deadline = time.time() + timeout
    while time.time() < deadline:
        j = engine.get_job(job_id)
        if j and j["status"] in ("completed", "failed", "canceled"):
            return j
        time.sleep(0.05)
    return engine.get_job(job_id) or {}


def test_cm13_resume_reports_cumulative_progress_and_recovers_mid_post_concept(tmp_path: Path):
    """Verify CM-13 resume:
    1) Reports cumulative progress (`already + created / total`, never resetting back to `1 / total`)
    2) Recovers a concept whose POST succeeded before a crash (before state.add flushed) without renaming it.
    """
    from backend.modules.concepts import bahmni_concept_importer as bci

    rows = []
    for idx in range(1, 31):
        rows.append(
            bci.Row(
                kind="concept",
                folder="TestForm",
                file="concepts.csv",
                rownum=idx,
                order=idx,
                uuid=f"11111111-1111-4111-8111-{idx:012d}",
                name=f"Resume Test Concept {idx}",
                cls="Misc",
                dtype="Text",
            )
        )
    export = bci.ServerExport()
    live = bci.LiveReads(None, 0)
    plan = bci.Plan(rows, export, live, False, set())
    order = plan.execution_order()
    assert len(order) == 30

    state_file = tmp_path / "cm13_state.jsonl"
    state = bci.State(str(state_file))
    # Simulate Run 1 already persisted items 1..24 in state file, AND item #25 was committed
    # on OpenMRS right before a crash BEFORE state.add() ran!
    for rec in order[:24]:
        state.add(
            {
                "record": rec.rid,
                "kind": rec.kind,
                "orig_uuid": rec.row.uuid,
                "orig_name": rec.row.name,
                "final_uuid": rec.final_uuid,
                "final_name": rec.final_name,
                "datatype": rec.dtype,
                "action": rec.action,
            }
        )
    item25 = order[24]
    server_concepts = {rec.final_uuid: rec.final_name for rec in order[:25]}
    posted_uuids: List[str] = []

    class FakeApi:
        def post(self, path: str, payload: Dict[str, Any]):
            uid = payload["uuid"]
            posted_uuids.append(uid)
            if uid in server_concepts:
                return bci.Resp(400, None, "Duplicate concept name already exists")
            server_concepts[uid] = payload["names"][0]["name"]
            return bci.Resp(201, {"uuid": uid})

        def get(self, path: str):
            for uid, nm in server_concepts.items():
                if uid in path:
                    return bci.Resp(200, {"uuid": uid, "name": {"name": nm}})
            return bci.Resp(404, None, "Not found")

    logs: List[str] = []
    prev_hook = bci.SAY_HOOK
    bci.SAY_HOOK = logs.append
    try:
        maps = {"datatypes": {"text": "dt-text"}, "classes": {"misc": "cls-misc"}}
        res = bci.execute_api(plan, FakeApi(), state, maps, batch_size=100, batch_pause_s=0.0, sleep=lambda _s: None)
    finally:
        bci.SAY_HOOK = prev_hook

    # Items 1..24 were skipped via state; item #25 recovered via GET-by-planned-UUID without replanning; items 26..30 created
    assert res.replan_name is None
    assert res.already == 25
    assert res.created == 5
    assert len(res.failed) == 0
    assert len(posted_uuids) == 6  # #25 (400 -> recovered) + #26..#30 (201)
    assert item25.final_name in {e["final_name"] for e in state.by_name.values()}

    # Verify cumulative progress logs (never `created 5 / 30`, always `created 30 / 30 (25 resumed + 5 new)`)
    assert any("created 24 / 30 (24 resumed + 0 new)" in ln for ln in logs), logs
    assert any("created 30 / 30 (25 resumed + 5 new)" in ln for ln in logs), logs


def test_chained_resume_persists_checkpoint_id_across_backend_restart(tmp_path: Path):
    """Job A fails -> resumed as Job B -> Job B fails -> fresh JobEngine (restart) -> Resume Job B uses Job A's checkpoint."""
    init_db()
    engine1 = JobEngine()

    def failing_worker(ctx: JobContext):
        st = ctx.checkpoint.get_state()
        runs = int(st.get("items_done") or 0) + 1
        ctx.checkpoint.save_state(stage="chained_test", items_done=runs, total=3)
        if runs < 3:
            raise RuntimeError(f"Simulated failure on attempt {runs}")
        ctx.artifacts["final_runs"] = runs

    # Simulate a persistent worker_spec pointing to an allowed backend.modules.* function for restart replay check
    job_a = engine1.start_job(
        module="concepts",
        action="test_chained",
        target=failing_worker,
        worker_spec={
            "module_path": "backend.modules.concepts.service",
            "func_name": "run_bahmni_convert_worker",
            "kwargs": {"concepts_csv": "dummy.csv"},
        },
    )
    st_a = _wait_for_terminal(engine1, job_a)
    assert st_a["status"] == "failed"
    assert st_a["checkpoint_id"] == job_a

    # Resume Job A -> creates Job B sharing checkpoint_id == job_a
    res_b = engine1.resume_job(job_a)
    job_b = res_b["job_id"]
    st_b = _wait_for_terminal(engine1, job_b)
    assert st_b["status"] == "failed"
    assert st_b["checkpoint_id"] == job_a
    assert st_b["resumed_from_job_id"] == job_a

    # Simulate backend restart: fresh JobEngine with empty in-memory self.jobs & self._replay_registry
    engine2 = JobEngine()
    reloaded_b = engine2.get_job(job_b)
    assert reloaded_b is not None
    assert reloaded_b["checkpoint_id"] == job_a
    assert reloaded_b["resumed_from_job_id"] == job_a
    assert reloaded_b["can_resume"] is True
    assert reloaded_b["checkpoint_summary"]["items_done"] == 2

    listed = [j for j in engine2.list_jobs(limit=50) if j["id"] == job_b]
    assert len(listed) == 1
    assert listed[0]["checkpoint_id"] == job_a
    assert listed[0]["can_resume"] is True


def test_version_update_invalidates_older_jwt_sessions_and_updates_health(monkeypatch):
    """Updating IMNID Hub to a new version must immediately invalidate all JWTs from previous versions."""
    init_db()
    client = TestClient(app)

    # 1. Mint token under v2.4.4
    monkeypatch.setenv("IMNID_APP_VERSION", "v2.4.4")
    monkeypatch.setenv("IMNID_BUILD_ID", "v2.4.4-aaaa1111")
    reset_version_cache()
    info_old = record_installed_version_in_db()
    assert info_old["current_version"] == "v2.4.4"

    token_old = create_access_token({"id": 1, "username": "admin", "role": "admin"})
    r_ok = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token_old}"})
    assert r_ok.status_code == 200
    assert r_ok.json()["app_version"] == "v2.4.4"
    assert r_ok.json()["build_id"] == "v2.4.4-aaaa1111"

    # Also craft a legacy token with NO app_ver claim (issued by pre-v2.4.5 releases)
    legacy_token = jwt.encode(
        {"id": 1, "username": "admin", "role": "admin", "exp": int(time.time()) + 3600},
        settings.JWT_SECRET,
        algorithm=settings.JWT_ALGORITHM,
    )
    assert decode_access_token_with_reason(legacy_token) == (None, "version_mismatch")
    r_legacy = client.get("/api/auth/me", headers={"Authorization": f"Bearer {legacy_token}"})
    assert r_legacy.status_code == 401
    assert "updated" in r_legacy.json()["detail"].lower()

    # 2. Simulate upgrading IMNID Hub to v2.4.5
    monkeypatch.setenv("IMNID_APP_VERSION", "v2.4.5")
    monkeypatch.setenv("IMNID_BUILD_ID", "v2.4.5-bbbb2222")
    reset_version_cache()
    info_new = record_installed_version_in_db()
    assert info_new["upgraded"] is True
    assert info_new["previous_version"] == "v2.4.4"
    assert info_new["current_version"] == "v2.4.5"

    # Old v2.4.4 token MUST now be rejected with HTTP 401 + clear update message!
    r_rejected = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token_old}"})
    assert r_rejected.status_code == 401
    assert "v2.4.5" in r_rejected.json()["detail"]

    # Health endpoint reports real installed version + build_id
    r_health = client.get("/api/health")
    assert r_health.status_code == 200
    assert r_health.json()["version"] == "v2.4.5"
    assert r_health.json()["build_id"] == "v2.4.5-bbbb2222"

    # Freshly signed v2.4.5 token works cleanly
    token_new = create_access_token({"id": 1, "username": "admin", "role": "admin"})
    r_new = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token_new}"})
    assert r_new.status_code == 200
    assert r_new.json()["app_version"] == "v2.4.5"

    # Restore clean cache
    monkeypatch.delenv("IMNID_APP_VERSION", raising=False)
    monkeypatch.delenv("IMNID_BUILD_ID", raising=False)
    reset_version_cache()
    assert get_app_version()
