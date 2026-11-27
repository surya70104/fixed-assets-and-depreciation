"""Stage 6: the Financial Spine adapters - lock guard, fixtures, and the real PostgreSQL reader (read-only)."""
from __future__ import annotations

import datetime as dt
import json
from decimal import Decimal as D

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError

from app.adapters.trial_balance import (
    FinancialStatementsProvider, FixtureTrialBalanceProvider, MockTrialBalanceProvider, TrialBalanceError,
    TrialBalanceNotFoundError, TrialBalanceNotLockedError, line, trial_balance_from_json,
)
from tests.sample_tb import sample_trial_balance

PERIOD = dt.date(2027, 3, 31)


# ================================================================================================= JSON fixtures ====
def fixture_doc(**over):
    doc = {
        "entity_ref": "DEMO", "period_start": "2026-04-01", "period_end": "2027-03-31", "locked": True,
        "locked_at": "2027-04-20T10:00:00+05:30",
        "lines": [
            {"account_code": "1001", "account_name": "Plant - Cost", "group_name": "PPE", "closing_balance": "1500000.00",
             "opening_balance": "900000.00", "period_debit": "1000000.00", "period_credit": "400000.00"},
            {"account_code": "1002", "account_name": "Plant - Accumulated Depreciation", "group_name": "PPE", "closing_balance": "-329899.54"},
        ],
    }
    doc.update(over)
    return doc


class TestFixtureFiles:
    def test_a_locked_file_is_read_with_amounts_as_decimals(self):
        tb, locked = trial_balance_from_json(fixture_doc())
        assert locked is True and tb.entity_ref == "DEMO" and tb.period_end == PERIOD and tb.source == "fixture"
        first = tb.lines[0]
        assert first.closing_balance == D("1500000.00") and first.opening_balance == D("900000.00")
        assert (first.period_debit, first.period_credit) == (D("1000000.00"), D("400000.00"))
        assert tb.lines[1].period_debit is None  # movement is optional
        assert tb.locked_at is not None and tb.snapshot_ref == "fixture:DEMO:2027-03-31"

    def test_the_provider_reads_a_folder_and_applies_the_lock_guard(self, tmp_path):
        (tmp_path / "locked.json").write_text(json.dumps(fixture_doc()), encoding="utf-8")
        (tmp_path / "open.json").write_text(json.dumps(fixture_doc(period_end="2028-03-31", period_start="2027-04-01", locked=False)), encoding="utf-8")
        provider = FixtureTrialBalanceProvider(tmp_path)
        assert provider.get_locked_trial_balance("DEMO", PERIOD).entity_ref == "DEMO"
        with pytest.raises(TrialBalanceNotLockedError):
            provider.get_locked_trial_balance("DEMO", dt.date(2028, 3, 31))
        with pytest.raises(TrialBalanceNotFoundError):
            provider.get_locked_trial_balance("NOBODY", PERIOD)

    def test_a_file_without_a_locked_flag_is_treated_as_unlocked(self, tmp_path):
        doc = fixture_doc()
        del doc["locked"]
        (tmp_path / "x.json").write_text(json.dumps(doc), encoding="utf-8")
        with pytest.raises(TrialBalanceNotLockedError):
            FixtureTrialBalanceProvider(tmp_path).get_locked_trial_balance("DEMO", PERIOD)

    def test_the_folder_is_read_on_every_call_so_edits_show_up_without_a_restart(self, tmp_path):
        path = tmp_path / "x.json"
        path.write_text(json.dumps(fixture_doc(locked=False)), encoding="utf-8")
        provider = FixtureTrialBalanceProvider(tmp_path)
        with pytest.raises(TrialBalanceNotLockedError):
            provider.get_locked_trial_balance("DEMO", PERIOD)
        path.write_text(json.dumps(fixture_doc(locked=True)), encoding="utf-8")
        assert provider.get_locked_trial_balance("DEMO", PERIOD).lines

    def test_a_broken_file_gives_a_clear_error(self, tmp_path):
        (tmp_path / "bad.json").write_text(json.dumps({"entity_ref": "DEMO"}), encoding="utf-8")
        with pytest.raises(TrialBalanceError, match="bad.json"):
            FixtureTrialBalanceProvider(tmp_path).get_locked_trial_balance("DEMO", PERIOD)

    def test_the_fingerprint_covers_the_movement_too(self):
        a, _ = trial_balance_from_json(fixture_doc())
        doc = fixture_doc()
        doc["lines"][0]["period_debit"] = "1000000.01"
        b, _ = trial_balance_from_json(doc)
        assert a.content_hash != b.content_hash

    def test_the_mock_still_refuses_unlocked_and_missing(self):
        provider = MockTrialBalanceProvider()
        provider.add(sample_trial_balance("A"), locked=False)
        with pytest.raises(TrialBalanceNotLockedError):
            provider.get_locked_trial_balance("A", PERIOD)
        with pytest.raises(TrialBalanceNotFoundError):
            provider.get_locked_trial_balance("B", PERIOD)

    def test_the_shipped_demo_fixtures_are_valid(self):
        from app.config import get_settings
        provider = FixtureTrialBalanceProvider(get_settings().fixture_dir)
        tb = provider.get_locked_trial_balance("DEMO", PERIOD)  # the file the localhost guide uses
        assert tb.lines and all(isinstance(l.closing_balance, D) for l in tb.lines)
        with pytest.raises(TrialBalanceNotLockedError):  # the unlocked sample used to demonstrate the lock guard
            provider.get_locked_trial_balance("DEMO", dt.date(2028, 3, 31))


