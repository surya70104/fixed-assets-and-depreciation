"""Stage 10: revaluation and impairment in the books, the 10% revaluation test (acceptance test 9) and title deeds
(acceptance test 8)."""
from __future__ import annotations

import datetime as dt
from decimal import Decimal as D

import pytest
from sqlalchemy import text

from app.engines.book_depreciation import (
    AssetBookInput, BasisSpec, Capitalisation, Disposal, EngineError, ValueEvent, compute_book_schedule, life_elapsed,
)
from app.services.revaluation import reaches_threshold
from tests.conftest import make_user
from tests.test_schema import fails
from tests.test_stage3 import basis_body, new_asset, w  # noqa: F401  (w is a fixture)

SLM, WDV = "straight_line", "written_down"


def day(s: str) -> dt.date:
    return dt.date.fromisoformat(s)


def lines(events, *, method=SLM, residual="0", to=2027, **kw):
    asset = AssetBookInput(acquisition=Capitalisation(day("2026-04-01"), D(1000000)), in_service_on=day("2026-04-01"),
                           value_events=tuple(ValueEvent(k, day(on), D(amount), i) for i, (k, on, amount) in enumerate(events, 1)), **kw)
    return compute_book_schedule(BasisSpec(method, D(10), D(residual)), asset, to_fy_year=to)


def balances(line):
    """The movements must always explain the closing figures."""
    assert line.closing_wdv == line.opening_wdv + line.additions + line.revaluation_change - line.impairment - line.charge - line.disposals
    assert line.closing_cost - line.closing_accumulated == line.closing_wdv
    assert line.closing_cost == line.opening_cost + line.additions + line.revaluation_cost_change - line.disposal_cost
    assert line.closing_accumulated == (line.opening_accumulated + line.charge + line.impairment
                                        - line.revaluation_accumulated_eliminated - line.disposal_accumulated)


# ================================================================================================= the engine =========
class TestEngine:
    @pytest.mark.parametrize("on,years", [("2026-04-01", "0"), ("2027-04-01", "1"), ("2027-10-01", "1.5"), ("2031-04-01", "5")])
    def test_life_used_is_counted_by_anniversaries(self, on, years):
        assert life_elapsed(day("2026-04-01"), day(on)) == D(years)

    def test_revaluation_at_a_year_start(self):
        """10,00,000 over 10 years: carrying 9,00,000 after year one. Revalued to 12,00,000; 9 years remain."""
        first, second = lines([("revalue", "2027-04-01", "1200000")])
        assert first.charge == D("100000.00") and first.closing_wdv == D("900000.00") and first.revaluation_change == 0
        assert second.revaluation_change == D("300000.00") and second.revaluation_cost_change == D("200000.00")
        assert second.revaluation_accumulated_eliminated == D("100000.00")
        assert second.charge == D("133333.33") and second.closing_cost == D("1200000.00")
        assert second.closing_accumulated == D("133333.33") and second.closing_wdv == D("1066666.67")
        balances(second)

    def test_revaluation_mid_year_splits_the_charge_at_the_date(self):
        """FY 2027-28 has 366 days; 183 before 1 October. Old charge 50,000; then 12,00,000 over 8.5 years for 183 days."""
        line = lines([("revalue", "2027-10-01", "1200000")])[-1]
        assert line.charge == D("50000.00") + D("70588.24") and line.revaluation_change == D("350000.00")
        assert line.closing_wdv == D("1129411.76")
        balances(line)

    def test_a_downward_revaluation(self):
        line = lines([("revalue", "2027-04-01", "450000")])[-1]
        assert line.revaluation_change == D("-450000.00") and line.charge == D("50000.00")
        balances(line)

    def test_impairment_keeps_the_gross_amount_and_is_not_part_of_the_charge(self):
        """Carrying 8,50,000 on 1 October, loss 1,70,000, so 6,80,000 over 8.5 years."""
        line = lines([("impair", "2027-10-01", "170000")])[-1]
        assert line.impairment == D("170000.00") and line.charge == D("90000.00")
        assert line.closing_cost == D("1000000.00") and line.closing_accumulated == D("360000.00") and line.closing_wdv == D("640000.00")
        balances(line)

    def test_later_years_use_the_new_figure_and_earlier_years_never_change(self):
        plain = lines([], to=2028)
        changed = lines([("revalue", "2027-04-01", "1200000")], to=2028)
        assert changed[0] == plain[0] and changed[2].charge == D("133333.33")

    def test_written_down_value_gets_a_new_rate_over_the_remaining_life(self):
        line = lines([("revalue", "2027-04-01", "1200000")], method=WDV, residual="50000")[-1]
        rate = D(1) - (D(50000) / D(1200000)) ** (D(1) / D(9))
        assert line.charge == (rate * D(1200000)).quantize(D("0.01"))
        balances(line)

    def test_two_events_in_one_year_and_a_disposal(self):
        line = lines([("revalue", "2027-04-01", "1200000"), ("impair", "2027-10-01", "100000")],
                     disposal=Disposal(day("2028-01-31"), D(900000)))[-1]
        balances(line)
        assert line.closing_wdv == 0 and line.book_gain_loss == D(900000) - line.disposals

    @pytest.mark.parametrize("events,words", [
        ([("impair", "2027-04-01", "900001")], "more than the carrying amount"),
        ([("revalue", "2036-04-01", "5")], "end of the useful life"),
        ([("revalue", "2026-03-31", "5")], None),
        ([("impair", "2027-04-01", "0")], "above zero"),
    ])
    def test_impossible_events_are_refused(self, events, words):
        if words is None:  # before the first financial year: nothing to work on
            assert lines(events)[-1].revaluation_change == 0
            return
        with pytest.raises(EngineError, match=words):
            lines(events, to=2036)


