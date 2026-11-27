"""Stage 6: the pure reconciliation engine. No database is used in this file."""
from __future__ import annotations

import ast
import dataclasses
import datetime as dt
from decimal import Decimal as D
from pathlib import Path

import pytest

from app.engines import reconciliation as eng
from app.engines.reconciliation import (
    AssetFact, ClassFigures, EntityLedgers, ReconConfig, reconcile,
)

FY = ReconConfig(entity_id=1, fy_start=dt.date(2026, 4, 1), fy_end=dt.date(2027, 3, 31))


def cfg(threshold=None):
    return dataclasses.replace(FY, capitalisation_threshold=None if threshold is None else D(threshold))


def cls(code="PM", cid=10, **over) -> ClassFigures:
    base = dict(class_id=cid, class_code=code, class_name=code, gross_block=D("1000000"), accumulated_depreciation=D("400000"),
                net_block=D("600000"), charge=D("100000"), additions=D("0"), disposal_cost=D("0"), disposal_consideration=D("0"),
                disposal_count=0)
    base.update(over)
    return ClassFigures(**base)


def matched(c: ClassFigures, **over) -> ClassFigures:
    """The same class with a ledger that agrees with the register exactly."""
    base = dict(ledger_gross=c.gross_block, ledger_accumulated=c.accumulated_depreciation, ledger_expense=c.charge)
    base.update(over)
    return dataclasses.replace(c, **base)


def asset(code="A1", aid=1, class_id=10, **over) -> AssetFact:
    base = dict(asset_id=aid, code=code, class_id=class_id, class_code="PM", additions=D(0), put_to_use_on=None,
                closing_cost=D("100000"), closing_wdv=D("60000"), residual=D(0), disposed_in_year=False, consideration=None, active=True)
    base.update(over)
    return AssetFact(**base)


def run(classes, assets=(), entity=EntityLedgers(), config=FY):
    return reconcile(list(classes), entity, list(assets), config)


def lines(result, check=None, item=None, status=None):
    return [l for l in result.lines if (check is None or l.check_code == check) and (item is None or l.line_item == item)
            and (status is None or l.status == status)]


def types(result):
    return sorted(f.finding_type for f in result.findings)


