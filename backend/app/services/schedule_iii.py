"""The Schedule III fixed-asset note (Stage 13; specification section 7).

This module assembles the movement of property, plant and equipment, right-of-use assets and intangible assets by class, for the
year and the year before. The CWIP ageing and the title-deed rows come from the Stage 11 and Stage 10 services unchanged, so
each is worked out in one place.

The rule it follows throughout: **an asset is never left out of a total quietly.** An asset held in a year whose figures cannot
be worked out is listed with the reason, and the note is marked incomplete. Two checks run on every note:
* each class adds up: gross = opening + additions + revaluation - disposals, and the same for accumulated depreciation;
* the comparative's closing figures equal this year's opening figures.
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.engines.book_depreciation import fy_bounds, fy_label
from app.errors import ServiceError
from app.models import COMPARATIVE_AMOUNTS, AssetClass, ComparativeFigure
from app.money import format_inr
from app.services.assets import get_entity
from app.services.book_depreciation import entity_schedule

ZERO = Decimal(0)
CATEGORIES = ("ppe", "rou", "intangible")
BASIS_NAME = {"schedule_ii": "Schedule II", "ind_as": "Ind AS 16"}


@dataclass
class Movement:
    """One class (or total) for one year. Gross less accumulated is the net block."""

    assets: int = 0
    gross_opening: Decimal = ZERO
    additions: Decimal = ZERO
    gross_revaluation: Decimal = ZERO  # may be negative
    gross_disposals: Decimal = ZERO
    gross_closing: Decimal = ZERO
    accumulated_opening: Decimal = ZERO
    charge: Decimal = ZERO  # depreciation or amortisation for the year
    impairment: Decimal = ZERO
    accumulated_disposals: Decimal = ZERO
    accumulated_revaluation: Decimal = ZERO  # accumulated depreciation removed by revaluations (deducted)
    accumulated_closing: Decimal = ZERO
    net_opening: Decimal = ZERO
    net_closing: Decimal = ZERO

    def add_line(self, line) -> None:
        self.assets += 1
        for mine, theirs in (
            ("gross_opening", "opening_cost"), ("additions", "additions"), ("gross_revaluation", "revaluation_cost_change"),
            ("gross_disposals", "disposal_cost"), ("gross_closing", "closing_cost"), ("accumulated_opening", "opening_accumulated"),
            ("charge", "charge"), ("impairment", "impairment"), ("accumulated_disposals", "disposal_accumulated"),
            ("accumulated_revaluation", "revaluation_accumulated_eliminated"), ("accumulated_closing", "closing_accumulated"),
            ("net_opening", "opening_wdv"), ("net_closing", "closing_wdv"),
        ):
            setattr(self, mine, getattr(self, mine) + getattr(line, theirs))

    def add(self, other: "Movement") -> None:
        for name in self.__dataclass_fields__:
            setattr(self, name, getattr(self, name) + getattr(other, name))

    @property
    def adds_up(self) -> bool:
        gross = self.gross_opening + self.additions + self.gross_revaluation - self.gross_disposals
        accumulated = (self.accumulated_opening + self.charge + self.impairment - self.accumulated_disposals
                       - self.accumulated_revaluation)
        return (gross == self.gross_closing and accumulated == self.accumulated_closing
                and self.net_closing == self.gross_closing - self.accumulated_closing
                and self.net_opening == self.gross_opening - self.accumulated_opening)

    @property
    def is_empty(self) -> bool:
        return all(getattr(self, name) == 0 for name in self.__dataclass_fields__ if name != "assets")


@dataclass
class ClassMovement:
    asset_class_id: int
    class_code: str
    class_name: str
    current: Movement = field(default_factory=Movement)
    previous: Movement = field(default_factory=Movement)
    previous_source: str | None = None  # set when last year's figures were typed in: where they were taken from


@dataclass
class CategoryNote:
    category: str
    classes: list[ClassMovement]
    total_current: Movement
    total_previous: Movement


@dataclass
class LeftOut:
    year: str  # current | previous
    asset_id: int
    asset_code: str
    description: str
    class_code: str
    recorded_cost: Decimal
    reason: str


@dataclass
class PpeNote:
    categories: list[CategoryNote]
    left_out: list[LeftOut]
    problems: list[str]  # a failed arithmetic or continuity check
    typed_in: list[str] = field(default_factory=list)  # classes whose comparative was typed in, not worked out
    typed_ignored: list[str] = field(default_factory=list)  # classes where typed figures exist but the app's own are complete


def why_left_out(row, result, basis: str, year_end: dt.date) -> str | None:
    """None when the asset's figures are in the totals."""
    if row.error:
        return f"its figures cannot be worked out: {row.error}"
    if result is None:
        return f"it has no {BASIS_NAME[basis]} basis"
    warnings = result.line.warnings
    if "NO_OPENING_FOR_BASIS" in warnings:
        return f"it was brought forward without an opening balance on the {BASIS_NAME[basis]} basis"
    if "NOTHING_CAPITALISED" in warnings:
        return "no acquisition is recorded (it has no acquisition date)"
    if "BEFORE_FIRST_EVENT" in warnings and row.asset.acquired_on and row.asset.acquired_on <= year_end:
        return "it was held, but its recorded figures only start in a later year (its opening balance)"
    return None


