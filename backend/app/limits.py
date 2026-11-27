"""The range of values the app accepts (Stage 15, hardening).

A date such as year 1 or 9999 is a typing mistake, but it used to be saved and then crash every depreciation report of the
company: events are permanent, so one slip could not simply be deleted. The limits are wide enough for any real asset.

Plain values only, so that the pure engines may import this module. The request types built on them are in `input_types`.
"""
from __future__ import annotations

import datetime as dt
from decimal import Decimal

EARLIEST_DATE = dt.date(1900, 1, 1)
LATEST_DATE = dt.date(2100, 12, 31)
# below the 16 digits the database holds, so that totals of many assets still fit
MAX_AMOUNT = Decimal("9999999999999.99")
MAX_QUANTITY = Decimal("999999999999.999")


def date_in_range(day: dt.date) -> bool:
    return EARLIEST_DATE <= day <= LATEST_DATE
