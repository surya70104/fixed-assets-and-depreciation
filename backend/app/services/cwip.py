"""Connects the pure CWIP engine to the database (Stage 11).

* The original plan never changes. Everything else is an append-only event; a mistake is replaced or voided with a reason.
* Capitalising closes the project. The app does not create the asset: link the register asset it became, or a finding says
  the cost has left work in progress without reaching the register.
* Part capitalisation is not supported (enter separately completing parts as separate projects).
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app import findings
from app.engines import cwip as engine
from app.engines.book_depreciation import fy_bounds
from app.errors import ServiceError, not_found
from app.models import Asset, CwipEvent, CwipProject
from app.money import format_inr
from app.services.assets import get_entity

F_NO_ESTIMATE = "CWIP_COMPLETION_NOT_ESTIMATED"
F_NOT_IN_REGISTER = "CWIP_CAPITALISED_NOT_IN_REGISTER"
F_LATE_CAPITALISATION = "CWIP_CAPITALISED_AFTER_PUT_TO_USE"
SUBJECT = "cwip"
MIN_TEXT = 10
NEEDS_REASON = ("suspend", "estimate", "write_off")


def get_project(db: Session, project_id: int) -> CwipProject:
    row = db.get(CwipProject, project_id)
    if row is None:
        raise not_found("CWIP project", project_id)
    return row


def all_events(db: Session, project_id: int) -> list[CwipEvent]:
    return list(db.scalars(select(CwipEvent).where(CwipEvent.cwip_id == project_id).order_by(CwipEvent.occurred_on, CwipEvent.id)))


def superseded_by(rows: list[CwipEvent]) -> dict[int, int]:
    return {r.supersedes_event_id: r.id for r in rows if r.supersedes_event_id is not None}


def effective_rows(rows: list[CwipEvent]) -> list[CwipEvent]:
    replaced = superseded_by(rows)
    return [r for r in rows if r.id not in replaced and not r.is_void]


def _engine_event(r: CwipEvent) -> engine.Event:
    return engine.Event(r.id, r.event_type, r.occurred_on, r.amount, r.expected_completion, r.expected_cost, r.asset_id, r.note)


def plan_of(p: CwipProject) -> engine.Plan:
    return engine.Plan(p.started_on, p.original_plan_cost, p.planned_completion)


def position(db: Session, project: CwipProject, as_at: dt.date) -> engine.Position:
    return engine.position(plan_of(project), [_engine_event(r) for r in effective_rows(all_events(db, project.id))], as_at)


def projects_of(db: Session, entity_id: int) -> list[CwipProject]:
    return list(db.scalars(select(CwipProject).where(CwipProject.entity_id == entity_id).order_by(CwipProject.code)))


def balance_at(db: Session, entity_id: int, as_at: dt.date) -> Decimal | None:
    """The CWIP register total (both kinds) on a date. None when the company records no projects at all."""
    projects = projects_of(db, entity_id)
    if not projects:
        return None
    return sum((position(db, p, as_at).balance for p in projects), Decimal(0))


@dataclass
class ProjectView:
    project: CwipProject
    position: engine.Position
    linked_asset: Asset | None
    events_count: int


@dataclass
class Report:
    fy_start_year: int
    as_at: dt.date
    projects: list[ProjectView]  # every project started by the date, whatever its state


def report(db: Session, entity_id: int, fy_start_year: int, *, on: dt.date | None = None) -> Report:
    """As at the year end, or today while the year is still running."""
    entity = get_entity(db, entity_id)
    _, fy_end = fy_bounds(fy_start_year, entity.financial_year_start_month)
    as_at = on or min(fy_end, dt.date.today())
    views = []
    for project in projects_of(db, entity_id):
        if project.started_on > as_at:
            continue
        pos = position(db, project, as_at)
        views.append(ProjectView(project, pos, db.get(Asset, pos.asset_id) if pos.asset_id else None,
                                 len(all_events(db, project.id))))
    return Report(fy_start_year, as_at, views)


# ------------------------------------------------------------------------------------------------ findings ----------
def sync_project(db: Session, project: CwipProject, user_id: int | None = None) -> None:
    today = dt.date.today()
    pos = position(db, project, today)
    common = dict(entity_id=project.entity_id, subject_table=SUBJECT, subject_id=project.id)

    if pos.needs_schedule and pos.completion_bucket is None:
        why = [w for w, on in (("is past its original completion date", pos.overdue),
                               ("has cost more than its original plan", pos.over_cost)) if on]
        findings.raise_finding(
            db, finding_type=F_NO_ESTIMATE, severity="defect", user_id=user_id, **common,
            message=(f"{project.code}: the project {' and '.join(why)}, so Schedule III needs a completion schedule, but no "
                     "expected completion date after today has been recorded."),
            details={"overdue": pos.overdue, "over_cost": pos.over_cost, "balance": str(pos.balance)})
    else:
        findings.resolve_finding(db, finding_type=F_NO_ESTIMATE, **common)

    asset = db.get(Asset, pos.asset_id) if pos.asset_id else None
    if pos.state == engine.CAPITALISED and asset is None:
        findings.raise_finding(
            db, finding_type=F_NOT_IN_REGISTER, severity="defect", user_id=user_id, **common,
            message=(f"{project.code}: {format_inr(pos.cost_to_date)} was capitalised on {pos.closed_on} but no register asset "
                     "is linked. Register the asset, then correct the capitalisation to link it."))
    else:
        findings.resolve_finding(db, finding_type=F_NOT_IN_REGISTER, **common)

    if pos.state == engine.CAPITALISED and asset is not None and asset.put_to_use_on and asset.put_to_use_on < pos.closed_on:
        findings.raise_finding(
            db, finding_type=F_LATE_CAPITALISATION, severity="warning", user_id=user_id, **common,
            message=(f"{project.code}: {asset.code} was put to use on {asset.put_to_use_on} but the cost stayed in work in "
                     f"progress until {pos.closed_on}. That overstates CWIP and understates depreciation for the time between."),
            details={"asset_id": asset.id, "put_to_use_on": asset.put_to_use_on.isoformat()})
    else:
        findings.resolve_finding(db, finding_type=F_LATE_CAPITALISATION, **common)


def sync_entity(db: Session, entity_id: int, user_id: int | None = None) -> None:
    for project in projects_of(db, entity_id):
        sync_project(db, project, user_id)


def sync_asset(db: Session, asset: Asset, user_id: int | None = None) -> None:
    """A linked asset's dates changed."""
    ids = set(db.scalars(select(CwipEvent.cwip_id).where(CwipEvent.asset_id == asset.id)))
    for project_id in sorted(ids):
        sync_project(db, db.get(CwipProject, project_id), user_id)