# ============================================================================== acceptance test 7 =================
class TestRegisterVersusLedger:
    def test_everything_agreeing_gives_matched_lines_and_no_findings(self):
        r = run([matched(cls())])
        assert {l.status for l in lines(r, eng.CHECK_REGISTER)} == {"matched"} and len(lines(r, eng.CHECK_REGISTER)) == 3
        assert r.findings == ()

    def test_gross_block_difference_is_named_and_becomes_a_finding(self):
        r = run([matched(cls(), ledger_gross=D("900000"))])
        line = lines(r, item="gross_block")[0]
        assert (line.register_amount, line.ledger_amount, line.difference, line.status) == (D("1000000.00"), D("900000.00"), D("100000.00"), "difference")
        assert "Register gross block exceeds the ledger by" in line.message and "no ledger support" in line.message
        gross = next(f for f in r.findings if f.details["line_item"] == "gross_block")
        assert (gross.finding_type, gross.severity, gross.subject_table, gross.subject_id) == ("REGISTER_LEDGER_DIFFERENCE", "defect", "asset_class", 10)
        assert gross.details["difference"] == "100000.00"

    def test_a_ledger_higher_than_the_register_names_the_classic_cause(self):
        r = run([matched(cls(), ledger_gross=D("1250000"))])
        line = lines(r, item="gross_block")[0]
        assert line.difference == D("-250000.00") and "never reached the register" in line.message

    def test_net_block_is_compared_too_and_follows_from_gross_and_accumulated(self):
        r = run([matched(cls(), ledger_gross=D("900000"), ledger_accumulated=D("400000"))])
        net = lines(r, item="net_block")[0]
        assert (net.register_amount, net.ledger_amount, net.difference) == (D("600000.00"), D("500000.00"), D("100000.00"))
        assert sorted(f.details["line_item"] for f in r.findings) == ["gross_block", "net_block"]

    def test_accumulated_depreciation_difference(self):
        r = run([matched(cls(), ledger_accumulated=D("380000"))])
        acc = lines(r, item="accumulated_depreciation")[0]
        assert acc.difference == D("20000.00") and "accumulated depreciation exceeds the ledger" in acc.message

    def test_even_one_paisa_is_a_finding_never_a_rounding(self):
        r = run([matched(cls(gross_block=D("1000.00"), net_block=D("600.00"), accumulated_depreciation=D("400.00")), ledger_gross=D("1000.01"))])
        assert lines(r, item="gross_block")[0].difference == D("-0.01") and r.findings

    def test_a_class_with_no_ledger_mapped_cannot_be_reconciled(self):
        r = run([cls()])
        assert {l.status for l in lines(r, eng.CHECK_REGISTER)} == {"unmapped"}
        assert "LEDGER_NOT_MAPPED" in types(r) and all(f.severity == "defect" for f in r.findings if f.finding_type == "LEDGER_NOT_MAPPED")

    def test_an_empty_class_with_nothing_mapped_is_silent(self):
        empty = cls(gross_block=D(0), accumulated_depreciation=D(0), net_block=D(0), charge=D(0))
        assert run([empty]).findings == () and lines(run([empty]), eng.CHECK_REGISTER) == []

    def test_a_ledger_with_no_register_entries_is_a_difference(self):
        empty = cls(gross_block=D(0), accumulated_depreciation=D(0), net_block=D(0), charge=D(0))
        r = run([dataclasses.replace(empty, ledger_gross=D("750000"), ledger_accumulated=D("0"), ledger_expense=D(0))])
        gross = lines(r, item="gross_block")[0]
        assert gross.difference == D("-750000.00") and "never reached the register" in gross.message

    def test_each_class_is_reconciled_on_its_own(self):
        r = run([matched(cls("PM", 10)), matched(cls("IT", 11), ledger_gross=D("1"))])
        bad = {f.subject_id for f in r.findings}
        assert bad == {11}

    def test_finding_keys_are_stable_and_unique(self):
        r = run([matched(cls(), ledger_gross=D("1"), ledger_accumulated=D("1"), ledger_expense=D("1"))])
        keys = [f.key for f in r.findings]
        assert len(keys) == len(set(keys)) and run([matched(cls(), ledger_gross=D("1"), ledger_accumulated=D("1"), ledger_expense=D("1"))]).findings == r.findings


# ============================================================================== acceptance test 6 =================
class TestDepreciationRecomputation:
    def test_a_matching_ledger_charge_is_matched(self):
        r = run([matched(cls())])
        assert [l.status for l in lines(r, eng.CHECK_DEPRECIATION)] == ["matched"]

    def test_an_unexplained_difference_is_a_finding(self):
        r = run([matched(cls(), ledger_expense=D("95000"))])
        line = lines(r, eng.CHECK_DEPRECIATION)[0]
        assert (line.register_amount, line.ledger_amount, line.difference) == (D("100000.00"), D("95000.00"), D("5000.00"))
        assert "Recomputed depreciation exceeds the ledger charge by" in line.message
        f = next(x for x in r.findings if x.finding_type == "DEPRECIATION_DIFFERENCE")
        assert f.details["recomputed_charge"] == "100000.00" and f.details["difference"] == "5000.00"

    def test_a_ledger_charge_higher_than_the_recomputation(self):
        r = run([matched(cls(), ledger_expense=D("120000"))])
        assert lines(r, eng.CHECK_DEPRECIATION)[0].difference == D("-20000.00")
        assert "ledger charge exceeds the recomputed" in lines(r, eng.CHECK_DEPRECIATION)[0].message

    def test_entity_level_ledgers_cover_classes_without_their_own(self):
        a, b = matched(cls("PM", 10), ledger_expense=None), matched(cls("IT", 11, charge=D("40000")), ledger_expense=None)
        r = run([a, b], entity=EntityLedgers(expense=D("140000")))
        line = lines(r, eng.CHECK_DEPRECIATION)[0]
        assert line.class_id is None and line.status == "matched" and line.register_amount == D("140000.00")

    def test_class_level_and_entity_level_are_never_double_counted(self):
        own = matched(cls("PM", 10))  # has its own expense ledger (matched)
        rest = matched(cls("IT", 11, charge=D("40000")), ledger_expense=None)
        r = run([own, rest], entity=EntityLedgers(expense=D("40000")))
        assert [l.status for l in lines(r, eng.CHECK_DEPRECIATION)] == ["matched", "matched"] and r.findings == ()

    def test_a_charge_with_no_expense_ledger_at_all_is_unmapped(self):
        r = run([matched(cls(), ledger_expense=None)])
        line = lines(r, eng.CHECK_DEPRECIATION)[0]
        assert line.status == "unmapped" and "LEDGER_NOT_MAPPED" in types(r)

    def test_an_expense_ledger_with_nothing_in_the_register_is_a_difference(self):
        empty = matched(cls(charge=D(0)), ledger_expense=None)
        r = run([empty], entity=EntityLedgers(expense=D("5000")))
        assert lines(r, eng.CHECK_DEPRECIATION)[0].difference == D("-5000.00")


