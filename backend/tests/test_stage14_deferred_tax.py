"""Stage 14: the deferred tax bridge - books net block against tax written down value, the rate and the movement."""
from __future__ import annotations

import datetime as dt
from decimal import Decimal as D

import pytest
from sqlalchemy import select, text

from app.models import AuditLog, DeferredTaxRate
from tests.conftest import make_user
from tests.test_schema import fails
from tests.test_stage3 import basis_body, new_asset, w  # noqa: F401  (w is a fixture)
from tests.test_stage5_api import compute, make_block
from tests.test_stage10_value_and_title import event

TODAY = dt.date.today()
WHY = "Company's effective rate per the tax computation"


# ---------------------------------------------------------------------------------------------- helpers -----------
def asset(w, code="A", on="2026-04-01", cost="1000000.00", life="10", **over):
    """Straight line, no residual, bought and put to use on `on`; in the PM_GENERAL block (15%)."""
    response = new_asset(w, code, cost=cost, acquired_on=on, put_to_use_on=on, bases=[basis_body(life)], **over)
    assert response.status_code == 201, response.text
    return response.json()


def brought_forward(w, code="OLD", cost="500000.00", accumulated="240000.00", **over):
    """Carried at 2,60,000 on 1 April 2026; 50,000 a year."""
    response = new_asset(w, code, cost=cost, acquired_on="2019-06-01", put_to_use_on="2019-07-15",
                         opening_balances=[{"basis": "schedule_ii", "occurred_on": "2026-04-01", "amount": cost,
                                            "accumulated_depreciation": accumulated}], bases=[basis_body("10")], **over)
    assert response.status_code == 201, response.text
    return response.json()


def block(w, opening="0.00", code="PM_GENERAL", year=2026, computed=True):
    made = make_block(w, year=year, code=code, opening=opening)
    assert made.status_code == 201, made.text
    if computed:
        assert compute(w, made.json()["id"]).status_code == 200
    return made.json()


def rate(w, pct="25", year=2026, reason=WHY):
    return w.post("/api/deferred-tax-rates", {"entity_id": w.eid, "fy_start_year": year, "rate_pct": pct, "reason": reason})


def bridge(w, fy=2026, **over):
    response = w.get("/api/deferred-tax", params={"entity_id": w.eid, "fy_start_year": fy, "basis": "schedule_ii"} | over)
    assert response.status_code == 200, response.text
    return response.json()


def line(body, code="PM_GENERAL"):
    return next(x for x in body["lines"] if x["block_class_code"] == code)


def amounts(source, *names):
    return tuple(None if source[n] is None else D(source[n]) for n in names)


def d(*values):
    return tuple(D(v) for v in values)


def has_point(body, words):
    return any(words in p for p in body["open_points"])


