"""Physical verification (Stage 9; specification section 5 and CARO 3(i)(b)).

A PROGRAMME is one cycle's plan: a start date, a length in months and the assets selected. A person records who checked each
asset, when, and what they found; for every discrepancy a person records whether it is material and what was done.

* Verification never changes the register. A missing asset stays in it until someone records a disposal there.
* Records are append-only. A mistake is corrected by a new record with a reason; the latest one counts.
* A difference between what was seen and what the register says (not found, other location, other quantity) cannot be saved
  without being recorded as a discrepancy.
* The app does not decide what is material, whether the cycle is a "reasonable interval", or write the CARO answer. It reports
  the facts those judgements need.
* Physical items only: PPE and right-of-use assets. Components are verified with their asset. Intangibles are not selectable.
"""
from __future__ import annotations

import calendar
import datetime as dt
from dataclasses import dataclass, field
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app import findings
from app.errors import ServiceError, not_found
from app.models import (
    Asset, AssetClass, Finding, Verification, VerificationItem, VerificationProgramme, VerificationTreatment,
)
from app.money import round_money
from app.services import components
from app.services.assets import get_entity

F_OPEN = "VERIFICATION_DISCREPANCY_OPEN"
F_INCOMPLETE = "VERIFICATION_INCOMPLETE"
ITEM_TABLE = "verification_item"
PROGRAMME_TABLE = "verification_programme"

PHYSICAL = ("ppe", "rou")
LONG_CYCLE_MONTHS = 36  # a warning, not a rule: ICAI guidance expects verification at least once in three years where impracticable
MIN_TEXT = 10

PENDING = "pending"
OVERDUE = "overdue"
VERIFIED = "verified"
OPEN_DISCREPANCY = "open_discrepancy"
DEALT_WITH = "dealt_with"
DISPOSED_UNVERIFIED = "disposed_unverified"


def cycle_end(programme: VerificationProgramme) -> dt.date:
    """The last day of the cycle: the day before the same date `cycle_months` later."""
    months = programme.cycle_start.month - 1 + programme.cycle_months
    year, month = programme.cycle_start.year + months // 12, months % 12 + 1
    day = programme.cycle_start.day
    last = calendar.monthrange(year, month)[1]
    if day > last:  # e.g. 31 January plus one month: the cycle runs to the end of February
        return dt.date(year, month, last)
    return dt.date(year, month, day) - dt.timedelta(days=1)


# ------------------------------------------------------------------------------------------------ reading ------------
def get_programme(db: Session, programme_id: int) -> VerificationProgramme:
    row = db.get(VerificationProgramme, programme_id)
    if row is None:
        raise not_found("Verification programme", programme_id)
    return row


def get_item(db: Session, item_id: int) -> VerificationItem:
    row = db.get(VerificationItem, item_id)
    if row is None:
        raise not_found("Programme item", item_id)
    return row


def list_programmes(db: Session, entity_id: int) -> list[VerificationProgramme]:
    return list(db.scalars(select(VerificationProgramme).where(VerificationProgramme.entity_id == entity_id)
                           .order_by(VerificationProgramme.cycle_start.desc(), VerificationProgramme.id.desc())))


def items_of(db: Session, programme_id: int) -> list[VerificationItem]:
    return list(db.scalars(select(VerificationItem).where(VerificationItem.programme_id == programme_id).order_by(VerificationItem.id)))


def records_of(db: Session, item_id: int) -> list[Verification]:
    return list(db.scalars(select(Verification).where(Verification.item_id == item_id).order_by(Verification.id)))


def treatments_of(db: Session, verification_id: int) -> list[VerificationTreatment]:
    return list(db.scalars(select(VerificationTreatment).where(VerificationTreatment.verification_id == verification_id)
                           .order_by(VerificationTreatment.id)))


