"""Unit tests for OpenMRS 2.1 Legacy Concept Exporter (CM-11)."""

from __future__ import annotations

import csv
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from requests.auth import HTTPBasicAuth

from backend.modules.concepts import legacy21_exporter as exp


class _FakeResponse:
    def __init__(self, status_code: int = 200, json_data=None, text: str = "", url: str = ""):
        self.status_code = status_code
        self._json_data = json_data
        self.text = text if text else ("{}" if json_data is not None else "")
        self.url = url

    def json(self):
        if self._json_data is None:
            raise ValueError("No JSON payload")
        return self._json_data


class Legacy21ExporterTests(unittest.TestCase):
    def setUp(self):
        self.auth = HTTPBasicAuth("superman", "Admin123")
        self.base = "https://192.168.1.200/openmrs/ws/rest/v1"

    def test_fetch_forms_extracts_nested_field_concept_and_handles_nulls(self):
        """Standard OpenMRS 2.1 forms with populated formFields -> field -> concept."""
        seen_params = []

        def fake_get(url, auth, params, description, log_fn):
            seen_params.append(dict(params))
            return _FakeResponse(
                200,
                {
                    "results": [
                        {
                            "uuid": "form-1",
                            "name": "ANC Intake",
                            "resources": [{"uuid": "res-1", "name": "ANC Intake"}],
                            "formFields": [
                                {"uuid": "ff-1", "field": {"concept": {"uuid": "c-1"}}},
                                {"uuid": "ff-2", "field": {"concept": None}},
                                {"uuid": "ff-3", "field": None},
                            ],
                        },
                        {
                            "uuid": "form-2",
                            "name": "Bahmni Form 2.0",
                            "resources": None,
                            "formFields": None,
                        },
                    ]
                },
            )

        logs = []
        with patch.object(exp, "_get_with_retry", side_effect=fake_get):
            forms = exp.fetch_forms(self.base, self.auth, logs.append, lambda: False)

        self.assertEqual(len(seen_params), 1)
        self.assertEqual(seen_params[0]["v"], exp.FORM_REPRESENTATIONS[0])
        self.assertIn("field:(concept:(uuid))", seen_params[0]["v"])
        self.assertNotIn("formFields:(uuid,concept:", seen_params[0]["v"])
        self.assertEqual(forms["form-1"]["name"], "ANC Intake")
        self.assertEqual(forms["form-1"]["concepts"], ["c-1"])
        self.assertEqual(forms["form-2"]["name"], "Bahmni Form 2.0")
        self.assertEqual(forms["form-2"]["concepts"], [])

    def test_fetch_forms_falls_back_through_representations_on_http_400(self):
        """When custom reps fail with 400, falls back cleanly down to omitting ?v= (never ?v=ref)."""
        seen_v = []

        def fake_get(url, auth, params, description, log_fn):
            v = params.get("v")
            seen_v.append(v)
            if v is not None:
                return _FakeResponse(400, text="ConversionException")
            return _FakeResponse(
                200,
                {
                    "results": [
                        {"uuid": "form-ref-1", "display": "Legacy Form"},
                    ]
                },
            )

        logs = []
        with patch.object(exp, "_get_with_retry", side_effect=fake_get):
            forms = exp.fetch_forms(self.base, self.auth, logs.append, lambda: False)

        self.assertEqual(seen_v, list(exp.FORM_REPRESENTATIONS))
        self.assertNotIn("ref", seen_v)
        self.assertEqual(forms, {"form-ref-1": {"name": "Legacy Form", "concepts": []}})

    def test_fetch_forms_from_index_500_ends_pagination_cleanly(self):
        """OpenMRS end-of-list HTTP 500 with fromIndex/toIndex ends pagination without fallback."""
        calls = []

        def fake_get(url, auth, params, description, log_fn):
            calls.append(dict(params))
            if params["startIndex"] == 0:
                return _FakeResponse(
                    200,
                    {
                        "results": [
                            {"uuid": f"f-{i}", "name": f"Form {i}", "formFields": []}
                            for i in range(exp.PAGE_LIMIT)
                        ]
                    },
                )
            return _FakeResponse(
                500,
                text="java.lang.IllegalArgumentException: fromIndex(100) > toIndex(100)",
            )

        with patch.object(exp, "_get_with_retry", side_effect=fake_get):
            forms = exp.fetch_forms(self.base, self.auth, lambda m: None, lambda: False)

        self.assertEqual(len(forms), exp.PAGE_LIMIT)
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[1]["v"], exp.FORM_REPRESENTATIONS[0])

    def test_export_continues_with_all_concepts_if_forms_endpoint_fails(self):
        """A /form failure (e.g. HTTP 403 or broken forms) must NOT discard fetched concepts."""
        sample_concepts = [
            {
                "uuid": "c-100",
                "conceptId": 100,
                "datatype": {"name": "Coded"},
                "names": [
                    {"display": "Delivery Mode", "conceptNameType": "FULLY_SPECIFIED"},
                    {"display": "Del Mode", "conceptNameType": "SHORT"},
                ],
                "answers": [{"display": "SVD"}, {"display": "C/S"}],
            },
            {
                "uuid": "c-101",
                "conceptId": 101,
                "datatype": {"name": "Text"},
                "names": None,
                "answers": None,
            },
        ]

        logs = []
        with tempfile.TemporaryDirectory() as tmpdir:
            with (
                patch.object(
                    exp.requests,
                    "get",
                    return_value=_FakeResponse(
                        200,
                        {"authenticated": True, "user": {"display": "superman"}},
                        url=f"{self.base}/session",
                    ),
                ),
                patch.object(exp, "fetch_all_concepts", return_value=sample_concepts),
                patch.object(exp, "fetch_forms", return_value=None),
            ):
                res = exp.export_legacy21_concepts(
                    base_url="https://192.168.1.200/openmrs",
                    username="superman",
                    password="secret",
                    out_dir=tmpdir,
                    filename="hospital_concepts.csv",
                    log_fn=logs.append,
                )

            self.assertEqual(res["status"], "completed")
            self.assertEqual(res["total_concepts"], 2)
            self.assertEqual(res["total_forms"], 0)
            self.assertTrue(any("continuing concept export without form mappings" in m for m in logs))

            csv_path = Path(res["output_file"])
            self.assertTrue(csv_path.exists())
            with open(csv_path, encoding="utf-8") as fh:
                rows = list(csv.reader(fh))

            self.assertEqual(
                rows[0],
                [
                    "EMR Concept Fully Specified Name",
                    "EMR Concept short name",
                    "EMR Concept UUID",
                    "EMR Concept ID",
                    "EMR concept Data Type",
                    "EMR Options (Answers)",
                    "EMR Form Name",
                    "EMR Form UUID",
                ],
            )
            self.assertEqual(
                rows[1],
                ["Delivery Mode", "Del Mode", "c-100", "100", "Coded", "SVD; C/S", "", ""],
            )
            self.assertEqual(rows[2], ["", "", "c-101", "101", "Text", "", "", ""])

    def test_export_writes_form_mappings_when_forms_have_field_concepts(self):
        """End-to-end export populates EMR Form Name and EMR Form UUID from field.concept."""
        sample_concepts = [
            {
                "uuid": "c-1",
                "conceptId": 1,
                "datatype": {"name": "Numeric"},
                "names": [{"display": "Weight", "conceptNameType": "FULLY_SPECIFIED"}],
                "answers": [],
            }
        ]
        forms_data = {"form-uuid-1": {"name": "Vitals Form", "concepts": ["c-1"]}}

        with tempfile.TemporaryDirectory() as tmpdir:
            with (
                patch.object(
                    exp.requests,
                    "get",
                    return_value=_FakeResponse(
                        200,
                        {"authenticated": True, "user": {"display": "superman"}},
                        url=f"{self.base}/session",
                    ),
                ),
                patch.object(exp, "fetch_all_concepts", return_value=sample_concepts),
                patch.object(exp, "fetch_forms", return_value=forms_data),
            ):
                res = exp.export_legacy21_concepts(
                    base_url="https://192.168.1.200/openmrs",
                    username="superman",
                    password="secret",
                    out_dir=tmpdir,
                    filename="with_forms.csv",
                )

            self.assertEqual(res["total_forms"], 1)
            with open(res["output_file"], encoding="utf-8") as fh:
                rows = list(csv.reader(fh))
            self.assertEqual(rows[1][6], "Vitals Form")
            self.assertEqual(rows[1][7], "form-uuid-1")


if __name__ == "__main__":
    unittest.main()
