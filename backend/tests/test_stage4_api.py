"""Stage 4: the books depreciation API (engine results as served from real assets and events)."""
from __future__ import annotations

import datetime as dt
from decimal import Decimal as D

import pytest
from sqlalchemy import text

from app.models import AssetEvent
from app.money import round_money
from tests.conftest import make_user
from tests.test_stage3 import basis_body, new_asset, w  # noqa: F401  (w is a fixture)


def schedule(w, asset_id, year=2026, **params):
    return w.get(f"/api/assets/{asset_id}/book-depreciation", params={"fy_start_year": year, **params})


def line_of(w, asset_id, basis="schedule_ii", year=2026):
    body = schedule(w, asset_id, year, basis=basis).json()
    return body["bases"][0]["line"]


def ind_as(life="10", **over):
    return basis_body(life, basis="ind_as", **over)


# ================================================================================================= one asset =======
class TestSingleAsset:
    def test_a_new_asset_for_its_first_year(self, w):
        asset = new_asset(w, bases=[basis_body("15", residual="50000.00")]).json()
        response = schedule(w, asset["id"])
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["fy_label"] == "2026-27" and body["asset_code"] == "PM-001"
        line = body["bases"][0]["line"]
        assert body["bases"][0]["basis"] == "schedule_ii" and body["bases"][0]["method"] == "straight_line"
        assert line["opening_wdv"] == "0.00" or D(line["opening_wdv"]) == 0
        assert D(line["additions"]) == D("1000000.00")
        assert D(line["charge"]) == D("56566.21")  # 326 active days of 365 (10 May to 31 March)
        assert D(line["disposals"]) == 0 and line["book_gain_loss"] is None
        assert D(line["closing_wdv"]) == D("943433.79")
        assert line["warnings"] == []

    def test_amounts_are_strings_to_the_paisa(self, w):
        asset = new_asset(w, bases=[basis_body("15", residual="50000.00")]).json()
        line = line_of(w, asset["id"])
        assert isinstance(line["charge"], str) and line["charge"] == "56566.21"

    def test_two_bases_are_computed_side_by_side(self, w):
        asset = new_asset(w, bases=[basis_body("15", residual="50000.00"),
                                    ind_as("10", method="written_down", residual="50000.00")]).json()
        bases = schedule(w, asset["id"]).json()["bases"]
        assert [b["basis"] for b in bases] == ["ind_as", "schedule_ii"]
        charges = {b["basis"]: D(b["line"]["charge"]) for b in bases}
        assert charges["schedule_ii"] == D("56566.21") and charges["ind_as"] > charges["schedule_ii"]
        only = schedule(w, asset["id"], basis="ind_as").json()["bases"]
        assert len(only) == 1 and only[0]["method"] == "written_down"

    def test_history_lists_every_year_up_to_the_one_asked_for(self, w):
        asset = new_asset(w, bases=[basis_body("15", residual="50000.00")]).json()
        body = schedule(w, asset["id"], 2028, history="true").json()
        history = body["bases"][0]["history"]
        assert [l["fy_label"] for l in history] == ["2026-27", "2027-28", "2028-29"]
        assert body["bases"][0]["line"]["fy_label"] == "2028-29"
        assert D(history[1]["opening_wdv"]) == D(history[0]["closing_wdv"])
        assert D(history[1]["charge"]) == D("63333.33")  # a full year, in a 366-day year too

    def test_the_year_before_the_asset_existed_is_empty(self, w):
        asset = new_asset(w, bases=[basis_body("15")]).json()
        line = line_of(w, asset["id"], year=2025)
        assert D(line["charge"]) == 0 and "BEFORE_FIRST_EVENT" in line["warnings"]

    def test_an_asset_without_any_capitalisation_gives_a_zero_line(self, w):
        asset = new_asset(w, "BARE", acquired_on=None, put_to_use_on=None, bases=[basis_body("15")]).json()
        line = line_of(w, asset["id"])
        assert D(line["closing_wdv"]) == 0 and "NOTHING_CAPITALISED" in line["warnings"]

    def test_correcting_the_commissioning_date_changes_the_charge(self, w):
        asset = new_asset(w, bases=[basis_body("15", residual="50000.00")]).json()
        assert D(line_of(w, asset["id"])["charge"]) == D("56566.21")
        commission = next(e for e in w.get(f"/api/assets/{asset['id']}/events").json() if e["event_type"] == "commission")
        w.post(f"/api/events/{commission['id']}/correct", {"occurred_on": "2026-12-15", "correction_reason": "Date confirmed in March"})
        expected = round_money(D(950000) / D(15) * D(107) / D(365))  # 15 Dec to 31 Mar = 17+31+28+31 = 107 days
        assert D(line_of(w, asset["id"])["charge"]) == expected

    def test_a_basis_without_a_useful_life_is_refused_with_a_clear_message(self, w):
        asset = new_asset(w, bases=[{"basis": "schedule_ii", "method": "straight_line"}]).json()
        response = schedule(w, asset["id"])
        assert response.status_code == 422 and "useful life is required" in response.json()["detail"]

    def test_wdv_with_no_residual_is_refused(self, w):
        asset = new_asset(w, bases=[basis_body("10", method="written_down", residual="0.00")]).json()
        response = schedule(w, asset["id"])
        assert response.status_code == 422 and "residual value above zero" in response.json()["detail"]

    def test_unknown_asset_and_bad_year(self, w):
        assert schedule(w, 999999).status_code == 404
        asset = new_asset(w, bases=[basis_body("15")]).json()
        assert schedule(w, asset["id"], 1800).status_code == 422
        assert w.get(f"/api/assets/{asset['id']}/book-depreciation").status_code == 422  # year is required
        assert schedule(w, asset["id"], basis="nonsense").status_code == 422

    def test_login_is_required_and_viewers_may_read(self, w):
        asset = new_asset(w, bases=[basis_body("15")]).json()
        assert w.client.get(f"/api/assets/{asset['id']}/book-depreciation", params={"fy_start_year": 2026}).status_code == 401
        viewer = make_user(w.db, "read_only")
        w.db.commit()
        ok = w.client.get(f"/api/assets/{asset['id']}/book-depreciation", params={"fy_start_year": 2026},
                          headers={"X-User-Id": str(viewer.id)})
        assert ok.status_code == 200

    def test_events_the_engine_does_not_model_are_flagged_not_silently_ignored(self, w):
        asset = new_asset(w, bases=[basis_body("15")]).json()
        # Since Stage 16 a transfer needs its new location and changes no figure. One recorded before then, without a
        # location, is still flagged.
        w.db.add(AssetEvent(entity_id=w.eid, asset_id=asset["id"], event_type="transfer", occurred_on=dt.date(2026, 9, 1),
                            amount=D(0), tax_adjustment=D(0), consideration=D(0)))
        w.db.commit()
        warnings = line_of(w, asset["id"])["warnings"]
        assert any(x.startswith("EVENT_NOT_MODELLED:transfer:") for x in warnings)

    def test_entities_with_another_depreciation_convention_are_refused_for_now(self, w):
        asset = new_asset(w, bases=[basis_body("15")]).json()
        w.db.execute(text("UPDATE entity SET depreciation_convention = 'monthly' WHERE id = :e"), {"e": w.eid})
        w.db.flush()
        response = schedule(w, asset["id"])
        assert response.status_code == 422 and "not implemented yet" in response.json()["detail"]


