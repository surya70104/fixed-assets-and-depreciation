"""Stage 4: the pure books depreciation engine. No database is used in this file."""
from __future__ import annotations

import ast
import datetime as dt
from decimal import Decimal as D
from pathlib import Path

import pytest

from app.engines import book_depreciation as eng
from app.engines.book_depreciation import (
    AssetBookInput, BasisSpec, Capitalisation, Disposal, EngineError, OpeningSpec, compute_book_schedule,
)
from app.money import round_money

APR1 = dt.date(2026, 4, 1)
SLM = "straight_line"
WDV = "written_down"


def day(s: str) -> dt.date:
    return dt.date.fromisoformat(s)


def new_asset(cost="1000000", in_service="2026-04-01", acquired="2026-04-01", **kw) -> AssetBookInput:
    return AssetBookInput(acquisition=Capitalisation(day(acquired), D(cost)), in_service_on=day(in_service) if in_service else None, **kw)


def run(spec: BasisSpec, asset: AssetBookInput, to=2026):
    return compute_book_schedule(spec, asset, to_fy_year=to)


def last(spec, asset, to=2026):
    return run(spec, asset, to)[-1]


# ================================================================================================== SLM ===========
class TestStraightLine:
    def test_full_year_is_one_twelfth_of_the_annual_amount_times_one(self):
        line = last(BasisSpec(SLM, D(15), D(50000)), new_asset())
        assert line.charge == D("63333.33")  # (1,000,000 - 50,000) / 15
        assert line.opening_wdv == 0 and line.additions == D(1000000) and line.closing_wdv == D("936666.67")

    def test_part_year_uses_exact_active_days(self):
        """Put to use 10 May 2026: 22+30+31+31+30+31+30+31+31+28+31 = 326 days of 365."""
        line = last(BasisSpec(SLM, D(15), D(50000)), new_asset(in_service="2026-05-10"))
        expected = round_money(D(950000) / D(15) * D(326) / D(365))
        assert line.charge == expected == D("56566.21")

    def test_the_first_and_last_day_both_count(self):
        one_day = last(BasisSpec(SLM, D(10), D(0)), new_asset(cost="365000", in_service="2027-03-31"))
        assert one_day.charge == D("100.00")  # 365,000 / 10 x 1/365: the 31 March itself is an active day

    def test_a_leap_year_is_pro_rated_over_366_days(self):
        """FY 2027-28 contains 29 Feb 2028. In use from 1 Jan 2028 = 31 + 29 + 31 = 91 days of 366."""
        spec = BasisSpec(SLM, D(10), D(0))
        asset = new_asset(cost="732000", acquired="2028-01-01", in_service="2028-01-01")
        line = last(spec, asset, 2027)
        assert line.days_in_year == 366
        assert line.charge == round_money(D(73200) * D(91) / D(366))

    def test_next_full_year_is_the_full_annual_amount_in_a_leap_year_too(self):
        spec = BasisSpec(SLM, D(15), D(50000))
        lines = run(spec, new_asset(), 2027)  # 2027-28 is a 366-day year
        assert lines[1].days_in_year == 366 and lines[1].charge == D("63333.33")

    def test_nothing_is_charged_before_the_asset_is_in_use_but_cost_is_capitalised(self):
        line = last(BasisSpec(SLM, D(10), D(0)), new_asset(in_service=None))
        assert line.charge == 0 and line.additions == D(1000000) and line.closing_wdv == D(1000000)

    def test_a_start_on_override_wins_over_the_in_service_date(self):
        spec = BasisSpec(SLM, D(10), D(0), start_on=day("2026-10-01"))
        line = last(spec, new_asset(in_service="2026-04-01"))
        assert line.charge == round_money(D(100000) * D(182) / D(365))  # 1 Oct 2026 - 31 Mar 2027 inclusive

    def test_the_asset_is_fully_depreciated_to_its_residual_over_its_life_and_then_stops(self):
        spec = BasisSpec(SLM, D(5), D(50000))
        lines = run(spec, new_asset(cost="1000000"), 2035)
        assert lines[4].closing_wdv == D(50000)  # after exactly five full years
        assert all(l.charge == 0 for l in lines[5:])
        assert all(l.closing_wdv == D(50000) for l in lines[4:])

    def test_a_late_start_runs_one_extra_part_year_to_finish(self):
        spec = BasisSpec(SLM, D(5), D(0))
        lines = run(spec, new_asset(cost="500000", in_service="2026-10-01"), 2032)
        assert lines[-1].closing_wdv == 0 and sum(l.charge for l in lines) == D(500000)
        assert lines[0].charge == round_money(D(100000) * D(182) / D(365))


