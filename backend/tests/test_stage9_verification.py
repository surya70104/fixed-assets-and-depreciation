"""Stage 9: the physical verification programme - coverage against a cycle, who checked what and when, what was found, and
what was done about it."""
from __future__ import annotations

import datetime as dt
from types import SimpleNamespace

import pytest
from sqlalchemy import select, text

from app.models import Asset, AuditLog, Finding, VerificationProgramme
from app.services.verification import cycle_end
from tests.conftest import make_user
from tests.test_schema import fails
from tests.test_stage3 import basis_body, new_asset, w  # noqa: F401  (w is a fixture)

TODAY = dt.date.today()
START = TODAY - dt.timedelta(days=60)
CHECKED = TODAY - dt.timedelta(days=10)
OPEN_KIND = "VERIFICATION_DISCREPANCY_OPEN"
MISSED_KIND = "VERIFICATION_INCOMPLETE"
OLD = {"acquired_on": "2020-04-01", "put_to_use_on": "2020-04-01"}
WHY = "Not at the recorded location; the shift supervisor could not trace it"


# ---------------------------------------------------------------------------------------------- helpers -----------
def make_asset(w, code, cost="100000.00", **over):
    response = new_asset(w, code, cost=cost, **(OLD | {"location": "Plant 1"} | over))
    assert response.status_code == 201, response.text
    return response.json()


def programme(w, name="FY cycle", start=START, months=12, **over):
    return w.post("/api/verification/programmes",
                  {"entity_id": w.eid, "name": name, "cycle_start": start.isoformat(), "cycle_months": months} | over)


def plan(w, codes_and_costs=(("A", "100000.00"), ("B", "300000.00")), **kw):
    """Assets plus a running programme with all of them selected."""
    assets = {code: make_asset(w, code, cost) for code, cost in codes_and_costs}
    pid = programme(w, **kw).json()["id"]
    assert w.post(f"/api/verification/programmes/{pid}/items", {"asset_ids": [a["id"] for a in assets.values()]}).status_code == 201
    return SimpleNamespace(pid=pid, assets=assets, items={i["asset_code"]: i["item_id"] for i in view(w, pid)["items"]})


def view(w, pid):
    return w.get(f"/api/verification/programmes/{pid}").json()


def check(w, item_id, *, on=CHECKED, found=True, **over):
    body = {"verified_by": "R. Kumar", "verified_on": on.isoformat(), "found": found} | over
    return w.post(f"/api/verification/items/{item_id}/verifications", body)


def treat(w, item_id, *, materiality="material", status="dealt_with", note="Located at Plant 2; register updated", **over):
    body = {"materiality": materiality, "status": status, "action_note": note, "treated_on": TODAY.isoformat()} | over
    return w.post(f"/api/verification/items/{item_id}/treatments", body)


def item(w, p, code):
    return next(i for i in view(w, p.pid)["items"] if i["asset_code"] == code)


def open_findings(w, kind=OPEN_KIND):
    return w.get("/api/findings", params={"entity_id": w.eid, "finding_type": kind, "status": "open"}).json()


# ================================================================================================= the cycle ==========
class TestProgramme:
    @pytest.mark.parametrize("start,months,end", [
        (dt.date(2026, 4, 1), 12, dt.date(2027, 3, 31)), (dt.date(2026, 4, 1), 36, dt.date(2029, 3, 31)),
        (dt.date(2026, 1, 31), 1, dt.date(2026, 2, 28)), (dt.date(2027, 3, 1), 12, dt.date(2028, 2, 29)),
        (dt.date(2026, 10, 15), 3, dt.date(2027, 1, 14))])
    def test_the_cycle_end_is_worked_out_from_its_length(self, start, months, end):
        assert cycle_end(VerificationProgramme(cycle_start=start, cycle_months=months)) == end

    def test_the_length_must_be_given_there_is_no_default(self, w):
        body = {"entity_id": w.eid, "name": "X", "cycle_start": START.isoformat()}
        assert w.post("/api/verification/programmes", body).status_code == 422
        for months in (0, 121):
            assert programme(w, months=months).status_code == 422

    def test_a_cycle_over_three_years_is_allowed_but_flagged(self, w):
        assert view(w, programme(w, "ok", months=36).json()["id"])["long_cycle"] is False
        assert view(w, programme(w, "long", months=37).json()["id"])["long_cycle"] is True

    def test_names_are_unique_and_not_blank(self, w):
        assert programme(w).status_code == 201
        assert programme(w).status_code == 409
        assert programme(w, "   ").status_code == 422


