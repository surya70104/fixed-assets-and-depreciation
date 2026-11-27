"""Stage 15, hardening. Each test here is a fault the crash probe found: input that used to crash the app (a 500), or that was
accepted and then broke every report of the company."""
from __future__ import annotations

import datetime as dt
import importlib
import typing
from decimal import Decimal as D

import pytest
from pydantic import BaseModel, ValidationError
from sqlalchemy import text

from app.limits import EARLIEST_DATE, LATEST_DATE, MAX_AMOUNT
from app.main import app
from tests.test_stage3 import basis_body, new_asset, w  # noqa: F401  (w is a fixture)

HUGE = "99999999999999999999"
NUL = "ab\x00cd"
MODULES = ["app.schemas", "app.schemas_assets", "app.schemas_caro", "app.schemas_components", "app.schemas_cwip",
           "app.schemas_deferred_tax", "app.schemas_property", "app.schemas_recon", "app.schemas_tax",
           "app.schemas_verification", "app.schemas_depreciation", "app.schemas_schedule_iii", "app.api.basis"]


# ================================================================================================= dates ==============
def _input_models() -> list[type[BaseModel]]:
    """Every shape the API accepts as a request body, nested ones included - read from the API's own description."""
    spec = app.openapi()
    components = spec["components"]["schemas"]
    names: set[str] = set()

    def walk(node):
        if isinstance(node, dict):
            if "$ref" in node:
                name = node["$ref"].split("/")[-1]
                if name not in names:
                    names.add(name)
                    walk(components[name])
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    for item in spec["paths"].values():
        for operation in item.values():
            walk(operation.get("requestBody", {}))
    found = {}
    for module in map(importlib.import_module, MODULES):
        for name in names:
            candidate = getattr(module, name, None)
            if isinstance(candidate, type) and issubclass(candidate, BaseModel):
                found[name] = candidate
    assert names - set(found) == set(), "a request body shape was not found; add its module to MODULES"
    return list(found.values())


def _is_date(annotation) -> bool:
    return annotation is dt.date or any(_is_date(a) for a in typing.get_args(annotation) if a is not type(None))


def _refused_for_range(model, field, value) -> bool:
    try:
        model.model_validate({field: value})
    except ValidationError as exc:
        return any(e["loc"][:1] == (field,) and e["type"] in ("greater_than_equal", "less_than_equal") for e in exc.errors())
    return False


def test_every_date_in_every_request_body_has_a_sensible_range():
    checked, open_ones = 0, []
    for model in _input_models():
        for field, info in model.model_fields.items():
            if not _is_date(info.annotation):
                continue
            checked += 1
            for bad in ("0001-01-01", "9999-12-31", "1899-12-31", "2101-01-01"):
                if not _refused_for_range(model, field, bad):
                    open_ones.append(f"{model.__name__}.{field} accepts {bad}")
    assert checked >= 20 and open_ones == []


@pytest.mark.parametrize("over", [
    {"acquired_on": "0001-01-01", "put_to_use_on": "0001-01-01"},
    {"acquired_on": "9999-12-31", "put_to_use_on": "9999-12-31"},
])
def test_an_asset_with_an_impossible_year_is_refused(w, over):
    assert new_asset(w, bases=[basis_body("10")], **over).status_code == 422


def test_the_edges_of_the_range_still_work_in_every_report(w):
    assert new_asset(w, "OLDEST", acquired_on=EARLIEST_DATE.isoformat(), put_to_use_on=EARLIEST_DATE.isoformat(),
                     bases=[basis_body("200", life_justification="Heritage structure")]).status_code == 201
    assert new_asset(w, "FUTURE", acquired_on=LATEST_DATE.isoformat(), put_to_use_on=LATEST_DATE.isoformat(),
                     bases=[basis_body("10")]).status_code == 201
    for url in ("/api/book-depreciation", "/api/schedule-iii", "/api/caro-pack", "/api/deferred-tax"):
        response = w.get(url, params={"entity_id": w.eid, "fy_start_year": 2026, "basis": "schedule_ii"})
        assert response.status_code == 200, f"{url}: {response.text}"


