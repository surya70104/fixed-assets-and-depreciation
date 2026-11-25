"""Stage 6: ledger mappings, reconciliation against a LOCKED Trial Balance, the six checks, and explaining findings."""
from __future__ import annotations

import datetime as dt
from decimal import Decimal as D

import pytest
from sqlalchemy import select, text

from app.adapters.trial_balance import LockedTrialBalance, MockTrialBalanceProvider, line
from app.api.deps import get_trial_balance_provider
from app.main import app
from app.models import AuditLog, Finding, ReconRun
from tests.conftest import make_user
from tests.test_schema import fails
from tests.test_stage3 import basis_body, new_asset, w  # noqa: F401  (w is a fixture)

PERIOD_START, PERIOD_END = dt.date(2026, 4, 1), dt.date(2027, 3, 31)
PPE = "Property, Plant and Equipment"


# ---------------------------------------------------------------------------------------------- helpers -----------
@pytest.fixture
def r(w):
    """The Stage 3 world plus a Trial Balance provider the test controls."""
    provider = MockTrialBalanceProvider()
    app.dependency_overrides[get_trial_balance_provider] = lambda: provider
    w.provider = provider
    return w


def money(v) -> D:
    return D(v)


def base_assets(w):
    """LATHE (new), OLD (cut-over) and SOLD (cut-over, disposed in August for 3,00,000), all plant and machinery."""
    new_asset(w, "LATHE", cost="1000000.00", acquired_on="2026-04-20", put_to_use_on="2026-05-10",
              bases=[basis_body("15", residual="50000.00")])
    new_asset(w, "OLD", cost="500000.00", opening_balances=[
        {"basis": "schedule_ii", "occurred_on": "2026-04-01", "amount": "500000.00", "accumulated_depreciation": "240000.00"}],
        bases=[basis_body("15")])
    sold = new_asset(w, "SOLD", cost="400000.00", opening_balances=[
        {"basis": "schedule_ii", "occurred_on": "2026-04-01", "amount": "400000.00", "accumulated_depreciation": "180000.00"}],
        bases=[basis_body("15", residual="220000.00", life_justification="Technical estimate", residual_justification="Valuer quote")]).json()
    assert w.post(f"/api/assets/{sold['id']}/events", {"event_type": "dispose", "occurred_on": "2026-08-15", "consideration": "300000.00"}).status_code == 201


def register_totals(w, basis="schedule_ii"):
    body = w.get("/api/book-depreciation", params={"entity_id": w.eid, "fy_start_year": 2026, "basis": basis}).json()
    return body["totals"][0]


def make_tb(w, *, basis="schedule_ii", locked=True, gross_delta=0, acc_delta=0, expense_delta=0, additions_delta=0,
            proceeds=300000, cwip=0, extra=(), ref="ACME", gross_credit_delta=0) -> LockedTrialBalance:
    """A Trial Balance that agrees with the register exactly, plus whatever deliberate differences the test asks for."""
    t = register_totals(w, basis)
    lines = [
        line("1001", "Plant - Cost", PPE, D(t["closing_cost"]) + gross_delta, opening=t["opening_cost"],
             debit=D(t["additions"]) + additions_delta, credit=D(t["disposal_cost"]) + gross_credit_delta),
        line("1002", "Plant - Accumulated Depreciation", PPE, -(D(t["closing_accumulated"]) + acc_delta)),
        line("5001", "Depreciation Expense", "Indirect expenses", D(t["charge"]) + expense_delta),
        line("4001", "Proceeds on Disposal", "Other income", -D(proceeds)),
        line("1010", "Capital Work in Progress", "CWIP", D(cwip)),
        *extra,
    ]
    tb = LockedTrialBalance(snapshot_ref=f"test:{ref}:{PERIOD_END}", entity_ref=ref, period_start=PERIOD_START, period_end=PERIOD_END,
                            locked_at=dt.datetime(2027, 4, 20, 10, tzinfo=dt.timezone.utc), lines=tuple(lines))
    w.provider.add(tb, locked=locked)
    return tb


def map_all(w, expense=True, proceeds=True, cwip=True):
    put = lambda body: w.put("/api/ledger-mappings", {"entity_id": w.eid} | body)
    assert put({"account_code": "1001", "role": "gross_block", "asset_class_id": w.pm}).status_code == 200
    assert put({"account_code": "1002", "role": "accumulated_depreciation", "asset_class_id": w.pm}).status_code == 200
    if expense:
        assert put({"account_code": "5001", "role": "depreciation_expense"}).status_code == 200
    if proceeds:
        assert put({"account_code": "4001", "role": "disposal_proceeds"}).status_code == 200
    if cwip:
        assert put({"account_code": "1010", "role": "cwip"}).status_code == 200


def run(w, basis="schedule_ii", year=2026, headers=None):
    body = {"entity_id": w.eid, "fy_start_year": year, "basis": basis}
    return w.client.post("/api/reconciliations/run", json=body, headers=headers or w.headers)


def flat(run_json):
    return [l for c in run_json["by_class"] for l in c["lines"]]


def pick(run_json, check=None, item=None, status=None):
    return [l for l in flat(run_json) if (check is None or l["check_code"] == check) and (item is None or l["line_item"] == item)
            and (status is None or l["status"] == status)]


