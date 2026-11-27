"""Database connection helpers."""
from __future__ import annotations

from collections.abc import Iterator
from functools import lru_cache

from sqlalchemy import Engine, create_engine, text
from sqlalchemy.orm import Session, sessionmaker

from app.config import get_settings


@lru_cache
def get_engine() -> Engine:
    return create_engine(get_settings().database_url, pool_pre_ping=True)


@lru_cache
def get_sessionmaker() -> sessionmaker[Session]:
    return sessionmaker(bind=get_engine(), expire_on_commit=False)


def get_db() -> Iterator[Session]:
    """FastAPI dependency: one session per request; commit on success, roll back on error.

    Always declare it with scope="function": FastAPI's default would run the commit AFTER the reply has been sent."""
    session = get_sessionmaker()()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def set_audit_user(session: Session, user_id: int | None) -> None:
    """Tell the database who is acting. The audit triggers read this (transaction-local) setting."""
    session.execute(text("SELECT set_config('app.user_id', :uid, true)"), {"uid": "" if user_id is None else str(user_id)})
