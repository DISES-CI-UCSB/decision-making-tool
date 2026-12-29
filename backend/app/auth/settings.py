from __future__ import annotations

import os
from dataclasses import dataclass

from ..config import _env_int

DEFAULT_ACCESS_TOKEN_TTL_SECONDS = 900
DEFAULT_REFRESH_TOKEN_TTL_SECONDS = 30 * 24 * 60 * 60
DEFAULT_CHALLENGE_TOKEN_TTL_SECONDS = 600
DEFAULT_TOTP_ENROLLMENT_TTL_SECONDS = 900
# Five wrong codes in a row lock that authenticator for 15 minutes.
TOTP_MAX_FAILED_ATTEMPTS = 5
TOTP_LOCKOUT_SECONDS = 15 * 60
DEFAULT_JWT_ISSUER = "dmt-metrics-api"


@dataclass(frozen=True)
class AuthSettings:
    google_oauth_client_ids: tuple[str, ...]
    jwt_secret: str | None
    mfa_encryption_key: str | None
    jwt_issuer: str = DEFAULT_JWT_ISSUER
    access_token_ttl_seconds: int = DEFAULT_ACCESS_TOKEN_TTL_SECONDS
    refresh_token_ttl_seconds: int = DEFAULT_REFRESH_TOKEN_TTL_SECONDS
    challenge_token_ttl_seconds: int = DEFAULT_CHALLENGE_TOKEN_TTL_SECONDS
    totp_enrollment_ttl_seconds: int = DEFAULT_TOTP_ENROLLMENT_TTL_SECONDS

    def is_configured(self) -> bool:
        return bool(self.jwt_secret and self.mfa_encryption_key)


def get_auth_settings() -> AuthSettings:
    raw_clients = os.getenv("DMT_GOOGLE_OAUTH_CLIENT_ID", "")
    client_ids = tuple(item.strip() for item in raw_clients.split(",") if item.strip())
    return AuthSettings(
        google_oauth_client_ids=client_ids,
        jwt_secret=os.getenv("DMT_AUTH_JWT_SECRET") or None,
        mfa_encryption_key=os.getenv("DMT_MFA_ENCRYPTION_KEY") or None,
        jwt_issuer=os.getenv("DMT_AUTH_JWT_ISSUER", DEFAULT_JWT_ISSUER),
        access_token_ttl_seconds=_env_int(
            "DMT_ACCESS_TOKEN_TTL_SECONDS",
            DEFAULT_ACCESS_TOKEN_TTL_SECONDS,
            minimum=60,
        ),
        refresh_token_ttl_seconds=_env_int(
            "DMT_REFRESH_TOKEN_TTL_SECONDS",
            DEFAULT_REFRESH_TOKEN_TTL_SECONDS,
            minimum=300,
        ),
        challenge_token_ttl_seconds=_env_int(
            "DMT_CHALLENGE_TOKEN_TTL_SECONDS",
            DEFAULT_CHALLENGE_TOKEN_TTL_SECONDS,
            minimum=60,
        ),
        totp_enrollment_ttl_seconds=_env_int(
            "DMT_TOTP_ENROLLMENT_TTL_SECONDS",
            DEFAULT_TOTP_ENROLLMENT_TTL_SECONDS,
            minimum=120,
        ),
    )
