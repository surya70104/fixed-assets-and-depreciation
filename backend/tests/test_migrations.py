"""The migrations themselves: they must build the database, undo it, and build it again."""
from alembic import command
from sqlalchemy import create_engine, inspect, text

from tests.conftest import alembic_config

EXPECTED_TABLES = {
    "entity", "app_user", "entity_member", "asset_class", "asset", "asset_basis", "asset_event",
    "rule_set", "rule_version", "rate_rule", "audit_log", "block", "finding",
    "ledger_mapping", "recon_run", "recon_line", "component_policy", "component_assessment",
    "verification_programme", "verification_item", "verification", "verification_treatment", "immovable", "cwip", "cwip_event", "asset_basis_revision", "basis_review", "caro_benami", "deferred_tax_rate", "impairment_indicator", "asset_split", "caro_document", "comparative_figure",
}


def _tables(url: str) -> set[str]:
    engine = create_engine(url)
    try:
        return set(inspect(engine).get_table_names()) - {"alembic_version"}
    finally:
        engine.dispose()


def test_upgrade_downgrade_upgrade_round_trip(temp_database):
    cfg = alembic_config(temp_database)
    command.upgrade(cfg, "head")
    assert _tables(temp_database) == EXPECTED_TABLES

    command.downgrade(cfg, "base")
    assert _tables(temp_database) == set()
    engine = create_engine(temp_database)
    with engine.connect() as conn:
        left_over = conn.execute(
            text("SELECT proname FROM pg_proc WHERE proname IN ('audit_row_change','refuse_change','guard_rule_version','guard_rate_rule_insert','bump_version','check_event_supersede','guard_component','guard_land_basis')")
        ).all()
    engine.dispose()
    assert left_over == []

    command.upgrade(cfg, "head")
    assert _tables(temp_database) == EXPECTED_TABLES


def test_models_and_migrations_agree(temp_database):
    """If a model changes without a migration, this fails (autogenerate would still find differences)."""
    from alembic.autogenerate import compare_metadata
    from alembic.migration import MigrationContext

    from app.models import Base

    command.upgrade(alembic_config(temp_database), "head")
    engine = create_engine(temp_database)
    with engine.connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn), Base.metadata)
    engine.dispose()
    assert diff == []
