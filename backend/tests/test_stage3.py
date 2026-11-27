"""Stage 3: core schema guards, asset registration (incl. cut-over), events and corrections, blocks, findings."""
from __future__ import annotations

import datetime as dt
from decimal import Decimal
from types import SimpleNamespace

import pytest
from sqlalchemy import inspect, select, text

from app.models import Asset, AssetEvent, AuditLog, Block, Finding, RuleVersion
from app.rules.seed import seed_rules
from tests.conftest import make_user
from tests.test_schema import fails


# ================================================================================================= test world =======
@pytest.fixture
def w(client, db, preparer):
    """A seeded rule library, a company, three asset classes and request headers."""
    seed_rules(db)
    db.commit()
    headers = {"X-User-Id": str(preparer.id)}
    post = lambda url, body: client.post(url, json=body, headers=headers)
    entity = post("/api/entities", {"code": "ACME", "name": "Acme Ltd", "framework": "ind_as"}).json()
    eid = entity["id"]
    pm = post("/api/asset-classes", {"entity_id": eid, "code": "PM", "name": "Plant and machinery", "asset_category": "ppe",
                                      "schedule_ii_class_code": "PM_GENERAL", "block_class_code": "PM_GENERAL"}).json()
    ia = post("/api/asset-classes", {"entity_id": eid, "code": "SW", "name": "Software licences", "asset_category": "intangible",
                                      "block_class_code": "INTANGIBLES"}).json()
    rou = post("/api/asset-classes", {"entity_id": eid, "code": "ROU", "name": "Leased premises", "asset_category": "rou"}).json()
    return SimpleNamespace(
        client=client, db=db, headers=headers, user=preparer, eid=eid, pm=pm["id"], ia=ia["id"], rou=rou["id"],
        post=post,
        get=lambda url, **kw: client.get(url, headers=headers, **kw),
        put=lambda url, body: client.put(url, json=body, headers=headers),
        patch=lambda url, body: client.patch(url, json=body, headers=headers),
    )


def new_asset(w, code="PM-001", **over):
    body = {"entity_id": w.eid, "code": code, "description": "CNC lathe", "asset_class_id": w.pm, "cost": "1000000.00",
            "acquired_on": "2026-04-20", "put_to_use_on": "2026-05-10", "quantity": "1"} | over
    return w.post("/api/assets", body)


def basis_body(life="15", **over):
    return {"basis": "schedule_ii", "method": "straight_line", "useful_life_years": life, "residual": "0.00"} | over


# Since the basis-history fix, changing the life or residual of an asset that is in use must say what kind of change it is.
FIX = {"change_type": "correction", "change_reason": "Keyed wrongly when the asset was registered"}


def findings(w, **params):
    return w.get("/api/findings", params={"entity_id": w.eid, **params}).json()


# ================================================================================================= schema guards ====
class TestSchemaGuards:
    def test_asset_has_no_tax_value_and_no_stored_180_day_flag(self, engine):
        insp = inspect(engine)
        for table in ("asset", "asset_event", "asset_basis"):
            names = [c["name"] for c in insp.get_columns(table)]
            assert not [n for n in names if "tax" in n and n not in ("tax_adjustment", "tax_adjustment_reason")], table
            assert not [n for n in names if "wdv" in n or "180" in n or "half" in n or "days" in n], table
        booleans = {c["name"] for c in insp.get_columns("asset") if str(c["type"]) == "BOOLEAN"}
        assert booleans == {"is_component", "is_additional_dep_eligible"}  # no yes/no for the 180-day test

    def test_the_asset_points_at_its_block_and_only_the_block_holds_wdv(self, engine):
        asset_cols = {c["name"] for c in inspect(engine).get_columns("asset")}
        block_cols = {c["name"] for c in inspect(engine).get_columns("block")}
        assert "block_class_code" in asset_cols
        assert {"opening_wdv", "closing_wdv", "additions_full", "additions_half", "deductions", "additional_dep",
                "additional_dep_deferred", "rule_version_id"} <= block_cols

    @pytest.mark.parametrize("table", ["asset", "asset_basis", "asset_event", "block", "finding"])
    def test_audit_fields_are_present(self, engine, table):
        names = {c["name"] for c in inspect(engine).get_columns(table)}
        assert {"entity_id", "created_by", "created_at", "version"} <= names

    def test_asset_dates_exist_as_dates(self, engine):
        types = {c["name"]: str(c["type"]) for c in inspect(engine).get_columns("asset")}
        assert types["acquired_on"] == types["put_to_use_on"] == types["disposed_on"] == "DATE"

    def test_version_goes_up_by_one_on_every_update(self, w):
        asset = new_asset(w).json()
        row = w.db.get(Asset, asset["id"])
        assert row.version == 1 or row.version >= 1
        start = row.version
        row.location = "Plant 2"
        w.db.flush()
        w.db.refresh(row)
        assert row.version == start + 1

    def test_database_limits_categories_and_shifts(self, w):
        cls = w.post("/api/asset-classes", {"entity_id": w.eid, "code": "X", "name": "x", "asset_category": "ppe"}).json()
        assert "asset_category" in fails(w.db, lambda: w.db.execute(
            text("UPDATE asset_class SET asset_category = 'investment_property' WHERE id = :i"), {"i": cls["id"]}))
        asset = new_asset(w).json()
        assert "shift_type" in fails(w.db, lambda: w.db.execute(
            text("UPDATE asset SET shift_type = 'quadruple' WHERE id = :i"), {"i": asset["id"]}))

    def test_category_enum_is_exactly_ppe_intangible_rou(self, w):
        bad = w.post("/api/asset-classes", {"entity_id": w.eid, "code": "Z", "name": "z", "asset_category": "investment_property"})
        assert bad.status_code == 422


