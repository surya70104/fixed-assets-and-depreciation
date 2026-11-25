"""Database rules: the structure must make the spec's mistakes impossible, not merely discouraged."""
from __future__ import annotations

import datetime as dt
from decimal import Decimal

import pytest
from sqlalchemy import inspect, select, text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session

from app.db import set_audit_user
from app.models import (
    Asset,
    AssetBasis,
    AssetClass,
    AssetEvent,
    AuditLog,
    Entity,
    RateRule,
    RuleSet,
    RuleVersion,
)
from tests.conftest import make_user

DAY = dt.date(2026, 4, 1)


def make_entity(db: Session, code: str = "ACME") -> Entity:
    entity = Entity(code=code, name=f"{code} Ltd", framework="ind_as")
    db.add(entity)
    db.flush()
    return entity


def make_class(db: Session, entity: Entity, kind: str = "ppe", code: str | None = None) -> AssetClass:
    cls = AssetClass(entity_id=entity.id, code=code or f"CL-{kind}", name=f"{kind} class", asset_category=kind)
    db.add(cls)
    db.flush()
    return cls


def make_asset(db: Session, entity: Entity, cls: AssetClass, code: str = "A-1", **kw) -> Asset:
    asset = Asset(
        entity_id=entity.id, code=code, description="Test asset", asset_class_id=cls.id, asset_category=cls.asset_category,
        cost=Decimal("100000.00"), **kw,
    )
    db.add(asset)
    db.flush()
    return asset


def opening(db: Session, asset: Asset, basis: str = "schedule_ii", **kw) -> AssetEvent:
    event = AssetEvent(
        entity_id=asset.entity_id, asset_id=asset.id, event_type="opening_balance", basis=basis, occurred_on=DAY,
        amount=Decimal("100000.00"), accumulated_depreciation=Decimal("40000.00"), **kw,
    )
    db.add(event)
    db.flush()
    return event


def fails(db: Session, action) -> str:
    """Run something that must be refused by the database; roll back the failed step; return the error text."""
    db.commit()  # keep what was set up
    with pytest.raises((IntegrityError, DBAPIError)) as caught:
        action()
        db.flush()
    db.rollback()
    return str(caught.value)


# ---------------------------------------------------------------- one asset table, three kinds -------------------
def test_ppe_intangible_and_rou_live_in_one_asset_table(db):
    entity = make_entity(db)
    for kind in ("ppe", "intangible", "rou"):
        make_asset(db, entity, make_class(db, entity, kind), code=f"A-{kind}")
    kinds = set(db.scalars(select(Asset.asset_category).where(Asset.entity_id == entity.id)))
    assert kinds == {"ppe", "intangible", "rou"}


def test_asset_kind_must_match_its_class(db):
    entity = make_entity(db)
    ppe_class = make_class(db, entity, "ppe")
    db.commit()
    message = fails(db, lambda: db.add(Asset(
        entity_id=entity.id, code="BAD", description="x", asset_class_id=ppe_class.id, asset_category="rou")))
    assert "fk_asset_class_matches_category" in message


def test_asset_cannot_use_another_entitys_class(db):
    one, two = make_entity(db, "ONE"), make_entity(db, "TWO")
    class_of_one = make_class(db, one, "ppe")
    db.commit()
    fails(db, lambda: db.add(Asset(
        entity_id=two.id, code="X", description="x", asset_class_id=class_of_one.id, asset_category="ppe")))


# ---------------------------------------------------------------- acceptance test 1: no tax WDV on the asset ------
def test_asset_has_no_tax_written_down_value_column(engine):
    columns = {c["name"] for c in inspect(engine).get_columns("asset")}
    assert not [c for c in columns if "wdv" in c or "written" in c]
    assert not [c for c in columns if "tax" in c]  # no tax column of any kind on the asset
    assert "block_class_code" in columns  # the asset only POINTS at its block
    basis_columns = {c["name"] for c in inspect(engine).get_columns("asset_basis")}
    assert not [c for c in basis_columns if "tax" in c or "wdv" in c]


def test_money_columns_store_exactly_two_decimal_places(engine):
    with engine.connect() as conn:
        rows = conn.execute(text(
            "SELECT table_name, column_name, numeric_precision, numeric_scale FROM information_schema.columns "
            "WHERE table_schema = 'public' AND data_type = 'numeric' AND column_name IN "
            "('cost','amount','accumulated_depreciation','tax_adjustment','consideration','residual')")).all()
    assert rows, "expected money columns"
    assert all((r.numeric_precision, r.numeric_scale) == (18, 2) for r in rows), rows


