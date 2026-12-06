"""Comprehensive tests for Universal Checkpoint Resumption & Dashboard Mothers Cohort."""

from __future__ import annotations

import csv
import time
from pathlib import Path
from typing import Any, Dict, List
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from backend.app import app
from backend.core.database import get_db_connection, init_db
from backend.core.jobs.engine import JobContext, JobEngine, job_engine
from backend.core.jobs.resume import JobCheckpoint, active_checkpoint_context
from backend.core.security import create_access_token


def _wait_for_terminal(engine: JobEngine, job_id: str, timeout: float = 8.0) -> Dict[str, Any]:
    deadline = time.time() + timeout
    while time.time() < deadline:
        j = engine.get_job(job_id)
        if j and j["status"] in ("completed", "failed", "canceled"):
            return j
        time.sleep(0.05)
    return engine.get_job(job_id) or {}


def _make_o3_concept(idx: int) -> Dict[str, Any]:
    return {
        "uuid": f"uuid-concept-{idx:04d}",
        "conceptId": idx,
        "display": f"Concept {idx}",
        "names": [
            {"name": f"Concept {idx}", "conceptNameType": "FULLY_SPECIFIED", "locale": "en"},
            {"name": f"C{idx}", "conceptNameType": "SHORT", "locale": "en"},
        ],
        "datatype": {"display": "Text"},
        "conceptClass": {"display": "Finding"},
        "answers": [],
    }


def test_o3_concept_export_resumes_from_exact_page(tmp_path: Path):
    """Simulate exporting 250 concepts (3 pages): fail on page 3 after 200 concepts,
    then resume and confirm pages 1 & 2 are NOT re-fetched and final CSV has all 250."""
    from backend.modules.concepts.openmrs_concept_exporter import export_all_concepts
    from backend.modules.concepts.openmrs_importer import OpenMRSClient

    page1 = [_make_o3_concept(i) for i in range(1, 101)]
    page2 = [_make_o3_concept(i) for i in range(101, 201)]
    page3 = [_make_o3_concept(i) for i in range(201, 251)]

    fetched_urls: List[str] = []
    fail_page3 = {"active": True}

    def fake_get(url: str, params=None, timeout=60):
        fetched_urls.append(url + (f"?start={params}" if params else ""))
        resp = MagicMock()
        resp.status_code = 200
        resp.raise_for_status = MagicMock()
        if "startIndex=200" in url:
            if fail_page3["active"]:
                fail_page3["active"] = False
                raise ConnectionError("Simulated network drop at concept 200")
            resp.json.return_value = {"results": page3, "links": []}
        elif "startIndex=100" in url:
            resp.json.return_value = {
                "results": page2,
                "links": [{"rel": "next", "uri": "http://o3.local/ws/rest/v1/concept?startIndex=200"}],
            }
        else:
            resp.json.return_value = {
                "results": page1,
                "links": [{"rel": "next", "uri": "http://o3.local/ws/rest/v1/concept?startIndex=100"}],
            }
        return resp

    def worker(ctx: JobContext):
        client = OpenMRSClient("http://o3.local", "admin", "secret")
        client.session.get = fake_get
        res = export_all_concepts(
            client=client,
            out_dir=tmp_path,
            export_format="csv",
            output_filename="all_concepts.csv",
            log_fn=ctx.log,
            is_canceled_fn=ctx.is_canceled,
        )
        ctx.set_result_file(res["output_file"])
        ctx.artifacts["total_concepts"] = res["total_concepts"]

    job1_id = job_engine.start_job(module="concepts", action="export_all_concepts", target=worker)
    state1 = _wait_for_terminal(job_engine, job1_id)

    assert state1["status"] == "failed"
    assert state1["can_resume"] is True
    assert state1["checkpoint_summary"]["items_done"] == 200
    assert len(fetched_urls) == 3  # page 1, page 2, failed page 3

    fetched_urls.clear()
    resume_info = job_engine.resume_job(job1_id)
    assert resume_info["resumed_from"] == job1_id
    state2 = _wait_for_terminal(job_engine, resume_info["job_id"])

    assert state2["status"] == "completed"
    assert state2["resumed_from_job_id"] == job1_id
    # Only page 3 should have been fetched — pages 1 & 2 were loaded from checkpoint!
    assert len(fetched_urls) == 1
    assert "startIndex=200" in fetched_urls[0]

    out_csv = tmp_path / "all_concepts.csv"
    assert out_csv.is_file()
    with out_csv.open("r", encoding="utf-8-sig") as fh:
        rows = list(csv.reader(fh))
    assert len(rows) == 251  # 1 header + 250 concepts

    # Checkpoint cleaned up upon successful completion
    assert not JobCheckpoint(state1["checkpoint_id"]).exists()


