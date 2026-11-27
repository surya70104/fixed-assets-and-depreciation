"""Revaluation during a year, tested against 10% for each asset class (Stage 10, acceptance test 9; CARO 3(i)(d)).

* The change in each asset's carrying amount comes from the books engine on the chosen basis, so the two bases can differ.
* Per class: the NET change (increases less decreases) is compared with 10% of the class's aggregate net carrying value.
  Whether the base is the opening or the closing value is not settled (register Q11), so BOTH are shown and the test is met if
  either reaches 10%. Increases and decreases that cancel out are also shown, and flagged for a person if only their gross
  total reaches 10%. The comparison is exact: no rounded percentage decides it.
* Impairment is not revaluation: it is shown beside the test and never enters it.
* Ind AS 16 para 36: revaluing one item means revaluing its class. A PPE class revalued only in part raises a warning.
"""
from __future__ import annotations

import datetime as dt
from collections import defaultdict
from dataclasses import dataclass, field
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import findings
from app.engines.book_depreciation import fy_bounds, fy_year_of
from app.models import Asset, AssetClass, AssetEvent, Finding
from app.money import round_money
from app.services.assets import get_entity
from app.services.events import effective_events

ZERO = Decimal(0)
THRESHOLD_PCT = Decimal(10)
F_PARTIAL = "CLASS_NOT_FULLY_REVALUED"


def reaches_threshold(change: Decimal, base: Decimal) -> bool:
    """Is |change| 10% or more of base? Exact. With no base, any change cannot be measured, so it is not 'reached' by it."""
    return base > ZERO and abs(change) * 100 >= base * THRESHOLD_PCT


def percent(change: Decimal, base: Decimal) -> Decimal | None:
    return None if base <= ZERO else round_money(change * 100 / base)


@dataclass
class RevaluedAsset:
    asset_id: int
    asset_code: str
    occurred_on: dt.date
    change: Decimal
    new_amount: Decimal
    registered_valuer: bool | None
    valuer: str | None
    valuer_registration: str | None


@dataclass
class ClassRevaluation:
    asset_class_id: int
    class_code: str
    class_name: str
    category: str
    revalued: list[RevaluedAsset] = field(default_factory=list)
    opening_ncv: Decimal = ZERO
    closing_ncv: Decimal = ZERO
    increases: Decimal = ZERO
    decreases: Decimal = ZERO  # held as a positive number
    impairment: Decimal = ZERO

    @property
    def net_change(self) -> Decimal:
        return self.increases - self.decreases

    @property
    def meets_on_opening(self) -> bool:
        return reaches_threshold(self.net_change, self.opening_ncv)

    @property
    def meets_on_closing(self) -> bool:
        return reaches_threshold(self.net_change, self.closing_ncv)

    @property
    def meets_threshold(self) -> bool:
        return self.meets_on_opening or self.meets_on_closing

    @property
    def only_gross_meets(self) -> bool:
        gross = self.increases + self.decreases
        return not self.meets_threshold and (reaches_threshold(gross, self.opening_ncv) or reaches_threshold(gross, self.closing_ncv))


@dataclass
class RevaluationReport:
    fy_start_year: int
    fy_label: str
    basis: str
    classes: list[ClassRevaluation]  # every class with a revaluation or impairment in the year
    errors: list[str]  # assets left out of the totals because they cannot be computed


