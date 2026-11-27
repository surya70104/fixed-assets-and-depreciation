"""Endpoints: verification programmes, the assets selected, what was found, what was done, and coverage (Stage 9)."""
from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import current_user, writer
from app.db import get_db
from app.models import AppUser, AssetClass, VerificationProgramme
from app.schemas_verification import (
    AddAssetsIn, AddAssetsOut, CandidateOut, CoverageOut, HistoryEntryOut, ItemOut, ProgrammeIn, ProgrammeOut, ReportOut,
    ScanResultsIn, ScanResultsOut, TreatmentIn, TreatmentOut, VerificationIn, VerificationOut,
)
from app.services import components
from app.services import verification as service

router = APIRouter(prefix="/api/verification", tags=["Verification"])
Db = Annotated[Session, Depends(get_db, scope="function")]
User = Annotated[AppUser, Depends(current_user)]
Writer = Annotated[AppUser, Depends(writer)]


def _programme(p: VerificationProgramme) -> ProgrammeOut:
    return ProgrammeOut(id=p.id, entity_id=p.entity_id, name=p.name, cycle_start=p.cycle_start, cycle_months=p.cycle_months,
                        cycle_end=service.cycle_end(p), note=p.note)


def _report(db: Session, programme: VerificationProgramme) -> ReportOut:
    r = service.report(db, programme)
    classes = {c.id: c.code for c in db.scalars(select(AssetClass).where(AssetClass.entity_id == programme.entity_id))}
    last = service.last_verified_dates(db, programme.entity_id)

    def cover(c: service.Coverage) -> CoverageOut:
        return CoverageOut(count=c.count, cost=c.cost)

    items = [ItemOut(
        item_id=v.item.id, asset_id=v.asset.id, asset_code=v.asset.code, description=v.asset.description,
        asset_category=v.asset.asset_category, class_code=v.class_code, location=v.asset.location, quantity=v.asset.quantity,
        whole_cost=v.whole_cost, planned_by=v.item.planned_by, status=v.status, late=v.late, records_count=v.records_count,
        record=VerificationOut.model_validate(v.record) if v.record else None,
        treatment=TreatmentOut.model_validate(v.treatment) if v.treatment else None) for v in r.items]
    return ReportOut(
        programme=_programme(programme), as_on=r.as_on, long_cycle=r.long_cycle, required=cover(r.required),
        verified_in_cycle=cover(r.in_cycle), verified_late=cover(r.late),
        plan_coverage_pct=service.percent(r.in_cycle.count, r.required.count),
        plan_coverage_cost_pct=service.percent(r.in_cycle.cost, r.required.cost),
        register_total=cover(r.register), register_verified_in_cycle=cover(r.register_in_cycle),
        register_coverage_pct=service.percent(r.register_in_cycle.count, r.register.count),
        register_coverage_cost_pct=service.percent(r.register_in_cycle.cost, r.register.cost),
        open_discrepancies=sum(1 for v in r.items if v.status == service.OPEN_DISCREPANCY), ppe_facts=r.ppe, items=items,
        not_selected=[CandidateOut(
            asset_id=a.id, asset_code=a.code, description=a.description, class_code=classes.get(a.asset_class_id, "?"),
            location=a.location, whole_cost=components.evaluate(db, a).whole_cost, last_verified_on=last.get(a.id))
            for a in r.not_selected])


@router.post("/programmes", response_model=ProgrammeOut, status_code=201)
def create_programme(body: ProgrammeIn, db: Db, user: Writer) -> ProgrammeOut:
    return _programme(service.create_programme(db, user.id, **body.model_dump()))


@router.get("/programmes", response_model=list[ProgrammeOut])
def list_programmes(entity_id: int, db: Db, _: User) -> list[ProgrammeOut]:
    return [_programme(p) for p in service.list_programmes(db, entity_id)]


@router.get("/programmes/{programme_id}", response_model=ReportOut)
def get_report(programme_id: int, db: Db, _: User) -> ReportOut:
    """Coverage against the cycle, every selected asset with what was found and done, and the assets not selected."""
    return _report(db, service.get_programme(db, programme_id))


@router.delete("/programmes/{programme_id}", status_code=204)
def delete_programme(programme_id: int, db: Db, _: Writer) -> None:
    """Only while nothing has been recorded against it."""
    service.delete_programme(db, service.get_programme(db, programme_id))


@router.post("/programmes/{programme_id}/recheck", response_model=ReportOut)
def recheck(programme_id: int, db: Db, user: Writer) -> ReportOut:
    """Bring the findings up to date (needed once a cycle has ended with assets still unchecked)."""
    programme = service.get_programme(db, programme_id)
    service.sync_programme(db, programme, user.id)
    return _report(db, programme)


@router.post("/programmes/{programme_id}/items", response_model=AddAssetsOut, status_code=201)
def add_assets(programme_id: int, body: AddAssetsIn, db: Db, user: Writer) -> AddAssetsOut:
    return AddAssetsOut(added=service.add_assets(db, user.id, service.get_programme(db, programme_id), body.asset_ids, body.planned_by))


@router.delete("/items/{item_id}", status_code=204)
def remove_item(item_id: int, db: Db, user: Writer) -> None:
    service.remove_item(db, user.id, service.get_item(db, item_id))


@router.post("/items/{item_id}/verifications", response_model=VerificationOut, status_code=201)
def record_verification(item_id: int, body: VerificationIn, db: Db, user: Writer):
    return service.record_verification(db, user.id, service.get_item(db, item_id), **body.model_dump())


@router.post("/programmes/{programme_id}/scan-results", response_model=ScanResultsOut, status_code=201)
def import_scan_results(programme_id: int, body: ScanResultsIn, db: Db, user: Writer) -> ScanResultsOut:
    """Record scanned results for assets selected in the programme: all rows, or none."""
    rows = [service.ScanRow(**r.model_dump()) for r in body.rows]
    recorded = service.import_scan_results(db, user.id, service.get_programme(db, programme_id), rows)
    return ScanResultsOut(recorded=len(recorded), discrepancies=sum(1 for r in recorded if r.discrepancy_type))


@router.post("/items/{item_id}/treatments", response_model=TreatmentOut, status_code=201)
def record_treatment(item_id: int, body: TreatmentIn, db: Db, user: Writer):
    """What was done about the discrepancy in the latest verification, and whether a person judged it material."""
    return service.record_treatment(db, user.id, service.get_item(db, item_id), **body.model_dump())


@router.get("/items/{item_id}/history", response_model=list[HistoryEntryOut])
def item_history(item_id: int, db: Db, _: User) -> list[HistoryEntryOut]:
    service.get_item(db, item_id)
    return [HistoryEntryOut(record=VerificationOut.model_validate(r),
                            treatments=[TreatmentOut.model_validate(t) for t in service.treatments_of(db, r.id)])
            for r in service.records_of(db, item_id)]