# ================================================================================================= registration =====
class TestRegistration:
    def test_a_new_asset_gets_its_acquire_and_commission_events_and_dates(self, w):
        response = new_asset(w, bases=[basis_body("15")])
        assert response.status_code == 201, response.text
        asset = response.json()
        assert asset["asset_category"] == "ppe" and asset["shift_type"] == "single"
        assert asset["acquired_on"] == "2026-04-20" and asset["put_to_use_on"] == "2026-05-10"
        assert asset["available_for_use_on"] == "2026-05-10" and Decimal(asset["cost"]) == Decimal("1000000.00")
        assert asset["schedule_ii_class_code"] == "PM_GENERAL" and asset["block_class_code"] == "PM_GENERAL"  # from the class
        events = w.get(f"/api/assets/{asset['id']}/events").json()
        assert [e["event_type"] for e in events] == ["acquire", "commission"]
        assert asset["bases"][0]["life_source"] == "schedule_ii_standard" and asset["open_findings"] == 0

    def test_ppe_intangible_and_rou_share_one_asset_table(self, w):
        new_asset(w, "A-PPE")
        new_asset(w, "A-INT", asset_class_id=w.ia, description="ERP licence")
        new_asset(w, "A-ROU", asset_class_id=w.rou, description="Head office lease")
        everything = w.get("/api/assets", params={"entity_id": w.eid}).json()
        assert {a["asset_category"] for a in everything} == {"ppe", "intangible", "rou"}
        assert [a["code"] for a in w.get("/api/assets", params={"entity_id": w.eid, "asset_category": "rou"}).json()] == ["A-ROU"]
        assert w.db.scalar(text("SELECT count(DISTINCT asset_category) FROM asset WHERE entity_id = :e"), {"e": w.eid}) == 3

    def test_cut_over_asset_with_opening_balances_on_both_bases(self, w):
        response = new_asset(w, "OLD-1", acquired_on="2019-06-01", put_to_use_on="2019-07-15", cost="500000.00",
                             opening_balances=[
                                 {"basis": "schedule_ii", "occurred_on": "2026-04-01", "amount": "500000.00",
                                  "accumulated_depreciation": "240000.00"},
                                 {"basis": "ind_as", "occurred_on": "2026-04-01", "amount": "500000.00",
                                  "accumulated_depreciation": "255000.00", "evidence": "Audited FS 31-Mar-2026"}],
                             bases=[basis_body("15"), basis_body("14", basis="ind_as", life_justification="Technical estimate")])
        assert response.status_code == 201, response.text
        asset = response.json()
        assert asset["acquired_on"] == "2019-06-01" and asset["put_to_use_on"] == "2019-07-15"  # historical dates kept
        events = w.get(f"/api/assets/{asset['id']}/events").json()
        assert [(e["event_type"], e["basis"]) for e in events] == [("opening_balance", "schedule_ii"), ("opening_balance", "ind_as")]
        assert Decimal(events[1]["accumulated_depreciation"]) == Decimal("255000.00")

    def test_a_second_opening_balance_for_the_same_basis_is_refused(self, w):
        asset = new_asset(w, "OLD-2", opening_balances=[
            {"basis": "schedule_ii", "occurred_on": "2026-04-01", "amount": "1.00", "accumulated_depreciation": "0"}]).json()
        again = w.post(f"/api/assets/{asset['id']}/events", {
            "event_type": "opening_balance", "basis": "schedule_ii", "occurred_on": "2026-04-01", "amount": "5.00",
            "accumulated_depreciation": "0"})
        assert again.status_code == 409
        twice = new_asset(w, "OLD-3", opening_balances=[
            {"basis": "ind_as", "occurred_on": "2026-04-01", "amount": "1", "accumulated_depreciation": "0"},
            {"basis": "ind_as", "occurred_on": "2026-04-01", "amount": "1", "accumulated_depreciation": "0"}])
        assert twice.status_code == 422

    def test_registration_checks(self, w):
        assert new_asset(w, asset_class_id=999999).status_code == 422
        assert new_asset(w, schedule_ii_class_code="SPACESHIP").status_code == 422
        assert new_asset(w, block_class_code="SPACESHIP").status_code == 422
        assert new_asset(w, put_to_use_on="2026-01-01").status_code == 422  # before acquired_on
        assert new_asset(w, is_component=True).status_code == 422  # a component needs a parent
        assert new_asset(w, cost="10.123").status_code == 422  # more than two decimal places
        assert new_asset(w, shift_type="quadruple").status_code == 422
        assert new_asset(w, "DUP").status_code == 201
        assert new_asset(w, "DUP").status_code == 409

    def test_a_class_from_another_entity_cannot_be_used(self, w):
        other = w.post("/api/entities", {"code": "OTHER", "name": "Other Ltd", "framework": "as"}).json()["id"]
        assert w.post("/api/assets", {"entity_id": other, "code": "X", "description": "x", "asset_class_id": w.pm}).status_code == 422

    def test_asset_class_codes_must_exist_in_the_rule_library(self, w):
        bad = w.post("/api/asset-classes", {"entity_id": w.eid, "code": "BAD", "name": "bad", "asset_category": "ppe",
                                            "schedule_ii_class_code": "NOPE"})
        assert bad.status_code == 422 and "NOPE" in bad.json()["detail"]

    def test_shift_and_additional_depreciation_flags_are_stored(self, w):
        asset = new_asset(w, shift_type="double", is_additional_dep_eligible=True).json()
        assert asset["shift_type"] == "double" and asset["is_additional_dep_eligible"] is True

    def test_component_states_default_to_not_assessed(self, w):
        assert new_asset(w).json()["component_state"] == "not_assessed"

    def test_read_only_users_cannot_register_but_can_read(self, w):
        viewer = make_user(w.db, "read_only")
        w.db.commit()
        headers = {"X-User-Id": str(viewer.id)}
        body = {"entity_id": w.eid, "code": "V", "description": "v", "asset_class_id": w.pm}
        assert w.client.post("/api/assets", json=body, headers=headers).status_code == 403
        assert w.client.get("/api/assets", params={"entity_id": w.eid}, headers=headers).status_code == 200