# ============================================================================== additions =========================
class TestAdditions:
    def test_register_additions_are_compared_with_ledger_capex(self):
        r = run([matched(cls(additions=D("300000")), ledger_additions=D("300000"))])
        assert [l.status for l in lines(r, eng.CHECK_ADDITIONS)] == ["matched"]

    def test_a_difference_names_both_directions(self):
        higher = run([matched(cls(additions=D("300000")), ledger_additions=D("200000"))])
        assert "written off" in lines(higher, eng.CHECK_ADDITIONS)[0].message
        lower = run([matched(cls(additions=D("100000")), ledger_additions=D("200000"))])
        assert "revenue expenditure capitalised" in lines(lower, eng.CHECK_ADDITIONS)[0].message
        assert "ADDITIONS_DIFFERENCE" in types(higher) and "ADDITIONS_DIFFERENCE" in types(lower)

    def test_without_the_ledger_movement_additions_are_not_checked_and_say_so(self):
        r = run([matched(cls(additions=D("300000")), ledger_additions=None)])
        assert [l.status for l in lines(r, eng.CHECK_ADDITIONS)] == ["not_checked"] and "ADDITIONS_DIFFERENCE" not in types(r)

    def test_an_addition_below_the_threshold_is_flagged(self):
        r = run([matched(cls())], [asset("SMALL", 1, additions=D("8000")), asset("BIG", 2, additions=D("50000"))], config=cfg("10000"))
        flagged = lines(r, eng.CHECK_THRESHOLD, status="flagged")
        assert [l.subject_label for l in flagged] == ["SMALL - addition"]
        f = next(x for x in r.findings if x.finding_type == "ADDITION_BELOW_CAPITALISATION_THRESHOLD")
        assert (f.severity, f.subject_table, f.subject_id) == ("warning", "asset", 1) and "revenue expenditure" in f.message

    def test_an_addition_equal_to_the_threshold_is_not_below_it(self):
        r = run([matched(cls())], [asset("EQ", 1, additions=D("10000"))], config=cfg("10000"))
        assert lines(r, eng.CHECK_THRESHOLD, status="flagged") == []

    def test_assets_with_no_addition_this_year_are_ignored(self):
        r = run([matched(cls())], [asset("OLD", 1, additions=D(0))], config=cfg("10000"))
        assert lines(r, eng.CHECK_THRESHOLD, status="flagged") == []

    def test_without_a_threshold_the_test_says_it_was_not_run(self):
        r = run([matched(cls())], [asset("SMALL", 1, additions=D("8"))])
        assert [l.status for l in lines(r, eng.CHECK_THRESHOLD)] == ["not_checked"]


