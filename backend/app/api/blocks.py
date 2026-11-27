"""Endpoints: income-tax blocks, and the findings the system has raised."""
from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import current_user, writer
from app.db import get_db
from app.models import AppUser, Block, Finding
from app.schemas_assets import BlockCreate, BlockOut, BlockPatch, FindingOut
from app.services import blocks as service

router = APIRouter(prefix="/api")
Db = Annotated[Session, Depends(get_db, scope="function")]


@router.post("/blocks", response_model=BlockOut, status_code=201, tags=["Blocks"])
def create_block(body: BlockCreate, db: Db, user: Annotated[AppUser, Depends(writer)]) -> Block:
    """Create the tax block for one class and one tax year. The rate and the rule edition come from the rule library,
    chosen by the tax year (2026 means 2026-27)."""
    return service.create_block(db, user.id, **body.model_dump())


@router.get("/blocks", response_model=list[BlockOut], tags=["Blocks"])
def list_blocks(
    entity_id: int, db: Db, _: Annotated[AppUser, Depends(current_user)], tax_year_start: int | None = None,
) -> list[Block]:
    stmt = select(Block).where(Block.entity_id == entity_id).order_by(Block.tax_year_start, Block.block_class_code)
    if tax_year_start is not None:
        stmt = stmt.where(Block.tax_year_start == tax_year_start)
    return list(db.scalars(stmt))


@router.get("/blocks/{block_id}", response_model=BlockOut, tags=["Blocks"])
def get_block(block_id: int, db: Db, _: Annotated[AppUser, Depends(current_user)]) -> Block:
    return service.get_block(db, block_id)


@router.patch("/blocks/{block_id}", response_model=BlockOut, tags=["Blocks"])
def patch_block(block_id: int, body: BlockPatch, db: Db, _: Annotated[AppUser, Depends(writer)]) -> Block:
    """Change the opening figures of a block that has not been computed yet."""
    return service.update_block(db, service.get_block(db, block_id), **body.model_dump())


@router.get("/findings", response_model=list[FindingOut], tags=["Findings"])
def list_findings(
    entity_id: int, db: Db, _: Annotated[AppUser, Depends(current_user)],
    status: Annotated[str | None, Query(pattern="^(open|resolved)$")] = None,
    finding_type: str | None = None, subject_id: int | None = None,
) -> list[Finding]:
    """Defects and warnings raised by the system. Open ones need action."""
    stmt = select(Finding).where(Finding.entity_id == entity_id).order_by(Finding.id)
    if status:
        stmt = stmt.where(Finding.status == status)
    if finding_type:
        stmt = stmt.where(Finding.finding_type == finding_type)
    if subject_id is not None:
        stmt = stmt.where(Finding.subject_id == subject_id)
    return list(db.scalars(stmt))
