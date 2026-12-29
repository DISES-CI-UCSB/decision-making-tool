"""Sign-in, authenticator, revoke, and migration rules that keep one person out of another's account."""

from __future__ import annotations

import pytest

from app.auth.google import GoogleIdentity
from app.auth.totp import compute_totp
from app.db.database import Database
from scripts.migrate_firestore_to_postgres import migrate_snapshot
from tests.test_postgres_auth_and_workspace import (
    _enroll_user,
    _postgres_test_dsn,
    _truncate_all,
    auth_env,  # noqa: F401  (pytest fixture)
)


def _bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _enroll(env, name: str) -> tuple[str, str, str]:
    uid, access, _, secret = _enroll_user(
        env["client"],
        env["google"],
        env["clock"],
        token_id=f"g-{name}",
        sub=f"sub-{name}",
        email=f"{name}@parques.gov.co",
        display_name=name.title(),
    )
    return uid, access, secret


def _challenge(env, name: str) -> str:
    body = env["client"].post("/auth/google", json={"id_token": f"g-{name}"}).json()
    assert body["status"] == "mfa_required"
    return body["challengeToken"]


def _verify(env, challenge: str, code: str):
    return env["client"].post("/auth/totp/verify", json={"challenge_token": challenge, "code": code})


def _wrong_code(env, secret: str) -> str:
    step = int(env["clock"].now // 30)
    valid = {compute_totp(secret, time_step=step + offset) for offset in range(-6, 7)}
    return next(code for code in (f"{n:06d}" for n in range(100)) if code not in valid)


def _right_code(env, secret: str) -> str:
    return compute_totp(secret, time_step=int(env["clock"].now // 30))


# --- Google account linking -------------------------------------------------


def test_same_email_from_another_google_account_is_refused(auth_env) -> None:  # noqa: F811
    _enroll(auth_env, "alice")
    auth_env["google"].tokens["g-other"] = GoogleIdentity(
        sub="sub-someone-else", email="Alice@parques.gov.co", display_name="Not Alice"
    )

    refused = auth_env["client"].post("/auth/google", json={"id_token": "g-other"})

    assert refused.status_code == 403
    assert refused.json()["detail"]["status"] == "google_account_mismatch"
    with auth_env["db"].transaction() as cur:
        cur.execute("SELECT google_sub FROM users")
        assert [row["google_sub"] for row in cur.fetchall()] == ["sub-alice"]


def test_migrated_account_links_to_the_first_google_account_only(auth_env) -> None:  # noqa: F811
    migrate_snapshot(
        {"users": [{"uid": "u-old", "email": "bea@parques.gov.co", "displayName": "Bea", "status": "active"}]},
        auth_env["db"],
    )
    google, client = auth_env["google"], auth_env["client"]
    google.tokens["g-bea"] = GoogleIdentity(sub="sub-bea", email="bea@parques.gov.co", display_name="Bea")
    google.tokens["g-late"] = GoogleIdentity(sub="sub-late", email="bea@parques.gov.co", display_name="Late")

    linked = client.post("/auth/google", json={"id_token": "g-bea"})
    assert linked.status_code == 200
    assert linked.json()["user"]["uid"] == "u-old"
    assert client.post("/auth/google", json={"id_token": "g-late"}).status_code == 403


# --- Authenticator guesses --------------------------------------------------


def test_wrong_codes_lock_the_authenticator_across_new_challenges(auth_env) -> None:  # noqa: F811
    # Token expiry is checked against real time, so the test clock starts behind it.
    auth_env["clock"].now -= 300
    _, _, secret = _enroll(auth_env, "alice")
    auth_env["clock"].now += 60
    wrong = _wrong_code(auth_env, secret)

    # A fresh challenge for every guess must not reset the count.
    statuses = [_verify(auth_env, _challenge(auth_env, "alice"), wrong).status_code for _ in range(5)]
    assert statuses == [400, 400, 400, 400, 429]

    locked = _verify(auth_env, _challenge(auth_env, "alice"), _right_code(auth_env, secret))
    assert locked.status_code == 429
    assert locked.json()["detail"]["status"] == "auth/too-many-requests"
    assert 0 < int(locked.headers["Retry-After"]) <= 900

    with auth_env["db"].transaction() as cur:
        cur.execute("UPDATE user_mfa_factors SET locked_until = locked_until - interval '16 minutes'")
    assert _verify(auth_env, _challenge(auth_env, "alice"), _right_code(auth_env, secret)).status_code == 200


def test_a_correct_code_clears_earlier_wrong_codes(auth_env) -> None:  # noqa: F811
    auth_env["clock"].now -= 300
    _, _, secret = _enroll(auth_env, "alice")
    for _ in range(2):
        auth_env["clock"].now += 60
        wrong = _wrong_code(auth_env, secret)
        challenge = _challenge(auth_env, "alice")
        assert [_verify(auth_env, challenge, wrong).status_code for _ in range(4)] == [400] * 4
        assert _verify(auth_env, challenge, _right_code(auth_env, secret)).status_code == 200


# --- Regional revoke --------------------------------------------------------


@pytest.fixture()
def regional(auth_env):  # noqa: F811
    db: Database = auth_env["db"]
    super_uid, super_token, _ = _enroll(auth_env, "super")
    admin_uid, admin_token, _ = _enroll(auth_env, "regional")
    member_uid, _, _ = _enroll(auth_env, "member")
    outsider_uid, _, _ = _enroll(auth_env, "outsider")
    with db.transaction() as cur:
        cur.execute("UPDATE users SET role = 'super-admin', tier = 3, allowed_sirap_ids = '{orinoquia}' WHERE uid = %s", (super_uid,))
        cur.execute(
            "UPDATE users SET role = 'sirap-admin', allowed_sirap_ids = '{orinoquia}', "
            "administered_sirap_ids = '{orinoquia}' WHERE uid = %s",
            (admin_uid,),
        )
        cur.execute(
            "UPDATE users SET role = 'sirap-user', allowed_sirap_ids = '{orinoquia,eje-cafetero}' WHERE uid = %s",
            (member_uid,),
        )

    def revoke(token: str, uid: str):
        return auth_env["client"].post(f"/admin/users/{uid}/sirap-access/orinoquia/revoke", headers=_bearer(token))

    return {
        "db": db,
        "revoke": revoke,
        "admin": admin_token,
        "super_token": super_token,
        "super": super_uid,
        "member": member_uid,
        "outsider": outsider_uid,
    }


def test_regional_admin_cannot_read_people_outside_the_region_through_revoke(regional) -> None:
    unknown = regional["revoke"](regional["admin"], "g-does-not-exist")
    assert unknown.status_code == 404
    for uid in (regional["outsider"], regional["super"]):
        res = regional["revoke"](regional["admin"], uid)
        assert res.status_code == 404
        assert res.json() == unknown.json()
    with regional["db"].transaction() as cur:
        cur.execute("SELECT updated_by FROM users WHERE uid = ANY(%s)", ([regional["outsider"], regional["super"]],))
        assert [row["updated_by"] for row in cur.fetchall()] == [None, None]


def test_revoke_removes_one_region_and_returns_no_account_record(regional) -> None:
    res = regional["revoke"](regional["admin"], regional["member"])
    assert res.status_code == 200
    assert res.json() == {"uid": regional["member"], "sirapId": "orinoquia", "status": "revoked"}
    with regional["db"].transaction() as cur:
        cur.execute("SELECT allowed_sirap_ids FROM users WHERE uid = %s", (regional["member"],))
        assert cur.fetchone()["allowed_sirap_ids"] == ["eje-cafetero"]


# --- Firestore migration ----------------------------------------------------


def test_migration_activates_only_accounts_that_were_active() -> None:
    db = Database(_postgres_test_dsn())
    _truncate_all(db)
    try:
        statuses = {"u-active": "active", "u-denied": "denied", "u-pending": "pending", "u-missing": None}
        summary = migrate_snapshot(
            {"users": [{"uid": uid, "email": f"{uid}@x.co", "status": status} for uid, status in statuses.items()]},
            db,
        )
        with db.transaction() as cur:
            cur.execute("SELECT uid, status FROM users")
            migrated = {row["uid"]: row["status"] for row in cur.fetchall()}
        assert migrated == {
            "u-active": "active",
            "u-denied": "denied",
            "u-pending": "denied",
            "u-missing": "denied",
        }
        assert summary.inactive_users == 3
    finally:
        _truncate_all(db)
        db.close()
