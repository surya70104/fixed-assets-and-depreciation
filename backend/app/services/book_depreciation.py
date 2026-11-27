"""Connects the pure books engine to the database: builds engine inputs from an asset, its bases and its effective events,
and gathers the answers for one asset or a whole entity.

Nothing is stored: the schedule is recomputed from the event stream each time, so a corrected date or amount flows through
immediately and the numbers can never disagree with the events behind them.
"""
from __future__ import annotations

import datetime as dt
from collections import defaultdict
from dataclasses import dataclass, field, replace
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.engines.book_depreciation import (
    AssetBookInput, BasisSpec, Capitalisation, Disposal, EngineError, OpeningSpec, YearLine, compute_book_schedule, fy_label,
    Split, ValueEvent,
)
from app.errors import ServiceError
from app.models import Asset, AssetBasis, AssetClass, AssetEvent, Entity
from app.rules import library as rules
from app.rules.library import SCHEDULE_II, RuleNotFoundError
from app.services import basis_history, splits
from app.services.assets import get_asset, get_entity
from app.services.events import effective_events

SHIFT_COUNT = {"single": 1, "double": 2, "triple": 3}
UNMODELLED = ("transfer",)
MONEY_FIELDS = (
    "opening_cost", "opening_accumulated", "opening_wdv", "additions", "charge", "disposals", "closing_wdv",
    "disposal_cost", "disposal_accumulated", "closing_cost", "closing_accumulated",
    "revaluation_change", "impairment", "revaluation_cost_change", "revaluation_accumulated_eliminated",
)


@dataclass
class BasisResult:
    basis: str
    method: str
    useful_life_years: Decimal | None
    residual: Decimal
    shift_type: str
    shift_multiplier: Decimal
    line: YearLine
    history: list[YearLine] | None = None


@dataclass
class AssetRow:
    asset: Asset
    class_code: str
    results: list[BasisResult] = field(default_factory=list)
    error: str | None = None


# ------------------------------------------------------------------------------------------------ helpers ----------
def _check_entity(entity: Entity) -> None:
    if entity.depreciation_convention != "exact_days":
        raise ServiceError(422, f"Entity {entity.code!r} uses the {entity.depreciation_convention!r} depreciation convention, "
                                "which is not implemented yet. Only 'exact_days' is available in Stage 4.")


def _rule_date(fy_start_year: int, month: int) -> dt.date:
    return dt.date(fy_start_year, month, 1)


def _rule(db: Session, code: str, on: dt.date):
    try:
        return rules.rule(db, SCHEDULE_II, code, on)
    except RuleNotFoundError:
        return rules.rule(db, SCHEDULE_II, code, dt.date.today())  # lives are unchanged since the edition began


def _shift_multiplier(db: Session, asset: Asset, basis: str, fy_year: int, month: int, warnings: list[str]) -> Decimal:
    """Schedule II Part C Note 6 applies only to plant and machinery (not 'no extra shift depreciation' classes) on the
    Schedule II basis. Anything else gets 1.0 and a visible warning if a shift was recorded."""
    shifts = SHIFT_COUNT[asset.shift_type]
    if shifts == 1:
        return Decimal(1)
    code = asset.schedule_ii_class_code
    eligible = basis == "schedule_ii" and asset.asset_category == "ppe" and bool(code) and code.startswith("PM_")
    if eligible:
        eligible = not _rule(db, code, _rule_date(fy_year, month)).conditions.get("no_extra_shift_depreciation")
    if not eligible:
        warnings.append(f"SHIFT_NOT_APPLICABLE:{asset.shift_type}")
        return Decimal(1)
    try:
        return rules.shift_multiplier(db, shifts, _rule_date(fy_year, month))
    except RuleNotFoundError:
        return rules.shift_multiplier(db, shifts, dt.date.today())


