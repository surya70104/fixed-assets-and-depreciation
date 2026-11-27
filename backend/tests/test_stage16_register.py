"""Stage 16: transfers, the AS 10 yearly review, and splitting an asset into components after it was entered."""
from __future__ import annotations

import datetime as dt
from decimal import Decimal as D

import pytest

from app.engines.book_depreciation import (
    AssetBookInput, BasisSpec, Capitalisation, Disposal, EngineError, Split, ValueEvent, compute_book_schedule,
)
from app.money import round_money
from tests.test_stage3 import basis_body, new_asset, w  # noqa: F401  (w is a fixture)

FIGURES = ("opening_cost", "opening_accumulated", "opening_wdv", "additions", "disposals", "disposal_cost", "disposal_accumulated", "charge",
           "closing_cost", "closing_accumulated", "closing_wdv")


def line(w, asset_id, year, basis="schedule_ii"):
    response = w.get(f"/api/assets/{asset_id}/book-depreciation", params={"fy_start_year": year, "basis": basis})
    assert response.status_code == 200, response.text
    return response.json()["bases"][0]["line"]


def events(w, asset_id):
    return w.get(f"/api/assets/{asset_id}/events").json()


def move(w, asset_id, to, on="2026-09-01", **over):
    return w.post(f"/api/assets/{asset_id}/events", {"event_type": "transfer", "occurred_on": on, "to_location": to} | over)


# ================================================================================================= transfers ========
class TestTransfers:
    def test_the_register_follows_the_latest_transfer_and_keeps_the_history(self, w):
        asset = new_asset(w, bases=[basis_body("15")], location="Plant 1").json()
        before = line(w, asset["id"], 2026)
        first = move(w, asset["id"], "Plant 2")
        assert first.status_code == 201, first.text
        assert (first.json()["from_location"], first.json()["to_location"]) == ("Plant 1", "Plant 2")
        assert move(w, asset["id"], "Warehouse", "2026-10-01").status_code == 201
        assert w.get(f"/api/assets/{asset['id']}").json()["location"] == "Warehouse"
        history = [(e["from_location"], e["to_location"]) for e in events(w, asset["id"]) if e["event_type"] == "transfer"]
        assert history == [("Plant 1", "Plant 2"), ("Plant 2", "Warehouse")]
        after = line(w, asset["id"], 2026)
        assert [after[k] for k in FIGURES] == [before[k] for k in FIGURES] and after["warnings"] == []

    def test_only_the_latest_transfer_can_be_corrected_and_the_location_follows(self, w):
        asset = new_asset(w, location="Plant 1").json()
        one = move(w, asset["id"], "Plant 2").json()
        two = move(w, asset["id"], "Warehouse", "2026-10-01").json()
        reason = {"correction_reason": "Wrong bay was entered"}
        assert w.post(f"/api/events/{one['id']}/correct", {"to_location": "Plant 9"} | reason).status_code == 409
        fixed = w.post(f"/api/events/{two['id']}/correct", {"to_location": "Warehouse B"} | reason)
        assert fixed.status_code == 201, fixed.text
        assert fixed.json()["from_location"] == "Plant 2"
        assert w.get(f"/api/assets/{asset['id']}").json()["location"] == "Warehouse B"

    @pytest.mark.parametrize("body, needle", [
        ({"to_location": "   "}, "needs the location"),
        ({"to_location": "plant 1"}, "already shows"),
        ({"to_location": "Plant 2", "amount": "5.00"}, "no amount"),
        ({"to_location": "Plant 2", "consideration": "5.00"}, "no amount"),
        ({"to_location": "Plant 2", "occurred_on": "2099-01-01"}, "future"),
        ({"to_location": "Plant 2", "occurred_on": "2026-04-01"}, "only acquired"),
    ])
    def test_a_transfer_that_makes_no_sense_is_refused(self, w, body, needle):
        asset = new_asset(w, location="Plant 1").json()
        response = w.post(f"/api/assets/{asset['id']}/events", {"event_type": "transfer", "occurred_on": "2026-09-01"} | body)
        assert response.status_code == 422 and needle in response.json()["detail"]
        assert w.get(f"/api/assets/{asset['id']}").json()["location"] == "Plant 1"

    def test_transfers_are_entered_in_order_and_to_location_belongs_to_transfers(self, w):
        asset = new_asset(w, location="Plant 1").json()
        assert move(w, asset["id"], "Plant 2", "2026-10-01").status_code == 201
        assert "in the order" in move(w, asset["id"], "Plant 3", "2026-09-01").json()["detail"]
        other = w.post(f"/api/assets/{asset['id']}/events",
                       {"event_type": "improve", "occurred_on": "2026-10-02", "amount": "1.00", "to_location": "Plant 3"})
        assert other.status_code == 422

    def test_a_location_never_recorded_can_be_filled_in_but_not_overwritten(self, w):
        asset = new_asset(w, quantity=None).json()
        assert asset["quantity"] is None and asset["location"] is None
        url = f"/api/assets/{asset['id']}/particulars"
        assert w.patch(url, {}).status_code == 422
        done = w.patch(url, {"quantity": "3", "location": "Yard"})
        assert done.status_code == 200, done.text
        assert D(done.json()["quantity"]) == 3 and done.json()["location"] == "Yard"
        assert w.patch(url, {"location": "Elsewhere"}).status_code == 409
        assert w.patch(url, {"cost": "1.00"}).status_code == 422

    @pytest.mark.parametrize("quantity", ["0.000000001", "0.0001", "0", "-2"])
    def test_a_quantity_that_would_be_stored_as_nothing_is_refused(self, w, quantity):
        asset = new_asset(w, quantity=None).json()
        assert w.patch(f"/api/assets/{asset['id']}/particulars", {"quantity": quantity}).status_code == 422
        assert new_asset(w, "PM-002", quantity=quantity).status_code == 422


