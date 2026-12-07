from __future__ import annotations

import hashlib
import secrets
import time
import uuid
from dataclasses import dataclass
from typing import Callable

import jwt

from ..db.database import Database, parse_timestamp
from ..downloads.errors import BrokerError
from ..downloads.verifier import VerifiedIdentity
from .settings import AuthSettings


@dataclass(frozen=True)
class VerifiedSessionIdentity:
    uid: str
    session_id: str
    expires_at: float
    totp: bool
    email: str


@dataclass(frozen=True)
class VerifiedChallengeToken:
    uid: str
    factor_id: str
    expires_at: float


def hash_refresh_token(refresh_token: str) -> str:
    return hashlib.sha256(refresh_token.encode("utf-8")).hexdigest()


def generate_refresh_token() -> str:
    return secrets.token_urlsafe(48)


class AuthTokenIssuer:
    """Signs and decodes application JWT access and MFA challenge tokens."""

    def __init__(self, settings: AuthSettings, clock: Callable[[], float] = time.time) -> None:
        self._settings = settings
        self._clock = clock

    def issue_access_token(
        self,
        *,
        uid: str,
        session_id: str,
        totp: bool,
        second_factor_id: str | None = None,
    ) -> tuple[str, int]:
        secret = self._require_secret()
        now = int(self._clock())
        exp = now + self._settings.access_token_ttl_seconds
        payload: dict[str, object] = {
            "iss": self._settings.jwt_issuer,
            "sub": uid,
            "sid": session_id,
            "scope": "session",
            "totp": bool(totp),
            "iat": now,
            "exp": exp,
            "jti": str(uuid.uuid4()),
        }
        if totp and second_factor_id:
            payload["sfid"] = second_factor_id
        token = jwt.encode(payload, secret, algorithm="HS256")
        return token, exp

    def issue_challenge_token(self, *, uid: str, factor_id: str) -> tuple[str, int]:
        secret = self._require_secret()
        now = int(self._clock())
        exp = now + self._settings.challenge_token_ttl_seconds
        payload = {
            "iss": self._settings.jwt_issuer,
            "sub": uid,
            "fid": factor_id,
            "scope": "mfa_challenge",
            "iat": now,
            "exp": exp,
            "jti": str(uuid.uuid4()),
        }
        token = jwt.encode(payload, secret, algorithm="HS256")
        return token, exp

    def decode_access_claims(self, token: str) -> dict[str, object]:
        return self._decode(token, expected_scope="session", required_claims=("exp", "iat", "sub", "iss", "sid", "scope"))

    def decode_challenge_token(self, token: str) -> VerifiedChallengeToken:
        claims = self._decode(
            token,
            expected_scope="mfa_challenge",
            required_claims=("exp", "iat", "sub", "iss", "fid", "scope"),
        )
        uid = claims.get("sub")
        factor_id = claims.get("fid")
        exp = claims.get("exp")
        if not isinstance(uid, str) or not isinstance(factor_id, str) or not isinstance(exp, (int, float)):
            raise BrokerError(401, "invalid_token", "The MFA challenge token is invalid.")
        return VerifiedChallengeToken(uid=uid, factor_id=factor_id, expires_at=float(exp))

    def _decode(
        self,
        token: str,
        *,
        expected_scope: str,
        required_claims: tuple[str, ...],
    ) -> dict[str, object]:
        secret = self._require_secret()
        if not token or len(token) > 8192:
            raise BrokerError(401, "invalid_token", "The access token is invalid.")
        try:
            claims = jwt.decode(
                token,
                secret,
                algorithms=["HS256"],
                issuer=self._settings.jwt_issuer,
                options={"require": list(required_claims)},
                leeway=5,
            )
        except jwt.ExpiredSignatureError:
            raise BrokerError(401, "token_expired", "This session token has expired.") from None
        except jwt.InvalidTokenError:
            raise BrokerError(401, "invalid_token", "The access token is invalid.") from None
        if not isinstance(claims, dict) or claims.get("scope") != expected_scope:
            raise BrokerError(401, "invalid_token", "The access token is invalid.")
        return claims

    def _require_secret(self) -> str:
        if not self._settings.jwt_secret:
            raise BrokerError(503, "auth_not_configured", "Authentication signing secret is not configured.")
        return self._settings.jwt_secret


class PostgresTokenVerifier:
    """Verify application JWTs and check live session + account state in PostgreSQL.

    Implements TokenVerifier (`verify(token) -> VerifiedIdentity`) so DownloadBroker
    and AuthenticatorReset work identically without Firebase.
    """

    def __init__(
        self,
        db: Database,
        issuer: AuthTokenIssuer,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._db = db
        self._issuer = issuer
        self._clock = clock

    def verify(self, token: str) -> VerifiedIdentity:
        session = self.verify_session(token)
        return VerifiedIdentity(
            uid=session.uid,
            expires_at=session.expires_at,
            totp=session.totp,
        )

    def verify_session(self, token: str) -> VerifiedSessionIdentity:
        claims = self._issuer.decode_access_claims(token)
        uid = claims.get("sub")
        session_id = claims.get("sid")
        exp = claims.get("exp")
        if (
            not isinstance(uid, str)
            or not uid
            or "/" in uid
            or len(uid) > 128
            or not isinstance(session_id, str)
            or not session_id
            or not isinstance(exp, (int, float))
        ):
            raise BrokerError(401, "invalid_token", "The access token is invalid.")

        try:
            with self._db.transaction() as cur:
                cur.execute(
                    """
                    SELECT
                        s.session_id,
                        s.uid,
                        s.totp_verified,
                        s.second_factor_id,
                        s.expires_at,
                        s.revoked_at,
                        u.email,
                        u.status AS user_status,
                        f.status AS factor_status
                    FROM user_sessions s
                    JOIN users u ON u.uid = s.uid
                    LEFT JOIN user_mfa_factors f ON f.id = s.second_factor_id
                    WHERE s.session_id = %s AND s.uid = %s
                    """,
                    (session_id, uid),
                )
                row = cur.fetchone()
        except BrokerError:
            raise
        except Exception:
            raise BrokerError(
                503,
                "session_check_failed",
                "The sign-in could not be checked. Try again.",
            ) from None

        if row is None:
            raise BrokerError(401, "invalid_token", "The access token is invalid.")
        if row["revoked_at"] is not None:
            raise BrokerError(401, "session_revoked", "This sign-in has ended. Sign in again.")
        if row["user_status"] != "active":
            raise BrokerError(401, "account_disabled", "This account is disabled.")

        expires_at = parse_timestamp(row["expires_at"])
        if expires_at is None or expires_at.timestamp() <= self._clock():
            raise BrokerError(401, "session_revoked", "This sign-in has ended. Sign in again.")

        totp_claim = bool(claims.get("totp"))
        session_totp = bool(row["totp_verified"])
        factor_active = row["factor_status"] == "active"
        totp = totp_claim and session_totp and factor_active

        return VerifiedSessionIdentity(
            uid=uid,
            session_id=session_id,
            expires_at=float(exp),
            totp=totp,
            email=str(row["email"] or ""),
        )
