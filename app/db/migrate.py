"""Runs SQL migration files in order, skipping already-applied ones."""
import logging
from pathlib import Path

from db.connection import get_conn

logger = logging.getLogger(__name__)

MIGRATIONS_DIR = Path(__file__).parent / "migrations"


def run_migrations() -> None:
    files = sorted(MIGRATIONS_DIR.glob("*.sql"))
    if not files:
        logger.warning("No migration files found in %s", MIGRATIONS_DIR)
        return

    with get_conn() as conn:
        cur = conn.cursor()

        # Bootstrap: run the first file (creates schemas + migrations table) unconditionally
        # using IF NOT EXISTS, so safe to re-run.
        bootstrap = MIGRATIONS_DIR / "001_schemas.sql"
        cur.execute(bootstrap.read_text())
        conn.commit()

        for f in files:
            if f.name == "001_schemas.sql":
                continue  # already bootstrapped

            cur.execute(
                "SELECT 1 FROM raw.migrations WHERE name = %s", (f.name,)
            )
            if cur.fetchone():
                logger.debug("Migration %s already applied, skipping", f.name)
                continue

            logger.info("Applying migration: %s", f.name)
            cur.execute(f.read_text())
            cur.execute(
                "INSERT INTO raw.migrations (name) VALUES (%s)", (f.name,)
            )
            conn.commit()
            logger.info("Migration %s applied", f.name)
