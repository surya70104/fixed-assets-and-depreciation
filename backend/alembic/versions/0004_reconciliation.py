"""Stage 6: ledger mappings, reconciliation runs, resolution of findings

* entity: capitalisation_threshold (additions below it are flagged), spine_ref (the entity's name in the Financial Spine).
* ledger_mapping: links a Trial Balance account to a role (gross block, accumulated depreciation, depreciation expense,
  disposal proceeds, CWIP) and an asset class.
* recon_run / recon_line: every reconciliation is kept, with the exact locked Trial Balance it used. Both are append-only.
* finding: resolution_kind (fixed | explained), resolution_note, resolved_by - so a difference can be explained in writing.

Revision ID: 0004
Revises: 0003
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None

MONEY = sa.Numeric(18, 2)


def upgrade() -> None:
    # ---------------------------------------------------------------------------------------------------- entity
    op.add_column("entity", sa.Column("capitalisation_threshold", MONEY, nullable=True))
    op.add_column("entity", sa.Column("spine_ref", sa.String(200), nullable=True))
    op.execute("ALTER TABLE entity ADD CONSTRAINT ck_entity_capitalisation_threshold "
               "CHECK (capitalisation_threshold IS NULL OR capitalisation_threshold >= 0)")

    # --------------------------------------------------------------------------------------------------- finding
    op.add_column("finding", sa.Column("resolution_kind", sa.String(10), nullable=True))
    op.add_column("finding", sa.Column("resolution_note", sa.Text(), nullable=True))
    op.add_column("finding", sa.Column("resolved_by", sa.BigInteger(), nullable=True))
    op.create_foreign_key("fk_finding_resolved_by_app_user", "finding", "app_user", ["resolved_by"], ["id"])
    op.execute("ALTER TABLE finding ADD CONSTRAINT ck_finding_resolution_kind "
               "CHECK (resolution_kind IS NULL OR resolution_kind IN ('fixed', 'explained'))")

    # --------------------------------------------------------------------------------------------- ledger_mapping
    op.create_table(
        "ledger_mapping",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("entity_id", sa.BigInteger(), nullable=False),
        sa.Column("account_code", sa.String(200), nullable=False),
        sa.Column("account_name", sa.Text(), nullable=True),
        sa.Column("role", sa.String(30), nullable=False),
        sa.Column("asset_class_id", sa.BigInteger(), nullable=True),
        sa.Column("created_by", sa.BigInteger(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("version", sa.Integer(), server_default="1", nullable=False),
        sa.CheckConstraint("role IN ('gross_block', 'accumulated_depreciation', 'depreciation_expense', 'disposal_proceeds', 'cwip')",
                           name=op.f("ck_ledger_mapping_role")),
        sa.CheckConstraint("role NOT IN ('gross_block', 'accumulated_depreciation') OR asset_class_id IS NOT NULL",
                           name=op.f("ck_ledger_mapping_class_required")),
        sa.ForeignKeyConstraint(["entity_id"], ["entity.id"], name=op.f("fk_ledger_mapping_entity_id_entity")),
        sa.ForeignKeyConstraint(["asset_class_id"], ["asset_class.id"], name=op.f("fk_ledger_mapping_asset_class_id_asset_class")),
        sa.ForeignKeyConstraint(["created_by"], ["app_user.id"], name=op.f("fk_ledger_mapping_created_by_app_user")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_ledger_mapping")),
        sa.UniqueConstraint("entity_id", "account_code", name=op.f("uq_ledger_mapping_entity_id")),
    )

    # ------------------------------------------------------------------------------------------------- recon_run
    op.create_table(
        "recon_run",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("entity_id", sa.BigInteger(), nullable=False),
        sa.Column("fy_start_year", sa.SmallInteger(), nullable=False),
        sa.Column("basis", sa.String(20), nullable=False),
        sa.Column("status", sa.String(15), nullable=False),
        sa.Column("tb_source", sa.String(40), nullable=False),
        sa.Column("tb_snapshot_ref", sa.Text(), nullable=False),
        sa.Column("tb_content_hash", sa.String(64), nullable=False),
        sa.Column("tb_entity_ref", sa.Text(), nullable=False),
        sa.Column("tb_period_start", sa.Date(), nullable=False),
        sa.Column("tb_period_end", sa.Date(), nullable=False),
        sa.Column("tb_locked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("summary", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("differences_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("created_by", sa.BigInteger(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("version", sa.Integer(), server_default="1", nullable=False),
        sa.CheckConstraint("basis IN ('schedule_ii', 'ind_as')", name=op.f("ck_recon_run_basis")),
        sa.CheckConstraint("status IN ('clean', 'differences')", name=op.f("ck_recon_run_status")),
        sa.ForeignKeyConstraint(["entity_id"], ["entity.id"], name=op.f("fk_recon_run_entity_id_entity")),
        sa.ForeignKeyConstraint(["created_by"], ["app_user.id"], name=op.f("fk_recon_run_created_by_app_user")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_recon_run")),
    )
    op.create_index("ix_recon_run_entity", "recon_run", ["entity_id", "fy_start_year"])

    # ------------------------------------------------------------------------------------------------ recon_line
    op.create_table(
        "recon_line",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("recon_run_id", sa.BigInteger(), nullable=False),
        sa.Column("entity_id", sa.BigInteger(), nullable=False),
        sa.Column("check_code", sa.String(40), nullable=False),
        sa.Column("asset_class_id", sa.BigInteger(), nullable=True),
        sa.Column("subject_label", sa.Text(), nullable=False),
        sa.Column("line_item", sa.String(40), nullable=False),
        sa.Column("register_amount", MONEY, nullable=True),
        sa.Column("ledger_amount", MONEY, nullable=True),
        sa.Column("difference", MONEY, nullable=True),
        sa.Column("status", sa.String(15), nullable=False),
        sa.Column("message", sa.Text(), nullable=True),
        sa.Column("finding_id", sa.BigInteger(), nullable=True),
        sa.Column("created_by", sa.BigInteger(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("version", sa.Integer(), server_default="1", nullable=False),
        sa.CheckConstraint("status IN ('matched', 'difference', 'flagged', 'unmapped', 'not_checked', 'explained')",
                           name=op.f("ck_recon_line_status")),
        sa.ForeignKeyConstraint(["recon_run_id"], ["recon_run.id"], name=op.f("fk_recon_line_recon_run_id_recon_run")),
        sa.ForeignKeyConstraint(["entity_id"], ["entity.id"], name=op.f("fk_recon_line_entity_id_entity")),
        sa.ForeignKeyConstraint(["asset_class_id"], ["asset_class.id"], name=op.f("fk_recon_line_asset_class_id_asset_class")),
        sa.ForeignKeyConstraint(["finding_id"], ["finding.id"], name=op.f("fk_recon_line_finding_id_finding")),
        sa.ForeignKeyConstraint(["created_by"], ["app_user.id"], name=op.f("fk_recon_line_created_by_app_user")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_recon_line")),
    )
    op.create_index("ix_recon_line_run", "recon_line", ["recon_run_id", "check_code"])

    # ----------------------------------------------------------------------------------------------- triggers
    for table in ("ledger_mapping", "recon_run", "recon_line"):
        op.execute(f"CREATE TRIGGER trg_audit AFTER INSERT OR UPDATE OR DELETE ON {table} "
                   f"FOR EACH ROW EXECUTE FUNCTION audit_row_change()")
    op.execute("CREATE TRIGGER trg_bump_version BEFORE UPDATE ON ledger_mapping FOR EACH ROW EXECUTE FUNCTION bump_version()")
    # a reconciliation is a record of what was true on the day it ran: it is never edited or deleted
    for table in ("recon_run", "recon_line"):
        op.execute(f"CREATE TRIGGER trg_{table}_append_only BEFORE UPDATE OR DELETE ON {table} "
                   f"FOR EACH ROW EXECUTE FUNCTION refuse_change()")


def downgrade() -> None:
    for table in ("recon_run", "recon_line"):
        op.execute(f"DROP TRIGGER IF EXISTS trg_{table}_append_only ON {table}")
    op.drop_table("recon_line")
    op.drop_table("recon_run")
    op.drop_table("ledger_mapping")
    op.execute("ALTER TABLE finding DROP CONSTRAINT ck_finding_resolution_kind")
    op.drop_constraint("fk_finding_resolved_by_app_user", "finding", type_="foreignkey")
    op.drop_column("finding", "resolved_by")
    op.drop_column("finding", "resolution_note")
    op.drop_column("finding", "resolution_kind")
    op.execute("ALTER TABLE entity DROP CONSTRAINT ck_entity_capitalisation_threshold")
    op.drop_column("entity", "spine_ref")
    op.drop_column("entity", "capitalisation_threshold")