# ================================================================================================= selecting ==========
class TestSelection:
    def test_only_physical_whole_assets_of_the_cycle_can_be_selected(self, w):
        software = new_asset(w, "SOFT", asset_class_id=w.ia).json()
        gone = make_asset(w, "GONE")
        w.post(f"/api/assets/{gone['id']}/events", {"event_type": "dispose", "occurred_on": (START - dt.timedelta(days=5)).isoformat(), "consideration": "1.00"})
        later = new_asset(w, "LATER", acquired_on=(TODAY + dt.timedelta(days=500)).isoformat(), put_to_use_on=None).json()
        new_asset(w, "M", cost="500000.00", bases=[basis_body("15")], components=[
            {"code": "M-PART", "description": "Motor", "cost": "100000.00", "bases": [basis_body("15")]}])
        motor = next(a for a in w.get("/api/assets", params={"entity_id": w.eid}).json() if a["code"] == "M-PART")
        pid = programme(w).json()["id"]
        for asset, words in ((software, "intangible"), (gone, "before the cycle"), (later, "after the cycle"), (motor, "component")):
            response = w.post(f"/api/verification/programmes/{pid}/items", {"asset_ids": [asset["id"]]})
            assert response.status_code == 422 and words in response.json()["detail"], asset["code"]
        assert [c["asset_code"] for c in view(w, pid)["not_selected"]] == ["M"]
        assert view(w, pid)["not_selected"][0]["whole_cost"] == "500000.00"  # the parts are included

    def test_all_or_nothing_and_repeats_are_skipped(self, w):
        a = make_asset(w, "A")
        software = new_asset(w, "SOFT", asset_class_id=w.ia).json()
        pid = programme(w).json()["id"]
        url = f"/api/verification/programmes/{pid}/items"
        assert w.post(url, {"asset_ids": [a["id"], software["id"]]}).status_code == 422
        assert view(w, pid)["items"] == []
        assert w.post(url, {"asset_ids": [a["id"], a["id"]]}).json() == {"added": 1}
        assert w.post(url, {"asset_ids": [a["id"]]}).json() == {"added": 0}
        assert w.post(url, {"asset_ids": [999999]}).status_code == 422
        assert w.post(url, {"asset_ids": [a["id"]], "planned_by": "1999-01-01"}).status_code == 422

    def test_a_plan_can_be_removed_only_while_nothing_is_recorded(self, w):
        p = plan(w)
        assert w.client.delete(f"/api/verification/items/{p.items['B']}", headers=w.headers).status_code == 204
        assert check(w, p.items["A"]).status_code == 201
        assert w.client.delete(f"/api/verification/items/{p.items['A']}", headers=w.headers).status_code == 409
        assert w.client.delete(f"/api/verification/programmes/{p.pid}", headers=w.headers).status_code == 409
        empty = programme(w, "empty").json()["id"]
        assert w.client.delete(f"/api/verification/programmes/{empty}", headers=w.headers).status_code == 204