def latest_comparatives(db: Session, entity_id: int, fy_start_year: int, basis: str) -> dict[int, ComparativeFigure]:
    """The latest typed-in figures for each class, for the year they are FOR."""
    return {row.asset_class_id: row for row in db.scalars(select(ComparativeFigure).where(
        ComparativeFigure.entity_id == entity_id, ComparativeFigure.fy_start_year == fy_start_year,
        ComparativeFigure.basis == basis).order_by(ComparativeFigure.id))}


def _typed_movement(row: ComparativeFigure) -> Movement:
    out = Movement(**{name: getattr(row, name) for name in COMPARATIVE_AMOUNTS})
    out.net_opening = out.gross_opening - out.accumulated_opening
    out.net_closing = out.gross_closing - out.accumulated_closing
    return out


def ppe_note(db: Session, entity_id: int, fy_start_year: int, basis: str, *, use_typed: bool = True) -> PpeNote:
    month = get_entity(db, entity_id).financial_year_start_month
    classes = {c.id: c for c in db.scalars(select(AssetClass).where(AssetClass.entity_id == entity_id))}
    movements = {c.id: ClassMovement(c.id, c.code, c.name) for c in classes.values()}
    left_out: list[LeftOut] = []
    for which, year in (("current", fy_start_year), ("previous", fy_start_year - 1)):
        start, end = fy_bounds(year, month)
        rows, _label = entity_schedule(db, entity_id, year, basis=basis)
        for row in rows:
            asset = row.asset
            if (asset.acquired_on and asset.acquired_on > end) or (asset.disposed_on and asset.disposed_on < start):
                continue  # not held at any time in that year
            if asset.split_on and asset.split_on > end:
                continue  # not yet a separate part: its value was in the asset it was split from
            result = next((r for r in row.results if r.basis == basis), None)
            reason = why_left_out(row, result, basis, end)
            if reason:
                left_out.append(LeftOut(which, asset.id, asset.code, asset.description, row.class_code, asset.cost, reason))
                continue
            getattr(movements[asset.asset_class_id], which).add_line(result.line)

    typed_in: list[str] = []
    typed_ignored: list[str] = []
    for class_id, row in (latest_comparatives(db, entity_id, fy_start_year - 1, basis) if use_typed else {}).items():
        movement = movements[class_id]
        incomplete = any(i.year == "previous" and i.class_code == movement.class_code for i in left_out)
        if not (incomplete or movement.previous.is_empty):
            typed_ignored.append(movement.class_code)
            continue
        movement.previous, movement.previous_source = _typed_movement(row), row.source_reference
        left_out = [i for i in left_out if not (i.year == "previous" and i.class_code == movement.class_code)]
        typed_in.append(movement.class_code)

    affected = {item.class_code for item in left_out}
    categories: list[CategoryNote] = []
    problems: list[str] = []
    for category in CATEGORIES:
        chosen = sorted((m for m in movements.values() if classes[m.asset_class_id].asset_category == category
                         and (m.class_code in affected or not (m.current.is_empty and m.previous.is_empty))),
                        key=lambda m: m.class_code)
        if not chosen:
            continue
        total_current, total_previous = Movement(), Movement()
        for m in chosen:
            total_current.add(m.current)
            total_previous.add(m.previous)
            for label, movement in ((fy_label(fy_start_year, month), m.current), (fy_label(fy_start_year - 1, month), m.previous)):
                if not movement.adds_up:
                    problems.append(f"Class {m.class_code} does not add up for {label}.")
            if (m.previous.gross_closing, m.previous.accumulated_closing) != (m.current.gross_opening, m.current.accumulated_opening):
                problems.append(
                    f"Class {m.class_code}: the comparative's closing figures (gross {format_inr(m.previous.gross_closing)}, "
                    f"accumulated {format_inr(m.previous.accumulated_closing)}) differ from this year's opening figures (gross "
                    f"{format_inr(m.current.gross_opening)}, accumulated {format_inr(m.current.accumulated_opening)}).")
        categories.append(CategoryNote(category, chosen, total_current, total_previous))
    return PpeNote(categories, left_out, problems, sorted(typed_in), sorted(typed_ignored))


