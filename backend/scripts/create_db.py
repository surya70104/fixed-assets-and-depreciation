"""Create the application database (once), then run:  alembic upgrade head

Usage (from the backend folder):   .venv\\Scripts\\python scripts\\create_db.py
Uses OAK_FA_ADMIN_URL to connect and OAK_FA_DATABASE_URL for the name of the database to create.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from app.config import get_settings


def main() -> int:
    settings = get_settings()
    if not settings.admin_url:
        print("OAK_FA_ADMIN_URL is not set (see .env.example).")
        return 1
    name = make_url(settings.database_url).database
    engine = create_engine(settings.admin_url, isolation_level="AUTOCOMMIT")
    with engine.connect() as conn:
        exists = conn.execute(text("SELECT 1 FROM pg_database WHERE datname = :n"), {"n": name}).scalar()
        if exists:
            print(f"Database {name!r} already exists - nothing to do.")
        else:
            conn.execute(text(f'CREATE DATABASE "{name}"'))
            print(f"Created database {name!r}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
