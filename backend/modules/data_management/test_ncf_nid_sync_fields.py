"""Unit tests for the 4 NCF -> NID sync field fixes:
1. NICU stay days (PizoI3THBAU): discharge - admission (UTC->UTC+3, same-day=1, negative/missing skipped)
2. Breast milk feeding initiation time (eTfFcAx4rD3): independent of vG3ynuhlFvr, never overwritten by bMOuGjtvmMk
3. Breast milk start date (K0YTHJ99oSo): NURSE_FOLLOWUP primary (earliest chronological), KMC fallback
4. Feeding (other than breast milk) start date (X21J4DGwIYU): NURSE_FOLLOWUP earliest chronological event
"""
from __future__ import annotations

import unittest

from backend.modules.data_management import ncf_nid_sync as S


def _dv_map(evt: dict) -> dict:
    return {dv["dataElement"]: dv["value"] for dv in evt.get("dataValues", [])}


class TestNcfNidFourFieldFixes(unittest.TestCase):
    def test_nicu_days_multiday_same_day_timezone_and_missing(self):
        # Multi-day stay: Oct 22 -> Oct 26 = 4 days
        ncf_multi = {
            "NICU_ADMISSION": [{"eventDate": "2026-10-22", "dataValues": [{"dataElement": "PadsjZCM10U", "value": "2026-10-22"}]}],
            "DISCHARGE_CARE": [{"eventDate": "2026-10-26", "dataValues": [{"dataElement": "VNV2QYQpebO", "value": "2026-10-26T01:00:00.000Z"}]}],
        }
        nid = {"dataValues": []}
        S.sync_nicu_days(ncf_multi, nid)
        self.assertEqual(_dv_map(nid).get("PizoI3THBAU"), "4")

        # Same-day admission & discharge (0 calendar days -> 1 for INTEGER_POSITIVE)
        ncf_same = {
            "NICU_ADMISSION": [{"eventDate": "2026-11-27", "dataValues": [{"dataElement": "PadsjZCM10U", "value": "2026-11-27"}]}],
            "DISCHARGE_CARE": [{"eventDate": "2026-11-27", "dataValues": []}],
        }
        nid_same = {"dataValues": []}
        S.sync_nicu_days(ncf_same, nid_same)
        self.assertEqual(_dv_map(nid_same).get("PizoI3THBAU"), "1")

        # UTC midnight crossing: 2026-10-22T22:30:00.000Z is 2026-10-23 01:30 in Ethiopia (UTC+3) -> 1 day from Oct 22 -> Oct 23 (actually 2 days from Oct 21!)
        ncf_tz = {
            "NICU_ADMISSION": [{"eventDate": "2026-10-21", "dataValues": [{"dataElement": "PadsjZCM10U", "value": "2026-10-21"}]}],
            "DISCHARGE_CARE": [{"eventDate": "2026-10-22", "dataValues": [{"dataElement": "VNV2QYQpebO", "value": "2026-10-22T22:30:00.000Z"}]}],
        }
        nid_tz = {"dataValues": []}
        S.sync_nicu_days(ncf_tz, nid_tz)
        self.assertEqual(_dv_map(nid_tz).get("PizoI3THBAU"), "2")

        # Inverted dates (discharge before admission) -> skipped
        ncf_inv = {
            "NICU_ADMISSION": [{"eventDate": "2026-07-02", "dataValues": [{"dataElement": "PadsjZCM10U", "value": "2026-07-02"}]}],
            "DISCHARGE_CARE": [{"eventDate": "2026-06-29", "dataValues": [{"dataElement": "VNV2QYQpebO", "value": "2026-06-29T07:43:00.000Z"}]}],
        }
        nid_inv = {"dataValues": []}
        S.sync_nicu_days(ncf_inv, nid_inv)
        self.assertIsNone(_dv_map(nid_inv).get("PizoI3THBAU"))

    def test_breast_milk_feeding_initiation_time_independent_and_not_clobbered(self):
        # Case A: vG3ynuhlFvr='0' (or missing), but eTfFcAx4rD3='07:35' IS recorded on KMC
        ncf_a = {
            "KMC_FOLLOWUP": [{
                "eventDate": "2026-11-29T00:00:00.000",
                "dataValues": [
                    {"dataElement": "vG3ynuhlFvr", "value": "0"},
                    {"dataElement": "eTfFcAx4rD3", "value": "07:35"},
                ],
            }],
        }
        nid_a = {"dataValues": []}
        S.sync_kmc(ncf_a, nid_a)
        m_a = _dv_map(nid_a)
        self.assertEqual(m_a.get("vG3ynuhlFvr"), "0")
        self.assertEqual(m_a.get("eTfFcAx4rD3"), "07:35")

        # Case B: vG3ynuhlFvr='1', BOTH eTfFcAx4rD3='05:00' and bMOuGjtvmMk='06:00' recorded -> neither overwrites the other
        ncf_b = {
            "KMC_FOLLOWUP": [{
                "eventDate": "2026-10-22T00:00:00.000",
                "dataValues": [
                    {"dataElement": "vG3ynuhlFvr", "value": "1"},
                    {"dataElement": "eTfFcAx4rD3", "value": "05:00"},
                    {"dataElement": "bMOuGjtvmMk", "value": "06:00"},
                    {"dataElement": "RSlquOUbjiA", "value": "2026-10-22"},
                ],
            }],
        }
        nid_b = {"dataValues": []}
        S.sync_kmc(ncf_b, nid_b)
        m_b = _dv_map(nid_b)
        self.assertEqual(m_b.get("eTfFcAx4rD3"), "05:00")
        self.assertEqual(m_b.get("bMOuGjtvmMk"), "06:00")
        self.assertEqual(m_b.get("RSlquOUbjiA"), "2026-10-22")

        # Case C: eTfFcAx4rD3 blank on 1st KMC event, recorded on 2nd KMC event
        ncf_c = {
            "KMC_FOLLOWUP": [
                {"eventDate": "2026-10-22T00:00:00.000", "dataValues": [{"dataElement": "vG3ynuhlFvr", "value": "1"}]},
                {"eventDate": "2026-10-23T00:00:00.000", "dataValues": [{"dataElement": "vG3ynuhlFvr", "value": "1"}, {"dataElement": "eTfFcAx4rD3", "value": "08:15"}]},
            ],
        }
        nid_c = {"dataValues": []}
        S.sync_kmc(ncf_c, nid_c)
        self.assertEqual(_dv_map(nid_c).get("eTfFcAx4rD3"), "08:15")
        self.assertEqual(_dv_map(nid_c).get("bMOuGjtvmMk"), "08:15")

    def test_feeding_start_dates_nurse_primary_chronological_and_kmc_fallback(self):
        # Case A: NURSE_FOLLOWUP events returned newest-first -> must pick earliest chronological date,
        # and NURSE_FOLLOWUP K0YTHJ99oSo takes priority over KMC RSlquOUbjiA
        ncf_a = {
            "NURSE_FOLLOWUP": [
                {"eventDate": "2026-11-29T00:00:00.000", "dataValues": [
                    {"dataElement": "K0YTHJ99oSo", "value": "2026-11-29"},
                    {"dataElement": "X21J4DGwIYU", "value": "2026-11-29"},
                ]},
                {"eventDate": "2026-11-26T00:00:00.000", "dataValues": [
                    {"dataElement": "K0YTHJ99oSo", "value": "2026-11-26"},
                    {"dataElement": "X21J4DGwIYU", "value": "2026-11-27"},
                ]},
            ],
            "KMC_FOLLOWUP": [
                {"eventDate": "2026-11-28T00:00:00.000", "dataValues": [
                    {"dataElement": "RSlquOUbjiA", "value": "2026-11-28"},
                ]},
            ],
        }
        nid_a = {"dataValues": []}
        S.sync_breast_milk_start_fallback(ncf_a, nid_a)
        m_a = _dv_map(nid_a)
        self.assertEqual(m_a.get("K0YTHJ99oSo"), "2026-11-26")
        self.assertEqual(m_a.get("X21J4DGwIYU"), "2026-11-27")

        # Case B: NURSE_FOLLOWUP empty -> K0YTHJ99oSo falls back to earliest KMC RSlquOUbjiA
        ncf_b = {
            "NURSE_FOLLOWUP": [{"eventDate": "2026-10-23", "dataValues": []}],
            "KMC_FOLLOWUP": [
                {"eventDate": "2026-10-25", "dataValues": [{"dataElement": "RSlquOUbjiA", "value": "2026-10-25"}]},
                {"eventDate": "2026-10-22", "dataValues": [{"dataElement": "RSlquOUbjiA", "value": "2026-10-22"}]},
            ],
        }
        nid_b = {"dataValues": []}
        S.sync_breast_milk_start_fallback(ncf_b, nid_b)
        m_b = _dv_map(nid_b)
        self.assertEqual(m_b.get("K0YTHJ99oSo"), "2026-10-22")
        self.assertIsNone(m_b.get("X21J4DGwIYU"))

    def test_sync_tei_promotes_nid_enrollment_and_events_completed_when_ncf_completed(self):
        updated_events = []
        updated_enrollments = []

        class _FakeClient:
            def get_events(self, program, stage, tei):
                if program == S.NCF_PROGRAM and stage == S.NCF_STAGE["DISCHARGE_CARE"]:
                    return [{
                        "event": "ev_ncf_dis",
                        "status": "COMPLETED",
                        "eventDate": "2026-12-10",
                        "dataValues": [
                            {"dataElement": "ZkeSH8X8MKK", "value": "2450"},
                            {"dataElement": "XITh8vyfqaR", "value": "1"},
                        ],
                    }]
                if program == S.NID_PROGRAM and stage == S.NID_STAGE["ADMISSION"]:
                    return [{
                        "event": "ev_nid_adm",
                        "status": "ACTIVE",
                        "eventDate": "2026-12-08",
                        "dataValues": [{"dataElement": "in_adm_dummy", "value": "1"}],
                    }]
                return []

            def get_enrollment(self, tei, program):
                if program == S.NID_PROGRAM:
                    return {
                        "enrollment": "nid_enr_1",
                        "status": "ACTIVE",
                        "orgUnit": "ou_1",
                        "enrollmentDate": "2026-12-08",
                        "incidentDate": "2026-12-08",
                    }
                if program == S.NCF_PROGRAM:
                    return {
                        "enrollment": "ncf_enr_1",
                        "status": "COMPLETED",
                        "orgUnit": "ou_1",
                        "enrollmentDate": "2026-12-08",
                    }
                return None

            def get(self, path, params=None):
                return {"trackedEntityInstance": "nid_1", "orgUnit": "ou_1", "attributes": []}

            def update_tei(self, payload, dry_run=False):
                return {"status": "OK"}

            def update_event(self, payload, dry_run=False):
                updated_events.append(payload)
                return {"status": "OK"}

            def create_event(self, payload, dry_run=False):
                updated_events.append(payload)
                return {"status": "OK"}

            def update_enrollment(self, payload, dry_run=False):
                updated_enrollments.append(payload)
                return {"status": "OK"}

        ncf_tei = {
            "trackedEntityInstance": "ncf_1",
            "orgUnit": "ou_1",
            "attributes": [{"attribute": "Xam97lYmJB7", "value": "ADMT0000000999"}],
        }
        S.sync_tei(_FakeClient(), ncf_tei, "nid_1", is_new_tei=False, dry_run=False)
        self.assertTrue(any(e.get("status") == "COMPLETED" for e in updated_events))
        self.assertTrue(all(e.get("status") == "COMPLETED" for e in updated_events))
        self.assertEqual(len(updated_enrollments), 1)
        self.assertEqual(updated_enrollments[0]["status"], "COMPLETED")
        self.assertEqual(updated_enrollments[0]["enrollment"], "nid_enr_1")


if __name__ == "__main__":
    unittest.main()
