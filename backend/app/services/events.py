"""The asset event stream: post events, correct them, and keep the asset's dates in step with the effective events.

Rules:
* Events are never edited or deleted (the database refuses). To change one, post a CORRECTION: a new event of the same
  type that supersedes the old one, with a written reason. The old one stays in the history, marked as superseded.
* An 'effective' event is one that no correction has replaced.
* The asset's dates (acquired_on, put_to_use_on, available_for_use_on, disposed_on) and cost are DERIVED from the effective
  events, so a client who corrects the commissioning date in March changes one event and everything follows.
* The 180-day test is NOT stored anywhere. It will be worked out from put_to_use_on whenever the tax engine needs it.
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app import findings
from app.errors import ServiceError
from app.models import Asset, AssetBasis, AssetEvent

SINGLE_USE_TYPES = ("acquire", "commission", "dispose")  # at most one effective event of each type per asset


@dataclass
class EventData:
    """The fields a person can supply on an event (also used as the 'new values' of a correction)."""

    event_type: str
    occurred_on: dt.date
    basis: str | None = None
    available_for_use_on: dt.date | None = None
    amount: Decimal = Decimal("0")
    accumulated_depreciation: Decimal | None = None
    tax_adjustment: Decimal = Decimal("0")
    tax_adjustment_reason: str | None = None
    consideration: Decimal | None = None
    valuer: str | None = None
    valuer_registration: str | None = None
    evidence: str | None = None
    is_registered_valuer: bool | None = None


def effective_events(db: Session, asset_id: int) -> list[AssetEvent]:
    """Events that no correction has replaced, oldest first."""
    replaced = select(AssetEvent.supersedes_event_id).where(AssetEvent.supersedes_event_id.is_not(None))
    stmt = (
        select(AssetEvent)
        .where(AssetEvent.asset_id == asset_id, AssetEvent.id.not_in(replaced))
        .order_by(AssetEvent.occurred_on, AssetEvent.id)
    )
    return list(db.scalars(stmt))


def all_events(db: Session, asset_id: int) -> list[AssetEvent]:
    return list(db.scalars(select(AssetEvent).where(AssetEvent.asset_id == asset_id).order_by(AssetEvent.occurred_on, AssetEvent.id)))


def superseded_by(db: Session, asset_id: int) -> dict[int, int]:
    """{old event id: id of the correction that replaced it}"""
    rows = db.execute(
        select(AssetEvent.supersedes_event_id, AssetEvent.id).where(
            AssetEvent.asset_id == asset_id, AssetEvent.supersedes_event_id.is_not(None))
    )
    return {old: new for old, new in rows}


def _first(events: list, event_type: str):
    return next((e for e in events if e.event_type == event_type), None)


def derive_dates(events: list) -> dict[str, dt.date | Decimal | None]:
    """What the asset's dates and cost should be, given a list of effective events."""
    acquire, commission, dispose = _first(events, "acquire"), _first(events, "commission"), _first(events, "dispose")
    return {
        "acquired_on": acquire.occurred_on if acquire else None,
        "put_to_use_on": commission.occurred_on if commission else None,
        "available_for_use_on": (commission.available_for_use_on or commission.occurred_on) if commission else None,
        "disposed_on": dispose.occurred_on if dispose else None,
        "cost": acquire.amount if acquire else None,
    }


def _check_date_order(asset: Asset, derived: dict) -> None:
    acquired = derived["acquired_on"] or asset.acquired_on
    used = derived["put_to_use_on"] or asset.put_to_use_on
    disposed = derived["disposed_on"] or asset.disposed_on
    if acquired and used and used < acquired:
        raise ServiceError(422, f"The put-to-use date {used} cannot be before the acquisition date {acquired}")
    if used and disposed and disposed < used:
        raise ServiceError(422, f"The disposal date {disposed} cannot be before the put-to-use date {used}")
    if acquired and disposed and disposed < acquired:
        raise ServiceError(422, f"The disposal date {disposed} cannot be before the acquisition date {acquired}")


