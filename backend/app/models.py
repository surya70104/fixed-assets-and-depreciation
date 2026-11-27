"""Database tables (Stages 1-3).

Design rules worth knowing:
* ONE `asset` table holds tangible assets (PPE), intangibles and right-of-use assets. The `asset_category` column
  says which. It must match the asset's class (enforced by a composite foreign key).
* The asset carries NO tax written-down value. Tax depreciation lives on the `block` (computed in Stage 5). An asset
  only POINTS at its block through `block_class_code`; the block row for a tax year is found by (entity, class, year).
* The 180-day test is never stored. The asset keeps the DATES (acquired_on, put_to_use_on, disposed_on); the test is
  worked out from them whenever it is needed, so correcting a date in March simply changes the answer.
* `asset_event` is append-only (a database trigger refuses UPDATE and DELETE). A correction is a NEW event that supersedes
  an earlier one. The dates on the asset are derived from the effective (not superseded) events.
  Cut-over balances are `opening_balance` events, so clients can start part-way through an asset's life.
* `finding` is where the system raises defects (e.g. a non-standard useful life with no justification) instead of
  accepting them silently.
* Every core table carries entity_id, created_by, created_at and version (version goes up by one on every update,
  by a database trigger).
* Text columns with a fixed set of values use CHECK constraints (simple, visible in the database).
"""
from __future__ import annotations

import datetime as dt
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    FetchedValue,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    LargeBinary,
    MetaData,
    Numeric,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, ExcludeConstraint
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}

FRAMEWORKS = ("ind_as", "as", "voluntary_ind_as")
TAX_REGIMES = ("normal", "concessional")
CARO_STATUSES = ("applicable", "exempt", "not_assessed")
CONVENTIONS = ("exact_days", "monthly", "quarterly")
ROLES = ("preparer", "reviewer", "read_only")
ASSET_CATEGORIES = ("ppe", "intangible", "rou")
SHIFT_TYPES = ("single", "double", "triple")
COMPONENT_STATES = ("not_assessed", "componentised", "assessed_not_significant")
BASES = ("schedule_ii", "ind_as")
METHODS = ("straight_line", "written_down", "not_depreciated")  # the last: freehold land only
LIFE_SOURCES = ("schedule_ii_standard", "custom", "regulator_notified")
EVENT_TYPES = ("opening_balance", "acquire", "commission", "improve", "revalue", "impair", "transfer", "dispose")
FINDING_SEVERITIES = ("defect", "warning")
FINDING_STATUSES = ("open", "resolved")
RESOLUTION_KINDS = ("fixed", "explained")
# expense_review: an expense account to be looked at for capital purchases written off (Stage 16)
LEDGER_ROLES = ("gross_block", "accumulated_depreciation", "depreciation_expense", "disposal_proceeds", "cwip", "expense_review")
RECON_STATUSES = ("clean", "differences")
RECON_LINE_STATUSES = ("matched", "difference", "flagged", "unmapped", "not_checked", "explained")
RULE_KINDS = ("schedule_ii_life", "tax_rate", "other")


def _in(column: str, values: tuple[str, ...]) -> str:
    quoted = ", ".join(f"'{v}'" for v in values)
    return f"{column} IN ({quoted})"


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)


Money = Numeric(18, 2)
PK = BigInteger().with_variant(BigInteger(), "postgresql")


class Entity(Base):
    """A company (or other reporting entity) whose assets we keep."""

    __tablename__ = "entity"
    __table_args__ = (
        CheckConstraint(_in("framework", FRAMEWORKS), name="framework"),
        CheckConstraint(_in("tax_regime", TAX_REGIMES), name="tax_regime"),
        CheckConstraint(_in("caro_status", CARO_STATUSES), name="caro_status"),
        CheckConstraint(_in("depreciation_convention", CONVENTIONS), name="depreciation_convention"),
        CheckConstraint("financial_year_start_month BETWEEN 1 AND 12", name="fy_month"),
        CheckConstraint("capitalisation_threshold IS NULL OR capitalisation_threshold >= 0", name="capitalisation_threshold"),
    )

    id: Mapped[int] = mapped_column(PK, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(40), unique=True)
    name: Mapped[str] = mapped_column(Text)
    framework: Mapped[str] = mapped_column(String(20))  # which accounting standards the client uses (Q7)
    tax_regime: Mapped[str] = mapped_column(String(20), server_default="normal")  # 40% cap applies to concessional (N20)
    caro_status: Mapped[str] = mapped_column(String(20), server_default="not_assessed")  # Q10
    caro_basis: Mapped[str | None] = mapped_column(Text)
    financial_year_start_month: Mapped[int] = mapped_column(SmallInteger, server_default="4")  # Q18
    depreciation_convention: Mapped[str] = mapped_column(String(20), server_default="exact_days")  # Q6
    capitalisation_threshold: Mapped[Decimal | None] = mapped_column(Numeric(18, 2))  # additions below this are flagged (Stage 6)
    spine_ref: Mapped[str | None] = mapped_column(String(200))  # how the Financial Spine names this entity (its client name)
    # true only for a company made by the demo seed script: it may then read the sample Trial Balance files
    uses_sample_trial_balance: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AppUser(Base):
    __tablename__ = "app_user"
    __table_args__ = (CheckConstraint(_in("role", ROLES), name="role"),)

    id: Mapped[int] = mapped_column(PK, primary_key=True, autoincrement=True)
    email: Mapped[str] = mapped_column(String(254), unique=True)
    name: Mapped[str] = mapped_column(Text)
    role: Mapped[str] = mapped_column(String(20))
    is_active: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class EntityMember(Base):
    """Which users may work on which entity (multi-entity from day one, Q17)."""

    __tablename__ = "entity_member"

    entity_id: Mapped[int] = mapped_column(ForeignKey("entity.id"), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("app_user.id"), primary_key=True)


class AssetClass(Base):
    __tablename__ = "asset_class"
    __table_args__ = (
        CheckConstraint(_in("asset_category", ASSET_CATEGORIES), name="asset_category"),
        CheckConstraint("NOT is_land OR (asset_category = 'ppe' AND is_immovable AND schedule_ii_class_code IS NULL "
                        "AND block_class_code IS NULL)", name="land_shape"),
        UniqueConstraint("entity_id", "code"),
        # lets `asset` prove that its category matches its class
        UniqueConstraint("id", "entity_id", "asset_category", name="uq_asset_class_id_entity_category"),
    )

    id: Mapped[int] = mapped_column(PK, primary_key=True, autoincrement=True)
    entity_id: Mapped[int] = mapped_column(ForeignKey("entity.id"))
    code: Mapped[str] = mapped_column(String(40))
    name: Mapped[str] = mapped_column(Text)
    asset_category: Mapped[str] = mapped_column(String(24))
    # Defaults copied onto each new asset of this class (they point INTO the rule library; they hold no values):
    schedule_ii_class_code: Mapped[str | None] = mapped_column(String(60))  # e.g. PM_GENERAL
    block_class_code: Mapped[str | None] = mapped_column(String(60))  # e.g. PM_GENERAL (the income-tax block)
    # land and buildings: every asset of such a class must answer the title-deed question (Stage 10)
    is_immovable: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    is_land: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))  # freehold land: never depreciated