# ================================================================================================= cut-over =========
class TestCutOverAssets:
    def _boiler(self, w, **over):
        return new_asset(w, "OLD-1", acquired_on="2019-06-01", put_to_use_on="2019-07-15", cost="500000.00",
                         opening_balances=[
                             {"basis": "schedule_ii", "occurred_on": "2026-04-01", "amount": "500000.00",
                              "accumulated_depreciation": "240000.00"},
                             {"basis": "ind_as", "occurred_on": "2026-04-01", "amount": "500000.00",
                              "accumulated_depreciation": "255000.00"}],
                         bases=[basis_body("15"), ind_as("15")], **over)

    def test_current_year_charge_starts_from_the_recorded_opening_balances(self, w):
        asset = self._boiler(w).json()
        bases = {b["basis"]: b["line"] for b in schedule(w, asset["id"]).json()["bases"]}
        sch = bases["schedule_ii"]
        assert (D(sch["opening_cost"]), D(sch["opening_accumulated"]), D(sch["opening_wdv"])) == (D(500000), D(240000), D(260000))
        assert D(sch["additions"]) == 0 and D(sch["charge"]) == D("33333.33") and D(sch["closing_wdv"]) == D("226666.67")
        assert D(bases["ind_as"]["opening_wdv"]) == D(245000) and D(bases["ind_as"]["closing_wdv"]) == D("211666.67")

    def test_a_cut_over_asset_with_a_basis_that_has_no_opening_balance_is_flagged(self, w):
        asset = new_asset(w, "OLD-2", opening_balances=[
            {"basis": "schedule_ii", "occurred_on": "2026-04-01", "amount": "100000.00", "accumulated_depreciation": "10000.00"}],
            bases=[basis_body("10"), ind_as("10")]).json()
        by_basis = {b["basis"]: b["line"] for b in schedule(w, asset["id"]).json()["bases"]}
        assert "NO_OPENING_FOR_BASIS" in by_basis["ind_as"]["warnings"] and D(by_basis["ind_as"]["charge"]) == 0
        assert D(by_basis["schedule_ii"]["charge"]) == D("10000.00")  # 1,00,000 over 10 years

    def test_an_opening_balance_must_sit_on_the_first_day_of_a_financial_year(self, w):
        asset = new_asset(w, "OLD-3", opening_balances=[
            {"basis": "schedule_ii", "occurred_on": "2026-07-01", "amount": "100000.00", "accumulated_depreciation": "10000.00"}],
            bases=[basis_body("10")]).json()
        response = schedule(w, asset["id"])
        assert response.status_code == 422 and "first day of a financial year" in response.json()["detail"]

    def test_the_residual_floor_limits_a_cut_over_charge(self, w):
        asset = new_asset(w, "OLD-4", opening_balances=[
            {"basis": "schedule_ii", "occurred_on": "2026-04-01", "amount": "100000.00", "accumulated_depreciation": "94000.00"}],
            cost="100000.00", bases=[basis_body("10", residual="5000.00")]).json()
        line = line_of(w, asset["id"])
        assert D(line["charge"]) == D("1000.00") and D(line["closing_wdv"]) == D("5000.00")


