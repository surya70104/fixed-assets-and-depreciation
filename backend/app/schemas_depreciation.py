"""Shapes of the book depreciation answers. Amounts are Decimals sent as strings, to the paisa."""
from __future__ import annotations

import datetime as dt
from decimal import Decimal
from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict

Money2 = Annotated[Decimal, AfterValidator(lambda v: v.quantize(Decimal("0.01")))]  # always two decimal places


class YearLineOut(BaseModel):
    """One financial year for one basis. opening_wdv + additions - charge - disposals = closing_wdv ('wdv' = book carrying amount)."""

    model_config = ConfigDict(from_attributes=True)
    fy_start_year: int
    fy_label: str
    fy_start: dt.date
    fy_end: dt.date
    days_in_year: int
    opening_wdv: Money2
    additions: Money2
    charge: Money2
    disposals: Money2  # carrying amount derecognised on disposal, after depreciation up to the disposal date
    consideration: Money2 | None
    book_gain_loss: Money2 | None
    closing_wdv: Money2
    opening_cost: Money2
    disposal_cost: Money2
    closing_cost: Money2
    opening_accumulated: Money2
    disposal_accumulated: Money2
    closing_accumulated: Money2
    revaluation_change: Money2  # closing_wdv = opening + additions + revaluation_change - impairment - charge - disposals
    impairment: Money2
    revaluation_cost_change: Money2
    revaluation_accumulated_eliminated: Money2
    warnings: list[str] = []


class BasisScheduleOut(BaseModel):
    basis: str
    method: str
    useful_life_years: Decimal | None
    residual: Money2
    shift_type: str
    shift_multiplier: Decimal
    line: YearLineOut
    history: list[YearLineOut] | None = None


class AssetBookDepreciationOut(BaseModel):
    asset_id: int
    asset_code: str
    entity_id: int
    fy_start_year: int
    fy_label: str
    bases: list[BasisScheduleOut]


class EntityRowOut(BaseModel):
    asset_id: int
    asset_code: str
    description: str
    asset_class_code: str
    asset_category: str
    basis: str | None = None
    method: str | None = None
    line: YearLineOut | None = None
    error: str | None = None


class TotalsOut(BaseModel):
    assets: int
    opening_wdv: Money2
    additions: Money2
    charge: Money2
    disposals: Money2
    book_gain_loss: Money2
    closing_wdv: Money2
    opening_cost: Money2
    disposal_cost: Money2
    closing_cost: Money2
    opening_accumulated: Money2
    disposal_accumulated: Money2
    closing_accumulated: Money2
    revaluation_change: Money2
    impairment: Money2
    revaluation_cost_change: Money2
    revaluation_accumulated_eliminated: Money2


class ClassTotalsOut(TotalsOut):
    asset_class_code: str


class BasisTotalsOut(TotalsOut):
    basis: str
    by_class: list[ClassTotalsOut]


class EntityBookDepreciationOut(BaseModel):
    entity_id: int
    fy_start_year: int
    fy_label: str
    totals: list[BasisTotalsOut]
    rows: list[EntityRowOut]
    assets_with_errors: int


class DisposalOut(BaseModel):
    asset_id: int
    asset_code: str
    basis: str
    disposal_date: dt.date | None
    cost: Money2
    accumulated_depreciation: Money2
    carrying_amount: Money2
    consideration: Money2 | None
    book_gain_loss: Money2 | None
    result: str  # gain | loss | nil | unknown (no consideration recorded)