# ================================================================================================= the real Spine ===
SPINE_DDL = """
CREATE TABLE clients (id BIGSERIAL PRIMARY KEY, name TEXT NOT NULL UNIQUE);
CREATE TABLE engagements (id BIGSERIAL PRIMARY KEY, client_id BIGINT NOT NULL REFERENCES clients(id), fy_label TEXT NOT NULL,
    period_start DATE NOT NULL, period_end DATE NOT NULL, engagement_type TEXT NOT NULL DEFAULT 'STATUTORY_AUDIT');
CREATE TABLE engagement_signoffs (id BIGSERIAL PRIMARY KEY, engagement_id BIGINT NOT NULL UNIQUE REFERENCES engagements(id),
    is_locked BOOLEAN NOT NULL DEFAULT TRUE, signed_off_at TIMESTAMPTZ NOT NULL DEFAULT now());
CREATE TABLE tally_groups (id BIGSERIAL PRIMARY KEY, engagement_id BIGINT NOT NULL, name TEXT NOT NULL, nature TEXT NOT NULL);
CREATE TABLE ledgers (id BIGSERIAL PRIMARY KEY, engagement_id BIGINT NOT NULL, ledger_key TEXT NOT NULL, name TEXT NOT NULL,
    group_id BIGINT, is_active BOOLEAN NOT NULL DEFAULT TRUE);
CREATE TABLE ledger_balances (ledger_id BIGINT PRIMARY KEY, engagement_id BIGINT NOT NULL, opening_balance NUMERIC(18,2) NOT NULL DEFAULT 0,
    period_debit NUMERIC(18,2) NOT NULL DEFAULT 0, period_credit NUMERIC(18,2) NOT NULL DEFAULT 0, closing_balance NUMERIC(18,2) NOT NULL);
CREATE TABLE approved_adjustments (ledger_id BIGINT NOT NULL, net NUMERIC(18,2) NOT NULL);
-- the same columns as the real view (migration 006 of the Financial Statements project), with approved adjustments from a small table
CREATE VIEW v_adjusted_tb AS
SELECT l.engagement_id, l.id AS ledger_id, l.name AS ledger_name, g.name AS tally_group, g.nature AS tally_nature,
       coalesce(lb.closing_balance, 0) AS tb_balance, coalesce(adj.net, 0)::numeric(18,2) AS adjustment_net,
       coalesce(lb.closing_balance, 0) + coalesce(adj.net, 0) AS adjusted_balance
FROM ledgers l LEFT JOIN tally_groups g ON g.id = l.group_id LEFT JOIN ledger_balances lb ON lb.ledger_id = l.id
LEFT JOIN (SELECT ledger_id, sum(net) AS net FROM approved_adjustments GROUP BY ledger_id) adj ON adj.ledger_id = l.id
WHERE l.is_active;
"""


