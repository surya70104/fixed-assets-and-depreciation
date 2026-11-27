"""Stage 12: the CARO 2020 clause 3(i) pack - the facts behind its five limbs, never the audit opinion."""
from __future__ import annotations

import base64
import datetime as dt

import pytest
from sqlalchemy import select, text

from app.models import AuditLog, CaroBenami, Entity
from app.services.caro import default_basis
from tests.conftest import make_user
from tests.test_schema import fails
from tests.test_stage3 import basis_body, new_asset, w  # noqa: F401  (w is a fixture)
from tests.test_stage9_verification import check, plan, treat
from tests.test_stage10_value_and_title import NOT_OURS, OURS, answer, building, event, land  # noqa: F401  (land is a fixture)

TODAY = dt.date.today()
THIS_FY = TODAY.year if TODAY.month >= 4 else TODAY.year - 1
BENAMI_KIND = "BENAMI_PROCEEDINGS_NOT_DISCLOSED"
LIMBS = ("proper_records", "physical_verification", "title_deeds", "revaluation", "benami")


# ---------------------------------------------------------------------------------------------- helpers -----------
def pack(w, fy=2026, **over):
    response = w.get("/api/caro-pack", params={"entity_id": w.eid, "fy_start_year": fy} | over)
    assert response.status_code == 200, response.text
    return response.json()


def status(w, value, why="Public limited company; no exemption applies"):
    return w.put(f"/api/entities/{w.eid}/caro-status", {"caro_status": value, "caro_basis": why})


# the smallest thing that starts like a PDF: the app checks the file's first bytes, nothing more
DOCUMENT = {"file_name": "representation.pdf", "content_base64": base64.b64encode(b"%PDF-1.4 representation").decode()}


def benami(w, fy=2026, **over):
    body = {"document": DOCUMENT, "entity_id": w.eid, "fy_start_year": fy, "has_proceedings": False, "representation_reference": "MRL-2026 para 9",
            "represented_by": "A. Rao, Director", "represented_on": TODAY.isoformat()} | over
    return w.post("/api/caro-benami", body)


def complete(w, code="PM-001", **over):
    """An asset with nothing missing."""
    body = {"location": "Plant 1", "bases": [basis_body("15", basis="ind_as", life_justification="Technical estimate")]} | over
    response = new_asset(w, code, **body)
    assert response.status_code == 201, response.text
    return response.json()


def gaps(w, **kw):
    return {g["asset_code"]: g["missing"] for g in pack(w, **kw)["proper_records"]["gaps"]}


def open_findings(w, kind=BENAMI_KIND):
    return w.get("/api/findings", params={"entity_id": w.eid, "finding_type": kind, "status": "open"}).json()


# ================================================================================================= does CARO apply ====
class TestApplicability:
    def test_it_starts_undecided_and_the_pack_says_so(self, w):
        body = pack(w)
        assert body["caro_status"] == "not_assessed" and body["blocked_reason"] is None
        assert all(body[key] is not None for key in LIMBS)

    @pytest.mark.parametrize("value", ["applicable", "exempt"])
    def test_a_decision_needs_its_basis(self, w, value):
        assert status(w, value, "  short  ").status_code == 422
        assert status(w, value, None).status_code == 422
        saved = status(w, value, "Checked against the CARO 2020 exemptions")
        assert saved.status_code == 200 and saved.json()["caro_status"] == value
        assert pack(w)["caro_basis"] == "Checked against the CARO 2020 exemptions"

    def test_no_pack_is_produced_for_an_exempt_company(self, w):
        status(w, "exempt", "Small company under section 2(85)")
        body = pack(w)
        assert "does not" not in body["blocked_reason"] and "Small company" in body["blocked_reason"]
        assert [body[key] for key in LIMBS] == [None] * 5
        assert benami(w).status_code == 409

    def test_the_decision_can_be_withdrawn_and_every_change_is_audited(self, w):
        status(w, "exempt", "Small company under section 2(85)")
        back = status(w, "not_assessed", None)
        assert back.json()["caro_status"] == "not_assessed" and pack(w)["caro_basis"] is None
        changes = [r for r in w.db.scalars(select(AuditLog).where(AuditLog.table_name == "entity", AuditLog.action == "UPDATE"))]
        assert [c.new_data["caro_status"] for c in changes][-2:] == ["exempt", "not_assessed"]
        assert changes[-1].user_id == w.user.id

    def test_an_unknown_company_or_a_year_not_yet_started_is_refused(self, w):
        assert w.get("/api/caro-pack", params={"entity_id": 999999, "fy_start_year": 2026}).status_code == 404
        assert w.get("/api/caro-pack", params={"entity_id": w.eid, "fy_start_year": TODAY.year + 2}).status_code == 422

    def test_the_basis_follows_the_accounting_framework_and_can_be_chosen(self, w):
        assert pack(w)["basis"] == "ind_as" and pack(w, basis="schedule_ii")["basis"] == "schedule_ii"
        assert default_basis(Entity(framework="as")) == "schedule_ii"
        assert default_basis(Entity(framework="voluntary_ind_as")) == "ind_as"

    def test_the_year_is_marked_as_running_or_ended(self, w):
        running, ended = pack(w, fy=THIS_FY), pack(w, fy=THIS_FY - 1)
        assert running["year_has_ended"] is False and running["as_at"] == TODAY.isoformat()
        assert ended["year_has_ended"] is True and ended["as_at"] == f"{THIS_FY}-03-31"


