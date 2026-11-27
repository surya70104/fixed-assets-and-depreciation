"""Shapes for capital work in progress (Stage 11)."""
from __future__ import annotations

import datetime as dt
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.input_types import InputDate
from app.schemas_assets import Amount
from app.schemas_depreciation import Money2

Kind = Literal["ppe", "intangible"]
EventType = Literal["spend", "suspend", "resume", "estimate", "capitalise", "write_off"]


class ProjectIn(BaseModel):
    entity_id: int
    kind: Kind = Field(description="'ppe' = capital work in progress; 'intangible' = intangible assets under development")
    code: str = Field(min_length=1, max_length=60)
    name: str = Field(min_length=1)
    started_on: InputDate
    original_plan_cost: Amount = Field(gt=0, description="The cost in the ORIGINAL plan; it never changes")
    planned_completion: InputDate = Field(description="The completion date in the ORIGINAL plan; it never changes")


class ProjectOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    entity_id: int
    kind: str
    code: str
    name: str
    started_on: dt.date
    original_plan_cost: Money2
    planned_completion: dt.date


class CwipEventIn(BaseModel):
    event_type: EventType
    occurred_on: InputDate
    amount: Amount | None = Field(default=None, description="spend only")
    expected_completion: InputDate | None = Field(default=None, description="estimate only")
    expected_cost: Amount | None = Field(default=None, description="estimate only, optional")
    asset_id: int | None = Field(default=None, description="capitalise only: the register asset it became")
    note: str | None = Field(default=None, description="The reason: required for suspend, estimate and write_off")


class CwipCorrectionIn(BaseModel):
    """Send only what changes, or set void to remove the event."""

    model_config = ConfigDict(extra="forbid")
    correction_reason: str
    void: bool = False
    occurred_on: InputDate | None = None
    amount: Amount | None = None
    expected_completion: InputDate | None = None
    expected_cost: Amount | None = None
    asset_id: int | None = None
    note: str | None = None


class CwipEventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    cwip_id: int
    event_type: str
    occurred_on: dt.date
    amount: Money2 | None
    expected_completion: dt.date | None
    expected_cost: Money2 | None
    asset_id: int | None
    note: str | None
    supersedes_event_id: int | None
    is_void: bool
    correction_reason: str | None
    created_by: int | None
    created_at: dt.datetime
    is_effective: bool = True
    superseded_by_event_id: int | None = None


class BucketsOut(BaseModel):
    under_1: Money2
    years_1_2: Money2
    years_2_3: Money2
    over_3: Money2
    total: Money2


class AgeingRowOut(BaseModel):
    status: str  # in_progress | suspended | total
    amounts: BucketsOut


class AgeingTableOut(BaseModel):
    kind: str
    basis: str  # spend_date | project_start
    rows: list[AgeingRowOut]


class CwipProjectRowOut(ProjectOut):
    state: str
    cost_to_date: Money2
    balance: Money2
    overdue: bool
    over_cost: bool
    expected_completion: dt.date | None
    expected_cost: Money2 | None
    closed_on: dt.date | None
    linked_asset_id: int | None
    linked_asset_code: str | None
    linked_asset_cost: Money2 | None
    events_count: int


class CompletionRowOut(BaseModel):
    """Schedule III completion schedule: an overdue or over-cost project, and when it is expected to finish."""

    code: str
    name: str
    kind: str
    status: str
    overdue: bool
    over_cost: bool
    original_plan_cost: Money2
    planned_completion: dt.date
    expected_completion: dt.date | None
    bucket: str | None  # None = no usable estimate
    amounts: BucketsOut  # the balance, placed in the bucket in which completion is expected


class CwipReportOut(BaseModel):
    fy_start_year: int
    as_at: dt.date
    balance_ppe: Money2
    balance_intangible: Money2
    balance_total: Money2
    projects: list[CwipProjectRowOut]
    ageing: list[AgeingTableOut]
    completion_schedule: list[CompletionRowOut]
    not_estimated: list[str]
