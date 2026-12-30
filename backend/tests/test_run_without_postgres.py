"""The API must serve maps and metrics before, and without, a working account database."""

from __future__ import annotations

import socket
import time
from pathlib import Path

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from app import main as main_module
from app.auth.settings import get_auth_settings
from app.db import database as database_module
from app.db.database import DatabaseError
from app.db.local_jobs import LocalJobStore
from conftest import clear_artifact_env, use_tiny_artifact
from test_job_queue import _postgres_test_dsn

AUTH_SETTINGS = (
    "DATABASE_URL",
    "DMT_AUTH_JWT_SECRET",
    "DMT_MFA_ENCRYPTION_KEY",
    "DMT_GOOGLE_OAUTH_CLIENT_ID",
)
FAKE_PASSWORD = "do-not-print-me"


@pytest.fixture(autouse=True)
def unconfigured_backend(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    for name in AUTH_SETTINGS:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("DMT_CUSTOM_POLYGON_JOB_DB", str(tmp_path / "jobs.sqlite3"))
    monkeypatch.setenv("DMT_AUTO_HYDRATE", "false")
    database_module.reset_database_cache()
    use_tiny_artifact()
    yield
    clear_artifact_env()
    database_module.reset_database_cache()


def _unreachable_url() -> str:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    return f"postgresql://dmt_app:{FAKE_PASSWORD}@127.0.0.1:{port}/dmt_dises"


def _configure_everything_but_database(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DMT_AUTH_JWT_SECRET", "x" * 48)
    monkeypatch.setenv("DMT_MFA_ENCRYPTION_KEY", Fernet.generate_key().decode())
    monkeypatch.setenv("DMT_GOOGLE_OAUTH_CLIENT_ID", "client.apps.googleusercontent.com")


def _assert_maps_work_and_sign_in_does_not(client: TestClient) -> None:
    assert client.get("/health").status_code == 200
    assert client.get("/ready").status_code == 200
    queue = main_module._DETAILED_SPECIES_QUEUE
    assert queue is not None
    assert isinstance(queue.database, LocalJobStore)
    for method, path, body in (
        ("POST", "/auth/google", {"id_token": "token"}),
        ("POST", "/auth/refresh", {"refresh_token": "token"}),
        ("GET", "/users/me", None),
        ("POST", "/downloads/signed-url", {"object_name": "inputs/file.tif"}),
        ("POST", "/admin/users/someone/reset-authenticator", None),
    ):
        response = client.request(
            method, path, json=body, headers={"Authorization": "Bearer token"}
        )
        assert response.status_code == 503, (path, response.text)


def test_backend_starts_with_no_sign_in_settings() -> None:
    with TestClient(main_module.app) as client:
        _assert_maps_work_and_sign_in_does_not(client)
        status = client.get("/auth/status").json()

    assert status == {
        "signInReady": False,
        "database": "not_configured",
        "missingSettings": list(AUTH_SETTINGS),
        "invalidSettings": [],
    }


def test_backend_starts_when_the_database_is_unreachable(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(database_module, "CONNECT_TIMEOUT_SECONDS", 0.5)
    _configure_everything_but_database(monkeypatch)
    monkeypatch.setenv("DATABASE_URL", _unreachable_url())

    with TestClient(main_module.app) as client:
        started = time.monotonic()
        _assert_maps_work_and_sign_in_does_not(client)
        # The cooldown answers at once instead of waiting for the timeout on every request.
        assert time.monotonic() - started < 0.5 * 5
        response = client.get("/auth/status")

    assert response.json()["database"] == "unavailable"
    assert response.json()["invalidSettings"] == ["DATABASE_URL"]
    assert FAKE_PASSWORD not in response.text
    assert FAKE_PASSWORD not in caplog.text


def test_database_is_tried_again_after_the_cooldown(monkeypatch: pytest.MonkeyPatch) -> None:
    attempts: list[str] = []

    class FlakyDatabase:
        def __init__(self, dsn: str) -> None:
            attempts.append(dsn)
            if len(attempts) == 1:
                raise database_module_operational_error()

        def close(self) -> None:
            pass

    monkeypatch.setattr(database_module, "Database", FlakyDatabase)
    monkeypatch.setenv("DATABASE_URL", "postgresql://dmt_app@db/dmt_dises")

    with pytest.raises(DatabaseError):
        database_module.create_database()
    with pytest.raises(DatabaseError):
        database_module.create_database()
    assert len(attempts) == 1

    monkeypatch.setattr(database_module, "_RETRY_AT", 0.0)
    assert isinstance(database_module.create_database(), FlakyDatabase)


def database_module_operational_error() -> Exception:
    import psycopg

    return psycopg.OperationalError("connection refused")


def test_sign_in_is_ready_once_all_four_settings_work(monkeypatch: pytest.MonkeyPatch) -> None:
    _configure_everything_but_database(monkeypatch)
    monkeypatch.setenv("DATABASE_URL", _postgres_test_dsn())

    with TestClient(main_module.app) as client:
        status = client.get("/auth/status").json()
        bad_token = client.get("/users/me", headers={"Authorization": "Bearer nope"})
        queue = main_module._DETAILED_SPECIES_QUEUE
        assert queue is not None
        assert not isinstance(queue.database, LocalJobStore)

    assert status == {
        "signInReady": True,
        "database": "connected",
        "missingSettings": [],
        "invalidSettings": [],
    }
    assert bad_token.status_code == 401


@pytest.mark.parametrize(
    ("name", "value", "listed_in"),
    [
        ("DMT_AUTH_JWT_SECRET", "replace-with-32-byte-random-secret", "missingSettings"),
        ("DMT_AUTH_JWT_SECRET", "short", "invalidSettings"),
        ("DMT_MFA_ENCRYPTION_KEY", "replace-with-fernet-base64-key", "missingSettings"),
        ("DMT_MFA_ENCRYPTION_KEY", "not-a-fernet-key", "invalidSettings"),
    ],
)
def test_example_and_malformed_secrets_do_not_turn_sign_in_on(
    monkeypatch: pytest.MonkeyPatch, name: str, value: str, listed_in: str
) -> None:
    _configure_everything_but_database(monkeypatch)
    monkeypatch.setenv(name, value)

    assert not get_auth_settings().is_configured()
    with TestClient(main_module.app) as client:
        response = client.get("/auth/status")
    assert name in response.json()[listed_in]
    assert value not in response.text


def test_local_job_store_rolls_back_and_reports_storage_failures(tmp_path: Path) -> None:
    store = LocalJobStore(tmp_path / "jobs.sqlite3")
    insert = (
        "INSERT INTO detailed_species_jobs (job_id, work_key, status, payload_json, created_at) "
        "VALUES (%s, %s, 'queued', '{}', %s)"
    )
    with pytest.raises(KeyError):
        with store.transaction() as cur:
            cur.execute(insert, ("a", "k", 1.0))
            raise KeyError("a")
    with store.transaction() as cur:
        assert cur.execute("SELECT COUNT(*) AS n FROM detailed_species_jobs").fetchone() == {"n": 0}
    with pytest.raises(DatabaseError):
        with store.transaction() as cur:
            cur.execute("SELECT * FROM no_such_table")