# ================================================================================================= (a) proper records ==
class TestProperRecords:
    def test_an_empty_register_is_not_called_clean(self, w):
        limb = pack(w)["proper_records"]
        assert limb["status"] == "information_missing" and "no asset" in limb["missing"][0]

    def test_a_complete_asset_has_no_gap_but_an_unreconciled_register_is_still_incomplete(self, w):
        complete(w)
        limb = pack(w)["proper_records"]
        assert limb["gaps"] == [] and (limb["ppe_assets"], limb["ppe_with_gaps"]) == (1, 0) and limb["reconciliation"] is None
        assert limb["status"] == "information_missing" and "reconciled" in limb["missing"][0]

    def test_each_missing_particular_is_named(self, w):
        complete(w, "NO-PLACE", location="  ")
        complete(w, "NO-BASIS", bases=[])
        complete(w, "NOT-IN-USE", acquired_on=None, put_to_use_on=None)
        complete(w, "NO-COST", cost="0.00")
        found = gaps(w)
        assert found["NO-PLACE"] == ["where it is (location)"]
        assert found["NO-BASIS"] == ["useful life, residual value and depreciation method on the Ind AS 16 basis"]
        assert [m.split(" (")[0] for m in found["NOT-IN-USE"]] == ["date of acquisition", "date available for use"]
        assert found["NO-COST"] == ["original cost"]
        limb = pack(w)["proper_records"]
        assert limb["ppe_with_gaps"] == 4 and "4 asset(s) are missing particulars." in limb["missing"]

    def test_the_basis_checked_is_the_one_asked_for(self, w):
        complete(w, bases=[basis_body("15")])  # Schedule II only
        assert "PM-001" in gaps(w) and gaps(w, basis="schedule_ii") == {}

    def test_intangibles_are_counted_apart_and_need_no_location(self, w):
        complete(w, "LIC", asset_class_id=w.ia, location=None)
        complete(w, "LEASE", asset_class_id=w.rou, location=None)
        limb = pack(w)["proper_records"]
        assert (limb["intangible_assets"], limb["intangible_with_gaps"], limb["ppe_assets"], limb["ppe_with_gaps"]) == (1, 0, 1, 1)
        assert gaps(w) == {"LEASE": ["where it is (location)"]}  # a right-of-use asset is somewhere

    def test_only_assets_held_during_the_year_are_looked_at(self, w):
        complete(w, "LATER", location=None, acquired_on="2026-04-20", put_to_use_on="2026-05-10")
        assert pack(w, fy=2025)["proper_records"]["ppe_assets"] == 0
        assert pack(w, fy=2026)["proper_records"]["ppe_assets"] == 1

    def test_a_disposal_without_the_amount_received_is_a_gap_in_that_year_only(self, w):
        a = complete(w, acquired_on="2024-04-01", put_to_use_on="2024-04-01")
        assert w.post(f"/api/assets/{a['id']}/events", {"event_type": "dispose", "occurred_on": "2025-06-30"}).status_code == 201
        assert gaps(w, fy=2025)["PM-001"] == ["what was received on disposal (enter 0 if nothing)"]
        assert pack(w, fy=2026)["proper_records"]["ppe_assets"] == 0


