from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from ..downloads.errors import BrokerError

_GOOGLE_ISSUERS = {"accounts.google.com", "https://accounts.google.com"}


@dataclass(frozen=True)
class GoogleIdentity:
    sub: str
    email: str
    display_name: str
    email_verified: bool = True


class GoogleTokenVerifier(Protocol):
    def verify(self, id_token_str: str) -> GoogleIdentity: ...


class GoogleOAuthIdTokenVerifier:
    """Verifies a Google OAuth / GIS ID token directly against Google's public certificates."""

    def __init__(self, allowed_client_ids: tuple[str, ...]) -> None:
        self._allowed_client_ids = tuple(cid for cid in allowed_client_ids if cid)
        self._request: object | None = None

    def verify(self, id_token_str: str) -> GoogleIdentity:
        if not self._allowed_client_ids:
            raise BrokerError(
                503,
                "auth_not_configured",
                "Google OAuth client id is not configured.",
            )
        if not id_token_str or len(id_token_str) > 8192:
            raise BrokerError(401, "invalid_google_token", "The Google ID token is invalid.")
        try:
            from google.auth.exceptions import TransportError
            from google.auth.transport import requests as google_requests
            from google.oauth2 import id_token as google_id_token
        except ImportError as exc:
            raise BrokerError(
                503,
                "auth_not_configured",
                "Google token verification libraries are unavailable.",
            ) from exc

        if self._request is None:
            self._request = google_requests.Request()

        last_error: Exception | None = None
        claims: dict[str, object] | None = None
        for client_id in self._allowed_client_ids:
            try:
                verified = google_id_token.verify_oauth2_token(
                    id_token_str,
                    self._request,
                    audience=client_id,
                )
                if isinstance(verified, dict):
                    claims = verified
                    break
            except TransportError as exc:
                raise BrokerError(
                    503,
                    "token_certs_unavailable",
                    "Google's token certificates could not be fetched. Try again.",
                ) from exc
            except Exception as exc:
                last_error = exc

        if claims is None:
            raise BrokerError(
                401,
                "invalid_google_token",
                "The Google ID token is invalid or expired.",
            ) from last_error

        iss = claims.get("iss")
        if iss not in _GOOGLE_ISSUERS:
            raise BrokerError(401, "invalid_google_token", "Unexpected Google token issuer.")

        sub = claims.get("sub")
        email = claims.get("email")
        if not isinstance(sub, str) or not sub.strip() or not isinstance(email, str) or not email.strip():
            raise BrokerError(401, "invalid_google_token", "The Google token lacks subject or email.")

        if claims.get("email_verified") is not True:
            raise BrokerError(
                403,
                "email_not_verified",
                "Your Google email address must be verified before signing in.",
            )

        name = claims.get("name")
        display_name = name.strip() if isinstance(name, str) and name.strip() else email.strip()
        return GoogleIdentity(
            sub=sub.strip(),
            email=email.strip(),
            display_name=display_name,
            email_verified=True,
        )
