"""Stage 11: capital work in progress - ageing, suspended projects, the overdue / over-cost completion schedule, and
intangible assets under development."""
from __future__ import annotations

import ast
import datetime as dt
from decimal import Decimal as D
from pathlib import Path

import pytest
from sqlalchemy import select, text

from app.engines import cwip as engine
from app.models import AuditLog
from tests.conftest import make_user
from tests.test_schema import fails
from tests.test_stage3 import new_asset, w  # noqa: F401  (w is a fixture)
from tests.test_stage6_api import base_assets, flat, make_tb, map_all, r, run  # noqa: F401  (r is a fixture)

TODAY = dt.date.today()
WHY = "Contractor stopped work pending approvals"


def day(s: str) -> dt.date:
    return dt.date.fromisoformat(s)


def ev(i, kind, on, **kw):
    if "amount" in kw:
        kw["amount"] = D(kw["amount"])
    return engine.Event(i, kind, day(on), **kw)


PLAN = engine.Plan(day("2022-01-01"), D("1000000"), day("2025-12-31"))


# ================================================================================================= the engine =========
class TestEngine:
    def test_the_engine_does_not_touch_the_database(self):
        tree = ast.parse(Path(engine.__file__).read_text(encoding="utf-8"))
        modules = {n.module if isinstance(n, ast.ImportFrom) else a.name
                   for n in ast.walk(tree) if isinstance(n, (ast.Import, ast.ImportFrom))
                   for a in (n.names if isinstance(n, ast.Import) else [None])}
        assert not [m for m in modules if m and m.startswith(("sqlalchemy", "app.models", "app.db", "app.services", "fastapi"))]

    @pytest.mark.parametrize("spent,bucket", [
        ("2026-03-31", "under_1"), ("2025-04-01", "under_1"), ("2025-03-31", "years_1_2"), ("2024-04-01", "years_1_2"),
        ("2024-03-31", "years_2_3"), ("2023-04-01", "years_2_3"), ("2023-03-31", "over_3"), ("2019-01-01", "over_3")])
    def test_ageing_boundaries_at_31_march_2026(self, spent, bucket):
        assert engine.bucket_for(day(spent), day("2026-03-31")) == bucket

    def test_the_two_ageing_bases_give_their_own_answers(self):
        events = [ev(1, "spend", "2022-02-01", amount="300000"), ev(2, "spend", "2024-06-01", amount="200000"),
                  ev(3, "spend", "2025-09-01", amount="100000")]
        p = engine.position(PLAN, events, day("2026-03-31"))
        assert p.balance == D(600000)
        assert p.ageing["spend_date"] == {"under_1": D(100000), "years_1_2": D(200000), "years_2_3": 0, "over_3": D(300000)}
        assert p.ageing["project_start"] == {"under_1": 0, "years_1_2": 0, "years_2_3": 0, "over_3": D(600000)}
        for basis in engine.AGEING_BASES:
            assert sum(p.ageing[basis].values()) == p.balance

    def test_status_cost_and_balance_follow_the_events_up_to_the_date(self):
        events = [ev(1, "spend", "2022-02-01", amount="100"), ev(2, "suspend", "2023-01-01"), ev(3, "resume", "2024-01-01"),
                  ev(4, "capitalise", "2025-06-01", asset_id=7)]
        at = lambda d: engine.position(PLAN, events, day(d))
        assert at("2021-12-31").state == "not_started"
        assert at("2023-06-30").state == "suspended" and at("2023-06-30").balance == D(100)
        assert at("2024-06-30").state == "in_progress"
        closed = at("2026-03-31")
        assert (closed.state, closed.balance, closed.cost_to_date, closed.asset_id) == ("capitalised", 0, D(100), 7)
        assert sum(closed.ageing["spend_date"].values()) == 0 and not closed.needs_schedule

    def test_overdue_and_over_cost_are_measured_against_the_original_plan(self):
        events = [ev(1, "spend", "2022-02-01", amount="1000000")]
        on_plan = engine.position(PLAN, events, day("2025-12-31"))
        assert (on_plan.overdue, on_plan.over_cost, on_plan.needs_schedule) == (False, False, False)
        later = events + [ev(2, "spend", "2025-12-01", amount="0.01"),
                          ev(3, "estimate", "2025-12-15", expected_completion=day("2027-06-30"), expected_cost=D(5000000))]
        p = engine.position(PLAN, later, day("2026-03-31"))
        assert p.overdue and p.over_cost and p.completion_bucket == "years_1_2"  # a new estimate does not move the original plan

    def test_an_estimate_that_has_already_passed_is_no_estimate(self):
        events = [ev(1, "spend", "2022-02-01", amount="1"), ev(2, "estimate", "2025-01-01", expected_completion=day("2026-01-31"))]
        assert engine.position(PLAN, events, day("2026-03-31")).completion_bucket is None

    @pytest.mark.parametrize("events,words", [
        ([ev(1, "spend", "2021-12-31", amount="1")], "before the project started"),
        ([ev(1, "resume", "2023-01-01")], "not suspended"),
        ([ev(1, "suspend", "2023-01-01"), ev(2, "suspend", "2023-02-01")], "already suspended"),
        ([ev(1, "capitalise", "2023-01-01")], "no cost"),
        ([ev(1, "spend", "2023-01-01", amount="1"), ev(2, "capitalise", "2023-02-01"), ev(3, "spend", "2023-03-01", amount="1")], "Nothing can follow"),
        ([ev(1, "spend", "2023-01-01", amount="1"), ev(2, "write_off", "2023-02-01"), ev(3, "capitalise", "2023-03-01")], "Nothing can follow"),
    ])
    def test_an_impossible_story_is_refused(self, events, words):
        with pytest.raises(engine.CwipError, match=words):
            engine.check_timeline(PLAN, events)


