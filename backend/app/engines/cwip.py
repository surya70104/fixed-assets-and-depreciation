"""Capital work in progress: where a project stands on a date, its ageing, and the completion schedule. PURE: no database.

* Status, cost to date and the closing event are worked out from the project's effective events up to the date.
* Ageing buckets (Schedule III): less than 1 year, 1-2 years, 2-3 years, 3 years or more. An amount exactly one year old is
  in the 1-2 bucket. Years are counted by anniversaries.
* WHICH DATE STARTS THE CLOCK IS NOT CONFIRMED (register N27), so both are worked out:
  'spend_date' - each amount is aged from the day it was spent; 'project_start' - the whole cost is aged from the start.
* Overdue and over-cost are always measured against the ORIGINAL plan.
"""
from __future__ import annotations

import datetime as dt
from collections.abc import Sequence
from dataclasses import dataclass, field
from decimal import Decimal

from app.engines.book_depreciation import life_elapsed

ZERO = Decimal(0)
BUCKETS = ("under_1", "years_1_2", "years_2_3", "over_3")
AGEING_BASES = ("spend_date", "project_start")

IN_PROGRESS = "in_progress"
SUSPENDED = "suspended"
CAPITALISED = "capitalised"
WRITTEN_OFF = "written_off"
NOT_STARTED = "not_started"
OPEN_STATES = (IN_PROGRESS, SUSPENDED)


class CwipError(ValueError):
    """The project's events do not make sense together (the message says what to fix)."""


@dataclass(frozen=True)
class Event:
    id: int
    type: str
    on: dt.date
    amount: Decimal | None = None
    expected_completion: dt.date | None = None
    expected_cost: Decimal | None = None
    asset_id: int | None = None
    note: str | None = None


@dataclass(frozen=True)
class Plan:
    started_on: dt.date
    original_cost: Decimal
    planned_completion: dt.date


@dataclass(frozen=True)
class Position:
    as_at: dt.date
    state: str
    cost_to_date: Decimal  # everything spent up to the date, whether or not the project has since closed
    balance: Decimal  # what is still carried as work in progress: nil once capitalised or written off
    overdue: bool
    over_cost: bool
    expected_completion: dt.date | None  # the latest estimate given by a person
    expected_cost: Decimal | None
    closed_on: dt.date | None
    asset_id: int | None
    spends: tuple[tuple[dt.date, Decimal], ...] = ()
    ageing: dict[str, dict[str, Decimal]] = field(default_factory=dict)  # basis -> bucket -> amount

    @property
    def needs_schedule(self) -> bool:
        return self.state in OPEN_STATES and (self.overdue or self.over_cost)

    @property
    def completion_bucket(self) -> str | None:
        """When the work is expected to finish, counted from the date of the report. None = no usable estimate."""
        if self.expected_completion is None or self.expected_completion <= self.as_at:
            return None
        return bucket_for(self.as_at, self.expected_completion)


def bucket_for(earlier: dt.date, later: dt.date) -> str:
    years = life_elapsed(earlier, later)
    return BUCKETS[0] if years < 1 else BUCKETS[1] if years < 2 else BUCKETS[2] if years < 3 else BUCKETS[3]


def check_timeline(plan: Plan, events: Sequence[Event]) -> None:
    """The events, in date order, must tell a possible story."""
    state = IN_PROGRESS
    spent = ZERO
    for e in sorted(events, key=lambda e: (e.on, e.id)):
        if e.on < plan.started_on:
            raise CwipError(f"The {e.type} dated {e.on} is before the project started on {plan.started_on}")
        if state in (CAPITALISED, WRITTEN_OFF):
            raise CwipError(f"Nothing can follow the project being {state.replace('_', ' ')}: see the {e.type} dated {e.on}")
        if e.type == "spend":
            spent += e.amount or ZERO
        elif e.type == "suspend":
            if state == SUSPENDED:
                raise CwipError(f"The project was already suspended on {e.on}")
            state = SUSPENDED
        elif e.type == "resume":
            if state != SUSPENDED:
                raise CwipError(f"The project was not suspended on {e.on}, so it cannot resume")
            state = IN_PROGRESS
        elif e.type in ("capitalise", "write_off"):
            if spent <= ZERO:
                raise CwipError(f"There is no cost to {e.type.replace('_', ' ')} on {e.on}: record the spending first")
            state = CAPITALISED if e.type == "capitalise" else WRITTEN_OFF


def position(plan: Plan, events: Sequence[Event], as_at: dt.date) -> Position:
    upto = sorted((e for e in events if e.on <= as_at), key=lambda e: (e.on, e.id))
    state = IN_PROGRESS if plan.started_on <= as_at else NOT_STARTED
    spends: list[tuple[dt.date, Decimal]] = []
    expected_completion = expected_cost = closed_on = asset_id = None
    for e in upto:
        if e.type == "spend":
            spends.append((e.on, e.amount or ZERO))
        elif e.type == "suspend":
            state = SUSPENDED
        elif e.type == "resume":
            state = IN_PROGRESS
        elif e.type == "estimate":
            expected_completion = e.expected_completion
            expected_cost = e.expected_cost
        elif e.type in ("capitalise", "write_off"):
            state = CAPITALISED if e.type == "capitalise" else WRITTEN_OFF
            closed_on, asset_id = e.on, e.asset_id
    cost = sum((a for _, a in spends), ZERO)
    open_ = state in OPEN_STATES
    ageing = {basis: dict.fromkeys(BUCKETS, ZERO) for basis in AGEING_BASES}
    if open_:
        for on, amount in spends:
            ageing["spend_date"][bucket_for(on, as_at)] += amount
        if cost:
            ageing["project_start"][bucket_for(plan.started_on, as_at)] += cost
    return Position(
        as_at=as_at, state=state, cost_to_date=cost, balance=cost if open_ else ZERO,
        overdue=open_ and as_at > plan.planned_completion, over_cost=open_ and cost > plan.original_cost,
        expected_completion=expected_completion, expected_cost=expected_cost, closed_on=closed_on, asset_id=asset_id,
        spends=tuple(spends), ageing=ageing)
