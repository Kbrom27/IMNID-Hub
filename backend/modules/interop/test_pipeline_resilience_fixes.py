"""Regression tests for O3 & Bahmni export/transform/import/sync resilience fixes."""

from __future__ import annotations

import csv
import os
import stat
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
import requests

from backend.core.tls import resolve_tls_verify
from backend.modules.interop.clients.dhis2_client import Dhis2Client
from backend.modules.interop.clients.fhir_client import FhirR4Client
from backend.modules.interop.clients.openmrs_client import ApiClient
from backend.modules.interop.config import MATERNAL_PROGRAM, NEONATAL_PROGRAM
from backend.modules.interop.export.extractors import (
    build_patient_row,
    flatten_obs,
    write_patients_csv,
)
from backend.modules.interop.import_.importer import _healed_stage_payloads_for_legacy
from backend.modules.interop.o3app.extract import (
    build_o3_patient_row,
    get_patients_by_visit_type,
    write_o3_patients_csv,
)
from backend.modules.interop.o3app.schemas import FormRegistry
from backend.modules.interop.rules.tracker_mapping_rules import (
    _get_indexed_external_rules,
    get_field_rule,
    normalize_target_key,
)
from backend.modules.interop.scheduler import _normalize_dhis2_target_label
from backend.modules.interop.transform.pipeline import transform_rows


def _http_error(status: int, url: str = "http://example/api") -> requests.HTTPError:
    resp = requests.Response()
    resp.status_code = status
    resp.url = url
    return requests.HTTPError(f"HTTP {status}", response=resp)


def test_http_500_not_in_retry_status_forcelist():
    for cls, args in (
        (ApiClient, ("http://localhost/openmrs", "u", "p")),
        (Dhis2Client, ("http://localhost/dhis2", "u", "p")),
        (FhirR4Client, ("http://localhost/openmrs", "u", "p")),
    ):
        client = cls(*args)
        adapter = client.session.get_adapter("http://localhost")
        assert 500 not in adapter.max_retries.status_forcelist
        assert 429 in adapter.max_retries.status_forcelist


def test_get_patient_orders_omits_status_any_and_handles_retry_error():
    api = ApiClient("http://localhost/openmrs", "u", "p")
    seen_urls = []

    def fake_get_all_results(path: str, limit: int = 100):
        seen_urls.append(path)
        if "dosingInstructions" in path:
            raise requests.exceptions.RetryError("too many 500s")
        return [{"display": "Oxytocin 10 IU"}]

    api.get_all_results = fake_get_all_results  # type: ignore[method-assign]
    orders = api.get_patient_orders("p-1")
    assert orders == [{"display": "Oxytocin 10 IU"}]
    assert all("status=any" not in u for u in seen_urls)
    assert len(seen_urls) >= 2


def test_get_patient_orders_reraises_401_and_returns_empty_on_exhausted_500():
    api = ApiClient("http://localhost/openmrs", "u", "p")

    def fake_401(path: str, limit: int = 100):
        raise _http_error(401)

    api.get_all_results = fake_401  # type: ignore[method-assign]
    with pytest.raises(requests.HTTPError):
        api.get_patient_orders("p-1")

    def fake_500(path: str, limit: int = 100):
        raise _http_error(500)

    api.get_all_results = fake_500  # type: ignore[method-assign]
    assert api.get_patient_orders("p-1") == []


def test_bahmni_builtin_getters_prefix_base_url():
    api = ApiClient("http://localhost/openmrs", "u", "p")
    called = []

    def fake_get_json(url: str, params=None):
        called.append(url)
        if "diagnosis/search" in url:
            return [{"diagnosis": "PPH"}]
        if "prescribedAndActive" in url:
            return {"prescribedDrugOrders": [{"drug": {"name": "Oxytocin"}}]}
        if "labOrderResults" in url:
            return {"results": [{"test": "Hb", "value": "10"}]}
        return []

    api.get_json = fake_get_json  # type: ignore[method-assign]
    assert len(api.get_bahmni_diagnoses("p-1")) == 1
    assert len(api.get_bahmni_drug_orders("p-1")) == 1
    assert len(api.get_bahmni_lab_order_results("p-1")) == 1
    assert all(u.startswith("http://localhost/openmrs/ws/rest/v1/bahmnicore/") for u in called)


def test_get_visits_preserves_visit_type_on_rep_fallback():
    api = ApiClient("http://localhost/openmrs", "u", "p")
    calls = []

    def fake_get_all_by_params(resource: str, params: dict, limit: int = 100):
        calls.append(dict(params))
        if len(calls) == 1:
            raise _http_error(400)
        return []

    api.get_all_results_by_params = fake_get_all_by_params  # type: ignore[method-assign]
    api.get_visits(visit_type_uuid="vt-delivery")
    assert len(calls) == 2
    assert all(c.get("visitType") == "vt-delivery" for c in calls)