def report(db: Session, entity_id: int, fy_start_year: int, basis: str) -> RevaluationReport:
    from app.services.book_depreciation import entity_schedule

    month = get_entity(db, entity_id).financial_year_start_month
    start, end = fy_bounds(fy_start_year, month)
    rows, label = entity_schedule(db, entity_id, fy_start_year, basis=basis)
    classes = {c.id: c for c in db.scalars(select(AssetClass).where(AssetClass.entity_id == entity_id))}
    out: dict[int, ClassRevaluation] = {
        c.id: ClassRevaluation(c.id, c.code, c.name, c.asset_category) for c in classes.values()}
    active: set[int] = set()
    errors: list[str] = []
    for row in rows:
        asset = row.asset
        result = next((r for r in row.results if r.basis == basis), None)
        if row.error or result is None:
            if (asset.acquired_on and asset.acquired_on > end) or (asset.disposed_on and asset.disposed_on < start):
                continue  # not held in that year, so nothing is missing from its totals
            errors.append(f"{asset.code}: {row.error or f'no {basis} basis recorded'}")
            continue
        line, group = result.line, out[asset.asset_class_id]
        group.opening_ncv += line.opening_wdv
        group.closing_ncv += line.closing_wdv
        group.impairment += line.impairment
        if line.impairment:
            active.add(group.asset_class_id)
        if not line.value_changes:
            continue
        events = {e.id: e for e in effective_events(db, asset.id)}
        for event_id, kind, change in line.value_changes:
            if kind != "revalue":
                continue
            event = events[event_id]
            active.add(group.asset_class_id)
            if change >= ZERO:
                group.increases += change
            else:
                group.decreases += -change
            group.revalued.append(RevaluedAsset(
                asset.id, asset.code, event.occurred_on, change, event.amount, event.is_registered_valuer, event.valuer,
                event.valuer_registration))
    chosen = sorted((out[i] for i in active), key=lambda c: c.class_code)
    return RevaluationReport(fy_start_year, label, basis, chosen, errors)


# ------------------------------------------------------------------------------------------------ the whole class ----
def sync_class(db: Session, entity_id: int, asset_class_id: int, user_id: int | None = None) -> None:
    """Warn when a PPE class was revalued in a year only in part (one finding per class and year)."""
    cls = db.get(AssetClass, asset_class_id)
    month = get_entity(db, entity_id).financial_year_start_month
    assets = list(db.scalars(select(Asset).where(Asset.asset_class_id == asset_class_id).order_by(Asset.code)))
    revalued: dict[int, dict[int, dt.date]] = defaultdict(dict)  # fy -> {asset id: date}
    if cls.asset_category == "ppe":
        # only assets with a revaluation need their events read: reading every asset's made each new entry slower than the last
        candidates = set(db.scalars(select(AssetEvent.asset_id).join(Asset, Asset.id == AssetEvent.asset_id).where(
            Asset.asset_class_id == asset_class_id, AssetEvent.event_type == "revalue").distinct()))
        for asset in (a for a in assets if a.id in candidates):
            for e in effective_events(db, asset.id):
                if e.event_type == "revalue":
                    revalued[fy_year_of(e.occurred_on, month)][asset.id] = e.occurred_on

    expected: set[str] = set()
    for fy, done in revalued.items():
        latest = max(done.values())
        missing = [a.code for a in assets if a.id not in done and (a.acquired_on is None or a.acquired_on <= latest)
                   and (a.disposed_on is None or a.disposed_on > latest) and (a.split_on is None or a.split_on <= latest)]
        if not missing:
            continue
        table = f"asset_class:{fy}"
        expected.add(table)
        label = f"{fy}-{str(fy + 1)[-2:]}"
        findings.raise_finding(
            db, entity_id=entity_id, finding_type=F_PARTIAL, severity="warning", subject_table=table, subject_id=cls.id,
            user_id=user_id,
            message=(f"Class {cls.code} was revalued only in part in {label}: {', '.join(missing)} not revalued. Ind AS 16 "
                     "para 36 expects the whole class to be revalued (confirm if a rolling revaluation is in progress)."),
            details={"financial_year": label, "not_revalued": missing})
    open_ones = db.scalars(select(Finding).where(Finding.entity_id == entity_id, Finding.finding_type == F_PARTIAL,
                                                 Finding.status == "open", Finding.subject_id == asset_class_id))
    for f in list(open_ones):
        if f.subject_table not in expected:
            findings.resolve_finding(db, entity_id=entity_id, finding_type=F_PARTIAL, subject_table=f.subject_table,
                                     subject_id=asset_class_id)