# ================================================================================================= (b) verification ====
class TestPhysicalVerification:
    def test_without_a_programme_there_is_no_answer(self, w):
        complete(w)
        limb = pack(w, fy=THIS_FY)["physical_verification"]
        assert limb["status"] == "information_missing" and limb["programmes"] == []
        assert limb["missing"] == ["No verification programme covers any part of this year."]

    def test_a_running_cycle_with_unchecked_assets_is_incomplete(self, w):
        p = plan(w)
        check(w, p.items["A"])
        limb = pack(w, fy=THIS_FY)["physical_verification"]
        assert limb["status"] == "information_missing" and "1 of 2" in limb["missing"][0]
        assert limb["programmes"][0]["pending"] == ["B"] and limb["programmes"][0]["ppe"]["verified_in_cycle"] == 1

    def test_everything_checked_and_nothing_found_leaves_no_gap(self, w):
        p = plan(w)
        for item_id in p.items.values():
            check(w, item_id)
        limb = pack(w, fy=THIS_FY)["physical_verification"]
        assert (limb["status"], limb["missing"], limb["review"], limb["discrepancies"]) == ("no_gaps_found", [], [], [])

    def test_a_discrepancy_waits_for_a_materiality_decision_then_for_treatment(self, w):
        p = plan(w)
        check(w, p.items["A"], found=False, discrepancy_type="missing", discrepancy_note="Not at the recorded location")
        check(w, p.items["B"])
        limb = pack(w, fy=THIS_FY)["physical_verification"]
        assert limb["status"] == "information_missing" and "material" in limb["missing"][0]
        assert limb["discrepancies"][0] == limb["discrepancies"][0] | {"asset_code": "A", "materiality": "not_decided", "dealt_with": False}
        treat(w, p.items["A"], status="in_progress", note="Being traced by the plant team")
        limb = pack(w, fy=THIS_FY)["physical_verification"]
        assert limb["status"] == "points_to_review" and "not been dealt with" in limb["review"][0]
        treat(w, p.items["A"], books_adjusted=True)
        limb = pack(w, fy=THIS_FY)["physical_verification"]
        # a material discrepancy stays in front of the auditor even after it is dealt with
        assert limb["status"] == "points_to_review" and "check how each was dealt with" in limb["review"][0]
        assert limb["discrepancies"][0]["dealt_with"] and limb["discrepancies"][0]["books_adjusted"]

    def test_a_programme_outside_the_year_does_not_count(self, w):
        plan(w)
        assert pack(w, fy=THIS_FY - 3)["physical_verification"]["programmes"] == []

    def test_a_cycle_that_ended_with_assets_unchecked_is_an_exception(self, w):
        plan(w, start=TODAY - dt.timedelta(days=200), months=3)
        fy = THIS_FY if TODAY - dt.timedelta(days=200) >= dt.date(THIS_FY, 4, 1) else THIS_FY - 1
        limb = pack(w, fy=fy)["physical_verification"]
        assert limb["status"] == "points_to_review" and "2 of 2 asset(s) not verified" in limb["review"][0]
        assert limb["programmes"][0]["overdue"] == ["A", "B"]


# ================================================================================================= (c) title deeds =====
class TestTitleDeeds:
    def test_with_no_class_marked_immovable_the_app_does_not_claim_there_is_none(self, w):
        limb = pack(w)["title_deeds"]
        assert limb["status"] == "information_missing" and "cannot tell" in limb["missing"][0]

    def test_unanswered_then_in_the_company_name(self, w, land):
        a = building(w, land)
        limb = pack(w)["title_deeds"]
        assert limb["unanswered"] == ["BLD-1"] and limb["status"] == "information_missing"
        answer(w, a, OURS)
        limb = pack(w, basis="schedule_ii")["title_deeds"]
        assert (limb["status"], limb["properties"], limb["held_in_company_name"], limb["rows"]) == ("no_gaps_found", 1, 1, [])
        # the building has no Ind AS basis, so on that basis the pack says it is showing recorded cost
        limb = pack(w)["title_deeds"]
        assert limb["status"] == "points_to_review" and limb["review"][0].startswith("BLD-1: Recorded cost shown")

    def test_the_rows_are_the_same_ones_the_disclosure_shows_entered_once(self, w, land):
        answer(w, building(w, land), NOT_OURS)
        limb = pack(w)["title_deeds"]
        disclosure = w.get("/api/title-deeds", params={"entity_id": w.eid, "fy_start_year": 2026, "basis": "ind_as"}).json()
        assert limb["rows"] == disclosure["caro_rows"] and limb["rows"][0]["held_in_name_of"] == "S. Rao"
        assert limb["status"] == "points_to_review" and "1 property(ies) are not held" in " ".join(limb["review"])

    def test_a_leased_property_is_left_out_and_a_dispute_is_pointed_out(self, w, land):
        leased, disputed = building(w, land), building(w, land, "BLD-2")
        answer(w, leased, {"property_description": "Leased shed", "is_lessee_property": True, "lease_reference": "Lease 7/2020"})
        answer(w, disputed, OURS | {"in_dispute": True, "dispute_note": "Suit filed by a former owner"})
        limb = pack(w)["title_deeds"]
        assert (limb["leased"], limb["held_in_company_name"], limb["rows"]) == (1, 1, [])
        assert any(r.startswith("BLD-2: held in the company's name, but the title is in dispute") for r in limb["review"])