def open_findings(w, **params):
    return w.get("/api/findings", params={"entity_id": w.eid, "status": "open", **params}).json()


def ready(w, **tb):
    """Assets, a matching Trial Balance (with any deliberate differences) and the mappings."""
    base_assets(w)
    make_tb(w, **tb)
    map_all(w)


# ============================================================================================== lock guard =========
class TestLockGuard:
    def test_an_unlocked_trial_balance_is_refused_with_a_clear_409(self, r):
        base_assets(r)
        make_tb(r, locked=False)
        map_all(r)
        response = run(r)
        assert response.status_code == 409 and "unlocked Trial Balance" in response.json()["detail"]
        assert r.db.scalar(select(ReconRun).limit(1)) is None  # nothing was recorded
        assert r.get("/api/findings", params={"entity_id": r.eid}).json() == []

    def test_viewing_an_unlocked_trial_balance_is_refused_too(self, r):
        base_assets(r)
        make_tb(r, locked=False)
        assert r.get("/api/spine/trial-balance", params={"entity_id": r.eid, "fy_start_year": 2026}).status_code == 409

    def test_a_missing_trial_balance_is_a_404(self, r):
        base_assets(r)
        map_all(r)
        response = run(r)
        assert response.status_code == 404 and "No Trial Balance found" in response.json()["detail"]

    def test_no_mappings_is_a_422_that_says_what_to_do(self, r):
        base_assets(r)
        make_tb(r)
        response = run(r)
        assert response.status_code == 422 and "PUT /api/ledger-mappings" in response.json()["detail"]

    def test_locking_the_trial_balance_lets_the_run_through(self, r):
        base_assets(r)
        map_all(r)
        make_tb(r, locked=False)
        assert run(r).status_code == 409
        make_tb(r, locked=True)
        assert run(r).status_code == 201

    def test_the_view_shows_the_locked_trial_balance_with_each_accounts_mapping(self, r):
        base_assets(r)
        make_tb(r)
        map_all(r)
        body = r.get("/api/spine/trial-balance", params={"entity_id": r.eid, "fy_start_year": 2026}).json()
        by_code = {l["account_code"]: l for l in body["lines"]}
        assert by_code["1001"]["mapped_role"] == "gross_block" and by_code["1001"]["mapped_class_code"] == "PM"
        assert by_code["5001"]["mapped_role"] == "depreciation_expense" and by_code["5001"]["mapped_class_code"] is None
        assert body["entity_ref"] == "ACME" and len(body["content_hash"]) == 64 and body["period_end"] == "2027-03-31"

    def test_the_entitys_spine_ref_is_used_to_find_its_trial_balance(self, r):
        base_assets(r)
        make_tb(r, ref="Acme Private Limited")
        map_all(r)
        assert run(r).status_code == 404  # looks for the entity code "ACME"
        assert r.patch(f"/api/entities/{r.eid}", {"spine_ref": "Acme Private Limited"}).status_code == 200
        assert run(r).status_code == 201


