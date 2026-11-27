"""Stage 16: the impairment indicator log, and last year's figures typed in where the app cannot work them out."""
from __future__ import annotations

import datetime as dt

import pytest
from sqlalchemy import text

from tests.test_schema import fails
from tests.test_stage3 import basis_body, new_asset, w  # noqa: F401  (w is a fixture)

TODAY = dt.date.today()


# ================================================================================================= indicators =======
def indicator(w, asset_id, **over):
    return w.post(f"/api/assets/{asset_id}/impairment-indicators",
                  {"identified_on": "2026-09-01", "category": "damage_or_obsolescence",
                   "description": "Fire damaged the drive end of the machine"} | over)


def impair(w, asset_id, **over):
    return w.post(f"/api/assets/{asset_id}/events",
                  {"event_type": "impair", "occurred_on": "2026-10-01", "amount": "20000.00",
                   "evidence": "Engineer's report 12/2026"} | over)


class TestIndicators:
    def test_an_indicator_is_logged_with_its_source_and_changes_no_figure(self, w):
        asset = new_asset(w, bases=[basis_body("15")]).json()
        url = f"/api/assets/{asset['id']}/book-depreciation"
        before = w.get(url, params={"fy_start_year": 2026}).json()
        inside = indicator(w, asset["id"])
        outside = indicator(w, asset["id"], category="market_value_decline", description="Resale prices have halved this year")
        assert inside.status_code == 201, inside.text
        assert (inside.json()["source"], outside.json()["source"]) == ("internal", "external")
        assert len(w.get(f"/api/assets/{asset['id']}/impairment-indicators").json()) == 2
        assert w.get(url, params={"fy_start_year": 2026}).json() == before

    @pytest.mark.parametrize("over", [
        {"description": "too short"}, {"description": "          short"}, {"category": "hunch"},
        {"identified_on": "2099-01-01"}, {"identified_on": "2026-04-01"},
    ])
    def test_a_vague_or_impossible_entry_is_refused(self, w, over):
        asset = new_asset(w).json()
        assert indicator(w, asset["id"], **over).status_code == 422

    def test_an_impairment_may_point_to_the_indicator_that_prompted_it(self, w):
        asset = new_asset(w, bases=[basis_body("15")]).json()
        other = new_asset(w, "PM-002").json()
        mine = indicator(w, asset["id"]).json()
        theirs = indicator(w, other["id"]).json()
        late = indicator(w, asset["id"], identified_on="2026-11-01").json()
        assert impair(w, asset["id"], indicator_id=theirs["id"]).status_code == 422
        assert "after the impairment date" in impair(w, asset["id"], indicator_id=late["id"]).json()["detail"]
        saved = impair(w, asset["id"], indicator_id=mine["id"])
        assert saved.status_code == 201 and saved.json()["indicator_id"] == mine["id"]
        fixed = w.post(f"/api/events/{saved.json()['id']}/correct",
                       {"amount": "25000.00", "correction_reason": "Revised report received"})
        assert fixed.status_code == 201 and fixed.json()["indicator_id"] == mine["id"]
        other_kind = w.post(f"/api/assets/{asset['id']}/events",
                            {"event_type": "improve", "occurred_on": "2026-12-01", "amount": "1.00", "indicator_id": mine["id"]})
        assert other_kind.status_code == 422

    def test_the_log_cannot_be_edited(self, w):
        asset = new_asset(w).json()
        row = indicator(w, asset["id"]).json()["id"]
        for sql in ("UPDATE impairment_indicator SET description = 'x' WHERE id = :i",
                    "DELETE FROM impairment_indicator WHERE id = :i"):
            assert "append-only" in fails(w.db, lambda: w.db.execute(text(sql), {"i": row}))


# ================================================================================================= comparative =======
def note(w, year=2026):
    response = w.get("/api/schedule-iii", params={"entity_id": w.eid, "fy_start_year": year, "basis": "schedule_ii"})
    assert response.status_code == 200, response.text
    return response.json()


