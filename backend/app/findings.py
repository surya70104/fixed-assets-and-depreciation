"""Findings: defects the system raises instead of accepting silently.

Stage 3 raises these:
* NON_STANDARD_LIFE_NO_JUSTIFICATION - the useful life differs from Schedule II and no justification is written
  (acceptance test 5). Companies Act, Schedule II, Part A para 3(i) requires disclosure and technical justification.
* RESIDUAL_ABOVE_LIMIT_NO_JUSTIFICATION - the residual value is above the Schedule II limit (5% of cost) with no justification.
* SCHEDULE_II_CLASS_MISSING (warning) - a PPE asset has no Schedule II line, so its life cannot be compared.
* SCHEDULE_II_RULE_NOT_FOUND (warning) - the rule library has no such Schedule II line.

A finding stays open until the cause is fixed; then it is marked resolved (never deleted) and, if the problem comes back,
a new finding is raised. The same problem is never open twice (a partial unique index guarantees it).
"""
from __future__ import annotations

import datetime as dt
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Asset, AssetBasis, Finding
from app.money import round_money
from app.rules import library as rules
from app.rules.library import SCHEDULE_II, RuleNotFoundError

LIFE_DEFECT = "NON_STANDARD_LIFE_NO_JUSTIFICATION"
RESIDUAL_DEFECT = "RESIDUAL_ABOVE_LIMIT_NO_JUSTIFICATION"
CLASS_MISSING = "SCHEDULE_II_CLASS_MISSING"
RULE_MISSING = "SCHEDULE_II_RULE_NOT_FOUND"
ALL_BASIS_FINDING_TYPES = (LIFE_DEFECT, RESIDUAL_DEFECT, CLASS_MISSING, RULE_MISSING)


def _fingerprint(finding_type: str, table: str, subject_id: int) -> str:
    return f"{finding_type}:{table}:{subject_id}"


def raise_finding(
    db: Session, *, entity_id: int, finding_type: str, severity: str, subject_table: str, subject_id: int,
    message: str, details: dict | None = None, user_id: int | None = None,
) -> Finding:
    fingerprint = _fingerprint(finding_type, subject_table, subject_id)
    existing = db.scalars(
        select(Finding).where(Finding.entity_id == entity_id, Finding.fingerprint == fingerprint, Finding.status == "open")
    ).first()
    if existing is not None:
        if existing.message != message or existing.details != details:  # same problem, refreshed facts
            existing.message, existing.details = message, details
            db.flush()
        return existing
    finding = Finding(
        entity_id=entity_id, finding_type=finding_type, severity=severity, subject_table=subject_table, subject_id=subject_id,
        message=message, details=details, fingerprint=fingerprint, created_by=user_id,
    )
    db.add(finding)
    db.flush()
    return finding


def resolve_finding(db: Session, *, entity_id: int, finding_type: str, subject_table: str, subject_id: int) -> None:
    fingerprint = _fingerprint(finding_type, subject_table, subject_id)
    open_one = db.scalars(
        select(Finding).where(Finding.entity_id == entity_id, Finding.fingerprint == fingerprint, Finding.status == "open")
    ).first()
    if open_one is not None:
        open_one.status = "resolved"
        open_one.resolved_at = dt.datetime.now(dt.timezone.utc)
        db.flush()


def _reference_date(asset: Asset, basis: AssetBasis) -> dt.date:
    return basis.start_on or asset.available_for_use_on or asset.put_to_use_on or asset.acquired_on or dt.date.today()


def _life_rule(db: Session, code: str, ref: dt.date):
    try:
        return rules.rule(db, SCHEDULE_II, code, ref)
    except RuleNotFoundError:
        # A very old asset predates the edition's start date; the lives themselves have not changed, so use today's edition.
        return rules.rule(db, SCHEDULE_II, code, dt.date.today())


def evaluate_basis(db: Session, asset: Asset, basis: AssetBasis, user_id: int | None = None) -> dict[str, str | None]:
    """Compare one basis with the rule library, raise or resolve findings, and say where the life came from.

    Returns {"life_source": ...} so the caller can store whether the life is the Schedule II standard or a custom one.
    """
    common = dict(entity_id=asset.entity_id, subject_table="asset_basis", subject_id=basis.id)
    ref = _reference_date(asset, basis)
    life_source = basis.life_source if basis.life_source == "regulator_notified" else "custom"

    # ---- useful life against Schedule II (acceptance test 5) -------------------------------------------------------
    comparable = asset.asset_category == "ppe" and basis.useful_life_years is not None and life_source != "regulator_notified"
    raised: set[str] = set()
    if comparable:
        code = asset.schedule_ii_class_code
        if not code:
            raise_finding(db, finding_type=CLASS_MISSING, severity="warning", user_id=user_id, **common,
                          message="This asset has no Schedule II class, so its useful life cannot be compared with Schedule II.")
            raised.add(CLASS_MISSING)
        else:
            try:
                rule = _life_rule(db, code, ref)
            except RuleNotFoundError as exc:
                raise_finding(db, finding_type=RULE_MISSING, severity="warning", user_id=user_id, **common,
                              message=f"Schedule II line {code!r} is not in the rule library: {exc}", details={"class": code})
                raised.add(RULE_MISSING)
            else:
                standard = rule.life_years
                reference_only = bool(rule.conditions.get("reference_only")) or rule.conditions.get("statutory_value") is False
                if standard is not None and not reference_only:
                    used = Decimal(basis.useful_life_years).quantize(Decimal("0.01"))
                    standard = standard.quantize(Decimal("0.01"))
                    if used == standard:
                        life_source = "schedule_ii_standard"
                    elif not (basis.life_justification or "").strip():
                        raise_finding(
                            db, finding_type=LIFE_DEFECT, severity="defect", user_id=user_id, **common,
                            message=(f"Useful life {used} years differs from the Schedule II life of {standard} years "
                                     f"for {code}, and no justification is recorded. Schedule II Part A para 3(i) requires "
                                     "disclosure with technical justification."),
                            details={"schedule_ii_class_code": code, "standard_life_years": str(standard),
                                     "life_years_used": str(used), "citation": rule.citation},
                        )
                        raised.add(LIFE_DEFECT)
    for finding_type in (LIFE_DEFECT, CLASS_MISSING, RULE_MISSING):
        if finding_type not in raised:
            resolve_finding(db, finding_type=finding_type, **common)

    # ---- residual value against the Schedule II limit ---------------------------------------------------------------
    try:
        limit_pct = rules.residual_limit_pct(db, ref)
    except RuleNotFoundError:
        limit_pct = rules.residual_limit_pct(db, dt.date.today())
    allowed = round_money(Decimal(asset.cost) * limit_pct / Decimal(100))
    if Decimal(basis.residual) > allowed and not (basis.residual_justification or "").strip():
        raise_finding(
            db, finding_type=RESIDUAL_DEFECT, severity="defect", user_id=user_id, **common,
            message=(f"Residual value {basis.residual} is above the Schedule II limit of {limit_pct}% of cost ({allowed}) "
                     "and no justification is recorded."),
            details={"limit_pct": str(limit_pct), "allowed": str(allowed), "residual": str(basis.residual)},
        )
    else:
        resolve_finding(db, finding_type=RESIDUAL_DEFECT, **common)

    return {"life_source": life_source}