# ============================================================================== disposals =========================
class TestDisposals:
    def test_a_disposal_with_no_consideration_is_flagged(self):
        r = run([matched(cls())], [asset("GONE", 1, disposed_in_year=True, consideration=None, active=False, closing_cost=D(0))])
        f = next(x for x in r.findings if x.finding_type == "DISPOSAL_ZERO_CONSIDERATION")
        assert "no consideration recorded" in f.message and f.subject_id == 1

    def test_a_disposal_with_zero_consideration_is_flagged_for_review(self):
        r = run([matched(cls())], [asset("SCRAP", 1, disposed_in_year=True, consideration=D(0), active=False, closing_cost=D(0))])
        assert "zero consideration recorded" in next(x for x in r.findings if x.finding_type == "DISPOSAL_ZERO_CONSIDERATION").message

    def test_a_disposal_with_consideration_is_not_flagged(self):
        r = run([matched(cls())], [asset("SOLD", 1, disposed_in_year=True, consideration=D("5000"), active=False, closing_cost=D(0))])
        assert "DISPOSAL_ZERO_CONSIDERATION" not in types(r)

    def test_proceeds_in_the_ledger_must_match_the_register(self):
        c = matched(cls(disposal_consideration=D("300000"), disposal_count=1, disposal_cost=D("400000")), ledger_proceeds=D("300000"))
        assert [l.status for l in lines(run([c]), item="disposal_proceeds")] == ["matched"]
        bad = matched(cls(disposal_consideration=D("300000"), disposal_count=1, disposal_cost=D("400000")), ledger_proceeds=D("250000"))
        assert "DISPOSAL_PROCEEDS_DIFFERENCE" in types(run([bad]))

    def test_proceeds_in_the_ledger_with_no_register_disposal_is_a_finding(self):
        r = run([matched(cls(), ledger_proceeds=D("80000"))])
        f = next(x for x in r.findings if x.finding_type == "LEDGER_DISPOSAL_WITHOUT_REGISTER")
        assert f.severity == "defect" and "records no disposal" in f.message

    def test_a_credit_to_the_gross_block_with_no_register_disposal_is_a_finding(self):
        r = run([matched(cls(), ledger_additions=D(0), ledger_disposal_cost=D("50000"))])
        assert "LEDGER_DISPOSAL_WITHOUT_REGISTER" in types(r)

    def test_cost_of_disposals_is_compared_with_the_ledger_credits(self):
        c = matched(cls(disposal_cost=D("400000"), disposal_count=1, disposal_consideration=D("1")), ledger_additions=D(0),
                    ledger_disposal_cost=D("350000"))
        assert "DISPOSAL_COST_DIFFERENCE" in types(run([c]))

    def test_entity_level_proceeds_are_compared_with_the_classes_without_their_own(self):
        c = matched(cls(disposal_consideration=D("90000"), disposal_count=1, disposal_cost=D("100000")))
        assert lines(run([c], entity=EntityLedgers(proceeds=D("90000"))), item="disposal_proceeds")[0].status == "matched"
        assert "DISPOSAL_PROCEEDS_DIFFERENCE" in types(run([c], entity=EntityLedgers(proceeds=D("80000"))))


