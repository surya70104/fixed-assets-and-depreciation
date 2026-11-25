"""The doorway to the Financial Spine's LOCKED Trial Balance (read-only).

What the sibling project D:\\FINANCIAL-STATEMENTS keeps (read-only inspection; nothing there was changed):
  * `clients` (unique name) -> `engagements` (client + financial year: period_start / period_end).
  * `engagement_signoffs.is_locked` - an engagement is LOCKED once its Partner has signed off; the database then refuses
    changes to its data. This is the only lock this adapter trusts.
  * `v_adjusted_tb` - the ADJUSTED trial balance, ledger by ledger: the imported closing balance plus approved audit
    adjustments. `adjusted_balance` is debit-positive / credit-negative. `ledger_balances` holds opening balance and the
    period's debits and credits.

Three providers, one method (`get_locked_trial_balance`), so the reconciliation never knows which is behind it:
  * FinancialStatementsProvider  - the real thing: a strictly READ-ONLY connection (the session itself is read-only, so even
                                   a bug could not write), used when OAK_FA_SPINE_URL is set.
  * FixtureTrialBalanceProvider  - JSON files in backend/fixtures/trial_balances, for standalone use and the localhost guide.
  * MockTrialBalanceProvider     - in memory, for tests.

LOCK GUARD: every provider refuses an unlocked Trial Balance (TrialBalanceNotLockedError) - reconciling to numbers that can
still change would be meaningless.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Protocol

from sqlalchemy import Engine, create_engine, text

from app.money import parse_amount

SOURCE_FINANCIAL_STATEMENTS = "financial_statements"
SOURCE_FIXTURE = "fixture"


class TrialBalanceError(Exception):
    """Base class for trial balance problems."""


class TrialBalanceNotFoundError(TrialBalanceError):
    """No trial balance exists for that entity and period."""


class TrialBalanceNotLockedError(TrialBalanceError):
    """The trial balance exists but has not been locked. Reconciling to an unlocked TB is refused."""


@dataclass(frozen=True)
class TrialBalanceLine:
    account_code: str
    account_name: str
    group_name: str
    closing_balance: Decimal  # debit positive, credit negative
    # Optional movement for the year (None when the source cannot supply it). opening + debit - credit = closing.
    opening_balance: Decimal | None = None
    period_debit: Decimal | None = None
    period_credit: Decimal | None = None


@dataclass(frozen=True)
class LockedTrialBalance:
    snapshot_ref: str  # identifies exactly which locked TB this is, so a reconciliation can be re-run later
    entity_ref: str
    period_start: dt.date
    period_end: dt.date
    locked_at: dt.datetime | None
    lines: tuple[TrialBalanceLine, ...]
    source: str = SOURCE_FIXTURE

    @property
    def total(self) -> Decimal:
        return sum((line.closing_balance for line in self.lines), Decimal("0"))

    @property
    def is_balanced(self) -> bool:
        return self.total == 0

    @property
    def content_hash(self) -> str:
        """A fingerprint of the numbers. If anyone changes the TB, the fingerprint changes."""
        rows = sorted(
            (l.account_code, l.account_name, l.group_name, str(l.closing_balance), str(l.opening_balance),
             str(l.period_debit), str(l.period_credit))
            for l in self.lines
        )
        payload = "|".join(["\x1f".join(r) for r in rows] + [self.entity_ref, str(self.period_end)])
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()


class TrialBalanceProvider(Protocol):
    def get_locked_trial_balance(self, entity_ref: str, period_end: dt.date) -> LockedTrialBalance:
        """Return the locked TB, or raise TrialBalanceNotFoundError / TrialBalanceNotLockedError."""
        ...


def line(code: str, name: str, group: str, balance: str | int | Decimal, *, opening=None, debit=None, credit=None) -> TrialBalanceLine:
    return TrialBalanceLine(
        code, name, group, parse_amount(balance),
        None if opening is None else parse_amount(opening),
        None if debit is None else parse_amount(debit),
        None if credit is None else parse_amount(credit),
    )


# ------------------------------------------------------------------------------------------------ in-memory --------
class MockTrialBalanceProvider:
    """In-memory stand-in used by tests."""

    def __init__(self) -> None:
        self._store: dict[tuple[str, dt.date], tuple[LockedTrialBalance, bool]] = {}

    def add(self, trial_balance: LockedTrialBalance, *, locked: bool = True) -> None:
        self._store[(trial_balance.entity_ref, trial_balance.period_end)] = (trial_balance, locked)

    def get_locked_trial_balance(self, entity_ref: str, period_end: dt.date) -> LockedTrialBalance:
        try:
            trial_balance, locked = self._store[(entity_ref, period_end)]
        except KeyError:
            raise TrialBalanceNotFoundError(f"No trial balance for {entity_ref} at {period_end}") from None
        if not locked:
            raise TrialBalanceNotLockedError(f"Trial balance for {entity_ref} at {period_end} is not locked")
        return trial_balance


# ------------------------------------------------------------------------------------------------ JSON fixtures ----
def _parse_dt(value: str | None) -> dt.datetime | None:
    return dt.datetime.fromisoformat(value) if value else None


def trial_balance_from_json(data: dict) -> tuple[LockedTrialBalance, bool]:
    """Read one fixture document. Returns (trial balance, locked?)."""
    lines = tuple(
        line(l["account_code"], l["account_name"], l.get("group_name", ""), l["closing_balance"],
             opening=l.get("opening_balance"), debit=l.get("period_debit"), credit=l.get("period_credit"))
        for l in data["lines"]
    )
    period_end = dt.date.fromisoformat(data["period_end"])
    return LockedTrialBalance(
        snapshot_ref=data.get("snapshot_ref") or f"fixture:{data['entity_ref']}:{period_end.isoformat()}",
        entity_ref=data["entity_ref"], period_start=dt.date.fromisoformat(data["period_start"]), period_end=period_end,
        locked_at=_parse_dt(data.get("locked_at")), lines=lines, source=SOURCE_FIXTURE,
    ), bool(data.get("locked", False))


class FixtureTrialBalanceProvider:
    """Reads every *.json file in a folder (read-only). Each file is one trial balance; "locked": false makes it unlocked.

    The folder is read on every request, so you can edit a file and call the API again without restarting anything.
    """

    def __init__(self, directory: Path) -> None:
        self.directory = Path(directory)

    def _load(self) -> MockTrialBalanceProvider:
        provider = MockTrialBalanceProvider()
        for path in sorted(self.directory.glob("*.json")):
            try:
                trial_balance, locked = trial_balance_from_json(json.loads(path.read_text(encoding="utf-8")))
            except (KeyError, ValueError) as exc:
                raise TrialBalanceError(f"Fixture file {path.name} is not a valid trial balance: {exc}") from None
            provider.add(trial_balance, locked=locked)
        return provider

    def get_locked_trial_balance(self, entity_ref: str, period_end: dt.date) -> LockedTrialBalance:
        return self._load().get_locked_trial_balance(entity_ref, period_end)


# ------------------------------------------------------------------------------------------------ the real Spine ---
ENGAGEMENT_SQL = text("""
    SELECT e.id AS engagement_id, e.fy_label, e.period_start, e.period_end,
           s.id AS signoff_id, s.is_locked, s.signed_off_at
      FROM engagements e
      JOIN clients c ON c.id = e.client_id
      LEFT JOIN engagement_signoffs s ON s.engagement_id = e.id
     WHERE c.name = :ref AND e.period_end = :period_end
     ORDER BY (e.engagement_type = 'STATUTORY_AUDIT') DESC, e.id
     LIMIT 1