def test_o3_get_patients_by_visit_type_ignores_blank_visit_type_name():
    visits = [
        {"visitType": {"uuid": "other", "name": ""}, "startDatetime": "2026-11-12T10:00:00Z", "patient": {"uuid": "p-blank"}},
        {"visitType": {"uuid": "vt-del", "name": "Delivery"}, "startDatetime": "2026-11-12T10:00:00Z", "patient": {"uuid": "p-ok"}},
    ]
    pts = get_patients_by_visit_type(visits, "vt-del", "2026-11-01", "2026-12-01", visit_type_name="Delivery")
    assert [p[0] for p in pts] == ["p-ok"]


def test_o3_and_bahmni_export_survive_orders_failure_and_set_0644(tmp_path: Path):
    api = MagicMock()
    api.get_patient_person.return_value = {"gender": "F", "age": 26, "preferredName": {"givenName": "A", "familyName": "B"}}
    api.get_patient_obs.return_value = [
        {
            "uuid": "obs-1",
            "concept": {"display": "Mode of delivery"},
            "value": "SVD",
            "obsDatetime": "2026-11-12T10:00:00Z",
            "encounter": {"form": {"display": "Delivery summary"}, "encounterDatetime": "2026-11-12T10:00:00Z"},
        }
    ]
    api.get_patient_encounters.return_value = []
    api.get_patient_orders.side_effect = RuntimeError("orders endpoint broken")
    api.get_bahmni_diagnoses.return_value = []
    api.get_bahmni_drug_orders.return_value = []
    api.get_bahmni_lab_order_results.return_value = []

    o3_csv = tmp_path / "o3.csv"
    o3_logs = []
    cnt_o3 = write_o3_patients_csv(
        api=api,
        registry=FormRegistry([]),
        patients=[("p-1", "000001 - A B", "2026-11-12", [], "")],
        output_filename=o3_csv,
        org_unit_code="TST",
        program_value=MATERNAL_PROGRAM,
        fetch_concurrency=1,
        log_callback=o3_logs.append,
        extraction_mode="rest",
    )
    assert cnt_o3 == 1
    assert any("1 exported, 0 filtered" in line for line in o3_logs)
    if os.name == "posix":
        assert stat.S_IMODE(o3_csv.stat().st_mode) == 0o644

    bh_csv = tmp_path / "bahmni.csv"
    bh_logs = []
    cnt_bh = write_patients_csv(
        api=api,
        patients=[("p-1", "000001 - A B", "2026-11-12", "")],
        output_filename=bh_csv,
        org_unit_code="TST",
        program_value=MATERNAL_PROGRAM,
        fetch_concurrency=1,
        log_callback=bh_logs.append,
    )
    assert cnt_bh == 1
    assert any("1 exported, 0 filtered" in line for line in bh_logs)
    if os.name == "posix":
        assert stat.S_IMODE(bh_csv.stat().st_mode) == 0o644


def test_exporters_raise_when_all_patients_fail_instead_of_silent_zero(tmp_path: Path):
    api = MagicMock()
    api.get_patient_person.side_effect = RuntimeError("boom")

    with pytest.raises(RuntimeError, match="All 1 attempted OpenMRS 3"):
        write_o3_patients_csv(
            api=api,
            registry=FormRegistry([]),
            patients=[("p-1", "000001 - A", "2026-11-12", [], "")],
            output_filename=tmp_path / "o3_fail.csv",
            org_unit_code="TST",
            program_value=MATERNAL_PROGRAM,
            fetch_concurrency=1,
            extraction_mode="rest",
        )

    with pytest.raises(RuntimeError, match="All 1 attempted Bahmni"):
        write_patients_csv(
            api=api,
            patients=[("p-1", "000001 - A", "2026-11-12", "")],
            output_filename=tmp_path / "bh_fail.csv",
            org_unit_code="TST",
            program_value=MATERNAL_PROGRAM,
            fetch_concurrency=1,
        )


def test_bahmni_flatten_obs_skips_voided_and_preserves_inner_required_form_label():
    obs = [
        {
            "uuid": "wrapper",
            "concept": {"display": "Maternal Visit Form"},
            "groupMembers": [
                {
                    "uuid": "inner",
                    "concept": {"display": "Delivery summary"},
                    "groupMembers": [
                        {"uuid": "leaf-ok", "concept": {"display": "Mode of delivery"}, "value": "SVD", "voided": False},
                        {"uuid": "leaf-void", "concept": {"display": "Mode of delivery"}, "value": "CS", "voided": True},
                    ],
                }
            ],
        }
    ]
    entries = flatten_obs(obs)
    assert entries == [("Mode of delivery", "Mode of delivery [Delivery summary]", "SVD")]


def test_nicu_stage_alias_matches_external_rules_and_field_rules():
    assert normalize_target_key("NICU Admission Careform :: Date of Admission n") == normalize_target_key(
        "Admission Careform :: Date of Admission n"
    )
    assert bool(get_field_rule("Admission Careform :: Date of Admission n"))
    from backend.modules.interop.core.context import build_pipeline_context

    ctx = build_pipeline_context(system="o3", program_value=NEONATAL_PROGRAM)
    rules = _get_indexed_external_rules(
        "Admission Careform :: Blood group and Rh n",
        NEONATAL_PROGRAM,
        value_mapping_path=ctx.value_mapping_path,
    )
    assert len(rules) > 0


