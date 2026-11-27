"""Stage 13: the Schedule III fixed-asset note - the movement by class with its comparative, CWIP ageing and title deeds."""
from __future__ import annotations

import datetime as dt
from decimal import Decimal as D

import pytest
from sqlalchemy import text

from tests.conftest import make_user
from tests.test_stage3 import basis_body, new_asset, w  # noqa: F401  (w is a fixture)
from tests.test_stage10_value_and_title import NOT_OURS, OURS, answer, building, event, land  # noqa: F401  (land is a fixture)

TODAY = dt.date.today()
GROSS = ("gross_opening", "additions", "gross_revaluation", "gross_disposals", "gross_closing")
ACCUMULATED = ("accumulated_opening", "charge", "impairment", "accumulated_disposals", "accumulated_revaluation", "accumulated_closing")


# ---------------------------------------------------------------------------------------------- helpers -----------
def note(w, fy=2026, **over):
    response = w.get("/api/schedule-iii", params={"entity_id": w.eid, "fy_start_year": fy, "basis": "schedule_ii"} | over)
    assert response.status_code == 200, response.text
    return response.json()


def asset(w, code="A", on="2025-04-01", cost="1000000.00", life="10", **over):
    """Straight line over `life` years, no residual, in use from `on`."""
    response = new_asset(w, code, cost=cost, acquired_on=on, put_to_use_on=on, bases=[basis_body(life)], **over)
    assert response.status_code == 201, response.text
    return response.json()


def category(body, name="ppe"):
    return next(c for c in body["ppe_note"]["categories"] if c["category"] == name)


def klass(body, code="PM", year="current"):
    return next(c for c in category(body)["classes"] if c["class_code"] == code)[year]


def figures(movement, names):
    return tuple(D(movement[n]) for n in names)


def amounts(*values):
    return tuple(D(v) for v in values)


def left_out(body, year="current"):
    return {i["asset_code"]: i["reason"] for i in body["ppe_note"]["left_out"] if i["year"] == year}


# ================================================================================================= the movement =======
class TestMovement:
    def test_two_years_by_hand_with_the_comparative(self, w):
        asset(w)  # 10,00,000 over 10 years from 1 April 2025: 1,00,000 a year
        asset(w, "B", "2026-04-01", "500000.00", "5")  # added in 2026-27: 1,00,000 for the year
        body = note(w)
        assert (body["fy_label"], body["previous_fy_label"]) == ("2026-27", "2025-26")
        assert figures(klass(body), GROSS) == amounts(1000000, 500000, 0, 0, 1500000)
        assert figures(klass(body), ACCUMULATED) == amounts(100000, 200000, 0, 0, 0, 300000)
        assert figures(klass(body), ("net_opening", "net_closing")) == amounts(900000, 1200000)
        previous = klass(body, year="previous")
        assert figures(previous, GROSS) == amounts(0, 1000000, 0, 0, 1000000)
        assert figures(previous, ("charge", "net_closing")) == amounts(100000, 900000)
        assert (previous["assets"], klass(body)["assets"]) == (1, 2)
        assert body["ppe_note"]["problems"] == [] and body["ppe_note"]["left_out"] == []

    def test_a_disposal_leaves_gross_and_accumulated_and_the_class_still_adds_up(self, w):
        a = asset(w, on="2024-04-01")
        sold = w.post(f"/api/assets/{a['id']}/events", {"event_type": "dispose", "occurred_on": "2026-09-30", "consideration": "700000.00"})
        assert sold.status_code == 201, sold.text
        m = klass(note(w))
        # 2,00,000 brought forward; 183 of 365 days in 2026-27: 50,136.99
        assert figures(m, GROSS) == amounts(1000000, 0, 0, 1000000, 0)
        assert figures(m, ACCUMULATED) == amounts(200000, "50136.99", 0, "250136.99", 0, 0)
        assert note(w)["ppe_note"]["problems"] == []

    def test_revaluation_and_impairment_have_their_own_columns(self, w):
        a, b = asset(w, "A"), asset(w, "B")
        event(w, a, "revalue", "2026-04-01", "1200000.00")  # carrying 9,00,000 to 12,00,000
        event(w, b, "impair", "2026-04-01", "90000.00")
        m = klass(note(w))
        assert figures(m, GROSS) == amounts(2000000, 0, 200000, 0, 2200000)
        assert D(m["accumulated_revaluation"]) == D(100000) and D(m["impairment"]) == D(90000)
        assert D(m["net_closing"]) == D(m["gross_closing"]) - D(m["accumulated_closing"])
        assert note(w)["ppe_note"]["problems"] == []

    def test_ppe_right_of_use_and_intangibles_are_shown_apart_and_by_class(self, w):
        asset(w, "PPE-1")
        asset(w, "LIC-1", asset_class_id=w.ia)
        asset(w, "ROU-1", asset_class_id=w.rou)
        body = note(w)
        assert [c["category"] for c in body["ppe_note"]["categories"]] == ["ppe", "rou", "intangible"]
        assert [k["class_code"] for k in category(body, "intangible")["classes"]] == ["SW"]
        assert D(category(body, "rou")["total_current"]["gross_closing"]) == D(1000000)
        assert D(category(body)["total_current"]["gross_closing"]) == D(1000000)

    def test_components_are_counted_once_inside_their_class(self, w):
        response = new_asset(w, "LINE", cost="1000000.00", acquired_on="2026-04-01", put_to_use_on="2026-04-01",
                             bases=[basis_body("10")], component_state="componentised", component_basis="Motor has a shorter life",
                             components=[{"code": "LINE-M", "description": "Motor", "cost": "400000.00", "bases": [basis_body("5")]}])
        assert response.status_code == 201, response.text
        m = klass(note(w))
        assert D(m["gross_closing"]) == D(1000000) and D(m["charge"]) == D(140000) and m["assets"] == 2

    def test_land_is_in_the_block_and_is_never_depreciated(self, w):
        cls = w.post("/api/asset-classes", {"entity_id": w.eid, "code": "LAND", "name": "Freehold land", "asset_category": "ppe",
                                            "is_land": True, "is_immovable": True}).json()
        response = new_asset(w, "PLOT", asset_class_id=cls["id"], cost="2000000.00", acquired_on="2025-04-01", put_to_use_on="2025-04-01",
                             bases=[{"basis": "schedule_ii", "method": "not_depreciated", "residual": "0.00"}])
        assert response.status_code == 201, response.text
        m = klass(note(w), "LAND")
        assert figures(m, ("gross_closing", "charge", "net_closing")) == amounts(2000000, 0, 2000000)

    def test_the_totals_agree_with_the_asset_by_asset_books_schedule(self, w):
        asset(w, "A", "2024-07-15", "777777.00", "7")
        asset(w, "B", "2026-05-10", "123456.78", "3")
        m = category(note(w))["total_current"]
        rows = w.get("/api/book-depreciation", params={"entity_id": w.eid, "fy_start_year": 2026, "basis": "schedule_ii"}).json()["rows"]
        assert D(m["charge"]) == sum(D(r["line"]["charge"]) for r in rows)
        assert D(m["net_closing"]) == sum(D(r["line"]["closing_wdv"]) for r in rows)