def _eligibility_problem(asset: Asset, programme: VerificationProgramme) -> str | None:
    if asset.entity_id != programme.entity_id:
        return "does not belong to this company"
    if asset.is_component:
        return "is a component: it is verified together with its asset"
    if asset.asset_category not in PHYSICAL:
        return "is intangible: there is nothing to verify physically"
    if asset.disposed_on is not None and asset.disposed_on < programme.cycle_start:
        return f"was disposed of on {asset.disposed_on}, before the cycle began"
    if asset.acquired_on is not None and asset.acquired_on > cycle_end(programme):
        return f"was acquired on {asset.acquired_on}, after the cycle ends"
    return None


def last_verified_dates(db: Session, entity_id: int) -> dict[int, dt.date]:
    """For each asset, the date of the most recent verification that found it (in any programme, latest record of each item)."""
    latest: dict[int, tuple[int, Verification]] = {}
    stmt = (select(VerificationItem.asset_id, Verification).join(Verification, Verification.item_id == VerificationItem.id)
            .where(VerificationItem.entity_id == entity_id).order_by(Verification.id))
    for asset_id, record in db.execute(stmt):
        latest[record.item_id] = (asset_id, record)
    out: dict[int, dt.date] = {}
    for asset_id, record in latest.values():
        if record.found and (asset_id not in out or record.verified_on > out[asset_id]):
            out[asset_id] = record.verified_on
    return out


def eligible_assets(db: Session, programme: VerificationProgramme) -> list[Asset]:
    assets = db.scalars(select(Asset).where(Asset.entity_id == programme.entity_id).order_by(Asset.code))
    return [a for a in assets if _eligibility_problem(a, programme) is None]


@dataclass
class ItemView:
    item: VerificationItem
    asset: Asset
    class_code: str
    whole_cost: Decimal
    status: str
    late: bool
    record: Verification | None
    treatment: VerificationTreatment | None
    records_count: int


@dataclass
class Coverage:
    count: int = 0
    cost: Decimal = Decimal(0)

    def add(self, cost: Decimal) -> None:
        self.count += 1
        self.cost += cost


@dataclass
class Report:
    programme: VerificationProgramme
    end: dt.date
    as_on: dt.date
    long_cycle: bool
    items: list[ItemView]
    required: Coverage = field(default_factory=Coverage)  # selected, less those disposed of before anyone checked them
    in_cycle: Coverage = field(default_factory=Coverage)  # required AND checked within the cycle
    late: Coverage = field(default_factory=Coverage)
    register: Coverage = field(default_factory=Coverage)  # every physical asset of the cycle, selected or not
    register_in_cycle: Coverage = field(default_factory=Coverage)
    not_selected: list[Asset] = field(default_factory=list)
    ppe: dict[str, int] = field(default_factory=dict)  # the facts behind CARO 3(i)(b), property, plant and equipment only


def percent(part: int | Decimal, whole: int | Decimal) -> Decimal | None:
    """None when there is nothing to cover: 'no assets' is not 0% and not 100%."""
    return None if not whole else round_money(Decimal(part) * 100 / Decimal(whole))


def _view(db: Session, programme: VerificationProgramme, item: VerificationItem, asset: Asset, class_code: str, today: dt.date) -> ItemView:
    records = records_of(db, item.id)
    record = records[-1] if records else None
    treatment = None
    late = False
    if record is None:
        # only a disposal DURING the cycle excuses the check: one made after the cycle ended does not hide a missed asset
        gone = asset.disposed_on is not None and asset.disposed_on <= min(today, cycle_end(programme))
        status = DISPOSED_UNVERIFIED if gone else OVERDUE if today > cycle_end(programme) else PENDING
    else:
        late = record.verified_on > cycle_end(programme)
        if record.discrepancy_type is None:
            status = VERIFIED
        else:
            history = treatments_of(db, record.id)
            treatment = history[-1] if history else None
            status = DEALT_WITH if treatment is not None and treatment.status == "dealt_with" else OPEN_DISCREPANCY
    return ItemView(item=item, asset=asset, class_code=class_code, whole_cost=components.evaluate(db, asset).whole_cost,
                    status=status, late=late, record=record, treatment=treatment, records_count=len(records))


