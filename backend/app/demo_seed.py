"""OPTIONAL, for local testing only. Demo data in one call: a realistic company with PPE, intangible and right-of-use assets in several locations, tax blocks for
two tax years, ledger mappings and a reconciliation to a locked Trial Balance (the fixture `demo_fa_fy2026_27_locked.json`).

The register is built so that most of it ties to the Trial Balance and a few things DO NOT, on purpose, so every screen has
something to show: a missing gross block amount (an asset still in CWIP), a depreciation difference, a small addition below the
capitalisation threshold, a scrapped asset with zero consideration, a fully depreciated asset still in use, and a useful life that
departs from Schedule II without a justification.

Safe to run twice: if the demo entity already holds assets it does nothing. (Events and audit rows are permanent, so the data
cannot be wiped; use `--code OTHER` to create a second demo company that reuses the same Trial Balance file.)
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from decimal import Decimal as D

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.adapters.trial_balance import TrialBalanceProvider
from app.db import set_audit_user
from app.errors import ServiceError
from app.models import Asset, AssetClass, Entity
from app.rules.seed import seed_rules
from app.services import tax_block as tax_service
from app.services.assets import AssetData, BasisData, OpeningBalanceData, create_asset_class, register_asset
from app.services.blocks import create_block
from app.services.events import EventData, post_event
from app.services.reconciliation import run_reconciliation, upsert_mapping
from app.setup_data import ensure_default_user

DEMO_CODE = "DEMO-FA"
DEMO_NAME = "Demo Manufacturing Pvt Ltd"
SPINE_REF = "DEMO-FA"  # the name the Trial Balance fixture uses for this company
FY = 2026  # financial year 2026-27
OPENING = dt.date(2026, 4, 1)

# Trial Balance accounts of the fixture and the role each plays (account code, name, role, asset class code or None)
MAPPINGS = [
    ("1001", "Plant and Machinery - Cost", "gross_block", "PM"), ("1002", "Plant and Machinery - Accumulated Depreciation", "accumulated_depreciation", "PM"),
    ("1101", "Furniture - Cost", "gross_block", "FUR"), ("1102", "Furniture - Accumulated Depreciation", "accumulated_depreciation", "FUR"),
    ("1201", "Software - Cost", "gross_block", "SW"), ("1202", "Software - Accumulated Amortisation", "accumulated_depreciation", "SW"),
    ("1301", "Right-of-use Assets - Cost", "gross_block", "ROU"), ("1302", "Right-of-use Assets - Accumulated Depreciation", "accumulated_depreciation", "ROU"),
    ("1401", "Pollution Control Plant - Cost", "gross_block", "POL"), ("1402", "Pollution Control Plant - Accumulated Depreciation", "accumulated_depreciation", "POL"),
    ("5001", "Depreciation and Amortisation Expense", "depreciation_expense", None),
    ("4001", "Proceeds on Disposal of Fixed Assets", "disposal_proceeds", None),
    ("1010", "Capital Work in Progress", "cwip", None),
]


@dataclass
class SeedReport:
    entity_id: int
    created: bool
    message: str
    counts: dict[str, int] = field(default_factory=dict)


def _sch(life: str, residual: str = "0", method: str = "straight_line", **kw) -> BasisData:
    return BasisData(basis="schedule_ii", method=method, useful_life_years=D(life), residual=D(residual), **kw)


def _ind(life: str, residual: str = "0", method: str = "straight_line", **kw) -> BasisData:
    return BasisData(basis="ind_as", method=method, useful_life_years=D(life), residual=D(residual), **kw)


def _open(basis: str, cost: str, accumulated: str) -> OpeningBalanceData:
    return OpeningBalanceData(basis=basis, occurred_on=OPENING, amount=D(cost), accumulated_depreciation=D(accumulated))


def build_register(db: Session, user_id: int, entity: Entity) -> dict[str, int]:
    """The asset classes and assets (and the two disposals). Returns {class code: class id}."""
    eid = entity.id
    cls: dict[str, int] = {}
    for code, name, category, sch, blk in [
        ("PM", "Plant and machinery", "ppe", "PM_GENERAL", "PM_GENERAL"),
        ("FUR", "Furniture and fittings", "ppe", "FURNITURE", "FURNITURE"),
        ("POL", "Pollution control plant", "ppe", "PM_GENERAL", "PM_POLLUTION_RENEWABLE"),
        ("SW", "Software and licences", "intangible", None, "INTANGIBLES"),
        ("ROU", "Right-of-use assets (leases)", "rou", None, None),
    ]:
        cls[code] = create_asset_class(db, user_id, entity_id=eid, code=code, name=name, asset_category=category,
                                       schedule_ii_class_code=sch, block_class_code=blk).id

    def asset(code, desc, cls_code, cost, location, *, acquired=None, put=None, bases, openings=(), **kw) -> Asset:
        return register_asset(db, user_id, AssetData(
            entity_id=eid, code=code, description=desc, asset_class_id=cls[cls_code], cost=D(cost), location=location, quantity=D(1),
            acquired_on=acquired, put_to_use_on=put, bases=list(bases), opening_balances=list(openings), **kw))

    d = dt.date
    # ---- plant and machinery (the Trial Balance for this class is deliberately a little off) ----------------------------
    asset("PM-001", "CNC lathe", "PM", "1000000", "Plant 1", acquired=d(2026, 4, 20), put=d(2026, 5, 10),
          bases=[_sch("15", "50000"), _ind("10", "50000", "written_down", life_justification="Management estimate of economic life under Ind AS 16")])
    asset("PM-002", "Small pump", "PM", "8000", "Plant 1", acquired=d(2026, 6, 1), put=d(2026, 6, 5), bases=[_sch("15"), _ind("15")])
    asset("PM-003", "Second lathe", "PM", "300000", "Plant 2", acquired=d(2026, 9, 1), put=d(2026, 11, 15), bases=[_sch("15"), _ind("15")])
    asset("OLD-001", "Boiler (cut-over)", "PM", "500000", "Plant 1", acquired=d(2019, 6, 1), put=d(2019, 7, 15),
          openings=[_open("schedule_ii", "500000", "240000"), _open("ind_as", "500000", "255000")], bases=[_sch("15"), _ind("15")])
    asset("OLD-FULL", "Old compressor (fully depreciated)", "PM", "90000", "Plant 2", acquired=d(2010, 4, 1), put=d(2010, 4, 1),
          openings=[_open("schedule_ii", "90000", "90000"), _open("ind_as", "90000", "90000")], bases=[_sch("15"), _ind("15")])
    sold = asset("OLD-SOLD", "Old press (sold in August)", "PM", "400000", "Plant 1", acquired=d(2018, 4, 1), put=d(2018, 4, 1),
                 openings=[_open("schedule_ii", "400000", "180000"), _open("ind_as", "400000", "180000")],
                 bases=[_sch("15", "220000", life_justification="Technical estimate", residual_justification="Valuer scrap quote dated 2026-03-15"),
                        _ind("15", "220000", life_justification="Technical estimate", residual_justification="Valuer scrap quote dated 2026-03-15")])
    scrap = asset("OLD-SCRAP", "Scrapped lathe", "PM", "60000", "Plant 2", acquired=d(2012, 4, 1), put=d(2012, 4, 1),
                  openings=[_open("schedule_ii", "60000", "60000"), _open("ind_as", "60000", "60000")], bases=[_sch("15"), _ind("15")])
    post_event(db, user_id, sold, EventData(event_type="dispose", occurred_on=d(2026, 8, 15), consideration=D("300000")))
    post_event(db, user_id, scrap, EventData(event_type="dispose", occurred_on=d(2026, 9, 1), consideration=D("0")))
    # ---- other classes (these tie to the Trial Balance) --------------------------------------------------------------
    asset("FUR-001", "Office furniture", "FUR", "200000", "Head office", acquired=d(2026, 4, 1), put=d(2026, 4, 1), bases=[_sch("10"), _ind("10")])
    asset("FUR-002", "Desks (life shorter than Schedule II, no justification yet)", "FUR", "50000", "Head office",
          acquired=d(2026, 6, 1), put=d(2026, 6, 1),
          bases=[_sch("8"), _ind("8", life_justification="Heavy daily use; shorter replacement cycle")])
    asset("FUR-OLD", "Old workstations (cut-over)", "FUR", "150000", "Head office", acquired=d(2021, 4, 1), put=d(2021, 4, 1),
          openings=[_open("schedule_ii", "150000", "60000"), _open("ind_as", "150000", "60000")], bases=[_sch("10"), _ind("10")])
    asset("SW-001", "ERP licence", "SW", "300000", "Head office", acquired=d(2026, 7, 1), put=d(2026, 7, 1), bases=[_sch("3"), _ind("3")])
    asset("ROU-001", "Head office lease", "ROU", "1200000", "Head office", acquired=d(2026, 4, 1), put=d(2026, 4, 1), bases=[_sch("5"), _ind("5")])
    asset("ETP-1", "Effluent treatment plant", "POL", "1000000", "Plant 2", acquired=d(2026, 12, 1), put=d(2026, 12, 10),
          is_additional_dep_eligible=True, bases=[_sch("15"), _ind("15")])
    return cls


def enable_sample_trial_balance(db: Session, code: str) -> str:
    """Let a company that THIS script made read the sample Trial Balance again. Refused for any other company."""
    entity = db.scalars(select(Entity).where(Entity.code == code)).first()
    if entity is None:
        raise ServiceError(404, f"There is no company with the code {code!r}")
    if (entity.name, entity.spine_ref) != (DEMO_NAME, SPINE_REF):
        raise ServiceError(409, f"{code!r} was not made by the demo seed, so it will not be given sample numbers")
    entity.uses_sample_trial_balance = True
    db.flush()
    return f"{code!r} now uses the sample Trial Balance when no Financial Spine is connected."


def seed_demo(db: Session, *, code: str = DEMO_CODE, provider: TrialBalanceProvider | None = None) -> SeedReport:
    """Create the demo company. Flushes but does not commit (the caller commits)."""
    uid = ensure_default_user(db).id
    seed_rules(db)
    existing = db.scalars(select(Entity).where(Entity.code == code)).first()
    if existing is not None and db.scalar(select(func.count()).select_from(Asset).where(Asset.entity_id == existing.id)):
        return SeedReport(existing.id, False, f"Entity {code!r} already has assets: nothing was changed. "
                                              f"Use  --code SOMETHING-ELSE  to create a second demo company.")
    set_audit_user(db, uid)
    entity = existing or Entity(code=code, name=DEMO_NAME, framework="ind_as", spine_ref=SPINE_REF,
                                capitalisation_threshold=D("10000.00"))
    entity.uses_sample_trial_balance = True  # only the demo seed ever sets this
    if existing is None:
        db.add(entity)
        db.flush()
    cls = build_register(db, uid, entity)

    # ---- income-tax blocks: two tax years on two different laws ------------------------------------------------------
    blocks = [(2025, "PM_GENERAL", "3500000"), (2026, "PM_GENERAL", "0"), (2026, "FURNITURE", "100000"),
              (2026, "PM_POLLUTION_RENEWABLE", "0"), (2026, "INTANGIBLES", "0")]
    made = [create_block(db, uid, entity_id=entity.id, block_class_code=c, tax_year_start=y, opening_wdv=D(o),
                         additional_dep_brought_forward=D(0)) for y, c, o in blocks]
    for block in made:  # 2025 first, so 2026 takes its opening WDV from it
        tax_service.compute_and_save(db, block)

    # ---- ledger mappings and a reconciliation -------------------------------------------------------------------------
    for account, name, role, class_code in MAPPINGS:
        upsert_mapping(db, uid, entity_id=entity.id, account_code=account, role=role,
                       asset_class_id=cls[class_code] if class_code else None, account_name=name)
    message = "Demo data created."
    if provider is not None:
        try:
            run = run_reconciliation(db, provider, uid, entity_id=entity.id, fy_start_year=FY, basis="schedule_ii").run
            message += f" Reconciliation run #{run.id}: {run.status}, {run.differences_count} open item(s)."
        except ServiceError as exc:
            message += f" (Reconciliation skipped: {exc.message})"
    counts = {
        "asset_classes": len(cls), "assets": db.scalar(select(func.count()).select_from(Asset).where(Asset.entity_id == entity.id)) or 0,
        "blocks": len(made), "ledger_mappings": len(MAPPINGS),
    }
    return SeedReport(entity.id, True, message, counts)
