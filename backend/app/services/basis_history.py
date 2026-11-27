"""How a books basis changed over time, so that a later change never rewrites an earlier year by accident.

* The asset_basis row holds the values in force NOW. The revision rows hold how they got there.
* Replaying the revisions in the order they were made gives the ORIGINAL values and the later changes in estimate:
  - 'estimate' adds a new set of values from its effective date (Ind AS 16 paras 51 and 61 with Ind AS 8: prospective);
  - 'correction' replaces whatever set was latest at the time: it was a mistake, so the years it covered are recalculated;
  - 'split' records that part of the asset left on that day, taking its share of the residual. The values shown change from
    then; the calculation does it through the split itself, so a 'split' is not a change in estimate.
* With no revisions, the original values are simply the current ones.
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, replace
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import AssetBasis, AssetBasisRevision


@dataclass(frozen=True)
class Values:
    method: str
    useful_life_years: Decimal | None
    residual: Decimal
    start_on: dt.date | None


@dataclass(frozen=True)
class Timeline:
    original: Values
    changes: tuple[tuple[dt.date, Values], ...] = ()  # every dated change, oldest effective date first
    estimates: tuple[tuple[dt.date, Values], ...] = ()  # only the changes in estimate: what the calculation applies

    def in_force(self, on: dt.date) -> Values:
        current = self.original
        for effective_from, values in self.changes:
            if effective_from <= on:
                current = values
        return current

    @property
    def last_effective_from(self) -> dt.date | None:
        return self.changes[-1][0] if self.changes else None


def revisions_of(db: Session, asset_basis_id: int) -> list[AssetBasisRevision]:
    return list(db.scalars(select(AssetBasisRevision).where(AssetBasisRevision.asset_basis_id == asset_basis_id)
                           .order_by(AssetBasisRevision.id)))


def revisions_of_asset(db: Session, asset_id: int) -> list[AssetBasisRevision]:
    return list(db.scalars(select(AssetBasisRevision).where(AssetBasisRevision.asset_id == asset_id).order_by(AssetBasisRevision.id)))


def timeline(db: Session, basis: AssetBasis) -> Timeline:
    rows = revisions_of(db, basis.id)
    if not rows:
        return Timeline(Values(basis.method, basis.useful_life_years, basis.residual, basis.start_on))
    first = rows[0]
    original = Values(first.previous_method, first.previous_useful_life_years, first.previous_residual, first.previous_start_on)
    changes: list[tuple[dt.date, Values]] = []
    estimates: list[tuple[dt.date, Values]] = []
    for row in rows:
        values = Values(row.method, row.useful_life_years, row.residual, row.start_on)
        if row.kind in ("estimate", "split"):
            changes.append((row.effective_from, values))
            if row.kind == "estimate":
                estimates.append(changes[-1])
        elif changes:
            changes[-1] = (changes[-1][0], values)
            original = replace(original, start_on=values.start_on)
        else:
            original = values
    return Timeline(original, tuple(changes), tuple(estimates))
