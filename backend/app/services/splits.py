"""Splitting an existing asset into components after it was first entered (Stage 16).

* A split takes effect on the FIRST DAY OF A FINANCIAL YEAR. Earlier years do not change.
* Each part is given a share of the asset's register cost. The same share of the gross amount, of the accumulated
  depreciation and of the residual value moves to it on every books basis. What moves out of the asset is exactly what the
  parts receive, so on that day the totals of gross, accumulated depreciation and net block are unchanged.
* With the same useful life, the asset and its parts then depreciate as the whole would have. A part may be given its own
  useful life: that is a change in estimate for the part, applied from the day of the split.
* A part has NO purchase event. Income tax sees nothing new: its blocks are unaffected.
* After a split the history before that day is closed, for the asset and its parts: it is what the shares were worked out
  from. Anything dated on or after that day can still be recorded.

How to choose the parts, their cost and their lives is a judgement for people. The app does not make it.
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import findings
from app.engines.book_depreciation import fy_bounds, fy_year_of
from app.errors import ServiceError
from app.models import Asset, AssetBasis, AssetBasisRevision, AssetClass, AssetSplit
from app.money import round_money

ZERO = Decimal(0)
MIN_TEXT = 10


# ------------------------------------------------------------------------------------------------ reading -----------
def parts_taken_from(db: Session, asset_id: int, basis: str | None = None) -> list[AssetSplit]:
    stmt = select(AssetSplit).where(AssetSplit.parent_asset_id == asset_id).order_by(AssetSplit.split_on, AssetSplit.id)
    if basis is not None:
        stmt = stmt.where(AssetSplit.basis == basis)
    return list(db.scalars(stmt))


def row_for_part(db: Session, asset_id: int, basis: str) -> AssetSplit | None:
    return db.scalars(select(AssetSplit).where(AssetSplit.child_asset_id == asset_id, AssetSplit.basis == basis)).first()


def register_cost_taken_from(db: Session, asset_id: int) -> Decimal:
    """The register cost that has left this asset. Each part is counted once, although it has a row for each basis."""
    return sum({r.child_asset_id: r.register_cost for r in parts_taken_from(db, asset_id)}.values(), ZERO)


def locked_before(db: Session, asset: Asset) -> dt.date | None:
    """Nothing dated before this day may be added or changed on this asset."""
    days = [r.split_on for r in parts_taken_from(db, asset.id)] + ([asset.split_on] if asset.split_on else [])
    return max(days) if days else None


def guard_event(db: Session, asset: Asset, event_type: str, *dates: dt.date) -> None:
    if asset.split_on is not None and event_type in ("acquire", "commission", "opening_balance"):
        raise ServiceError(422, f"{asset.code} was split out of an existing asset: its purchase is that asset's purchase. "
                                "Recording another would count it twice, in the books and in the tax block")
    lock = locked_before(db, asset)
    if lock is not None and any(day < lock for day in dates):
        raise ServiceError(409, f"{asset.code} was split on {lock}. What happened before that day is closed, because the "
                                "shares were worked out from it. Only entries dated on or after it can be added or changed")


def guard_basis(db: Session, asset: Asset, *, is_new: bool, change_type: str | None, effective_from: dt.date | None) -> None:
    lock = locked_before(db, asset)
    if lock is None:
        return
    if is_new:
        raise ServiceError(409, f"{asset.code} was split on {lock}: a books basis cannot be added now, because the split has no "
                                "figures for it")
    if change_type == "correction":
        raise ServiceError(409, f"{asset.code} was split on {lock}: a correction would recalculate the years before it. Record "
                                "a change in estimate from a later date instead")
    if change_type == "estimate" and effective_from is not None and effective_from <= lock:
        raise ServiceError(422, f"{asset.code} was split on {lock}: a change in estimate must apply from a later date")


# ------------------------------------------------------------------------------------------------ splitting ---------
@dataclass
class PartLife:
    basis: str
    useful_life_years: Decimal
    justification: str | None = None


@dataclass
class PartData:
    code: str
    description: str
    cost: Decimal  # its share of the asset's register cost
    quantity: Decimal | None = None
    lives: list[PartLife] = field(default_factory=list)  # only for bases where its life differs from the asset's


def split_asset(db: Session, user_id: int | None, asset: Asset, *, split_on: dt.date, reason: str,
                parts: list[PartData]) -> list[Asset]:
    from app.services import basis_history, components, revaluation, titles
    from app.services.assets import get_entity
    from app.services.book_depreciation import compute_asset
    from app.services.events import effective_events

    month = get_entity(db, asset.entity_id).financial_year_start_month
    year = fy_year_of(split_on, month)
    why = (reason or "").strip()
    if asset.is_component:
        raise ServiceError(422, f"{asset.code} is itself a component: split the whole asset it belongs to")
    if asset.disposed_on is not None:
        raise ServiceError(409, f"{asset.code} was disposed of on {asset.disposed_on}")
    if db.get(AssetClass, asset.asset_class_id).is_land:
        raise ServiceError(422, "Freehold land is not depreciated, so it has no components")
    if len(why) < MIN_TEXT:
        raise ServiceError(422, "Say why the asset is being split, in at least 10 characters")
    if split_on != fy_bounds(year, month)[0]:
        raise ServiceError(422, f"A split takes effect on the first day of a financial year, for example {fy_bounds(year, month)[0]}")
    if split_on > dt.date.today():
        raise ServiceError(422, "A split cannot be dated in the future")
    if not parts:
        raise ServiceError(422, "List at least one part to split out")
    codes = [p.code.strip() for p in parts]
    taken = set(db.scalars(select(Asset.code).where(Asset.entity_id == asset.entity_id, Asset.code.in_(codes))))
    if len(set(codes)) != len(codes) or taken or not all(codes):
        raise ServiceError(422, f"Each part needs a new code of its own{': already used ' + ', '.join(sorted(taken)) if taken else ''}")
    if any(p.cost <= 0 or not p.description.strip() for p in parts):
        raise ServiceError(422, "Each part needs a description and a cost above zero")

    events = effective_events(db, asset.id)
    later = [e for e in events if e.event_type in ("improve", "revalue", "impair", "dispose") and e.occurred_on >= split_on]
    if later:
        raise ServiceError(409, f"{asset.code} has a {later[0].event_type} entry dated {later[0].occurred_on}, on or after the "
                                "split date. Choose a later first-day-of-year, or split as at a day after it")
    bases = list(db.scalars(select(AssetBasis).where(AssetBasis.asset_id == asset.id).order_by(AssetBasis.basis)))
    if not bases:
        raise ServiceError(422, f"{asset.code} has no books basis, so there is nothing to divide")
    if any(r.effective_from and r.effective_from >= split_on for b in bases for r in basis_history.revisions_of(db, b.id)):
        raise ServiceError(409, f"{asset.code} already has a change dated on or after {split_on}")
    if any(r.split_on > split_on for r in parts_taken_from(db, asset.id)):
        raise ServiceError(409, f"{asset.code} has already been split on a later date")

    whole = components.own_cost(db, asset)
    wanted = sum((p.cost for p in parts), ZERO)
    if wanted >= whole or wanted >= asset.cost:
        raise ServiceError(422, f"The parts take {wanted} of cost, which must be less than the asset's cost of {min(whole, asset.cost)}: "
                                "the main part keeps the rest")

    # what the asset holds on each basis at the start of that day
    held: dict[str, tuple[Decimal, Decimal, object]] = {}
    for basis in bases:
        history = basis_history.timeline(db, basis)
        opening = next((e for e in events if e.event_type == "opening_balance" and e.basis == basis.basis), None)
        began = history.original.start_on or asset.available_for_use_on or asset.put_to_use_on
        if not ((opening is not None and opening.occurred_on <= split_on) or (opening is None and began and began < split_on)):
            raise ServiceError(422, f"{asset.code} was not yet in use before {split_on} on the {basis.basis} basis. A part can be "
                                    "split out only from an asset already being depreciated")
        line = compute_asset(db, asset, year, basis=basis.basis)[0].line
        if line.opening_cost <= 0 or {"NO_OPENING_FOR_BASIS", "NOTHING_CAPITALISED", "BEFORE_FIRST_EVENT"} & set(line.warnings):
            raise ServiceError(422, f"{asset.code} has no figures on the {basis.basis} basis on {split_on}")
        held[basis.basis] = (line.opening_cost, line.opening_accumulated, history)

    start_on = {b.basis: held[b.basis][2].original.start_on or asset.available_for_use_on or asset.put_to_use_on for b in bases}
    in_force = {b.basis: held[b.basis][2].in_force(split_on) for b in bases}
    children: list[Asset] = []
    residual_left = {b.basis: in_force[b.basis].residual for b in bases}
    moved = {b.basis: [ZERO, ZERO] for b in bases}
    db.info[components.DEFER_KEY] = True
    try:
        for part in parts:
            share = part.cost / whole
            lives = {x.basis: x for x in part.lives}
            if set(lives) - set(held):
                raise ServiceError(422, f"{part.code}: a life was given for a basis the asset does not have")
            child = Asset(
                entity_id=asset.entity_id, code=part.code.strip(), description=part.description.strip(),
                asset_class_id=asset.asset_class_id, asset_category=asset.asset_category, location=asset.location,
                quantity=part.quantity, invoice_ref=asset.invoice_ref, cost=part.cost, shift_type=asset.shift_type,
                is_additional_dep_eligible=False, schedule_ii_class_code=asset.schedule_ii_class_code,
                block_class_code=asset.block_class_code, business_use_pct=asset.business_use_pct, parent_asset_id=asset.id,
                is_component=True, component_state="not_assessed", acquired_on=asset.acquired_on,
                put_to_use_on=asset.put_to_use_on, available_for_use_on=asset.available_for_use_on, split_on=split_on,
                created_by=user_id)
            db.add(child)
            db.flush()
            children.append(child)
            for basis in bases:
                gross, accumulated, _history = held[basis.basis]
                values = in_force[basis.basis]
                cost_share, acc_share = round_money(gross * share), round_money(accumulated * share)
                residual_share = round_money(values.residual * share)
                residual_left[basis.basis] -= residual_share
                moved[basis.basis][0] += cost_share
                moved[basis.basis][1] += acc_share
                own = lives.get(basis.basis)
                differs = own is not None and values.useful_life_years is not None and own.useful_life_years != values.useful_life_years
                child_basis = AssetBasis(
                    entity_id=asset.entity_id, asset_id=child.id, basis=basis.basis, method=values.method,
                    useful_life_years=own.useful_life_years if differs else values.useful_life_years,
                    life_source=basis.life_source,
                    life_justification=((own.justification or "").strip() or None) if differs else basis.life_justification,
                    residual=residual_share, residual_justification=basis.residual_justification,
                    start_on=start_on[basis.basis], created_by=user_id)
                db.add(child_basis)
                db.flush()
                if differs:
                    db.add(AssetBasisRevision(
                        entity_id=asset.entity_id, asset_id=child.id, asset_basis_id=child_basis.id, kind="estimate",
                        effective_from=split_on, previous_method=values.method, previous_useful_life_years=values.useful_life_years,
                        previous_residual=residual_share, previous_start_on=start_on[basis.basis], method=values.method,
                        useful_life_years=own.useful_life_years, residual=residual_share, start_on=start_on[basis.basis],
                        reason=f"Own useful life from the split of {asset.code}: {why}", created_by=user_id))
                db.add(AssetSplit(
                    entity_id=asset.entity_id, parent_asset_id=asset.id, child_asset_id=child.id, basis=basis.basis,
                    split_on=split_on, register_cost=part.cost, cost=cost_share, accumulated=acc_share, reason=why,
                    created_by=user_id))
        for basis in bases:  # the residual shown on the asset is now what it kept
            values = in_force[basis.basis]
            left = max(residual_left[basis.basis], ZERO)
            db.add(AssetBasisRevision(
                entity_id=asset.entity_id, asset_id=asset.id, asset_basis_id=basis.id, kind="split", effective_from=split_on,
                previous_method=basis.method, previous_useful_life_years=basis.useful_life_years,
                previous_residual=basis.residual, previous_start_on=basis.start_on, method=values.method,
                useful_life_years=values.useful_life_years, residual=left, start_on=basis.start_on,
                reason=f"Parts split out: {why}", created_by=user_id))
            basis.residual = left
        asset.cost = asset.cost - wanted
        asset.component_state, asset.component_basis = "componentised", why
        db.flush()
    finally:
        db.info.pop(components.DEFER_KEY, None)

    _prove_nothing_moved(db, asset, children, year, held)
    for row in [asset, *children]:
        for basis in db.scalars(select(AssetBasis).where(AssetBasis.asset_id == row.id)):
            basis.life_source = findings.evaluate_basis(db, row, basis, user_id)["life_source"]
    db.flush()
    components.record_history(db, user_id, asset, "componentised", why)
    components.sync_asset(db, asset, user_id)
    titles.sync_asset(db, asset, user_id)
    revaluation.sync_class(db, asset.entity_id, asset.asset_class_id, user_id)
    for row in [asset, *children]:
        db.refresh(row)
    return children


def _prove_nothing_moved(db: Session, asset: Asset, children: list[Asset], year: int, held: dict) -> None:
    """A safety net: on the day of the split, the asset and its new parts together hold exactly what the asset held before.
    Every year up to today must also still be computable. Otherwise the whole split is refused and rolled back."""
    from app.services.assets import get_entity
    from app.services.book_depreciation import compute_asset

    month = get_entity(db, asset.entity_id).financial_year_start_month
    already = {r.child_asset_id for r in parts_taken_from(db, asset.id)} - {c.id for c in children}
    for basis, (gross, accumulated, _history) in held.items():
        totals = [ZERO, ZERO]
        for row in [asset, *children]:
            line = compute_asset(db, row, year, basis=basis)[0].line
            totals[0] += line.opening_cost
            totals[1] += line.opening_accumulated
        if totals != [gross, accumulated]:
            raise ServiceError(409, f"The split could not be made without changing the totals on the {basis} basis "
                                    f"({totals[0]} and {totals[1]} instead of {gross} and {accumulated}); earlier parts: {len(already)}")
    current = fy_year_of(dt.date.today(), month)
    for row in [asset, *children]:
        compute_asset(db, row, max(current, year))


def history_of(db: Session, asset_id: int) -> list[AssetSplit]:
    """The splits this asset took part in, as the asset or as a part."""
    return list(db.scalars(select(AssetSplit).where(
        (AssetSplit.parent_asset_id == asset_id) | (AssetSplit.child_asset_id == asset_id))
        .order_by(AssetSplit.split_on, AssetSplit.id)))

