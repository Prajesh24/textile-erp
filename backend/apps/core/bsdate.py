"""Bikram Sambat (BS) <-> AD helpers and Nepal fiscal-year arithmetic.

The Nepali fiscal year runs from Shrawan 1 (BS month 4) to the last day of
Ashadh (BS month 3) of the following BS year.
"""

from __future__ import annotations

import datetime as dt

import nepali_datetime

SHRAWAN = 4


def ad_to_bs(d: dt.date) -> nepali_datetime.date:
    return nepali_datetime.date.from_datetime_date(d)


def bs_to_ad(y: int, m: int, day: int) -> dt.date:
    return nepali_datetime.date(y, m, day).to_datetime_date()


def format_bs(d: dt.date) -> str:
    """ISO-style BS string, e.g. 2083-08-15."""
    b = ad_to_bs(d)
    return f"{b.year:04d}-{b.month:02d}-{b.day:02d}"


def fiscal_year_start_bs_year(d: dt.date) -> int:
    """BS year in which the fiscal year containing AD date `d` starts."""
    b = ad_to_bs(d)
    return b.year if b.month >= SHRAWAN else b.year - 1


def fiscal_year_label(start_bs_year: int) -> str:
    """2083 -> '2083/84'."""
    return f"{start_bs_year}/{(start_bs_year + 1) % 100:02d}"


def fiscal_year_bounds(start_bs_year: int) -> tuple[dt.date, dt.date]:
    """AD (start, end) dates of the fiscal year beginning Shrawan 1 of `start_bs_year`."""
    start = bs_to_ad(start_bs_year, SHRAWAN, 1)
    end = bs_to_ad(start_bs_year + 1, SHRAWAN, 1) - dt.timedelta(days=1)
    return start, end
