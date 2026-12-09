"""Tests for MOH Aggregate Exporter facility scope (IMNID Facilities vs All Facilities)."""

from __future__ import annotations

import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import openpyxl
import pandas as pd
from pydantic import ValidationError

from backend.core.jobs.engine import JobContext
from backend.modules.hmis.moh_aggregate import (
    MohAggregatePipeline,
    normalize_facility_scope,
)
from backend.modules.hmis.router import MohAggregateRunRequest
from backend.modules.hmis.service import run_moh_aggregate_worker


class _DummyCtx(JobContext):
    def __init__(self) -> None:
        self.job_id = "moh-agg-test"
        self.logs = []
        self.artifacts = {}
        self.result_file = None
        self._lock = threading.RLock()

    def log(self, message: str, level: str = "INFO") -> None:
        self.logs.append((level, message))

    def update_progress(
        self, progress: int, total: int = 100, message: str = "", **kwargs
    ) -> None:
        pass

    def is_canceled(self) -> bool:
        return False


def _make_fake_session(org_units, analytics_rows):
    session = MagicMock()

    def fake_get(url, params=None, timeout=None):
        resp = MagicMock()
        resp.status_code = 200
        resp.headers = {"Content-Type": "application/json"}
        resp.raise_for_status = MagicMock()

        if url.endswith("/api/me"):
            resp.json.return_value = {"name": "Test Admin"}
        elif url.endswith("/api/organisationUnits.json"):
            resp.json.return_value = {
                "organisationUnits": org_units,
                "pager": {"page": 1, "pageCount": 1},
            }
        elif "/api/analytics.csv" in url:
            resp.headers = {"Content-Type": "text/csv;charset=UTF-8"}
            ou_dim = next(
                (p.split("ou:", 1)[1] for p in url.split("dimension=")[1:] if p.startswith("ou:")),
                "",
            )
            ou_param = ou_dim.split("&", 1)[0]
            requested_ids = {x for x in ou_param.split(";") if x}
            lines = ["Data,Period,Organisation unit,Value"]
            for row in analytics_rows:
                if row["ou"] in requested_ids:
                    lines.append(f"lzhOxCHJMOV,{row['pe']},{row['ou']},{row['val']}")
            resp.text = "\n".join(lines) + "\n"
        else:
            resp.json.return_value = {}
        return resp

    session.get.side_effect = fake_get
    session.post.return_value = MagicMock(status_code=200)
    return session


