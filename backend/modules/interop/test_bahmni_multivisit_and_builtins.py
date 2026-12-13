import csv
import json
import tempfile
import unittest
from pathlib import Path
from typing import Any, Dict, List

from backend.core.database import make_watermark_key
from backend.modules.interop.clients.dhis2_client import Dhis2Client
from backend.modules.interop.config import (
    MATERNAL_PROGRAM,
    NEONATAL_PROGRAM,
    determine_program_from_visit_types,
    normalize_visit_type_names,
    validate_neonatal_target_for_run,
)
from backend.modules.interop.core.context import build_pipeline_context
from backend.modules.interop.emr_dhis2_tracker_sync import (
    fetch_openmrs_export_rows,
    write_temporary_export_csv,
)
from backend.modules.interop.import_.payload_builder import (
    build_program_configs,
    build_stage_payloads,
)
from backend.modules.interop.transform.pipeline import transform_rows


class _FakeBahmniApi:
    """In-memory fake OpenMRS/Bahmni 0.93 REST API for multi-visit + built-in tests."""

    def __init__(
        self,
        *,
        visits_by_vt: Dict[str, List[Dict[str, Any]]],
        persons: Dict[str, Dict[str, Any]],
        encounters: Dict[str, List[Dict[str, Any]]],
        obs: Dict[str, List[Dict[str, Any]]],
        orders: Dict[str, List[Dict[str, Any]]],
        bahmni_diagnoses: Dict[str, List[Dict[str, Any]]] | None = None,
        bahmni_drug_orders: Dict[str, List[Dict[str, Any]]] | None = None,
        bahmni_lab_results: Dict[str, List[Dict[str, Any]]] | None = None,
    ):
        self.visits_by_vt = visits_by_vt
        self.persons = persons
        self.encounters = encounters
        self.obs = obs
        self.orders = orders
        self.bahmni_diagnoses = bahmni_diagnoses or {}
        self.bahmni_drug_orders = bahmni_drug_orders or {}
        self.bahmni_lab_results = bahmni_lab_results or {}

    def get_visits(self, visit_start_date=None, visit_end_date=None, visit_type_uuid=None):
        return list(self.visits_by_vt.get(str(visit_type_uuid or ""), []))

    def get_patient_person(self, patient_uuid: str):
        return self.persons[patient_uuid]

    def get_patient_encounters(self, patient_uuid: str):
        return list(self.encounters.get(patient_uuid, []))

    def get_patient_obs(self, patient_uuid: str):
        return list(self.obs.get(patient_uuid, []))

    def get_patient_orders(self, patient_uuid: str):
        return list(self.orders.get(patient_uuid, []))

    def get_bahmni_diagnoses(self, patient_uuid: str):
        return list(self.bahmni_diagnoses.get(patient_uuid, []))

    def get_bahmni_drug_orders(self, patient_uuid: str):
        return list(self.bahmni_drug_orders.get(patient_uuid, []))

    def get_bahmni_lab_order_results(self, patient_uuid: str):
        return list(self.bahmni_lab_results.get(patient_uuid, []))


