"""Freehold land: never depreciated, yet in the register, the reconciliation, revaluation and the title-deed disclosure."""
from __future__ import annotations

import datetime as dt
from decimal import Decimal as D

import pytest
from sqlalchemy import text

from app.adapters.trial_balance import LockedTrialBalance
from app.engines.book_depreciation import (
    AssetBookInput, BasisSpec, Capitalisation, Disposal, EngineError, ValueEvent, compute_book_schedule,
)
from tests.test_schema import fails
from tests.test_stage3 import basis_body, new_asset, w  # noqa: F401  (w is a fixture)
from tests.test_stage6_api import PERIOD_END, PERIOD_START, PPE, line, r, run  # noqa: F401  (r is a fixture)
from tests.test_stage10_value_and_title import NOT_OURS, balances, deed_report, event, findings_of, reval_report

ND = {"basis": "schedule_ii", "method": "not_depreciated", "residual": "0.00"}
ND_IND = ND | {"basis": "ind_as"}


@pytest.fixture
def land(w):
    return make_class(w).json()["id"]


def make_class(w, code="LAND", **over):
    return w.post("/api/asset-classes", {"entity_id": w.eid, "code": code, "name": "Freehold land", "asset_category": "ppe",
                                         "is_land": True} | over)


def plot(w, cls, code="LAND-1", cost="7000000.00", **over):
    body = {"entity_id": w.eid, "code": code, "description": "Factory plot", "asset_class_id": cls, "cost": cost,
            "acquired_on": "2026-04-20", "bases": [ND, ND_IND]} | over
    return w.post("/api/assets", body)


def land_line(w, asset, fy=2026, basis="schedule_ii"):
    bases = w.get(f"/api/assets/{asset['id']}/book-depreciation", params={"fy_start_year": fy}).json()["bases"]
    return next(b["line"] for b in bases if b["basis"] == basis)


# ================================================================================================= the engine =========
class TestEngine:
    def schedule(self, to=2060, **kw):
        asset = AssetBookInput(acquisition=Capitalisation(dt.date(2026, 4, 20), D(7000000)), **kw)
        return compute_book_schedule(BasisSpec("not_depreciated", None), asset, to_fy_year=to)

    def test_land_is_never_charged_however_long_it_is_held(self):
        years = self.schedule()
        assert all(y.charge == 0 for y in years) and years[-1].closing_wdv == D(7000000)
        assert all("AT_RESIDUAL_FLOOR" not in y.warnings for y in years)
        for y in years:
            balances(y)

    def test_improvement_revaluation_impairment_and_sale_move_the_carrying_amount(self):
        years = self.schedule(
            to=2029, improvements=(Capitalisation(dt.date(2027, 6, 1), D(500000)),),
            value_events=(ValueEvent("revalue", dt.date(2028, 4, 1), D(9000000), 1), ValueEvent("impair", dt.date(2028, 9, 1), D(1000000), 2)),
            disposal=Disposal(dt.date(2029, 7, 1), D(8500000)))
        for y in years:
            balances(y)
            assert y.charge == 0
        assert years[2].revaluation_change == D(1500000) and years[2].impairment == D(1000000) and years[2].closing_wdv == D(8000000)
        assert years[3].book_gain_loss == D(500000) and years[3].closing_wdv == 0

    def test_an_impairment_cannot_exceed_what_the_land_is_carried_at(self):
        with pytest.raises(EngineError, match="more than the carrying amount"):
            self.schedule(value_events=(ValueEvent("impair", dt.date(2027, 4, 1), D(7000001), 1),))


# ================================================================================================= the guard rails =====
class TestOnlyLandMayBeUndepreciated:
    def test_a_land_class_is_immovable_ppe_with_no_life_table_or_tax_block(self, w, land):
        cls = next(c for c in w.get("/api/asset-classes", params={"entity_id": w.eid}).json() if c["id"] == land)
        assert (cls["is_land"], cls["is_immovable"], cls["schedule_ii_class_code"], cls["block_class_code"]) == (True, True, None, None)
        assert make_class(w, "L2", asset_category="rou").status_code == 422
        assert make_class(w, "L3", schedule_ii_class_code="PM_GENERAL").status_code == 422
        assert make_class(w, "L4", block_class_code="PM_GENERAL").status_code == 422
        response = w.patch(f"/api/asset-classes/{land}", {"is_immovable": False})
        assert response.status_code == 409 and "always immovable" in response.json()["detail"]

    def test_a_machine_cannot_be_switched_off_from_depreciation(self, w):
        response = new_asset(w, bases=[ND])
        assert response.status_code == 422 and "freehold land" in response.json()["detail"]
        asset = new_asset(w, "M2", bases=[basis_body("15")]).json()
        assert w.put(f"/api/assets/{asset['id']}/bases/schedule_ii", ND).status_code == 422

    @pytest.mark.parametrize("over", [
        {"bases": [basis_body("15")]},
        {"bases": [ND | {"useful_life_years": "30"}]},
        {"bases": [ND | {"residual": "1.00"}]},
        {"bases": [ND | {"start_on": "2026-04-20"}]},
        {"is_additional_dep_eligible": True},
        {"shift_type": "double"},
        {"block_class_code": "PM_GENERAL"},
        {"component_state": "assessed_not_significant", "component_basis": "Nothing to separate here"},
        {"components": [{"code": "P", "description": "Part", "cost": "1.00", "bases": [ND, ND_IND]}]},
    ])
    def test_land_takes_none_of_the_things_that_only_depreciating_assets_have(self, w, land, over):
        assert plot(w, land, **over).status_code == 422

    def test_the_database_enforces_it_both_ways(self, w, land):
        asset = plot(w, land).json()
        machine = new_asset(w, bases=[basis_body("15")]).json()
        for sql in (f"UPDATE asset_basis SET method = 'straight_line', useful_life_years = 30 WHERE asset_id = {asset['id']}",
                    f"UPDATE asset_basis SET method = 'not_depreciated', useful_life_years = NULL, residual = 0 WHERE asset_id = {machine['id']}"):
            assert "land_basis" in fails(w.db, lambda: w.db.execute(text(sql)))
        shape = f"UPDATE asset_class SET is_immovable = false WHERE id = {land}"
        assert "land_shape" in fails(w.db, lambda: w.db.execute(text(shape)))