# ================================================================================================= recording ==========
def asset_with_basis(w, code="A", **over):
    body = new_asset(w, code, acquired_on="2026-04-01", put_to_use_on="2026-04-01", bases=[basis_body("10")], **over)
    assert body.status_code == 201, body.text
    return body.json()


def event(w, asset, kind, on, value, **over):
    body = {"event_type": kind, "occurred_on": on, "amount": value}
    if kind == "revalue":
        body |= {"is_registered_valuer": True, "valuer": "V. Kumar", "valuer_registration": "IBBI/RV/01/2019/1234"}
    if kind == "impair":
        body |= {"evidence": "Flood damage; engineer report 14"}
    return w.post(f"/api/assets/{asset['id']}/events", body | over)


def year_line(w, asset, fy=2027):
    return w.get(f"/api/assets/{asset['id']}/book-depreciation", params={"fy_start_year": fy}).json()["bases"][0]["line"]


def findings_of(w, kind):
    return w.get("/api/findings", params={"entity_id": w.eid, "finding_type": kind, "status": "open"}).json()


class TestRecording:
    def test_the_books_follow_a_revaluation_and_tax_does_not(self, w):
        a = asset_with_basis(w)
        block = w.post("/api/blocks", {"entity_id": w.eid, "block_class_code": "PM_GENERAL", "tax_year_start": 2026}).json()
        before = w.post(f"/api/blocks/{block['id']}/compute", {}).json()["figures"]
        assert event(w, a, "revalue", "2026-10-01", "1200000.00").status_code == 201
        assert event(w, a, "impair", "2027-01-01", "50000.00").status_code == 201
        line = year_line(w, a, 2026)
        assert D(line["revaluation_change"]) > 0 and line["impairment"] == "50000.00" and line["warnings"] == []
        assert w.get(f"/api/blocks/{block['id']}/drilldown").json()["figures"] == before  # tax is untouched
        assert w.get(f"/api/assets/{a['id']}").json()["cost"] == "1000000.00"  # the historical cost is kept

    @pytest.mark.parametrize("kind,over,words", [
        ("revalue", {"is_registered_valuer": None}, "registered valuer"),
        ("revalue", {"valuer_registration": "  "}, "registration number"),
        ("revalue", {"amount": "0.00"}, "new carrying amount"),
        ("impair", {"evidence": "short"}, "indicator or evidence"),
        ("impair", {"amount": "0.00"}, "amount of the loss"),
        ("impair", {"is_registered_valuer": True}, "only on a revalue"),
        ("impair", {"amount": "9999999.00"}, "more than the carrying amount"),
        ("revalue", {"occurred_on": "2036-06-01"}, "end of the useful life"),
    ])
    def test_a_bad_value_event_is_refused_and_not_stored(self, w, kind, over, words):
        a = asset_with_basis(w)
        response = event(w, a, kind, "2027-06-01", "500000.00", **over)
        assert response.status_code == 422 and words in response.json()["detail"], response.text
        assert [e["event_type"] for e in w.get(f"/api/assets/{a['id']}/events").json()] == ["acquire", "commission"]

    def test_an_unregistered_valuer_is_allowed_and_remembered(self, w):
        a = asset_with_basis(w)
        body = event(w, a, "revalue", "2027-04-01", "1200000.00", is_registered_valuer=False, valuer=None, valuer_registration=None)
        assert body.status_code == 201 and body.json()["is_registered_valuer"] is False

    def test_a_correction_changes_the_books_and_cannot_break_them(self, w):
        a = asset_with_basis(w)
        e = event(w, a, "revalue", "2027-04-01", "1200000.00").json()
        assert year_line(w, a)["charge"] == "133333.33"
        url = f"/api/events/{e['id']}/correct"
        assert w.post(url, {"correction_reason": "Typing error", "amount": "990000.00"}).status_code == 201
        assert year_line(w, a)["charge"] == "110000.00"
        commission = next(x for x in w.get(f"/api/assets/{a['id']}/events").json() if x["event_type"] == "commission")
        broken = w.post(f"/api/events/{commission['id']}/correct", {"correction_reason": "Later date", "occurred_on": "2027-06-01"})
        assert broken.status_code == 422 and "before the asset was in use" in broken.json()["detail"]
        assert year_line(w, a)["charge"] == "110000.00"