def report(db: Session, programme: VerificationProgramme, *, on: dt.date | None = None) -> Report:
    today = on or dt.date.today()
    classes = {c.id: c.code for c in db.scalars(select(AssetClass).where(AssetClass.entity_id == programme.entity_id))}
    views = [_view(db, programme, item, asset, classes.get(asset.asset_class_id, "?"), today)
             for item in items_of(db, programme.id) for asset in [db.get(Asset, item.asset_id)]]
    views.sort(key=lambda v: v.asset.code)
    out = Report(programme=programme, end=cycle_end(programme), as_on=today,
                 long_cycle=programme.cycle_months > LONG_CYCLE_MONTHS, items=views)
    by_asset = {v.asset.id: v for v in views}
    for v in views:
        if v.status == DISPOSED_UNVERIFIED:
            continue
        out.required.add(v.whole_cost)
        if v.record is not None:
            (out.late if v.late else out.in_cycle).add(v.whole_cost)

    ppe = dict.fromkeys(("in_register", "selected", "verified_in_cycle", "discrepancies", "material", "not_material",
                         "materiality_not_decided", "material_dealt_with", "material_open", "books_adjusted"), 0)
    for asset in eligible_assets(db, programme):
        v = by_asset.get(asset.id)
        if v is not None and v.status == DISPOSED_UNVERIFIED:
            continue
        cost = v.whole_cost if v else components.evaluate(db, asset).whole_cost
        checked = v is not None and v.record is not None and not v.late
        out.register.add(cost)
        if checked:
            out.register_in_cycle.add(cost)
        if v is None:
            out.not_selected.append(asset)
        if asset.asset_category == "ppe":
            ppe["in_register"] += 1
            ppe["selected"] += v is not None
            ppe["verified_in_cycle"] += checked
    for v in views:
        if v.asset.asset_category != "ppe" or v.record is None or v.record.discrepancy_type is None:
            continue
        ppe["discrepancies"] += 1
        materiality = v.treatment.materiality if v.treatment else "not_decided"
        ppe["materiality_not_decided" if materiality == "not_decided" else materiality] += 1
        if materiality == "material":
            ppe["material_dealt_with" if v.status == DEALT_WITH else "material_open"] += 1
        if v.treatment and v.treatment.books_adjusted:
            ppe["books_adjusted"] += 1
    out.ppe = ppe
    return out


# ------------------------------------------------------------------------------------------------ findings ----------
def sync_programme(db: Session, programme: VerificationProgramme, user_id: int | None = None) -> None:
    """Raise or close the findings of one programme."""
    result = report(db, programme)
    for v in result.items:
        common = dict(entity_id=programme.entity_id, subject_table=ITEM_TABLE, subject_id=v.item.id)
        if v.status == OPEN_DISCREPANCY:
            findings.raise_finding(
                db, finding_type=F_OPEN, severity="defect", user_id=user_id, **common,
                message=(f"{v.asset.code}: physical verification on {v.record.verified_on} ({programme.name}) found a "
                         f"{v.record.discrepancy_type} discrepancy that has not been dealt with: {v.record.discrepancy_note}"),
                details={"programme_id": programme.id, "asset_id": v.asset.id, "discrepancy_type": v.record.discrepancy_type,
                         "verification_id": v.record.id})
        else:
            findings.resolve_finding(db, finding_type=F_OPEN, **common)
    missed = [v.asset.code for v in result.items if v.status == OVERDUE]
    common = dict(entity_id=programme.entity_id, subject_table=PROGRAMME_TABLE, subject_id=programme.id)
    if missed:
        findings.raise_finding(
            db, finding_type=F_INCOMPLETE, severity="defect", user_id=user_id, **common,
            message=(f"{programme.name}: the cycle ended on {result.end} and {len(missed)} selected asset(s) have not been "
                     f"verified: {', '.join(missed)}"),
            details={"cycle_end": result.end.isoformat(), "assets": missed})
    else:
        findings.resolve_finding(db, finding_type=F_INCOMPLETE, **common)