# ============================================================================== CWIP ==============================
class TestCwip:
    def _setup(self, gross_ledger="700000", cwip="300000", put="2026-11-15", cost="300000", **over):
        c = matched(cls(gross_block=D("1000000"), net_block=D("600000")), ledger_gross=D(gross_ledger), ledger_cwip=D(cwip), **over)
        a = asset("LATHE2", 7, put_to_use_on=dt.date.fromisoformat(put), closing_cost=D(cost))
        return run([c], [a])

    def test_an_asset_put_to_use_whose_cost_is_missing_from_the_gross_block_and_sits_in_cwip_is_flagged(self):
        r = self._setup()
        f = next(x for x in r.findings if x.finding_type == "CWIP_NOT_TRANSFERRED")
        assert (f.severity, f.subject_table, f.subject_id) == ("warning", "asset", 7) and "overstates CWIP" in f.message

    def test_it_is_not_flagged_when_the_gross_block_ledger_already_has_the_cost(self):
        assert "CWIP_NOT_TRANSFERRED" not in types(self._setup(gross_ledger="1000000"))

    def test_it_is_not_flagged_when_cwip_does_not_hold_that_much(self):
        assert "CWIP_NOT_TRANSFERRED" not in types(self._setup(cwip="100000"))

    def test_an_asset_put_to_use_in_another_year_is_not_flagged(self):
        assert "CWIP_NOT_TRANSFERRED" not in types(self._setup(put="2025-11-15"))

    def test_one_shortfall_only_flags_as_many_assets_as_it_can_cover(self):
        c = matched(cls(gross_block=D("1000000"), net_block=D("600000")), ledger_gross=D("700000"), ledger_cwip=D("900000"))
        a = [asset("AAA", 1, put_to_use_on=dt.date(2026, 5, 1), closing_cost=D("300000")),
             asset("BBB", 2, put_to_use_on=dt.date(2026, 6, 1), closing_cost=D("300000"))]
        r = run([c], a)
        assert [f.subject_id for f in r.findings if f.finding_type == "CWIP_NOT_TRANSFERRED"] == [1]

    def test_the_assets_whose_costs_add_up_exactly_to_the_shortfall_are_the_ones_flagged(self):
        """The live walk-through caught this: a small asset must not use up the shortfall that belongs to a big one."""
        c = matched(cls(gross_block=D("1000000"), net_block=D("600000")), ledger_gross=D("700000"), ledger_cwip=D("500000"))
        a = [asset("PM-002", 2, put_to_use_on=dt.date(2026, 6, 5), closing_cost=D("8000")),
             asset("PM-003", 3, put_to_use_on=dt.date(2026, 11, 15), closing_cost=D("300000"))]
        r = run([c], a)
        flagged = [f for f in r.findings if f.finding_type == "CWIP_NOT_TRANSFERRED"]
        assert [f.subject_id for f in flagged] == [3] and flagged[0].details["match"] == "exact"
        assert "exactly accounts for" in flagged[0].message

    def test_a_pair_of_assets_can_together_be_the_exact_match(self):
        c = matched(cls(gross_block=D("1000000"), net_block=D("600000")), ledger_gross=D("700000"), ledger_cwip=D("900000"))
        a = [asset("A", 1, put_to_use_on=dt.date(2026, 5, 1), closing_cost=D("200000")),
             asset("B", 2, put_to_use_on=dt.date(2026, 6, 1), closing_cost=D("100000")),
             asset("C", 3, put_to_use_on=dt.date(2026, 7, 1), closing_cost=D("250000"))]
        flagged = [f.subject_id for f in run([c], a).findings if f.finding_type == "CWIP_NOT_TRANSFERRED"]
        assert flagged == [1, 2]  # 2,00,000 + 1,00,000 = the 3,00,000 shortfall; the 2,50,000 asset is not flagged

    def test_without_an_exact_match_the_largest_assets_that_fit_are_flagged_as_possible(self):
        c = matched(cls(gross_block=D("1000000"), net_block=D("600000")), ledger_gross=D("725000"), ledger_cwip=D("900000"))
        a = [asset("BIG", 1, put_to_use_on=dt.date(2026, 5, 1), closing_cost=D("400000")),  # larger than the shortfall: cannot be it
             asset("MID", 2, put_to_use_on=dt.date(2026, 6, 1), closing_cost=D("200000")),
             asset("SMALL", 3, put_to_use_on=dt.date(2026, 7, 1), closing_cost=D("50000"))]
        flagged = [f for f in run([c], a).findings if f.finding_type == "CWIP_NOT_TRANSFERRED"]
        assert sorted(f.subject_id for f in flagged) == [2, 3] and {f.details["match"] for f in flagged} == {"possible"}
        assert "not an exact match" in flagged[0].message

    def test_an_entity_level_cwip_ledger_is_used_when_no_class_one_exists(self):
        c = matched(cls(gross_block=D("1000000"), net_block=D("600000")), ledger_gross=D("700000"))
        a = asset("LATHE2", 7, put_to_use_on=dt.date(2026, 11, 15), closing_cost=D("300000"))
        r = run([c], [a], entity=EntityLedgers(cwip=D("500000")))
        assert "CWIP_NOT_TRANSFERRED" in types(r)

    def test_without_a_cwip_account_the_check_says_it_was_not_run(self):
        r = run([matched(cls())])
        assert [l.status for l in lines(r, eng.CHECK_CWIP)] == ["not_checked"]