# ================================================================================================= improvements =====
class TestImprovements:
    def test_an_improvement_is_added_and_depreciated_over_the_remaining_life(self, w):
        asset = new_asset(w, cost="1200000.00", acquired_on="2026-04-01", put_to_use_on="2026-04-01",
                          bases=[basis_body("12")]).json()
        w.post(f"/api/assets/{asset['id']}/events", {"event_type": "improve", "occurred_on": "2027-10-01", "amount": "60000.00"})
        line = line_of(w, asset["id"], year=2027)
        remaining = D(12) - D(548) / D("365.25")
        expected = D("100000.00") + round_money(D(60000) / remaining * D(183) / D(366))
        assert D(line["additions"]) == D("60000.00") and D(line["charge"]) == expected
        assert D(line["closing_cost"]) == D("1260000.00")


# ================================================================================================= disposals ========
class TestDisposals:
    def _sold(self, w, consideration="300000.00", code="OLD-D"):
        asset = new_asset(w, code, cost="400000.00", opening_balances=[
            {"basis": "schedule_ii", "occurred_on": "2026-04-01", "amount": "400000.00", "accumulated_depreciation": "180000.00"}],
            bases=[basis_body("10", residual="220000.00")]).json()
        body = {"event_type": "dispose", "occurred_on": "2026-08-15"}
        if consideration:
            body["consideration"] = consideration
        assert w.post(f"/api/assets/{asset['id']}/events", body).status_code == 201
        return asset

    def test_acceptance_test_2_books_recognise_their_own_gain(self, w):
        """Carrying amount 2,20,000, sold for 3,00,000: the books show a gain of 80,000 (the tax side is Stage 5)."""
        asset = self._sold(w)
        line = line_of(w, asset["id"])
        assert D(line["disposals"]) == D("220000.00") and D(line["consideration"]) == D("300000.00")
        assert line["book_gain_loss"] == "80000.00"
        assert D(line["closing_wdv"]) == 0 and D(line["closing_cost"]) == 0

    def test_a_loss_on_disposal(self, w):
        asset = new_asset(w, "LOSS", cost="1000000.00", acquired_on="2026-04-01", put_to_use_on="2026-04-01",
                          bases=[basis_body("10")]).json()
        w.post(f"/api/assets/{asset['id']}/events", {"event_type": "dispose", "occurred_on": "2026-09-30", "consideration": "900000.00"})
        line = line_of(w, asset["id"])
        assert D(line["charge"]) == D("50136.99") and D(line["disposals"]) == D("949863.01")
        assert line["book_gain_loss"] == "-49863.01"

    def test_the_years_after_a_disposal_are_empty(self, w):
        asset = self._sold(w)
        line = line_of(w, asset["id"], year=2027)
        assert D(line["closing_wdv"]) == 0 and "DISPOSED_EARLIER" in line["warnings"]

    def test_the_disposals_list_shows_carrying_amount_and_result(self, w):
        self._sold(w, code="D-1")
        self._sold(w, consideration="100000.00", code="D-2")
        listed = w.get("/api/book-depreciation/disposals", params={"entity_id": w.eid, "fy_start_year": 2026}).json()
        by_code = {d["asset_code"]: d for d in listed}
        assert by_code["D-1"]["result"] == "gain" and by_code["D-1"]["book_gain_loss"] == "80000.00"
        assert by_code["D-2"]["result"] == "loss" and by_code["D-2"]["book_gain_loss"] == "-120000.00"
        assert by_code["D-1"]["carrying_amount"] == "220000.00" and by_code["D-1"]["disposal_date"] == "2026-08-15"
        assert w.get("/api/book-depreciation/disposals", params={"entity_id": w.eid, "fy_start_year": 2027}).json() == []

    def test_a_disposal_without_consideration_has_an_unknown_result(self, w):
        self._sold(w, consideration=None, code="D-3")
        listed = w.get("/api/book-depreciation/disposals", params={"entity_id": w.eid, "fy_start_year": 2026}).json()
        assert listed[0]["result"] == "unknown" and listed[0]["book_gain_loss"] is None