class Asset(Base):
    """One row per asset - PPE, intangible or right-of-use. There is deliberately no tax value column here."""

    __mapper_args__ = {"eager_defaults": True}
    __tablename__ = "asset"
    __table_args__ = (
        ForeignKeyConstraint(
            ["asset_class_id", "entity_id", "asset_category"],
            ["asset_class.id", "asset_class.entity_id", "asset_class.asset_category"],
            name="fk_asset_class_matches_category",
        ),
        UniqueConstraint("entity_id", "code"),
        UniqueConstraint("id", "entity_id", name="uq_asset_id_entity"),
        CheckConstraint(_in("asset_category", ASSET_CATEGORIES), name="asset_category"),
        CheckConstraint(_in("shift_type", SHIFT_TYPES), name="shift_type"),
        CheckConstraint(_in("component_state", COMPONENT_STATES), name="component_state"),
        CheckConstraint("quantity > 0", name="quantity_positive"),
        CheckConstraint("cost >= 0", name="cost_not_negative"),
        CheckConstraint("business_use_pct BETWEEN 0 AND 100", name="business_use_pct"),
        CheckConstraint("NOT is_component OR parent_asset_id IS NOT NULL", name="component_has_parent"),
        CheckConstraint(
            "component_state <> 'assessed_not_significant' OR length(trim(coalesce(component_basis, ''))) > 0",
            name="not_significant_needs_basis",
        ),
        CheckConstraint("disposed_on IS NULL OR acquired_on IS NULL OR disposed_on >= acquired_on", name="dates_order"),
        CheckConstraint("put_to_use_on IS NULL OR acquired_on IS NULL OR put_to_use_on >= acquired_on", name="put_to_use_after_acquired"),
        Index("ix_asset_entity_class", "entity_id", "asset_class_id"),
    )

    id: Mapped[int] = mapped_column(PK, primary_key=True, autoincrement=True)
    entity_id: Mapped[int] = mapped_column(ForeignKey("entity.id"))
    code: Mapped[str] = mapped_column(String(60))
    description: Mapped[str] = mapped_column(Text)
    asset_class_id: Mapped[int] = mapped_column(BigInteger)
    asset_category: Mapped[str] = mapped_column(String(24))  # ppe | intangible | rou
    location: Mapped[str | None] = mapped_column(Text)
    quantity: Mapped[Decimal | None] = mapped_column(Numeric(18, 3))  # None = nobody has recorded it (CARO 3(i)(a))
    split_on: Mapped[dt.date | None] = mapped_column(Date)  # set on a part split out of an existing asset (Stage 16)
    parent_asset_id: Mapped[int | None] = mapped_column(ForeignKey("asset.id"))
    is_component: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    invoice_ref: Mapped[str | None] = mapped_column(Text)
    # DATES, never a yes/no for the 180-day test (business rule 3). They are kept in step with the effective events.
    acquired_on: Mapped[dt.date | None] = mapped_column(Date)
    available_for_use_on: Mapped[dt.date | None] = mapped_column(Date)  # books: depreciation starts here
    put_to_use_on: Mapped[dt.date | None] = mapped_column(Date)  # tax: the 180-day test reads this date
    disposed_on: Mapped[dt.date | None] = mapped_column(Date)
    cost: Mapped[Decimal] = mapped_column(Money, server_default="0")
    shift_type: Mapped[str] = mapped_column(String(10), server_default="single")  # Schedule II Part C Note 6
    is_additional_dep_eligible: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))  # s.33(8) conditions met?
    schedule_ii_class_code: Mapped[str | None] = mapped_column(String(60))  # which Schedule II line the life is compared to
    block_class_code: Mapped[str | None] = mapped_column(String(60))  # the asset's link to its income-tax block
    business_use_pct: Mapped[Decimal] = mapped_column(Numeric(5, 2), server_default="100")  # N19
    component_state: Mapped[str] = mapped_column(String(30), server_default="not_assessed")
    component_basis: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("app_user.id"))
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    version: Mapped[int] = mapped_column(Integer, server_default="1", server_onupdate=FetchedValue())


class AssetBasis(Base):
    """How one asset is written down on one books basis (Schedule II or Ind AS). Tax is NOT here - it is on the block."""

    __mapper_args__ = {"eager_defaults": True}
    __tablename__ = "asset_basis"
    __table_args__ = (
        ForeignKeyConstraint(["asset_id", "entity_id"], ["asset.id", "asset.entity_id"], name="fk_asset_basis_asset_entity"),
        CheckConstraint(_in("basis", BASES), name="basis"),
        CheckConstraint(_in("method", METHODS), name="method"),
        CheckConstraint("method <> 'not_depreciated' OR (useful_life_years IS NULL AND residual = 0)", name="not_depreciated_shape"),
        CheckConstraint(_in("life_source", LIFE_SOURCES), name="life_source"),
        CheckConstraint("useful_life_years IS NULL OR useful_life_years > 0", name="life_positive"),
        CheckConstraint("residual >= 0", name="residual_not_negative"),
        UniqueConstraint("asset_id", "basis"),
    )

    id: Mapped[int] = mapped_column(PK, primary_key=True, autoincrement=True)
    entity_id: Mapped[int] = mapped_column(ForeignKey("entity.id"))
    asset_id: Mapped[int] = mapped_column(BigInteger)
    basis: Mapped[str] = mapped_column(String(20))
    method: Mapped[str] = mapped_column(String(20))
    useful_life_years: Mapped[Decimal | None] = mapped_column(Numeric(6, 2))
    life_source: Mapped[str] = mapped_column(String(30), server_default="custom")
    life_justification: Mapped[str | None] = mapped_column(Text)  # empty on a non-standard life is a reported defect (Q8)
    residual: Mapped[Decimal] = mapped_column(Money, server_default="0")
    residual_justification: Mapped[str | None] = mapped_column(Text)
    start_on: Mapped[dt.date | None] = mapped_column(Date)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("app_user.id"))
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    version: Mapped[int] = mapped_column(Integer, server_default="1", server_onupdate=FetchedValue())


