"""Asset classes, asset registration (including cut-over opening balances) and the books bases of an asset."""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field, replace
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app import findings
from app.errors import ServiceError, not_found
from app.models import Asset, AssetBasis, AssetBasisRevision, AssetClass, Entity, ImpairmentIndicator
from app.rules import library as rules
from app.rules.library import INCOME_TAX_BLOCK_RATES, SCHEDULE_II, RuleNotFoundError
from app.services import basis_history, components, splits
from app.services.events import EventData, effective_events, post_event


# ------------------------------------------------------------------------------------------------ helpers -----------
def get_entity(db: Session, entity_id: int) -> Entity:
    entity = db.get(Entity, entity_id)
    if entity is None:
        raise not_found("Entity", entity_id)
    return entity


def get_asset(db: Session, asset_id: int) -> Asset:
    asset = db.get(Asset, asset_id)
    if asset is None:
        raise not_found("Asset", asset_id)
    return asset


def _check_rule_code(db: Session, set_code: str, class_code: str | None, label: str) -> None:
    """A code that points into the rule library must exist there (checked as on today's edition)."""
    if class_code is None:
        return
    try:
        rules.rule(db, set_code, class_code, dt.date.today())
    except RuleNotFoundError:
        raise ServiceError(422, f"{label} {class_code!r} is not in the rule library ({set_code})") from None


def _flush(db: Session, message: str) -> None:
    try:
        db.flush()
    except IntegrityError as exc:
        raise ServiceError(409, f"{message}: {exc.orig}") from None


# ------------------------------------------------------------------------------------------------ classes -----------
def create_asset_class(
    db: Session, user_id: int | None, *, entity_id: int, code: str, name: str, asset_category: str,
    schedule_ii_class_code: str | None, block_class_code: str | None, is_immovable: bool = False, is_land: bool = False,
) -> AssetClass:
    get_entity(db, entity_id)
    if is_land:
        if asset_category != "ppe":
            raise ServiceError(422, "Freehold land is property, plant and equipment (a lease of land is a right-of-use asset)")
        if schedule_ii_class_code or block_class_code:
            raise ServiceError(422, "Freehold land has no Schedule II life and no income-tax block: leave both empty")
        is_immovable = True
    _check_rule_code(db, SCHEDULE_II, schedule_ii_class_code, "Schedule II class")
    _check_rule_code(db, INCOME_TAX_BLOCK_RATES, block_class_code, "Block class")
    cls = AssetClass(
        entity_id=entity_id, code=code, name=name, asset_category=asset_category,
        schedule_ii_class_code=schedule_ii_class_code, block_class_code=block_class_code, is_immovable=is_immovable,
        is_land=is_land,
    )
    db.add(cls)
    _flush(db, f"Asset class {code!r} could not be created (is the code already used for this entity?)")
    return cls


# ------------------------------------------------------------------------------------------------ bases -------------
@dataclass
class BasisData:
    basis: str
    method: str
    useful_life_years: Decimal | None = None
    life_justification: str | None = None
    residual: Decimal = Decimal("0")
    residual_justification: str | None = None
    start_on: dt.date | None = None
    life_source: str | None = None  # only "regulator_notified" is honoured; otherwise it is worked out
    change_type: str | None = None  # 'estimate' or 'correction': needed to change method/life/residual of an asset in use
    effective_from: dt.date | None = None  # estimate: the date the new estimate applies from
    change_reason: str | None = None


def upsert_basis(db: Session, user_id: int | None, asset: Asset, data: BasisData) -> AssetBasis:
    if data.life_source not in (None, "regulator_notified"):
        raise ServiceError(422, "life_source can only be set to 'regulator_notified'; otherwise it is worked out "
                                "by comparing the life with Schedule II")
    if db.get(AssetClass, asset.asset_class_id).is_land:
        if data.method != "not_depreciated":
            raise ServiceError(422, f"{asset.code} is freehold land, which is never depreciated: use the 'not_depreciated' method")
        if data.useful_life_years is not None or data.residual != 0 or data.start_on is not None or data.life_source:
            raise ServiceError(422, "Land that is not depreciated has no useful life, residual value or depreciation start date")
    elif data.method == "not_depreciated":
        raise ServiceError(422, "Only an asset in a freehold land class can be left undepreciated")
    basis = db.scalars(select(AssetBasis).where(AssetBasis.asset_id == asset.id, AssetBasis.basis == data.basis)).first()
    revision = _plan_revision(db, user_id, asset, basis, data)
    splits.guard_basis(db, asset, is_new=basis is None, change_type=revision.kind if revision else None,
                       effective_from=revision.effective_from if revision else None)
    if basis is None:
        basis = AssetBasis(entity_id=asset.entity_id, asset_id=asset.id, basis=data.basis, method=data.method, created_by=user_id)
        db.add(basis)
    basis.method = data.method
    basis.useful_life_years = data.useful_life_years
    basis.life_justification = data.life_justification
    basis.residual = data.residual
    basis.residual_justification = data.residual_justification
    basis.start_on = data.start_on
    basis.life_source = "regulator_notified" if data.life_source == "regulator_notified" else "custom"
    _flush(db, "The basis could not be saved")
    if revision is not None:
        db.add(revision)
        _flush(db, "The change could not be recorded")
        _check_books_still_work(db, asset, basis, data)
    outcome = findings.evaluate_basis(db, asset, basis, user_id)
    basis.life_source = outcome["life_source"]
    db.flush()
    db.refresh(basis)
    return basis


