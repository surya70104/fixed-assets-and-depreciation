"""Seed the rule library. Safe to run any number of times: an edition that already exists is left exactly as it is."""
from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import RateRule, RuleSet, RuleVersion
from app.rules.library import publish_version
from app.rules.seed_data import all_versions


class SeedMismatchError(RuntimeError):
    """An edition with this name already exists but holds a different number of rules. Nothing is changed automatically."""


@dataclass(frozen=True)
class SeedResult:
    created: tuple[str, ...]
    skipped: tuple[str, ...]


def seed_rules(db: Session) -> SeedResult:
    created: list[str] = []
    skipped: list[str] = []
    for spec in all_versions():
        label = f"{spec.set_code} / {spec.label}"
        existing = db.scalars(
            select(RuleVersion).join(RuleSet, RuleSet.id == RuleVersion.rule_set_id)
            .where(RuleSet.code == spec.set_code, RuleVersion.version_label == spec.label)
        ).first()
        if existing is None:
            publish_version(db, spec)
            created.append(label)
            continue
        count = db.scalar(select(func.count()).select_from(RateRule).where(RateRule.rule_version_id == existing.id))
        if count != len(spec.rules):
            raise SeedMismatchError(
                f"{label} already exists with {count} rules, the seed data has {len(spec.rules)}. "
                "Published editions are never edited: publish a new edition instead."
            )
        skipped.append(label)
    return SeedResult(tuple(created), tuple(skipped))
