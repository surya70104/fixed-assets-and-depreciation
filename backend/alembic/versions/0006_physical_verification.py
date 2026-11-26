"""Stage 9: physical verification

* verification_programme: one cycle's plan (start date and length in months). No default length.
* verification_item: the assets selected for a programme.
* verification: what a person found when they checked an asset. Append-only; a correction is a new row.
* verification_treatment: what was done about a discrepancy, and whether it is material. Append-only.
An item or programme that has verification records cannot be deleted (foreign keys).

Revision ID: 0006
Revises: 0005
"""
import sqlalchemy as sa
from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None

TABLES = ("verification_programme", "verification_item", "verification", "verification_treatment")


def _audit_columns() -> list:
    return [
        sa.Column("created_by", sa.BigInteger(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("version", sa.Integer(), server_default="1", nullable=False),
    ]


def _common(table: str) -> list:
    return [
        sa.ForeignKeyConstraint(["entity_id"], ["entity.id"], name=op.f(f"fk_{table}_entity_id_entity")),
        sa.ForeignKeyConstraint(["created_by"], ["app_user.id"], name=op.f(f"fk_{table}_created_by_app_user")),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{table}")),
    ]


def upgrade() -> None:
    op.create_table(
        "verification_programme",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("entity_id", sa.BigInteger(), nullable=False),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("cycle_start", sa.Date(), nullable=False),
        sa.Column("cycle_months", sa.SmallInteger(), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        *_audit_columns(),
        sa.CheckConstraint("cycle_months BETWEEN 1 AND 120", name=op.f("ck_verification_programme_cycle_months_range")),
        sa.UniqueConstraint("entity_id", "name", name=op.f("uq_verification_programme_entity_id")),
        sa.UniqueConstraint("id", "entity_id", name="uq_verification_programme_id_entity"),
        *_common("verification_programme"),
    )
    op.create_table(
        "verification_item",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("entity_id", sa.BigInteger(), nullable=False),
        sa.Column("programme_id", sa.BigInteger(), nullable=False),
        sa.Column("asset_id", sa.BigInteger(), nullable=False),
        sa.Column("planned_by", sa.Date(), nullable=True),
        *_audit_columns(),
        sa.UniqueConstraint("programme_id", "asset_id", name=op.f("uq_verification_item_programme_id")),
        sa.ForeignKeyConstraint(["programme_id", "entity_id"], ["verification_programme.id", "verification_programme.entity_id"],
                                name="fk_verification_item_programme_entity"),
        sa.ForeignKeyConstraint(["asset_id", "entity_id"], ["asset.id", "asset.entity_id"], name="fk_verification_item_asset_entity"),
        *_common("verification_item"),
    )
    op.create_index("ix_verification_item_asset", "verification_item", ["asset_id"])
    op.create_table(
        "verification",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("entity_id", sa.BigInteger(), nullable=False),
        sa.Column("item_id", sa.BigInteger(), nullable=False),
        sa.Column("verified_by", sa.String(200), nullable=False),
        sa.Column("verified_on", sa.Date(), nullable=False),
        sa.Column("found", sa.Boolean(), nullable=False),
        sa.Column("observed_location", sa.Text(), nullable=True),
        sa.Column("observed_quantity", sa.Numeric(18, 3), nullable=True),
        sa.Column("discrepancy_type", sa.String(20), nullable=True),
        sa.Column("discrepancy_note", sa.Text(), nullable=True),
        sa.Column("evidence", sa.Text(), nullable=True),
        sa.Column("register_location", sa.Text(), nullable=True),
        sa.Column("register_quantity", sa.Numeric(18, 3), nullable=False),
        sa.Column("correction_reason", sa.Text(), nullable=True),
        *_audit_columns(),
        sa.CheckConstraint("length(trim(verified_by)) > 0", name=op.f("ck_verification_verifier_named")),
        sa.CheckConstraint("discrepancy_type IS NULL OR discrepancy_type IN ('missing', 'location', 'quantity', 'condition', 'other')",
                           name=op.f("ck_verification_discrepancy_type")),
        sa.CheckConstraint("found OR discrepancy_type IS NOT DISTINCT FROM 'missing'", name=op.f("ck_verification_not_found_is_missing")),
        sa.CheckConstraint("discrepancy_type IS NULL OR length(trim(coalesce(discrepancy_note, ''))) > 0",
                           name=op.f("ck_verification_discrepancy_needs_note")),
        sa.ForeignKeyConstraint(["item_id"], ["verification_item.id"], name=op.f("fk_verification_item_id_verification_item")),
        *_common("verification"),
    )
    op.create_index("ix_verification_item", "verification", ["item_id"])
    op.create_table(
        "verification_treatment",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("entity_id", sa.BigInteger(), nullable=False),
        sa.Column("verification_id", sa.BigInteger(), nullable=False),
        sa.Column("materiality", sa.String(20), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("action_note", sa.Text(), nullable=False),
        sa.Column("books_adjusted", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("treated_on", sa.Date(), nullable=False),
        *_audit_columns(),
        sa.CheckConstraint("materiality IN ('not_decided', 'material', 'not_material')", name=op.f("ck_verification_treatment_materiality")),
        sa.CheckConstraint("status IN ('in_progress', 'dealt_with')", name=op.f("ck_verification_treatment_status")),
        sa.CheckConstraint("status <> 'dealt_with' OR materiality <> 'not_decided'",
                           name=op.f("ck_verification_treatment_dealt_with_needs_materiality")),
        sa.CheckConstraint("length(trim(action_note)) > 0", name=op.f("ck_verification_treatment_note_not_blank")),
        sa.ForeignKeyConstraint(["verification_id"], ["verification.id"],
                                name=op.f("fk_verification_treatment_verification_id_verification")),
        *_common("verification_treatment"),
    )
    op.create_index("ix_verification_treatment_record", "verification_treatment", ["verification_id"])

    for table in TABLES:
        op.execute(f"CREATE TRIGGER trg_audit AFTER INSERT OR UPDATE OR DELETE ON {table} "
                   f"FOR EACH ROW EXECUTE FUNCTION audit_row_change()")
    # a plan can be removed while nothing has been recorded against it, but never silently rewritten
    for table in ("verification_programme", "verification_item"):
        op.execute(f"CREATE TRIGGER trg_{table}_no_update BEFORE UPDATE ON {table} FOR EACH ROW EXECUTE FUNCTION refuse_change()")
    for table in ("verification", "verification_treatment"):
        op.execute(f"CREATE TRIGGER trg_{table}_append_only BEFORE UPDATE OR DELETE ON {table} "
                   f"FOR EACH ROW EXECUTE FUNCTION refuse_change()")


def downgrade() -> None:
    for table in reversed(TABLES):
        op.drop_table(table)