# ================================================================================================= helpers ==========
def project(w, code="P1", *, kind="ppe", started="2022-01-01", cost="1000000.00", planned="2030-12-31", **over):
    body = {"entity_id": w.eid, "kind": kind, "code": code, "name": f"Project {code}", "started_on": started,
            "original_plan_cost": cost, "planned_completion": planned} | over
    return w.post("/api/cwip", body)


def add(w, pid, kind, on, **extra):
    body = {"event_type": kind, "occurred_on": on} | extra
    if kind in ("suspend", "write_off", "estimate"):
        body.setdefault("note", WHY)
    return w.post(f"/api/cwip/{pid}/events", body)


def made(w, code="P1", spends=(("2024-06-01", "400000.00"),), **kw):
    pid = project(w, code, **kw).json()["id"]
    for on, amount in spends:
        assert add(w, pid, "spend", on, amount=amount).status_code == 201
    return pid


def report(w, fy=2025):
    return w.get("/api/cwip", params={"entity_id": w.eid, "fy_start_year": fy}).json()


def table(body, kind="ppe", basis="spend_date"):
    t = next(t for t in body["ageing"] if t["kind"] == kind and t["basis"] == basis)
    return {row["status"]: row["amounts"] for row in t["rows"]}


def open_of(w, kind):
    return w.get("/api/findings", params={"entity_id": w.eid, "finding_type": kind, "status": "open"}).json()