def _validate_shape(data: EventData) -> None:
    if data.event_type == "opening_balance":
        if data.basis is None:
            raise ServiceError(422, "An opening_balance event needs a basis (schedule_ii or ind_as)")
        if data.accumulated_depreciation is None:
            raise ServiceError(422, "An opening_balance event needs accumulated_depreciation (use 0 if none)")
    else:
        if data.accumulated_depreciation is not None:
            raise ServiceError(422, "accumulated_depreciation belongs only on an opening_balance event")
        if data.basis is not None:
            raise ServiceError(422, "basis is used only on an opening_balance event")
    if data.available_for_use_on is not None and data.event_type != "commission":
        raise ServiceError(422, "available_for_use_on is used only on a commission event")
    if data.is_registered_valuer is not None and data.event_type != "revalue":
        raise ServiceError(422, "is_registered_valuer is used only on a revalue event")
    if data.event_type == "revalue":
        if data.amount <= 0:
            raise ServiceError(422, "A revaluation needs the asset's new carrying amount (above zero)")
        if data.is_registered_valuer is None:
            raise ServiceError(422, "Say whether the revaluation is based on a registered valuer's valuation (CARO 3(i)(d))")
        if data.is_registered_valuer and not ((data.valuer or "").strip() and (data.valuer_registration or "").strip()):
            raise ServiceError(422, "For a registered valuer, give the valuer's name and registration number")
    if data.event_type == "impair":
        if data.amount <= 0:
            raise ServiceError(422, "An impairment needs the amount of the loss (above zero)")
        if len((data.evidence or "").strip()) < 10:
            raise ServiceError(422, "An impairment needs its indicator or evidence, in at least 10 characters")
    if data.tax_adjustment != 0 and not (data.tax_adjustment_reason or "").strip():
        raise ServiceError(422, "A tax cost adjustment needs a reason (e.g. GST input credit claimed)")


def _apply_to_asset(db: Session, asset: Asset, events: list[AssetEvent], user_id: int | None) -> None:
    derived = derive_dates(events)
    _check_date_order(asset, derived)
    for field, value in derived.items():
        if value is not None and getattr(asset, field) != value:
            setattr(asset, field, value)
    db.flush()
    # a changed date can change which Schedule II edition applies, so re-test each basis
    for basis in db.scalars(select(AssetBasis).where(AssetBasis.asset_id == asset.id)):
        outcome = findings.evaluate_basis(db, asset, basis, user_id)
        if basis.life_source != outcome["life_source"]:
            basis.life_source = outcome["life_source"]
    db.flush()
    from app.services.components import sync_asset  # imported here because components reads events
    sync_asset(db, asset, user_id)
    from app.services import cwip, revaluation, titles, verification  # a disposal changes what a programme still has to check
    cwip.sync_asset(db, asset, user_id)  # a corrected put-to-use date can make a capitalisation late, or no longer late
    verification.sync_asset(db, asset, user_id)
    titles.sync_asset(db, asset, user_id)
    if not db.info.get("defer_component_sync"):
        revaluation.sync_class(db, asset.entity_id, asset.asset_class_id, user_id)


def _check_still_computable(db: Session, asset: Asset, event: AssetEvent) -> None:
    """A revaluation or impairment (or a change around one) is refused if the books could no longer be worked out."""
    values = [e for e in effective_events(db, asset.id) if e.event_type in ("revalue", "impair")]
    if not values:
        return
    from app.engines.book_depreciation import fy_year_of
    from app.models import Entity
    from app.services.book_depreciation import compute_asset

    month = db.get(Entity, asset.entity_id).financial_year_start_month
    latest = max([event.occurred_on] + [e.occurred_on for e in values])
    compute_asset(db, asset, fy_year_of(latest, month))  # raises a ServiceError that names what to fix


def _insert(db: Session, event: AssetEvent) -> AssetEvent:
    db.add(event)
    try:
        db.flush()
    except IntegrityError as exc:
        raise ServiceError(409, f"The event could not be recorded: {exc.orig}") from None
    db.refresh(event)  # show exactly what the database stored
    return event