def test_healed_stage_payloads_preserves_same_day_repeatable_events():
    orig = [
        {"programStage": "STG1", "eventDate": "2026-12-01", "dataValues": [{"dataElement": "DE1", "value": "A"}]},
        {"programStage": "STG1", "eventDate": "2026-12-01", "dataValues": [{"dataElement": "DE1", "value": "B"}]},
    ]
    surviving = [
        {"programStage": "STG1", "occurredAt": "2026-12-01", "dataValues": [{"dataElement": "DE1", "value": "A"}]},
        {"programStage": "STG1", "occurredAt": "2026-12-01", "dataValues": [{"dataElement": "DE1", "value": "B"}]},
    ]
    healed = _healed_stage_payloads_for_legacy(
        {
            "stage_payloads": orig,
            "payload": {"enrollments": [{"events": surviving}]},
        }
    )
    assert [h["dataValues"][0]["value"] for h in healed] == ["A", "B"]


def test_scheduler_preserves_moh_target():
    assert _normalize_dhis2_target_label("dhis2_moh") == "moh"
    assert _normalize_dhis2_target_label("offline") == "offline"
    assert _normalize_dhis2_target_label("online") == "online"


def test_resolve_tls_verify_handles_stale_requests_ca_bundle(monkeypatch):
    monkeypatch.setenv("REQUESTS_CA_BUNDLE", "/nonexistent/stale/ca-bundle.pem")
    monkeypatch.delenv("TLS_CA_BUNDLE", raising=False)
    monkeypatch.delenv("TLS_ALLOW_INSECURE_LAN", raising=False)
    resolved = resolve_tls_verify(verify_tls=True)
    assert resolved is True or (isinstance(resolved, str) and Path(resolved).is_file())


def test_transform_rows_logs_malformed_row_via_callback(tmp_path: Path):
    in_csv = tmp_path / "in.csv"
    out_csv = tmp_path / "out.csv"
    with in_csv.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["org_unit", "program", "Record ID", "gender", "age", "Mode of delivery [Delivery summary]"])
        w.writerow(["TST", MATERNAL_PROGRAM, "TST000001", "F", "25", "SVD"])

    logs = []
    with patch(
        "backend.modules.interop.transform.pipeline.is_patient_eligible_for_program",
        side_effect=ValueError("bad row"),
    ):
        written, counts, _missing = transform_rows(in_csv, out_csv, log_callback=logs.append)
    assert written == 0
    assert counts["skipped"] == 1
    assert any("bad row" in msg for msg in logs)


def test_strip_dhis2_web_login_suffix_in_connections_and_client():
    from backend.core.connections import _normalize_dhis2_info_url, strip_dhis2_web_suffix
    from backend.modules.interop.clients.dhis2_client import normalize_dhis2_base_url

    assert strip_dhis2_web_suffix("https://imnid.mohdigitalhealth.gov.et/dhis-web-login/") == "https://imnid.mohdigitalhealth.gov.et"
    assert strip_dhis2_web_suffix("https://example.org/dhis/dhis-web-dashboard/index.html") == "https://example.org/dhis"
    assert strip_dhis2_web_suffix("https://example.org/dhis") == "https://example.org/dhis"
    assert _normalize_dhis2_info_url("https://imnid.mohdigitalhealth.gov.et/dhis-web-login/") == "https://imnid.mohdigitalhealth.gov.et/api/system/info"
    assert normalize_dhis2_base_url("https://imnid.mohdigitalhealth.gov.et/dhis-web-login/") == "https://imnid.mohdigitalhealth.gov.et/api"
    assert normalize_dhis2_base_url("https://example.org/dhis/dhis-web-login") == "https://example.org/dhis/api"
    assert normalize_dhis2_base_url("https://example.org/dhis/api") == "https://example.org/dhis/api"


def test_scheduler_defaults_system_mapping_and_records_dispatch_error(tmp_path: Path, monkeypatch):
    from datetime import datetime, timezone
    from backend.core import config as cfg_mod
    from backend.core import database as db_mod
    from backend.modules.interop import scheduler as sched_mod

    monkeypatch.setattr(cfg_mod.settings, "DATA_DIR", str(tmp_path))
    db_mod.init_db()
    sched = sched_mod.create_schedule(
        name="Test Bahmni Sched",
        system="bahmni",
        facility_name="Debre Birhan Referral Hospital",
        facility_code="DBR",
        visit_type_names=["OBS"],
        cron_expr="* * * * *",
    )
    assert sched["mapping_mode"] == "system"

    runner = sched_mod.InteropScheduler(poll_seconds=30)
    with patch.object(sched_mod, "trigger_schedule_now", side_effect=RuntimeError("bad target")):
        runner.tick(now=datetime(2026, 12, 31, 9, 0, tzinfo=timezone.utc))

    refreshed = sched_mod.get_schedule(sched["id"])
    assert refreshed is not None
    assert refreshed["last_status"] == "failed"
    assert refreshed["last_run_at"]