# ============================================================================== fully depreciated =================
class TestFullyDepreciatedInUse:
    def test_an_active_asset_at_its_residual_is_flagged(self):
        r = run([matched(cls())], [asset("OLDM", 4, closing_cost=D("90000"), closing_wdv=D("0"), residual=D("0"))])
        f = next(x for x in r.findings if x.finding_type == "FULLY_DEPRECIATED_IN_USE")
        assert (f.severity, f.subject_id) == ("warning", 4) and "review its useful life" in f.message

    def test_an_asset_at_a_non_zero_residual_is_flagged_too(self):
        r = run([matched(cls())], [asset("OLDM", 4, closing_cost=D("90000"), closing_wdv=D("4500"), residual=D("4500"))])
        assert "FULLY_DEPRECIATED_IN_USE" in types(r)

    def test_an_asset_with_value_left_is_not_flagged(self):
        assert "FULLY_DEPRECIATED_IN_USE" not in types(run([matched(cls())], [asset("OK", 4, closing_wdv=D("60000"), residual=D("5000"))]))

    def test_a_disposed_asset_is_not_flagged(self):
        r = run([matched(cls())], [asset("GONE", 4, closing_cost=D(0), closing_wdv=D(0), active=False)])
        assert "FULLY_DEPRECIATED_IN_USE" not in types(r)


# ============================================================================== shape and purity =================
class TestShapeAndPurity:
    def test_every_line_with_a_finding_key_has_a_matching_finding(self):
        r = run([matched(cls(additions=D("5")), ledger_gross=D("1"), ledger_expense=D("1"), ledger_additions=D("0"))],
                [asset("X", 1, additions=D("5"))], config=cfg("100"))
        keys = {f.key for f in r.findings}
        assert all(l.finding_key in keys for l in r.lines if l.finding_key) and r.findings

    def test_all_amounts_are_exact_decimals_in_whole_paise(self):
        r = run([matched(cls(), ledger_gross=D("999999.99"))])
        for l in r.lines:
            for v in (l.register_amount, l.ledger_amount, l.difference):
                assert v is None or (isinstance(v, D) and v == v.quantize(D("0.01")))

    def test_the_engine_imports_nothing_from_the_database_or_the_web(self):
        imported = set()
        for node in ast.walk(ast.parse(Path(eng.__file__).read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                imported |= {a.name.split(".")[0] for a in node.names}
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module if node.module.startswith("app.") else node.module.split(".")[0])
        assert imported <= {"__future__", "collections", "datetime", "dataclasses", "decimal", "itertools", "typing", "app.money"}, imported

    def test_a_fully_clean_entity_has_no_findings_at_all(self):
        c = matched(cls(additions=D("100000")), ledger_additions=D("100000"), ledger_disposal_cost=D(0), ledger_proceeds=D(0))
        r = run([c], [asset("A", 1, additions=D("100000"))], entity=EntityLedgers(cwip=D(0)), config=cfg("10000"))
        assert r.findings == ()


# ============================================================================== revaluations in the gross block ====
class TestRevaluationInTheMovement:
    """Stage 15: a ledger's debits and credits to the gross block include revaluations; they used to be reported as
    additions or disposals that never reached the register."""

    def test_an_increase_is_part_of_the_debits(self):
        c = matched(cls(additions=D("400000"), revaluation_increase=D("1800000")),
                    ledger_additions=D("2200000"), ledger_disposal_cost=D(0))
        result = run([c])
        line = lines(result, "ADDITIONS", "additions")[0]
        assert line.status == "matched" and line.register_amount == D("2200000")
        assert "revaluation increases of" in line.subject_label and "ADDITIONS_DIFFERENCE" not in types(result)

    def test_a_decrease_with_no_disposal_is_part_of_the_credits(self):
        result = run([matched(cls(revaluation_decrease=D("250000")), ledger_additions=D(0), ledger_disposal_cost=D("250000"))])
        line = lines(result, "DISPOSALS", "disposal_cost")[0]
        assert line.status == "matched" and "revaluation decreases of" in line.subject_label
        assert not {"LEDGER_DISPOSAL_WITHOUT_REGISTER", "DISPOSAL_COST_DIFFERENCE"} & set(types(result))

    def test_a_real_difference_is_still_found_beside_a_revaluation(self):
        c = matched(cls(additions=D("400000"), revaluation_increase=D("1800000"), revaluation_decrease=D("100000")),
                    ledger_additions=D("2250000"), ledger_disposal_cost=D("130000"))
        result = run([c])
        assert lines(result, "ADDITIONS", "additions")[0].difference == D("-50000")
        assert lines(result, "DISPOSALS", "disposal_cost")[0].difference == D("-30000")
        assert {"ADDITIONS_DIFFERENCE", "DISPOSAL_COST_DIFFERENCE"} <= set(types(result))