# ============================================================================================== acceptance 7 ========
class TestRegisterVersusLedger:
    def test_a_trial_balance_that_agrees_gives_a_clean_run(self, r):
        ready(r)
        body = run(r).json()
        assert body["status"] == "clean" and body["differences_count"] == 0 and body["open_findings_now"] == 0
        gross = pick(body, item="gross_block")[0]
        assert gross["status"] == "matched" and money(gross["difference"]) == 0 and money(gross["register_amount"]) == D("1500000")
        assert {l["status"] for l in pick(body, "REGISTER_VS_LEDGER")} == {"matched"}
        assert open_findings(r) == []

    def test_a_gross_block_difference_is_a_named_open_finding(self, r):
        ready(r, gross_delta=-300000)  # the ledger is 3,00,000 lower than the register
        body = run(r).json()
        assert body["status"] == "differences"
        gross = pick(body, item="gross_block")[0]
        assert gross["status"] == "difference" and money(gross["difference"]) == D("300000.00")
        assert "Register gross block exceeds the ledger by" in gross["message"] and "no ledger support" in gross["message"]
        assert gross["finding_status"] == "open"
        net = pick(body, item="net_block")[0]
        assert money(net["difference"]) == D("300000.00")
        found = {f["finding_type"] for f in open_findings(r)}
        assert found == {"REGISTER_LEDGER_DIFFERENCE"} and len(open_findings(r)) == 2  # gross and net

    def test_a_ledger_above_the_register_names_the_classic_cause(self, r):
        ready(r, gross_delta=125000)
        gross = pick(run(r).json(), item="gross_block")[0]
        assert money(gross["difference"]) == D("-125000.00") and "never reached the register" in gross["message"]

    def test_accumulated_depreciation_difference(self, r):
        ready(r, acc_delta=D("-7506.85"))
        body = run(r).json()
        acc = pick(body, item="accumulated_depreciation")[0]
        assert acc["status"] == "difference" and money(acc["difference"]) == D("7506.85")

    def test_one_paisa_is_still_a_finding(self, r):
        ready(r, gross_delta=D("0.01"))
        body = run(r).json()
        assert money(pick(body, item="gross_block")[0]["difference"]) == D("-0.01") and body["status"] == "differences"

    def test_results_are_grouped_by_asset_class_with_entity_lines_separate(self, r):
        ready(r, gross_delta=-1)
        body = run(r).json()
        groups = {g["class_code"]: g for g in body["by_class"]}
        assert {"PM", "ENTITY"} <= set(groups)
        assert {"gross_block", "accumulated_depreciation", "net_block"} <= {l["line_item"] for l in groups["PM"]["lines"]}
        assert {"depreciation_charge", "disposal_proceeds"} <= {l["line_item"] for l in groups["ENTITY"]["lines"]}
        assert groups["ENTITY"]["asset_class_id"] is None

    def test_a_class_with_no_ledger_mapped_cannot_be_reconciled(self, r):
        base_assets(r)
        make_tb(r)
        assert r.put("/api/ledger-mappings", {"entity_id": r.eid, "account_code": "5001", "role": "depreciation_expense"}).status_code == 200
        body = run(r).json()
        assert {l["status"] for l in pick(body, "REGISTER_VS_LEDGER")} == {"unmapped"}
        assert "LEDGER_NOT_MAPPED" in {f["finding_type"] for f in open_findings(r)}

    def test_the_run_remembers_exactly_which_locked_trial_balance_it_used(self, r):
        ready(r)
        tb = r.provider.get_locked_trial_balance("ACME", PERIOD_END)
        body = run(r).json()
        assert body["tb_snapshot_ref"] == tb.snapshot_ref and body["tb_content_hash"] == tb.content_hash
        assert body["tb_period_end"] == "2027-03-31" and body["tb_entity_ref"] == "ACME" and body["summary"]["mappings"] == 5

    def test_the_numbers_come_from_the_books_schedule_of_the_chosen_basis(self, r):
        base_assets(r)
        new_asset(r, "IND", cost="100000.00", acquired_on="2026-04-20", put_to_use_on="2026-05-10",
                  bases=[basis_body("10", basis="ind_as", life_justification="Management estimate")])
        make_tb(r, basis="ind_as")
        map_all(r)
        body = run(r, basis="ind_as").json()
        assert body["basis"] == "ind_as" and money(pick(body, item="gross_block")[0]["register_amount"]) == D("100000")


# ============================================================================================== acceptance 6 ========
class TestDepreciationRecomputation:
    def test_a_matching_charge_is_matched(self, r):
        ready(r)
        body = run(r).json()
        charge = pick(body, "DEPRECIATION_RECOMPUTATION")[0]
        assert charge["status"] == "matched" and money(charge["register_amount"]) == D("89899.54")

    def test_an_unexplained_difference_is_an_open_finding(self, r):
        ready(r, expense_delta=-5000)
        body = run(r).json()
        charge = pick(body, "DEPRECIATION_RECOMPUTATION")[0]
        assert charge["status"] == "difference" and money(charge["difference"]) == D("5000.00")
        assert "Recomputed depreciation exceeds the ledger charge by" in charge["message"]
        f = next(x for x in open_findings(r) if x["finding_type"] == "DEPRECIATION_DIFFERENCE")
        assert f["severity"] == "defect" and f["details"]["recomputed_charge"] == "89899.54" and f["details"]["difference"] == "5000.00"

    def test_a_documented_explanation_resolves_it_and_is_kept(self, r):
        ready(r, expense_delta=-5000)
        first = run(r).json()
        finding_id = pick(first, "DEPRECIATION_RECOMPUTATION")[0]["finding_id"]
        resolved = r.post(f"/api/findings/{finding_id}/resolve",
                          {"note": "Ledger charge excludes 5,000 for a pump transferred in March; the entry is posted in April."})
        assert resolved.status_code == 200, resolved.text
        body = resolved.json()
        assert body["status"] == "resolved" and body["resolution_kind"] == "explained" and body["resolved_by"] == r.user.id
        assert "pump transferred" in body["resolution_note"] and body["resolved_at"] is not None
        shown = r.get(f"/api/reconciliations/{first['id']}").json()
        line = pick(shown, "DEPRECIATION_RECOMPUTATION")[0]
        assert line["finding_status"] == "resolved" and line["finding_resolution_kind"] == "explained"
        assert shown["open_findings_now"] == 0

    def test_a_later_run_keeps_the_explanation_while_the_numbers_are_identical(self, r):
        ready(r, expense_delta=-5000)
        fid = pick(run(r).json(), "DEPRECIATION_RECOMPUTATION")[0]["finding_id"]
        r.post(f"/api/findings/{fid}/resolve", {"note": "Timing: posted in April"})
        second = run(r).json()
        line = pick(second, "DEPRECIATION_RECOMPUTATION")[0]
        assert line["status"] == "explained" and line["finding_id"] == fid and second["status"] == "clean"
        assert open_findings(r, finding_type="DEPRECIATION_DIFFERENCE") == []

    def test_if_the_numbers_change_the_old_explanation_no_longer_covers_them(self, r):
        ready(r, expense_delta=-5000)
        fid = pick(run(r).json(), "DEPRECIATION_RECOMPUTATION")[0]["finding_id"]
        r.post(f"/api/findings/{fid}/resolve", {"note": "Timing: posted in April"})
        make_tb(r, expense_delta=-9000)  # the locked Trial Balance now differs by a different amount
        third = run(r).json()
        line = pick(third, "DEPRECIATION_RECOMPUTATION")[0]
        assert line["status"] == "difference" and line["finding_id"] != fid and money(line["difference"]) == D("9000.00")
        assert third["status"] == "differences"

    def test_a_difference_that_goes_away_closes_its_finding_as_fixed(self, r):
        ready(r, expense_delta=-5000)
        fid = pick(run(r).json(), "DEPRECIATION_RECOMPUTATION")[0]["finding_id"]
        make_tb(r)  # the ledger was corrected
        again = run(r).json()
        assert again["status"] == "clean"
        closed = next(f for f in r.get("/api/findings", params={"entity_id": r.eid, "status": "resolved"}).json() if f["id"] == fid)
        assert closed["resolution_kind"] == "fixed" and closed["resolved_at"] is not None and closed["resolution_note"]

    def test_the_same_difference_on_a_rerun_is_the_same_open_finding_not_a_duplicate(self, r):
        ready(r, expense_delta=-5000)
        first = pick(run(r).json(), "DEPRECIATION_RECOMPUTATION")[0]["finding_id"]
        second = pick(run(r).json(), "DEPRECIATION_RECOMPUTATION")[0]["finding_id"]
        assert first == second and len(open_findings(r, finding_type="DEPRECIATION_DIFFERENCE")) == 1

    def test_entity_level_and_class_level_expense_ledgers_are_not_double_counted(self, r):
        base_assets(r)
        make_tb(r)
        map_all(r, expense=False)
        r.put("/api/ledger-mappings", {"entity_id": r.eid, "account_code": "5001", "role": "depreciation_expense", "asset_class_id": r.pm})
        body = run(r).json()
        assert [l["status"] for l in pick(body, "DEPRECIATION_RECOMPUTATION")] == ["matched"]