# ================================================================================================= coverage ===========
class TestCoverage:
    def test_coverage_is_measured_by_count_and_by_cost_against_the_plan_and_the_register(self, w):
        p = plan(w)
        make_asset(w, "C", "600000.00")  # in the register, not selected
        check(w, p.items["A"])
        r = view(w, p.pid)
        assert r["required"] == {"count": 2, "cost": "400000.00"} and r["verified_in_cycle"] == {"count": 1, "cost": "100000.00"}
        assert r["plan_coverage_pct"] == "50.00" and r["plan_coverage_cost_pct"] == "25.00"
        assert r["register_total"] == {"count": 3, "cost": "1000000.00"}
        assert r["register_coverage_pct"] == "33.33" and r["register_coverage_cost_pct"] == "10.00"
        assert [c["asset_code"] for c in r["not_selected"]] == ["C"]
        assert {i["asset_code"]: i["status"] for i in r["items"]} == {"A": "verified", "B": "pending"}

    def test_nothing_selected_is_no_percentage_not_zero_or_full(self, w):
        r = view(w, programme(w).json()["id"])
        assert r["plan_coverage_pct"] is None and r["register_coverage_pct"] is None

    def test_a_check_after_the_cycle_ended_is_shown_as_late_and_does_not_count_as_covered(self, w):
        p = plan(w, start=TODAY - dt.timedelta(days=100), months=1)
        late = check(w, p.items["A"], on=TODAY - dt.timedelta(days=1))
        assert late.status_code == 201
        r = view(w, p.pid)
        assert r["verified_late"]["count"] == 1 and r["verified_in_cycle"]["count"] == 0 and r["plan_coverage_pct"] == "0.00"
        assert item(w, p, "A")["late"] is True

    def test_an_ended_cycle_with_unchecked_assets_raises_a_finding_that_closes_when_they_are_checked(self, w):
        p = plan(w, start=TODAY - dt.timedelta(days=100), months=1)
        assert {i["status"] for i in view(w, p.pid)["items"]} == {"overdue"}
        found = open_findings(w, MISSED_KIND)
        assert len(found) == 1 and "A, B" in found[0]["message"] and found[0]["severity"] == "defect"
        check(w, p.items["A"])
        assert open_findings(w, MISSED_KIND)[0]["details"]["assets"] == ["B"]
        check(w, p.items["B"])
        assert open_findings(w, MISSED_KIND) == []

    def test_a_running_cycle_raises_nothing_for_assets_still_to_be_checked(self, w):
        p = plan(w)
        w.post(f"/api/verification/programmes/{p.pid}/recheck", {})
        assert open_findings(w, MISSED_KIND) == []

    def test_an_asset_disposed_of_before_anyone_checked_it_is_shown_apart_not_counted(self, w):
        p = plan(w)
        w.post(f"/api/assets/{p.assets['B']['id']}/events", {"event_type": "dispose", "occurred_on": CHECKED.isoformat(), "consideration": "1.00"})
        r = view(w, p.pid)
        assert item(w, p, "B")["status"] == "disposed_unverified"
        assert r["required"]["count"] == 1 and r["register_total"]["count"] == 1 and r["ppe_facts"]["selected"] == 1

    def test_disposing_of_an_asset_after_the_cycle_ended_does_not_hide_that_it_was_missed(self, w):
        p = plan(w, start=TODAY - dt.timedelta(days=100), months=1)
        w.post(f"/api/assets/{p.assets['B']['id']}/events", {"event_type": "dispose", "occurred_on": CHECKED.isoformat(), "consideration": "1.00"})
        assert item(w, p, "B")["status"] == "overdue" and view(w, p.pid)["required"]["count"] == 2
        assert open_findings(w, MISSED_KIND)[0]["details"]["assets"] == ["A", "B"]