# ================================================================================================= the figures ========
class TestByHand:
    def test_a_new_asset(self, w):
        """10,00,000: books 10 years straight line = 9,00,000; tax 15% = 8,50,000; 50,000 at 25% = 12,500."""
        asset(w)
        block(w)
        rate(w)
        rate(w, "25", 2025)
        body = bridge(w)
        x = line(body)
        assert amounts(x, "book_opening", "book_closing", "opening_difference", "closing_difference", "deferred_tax") == d(
            0, 900000, 0, 50000, 12500)
        assert amounts(x["tax"], "opening_wdv", "additions_full", "depreciation", "closing_wdv") == d(0, 1000000, 150000, 850000)
        assert amounts(body["closing"], "book", "tax", "difference", "deferred_tax", "liabilities", "assets") == d(
            900000, 850000, 50000, 12500, 12500, 0)
        assert amounts(body["movement"], "amount", "from_difference", "from_rate") == d(12500, 12500, 0)

    def test_the_movement_is_split_between_the_difference_and_a_change_of_rate(self, w):
        """Opening 2,60,000 - 2,00,000 = 60,000 at 30% = 18,000. Closing 2,10,000 - 1,70,000 = 40,000 at 25% = 10,000."""
        brought_forward(w)
        block(w, "200000.00")
        rate(w, "25")
        rate(w, "30", 2025)
        body = bridge(w)
        assert amounts(body["opening"], "book", "tax", "difference", "rate_pct", "deferred_tax") == d(260000, 200000, 60000, 30, 18000)
        assert amounts(body["closing"], "book", "tax", "difference", "rate_pct", "deferred_tax") == d(210000, 170000, 40000, 25, 10000)
        # at an unchanged rate the 20,000 fall in the difference gives -5,000; the rate cut on 60,000 gives -3,000
        assert amounts(body["movement"], "amount", "from_difference", "from_rate") == d(-8000, -5000, -3000)

    def test_tax_higher_than_books_points_to_an_asset_and_blocks_are_shown_before_netting(self, w):
        brought_forward(w)  # PM: books 2,10,000 against 3,40,000: -1,30,000
        block(w, "400000.00")
        asset(w, "DESK", block_class_code="FURNITURE", cost="100000.00", life="20")  # books 95,000; tax 10% = 90,000
        block(w, code="FURNITURE")
        rate(w)
        body = bridge(w)
        assert amounts(line(body), "closing_difference", "deferred_tax") == d(-130000, -32500)
        assert amounts(line(body, "FURNITURE"), "closing_difference", "deferred_tax") == d(5000, 1250)
        assert amounts(body["closing"], "deferred_tax", "liabilities", "assets") == d(-31250, 1250, 32500)
        assert has_point(body, "may be recognised is a judgement")

    def test_a_sale_leaves_the_books_and_reduces_the_block_by_what_was_received(self, w):
        a = brought_forward(w)
        sold = w.post(f"/api/assets/{a['id']}/events", {"event_type": "dispose", "occurred_on": "2026-09-30", "consideration": "150000.00"})
        assert sold.status_code == 201, sold.text
        brought_forward(w, "KEPT")
        block(w, "500000.00")
        x = line(bridge(w))
        assert amounts(x, "book_opening", "book_closing") == d(520000, 210000)  # the sold one is in the opening only
        assert amounts(x["tax"], "deductions", "depreciation", "closing_wdv") == d(150000, 52500, 297500)
        assert x["tax"]["sales_by"] == ["OLD"]
        assert "disposed of on 2026-09-30" in next(t for t in x["assets"] if t["asset_code"] == "OLD")["note"]

    def test_one_block_is_traced_through_its_books_classes_to_each_asset(self, w):
        other = w.post("/api/asset-classes", {"entity_id": w.eid, "code": "LAB", "name": "Laboratory", "asset_category": "ppe",
                                              "schedule_ii_class_code": "PM_GENERAL", "block_class_code": "PM_GENERAL"}).json()
        asset(w, "A")
        asset(w, "B", cost="200000.00")
        asset(w, "C", asset_class_id=other["id"], cost="100000.00")
        block(w)
        x = line(bridge(w))
        assert [(c["class_code"], D(c["book_closing"])) for c in x["classes"]] == [("LAB", D(90000)), ("PM", D(1080000))]
        assert sum(D(t["book_closing"]) for t in x["assets"]) == D(x["book_closing"]) == D(1170000)
        assert x["tax"]["additions_by"] == ["A", "B", "C"]


# ================================================================================================= not in use, no block
class TestKeptOut:
    def test_an_asset_not_yet_put_to_use_is_in_neither_side(self, w):
        asset(w)
        assert new_asset(w, "CRATE", cost="700000.00", acquired_on="2026-06-01", put_to_use_on=None,
                         bases=[basis_body("10")]).status_code == 201
        block(w)
        rate(w)
        body = bridge(w)
        assert amounts(line(body), "book_closing", "closing_difference") == d(900000, 50000)  # without the 7,00,000
        assert [(i["asset_code"], D(i["book_value"])) for i in body["not_in_use"]] == [("CRATE", D(700000))]
        assert has_point(body, "not yet put to use are left out of both sides")

    def test_one_bought_earlier_and_first_used_this_year_is_not_in_the_opening(self, w):
        response = new_asset(w, "LATE", cost="300000.00", acquired_on="2025-06-01", put_to_use_on="2026-05-01", bases=[basis_body("10")])
        assert response.status_code == 201, response.text
        block(w)
        x = line(bridge(w))
        assert amounts(x, "book_opening", "opening_difference") == d(0, 0) and D(x["tax"]["additions_full"]) == D(300000)

    def test_assets_with_no_block_are_listed_apart_and_no_tax_value_is_made_up(self, w):
        asset(w)
        block(w)
        assert new_asset(w, "LEASE", asset_class_id=w.rou, cost="400000.00", bases=[basis_body("5")]).status_code == 201
        land = w.post("/api/asset-classes", {"entity_id": w.eid, "code": "LAND", "name": "Land", "asset_category": "ppe",
                                             "is_land": True, "is_immovable": True}).json()
        assert new_asset(w, "PLOT", asset_class_id=land["id"], cost="2000000.00",
                         bases=[{"basis": "schedule_ii", "method": "not_depreciated", "residual": "0.00"}]).status_code == 201
        rate(w)
        body = bridge(w)
        reasons = {i["asset_code"]: i["reason"] for i in body["not_compared"]}
        assert reasons["PLOT"] == "freehold land is in no tax block" and "CA's decision" in reasons["LEASE"]
        assert [x["block_class_code"] for x in body["lines"]] == ["PM_GENERAL"]
        assert D(body["closing"]["book"]) == D(900000) and D(body["closing"]["deferred_tax"]) == D(12500)
        assert has_point(body, "2 asset(s) have no tax block")