def _plan_revision(
    db: Session, user_id: int | None, asset: Asset, basis: AssetBasis | None, data: BasisData,
) -> AssetBasisRevision | None:
    """Changing how an asset in use is depreciated must say what it is: a change in estimate (applies from a date; earlier
    years stay) or the correction of a mistake (earlier years are recalculated). Returns the history row to keep."""
    asked = data.change_type is not None or data.effective_from is not None or (data.change_reason or "").strip()
    if basis is None:
        if asked:
            raise ServiceError(422, "A new basis is not a change: leave change_type, effective_from and change_reason empty")
        return None
    same = (basis.method == data.method and basis.residual == data.residual and basis.start_on == data.start_on
            and basis.useful_life_years == data.useful_life_years)
    if same:  # only the wording (justifications) changes: no figure can move
        if asked:
            raise ServiceError(422, "The method, life, residual and start date are unchanged, so there is no change to record")
        return None
    opening = next((e for e in effective_events(db, asset.id)
                    if e.event_type == "opening_balance" and e.basis == basis.basis), None)
    began = opening.occurred_on if opening else (basis.start_on or asset.available_for_use_on or asset.put_to_use_on)
    if began is None:  # not in use yet: nothing has been depreciated, so nothing can be rewritten
        if asked:
            raise ServiceError(422, "The asset is not in use yet, so just save the new values")
        return None
    if data.change_type not in ("estimate", "correction"):
        raise ServiceError(422, "This asset is already in use. Say whether this is a change in estimate (change_type "
                                "'estimate', applies from a date, earlier years stay as they were) or the correction of a "
                                "mistake (change_type 'correction', earlier years are recalculated)")
    reason = (data.change_reason or "").strip()
    if len(reason) < 10:
        raise ServiceError(422, "Give the reason for the change, in at least 10 characters")
    history = basis_history.timeline(db, basis)
    if data.change_type == "estimate":
        on = data.effective_from
        if on is None:
            raise ServiceError(422, "A change in estimate needs the date it applies from")
        if data.start_on != basis.start_on:
            raise ServiceError(422, "The depreciation start date is a fact, not an estimate: change it as a correction")
        if on <= began:
            raise ServiceError(422, f"The new estimate must apply from a date after {began}, when depreciation began. If the "
                                    "value was wrong from the start, record it as a correction")
        if history.last_effective_from and on <= history.last_effective_from:
            raise ServiceError(422, f"A change in estimate already applies from {history.last_effective_from}: the next one "
                                    "must be later (or correct that one)")
        if on > dt.date.today():
            raise ServiceError(422, "A change in estimate cannot be dated in the future")
        if asset.disposed_on and on > asset.disposed_on:
            raise ServiceError(422, f"The asset was disposed of on {asset.disposed_on}")
    elif data.effective_from is not None:
        raise ServiceError(422, "A correction has no effective date: it replaces the values that were wrong")
    return AssetBasisRevision(
        entity_id=asset.entity_id, asset_id=asset.id, asset_basis_id=basis.id, kind=data.change_type,
        effective_from=data.effective_from, previous_method=basis.method, previous_useful_life_years=basis.useful_life_years,
        previous_residual=basis.residual, previous_start_on=basis.start_on, method=data.method,
        useful_life_years=data.useful_life_years, residual=data.residual, start_on=data.start_on, reason=reason,
        created_by=user_id)