def post_event(db: Session, user_id: int | None, asset: Asset, data: EventData) -> AssetEvent:
    _validate_shape(data)
    effective = effective_events(db, asset.id)

    if data.event_type in SINGLE_USE_TYPES and _first(effective, data.event_type):
        raise ServiceError(409, f"This asset already has an effective {data.event_type} event. "
                                "To change it, correct that event (POST /api/events/{id}/correct).")
    if data.event_type == "opening_balance" and any(
        e.event_type == "opening_balance" and e.basis == data.basis for e in effective
    ):
        raise ServiceError(409, f"This asset already has an opening balance for basis {data.basis}. Correct it instead.")

    disposal = _first(effective, "dispose")
    if disposal and data.event_type != "dispose" and data.occurred_on > disposal.occurred_on:
        raise ServiceError(422, f"The asset was disposed of on {disposal.occurred_on}; no later events can be recorded")

    candidate = AssetEvent(
        entity_id=asset.entity_id, asset_id=asset.id, event_type=data.event_type, basis=data.basis,
        occurred_on=data.occurred_on, available_for_use_on=data.available_for_use_on, amount=data.amount,
        accumulated_depreciation=data.accumulated_depreciation, tax_adjustment=data.tax_adjustment,
        tax_adjustment_reason=data.tax_adjustment_reason, consideration=data.consideration, valuer=data.valuer,
        valuer_registration=data.valuer_registration, evidence=data.evidence, created_by=user_id,
        is_registered_valuer=data.is_registered_valuer,
    )
    _check_date_order(asset, derive_dates(effective + [candidate]))
    _insert(db, candidate)
    _apply_to_asset(db, asset, effective_events(db, asset.id), user_id)
    _check_still_computable(db, asset, candidate)
    return candidate


def correct_event(
    db: Session, user_id: int | None, asset: Asset, old: AssetEvent, changes: dict, reason: str,
) -> AssetEvent:
    """Post a new event that supersedes `old`. `changes` holds only the fields that are changing."""
    if old.asset_id != asset.id:
        raise ServiceError(404, "That event does not belong to this asset")
    if not reason or not reason.strip():
        raise ServiceError(422, "A correction needs a reason")
    effective = effective_events(db, asset.id)
    if old.id not in {e.id for e in effective}:
        raise ServiceError(409, "That event has already been corrected; correct the latest version instead")

    allowed = {"occurred_on", "available_for_use_on", "amount", "accumulated_depreciation", "tax_adjustment",
               "tax_adjustment_reason", "consideration", "valuer", "valuer_registration", "evidence", "is_registered_valuer"}
    unknown = set(changes) - allowed
    if unknown:
        raise ServiceError(422, f"These fields cannot be corrected: {sorted(unknown)}")

    merged = {
        "occurred_on": old.occurred_on, "available_for_use_on": old.available_for_use_on, "amount": old.amount,
        "accumulated_depreciation": old.accumulated_depreciation, "tax_adjustment": old.tax_adjustment,
        "tax_adjustment_reason": old.tax_adjustment_reason, "consideration": old.consideration, "valuer": old.valuer,
        "valuer_registration": old.valuer_registration, "evidence": old.evidence,
        "is_registered_valuer": old.is_registered_valuer, **changes,
    }
    _validate_shape(EventData(event_type=old.event_type, basis=old.basis, **merged))

    disposal = _first([e for e in effective if e.id != old.id], "dispose")
    if disposal and old.event_type != "dispose" and merged["occurred_on"] > disposal.occurred_on:
        raise ServiceError(422, f"The asset was disposed of on {disposal.occurred_on}; no later events can be recorded")

    candidate = AssetEvent(
        entity_id=asset.entity_id, asset_id=asset.id, event_type=old.event_type, basis=old.basis,
        supersedes_event_id=old.id, correction_reason=reason.strip(), created_by=user_id, **merged,
    )
    _check_date_order(asset, derive_dates([e for e in effective if e.id != old.id] + [candidate]))
    _insert(db, candidate)
    _apply_to_asset(db, asset, effective_events(db, asset.id), user_id)
    _check_still_computable(db, asset, candidate)
    return candidate
