"""Stage 15: one company's year from the first asset to every output, entered only through the API.

It follows the specification's "shape of done": the register ties to the locked Trial Balance; the books figures come from
one set of events; nine assets above the threshold have no component assessment and are listed; two properties are not in the
company's name and their disclosure rows are written; a revaluation crosses 10% of its class and the CARO 3(i)(d) figure is
there; and the deferred tax bridge is produced. Then it checks that the outputs AGREE WITH EACH OTHER.
"""
from __future__ import annotations

import datetime as dt
from decimal import Decimal as D

import pytest
from sqlalchemy import text

from app.adapters.trial_balance import LockedTrialBalance, line
from tests.conftest import make_user
from tests.test_stage3 import basis_body, new_asset, w  # noqa: F401  (w is a fixture)
from tests.test_stage6_api import PERIOD_END, PERIOD_START, r  # noqa: F401  (r is the Trial Balance fixture)
from tests.test_stage10_value_and_title import NOT_OURS, OURS
from tests.test_stage12_caro import DOCUMENT

TODAY = dt.date.today()
ZERO = D(0)
YEAR = 2026
BASIS = "ind_as"


def ok(response, status=(200, 201)):
    assert response.status_code in status, f"{response.status_code}: {response.text[:600]}"
    return response.json()


def both(life, **over):
    return [basis_body(life, **over), basis_body(life, basis=BASIS, life_justification="Technical estimate", **over)]


def build_company(w):
    """Everything a person would enter during the year."""
    buildings = ok(w.post("/api/asset-classes", {"entity_id": w.eid, "code": "BLD", "name": "Buildings", "asset_category": "ppe",
                                                 "schedule_ii_class_code": "BLDG_FACTORY", "block_class_code": "BLDG_OTHER",
                                                 "is_immovable": True}))["id"]
    ok(w.post("/api/component-policies", {"entity_id": w.eid, "asset_class_id": w.pm, "effective_from": "2025-04-01",
                                          "cost_threshold": "500000.00"}))

    def asset(code, cost, on, life="10", **over):
        return ok(new_asset(w, code, description=f"Asset {code}", cost=cost, acquired_on=on, put_to_use_on=on,
                            location=over.pop("location", "Plant 1"), bases=both(life), **over))

    machines = [asset(f"M-{n:02d}", "600000.00", "2025-04-01") for n in range(1, 10)]  # nine above the threshold
    small = asset("M-SMALL", "100000.00", "2025-04-01")
    new_machine = asset("M-NEW", "400000.00", "2026-06-01")
    land = [asset(f"B-{n}", "3000000.00", "2025-04-01", "30", asset_class_id=buildings) for n in (1, 2, 3)]
    asset("LIC-1", "300000.00", "2026-04-01", "5", asset_class_id=w.ia)

    # during the year: an improvement, a sale, and the whole building class revalued
    ok(w.post(f"/api/assets/{small['id']}/events", {"event_type": "improve", "occurred_on": "2026-07-01", "amount": "50000.00"}))
    ok(w.post(f"/api/assets/{machines[8]['id']}/events",
              {"event_type": "dispose", "occurred_on": "2026-09-30", "consideration": "450000.00"}))
    for building in land:
        ok(w.post(f"/api/assets/{building['id']}/events", {
            "event_type": "revalue", "occurred_on": "2026-10-01", "amount": "3600000.00", "is_registered_valuer": True,
            "valuer": "V. Kumar", "valuer_registration": "IBBI/RV/01/2019/1234"}))

    # title deeds: two held outside the company's name, one in it
    ok(w.post(f"/api/assets/{land[0]['id']}/title-deed", NOT_OURS))
    ok(w.post(f"/api/assets/{land[1]['id']}/title-deed", NOT_OURS | {"title_holder": "P. Devi", "related_party": "relative"}))
    ok(w.post(f"/api/assets/{land[2]['id']}/title-deed", OURS))

    # work in progress
    project = ok(w.post("/api/cwip", {"entity_id": w.eid, "kind": "ppe", "code": "SHED", "name": "New shed",
                                      "started_on": "2026-05-01", "original_plan_cost": "1000000.00", "planned_completion": "2027-03-31"}))
    ok(w.post(f"/api/cwip/{project['id']}/events", {"event_type": "spend", "occurred_on": "2026-05-01", "amount": "250000.00"}))

    # physical verification of every physical asset
    programme = ok(w.post("/api/verification/programmes", {"entity_id": w.eid, "name": "Annual 2026-27", "cycle_start": "2026-04-01",
                                                           "cycle_months": 12}))["id"]
    ids = [c["asset_id"] for c in ok(w.get(f"/api/verification/programmes/{programme}"))["not_selected"]]
    ok(w.post(f"/api/verification/programmes/{programme}/items", {"asset_ids": ids}))
    for item in ok(w.get(f"/api/verification/programmes/{programme}"))["items"]:
        ok(w.post(f"/api/verification/items/{item['item_id']}/verifications",
                  {"verified_by": "R. Kumar", "verified_on": "2026-08-20", "found": True}))

    # tax blocks for both years: last year first, because this year opens from it
    for year in (YEAR - 1, YEAR):
        for code in ("PM_GENERAL", "BLDG_OTHER", "INTANGIBLES"):
            ok(w.post("/api/blocks", {"entity_id": w.eid, "block_class_code": code, "tax_year_start": year, "opening_wdv": "0.00"}))
        done = ok(w.post(f"/api/blocks/recompute?entity_id={w.eid}&tax_year_start={year}", {}))
        assert done["errors"] == [] and done["classes_without_block"] == {}
    return {"buildings": buildings, "machines": machines}


