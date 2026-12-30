from __future__ import annotations

import threading
import time
from typing import Any

from fastapi import APIRouter, Header, HTTPException, Response
from pydantic import BaseModel, Field

from ..db.database import Database, DatabaseError, create_database
from ..downloads.errors import BrokerError
from ..downloads.verifier import read_bearer
from .google import GoogleOAuthIdTokenVerifier, GoogleTokenVerifier
from .service import AuthFlowService
from .settings import AuthSettings, get_auth_settings
from .status import sign_in_status
from .tokens import AuthTokenIssuer, PostgresTokenVerifier

router = APIRouter(prefix="/auth", tags=["auth"])


class GoogleSignInRequest(BaseModel):
    id_token: str = Field(..., min_length=1, max_length=8192)


class TotpEnrollStartRequest(BaseModel):
    replace: bool = False


class TotpEnrollConfirmRequest(BaseModel):
    factor_id: str | None = Field(default=None, max_length=64)
    code: str = Field(..., min_length=1, max_length=16)


class TotpChallengeVerifyRequest(BaseModel):
    challenge_token: str = Field(..., min_length=1, max_length=8192)
    code: str = Field(..., min_length=1, max_length=16)


class RefreshSessionRequest(BaseModel):
    refresh_token: str = Field(..., min_length=1, max_length=512)


_LOCK = threading.Lock()
_test_service: AuthFlowService | None = None
_test_verifier: PostgresTokenVerifier | None = None
_test_installed = False
_live_service: AuthFlowService | None = None
_live_verifier: PostgresTokenVerifier | None = None
_live_key: tuple[object, ...] | None = None


def install_test_auth_service(
    service: AuthFlowService | None,
    verifier: PostgresTokenVerifier | None = None,
) -> None:
    global _test_service, _test_verifier, _test_installed
    _test_service = service
    _test_verifier = verifier
    _test_installed = True


def reset_test_auth_service() -> None:
    global _test_service, _test_verifier, _test_installed, _live_service, _live_verifier, _live_key
    _test_service = None
    _test_verifier = None
    _test_installed = False
    _live_service = None
    _live_verifier = None
    _live_key = None


def build_auth_stack(
    db: Database,
    settings: AuthSettings,
    *,
    google_verifier: GoogleTokenVerifier | None = None,
    clock=time.time,
) -> tuple[AuthFlowService, PostgresTokenVerifier]:
    issuer = AuthTokenIssuer(settings, clock=clock)
    verifier = PostgresTokenVerifier(db, issuer, clock=clock)
    service = AuthFlowService(
        db=db,
        settings=settings,
        google_verifier=google_verifier or GoogleOAuthIdTokenVerifier(settings.google_oauth_client_ids),
        token_issuer=issuer,
        token_verifier=verifier,
        clock=clock,
    )
    return service, verifier


def _resolve_live_pair() -> tuple[AuthFlowService, PostgresTokenVerifier]:
    global _live_service, _live_verifier, _live_key
    settings = get_auth_settings()
    if not settings.is_configured():
        raise BrokerError(503, "auth_not_configured", "Authentication is not configured.")
    try:
        db = create_database()
    except DatabaseError as exc:
        raise BrokerError(503, "database_not_configured", str(exc)) from exc
    key = (
        db.dsn,
        settings.google_oauth_client_ids,
        settings.jwt_secret,
        settings.mfa_encryption_key,
        settings.jwt_issuer,
        settings.access_token_ttl_seconds,
        settings.refresh_token_ttl_seconds,
    )
    with _LOCK:
        if _live_service is not None and _live_verifier is not None and _live_key == key:
            return _live_service, _live_verifier
        service, verifier = build_auth_stack(db, settings)
        _live_service = service
        _live_verifier = verifier
        _live_key = key
        return service, verifier


def resolve_auth_service() -> AuthFlowService:
    if _test_installed:
        if _test_service is None:
            raise BrokerError(503, "auth_not_configured", "Authentication is not configured.")
        return _test_service
    return _resolve_live_pair()[0]


def resolve_token_verifier() -> PostgresTokenVerifier:
    if _test_installed:
        if _test_verifier is None:
            raise BrokerError(503, "auth_not_configured", "Authentication is not configured.")
        return _test_verifier
    return _resolve_live_pair()[1]


def _http_error(exc: BrokerError) -> HTTPException:
    retry_after = exc.retry_after_seconds or (10 if exc.status_code == 503 else None)
    headers = {"Retry-After": str(retry_after)} if retry_after is not None else None
    return HTTPException(
        status_code=exc.status_code,
        detail={"status": exc.code, "message": exc.message},
        headers=headers,
    )


@router.get("/status")
def auth_status(response: Response) -> dict[str, Any]:
    """Which sign-in settings are missing or not working. Shows setting names, never values."""
    response.headers["Cache-Control"] = "no-store"
    return sign_in_status()


@router.post("/google")
def sign_in_google(body: GoogleSignInRequest, response: Response) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    try:
        return resolve_auth_service().sign_in_with_google(body.id_token)
    except BrokerError as exc:
        raise _http_error(exc) from None


@router.post("/totp/enroll/start")
def start_totp_enrollment(
    body: TotpEnrollStartRequest,
    response: Response,
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    try:
        return resolve_auth_service().start_totp_enrollment(
            read_bearer(authorization),
            replace=body.replace,
        )
    except BrokerError as exc:
        raise _http_error(exc) from None


@router.post("/totp/enroll/confirm")
def confirm_totp_enrollment(
    body: TotpEnrollConfirmRequest,
    response: Response,
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    try:
        return resolve_auth_service().confirm_totp_enrollment(
            read_bearer(authorization),
            factor_id=body.factor_id,
            code=body.code,
        )
    except BrokerError as exc:
        raise _http_error(exc) from None


@router.post("/totp/verify")
def verify_totp_challenge(body: TotpChallengeVerifyRequest, response: Response) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    try:
        return resolve_auth_service().verify_totp_challenge(body.challenge_token, body.code)
    except BrokerError as exc:
        raise _http_error(exc) from None


@router.post("/refresh")
def refresh_session(body: RefreshSessionRequest, response: Response) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    try:
        return resolve_auth_service().refresh_session(body.refresh_token)
    except BrokerError as exc:
        raise _http_error(exc) from None


@router.post("/logout")
def logout(
    response: Response,
    authorization: str | None = Header(default=None),
) -> dict[str, str]:
    response.headers["Cache-Control"] = "no-store"
    try:
        resolve_auth_service().logout(read_bearer(authorization))
    except BrokerError as exc:
        if exc.status_code != 401:
            raise _http_error(exc) from None
    return {"status": "signed_out"}