# ------------------------------------------------------------------------------------------------ writing ------------
def create_project(
    db: Session, user_id: int | None, *, entity_id: int, kind: str, code: str, name: str, started_on: dt.date,
    original_plan_cost: Decimal, planned_completion: dt.date,
) -> CwipProject:
    get_entity(db, entity_id)
    if not code.strip() or not name.strip():
        raise ServiceError(422, "A project needs a code and a name")
    if started_on > dt.date.today():
        raise ServiceError(422, "The start date cannot be in the future")
    if planned_completion < started_on:
        raise ServiceError(422, "The planned completion date cannot be before the start date")
    row = CwipProject(entity_id=entity_id, kind=kind, code=code.strip(), name=name.strip(), started_on=started_on,
                      original_plan_cost=original_plan_cost, planned_completion=planned_completion, created_by=user_id)
    db.add(row)
    try:
        db.flush()
    except IntegrityError:
        raise ServiceError(409, f"A CWIP project with code {code.strip()!r} already exists for this company") from None
    sync_project(db, row, user_id)
    db.refresh(row)
    return row


def delete_project(db: Session, project: CwipProject) -> None:
    if all_events(db, project.id):
        raise ServiceError(409, "This project has recorded events, so it is part of the history and cannot be deleted")
    for kind in (F_NO_ESTIMATE, F_NOT_IN_REGISTER, F_LATE_CAPITALISATION):
        findings.resolve_finding(db, entity_id=project.entity_id, finding_type=kind, subject_table=SUBJECT, subject_id=project.id)
    db.delete(project)
    db.flush()


