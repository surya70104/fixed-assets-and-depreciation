"""Stage 16: quantity and the benami document (CARO 3(i)(a) and (e)), expense accounts above the capitalisation threshold,
and scanned verification results."""
from __future__ import annotations

import base64
from decimal import Decimal as D

import pytest
from sqlalchemy import text

from app.adapters.trial_balance import line
from app.models import AuditLog, CaroDocument
from tests.test_schema import fails
from tests.test_stage3 import basis_body, new_asset, w  # noqa: F401  (w is a fixture)
from tests.test_stage6_api import make_tb, map_all, open_findings as recon_findings, r, run  # noqa: F401
from tests.test_stage9_verification import CHECKED, check, item, make_asset, plan, view
from tests.test_stage12_caro import DOCUMENT, benami, pack


# ================================================================================================= CARO (a) =========
class TestParticulars:
    def test_missing_quantity_and_location_are_listed_for_tangible_assets_only(self, w):
        new_asset(w, "NO-BOTH", quantity=None, bases=[basis_body("15", basis="ind_as")])
        new_asset(w, "SOFT", quantity=None, asset_class_id=w.ia, bases=[basis_body("5", basis="ind_as", method="straight_line")])
        gaps = {g["asset_code"]: g["missing"] for g in pack(w)["proper_records"]["gaps"]}
        assert "where it is (location)" in gaps["NO-BOTH"] and "quantity (none recorded)" in gaps["NO-BOTH"]
        assert not any("quantity" in x or "location" in x for x in gaps.get("SOFT", []))

    def test_recording_the_particulars_closes_the_gap(self, w):
        asset = new_asset(w, "LATER", quantity=None, bases=[basis_body("15", basis="ind_as")]).json()
        assert w.patch(f"/api/assets/{asset['id']}/particulars", {"quantity": "2", "location": "Bay 4"}).status_code == 200
        gaps = {g["asset_code"]: g["missing"] for g in pack(w)["proper_records"]["gaps"]}
        assert not any("quantity" in x or "location" in x for x in gaps.get("LATER", []))


# ================================================================================================= CARO (e) =========
def attach(name, content):
    return {"document": {"file_name": name, "content_base64": base64.b64encode(content).decode()}}


class TestBenamiDocument:
    def test_without_a_document_the_limb_is_incomplete(self, w):
        assert benami(w, document=None).status_code == 201
        limb = pack(w)["benami"]
        assert limb["status"] == "information_missing"
        assert limb["missing"] == ["The representation document is not attached."]

    def test_the_document_is_stored_and_comes_back_byte_for_byte(self, w):
        content = b"%PDF-1.7\n" + bytes(range(256))
        saved = benami(w, **attach("C:\\papers\\Letter <1>.pdf", content)).json()
        assert saved["document"]["file_name"] == "Letter _1_.pdf" and saved["document"]["size_bytes"] == len(content)
        assert len(saved["document"]["sha256"]) == 64
        assert pack(w)["benami"]["latest"]["document"]["content_type"] == "application/pdf"
        got = w.get(f"/api/caro-benami/{saved['id']}/document")
        assert got.status_code == 200 and got.content == content
        assert got.headers["content-disposition"] == 'attachment; filename="Letter _1_.pdf"'
        assert got.headers["x-content-type-options"] == "nosniff"

    @pytest.mark.parametrize("over, needle", [
        (attach("virus.exe", b"MZ.."), "PDF, a PNG or JPEG"),
        (attach("page.html", b"<html>"), "PDF, a PNG or JPEG"),
        (attach("fake.pdf", b"<html><script>"), "not a real .pdf"),
        (attach("big.pdf", b"%PDF" + b"x" * (5 * 1024 * 1024)), "larger than 5 MB"),
        ({"document": {"file_name": "a.pdf", "content_base64": "not base64 at all!"}}, "did not arrive intact"),
    ])
    def test_a_file_that_is_not_accepted_saves_nothing(self, w, over, needle):
        response = benami(w, **over)
        assert response.status_code == 422 and needle in response.json()["detail"], response.text
        assert pack(w)["benami"]["latest"] is None

    def test_no_document_is_a_404_and_the_stored_file_cannot_be_changed(self, w):
        bare = benami(w, document=None).json()
        assert w.get(f"/api/caro-benami/{bare['id']}/document").status_code == 404
        benami(w, **{"document": DOCUMENT})
        row = w.db.query(CaroDocument).one()
        for sql in ("UPDATE caro_document SET file_name = 'x' WHERE id = :i", "DELETE FROM caro_document WHERE id = :i"):
            assert "append-only" in fails(w.db, lambda: w.db.execute(text(sql), {"i": row.id}))
        assert w.db.query(AuditLog).filter(AuditLog.table_name == "caro_document").count() == 0  # the file is not copied there


# ================================================================================================= written off =======
def expense_lines(body):
    found = [l for c in body["by_class"] for l in c["lines"]] + body.get("entity_lines", [])
    return [l for l in found if l["check_code"] == "EXPENSE_WRITTEN_OFF"]


