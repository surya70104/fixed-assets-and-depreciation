"""Stage 5: income-tax blocks served from real assets and events (acceptance tests 2, 3 and 10)."""
from __future__ import annotations

from decimal import Decimal as D

import pytest
from sqlalchemy import text

from tests.conftest import make_user
from tests.test_stage3 import basis_body, new_asset, w  # noqa: F401  (w is a fixture)


# ---------------------------------------------------------------------------------------------- helpers -----------
def make_block(w, year=2026, code="PM_GENERAL", opening="4000000.00", **over):
    return w.post("/api/blocks", {"entity_id": w.eid, "block_class_code": code, "tax_year_start": year, "opening_wdv": opening} | over)


def compute(w, block_id, body=None):
    return w.client.post(f"/api/blocks/{block_id}/compute", json=body, headers=w.headers) if body else \
        w.client.post(f"/api/blocks/{block_id}/compute", headers=w.headers)


def drill(w, block_id):
    return w.get(f"/api/blocks/{block_id}/drilldown")


def money(value) -> D:
    return D(value)


def golden_world(w):
    """The specification's section 2 example: plant and machinery at 15%, opening WDV 40,00,000."""
    block = make_block(w).json()
    may = new_asset(w, "MAY", cost="1000000.00", acquired_on="2026-04-20", put_to_use_on="2026-05-10").json()
    dec = new_asset(w, "DEC", cost="600000.00", acquired_on="2026-04-25", put_to_use_on="2026-12-10").json()
    sold = new_asset(w, "SOLD", cost="400000.00", opening_balances=[
        {"basis": "schedule_ii", "occurred_on": "2026-04-01", "amount": "400000.00", "accumulated_depreciation": "180000.00"}],
        bases=[basis_body("10", residual="220000.00", life_justification="Technical estimate",
                          residual_justification="Valuer scrap quote")]).json()
    assert w.post(f"/api/assets/{sold['id']}/events",
                  {"event_type": "dispose", "occurred_on": "2026-08-15", "consideration": "300000.00"}).status_code == 201
    return block, may, dec, sold


def commission_event(w, asset):
    return next(e for e in w.get(f"/api/assets/{asset['id']}/events").json() if e["event_type"] == "commission")


