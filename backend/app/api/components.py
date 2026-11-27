"""Endpoints: component thresholds, which assets need a component assessment, and recording that assessment (Stage 8)."""
from __future__ import annotations

import datetime as dt
from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import current_user, writer
from app.db import get_db
from app.models import AppUser, AssetClass, ComponentAssessment, ComponentPolicy
from app.schemas_components import (
    AssessmentIn, AssessmentOut, ComponentPolicyIn, ComponentPolicyOut, ComponentRowOut, ComponentShareOut, ComponentStatusOut,
)
from app.services import components as service
from app.services.assets import get_asset, get_entity

router = APIRouter(prefix="/api", tags=["Components"])
Db = Annotated[Session, Depends(get_db, scope="function")]
User = Annotated[AppUser, Depends(current_user)]
Writer = Annotated[AppUser, Depends(writer)]


def _status(db: Session, entity_id: int) -> ComponentStatusOut:
    get_entity(db, entity_id)
    today = dt.date.today()
    checks = service.entity_checks(db, entity_id, on=today)
    classes = db.scalars(select(AssetClass).where(AssetClass.entity_id == entity_id).order_by(AssetClass.code))
    unconfigured = [c.code for c in classes if not c.is_land and service.policy_in_force(db, c.id, today) is None]
    rows = [ComponentRowOut(
        asset_id=c.asset.id, code=c.asset.code, description=c.asset.description, asset_class_id=c.asset.asset_class_id,
        class_code=c.class_code, component_state=c.asset.component_state, component_basis=c.asset.component_basis, check=c.check,
        main_part_cost=c.main_part_cost, whole_cost=c.whole_cost,
        cost_threshold=c.policy.cost_threshold if c.policy else None,
        part_pct_guidance=c.policy.part_pct_guidance if c.policy else None,
        policy_effective_from=c.policy.effective_from if c.policy else None,
        components=[ComponentShareOut.model_validate(s) for s in c.components], assessed_cost=c.assessed_cost,
        cost_changed_since_assessment=c.cost_changed_since_assessment, finding_id=c.finding_id) for c in checks]
    return ComponentStatusOut(
        entity_id=entity_id, as_on=today, needs_assessment=sum(1 for c in checks if c.check == service.NEEDS),
        not_configured=sum(1 for c in checks if c.check == service.NOT_CONFIGURED), not_configured_classes=unconfigured, rows=rows)


@router.post("/component-policies", response_model=ComponentPolicyOut, status_code=201)
def set_policy(body: ComponentPolicyIn, db: Db, user: Writer) -> ComponentPolicy:
    """Set the component threshold for an asset class from a date. Earlier entries are kept; the latest one that has started
    applies. Every asset of the class is re-checked straight away."""
    return service.set_policy(db, user.id, **body.model_dump())


@router.get("/component-policies", response_model=list[ComponentPolicyOut])
def list_policies(entity_id: int, db: Db, _: User) -> list[ComponentPolicy]:
    return service.list_policies(db, entity_id)


@router.get("/component-status", response_model=ComponentStatusOut)
def component_status(entity_id: int, db: Db, _: User) -> ComponentStatusOut:
    """Every whole asset with its component state, the threshold in force today, and whether it needs an assessment."""
    return _status(db, entity_id)


@router.post("/component-status/refresh", response_model=ComponentStatusOut)
def refresh_component_status(entity_id: int, db: Db, user: Writer) -> ComponentStatusOut:
    """Re-check every asset and bring the findings up to date (needed when a future-dated threshold starts to apply)."""
    get_entity(db, entity_id)
    service.sync_entity(db, entity_id, user.id)
    return _status(db, entity_id)


@router.post("/assets/{asset_id}/component-assessment", response_model=AssessmentOut, status_code=201)
def record_assessment(asset_id: int, body: AssessmentIn, db: Db, user: Writer) -> ComponentAssessment:
    return service.assess(db, user.id, get_asset(db, asset_id), state=body.state, basis=body.basis)


@router.get("/assets/{asset_id}/component-assessments", response_model=list[AssessmentOut])
def assessment_history(asset_id: int, db: Db, _: User) -> list[ComponentAssessment]:
    get_asset(db, asset_id)
    return service.history(db, asset_id)