# ================================================================================================= findings (test 5) =
class TestNonStandardLifeFinding:
    def test_standard_life_raises_nothing(self, w):
        new_asset(w, bases=[basis_body("15")])
        assert findings(w) == []

    def test_departing_life_without_justification_raises_a_defect(self, w):
        asset = new_asset(w, bases=[basis_body("12")]).json()
        assert asset["open_findings"] == 1
        raised = findings(w, status="open")
        assert len(raised) == 1
        f = raised[0]
        assert f["finding_type"] == "NON_STANDARD_LIFE_NO_JUSTIFICATION" and f["severity"] == "defect"
        assert f["subject_table"] == "asset_basis" and f["subject_id"] == asset["bases"][0]["id"]
        assert f["details"]["standard_life_years"] == "15.00" and f["details"]["life_years_used"] == "12.00"
        assert "Schedule II" in f["message"] and f["created_by"] == w.user.id
        assert asset["bases"][0]["life_source"] == "custom"  # accepted and stored, but flagged - not silently OK

    def test_blank_justification_still_counts_as_empty(self, w):
        asset = new_asset(w, bases=[basis_body("12", life_justification="   ")]).json()
        assert asset["open_findings"] == 1

    def test_a_justification_resolves_the_defect_and_keeps_the_history(self, w):
        asset = new_asset(w, bases=[basis_body("12")]).json()
        fixed = w.put(f"/api/assets/{asset['id']}/bases/schedule_ii",
                      basis_body("12", life_justification="Two-shift use per OEM report dated 2026-03-01"))
        assert fixed.status_code == 200 and fixed.json()["version"] == 2
        assert findings(w, status="open") == []
        resolved = findings(w, status="resolved")
        assert len(resolved) == 1 and resolved[0]["resolved_at"] is not None  # kept, never deleted

    def test_going_back_to_standard_resolves_and_life_source_follows(self, w):
        asset = new_asset(w, bases=[basis_body("12")]).json()
        back = w.put(f"/api/assets/{asset['id']}/bases/schedule_ii", basis_body("15", **FIX)).json()
        assert back["life_source"] == "schedule_ii_standard" and findings(w, status="open") == []

    def test_the_same_problem_is_never_open_twice_but_can_return(self, w):
        asset = new_asset(w, bases=[basis_body("12")]).json()
        url = f"/api/assets/{asset['id']}/bases/schedule_ii"
        w.put(url, basis_body("12"))
        assert len(findings(w, status="open")) == 1  # saving the same defect again does not duplicate it
        w.put(url, basis_body("12", life_justification="ok"))
        w.put(url, basis_body("11", **FIX))  # the justification was removed again by this save
        both = findings(w)
        assert [f["status"] for f in both] == ["resolved", "open"]

    def test_residual_above_five_percent_needs_a_justification(self, w):
        asset = new_asset(w, bases=[basis_body("15", residual="50000.00")]).json()  # exactly 5% of 10,00,000
        assert asset["open_findings"] == 0
        url = f"/api/assets/{asset['id']}/bases/schedule_ii"
        w.put(url, basis_body("15", residual="50000.01", **FIX))
        f = findings(w, status="open")
        assert [x["finding_type"] for x in f] == ["RESIDUAL_ABOVE_LIMIT_NO_JUSTIFICATION"]
        w.put(url, basis_body("15", residual="150000.00", residual_justification="Scrap value quote from dealer", **FIX))
        assert findings(w, status="open") == []

    def test_intangibles_and_rou_are_not_tested_against_schedule_ii_lives(self, w):
        a = new_asset(w, "I-1", asset_class_id=w.ia, bases=[basis_body("3", method="straight_line")]).json()
        r = new_asset(w, "R-1", asset_class_id=w.rou, bases=[basis_body("7")]).json()
        assert a["open_findings"] == 0 and r["open_findings"] == 0

    def test_a_regulator_notified_life_is_not_a_departure(self, w):
        asset = new_asset(w, bases=[basis_body("9", life_source="regulator_notified")]).json()
        assert asset["open_findings"] == 0 and asset["bases"][0]["life_source"] == "regulator_notified"

    def test_a_ppe_asset_without_a_schedule_ii_class_is_warned(self, w):
        bare = w.post("/api/asset-classes", {"entity_id": w.eid, "code": "BARE", "name": "Unclassified", "asset_category": "ppe"}).json()
        asset = new_asset(w, "B-1", asset_class_id=bare["id"], bases=[basis_body("15")]).json()
        f = findings(w, status="open")
        assert [(x["finding_type"], x["severity"]) for x in f] == [("SCHEDULE_II_CLASS_MISSING", "warning")]
        assert asset["open_findings"] == 1

    def test_findings_can_be_filtered(self, w):
        new_asset(w, "F-1", bases=[basis_body("12")])
        new_asset(w, "F-2", bases=[basis_body("15", residual="900000.00")])
        assert len(findings(w)) == 2
        assert len(findings(w, finding_type="NON_STANDARD_LIFE_NO_JUSTIFICATION")) == 1
        assert w.get("/api/findings", params={"entity_id": w.eid, "status": "bogus"}).status_code == 422

    def test_a_basis_url_and_body_must_agree(self, w):
        asset = new_asset(w).json()
        assert w.put(f"/api/assets/{asset['id']}/bases/ind_as", basis_body("15")).status_code == 422

    def test_findings_are_audited(self, w):
        new_asset(w, bases=[basis_body("12")])
        row = w.db.scalars(select(AuditLog).where(AuditLog.table_name == "finding", AuditLog.action == "INSERT")).first()
        assert row is not None and row.user_id == w.user.id