@pytest.fixture
def spine(temp_database):
    """A throw-away database shaped like the Financial Spine, with one LOCKED engagement for 'Acme Pvt Ltd'."""
    admin = create_engine(temp_database)
    with admin.begin() as conn:
        for statement in [s for s in SPINE_DDL.split(";\n") if s.strip()]:
            conn.execute(text(statement))
        conn.execute(text("INSERT INTO clients (name) VALUES ('Acme Pvt Ltd'), ('Open Co')"))
        conn.execute(text("INSERT INTO engagements (client_id, fy_label, period_start, period_end) VALUES "
                          "(1, '2026-27', '2026-04-01', '2027-03-31'), (2, '2026-27', '2026-04-01', '2027-03-31')"))
        conn.execute(text("INSERT INTO engagement_signoffs (engagement_id, is_locked, signed_off_at) VALUES (1, TRUE, '2027-04-20 10:00:00+05:30')"))
        conn.execute(text("INSERT INTO engagement_signoffs (engagement_id, is_locked, signed_off_at) VALUES (2, FALSE, '2027-04-20 10:00:00+05:30')"))
        conn.execute(text("INSERT INTO tally_groups (engagement_id, name, nature) VALUES (1, 'Fixed Assets', 'ASSET'), (2, 'Fixed Assets', 'ASSET')"))
        conn.execute(text("INSERT INTO ledgers (engagement_id, ledger_key, name, group_id) VALUES "
                          "(1, 'plant-cost', 'Plant and Machinery', 1), (1, 'plant-acc', 'Plant Accumulated Depreciation', 1), (2, 'x', 'Other', 2)"))
        conn.execute(text("INSERT INTO ledger_balances (ledger_id, engagement_id, opening_balance, period_debit, period_credit, closing_balance) VALUES "
                          "(1, 1, 900000, 1000000, 400000, 1500000), (2, 1, -250000, 0, 79899.54, -329899.54), (3, 2, 0, 0, 0, 5)"))
    admin.dispose()
    provider = FinancialStatementsProvider(temp_database)
    yield provider, temp_database
    provider.engine.dispose()


