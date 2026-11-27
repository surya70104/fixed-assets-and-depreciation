"""Endpoints: asset classes, assets (including cut-over opening balances) and their books bases."""
from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import current_user, writer
from app.db import get_db
from app.models import Asset, AssetBasis, AssetClass, AppUser, Finding
from app.schemas_assets import AssetClassCreate, AssetClassOut, AssetCreate, AssetOut, BasisIn, BasisOut
from app.services import assets as service
from app.services import verification
from app.services.assets import AssetData, BasisData, ComponentData, ComponentOpeningData, OpeningBalanceData

router = APIRouter(prefix="/api")
Db = Annotated[Session, Depends(get_db, scope="function")]


def asset_out(db: Session, asset: Asset) -> AssetOut:
    bases = list(db.scalars(select(AssetBasis).where(AssetBasis.asset_id == asset.id).order_by(AssetBasis.basis)))
    item_ids = verification.open_item_ids(db, asset.id)
    open_findings = db.scalar(
        select(func.count()).select_from(Finding).where(
            Finding.entity_id == asset.entity_id, Finding.status == "open",
            ((Finding.subject_table == "asset") & (Finding.subject_id == asset.id))
            | ((Finding.subject_table == "asset_basis") & Finding.subject_id.in_([b.id for b in bases] or [0]))
            | ((Finding.subject_table == "verification_item") & Finding.subject_id.in_(item_ids or [0])),
        )
    )
    out = AssetOut.model_validate(asset)
    out.bases = [BasisOut.model_validate(b) for b in bases]
    out.open_findings = open_findings or 0
    return out


@router.post("/asset-classes", response_model=AssetClassOut, status_code=201, tags=["Assets"])
def create_asset_class(body: AssetClassCreate, db: Db, user: Annotated[AppUser, Depends(writer)]) -> AssetClass:
    return service.create_asset_class(db, user.id, **body.model_dump())


@router.get("/asset-classes", response_model=list[AssetClassOut], tags=["Assets"])
def list_asset_classes(entity_id: int, db: Db, _: Annotated[AppUser, Depends(current_user)]) -> list[AssetClass]:
    return list(db.scalars(select(AssetClass).where(AssetClass.entity_id == entity_id).order_by(AssetClass.code)))


@router.post("/assets", response_model=AssetOut, status_code=201, tags=["Assets"])
def register_asset(body: AssetCreate, db: Db, user: Annotated[AppUser, Depends(writer)]) -> AssetOut:
    """Register an asset. For a cut-over asset (already in use before you started), give `opening_balances`;
    for a new asset give `acquired_on` / `put_to_use_on` and the matching events are recorded for you."""
    data = AssetData(
        **body.model_dump(exclude={"bases", "opening_balances", "components"}),
        components=[ComponentData(
            code=c.code, description=c.description, cost=c.cost, bases=[BasisData(**b.model_dump()) for b in c.bases],
            opening_balances=[ComponentOpeningData(**o.model_dump()) for o in c.opening_balances]) for c in body.components],
        bases=[BasisData(**b.model_dump()) for b in body.bases],
        opening_balances=[OpeningBalanceData(**o.model_dump()) for o in body.opening_balances],
    )
    return asset_out(db, service.register_asset(db, user.id, data))


@router.get("/assets", response_model=list[AssetOut], tags=["Assets"])
def list_assets(
    entity_id: int, db: Db, _: Annotated[AppUser, Depends(current_user)],
    asset_category: Annotated[str | None, Query(pattern="^(ppe|intangible|rou)$")] = None,
) -> list[AssetOut]:
    stmt = select(Asset).where(Asset.entity_id == entity_id).order_by(Asset.code)
    if asset_category:
        stmt = stmt.where(Asset.asset_category == asset_category)
    return [asset_out(db, a) for a in db.scalars(stmt)]


@router.get("/assets/{asset_id}", response_model=AssetOut, tags=["Assets"])
def get_asset(asset_id: int, db: Db, _: Annotated[AppUser, Depends(current_user)]) -> AssetOut:
    return asset_out(db, service.get_asset(db, asset_id))


@router.put("/assets/{asset_id}/bases/{basis}", response_model=BasisOut, tags=["Assets"])
def put_basis(asset_id: int, basis: str, body: BasisIn, db: Db, user: Annotated[AppUser, Depends(writer)]) -> AssetBasis:
    """Create or replace one books basis. A life that differs from Schedule II with no justification raises a finding."""
    asset = service.get_asset(db, asset_id)
    if body.basis != basis:
        from app.errors import ServiceError
        raise ServiceError(422, "The basis in the URL and in the body must be the same")
    return service.upsert_basis(db, user.id, asset, BasisData(**body.model_dump()))
