"""Stage 10: revaluation details, immovable property and title deeds

* asset_event.is_registered_valuer: for a revaluation, was it based on a registered valuer's valuation? (CARO 3(i)(d))
* asset_class.is_immovable: every asset of such a class must answer the title-deed question (acceptance test 8).
* immovable: the title-deed answer, entered once and used for both CARO 3(i)(c) and the Schedule III disclosure.
  Append-only: a change is a new row and the latest one counts.

Revision ID: 0007
Revises: 0006
"""
import sqlalchemy as sa
from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("asset_event", sa.Column("is_registered_valuer", sa.Boolean(), nullable=True))
    op.add_column("asset_class", sa.Column("is_immovable", sa.Boolean(), server_default=sa.text("false"), nullable=False))
    op.create_table(
        "immovable",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("entity_id", sa.BigInteger(), nullable=False),
        sa.Column("asset_id", sa.BigInteger(), nullable=False),
        sa.Column("property_description", sa.Text(), nullable=False),
        sa.Column("is_lessee_property", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("lease_reference", sa.Text(), nullable=True),
        sa.Column("held_in_company_name", sa.Boolean(), nullable=True),
        sa.Column("title_holder", sa.Text(), nullable=True),
        sa.Column("related_party", sa.String(20), nullable=True),
        sa.Column("held_since", sa.Date(), nullable=True),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("in_dispute", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("dispute_note", sa.Text(), nullable=True),
        sa.Column("bs_line_item", sa.Text(), nullable=True),
        sa.Column("created_by", sa.BigInteger(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("version", sa.Integer(), server_default="1", nullable=False),
        # a property is either leased by the company (outside the disclosure) or answers "is it in the company's name?"
        sa.CheckConstraint("(is_lessee_property AND length(trim(coalesce(lease_reference, ''))) > 0 AND held_in_company_name IS NULL) "
                           "OR (NOT is_lessee_property AND held_in_company_name IS NOT NULL "
                           "AND length(trim(coalesce(title_holder, ''))) > 0)", name=op.f("ck_immovable_question_answered")),
        # a failure carries everything its disclosure row needs
        sa.CheckConstraint("held_in_company_name IS DISTINCT FROM false OR (held_since IS NOT NULL AND related_party IS NOT NULL "
                           "AND length(trim(coalesce(reason, ''))) > 0 AND length(trim(coalesce(bs_line_item, ''))) > 0)",
                           name=op.f("ck_immovable_failure_is_complete")),
        sa.CheckConstraint("related_party IS NULL OR related_party IN ('none', 'promoter', 'director', 'relative', 'employee')",
                           name=op.f("ck_immovable_related_party")),
        sa.CheckConstraint("NOT in_dispute OR length(trim(coalesce(dispute_note, ''))) > 0", name=op.f("ck_immovable_dispute_explained")),
        sa.ForeignKeyConstraint(["entity_id"], ["entity.id"], name=op.f("fk_immovable_entity_id_entity")),
        sa.ForeignKeyConstraint(["asset_id", "entity_id"], ["asset.id", "asset.entity_id"], name="fk_immovable_asset_entity"),
        sa.ForeignKeyConstraint(["created_by"], ["app_user.id"], name=op.f("fk_immovable_created_by_app_user")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_immovable")),
    )
    op.create_index("ix_immovable_asset", "immovable", ["asset_id"])
    op.execute("CREATE TRIGGER trg_audit AFTER INSERT OR UPDATE OR DELETE ON immovable FOR EACH ROW EXECUTE FUNCTION audit_row_change()")
    op.execute("CREATE TRIGGER trg_immovable_append_only BEFORE UPDATE OR DELETE ON immovable "
               "FOR EACH ROW EXECUTE FUNCTION refuse_change()")


def downgrade() -> None:
    op.drop_table("immovable")
    op.drop_column("asset_class", "is_immovable")
    op.drop_column("asset_event", "is_registered_valuer")