def test_a_useful_life_that_would_be_stored_as_nothing_is_refused(w):
    assert new_asset(w, bases=[basis_body("0.001")]).status_code == 422


# ================================================================================================= AS 10 review =====
def test_an_as_company_reviews_its_schedule_ii_basis_every_year(w):
    entity = w.post("/api/entities", {"code": "ASCO", "name": "AS Co", "framework": "as"}).json()
    cls = w.post("/api/asset-classes", {"entity_id": entity["id"], "code": "PM", "name": "Plant", "asset_category": "ppe",
                                        "schedule_ii_class_code": "PM_GENERAL"}).json()
    asset = w.post("/api/assets", {"entity_id": entity["id"], "code": "A-1", "description": "Press", "asset_class_id": cls["id"],
                                   "cost": "100000.00", "acquired_on": "2026-04-01", "put_to_use_on": "2026-04-01",
                                   "bases": [basis_body("15")]}).json()
    report = w.get("/api/basis-reviews", params={"entity_id": entity["id"], "fy_start_year": 2026})
    assert report.status_code == 200, report.text
    assert report.json()["basis"] == "schedule_ii"
    assert [r["asset_id"] for r in report.json()["rows"]] == [asset["id"]]
    ind_as = w.get("/api/basis-reviews", params={"entity_id": w.eid, "fy_start_year": 2026}).json()
    assert ind_as["basis"] == "ind_as"


# ================================================================================================= split: the engine ==
def spec(method="straight_line", life="10", residual="5000"):
    return BasisSpec(method, D(life), D(residual))


def lines_of(item, method="straight_line", to=2035, life="10", residual="5000"):
    return {x.fy_start_year: x for x in compute_book_schedule(spec(method, life, residual), item, to_fy_year=to)}


def pieces(whole: AssetBookInput, method: str, on: dt.date, share: D):
    at = lines_of(whole, method)[on.year]
    cost, acc = round_money(at.opening_cost * share), round_money(at.opening_accumulated * share)
    parent = AssetBookInput(**{**whole.__dict__, "splits": (Split(on, cost, acc),)})
    part = AssetBookInput(**{**whole.__dict__, "splits": (Split(on, cost, acc, keep=True),)})
    return parent, part