# ============================================================================================== golden example ====
class TestGoldenExample:
    def test_the_specifications_table_through_the_api(self, w):
        block, *_ = golden_world(w)
        response = compute(w, block["id"])
        assert response.status_code == 200, response.text
        f = response.json()["figures"]
        assert money(f["opening_wdv"]) == D("4000000")
        assert money(f["additions_full"]) == D("1000000") and money(f["additions_half"]) == D("600000")
        assert money(f["deductions"]) == D("300000") and money(f["excess_consideration"]) == 0
        assert money(f["full_rate_pool"]) == D("4700000") and money(f["normal_depreciation_full"]) == D("705000.00")
        assert money(f["half_rate_pool"]) == D("600000") and money(f["normal_depreciation_half"]) == D("45000.00")
        assert money(f["depreciation"]) == D("750000.00") and money(f["closing_wdv"]) == D("4550000.00")

    def test_the_figures_are_saved_on_the_block(self, w):
        block, *_ = golden_world(w)
        saved = compute(w, block["id"]).json()["block"]
        assert money(saved["additions_full"]) == D("1000000") and money(saved["additions_half"]) == D("600000")
        assert money(saved["deductions"]) == D("300000") and money(saved["depreciation"]) == D("750000.00")
        assert money(saved["closing_wdv"]) == D("4550000.00") and money(saved["normal_depreciation"]) == D("750000.00")
        assert w.get(f"/api/blocks/{block['id']}").json()["closing_wdv"] == "4550000.00"

    def test_the_drilldown_shows_every_asset_with_its_day_count(self, w):
        block, *_ = golden_world(w)
        body = compute(w, block["id"]).json()
        lines = {l["asset_code"]: l for l in body["additions"]}
        assert (lines["MAY"]["bucket"], lines["MAY"]["days_in_use"], money(lines["MAY"]["cost"])) == ("full", 326, D("1000000"))
        assert (lines["DEC"]["bucket"], lines["DEC"]["days_in_use"], money(lines["DEC"]["cost"])) == ("half", 112, D("600000"))
        assert lines["MAY"]["put_to_use_on"] == "2026-05-10" and lines["MAY"]["kind"] == "acquire"
        assert [(d["asset_code"], money(d["consideration"]), d["occurred_on"]) for d in body["deductions"]] == \
            [("SOLD", D("300000"), "2026-08-15")]

    def test_acceptance_test_2_tax_shows_no_gain_while_books_show_their_own(self, w):
        """The 3,00,000 simply reduces the block; the books still recognise a gain of 80,000 on the same sale."""
        block, _may, _dec, sold = golden_world(w)
        body = compute(w, block["id"]).json()
        assert money(body["figures"]["excess_consideration"]) == 0
        assert not {"CONSIDERATION_EXCEEDS_BLOCK", "BLOCK_FULLY_REDUCED"} & set(body["warnings"])
        book = w.get(f"/api/assets/{sold['id']}/book-depreciation", params={"fy_start_year": 2026}).json()["bases"][0]["line"]
        assert book["book_gain_loss"] == "80000.00" and money(book["disposals"]) == D("220000")

    def test_the_answer_names_the_law_it_used(self, w):
        block, *_ = golden_world(w)
        c = compute(w, block["id"]).json()["citations"]
        assert c["block_wdv"] == "Income-tax Act, 2025, s.33(1)-33(2)" and c["half_rate_180_days"] == "Income-tax Act, 2025, s.33(4)"
        assert c["additional_depreciation"] == "Income-tax Act, 2025, s.33(8)-33(9)"
        assert c["capital_gain_block_ceases"] == "Income-tax Act, 2025, s.74"
        assert "Rule 25" in c["rate"] and c["rate_edition"] == "Income-tax Rules, 2026"

    def test_computing_twice_gives_the_same_answer(self, w):
        block, *_ = golden_world(w)
        first = compute(w, block["id"]).json()
        second = compute(w, block["id"]).json()
        assert first["figures"] == second["figures"] and second["in_sync"] is True

    def test_amounts_are_strings_to_the_paisa(self, w):
        block, *_ = golden_world(w)
        assert compute(w, block["id"]).json()["figures"]["depreciation"] == "750000.00"


