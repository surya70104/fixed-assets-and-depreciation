"""Runs a reconciliation: fetches the LOCKED Trial Balance through the adapter, sums the register per asset class from the
Stage 4 books schedule, hands both to the pure engine, then stores the run and keeps the findings in step.

Findings behave like this (so nothing is lost and nothing is raised twice):
* A difference that is new -> a new OPEN finding.
* A difference that is still there on the next run -> the same open finding (its numbers are refreshed).
* A difference that has gone -> the finding is closed automatically as 'fixed'.
* A difference a person has explained in writing -> closed as 'explained'. It stays closed on later runs ONLY while the
  facts are identical; if the numbers change, a fresh finding is raised, because the explanation no longer covers them.
"""
from __future__ import annotations

import datetime as dt
from collections import defaultdict
from dataclasses import dataclass, field, replace
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.adapters.trial_balance import (
    FixtureTrialBalanceProvider, LockedTrialBalance, NoTrialBalanceProvider, TrialBalanceLine, TrialBalanceNotConnectedError, TrialBalanceNotFoundError, TrialBalanceNotLockedError, TrialBalanceProvider,
)
from app.config import get_settings
from app.engines import reconciliation as engine
from app.engines.book_depreciation import fy_bounds
from app.errors import ServiceError, not_found
from app.models import Asset, AssetClass, Entity, Finding, LedgerMapping, ReconLine, ReconRun
from app.rules.library import RuleNotFoundError  # noqa: F401  (re-exported for callers that catch both)
from app.services import cwip as cwip_service
from app.services.assets import get_entity
from app.services.book_depreciation import entity_schedule

RECON_PREFIX = "recon:"
F_ASSET_NOT_COMPUTABLE = "ASSET_NOT_COMPUTABLE"
F_MAPPED_ACCOUNT_MISSING = "MAPPED_ACCOUNT_MISSING_FROM_TB"
F_TB_ACCOUNT_NOT_MAPPED = "TB_ACCOUNT_NOT_MAPPED"
RECON_FINDING_TYPES = {
    engine.F_LEDGER_NOT_MAPPED, engine.F_REGISTER_LEDGER, engine.F_DEPRECIATION, engine.F_ADDITIONS, engine.F_BELOW_THRESHOLD,
    engine.F_ZERO_CONSIDERATION, engine.F_PROCEEDS, engine.F_DISPOSAL_COST, engine.F_LEDGER_DISPOSAL_NO_REGISTER, engine.F_CWIP,
    engine.F_CWIP_BALANCE,
    engine.F_FULLY_DEPRECIATED, engine.F_EXPENSED, F_ASSET_NOT_COMPUTABLE, F_MAPPED_ACCOUNT_MISSING, F_TB_ACCOUNT_NOT_MAPPED,
}
SENTINEL = object()


# ------------------------------------------------------------------------------------------------ entity settings ---
def update_entity_settings(db: Session, entity_id: int, *, capitalisation_threshold=SENTINEL, spine_ref=SENTINEL) -> Entity:
    entity = get_entity(db, entity_id)
    if capitalisation_threshold is not SENTINEL:
        entity.capitalisation_threshold = capitalisation_threshold
    if spine_ref is not SENTINEL:
        entity.spine_ref = spine_ref.strip() if spine_ref else None
    db.flush()
    db.refresh(entity)
    return entity


# ------------------------------------------------------------------------------------------------ mappings ----------
def upsert_mapping(
    db: Session, user_id: int | None, *, entity_id: int, account_code: str, role: str, asset_class_id: int | None, account_name: str | None,
) -> LedgerMapping:
    get_entity(db, entity_id)
    if role in ("gross_block", "accumulated_depreciation") and asset_class_id is None:
        raise ServiceError(422, f"A {role.replace('_', ' ')} account must be mapped to an asset class")
    if asset_class_id is not None:
        cls = db.get(AssetClass, asset_class_id)
        if cls is None or cls.entity_id != entity_id:
            raise ServiceError(422, f"Asset class {asset_class_id} does not exist for entity {entity_id}")
    mapping = db.scalars(select(LedgerMapping).where(LedgerMapping.entity_id == entity_id, LedgerMapping.account_code == account_code)).first()
    if mapping is None:
        mapping = LedgerMapping(entity_id=entity_id, account_code=account_code, created_by=user_id, role=role)
        db.add(mapping)
    mapping.role, mapping.asset_class_id = role, asset_class_id
    mapping.account_name = account_name or mapping.account_name
    db.flush()
    db.refresh(mapping)
    return mapping