def test_legacy21_concept_export_resumes_from_start_index():
    """Legacy 2.1 fetch_all_concepts resumes at saved startIndex without refetching earlier batches."""
    from backend.modules.concepts.legacy21_exporter import fetch_all_concepts
    from requests.auth import HTTPBasicAuth

    batch_0 = [{"uuid": f"u-{i}", "display": f"C{i}"} for i in range(100)]
    batch_100 = [{"uuid": f"u-{i}", "display": f"C{i}"} for i in range(100, 200)]
    batch_200 = [{"uuid": f"u-{i}", "display": f"C{i}"} for i in range(200, 235)]

    requested_indices: List[int] = []
    fail_once = {"flag": True}

    def fake_get_retry(url, auth, params, desc, log_fn):
        idx = int(params["startIndex"])
        requested_indices.append(idx)
        resp = MagicMock()
        resp.status_code = 200
        if idx == 0:
            resp.json.return_value = {"results": batch_0}
        elif idx == 100:
            resp.json.return_value = {"results": batch_100}
        elif idx == 200:
            if fail_once["flag"]:
                fail_once["flag"] = False
                return None  # simulated failure after 200 concepts
            resp.json.return_value = {"results": batch_200}
        return resp

    ckpt = JobCheckpoint("test_legacy21_resume_unit")
    ckpt.clear()
    try:
        with patch("backend.modules.concepts.legacy21_exporter._get_with_retry", side_effect=fake_get_retry):
            with active_checkpoint_context(ckpt):
                first = fetch_all_concepts("http://bahmni.local", HTTPBasicAuth("u", "p"), lambda m: None, lambda p: None, lambda: False)
                assert first is None
                assert ckpt.summary()["items_done"] == 200

            requested_indices.clear()
            with active_checkpoint_context(ckpt):
                resumed = fetch_all_concepts("http://bahmni.local", HTTPBasicAuth("u", "p"), lambda m: None, lambda p: None, lambda: False)
                assert resumed is not None
                assert len(resumed) == 235
                # Must ONLY fetch startIndex=200 on resume!
                assert requested_indices == [200]
    finally:
        ckpt.clear()


def test_dhis2_data_export_fetch_all_resumes_from_saved_page():
    """DHIS2 DataExportPage._fetch_all resumes from saved page cursor on mid-stream failure."""
    from backend.modules.data_management.data_export import DataExportPage

    exporter = DataExportPage("http://dhis2.local", "admin", "secret")
    pages_requested: List[int] = []
    fail_page3 = {"active": True}

    def fake_fetch(url, max_retries=3, silent_auth_fail=False):
        page = int(url.split("page=")[1].split("&")[0])
        pages_requested.append(page)
        if page == 3 and fail_page3["active"]:
            fail_page3["active"] = False
            return None
        resp = MagicMock()
        if page == 1:
            resp.json.return_value = {"trackedEntityInstances": [{"id": f"t{i}"} for i in range(10)], "pager": {"pageCount": 3, "pageSize": 10}}
        elif page == 2:
            resp.json.return_value = {"trackedEntityInstances": [{"id": f"t{i}"} for i in range(10, 20)], "pager": {"pageCount": 3, "pageSize": 10}}
        else:
            resp.json.return_value = {"trackedEntityInstances": [{"id": f"t{i}"} for i in range(20, 25)], "pager": {"pageCount": 3, "pageSize": 10}}
        return resp

    exporter._fetch_with_retry = fake_fetch
    ckpt = JobCheckpoint("test_dhis2_export_resume_unit")
    ckpt.clear()
    try:
        with active_checkpoint_context(ckpt):
            with pytest.raises(RuntimeError, match="page 3"):
                exporter._fetch_all("http://dhis2.local/api/teis?program=P1", "trackedEntityInstances", page_size=10)
            assert ckpt.summary()["items_done"] == 20

        pages_requested.clear()
        with active_checkpoint_context(ckpt):
            items = exporter._fetch_all("http://dhis2.local/api/teis?program=P1", "trackedEntityInstances", page_size=10)
            assert len(items) == 25
            assert pages_requested == [3]
    finally:
        ckpt.clear()


