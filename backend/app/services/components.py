"""Component accounting (Stage 8, acceptance test 4).

Schedule II Part C Note 4 and Ind AS 16 para 43 require a SIGNIFICANT part with a DIFFERENT useful life to be depreciated
separately. The app never decides what is significant. It makes sure the question is answered, or visibly unanswered, for
every asset whose cost is above the threshold a person has set for its class.

* Every asset is always in exactly one of three states: componentised, assessed_not_significant (with a written basis), or
  not_assessed. Above the threshold, not_assessed is SAVED and raised as an open finding (saving is not blocked).
* The threshold is per asset class and effective-dated. There is no default: with no policy in force the answer is
  "not configured", which does not mean the asset passed.
* "Cost" is the WHOLE asset: the main part plus its live components, including improvements. "Above" means strictly more.
* A component is an asset row of its own (own cost, life and events) under its parent, in the same class and tax block. The
  parent's cost is what is LEFT after the components, so nothing is counted twice.
* Components can be listed when the asset is first entered, or split out of an existing asset as at the first day of a
  financial year (`services/splits.py`). Past years are never changed.
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import findings
from app.errors import ServiceError
from app.models import Asset, AssetClass, ComponentAssessment, ComponentPolicy, Finding
from app.money import format_inr, round_money
from app.services import splits
from app.services.events import effective_events

F_NOT_ASSESSED = "COMPONENT_NOT_ASSESSED"
F_NOT_DISPOSED = "COMPONENTS_NOT_DISPOSED"
F_DATES_DIFFER = "COMPONENT_DATES_DIFFER"

NOT_CONFIGURED = "not_configured"
BELOW = "below_threshold"
NEEDS = "needs_assessment"
ASSESSED = "assessed"
DISPOSED = "disposed"
NOT_APPLICABLE = "not_applicable"  # freehold land: nothing is depreciated, so there is nothing to componentise

DEFER_KEY = "defer_component_sync"  # set on db.info while an asset and its components are being created together
MIN_BASIS_LENGTH = 10


@dataclass
class ComponentShare:
    asset_id: int
    code: str
    description: str
    cost: Decimal
    share_pct: Decimal
    disposed_on: dt.date | None


@dataclass
class ComponentCheck:
    asset: Asset
    class_code: str
    main_part_cost: Decimal
    whole_cost: Decimal
    policy: ComponentPolicy | None
    check: str
    components: list[ComponentShare] = field(default_factory=list)
    assessed_cost: Decimal | None = None  # the whole cost when the latest decision was recorded
    cost_changed_since_assessment: bool = False
    finding_id: int | None = None


# ------------------------------------------------------------------------------------------------ reading ------------
def own_cost(db: Session, asset: Asset) -> Decimal:
    """The gross cost of this row alone: its cost (for a cut-over, at least the gross amount brought forward) plus improvements."""
    events = effective_events(db, asset.id)
    openings = [e for e in events if e.event_type == "opening_balance"]
    base = Decimal(asset.cost)
    since = None
    if openings:
        left_by_splits = splits.register_cost_taken_from(db, asset.id)
        base = max([base] + [Decimal(e.amount) - left_by_splits for e in openings])
        since = min(e.occurred_on for e in openings)
    improvements = sum((Decimal(e.amount) for e in events
                        if e.event_type == "improve" and (since is None or e.occurred_on >= since)), Decimal(0))
    return base + improvements


def components_of(db: Session, asset_id: int, *, live_only: bool = False) -> list[Asset]:
    stmt = select(Asset).where(Asset.parent_asset_id == asset_id, Asset.is_component.is_(True)).order_by(Asset.code)
    if live_only:
        stmt = stmt.where(Asset.disposed_on.is_(None))
    return list(db.scalars(stmt))


def policy_in_force(db: Session, asset_class_id: int, on: dt.date) -> ComponentPolicy | None:
    """The latest policy that has started by `on`. A later entry for the same start date replaces an earlier one."""
    return db.scalars(select(ComponentPolicy).where(
        ComponentPolicy.asset_class_id == asset_class_id, ComponentPolicy.effective_from <= on)
        .order_by(ComponentPolicy.effective_from.desc(), ComponentPolicy.id.desc()).limit(1)).first()


def latest_assessment(db: Session, asset_id: int) -> ComponentAssessment | None:
    return db.scalars(select(ComponentAssessment).where(ComponentAssessment.asset_id == asset_id)
                      .order_by(ComponentAssessment.id.desc()).limit(1)).first()


def history(db: Session, asset_id: int) -> list[ComponentAssessment]:
    return list(db.scalars(select(ComponentAssessment).where(ComponentAssessment.asset_id == asset_id)
                           .order_by(ComponentAssessment.id)))


def evaluate(db: Session, asset: Asset, *, on: dt.date | None = None) -> ComponentCheck:
    """Where one whole asset (not a component) stands. Reads only."""
    on = on or dt.date.today()
    cls = db.get(AssetClass, asset.asset_class_id)
    main = own_cost(db, asset)
    parts = components_of(db, asset.id)
    part_costs = {p.id: own_cost(db, p) for p in parts}
    whole = main + sum((part_costs[p.id] for p in parts if p.disposed_on is None), Decimal(0))
    shares = [ComponentShare(p.id, p.code, p.description, part_costs[p.id],
                             round_money(part_costs[p.id] * 100 / whole) if whole > 0 else Decimal(0), p.disposed_on) for p in parts]
    policy = policy_in_force(db, asset.asset_class_id, on)
    if asset.disposed_on is not None:
        check = DISPOSED
    elif cls is not None and cls.is_land:
        check, policy = NOT_APPLICABLE, None
    elif asset.component_state != "not_assessed":
        check = ASSESSED
    elif policy is None:
        check = NOT_CONFIGURED
    elif whole > policy.cost_threshold:
        check = NEEDS
    else:
        check = BELOW
    last = latest_assessment(db, asset.id)
    assessed_cost = last.whole_cost if last is not None and asset.component_state != "not_assessed" else None
    return ComponentCheck(
        asset=asset, class_code=cls.code if cls else "?", main_part_cost=main, whole_cost=whole, policy=policy, check=check,
        components=shares, assessed_cost=assessed_cost,
        cost_changed_since_assessment=assessed_cost is not None and assessed_cost != whole)


def entity_checks(db: Session, entity_id: int, *, on: dt.date | None = None) -> list[ComponentCheck]:
    assets = db.scalars(select(Asset).where(Asset.entity_id == entity_id, Asset.is_component.is_(False)).order_by(Asset.code))
    rows = [evaluate(db, a, on=on) for a in assets]
    open_ids = {f.subject_id: f.id for f in db.scalars(select(Finding).where(
        Finding.entity_id == entity_id, Finding.finding_type == F_NOT_ASSESSED, Finding.status == "open"))}
    for row in rows:
        row.finding_id = open_ids.get(row.asset.id)
    return rows


# ------------------------------------------------------------------------------------------------ findings ----------
def sync_asset(db: Session, asset: Asset, user_id: int | None = None) -> None:
    """Raise or close this asset's component findings. For a component, its parent is checked."""
    if db.info.get(DEFER_KEY):
        return
    if asset.is_component and asset.parent_asset_id is not None:
        asset = db.get(Asset, asset.parent_asset_id)
    result = evaluate(db, asset)
    common = dict(entity_id=asset.entity_id, subject_table="asset", subject_id=asset.id)

    if result.check == NEEDS:
        threshold = result.policy.cost_threshold
        findings.raise_finding(
            db, finding_type=F_NOT_ASSESSED, severity="defect", user_id=user_id, **common,
            message=(f"{asset.code}: cost {format_inr(result.whole_cost)} is above the component threshold of "
                     f"{format_inr(threshold)} for class {result.class_code}, and its components have not been assessed "
                     "(Schedule II Part C Note 4; Ind AS 16 para 43)."),
            details={"whole_cost": str(round_money(result.whole_cost)), "threshold": str(round_money(threshold)),
                     "policy_effective_from": result.policy.effective_from.isoformat()})
    else:
        findings.resolve_finding(db, finding_type=F_NOT_ASSESSED, **common)

    live = components_of(db, asset.id, live_only=True)
    if asset.disposed_on is not None and live:
        codes = ", ".join(p.code for p in live)
        findings.raise_finding(
            db, finding_type=F_NOT_DISPOSED, severity="warning", user_id=user_id, **common,
            message=f"{asset.code} was disposed of, but its component(s) {codes} are still in the register. "
                    "Record their disposal too, or confirm they were kept.", details={"components": [p.code for p in live]})
    else:
        findings.resolve_finding(db, finding_type=F_NOT_DISPOSED, **common)

    differing = [p.code for p in live if asset.disposed_on is None
                 and (p.acquired_on, p.put_to_use_on) != (asset.acquired_on, asset.put_to_use_on)]
    if differing:
        findings.raise_finding(
            db, finding_type=F_DATES_DIFFER, severity="warning", user_id=user_id, **common,
            message=f"{asset.code}: the acquisition or put-to-use date differs for component(s) {', '.join(differing)}. "
                    "If a date was corrected on one part, correct the others too (it affects the 180-day test).",
            details={"components": differing})
    else:
        findings.resolve_finding(db, finding_type=F_DATES_DIFFER, **common)


