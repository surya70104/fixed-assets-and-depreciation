"""Money rules (no database needed)."""
from decimal import Decimal

import pytest

from app.money import MoneyError, apply_rate, format_inr, has_whole_paise, parse_amount, round_money


def test_floats_are_refused():
    with pytest.raises(MoneyError):
        parse_amount(0.1)


def test_bools_are_refused():
    with pytest.raises(MoneyError):
        parse_amount(True)


@pytest.mark.parametrize("bad", ["abc", "", "NaN", "Infinity"])
def test_bad_text_is_refused(bad):
    with pytest.raises(MoneyError):
        parse_amount(bad)


def test_strings_and_ints_are_accepted_and_commas_ignored():
    assert parse_amount("45,50,000.25") == Decimal("4550000.25")
    assert parse_amount(7) == Decimal(7)


def test_rounding_is_half_up_not_bankers():
    assert round_money(Decimal("2.675")) == Decimal("2.68")
    assert round_money(Decimal("2.665")) == Decimal("2.67")  # banker's rounding would give 2.66
    assert round_money(Decimal("-2.675")) == Decimal("-2.68")


def test_floats_would_have_drifted_but_decimals_do_not():
    total = sum((Decimal("0.1") for _ in range(10)), Decimal(0))
    assert total == Decimal("1.0")
    assert sum([0.1] * 10) != 1.0  # why floats are banned


def test_whole_paise_check():
    assert has_whole_paise(Decimal("10.25"))
    assert not has_whole_paise(Decimal("10.255"))


def test_spec_worked_example_rate_arithmetic():
    """The spec's block example, section 2: only the rate arithmetic (the block engine itself is Stage 5)."""
    full_rate_pool = Decimal("4000000") + Decimal("1000000") - Decimal("300000")
    assert full_rate_pool == Decimal("4700000")
    assert apply_rate(full_rate_pool, Decimal("15")) == Decimal("705000.00")
    assert apply_rate(Decimal("600000"), Decimal("7.5")) == Decimal("45000.00")
    total = apply_rate(full_rate_pool, Decimal("15")) + apply_rate(Decimal("600000"), Decimal("7.5"))
    assert total == Decimal("750000.00")
    closing = full_rate_pool + Decimal("600000") - total
    assert closing == Decimal("4550000.00")


@pytest.mark.parametrize(
    "value, expected",
    [
        ("0", "₹0.00"),
        ("999.5", "₹999.50"),
        ("1000", "₹1,000.00"),
        ("100000", "₹1,00,000.00"),
        ("4550000", "₹45,50,000.00"),
        ("123456789.01", "₹12,34,56,789.01"),
        ("-300000", "-₹3,00,000.00"),
    ],
)
def test_indian_grouping(value, expected):
    assert format_inr(Decimal(value)) == expected


def test_negative_in_brackets_like_the_spec_tables():
    assert format_inr(Decimal("-300000"), symbol=False, negative_in_brackets=True) == "(3,00,000.00)"
