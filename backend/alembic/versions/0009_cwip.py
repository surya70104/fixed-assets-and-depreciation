"""Stage 11: capital work in progress (and intangible assets under development)

* cwip: one project and its ORIGINAL plan (cost and completion date). Never edited, because Schedule III compares with the
  original plan. Removable only while nothing has been recorded.
* cwip_event: what happened (spend, suspend, resume, revised estimate, capitalise, write off). Append-only. A mistake is
  replaced, or voided, by a new row with a reason. Cost to date, status and the capitalisation date are worked out from it.

Revision ID: 0009
Revises: 0008
"""
import sqlalchemy as sa
from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None

MONEY = sa.Numeric(18, 2)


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
        "cwip",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("entity_id", sa.BigInteger(), nullable=False),
        sa.Column("kind", sa.String(12), nullable=False),
        sa.Column("code", sa.String(60), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("started_on", sa.Date(), nullable=False),
        sa.Column("original_plan_cost", MONEY, nullable=False),
        sa.Column("planned_completion", sa.Date(), nullable=False),
        *_audit_columns(),
        sa.CheckConstraint("kind IN ('ppe', 'intangible')", name=op.f("ck_cwip_kind")),
        sa.CheckConstraint("original_plan_cost > 0", name=op.f("ck_cwip_plan_cost_positive")),
        sa.CheckConstraint("planned_completion >= started_on", name=op.f("ck_cwip_plan_dates")),
        sa.UniqueConstraint("entity_id", "code", name=op.f("uq_cwip_entity_id")),
        sa.UniqueConstraint("id", "entity_id", name="uq_cwip_id_entity"),
        *_common("cwip"),
    )
    op.create_table(
        "cwip_event",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("entity_id", sa.BigInteger(), nullable=False),
        sa.Column("cwip_id", sa.BigInteger(), nullable=False),
        sa.Column("event_type", sa.String(12), nullable=False),
        sa.Column("occurred_on", sa.Date(), nullable=False),
        sa.Column("amount", MONEY, nullable=True),
        sa.Column("expected_completion", sa.Date(), nullable=True),
        sa.Column("expected_cost", MONEY, nullable=True),
        sa.Column("asset_id", sa.BigInteger(), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("supersedes_event_id", sa.BigInteger(), nullable=True),
        sa.Column("is_void", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("correction_reason", sa.Text(), nullable=True),
        *_audit_columns(),
        sa.CheckConstraint("event_type IN ('spend', 'suspend', 'resume', 'estimate', 'capitalise', 'write_off')",
                           name=op.f("ck_cwip_event_event_type")),
        sa.CheckConstraint("event_type <> 'spend' OR (amount IS NOT NULL AND amount > 0)", name=op.f("ck_cwip_event_spend_amount")),
        sa.CheckConstraint("event_type <> 'estimate' OR expected_completion IS NOT NULL", name=op.f("ck_cwip_event_estimate_date")),
        sa.CheckConstraint("asset_id IS NULL OR event_type = 'capitalise'", name=op.f("ck_cwip_event_asset_on_capitalise")),
        sa.CheckConstraint("NOT is_void OR supersedes_event_id IS NOT NULL", name=op.f("ck_cwip_event_void_replaces")),
        sa.CheckConstraint("supersedes_event_id IS NULL OR length(trim(coalesce(correction_reason, ''))) > 0",
                           name=op.f("ck_cwip_event_correction_needs_reason")),
        sa.ForeignKeyConstraint(["cwip_id", "entity_id"], ["cwip.id", "cwip.entity_id"], name="fk_cwip_event_cwip_entity"),
        sa.ForeignKeyConstraint(["asset_id", "entity_id"], ["asset.id", "asset.entity_id"], name="fk_cwip_event_asset_entity"),
        sa.ForeignKeyConstraint(["supersedes_event_id"], ["cwip_event.id"], name=op.f("fk_cwip_event_supersedes_event_id_cwip_event")),
        *_common("cwip_event"),
    )
    op.create_index("ix_cwip_event_project", "cwip_event", ["cwip_id", "occurred_on"])
    op.create_index("ux_cwip_event_supersedes", "cwip_event", ["supersedes_event_id"], unique=True)

    for table in ("cwip", "cwip_event"):
        op.execute(f"CREATE TRIGGER trg_audit AFTER INSERT OR UPDATE OR DELETE ON {table} "
                   f"FOR EACH ROW EXECUTE FUNCTION audit_row_change()")
    op.execute("CREATE TRIGGER trg_cwip_no_update BEFORE UPDATE ON cwip FOR EACH ROW EXECUTE FUNCTION refuse_change()")
    op.execute("CREATE TRIGGER trg_cwip_event_append_only BEFORE UPDATE OR DELETE ON cwip_event "
               "FOR EACH ROW EXECUTE FUNCTION refuse_change()")


def downgrade() -> None:
    op.drop_table("cwip_event")
    op.drop_table("cwip")
