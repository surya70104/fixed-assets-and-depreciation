"""Stage 8: component accounting. Acceptance test 4: an asset above the component threshold cannot sit in the register without
one of the three component states recorded."""
from __future__ import annotations

from decimal import Decimal as D

import pytest
from sqlalchemy import select, text

from app.models import Asset, ComponentAssessment, ComponentPolicy, Finding
from tests.conftest import make_user
from tests.test_schema import fails
from tests.test_stage3 import basis_body, new_asset, w  # noqa: F401  (w is a fixture)
from tests.test_stage6_api import PPE, line, make_tb, map_all, r, run  # noqa: F401  (r is a fixture)

NOT_ASSESSED = "COMPONENT_NOT_ASSESSED"
WHY = "Engineer reviewed: no part has a different useful life"


# ---------------------------------------------------------------------------------------------- helpers -----------
def policy(w, threshold="500000.00", *, cls=None, start="2020-01-01", **extra):
    return w.post("/api/component-policies", {"entity_id": w.eid, "asset_class_id": cls or w.pm, "effective_from": start,
                                              "cost_threshold": threshold} | extra)


def status(w):
    return w.get("/api/component-status", params={"entity_id": w.eid}).json()


def row(w, code):
    return next(x for x in status(w)["rows"] if x["code"] == code)


def open_findings(w, kind=NOT_ASSESSED):
    return w.get("/api/findings", params={"entity_id": w.eid, "finding_type": kind, "status": "open"}).json()


def assess(w, asset_id, state="assessed_not_significant", basis=WHY):
    return w.post(f"/api/assets/{asset_id}/component-assessment", {"state": state, "basis": basis})


def part(code="PM-001-MOTOR", cost="200000.00", life="5", **over):
    return {"code": code, "description": "Spindle motor", "cost": cost,
            "bases": [basis_body(life, life_justification="OEM service life of the motor")]} | over


def split_asset(w, code="PM-001", parts=None, **over):
    return new_asset(w, code, bases=[basis_body("15")], components=parts or [part(f"{code}-MOTOR")], **over)


def all_assets(w):
    return {a["code"]: a for a in w.get("/api/assets", params={"entity_id": w.eid}).json()}


# ================================================================================================= not configured ===
class TestThresholdNotConfigured:
    def test_there_is_no_default_threshold(self, w):
        new_asset(w, cost="99000000.00")
        body = status(w)
        assert body["rows"][0]["check"] == "not_configured" and body["rows"][0]["cost_threshold"] is None
        assert body["not_configured_classes"] == ["PM", "ROU", "SW"] and body["needs_assessment"] == 0
        assert open_findings(w) == [] and w.db.scalars(select(ComponentPolicy)).all() == []

    def test_a_threshold_belongs_to_one_class(self, w):
        policy(w)
        assert status(w)["not_configured_classes"] == ["ROU", "SW"]


# ================================================================================================= acceptance test 4 ==
class TestAcceptance4:
    def test_an_asset_above_the_threshold_is_saved_as_not_assessed_and_reported(self, w):
        policy(w)
        response = new_asset(w, cost="1000000.00")
        assert response.status_code == 201  # saving is NOT blocked
        assert response.json()["component_state"] == "not_assessed" and response.json()["open_findings"] == 1
        found = open_findings(w)
        assert len(found) == 1 and found[0]["severity"] == "defect" and found[0]["subject_id"] == response.json()["id"]
        assert "₹10,00,000.00" in found[0]["message"] and "₹5,00,000.00" in found[0]["message"]
        assert row(w, "PM-001")["check"] == "needs_assessment" and row(w, "PM-001")["finding_id"] == found[0]["id"]

    def test_setting_a_threshold_flags_assets_already_in_the_register(self, w):
        new_asset(w, "BIG", cost="900000.00")
        new_asset(w, "EXACT", cost="500000.00")
        new_asset(w, "SMALL", cost="100.00")
        assert policy(w).status_code == 201
        assert {x["code"]: x["check"] for x in status(w)["rows"]} == {
            "BIG": "needs_assessment", "EXACT": "below_threshold", "SMALL": "below_threshold"}  # "above" is strictly more
        assert len(open_findings(w)) == 1

    @pytest.mark.parametrize("value", ["maybe", "", None])
    def test_the_database_allows_no_fourth_state_and_no_blank(self, w, value):
        asset = w.db.get(Asset, new_asset(w).json()["id"])
        fails(w.db, lambda: setattr(asset, "component_state", value))

    def test_every_asset_above_the_threshold_is_assessed_or_listed(self, w):
        policy(w)
        a = new_asset(w, "A", cost="900000.00").json()
        new_asset(w, "B", cost="900000.00")
        split_asset(w, "C", cost="900000.00")
        assess(w, a["id"])
        listed = {x["code"] for x in status(w)["rows"] if x["check"] == "needs_assessment"}
        assert listed == {"B"} and {f["message"].split(":")[0] for f in open_findings(w)} == {"B"}
        assert {x["code"]: x["component_state"] for x in status(w)["rows"]} == {
            "A": "assessed_not_significant", "B": "not_assessed", "C": "componentised"}