class AssetEvent(Base):
    """Everything that happens to an asset. Append-only: a correction is a new row that supersedes the row it replaces."""

    __tablename__ = "asset_event"
    __table_args__ = (
        ForeignKeyConstraint(["asset_id", "entity_id"], ["asset.id", "asset.entity_id"], name="fk_asset_event_asset_entity"),
        CheckConstraint(_in("event_type", EVENT_TYPES), name="event_type"),
        CheckConstraint("basis IS NULL OR " + _in("basis", BASES), name="basis"),
        CheckConstraint(
            "event_type <> 'opening_balance' OR (basis IS NOT NULL AND accumulated_depreciation IS NOT NULL)",
            name="opening_needs_basis_and_accumulated",
        ),
        CheckConstraint(
            "event_type = 'opening_balance' OR accumulated_depreciation IS NULL",
            name="accumulated_only_on_opening",
        ),
        CheckConstraint("accumulated_depreciation IS NULL OR accumulated_depreciation >= 0", name="accumulated_not_negative"),
        CheckConstraint(
            "supersedes_event_id IS NULL OR length(trim(coalesce(correction_reason, ''))) > 0",
            name="correction_needs_reason",
        ),
        # An event can be replaced by at most one correction (a chain of corrections is allowed: correct the correction).
        Index("ux_asset_event_supersedes", "supersedes_event_id", unique=True),
        Index("ix_asset_event_asset_date", "asset_id", "occurred_on"),
    )

    id: Mapped[int] = mapped_column(PK, primary_key=True, autoincrement=True)
    entity_id: Mapped[int] = mapped_column(ForeignKey("entity.id"))
    asset_id: Mapped[int] = mapped_column(BigInteger)
    event_type: Mapped[str] = mapped_column(String(20))
    basis: Mapped[str | None] = mapped_column(String(20))  # required for `opening_balance`, recorded once per basis
    occurred_on: Mapped[dt.date] = mapped_column(Date)  # for `commission` this IS the put-to-use date
    available_for_use_on: Mapped[dt.date | None] = mapped_column(Date)  # `commission` only; books date, defaults to occurred_on
    amount: Mapped[Decimal] = mapped_column(Money, server_default="0")  # the book amount (cost, improvement, revalued amount...)
    accumulated_depreciation: Mapped[Decimal | None] = mapped_column(Money)  # `opening_balance` events only
    tax_adjustment: Mapped[Decimal] = mapped_column(Money, server_default="0")  # N22: tax actual cost differs from book cost
    tax_adjustment_reason: Mapped[str | None] = mapped_column(Text)
    consideration: Mapped[Decimal | None] = mapped_column(Money)  # sale proceeds on dispose/transfer
    valuer: Mapped[str | None] = mapped_column(Text)
    valuer_registration: Mapped[str | None] = mapped_column(Text)
    is_registered_valuer: Mapped[bool | None] = mapped_column(Boolean)  # revaluations: CARO 3(i)(d)
    from_location: Mapped[str | None] = mapped_column(Text)  # transfer: where the register had it before
    to_location: Mapped[str | None] = mapped_column(Text)  # transfer: where it moved to
    indicator_id: Mapped[int | None] = mapped_column(ForeignKey("impairment_indicator.id"))  # impair: what prompted it
    evidence: Mapped[str | None] = mapped_column(Text)
    supersedes_event_id: Mapped[int | None] = mapped_column(ForeignKey("asset_event.id"))
    correction_reason: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("app_user.id"))
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    version: Mapped[int] = mapped_column(Integer, server_default="1", server_onupdate=FetchedValue())


class Block(Base):
    """One income-tax block of assets for one tax year (the spec's `block` table).

    The computed columns (additions split, deductions, depreciation, closing WDV) are filled by the section 33 engine;
    until a block is computed `depreciation` and `closing_wdv` are NULL, meaning 'not computed'. The tax written-down value lives HERE and nowhere else.
    """

    __mapper_args__ = {"eager_defaults": True}
    __tablename__ = "block"
    __table_args__ = (
        UniqueConstraint("entity_id", "block_class_code", "tax_year_start"),
        CheckConstraint("tax_year_start BETWEEN 1990 AND 2200", name="tax_year_range"),
        CheckConstraint("rate_pct BETWEEN 0 AND 100", name="rate_range"),
        CheckConstraint(
            "opening_wdv >= 0 AND additions_full >= 0 AND additions_half >= 0 AND deductions >= 0 AND additional_dep >= 0 "
            "AND additional_dep_deferred >= 0 AND additional_dep_brought_forward >= 0",
            name="amounts_not_negative",
        ),
        CheckConstraint("closing_wdv IS NULL OR closing_wdv >= 0", name="closing_not_negative"),
    )

    id: Mapped[int] = mapped_column(PK, primary_key=True, autoincrement=True)
    entity_id: Mapped[int] = mapped_column(ForeignKey("entity.id"))
    block_class_code: Mapped[str] = mapped_column(String(60))
    tax_year_start: Mapped[int] = mapped_column(SmallInteger)  # 2026 means tax year 2026-27 (1 Apr 2026 - 31 Mar 2027)
    rate_pct: Mapped[Decimal] = mapped_column(Numeric(7, 4))  # copied from the rule edition that applies to that year
    rule_version_id: Mapped[int] = mapped_column(ForeignKey("rule_version.id"))  # which edition of the rates was used
    opening_wdv: Mapped[Decimal] = mapped_column(Money, server_default="0")
    additions_full: Mapped[Decimal] = mapped_column(Money, server_default="0")  # put to use 180 days or more (Stage 5)
    additions_half: Mapped[Decimal] = mapped_column(Money, server_default="0")  # put to use under 180 days (Stage 5)
    deductions: Mapped[Decimal] = mapped_column(Money, server_default="0")  # consideration received on sales (Stage 5)
    additional_dep: Mapped[Decimal] = mapped_column(Money, server_default="0")  # additional depreciation claimed this year
    additional_dep_brought_forward: Mapped[Decimal] = mapped_column(Money, server_default="0")  # 2nd 10% from last year
    additional_dep_deferred: Mapped[Decimal] = mapped_column(Money, server_default="0")  # 2nd 10% carried to next year
    depreciation: Mapped[Decimal | None] = mapped_column(Money)  # NULL until computed
    closing_wdv: Mapped[Decimal | None] = mapped_column(Money)  # NULL until computed
    created_by: Mapped[int | None] = mapped_column(ForeignKey("app_user.id"))
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    version: Mapped[int] = mapped_column(Integer, server_default="1", server_onupdate=FetchedValue())


class Finding(Base):
    """A defect or warning the system raised, kept until the cause is fixed (then marked resolved - never deleted)."""

    __mapper_args__ = {"eager_defaults": True}
    __tablename__ = "finding"
    __table_args__ = (
        CheckConstraint(_in("severity", FINDING_SEVERITIES), name="severity"),
        CheckConstraint(_in("status", FINDING_STATUSES), name="status"),
        CheckConstraint("resolution_kind IS NULL OR " + _in("resolution_kind", RESOLUTION_KINDS), name="resolution_kind"),
        # The same problem is only ever open once; when it is fixed and later returns, a new row is raised.
        Index("ux_finding_open_fingerprint", "entity_id", "fingerprint", unique=True, postgresql_where=text("status = 'open'")),
        Index("ix_finding_entity_status", "entity_id", "status"),
    )

    id: Mapped[int] = mapped_column(PK, primary_key=True, autoincrement=True)
    entity_id: Mapped[int] = mapped_column(ForeignKey("entity.id"))
    finding_type: Mapped[str] = mapped_column(String(60))
    severity: Mapped[str] = mapped_column(String(10))
    status: Mapped[str] = mapped_column(String(10), server_default="open")
    subject_table: Mapped[str] = mapped_column(String(40))
    subject_id: Mapped[int] = mapped_column(BigInteger)
    message: Mapped[str] = mapped_column(Text)
    details: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    fingerprint: Mapped[str] = mapped_column(String(200))
    created_by: Mapped[int | None] = mapped_column(ForeignKey("app_user.id"))
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    resolved_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    resolution_kind: Mapped[str | None] = mapped_column(String(10))  # fixed (cause removed) | explained (a person wrote why)
    resolution_note: Mapped[str | None] = mapped_column(Text)
    resolved_by: Mapped[int | None] = mapped_column(ForeignKey("app_user.id"))
    version: Mapped[int] = mapped_column(Integer, server_default="1", server_onupdate=FetchedValue())


