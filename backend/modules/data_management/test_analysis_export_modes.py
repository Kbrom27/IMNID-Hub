"""Unit tests for Analytical Data Export display_mode ('label' vs 'code')."""
from __future__ import annotations

import csv
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from backend.modules.data_management.data_export_analysis import DataExportPage
from backend.modules.data_management.router import AnalysisExportRequest


class _FakeResp:
    def __init__(self, payload: dict, status_code: int = 200):
        self._payload = payload
        self.status_code = status_code

    def json(self):
        return self._payload


def _build_mock_exporter() -> DataExportPage:
    exporter = DataExportPage(
        base_url="https://dhis2.example.org",
        username="admin",
        password="secret",
    )

    program_payload = {
        "id": "aLoraiFNkng",
        "name": "Maternal Inpatient Data",
        "organisationUnits": [{"id": "ou1", "name": "Addis Zemen PH", "level": 3}],
        "programTrackedEntityAttributes": [
            {"sortOrder": 1, "trackedEntityAttribute": {"id": "tea_fn"}},
            {"sortOrder": 2, "trackedEntityAttribute": {"id": "tea_mrn"}},
            {"sortOrder": 3, "trackedEntityAttribute": {"id": "tea_mar"}},
        ],
        "programStages": [
            {
                "id": "stg_hist",
                "name": "Maternal History",
                "sortOrder": 1,
                "repeatable": False,
                "programStageDataElements": [
                    {"sortOrder": 1, "dataElement": {"id": "de_grav"}},
                    {"sortOrder": 2, "dataElement": {"id": "de_abr"}},
                ],
            },
            {
                "id": "stg_prog",
                "name": "Progress Note",
                "sortOrder": 2,
                "repeatable": True,
                "programStageDataElements": [
                    {"sortOrder": 1, "dataElement": {"id": "de_pain"}},
                    {"sortOrder": 2, "dataElement": {"id": "de_nocode"}},
                ],
            },
        ],
    }
    teas_payload = {
        "trackedEntityAttributes": [
            {"id": "tea_fn", "name": "Mothers First Name", "displayName": "Mothers First Name", "code": "m_mth_fst_nm"},
            {"id": "tea_mrn", "name": "MRN", "displayName": "MRN", "code": "m_mrn"},
            {
                "id": "tea_mar",
                "name": "Marital Status",
                "displayName": "Marital Status",
                "code": "m_mrt_sts",
                "optionSet": {"id": "os_mar"},
            },
        ]
    }
    des_payload = {
        "dataElements": [
            {"id": "de_grav", "name": "Gravida", "formName": "Gravida", "code": "m_Gravida"},
            {
                "id": "de_abr",
                "name": "History of Abortion",
                "formName": "History of Abortion",
                "code": "m_abr_hist",
                "optionSet": {"id": "os_yn"},
            },
            {
                "id": "de_pain",
                "name": "Pain Assessed",
                "formName": "Pain Assessed",
                "code": "m_pain_ass",
                "optionSet": {"id": "os_yn"},
            },
            {
                "id": "de_nocode",
                "name": "Fallback No Code Element",
                "formName": "Fallback No Code Element",
            },
        ]
    }
    optionsets_payload = {
        "optionSets": [
            {
                "id": "os_yn",
                "name": "Yes/No",
                "options": [
                    {"id": "opt_y", "code": "1", "name": "Yes", "displayName": "Yes"},
                    {"id": "opt_n", "code": "0", "name": "No", "displayName": "No"},
                ],
            },
            {
                "id": "os_mar",
                "name": "Marital",
                "options": [
                    {"id": "opt_m", "code": "M", "name": "Married", "displayName": "Married"},
                    {"id": "opt_s", "code": "S", "name": "Single", "displayName": "Single"},
                ],
            },
        ]
    }
    ous_payload = {
        "organisationUnits": [
            {"id": "ou1", "name": "Addis Zemen PH", "level": 3, "path": "/root/reg/ou1", "parent": {"id": "reg", "name": "Amhara"}},
        ]
    }

    def fake_fetch(url: str):
        if "/system/info" in url:
            return _FakeResp({"version": "2.41"})
        if "/programs/" in url:
            return _FakeResp(program_payload)
        if "/trackedEntityAttributes.json" in url:
            return _FakeResp(teas_payload)
        if "/dataElements.json" in url:
            return _FakeResp(des_payload)
        if "/optionSets.json" in url:
            return _FakeResp(optionsets_payload)
        if "/organisationUnits.json" in url:
            return _FakeResp(ous_payload)
        return None

    def fake_fetch_teis(program_id, ou_mode, ou_ids, start_date, end_date, enrollment_status, temp_file, stage_max_events, **kwargs):
        stage_max_events["stg_hist"] = 1
        stage_max_events["stg_prog"] = 2
        tei = {
            "trackedEntityInstance": "tei_001",
            "attributes": [
                {"attribute": "tea_fn", "value": "Sensitive Name"},
                {"attribute": "tea_mrn", "value": "000123"},
                {"attribute": "tea_mar", "value": "Married"},
            ],
            "enrollments": [
                {
                    "enrollment": "enr_001",
                    "enrollmentDate": "2026-06-01T00:00:00.000",
                    "incidentDate": "2026-06-01T00:00:00.000",
                    "orgUnit": "ou1",
                    "status": "COMPLETED",
                    "events": [
                        {
                            "event": "ev_h1",
                            "programStage": "stg_hist",
                            "eventDate": "2026-06-01",
                            "status": "COMPLETED",
                            "dueDate": "2026-06-01",
                            "dataValues": [
                                {"dataElement": "de_grav", "value": "3"},
                                {"dataElement": "de_abr", "value": "0"},
                            ],
                        },
                        {
                            "event": "ev_p1",
                            "programStage": "stg_prog",
                            "eventDate": "2026-06-02",
                            "status": "COMPLETED",
                            "dueDate": "2026-06-02",
                            "dataValues": [
                                {"dataElement": "de_pain", "value": "opt_y"},
                                {"dataElement": "de_nocode", "value": "Mild"},
                            ],
                        },
                        {
                            "event": "ev_p2",
                            "programStage": "stg_prog",
                            "eventDate": "2026-06-03",
                            "status": "COMPLETED",
                            "dueDate": "2026-06-03",
                            "dataValues": [
                                {"dataElement": "de_pain", "value": "No"},
                            ],
                        },
                    ],
                }
            ],
        }
        temp_file.write(json.dumps(tei) + "\n")
        return 1

    exporter._fetch_with_retry = fake_fetch
    exporter._fetch_teis = fake_fetch_teis
    return exporter