# ================================================================================================= recording ==========
class TestRecording:
    def test_who_when_and_what_was_found_are_kept_with_what_the_register_said(self, w):
        p = plan(w)
        body = check(w, p.items["A"], observed_location="plant 1 ", observed_quantity="1", evidence="Photo 14").json()
        assert body["verified_by"] == "R. Kumar" and body["verified_on"] == CHECKED.isoformat() and body["found"] is True
        assert body["register_location"] == "Plant 1" and body["register_quantity"] == "1.000" and body["evidence"] == "Photo 14"

    @pytest.mark.parametrize("over,words", [
        ({"observed_location": "Plant 2"}, "register says"),
        ({"observed_quantity": "0"}, "differs from the register"),
        ({"found": False}, "10 characters"),
        ({"found": False, "discrepancy_type": "location", "discrepancy_note": WHY}, "missing"),
        ({"found": False, "discrepancy_note": WHY, "observed_location": "Plant 1"}, "no observed location"),
        ({"discrepancy_type": "missing", "discrepancy_note": WHY}, "not found"),
        ({"discrepancy_type": "condition", "discrepancy_note": "bad"}, "10 characters"),
        ({"verified_by": "   "}, "who verified"),
        ({"verified_on": (TODAY + dt.timedelta(days=1)).isoformat()}, "future"),
        ({"verified_on": (START - dt.timedelta(days=1)).isoformat()}, "cycle began"),
    ])
    def test_a_difference_cannot_be_saved_silently(self, w, over, words):
        p = plan(w)
        body = {"verified_by": "R. Kumar", "verified_on": CHECKED.isoformat(), "found": True} | over
        response = w.post(f"/api/verification/items/{p.items['A']}/verifications", body)
        assert response.status_code == 422 and words in response.json()["detail"], response.text
        assert item(w, p, "A")["status"] == "pending"

    def test_not_found_is_a_missing_discrepancy_and_the_register_is_left_alone(self, w):
        p = plan(w)
        before = w.get(f"/api/assets/{p.assets['A']['id']}").json()
        assert check(w, p.items["A"], found=False, discrepancy_note=WHY).json()["discrepancy_type"] == "missing"
        after = w.get(f"/api/assets/{p.assets['A']['id']}").json()
        assert (after["disposed_on"], after["cost"], after["version"]) == (None, before["cost"], before["version"])
        assert after["open_findings"] == 1
        found = open_findings(w)
        assert len(found) == 1 and found[0]["subject_table"] == "verification_item" and "missing" in found[0]["message"]

    def test_a_correction_needs_a_reason_and_keeps_the_old_record(self, w):
        p = plan(w)
        check(w, p.items["A"], found=False, discrepancy_note=WHY)
        assert check(w, p.items["A"]).status_code == 422
        assert check(w, p.items["A"], correction_reason="Found in the store room next day").status_code == 201
        assert item(w, p, "A")["status"] == "verified" and open_findings(w) == []
        history = w.get(f"/api/verification/items/{p.items['A']}/history").json()
        assert [h["record"]["found"] for h in history] == [False, True]

    def test_records_and_treatments_cannot_be_edited_or_deleted_and_are_audited(self, w):
        p = plan(w)
        check(w, p.items["A"], found=False, discrepancy_note=WHY)
        treat(w, p.items["A"])
        for table in ("verification", "verification_treatment"):
            for statement in (f"UPDATE {table} SET version = 9", f"DELETE FROM {table}"):
                fails(w.db, lambda: w.db.execute(text(statement)))
        for table in ("verification_programme", "verification_item"):
            fails(w.db, lambda: w.db.execute(text(f"UPDATE {table} SET version = 9")))
        logged = {a.table_name for a in w.db.scalars(select(AuditLog).where(AuditLog.user_id == w.user.id))}
        assert {"verification_programme", "verification_item", "verification", "verification_treatment"} <= logged

    @pytest.mark.parametrize("columns", [
        "found = false, discrepancy_type = NULL", "found = false, discrepancy_type = 'location', discrepancy_note = 'x'",
        "found = true, discrepancy_type = 'condition', discrepancy_note = '  '"])
    def test_the_database_itself_refuses_an_inconsistent_record(self, w, columns):
        p = plan(w)
        values = {"found": "true", "discrepancy_type": "NULL", "discrepancy_note": "NULL"}
        values |= dict(part.split(" = ", 1) for part in columns.split(", "))
        sql = (f"INSERT INTO verification (entity_id, item_id, verified_by, verified_on, register_quantity, "
               f"{', '.join(values)}) VALUES ({w.eid}, {p.items['A']}, 'X', CURRENT_DATE, 1, {', '.join(values.values())})")
        fails(w.db, lambda: w.db.execute(text(sql)))


# ================================================================================================= treatment ==========
class TestTreatment:
    def test_the_finding_stays_open_until_the_discrepancy_is_dealt_with(self, w):
        p = plan(w)
        check(w, p.items["A"], found=False, discrepancy_note=WHY)
        assert treat(w, p.items["A"], materiality="not_decided", status="in_progress", note="Search under way at both plants").status_code == 201
        assert item(w, p, "A")["status"] == "open_discrepancy" and len(open_findings(w)) == 1
        assert treat(w, p.items["A"], materiality="not_decided").status_code == 422  # a person must decide materiality first
        assert treat(w, p.items["A"]).status_code == 201
        assert item(w, p, "A")["status"] == "dealt_with" and open_findings(w) == []
        assert [t["status"] for t in w.get(f"/api/verification/items/{p.items['A']}/history").json()[0]["treatments"]] == ["in_progress", "dealt_with"]

    def test_a_treatment_can_be_reopened_by_a_new_entry(self, w):
        p = plan(w)
        check(w, p.items["A"], found=False, discrepancy_note=WHY)
        treat(w, p.items["A"])
        treat(w, p.items["A"], status="in_progress", note="Reviewer asked for the transfer note")
        assert len(open_findings(w)) == 1

    def test_a_corrected_record_needs_its_own_treatment(self, w):
        p = plan(w)
        check(w, p.items["A"], found=False, discrepancy_note=WHY)
        treat(w, p.items["A"])
        check(w, p.items["A"], discrepancy_type="condition", discrepancy_note="Found, but the casing is cracked",
              correction_reason="It was found, in damaged condition")
        assert item(w, p, "A")["status"] == "open_discrepancy" and item(w, p, "A")["treatment"] is None

    def test_there_must_be_a_discrepancy_to_treat(self, w):
        p = plan(w)
        assert treat(w, p.items["A"]).status_code == 409
        check(w, p.items["A"])
        assert treat(w, p.items["A"]).status_code == 409

    def test_bad_treatments_are_refused(self, w):
        p = plan(w)
        check(w, p.items["A"], found=False, discrepancy_note=WHY)
        assert treat(w, p.items["A"], note="short").status_code == 422
        assert treat(w, p.items["A"], treated_on=(CHECKED - dt.timedelta(days=1)).isoformat()).status_code == 422
        assert treat(w, p.items["A"], treated_on=(TODAY + dt.timedelta(days=1)).isoformat()).status_code == 422

    def test_these_findings_cannot_be_explained_away(self, w):
        p = plan(w)
        check(w, p.items["A"], found=False, discrepancy_note=WHY)
        response = w.post(f"/api/findings/{open_findings(w)[0]['id']}/resolve", {"note": "It is probably fine, ignore"})
        assert response.status_code == 422 and len(open_findings(w)) == 1


