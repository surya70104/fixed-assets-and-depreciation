"""Stage 16: transfers, splitting an existing asset, quantity that can be unrecorded, the benami document, an expense-account
check, scanned verification results, impairment indicators and typed-in comparative figures

Revision ID: 0014
Revises: 0013
"""
import sqlalchemy as sa
from alembic import op

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None

MONEY = sa.Numeric(18, 2)
ROLES_BEFORE = "role IN ('gross_block', 'accumulated_depreciation', 'depreciation_expense', 'disposal_proceeds', 'cwip')"
ROLES_AFTER = ("role IN ('gross_block', 'accumulated_depreciation', 'depreciation_expense', 'disposal_proceeds', 'cwip', "
               "'expense_review')")
KIND_BEFORE = "kind IN ('estimate', 'correction')"
KIND_AFTER = "kind IN ('estimate', 'correction', 'split')"
DATE_BEFORE = "(kind = 'estimate') = (effective_from IS NOT NULL)"
DATE_AFTER = "(kind IN ('estimate', 'split')) = (effective_from IS NOT NULL)"
CATEGORIES = ("'market_value_decline', 'adverse_environment', 'interest_rates', 'other_external', 'damage_or_obsolescence', "
              "'change_in_use', 'poor_performance', 'other_internal'")