# ================================================================================================= acceptance test 9 ===
def two_assets(w):
    """A and B: 10,00,000 each over 10 years from 1 April 2026, so each opens 2027-28 at 9,00,000."""
    return asset_with_basis(w, "A"), asset_with_basis(w, "B")


def reval_report(w, fy=2027):
    return w.get("/api/revaluation-report", params={"entity_id": w.eid, "fy_start_year": fy, "basis": "schedule_ii"}).json()


def pm_class(w, fy=2027):
    return next(c for c in reval_report(w, fy)["classes"] if c["class_code"] == "PM")


class TestAcceptance9:
    @pytest.mark.parametrize("new_amount,on_opening,on_closing", [
        ("1080000.00", True, True),    # change 1,80,000 = exactly 10% of the opening 18,00,000
        ("1077000.00", False, True),   # 9.83% of opening but 10.07% of closing: both are shown
        ("1070000.00", False, False),
        ("720000.00", True, True),     # a downward revaluation counts too
    ])
    def test_the_change_is_tested_against_10_percent_of_the_class(self, w, new_amount, on_opening, on_closing):
        a, _ = two_assets(w)
        event(w, a, "revalue", "2027-04-01", new_amount)
        c = pm_class(w)
        assert c["opening_ncv"] == "1800000.00" and D(c["net_change"]) == D(new_amount) - D(900000)
        assert (c["meets_on_opening"], c["meets_on_closing"], c["meets_threshold"]) == (on_opening, on_closing, on_opening or on_closing)

    def test_exactly_ten_percent_is_decided_without_rounding(self):
        assert reaches_threshold(D("100.00"), D("1000.00")) and not reaches_threshold(D("99.99"), D("1000.00"))
        assert not reaches_threshold(D("100.00"), D("1000.01")) and not reaches_threshold(D("1.00"), D(0))

    def test_the_figures_for_caro_3_i_d_include_the_amount_and_the_valuer(self, w):
        a, _ = two_assets(w)
        event(w, a, "revalue", "2027-04-01", "1200000.00")
        body = reval_report(w)
        c = pm_class(w)
        assert body["revalued_during_year"] is True and c["net_change"] == "300000.00" and c["pct_of_opening"] == "16.67"
        assert c["revalued"] == [{"asset_id": a["id"], "asset_code": "A", "occurred_on": "2027-04-01", "change": "300000.00",
                                  "new_amount": "1200000.00", "registered_valuer": True, "valuer": "V. Kumar",
                                  "valuer_registration": "IBBI/RV/01/2019/1234"}]
        assert reval_report(w, 2026)["revalued_during_year"] is False and reval_report(w, 2028)["classes"] == []

    def test_increases_and_decreases_that_cancel_out_are_not_hidden(self, w):
        a, b = two_assets(w)
        event(w, a, "revalue", "2027-04-01", "1050000.00")
        event(w, b, "revalue", "2027-04-01", "750000.00")
        c = pm_class(w)
        assert (c["increases"], c["decreases"], c["net_change"]) == ("150000.00", "150000.00", "0.00")
        assert c["meets_threshold"] is False and c["only_gross_meets"] is True

    def test_impairment_is_shown_but_never_counts_as_revaluation(self, w):
        a, _ = two_assets(w)
        event(w, a, "impair", "2027-04-01", "500000.00")
        c = pm_class(w)
        assert c["impairment"] == "500000.00" and c["net_change"] == "0.00" and not c["meets_threshold"]
        assert reval_report(w)["revalued_during_year"] is False

    def test_revaluing_part_of_a_class_raises_a_warning_that_closes_when_the_rest_follows(self, w):
        a, b = two_assets(w)
        event(w, a, "revalue", "2027-04-01", "1200000.00")
        found = findings_of(w, "CLASS_NOT_FULLY_REVALUED")
        assert len(found) == 1 and found[0]["severity"] == "warning" and found[0]["details"]["not_revalued"] == ["B"]
        event(w, b, "revalue", "2027-04-01", "950000.00")
        assert findings_of(w, "CLASS_NOT_FULLY_REVALUED") == []


