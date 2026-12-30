"""Local SQLite storage for detailed-species jobs, for running without PostgreSQL.

National metrics and custom polygons need no accounts, so the API must serve them before
PostgreSQL exists. Only the job queue uses this store. Accounts always need PostgreSQL.
"""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator, Sequence

from .database import DatabaseError

_SCHEMA = (
    """
    CREATE TABLE IF NOT EXISTS detailed_species_jobs (
        job_id TEXT PRIMARY KEY,
        work_key TEXT NOT NULL,
        status TEXT NOT NULL,
        payload_json TEXT NOT NULL,
        result_json TEXT,
        error_code TEXT,
        created_at REAL NOT NULL,
        started_at REAL,
        completed_at REAL,
        compute_ms REAL,
        cancel_requested INTEGER NOT NULL DEFAULT 0
    )
    """,
    """
    CREATE INDEX IF NOT EXISTS detailed_species_jobs_status_created
    ON detailed_species_jobs(status, created_at)
    """,
    """
    CREATE INDEX IF NOT EXISTS detailed_species_jobs_work_key
    ON detailed_species_jobs(work_key, status)
    """,
)


class _Cursor:
    """Runs the queue's PostgreSQL statements on SQLite."""

    def __init__(self, raw: sqlite3.Cursor) -> None:
        self._raw = raw

    def execute(self, sql: str, params: Sequence[Any] = ()) -> "_Cursor":
        # BEGIN IMMEDIATE already gives this transaction the only write lock.
        statement = sql.replace("FOR UPDATE SKIP LOCKED", "").replace("%s", "?")
        self._raw.execute(statement, tuple(params))
        return self

    def fetchone(self) -> dict[str, Any] | None:
        row = self._raw.fetchone()
        return dict(row) if row is not None else None

    def fetchall(self) -> list[dict[str, Any]]:
        return [dict(row) for row in self._raw.fetchall()]


class LocalJobStore:
    """Same `transaction()` contract as Database, for the detailed_species_jobs table only."""

    def __init__(self, path: Path) -> None:
        self.path = path
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            connection = self._open()
            try:
                connection.execute("PRAGMA journal_mode = WAL")
                for statement in _SCHEMA:
                    connection.execute(statement)
            finally:
                connection.close()
        except (OSError, sqlite3.Error) as exc:
            raise DatabaseError("The local job store could not be opened.") from exc

    def _open(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path, timeout=5, isolation_level=None)
        connection.row_factory = sqlite3.Row
        return connection

    @contextmanager
    def transaction(self) -> Iterator[_Cursor]:
        try:
            connection = self._open()
            try:
                connection.execute("BEGIN IMMEDIATE")
                try:
                    yield _Cursor(connection.cursor())
                except BaseException:
                    connection.rollback()
                    raise
                connection.commit()
            finally:
                connection.close()
        except sqlite3.Error as exc:
            raise DatabaseError("The local job store could not complete an operation.") from exc