# ============================================================================================== additions ============
class TestAdditionsAndThreshold:
    def test_register_additions_are_compared_with_the_ledger_capex(self, r):
        ready(r)
        line = pick(run(r).json(), "ADDITIONS")[0]
        assert line["status"] == "matched" and money(line["register_amount"]) == D("1000000")

    def test_a_capex_difference_is_a_finding(self, r):
        ready(r, additions_delta=-100000)
        body = run(r).json()
        line = pick(body, "ADDITIONS")[0]
        assert line["status"] == "difference" and money(line["difference"]) == D("100000.00") and "written off" in line["message"]
        assert "ADDITIONS_DIFFERENCE" in {f["finding_type"] for f in open_findings(r)}

    def test_without_ledger_movement_additions_are_not_checked(self, r):
        base_assets(r)
        t = register_totals(r)
        r.provider.add(LockedTrialBalance("x", "ACME", PERIOD_START, PERIOD_END, None, (
            line("1001", "Plant - Cost", PPE, t["closing_cost"]), line("1002", "Acc", PPE, "-" + t["closing_accumulated"]),
            line("5001", "Dep", "Exp", t["charge"]), line("4001", "Proceeds", "Inc", "-300000"), line("1010", "CWIP", "CWIP", "0"))))
        map_all(r)
        body = run(r).json()
        assert pick(body, "ADDITIONS")[0]["status"] == "not_checked" and "does not carry this year's movement" in pick(body, "ADDITIONS")[0]["message"]

    def test_a_small_addition_below_the_threshold_is_flagged(self, r):
        base_assets(r)
        assert r.patch(f"/api/entities/{r.eid}", {"capitalisation_threshold": "10000.00"}).json()["capitalisation_threshold"] == "10000.00"
        new_asset(r, "PUMP", cost="8000.00", acquired_on="2026-06-01", put_to_use_on="2026-06-05", bases=[basis_body("15")])
        make_tb(r)
        map_all(r)
        body = run(r).json()
        flagged = pick(body, "CAPITALISATION_THRESHOLD", status="flagged")
        assert [l["subject_label"] for l in flagged] == ["PUMP - addition"] and "possible revenue expenditure" in flagged[0]["message"]
        f = next(x for x in open_findings(r) if x["finding_type"] == "ADDITION_BELOW_CAPITALISATION_THRESHOLD")
        assert f["severity"] == "warning" and f["subject_table"] == "asset" and f["details"]["threshold"] == "10000.00"

    def test_without_a_threshold_the_test_says_it_was_not_run(self, r):
        ready(r)
        line_ = pick(run(r).json(), "CAPITALISATION_THRESHOLD")[0]
        assert line_["status"] == "not_checked" and "PATCH /api/entities" in line_["message"]

    def test_the_threshold_can_be_set_and_cleared(self, r):
        assert r.patch(f"/api/entities/{r.eid}", {"capitalisation_threshold": "5000"}).json()["capitalisation_threshold"] == "5000.00"
        assert r.patch(f"/api/entities/{r.eid}", {"capitalisation_threshold": None}).json()["capitalisation_threshold"] is None
        assert r.patch(f"/api/entities/{r.eid}", {"capitalisation_threshold": "-1"}).status_code == 422
        assert r.patch(f"/api/entities/{r.eid}", {"capitalisation_threshold": "1.234"}).status_code == 422