def sync_asset(db: Session, asset: Asset, user_id: int | None = None) -> None:
    """An asset's events changed (it may have been disposed of): re-check the programmes it is in."""
    ids = set(db.scalars(select(VerificationItem.programme_id).where(VerificationItem.asset_id == asset.id)))
    for programme_id in sorted(ids):
        sync_programme(db, db.get(VerificationProgramme, programme_id), user_id)


def open_item_ids(db: Session, asset_id: int) -> list[int]:
    return list(db.scalars(select(VerificationItem.id).where(VerificationItem.asset_id == asset_id)))


# ------------------------------------------------------------------------------------------------ writing ------------
def create_programme(
    db: Session, user_id: int | None, *, entity_id: int, name: str, cycle_start: dt.date, cycle_months: int, note: str | None = None,
) -> VerificationProgramme:
    get_entity(db, entity_id)
    if not name.strip():
        raise ServiceError(422, "A programme needs a name")
    row = VerificationProgramme(entity_id=entity_id, name=name.strip(), cycle_start=cycle_start, cycle_months=cycle_months,
                                note=(note or "").strip() or None, created_by=user_id)
    db.add(row)
    try:
        db.flush()
    except IntegrityError:
        raise ServiceError(409, f"A programme called {name.strip()!r} already exists for this company") from None
    db.refresh(row)
    return row


def delete_programme(db: Session, programme: VerificationProgramme) -> None:
    items = items_of(db, programme.id)
    if any(records_of(db, i.id) for i in items):
        raise ServiceError(409, "This programme has verification records, so it is part of the history and cannot be deleted")
    findings.resolve_finding(db, entity_id=programme.entity_id, finding_type=F_INCOMPLETE,
                             subject_table=PROGRAMME_TABLE, subject_id=programme.id)
    for item in items:
        db.delete(item)
    db.flush()
    db.delete(programme)
    db.flush()


def add_assets(
    db: Session, user_id: int | None, programme: VerificationProgramme, asset_ids: list[int], planned_by: dt.date | None = None,
) -> int:
    """Select assets for the programme. All are added or none. Already selected ones are skipped. Returns how many were added."""
    if planned_by is not None and not programme.cycle_start <= planned_by <= cycle_end(programme):
        raise ServiceError(422, f"The planned date must fall inside the cycle ({programme.cycle_start} to {cycle_end(programme)})")
    have = {i.asset_id for i in items_of(db, programme.id)}
    chosen: list[Asset] = []
    for asset_id in dict.fromkeys(asset_ids):
        asset = db.get(Asset, asset_id)
        if asset is None or asset.entity_id != programme.entity_id:
            raise ServiceError(422, f"Asset {asset_id} does not exist for this company")
        problem = _eligibility_problem(asset, programme)
        if problem:
            raise ServiceError(422, f"{asset.code} {problem}")
        if asset_id not in have:
            chosen.append(asset)
    for asset in chosen:
        db.add(VerificationItem(entity_id=programme.entity_id, programme_id=programme.id, asset_id=asset.id,
                                planned_by=planned_by, created_by=user_id))
    db.flush()
    sync_programme(db, programme, user_id)
    return len(chosen)


def remove_item(db: Session, user_id: int | None, item: VerificationItem) -> None:
    if records_of(db, item.id):
        raise ServiceError(409, "This asset has verification records in the programme, so it cannot be removed from it")
    programme = get_programme(db, item.programme_id)
    db.delete(item)
    db.flush()
    sync_programme(db, programme, user_id)