def _validate(db: Session, project: CwipProject, values: dict) -> dict:
    """Check one event's own fields, and return them cleaned."""
    kind = values["event_type"]
    v = dict(values)
    v["note"] = (v.get("note") or "").strip() or None
    if v["occurred_on"] > dt.date.today():
        raise ServiceError(422, "The date cannot be in the future")
    if kind == "spend":
        if v.get("amount") is None or v["amount"] <= 0:
            raise ServiceError(422, "Spending needs an amount above zero")
    elif v.get("amount") is not None:
        raise ServiceError(422, "An amount is entered only on a spend (capitalising moves the whole cost)")
    if kind == "estimate":
        if v.get("expected_completion") is None or v["expected_completion"] <= v["occurred_on"]:
            raise ServiceError(422, "A revised estimate needs an expected completion date after the date of the estimate")
    elif v.get("expected_completion") is not None or v.get("expected_cost") is not None:
        raise ServiceError(422, "Expected completion and cost are entered only on a revised estimate")
    if kind in NEEDS_REASON and len(v["note"] or "") < MIN_TEXT:
        raise ServiceError(422, f"A {kind.replace('_', ' ')} needs its reason, in at least 10 characters")
    if v.get("asset_id") is not None:
        if kind != "capitalise":
            raise ServiceError(422, "A register asset is linked only when capitalising")
        asset = db.get(Asset, v["asset_id"])
        if asset is None or asset.entity_id != project.entity_id:
            raise ServiceError(422, f"Asset {v['asset_id']} does not exist for this company")
        if asset.is_component:
            raise ServiceError(422, f"{asset.code} is a component: link the asset it is part of")
        if asset.asset_category != project.kind:
            raise ServiceError(422, f"{asset.code} is {asset.asset_category}, but this project builds {project.kind}")
    return v


def _check_story(project: CwipProject, rows: list[CwipEvent]) -> None:
    try:
        engine.check_timeline(plan_of(project), [_engine_event(r) for r in rows])
    except engine.CwipError as exc:
        raise ServiceError(422, str(exc)) from None


def _insert(db: Session, user_id: int | None, project: CwipProject, row: CwipEvent) -> CwipEvent:
    db.add(row)
    try:
        db.flush()
    except IntegrityError as exc:
        raise ServiceError(409, f"The event could not be recorded: {exc.orig}") from None
    _check_story(project, effective_rows(all_events(db, project.id)))  # a refusal rolls the new row back
    sync_project(db, project, user_id)
    db.refresh(row)
    return row


def record_event(db: Session, user_id: int | None, project: CwipProject, **values) -> CwipEvent:
    v = _validate(db, project, values)
    return _insert(db, user_id, project, CwipEvent(entity_id=project.entity_id, cwip_id=project.id, created_by=user_id, **v))


def correct_event(db: Session, user_id: int | None, old: CwipEvent, changes: dict, reason: str, *, void: bool) -> CwipEvent:
    project = get_project(db, old.cwip_id)
    if old.id not in {r.id for r in effective_rows(all_events(db, project.id))}:
        raise ServiceError(409, "That event has already been replaced or voided; correct the latest version instead")
    if len((reason or "").strip()) < MIN_TEXT:
        raise ServiceError(422, "A correction needs its reason, in at least 10 characters")
    fields = ("occurred_on", "amount", "expected_completion", "expected_cost", "asset_id", "note")
    if set(changes) - set(fields):
        raise ServiceError(422, f"These fields cannot be corrected: {sorted(set(changes) - set(fields))}")
    if void and changes:
        raise ServiceError(422, "Voiding removes the event: give no new values")
    if not void and not changes:
        raise ServiceError(422, "Say what changes, or void the event")
    values = {"event_type": old.event_type, **{f: getattr(old, f) for f in fields}, **changes}
    if not void:
        values = _validate(db, project, values)
    return _insert(db, user_id, project, CwipEvent(
        entity_id=project.entity_id, cwip_id=project.id, supersedes_event_id=old.id, is_void=void,
        correction_reason=reason.strip(), created_by=user_id, **values))


def get_event(db: Session, event_id: int) -> CwipEvent:
    row = db.get(CwipEvent, event_id)
    if row is None:
        raise not_found("CWIP event", event_id)
    return row