def trial_balance(w, ids):
    """A ledger that agrees with the register, built class by class the way a ledger is posted."""
    books = ok(w.get("/api/book-depreciation", params={"entity_id": w.eid, "fy_start_year": YEAR, "basis": BASIS}))
    assert books["assets_with_errors"] == 0
    by_class = {c["asset_class_code"]: c for c in books["totals"][0]["by_class"]}
    rows = {c: [] for c in by_class}
    codes = {a["id"]: a["asset_class_id"] for a in ok(w.get("/api/assets", params={"entity_id": w.eid}))}
    classes = {c["id"]: c["code"] for c in ok(w.get("/api/asset-classes", params={"entity_id": w.eid}))}
    revaluation = {c: [ZERO, ZERO] for c in by_class}  # change in gross, accumulated depreciation removed
    for row in books["rows"]:
        code = classes[codes[row["asset_id"]]]
        rows[code].append(row)
        revaluation[code][0] += D(row["line"].get("revaluation_cost_change", "0"))
        revaluation[code][1] += D(row["line"].get("revaluation_accumulated_eliminated", "0"))
    tb_lines, mappings = [], []
    for n, (code, c) in enumerate(sorted(by_class.items()), start=1):
        class_id = next(i for i, k in classes.items() if k == code)
        gross_change = D(c["closing_cost"]) - D(c["opening_cost"]) - D(c["additions"]) + D(c["disposal_cost"])
        debit = D(c["additions"]) + max(gross_change, ZERO)
        credit = D(c["disposal_cost"]) + max(-gross_change, ZERO)
        tb_lines += [
            line(f"1{n}01", f"{code} cost", "Property, Plant and Equipment", D(c["closing_cost"]), opening=c["opening_cost"],
                 debit=debit, credit=credit),
            line(f"1{n}02", f"{code} accumulated", "Property, Plant and Equipment", -D(c["closing_accumulated"])),
        ]
        mappings += [(f"1{n}01", "gross_block", class_id), (f"1{n}02", "accumulated_depreciation", class_id)]
    tb_lines += [
        line("5001", "Depreciation and amortisation", "Indirect expenses", sum((D(c["charge"]) for c in by_class.values()), ZERO)),
        line("4001", "Proceeds on disposal", "Other income", D("-450000")),
        line("1900", "Capital work in progress", "CWIP", D("250000")),
    ]
    mappings += [("5001", "depreciation_expense", None), ("4001", "disposal_proceeds", None), ("1900", "cwip", None)]
    w.provider.add(LockedTrialBalance(
        snapshot_ref="e2e:locked", entity_ref="ACME", period_start=PERIOD_START, period_end=PERIOD_END,
        locked_at=dt.datetime(2027, 4, 20, 10, tzinfo=dt.timezone.utc), lines=tuple(tb_lines)), locked=True)
    for account, role, class_id in mappings:
        ok(w.put("/api/ledger-mappings", {"entity_id": w.eid, "account_code": account, "role": role, "asset_class_id": class_id}))
    return books


def outputs(w, headers=None):
    get = lambda url, **params: ok(w.client.get(url, params={"entity_id": w.eid, "fy_start_year": YEAR} | params,
                                                 headers=headers or w.headers))
    return {"note": get("/api/schedule-iii"), "caro": get("/api/caro-pack"), "tax": get("/api/deferred-tax"),
            "books": get("/api/book-depreciation", basis=BASIS), "cwip": get("/api/cwip"),
            "revaluation": get("/api/revaluation-report", basis=BASIS), "deeds": get("/api/title-deeds", basis=BASIS)}


def total(note, name):
    return sum((D(c["total_current"][name]) for c in note["ppe_note"]["categories"]), ZERO)


