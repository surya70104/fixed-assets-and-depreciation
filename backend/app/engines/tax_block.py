"""Income-tax block of assets engine (section 33 of the Income-tax Act, 2025; section 32 of the 1961 Act for earlier years).

PURE: no database, no web. Plain numbers and dates in, a worked block out. Every figure can be checked by hand against the
specification's example (opening WDV 40,00,000 -> depreciation 7,50,000 -> closing WDV 45,50,000).

How a block is computed (the order matters):
1. SPLIT THE ADDITIONS by a date test, never a stored flag. The half rate (section 33(4)) needs BOTH: the asset was ACQUIRED
   in this tax year, AND it was put to use for fewer than 180 days in it. Days in use = days from the date it was put to use
   to 31 March of the tax year, BOTH days counted. Everything else goes to the full-rate pool, including an asset acquired
   in an earlier tax year and first put to use in this one. An improvement is acquired and put to use on its own date.
2. APPLY THE SALE CONSIDERATION (deductions). It reduces `opening WDV + full-rate additions` first, then the half-rate
   additions, and never goes below zero. Whatever is left over cannot reduce the block below nil: it is reported as
   `excess_consideration` (a capital-gain situation under section 74 - flagged, not computed here).
   No tax gain or loss arises while the block survives; the consideration simply reduces the block.
3. NORMAL DEPRECIATION = full-rate pool x rate + remaining half-rate pool x rate x half-rate factor (50%).
4. ADDITIONAL DEPRECIATION (section 33(8)-(9)) for eligible assets acquired AND put to use in the year, on actual cost:
   20% when used 180 days or more; otherwise 10% now and 10% carried to next year (`additional_deferred`).
   Last year's deferred amount (`additional_brought_forward`) is claimed in full. The total claimed can never take the
   block below nil.
5. CLOSING WDV = opening + additions - deductions applied - total depreciation.

The numbers that come from law (the rate, the 180 days, the 50% factor, the 20% / 10% + 10%) are INPUTS (TaxParams), read
from the sealed rule library by the caller, so a prior year recomputes on the rules that applied to it.
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Literal

from app.money import round_money

ZERO = Decimal(0)
HUNDRED = Decimal(100)
PAISE = Decimal("0.01")


def _q(value: Decimal) -> Decimal:
    """Show every amount to exactly two decimal places (NUMERIC(18,2))."""
    return value.quantize(PAISE)


class TaxEngineError(ValueError):
    """The inputs cannot be computed as given (the message says what is missing)."""


# ----------------------------------------------------------------------------------------------- inputs ----------
@dataclass(frozen=True)
class TaxParams:
    tax_year_start: int  # 2026 means the tax year 1 April 2026 - 31 March 2027
    rate_pct: Decimal  # the block's prescribed rate
    days_threshold: int = 180
    half_rate_factor: Decimal = Decimal("0.5")
    additional_pct: Decimal = Decimal(20)  # additional depreciation, % of actual cost
    short_use_year1_pct: Decimal | None = None  # when used < threshold days: claimed this year...
    short_use_deferred_pct: Decimal | None = None  # ...and this much carried to next year (None = the rule data does not say)
    max_rate_pct: Decimal | None = None  # Rule 25(2): 40% cap for entities on the concessional regimes


@dataclass(frozen=True)
class Addition:
    asset_id: int
    asset_code: str
    kind: Literal["acquire", "improve"]
    cost: Decimal  # actual cost for tax (book cost adjusted for GST credit etc.), never negative
    put_to_use_on: dt.date
    acquired_on: dt.date | None = None
    additional_eligible: bool = False  # section 33(8) conditions met (decided by the caller)
    event_id: int | None = None


@dataclass(frozen=True)
class Deduction:
    asset_id: int
    asset_code: str
    occurred_on: dt.date
    consideration: Decimal | None  # None = a sale with no consideration recorded
    event_id: int | None = None


@dataclass(frozen=True)
class BlockInput:
    opening_wdv: Decimal
    additional_brought_forward: Decimal = ZERO
    additions: tuple[Addition, ...] = ()
    deductions: tuple[Deduction, ...] = ()
    warnings: tuple[str, ...] = ()


# ----------------------------------------------------------------------------------------------- output -----------
@dataclass(frozen=True)
class AdditionLine:
    asset_id: int
    asset_code: str
    kind: str
    event_id: int | None
    cost: Decimal
    acquired_on: dt.date | None
    put_to_use_on: dt.date
    days_in_use: int
    bucket: Literal["full", "half", "outside_year"]
    additional_eligible: bool
    additional_current: Decimal  # additional depreciation earned on this asset this year
    additional_deferred: Decimal  # the part carried to next year


@dataclass(frozen=True)
class DeductionLine:
    asset_id: int
    asset_code: str
    event_id: int | None
    occurred_on: dt.date
    consideration: Decimal  # zero when none was recorded


@dataclass(frozen=True)
class BlockResult:
    tax_year_start: int
    tax_year_label: str
    rate_pct: Decimal
    opening_wdv: Decimal
    additions_full: Decimal
    additions_half: Decimal
    consideration_total: Decimal  # every sale consideration in the year
    deductions: Decimal  # the part of it that reduced the block (never more than the block holds)
    excess_consideration: Decimal  # consideration beyond the block: a section 74 capital-gain situation, flagged only
    full_rate_pool: Decimal  # opening + full additions - deductions applied to them
    half_rate_pool: Decimal  # half additions left after any deductions spilled onto them
    normal_depreciation_full: Decimal
    normal_depreciation_half: Decimal
    normal_depreciation: Decimal
    additional_current: Decimal
    additional_brought_forward: Decimal
    additional_claimed: Decimal  # additional depreciation actually allowed (current + brought forward, after the cap)
    additional_deferred: Decimal  # carried to next year
    depreciation: Decimal  # normal + additional claimed
    closing_wdv: Decimal
    addition_lines: tuple[AdditionLine, ...]
    deduction_lines: tuple[DeductionLine, ...]
    warnings: tuple[str, ...] = field(default_factory=tuple)


# ----------------------------------------------------------------------------------------------- dates ------------
def tax_year_bounds(tax_year_start: int) -> tuple[dt.date, dt.date]:
    """The tax year is always 1 April - 31 March, whatever the company's own financial year."""
    return dt.date(tax_year_start, 4, 1), dt.date(tax_year_start + 1, 3, 31)


