from __future__ import annotations

from pathlib import Path
from typing import Any

MIGRATIONS_DIR = Path(__file__).resolve().parents[2] / "db" / "migrations"


def run_postgres_migrations(conn: Any) -> list[str]:
    """Apply pending *.sql files from backend/db/migrations in lexical order."""
    applied_now: list[str] = []
    if not MIGRATIONS_DIR.is_dir():
        return applied_now
    with conn.transaction():
        with conn.cursor() as cur:
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS schema_migrations (
                    version TEXT PRIMARY KEY,
                    applied_at TIMESTAMPTZ NOT NULL DEFAULT now()
                )
                """
            )
            cur.execute("SELECT version FROM schema_migrations")
            already_applied = {row["version"] for row in cur.fetchall()}
            for path in sorted(MIGRATIONS_DIR.glob("*.sql")):
                version = path.name
                if version in already_applied:
                    continue
                sql = path.read_text(encoding="utf-8")
                cur.execute(sql)
                cur.execute(
                    "INSERT INTO schema_migrations (version) VALUES (%s) ON CONFLICT DO NOTHING",
                    (version,),
                )
                applied_now.append(version)
    return applied_now


def ensure_schema(dsn: str) -> None:
    from .database import Database

    db = Database(dsn)
    db.close()


if __name__ == "__main__":
    from .database import resolve_database_url

    url = resolve_database_url()
    if not url:
        raise SystemExit("DATABASE_URL is required.")
    ensure_schema(url)
    print(f"PostgreSQL schema initialized for {url.split('@')[-1]}")