def record_verification(
    db: Session, user_id: int | None, item: VerificationItem, *, verified_by: str, verified_on: dt.date, found: bool,
    observed_location: str | None = None, observed_quantity: Decimal | None = None, discrepancy_type: str | None = None,
    discrepancy_note: str | None = None, evidence: str | None = None, correction_reason: str | None = None,
    source: str = "manual", scan_reference: str | None = None,
) -> Verification:
    programme = get_programme(db, item.programme_id)
    asset = db.get(Asset, item.asset_id)
    verified_by, note = (verified_by or "").strip(), (discrepancy_note or "").strip() or None
    location = (observed_location or "").strip() or None
    reason = (correction_reason or "").strip() or None
    scan = (scan_reference or "").strip() or None
    if not verified_by:
        raise ServiceError(422, "Say who verified the asset")
    if source == "scan" and scan is None:
        raise ServiceError(422, "A scanned result needs the scan reference (the file, batch or tag it came from)")
    if source != "scan" and scan is not None:
        raise ServiceError(422, "A scan reference belongs to a scanned result only")
    if verified_on > dt.date.today():
        raise ServiceError(422, "The verification date cannot be in the future")
    if verified_on < programme.cycle_start:
        raise ServiceError(422, f"The cycle began on {programme.cycle_start}; an earlier check does not belong to it")
    if asset.acquired_on and verified_on < asset.acquired_on:
        raise ServiceError(422, f"{asset.code} was only acquired on {asset.acquired_on}")
    if asset.disposed_on and verified_on > asset.disposed_on:
        raise ServiceError(422, f"{asset.code} was disposed of on {asset.disposed_on}")

    if not found:
        if discrepancy_type not in (None, "missing"):
            raise ServiceError(422, "An asset that was not found is a 'missing' discrepancy")
        discrepancy_type = "missing"
        if location is not None or observed_quantity is not None:
            raise ServiceError(422, "An asset that was not found has no observed location or quantity")
    else:
        if discrepancy_type == "missing":
            raise ServiceError(422, "A 'missing' discrepancy means the asset was not found")
        if discrepancy_type is None:
            if location and location.casefold() != (asset.location or "").strip().casefold():
                raise ServiceError(422, f"It was seen at {location!r} but the register says {asset.location or 'no location'!r}: "
                                        "record this as a discrepancy")
            if observed_quantity is not None and asset.quantity is not None and observed_quantity != asset.quantity:
                raise ServiceError(422, f"The quantity seen ({observed_quantity}) differs from the register ({asset.quantity}): "
                                        "record this as a discrepancy")
    if discrepancy_type is None:
        note = None
    elif len(note or "") < MIN_TEXT:
        raise ServiceError(422, "A discrepancy needs a description of at least 10 characters")

    if records_of(db, item.id):
        if len(reason or "") < MIN_TEXT:
            raise ServiceError(422, "This asset already has a record in the programme. To correct it, give a reason of at "
                                    "least 10 characters; the old record is kept")
    else:
        reason = None

    row = Verification(
        entity_id=item.entity_id, item_id=item.id, verified_by=verified_by, verified_on=verified_on, found=found,
        observed_location=location, observed_quantity=observed_quantity, discrepancy_type=discrepancy_type, discrepancy_note=note,
        evidence=(evidence or "").strip() or None, register_location=asset.location, register_quantity=asset.quantity,
        correction_reason=reason, source=source, scan_reference=scan, created_by=user_id)
    db.add(row)
    db.flush()
    sync_programme(db, programme, user_id)
    db.refresh(row)
    return row


@dataclass
class ScanRow:
    asset_code: str
    verified_by: str
    verified_on: dt.date
    found: bool
    scan_reference: str
    observed_location: str | None = None
    observed_quantity: Decimal | None = None
    discrepancy_type: str | None = None
    discrepancy_note: str | None = None