# ============================================================================================== disposals ============
class TestDisposals:
    def _scrap(self, r, consideration="0.00", code="SCRAP"):
        asset = new_asset(r, code, cost="60000.00", opening_balances=[
            {"basis": "schedule_ii", "occurred_on": "2026-04-01", "amount": "60000.00", "accumulated_depreciation": "60000.00"}],
            bases=[basis_body("15")]).json()
        body = {"event_type": "dispose", "occurred_on": "2026-09-01"}
        if consideration is not None:
            body["consideration"] = consideration
        r.post(f"/api/assets/{asset['id']}/events", body)

    def test_a_disposal_with_zero_consideration_is_flagged(self, r):
        base_assets(r)
        self._scrap(r)
        make_tb(r)
        map_all(r)
        flagged = pick(run(r).json(), "DISPOSALS", status="flagged")
        assert [l["subject_label"] for l in flagged] == ["SCRAP - disposal"] and "zero consideration recorded" in flagged[0]["message"]
        f = next(x for x in open_findings(r) if x["finding_type"] == "DISPOSAL_ZERO_CONSIDERATION")
        assert f["severity"] == "warning" and f["subject_table"] == "asset"

    def test_a_disposal_with_no_consideration_at_all_is_flagged(self, r):
        base_assets(r)
        self._scrap(r, consideration=None, code="GIVEN")
        make_tb(r)
        map_all(r)
        assert "no consideration recorded" in pick(run(r).json(), "DISPOSALS", status="flagged")[0]["message"]

    def test_a_disposal_with_consideration_is_not_flagged(self, r):
        ready(r)
        assert pick(run(r).json(), "DISPOSALS", status="flagged") == []

    def test_proceeds_in_the_ledger_must_match_the_registers_consideration(self, r):
        ready(r)
        assert pick(run(r).json(), item="disposal_proceeds")[0]["status"] == "matched"
        make_tb(r, proceeds=250000)
        line_ = pick(run(r).json(), item="disposal_proceeds")[0]
        assert line_["status"] == "difference" and money(line_["difference"]) == D("50000.00")
        assert "DISPOSAL_PROCEEDS_DIFFERENCE" in {f["finding_type"] for f in open_findings(r)}

    def test_the_cost_credited_to_the_gross_block_must_match_the_registers_disposals(self, r):
        ready(r, gross_credit_delta=-40000)
        line_ = pick(run(r).json(), item="disposal_cost")[0]
        assert line_["status"] == "difference" and money(line_["difference"]) == D("40000.00")
        assert "DISPOSAL_COST_DIFFERENCE" in {f["finding_type"] for f in open_findings(r)}

    def test_disposal_credits_in_the_ledger_with_no_register_disposal_are_a_finding(self, r):
        it = r.post("/api/asset-classes", {"entity_id": r.eid, "code": "IT", "name": "Computers", "asset_category": "ppe",
                                           "schedule_ii_class_code": "COMPUTERS_END_USER"}).json()
        new_asset(r, "LAPTOP", asset_class_id=it["id"], cost="80000.00", acquired_on="2026-05-01", put_to_use_on="2026-05-05",
                  bases=[basis_body("3")])
        t = r.get("/api/book-depreciation", params={"entity_id": r.eid, "fy_start_year": 2026, "basis": "schedule_ii"}).json()
        charge = D(t["totals"][0]["charge"])
        acc = D(t["totals"][0]["closing_accumulated"])
        r.provider.add(LockedTrialBalance("x", "ACME", PERIOD_START, PERIOD_END, None, (
            line("2001", "IT - Cost", PPE, "80000.00", opening="0", debit="80000.00", credit="30000.00"),
            line("2002", "IT - Acc", PPE, -acc), line("5001", "Dep", "Exp", charge))))
        for body in ({"account_code": "2001", "role": "gross_block", "asset_class_id": it["id"]},
                     {"account_code": "2002", "role": "accumulated_depreciation", "asset_class_id": it["id"]},
                     {"account_code": "5001", "role": "depreciation_expense"}):
            r.put("/api/ledger-mappings", {"entity_id": r.eid} | body)
        body = run(r).json()
        f = next(x for x in open_findings(r) if x["finding_type"] == "LEDGER_DISPOSAL_WITHOUT_REGISTER")
        assert f["severity"] == "defect" and "records no disposal" in f["message"]


# ============================================================================================== CWIP =================
class TestCwipPutToUse:
    def _lathe2(self, r):
        new_asset(r, "LATHE2", cost="300000.00", acquired_on="2026-09-01", put_to_use_on="2026-11-15", bases=[basis_body("15")])

    def test_an_asset_put_to_use_but_still_in_cwip_is_flagged(self, r):
        base_assets(r)
        self._lathe2(r)
        make_tb(r, gross_delta=-300000, cwip=300000)  # the ledger gross block never received it; CWIP still holds it
        map_all(r)
        body = run(r).json()
        flagged = pick(body, "CWIP_PUT_TO_USE", status="flagged")
        assert [l["subject_label"] for l in flagged] == ["LATHE2 - put to use"] and "overstates CWIP" in flagged[0]["message"]
        f = next(x for x in open_findings(r) if x["finding_type"] == "CWIP_NOT_TRANSFERRED")
        assert f["severity"] == "warning" and f["details"]["put_to_use_on"] == "2026-11-15"

    def test_it_is_not_flagged_when_the_cost_reached_the_gross_block(self, r):
        base_assets(r)
        self._lathe2(r)
        make_tb(r, cwip=300000)
        map_all(r)
        assert pick(run(r).json(), "CWIP_PUT_TO_USE", status="flagged") == []

    def test_without_a_cwip_account_the_check_says_it_was_not_run(self, r):
        base_assets(r)
        make_tb(r)
        map_all(r, cwip=False)
        assert pick(run(r).json(), "CWIP_PUT_TO_USE")[0]["status"] == "not_checked"