# ============================================================================================== acceptance 3 ======
class TestMovingAcrossTheBoundary:
    def test_a_correction_that_crosses_180_days_moves_the_asset_between_the_pools(self, w):
        block, _may, dec, _sold = golden_world(w)
        compute(w, block["id"])
        event = commission_event(w, dec)
        assert w.post(f"/api/events/{event['id']}/correct",
                      {"occurred_on": "2026-05-15", "correction_reason": "Site report: commissioned in May"}).status_code == 201

        stale = drill(w, block["id"]).json()  # not saved yet: the drill-down is live, the block still shows the old figures
        assert stale["in_sync"] is False and money(stale["figures"]["additions_full"]) == D("1600000")
        assert money(stale["block"]["additions_half"]) == D("600000")  # the saved block is unchanged until recomputed

        fresh = compute(w, block["id"]).json()
        f = fresh["figures"]
        assert money(f["additions_full"]) == D("1600000") and money(f["additions_half"]) == 0
        assert money(f["full_rate_pool"]) == D("5300000") and money(f["depreciation"]) == D("795000.00")
        assert money(f["closing_wdv"]) == D("4505000.00") and fresh["in_sync"] is True
        line = next(l for l in fresh["additions"] if l["asset_code"] == "DEC")
        assert (line["bucket"], line["days_in_use"], line["put_to_use_on"]) == ("full", 321, "2026-05-15")

    def test_and_the_other_way_round(self, w):
        block, may, _dec, _sold = golden_world(w)
        event = commission_event(w, may)
        w.post(f"/api/events/{event['id']}/correct", {"occurred_on": "2026-12-20", "correction_reason": "Commissioned late"})
        f = compute(w, block["id"]).json()["figures"]
        assert money(f["additions_full"]) == 0 and money(f["additions_half"]) == D("1600000")
        assert money(f["full_rate_pool"]) == D("3700000") and money(f["normal_depreciation_full"]) == D("555000.00")
        assert money(f["normal_depreciation_half"]) == D("120000.00") and money(f["closing_wdv"]) == D("4625000.00")

    @pytest.mark.parametrize("put, days, bucket", [("2026-10-03", 180, "full"), ("2026-10-04", 179, "half")])
    def test_the_exact_boundary_through_the_api(self, w, put, days, bucket):
        block, _may, dec, _sold = golden_world(w)
        event = commission_event(w, dec)
        w.post(f"/api/events/{event['id']}/correct", {"occurred_on": put, "correction_reason": "Boundary check"})
        line = next(l for l in compute(w, block["id"]).json()["additions"] if l["asset_code"] == "DEC")
        assert (line["days_in_use"], line["bucket"]) == (days, bucket)

    def test_the_split_follows_the_date_with_no_stored_flag(self, w, engine):
        from sqlalchemy import inspect
        names = {c["name"] for c in inspect(engine).get_columns("asset")} | {c["name"] for c in inspect(engine).get_columns("block")}
        assert not [n for n in names if "180" in n or "half_rate_flag" in n or n.endswith("_less_than_180")]

    def test_half_rate_only_when_acquired_in_the_same_tax_year_as_first_use(self, w):
        """Two assets first used on the same day, 137 days before the year ends: one bought this year, one last year."""
        block = make_block(w, opening="0.00").json()
        new_asset(w, "THIS-YEAR", cost="100000.00", acquired_on="2026-04-02", put_to_use_on="2026-11-15")
        new_asset(w, "LAST-YEAR", cost="100000.00", acquired_on="2025-06-01", put_to_use_on="2026-11-15")
        body = compute(w, block["id"]).json()
        lines = {a["asset_code"]: (a["bucket"], a["days_in_use"]) for a in body["additions"]}
        assert lines == {"THIS-YEAR": ("half", 137), "LAST-YEAR": ("full", 137)}
        assert (money(body["figures"]["additions_full"]), money(body["figures"]["additions_half"])) == (D(100000), D(100000))
        assert money(body["figures"]["depreciation"]) == D("22500.00")  # 15,000 at 15% and 7,500 at 7.5%


