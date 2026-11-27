"""A small balanced Trial Balance with invented numbers, for the adapter tests."""
from __future__ import annotations

import datetime as dt

from app.adapters.trial_balance import LockedTrialBalance, line


def sample_trial_balance(entity_ref: str = "DEMO", period_end: dt.date = dt.date(2027, 3, 31)) -> LockedTrialBalance:
    return LockedTrialBalance(
        snapshot_ref=f"mock:{entity_ref}:{period_end.isoformat()}",
        entity_ref=entity_ref,
        period_start=dt.date(period_end.year - 1, 4, 1),
        period_end=period_end,
        locked_at=dt.datetime(period_end.year, 4, 15, 10, 0, tzinfo=dt.timezone.utc),
        lines=(
            line("1001", "Plant and Machinery - Cost", "Property, Plant and Equipment", "5600000.00"),
            line("1002", "Plant and Machinery - Accumulated Depreciation", "Property, Plant and Equipment", "-1450000.00"),
            line("1003", "Computers - Cost", "Property, Plant and Equipment", "900000.00"),
            line("1004", "Computers - Accumulated Depreciation", "Property, Plant and Equipment", "-600000.00"),
            line("1010", "Capital Work in Progress", "Capital work-in-progress", "1200000.00"),
            line("2001", "Bank", "Cash and bank balances", "3000000.00"),
            line("3001", "Share Capital", "Equity", "-8650000.00"),
        ),
    )
