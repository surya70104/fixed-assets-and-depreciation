"""Endpoints: ledger mappings, the locked Trial Balance view, reconciliation runs, and explaining findings."""
from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.adapters.trial_balance import TrialBalanceProvider
from app.api.deps import current_user, get_trial_balance_provider, writer
from app.db import get_db
from app.models import AppUser, AssetClass, Finding, LedgerMapping, ReconRun
from app.schemas import EntityOut
from app.schemas_assets import FindingOut
from app.schemas_recon import (
    ClassResultOut, EntitySettingsIn, LedgerMappingIn, LedgerMappingOut, ReconLineOut, ReconRunIn, ReconRunOut,
    ReconRunSummaryOut, ResolveIn, TbLineOut, TrialBalanceOut,
)
from app.services import reconciliation as service
from app.services.assets import get_entity

router = APIRouter(prefix="/api")
Db = Annotated[Session, Depends(get_db, scope="function")]
Provider = Annotated[TrialBalanceProvider, Depends(get_trial_balance_provider)]
User = Annotated[AppUser, Depends(current_user)]
Writer = Annotated[AppUser, Depends(writer)]


# ------------------------------------------------------------------------------------------------ entity settings ---
@router.patch("/entities/{entity_id}", response_model=EntityOut, tags=["Reconciliation"])
def update_entity(entity_id: int, body: EntitySettingsIn, db: Db, _: Writer):
    """Set the capitalisation threshold and/or the name the Financial Spine uses for this entity."""
    changes = {k: getattr(body, k) for k in body.model_fields_set}
    return service.update_entity_settings(db, entity_id, **changes)


# ------------------------------------------------------------------------------------------------ mappings ----------
@router.put("/ledger-mappings", response_model=LedgerMappingOut, tags=["Reconciliation"])
def put_mapping(body: LedgerMappingIn, db: Db, user: Writer):
    """Map one Trial Balance account to a role (gross block, accumulated depreciation, depreciation expense, disposal
    proceeds or CWIP) and an asset class. Sending the same account again changes its mapping."""
    return service.upsert_mapping(db, user.id, **body.model_dump())


@router.get("/ledger-mappings", response_model=list[LedgerMappingOut], tags=["Reconciliation"])
def get_mappings(entity_id: int, db: Db, _: User):
    return service.list_mappings(db, entity_id)


@router.delete("/ledger-mappings/{mapping_id}", status_code=204, tags=["Reconciliation"])
def remove_mapping(mapping_id: int, db: Db, _: Writer) -> None:
    service.delete_mapping(db, mapping_id)


# ------------------------------------------------------------------------------------------------ the TB view -------
@router.get("/spine/trial-balance", response_model=TrialBalanceOut, tags=["Reconciliation"])
def view_trial_balance(
    entity_id: int, fy_start_year: Annotated[int, Query(ge=1990, le=2200)], db: Db, provider: Provider, _: User,
) -> TrialBalanceOut:
    """The LOCKED Trial Balance the reconciliation would use, with each account's current mapping beside it. An unlocked
    Trial Balance is refused (409)."""
    entity = get_entity(db, entity_id)
    tb = service.fetch_locked_trial_balance(provider, entity, fy_start_year)
    mappings = {m.account_code: m for m in service.list_mappings(db, entity_id)}
    classes = {c.id: c.code for c in db.scalars(select(AssetClass).where(AssetClass.entity_id == entity_id))}
    lines = []
    for l in tb.lines:
        m = mappings.get(l.account_code)
        lines.append(TbLineOut(
            account_code=l.account_code, account_name=l.account_name, group_name=l.group_name, closing_balance=l.closing_balance,
            opening_balance=l.opening_balance, period_debit=l.period_debit, period_credit=l.period_credit,
            mapped_role=m.role if m else None, mapped_class_code=classes.get(m.asset_class_id) if m and m.asset_class_id else None))
    return TrialBalanceOut(source=tb.source, snapshot_ref=tb.snapshot_ref, entity_ref=tb.entity_ref, period_start=tb.period_start,
                           period_end=tb.period_end, locked_at=tb.locked_at, content_hash=tb.content_hash,
                           is_balanced=tb.is_balanced, lines=lines)


