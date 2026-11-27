"""A real installation starts with one user and no company, and is never compared with sample numbers by accident."""
from __future__ import annotations

import os
import subprocess
import sys

import pytest
from alembic import command
from sqlalchemy import create_engine, func, select, text

from app.adapters.trial_balance import FixtureTrialBalanceProvider, MockTrialBalanceProvider, NoTrialBalanceProvider
from app.api import deps
from app.api.deps import get_trial_balance_provider
from app.config import get_settings
from app.demo_seed import DEMO_CODE, enable_sample_trial_balance, seed_demo
from app.errors import ServiceError
from app.main import app
from app.models import AppUser, Entity
from app.setup_data import DEFAULT_USER_ID, ensure_default_user
from tests.conftest import BACKEND_DIR, alembic_config
from tests.test_stage3 import w  # noqa: F401  (w is a fixture)


# ================================================================================================= first-time setup ===
def test_the_setup_script_creates_only_user_1_and_the_rules_with_no_company(temp_database):
    command.upgrade(alembic_config(temp_database), "head")
    env = {**os.environ, "OAK_FA_DATABASE_URL": temp_database}
    env.pop("OAK_FA_SPINE_URL", None)
    for run in (1, 2):  # safe to run again
        done = subprocess.run([sys.executable, "scripts/initial_setup.py"], cwd=BACKEND_DIR, env=env, capture_output=True, text=True)
        assert done.returncode == 0, done.stderr[-800:]
        engine = create_engine(temp_database)
        with engine.connect() as conn:
            def count(table):
                return conn.execute(text(f"SELECT count(*) FROM {table}")).scalar()

            assert conn.execute(text("SELECT id, role, is_active FROM app_user")).all() == [(1, "preparer", True)], run
            assert (count("entity"), count("asset")) == (0, 0)
            assert count("rule_version") > 0 and count("rate_rule") > 0
        engine.dispose()
    # the database's counter was moved past the id given by hand
    engine = create_engine(temp_database)
    with engine.begin() as conn:
        new_id = conn.execute(text("INSERT INTO app_user (email, name, role) VALUES ('x@y.test', 'X', 'preparer') RETURNING id")).scalar()
    engine.dispose()
    assert new_id == 2


def test_a_user_1_that_cannot_write_is_reported_and_left_alone(db):
    db.add(AppUser(id=DEFAULT_USER_ID, email="someone@else.test", name="Someone", role="read_only"))
    db.flush()
    with pytest.raises(ServiceError, match="read only"):
        ensure_default_user(db)
    assert db.get(AppUser, DEFAULT_USER_ID).role == "read_only"


# ================================================================================================= sample accounts =====
def test_with_no_financial_spine_the_app_is_not_given_sample_files(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(deps, "get_settings", lambda: settings.model_copy(update={"spine_url": None}))
    deps._provider.cache_clear()
    try:
        assert isinstance(get_trial_balance_provider(), NoTrialBalanceProvider)
    finally:
        deps._provider.cache_clear()


@pytest.fixture
def unconnected(w):
    """As installed with no Financial Spine."""
    app.dependency_overrides[get_trial_balance_provider] = lambda: NoTrialBalanceProvider()
    return w


@pytest.mark.parametrize("code", ["DEMO", "DEMO-FA"])
def test_a_real_company_whose_code_matches_a_sample_file_gets_no_trial_balance(unconnected, code):
    w = unconnected
    made = w.post("/api/entities", {"code": code, "name": "A Real Company Ltd", "framework": "ind_as"})
    assert made.status_code == 201
    eid = made.json()["id"]
    shown = w.get("/api/spine/trial-balance", params={"entity_id": eid, "fy_start_year": 2026})
    assert shown.status_code == 404 and shown.json()["detail"].startswith("No Trial Balance connected")
    cls = w.post("/api/asset-classes", {"entity_id": eid, "code": "PM", "name": "Plant", "asset_category": "ppe"}).json()["id"]
    mapped = w.put("/api/ledger-mappings", {"entity_id": eid, "account_code": "1001", "role": "gross_block", "asset_class_id": cls})
    assert mapped.status_code == 200
    run = w.post("/api/reconciliations/run", {"entity_id": eid, "fy_start_year": 2026, "basis": "schedule_ii"})
    assert run.status_code == 404 and "No Trial Balance connected" in run.json()["detail"]
    assert w.get("/api/reconciliations", params={"entity_id": eid, "fy_start_year": 2026, "basis": "schedule_ii"}).json() == []


def test_the_sample_numbers_cannot_be_switched_on_through_the_api(unconnected):
    w = unconnected
    made = w.post("/api/entities", {"code": "DEMO", "name": "Real Ltd", "framework": "ind_as", "uses_sample_trial_balance": True})
    eid = made.json()["id"]
    w.patch(f"/api/entities/{eid}", {"uses_sample_trial_balance": True})
    w.db.expire_all()
    assert w.db.get(Entity, eid).uses_sample_trial_balance is False


def test_a_company_made_by_the_demo_seed_still_reads_the_sample_file(unconnected):
    w = unconnected
    report = seed_demo(w.db, provider=FixtureTrialBalanceProvider(get_settings().fixture_dir))
    w.db.commit()
    assert w.db.get(Entity, report.entity_id).uses_sample_trial_balance is True
    shown = w.get("/api/spine/trial-balance", params={"entity_id": report.entity_id, "fy_start_year": 2026})
    assert shown.status_code == 200 and shown.json()["source"] == "fixture"


def test_switching_it_back_on_works_only_for_a_company_the_demo_seed_made(unconnected):
    w = unconnected
    report = seed_demo(w.db, provider=None)
    entity = w.db.get(Entity, report.entity_id)
    entity.uses_sample_trial_balance = False  # as a demo company made before this change would be
    w.db.flush()
    assert "now uses the sample" in enable_sample_trial_balance(w.db, DEMO_CODE)
    assert entity.uses_sample_trial_balance is True
    with pytest.raises(ServiceError, match="was not made by the demo seed"):
        enable_sample_trial_balance(w.db, "ACME")
    with pytest.raises(ServiceError, match="no company"):
        enable_sample_trial_balance(w.db, "NOPE")
    assert w.db.scalar(select(func.count()).select_from(Entity).where(Entity.uses_sample_trial_balance)) == 1


def test_a_connected_source_is_used_as_it_is_even_for_a_demo_company(w):
    app.dependency_overrides[get_trial_balance_provider] = lambda: MockTrialBalanceProvider()
    report = seed_demo(w.db, provider=None)
    w.db.commit()
    shown = w.get("/api/spine/trial-balance", params={"entity_id": report.entity_id, "fy_start_year": 2026})
    assert shown.status_code == 404 and "connected" not in shown.json()["detail"]