# ================================================================================================= events ===========
class TestEvents:
    def _asset(self, w):
        return new_asset(w, bases=[basis_body("15")]).json()

    def test_every_event_type_can_be_recorded(self, w):
        a = self._asset(w)
        url = f"/api/assets/{a['id']}/events"
        cases = [
            {"event_type": "improve", "occurred_on": "2026-08-01", "amount": "50000.00"},
            {"event_type": "revalue", "occurred_on": "2026-09-01", "amount": "1200000.00", "valuer": "V. Kumar",
             "valuer_registration": "IBBI/RV/01/2019/1234", "is_registered_valuer": True},
            {"event_type": "impair", "occurred_on": "2026-10-01", "amount": "20000.00", "evidence": "Fire damage report 12/2026"},
            {"event_type": "transfer", "occurred_on": "2026-11-01", "to_location": "Plant 2"},
            {"event_type": "dispose", "occurred_on": "2026-12-01", "consideration": "300000.00"},
        ]
        for body in cases:
            response = w.post(url, body)
            assert response.status_code == 201, (body, response.text)
        kinds = [e["event_type"] for e in w.get(url).json()]
        assert kinds == ["acquire", "commission", "improve", "revalue", "impair", "transfer", "dispose"]
        assert w.get(f"/api/assets/{a['id']}").json()["disposed_on"] == "2026-12-01"

    def test_event_shape_rules(self, w):
        a = self._asset(w)
        url = f"/api/assets/{a['id']}/events"
        base = {"event_type": "improve", "occurred_on": "2026-08-01", "amount": "1.00"}
        assert w.post(url, {"event_type": "opening_balance", "occurred_on": "2026-04-01"}).status_code == 422  # no basis
        assert w.post(url, {"event_type": "opening_balance", "basis": "ind_as", "occurred_on": "2026-04-01"}).status_code == 422
        assert w.post(url, base | {"accumulated_depreciation": "5.00"}).status_code == 422
        assert w.post(url, base | {"basis": "ind_as"}).status_code == 422
        assert w.post(url, base | {"available_for_use_on": "2026-08-01"}).status_code == 422
        assert w.post(url, base | {"amount": "1.234"}).status_code == 422
        assert w.post(url, {"event_type": "explode", "occurred_on": "2026-08-01"}).status_code == 422

    def test_tax_cost_adjustment_needs_a_reason(self, w):
        a = self._asset(w)
        url = f"/api/assets/{a['id']}/events"
        body = {"event_type": "improve", "occurred_on": "2026-08-01", "amount": "118000.00", "tax_adjustment": "-18000.00"}
        assert w.post(url, body).status_code == 422
        ok = w.post(url, body | {"tax_adjustment_reason": "GST input credit claimed"})
        assert ok.status_code == 201 and Decimal(ok.json()["tax_adjustment"]) == Decimal("-18000.00")

    def test_only_one_effective_acquire_commission_or_dispose(self, w):
        a = self._asset(w)
        url = f"/api/assets/{a['id']}/events"
        assert w.post(url, {"event_type": "acquire", "occurred_on": "2026-04-21", "amount": "5.00"}).status_code == 409
        assert w.post(url, {"event_type": "commission", "occurred_on": "2026-06-01"}).status_code == 409
        assert w.post(url, {"event_type": "dispose", "occurred_on": "2026-12-01"}).status_code == 201
        assert w.post(url, {"event_type": "dispose", "occurred_on": "2026-12-02"}).status_code == 409

    def test_date_order_is_enforced(self, w):
        a = self._asset(w)
        url = f"/api/assets/{a['id']}/events"
        assert w.post(url, {"event_type": "dispose", "occurred_on": "2026-05-01"}).status_code == 422  # before put to use
        w.post(url, {"event_type": "dispose", "occurred_on": "2026-12-01"})
        assert w.post(url, {"event_type": "improve", "occurred_on": "2027-01-01", "amount": "1.00"}).status_code == 422

    def test_a_viewer_cannot_post_events(self, w):
        a = self._asset(w)
        viewer = make_user(w.db, "read_only")
        w.db.commit()
        response = w.client.post(f"/api/assets/{a['id']}/events", headers={"X-User-Id": str(viewer.id)},
                                 json={"event_type": "improve", "occurred_on": "2026-08-01", "amount": "1.00"})
        assert response.status_code == 403

    def test_unknown_asset_or_event_is_404(self, w):
        assert w.get("/api/assets/999999/events").status_code == 404
        assert w.post("/api/events/999999/correct", {"correction_reason": "x y z"}).status_code == 404


