"""Shapes of data for the Stage 3 endpoints (assets, bases, events, blocks, findings).

Money is a Decimal with at most two decimal places and travels as a STRING in answers ("118000.00"), never a float.
"""
from __future__ import annotations

import datetime as dt
from decimal import Decimal
from typing import Annotated, Any, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator

from app.input_types import InputDate
from app.limits import MAX_AMOUNT, MAX_QUANTITY
from app.money import has_whole_paise


def _whole_paise(value: Decimal) -> Decimal:
    if not has_whole_paise(value):
        raise ValueError("an amount may have at most 2 decimal places (whole paise)")
    return value


Amount = Annotated[Decimal, Field(ge=0, le=MAX_AMOUNT), AfterValidator(_whole_paise)]  # never negative
SignedAmount = Annotated[Decimal, Field(ge=-MAX_AMOUNT, le=MAX_AMOUNT), AfterValidator(_whole_paise)]  # may be negative (e.g. a tax adjustment)

Category = Literal["ppe", "intangible", "rou"]
BasisName = Literal["schedule_ii", "ind_as"]
EventType = Literal["opening_balance", "acquire", "commission", "improve", "revalue", "impair", "transfer", "dispose"]


# ----------------------------------------------------------------------------------------------- asset classes ----
class AssetClassCreate(BaseModel):
    entity_id: int
    code: str = Field(min_length=1, max_length=40)
    name: str = Field(min_length=1)
    asset_category: Category
    schedule_ii_class_code: str | None = Field(default=None, description="A code from the Schedule II rule set, e.g. PM_GENERAL")
    block_class_code: str | None = Field(default=None, description="A code from the block-rate rule set, e.g. PM_GENERAL")
    is_immovable: bool = Field(default=False, description="Land or buildings: each asset must answer the title-deed question")
    is_land: bool = Field(default=False, description="Freehold land: never depreciated. PPE only, no Schedule II line or tax block")


class AssetClassOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    entity_id: int
    code: str
    name: str
    asset_category: str
    schedule_ii_class_code: str | None
    block_class_code: str | None
    is_immovable: bool
    is_land: bool


# ----------------------------------------------------------------------------------------------- bases ------------
class BasisIn(BaseModel):
    basis: BasisName
    method: Literal["straight_line", "written_down", "not_depreciated"] = Field(
        description="'not_depreciated' is for freehold land classes only: no useful life, residual 0")
    useful_life_years: Annotated[Decimal, Field(gt=0, le=200, decimal_places=2)] | None = None
    life_justification: str | None = None
    residual: Amount = Decimal("0")
    residual_justification: str | None = None
    start_on: InputDate | None = None
    life_source: Literal["regulator_notified"] | None = Field(
        default=None, description="Only set when a regulator or the Central Government notified the life (Schedule II Part B)")
    change_type: Literal["estimate", "correction"] | None = Field(
        default=None, description="Required to change method, life, residual or start date of an asset that is in use. "
        "'estimate' applies from effective_from and leaves earlier years alone; 'correction' recalculates earlier years")
    effective_from: InputDate | None = Field(default=None, description="estimate only")
    change_reason: str | None = None


class BasisOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    asset_id: int
    basis: str
    method: str
    useful_life_years: Decimal | None
    life_source: str
    life_justification: str | None
    residual: Decimal
    residual_justification: str | None
    start_on: dt.date | None
    version: int


# ----------------------------------------------------------------------------------------------- assets -----------
class OpeningBalanceIn(BaseModel):
    basis: BasisName
    occurred_on: InputDate = Field(description="The cut-over date (the date the client starts using this system)")
    amount: Amount = Field(description="Gross cost brought forward on this basis")
    accumulated_depreciation: Amount = Field(description="Accumulated depreciation brought forward on this basis")
    evidence: str | None = None


class ComponentOpeningIn(BaseModel):
    basis: BasisName
    amount: Amount = Field(description="This part's share of the gross cost brought forward")
    accumulated_depreciation: Amount


class ComponentIn(BaseModel):
    code: str = Field(min_length=1, max_length=60)
    description: str = Field(min_length=1)
    cost: Amount
    bases: list[BasisIn] = Field(default_factory=list, description="This part's own method, life and residual, one per basis")
    opening_balances: list[ComponentOpeningIn] = Field(default_factory=list, description="Cut-over assets only")