# ================================================================================================= nothing is guessed =
class TestIncomplete:
    def two_blocks(self, w):
        asset(w)
        asset(w, "DESK", block_class_code="FURNITURE", cost="100000.00")
        block(w, code="FURNITURE")
        rate(w)

    def assert_total_withheld(self, body):
        assert amounts(body["closing"], "book", "tax", "difference", "deferred_tax") == (None, None, None, None)
        assert body["movement"] is None and has_point(body, "closing totals are incomplete")
        assert line(body, "FURNITURE")["deferred_tax"] is not None  # a good block is still shown

    def test_without_a_block(self, w):
        self.two_blocks(w)
        body = bridge(w)
        self.assert_total_withheld(body)
        assert line(body)["tax"] is None and "no PM_GENERAL tax block" in line(body)["problems"][0]

    def test_with_a_block_not_computed(self, w):
        self.two_blocks(w)
        block(w, computed=False)
        body = bridge(w)
        self.assert_total_withheld(body)
        assert "has not been computed" in line(body)["problems"][0]

    def test_an_out_of_date_block_is_not_used_until_recomputed(self, w):
        self.two_blocks(w)
        made = block(w)
        asset(w, "MORE", cost="50000.00")  # recorded after the block was computed
        body = bridge(w)
        self.assert_total_withheld(body)
        assert "out of date" in line(body)["problems"][0] and line(body)["tax"] is None
        assert compute(w, made["id"]).status_code == 200
        assert line(bridge(w))["problems"] == [] and bridge(w)["closing"]["difference"] is not None

    def test_an_out_of_date_earlier_year_makes_this_year_unusable_too(self, w):
        asset(w, "A", on="2025-04-01")
        block(w, year=2025)
        block(w, year=2026)
        assert line(bridge(w))["problems"] == []
        asset(w, "BACKDATED", on="2025-05-01", cost="90000.00")  # changes 2025-26 only
        assert "2025-26" in line(bridge(w))["problems"][0]

    def test_a_value_carried_out_of_last_year_cannot_vanish(self, w):
        block(w, "800000.00", year=2025)
        body = bridge(w)
        assert line(body)["tax"] is None and "no PM_GENERAL tax block for 2026-27" in line(body)["problems"][0]

    def test_an_asset_whose_books_figures_are_missing_withholds_the_totals(self, w):
        asset(w)
        assert new_asset(w, "NO-BASIS", cost="10000.00").status_code == 201
        block(w)
        rate(w)
        body = bridge(w)
        x = line(body)
        assert amounts(x, "book_closing", "closing_difference", "deferred_tax") == (None, None, None) and x["tax"] is not None
        assert "NO-BASIS" in x["problems"][0] and body["closing"]["deferred_tax"] is None

    def test_a_nil_opening_wdv_against_brought_forward_assets_is_questioned(self, w):
        brought_forward(w)
        block(w, "0.00")
        assert has_point(bridge(w), "opening WDV was entered as nil")

    def test_nothing_in_any_block_says_so_and_gives_no_total(self, w):
        body = bridge(w)
        assert body["lines"] == [] and body["closing"]["difference"] is None and has_point(body, "No asset points at an income-tax block")


