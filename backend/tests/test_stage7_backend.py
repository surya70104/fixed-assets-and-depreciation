"""Stage 7 backend support: /api/me, rule lists for the dropdowns, and the one-command demo seed."""
from __future__ import annotations

import dataclasses
from decimal import Decimal as D

from sqlalchemy import func, select

from app.adapters.trial_balance import FixtureTrialBalanceProvider
from app.config import get_settings
from app.demo_seed import DEMO_CODE, seed_demo
from app.models import Asset, AssetClass, Block, Finding, LedgerMapping, ReconRun
from app.rules.seed import seed_rules
from app.services.reconciliation import get_run, run_lines
from tests.conftest import make_user


# ================================================================================================= /api/me ==========
class TestMe:
    def test_it_says_who_you_are(self, client, db):
        user = make_user(db, "reviewer")
        body = client.get("/api/me", headers={"X-User-Id": str(user.id)}).json()
        assert body["id"] == user.id and body["role"] == "reviewer" and body["name"] == "Test User"

    def test_login_is_required(self, client):
        assert client.get("/api/me").status_code == 401
        assert client.get("/api/me", headers={"X-User-Id": "999999"}).status_code == 401


# ================================================================================================= rule lists =======
class TestRuleLists:
    def _headers(self, db):
        return {"X-User-Id": str(make_user(db, "read_only").id)}

    def test_block_rates_for_each_tax_year_come_from_that_years_edition(self, client, db):
        seed_rules(db)
        db.commit()
        h = self._headers(db)
        new = client.get("/api/rule-sets/it_block_rates/rules", params={"on": "2026-04-01"}, headers=h).json()
        old = client.get("/api/rule-sets/it_block_rates/rules", params={"on": "2025-04-01"}, headers=h).json()
        assert len(new) == len(old) == 11
        assert {r["version_label"] for r in new} == {"Income-tax Rules, 2026"} and {r["version_label"] for r in old} == {"Income-tax Rules, 1962"}
        pm = next(r for r in new if r["class_code"] == "PM_GENERAL")
        assert pm["rate_pct"] == "15.0000" and "Rule 25" in pm["citation"]
        assert [r["class_code"] for r in new] == sorted(r["class_code"] for r in new)

    def test_schedule_ii_lives_can_be_listed(self, client, db):
        seed_rules(db)
        db.commit()
        rows = client.get("/api/rule-sets/schedule_ii/rules", params={"on": "2026-04-01"}, headers=self._headers(db)).json()
        assert next(r for r in rows if r["class_code"] == "PM_GENERAL")["life_years"] == "15.00"

    def test_a_date_with_no_edition_is_a_404_and_login_is_required(self, client, db):
        seed_rules(db)
        db.commit()
        assert client.get("/api/rule-sets/it_block_rates/rules", params={"on": "2020-01-01"}, headers=self._headers(db)).status_code == 404
        assert client.get("/api/rule-sets/it_block_rates/rules", params={"on": "2026-04-01"}).status_code == 401


# ================================================================================================= demo seed ========
def seeded(db):
    provider = FixtureTrialBalanceProvider(get_settings().fixture_dir)
    report = seed_demo(db, provider=provider)
    db.flush()
    return report