# ============================================================================================== acceptance 10 =====
class TestVersionedRules:
    def _two_years(self, w):
        b25 = make_block(w, 2025, opening="1000000.00").json()
        b26 = make_block(w, 2026, opening="0.00").json()
        new_asset(w, "Y25", cost="200000.00", acquired_on="2025-05-20", put_to_use_on="2025-06-01")
        new_asset(w, "Y26", cost="300000.00", acquired_on="2026-05-20", put_to_use_on="2026-06-01")
        return b25, b26

    def test_each_year_uses_its_own_edition_of_the_law(self, w):
        b25, b26 = self._two_years(w)
        old = compute(w, b25["id"]).json()
        new = compute(w, b26["id"]).json()
        assert old["citations"]["block_wdv"] == "Income-tax Act, 1961, s.32(1)"
        assert old["citations"]["capital_gain_block_ceases"] == "Income-tax Act, 1961, s.50"
        assert old["citations"]["additional_depreciation"] == "Income-tax Act, 1961, s.32(1)(iia)"
        assert old["citations"]["rate_edition"] == "Income-tax Rules, 1962" and old["citations"]["provisions_edition"] == "Income-tax Act, 1961"
        assert new["citations"]["block_wdv"] == "Income-tax Act, 2025, s.33(1)-33(2)"
        assert new["citations"]["capital_gain_block_ceases"] == "Income-tax Act, 2025, s.74"
        assert new["citations"]["rate_edition"] == "Income-tax Rules, 2026"
        assert old["block"]["rule_version_id"] != new["block"]["rule_version_id"]

    def test_each_year_picks_up_only_its_own_assets(self, w):
        b25, b26 = self._two_years(w)
        assert [l["asset_code"] for l in compute(w, b25["id"]).json()["additions"]] == ["Y25"]
        assert [l["asset_code"] for l in compute(w, b26["id"]).json()["additions"]] == ["Y26"]

    def test_the_year_chain_opening_is_the_prior_years_closing(self, w):
        b25, b26 = self._two_years(w)
        old = compute(w, b25["id"]).json()
        new = compute(w, b26["id"]).json()
        assert new["opening_source"] == "prior_year_closing" and old["opening_source"] == "entered"
        assert money(new["figures"]["opening_wdv"]) == money(old["figures"]["closing_wdv"])
        # 2025-26: pool 12,00,000 (the June addition is full-rate) x 15% = 1,80,000 -> closing 10,20,000
        assert money(old["figures"]["depreciation"]) == D("180000.00") and money(old["figures"]["closing_wdv"]) == D("1020000.00")

    def test_a_prior_year_recomputes_on_its_own_rules_after_a_newer_edition_is_in_use(self, w):
        b25, b26 = self._two_years(w)
        first = compute(w, b25["id"]).json()
        compute(w, b26["id"])
        again = compute(w, b25["id"]).json()
        assert again["figures"] == first["figures"] and again["citations"] == first["citations"]
        assert again["citations"]["block_wdv"].startswith("Income-tax Act, 1961")

    def test_a_year_cannot_be_computed_before_the_year_it_depends_on(self, w):
        _b25, b26 = self._two_years(w)
        refused = compute(w, b26["id"])
        assert refused.status_code == 409 and "2025-26" in refused.json()["detail"]

    def test_opening_figures_of_a_chained_block_cannot_be_overridden(self, w):
        b25, b26 = self._two_years(w)
        compute(w, b25["id"])
        assert compute(w, b26["id"], {"opening_wdv": "5.00"}).status_code == 409

    def test_a_cut_over_block_may_have_its_opening_corrected_while_computing(self, w):
        block = make_block(w, 2025, opening="1.00").json()
        fixed = compute(w, block["id"], {"opening_wdv": "500000.00"}).json()
        assert money(fixed["figures"]["opening_wdv"]) == D("500000") and money(fixed["figures"]["depreciation"]) == D("75000.00")

    def test_recomputing_unchanged_events_changes_nothing_but_a_correction_does(self, w):
        block, _may, dec, _sold = golden_world(w)
        first = compute(w, block["id"]).json()
        again = compute(w, block["id"]).json()
        assert again["figures"] == first["figures"] and again["block"]["version"] == first["block"]["version"]  # nothing to update
        event = commission_event(w, dec)
        w.post(f"/api/events/{event['id']}/correct", {"occurred_on": "2026-05-15", "correction_reason": "Commissioned in May"})
        changed = compute(w, block["id"]).json()
        assert changed["block"]["version"] > first["block"]["version"] and changed["figures"] != first["figures"]


