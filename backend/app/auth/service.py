from __future__ import annotations

import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

from ..db.database import Database, decode_string_list, encode_string_list, format_timestamp, parse_timestamp
from ..downloads.access import read_app_role
from ..downloads.errors import BrokerError
from .google import GoogleTokenVerifier
from .settings import TOTP_LOCKOUT_SECONDS, TOTP_MAX_FAILED_ATTEMPTS, AuthSettings
from .tokens import AuthTokenIssuer, PostgresTokenVerifier, generate_refresh_token, hash_refresh_token
from .totp import (
    TOTP_ALGORITHM,
    TOTP_DIGITS,
    TOTP_DISPLAY_NAME,
    TOTP_ISSUER,
    TOTP_PERIOD_SECONDS,
    build_otpauth_uri,
    decrypt_totp_secret,
    encrypt_totp_secret,
    generate_totp_secret,
    verify_totp_code,
)


@dataclass(frozen=True)
class AuthenticatedUserView:
    uid: str
    email: str
    display_name: str
    status: str
    role: str
    tier: int
    allowed_sirap_ids: list[str]
    administered_sirap_ids: list[str]
    mfa_enrolled_at: str | None
    created_at: str | None
    updated_at: str | None

    def to_dict(self) -> dict[str, Any]:
        return {
            "uid": self.uid,
            "email": self.email,
            "displayName": self.display_name,
            "status": self.status,
            "role": self.role,
            "tier": self.tier,
            "allowedSirapIds": self.allowed_sirap_ids,
            "administeredSirapIds": self.administered_sirap_ids,
            "mfaEnrolledAt": self.mfa_enrolled_at,
            "createdAt": self.created_at,
            "updatedAt": self.updated_at,
        }


def user_view_from_row(row: dict[str, Any]) -> AuthenticatedUserView:
    allowed = decode_string_list(row.get("allowed_sirap_ids"))
    administered = decode_string_list(row.get("administered_sirap_ids"))
    role = read_app_role(row.get("role"), tuple(allowed), tuple(administered))
    tier = 3 if role == "super-admin" else 2

    def _iso(val: Any) -> str | None:
        ts = parse_timestamp(val)
        return ts.isoformat().replace("+00:00", "Z") if ts is not None else None

    return AuthenticatedUserView(
        uid=str(row["uid"]),
        email=str(row["email"]),
        display_name=str(row["display_name"]),
        status=str(row["status"]),
        role=role,
        tier=tier,
        allowed_sirap_ids=allowed,
        administered_sirap_ids=administered,
        mfa_enrolled_at=_iso(row.get("mfa_enrolled_at")),
        created_at=_iso(row.get("created_at")),
        updated_at=_iso(row.get("updated_at")),
    )