# ============================================================================================== fully depreciated ===
class TestFullyDepreciatedInUse:
    def test_an_active_asset_at_its_residual_is_a_useful_life_review_item(self, r):
        base_assets(r)
        new_asset(r, "OLDM", cost="90000.00", opening_balances=[
            {"basis": "schedule_ii", "occurred_on": "2026-04-01", "amount": "90000.00", "accumulated_depreciation": "90000.00"}],
            bases=[basis_body("15")])
        make_tb(r)
        map_all(r)
        flagged = pick(run(r).json(), "FULLY_DEPRECIATED_IN_USE", status="flagged")
        assert [l["subject_label"] for l in flagged] == ["OLDM - fully depreciated"] and "review its useful life" in flagged[0]["message"]
        f = next(x for x in open_findings(r) if x["finding_type"] == "FULLY_DEPRECIATED_IN_USE")
        assert f["severity"] == "warning"

    def test_assets_with_value_left_and_disposed_assets_are_not_flagged(self, r):
        ready(r)
        assert pick(run(r).json(), "FULLY_DEPRECIATED_IN_USE") == []


# ============================================================================================== other findings ======
class TestMappingAndRegisterGaps:
    def test_a_trial_balance_account_beside_mapped_ones_but_not_mapped_is_warned(self, r):
        base_assets(r)
        make_tb(r, extra=(line("1003", "Furniture - Cost", PPE, "45000.00"),))
        map_all(r)
        body = run(r).json()
        f = next(x for x in open_findings(r) if x["finding_type"] == "TB_ACCOUNT_NOT_MAPPED")
        assert f["severity"] == "warning" and "1003" in f["message"] and body["summary"]["unmapped_tb_accounts"] == 1

    def test_a_mapped_account_missing_from_the_trial_balance_is_warned(self, r):
        ready(r)
        r.put("/api/ledger-mappings", {"entity_id": r.eid, "account_code": "7777", "role": "cwip"})
        run(r)
        f = next(x for x in open_findings(r) if x["finding_type"] == "MAPPED_ACCOUNT_MISSING_FROM_TB")
        assert "7777" in f["message"] and "counted as nil" in f["message"]

    def test_an_asset_that_cannot_be_computed_is_a_finding_and_does_not_stop_the_run(self, r):
        ready(r)
        new_asset(r, "NOLIFE", cost="1000.00", acquired_on="2026-04-20", put_to_use_on="2026-05-10",
                  bases=[{"basis": "schedule_ii", "method": "straight_line"}])
        body = run(r).json()
        f = next(x for x in open_findings(r) if x["finding_type"] == "ASSET_NOT_COMPUTABLE")
        assert f["severity"] == "defect" and "NOLIFE" in f["message"] and "useful life" in f["message"]
        assert body["status"] == "differences" and pick(body, item="gross_block")[0]["register_amount"] is not None

    def test_an_asset_with_no_basis_for_the_chosen_basis_is_left_out_and_said_so(self, r):
        ready(r)
        new_asset(r, "NOBASIS", cost="1000.00", acquired_on="2026-04-20", put_to_use_on="2026-05-10")
        run(r)
        assert any(f["finding_type"] == "ASSET_NOT_COMPUTABLE" and "no schedule_ii basis" in f["message"] for f in open_findings(r))

    def test_a_depreciation_convention_that_is_not_implemented_is_refused(self, r):
        ready(r)
        r.db.execute(text("UPDATE entity SET depreciation_convention = 'monthly' WHERE id = :e"), {"e": r.eid})
        r.db.flush()
        assert run(r).status_code == 422


