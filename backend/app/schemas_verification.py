"""Shapes for the physical verification programme (Stage 9)."""
from __future__ import annotations

import datetime as dt
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.input_types import InputDate
from app.limits import MAX_QUANTITY
from app.schemas_depreciation import Money2

DiscrepancyType = Literal["missing", "location", "quantity", "condition", "other"]
Materiality = Literal["not_decided", "material", "not_material"]
TreatmentStatus = Literal["in_progress", "dealt_with"]


class ProgrammeIn(BaseModel):
    entity_id: int
    name: str = Field(min_length=1, max_length=120)
    cycle_start: InputDate
    cycle_months: int = Field(ge=1, le=120, description="The length of the cycle. There is no default")
    note: str | None = None


class ProgrammeOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    entity_id: int
    name: str
    cycle_start: dt.date
    cycle_months: int
    cycle_end: dt.date
    note: str | None


class AddAssetsIn(BaseModel):
    asset_ids: list[int] = Field(min_length=1)
    planned_by: InputDate | None = Field(default=None, description="Optional: the date by which these should be checked")


class AddAssetsOut(BaseModel):
    added: int


class VerificationIn(BaseModel):
    verified_by: str = Field(min_length=1, max_length=200, description="The person who physically checked the asset")
    verified_on: InputDate
    found: bool
    observed_location: str | None = None
    observed_quantity: Annotated[Decimal, Field(ge=0, decimal_places=3)] | None = None
    discrepancy_type: DiscrepancyType | None = None
    discrepancy_note: str | None = None
    evidence: str | None = None
    correction_reason: str | None = Field(default=None, description="Required when the asset already has a record")
    source: Literal["manual", "scan"] = "manual"
    scan_reference: str | None = Field(default=None, max_length=300, description="scan only (required there)")


class ScanRowIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    asset_code: str = Field(min_length=1, max_length=60)
    verified_by: str = Field(min_length=1, max_length=200)
    verified_on: InputDate
    found: bool
    scan_reference: str = Field(min_length=1, max_length=300)
    observed_location: str | None = Field(default=None, max_length=300)
    observed_quantity: Annotated[Decimal, Field(ge=0, le=MAX_QUANTITY, decimal_places=3)] | None = None
    discrepancy_type: DiscrepancyType | None = None
    discrepancy_note: str | None = Field(default=None, max_length=2000)


class ScanResultsIn(BaseModel):
    rows: list[ScanRowIn] = Field(min_length=1, max_length=2000)


class ScanResultsOut(BaseModel):
    recorded: int
    discrepancies: int


class VerificationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    item_id: int
    verified_by: str
    verified_on: dt.date
    found: bool
    observed_location: str | None
    observed_quantity: Decimal | None
    discrepancy_type: str | None
    discrepancy_note: str | None
    evidence: str | None
    register_location: str | None
    register_quantity: Decimal | None
    source: str = "manual"
    scan_reference: str | None = None
    correction_reason: str | None
    created_by: int | None
    created_at: dt.datetime


class TreatmentIn(BaseModel):
    materiality: Materiality
    status: TreatmentStatus
    action_note: str
    books_adjusted: bool = False
    treated_on: InputDate


class TreatmentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    verification_id: int
    materiality: str
    status: str
    action_note: str
    books_adjusted: bool
    treated_on: dt.date
    created_by: int | None
    created_at: dt.datetime


class ItemOut(BaseModel):
    item_id: int
    asset_id: int
    asset_code: str
    description: str
    asset_category: str
    class_code: str
    location: str | None
    quantity: Decimal | None
    whole_cost: Money2
    planned_by: dt.date | None
    status: str  # pending | overdue | verified | open_discrepancy | dealt_with | disposed_unverified
    late: bool
    records_count: int
    record: VerificationOut | None
    treatment: TreatmentOut | None


class CoverageOut(BaseModel):
    count: int
    cost: Money2


class CandidateOut(BaseModel):
    asset_id: int
    asset_code: str
    description: str
    class_code: str
    location: str | None
    whole_cost: Money2
    last_verified_on: dt.date | None


class ReportOut(BaseModel):
    programme: ProgrammeOut
    as_on: dt.date
    long_cycle: bool  # longer than 36 months: a warning for a person to consider
    required: CoverageOut
    verified_in_cycle: CoverageOut
    verified_late: CoverageOut
    plan_coverage_pct: Decimal | None
    plan_coverage_cost_pct: Decimal | None
    register_total: CoverageOut
    register_verified_in_cycle: CoverageOut
    register_coverage_pct: Decimal | None
    register_coverage_cost_pct: Decimal | None
    open_discrepancies: int
    ppe_facts: dict[str, int]
    items: list[ItemOut]
    not_selected: list[CandidateOut]


class HistoryEntryOut(BaseModel):
    record: VerificationOut
    treatments: list[TreatmentOut]
