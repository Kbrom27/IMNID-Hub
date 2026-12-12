from __future__ import annotations

import csv
import json
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from backend.core.config import settings
from backend.core.database import init_db, list_openhim_audit_logs
from backend.core.jobs.engine import JobEngine
from backend.core.security import create_access_token
from backend.core.tls import resolve_tls_verify
from backend.modules.interop.clients.dhis2_client import Dhis2Client, Dhis2RequestError
from backend.modules.interop.clients.fhir_client import FhirR4Client, normalize_fhir_base_url
from backend.modules.interop.clients.openmrs_client import ApiClient
from backend.modules.interop.config import MATERNAL_PROGRAM, NEONATAL_PROGRAM, RESOURCES_DIR
from backend.modules.interop.core.context import PipelineCancelledError, build_pipeline_context
from backend.modules.interop.export.extractors import (
    get_patients_by_visit_type,
    is_within_visit_window,
)
from backend.modules.interop.import_.importer import import_rows
from backend.modules.interop.import_.payload_builder import build_program_configs, parse_option_codes
from backend.modules.interop.o3app.extract import find_mother_uuid_from_relationships
from backend.modules.interop.rules.tracker_mapping_rules import resolve_external_value_mapping
from backend.modules.interop.scheduler import (
    create_schedule,
    cron_matches,
    delete_schedule,
    list_schedules,
    update_schedule,
    validate_cron_expr,
)
from backend.modules.interop.transform.matcher import build_target_field_index
from backend.modules.interop.transform.normalizers import parse_options
from backend.modules.interop.transform.pipeline import transform_rows


# ---------------------------------------------------------------------------
# 1. Canonical metadata.json contract tests (Maternal 23 stages / Neonatal 10 stages)
# ---------------------------------------------------------------------------
def test_canonical_metadata_contract_maternal_and_neonatal():
    mat_ctx = build_pipeline_context(
        system="o3",
        program_value=MATERNAL_PROGRAM,
    )
    neo_ctx = build_pipeline_context(
        system="o3",
        program_value=NEONATAL_PROGRAM,
    )
    mat_cfg = build_program_configs(pipeline_ctx=mat_ctx)[MATERNAL_PROGRAM]
    neo_cfg = build_program_configs(pipeline_ctx=neo_ctx)[NEONATAL_PROGRAM]

    assert mat_cfg.program_uid == "aLoraiFNkng"
    assert mat_cfg.tracked_entity_type == "bek1qr4JiTC"
    assert len(mat_cfg.stages) == 23
    assert len(mat_cfg.attributes) >= 16
    assert any(mat_cfg.stage_repeatable.values()), "Maternal metadata must include repeatable stages"

    assert neo_cfg.program_uid == "QYJKpoUeg9F"
    assert neo_cfg.tracked_entity_type == "aRXugBlzIPu"
    assert len(neo_cfg.stages) == 10
    assert len(neo_cfg.attributes) >= 5
    assert any(neo_cfg.stage_repeatable.values()), "Neonatal metadata must include repeatable stages"


# ---------------------------------------------------------------------------
# 2. Thread-safe PipelineContext isolation + O(1) index + LRU cache + polarity guards
# ---------------------------------------------------------------------------
def test_pipeline_context_thread_safety_and_polarity_guards(tmp_path: Path):
    # Create two isolated value-mapping files with conflicting rules for the same header
    val_a = tmp_path / "val_a.csv"
    val_b = tmp_path / "val_b.csv"
    header_line = "program,target_header,source_value,dhis2_value,transform\n"
    val_a.write_text(
        header_line
        + "Maternal Inpatient Data,Laboratory :: Blood group,A+,A_POS,\n"
        + "Maternal Inpatient Data,Laboratory :: Blood group,A-,A_NEG,\n"
        + "Maternal Inpatient Data,Laboratory :: VDRL,+ve,REACTIVE,\n"
        + "Maternal Inpatient Data,Laboratory :: VDRL,-Ve,NON_REACTIVE,\n",
        encoding="utf-8",
    )
    val_b.write_text(
        header_line
        + "Maternal Inpatient Data,Laboratory :: Blood group,A+,B_CUSTOM_POS,\n",
        encoding="utf-8",
    )

    def worker(idx: int):
        vpath = val_a if idx % 2 == 0 else val_b
        expected = "A_POS" if idx % 2 == 0 else "B_CUSTOM_POS"
        for _ in range(25):
            got = resolve_external_value_mapping(
                "A+",
                "Laboratory :: Blood group",
                MATERNAL_PROGRAM,
                value_mapping_path=vpath,
            )
            assert got == expected
        if idx % 2 == 0:
            # Verify +/- clinical polarity-conflict guard prevents A- matching A+ or -Ve matching +ve
            assert resolve_external_value_mapping("A-", "Laboratory :: Blood group", MATERNAL_PROGRAM, value_mapping_path=val_a) == "A_NEG"
            assert resolve_external_value_mapping("-Ve", "Laboratory :: VDRL", MATERNAL_PROGRAM, value_mapping_path=val_a) == "NON_REACTIVE"
            assert resolve_external_value_mapping("+ve", "Laboratory :: VDRL", MATERNAL_PROGRAM, value_mapping_path=val_a) == "REACTIVE"

    with ThreadPoolExecutor(max_workers=6) as pool:
        futs = [pool.submit(worker, i) for i in range(12)]
        for f in futs:
            f.result()

    # Verify LRU cache works for option parsing
    parse_options.cache_clear()
    parse_option_codes.cache_clear()
    opts = "1:Yes; 2:No; 3:Unknown"
    parse_options(opts)
    parse_options(opts)
    assert parse_options.cache_info().hits >= 1
    parse_option_codes(opts)
    parse_option_codes(opts)
    assert parse_option_codes.cache_info().hits >= 1


# ---------------------------------------------------------------------------
# 3. Bounded visit windows & multi-visit longitudinal extraction
# ---------------------------------------------------------------------------
def test_bounded_visit_windows_and_multi_visit_patients():
    visits = [
        {
            "uuid": "v1",
            "startDatetime": "2026-03-01T08:00:00.000+0300",
            "stopDatetime": "2026-03-05T14:00:00.000+0300",
            "patient": {"uuid": "p1", "display": "000123 - Sara"},
            "visitType": {"uuid": "vt-del", "name": "Delivery"},
        },
        {
            "uuid": "v2",
            "startDatetime": "2026-04-10T09:00:00.000+0300",
            "stopDatetime": "2026-04-12T11:00:00.000+0300",
            "patient": {"uuid": "p1", "display": "000123 - Sara"},
            "visitType": {"uuid": "vt-del", "name": "Delivery"},
        },
    ]
    patients = get_patients_by_visit_type(
        visits=visits,
        visit_type_uuid="vt-del",
        visit_start_date="2026-03-01",
        visit_end_date="2026-04-30",
        include_visit_end=True,
    )
    assert len(patients) == 2
    assert patients[0] == ("p1", "000123 - Sara", "2026-03-01", "2026-03-05")
    assert patients[1] == ("p1", "000123 - Sara", "2026-04-10", "2026-04-12")

    assert is_within_visit_window("2026-03-03T10:00:00", "2026-03-01", "2026-03-05") is True
    assert is_within_visit_window("2026-02-28T23:59:59", "2026-03-01", "2026-03-05") is False
    assert is_within_visit_window("2026-04-10T09:00:00", "2026-03-01", "2026-03-05") is False


# ---------------------------------------------------------------------------
# 4. FHIR R4 client (Patient, Encounter, Observation, RelatedPerson + pagination)
# ---------------------------------------------------------------------------
def test_fhir_r4_client_resources_and_related_person():
    assert normalize_fhir_base_url("https://o3.hospital.et/openmrs/ws/rest/v1") == "https://o3.hospital.et/openmrs/ws/fhir2/R4"
    assert normalize_fhir_base_url("https://o3.hospital.et/openmrs") == "https://o3.hospital.et/openmrs/ws/fhir2/R4"

    client = FhirR4Client("https://o3.hospital.et/openmrs", "admin", "secret", tls_verify=True)
    assert client.session.verify is True

    def fake_get_json(url: str, params=None):
        if url.endswith("/metadata"):
            return {
                "resourceType": "CapabilityStatement",
                "rest": [{"resource": [{"type": "Patient"}, {"type": "Encounter"}, {"type": "Observation"}, {"type": "RelatedPerson"}]}],
            }
        if url.endswith("/Patient/nb-1"):
            return {
                "resourceType": "Patient",
                "id": "nb-1",
                "gender": "female",
                "birthDate": "2026-04-01",
                "name": [{"given": ["Baby", "Abebe"], "family": "Tesfaye"}],
                "identifier": [{"value": "004567", "use": "official", "type": {"text": "MRN"}}],
            }
        if url.endswith("/Encounter"):
            return {
                "resourceType": "Bundle",
                "entry": [
                    {
                        "resource": {
                            "id": "enc-1",
                            "period": {"start": "2026-04-01T10:00:00Z"},
                            "type": [{"text": "NICU Admission"}],
                        }
                    }
                ],
            }
        if url.endswith("/Observation"):
            return {
                "resourceType": "Bundle",
                "entry": [
                    {
                        "resource": {
                            "id": "obs-grp",
                            "code": {"text": "Vitals"},
                            "hasMember": [{"reference": "Observation/obs-wt"}],
                            "encounter": {"reference": "Encounter/enc-1"},
                            "effectiveDateTime": "2026-04-01T10:15:00Z",
                        }
                    },
                    {
                        "resource": {
                            "id": "obs-wt",
                            "code": {"text": "Birth Weight", "coding": [{"code": "5916-uuid-1234-5678-9012-123456789012"}]},
                            "valueQuantity": {"value": 3100, "unit": "g"},
                            "encounter": {"reference": "Encounter/enc-1"},
                            "effectiveDateTime": "2026-04-01T10:15:00Z",
                        }
                    },
                ],
            }
        if url.endswith("/RelatedPerson"):
            return {
                "resourceType": "Bundle",
                "entry": [
                    {
                        "resource": {
                            "id": "mom-uuid-1",
                            "relationship": [{"text": "Mother"}],
                        }
                    }
                ],
            }
        return {}

    with patch.object(client, "get_json", side_effect=fake_get_json):
        ok, rtypes = client.probe_capability()
        assert ok is True
        assert {"Patient", "Encounter", "Observation", "RelatedPerson"}.issubset(set(rtypes))

        person, identifiers = client.get_patient_as_openmrs_person("nb-1")
        assert person["gender"] == "F"
        assert person["preferredName"]["givenName"] == "Baby"
        assert identifiers[0]["identifier"] == "004567"

        encs = client.get_patient_encounters("nb-1", start_date="2026-04-01", end_date="2026-04-02")
        assert len(encs) == 1
        obs = client.get_patient_observations("nb-1", encounter_map={"enc-1": encs[0]})
        assert len(obs) == 1
        assert obs[0]["groupMembers"][0]["value"] == "3100"

        rels = client.get_patient_relationships("nb-1")
        assert find_mother_uuid_from_relationships(rels, "nb-1") == "mom-uuid-1"


# ---------------------------------------------------------------------------
# 5. DHIS2 2.41 Batched POST /api/tracker + Repeatable-Stage Matching + Self-Healing + Cursor Resume
# ---------------------------------------------------------------------------
def _make_transformed_csv(path: Path, rows: List[Dict[str, str]]) -> Path:
    fieldnames = list(rows[0].keys())
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=fieldnames, quoting=csv.QUOTE_ALL)
        w.writeheader()
        w.writerows(rows)
    return path


def test_batched_tracker_api_self_healing_repeatable_stages_and_dry_run(tmp_path: Path):
    ctx = build_pipeline_context(system="o3", program_value=NEONATAL_PROGRAM, batch_size=10)
    cfg = build_program_configs(pipeline_ctx=ctx)[NEONATAL_PROGRAM]
    # Pick one real non-RecordID attribute and one real stage data element
    sample_attr = next(
        f for f in cfg.attributes.values()
        if f.attribute_id != cfg.record_id_attribute_id and f.data_type == "TEXT"
    )
    sample_stage_name = next(
        sname for sname, fields in cfg.stages.items()
        if cfg.stage_repeatable.get(fields[0].stage_id, False)
        and any(f.data_type in ("TEXT", "LONG_TEXT", "NUMBER") for f in fields)
    )
    sample_stage_field = next(
        f for f in cfg.stages[sample_stage_name]
        if f.data_type in ("TEXT", "LONG_TEXT", "NUMBER")
    )
    bad_de_uid = sample_stage_field.data_element_id

    csv_path = _make_transformed_csv(
        tmp_path / "transformed.csv",
        [
            {
                "Record ID": "ADMT0000000001",
                "org_unit": "ADMT",
                "program": NEONATAL_PROGRAM,
                "visit_date": "2026-04-01",
                sample_attr.header: "Baby One",
                sample_stage_field.header: "42",
            },
            {
                "Record ID": "ADMT0000000002",
                "org_unit": "ADMT",
                "program": NEONATAL_PROGRAM,
                "visit_date": "2026-04-02",
                sample_attr.header: "Baby Two",
                sample_stage_field.header: "99",
            },
        ],
    )

    # Verify repeatable-stage event matching strictly keys on (programStage, eventDate)
    existing_events = [
        {"event": "evOld000001", "programStage": sample_stage_field.stage_id, "occurredAt": "2026-03-15"},
        {"event": "evSame00002", "programStage": sample_stage_field.stage_id, "occurredAt": "2026-04-01"},
    ]
    assert Dhis2Client.match_existing_event(existing_events, sample_stage_field.stage_id, "2026-04-01", repeatable=True)["event"] == "evSame00002"
    assert Dhis2Client.match_existing_event(existing_events, sample_stage_field.stage_id, "2026-04-02", repeatable=True) is None
    assert Dhis2Client.match_existing_event(existing_events, sample_stage_field.stage_id, "2026-04-02", repeatable=False)["event"] == "evSame00002"

    # Mock DHIS2 2.41 calls
    tracker_posts: List[List[Dict[str, Any]]] = []

    def fake_request(self, method: str, path: str, **kwargs):
        if method == "GET" and path == "me.json":
            return {"id": "usr1", "username": "admin"}
        if method == "GET" and path == "organisationUnits.json":
            return {"organisationUnits": [{"id": "ouAdmt00001", "code": "ADMT"}]}
        if method == "GET" and path == "tracker/trackedEntities":
            return {"trackedEntities": []}
        if method == "POST" and path == "tracker":
            assert kwargs.get("params", {}).get("importStrategy") == "CREATE_AND_UPDATE"
            assert kwargs.get("params", {}).get("atomicMode") == "OBJECT"
            teis = kwargs["json"]["trackedEntities"]
            tracker_posts.append(teis)
            # Round 1: reject Baby Two's dataElement UID while Baby One succeeds atomically
            if len(tracker_posts) == 1:
                bad_tei = next(
                    t for t in teis
                    if any(a["value"] == "ADMT0000000002" for a in t["attributes"])
                )
                bad_ev_uid = bad_tei["enrollments"][0]["events"][0]["event"]
                return {
                    "status": "WARNING",
                    "validationReport": {
                        "errorReports": [
                            {
                                "uid": bad_ev_uid,
                                "errorCode": "E1205",
                                "message": f"Invalid value for dataElement {bad_de_uid}",
                            }
                        ]
                    },
                }
            # Round 2: healed subset commits cleanly!
            return {"status": "OK", "validationReport": {"errorReports": []}}
        raise AssertionError(f"Unexpected request: {method} {path}")

    with patch.object(Dhis2Client, "_request", autospec=True, side_effect=fake_request):
        # First: Dry-run parity test (must issue ZERO POST calls!)
        dry_stats = import_rows(
            base_url="https://dhis2.example.org",
            username="admin",
            password="secret",
            input_path=csv_path,
            log_path=tmp_path / "dry.csv",
            dry_run=True,
            pipeline_ctx=ctx,
        )
        assert dry_stats["processed"] == 2
        assert dry_stats["created_entities"] == 2
        assert len(tracker_posts) == 0

        # Second: Live batched import with self-healing subset retry
        chk_file = tmp_path / "chk.json"
        live_stats = import_rows(
            base_url="https://dhis2.example.org",
            username="admin",
            password="secret",
            input_path=csv_path,
            log_path=tmp_path / "live_issues.csv",
            dry_run=False,
            pipeline_ctx=ctx,
            checkpoint_file=chk_file,
        )
        assert live_stats["processed"] == 2
        assert live_stats["row_errors"] == 0
        assert live_stats["tracker_api_used"] is True
        assert len(tracker_posts) == 2
        # Round 1 sent both TEIs; Round 2 retried ONLY Baby Two after stripping the rejected DE!
        assert len(tracker_posts[0]) == 2
        assert len(tracker_posts[1]) == 1
        assert live_stats["unsynced_values"] >= 1
        assert (tmp_path / "live_issues.csv").is_file()
        assert chk_file.is_file()
        chk_data = json.loads(chk_file.read_text(encoding="utf-8"))
        assert len(chk_data["cursor"]["processed_keys"]) == 2


def test_per_row_cursor_resumption_and_cooperative_cancellation(tmp_path: Path):
    ctx = build_pipeline_context(system="o3", program_value=NEONATAL_PROGRAM, batch_size=1)
    csv_path = _make_transformed_csv(
        tmp_path / "batch_rows.csv",
        [
            {"Record ID": "ADMT0000000101", "org_unit": "ADMT", "program": NEONATAL_PROGRAM, "visit_date": "2026-04-01"},
            {"Record ID": "ADMT0000000102", "org_unit": "ADMT", "program": NEONATAL_PROGRAM, "visit_date": "2026-04-02"},
            {"Record ID": "ADMT0000000103", "org_unit": "ADMT", "program": NEONATAL_PROGRAM, "visit_date": "2026-04-03"},
        ],
    )
    chk_file = tmp_path / "cancel_chk.json"
    cancel_evt = threading.Event()
    submitted_ids: List[str] = []

    def fake_request(self, method: str, path: str, **kwargs):
        if method == "GET" and path == "me.json":
            return {"id": "usr1"}
        if method == "GET" and path == "organisationUnits.json":
            return {"organisationUnits": [{"id": "ouAdmt00001", "code": "ADMT"}]}
        if method == "GET" and path == "tracker/trackedEntities":
            return {"trackedEntities": []}
        if method == "POST" and path == "tracker":
            for t in kwargs["json"]["trackedEntities"]:
                for a in t["attributes"]:
                    if a["value"].startswith("ADMT"):
                        submitted_ids.append(a["value"])
            if len(submitted_ids) == 1:
                cancel_evt.set()  # Cancel right after batch 1 commits
            return {"status": "OK", "validationReport": {"errorReports": []}}
        raise AssertionError(f"Unexpected: {method} {path}")

    with patch.object(Dhis2Client, "_request", autospec=True, side_effect=fake_request):
        with pytest.raises(PipelineCancelledError):
            import_rows(
                base_url="https://dhis2.example.org",
                username="admin",
                password="secret",
                input_path=csv_path,
                log_path=tmp_path / "cancel.csv",
                pipeline_ctx=ctx,
                checkpoint_file=chk_file,
                cancel_event=cancel_evt,
            )

        saved = json.loads(chk_file.read_text(encoding="utf-8"))
        assert saved["status"] == "cancelled"
        assert saved["can_resume"] is True
        assert saved["cursor"]["processed_keys"] == ["ADMT0000000101|2026-04-01"]

        # Resume from cursor: row 1 must be skipped, rows 2 & 3 imported!
        resumed = import_rows(
            base_url="https://dhis2.example.org",
            username="admin",
            password="secret",
            input_path=csv_path,
            log_path=tmp_path / "resume.csv",
            pipeline_ctx=ctx,
            checkpoint_file=chk_file,
            resume_processed_keys=saved["cursor"]["processed_keys"],
        )
        assert resumed["resumed_skipped"] == 1
        assert resumed["processed"] == 2
        assert submitted_ids == ["ADMT0000000101", "ADMT0000000102", "ADMT0000000103"]