# ================================================================================================== WDV ===========
class TestWrittenDownValue:
    def test_rate_is_one_minus_the_nth_root_of_the_residual_ratio(self):
        line = last(BasisSpec(WDV, D(15), D(50000)), new_asset())
        rate = 1 - 0.05 ** (1 / 15)  # float only for the cross-check
        assert abs(float(line.charge) - 1_000_000 * rate) < 0.01
        assert abs(rate - 0.18104) < 0.00001  # the implied annual rate is about 18.10% of the carrying amount
        assert line.charge == D("181036.27")

    def test_it_charges_the_rate_on_the_carrying_amount_each_year(self):
        spec = BasisSpec(WDV, D(15), D(50000))
        lines = run(spec, new_asset(), 2027)
        rate = 1 - 0.05 ** (1 / 15)
        assert abs(float(lines[1].charge) - float(lines[1].opening_wdv) * rate) < 0.01

    def test_after_its_whole_life_the_carrying_amount_is_close_to_the_residual_and_never_below(self):
        spec = BasisSpec(WDV, D(15), D(50000))
        lines = run(spec, new_asset(), 2040)  # 15 full years
        assert abs(lines[14].closing_wdv - D(50000)) < D(1)
        assert all(l.closing_wdv >= D(50000) for l in lines)

    def test_part_year_is_pro_rated_by_exact_days(self):
        spec = BasisSpec(WDV, D(10), D(100000))
        line = last(spec, new_asset(in_service="2026-10-01"))
        rate = 1 - 0.1 ** (1 / 10)
        assert abs(float(line.charge) - 1_000_000 * rate * 182 / 365) < 0.01

    def test_it_needs_a_positive_residual_below_cost(self):
        with pytest.raises(EngineError, match="residual value above zero"):
            run(BasisSpec(WDV, D(10), D(0)), new_asset())
        with pytest.raises(EngineError, match="below the cost"):
            run(BasisSpec(WDV, D(10), D(1000000)), new_asset())


# ================================================================================================== residual floor =
class TestResidualFloor:
    def test_cut_over_charge_is_limited_to_the_remaining_depreciable_base(self):
        """Cost 1,00,000, residual 5,000, 94,000 already depreciated: only 1,000 is left to charge (annual would be 9,500)."""
        asset = AssetBookInput(opening=OpeningSpec(APR1, D(100000), D(94000)))
        lines = run(BasisSpec(SLM, D(10), D(5000)), asset, 2027)
        assert lines[0].charge == D("1000.00") and lines[0].closing_wdv == D(5000)
        assert lines[1].charge == 0 and lines[1].closing_wdv == D(5000)

    @pytest.mark.parametrize("method", [SLM, WDV])
    @pytest.mark.parametrize("residual", ["0.01", "5000", "50000", "999999"])
    def test_carrying_amount_never_goes_below_residual(self, method, residual):
        if method == WDV and D(residual) >= D(1000000):
            pytest.skip("WDV needs residual below cost")
        spec = BasisSpec(method, D(7), D(residual), shift_multiplier=D("2"))  # even with triple-shift pressure
        for line in run(spec, new_asset(), 2070):
            assert line.closing_wdv >= D(residual) - D("0.00")

    def test_an_asset_already_at_its_residual_is_not_charged(self):
        asset = AssetBookInput(opening=OpeningSpec(APR1, D(400000), D(180000)))
        line = last(BasisSpec(SLM, D(10), D(220000)), asset)
        assert line.charge == 0 and "AT_RESIDUAL_FLOOR" in line.warnings


