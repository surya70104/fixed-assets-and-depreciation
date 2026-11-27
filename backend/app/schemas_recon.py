"""Shapes for ledger mappings, the Trial Balance view, reconciliation runs and finding explanations."""
from __future__ import annotations

import datetime as dt
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas_assets import Amount
from app.schemas_depreciation import Money2

Role = Literal["gross_block", "accumulated_depreciation", "depreciation_expense", "disposal_proceeds", "cwip", "expense_review"]


class EntitySettingsIn(BaseModel):
    """Send only what you want to change. Send null to clear a value."""

    capitalisation_threshold: Amount | None = Field(default=None, description="Additions below this amount are flagged as possible revenue expenditure")
    spine_ref: str | None = Field(default=None, description="How the Financial Spine names this entity (its client name)")


class LedgerMappingIn(BaseModel):
    entity_id: int
    account_code: str = Field(min_length=1, description="The account's code in the Trial Balance (see GET /api/spine/trial-balance)")
    role: Role
    asset_class_id: int | None = Field(default=None, description="Required for gross_block and accumulated_depreciation; optional otherwise (empty = whole entity)")
    account_name: str | None = None


class LedgerMappingOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    entity_id: int
    account_code: str
    account_name: str | None
    role: str
    asset_class_id: int | None
    created_by: int | None
    created_at: dt.datetime
    version: int


class TbLineOut(BaseModel):
    account_code: str
    account_name: str
    group_name: str
    closing_balance: Money2
    opening_balance: Money2 | None
    period_debit: Money2 | None
    period_credit: Money2 | None
    mapped_role: str | None = None
    mapped_class_code: str | None = None


class TrialBalanceOut(BaseModel):
    source: str
    snapshot_ref: str
    entity_ref: str
    period_start: dt.date
    period_end: dt.date
    locked_at: dt.datetime | None
    content_hash: str
    is_balanced: bool
    lines: list[TbLineOut]


class ReconRunIn(BaseModel):
    entity_id: int
    fy_start_year: int = Field(ge=1990, le=2200, description="2026 means financial year 2026-27")
    basis: Literal["schedule_ii", "ind_as"]


class ReconLineOut(BaseModel):
    id: int
    check_code: str
    asset_class_id: int | None
    subject_label: str
    line_item: str
    register_amount: Money2 | None
    ledger_amount: Money2 | None
    difference: Money2 | None  # register - ledger
    status: str  # matched | difference | flagged | unmapped | not_checked | explained
    message: str | None
    finding_id: int | None
    finding_status: str | None = None  # the finding's CURRENT status (open | resolved)
    finding_resolution_kind: str | None = None  # fixed | explained
    finding_resolution_note: str | None = None


class ClassResultOut(BaseModel):
    asset_class_id: int | None  # None = whole-entity lines
    class_code: str
    lines: list[ReconLineOut]


class ReconRunSummaryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    entity_id: int
    fy_start_year: int
    basis: str
    status: str
    tb_source: str
    tb_snapshot_ref: str
    tb_content_hash: str
    tb_period_end: dt.date
    differences_count: int
    created_by: int | None
    created_at: dt.datetime


class ReconRunOut(ReconRunSummaryOut):
    tb_entity_ref: str
    tb_period_start: dt.date
    tb_locked_at: dt.datetime | None
    summary: dict[str, Any] | None
    open_findings_now: int  # reconciliation findings for this year and basis that are open today
    by_class: list[ClassResultOut]


class ResolveIn(BaseModel):
    note: str = Field(min_length=10, description="What the difference is and why it exists")
