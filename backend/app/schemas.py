"""Shapes of data that go in and out of the API."""
from __future__ import annotations

import datetime as dt
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class EntityCreate(BaseModel):
    code: str = Field(min_length=1, max_length=40)
    name: str = Field(min_length=1)
    framework: Literal["ind_as", "as", "voluntary_ind_as"]
    tax_regime: Literal["normal", "concessional"] = "normal"
    financial_year_start_month: int = Field(default=4, ge=1, le=12)
    depreciation_convention: Literal["exact_days", "monthly", "quarterly"] = "exact_days"


class EntityOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    code: str
    name: str
    framework: str
    tax_regime: str
    caro_status: str
    financial_year_start_month: int
    depreciation_convention: str
    capitalisation_threshold: Decimal | None = None
    spine_ref: str | None = None
    created_at: dt.datetime


class RuleOut(BaseModel):
    """A rule and its provenance. Amounts are strings so the browser never turns them into floats."""

    set_code: str
    version_label: str
    version_citation: str
    effective_from: dt.date
    effective_to: dt.date | None
    class_code: str
    description: str | None
    rate_pct: Decimal | None
    life_years: Decimal | None
    conditions: dict[str, Any]
    citation: str
    appendix_ref: str | None
    verified: bool


class MeOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    email: str
    name: str
    role: str


class HealthOut(BaseModel):
    status: str
    database: str
