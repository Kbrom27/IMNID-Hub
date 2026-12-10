"""Unit and API tests for the isolated DHIS2 Direct Sync cron scheduler."""
from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from backend.core.database import init_db
from backend.core.security import create_access_token
from backend.modules.data_management import scheduler as S
from backend.modules.interop.scheduler import list_schedules as list_interop_schedules


def test_dhis2_sync_schedule_crud_validation_and_isolation():
    init_db()
    with pytest.raises(ValueError):
        S.create_dhis2_schedule(name="", program_ids=["pLk3Ht2XMKl"], cron_expr="0 2 * * *")
    with pytest.raises(ValueError):
        S.create_dhis2_schedule(name="Bad Cron", program_ids=["pLk3Ht2XMKl"], cron_expr="not a cron")
    with pytest.raises(ValueError):
        S.create_dhis2_schedule(name="No Programs", program_ids=[], cron_expr="0 2 * * *")

    created = S.create_dhis2_schedule(
        name="Nightly Push",
        direction="offline_to_online",
        program_ids=["pLk3Ht2XMKl", "aLoraiFNkng"],
        org_unit_id="ou123",
        org_unit_name="Adama Hospital",
        cron_expr="0 2 * * *",
        date_window_mode="lookback",
        lookback_days=7,
        dry_run=False,
        enabled=True,
        created_by="admin",
    )
    sid = created["id"]
    try:
        assert created["direction"] == "offline_to_online"
        assert created["program_ids"] == ["pLk3Ht2XMKl", "aLoraiFNkng"]
        assert created["org_unit_id"] == "ou123"
        assert created["org_unit_name"] == "Adama Hospital"
        assert created["date_window_mode"] == "lookback"
        assert created["lookback_days"] == 7
        assert created["enabled"] is True

        # Must remain completely isolated from Interop (Bahmni/O3) schedules table
        assert all(row["id"] != sid for row in list_interop_schedules())

        listed = S.list_dhis2_schedules()
        assert any(row["id"] == sid for row in listed)

        updated = S.update_dhis2_schedule(
            sid,
            {
                "direction": "online_to_offline",
                "date_window_mode": "all",
                "enabled": False,
                "dry_run": True,
            },
        )
        assert updated["direction"] == "online_to_offline"
        assert updated["date_window_mode"] == "all"
        assert updated["enabled"] is False
        assert updated["dry_run"] is True
    finally:
        assert S.delete_dhis2_schedule(sid) is True
        assert S.get_dhis2_schedule(sid) is None


def test_dhis2_sync_scheduler_tick_dispatch_and_overlap_guard():
    init_db()
    sched = S.create_dhis2_schedule(
        name="Cron DHIS2 Test",
        direction="offline_to_online",
        program_ids=["pLk3Ht2XMKl", "QYJKpoUeg9F"],
        org_unit_id="ALL",
        cron_expr="30 2 * * *",
        date_window_mode="lookback",
        lookback_days=5,
        dry_run=False,
        enabled=True,
    )
    sid = sched["id"]
    submitted_calls = []

    class _FakeJobRef:
        def __init__(self, jid: str):
            self.job_id = jid

    def _fake_submit_job(**kwargs):
        submitted_calls.append(kwargs)
        return _FakeJobRef("djob_001")

    try:
        runner = S.Dhis2SyncScheduler(poll_seconds=30)

        with patch.object(S.job_engine, "submit_job", side_effect=_fake_submit_job), \
             patch.object(S, "_resolve_instance_creds", side_effect=lambda k: {
                 "base_url": "http://offline:8080" if k == "dhis2_offline" else "https://online.dhis2.org",
                 "username": f"user_{k}",
                 "password": f"pw_{k}",
             }):
            # Non-matching minute dispatches nothing
            assert runner.tick(now=datetime(2026, 12, 10, 2, 15, tzinfo=timezone.utc)) == []

            # Matching minute dispatches exactly once
            res = runner.tick(now=datetime(2026, 12, 10, 2, 30, tzinfo=timezone.utc))
            assert len(res) == 1
            assert res[0]["job_id"] == "djob_001"
            assert len(submitted_calls) == 1

            call = submitted_calls[0]
            assert call["module"] == "data_management"
            assert call["job_type"] == "dhis2_sync_commit"
            assert call["source_url"] == "http://offline:8080"
            assert call["target_url"] == "https://online.dhis2.org"
            assert call["org_unit_id"] == "ALL"
            assert call["program_ids"] == ["pLk3Ht2XMKl", "QYJKpoUeg9F"]
            assert call["dry_run"] is False
            assert call["start_date"] != "" and call["end_date"] != ""

            # Same minute must not double-fire
            assert runner.tick(now=datetime(2026, 12, 10, 2, 30, tzinfo=timezone.utc)) == []

            # Next matching minute skips while prior job is still running
            with patch.object(S.job_engine, "get_job", return_value={"id": "djob_001", "status": "running"}):
                assert runner.tick(now=datetime(2026, 12, 11, 2, 30, tzinfo=timezone.utc)) == []
                assert len(submitted_calls) == 1
    finally:
        S.delete_dhis2_schedule(sid)