class AuthFlowService:
    """Implements Google OAuth sign-in, TOTP MFA enrollment/challenge, refresh, and logout."""

    def __init__(
        self,
        *,
        db: Database,
        settings: AuthSettings,
        google_verifier: GoogleTokenVerifier,
        token_issuer: AuthTokenIssuer,
        token_verifier: PostgresTokenVerifier,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._db = db
        self._settings = settings
        self._google_verifier = google_verifier
        self._issuer = token_issuer
        self._verifier = token_verifier
        self._clock = clock

    def _now_dt(self) -> datetime:
        return datetime.fromtimestamp(self._clock(), tz=timezone.utc)

    def sign_in_with_google(self, id_token_str: str) -> dict[str, Any]:
        google_user = self._google_verifier.verify(id_token_str)
        now = self._now_dt()
        now_db = format_timestamp(now, dialect=self._db.dialect)

        with self._db.transaction() as cur:
            cur.execute("SELECT * FROM users WHERE google_sub = %s", (google_user.sub,))
            row = cur.fetchone()
            if row is None:
                cur.execute(
                    "SELECT * FROM users WHERE lower(email) = lower(%s) ORDER BY created_at ASC FOR UPDATE",
                    (google_user.email,),
                )
                same_email = cur.fetchall()
                # An email can move to another Google account. Only the Google account ID proves
                # who this is, so an account that already has one is never opened by email.
                if any(candidate.get("google_sub") for candidate in same_email):
                    raise BrokerError(
                        403,
                        "google_account_mismatch",
                        "This email belongs to an account that uses a different Google sign-in. "
                        "Contact an administrator for help.",
                    )
                if same_email:
                    row = same_email[0]
                    cur.execute(
                        "UPDATE users SET google_sub = %s, updated_at = %s WHERE uid = %s",
                        (google_user.sub, now_db, row["uid"]),
                    )
                    cur.execute("SELECT * FROM users WHERE uid = %s", (row["uid"],))
                    row = cur.fetchone()

            if row is None:
                uid = f"g-{uuid.uuid4().hex[:24]}"
                cur.execute(
                    """
                    INSERT INTO users (
                        uid, google_sub, email, display_name, status, role, tier,
                        allowed_sirap_ids, administered_sirap_ids, created_at, updated_at
                    ) VALUES (%s, %s, %s, %s, 'active', 'user', 2, %s, %s, %s, %s)
                    """,
                    (
                        uid,
                        google_user.sub,
                        google_user.email,
                        google_user.display_name,
                        encode_string_list([], dialect=self._db.dialect),
                        encode_string_list([], dialect=self._db.dialect),
                        now_db,
                        now_db,
                    ),
                )
                cur.execute("SELECT * FROM users WHERE uid = %s", (uid,))
                row = cur.fetchone()

            assert row is not None
            if row["status"] != "active":
                raise BrokerError(
                    403,
                    "account_inactive",
                    "This Google account is not active. Contact an administrator for help.",
                )

            user_view = user_view_from_row(row)
            cur.execute(
                """
                SELECT id, display_name
                FROM user_mfa_factors
                WHERE uid = %s AND factor_type = 'totp' AND status = 'active'
                LIMIT 1
                """,
                (user_view.uid,),
            )
            active_factor = cur.fetchone()

            if active_factor is not None:
                challenge_token, challenge_exp = self._issuer.issue_challenge_token(
                    uid=user_view.uid,
                    factor_id=str(active_factor["id"]),
                )
                return {
                    "status": "mfa_required",
                    "challengeToken": challenge_token,
                    "challengeExpiresAt": challenge_exp,
                    "factorHint": {
                        "factorId": str(active_factor["id"]),
                        "displayName": str(active_factor["display_name"]),
                    },
                    "user": user_view.to_dict(),
                }

            session_id, access_token, access_exp, refresh_token = self._create_session_row(
                cur,
                uid=user_view.uid,
                totp_verified=False,
                second_factor_id=None,
                now=now,
            )
            _ = session_id
            return {
                "status": "mfa_enrollment_required",
                "accessToken": access_token,
                "expiresAt": access_exp,
                "refreshToken": refresh_token,
                "authenticatorSetupRecorded": user_view.mfa_enrolled_at is not None,
                "user": user_view.to_dict(),
            }

    def start_totp_enrollment(self, bearer_token: str, *, replace: bool = False) -> dict[str, Any]:
        identity = self._verifier.verify_session(bearer_token)
        enc_key = self._require_encryption_key()
        now = self._now_dt()
        now_db = format_timestamp(now, dialect=self._db.dialect)

        with self._db.transaction() as cur:
            cur.execute(
                """
                SELECT id FROM user_mfa_factors
                WHERE uid = %s AND factor_type = 'totp' AND status = 'active'
                LIMIT 1
                """,
                (identity.uid,),
            )
            if cur.fetchone() is not None:
                raise BrokerError(
                    409,
                    "totp/already-enrolled",
                    "This account already has an authenticator app. Continue signing in.",
                )

            cur.execute("SELECT email, display_name FROM users WHERE uid = %s", (identity.uid,))
            user_row = cur.fetchone()
            account_name = (
                str(user_row["email"] or user_row["display_name"] or identity.uid)
                if user_row
                else identity.uid
            )

            if not replace:
                cur.execute(
                    """
                    SELECT * FROM user_mfa_factors
                    WHERE uid = %s AND factor_type = 'totp' AND status = 'pending'
                    ORDER BY created_at DESC
                    LIMIT 1
                    """,
                    (identity.uid,),
                )
                pending = cur.fetchone()
                if pending is not None:
                    deadline = parse_timestamp(pending["enrollment_expires_at"])
                    if deadline is not None and deadline > now:
                        secret_key = decrypt_totp_secret(str(pending["secret_ciphertext"]), enc_key)
                        return self._enrollment_payload(
                            factor_id=str(pending["id"]),
                            account_name=account_name,
                            secret_key=secret_key,
                            deadline=deadline,
                        )

            cur.execute(
                """
                UPDATE user_mfa_factors
                SET status = 'revoked', revoked_at = %s
                WHERE uid = %s AND factor_type = 'totp' AND status = 'pending'
                """,
                (now_db, identity.uid),
            )

            factor_id = str(uuid.uuid4())
            secret_key = generate_totp_secret()
            ciphertext = encrypt_totp_secret(secret_key, enc_key)
            deadline = now + timedelta(seconds=self._settings.totp_enrollment_ttl_seconds)

            cur.execute(
                """
                INSERT INTO user_mfa_factors (
                    id, uid, factor_type, display_name, secret_ciphertext,
                    algorithm, digits, period_seconds, status, enrollment_expires_at, created_at
                ) VALUES (%s, %s, 'totp', %s, %s, %s, %s, %s, 'pending', %s, %s)
                """,
                (
                    factor_id,
                    identity.uid,
                    TOTP_DISPLAY_NAME,
                    ciphertext,
                    TOTP_ALGORITHM,
                    TOTP_DIGITS,
                    TOTP_PERIOD_SECONDS,
                    format_timestamp(deadline, dialect=self._db.dialect),
                    now_db,
                ),
            )
            return self._enrollment_payload(
                factor_id=factor_id,
                account_name=account_name,
                secret_key=secret_key,
                deadline=deadline,
            )

    def confirm_totp_enrollment(
        self,
        bearer_token: str,
        *,
        factor_id: str | None,
        code: str,
    ) -> dict[str, Any]:
        identity = self._verifier.verify_session(bearer_token)
        enc_key = self._require_encryption_key()
        now = self._now_dt()
        now_db = format_timestamp(now, dialect=self._db.dialect)

        with self._db.transaction() as cur:
            cur.execute(
                """
                SELECT id FROM user_mfa_factors
                WHERE uid = %s AND factor_type = 'totp' AND status = 'active'
                LIMIT 1
                """,
                (identity.uid,),
            )
            if cur.fetchone() is not None:
                raise BrokerError(
                    409,
                    "totp/already-enrolled",
                    "This account already has an authenticator app. Continue signing in.",
                )

            if factor_id:
                cur.execute(
                    """
                    SELECT * FROM user_mfa_factors
                    WHERE id = %s AND uid = %s AND factor_type = 'totp' AND status = 'pending'
                    """,
                    (factor_id, identity.uid),
                )
            else:
                cur.execute(
                    """
                    SELECT * FROM user_mfa_factors
                    WHERE uid = %s AND factor_type = 'totp' AND status = 'pending'
                    ORDER BY created_at DESC
                    LIMIT 1
                    """,
                    (identity.uid,),
                )
            pending = cur.fetchone()
            if pending is None:
                raise BrokerError(
                    400,
                    "totp/enrollment-expired",
                    "This authenticator setup can no longer be confirmed. Create a new QR code to replace it.",
                )
            deadline = parse_timestamp(pending["enrollment_expires_at"])
            if deadline is None or now >= deadline:
                raise BrokerError(
                    400,
                    "totp/enrollment-expired",
                    "This authenticator setup can no longer be confirmed. Create a new QR code to replace it.",
                )

            secret_key = decrypt_totp_secret(str(pending["secret_ciphertext"]), enc_key)
            matched_step = verify_totp_code(
                secret_key,
                code,
                now=now.timestamp(),
                digits=int(pending["digits"]),
                period_seconds=int(pending["period_seconds"]),
                algorithm=str(pending["algorithm"]),
            )
            if matched_step is None:
                raise BrokerError(
                    400,
                    "auth/invalid-verification-code",
                    "That code was incorrect or expired. Try the current 6-digit code.",
                )

            resolved_factor_id = str(pending["id"])
            self._record_used_step(cur, uid=identity.uid, factor_id=resolved_factor_id, step=matched_step, now_db=now_db)

            cur.execute(
                """
                UPDATE user_mfa_factors
                SET status = 'active', verified_at = %s
                WHERE id = %s
                """,
                (now_db, resolved_factor_id),
            )
            cur.execute(
                """
                UPDATE users
                SET mfa_enrolled_at = %s, updated_at = %s
                WHERE uid = %s
                """,
                (now_db, now_db, identity.uid),
            )
            cur.execute(
                """
                UPDATE user_sessions
                SET revoked_at = %s
                WHERE uid = %s AND revoked_at IS NULL
                """,
                (now_db, identity.uid),
            )

            _, access_token, access_exp, refresh_token = self._create_session_row(
                cur,
                uid=identity.uid,
                totp_verified=True,
                second_factor_id=resolved_factor_id,
                now=now,
            )
            cur.execute("SELECT * FROM users WHERE uid = %s", (identity.uid,))
            user_row = cur.fetchone()
            assert user_row is not None
            return {
                "status": "authenticated",
                "accessToken": access_token,
                "expiresAt": access_exp,
                "refreshToken": refresh_token,
                "user": user_view_from_row(user_row).to_dict(),
            }

    def verify_totp_challenge(self, challenge_token: str, code: str) -> dict[str, Any]:
        challenge = self._issuer.decode_challenge_token(challenge_token)
        enc_key = self._require_encryption_key()
        now = self._now_dt()
        now_db = format_timestamp(now, dialect=self._db.dialect)

        # A wrong code is raised after the transaction, so its count is saved, not rolled back.
        with self._db.transaction() as cur:
            cur.execute("SELECT * FROM users WHERE uid = %s", (challenge.uid,))
            user_row = cur.fetchone()
            if user_row is None or user_row["status"] != "active":
                raise BrokerError(
                    403,
                    "account_inactive",
                    "This Google account is not active. Contact an administrator for help.",
                )

            cur.execute(
                """
                SELECT * FROM user_mfa_factors
                WHERE id = %s AND uid = %s AND factor_type = 'totp' AND status = 'active'
                FOR UPDATE
                """,
                (challenge.factor_id, challenge.uid),
            )
            factor = cur.fetchone()
            if factor is None:
                raise BrokerError(
                    401,
                    "auth/missing-multi-factor-info",
                    "This sign-in challenge is no longer valid. Sign in with Google again.",
                )
            locked_until = parse_timestamp(factor["locked_until"])
            if locked_until is not None and locked_until > now:
                raise self._too_many_codes(locked_until - now)

            secret_key = decrypt_totp_secret(str(factor["secret_ciphertext"]), enc_key)
            matched_step = verify_totp_code(
                secret_key,
                code,
                now=now.timestamp(),
                digits=int(factor["digits"]),
                period_seconds=int(factor["period_seconds"]),
                algorithm=str(factor["algorithm"]),
            )
            if matched_step is None:
                rejection = self._count_wrong_code(cur, factor, now=now)
            else:
                self._record_used_step(
                    cur,
                    uid=challenge.uid,
                    factor_id=challenge.factor_id,
                    step=matched_step,
                    now_db=now_db,
                )
                cur.execute(
                    "UPDATE user_mfa_factors SET failed_attempts = 0, locked_until = NULL WHERE id = %s",
                    (challenge.factor_id,),
                )
                _, access_token, access_exp, refresh_token = self._create_session_row(
                    cur,
                    uid=challenge.uid,
                    totp_verified=True,
                    second_factor_id=challenge.factor_id,
                    now=now,
                )
                return {
                    "status": "authenticated",
                    "accessToken": access_token,
                    "expiresAt": access_exp,
                    "refreshToken": refresh_token,
                    "user": user_view_from_row(user_row).to_dict(),
                }
        raise rejection

    def _count_wrong_code(self, cur: Any, factor: dict[str, Any], *, now: datetime) -> BrokerError:
        """Save one wrong code against the authenticator and return the error to raise."""
        failed = int(factor["failed_attempts"]) + 1
        lockout = timedelta(seconds=TOTP_LOCKOUT_SECONDS)
        locked = failed >= TOTP_MAX_FAILED_ATTEMPTS
        cur.execute(
            "UPDATE user_mfa_factors SET failed_attempts = %s, locked_until = %s WHERE id = %s",
            (
                0 if locked else failed,
                format_timestamp(now + lockout, dialect=self._db.dialect) if locked else None,
                factor["id"],
            ),
        )
        if locked:
            return self._too_many_codes(lockout)
        return BrokerError(
            400,
            "auth/invalid-verification-code",
            "That code was incorrect or expired. Try the current 6-digit code.",
        )

    @staticmethod
    def _too_many_codes(wait: timedelta) -> BrokerError:
        return BrokerError(
            429,
            "auth/too-many-requests",
            "Too many incorrect codes. Wait 15 minutes, then try again.",
            retry_after_seconds=max(1, int(wait.total_seconds())),
        )

    def refresh_session(self, refresh_token: str) -> dict[str, Any]:
        if not refresh_token or len(refresh_token) > 512:
            raise BrokerError(401, "invalid_token", "The refresh token is invalid.")
        token_hash = hash_refresh_token(refresh_token.strip())
        now = self._now_dt()
        now_db = format_timestamp(now, dialect=self._db.dialect)

        with self._db.transaction() as cur:
            cur.execute(
                """
                SELECT s.*, u.status AS user_status, f.status AS factor_status
                FROM user_sessions s
                JOIN users u ON u.uid = s.uid
                LEFT JOIN user_mfa_factors f ON f.id = s.second_factor_id
                WHERE s.refresh_token_hash = %s
                """,
                (token_hash,),
            )
            session = cur.fetchone()
            if session is None:
                raise BrokerError(401, "session_revoked", "This sign-in has ended. Sign in again.")
            if session["revoked_at"] is not None or session["user_status"] != "active":
                raise BrokerError(401, "session_revoked", "This sign-in has ended. Sign in again.")
            expires_at = parse_timestamp(session["expires_at"])
            if expires_at is None or expires_at <= now:
                raise BrokerError(401, "session_revoked", "This sign-in has ended. Sign in again.")

            totp_verified = bool(session["totp_verified"])
            second_factor_id = session.get("second_factor_id")
            if totp_verified and session.get("factor_status") != "active":
                raise BrokerError(401, "session_revoked", "This sign-in has ended. Sign in again.")

            next_refresh = generate_refresh_token()
            next_hash = hash_refresh_token(next_refresh)
            next_expires = now + timedelta(seconds=self._settings.refresh_token_ttl_seconds)

            cur.execute(
                """
                UPDATE user_sessions
                SET refresh_token_hash = %s, expires_at = %s, last_used_at = %s
                WHERE session_id = %s
                """,
                (
                    next_hash,
                    format_timestamp(next_expires, dialect=self._db.dialect),
                    now_db,
                    session["session_id"],
                ),
            )
            cur.execute("SELECT * FROM users WHERE uid = %s", (session["uid"],))
            user_row = cur.fetchone()
            assert user_row is not None
            access_token, access_exp = self._issuer.issue_access_token(
                uid=str(session["uid"]),
                session_id=str(session["session_id"]),
                totp=totp_verified,
                second_factor_id=str(second_factor_id) if second_factor_id else None,
            )
            return {
                "status": "authenticated" if totp_verified else "mfa_enrollment_required",
                "accessToken": access_token,
                "expiresAt": access_exp,
                "refreshToken": next_refresh,
                "user": user_view_from_row(user_row).to_dict(),
            }

    def logout(self, bearer_token: str) -> None:
        try:
            identity = self._verifier.verify_session(bearer_token)
        except BrokerError:
            return
        now_db = format_timestamp(self._now_dt(), dialect=self._db.dialect)
        with self._db.transaction() as cur:
            cur.execute(
                """
                UPDATE user_sessions
                SET revoked_at = %s
                WHERE session_id = %s AND uid = %s AND revoked_at IS NULL
                """,
                (now_db, identity.session_id, identity.uid),
            )

    def _create_session_row(
        self,
        cur: Any,
        *,
        uid: str,
        totp_verified: bool,
        second_factor_id: str | None,
        now: datetime,
    ) -> tuple[str, str, int, str]:
        session_id = str(uuid.uuid4())
        refresh_token = generate_refresh_token()
        refresh_hash = hash_refresh_token(refresh_token)
        expires_at = now + timedelta(seconds=self._settings.refresh_token_ttl_seconds)
        now_db = format_timestamp(now, dialect=self._db.dialect)
        cur.execute(
            """
            INSERT INTO user_sessions (
                session_id, uid, refresh_token_hash, totp_verified,
                second_factor_id, auth_provider, expires_at, created_at, last_used_at
            ) VALUES (%s, %s, %s, %s, %s, 'google.com', %s, %s, %s)
            """,
            (
                session_id,
                uid,
                refresh_hash,
                totp_verified if self._db.dialect == "postgres" else (1 if totp_verified else 0),
                second_factor_id,
                format_timestamp(expires_at, dialect=self._db.dialect),
                now_db,
                now_db,
            ),
        )
        access_token, access_exp = self._issuer.issue_access_token(
            uid=uid,
            session_id=session_id,
            totp=totp_verified,
            second_factor_id=second_factor_id,
        )
        return session_id, access_token, access_exp, refresh_token

    def _record_used_step(self, cur: Any, *, uid: str, factor_id: str, step: int, now_db: Any) -> None:
        cur.execute(
            "SELECT 1 FROM totp_used_steps WHERE uid = %s AND factor_id = %s AND time_step = %s",
            (uid, factor_id, step),
        )
        if cur.fetchone() is not None:
            raise BrokerError(
                400,
                "auth/invalid-verification-code",
                "That 6-digit code was already used. Wait for the next code.",
            )
        cur.execute(
            """
            INSERT INTO totp_used_steps (uid, factor_id, time_step, used_at)
            VALUES (%s, %s, %s, %s)
            """,
            (uid, factor_id, step, now_db),
        )

    def _enrollment_payload(
        self,
        *,
        factor_id: str,
        account_name: str,
        secret_key: str,
        deadline: datetime,
    ) -> dict[str, Any]:
        return {
            "factorId": factor_id,
            "qrCodeUrl": build_otpauth_uri(account_name=account_name, secret_key=secret_key),
            "secretKey": secret_key,
            "accountName": account_name,
            "issuer": TOTP_ISSUER,
            "enrollmentCompletionDeadline": deadline.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
            "codeLength": TOTP_DIGITS,
            "codeIntervalSeconds": TOTP_PERIOD_SECONDS,
        }

    def _require_encryption_key(self) -> str:
        if not self._settings.mfa_encryption_key:
            raise BrokerError(
                503,
                "auth_not_configured",
                "MFA encryption key is not configured.",
            )
        return self._settings.mfa_encryption_key