class RuleSet(Base):
    """A family of rules, e.g. 'income-tax block rates' or 'Schedule II lives'."""

    __tablename__ = "rule_set"
    __table_args__ = (CheckConstraint(_in("kind", RULE_KINDS), name="kind"),)

    id: Mapped[int] = mapped_column(PK, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(60), unique=True)
    kind: Mapped[str] = mapped_column(String(30))
    description: Mapped[str | None] = mapped_column(Text)


class RuleVersion(Base):
    """A dated edition of a rule set. Never edited in place; a new law means a new version."""

    __tablename__ = "rule_version"
    __table_args__ = (
        UniqueConstraint("rule_set_id", "version_label"),
        CheckConstraint("effective_to IS NULL OR effective_to > effective_from", name="dates_order"),
        # Two versions of the same rule set may never cover the same day, so a date always finds exactly one version.
        ExcludeConstraint(
            ("rule_set_id", "="),
            (text("daterange(effective_from, effective_to, '[]')"), "&&"),
            using="gist",
            name="ex_rule_version_no_overlap",
        ),
    )

    id: Mapped[int] = mapped_column(PK, primary_key=True, autoincrement=True)
    rule_set_id: Mapped[int] = mapped_column(ForeignKey("rule_set.id"))
    version_label: Mapped[str] = mapped_column(String(60))
    effective_from: Mapped[dt.date] = mapped_column(Date)
    effective_to: Mapped[dt.date | None] = mapped_column(Date)
    citation: Mapped[str] = mapped_column(Text)
    source_url: Mapped[str | None] = mapped_column(Text)
    verified_by: Mapped[str | None] = mapped_column(Text)  # the CA who checked the numbers against the gazette (action A3)
    verified_on: Mapped[dt.date | None] = mapped_column(Date)
    # A version is a draft until sealed. Only sealed versions are used by lookups, and a sealed version accepts no new rules.
    sealed_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))


class RateRule(Base):
    __tablename__ = "rate_rule"
    __table_args__ = (
        CheckConstraint("rate_pct IS NULL OR rate_pct BETWEEN 0 AND 100", name="rate_range"),
        CheckConstraint("life_years IS NULL OR life_years > 0", name="life_positive"),
        UniqueConstraint("rule_version_id", "class_code"),
    )

    id: Mapped[int] = mapped_column(PK, primary_key=True, autoincrement=True)
    rule_version_id: Mapped[int] = mapped_column(ForeignKey("rule_version.id"))
    class_code: Mapped[str] = mapped_column(String(60))
    description: Mapped[str | None] = mapped_column(Text)
    rate_pct: Mapped[Decimal | None] = mapped_column(Numeric(7, 4))
    life_years: Mapped[Decimal | None] = mapped_column(Numeric(6, 2))
    conditions: Mapped[dict[str, Any] | None] = mapped_column(JSONB)  # e.g. acquisition-date window (N21)
    citation: Mapped[str] = mapped_column(Text)
    appendix_ref: Mapped[str | None] = mapped_column(Text)


class AuditLog(Base):
    """Who changed what and when. Filled by database triggers; nobody can edit or delete a row (also a trigger)."""

    __tablename__ = "audit_log"
    __table_args__ = (Index("ix_audit_log_table_row", "table_name", "row_id"),)

    id: Mapped[int] = mapped_column(PK, primary_key=True, autoincrement=True)
    occurred_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    user_id: Mapped[int | None] = mapped_column(BigInteger)
    table_name: Mapped[str] = mapped_column(String(63))
    row_id: Mapped[str | None] = mapped_column(String(40))
    action: Mapped[str] = mapped_column(String(6))
    old_data: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    new_data: Mapped[dict[str, Any] | None] = mapped_column(JSONB)


class LedgerMapping(Base):
    """Links one Trial Balance account (by its code in the Financial Spine) to a role and, usually, an asset class."""

    __tablename__ = "ledger_mapping"
    __mapper_args__ = {"eager_defaults": True}
    __table_args__ = (
        UniqueConstraint("entity_id", "account_code"),
        CheckConstraint(_in("role", LEDGER_ROLES), name="role"),
        # gross block and accumulated depreciation are reconciled class by class, so they must name their class
        CheckConstraint("role NOT IN ('gross_block', 'accumulated_depreciation') OR asset_class_id IS NOT NULL", name="class_required"),
    )

    id: Mapped[int] = mapped_column(PK, primary_key=True, autoincrement=True)
    entity_id: Mapped[int] = mapped_column(ForeignKey("entity.id"))
    account_code: Mapped[str] = mapped_column(String(200))
    account_name: Mapped[str | None] = mapped_column(Text)
    role: Mapped[str] = mapped_column(String(30))
    asset_class_id: Mapped[int | None] = mapped_column(ForeignKey("asset_class.id"))  # NULL = the whole entity
    created_by: Mapped[int | None] = mapped_column(ForeignKey("app_user.id"))
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    version: Mapped[int] = mapped_column(Integer, server_default="1", server_onupdate=FetchedValue())


class ReconRun(Base):
    """One reconciliation of the register to a LOCKED Trial Balance. Append-only: a new run is a new row."""

    __tablename__ = "recon_run"
    __table_args__ = (
        CheckConstraint(_in("basis", BASES), name="basis"),
        CheckConstraint(_in("status", RECON_STATUSES), name="status"),
        Index("ix_recon_run_entity", "entity_id", "fy_start_year"),
    )

    id: Mapped[int] = mapped_column(PK, primary_key=True, autoincrement=True)
    entity_id: Mapped[int] = mapped_column(ForeignKey("entity.id"))
    fy_start_year: Mapped[int] = mapped_column(SmallInteger)
    basis: Mapped[str] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(String(15))  # clean = nothing open; differences = at least one open item at run time
    tb_source: Mapped[str] = mapped_column(String(40))  # financial_statements | fixture
    tb_snapshot_ref: Mapped[str] = mapped_column(Text)  # exactly which locked trial balance was used
    tb_content_hash: Mapped[str] = mapped_column(String(64))  # fingerprint of its numbers
    tb_entity_ref: Mapped[str] = mapped_column(Text)
    tb_period_start: Mapped[dt.date] = mapped_column(Date)
    tb_period_end: Mapped[dt.date] = mapped_column(Date)
    tb_locked_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    summary: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    differences_count: Mapped[int] = mapped_column(Integer, server_default="0")
    created_by: Mapped[int | None] = mapped_column(ForeignKey("app_user.id"))
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    version: Mapped[int] = mapped_column(Integer, server_default="1")