def list_mappings(db: Session, entity_id: int) -> list[LedgerMapping]:
    return list(db.scalars(select(LedgerMapping).where(LedgerMapping.entity_id == entity_id).order_by(LedgerMapping.account_code)))


def delete_mapping(db: Session, mapping_id: int) -> None:
    mapping = db.get(LedgerMapping, mapping_id)
    if mapping is None:
        raise not_found("Ledger mapping", mapping_id)
    db.delete(mapping)
    db.flush()


# ------------------------------------------------------------------------------------------------ the TB ------------
def fetch_locked_trial_balance(provider: TrialBalanceProvider, entity: Entity, fy_start_year: int) -> LockedTrialBalance:
    """The LOCK GUARD: an unlocked Trial Balance is refused (409); a missing one is a 404."""
    _, fy_end = fy_bounds(fy_start_year, entity.financial_year_start_month)
    ref = entity.spine_ref or entity.code
    # the sample files, only when nothing real is connected AND this company was explicitly seeded as a demo
    if isinstance(provider, NoTrialBalanceProvider) and entity.uses_sample_trial_balance:
        provider = FixtureTrialBalanceProvider(get_settings().fixture_dir)
    try:
        return provider.get_locked_trial_balance(ref, fy_end)
    except TrialBalanceNotLockedError as exc:
        raise ServiceError(409, f"Cannot reconcile to an unlocked Trial Balance. {exc}") from None
    except TrialBalanceNotConnectedError as exc:
        raise ServiceError(404, str(exc)) from None
    except TrialBalanceNotFoundError as exc:
        raise ServiceError(404, f"No Trial Balance found. {exc}") from None


# ------------------------------------------------------------------------------------------------ the run -----------
@dataclass
class ClassLedgerAcc:
    gross: Decimal | None = None
    accumulated: Decimal | None = None
    additions: Decimal | None = None
    disposal_cost: Decimal | None = None
    movement_ok: bool = True
    expense: Decimal | None = None
    proceeds: Decimal | None = None
    cwip: Decimal | None = None


def _add(current: Decimal | None, value: Decimal) -> Decimal:
    return value if current is None else current + value


@dataclass
class RunOutcome:
    run: ReconRun
    lines: list[ReconLine]
    findings: dict[int, Finding]  # by id


