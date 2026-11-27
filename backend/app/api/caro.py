"""Endpoints: the CARO 3(i) pack, whether CARO applies, and the benami representation (Stage 12)."""
from __future__ import annotations

import datetime as dt
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.deps import current_user, writer
from app.api.property import revaluation_out
from app.db import get_db
from app.models import AppUser, CaroBenami, Entity
from app.schemas import EntityOut
from app.schemas_caro import (
    BenamiIn, BenamiLimbOut, BenamiOut, CaroPackOut, CaroStatusIn, ProperRecordsOut, RevaluationLimbOut, TitleLimbOut,
    VerificationLimbOut,
)
from app.services import caro
from app.services.assets import get_entity

router = APIRouter(prefix="/api", tags=["CARO 3(i)"])
Db = Annotated[Session, Depends(get_db, scope="function")]
User = Annotated[AppUser, Depends(current_user)]
Writer = Annotated[AppUser, Depends(writer)]
FyYear = Annotated[int, Query(ge=1990, le=2200, description="2026 means financial year 2026-27")]
BasisName = Literal["schedule_ii", "ind_as"]


@router.put("/entities/{entity_id}/caro-status", response_model=EntityOut)
def set_caro_status(entity_id: int, body: CaroStatusIn, db: Db, _: Writer) -> Entity:
    """Record whether CARO applies to the company, and why. A person decides this; the app does not."""
    return caro.set_status(db, get_entity(db, entity_id), body.caro_status, body.caro_basis)


@router.get("/caro-pack", response_model=CaroPackOut)
def caro_pack(entity_id: int, fy_start_year: FyYear, db: Db, _: User, basis: BasisName | None = None) -> CaroPackOut:
    """The facts behind the five limbs of clause 3(i). Without a basis, the one the company's framework uses."""
    p = caro.build(db, entity_id, fy_start_year, basis)
    head = dict(
        entity_id=p.entity.id, fy_start_year=p.fy_start_year, year_start=p.year_start, year_end=p.year_end, as_at=p.as_at,
        year_has_ended=dt.date.today() > p.year_end, basis=p.basis, caro_status=p.entity.caro_status,
        caro_basis=p.entity.caro_basis, blocked_reason=p.blocked_reason)
    if p.blocked_reason:
        return CaroPackOut(**head, proper_records=None, physical_verification=None, title_deeds=None, revaluation=None,
                           benami=None)
    r = p.revaluation
    return CaroPackOut(
        **head, proper_records=ProperRecordsOut.model_validate(p.proper_records),
        physical_verification=VerificationLimbOut.model_validate(p.physical_verification),
        title_deeds=TitleLimbOut.model_validate(p.title_deeds),
        revaluation=RevaluationLimbOut(
            status=r.status, missing=r.missing, review=r.review, revalued_during_year=r.revalued_during_year,
            valuer_basis=r.valuer_basis, report=revaluation_out(r.report)),
        benami=BenamiLimbOut.model_validate(p.benami))


@router.post("/caro-benami", response_model=BenamiOut, status_code=201)
def record_benami(body: BenamiIn, db: Db, user: Writer) -> CaroBenami:
    """Record what the company represents about benami proceedings for a year. A new entry replaces the earlier one."""
    row = caro.record_benami(db, user.id, **body.model_dump())
    db.refresh(row)
    return row


@router.get("/caro-benami", response_model=list[BenamiOut])
def benami_history(entity_id: int, fy_start_year: FyYear, db: Db, _: User) -> list[CaroBenami]:
    get_entity(db, entity_id)
    return caro.benami_history(db, entity_id, fy_start_year)