# ============================================================================================== additional dep =====
class TestAdditionalDepreciationApi:
    def _eligible(self, w, put, acquired, year=2026, code="ADD-1"):
        block = make_block(w, year, opening="0.00").json()
        asset = new_asset(w, code, cost="1000000.00", acquired_on=acquired, put_to_use_on=put, is_additional_dep_eligible=True).json()
        return block, asset

    def test_twenty_percent_when_used_for_180_days_or_more(self, w):
        block, _ = self._eligible(w, "2026-05-10", "2026-04-20")
        body = compute(w, block["id"]).json()
        f = body["figures"]
        assert money(f["additional_claimed"]) == D("200000.00") and money(f["depreciation"]) == D("350000.00")
        assert money(f["closing_wdv"]) == D("650000.00") and money(body["block"]["additional_dep"]) == D("200000.00")
        assert money(body["additions"][0]["additional_current"]) == D("200000.00")

    def test_ten_percent_now_and_ten_percent_carried_forward_when_under_180_days(self, w):
        block, _ = self._eligible(w, "2026-12-10", "2026-12-01")
        body = compute(w, block["id"]).json()
        assert money(body["figures"]["additional_claimed"]) == D("100000.00")
        assert money(body["figures"]["additional_deferred"]) == D("100000.00") == money(body["block"]["additional_dep_deferred"])

    def test_next_year_claims_the_deferred_amount(self, w):
        block26, _ = self._eligible(w, "2026-12-10", "2026-12-01")
        compute(w, block26["id"])
        block27 = make_block(w, 2027, opening="0.00").json()
        body = compute(w, block27["id"]).json()
        f = body["figures"]
        assert money(f["additional_brought_forward"]) == D("100000.00") and money(f["additional_claimed"]) == D("100000.00")
        assert money(f["opening_wdv"]) == money(compute(w, block26["id"]).json()["figures"]["closing_wdv"])
        assert money(f["depreciation"]) == money(f["normal_depreciation"]) + D("100000.00")

    def test_an_asset_that_was_acquired_in_an_earlier_year_earns_none(self, w):
        block, _ = self._eligible(w, "2026-06-01", "2025-12-01")
        body = compute(w, block["id"]).json()
        assert money(body["figures"]["additional_claimed"]) == 0
        assert "ADDITIONAL_DEPRECIATION_NOT_EARNED:ADD-1" in body["warnings"]

    def test_an_asset_not_flagged_eligible_earns_none(self, w):
        block = make_block(w, 2026, opening="0.00").json()
        new_asset(w, "PLAIN", cost="1000000.00", acquired_on="2026-04-20", put_to_use_on="2026-05-10")
        assert money(compute(w, block["id"]).json()["figures"]["additional_claimed"]) == 0

    def test_the_1961_act_edition_has_no_short_use_split_so_the_under_180_day_case_is_refused_not_guessed(self, w):
        block, _ = self._eligible(w, "2025-12-10", "2025-12-01", year=2025)
        refused = compute(w, block["id"])
        assert refused.status_code == 422 and "does not record how that is split" in refused.json()["detail"]

    def test_the_1961_act_edition_still_gives_twenty_percent_for_180_days_or_more(self, w):
        block, _ = self._eligible(w, "2025-05-10", "2025-04-20", year=2025)
        assert money(compute(w, block["id"]).json()["figures"]["additional_claimed"]) == D("200000.00")

    def test_ships_are_excluded_until_a_ca_confirms_the_wording(self, w):
        block = make_block(w, 2026, code="SHIPS", opening="0.00").json()
        ship_class = w.post("/api/asset-classes", {"entity_id": w.eid, "code": "SHIP", "name": "Vessels", "asset_category": "ppe",
                                                   "block_class_code": "SHIPS"}).json()
        new_asset(w, "VESSEL", asset_class_id=ship_class["id"], cost="1000000.00", acquired_on="2026-04-20",
                  put_to_use_on="2026-05-10", is_additional_dep_eligible=True)
        body = compute(w, block["id"]).json()
        assert money(body["figures"]["additional_claimed"]) == 0 and "ADDITIONAL_DEPRECIATION_EXCLUDED_CLASS:VESSEL" in body["warnings"]

    def test_the_concessional_regime_is_flagged_because_additional_depreciation_there_is_unconfirmed(self, w):
        block, _ = self._eligible(w, "2026-05-10", "2026-04-20")
        w.db.execute(text("UPDATE entity SET tax_regime = 'concessional' WHERE id = :e"), {"e": w.eid})
        w.db.flush()
        assert "CONCESSIONAL_REGIME_ADDITIONAL_DEPRECIATION_UNCONFIRMED" in compute(w, block["id"]).json()["warnings"]