# ================================================================================================= schedules ==========
class TestSchedules:
    def test_ageing_separates_projects_in_progress_from_suspended_and_ppe_from_intangibles(self, w):
        made(w, "A", (("2025-06-01", "100000.00"), ("2022-06-01", "50000.00")))
        s = made(w, "B", (("2024-06-01", "200000.00"),))
        add(w, s, "suspend", "2025-01-01")
        made(w, "SOFT", (("2023-06-01", "70000.00"),), kind="intangible")
        body = report(w)
        assert body["as_at"] == "2026-03-31"
        ppe = table(body)
        assert (ppe["in_progress"]["under_1"], ppe["in_progress"]["over_3"], ppe["in_progress"]["total"]) == ("100000.00", "50000.00", "150000.00")
        assert ppe["suspended"]["years_1_2"] == "200000.00" and ppe["total"]["total"] == "350000.00"
        assert table(body, "intangible")["total"]["years_2_3"] == "70000.00"
        assert table(body, basis="project_start")["total"]["over_3"] == "350000.00"
        assert (body["balance_ppe"], body["balance_intangible"], body["balance_total"]) == ("350000.00", "70000.00", "420000.00")
        assert len(body["ageing"]) == 4  # two bases x two kinds

    def test_every_ageing_table_tallies_with_the_balance(self, w):
        made(w, "A", (("2025-06-01", "123456.78"), ("2022-06-01", "0.22")))
        made(w, "B", (("2024-06-01", "999.99"),), kind="intangible")
        body = report(w)
        for basis in ("spend_date", "project_start"):
            total = sum(D(table(body, k, basis)["total"]["total"]) for k in ("ppe", "intangible"))
            assert total == D(body["balance_total"])

    def test_a_past_year_shows_only_what_had_happened_by_then(self, w):
        pid = made(w, "A", (("2023-06-01", "100.00"), ("2025-06-01", "900.00")))
        add(w, pid, "suspend", "2025-07-01")
        earlier = report(w, 2023)["projects"][0]
        assert (earlier["balance"], earlier["state"]) == ("100.00", "in_progress")
        assert report(w, 2025)["projects"][0]["state"] == "suspended"
        assert report(w, 2020)["projects"] == []

    def test_only_overdue_or_over_cost_projects_enter_the_completion_schedule(self, w):
        made(w, "OK", (("2024-06-01", "100.00"),))
        late = made(w, "LATE", (("2024-06-01", "100.00"),), planned="2025-03-31")
        dear = made(w, "DEAR", (("2024-06-01", "100.01"),), cost="100.00")
        add(w, late, "estimate", "2025-05-01", expected_completion="2026-09-30")
        add(w, dear, "estimate", "2025-05-01", expected_completion="2029-09-30", expected_cost="150.00")
        body = report(w)
        rows = {x["code"]: x for x in body["completion_schedule"]}
        assert set(rows) == {"LATE", "DEAR"} and body["not_estimated"] == []
        assert (rows["LATE"]["overdue"], rows["LATE"]["over_cost"], rows["LATE"]["bucket"], rows["LATE"]["amounts"]["under_1"]) == (True, False, "under_1", "100.00")
        assert (rows["DEAR"]["overdue"], rows["DEAR"]["over_cost"], rows["DEAR"]["bucket"], rows["DEAR"]["amounts"]["over_3"]) == (False, True, "over_3", "100.01")
        assert rows["DEAR"]["original_plan_cost"] == "100.00"  # the original plan, not the revised cost

    def test_a_suspended_overdue_project_is_in_the_completion_schedule_too(self, w):
        pid = made(w, "S", planned="2025-03-31")
        add(w, pid, "suspend", "2025-04-02")
        assert report(w)["completion_schedule"][0]["status"] == "suspended"

    def test_a_missing_completion_date_is_a_finding_that_closes_when_one_is_recorded(self, w):
        pid = made(w, "LATE", planned="2025-03-31")
        assert report(w)["not_estimated"] == ["LATE"]
        found = open_of(w, "CWIP_COMPLETION_NOT_ESTIMATED")
        assert len(found) == 1 and found[0]["severity"] == "defect" and "original completion date" in found[0]["message"]
        future = (TODAY + dt.timedelta(days=200)).isoformat()
        add(w, pid, "estimate", TODAY.isoformat(), expected_completion=future)
        assert open_of(w, "CWIP_COMPLETION_NOT_ESTIMATED") == []