def build_inputs(
    db: Session, asset: Asset, basis_row: AssetBasis, events: list[AssetEvent], fy_year: int, month: int,
) -> tuple[BasisSpec, AssetBookInput, Decimal]:
    warnings: list[str] = []
    multiplier = _shift_multiplier(db, asset, basis_row.basis, fy_year, month, warnings)
    history = basis_history.timeline(db, basis_row)  # a later change in estimate must not rewrite earlier years
    original = history.original
    spec = BasisSpec(
        method=original.method, useful_life_years=original.useful_life_years, residual=original.residual,
        start_on=original.start_on, shift_multiplier=multiplier,
    )

    for event in events:
        if event.event_type in UNMODELLED and event.to_location is None:  # a move changes no figure
            warnings.append(f"EVENT_NOT_MODELLED:{event.event_type}:{event.id}")

    openings = [e for e in events if e.event_type == "opening_balance" and e.basis == basis_row.basis]
    other_openings = [e for e in events if e.event_type == "opening_balance" and e.basis != basis_row.basis]
    acquire = next((e for e in events if e.event_type == "acquire"), None)
    commission = next((e for e in events if e.event_type == "commission"), None)
    dispose = next((e for e in events if e.event_type == "dispose"), None)
    improvements = [e for e in events if e.event_type == "improve"]
    value_events = [e for e in events if e.event_type in ("revalue", "impair")]

    opening = None
    if openings:
        e = openings[0]
        opening = OpeningSpec(e.occurred_on, e.amount, e.accumulated_depreciation)
        early = [i for i in improvements if i.occurred_on < e.occurred_on]
        improvements = [i for i in improvements if i.occurred_on >= e.occurred_on]
        warnings += [f"EVENT_BEFORE_OPENING_IGNORED:improve:{i.id}" for i in early]
        # the opening balance already reflects anything that happened before it
        warnings += [f"EVENT_BEFORE_OPENING_IGNORED:{v.event_type}:{v.id}" for v in value_events if v.occurred_on < e.occurred_on]
        value_events = [v for v in value_events if v.occurred_on >= e.occurred_on]
        if dispose and dispose.occurred_on < e.occurred_on:
            warnings.append(f"EVENT_BEFORE_OPENING_IGNORED:dispose:{dispose.id}")
            dispose = None
    elif other_openings and not acquire:
        warnings.append("NO_OPENING_FOR_BASIS")
        improvements, dispose, value_events = [], None, []

    estimates = [ValueEvent("estimate", on, new_method=v.method, new_life=v.useful_life_years, new_residual=v.residual)
                 for on, v in history.estimates if not (opening and on < opening.on)
                 and not (dispose and on > dispose.occurred_on)]
    if other_openings and not openings and not acquire:
        estimates = []

    in_service = None
    if commission:
        in_service = commission.available_for_use_on or commission.occurred_on
    asset_input = AssetBookInput(
        opening=opening,
        acquisition=Capitalisation(acquire.occurred_on, acquire.amount, acquire.id) if acquire and not opening else None,
        in_service_on=in_service,
        historic_start_on=original.start_on or asset.available_for_use_on or asset.put_to_use_on,
        improvements=tuple(Capitalisation(i.occurred_on, i.amount, i.id) for i in improvements),
        disposal=Disposal(dispose.occurred_on, dispose.consideration) if dispose else None,
        warnings=tuple(warnings),
        value_events=tuple(ValueEvent(v.event_type, v.occurred_on, v.amount, v.id) for v in value_events) + tuple(estimates),
        splits=tuple(Split(row.split_on, row.cost, row.accumulated)
                     for row in splits.parts_taken_from(db, asset.id, basis_row.basis)),
    )
    if asset.split_on is not None:
        spec, asset_input = _as_a_part(db, asset, basis_row, events, history, multiplier, fy_year, month)
    return spec, asset_input, multiplier


def _as_a_part(db: Session, asset: Asset, basis_row: AssetBasis, events: list[AssetEvent], history, multiplier: Decimal,
               fy_year: int, month: int) -> tuple[BasisSpec, AssetBookInput]:
    """A part split out of an existing asset: the asset's own history up to that day, keeping only the part's share, then
    whatever has been recorded against the part itself."""
    own = splits.row_for_part(db, asset.id, basis_row.basis)
    parent = get_asset(db, asset.parent_asset_id)
    parent_basis = db.scalars(select(AssetBasis).where(AssetBasis.asset_id == parent.id, AssetBasis.basis == basis_row.basis)).first()
    if own is None or parent_basis is None:
        raise ServiceError(422, f"Asset {asset.code!r}: the split it came from has no {basis_row.basis} figures")
    spec, before, _ = build_inputs(db, parent, parent_basis, effective_events(db, parent.id), fy_year, month)
    day = own.split_on
    disposal = next((e for e in events if e.event_type == "dispose"), None)
    mine = tuple(ValueEvent("estimate", on, new_method=v.method, new_life=v.useful_life_years, new_residual=v.residual)
                 for on, v in history.estimates if not (disposal and on > disposal.occurred_on))
    asset_input = AssetBookInput(
        opening=before.opening, acquisition=before.acquisition, in_service_on=before.in_service_on,
        historic_start_on=before.historic_start_on,
        improvements=tuple(i for i in before.improvements if i.on < day)
        + tuple(Capitalisation(e.occurred_on, e.amount, e.id) for e in events if e.event_type == "improve"),
        disposal=Disposal(disposal.occurred_on, disposal.consideration) if disposal else None,
        warnings=before.warnings,
        value_events=tuple(v for v in before.value_events if v.on < day)
        + tuple(ValueEvent(e.event_type, e.occurred_on, e.amount, e.id) for e in events if e.event_type in ("revalue", "impair"))
        + mine,
        splits=tuple(s for s in before.splits if s.on < day) + (Split(day, own.cost, own.accumulated, keep=True),),
    )
    return replace(spec, shift_multiplier=multiplier), asset_input