def test_a_year_from_the_first_asset_to_every_output(r):
    w = r
    ids = build_company(w)
    trial_balance(w, ids)
    run = ok(w.post("/api/reconciliations/run", {"entity_id": w.eid, "fy_start_year": YEAR, "basis": BASIS}))

    # 1. the register ties to the locked Trial Balance, revaluation included
    open_lines = [(l["check_code"], l["line_item"], l.get("difference")) for c in run["by_class"] for l in c["lines"]
                  if l["status"] in ("difference", "unmapped")]
    assert run["status"] == "clean", open_lines

    ok(w.put(f"/api/entities/{w.eid}/caro-status", {"caro_status": "applicable", "caro_basis": "Public company; no exemption"}))
    ok(w.post("/api/caro-benami", {"entity_id": w.eid, "fy_start_year": YEAR, "has_proceedings": False,
                                   "document": DOCUMENT,
                                   "representation_reference": "MRL 2026 para 9", "represented_by": "A. Rao",
                                   "represented_on": TODAY.isoformat()}))
    for year, pct in ((YEAR - 1, "25.168"), (YEAR, "25.168")):
        ok(w.post("/api/deferred-tax-rates", {"entity_id": w.eid, "fy_start_year": year, "rate_pct": pct,
                                              "reason": "Effective rate per the computation"}))
    out = outputs(w)
    note, caro, tax, books = out["note"], out["caro"], out["tax"], out["books"]

    # 2. nine assets above the threshold have no component assessment, and they are listed (the sold one drops off)
    open_findings = ok(w.get("/api/findings", params={"entity_id": w.eid, "status": "open", "finding_type": "COMPONENT_NOT_ASSESSED"}))
    gaps = {g["asset_code"] for g in caro["proper_records"]["gaps"] if any("component" in m for m in g["missing"])}
    machine_codes = {f"M-{n:02d}" for n in range(1, 10)}
    assert gaps == machine_codes - {"M-09"} and len(open_findings) == 8, (gaps, len(open_findings))

    # 3. two properties are not in the company's name; the same rows feed both disclosures
    assert [x["asset_code"] for x in caro["title_deeds"]["rows"]] == ["B-1", "B-2"]
    assert note["title_deeds"]["rows"] == out["deeds"]["schedule_iii_rows"] and caro["title_deeds"]["rows"] == out["deeds"]["caro_rows"]
    assert [x["gross_carrying_value"] for x in note["title_deeds"]["rows"]] == [
        x["gross_carrying_value"] for x in caro["title_deeds"]["rows"]]

    # 4. the revaluation crosses 10% of its class, and CARO 3(i)(d) carries the same figure as the note's movement
    buildings = next(c for c in caro["revaluation"]["report"]["classes"] if c["class_code"] == "BLD")
    assert buildings["meets_threshold"] and caro["revaluation"]["report"] == out["revaluation"]
    in_note = next(k for c in note["ppe_note"]["categories"] for k in c["classes"] if k["class_code"] == "BLD")["current"]
    assert D(buildings["net_change"]) == D(in_note["gross_revaluation"]) + D(in_note["accumulated_revaluation"]) != ZERO

    # 5. one set of events: the note, the books schedule and the reconciliation agree on the charge and the net block
    schedule = books["totals"][0]
    assert note["ppe_note"]["left_out"] == [] or all(i["year"] == "previous" for i in note["ppe_note"]["left_out"])
    assert note["ppe_note"]["problems"] == []
    assert total(note, "charge") == D(schedule["charge"])
    assert total(note, "net_closing") == D(schedule["closing_wdv"])
    expense = next(l for c in run["by_class"] for l in c["lines"] if l["line_item"] == "depreciation_charge")
    assert D(expense["register_amount"]) == total(note, "charge")
    assert note["reconciliation"]["status"] == "clean" == caro["proper_records"]["reconciliation"]["status"]

    # 6. work in progress: one figure in the CWIP screen, the note and the ledger comparison
    cwip_line = next(l for c in run["by_class"] for l in c["lines"] if l["line_item"] == "cwip_balance")
    assert D(note["cwip"]["balance_total"]) == D(out["cwip"]["balance_total"]) == D(cwip_line["register_amount"]) == D(250000)

    # 7. the deferred tax bridge is complete, and accounts for every rupee of the note's net block
    assert tax["closing"]["difference"] is not None and tax["movement"] is not None, tax["open_points"]
    outside = sum((D(i["book_value"]) for i in tax["not_compared"] + tax["not_in_use"]), ZERO)
    assert D(tax["closing"]["book"]) + outside == total(note, "net_closing")
    assert D(tax["opening"]["book"]) == sum((D(x["book_opening"]) for x in tax["lines"]), ZERO)
    blocks = ok(w.get("/api/blocks", params={"entity_id": w.eid, "tax_year_start": YEAR}))
    assert D(tax["closing"]["tax"]) == sum((D(b["closing_wdv"]) for b in blocks), ZERO)
    assert D(tax["closing"]["deferred_tax"]) == sum((D(x["deferred_tax"]) for x in tax["lines"]), ZERO)
    assert D(tax["movement"]["amount"]) == D(tax["closing"]["deferred_tax"]) - D(tax["opening"]["deferred_tax"])

    # 8. verification and the rest of CARO have what they need
    assert caro["physical_verification"]["missing"] == [] and caro["benami"]["status"] == "no_gaps_found"

    # 9. no asset carries a tax value (acceptance test 1)
    one = ok(w.get(f"/api/assets/{ids['machines'][0]['id']}"))
    assert not [k for k in one if "wdv" in k or k.startswith("tax_")]

    # 10. reading every output changes nothing, and a viewer sees the same figures
    viewer = {"X-User-Id": str(make_user(w.db, "read_only").id)}
    w.db.flush()
    count = lambda: w.db.scalar(text("SELECT count(*) FROM audit_log"))
    before = count()
    assert outputs(w, viewer) == out
    w.db.flush()
    assert count() == before