class TestMohAggregateFacilityScope(unittest.TestCase):
    def test_normalize_facility_scope(self):
        self.assertEqual(normalize_facility_scope(None), "imnid")
        self.assertEqual(normalize_facility_scope(""), "imnid")
        self.assertEqual(normalize_facility_scope("imnid"), "imnid")
        self.assertEqual(normalize_facility_scope(" ALL "), "all")
        with self.assertRaises(ValueError):
            normalize_facility_scope("unknown")

    def test_request_model_defaults_and_validation(self):
        default_req = MohAggregateRunRequest()
        self.assertEqual(default_req.facility_scope, "imnid")

        all_req = MohAggregateRunRequest(facility_scope="all")
        self.assertEqual(all_req.facility_scope, "all")

        with self.assertRaises(ValidationError):
            MohAggregateRunRequest(facility_scope="invalid_scope")

    def test_imnid_scope_filters_to_mapped_facilities_only(self):
        org_units = [
            {"id": "ou_imnid_1", "displayName": "Adama Hospital Medical College", "level": 4},
            {"id": "ou_other_1", "displayName": "Non IMNID Clinic", "level": 5},
        ]
        analytics_rows = [
            {"ou": "ou_imnid_1", "pe": "201808", "val": 120},
            {"ou": "ou_other_1", "pe": "201808", "val": 45},
        ]
        session = _make_fake_session(org_units, analytics_rows)

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            mapping_path = tmp / "mapping.xlsx"
            pd.DataFrame({"MOH Facility Name": ["Adama Hospital Medical College"]}).to_excel(
                mapping_path, index=False
            )

            with patch(
                "backend.modules.hmis.moh_aggregate.requests.Session",
                return_value=session,
            ):
                pipeline = MohAggregatePipeline(
                    base_url="https://moh.example.org",
                    username="u",
                    password="p",
                    data_element_uid="lzhOxCHJMOV",
                    mapping_file=str(mapping_path),
                    output_dir=str(tmp),
                    periods="201808",
                    output_name="out_imnid",
                    facility_scope="imnid",
                )
                xlsx_path, csv_path = pipeline.run()

            df_csv = pd.read_csv(csv_path)
            self.assertEqual(df_csv["Org Unit ID"].tolist(), ["ou_imnid_1"])
            self.assertEqual(df_csv["MOH Facility Name"].tolist(), ["Adama Hospital Medical College"])
            self.assertEqual(float(df_csv["201808"].iloc[0]), 120.0)

            wb = openpyxl.load_workbook(xlsx_path)
            meta_rows = {row[0]: row[1] for row in wb["Metadata"].iter_rows(min_row=2, values_only=True)}
            self.assertEqual(meta_rows["Facility Scope"], "IMNID Facilities")
            self.assertEqual(meta_rows["Matched Facilities"], "1")

    def test_all_scope_exports_all_facilities_without_mapping_filter(self):
        org_units = [
            {"id": "ou_imnid_1", "displayName": "Adama Hospital Medical College", "level": 4},
            {"id": "ou_other_1", "displayName": "Non IMNID Clinic", "level": 5},
            {"id": "ou_other_2", "displayName": "Regional Health Center", "level": 5},
        ]
        analytics_rows = [
            {"ou": "ou_imnid_1", "pe": "201808", "val": 120},
            {"ou": "ou_other_1", "pe": "201808", "val": 45},
            {"ou": "ou_other_2", "pe": "201808", "val": 30},
        ]
        session = _make_fake_session(org_units, analytics_rows)

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            with patch(
                "backend.modules.hmis.moh_aggregate.requests.Session",
                return_value=session,
            ):
                pipeline = MohAggregatePipeline(
                    base_url="https://moh.example.org",
                    username="u",
                    password="p",
                    data_element_uid="lzhOxCHJMOV",
                    mapping_file="",
                    output_dir=str(tmp),
                    periods="201808",
                    facility_scope="all",
                )
                xlsx_path, csv_path = pipeline.run()

            self.assertTrue(xlsx_path.endswith("N_NICU_admissions_all_facilities.xlsx"))
            df_csv = pd.read_csv(csv_path)
            self.assertEqual(
                set(df_csv["Org Unit ID"].tolist()),
                {"ou_imnid_1", "ou_other_1", "ou_other_2"},
            )
            self.assertEqual(len(df_csv), 3)

            wb = openpyxl.load_workbook(xlsx_path)
            meta_rows = {row[0]: row[1] for row in wb["Metadata"].iter_rows(min_row=2, values_only=True)}
            self.assertEqual(meta_rows["Facility Scope"], "All Facilities")
            self.assertEqual(meta_rows["Matched Facilities"], "3")
            self.assertEqual(meta_rows["Unmatched Names"], "0")

    def test_worker_skips_mapping_file_and_sets_default_filename_for_all_scope(self):
        org_units = [
            {"id": "ou_1", "displayName": "Hospital One", "level": 4},
            {"id": "ou_2", "displayName": "Hospital Two", "level": 5},
        ]
        analytics_rows = [
            {"ou": "ou_1", "pe": "201808", "val": 10},
            {"ou": "ou_2", "pe": "201808", "val": 20},
        ]
        session = _make_fake_session(org_units, analytics_rows)
        ctx = _DummyCtx()

        with tempfile.TemporaryDirectory() as tmpdir:
            with patch(
                "backend.modules.hmis.moh_aggregate.requests.Session",
                return_value=session,
            ):
                result = run_moh_aggregate_worker(
                    ctx=ctx,
                    base_url="https://moh.example.org",
                    username="u",
                    password="p",
                    data_element_uid="lzhOxCHJMOV",
                    mapping_file="nonexistent_file.xlsx",
                    output_dir=tmpdir,
                    periods="201808",
                    facility_scope="all",
                )

            self.assertEqual(result["facility_scope"], "all")
            self.assertEqual(result["matched_facilities"], 2)
            self.assertEqual(result["filename"], "N_NICU_admissions_all_facilities.xlsx")
            self.assertTrue(Path(result["output_xlsx"]).is_file())
            self.assertTrue(Path(result["output_csv"]).is_file())


if __name__ == "__main__":
    unittest.main()
