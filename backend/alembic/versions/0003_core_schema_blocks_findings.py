"""Stage 3: core asset schema, blocks, findings, corrections

* asset / asset_class: `asset_kind` becomes `asset_category` (ppe | intangible | rou); `tax_class_code` becomes
  `block_class_code`; new shift_type, is_additional_dep_eligible, schedule_ii_class_code, created_by, version.
* asset_basis: gains entity_id, created_by, created_at, version.
* asset_event: event type `opening` is renamed `opening_balance`; recorded_* become created_*; corrections must carry a
  reason, may replace an event only once, and must match the event they replace (database trigger).
* new tables: block, finding. A database trigger raises `version` by one on every update of the core tables.

This migration assumes no asset data exists yet (true for the development database: Stage 3 is the first stage that
accepts assets).

Revision ID: 0003
Revises: 0002
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

MONEY = sa.Numeric(18, 2)
VERSIONED = ("asset", "asset_basis", "block", "finding")

TRIGGERS_UP = """
CREATE FUNCTION bump_version() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  NEW.version := OLD.version + 1;
  RETURN NEW;
END $$;

CREATE FUNCTION check_event_supersede() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE old_row asset_event%ROWTYPE;
BEGIN
  IF NEW.supersedes_event_id IS NULL THEN RETURN NEW; END IF;
  SELECT * INTO old_row FROM asset_event WHERE id = NEW.supersedes_event_id;
  IF old_row.asset_id <> NEW.asset_id OR old_row.entity_id <> NEW.entity_id
     OR old_row.event_type <> NEW.event_type OR old_row.basis IS DISTINCT FROM NEW.basis THEN
    RAISE EXCEPTION 'a correction must be for the same asset, event type and basis as the event it replaces'
      USING ERRCODE = 'integrity_constraint_violation';
  END IF;
  RETURN NEW;
END $$;

CREATE TRIGGER trg_asset_event_supersede BEFORE INSERT ON asset_event
  FOR EACH ROW EXECUTE FUNCTION check_event_supersede();
