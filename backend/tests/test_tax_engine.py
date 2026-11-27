"""Stage 5: the pure income-tax block engine. No database is used in this file."""
from __future__ import annotations

import ast
import datetime as dt
from decimal import Decimal as D
from itertools import product
from pathlib import Path

import pytest

from app.engines import tax_block as eng
from app.engines.tax_block import (
    Addition, BlockInput, Deduction, TaxEngineError, TaxParams, compute_block, days_in_use,
)

P2026 = TaxParams(2026, D(15), short_use_year1_pct=D(10), short_use_deferred_pct=D(10))


def day(s: str) -> dt.date:
    return dt.date.fromisoformat(s)


def add(code, cost, put, kind="acquire", acquired=None, eligible=False, asset_id=1):
    return Addition(asset_id, code, kind, D(cost), day(put), day(acquired) if acquired else day(put), eligible)


def sale(code, consideration, on="2026-08-15", asset_id=99):
    return Deduction(asset_id, code, day(on), None if consideration is None else D(consideration))


# ================================================================================================ golden example ==
class TestSpecificationExample:
    """Section 2 of the specification: plant and machinery at 15%."""

    def result(self):
        block = BlockInput(
            opening_wdv=D("4000000"),
            additions=(add("MAY", "1000000", "2026-05-10"), add("DEC", "600000", "2026-12-10", asset_id=2)),
            deductions=(sale("SOLD", "300000"),),
        )
        return compute_block(P2026, block)

    def test_every_line_of_the_table(self):
        r = self.result()
        assert r.opening_wdv == D("4000000")
        assert r.additions_full == D("1000000")  # put to use for 180 days or more
        assert r.deductions == D("300000")  # consideration on sale
        assert r.full_rate_pool == D("4700000")
        assert r.normal_depreciation_full == D("705000.00")  # at 15%
        assert r.half_rate_pool == D("600000")  # the December addition
        assert r.normal_depreciation_half == D("45000.00")  # at 7.5%
        assert r.depreciation == D("750000.00")  # total depreciation for the year
        assert r.closing_wdv == D("4550000.00")  # closing WDV of the block

    def test_the_two_additions_land_in_the_right_pools_with_their_day_counts(self):
        lines = {l.asset_code: l for l in self.result().addition_lines}
        assert (lines["MAY"].bucket, lines["MAY"].days_in_use) == ("full", 326)  # 10 May - 31 Mar
        assert (lines["DEC"].bucket, lines["DEC"].days_in_use) == ("half", 112)  # 10 Dec - 31 Mar

    def test_the_sale_produces_no_tax_gain_or_loss(self):
        """Acceptance test 2, tax side: the 3,00,000 simply vanishes into the block (the books show their own 80,000 gain)."""
        r = self.result()
        assert r.excess_consideration == 0
        assert "CONSIDERATION_EXCEEDS_BLOCK" not in r.warnings and "BLOCK_FULLY_REDUCED" not in r.warnings
        assert r.closing_wdv == D("4000000") + D("1600000") - D("300000") - D("750000")

    def test_without_the_sale_the_depreciation_would_be_higher_proving_the_block_absorbed_it(self):
        no_sale = compute_block(P2026, BlockInput(D("4000000"), additions=(add("MAY", "1000000", "2026-05-10"),
                                                                           add("DEC", "600000", "2026-12-10", asset_id=2))))
        assert no_sale.depreciation - self.result().depreciation == D("45000.00")  # 15% of the 3,00,000


