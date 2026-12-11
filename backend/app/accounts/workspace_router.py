from __future__ import annotations

import threading
from typing import Any

from fastapi import APIRouter, Header, HTTPException, Response
from pydantic import BaseModel, Field

from ..auth.router import resolve_token_verifier
from ..db.database import DatabaseError, create_database
from ..downloads.errors import BrokerError
from ..downloads.router import active_broker
from ..downloads.verifier import read_bearer
from .workspace_service import WorkspaceAccountService

router = APIRouter(tags=["accounts"])


class SavedScenarioPutRequest(BaseModel):
    id: str = Field(..., min_length=1, max_length=128)
    solutionId: str = Field(..., min_length=1, max_length=128)
    label: str = Field(..., min_length=1, max_length=80)
    solutionName: str = Field(..., min_length=1, max_length=255)
    updatedAt: str | None = Field(default=None, max_length=64)


class SirapAccessRequestCreate(BaseModel):
    sirapIds: list[str] = Field(..., min_length=1, max_length=6)
    reason: str | None = Field(default=None, max_length=2000)


class SuperAdminAccessPatchRequest(BaseModel):
    role: str = Field(..., min_length=1, max_length=32)
    allowedSirapIds: list[str] = Field(default_factory=list)
    administeredSirapIds: list[str] = Field(default_factory=list)


class RegionalAccessPatchRequest(BaseModel):
    allowedSirapIds: list[str] = Field(default_factory=list)


class SirapDecisionRequest(BaseModel):
    decision: str = Field(..., min_length=1, max_length=16)


_LOCK = threading.Lock()
_test_service: WorkspaceAccountService | None = None
_test_installed = False
_live_service: WorkspaceAccountService | None = None
_live_key: tuple[object, ...] | None = None


def install_test_workspace_service(service: WorkspaceAccountService | None) -> None:
    global _test_service, _test_installed
    _test_service = service
    _test_installed = True


def reset_test_workspace_service() -> None:
    global _test_service, _test_installed, _live_service, _live_key
    _test_service = None
    _test_installed = False
    _live_service = None
    _live_key = None


def resolve_workspace_service() -> WorkspaceAccountService:
    global _live_service, _live_key
    if _test_installed:
        if _test_service is None:
            raise BrokerError(503, "database_not_configured", "Account database is not configured.")
        return _test_service
    try:
        db = create_database()
        verifier = resolve_token_verifier()
    except DatabaseError as exc:
        raise BrokerError(503, "database_not_configured", str(exc)) from exc
    key = (db.dsn, id(verifier))
    with _LOCK:
        if _live_service is not None and _live_key == key:
            return _live_service
        _live_service = WorkspaceAccountService(db=db, verifier=verifier)
        _live_key = key
        return _live_service


def _http_error(exc: BrokerError) -> HTTPException:
    headers = {"Retry-After": "10"} if exc.status_code == 503 else None
    return HTTPException(
        status_code=exc.status_code,
        detail={"status": exc.code, "message": exc.message},
        headers=headers,
    )


