"""Create the people and the demo company you need to try the API on localhost. Safe to run again.

Usage (from the backend folder):   .venv\\Scripts\\python scripts\\create_dev_data.py
It prints the X-User-Id numbers to type into the /docs page, and the demo entity_id.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import select

from app.db import get_sessionmaker, set_audit_user
from app.models import AppUser, Entity

PEOPLE = [
    ("preparer@demo.test", "Demo Preparer", "preparer"),
    ("reviewer@demo.test", "Demo Reviewer", "reviewer"),
    ("viewer@demo.test", "Demo Viewer (read only)", "read_only"),
]


def main() -> int:
    with get_sessionmaker()() as db:
        ids: dict[str, int] = {}
        for email, name, role in PEOPLE:
            user = db.scalars(select(AppUser).where(AppUser.email == email)).first()
            if user is None:
                user = AppUser(email=email, name=name, role=role)
                db.add(user)
                db.flush()
            ids[role] = user.id
        set_audit_user(db, ids["preparer"])
        entity = db.scalars(select(Entity).where(Entity.code == "DEMO")).first()
        if entity is None:
            entity = Entity(code="DEMO", name="Demo Manufacturing Pvt Ltd", framework="ind_as")
            db.add(entity)
            db.flush()
        db.commit()
        print("X-User-Id for a preparer (can write):", ids["preparer"])
        print("X-User-Id for a reviewer (can write):", ids["reviewer"])
        print("X-User-Id for a viewer   (read only):", ids["read_only"])
        print("Demo entity_id:", entity.id)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
