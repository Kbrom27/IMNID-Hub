import csv
import os
import tempfile
import unittest
from pathlib import Path

import openpyxl

from backend.core.jobs.engine import JobContext
from backend.modules.interop.config import DETAIL_COLUMNS, MATERNAL_PROGRAM, NEONATAL_PROGRAM
from backend.modules.interop.emr_dhis2_tracker_sync import pick_bahmni_mapping_files
from backend.modules.interop.import_.payload_builder import build_program_configs, normalize_import_value
from backend.modules.interop.transform.mapping import set_mapping_files
from backend.modules.interop.transform.pipeline import transform_rows
from backend.modules.hmis.bahmni_service import (
    run_rmh_delivery_register_bahmni_worker,
    run_rmh_aggregate_report_bahmni_worker,
    run_nh_neonatal_register_bahmni_worker,
    run_nh_aggregate_report_bahmni_worker,
)


class _DummyCtx(JobContext):
    def __init__(self) -> None:
        self.job_id = "testjob"
        self.logs = []
        self.artifacts = {}
        self.result_file = None

    def log(self, message: str, level: str = "INFO") -> None:
        self.logs.append((level, message))

    def update_progress(self, progress: int, total: int = 100, message: str = "", **kwargs) -> None:
        pass

    def is_canceled(self) -> bool:
        return False


def _make_base_row(program: str, patient_id: str, first: str, last: str, gender: str, age: str, visit_date: str):
    row = {c: "" for c in DETAIL_COLUMNS}
    row.update({
        "patient_uuid": f"uuid-{patient_id}",
        "patient_display": f"{patient_id} - {first} {last}",
        "patient_id": patient_id,
        "org_unit": "ADMT",
        "Record ID": f"ADMT0000{patient_id}",
        "program": program,
        "first_name": first,
        "family_name": last,
        "age": age,
        "gender": gender,
        "city_village": "Kebele 04",
        "state_province": "Oromia",
        "visit_date": visit_date,
    })
    return row


