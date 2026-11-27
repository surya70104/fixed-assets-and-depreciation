from __future__ import annotations

import dataclasses
import datetime as dt
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.deps import current_user, writer
from app.db import get_db
from app.models import AppUser, Entity
from app.rules import library as rules
from app.schemas import EntityCreate, EntityOut, HealthOut, MeOut, RuleOut

router = APIRouter(prefix="/api")


@router.get("/health", response_model=HealthOut)
def health(db: Annotated[Session, Depends(get_db, scope="function")]) -> HealthOut:
    db.execute(text("SELECT 1"))
    return HealthOut(status="ok", database="ok")


@router.get("/me", response_model=MeOut)
def me(user: Annotated[AppUser, Depends(current_user)]) -> AppUser:
    """Who the X-User-Id header says you are, and what that role may do."""
    return user


@router.get("/rule-sets/{set_code}/rules", response_model=list[RuleOut])
def list_rules(
    set_code: str, on: dt.date, db: Annotated[Session, Depends(get_db, scope="function")], _: Annotated[AppUser, Depends(current_user)],
) -> list[RuleOut]:
    """Every rule of the sealed edition that applies on a date, with its citation (used for dropdowns and to show the law in force)."""
    try:
        found = rules.all_rules(db, set_code, on)
    except rules.RuleNotFoundError as exc:
        raise HTTPException(404, str(exc)) from None
    return [RuleOut(**dataclasses.asdict(f)) for f in found]


@router.get("/rules/{set_code}/{class_code}", response_model=RuleOut)
def lookup_rule(
    set_code: str,
    class_code: str,
    on: dt.date,
    db: Annotated[Session, Depends(get_db, scope="function")],
    _: Annotated[AppUser, Depends(current_user)],
) -> RuleOut:
    """Which rule applies on a date, and where it comes from (the edition and its citation)."""
    try:
        found = rules.rule(db, set_code, class_code, on)
    except rules.RuleNotFoundError as exc:
        raise HTTPException(404, str(exc)) from None
    return RuleOut(**dataclasses.asdict(found))


@router.get("/entities", response_model=list[EntityOut])
def list_entities(db: Annotated[Session, Depends(get_db, scope="function")], _: Annotated[AppUser, Depends(current_user)]) -> list[Entity]:
    return list(db.scalars(select(Entity).order_by(Entity.code)))


@router.post("/entities", response_model=EntityOut, status_code=201)
def create_entity(
    body: EntityCreate, db: Annotated[Session, Depends(get_db, scope="function")], _: Annotated[AppUser, Depends(writer)]
) -> Entity:
    entity = Entity(**body.model_dump())
    db.add(entity)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, f"An entity with code {body.code!r} already exists") from None
    return entity