# ---------------------------------------------------------------------------
# 6. Multi-subscriber SSE fan-out
# ---------------------------------------------------------------------------
def test_job_engine_multi_subscriber_sse_fanout():
    engine = JobEngine()

    def worker(ctx):
        for i in range(5):
            ctx.log(f"step-{i}")
            time.sleep(0.03)
        return {"ok": True}

    jid = engine.start_job("interop_test", "fanout", worker)
    results = [[], []]

    def consume(idx: int):
        for chunk in engine.stream_job_events(jid):
            if "step-" in chunk:
                results[idx].append(chunk)

    t1 = threading.Thread(target=consume, args=(0,))
    t2 = threading.Thread(target=consume, args=(1,))
    t1.start()
    t2.start()
    t1.join(timeout=5)
    t2.join(timeout=5)

    joined_0 = "\n".join(results[0])
    joined_1 = "\n".join(results[1])
    for i in range(5):
        assert f"step-{i}" in joined_0
        assert f"step-{i}" in joined_1


# ---------------------------------------------------------------------------
# 7. Cron Scheduler + TLS Resolution + RBAC + OpenHIM Audit + Upload Sandbox
# ---------------------------------------------------------------------------
def test_cron_scheduler_expression_and_persistence():
    assert validate_cron_expr("0 2 * * *") == "0 2 * * *"
    assert validate_cron_expr("@daily") == "@daily"
    with pytest.raises(ValueError):
        validate_cron_expr("invalid cron")

    dt_match = datetime(2026, 4, 15, 2, 0, tzinfo=timezone.utc)
    dt_miss = datetime(2026, 4, 15, 3, 15, tzinfo=timezone.utc)
    assert cron_matches("0 2 * * *", dt_match) is True
    assert cron_matches("0 2 * * *", dt_miss) is False
    assert cron_matches("*/15 * * * *", dt_miss) is True

    init_db()
    created = create_schedule(
        name="Test Nightly O3",
        system="o3",
        facility_name="Adama Teaching Hospital",
        visit_type_name="Delivery",
        cron_expr="0 2 * * *",
        lookback_days=2,
        created_by="pytest",
    )
    assert created["id"].startswith("sched_")
    updated = update_schedule(created["id"], {"enabled": False, "lookback_days": 7})
    assert updated is not None and updated["enabled"] is False and updated["lookback_days"] == 7
    assert any(s["id"] == created["id"] for s in list_schedules())
    assert delete_schedule(created["id"]) is True


def test_tls_resolution_defaults_and_custom_ca(tmp_path: Path):
    default_verify = resolve_tls_verify()
    assert default_verify is not False
    assert default_verify is True or (isinstance(default_verify, str) and Path(default_verify).is_file())
    assert resolve_tls_verify(verify_tls=False) is False
    pem_path = resolve_tls_verify(ca_cert_pem="-----BEGIN CERTIFICATE-----\nTEST\n-----END CERTIFICATE-----", system="hospital_a")
    assert isinstance(pem_path, str) and Path(pem_path).is_file()

    # Clients default to CA-verified TLS (True or CA bundle path), never hardcoded False
    omrs = ApiClient("https://emr.example.org/openmrs/ws/rest/v1", "u", "p")
    dhis = Dhis2Client("https://dhis2.example.org", "u", "p")
    assert omrs.session.verify is not False
    assert dhis.session.verify is not False


def test_rbac_openhim_audit_and_upload_sandbox(tmp_path: Path):
    from backend.app import app

    init_db()
    viewer_tok = create_access_token({"id": 99, "username": "readonly_user", "role": "viewer"})
    operator_tok = create_access_token({"id": 100, "username": "ops_user", "role": "operator"})

    client = TestClient(app)

    # 1. Viewer CAN read read-only metadata & audit logs
    r_read = client.get(
        "/api/v1/interop/facilities",
        headers={"Authorization": f"Bearer {viewer_tok}", "X-OpenHIM-TransactionID": "tx-viewer-read-01"},
    )
    assert r_read.status_code == 200
    assert r_read.headers.get("X-OpenHIM-TransactionID") == "tx-viewer-read-01"

    # 2. Viewer is BLOCKED (403) from mutating sync, schedule creation, and upload endpoints
    r_forbid_sync = client.post(
        "/api/v1/interop/sync/resume",
        json={},
        headers={"Authorization": f"Bearer {viewer_tok}"},
    )
    assert r_forbid_sync.status_code == 403

    r_forbid_sched = client.post(
        "/api/v1/interop/schedules",
        json={"name": "Blocked", "facility_name": "Adama Teaching Hospital", "visit_type_name": "Delivery", "cron_expr": "0 2 * * *"},
        headers={"Authorization": f"Bearer {viewer_tok}"},
    )
    assert r_forbid_sched.status_code == 403

    # 3. Operator CAN upload, and path traversal filenames are safely sandboxed
    r_upload = client.post(
        "/api/v1/interop/upload",
        files={"file": ("../../evil_escape.csv", b"col1,col2\n1,2\n", "text/csv")},
        headers={"Authorization": f"Bearer {operator_tok}", "X-OpenHIM-ClientID": "openhim-hosp-1"},
    )
    assert r_upload.status_code == 200
    body = r_upload.json()
    assert body["filename"] == "evil_escape.csv"
    assert Path(body["filepath"]).parent == settings.uploads_dir.resolve()

    # 4. OpenHIM audit trail captured the transactions cleanly
    logs = list_openhim_audit_logs(limit=20)
    assert any(l.get("transaction_id") == "tx-viewer-read-01" for l in logs)
    assert any(l.get("path") == "/api/v1/interop/upload" and l.get("role") == "operator" for l in logs)

    # 5. OpenHIM channel shared-secret authentication works end-to-end
    with patch.object(settings, "OPENHIM_SHARED_SECRET", "super-secret-channel-key"):
        r_ohim = client.get(
            "/api/v1/interop/openhim/config",
            headers={
                "X-OpenHIM-ClientID": "imnid-facility-client",
                "X-OpenHIM-Secret": "super-secret-channel-key",
                "X-OpenHIM-Role": "operator",
            },
        )
        assert r_ohim.status_code == 200
        assert r_ohim.json()["mediator"]["urn"] == "urn:mediator:imnid-hub-emr-dhis2-interop"


def test_private_lan_tls_fallback_and_public_strict_enforcement():
    import requests as _requests
    from backend.core.tls import is_private_lan_host, request_with_tls_fallback
    from backend.core.connections import (
        _normalize_dhis2_info_url,
        _normalize_openmrs_session_url,
        test_mediator,
        test_openmrs,
    )

    # 1. Host classification: RFC1918/loopback/local vs public internet domains
    assert is_private_lan_host("http://172.16.75.128/openmrs") is True
    assert is_private_lan_host("https://192.168.100.4/openmrs") is True
    assert is_private_lan_host("http://10.0.1.5:8080/dhis") is True
    assert is_private_lan_host("http://localhost/openmrs") is True
    assert is_private_lan_host("https://bahmni.local/openmrs") is True
    assert is_private_lan_host("https://imnid.mohdigitalhealth.gov.et") is False
    assert is_private_lan_host("https://dhis.moh.gov.et") is False
    assert is_private_lan_host("https://8.8.8.8/openmrs") is False

    # 2. URL normalization for OpenMRS/Bahmni and DHIS2
    assert _normalize_openmrs_session_url("http://172.16.75.128") == "http://172.16.75.128/openmrs/ws/rest/v1/session"
    assert _normalize_openmrs_session_url("http://172.16.75.128/openmrs") == "http://172.16.75.128/openmrs/ws/rest/v1/session"
    assert _normalize_openmrs_session_url("https://172.16.75.128/openmrs/ws/rest/v1") == "https://172.16.75.128/openmrs/ws/rest/v1/session"
    assert _normalize_dhis2_info_url("https://imnid.mohdigitalhealth.gov.et") == "https://imnid.mohdigitalhealth.gov.et/api/system/info"
    assert _normalize_dhis2_info_url("https://imnid.mohdigitalhealth.gov.et/api") == "https://imnid.mohdigitalhealth.gov.et/api/system/info"

    # 3. Private LAN self-signed SSLError seamlessly retries with verify=False
    class _FakeResp:
        def __init__(self, status_code=200, payload=None, content_type="application/json", text=""):
            self.status_code = status_code
            self._payload = payload
            self.headers = {"content-type": content_type}
            self.text = text
            self.url = "https://172.16.75.128/openmrs/ws/rest/v1/session"

        def json(self):
            if self._payload is None:
                raise ValueError("not json")
            return self._payload

        def raise_for_status(self):
            if self.status_code >= 400:
                raise _requests.HTTPError(f"HTTP {self.status_code}")

    seen_verify = []

    def _fake_lan_get(url, **kwargs):
        seen_verify.append(kwargs.get("verify"))
        if kwargs.get("verify") is not False:
            raise _requests.exceptions.SSLError("self-signed certificate in certificate chain")
        return _FakeResp(200, {"authenticated": True, "user": {"display": "superman"}})

    with patch("backend.core.connections.requests.get", side_effect=_fake_lan_get):
        res_lan = test_openmrs("http://172.16.75.128/openmrs", "superman", "secret")
    assert res_lan["ok"] is True
    assert res_lan["details"]["tls"] == "self_signed_lan"
    assert seen_verify == [True, False]

    # 4. Public HTTPS host NEVER silently downgrades TLS and reports tls_error (not unreachable)
    public_verify = []

    def _fake_public_get(url, **kwargs):
        public_verify.append(kwargs.get("verify"))
        raise _requests.exceptions.SSLError("certificate has expired")

    with patch("backend.core.connections.requests.get", side_effect=_fake_public_get):
        res_pub = test_openmrs("https://emr.moh.gov.et/openmrs", "admin", "secret")
    assert res_pub["ok"] is False
    assert res_pub["status"] == "tls_error"
    assert "TLS certificate verification failed" in res_pub["error"]
    assert public_verify == [True]

    # 5. Private LAN with explicitly pinned CA PEM NEVER silently downgrades
    pinned_verify = []

    def _fake_pinned_get(url, **kwargs):
        pinned_verify.append(kwargs.get("verify"))
        raise _requests.exceptions.SSLError("certificate verify failed")

    with patch("backend.core.connections.requests.get", side_effect=_fake_pinned_get):
        res_pinned = test_openmrs(
            "https://172.16.75.128/openmrs",
            "superman",
            "secret",
            ca_cert_pem="-----BEGIN CERTIFICATE-----\nPINNED\n-----END CERTIFICATE-----",
        )
    assert res_pinned["ok"] is False
    assert res_pinned["status"] == "tls_error"
    assert len(pinned_verify) == 1 and isinstance(pinned_verify[0], str)

    # 6. HTML HTTP 200 returned on OpenMRS endpoint gives clear error instead of JSONDecodeError
    with patch(
        "backend.core.connections.requests.get",
        return_value=_FakeResp(200, payload=None, content_type="text/html", text="<html>Login</html>"),
    ):
        res_html = test_openmrs("http://localhost:8080/openmrs", "admin", "secret")
    assert res_html["ok"] is False
    assert "HTML or non-JSON" in res_html["error"]

    # 7. Native non-Docker mediator test falls back to embedded unified mediator health endpoint
    def _fake_med_get(url, **kwargs):
        if "127.0.0.1:8085/api/health" in url or "/api/health" in url:
            return _FakeResp(200, {"status": "healthy", "service": "IMNID Hub Backend"})
        raise _requests.exceptions.ConnectionError("Name or service not known")

    with patch("backend.core.connections.is_running_in_docker", return_value=False):
        with patch("backend.core.connections.requests.get", side_effect=_fake_med_get):
            res_med = test_mediator("http://mediator:8000")
    assert res_med["ok"] is True
    assert res_med["details"]["mode"] == "embedded_unified_mediator"

    # 8. ApiClient and Dhis2Client auto-fallback on unpinned private LAN SSLError, reject public SSLError
    omrs_lan = ApiClient("https://172.16.75.128/openmrs/ws/rest/v1", "u", "p")
    calls = []

    def _omrs_get(url, **kwargs):
        calls.append(omrs_lan.session.verify)
        if omrs_lan.session.verify is True:
            raise _requests.exceptions.SSLError("self-signed")
        return _FakeResp(200, {"authenticated": True})

    with patch.object(omrs_lan.session, "get", side_effect=_omrs_get):
        assert omrs_lan.login_session() is True
    assert calls == [True, False]
    assert omrs_lan.session.verify is False

    omrs_pub = ApiClient("https://emr.moh.gov.et/openmrs/ws/rest/v1", "u", "p")
    with patch.object(omrs_pub.session, "get", side_effect=_requests.exceptions.SSLError("bad cert")):
        try:
            omrs_pub.login_session()
            assert False, "Expected SSLError on public OpenMRS host"
        except _requests.exceptions.SSLError:
            pass
    assert omrs_pub.session.verify is True

    # Direct request_with_tls_fallback sanity check
    out, used_lan = request_with_tls_fallback(
        lambda v: ("ok" if v is False else (_ for _ in ()).throw(_requests.exceptions.SSLError("self-signed"))),
        "https://10.0.0.5/openmrs",
        verify_arg=True,
    )
    assert out == "ok" and used_lan is True


def test_mediator_sync_status_reports_live_active_jobs_and_recent_history():
    import threading
    from backend.core.jobs.engine import job_engine
    from backend.modules.interop.service import get_sync_status, save_sync_checkpoint

    init_db()
    gate = threading.Event()
    started = threading.Event()

    def _dummy_bahmni_sync(ctx):
        save_sync_checkpoint(
            {
                "job_id": ctx.job_id,
                "status": "in_progress",
                "system": "Bahmni (OpenMRS 2.x)",
                "facility_name": "Adama Teaching Hospital",
                "visit_type": "Delivery",
                "patients_extracted": 12,
                "updated_at": "2026-12-05T07:45:00",
                "message": "Step 1/3: Extracting patients...",
            }
        )
        ctx.update_progress(45, 100, "Step 3/3: Importing batch 1/2 into DHIS2...", success_count=8, fail_count=1)
        started.set()
        gate.wait(timeout=5)
        ctx.update_progress(100, 100, "Bahmni Direct Sync Completed (12 processed, 1 errors).", success_count=11, fail_count=1)
        return {"ok": True}

    jid = job_engine.submit_job(
        title="Bahmni Sync: Adama Teaching Hospital (Delivery)",
        module="interop_bahmni",
        worker_func=_dummy_bahmni_sync,
    )
    assert started.wait(timeout=3)

    live_status = get_sync_status()
    assert live_status["is_syncing"] is True
    assert live_status["active_job"] is not None
    assert live_status["active_job"]["id"] == str(jid)
    assert live_status["active_job"]["progress"] == 45
    assert live_status["active_job"]["success_count"] == 8
    assert live_status["checkpoint"]["live_progress"] == 45
    assert "Importing batch 1/2" in live_status["checkpoint"]["message"]
    assert any(j["id"] == str(jid) for j in live_status["recent_jobs"])

    gate.set()
    # Wait briefly for worker thread to mark job completed
    deadline = time.time() + 3.0
    while time.time() < deadline:
        st = job_engine.get_job(str(jid))
        if st and st.get("status") == "completed":
            break
        time.sleep(0.05)

    after_status = get_sync_status()
    assert after_status["is_syncing"] is False
    assert after_status["active_job"] is None
    finished = next((j for j in after_status["recent_jobs"] if j["id"] == str(jid)), None)
    assert finished is not None and finished["status"] == "completed" and finished["progress"] == 100


def test_dhis2_credentials_target_resolution_for_resume():
    from backend.core.database import update_server_connection
    from backend.modules.interop.service import _infer_dhis2_target, get_dhis2_credentials, INTEROP_JOB_MODULES

    init_db()
    update_server_connection(
        system="dhis2_online",
        base_url="https://imnid.mohdigitalhealth.gov.et",
        username="online_user",
        secret="online_pass",
    )
    update_server_connection(
        system="dhis2_offline",
        base_url="http://localhost:8080",
        username="offline_user",
        secret="offline_pass",
    )

    # Default ("dhis2" or "dhis2_online") resolves dhis2_online vault record
    default_creds = get_dhis2_credentials()
    assert default_creds["base_url"] == "https://imnid.mohdigitalhealth.gov.et"
    assert default_creds["username"] == "online_user"
    assert default_creds["system"] == "dhis2_online"

    legacy_alias_creds = get_dhis2_credentials("dhis2")
    assert legacy_alias_creds["base_url"] == "https://imnid.mohdigitalhealth.gov.et"

    offline_creds = get_dhis2_credentials("dhis2_offline")
    assert offline_creds["base_url"] == "http://localhost:8080"
    assert offline_creds["username"] == "offline_user"

    assert _infer_dhis2_target("http://localhost:8080") == "dhis2_offline"
    assert _infer_dhis2_target("https://imnid.mohdigitalhealth.gov.et") == "dhis2_online"
    assert _infer_dhis2_target("https://imnid.mohdigitalhealth.gov.et", explicit_target="offline") == "dhis2_offline"
    assert "interop_resume" in INTEROP_JOB_MODULES


def test_facility_registry_dhis2_and_mfr_sync():
    from backend.modules.interop.facility_registry import (
        delete_facility,
        list_facilities,
        resolve_facility_code,
        resolve_facility_org_unit_id,
        sync_facilities_from_dhis2,
        sync_facilities_from_mfr,
        upsert_facility,
    )

    init_db()
    initial = list_facilities()
    assert len(initial) >= 3

    saved = upsert_facility(name="Hawassa Referral Hospital", code="HRH", dhis2_org_unit_id="ouUidHawassa1", mfr_code="ET-SID-001")
    assert saved["code"] == "HRH"
    assert resolve_facility_code("Hawassa Referral Hospital") == "HRH"
    assert resolve_facility_org_unit_id("HRH") == "ouUidHawassa1"

    class _FakeResp:
        def __init__(self, payload):
            self._p = payload
            self.status_code = 200
        def raise_for_status(self):
            pass
        def json(self):
            return self._p

    dhis2_payload = {
        "organisationUnits": [
            {"id": "ouUidBlackLion", "code": "BLH", "displayName": "Tikur Anbessa Specialized Hospital", "level": 4, "leaf": True}
        ]
    }
    with patch("backend.modules.interop.facility_registry.requests.get", return_value=_FakeResp(dhis2_payload)):
        res_d = sync_facilities_from_dhis2(base_url="https://imnid.mohdigitalhealth.gov.et", username="u", password="p")
    assert res_d["synced"] == 1
    assert resolve_facility_org_unit_id("Tikur Anbessa Specialized Hospital") == "ouUidBlackLion"

    mfr_fhir_bundle = {
        "resourceType": "Bundle",
        "entry": [
            {
                "resource": {
                    "resourceType": "Location",
                    "id": "mfr-loc-99",
                    "name": "Gondar University Hospital",
                    "identifier": [{"value": "MFR-AMH-099"}],
                }
            }
        ],
    }
    with patch("backend.modules.interop.facility_registry.requests.get", return_value=_FakeResp(mfr_fhir_bundle)):
        res_m = sync_facilities_from_mfr(mfr_url="https://mfr-api.moh.gov.et/fhir/Location")
    assert res_m["synced"] == 1
    assert resolve_facility_code("Gondar University Hospital") == "MFR-AMH-099"
    assert delete_facility("HRH") is True