# ================================================================================================= (d) revaluation =====
class TestRevaluation:
    def two(self, w):
        return (complete(w, "A", acquired_on="2026-04-01", put_to_use_on="2026-04-01"),
                complete(w, "B", acquired_on="2026-04-01", put_to_use_on="2026-04-01"))

    def test_nothing_revalued(self, w):
        self.two(w)
        limb = pack(w)["revaluation"]
        assert (limb["status"], limb["revalued_during_year"], limb["valuer_basis"]) == ("no_gaps_found", False, None)

    def test_a_change_of_10_percent_or_more_is_stated_from_the_same_report_as_stage_10(self, w):
        a, b = self.two(w)
        for asset in (a, b):
            event(w, asset, "revalue", "2026-10-01", "1300000.00")
        limb = pack(w)["revaluation"]
        stage10 = w.get("/api/revaluation-report", params={"entity_id": w.eid, "fy_start_year": 2026, "basis": "ind_as"}).json()
        assert limb["report"] == stage10 and limb["report"]["classes"][0]["meets_threshold"]
        assert limb["revalued_during_year"] and limb["valuer_basis"] == "all_registered"
        assert limb["status"] == "points_to_review" and "amount of change has to be stated" in limb["review"][-1]

    def test_an_asset_not_held_in_the_year_cannot_make_that_year_incomplete(self, w):
        complete(w, "OLD", acquired_on="2024-04-01", put_to_use_on="2024-04-01")
        complete(w, "LATER", bases=[])  # bought in 2026-27 and has no basis
        assert pack(w, fy=2025)["revaluation"]["status"] == "no_gaps_found"
        limb = pack(w, fy=2026)["revaluation"]
        assert limb["status"] == "information_missing" and "LATER" in limb["missing"][0]

    def test_a_valuer_who_is_not_registered_is_pointed_out(self, w):
        a, b = self.two(w)
        event(w, a, "revalue", "2026-10-01", "1000000.00")
        event(w, b, "revalue", "2026-10-01", "1000000.00", is_registered_valuer=False)
        limb = pack(w)["revaluation"]
        assert limb["valuer_basis"] == "some_registered" and "Revalued without a registered valuer: B." in limb["review"]

    def test_an_unstated_valuer_answer_is_missing_information(self, w):
        a = complete(w, acquired_on="2026-04-01", put_to_use_on="2026-04-01")
        event(w, a, "revalue", "2026-10-01", "1000000.00")
        # revaluations recorded before Stage 10 have no answer: reproduce one past the append-only guard
        w.db.execute(text("ALTER TABLE asset_event DISABLE TRIGGER USER"))
        w.db.execute(text("UPDATE asset_event SET is_registered_valuer = NULL WHERE event_type = 'revalue'"))
        w.db.execute(text("ALTER TABLE asset_event ENABLE TRIGGER USER"))
        w.db.expire_all()
        limb = pack(w)["revaluation"]
        assert limb["valuer_basis"] == "not_stated" and limb["status"] == "information_missing" and "PM-001" in limb["missing"][0]


