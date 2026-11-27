"""Endpoints: asset classes, assets (including cut-over opening balances) and their books bases."""
from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import current_user, writer
from app.db import get_db
from app.models import Asset, AssetBasis, AssetClass, AppUser, Finding
from app.schemas_assets import (
    AssetClassCreate, AssetClassOut, AssetCreate, AssetOut, BasisIn, BasisOut, ParticularsIn, SplitIn, SplitOut, SplitRowOut,
    IndicatorIn, IndicatorOut,
)
from app.services import assets as service
from app.services import splits, verification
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


@router.patch("/assets/{asset_id}/particulars", response_model=AssetOut, tags=["Assets"])
def set_particulars(asset_id: int, body: ParticularsIn, db: Db, user: Annotated[AppUser, Depends(writer)]) -> AssetOut:
    """Record the quantity, or a location that was never recorded. A recorded location moves only through a transfer."""
    asset = service.get_asset(db, asset_id)
    service.set_particulars(db, user.id, asset, quantity=body.quantity, location=body.location)
    return asset_out(db, asset)


@router.post("/assets/{asset_id}/split", response_model=SplitOut, status_code=201, tags=["Assets"])
def split_asset(asset_id: int, body: SplitIn, db: Db, user: Annotated[AppUser, Depends(writer)]) -> SplitOut:
    """Split significant parts out of an asset that is already on the register, as at the first day of a financial year.
    Gross cost, accumulated depreciation and net block are divided; their totals do not change."""
    asset = service.get_asset(db, asset_id)
    parts = [splits.PartData(code=p.code, description=p.description, cost=p.cost, quantity=p.quantity,
                             lives=[splits.PartLife(**x.model_dump()) for x in p.lives]) for p in body.parts]
    children = splits.split_asset(db, user.id, asset, split_on=body.split_on, reason=body.reason, parts=parts)
    return SplitOut(asset=asset_out(db, asset), parts=[asset_out(db, c) for c in children])


@router.get("/assets/{asset_id}/splits", response_model=list[SplitRowOut], tags=["Assets"])
def list_splits(asset_id: int, db: Db, _: Annotated[AppUser, Depends(current_user)]) -> list:
    """The splits this asset took part in, as the asset that was split or as a part."""
    service.get_asset(db, asset_id)
    return splits.history_of(db, asset_id)


def _indicator(row) -> IndicatorOut:
    out = IndicatorOut.model_validate(row)
    out.source = service.indicator_source(row.category)
    return out


@router.get("/assets/{asset_id}/impairment-indicators", response_model=list[IndicatorOut], tags=["Assets"])
def list_indicators(asset_id: int, db: Db, _: Annotated[AppUser, Depends(current_user)]) -> list[IndicatorOut]:
    service.get_asset(db, asset_id)
    return [_indicator(r) for r in service.indicators_of(db, asset_id)]


@router.post("/assets/{asset_id}/impairment-indicators", response_model=IndicatorOut, status_code=201, tags=["Assets"])
def record_indicator(asset_id: int, body: IndicatorIn, db: Db, user: Annotated[AppUser, Depends(writer)]) -> IndicatorOut:
    """Log a sign of possible impairment. No recoverable amount is calculated."""
    return _indicator(service.record_indicator(db, user.id, service.get_asset(db, asset_id), **body.model_dump()))