class AssetCreate(BaseModel):
    entity_id: int
    code: str = Field(min_length=1, max_length=60)
    description: str = Field(min_length=1)
    asset_class_id: int
    cost: Amount = Decimal("0")
    quantity: Annotated[Decimal, Field(gt=0, le=MAX_QUANTITY, decimal_places=3)] | None = Field(
        default=None, description="Leave empty if not known: it is never assumed, and CARO 3(i)(a) lists it as missing")
    location: str | None = None
    invoice_ref: str | None = None
    acquired_on: InputDate | None = None
    put_to_use_on: InputDate | None = Field(default=None, description="The date the asset was actually put to use (drives the 180-day test)")
    available_for_use_on: InputDate | None = Field(default=None, description="Books: when it was ready for use; defaults to put_to_use_on")
    disposed_on: InputDate | None = None
    shift_type: Literal["single", "double", "triple"] = "single"
    is_additional_dep_eligible: bool = False
    schedule_ii_class_code: str | None = None
    block_class_code: str | None = None
    business_use_pct: Annotated[Decimal, Field(ge=0, le=100)] = Decimal("100")
    parent_asset_id: int | None = None
    is_component: bool = False
    bases: list[BasisIn] = Field(default_factory=list)
    opening_balances: list[OpeningBalanceIn] = Field(
        default_factory=list, description="Cut-over assets: one opening balance per basis. Leave empty for a new asset.")
    component_state: Literal["not_assessed", "componentised", "assessed_not_significant"] | None = None
    component_basis: str | None = Field(default=None, description="Why no part is significant, or how the cost was split")
    components: list[ComponentIn] = Field(
        default_factory=list, description="Significant parts. `cost` is then the WHOLE asset; each part's cost comes out of it")

    @model_validator(mode="after")
    def _dates(self) -> "AssetCreate":
        if self.acquired_on and self.put_to_use_on and self.put_to_use_on < self.acquired_on:
            raise ValueError("put_to_use_on cannot be before acquired_on")
        return self


class AssetOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    entity_id: int
    code: str
    description: str
    asset_class_id: int
    asset_category: str
    location: str | None
    quantity: Decimal | None
    cost: Decimal
    invoice_ref: str | None
    acquired_on: dt.date | None
    available_for_use_on: dt.date | None
    put_to_use_on: dt.date | None
    disposed_on: dt.date | None
    shift_type: str
    is_additional_dep_eligible: bool
    schedule_ii_class_code: str | None
    block_class_code: str | None
    business_use_pct: Decimal
    parent_asset_id: int | None
    is_component: bool
    split_on: dt.date | None = None  # set on a part split out of an existing asset
    component_state: str
    component_basis: str | None
    created_by: int | None
    created_at: dt.datetime
    version: int
    bases: list[BasisOut] = []
    open_findings: int = 0


# ----------------------------------------------------------------------------------------------- particulars, splits
class ParticularsIn(BaseModel):
    """Register details that were not recorded. A location already recorded changes only through a transfer."""

    model_config = ConfigDict(extra="forbid")

    quantity: Annotated[Decimal, Field(gt=0, le=MAX_QUANTITY, decimal_places=3)] | None = None
    location: str | None = Field(default=None, max_length=300)


class SplitLifeIn(BaseModel):
    basis: BasisName
    useful_life_years: Annotated[Decimal, Field(gt=0, le=200, decimal_places=2)]
    justification: str | None = None


class SplitPartIn(BaseModel):
    code: str = Field(min_length=1, max_length=60)
    description: str = Field(min_length=1)
    cost: Amount = Field(description="This part's share of the asset's register cost")
    quantity: Annotated[Decimal, Field(gt=0, le=MAX_QUANTITY, decimal_places=3)] | None = None
    lives: list[SplitLifeIn] = Field(default_factory=list, description="Only where this part's life differs from the asset's")


class SplitIn(BaseModel):
    split_on: InputDate = Field(description="The first day of a financial year. Earlier years are not changed")
    reason: str = Field(min_length=10, description="Why the asset is split, and how the parts' cost was worked out")
    parts: list[SplitPartIn] = Field(min_length=1, max_length=50)


class SplitRowOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    parent_asset_id: int
    child_asset_id: int
    basis: str
    split_on: dt.date
    register_cost: Decimal
    cost: Decimal
    accumulated: Decimal
    reason: str


class SplitOut(BaseModel):
    asset: AssetOut
    parts: list[AssetOut]


# ----------------------------------------------------------------------------------------------- indicators -------
IndicatorCategory = Literal["market_value_decline", "adverse_environment", "interest_rates", "other_external",
                            "damage_or_obsolescence", "change_in_use", "poor_performance", "other_internal"]


class IndicatorIn(BaseModel):
    identified_on: InputDate
    category: IndicatorCategory
    description: str = Field(min_length=10, max_length=4000)


class IndicatorOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    asset_id: int
    identified_on: dt.date
    category: str
    source: str = ""  # external | internal
    description: str
    created_by: int | None
    created_at: dt.datetime


# ----------------------------------------------------------------------------------------------- events -----------
class EventCreate(BaseModel):
    event_type: EventType
    occurred_on: InputDate
    basis: BasisName | None = Field(default=None, description="Required for opening_balance only")
    available_for_use_on: InputDate | None = Field(default=None, description="commission only; books date, defaults to occurred_on")
    amount: Amount = Decimal("0")
    accumulated_depreciation: Amount | None = Field(default=None, description="opening_balance only")
    tax_adjustment: SignedAmount = Decimal("0")
    tax_adjustment_reason: str | None = None
    consideration: Amount | None = Field(default=None, description="Sale proceeds, for dispose / transfer")
    valuer: str | None = None
    valuer_registration: str | None = None
    evidence: str | None = None
    is_registered_valuer: bool | None = Field(default=None, description="revalue only (required there)")
    to_location: str | None = Field(default=None, max_length=300, description="transfer only (required there): where it moved to")
    indicator_id: int | None = Field(default=None, description="impair only: the recorded indicator that prompted it")


class EventCorrection(BaseModel):
    """Only the fields that change. Everything else is carried over from the event being replaced.
    The event type and the asset can never be changed by a correction (unknown fields are refused)."""

    model_config = ConfigDict(extra="forbid")

    correction_reason: str = Field(min_length=3, description="Why the event is being corrected (required)")
    occurred_on: InputDate | None = None
    available_for_use_on: InputDate | None = None
    amount: Amount | None = None
    accumulated_depreciation: Amount | None = None
    tax_adjustment: SignedAmount | None = None
    tax_adjustment_reason: str | None = None
    consideration: Amount | None = None
    valuer: str | None = None
    valuer_registration: str | None = None
    evidence: str | None = None
    is_registered_valuer: bool | None = None
    to_location: str | None = Field(default=None, max_length=300)
    indicator_id: int | None = None


class EventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    entity_id: int
    asset_id: int
    event_type: str
    basis: str | None
    occurred_on: dt.date
    available_for_use_on: dt.date | None
    amount: Decimal
    accumulated_depreciation: Decimal | None
    tax_adjustment: Decimal
    tax_adjustment_reason: str | None
    consideration: Decimal | None
    valuer: str | None
    valuer_registration: str | None
    evidence: str | None
    is_registered_valuer: bool | None
    from_location: str | None = None
    to_location: str | None = None
    indicator_id: int | None = None
    supersedes_event_id: int | None
    correction_reason: str | None
    created_by: int | None
    created_at: dt.datetime
    is_effective: bool = True
    superseded_by_event_id: int | None = None


# ----------------------------------------------------------------------------------------------- blocks -----------
class BlockCreate(BaseModel):
    entity_id: int
    block_class_code: str = Field(min_length=1, description="A code from the block-rate rule set, e.g. PM_GENERAL")
    tax_year_start: int = Field(ge=1990, le=2200, description="2026 means tax year 2026-27")
    opening_wdv: Amount = Decimal("0")
    additional_dep_brought_forward: Amount = Decimal("0")


class BlockPatch(BaseModel):
    opening_wdv: Amount | None = None
    additional_dep_brought_forward: Amount | None = None


class BlockOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    entity_id: int
    block_class_code: str
    tax_year_start: int
    rate_pct: Decimal
    rule_version_id: int
    opening_wdv: Decimal
    additions_full: Decimal
    additions_half: Decimal
    deductions: Decimal
    additional_dep: Decimal
    additional_dep_brought_forward: Decimal
    additional_dep_deferred: Decimal
    depreciation: Decimal | None  # TOTAL depreciation allowed = normal + additional (null until computed)
    closing_wdv: Decimal | None
    created_by: int | None
    created_at: dt.datetime
    version: int
    normal_depreciation: Decimal | None = None  # depreciation - additional_dep, filled in when computed

    @model_validator(mode="after")
    def _normal_part(self) -> "BlockOut":
        if self.depreciation is not None:
            self.normal_depreciation = self.depreciation - self.additional_dep
        return self


# ----------------------------------------------------------------------------------------------- findings ---------
class FindingOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    entity_id: int
    finding_type: str
    severity: str
    status: str
    subject_table: str
    subject_id: int
    message: str
    details: dict[str, Any] | None
    created_by: int | None
    created_at: dt.datetime
    resolved_at: dt.datetime | None
    resolution_kind: str | None = None  # fixed | explained
    resolution_note: str | None = None
    resolved_by: int | None = None
    version: int