@pytest.mark.parametrize("method", ["straight_line", "written_down"])
@pytest.mark.parametrize("share", [D("0.3"), D(1) / D(7)])
def test_the_asset_and_its_part_add_back_to_the_whole(method, share):
    whole = AssetBookInput(
        acquisition=Capitalisation(dt.date(2024, 7, 10), D("1000001.01")), in_service_on=dt.date(2024, 7, 10),
        improvements=(Capitalisation(dt.date(2025, 6, 1), D("99999.99")),),
        value_events=(ValueEvent("revalue", dt.date(2025, 3, 31), D("1100000")),))
    on = dt.date(2027, 4, 1)
    parent, part = pieces(whole, method, on, share)
    a, b, c = lines_of(whole, method), lines_of(parent, method), lines_of(part, method)
    assert a[2027].opening_cost == b[2027].opening_cost + c[2027].opening_cost  # exact on the day of the split
    assert a[2027].opening_accumulated == b[2027].opening_accumulated + c[2027].opening_accumulated
    for year, line_ in a.items():
        if year < 2027:
            assert b[year] == line_  # earlier years never change
            assert c[year].closing_cost == 0 and "NOT_YET_SPLIT" in c[year].warnings
        else:
            for name in FIGURES:
                together = getattr(b[year], name) + getattr(c[year], name)
                drift = D("0.01") * (year - 2027 + 1)  # each side rounds its own yearly charge: at most a paisa a year
                assert abs(together - getattr(line_, name)) <= drift, (year, name)


def test_a_part_can_be_disposed_of_without_touching_the_rest():
    whole = AssetBookInput(acquisition=Capitalisation(dt.date(2024, 4, 1), D("100000")), in_service_on=dt.date(2024, 4, 1))
    parent, part = pieces(whole, "straight_line", dt.date(2026, 4, 1), D("0.25"))
    sold = AssetBookInput(**{**part.__dict__, "disposal": Disposal(dt.date(2027, 4, 1), D("20000"))})
    assert lines_of(sold)[2027].closing_cost == 0
    assert lines_of(parent)[2027].closing_cost == D("75000.00")


def test_a_split_must_start_a_financial_year_and_cannot_take_more_than_there_is():
    item = AssetBookInput(acquisition=Capitalisation(dt.date(2024, 4, 1), D("1000")), in_service_on=dt.date(2024, 4, 1))
    with pytest.raises(EngineError, match="first day"):
        lines_of(AssetBookInput(**{**item.__dict__, "splits": (Split(dt.date(2026, 5, 1), D("10"), D("1")),)}))
    with pytest.raises(EngineError, match="takes more"):
        lines_of(AssetBookInput(**{**item.__dict__, "splits": (Split(dt.date(2026, 4, 1), D("2000"), D("1")),)}))


# ================================================================================================= split: the API ====
OLD = {"acquired_on": "2023-04-01", "put_to_use_on": "2023-04-01"}
SPLIT_ON = "2026-04-01"


def old_asset(w, code="PM-OLD", **over):
    response = new_asset(w, code, bases=[basis_body("15", residual="50000.00"),
                                         basis_body("12", basis="ind_as", residual="40000.00",
                                                    life_justification="Management estimate of the useful life")],
                         location="Plant 1", **(OLD | over))
    assert response.status_code == 201, response.text
    return response.json()


def split(w, asset_id, parts=None, **over):
    body = {"split_on": SPLIT_ON, "reason": "Engine is significant; cost from the supplier's break-up",
            "parts": parts or [{"code": "PM-ENG", "description": "Engine", "cost": "300000.00"}]} | over
    return w.post(f"/api/assets/{asset_id}/split", body)


def totals(w, ids, year, basis):
    found = [line(w, i, year, basis) for i in ids]
    return {k: sum((D(x[k]) for x in found), D(0)) for k in FIGURES}


