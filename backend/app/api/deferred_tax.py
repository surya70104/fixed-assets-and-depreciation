"""Endpoints: the deferred tax bridge and the rate a person records for each year (Stage 14)."""
from __future__ import annotations

import datetime as dt
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.deps import current_user, writer
from app.db import get_db
from app.engines.book_depreciation import fy_bounds, fy_label
from app.models import AppUser, DeferredTaxRate
from app.schemas_deferred_tax import (
    BridgeOut, LineOut, MovementOut, NotComparedOut, PositionOut, RateIn, RateOut,
)
from app.services import deferred_tax as service
from app.services.assets import get_entity
from app.services.caro import default_basis

router = APIRouter(prefix="/api", tags=["Deferred tax bridge"])
Db = Annotated[Session, Depends(get_db, scope="function")]
User = Annotated[AppUser, Depends(current_user)]
Writer = Annotated[AppUser, Depends(writer)]
FyYear = Annotated[int, Query(ge=1990, le=2200, description="2026 means financial year 2026-27")]
BasisName = Literal["schedule_ii", "ind_as"]


@router.get("/deferred-tax", response_model=BridgeOut)
def bridge(entity_id: int, fy_start_year: FyYear, db: Db, _: User, basis: BasisName | None = None) -> BridgeOut:
    """Books net block against tax written down value, block by block, with the opening and closing deferred tax. Reads only."""
    entity = get_entity(db, entity_id)
    chosen = basis or default_basis(entity)
    b = service.build(db, entity_id, fy_start_year, chosen)
    _start, end = fy_bounds(fy_start_year, entity.financial_year_start_month)
    return BridgeOut(
        entity_id=entity_id, fy_start_year=fy_start_year, fy_label=fy_label(fy_start_year),
        previous_fy_label=fy_label(fy_start_year - 1), year_end=end, year_has_ended=dt.date.today() > end, basis=chosen,
        lines=[LineOut.model_validate(x) for x in b.lines],
        not_compared=[NotComparedOut.model_validate(x) for x in b.not_compared],
        not_in_use=[NotComparedOut.model_validate(x) for x in b.not_in_use],
        opening=PositionOut.model_validate(b.opening), closing=PositionOut.model_validate(b.closing),
        movement=MovementOut.model_validate(b.movement) if b.movement else None,
        rate=RateOut.model_validate(b.rate) if b.rate else None,
        previous_rate=RateOut.model_validate(b.previous_rate) if b.previous_rate else None, open_points=b.open_points)


@router.post("/deferred-tax-rates", response_model=RateOut, status_code=201)
def record_rate(body: RateIn, db: Db, user: Writer) -> DeferredTaxRate:
    """Record the deferred tax rate for a year. A new entry replaces the earlier one, which is kept."""
    return service.record_rate(db, user.id, **body.model_dump())


@router.get("/deferred-tax-rates", response_model=list[RateOut])
def rate_history(entity_id: int, db: Db, _: User) -> list[DeferredTaxRate]:
    get_entity(db, entity_id)
    return service.rate_history(db, entity_id)