# ================================================================================================= nothing disappears =
class TestNothingIsLeftOutQuietly:
    def test_each_asset_that_cannot_be_worked_out_is_listed_with_why(self, w):
        asset(w, "GOOD")
        new_asset(w, "NO-BASIS", acquired_on="2026-04-20")
        new_asset(w, "NO-DATE", acquired_on=None, put_to_use_on=None, bases=[basis_body("10")])
        body = note(w)
        reasons = left_out(body)
        assert reasons["NO-BASIS"] == "it has no Schedule II basis"
        assert "no acquisition is recorded" in reasons["NO-DATE"]
        assert set(reasons) == {"NO-BASIS", "NO-DATE"} and D(klass(body)["gross_closing"]) == D(1000000)
        assert body["open_points"][0] == "2 asset(s) are left out of the 2026-27 totals."

    def test_a_cut_over_asset_is_listed_as_missing_from_the_comparative_and_the_break_is_reported(self, w):
        response = new_asset(w, "OLD", cost="500000.00", acquired_on="2019-06-01", put_to_use_on="2019-07-15",
                             opening_balances=[{"basis": "schedule_ii", "occurred_on": "2026-04-01", "amount": "500000.00",
                                                "accumulated_depreciation": "240000.00"}], bases=[basis_body("15")])
        assert response.status_code == 201, response.text
        body = note(w)
        assert figures(klass(body), ("gross_opening", "accumulated_opening")) == amounts(500000, 240000)
        assert left_out(body) == {} and "opening balance" in left_out(body, "previous")["OLD"]
        assert any("comparative's closing figures" in p for p in body["ppe_note"]["problems"])
        assert "differ from this year's opening figures (gross ₹5,00,000.00, accumulated ₹2,40,000.00)." in body["ppe_note"]["problems"][0]
        assert "1 asset(s) are left out of the 2025-26 totals." in body["open_points"]

    def test_an_asset_not_held_in_a_year_is_not_called_missing(self, w):
        asset(w, "OLD", "2024-04-01")
        new_asset(w, "LATER", acquired_on="2026-04-20")  # no basis, but not held in 2025-26
        body = note(w)
        assert list(left_out(body)) == ["LATER"] and left_out(body, "previous") == {}

    def test_an_empty_register_gives_an_empty_note(self, w):
        body = note(w)
        assert body["ppe_note"] == {"categories": [], "left_out": [], "problems": [], "typed_in": [], "typed_ignored": []}


