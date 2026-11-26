"""Stage 8: component accounting

* component_policy: the cost above which an asset of a class must be assessed for components. Effective-dated. There is NO
  default row: until a person sets one, the app says "threshold not configured". Append-only: a change is a new row.
* component_assessment: who decided what about an asset's components, and when. Append-only.
* guard_component trigger: a component sits in the same entity, asset class and income-tax block as its parent, and a
  component cannot itself have components.

Revision ID: 0005
Revises: 0004
"""
import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

MONEY = sa.Numeric(18, 2)


def _audit_columns() -> list:
    return [
        sa.Column("created_by", sa.BigInteger(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("version", sa.Integer(), server_default="1", nullable=False),
    ]


def upgrade() -> None:
    op.create_table(
        "component_policy",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("entity_id", sa.BigInteger(), nullable=False),
        sa.Column("asset_class_id", sa.BigInteger(), nullable=False),
        sa.Column("effective_from", sa.Date(), nullable=False),
        sa.Column("cost_threshold", MONEY, nullable=False),
        sa.Column("part_pct_guidance", sa.Numeric(5, 2), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        *_audit_columns(),
        sa.CheckConstraint("cost_threshold >= 0", name=op.f("ck_component_policy_threshold_not_negative")),
        sa.CheckConstraint("part_pct_guidance IS NULL OR (part_pct_guidance > 0 AND part_pct_guidance <= 100)",
                           name=op.f("ck_component_policy_pct_range")),
        sa.ForeignKeyConstraint(["entity_id"], ["entity.id"], name=op.f("fk_component_policy_entity_id_entity")),
        sa.ForeignKeyConstraint(["asset_class_id"], ["asset_class.id"], name=op.f("fk_component_policy_asset_class_id_asset_class")),
        sa.ForeignKeyConstraint(["created_by"], ["app_user.id"], name=op.f("fk_component_policy_created_by_app_user")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_component_policy")),
    )
    op.create_index("ix_component_policy_class", "component_policy", ["asset_class_id", "effective_from"])

    op.create_table(
        "component_assessment",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("entity_id", sa.BigInteger(), nullable=False),
        sa.Column("asset_id", sa.BigInteger(), nullable=False),
        sa.Column("state", sa.String(30), nullable=False),
        sa.Column("basis_text", sa.Text(), nullable=True),
        sa.Column("assessed_on", sa.Date(), nullable=False),
        sa.Column("whole_cost", MONEY, nullable=False),
        sa.Column("cost_threshold", MONEY, nullable=True),
        *_audit_columns(),
        sa.CheckConstraint("state IN ('not_assessed', 'componentised', 'assessed_not_significant')",
                           name=op.f("ck_component_assessment_state")),
        sa.CheckConstraint("state <> 'assessed_not_significant' OR length(trim(coalesce(basis_text, ''))) > 0",
                           name=op.f("ck_component_assessment_not_significant_needs_basis")),
        sa.ForeignKeyConstraint(["entity_id"], ["entity.id"], name=op.f("fk_component_assessment_entity_id_entity")),
        sa.ForeignKeyConstraint(["asset_id", "entity_id"], ["asset.id", "asset.entity_id"], name="fk_component_assessment_asset_entity"),
        sa.ForeignKeyConstraint(["created_by"], ["app_user.id"], name=op.f("fk_component_assessment_created_by_app_user")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_component_assessment")),
    )
    op.create_index("ix_component_assessment_asset", "component_assessment", ["asset_id"])

    for table in ("component_policy", "component_assessment"):
        op.execute(f"CREATE TRIGGER trg_audit AFTER INSERT OR UPDATE OR DELETE ON {table} "
                   f"FOR EACH ROW EXECUTE FUNCTION audit_row_change()")
        op.execute(f"CREATE TRIGGER trg_{table}_append_only BEFORE UPDATE OR DELETE ON {table} "
                   f"FOR EACH ROW EXECUTE FUNCTION refuse_change()")

    op.execute("""
        CREATE FUNCTION guard_component() RETURNS trigger LANGUAGE plpgsql AS $$
        DECLARE parent asset%ROWTYPE;
        BEGIN
            IF NEW.is_component AND NEW.parent_asset_id IS NOT NULL THEN
                SELECT * INTO parent FROM asset WHERE id = NEW.parent_asset_id;
                IF FOUND AND (parent.id = NEW.id OR parent.is_component OR parent.entity_id <> NEW.entity_id
                              OR parent.asset_class_id <> NEW.asset_class_id
                              OR parent.block_class_code IS DISTINCT FROM NEW.block_class_code) THEN
                    RAISE EXCEPTION 'component_matches_parent: a component needs a parent that is not itself a component, in the same entity, asset class and tax block';
                END IF;
            END IF;
            RETURN NEW;
        END $$""")
    op.execute("CREATE TRIGGER trg_guard_component BEFORE INSERT OR UPDATE ON asset FOR EACH ROW EXECUTE FUNCTION guard_component()")


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_guard_component ON asset")
    op.execute("DROP FUNCTION IF EXISTS guard_component()")
    op.drop_table("component_assessment")
    op.drop_table("component_policy")