def test_dhis2_mother_neonate_relationship_idempotent():
    client = Dhis2Client("https://dhis2.example.org", "u", "p")
    posted = []

    def _fake_request(method, path, **kwargs):
        if method == "GET" and path == "relationshipTypes.json":
            return {"relationshipTypes": [{"id": "Mym9LgC6uWZ", "displayName": "Mother - Neonate"}]}
        if method == "GET" and path.startswith("tracker/trackedEntities/"):
            if posted:
                return {
                    "relationships": [
                        {
                            "relationshipType": "Mym9LgC6uWZ",
                            "from": {"trackedEntity": {"trackedEntity": "momTei1"}},
                            "to": {"trackedEntity": {"trackedEntity": "neoTei1"}},
                        }
                    ]
                }
            return {"relationships": []}
        if method == "POST" and path == "tracker":
            posted.append(kwargs.get("json"))
            return {"status": "OK"}
        return {}

    with patch.object(client, "_request", side_effect=_fake_request):
        assert client.discover_mother_neonate_relationship_type() == "Mym9LgC6uWZ"
        assert client.link_mother_neonate_relationship(mother_tei="momTei1", neonate_tei="neoTei1") == "created"
        assert client.link_mother_neonate_relationship(mother_tei="momTei1", neonate_tei="neoTei1") == "existing"
    assert len(posted) == 1


def test_watermarks_phi_protection_and_fhir_bundle(tmp_path: Path):
    import os
    from backend.core.database import delete_watermark, get_watermark, list_watermarks, upsert_watermark
    from backend.modules.interop.fhir_bundle import build_fhir_r4_bundle, write_fhir_r4_bundle
    from backend.modules.interop.phi_protection import (
        decrypt_file_to_temp,
        encrypt_file_at_rest,
        get_phi_staging_status,
        is_encrypted_artifact,
        purge_expired_phi_artifacts,
    )

    init_db()
    wm = upsert_watermark(
        system="o3",
        facility_name="Adama Teaching Hospital",
        facility_code="ADMT",
        visit_type="Delivery",
        last_synced_at="2026-12-05T04:00:00+00:00",
        last_job_id="job-wm-1",
        records_synced=25,
    )
    assert wm["records_synced"] == 25
    assert get_watermark("o3", "ADMT", "Delivery")["last_job_id"] == "job-wm-1"
    assert any(w["watermark_key"] == wm["watermark_key"] for w in list_watermarks())
    assert delete_watermark(wm["watermark_key"]) is True

    # PHI Encryption-at-rest + decryption roundtrip + TTL purge
    staging_dir = tmp_path / "exports" / "job_old_1"
    staging_dir.mkdir(parents=True, exist_ok=True)
    csv_file = staging_dir / "patient_export.csv"
    csv_file.write_text("Record ID,first_name\nADMT-001,Tigist\n", encoding="utf-8")

    encrypt_file_at_rest(csv_file)
    assert is_encrypted_artifact(csv_file) is True
    assert b"Tigist" not in csv_file.read_bytes()

    dec = decrypt_file_to_temp(csv_file)
    try:
        assert "Tigist" in dec.read_text(encoding="utf-8")
    finally:
        dec.unlink(missing_ok=True)

    status_before = get_phi_staging_status(tmp_path / "exports")
    assert status_before["encrypted_files"] == 1

    # Backdate mtime by 48h and purge with 24h TTL
    old_ts = time.time() - 48 * 3600
    os.utime(csv_file, (old_ts, old_ts))
    purged = purge_expired_phi_artifacts(exports_dir=tmp_path / "exports", retention_hours=24, preserve_resumable_checkpoint=False)
    assert purged["purged_files"] == 1
    assert not csv_file.exists()

    # Canonical HL7 FHIR R4 Bundle generation
    bundle = build_fhir_r4_bundle(
        [
            {
                "patient_uuid": "pat-nb-1",
                "patient_id": "100234",
                "Record ID": "ADMT-100234",
                "first_name": "Baby",
                "family_name": "Tesfaye",
                "gender": "F",
                "birth_date": "2026-12-01",
                "visit_date": "2026-12-01",
                "Mother Record ID": "ADMT-099111",
                "Birth Weight [LOINC:8339-4]": "3200",
            }
        ],
        facility_name="Adama Teaching Hospital",
        facility_code="ADMT",
        program_name="NICU",
    )
    assert bundle["resourceType"] == "Bundle"
    rtypes = [e["resource"]["resourceType"] for e in bundle["entry"]]
    assert "Organization" in rtypes and "Patient" in rtypes and "RelatedPerson" in rtypes and "Encounter" in rtypes and "Observation" in rtypes
    obs = next(e["resource"] for e in bundle["entry"] if e["resource"]["resourceType"] == "Observation")
    assert obs["valueQuantity"]["value"] == 3200.0
    assert obs["code"]["coding"][0]["code"] == "8339-4"
    out_bundle = write_fhir_r4_bundle(bundle, tmp_path / "fhir_r4_bundle.json")
    assert out_bundle.is_file()


def test_terminology_concept_map_ocl_openhim_envelope_mtls_observability_and_pg_adapter(tmp_path: Path):
    from backend.app import app
    from backend.core.database import _HybridRow, translate_sqlite_sql_to_postgres
    from backend.core.tls import resolve_mtls_cert
    from backend.modules.interop.observability import (
        create_alert_channel,
        delete_alert_channel,
        dispatch_sync_alert,
        get_evaluation_summary,
        record_sync_metric,
        render_prometheus_metrics,
    )
    from backend.modules.interop.terminology import (
        export_fhir_concept_map,
        import_fhir_concept_map,
        lookup_binding_for_codes,
        sync_from_ocl,
    )

    init_db()

    # 1. PostgreSQL SQL translator & hybrid row check
    pg_sql = translate_sqlite_sql_to_postgres("CREATE TABLE t (id INTEGER PRIMARY KEY AUTOINCREMENT, k TEXT) -- ?")
    assert "SERIAL PRIMARY KEY" in pg_sql and "%s" in pg_sql
    hrow = _HybridRow(["id", "name"], [7, "Adama"])
    assert hrow["name"] == "Adama" and hrow[0] == 7

    # 2. Terminology FHIR ConceptMap import/export + OCL sync
    cm = {
        "resourceType": "ConceptMap",
        "group": [
            {
                "source": "http://loinc.org",
                "element": [
                    {
                        "code": "8480-6",
                        "display": "Systolic blood pressure",
                        "target": [
                            {
                                "code": "deSystolicBp",
                                "display": "Systolic BP",
                                "equivalence": "equivalent",
                                "product": [{"property": "programStage", "value": "Vitals"}],
                            }
                        ],
                    }
                ],
            }
        ],
    }
    imp = import_fhir_concept_map(cm)
    assert imp["imported"] == 1
    hit = lookup_binding_for_codes([("http://loinc.org", "8480-6")])
    assert hit is not None and hit["dhis2_data_element_uid"] == "deSystolicBp"
    exported = export_fhir_concept_map()
    assert exported["resourceType"] == "ConceptMap" and len(exported["group"]) >= 1

    class _FakeResp:
        def __init__(self, payload, status_code=200):
            self._p = payload
            self.status_code = status_code
        def raise_for_status(self):
            pass
        def json(self):
            return self._p

    ocl_data = [{"from_source_name": "CIEL", "from_concept_code": "5085", "from_concept_name": "SBP", "to_concept_code": "deSbpUid", "to_concept_name": "SBP"}]
    with patch("backend.modules.interop.terminology.requests.get", return_value=_FakeResp(ocl_data)):
        ocl_res = sync_from_ocl(org="CIEL", source="CIEL")
    assert ocl_res["imported"] == 1

    # 3. mTLS client certificate pair persistence
    cert_pair = resolve_mtls_cert(
        client_cert_pem="-----BEGIN CERTIFICATE-----\nCLIENTCERT\n-----END CERTIFICATE-----",
        client_key_pem="-----BEGIN PRIVATE KEY-----\nCLIENTKEY\n-----END PRIVATE KEY-----",
        system="openhim_test",
    )
    assert isinstance(cert_pair, tuple) and Path(cert_pair[0]).is_file() and Path(cert_pair[1]).is_file()

    # 4. Observability metrics, Prometheus text format, and Webhook alert delivery
    ch = create_alert_channel(name="Test Hook", channel_type="webhook", target="https://hooks.example.org/test")
    with patch("backend.modules.interop.observability.requests.post", return_value=_FakeResp({"ok": True}, 200)) as mock_post:
        record_sync_metric(
            job_id="job-m-1",
            system="Bahmni (OpenMRS 2.x)",
            facility_name="Adama Teaching Hospital",
            visit_type="Delivery",
            status="completed",
            patients_extracted=20,
            transformed_rows=20,
            imported_ok=19,
            row_errors=1,
            relationships_linked=5,
            duration_seconds=4.0,
        )
        alert_res = dispatch_sync_alert(event_type="sync_failure", summary="Test fail", channel_id=ch["id"])
        assert alert_res[0]["ok"] is True
        assert mock_post.called
    summary = get_evaluation_summary()
    assert summary["totals"]["records_imported_ok"] >= 19
    assert summary["totals"]["mother_neonate_relationships_linked"] >= 5
    prom = render_prometheus_metrics()
    assert "imnid_interop_records_imported_total" in prom
    assert "imnid_interop_relationships_linked_total" in prom
    assert delete_alert_channel(ch["id"]) is True

    # 5. Facility-scoped RBAC + OpenHIM Mediator Response Envelope + /metrics endpoint
    client = TestClient(app)
    scoped_op_tok = create_access_token(
        {"id": 201, "username": "adama_op", "role": "operator", "allowed_facilities": ["ADMT"]}
    )
    r_facs = client.get("/api/v1/interop/facilities", headers={"Authorization": f"Bearer {scoped_op_tok}"})
    assert r_facs.status_code == 200
    assert all(f["code"] == "ADMT" for f in r_facs.json()["facilities"])

    r_denied = client.post(
        "/api/v1/interop/bahmni/sync",
        json={
            "facility_name": "Meki Primary Hospital",
            "facility_code": "MKP",
            "visit_type_name": "Delivery",
            "start_date": "2026-01-01",
            "end_date": "2026-01-02",
        },
        headers={"Authorization": f"Bearer {scoped_op_tok}"},
    )
    assert r_denied.status_code == 403

    # OpenHIM official mediator-response+json envelope
    r_env = client.get(
        "/api/v1/interop/analytics",
        headers={
            "Authorization": f"Bearer {scoped_op_tok}",
            "Accept": "application/vnd.openhim.mediator-response+json",
            "X-OpenHIM-TransactionID": "tx-env-001",
        },
    )
    assert r_env.status_code == 200
    assert "application/vnd.openhim.mediator-response+json" in r_env.headers.get("content-type", "")
    env_body = r_env.json()
    assert env_body["x-mediator-urn"] == "urn:mediator:imnid-hub-emr-dhis2-interop"
    assert env_body["status"] == "Successful"
    assert len(env_body["orchestrations"]) == 1

    # Prometheus root /metrics endpoint
    r_prom = client.get("/metrics")
    assert r_prom.status_code == 200
    assert "imnid_interop_active_jobs" in r_prom.text


# ---------------------------------------------------------------------------
# 10. Strict HL7 FHIR R4 Compliance, Validator, LAN Roundtrip & SHR Exchange (v1.3.0)
# ---------------------------------------------------------------------------
def test_strict_fhir_r4_bundle_validation_invariants_and_clinical_resources(tmp_path: Path):
    from backend.modules.interop.fhir_bundle import (
        UUID_RE,
        build_fhir_r4_bundle,
        validate_fhir_r4_bundle,
    )

    bundle = build_fhir_r4_bundle(
        [
            {
                "patient_uuid": "not-a-uuid-123",
                "patient_id": "MRN-5544",
                "Record ID": "ADMT-5544",
                "first_name": "Hanna",
                "family_name": "Bekele",
                "gender": "F",
                "birth_date": "2026-12-01",
                "visit_date": "2026-12-02",
                "Mother Record ID": "ADMT-1100",
                "diagnoses": "Pre-eclampsia | Mild Anemia",
                "medications": "Magnesium Sulfate 4g IV | Oxytocin 10 IU",
                "lab_results": "Hemoglobin: 10.2 g/dL",
                "Birth Weight [LOINC:8339-4]": "3150",
                "Systolic Blood Pressure": "145",
            }
        ],
        facility_name="Adama Teaching Hospital",
        facility_code="ADMT",
        program_name="Delivery",
        bundle_type="transaction",
        actor="test-suite",
    )

    # Strict HL7 FHIR R4 validator must pass with 0 errors
    val = validate_fhir_r4_bundle(bundle)
    assert val["valid"] is True, f"Unexpected FHIR R4 errors: {val['operation_outcome']}"
    assert val["errors"] == 0
    assert val["fhir_version"] == "4.0.1"
    assert "total" not in bundle  # HL7 FHIR R4 invariant bdl-1

    # Verify all 9 resource types + valid RFC 4122 urn:uuid fullUrls + transaction requests
    rtypes = set()
    for entry in bundle["entry"]:
        fu = entry["fullUrl"]
        assert fu.startswith("urn:uuid:")
        assert UUID_RE.match(fu[len("urn:uuid:"):]), f"Non-UUID fullUrl: {fu}"
        assert "request" in entry and entry["request"]["method"] == "POST"
        rtypes.add(entry["resource"]["resourceType"])

    expected_types = {
        "Organization",
        "Patient",
        "RelatedPerson",
        "Encounter",
        "Observation",
        "Condition",
        "MedicationRequest",
        "DiagnosticReport",
        "Provenance",
    }
    assert expected_types.issubset(rtypes)
    assert bundle["meta"]["security"][0]["code"] == "R"

    # Observation has category + UCUM unit + LOINC coding
    bw_obs = next(
        e["resource"]
        for e in bundle["entry"]
        if e["resource"]["resourceType"] == "Observation"
        and "Birth Weight" in (e["resource"]["code"].get("text") or "")
    )
    assert bw_obs["category"][0]["coding"][0]["code"] in ("vital-signs", "survey", "laboratory")
    assert bw_obs["valueQuantity"]["system"] == "http://unitsofmeasure.org"
    assert bw_obs["valueQuantity"]["code"] == "g"
    assert bw_obs["code"]["coding"][0]["code"] == "8339-4"
    assert bw_obs["subject"]["reference"].startswith("urn:uuid:")

    # Negative tests: validator MUST catch every HL7 FHIR R4 violation
    bad_bdl1 = dict(bundle, total=len(bundle["entry"]))
    res_bdl1 = validate_fhir_r4_bundle(bad_bdl1)
    assert res_bdl1["valid"] is False
    assert any("bdl-1" in i["diagnostics"] for i in res_bdl1["operation_outcome"]["issue"])

    bad_uuid = json.loads(json.dumps(bundle))
    bad_uuid["entry"][0]["fullUrl"] = "urn:uuid:org-admt"
    res_uuid = validate_fhir_r4_bundle(bad_uuid)
    assert res_uuid["valid"] is False
    assert any("RFC 4122" in i["diagnostics"] for i in res_uuid["operation_outcome"]["issue"])

    bad_rel_ref = json.loads(json.dumps(bundle))
    pat_entry = next(e for e in bad_rel_ref["entry"] if e["resource"]["resourceType"] == "Patient")
    enc_entry = next(e for e in bad_rel_ref["entry"] if e["resource"]["resourceType"] == "Encounter")
    enc_entry["resource"]["subject"]["reference"] = f"Patient/{pat_entry['resource']['id']}"
    res_rel = validate_fhir_r4_bundle(bad_rel_ref)
    assert res_rel["valid"] is False
    assert any("relative syntax" in i["diagnostics"] for i in res_rel["operation_outcome"]["issue"])

    bad_tx = json.loads(json.dumps(bundle))
    del bad_tx["entry"][0]["request"]
    res_tx = validate_fhir_r4_bundle(bad_tx)
    assert res_tx["valid"] is False
    assert any("bdl-3" in i["diagnostics"] for i in res_tx["operation_outcome"]["issue"])


def test_fhir_r4_lan_roundtrip_ndjson_zip_and_dhis2_json_import_bridge(tmp_path: Path):
    import zipfile
    from backend.modules.interop.fhir_bundle import (
        build_fhir_r4_bundle,
        fhir_bundle_to_export_rows,
        write_fhir_ndjson_zip,
        write_fhir_r4_bundle,
    )
    from backend.modules.interop.service import (
        _emit_dhis2_transform_outputs,
        _resolve_import_input_to_csv,
        _resolve_transform_input_to_csv,
    )

    bundle = build_fhir_r4_bundle(
        [
            {
                "patient_uuid": "11111111-2222-4333-8444-555555555555",
                "patient_id": "MRN-7788",
                "Record ID": "ADMT-7788",
                "first_name": "Mekdes",
                "family_name": "Tadesse",
                "gender": "F",
                "birth_date": "1998-05-10",
                "visit_date": "2026-12-03",
                "Mother Record ID": "ADMT-0099",
                "diagnoses": "Normal Delivery",
                "medications": "Oxytocin 10 IU",
                "lab_results": "HIV: Negative",
                "Birth Weight [LOINC:8339-4]": "3400",
            }
        ],
        facility_name="Adama Teaching Hospital",
        facility_code="ADMT",
        program_name="Delivery",
        bundle_type="transaction",
    )

    # 1. FHIR R4 Bundle -> Structured Rows roundtrip (Step 2 LAN Transform input)
    headers, rows = fhir_bundle_to_export_rows(bundle)
    assert len(rows) == 1
    r0 = rows[0]
    assert r0["Record ID"] == "ADMT-7788"
    assert r0["first_name"] == "Mekdes"
    assert r0["family_name"] == "Tadesse"
    assert r0["Mother Record ID"] == "ADMT-0099"
    assert "Normal Delivery" in r0["diagnoses"]
    assert "Oxytocin" in r0["medications"]
    assert "HIV: Negative" in r0["lab_results"]
    assert r0["Birth Weight [LOINC:8339-4]"] == "3400"

    # 2. Bulk Data NDJSON .zip export
    zip_path = write_fhir_ndjson_zip(bundle, tmp_path / "bulk.ndjson.zip")
    assert zip_path.is_file()
    with zipfile.ZipFile(zip_path, "r") as zf:
        names = set(zf.namelist())
        assert "manifest.json" in names
        assert "Patient.ndjson" in names
        assert "Observation.ndjson" in names
        manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
        assert any(o["type"] == "Patient" and o["count"] == 1 for o in manifest["output"])

    # 3. Service helpers: .fhir.json -> temp CSV for Transform, and .dhis2.json -> temp CSV for Import
    fake_ctx = MagicMock()
    fake_ctx.artifacts = {}
    fhir_file = write_fhir_r4_bundle(bundle, tmp_path / "lan_export.fhir.json")
    resolved_csv, cleanup = _resolve_transform_input_to_csv(fhir_file, fake_ctx)
    try:
        assert resolved_csv.is_file()
        with resolved_csv.open("r", encoding="utf-8-sig") as fh:
            parsed_rows = list(csv.DictReader(fh))
        assert len(parsed_rows) == 1
        assert parsed_rows[0]["Record ID"] == "ADMT-7788"
    finally:
        if cleanup and cleanup.is_file():
            cleanup.unlink()

    dhis2_csv = tmp_path / "transformed.csv"
    dhis2_csv.write_text("Record ID,org_unit,program,visit_date\nADMT-7788,ADMT,Maternal Inpatient Data,2026-12-03\n", encoding="utf-8")
    out_pkg = _emit_dhis2_transform_outputs(
        ctx=fake_ctx,
        csv_path=dhis2_csv,
        out_dir=tmp_path,
        base_stem="transformed",
        output_format="dhis2_json",
    )
    dhis2_json_path = Path(out_pkg["output_file"])
    assert dhis2_json_path.name == "transformed.dhis2.json"
    assert dhis2_json_path.is_file()

    imp_csv, imp_cleanup = _resolve_import_input_to_csv(dhis2_json_path, fake_ctx)
    try:
        with imp_csv.open("r", encoding="utf-8-sig") as fh:
            imp_rows = list(csv.DictReader(fh))
        assert len(imp_rows) == 1
        assert imp_rows[0]["Record ID"] == "ADMT-7788"
    finally:
        if imp_cleanup and imp_cleanup.is_file():
            imp_cleanup.unlink()