class ReconLine(Base):
    """One named comparison (or flag) inside a run, e.g. 'Plant and machinery - gross block: register vs ledger'."""

    __tablename__ = "recon_line"
    __table_args__ = (
        CheckConstraint(_in("status", RECON_LINE_STATUSES), name="status"),
        Index("ix_recon_line_run", "recon_run_id", "check_code"),
    )

    id: Mapped[int] = mapped_column(PK, primary_key=True, autoincrement=True)
    recon_run_id: Mapped[int] = mapped_column(ForeignKey("recon_run.id"))
    entity_id: Mapped[int] = mapped_column(ForeignKey("entity.id"))
    check_code: Mapped[str] = mapped_column(String(40))
    asset_class_id: Mapped[int | None] = mapped_column(ForeignKey("asset_class.id"))
    subject_label: Mapped[str] = mapped_column(Text)
    line_item: Mapped[str] = mapped_column(String(40))
    register_amount: Mapped[Decimal | None] = mapped_column(Money)
    ledger_amount: Mapped[Decimal | None] = mapped_column(Money)
    difference: Mapped[Decimal | None] = mapped_column(Money)  # register - ledger
    status: Mapped[str] = mapped_column(String(15))
    message: Mapped[str | None] = mapped_column(Text)
    finding_id: Mapped[int | None] = mapped_column(ForeignKey("finding.id"))
    created_by: Mapped[int | None] = mapped_column(ForeignKey("app_user.id"))
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    version: Mapped[int] = mapped_column(Integer, server_default="1")


class ComponentPolicy(Base):
    """The cost above which assets of a class must be assessed for components (Stage 8). Effective-dated and append-only.
    There is no default: no row means "threshold not configured"."""

    __tablename__ = "component_policy"
    __mapper_args__ = {"eager_defaults": True}
    __table_args__ = (
        CheckConstraint("cost_threshold >= 0", name="threshold_not_negative"),
        CheckConstraint("part_pct_guidance IS NULL OR (part_pct_guidance > 0 AND part_pct_guidance <= 100)", name="pct_range"),
        Index("ix_component_policy_class", "asset_class_id", "effective_from"),
    )

    id: Mapped[int] = mapped_column(PK, primary_key=True, autoincrement=True)
    entity_id: Mapped[int] = mapped_column(ForeignKey("entity.id"))
    asset_class_id: Mapped[int] = mapped_column(ForeignKey("asset_class.id"))
    effective_from: Mapped[dt.date] = mapped_column(Date)
    cost_threshold: Mapped[Decimal] = mapped_column(Money)  # an asset costing MORE than this must be assessed
    part_pct_guidance: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))  # guidance only: a person decides significance
    note: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("app_user.id"))
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    version: Mapped[int] = mapped_column(Integer, server_default="1", server_onupdate=FetchedValue())


class ComponentAssessment(Base):
    """One recorded decision about an asset's components. Append-only: the asset carries the latest state."""

    __tablename__ = "component_assessment"
    __mapper_args__ = {"eager_defaults": True}
    __table_args__ = (
        ForeignKeyConstraint(["asset_id", "entity_id"], ["asset.id", "asset.entity_id"], name="fk_component_assessment_asset_entity"),
        CheckConstraint(_in("state", COMPONENT_STATES), name="state"),
        CheckConstraint("state <> 'assessed_not_significant' OR length(trim(coalesce(basis_text, ''))) > 0",
                        name="not_significant_needs_basis"),
        Index("ix_component_assessment_asset", "asset_id"),
    )

    id: Mapped[int] = mapped_column(PK, primary_key=True, autoincrement=True)
    entity_id: Mapped[int] = mapped_column(ForeignKey("entity.id"))
    asset_id: Mapped[int] = mapped_column(BigInteger)
    state: Mapped[str] = mapped_column(String(30))
    basis_text: Mapped[str | None] = mapped_column(Text)
    assessed_on: Mapped[dt.date] = mapped_column(Date)
    whole_cost: Mapped[Decimal] = mapped_column(Money)  # the whole asset's cost when the decision was recorded
    cost_threshold: Mapped[Decimal | None] = mapped_column(Money)  # the threshold in force then (NULL = none configured)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("app_user.id"))
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    version: Mapped[int] = mapped_column(Integer, server_default="1", server_onupdate=FetchedValue())


DISCREPANCY_TYPES = ("missing", "location", "quantity", "condition", "other")
MATERIALITY = ("not_decided", "material", "not_material")
TREATMENT_STATUSES = ("in_progress", "dealt_with")


class VerificationProgramme(Base):
    """One physical verification cycle's plan (Stage 9). Never edited; removable only while nothing is recorded against it."""

    __tablename__ = "verification_programme"
    __mapper_args__ = {"eager_defaults": True}
    __table_args__ = (
        CheckConstraint("cycle_months BETWEEN 1 AND 120", name="cycle_months_range"),
        UniqueConstraint("entity_id", "name"),
        UniqueConstraint("id", "entity_id", name="uq_verification_programme_id_entity"),
    )

    id: Mapped[int] = mapped_column(PK, primary_key=True, autoincrement=True)
    entity_id: Mapped[int] = mapped_column(ForeignKey("entity.id"))
    name: Mapped[str] = mapped_column(String(120))
    cycle_start: Mapped[dt.date] = mapped_column(Date)
    cycle_months: Mapped[int] = mapped_column(SmallInteger)
    note: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("app_user.id"))
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    version: Mapped[int] = mapped_column(Integer, server_default="1", server_onupdate=FetchedValue())


class VerificationItem(Base):
    """An asset selected for a programme."""

    __tablename__ = "verification_item"
    __mapper_args__ = {"eager_defaults": True}
    __table_args__ = (
        UniqueConstraint("programme_id", "asset_id"),
        ForeignKeyConstraint(["programme_id", "entity_id"], ["verification_programme.id", "verification_programme.entity_id"],
                             name="fk_verification_item_programme_entity"),
        ForeignKeyConstraint(["asset_id", "entity_id"], ["asset.id", "asset.entity_id"], name="fk_verification_item_asset_entity"),
        Index("ix_verification_item_asset", "asset_id"),
    )

    id: Mapped[int] = mapped_column(PK, primary_key=True, autoincrement=True)
    entity_id: Mapped[int] = mapped_column(ForeignKey("entity.id"))
    programme_id: Mapped[int] = mapped_column(BigInteger)
    asset_id: Mapped[int] = mapped_column(BigInteger)
    planned_by: Mapped[dt.date | None] = mapped_column(Date)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("app_user.id"))
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    version: Mapped[int] = mapped_column(Integer, server_default="1", server_onupdate=FetchedValue())


