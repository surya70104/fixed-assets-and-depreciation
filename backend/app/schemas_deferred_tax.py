"""Shapes for the deferred tax bridge (Stage 14)."""
from __future__ import annotations

import datetime as dt
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas_depreciation import Money2


class FromObjects(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class RateIn(BaseModel):
    entity_id: int
    fy_start_year: int = Field(ge=1990, le=2200)
    rate_pct: Decimal = Field(description="Per cent, for example 25.168")
    reason: str = Field(description="Where the rate comes from")


class RateOut(FromObjects):
    id: int
    fy_start_year: int
    rate_pct: Decimal
    reason: str
    created_by: int | None
    created_at: dt.datetime


class AssetTraceOut(FromObjects):
    asset_id: int
    asset_code: str
    description: str
    class_code: str
    book_opening: Money2 | None
    book_closing: Money2 | None
    note: str | None


class ClassValueOut(FromObjects):
    class_code: str
    class_name: str
    book_opening: Money2
    book_closing: Money2


class TaxSideOut(FromObjects):
    block_id: int
    rate_pct: Decimal
    opening_wdv: Money2
    additions_full: Money2
    additions_half: Money2
    deductions: Money2
    depreciation: Money2
    closing_wdv: Money2
    additions_by: list[str]
    sales_by: list[str]
    warnings: list[str]


class LineOut(FromObjects):
    block_class_code: str
    classes: list[ClassValueOut]
    assets: list[AssetTraceOut]
    tax: TaxSideOut | None
    book_opening: Money2 | None
    book_closing: Money2 | None
    opening_difference: Money2 | None
    closing_difference: Money2 | None
    deferred_tax: Money2 | None
    problems: list[str]


class NotComparedOut(FromObjects):
    asset_id: int
    asset_code: str
    description: str
    class_code: str
    book_value: Money2 | None
    reason: str


class PositionOut(FromObjects):
    book: Money2 | None
    tax: Money2 | None
    difference: Money2 | None
    rate_pct: Decimal | None
    deferred_tax: Money2 | None
    liabilities: Money2 | None
    assets: Money2 | None


class MovementOut(FromObjects):
    amount: Money2
    from_difference: Money2
    from_rate: Money2


class BridgeOut(BaseModel):
    entity_id: int
    fy_start_year: int
    fy_label: str
    previous_fy_label: str
    year_end: dt.date
    year_has_ended: bool
    basis: str
    lines: list[LineOut]
    not_compared: list[NotComparedOut]
    not_in_use: list[NotComparedOut]
    opening: PositionOut
    closing: PositionOut
    movement: MovementOut | None
    rate: RateOut | None
    previous_rate: RateOut | None
    open_points: list[str]
