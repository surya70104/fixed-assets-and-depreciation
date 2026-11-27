"""The CARO 2020 clause 3(i) pack (Stage 12; specification section 6).

The pack gathers the FACTS behind the five questions. It does not answer them and does not write the audit report.

* (a) proper records: assets whose particulars are missing, and whether the register was reconciled to the ledger.
* (b) physical verification: the programmes that cover the year, their coverage, discrepancies and treatment (Stage 9).
* (c) title deeds: the same answers that feed Schedule III, entered once (Stage 10).
* (d) revaluation: the 10% test for each class (Stage 10), and whether a registered valuer was used.
* (e) benami proceedings: cannot be computed. A person records the company's representation.

Each limb says what is MISSING (so nothing can be concluded yet) and what needs REVIEW (an exception was found). Its status
follows from the two: information_missing, else points_to_review, else no_gaps_found. "No gaps found" means only that the
checks below found none; it is not a clean report.

Whether CARO applies to the company is a person's decision (register Q10), recorded with its basis. For an exempt company no
pack is produced.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import re
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import findings
from app.engines.book_depreciation import fy_bounds
from app.errors import ServiceError
from app.models import AssetClass, CaroBenami, CaroDocument, Entity, Finding, ReconRun, VerificationProgramme
from app.services import components, revaluation, titles, verification
from app.services.assets import get_entity
from app.services.book_depreciation import AssetRow, entity_schedule
from app.services.events import effective_events

F_BENAMI = "BENAMI_PROCEEDINGS_NOT_DISCLOSED"
MIN_TEXT = 10

MISSING = "information_missing"
REVIEW = "points_to_review"
CLEAR = "no_gaps_found"
BASIS_NAME = {"schedule_ii": "Schedule II", "ind_as": "Ind AS 16"}


@dataclass
class Limb:
    missing: list[str] = field(default_factory=list)
    review: list[str] = field(default_factory=list)

    @property
    def status(self) -> str:
        return MISSING if self.missing else REVIEW if self.review else CLEAR


def default_basis(entity: Entity) -> str:
    """The books basis the financial statements are prepared on."""
    return "schedule_ii" if entity.framework == "as" else "ind_as"


def set_status(db: Session, entity: Entity, status: str, basis_note: str | None) -> Entity:
    note = (basis_note or "").strip() or None
    if status != "not_assessed" and len(note or "") < MIN_TEXT:
        raise ServiceError(422, "Say why CARO does or does not apply to this company (at least 10 characters)")
    entity.caro_status = status
    entity.caro_basis = None if status == "not_assessed" else note
    db.flush()
    return entity


# ============================================================================================ (a) proper records ======
@dataclass
class RecordGap:
    asset_id: int
    asset_code: str
    description: str
    category: str
    missing: list[str]


@dataclass
class ProperRecords(Limb):
    ppe_assets: int = 0  # property, plant and equipment, with right-of-use assets
    ppe_with_gaps: int = 0
    intangible_assets: int = 0
    intangible_with_gaps: int = 0
    gaps: list[RecordGap] = field(default_factory=list)
    reconciliation: ReconRun | None = None


def _particulars_missing(db: Session, row: AssetRow, basis: str, component_open: set[int]) -> list[str]:
    asset, out = row.asset, []
    events = effective_events(db, asset.id)
    brought_forward = any(e.event_type == "opening_balance" for e in events)
    # a component is wherever its asset is, and an intangible is nowhere
    if asset.asset_category != "intangible" and not asset.is_component and not (asset.location or "").strip():
        out.append("where it is (location)")
    if asset.asset_category != "intangible" and not asset.is_component and asset.quantity is None:
        out.append("quantity (none recorded)")
    if asset.cost <= 0 and not brought_forward:
        out.append("original cost")
    if asset.acquired_on is None:
        out.append("date of acquisition")
    if asset.available_for_use_on is None and asset.put_to_use_on is None and not brought_forward:
        out.append("date available for use (none recorded; that is right only if the asset is not yet in use)")
    if row.error:
        out.append(f"depreciation (it cannot be worked out: {row.error})")
    elif not any(r.basis == basis for r in row.results):
        out.append(f"useful life, residual value and depreciation method on the {BASIS_NAME[basis]} basis")
    if any(e.event_type == "dispose" and e.consideration is None for e in events):
        out.append("what was received on disposal (enter 0 if nothing)")
    if asset.id in component_open:
        out.append("component breakup (the assessment is outstanding)")
    return out


def _proper_records(db: Session, entity_id: int, fy: int, basis: str, start: dt.date, end: dt.date) -> ProperRecords:
    out = ProperRecords()
    rows, _label = entity_schedule(db, entity_id, fy, basis=basis)
    component_open = set(db.scalars(select(Finding.subject_id).where(
        Finding.entity_id == entity_id, Finding.finding_type == components.F_NOT_ASSESSED, Finding.status == "open")))
    for row in rows:
        asset = row.asset
        if (asset.acquired_on and asset.acquired_on > end) or (asset.disposed_on and asset.disposed_on < start):
            continue  # not held at any time in the year
        if asset.split_on and asset.split_on > end:
            continue  # not yet a separate part
        absent = _particulars_missing(db, row, basis, component_open)
        intangible = asset.asset_category == "intangible"
        if intangible:
            out.intangible_assets += 1
            out.intangible_with_gaps += bool(absent)
        else:
            out.ppe_assets += 1
            out.ppe_with_gaps += bool(absent)
        if absent:
            out.gaps.append(RecordGap(asset.id, asset.code, asset.description, asset.asset_category, absent))
    if not out.ppe_assets and not out.intangible_assets:
        out.missing.append("The register has no asset held during this year.")
    if out.gaps:
        out.missing.append(f"{len(out.gaps)} asset(s) are missing particulars.")
    out.reconciliation = db.scalars(select(ReconRun).where(
        ReconRun.entity_id == entity_id, ReconRun.fy_start_year == fy, ReconRun.basis == basis)
        .order_by(ReconRun.id.desc()).limit(1)).first()
    if out.reconciliation is None:
        out.missing.append(f"The register has not been reconciled to the Trial Balance for this year on the {BASIS_NAME[basis]} basis.")
    elif out.reconciliation.status != "clean":
        out.review.append(f"The latest reconciliation to the Trial Balance had {out.reconciliation.differences_count} open difference(s).")
    return out


# ============================================================================================ (b) verification ========
@dataclass
class Discrepancy:
    programme: str
    asset_code: str
    kind: str
    found_note: str
    verified_on: dt.date
    materiality: str
    dealt_with: bool
    action_note: str | None
    books_adjusted: bool


@dataclass
class ProgrammeFacts:
    programme_id: int
    name: str
    cycle_start: dt.date
    cycle_end: dt.date
    cycle_months: int
    ppe: dict[str, int]
    overdue: list[str]
    pending: list[str]


@dataclass
class VerificationLimb(Limb):
    programmes: list[ProgrammeFacts] = field(default_factory=list)
    discrepancies: list[Discrepancy] = field(default_factory=list)


def _physical_verification(db: Session, entity_id: int, start: dt.date, end: dt.date) -> VerificationLimb:
    out = VerificationLimb()
    for programme in db.scalars(select(VerificationProgramme).where(VerificationProgramme.entity_id == entity_id)
                                .order_by(VerificationProgramme.cycle_start, VerificationProgramme.id)):
        last_day = verification.cycle_end(programme)
        if programme.cycle_start > end or last_day < start:
            continue
        r = verification.report(db, programme)
        ppe_views = [v for v in r.items if v.asset.asset_category == "ppe"]
        overdue = [v.asset.code for v in ppe_views if v.status == verification.OVERDUE]
        pending = [v.asset.code for v in ppe_views if v.status == verification.PENDING]
        out.programmes.append(ProgrammeFacts(
            programme.id, programme.name, programme.cycle_start, last_day, programme.cycle_months, r.ppe, overdue, pending))
        for v in ppe_views:
            if v.record is None or v.record.discrepancy_type is None:
                continue
            t = v.treatment
            out.discrepancies.append(Discrepancy(
                programme.name, v.asset.code, v.record.discrepancy_type, v.record.discrepancy_note, v.record.verified_on,
                t.materiality if t else "not_decided", v.status == verification.DEALT_WITH, t.action_note if t else None,
                bool(t and t.books_adjusted)))

        name, ppe = programme.name, r.ppe
        running = dt.date.today() <= last_day
        unchecked = ppe["in_register"] - ppe["verified_in_cycle"]
        if not ppe["in_register"]:
            out.missing.append(f"{name}: there is no property, plant and equipment to verify in this cycle.")
        elif unchecked and running:
            out.missing.append(f"{name}: the cycle is still running; {unchecked} of {ppe['in_register']} asset(s) are not yet verified.")
        elif unchecked:
            out.review.append(f"{name}: the cycle ended on {last_day} with {unchecked} of {ppe['in_register']} asset(s) not verified within it.")
        if ppe["materiality_not_decided"]:
            out.missing.append(f"{name}: nobody has decided whether {ppe['materiality_not_decided']} discrepancy(ies) are material.")
        if ppe["material_open"]:
            out.review.append(f"{name}: {ppe['material_open']} material discrepancy(ies) have not been dealt with.")
        if ppe["material_dealt_with"]:
            out.review.append(f"{name}: {ppe['material_dealt_with']} material discrepancy(ies) were noticed; check how each was dealt with in the books.")
        if r.long_cycle:
            out.review.append(f"{name}: the cycle is {programme.cycle_months} months long, more than three years.")
    if not out.programmes:
        out.missing.append("No verification programme covers any part of this year.")
    return out


# ============================================================================================ (c) title deeds =========
@dataclass
class TitleLimb(Limb):
    immovable_classes: int = 0
    properties: int = 0
    held_in_company_name: int = 0
    leased: int = 0
    unanswered: list[str] = field(default_factory=list)
    rows: list[dict] = field(default_factory=list)


def _title_deeds(db: Session, entity_id: int, fy: int, basis: str) -> TitleLimb:
    out = TitleLimb()
    out.immovable_classes = len(list(db.scalars(select(AssetClass.id).where(
        AssetClass.entity_id == entity_id, AssetClass.is_immovable))))
    props, as_at = titles.properties(db, entity_id, fy, basis)
    out.properties = len(props)
    out.unanswered = [p.asset.code for p in props if p.answer is None]
    out.leased = sum(1 for p in props if p.answer is not None and p.answer.is_lessee_property)
    out.held_in_company_name = sum(1 for p in props if p.answer is not None and p.answer.held_in_company_name is True)
    out.rows = titles.caro_rows(props, as_at)
    if not out.immovable_classes:
        out.missing.append("No asset class is marked as land or buildings, so the app cannot tell whether the company has any.")
    if out.unanswered:
        out.missing.append(f"The title-deed question is unanswered for: {', '.join(out.unanswered)}.")
    for p in props:
        if p.value_note:
            out.review.append(f"{p.asset.code}: {p.value_note}.")
        if p.answer is not None and p.answer.held_in_company_name is True and p.answer.in_dispute:
            out.review.append(f"{p.asset.code}: held in the company's name, but the title is in dispute: {p.answer.dispute_note}")
    if out.rows:
        out.review.append(f"{len(out.rows)} property(ies) are not held in the company's name.")
    return out


# ============================================================================================ (d) revaluation =========
@dataclass
class RevaluationLimb(Limb):
    report: revaluation.RevaluationReport | None = None
    revalued_during_year: bool = False
    valuer_basis: str | None = None  # all_registered | some_registered | none_registered | not_stated; None = nothing revalued


def _revaluation(db: Session, entity_id: int, fy: int, basis: str) -> RevaluationLimb:
    out = RevaluationLimb(report=revaluation.report(db, entity_id, fy, basis))
    revalued = [a for c in out.report.classes for a in c.revalued]
    out.revalued_during_year = bool(revalued)
    if out.report.errors:
        out.missing.append("Some assets are left out because their books figures cannot be worked out: " + "; ".join(out.report.errors))
    if not revalued:
        return out
    answers = [a.registered_valuer for a in revalued]
    if any(v is None for v in answers):
        out.valuer_basis = "not_stated"
        codes = sorted({a.asset_code for a in revalued if a.registered_valuer is None})
        out.missing.append(f"It is not recorded whether a registered valuer was used for: {', '.join(codes)}.")
    else:
        out.valuer_basis = "all_registered" if all(answers) else "some_registered" if any(answers) else "none_registered"
        if not all(answers):
            codes = sorted({a.asset_code for a in revalued if not a.registered_valuer})
            out.review.append(f"Revalued without a registered valuer: {', '.join(codes)}.")
    for c in out.report.classes:
        if c.meets_threshold:
            bases = [name for name, met in (("opening", c.meets_on_opening), ("closing", c.meets_on_closing)) if met]
            out.review.append(f"Class {c.class_code}: the net change reaches 10% of the {' and '.join(bases)} net carrying value, "
                              "so the amount of change has to be stated.")
        elif c.only_gross_meets:
            out.review.append(f"Class {c.class_code}: increases and decreases offset each other; together they reach 10% although "
                              "the net change does not. A person should decide.")
    return out


# ============================================================================================ (e) benami ==============
@dataclass
class BenamiLimb(Limb):
    latest: CaroBenami | None = None
    history_count: int = 0


def benami_history(db: Session, entity_id: int, fy: int) -> list[CaroBenami]:
    return list(db.scalars(select(CaroBenami).where(CaroBenami.entity_id == entity_id, CaroBenami.fy_start_year == fy)
                           .order_by(CaroBenami.id)))


def _benami(db: Session, entity_id: int, fy: int) -> BenamiLimb:
    rows = benami_history(db, entity_id, fy)
    out = BenamiLimb(latest=rows[-1] if rows else None, history_count=len(rows))
    if out.latest is None:
        out.missing.append("The company's representation on benami proceedings is not recorded for this year.")
    elif out.latest.document is None:
        out.missing.append("The representation document is not attached.")
    if out.latest is not None and out.latest.has_proceedings:
        out.review.append("Benami proceedings are initiated or pending against the company.")
        if not out.latest.disclosed_in_financial_statements:
            out.review.append("They are recorded as NOT disclosed in the financial statements.")
    return out


def sync_benami(db: Session, entity_id: int, fy: int, user_id: int | None = None) -> None:
    rows = benami_history(db, entity_id, fy)
    common = dict(entity_id=entity_id, finding_type=F_BENAMI, subject_table=f"caro_benami:{fy}", subject_id=entity_id)
    latest = rows[-1] if rows else None
    if latest is not None and latest.has_proceedings and not latest.disclosed_in_financial_statements:
        label = f"{fy}-{str(fy + 1)[-2:]}"
        findings.raise_finding(
            db, severity="defect", user_id=user_id, **common,
            message=(f"Benami proceedings are recorded as initiated or pending for {label} and as not disclosed in the "
                     "financial statements (CARO 3(i)(e))."),
            details={"financial_year": label, "representation": latest.representation_reference})
    else:
        findings.resolve_finding(db, **common)


MAX_DOCUMENT_BYTES = 5 * 1024 * 1024
# the extension, the type it is served as, and how such a file begins
DOCUMENT_TYPES = {
    "pdf": ("application/pdf", b"%PDF"),
    "png": ("image/png", b"\x89PNG\r\n\x1a\n"),
    "jpg": ("image/jpeg", b"\xff\xd8\xff"),
    "jpeg": ("image/jpeg", b"\xff\xd8\xff"),
    "docx": ("application/vnd.openxmlformats-officedocument.wordprocessingml.document", b"PK\x03\x04"),
}


def read_document(file_name: str, content: bytes) -> dict:
    """Check an uploaded file and describe it. The name is reduced to plain characters; the type comes from the extension,
    and the first bytes must match it. This is not a virus scan."""
    base = (file_name or "").replace("\\", "/").rsplit("/", 1)[-1]
    name = re.sub(r"[^A-Za-z0-9 ._()-]", "_", base).strip(" .")
    extension = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    if extension not in DOCUMENT_TYPES:
        raise ServiceError(422, "Attach the representation as a PDF, a PNG or JPEG picture, or a Word (.docx) file")
    content_type, start = DOCUMENT_TYPES[extension]
    if not content:
        raise ServiceError(422, "The attached file is empty")
    if len(content) > MAX_DOCUMENT_BYTES:
        raise ServiceError(422, "The attached file is larger than 5 MB")
    if not content.startswith(start):
        raise ServiceError(422, f"The attached file is not a real .{extension} file")
    if len(name) > 200:
        name = name[: 199 - len(extension)] + "." + extension
    return {"file_name": name, "content_type": content_type, "size_bytes": len(content),
            "sha256": hashlib.sha256(content).hexdigest(), "content": content}


def get_document(db: Session, benami_id: int) -> CaroDocument:
    row = db.scalars(select(CaroDocument).where(CaroDocument.benami_id == benami_id)).first()
    if row is None:
        raise ServiceError(404, "No document is attached to that representation")
    return row


def record_benami(
    db: Session, user_id: int | None, *, entity_id: int, fy_start_year: int, has_proceedings: bool,
    proceedings_details: str | None, disclosed_in_financial_statements: bool | None, representation_reference: str,
    represented_by: str, represented_on: dt.date, document: tuple[str, bytes] | None = None,
) -> CaroBenami:
    entity = get_entity(db, entity_id)
    start, _end = fy_bounds(fy_start_year, entity.financial_year_start_month)
    details = (proceedings_details or "").strip() or None
    reference, who = (representation_reference or "").strip(), (represented_by or "").strip()
    if entity.caro_status == "exempt":
        raise ServiceError(409, "CARO is recorded as not applying to this company")
    if not reference or not who:
        raise ServiceError(422, "Attach the representation: give its reference and who made it for the company")
    if represented_on > dt.date.today() or represented_on < start:
        raise ServiceError(422, f"The representation date must be between the start of that year ({start}) and today")
    if has_proceedings:
        if len(details or "") < MIN_TEXT:
            raise ServiceError(422, "Describe the proceedings (at least 10 characters)")
        if disclosed_in_financial_statements is None:
            raise ServiceError(422, "Say whether the proceedings are disclosed in the financial statements")
    else:
        details = disclosed_in_financial_statements = None
    attached = read_document(*document) if document is not None else None  # refused before anything is saved
    row = CaroBenami(
        entity_id=entity_id, fy_start_year=fy_start_year, has_proceedings=has_proceedings, proceedings_details=details,
        disclosed_in_financial_statements=disclosed_in_financial_statements, representation_reference=reference,
        represented_by=who, represented_on=represented_on, created_by=user_id)
    db.add(row)
    db.flush()
    if attached is not None:
        db.add(CaroDocument(entity_id=entity_id, benami_id=row.id, created_by=user_id, **attached))
        db.flush()
        db.expire(row, ["document"])
    sync_benami(db, entity_id, fy_start_year, user_id)
    return row


# ============================================================================================ the pack ================
@dataclass
class Pack:
    entity: Entity
    fy_start_year: int
    year_start: dt.date
    year_end: dt.date
    as_at: dt.date
    basis: str
    proper_records: ProperRecords | None = None
    physical_verification: VerificationLimb | None = None
    title_deeds: TitleLimb | None = None
    revaluation: RevaluationLimb | None = None
    benami: BenamiLimb | None = None
    blocked_reason: str | None = None


def build(db: Session, entity_id: int, fy_start_year: int, basis: str | None = None) -> Pack:
    """Reads only."""
    entity = get_entity(db, entity_id)
    start, end = fy_bounds(fy_start_year, entity.financial_year_start_month)
    today = dt.date.today()
    if start > today:
        raise ServiceError(422, f"That financial year starts on {start}; there is nothing to report yet")
    chosen = basis or default_basis(entity)
    pack = Pack(entity, fy_start_year, start, end, min(end, today), chosen)
    if entity.caro_status == "exempt":
        pack.blocked_reason = f"CARO is recorded as not applying to {entity.name}: {entity.caro_basis}"
        return pack
    pack.proper_records = _proper_records(db, entity_id, fy_start_year, chosen, start, end)
    pack.physical_verification = _physical_verification(db, entity_id, start, end)
    pack.title_deeds = _title_deeds(db, entity_id, fy_start_year, chosen)
    pack.revaluation = _revaluation(db, entity_id, fy_start_year, chosen)
    pack.benami = _benami(db, entity_id, fy_start_year)
    return pack