# ================================================================================================ 180-day test =====
class TestHundredAndEightyDayTest:
    @pytest.mark.parametrize("put, days, bucket", [
        ("2026-04-01", 365, "full"),
        ("2026-10-03", 180, "full"),  # Oct 3-31 (29) + 30 + 31 + 31 + 28 + 31 = 180: the boundary day is still full-rate
        ("2026-10-04", 179, "half"),
        ("2027-03-31", 1, "half"),  # the last day counts as one day
    ])
    def test_the_boundary_in_an_ordinary_year(self, put, days, bucket):
        r = compute_block(P2026, BlockInput(D(0), additions=(add("X", "1000", put),)))
        assert (r.addition_lines[0].days_in_use, r.addition_lines[0].bucket) == (days, bucket)

    @pytest.mark.parametrize("put, days, bucket", [
        ("2027-10-03", 181, "full"),  # tax year 2027-28 contains 29 Feb 2028
        ("2027-10-04", 180, "full"),
        ("2027-10-05", 179, "half"),
    ])
    def test_the_boundary_in_a_leap_year(self, put, days, bucket):
        r = compute_block(TaxParams(2027, D(15)), BlockInput(D(0), additions=(add("X", "1000", put),)))
        assert (r.addition_lines[0].days_in_use, r.addition_lines[0].bucket) == (days, bucket)

    def test_crossing_the_boundary_moves_the_cost_between_the_pools_and_changes_the_depreciation(self):
        """Acceptance test 3, in the engine: only the date changed."""
        before = compute_block(P2026, BlockInput(D("100000"), additions=(add("X", "600000", "2026-12-10"),)))
        after = compute_block(P2026, BlockInput(D("100000"), additions=(add("X", "600000", "2026-05-15"),)))
        assert (before.additions_full, before.additions_half) == (D(0), D("600000"))
        assert (after.additions_full, after.additions_half) == (D("600000"), D(0))
        assert before.depreciation == D("15000.00") + D("45000.00")  # 15% of 1,00,000 + 7.5% of 6,00,000
        assert after.depreciation == D("105000.00")  # 15% of 7,00,000
        assert after.depreciation - before.depreciation == D("45000.00")

    def test_half_rate_needs_the_asset_to_be_acquired_in_the_year_of_first_use(self):
        """Both first used on 4 October 2026 (179 days). Only the one bought in the same tax year gets the half rate."""
        same_year = compute_block(P2026, BlockInput(D(0), additions=(add("X", "100000", "2026-10-04", acquired="2026-04-01"),)))
        earlier = compute_block(P2026, BlockInput(D(0), additions=(add("X", "100000", "2026-10-04", acquired="2026-03-31"),)))
        assert same_year.addition_lines[0].bucket == "half" and same_year.depreciation == D("7500.00")
        assert earlier.addition_lines[0].bucket == "full" and earlier.depreciation == D("15000.00")
        assert (earlier.addition_lines[0].days_in_use, earlier.additions_full, earlier.additions_half) == (179, D("100000"), D(0))

    def test_an_earlier_year_purchase_used_on_the_very_last_day_still_gets_the_full_rate(self):
        r = compute_block(P2026, BlockInput(D(0), additions=(add("X", "100000", "2027-03-31", acquired="2024-07-01"),)))
        assert r.addition_lines[0].bucket == "full" and r.depreciation == D("15000.00")

    def test_an_improvement_is_tested_from_its_own_date(self):
        r = compute_block(P2026, BlockInput(D("500000"), additions=(add("PM", "100000", "2026-11-01", kind="improve"),)))
        assert r.addition_lines[0].bucket == "half" and r.additions_half == D("100000")
        assert r.addition_lines[0].days_in_use == 151  # 1 Nov - 31 Mar: 30 + 31 + 31 + 28 + 31

    def test_days_helper(self):
        assert days_in_use(day("2026-05-10"), 2026) == 326 and days_in_use(day("2027-04-01"), 2026) == 0

    def test_an_addition_from_another_tax_year_is_ignored_and_flagged(self):
        r = compute_block(P2026, BlockInput(D("1000"), additions=(add("OLD", "5000", "2025-06-01"), add("NEW", "2000", "2026-06-01", asset_id=2))))
        assert r.additions_full == D("2000") and "ADDITION_OUTSIDE_TAX_YEAR:OLD" in r.warnings
        assert [l.bucket for l in r.addition_lines] == ["outside_year", "full"]