def _check_books_still_work(db: Session, asset: Asset, basis: AssetBasis, data: BasisData) -> None:
    """A change that would leave the books impossible to work out is refused (the whole save is rolled back)."""
    from app.engines.book_depreciation import fy_year_of
    from app.services.book_depreciation import compute_asset

    month = get_entity(db, asset.entity_id).financial_year_start_month
    dates = [e.occurred_on for e in effective_events(db, asset.id)] + [data.effective_from or dt.date.today(), dt.date.today()]
    compute_asset(db, asset, fy_year_of(max(dates), month), basis=basis.basis)


# ------------------------------------------------------------------------------------------------ assets -----------
@dataclass
class OpeningBalanceData:
    basis: str
    occurred_on: dt.date
    amount: Decimal
    accumulated_depreciation: Decimal
    evidence: str | None = None


@dataclass
class ComponentOpeningData:
    basis: str
    amount: Decimal
    accumulated_depreciation: Decimal


@dataclass
class ComponentData:
    """One significant part entered together with its asset. Dates, class, block, shift and location come from the asset."""

    code: str
    description: str
    cost: Decimal
    bases: list[BasisData] = field(default_factory=list)
    opening_balances: list[ComponentOpeningData] = field(default_factory=list)


@dataclass
class AssetData:
    entity_id: int
    code: str
    description: str
    asset_class_id: int
    cost: Decimal = Decimal("0")
    quantity: Decimal | None = None  # None = not recorded: CARO 3(i)(a) lists it
    location: str | None = None
    invoice_ref: str | None = None
    acquired_on: dt.date | None = None
    put_to_use_on: dt.date | None = None
    available_for_use_on: dt.date | None = None
    disposed_on: dt.date | None = None
    shift_type: str = "single"
    is_additional_dep_eligible: bool = False
    schedule_ii_class_code: str | None = None
    block_class_code: str | None = None
    business_use_pct: Decimal = Decimal("100")
    parent_asset_id: int | None = None
    is_component: bool = False
    bases: list[BasisData] = field(default_factory=list)
    opening_balances: list[OpeningBalanceData] = field(default_factory=list)
    component_state: str | None = None  # None = work it out: componentised when parts are given, else not_assessed
    component_basis: str | None = None
    components: list[ComponentData] = field(default_factory=list)  # `cost` is then the WHOLE asset; the parts come out of it


# ------------------------------------------------------------------------------------------------ component split ---
def _split(data: AssetData) -> tuple[AssetData, list[AssetData]]:
    """Take each component's cost (and opening balances) out of the whole asset. Returns (main part, component rows)."""
    parts = data.components
    codes = [data.code] + [p.code for p in parts]
    if len(set(codes)) != len(codes):
        raise ServiceError(422, "The asset and each of its components need different codes")
    if any(p.cost <= 0 for p in parts):
        raise ServiceError(422, "Each component needs a cost above zero")
    parts_cost = sum((p.cost for p in parts), Decimal(0))
    if parts_cost >= data.cost:
        raise ServiceError(422, f"The components cost {parts_cost} in total, which must be LESS than the whole asset's cost "
                                f"{data.cost}: the main part keeps the rest")
    wanted_bases = {b.basis for b in data.bases}
    openings = {o.basis: o for o in data.opening_balances}
    for part in parts:
        if {b.basis for b in part.bases} != wanted_bases or len(part.bases) != len(wanted_bases):
            raise ServiceError(422, f"Component {part.code!r} needs one entry for each books basis of the asset: "
                                    f"{sorted(wanted_bases)}")
        given = [o.basis for o in part.opening_balances]
        if set(given) != set(openings) or len(given) != len(openings):
            raise ServiceError(422, f"Component {part.code!r}: give an opening balance for exactly the bases the asset has one "
                                    f"for: {sorted(openings)}" if openings else
                               f"Component {part.code!r}: a new asset's components take no opening balances")
        for o in part.opening_balances:
            if o.accumulated_depreciation > o.amount:
                raise ServiceError(422, f"Component {part.code!r}, {o.basis}: accumulated depreciation exceeds its cost")

    main_openings: list[OpeningBalanceData] = []
    for basis, whole in openings.items():
        amount = sum((o.amount for p in parts for o in p.opening_balances if o.basis == basis), Decimal(0))
        accumulated = sum((o.accumulated_depreciation for p in parts for o in p.opening_balances if o.basis == basis), Decimal(0))
        left, left_acc = whole.amount - amount, whole.accumulated_depreciation - accumulated
        if left <= 0 or left_acc < 0 or left_acc > left:
            raise ServiceError(422, f"{basis}: the components take {amount} of cost and {accumulated} of accumulated depreciation "
                                    f"out of {whole.amount} and {whole.accumulated_depreciation}, which does not leave a valid "
                                    "main part")
        main_openings.append(replace(whole, amount=left, accumulated_depreciation=left_acc))

    main = replace(data, cost=data.cost - parts_cost, opening_balances=main_openings, components=[],
                   component_state="componentised")
    rows = [replace(
        data, code=part.code, description=part.description, cost=part.cost, bases=part.bases, components=[],
        component_state=None, component_basis=None, is_component=True,
        opening_balances=[replace(openings[o.basis], amount=o.amount, accumulated_depreciation=o.accumulated_depreciation)
                          for o in part.opening_balances]) for part in parts]
    return main, rows


