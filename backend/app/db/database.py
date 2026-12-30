from __future__ import annotations

import json
import logging
import os
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Iterator, Sequence

from .migrate import run_postgres_migrations

LOGGER = logging.getLogger(__name__)
CONNECT_TIMEOUT_SECONDS = 10.0
# After a failed connection, requests fail at once for this long instead of each waiting for the timeout.
RECONNECT_COOLDOWN_SECONDS = 15.0


class DatabaseError(RuntimeError):
    """Raised when the configured PostgreSQL database cannot complete an operation."""


def is_postgres_url(url: str) -> bool:
    lowered = url.strip().lower()
    return (
        lowered.startswith("postgresql://")
        or lowered.startswith("postgres://")
        or lowered.startswith("postgresql+psycopg://")
    )


def normalize_postgres_dsn(url: str) -> str:
    stripped = url.strip()
    if stripped.startswith("postgresql+psycopg://"):
        return "postgresql://" + stripped[len("postgresql+psycopg://") :]
    if stripped.startswith("postgres://"):
        return "postgresql://" + stripped[len("postgres://") :]
    if not stripped.startswith("postgresql://"):
        raise DatabaseError(
            "Only PostgreSQL connection strings (postgresql://...) are supported."
        )
    return stripped


def decode_string_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        return [str(item) for item in value if isinstance(item, str)]
    if isinstance(value, str):
        stripped = value.strip()
        if not stripped:
            return []
        if stripped.startswith("["):
            parsed = json.loads(stripped)
            if isinstance(parsed, list):
                return [str(item) for item in parsed if isinstance(item, str)]
    return []


def encode_string_list(values: Sequence[str], *, dialect: str = "postgres") -> list[str]:
    _ = dialect
    return list(dict.fromkeys(str(v) for v in values))


def parse_timestamp(value: Any) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        parsed = datetime.fromisoformat(text)
        return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=timezone.utc)
    return None


def format_timestamp(value: datetime | None, *, dialect: str = "postgres") -> datetime | None:
    _ = dialect
    if value is None:
        return None
    return value.astimezone(timezone.utc) if value.tzinfo else value.replace(tzinfo=timezone.utc)


@dataclass
class SqlCursorAdapter:
    """Thin dict-row cursor wrapper over psycopg."""

    _raw: Any
    dialect: str = "postgres"

    def execute(self, sql: str, params: Sequence[Any] = ()) -> "SqlCursorAdapter":
        self._raw.execute(sql, tuple(params))
        return self

    def fetchone(self) -> dict[str, Any] | None:
        row = self._raw.fetchone()
        return dict(row) if row is not None else None

    def fetchall(self) -> list[dict[str, Any]]:
        return [dict(row) for row in self._raw.fetchall()]

    @property
    def rowcount(self) -> int:
        return int(getattr(self._raw, "rowcount", -1))


class Database:
    """Thread-safe PostgreSQL connection pool and transaction manager."""

    def __init__(self, dsn: str, *, pool_min_size: int = 1, pool_max_size: int = 10) -> None:
        self.dsn = normalize_postgres_dsn(dsn)
        self.dialect = "postgres"
        self._pool_min_size = pool_min_size
        self._pool_max_size = pool_max_size
        self._pg_pool: Any = None
        self._init_postgres()

    def _init_postgres(self) -> None:
        try:
            from psycopg.rows import dict_row
            from psycopg_pool import ConnectionPool
        except ImportError as exc:
            raise DatabaseError(
                "PostgreSQL support requires psycopg and psycopg_pool."
            ) from exc
        self._pg_pool = ConnectionPool(
            conninfo=self.dsn,
            min_size=self._pool_min_size,
            max_size=self._pool_max_size,
            kwargs={"row_factory": dict_row},
            open=True,
        )
        try:
            with self._pg_pool.connection(timeout=CONNECT_TIMEOUT_SECONDS) as conn:
                run_postgres_migrations(conn)
        except BaseException:
            # Otherwise the pool's background threads keep retrying after we give up.
            self.close()
            raise

    @contextmanager
    def transaction(self) -> Iterator[SqlCursorAdapter]:
        if self._pg_pool is None:
            raise DatabaseError("PostgreSQL connection pool is closed.")
        with self._pg_pool.connection() as conn:
            with conn.transaction():
                with conn.cursor() as cur:
                    yield SqlCursorAdapter(cur, "postgres")

    def close(self) -> None:
        if self._pg_pool is not None:
            self._pg_pool.close()
            self._pg_pool = None


_DB_LOCK = threading.Lock()
_CACHED_DB: Database | None = None
_CACHED_DSN: str | None = None
_FAILED_DSN: str | None = None
_RETRY_AT = 0.0


def resolve_database_url() -> str | None:
    url = os.getenv("DATABASE_URL", "").strip()
    return url or None


_UNAVAILABLE_MESSAGE = "PostgreSQL could not be reached with DATABASE_URL."


def create_database(dsn: str | None = None) -> Database:
    target = (dsn or resolve_database_url() or "").strip()
    if not target:
        raise DatabaseError("DATABASE_URL (PostgreSQL) is not configured.")
    import psycopg

    normalized = normalize_postgres_dsn(target)
    global _CACHED_DB, _CACHED_DSN, _FAILED_DSN, _RETRY_AT
    with _DB_LOCK:
        if _CACHED_DB is not None and _CACHED_DSN == normalized:
            return _CACHED_DB
        if _FAILED_DSN == normalized and time.monotonic() < _RETRY_AT:
            raise DatabaseError(_UNAVAILABLE_MESSAGE)
        if _CACHED_DB is not None:
            _CACHED_DB.close()
            _CACHED_DB = None
        try:
            _CACHED_DB = Database(normalized)
        except psycopg.Error as exc:
            _FAILED_DSN = normalized
            _RETRY_AT = time.monotonic() + RECONNECT_COOLDOWN_SECONDS
            # A server error (such as a missing permission) is safe to print. Other messages can
            # quote DATABASE_URL, so only their type is logged.
            reason = exc.diag.message_primary if exc.sqlstate else type(exc).__name__
            LOGGER.error("PostgreSQL setup failed: %s", reason)
            raise DatabaseError(_UNAVAILABLE_MESSAGE) from exc
        _FAILED_DSN = None
        _CACHED_DSN = normalized
        return _CACHED_DB


def reset_database_cache() -> None:
    global _CACHED_DB, _CACHED_DSN, _FAILED_DSN
    with _DB_LOCK:
        if _CACHED_DB is not None:
            _CACHED_DB.close()
        _CACHED_DB = None
        _CACHED_DSN = None
        _FAILED_DSN = None
