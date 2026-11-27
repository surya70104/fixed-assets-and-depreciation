"""The deferred tax rate a person records for each year

The deferred tax bridge compares two things the app already works out. The one number it cannot work out is the rate, so a
person records it, with a reason, for each financial year. Append-only: a correction is a new row and the latest one counts.

Revision ID: 0012
Revises: 0011
"""
import sqlalchemy as sa
from alembic import op

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None

TABLE = "deferred_tax_rate"


def upgrade() -> None:
    op.create_table(
        TABLE,
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("entity_id", sa.BigInteger(), nullable=False),
        sa.Column("fy_start_year", sa.SmallInteger(), nullable=False),
        sa.Column("rate_pct", sa.Numeric(7, 4), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("created_by", sa.BigInteger(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("version", sa.Integer(), server_default="1", nullable=False),
        sa.CheckConstraint("rate_pct > 0 AND rate_pct < 100", name=op.f(f"ck_{TABLE}_rate_range")),
        sa.CheckConstraint("length(trim(reason)) > 0", name=op.f(f"ck_{TABLE}_reason_given")),
        sa.ForeignKeyConstraint(["entity_id"], ["entity.id"], name=op.f(f"fk_{TABLE}_entity_id_entity")),
        sa.ForeignKeyConstraint(["created_by"], ["app_user.id"], name=op.f(f"fk_{TABLE}_created_by_app_user")),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{TABLE}")),
    )
    op.create_index("ix_deferred_tax_rate_year", TABLE, ["entity_id", "fy_start_year"])
    op.execute(f"CREATE TRIGGER trg_audit AFTER INSERT OR UPDATE OR DELETE ON {TABLE} "
               f"FOR EACH ROW EXECUTE FUNCTION audit_row_change()")
    op.execute(f"CREATE TRIGGER trg_{TABLE}_append_only BEFORE UPDATE OR DELETE ON {TABLE} "
               f"FOR EACH ROW EXECUTE FUNCTION refuse_change()")


def downgrade() -> None:
    op.drop_table(TABLE)