def run_reconciliation(
    db: Session, provider: TrialBalanceProvider, user_id: int | None, *, entity_id: int, fy_start_year: int, basis: str,
) -> RunOutcome:
    entity = get_entity(db, entity_id)
    fy_start, fy_end = fy_bounds(fy_start_year, entity.financial_year_start_month)
    tb = fetch_locked_trial_balance(provider, entity, fy_start_year)  # refuses an unlocked TB before anything else happens
    mappings = list_mappings(db, entity_id)
    if not mappings:
        raise ServiceError(422, "No ledger accounts are mapped yet. Map the Trial Balance accounts to asset classes first "
                                "(PUT /api/ledger-mappings).")

    rows, _label = entity_schedule(db, entity_id, fy_start_year, basis=basis)  # also enforces the depreciation convention
    classes = {c.id: c for c in db.scalars(select(AssetClass).where(AssetClass.entity_id == entity_id))}

    # ---- the register, summed per class -----------------------------------------------------------------------------
    reg: dict[int, dict[str, Decimal | int]] = defaultdict(lambda: defaultdict(lambda: Decimal(0)))
    facts: list[engine.AssetFact] = []
    drafts: list[engine.FindingDraft] = []
    for row in rows:
        asset = row.asset
        result = next((r for r in row.results if r.basis == basis), None)
        if row.error or result is None:
            reason = row.error or f"The asset has no {basis} basis recorded, so it is not in the register totals."
            drafts.append(engine.FindingDraft(
                f"{F_ASSET_NOT_COMPUTABLE}:asset-{asset.id}", F_ASSET_NOT_COMPUTABLE, "defect", "asset", asset.id,
                f"{asset.code}: left out of the register totals: {reason}", {"reason": reason}))
            continue
        line = result.line
        acc = reg[asset.asset_class_id]
        acc["gross"] += line.closing_cost
        acc["accumulated"] += line.closing_accumulated
        acc["net"] += line.closing_wdv
        acc["charge"] += line.charge
        acc["additions"] += line.additions
        acc["revaluation_increase"] += max(line.revaluation_cost_change, Decimal(0))
        acc["revaluation_decrease"] += max(-line.revaluation_cost_change, Decimal(0))
        disposed = line.disposal_cost > 0
        if disposed:
            acc["disposal_cost"] += line.disposal_cost
            acc["consideration"] += line.consideration or Decimal(0)
            acc["disposal_count"] = int(acc.get("disposal_count", 0)) + 1
        facts.append(engine.AssetFact(
            asset_id=asset.id, code=asset.code, class_id=asset.asset_class_id,
            class_code=classes[asset.asset_class_id].code if asset.asset_class_id in classes else "?",
            additions=line.additions, put_to_use_on=asset.put_to_use_on, closing_cost=line.closing_cost,
            closing_wdv=line.closing_wdv, residual=result.residual, disposed_in_year=disposed,
            consideration=line.consideration if disposed else None, active=line.closing_cost > 0))

    facts = _whole_asset_additions(facts, {row.asset.id: row.asset for row in rows})

    # ---- the locked trial balance, summed per class through the mappings ----------------------------------------------
    by_code: dict[str, TrialBalanceLine] = {l.account_code: l for l in tb.lines}
    led: dict[int, ClassLedgerAcc] = defaultdict(ClassLedgerAcc)
    entity_acc = ClassLedgerAcc()
    mapped_codes: set[str] = set()
    mapped_groups: set[str] = set()
    review: list[tuple[str, str, Decimal]] = []
    for m in mappings:
        mapped_codes.add(m.account_code)
        tbl = by_code.get(m.account_code)
        if tbl is None:
            drafts.append(engine.FindingDraft(
                f"LEDGER_MAPPING:missing:{m.id}", F_MAPPED_ACCOUNT_MISSING, "warning", "ledger_mapping", m.id,
                f"Account {m.account_code!r} is mapped as {m.role.replace('_', ' ')} but is not in the locked Trial Balance "
                f"({tb.snapshot_ref}); it was counted as nil.", {"account_code": m.account_code, "role": m.role}))
            balance = Decimal(0)
        else:
            balance = tbl.closing_balance
            # an expense account under review does not make its neighbours fixed asset accounts
            if tbl.group_name and m.role != "expense_review":
                mapped_groups.add(tbl.group_name)
        if m.role == "expense_review":
            review.append((m.account_code, (tbl.account_name if tbl is not None else m.account_name) or "", balance))
            continue
        target = led[m.asset_class_id] if m.asset_class_id is not None else entity_acc
        if m.role == "gross_block":
            target.gross = _add(target.gross, balance)
            if tbl is not None and tbl.period_debit is not None and tbl.period_credit is not None:
                target.additions = _add(target.additions, tbl.period_debit)
                target.disposal_cost = _add(target.disposal_cost, tbl.period_credit)
            elif tbl is not None:
                target.movement_ok = False
        elif m.role == "accumulated_depreciation":
            target.accumulated = _add(target.accumulated, -balance)  # a credit balance is held as a positive amount
        elif m.role == "depreciation_expense":
            target.expense = _add(target.expense, balance)
        elif m.role == "disposal_proceeds":
            target.proceeds = _add(target.proceeds, -balance)
        elif m.role == "cwip":
            target.cwip = _add(target.cwip, balance)

    # ---- hand both sides to the pure engine --------------------------------------------------------------------------
    class_ids = set(reg) | set(led)
    figures = []
    for cid in sorted(class_ids, key=lambda i: classes[i].code if i in classes else ""):
        r, l = reg.get(cid, {}), led.get(cid, ClassLedgerAcc())
        # land normally has no accumulated depreciation account. That is nil, not missing - unless the register says otherwise.
        if classes[cid].is_land and l.accumulated is None and l.gross is not None and not r.get("accumulated"):
            l = replace(l, accumulated=Decimal(0))
        figures.append(engine.ClassFigures(
            class_id=cid, class_code=classes[cid].code, class_name=classes[cid].name,
            gross_block=r.get("gross", Decimal(0)), accumulated_depreciation=r.get("accumulated", Decimal(0)),
            net_block=r.get("net", Decimal(0)), charge=r.get("charge", Decimal(0)), additions=r.get("additions", Decimal(0)),
            disposal_cost=r.get("disposal_cost", Decimal(0)), disposal_consideration=r.get("consideration", Decimal(0)),
            disposal_count=int(r.get("disposal_count", 0)),
            revaluation_increase=r.get("revaluation_increase", Decimal(0)),
            revaluation_decrease=r.get("revaluation_decrease", Decimal(0)),
            ledger_gross=l.gross, ledger_accumulated=l.accumulated,
            ledger_additions=l.additions if l.movement_ok else None, ledger_disposal_cost=l.disposal_cost if l.movement_ok else None,
            ledger_expense=l.expense, ledger_proceeds=l.proceeds, ledger_cwip=l.cwip))
    config = engine.ReconConfig(entity_id, fy_start, fy_end, entity.capitalisation_threshold)
    entity_ledgers = engine.EntityLedgers(entity_acc.expense, entity_acc.proceeds, entity_acc.cwip,
                                          cwip_service.balance_at(db, entity_id, fy_end), tuple(review))
    result = engine.reconcile(figures, entity_ledgers, facts, config)
    drafts = list(result.findings) + drafts

    # ---- accounts that sit beside mapped ones but are not mapped themselves ---------------------------------------------
    unmapped = [l for l in tb.lines if l.account_code not in mapped_codes and l.group_name in mapped_groups and l.closing_balance != 0]
    for l in unmapped:
        drafts.append(engine.FindingDraft(
            f"LEDGER_MAPPING:unmapped:{l.account_code}", F_TB_ACCOUNT_NOT_MAPPED, "warning", "entity", entity_id,
            f"Trial Balance account {l.account_code!r} ({l.account_name}) has a balance of {l.closing_balance} in the same group as "
            "mapped fixed asset accounts but is not mapped.", {"account_code": l.account_code, "balance": str(l.closing_balance)}))

    # ---- findings: open, keep, explain or close ----------------------------------------------------------------------
    prefix = f"{RECON_PREFIX}{fy_start_year}:{basis}:"
    fingerprints = {d.key: prefix + d.key for d in drafts}
    existing_open = {f.fingerprint: f for f in db.scalars(select(Finding).where(
        Finding.entity_id == entity_id, Finding.status == "open", Finding.fingerprint.startswith(prefix, autoescape=True)))}
    explained: dict[str, Finding] = {}
    for f in db.scalars(select(Finding).where(Finding.entity_id == entity_id, Finding.status == "resolved",
                                              Finding.resolution_kind == "explained", Finding.fingerprint.startswith(prefix, autoescape=True))
                        .order_by(Finding.id)):
        explained[f.fingerprint] = f  # the latest explanation wins

    live: dict[str, Finding] = {}
    status_of: dict[str, str] = {}
    for d in drafts:
        fp = fingerprints[d.key]
        if fp in existing_open:
            f = existing_open[fp]
            if f.message != d.message or f.details != d.details:
                f.message, f.details = d.message, d.details
            live[d.key], status_of[d.key] = f, "open"
        elif fp in explained and explained[fp].details == d.details:
            live[d.key], status_of[d.key] = explained[fp], "explained"
        else:
            f = Finding(entity_id=entity_id, finding_type=d.finding_type, severity=d.severity, subject_table=d.subject_table,
                        subject_id=d.subject_id, message=d.message, details=d.details, fingerprint=fp, created_by=user_id)
            db.add(f)
            live[d.key], status_of[d.key] = f, "open"
    db.flush()
    now = dt.datetime.now(dt.timezone.utc)
    current = set(fingerprints.values())
    for fp, f in existing_open.items():
        if fp not in current:
            f.status, f.resolved_at, f.resolution_kind = "resolved", now, "fixed"
            f.resolution_note = "The condition was no longer present at the next reconciliation run."
    db.flush()

    open_count = sum(1 for s in status_of.values() if s == "open")
    explained_count = sum(1 for s in status_of.values() if s == "explained")

    # ---- store the run and its lines ----------------------------------------------------------------------------------
    run = ReconRun(
        entity_id=entity_id, fy_start_year=fy_start_year, basis=basis, status="differences" if open_count else "clean",
        tb_source=tb.source, tb_snapshot_ref=tb.snapshot_ref, tb_content_hash=tb.content_hash, tb_entity_ref=tb.entity_ref,
        tb_period_start=tb.period_start, tb_period_end=tb.period_end, tb_locked_at=tb.locked_at,
        differences_count=open_count, created_by=user_id,
        summary={
            "open_findings": open_count, "explained_findings": explained_count, "tb_accounts": len(tb.lines),
            "unmapped_tb_accounts": len(unmapped), "mappings": len(mappings),
            "checks": _check_counts(result.lines),
            "register": {k: str(sum((f_.__getattribute__(k) for f_ in figures), Decimal(0)))
                         for k in ("gross_block", "accumulated_depreciation", "net_block", "charge", "additions")},
        })
    db.add(run)
    db.flush()
    stored: list[ReconLine] = []
    for l in result.lines:
        f = live.get(l.finding_key) if l.finding_key else None
        status = "explained" if l.finding_key and status_of.get(l.finding_key) == "explained" else l.status
        row = ReconLine(
            recon_run_id=run.id, entity_id=entity_id, check_code=l.check_code, asset_class_id=l.class_id,
            subject_label=l.subject_label, line_item=l.line_item, register_amount=l.register_amount, ledger_amount=l.ledger_amount,
            difference=l.difference, status=status, message=l.message, finding_id=f.id if f else None, created_by=user_id)
        db.add(row)
        stored.append(row)
    db.flush()
    db.refresh(run)
    return RunOutcome(run, stored, {f.id: f for f in live.values()})