def test_fhir_r4_api_endpoints_metadata_validate_push_audit_and_shr_connection(tmp_path: Path):
    from backend.app import app
    from backend.core.connections import test_fhir_server
    from backend.core.database import update_server_connection
    from backend.modules.interop.fhir_bundle import build_fhir_r4_bundle, write_fhir_r4_bundle

    init_db()
    client = TestClient(app)
    op_tok = create_access_token({"id": 1, "username": "fhir_admin", "role": "admin", "allowed_facilities": ["*"]})
    headers = {"Authorization": f"Bearer {op_tok}"}

    # 1. External FHIR URL normalization & CapabilityStatement connection probe
    assert normalize_fhir_base_url("https://hapi.fhir.org/baseR4", external_fhir=True) == "https://hapi.fhir.org/baseR4"
    assert normalize_fhir_base_url("https://shr.moh.gov.et/fhir/", external_fhir=True) == "https://shr.moh.gov.et/fhir"

    class _MockMetaResp:
        status_code = 200
        def json(self):
            return {
                "resourceType": "CapabilityStatement",
                "fhirVersion": "4.0.1",
                "software": {"name": "HAPI FHIR", "version": "6.10"},
                "rest": [{"resource": [{"type": "Patient"}, {"type": "Encounter"}]}],
            }

    with patch("backend.core.connections.requests.get", return_value=_MockMetaResp()):
        probe = test_fhir_server("https://hapi.fhir.org/baseR4")
    assert probe["ok"] is True
    assert probe["details"]["fhirVersion"] == "4.0.1"
    assert probe["details"]["software"] == "HAPI FHIR"

    # 2. GET /api/v1/interop/fhir/metadata (CapabilityStatement)
    r_meta = client.get("/api/v1/interop/fhir/metadata")
    assert r_meta.status_code == 200
    assert "application/fhir+json" in r_meta.headers.get("content-type", "")
    cap = r_meta.json()
    assert cap["resourceType"] == "CapabilityStatement"
    assert cap["fhirVersion"] == "4.0.1"

    # 3. Emit a valid bundle and test /fhir/bundle/latest/info, /latest, /latest/ndjson, and /validate
    valid_bundle = build_fhir_r4_bundle(
        [
            {
                "patient_uuid": "pat-api-1",
                "Record ID": "ADMT-9901",
                "first_name": "Sara",
                "family_name": "Girma",
                "gender": "F",
                "visit_date": "2026-12-04",
                "Birth Weight [LOINC:8339-4]": "3050",
            }
        ],
        facility_name="Adama Teaching Hospital",
        facility_code="ADMT",
        program_name="Delivery",
        bundle_type="collection",
    )
    write_fhir_r4_bundle(valid_bundle, tmp_path / "latest_api.fhir.json")

    r_info = client.get("/api/v1/interop/fhir/bundle/latest/info", headers=headers)
    assert r_info.status_code == 200
    assert r_info.json()["available"] is True
    assert r_info.json()["valid"] is True

    r_dl = client.get("/api/v1/interop/fhir/bundle/latest", headers=headers)
    assert r_dl.status_code == 200
    assert "application/fhir+json" in r_dl.headers.get("content-type", "")

    r_ndjson = client.get("/api/v1/interop/fhir/bundle/latest/ndjson", headers=headers)
    assert r_ndjson.status_code == 200
    assert "application/zip" in r_ndjson.headers.get("content-type", "")

    r_val_ok = client.post("/api/v1/interop/fhir/validate", json={}, headers=headers)
    assert r_val_ok.status_code == 200
    assert r_val_ok.json()["valid"] is True
    assert r_val_ok.json()["operation_outcome"]["resourceType"] == "OperationOutcome"

    r_val_bad = client.post(
        "/api/v1/interop/fhir/validate",
        json={"resourceType": "Bundle", "type": "collection", "total": 1, "entry": []},
        headers=headers,
    )
    assert r_val_bad.status_code == 200
    assert r_val_bad.json()["valid"] is False
    assert r_val_bad.json()["errors"] >= 1

    # 4. POST /api/v1/interop/fhir/push (auto-upgrades collection -> transaction + rejects invalid with 422)
    update_server_connection(
        system="fhir_shr",
        name="FHIR R4 Server / Shared Health Record (SHR)",
        base_url="https://hapi.fhir.org/baseR4",
        username="",
        secret="",
    )
    pushed_payloads: List[Dict[str, Any]] = []

    def _fake_push(self, bundle_payload: Dict[str, Any]):
        pushed_payloads.append(bundle_payload)
        return {"resourceType": "Bundle", "type": "transaction-response", "entry": []}

    with patch.object(FhirR4Client, "post_transaction_bundle", autospec=True, side_effect=_fake_push):
        r_push = client.post("/api/v1/interop/fhir/push", json={}, headers=headers)
    assert r_push.status_code == 200
    assert r_push.json()["status"] == "pushed"
    assert len(pushed_payloads) == 1
    assert pushed_payloads[0]["type"] == "transaction"
    assert all("request" in e for e in pushed_payloads[0]["entry"])

    r_push_bad = client.post(
        "/api/v1/interop/fhir/push",
        json={"resourceType": "Bundle", "type": "transaction", "total": 5, "entry": [{"fullUrl": "urn:uuid:bad", "resource": {"resourceType": "Patient"}}]},
        headers=headers,
    )
    assert r_push_bad.status_code == 422

    # 5. GET /api/v1/interop/fhir/audit-events
    r_audit = client.get("/api/v1/interop/fhir/audit-events?limit=10", headers=headers)
    assert r_audit.status_code == 200
    assert "application/fhir+json" in r_audit.headers.get("content-type", "")
    assert r_audit.json()["resourceType"] == "Bundle"
    assert r_audit.json()["type"] == "collection"


def test_admin_user_management_crud_and_safety_guards():
    from backend.app import app

    init_db()
    client = TestClient(app)
    admin_tok = create_access_token({"id": 1, "username": "admin", "role": "admin", "allowed_facilities": ["*"]})
    op_tok = create_access_token({"id": 2, "username": "op1", "role": "operator", "allowed_facilities": ["ADMT"]})
    admin_headers = {"Authorization": f"Bearer {admin_tok}"}
    op_headers = {"Authorization": f"Bearer {op_tok}"}

    # Non-admin must be blocked
    r_forbid = client.post(
        "/api/auth/users",
        json={"username": "blocked_u", "password": "Password123!", "role": "viewer"},
        headers=op_headers,
    )
    assert r_forbid.status_code == 403

    # Create operator with facility scope
    r_create = client.post(
        "/api/auth/users",
        json={
            "username": "adama_clerk",
            "password": "Password123!",
            "role": "operator",
            "allowed_facilities": ["ADMT", "MKP"],
            "must_change_password": True,
        },
        headers=admin_headers,
    )
    assert r_create.status_code == 200
    created = r_create.json()["user"]
    uid = created["id"]
    assert created["username"] == "adama_clerk"
    assert created["role"] == "operator"
    assert created["allowed_facilities"] == ["ADMT", "MKP"]

    # Update role, facility scope, and password reset
    r_upd = client.put(
        f"/api/auth/users/{uid}",
        json={
            "role": "viewer",
            "allowed_facilities": ["ADMT"],
            "new_password": "NewPassword456!",
            "must_change_password": False,
        },
        headers=admin_headers,
    )
    assert r_upd.status_code == 200
    updated = r_upd.json()["user"]
    assert updated["role"] == "viewer"
    assert updated["allowed_facilities"] == ["ADMT"]
    assert updated["must_change_password"] is False

    # Verify new password works via login
    r_login = client.post("/api/auth/login", json={"username": "adama_clerk", "password": "NewPassword456!"})
    assert r_login.status_code == 200
    assert r_login.json()["user"]["role"] == "viewer"

    # Admin cannot delete their own account
    r_self = client.delete("/api/auth/users/1", headers=admin_headers)
    assert r_self.status_code == 400

    # Delete created account cleanly
    r_del = client.delete(f"/api/auth/users/{uid}", headers=admin_headers)
    assert r_del.status_code == 200
    assert r_del.json()["deleted_id"] == uid


def test_dashboard_sync_analytics_all_pathways_and_newborn_counts():
    from backend.app import app
    from backend.core.database import get_db_connection
    from backend.modules.interop.observability import record_sync_metric

    init_db()
    conn = get_db_connection()
    conn.execute("DELETE FROM jobs")
    conn.execute("DELETE FROM interop_sync_metrics")
    now = datetime.now(timezone.utc).isoformat()

    # 1. O3 Full Sync (in both interop_sync_metrics AND jobs -> must NOT double-count!)
    record_sync_metric(
        job_id="j-o3-full",
        system="OpenMRS 3.x (O3)",
        facility_name="Adama Teaching Hospital",
        visit_type="NICU Admission",
        status="completed",
        imported_ok=15,
        row_errors=1,
        dry_run=False,
    )
    conn.execute(
        """
        INSERT INTO jobs (id, module, action, status, progress, total, success_count, fail_count, message, created_at)
        VALUES
          ('j-o3-full', 'interop_o3', 'OpenMRS 3 Sync (NICU)', 'completed', 100, 16, 15, 1, 'NICU sync', ?),
          ('j-o3-dry', 'interop_o3', '[DRY RUN] OpenMRS 3 Sync (NICU)', 'completed', 100, 50, 50, 0, '[DRY RUN] test', ?),
          ('j-o3-exp', 'interop_o3_export', 'O3 Export NICU', 'completed', 100, 20, 20, 0, 'Export complete (20 patients, NICU, both).', ?),
          ('j-o3-imp', 'interop_o3_import', 'O3 Import NICU', 'completed', 100, 18, 18, 0, 'DHIS2 Import complete (18 synced, 0 errors, Neonatal Care Form).', ?),
          ('j-bah-full', 'interop_bahmni', 'Bahmni Sync Delivery', 'completed', 100, 10, 10, 0, 'Maternal Delivery sync', ?),
          ('j-bah-exp', 'interop_bahmni_export', 'Bahmni Export Neonatal', 'completed', 100, 14, 14, 0, 'Export complete (14 rows, NICU, fhir_json).', ?),
          ('j-sc-1', 'smartcare', 'SmartCare to OpenMRS 3.x Migration (Newborn)', 'completed', 100, 25, 25, 0, 'Migrated 25 newborn records', ?),
          ('j-dhis-sync', 'data_management', 'dhis2_sync_commit', 'completed', 100, 20, 20, 0, 'DHIS2 Sync complete: 20 patients synced (12 newborns, 8 maternal/other), 0 failed.', ?),
          ('j-dhis-dry', 'data_management', 'dhis2_sync_dry_run', 'completed', 100, 99, 99, 0, '[DRY RUN] DHIS2 Sync complete: 99 patients', ?),
          ('j-dhis-imp', 'data_management', 'csv_import_commit', 'completed', 100, 11, 11, 0, 'Imported 11 Neonatal Care Form records', ?),
          ('j-ncf-nid', 'data_management', 'ncf_nid_sync_commit', 'completed', 100, 9, 9, 0, 'NCF-NID sync finished', ?)
        """,
        (now,) * 11,
    )
    conn.commit()
    conn.close()

    client = TestClient(app)
    res = client.get("/api/dashboard/stats")
    assert res.status_code == 200
    sa = res.json()["sync_analytics"]
    by_id = {p["id"]: p for p in sa["pathways"]}

    # O3 Full Sync deduplicated to 15 newborns (dry run of 50 excluded!)
    assert by_id["o3_full_sync"]["newborns"] == 15
    assert by_id["o3_full_sync"]["runs"] == 1
    # O3 Export (20) + Import (18) -> counts 18 imported without double-counting 38!
    assert by_id["o3_export_import"]["newborns"] == 18
    assert by_id["o3_export_import"]["exported_records"] == 20
    assert by_id["o3_export_import"]["imported_records"] == 18
    assert by_id["o3_export_import"]["export_only"] is False
    # Bahmni Full Sync -> 10 maternal, 0 newborns
    assert by_id["bahmni_full_sync"]["newborns"] == 0
    assert by_id["bahmni_full_sync"]["maternal_or_other"] == 10
    # Bahmni LAN Export-only -> 14 newborns flagged export_only=True
    assert by_id["bahmni_export_import"]["newborns"] == 14
    assert by_id["bahmni_export_import"]["export_only"] is True
    # SmartCare -> O3 -> 25 newborns
    assert by_id["smartcare_to_o3"]["newborns"] == 25
    # Offline -> Online DHIS2 Direct Sync -> split 12 newborns + 8 maternal/other (dry-run 99 excluded!)
    assert by_id["dhis2_offline_to_online"]["newborns"] == 12
    assert by_id["dhis2_offline_to_online"]["maternal_or_other"] == 8
    # DHIS2 Tracker Export/Import -> 11 newborns
    assert by_id["dhis2_export_import"]["newborns"] == 11
    # NCF -> NID / REDCap -> 9 newborns
    assert by_id["ncf_nid_redcap"]["newborns"] == 9

    assert sa["totals"]["newborns_synced"] == 15 + 18 + 14 + 25 + 12 + 11 + 9
    assert sa["totals"]["maternal_or_other_synced"] == 10 + 8

    # Verify 4-domain by_source rollup and daily_series breakdown
    src_map = {s["id"]: s for s in sa["by_source"]}
    assert src_map["o3"]["newborns"] == 15 + 18
    assert src_map["o3"]["rejected"] == 1
    assert src_map["bahmni"]["newborns"] == 14
    assert src_map["bahmni"]["maternal_or_other"] == 10
    assert src_map["smartcare"]["newborns"] == 25
    assert src_map["data_management"]["newborns"] == 12 + 11 + 9

    today_iso = now[:10]
    today_row = next(d for d in sa["daily_series"] if d["date"] == today_iso)
    assert today_row["newborns_synced"] == 15 + 18 + 14 + 25 + 12 + 11 + 9
    assert today_row["successful"] == sa["totals"]["successful_records"]
    assert today_row["rejected"] == 1
    assert today_row["by_source"]["o3"]["newborns"] == 33
    assert today_row["by_source"]["data_management"]["newborns"] == 32

    # Verify explicit date-window filtering excludes out-of-window dates and source filter isolates module
    conn = get_db_connection()
    conn.execute(
        """
        INSERT INTO jobs (id, module, action, status, progress, total, success_count, fail_count, message, created_at)
        VALUES ('j-old-sc', 'smartcare', 'SmartCare to OpenMRS 3.x Migration (Newborn)', 'completed', 100, 10, 7, 3,
                'Migration completed. Created: 7, Updated: 0, Rejected: 3, Failed: 0', '2026-01-15T10:00:00+00:00')
        """
    )
    conn.commit()
    conn.close()

    r_jan = client.get("/api/dashboard/stats?start_date=2026-01-14&end_date=2026-01-16&source=smartcare")
    assert r_jan.status_code == 200
    jan_sa = r_jan.json()["sync_analytics"]
    assert jan_sa["totals"]["newborns_synced"] == 7
    assert jan_sa["totals"]["successful_records"] == 7
    assert jan_sa["totals"]["rejected_records"] == 3
    assert len(jan_sa["daily_series"]) == 3
    jan15 = next(d for d in jan_sa["daily_series"] if d["date"] == "2026-01-15")
    assert jan15["newborns_synced"] == 7
    assert jan15["rejected"] == 3
    assert jan15["by_source"]["smartcare"]["rejected"] == 3


def test_incremental_watermark_safety_rules(tmp_path: Path):
    """Ensure 0-record / error runs do not advance watermarks, historical runs cap at end_date,
    stale 0-record watermarks are ignored, and incremental mode never produces start > end."""
    import time as _time
    from backend.core.database import delete_watermark, get_watermark, upsert_watermark
    from backend.modules.interop.service import _post_process_sync_run, _resolve_incremental_start_date

    init_db()

    class _FakeCtx:
        def __init__(self, job_id: str):
            self.job_id = job_id
            self.logs = []
            self.artifacts = {}

        def log(self, msg: str, level: str = "INFO"):
            self.logs.append(msg)

        def is_canceled(self) -> bool:
            return False

    fac_code = "WM_SAFE_TEST"
    vtype = "Delivery"
    existing = get_watermark("bahmni", fac_code, vtype)
    if existing:
        delete_watermark(existing["watermark_key"])

    # 1. Zero-record run must NOT create/advance watermark
    ctx0 = _FakeCtx("job-zero-1")
    _post_process_sync_run(
        ctx=ctx0,
        system_key="bahmni",
        system_label="Bahmni (OpenMRS 2.x)",
        facility_name="Test Facility",
        facility_code=fac_code,
        visit_type_name=vtype,
        dry_run=False,
        incremental=True,
        emit_fhir_bundle=False,
        end_date="2026-12-06",
        work_dir=tmp_path,
        res={"dhis2_import_stats": {"processed": 0, "row_errors": 0}, "transformed_rows": 0},
        run_started_mono=_time.monotonic(),
    )
    assert get_watermark("bahmni", fac_code, vtype) is None

    # 2. Run with row errors must NOT advance watermark
    ctx_err = _FakeCtx("job-err-1")
    _post_process_sync_run(
        ctx=ctx_err,
        system_key="bahmni",
        system_label="Bahmni (OpenMRS 2.x)",
        facility_name="Test Facility",
        facility_code=fac_code,
        visit_type_name=vtype,
        dry_run=False,
        incremental=True,
        emit_fhir_bundle=False,
        end_date="2026-12-02",
        work_dir=tmp_path,
        res={"dhis2_import_stats": {"processed": 5, "row_errors": 1}, "transformed_rows": 5},
        run_started_mono=_time.monotonic(),
    )
    assert get_watermark("bahmni", fac_code, vtype) is None

    # 3. Existing stale 0-record watermark in DB is ignored so unsynced records are synced
    upsert_watermark(
        system="bahmni",
        facility_name="Test Facility",
        facility_code=fac_code,
        visit_type=vtype,
        last_synced_at="2026-12-06T17:54:00+00:00",
        last_job_id="legacy-zero-job",
        records_synced=0,
    )
    ctx_res0 = _FakeCtx("job-res-0")
    eff_start, wm_iso = _resolve_incremental_start_date(
        system="bahmni",
        facility_name="Test Facility",
        facility_code=fac_code,
        visit_type_name=vtype,
        start_date="2026-11-01",
        end_date="2026-12-06",
        incremental=True,
        ctx=ctx_res0,
    )
    assert eff_start == "2026-11-01"
    assert wm_iso is None

    # 4. Clean historical sync ending 2026-12-02 advances watermark to 2026-12-02 (not today's clock)
    ctx_ok = _FakeCtx("job-ok-1")
    _post_process_sync_run(
        ctx=ctx_ok,
        system_key="bahmni",
        system_label="Bahmni (OpenMRS 2.x)",
        facility_name="Test Facility",
        facility_code=fac_code,
        visit_type_name=vtype,
        dry_run=False,
        incremental=False,
        emit_fhir_bundle=False,
        end_date="2026-12-02",
        work_dir=tmp_path,
        res={"dhis2_import_stats": {"processed": 12, "row_errors": 0}, "transformed_rows": 12},
        run_started_mono=_time.monotonic(),
    )
    wm_after = get_watermark("bahmni", fac_code, vtype)
    assert wm_after is not None
    assert wm_after["records_synced"] == 12
    assert wm_after["last_synced_at"].startswith("2026-12-02")

    # 5. Next incremental run up to 2026-12-06 resumes from 2026-12-01 (1-day overlap)
    eff_next, _ = _resolve_incremental_start_date(
        system="bahmni",
        facility_name="Test Facility",
        facility_code=fac_code,
        visit_type_name=vtype,
        start_date="2026-11-01",
        end_date="2026-12-06",
        incremental=True,
        ctx=_FakeCtx("job-inc-next"),
    )
    assert eff_next == "2026-12-01"

    # 6. Incremental run with earlier historical end_date (2026-11-15) keeps requested start_date (no inverted range)
    eff_hist, _ = _resolve_incremental_start_date(
        system="bahmni",
        facility_name="Test Facility",
        facility_code=fac_code,
        visit_type_name=vtype,
        start_date="2026-11-01",
        end_date="2026-11-15",
        incremental=True,
        ctx=_FakeCtx("job-inc-hist"),
    )
    assert eff_hist == "2026-11-01"

    # 7. Historical backfill ending 2026-10-15 must NOT regress watermark backward from 2026-12-02
    _post_process_sync_run(
        ctx=_FakeCtx("job-backfill"),
        system_key="bahmni",
        system_label="Bahmni (OpenMRS 2.x)",
        facility_name="Test Facility",
        facility_code=fac_code,
        visit_type_name=vtype,
        dry_run=False,
        incremental=False,
        emit_fhir_bundle=False,
        end_date="2026-10-15",
        work_dir=tmp_path,
        res={"dhis2_import_stats": {"processed": 4, "row_errors": 0}, "transformed_rows": 4},
        run_started_mono=_time.monotonic(),
    )
    wm_preserved = get_watermark("bahmni", fac_code, vtype)
    assert wm_preserved["last_synced_at"].startswith("2026-12-02")


