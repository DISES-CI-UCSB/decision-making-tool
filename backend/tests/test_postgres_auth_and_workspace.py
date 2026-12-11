from __future__ import annotations

import os
import time

import pytest
from cryptography.fernet import Fernet
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.accounts.authenticator_reset import AuthenticatorReset
from app.accounts.postgres_admin import (
    PostgresAuthenticatorSetupRecords,
    PostgresSecondFactorAdmin,
)
from app.accounts.router import (
    install_test_authenticator_reset,
    reset_test_authenticator_reset,
    router as accounts_router,
)
from app.accounts.workspace_router import (
    install_test_workspace_service,
    reset_test_workspace_service,
    router as workspace_router,
)
from app.accounts.workspace_service import WorkspaceAccountService
from app.auth.google import GoogleIdentity
from app.auth.router import (
    build_auth_stack,
    install_test_auth_service,
    reset_test_auth_service,
    router as auth_router,
)
from app.auth.settings import AuthSettings
from app.auth.totp import compute_totp
from app.db.database import Database
from app.downloads.broker import DownloadBroker
from app.downloads.catalog import MemoryObjectCatalog
from app.downloads.router import install_test_broker, reset_test_broker, router as downloads_router
from app.downloads.users import PostgresUserDirectory
from app.job_queue import DetailedSpeciesJobQueue
from scripts.migrate_firestore_to_postgres import migrate_snapshot


def _test_app() -> FastAPI:
    test_app = FastAPI()
    test_app.include_router(auth_router)
    test_app.include_router(workspace_router)
    test_app.include_router(downloads_router)
    test_app.include_router(accounts_router)
    return test_app


class FakeGoogleVerifier:
    def __init__(self) -> None:
        self.tokens: dict[str, GoogleIdentity] = {}

    def verify(self, id_token_str: str) -> GoogleIdentity:
        identity = self.tokens.get(id_token_str)
        if identity is None:
            from app.downloads.errors import BrokerError

            raise BrokerError(401, "invalid_google_token", "Invalid test Google token.")
        return identity


class FakeSigner:
    def sign(self, object_name: str, ttl_seconds: int, now: float) -> tuple[str, float]:
        return (
            f"https://storage.googleapis.com/test-bucket/{object_name}?sig=ok",
            now + ttl_seconds,
        )


class MutableClock:
    def __init__(self, initial: float | None = None) -> None:
        self.now = time.time() if initial is None else initial

    def __call__(self) -> float:
        return self.now


def _postgres_test_dsn() -> str:
    dsn = (os.getenv("TEST_DATABASE_URL") or os.getenv("DATABASE_URL") or "").strip()
    if not dsn:
        pytest.fail(
            "PostgreSQL is required for all tests. Set TEST_DATABASE_URL or DATABASE_URL "
            "(e.g. postgresql://user:pass@127.0.0.1:5432/dmt_dises_test)."
        )
    return dsn


def _truncate_all(db: Database) -> None:
    with db.transaction() as cur:
        cur.execute(
            """
            TRUNCATE TABLE
                detailed_species_jobs,
                manifest_style_requests,
                saved_solution_scenarios,
                sirap_access_requests,
                user_sessions,
                totp_used_steps,
                user_mfa_factors,
                users
            RESTART IDENTITY CASCADE
            """
        )


@pytest.fixture()
def auth_env():
    clock = MutableClock()
    db = Database(_postgres_test_dsn())
    _truncate_all(db)
    settings = AuthSettings(
        google_oauth_client_ids=("test-google-client",),
        jwt_secret="test-jwt-secret-key-at-least-32-bytes-long",
        mfa_encryption_key=Fernet.generate_key().decode("ascii"),
    )
    google = FakeGoogleVerifier()
    auth_service, verifier = build_auth_stack(db, settings, google_verifier=google, clock=clock)
    workspace_service = WorkspaceAccountService(db=db, verifier=verifier, clock=clock)
    users = PostgresUserDirectory(db)
    reset_service = AuthenticatorReset(
        verifier=verifier,
        users=users,
        second_factors=PostgresSecondFactorAdmin(db),
        setup_records=PostgresAuthenticatorSetupRecords(db),
    )
    broker = DownloadBroker(
        verifier=verifier,
        users=users,
        catalog=MemoryObjectCatalog(
            {
                "public/national.tif": None,
                "sirap/orinoquia/layer.tif": "orinoquia",
                "sirap/eje-cafetero/layer.tif": "eje-cafetero",
            }
        ),
        signer=FakeSigner(),
        bucket_name="test-bucket",
        clock=clock,
        signed_url_ttl_seconds=900,
        url_cache_ttl_seconds=600,
        auth_cache_ttl_seconds=300,
        access_allow_ttl_seconds=120,
        access_deny_ttl_seconds=15,
    )

    install_test_auth_service(auth_service, verifier)
    install_test_workspace_service(workspace_service)
    install_test_authenticator_reset(reset_service)
    install_test_broker(broker)
    try:
        yield {
            "client": TestClient(_test_app()),
            "db": db,
            "clock": clock,
            "google": google,
            "broker": broker,
        }
    finally:
        reset_test_auth_service()
        reset_test_workspace_service()
        reset_test_authenticator_reset()
        reset_test_broker()
        _truncate_all(db)
        db.close()