def _check_component_state(data: AssetData) -> None:
    if data.components:
        if data.component_state not in (None, "componentised"):
            raise ServiceError(422, "An asset entered with components is componentised")
    elif data.component_state == "componentised":
        raise ServiceError(422, "A componentised asset needs its components listed")
    elif data.component_state == "assessed_not_significant" and len((data.component_basis or "").strip()) < 10:
        raise ServiceError(422, "'Assessed, not significant' needs a written basis of at least 10 characters")


def register_asset(db: Session, user_id: int | None, data: AssetData) -> Asset:
    """Register one asset, with its components if any, as one piece of work."""
    if data.is_component:
        raise ServiceError(422, "A component is registered together with its asset (send `components` when the asset is first "
                                "entered). Adding one to an existing asset would count its cost twice.")
    land_class = db.get(AssetClass, data.asset_class_id)
    if land_class is not None and land_class.is_land and (data.components or data.component_state not in (None, "not_assessed")):
        raise ServiceError(422, "Freehold land is not depreciated, so it has no components to assess")
    _check_component_state(data)
    if data.components:
        main, rows = _split(data)
    else:
        main, rows = data, []

    db.info[components.DEFER_KEY] = True  # check the findings once, when the asset and all its parts exist
    try:
        asset = _register_one(db, user_id, main)
        for row in rows:
            _register_one(db, user_id, replace(row, parent_asset_id=asset.id))
    finally:
        db.info.pop(components.DEFER_KEY, None)

    if asset.component_state != "not_assessed":
        components.record_history(db, user_id, asset, asset.component_state, asset.component_basis)
    components.sync_asset(db, asset, user_id)
    from app.services import revaluation, titles  # an asset added to a class changes both answers
    titles.sync_asset(db, asset, user_id)
    revaluation.sync_class(db, asset.entity_id, asset.asset_class_id, user_id)
    db.refresh(asset)
    return asset


