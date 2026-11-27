"""Shapes for the Schedule III fixed-asset note (Stage 13)."""
from __future__ import annotations

import datetime as dt
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas_assets import Amount, SignedAmount
from app.schemas_caro import ReconciliationFactOut
from app.schemas_cwip import CwipReportOut
from app.schemas_depreciation import Money2
from app.schemas_property import ScheduleIiiTitleRow


class FromObjects(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class MovementOut(FromObjects):
    assets: int
    gross_opening: Money2
    additions: Money2
    gross_revaluation: Money2
    gross_disposals: Money2
    gross_closing: Money2
    accumulated_opening: Money2
    charge: Money2
    impairment: Money2
    accumulated_disposals: Money2
    accumulated_revaluation: Money2
    accumulated_closing: Money2
    net_opening: Money2
    net_closing: Money2


class ClassMovementOut(FromObjects):
    asset_class_id: int
    class_code: str
    class_name: str
    current: MovementOut
    previous: MovementOut
    previous_source: str | None = None


class CategoryNoteOut(FromObjects):
    category: str
    classes: list[ClassMovementOut]
    total_current: MovementOut
    total_previous: MovementOut


class LeftOutOut(FromObjects):
    year: str  # current | previous
    asset_id: int
    asset_code: str
    description: str
    class_code: str
    recorded_cost: Money2
    reason: str


class PpeNoteOut(FromObjects):
    categories: list[CategoryNoteOut]
    left_out: list[LeftOutOut]
    problems: list[str]
    typed_in: list[str] = []
    typed_ignored: list[str] = []


class TitleDisclosureOut(BaseModel):
    as_at: dt.date
    immovable_classes: int
    properties: int
    unanswered: list[str]
    rows: list[ScheduleIiiTitleRow]
    disputes: list[str]  # every disputed property, whoever holds it


class ScheduleIiiOut(BaseModel):
    entity_id: int
    fy_start_year: int
    fy_label: str
    previous_fy_label: str
    year_end: dt.date
    as_at: dt.date
    year_has_ended: bool
    basis: str
    statements_basis: str  # the basis the company's framework prepares its statements on
    framework: str
    open_points: list[str]  # why the note is not yet ready to use
    ppe_note: PpeNoteOut
    cwip: CwipReportOut
    cwip_previous: CwipReportOut
    title_deeds: TitleDisclosureOut
    reconciliation: ReconciliationFactOut | None


class ComparativeIn(BaseModel):
    """One class's movement for an earlier year, copied from the signed accounts."""

    model_config = ConfigDict(extra="forbid")

    entity_id: int
    fy_start_year: int = Field(ge=1990, le=2200, description="The year the figures are FOR (the comparative year)")
    basis: Literal["schedule_ii", "ind_as"]
    asset_class_id: int
    gross_opening: Amount
    additions: Amount
    gross_revaluation: SignedAmount
    gross_disposals: Amount
    gross_closing: Amount
    accumulated_opening: Amount
    charge: Amount
    impairment: Amount
    accumulated_disposals: Amount
    accumulated_revaluation: Amount
    accumulated_closing: Amount
    source_reference: str = Field(min_length=10, max_length=2000)


class ComparativeOut(FromObjects):
    id: int
    fy_start_year: int
    basis: str
    asset_class_id: int
    gross_opening: Money2
    additions: Money2
    gross_revaluation: Money2
    gross_disposals: Money2
    gross_closing: Money2
    accumulated_opening: Money2
    charge: Money2
    impairment: Money2
    accumulated_disposals: Money2
    accumulated_revaluation: Money2
    accumulated_closing: Money2
    source_reference: str
    created_at: dt.datetime