def _facts_of_scan(row: ScanRow, asset: Asset) -> tuple[str | None, str | None]:
    """Where a scan itself shows a difference from the register, the difference is recorded as a discrepancy. Whether it
    matters is left undecided: a person judges that."""
    if row.discrepancy_type is not None:
        return row.discrepancy_type, row.discrepancy_note
    ref = row.scan_reference.strip()
    seen_at = (row.observed_location or "").strip()
    if not row.found:
        return "missing", row.discrepancy_note or f"Not found in scan {ref}"
    if seen_at and seen_at.casefold() != (asset.location or "").strip().casefold():
        return "location", row.discrepancy_note or f"Scan {ref}: seen at {seen_at}; register shows {asset.location or 'no location'}"
    if row.observed_quantity is not None and asset.quantity is not None and row.observed_quantity != asset.quantity:
        return "quantity", row.discrepancy_note or f"Scan {ref}: counted {row.observed_quantity}; register shows {asset.quantity}"
    return None, None


def import_scan_results(db: Session, user_id: int | None, programme: VerificationProgramme, rows: list[ScanRow]) -> list[Verification]:
    """Record a batch of scanned results. All rows are recorded, or none: every row with a problem is reported together.
    An asset that already has a record is refused here, so that an import never silently replaces an earlier check."""
    items = {code: item for item, code in db.execute(
        select(VerificationItem, Asset.code).join(Asset, Asset.id == VerificationItem.asset_id)
        .where(VerificationItem.programme_id == programme.id))}
    recorded: list[Verification] = []
    problems: list[str] = []
    for number, row in enumerate(rows, start=1):
        code = row.asset_code.strip()
        item = items.get(code)
        if item is None:
            problems.append(f"Row {number} ({code}): this asset is not selected in the programme")
            continue
        if records_of(db, item.id):
            problems.append(f"Row {number} ({code}): already has a record. Correct it on its own, with a reason")
            continue
        kind, note = _facts_of_scan(row, db.get(Asset, item.asset_id))
        step = db.begin_nested()
        try:
            recorded.append(record_verification(
                db, user_id, item, verified_by=row.verified_by, verified_on=row.verified_on, found=row.found,
                observed_location=row.observed_location, observed_quantity=row.observed_quantity, discrepancy_type=kind,
                discrepancy_note=note, source="scan", scan_reference=row.scan_reference))
            step.commit()
        except ServiceError as problem:
            step.rollback()
            problems.append(f"Row {number} ({code}): {problem.message}")
    if problems:
        shown = "; ".join(problems[:20]) + (f"; and {len(problems) - 20} more" if len(problems) > 20 else "")
        raise ServiceError(422, f"Nothing was imported. {shown}")
    return recorded


def record_treatment(
    db: Session, user_id: int | None, item: VerificationItem, *, materiality: str, status: str, action_note: str,
    books_adjusted: bool, treated_on: dt.date,
) -> VerificationTreatment:
    records = records_of(db, item.id)
    if not records:
        raise ServiceError(409, "Record the verification before recording what was done about it")
    record = records[-1]
    if record.discrepancy_type is None:
        raise ServiceError(409, "The latest verification of this asset found no discrepancy, so there is nothing to treat")
    note = (action_note or "").strip()
    if len(note) < MIN_TEXT:
        raise ServiceError(422, "Describe what was done (or is being done) in at least 10 characters")
    if status == "dealt_with" and materiality == "not_decided":
        raise ServiceError(422, "Before a discrepancy is dealt with, a person must decide whether it is material")
    if treated_on > dt.date.today() or treated_on < record.verified_on:
        raise ServiceError(422, f"The treatment date must be between the verification ({record.verified_on}) and today")
    row = VerificationTreatment(
        entity_id=item.entity_id, verification_id=record.id, materiality=materiality, status=status, action_note=note,
        books_adjusted=books_adjusted, treated_on=treated_on, created_by=user_id)
    db.add(row)
    db.flush()
    sync_programme(db, get_programme(db, item.programme_id), user_id)
    db.refresh(row)
    return row
