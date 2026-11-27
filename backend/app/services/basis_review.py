"""The yearly review of useful life, residual value and depreciation method (Ind AS 16 paras 51 and 61; AS 10).

The app does not review anything. It lists the assets whose Ind AS basis has to be reviewed for a year, records who reviewed
them and when, and shows whether a change in estimate was made in that year. After the year has ended, assets with no recorded
review are reported as a finding. Freehold land is not depreciated and is left out.
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import findings
from app.engines.book_depreciation import fy_bounds
from app.errors import ServiceError
from app.models import Asset, AssetBasis, AssetBasisRevision, AssetEvent, BasisReview
from app.services.assets import get_entity
from app.services.events import effective_events

F_MISSING = "BASIS_REVIEW_MISSING"


def review_basis(framework: str) -> str:
    """The basis the company's statements are prepared on: Ind AS 16, or for an AS company the books basis it keeps under
    AS 10 (recorded as Schedule II)."""
    return "schedule_ii" if framework == "as" else "ind_as"


MIN_TEXT = 10


@dataclass
class ReviewRow:
    asset: Asset
    basis: AssetBasis
    review: BasisReview | None
    changed_in_year: bool


def _in_use_by(events: list[AssetEvent], asset: Asset, day: dt.date, basis: str) -> bool:
    if asset.split_on is not None and asset.split_on > day:
        return False  # not yet a separate part
    if any(e.event_type == "opening_balance" and e.basis == basis and e.occurred_on <= day for e in events):
        return True
    since = asset.available_for_use_on or asset.put_to_use_on
    return since is not None and since <= day


def rows_for(db: Session, entity_id: int, fy_start_year: int) -> tuple[list[ReviewRow], dt.date, dt.date]:
    """Every asset whose basis is due for review for that year: in use by the year end and still held at it."""
    entity = get_entity(db, entity_id)
    chosen = review_basis(entity.framework)
    start, end = fy_bounds(fy_start_year, entity.financial_year_start_month)
    reviews = {r.asset_id: r for r in db.scalars(select(BasisReview).where(
        BasisReview.entity_id == entity_id, BasisReview.fy_start_year == fy_start_year).order_by(BasisReview.id))}
    changed = set(db.scalars(select(AssetBasisRevision.asset_basis_id).where(
        AssetBasisRevision.entity_id == entity_id, AssetBasisRevision.kind == "estimate",
        AssetBasisRevision.effective_from >= start, AssetBasisRevision.effective_from <= end)))
    stmt = (select(Asset, AssetBasis).join(AssetBasis, AssetBasis.asset_id == Asset.id)
            .where(Asset.entity_id == entity_id, AssetBasis.basis == chosen, AssetBasis.method != "not_depreciated")
            .order_by(Asset.code))
    out = []
    for asset, basis in db.execute(stmt):
        if asset.disposed_on is not None and asset.disposed_on <= end:
            continue
        if not _in_use_by(effective_events(db, asset.id), asset, end, chosen):
            continue
        out.append(ReviewRow(asset, basis, reviews.get(asset.id), basis.id in changed))
    return out, start, end


def sync_year(db: Session, entity_id: int, fy_start_year: int, user_id: int | None = None) -> None:
    rows, _start, end = rows_for(db, entity_id, fy_start_year)
    pending = [r.asset.code for r in rows if r.review is None]
    table = f"basis_review:{fy_start_year}"
    if pending and dt.date.today() > end:
        label = f"{fy_start_year}-{str(fy_start_year + 1)[-2:]}"
        findings.raise_finding(
            db, entity_id=entity_id, finding_type=F_MISSING, severity="defect", subject_table=table, subject_id=entity_id,
            user_id=user_id,
            message=(f"No yearly review of useful life, residual value and method is recorded for {label} for {len(pending)} "
                     f"asset(s): {', '.join(pending)} (Ind AS 16 paras 51 and 61; AS 10 for an AS company)."),
            details={"financial_year": label, "assets": pending})
    else:
        findings.resolve_finding(db, entity_id=entity_id, finding_type=F_MISSING, subject_table=table, subject_id=entity_id)


def record(
    db: Session, user_id: int | None, *, entity_id: int, fy_start_year: int, asset_ids: list[int], reviewed_on: dt.date,
    reviewed_by: str, note: str,
) -> int:
    """Record one review for several assets. All are recorded or none. Returns how many."""
    rows, start, _end = rows_for(db, entity_id, fy_start_year)
    due = {r.asset.id: r for r in rows}
    who, text = (reviewed_by or "").strip(), (note or "").strip()
    if not who:
        raise ServiceError(422, "Say who carried out the review")
    if len(text) < MIN_TEXT:
        raise ServiceError(422, "Say what the review looked at and concluded, in at least 10 characters")
    if reviewed_on > dt.date.today() or reviewed_on < start:
        raise ServiceError(422, f"The review date must be between the start of that year ({start}) and today")
    ids = list(dict.fromkeys(asset_ids))
    unknown = [i for i in ids if i not in due]
    if unknown:
        raise ServiceError(422, f"These assets are not due for a review in that year: {unknown}")
    for asset_id in ids:
        db.add(BasisReview(entity_id=entity_id, asset_id=asset_id, fy_start_year=fy_start_year, reviewed_on=reviewed_on,
                           reviewed_by=who, note=text, created_by=user_id))
    db.flush()
    sync_year(db, entity_id, fy_start_year, user_id)
    return len(ids)