# ================================================================================================= recording ==========
class TestRecording:
    @pytest.mark.parametrize("over", [
        {"original_plan_cost": "0.00"}, {"planned_completion": "2021-01-01"}, {"started_on": "2999-01-01"}, {"code": "  "},
        {"kind": "rou"}])
    def test_bad_projects_are_refused(self, w, over):
        assert project(w, **over).status_code == 422

    @pytest.mark.parametrize("kind,extra,words", [
        ("spend", {}, "amount above zero"),
        ("spend", {"amount": "0.00"}, "amount above zero"),
        ("suspend", {"note": "short"}, "10 characters"),
        ("suspend", {"amount": "1.00"}, "only on a spend"),
        ("estimate", {}, "expected completion date"),
        ("estimate", {"expected_completion": "2024-01-01"}, "expected completion date"),
        ("spend", {"amount": "1.00", "expected_completion": "2030-01-01"}, "only on a revised estimate"),
        ("resume", {}, "not suspended"),
        ("spend", {"amount": "1.00", "asset_id": 1}, "only when capitalising"),
    ])
    def test_bad_events_are_refused_and_not_stored(self, w, kind, extra, words):
        pid = made(w)
        response = add(w, pid, kind, "2025-01-01", **extra)
        assert response.status_code == 422 and words in response.json()["detail"], response.text
        assert len(w.get(f"/api/cwip/{pid}/events").json()) == 1

    def test_future_dates_are_refused(self, w):
        pid = made(w)
        assert add(w, pid, "spend", (TODAY + dt.timedelta(days=1)).isoformat(), amount="1.00").status_code == 422

    def test_a_mistake_is_replaced_or_voided_and_the_old_row_is_kept(self, w):
        pid = made(w, spends=(("2024-06-01", "400000.00"),))
        first = w.get(f"/api/cwip/{pid}/events").json()[0]
        url = f"/api/cwip-events/{first['id']}/correct"
        assert w.post(url, {"correction_reason": "typo", "amount": "40000.00"}).status_code == 422
        assert w.post(url, {"correction_reason": "Invoice was for 40,000", "amount": "40000.00"}).status_code == 201
        assert report(w)["balance_total"] == "40000.00"
        assert w.post(url, {"correction_reason": "Correcting the old one again", "amount": "1.00"}).status_code == 409
        rows = w.get(f"/api/cwip/{pid}/events").json()
        assert [(x["amount"], x["is_effective"]) for x in rows] == [("400000.00", False), ("40000.00", True)]
        latest = f"/api/cwip-events/{rows[1]['id']}/correct"
        assert w.post(latest, {"correction_reason": "Both void and change", "void": True, "amount": "1.00"}).status_code == 422
        assert w.post(latest, {"correction_reason": "Booked to the wrong project", "void": True}).status_code == 201
        assert report(w)["balance_total"] == "0.00"

    def test_a_correction_cannot_leave_an_impossible_story(self, w):
        pid = made(w)
        add(w, pid, "capitalise", "2025-01-01")
        spend = w.get(f"/api/cwip/{pid}/events").json()[0]
        response = w.post(f"/api/cwip-events/{spend['id']}/correct", {"correction_reason": "Remove the spending", "void": True})
        assert response.status_code == 422 and "no cost" in response.json()["detail"]
        assert report(w)["projects"][0]["cost_to_date"] == "400000.00"

    def test_the_database_keeps_the_plan_and_the_history(self, w):
        made(w)
        for statement in ("UPDATE cwip SET original_plan_cost = 1", "UPDATE cwip_event SET amount = 1", "DELETE FROM cwip_event"):
            fails(w.db, lambda: w.db.execute(text(statement)))
        logged = {a.table_name for a in w.db.scalars(select(AuditLog).where(AuditLog.user_id == w.user.id))}
        assert {"cwip", "cwip_event"} <= logged

    def test_a_project_can_be_deleted_only_while_empty_and_codes_are_unique(self, w):
        empty = project(w, "E").json()["id"]
        assert project(w, "E").status_code == 409
        assert w.client.delete(f"/api/cwip/{empty}", headers=w.headers).status_code == 204
        used = made(w, "U")
        assert w.client.delete(f"/api/cwip/{used}", headers=w.headers).status_code == 409

    def test_a_viewer_can_look_but_not_change(self, w):
        pid = made(w)
        viewer = {"X-User-Id": str(make_user(w.db, "read_only").id)}
        w.db.commit()
        assert w.client.get("/api/cwip", params={"entity_id": w.eid, "fy_start_year": 2025}, headers=viewer).status_code == 200
        body = {"event_type": "spend", "occurred_on": "2025-01-01", "amount": "1.00"}
        assert w.client.post(f"/api/cwip/{pid}/events", json=body, headers=viewer).status_code == 403
        assert w.client.post(f"/api/cwip/recheck?entity_id={w.eid}&fy_start_year=2025", headers=viewer).status_code == 403
        assert w.client.delete(f"/api/cwip/{pid}", headers=viewer).status_code == 403
        assert w.client.get("/api/cwip", params={"entity_id": w.eid, "fy_start_year": 2025}).status_code == 401


# ================================================================================================= capitalising =======
def machine(w, code="NEW-M", put="2025-06-01", **over):
    return new_asset(w, code, cost="400000.00", acquired_on=put, put_to_use_on=put, **over).json()


