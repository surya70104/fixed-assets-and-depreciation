"""Immovable property and title deeds (Stage 10, acceptance test 8; CARO 3(i)(c) and the Schedule III disclosure).

* An asset class is marked "immovable" (land, buildings). EVERY asset of such a class that is still held must answer the
  title-deed question; until it does there is an open finding.
* The answer is entered ONCE and feeds both formats (business rule 7). It is append-only; the latest answer counts.
* A property the company holds as lessee under a duly executed lease is outside both disclosures (a lease reference is kept).
* Every property NOT held in the company's name produces its row in both prescribed formats, and a finding. The database
  refuses such an answer unless everything the rows need is there.
* A component is part of its property: it answers nothing itself, and its cost is in the property's gross carrying value.
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import findings
from app.engines.book_depreciation import fy_bounds
from app.errors import ServiceError
from app.models import Asset, AssetClass, ImmovableProperty
from app.services import components
from app.services.assets import get_entity

F_UNANSWERED = "TITLE_DEED_NOT_ANSWERED"
F_NOT_COMPANY = "TITLE_DEED_NOT_IN_COMPANY_NAME"
MIN_TEXT = 10
RELATED_LABEL = {"none": "No", "promoter": "Yes - promoter", "director": "Yes - director",
                 "relative": "Yes - relative of promoter or director", "employee": "Yes - employee"}


def latest(db: Session, asset_id: int) -> ImmovableProperty | None:
    return db.scalars(select(ImmovableProperty).where(ImmovableProperty.asset_id == asset_id)
                      .order_by(ImmovableProperty.id.desc()).limit(1)).first()


def history(db: Session, asset_id: int) -> list[ImmovableProperty]:
    return list(db.scalars(select(ImmovableProperty).where(ImmovableProperty.asset_id == asset_id).order_by(ImmovableProperty.id)))


def is_immovable_asset(db: Session, asset: Asset) -> bool:
    return not asset.is_component and bool(db.get(AssetClass, asset.asset_class_id).is_immovable)


# ------------------------------------------------------------------------------------------------ findings ----------
def sync_asset(db: Session, asset: Asset, user_id: int | None = None) -> None:
    if db.info.get(components.DEFER_KEY):
        return
    common = dict(entity_id=asset.entity_id, subject_table="asset", subject_id=asset.id)
    needed = is_immovable_asset(db, asset) and asset.disposed_on is None
    answer = latest(db, asset.id) if needed else None
    if needed and answer is None:
        findings.raise_finding(
            db, finding_type=F_UNANSWERED, severity="defect", user_id=user_id, **common,
            message=(f"{asset.code} is immovable property and the title-deed question has not been answered: is the title deed "
                     "held in the company's name? (CARO 3(i)(c); Schedule III)"))
    else:
        findings.resolve_finding(db, finding_type=F_UNANSWERED, **common)
    if answer is not None and answer.held_in_company_name is False:
        dispute = " The title is in dispute." if answer.in_dispute else ""
        findings.raise_finding(
            db, finding_type=F_NOT_COMPANY, severity="defect", user_id=user_id, **common,
            message=(f"{asset.code}: the title deed is not held in the company's name (held by {answer.title_holder}). It must "
                     f"be disclosed under CARO 3(i)(c) and Schedule III.{dispute}"),
            details={"title_holder": answer.title_holder, "related_party": answer.related_party,
                     "held_since": answer.held_since.isoformat(), "reason": answer.reason, "in_dispute": answer.in_dispute})
    else:
        findings.resolve_finding(db, finding_type=F_NOT_COMPANY, **common)


def set_class_immovable(db: Session, user_id: int | None, cls: AssetClass, value: bool) -> AssetClass:
    if not value and cls.is_land:
        raise ServiceError(409, f"Class {cls.code} is freehold land, so it is always immovable property")
    if not value:
        ids = select(Asset.id).where(Asset.asset_class_id == cls.id)
        if db.scalars(select(ImmovableProperty.id).where(ImmovableProperty.asset_id.in_(ids)).limit(1)).first():
            raise ServiceError(409, f"Class {cls.code} has title-deed answers recorded, so it stays marked as immovable property")
    cls.is_immovable = value
    db.flush()
    for asset in db.scalars(select(Asset).where(Asset.asset_class_id == cls.id).order_by(Asset.id)):
        sync_asset(db, asset, user_id)
    return cls


# ------------------------------------------------------------------------------------------------ answering ----------
def record(
    db: Session, user_id: int | None, asset: Asset, *, property_description: str, is_lessee_property: bool,
    lease_reference: str | None = None, held_in_company_name: bool | None = None, title_holder: str | None = None,
    related_party: str | None = None, held_since: dt.date | None = None, reason: str | None = None, in_dispute: bool = False,
    dispute_note: str | None = None, bs_line_item: str | None = None,
) -> ImmovableProperty:
    clean = lambda v: (v or "").strip() or None
    description, lease, holder = clean(property_description), clean(lease_reference), clean(title_holder)
    reason, dispute, line_item = clean(reason), clean(dispute_note), clean(bs_line_item)
    if asset.is_component:
        raise ServiceError(422, f"{asset.code} is a component: answer for the property it is part of")
    if not db.get(AssetClass, asset.asset_class_id).is_immovable:
        raise ServiceError(422, f"{asset.code}'s class is not marked as immovable property")
    if not description:
        raise ServiceError(422, "Describe the property")
    if is_lessee_property:
        if not lease:
            raise ServiceError(422, "For a leased property, give the reference of the duly executed lease agreement")
        held_in_company_name = holder = related_party = held_since = reason = line_item = None
    else:
        lease = None
        if held_in_company_name is None:
            raise ServiceError(422, "Answer whether the title deed is held in the company's name")
        if not holder:
            raise ServiceError(422, "Say in whose name the title deed is held")
        if held_in_company_name is False:
            missing = [label for label, value in (("the date the property has been held since", held_since),
                                                  ("whether the holder is a promoter, director, relative or employee", related_party),
                                                  ("the balance sheet line item", line_item)) if not value]
            if missing:
                raise ServiceError(422, "A property not held in the company's name also needs: " + "; ".join(missing))
            if len(reason or "") < MIN_TEXT:
                raise ServiceError(422, "Give the reason it is not held in the company's name (at least 10 characters)")
        else:
            related_party = reason = None
    if held_since and held_since > dt.date.today():
        raise ServiceError(422, "'Held since' cannot be in the future")
    if in_dispute and len(dispute or "") < MIN_TEXT:
        raise ServiceError(422, "Describe the dispute (at least 10 characters)")
    row = ImmovableProperty(
        entity_id=asset.entity_id, asset_id=asset.id, property_description=description, is_lessee_property=is_lessee_property,
        lease_reference=lease, held_in_company_name=held_in_company_name, title_holder=holder, related_party=related_party,
        held_since=held_since, reason=reason, in_dispute=in_dispute, dispute_note=dispute if in_dispute else None,
        bs_line_item=line_item, created_by=user_id)
    db.add(row)
    db.flush()
    sync_asset(db, asset, user_id)
    db.refresh(row)
    return row


# ------------------------------------------------------------------------------------------------ disclosure ---------
@dataclass
class PropertyRow:
    asset: Asset
    class_code: str
    gross_carrying_value: Decimal
    value_note: str | None
    answer: ImmovableProperty | None


def period_held(since: dt.date, as_at: dt.date) -> str:
    months = (as_at.year - since.year) * 12 + (as_at.month - since.month) - (1 if as_at.day < since.day else 0)
    years, rest = divmod(max(months, 0), 12)
    return f"{since.isoformat()} to {as_at.isoformat()} ({years} years {rest} months)"


def not_in_company_name(rows: list[PropertyRow]) -> list[PropertyRow]:
    return [p for p in rows if p.answer is not None and p.answer.held_in_company_name is False]


def caro_rows(rows: list[PropertyRow], as_at: dt.date) -> list[dict]:
    """The CARO 3(i)(c) table: one row for each property not held in the company's name."""
    return [{
        "asset_code": p.asset.code, "description": p.answer.property_description,
        "gross_carrying_value": p.gross_carrying_value, "held_in_name_of": p.answer.title_holder,
        "related_party": RELATED_LABEL[p.answer.related_party], "period_held": period_held(p.answer.held_since, as_at),
        "reason": p.answer.reason + (f" In dispute: {p.answer.dispute_note}" if p.answer.in_dispute else ""),
    } for p in not_in_company_name(rows)]