# ================================================================================================= work in progress ===
class TestCwip:
    def project(self, w, kind="ppe", code="P1", spend_on="2025-05-01", planned="2026-06-30"):
        created = w.post("/api/cwip", {"entity_id": w.eid, "kind": kind, "code": code, "name": code, "started_on": spend_on,
                                       "original_plan_cost": "100000.00", "planned_completion": planned})
        assert created.status_code == 201, created.text
        spent = w.post(f"/api/cwip/{created.json()['id']}/events", {"event_type": "spend", "occurred_on": spend_on, "amount": "60000.00"})
        assert spent.status_code == 201, spent.text
        return created.json()

    def test_the_ageing_is_the_same_one_the_cwip_screen_shows_for_both_years(self, w):
        self.project(w)
        self.project(w, "intangible", "APP")
        body = note(w)
        for key, fy in (("cwip", 2026), ("cwip_previous", 2025)):
            assert body[key] == w.get("/api/cwip", params={"entity_id": w.eid, "fy_start_year": fy}).json()
        assert D(body["cwip"]["balance_ppe"]) == D(body["cwip"]["balance_intangible"]) == D(60000)
        assert [c["code"] for c in body["cwip"]["completion_schedule"]] == ["APP", "P1"]
        assert any("ageing starts is not confirmed" in p for p in body["open_points"])
        assert any("No expected completion is recorded" in p for p in body["open_points"])

    def test_without_projects_nothing_is_said_about_ageing(self, w):
        assert not any("ageing" in p for p in note(w)["open_points"])


# ================================================================================================= title deeds =========
class TestTitleDeeds:
    def test_the_rows_are_the_ones_entered_once_and_shared_with_caro(self, w, land):
        answer(w, building(w, land), NOT_OURS)
        deeds = note(w)["title_deeds"]
        disclosure = w.get("/api/title-deeds", params={"entity_id": w.eid, "fy_start_year": 2026, "basis": "schedule_ii"}).json()
        caro = w.get("/api/caro-pack", params={"entity_id": w.eid, "fy_start_year": 2026, "basis": "schedule_ii"}).json()
        assert deeds["rows"] == disclosure["schedule_iii_rows"] and len(deeds["rows"]) == 1
        row, other = deeds["rows"][0], caro["title_deeds"]["rows"][0]
        assert (row["held_in_name_of"], row["gross_carrying_value"]) == (other["held_in_name_of"], other["gross_carrying_value"])
        assert row["bs_line_item"] == "Property, plant and equipment" and row["held_since"] == "2020-04-01"

    def test_unanswered_and_disputed_properties_are_pointed_out(self, w, land):
        building(w, land)
        disputed = building(w, land, "BLD-2")
        answer(w, disputed, OURS | {"in_dispute": True, "dispute_note": "Suit filed by a former owner"})
        body = note(w)
        assert body["title_deeds"]["unanswered"] == ["BLD-1"] and body["title_deeds"]["rows"] == []
        assert body["title_deeds"]["disputes"] == ["BLD-2: Suit filed by a former owner"]
        assert "The title-deed question is unanswered for: BLD-1." in body["open_points"]


# ================================================================================================= the note as a whole =
class TestTheNote:
    def test_it_follows_the_framework_and_warns_on_the_other_basis(self, w):
        asset(w)
        default = w.get("/api/schedule-iii", params={"entity_id": w.eid, "fy_start_year": 2026}).json()
        assert default["basis"] == default["statements_basis"] == "ind_as" and default["framework"] == "ind_as"
        other = note(w)
        assert any("framework prepares" in p for p in other["open_points"])
        assert not any("framework prepares" in p for p in default["open_points"])

    def test_an_unreconciled_register_is_said_to_be_so(self, w):
        asset(w)
        body = note(w)
        assert body["reconciliation"] is None
        assert "The register has not been reconciled to the Trial Balance for this year on this basis." in body["open_points"]

    def test_a_running_year_is_marked_and_a_future_year_refused(self, w):
        fy = TODAY.year if TODAY.month >= 4 else TODAY.year - 1
        body = note(w, fy=fy)
        assert body["year_has_ended"] is False and body["as_at"] == TODAY.isoformat()
        assert w.get("/api/schedule-iii", params={"entity_id": w.eid, "fy_start_year": fy + 2}).status_code == 422
        assert w.get("/api/schedule-iii", params={"entity_id": 999999, "fy_start_year": fy}).status_code == 404

    def test_a_viewer_may_read_it_and_reading_changes_nothing(self, w, land):
        asset(w)
        building(w, land)
        count = lambda: w.db.scalar(text("SELECT count(*) FROM audit_log"))
        viewer = {"X-User-Id": str(make_user(w.db, "read_only").id)}
        w.db.flush()
        before = count()
        response = w.client.get("/api/schedule-iii", params={"entity_id": w.eid, "fy_start_year": 2026}, headers=viewer)
        w.db.flush()
        assert response.status_code == 200 and count() == before
        assert w.client.get("/api/schedule-iii", params={"entity_id": w.eid, "fy_start_year": 2026}).status_code == 401
