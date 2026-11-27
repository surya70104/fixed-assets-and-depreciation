"""Endpoints: compute / recompute income-tax blocks and drill down into the assets behind every figure."""
from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.deps import current_user, writer
from app.db import get_db
from app.engines.tax_block import tax_year_label
from app.models import AppUser
from app.schemas_assets import BlockOut
from app.schemas_tax import (
    AdditionLineOut, BlockComputeIn, BlockComputeOut, BlockErrorOut, DeductionLineOut, EntityRecomputeOut, FiguresOut,
)
from app.services import tax_block as service

router = APIRouter(prefix="/api", tags=["Tax blocks"])
Db = Annotated[Session, Depends(get_db, scope="function")]


def _out(outcome: service.BlockOutcome) -> BlockComputeOut:
    r = outcome.result
    return BlockComputeOut(
        block=BlockOut.model_validate(outcome.block), tax_year_label=r.tax_year_label, opening_source=outcome.opening_source,
        in_sync=outcome.in_sync, figures=FiguresOut.model_validate(r),
        additions=[AdditionLineOut.model_validate(l) for l in r.addition_lines],
        deductions=[DeductionLineOut.model_validate(l) for l in r.deduction_lines],
        not_yet_put_to_use=outcome.not_yet_put_to_use, citations=outcome.citations, warnings=outcome.warnings,
    )


# NOTE: this static path is declared before the {block_id} paths so that "recompute" is never read as a block id.
@router.post("/blocks/recompute", response_model=EntityRecomputeOut)
def recompute_year(
    entity_id: int, db: Db, _: Annotated[AppUser, Depends(writer)],
    tax_year_start: Annotated[int, Query(ge=1990, le=2200, description="2026 means tax year 2026-27")],
) -> EntityRecomputeOut:
    """Recompute every block of an entity for one tax year, and list assets that have tax activity but no block."""
    done = service.recompute_entity_year(db, entity_id, tax_year_start)
    return EntityRecomputeOut(
        entity_id=entity_id, tax_year_start=tax_year_start, tax_year_label=tax_year_label(tax_year_start),
        blocks=[_out(o) for o in done.outcomes],
        errors=[BlockErrorOut(block_id=b.id, block_class_code=b.block_class_code, error=e) for b, e in done.errors],
        classes_without_block=done.classes_without_block, assets_without_block_class=done.assets_without_block_class,
    )


@router.post("/blocks/{block_id}/compute", response_model=BlockComputeOut)
def compute_block(
    block_id: int, db: Db, _: Annotated[AppUser, Depends(writer)], body: BlockComputeIn | None = None,
) -> BlockComputeOut:
    """Compute (or recompute) one block from the current events and SAVE the figures on it. The answer shows every asset
    inside the additions and deductions, with its day count. Run it again after correcting an event."""
    block = service.get_block(db, block_id)
    body = body or BlockComputeIn()
    return _out(service.compute_and_save(db, block, opening_wdv=body.opening_wdv,
                                         additional_dep_brought_forward=body.additional_dep_brought_forward))


@router.get("/blocks/{block_id}/drilldown", response_model=BlockComputeOut)
def block_drilldown(block_id: int, db: Db, _: Annotated[AppUser, Depends(current_user)]) -> BlockComputeOut:
    """The same drill-down computed fresh from today's events WITHOUT saving. `in_sync` tells you whether the figures saved
    on the block are out of date (for example after an event was corrected)."""
    return _out(service.evaluate_block(db, service.get_block(db, block_id)))
