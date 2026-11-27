"""Endpoint: the Schedule III fixed-asset note (Stage 13)."""
from __future__ import annotations

import datetime as dt
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.cwip import report_out as cwip_out
from app.api.deps import current_user, writer
from app.db import get_db
from app.engines.book_depreciation import fy_bounds, fy_label
from app.errors import ServiceError
from app.models import AppUser, AssetClass, ReconRun
from app.schemas_caro import ReconciliationFactOut
from app.schemas_property import ScheduleIiiTitleRow
from app.schemas_schedule_iii import ComparativeIn, ComparativeOut, PpeNoteOut, ScheduleIiiOut, TitleDisclosureOut
from app.services import schedule_iii, titles
from app.services.assets import get_entity
from app.services.caro import default_basis

router = APIRouter(prefix="/api", tags=["Schedule III note"])
Db = Annotated[Session, Depends(get_db, scope="function")]
User = Annotated[AppUser, Depends(current_user)]
FyYear = Annotated[int, Query(ge=1990, le=2200, description="2026 means financial year 2026-27")]
BasisName = Literal["schedule_ii", "ind_as"]


@router.get("/schedule-iii", response_model=ScheduleIiiOut)
def schedule_iii_note(entity_id: int, fy_start_year: FyYear, db: Db, _: User, basis: BasisName | None = None) -> ScheduleIiiOut:
    """The asset movement note with its comparative, CWIP ageing for both years, and the title-deed disclosure. Reads only."""
    entity = get_entity(db, entity_id)
    month = entity.financial_year_start_month
    start, end = fy_bounds(fy_start_year, month)
    today = dt.date.today()
    if start > today:
        raise ServiceError(422, f"That financial year starts on {start}; there is nothing to report yet")
    statements_basis = default_basis(entity)
    chosen = basis or statements_basis

    note = schedule_iii.ppe_note(db, entity_id, fy_start_year, chosen)
    cwip = cwip_out(db, entity_id, fy_start_year)
    cwip_previous = cwip_out(db, entity_id, fy_start_year - 1)
    props, as_at = titles.properties(db, entity_id, fy_start_year, chosen)
    deeds = TitleDisclosureOut(
        as_at=as_at,
        immovable_classes=len(list(db.scalars(select(AssetClass.id).where(
            AssetClass.entity_id == entity_id, AssetClass.is_immovable)))),
        properties=len(props), unanswered=[p.asset.code for p in props if p.answer is None],
        rows=[ScheduleIiiTitleRow(**row) for row in titles.schedule_iii_rows(props)],
        disputes=[f"{p.asset.code}: {p.answer.dispute_note}" for p in props if p.answer is not None and p.answer.in_dispute])
    run = db.scalars(select(ReconRun).where(
        ReconRun.entity_id == entity_id, ReconRun.fy_start_year == fy_start_year, ReconRun.basis == chosen)
        .order_by(ReconRun.id.desc()).limit(1)).first()

    points: list[str] = []
    for which, year in (("current", fy_start_year), ("previous", fy_start_year - 1)):
        count = sum(1 for item in note.left_out if item.year == which)
        if count:
            points.append(f"{count} asset(s) are left out of the {fy_label(year, month)} totals.")
    points += note.problems
    if note.typed_in:
        points.append(f"The {fy_label(fy_start_year - 1, month)} figures for class(es) {', '.join(note.typed_in)} were typed in, "
                      "not worked out by the app. It has checked only that they add up and carry into this year.")
    if note.typed_ignored:
        points.append(f"Typed-in figures for class(es) {', '.join(note.typed_ignored)} are not used, because the app now works "
                      "that year out in full.")
    if run is None:
        points.append("The register has not been reconciled to the Trial Balance for this year on this basis.")
    elif run.status != "clean":
        points.append(f"The latest reconciliation to the Trial Balance had {run.differences_count} open difference(s).")
    if deeds.unanswered:
        points.append(f"The title-deed question is unanswered for: {', '.join(deeds.unanswered)}.")
    if not deeds.immovable_classes:
        points.append("No asset class is marked as land or buildings, so the title-deed disclosure cannot be relied on.")
    for item in titles.value_notes(props):
        points.append(item)
    if cwip.not_estimated:
        points.append(f"No expected completion is recorded for delayed or over-cost project(s): {', '.join(cwip.not_estimated)}.")
    if cwip.projects or cwip_previous.projects:
        points.append("The date from which Schedule III ageing starts is not confirmed. A CA should choose before the ageing is used.")
    if chosen != statements_basis:
        points.append(f"These figures are on the {schedule_iii.BASIS_NAME[chosen]} basis, but the company's framework prepares "
                      f"its statements on the {schedule_iii.BASIS_NAME[statements_basis]} basis.")

    return ScheduleIiiOut(
        entity_id=entity_id, fy_start_year=fy_start_year, fy_label=fy_label(fy_start_year, month),
        previous_fy_label=fy_label(fy_start_year - 1, month), year_end=end, as_at=min(end, today), year_has_ended=today > end,
        basis=chosen, statements_basis=statements_basis, framework=entity.framework, open_points=points,
        ppe_note=PpeNoteOut.model_validate(note), cwip=cwip, cwip_previous=cwip_previous, title_deeds=deeds,
        reconciliation=ReconciliationFactOut.model_validate(run) if run else None)


@router.get("/comparatives", response_model=list[ComparativeOut])
def list_comparatives(entity_id: int, fy_start_year: FyYear, basis: BasisName, db: Db, _: User) -> list:
    """Typed-in figures for one year (the year they are for) and basis."""
    get_entity(db, entity_id)
    return schedule_iii.comparatives(db, entity_id, fy_start_year, basis)


@router.post("/comparatives", response_model=ComparativeOut, status_code=201)
def record_comparative(body: ComparativeIn, db: Db, user: Annotated[AppUser, Depends(writer)]):
    return schedule_iii.record_comparative(db, user.id, **body.model_dump())