def test_dhis2_sync_schedule_trigger_all_time_pull_dry_run():
    init_db()
    sched = S.create_dhis2_schedule(
        name="Pull All Time DryRun",
        direction="online_to_offline",
        program_ids=["aLoraiFNkng"],
        org_unit_id="ou_az_01",
        org_unit_name="Addis Zemen PH",
        cron_expr="@daily",
        date_window_mode="all",
        dry_run=True,
        enabled=True,
    )
    sid = sched["id"]
    captured = {}

    class _FakeJobRef:
        job_id = "djob_pull_1"

    def _fake_submit(**kwargs):
        captured.update(kwargs)
        return _FakeJobRef()

    try:
        with patch.object(S.job_engine, "submit_job", side_effect=_fake_submit), \
             patch.object(S, "_resolve_instance_creds", side_effect=lambda k: {
                 "base_url": "http://offline:8080" if k == "dhis2_offline" else "https://online.dhis2.org",
                 "username": f"u_{k}",
                 "password": f"p_{k}",
             }):
            res = S.trigger_dhis2_schedule_now(sid, triggered_by="admin")
            assert res["job_id"] == "djob_pull_1"
            assert captured["job_type"] == "dhis2_sync_dry_run"
            assert captured["source_url"] == "https://online.dhis2.org"
            assert captured["target_url"] == "http://offline:8080"
            assert captured["start_date"] == ""
            assert captured["end_date"] == ""
            assert captured["org_unit_id"] == "ou_az_01"
            assert captured["dry_run"] is True
    finally:
        S.delete_dhis2_schedule(sid)


def test_dhis2_sync_scheduler_api_rbac_and_endpoints():
    from backend.app import app

    init_db()
    viewer_tok = create_access_token({"id": 99, "username": "viewer1", "role": "viewer"})
    operator_tok = create_access_token({"id": 100, "username": "ops1", "role": "operator"})

    client = TestClient(app)
    viewer_hdr = {"Authorization": f"Bearer {viewer_tok}"}
    op_hdr = {"Authorization": f"Bearer {operator_tok}"}

    # Viewer can list schedules, but cannot create/mutate/run/delete
    assert client.get("/api/data-management/dhis2-sync/schedules", headers=viewer_hdr).status_code == 200
    assert client.post(
        "/api/data-management/dhis2-sync/schedules",
        json={"name": "Blocked", "program_ids": ["pLk3Ht2XMKl"], "cron_expr": "0 2 * * *"},
        headers=viewer_hdr,
    ).status_code == 403

    r_create = client.post(
        "/api/data-management/dhis2-sync/schedules",
        json={
            "name": "API DHIS2 Sync",
            "direction": "offline_to_online",
            "program_ids": ["pLk3Ht2XMKl"],
            "org_unit_id": "ALL",
            "cron_expr": "0 */6 * * *",
            "date_window_mode": "lookback",
            "lookback_days": 3,
            "dry_run": True,
            "enabled": True,
        },
        headers=op_hdr,
    )
    assert r_create.status_code == 200
    sid = r_create.json()["schedule"]["id"]

    try:
        r_upd = client.put(
            f"/api/data-management/dhis2-sync/schedules/{sid}",
            json={"enabled": False, "lookback_days": 14},
            headers=op_hdr,
        )
        assert r_upd.status_code == 200
        assert r_upd.json()["schedule"]["enabled"] is False
        assert r_upd.json()["schedule"]["lookback_days"] == 14

        with patch("backend.modules.data_management.router.trigger_dhis2_schedule_now", return_value={"schedule_id": sid, "job_id": "api_job_1"}):
            r_run = client.post(f"/api/data-management/dhis2-sync/schedules/{sid}/run", headers=op_hdr)
            assert r_run.status_code == 200
            assert r_run.json()["job_id"] == "api_job_1"
    finally:
        r_del = client.delete(f"/api/data-management/dhis2-sync/schedules/{sid}", headers=op_hdr)
        assert r_del.status_code == 200
