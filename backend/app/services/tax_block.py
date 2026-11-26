"""Connects the pure tax block engine to the database.

* Block rates and statutory text come from the SEALED rule library, chosen by the block's tax year - so tax year 2025 is
  computed on the 1961 Act and 1962 Rules, and 2026 on the 2025 Act and 2026 Rules, and a prior year always stays on its own
  edition.
* Additions, sales and the dates behind the 180-day test come from each asset's EFFECTIVE events (never from a stored flag).
  Correct an event, recompute the block, and the asset moves between the full-rate and half-rate pools by itself.
* A block's opening WDV and brought-forward additional depreciation come from the PRIOR year's computed closing figures when
  that block exists; otherwise from what was entered (a cut-over).
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.engines.tax_block import (
    Addition, BlockInput, BlockResult, Deduction, TaxEngineError, TaxParams, compute_block, tax_year_bounds,
)
from app.errors import ServiceError, not_found
from app.models import Asset, AssetClass, Block, Entity
from app.rules import library as rules
from app.rules.library import INCOME_TAX_BLOCK_RATES, RuleNotFoundError
from app.services.assets import get_entity
from app.services.events import effective_events

CONCESSIONAL_CAP_PCT = Decimal(40)  # Income-tax Rules 2026, Rule 25(2); applies only to entities on the concessional regimes
EXCLUDED_FROM_ADDITIONAL = {"SHIPS"}  # ships and aircraft: excluded until a CA confirms the s.33(8)(d) wording (register Q5)
TAX_TYPES_IN_YEAR = ("acquire", "commission", "improve", "dispose")


@dataclass
class BlockOutcome:
    block: Block
    result: BlockResult
    opening_source: str  # "prior_year_closing" or "entered"
    citations: dict[str, str]
    not_yet_put_to_use: list[str]
    in_sync: bool
    warnings: list[str] = field(default_factory=list)


# ------------------------------------------------------------------------------------------------ helpers ----------
def get_block(db: Session, block_id: int) -> Block:
    block = db.get(Block, block_id)
    if block is None:
        raise not_found("Block", block_id)
    return block


def _prior_block(db: Session, block: Block) -> Block | None:
    return db.scalars(select(Block).where(
        Block.entity_id == block.entity_id, Block.block_class_code == block.block_class_code,
        Block.tax_year_start == block.tax_year_start - 1)).first()


def _opening_figures(db: Session, block: Block) -> tuple[Decimal, Decimal, str]:
    prior = _prior_block(db, block)
    if prior is None:
        return block.opening_wdv, block.additional_dep_brought_forward, "entered"
    if prior.closing_wdv is None:
        raise ServiceError(409, f"Compute the {prior.tax_year_start}-{str(prior.tax_year_start + 1)[-2:]} block of "
                                f"{block.block_class_code} first: this year's opening WDV is that year's closing WDV")
    return prior.closing_wdv, prior.additional_dep_deferred, "prior_year_closing"


def _params(db: Session, block: Block, entity: Entity) -> tuple[TaxParams, dict[str, str], rules.RuleVersion]:
    ref = rules.tax_year_reference_date(block.tax_year_start)
    try:
        rate = rules.rule(db, INCOME_TAX_BLOCK_RATES, block.block_class_code, ref)
        version = rules.version_on(db, INCOME_TAX_BLOCK_RATES, ref)
        half = rules.provision(db, "HALF_RATE_180_DAYS", ref)
        extra = rules.provision(db, "ADDITIONAL_DEPRECIATION", ref)
        wdv = rules.provision(db, "BLOCK_WDV", ref)
        gain = rules.provision(db, "CAPITAL_GAIN_BLOCK_CEASES", ref)
    except RuleNotFoundError as exc:
        raise ServiceError(422, f"The rule library cannot supply this tax year: {exc}") from None
    short = extra.conditions.get("short_use") or {}
    params = TaxParams(
        tax_year_start=block.tax_year_start, rate_pct=rate.rate_pct,
        days_threshold=int(half.conditions["days_threshold"]), half_rate_factor=half.rate_pct / Decimal(100),
        additional_pct=extra.rate_pct,
        short_use_year1_pct=Decimal(str(short["year_of_acquisition_pct"])) if short else None,
        short_use_deferred_pct=Decimal(str(short["following_year_pct"])) if short else None,
        max_rate_pct=CONCESSIONAL_CAP_PCT if entity.tax_regime == "concessional" else None,
    )
    citations = {
        "rate": f"{rate.citation}, {rate.appendix_ref}" if rate.appendix_ref else rate.citation,
        "rate_edition": rate.version_label,
        "block_wdv": wdv.citation,
        "half_rate_180_days": half.citation,
        "additional_depreciation": extra.citation,
        "capital_gain_block_ceases": gain.citation,
        "provisions_edition": wdv.version_label,
    }
    return params, citations, version


def _block_input(db: Session, block: Block, entity: Entity, opening: Decimal, brought_forward: Decimal) -> tuple[BlockInput, list[str]]:
    start, end = tax_year_bounds(block.tax_year_start)
    additions: list[Addition] = []
    deductions: list[Deduction] = []
    warnings: list[str] = []
    not_in_use: list[str] = []
    assets = db.scalars(select(Asset).where(Asset.entity_id == block.entity_id, Asset.block_class_code == block.block_class_code)
                        .order_by(Asset.code))
    for asset in assets:
        events = effective_events(db, asset.id)
        acquire = next((e for e in events if e.event_type == "acquire"), None)
        commission = next((e for e in events if e.event_type == "commission"), None)
        dispose = next((e for e in events if e.event_type == "dispose"), None)
        active = False
        eligible = asset.is_additional_dep_eligible and asset.asset_category == "ppe"
        if eligible and block.block_class_code in EXCLUDED_FROM_ADDITIONAL:
            eligible = False
            warnings.append(f"ADDITIONAL_DEPRECIATION_EXCLUDED_CLASS:{asset.code}")

        if acquire and commission:
            put = commission.occurred_on  # the TAX date: when the asset was actually put to use
            if start <= put <= end:
                cost = max(Decimal(0), acquire.amount + acquire.tax_adjustment)  # actual cost: after GST credit etc.
                additions.append(Addition(asset.id, asset.code, "acquire", cost, put, acquire.occurred_on, eligible, acquire.id))
                active = True
        elif acquire and acquire.occurred_on <= end:
            not_in_use.append(asset.code)
            warnings.append(f"ASSET_NOT_YET_PUT_TO_USE:{asset.code}")

        for event in events:
            if event.event_type == "improve" and start <= event.occurred_on <= end:
                cost = max(Decimal(0), event.amount + event.tax_adjustment)
                additions.append(Addition(asset.id, asset.code, "improve", cost, event.occurred_on, None, False, event.id))
                active = True
            elif event.event_type == "transfer" and start <= event.occurred_on <= end:
                warnings.append(f"EVENT_NOT_MODELLED:transfer:{asset.code}")
        if dispose and start <= dispose.occurred_on <= end:
            deductions.append(Deduction(asset.id, asset.code, dispose.occurred_on, dispose.consideration, dispose.id))
            active = True
        if active and asset.business_use_pct < 100:
            warnings.append(f"PARTIAL_BUSINESS_USE_NOT_APPLIED:{asset.code}")  # section 33(3)(b): needs a CA's proportion
    return BlockInput(opening, brought_forward, tuple(additions), tuple(deductions), tuple(warnings)), not_in_use


def _in_sync(block: Block, result: BlockResult) -> bool:
    return (block.closing_wdv is not None and block.depreciation is not None
            and block.opening_wdv == result.opening_wdv and block.additions_full == result.additions_full
            and block.additions_half == result.additions_half and block.deductions == result.deductions
            and block.additional_dep == result.additional_claimed and block.additional_dep_deferred == result.additional_deferred
            and block.additional_dep_brought_forward == result.additional_brought_forward
            and block.depreciation == result.depreciation and block.closing_wdv == result.closing_wdv
            and block.rate_pct == result.rate_pct)


# ------------------------------------------------------------------------------------------------ one block ---------
def evaluate_block(db: Session, block: Block) -> BlockOutcome:
    """Compute a block from the current events WITHOUT saving it, and say whether the saved figures still match."""
    entity = get_entity(db, block.entity_id)
    params, citations, _version = _params(db, block, entity)
    opening, brought_forward, source = _opening_figures(db, block)
    inputs, not_in_use = _block_input(db, block, entity, opening, brought_forward)
    try:
        result = compute_block(params, inputs)
    except TaxEngineError as exc:
        raise ServiceError(422, f"Block {block.block_class_code} {result_label(block)}: {exc}") from None
    warnings = list(result.warnings)
    if entity.tax_regime == "concessional" and result.additional_claimed > 0:
        warnings.append("CONCESSIONAL_REGIME_ADDITIONAL_DEPRECIATION_UNCONFIRMED")  # register N20
    return BlockOutcome(block, result, source, citations, not_in_use, _in_sync(block, result), warnings)


def result_label(block: Block) -> str:
    return f"{block.tax_year_start}-{str(block.tax_year_start + 1)[-2:]}"


def compute_and_save(
    db: Session, block: Block, *, opening_wdv: Decimal | None = None, additional_dep_brought_forward: Decimal | None = None,
) -> BlockOutcome:
    """(Re)compute a block from the current events and save the figures on it."""
    if opening_wdv is not None or additional_dep_brought_forward is not None:
        if _prior_block(db, block) is not None:
            raise ServiceError(409, "This block's opening figures come from the prior year's closing figures and cannot be overridden")
        if opening_wdv is not None:
            block.opening_wdv = opening_wdv
        if additional_dep_brought_forward is not None:
            block.additional_dep_brought_forward = additional_dep_brought_forward
        db.flush()

    outcome = evaluate_block(db, block)
    r = outcome.result
    _, _, version = _params(db, block, get_entity(db, block.entity_id))
    block.rate_pct = r.rate_pct
    block.rule_version_id = version.id
    block.opening_wdv = r.opening_wdv
    block.additional_dep_brought_forward = r.additional_brought_forward
    block.additions_full = r.additions_full
    block.additions_half = r.additions_half
    block.deductions = r.deductions
    block.additional_dep = r.additional_claimed
    block.additional_dep_deferred = r.additional_deferred
    block.depreciation = r.depreciation
    block.closing_wdv = r.closing_wdv
    db.flush()
    db.refresh(block)
    outcome.in_sync = True
    return outcome


# ------------------------------------------------------------------------------------------------ whole entity ------
@dataclass
class EntityRecompute:
    tax_year_start: int
    outcomes: list[BlockOutcome]
    errors: list[tuple[Block, str]]
    classes_without_block: dict[str, list[str]]
    assets_without_block_class: list[str]


def recompute_entity_year(db: Session, entity_id: int, tax_year_start: int) -> EntityRecompute:
    get_entity(db, entity_id)
    blocks = list(db.scalars(select(Block).where(Block.entity_id == entity_id, Block.tax_year_start == tax_year_start)
                             .order_by(Block.block_class_code)))
    outcomes: list[BlockOutcome] = []
    errors: list[tuple[Block, str]] = []
    for block in blocks:
        try:
            with db.begin_nested():  # one failing block must not undo the others
                outcomes.append(compute_and_save(db, block))
        except ServiceError as exc:
            errors.append((block, exc.message))

    start, end = tax_year_bounds(tax_year_start)
    have = {b.block_class_code for b in blocks}
    missing: dict[str, list[str]] = {}
    unclassed: list[str] = []
    land = set(db.scalars(select(AssetClass.id).where(AssetClass.entity_id == entity_id, AssetClass.is_land)))
    for asset in db.scalars(select(Asset).where(Asset.entity_id == entity_id).order_by(Asset.code)):
        busy = any(e.event_type in TAX_TYPES_IN_YEAR and start <= e.occurred_on <= end for e in effective_events(db, asset.id))
        if not busy or asset.asset_class_id in land:  # freehold land is never in a tax block: nothing is missing
            continue
        if not asset.block_class_code:
            unclassed.append(asset.code)
        elif asset.block_class_code not in have:
            missing.setdefault(asset.block_class_code, []).append(asset.code)
    return EntityRecompute(tax_year_start, outcomes, errors, missing, unclassed)