def test_a_bad_date_already_saved_spoils_only_its_own_asset(w):
    """The second line of defence, for data saved before the limits existed."""
    good = new_asset(w, "GOOD", bases=[basis_body("10")]).json()
    bad = new_asset(w, "BAD", bases=[basis_body("10")]).json()
    w.db.execute(text("UPDATE asset_basis SET start_on = DATE '0001-01-01' WHERE asset_id = :i"), {"i": bad["id"]})
    w.db.commit()
    w.db.expire_all()
    book = w.get("/api/book-depreciation", params={"entity_id": w.eid, "fy_start_year": 2026, "basis": "schedule_ii"})
    assert book.status_code == 200, book.text
    rows = {r["asset_code"]: r for r in book.json()["rows"]}
    assert rows["GOOD"]["line"] is not None and "outside 1900-2100" in rows["BAD"]["error"]
    note = w.get("/api/schedule-iii", params={"entity_id": w.eid, "fy_start_year": 2026, "basis": "schedule_ii"})
    assert note.status_code == 200 and [i["asset_code"] for i in note.json()["ppe_note"]["left_out"] if i["year"] == "current"] == ["BAD"]
    assert w.get(f"/api/assets/{good['id']}/book-depreciation", params={"fy_start_year": 2026}).status_code == 200


# ================================================================================================= unstorable values ===
def refused(response) -> None:
    assert response.status_code == 422, f"{response.status_code}: {response.text[:300]}"


@pytest.mark.parametrize("url,params", [
    (f"/api/assets/{HUGE}", {}),
    ("/api/assets", {"entity_id": HUGE}),
    ("/api/blocks", {"entity_id": 1, "tax_year_start": HUGE}),
    (f"/api/reconciliations/{HUGE}", {}),
    ("/api/findings", {"entity_id": 1, "finding_type": NUL}),
])
def test_an_id_or_filter_the_database_cannot_hold_is_not_a_crash(w, url, params):
    refused(w.get(url, params=params))


@pytest.mark.parametrize("year", ["0", "-1", "9999", HUGE])
def test_the_trial_balance_year_is_limited(w, year):
    refused(w.get("/api/spine/trial-balance", params={"entity_id": w.eid, "fy_start_year": year}))


def test_a_huge_user_id_in_the_header_is_not_a_crash(w):
    refused(w.client.get("/api/entities", headers={"X-User-Id": HUGE}))


def test_text_that_cannot_be_saved_is_refused_and_nothing_is_changed(w):
    count = lambda: w.db.scalar(text("SELECT count(*) FROM asset"))
    before = count()
    response = new_asset(w, NUL)
    refused(response)
    assert "Nothing was changed" in response.json()["detail"] and count() == before
    refused(w.post("/api/basis-reviews", {"entity_id": w.eid, "fy_start_year": 2025, "asset_ids": [1], "reviewed_on": "2026-04-10",
                                          "reviewed_by": "x" * 5000, "note": "Looked at condition and usage"}))
    assert new_asset(w, "STILL-WORKS").status_code == 201  # the session is usable afterwards


@pytest.mark.parametrize("field,value", [
    ("cost", "999999999999999999999999999999"), ("cost", "99999999999999999999.99"), ("cost", str(MAX_AMOUNT + D("0.01"))),
    ("quantity", "1e30"),
])
def test_an_amount_too_large_is_refused(w, field, value):
    refused(new_asset(w, **{field: value}))


def test_the_largest_amount_is_accepted_and_totalled(w):
    for code in ("A", "B", "C"):
        assert new_asset(w, code, cost=str(MAX_AMOUNT), bases=[basis_body("10")]).status_code == 201
    note = w.get("/api/schedule-iii", params={"entity_id": w.eid, "fy_start_year": 2026, "basis": "schedule_ii"})
    assert note.status_code == 200
    assert D(note.json()["ppe_note"]["categories"][0]["total_current"]["gross_closing"]) == MAX_AMOUNT * 3


# ================================================================================================= speed ==============
def test_entering_an_asset_does_not_get_slower_as_the_class_grows(w):
    """The partly-revalued-class check used to read every asset of the class on every new entry."""
    from sqlalchemy import event as sa_event

    statements: list[str] = []
    connection = w.db.connection()

    def count(*_args) -> None:
        statements.append("q")

    def queries_to_add(code: str) -> int:
        statements.clear()
        assert new_asset(w, code, bases=[basis_body("10")]).status_code == 201
        return len(statements)

    sa_event.listen(connection.engine, "before_cursor_execute", count)
    try:
        for n in range(3):
            queries_to_add(f"A-{n}")
        early = queries_to_add("EARLY")
        for n in range(3, 25):
            queries_to_add(f"A-{n}")
        late = queries_to_add("LATE")
    finally:
        sa_event.remove(connection.engine, "before_cursor_execute", count)
    assert early > 0 and late <= early + 2, (early, late)
