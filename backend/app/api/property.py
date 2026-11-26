"""Endpoints: the revaluation 10% test, immovable property classes, title-deed answers and the disclosure rows (Stage 10)."""
from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.deps import current_user, writer
from app.db import get_db
from app.errors import not_found
from app.models import AppUser, AssetClass, ImmovableProperty
from app.schemas_assets import AssetClassOut
from app.schemas_property import (
    CaroTitleRow, ClassPatch, ClassRevaluationOut, PropertyOut, RevaluationReportOut, RevaluedAssetOut, ScheduleIiiTitleRow,
    TitleDeedIn, TitleDeedOut, TitleDeedReportOut,
)
from app.services import revaluation, titles
from app.services.assets import get_asset

router = APIRouter(prefix="/api")
Db = Annotated[Session, Depends(get_db)]
User = Annotated[AppUser, Depends(current_user)]
Writer = Annotated[AppUser, Depends(writer)]
FyYear = Annotated[int, Query(ge=1990, le=2200, description="2026 means financial year 2026-27")]
BasisName = Literal["schedule_ii", "ind_as"]


@router.get("/revaluation-report", response_model=RevaluationReportOut, tags=["Revaluation"])
def revaluation_report(entity_id: int, fy_start_year: FyYear, basis: BasisName, db: Db, _: User) -> RevaluationReportOut:
    """Revaluations of the year by asset class, tested against 10% of the class's opening AND closing net carrying value."""
    r = revaluation.report(db, entity_id, fy_start_year, basis)
    classes = [ClassRevaluationOut(
        asset_class_id=c.asset_class_id, class_code=c.class_code, class_name=c.class_name, category=c.category,
        revalued=[RevaluedAssetOut.model_validate(a) for a in c.revalued], opening_ncv=c.opening_ncv, closing_ncv=c.closing_ncv,
        increases=c.increases, decreases=c.decreases, net_change=c.net_change, impairment=c.impairment,
        pct_of_opening=revaluation.percent(c.net_change, c.opening_ncv), pct_of_closing=revaluation.percent(c.net_change, c.closing_ncv),
        meets_on_opening=c.meets_on_opening, meets_on_closing=c.meets_on_closing, meets_threshold=c.meets_threshold,
        only_gross_meets=c.only_gross_meets) for c in r.classes]
    return RevaluationReportOut(
        fy_start_year=r.fy_start_year, fy_label=r.fy_label, basis=r.basis, revalued_during_year=any(c.revalued for c in r.classes),
        classes=classes, errors=r.errors)


@router.patch("/asset-classes/{class_id}", response_model=AssetClassOut, tags=["Title deeds"])
def patch_asset_class(class_id: int, body: ClassPatch, db: Db, user: Writer) -> AssetClass:
    """Mark a class as immovable property (land, buildings): each of its assets must then answer the title-deed question."""
    cls = db.get(AssetClass, class_id)
    if cls is None:
        raise not_found("Asset class", class_id)
    return titles.set_class_immovable(db, user.id, cls, body.is_immovable)


@router.post("/assets/{asset_id}/title-deed", response_model=TitleDeedOut, status_code=201, tags=["Title deeds"])
def record_title_deed(asset_id: int, body: TitleDeedIn, db: Db, user: Writer) -> ImmovableProperty:
    return titles.record(db, user.id, get_asset(db, asset_id), **body.model_dump())


@router.get("/assets/{asset_id}/title-deeds", response_model=list[TitleDeedOut], tags=["Title deeds"])
def title_deed_history(asset_id: int, db: Db, _: User) -> list[ImmovableProperty]:
    get_asset(db, asset_id)
    return titles.history(db, asset_id)


@router.get("/title-deeds", response_model=TitleDeedReportOut, tags=["Title deeds"])
def title_deed_report(entity_id: int, fy_start_year: FyYear, basis: BasisName, db: Db, _: User) -> TitleDeedReportOut:
    """Every immovable property held at the year end, which are unanswered, and the disclosure rows in both formats."""
    rows, as_at = titles.properties(db, entity_id, fy_start_year, basis)
    listed = [PropertyOut(
        asset_id=p.asset.id, asset_code=p.asset.code, description=p.asset.description, class_code=p.class_code,
        gross_carrying_value=p.gross_carrying_value, value_note=p.value_note,
        answer=TitleDeedOut.model_validate(p.answer) if p.answer else None) for p in rows]
    failures = [p for p in rows if p.answer is not None and p.answer.held_in_company_name is False]
    caro = [CaroTitleRow(
        asset_code=p.asset.code, description=p.answer.property_description, gross_carrying_value=p.gross_carrying_value,
        held_in_name_of=p.answer.title_holder, related_party=titles.RELATED_LABEL[p.answer.related_party],
        period_held=titles.period_held(p.answer.held_since, as_at),
        reason=p.answer.reason + (f" In dispute: {p.answer.dispute_note}" if p.answer.in_dispute else "")) for p in failures]
    schedule_iii = [ScheduleIiiTitleRow(
        asset_code=p.asset.code, bs_line_item=p.answer.bs_line_item, description=p.answer.property_description,
        gross_carrying_value=p.gross_carrying_value, held_in_name_of=p.answer.title_holder,
        related_party=titles.RELATED_LABEL[p.answer.related_party], held_since=p.answer.held_since, reason=p.answer.reason)
        for p in failures]
    return TitleDeedReportOut(
        fy_start_year=fy_start_year, basis=basis, as_at=as_at, properties=listed,
        unanswered=[p.asset.code for p in rows if p.answer is None], caro_rows=caro, schedule_iii_rows=schedule_iii)