def tax_year_label(tax_year_start: int) -> str:
    return f"{tax_year_start}-{str(tax_year_start + 1)[-2:]}"


def days_in_use(put_to_use_on: dt.date, tax_year_start: int) -> int:
    """Days from the date put to use to 31 March of the tax year, counting both days. 0 if it is after the year end."""
    _, end = tax_year_bounds(tax_year_start)
    return max(0, (end - put_to_use_on).days + 1)


# ----------------------------------------------------------------------------------------------- the block --------
def compute_block(params: TaxParams, block: BlockInput) -> BlockResult:
    start, end = tax_year_bounds(params.tax_year_start)
    if block.opening_wdv < ZERO or block.additional_brought_forward < ZERO:
        raise TaxEngineError("Opening WDV and the additional depreciation brought forward cannot be negative")
    if params.rate_pct < ZERO or params.rate_pct > HUNDRED:
        raise TaxEngineError("The block rate must be between 0 and 100")
    warnings = list(block.warnings)
    rate = params.rate_pct / HUNDRED

    # ---- 1. split the additions by the date test ----------------------------------------------------------------
    lines: list[AdditionLine] = []
    full_total = half_total = ZERO
    current_total = deferred_total = ZERO
    for item in block.additions:
        if item.cost < ZERO:
            raise TaxEngineError(f"Asset {item.asset_code}: the cost of an addition cannot be negative")
        if not (start <= item.put_to_use_on <= end):
            lines.append(AdditionLine(item.asset_id, item.asset_code, item.kind, item.event_id, _q(item.cost), item.acquired_on,
                                      item.put_to_use_on, 0, "outside_year", item.additional_eligible, _q(ZERO), _q(ZERO)))
            warnings.append(f"ADDITION_OUTSIDE_TAX_YEAR:{item.asset_code}")
            continue
        days = days_in_use(item.put_to_use_on, params.tax_year_start)
        # an improvement carries no separate acquisition date: it is spent and used on its own date, so in this year
        acquired_this_year = item.acquired_on is None or start <= item.acquired_on <= end
        bucket = "half" if acquired_this_year and days < params.days_threshold else "full"
        if bucket == "full":
            full_total += item.cost
        else:
            half_total += item.cost

        current = deferred = ZERO
        if item.additional_eligible:
            if item.kind != "acquire" or item.acquired_on is None or not (start <= item.acquired_on <= end):
                warnings.append(f"ADDITIONAL_DEPRECIATION_NOT_EARNED:{item.asset_code}")  # must be acquired AND used in the year
            elif bucket == "full":
                current = round_money(item.cost * params.additional_pct / HUNDRED)
            else:
                if params.short_use_year1_pct is None or params.short_use_deferred_pct is None:
                    raise TaxEngineError(
                        f"Asset {item.asset_code} is eligible for additional depreciation but was used for fewer than "
                        f"{params.days_threshold} days, and the rule library edition for tax year "
                        f"{tax_year_label(params.tax_year_start)} does not record how that is split between this year and next. "
                        "Add it to the rule library (with its citation) before computing this block.")
                current = round_money(item.cost * params.short_use_year1_pct / HUNDRED)
                deferred = round_money(item.cost * params.short_use_deferred_pct / HUNDRED)
        current_total += current
        deferred_total += deferred
        lines.append(AdditionLine(item.asset_id, item.asset_code, item.kind, item.event_id, _q(item.cost), item.acquired_on,
                                  item.put_to_use_on, days, bucket, item.additional_eligible, _q(current), _q(deferred)))

    # ---- 2. apply the sale consideration -------------------------------------------------------------------------
    deduction_lines: list[DeductionLine] = []
    consideration_total = ZERO
    for d in block.deductions:
        amount = d.consideration if d.consideration is not None else ZERO
        if amount < ZERO:
            raise TaxEngineError(f"Asset {d.asset_code}: the sale consideration cannot be negative")
        if d.consideration is None:
            warnings.append(f"DISPOSAL_WITHOUT_CONSIDERATION:{d.asset_code}")
        consideration_total += amount
        deduction_lines.append(DeductionLine(d.asset_id, d.asset_code, d.event_id, d.occurred_on, _q(amount)))

    full_side = block.opening_wdv + full_total
    on_full = min(consideration_total, full_side)
    spill = consideration_total - on_full
    on_half = min(spill, half_total)
    excess = spill - on_half
    full_pool = full_side - on_full
    half_pool = half_total - on_half
    deductions_applied = on_full + on_half
    if excess > ZERO:
        warnings.append("CONSIDERATION_EXCEEDS_BLOCK")  # section 74(2): a capital gain, outside this module
    if consideration_total > ZERO and full_pool + half_pool == ZERO:
        warnings.append("BLOCK_FULLY_REDUCED")  # every rupee of the block was sold: check section 74(3), block ceases to exist

    # ---- 3. normal depreciation ----------------------------------------------------------------------------------
    dep_full = round_money(full_pool * rate)
    dep_half = round_money(half_pool * rate * params.half_rate_factor)
    normal = dep_full + dep_half
    if params.max_rate_pct is not None:
        cap = round_money((full_pool + half_pool) * params.max_rate_pct / HUNDRED)
        if normal > cap:
            normal = cap
            warnings.append("NORMAL_DEPRECIATION_CAPPED_AT_MAX_RATE")

    # ---- 4. additional depreciation ------------------------------------------------------------------------------
    wanted = current_total + block.additional_brought_forward
    room = max(ZERO, full_pool + half_pool - normal)
    claimed = min(wanted, room)
    if claimed < wanted:
        warnings.append("ADDITIONAL_DEPRECIATION_CAPPED")  # it can never take the block below nil

    depreciation = normal + claimed
    closing = block.opening_wdv + full_total + half_total - deductions_applied - depreciation
    return BlockResult(
        tax_year_start=params.tax_year_start, tax_year_label=tax_year_label(params.tax_year_start), rate_pct=params.rate_pct,
        opening_wdv=_q(block.opening_wdv), additions_full=_q(full_total), additions_half=_q(half_total),
        consideration_total=_q(consideration_total), deductions=_q(deductions_applied), excess_consideration=_q(excess),
        full_rate_pool=_q(full_pool), half_rate_pool=_q(half_pool), normal_depreciation_full=_q(dep_full),
        normal_depreciation_half=_q(dep_half), normal_depreciation=_q(normal), additional_current=_q(current_total),
        additional_brought_forward=_q(block.additional_brought_forward), additional_claimed=_q(claimed),
        additional_deferred=_q(deferred_total), depreciation=_q(depreciation), closing_wdv=_q(closing),
        addition_lines=tuple(lines), deduction_lines=tuple(deduction_lines), warnings=tuple(warnings),
    )