# ================================================================================================= acceptance test 8 ===
@pytest.fixture
def land(w):
    cls = w.post("/api/asset-classes", {"entity_id": w.eid, "code": "BLD", "name": "Buildings", "asset_category": "ppe",
                                        "schedule_ii_class_code": "PM_GENERAL", "is_immovable": True}).json()
    return cls["id"]


def building(w, cls, code="BLD-1", cost="5000000.00", **over):
    body = new_asset(w, code, asset_class_id=cls, cost=cost, acquired_on="2020-04-01", put_to_use_on="2020-04-01",
                     bases=[basis_body("30")], **over)
    assert body.status_code == 201, body.text
    return body.json()


NOT_OURS = {"property_description": "Factory building, Plot 12", "is_lessee_property": False, "held_in_company_name": False,
            "title_holder": "S. Rao", "related_party": "director", "held_since": "2020-04-01",
            "reason": "Registration pending after purchase", "bs_line_item": "Property, plant and equipment"}
OURS = {"property_description": "Office floor", "is_lessee_property": False, "held_in_company_name": True,
        "title_holder": "Acme Ltd"}


def answer(w, asset, body):
    return w.post(f"/api/assets/{asset['id']}/title-deed", body)


def deed_report(w, fy=2026):
    return w.get("/api/title-deeds", params={"entity_id": w.eid, "fy_start_year": fy, "basis": "schedule_ii"}).json()