# ================================================================================================== shift ==========
class TestShiftMultiplier:
    @pytest.mark.parametrize("multiplier, expected", [("1.0", "100000.00"), ("1.5", "150000.00"), ("2.0", "200000.00")])
    def test_single_double_and_triple_shift(self, multiplier, expected):
        spec = BasisSpec(SLM, D(12), D(0), shift_multiplier=D(multiplier))
        assert last(spec, new_asset(cost="1200000")).charge == D(expected)

    def test_the_multiplier_cannot_push_the_charge_past_the_residual(self):
        spec = BasisSpec(SLM, D(1), D(90000), shift_multiplier=D("2.0"))
        assert last(spec, new_asset(cost="100000")).charge == D("10000.00")  # annual 10,000 x 2 = 20,000 but only 10,000 is left

    def test_the_multiplier_applies_to_a_written_down_charge_too(self):
        single = last(BasisSpec(WDV, D(15), D(50000)), new_asset()).charge
        double = last(BasisSpec(WDV, D(15), D(50000), shift_multiplier=D("1.5")), new_asset()).charge
        assert abs(double - single * D("1.5")) < D("0.02")


# ================================================================================================== cut-over =======
class TestCutOver:
    def test_current_year_charge_from_the_opening_balances(self):
        asset = AssetBookInput(opening=OpeningSpec(APR1, D(500000), D(240000)))
        line = last(BasisSpec(SLM, D(15), D(0)), asset)
        assert (line.opening_cost, line.opening_accumulated, line.opening_wdv) == (D(500000), D(240000), D(260000))
        assert line.additions == 0  # the opening balance is brought forward, not an addition
        assert line.charge == D("33333.33") and line.closing_wdv == D("226666.67")

    def test_the_schedule_rolls_forward_year_after_year(self):
        asset = AssetBookInput(opening=OpeningSpec(APR1, D(500000), D(240000)))
        lines = run(BasisSpec(SLM, D(15), D(0)), asset, 2028)
        assert [l.fy_label for l in lines] == ["2026-27", "2027-28", "2028-29"]
        assert lines[1].opening_wdv == lines[0].closing_wdv and lines[2].opening_wdv == lines[1].closing_wdv
        assert lines[1].opening_accumulated == D("273333.33")

    def test_wdv_cut_over_charges_the_rate_on_the_carrying_amount(self):
        asset = AssetBookInput(opening=OpeningSpec(APR1, D(500000), D(240000)))
        line = last(BasisSpec(WDV, D(15), D(25000)), asset)
        rate = 1 - (25000 / 500000) ** (1 / 15)
        assert abs(float(line.charge) - 260000 * rate) < 0.01

    def test_a_year_before_the_cut_over_has_no_figures(self):
        asset = AssetBookInput(opening=OpeningSpec(APR1, D(500000), D(240000)))
        line = last(BasisSpec(SLM, D(15), D(0)), asset, 2025)
        assert line.charge == 0 and line.closing_wdv == 0 and "BEFORE_FIRST_EVENT" in line.warnings

    def test_the_opening_balance_must_be_dated_the_first_day_of_a_financial_year(self):
        asset = AssetBookInput(opening=OpeningSpec(day("2026-07-01"), D(500000), D(240000)))
        with pytest.raises(EngineError, match="first day of a financial year"):
            run(BasisSpec(SLM, D(15), D(0)), asset)

    def test_accumulated_cannot_exceed_cost(self):
        with pytest.raises(EngineError):
            run(BasisSpec(SLM, D(15), D(0)), AssetBookInput(opening=OpeningSpec(APR1, D(100), D(101))))

    def test_opening_and_acquisition_together_are_refused(self):
        asset = AssetBookInput(opening=OpeningSpec(APR1, D(100), D(0)), acquisition=Capitalisation(APR1, D(100)))
        with pytest.raises(EngineError, match="both"):
            run(BasisSpec(SLM, D(5), D(0)), asset)


