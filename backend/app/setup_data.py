"""What every installation needs before first use: the one default user. (The statutory rules are loaded by `rules.seed`.)

No company is created here. The app has no sign-in: the screens act as this user (id 1), so that "who recorded this" in the
change history always has someone to name.
"""
from __future__ import annotations

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.errors import ServiceError
from app.models import AppUser

DEFAULT_USER_ID = 1  # the screens send this id (DEFAULT_USER_ID in frontend/src/api.ts)
DEFAULT_USER_EMAIL = "default.user@oak.invalid"
DEFAULT_USER_NAME = "Default user"
CAN_WRITE = ("preparer", "reviewer")


def ensure_default_user(db: Session) -> AppUser:
    """Create user 1 if it is missing. Safe to run again. An existing user 1 is never changed."""
    user = db.get(AppUser, DEFAULT_USER_ID)
    if user is not None:
        if not user.is_active or user.role not in CAN_WRITE:
            raise ServiceError(409, "User 1 exists but is inactive or read only, so the screens could not save anything")
        return user
    taken = db.scalars(select(AppUser).where(AppUser.email == DEFAULT_USER_EMAIL)).first()
    if taken is not None:
        raise ServiceError(409, f"The default user's address belongs to user {taken.id}, but the screens need it to be user 1")
    user = AppUser(id=DEFAULT_USER_ID, email=DEFAULT_USER_EMAIL, name=DEFAULT_USER_NAME, role="preparer")
    db.add(user)
    db.flush()
    # the id was given by hand, so move the database's counter past it
    db.execute(text("SELECT setval(pg_get_serial_sequence('app_user', 'id'), (SELECT max(id) FROM app_user))"))
    return user