# ============================================================================================== other rules ========
class TestOtherBlockRules:
    def test_a_sale_larger_than_the_block_is_flagged_not_turned_into_a_negative_block(self, w):
        block = make_block(w, 2026, opening="100000.00").json()
        sold = new_asset(w, "BIG", cost="100000.00", opening_balances=[
            {"basis": "schedule_ii", "occurred_on": "2026-04-01", "amount": "100000.00", "accumulated_depreciation": "0"}]).json()
        w.post(f"/api/assets/{sold['id']}/events", {"event_type": "dispose", "occurred_on": "2026-09-01", "consideration": "900000.00"})
        body = compute(w, block["id"]).json()
        f = body["figures"]
        assert money(f["deductions"]) == D("100000") and money(f["excess_consideration"]) == D("800000")
        assert money(f["closing_wdv"]) == 0 and {"CONSIDERATION_EXCEEDS_BLOCK", "BLOCK_FULLY_REDUCED"} <= set(body["warnings"])
        assert body["citations"]["capital_gain_block_ceases"].endswith("s.74")

    def test_a_sale_with_no_consideration_is_flagged(self, w):
        block = make_block(w, 2026).json()
        sold = new_asset(w, "FREE", cost="100000.00", opening_balances=[
            {"basis": "schedule_ii", "occurred_on": "2026-04-01", "amount": "100000.00", "accumulated_depreciation": "0"}]).json()
        w.post(f"/api/assets/{sold['id']}/events", {"event_type": "dispose", "occurred_on": "2026-09-01"})
        assert "DISPOSAL_WITHOUT_CONSIDERATION:FREE" in compute(w, block["id"]).json()["warnings"]

    def test_an_improvement_is_an_addition_tested_from_its_own_date(self, w):
        block = make_block(w, 2026, opening="500000.00").json()
        old = new_asset(w, "OLD", cost="500000.00", opening_balances=[
            {"basis": "schedule_ii", "occurred_on": "2026-04-01", "amount": "500000.00", "accumulated_depreciation": "100000.00"}],
            bases=[basis_body("15", life_justification="x")]).json()
        w.post(f"/api/assets/{old['id']}/events", {"event_type": "improve", "occurred_on": "2026-11-01", "amount": "100000.00"})
        body = compute(w, block["id"]).json()
        line = body["additions"][0]
        assert (line["kind"], line["bucket"], line["days_in_use"]) == ("improve", "half", 151)
        assert money(body["figures"]["additions_half"]) == D("100000")

    def test_the_tax_cost_adjustment_reduces_the_addition(self, w):
        block = make_block(w, 2026, opening="0.00").json()
        asset = new_asset(w, "GST", cost="118000.00", acquired_on="2026-04-20", put_to_use_on="2026-05-10").json()
        acquire = next(e for e in w.get(f"/api/assets/{asset['id']}/events").json() if e["event_type"] == "acquire")
        w.post(f"/api/events/{acquire['id']}/correct", {"tax_adjustment": "-18000.00", "tax_adjustment_reason": "GST input credit claimed",
                                                          "correction_reason": "GST credit"})
        line = compute(w, block["id"]).json()["additions"][0]
        assert money(line["cost"]) == D("100000.00")  # actual cost for tax, not the 1,18,000 booked

    def test_an_asset_bought_but_not_yet_used_is_not_an_addition(self, w):
        block = make_block(w, 2026, opening="0.00").json()
        new_asset(w, "WAIT", cost="500000.00", acquired_on="2026-06-01", put_to_use_on=None)
        body = compute(w, block["id"]).json()
        assert body["additions"] == [] and body["not_yet_put_to_use"] == ["WAIT"] and "ASSET_NOT_YET_PUT_TO_USE:WAIT" in body["warnings"]

    def test_partial_business_use_is_flagged_not_silently_ignored(self, w):
        block = make_block(w, 2026, opening="0.00").json()
        new_asset(w, "PART", cost="100000.00", acquired_on="2026-04-20", put_to_use_on="2026-05-10", business_use_pct="60")
        assert "PARTIAL_BUSINESS_USE_NOT_APPLIED:PART" in compute(w, block["id"]).json()["warnings"]

    def test_assets_of_other_block_classes_are_not_mixed_in(self, w):
        furniture = w.post("/api/asset-classes", {"entity_id": w.eid, "code": "FUR", "name": "Furniture", "asset_category": "ppe",
                                                  "block_class_code": "FURNITURE"}).json()
        pm_block = make_block(w, 2026, opening="0.00").json()
        new_asset(w, "CHAIR", asset_class_id=furniture["id"], cost="50000.00", acquired_on="2026-04-20", put_to_use_on="2026-05-10")
        new_asset(w, "LATHE", cost="100000.00", acquired_on="2026-04-20", put_to_use_on="2026-05-10")
        assert [l["asset_code"] for l in compute(w, pm_block["id"]).json()["additions"]] == ["LATHE"]

    def test_an_empty_block_computes_to_its_depreciation_on_the_opening(self, w):
        block = make_block(w, 2026, opening="200000.00").json()
        f = compute(w, block["id"]).json()["figures"]
        assert money(f["depreciation"]) == D("30000.00") and money(f["closing_wdv"]) == D("170000.00")


