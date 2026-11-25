"""The rule library: publishing new versions, and looking rules up BY DATE.

Plain-language summary
* A "rule set" is a family of rules (e.g. income-tax block rates).
* A "version" is one dated edition of that family (e.g. "Income-tax Act, 2025", from 1 April 2026).
* A version is published once and then SEALED. Nothing in it can ever change (the database enforces this).
  When the law changes you publish a NEW version; the old one stays exactly as it was.
* Every lookup takes a date. A return for 2025-26 asks "as on 1 April 2025" and gets the 1961-Act edition;
  a return for 2026-27 asks "as on 1 April 2026" and gets the 2025-Act edition. That is acceptance test 10.
* Only sealed versions are ever used; a draft that is still being typed in cannot leak into a calculation.
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import RateRule, RuleSet, RuleVersion

INCOME_TAX_PROVISIONS = "it_depreciation_provisions"
INCOME_TAX_BLOCK_RATES = "it_block_rates"
SCHEDULE_II = "schedule_ii"


class RuleNotFoundError(LookupError):
    """No sealed rule covers that date / class."""


@dataclass(frozen=True)
class RuleSpec:
    """One rule, as typed in by a person (used when publishing a version)."""

    class_code: str
    citation: str
    description: str | None = None
    rate_pct: Decimal | None = None
    life_years: Decimal | None = None
    conditions: dict[str, Any] | None = None
    appendix_ref: str | None = None


@dataclass(frozen=True)
class VersionSpec:
    set_code: str
    set_kind: str
    set_description: str
    label: str
    effective_from: dt.date
    effective_to: dt.date | None
    citation: str
    source_url: str | None
    rules: tuple[RuleSpec, ...] = field(default_factory=tuple)


@dataclass(frozen=True)
class ResolvedRule:
    """A rule together with the edition it came from, so every number can show its citation."""

    set_code: str
    version_label: str
    version_citation: str
    effective_from: dt.date
    effective_to: dt.date | None
    class_code: str
    description: str | None
    rate_pct: Decimal | None
    life_years: Decimal | None
    conditions: dict[str, Any]
    citation: str
    appendix_ref: str | None
    verified: bool  # True only after a qualified person has recorded verification against the official text


def _version_on(db: Session, set_code: str, on_date: dt.date) -> RuleVersion:
    stmt = (
        select(RuleVersion)
        .join(RuleSet, RuleSet.id == RuleVersion.rule_set_id)
        .where(
            RuleSet.code == set_code,
            RuleVersion.sealed_at.is_not(None),
            RuleVersion.effective_from <= on_date,
            (RuleVersion.effective_to.is_(None)) | (RuleVersion.effective_to >= on_date),
        )
    )
    version = db.scalars(stmt).first()
    if version is None:
        raise RuleNotFoundError(f"No sealed version of rule set {set_code!r} covers {on_date.isoformat()}")
    return version


def version_on(db: Session, set_code: str, on_date: dt.date) -> RuleVersion:
    """The one sealed edition of a rule set that applies on a date."""
    return _version_on(db, set_code, on_date)


def rule(db: Session, set_code: str, class_code: str, on_date: dt.date) -> ResolvedRule:
    version = _version_on(db, set_code, on_date)
    row = db.scalars(select(RateRule).where(RateRule.rule_version_id == version.id, RateRule.class_code == class_code)).first()
    if row is None:
        raise RuleNotFoundError(
            f"Rule {class_code!r} does not exist in {set_code!r} edition {version.version_label!r} (as on {on_date.isoformat()})"
        )
    return ResolvedRule(
        set_code=set_code,
        version_label=version.version_label,
        version_citation=version.citation,
        effective_from=version.effective_from,
        effective_to=version.effective_to,
        class_code=row.class_code,
        description=row.description,
        rate_pct=row.rate_pct,
        life_years=row.life_years,
        conditions=dict(row.conditions or {}),
        citation=row.citation,
        appendix_ref=row.appendix_ref,
        verified=version.verified_by is not None and version.verified_on is not None,
    )


def all_rules(db: Session, set_code: str, on_date: dt.date) -> list[ResolvedRule]:
    """Every rule of the sealed edition that applies on a date (used to fill dropdowns and to show the edition)."""
    version = _version_on(db, set_code, on_date)
    rows = db.scalars(select(RateRule).where(RateRule.rule_version_id == version.id).order_by(RateRule.class_code))
    verified = version.verified_by is not None and version.verified_on is not None
    return [
        ResolvedRule(
            set_code=set_code, version_label=version.version_label, version_citation=version.citation,
            effective_from=version.effective_from, effective_to=version.effective_to, class_code=row.class_code,
            description=row.description, rate_pct=row.rate_pct, life_years=row.life_years, conditions=dict(row.conditions or {}),
            citation=row.citation, appendix_ref=row.appendix_ref, verified=verified,
        )
        for row in rows
    ]


# ---- convenience lookups used by the engines in later stages --------------------------------------------------------
def tax_year_reference_date(year_start: int) -> dt.date:
    """Tax year 2026-27 begins on 1 April 2026; that date picks the rule edition for the whole year."""
    return dt.date(year_start, 4, 1)


def block_rate(db: Session, class_code: str, on_date: dt.date) -> Decimal:
    rate = rule(db, INCOME_TAX_BLOCK_RATES, class_code, on_date).rate_pct
    if rate is None:
        raise RuleNotFoundError(f"Block rate {class_code!r} has no percentage")
    return rate


def provision(db: Session, class_code: str, on_date: dt.date) -> ResolvedRule:
    """An income-tax depreciation provision (180-day rule, additional depreciation, capital gains on a block...)."""
    return rule(db, INCOME_TAX_PROVISIONS, class_code, on_date)


def standard_life(db: Session, class_code: str, on_date: dt.date) -> Decimal | None:
    """The Schedule II useful life in years, or None where the life is governed by something else (e.g. a lease term)."""
    return rule(db, SCHEDULE_II, class_code, on_date).life_years


def is_standard_life(db: Session, class_code: str, life_years: Decimal, on_date: dt.date) -> bool:
    """True when the life used equals Schedule II's. A False result needs a written justification (Q8)."""
    standard = standard_life(db, class_code, on_date)
    return standard is not None and Decimal(life_years) == standard