class TestExpensedPurchases:
    def _world(self, r, threshold="10000.00"):
        if threshold is not None:
            r.patch(f"/api/entities/{r.eid}", {"capitalisation_threshold": threshold})
        new_asset(r, "PUMP", cost="80000.00", bases=[basis_body("15")])
        make_tb(r, extra=(line("6001", "Repairs and maintenance", "Indirect expenses", D("250000.00")),
                          line("6002", "Small tools", "Indirect expenses", D("10000.00"))))
        map_all(r)

    def _map(self, r, *codes):
        for code in codes:
            response = r.put("/api/ledger-mappings", {"entity_id": r.eid, "account_code": code, "role": "expense_review"})
            assert response.status_code == 200, response.text

    def test_a_mapped_expense_account_above_the_threshold_is_flagged(self, r):
        self._world(r)
        self._map(r, "6001", "6002")
        body = run(r).json()
        lines = {l["subject_label"]: l for l in expense_lines(body)}
        assert lines["6001 Repairs and maintenance"]["status"] == "flagged"
        assert "examine the vouchers" in lines["6001 Repairs and maintenance"]["message"]
        assert lines["6002 Small tools"]["status"] == "matched"  # equal to the threshold is not above it
        mine = [f for f in recon_findings(r) if f["finding_type"] == "EXPENSE_ABOVE_CAPITALISATION_THRESHOLD"]
        assert len(mine) == 1 and mine[0]["severity"] == "warning" and mine[0]["details"]["account_code"] == "6001"

    def test_nothing_is_claimed_without_a_mapping_or_a_threshold(self, r):
        self._world(r, threshold=None)
        assert [l["status"] for l in expense_lines(run(r).json())] == ["not_checked"]
        self._map(r, "6001")
        assert [l["status"] for l in expense_lines(run(r).json())] == ["not_checked"]

    def test_an_expense_account_does_not_make_its_group_a_fixed_asset_group(self, r):
        r.patch(f"/api/entities/{r.eid}", {"capitalisation_threshold": "10000.00"})
        new_asset(r, "PUMP", cost="80000.00", bases=[basis_body("15")])
        make_tb(r, extra=(line("6001", "Repairs", "Expenses", D("250000.00")), line("6100", "Salaries", "Expenses", D("900000.00"))))
        map_all(r)
        self._map(r, "6001")
        run(r)
        unmapped = [f["details"]["account_code"] for f in recon_findings(r) if f["finding_type"] == "TB_ACCOUNT_NOT_MAPPED"]
        assert "6100" not in unmapped


# ================================================================================================= scanned results ===
def scan(code, **over):
    return {"asset_code": code, "verified_by": "R. Kumar", "verified_on": CHECKED.isoformat(), "found": True,
            "scan_reference": "SCAN-BATCH-7", "observed_location": "Plant 1", "observed_quantity": "1"} | over


def send(w, pid, rows):
    return w.post(f"/api/verification/programmes/{pid}/scan-results", {"rows": rows})


class TestScans:
    def test_a_batch_is_recorded_and_differences_become_discrepancies(self, w):
        p = plan(w, (("A", "1.00"), ("B", "2.00"), ("C", "3.00"), ("E", "4.00")))
        response = send(w, p.pid, [scan("A"), scan("B", observed_location="Yard"), scan("C", observed_quantity="4"),
                                   scan("E", found=False, observed_location=None, observed_quantity=None)])
        assert response.status_code == 201, response.text
        assert response.json() == {"recorded": 4, "discrepancies": 3}
        found = {i["asset_code"]: i["record"] for i in view(w, p.pid)["items"]}
        assert [found[c]["discrepancy_type"] for c in "ABCE"] == [None, "location", "quantity", "missing"]
        assert found["B"]["source"] == "scan" and found["B"]["scan_reference"] == "SCAN-BATCH-7"
        assert "SCAN-BATCH-7" in found["B"]["discrepancy_note"]
        assert item(w, p, "B")["treatment"] is None  # whether it matters is for a person to say

    def test_all_rows_or_none_and_every_problem_is_named(self, w):
        p = plan(w)
        response = send(w, p.pid, [scan("A"), scan("ZZ"), scan("B", verified_on="2099-01-01")])
        assert response.status_code == 422
        detail = response.json()["detail"]
        assert detail.startswith("Nothing was imported.") and "Row 2 (ZZ)" in detail and "Row 3 (B)" in detail
        assert all(i["record"] is None for i in view(w, p.pid)["items"])

    def test_an_import_never_replaces_an_earlier_check(self, w):
        p = plan(w)
        assert check(w, p.items["A"]).status_code == 201
        response = send(w, p.pid, [scan("B"), scan("A")])
        assert response.status_code == 422 and "already has a record" in response.json()["detail"]
        assert item(w, p, "B")["record"] is None
        assert send(w, p.pid, [scan("B"), scan("B")]).status_code == 422

    def test_one_scanned_result_can_be_typed_in_and_needs_its_reference(self, w):
        p = plan(w)
        assert check(w, p.items["A"], source="scan").status_code == 422
        assert check(w, p.items["A"], scan_reference="X-1").status_code == 422
        saved = check(w, p.items["A"], source="scan", scan_reference="X-1")
        assert saved.status_code == 201 and saved.json()["source"] == "scan"

    def test_an_asset_with_no_quantity_recorded_is_not_called_short(self, w):
        asset = make_asset(w, "NQ", quantity=None)
        pid = w.post("/api/verification/programmes", {"entity_id": w.eid, "name": "P", "cycle_months": 12,
                                                      "cycle_start": CHECKED.isoformat()}).json()["id"]
        w.post(f"/api/verification/programmes/{pid}/items", {"asset_ids": [asset["id"]]})
        response = send(w, pid, [scan("NQ", observed_quantity="5")])
        assert response.status_code == 201, response.text
        assert view(w, pid)["items"][0]["record"]["register_quantity"] is None

    @pytest.mark.parametrize("bad", [{"rows": []}, {"rows": [scan("A", scan_reference="")]}, {"rows": [scan("A", extra="x")]}])
    def test_badly_shaped_batches_are_refused(self, w, bad):
        p = plan(w)
        assert w.post(f"/api/verification/programmes/{p.pid}/scan-results", bad).status_code == 422