def cut_over(w, code="OLD-1"):
    response = new_asset(w, code, cost="500000.00", acquired_on="2019-06-01", put_to_use_on="2019-07-15", opening_balances=[
        {"basis": "schedule_ii", "occurred_on": "2026-04-01", "amount": "500000.00", "accumulated_depreciation": "240000.00"}],
        bases=[basis_body("15")])
    assert response.status_code == 201, response.text
    return response.json()


def figures(w, **over):
    body = {"entity_id": w.eid, "fy_start_year": 2025, "basis": "schedule_ii", "asset_class_id": w.pm,
            "gross_opening": "500000.00", "additions": "0.00", "gross_revaluation": "0.00", "gross_disposals": "0.00",
            "gross_closing": "500000.00", "accumulated_opening": "206666.67", "charge": "33333.33", "impairment": "0.00",
            "accumulated_disposals": "0.00", "accumulated_revaluation": "0.00", "accumulated_closing": "240000.00",
            "source_reference": "Signed accounts 2025-26, note 3"} | over
    return w.post("/api/comparatives", body)


def plant(n):
    return next(m for c in n["ppe_note"]["categories"] for m in c["classes"] if m["class_code"] == "PM")


class TestComparative:
    def test_typed_figures_fill_a_first_year_and_are_marked_as_typed(self, w):
        cut_over(w)
        before = note(w)
        assert [x["year"] for x in before["ppe_note"]["left_out"]] == ["previous"]
        response = figures(w)
        assert response.status_code == 201, response.text
        after = note(w)
        assert after["ppe_note"]["left_out"] == [] and after["ppe_note"]["problems"] == []
        assert after["ppe_note"]["typed_in"] == ["PM"]
        row = plant(after)
        assert row["previous_source"] == "Signed accounts 2025-26, note 3"
        assert row["previous"]["net_opening"] == "293333.33" and row["previous"]["net_closing"] == "260000.00"
        assert any("typed in" in p for p in after["open_points"])
        assert len(w.get("/api/comparatives", params={"entity_id": w.eid, "fy_start_year": 2025,
                                                      "basis": "schedule_ii"}).json()) == 1

    def test_figures_that_do_not_carry_into_this_year_are_pointed_out(self, w):
        cut_over(w)
        assert figures(w, accumulated_closing="230000.00", charge="23333.33").status_code == 201
        problems = note(w)["ppe_note"]["problems"]
        assert len(problems) == 1 and "differ from this year's opening figures" in problems[0]
        assert figures(w).status_code == 201  # the latest entry counts
        assert note(w)["ppe_note"]["problems"] == []

    @pytest.mark.parametrize("over, needle", [
        ({"gross_closing": "500001.00"}, "gross amounts do not add up"),
        ({"accumulated_closing": "1.00"}, "depreciation amounts do not add up"),
        ({"source_reference": "          "}, "where the figures come from"),
        ({"fy_start_year": 2026}, "has not ended"),
        ({"asset_class_id": 999999}, "does not exist"),
        ({"additions": "-1.00"}, "greater than or equal"),
    ])
    def test_figures_that_cannot_be_right_are_refused(self, w, over, needle):
        cut_over(w)
        response = figures(w, **over)
        assert response.status_code == 422 and needle in response.text, response.text

    def test_a_year_the_app_works_out_in_full_cannot_be_typed_over(self, w):
        new_asset(w, "FULL", cost="500000.00", acquired_on="2025-04-01", put_to_use_on="2025-04-01", bases=[basis_body("15")])
        response = figures(w)
        assert response.status_code == 409 and "already works out" in response.json()["detail"]

    def test_typed_figures_give_way_once_the_app_can_work_the_year_out(self, w):
        assert figures(w).status_code == 201  # nothing is on the register yet
        assert plant(note(w))["previous_source"] is not None
        new_asset(w, "LATE", cost="500000.00", acquired_on="2025-04-01", put_to_use_on="2025-04-01", bases=[basis_body("15")])
        after = note(w)
        assert plant(after)["previous_source"] is None and after["ppe_note"]["typed_ignored"] == ["PM"]
        assert any("are not used" in p for p in after["open_points"])