def sync_entity(db: Session, entity_id: int, user_id: int | None = None, *, asset_class_id: int | None = None) -> int:
    """Re-check every whole asset (of one class, if given). Returns how many were checked."""
    stmt = select(Asset).where(Asset.entity_id == entity_id, Asset.is_component.is_(False)).order_by(Asset.id)
    if asset_class_id is not None:
        stmt = stmt.where(Asset.asset_class_id == asset_class_id)
    assets = list(db.scalars(stmt))
    for asset in assets:
        sync_asset(db, asset, user_id)
    return len(assets)


# ------------------------------------------------------------------------------------------------ writing ------------
def set_policy(
    db: Session, user_id: int | None, *, entity_id: int, asset_class_id: int, effective_from: dt.date, cost_threshold: Decimal,
    part_pct_guidance: Decimal | None = None, note: str | None = None,
) -> ComponentPolicy:
    cls = db.get(AssetClass, asset_class_id)
    if cls is None or cls.entity_id != entity_id:
        raise ServiceError(422, f"Asset class {asset_class_id} does not exist for entity {entity_id}")
    if cls.is_land:
        raise ServiceError(422, f"Class {cls.code} is freehold land, which is not depreciated: it takes no component threshold")
    policy = ComponentPolicy(
        entity_id=entity_id, asset_class_id=asset_class_id, effective_from=effective_from, cost_threshold=cost_threshold,
        part_pct_guidance=part_pct_guidance, note=(note or "").strip() or None, created_by=user_id)
    db.add(policy)
    db.flush()
    sync_entity(db, entity_id, user_id, asset_class_id=asset_class_id)
    db.refresh(policy)
    return policy


