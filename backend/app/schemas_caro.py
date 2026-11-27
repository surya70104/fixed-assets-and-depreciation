"""Shapes for the CARO 3(i) pack (Stage 12)."""
from __future__ import annotations

import datetime as dt
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.input_types import InputDate
from app.schemas_property import CaroTitleRow, RevaluationReportOut

CaroStatus = Literal["applicable", "exempt", "not_assessed"]
LimbStatus = Literal["information_missing", "points_to_review", "no_gaps_found"]


class FromObjects(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class LimbOut(FromObjects):
    status: LimbStatus
    missing: list[str]  # because of these nothing can be concluded yet
    review: list[str]  # exceptions a person has to look at


class RecordGapOut(FromObjects):
    asset_id: int
    asset_code: str
    description: str
    category: str
    missing: list[str]


class ReconciliationFactOut(FromObjects):
    id: int
    status: str
    differences_count: int
    tb_snapshot_ref: str
    created_at: dt.datetime


class ProperRecordsOut(LimbOut):
    ppe_assets: int
    ppe_with_gaps: int
    intangible_assets: int
    intangible_with_gaps: int
    gaps: list[RecordGapOut]
    reconciliation: ReconciliationFactOut | None


class ProgrammeFactsOut(FromObjects):
    programme_id: int
    name: str
    cycle_start: dt.date
    cycle_end: dt.date
    cycle_months: int
    ppe: dict[str, int]
    overdue: list[str]
    pending: list[str]


class DiscrepancyFactOut(FromObjects):
    programme: str
    asset_code: str
    kind: str
    found_note: str
    verified_on: dt.date
    materiality: str
    dealt_with: bool
    action_note: str | None
    books_adjusted: bool


class VerificationLimbOut(LimbOut):
    programmes: list[ProgrammeFactsOut]
    discrepancies: list[DiscrepancyFactOut]


class TitleLimbOut(LimbOut):
    immovable_classes: int
    properties: int
    held_in_company_name: int
    leased: int
    unanswered: list[str]
    rows: list[CaroTitleRow]


class RevaluationLimbOut(LimbOut):
    revalued_during_year: bool
    valuer_basis: Literal["all_registered", "some_registered", "none_registered", "not_stated"] | None
    report: RevaluationReportOut


class BenamiDocumentOut(FromObjects):
    file_name: str
    content_type: str
    size_bytes: int
    sha256: str


class BenamiOut(FromObjects):
    id: int
    fy_start_year: int
    has_proceedings: bool
    proceedings_details: str | None
    disclosed_in_financial_statements: bool | None
    representation_reference: str
    represented_by: str
    represented_on: dt.date
    created_at: dt.datetime
    document: BenamiDocumentOut | None = None


class BenamiLimbOut(LimbOut):
    latest: BenamiOut | None
    history_count: int


class CaroPackOut(BaseModel):
    entity_id: int
    fy_start_year: int
    year_start: dt.date
    year_end: dt.date
    as_at: dt.date
    year_has_ended: bool
    basis: str
    caro_status: CaroStatus
    caro_basis: str | None
    blocked_reason: str | None  # set for an exempt company: no pack is produced
    proper_records: ProperRecordsOut | None
    physical_verification: VerificationLimbOut | None
    title_deeds: TitleLimbOut | None
    revaluation: RevaluationLimbOut | None
    benami: BenamiLimbOut | None


class CaroStatusIn(BaseModel):
    caro_status: CaroStatus
    caro_basis: str | None = Field(default=None, description="Why CARO does or does not apply")


class BenamiDocumentIn(BaseModel):
    file_name: str = Field(min_length=1, max_length=300)
    content_base64: str = Field(min_length=1, max_length=7_000_000, description="The file, base64 encoded; at most 5 MB")


class BenamiIn(BaseModel):
    entity_id: int
    fy_start_year: int = Field(ge=1990, le=2200)
    has_proceedings: bool = Field(description="Any proceedings initiated or pending against the company")
    proceedings_details: str | None = None
    disclosed_in_financial_statements: bool | None = None
    representation_reference: str = Field(description="Which representation letter or document says so")
    represented_by: str
    represented_on: InputDate
    document: BenamiDocumentIn | None = None

