"""Endpoints: the history of an asset's basis changes, and the yearly review of life, residual value and method."""
from __future__ import annotations

import datetime as dt
from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.input_types import InputDate
from app.api.deps import current_user, writer
from app.db import get_db
from app.models import AppUser, AssetBasis
from app.schemas_depreciation import Money2
from app.services import basis_history, basis_review
from app.services.assets import get_asset, get_entity

router = APIRouter(prefix="/api", tags=["Basis changes and yearly review"])
Db = Annotated[Session, Depends(get_db, scope="function")]
User = Annotated[AppUser, Depends(current_user)]
Writer = Annotated[AppUser, Depends(writer)]
FyYear = Annotated[int, Query(ge=1990, le=2200, description="2026 means financial year 2026-27")]


class RevisionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    basis: str
    kind: str  # estimate (from a date) | correction (earlier values were a mistake) | split (parts left on a date)
    effective_from: dt.date | None
    previous_method: str
    previous_useful_life_years: Decimal | None
    previous_residual: Money2
    method: str
    useful_life_years: Decimal | None
    residual: Money2
    reason: str
    created_by: int | None
    created_at: dt.datetime


class ReviewRowOut(BaseModel):
    asset_id: int
    asset_code: str
    description: str
    method: str
    useful_life_years: Decimal | None
    residual: Money2
    changed_in_year: bool  # a change in estimate takes effect in this year
    reviewed_on: dt.date | None
    reviewed_by: str | None
    note: str | None


class ReviewReportOut(BaseModel):
    basis: str  # ind_as, or schedule_ii for an AS company
    fy_start_year: int
    year_start: dt.date
    year_end: dt.date
    year_has_ended: bool
    due: int
    pending: int
    rows: list[ReviewRowOut]


class ReviewIn(BaseModel):
    entity_id: int
    fy_start_year: int = Field(ge=1990, le=2200)
    asset_ids: list[int] = Field(min_length=1)
    reviewed_on: InputDate
    reviewed_by: str
    note: str = Field(description="What was considered and what was concluded")


def _report(db: Session, entity_id: int, fy: int) -> ReviewReportOut:
    rows, start, end = basis_review.rows_for(db, entity_id, fy)
    out = [ReviewRowOut(
        asset_id=r.asset.id, asset_code=r.asset.code, description=r.asset.description, method=r.basis.method,
        useful_life_years=r.basis.useful_life_years, residual=r.basis.residual, changed_in_year=r.changed_in_year,
        reviewed_on=r.review.reviewed_on if r.review else None, reviewed_by=r.review.reviewed_by if r.review else None,
        note=r.review.note if r.review else None) for r in rows]
    chosen = basis_review.review_basis(get_entity(db, entity_id).framework)
    return ReviewReportOut(basis=chosen, fy_start_year=fy, year_start=start, year_end=end, year_has_ended=dt.date.today() > end,
                           due=len(out), pending=sum(1 for r in out if r.reviewed_on is None), rows=out)


@router.get("/assets/{asset_id}/basis-revisions", response_model=list[RevisionOut])
def basis_revisions(asset_id: int, db: Db, _: User) -> list[RevisionOut]:
    asset = get_asset(db, asset_id)
    names = {b.id: b.basis for b in db.query(AssetBasis).filter(AssetBasis.asset_id == asset.id)}
    return [RevisionOut.model_validate({**{k: getattr(r, k) for k in RevisionOut.model_fields if k != "basis"},
                                        "basis": names[r.asset_basis_id]}) for r in basis_history.revisions_of_asset(db, asset.id)]


@router.get("/basis-reviews", response_model=ReviewReportOut)
def review_report(entity_id: int, fy_start_year: FyYear, db: Db, _: User) -> ReviewReportOut:
    """Assets whose books basis is due for the yearly review (Ind AS 16, or AS 10 for an AS company), and which have one."""
    return _report(db, entity_id, fy_start_year)


@router.post("/basis-reviews", response_model=ReviewReportOut, status_code=201)
def record_review(body: ReviewIn, db: Db, user: Writer) -> ReviewReportOut:
    basis_review.record(db, user.id, **body.model_dump())
    return _report(db, body.entity_id, body.fy_start_year)


@router.post("/basis-reviews/recheck", response_model=ReviewReportOut)
def recheck_reviews(entity_id: int, fy_start_year: FyYear, db: Db, user: Writer) -> ReviewReportOut:
    """Bring the finding up to date (a year that has ended with assets unreviewed raises it)."""
    basis_review.sync_year(db, entity_id, fy_start_year, user.id)
    return _report(db, entity_id, fy_start_year)