# ================================================================================================= shift ============
class TestShiftMultipliers:
    def _shifted(self, w, shift, cls=None, code="SH-1", sch_code=None):
        return new_asset(w, code, cost="1200000.00", acquired_on="2026-04-01", put_to_use_on="2026-04-01", shift_type=shift,
                         **({"asset_class_id": cls} if cls else {}), **({"schedule_ii_class_code": sch_code} if sch_code else {}),
                         bases=[basis_body("12"), ind_as("12")]).json()

    @pytest.mark.parametrize("shift, charge, multiplier", [("single", "100000.00", "1.0"), ("double", "150000.00", "1.5"),
                                                           ("triple", "200000.00", "2.0")])
    def test_plant_and_machinery_gets_the_multiplier_on_the_schedule_ii_basis_only(self, w, shift, charge, multiplier):
        asset = self._shifted(w, shift, code=f"SH-{shift}")
        # the Schedule II life for PM_GENERAL is 15 years, so a life of 12 raises a (separate) finding but still computes
        by_basis = {b["basis"]: b for b in schedule(w, asset["id"]).json()["bases"]}
        assert D(by_basis["schedule_ii"]["line"]["charge"]) == D(charge) and D(by_basis["schedule_ii"]["shift_multiplier"]) == D(multiplier)
        assert D(by_basis["ind_as"]["line"]["charge"]) == D("100000.00") and D(by_basis["ind_as"]["shift_multiplier"]) == 1

    def test_classes_with_no_extra_shift_depreciation_are_not_multiplied(self, w):
        furniture = w.post("/api/asset-classes", {"entity_id": w.eid, "code": "FUR", "name": "Furniture", "asset_category": "ppe",
                                                  "schedule_ii_class_code": "FURNITURE", "block_class_code": "FURNITURE"}).json()
        asset = self._shifted(w, "triple", cls=furniture["id"], code="FUR-1")
        by_basis = {b["basis"]: b for b in schedule(w, asset["id"]).json()["bases"]}
        assert D(by_basis["schedule_ii"]["shift_multiplier"]) == 1
        assert "SHIFT_NOT_APPLICABLE:triple" in by_basis["schedule_ii"]["line"]["warnings"]
        assert D(by_basis["schedule_ii"]["line"]["charge"]) == D("100000.00")

    def test_the_shift_type_is_reported_back(self, w):
        asset = self._shifted(w, "double")
        assert schedule(w, asset["id"]).json()["bases"][0]["shift_type"] == "double"


