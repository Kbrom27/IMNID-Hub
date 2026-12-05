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