def test_openmrs_client_pagination_next_link_401_relogin_and_tz_padding():
    """Verify OpenMRS ApiClient follows links[rel=next] regardless of server maxResultsAbsolute,
    auto-reauthenticates once on 401 session expiry, and pads get_visits dates by +/-1 day."""
    omrs = ApiClient("https://emr.example.org/openmrs/spa", "admin", "secret")
    assert omrs.base_url == "https://emr.example.org/openmrs/ws/rest/v1"

    # 1. Server returns 25 rows (< 100) with a rel=next link -> must follow link!
    pages_called: List[str] = []

    def _fake_get_json(url: str, params=None):
        pages_called.append(url)
        if "startIndex=25" in url:
            return {"results": [{"uuid": f"v-{i}"} for i in range(25, 35)], "links": []}
        return {
            "results": [{"uuid": f"v-{i}"} for i in range(25)],
            "links": [{"rel": "next", "uri": "http://internal-proxy:8080/openmrs/ws/rest/v1/visit?startIndex=25&limit=25"}],
        }

    with patch.object(omrs, "get_json", side_effect=_fake_get_json):
        all_rows = omrs.get_all_results(f"{omrs.base_url}/visit")
    assert len(all_rows) == 35
    assert len(pages_called) == 2
    # Must rebase internal proxy host/http back onto client's HTTPS base_url
    assert pages_called[1].startswith("https://emr.example.org/")

    # 2. get_visits pads fromStartDate by -1 day and toStartDate by +1 day for UTC+3 safety
    seen_params = []

    def _fake_params_fetch(url, params, limit=100):
        seen_params.append(dict(params))
        return []

    with patch.object(omrs, "get_all_results_by_params", side_effect=_fake_params_fetch):
        omrs.get_visits(visit_start_date="2026-12-05", visit_end_date="2026-12-06", visit_type_uuid="vt-1")
    assert seen_params[0]["fromStartDate"].startswith("2026-12-04")
    assert seen_params[0]["toStartDate"].startswith("2026-12-07")

    # 3. Single 401 auto-relogin retry succeeds cleanly
    class _Resp:
        def __init__(self, status_code, payload=None):
            self.status_code = status_code
            self._payload = payload if payload is not None else {}
            self.url = f"{omrs.base_url}/visit"
            self.text = ""
            self.content = b"{}"
            self.headers = {"content-type": "application/json"}

        def json(self):
            return self._payload

        def raise_for_status(self):
            if self.status_code >= 400:
                import requests
                raise requests.HTTPError(response=self)

    calls = {"n": 0}

    def _fake_session_get(url, **kwargs):
        calls["n"] += 1
        if calls["n"] == 1:
            return _Resp(401)
        return _Resp(200, {"results": [{"uuid": "ok-after-relogin"}]})

    relogin_called = {"n": 0}

    def _fake_login_session():
        relogin_called["n"] += 1
        omrs.session_ok = True
        return True

    omrs.session_ok = True
    with patch.object(omrs.session, "get", side_effect=_fake_session_get), patch.object(
        omrs, "login_session", side_effect=_fake_login_session
    ):
        res = omrs.get_json(f"{omrs.base_url}/visit")
    assert res == {"results": [{"uuid": "ok-after-relogin"}]}
    assert relogin_called["n"] == 1
    assert calls["n"] == 2


def test_dhis2_client_batch_chunking_pagination_non_json_and_normalizers():
    """Verify DHIS2 batch search chunks >40 IDs, paginates >50 results, rejects HTML 200s,
    and normalizes units/AM-PM times accurately."""
    from backend.modules.interop.clients.dhis2_client import normalize_numeric_value, normalize_time_value

    assert normalize_numeric_value("3.5 kg", False) == "3.5"
    assert normalize_numeric_value("3.5 kg", True) == "3"
    assert normalize_numeric_value("3200 g", True) == "3200"
    assert normalize_time_value("2:30 PM") == "14:30"
    assert normalize_time_value("12:05 AM") == "00:05"
    assert normalize_time_value("12:15 PM") == "12:15"

    client = Dhis2Client("https://dhis2.example.org", "u", "p")

    # Non-JSON HTTP 200 HTML login page must raise Dhis2RequestError
    class _HtmlResp:
        status_code = 200
        text = "<html><body>DHIS2 Login</body></html>"
        content = b"<html><body>DHIS2 Login</body></html>"
        headers = {"content-type": "text/html"}

        def json(self):
            raise ValueError("not json")

    with patch.object(client.session, "request", return_value=_HtmlResp()):
        with pytest.raises(Dhis2RequestError):
            client._request("GET", "me.json")

    # Batch search with 85 unique IDs must chunk into 3 calls (40, 40, 5) and paginate pages!
    batch_calls = []

    def _fake_batch_req(method, path, params=None, **kwargs):
        batch_calls.append(dict(params or {}))
        filt = str((params or {}).get("filter") or "")
        ids_part = filt.split(":IN:", 1)[1] if ":IN:" in filt else ""
        ids = [x for x in ids_part.split(";") if x]
        assert len(ids) <= 40
        assert not ("orgUnit" in (params or {}) and (params or {}).get("orgUnitMode") == "ACCESSIBLE")
        page = int((params or {}).get("page") or 1)
        if page == 1 and len(ids) == 40:
            # Simulate server returning page 1 of 2 (20 items) then page 2 (20 items)
            return {
                "trackedEntities": [
                    {"trackedEntity": f"tei-{uid}", "attributes": [{"attribute": "attrRec", "value": uid}]}
                    for uid in ids[:20]
                ],
                "page": 1,
                "pageCount": 2,
                "total": 40,
            }
        subset = ids[20:] if page == 2 else ids
        return {
            "trackedEntities": [
                {"trackedEntity": f"tei-{uid}", "attributes": [{"attribute": "attrRec", "value": uid}]}
                for uid in subset
            ],
            "page": page,
            "pageCount": page,
        }

    unique_ids = [f"ADMT-{i:04d}" for i in range(85)]
    with patch.object(client, "_request", side_effect=_fake_batch_req):
        found = client.search_tracked_entities_batch(
            program_uid="prog1",
            org_unit_id="ou1",
            record_attribute_id="attrRec",
            record_ids=unique_ids,
        )
    assert len(found) == 85
    assert "ADMT-0084" in found


def test_o3_mapping_stage_normalization_preserves_all_headers():
    """Verify read_mapping_fields normalizes O3 stage names (e.g. NICU Admission Careform -> NICU Admission)
    so zero O3 mapped fields are silently dropped during DHIS2 import."""
    from backend.modules.interop.transform.mapping import read_dictionary_fields, read_mapping_fields

    for prog in (MATERNAL_PROGRAM, NEONATAL_PROGRAM):
        ctx = build_pipeline_context(system="o3", program_value=prog)
        cfg = build_program_configs(pipeline_ctx=ctx)[prog]
        stage_names_lower = {s.lower() for s in cfg.stages.keys()}
        dict_fields = read_dictionary_fields(ctx.dictionary_path, prog, normalize_o3_stages=True)
        fields = read_mapping_fields(ctx.mapping_path, dict_fields, allow_unlisted_text=True)
        mapped_stages = {f.stage_name for f in fields if f.stage_name and f.stage_name.lower() != "tracked entity attributes"}
        unmatched = [s for s in mapped_stages if s.lower() not in stage_names_lower]
        assert unmatched == [], f"Unmatched O3 stages for {prog}: {unmatched}"


def test_storage_and_value_mapping_security_and_data_dir_listing(tmp_path: Path):
    """Verify resolve_export_file blocks repo/CWD reads & wildcards, and value mappings sandbox paths
    while listing saved CSVs under mappings_storage_dir."""
    from backend.core.storage import resolve_export_file
    from backend.modules.interop.service import (
        get_available_mapping_files,
        get_value_mappings,
        restore_value_mapping_backup,
        save_value_mappings,
    )

    # Storage must NEVER return files outside exports_dir/registered dirs or match wildcards
    assert resolve_export_file("pyproject.toml") is None
    assert resolve_export_file("*") is None
    assert resolve_export_file("../imnid.db") is None

    # Value mapping path traversal must be rejected
    with pytest.raises(ValueError):
        get_value_mappings("bahmni", "maternal", custom_path="/etc/passwd")
    with pytest.raises(ValueError):
        save_value_mappings("bahmni", "maternal", [], custom_filename="../../escape.csv")
    with pytest.raises(ValueError):
        restore_value_mapping_backup("bahmni", "maternal", "EMR-DHIS2 Tracker Neonatal Value Mappings.20260101.csv")

    # Saving a value mapping CSV makes it discoverable via get_available_mapping_files()
    saved = save_value_mappings(
        "bahmni",
        "maternal",
        [{"program": MATERNAL_PROGRAM, "target_header": "Vitals :: Temp", "source_value": "Normal", "dhis2_value": "NORMAL", "transform": ""}],
    )
    assert Path(saved["file_path"]).is_file()
    avail = get_available_mapping_files()
    assert any(Path(f["path"]).resolve() == Path(saved["file_path"]).resolve() for f in avail)


def test_fhir_bundle_multivisit_dedup_twins_leading_zeros_and_chunking():
    """Verify multi-visit deduplication of Patient fullUrl, unique twin RelatedPerson keys,
    leading-zero string preservation, facility-code org_unit roundtrip, and chunking."""
    from backend.modules.interop.fhir_bundle import (
        build_fhir_r4_bundle,
        chunk_fhir_transaction_bundle,
        fhir_bundle_to_export_rows,
        validate_fhir_r4_bundle,
    )

    rows = [
        # Multi-visit patient (2 visits, same patient_uuid)
        {
            "patient_uuid": "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee",
            "patient_id": "000123",
            "Record ID": "ADMT-000123",
            "first_name": "Sara",
            "gender": "F",
            "visit_date": "2026-12-01",
            "Mother Record ID": "ADMT-M001",
            "Ward Code": "0042",
            "Maternal Weight": "62.5",
        },
        {
            "patient_uuid": "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee",
            "patient_id": "000123",
            "Record ID": "ADMT-000123",
            "first_name": "Sara",
            "gender": "F",
            "visit_date": "2026-12-04",
            "Mother Record ID": "ADMT-M001",
            "Ward Code": "0042",
            "Maternal Weight": "63.0",
        },
        # Twin sibling sharing the SAME Mother Record ID
        {
            "patient_uuid": "11111111-2222-4333-8444-666666666666",
            "patient_id": "000124",
            "Record ID": "ADMT-000124",
            "first_name": "Twin B",
            "gender": "M",
            "visit_date": "2026-12-01",
            "Mother Record ID": "ADMT-M001",
        },
    ]
    bundle = build_fhir_r4_bundle(rows, facility_name="Adama Teaching Hospital", facility_code="ADMT", program_name="NICU")
    val = validate_fhir_r4_bundle(bundle)
    assert val["valid"] is True, f"Bundle errors: {val['operation_outcome']}"
    assert val["resource_counts"]["Patient"] == 2
    assert val["resource_counts"]["Encounter"] == 3
    assert val["resource_counts"]["RelatedPerson"] == 2

    # Twin RelatedPerson entries must have distinct ifNoneExist keys
    rp_reqs = [e["request"]["ifNoneExist"] for e in bundle["entry"] if e["resource"]["resourceType"] == "RelatedPerson"]
    assert len(set(rp_reqs)) == 2

    # Leading-zero string "0042" stays valueString; Maternal Weight gets kg unit
    ward_obs = next(e["resource"] for e in bundle["entry"] if e["resource"]["resourceType"] == "Observation" and e["resource"]["code"]["text"] == "Ward Code")
    assert ward_obs.get("valueString") == "0042"
    wt_obs = next(e["resource"] for e in bundle["entry"] if e["resource"]["resourceType"] == "Observation" and e["resource"]["code"]["text"] == "Maternal Weight")
    assert wt_obs["valueQuantity"]["code"] == "kg"

    # Roundtrip preserves facility code ("ADMT"), multi-visit rows (3 encounters), and Mother Record ID
    _hdrs, rt_rows = fhir_bundle_to_export_rows(bundle)
    assert len(rt_rows) == 3
    assert all(r["org_unit"] == "ADMT" for r in rt_rows)
    assert all(r["Mother Record ID"] == "ADMT-M001" for r in rt_rows)

    # Chunking splits 3 patients with max_patients=1 into 2 self-contained valid sub-bundles (2 unique patients)
    chunks = chunk_fhir_transaction_bundle(bundle, max_patients=1)
    assert len(chunks) == 2
    for ch in chunks:
        assert validate_fhir_r4_bundle(ch)["valid"] is True


def test_scheduler_posix_dom_dow_or_and_push_fhir_shr_and_sql_prometheus():
    """Verify POSIX DOM/DOW OR semantics, push_fhir_shr persistence, and SQL Prometheus aggregation."""
    from backend.modules.interop.observability import record_sync_metric, render_prometheus_metrics

    # 2026-12-07 is a Monday (cron_dow = 1), day = 7
    # 2026-12-15 is a Tuesday (cron_dow = 2), day = 15
    # Expression "0 2 15 * 1" restricts BOTH DOM (15) and DOW (Mon=1) -> POSIX OR: matches BOTH dates!
    mon_7 = datetime(2026, 12, 7, 2, 0, tzinfo=timezone.utc)
    tue_15 = datetime(2026, 12, 15, 2, 0, tzinfo=timezone.utc)
    tue_8 = datetime(2026, 12, 8, 2, 0, tzinfo=timezone.utc)
    assert cron_matches("0 2 15 * 1", mon_7) is True
    assert cron_matches("0 2 15 * 1", tue_15) is True
    assert cron_matches("0 2 15 * 1", tue_8) is False
    assert cron_matches("0 2 * DEC MON", mon_7) is True

    init_db()
    sched = create_schedule(
        name="SHR Auto Push",
        system="bahmni",
        facility_name="Adama Teaching Hospital",
        visit_type_name="Delivery",
        cron_expr="0 3 * * *",
        lookback_days=0,
        emit_fhir_bundle=True,
        push_fhir_shr=True,
    )
    assert sched["lookback_days"] == 0
    assert sched["push_fhir_shr"] is True
    assert delete_schedule(sched["id"]) is True

    # SQL Prometheus aggregation handles special characters cleanly
    record_sync_metric(
        job_id="prom-sql-test",
        system="Bahmni",
        facility_name="Adama\r\nHospital",
        visit_type="Delivery",
        status="completed",
        patients_extracted=10,
        imported_ok=10,
    )
    prom_text = render_prometheus_metrics()
    assert "\r" not in prom_text
    assert 'facility="Adama  Hospital"' in prom_text