class TestCorrections:
    """The client changes the put-to-use date, as clients do in March."""

    def _commission(self, w, asset):
        return next(e for e in w.get(f"/api/assets/{asset['id']}/events").json() if e["event_type"] == "commission")

    def test_correcting_the_put_to_use_date_supersedes_the_old_event_and_moves_the_asset_date(self, w):
        asset = new_asset(w, bases=[basis_body("15")], put_to_use_on="2026-05-10").json()
        old = self._commission(w, asset)
        response = w.post(f"/api/events/{old['id']}/correct", {"occurred_on": "2026-12-15",
                                                                "correction_reason": "Client confirmed commissioning in December"})
        assert response.status_code == 201, response.text
        new = response.json()
        assert new["supersedes_event_id"] == old["id"] and new["occurred_on"] == "2026-12-15" and new["is_effective"] is True
        assert new["correction_reason"] == "Client confirmed commissioning in December"

        refreshed = w.get(f"/api/assets/{asset['id']}").json()
        assert refreshed["put_to_use_on"] == "2026-12-15" and refreshed["available_for_use_on"] == "2026-12-15"
        assert refreshed["version"] > asset["version"]

        history = w.get(f"/api/assets/{asset['id']}/events").json()
        assert [e["event_type"] for e in history] == ["acquire", "commission", "commission"] or len(history) == 3
        old_row = next(e for e in history if e["id"] == old["id"])
        assert old_row["is_effective"] is False and old_row["superseded_by_event_id"] == new["id"]
        assert old_row["occurred_on"] == "2026-05-10"  # the original is untouched
        current = w.get(f"/api/assets/{asset['id']}/events", params={"include_superseded": "false"}).json()
        assert [e["id"] for e in current if e["event_type"] == "commission"] == [new["id"]]

    def test_the_180_day_test_changes_with_the_date_and_is_never_stored(self, w):
        """The tax engine (Stage 5) will derive the test from put_to_use_on; here we show the date alone decides it."""
        year_end = dt.date(2027, 3, 31)
        days = lambda d: (year_end - dt.date.fromisoformat(d)).days + 1
        asset = new_asset(w, put_to_use_on="2026-05-10").json()
        assert days(asset["put_to_use_on"]) >= 180
        old = self._commission(w, asset)
        w.post(f"/api/events/{old['id']}/correct", {"occurred_on": "2026-12-15", "correction_reason": "Date corrected in March"})
        after = w.get(f"/api/assets/{asset['id']}").json()
        assert days(after["put_to_use_on"]) < 180  # same asset, one corrected event, opposite answer
        assert not [k for k in after if "180" in k or "half" in k]  # nothing about the test is stored on the asset

    def test_corrections_chain_and_only_the_latest_can_be_corrected(self, w):
        asset = new_asset(w).json()
        first = self._commission(w, asset)
        second = w.post(f"/api/events/{first['id']}/correct", {"occurred_on": "2026-06-01", "correction_reason": "first fix"}).json()
        again = w.post(f"/api/events/{first['id']}/correct", {"occurred_on": "2026-07-01", "correction_reason": "second fix"})
        assert again.status_code == 409  # that event was already replaced
        third = w.post(f"/api/events/{second['id']}/correct", {"occurred_on": "2026-07-01", "correction_reason": "second fix"})
        assert third.status_code == 201
        assert w.get(f"/api/assets/{asset['id']}").json()["put_to_use_on"] == "2026-07-01"

    def test_a_correction_needs_a_real_reason_and_cannot_change_the_type(self, w):
        asset = new_asset(w).json()
        old = self._commission(w, asset)
        url = f"/api/events/{old['id']}/correct"
        assert w.post(url, {"occurred_on": "2026-06-01"}).status_code == 422
        assert w.post(url, {"occurred_on": "2026-06-01", "correction_reason": "  "}).status_code == 422
        assert w.post(url, {"occurred_on": "2026-06-01", "correction_reason": "valid reason", "event_type": "dispose"}).status_code == 422

    def test_a_correction_that_breaks_date_order_changes_nothing(self, w):
        asset = new_asset(w).json()
        old = self._commission(w, asset)
        bad = w.post(f"/api/events/{old['id']}/correct", {"occurred_on": "2026-01-01", "correction_reason": "wrong date"})
        assert bad.status_code == 422
        assert w.get(f"/api/assets/{asset['id']}").json()["put_to_use_on"] == "2026-05-10"
        assert len(w.get(f"/api/assets/{asset['id']}/events").json()) == 2

    def test_correcting_the_acquisition_amount_updates_the_cost(self, w):
        asset = new_asset(w, cost="1000000.00").json()
        acquire = next(e for e in w.get(f"/api/assets/{asset['id']}/events").json() if e["event_type"] == "acquire")
        w.post(f"/api/events/{acquire['id']}/correct", {"amount": "1050000.00", "correction_reason": "Freight added by supplier"})
        assert Decimal(w.get(f"/api/assets/{asset['id']}").json()["cost"]) == Decimal("1050000.00")

    def test_correcting_a_cut_over_opening_balance(self, w):
        asset = new_asset(w, "OLD-9", opening_balances=[
            {"basis": "schedule_ii", "occurred_on": "2026-04-01", "amount": "100.00", "accumulated_depreciation": "40.00"}]).json()
        event = w.get(f"/api/assets/{asset['id']}/events").json()[0]
        fixed = w.post(f"/api/events/{event['id']}/correct", {"accumulated_depreciation": "45.00",
                                                              "correction_reason": "Agreed to audited balance sheet"})
        assert fixed.status_code == 201 and fixed.json()["basis"] == "schedule_ii"
        assert Decimal(fixed.json()["accumulated_depreciation"]) == Decimal("45.00")

    def test_a_late_date_correction_can_change_which_findings_apply(self, w):
        """Corrections re-test the bases: this life has a justification, so no defect appears or disappears wrongly."""
        asset = new_asset(w, bases=[basis_body("12", life_justification="OEM report")]).json()
        old = self._commission(w, asset)
        w.post(f"/api/events/{old['id']}/correct", {"occurred_on": "2026-06-01", "correction_reason": "date fix"})
        assert findings(w, status="open") == []

    def test_the_database_itself_guards_corrections(self, w):
        a1 = new_asset(w, "G-1").json()
        a2 = new_asset(w, "G-2").json()
        e1 = next(e for e in w.get(f"/api/assets/{a1['id']}/events").json() if e["event_type"] == "commission")
        # a correction aimed at another asset's event, or of another type, is refused by a trigger
        assert "same asset" in fails(w.db, lambda: w.db.add(AssetEvent(
            entity_id=w.eid, asset_id=a2["id"], event_type="commission", occurred_on=dt.date(2026, 6, 1),
            supersedes_event_id=e1["id"], correction_reason="wrong asset")))
        assert "same asset" in fails(w.db, lambda: w.db.add(AssetEvent(
            entity_id=w.eid, asset_id=a1["id"], event_type="improve", occurred_on=dt.date(2026, 6, 1), amount=Decimal("1"),
            supersedes_event_id=e1["id"], correction_reason="wrong type")))
        # a correction needs a reason, and an event can be replaced only once
        assert "correction_needs_reason" in fails(w.db, lambda: w.db.add(AssetEvent(
            entity_id=w.eid, asset_id=a1["id"], event_type="commission", occurred_on=dt.date(2026, 6, 1),
            supersedes_event_id=e1["id"])))
        w.db.add(AssetEvent(entity_id=w.eid, asset_id=a1["id"], event_type="commission", occurred_on=dt.date(2026, 6, 1),
                            supersedes_event_id=e1["id"], correction_reason="first"))
        w.db.flush()
        w.db.commit()
        assert "ux_asset_event_supersedes" in fails(w.db, lambda: w.db.add(AssetEvent(
            entity_id=w.eid, asset_id=a1["id"], event_type="commission", occurred_on=dt.date(2026, 7, 1),
            supersedes_event_id=e1["id"], correction_reason="second")))

    def test_events_stay_append_only_through_the_database(self, w):
        asset = new_asset(w).json()
        event = w.get(f"/api/assets/{asset['id']}/events").json()[0]
        assert "append-only" in fails(w.db, lambda: w.db.execute(
            text("UPDATE asset_event SET amount = 1 WHERE id = :i"), {"i": event["id"]}))


