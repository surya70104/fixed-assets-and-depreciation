"""First-time setup: load the statutory rule editions and create the one default user. NO company is created.

Usage (from the backend folder):   .venv\\Scripts\\python scripts\\initial_setup.py
Safe to run again: it never changes what already exists. Run create_db.py and  alembic upgrade head  first.

For made-up data to practise with, there is a separate and optional script: seed_demo.py. Do not run it on a real installation.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.db import get_sessionmaker
from app.rules.seed import seed_rules
from app.setup_data import ensure_default_user


def main() -> int:
    with get_sessionmaker()() as db:
        rules = seed_rules(db)
        user = ensure_default_user(db)
        db.commit()
        print(f"Rule editions: {len(rules.created)} added, {len(rules.skipped)} already there")
        print(f"Default user: id {user.id}")
    print("No company was created. Add one with POST /api/entities (see http://127.0.0.1:8000/docs).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