def test_money_round_trips_without_loss(db):
    entity = make_entity(db)
    asset = make_asset(db, entity, make_class(db, entity))
    asset.cost = Decimal("123456789012345.67")
    db.commit()
    db.expire_all()
    assert db.get(Asset, asset.id).cost == Decimal("123456789012345.67")


# ---------------------------------------------------------------- cut-over opening balances ----------------------
def test_opening_balance_is_recorded_per_basis(db):
    entity = make_entity(db)
    asset = make_asset(db, entity, make_class(db, entity))
    opening(db, asset, "schedule_ii")
    opening(db, asset, "ind_as")
    count = db.query(AssetEvent).filter_by(asset_id=asset.id, event_type="opening_balance").count()
    assert count == 2


def test_opening_event_needs_basis_and_accumulated_depreciation(db):
    entity = make_entity(db)
    asset = make_asset(db, entity, make_class(db, entity))
    db.commit()
    message = fails(db, lambda: db.add(AssetEvent(
        entity_id=entity.id, asset_id=asset.id, event_type="opening_balance", occurred_on=DAY, amount=Decimal("1.00"))))
    assert "opening_needs_basis_and_accumulated" in message


def test_only_opening_events_carry_accumulated_depreciation(db):
    entity = make_entity(db)
    asset = make_asset(db, entity, make_class(db, entity))
    db.commit()
    message = fails(db, lambda: db.add(AssetEvent(
        entity_id=entity.id, asset_id=asset.id, event_type="acquire", occurred_on=DAY, amount=Decimal("1.00"),
        accumulated_depreciation=Decimal("5.00"))))
    assert "accumulated_only_on_opening" in message


def test_event_must_belong_to_the_same_entity_as_its_asset(db):
    one, two = make_entity(db, "ONE"), make_entity(db, "TWO")
    asset = make_asset(db, one, make_class(db, one))
    db.commit()
    fails(db, lambda: db.add(AssetEvent(
        entity_id=two.id, asset_id=asset.id, event_type="acquire", occurred_on=DAY, amount=Decimal("1.00"))))


def test_tax_cost_adjustment_travels_on_the_event_not_the_asset(db):
    entity = make_entity(db)
    asset = make_asset(db, entity, make_class(db, entity))
    event = AssetEvent(
        entity_id=entity.id, asset_id=asset.id, event_type="acquire", occurred_on=DAY, amount=Decimal("118000.00"),
        tax_adjustment=Decimal("-18000.00"), tax_adjustment_reason="GST input credit claimed (section 39(1))")
    db.add(event)
    db.flush()
    assert event.tax_adjustment == Decimal("-18000.00")


# ---------------------------------------------------------------- append-only events ---------------------------
def test_asset_events_cannot_be_edited_or_deleted(db):
    entity = make_entity(db)
    asset = make_asset(db, entity, make_class(db, entity))
    event = opening(db, asset)
    db.commit()
    assert "append-only" in fails(db, lambda: db.execute(
        text("UPDATE asset_event SET amount = 1 WHERE id = :i"), {"i": event.id}))
    assert "append-only" in fails(db, lambda: db.execute(
        text("DELETE FROM asset_event WHERE id = :i"), {"i": event.id}))


def test_a_correction_is_a_new_event_pointing_at_the_old_one(db):
    entity = make_entity(db)
    asset = make_asset(db, entity, make_class(db, entity))
    wrong = opening(db, asset)
    fix = AssetEvent(
        entity_id=entity.id, asset_id=asset.id, event_type="opening_balance", basis="schedule_ii", occurred_on=DAY,
        amount=Decimal("100000.00"), accumulated_depreciation=Decimal("45000.00"), supersedes_event_id=wrong.id,
        correction_reason="Accumulated depreciation re-agreed with the ledger")
    db.add(fix)
    db.flush()
    assert fix.supersedes_event_id == wrong.id


# ---------------------------------------------------------------- component states (Q9, acceptance test 4 base) ----
def test_component_state_defaults_to_not_assessed_and_is_limited_to_three_values(db):
    entity = make_entity(db)
    asset = make_asset(db, entity, make_class(db, entity))
    db.refresh(asset)
    assert asset.component_state == "not_assessed"
    fails(db, lambda: setattr(asset, "component_state", "maybe"))