# ------------------------------------------------------------------------------------------------ runs --------------
def _run_out(db: Session, run: ReconRun) -> ReconRunOut:
    lines = service.run_lines(db, run.id)
    findings = service.findings_by_id(db, {l.finding_id for l in lines if l.finding_id})
    classes = {c.id: c.code for c in db.scalars(select(AssetClass).where(AssetClass.entity_id == run.entity_id))}
    grouped: dict[int | None, list[ReconLineOut]] = {}
    # Every reconciliation finding of this year and basis that is still open today (some, such as an unmapped Trial Balance
    # account, have no line in the table).
    prefix = f"{service.RECON_PREFIX}{run.fy_start_year}:{run.basis}:"
    open_now = db.scalar(select(func.count()).select_from(Finding).where(
        Finding.entity_id == run.entity_id, Finding.status == "open", Finding.fingerprint.startswith(prefix, autoescape=True))) or 0
    for l in lines:
        f = findings.get(l.finding_id) if l.finding_id else None
        grouped.setdefault(l.asset_class_id, []).append(ReconLineOut(
            id=l.id, check_code=l.check_code, asset_class_id=l.asset_class_id, subject_label=l.subject_label,
            line_item=l.line_item, register_amount=l.register_amount, ledger_amount=l.ledger_amount, difference=l.difference,
            status=l.status, message=l.message, finding_id=l.finding_id,
            finding_status=f.status if f else None, finding_resolution_kind=f.resolution_kind if f else None,
            finding_resolution_note=f.resolution_note if f else None))
    by_class = [ClassResultOut(asset_class_id=cid, class_code=classes.get(cid, "ENTITY") if cid is not None else "ENTITY", lines=ls)
                for cid, ls in sorted(grouped.items(), key=lambda kv: (kv[0] is None, classes.get(kv[0], "")))]
    base = ReconRunSummaryOut.model_validate(run).model_dump()
    return ReconRunOut(**base, tb_entity_ref=run.tb_entity_ref, tb_period_start=run.tb_period_start, tb_locked_at=run.tb_locked_at,
                       summary=run.summary, open_findings_now=open_now, by_class=by_class)


@router.post("/reconciliations/run", response_model=ReconRunOut, status_code=201, tags=["Reconciliation"])
def run_reconciliation(body: ReconRunIn, db: Db, provider: Provider, user: Writer) -> ReconRunOut:
    """Reconcile the register to the LOCKED Trial Balance: register vs ledger by class (gross block, accumulated depreciation,
    net block), the depreciation recomputation, additions and the capitalisation threshold, disposals, CWIP, and fully
    depreciated assets still in use. Every difference becomes a finding. An unlocked Trial Balance is refused (409)."""
    outcome = service.run_reconciliation(db, provider, user.id, **body.model_dump())
    return _run_out(db, outcome.run)


@router.get("/reconciliations", response_model=list[ReconRunSummaryOut], tags=["Reconciliation"])
def list_runs(entity_id: int, db: Db, _: User, fy_start_year: int | None = None, basis: str | None = None):
    stmt = select(ReconRun).where(ReconRun.entity_id == entity_id).order_by(ReconRun.id.desc())
    if fy_start_year is not None:
        stmt = stmt.where(ReconRun.fy_start_year == fy_start_year)
    if basis:
        stmt = stmt.where(ReconRun.basis == basis)
    return list(db.scalars(stmt))


@router.get("/reconciliations/{run_id}", response_model=ReconRunOut, tags=["Reconciliation"])
def get_run(run_id: int, db: Db, _: User) -> ReconRunOut:
    """One run, grouped by asset class, with every named difference and the current state of its finding."""
    return _run_out(db, service.get_run(db, run_id))


# ------------------------------------------------------------------------------------------------ explaining --------
@router.post("/findings/{finding_id}/resolve", response_model=FindingOut, tags=["Findings"])
def resolve_finding(finding_id: int, body: ResolveIn, db: Db, user: Writer) -> Finding:
    """Close an open reconciliation finding by writing down why the difference exists. The explanation is kept with who and when,
    and holds on later runs only while the numbers stay exactly the same."""
    return service.explain_finding(db, user.id, finding_id, body.note)