# ================================================================================================ deductions =======
class TestDeductions:
    def test_consideration_reduces_the_block_and_depreciation_follows_the_smaller_pool(self):
        r = compute_block(P2026, BlockInput(D("1000000"), deductions=(sale("S", "300000"),)))
        assert (r.deductions, r.full_rate_pool, r.depreciation, r.closing_wdv) == (D("300000"), D("700000"), D("105000.00"), D("595000.00"))

    def test_it_reduces_opening_plus_full_additions_first(self):
        r = compute_block(P2026, BlockInput(D("100000"), additions=(add("F", "400000", "2026-05-01"), add("H", "600000", "2026-12-20", asset_id=2)),
                                            deductions=(sale("S", "300000"),)))
        assert r.full_rate_pool == D("200000") and r.half_rate_pool == D("600000")  # the half pool is untouched

    def test_it_spills_onto_the_half_rate_additions_only_after_the_full_pool_is_exhausted(self):
        r = compute_block(P2026, BlockInput(D("100000"), additions=(add("H", "600000", "2026-12-10"),), deductions=(sale("S", "300000"),)))
        assert r.full_rate_pool == 0 and r.half_rate_pool == D("400000")  # 1,00,000 off the full side, 2,00,000 off the half
        assert r.normal_depreciation == D("30000.00")  # 4,00,000 x 15% x 0.5
        assert r.closing_wdv == D("370000.00") and r.excess_consideration == 0

    def test_the_block_never_goes_below_nil_and_the_excess_is_flagged_not_computed(self):
        r = compute_block(P2026, BlockInput(D("100000"), additions=(add("H", "50000", "2026-12-10"),), deductions=(sale("S", "400000"),)))
        assert r.deductions == D("150000") and r.excess_consideration == D("250000")
        assert r.full_rate_pool == 0 and r.half_rate_pool == 0 and r.depreciation == 0 and r.closing_wdv == 0
        assert {"CONSIDERATION_EXCEEDS_BLOCK", "BLOCK_FULLY_REDUCED"} <= set(r.warnings)

    def test_several_sales_are_summed(self):
        r = compute_block(P2026, BlockInput(D("1000000"), deductions=(sale("A", "100000", asset_id=1), sale("B", "50000", asset_id=2))))
        assert r.consideration_total == D("150000") and len(r.deduction_lines) == 2

    def test_a_sale_with_no_consideration_counts_as_nil_and_is_flagged(self):
        r = compute_block(P2026, BlockInput(D("1000000"), deductions=(sale("A", None),)))
        assert r.deductions == 0 and "DISPOSAL_WITHOUT_CONSIDERATION:A" in r.warnings and r.deduction_lines[0].consideration == 0

    def test_an_exactly_emptied_block_is_flagged_for_review(self):
        r = compute_block(P2026, BlockInput(D("100000"), deductions=(sale("A", "100000"),)))
        assert r.closing_wdv == 0 and "BLOCK_FULLY_REDUCED" in r.warnings and r.excess_consideration == 0


# ================================================================================================ additional dep ===
class TestAdditionalDepreciation:
    def test_twenty_percent_of_cost_when_used_for_180_days_or_more(self):
        r = compute_block(P2026, BlockInput(D(0), additions=(add("M", "1000000", "2026-05-10", eligible=True),)))
        assert (r.additional_current, r.additional_claimed, r.additional_deferred) == (D("200000.00"), D("200000.00"), D(0))
        assert r.depreciation == D("150000.00") + D("200000.00")  # 15% of 10,00,000 plus the additional 20%
        assert r.closing_wdv == D("650000.00")

    def test_ten_percent_now_and_ten_percent_deferred_when_used_for_fewer_than_180_days(self):
        r = compute_block(P2026, BlockInput(D(0), additions=(add("M", "1000000", "2026-12-10", eligible=True),)))
        assert (r.additional_current, r.additional_claimed, r.additional_deferred) == (D("100000.00"), D("100000.00"), D("100000.00"))
        assert r.addition_lines[0].additional_deferred == D("100000.00")
        assert r.normal_depreciation == D("75000.00")  # half rate on the half pool
        assert r.closing_wdv == D("1000000") - D("75000.00") - D("100000.00")

    def test_next_years_claim_of_the_brought_forward_amount(self):
        r = compute_block(TaxParams(2027, D(15)), BlockInput(D("900000"), additional_brought_forward=D("100000")))
        assert r.additional_claimed == D("100000") and r.additional_current == 0 and r.additional_deferred == 0
        assert r.depreciation == D("135000.00") + D("100000")
        assert r.closing_wdv == D("900000") - D("235000.00")

    def test_the_total_is_capped_so_the_block_never_goes_below_nil(self):
        r = compute_block(P2026, BlockInput(D(0), additions=(add("M", "100000", "2026-05-10"),), additional_brought_forward=D("500000")))
        assert r.normal_depreciation == D("15000.00") and r.additional_claimed == D("85000.00")
        assert r.closing_wdv == 0 and "ADDITIONAL_DEPRECIATION_CAPPED" in r.warnings

    def test_only_assets_acquired_and_used_in_the_year_earn_it(self):
        improvement = add("I", "100000", "2026-06-01", kind="improve", eligible=True)
        earlier = Addition(2, "E", "acquire", D("100000"), day("2026-06-01"), day("2025-12-01"), True)
        r = compute_block(P2026, BlockInput(D("1000"), additions=(improvement, earlier)))
        assert r.additional_claimed == 0
        assert {"ADDITIONAL_DEPRECIATION_NOT_EARNED:I", "ADDITIONAL_DEPRECIATION_NOT_EARNED:E"} <= set(r.warnings)

    def test_ineligible_assets_earn_nothing(self):
        r = compute_block(P2026, BlockInput(D(0), additions=(add("M", "1000000", "2026-05-10", eligible=False),)))
        assert r.additional_claimed == 0 and r.depreciation == D("150000.00")

    def test_a_missing_short_use_split_in_the_rule_data_is_an_error_not_a_guess(self):
        no_split = TaxParams(2025, D(15))  # e.g. an edition whose rule data does not record the 10% + 10% split
        with pytest.raises(TaxEngineError, match="does not record how that is split"):
            compute_block(no_split, BlockInput(D(0), additions=(add("M", "1000", "2025-12-10", eligible=True),)))
        ok = compute_block(no_split, BlockInput(D(0), additions=(add("M", "1000", "2025-05-10", eligible=True),)))
        assert ok.additional_claimed == D("200.00")  # the 20% case needs no split

    def test_total_depreciation_splits_into_normal_and_additional(self):
        r = compute_block(P2026, BlockInput(D("500000"), additions=(add("M", "1000000", "2026-05-10", eligible=True),)))
        assert r.depreciation == r.normal_depreciation + r.additional_claimed