# ============================================================================================== mappings API =========
class TestLedgerMappings:
    def test_map_change_list_and_remove(self, r):
        made = r.put("/api/ledger-mappings", {"entity_id": r.eid, "account_code": "1001", "role": "gross_block", "asset_class_id": r.pm,
                                              "account_name": "Plant - Cost"})
        assert made.status_code == 200 and made.json()["role"] == "gross_block" and made.json()["account_name"] == "Plant - Cost"
        changed = r.put("/api/ledger-mappings", {"entity_id": r.eid, "account_code": "1001", "role": "cwip"})  # same account again
        assert changed.json()["id"] == made.json()["id"] and changed.json()["role"] == "cwip" and changed.json()["asset_class_id"] is None
        assert [m["account_code"] for m in r.get("/api/ledger-mappings", params={"entity_id": r.eid}).json()] == ["1001"]
        assert r.client.delete(f"/api/ledger-mappings/{made.json()['id']}", headers=r.headers).status_code == 204
        assert r.get("/api/ledger-mappings", params={"entity_id": r.eid}).json() == []

    def test_gross_block_and_accumulated_depreciation_must_name_a_class(self, r):
        for role in ("gross_block", "accumulated_depreciation"):
            refused = r.put("/api/ledger-mappings", {"entity_id": r.eid, "account_code": "1", "role": role})
            assert refused.status_code == 422 and "asset class" in refused.json()["detail"]

    def test_the_other_roles_may_be_entity_wide_or_class_specific(self, r):
        for role in ("depreciation_expense", "disposal_proceeds", "cwip"):
            assert r.put("/api/ledger-mappings", {"entity_id": r.eid, "account_code": role, "role": role}).status_code == 200
            assert r.put("/api/ledger-mappings", {"entity_id": r.eid, "account_code": role + "-pm", "role": role, "asset_class_id": r.pm}).status_code == 200

    def test_the_class_must_belong_to_the_entity_and_the_role_must_exist(self, r):
        other = r.post("/api/entities", {"code": "OTHER", "name": "Other", "framework": "as"}).json()["id"]
        foreign = r.post("/api/asset-classes", {"entity_id": other, "code": "X", "name": "x", "asset_category": "ppe"}).json()["id"]
        assert r.put("/api/ledger-mappings", {"entity_id": r.eid, "account_code": "1", "role": "gross_block", "asset_class_id": foreign}).status_code == 422
        assert r.put("/api/ledger-mappings", {"entity_id": r.eid, "account_code": "1", "role": "expenses"}).status_code == 422
        assert r.put("/api/ledger-mappings", {"entity_id": 999999, "account_code": "1", "role": "cwip"}).status_code == 404
        assert r.client.delete("/api/ledger-mappings/999999", headers=r.headers).status_code == 404

    def test_mappings_are_audited_and_versioned(self, r):
        m = r.put("/api/ledger-mappings", {"entity_id": r.eid, "account_code": "1001", "role": "gross_block", "asset_class_id": r.pm}).json()
        r.put("/api/ledger-mappings", {"entity_id": r.eid, "account_code": "1001", "role": "gross_block", "asset_class_id": r.pm, "account_name": "Renamed"})
        again = r.get("/api/ledger-mappings", params={"entity_id": r.eid}).json()[0]
        assert again["version"] == m["version"] + 1
        actions = [a.action for a in r.db.scalars(select(AuditLog).where(AuditLog.table_name == "ledger_mapping", AuditLog.row_id == str(m["id"])).order_by(AuditLog.id))]
        assert actions == ["INSERT", "UPDATE"]

    def test_the_database_requires_a_class_for_gross_block(self, r):
        assert "class_required" in fails(r.db, lambda: r.db.execute(text(
            "INSERT INTO ledger_mapping (entity_id, account_code, role) VALUES (:e, 'z', 'gross_block')"), {"e": r.eid}))


# ============================================================================================== runs, listing, access =
class TestRunsAndAccess:
    def test_runs_are_listed_newest_first_and_can_be_filtered(self, r):
        ready(r)
        first, second = run(r).json(), run(r).json()
        listed = r.get("/api/reconciliations", params={"entity_id": r.eid}).json()
        assert [x["id"] for x in listed] == [second["id"], first["id"]]
        assert r.get("/api/reconciliations", params={"entity_id": r.eid, "basis": "ind_as"}).json() == []
        assert len(r.get("/api/reconciliations", params={"entity_id": r.eid, "fy_start_year": 2026}).json()) == 2
        assert r.get("/api/reconciliations/999999").status_code == 404

    def test_a_run_is_a_permanent_record(self, r):
        ready(r, gross_delta=-1)
        body = run(r).json()
        assert "append-only" in fails(r.db, lambda: r.db.execute(text("UPDATE recon_run SET status = 'clean' WHERE id = :i"), {"i": body["id"]}))
        assert "append-only" in fails(r.db, lambda: r.db.execute(text("DELETE FROM recon_line WHERE recon_run_id = :i"), {"i": body["id"]}))

    def test_runs_are_audited(self, r):
        ready(r)
        body = run(r).json()
        row = r.db.scalars(select(AuditLog).where(AuditLog.table_name == "recon_run", AuditLog.row_id == str(body["id"]))).one()
        assert row.action == "INSERT" and row.user_id == r.user.id

    def test_viewers_can_read_but_not_run_map_or_explain(self, r):
        ready(r, expense_delta=-5000)
        body = run(r).json()
        fid = pick(body, "DEPRECIATION_RECOMPUTATION")[0]["finding_id"]
        viewer = make_user(r.db, "read_only")
        r.db.commit()
        h = {"X-User-Id": str(viewer.id)}
        assert r.client.get(f"/api/reconciliations/{body['id']}", headers=h).status_code == 200
        assert r.client.get("/api/ledger-mappings", params={"entity_id": r.eid}, headers=h).status_code == 200
        assert r.client.get("/api/spine/trial-balance", params={"entity_id": r.eid, "fy_start_year": 2026}, headers=h).status_code == 200
        assert run(r, headers=h).status_code == 403
        assert r.client.put("/api/ledger-mappings", json={"entity_id": r.eid, "account_code": "1", "role": "cwip"}, headers=h).status_code == 403
        assert r.client.post(f"/api/findings/{fid}/resolve", json={"note": "Some long enough note"}, headers=h).status_code == 403
        assert r.client.patch(f"/api/entities/{r.eid}", json={"spine_ref": "x"}, headers=h).status_code == 403

    def test_login_is_required(self, r):
        assert r.client.post("/api/reconciliations/run", json={"entity_id": 1, "fy_start_year": 2026, "basis": "schedule_ii"}).status_code == 401
        assert r.client.get("/api/reconciliations", params={"entity_id": 1}).status_code == 401

    def test_bad_input_is_rejected(self, r):
        assert run(r, basis="nonsense").status_code == 422
        assert run(r, year=1800).status_code == 422
        assert r.client.post("/api/reconciliations/run", json={"entity_id": 999999, "fy_start_year": 2026, "basis": "schedule_ii"}, headers=r.headers).status_code == 404

    def test_the_two_bases_keep_separate_findings(self, r):
        base_assets(r)
        new_asset(r, "IND", cost="100000.00", acquired_on="2026-04-20", put_to_use_on="2026-05-10",
                  bases=[basis_body("10", basis="ind_as", life_justification="Management estimate")])
        make_tb(r, basis="schedule_ii", gross_delta=-1)
        map_all(r)
        run(r, "schedule_ii")
        make_tb(r, basis="ind_as", gross_delta=-2)
        run(r, "ind_as")
        gross_findings = [f for f in open_findings(r, finding_type="REGISTER_LEDGER_DIFFERENCE") if f["details"]["line_item"] == "gross_block"]
        assert sorted(f["details"]["difference"] for f in gross_findings) == ["1.00", "2.00"]


