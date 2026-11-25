"""rule library: sealing and no-overlap

Stage 2. Makes historical rules safe:
* a version has `sealed_at`; once sealed it takes no new rules and cannot be unsealed;
* two versions of one rule set can never cover the same day (exclusion constraint);
* the only edits a version allows are: record who verified it, seal it once, and close an open end date once.

Revision ID: 0002
Revises: 0001
"""
from alembic import op
import sqlalchemy as sa

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

GUARD_NEW = """
CREATE OR REPLACE FUNCTION guard_rule_version() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF TG_OP = 'DELETE' THEN
    RAISE EXCEPTION 'rule_version rows cannot be deleted' USING ERRCODE = 'integrity_constraint_violation';
  END IF;
  IF (to_jsonb(NEW) - 'verified_by' - 'verified_on' - 'sealed_at' - 'effective_to')
     IS DISTINCT FROM (to_jsonb(OLD) - 'verified_by' - 'verified_on' - 'sealed_at' - 'effective_to') THEN
    RAISE EXCEPTION 'rule_version is never edited in place: create a new version' USING ERRCODE = 'integrity_constraint_violation';
  END IF;
  IF OLD.sealed_at IS NOT NULL AND NEW.sealed_at IS DISTINCT FROM OLD.sealed_at THEN
    RAISE EXCEPTION 'a sealed rule_version cannot be unsealed or re-sealed' USING ERRCODE = 'integrity_constraint_violation';
  END IF;
  IF OLD.effective_to IS NOT NULL AND NEW.effective_to IS DISTINCT FROM OLD.effective_to THEN
    RAISE EXCEPTION 'the end date of a rule_version is already set and cannot be changed' USING ERRCODE = 'integrity_constraint_violation';
  END IF;
  RETURN NEW;
END $$;

CREATE FUNCTION guard_rate_rule_insert() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF EXISTS (SELECT 1 FROM rule_version WHERE id = NEW.rule_version_id AND sealed_at IS NOT NULL) THEN
    RAISE EXCEPTION 'rule_version % is sealed: rules cannot be added to it', NEW.rule_version_id
      USING ERRCODE = 'integrity_constraint_violation';
  END IF;
  RETURN NEW;
END $$;

CREATE TRIGGER trg_rate_rule_sealed BEFORE INSERT ON rate_rule
  FOR EACH ROW EXECUTE FUNCTION guard_rate_rule_insert();
"""

GUARD_OLD = """
CREATE OR REPLACE FUNCTION guard_rule_version() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF TG_OP = 'DELETE' THEN
    RAISE EXCEPTION 'rule_version rows cannot be deleted' USING ERRCODE = 'integrity_constraint_violation';
  END IF;
  IF (to_jsonb(NEW) - 'verified_by' - 'verified_on') IS DISTINCT FROM (to_jsonb(OLD) - 'verified_by' - 'verified_on') THEN
    RAISE EXCEPTION 'rule_version is never edited in place: create a new version' USING ERRCODE = 'integrity_constraint_violation';
  END IF;
  RETURN NEW;
END $$;
"""


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS btree_gist")
    op.add_column("rule_version", sa.Column("sealed_at", sa.DateTime(timezone=True), nullable=True))
    op.execute(
        "ALTER TABLE rule_version ADD CONSTRAINT ex_rule_version_no_overlap "
        "EXCLUDE USING gist (rule_set_id WITH =, daterange(effective_from, effective_to, '[]') WITH &&)"
    )
    op.execute(GUARD_NEW)


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_rate_rule_sealed ON rate_rule")
    op.execute("DROP FUNCTION IF EXISTS guard_rate_rule_insert()")
    op.execute(GUARD_OLD)
    op.execute("ALTER TABLE rule_version DROP CONSTRAINT IF EXISTS ex_rule_version_no_overlap")
    op.drop_column("rule_version", "sealed_at")