def test_o3_dhis2_migrated_facilities_use_1000_prefix_only_in_o3_without_affecting_others(tmp_path):
    """
    Verify all 90 facilities from the 3 DHIS2 Excel sheets resolve against metadata.json,
    use <FacilityCode>1000<MRN> exclusively in OpenMRS 3 (leaving other O3 facilities and
    Bahmni untouched at <FacilityCode>0000<MRN>), and preserve Mother Record ID + MRN extraction.
    """
    import csv
    import json
    from pathlib import Path
    from backend.modules.interop.config import FACILITY_CODES as SHARED_FACILITY_CODES
    from backend.modules.interop.o3app.config import (
        FACILITY_CODES as O3_FACILITY_CODES,
        MATERNAL_PROGRAM,
        NEONATAL_PROGRAM,
        O3_DHIS2_MIGRATED_FACILITY_CODES,
        is_o3_dhis2_migrated_facility,
    )
    from backend.modules.interop.o3app.export.extractors import (
        build_record_id as build_o3_record_id,
        clean_mrn_identifier as clean_o3_mrn,
    )
    from backend.modules.interop.export.extractors import (
        build_record_id as build_bahmni_record_id,
        clean_mrn_identifier as clean_bahmni_mrn,
    )
    from backend.modules.interop.o3app.extract import write_o3_patients_csv
    from backend.modules.interop.o3app.schemas import FormRegistry
    from backend.modules.interop.transform.pipeline import transform_rows

    meta = json.loads(
        (Path(__file__).resolve().parent / "Resources" / "metadata.json").read_text(encoding="utf-8")
    )
    meta_ou_codes = {str(o.get("code") or "").strip() for o in meta.get("organisationUnits", []) if o.get("code")}

    assert len(O3_DHIS2_MIGRATED_FACILITY_CODES) == 90
    for code in O3_DHIS2_MIGRATED_FACILITY_CODES:
        assert code in meta_ou_codes, f"{code} missing in metadata.json organisationUnits"
        assert code in O3_FACILITY_CODES.values(), f"{code} missing in o3app FACILITY_CODES"
        assert code in SHARED_FACILITY_CODES.values(), f"{code} missing in shared FACILITY_CODES"

    # Representatives from all 3 sheets use 1000+MRN in O3 (case-insensitive code check)
    assert build_o3_record_id("APH", "000001") == "APH1000000001"
    assert build_o3_record_id("HsPH", "42") == "HsPH1000000042"
    assert build_o3_record_id("hsph", "42") == "hsph1000000042"
    assert build_o3_record_id("AZ", "000001-5") == "AZ1000000001"
    assert build_o3_record_id("AGH", "293276") == "AGH1000293276"
    assert build_o3_record_id("DMBPH", "123456") == "DMBPH1000123456"
    assert build_o3_record_id("SDHMPH", "000099") == "SDHMPH1000000099"
    assert build_o3_record_id("ADBTPH", "7") == "ADBTPH1000000007"

    # Non-migrated O3 facilities MUST remain 0000+MRN
    for non_migrated in ("ADMT", "BRM", "UOGRH", "AMU"):
        assert is_o3_dhis2_migrated_facility(non_migrated) is False
        assert build_o3_record_id(non_migrated, "000001") == f"{non_migrated}0000000001"

    # Bahmni pipeline MUST remain 0000+MRN even for AZ / APH / DMBPH
    assert build_bahmni_record_id("AZ", "000001") == "AZ0000000001"
    assert build_bahmni_record_id("DMBPH", "123456") == "DMBPH0000123456"

    # Roundtrip MRN extraction handles both 0000 and 1000 prefixes cleanly
    assert clean_o3_mrn("AZ1000000001") == "000001"
    assert clean_o3_mrn("DMBPH1000293276") == "293276"
    assert clean_o3_mrn("ADMT0000000001") == "000001"
    assert clean_bahmni_mrn("AZ1000000001") == "000001"
    assert build_o3_record_id("AZ", "AZ1000000001") == "AZ1000000001"
    assert build_o3_record_id("AZ", "AZ0000000001") == "AZ1000000001"

    # End-to-end write_o3_patients_csv (including Mother Record ID) + transform isolation
    class _StubO3Api:
        def get_patient_identifiers(self, uuid):
            if uuid == "baby-1":
                return [{"identifier": "000042-5", "identifierType": {"name": "MRN"}, "preferred": True}]
            if uuid == "mom-1":
                return [{"identifier": "000015", "identifierType": {"name": "MRN"}, "preferred": True}]
            return []

        def get_patient_person(self, uuid):
            return {"gender": "F", "age": 0, "birthdate": "2026-12-01", "preferredName": {"givenName": "Baby", "familyName": "Test"}, "preferredAddress": {}}

        def get_patient_encounters(self, uuid):
            return []

        def get_patient_orders(self, uuid):
            return []

        def get_patient_relationships(self, uuid):
            if uuid == "baby-1":
                return [{"personA": {"uuid": "mom-1"}, "personB": {"uuid": "baby-1"}, "relationshipType": {"aIsToB": "Parent", "bIsToA": "Child"}}]
            return []

        def get_patient_obs(self, uuid):
            if uuid == "baby-1":
                return [{
                    "concept": {"display": "Birth Weight n"},
                    "value": "3100",
                    "form": {"display": "NICU Admission Careform"},
                    "encounter": {"encounterType": {"display": "NICU Admission"}, "form": {"display": "NICU Admission Careform"}},
                }]
            return []

    out_migrated = tmp_path / "o3_az.csv"
    write_o3_patients_csv(
        api=_StubO3Api(),
        registry=FormRegistry([]),
        patients=[("baby-1", "000042 - Baby Test", "2026-12-02", None)],
        output_filename=out_migrated,
        org_unit_code="AZ",
        program_value=NEONATAL_PROGRAM,
        fetch_concurrency=1,
    )
    with out_migrated.open("r", encoding="utf-8") as fh:
        rows_az = list(csv.DictReader(fh))
    assert len(rows_az) == 1
    assert rows_az[0]["Record ID"] == "AZ1000000042"
    assert rows_az[0]["Mother Record ID"] == "AZ1000000015"
    assert rows_az[0]["patient_id"] == "000042"

    out_regular = tmp_path / "o3_admt.csv"
    write_o3_patients_csv(
        api=_StubO3Api(),
        registry=FormRegistry([]),
        patients=[("baby-1", "000042 - Baby Test", "2026-12-02", None)],
        output_filename=out_regular,
        org_unit_code="ADMT",
        program_value=NEONATAL_PROGRAM,
        fetch_concurrency=1,
    )
    with out_regular.open("r", encoding="utf-8") as fh:
        rows_admt = list(csv.DictReader(fh))
    assert len(rows_admt) == 1
    assert rows_admt[0]["Record ID"] == "ADMT0000000042"
    assert rows_admt[0]["Mother Record ID"] == "ADMT0000000015"

    # Legacy O3 CSV with AZ0000000042 is upgraded by O3 transform_rows, while Bahmni transform leaves AZ0000000042 intact
    legacy_csv = tmp_path / "legacy_o3_az.csv"
    legacy_csv.write_text(
        "patient_uuid,patient_display,patient_id,org_unit,Record ID,Mother Record ID,program,gender,age,birth_date,visit_date,Birth Weight n [NICU Admission Careform]\n"
        f"baby-1,000042 - Baby,000042,AZ,AZ0000000042,AZ0000000015,{NEONATAL_PROGRAM},F,0,2026-12-01,2026-12-02,3100\n",
        encoding="utf-8",
    )
    o3_transformed = tmp_path / "o3_transformed.csv"
    transform_rows(legacy_csv, o3_transformed, pipeline_ctx=build_pipeline_context(system="o3", program_value=NEONATAL_PROGRAM))
    with o3_transformed.open("r", encoding="utf-8") as fh:
        tr_o3 = list(csv.DictReader(fh))
    assert tr_o3[0]["Record ID"] == "AZ1000000042"
    assert tr_o3[0]["Mother Record ID"] == "AZ1000000015"

    bahmni_transformed = tmp_path / "bahmni_transformed.csv"
    transform_rows(legacy_csv, bahmni_transformed, pipeline_ctx=build_pipeline_context(system="bahmni", program_value=NEONATAL_PROGRAM))
    with bahmni_transformed.open("r", encoding="utf-8") as fh:
        tr_bahmni = list(csv.DictReader(fh))
    assert tr_bahmni[0]["Record ID"] == "AZ0000000042"
    assert tr_bahmni[0]["Mother Record ID"] == "AZ0000000015"


def test_learning_site_catalog_and_neonatal_target_validation():
    from backend.app import app
    from backend.modules.interop.config import (
        FACILITY_CODES as SHARED_CODES,
        LEARNING_SITE_FACILITY_CODES,
        is_learning_site_facility,
        is_neonatal_visit_type,
        validate_neonatal_target_for_run,
    )
    from backend.modules.interop.o3app.config import (
        FACILITY_CODES as O3_CODES,
        LEARNING_SITE_FACILITY_CODES as O3_LEARNING_CODES,
    )

    assert len(LEARNING_SITE_FACILITY_CODES) == 20
    assert LEARNING_SITE_FACILITY_CODES == O3_LEARNING_CODES
    assert SHARED_CODES.get("Jigjiga University Sultana Shake Hassen Yebere Comprehensive Specialized Hospital") == "JJU"
    assert O3_CODES.get("Jigjiga University Sultana Shake Hassen Yebere Comprehensive Specialized Hospital") == "JJU"

    expected_20 = {
        "DUB", "MKP", "ADMT", "BT", "OLC", "TUL", "ADR", "KRM", "JJU", "HWS",
        "APH", "HsPH", "MKG", "ARH", "DOR", "DNG", "FLG", "IJB", "MRW", "ASYT",
    }
    assert LEARNING_SITE_FACILITY_CODES == expected_20

    for code in expected_20:
        assert is_learning_site_facility(facility_code=code) is True

    # Sheet aliases resolve even without code
    for alias in (
        "Adama Hospital Medical College",
        "Olenciti hospital",
        "Jijiga referral hospital",
        "Dangela PH",
        "Merawi PH",
        "Karamara",
        "Hawassa university comprehensive specialized hospital",
    ):
        assert is_learning_site_facility(facility_name=alias) is True

    # Non-learning Platform / regular facilities must NOT qualify
    for non_code, non_name in (
        ("BRM", "Boru Meda GH"),
        ("UOGRH", "University Of Gondar Referral Hospital"),
        ("AZ", "Addis Zemen  PH"),
        ("DSE", "Dessie CSH"),
    ):
        assert is_learning_site_facility(facility_code=non_code, facility_name=non_name) is False

    assert is_neonatal_visit_type("NICU") is True
    assert is_neonatal_visit_type("Neonatal Care") is True
    assert is_neonatal_visit_type("NCU Admission") is True
    assert is_neonatal_visit_type("Delivery") is False

    assert validate_neonatal_target_for_run("ncf", "BRM", "Boru Meda GH", "Delivery") == "ncf"
    assert validate_neonatal_target_for_run("nid", "ADMT", "Adama Teaching Hospital", "NICU") == "nid"

    with pytest.raises(ValueError, match="Learning Site"):
        validate_neonatal_target_for_run("nid", "BRM", "Boru Meda GH", "NICU")

    with pytest.raises(ValueError, match="NICU"):
        validate_neonatal_target_for_run("nid", "ADMT", "Adama Teaching Hospital", "Delivery")

    init_db()
    viewer_tok = create_access_token({"id": 99, "username": "viewer_ls", "role": "viewer"})
    client = TestClient(app)
    r = client.get("/api/v1/interop/facilities", headers={"Authorization": f"Bearer {viewer_tok}"})
    assert r.status_code == 200
    fac_by_code = {f["code"]: f for f in r.json()["facilities"]}
    assert fac_by_code["ADMT"]["is_learning_site"] is True
    assert fac_by_code["MKG"]["is_learning_site"] is True
    assert fac_by_code["JJU"]["is_learning_site"] is True
    assert fac_by_code["BRM"]["is_learning_site"] is False


def test_emr_to_nid_bahmni_and_o3_pipeline_worker(tmp_path: Path, monkeypatch):
    from backend.core.database import get_watermark
    from backend.core.jobs.engine import JobContext
    from backend.modules.data_management import ncf_nid_sync
    from backend.modules.interop import service as interop_svc

    init_db()

    sync_calls = []

    class _FakeNcfClient:
        def __init__(self, server, username, password):
            self.server = server
            self.session = type("_Sess", (), {"verify": True})()

        def get(self, path, params=None):
            if path == "organisationUnits.json":
                filt = (params or {}).get("filter", "")
                if "ADMT" in filt:
                    return {"organisationUnits": [{"id": "CfL31DPU5Eb", "code": "ADMT", "name": "Adama Teaching Hospital"}]}
                if "MKG" in filt:
                    return {"organisationUnits": [{"id": "xKpOsRLDIsG", "code": "MKG", "name": "Mekelle General Hospital"}]}
                return {"organisationUnits": []}
            return {}

    def _fake_ncf_nid_sync_all(client, ou=None, tei_uid=None, start_date=None, end_date=None, dry_run=False, progress_callback=None, stop_check=None):
        sync_calls.append({"server": client.server, "ou": ou, "start_date": start_date, "end_date": end_date, "dry_run": dry_run})
        if progress_callback:
            progress_callback(100, "Done", {"created": 2, "updated": 1, "skipped": 0, "errors": 0})
        return {"created": 2, "updated": 1, "skipped": 0, "errors": 0, "total": 3}

    monkeypatch.setattr(ncf_nid_sync, "DHIS2Client", _FakeNcfClient)
    monkeypatch.setattr(ncf_nid_sync, "sync_all", _fake_ncf_nid_sync_all)

    def _ok_stage1_bahmni(**kwargs):
        return {
            "status": "completed",
            "patients_extracted": 3,
            "transformed_rows": 3,
            "dhis2_import_stats": {"processed": 3, "row_errors": 0, "unsynced_values": 0, "relationships_linked": 0},
        }

    def _ok_stage1_o3(**kwargs):
        return {
            "status": "completed",
            "patients_extracted": 2,
            "transformed_rows": 2,
            "dhis2_import_stats": {"processed": 2, "row_errors": 0, "unsynced_values": 0, "relationships_linked": 0},
        }

    monkeypatch.setattr(interop_svc, "run_bahmni_sync", _ok_stage1_bahmni)
    monkeypatch.setattr(interop_svc, "run_o3_sync", _ok_stage1_o3)

    # 1. Bahmni EMR -> NID happy path
    ctx_b = JobContext("job_b_nid_1", "interop_bahmni", "sync")
    out_b = interop_svc.run_bahmni_pipeline_worker(
        ctx=ctx_b,
        emr_base_url="https://bahmni.local/openmrs",
        emr_username="u",
        emr_password="p",
        facility_name="Adama Teaching Hospital",
        facility_code="ADMT",
        visit_type_name="NICU",
        start_date="2026-10-01",
        end_date="2026-10-31",
        dhis2_url="https://dhis2.local/api",
        dhis2_username="duser",
        dhis2_password="dpass",
        output_dir=str(tmp_path / "b_ok"),
        neonatal_target="nid",
    )
    assert out_b["neonatal_target"] == "nid"
    assert out_b["ncf_to_nid_stats"]["org_unit_id"] == "CfL31DPU5Eb"
    assert out_b["ncf_to_nid_stats"]["created"] == 2
    assert "ncf_to_nid_report" in ctx_b.artifacts
    assert "EMR -> NID Sync Completed" in ctx_b.message
    assert len(sync_calls) == 1
    assert sync_calls[0]["server"] == "https://dhis2.local"
    assert sync_calls[0]["ou"] == "CfL31DPU5Eb"
    assert sync_calls[0]["start_date"] == "2026-10-01"
    assert sync_calls[0]["end_date"] == "2026-10-31"
    assert get_watermark("bahmni", "ADMT", "NICU") is not None

    # 2. O3 EMR -> NID happy path
    ctx_o = JobContext("job_o_nid_1", "interop_o3", "sync")
    out_o = interop_svc.run_o3_pipeline_worker(
        ctx=ctx_o,
        emr_base_url="https://o3.local/openmrs",
        emr_username="u",
        emr_password="p",
        facility_name="Mekelle General Hospital",
        facility_code="MKG",
        visit_type_name="Neonatal",
        start_date="2026-11-01",
        end_date="2026-11-30",
        dhis2_url="https://dhis2.local",
        dhis2_username="duser",
        dhis2_password="dpass",
        output_dir=str(tmp_path / "o_ok"),
        neonatal_target="nid",
    )
    assert out_o["ncf_to_nid_stats"]["org_unit_id"] == "xKpOsRLDIsG"
    assert len(sync_calls) == 2
    assert sync_calls[1]["ou"] == "xKpOsRLDIsG"

    # 3. Default neonatal_target="ncf" never invokes Stage 2
    ctx_ncf = JobContext("job_b_ncf_default", "interop_bahmni", "sync")
    out_ncf = interop_svc.run_bahmni_pipeline_worker(
        ctx=ctx_ncf,
        emr_base_url="https://bahmni.local/openmrs",
        emr_username="u",
        emr_password="p",
        facility_name="Adama Teaching Hospital",
        facility_code="ADMT",
        visit_type_name="NICU",
        start_date="2026-10-01",
        end_date="2026-10-31",
        dhis2_url="https://dhis2.local",
        dhis2_username="duser",
        dhis2_password="dpass",
        output_dir=str(tmp_path / "b_ncf"),
    )
    assert "ncf_to_nid_stats" not in out_ncf
    assert len(sync_calls) == 2

    # 4. Stage 1 error aborts Stage 2 ("if it fails it fails")
    monkeypatch.setattr(
        interop_svc,
        "run_bahmni_sync",
        lambda **kwargs: {
            "status": "completed_with_errors",
            "patients_extracted": 1,
            "transformed_rows": 1,
            "dhis2_import_stats": {"processed": 0, "row_errors": 1},
        },
    )
    ctx_s1_fail = JobContext("job_s1_fail", "interop_bahmni", "sync")
    with pytest.raises(RuntimeError, match="Stage 1 \\(EMR -> NCF\\) failed"):
        interop_svc.run_bahmni_pipeline_worker(
            ctx=ctx_s1_fail,
            emr_base_url="https://bahmni.local/openmrs",
            emr_username="u",
            emr_password="p",
            facility_name="Dubti General Hospital",
            facility_code="DUB",
            visit_type_name="NICU",
            start_date="2026-10-01",
            end_date="2026-10-31",
            dhis2_url="https://dhis2.local",
            dhis2_username="duser",
            dhis2_password="dpass",
            output_dir=str(tmp_path / "s1_fail"),
            neonatal_target="nid",
        )
    assert len(sync_calls) == 2
    assert get_watermark("bahmni", "DUB", "NICU") is None

    # 5. Stage 2 error fails merged job cleanly without advancing watermark
    monkeypatch.setattr(interop_svc, "run_bahmni_sync", _ok_stage1_bahmni)
    monkeypatch.setattr(
        ncf_nid_sync,
        "sync_all",
        lambda *args, **kwargs: {"created": 1, "updated": 0, "skipped": 0, "errors": 2, "total": 3},
    )
    ctx_s2_fail = JobContext("job_s2_fail", "interop_bahmni", "sync")
    with pytest.raises(RuntimeError, match="Stage 2 \\(NCF -> NID\\) failed with 2 error"):
        interop_svc.run_bahmni_pipeline_worker(
            ctx=ctx_s2_fail,
            emr_base_url="https://bahmni.local/openmrs",
            emr_username="u",
            emr_password="p",
            facility_name="Adama Teaching Hospital",
            facility_code="ADMT",
            visit_type_name="NICU",
            start_date="2026-12-01",
            end_date="2026-12-10",
            dhis2_url="https://dhis2.local",
            dhis2_username="duser",
            dhis2_password="dpass",
            output_dir=str(tmp_path / "s2_fail"),
            neonatal_target="nid",
        )
    assert "ncf_to_nid_stats" in ctx_s2_fail.meta
    assert ctx_s2_fail.meta["ncf_to_nid_stats"]["errors"] == 2

    # 6. Unresolved DHIS2 OU UID fails before calling unbounded sync_all
    class _EmptyOuClient(_FakeNcfClient):
        def get(self, path, params=None):
            if path.startswith("organisationUnits/"):
                resp = type("_R", (), {"status_code": 404})()
                err = RuntimeError("404")
                err.response = resp
                raise err
            return {"organisationUnits": []}

    monkeypatch.setattr(ncf_nid_sync, "DHIS2Client", _EmptyOuClient)
    ctx_no_ou = JobContext("job_no_ou", "interop_o3", "sync")
    with pytest.raises(RuntimeError, match="Could not resolve DHIS2 Organisation Unit UID"):
        interop_svc.run_o3_pipeline_worker(
            ctx=ctx_no_ou,
            emr_base_url="https://o3.local/openmrs",
            emr_username="u",
            emr_password="p",
            facility_name="Jigjiga University Sultana Shake Hassen Yebere Comprehensive Specialized Hospital",
            facility_code="JJU",
            visit_type_name="NICU",
            start_date="2026-12-01",
            end_date="2026-12-10",
            dhis2_url="https://dhis2.local",
            dhis2_username="duser",
            dhis2_password="dpass",
            output_dir=str(tmp_path / "no_ou"),
            neonatal_target="nid",
        )


