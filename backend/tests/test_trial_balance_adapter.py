"""The Trial Balance doorway (mock). No database needed."""
import dataclasses
import datetime as dt
from decimal import Decimal

import pytest

from app.adapters.trial_balance import (
    MockTrialBalanceProvider,
    TrialBalanceNotFoundError,
    TrialBalanceNotLockedError,
    line,
)
from tests.sample_tb import sample_trial_balance


def test_sample_trial_balance_balances():
    tb = sample_trial_balance()
    assert tb.is_balanced
    assert tb.total == Decimal("0")


def test_locked_tb_is_returned():
    provider = MockTrialBalanceProvider()
    provider.add(sample_trial_balance("ACME", dt.date(2027, 3, 31)))
    tb = provider.get_locked_trial_balance("ACME", dt.date(2027, 3, 31))
    assert tb.entity_ref == "ACME"
    assert tb.snapshot_ref == "mock:ACME:2027-03-31"


def test_unlocked_tb_is_refused():
    provider = MockTrialBalanceProvider()
    provider.add(sample_trial_balance("ACME"), locked=False)
    with pytest.raises(TrialBalanceNotLockedError):
        provider.get_locked_trial_balance("ACME", dt.date(2027, 3, 31))


def test_missing_tb_is_reported():
    with pytest.raises(TrialBalanceNotFoundError):
        MockTrialBalanceProvider().get_locked_trial_balance("NOPE", dt.date(2027, 3, 31))


def test_fingerprint_is_stable_and_changes_when_a_number_changes():
    tb = sample_trial_balance()
    assert tb.content_hash == sample_trial_balance().content_hash
    changed = dataclasses.replace(tb, lines=tb.lines + (line("9999", "Extra", "Other", "1.00"),))
    assert changed.content_hash != tb.content_hash
    assert not changed.is_balanced


def test_amounts_are_decimals_not_floats():
    assert all(isinstance(l.closing_balance, Decimal) for l in sample_trial_balance().lines)