def _whole_asset_additions(facts: list[engine.AssetFact], assets: dict[int, Asset]) -> list[engine.AssetFact]:
    """A motor is not a small purchase because it is booked as a component: its additions count with its asset's."""
    parts: dict[int, Decimal] = defaultdict(lambda: Decimal(0))
    present = {f.asset_id for f in facts}
    for f in facts:
        a = assets[f.asset_id]
        if a.is_component and a.parent_asset_id in present:
            parts[a.parent_asset_id] += f.additions
    out = []
    for f in facts:
        a = assets[f.asset_id]
        if a.is_component and a.parent_asset_id in present:
            f = replace(f, threshold_additions=Decimal(0))
        elif f.asset_id in parts:
            f = replace(f, threshold_additions=f.additions + parts[f.asset_id])
        out.append(f)
    return out


def _check_counts(lines) -> dict[str, dict[str, int]]:
    counts: dict[str, dict[str, int]] = {}
    for l in lines:
        counts.setdefault(l.check_code, {})
        counts[l.check_code][l.status] = counts[l.check_code].get(l.status, 0) + 1
    return counts


# ------------------------------------------------------------------------------------------------ reading ------------
def get_run(db: Session, run_id: int) -> ReconRun:
    run = db.get(ReconRun, run_id)
    if run is None:
        raise not_found("Reconciliation run", run_id)
    return run


