"""The deferred tax bridge (Stage 14; specification section 7): book net block against tax written down value, the difference,
the rate and the movement.

HOW THE TWO SIDES MEET. Tax knows only the BLOCK (business rule 1: no asset has a tax value), and one books class can hold
assets from several blocks. So the comparison is made block by block: the books side is the net block of the assets that point
at that block, with a breakdown by books class and asset by asset; the tax side is the block's own roll-forward.

The difference is books less tax. Positive: the books carry more than tax will allow, which points to a deferred tax
LIABILITY. Negative: it points to a deferred tax ASSET, whose recognition is a judgement the app does not make.

Rules the bridge never breaks:
* **A tax block is used only when its saved figures still match the asset records**, and so do the earlier blocks it opens from.
* **A total is given only when everything in it is known.** Otherwise it is empty and the reason is listed.
* **An asset not yet put to use is in neither side**: it is in the books but not yet in a block, which is not a real difference.
* **Assets with no tax block** (freehold land, right-of-use assets, or none set) are listed apart. No tax value is made up.
* The rate is recorded by a person for each year. There is no default.

LAST YEAR'S POSITION is this year's OPENING position (books net block and block WDV on the first day), so it does not depend on
the app holding last year's records for assets brought forward.
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.engines.book_depreciation import fy_bounds, fy_label
from app.errors import ServiceError
from app.models import Asset, AssetClass, Block, DeferredTaxRate
from app.money import format_inr, round_money
from app.services import tax_block
from app.services.assets import get_entity
from app.services.book_depreciation import entity_schedule
from app.services.events import effective_events
from app.services.schedule_iii import BASIS_NAME, why_left_out

ZERO = Decimal(0)
MIN_TEXT = 10
LIABILITY, ASSET, NIL = "liability", "asset", "nil"


def direction(amount: Decimal) -> str:
    return LIABILITY if amount > ZERO else ASSET if amount < ZERO else NIL


def at_rate(difference: Decimal, rate_pct: Decimal) -> Decimal:
    return round_money(difference * rate_pct / Decimal(100))


# ------------------------------------------------------------------------------------------------ the rate ----------
def rate_history(db: Session, entity_id: int) -> list[DeferredTaxRate]:
    return list(db.scalars(select(DeferredTaxRate).where(DeferredTaxRate.entity_id == entity_id)
                           .order_by(DeferredTaxRate.fy_start_year, DeferredTaxRate.id)))


def rate_for(db: Session, entity_id: int, fy_start_year: int) -> DeferredTaxRate | None:
    return db.scalars(select(DeferredTaxRate).where(
        DeferredTaxRate.entity_id == entity_id, DeferredTaxRate.fy_start_year == fy_start_year)
        .order_by(DeferredTaxRate.id.desc()).limit(1)).first()


def record_rate(db: Session, user_id: int | None, *, entity_id: int, fy_start_year: int, rate_pct: Decimal, reason: str) -> DeferredTaxRate:
    entity = get_entity(db, entity_id)
    start, _end = fy_bounds(fy_start_year, entity.financial_year_start_month)
    text = (reason or "").strip()
    if start > dt.date.today():
        raise ServiceError(422, f"That financial year starts on {start}; record its rate once it has begun")
    if not ZERO < rate_pct < 100:
        raise ServiceError(422, "The rate must be more than 0 and less than 100 per cent")
    if rate_pct != rate_pct.quantize(Decimal("0.0001")):
        raise ServiceError(422, "Give the rate to at most four decimal places")
    if len(text) < MIN_TEXT:
        raise ServiceError(422, "Say where the rate comes from, in at least 10 characters")
    row = DeferredTaxRate(entity_id=entity_id, fy_start_year=fy_start_year, rate_pct=rate_pct, reason=text, created_by=user_id)
    db.add(row)
    db.flush()
    db.refresh(row)
    return row


# ------------------------------------------------------------------------------------------------ the bridge --------
@dataclass
class AssetTrace:
    asset_id: int
    asset_code: str
    description: str
    class_code: str
    book_opening: Decimal | None
    book_closing: Decimal | None
    note: str | None


@dataclass
class ClassValue:
    class_code: str
    class_name: str
    book_opening: Decimal
    book_closing: Decimal


@dataclass
class TaxSide:
    block_id: int
    rate_pct: Decimal
    opening_wdv: Decimal
    additions_full: Decimal
    additions_half: Decimal
    deductions: Decimal
    depreciation: Decimal
    closing_wdv: Decimal
    additions_by: list[str]  # asset codes
    sales_by: list[str]
    warnings: list[str]


@dataclass
class Line:
    """One tax block against the books value of the assets in it."""

    block_class_code: str
    classes: list[ClassValue] = field(default_factory=list)
    assets: list[AssetTrace] = field(default_factory=list)
    tax: TaxSide | None = None
    book_opening: Decimal | None = None
    book_closing: Decimal | None = None
    opening_difference: Decimal | None = None
    closing_difference: Decimal | None = None
    deferred_tax: Decimal | None = None  # on the closing difference
    problems: list[str] = field(default_factory=list)  # why a figure of this line is missing


@dataclass
class NotCompared:
    asset_id: int
    asset_code: str
    description: str
    class_code: str
    book_value: Decimal | None
    reason: str


@dataclass
class Position:
    """The totals at one date. None means: not everything in it is known."""

    book: Decimal | None = None
    tax: Decimal | None = None
    difference: Decimal | None = None
    rate_pct: Decimal | None = None
    deferred_tax: Decimal | None = None  # net; positive = liability
    liabilities: Decimal | None = None  # before netting
    assets: Decimal | None = None  # before netting, as a positive figure


@dataclass
class Movement:
    amount: Decimal  # closing less opening deferred tax; positive = the net liability grew
    from_difference: Decimal  # the change in the difference, at this year's rate
    from_rate: Decimal  # the opening difference, at the change in rate


@dataclass
class Bridge:
    lines: list[Line]
    not_compared: list[NotCompared]
    not_in_use: list[NotCompared]
    opening: Position
    closing: Position
    movement: Movement | None
    open_points: list[str]
    rate: DeferredTaxRate | None
    previous_rate: DeferredTaxRate | None


def _usable_block(db: Session, block: Block) -> tuple[tax_block.BlockOutcome | None, str | None]:
    """The block's outcome if its saved figures, and those of every earlier block it opens from, still match the records."""
    current, wanted = None, block
    while wanted is not None:
        label = tax_block.result_label(wanted)
        if wanted.closing_wdv is None:
            return None, f"The {label} block has not been computed. Compute it on the Blocks screen."
        try:
            outcome = tax_block.evaluate_block(db, wanted)
        except ServiceError as exc:
            return None, f"The {label} block cannot be worked out: {exc.message}"
        if not outcome.in_sync:
            return None, f"The saved {label} block is out of date: asset records changed after it was computed. Recompute it on the Blocks screen."
        current = current or outcome
        wanted = tax_block._prior_block(db, wanted)
    return current, None