# ================================================================================================= effective dates ====
class TestPolicyDates:
    def test_a_future_threshold_does_not_apply_yet(self, w):
        policy(w, start="2999-01-01")
        new_asset(w)
        assert row(w, "PM-001")["check"] == "not_configured" and open_findings(w) == []

    def test_the_latest_started_entry_applies_and_older_ones_are_kept(self, w):
        new_asset(w)
        policy(w, "500000.00", start="2020-01-01")
        policy(w, "2000000.00", start="2024-04-01")
        assert row(w, "PM-001")["check"] == "below_threshold" and open_findings(w) == []
        assert row(w, "PM-001")["policy_effective_from"] == "2024-04-01"
        policy(w, "100.00", start="2024-04-01")  # same date again: the later entry replaces it
        assert row(w, "PM-001")["check"] == "needs_assessment" and len(open_findings(w)) == 1
        history = w.get("/api/component-policies", params={"entity_id": w.eid}).json()
        assert [p["cost_threshold"] for p in history] == ["500000.00", "2000000.00", "100.00"]

    def test_policies_and_assessments_cannot_be_edited_or_deleted(self, w):
        policy(w)
        assess(w, new_asset(w).json()["id"])
        for table in ("component_policy", "component_assessment"):
            for statement in (f"UPDATE {table} SET version = 9", f"DELETE FROM {table}"):
                fails(w.db, lambda: w.db.execute(text(statement)))

    def test_bad_input_is_refused(self, w):
        assert policy(w, "-1.00").status_code == 422
        assert policy(w, "1.001").status_code == 422
        assert policy(w, part_pct_guidance="101").status_code == 422
        assert policy(w, cls=999999).status_code == 422

    def test_refresh_rechecks_every_asset(self, w):
        policy(w)
        new_asset(w)
        body = w.post(f"/api/component-status/refresh?entity_id={w.eid}", {}).json()
        assert body["needs_assessment"] == 1 and len(open_findings(w)) == 1