def schedule_iii_rows(rows: list[PropertyRow]) -> list[dict]:
    """The Schedule III table: one row for each property not held in the company's name."""
    return [{
        "asset_code": p.asset.code, "bs_line_item": p.answer.bs_line_item, "description": p.answer.property_description,
        "gross_carrying_value": p.gross_carrying_value, "held_in_name_of": p.answer.title_holder,
        "related_party": RELATED_LABEL[p.answer.related_party], "held_since": p.answer.held_since, "reason": p.answer.reason,
    } for p in not_in_company_name(rows)]


def value_notes(rows: list[PropertyRow]) -> list[str]:
    """Where a gross carrying value could not be taken from the books, say so."""
    return [f"{p.asset.code}: {p.value_note}." for p in rows if p.value_note]


def _gross_value(db: Session, asset: Asset, fy_start_year: int, basis: str) -> tuple[Decimal, str | None]:
    """Gross carrying value at the year end on the chosen basis, parts included. Falls back to the recorded cost, and says so."""
    from app.services.book_depreciation import compute_asset

    total, note = Decimal(0), None
    for row in [asset, *components.components_of(db, asset.id)]:
        try:
            result = next((r for r in compute_asset(db, row, fy_start_year, basis=basis)), None)
        except ServiceError:
            result = None
        if result is None:
            total += components.own_cost(db, row) if row.disposed_on is None else Decimal(0)
            note = "Recorded cost shown: the books value could not be computed on this basis"
        else:
            total += result.line.closing_cost
    return total, note


def properties(db: Session, entity_id: int, fy_start_year: int, basis: str) -> tuple[list[PropertyRow], dt.date]:
    """Every immovable property held at the end of the year (or today, if the year is still running)."""
    entity = get_entity(db, entity_id)
    _, fy_end = fy_bounds(fy_start_year, entity.financial_year_start_month)
    as_at = min(fy_end, dt.date.today())
    classes = {c.id: c for c in db.scalars(select(AssetClass).where(AssetClass.entity_id == entity_id, AssetClass.is_immovable))}
    rows: list[PropertyRow] = []
    if classes:
        assets = db.scalars(select(Asset).where(Asset.entity_id == entity_id, Asset.asset_class_id.in_(list(classes)),
                                                Asset.is_component.is_(False)).order_by(Asset.code))
        for asset in assets:
            if (asset.acquired_on and asset.acquired_on > fy_end) or (asset.disposed_on and asset.disposed_on <= fy_end):
                continue
            value, note = _gross_value(db, asset, fy_start_year, basis)
            rows.append(PropertyRow(asset, classes[asset.asset_class_id].code, value, note, latest(db, asset.id)))
    return rows, as_at