def residual_limit_pct(db: Session, on_date: dt.date) -> Decimal:
    value = rule(db, SCHEDULE_II, "RESIDUAL_MAX", on_date).rate_pct
    assert value is not None
    return value


def shift_multiplier(db: Session, shifts: int, on_date: dt.date) -> Decimal:
    code = {1: "SHIFT_SINGLE", 2: "SHIFT_DOUBLE", 3: "SHIFT_TRIPLE"}.get(shifts)
    if code is None:
        raise RuleNotFoundError(f"There is no rule for {shifts} shifts")
    return Decimal(str(rule(db, SCHEDULE_II, code, on_date).conditions["multiplier"]))


# ---- publishing -----------------------------------------------------------------------------------------------------
def get_or_create_rule_set(db: Session, code: str, kind: str, description: str | None) -> RuleSet:
    existing = db.scalars(select(RuleSet).where(RuleSet.code == code)).first()
    if existing:
        return existing
    rule_set = RuleSet(code=code, kind=kind, description=description)
    db.add(rule_set)
    db.flush()
    return rule_set


def publish_version(db: Session, spec: VersionSpec, *, now: dt.datetime | None = None) -> RuleVersion:
    """Add a new edition and seal it. If the previous edition is still open-ended, close it the day before this one starts.

    Never changes any rule of an earlier edition: the only edit to the old edition is giving it an end date, which the
    database allows once and only from 'open' to a date.
    """
    rule_set = get_or_create_rule_set(db, spec.set_code, spec.set_kind, spec.set_description)

    open_previous = db.scalars(
        select(RuleVersion).where(
            RuleVersion.rule_set_id == rule_set.id,
            RuleVersion.effective_to.is_(None),
            RuleVersion.effective_from < spec.effective_from,
        )
    ).first()
    if open_previous is not None:
        open_previous.effective_to = spec.effective_from - dt.timedelta(days=1)
        db.flush()

    version = RuleVersion(
        rule_set_id=rule_set.id,
        version_label=spec.label,
        effective_from=spec.effective_from,
        effective_to=spec.effective_to,
        citation=spec.citation,
        source_url=spec.source_url,
    )
    db.add(version)
    db.flush()
    for r in spec.rules:
        db.add(
            RateRule(
                rule_version_id=version.id,
                class_code=r.class_code,
                description=r.description,
                rate_pct=r.rate_pct,
                life_years=r.life_years,
                conditions=r.conditions,
                citation=r.citation,
                appendix_ref=r.appendix_ref,
            )
        )
    db.flush()
    version.sealed_at = now or dt.datetime.now(dt.timezone.utc)
    db.flush()
    return version