class TestRealSpineReader:
    def test_a_locked_engagement_returns_its_ledgers_by_code(self, spine):
        provider, _ = spine
        tb = provider.get_locked_trial_balance("Acme Pvt Ltd", PERIOD)
        assert tb.source == "financial_statements" and tb.entity_ref == "Acme Pvt Ltd" and tb.period_end == PERIOD
        by_code = {l.account_code: l for l in tb.lines}
        assert set(by_code) == {"plant-cost", "plant-acc"}
        assert by_code["plant-cost"].account_name == "Plant and Machinery" and by_code["plant-cost"].group_name == "Fixed Assets"
        assert by_code["plant-cost"].closing_balance == D("1500000.00") and by_code["plant-acc"].closing_balance == D("-329899.54")
        assert tb.snapshot_ref.startswith("financial-statements:engagement-1:signed-") and tb.locked_at is not None

    def test_it_carries_the_years_movement_so_opening_plus_debits_minus_credits_is_the_closing(self, spine):
        provider, _ = spine
        for l in provider.get_locked_trial_balance("Acme Pvt Ltd", PERIOD).lines:
            assert l.opening_balance + l.period_debit - l.period_credit == l.closing_balance, l.account_code

    def test_approved_adjustments_are_part_of_the_balance_and_of_the_movement(self, spine):
        provider, url = spine
        eng = create_engine(url)
        with eng.begin() as conn:
            conn.execute(text("INSERT INTO approved_adjustments (ledger_id, net) VALUES (1, 25000), (2, -4000)"))
        eng.dispose()
        by_code = {l.account_code: l for l in provider.get_locked_trial_balance("Acme Pvt Ltd", PERIOD).lines}
        assert by_code["plant-cost"].closing_balance == D("1525000.00") and by_code["plant-cost"].period_debit == D("1025000.00")
        assert by_code["plant-acc"].closing_balance == D("-333899.54") and by_code["plant-acc"].period_credit == D("83899.54")
        for l in by_code.values():
            assert l.opening_balance + l.period_debit - l.period_credit == l.closing_balance

    def test_an_unlocked_engagement_is_refused(self, spine):
        provider, _ = spine
        with pytest.raises(TrialBalanceNotLockedError, match="not locked"):
            provider.get_locked_trial_balance("Open Co", PERIOD)

    def test_an_engagement_that_was_never_signed_off_is_refused(self, spine):
        provider, url = spine
        eng = create_engine(url)
        with eng.begin() as conn:
            conn.execute(text("DELETE FROM engagement_signoffs WHERE engagement_id = 1"))
        eng.dispose()
        with pytest.raises(TrialBalanceNotLockedError):
            provider.get_locked_trial_balance("Acme Pvt Ltd", PERIOD)

    def test_a_reopened_engagement_is_refused_again(self, spine):
        provider, url = spine
        eng = create_engine(url)
        with eng.begin() as conn:
            conn.execute(text("UPDATE engagement_signoffs SET is_locked = FALSE WHERE engagement_id = 1"))
        eng.dispose()
        with pytest.raises(TrialBalanceNotLockedError):
            provider.get_locked_trial_balance("Acme Pvt Ltd", PERIOD)

    def test_an_unknown_client_or_period_is_not_found(self, spine):
        provider, _ = spine
        with pytest.raises(TrialBalanceNotFoundError):
            provider.get_locked_trial_balance("Nobody Ltd", PERIOD)
        with pytest.raises(TrialBalanceNotFoundError):
            provider.get_locked_trial_balance("Acme Pvt Ltd", dt.date(2028, 3, 31))

    def test_the_statutory_audit_engagement_is_preferred(self, spine):
        provider, url = spine
        eng = create_engine(url)
        with eng.begin() as conn:
            conn.execute(text("INSERT INTO engagements (client_id, fy_label, period_start, period_end, engagement_type) VALUES "
                              "(1, '2026-27', '2026-04-01', '2027-03-31', 'LIMITED_REVIEW')"))
        eng.dispose()
        assert provider.get_locked_trial_balance("Acme Pvt Ltd", PERIOD).snapshot_ref.startswith("financial-statements:engagement-1:")

    def test_inactive_ledgers_are_left_out(self, spine):
        provider, url = spine
        eng = create_engine(url)
        with eng.begin() as conn:
            conn.execute(text("UPDATE ledgers SET is_active = FALSE WHERE ledger_key = 'plant-acc'"))
        eng.dispose()
        assert {l.account_code for l in provider.get_locked_trial_balance("Acme Pvt Ltd", PERIOD).lines} == {"plant-cost"}

    def test_the_connection_is_strictly_read_only(self, spine):
        """Even a bug in this product could not change the Financial Spine: PostgreSQL itself refuses every write."""
        provider, _ = spine
        for statement in ("INSERT INTO clients (name) VALUES ('Sneaky')", "UPDATE ledger_balances SET closing_balance = 0",
                          "DELETE FROM ledgers", "DROP TABLE clients"):
            with provider.engine.connect() as conn:
                with pytest.raises(DBAPIError, match="read-only"):
                    conn.execute(text(statement))
        with provider.engine.connect() as conn:  # nothing was changed
            assert conn.execute(text("SELECT count(*) FROM clients")).scalar() == 2

    def test_the_fingerprint_changes_when_the_locked_numbers_change(self, spine):
        provider, url = spine
        before = provider.get_locked_trial_balance("Acme Pvt Ltd", PERIOD).content_hash
        eng = create_engine(url)
        with eng.begin() as conn:
            conn.execute(text("UPDATE ledger_balances SET closing_balance = closing_balance + 1 WHERE ledger_id = 1"))
        eng.dispose()
        assert provider.get_locked_trial_balance("Acme Pvt Ltd", PERIOD).content_hash != before

    def test_it_needs_a_url(self):
        with pytest.raises(TrialBalanceError, match="OAK_FA_SPINE_URL"):
            FinancialStatementsProvider(None)