def test_emr_to_nid_router_and_scheduler_endpoints(monkeypatch):
    from backend.app import app
    from backend.core.jobs.engine import job_engine
    from backend.modules.interop import service as interop_svc

    init_db()
    op_tok = create_access_token({"id": 201, "username": "nid_op", "role": "operator"})
    headers = {"Authorization": f"Bearer {op_tok}"}
    client = TestClient(app)

    submitted = []
    monkeypatch.setattr(
        job_engine,
        "submit_job",
        lambda **kwargs: submitted.append(kwargs) or f"job_mock_{len(submitted)}",
    )
    monkeypatch.setattr(
        interop_svc,
        "get_emr_credentials",
        lambda sys_k: {"base_url": "https://emr.test", "username": "u", "password": "p", "tls_verify": True},
    )
    monkeypatch.setattr(
        interop_svc,
        "get_dhis2_credentials",
        lambda tgt_k: {"base_url": "https://dhis2.test", "username": "du", "password": "dp", "tls_verify": True},
    )

    # Non-learning facility + NICU -> nid rejected 400
    r_bad_fac = client.post(
        "/api/v1/interop/bahmni/sync",
        json={
            "facility_name": "Boru Meda GH",
            "facility_code": "BRM",
            "visit_type_name": "NICU",
            "start_date": "2026-12-01",
            "end_date": "2026-12-10",
            "dhis2_url": "https://dhis2.test",
            "dhis2_username": "du",
            "dhis2_password": "dp",
            "emr_base_url": "https://emr.test",
            "emr_username": "u",
            "emr_password": "p",
            "neonatal_target": "nid",
        },
        headers=headers,
    )
    assert r_bad_fac.status_code == 400
    assert "Learning Site" in r_bad_fac.json()["detail"]

    # Learning facility + Delivery -> nid rejected 400
    r_bad_vt = client.post(
        "/api/v1/interop/o3/sync",
        json={
            "facility_name": "Adama Teaching Hospital",
            "facility_code": "ADMT",
            "visit_type_name": "Delivery",
            "start_date": "2026-12-01",
            "end_date": "2026-12-10",
            "dhis2_url": "https://dhis2.test",
            "dhis2_username": "du",
            "dhis2_password": "dp",
            "emr_base_url": "https://emr.test",
            "emr_username": "u",
            "emr_password": "p",
            "neonatal_target": "nid",
        },
        headers=headers,
    )
    assert r_bad_vt.status_code == 400
    assert "NICU" in r_bad_vt.json()["detail"]

    # Learning facility + NICU -> nid accepted for both Bahmni & O3
    r_ok_b = client.post(
        "/api/v1/interop/bahmni/sync",
        json={
            "facility_name": "Adama Teaching Hospital",
            "facility_code": "ADMT",
            "visit_type_name": "NICU",
            "start_date": "2026-12-01",
            "end_date": "2026-12-10",
            "dhis2_url": "https://dhis2.test",
            "dhis2_username": "du",
            "dhis2_password": "dp",
            "emr_base_url": "https://emr.test",
            "emr_username": "u",
            "emr_password": "p",
            "neonatal_target": "nid",
        },
        headers=headers,
    )
    assert r_ok_b.status_code == 200
    assert submitted[-1]["worker_args"]["neonatal_target"] == "nid"

    r_ok_o3 = client.post(
        "/api/v1/interop/o3/sync",
        json={
            "facility_name": "Mekelle General Hospital",
            "facility_code": "MKG",
            "visit_type_name": "Neonatal",
            "start_date": "2026-12-01",
            "end_date": "2026-12-10",
            "dhis2_url": "https://dhis2.test",
            "dhis2_username": "du",
            "dhis2_password": "dp",
            "emr_base_url": "https://emr.test",
            "emr_username": "u",
            "emr_password": "p",
            "neonatal_target": "nid",
        },
        headers=headers,
    )
    assert r_ok_o3.status_code == 200
    assert submitted[-1]["worker_args"]["neonatal_target"] == "nid"

    # Scheduler CRUD + dispatch with neonatal_target
    r_s_bad = client.post(
        "/api/v1/interop/schedules",
        json={
            "name": "Invalid NID",
            "system": "o3",
            "facility_name": "Boru Meda GH",
            "facility_code": "BRM",
            "visit_type_name": "NICU",
            "cron_expr": "0 2 * * *",
            "neonatal_target": "nid",
        },
        headers=headers,
    )
    assert r_s_bad.status_code == 400

    r_s_ok = client.post(
        "/api/v1/interop/schedules",
        json={
            "name": "Adama NICU to NID",
            "system": "bahmni",
            "facility_name": "Adama Teaching Hospital",
            "facility_code": "ADMT",
            "visit_type_name": "NICU",
            "cron_expr": "0 2 * * *",
            "neonatal_target": "nid",
        },
        headers=headers,
    )
    assert r_s_ok.status_code == 200
    sid = r_s_ok.json()["schedule"]["id"]
    assert r_s_ok.json()["schedule"]["neonatal_target"] == "nid"

    # Partial PUT changing visit_type to Delivery while schedule is still nid -> rejected 400
    r_s_put_bad = client.put(
        f"/api/v1/interop/schedules/{sid}",
        json={"visit_type_name": "Delivery"},
        headers=headers,
    )
    assert r_s_put_bad.status_code == 400

    # Trigger run -> passes neonatal_target='nid' to job_engine
    r_s_run = client.post(f"/api/v1/interop/schedules/{sid}/run", headers=headers)
    assert r_s_run.status_code == 200
    assert submitted[-1]["worker_args"]["neonatal_target"] == "nid"


def test_interop_scheduler_tick_uses_local_timezone_not_utc():
    """Cron 06:25 must fire at 06:25 EAT (03:25 UTC) for OpenMRS 3 -> Offline DHIS2 with 120d lookback."""
    from datetime import timedelta
    from backend.modules.interop import scheduler as interop_sched_mod
    from backend.core.jobs.engine import job_engine

    init_db()
    sched = create_schedule(
        name="O3 Offline 06:25 Local",
        system="o3",
        facility_name="Adama Teaching Hospital",
        visit_type_name="Delivery",
        dhis2_target="offline",
        cron_expr="25 6 * * *",
        lookback_days=120,
        enabled=True,
        created_by="pytest",
    )
    sid = sched["id"]
    submitted_calls: List[Dict[str, Any]] = []

    def _fake_submit(**kwargs):
        submitted_calls.append(kwargs)
        return "o3_sched_tz_job_1"

    try:
        eat_0625 = datetime(2026, 12, 11, 6, 25, tzinfo=timezone(timedelta(hours=3)))
        runner = interop_sched_mod.InteropScheduler(poll_seconds=30)

        with patch.object(interop_sched_mod, "get_local_now", return_value=eat_0625), \
             patch.object(job_engine, "submit_job", side_effect=_fake_submit):
            dispatched = runner.tick()
            assert len(dispatched) == 1
            assert dispatched[0]["schedule_id"] == sid
            assert dispatched[0]["job_id"] == "o3_sched_tz_job_1"
            assert dispatched[0]["start_date"] == "2026-08-13"
            assert dispatched[0]["end_date"] == "2026-12-11"
            assert len(submitted_calls) == 1
            assert submitted_calls[0]["module"] == "interop_o3_scheduled"
            assert submitted_calls[0]["worker_args"]["start_date"] == "2026-08-13"
            assert submitted_calls[0]["worker_args"]["end_date"] == "2026-12-11"

            updated = interop_sched_mod.get_schedule(sid)
            assert updated is not None
            assert updated["last_run_at"].startswith("2026-12-11T06:25")
            assert updated["last_status"] == "submitted"

            # Same minute must not double-fire
            assert runner.tick() == []
    finally:
        delete_schedule(sid)


def test_tet_mandatory_fallback_healed_stages_bare_mrn_guard_and_o3_address_phone(tmp_path):
    """
    Verify:
    1) /api/tracker rejection for missing TET mandatory attributes (plus healed stage stripping)
       transparently falls back to legacy per-record endpoints using the healed event dataValues.
    2) Bare facility-code / missing-MRN Record IDs like 'GRPH' are rejected cleanly before import.
    3) preferred_address_line, O3 phone fallbacks, and build_attribute_payload resolve lower address levels.
    """
    from backend.modules.interop.import_.importer import (
        _is_tet_mandatory_only_rejection,
        _record_id_lacks_patient_identifier,
        import_rows,
    )
    from backend.modules.interop.import_.payload_builder import build_attribute_payload
    from backend.modules.interop.o3app.export.extractors import preferred_address_line
    from backend.modules.interop.o3app.extract import build_o3_patient_row
    from backend.modules.interop.o3app.schemas import FormRegistry

    # Address & phone fallback helpers
    assert preferred_address_line({"address1": "", "address3": "Kebele 05"}) == "Kebele 05"
    assert preferred_address_line({"stateProvince": "Oromia"}) == "Oromia"

    fake_api = MagicMock()
    fake_api.get_patient_person.return_value = {
        "gender": "F",
        "age": 27,
        "birthdate": "1999-01-01",
        "preferredName": {"givenName": "Tigist", "middleName": "Bekele", "familyName": "Tadesse"},
        "preferredAddress": {"address1": "", "cityVillage": "Goro Town"},
        "attributes": [{"attributeType": {"display": "Telephone Number"}, "value": "0911223344"}],
    }
    fake_api.get_patient_obs.return_value = [{
        "concept": {"display": "Mode of Delivery maternal"},
        "value": "Spontaneous Vaginal Delivery (SVD)",
        "encounter": {"form": {"display": "Delivery summary"}},
    }]
    fake_api.get_patient_encounters.return_value = []
    fake_api.get_patient_orders.return_value = []
    row_vals, _ = build_o3_patient_row(
        api=fake_api,
        registry=FormRegistry([]),
        patient_uuid="pat-u-1",
        display="000012 - Tigist Bekele",
        org_unit_code="GRPH",
        program_value=MATERNAL_PROGRAM,
        visit_date="2026-12-10",
        patient_identifiers=[{"identifier": "000012-4", "identifierType": {"name": "MRN"}, "preferred": True}],
        extraction_mode="rest",
    )
    assert "Goro Town" in row_vals
    assert "0911223344" in row_vals

    mat_ctx = build_pipeline_context(system="o3", program_value=MATERNAL_PROGRAM)
    mat_cfg = build_program_configs(pipeline_ctx=mat_ctx)[MATERNAL_PROGRAM]
    attrs = build_attribute_payload(
        mat_cfg,
        {
            "Record ID": "GRPH0000000012",
            "patient_id": "000012",
            "address1": "",
            "city_village": "",
            "address3": "Kebele 07",
            "primary_contact": "0911223344",
        },
    )
    attr_map = {a["attribute"]: a["value"] for a in attrs}
    assert attr_map["rd3gsr2qXDt"] == "Kebele 07"
    assert attr_map["UOOjAdOlhJr"] == "0911223344"

    # Bare facility code guard (even when org_unit column is full name or matches code)
    assert _record_id_lacks_patient_identifier("GRPH", "GRPH") is True
    assert _record_id_lacks_patient_identifier("GRPH", "Goro Primary Hospital") is True
    assert _record_id_lacks_patient_identifier("", "GRPH") is True
    assert _record_id_lacks_patient_identifier("GRPH0000000012", "GRPH") is False
    assert _record_id_lacks_patient_identifier("REC1", "OU_A") is False

    assert _is_tet_mandatory_only_rejection([
        {"errorCode": "E1090", "message": "Attribute `IwIXnMQvRDA` is mandatory in tracked entity type `bek1qr4JiTC`"},
        {"errorCode": "E5000", "message": '"enrollment" `e1` cannot be persisted because "trackedEntity" `t1` referenced by it cannot be persisted.'},
    ]) is True
    assert _is_tet_mandatory_only_rejection([
        {"message": "Attribute `IwIXnMQvRDA` is mandatory in tracked entity type `bek1qr4JiTC`"},
        {"message": "Invalid option value on dataElement"},
    ]) is False

    # End-to-end import_rows: 1 bare GRPH row rejected upfront, 1 valid MRN row heals bad dataElement -> TET fallback -> succeeds with only surviving dataElement
    csv_path = tmp_path / "maternal_import.csv"
    log_path = tmp_path / "issues.csv"
    stage_name = "Delivery summary"
    de_good = mat_cfg.stages[stage_name][0]
    de_bad = next(
        f for f in mat_cfg.stages[stage_name]
        if f.data_element_id != de_good.data_element_id and f.data_type in ("TEXT", "NUMBER", "INTEGER_POSITIVE")
    )
    fieldnames = [
        "org_unit",
        "program",
        "Record ID",
        "visit_date",
        "Tracked Entity Attributes :: Mothers First Name",
        "Tracked Entity Attributes :: MRN",
        de_good.header,
        de_bad.header,
    ]
    with csv_path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=fieldnames)
        w.writeheader()
        w.writerow({
            "org_unit": "GRPH",
            "program": MATERNAL_PROGRAM,
            "Record ID": "GRPH",
            "visit_date": "2026-12-10",
            "Tracked Entity Attributes :: Mothers First Name": "NoMrnMom",
            "Tracked Entity Attributes :: MRN": "",
            de_good.header: "Live" if "TEXT" in de_good.data_type else "1",
            de_bad.header: "",
        })
        w.writerow({
            "org_unit": "GRPH",
            "program": MATERNAL_PROGRAM,
            "Record ID": "GRPH0000000012",
            "visit_date": "2026-12-10",
            "Tracked Entity Attributes :: Mothers First Name": "ValidMom",
            "Tracked Entity Attributes :: MRN": "000012",
            de_good.header: "2",
            de_bad.header: "1",
        })

    # Normalize sample values so both pass local build_stage_payloads
    with csv_path.open("r", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    for field_obj in (de_good, de_bad):
        val = "1"
        if field_obj.options_text:
            val = field_obj.options_text.split(";")[0].split(":")[0].strip()
        elif field_obj.data_type == "BOOLEAN":
            val = "true"
        elif field_obj.data_type == "DATE":
            val = "2026-12-10"
        rows[1][field_obj.header] = val
    with csv_path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=fieldnames)
        w.writeheader()
        w.writerows(rows)

    bundle_round = {"n": 0}
    legacy_stages_submitted: List[List[Dict[str, Any]]] = []

    def fake_post_tracker_bundle(tracked_entities, **kwargs):
        bundle_round["n"] += 1
        tei = tracked_entities[0]
        ev_uid = tei["enrollments"][0]["events"][0]["event"]
        if bundle_round["n"] == 1:
            return {
                "status": "ERROR",
                "validationReport": {
                    "errorReports": [
                        {
                            "uid": ev_uid,
                            "dataElement": de_bad.data_element_id,
                            "message": f"Bad value on `{de_bad.data_element_id}`",
                        },
                        {
                            "uid": tei["trackedEntity"],
                            "message": f"Attribute: `IwIXnMQvRDA`, is mandatory in tracked entity type `bek1qr4JiTC` but not declared in tracked entity `{tei['trackedEntity']}`.",
                        },
                    ]
                },
            }
        return {
            "status": "ERROR",
            "validationReport": {
                "errorReports": [
                    {
                        "uid": tei["trackedEntity"],
                        "message": f"Attribute: `IwIXnMQvRDA`, is mandatory in tracked entity type `bek1qr4JiTC` but not declared in tracked entity `{tei['trackedEntity']}`.",
                    }
                ]
            },
        }

    with patch.object(Dhis2Client, "validate_credentials", return_value=None), \
         patch.object(Dhis2Client, "resolve_org_unit", return_value="ou-grph-1"), \
         patch.object(Dhis2Client, "search_tracked_entities_batch", return_value={}), \
         patch.object(Dhis2Client, "post_tracker_bundle", side_effect=fake_post_tracker_bundle), \
         patch.object(Dhis2Client, "create_tracked_entity", return_value="tei-legacy-1"), \
         patch.object(Dhis2Client, "get_tracked_entity", return_value={"trackedEntityInstance": "tei-legacy-1", "enrollments": []}), \
         patch.object(Dhis2Client, "ensure_enrollment", return_value={"enrollment": "enr-legacy-1", "events": []}), \
         patch.object(Dhis2Client, "upsert_event", side_effect=lambda **kw: legacy_stages_submitted.append(kw["event_payload"]) or True):
        stats = import_rows(
            base_url="http://localhost:8080",
            username="admin",
            password="secret",
            input_path=csv_path,
            log_path=log_path,
            pipeline_ctx=mat_ctx,
            use_tracker_api=True,
        )

    assert stats["processed"] == 1
    assert stats["row_errors"] == 1
    assert stats["legacy_fallback_rows"] == 1
    assert len(legacy_stages_submitted) == 1
    submitted_de_ids = {dv["dataElement"] for dv in legacy_stages_submitted[0]["dataValues"]}
    assert de_good.data_element_id in submitted_de_ids
    assert de_bad.data_element_id not in submitted_de_ids


def test_interop_scheduler_tracks_live_job_outcome_and_engine_options():
    """
    Verify interop_schedules persists batch_size/atomic_mode, passes them to worker_args,
    and enriches last_status/last_success_count/last_fail_count live from job_engine.
    """
    from backend.app import app
    from backend.core.database import get_db_connection
    from backend.modules.interop import scheduler as interop_sched_mod
    from backend.core.jobs.engine import job_engine

    init_db()
    client = TestClient(app)
    token = create_access_token({"id": 1, "username": "admin", "role": "admin"})
    headers = {"Authorization": f"Bearer {token}"}

    r_create = client.post(
        "/api/v1/interop/schedules",
        json={
            "name": "Goro Delivery Engine Parity",
            "system": "o3",
            "facility_name": "Goro Primary Hospital",
            "facility_code": "GRPH",
            "visit_type_name": "Delivery",
            "dhis2_target": "offline",
            "cron_expr": "15 6 * * *",
            "lookback_days": 120,
            "use_tracker_api": False,
            "batch_size": 25,
            "atomic_mode": "ALL",
            "enabled": True,
        },
        headers=headers,
    )
    assert r_create.status_code == 200
    created = r_create.json()["schedule"]
    sid = created["id"]
    assert created["use_tracker_api"] is False
    assert created["batch_size"] == 25
    assert created["atomic_mode"] == "ALL"

    try:
        # 1) Create a real job record in SQLite showing 2 synced, 1 fail -> completed_with_errors
        conn = get_db_connection()
        now_iso = datetime.now(timezone.utc).isoformat()
        jid_partial = "sched_job_partial_1"
        conn.execute(
            """
            INSERT OR REPLACE INTO jobs (id, module, action, status, progress, total, success_count, fail_count, message, errors, result_file, created_at, started_at, completed_at)
            VALUES (?, 'interop_o3_scheduled', 'run', 'completed', 100, 3, 2, 1, 'OpenMRS 3 Direct Sync Completed (2 processed, 1 errors).', '[]', NULL, ?, ?, ?)
            """,
            (jid_partial, now_iso, now_iso, now_iso),
        )
        conn.execute(
            "UPDATE interop_schedules SET last_job_id = ?, last_status = 'submitted', last_run_at = ? WHERE id = ?",
            (jid_partial, now_iso, sid),
        )
        conn.commit()
        conn.close()

        r_list = client.get("/api/v1/interop/schedules", headers=headers)
        assert r_list.status_code == 200
        item = next(s for s in r_list.json()["schedules"] if s["id"] == sid)
        assert item["last_status"] == "completed_with_errors"
        assert item["last_success_count"] == 2
        assert item["last_fail_count"] == 1
        assert "2 processed, 1 errors" in item["last_job_message"]

        # 2) Zero processed + errors > 0 -> effective status 'failed'
        conn = get_db_connection()
        jid_zero = "sched_job_zero_1"
        conn.execute(
            """
            INSERT OR REPLACE INTO jobs (id, module, action, status, progress, total, success_count, fail_count, message, errors, result_file, created_at, started_at, completed_at)
            VALUES (?, 'interop_o3_scheduled', 'run', 'completed', 100, 3, 0, 3, 'OpenMRS 3 Direct Sync Completed (0 processed, 3 errors).', '[]', NULL, ?, ?, ?)
            """,
            (jid_zero, now_iso, now_iso, now_iso),
        )
        conn.execute("UPDATE interop_schedules SET last_job_id = ?, last_status = 'submitted' WHERE id = ?", (jid_zero, sid))
        conn.commit()
        conn.close()

        failed_item = interop_sched_mod.get_schedule(sid)
        assert failed_item["last_status"] == "failed"
        assert failed_item["last_success_count"] == 0
        assert failed_item["last_fail_count"] == 3

        # 3) trigger_schedule_now forwards batch_size & atomic_mode & use_tracker_api
        captured_calls: List[Dict[str, Any]] = []
        with patch.object(job_engine, "submit_job", side_effect=lambda **kw: captured_calls.append(kw) or "sched_run_parity_1"):
            res = interop_sched_mod.trigger_schedule_now(sid, triggered_by="tester")
        assert res["job_id"] == "sched_run_parity_1"
        assert captured_calls[0]["worker_args"]["use_tracker_api"] is False
        assert captured_calls[0]["worker_args"]["batch_size"] == 25
        assert captured_calls[0]["worker_args"]["atomic_mode"] == "ALL"

        # 4) sync_schedule_last_status persists directly
        interop_sched_mod.sync_schedule_last_status("sched_run_parity_1", "completed")
        conn = get_db_connection()
        row = conn.execute("SELECT last_status FROM interop_schedules WHERE id = ?", (sid,)).fetchone()
        conn.close()
        assert row["last_status"] == "completed"
    finally:
        delete_schedule(sid)
        conn = get_db_connection()
        conn.execute("DELETE FROM jobs WHERE id IN ('sched_job_partial_1', 'sched_job_zero_1')")
        conn.commit()
        conn.close()