# ================================================================================================ other rules ======
class TestCapsRoundingAndInputs:
    def test_the_concessional_regime_cap_limits_normal_depreciation(self):
        r = compute_block(TaxParams(2026, D(45), max_rate_pct=D(40)), BlockInput(D("1000000")))
        assert r.normal_depreciation == D("400000.00") and "NORMAL_DEPRECIATION_CAPPED_AT_MAX_RATE" in r.warnings

    def test_the_cap_does_not_bite_when_the_rate_is_below_it(self):
        r = compute_block(TaxParams(2026, D(15), max_rate_pct=D(40)), BlockInput(D("1000000")))
        assert r.normal_depreciation == D("150000.00") and not r.warnings

    def test_rounding_is_half_up_to_the_paisa(self):
        assert compute_block(P2026, BlockInput(D("33.33"))).normal_depreciation == D("5.00")  # 4.9995 -> 5.00

    def test_an_empty_block_is_all_zeros(self):
        r = compute_block(P2026, BlockInput(D(0)))
        assert (r.depreciation, r.closing_wdv, r.additions_full, r.additions_half) == (0, 0, 0, 0)

    @pytest.mark.parametrize("bad", [
        BlockInput(D(-1)), BlockInput(D(0), additional_brought_forward=D(-1)),
        BlockInput(D(0), deductions=(sale("S", "-5"),)),
    ])
    def test_negative_inputs_are_refused(self, bad):
        with pytest.raises(TaxEngineError):
            compute_block(P2026, bad)

    def test_a_rate_outside_zero_to_hundred_is_refused(self):
        with pytest.raises(TaxEngineError):
            compute_block(TaxParams(2026, D(150)), BlockInput(D(1)))

    def test_the_tax_year_is_always_april_to_march(self):
        assert eng.tax_year_bounds(2026) == (day("2026-04-01"), day("2027-03-31")) and eng.tax_year_label(2026) == "2026-27"


# ================================================================================================ invariants =======
GRID = list(product(["0", "250000", "4000000"], [(), ("1000000:2026-05-10",), ("600000:2026-12-10",),
                                                  ("1000000:2026-05-10", "600000:2026-12-10")],
                    [(), ("300000",), ("5000000",), ("100000", "200000")], [False, True]))


class TestInvariants:
    @pytest.mark.parametrize("opening, adds, sales, eligible", GRID)
    def test_the_block_always_balances_and_never_goes_negative(self, opening, adds, sales, eligible):
        additions = tuple(add(f"A{i}", c, d, asset_id=i, eligible=eligible)
                          for i, (c, d) in enumerate(a.split(":") for a in adds))
        deductions = tuple(sale(f"S{i}", c, asset_id=50 + i) for i, c in enumerate(sales))
        r = compute_block(P2026, BlockInput(D(opening), additions=additions, deductions=deductions, additional_brought_forward=D(1000)))
        assert r.opening_wdv + r.additions_full + r.additions_half - r.deductions - r.depreciation == r.closing_wdv
        assert r.closing_wdv >= 0 and r.full_rate_pool >= 0 and r.half_rate_pool >= 0 and r.excess_consideration >= 0
        assert r.deductions + r.excess_consideration == r.consideration_total
        assert r.depreciation == r.normal_depreciation + r.additional_claimed
        for value in (r.depreciation, r.closing_wdv, r.normal_depreciation):
            assert isinstance(value, D) and value == value.quantize(D("0.01"))

    def test_the_engine_imports_nothing_from_the_database_or_the_web(self):
        imported = set()
        for node in ast.walk(ast.parse(Path(eng.__file__).read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                imported |= {a.name.split(".")[0] for a in node.names}
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module if node.module.startswith("app.") else node.module.split(".")[0])
        assert imported <= {"__future__", "datetime", "dataclasses", "decimal", "typing", "app.money"}, imported
