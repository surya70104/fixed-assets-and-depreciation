"""Shapes for component thresholds, component status and assessments (Stage 8)."""
from __future__ import annotations

import datetime as dt
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.input_types import InputDate
from app.schemas_assets import Amount
from app.schemas_depreciation import Money2

ComponentState = Literal["not_assessed", "componentised", "assessed_not_significant"]


class ComponentPolicyIn(BaseModel):
    entity_id: int
    asset_class_id: int
    effective_from: InputDate
    cost_threshold: Amount = Field(description="An asset of this class costing MORE than this must be assessed for components")
    part_pct_guidance: Annotated[Decimal, Field(gt=0, le=100, decimal_places=2)] | None = Field(
        default=None, description="Guidance only: the share of total cost at which the company treats a part as worth looking at")
    note: str | None = None


class ComponentPolicyOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    entity_id: int
    asset_class_id: int
    effective_from: dt.date
    cost_threshold: Money2
    part_pct_guidance: Decimal | None
    note: str | None
    created_by: int | None
    created_at: dt.datetime


class ComponentShareOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    asset_id: int
    code: str
    description: str
    cost: Money2
    share_pct: Money2
    disposed_on: dt.date | None


class ComponentRowOut(BaseModel):
    asset_id: int
    code: str
    description: str
    asset_class_id: int
    class_code: str
    component_state: str
    component_basis: str | None
    check: str  # not_configured | below_threshold | needs_assessment | assessed | disposed
    main_part_cost: Money2
    whole_cost: Money2
    cost_threshold: Money2 | None
    part_pct_guidance: Decimal | None
    policy_effective_from: dt.date | None
    components: list[ComponentShareOut]
    assessed_cost: Money2 | None
    cost_changed_since_assessment: bool
    finding_id: int | None


class ComponentStatusOut(BaseModel):
    entity_id: int
    as_on: dt.date
    needs_assessment: int
    not_configured: int
    not_configured_classes: list[str]  # classes with no threshold in force: "threshold not configured"
    rows: list[ComponentRowOut]


class AssessmentIn(BaseModel):
    state: ComponentState
    basis: str | None = Field(default=None, description="Required for 'assessed_not_significant', and to withdraw an assessment")


class AssessmentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    asset_id: int
    state: str
    basis_text: str | None
    assessed_on: dt.date
    whole_cost: Money2
    cost_threshold: Money2 | None
    created_by: int | None
    created_at: dt.datetime
