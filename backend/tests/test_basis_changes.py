"""A later change to how an asset is depreciated must not rewrite earlier years (Ind AS 16 paras 51 and 61 with Ind AS 8),
and the yearly review of useful life, residual value and method."""
from __future__ import annotations

import datetime as dt
from decimal import Decimal as D

import pytest
from sqlalchemy import select, text

from app.engines.book_depreciation import (
    AssetBookInput, BasisSpec, Capitalisation, EngineError, ValueEvent, compute_book_schedule,
)
from app.models import AssetBasisRevision, AuditLog
from tests.conftest import make_user
from tests.test_schema import fails
from tests.test_stage3 import basis_body, new_asset, w  # noqa: F401  (w is a fixture)
from tests.test_stage10_value_and_title import balances

SLM, WDV = "straight_line", "written_down"
TODAY = dt.date.today()


def day(s: str) -> dt.date:
    return dt.date.fromisoformat(s)


def estimate(on, method=SLM, life="10", residual="0"):
    return ValueEvent("estimate", day(on), new_method=method, new_life=D(life), new_residual=D(residual))


def schedule(changes=(), *, to=2027, method=SLM, life="15", residual="0", **kw):
    asset = AssetBookInput(acquisition=Capitalisation(day("2025-04-01"), D(1500000)), in_service_on=day("2025-04-01"),
                           value_events=tuple(changes), **kw)
    return compute_book_schedule(BasisSpec(method, D(life), D(residual)), asset, to_fy_year=to)


# ================================================================================================= the engine =========
class TestEngine:
    def test_the_reported_error_is_gone_the_earlier_year_does_not_move(self):
        """15,00,000 over 15 years; from 1 April 2026 the TOTAL life is 10 years: 14,00,000 over the 9 left."""
        plain, changed = schedule(), schedule([estimate("2026-04-01")])
        assert changed[0] == plain[0] and changed[0].charge == D("100000.00") and changed[0].closing_wdv == D("1400000.00")
        assert changed[1].charge == D("155555.56") and changed[1].opening_wdv == plain[1].opening_wdv
        assert changed[2].charge == D("155555.56")
        for line in changed:
            balances(line)

    def test_a_change_part_way_through_a_year_splits_only_that_year(self):
        """FY 2027-28 has 366 days; 183 before 1 October."""
        line = schedule([estimate("2027-10-01")])[-1]
        before = D("50000.00")  # 100,000 x 183/366
        carrying = D(1500000) - D(200000) - before
        assert line.charge == before + (carrying / D("7.5") / 2).quantize(D("0.01"))
        assert line.revaluation_change == 0 and line.value_changes == ()  # nothing happened to the carrying amount
        balances(line)

    def test_a_new_residual_applies_prospectively(self):
        changed = schedule([estimate("2026-04-01", life="15", residual="140000")])
        assert changed[0].charge == D("100000.00") and changed[1].charge == D("90000.00")  # (14,00,000 - 1,40,000) / 14

    def test_the_method_can_change_both_ways(self):
        to_wdv = schedule([estimate("2026-04-01", WDV, "15", "75000")])
        rate = D(1) - (D(75000) / D(1400000)) ** (D(1) / D(14))
        assert to_wdv[0].charge == D("100000.00") and to_wdv[1].charge == (rate * D(1400000)).quantize(D("0.01"))
        wdv_first = schedule(method=WDV, residual="75000")[0]
        back = schedule([estimate("2026-04-01", SLM, "15", "75000")], method=WDV, residual="75000")
        assert back[0] == wdv_first
        assert back[1].charge == ((wdv_first.closing_wdv - D(75000)) / D(14)).quantize(D("0.01"))

    def test_later_improvements_and_revaluations_use_the_values_then_in_force(self):
        line = schedule([estimate("2026-04-01"), ValueEvent("revalue", day("2027-04-01"), D(900000), 5)])[-1]
        assert line.charge == D("112500.00")  # 9,00,000 over the 8 years left of the new total life
        balances(line)

    @pytest.mark.parametrize("change,words", [
        (estimate("2026-04-01", life="1"), "end of the useful life"),
        (estimate("2026-04-01", WDV, "15", "0"), "residual value above zero"),
    ])
    def test_an_impossible_new_estimate_is_refused(self, change, words):
        with pytest.raises(EngineError, match=words):
            schedule([change])


