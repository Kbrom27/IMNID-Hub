"""Tests for CM-07 gentle, fast OpenMRS 3 concept exporter."""
from __future__ import annotations

import json
import unittest
from pathlib import Path
import tempfile
from unittest.mock import MagicMock, patch

from backend.modules.concepts import openmrs_concept_exporter as exp
from backend.modules.concepts.openmrs_importer import OpenMRSClient


def _sample_raw_concept(idx: int, is_set: bool = False) -> dict:
    return {
        "uuid": f"00000000-0000-4000-8000-{idx:012d}",
        "conceptId": idx,
        "display": f"Concept {idx}",
        "set": is_set,
        "descriptions": [{"description": "Huge unused description payload"}],
        "mappings": [{"display": "CIEL:12345"}],
        "auditInfo": {"creator": "admin"},
        "names": [
            {"name": f"Concept {idx}", "conceptNameType": "FULLY_SPECIFIED", "locale": "en"},
            {"name": f"C{idx}", "conceptNameType": "SHORT", "locale": "en"},
        ],
        "datatype": {"display": "N/A" if is_set else "Text", "uuid": "dt-uuid"},
        "conceptClass": {"display": "ConvSet" if is_set else "Finding", "uuid": "cc-uuid"},
        "answers": [{"uuid": "ans-1", "display": "Yes"}],
    }


class TestOpenmrsConceptExporter(unittest.TestCase):
    def test_uses_custom_rep_limit_250_emits_set_and_pauses_between_pages(self):
        client = OpenMRSClient("http://o3.local", "admin", "secret")
        calls = []

        def fake_get(url, params=None, timeout=60):
            calls.append((url, params))
            r = MagicMock(status_code=200)
            r.raise_for_status = MagicMock()
            if params is not None:
                r.json.return_value = {
                    "results": [_sample_raw_concept(1, is_set=True)],
                    "links": [{"rel": "next", "uri": "http://o3.local/ws/rest/v1/concept?startIndex=1"}],
                }
            else:
                r.json.return_value = {
                    "results": [_sample_raw_concept(2, is_set=False)],
                    "links": [],
                }
            return r

        client.session.get = fake_get
        with tempfile.TemporaryDirectory() as tmp, patch.object(exp.time, "sleep") as mock_sleep:
            res = exp.export_all_concepts(
                client=client,
                out_dir=Path(tmp),
                export_format="json",
                page_delay_sec=0.05,
            )
            self.assertEqual(res["status"], "completed")
            self.assertEqual(res["total_concepts"], 2)
            # First request uses narrow custom representation & balanced limit=250
            self.assertEqual(calls[0][1]["v"], exp.CONCEPT_EXPORT_CUSTOM_REP)
            self.assertEqual(calls[0][1]["limit"], 250)
            # Polite pause once between page 1 and page 2 (not after final page)
            mock_sleep.assert_called_once_with(0.05)

            data = json.loads(Path(res["output_file"]).read_text(encoding="utf-8"))
            self.assertEqual(len(data), 2)
            self.assertTrue(data[0]["set"])
            self.assertFalse(data[1]["set"])
            self.assertNotIn("descriptions", data[0])
            self.assertNotIn("mappings", data[0])

    def test_falls_back_to_full_and_limit_100_when_server_rejects_custom(self):
        client = OpenMRSClient("http://o3.local", "admin", "secret")
        seen_params = []

        def fake_get(url, params=None, timeout=60):
            seen_params.append(dict(params or {}))
            if params and (params.get("limit") == 250 or str(params.get("v", "")).startswith("custom:")):
                r = MagicMock(status_code=400, text="Bad representation or limit")
                return r
            r = MagicMock(status_code=200)
            r.raise_for_status = MagicMock()
            r.json.return_value = {"results": [_sample_raw_concept(10)], "links": []}
            return r

        client.session.get = fake_get
        with tempfile.TemporaryDirectory() as tmp:
            res = exp.export_all_concepts(
                client=client,
                out_dir=Path(tmp),
                export_format="csv",
                page_delay_sec=0.0,
            )
        self.assertEqual(res["status"], "completed")
        self.assertEqual(res["total_concepts"], 1)
        self.assertEqual(seen_params[0]["limit"], 250)
        self.assertEqual(seen_params[1]["limit"], 100)
        self.assertEqual(seen_params[2], {"v": "full", "limit": 100})

    def test_retries_once_on_transient_503(self):
        client = OpenMRSClient("http://o3.local", "admin", "secret")
        attempts = {"n": 0}

        def fake_get(url, params=None, timeout=60):
            attempts["n"] += 1
            if attempts["n"] == 1:
                return MagicMock(status_code=503, text="Service temporarily busy")
            r = MagicMock(status_code=200)
            r.raise_for_status = MagicMock()
            r.json.return_value = {"results": [_sample_raw_concept(7)], "links": []}
            return r

        client.session.get = fake_get
        with tempfile.TemporaryDirectory() as tmp, patch.object(exp, "_TRANSIENT_RETRY_DELAY_SEC", 0.0):
            res = exp.export_all_concepts(
                client=client,
                out_dir=Path(tmp),
                export_format="json",
                page_delay_sec=0.0,
            )
        self.assertEqual(attempts["n"], 2)
        self.assertEqual(res["status"], "completed")
        self.assertEqual(res["total_concepts"], 1)


if __name__ == "__main__":
    unittest.main()