def _read_csv_rows(path: Path):
    with path.open("r", encoding="utf-8-sig", newline="") as fh:
        rows = list(csv.DictReader(fh))
    return rows


class TestAnalysisExportModes(unittest.TestCase):
    def test_label_mode_is_default_and_maps_labels(self):
        exporter = _build_mock_exporter()
        with tempfile.TemporaryDirectory() as tmp:
            res = exporter.export(
                program_name="Maternal Inpatient Data",
                ou_mode="ALL",
                out_dir=tmp,
                filename="labels.csv",
            )
            self.assertEqual(res["status"], "success")
            rows = _read_csv_rows(Path(tmp) / "labels.csv")
            self.assertEqual(len(rows), 1)
            row = rows[0]

            # PII patient name excluded even though present in attributes
            self.assertNotIn("Mothers First Name", row)
            self.assertNotIn("m_mth_fst_nm", row)

            # Label columns + label option values
            self.assertEqual(row["MRN"], "000123")
            self.assertEqual(row["Marital Status"], "Married")
            self.assertEqual(row["Maternal History_Gravida"], "3")
            self.assertEqual(row["Maternal History_History of Abortion"], "No")
            self.assertEqual(row["Progress Note_1_Pain Assessed"], "Yes")
            self.assertEqual(row["Progress Note_2_Pain Assessed"], "No")
            self.assertEqual(row["Progress Note_1_Fallback No Code Element"], "Mild")

    def test_code_mode_exports_dhis2_codes_for_de_tea_and_options(self):
        exporter = _build_mock_exporter()
        with tempfile.TemporaryDirectory() as tmp:
            res = exporter.export(
                program_name="Maternal Inpatient Data",
                ou_mode="ALL",
                out_dir=tmp,
                filename="codes.csv",
                display_mode="code",
            )
            self.assertEqual(res["status"], "success")
            rows = _read_csv_rows(Path(tmp) / "codes.csv")
            self.assertEqual(len(rows), 1)
            row = rows[0]

            # PII patient name still excluded using label lookup before switching to DHIS2 codes
            self.assertNotIn("Mothers First Name", row)
            self.assertNotIn("m_mth_fst_nm", row)

            # DHIS2 codes for TEAs, stage DEs, repeatable stage DEs, and OptionSet options
            self.assertEqual(row["m_mrn"], "000123")
            self.assertEqual(row["m_mrt_sts"], "M")
            self.assertEqual(row["Maternal History_m_Gravida"], "3")
            self.assertEqual(row["Maternal History_m_abr_hist"], "0")
            self.assertEqual(row["Progress Note_1_m_pain_ass"], "1")
            self.assertEqual(row["Progress Note_2_m_pain_ass"], "0")
            # Missing DE code falls back cleanly to label
            self.assertEqual(row["Progress Note_1_Fallback No Code Element"], "Mild")

    def test_request_model_supports_display_mode_optional_default(self):
        req_default = AnalysisExportRequest(program_name="Maternal Inpatient Data")
        self.assertIsNone(req_default.display_mode)
        req_code = AnalysisExportRequest(program_name="Maternal Inpatient Data", display_mode="code")
        self.assertEqual(req_code.display_mode, "code")

    def test_worker_forwards_display_mode_to_exporter(self):
        from unittest.mock import patch
        from backend.core.database import init_db
        from backend.core.jobs.engine import JobContext
        from backend.modules.data_management import service as dm_service

        init_db()
        captured = {}

        class _FakeExporter:
            def __init__(self, **kwargs):
                pass

            def export(self, **kwargs):
                captured.update(kwargs)
                return {"status": "success", "records": 2}

        with tempfile.TemporaryDirectory() as tmp:
            ctx = JobContext(job_id="test_an_mode", module="data_management", action="analysis_data_export")
            with patch.object(dm_service, "AnalysisExportPage", _FakeExporter):
                dm_service.run_analysis_export_worker(
                    ctx,
                    base_url="https://dhis2.example.org",
                    username="admin",
                    password="secret",
                    program_name="Maternal Inpatient Data",
                    program_id="aLoraiFNkng",
                    ou_mode="ALL",
                    ou_ids=[],
                    start="",
                    end="",
                    display_mode="code",
                    output_dir=tmp,
                    filename="worker_test.csv",
                )
        self.assertEqual(ctx.status, "completed")
        self.assertEqual(captured.get("display_mode"), "code")


if __name__ == "__main__":
    unittest.main()