def _enroll_user(
    client: TestClient,
    google: FakeGoogleVerifier,
    clock: MutableClock,
    *,
    token_id: str,
    sub: str,
    email: str,
    display_name: str,
) -> tuple[str, str, str, str]:
    google.tokens[token_id] = GoogleIdentity(sub=sub, email=email, display_name=display_name)
    sign_in = client.post("/auth/google", json={"id_token": token_id})
    assert sign_in.status_code == 200
    body = sign_in.json()
    assert body["status"] == "mfa_enrollment_required"
    pre_token = body["accessToken"]
    uid = body["user"]["uid"]

    start = client.post(
        "/auth/totp/enroll/start",
        json={"replace": False},
        headers={"Authorization": f"Bearer {pre_token}"},
    )
    assert start.status_code == 200
    enroll_data = start.json()
    assert enroll_data["qrCodeUrl"].startswith("otpauth://totp/")
    secret = enroll_data["secretKey"]

    code = compute_totp(secret, time_step=int(clock.now // 30))
    confirm = client.post(
        "/auth/totp/enroll/confirm",
        json={"factor_id": enroll_data["factorId"], "code": code},
        headers={"Authorization": f"Bearer {pre_token}"},
    )
    assert confirm.status_code == 200
    auth_body = confirm.json()
    assert auth_body["status"] == "authenticated"
    return uid, auth_body["accessToken"], auth_body["refreshToken"], secret


def test_google_totp_enrollment_challenge_replay_and_logout(auth_env) -> None:
    client: TestClient = auth_env["client"]
    google: FakeGoogleVerifier = auth_env["google"]
    clock: MutableClock = auth_env["clock"]
    db: Database = auth_env["db"]

    google.tokens["g-alice"] = GoogleIdentity(
        sub="sub-alice",
        email="alice@parques.gov.co",
        display_name="Alice",
    )
    res = client.post("/auth/google", json={"id_token": "g-alice"})
    assert res.status_code == 200
    pre_token = res.json()["accessToken"]
    uid = res.json()["user"]["uid"]

    # Pre-MFA session cannot access protected endpoints requiring TOTP.
    assert client.get(
        "/users/me/saved-scenarios",
        headers={"Authorization": f"Bearer {pre_token}"},
    ).status_code == 403

    start = client.post(
        "/auth/totp/enroll/start",
        json={},
        headers={"Authorization": f"Bearer {pre_token}"},
    )
    assert start.status_code == 200
    secret = start.json()["secretKey"]
    factor_id = start.json()["factorId"]

    # Secret must be encrypted at rest in user_mfa_factors.
    with db.transaction() as cur:
        cur.execute("SELECT secret_ciphertext FROM user_mfa_factors WHERE id = %s", (factor_id,))
        row = cur.fetchone()
        assert row is not None
        assert secret not in str(row["secret_ciphertext"])

    # Invalid code rejected.
    bad = client.post(
        "/auth/totp/enroll/confirm",
        json={"factor_id": factor_id, "code": "000000"},
        headers={"Authorization": f"Bearer {pre_token}"},
    )
    assert bad.status_code == 400
    assert bad.json()["detail"]["status"] == "auth/invalid-verification-code"

    step0 = int(clock.now // 30)
    code0 = compute_totp(secret, time_step=step0)
    confirm = client.post(
        "/auth/totp/enroll/confirm",
        json={"factor_id": factor_id, "code": code0},
        headers={"Authorization": f"Bearer {pre_token}"},
    )
    assert confirm.status_code == 200
    access_token = confirm.json()["accessToken"]
    refresh_token = confirm.json()["refreshToken"]

    # Pre-enrollment token was revoked when enrollment completed.
    assert client.get("/users/me", headers={"Authorization": f"Bearer {pre_token}"}).status_code == 401

    # Subsequent sign-in requires TOTP challenge.
    second = client.post("/auth/google", json={"id_token": "g-alice"})
    assert second.status_code == 200
    assert second.json()["status"] == "mfa_required"
    challenge_token = second.json()["challengeToken"]

    # Replay of same 30s time-step code is refused.
    replay = client.post(
        "/auth/totp/verify",
        json={"challenge_token": challenge_token, "code": code0},
    )
    assert replay.status_code == 400

    # Advance 30s and verify with next code.
    clock.now += 30
    code1 = compute_totp(secret, time_step=int(clock.now // 30))
    verified = client.post(
        "/auth/totp/verify",
        json={"challenge_token": challenge_token, "code": code1},
    )
    assert verified.status_code == 200
    assert verified.json()["user"]["uid"] == uid

    # Refresh token rotation works and invalidates old refresh token.
    refreshed = client.post("/auth/refresh", json={"refresh_token": refresh_token})
    assert refreshed.status_code == 200
    assert client.post("/auth/refresh", json={"refresh_token": refresh_token}).status_code == 401

    # Logout revokes the access session immediately.
    new_access = refreshed.json()["accessToken"]
    assert client.post("/auth/logout", headers={"Authorization": f"Bearer {new_access}"}).status_code == 200
    assert client.get("/users/me", headers={"Authorization": f"Bearer {new_access}"}).status_code == 401
    assert access_token != new_access


def test_sirap_rbac_saved_scenarios_downloads_and_authenticator_reset(auth_env) -> None:
    client: TestClient = auth_env["client"]
    google: FakeGoogleVerifier = auth_env["google"]
    clock: MutableClock = auth_env["clock"]
    db: Database = auth_env["db"]

    super_uid, super_token, _, _ = _enroll_user(
        client,
        google,
        clock,
        token_id="g-super",
        sub="sub-super",
        email="super@parques.gov.co",
        display_name="Super Admin",
    )
    with db.transaction() as cur:
        cur.execute(
            "UPDATE users SET role = 'super-admin', tier = 3 WHERE uid = %s",
            (super_uid,),
        )

    reg_admin_uid, reg_admin_token, _, _ = _enroll_user(
        client,
        google,
        clock,
        token_id="g-reg",
        sub="sub-reg",
        email="reg@parques.gov.co",
        display_name="Orinoquia Admin",
    )
    grant_reg = client.patch(
        f"/admin/users/{reg_admin_uid}/access",
        json={
            "role": "sirap-admin",
            "allowedSirapIds": ["orinoquia"],
            "administeredSirapIds": ["orinoquia"],
        },
        headers={"Authorization": f"Bearer {super_token}"},
    )
    assert grant_reg.status_code == 200
    assert grant_reg.json()["user"]["role"] == "sirap-admin"

    user_uid, user_token, _, user_secret = _enroll_user(
        client,
        google,
        clock,
        token_id="g-user",
        sub="sub-user",
        email="user@parques.gov.co",
        display_name="Analyst",
    )

    # Saved scenarios CRUD
    put_res = client.put(
        "/users/me/saved-scenarios/saved-scenario-sol1",
        json={
            "id": "saved-scenario-sol1",
            "solutionId": "sol1",
            "label": "Escenario Orinoquia",
            "solutionName": "Solucion 1",
        },
        headers={"Authorization": f"Bearer {user_token}"},
    )
    assert put_res.status_code == 200
    listed = client.get(
        "/users/me/saved-scenarios",
        headers={"Authorization": f"Bearer {user_token}"},
    )
    assert len(listed.json()["scenarios"]) == 1

    # Analyst cannot download Orinoquia before approval, but can download national object.
    assert (
        client.post(
            "/downloads/signed-url",
            json={"object_name": "public/national.tif"},
            headers={"Authorization": f"Bearer {user_token}"},
        ).status_code
        == 200
    )
    assert (
        client.post(
            "/downloads/signed-url",
            json={"object_name": "sirap/orinoquia/layer.tif"},
            headers={"Authorization": f"Bearer {user_token}"},
        ).status_code
        == 403
    )

    # Analyst submits SIRAP requests for both regions.
    req_res = client.post(
        "/sirap-access-requests",
        json={"sirapIds": ["orinoquia", "eje-cafetero"], "reason": "Trabajo regional"},
        headers={"Authorization": f"Bearer {user_token}"},
    )
    assert req_res.status_code == 200

    # Self-approval is blocked even for super-admin.
    client.post(
        "/sirap-access-requests",
        json={"sirapIds": ["eje-cafetero"]},
        headers={"Authorization": f"Bearer {super_token}"},
    )
    self_approve = client.post(
        f"/admin/sirap-access-requests/{super_uid}/eje-cafetero/decision",
        json={"decision": "approved"},
        headers={"Authorization": f"Bearer {super_token}"},
    )
    assert self_approve.status_code == 403
    assert self_approve.json()["detail"]["status"] == "self_approval_forbidden"

    # Regional admin for Orinoquia cannot decide Eje Cafetero.
    wrong_region = client.post(
        f"/admin/sirap-access-requests/{user_uid}/eje-cafetero/decision",
        json={"decision": "approved"},
        headers={"Authorization": f"Bearer {reg_admin_token}"},
    )
    assert wrong_region.status_code == 403

    # Regional admin approves Orinoquia.
    approve = client.post(
        f"/admin/sirap-access-requests/{user_uid}/orinoquia/decision",
        json={"decision": "approved"},
        headers={"Authorization": f"Bearer {reg_admin_token}"},
    )
    assert approve.status_code == 200
    assert approve.json()["request"]["status"] == "approved"

    # Analyst can now download Orinoquia layer, still blocked on Eje Cafetero.
    assert (
        client.post(
            "/downloads/signed-url",
            json={"object_name": "sirap/orinoquia/layer.tif"},
            headers={"Authorization": f"Bearer {user_token}"},
        ).status_code
        == 200
    )
    assert (
        client.post(
            "/downloads/signed-url",
            json={"object_name": "sirap/eje-cafetero/layer.tif"},
            headers={"Authorization": f"Bearer {user_token}"},
        ).status_code
        == 403
    )

    # Super-admin cannot reset own authenticator, can reset Analyst's authenticator.
    assert (
        client.post(
            f"/admin/users/{super_uid}/reset-authenticator",
            headers={"Authorization": f"Bearer {super_token}"},
        ).status_code
        == 403
    )
    reset_res = client.post(
        f"/admin/users/{user_uid}/reset-authenticator",
        headers={"Authorization": f"Bearer {super_token}"},
    )
    assert reset_res.status_code == 200
    assert reset_res.json()["removed_second_factor_count"] == 1

    # Analyst's active session is immediately revoked and next Google sign-in prompts new TOTP setup.
    assert client.get("/users/me", headers={"Authorization": f"Bearer {user_token}"}).status_code == 401
    clock.now += 60
    re_login = client.post("/auth/google", json={"id_token": "g-user"})
    assert re_login.status_code == 200
    assert re_login.json()["status"] == "mfa_enrollment_required"
    assert re_login.json()["authenticatorSetupRecorded"] is False
    _ = compute_totp(user_secret, time_step=int(clock.now // 30))


def test_job_queue_and_firestore_etl_on_database() -> None:
    db = Database(_postgres_test_dsn())
    _truncate_all(db)
    try:
        snapshot = {
            "users": [
                {
                    "uid": "u-super",
                    "email": "boss@parques.gov.co",
                    "displayName": "Boss",
                    "status": "active",
                    "isSuperAdmin": True,
                    "allowedSirapIds": ["caribe", "orinoquia"],
                    "administeredSirapIds": [],
                },
                {
                    "uid": "u-analyst",
                    "email": "analyst@parques.gov.co",
                    "displayName": "Analyst",
                    "status": "active",
                    "role": "sirap-user",
                    "allowedSirapIds": ["orinoquia"],
                    "administeredSirapIds": [],
                    "updatedBy": "u-super",
                },
            ],
            "sirapAccessRequests": [
                {
                    "uid": "u-analyst",
                    "email": "analyst@parques.gov.co",
                    "displayName": "Analyst",
                    "sirapId": "orinoquia",
                    "status": "approved",
                    "decidedBy": "u-super",
                }
            ],
            "savedSolutionScenarios": [
                {
                    "uid": "u-analyst",
                    "id": "saved-scenario-s1",
                    "solutionId": "s1",
                    "label": "Mi escenario",
                    "solutionName": "S1",
                }
            ],
        }
        summary = migrate_snapshot(snapshot, db)
        assert summary.users == 2
        assert summary.sirap_requests == 1
        assert summary.saved_scenarios == 1
        # Re-running ETL is idempotent.
        summary2 = migrate_snapshot(snapshot, db)
        assert summary2.users == 2

        with db.transaction() as cur:
            cur.execute("SELECT role, tier, allowed_sirap_ids FROM users WHERE uid = 'u-super'")
            row = cur.fetchone()
            assert row is not None
            assert row["role"] == "super-admin"
            assert int(row["tier"]) == 3

        queue = DetailedSpeciesJobQueue(
            db,
            lambda payload, is_cancelled: {"echo": payload["solution_id"], "cancelled": is_cancelled()},
        )
        queue.start()
        try:
            snap, coalesced = queue.enqueue({"solution_id": "sol-pg"})
            assert coalesced is False
            deadline = time.time() + 5
            while time.time() < deadline:
                current = queue.get(snap.job_id)
                if current.status == "complete":
                    assert current.result == {"echo": "sol-pg", "cancelled": False}
                    break
                time.sleep(0.05)
            else:
                pytest.fail("Timed out waiting for DetailedSpeciesJobQueue on Database")
        finally:
            queue.stop()
    finally:
        _truncate_all(db)
        db.close()
