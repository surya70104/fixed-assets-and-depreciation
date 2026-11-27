"""OPTIONAL, for local testing only: never run it on a real installation.

Fill the database with made-up demo data in ONE command (assets, tax blocks, ledger mappings, a reconciliation).

Usage (from the backend folder):
    .venv\\Scripts\\python scripts\\seed_demo.py
    .venv\\Scripts\\python scripts\\seed_demo.py --code DEMO-2        (a second demo company)
    .venv\\Scripts\\python scripts\\seed_demo.py --enable-sample-trial-balance CODE   (a demo company made earlier)

Safe to run again: it does nothing if the demo company already has assets. Run create_db.py and  alembic upgrade head  first.
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.adapters.trial_balance import FixtureTrialBalanceProvider
from app.config import get_settings
from app.db import get_sessionmaker
from app.demo_seed import DEMO_CODE, enable_sample_trial_balance, seed_demo
from app.errors import ServiceError


def main() -> int:
    parser = argparse.ArgumentParser(description="Seed demo data")
    parser.add_argument("--code", default=DEMO_CODE, help="entity code for the demo company (default %(default)s)")
    parser.add_argument("--enable-sample-trial-balance", metavar="CODE",
                        help="only switch the sample Trial Balance on for a company this script made earlier")
    args = parser.parse_args()
    if args.enable_sample_trial_balance:
        with get_sessionmaker()() as db:
            try:
                print(enable_sample_trial_balance(db, args.enable_sample_trial_balance))
            except ServiceError as exc:
                print(exc.message)
                return 1
            db.commit()
        return 0
    provider = FixtureTrialBalanceProvider(get_settings().fixture_dir)
    with get_sessionmaker()() as db:
        report = seed_demo(db, code=args.code, provider=provider)
        db.commit()
    print(report.message)
    if report.created:
        print("Created:", ", ".join(f"{v} {k.replace('_', ' ')}" for k, v in report.counts.items()))
    print(f"Entity: {args.code} (id {report.entity_id})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