# ================================================================================================= (e) benami ==========
class TestBenami:
    def test_nothing_is_assumed_until_the_representation_is_recorded(self, w):
        limb = pack(w)["benami"]
        assert limb["status"] == "information_missing" and limb["latest"] is None
        assert benami(w).status_code == 201
        limb = pack(w)["benami"]
        assert limb["status"] == "no_gaps_found" and limb["latest"]["representation_reference"] == "MRL-2026 para 9"
        assert pack(w, fy=2025)["benami"]["latest"] is None  # one year says nothing about another

    @pytest.mark.parametrize("over,words", [
        ({"representation_reference": "  "}, "Attach the representation"),
        ({"represented_by": ""}, "Attach the representation"),
        ({"represented_on": (TODAY + dt.timedelta(days=1)).isoformat()}, "representation date"),
        ({"represented_on": "2026-03-31"}, "representation date"),
        ({"has_proceedings": True, "disclosed_in_financial_statements": True}, "Describe the proceedings"),
        ({"has_proceedings": True, "proceedings_details": "Notice received on one plot"}, "disclosed"),
    ])
    def test_an_incomplete_representation_is_refused(self, w, over, words):
        response = benami(w, **over)
        assert response.status_code == 422 and words in response.json()["detail"]

    def test_undisclosed_proceedings_raise_a_finding_which_a_correction_closes(self, w):
        details = {"has_proceedings": True, "proceedings_details": "Notice received on one plot"}
        assert benami(w, **details, disclosed_in_financial_statements=False).status_code == 201
        limb = pack(w)["benami"]
        assert limb["status"] == "points_to_review" and "NOT disclosed" in limb["review"][1]
        assert len(open_findings(w)) == 1 and "2026-27" in open_findings(w)[0]["message"]
        benami(w, **details, disclosed_in_financial_statements=True)
        limb = pack(w)["benami"]
        assert limb["history_count"] == 2 and len(limb["review"]) == 1 and open_findings(w) == []
        history = w.get("/api/caro-benami", params={"entity_id": w.eid, "fy_start_year": 2026}).json()
        assert [h["disclosed_in_financial_statements"] for h in history] == [False, True]

    def test_no_proceedings_stores_no_details(self, w):
        saved = benami(w, proceedings_details="left over text", disclosed_in_financial_statements=True).json()
        assert saved["proceedings_details"] is None and saved["disclosed_in_financial_statements"] is None

    def test_the_database_keeps_it_append_only_complete_and_audited(self, w):
        row_id = benami(w).json()["id"]
        assert w.db.scalars(select(AuditLog).where(AuditLog.table_name == "caro_benami")).first().user_id == w.user.id
        for sql in ("UPDATE caro_benami SET represented_by = 'x' WHERE id = :i", "DELETE FROM caro_benami WHERE id = :i"):
            assert "append-only" in fails(w.db, lambda: w.db.execute(text(sql), {"i": row_id}))
        incomplete = dict(entity_id=w.eid, fy_start_year=2026, has_proceedings=True, representation_reference="r",
                          represented_by="p", represented_on=TODAY)
        assert "answer_is_complete" in fails(w.db, lambda: w.db.add(CaroBenami(**incomplete)))


# ================================================================================================= access and safety ===
class TestAccess:
    def test_a_viewer_may_read_the_pack_but_change_nothing(self, w):
        viewer = {"X-User-Id": str(make_user(w.db, "read_only").id)}
        assert w.client.get("/api/caro-pack", params={"entity_id": w.eid, "fy_start_year": 2026}, headers=viewer).status_code == 200
        assert w.client.put(f"/api/entities/{w.eid}/caro-status", headers=viewer,
                            json={"caro_status": "exempt", "caro_basis": "Small company under section 2(85)"}).status_code == 403
        assert w.client.post("/api/caro-benami", headers=viewer, json={
            "entity_id": w.eid, "fy_start_year": 2026, "has_proceedings": False, "representation_reference": "r",
            "represented_by": "p", "represented_on": TODAY.isoformat()}).status_code == 403
        assert w.client.get("/api/caro-pack", params={"entity_id": w.eid, "fy_start_year": 2026}).status_code == 401

    def test_reading_the_pack_changes_nothing(self, w, land):
        complete(w, "A", location=None)
        building(w, land)
        plan(w, codes_and_costs=(("C", "1000.00"),))
        count = lambda: w.db.scalar(text("SELECT count(*) FROM audit_log"))
        before = count()
        pack(w, fy=THIS_FY)
        w.db.flush()
        assert count() == before