# ================================================================================================= the rate ===========
class TestRate:
    def test_with_no_rate_the_difference_is_shown_but_no_tax(self, w):
        asset(w)
        block(w)
        body = bridge(w)
        assert D(body["closing"]["difference"]) == D(50000) and body["closing"]["deferred_tax"] is None
        assert line(body)["deferred_tax"] is None and body["rate"] is None and body["movement"] is None
        assert has_point(body, "No deferred tax rate is recorded for 2026-27")

    def test_without_last_years_rate_there_is_no_opening_tax_or_movement(self, w):
        asset(w)
        block(w)
        rate(w)
        body = bridge(w)
        assert D(body["closing"]["deferred_tax"]) == D(12500) and body["opening"]["deferred_tax"] is None
        assert body["movement"] is None and has_point(body, "No deferred tax rate is recorded for 2025-26")

    def test_a_newer_entry_replaces_the_rate_and_keeps_the_old_one(self, w):
        asset(w)
        block(w)
        rate(w, "25")
        assert rate(w, "25.168").status_code == 201
        body = bridge(w)
        assert D(body["rate"]["rate_pct"]) == D("25.168") and D(line(body)["deferred_tax"]) == D(12584)
        history = w.get("/api/deferred-tax-rates", params={"entity_id": w.eid}).json()
        assert [D(h["rate_pct"]) for h in history] == [D(25), D("25.168")]

    @pytest.mark.parametrize("pct,year,reason,words", [
        ("0", 2026, WHY, "more than 0"), ("100", 2026, WHY, "less than 100"), ("-5", 2026, WHY, "more than 0"),
        ("25.12345", 2026, WHY, "four decimal places"), ("25", 2026, "  because ", "at least 10 characters"),
        ("25", TODAY.year + 2, WHY, "once it has begun"),
    ])
    def test_a_bad_rate_is_refused(self, w, pct, year, reason, words):
        response = rate(w, pct, year, reason)
        assert response.status_code == 422 and words in response.json()["detail"]

    def test_rates_are_permanent_and_audited(self, w):
        row_id = rate(w).json()["id"]
        assert w.db.scalars(select(AuditLog).where(AuditLog.table_name == "deferred_tax_rate")).first().user_id == w.user.id
        for sql in ("UPDATE deferred_tax_rate SET rate_pct = 1 WHERE id = :i", "DELETE FROM deferred_tax_rate WHERE id = :i"):
            assert "append-only" in fails(w.db, lambda: w.db.execute(text(sql), {"i": row_id}))
        assert "rate_range" in fails(w.db, lambda: w.db.add(DeferredTaxRate(
            entity_id=w.eid, fy_start_year=2026, rate_pct=D(120), reason="x")))


# ================================================================================================= safety =============
class TestSafety:
    def test_a_revaluation_in_the_books_is_pointed_out(self, w):
        a = asset(w)
        event(w, a, "revalue", "2026-10-01", "1200000.00")
        block(w)
        assert has_point(bridge(w), "Revaluation is part of the books value of: A")

    def test_the_other_basis_is_warned_about(self, w):
        assert has_point(bridge(w), "not the basis the company's framework")
        assert not has_point(bridge(w, basis="ind_as"), "not the basis the company's framework")

    def test_a_company_whose_year_is_not_april_to_march_is_refused(self, w):
        other = w.post("/api/entities", {"code": "CAL", "name": "Calendar Ltd", "framework": "ind_as",
                                         "financial_year_start_month": 1}).json()
        response = w.get("/api/deferred-tax", params={"entity_id": other["id"], "fy_start_year": 2025})
        assert response.status_code == 422 and "April to March" in response.json()["detail"]

    def test_a_future_year_and_an_unknown_company_are_refused(self, w):
        assert w.get("/api/deferred-tax", params={"entity_id": w.eid, "fy_start_year": TODAY.year + 2}).status_code == 422
        assert w.get("/api/deferred-tax", params={"entity_id": 999999, "fy_start_year": 2026}).status_code == 404

    def test_a_viewer_reads_but_cannot_set_a_rate_and_reading_changes_nothing(self, w):
        asset(w)
        brought_forward(w)
        block(w, "200000.00")
        viewer = {"X-User-Id": str(make_user(w.db, "read_only").id)}
        w.db.flush()
        count = lambda: w.db.scalar(text("SELECT count(*) FROM audit_log"))
        before = count()
        response = w.client.get("/api/deferred-tax", params={"entity_id": w.eid, "fy_start_year": 2026}, headers=viewer)
        w.db.flush()
        assert response.status_code == 200 and count() == before
        assert w.client.post("/api/deferred-tax-rates", headers=viewer,
                             json={"entity_id": w.eid, "fy_start_year": 2026, "rate_pct": "25", "reason": WHY}).status_code == 403
        assert w.client.get("/api/deferred-tax", params={"entity_id": w.eid, "fy_start_year": 2026}).status_code == 401
