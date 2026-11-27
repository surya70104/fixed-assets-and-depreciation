"""Settings. Values come from environment variables or from the ".env" file in the project root.

Every setting name starts with OAK_FA_ (for example OAK_FA_DATABASE_URL). Passwords live only in ".env",
which is listed in .gitignore and therefore never committed.
"""
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
        env_prefix="OAK_FA_",
        extra="ignore",
    )

    # The application's own database.
    database_url: str = "postgresql+psycopg://postgres@localhost:5432/oak_fixed_assets"
    # A login allowed to create/drop databases. Used only by scripts/create_db.py and by the tests.
    admin_url: str | None = None
    # The Financial Spine (the sibling "financial-statements" project's database). When this is set, reconciliation reads the
    # LOCKED Trial Balance from it, strictly read-only. When it is empty there is no Trial Balance; only a company made by the
    # demo seed reads the sample JSON files in `fixture_dir`.
    spine_url: str | None = None
    fixture_dir: Path = PROJECT_ROOT / "backend" / "fixtures" / "trial_balances"


def get_settings() -> Settings:
    return Settings()