# ================================================================================================== improvements ===
class TestImprovements:
    def test_slm_improvement_is_spread_over_the_remaining_life(self):
        """Asset: 12,00,000, 12 years, in use 1 Apr 2026. Improvement 60,000 on 1 Oct 2027 (548 days = 1.5003 years in)."""
        asset = new_asset(cost="1200000", improvements=(Capitalisation(day("2027-10-01"), D(60000)),))
        lines = run(BasisSpec(SLM, D(12), D(0)), asset, 2027)
        remaining = D(12) - D(548) / D("365.25")
        improvement_charge = round_money(D(60000) / remaining * D(183) / D(366))  # 1 Oct 2027 - 31 Mar 2028 = 183 days
        assert lines[1].additions == D(60000)
        assert lines[1].charge == D("100000.00") + improvement_charge
        assert lines[1].closing_cost == D(1260000)

    def test_the_improvement_is_a_full_year_charge_in_the_following_year(self):
        asset = new_asset(cost="1200000", improvements=(Capitalisation(day("2027-10-01"), D(60000)),))
        lines = run(BasisSpec(SLM, D(12), D(0)), asset, 2028)
        remaining = D(12) - D(548) / D("365.25")
        assert lines[2].charge == D("100000.00") + round_money(D(60000) / remaining)

    def test_an_improvement_never_takes_the_asset_below_residual(self):
        asset = new_asset(cost="100000", improvements=(Capitalisation(day("2026-06-01"), D(10000)),))
        for line in run(BasisSpec(SLM, D(2), D(20000)), asset, 2040):
            assert line.closing_wdv >= D(20000)

    def test_wdv_improvement_uses_the_assets_own_rate(self):
        asset = new_asset(cost="1000000", improvements=(Capitalisation(day("2026-10-01"), D(200000)),))
        line = last(BasisSpec(WDV, D(10), D(100000)), asset)
        rate = 1 - 0.1 ** (1 / 10)
        expected = 1_000_000 * rate + 200_000 * rate * 182 / 365
        assert abs(float(line.charge) - expected) < 0.02

    def test_an_improvement_after_the_end_of_the_life_is_refused_not_guessed(self):
        asset = new_asset(cost="100000", improvements=(Capitalisation(day("2030-01-01"), D(5000)),))
        with pytest.raises(EngineError, match="after the end of the useful life"):
            run(BasisSpec(SLM, D(3), D(0)), asset, 2030)

    def test_an_improvement_on_a_cut_over_asset_needs_a_start_date(self):
        asset = AssetBookInput(opening=OpeningSpec(APR1, D(100000), D(40000)),
                               improvements=(Capitalisation(day("2026-10-01"), D(5000)),))
        with pytest.raises(EngineError, match="needs a start date"):
            run(BasisSpec(SLM, D(10), D(0)), asset)
        ok = AssetBookInput(opening=OpeningSpec(APR1, D(100000), D(40000)), historic_start_on=day("2022-04-01"),
                            improvements=(Capitalisation(day("2026-10-01"), D(5000)),))
        line = last(BasisSpec(SLM, D(10), D(0)), ok)
        remaining = D(10) - D((day("2026-10-01") - day("2022-04-01")).days) / D("365.25")
        assert line.charge == D("10000.00") + round_money(D(5000) / remaining * D(182) / D(365))

    def test_an_improvement_without_anything_to_improve_is_refused(self):
        with pytest.raises(EngineError):
            run(BasisSpec(SLM, D(10), D(0)), AssetBookInput(improvements=(Capitalisation(APR1, D(1)),)))