# ============================================================================================== explaining ===========
class TestExplainingFindings:
    def _a_difference(self, r):
        ready(r, expense_delta=-5000)
        return pick(run(r).json(), "DEPRECIATION_RECOMPUTATION")[0]["finding_id"]

    def test_the_note_must_be_a_real_sentence(self, r):
        fid = self._a_difference(r)
        assert r.post(f"/api/findings/{fid}/resolve", {"note": "ok"}).status_code == 422
        assert r.post(f"/api/findings/{fid}/resolve", {"note": "          "}).status_code == 422

    def test_a_finding_can_only_be_explained_once(self, r):
        fid = self._a_difference(r)
        assert r.post(f"/api/findings/{fid}/resolve", {"note": "Timing difference, posted in April"}).status_code == 200
        again = r.post(f"/api/findings/{fid}/resolve", {"note": "Trying to explain it again"})
        assert again.status_code == 409 and "already resolved" in again.json()["detail"]

    def test_other_findings_are_closed_by_fixing_their_cause_not_by_explaining(self, r):
        asset = new_asset(r, "PM-X", bases=[basis_body("12")]).json()  # a Stage 3 finding: life 12 vs Schedule II 15
        stage3 = open_findings(r, finding_type="NON_STANDARD_LIFE_NO_JUSTIFICATION")[0]
        refused = r.post(f"/api/findings/{stage3['id']}/resolve", {"note": "Explaining a Stage 3 finding in words"})
        assert refused.status_code == 422 and "closed by fixing their cause" in refused.json()["detail"]

    def test_unknown_finding_is_404(self, r):
        assert r.post("/api/findings/999999/resolve", {"note": "A long enough explanation"}).status_code == 404

    def test_warnings_can_be_explained_too(self, r):
        base_assets(r)
        new_asset(r, "OLDM", cost="90000.00", opening_balances=[
            {"basis": "schedule_ii", "occurred_on": "2026-04-01", "amount": "90000.00", "accumulated_depreciation": "90000.00"}],
            bases=[basis_body("15")])
        make_tb(r)
        map_all(r)
        fid = pick(run(r).json(), "FULLY_DEPRECIATED_IN_USE")[0]["finding_id"]
        resolved = r.post(f"/api/findings/{fid}/resolve", {"note": "Reviewed: the machine is serviced yearly and the life is extended"})
        assert resolved.status_code == 200
        assert pick(run(r).json(), "FULLY_DEPRECIATED_IN_USE")[0]["status"] == "explained"

    def test_the_explanation_is_audited_with_who_and_when(self, r):
        fid = self._a_difference(r)
        r.post(f"/api/findings/{fid}/resolve", {"note": "Posted in April as a timing difference"})
        updates = r.db.scalars(select(AuditLog).where(AuditLog.table_name == "finding", AuditLog.row_id == str(fid), AuditLog.action == "UPDATE")).all()
        assert updates and updates[-1].user_id == r.user.id and updates[-1].new_data["resolution_kind"] == "explained"


class TestOpenCountMatchesWhatTheRunRecorded:
    def test_the_open_count_includes_findings_that_have_no_line_in_the_table(self, r):
        """An unmapped Trial Balance account is a finding but not a table line; the headline count must still include it."""
        base_assets(r)
        make_tb(r, extra=(line("1003", "Furniture - Cost", PPE, "45000.00"),))
        map_all(r)
        body = run(r).json()
        assert body["differences_count"] == 1 and body["open_findings_now"] == 1 and body["status"] == "differences"
