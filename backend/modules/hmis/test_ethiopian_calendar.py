"""Unit & API tests for Ethiopian MoH HMIS 21st-to-20th monthly reporting periods."""

from datetime import date, timedelta
import unittest

from fastapi.testclient import TestClient

from backend.app import app
from backend.core.security import create_access_token
from backend.modules.hmis.ethiopian_calendar import (
    HMIS_REPORTING_MONTHS,
    current_hmis_reporting_period,
    ethiopian_month_window,
    ethiopian_reporting_period_label,
    ethiopian_to_gregorian,
    get_calendar_info,
    gregorian_to_ethiopian,
    is_ethiopian_leap_year,
)


class EthiopianHmisCalendarTests(unittest.TestCase):
    def test_ethiopian_leap_years_and_new_year_dates(self):
        self.assertTrue(is_ethiopian_leap_year(2015))
        self.assertFalse(is_ethiopian_leap_year(2016))
        self.assertFalse(is_ethiopian_leap_year(2018))
        self.assertTrue(is_ethiopian_leap_year(2019))

        self.assertEqual(ethiopian_to_gregorian(2015, 1, 1), date(2022, 9, 11))
        self.assertEqual(ethiopian_to_gregorian(2016, 1, 1), date(2023, 9, 12))
        self.assertEqual(ethiopian_to_gregorian(2017, 1, 1), date(2024, 9, 11))
        self.assertEqual(ethiopian_to_gregorian(2018, 1, 1), date(2025, 9, 11))
        self.assertEqual(ethiopian_to_gregorian(2019, 1, 1), date(2026, 9, 11))
        self.assertEqual(ethiopian_to_gregorian(2020, 1, 1), date(2027, 9, 12))

    def test_hmis_21st_to_20th_windows_all_12_months_contiguous(self):
        # Hidar 2018 E.C. = Tikimt 21 – Hidar 20 = 2025-10-31 to 2025-11-29
        self.assertEqual(ethiopian_month_window(2018, 3), ("2025-10-31", "2025-11-29"))
        self.assertEqual(ethiopian_month_window(3, 2018), ("2025-10-31", "2025-11-29"))
        self.assertEqual(ethiopian_reporting_period_label(3), "Tikimt 21 – Hidar 20")

        # Meskerem includes Pagume: 35 days after non-leap year, 36 days after leap year
        s_2018, e_2018 = ethiopian_month_window(2018, 1)
        self.assertEqual((s_2018, e_2018), ("2025-08-27", "2025-09-30"))
        self.assertEqual((date.fromisoformat(e_2018) - date.fromisoformat(s_2018)).days + 1, 35)

        s_2020, e_2020 = ethiopian_month_window(2020, 1)
        self.assertEqual((s_2020, e_2020), ("2027-08-27", "2027-10-01"))
        self.assertEqual((date.fromisoformat(e_2020) - date.fromisoformat(s_2020)).days + 1, 36)

        # Verify zero gaps and zero overlaps across 3 full Ethiopian years (36 consecutive months)
        prev_end = None
        for ey in (2018, 2019, 2020):
            for em in range(1, 13):
                s_iso, e_iso = ethiopian_month_window(ey, em)
                s_dt = date.fromisoformat(s_iso)
                e_dt = date.fromisoformat(e_iso)
                if prev_end is not None:
                    self.assertEqual(s_dt, prev_end + timedelta(days=1))
                prev_end = e_dt

    def test_current_hmis_reporting_period_rollover_on_21st_and_pagume(self):
        # Tikimt 20, 2018 (2025-10-30) belongs to Tikimt (month 2)
        self.assertEqual(gregorian_to_ethiopian(2025, 10, 30), (2018, 2, 20))
        self.assertEqual(current_hmis_reporting_period(date(2025, 10, 30)), (2018, 2))
        # Tikimt 21, 2018 (2025-10-31) starts Hidar (month 3)
        self.assertEqual(gregorian_to_ethiopian(2025, 10, 31), (2018, 2, 21))
        self.assertEqual(current_hmis_reporting_period(date(2025, 10, 31)), (2018, 3))
        # Nehase 21, 2018 (2026-08-27) and Pagume 3, 2018 (2026-09-08) roll into Meskerem 2019
        self.assertEqual(current_hmis_reporting_period(date(2026, 8, 27)), (2019, 1))
        self.assertEqual(current_hmis_reporting_period(date(2026, 9, 8)), (2019, 1))

    def test_calendar_api_returns_hmis_21st_to_20th_window(self):
        info = get_calendar_info(2018, 3)
        self.assertEqual(info["month_name"], "Hidar")
        self.assertEqual(info["ethiopian_window"], "Tikimt 21 – Hidar 20")
        self.assertEqual(info["gregorian_start"], "2025-10-31")
        self.assertEqual(info["gregorian_end"], "2025-11-29")
        self.assertEqual(len(info["months"]), 12)
        self.assertEqual(info["months"], HMIS_REPORTING_MONTHS)

        token = create_access_token({"id": 1, "username": "admin", "role": "admin"})
        client = TestClient(app)
        res = client.get(
            "/api/hmis/ethiopian-calendar?year=2018&month=3",
            headers={"Authorization": f"Bearer {token}"},
        )
        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertEqual(body["period_code"], "201803")
        self.assertEqual(body["ethiopian_window"], "Tikimt 21 – Hidar 20")
        self.assertEqual(body["gregorian_start"], "2025-10-31")
        self.assertEqual(body["gregorian_end"], "2025-11-29")


if __name__ == "__main__":
    unittest.main()