# ================================================================================================= through the app =====
OLD = {"acquired_on": "2023-04-01", "put_to_use_on": "2023-04-01", "cost": "1500000.00"}


def make(w, code="M", **over):
    response = new_asset(w, code, bases=[basis_body("15"), basis_body("15", basis="ind_as")], **(OLD | over))
    assert response.status_code == 201, response.text
    return response.json()


def change(w, asset, life="10", *, basis="schedule_ii", **extra):
    return w.put(f"/api/assets/{asset['id']}/bases/{basis}", basis_body(life, basis=basis, life_justification="Technical estimate by the plant engineer") | extra)


def estimate_from(on, reason="Engineer revised the remaining life"):
    return {"change_type": "estimate", "effective_from": on, "change_reason": reason}


CORRECTION = {"change_type": "correction", "change_reason": "The life was keyed wrongly at registration"}


def line_of(w, asset, fy, basis="schedule_ii"):
    body = w.get(f"/api/assets/{asset['id']}/book-depreciation", params={"fy_start_year": fy}).json()
    return next(b for b in body["bases"] if b["basis"] == basis)


def revisions(w, asset):
    return w.get(f"/api/assets/{asset['id']}/basis-revisions").json()


class TestSavingAChange:
    def test_an_asset_in_use_cannot_be_changed_without_saying_what_the_change_is(self, w):
        a = make(w)
        before = line_of(w, a, 2023)["line"]
        response = change(w, a)
        assert response.status_code == 422 and "change in estimate" in response.json()["detail"]
        assert line_of(w, a, 2023)["line"] == before and revisions(w, a) == []

    def test_a_change_in_estimate_leaves_earlier_years_alone(self, w):
        a = make(w)
        history = {fy: line_of(w, a, fy)["line"] for fy in (2023, 2024, 2025)}
        assert change(w, a, **estimate_from("2026-04-01")).status_code == 200
        for fy, line in history.items():
            assert line_of(w, a, fy)["line"] == line, fy
        now = line_of(w, a, 2026)
        assert now["line"]["opening_wdv"] == history[2025]["closing_wdv"]
        assert D(now["line"]["charge"]) > D(history[2025]["charge"]) and D(now["useful_life_years"]) == 10
        assert D(line_of(w, a, 2025)["useful_life_years"]) == 15  # a past year reports what applied then
        assert line_of(w, a, 2026, "ind_as")["line"]["charge"] == history[2025]["charge"]  # the other basis is untouched
        kept = revisions(w, a)
        assert [(r["kind"], r["effective_from"], D(r["previous_useful_life_years"]), D(r["useful_life_years"])) for r in kept] == [
            ("estimate", "2026-04-01", D(15), D(10))]

    def test_a_correction_recalculates_earlier_years_and_says_so(self, w):
        a = make(w)
        assert change(w, a, **CORRECTION).status_code == 200
        assert line_of(w, a, 2023)["line"]["charge"] == "150000.00"
        assert [r["kind"] for r in revisions(w, a)] == ["correction"]

    def test_correcting_a_later_estimate_does_not_reach_back_before_it(self, w):
        a = make(w)
        first_year = line_of(w, a, 2023)["line"]
        change(w, a, **estimate_from("2026-04-01"))
        assert change(w, a, "12", **CORRECTION).status_code == 200  # the 10 was a typo for 12
        assert line_of(w, a, 2023)["line"] == first_year
        assert D(line_of(w, a, 2026)["useful_life_years"]) == 12 and D(line_of(w, a, 2025)["useful_life_years"]) == 15

    def test_two_estimates_in_order(self, w):
        a = make(w)
        change(w, a, **estimate_from("2025-04-01"))
        middle = line_of(w, a, 2025)["line"]
        assert change(w, a, "8", **estimate_from("2025-04-01")).status_code == 422  # not later than the previous one
        assert change(w, a, "8", **estimate_from("2026-04-01")).status_code == 200
        assert line_of(w, a, 2025)["line"] == middle

    @pytest.mark.parametrize("extra,words", [
        ({"change_type": "estimate", "change_reason": "A long enough reason"}, "needs the date"),
        (estimate_from("2023-04-01"), "after 2023-04-01"),
        (estimate_from((TODAY + dt.timedelta(days=1)).isoformat()), "future"),
        (estimate_from("2026-04-01", "short"), "at least 10 characters"),
        (estimate_from("2026-04-01") | {"start_on": "2024-01-01"}, "start date is a fact"),
        (CORRECTION | {"effective_from": "2026-04-01"}, "no effective date"),
    ])
    def test_bad_changes_are_refused_and_nothing_is_saved(self, w, extra, words):
        a = make(w)
        response = change(w, a, **extra)
        assert response.status_code == 422 and words in response.json()["detail"], response.text
        assert revisions(w, a) == [] and D(line_of(w, a, 2026)["useful_life_years"]) == 15

    def test_a_change_the_books_cannot_follow_is_rolled_back(self, w):
        a = make(w)
        response = change(w, a, "2", **estimate_from("2026-04-01"))  # the new total life ran out in 2025
        assert response.status_code == 422 and "end of the useful life" in response.json()["detail"]
        assert revisions(w, a) == [] and D(line_of(w, a, 2026)["useful_life_years"]) == 15

    def test_wording_only_and_not_yet_in_use_need_no_change_type(self, w):
        a = make(w)
        assert w.put(f"/api/assets/{a['id']}/bases/schedule_ii", basis_body("15", life_justification="As per Schedule II")).status_code == 200
        same = w.put(f"/api/assets/{a['id']}/bases/schedule_ii", basis_body("15") | CORRECTION)
        assert same.status_code == 422 and "no change" in same.json()["detail"]
        idle = new_asset(w, "IDLE", put_to_use_on=None, bases=[basis_body("15")]).json()
        assert change(w, idle).status_code == 200 and revisions(w, idle) == []
        assert new_asset(w, "N", bases=[basis_body("15") | CORRECTION]).status_code == 422

    def test_a_cut_over_asset_is_protected_too(self, w):
        openings = [{"basis": "schedule_ii", "occurred_on": "2025-04-01", "amount": "900000.00", "accumulated_depreciation": "300000.00"}]
        a = new_asset(w, "CUT", acquired_on="2020-04-01", put_to_use_on="2020-04-01", cost="900000.00",
                      opening_balances=openings, bases=[basis_body("15")]).json()
        first = line_of(w, a, 2025)["line"]
        assert change(w, a).status_code == 422
        assert change(w, a, **estimate_from("2025-04-01")).status_code == 422
        assert change(w, a, **estimate_from("2026-04-01")).status_code == 200
        assert line_of(w, a, 2025)["line"] == first

    def test_the_history_cannot_be_edited_and_is_audited(self, w):
        a = make(w)
        change(w, a, **estimate_from("2026-04-01"))
        for statement in ("UPDATE asset_basis_revision SET reason = 'x'", "DELETE FROM asset_basis_revision"):
            fails(w.db, lambda: w.db.execute(text(statement)))
        assert w.db.scalars(select(AssetBasisRevision)).one().created_by == w.user.id
        assert "asset_basis_revision" in {x.table_name for x in w.db.scalars(select(AuditLog))}


