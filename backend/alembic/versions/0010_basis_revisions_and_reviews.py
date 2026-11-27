"""Changes to a books basis apply from a date; yearly review of useful life, residual value and method

Before this, editing a basis recalculated every year, including past ones.

* asset_basis_revision: every change to the method, useful life, residual or start date of an asset that is in use, with the
  values before and after. 'estimate' applies from effective_from (earlier years stay as they were); 'correction' says the
  earlier values were a mistake, so the years they covered are recalculated. Append-only.
* basis_review: the yearly review Ind AS 16 / AS 10 asks for (who, when, for which year). Append-only.
Edits made BEFORE this change cannot be classified and are left as they are (the audit log still holds the old values).

Revision ID: 0010
Revises: 0009
"""
import sqlalchemy as sa
from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None

MONEY = sa.Numeric(18, 2)
LIFE = sa.Numeric(6, 2)


def _tail(table: str) -> list:
    return [
        sa.Column("created_by", sa.BigInteger(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("version", sa.Integer(), server_default="1", nullable=False),
        sa.ForeignKeyConstraint(["entity_id"], ["entity.id"], name=op.f(f"fk_{table}_entity_id_entity")),
        sa.ForeignKeyConstraint(["asset_id", "entity_id"], ["asset.id", "asset.entity_id"], name=f"fk_{table}_asset_entity"),
        sa.ForeignKeyConstraint(["created_by"], ["app_user.id"], name=op.f(f"fk_{table}_created_by_app_user")),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{table}")),
    ]


def upgrade() -> None:
    op.create_table(
        "asset_basis_revision",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("entity_id", sa.BigInteger(), nullable=False),
        sa.Column("asset_id", sa.BigInteger(), nullable=False),
        sa.Column("asset_basis_id", sa.BigInteger(), nullable=False),
        sa.Column("kind", sa.String(12), nullable=False),
        sa.Column("effective_from", sa.Date(), nullable=True),
        sa.Column("previous_method", sa.String(20), nullable=False),
        sa.Column("previous_useful_life_years", LIFE, nullable=True),
        sa.Column("previous_residual", MONEY, nullable=False),
        sa.Column("previous_start_on", sa.Date(), nullable=True),
        sa.Column("method", sa.String(20), nullable=False),
        sa.Column("useful_life_years", LIFE, nullable=True),
        sa.Column("residual", MONEY, nullable=False),
        sa.Column("start_on", sa.Date(), nullable=True),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.CheckConstraint("kind IN ('estimate', 'correction')", name=op.f("ck_asset_basis_revision_kind")),
        sa.CheckConstraint("(kind = 'estimate') = (effective_from IS NOT NULL)", name=op.f("ck_asset_basis_revision_date_for_estimate")),
        sa.CheckConstraint("length(trim(reason)) > 0", name=op.f("ck_asset_basis_revision_reason")),
        sa.ForeignKeyConstraint(["asset_basis_id"], ["asset_basis.id"], name=op.f("fk_asset_basis_revision_asset_basis_id_asset_basis")),
        *_tail("asset_basis_revision"),
    )
    op.create_index("ix_asset_basis_revision_basis", "asset_basis_revision", ["asset_basis_id"])
    op.create_table(
        "basis_review",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("entity_id", sa.BigInteger(), nullable=False),
        sa.Column("asset_id", sa.BigInteger(), nullable=False),
        sa.Column("fy_start_year", sa.SmallInteger(), nullable=False),
        sa.Column("reviewed_on", sa.Date(), nullable=False),
        sa.Column("reviewed_by", sa.String(200), nullable=False),
        sa.Column("note", sa.Text(), nullable=False),
        sa.CheckConstraint("length(trim(reviewed_by)) > 0 AND length(trim(note)) > 0", name=op.f("ck_basis_review_who_and_what")),
        *_tail("basis_review"),
    )
    op.create_index("ix_basis_review_year", "basis_review", ["entity_id", "fy_start_year"])
    for table in ("asset_basis_revision", "basis_review"):
        op.execute(f"CREATE TRIGGER trg_audit AFTER INSERT OR UPDATE OR DELETE ON {table} "
                   f"FOR EACH ROW EXECUTE FUNCTION audit_row_change()")
        op.execute(f"CREATE TRIGGER trg_{table}_append_only BEFORE UPDATE OR DELETE ON {table} "
                   f"FOR EACH ROW EXECUTE FUNCTION refuse_change()")


def downgrade() -> None:
    op.drop_table("basis_review")
    op.drop_table("asset_basis_revision")