def _make_fake_smartcare_migrator(processed_mrns: List[str], fail_row4: Dict[str, bool]) -> MagicMock:
    fake_migrator = MagicMock()
    fake_migrator.transform_row.side_effect = lambda row, cfg: {
        "payload": {"mrn": row["PatientID"]},
        "meta": {
            "full_name": f"{row['FirstName']} {row['LastName']}",
            "formatted_mrn": row["PatientID"],
            "raw_patient_id": row["PatientID"],
        },
    }

    def fake_find(mrn):
        processed_mrns.append(mrn)
        if mrn == "MRN-4" and fail_row4["active"]:
            fail_row4["active"] = False
            raise ConnectionError("OpenMRS timeout at row 4")
        if mrn == "MRN-2":
            return {"display": "Someone Else"}
        return None

    fake_migrator.find_patient_by_mrn.side_effect = fake_find
    fake_migrator.extract_patient_name.return_value = "Someone Else"
    fake_migrator.is_same_patient_name.return_value = False
    fake_migrator.import_patient.return_value = {"success": True}
    return fake_migrator


def _write_smartcare_csv(path: Path) -> Path:
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["PatientID", "FirstName", "LastName"])
        for i in range(1, 6):
            w.writerow([f"MRN-{i}", f"Baby{i}", "Test"])
    return path


def test_smartcare_migration_resumes_from_saved_row(tmp_path: Path):
    """SmartCare migration resumes from last committed row and preserves counters."""
    from backend.modules.smartcare.service import run_migration_worker

    csv_path = _write_smartcare_csv(tmp_path / "patients.csv")
    processed_mrns: List[str] = []
    fail_row4 = {"active": True}
    fake_migrator = _make_fake_smartcare_migrator(processed_mrns, fail_row4)

    with patch("backend.modules.smartcare.service.get_migrator", return_value=fake_migrator):
        job1_id = job_engine.start_job(
            module="smartcare",
            action="SmartCare to OpenMRS 3.x Migration",
            target=lambda ctx: run_migration_worker(ctx=ctx, csv_filepath=str(csv_path)),
        )
        s1 = _wait_for_terminal(job_engine, job1_id)
        assert s1["status"] == "failed"
        assert s1["can_resume"] is True
        assert s1["checkpoint_summary"]["items_done"] == 3
        assert processed_mrns == ["MRN-1", "MRN-2", "MRN-3", "MRN-4"]

        processed_mrns.clear()
        resume_info = job_engine.resume_job(job1_id)
        s2 = _wait_for_terminal(job_engine, resume_info["job_id"])
        assert s2["status"] == "completed"
        # Rows 1, 2, 3 must NOT be re-processed!
        assert processed_mrns == ["MRN-4", "MRN-5"]
        assert s2["artifacts"]["created_count"] == 4
        assert s2["artifacts"]["rejected_count"] == 1


def test_restart_resilient_resume_via_encrypted_worker_spec(tmp_path: Path):
    """Clearing _replay_registry and jobs simulates a full backend restart; resume_job must
    reconstruct the allowlisted worker from encrypted worker_spec.enc and continue from checkpoint."""
    from backend.modules.smartcare.service import run_migration_worker

    csv_path = _write_smartcare_csv(tmp_path / "restart_patients.csv")
    processed_mrns: List[str] = []
    fail_row4 = {"active": True}
    fake_migrator = _make_fake_smartcare_migrator(processed_mrns, fail_row4)

    with patch("backend.modules.smartcare.service.get_migrator", return_value=fake_migrator):
        job1_id = job_engine.start_job(
            module="smartcare",
            action="SmartCare to OpenMRS 3.x Migration",
            target=lambda ctx: run_migration_worker(ctx=ctx, csv_filepath=str(csv_path)),
            worker_spec={
                "module_path": "backend.modules.smartcare.service",
                "func_name": "run_migration_worker",
                "kwargs": {"csv_filepath": str(csv_path)},
            },
        )
        s1 = _wait_for_terminal(job_engine, job1_id)
        assert s1["status"] == "failed"
        assert s1["checkpoint_summary"]["items_done"] == 3

        # Simulate full backend restart by clearing in-memory replay registry & job cache
        job_engine._replay_registry.pop(job1_id, None)
        job_engine.jobs.pop(job1_id, None)

        reloaded = job_engine.get_job(job1_id)
        assert reloaded["can_resume"] is True

        processed_mrns.clear()
        resume_info = job_engine.resume_job(job1_id)
        s2 = _wait_for_terminal(job_engine, resume_info["job_id"])
        assert s2["status"] == "completed"
        assert processed_mrns == ["MRN-4", "MRN-5"]
        assert s2["artifacts"]["created_count"] == 4