def _register_one(db: Session, user_id: int | None, data: AssetData) -> Asset:
    get_entity(db, data.entity_id)
    cls = db.get(AssetClass, data.asset_class_id)
    if cls is None or cls.entity_id != data.entity_id:
        raise ServiceError(422, f"Asset class {data.asset_class_id} does not exist for entity {data.entity_id}")
    if data.parent_asset_id is not None:
        parent = db.get(Asset, data.parent_asset_id)
        if parent is None or parent.entity_id != data.entity_id:
            raise ServiceError(422, f"Parent asset {data.parent_asset_id} does not exist for entity {data.entity_id}")
    if data.is_component and data.parent_asset_id is None:
        raise ServiceError(422, "A component needs a parent_asset_id")

    if cls.is_land:
        if data.components or data.is_component or data.component_state not in (None, "not_assessed"):
            raise ServiceError(422, "Freehold land is not depreciated, so it has no components to assess")
        if data.schedule_ii_class_code or data.block_class_code or data.is_additional_dep_eligible or data.shift_type != "single":
            raise ServiceError(422, "Freehold land has no Schedule II line, tax block, additional depreciation or shift working")

    schedule_ii = data.schedule_ii_class_code or cls.schedule_ii_class_code
    block_class = data.block_class_code or cls.block_class_code
    _check_rule_code(db, SCHEDULE_II, schedule_ii, "Schedule II class")
    _check_rule_code(db, INCOME_TAX_BLOCK_RATES, block_class, "Block class")

    bases_seen = {b.basis for b in data.bases}
    if len(bases_seen) != len(data.bases):
        raise ServiceError(422, "Each basis (schedule_ii, ind_as) may be given only once")
    openings_seen = {o.basis for o in data.opening_balances}
    if len(openings_seen) != len(data.opening_balances):
        raise ServiceError(422, "Each basis may have only one opening balance")

    # Dates: a cut-over asset keeps its historical dates as attributes; a new asset gets them from its events.
    cut_over = bool(data.opening_balances)
    asset = Asset(
        entity_id=data.entity_id, code=data.code, description=data.description, asset_class_id=cls.id,
        asset_category=cls.asset_category, location=data.location, quantity=data.quantity, invoice_ref=data.invoice_ref,
        cost=data.cost, shift_type=data.shift_type, is_additional_dep_eligible=data.is_additional_dep_eligible,
        schedule_ii_class_code=schedule_ii, block_class_code=block_class, business_use_pct=data.business_use_pct,
        parent_asset_id=data.parent_asset_id, is_component=data.is_component, created_by=user_id,
        component_state=data.component_state or "not_assessed",
        component_basis=(data.component_basis or "").strip() or None if data.component_state not in (None, "not_assessed") else None,
        acquired_on=data.acquired_on if cut_over else None,
        put_to_use_on=data.put_to_use_on if cut_over else None,
        available_for_use_on=(data.available_for_use_on or data.put_to_use_on) if cut_over else None,
        disposed_on=data.disposed_on if cut_over else None,
    )
    if cut_over and data.acquired_on and data.put_to_use_on and data.put_to_use_on < data.acquired_on:
        raise ServiceError(422, "The put-to-use date cannot be before the acquisition date")
    db.add(asset)
    _flush(db, f"Asset {data.code!r} could not be created (is the code already used for this entity?)")

    for opening in data.opening_balances:
        post_event(db, user_id, asset, EventData(
            event_type="opening_balance", occurred_on=opening.occurred_on, basis=opening.basis, amount=opening.amount,
            accumulated_depreciation=opening.accumulated_depreciation, evidence=opening.evidence))
    if not cut_over:
        if data.acquired_on:
            post_event(db, user_id, asset, EventData(event_type="acquire", occurred_on=data.acquired_on, amount=data.cost))
        if data.put_to_use_on:
            post_event(db, user_id, asset, EventData(
                event_type="commission", occurred_on=data.put_to_use_on, available_for_use_on=data.available_for_use_on))
        if data.disposed_on:
            raise ServiceError(422, "Register the asset first, then record the disposal as a 'dispose' event")
    for basis_data in data.bases:
        upsert_basis(db, user_id, asset, basis_data)
    db.refresh(asset)
    return asset


def set_particulars(db: Session, user_id: int | None, asset: Asset, *, quantity: Decimal | None, location: str | None) -> Asset:
    where = (location or "").strip() or None
    if quantity is None and where is None:
        raise ServiceError(422, "Give a quantity or a location")
    if where is not None:
        if (asset.location or "").strip() and asset.location.strip() != where:
            raise ServiceError(409, f"{asset.code} is already recorded at {asset.location}. To move it, record a transfer, which "
                                    "keeps the history")
        asset.location = where
    if quantity is not None:
        asset.quantity = quantity
    db.flush()
    db.refresh(asset)
    return asset


# The app's own list of categories, for sorting what a person observed. It is not a quotation from any standard.
EXTERNAL_INDICATORS = ("market_value_decline", "adverse_environment", "interest_rates", "other_external")


def indicator_source(category: str) -> str:
    return "external" if category in EXTERNAL_INDICATORS else "internal"


def indicators_of(db: Session, asset_id: int) -> list[ImpairmentIndicator]:
    return list(db.scalars(select(ImpairmentIndicator).where(ImpairmentIndicator.asset_id == asset_id)
                           .order_by(ImpairmentIndicator.identified_on, ImpairmentIndicator.id)))


def record_indicator(db: Session, user_id: int | None, asset: Asset, *, identified_on: dt.date, category: str,
                     description: str) -> ImpairmentIndicator:
    """Log a sign that an asset may be impaired. The app records it; it does not estimate any recoverable amount and does
    not decide whether there is an impairment."""
    text = (description or "").strip()
    if len(text) < 10:
        raise ServiceError(422, "Describe what was observed, in at least 10 characters")
    if identified_on > dt.date.today():
        raise ServiceError(422, "The date cannot be in the future")
    if asset.acquired_on and identified_on < asset.acquired_on:
        raise ServiceError(422, f"{asset.code} was only acquired on {asset.acquired_on}")
    if asset.disposed_on and identified_on > asset.disposed_on:
        raise ServiceError(422, f"{asset.code} was disposed of on {asset.disposed_on}")
    row = ImpairmentIndicator(entity_id=asset.entity_id, asset_id=asset.id, identified_on=identified_on, category=category,
                              description=text, created_by=user_id)
    db.add(row)
    db.flush()
    db.refresh(row)
    return row