def run_lines(db: Session, run_id: int) -> list[ReconLine]:
    return list(db.scalars(select(ReconLine).where(ReconLine.recon_run_id == run_id).order_by(ReconLine.id)))


def findings_by_id(db: Session, ids: set[int]) -> dict[int, Finding]:
    if not ids:
        return {}
    return {f.id: f for f in db.scalars(select(Finding).where(Finding.id.in_(ids)))}


# ------------------------------------------------------------------------------------------------ explaining ---------
def explain_finding(db: Session, user_id: int, finding_id: int, note: str) -> Finding:
    """Close an open reconciliation finding by recording WHY the difference exists. The explanation is kept with who and when."""
    finding = db.get(Finding, finding_id)
    if finding is None:
        raise not_found("Finding", finding_id)
    if not finding.fingerprint.startswith(RECON_PREFIX) or finding.finding_type not in RECON_FINDING_TYPES:
        raise ServiceError(422, "Only reconciliation findings can be explained. Other findings are closed by fixing their cause.")
    if finding.status != "open":
        raise ServiceError(409, "This finding is already resolved")
    if len((note or "").strip()) < 10:
        raise ServiceError(422, "An explanation needs at least a sentence (10 characters): say what the difference is and why")
    finding.status, finding.resolution_kind = "resolved", "explained"
    finding.resolution_note, finding.resolved_by = note.strip(), user_id
    finding.resolved_at = dt.datetime.now(dt.timezone.utc)
    db.flush()
    db.refresh(finding)
    return finding