class Verification(Base):
    """What a person found when they checked an asset. Append-only: a correction is a new row."""

    __tablename__ = "verification"
    __mapper_args__ = {"eager_defaults": True}
    __table_args__ = (
        CheckConstraint("length(trim(verified_by)) > 0", name="verifier_named"),
        CheckConstraint("source = 'manual' OR (source = 'scan' AND length(trim(coalesce(scan_reference, ''))) > 0)",
                        name="source"),
        CheckConstraint("discrepancy_type IS NULL OR " + _in("discrepancy_type", DISCREPANCY_TYPES), name="discrepancy_type"),
        CheckConstraint("found OR discrepancy_type IS NOT DISTINCT FROM 'missing'", name="not_found_is_missing"),
        CheckConstraint("discrepancy_type IS NULL OR length(trim(coalesce(discrepancy_note, ''))) > 0",
                        name="discrepancy_needs_note"),
        Index("ix_verification_item", "item_id"),
    )

    id: Mapped[int] = mapped_column(PK, primary_key=True, autoincrement=True)
    entity_id: Mapped[int] = mapped_column(ForeignKey("entity.id"))
    item_id: Mapped[int] = mapped_column(ForeignKey("verification_item.id"))
    verified_by: Mapped[str] = mapped_column(String(200))  # the person who physically checked (not necessarily an app user)
    verified_on: Mapped[dt.date] = mapped_column(Date)
    found: Mapped[bool] = mapped_column(Boolean)
    observed_location: Mapped[str | None] = mapped_column(Text)
    observed_quantity: Mapped[Decimal | None] = mapped_column(Numeric(18, 3))
    discrepancy_type: Mapped[str | None] = mapped_column(String(20))
    discrepancy_note: Mapped[str | None] = mapped_column(Text)
    evidence: Mapped[str | None] = mapped_column(Text)
    register_location: Mapped[str | None] = mapped_column(Text)  # what the register said at the time
    register_quantity: Mapped[Decimal | None] = mapped_column(Numeric(18, 3))
    source: Mapped[str] = mapped_column(String(10), server_default="manual")  # manual | scan
    scan_reference: Mapped[str | None] = mapped_column(Text)  # which scan, file or device batch it came from
    correction_reason: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("app_user.id"))
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    version: Mapped[int] = mapped_column(Integer, server_default="1", server_onupdate=FetchedValue())


class VerificationTreatment(Base):
    """What was done about a discrepancy, and whether a person judged it material. Append-only."""

    __tablename__ = "verification_treatment"
    __mapper_args__ = {"eager_defaults": True}
    __table_args__ = (
        CheckConstraint(_in("materiality", MATERIALITY), name="materiality"),
        CheckConstraint(_in("status", TREATMENT_STATUSES), name="status"),
        CheckConstraint("status <> 'dealt_with' OR materiality <> 'not_decided'", name="dealt_with_needs_materiality"),
        CheckConstraint("length(trim(action_note)) > 0", name="note_not_blank"),
        Index("ix_verification_treatment_record", "verification_id"),
    )

    id: Mapped[int] = mapped_column(PK, primary_key=True, autoincrement=True)
    entity_id: Mapped[int] = mapped_column(ForeignKey("entity.id"))
    verification_id: Mapped[int] = mapped_column(ForeignKey("verification.id"))
    materiality: Mapped[str] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(String(20))
    action_note: Mapped[str] = mapped_column(Text)
    books_adjusted: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    treated_on: Mapped[dt.date] = mapped_column(Date)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("app_user.id"))
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    version: Mapped[int] = mapped_column(Integer, server_default="1", server_onupdate=FetchedValue())


RELATED_PARTIES = ("none", "promoter", "director", "relative", "employee")


class ImmovableProperty(Base):
    """The title-deed answer for one immovable property (the spec's `immovable` table). Append-only: the latest row counts.
    It is entered once and feeds both CARO 3(i)(c) and the Schedule III disclosure (business rule 7)."""

    __tablename__ = "immovable"
    __mapper_args__ = {"eager_defaults": True}
    __table_args__ = (
        ForeignKeyConstraint(["asset_id", "entity_id"], ["asset.id", "asset.entity_id"], name="fk_immovable_asset_entity"),
        CheckConstraint(
            "(is_lessee_property AND length(trim(coalesce(lease_reference, ''))) > 0 AND held_in_company_name IS NULL) "
            "OR (NOT is_lessee_property AND held_in_company_name IS NOT NULL AND length(trim(coalesce(title_holder, ''))) > 0)",
            name="question_answered"),
        CheckConstraint(
            "held_in_company_name IS DISTINCT FROM false OR (held_since IS NOT NULL AND related_party IS NOT NULL "
            "AND length(trim(coalesce(reason, ''))) > 0 AND length(trim(coalesce(bs_line_item, ''))) > 0)",
            name="failure_is_complete"),
        CheckConstraint("related_party IS NULL OR " + _in("related_party", RELATED_PARTIES), name="related_party"),
        CheckConstraint("NOT in_dispute OR length(trim(coalesce(dispute_note, ''))) > 0", name="dispute_explained"),
        Index("ix_immovable_asset", "asset_id"),
    )

    id: Mapped[int] = mapped_column(PK, primary_key=True, autoincrement=True)
    entity_id: Mapped[int] = mapped_column(ForeignKey("entity.id"))
    asset_id: Mapped[int] = mapped_column(BigInteger)
    property_description: Mapped[str] = mapped_column(Text)
    is_lessee_property: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    lease_reference: Mapped[str | None] = mapped_column(Text)
    held_in_company_name: Mapped[bool | None] = mapped_column(Boolean)
    title_holder: Mapped[str | None] = mapped_column(Text)
    related_party: Mapped[str | None] = mapped_column(String(20))
    held_since: Mapped[dt.date | None] = mapped_column(Date)
    reason: Mapped[str | None] = mapped_column(Text)
    in_dispute: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    dispute_note: Mapped[str | None] = mapped_column(Text)
    bs_line_item: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("app_user.id"))
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    version: Mapped[int] = mapped_column(Integer, server_default="1", server_onupdate=FetchedValue())


CWIP_KINDS = ("ppe", "intangible")
CWIP_EVENT_TYPES = ("spend", "suspend", "resume", "estimate", "capitalise", "write_off")


class CwipProject(Base):
    """One capital work in progress project and its ORIGINAL plan (the spec's `cwip` table). Never edited: Schedule III
    compares with the original plan. Cost to date, status and capitalisation date are worked out from `cwip_event`."""

    __tablename__ = "cwip"
    __mapper_args__ = {"eager_defaults": True}
    __table_args__ = (
        CheckConstraint(_in("kind", CWIP_KINDS), name="kind"),
        CheckConstraint("original_plan_cost > 0", name="plan_cost_positive"),
        CheckConstraint("planned_completion >= started_on", name="plan_dates"),
        UniqueConstraint("entity_id", "code"),
        UniqueConstraint("id", "entity_id", name="uq_cwip_id_entity"),
    )

    id: Mapped[int] = mapped_column(PK, primary_key=True, autoincrement=True)
    entity_id: Mapped[int] = mapped_column(ForeignKey("entity.id"))
    kind: Mapped[str] = mapped_column(String(12))  # ppe = CWIP; intangible = intangible assets under development
    code: Mapped[str] = mapped_column(String(60))
    name: Mapped[str] = mapped_column(Text)
    started_on: Mapped[dt.date] = mapped_column(Date)
    original_plan_cost: Mapped[Decimal] = mapped_column(Money)
    planned_completion: Mapped[dt.date] = mapped_column(Date)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("app_user.id"))
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    version: Mapped[int] = mapped_column(Integer, server_default="1", server_onupdate=FetchedValue())