# ================================================================================================= blocks ===========
class TestBlocks:
    def _block(self, w, **over):
        body = {"entity_id": w.eid, "block_class_code": "PM_GENERAL", "tax_year_start": 2026, "opening_wdv": "4000000.00"} | over
        return w.post("/api/blocks", body)

    def test_create_a_block_for_2026_27_uses_the_2026_rules(self, w):
        response = self._block(w)
        assert response.status_code == 201, response.text
        block = response.json()
        assert Decimal(block["rate_pct"]) == Decimal("15") and Decimal(block["opening_wdv"]) == Decimal("4000000.00")
        assert block["depreciation"] is None and block["closing_wdv"] is None  # not computed until Stage 5
        for field in ("additions_full", "additions_half", "deductions", "additional_dep", "additional_dep_deferred",
                      "additional_dep_brought_forward"):
            assert Decimal(block[field]) == 0
        version = w.db.get(RuleVersion, block["rule_version_id"])
        assert version.version_label == "Income-tax Rules, 2026"

    def test_a_2025_26_block_is_tied_to_the_older_edition(self, w):
        block = self._block(w, tax_year_start=2025).json()
        assert w.db.get(RuleVersion, block["rule_version_id"]).version_label == "Income-tax Rules, 1962"
        assert block["tax_year_start"] == 2025

    def test_years_without_rules_and_unknown_classes_are_refused(self, w):
        assert self._block(w, tax_year_start=2024).status_code == 422
        refused = self._block(w, block_class_code="SPACESHIP")
        assert refused.status_code == 422 and "SPACESHIP" in refused.json()["detail"]

    def test_one_block_per_class_per_year(self, w):
        assert self._block(w).status_code == 201
        assert self._block(w).status_code == 409
        assert self._block(w, tax_year_start=2025).status_code == 201
        assert self._block(w, block_class_code="COMPUTERS" if False else "PM_COMPUTERS_SOFTWARE").status_code == 201

    def test_list_and_get_blocks(self, w):
        a = self._block(w).json()
        self._block(w, tax_year_start=2025)
        self._block(w, block_class_code="FURNITURE")
        assert len(w.get("/api/blocks", params={"entity_id": w.eid}).json()) == 3
        only_2026 = w.get("/api/blocks", params={"entity_id": w.eid, "tax_year_start": 2026}).json()
        assert {b["block_class_code"] for b in only_2026} == {"PM_GENERAL", "FURNITURE"}
        assert w.get(f"/api/blocks/{a['id']}").json()["id"] == a["id"]
        assert w.get("/api/blocks/999999").status_code == 404

    def test_opening_figures_can_be_changed_until_the_block_is_computed(self, w):
        block = self._block(w).json()
        patched = w.patch(f"/api/blocks/{block['id']}", {"opening_wdv": "4100000.00", "additional_dep_brought_forward": "25000.00"})
        assert patched.status_code == 200
        body = patched.json()
        assert Decimal(body["opening_wdv"]) == Decimal("4100000.00") and body["version"] == block["version"] + 1
        assert Decimal(body["additional_dep_brought_forward"]) == Decimal("25000.00")
        w.db.execute(text("UPDATE block SET depreciation = 1, closing_wdv = 2 WHERE id = :i"), {"i": block["id"]})
        w.db.flush()
        assert w.patch(f"/api/blocks/{block['id']}", {"opening_wdv": "1.00"}).status_code == 409

    def test_amounts_cannot_be_negative_or_have_fractions_of_a_paisa(self, w):
        assert self._block(w, opening_wdv="-1").status_code == 422
        assert self._block(w, opening_wdv="1.005").status_code == 422

    def test_blocks_are_audited_and_read_only_users_cannot_create(self, w):
        block = self._block(w).json()
        audit = w.db.scalars(select(AuditLog).where(AuditLog.table_name == "block", AuditLog.row_id == str(block["id"]))).one()
        assert audit.action == "INSERT" and audit.user_id == w.user.id
        viewer = make_user(w.db, "read_only")
        w.db.commit()
        refused = w.client.post("/api/blocks", headers={"X-User-Id": str(viewer.id)},
                                json={"entity_id": w.eid, "block_class_code": "FURNITURE", "tax_year_start": 2026})
        assert refused.status_code == 403

    def test_the_block_carries_the_deferred_additional_depreciation_field(self, w):
        assert "additional_dep_deferred" in self._block(w).json()