"""


def upgrade() -> None:
    # ---------------------------------------------------------------------------------------------- asset_class
    op.execute("ALTER TABLE asset_class RENAME COLUMN asset_kind TO asset_category")
    op.execute("ALTER TABLE asset_class RENAME COLUMN tax_class_code TO block_class_code")
    op.execute("ALTER TABLE asset_class DROP CONSTRAINT ck_asset_class_asset_kind")
    op.execute("ALTER TABLE asset_class ADD CONSTRAINT ck_asset_class_asset_category "
               "CHECK (asset_category IN ('ppe', 'intangible', 'rou'))")
    op.execute("ALTER TABLE asset_class RENAME CONSTRAINT uq_asset_class_id_entity_kind TO uq_asset_class_id_entity_category")
    op.add_column("asset_class", sa.Column("schedule_ii_class_code", sa.String(60), nullable=True))
    op.alter_column("asset_class", "block_class_code", type_=sa.String(60))

    # ---------------------------------------------------------------------------------------------------- asset
    op.execute("ALTER TABLE asset RENAME COLUMN asset_kind TO asset_category")
    op.execute("ALTER TABLE asset RENAME COLUMN tax_class_code TO block_class_code")
    op.alter_column("asset", "block_class_code", type_=sa.String(60))
    op.execute("ALTER TABLE asset DROP CONSTRAINT ck_asset_asset_kind")
    op.execute("ALTER TABLE asset ADD CONSTRAINT ck_asset_asset_category CHECK (asset_category IN ('ppe', 'intangible', 'rou'))")
    op.execute("ALTER TABLE asset RENAME CONSTRAINT fk_asset_class_matches_kind TO fk_asset_class_matches_category")
    op.add_column("asset", sa.Column("shift_type", sa.String(10), server_default="single", nullable=False))
    op.add_column("asset", sa.Column("is_additional_dep_eligible", sa.Boolean(), server_default=sa.text("false"), nullable=False))
    op.add_column("asset", sa.Column("schedule_ii_class_code", sa.String(60), nullable=True))
    op.add_column("asset", sa.Column("created_by", sa.BigInteger(), nullable=True))
    op.add_column("asset", sa.Column("version", sa.Integer(), server_default="1", nullable=False))
    op.create_foreign_key("fk_asset_created_by_app_user", "asset", "app_user", ["created_by"], ["id"])
    op.execute("ALTER TABLE asset ADD CONSTRAINT ck_asset_shift_type CHECK (shift_type IN ('single', 'double', 'triple'))")
    op.execute("ALTER TABLE asset ADD CONSTRAINT ck_asset_put_to_use_after_acquired "
               "CHECK (put_to_use_on IS NULL OR acquired_on IS NULL OR put_to_use_on >= acquired_on)")

    # ----------------------------------------------------------------------------------------------- asset_basis
    op.add_column("asset_basis", sa.Column("entity_id", sa.BigInteger(), nullable=True))
    op.execute("UPDATE asset_basis b SET entity_id = a.entity_id FROM asset a WHERE a.id = b.asset_id")
    op.alter_column("asset_basis", "entity_id", nullable=False)
    op.add_column("asset_basis", sa.Column("created_by", sa.BigInteger(), nullable=True))
    op.add_column("asset_basis", sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False))
    op.add_column("asset_basis", sa.Column("version", sa.Integer(), server_default="1", nullable=False))
    op.drop_constraint("fk_asset_basis_asset_id_asset", "asset_basis", type_="foreignkey")
    op.create_foreign_key("fk_asset_basis_entity_id_entity", "asset_basis", "entity", ["entity_id"], ["id"])
    op.create_foreign_key("fk_asset_basis_created_by_app_user", "asset_basis", "app_user", ["created_by"], ["id"])
    op.create_foreign_key("fk_asset_basis_asset_entity", "asset_basis", "asset", ["asset_id", "entity_id"], ["id", "entity_id"])

    # ----------------------------------------------------------------------------------------------- asset_event
    op.execute("ALTER TABLE asset_event DROP CONSTRAINT ck_asset_event_event_type")
    op.execute("ALTER TABLE asset_event ADD CONSTRAINT ck_asset_event_event_type CHECK (event_type IN "
               "('opening_balance', 'acquire', 'commission', 'improve', 'revalue', 'impair', 'transfer', 'dispose'))")
    op.execute("ALTER TABLE asset_event DROP CONSTRAINT ck_asset_event_opening_needs_basis_and_accumulated")
    op.execute("ALTER TABLE asset_event ADD CONSTRAINT ck_asset_event_opening_needs_basis_and_accumulated CHECK "
               "(event_type <> 'opening_balance' OR (basis IS NOT NULL AND accumulated_depreciation IS NOT NULL))")
    op.execute("ALTER TABLE asset_event DROP CONSTRAINT ck_asset_event_accumulated_only_on_opening")
    op.execute("ALTER TABLE asset_event ADD CONSTRAINT ck_asset_event_accumulated_only_on_opening CHECK "
               "(event_type = 'opening_balance' OR accumulated_depreciation IS NULL)")
    op.execute("ALTER TABLE asset_event RENAME COLUMN recorded_by TO created_by")
    op.execute("ALTER TABLE asset_event RENAME COLUMN recorded_at TO created_at")
    op.execute("ALTER TABLE asset_event RENAME CONSTRAINT fk_asset_event_recorded_by_app_user TO fk_asset_event_created_by_app_user")
    op.add_column("asset_event", sa.Column("version", sa.Integer(), server_default="1", nullable=False))
    op.add_column("asset_event", sa.Column("available_for_use_on", sa.Date(), nullable=True))
    op.add_column("asset_event", sa.Column("correction_reason", sa.Text(), nullable=True))
    op.execute("ALTER TABLE asset_event ADD CONSTRAINT ck_asset_event_correction_needs_reason CHECK "
               "(supersedes_event_id IS NULL OR length(trim(coalesce(correction_reason, ''))) > 0)")
    op.create_index("ux_asset_event_supersedes", "asset_event", ["supersedes_event_id"], unique=True)

    # ------------------------------------------------------------------------------------------------- block
    op.create_table(
        "block",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("entity_id", sa.BigInteger(), nullable=False),
        sa.Column("block_class_code", sa.String(60), nullable=False),
        sa.Column("tax_year_start", sa.SmallInteger(), nullable=False),
        sa.Column("rate_pct", sa.Numeric(7, 4), nullable=False),
        sa.Column("rule_version_id", sa.BigInteger(), nullable=False),
        sa.Column("opening_wdv", MONEY, server_default="0", nullable=False),
        sa.Column("additions_full", MONEY, server_default="0", nullable=False),
        sa.Column("additions_half", MONEY, server_default="0", nullable=False),
        sa.Column("deductions", MONEY, server_default="0", nullable=False),
        sa.Column("additional_dep", MONEY, server_default="0", nullable=False),
        sa.Column("additional_dep_brought_forward", MONEY, server_default="0", nullable=False),
        sa.Column("additional_dep_deferred", MONEY, server_default="0", nullable=False),
        sa.Column("depreciation", MONEY, nullable=True),
        sa.Column("closing_wdv", MONEY, nullable=True),
        sa.Column("created_by", sa.BigInteger(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("version", sa.Integer(), server_default="1", nullable=False),
        sa.CheckConstraint("tax_year_start BETWEEN 1990 AND 2200", name=op.f("ck_block_tax_year_range")),
        sa.CheckConstraint("rate_pct BETWEEN 0 AND 100", name=op.f("ck_block_rate_range")),
        sa.CheckConstraint(
            "opening_wdv >= 0 AND additions_full >= 0 AND additions_half >= 0 AND deductions >= 0 AND additional_dep >= 0 "
            "AND additional_dep_deferred >= 0 AND additional_dep_brought_forward >= 0",
            name=op.f("ck_block_amounts_not_negative"),
        ),
        sa.CheckConstraint("closing_wdv IS NULL OR closing_wdv >= 0", name=op.f("ck_block_closing_not_negative")),
        sa.ForeignKeyConstraint(["entity_id"], ["entity.id"], name=op.f("fk_block_entity_id_entity")),
        sa.ForeignKeyConstraint(["rule_version_id"], ["rule_version.id"], name=op.f("fk_block_rule_version_id_rule_version")),
        sa.ForeignKeyConstraint(["created_by"], ["app_user.id"], name=op.f("fk_block_created_by_app_user")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_block")),
        sa.UniqueConstraint("entity_id", "block_class_code", "tax_year_start", name=op.f("uq_block_entity_id")),
    )

    # ----------------------------------------------------------------------------------------------- finding
    op.create_table(
        "finding",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("entity_id", sa.BigInteger(), nullable=False),
        sa.Column("finding_type", sa.String(60), nullable=False),
        sa.Column("severity", sa.String(10), nullable=False),
        sa.Column("status", sa.String(10), server_default="open", nullable=False),
        sa.Column("subject_table", sa.String(40), nullable=False),
        sa.Column("subject_id", sa.BigInteger(), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("details", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("fingerprint", sa.String(200), nullable=False),
        sa.Column("created_by", sa.BigInteger(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("version", sa.Integer(), server_default="1", nullable=False),
        sa.CheckConstraint("severity IN ('defect', 'warning')", name=op.f("ck_finding_severity")),
        sa.CheckConstraint("status IN ('open', 'resolved')", name=op.f("ck_finding_status")),
        sa.ForeignKeyConstraint(["entity_id"], ["entity.id"], name=op.f("fk_finding_entity_id_entity")),
        sa.ForeignKeyConstraint(["created_by"], ["app_user.id"], name=op.f("fk_finding_created_by_app_user")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_finding")),
    )
    op.create_index("ix_finding_entity_status", "finding", ["entity_id", "status"])
    op.create_index("ux_finding_open_fingerprint", "finding", ["entity_id", "fingerprint"], unique=True,
                    postgresql_where=sa.text("status = 'open'"))

    # ----------------------------------------------------------------------------------------------- triggers
    op.execute(TRIGGERS_UP)
    for table in VERSIONED:
        op.execute(f"CREATE TRIGGER trg_bump_version BEFORE UPDATE ON {table} FOR EACH ROW EXECUTE FUNCTION bump_version()")
    for table in ("block", "finding"):
        op.execute(f"CREATE TRIGGER trg_audit AFTER INSERT OR UPDATE OR DELETE ON {table} "
                   f"FOR EACH ROW EXECUTE FUNCTION audit_row_change()")


def downgrade() -> None:
    for table in VERSIONED:
        op.execute(f"DROP TRIGGER IF EXISTS trg_bump_version ON {table}")
    op.execute("DROP TRIGGER IF EXISTS trg_asset_event_supersede ON asset_event")
    op.execute("DROP FUNCTION IF EXISTS check_event_supersede()")
    op.execute("DROP FUNCTION IF EXISTS bump_version()")
    op.drop_table("finding")
    op.drop_table("block")

    op.drop_index("ux_asset_event_supersedes", table_name="asset_event")
    op.execute("ALTER TABLE asset_event DROP CONSTRAINT ck_asset_event_correction_needs_reason")
    op.drop_column("asset_event", "correction_reason")
    op.drop_column("asset_event", "available_for_use_on")
    op.drop_column("asset_event", "version")
    op.execute("ALTER TABLE asset_event RENAME CONSTRAINT fk_asset_event_created_by_app_user TO fk_asset_event_recorded_by_app_user")
    op.execute("ALTER TABLE asset_event RENAME COLUMN created_at TO recorded_at")
    op.execute("ALTER TABLE asset_event RENAME COLUMN created_by TO recorded_by")
    op.execute("ALTER TABLE asset_event DROP CONSTRAINT ck_asset_event_accumulated_only_on_opening")
    op.execute("ALTER TABLE asset_event ADD CONSTRAINT ck_asset_event_accumulated_only_on_opening CHECK "
               "(event_type = 'opening' OR accumulated_depreciation IS NULL)")
    op.execute("ALTER TABLE asset_event DROP CONSTRAINT ck_asset_event_opening_needs_basis_and_accumulated")
    op.execute("ALTER TABLE asset_event ADD CONSTRAINT ck_asset_event_opening_needs_basis_and_accumulated CHECK "
               "(event_type <> 'opening' OR (basis IS NOT NULL AND accumulated_depreciation IS NOT NULL))")
    op.execute("ALTER TABLE asset_event DROP CONSTRAINT ck_asset_event_event_type")
    op.execute("ALTER TABLE asset_event ADD CONSTRAINT ck_asset_event_event_type CHECK (event_type IN "
               "('opening', 'acquire', 'commission', 'improve', 'revalue', 'impair', 'transfer', 'dispose'))")

    op.drop_constraint("fk_asset_basis_asset_entity", "asset_basis", type_="foreignkey")
    op.drop_constraint("fk_asset_basis_created_by_app_user", "asset_basis", type_="foreignkey")
    op.drop_constraint("fk_asset_basis_entity_id_entity", "asset_basis", type_="foreignkey")
    op.create_foreign_key("fk_asset_basis_asset_id_asset", "asset_basis", "asset", ["asset_id"], ["id"])
    op.drop_column("asset_basis", "version")
    op.drop_column("asset_basis", "created_at")
    op.drop_column("asset_basis", "created_by")
    op.drop_column("asset_basis", "entity_id")

    op.execute("ALTER TABLE asset DROP CONSTRAINT ck_asset_put_to_use_after_acquired")
    op.execute("ALTER TABLE asset DROP CONSTRAINT ck_asset_shift_type")
    op.drop_constraint("fk_asset_created_by_app_user", "asset", type_="foreignkey")
    for column in ("version", "created_by", "schedule_ii_class_code", "is_additional_dep_eligible", "shift_type"):
        op.drop_column("asset", column)
    op.execute("ALTER TABLE asset RENAME CONSTRAINT fk_asset_class_matches_category TO fk_asset_class_matches_kind")
    op.execute("ALTER TABLE asset DROP CONSTRAINT ck_asset_asset_category")
    op.execute("ALTER TABLE asset RENAME COLUMN block_class_code TO tax_class_code")
    op.execute("ALTER TABLE asset RENAME COLUMN asset_category TO asset_kind")
    op.execute("ALTER TABLE asset ADD CONSTRAINT ck_asset_asset_kind CHECK "
               "(asset_kind IN ('ppe', 'intangible', 'rou', 'investment_property'))")

    op.drop_column("asset_class", "schedule_ii_class_code")
    op.execute("ALTER TABLE asset_class RENAME CONSTRAINT uq_asset_class_id_entity_category TO uq_asset_class_id_entity_kind")
    op.execute("ALTER TABLE asset_class DROP CONSTRAINT ck_asset_class_asset_category")
    op.execute("ALTER TABLE asset_class RENAME COLUMN block_class_code TO tax_class_code")
    op.execute("ALTER TABLE asset_class RENAME COLUMN asset_category TO asset_kind")
    op.execute("ALTER TABLE asset_class ADD CONSTRAINT ck_asset_class_asset_kind CHECK "
               "(asset_kind IN ('ppe', 'intangible', 'rou', 'investment_property'))")