# ================================================================================================== disposals ======
class TestDisposals:
    def test_the_spec_example_books_gain_of_80000(self):
        """Acceptance test 2, books side. Carrying amount 2,20,000, sold for 3,00,000: books recognise a gain of 80,000."""
        asset = AssetBookInput(opening=OpeningSpec(APR1, D(400000), D(180000)),
                               disposal=Disposal(day("2026-08-15"), D(300000)))
        line = last(BasisSpec(SLM, D(10), D(220000)), asset)
        assert line.disposals == D(220000)
        assert line.consideration == D(300000) and line.book_gain_loss == D("80000.00")
        assert line.closing_wdv == 0 and line.closing_cost == 0

    def test_depreciation_runs_up_to_and_including_the_disposal_date(self):
        """In use from 1 Apr 2026, sold 30 Sep 2026: 183 days. 1,00,000 a year x 183/365 = 50,136.99."""
        asset = new_asset(cost="1000000", disposal=Disposal(day("2026-09-30"), D(900000)))
        line = last(BasisSpec(SLM, D(10), D(0)), asset)
        assert line.charge == D("50136.99")
        assert line.disposals == D("949863.01")  # carrying amount at disposal, after that charge
        assert line.book_gain_loss == D("-49863.01")  # a loss
        assert line.closing_wdv == 0

    def test_the_roll_forward_balances_in_the_year_of_disposal(self):
        asset = new_asset(cost="1000000", disposal=Disposal(day("2026-09-30"), D(900000)))
        line = last(BasisSpec(SLM, D(10), D(0)), asset)
        assert line.opening_wdv + line.additions - line.charge - line.disposals == line.closing_wdv
        assert line.disposal_cost == D(1000000) and line.disposal_accumulated == D("50136.99")

    def test_later_years_are_empty_after_a_disposal(self):
        asset = new_asset(disposal=Disposal(day("2026-09-30"), D(900000)))
        lines = run(BasisSpec(SLM, D(10), D(0)), asset, 2028)
        assert [l.closing_wdv for l in lines[1:]] == [0, 0] and "DISPOSED_EARLIER" in lines[2].warnings

    def test_a_disposal_with_no_consideration_gives_no_gain_figure(self):
        asset = new_asset(disposal=Disposal(day("2026-09-30"), None))
        line = last(BasisSpec(SLM, D(10), D(0)), asset)
        assert line.book_gain_loss is None and "DISPOSAL_WITHOUT_CONSIDERATION" in line.warnings and line.disposals > 0

    def test_a_disposal_before_the_asset_was_in_use_charges_nothing(self):
        asset = new_asset(in_service="2026-12-01", disposal=Disposal(day("2026-09-30"), D(1000000)))
        line = last(BasisSpec(SLM, D(10), D(0)), asset)
        assert line.charge == 0 and line.disposals == D(1000000) and line.book_gain_loss == 0

    def test_whole_asset_incl_improvement_is_derecognised(self):
        asset = new_asset(cost="1000000", improvements=(Capitalisation(day("2026-07-01"), D(100000)),),
                          disposal=Disposal(day("2026-12-31"), D(1000000)))
        line = last(BasisSpec(SLM, D(10), D(0)), asset)
        assert line.disposal_cost == D(1100000) and line.closing_cost == 0

    def test_an_improvement_after_the_disposal_is_refused(self):
        asset = new_asset(improvements=(Capitalisation(day("2026-12-01"), D(1)),), disposal=Disposal(day("2026-09-30"), D(1)))
        with pytest.raises(EngineError):
            run(BasisSpec(SLM, D(10), D(0)), asset)

    def test_the_helper_computes_a_gain_or_loss(self):
        assert eng.book_gain_loss(D(300000), D(220000)) == D("80000.00")
        assert eng.book_gain_loss(D(100), D(250)) == D("-150.00")


# ================================================================================================== invariants =====
SCENARIOS = {
    "slm_new": (BasisSpec(SLM, D(15), D(50000)), new_asset(in_service="2026-05-10")),
    "wdv_new": (BasisSpec(WDV, D(8), D(75000)), new_asset(in_service="2026-08-17")),
    "slm_cutover": (BasisSpec(SLM, D(12), D(10000)), AssetBookInput(opening=OpeningSpec(APR1, D(300000), D(100000)))),
    "wdv_cutover": (BasisSpec(WDV, D(10), D(20000)), AssetBookInput(opening=OpeningSpec(APR1, D(300000), D(100000)))),
    "slm_improved": (BasisSpec(SLM, D(10), D(0)), new_asset(improvements=(Capitalisation(day("2027-06-15"), D(250000)),))),
    "slm_disposed": (BasisSpec(SLM, D(10), D(0)), new_asset(disposal=Disposal(day("2029-02-10"), D(700000)))),
    "shifted": (BasisSpec(SLM, D(10), D(50000), shift_multiplier=D("1.5")), new_asset()),
}