def list_policies(db: Session, entity_id: int) -> list[ComponentPolicy]:
    return list(db.scalars(select(ComponentPolicy).where(ComponentPolicy.entity_id == entity_id)
                           .order_by(ComponentPolicy.asset_class_id, ComponentPolicy.effective_from, ComponentPolicy.id)))


def record_history(db: Session, user_id: int | None, asset: Asset, state: str, basis: str | None) -> ComponentAssessment:
    result = evaluate(db, asset)
    row = ComponentAssessment(
        entity_id=asset.entity_id, asset_id=asset.id, state=state, basis_text=basis, assessed_on=dt.date.today(),
        whole_cost=result.whole_cost, cost_threshold=result.policy.cost_threshold if result.policy else None, created_by=user_id)
    db.add(row)
    db.flush()
    db.refresh(row)
    return row


def assess(db: Session, user_id: int | None, asset: Asset, *, state: str, basis: str | None) -> ComponentAssessment:
    """Record a person's decision about an asset's components."""
    basis = (basis or "").strip() or None
    if asset.is_component:
        raise ServiceError(422, f"{asset.code} is itself a component: assess the whole asset it belongs to")
    if asset.disposed_on is not None:
        raise ServiceError(409, f"{asset.code} was disposed of on {asset.disposed_on}; there is nothing left to assess")
    if db.get(AssetClass, asset.asset_class_id).is_land:
        raise ServiceError(422, f"{asset.code} is freehold land, which is not depreciated: there is nothing to assess")
    live = components_of(db, asset.id, live_only=True)

    if state == "componentised":
        if not live:
            raise ServiceError(422, "An asset can be marked componentised only when its components are listed. List them when "
                                    "the asset is first entered, or split them out of it ('Split into components').")
    elif live:
        raise ServiceError(409, f"{asset.code} has components ({', '.join(p.code for p in live)}), so it is componentised")
    if state == "assessed_not_significant" and len(basis or "") < MIN_BASIS_LENGTH:
        raise ServiceError(422, "'Assessed, not significant' needs a written basis of at least 10 characters: say what was "
                                "considered and why no part needs separate depreciation")
    if state == "not_assessed":
        if asset.component_state == "not_assessed":
            raise ServiceError(409, f"{asset.code} is already 'not assessed'")
        if len(basis or "") < MIN_BASIS_LENGTH:
            raise ServiceError(422, "Withdrawing an assessment needs a reason of at least 10 characters")

    asset.component_state = state
    asset.component_basis = None if state == "not_assessed" else basis
    db.flush()
    row = record_history(db, user_id, asset, state, basis)
    sync_asset(db, asset, user_id)
    db.refresh(asset)
    return row
