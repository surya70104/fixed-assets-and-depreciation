"""Shapes for the revaluation 10% test and the title-deed answers and disclosure rows (Stage 10)."""
from __future__ import annotations

import datetime as dt
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.input_types import InputDate
from app.schemas_depreciation import Money2

RelatedParty = Literal["none", "promoter", "director", "relative", "employee"]


class RevaluedAssetOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    asset_id: int
    asset_code: str
    occurred_on: dt.date
    change: Money2  # change in carrying amount; negative for a downward revaluation
    new_amount: Money2
    registered_valuer: bool | None
    valuer: str | None
    valuer_registration: str | None


class ClassRevaluationOut(BaseModel):
    asset_class_id: int
    class_code: str
    class_name: str
    category: str
    revalued: list[RevaluedAssetOut]
    opening_ncv: Money2
    closing_ncv: Money2
    increases: Money2
    decreases: Money2
    net_change: Money2
    impairment: Money2  # shown beside the test, never part of it
    pct_of_opening: Decimal | None
    pct_of_closing: Decimal | None
    meets_on_opening: bool
    meets_on_closing: bool
    meets_threshold: bool
    only_gross_meets: bool


class RevaluationReportOut(BaseModel):
    fy_start_year: int
    fy_label: str
    basis: str
    revalued_during_year: bool
    classes: list[ClassRevaluationOut]
    errors: list[str]


class ClassPatch(BaseModel):
    is_immovable: bool


class TitleDeedIn(BaseModel):
    property_description: str = Field(min_length=1)
    is_lessee_property: bool = Field(description="The company holds it as lessee under a duly executed lease")
    lease_reference: str | None = None
    held_in_company_name: bool | None = None
    title_holder: str | None = None
    related_party: RelatedParty | None = Field(default=None, description="Is the holder a promoter, director, relative or employee?")
    held_since: InputDate | None = None
    reason: str | None = None
    in_dispute: bool = False
    dispute_note: str | None = None
    bs_line_item: str | None = None


class TitleDeedOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    asset_id: int
    property_description: str
    is_lessee_property: bool
    lease_reference: str | None
    held_in_company_name: bool | None
    title_holder: str | None
    related_party: str | None
    held_since: dt.date | None
    reason: str | None
    in_dispute: bool
    dispute_note: str | None
    bs_line_item: str | None
    created_by: int | None
    created_at: dt.datetime


class PropertyOut(BaseModel):
    asset_id: int
    asset_code: str
    description: str
    class_code: str
    gross_carrying_value: Money2
    value_note: str | None
    answer: TitleDeedOut | None


class CaroTitleRow(BaseModel):
    """CARO 3(i)(c): the six prescribed columns."""

    asset_code: str
    description: str
    gross_carrying_value: Money2
    held_in_name_of: str
    related_party: str
    period_held: str
    reason: str


class ScheduleIiiTitleRow(BaseModel):
    """Schedule III: the seven prescribed columns."""

    asset_code: str
    bs_line_item: str
    description: str
    gross_carrying_value: Money2
    held_in_name_of: str
    related_party: str
    held_since: dt.date
    reason: str


class TitleDeedReportOut(BaseModel):
    fy_start_year: int
    basis: str
    as_at: dt.date
    properties: list[PropertyOut]
    unanswered: list[str]
    caro_rows: list[CaroTitleRow]
    schedule_iii_rows: list[ScheduleIiiTitleRow]