def test_resume_api_endpoint_and_rbac(tmp_path: Path):
    """Verify POST /api/jobs/{job_id}/resume rejects viewers (403) and resumes for operators."""
    from backend.modules.smartcare.service import run_migration_worker

    init_db()
    client = TestClient(app)

    csv_path = _write_smartcare_csv(tmp_path / "api_patients.csv")
    processed_mrns: List[str] = []
    fail_row4 = {"active": True}
    fake_migrator = _make_fake_smartcare_migrator(processed_mrns, fail_row4)

    with patch("backend.modules.smartcare.service.get_migrator", return_value=fake_migrator):
        job1_id = job_engine.start_job(
            module="smartcare",
            action="SmartCare to OpenMRS 3.x Migration",
            target=lambda ctx: run_migration_worker(ctx=ctx, csv_filepath=str(csv_path)),
            worker_spec={
                "module_path": "backend.modules.smartcare.service",
                "func_name": "run_migration_worker",
                "kwargs": {"csv_filepath": str(csv_path)},
            },
        )
        s1 = _wait_for_terminal(job_engine, job1_id)
        assert s1["status"] == "failed"

        viewer_token = create_access_token({"sub": "viewer_u", "role": "viewer"})
        r_denied = client.post(
            f"/api/jobs/{job1_id}/resume",
            headers={"Authorization": f"Bearer {viewer_token}"},
        )
        assert r_denied.status_code == 403

        processed_mrns.clear()
        admin_token = create_access_token({"sub": "admin_u", "role": "admin"})
        r_ok = client.post(
            f"/api/jobs/{job1_id}/resume",
            headers={"Authorization": f"Bearer {admin_token}"},
        )
        assert r_ok.status_code == 200
        body = r_ok.json()
        assert body["ok"] is True
        assert body["resumed_from"] == job1_id

        s2 = _wait_for_terminal(job_engine, body["job_id"])
        assert s2["status"] == "completed"
        assert processed_mrns == ["MRN-4", "MRN-5"]


def test_dashboard_stats_includes_mothers_cohort():
    """GET /api/dashboard/stats exposes explicit mothers/mothers_synced metrics across all summaries."""
    init_db()
    today = time.strftime("%Y-%m-%d")
    now_iso = f"{today}T10:15:00+00:00"

    conn = get_db_connection()
    try:
        conn.execute(
            """
            INSERT OR REPLACE INTO jobs (id, module, action, status, progress, total, success_count, fail_count, message, errors, result_file, created_at, started_at, completed_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "dash-mother-test-1",
                "interop_o3",
                "Full Sync (O3 -> DHIS2)",
                "completed",
                100,
                15,
                14,
                1,
                "Synced 14 patients (5 newborns, 9 maternal)",
                "[]",
                None,
                now_iso,
                now_iso,
                now_iso,
            ),
        )
        conn.commit()
    finally:
        conn.close()

    client = TestClient(app)
    token = create_access_token({"sub": "admin_u", "role": "admin"})
    res = client.get(
        f"/api/dashboard/stats?start_date={today}&end_date={today}",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert res.status_code == 200
    data = res.json()["sync_analytics"]

    # Verify explicit mothers cohort metrics exist across totals, by_source, pathways, by_method, daily_series
    assert data["totals"]["mothers_synced"] >= 9
    assert data["totals"]["newborns_synced"] >= 5

    o3_src = next(s for s in data["by_source"] if s["id"] == "o3")
    assert o3_src["mothers"] >= 9
    assert o3_src["newborns"] >= 5

    o3_sync_pw = next(p for p in data["pathways"] if p["id"] == "o3_full_sync")
    assert o3_sync_pw["mothers"] >= 9

    direct_method = next(m for m in data["by_method"] if m["id"] == "emr_full_sync")
    assert direct_method["mothers"] >= 9

    day_row = next(d for d in data["daily_series"] if d["date"] == today)
    assert day_row["mothers_synced"] >= 9
    assert day_row["newborns_synced"] >= 5