# ============================================================================================== whole entity ========
class TestEntityRecompute:
    def test_every_block_of_the_year_is_recomputed(self, w):
        golden_world(w)
        make_block(w, 2026, code="FURNITURE", opening="100000.00")
        response = w.post(f"/api/blocks/recompute?entity_id={w.eid}&tax_year_start=2026", {})
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["tax_year_label"] == "2026-27" and body["errors"] == []
        by_class = {b["block"]["block_class_code"]: b for b in body["blocks"]}
        assert set(by_class) == {"PM_GENERAL", "FURNITURE"}
        assert money(by_class["PM_GENERAL"]["figures"]["closing_wdv"]) == D("4550000.00")
        assert money(by_class["FURNITURE"]["figures"]["depreciation"]) == D("10000.00")

    def test_assets_with_activity_but_no_block_are_listed(self, w):
        make_block(w, 2026)
        new_asset(w, "LATHE", cost="100000.00", acquired_on="2026-04-20", put_to_use_on="2026-05-10")
        computers = w.post("/api/asset-classes", {"entity_id": w.eid, "code": "IT", "name": "Computers", "asset_category": "ppe",
                                                  "block_class_code": "PM_COMPUTERS_SOFTWARE"}).json()
        new_asset(w, "LAPTOP", asset_class_id=computers["id"], cost="80000.00", acquired_on="2026-05-01", put_to_use_on="2026-05-05")
        unclassed = w.post("/api/asset-classes", {"entity_id": w.eid, "code": "MISC", "name": "Misc", "asset_category": "ppe"}).json()
        new_asset(w, "THING", asset_class_id=unclassed["id"], cost="1000.00", acquired_on="2026-05-01", put_to_use_on="2026-05-05")
        body = w.post(f"/api/blocks/recompute?entity_id={w.eid}&tax_year_start=2026", {}).json()
        assert body["classes_without_block"] == {"PM_COMPUTERS_SOFTWARE": ["LAPTOP"]}
        assert body["assets_without_block_class"] == ["THING"]

    def test_one_block_that_cannot_be_computed_does_not_hide_the_others(self, w):
        make_block(w, 2025, opening="1000.00")  # exists, but not computed
        make_block(w, 2026, opening="0.00")  # depends on it, so it cannot be computed yet
        make_block(w, 2026, code="FURNITURE", opening="1000.00")
        body = w.post(f"/api/blocks/recompute?entity_id={w.eid}&tax_year_start=2026", {}).json()
        assert [b["block"]["block_class_code"] for b in body["blocks"]] == ["FURNITURE"]
        assert len(body["errors"]) == 1 and body["errors"][0]["block_class_code"] == "PM_GENERAL"
        assert "2025-26" in body["errors"][0]["error"]

    def test_an_entity_with_no_blocks_for_the_year_gives_an_empty_answer(self, w):
        body = w.post(f"/api/blocks/recompute?entity_id={w.eid}&tax_year_start=2026", {}).json()
        assert body["blocks"] == [] and body["errors"] == []

    def test_unknown_entity_and_bad_year(self, w):
        assert w.post("/api/blocks/recompute?entity_id=999999&tax_year_start=2026", {}).status_code == 404
        assert w.post(f"/api/blocks/recompute?entity_id={w.eid}&tax_year_start=1800", {}).status_code == 422
        assert w.post(f"/api/blocks/recompute?entity_id={w.eid}", {}).status_code == 422


