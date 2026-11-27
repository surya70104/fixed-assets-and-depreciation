"""Endpoints: CWIP projects, what happened to them, and the ageing and completion schedules (Stage 11)."""
from __future__ import annotations

from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.deps import current_user, writer
from app.db import get_db
from app.engines import cwip as engine
from app.models import AppUser, CwipEvent, CwipProject
from app.schemas_cwip import (
    AgeingRowOut, AgeingTableOut, BucketsOut, CompletionRowOut, CwipCorrectionIn, CwipEventIn, CwipEventOut, CwipProjectRowOut,
    CwipReportOut, ProjectIn, ProjectOut,
)
from app.services import cwip as service

router = APIRouter(prefix="/api", tags=["CWIP"])
Db = Annotated[Session, Depends(get_db, scope="function")]
User = Annotated[AppUser, Depends(current_user)]
Writer = Annotated[AppUser, Depends(writer)]
FyYear = Annotated[int, Query(ge=1990, le=2200, description="2026 means financial year 2026-27")]
ZERO = Decimal(0)


def _buckets(amounts: dict[str, Decimal]) -> BucketsOut:
    return BucketsOut(total=sum(amounts.values(), ZERO), **amounts)


def _add(total: dict[str, Decimal], extra: dict[str, Decimal]) -> None:
    for key in engine.BUCKETS:
        total[key] += extra[key]


def report_out(db: Session, entity_id: int, fy_start_year: int) -> CwipReportOut:
    r = service.report(db, entity_id, fy_start_year)
    projects = []
    for v in r.projects:
        p, pos, asset = v.project, v.position, v.linked_asset
        projects.append(CwipProjectRowOut(
            **ProjectOut.model_validate(p).model_dump(), state=pos.state, cost_to_date=pos.cost_to_date, balance=pos.balance,
            overdue=pos.overdue, over_cost=pos.over_cost, expected_completion=pos.expected_completion,
            expected_cost=pos.expected_cost, closed_on=pos.closed_on, linked_asset_id=asset.id if asset else None,
            linked_asset_code=asset.code if asset else None, linked_asset_cost=asset.cost if asset else None,
            events_count=v.events_count))

    # Schedule III: capital work in progress and intangibles under development are shown separately, each split into
    # projects in progress and projects temporarily suspended
    tables = []
    for basis in engine.AGEING_BASES:
        for kind in ("ppe", "intangible"):
            total = dict.fromkeys(engine.BUCKETS, ZERO)
            rows = []
            for status in engine.OPEN_STATES:
                amounts = dict.fromkeys(engine.BUCKETS, ZERO)
                for v in r.projects:
                    if v.project.kind == kind and v.position.state == status:
                        _add(amounts, v.position.ageing[basis])
                _add(total, amounts)
                rows.append(AgeingRowOut(status=status, amounts=_buckets(amounts)))
            rows.append(AgeingRowOut(status="total", amounts=_buckets(total)))
            tables.append(AgeingTableOut(kind=kind, basis=basis, rows=rows))

    schedule, missing = [], []
    for v in r.projects:
        pos, p = v.position, v.project
        if not pos.needs_schedule:
            continue
        amounts = dict.fromkeys(engine.BUCKETS, ZERO)
        bucket = pos.completion_bucket
        if bucket:
            amounts[bucket] = pos.balance
        else:
            missing.append(p.code)
        schedule.append(CompletionRowOut(
            code=p.code, name=p.name, kind=p.kind, status=pos.state, overdue=pos.overdue, over_cost=pos.over_cost,
            original_plan_cost=p.original_plan_cost, planned_completion=p.planned_completion,
            expected_completion=pos.expected_completion, bucket=bucket, amounts=_buckets(amounts)))

    by_kind = {k: sum((v.position.balance for v in r.projects if v.project.kind == k), ZERO) for k in ("ppe", "intangible")}
    return CwipReportOut(
        fy_start_year=fy_start_year, as_at=r.as_at, balance_ppe=by_kind["ppe"], balance_intangible=by_kind["intangible"],
        balance_total=by_kind["ppe"] + by_kind["intangible"], projects=projects, ageing=tables, completion_schedule=schedule,
        not_estimated=missing)


def _event_out(row: CwipEvent, replaced: dict[int, int]) -> CwipEventOut:
    out = CwipEventOut.model_validate(row)
    out.superseded_by_event_id = replaced.get(row.id)
    out.is_effective = row.id not in replaced and not row.is_void
    return out


@router.get("/cwip", response_model=CwipReportOut)
def cwip_report(entity_id: int, fy_start_year: FyYear, db: Db, _: User) -> CwipReportOut:
    """Projects as at the year end (or today), the ageing tables on BOTH ageing bases, and the completion schedule."""
    return report_out(db, entity_id, fy_start_year)


@router.post("/cwip", response_model=ProjectOut, status_code=201)
def create_project(body: ProjectIn, db: Db, user: Writer) -> CwipProject:
    return service.create_project(db, user.id, **body.model_dump())


@router.post("/cwip/recheck", response_model=CwipReportOut)
def recheck(entity_id: int, fy_start_year: FyYear, db: Db, user: Writer) -> CwipReportOut:
    """Bring the findings up to date (needed when a project becomes overdue simply because time has passed)."""
    service.sync_entity(db, entity_id, user.id)
    return report_out(db, entity_id, fy_start_year)


@router.delete("/cwip/{project_id}", status_code=204)
def delete_project(project_id: int, db: Db, _: Writer) -> None:
    """Only while nothing has been recorded against it."""
    service.delete_project(db, service.get_project(db, project_id))


@router.get("/cwip/{project_id}/events", response_model=list[CwipEventOut])
def project_events(project_id: int, db: Db, _: User) -> list[CwipEventOut]:
    service.get_project(db, project_id)
    rows = service.all_events(db, project_id)
    replaced = service.superseded_by(rows)
    return [_event_out(r, replaced) for r in rows]


@router.post("/cwip/{project_id}/events", response_model=CwipEventOut, status_code=201)
def record_event(project_id: int, body: CwipEventIn, db: Db, user: Writer) -> CwipEventOut:
    row = service.record_event(db, user.id, service.get_project(db, project_id), **body.model_dump())
    return _event_out(row, {})


@router.post("/cwip-events/{event_id}/correct", response_model=CwipEventOut, status_code=201)
def correct_event(event_id: int, body: CwipCorrectionIn, db: Db, user: Writer) -> CwipEventOut:
    changes = body.model_dump(exclude_unset=True, exclude={"correction_reason", "void"})
    row = service.correct_event(db, user.id, service.get_event(db, event_id), changes, body.correction_reason, void=body.void)
    return _event_out(row, {})
