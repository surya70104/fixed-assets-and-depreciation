"""Load the Stage 2 rule data into the application database. Safe to run again (it never edits what exists).

Usage (from the backend folder):   .venv\\Scripts\\python scripts\\seed_rules.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.db import get_sessionmaker
from app.rules.seed import seed_rules


def main() -> int:
    with get_sessionmaker()() as session:
        result = seed_rules(session)
        session.commit()
    for name in result.created:
        print("created:", name)
    for name in result.skipped:
        print("already there:", name)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