def record_comparative(db: Session, user_id: int | None, *, entity_id: int, fy_start_year: int, basis: str,
                       asset_class_id: int, source_reference: str, **amounts: Decimal) -> ComparativeFigure:
    """Type in one class's movement for an earlier year, from the signed accounts. Allowed only where the app cannot work
    that year out completely. The figures must add up; the note still checks that they carry into the next year."""
    month = get_entity(db, entity_id).financial_year_start_month
    cls = db.get(AssetClass, asset_class_id)
    if cls is None or cls.entity_id != entity_id:
        raise ServiceError(422, f"Asset class {asset_class_id} does not exist for this company")
    source = (source_reference or "").strip()
    if len(source) < 10:
        raise ServiceError(422, "Say where the figures come from, for example the signed financial statements and the note number")
    _start, end = fy_bounds(fy_start_year, month)
    if end >= dt.date.today():
        raise ServiceError(422, f"{fy_label(fy_start_year, month)} has not ended: only an earlier year's figures are typed in")
    gross = amounts["gross_opening"] + amounts["additions"] + amounts["gross_revaluation"] - amounts["gross_disposals"]
    accumulated = (amounts["accumulated_opening"] + amounts["charge"] + amounts["impairment"]
                   - amounts["accumulated_disposals"] - amounts["accumulated_revaluation"])
    if gross != amounts["gross_closing"]:
        raise ServiceError(422, f"The gross amounts do not add up: they give {format_inr(gross)} at the end, not "
                                f"{format_inr(amounts['gross_closing'])}")
    if accumulated != amounts["accumulated_closing"]:
        raise ServiceError(422, f"The depreciation amounts do not add up: they give {format_inr(accumulated)} at the end, not "
                                f"{format_inr(amounts['accumulated_closing'])}")
    note = ppe_note(db, entity_id, fy_start_year + 1, basis, use_typed=False)
    mine = next((m for c in note.categories for m in c.classes if m.asset_class_id == asset_class_id), None)
    incomplete = any(i.year == "previous" and i.class_code == cls.code for i in note.left_out)
    if not incomplete and mine is not None and not mine.previous.is_empty:
        raise ServiceError(409, f"The app already works out {fy_label(fy_start_year, month)} for class {cls.code} in full, so "
                                "typed figures are not accepted. Correct the register instead")
    row = ComparativeFigure(entity_id=entity_id, fy_start_year=fy_start_year, basis=basis, asset_class_id=asset_class_id,
                            source_reference=source, created_by=user_id, **amounts)
    db.add(row)
    db.flush()
    db.refresh(row)
    return row


def comparatives(db: Session, entity_id: int, fy_start_year: int, basis: str) -> list[ComparativeFigure]:
    """Every entry typed in for that year and basis, oldest first. The latest one for a class counts."""
    return list(db.scalars(select(ComparativeFigure).where(
        ComparativeFigure.entity_id == entity_id, ComparativeFigure.fy_start_year == fy_start_year,
        ComparativeFigure.basis == basis).order_by(ComparativeFigure.id)))