class CwipEvent(Base):
    """What happened to a project. Append-only: a mistake is replaced, or voided, by a new row with a reason."""

    __tablename__ = "cwip_event"
    __mapper_args__ = {"eager_defaults": True}
    __table_args__ = (
        ForeignKeyConstraint(["cwip_id", "entity_id"], ["cwip.id", "cwip.entity_id"], name="fk_cwip_event_cwip_entity"),
        ForeignKeyConstraint(["asset_id", "entity_id"], ["asset.id", "asset.entity_id"], name="fk_cwip_event_asset_entity"),
        CheckConstraint(_in("event_type", CWIP_EVENT_TYPES), name="event_type"),
        CheckConstraint("event_type <> 'spend' OR (amount IS NOT NULL AND amount > 0)", name="spend_amount"),
        CheckConstraint("event_type <> 'estimate' OR expected_completion IS NOT NULL", name="estimate_date"),
        CheckConstraint("asset_id IS NULL OR event_type = 'capitalise'", name="asset_on_capitalise"),
        CheckConstraint("NOT is_void OR supersedes_event_id IS NOT NULL", name="void_replaces"),
        CheckConstraint("supersedes_event_id IS NULL OR length(trim(coalesce(correction_reason, ''))) > 0",
                        name="correction_needs_reason"),
        Index("ix_cwip_event_project", "cwip_id", "occurred_on"),
        Index("ux_cwip_event_supersedes", "supersedes_event_id", unique=True),
    )

    id: Mapped[int] = mapped_column(PK, primary_key=True, autoincrement=True)
    entity_id: Mapped[int] = mapped_column(ForeignKey("entity.id"))
    cwip_id: Mapped[int] = mapped_column(BigInteger)
    event_type: Mapped[str] = mapped_column(String(12))
    occurred_on: Mapped[dt.date] = mapped_column(Date)
    amount: Mapped[Decimal | None] = mapped_column(Money)
    expected_completion: Mapped[dt.date | None] = mapped_column(Date)
    expected_cost: Mapped[Decimal | None] = mapped_column(Money)
    asset_id: Mapped[int | None] = mapped_column(BigInteger)
    note: Mapped[str | None] = mapped_column(Text)
    supersedes_event_id: Mapped[int | None] = mapped_column(ForeignKey("cwip_event.id"))
    is_void: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    correction_reason: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("app_user.id"))
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    version: Mapped[int] = mapped_column(Integer, server_default="1", server_onupdate=FetchedValue())


class AssetBasisRevision(Base):
    """One change to how an asset in use is depreciated, with the values before and after. Append-only."""

    __tablename__ = "asset_basis_revision"
    __mapper_args__ = {"eager_defaults": True}
    __table_args__ = (
        ForeignKeyConstraint(["asset_id", "entity_id"], ["asset.id", "asset.entity_id"], name="fk_asset_basis_revision_asset_entity"),
        CheckConstraint("kind IN ('estimate', 'correction', 'split')", name="kind"),
        CheckConstraint("(kind IN ('estimate', 'split')) = (effective_from IS NOT NULL)", name="date_for_estimate"),
        CheckConstraint("length(trim(reason)) > 0", name="reason"),
        Index("ix_asset_basis_revision_basis", "asset_basis_id"),
    )

    id: Mapped[int] = mapped_column(PK, primary_key=True, autoincrement=True)
    entity_id: Mapped[int] = mapped_column(ForeignKey("entity.id"))
    asset_id: Mapped[int] = mapped_column(BigInteger)
    asset_basis_id: Mapped[int] = mapped_column(ForeignKey("asset_basis.id"))
    kind: Mapped[str] = mapped_column(String(12))  # estimate (prospective) | correction (a mistake)
    effective_from: Mapped[dt.date | None] = mapped_column(Date)
    previous_method: Mapped[str] = mapped_column(String(20))
    previous_useful_life_years: Mapped[Decimal | None] = mapped_column(Numeric(6, 2))
    previous_residual: Mapped[Decimal] = mapped_column(Money)
    previous_start_on: Mapped[dt.date | None] = mapped_column(Date)
    method: Mapped[str] = mapped_column(String(20))
    useful_life_years: Mapped[Decimal | None] = mapped_column(Numeric(6, 2))
    residual: Mapped[Decimal] = mapped_column(Money)
    start_on: Mapped[dt.date | None] = mapped_column(Date)
    reason: Mapped[str] = mapped_column(Text)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("app_user.id"))
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    version: Mapped[int] = mapped_column(Integer, server_default="1", server_onupdate=FetchedValue())


class BasisReview(Base):
    """The yearly review of useful life, residual value and method for one asset and year. Append-only."""

    __tablename__ = "basis_review"
    __mapper_args__ = {"eager_defaults": True}
    __table_args__ = (
        ForeignKeyConstraint(["asset_id", "entity_id"], ["asset.id", "asset.entity_id"], name="fk_basis_review_asset_entity"),
        CheckConstraint("length(trim(reviewed_by)) > 0 AND length(trim(note)) > 0", name="who_and_what"),
        Index("ix_basis_review_year", "entity_id", "fy_start_year"),
    )

    id: Mapped[int] = mapped_column(PK, primary_key=True, autoincrement=True)
    entity_id: Mapped[int] = mapped_column(ForeignKey("entity.id"))
    asset_id: Mapped[int] = mapped_column(BigInteger)
    fy_start_year: Mapped[int] = mapped_column(SmallInteger)
    reviewed_on: Mapped[dt.date] = mapped_column(Date)
    reviewed_by: Mapped[str] = mapped_column(String(200))
    note: Mapped[str] = mapped_column(Text)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("app_user.id"))
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    version: Mapped[int] = mapped_column(Integer, server_default="1", server_onupdate=FetchedValue())


class CaroBenami(Base):
    """The company's representation on benami proceedings for one year (CARO 3(i)(e), the one limb nobody can compute).
    Append-only: the latest row for the year counts."""

    __tablename__ = "caro_benami"
    __mapper_args__ = {"eager_defaults": True}
    __table_args__ = (
        CheckConstraint(
            "(has_proceedings AND length(trim(coalesce(proceedings_details, ''))) > 0 "
            "AND disclosed_in_financial_statements IS NOT NULL) "
            "OR (NOT has_proceedings AND proceedings_details IS NULL AND disclosed_in_financial_statements IS NULL)",
            name="answer_is_complete"),
        CheckConstraint("length(trim(representation_reference)) > 0 AND length(trim(represented_by)) > 0",
                        name="representation_attached"),
        Index("ix_caro_benami_year", "entity_id", "fy_start_year"),
    )

    id: Mapped[int] = mapped_column(PK, primary_key=True, autoincrement=True)
    entity_id: Mapped[int] = mapped_column(ForeignKey("entity.id"))
    fy_start_year: Mapped[int] = mapped_column(SmallInteger)
    has_proceedings: Mapped[bool] = mapped_column(Boolean)  # any initiated or pending against the company
    proceedings_details: Mapped[str | None] = mapped_column(Text)
    disclosed_in_financial_statements: Mapped[bool | None] = mapped_column(Boolean)
    representation_reference: Mapped[str] = mapped_column(Text)  # which letter / document (the file: CaroDocument)
    document: Mapped["CaroDocument | None"] = relationship(viewonly=True, uselist=False, lazy="selectin")
    represented_by: Mapped[str] = mapped_column(String(200))
    represented_on: Mapped[dt.date] = mapped_column(Date)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("app_user.id"))
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    version: Mapped[int] = mapped_column(Integer, server_default="1", server_onupdate=FetchedValue())