# ================================================================================================= yearly review =======
def reviews(w, fy=2025):
    return w.get("/api/basis-reviews", params={"entity_id": w.eid, "fy_start_year": fy}).json()


def record(w, ids, fy=2025, **over):
    body = {"entity_id": w.eid, "fy_start_year": fy, "asset_ids": ids, "reviewed_on": TODAY.isoformat(),
            "reviewed_by": "S. Iyer", "note": "Usage and condition reviewed; no change needed"} | over
    return w.post("/api/basis-reviews", body)


def missing_findings(w):
    return w.get("/api/findings", params={"entity_id": w.eid, "finding_type": "BASIS_REVIEW_MISSING", "status": "open"}).json()


class TestYearlyReview:
    def test_it_lists_the_assets_whose_ind_as_basis_is_due(self, w):
        a = make(w, "A")
        new_asset(w, "NO-INDAS", bases=[basis_body("15")], **OLD)
        later = make(w, "LATER", acquired_on="2026-06-01", put_to_use_on="2026-06-01")
        gone = make(w, "GONE")
        w.post(f"/api/assets/{gone['id']}/events", {"event_type": "dispose", "occurred_on": "2025-06-01", "consideration": "1.00"})
        body = reviews(w)
        assert [x["asset_code"] for x in body["rows"]] == ["A"] and (body["due"], body["pending"]) == (1, 1)
        assert body["year_has_ended"] is True
        assert [x["asset_code"] for x in reviews(w, 2026)["rows"]] == ["A", "LATER"]
        assert later and a

    def test_a_finished_year_with_no_review_is_a_finding_that_closes_when_recorded(self, w):
        a, b = make(w, "A"), make(w, "B")
        w.post(f"/api/basis-reviews/recheck?entity_id={w.eid}&fy_start_year=2025", {})
        found = missing_findings(w)
        assert len(found) == 1 and found[0]["details"]["assets"] == ["A", "B"] and "2025-26" in found[0]["message"]
        assert record(w, [a["id"]]).status_code == 201
        assert missing_findings(w)[0]["details"]["assets"] == ["B"]
        record(w, [b["id"]])
        assert missing_findings(w) == []
        row = reviews(w)["rows"][0]
        assert (row["reviewed_by"], row["reviewed_on"]) == ("S. Iyer", TODAY.isoformat())

    def test_a_running_year_raises_nothing(self, w):
        make(w, "A")
        year = TODAY.year if TODAY.month >= 4 else TODAY.year - 1
        w.post(f"/api/basis-reviews/recheck?entity_id={w.eid}&fy_start_year={year}", {})
        assert missing_findings(w) == []

    def test_a_change_in_estimate_in_the_year_is_shown(self, w):
        a = make(w, "A")
        change(w, a, basis="ind_as", **estimate_from("2025-10-01"))
        assert reviews(w, 2025)["rows"][0]["changed_in_year"] is True
        assert reviews(w, 2024)["rows"][0]["changed_in_year"] is False

    @pytest.mark.parametrize("over", [
        {"reviewed_by": "  "}, {"note": "ok"}, {"reviewed_on": (TODAY + dt.timedelta(days=1)).isoformat()},
        {"reviewed_on": "2025-03-31"}, {"asset_ids": [999999]}])
    def test_a_bad_review_is_refused(self, w, over):
        a = make(w, "A")
        assert record(w, [a["id"]], **over).status_code == 422
        assert reviews(w)["pending"] == 1

    def test_a_viewer_can_look_but_not_record(self, w):
        a = make(w, "A")
        viewer = {"X-User-Id": str(make_user(w.db, "read_only").id)}
        w.db.commit()
        assert w.client.get("/api/basis-reviews", params={"entity_id": w.eid, "fy_start_year": 2025}, headers=viewer).status_code == 200
        body = {"entity_id": w.eid, "fy_start_year": 2025, "asset_ids": [a["id"]], "reviewed_on": TODAY.isoformat(), "reviewed_by": "x", "note": "A long enough note"}
        assert w.client.post("/api/basis-reviews", json=body, headers=viewer).status_code == 403
        assert w.client.put(f"/api/assets/{a['id']}/bases/schedule_ii", json=basis_body("10") | CORRECTION, headers=viewer).status_code == 403