def test_mch_and_nicu_form_prefixes_and_sync_eligibility(tmp_path: Path):
    """Verify optional MCH/NICU prefixes and Delivery Summary / NICU Admission eligibility in sync."""
    from backend.modules.hmis.eligibility import (
        _extract_column_form_label,
        has_required_form_obs,
        is_delivery_summary_label,
        is_nicu_admission_label,
    )
    from backend.modules.interop.export.extractors import build_patient_row
    from backend.modules.interop.o3app.extract import build_o3_patient_row
    from backend.modules.interop.config import PROGRAM_SPECS
    from backend.modules.interop.o3app.mappings import load_dictionary_fields, match_stage_name
    from backend.modules.interop.o3app.schemas import FormRegistry
    from backend.modules.interop.transform.mapping import load_program_fields, set_mapping_files
    from backend.modules.interop.transform.matcher import resolve_program_sources
    from backend.modules.interop.utils import normalize_form_label

    # 1. Form prefix normalization & O3 stage matcher
    assert normalize_form_label("MCH Physical Examination") == "physical examination"
    assert normalize_form_label("MCH - Delivery Summary form") == "delivery summary"
    assert normalize_form_label("NICU CPAP Followup sheet") == "cpap followup sheet"
    assert is_delivery_summary_label("MCH Delivery summary") is True
    assert is_nicu_admission_label("NICU NICU Admission Careform") is True
    assert _extract_column_form_label("MCH_Delivery summary_Mode of Delivery maternal") == ("MCH Delivery summary", False)

    o3_mat_dict = load_dictionary_fields(
        build_pipeline_context(system="o3", program_value=MATERNAL_PROGRAM).dictionary_path,
        program_value=MATERNAL_PROGRAM,
    )
    o3_neo_dict = load_dictionary_fields(
        build_pipeline_context(system="o3", program_value=NEONATAL_PROGRAM).dictionary_path,
        program_value=NEONATAL_PROGRAM,
    )
    assert match_stage_name("MCH Physical Examination", o3_mat_dict) == "Physical Examination"
    assert match_stage_name("MCH APH CHART", o3_mat_dict) == "APH CHART"
    assert match_stage_name("NICU CPAP Followup sheet", o3_neo_dict) == "CPAP Followup sheet"
    assert match_stage_name("NICU Discharge care form", o3_neo_dict) == "Discharge care form"

    # System mapping handles MCH/NICU prefixed headers (preserve global PROGRAM_SPECS)
    saved_specs = {k: dict(v) for k, v in PROGRAM_SPECS.items()}
    try:
        m_path, d_path, v_path = (
            RESOURCES_DIR / "Bahmni" / "EMR-DHIS2 Tracker Bahmni Maternal Mapping.xlsx",
            RESOURCES_DIR / "Bahmni" / "MID System Dictionary.xlsx",
            None,
        )
        set_mapping_files(m_path, d_path, v_path, system_mapping=True, program=MATERNAL_PROGRAM)
        prog_fields = load_program_fields([MATERNAL_PROGRAM])
        resolved, _missing = resolve_program_sources(
            prog_fields,
            [
                "patient_uuid", "patient_display", "patient_id", "org_unit", "Record ID", "program",
                "Temperature? [MCH Postpartum care form]",
                "Mode of Delivery maternal?? [MCH Delivery summary form]",
            ],
            [MATERNAL_PROGRAM],
        )
        targets = {f.target_header: f.source_header for f in resolved[MATERNAL_PROGRAM]}
        assert targets.get("Postpartum care :: Temp pp") == "Temperature? [MCH Postpartum care form]"
        assert targets.get("Delivery summary :: Mode of Delivery maternal") == "Mode of Delivery maternal?? [MCH Delivery summary form]"
    finally:
        set_mapping_files(
            saved_specs[MATERNAL_PROGRAM]["mapping_path"],
            saved_specs[MATERNAL_PROGRAM]["dictionary_path"],
            None,
            system_mapping=False,
            program=MATERNAL_PROGRAM,
        )

    # 2. Bahmni & O3 eligibility filter skips maternal without Delivery Summary and neonatal without own NICU Admission
    assert has_required_form_obs(
        [("Event Date", "Event Date [Delivery summary]", "2026-12-10")],
        MATERNAL_PROGRAM,
    ) is False
    assert has_required_form_obs(
        [("Date of Delivery", "Date of Delivery [MCH Delivery summary]", "2026-12-10")],
        MATERNAL_PROGRAM,
    ) is True

    # Empty synthetic O3 Delivery encounter + progress-only encounter must be skipped; baby with only mother-copy skipped
    class _EligibilityApi:
        def get_patient_person(self, uuid):
            if uuid.startswith("mom"):
                return {"gender": "F", "age": 24, "birthdate": "2002-01-01", "preferredName": {"givenName": "Hana", "familyName": "Abebe"}, "preferredAddress": {"cityVillage": "Adama"}}
            return {"gender": "M", "age": 0, "birthdate": "2026-12-10", "preferredName": {"givenName": "Baby", "familyName": "Abebe"}, "preferredAddress": {}}

        def get_patient_identifiers(self, uuid):
            return [{"identifier": "000111", "identifierType": {"name": "MRN"}, "preferred": True}]

        def get_patient_encounters(self, uuid):
            if uuid == "mom-empty":
                # Encounter exists with timestamp but NO obs on Delivery Summary
                return [{"uuid": "enc-1", "encounterDatetime": "2026-12-10T10:00:00", "form": {"display": "Delivery summary"}, "obs": []}]
            return []

        def get_patient_obs(self, uuid):
            if uuid == "mom-only-pe":
                return [{"concept": {"display": "Temperature"}, "value": "36.8", "encounter": {"form": {"display": "MCH Physical Examination"}}}]
            if uuid == "mom-eligible":
                return [{"concept": {"display": "Mode of Delivery maternal"}, "value": "SVD", "encounter": {"form": {"display": "MCH Delivery summary"}}}]
            if uuid == "baby-unfilled":
                return [{"concept": {"display": "Progress note"}, "value": "Stable", "encounter": {"form": {"display": "NICU Progress Care Form"}}}]
            if uuid == "baby-eligible":
                return [{"concept": {"display": "Birth Weight n"}, "value": "2400", "encounter": {"form": {"display": "NICU Admission Careform"}}}]
            return []

        def get_patient_orders(self, uuid):
            return []

        def get_patient_relationships(self, uuid):
            # Mother exists so maternal cross-copy WOULD write [NICU Admission Careform] if not filtered first!
            return [{"personA": {"uuid": "mom-eligible"}, "personB": {"uuid": uuid}, "relationshipType": {"aIsToB": "Parent", "bIsToA": "Child"}}]

    e_api = _EligibilityApi()
    assert build_o3_patient_row(e_api, FormRegistry([]), "mom-empty", "000111 - Hana", "ADMT", MATERNAL_PROGRAM, "2026-12-10", extraction_mode="rest") == ([], {})
    assert build_o3_patient_row(e_api, FormRegistry([]), "mom-only-pe", "000111 - Hana", "ADMT", MATERNAL_PROGRAM, "2026-12-10", extraction_mode="rest") == ([], {})
    r_mom_ok, _ = build_o3_patient_row(e_api, FormRegistry([]), "mom-eligible", "000111 - Hana", "ADMT", MATERNAL_PROGRAM, "2026-12-10", extraction_mode="rest")
    assert len(r_mom_ok) > 0

    assert build_o3_patient_row(e_api, FormRegistry([]), "baby-unfilled", "000111 - Baby", "ADMT", NEONATAL_PROGRAM, "2026-12-10", extraction_mode="rest") == ([], {})
    r_baby_ok, obs_baby = build_o3_patient_row(e_api, FormRegistry([]), "baby-eligible", "000111 - Baby", "ADMT", NEONATAL_PROGRAM, "2026-12-10", extraction_mode="rest")
    assert len(r_baby_ok) > 0 and obs_baby.get("Mother Record ID")

    # Bahmni extractor parity
    assert build_patient_row(e_api, "mom-only-pe", "000111 - Hana", "ADMT", MATERNAL_PROGRAM, "2026-12-10") == ([], {})
    assert build_patient_row(e_api, "baby-unfilled", "000111 - Baby", "ADMT", NEONATAL_PROGRAM, "2026-12-10") == ([], {})
    r_b_ok, _ = build_patient_row(e_api, "mom-eligible", "000111 - Hana", "ADMT", MATERNAL_PROGRAM, "2026-12-10")
    assert len(r_b_ok) > 0

    # transform_rows enforces Req 5 on CSV inputs too
    csv_in = tmp_path / "mixed_eligibility.csv"
    csv_out = tmp_path / "mixed_eligibility_out.csv"
    csv_in.write_text(
        "patient_uuid,patient_display,patient_id,org_unit,Record ID,program,gender,age,birth_date,visit_date,Temperature [MCH Physical Examination],Mode of Delivery maternal [MCH Delivery summary]\n"
        f"m1,001 - Skip,001,ADMT,ADMT0000000001,{MATERNAL_PROGRAM},F,25,2001-01-01,2026-12-10,36.8,\n"
        f"m2,002 - Keep,002,ADMT,ADMT0000000002,{MATERNAL_PROGRAM},F,26,2000-01-01,2026-12-10,36.9,Spontaneous Vaginal Delivery (SVD)\n",
        encoding="utf-8",
    )
    out_cnt, out_counts, _ = transform_rows(
        csv_in, csv_out, pipeline_ctx=build_pipeline_context(system="o3", program_value=MATERNAL_PROGRAM)
    )
    assert out_cnt == 1 and out_counts["skipped"] == 1


def test_discharge_compulsory_fields_mark_enrollment_and_events_completed(tmp_path: Path):
    """Verify enrollment and all events are COMPLETED iff all DHIS2 compulsory discharge DEs are filled."""
    from backend.modules.interop.import_.importer import _build_tracker_tei_entry, import_rows
    from backend.modules.interop.import_.payload_builder import build_program_configs, resolve_enrollment_completion_status

    mat_ctx = build_pipeline_context(system="o3", program_value=MATERNAL_PROGRAM)
    mat_cfg = build_program_configs(pipeline_ctx=mat_ctx)[MATERNAL_PROGRAM]
    neo_ctx = build_pipeline_context(system="o3", program_value=NEONATAL_PROGRAM)
    neo_cfg = build_program_configs(pipeline_ctx=neo_ctx)[NEONATAL_PROGRAM]

    # Maternal: Date of Discharge ONLY (missing Condition of Discharge TjQOcW6tm8k) -> ACTIVE
    mat_partial_stages = [
        {"stage_name": "Delivery summary", "programStage": "mdw5BoS50mb", "eventDate": "2026-12-10", "repeatable": False, "dataValues": [{"dataElement": "cW0x1a96881", "value": "2026-12-10"}]},
        {"stage_name": "Discharge Summary", "programStage": "DLVsIxjhwMj", "eventDate": "2026-12-12", "repeatable": False, "dataValues": [{"dataElement": "yqemWQzbYE6", "value": "2026-12-12"}]},
    ]
    assert resolve_enrollment_completion_status(mat_cfg, mat_partial_stages) == "ACTIVE"

    # Maternal: BOTH compulsory DEs (yqemWQzbYE6 + TjQOcW6tm8k) -> COMPLETED for enrollment & all events
    mat_full_stages = [
        {"stage_name": "Delivery summary", "programStage": "mdw5BoS50mb", "eventDate": "2026-12-10", "repeatable": False, "dataValues": [{"dataElement": "cW0x1a96881", "value": "2026-12-10"}]},
        {"stage_name": "Discharge Summary", "programStage": "DLVsIxjhwMj", "eventDate": "2026-12-12", "repeatable": False, "dataValues": [{"dataElement": "yqemWQzbYE6", "value": "2026-12-12"}, {"dataElement": "TjQOcW6tm8k", "value": "1"}]},
    ]
    entry_done = _build_tracker_tei_entry(
        config=mat_cfg, row={"Record ID": "ADMT0000000100"}, org_unit_id="ou1", record_id="ADMT0000000100",
        attributes=[{"attribute": mat_cfg.record_id_attribute_id, "value": "ADMT0000000100"}],
        enrollment_date="2026-12-10", stage_payloads=mat_full_stages, existing_tei=None,
    )
    enr = entry_done["payload"]["enrollments"][0]
    assert enr["status"] == "COMPLETED"
    assert all(ev["status"] == "COMPLETED" for ev in enr["events"])

    # Existing COMPLETED enrollment in DHIS2 must be preserved even if re-synced without discharge in payload
    existing_done = {"trackedEntity": "t1", "enrollments": [{"enrollment": "e1", "program": MATERNAL_PROGRAM.split("/")[-1], "status": "COMPLETED", "events": []}]}
    assert resolve_enrollment_completion_status(mat_cfg, mat_partial_stages, existing_done) == "COMPLETED"

    # Neonatal: Weight on discharge ONLY (missing XITh8vyfqaR) -> ACTIVE; both -> COMPLETED
    neo_partial = [{"stage_name": "Discharge care form", "programStage": "CbH1hYxJdL7", "eventDate": "2026-12-12", "repeatable": False, "dataValues": [{"dataElement": "ZkeSH8X8MKK", "value": "2500"}]}]
    neo_full = [
        {"stage_name": "NICU Admission Careform", "programStage": "mv8iC65nP21", "eventDate": "2026-12-10", "repeatable": False, "dataValues": [{"dataElement": "PadsjZCM10U", "value": "2026-12-10"}]},
        {"stage_name": "Discharge care form", "programStage": "CbH1hYxJdL7", "eventDate": "2026-12-12", "repeatable": False, "dataValues": [{"dataElement": "ZkeSH8X8MKK", "value": "2500"}, {"dataElement": "XITh8vyfqaR", "value": "1"}]},
    ]
    assert resolve_enrollment_completion_status(neo_cfg, neo_partial) == "ACTIVE"
    assert resolve_enrollment_completion_status(neo_cfg, neo_full) == "COMPLETED"

    # Legacy API end-to-end transitions ACTIVE enrollment -> COMPLETED via PUT /enrollments/{id}
    tr_csv = tmp_path / "neo_discharge_legacy.csv"
    with tr_csv.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=[
            "org_unit", "Record ID", "program", "visit_date",
            "NICU Admission Careform :: Date of Admission n",
            "Discharge care form :: Weight on discharge",
            "Discharge care form :: Newborn status at discharge n",
        ])
        w.writeheader()
        w.writerow({
            "org_unit": "Adama Hospital",
            "Record ID": "ADMT0000000501",
            "program": NEONATAL_PROGRAM,
            "visit_date": "2026-12-10",
            "NICU Admission Careform :: Date of Admission n": "2026-12-10",
            "Discharge care form :: Weight on discharge": "2600",
            "Discharge care form :: Newborn status at discharge n": "1",
        })

    requests_made: List[Tuple[str, str, Dict[str, Any]]] = []

    class _MockLegacyClient:
        def __init__(self, *args, **kwargs):
            pass
        def validate_credentials(self):
            return None
        def supports_tracker_api(self):
            return False
        def resolve_org_unit(self, name):
            return "ou_admt"
        def resolve_org_unit_id(self, name):
            return "ou_admt"
        def search_tracked_entities_batch(self, **kwargs):
            return {"ADMT0000000501": {"trackedEntityInstance": "tei_501", "enrollments": [{"enrollment": "enr_501", "program": "QYJKpoUeg9F", "orgUnit": "ou_admt", "enrollmentDate": "2026-12-10", "status": "ACTIVE", "events": []}]}}
        def search_tracked_entity(self, *args, **kwargs):
            return {"trackedEntityInstance": "tei_501", "enrollments": [{"enrollment": "enr_501", "program": "QYJKpoUeg9F", "orgUnit": "ou_admt", "enrollmentDate": "2026-12-10", "status": "ACTIVE", "events": []}]}
        def update_tracked_entity(self, *args, **kwargs):
            return None
        def get_tracked_entity(self, tei_id):
            return {"trackedEntityInstance": "tei_501", "enrollments": [{"enrollment": "enr_501", "program": "QYJKpoUeg9F", "orgUnit": "ou_admt", "enrollmentDate": "2026-12-10", "status": "ACTIVE", "events": []}]}
        def ensure_enrollment(self, tei, config, org_unit_id, enrollment_date, status="ACTIVE"):
            requests_made.append(("enrollment", status, {"enrollment": "enr_501"}))
            return {"enrollment": "enr_501", "program": config.program_uid, "status": status}
        def upsert_event(self, *args, status="ACTIVE", **kwargs):
            requests_made.append(("event", status, {}))
            return True

    with patch("backend.modules.interop.import_.importer.Dhis2Client", _MockLegacyClient):
        stats = import_rows(
            base_url="https://dhis2.example.org", username="u", password="p",
            input_path=tr_csv, log_path=tmp_path / "imp.csv", pipeline_ctx=neo_ctx, use_tracker_api=False,
        )
    assert stats["processed"] == 1
    assert any(kind == "event" and st == "COMPLETED" for kind, st, _ in requests_made)
    assert ("enrollment", "COMPLETED", {"enrollment": "enr_501"}) in requests_made


def test_run_hub_background_stdio_port_probe_and_cli(tmp_path: Path, monkeypatch):
    """Verify run_hub windowless stdio redirection and single-instance port probe."""
    import socket
    import sys
    import run_hub

    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setattr(sys, "stdout", None)
    monkeypatch.setattr(sys, "stderr", None)
    stream = run_hub._ensure_windowless_stdio()
    try:
        assert stream is not None
        assert sys.stdout is not None and sys.stderr is not None
        print("windowless stdio check")
    finally:
        if stream is not None:
            stream.close()
        monkeypatch.undo()

    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)
    try:
        port = srv.getsockname()[1]
        assert run_hub._is_port_accepting("0.0.0.0", port, timeout=0.5) is True
        monkeypatch.setattr(sys, "argv", ["run_hub.py", "--port", str(port), "--no-browser"])
        assert run_hub.main() == 0
    finally:
        srv.close()









