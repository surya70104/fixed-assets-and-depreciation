"""Endpoints: books depreciation schedules and disposal gains/losses (read-only; computed from the events each time)."""
from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.deps import current_user
from app.db import get_db
from app.models import AppUser
from app.schemas_depreciation import (
    AssetBookDepreciationOut, BasisScheduleOut, BasisTotalsOut, ClassTotalsOut, DisposalOut, EntityBookDepreciationOut,
    EntityRowOut, YearLineOut,
)
from app.services import book_depreciation as service

router = APIRouter(prefix="/api", tags=["Book depreciation"])
Db = Annotated[Session, Depends(get_db, scope="function")]
User = Annotated[AppUser, Depends(current_user)]
FyYear = Annotated[int, Query(ge=1990, le=2200, description="2026 means financial year 2026-27 (1 Apr 2026 - 31 Mar 2027)")]
BasisName = Literal["schedule_ii", "ind_as"]


def _line(line) -> YearLineOut:
    return YearLineOut.model_validate(line)


def _basis_out(result: service.BasisResult) -> BasisScheduleOut:
    return BasisScheduleOut(
        basis=result.basis, method=result.method, useful_life_years=result.useful_life_years, residual=result.residual,
        shift_type=result.shift_type, shift_multiplier=result.shift_multiplier, line=_line(result.line),
        history=[_line(l) for l in result.history] if result.history is not None else None,
    )


@router.get("/assets/{asset_id}/book-depreciation", response_model=AssetBookDepreciationOut)
def asset_book_depreciation(
    asset_id: int, fy_start_year: FyYear, db: Db, _: User, basis: BasisName | None = None, history: bool = False,
) -> AssetBookDepreciationOut:
    """Book depreciation of one asset for one financial year, per basis: opening WDV, additions, charge, disposals,
    book gain/loss and closing WDV. `history=true` adds every earlier year back to the asset's first year."""
    asset, results = service.asset_schedule(db, asset_id, fy_start_year, basis=basis, history=history)
    label = results[0].line.fy_label if results else str(fy_start_year)
    return AssetBookDepreciationOut(
        asset_id=asset.id, asset_code=asset.code, entity_id=asset.entity_id, fy_start_year=fy_start_year, fy_label=label,
        bases=[_basis_out(r) for r in results],
    )


@router.get("/book-depreciation", response_model=EntityBookDepreciationOut)
def entity_book_depreciation(
    entity_id: int, fy_start_year: FyYear, db: Db, _: User, basis: BasisName | None = None,
) -> EntityBookDepreciationOut:
    """The depreciation schedule of every asset of an entity for one financial year, with totals per basis and per class.
    An asset that cannot be computed is listed with its error and left out of the totals."""
    rows, label = service.entity_schedule(db, entity_id, fy_start_year, basis=basis)
    out_rows: list[EntityRowOut] = []
    for row in rows:
        base = dict(asset_id=row.asset.id, asset_code=row.asset.code, description=row.asset.description,
                    asset_class_code=row.class_code, asset_category=row.asset.asset_category)
        if row.error:
            out_rows.append(EntityRowOut(**base, error=row.error))
        for result in row.results:
            out_rows.append(EntityRowOut(**base, basis=result.basis, method=result.method, line=_line(result.line)))
    totals_out = []
    for basis_name, data in sorted(service.totals(rows).items()):
        by_class = [ClassTotalsOut(asset_class_code=code, **{k: v for k, v in d.items() if k != "by_class"})
                    for code, d in sorted(data["by_class"].items())]
        totals_out.append(BasisTotalsOut(basis=basis_name, by_class=by_class, **{k: v for k, v in data.items() if k != "by_class"}))
    return EntityBookDepreciationOut(
        entity_id=entity_id, fy_start_year=fy_start_year, fy_label=label, totals=totals_out, rows=out_rows,
        assets_with_errors=sum(1 for r in rows if r.error),
    )


@router.get("/book-depreciation/disposals", response_model=list[DisposalOut])
def book_disposals(
    entity_id: int, fy_start_year: FyYear, db: Db, _: User, basis: BasisName | None = None,
) -> list[DisposalOut]:
    """Assets disposed of in the financial year, with carrying amount and the book gain or loss on each."""
    rows, _label = service.entity_schedule(db, entity_id, fy_start_year, basis=basis)
    out: list[DisposalOut] = []
    for row in rows:
        for result in row.results:
            line = result.line
            if line.disposal_cost == 0 and line.consideration is None and line.book_gain_loss is None:
                continue
            if line.disposal_cost == 0:
                continue
            gain = line.book_gain_loss
            verdict = "unknown" if gain is None else ("gain" if gain > 0 else "loss" if gain < 0 else "nil")
            out.append(DisposalOut(
                asset_id=row.asset.id, asset_code=row.asset.code, basis=result.basis, disposal_date=row.asset.disposed_on,
                cost=line.disposal_cost, accumulated_depreciation=line.disposal_accumulated, carrying_amount=line.disposals,
                consideration=line.consideration, book_gain_loss=gain, result=verdict,
            ))
    return out