# ============================================================================================== access =============
class TestAccess:
    def test_viewers_can_read_the_drilldown_but_not_compute(self, w):
        block, *_ = golden_world(w)
        compute(w, block["id"])
        viewer = make_user(w.db, "read_only")
        w.db.commit()
        h = {"X-User-Id": str(viewer.id)}
        assert w.client.get(f"/api/blocks/{block['id']}/drilldown", headers=h).status_code == 200
        assert w.client.post(f"/api/blocks/{block['id']}/compute", headers=h).status_code == 403
        assert w.client.post(f"/api/blocks/recompute?entity_id={w.eid}&tax_year_start=2026", headers=h).status_code == 403

    def test_login_is_required_and_unknown_blocks_are_404(self, w):
        assert w.client.get("/api/blocks/1/drilldown").status_code == 401
        assert w.client.post("/api/blocks/1/compute").status_code == 401
        assert drill(w, 999999).status_code == 404 and compute(w, 999999).status_code == 404

    def test_the_drilldown_alone_never_saves(self, w):
        block, *_ = golden_world(w)
        body = drill(w, block["id"]).json()
        assert body["in_sync"] is False and body["block"]["closing_wdv"] is None
        assert money(body["figures"]["closing_wdv"]) == D("4550000.00")
        assert w.get(f"/api/blocks/{block['id']}").json()["closing_wdv"] is None

    def test_computing_is_audited(self, w):
        from sqlalchemy import select
        from app.models import AuditLog
        block, *_ = golden_world(w)
        compute(w, block["id"])
        rows = w.db.scalars(select(AuditLog).where(AuditLog.table_name == "block", AuditLog.row_id == str(block["id"]),
                                                   AuditLog.action == "UPDATE")).all()
        assert rows and rows[-1].user_id == w.user.id and float(rows[-1].new_data["closing_wdv"]) == 4550000.0


class TestMoneyFormat:
    def test_every_amount_is_shown_to_exactly_two_decimal_places(self, w):
        import re
        block, *_ = golden_world(w)
        body = compute(w, block["id"]).json()
        for name, value in body["figures"].items():
            if name != "rate_pct":
                assert re.fullmatch(r"-?\d+\.\d{2}", value), (name, value)
        for line in body["additions"]:
            assert re.fullmatch(r"\d+\.\d{2}", line["cost"]) and re.fullmatch(r"\d+\.\d{2}", line["additional_current"])
        for key in ("additions_full", "additions_half", "deductions", "depreciation", "closing_wdv"):
            assert re.fullmatch(r"\d+\.\d{2}", body["block"][key]), key

    def test_the_book_schedule_amounts_are_shown_the_same_way(self, w):
        import re
        asset = new_asset(w, "FMT", bases=[basis_body("15", residual="50000.00")]).json()
        line = w.get(f"/api/assets/{asset['id']}/book-depreciation", params={"fy_start_year": 2026}).json()["bases"][0]["line"]
        for key in ("opening_wdv", "additions", "charge", "disposals", "closing_wdv", "opening_cost", "closing_accumulated"):
            assert re.fullmatch(r"\d+\.\d{2}", line[key]), (key, line[key])
