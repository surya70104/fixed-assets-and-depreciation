"""Books depreciation engine (Companies Act Schedule II and Ind AS 16 / AS 10).

PURE: this module imports no database code and reads no settings. You give it plain numbers and dates; it gives back a
year-by-year schedule. That makes every figure testable by hand.

Conventions (each is a judgement call; see docs/BOOK_DEPRECIATION_CONVENTIONS.md for the reasoning):
* Money is Decimal. Amounts are rounded to whole paise once per charge, half up (app.money).
* Active days are counted INCLUSIVE of both ends: from the first day the asset is in use (or the financial year start,
  if later) to the last day of the year (or the disposal date, if earlier). A charge for part of a year is
  annual charge x active days / days in that financial year (365 or 366).
* Straight line (SLM): annual charge = (cost - residual) / useful life. The charge never takes the carrying amount below
  the residual value, so a cut-over asset is charged only on its REMAINING depreciable base (cost - residual -
  accumulated depreciation).
* Written down value (WDV): annual rate = 1 - (residual / cost) ^ (1 / life); charge = rate x carrying amount at the
  start of the year (or cost, in the year of addition) x active days / days in the year; never below residual.
* Shift multiplier (Schedule II Part C Note 6): the whole year's charge is multiplied (1.0 / 1.5 / 2.0). The caller decides
  whether an asset is eligible; the engine only applies the multiplier it is given.
* An improvement is a separate slice of cost, depreciated from its date. SLM: improvement / remaining life at that date
  (life - years elapsed since the asset started). WDV: the asset's own WDV rate applied to the improvement.
* A cut-over opening balance must be dated the FIRST day of a financial year. Years before it are not computed.
* Disposal: depreciation runs up to and including the disposal date; carrying amount = cost - accumulated depreciation
  at that moment; book gain/loss = consideration - carrying amount.
* Revaluation (Stage 10): the amount given is the NEW carrying amount. Accumulated depreciation is eliminated against the
  gross amount (Ind AS 16 para 35(b)), so gross = the new amount and accumulated = 0.
* Impairment (Stage 10): the amount given is the LOSS. Gross is unchanged; accumulated depreciation and impairment rises by
  the loss. The loss is not part of the depreciation charge. The app does not estimate it.
* After either: from the event date (that day included) the new carrying amount, less the residual, is depreciated over the
  life still REMAINING on that date. The days before it keep the old charge. Earlier years never change.
* Reversals of impairment, and the revaluation reserve / profit-and-loss entries, are not modelled.
* Freehold land ('not_depreciated'): no useful life and no charge, ever. It can still be added to, revalued, impaired and
  sold; those change its carrying amount exactly as above, with nothing to spread over a life.
* Change in estimate (useful life, residual value or method): from its date (included) the carrying amount, less the new
  residual, is depreciated by the new method over what is left of the new TOTAL life, counted from when depreciation began.
  The carrying amount does not move and earlier days and years keep the old figures.
* A transfer only moves an asset from one place to another: it changes no figure.
* Split (Stage 16): on the first day of a financial year, before that year's opening figures, a share of the gross amount and
  of the accumulated depreciation leaves the asset. Everything that remains is scaled by the same share (each cost slice, its
  yearly charge, its residual floor), so on that day the totals are exact, and afterwards the asset and its parts together
  depreciate as the whole would have (each side rounds its own yearly charge, so they can differ by a paisa a year). The
  part is computed from the SAME history up to that day, keeping only its share. Earlier years never change.
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from decimal import Decimal, localcontext
from typing import Literal

from app.limits import EARLIEST_DATE, LATEST_DATE, date_in_range
from app.money import round_money

ZERO = Decimal(0)
DAYS_PER_YEAR = Decimal("365.25")  # only used to measure elapsed LIFE in years, never to pro-rate a charge


class EngineError(ValueError):
    """The inputs cannot be depreciated as given (the message says what to fix)."""


# ----------------------------------------------------------------------------------------------- inputs ----------
@dataclass(frozen=True)
class BasisSpec:
    method: Literal["straight_line", "written_down", "not_depreciated"]
    useful_life_years: Decimal | None
    residual: Decimal = ZERO  # amount, not percent
    start_on: dt.date | None = None  # overrides the date depreciation starts
    shift_multiplier: Decimal = Decimal("1")


@dataclass(frozen=True)
class OpeningSpec:
    on: dt.date
    cost: Decimal
    accumulated: Decimal


@dataclass(frozen=True)
class Capitalisation:
    on: dt.date
    amount: Decimal
    event_id: int | None = None


@dataclass(frozen=True)
class Disposal:
    on: dt.date
    consideration: Decimal | None = None


@dataclass(frozen=True)
class ValueEvent:
    kind: Literal["revalue", "impair", "estimate"]
    on: dt.date
    amount: Decimal = ZERO  # revalue: the new carrying amount; impair: the loss; estimate: not used
    event_id: int | None = None
    new_method: str | None = None  # estimate only: the values that apply from `on`
    new_life: Decimal | None = None
    new_residual: Decimal | None = None


@dataclass(frozen=True)
class Split:
    on: dt.date  # the first day of a financial year
    cost: Decimal  # the gross amount that moves
    accumulated: Decimal  # the accumulated depreciation that moves with it
    keep: bool = False  # False: this share leaves the asset. True: this IS the part, which keeps only this share.


@dataclass(frozen=True)
class AssetBookInput:
    opening: OpeningSpec | None = None
    acquisition: Capitalisation | None = None
    in_service_on: dt.date | None = None  # when the acquired asset became available for use (None = not yet in use)
    historic_start_on: dt.date | None = None  # cut-over assets: when depreciation originally began
    improvements: tuple[Capitalisation, ...] = ()
    disposal: Disposal | None = None
    warnings: tuple[str, ...] = ()  # carried through to every line (e.g. events this engine does not model)
    value_events: tuple[ValueEvent, ...] = ()  # revaluations and impairments
    splits: tuple[Split, ...] = ()  # in date order; a `keep` split, if any, comes last of those on or before its day


# ----------------------------------------------------------------------------------------------- output -----------
@dataclass(frozen=True)
class YearLine:
    fy_start_year: int
    fy_label: str
    fy_start: dt.date
    fy_end: dt.date
    days_in_year: int
    opening_cost: Decimal
    opening_accumulated: Decimal
    opening_wdv: Decimal  # carrying amount (net block) at the start of the year
    additions: Decimal  # cost capitalised in the year (acquisition and improvements)
    charge: Decimal  # depreciation for the year, including the part up to a disposal date
    disposals: Decimal  # carrying amount derecognised, AFTER charging depreciation up to the disposal date
    consideration: Decimal | None
    book_gain_loss: Decimal | None  # consideration - disposals; None when there is no disposal or no consideration
    closing_wdv: Decimal
    disposal_cost: Decimal
    disposal_accumulated: Decimal
    closing_cost: Decimal
    closing_accumulated: Decimal
    warnings: tuple[str, ...] = ()
    # closing_wdv = opening_wdv + additions + revaluation_change - impairment - charge - disposals
    revaluation_change: Decimal = ZERO  # net change in carrying amount from revaluations (may be negative)
    impairment: Decimal = ZERO  # impairment losses of the year
    revaluation_cost_change: Decimal = ZERO  # change in the gross amount
    revaluation_accumulated_eliminated: Decimal = ZERO  # accumulated depreciation removed by revaluations
    value_changes: tuple[tuple[int | None, str, Decimal], ...] = ()  # (event id, kind, change in carrying amount)


# ----------------------------------------------------------------------------------------------- dates ------------
def fy_bounds(fy_start_year: int, start_month: int = 4) -> tuple[dt.date, dt.date]:
    """Financial year 2026 (starting April) runs 2026-04-01 to 2027-03-31."""
    start = dt.date(fy_start_year, start_month, 1)
    if start_month == 1:
        return start, dt.date(fy_start_year, 12, 31)
    return start, dt.date(fy_start_year + 1, start_month, 1) - dt.timedelta(days=1)


def fy_year_of(day: dt.date, start_month: int = 4) -> int:
    return day.year if day.month >= start_month else day.year - 1


def fy_label(fy_start_year: int, start_month: int = 4) -> str:
    return f"{fy_start_year}-{str(fy_start_year + 1)[-2:]}" if start_month > 1 else str(fy_start_year)


def active_days(start: dt.date | None, end: dt.date, window_start: dt.date, window_end: dt.date) -> int:
    """Inclusive count of days in [max(start, window_start), min(end, window_end)]. Zero if the asset is not in use."""
    if start is None:
        return 0
    first, last = max(start, window_start), min(end, window_end)
    return max(0, (last - first).days + 1)


def years_between(earlier: dt.date, later: dt.date) -> Decimal:
    return Decimal((later - earlier).days) / DAYS_PER_YEAR


def life_elapsed(start: dt.date, on: dt.date) -> Decimal:
    """Years of life used up by `on`, for a revaluation or impairment: whole anniversaries, plus the days since the last one
    as a share of that anniversary year. So exactly one year after the start is exactly 1."""
    if on <= start:
        return ZERO

    def anniversary(n: int) -> dt.date:
        try:
            return start.replace(year=start.year + n)
        except ValueError:  # 29 February in a year that has none
            return dt.date(start.year + n, 3, 1)

    whole = on.year - start.year
    if anniversary(whole) > on:
        whole -= 1
    last, following = anniversary(whole), anniversary(whole + 1)
    return Decimal(whole) + Decimal((on - last).days) / Decimal((following - last).days)


# ----------------------------------------------------------------------------------------------- internals --------
class _Slice:
    """One slice of cost (the original cost, or one improvement) depreciated on its own."""

    __slots__ = ("kind", "cost", "accumulated", "floor", "depr_start", "annual", "rate")

    def __init__(self, kind, cost, accumulated, floor, depr_start, annual, rate):
        self.kind, self.cost, self.accumulated, self.floor = kind, cost, accumulated, floor
        self.depr_start, self.annual, self.rate = depr_start, annual, rate

    @property
    def carrying(self) -> Decimal:
        return self.cost - self.accumulated


def _wdv_rate(cost: Decimal, residual: Decimal, life: Decimal) -> Decimal:
    if residual <= ZERO:
        raise EngineError("The written down value method needs a residual value above zero (it can never reach exactly zero)")
    if cost <= ZERO or residual >= cost:
        raise EngineError("For the written down value method the residual value must be below the cost")
    with localcontext() as ctx:
        ctx.prec = 40
        return Decimal(1) - (residual / cost) ** (Decimal(1) / life)


def _word(kind: str) -> str:
    return {"revalue": "revaluation", "impair": "impairment", "estimate": "change in estimate"}[kind]


def _validate(spec: BasisSpec, asset: AssetBookInput, start_month: int) -> None:
    recorded = [spec.start_on, asset.in_service_on, asset.historic_start_on, asset.opening and asset.opening.on,
                asset.acquisition and asset.acquisition.on, asset.disposal and asset.disposal.on,
                *(i.on for i in asset.improvements), *(v.on for v in asset.value_events)]
    for day in recorded:
        if day and not date_in_range(day):
            raise EngineError(f"The date {day.isoformat()} is outside {EARLIEST_DATE.year}-{LATEST_DATE.year}: correct it")
    land = spec.method == "not_depreciated"
    if spec.method not in ("straight_line", "written_down", "not_depreciated"):
        raise EngineError(f"Unknown method {spec.method!r}")
    if not land and (spec.useful_life_years is None or spec.useful_life_years <= ZERO):
        raise EngineError("A useful life greater than zero is required to compute depreciation")
    if spec.residual < ZERO or spec.shift_multiplier <= ZERO:
        raise EngineError("Residual value cannot be negative and the shift multiplier must be positive")
    if asset.opening and asset.acquisition:
        raise EngineError("An asset cannot have both an opening balance and an acquisition on the same basis")
    if asset.improvements and not (asset.opening or asset.acquisition):
        raise EngineError("An improvement needs an acquisition or an opening balance to improve")
    if asset.opening:
        start, _ = fy_bounds(fy_year_of(asset.opening.on, start_month), start_month)
        if asset.opening.on != start:
            raise EngineError(f"An opening balance must be dated the first day of a financial year ({start}), not {asset.opening.on}")
        if asset.opening.cost < ZERO or asset.opening.accumulated < ZERO or asset.opening.accumulated > asset.opening.cost:
            raise EngineError("Opening accumulated depreciation must be between zero and the opening cost")
    if asset.disposal:
        for item in asset.improvements:
            if item.on > asset.disposal.on:
                raise EngineError(f"An improvement dated {item.on} is after the disposal date {asset.disposal.on}")
        if asset.acquisition and asset.disposal.on < asset.acquisition.on:
            raise EngineError("The disposal date is before the acquisition date")
    if asset.value_events and not (asset.opening or asset.acquisition):
        raise EngineError("A revaluation or impairment needs an acquisition or an opening balance first")
    if asset.disposal:
        for event in asset.value_events:
            if event.on > asset.disposal.on:
                raise EngineError(f"A {_word(event.kind)} dated {event.on} is after the disposal date {asset.disposal.on}")
    if spec.method == "written_down":
        main_cost = asset.opening.cost if asset.opening else (asset.acquisition.amount if asset.acquisition else None)
        if main_cost is not None:
            _wdv_rate(main_cost, spec.residual, spec.useful_life_years)


# ----------------------------------------------------------------------------------------------- the schedule -----
def compute_book_schedule(
    spec: BasisSpec, asset: AssetBookInput, *, to_fy_year: int, fy_start_month: int = 4,
) -> list[YearLine]:
    """Year-by-year schedule from the asset's first financial year up to and including `to_fy_year`.

    If the target year is before the asset's first event, a single all-zero line for that year is returned.
    """
    _validate(spec, asset, fy_start_month)
    land = spec.method == "not_depreciated"
    # the values in force; a change in estimate replaces them from its date
    method, life, residual = spec.method, spec.useful_life_years, spec.residual
    assert land or life is not None
    first_dates = [d for d in (asset.opening and asset.opening.on, asset.acquisition and asset.acquisition.on,
                               *(i.on for i in asset.improvements)) if d]

    def zero_line(fy: int, *notes: str) -> YearLine:
        start, end = fy_bounds(fy, fy_start_month)
        return YearLine(fy, fy_label(fy, fy_start_month), start, end, (end - start).days + 1, ZERO, ZERO, ZERO, ZERO, ZERO,
                        ZERO, None, None, ZERO, ZERO, ZERO, ZERO, ZERO, asset.warnings + notes)

    if not first_dates:
        return [zero_line(to_fy_year, "NOTHING_CAPITALISED")]
    kept_from: int | None = None  # a part exists only from the year of its split
    for part in asset.splits:
        year = fy_year_of(part.on, fy_start_month)
        if part.on != fy_bounds(year, fy_start_month)[0]:
            raise EngineError(f"A split must be dated the first day of a financial year, not {part.on}")
        if part.keep:
            kept_from = year
    if kept_from is not None and to_fy_year < kept_from:
        return [zero_line(to_fy_year, "NOT_YET_SPLIT")]

    first_fy = fy_year_of(min(first_dates), fy_start_month)
    if to_fy_year < first_fy:
        return [zero_line(to_fy_year, "BEFORE_FIRST_EVENT")]

    # The date the original cost began to depreciate, used to measure how much of the life an improvement has left.
    if asset.opening:
        main_start = spec.start_on or asset.historic_start_on
    else:
        main_start = spec.start_on or asset.in_service_on

    slices: list[_Slice] = []
    main_cost: Decimal | None = None
    wdv_rate: Decimal | None = None
    disposed = False
    lines: list[YearLine] = []

    def new_main(cost: Decimal, accumulated: Decimal, depr_start: dt.date | None) -> _Slice:
        nonlocal main_cost, wdv_rate
        main_cost = cost
        if land:
            return _Slice("main", cost, accumulated, ZERO, depr_start, ZERO, None)
        floor = min(residual, cost)
        if method == "written_down":
            wdv_rate = _wdv_rate(cost, residual, life)
            annual = ZERO
        else:
            annual = (cost - floor) / life
        return _Slice("main", cost, accumulated, floor, depr_start, annual, wdv_rate)

    def new_improvement(item: Capitalisation) -> _Slice:
        if land:
            return _Slice("improvement", item.amount, ZERO, ZERO, item.on, ZERO, None)
        if method == "written_down":
            return _Slice("improvement", item.amount, ZERO, ZERO, item.on, ZERO, wdv_rate)
        if main_start is None and asset.acquisition is None:
            raise EngineError("An improvement on a cut-over asset needs a start date (basis start_on or the asset's put-to-use date)")
        elapsed = max(ZERO, years_between(main_start, item.on)) if main_start else ZERO
        remaining = life - elapsed
        if remaining <= ZERO:
            raise EngineError(
                f"The improvement dated {item.on} falls after the end of the useful life ({life} years from {main_start}). "
                "Record a revised useful life before depreciating it.")
        return _Slice("improvement", item.amount, ZERO, ZERO, item.on, item.amount / remaining, None)

    def take_share(part: Split) -> None:
        nonlocal residual, main_cost
        gross = sum((s.cost for s in slices), ZERO)
        accumulated = sum((s.accumulated for s in slices), ZERO)
        new_gross = part.cost if part.keep else gross - part.cost
        new_accumulated = part.accumulated if part.keep else accumulated - part.accumulated
        if not slices or not (ZERO < new_gross <= gross) or not (ZERO <= new_accumulated <= min(accumulated, new_gross)):
            raise EngineError(f"The split dated {part.on} takes more than the asset holds on that day: the history before it "
                              "has changed, or the split is wrong")
        share = new_gross / gross
        accumulated_share = new_accumulated / accumulated if accumulated else ZERO
        for s in slices[1:]:
            s.cost, s.accumulated = round_money(s.cost * share), round_money(s.accumulated * accumulated_share)
        for s in slices:
            s.floor, s.annual = s.floor * share, s.annual * share
        first = slices[0]  # absorbs the rounding, so the totals are exact to the paisa
        first.cost = new_gross - sum((s.cost for s in slices[1:]), ZERO)
        first.accumulated = new_accumulated - sum((s.accumulated for s in slices[1:]), ZERO)
        if residual is not None:
            residual = residual * share
        if main_cost is not None:
            main_cost = main_cost * share

    for fy in range(first_fy, to_fy_year + 1):
        fy_start, fy_end = fy_bounds(fy, fy_start_month)
        year_days = (fy_end - fy_start).days + 1

        if disposed:
            lines.append(zero_line(fy, "DISPOSED_EARLIER"))
            continue

        if asset.opening and asset.opening.on == fy_start:
            slices.append(new_main(asset.opening.cost, asset.opening.accumulated, fy_start))
        for part in asset.splits:  # before the opening figures, so that a class's totals carry over from last year unchanged
            if part.on == fy_start:
                take_share(part)

        opening_cost = sum((s.cost for s in slices), ZERO)
        opening_acc = sum((s.accumulated for s in slices), ZERO)
        opening_wdv = opening_cost - opening_acc

        additions = ZERO
        start_carrying: dict[int, Decimal] = {}  # carrying amount at the start of the year (or of the segment), per slice
        for s in slices:
            start_carrying[id(s)] = s.carrying

        disposal_in_year = asset.disposal if asset.disposal and fy_start <= asset.disposal.on <= fy_end else None
        window_end = disposal_in_year.on if disposal_in_year else fy_end
        charge_total = ZERO
        revalued = impaired = cost_change = eliminated = ZERO
        changes: list[tuple[int | None, str, Decimal]] = []

        def charge_days(first: dt.date, last: dt.date) -> None:
            nonlocal charge_total
            if land:
                return
            for s in slices:
                days = active_days(s.depr_start, last, first, last)
                if days == 0:
                    continue
                fraction = Decimal(days) / Decimal(year_days)
                if method == "straight_line":
                    raw = s.annual * fraction
                else:
                    raw = (s.rate or ZERO) * start_carrying[id(s)] * fraction
                raw *= spec.shift_multiplier
                room = s.cost - s.floor - s.accumulated  # what may still be depreciated before the residual floor
                amount = round_money(min(raw, room)) if room > ZERO else ZERO
                s.accumulated += amount
                charge_total += amount

        # in date order; on the same day cost is capitalised before it is revalued or impaired
        timeline: list[tuple[dt.date, int, int, object]] = []
        if asset.acquisition and fy_start <= asset.acquisition.on <= fy_end:
            timeline.append((asset.acquisition.on, 0, 0, asset.acquisition))
        timeline += [(i.on, 0, 1, i) for i in asset.improvements if fy_start <= i.on <= fy_end]
        # on the same day a change in estimate comes before a revaluation or impairment
        timeline += [(e.on, 1, -1 if e.kind == "estimate" else e.event_id or 0, e)
                     for e in asset.value_events if fy_start <= e.on <= fy_end]
        cursor = fy_start
        for _on, group, _order, entry in sorted(timeline, key=lambda t: t[:3]):
            if group == 0:
                if entry is asset.acquisition:
                    s = new_main(entry.amount, ZERO, spec.start_on or asset.in_service_on)
                else:
                    s = new_improvement(entry)
                slices.append(s)
                start_carrying[id(s)] = s.cost
                additions += s.cost
                continue

            event: ValueEvent = entry
            word = _word(event.kind)
            if not slices or (not land and any(s.depr_start is None or s.depr_start > event.on for s in slices)):
                raise EngineError(f"The {word} dated {event.on} comes before the asset was in use")
            if main_start is None and not land:
                raise EngineError(f"A {word} of a cut-over asset needs a start date (basis start_on or the asset's put-to-use date)")
            if event.on > cursor:
                charge_days(cursor, event.on - dt.timedelta(days=1))
                cursor = event.on
            if event.kind == "estimate":
                if land:
                    raise EngineError("Freehold land is not depreciated, so it has no estimate to change")
                method, life, residual = event.new_method, event.new_life, event.new_residual
                if life is None or life <= ZERO or residual is None or residual < ZERO:
                    raise EngineError(f"The change in estimate dated {event.on} needs a useful life and a residual value")
                if method == "written_down" and residual <= ZERO:
                    raise EngineError("The written down value method needs a residual value above zero")
            remaining = ZERO if land else life - life_elapsed(main_start, event.on)
            if not land and remaining <= ZERO:
                raise EngineError(f"The {word} dated {event.on} falls after the end of the useful life ({life} years from "
                                  f"{main_start}). Record a revised useful life before depreciating it.")
            gross = sum((s.cost for s in slices), ZERO)
            accumulated = sum((s.accumulated for s in slices), ZERO)
            carrying = gross - accumulated
            if event.kind != "estimate" and event.amount <= ZERO:
                raise EngineError(f"The {word} dated {event.on} needs an amount above zero")
            if event.kind == "estimate":  # the carrying amount stays; only what happens next changes
                new_cost, new_accumulated = gross, accumulated
            elif event.kind == "revalue":
                new_cost, new_accumulated = event.amount, ZERO
                change = event.amount - carrying
                revalued += change
                cost_change += event.amount - gross
                eliminated += accumulated
            else:
                if event.amount > carrying:
                    raise EngineError(f"The impairment loss of {event.amount} dated {event.on} is more than the carrying "
                                      f"amount of {carrying} on that day")
                new_cost, new_accumulated = gross, accumulated + event.amount
                change = -event.amount
                impaired += event.amount
            if event.kind != "estimate":
                changes.append((event.event_id, event.kind, change))

            after = new_cost - new_accumulated
            floor = ZERO if land else min(residual, after)
            annual, rate = ZERO, None
            if land:
                pass
            elif method == "straight_line":
                annual = (after - floor) / remaining
            else:
                rate = _wdv_rate(after, residual, remaining) if after > residual > ZERO else ZERO
                wdv_rate = rate
            rebuilt = _Slice("main", new_cost, new_accumulated, floor, event.on, annual, rate)
            slices = [rebuilt]
            start_carrying[id(rebuilt)] = after
        charge_days(cursor, window_end)

        disposal_cost = disposal_acc = disposals = ZERO
        gain: Decimal | None = None
        consideration: Decimal | None = None
        notes: list[str] = []
        if disposal_in_year:
            disposal_cost = sum((s.cost for s in slices), ZERO)
            disposal_acc = sum((s.accumulated for s in slices), ZERO)
            disposals = disposal_cost - disposal_acc
            consideration = disposal_in_year.consideration
            if consideration is None:
                notes.append("DISPOSAL_WITHOUT_CONSIDERATION")
            else:
                gain = round_money(consideration - disposals)
            slices = []
            disposed = True

        closing_cost = sum((s.cost for s in slices), ZERO)
        closing_acc = sum((s.accumulated for s in slices), ZERO)
        closing_wdv = closing_cost - closing_acc
        if not land and any(s.accumulated + s.floor >= s.cost for s in slices if s.kind == "main") and not disposal_in_year:
            notes.append("AT_RESIDUAL_FLOOR")

        lines.append(YearLine(
            fy, fy_label(fy, fy_start_month), fy_start, fy_end, year_days, opening_cost, opening_acc, opening_wdv, additions,
            charge_total, disposals, consideration, gain, closing_wdv, disposal_cost, disposal_acc, closing_cost, closing_acc,
            asset.warnings + tuple(notes), revalued, impaired, cost_change, eliminated, tuple(changes),
        ))
    if kept_from is not None:
        return [line if line.fy_start_year >= kept_from else zero_line(line.fy_start_year, "NOT_YET_SPLIT") for line in lines]
    return lines


def book_gain_loss(consideration: Decimal, carrying_amount: Decimal) -> Decimal:
    """Gain (positive) or loss (negative) on disposal: consideration - carrying amount."""
    return round_money(consideration - carrying_amount)