# ================================================================================================= assessing ==========
class TestAssessment:
    def test_not_significant_needs_a_real_basis_then_closes_the_finding(self, w):
        policy(w)
        asset = new_asset(w).json()
        for basis in (None, "", "   ", "too short"):
            assert assess(w, asset["id"], basis=basis).status_code == 422
        assert len(open_findings(w)) == 1
        done = assess(w, asset["id"])
        assert done.status_code == 201 and done.json()["whole_cost"] == "1000000.00" and done.json()["cost_threshold"] == "500000.00"
        assert open_findings(w) == [] and row(w, "PM-001")["check"] == "assessed"
        assert all_assets(w)["PM-001"]["component_basis"] == WHY
        assert w.db.scalars(select(Finding).where(Finding.finding_type == NOT_ASSESSED)).one().status == "resolved"

    def test_an_existing_unsplit_asset_cannot_be_called_componentised(self, w):
        policy(w)
        asset = new_asset(w).json()
        response = assess(w, asset["id"], "componentised")
        assert response.status_code == 422 and "first entered" in response.json()["detail"]
        assert all_assets(w)["PM-001"]["component_state"] == "not_assessed" and len(open_findings(w)) == 1

    def test_an_assessment_can_be_withdrawn_with_a_reason_and_history_keeps_everything(self, w):
        policy(w)
        asset = new_asset(w).json()
        assess(w, asset["id"])
        assert assess(w, asset["id"], "not_assessed", None).status_code == 422
        assert assess(w, asset["id"], "not_assessed", "New engineer report disputes it").status_code == 201
        assert len(open_findings(w)) == 1 and all_assets(w)["PM-001"]["component_basis"] is None
        history = w.get(f"/api/assets/{asset['id']}/component-assessments").json()
        assert [h["state"] for h in history] == ["assessed_not_significant", "not_assessed"]
        assert assess(w, asset["id"], "not_assessed", "again, a second time").status_code == 409

    def test_an_assessment_can_be_given_while_registering(self, w):
        policy(w)
        body = new_asset(w, component_state="assessed_not_significant", component_basis=WHY).json()
        assert body["component_state"] == "assessed_not_significant" and body["open_findings"] == 0
        assert len(w.db.scalars(select(ComponentAssessment)).all()) == 1
        assert new_asset(w, "X", component_state="assessed_not_significant").status_code == 422
        assert new_asset(w, "Y", component_state="componentised").status_code == 422

    def test_improvements_count_towards_the_cost_and_a_later_change_is_shown(self, w):
        policy(w)
        asset = new_asset(w, cost="400000.00").json()
        assert open_findings(w) == []
        event = w.post(f"/api/assets/{asset['id']}/events",
                       {"event_type": "improve", "occurred_on": "2026-07-01", "amount": "150000.00"}).json()
        assert row(w, "PM-001")["whole_cost"] == "550000.00" and len(open_findings(w)) == 1  # checked again
        w.post(f"/api/events/{event['id']}/correct", {"correction_reason": "Wrong amount keyed", "amount": "50000.00"})
        assert open_findings(w) == []
        assess(w, asset["id"])
        w.post(f"/api/assets/{asset['id']}/events", {"event_type": "improve", "occurred_on": "2026-08-01", "amount": "900000.00"})
        changed = row(w, "PM-001")
        assert changed["cost_changed_since_assessment"] is True and changed["assessed_cost"] == "450000.00"

    def test_a_disposed_asset_needs_no_assessment(self, w):
        policy(w)
        asset = new_asset(w).json()
        w.post(f"/api/assets/{asset['id']}/events", {"event_type": "dispose", "occurred_on": "2026-09-01", "consideration": "1.00"})
        assert row(w, "PM-001")["check"] == "disposed" and open_findings(w) == []
        assert assess(w, asset["id"]).status_code == 409

    def test_a_viewer_can_look_but_not_change(self, w):
        policy(w)
        asset = new_asset(w).json()
        viewer = {"X-User-Id": str(make_user(w.db, "read_only").id)}
        w.db.commit()
        assert w.client.get("/api/component-status", params={"entity_id": w.eid}, headers=viewer).status_code == 200
        assert w.client.post(f"/api/assets/{asset['id']}/component-assessment", json={"state": "assessed_not_significant", "basis": WHY},
                             headers=viewer).status_code == 403
        assert w.client.post("/api/component-policies", json={"entity_id": w.eid, "asset_class_id": w.pm,
                             "effective_from": "2020-01-01", "cost_threshold": "1.00"}, headers=viewer).status_code == 403
        assert w.client.post(f"/api/component-status/refresh?entity_id={w.eid}", headers=viewer).status_code == 403
        assert w.client.get("/api/component-status", params={"entity_id": w.eid}).status_code == 401


