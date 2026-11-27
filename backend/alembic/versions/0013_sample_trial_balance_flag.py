"""A company uses the sample Trial Balance files only if it was explicitly seeded as a demo

Before this, whenever no Financial Spine was configured the app read the sample files for ANY company whose code matched one,
so a real company could be compared with made-up numbers. Now `entity.uses_sample_trial_balance` must be true, and only the
demo seed script sets it. Existing companies are left false: nothing is guessed from their names. A demo company made
earlier is switched back on with  scripts\\seed_demo.py --enable-sample-trial-balance CODE.

Revision ID: 0013
Revises: 0012
"""
import sqlalchemy as sa
from alembic import op

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("entity", sa.Column("uses_sample_trial_balance", sa.Boolean(), server_default=sa.text("false"), nullable=False))


def downgrade() -> None:
    op.drop_column("entity", "uses_sample_trial_balance")