class BahmniMultiVisitAndBuiltinsTests(unittest.TestCase):
    def test_multi_visit_type_program_resolution_and_watermarks(self):
        self.assertEqual(normalize_visit_type_names(visit_type_names=["Gyn", "Labour", "gyn"]), ["Gyn", "Labour"])
        self.assertEqual(
            determine_program_from_visit_types(visit_type_names=["Gyn", "Labour"]),
            MATERNAL_PROGRAM,
        )
        self.assertEqual(
            determine_program_from_visit_types(visit_type_names=["IPD", "Delivery"]),
            MATERNAL_PROGRAM,
        )
        self.assertEqual(
            determine_program_from_visit_types(visit_type_names=["NICU", "Neonatal Ward"]),
            NEONATAL_PROGRAM,
        )
        with self.assertRaises(ValueError):
            determine_program_from_visit_types(visit_type_names=["Delivery", "NICU"])
        with self.assertRaises(ValueError):
            validate_neonatal_target_for_run("ncf", "ADMT", "Adama Teaching Hospital", visit_type_names=["Gyn", "NICU"])

        # Order-independent watermark keys for multi-select; legacy single-type key preserved verbatim
        self.assertEqual(make_watermark_key("bahmni", "ADMT", "Delivery"), "bahmni:admt:delivery")
        self.assertEqual(
            make_watermark_key("bahmni", "ADMT", "Gyn, Labour"),
            make_watermark_key("bahmni", "ADMT", "Labour, Gyn"),
        )

    def test_multi_visit_gyn_and_labour_merges_single_patient_forms_without_duplication(self):
        visit_types = [
            {"uuid": "vt-gyn", "name": "Gyn"},
            {"uuid": "vt-labour", "name": "Labour"},
        ]
        # Mother p1 appears in BOTH Gyn (Mar 1..Mar 2: Admission + Labs + Diagnosis)
        # AND Labour (Mar 2..Mar 4: Delivery Summary + Drug Orders)
        # Mother p2 appears ONLY in Gyn with NO Delivery Summary -> must be filtered out
        api = _FakeBahmniApi(
            visits_by_vt={
                "vt-gyn": [
                    {
                        "uuid": "vis-1",
                        "visitType": {"uuid": "vt-gyn", "name": "Gyn"},
                        "patient": {"uuid": "p1", "display": "000101 - Aster Bekele"},
                        "startDatetime": "2026-03-01T08:00:00.000+0300",
                        "stopDatetime": "2026-03-02T09:00:00.000+0300",
                    },
                    {
                        "uuid": "vis-p2",
                        "visitType": {"uuid": "vt-gyn", "name": "Gyn"},
                        "patient": {"uuid": "p2", "display": "000102 - Tigist Alemu"},
                        "startDatetime": "2026-03-01T10:00:00.000+0300",
                        "stopDatetime": "2026-03-02T11:00:00.000+0300",
                    },
                ],
                "vt-labour": [
                    {
                        "uuid": "vis-2",
                        "visitType": {"uuid": "vt-labour", "name": "Labour"},
                        "patient": {"uuid": "p1", "display": "000101 - Aster Bekele"},
                        "startDatetime": "2026-03-02T09:30:00.000+0300",
                        "stopDatetime": "2026-03-04T15:00:00.000+0300",
                    },
                ],
            },
            persons={
                "p1": {
                    "gender": "F",
                    "age": 26,
                    "birthdate": "2000-01-01",
                    "preferredName": {"givenName": "Aster", "familyName": "Bekele"},
                    "preferredAddress": {},
                    "attributes": [],
                },
                "p2": {
                    "gender": "F",
                    "age": 29,
                    "birthdate": "1997-01-01",
                    "preferredName": {"givenName": "Tigist", "familyName": "Alemu"},
                    "preferredAddress": {},
                    "attributes": [],
                },
            },
            encounters={
                "p1": [
                    {
                        "uuid": "enc-gyn",
                        "visit": {"uuid": "vis-1"},
                        "encounterDatetime": "2026-03-01T09:00:00.000+0300",
                        "encounterType": {"display": "Consultation"},
                        "obs": [
                            {
                                "uuid": "obs-hx",
                                "concept": {"display": "History"},
                                "groupMembers": [
                                    {"uuid": "obs-g", "concept": {"display": "Gravidity"}, "value": "2"},
                                ],
                            },
                            {
                                "uuid": "obs-cbc",
                                "obsDatetime": "2026-03-01T10:00:00.000+0300",
                                "concept": {"display": "CBC"},
                                "order": {"uuid": "ord-lab-1", "orderType": {"display": "Lab Order"}, "concept": {"display": "CBC"}},
                                "groupMembers": [
                                    {"uuid": "o-wbc", "concept": {"display": "Total Leucocyte Count"}, "value": "11.2"},
                                    {"uuid": "o-hb", "concept": {"display": "Haemoglobin (Blood)"}, "value": "12.4"},
                                    {"uuid": "o-plt", "concept": {"display": "Platelet Count"}, "value": "240"},
                                    {"uuid": "o-min", "concept": {"display": "LAB_MINNORMAL"}, "value": "4.0"},
                                    {"uuid": "o-img", "concept": {"display": "LAB_REPORT"}, "value": "cbc_scan.jpg"},
                                ],
                            },
                            {
                                "uuid": "obs-bg",
                                "obsDatetime": "2026-03-01T10:05:00.000+0300",
                                "concept": {"display": "ANC (Blood)"},
                                "groupMembers": [
                                    {"uuid": "o-bgrh", "concept": {"display": "Blood Group with RH"}, "value": "O POSETIVE"},
                                    {"uuid": "o-hbsag", "concept": {"display": "HbsAg Rapid"}, "value": "-VE"},
                                ],
                            },
                            {
                                "uuid": "obs-ua",
                                "obsDatetime": "2026-03-01T10:10:00.000+0300",
                                "concept": {"display": "Urine Chemical (dipstick)"},
                                "groupMembers": [
                                    {"uuid": "o-alb", "concept": {"display": "Albumin (Urine)"}, "value": "+2"},
                                    {"uuid": "o-sug", "concept": {"display": "Sugar"}, "value": "Nil"},
                                ],
                            },
                        ],
                        "orders": [],
                    },
                    {
                        "uuid": "enc-lab",
                        "visit": {"uuid": "vis-2"},
                        "encounterDatetime": "2026-03-02T14:00:00.000+0300",
                        "encounterType": {"display": "Consultation"},
                        "obs": [
                            {
                                "uuid": "obs-ds",
                                "concept": {"display": "Delivery summary"},
                                "groupMembers": [
                                    {"uuid": "o-mod", "concept": {"display": "Mode of delivery"}, "value": "SVD"},
                                ],
                            },
                        ],
                        "orders": [
                            {
                                "uuid": "drug-1",
                                "action": "NEW",
                                "dateActivated": "2026-03-02T09:15:00.000+0300",
                                "orderType": {"display": "Drug Order"},
                                "drug": {"display": "Oxytocin 10 IU/ml"},
                                "dose": 10,
                                "doseUnits": {"display": "IU"},
                                "frequency": {"display": "Immediately"},
                                "orderer": {"person": {"display": "Dr. Hana"}},
                            },
                            {
                                "uuid": "drug-2",
                                "action": "NEW",
                                "dateActivated": "2026-03-02T10:30:00.000+0300",
                                "orderType": {"display": "Drug Order"},
                                "drug": {"display": "Ampicillin 1g"},
                                "dose": 1,
                                "doseUnits": {"display": "g"},
                                "frequency": {"display": "Four times a day"},
                                "orderer": {"person": {"display": "Dr. Hana"}},
                            },
                            {
                                "uuid": "drug-disc",
                                "action": "DISCONTINUE",
                                "dateActivated": "2026-03-02T11:00:00.000+0300",
                                "orderType": {"display": "Drug Order"},
                                "drug": {"display": "Stopped Drug"},
                                "dose": 500,
                                "doseUnits": {"display": "mg"},
                            },
                        ],
                    },
                ],
                "p2": [
                    {
                        "uuid": "enc-p2",
                        "visit": {"uuid": "vis-p2"},
                        "encounterDatetime": "2026-03-01T11:00:00.000+0300",
                        "obs": [
                            {
                                "uuid": "obs-p2-hx",
                                "concept": {"display": "History"},
                                "groupMembers": [
                                    {"uuid": "o-p2-g", "concept": {"display": "Gravidity"}, "value": "1"},
                                ],
                            }
                        ],
                        "orders": [],
                    }
                ],
            },
            obs={"p1": [], "p2": []},
            orders={"p1": [], "p2": []},
            bahmni_diagnoses={
                "p1": [
                    {
                        "codedAnswer": {"name": "Severe Pre-eclampsia"},
                        "order": "PRIMARY",
                        "certainty": "CONFIRMED",
                        "revised": False,
                        "diagnosisDateTime": "2026-03-01T09:30:00.000+0300",
                    },
                    {
                        "freeTextAnswer": "AFSOL, BOH, Polyhydramnios",
                        "order": "SECONDARY",
                        "certainty": "CONFIRMED",
                        "revised": False,
                        "diagnosisDateTime": "2026-03-02T09:40:00.000+0300",
                    },
                    {
                        "freeTextAnswer": "Deleted Wrong Diagnosis",
                        "order": "SECONDARY",
                        "revised": True,
                        "diagnosisDateTime": "2026-03-01T09:35:00.000+0300",
                    },
                ]
            },
        )

        headers, rows = fetch_openmrs_export_rows(
            api=api,
            visit_types=visit_types,
            visit_type_name="Gyn, Labour",
            visit_type_names=["Gyn", "Labour"],
            start_date="2026-03-01",
            end_date="2026-03-05",
            org_unit_code="ADMT",
        )
        # Exactly 1 row: p1 merged across Gyn + Labour, p2 excluded (no Delivery Summary)
        self.assertEqual(len(rows), 1)
        p1_row = rows[0]
        self.assertEqual(p1_row["patient_uuid"], "p1")
        self.assertEqual(p1_row["visit_date"], "2026-03-01")
        # Both Gyn form (Gravidity [History]) AND Labour form (Mode of delivery [Delivery summary]) present!
        self.assertEqual(p1_row.get("Gravidity [History]"), "2")
        self.assertEqual(p1_row.get("Mode of delivery [Delivery summary]"), "SVD")

        with tempfile.TemporaryDirectory() as td:
            exp_csv = Path(td) / "export.csv"
            out_csv = Path(td) / "transformed.csv"
            write_temporary_export_csv(exp_csv, headers, rows)
            ctx = build_pipeline_context(
                system="bahmni",
                program_value=MATERNAL_PROGRAM,
                use_system_mapping=True,
            )
            count, _counts, _missing = transform_rows(exp_csv, out_csv, pipeline_ctx=ctx)
            self.assertEqual(count, 1)

            with out_csv.open("r", encoding="utf-8") as fh:
                trows = list(csv.DictReader(fh))
            tr = trows[0]

            # 1. Built-in Diagnosis stage
            self.assertIn("HDP", tr["Diagnosis :: Obstetric complications"])
            self.assertIn("Amniotic fluid abnormalities", tr["Diagnosis :: Obstetric complications"])
            self.assertEqual(tr["Diagnosis :: Amniotic fluid abnormalities"], "Polyhydramnios")
            self.assertEqual(tr["Diagnosis :: Labor"], "AFSOL")
            self.assertEqual(tr["Diagnosis :: Bad Obstetric History"], "Yes")
            self.assertNotIn("Deleted Wrong Diagnosis", tr["Diagnosis :: Obstetric complications Others"])

            # 2. Built-in Maternal Laboratory stage
            self.assertEqual(tr["Laboratory :: WBC"], "11.2")
            self.assertEqual(tr["Laboratory :: Hemoglobin"], "12.4")
            self.assertEqual(tr["Laboratory :: Platelet"], "240")
            self.assertIn("WBC", tr["Laboratory :: CBC"])
            self.assertIn("Hemoglobin", tr["Laboratory :: CBC"])
            self.assertIn("Platelet", tr["Laboratory :: CBC"])
            self.assertEqual(tr["Laboratory :: Blood Group and Rh"], "O+")
            self.assertEqual(tr["Laboratory :: HBsAg"], "Negative")
            self.assertIn("HBsAg", tr["Laboratory :: Other Laboratory Investigations"])
            self.assertEqual(tr["Laboratory :: Protein"], "++")
            self.assertEqual(tr["Laboratory :: Sugar"], "Negative")
            self.assertEqual(tr["Laboratory :: Urinalysis"], "Positive findings")

            # 3. Repeatable DHIS2 payload for Built-in Physicians Medication Orders (2 distinct same-day drugs!)
            cfg = build_program_configs(pipeline_ctx=ctx)[MATERNAL_PROGRAM]
            stage_payloads = build_stage_payloads(cfg, tr, "2026-03-01")
            med_events = [sp for sp in stage_payloads if sp["stage_name"] == "Physicians Medication Order"]
            self.assertEqual(len(med_events), 2)
            med_names = []
            for ev in med_events:
                dv_map = {dv["dataElement"]: dv["value"] for dv in ev["dataValues"]}
                med_names.append(dv_map["NKs7ICB2xHb"])
                self.assertEqual(dv_map["hldsQhdd6ei"], "Dr. Hana")
            self.assertEqual(med_names, ["Oxytocin 10 IU/ml", "Ampicillin 1g"])

            # Verify idempotent same-day repeatable matching (2 drugs on same day don't overwrite each other!)
            existing_events = [
                {
                    "event": "ev-med-1",
                    "programStage": "wdLMvYUxZfR",
                    "occurredAt": "2026-03-02",
                    "dataValues": med_events[0]["dataValues"],
                },
                {
                    "event": "ev-med-2",
                    "programStage": "wdLMvYUxZfR",
                    "occurredAt": "2026-03-02",
                    "dataValues": med_events[1]["dataValues"],
                },
            ]
            claimed = set()
            m1 = Dhis2Client.match_existing_event(
                existing_events, "wdLMvYUxZfR", "2026-03-02",
                repeatable=True, match_keys=med_events[0].get("match_keys"), claimed_event_uids=claimed,
            )
            claimed.add(m1["event"])
            m2 = Dhis2Client.match_existing_event(
                existing_events, "wdLMvYUxZfR", "2026-03-02",
                repeatable=True, match_keys=med_events[1].get("match_keys"), claimed_event_uids=claimed,
            )
            self.assertEqual(m1["event"], "ev-med-1")
            self.assertEqual(m2["event"], "ev-med-2")

    def test_dual_partograph_who_lcg_and_hospital_tabular_chart(self):
        visit_types = [{"uuid": "vt-del", "name": "Delivery"}]

        # Patient LCG (uses IMNID WHO Labour Care Guide with 2 hourly observations)
        # Patient TAB (uses Hospital's own tabular chart: SABIAN HOSPITAL LABOUR FOLLOW UP CHART)
        api = _FakeBahmniApi(
            visits_by_vt={
                "vt-del": [
                    {
                        "uuid": "vis-lcg",
                        "visitType": {"uuid": "vt-del", "name": "Delivery"},
                        "patient": {"uuid": "p-lcg", "display": "000201 - LCG Mother"},
                        "startDatetime": "2026-03-10T06:00:00.000+0300",
                        "stopDatetime": "2026-03-10T18:00:00.000+0300",
                    },
                    {
                        "uuid": "vis-tab",
                        "visitType": {"uuid": "vt-del", "name": "Delivery"},
                        "patient": {"uuid": "p-tab", "display": "000202 - Tabular Mother"},
                        "startDatetime": "2026-03-10T07:00:00.000+0300",
                        "stopDatetime": "2026-03-10T19:00:00.000+0300",
                    },
                ]
            },
            persons={
                "p-lcg": {"gender": "F", "age": 24, "preferredName": {"givenName": "LCG", "familyName": "Mother"}, "preferredAddress": {}, "attributes": []},
                "p-tab": {"gender": "F", "age": 27, "preferredName": {"givenName": "Tabular", "familyName": "Mother"}, "preferredAddress": {}, "attributes": []},
            },
            encounters={
                "p-lcg": [
                    {
                        "uuid": "enc-lcg-1",
                        "visit": {"uuid": "vis-lcg"},
                        "encounterDatetime": "2026-03-10T08:00:00.000+0300",
                        "obs": [
                            {
                                "uuid": "ds-lcg",
                                "concept": {"display": "Delivery summary"},
                                "groupMembers": [{"uuid": "ds-lcg-1", "concept": {"display": "Mode of delivery"}, "value": "SVD"}],
                            },
                            {
                                "uuid": "lcg-root",
                                "concept": {"display": "LCG WHO Labour Care Guide"},
                                "groupMembers": [
                                    {"uuid": "lcg-onset", "concept": {"display": "LCG Active labour diagnosis"}, "value": "2026-03-10T08:00:00"},
                                    {"uuid": "lcg-rom", "concept": {"display": "LCG Ruptured membranes"}, "value": "2026-03-10T07:00:00"},
                                    {
                                        "uuid": "lcg-obs-1",
                                        "concept": {"display": "LCG Observation"},
                                        "groupMembers": [
                                            {"uuid": "lo1-t", "concept": {"display": "LCG Time of observation"}, "value": "2026-03-10T09:00:00"},
                                            {"uuid": "lo1-hr", "concept": {"display": "LCG Hours in active first stage"}, "value": "1"},
                                            {
                                                "uuid": "lo1-baby",
                                                "concept": {"display": "LCG Baby"},
                                                "groupMembers": [
                                                    {"uuid": "lo1-fhr", "concept": {"display": "LCG FHR baseline"}, "value": "134"},
                                                    {"uuid": "lo1-af", "concept": {"display": "LCG Amniotic fluid"}, "value": "LCG Clear liquor"},
                                                    {"uuid": "lo1-mld", "concept": {"display": "LCG Moulding"}, "value": "LCG Grade 1+"},
                                                ],
                                            },
                                            {
                                                "uuid": "lo1-prog",
                                                "concept": {"display": "LCG Labour Progress"},
                                                "groupMembers": [
                                                    {"uuid": "lo1-cx", "concept": {"display": "LCG Cervix dilatation"}, "value": "6"},
                                                    {"uuid": "lo1-ct", "concept": {"display": "LCG Contractions per 10 min"}, "value": "3"},
                                                ],
                                            },
                                            {
                                                "uuid": "lo1-wom",
                                                "concept": {"display": "LCG Woman"},
                                                "groupMembers": [
                                                    {"uuid": "lo1-up", "concept": {"display": "LCG Urine protein"}, "value": "LCG Negative"},
                                                    {"uuid": "lo1-tmp", "concept": {"display": "LCG Temperature"}, "value": "36.7"},
                                                ],
                                            },
                                        ],
                                    },
                                    {
                                        "uuid": "lcg-obs-2",
                                        "concept": {"display": "LCG Observation"},
                                        "groupMembers": [
                                            {"uuid": "lo2-t", "concept": {"display": "LCG Time of observation"}, "value": "2026-03-10T11:00:00"},
                                            {"uuid": "lo2-hr", "concept": {"display": "LCG Hours in active first stage"}, "value": "3"},
                                            {
                                                "uuid": "lo2-baby",
                                                "concept": {"display": "LCG Baby"},
                                                "groupMembers": [
                                                    {"uuid": "lo2-fhr", "concept": {"display": "LCG FHR baseline"}, "value": "146"},
                                                ],
                                            },
                                            {
                                                "uuid": "lo2-prog",
                                                "concept": {"display": "LCG Labour Progress"},
                                                "groupMembers": [
                                                    {"uuid": "lo2-cx", "concept": {"display": "LCG Cervix dilatation"}, "value": "8"},
                                                    {"uuid": "lo2-ct", "concept": {"display": "LCG Contractions per 10 min"}, "value": "4"},
                                                ],
                                            },
                                        ],
                                    },
                                ],
                            },
                        ],
                        "orders": [],
                    }
                ],
                "p-tab": [
                    {
                        "uuid": "enc-tab-1",
                        "visit": {"uuid": "vis-tab"},
                        "encounterDatetime": "2026-03-10T08:00:00.000+0300",
                        "obs": [
                            {
                                "uuid": "ds-tab",
                                "concept": {"display": "Delivery summary"},
                                "groupMembers": [{"uuid": "ds-tab-1", "concept": {"display": "Mode of delivery"}, "value": "SVD"}],
                            },
                            {
                                "uuid": "sab-1",
                                "obsDatetime": "2026-03-10T08:00:00.000+0300",
                                "concept": {"display": "SABIAN HOSPITAL LABOUR FOLLOW UP CHART"},
                                "groupMembers": [
                                    {"uuid": "s1-dt", "concept": {"display": "Date & Time"}, "value": "2026-03-10T08:00:00"},
                                    {"uuid": "s1-fhb", "concept": {"display": "Fetal Heart Beat"}, "value": "132"},
                                    {"uuid": "s1-cx", "concept": {"display": "Cervical Dilatation"}, "value": "6 cm"},
                                    {"uuid": "s1-sbp", "concept": {"display": "Systolic BP"}, "value": "120"},
                                    {"uuid": "s1-dbp", "concept": {"display": "Diastolic BP"}, "value": "80"},
                                    {"uuid": "s1-pr", "concept": {"display": "Pulse rate"}, "value": "84"},
                                    {"uuid": "s1-tmp", "concept": {"display": "Temperature"}, "value": "36.8"},
                                    {"uuid": "s1-rom", "concept": {"display": "Membrane Rupture Coded"}, "value": "Spontaneous"},
                                ],
                            },
                        ],
                        "orders": [],
                    },
                    {
                        "uuid": "enc-tab-2",
                        "visit": {"uuid": "vis-tab"},
                        "encounterDatetime": "2026-03-10T11:00:00.000+0300",
                        "obs": [
                            {
                                "uuid": "sab-2",
                                "obsDatetime": "2026-03-10T11:00:00.000+0300",
                                "concept": {"display": "SABIAN HOSPITAL LABOUR FOLLOW UP CHART"},
                                "groupMembers": [
                                    {"uuid": "s2-dt", "concept": {"display": "Date & Time"}, "value": "2026-03-10T11:00:00"},
                                    {"uuid": "s2-fhb", "concept": {"display": "Fetal Heart Beat"}, "value": "148"},
                                    {"uuid": "s2-cx", "concept": {"display": "Cervical Dilatation"}, "value": "10 cm"},
                                ],
                            },
                        ],
                        "orders": [],
                    },
                ],
            },
            obs={"p-lcg": [], "p-tab": []},
            orders={"p-lcg": [], "p-tab": []},
        )

        headers, rows = fetch_openmrs_export_rows(
            api=api,
            visit_types=visit_types,
            visit_type_name="Delivery",
            start_date="2026-03-10",
            end_date="2026-03-11",
            org_unit_code="ADMT",
        )
        self.assertEqual(len(rows), 2)

        with tempfile.TemporaryDirectory() as td:
            exp_csv = Path(td) / "parto_export.csv"
            out_csv = Path(td) / "parto_transformed.csv"
            write_temporary_export_csv(exp_csv, headers, rows)
            ctx = build_pipeline_context(
                system="bahmni",
                program_value=MATERNAL_PROGRAM,
                use_system_mapping=True,
            )
            count, _, _ = transform_rows(exp_csv, out_csv, pipeline_ctx=ctx)
            self.assertEqual(count, 2)
            with out_csv.open("r", encoding="utf-8") as fh:
                by_rec = {r["Record ID"]: r for r in csv.DictReader(fh)}

            cfg = build_program_configs(pipeline_ctx=ctx)[MATERNAL_PROGRAM]

            # LCG Mother -> 2 repeatable partograph events (134->130, 146->150)
            lcg_row = by_rec["ADMT0000000201"]
            lcg_payloads = build_stage_payloads(cfg, lcg_row, "2026-03-10")
            lcg_parto = [sp for sp in lcg_payloads if sp["stage_name"] == "Delivery Monitoring partograph"]
            self.assertEqual(len(lcg_parto), 2)
            dv1 = {dv["dataElement"]: dv["value"] for dv in lcg_parto[0]["dataValues"]}
            dv2 = {dv["dataElement"]: dv["value"] for dv in lcg_parto[1]["dataValues"]}
            self.assertEqual(dv1["sKiShthqlCy"], "130")  # FHR rounded to nearest 10
            self.assertEqual(dv1["fDx5kPqcXTw"], "6")    # Cervix cm
            self.assertEqual(dv1["yuDbYrXyCYg"], "2")    # Clear liquor -> 2:C
            self.assertEqual(dv1["LrkZn98oOQL"], "1")    # Grade 1+ -> 1:+1
            self.assertEqual(dv1["yL9jkOZ8YXA"], "1")    # Negative -> 1:Negative
            self.assertEqual(dv1["FkpxpRDqSlS"], "1")    # Ruptured Membranes -> 1:Yes
            self.assertEqual(dv2["sKiShthqlCy"], "150")  # 146 -> 150
            self.assertEqual(dv2["fDx5kPqcXTw"], "8")

            # Hospital Tabular Mother -> 2 repeatable partograph events (132->130, 148->150)
            tab_row = by_rec["ADMT0000000202"]
            tab_payloads = build_stage_payloads(cfg, tab_row, "2026-03-10")
            tab_parto = [sp for sp in tab_payloads if sp["stage_name"] == "Delivery Monitoring partograph"]
            self.assertEqual(len(tab_parto), 2)
            tdv1 = {dv["dataElement"]: dv["value"] for dv in tab_parto[0]["dataValues"]}
            tdv2 = {dv["dataElement"]: dv["value"] for dv in tab_parto[1]["dataValues"]}
            self.assertEqual(tdv1["sKiShthqlCy"], "130")
            self.assertEqual(tdv1["fDx5kPqcXTw"], "6")
            self.assertEqual(tdv1["k9IrecLqUX5"], "120")
            self.assertEqual(tdv1["Pons8kqslWp"], "80")
            self.assertEqual(tdv1["eU0RYUVbZAV"], "84")
            self.assertEqual(tdv1["FkpxpRDqSlS"], "1")
            self.assertEqual(tdv2["sKiShthqlCy"], "150")
            self.assertEqual(tdv2["fDx5kPqcXTw"], "10")

            # Also verify ZERO spurious empty Laboratory or Medication events when mother has none!
            self.assertEqual([sp for sp in tab_payloads if sp["stage_name"] == "Laboratory"], [])
            self.assertEqual([sp for sp in tab_payloads if sp["stage_name"] == "Physicians Medication Order"], [])

    def test_neonatal_investigation_sheet_from_bahmni_laboratory(self):
        visit_types = [{"uuid": "vt-nicu", "name": "NICU"}]
        api = _FakeBahmniApi(
            visits_by_vt={
                "vt-nicu": [
                    {
                        "uuid": "vis-n1",
                        "visitType": {"uuid": "vt-nicu", "name": "NICU"},
                        "patient": {"uuid": "n1", "display": "000301 - Baby Selam"},
                        "startDatetime": "2026-03-12T08:00:00.000+0300",
                        "stopDatetime": "2026-03-15T12:00:00.000+0300",
                    }
                ]
            },
            persons={
                "n1": {
                    "gender": "M",
                    "age": 0,
                    "birthdate": "2026-03-11",
                    "preferredName": {"givenName": "Baby", "familyName": "Selam"},
                    "preferredAddress": {},
                    "attributes": [],
                }
            },
            encounters={
                "n1": [
                    {
                        "uuid": "enc-n-adm",
                        "visit": {"uuid": "vis-n1"},
                        "encounterDatetime": "2026-03-12T09:00:00.000+0300",
                        "obs": [
                            {
                                "uuid": "obs-nicu-adm",
                                "concept": {"display": "NICU Admission Careform"},
                                "groupMembers": [
                                    {"uuid": "o-bw", "concept": {"display": "Birth Weight n??"}, "value": "2400"},
                                ],
                            },
                            {
                                "uuid": "obs-n-cbc",
                                "obsDatetime": "2026-03-12T10:00:00.000+0300",
                                "concept": {"display": "CBC"},
                                "groupMembers": [
                                    {"uuid": "n-wbc", "concept": {"display": "Total Leucocyte Count"}, "value": "14.5"},
                                    {"uuid": "n-hb", "concept": {"display": "Haemoglobin (Blood)"}, "value": "16.2"},
                                    {"uuid": "n-plt", "concept": {"display": "Platelet Count"}, "value": "210"},
                                ],
                            },
                            {
                                "uuid": "obs-n-bili",
                                "obsDatetime": "2026-03-12T10:30:00.000+0300",
                                "concept": {"display": "Bilirubin Total"},
                                "groupMembers": [
                                    {"uuid": "n-bt", "concept": {"display": "Bilirubin Total"}, "value": "8.58"},
                                    {"uuid": "n-bd", "concept": {"display": "Bilirubin Direct"}, "value": "0.44"},
                                ],
                            },
                            {
                                "uuid": "obs-n-cxr",
                                "obsDatetime": "2026-03-12T11:00:00.000+0300",
                                "concept": {"display": "Chest; 1 view (X-ray)"},
                                "groupMembers": [
                                    {"uuid": "n-cxr-r", "concept": {"display": "Chest; 1 view (X-ray)"}, "value": "Clear lung fields"},
                                ],
                            },
                            {
                                "uuid": "obs-n-bc",
                                "obsDatetime": "2026-03-14T14:00:00.000+0300",
                                "concept": {"display": "Blood Culture"},
                                "groupMembers": [
                                    {"uuid": "n-bc-org", "concept": {"display": "Blood Culture"}, "value": "Klebsiella pneumoniae"},
                                    {"uuid": "n-bc-gm", "concept": {"display": "Gentamicin"}, "value": "Sensitive"},
                                ],
                            },
                        ],
                        "orders": [],
                    }
                ]
            },
            obs={"n1": []},
            orders={"n1": []},
        )

        headers, rows = fetch_openmrs_export_rows(
            api=api,
            visit_types=visit_types,
            visit_type_name="NICU",
            start_date="2026-03-12",
            end_date="2026-03-15",
            org_unit_code="ADMT",
        )
        self.assertEqual(len(rows), 1)

        with tempfile.TemporaryDirectory() as td:
            exp_csv = Path(td) / "nicu_exp.csv"
            out_csv = Path(td) / "nicu_out.csv"
            write_temporary_export_csv(exp_csv, headers, rows)
            ctx = build_pipeline_context(
                system="bahmni",
                program_value=NEONATAL_PROGRAM,
                use_system_mapping=True,
            )
            count, _, _ = transform_rows(exp_csv, out_csv, pipeline_ctx=ctx)
            self.assertEqual(count, 1)
            with out_csv.open("r", encoding="utf-8") as fh:
                tr = list(csv.DictReader(fh))[0]

            # Routine CBC + Bilirubin (properly rounded for INTEGER_ZERO_OR_POSITIVE!) + CXR + Microbiology
            self.assertEqual(tr["Investigation sheet :: WBC inv n"], "14.5")
            self.assertEqual(tr["Investigation sheet :: Hg inv n"], "16.2")
            self.assertEqual(tr["Investigation sheet :: PLT inv n"], "210")
            self.assertEqual(tr["Investigation sheet :: CBC n"], "1;2;4")
            self.assertEqual(tr["Investigation sheet :: Total Bilirubin inv n"], "9")
            self.assertEqual(tr["Investigation sheet :: Direct Bilirubin inv n"], "0")
            self.assertEqual(tr["Investigation sheet :: Liver function n"], "2;4")
            self.assertEqual(tr["Investigation sheet :: CXR inv n"], "Clear lung fields")
            self.assertEqual(tr["Investigation sheet :: Blood culture for suspected sepsis"], "Done - Culture Positive")
            self.assertEqual(tr["Investigation sheet :: Culture Positive Organism (Blood)"], "Klebsiella spp.")
            self.assertEqual(tr["Investigation sheet :: Gentamicin?"], "Sensitive")

            # Verify 2 date-grouped repeatable Investigation sheet events (2026-03-12 & 2026-03-14)
            cfg = build_program_configs(pipeline_ctx=ctx)[NEONATAL_PROGRAM]
            stage_payloads = build_stage_payloads(cfg, tr, "2026-03-12")
            inv_events = [sp for sp in stage_payloads if sp["stage_name"] == "Investigation sheet"]
            self.assertEqual(len(inv_events), 2)
            self.assertEqual([ev["eventDate"] for ev in inv_events], ["2026-03-12", "2026-03-14"])


if __name__ == "__main__":
    unittest.main()
