"""Who is calling? Stage 1 uses a simple "X-User-Id" header (the sibling Financial Statements project does the same).
Real login is a later decision; the roles and audit trail work the same way when it arrives."""
from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Header, HTTPException
from sqlalchemy.orm import Session

from functools import lru_cache

from app.adapters.trial_balance import FinancialStatementsProvider, FixtureTrialBalanceProvider, TrialBalanceProvider
from app.config import get_settings
from app.db import get_db, set_audit_user
from app.models import AppUser

WRITE_ROLES = {"preparer", "reviewer"}


def current_user(
    db: Annotated[Session, Depends(get_db, scope="function")],
    x_user_id: Annotated[int | None, Header()] = None,
) -> AppUser:
    if x_user_id is None:
        raise HTTPException(401, "Missing X-User-Id header")
    user = db.get(AppUser, x_user_id)
    if user is None or not user.is_active:
        raise HTTPException(401, "Unknown or inactive user")
    set_audit_user(db, user.id)
    return user


def writer(user: Annotated[AppUser, Depends(current_user)]) -> AppUser:
    if user.role not in WRITE_ROLES:
        raise HTTPException(403, "Your role may not change data")
    return user


@lru_cache
def _provider() -> TrialBalanceProvider:
    settings = get_settings()
    if settings.spine_url:
        return FinancialStatementsProvider(settings.spine_url)  # the real Financial Spine, strictly read-only
    return FixtureTrialBalanceProvider(settings.fixture_dir)  # JSON files, for standalone use


def get_trial_balance_provider() -> TrialBalanceProvider:
    """Which Trial Balance source to use. Tests replace this with their own."""
    return _provider()