@router.get("/users/me")
def get_me(
    response: Response,
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    try:
        return resolve_workspace_service().get_me(read_bearer(authorization))
    except BrokerError as exc:
        raise _http_error(exc) from None


@router.get("/users/me/saved-scenarios")
def list_saved_scenarios(
    response: Response,
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    try:
        scenarios = resolve_workspace_service().list_saved_scenarios(read_bearer(authorization))
        return {"scenarios": scenarios}
    except BrokerError as exc:
        raise _http_error(exc) from None


@router.put("/users/me/saved-scenarios/{scenario_id}")
def put_saved_scenario(
    scenario_id: str,
    body: SavedScenarioPutRequest,
    response: Response,
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    if body.id != scenario_id:
        raise HTTPException(
            status_code=422,
            detail={"status": "invalid_scenario", "message": "Scenario id mismatch."},
        )
    try:
        return resolve_workspace_service().upsert_saved_scenario(
            read_bearer(authorization),
            scenario_id=scenario_id,
            solution_id=body.solutionId,
            label=body.label,
            solution_name=body.solutionName,
            updated_at=body.updatedAt,
        )
    except BrokerError as exc:
        raise _http_error(exc) from None


@router.delete("/users/me/saved-scenarios/{scenario_id}")
def delete_saved_scenario(
    scenario_id: str,
    response: Response,
    authorization: str | None = Header(default=None),
) -> dict[str, str]:
    response.headers["Cache-Control"] = "no-store"
    try:
        resolve_workspace_service().delete_saved_scenario(read_bearer(authorization), scenario_id)
        return {"status": "deleted"}
    except BrokerError as exc:
        raise _http_error(exc) from None


@router.get("/sirap-access-requests/me")
def list_own_sirap_requests(
    response: Response,
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    try:
        return {"requests": resolve_workspace_service().list_own_sirap_requests(read_bearer(authorization))}
    except BrokerError as exc:
        raise _http_error(exc) from None


@router.post("/sirap-access-requests")
def create_own_sirap_requests(
    body: SirapAccessRequestCreate,
    response: Response,
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    try:
        requests = resolve_workspace_service().submit_own_sirap_requests(
            read_bearer(authorization),
            sirap_ids=body.sirapIds,
            reason=body.reason,
        )
        return {"requests": requests}
    except BrokerError as exc:
        raise _http_error(exc) from None


@router.get("/admin/users")
def admin_list_users(
    response: Response,
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    try:
        return {"users": resolve_workspace_service().list_active_users_for_admin(read_bearer(authorization))}
    except BrokerError as exc:
        raise _http_error(exc) from None


def _invalidate_broker_principal(uid: str) -> None:
    broker = active_broker()
    if broker is not None and hasattr(broker, "forget_principal"):
        broker.forget_principal(uid)


@router.patch("/admin/users/{uid}/access")
def admin_update_user_access(
    uid: str,
    body: SuperAdminAccessPatchRequest,
    response: Response,
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    try:
        user = resolve_workspace_service().update_user_access_super_admin(
            read_bearer(authorization),
            uid,
            role=body.role,
            allowed_sirap_ids=body.allowedSirapIds,
            administered_sirap_ids=body.administeredSirapIds,
        )
        _invalidate_broker_principal(uid)
        return {"user": user}
    except BrokerError as exc:
        raise _http_error(exc) from None


@router.patch("/admin/users/{uid}/regional-access")
def admin_update_regional_access(
    uid: str,
    body: RegionalAccessPatchRequest,
    response: Response,
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    try:
        user = resolve_workspace_service().update_regional_user_access(
            read_bearer(authorization),
            uid,
            allowed_sirap_ids=body.allowedSirapIds,
        )
        _invalidate_broker_principal(uid)
        return {"user": user}
    except BrokerError as exc:
        raise _http_error(exc) from None


@router.get("/admin/sirap-access-requests")
def admin_list_sirap_requests(
    response: Response,
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    try:
        return {"requests": resolve_workspace_service().list_sirap_requests_for_admin(read_bearer(authorization))}
    except BrokerError as exc:
        raise _http_error(exc) from None


@router.post("/admin/sirap-access-requests/{uid}/{sirap_id}/decision")
def admin_decide_sirap_request(
    uid: str,
    sirap_id: str,
    body: SirapDecisionRequest,
    response: Response,
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    try:
        record = resolve_workspace_service().decide_sirap_request(
            read_bearer(authorization),
            target_uid=uid,
            sirap_id=sirap_id,
            decision=body.decision,
        )
        _invalidate_broker_principal(uid)
        return {"request": record}
    except BrokerError as exc:
        raise _http_error(exc) from None


@router.post("/admin/users/{uid}/sirap-access/{sirap_id}/revoke")
def admin_revoke_sirap_access(
    uid: str,
    sirap_id: str,
    response: Response,
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    try:
        user = resolve_workspace_service().revoke_user_sirap_access(
            read_bearer(authorization),
            target_uid=uid,
            sirap_id=sirap_id,
        )
        _invalidate_broker_principal(uid)
        return {"user": user}
    except BrokerError as exc:
        raise _http_error(exc) from None