def test_not_significant_requires_a_written_basis(db):
    entity = make_entity(db)
    asset = make_asset(db, entity, make_class(db, entity))
    db.commit()
    message = fails(db, lambda: setattr(asset, "component_state", "assessed_not_significant"))
    assert "not_significant_needs_basis" in message


def test_a_component_must_have_a_parent(db):
    entity = make_entity(db)
    cls = make_class(db, entity)
    db.commit()
    assert "component_has_parent" in fails(db, lambda: make_asset(db, entity, cls, code="C-1", is_component=True))


def test_basic_value_checks(db):
    entity = make_entity(db)
    cls = make_class(db, entity)
    db.commit()
    assert "cost_not_negative" in fails(db, lambda: db.add(Asset(
        entity_id=entity.id, code="N", description="x", asset_class_id=cls.id, asset_category="ppe", cost=Decimal("-1"))))
    assert "quantity_positive" in fails(db, lambda: db.add(Asset(
        entity_id=entity.id, code="Q", description="x", asset_class_id=cls.id, asset_category="ppe", quantity=Decimal("0"))))


def test_basis_rows_are_unique_per_asset_and_basis(db):
    entity = make_entity(db)
    asset = make_asset(db, entity, make_class(db, entity))
    db.add(AssetBasis(entity_id=entity.id, asset_id=asset.id, basis="schedule_ii", method="straight_line", useful_life_years=Decimal("15")))
    db.flush()
    db.commit()
    fails(db, lambda: db.add(AssetBasis(entity_id=entity.id, asset_id=asset.id, basis="schedule_ii", method="written_down")))


# ---------------------------------------------------------------- audit trail ------------------------------------
def test_inserts_and_updates_are_audited_with_the_acting_user(db):
    user = make_user(db)
    set_audit_user(db, user.id)
    entity = make_entity(db)
    entity.name = "Renamed Ltd"
    db.flush()
    rows = list(db.scalars(select(AuditLog).where(AuditLog.table_name == "entity", AuditLog.row_id == str(entity.id))
                           .order_by(AuditLog.id)))
    assert [r.action for r in rows] == ["INSERT", "UPDATE"]
    assert all(r.user_id == user.id for r in rows)
    assert rows[1].old_data["name"] == "ACME Ltd" and rows[1].new_data["name"] == "Renamed Ltd"


def test_audit_log_cannot_be_edited_or_deleted(db):
    make_entity(db)
    db.commit()
    assert "append-only" in fails(db, lambda: db.execute(text("UPDATE audit_log SET action = 'X'")))
    assert "append-only" in fails(db, lambda: db.execute(text("DELETE FROM audit_log")))


# ---------------------------------------------------------------- rule library: empty and never edited in place --
def test_migrations_do_not_seed_rules(engine):
    with engine.connect() as conn:
        for table in ("rule_set", "rule_version", "rate_rule"):
            assert conn.execute(text(f"SELECT count(*) FROM {table}")).scalar() == 0, table


def _rule_version(db: Session) -> RuleVersion:
    rule_set = RuleSet(code="test-set", kind="tax_rate")
    db.add(rule_set)
    db.flush()
    version = RuleVersion(rule_set_id=rule_set.id, version_label="v1", effective_from=dt.date(2026, 4, 1), citation="test")
    db.add(version)
    db.flush()
    return version


def test_rule_version_is_not_edited_in_place_but_can_be_marked_verified(db):
    version = _rule_version(db)
    version.verified_by = "A. Reviewer, CA"
    version.verified_on = dt.date(2026, 11, 30)
    db.flush()  # allowed
    db.commit()
    assert "never edited in place" in fails(db, lambda: setattr(version, "citation", "changed"))
    assert "cannot be deleted" in fails(db, lambda: db.delete(version))


def test_rate_rules_are_append_only_and_bounded(db):
    version = _rule_version(db)
    rule = RateRule(rule_version_id=version.id, class_code="X", rate_pct=Decimal("15"), citation="test")
    db.add(rule)
    db.flush()
    db.commit()
    assert "append-only" in fails(db, lambda: setattr(rule, "rate_pct", Decimal("16")))
    assert "rate_range" in fails(db, lambda: db.add(
        RateRule(rule_version_id=version.id, class_code="Y", rate_pct=Decimal("150"), citation="test")))