""")

LINES_SQL = text("""
    SELECT l.ledger_key AS account_code, a.ledger_name AS account_name, coalesce(a.tally_group, '') AS group_name,
           a.adjusted_balance AS closing_balance, a.adjustment_net,
           lb.opening_balance, lb.period_debit, lb.period_credit
      FROM v_adjusted_tb a
      JOIN ledgers l ON l.id = a.ledger_id
      LEFT JOIN ledger_balances lb ON lb.ledger_id = l.id
     WHERE a.engagement_id = :engagement_id
     ORDER BY l.id
""")


class FinancialStatementsProvider:
    """Reads the locked, ADJUSTED trial balance from the Financial Spine database. Read-only by construction.

    `entity_ref` is the client's name in the Spine (clients.name is unique there). The period is matched on the engagement's
    period_end, e.g. 2027-03-31.
    """

    def __init__(self, url: str | None = None, *, engine: Engine | None = None) -> None:
        if engine is None:
            if not url:
                raise TrialBalanceError("OAK_FA_SPINE_URL is not set")
            # default_transaction_read_only makes the whole session read-only: any INSERT/UPDATE/DELETE is refused by PostgreSQL.
            engine = create_engine(url, pool_pre_ping=True, connect_args={"options": "-c default_transaction_read_only=on"})
        self.engine = engine

    def get_locked_trial_balance(self, entity_ref: str, period_end: dt.date) -> LockedTrialBalance:
        with self.engine.connect() as conn:
            engagement = conn.execute(ENGAGEMENT_SQL, {"ref": entity_ref, "period_end": period_end}).mappings().first()
            if engagement is None:
                raise TrialBalanceNotFoundError(f"The Financial Spine has no engagement for {entity_ref!r} ending {period_end}")
            if not engagement["is_locked"]:
                raise TrialBalanceNotLockedError(
                    f"The Trial Balance of {entity_ref!r} ending {period_end} ({engagement['fy_label']}) is not locked: "
                    "the Partner has not signed off in the Financial Spine")
            rows = conn.execute(LINES_SQL, {"engagement_id": engagement["engagement_id"]}).mappings().all()
        lines: list[TrialBalanceLine] = []
        for r in rows:
            adjustment = Decimal(r["adjustment_net"] or 0)
            movement = r["opening_balance"] is not None
            lines.append(TrialBalanceLine(
                account_code=str(r["account_code"]), account_name=r["account_name"], group_name=r["group_name"],
                closing_balance=Decimal(r["closing_balance"]),
                opening_balance=Decimal(r["opening_balance"]) if movement else None,
                # approved adjustments are folded into the movement so that opening + debit - credit = adjusted closing
                period_debit=(Decimal(r["period_debit"]) + max(adjustment, Decimal(0))) if movement else None,
                period_credit=(Decimal(r["period_credit"]) + max(-adjustment, Decimal(0))) if movement else None,
            ))
        return LockedTrialBalance(
            snapshot_ref=f"financial-statements:engagement-{engagement['engagement_id']}:signed-{engagement['signed_off_at']:%Y%m%dT%H%M%S}",
            entity_ref=entity_ref, period_start=engagement["period_start"], period_end=engagement["period_end"],
            locked_at=engagement["signed_off_at"], lines=tuple(lines), source=SOURCE_FINANCIAL_STATEMENTS,
        )


# ------------------------------------------------------------------------------------------------ test helper ------
def sample_trial_balance(entity_ref: str = "DEMO", period_end: dt.date = dt.date(2027, 3, 31)) -> LockedTrialBalance:
    """A small balanced trial balance with fixed-asset ledgers, for tests and demos. Numbers are invented."""
    return LockedTrialBalance(
        snapshot_ref=f"mock:{entity_ref}:{period_end.isoformat()}",
        entity_ref=entity_ref,
        period_start=dt.date(period_end.year - 1, 4, 1),
        period_end=period_end,
        locked_at=dt.datetime(period_end.year, 4, 15, 10, 0, tzinfo=dt.timezone.utc),
        lines=(
            line("1001", "Plant and Machinery - Cost", "Property, Plant and Equipment", "5600000.00"),
            line("1002", "Plant and Machinery - Accumulated Depreciation", "Property, Plant and Equipment", "-1450000.00"),
            line("1003", "Computers - Cost", "Property, Plant and Equipment", "900000.00"),
            line("1004", "Computers - Accumulated Depreciation", "Property, Plant and Equipment", "-600000.00"),
            line("1010", "Capital Work in Progress", "Capital work-in-progress", "1200000.00"),
            line("2001", "Bank", "Cash and bank balances", "3000000.00"),
            line("3001", "Share Capital", "Equity", "-8650000.00"),
        ),
    )


def all_lines(trial_balances: Iterable[LockedTrialBalance]) -> list[TrialBalanceLine]:
    return [l for tb in trial_balances for l in tb.lines]
