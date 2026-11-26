"""Freehold land: a class that is never depreciated

* asset_class.is_land. A land class is PPE, immovable (it answers the title-deed question), and has no Schedule II line and
  no income-tax block (land is not a depreciable asset for tax).
* asset_basis.method gains 'not_depreciated': no useful life, no residual. A trigger allows it for land classes only, and
  allows nothing else for them - so a machine can never be switched off from depreciation.

Revision ID: 0008
Revises: 0007
"""
import sqlalchemy as sa
from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("asset_class", sa.Column("is_land", sa.Boolean(), server_default=sa.text("false"), nullable=False))
    op.execute("ALTER TABLE asset_class ADD CONSTRAINT ck_asset_class_land_shape CHECK (NOT is_land OR (asset_category = 'ppe' "
               "AND is_immovable AND schedule_ii_class_code IS NULL AND block_class_code IS NULL))")
    op.execute("ALTER TABLE asset_basis DROP CONSTRAINT ck_asset_basis_method")
    op.execute("ALTER TABLE asset_basis ADD CONSTRAINT ck_asset_basis_method "
               "CHECK (method IN ('straight_line', 'written_down', 'not_depreciated'))")
    op.execute("ALTER TABLE asset_basis ADD CONSTRAINT ck_asset_basis_not_depreciated_shape "
               "CHECK (method <> 'not_depreciated' OR (useful_life_years IS NULL AND residual = 0))")
    op.execute("""
        CREATE FUNCTION guard_land_basis() RETURNS trigger LANGUAGE plpgsql AS $$
        DECLARE land boolean;
        BEGIN
            SELECT c.is_land INTO land FROM asset a JOIN asset_class c ON c.id = a.asset_class_id WHERE a.id = NEW.asset_id;
            IF FOUND AND land IS DISTINCT FROM (NEW.method = 'not_depreciated') THEN
                RAISE EXCEPTION 'land_basis: freehold land is never depreciated, and only freehold land may be left undepreciated';
            END IF;
            RETURN NEW;
        END $$""")
    op.execute("CREATE TRIGGER trg_guard_land_basis BEFORE INSERT OR UPDATE ON asset_basis "
               "FOR EACH ROW EXECUTE FUNCTION guard_land_basis()")


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_guard_land_basis ON asset_basis")
    op.execute("DROP FUNCTION IF EXISTS guard_land_basis()")
    op.execute("ALTER TABLE asset_basis DROP CONSTRAINT ck_asset_basis_not_depreciated_shape")
    op.execute("ALTER TABLE asset_basis DROP CONSTRAINT ck_asset_basis_method")
    op.execute("ALTER TABLE asset_basis ADD CONSTRAINT ck_asset_basis_method CHECK (method IN ('straight_line', 'written_down'))")
    op.execute("ALTER TABLE asset_class DROP CONSTRAINT ck_asset_class_land_shape")
    op.drop_column("asset_class", "is_land")