class BahmniSystemMappingAndHmisTests(unittest.TestCase):
    def test_maternal_system_mapping_handles_dot_question_form_and_vital_discrepancies(self):
        m_path, d_path, v_path = pick_bahmni_mapping_files(MATERNAL_PROGRAM, use_system_mapping=True)
        set_mapping_files(m_path, d_path, v_path, system_mapping=True, program=MATERNAL_PROGRAM)

        with tempfile.TemporaryDirectory() as td:
            in_csv = Path(td) / "bahmni_maternal.csv"
            out_csv = Path(td) / "transformed_maternal.csv"

            row1 = _make_base_row(MATERNAL_PROGRAM, "100001", "Almaz", "Bekele", "F", "26", "2026-03-15")
            row1.update({
                "Date of Delivery? [Delivery summary]": "2026-03-15",
                "Time of Delivery: [Delivery summary]": "09:30",
                "Mode of Delivery maternal?? [Delivery summary form]": "Cesarean Section (C-section).",
                "birth outcome? [Delivery summary form]": "Alive..",
                "Uterotonics given [Delivery summary form]": "Oxytocin.",
                "Obstetric condition at delivery? [Delivery summary form]": "PPH..",
                "HIV Result?? [Delivery summary form]": "+ve.",
                "Apgar Score 1st min [Delivery summary form]": "8",
                "Apgar Score 5th min [Delivery summary form]": "9",
                "Birth Weight (grams): [Delivery summary form]": "3200",
                "Sex. [Delivery summary form]": "Female..",
                "Newborn Immunizations and Interventions [Delivery summary form]": "BCG. | Vitamin K..",
                "Blood Group and Rh? [Laboratory form form]": "A-..",
                "VDRL? [Laboratory form form]": "Positive.",
                "Protein? [Laboratory form form]": "++..",
                "Systolic blood pressure? [APH CHART form]": "130",
                "Diastolic?? [APH CHART form]": "85",
                "Temperature [Postpartum care form form]": "36.8",
                "Date/stay pp? [Postpartum care form form]": "1st day (1st 24 hr).",
                "FP Counseling and Method Provided pp?? [Postpartum care form form]": "Implants..",
                "Diagnosis? [Medication Administration record form]": "Severe anemia",
                "Condition of Discharge? [Discharge Summary form]": "Stable.",
                "Temperature? [PREECLAMPSIA CHART form]": "37.2",
                "Amniotic fluid DMP? [Delivery Monitoring partograph Section]": "C..",
            })

            row2 = _make_base_row(MATERNAL_PROGRAM, "100002", "Tigist", "Tadesse", "F", "22", "2026-03-16")
            row2.update({
                "Date of Delivery? [Delivery summary]": "2026-03-16",
                "Mode of Delivery maternal?? [Delivery summary form]": "Spontaneous Vaginal Delivery (SVD)..",
                "birth outcome? [Delivery summary form]": "Alive.",
                "HIV Result?? [Delivery summary form]": "-Ve..",
                "Blood Group and Rh? [Laboratory form form]": "B-.",
                "Protein? [Laboratory form form]": "+++.",
            })

            headers = list(row1.keys())
            with in_csv.open("w", newline="", encoding="utf-8-sig") as fh:
                w = csv.DictWriter(fh, fieldnames=headers)
                w.writeheader()
                w.writerow(row1)
                w.writerow(row2)

            count, counts, _ = transform_rows(in_csv, out_csv)
            self.assertEqual(count, 2)
            self.assertEqual(counts[MATERNAL_PROGRAM], 2)

            with out_csv.open("r", encoding="utf-8") as fh:
                out_rows = list(csv.DictReader(fh))

            r1, r2 = out_rows[0], out_rows[1]
            self.assertEqual(r1["Delivery summary :: Date of Delivery"], "2026-03-15")
            self.assertEqual(r1["Delivery summary :: Mode of Delivery maternal"], "Cesarean Section (C-section)")
            self.assertEqual(r1["Delivery summary :: birth outcome"], "Alive")
            self.assertEqual(r1["Delivery summary :: Uterotonics given"], "Oxytocin")
            self.assertEqual(r1["Delivery summary :: HIV Result"], "+ve")
            self.assertEqual(r2["Delivery summary :: HIV Result"], "-Ve")
            self.assertEqual(r1["Laboratory :: Blood Group and Rh"], "A-")
            self.assertEqual(r2["Laboratory :: Blood Group and Rh"], "B\u2212")
            self.assertEqual(r1["Laboratory :: Protein"], "++")
            self.assertEqual(r2["Laboratory :: Protein"], "+++")
            self.assertEqual(r1["APH CHART :: BP systolic APH"], "130")
            self.assertEqual(r1["APH CHART :: BP diastolic APH"], "85")
            self.assertEqual(r1["Postpartum care :: Temp pp"], "36.8")
            self.assertEqual(r1["Postpartum care :: FP Counseling and Method Provided pp"], "Implants")
            self.assertEqual(r1["Medication Administration record :: Diagnosis"], "Severe anemia")
            self.assertEqual(r1["PREECLAMPSIA  CHART :: Temp PECL"], "37.2")
            self.assertEqual(r1["Delivery Monitoring partograph :: Amniotic fluid DMP"], "C")

            # Verify Step 3 payload_builder option code resolution has ZERO symbol collisions
            cfgs = build_program_configs()
            mat_cfg = cfgs[MATERNAL_PROGRAM]
            lab_fields = {f.data_element_name: f for f in mat_cfg.stages["Laboratory"]}
            del_fields = {f.data_element_name: f for f in mat_cfg.stages["Delivery summary"]}
            self.assertEqual(normalize_import_value("A+", lab_fields["Blood Group and Rh"].data_type, lab_fields["Blood Group and Rh"].options_text), "1")
            self.assertEqual(normalize_import_value("A-", lab_fields["Blood Group and Rh"].data_type, lab_fields["Blood Group and Rh"].options_text), "2")
            self.assertEqual(normalize_import_value("B-", lab_fields["Blood Group and Rh"].data_type, lab_fields["Blood Group and Rh"].options_text), "4")
            self.assertEqual(normalize_import_value("+", lab_fields["Protein"].data_type, lab_fields["Protein"].options_text), "2")
            self.assertEqual(normalize_import_value("++", lab_fields["Protein"].data_type, lab_fields["Protein"].options_text), "3")
            self.assertEqual(normalize_import_value("+++", lab_fields["Protein"].data_type, lab_fields["Protein"].options_text), "4")
            self.assertEqual(normalize_import_value("+ve", del_fields["HIV Result"].data_type, del_fields["HIV Result"].options_text), "1")
            self.assertEqual(normalize_import_value("-Ve", del_fields["HIV Result"].data_type, del_fields["HIV Result"].options_text), "2")

            # Verify HMIS RMH Report + Delivery Register generate cleanly from the same Bahmni CSV
            ctx_reg = _DummyCtx()
            reg_res = run_rmh_delivery_register_bahmni_worker(
                ctx_reg,
                input_file=str(in_csv),
                facility_name="ADMT",
                output_filename="test_delivery_bahmni.xlsx",
                output_dir=td,
            )
            self.assertEqual(reg_res["status"], "success")
            self.assertEqual(reg_res["total_records"], 2)
            self.assertTrue(Path(reg_res["output_file"]).is_file())
            wb = openpyxl.load_workbook(reg_res["output_file"])
            self.assertIn("Delivery Register", wb.sheetnames)
            self.assertIn("Tally Summary", wb.sheetnames)
            wb.close()

            ctx_rep = _DummyCtx()
            rep_res = run_rmh_aggregate_report_bahmni_worker(
                ctx_rep,
                input_file=str(in_csv),
                period="201807",
                facility_name="ADMT",
                output_filename="test_rmh_bahmni.xlsx",
                output_dir=td,
            )
            self.assertEqual(rep_res["status"], "success")
            self.assertEqual(rep_res["total_records"], 2)
            self.assertTrue(Path(rep_res["output_file"]).is_file())
            vals = rep_res["values"]
            self.assertEqual(vals.get("L&D_SBA.1."), 2)
            self.assertEqual(vals.get("MAT_CS.1."), 1)
            self.assertEqual(vals.get("MAT_SBR.LB."), 2)
            self.assertEqual(vals.get("MAT_UTER.1.1"), 1)
            self.assertEqual(vals.get("MAT_PPH.1.2"), 1)

    def test_neonatal_system_mapping_and_hmis_nch_and_nicu_register(self):
        m_path, d_path, v_path = pick_bahmni_mapping_files(NEONATAL_PROGRAM, use_system_mapping=True)
        set_mapping_files(m_path, d_path, v_path, system_mapping=True, program=NEONATAL_PROGRAM)

        with tempfile.TemporaryDirectory() as td:
            in_csv = Path(td) / "bahmni_neonatal.csv"
            out_csv = Path(td) / "transformed_neonatal.csv"

            row1 = _make_base_row(NEONATAL_PROGRAM, "200001", "Baby", "Almaz", "M", "0", "2026-03-15")
            row1.update({
                "Date of Admission n? [NICU Admission Careform form]": "2026-03-15",
                "Time of Admission n [NICU Admission Careform form]": "10:00",
                "Date of delivery? [NICU Admission Careform form]": "2026-03-15",
                "Birth Weight n?? [NICU Admission Careform form]": "1800",
                "Gestational age at delivery weeks [NICU Admission Careform form]": "34",
                "Temperature? [NICU Admission Careform form]": "36.5",
                "Respiratory Rate?? [NICU Admission Careform form]": "52",
                "Blood group and Rh n [NICU Admission Careform form]": "O-..",
                "Cord Chlorhexidine Administered? [NICU Admission Careform form]": "Yes.",
                "Resuscitation in delivery room? [NICU Admission Careform form]": "Yes..",
                "If Resuscitated, tick what was done [NICU Admission Careform form]": "Bag and mask.",
                "CPAP Administered? [CPAP Followup sheet form form]": "Yes.",
                "Antibiotics administered?? [Medication and Intervention form]": "Yes..",
                "Kmc done? [Nurse followup Sheet Section]": "Yes.",
                "KMC intiation date [KMC ward follow up sheet form]": "2026-03-16",
                "Date and time of discharge? [Discharge care form form]": "2026-03-20T12:00:00",
                "Newborn status at discharge n?? [Discharge care form form]": "Alive.",
                "Discharge Outcome n? [Discharge care form form]": "Discharged Alive..",
            })

            headers = list(row1.keys())
            with in_csv.open("w", newline="", encoding="utf-8-sig") as fh:
                w = csv.DictWriter(fh, fieldnames=headers)
                w.writeheader()
                w.writerow(row1)

            count, counts, _ = transform_rows(in_csv, out_csv)
            self.assertEqual(count, 1)
            self.assertEqual(counts[NEONATAL_PROGRAM], 1)

            with out_csv.open("r", encoding="utf-8") as fh:
                r1 = next(csv.DictReader(fh))

            self.assertEqual(r1["Tracked Entity Attributes :: Neonate sex"], "Male")
            self.assertEqual(r1["NICU Admission Careform :: Temp at admission"], "36.5")
            self.assertEqual(r1["NICU Admission Careform :: RR at admission"], "52")
            self.assertEqual(r1["NICU Admission Careform :: Blood group and Rh n"], "O\u2212")
            self.assertEqual(r1["NICU Admission Careform :: Cord Chlorhexidine Administered"], "Yes")
            self.assertEqual(r1["CPAP Followup sheet :: CPAP Administered"], "Yes")
            self.assertEqual(r1["Medication and Intervention :: Antibiotics administered?"], "Yes")
            self.assertEqual(r1["Discharge care form :: Newborn status at discharge n"], "Alive")

            # Verify HMIS NICU Register + NCH Report from Bahmni CSV
            ctx_reg = _DummyCtx()
            reg_res = run_nh_neonatal_register_bahmni_worker(
                ctx_reg,
                input_file=str(in_csv),
                facility_name="ADMT",
                output_filename="test_nicu_bahmni.xlsx",
                output_dir=td,
            )
            self.assertEqual(reg_res["status"], "success")
            self.assertEqual(reg_res["total_records"], 1)
            self.assertTrue(Path(reg_res["output_file"]).is_file())
            wb = openpyxl.load_workbook(reg_res["output_file"])
            self.assertIn("NICU Register", wb.sheetnames)
            self.assertIn("Tally Summary", wb.sheetnames)
            wb.close()

            ctx_rep = _DummyCtx()
            rep_res = run_nh_aggregate_report_bahmni_worker(
                ctx_rep,
                input_file=str(in_csv),
                period="201807",
                facility_name="ADMT",
                output_filename="test_nch_bahmni.xlsx",
                output_dir=td,
            )
            self.assertEqual(rep_res["status"], "success")
            self.assertEqual(rep_res["total_records"], 1)
            self.assertTrue(Path(rep_res["output_file"]).is_file())
            vals = rep_res["values"]
            self.assertEqual(vals.get("CH_TX_NICUA."), 1)
            self.assertEqual(vals.get("CH_TX_NICUD"), 1)
            self.assertEqual(vals.get("CH_TX_NICUD.1"), 1)
            self.assertEqual(vals.get("CH_CHX.1."), 1)
            self.assertEqual(vals.get("CH_KMC.2."), 1)
            self.assertEqual(vals.get("CH_KMC.1."), 1)
            self.assertEqual(vals.get("CH_ASPH.2."), 1)
            self.assertEqual(vals.get("CH_ASPH.1."), 1)

    def test_mch_nicu_prefixes_hmis_preview_and_csv_return_contract(self):
        from fastapi.testclient import TestClient
        from backend.app import app
        from backend.core.config import settings
        from backend.core.security import create_access_token
        from backend.modules.hmis.service import run_rmh_delivery_register_csv_worker

        with tempfile.TemporaryDirectory() as td:
            # 1. Maternal prefixed forms ('MCH ...') generate exact same register & report
            mat_csv = Path(td) / "bahmni_mch_prefixed.csv"
            r_mat = _make_base_row(MATERNAL_PROGRAM, "300001", "Selam", "Desta", "F", "27", "2026-03-18")
            r_mat.update({
                "Date of Delivery? [MCH Delivery summary]": "2026-03-18",
                "Mode of Delivery maternal?? [MCH Delivery summary form]": "Cesarean Section (C-section).",
                "birth outcome? [MCH Delivery summary form]": "Alive.",
                "Uterotonics given [MCH Delivery summary form]": "Oxytocin.",
                "Blood Group and Rh? [MCH Laboratory form]": "O+.",
                "Date/stay pp? [MCH Postpartum care]": "1st day (1st 24 hr).",
                "FP Counseling and Method Provided pp?? [MCH Postpartum care]": "Implants.",
            })
            with mat_csv.open("w", newline="", encoding="utf-8-sig") as fh:
                w = csv.DictWriter(fh, fieldnames=list(r_mat.keys()))
                w.writeheader()
                w.writerow(r_mat)

            ctx_reg = _DummyCtx()
            reg_out = settings.exports_dir / "test_preview_delivery.xlsx"
            reg_res = run_rmh_delivery_register_bahmni_worker(
                ctx_reg,
                input_file=str(mat_csv),
                facility_name="ADMT",
                output_filename=reg_out.name,
            )
            self.assertEqual(reg_res["total_records"], 1)
            self.assertEqual(reg_res["tallies"]["C/S count"], 1)

            ctx_rep = _DummyCtx()
            rep_out = settings.exports_dir / "test_preview_rmh.xlsx"
            rep_res = run_rmh_aggregate_report_bahmni_worker(
                ctx_rep,
                input_file=str(mat_csv),
                period="201807",
                facility_name="ADMT",
                output_filename=rep_out.name,
            )
            self.assertEqual(rep_res["total_records"], 1)
            self.assertEqual(rep_res["values"].get("MAT_CS.1."), 1)
            self.assertEqual(rep_res["values"].get("MAT_IPPCAR_Mtd. 2"), 1)

            # 2. Neonatal prefixed forms ('NICU ...') generate exact same NICU Register & NCH Report
            neo_csv = Path(td) / "bahmni_nicu_prefixed.csv"
            r_neo = _make_base_row(NEONATAL_PROGRAM, "300002", "Baby", "Selam", "M", "0", "2026-03-18")
            r_neo.update({
                "Date of Admission n? [NICU NICU Admission Careform]": "2026-03-18",
                "Birth Weight n?? [NICU NICU Admission Careform]": "1900",
                "CPAP Administered? [NICU CPAP Followup sheet]": "Yes.",
                "Newborn status at discharge n?? [NICU Discharge care form]": "Alive.",
                "Discharge Outcome n [NICU Discharge care form]": "Discharged alive.",
                "Weight on discharge [NICU Discharge care form]": "2100",
            })
            with neo_csv.open("w", newline="", encoding="utf-8-sig") as fh:
                w = csv.DictWriter(fh, fieldnames=list(r_neo.keys()))
                w.writeheader()
                w.writerow(r_neo)

            ctx_nreg = _DummyCtx()
            nreg_res = run_nh_neonatal_register_bahmni_worker(
                ctx_nreg,
                input_file=str(neo_csv),
                facility_name="ADMT",
                output_filename="test_preview_nicu.xlsx",
                output_dir=td,
            )
            self.assertEqual(nreg_res["total_records"], 1)
            self.assertEqual(nreg_res["tallies"]["CPAP used"], 1)

            ctx_nrep = _DummyCtx()
            nrep_res = run_nh_aggregate_report_bahmni_worker(
                ctx_nrep,
                input_file=str(neo_csv),
                period="201807",
                facility_name="ADMT",
                output_filename="test_preview_nch.xlsx",
                output_dir=td,
            )
            self.assertEqual(nrep_res["total_records"], 1)
            self.assertEqual(nrep_res["values"].get("CH_TX_NICUD.1"), 1)

            # 3. Verify GET /api/hmis/preview/{filename} for Register & MoH Report
            token = create_access_token({"id": 1, "username": "admin", "role": "admin"})
            client = TestClient(app)
            hdr = {"Authorization": f"Bearer {token}"}
            try:
                p_reg = client.get(f"/api/hmis/preview/{reg_out.name}?page=1&page_size=25", headers=hdr)
                self.assertEqual(p_reg.status_code, 200)
                pj = p_reg.json()
                self.assertEqual(pj["kind"], "register_sheet")
                self.assertIn("Delivery Register", pj["sheets"])
                self.assertIn("Tally Summary", pj["sheets"])
                self.assertEqual(pj["total_rows"], 1)
                self.assertTrue(len(pj["columns"]) >= 60)

                # Verify exact Excel styling extraction (fills, spans, column widths, tally footer)
                ss_reg = pj.get("styled_sheet") or {}
                self.assertEqual(len(ss_reg.get("header_rows") or []), 7)
                self.assertTrue(len(ss_reg.get("col_widths") or []) >= 60)
                title_cell = ss_reg["header_rows"][0]["cells"][0]
                self.assertGreaterEqual(title_cell.get("colSpan", 1), 60)
                title_style = ss_reg["styles"][title_cell["styleIndex"]]
                self.assertEqual(title_style.get("bg"), "#1F497D")
                self.assertEqual(title_style.get("fg"), "#FFFFFF")
                col_hdr_cell = ss_reg["header_rows"][3]["cells"][0]
                col_hdr_style = ss_reg["styles"][col_hdr_cell["styleIndex"]]
                self.assertEqual(col_hdr_style.get("bt"), "1px solid #000000")
                tally_styled = ss_reg.get("tally_row") or {}
                self.assertTrue(len(tally_styled.get("cells") or []) >= 60)
                tally_style = ss_reg["styles"][tally_styled["cells"][0]["styleIndex"]]
                self.assertEqual(tally_style.get("bg"), "#FFD700")
                self.assertEqual(tally_style.get("fg"), "#000000")
                self.assertEqual(tally_style.get("bt"), "1px solid #000000")

                # Verify standalone all-sheets HTML viewer endpoint keeps higher CSS specificity than base rule
                v_reg = client.get(f"/api/hmis/view/{reg_out.name}", headers=hdr)
                self.assertEqual(v_reg.status_code, 200)
                self.assertIn("text/html", v_reg.headers.get("content-type", ""))
                self.assertIn(":where(table.excel-table td)", v_reg.text)
                self.assertIn("table.excel-table td.sh0-s", v_reg.text)
                self.assertIn("print-color-adjust: exact", v_reg.text)
                self.assertIn("#1F497D", v_reg.text)
                self.assertIn("#FFD700", v_reg.text)
                self.assertIn("Delivery Register", v_reg.text)
                self.assertIn("Tally Summary", v_reg.text)
                self.assertIn("saveNameInput", v_reg.text)
                self.assertIn("showSaveFilePicker", v_reg.text)

                p_rep = client.get(f"/api/hmis/preview/{rep_out.name}", headers=hdr)
                self.assertEqual(p_rep.status_code, 200)
                prj = p_rep.json()
                self.assertEqual(prj["kind"], "aggregate_report")
                self.assertGreater(len(prj["rows"]), 50)
                self.assertIn("sno", prj["rows"][0])
                self.assertIn("activity", prj["rows"][0])
                ss_rep = prj.get("styled_sheet") or {}
                self.assertTrue(len(ss_rep.get("styles") or []) >= 1)
                self.assertTrue(len(ss_rep.get("rows") or []) > 10)
            finally:
                for fp in (reg_out, rep_out, rep_out.with_suffix(".json")):
                    if fp.is_file():
                        fp.unlink()

            # 4. Verify run_rmh_delivery_register_csv_worker returns dict + result_file (not None)
            flat_csv = Path(td) / "flat_del.csv"
            with flat_csv.open("w", newline="", encoding="utf-8") as fh:
                w = csv.DictWriter(fh, fieldnames=["org_unit", "enrollment_date", "Delivery summary_Mode of Delivery", "Delivery summary_Outcome"])
                w.writeheader()
                w.writerow({"org_unit": "ADMT", "enrollment_date": "2026-03-18", "Delivery summary_Mode of Delivery": "Spontaneous Vaginal Delivery (SVD)", "Delivery summary_Outcome": "Alive"})
            csv_ctx = _DummyCtx()
            csv_res = run_rmh_delivery_register_csv_worker(
                csv_ctx,
                input_file=str(flat_csv),
                output_filename="test_csv_del.xlsx",
                output_dir=td,
            )
            self.assertIsInstance(csv_res, dict)
            self.assertEqual(csv_res["status"], "success")
            self.assertEqual(csv_ctx.result_file, "test_csv_del.xlsx")
            self.assertEqual(csv_res["total_records"], 1)


if __name__ == "__main__":
    unittest.main()