# ================================================================================================= splitting ==========
class TestSplitAtEntry:
    def test_a_new_asset_is_split_without_counting_anything_twice(self, w):
        policy(w)
        response = split_asset(w)
        assert response.status_code == 201, response.text
        assets = all_assets(w)
        main, motor = assets["PM-001"], assets["PM-001-MOTOR"]
        assert D(main["cost"]) == D("800000") and D(motor["cost"]) == D("200000")
        assert main["component_state"] == "componentised" and main["open_findings"] == 0
        assert motor["is_component"] and motor["parent_asset_id"] == main["id"]
        for key in ("asset_class_id", "block_class_code", "acquired_on", "put_to_use_on", "shift_type", "location"):
            assert motor[key] == main[key], key
        shown = row(w, "PM-001")
        assert shown["whole_cost"] == "1000000.00" and shown["main_part_cost"] == "800000.00"
        assert [(c["code"], c["cost"], c["share_pct"]) for c in shown["components"]] == [("PM-001-MOTOR", "200000.00", "20.00")]
        assert [x["code"] for x in status(w)["rows"]] == ["PM-001"]  # parts are covered by their asset
        assert open_findings(w) == []

    def test_register_and_tax_block_totals_are_unchanged_by_splitting(self, w):
        split_asset(w, parts=[part("M1", "200000.00"), part("M2", "100000.00")])
        totals = w.get("/api/book-depreciation", params={"entity_id": w.eid, "fy_start_year": 2026, "basis": "schedule_ii"}).json()["totals"][0]
        assert D(totals["closing_cost"]) == D("1000000") and D(totals["additions"]) == D("1000000")
        block = w.post("/api/blocks", {"entity_id": w.eid, "block_class_code": "PM_GENERAL", "tax_year_start": 2026}).json()
        computed = w.post(f"/api/blocks/{block['id']}/compute", {}).json()
        assert computed["block"]["additions_full"] == "1000000.00" and computed["block"]["depreciation"] == "150000.00"
        assert {a["asset_code"] for a in computed["additions"]} == {"PM-001", "M1", "M2"}

    def test_a_part_with_its_own_life_depreciates_on_that_life(self, w):
        split_asset(w)
        rows = w.get("/api/book-depreciation", params={"entity_id": w.eid, "fy_start_year": 2027, "basis": "schedule_ii"}).json()["rows"]
        charge = {x["asset_code"]: D(x["line"]["charge"]) for x in rows}
        assert charge["PM-001-MOTOR"] == D("40000.00") and charge["PM-001"] == D("53333.33")

    def test_a_part_life_that_differs_from_schedule_ii_still_needs_a_justification(self, w):
        split_asset(w, parts=[part(bases=[basis_body("5")])])
        assert len(open_findings(w, "NON_STANDARD_LIFE_NO_JUSTIFICATION")) == 1

    def test_a_cut_over_asset_splits_its_opening_balances_too(self, w):
        opening = {"basis": "schedule_ii", "occurred_on": "2026-04-01", "amount": "900000.00", "accumulated_depreciation": "300000.00"}
        response = new_asset(w, "CUT", cost="900000.00", acquired_on="2020-04-01", put_to_use_on="2020-04-01",
                             opening_balances=[opening], bases=[basis_body("15")],
                             components=[part("CUT-MOTOR", "180000.00", opening_balances=[
                                 {"basis": "schedule_ii", "amount": "180000.00", "accumulated_depreciation": "100000.00"}])])
        assert response.status_code == 201, response.text
        ids = {code: a["id"] for code, a in all_assets(w).items()}
        def brought_forward(code):
            e = next(e for e in w.get(f"/api/assets/{ids[code]}/events").json() if e["event_type"] == "opening_balance")
            return D(e["amount"]), D(e["accumulated_depreciation"]), e["occurred_on"]
        assert brought_forward("CUT") == (D("720000"), D("200000"), "2026-04-01")
        assert brought_forward("CUT-MOTOR") == (D("180000"), D("100000"), "2026-04-01")
        assert row(w, "CUT")["whole_cost"] == "900000.00"

    @pytest.mark.parametrize("change", [
        {"parts": [part(cost="1000000.00")]},                      # nothing left for the main part
        {"parts": [part(cost="0.00")]},
        {"parts": [part(bases=[])]},                               # a part with no life
        {"parts": [part("PM-001")]},                               # same code as the asset
        {"parts": [part("M", "1.00"), part("M", "1.00")]},
        {"parts": [part(opening_balances=[{"basis": "schedule_ii", "amount": "1.00", "accumulated_depreciation": "0.00"}])]},
        {"component_state": "assessed_not_significant", "component_basis": WHY},
    ])
    def test_an_impossible_split_is_refused_and_nothing_is_saved(self, w, change):
        parts = change.pop("parts", None)
        assert split_asset(w, parts=parts, **change).status_code == 422
        assert all_assets(w) == {}

    def test_if_one_part_cannot_be_saved_the_whole_registration_is_undone(self, w):
        new_asset(w, "TAKEN")
        assert split_asset(w, "NEW", parts=[part("TAKEN")]).status_code == 409
        assert set(all_assets(w)) == {"TAKEN"}

    def test_a_cut_over_part_cannot_take_more_than_the_asset_brought_forward(self, w):
        opening = {"basis": "schedule_ii", "occurred_on": "2026-04-01", "amount": "900000.00", "accumulated_depreciation": "100000.00"}
        response = new_asset(w, "CUT", cost="900000.00", opening_balances=[opening], bases=[basis_body("15")],
                             components=[part("X", "180000.00", opening_balances=[
                                 {"basis": "schedule_ii", "amount": "180000.00", "accumulated_depreciation": "150000.00"}])])
        assert response.status_code == 422

    def test_a_component_cannot_be_added_to_an_existing_asset(self, w):
        parent = new_asset(w).json()
        response = new_asset(w, "LATE", is_component=True, parent_asset_id=parent["id"])
        assert response.status_code == 422 and "twice" in response.json()["detail"]

    def test_the_database_keeps_a_part_in_its_assets_tax_block(self, w):
        split_asset(w)
        motor = w.db.scalars(select(Asset).where(Asset.code == "PM-001-MOTOR")).one()
        assert "component_matches_parent" in fails(w.db, lambda: setattr(motor, "block_class_code", "FURNITURE"))

    def test_a_componentised_asset_cannot_be_called_anything_else_while_its_parts_remain(self, w):
        asset = split_asset(w).json()
        assert assess(w, asset["id"]).status_code == 409
        motor = all_assets(w)["PM-001-MOTOR"]
        assert assess(w, motor["id"]).status_code == 422

    def test_a_date_corrected_on_one_part_only_is_flagged(self, w):
        asset = split_asset(w).json()
        commission = next(e for e in w.get(f"/api/assets/{asset['id']}/events").json() if e["event_type"] == "commission")
        w.post(f"/api/events/{commission['id']}/correct", {"correction_reason": "Commissioned later", "occurred_on": "2026-12-01"})
        assert len(open_findings(w, "COMPONENT_DATES_DIFFER")) == 1

    def test_disposing_the_asset_but_not_its_part_is_flagged(self, w):
        asset = split_asset(w).json()
        w.post(f"/api/assets/{asset['id']}/events", {"event_type": "dispose", "occurred_on": "2026-09-01", "consideration": "1.00"})
        assert len(open_findings(w, "COMPONENTS_NOT_DISPOSED")) == 1
        motor = all_assets(w)["PM-001-MOTOR"]
        w.post(f"/api/assets/{motor['id']}/events", {"event_type": "dispose", "occurred_on": "2026-09-01", "consideration": "0.00"})
        assert open_findings(w, "COMPONENTS_NOT_DISPOSED") == []


# ================================================================================================= reconciliation =====
class TestReconciliationStillTies:
    def test_a_split_asset_ties_to_the_ledger_and_a_cheap_part_is_not_called_an_expense(self, r):
        assert split_asset(r, parts=[part("M1", "5000.00")]).status_code == 201
        r.patch(f"/api/entities/{r.eid}", {"capitalisation_threshold": "10000.00"})
        make_tb(r, proceeds=0)
        map_all(r)
        body = run(r).json()
        assert body["status"] == "clean", body

    def test_a_small_asset_with_small_parts_is_tested_as_one_purchase(self, r):
        split_asset(r, "TINY", parts=[part("TINY-M", "2000.00")], cost="8000.00")
        r.patch(f"/api/entities/{r.eid}", {"capitalisation_threshold": "10000.00"})
        make_tb(r, proceeds=0)
        map_all(r)
        flagged = [l for g in run(r).json()["by_class"] for l in g["lines"] if l["check_code"] == "CAPITALISATION_THRESHOLD"]
        assert [(l["subject_label"], l["register_amount"]) for l in flagged] == [("TINY - addition", "8000.00")]
