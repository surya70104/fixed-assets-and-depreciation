"""Test set-up.

Database tests build a brand-new, throw-away PostgreSQL database, apply every migration to it, run, and then delete
it. Your real database (oak_fixed_assets) is never touched. Each test also runs inside a transaction that is rolled
back at the end, so tests cannot affect one another.
"""
from __future__ import annotations

import uuid
from collections.abc import Iterator

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from app.config import PROJECT_ROOT, get_settings
from app.db import get_db
from app.main import app
from app.models import AppUser

BACKEND_DIR = PROJECT_ROOT / "backend"


def alembic_config(url: str) -> Config:
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.attributes["connection_url"] = url
    return cfg


@pytest.fixture(scope="session")
def admin_url() -> str:
    url = get_settings().admin_url
    if not url:
        pytest.fail("OAK_FA_ADMIN_URL is not set. Copy .env.example to .env and fill it in.")
    return url


@pytest.fixture
def temp_database(admin_url: str) -> Iterator[str]:
    """A fresh empty database (no tables), deleted afterwards. Returns its URL."""
    name = f"oak_fa_test_{uuid.uuid4().hex[:10]}"
    admin = create_engine(admin_url, isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        conn.execute(text(f'CREATE DATABASE "{name}"'))
    url = make_url(admin_url).set(database=name).render_as_string(hide_password=False)
    try:
        yield url
    finally:
        with admin.connect() as conn:
            conn.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        admin.dispose()


@pytest.fixture(scope="session")
def migrated_url(admin_url: str) -> Iterator[str]:
    """One database with all migrations applied, shared by the whole test run."""
    name = f"oak_fa_test_{uuid.uuid4().hex[:10]}"
    admin = create_engine(admin_url, isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        conn.execute(text(f'CREATE DATABASE "{name}"'))
    url = make_url(admin_url).set(database=name).render_as_string(hide_password=False)
    try:
        command.upgrade(alembic_config(url), "head")
        yield url
    finally:
        with admin.connect() as conn:
            conn.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        admin.dispose()


@pytest.fixture(scope="session")
def engine(migrated_url: str) -> Iterator[Engine]:
    eng = create_engine(migrated_url)
    yield eng
    eng.dispose()


@pytest.fixture
def db(engine: Engine) -> Iterator[Session]:
    """A session whose work is rolled back at the end of the test."""
    connection = engine.connect()
    outer = connection.begin()
    session = Session(bind=connection, join_transaction_mode="create_savepoint", expire_on_commit=False)
    try:
        yield session
    finally:
        session.close()
        outer.rollback()
        connection.close()


@pytest.fixture
def client(db: Session) -> Iterator[TestClient]:
    def _override() -> Iterator[Session]:
        # same behaviour as app.db.get_db: commit when the request succeeds, roll back when it fails
        try:
            yield db
            db.commit()
        except Exception:
            db.rollback()
            raise

    app.dependency_overrides[get_db] = _override
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.clear()


def make_user(db: Session, role: str = "preparer", email: str | None = None) -> AppUser:
    user = AppUser(email=email or f"{uuid.uuid4().hex[:8]}@example.test", name="Test User", role=role)
    db.add(user)
    db.flush()
    return user


@pytest.fixture
def preparer(db: Session) -> AppUser:
    return make_user(db, "preparer")