class TestAcceptance8:
    def test_every_immovable_property_must_answer_and_is_listed_until_it_does(self, w, land):
        one, two = building(w, land), building(w, land, "BLD-2")
        new_asset(w, "MACHINE")  # not immovable
        assert deed_report(w)["unanswered"] == ["BLD-1", "BLD-2"]
        assert {f["subject_id"] for f in findings_of(w, "TITLE_DEED_NOT_ANSWERED")} == {one["id"], two["id"]}
        assert w.get(f"/api/assets/{one['id']}").json()["open_findings"] >= 1
        answer(w, one, OURS)
        assert deed_report(w)["unanswered"] == ["BLD-2"] and len(findings_of(w, "TITLE_DEED_NOT_ANSWERED")) == 1

    def test_each_failure_generates_its_row_in_both_prescribed_formats(self, w, land):
        failing, fine = building(w, land), building(w, land, "BLD-2")
        assert answer(w, failing, NOT_OURS | {"in_dispute": True, "dispute_note": "Suit filed by a former owner"}).status_code == 201
        answer(w, fine, OURS)
        body = deed_report(w)
        gross = next(p for p in body["properties"] if p["asset_code"] == "BLD-1")["gross_carrying_value"]
        assert gross == "5000000.00" and len(body["caro_rows"]) == len(body["schedule_iii_rows"]) == 1
        caro = body["caro_rows"][0]
        assert (caro["description"], caro["held_in_name_of"], caro["related_party"], caro["gross_carrying_value"]) == (
            "Factory building, Plot 12", "S. Rao", "Yes - director", gross)
        assert caro["period_held"].startswith("2020-04-01 to ") and "years" in caro["period_held"]
        assert caro["reason"] == "Registration pending after purchase In dispute: Suit filed by a former owner"
        third = body["schedule_iii_rows"][0]
        assert third == {"asset_code": "BLD-1", "bs_line_item": "Property, plant and equipment",
                         "description": "Factory building, Plot 12", "gross_carrying_value": gross, "held_in_name_of": "S. Rao",
                         "related_party": "Yes - director", "held_since": "2020-04-01", "reason": "Registration pending after purchase"}
        found = findings_of(w, "TITLE_DEED_NOT_IN_COMPANY_NAME")
        assert len(found) == 1 and "S. Rao" in found[0]["message"]

    def test_a_property_leased_under_an_executed_lease_gets_no_row(self, w, land):
        a = building(w, land)
        assert answer(w, a, {"property_description": "Leased warehouse", "is_lessee_property": True}).status_code == 422
        assert answer(w, a, {"property_description": "Leased warehouse", "is_lessee_property": True,
                             "lease_reference": "Lease deed 44/2021"}).status_code == 201
        body = deed_report(w)
        assert body["caro_rows"] == [] and body["unanswered"] == [] and findings_of(w, "TITLE_DEED_NOT_ANSWERED") == []

    @pytest.mark.parametrize("over", [
        {"held_in_company_name": None}, {"title_holder": "  "}, {"held_since": None}, {"related_party": None},
        {"bs_line_item": None}, {"reason": "pending"}, {"held_since": "2999-01-01"}, {"in_dispute": True}, {"property_description": " "}])
    def test_a_failure_cannot_be_saved_without_everything_its_rows_need(self, w, land, over):
        a = building(w, land)
        assert answer(w, a, NOT_OURS | over).status_code == 422
        assert deed_report(w)["unanswered"] == ["BLD-1"]

    def test_the_database_itself_refuses_a_half_answer_and_edits(self, w, land):
        a = building(w, land)
        bad = (f"INSERT INTO immovable (entity_id, asset_id, property_description, held_in_company_name, title_holder) "
               f"VALUES ({w.eid}, {a['id']}, 'x', false, 'y')")
        assert "failure_is_complete" in fails(w.db, lambda: w.db.execute(text(bad)))
        answer(w, a, OURS)
        for statement in ("UPDATE immovable SET version = 9", "DELETE FROM immovable"):
            fails(w.db, lambda: w.db.execute(text(statement)))

    def test_the_latest_answer_counts_and_older_ones_are_kept(self, w, land):
        a = building(w, land)
        answer(w, a, NOT_OURS)
        answer(w, a, OURS)
        assert deed_report(w)["caro_rows"] == [] and findings_of(w, "TITLE_DEED_NOT_IN_COMPANY_NAME") == []
        assert [h["held_in_company_name"] for h in w.get(f"/api/assets/{a['id']}/title-deeds").json()] == [False, True]

    def test_marking_an_existing_class_flags_its_assets_and_cannot_be_undone_once_answered(self, w):
        a = new_asset(w).json()
        url = f"/api/asset-classes/{w.pm}"
        assert w.patch(url, {"is_immovable": True}).json()["is_immovable"] is True
        assert len(findings_of(w, "TITLE_DEED_NOT_ANSWERED")) == 1
        assert w.patch(url, {"is_immovable": False}).status_code == 200 and findings_of(w, "TITLE_DEED_NOT_ANSWERED") == []
        w.patch(url, {"is_immovable": True})
        answer(w, a, OURS)
        assert w.patch(url, {"is_immovable": False}).status_code == 409

    def test_a_property_disposed_of_drops_out_from_that_year(self, w, land):
        a = building(w, land)
        answer(w, a, NOT_OURS)
        event(w, a, "dispose", "2026-09-01", "0.00", consideration="1.00")
        assert deed_report(w, 2026)["properties"] == [] and len(deed_report(w, 2025)["caro_rows"]) == 1
        assert findings_of(w, "TITLE_DEED_NOT_IN_COMPANY_NAME") == []

    def test_land_without_depreciation_still_shows_a_value_and_says_how(self, w, land):
        new_asset(w, "LAND", asset_class_id=land, cost="7000000.00")
        row = deed_report(w)["properties"][0]
        assert row["gross_carrying_value"] == "7000000.00" and "Recorded cost" in row["value_note"]

    def test_a_part_of_a_building_is_counted_in_it_and_answers_nothing(self, w, land):
        building(w, land, cost="5000000.00", components=[
            {"code": "LIFT", "description": "Lift", "cost": "800000.00", "bases": [basis_body("30")]}])
        body = deed_report(w)
        assert [(p["asset_code"], p["gross_carrying_value"]) for p in body["properties"]] == [("BLD-1", "5000000.00")]
        lift = next(x for x in w.get("/api/assets", params={"entity_id": w.eid}).json() if x["code"] == "LIFT")
        assert answer(w, lift, OURS).status_code == 422

    def test_only_immovable_assets_answer_and_a_viewer_cannot_change(self, w, land):
        assert answer(w, new_asset(w, "M").json(), OURS).status_code == 422
        a = building(w, land)
        viewer = {"X-User-Id": str(make_user(w.db, "read_only").id)}
        w.db.commit()
        assert w.client.get("/api/title-deeds", params={"entity_id": w.eid, "fy_start_year": 2026, "basis": "schedule_ii"},
                            headers=viewer).status_code == 200
        assert w.client.post(f"/api/assets/{a['id']}/title-deed", json=OURS, headers=viewer).status_code == 403
        assert w.client.patch(f"/api/asset-classes/{land}", json={"is_immovable": False}, headers=viewer).status_code == 403