# ================================================================================================= in the app ==========
class TestLandInTheApp:
    def test_it_registers_without_a_life_and_shows_a_nil_charge_with_no_findings_but_the_title_deed(self, w, land):
        response = plot(w, land)
        assert response.status_code == 201, response.text
        body = response.json()
        assert {b["method"] for b in body["bases"]} == {"not_depreciated"} and body["block_class_code"] is None
        for basis in ("schedule_ii", "ind_as"):
            figures = land_line(w, body, basis=basis)
            assert figures["charge"] == "0.00" and figures["closing_wdv"] == "7000000.00"
        open_ones = w.get("/api/findings", params={"entity_id": w.eid, "status": "open"}).json()
        assert [f["finding_type"] for f in open_ones] == ["TITLE_DEED_NOT_ANSWERED"]
        book = w.get("/api/book-depreciation", params={"entity_id": w.eid, "fy_start_year": 2026}).json()
        assert book["assets_with_errors"] == 0

    def test_cut_over_land_keeps_its_brought_forward_figures(self, w, land):
        openings = [{"basis": b, "occurred_on": "2026-04-01", "amount": "5000000.00", "accumulated_depreciation": "0.00"}
                    for b in ("schedule_ii", "ind_as")]
        body = plot(w, land, cost="5000000.00", acquired_on="2015-01-01", opening_balances=openings).json()
        assert land_line(w, body, 2030)["closing_wdv"] == "5000000.00"

    def test_title_deed_disclosure_shows_the_books_value_with_no_fallback_note(self, w, land):
        body = plot(w, land).json()
        w.post(f"/api/assets/{body['id']}/title-deed", NOT_OURS)
        report = deed_report(w)
        assert report["properties"][0]["value_note"] is None and report["caro_rows"][0]["gross_carrying_value"] == "7000000.00"

    def test_land_can_be_revalued_and_enters_the_10_percent_test(self, w, land):
        body = plot(w, land).json()
        assert event(w, body, "revalue", "2027-04-01", "9000000.00").status_code == 201
        group = next(c for c in reval_report(w, 2027)["classes"] if c["class_code"] == "LAND")
        assert group["net_change"] == "2000000.00" and group["meets_threshold"] is True
        w.post(f"/api/assets/{body['id']}/title-deed", NOT_OURS)
        assert deed_report(w, 2027)["properties"][0]["gross_carrying_value"] == "9000000.00"
        assert findings_of(w, "CLASS_NOT_FULLY_REVALUED") == []

    def test_a_component_threshold_does_not_apply_to_land(self, w, land):
        plot(w, land)
        status = w.get("/api/component-status", params={"entity_id": w.eid}).json()
        assert status["rows"][0]["check"] == "not_applicable" and "LAND" not in status["not_configured_classes"]
        assert status["needs_assessment"] == 0
        policy = {"entity_id": w.eid, "asset_class_id": land, "effective_from": "2020-01-01", "cost_threshold": "1.00"}
        assert w.post("/api/component-policies", policy).status_code == 422
        asset_id = status["rows"][0]["asset_id"]
        assessment = {"state": "assessed_not_significant", "basis": "Nothing to separate in land"}
        assert w.post(f"/api/assets/{asset_id}/component-assessment", assessment).status_code == 422

    def test_land_is_not_reported_as_missing_from_a_tax_block(self, w, land):
        plot(w, land)
        body = w.post(f"/api/blocks/recompute?entity_id={w.eid}&tax_year_start=2026", {}).json()
        assert body["assets_without_block_class"] == [] and body["classes_without_block"] == {}

    def test_land_can_be_verified(self, w, land):
        body = plot(w, land).json()
        programme = w.post("/api/verification/programmes", {"entity_id": w.eid, "name": "P", "cycle_start": "2026-04-01",
                                                             "cycle_months": 12}).json()
        assert w.post(f"/api/verification/programmes/{programme['id']}/items", {"asset_ids": [body["id"]]}).status_code == 201


class TestReconciliation:
    def test_land_ties_to_its_cost_account_without_an_accumulated_depreciation_account(self, r):
        cls = make_class(r).json()["id"]
        plot(r, cls, put_to_use_on="2026-04-20")
        r.provider.add(_tb())
        mapping = {"entity_id": r.eid, "account_code": "1900", "role": "gross_block", "asset_class_id": cls}
        assert r.put("/api/ledger-mappings", mapping).status_code == 200
        body = run(r, basis="schedule_ii").json()
        lines = {l["line_item"]: l["status"] for g in body["by_class"] if g["class_code"] == "LAND" for l in g["lines"]}
        assert lines["gross_block"] == lines["accumulated_depreciation"] == lines["net_block"] == "matched", lines
        assert body["status"] == "clean", body


def _tb():
    return LockedTrialBalance(
        snapshot_ref="test:land", entity_ref="ACME", period_start=PERIOD_START, period_end=PERIOD_END,
        locked_at=dt.datetime(2027, 4, 20, tzinfo=dt.timezone.utc),
        lines=(line("1900", "Freehold land", PPE, D("7000000.00"), opening=D(0), debit=D("7000000.00"), credit=D(0)),))