class TestSplitApi:
    def test_cost_accumulated_depreciation_and_net_block_are_unchanged(self, w):
        asset = old_asset(w)
        before = {(b, y): line(w, asset["id"], y, b) for b in ("schedule_ii", "ind_as") for y in (2023, 2024, 2025, 2026, 2030)}
        response = split(w, asset["id"])
        assert response.status_code == 201, response.text
        body = response.json()
        parent, part = body["asset"], body["parts"][0]
        assert D(parent["cost"]) + D(part["cost"]) == D("1000000.00")
        assert part["is_component"] and part["parent_asset_id"] == asset["id"] and part["split_on"] == SPLIT_ON
        assert parent["component_state"] == "componentised" and part["location"] == "Plant 1"
        assert events(w, part["id"]) == []  # no purchase of its own: nothing new for tax
        ids = [asset["id"], part["id"]]
        for basis in ("schedule_ii", "ind_as"):
            now = totals(w, ids, 2026, basis)
            for key in ("opening_cost", "opening_accumulated", "opening_wdv"):
                assert now[key] == D(before[basis, 2026][key]), (basis, key)  # exact, to the paisa
            for year in (2026, 2030):
                joined = totals(w, ids, year, basis)
                for key in FIGURES:
                    assert abs(joined[key] - D(before[basis, year][key])) <= D("0.02"), (basis, year, key)
            for year in (2023, 2024, 2025):
                kept = line(w, asset["id"], year, basis)
                assert [kept[k] for k in FIGURES] == [before[basis, year][k] for k in FIGURES]
                assert "NOT_YET_SPLIT" in line(w, part["id"], year, basis)["warnings"]
        rows = w.get(f"/api/assets/{asset['id']}/splits").json()
        assert [(r["basis"], D(r["register_cost"])) for r in rows] == [("ind_as", D("300000")), ("schedule_ii", D("300000"))]
        residuals = {b["basis"]: D(b["residual"]) for b in parent["bases"]}
        for b in part["bases"]:
            assert residuals[b["basis"]] + D(b["residual"]) == {"schedule_ii": D("50000"), "ind_as": D("40000")}[b["basis"]]

    def test_a_part_may_have_its_own_useful_life_from_the_split_on(self, w):
        asset = old_asset(w)
        before = line(w, asset["id"], 2026)
        response = split(w, asset["id"], parts=[{
            "code": "PM-ENG", "description": "Engine", "cost": "300000.00",
            "lives": [{"basis": "schedule_ii", "useful_life_years": "8", "justification": "Engine wears out sooner, per OEM"}]}])
        assert response.status_code == 201, response.text
        part = response.json()["parts"][0]
        own = line(w, part["id"], 2026)
        # 3 of 8 years are used, so the net amount above residual is spread over the 5 that remain
        residual = next(D(b["residual"]) for b in part["bases"] if b["basis"] == "schedule_ii")
        assert abs(D(own["charge"]) - round_money((D(own["opening_wdv"]) - residual) / 5)) <= D("1.00")
        assert totals(w, [asset["id"], part["id"]], 2026, "schedule_ii")["opening_wdv"] == D(before["opening_wdv"])

    def test_two_parts_then_a_later_split(self, w):
        asset = old_asset(w)
        whole = {y: line(w, asset["id"], y) for y in (2025, 2026)}
        first = split(w, asset["id"], split_on="2025-04-01",
                      parts=[{"code": "P1", "description": "Motor", "cost": "100000.00"},
                             {"code": "P2", "description": "Frame", "cost": "200000.00"}])
        assert first.status_code == 201, first.text
        second = split(w, asset["id"], parts=[{"code": "P3", "description": "Panel", "cost": "50000.00"}])
        assert second.status_code == 201, second.text
        ids = [asset["id"]] + [p["id"] for p in first.json()["parts"] + second.json()["parts"]]
        for year in (2025, 2026):
            joined = totals(w, ids, year, "schedule_ii")
            for key in FIGURES:
                assert abs(joined[key] - D(whole[year][key])) <= D("0.03"), (year, key)
        assert D(w.get(f"/api/assets/{asset['id']}").json()["cost"]) == D("650000.00")

    def test_history_before_the_split_is_closed_for_both(self, w):
        asset = old_asset(w)
        part = split(w, asset["id"]).json()["parts"][0]
        improve = {"event_type": "improve", "occurred_on": "2026-03-31", "amount": "1000.00"}
        assert w.post(f"/api/assets/{asset['id']}/events", improve).status_code == 409
        assert w.post(f"/api/assets/{part['id']}/events", improve).status_code == 409
        commission = next(e for e in events(w, asset["id"]) if e["event_type"] == "commission")
        assert w.post(f"/api/events/{commission['id']}/correct",
                      {"occurred_on": "2023-05-01", "correction_reason": "Changed my mind"}).status_code == 409
        acquire = {"event_type": "acquire", "occurred_on": "2026-05-01", "amount": "1.00"}
        assert "twice" in w.post(f"/api/assets/{part['id']}/events", acquire).json()["detail"]
        change = basis_body("14", residual="35000.00", change_type="correction", change_reason="Keyed wrongly at entry")
        assert w.put(f"/api/assets/{asset['id']}/bases/schedule_ii", change).status_code == 409
        # a later entry is fine, and the cost shown stays net of the part that left
        assert w.post(f"/api/assets/{asset['id']}/events", improve | {"occurred_on": "2026-07-01"}).status_code == 201
        assert D(w.get(f"/api/assets/{asset['id']}").json()["cost"]) == D("700000.00")

    def test_the_part_follows_a_transfer_and_can_be_sold_on_its_own(self, w):
        asset = old_asset(w)
        part = split(w, asset["id"]).json()["parts"][0]
        assert "whole asset" in move(w, part["id"], "Plant 2").json()["detail"]
        assert move(w, asset["id"], "Plant 2").status_code == 201
        assert w.get(f"/api/assets/{part['id']}").json()["location"] == "Plant 2"
        sold = w.post(f"/api/assets/{part['id']}/events",
                      {"event_type": "dispose", "occurred_on": "2026-10-01", "consideration": "1000.00"})
        assert sold.status_code == 201, sold.text
        assert D(line(w, part["id"], 2026)["closing_cost"]) == 0
        assert D(line(w, asset["id"], 2026)["closing_cost"]) == D("700000.00")

    @pytest.mark.parametrize("over, needle", [
        ({"split_on": "2026-05-01"}, "first day of a financial year"),
        ({"split_on": "2027-04-01"}, "future"),
        ({"split_on": "2023-04-01"}, "not yet in use"),
        ({"reason": "short     "}, "at least 10"),
        ({"parts": [{"code": "PM-OLD", "description": "x", "cost": "1.00"}]}, "new code"),
        ({"parts": [{"code": "N", "description": "x", "cost": "1000000.00"}]}, "less than"),
        ({"parts": [{"code": "N", "description": "x", "cost": "0.00"}]}, "above zero"),
    ])
    def test_a_split_that_cannot_be_made_changes_nothing(self, w, over, needle):
        asset = old_asset(w)
        response = split(w, asset["id"], **over)
        assert response.status_code in (409, 422) and needle in response.text, response.text
        assert [a["code"] for a in w.get("/api/assets", params={"entity_id": w.eid}).json()] == ["PM-OLD"]
        assert D(w.get(f"/api/assets/{asset['id']}").json()["cost"]) == D("1000000.00")

    def test_a_split_date_before_a_later_change_is_refused(self, w):
        asset = old_asset(w)
        w.post(f"/api/assets/{asset['id']}/events", {"event_type": "improve", "occurred_on": "2026-06-01", "amount": "5000.00"})
        response = split(w, asset["id"])
        assert response.status_code == 409 and "on or after the split date" in response.json()["detail"]

    def test_company_reports_carry_the_totals_over_the_split(self, w):
        asset = old_asset(w)
        url = "/api/book-depreciation"
        params = {"entity_id": w.eid, "fy_start_year": 2026, "basis": "schedule_ii"}
        before = w.get(url, params=params).json()
        assert split(w, asset["id"]).status_code == 201
        after = w.get(url, params=params).json()
        before_totals, after_totals = ({t["basis"]: t for t in x["totals"]}["schedule_ii"] for x in (before, after))
        for name in ("opening_cost", "opening_accumulated", "closing_cost"):
            assert D(after_totals[name]) == D(before_totals[name]), name
        note = w.get("/api/schedule-iii", params={"entity_id": w.eid, "fy_start_year": 2026, "basis": "schedule_ii"})
        assert note.status_code == 200, note.text
        pack = w.get("/api/caro-pack", params={"entity_id": w.eid, "fy_start_year": 2025})
        assert pack.status_code == 200, pack.text
