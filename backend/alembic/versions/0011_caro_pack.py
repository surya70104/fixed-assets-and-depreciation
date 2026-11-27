"""CARO 3(i)(e): what the company represents about benami proceedings

The other four limbs of CARO 3(i) are worked out from the register. This one cannot be: a person records the company's
written representation, year by year. Append-only: a correction is a new row and the latest one counts.
(Whether CARO applies to the company is kept on `entity`, which has had the two columns since the first migration.)

Revision ID: 0011
Revises: 0010
"""
import sqlalchemy as sa
from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None

TABLE = "caro_benami"


def upgrade() -> None:
    op.create_table(
        TABLE,
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("entity_id", sa.BigInteger(), nullable=False),
        sa.Column("fy_start_year", sa.SmallInteger(), nullable=False),
        sa.Column("has_proceedings", sa.Boolean(), nullable=False),
        sa.Column("proceedings_details", sa.Text(), nullable=True),
        sa.Column("disclosed_in_financial_statements", sa.Boolean(), nullable=True),
        sa.Column("representation_reference", sa.Text(), nullable=False),
        sa.Column("represented_by", sa.String(200), nullable=False),
        sa.Column("represented_on", sa.Date(), nullable=False),
        sa.Column("created_by", sa.BigInteger(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("version", sa.Integer(), server_default="1", nullable=False),
        sa.CheckConstraint(
            "(has_proceedings AND length(trim(coalesce(proceedings_details, ''))) > 0 "
            "AND disclosed_in_financial_statements IS NOT NULL) "
            "OR (NOT has_proceedings AND proceedings_details IS NULL AND disclosed_in_financial_statements IS NULL)",
            name=op.f(f"ck_{TABLE}_answer_is_complete")),
        sa.CheckConstraint("length(trim(representation_reference)) > 0 AND length(trim(represented_by)) > 0",
                           name=op.f(f"ck_{TABLE}_representation_attached")),
        sa.ForeignKeyConstraint(["entity_id"], ["entity.id"], name=op.f(f"fk_{TABLE}_entity_id_entity")),
        sa.ForeignKeyConstraint(["created_by"], ["app_user.id"], name=op.f(f"fk_{TABLE}_created_by_app_user")),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{TABLE}")),
    )
    op.create_index("ix_caro_benami_year", TABLE, ["entity_id", "fy_start_year"])
    op.execute(f"CREATE TRIGGER trg_audit AFTER INSERT OR UPDATE OR DELETE ON {TABLE} "
               f"FOR EACH ROW EXECUTE FUNCTION audit_row_change()")
    op.execute(f"CREATE TRIGGER trg_{TABLE}_append_only BEFORE UPDATE OR DELETE ON {TABLE} "
               f"FOR EACH ROW EXECUTE FUNCTION refuse_change()")


def downgrade() -> None:
    op.drop_table(TABLE)
