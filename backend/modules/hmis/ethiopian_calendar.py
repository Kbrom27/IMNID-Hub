"""Ethiopian Calendar utilities for MoH HMIS monthly reporting (21st to 20th cycle)."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Tuple, Optional

ETHIOPIAN_MONTHS = [
    "Meskerem",  # 1  (HMIS: Nehase 21 prev year – Meskerem 20, includes Pagume)
    "Tikimt",    # 2  (HMIS: Meskerem 21 – Tikimt 20)
    "Hidar",     # 3  (HMIS: Tikimt 21 – Hidar 20)
    "Tahsas",    # 4  (HMIS: Hidar 21 – Tahsas 20)
    "Tir",       # 5  (HMIS: Tahsas 21 – Tir 20)
    "Yekatit",   # 6  (HMIS: Tir 21 – Yekatit 20)
    "Megabit",   # 7  (HMIS: Yekatit 21 – Megabit 20)
    "Miazia",    # 8  (HMIS: Megabit 21 – Miazia 20)
    "Ginbot",    # 9  (HMIS: Miazia 21 – Ginbot 20)
    "Sene",      # 10 (HMIS: Ginbot 21 – Sene 20)
    "Hamle",     # 11 (HMIS: Sene 21 – Hamle 20)
    "Nehase",    # 12 (HMIS: Hamle 21 – Nehase 20)
    "Pagume",    # 13 (5 days, 6 in Ethiopian leap year ey % 4 == 3; included in Meskerem HMIS window)
]

HMIS_REPORTING_MONTHS = ETHIOPIAN_MONTHS[:12]


def is_ethiopian_leap_year(ey: int) -> bool:
    """Return True if Ethiopian year `ey` has a 6-day Pagume (e.g. 2015, 2019, 2023 E.C.)."""
    return (ey % 4) == 3


def ethiopian_to_gregorian(ey: int, em: int, ed: int) -> date:
    """Convert an Ethiopian calendar date (ey, em, ed) to a Gregorian date.

    1 Meskerem 1 E.C. = 29 Aug 8 AD (Julian) = 27 Aug 8 AD (proleptic Gregorian).
    Ethiopian leap years occur when ey % 4 == 3, adding Pagume 6 at the end of
    year `ey` so 1 Meskerem of `ey + 1` falls on Sep 12 instead of Sep 11.
    """
    epoch = date(8, 8, 27)
    days = 365 * (ey - 1) + (ey // 4) + 30 * (em - 1) + (ed - 1)
    return epoch + timedelta(days=days)


def gregorian_to_ethiopian(gy: int, gm: int, gd: int) -> Tuple[int, int, int]:
    """Convert a Gregorian calendar date to Ethiopian (year, month, day)."""
    target = date(gy, gm, gd)
    ey = gy - 8
    for candidate_y in (gy - 9, gy - 8, gy - 7):
        new_year = ethiopian_to_gregorian(candidate_y, 1, 1)
        if new_year <= target:
            ey = candidate_y
    days_diff = (target - ethiopian_to_gregorian(ey, 1, 1)).days
    if days_diff < 360:
        em = (days_diff // 30) + 1
        ed = (days_diff % 30) + 1
    else:
        em = 13
        ed = days_diff - 360 + 1
    return ey, em, ed


def ethiopian_reporting_period_label(month_index: int) -> str:
    """Human-readable Ethiopian MoH HMIS 21st–20th span for a reporting month (1..12)."""
    if month_index == 1:
        return "Nehase 21 – Meskerem 20"
    if 2 <= month_index <= 12:
        prev_name = ETHIOPIAN_MONTHS[month_index - 2]
        curr_name = ETHIOPIAN_MONTHS[month_index - 1]
        return f"{prev_name} 21 – {curr_name} 20"
    if month_index == 13:
        return "Pagume 1 – Pagume 5/6"
    return ""


def ethiopian_month_window(arg1: int, arg2: int) -> Tuple[str, str]:
    """Gregorian (start, end) for one Ethiopian MoH HMIS monthly reporting period.

    Official MoH HMIS reporting rule:
    - Each monthly reporting period runs from the 21st of the previous Ethiopian
      month through the 20th of the reporting Ethiopian month (end inclusive).
    - Meskerem (month 1) runs from Nehase 21 of the previous Ethiopian year
      through Meskerem 20 of the reporting year, capturing Pagume (5 or 6 days).
    - Example: Hidar (month 3) = Tikimt 21 to Hidar 20 E.C.
      (2025-10-31 to 2025-11-29 in 2018 E.C.).

    Accepts either (month_index, eth_year) or (eth_year, month_index).
    """
    if arg1 > 100:
        eth_year, month_index = arg1, arg2
    else:
        month_index, eth_year = arg1, arg2

    if month_index == 1:
        start = ethiopian_to_gregorian(eth_year - 1, 12, 21)
        end = ethiopian_to_gregorian(eth_year, 1, 20)
    elif 2 <= month_index <= 12:
        start = ethiopian_to_gregorian(eth_year, month_index - 1, 21)
        end = ethiopian_to_gregorian(eth_year, month_index, 20)
    else:  # Legacy Pagume fallback if month 13 is requested directly
        last_day = 6 if is_ethiopian_leap_year(eth_year) else 5
        start = ethiopian_to_gregorian(eth_year, 13, 1)
        end = ethiopian_to_gregorian(eth_year, 13, last_day)
    return start.isoformat(), end.isoformat()


def current_hmis_reporting_period(ref_date: Optional[date] = None) -> Tuple[int, int]:
    """Return active (eth_year, reporting_month 1..12) under the HMIS 21st–20th rule."""
    d = ref_date or datetime.now().date()
    ey, em, ed = gregorian_to_ethiopian(d.year, d.month, d.day)
    if em == 13 or (em == 12 and ed >= 21):
        return ey + 1, 1
    if ed >= 21:
        return ey, em + 1
    return ey, em


def current_ethiopian_year() -> int:
    ey, _ = current_hmis_reporting_period()
    return ey


def get_ethiopian_years_list() -> list[str]:
    curr = current_ethiopian_year()
    return [str(y) for y in range(curr - 15, curr + 2)]


def get_calendar_info(year: Optional[int] = None, month: Optional[int] = None) -> dict:
    curr_year, curr_month = current_hmis_reporting_period()
    target_year = year or curr_year
    target_month = month or curr_month
    windows = {}
    for idx, name in enumerate(HMIS_REPORTING_MONTHS, 1):
        s, e = ethiopian_month_window(idx, target_year)
        windows[name] = {
            "month_index": idx,
            "ethiopian_window": ethiopian_reporting_period_label(idx),
            "start": s,
            "end": e,
        }

    s_target, e_target = ethiopian_month_window(target_month, target_year)

    return {
        "year": target_year,
        "month": target_month,
        "month_name": ETHIOPIAN_MONTHS[target_month - 1] if 1 <= target_month <= 13 else "",
        "ethiopian_window": ethiopian_reporting_period_label(target_month),
        "gregorian_start": s_target,
        "gregorian_end": e_target,
        "current_year": curr_year,
        "current_month": curr_month,
        "months": HMIS_REPORTING_MONTHS,
        "available_years": get_ethiopian_years_list(),
        "current_year_windows": windows,
    }
