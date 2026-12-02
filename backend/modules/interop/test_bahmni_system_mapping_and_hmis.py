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


if __name__ == "__main__":
    unittest.main()