def _tail(table: str, *extra) -> list:
    return [
        sa.Column("created_by", sa.BigInteger(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("version", sa.Integer(), server_default="1", nullable=False),
        sa.ForeignKeyConstraint(["entity_id"], ["entity.id"], name=op.f(f"fk_{table}_entity_id_entity")),
        sa.ForeignKeyConstraint(["created_by"], ["app_user.id"], name=op.f(f"fk_{table}_created_by_app_user")),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{table}")),
        *extra,
    ]


def _asset_fk(table: str, column: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint([column], ["asset.id"], name=op.f(f"fk_{table}_{column}_asset"))


def _guard(table: str, *, audited: bool = True) -> None:
    if audited:
        op.execute(f"CREATE TRIGGER trg_audit AFTER INSERT OR UPDATE OR DELETE ON {table} "
                   f"FOR EACH ROW EXECUTE FUNCTION audit_row_change()")
    op.execute(f"CREATE TRIGGER trg_{table}_append_only BEFORE UPDATE OR DELETE ON {table} "
               f"FOR EACH ROW EXECUTE FUNCTION refuse_change()")


def upgrade() -> None:
    # quantity: "not recorded" is now possible. Rows that already exist keep the value they have.
    op.alter_column("asset", "quantity", existing_type=sa.Numeric(18, 3), nullable=True, server_default=None)
    op.alter_column("verification", "register_quantity", existing_type=sa.Numeric(18, 3), nullable=True)
    op.add_column("verification", sa.Column("source", sa.String(10), server_default="manual", nullable=False))
    op.add_column("verification", sa.Column("scan_reference", sa.Text(), nullable=True))
    op.create_check_constraint(op.f("ck_verification_source"), "verification",
                               "source = 'manual' OR (source = 'scan' AND length(trim(coalesce(scan_reference, ''))) > 0)")

    op.add_column("asset", sa.Column("split_on", sa.Date(), nullable=True))

    op.create_table(
        "impairment_indicator",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("entity_id", sa.BigInteger(), nullable=False),
        sa.Column("asset_id", sa.BigInteger(), nullable=False),
        sa.Column("identified_on", sa.Date(), nullable=False),
        sa.Column("category", sa.String(30), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.CheckConstraint(f"category IN ({CATEGORIES})", name=op.f("ck_impairment_indicator_category")),
        sa.CheckConstraint("length(trim(description)) > 0", name=op.f("ck_impairment_indicator_described")),
        *_tail("impairment_indicator", _asset_fk("impairment_indicator", "asset_id")),
    )
    op.create_index("ix_impairment_indicator_asset", "impairment_indicator", ["asset_id"])
    _guard("impairment_indicator")

    op.add_column("asset_event", sa.Column("from_location", sa.Text(), nullable=True))
    op.add_column("asset_event", sa.Column("to_location", sa.Text(), nullable=True))
    op.add_column("asset_event", sa.Column("indicator_id", sa.BigInteger(), nullable=True))
    op.create_foreign_key(op.f("fk_asset_event_indicator_id_impairment_indicator"), "asset_event", "impairment_indicator",
                          ["indicator_id"], ["id"])

    op.create_table(
        "asset_split",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("entity_id", sa.BigInteger(), nullable=False),
        sa.Column("parent_asset_id", sa.BigInteger(), nullable=False),
        sa.Column("child_asset_id", sa.BigInteger(), nullable=False),
        sa.Column("basis", sa.String(20), nullable=False),
        sa.Column("split_on", sa.Date(), nullable=False),
        sa.Column("register_cost", MONEY, nullable=False),
        sa.Column("cost", MONEY, nullable=False),
        sa.Column("accumulated", MONEY, nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.CheckConstraint("basis IN ('schedule_ii', 'ind_as')", name=op.f("ck_asset_split_basis")),
        sa.CheckConstraint("register_cost > 0 AND cost >= 0 AND accumulated >= 0 AND accumulated <= cost",
                           name=op.f("ck_asset_split_amounts")),
        sa.UniqueConstraint("child_asset_id", "basis", name="uq_asset_split_child_asset_id"),
        *_tail("asset_split", _asset_fk("asset_split", "parent_asset_id"), _asset_fk("asset_split", "child_asset_id")),
    )
    op.create_index("ix_asset_split_parent", "asset_split", ["parent_asset_id"])
    _guard("asset_split")

    op.drop_constraint(op.f("ck_asset_basis_revision_kind"), "asset_basis_revision", type_="check")
    op.create_check_constraint(op.f("ck_asset_basis_revision_kind"), "asset_basis_revision", KIND_AFTER)
    op.drop_constraint(op.f("ck_asset_basis_revision_date_for_estimate"), "asset_basis_revision", type_="check")
    op.create_check_constraint(op.f("ck_asset_basis_revision_date_for_estimate"), "asset_basis_revision", DATE_AFTER)

    op.create_table(
        "caro_document",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("entity_id", sa.BigInteger(), nullable=False),
        sa.Column("benami_id", sa.BigInteger(), nullable=False),
        sa.Column("file_name", sa.String(200), nullable=False),
        sa.Column("content_type", sa.String(100), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("content", sa.LargeBinary(), nullable=False),
        sa.CheckConstraint("size_bytes > 0 AND size_bytes = octet_length(content)", name=op.f("ck_caro_document_size")),
        sa.UniqueConstraint("benami_id", name="uq_caro_document_benami_id"),
        *_tail("caro_document", sa.ForeignKeyConstraint(["benami_id"], ["caro_benami.id"],
                                                        name=op.f("fk_caro_document_benami_id_caro_benami"))),
    )
    # no audit trigger: it would copy the whole file into the audit log. The row cannot change and says who added it.
    _guard("caro_document", audited=False)

    op.drop_constraint(op.f("ck_ledger_mapping_role"), "ledger_mapping", type_="check")
    op.create_check_constraint(op.f("ck_ledger_mapping_role"), "ledger_mapping", ROLES_AFTER)

    amounts = ("gross_opening", "additions", "gross_revaluation", "gross_disposals", "gross_closing", "accumulated_opening",
               "charge", "impairment", "accumulated_disposals", "accumulated_revaluation", "accumulated_closing")
    op.create_table(
        "comparative_figure",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("entity_id", sa.BigInteger(), nullable=False),
        sa.Column("fy_start_year", sa.SmallInteger(), nullable=False),
        sa.Column("basis", sa.String(20), nullable=False),
        sa.Column("asset_class_id", sa.BigInteger(), nullable=False),
        *[sa.Column(name, MONEY, nullable=False) for name in amounts],
        sa.Column("source_reference", sa.Text(), nullable=False),
        sa.CheckConstraint("basis IN ('schedule_ii', 'ind_as')", name=op.f("ck_comparative_figure_basis")),
        sa.CheckConstraint("gross_closing = gross_opening + additions + gross_revaluation - gross_disposals",
                           name=op.f("ck_comparative_figure_gross_adds_up")),
        sa.CheckConstraint("accumulated_closing = accumulated_opening + charge + impairment - accumulated_disposals "
                           "- accumulated_revaluation", name=op.f("ck_comparative_figure_accumulated_adds_up")),
        sa.CheckConstraint("length(trim(source_reference)) > 0", name=op.f("ck_comparative_figure_source_given")),
        *_tail("comparative_figure", sa.ForeignKeyConstraint(
            ["asset_class_id"], ["asset_class.id"], name=op.f("fk_comparative_figure_asset_class_id_asset_class"))),
    )
    op.create_index("ix_comparative_figure_year", "comparative_figure", ["entity_id", "fy_start_year"])
    _guard("comparative_figure")


def downgrade() -> None:
    op.drop_table("comparative_figure")
    op.execute("DELETE FROM ledger_mapping WHERE role = 'expense_review'")
    op.drop_constraint(op.f("ck_ledger_mapping_role"), "ledger_mapping", type_="check")
    op.create_check_constraint(op.f("ck_ledger_mapping_role"), "ledger_mapping", ROLES_BEFORE)
    op.drop_table("caro_document")
    op.drop_constraint(op.f("ck_asset_basis_revision_kind"), "asset_basis_revision", type_="check")
    op.create_check_constraint(op.f("ck_asset_basis_revision_kind"), "asset_basis_revision", KIND_BEFORE)
    op.drop_constraint(op.f("ck_asset_basis_revision_date_for_estimate"), "asset_basis_revision", type_="check")
    op.create_check_constraint(op.f("ck_asset_basis_revision_date_for_estimate"), "asset_basis_revision", DATE_BEFORE)
    op.drop_table("asset_split")
    op.drop_constraint(op.f("fk_asset_event_indicator_id_impairment_indicator"), "asset_event", type_="foreignkey")
    op.drop_column("asset_event", "indicator_id")
    op.drop_column("asset_event", "to_location")
    op.drop_column("asset_event", "from_location")
    op.drop_table("impairment_indicator")
    op.drop_column("asset", "split_on")
    op.drop_constraint(op.f("ck_verification_source"), "verification", type_="check")
    op.drop_column("verification", "scan_reference")
    op.drop_column("verification", "source")
    op.execute("UPDATE asset SET quantity = 1 WHERE quantity IS NULL")
    op.alter_column("asset", "quantity", existing_type=sa.Numeric(18, 3), nullable=False, server_default="1")
