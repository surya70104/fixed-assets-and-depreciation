"""Shapes of the tax block answers. Amounts are Decimals sent as strings, to the paisa."""
from __future__ import annotations

import datetime as dt
from decimal import Decimal

from pydantic import BaseModel, ConfigDict

from app.schemas_assets import Amount, BlockOut


class BlockComputeIn(BaseModel):
    """Only for a block with no prior-year block (a cut-over): correct the opening figures while computing."""

    opening_wdv: Amount | None = None
    additional_dep_brought_forward: Amount | None = None


class AdditionLineOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    asset_id: int
    asset_code: str
    kind: str
    event_id: int | None
    cost: Decimal
    acquired_on: dt.date | None
    put_to_use_on: dt.date
    days_in_use: int  # from the put-to-use date to 31 March, both days counted
    bucket: str  # full (180 days or more) | half (fewer) | outside_year
    additional_eligible: bool
    additional_current: Decimal
    additional_deferred: Decimal


class DeductionLineOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    asset_id: int
    asset_code: str
    event_id: int | None
    occurred_on: dt.date
    consideration: Decimal


class FiguresOut(BaseModel):
    """The block, line by line, in the order the specification's table is read."""

    model_config = ConfigDict(from_attributes=True)
    rate_pct: Decimal
    opening_wdv: Decimal
    additions_full: Decimal
    additions_half: Decimal
    consideration_total: Decimal
    deductions: Decimal
    excess_consideration: Decimal
    full_rate_pool: Decimal
    half_rate_pool: Decimal
    normal_depreciation_full: Decimal
    normal_depreciation_half: Decimal
    normal_depreciation: Decimal
    additional_current: Decimal
    additional_brought_forward: Decimal
    additional_claimed: Decimal
    additional_deferred: Decimal
    depreciation: Decimal
    closing_wdv: Decimal


class BlockComputeOut(BaseModel):
    block: BlockOut
    tax_year_label: str
    opening_source: str  # prior_year_closing | entered
    in_sync: bool  # do the saved figures on the block still match the current events?
    figures: FiguresOut
    additions: list[AdditionLineOut]
    deductions: list[DeductionLineOut]
    not_yet_put_to_use: list[str]
    citations: dict[str, str]
    warnings: list[str]


class BlockErrorOut(BaseModel):
    block_id: int
    block_class_code: str
    error: str


class EntityRecomputeOut(BaseModel):
    entity_id: int
    tax_year_start: int
    tax_year_label: str
    blocks: list[BlockComputeOut]
    errors: list[BlockErrorOut]
    classes_without_block: dict[str, list[str]]  # assets with tax activity this year whose block has not been created
    assets_without_block_class: list[str]