# ================================================================================================= whole entity =====
class TestEntitySchedule:
    def _fleet(self, w):
        new_asset(w, "A-1", cost="1000000.00", bases=[basis_body("15", residual="50000.00")])  # in use 10 May 2026
        new_asset(w, "A-2", cost="2000000.00", acquired_on="2026-04-01", put_to_use_on="2026-04-01",
                  bases=[basis_body("15", residual="100000.00"), ind_as("10", residual="100000.00")])
        new_asset(w, "SW-1", asset_class_id=w.ia, cost="300000.00", acquired_on="2026-07-01", put_to_use_on="2026-07-01",
                  bases=[basis_body("3")])
        sold = new_asset(w, "OLD-S", cost="400000.00", opening_balances=[
            {"basis": "schedule_ii", "occurred_on": "2026-04-01", "amount": "400000.00", "accumulated_depreciation": "180000.00"}],
            bases=[basis_body("10", residual="220000.00")]).json()
        w.post(f"/api/assets/{sold['id']}/events", {"event_type": "dispose", "occurred_on": "2026-08-15", "consideration": "300000.00"})

    def test_rows_and_totals_per_basis(self, w):
        self._fleet(w)
        body = w.get("/api/book-depreciation", params={"entity_id": w.eid, "fy_start_year": 2026}).json()
        assert body["fy_label"] == "2026-27" and body["assets_with_errors"] == 0
        assert len(body["rows"]) == 5  # A-1, A-2 (two bases), SW-1, OLD-S
        totals = {t["basis"]: t for t in body["totals"]}
        sch = totals["schedule_ii"]
        rows = [r for r in body["rows"] if r["basis"] == "schedule_ii"]
        assert sch["assets"] == len(rows) == 4
        for name in ("opening_wdv", "additions", "charge", "disposals", "closing_wdv", "book_gain_loss"):
            expected = sum((D(r["line"][name]) for r in rows if r["line"][name] is not None), D(0))
            assert D(sch[name]) == expected, name
        assert D(sch["book_gain_loss"]) == D("80000.00")
        assert D(sch["opening_wdv"]) + D(sch["additions"]) - D(sch["charge"]) - D(sch["disposals"]) == D(sch["closing_wdv"])
        assert totals["ind_as"]["assets"] == 1

    def test_totals_are_also_given_per_asset_class(self, w):
        self._fleet(w)
        sch = next(t for t in w.get("/api/book-depreciation", params={"entity_id": w.eid, "fy_start_year": 2026}).json()["totals"]
                   if t["basis"] == "schedule_ii")
        classes = {c["asset_class_code"]: c for c in sch["by_class"]}
        assert set(classes) == {"PM", "SW"} and classes["SW"]["assets"] == 1
        assert sum(D(c["charge"]) for c in classes.values()) == D(sch["charge"])

    def test_the_basis_filter_applies_to_the_whole_entity(self, w):
        self._fleet(w)
        body = w.get("/api/book-depreciation", params={"entity_id": w.eid, "fy_start_year": 2026, "basis": "ind_as"}).json()
        assert [t["basis"] for t in body["totals"]] == ["ind_as"] and len(body["rows"]) == 1

    def test_one_broken_asset_is_listed_with_its_error_and_does_not_hide_the_rest(self, w):
        new_asset(w, "GOOD", bases=[basis_body("15")])
        new_asset(w, "BAD", bases=[{"basis": "schedule_ii", "method": "straight_line"}])  # no useful life
        body = w.get("/api/book-depreciation", params={"entity_id": w.eid, "fy_start_year": 2026}).json()
        assert body["assets_with_errors"] == 1
        bad = next(r for r in body["rows"] if r["asset_code"] == "BAD")
        assert "useful life is required" in bad["error"] and bad["line"] is None
        assert body["totals"][0]["assets"] == 1

    def test_an_entity_with_no_assets_gives_empty_totals(self, w):
        body = w.get("/api/book-depreciation", params={"entity_id": w.eid, "fy_start_year": 2026}).json()
        assert body["totals"] == [] and body["rows"] == []

    def test_unknown_entity_is_404_and_login_is_required(self, w):
        assert w.get("/api/book-depreciation", params={"entity_id": 999999, "fy_start_year": 2026}).status_code == 404
        assert w.client.get("/api/book-depreciation", params={"entity_id": w.eid, "fy_start_year": 2026}).status_code == 401
