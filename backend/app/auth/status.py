"""Reports whether sign-in is configured, naming what is missing and never showing a value."""

from __future__ import annotations

from typing import Any

from ..db.database import DatabaseError, create_database, resolve_database_url
from .settings import AuthSettings, get_auth_settings


def sign_in_status(settings: AuthSettings | None = None) -> dict[str, Any]:
    settings = settings or get_auth_settings()
    missing: list[str] = []
    invalid: list[str] = []
    database = "not_configured"

    if resolve_database_url() is None:
        missing.append("DATABASE_URL")
    else:
        try:
            create_database()
            database = "connected"
        except DatabaseError:
            database = "unavailable"
            invalid.append("DATABASE_URL")

    if not settings.jwt_secret:
        missing.append("DMT_AUTH_JWT_SECRET")
    elif not settings.jwt_secret_usable():
        invalid.append("DMT_AUTH_JWT_SECRET")

    if not settings.mfa_encryption_key:
        missing.append("DMT_MFA_ENCRYPTION_KEY")
    elif not settings.mfa_encryption_key_usable():
        invalid.append("DMT_MFA_ENCRYPTION_KEY")

    if not settings.google_oauth_client_ids:
        missing.append("DMT_GOOGLE_OAUTH_CLIENT_ID")

    return {
        "signInReady": not missing and not invalid,
        "database": database,
        "missingSettings": missing,
        "invalidSettings": invalid,
    }