def _awaiting_use(events, asset: Asset, day: dt.date) -> bool:
    """Bought, but not put to use by that day: exactly the assets the tax block leaves out of its additions."""
    return (any(e.event_type == "acquire" for e in events) and (asset.put_to_use_on is None or asset.put_to_use_on > day))


def _no_block_reason(asset: Asset, cls: AssetClass) -> str:
    if cls.is_land:
        return "freehold land is in no tax block"
    if asset.asset_category == "rou":
        return "a right-of-use asset has no tax block; how to treat it needs a CA's decision"
    return "no income-tax block is set on this asset"


def build(db: Session, entity_id: int, fy_start_year: int, basis: str) -> Bridge:
    """Reads only."""
    entity = get_entity(db, entity_id)
    if entity.financial_year_start_month != 4:
        raise ServiceError(422, "The tax year runs April to March. This company's financial year does not, so the books and the "
                                "tax blocks cannot be compared at the same dates")
    start, end = fy_bounds(fy_start_year, 4)
    if start > dt.date.today():
        raise ServiceError(422, f"That financial year starts on {start}; there is nothing to report yet")

    classes = {c.id: c for c in db.scalars(select(AssetClass).where(AssetClass.entity_id == entity_id))}
    blocks = {b.block_class_code: b for b in db.scalars(select(Block).where(
        Block.entity_id == entity_id, Block.tax_year_start == fy_start_year))}
    lines: dict[str, Line] = {code: Line(code) for code in blocks}
    # a block that carried a value out of last year cannot just vanish because this year's was never created
    for earlier in db.scalars(select(Block).where(Block.entity_id == entity_id, Block.tax_year_start == fy_start_year - 1)):
        if earlier.block_class_code not in lines and (earlier.closing_wdv is None or earlier.closing_wdv > 0):
            lines[earlier.block_class_code] = Line(earlier.block_class_code)

    not_compared: list[NotCompared] = []
    not_in_use: list[NotCompared] = []
    broken_opening: set[str] = set()
    broken_closing: set[str] = set()
    revalued: list[str] = []
    brought_forward: dict[str, Decimal] = {}  # per block: books opening value of assets brought forward with an opening balance
    rows, _label = entity_schedule(db, entity_id, fy_start_year, basis=basis)
    for row in rows:
        asset, cls = row.asset, classes[row.asset.asset_class_id]
        if (asset.acquired_on and asset.acquired_on > end) or (asset.disposed_on and asset.disposed_on < start):
            continue  # not held at any time in the year
        if asset.split_on and asset.split_on > end:
            continue  # not yet a separate part
        result = next((r for r in row.results if r.basis == basis), None)
        reason = why_left_out(row, result, basis, end)
        code = asset.block_class_code
        events = effective_events(db, asset.id)
        held_at_end = asset.disposed_on is None or asset.disposed_on > end
        if not code:
            if held_at_end:
                not_compared.append(NotCompared(asset.id, asset.code, asset.description, row.class_code,
                                                None if reason else result.line.closing_wdv, _no_block_reason(asset, cls)))
            continue
        line = lines.setdefault(code, Line(code))
        if reason:
            line.assets.append(AssetTrace(asset.id, asset.code, asset.description, row.class_code, None, None, reason))
            line.problems.append(f"{asset.code}: its books figures are missing because {reason}.")
            broken_opening.add(code)
            broken_closing.add(code)
            continue

        opening, closing, notes = result.line.opening_wdv, result.line.closing_wdv, []
        if _awaiting_use(events, asset, start - dt.timedelta(days=1)):
            opening = ZERO  # it was in neither side on the first day
        if held_at_end and _awaiting_use(events, asset, end):
            not_in_use.append(NotCompared(asset.id, asset.code, asset.description, row.class_code, closing,
                                          "bought but not yet put to use, so it is not yet in the tax block"))
            closing = ZERO
            notes.append("not yet put to use: left out of both sides")
        if not held_at_end:
            notes.append(f"disposed of on {asset.disposed_on}")
        if any(e.event_type == "revalue" and e.occurred_on <= end for e in events):
            revalued.append(asset.code)
        if any(e.event_type == "opening_balance" for e in events):
            brought_forward[code] = brought_forward.get(code, ZERO) + opening
        line.assets.append(AssetTrace(asset.id, asset.code, asset.description, row.class_code, opening, closing,
                                      "; ".join(notes) or None))
        value = next((v for v in line.classes if v.class_code == cls.code), None)
        if value is None:
            value = ClassValue(cls.code, cls.name, ZERO, ZERO)
            line.classes.append(value)
        value.book_opening += opening
        value.book_closing += closing

    rate = rate_for(db, entity_id, fy_start_year)
    previous_rate = rate_for(db, entity_id, fy_start_year - 1)
    points: list[str] = []
    for code in sorted(lines):
        line = lines[code]
        line.classes.sort(key=lambda v: v.class_code)
        if code not in broken_opening:
            line.book_opening = sum((v.book_opening for v in line.classes), ZERO)
        if code not in broken_closing:
            line.book_closing = sum((v.book_closing for v in line.classes), ZERO)
        block = blocks.get(code)
        if block is None:
            line.problems.append(f"There is no {code} tax block for {fy_label(fy_start_year)}. Create and compute it on the Blocks screen.")
        else:
            outcome, why = _usable_block(db, block)
            if outcome is None:
                line.problems.append(why)
            else:
                r = outcome.result
                line.tax = TaxSide(
                    block.id, r.rate_pct, r.opening_wdv, r.additions_full, r.additions_half, r.deductions, r.depreciation,
                    r.closing_wdv, sorted({a.asset_code for a in r.addition_lines if a.bucket != "outside_year"}),
                    sorted({d.asset_code for d in r.deduction_lines}), list(outcome.warnings))
                if outcome.opening_source == "entered" and r.opening_wdv == ZERO and brought_forward.get(code, ZERO) > ZERO:
                    points.append(f"{code}: the block's opening WDV was entered as nil, but assets brought forward in it have a "
                                  f"books value of {format_inr(brought_forward[code])}. Check the opening WDV.")
        if line.tax is not None and line.book_opening is not None:
            line.opening_difference = line.book_opening - line.tax.opening_wdv
        if line.tax is not None and line.book_closing is not None:
            line.closing_difference = line.book_closing - line.tax.closing_wdv
            if rate is not None:
                line.deferred_tax = at_rate(line.closing_difference, rate.rate_pct)
        for problem in line.problems:
            points.append(f"{code}: {problem}")

    ordered = [lines[c] for c in sorted(lines)]
    opening = _position(ordered, "opening", previous_rate)
    closing = _position(ordered, "closing", rate)
    movement = None
    if opening.deferred_tax is not None and closing.deferred_tax is not None:
        amount = closing.deferred_tax - opening.deferred_tax
        from_rate = (sum((at_rate(x.opening_difference, rate.rate_pct) for x in ordered), ZERO) - opening.deferred_tax)
        movement = Movement(amount, amount - from_rate, from_rate)

    if not ordered:
        points.append("No asset points at an income-tax block, and there is no block for this year.")
    if rate is None:
        points.append(f"No deferred tax rate is recorded for {fy_label(fy_start_year)}.")
    if previous_rate is None:
        points.append(f"No deferred tax rate is recorded for {fy_label(fy_start_year - 1)}, so the opening deferred tax and the "
                      "movement cannot be worked out.")
    if closing.difference is None and ordered:
        points.append("The closing totals are incomplete: at least one block is missing a figure.")
    if not_compared:
        points.append(f"{len(not_compared)} asset(s) have no tax block and are outside these totals. A person must decide their "
                      "deferred tax treatment.")
    if not_in_use:
        points.append(f"{len(not_in_use)} asset(s) not yet put to use are left out of both sides.")
    if revalued:
        points.append(f"Revaluation is part of the books value of: {', '.join(revalued)}. The accounting for deferred tax on a "
                      "revaluation differs (and the Ind AS and AS treatments differ); the app does not separate it.")
    if closing.assets:
        points.append("Part of the difference points to a deferred tax asset. Whether it may be recognised is a judgement the "
                      "app does not make.")
    if basis != ("schedule_ii" if entity.framework == "as" else "ind_as"):
        points.append(f"These figures are on the {BASIS_NAME[basis]} basis, which is not the basis the company's framework "
                      "prepares its statements on.")
    return Bridge(ordered, not_compared, not_in_use, opening, closing, movement, points, rate, previous_rate)


def _position(lines: list[Line], which: str, rate: DeferredTaxRate | None) -> Position:
    out = Position(rate_pct=rate.rate_pct if rate else None)
    if not lines:
        return out
    differences = [getattr(x, f"{which}_difference") for x in lines]
    if any(d is None for d in differences):
        return out
    out.book = sum((getattr(x, f"book_{which}") for x in lines), ZERO)
    out.tax = sum((x.tax.opening_wdv if which == "opening" else x.tax.closing_wdv for x in lines), ZERO)
    out.difference = out.book - out.tax
    if rate is None:
        return out
    taxed = [at_rate(d, rate.rate_pct) for d in differences]  # block by block, so the table adds up
    out.deferred_tax = sum(taxed, ZERO)
    out.liabilities = sum((t for t in taxed if t > ZERO), ZERO)
    out.assets = -sum((t for t in taxed if t < ZERO), ZERO)
    return out