# ------------------------------------------------------------------------------------------------ one asset --------
def compute_asset(
    db: Session, asset: Asset, fy_start_year: int, *, basis: str | None = None, history: bool = False,
) -> list[BasisResult]:
    entity = get_entity(db, asset.entity_id)
    _check_entity(entity)
    month = entity.financial_year_start_month
    bases = list(db.scalars(select(AssetBasis).where(AssetBasis.asset_id == asset.id).order_by(AssetBasis.basis)))
    if basis is not None:
        bases = [b for b in bases if b.basis == basis]
    events = effective_events(db, asset.id)
    results: list[BasisResult] = []
    for row in bases:
        if row.useful_life_years is None and row.method != "not_depreciated":
            raise ServiceError(422, f"Asset {asset.code!r}, basis {row.basis}: a useful life is required to compute depreciation")
        spec, asset_input, multiplier = build_inputs(db, asset, row, events, fy_start_year, month)
        try:
            schedule = compute_book_schedule(spec, asset_input, to_fy_year=fy_start_year, fy_start_month=month)
        except EngineError as exc:
            raise ServiceError(422, f"Asset {asset.code!r}, basis {row.basis}: {exc}") from None
        in_force = basis_history.timeline(db, row).in_force(schedule[-1].fy_end)  # what applied at that year's end
        results.append(BasisResult(
            basis=row.basis, method=in_force.method, useful_life_years=in_force.useful_life_years, residual=in_force.residual,
            shift_type=asset.shift_type, shift_multiplier=multiplier, line=schedule[-1],
            history=schedule if history else None,
        ))
    return results


def asset_schedule(db: Session, asset_id: int, fy_start_year: int, *, basis: str | None, history: bool):
    asset = get_asset(db, asset_id)
    return asset, compute_asset(db, asset, fy_start_year, basis=basis, history=history)


# ------------------------------------------------------------------------------------------------ whole entity ------
def entity_schedule(db: Session, entity_id: int, fy_start_year: int, *, basis: str | None) -> tuple[list[AssetRow], str]:
    entity = get_entity(db, entity_id)
    _check_entity(entity)
    classes = {c.id: c.code for c in db.scalars(select(AssetClass).where(AssetClass.entity_id == entity_id))}
    rows: list[AssetRow] = []
    for asset in db.scalars(select(Asset).where(Asset.entity_id == entity_id).order_by(Asset.code)):
        row = AssetRow(asset=asset, class_code=classes.get(asset.asset_class_id, "?"))
        try:
            row.results = compute_asset(db, asset, fy_start_year, basis=basis)
        except ServiceError as exc:  # one broken asset must not hide the others
            row.error = exc.message
        rows.append(row)
    return rows, fy_label(fy_start_year, entity.financial_year_start_month)


def totals(rows: list[AssetRow]) -> dict[str, dict]:
    """Sum the schedule lines per basis, and per asset class within each basis."""
    out: dict[str, dict] = {}
    for row in rows:
        for result in row.results:
            for key, scope in ((None, out.setdefault(result.basis, _blank())),
                               (row.class_code, out[result.basis]["by_class"].setdefault(row.class_code, _blank()))):
                scope["assets"] += 1
                for name in MONEY_FIELDS:
                    scope[name] += getattr(result.line, name)
                if result.line.book_gain_loss is not None:
                    scope["book_gain_loss"] += result.line.book_gain_loss
    return out


def _blank() -> dict:
    blank = {"assets": 0, "book_gain_loss": Decimal(0), "by_class": {}}
    blank.update({name: Decimal(0) for name in MONEY_FIELDS})
    return blank
