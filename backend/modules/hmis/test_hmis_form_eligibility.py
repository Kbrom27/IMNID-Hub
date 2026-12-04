"""Tests for HMIS form-completion eligibility filters across Bahmni, OpenMRS 3, DHIS2, and CSV.

Verifies:
  - RMH Report (01.2) and Delivery Register ONLY count visits/enrollments with a
    filled Delivery Summary form (across form-name variants).
  - NCH Report (04.2) and NICU Register ONLY count visits/enrollments with a
    filled NICU / Neonatal Admission Care Form (across form-name variants).
  - Mistakenly started visits (empty or with only other forms like Vitals,
    Triage, Labour Management, Progress, Discharge) are excluded and never
    trigger synthetic 'Spontaneous' or raw-TEI fallbacks.
"""
from __future__ import annotations

import csv
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import openpyxl
import pandas as pd

from backend.core.jobs.engine import JobContext
from backend.modules.hmis.eligibility import (
    filter_delivery_summary_df,
    filter_nicu_admission_df,
    is_delivery_summary_label,
    is_nicu_admission_label,
)
from backend.modules.hmis.bahmni_service import (
    run_nh_aggregate_report_bahmni_worker,
    run_nh_neonatal_register_bahmni_worker,
    run_rmh_aggregate_report_bahmni_worker,
    run_rmh_delivery_register_bahmni_worker,
)
from backend.modules.hmis.openmrs_service import (
    run_nh_aggregate_report_openmrs_worker,
    run_nh_neonatal_register_openmrs_worker,
    run_rmh_aggregate_report_openmrs_worker,
    run_rmh_delivery_register_openmrs_worker,
)
from backend.modules.hmis.rmh_delivery_register import filter_df as filter_rmh_csv_df
from backend.modules.hmis.nh_neonatal_register import filter_df as filter_nh_csv_df
from backend.modules.hmis.rmh_delivery_register_dhis2 import (
    TEIFetcher as RMHTEIFetcher,
    generate_excel as generate_rmh_dhis2_excel,
)
from backend.modules.hmis.nh_neonatal_register_dhis2 import (
    TEIFetcher as NHTEIFetcher,
    generate_excel as generate_nh_dhis2_excel,
)
from backend.modules.hmis import rmh_aggregate_report as rmh_agg
from backend.modules.hmis import nh_aggregate_report as nh_agg
from backend.modules.interop.config import DETAIL_COLUMNS, MATERNAL_PROGRAM, NEONATAL_PROGRAM


class _DummyCtx(JobContext):
    def __init__(self) -> None:
        self.job_id = "hmis-elig-test"
        self.logs = []
        self.artifacts = {}
        self.result_file = None

    def log(self, message: str, level: str = "INFO") -> None:
        self.logs.append((level, message))

    def update_progress(self, progress: int, total: int = 100, message: str = "", **kwargs) -> None:
        pass

    def is_canceled(self) -> bool:
        return False


def _base_emr_row(program: str, pid: str, first: str, last: str, gender: str, age: str, visit_date: str):
    row = {c: "" for c in DETAIL_COLUMNS}
    row.update({
        "patient_uuid": f"uuid-{pid}",
        "patient_display": f"{pid} - {first} {last}",
        "patient_id": pid,
        "org_unit": "Hospital A",
        "Record ID": f"HOSP0000{pid}",
        "program": program,
        "first_name": first,
        "family_name": last,
        "age": age,
        "gender": gender,
        "birth_date": "2026-03-10" if program == NEONATAL_PROGRAM else "1998-05-01",
        "city_village": "Kebele 01",
        "state_province": "Tigray",
        "visit_date": visit_date,
    })
    return row