class TestCapitalising:
    def test_capitalised_cost_leaves_cwip_and_must_reach_the_register(self, w):
        pid = made(w)
        done = add(w, pid, "capitalise", "2025-06-01").json()
        row = report(w)["projects"][0]
        assert (row["state"], row["balance"], row["closed_on"]) == ("capitalised", "0.00", "2025-06-01")
        found = open_of(w, "CWIP_CAPITALISED_NOT_IN_REGISTER")
        assert len(found) == 1 and "₹4,00,000.00" in found[0]["message"]
        asset = machine(w)
        assert w.post(f"/api/cwip-events/{done['id']}/correct", {"correction_reason": "Linking the registered asset", "asset_id": asset["id"]}).status_code == 201
        assert open_of(w, "CWIP_CAPITALISED_NOT_IN_REGISTER") == []
        row = report(w)["projects"][0]
        assert (row["linked_asset_code"], row["linked_asset_cost"]) == ("NEW-M", "400000.00")

    def test_capitalising_after_the_asset_was_put_to_use_is_flagged_and_follows_a_corrected_date(self, w):
        pid = made(w)
        asset = machine(w, put="2025-04-15")
        add(w, pid, "capitalise", "2025-09-01", asset_id=asset["id"])
        found = open_of(w, "CWIP_CAPITALISED_AFTER_PUT_TO_USE")
        assert len(found) == 1 and found[0]["severity"] == "warning" and "2025-04-15" in found[0]["message"]
        commission = next(e for e in w.get(f"/api/assets/{asset['id']}/events").json() if e["event_type"] == "commission")
        w.post(f"/api/events/{commission['id']}/correct", {"correction_reason": "Really commissioned later", "occurred_on": "2025-09-01"})
        assert open_of(w, "CWIP_CAPITALISED_AFTER_PUT_TO_USE") == []

    def test_only_a_whole_asset_of_the_same_kind_can_be_linked(self, w):
        pid = made(w)
        software = new_asset(w, "SOFT", asset_class_id=w.ia).json()
        for asset_id, words in ((software["id"], "builds ppe"), (999999, "does not exist")):
            response = add(w, pid, "capitalise", "2025-06-01", asset_id=asset_id)
            assert response.status_code == 422 and words in response.json()["detail"]

    def test_a_written_off_project_leaves_cwip_without_needing_an_asset(self, w):
        pid = made(w)
        assert add(w, pid, "write_off", "2025-06-01").status_code == 201
        assert report(w)["balance_total"] == "0.00" and open_of(w, "CWIP_CAPITALISED_NOT_IN_REGISTER") == []


# ================================================================================================= reconciliation =====
class TestTallyWithTheLedger:
    def lines(self, body):
        return [l for l in flat(body) if l["check_code"] == "CWIP_BALANCE"]

    def test_no_projects_means_the_check_is_not_run(self, r):
        base_assets(r)
        make_tb(r, cwip=500000)
        map_all(r)
        assert self.lines(run(r).json()) == []

    def test_the_register_ties_to_the_cwip_ledger(self, r):
        base_assets(r)
        made(r, "A", (("2026-05-01", "500000.00"),), started="2026-04-01")
        make_tb(r, cwip=500000)
        map_all(r)
        assert [l["status"] for l in self.lines(run(r).json())] == ["matched"]

    def test_a_difference_is_a_named_finding_that_can_be_explained(self, r):
        base_assets(r)
        made(r, "A", (("2026-05-01", "500000.00"),), started="2026-04-01")
        make_tb(r, cwip=620000)
        map_all(r)
        line = self.lines(run(r).json())[0]
        assert (line["status"], line["difference"]) == ("difference", "-120000.00") and "exceeds the CWIP register" in line["message"]
        found = open_of(r, "CWIP_LEDGER_DIFFERENCE")
        assert len(found) == 1
        assert r.post(f"/api/findings/{found[0]['id']}/resolve", {"note": "Advance to a supplier booked in CWIP"}).status_code == 200

    def test_a_register_with_no_mapped_cwip_account_is_not_silently_ignored(self, r):
        base_assets(r)
        made(r, "A", (("2026-05-01", "500000.00"),), started="2026-04-01")
        make_tb(r)
        map_all(r, cwip=False)
        assert [l["status"] for l in self.lines(run(r).json())] == ["unmapped"]
