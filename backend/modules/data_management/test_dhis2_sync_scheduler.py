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


def test_dm_scheduler_supports_ncf_to_nid_and_dhis2_to_redcap():
    from unittest.mock import MagicMock
    from backend.app import app
    from backend.core.database import get_db_connection
    from backend.modules.data_management import import_redcap

    init_db()
    op_tok = create_access_token({"id": 101, "username": "ops_dm", "role": "operator"})
    op_hdr = {"Authorization": f"Bearer {op_tok}"}
    client = TestClient(app)

    # 1. NCF -> NID schedule via API (program_ids not required; org_unit_id="ALL" converts to None on worker)
    r_ncf = client.post(
        "/api/data-management/dhis2-sync/schedules",
        json={
            "name": "Nightly NCF to NID Offline",
            "task_type": "ncf_to_nid",
            "source_system": "dhis2_offline",
            "org_unit_id": "ALL",
            "cron_expr": "30 3 * * *",
            "date_window_mode": "lookback",
            "lookback_days": 14,
            "verbose": True,
            "dry_run": False,
            "enabled": True,
        },
        headers=op_hdr,
    )
    assert r_ncf.status_code == 200
    ncf_sched = r_ncf.json()["schedule"]
    assert ncf_sched["task_type"] == "ncf_to_nid"
    assert ncf_sched["source_system"] == "dhis2_offline"
    assert ncf_sched["verbose"] is True

    # 2. DHIS2 Tracker -> REDCap schedule via API
    r_rc = client.post(
        "/api/data-management/dhis2-sync/schedules",
        json={
            "name": "Weekly Tracker to REDCap",
            "task_type": "dhis2_to_redcap",
            "source_system": "dhis2_online",
            "org_unit_id": "ALL",
            "cron_expr": "0 4 * * 1",
            "date_window_mode": "lookback",
            "lookback_days": 30,
            "template_path": "/data/uploads/redcap.csv",
            "dry_run": True,
            "enabled": True,
        },
        headers=op_hdr,
    )
    assert r_rc.status_code == 200
    rc_sched = r_rc.json()["schedule"]
    assert rc_sched["task_type"] == "dhis2_to_redcap"
    assert rc_sched["source_system"] == "dhis2_online"
    assert rc_sched["template_path"] == "/data/uploads/redcap.csv"

    captured_calls = []

    class _FakeRef:
        def __init__(self, jid):
            self.job_id = jid

    def _cap_submit(**kw):
        captured_calls.append(kw)
        return _FakeRef(f"job_{len(captured_calls)}")

    try:
        with patch.object(S.job_engine, "submit_job", side_effect=_cap_submit), \
             patch.object(S, "_resolve_instance_creds", side_effect=lambda k: {
                 "base_url": "http://offline:8080" if k == "dhis2_offline" else "https://online.dhis2.org",
                 "username": "u",
                 "password": "p",
             }), \
             patch.object(S, "_resolve_redcap_creds", return_value={
                 "base_url": "https://redcap.example.org/api/",
                 "token": "SECRET_RC_TOK",
             }):
            res_ncf = S.trigger_dhis2_schedule_now(ncf_sched["id"], triggered_by="tester")
            assert res_ncf["task_type"] == "ncf_to_nid"
            c1 = captured_calls[0]
            assert c1["job_type"] == "ncf_nid_sync_commit"
            assert c1["dhis2_url"] == "http://offline:8080"
            assert c1["org_unit_id"] is None
            assert c1["verbose"] is True

            res_rc = S.trigger_dhis2_schedule_now(rc_sched["id"], triggered_by="tester")
            assert res_rc["task_type"] == "dhis2_to_redcap"
            c2 = captured_calls[1]
            assert c2["job_type"] == "redcap_sync_preview"
            assert c2["dhis2_url"] == "https://online.dhis2.org"
            assert c2["redcap_url"] == "https://redcap.example.org/api/"
            assert c2["redcap_token"] == "SECRET_RC_TOK"
            assert c2["org_unit"] == "ALL"
            assert c2["template_path"] == "/data/uploads/redcap.csv"

        # Verify live last_status/counts enrichment on Dhis2SyncScheduler
        conn = get_db_connection()
        now_iso = datetime.now(timezone.utc).isoformat()
        conn.execute(
            """
            INSERT OR REPLACE INTO jobs (id, module, action, status, progress, total, success_count, fail_count, message, errors, result_file, created_at, started_at, completed_at)
            VALUES ('dm_partial_1', 'data_management', 'run', 'completed', 100, 5, 4, 1, '4 ok, 1 err', '[]', NULL, ?, ?, ?)
            """,
            (now_iso, now_iso, now_iso),
        )
        conn.execute("UPDATE dhis2_sync_schedules SET last_job_id = 'dm_partial_1', last_status = 'submitted' WHERE id = ?", (ncf_sched["id"],))
        conn.commit()
        conn.close()

        refreshed = S.get_dhis2_schedule(ncf_sched["id"])
        assert refreshed["last_status"] == "completed_with_errors"
        assert refreshed["last_success_count"] == 4
        assert refreshed["last_fail_count"] == 1

        # Verify import_redcap.fetch_teis supports ou="ALL" via ouMode=ALL
        fake_sess = MagicMock()
        fake_resp = MagicMock()
        fake_resp.status_code = 200
        fake_resp.json.return_value = {"trackedEntityInstances": []}
        fake_sess.get.return_value = fake_resp
        import_redcap.fetch_teis("https://dhis2.org/api", fake_sess, "pLk3Ht2XMKl", "ALL", lambda _m: None)
        called_url = fake_sess.get.call_args[0][0]
        assert "ouMode=ALL" in called_url and "ou=ALL" not in called_url
    finally:
        S.delete_dhis2_schedule(ncf_sched["id"])
        S.delete_dhis2_schedule(rc_sched["id"])
        conn = get_db_connection()
        conn.execute("DELETE FROM jobs WHERE id = 'dm_partial_1'")
        conn.commit()
        conn.close()