class TestHmisFormEligibility(unittest.TestCase):
    def test_form_label_matching_variants_and_exclusions(self):
        # Delivery Summary positives
        for lbl in (
            "Delivery summary",
            "Delivery Summary",
            "Delivery summary form",
            "Delivery summary form form",
            "Delivery summary Section",
            "Delivery summary.",
            "Maternal Delivery Summary Form",
            "DeliverySummary",
        ):
            self.assertTrue(is_delivery_summary_label(lbl), msg=f"Should match Delivery Summary: {lbl!r}")

        # Delivery Summary negatives (other maternal/discharge forms)
        for lbl in (
            "Discharge Summary",
            "Maternal Discharge Summary",
            "Delivery Monitoring partograph",
            "Instrumental Delivery form",
            "Labour Management",
            "Delivery note",
            "Maternal History",
            "Postpartum care",
            "APH CHART",
            "Vitals",
        ):
            self.assertFalse(is_delivery_summary_label(lbl), msg=f"Must NOT match Delivery Summary: {lbl!r}")

        # NICU Admission Care Form positives
        for lbl in (
            "NICU Admission Careform",
            "NICU Admission Care Form",
            "NICU admission form",
            "NICU Admission Careform form",
            "NICU Admission Careform Section",
            "NICU Admission",
            "Neonatal Admission Care Form",
            "Neonatal Admission Careform",
            "Neonatal Admission Form",
            "Newborn Admission Care Form",
        ):
            self.assertTrue(is_nicu_admission_label(lbl), msg=f"Should match NICU Admission: {lbl!r}")

        # NICU Admission negatives (other neonatal/triage/maternal forms)
        for lbl in (
            "Admission Details",
            "NICU Progress Care Form",
            "Progress care form for Referral Hospitals",
            "Discharge care form",
            "Discharge FORM NICU",
            "Neonatal Discharge care form",
            "Neonatal referral form",
            "KMC ward follow up sheet",
            "Nurse followup Sheet",
            "Central Triage Form",
            "Disposition Set",
            "Vital Sign for Neonates",
            "Vitals",
            "Integrated Antenatal; Labor; Delivery; Newborn and post natal care card Form",
        ):
            self.assertFalse(is_nicu_admission_label(lbl), msg=f"Must NOT match NICU Admission: {lbl!r}")

    def test_bahmni_rmh_report_and_delivery_register_exclude_visits_without_delivery_summary(self):
        with tempfile.TemporaryDirectory() as td:
            in_csv = Path(td) / "bahmni_maternal_mixed.csv"
            # Row 1: valid delivery with Delivery Summary filled
            r_valid = _base_emr_row(MATERNAL_PROGRAM, "1001", "Almaz", "Bekele", "F", "25", "2026-03-15")
            r_valid.update({
                "Date of Delivery? [Delivery summary]": "2026-03-15",
                "Mode of Delivery maternal?? [Delivery summary form]": "Cesarean Section (C-section).",
                "birth outcome? [Delivery summary form]": "Alive.",
                "Mode of delivery [Labour Management]": "Spontaneous Vaginal Delivery (SVD)",
                "Temperature [Vitals]": "36.7",
            })
            # Row 2: mistakenly started Delivery visit with ONLY Labour Management + Vitals (NO Delivery Summary!)
            r_labour_only = _base_emr_row(MATERNAL_PROGRAM, "1002", "Tigist", "Tadesse", "F", "24", "2026-03-16")
            r_labour_only.update({
                "Mode of delivery [Labour Management]": "Spontaneous Vaginal Delivery (SVD)",
                "Temperature [Vitals]": "36.8",
            })
            # Row 3: completely empty mistakenly started Delivery visit
            r_empty = _base_emr_row(MATERNAL_PROGRAM, "1003", "Hana", "Girma", "F", "27", "2026-03-17")

            fieldnames = list(r_valid.keys())
            with in_csv.open("w", newline="", encoding="utf-8-sig") as fh:
                w = csv.DictWriter(fh, fieldnames=fieldnames)
                w.writeheader()
                for r in (r_valid, r_labour_only, r_empty):
                    w.writerow({k: r.get(k, "") for k in fieldnames})

            reg_res = run_rmh_delivery_register_bahmni_worker(
                _DummyCtx(),
                input_file=str(in_csv),
                facility_name="Hospital A",
                output_filename="del_reg.xlsx",
                output_dir=td,
            )
            self.assertEqual(reg_res["total_records"], 1)
            self.assertEqual(reg_res["tallies"]["Total deliveries"], 1)
            self.assertEqual(reg_res["tallies"]["C/S count"], 1)
            self.assertEqual(reg_res["tallies"]["SVD count"], 0)

            rep_res = run_rmh_aggregate_report_bahmni_worker(
                _DummyCtx(),
                input_file=str(in_csv),
                period="201807",
                facility_name="Hospital A",
                output_filename="rmh_rep.xlsx",
                output_dir=td,
            )
            self.assertEqual(rep_res["total_records"], 1)
            self.assertEqual(rep_res["values"].get("L&D_SBA.1."), 1)
            self.assertEqual(rep_res["values"].get("MAT_CS.1."), 1)

            # All-empty batch must yield 0 (no fabricated 'Spontaneous'!)
            empty_csv = Path(td) / "bahmni_maternal_all_empty.csv"
            with empty_csv.open("w", newline="", encoding="utf-8-sig") as fh:
                w = csv.DictWriter(fh, fieldnames=list(r_empty.keys()))
                w.writeheader()
                w.writerow(r_empty)

            reg_empty = run_rmh_delivery_register_bahmni_worker(
                _DummyCtx(),
                input_file=str(empty_csv),
                facility_name="Hospital A",
                output_filename="del_reg_empty.xlsx",
                output_dir=td,
            )
            self.assertEqual(reg_empty["total_records"], 0)
            self.assertEqual(reg_empty["tallies"]["Total deliveries"], 0)
            self.assertEqual(reg_empty["tallies"]["SVD count"], 0)

            rep_empty = run_rmh_aggregate_report_bahmni_worker(
                _DummyCtx(),
                input_file=str(empty_csv),
                period="201807",
                facility_name="Hospital A",
                output_filename="rmh_rep_empty.xlsx",
                output_dir=td,
            )
            self.assertEqual(rep_empty["total_records"], 0)
            self.assertEqual(rep_empty["values"].get("L&D_SBA.1."), 0)

    def test_bahmni_nch_report_and_nicu_register_exclude_visits_without_nicu_admission(self):
        with tempfile.TemporaryDirectory() as td:
            in_csv = Path(td) / "bahmni_nicu_mixed.csv"
            # Row 1: valid NICU admission with NICU Admission Careform filled
            r_valid = _base_emr_row(NEONATAL_PROGRAM, "2001", "Baby", "One", "M", "0", "2026-03-15")
            r_valid.update({
                "Date of Admission n? [NICU Admission Careform form]": "2026-03-15",
                "Birth Weight n?? [NICU Admission Careform form]": "1900",
                "Cord Chlorhexidine Administered? [NICU Admission Careform form]": "Yes.",
                "Temperature [Vitals]": "36.5",
                "Jaundice [NICU Progress Care Form]": "No",
            })
            # Row 2: mistakenly started NICU visit with ONLY Vitals + NICU Progress Care Form (NO NICU Admission!)
            r_progress_only = _base_emr_row(NEONATAL_PROGRAM, "2002", "Baby", "Two", "F", "0", "2026-03-16")
            r_progress_only.update({
                "Temperature [Vitals]": "36.6",
                "Jaundice [NICU Progress Care Form]": "No",
            })
            # Row 3: completely empty mistakenly started NICU visit (still has birth_date & visit_date!)
            r_empty = _base_emr_row(NEONATAL_PROGRAM, "2003", "Baby", "Three", "M", "0", "2026-03-17")

            fieldnames = list(r_valid.keys())
            with in_csv.open("w", newline="", encoding="utf-8-sig") as fh:
                w = csv.DictWriter(fh, fieldnames=fieldnames)
                w.writeheader()
                for r in (r_valid, r_progress_only, r_empty):
                    w.writerow({k: r.get(k, "") for k in fieldnames})

            reg_res = run_nh_neonatal_register_bahmni_worker(
                _DummyCtx(),
                input_file=str(in_csv),
                facility_name="Hospital A",
                output_filename="nicu_reg.xlsx",
                output_dir=td,
            )
            self.assertEqual(reg_res["total_records"], 1)

            rep_res = run_nh_aggregate_report_bahmni_worker(
                _DummyCtx(),
                input_file=str(in_csv),
                period="201807",
                facility_name="Hospital A",
                output_filename="nch_rep.xlsx",
                output_dir=td,
            )
            self.assertEqual(rep_res["total_records"], 1)
            self.assertEqual(rep_res["values"].get("CH_TX_NICUA."), 1)

        # Also verify against the real hospital sample NICU AxRH.csv (18 rows, only 1 with Neonatal Admission Care Form)
        real_nicu_csv = Path("backend/modules/interop/Resources/NICU AxRH.csv")
        if real_nicu_csv.is_file():
            raw_df = pd.read_csv(real_nicu_csv, dtype=str)
            filtered_df, excluded = filter_nicu_admission_df(raw_df)
            self.assertEqual(len(raw_df), 18)
            self.assertEqual(len(filtered_df), 1)
            self.assertEqual(excluded, 17)

    def test_openmrs3_reports_and_registers_enforce_form_eligibility(self):
        with tempfile.TemporaryDirectory() as td:
            # Maternal OpenMRS 3 CSV: 1 valid Delivery Summary + 1 empty Delivery visit
            m_csv = Path(td) / "o3_maternal.csv"
            m_df = pd.DataFrame([
                {
                    "org_unit": "O3 Hosp",
                    "visit_date": "2026-03-15",
                    "patient_id": "M001",
                    "age": "26",
                    "gender": "F",
                    "Date of Delivery [Delivery summary]": "2026-03-15",
                    "Mode of Delivery maternal [Delivery summary]": "Spontaneous Vaginal Delivery (SVD)",
                    "birth outcome [Delivery summary]": "Alive",
                },
                {
                    "org_unit": "O3 Hosp",
                    "visit_date": "2026-03-16",
                    "patient_id": "M002",
                    "age": "23",
                    "gender": "F",
                    "Date of Delivery [Delivery summary]": "",
                    "Mode of Delivery maternal [Delivery summary]": "",
                    "birth outcome [Delivery summary]": "",
                },
            ])
            m_df.to_csv(m_csv, index=False)

            o3_reg = run_rmh_delivery_register_openmrs_worker(
                _DummyCtx(), input_file=str(m_csv), facility_name="O3 Hosp", output_filename="o3_del.xlsx", output_dir=td
            )
            self.assertEqual(o3_reg["total_records"], 1)

            o3_rep = run_rmh_aggregate_report_openmrs_worker(
                _DummyCtx(), input_file=str(m_csv), period="201807", facility_name="O3 Hosp", output_filename="o3_rmh.xlsx", output_dir=td
            )
            self.assertEqual(o3_rep["total_records"], 1)
            self.assertEqual(o3_rep["values"].get("L&D_SBA.1."), 1)

            # Neonatal OpenMRS 3 CSV: 1 valid NICU Admission + 1 empty NICU visit (with birth_date + Vitals only)
            n_csv = Path(td) / "o3_nicu.csv"
            n_df = pd.DataFrame([
                {
                    "org_unit": "O3 Hosp",
                    "visit_date": "2026-03-15",
                    "patient_id": "N001",
                    "birth_date": "2026-03-15",
                    "gender": "M",
                    "Date of Admission n [NICU Admission Careform]": "2026-03-15",
                    "Birth Weight n [NICU Admission Careform]": "2100",
                    "Temperature (c) [Vitals]": "36.5",
                },
                {
                    "org_unit": "O3 Hosp",
                    "visit_date": "2026-03-16",
                    "patient_id": "N002",
                    "birth_date": "2026-03-16",
                    "gender": "F",
                    "Date of Admission n [NICU Admission Careform]": "",
                    "Birth Weight n [NICU Admission Careform]": "",
                    "Temperature (c) [Vitals]": "36.8",
                },
            ])
            n_df.to_csv(n_csv, index=False)

            o3_nreg = run_nh_neonatal_register_openmrs_worker(
                _DummyCtx(), input_file=str(n_csv), facility_name="O3 Hosp", output_filename="o3_nicu.xlsx", output_dir=td
            )
            self.assertEqual(o3_nreg["total_records"], 1)

            o3_nrep = run_nh_aggregate_report_openmrs_worker(
                _DummyCtx(), input_file=str(n_csv), period="201807", facility_name="O3 Hosp", output_filename="o3_nch.xlsx", output_dir=td
            )
            self.assertEqual(o3_nrep["total_records"], 1)
            self.assertEqual(o3_nrep["values"].get("CH_TX_NICUA."), 1)

    def test_dhis2_reports_and_registers_exclude_enrollments_without_required_stage_values(self):
        # 1. RMH DHIS2 TEIFetcher + generate_excel + fetch_tracker_df
        meta_rmh = MagicMock()
        meta_rmh.program_name = "Maternal Inpatient Data"
        meta_rmh.ou_name.return_value = "Hosp 1"
        meta_rmh.ou_parent.return_value = "Region 1"
        meta_rmh.attr_uid_to_col = {"aAge": "Age"}
        meta_rmh.stage_uid_to_name = {"sDel": "Delivery summary", "sHist": "Maternal History"}
        meta_rmh.de_uid_to_col = {
            ("sDel", "dMode"): "Delivery summary_Mode of Delivery maternal",
            ("sHist", "dGa"): "Maternal History_Gestational Age (From LMP in weeks)",
        }
        meta_rmh.de_uid_to_opts = {}

        teis_rmh = [
            # Eligible: has filled Delivery summary data value
            {
                "trackedEntity": "tei-1",
                "orgUnit": "ou1",
                "attributes": [{"attribute": "aAge", "value": "24"}],
                "enrollments": [{
                    "enrollment": "e1", "enrolledAt": "2026-03-15", "status": "ACTIVE",
                    "events": [{
                        "event": "ev1", "programStage": "sDel", "occurredAt": "2026-03-15", "status": "COMPLETED",
                        "dataValues": [{"dataElement": "dMode", "value": "Spontaneous Vaginal Delivery (SVD)"}],
                    }],
                }],
            },
            # Ineligible: auto-generated EMPTY Delivery summary event (0 dataValues) + Maternal History only
            {
                "trackedEntity": "tei-2",
                "orgUnit": "ou1",
                "attributes": [{"attribute": "aAge", "value": "29"}],
                "enrollments": [{
                    "enrollment": "e2", "enrolledAt": "2026-03-16", "status": "ACTIVE",
                    "events": [
                        {"event": "ev2a", "programStage": "sDel", "occurredAt": "2026-03-16", "status": "SCHEDULE", "dataValues": []},
                        {"event": "ev2b", "programStage": "sHist", "occurredAt": "2026-03-16", "status": "ACTIVE",
                         "dataValues": [{"dataElement": "dGa", "value": "39"}]},
                    ],
                }],
            },
        ]

        rmh_fetcher = RMHTEIFetcher(MagicMock(api_version=40), meta_rmh)
        rmh_df = rmh_fetcher.to_dataframe(teis_rmh)
        self.assertEqual(len(rmh_df), 1)
        self.assertEqual(rmh_df.iloc[0]["tei_id"], "tei-1")

        # generate_excel with ONLY ineligible TEI must produce empty register (NOT fall back to raw TEI!)
        with tempfile.TemporaryDirectory() as td:
            out_xlsx = Path(td) / "empty_rmh_dhis2.xlsx"
            ineligible_df = pd.DataFrame([{
                "tei_id": "tei-2",
                "org_unit": "Hosp 1",
                "enrollment_date": "2026-03-16",
                "Delivery summary_event_id": "ev2a",
                "Delivery summary_event_date": "2026-03-16",
                "Maternal History_Gestational Age (From LMP in weeks)": "39",
            }])
            args = SimpleNamespace(output=str(out_xlsx), sheet_per_facility=False)
            generate_rmh_dhis2_excel(ineligible_df, args, meta_rmh, "Hosp 1")
            self.assertTrue(out_xlsx.is_file())
            wb = openpyxl.load_workbook(out_xlsx)
            self.assertIn("Tally Summary", wb.sheetnames)
            # First tally indicator row ("Total deliveries") must be 0
            ws_t = wb["Tally Summary"]
            self.assertEqual(ws_t.cell(2, 2).value, 0)
            wb.close()

        # 2. NCH DHIS2 TEIFetcher + generate_excel
        meta_nh = MagicMock()
        meta_nh.program_name = "Neonatal Care Form"
        meta_nh.ou_name.return_value = "Hosp 1"
        meta_nh.ou_parent.return_value = "Region 1"
        meta_nh.attr_uid_to_col = {}
        meta_nh.stage_uid_to_name = {"sAdm": "NICU Admission Careform", "sProg": "NICU Progress Care Form"}
        meta_nh.de_uid_to_col = {
            ("sAdm", "dAdmDate"): "NICU Admission Careform_Date of Admission n",
            ("sProg", "dJaund"): "NICU Progress Care Form_Jaundice",
        }
        meta_nh.de_uid_to_opts = {}

        teis_nh = [
            {
                "trackedEntity": "ntei-1",
                "orgUnit": "ou1",
                "attributes": [],
                "enrollments": [{
                    "enrollment": "ne1", "enrolledAt": "2026-03-15", "status": "ACTIVE",
                    "events": [{
                        "event": "nev1", "programStage": "sAdm", "occurredAt": "2026-03-15", "status": "COMPLETED",
                        "dataValues": [{"dataElement": "dAdmDate", "value": "2026-03-15"}],
                    }],
                }],
            },
            {
                "trackedEntity": "ntei-2",
                "orgUnit": "ou1",
                "attributes": [],
                "enrollments": [{
                    "enrollment": "ne2", "enrolledAt": "2026-03-16", "status": "ACTIVE",
                    "events": [
                        {"event": "nev2a", "programStage": "sAdm", "occurredAt": "2026-03-16", "status": "SCHEDULE", "dataValues": []},
                        {"event": "nev2b", "programStage": "sProg", "occurredAt": "2026-03-16", "status": "ACTIVE",
                         "dataValues": [{"dataElement": "dJaund", "value": "No"}]},
                    ],
                }],
            },
        ]

        nh_fetcher = NHTEIFetcher(MagicMock(api_version=40), meta_nh)
        nh_df = nh_fetcher.to_dataframe(teis_nh)
        self.assertEqual(len(nh_df), 1)
        self.assertEqual(nh_df.iloc[0]["tei_id"], "ntei-1")

        with tempfile.TemporaryDirectory() as td:
            out_xlsx = Path(td) / "empty_nh_dhis2.xlsx"
            ineligible_nh_df = pd.DataFrame([{
                "tei_id": "ntei-2",
                "org_unit": "Hosp 1",
                "enrollment_date": "2026-03-16",
                "NICU Admission Careform_event_id": "nev2a",
                "NICU Progress Care Form_Jaundice": "No",
            }])
            args = SimpleNamespace(output=str(out_xlsx), sheet_per_facility=False)
            generate_nh_dhis2_excel(ineligible_nh_df, args, meta_nh, "Hosp 1")
            self.assertTrue(out_xlsx.is_file())
            wb = openpyxl.load_workbook(out_xlsx)
            ws_t = wb["Tally Summary"]
            self.assertEqual(ws_t.cell(2, 2).value, 0)
            wb.close()

        # 3. DHIS2 aggregate report fetch_tracker_df (RMH & NCH)
        fake_rmh_client = MagicMock()
        fake_rmh_client.get.side_effect = [
            {"instances": teis_rmh},
            {
                "name": "Maternal Inpatient Data",
                "programTrackedEntityAttributes": [{"trackedEntityAttribute": {"id": "aAge", "name": "Age"}}],
                "programStages": [
                    {"id": "sDel", "name": "Delivery summary", "programStageDataElements": [{"dataElement": {"id": "dMode", "name": "Mode of Delivery maternal"}}]},
                    {"id": "sHist", "name": "Maternal History", "programStageDataElements": [{"dataElement": {"id": "dGa", "name": "Gestational Age (From LMP in weeks)"}}]},
                ],
            },
        ]
        fake_rmh_client.paginate.return_value = teis_rmh
        rmh_agg_df = rmh_agg.fetch_tracker_df(fake_rmh_client, "progM", "ou1", "SELECTED", "2026-03-01", "2026-03-31")
        self.assertEqual(len(rmh_agg_df), 1)
        self.assertEqual(rmh_agg_df.iloc[0]["tei_uid"], "tei-1")

        fake_nh_client = MagicMock()
        fake_nh_client.get.side_effect = [
            {"instances": teis_nh},
            {
                "name": "Neonatal Care Form",
                "programTrackedEntityAttributes": [],
                "programStages": [
                    {"id": "sAdm", "name": "NICU Admission Careform", "programStageDataElements": [{"dataElement": {"id": "dAdmDate", "name": "Date of Admission n"}}]},
                    {"id": "sProg", "name": "NICU Progress Care Form", "programStageDataElements": [{"dataElement": {"id": "dJaund", "name": "Jaundice"}}]},
                ],
            },
        ]
        fake_nh_client.paginate.return_value = teis_nh
        nh_agg_df = nh_agg.fetch_tracker_df(fake_nh_client, "progN", "ou1", "SELECTED", "2026-03-01", "2026-03-31")
        self.assertEqual(len(nh_agg_df), 1)
        self.assertEqual(nh_agg_df.iloc[0]["tei_uid"], "ntei-1")

    def test_csv_filter_df_enforces_form_eligibility(self):
        rmh_csv_df = pd.DataFrame([
            {"enrollment_date": "2026-03-15", "org_unit": "H1", "Delivery summary_Birth Weight (grams):": "3100"},
            {"enrollment_date": "2026-03-16", "org_unit": "H1", "Delivery summary_Birth Weight (grams):": ""},
        ])
        out_rmh = filter_rmh_csv_df(rmh_csv_df, start="2026-03-01", end="2026-03-31")
        self.assertEqual(len(out_rmh), 1)

        nh_csv_df = pd.DataFrame([
            {"enrollment_date": "2026-03-15", "org_unit": "H1", "NICU Admission Careform_Mothers Name": "Almaz"},
            {"enrollment_date": "2026-03-16", "org_unit": "H1", "NICU Admission Careform_Mothers Name": ""},
        ])
        out_nh = filter_nh_csv_df(nh_csv_df, start="2026-03-01", end="2026-03-31")
        self.assertEqual(len(out_nh), 1)


if __name__ == "__main__":
    unittest.main()