class TestDemoSeed:
    def test_it_builds_a_realistic_company(self, db):
        report = seeded(db)
        assert report.created and report.counts == {"asset_classes": 5, "assets": 13, "blocks": 5, "ledger_mappings": 13}
        assets = list(db.scalars(select(Asset).where(Asset.entity_id == report.entity_id)))
        assert {a.asset_category for a in assets} == {"ppe", "intangible", "rou"}
        assert {a.location for a in assets} == {"Plant 1", "Plant 2", "Head office"}
        assert "Reconciliation run" in report.message

    def test_assets_carry_both_books_bases_and_never_a_tax_value(self, db):
        report = seeded(db)
        from app.models import AssetBasis
        per_asset = db.execute(select(AssetBasis.asset_id, func.count()).where(AssetBasis.entity_id == report.entity_id)
                               .group_by(AssetBasis.asset_id)).all()
        assert len(per_asset) == 13 and all(n == 2 for _, n in per_asset)

    def test_the_blocks_cover_two_tax_years_on_two_different_laws(self, db):
        report = seeded(db)
        blocks = list(db.scalars(select(Block).where(Block.entity_id == report.entity_id).order_by(Block.tax_year_start, Block.block_class_code)))
        assert [(b.tax_year_start, b.block_class_code) for b in blocks] == [
            (2025, "PM_GENERAL"), (2026, "FURNITURE"), (2026, "INTANGIBLES"), (2026, "PM_GENERAL"), (2026, "PM_POLLUTION_RENEWABLE")]
        assert all(b.closing_wdv is not None for b in blocks)  # all computed
        y25, y26 = blocks[0], next(b for b in blocks if b.block_class_code == "PM_GENERAL" and b.tax_year_start == 2026)
        assert y26.opening_wdv == y25.closing_wdv  # the year chain
        assert y26.additions_full == D("1008000.00") and y26.additions_half == D("300000.00") and y26.deductions == D("300000.00")
        pollution = next(b for b in blocks if b.block_class_code == "PM_POLLUTION_RENEWABLE")
        assert pollution.additional_dep == D("100000.00") and pollution.additional_dep_deferred == D("100000.00")

    def test_the_reconciliation_has_the_planned_differences_and_only_those(self, db):
        report = seeded(db)
        run = db.scalars(select(ReconRun).where(ReconRun.entity_id == report.entity_id)).one()
        assert run.status == "differences" and run.tb_snapshot_ref == "fixture:DEMO-FA:FY2026-27:signed-off"
        types = {f.finding_type for f in db.scalars(select(Finding).where(Finding.entity_id == report.entity_id, Finding.status == "open"))}
        assert types == {
            "REGISTER_LEDGER_DIFFERENCE", "ADDITIONS_DIFFERENCE", "DEPRECIATION_DIFFERENCE", "ADDITION_BELOW_CAPITALISATION_THRESHOLD",
            "DISPOSAL_ZERO_CONSIDERATION", "CWIP_NOT_TRANSFERRED", "FULLY_DEPRECIATED_IN_USE", "TB_ACCOUNT_NOT_MAPPED",
            "NON_STANDARD_LIFE_NO_JUSTIFICATION"}
        lines = {(l.asset_class_id, l.line_item): l for l in run_lines(db, run.id)}
        pm = db.scalars(select(AssetClass).where(AssetClass.entity_id == report.entity_id, AssetClass.code == "PM")).one()
        assert lines[(pm.id, "gross_block")].difference == D("300000.00")
        fur = db.scalars(select(AssetClass).where(AssetClass.entity_id == report.entity_id, AssetClass.code == "FUR")).one()
        assert lines[(fur.id, "gross_block")].status == "matched" and lines[(fur.id, "accumulated_depreciation")].status == "matched"
        assert get_run(db, run.id).tb_source == "fixture"

    def test_a_useful_life_without_a_justification_is_already_a_finding(self, db):
        report = seeded(db)
        f = db.scalars(select(Finding).where(Finding.entity_id == report.entity_id, Finding.finding_type == "NON_STANDARD_LIFE_NO_JUSTIFICATION")).one()
        assert "8" in f.message and "10" in f.message

    def test_it_is_safe_to_run_twice(self, db):
        first = seeded(db)
        again = seed_demo(db, provider=FixtureTrialBalanceProvider(get_settings().fixture_dir))
        assert not again.created and "already has assets" in again.message and again.entity_id == first.entity_id
        assert db.scalar(select(func.count()).select_from(Asset).where(Asset.entity_id == first.entity_id)) == 13

    def test_a_second_demo_company_can_reuse_the_same_trial_balance(self, db):
        seeded(db)
        second = seed_demo(db, code="DEMO-2", provider=FixtureTrialBalanceProvider(get_settings().fixture_dir))
        assert second.created and "Reconciliation run" in second.message
        assert db.scalar(select(func.count()).select_from(LedgerMapping)) == 26

    def test_without_a_trial_balance_the_rest_still_works(self, db, tmp_path):
        report = seed_demo(db, code="DEMO-3", provider=FixtureTrialBalanceProvider(tmp_path))
        assert report.created and "Reconciliation skipped" in report.message