class TestInvariants:
    @pytest.mark.parametrize("name", sorted(SCENARIOS))
    def test_every_line_balances_and_chains(self, name):
        spec, asset = SCENARIOS[name]
        lines = run(spec, asset, 2045)
        for i, l in enumerate(lines):
            assert l.opening_wdv + l.additions - l.charge - l.disposals == l.closing_wdv, (name, l.fy_label)
            assert l.opening_cost + l.additions - l.disposal_cost == l.closing_cost, (name, l.fy_label)
            assert l.opening_accumulated + l.charge - l.disposal_accumulated == l.closing_accumulated, (name, l.fy_label)
            assert l.closing_wdv == l.closing_cost - l.closing_accumulated >= 0 and l.charge >= 0
            if i:
                assert l.opening_wdv == lines[i - 1].closing_wdv and l.opening_cost == lines[i - 1].closing_cost

    @pytest.mark.parametrize("name", sorted(SCENARIOS))
    def test_every_amount_is_an_exact_decimal_in_whole_paise(self, name):
        spec, asset = SCENARIOS[name]
        for l in run(spec, asset, 2030):
            for value in (l.opening_wdv, l.additions, l.charge, l.disposals, l.closing_wdv, l.closing_cost, l.closing_accumulated):
                assert isinstance(value, D) and value == value.quantize(D("0.01")), (name, l.fy_label, value)

    def test_the_total_charged_over_the_life_equals_the_depreciable_amount(self):
        spec, asset = SCENARIOS["slm_new"]
        lines = run(spec, asset, 2060)
        assert sum(l.charge for l in lines) == D(950000)


# ================================================================================================== inputs and purity
class TestInputsAndPurity:
    def test_a_useful_life_is_required(self):
        with pytest.raises(EngineError, match="useful life"):
            run(BasisSpec(SLM, None, D(0)), new_asset())
        with pytest.raises(EngineError):
            run(BasisSpec(SLM, D(0), D(0)), new_asset())

    def test_nothing_capitalised_gives_a_zero_line(self):
        line = last(BasisSpec(SLM, D(5), D(0)), AssetBookInput())
        assert line.closing_wdv == 0 and "NOTHING_CAPITALISED" in line.warnings

    def test_caller_warnings_are_carried_on_every_line(self):
        asset = new_asset(warnings=("EVENT_NOT_MODELLED:revalue",))
        assert all("EVENT_NOT_MODELLED:revalue" in l.warnings for l in run(BasisSpec(SLM, D(5), D(0)), asset, 2028))

    def test_calendar_year_companies_are_supported(self):
        assert eng.fy_bounds(2026, 1) == (day("2026-01-01"), day("2026-12-31"))
        assert eng.fy_year_of(day("2026-03-31"), 4) == 2025 and eng.fy_year_of(day("2026-04-01"), 4) == 2026
        assert eng.fy_label(2026) == "2026-27"

    def test_the_engine_imports_nothing_from_the_database_or_the_web(self):
        source = Path(eng.__file__).read_text(encoding="utf-8")
        imported = set()
        for node in ast.walk(ast.parse(source)):
            if isinstance(node, ast.Import):
                imported |= {a.name.split(".")[0] for a in node.names}
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module if node.module.startswith("app.") else node.module.split(".")[0])
        assert imported <= {"__future__", "datetime", "dataclasses", "decimal", "typing", "app.money", "app.limits"}, imported
        # app.limits is allowed only because it is plain values itself
        import app.limits

        plain = {n.module if isinstance(n, ast.ImportFrom) else a.name for n in ast.walk(ast.parse(
            Path(app.limits.__file__).read_text(encoding="utf-8"))) if isinstance(n, (ast.Import, ast.ImportFrom)) for a in n.names}
        assert plain <= {"__future__", "datetime", "decimal"}, plain