class DeferredTaxRate(Base):
    """The deferred tax rate a person records for one financial year (Stage 14). Append-only: the latest row counts."""

    __tablename__ = "deferred_tax_rate"
    __mapper_args__ = {"eager_defaults": True}
    __table_args__ = (
        CheckConstraint("rate_pct > 0 AND rate_pct < 100", name="rate_range"),
        CheckConstraint("length(trim(reason)) > 0", name="reason_given"),
        Index("ix_deferred_tax_rate_year", "entity_id", "fy_start_year"),
    )

    id: Mapped[int] = mapped_column(PK, primary_key=True, autoincrement=True)
    entity_id: Mapped[int] = mapped_column(ForeignKey("entity.id"))
    fy_start_year: Mapped[int] = mapped_column(SmallInteger)
    rate_pct: Mapped[Decimal] = mapped_column(Numeric(7, 4))
    reason: Mapped[str] = mapped_column(Text)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("app_user.id"))
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    version: Mapped[int] = mapped_column(Integer, server_default="1", server_onupdate=FetchedValue())


INDICATOR_CATEGORIES = ("market_value_decline", "adverse_environment", "interest_rates", "other_external",
                        "damage_or_obsolescence", "change_in_use", "poor_performance", "other_internal")


class ImpairmentIndicator(Base):
    """Something a person noticed that may mean an asset is impaired (Stage 16). Recording one computes nothing."""

    __tablename__ = "impairment_indicator"
    __mapper_args__ = {"eager_defaults": True}
    __table_args__ = (
        CheckConstraint(_in("category", INDICATOR_CATEGORIES), name="category"),
        CheckConstraint("length(trim(description)) > 0", name="described"),
        Index("ix_impairment_indicator_asset", "asset_id"),
    )

    id: Mapped[int] = mapped_column(PK, primary_key=True, autoincrement=True)
    entity_id: Mapped[int] = mapped_column(ForeignKey("entity.id"))
    asset_id: Mapped[int] = mapped_column(ForeignKey("asset.id"))
    identified_on: Mapped[dt.date] = mapped_column(Date)
    category: Mapped[str] = mapped_column(String(30))
    description: Mapped[str] = mapped_column(Text)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("app_user.id"))
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    version: Mapped[int] = mapped_column(Integer, server_default="1", server_onupdate=FetchedValue())


class AssetSplit(Base):
    """A part taken out of an existing asset, one row per books basis (Stage 16). The amounts are what moved on `split_on`:
    the part's share of the gross amount and of the accumulated depreciation as they stood at the start of that day."""

    __tablename__ = "asset_split"
    __mapper_args__ = {"eager_defaults": True}
    __table_args__ = (
        CheckConstraint(_in("basis", BASES), name="basis"),
        CheckConstraint("register_cost > 0 AND cost >= 0 AND accumulated >= 0 AND accumulated <= cost", name="amounts"),
        UniqueConstraint("child_asset_id", "basis"),
        Index("ix_asset_split_parent", "parent_asset_id"),
    )

    id: Mapped[int] = mapped_column(PK, primary_key=True, autoincrement=True)
    entity_id: Mapped[int] = mapped_column(ForeignKey("entity.id"))
    parent_asset_id: Mapped[int] = mapped_column(ForeignKey("asset.id"))
    child_asset_id: Mapped[int] = mapped_column(ForeignKey("asset.id"))
    basis: Mapped[str] = mapped_column(String(20))
    split_on: Mapped[dt.date] = mapped_column(Date)
    register_cost: Mapped[Decimal] = mapped_column(Money)  # the part's share of the register cost (same on each basis)
    cost: Mapped[Decimal] = mapped_column(Money)
    accumulated: Mapped[Decimal] = mapped_column(Money)
    reason: Mapped[str] = mapped_column(Text)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("app_user.id"))
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    version: Mapped[int] = mapped_column(Integer, server_default="1", server_onupdate=FetchedValue())


class CaroDocument(Base):
    """The file attached to a benami representation (CARO 3(i)(e): "recorded, with the representation attached")."""

    __tablename__ = "caro_document"
    __mapper_args__ = {"eager_defaults": True}
    __table_args__ = (
        CheckConstraint("size_bytes > 0 AND size_bytes = octet_length(content)", name="size"),
        UniqueConstraint("benami_id"),
    )

    id: Mapped[int] = mapped_column(PK, primary_key=True, autoincrement=True)
    entity_id: Mapped[int] = mapped_column(ForeignKey("entity.id"))
    benami_id: Mapped[int] = mapped_column(ForeignKey("caro_benami.id"))
    file_name: Mapped[str] = mapped_column(String(200))
    content_type: Mapped[str] = mapped_column(String(100))
    size_bytes: Mapped[int] = mapped_column(Integer)
    sha256: Mapped[str] = mapped_column(String(64))
    content: Mapped[bytes] = mapped_column(LargeBinary, deferred=True)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("app_user.id"))
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    version: Mapped[int] = mapped_column(Integer, server_default="1", server_onupdate=FetchedValue())


COMPARATIVE_AMOUNTS = ("gross_opening", "additions", "gross_revaluation", "gross_disposals", "gross_closing",
                       "accumulated_opening", "charge", "impairment", "accumulated_disposals", "accumulated_revaluation",
                       "accumulated_closing")


class ComparativeFigure(Base):
    """Last year's movement for one class, typed in from the signed accounts when the app cannot work it out (Stage 16)."""

    __tablename__ = "comparative_figure"
    __mapper_args__ = {"eager_defaults": True}
    __table_args__ = (
        CheckConstraint(_in("basis", BASES), name="basis"),
        CheckConstraint("gross_closing = gross_opening + additions + gross_revaluation - gross_disposals", name="gross_adds_up"),
        CheckConstraint("accumulated_closing = accumulated_opening + charge + impairment - accumulated_disposals "
                        "- accumulated_revaluation", name="accumulated_adds_up"),
        CheckConstraint("length(trim(source_reference)) > 0", name="source_given"),
        Index("ix_comparative_figure_year", "entity_id", "fy_start_year"),
    )

    id: Mapped[int] = mapped_column(PK, primary_key=True, autoincrement=True)
    entity_id: Mapped[int] = mapped_column(ForeignKey("entity.id"))
    fy_start_year: Mapped[int] = mapped_column(SmallInteger)  # the year the figures are FOR (the comparative year)
    basis: Mapped[str] = mapped_column(String(20))
    asset_class_id: Mapped[int] = mapped_column(ForeignKey("asset_class.id"))
    gross_opening: Mapped[Decimal] = mapped_column(Money)
    additions: Mapped[Decimal] = mapped_column(Money)
    gross_revaluation: Mapped[Decimal] = mapped_column(Money)
    gross_disposals: Mapped[Decimal] = mapped_column(Money)
    gross_closing: Mapped[Decimal] = mapped_column(Money)
    accumulated_opening: Mapped[Decimal] = mapped_column(Money)
    charge: Mapped[Decimal] = mapped_column(Money)
    impairment: Mapped[Decimal] = mapped_column(Money)
    accumulated_disposals: Mapped[Decimal] = mapped_column(Money)
    accumulated_revaluation: Mapped[Decimal] = mapped_column(Money)
    accumulated_closing: Mapped[Decimal] = mapped_column(Money)
    source_reference: Mapped[str] = mapped_column(Text)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("app_user.id"))
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    version: Mapped[int] = mapped_column(Integer, server_default="1", server_onupdate=FetchedValue())