# ================================================================================================= CARO facts =========
class TestFactsForCaro3ib:
    def test_the_facts_are_counted_for_property_plant_and_equipment(self, w):
        p = plan(w, (("A", "100000.00"), ("B", "100000.00"), ("C", "100000.00"), ("D", "100000.00")))
        check(w, p.items["A"])
        for code in ("B", "C", "D"):
            check(w, p.items[code], found=False, discrepancy_note=WHY)
        treat(w, p.items["B"], books_adjusted=True)
        treat(w, p.items["C"], status="in_progress")
        facts = view(w, p.pid)["ppe_facts"]
        assert facts == {"in_register": 4, "selected": 4, "verified_in_cycle": 4, "discrepancies": 3, "material": 2,
                         "not_material": 0, "materiality_not_decided": 1, "material_dealt_with": 1, "material_open": 1,
                         "books_adjusted": 1}
        assert view(w, p.pid)["open_discrepancies"] == 2

    def test_right_of_use_assets_are_covered_but_left_out_of_the_ppe_facts(self, w):
        lease = new_asset(w, "LEASE", asset_class_id=w.rou, **OLD).json()
        pid = programme(w).json()["id"]
        w.post(f"/api/verification/programmes/{pid}/items", {"asset_ids": [lease["id"]]})
        assert view(w, pid)["register_total"]["count"] == 1 and view(w, pid)["ppe_facts"]["in_register"] == 0

    def test_the_picker_shows_when_each_asset_was_last_found(self, w):
        p = plan(w)
        check(w, p.items["A"])
        check(w, p.items["B"], found=False, discrepancy_note=WHY)
        second = programme(w, "next").json()["id"]
        last = {c["asset_code"]: c["last_verified_on"] for c in view(w, second)["not_selected"]}
        assert last == {"A": CHECKED.isoformat(), "B": None}


# ================================================================================================= access =============
class TestAccess:
    def test_a_viewer_can_look_but_not_change(self, w):
        p = plan(w)
        viewer = {"X-User-Id": str(make_user(w.db, "read_only").id)}
        w.db.commit()
        assert w.client.get(f"/api/verification/programmes/{p.pid}", headers=viewer).status_code == 200
        body = {"verified_by": "X", "verified_on": CHECKED.isoformat(), "found": True}
        for method, url, payload in (
            ("post", "/api/verification/programmes", {"entity_id": w.eid, "name": "V", "cycle_start": START.isoformat(), "cycle_months": 12}),
            ("post", f"/api/verification/programmes/{p.pid}/items", {"asset_ids": [p.assets["A"]["id"]]}),
            ("post", f"/api/verification/items/{p.items['A']}/verifications", body),
            ("post", f"/api/verification/programmes/{p.pid}/recheck", {}),
        ):
            assert getattr(w.client, method)(url, json=payload, headers=viewer).status_code == 403, url
        assert w.client.delete(f"/api/verification/items/{p.items['A']}", headers=viewer).status_code == 403
        assert w.client.get(f"/api/verification/programmes/{p.pid}").status_code == 401

    def test_one_company_cannot_select_anothers_assets(self, w):
        asset = make_asset(w, "A")
        other = w.post("/api/entities", {"code": "OTHER", "name": "Other Ltd", "framework": "ind_as"}).json()
        pid = w.post("/api/verification/programmes", {"entity_id": other["id"], "name": "X", "cycle_start": START.isoformat(), "cycle_months": 12}).json()["id"]
        assert w.post(f"/api/verification/programmes/{pid}/items", {"asset_ids": [asset["id"]]}).status_code == 422
