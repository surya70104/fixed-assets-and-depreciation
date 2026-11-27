"""Endpoints: the append-only event stream and its corrections."""
from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import current_user, writer
from app.db import get_db
from app.errors import not_found
from app.models import AppUser, AssetEvent
from app.schemas_assets import EventCorrection, EventCreate, EventOut
from app.services import events as service
from app.services.assets import get_asset
from app.services.events import EventData

router = APIRouter(prefix="/api")
Db = Annotated[Session, Depends(get_db, scope="function")]


def _out(event: AssetEvent, replaced_by: dict[int, int]) -> EventOut:
    out = EventOut.model_validate(event)
    out.is_effective = event.id not in replaced_by
    out.superseded_by_event_id = replaced_by.get(event.id)
    return out


@router.get("/assets/{asset_id}/events", response_model=list[EventOut], tags=["Events"])
def list_events(
    asset_id: int, db: Db, _: Annotated[AppUser, Depends(current_user)], include_superseded: bool = True,
) -> list[EventOut]:
    """The history of an asset. `is_effective` is false for events a later correction has replaced."""
    get_asset(db, asset_id)
    replaced_by = service.superseded_by(db, asset_id)
    return [_out(e, replaced_by) for e in service.all_events(db, asset_id) if include_superseded or e.id not in replaced_by]


@router.post("/assets/{asset_id}/events", response_model=EventOut, status_code=201, tags=["Events"])
def post_event(asset_id: int, body: EventCreate, db: Db, user: Annotated[AppUser, Depends(writer)]) -> EventOut:
    """Record something that happened to the asset (acquire, commission, improve, revalue, impair, transfer, dispose,
    or an opening_balance for a cut-over)."""
    asset = get_asset(db, asset_id)
    event = service.post_event(db, user.id, asset, EventData(**body.model_dump()))
    return _out(event, service.superseded_by(db, asset_id))


@router.post("/events/{event_id}/correct", response_model=EventOut, status_code=201, tags=["Events"])
def correct_event(event_id: int, body: EventCorrection, db: Db, user: Annotated[AppUser, Depends(writer)]) -> EventOut:
    """Correct an event (for example a changed put-to-use date). The old event is kept and marked superseded; the
    asset's dates follow the new one."""
    old = db.get(AssetEvent, event_id)
    if old is None:
        raise not_found("Event", event_id)
    asset = get_asset(db, old.asset_id)
    changes = body.model_dump(exclude_unset=True, exclude={"correction_reason"})
    event = service.correct_event(db, user.id, asset, old, changes, body.correction_reason)
    return _out(event, service.superseded_by(db, asset.id))
