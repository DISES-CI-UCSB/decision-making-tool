from __future__ import annotations

import json
import logging
import os
import secrets
import time
from contextlib import asynccontextmanager
from typing import Any, Callable

from fastapi import Depends, FastAPI, Header, HTTPException, Request, Response, status
from fastapi.exception_handlers import http_exception_handler
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
import psycopg
from starlette.exceptions import HTTPException as StarletteHTTPException

from .area_profile import (
    calculate_custom_area_profile,
    species_inventory_unavailable_reason,
)
from .artifacts import (
    artifact_ready,
    get_artifact_state,
    get_runtime_artifact,
    get_runtime_artifact_for_solution,
    reset_runtime_artifact_cache,
    warmup_artifacts,
)
from .accounts.router import router as accounts_router
from .accounts.workspace_router import router as workspace_router
from .auth.router import router as auth_router
from .auth.status import sign_in_status
from .config import Settings, get_settings
from .db.database import Database, DatabaseError, create_database, resolve_database_url
from .db.local_jobs import LocalJobStore
from .downloads.router import router as downloads_router
from .downloads.settings import get_download_settings
from .runtime_bootstrap import current_bootstrap_status, start_runtime_bootstrap
from .coverage_target_validation import normalize_feature_name
from .models import (
    CustomAreaProfileRequest,
    CustomAreaProfileResponse,
    CustomPolygonOpsResponse,
    DetailedSpeciesCoverageRequest,
    DetailedSpeciesJobResponse,
    HealthResponse,
    PolygonMetricsRequest,
    PolygonMetricsResponse,
    ReadinessResponse,
    VersionResponse,
)
from .job_queue import DetailedSpeciesJobQueue, JobQueueFullError, JobSnapshot
from .metric_adapters import (
    build_full_grid_presence_raster,
    rasterize_custom_polygon_mask,
)
from .polygon_metrics import (
    PolygonMetricError,
    calculate_custom_polygon_metrics,
    validate_polygon_geometry,
)
from .rate_limit import expensive_post_rate_limit
from .security_log import (
    EVENT_OVERSIZED_POLYGON,
    emit_from_request,
    is_oversized_polygon_error,
    maybe_log_http_exception,
)
from .solution_registry import SolutionRegistryError
from .species_index import RuntimeSpeciesBitsetIndex
from .version import version_info

LOGGER = logging.getLogger(__name__)
_DETAILED_SPECIES_QUEUE: DetailedSpeciesJobQueue | None = None


def _try_load_solution_overlay(
    artifact: Any,
    solution_id: str | None,
) -> tuple[Any, str | None]:
    """Load a solution overlay, or None when it cannot be aligned to the AOI grid."""
    if not solution_id or artifact.solution_registry is None:
        return None, None
    try:
        return artifact.solution_registry.load(solution_id)
    except SolutionRegistryError as exc:
        error = str(exc)
        if error.startswith("solution_raster_grid_mismatch:") or error.startswith(
            "solution_not_registered:"
        ):
            LOGGER.warning("Skipping custom AOI solution overlay: %s", error)
            return None, None
        raise


def _load_solution_overlay(
    artifact: Any,
    solution_id: str | None,
) -> tuple[Any, str | None]:
    """Load a solution raster for custom AOI overlays.

    Grid mismatch is aligned at load time when possible. If alignment is
    still impossible, skip the overlay instead of failing the whole profile.
    """
    if not solution_id:
        return None, None
    if artifact.solution_registry is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "status": "solution_registry_required",
                "message": "The solution raster registry is unavailable.",
            },
        )
    try:
        return _try_load_solution_overlay(artifact, solution_id)
    except SolutionRegistryError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"status": "solution_unavailable", "message": str(exc)},
        ) from exc


def _http_detail(model: Any) -> dict[str, Any]:
    """JSON-safe error body. Python model_dump() keeps NaN, which Starlette rejects."""
    return json.loads(model.model_dump_json())


def _loaded_artifact_version(artifact: Any) -> str | None:
    if artifact is None:
        return None
    version = artifact.manifest.get("artifact_version")
    if version is None:
        return None
    return str(version)


def _artifact_version_conflict(
    request_version: str | None,
    loaded_version: str | None,
) -> bool:
    return bool(
        request_version
        and loaded_version is not None
        and request_version != loaded_version
    )


def _detailed_species_job_storage(settings: Settings) -> Database | LocalJobStore:
    """PostgreSQL when it works, else a local file: maps and metrics must not depend on accounts."""
    if resolve_database_url() is not None:
        try:
            return create_database()
        except DatabaseError:
            LOGGER.error(
                "PostgreSQL is unavailable. Starting without it: sign-in answers 503, "
                "and species jobs use a local file until the next restart."
            )
    return LocalJobStore(settings.custom_polygon_job_db)


def _log_sign_in_status() -> None:
    state = sign_in_status()
    if state["signInReady"]:
        LOGGER.info("Sign-in is configured.")
        return
    LOGGER.warning(
        "Sign-in is off. Missing settings: %s. Settings that do not work: %s.",
        ", ".join(state["missingSettings"]) or "none",
        ", ".join(state["invalidSettings"]) or "none",
    )


@asynccontextmanager
async def lifespan(app: FastAPI):
    global _DETAILED_SPECIES_QUEUE
    settings = get_settings()
    warmup_artifacts(settings)
    # Builds missing artifacts in a background thread, so /health answers during a long first boot.
    start_runtime_bootstrap(settings, get_download_settings().catalog_path)
    _DETAILED_SPECIES_QUEUE = DetailedSpeciesJobQueue(
        _detailed_species_job_storage(settings),
        _calculate_detailed_species_coverage,
    )
    _DETAILED_SPECIES_QUEUE.start()
    _log_sign_in_status()
    try:
        yield
    finally:
        if _DETAILED_SPECIES_QUEUE is not None:
            _DETAILED_SPECIES_QUEUE.stop()
            _DETAILED_SPECIES_QUEUE = None
        reset_runtime_artifact_cache()


app = FastAPI(
    title="DISES Decision Making Tool Metrics API",
    version="0.2.0",
    description="Backend metrics endpoints and the Blob URL Signing Service.",
    lifespan=lifespan,
)

_DEFAULT_CORS_ORIGINS = [
    "http://localhost:4200",
    "http://localhost:4300",
    "http://localhost:4301",
    "http://localhost:8080",
    "http://localhost:8084",
    "http://127.0.0.1:4200",
    "http://127.0.0.1:4300",
    "http://127.0.0.1:4301",
    "http://127.0.0.1:8080",
    "http://127.0.0.1:8084",
]


def cors_origins(extra: str | None = None) -> list[str]:
    raw = extra if extra is not None else os.getenv("DMT_CORS_ORIGINS", "")
    extras = [origin.strip() for origin in raw.split(",") if origin.strip()]
    return [*_DEFAULT_CORS_ORIGINS, *extras]


app.include_router(auth_router)
app.include_router(workspace_router)
app.include_router(downloads_router)
app.include_router(accounts_router)

app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins(),
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["*"],
)


@app.exception_handler(StarletteHTTPException)
async def security_http_exception_handler(
    request: Request,
    exc: StarletteHTTPException,
):
    maybe_log_http_exception(request, exc.status_code)
    return await http_exception_handler(request, exc)


@app.exception_handler(psycopg.OperationalError)
@app.exception_handler(DatabaseError)
async def database_unavailable(request: Request, exc: Exception) -> Response:
    LOGGER.error("PostgreSQL failed during %s: %s", request.url.path, type(exc).__name__)
    return JSONResponse(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        content={
            "detail": {
                "status": "database_unavailable",
                "message": "The account database is unavailable.",
            }
        },
        headers={"Retry-After": "10"},
    )


@app.get("/health", response_model=HealthResponse)
def health() -> HealthResponse:
    return HealthResponse(status="ok")


@app.get("/version", response_model=VersionResponse)
def version() -> VersionResponse:
    """The commit, build time, and catalog release this backend is running (no secrets)."""
    return version_info(get_settings(), get_download_settings().catalog_path)


@app.get("/ready", response_model=ReadinessResponse)
def ready() -> ReadinessResponse:
    settings = get_settings()
    state = get_artifact_state(settings)
    bootstrap = current_bootstrap_status()

    if not artifact_ready(settings, state):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=_http_detail(
                ReadinessResponse(status="not_ready", artifact_state=state, bootstrap=bootstrap)
            ),
        )

    unavailable_reason = _detailed_species_unavailable_reason()
    if unavailable_reason is not None:
        detail = _http_detail(
            ReadinessResponse(
                status="not_ready",
                artifact_state=state,
                bootstrap=bootstrap,
            )
        )
        detail["detailed_species_status"] = unavailable_reason
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=detail,
            headers={"Retry-After": "10"},
        )

    return ReadinessResponse(status="ready", artifact_state=state, bootstrap=bootstrap)


@app.post(
    "/metrics/custom-polygon",
    response_model=PolygonMetricsResponse,
    responses={
        400: {"model": PolygonMetricsResponse},
        422: {"model": PolygonMetricsResponse},
        429: {"description": "Application-layer rate limit exceeded."},
        503: {"model": PolygonMetricsResponse},
    },
    dependencies=[Depends(expensive_post_rate_limit)],
)
def custom_polygon_metrics(
    request: PolygonMetricsRequest,
    http_request: Request,
) -> PolygonMetricsResponse:
    started = time.perf_counter()
    settings = get_settings()
    state = get_artifact_state(settings)
    artifact = (
        get_runtime_artifact_for_solution(settings, request.solution_id)
        if request.solution_id
        else get_runtime_artifact(settings)
    )

    if artifact is None:
        response = PolygonMetricsResponse(
            status="artifact_required",
            message="Metric artifacts are required before custom polygon metrics can run.",
            artifact_state=state,
            requested_metrics=request.metrics,
            metadata={"request_ms": round((time.perf_counter() - started) * 1000, 3)},
        )
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=_http_detail(response),
        )

    loaded_artifact_version = _loaded_artifact_version(artifact)
    if _artifact_version_conflict(request.artifact_version, loaded_artifact_version):
        response = PolygonMetricsResponse(
            status="invalid_request",
            message=f"Requested artifact_version {request.artifact_version} is not loaded.",
            artifact_state=state,
            requested_metrics=request.metrics,
            metadata={"request_ms": round((time.perf_counter() - started) * 1000, 3)},
        )
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=_http_detail(response),
        )

    solution_raster = None
    if request.solution_id and artifact.solution_registry is not None:
        solution_raster, _ = _load_solution_overlay(artifact, request.solution_id)

    try:
        metrics, metadata = calculate_custom_polygon_metrics(
            artifact,
            request.geometry,
            request.metrics,
            solution_raster,
        )
    except PolygonMetricError as exc:
        if is_oversized_polygon_error(exc):
            emit_from_request(http_request, EVENT_OVERSIZED_POLYGON, 422)
        response = PolygonMetricsResponse(
            status="invalid_request",
            message=str(exc),
            artifact_state=state,
            requested_metrics=request.metrics,
            metadata={"request_ms": round((time.perf_counter() - started) * 1000, 3)},
        )
        raise HTTPException(status_code=422, detail=_http_detail(response))

    total_ms = round((time.perf_counter() - started) * 1000, 3)
    metadata["total_request_ms"] = total_ms
    metadata["artifact"] = state.metadata
    LOGGER.info(
        "Custom polygon metrics completed",
        extra={
            "request_ms": total_ms,
            "artifact_version": state.artifact_version,
            "matched_cell_count": metadata.get("matched_cell_count"),
        },
    )
    return PolygonMetricsResponse(
        status="ok",
        message="Custom polygon metrics calculated from the loaded runtime artifact.",
        artifact_state=state,
        requested_metrics=request.metrics,
        metrics=metrics,
        metadata=metadata,
    )


@app.post(
    "/area-profile/custom-polygon",
    response_model=CustomAreaProfileResponse,
    dependencies=[Depends(expensive_post_rate_limit)],
)
def custom_polygon_area_profile(
    request: CustomAreaProfileRequest,
    http_request: Request,
) -> CustomAreaProfileResponse:
    settings = get_settings()
    get_artifact_state(settings)
    artifact = get_runtime_artifact_for_solution(settings, request.solution_id)
    if artifact is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "status": "artifact_required",
                "message": "Runtime artifacts are required for custom area profiles.",
            },
        )
    loaded_artifact_version = artifact.manifest.get("artifact_version")
    if (
        request.artifact_version
        and loaded_artifact_version is not None
        and request.artifact_version != loaded_artifact_version
    ):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "status": "invalid_request",
                "message": (
                    f"Requested artifact_version {request.artifact_version} is not loaded."
                ),
            },
        )

    solution_raster, solution_raster_checksum = _load_solution_overlay(
        artifact,
        request.solution_id,
    )

    try:
        sections, selection, overall_status = calculate_custom_area_profile(
            artifact,
            request.geometry,
            request.sections,
            solution_raster,
            request.solution_id,
        )
    except PolygonMetricError as exc:
        if is_oversized_polygon_error(exc):
            emit_from_request(http_request, EVENT_OVERSIZED_POLYGON, 422)
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"status": "invalid_request", "message": str(exc)},
        ) from exc

    if loaded_artifact_version is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"status": "artifact_required", "message": "Artifact version is unavailable."},
        )
    return CustomAreaProfileResponse(
        status=overall_status,
        artifact_version=loaded_artifact_version,
        selection=selection,
        requested_sections=request.sections,
        sections=sections,
        solution_id=request.solution_id,
        solution_raster_checksum=solution_raster_checksum,
    )


@app.post(
    "/area-profile/custom-polygon/species-coverage/jobs",
    response_model=DetailedSpeciesJobResponse,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(expensive_post_rate_limit)],
)
def create_detailed_species_job(
    request: DetailedSpeciesCoverageRequest,
    response: Response,
    http_request: Request,
) -> DetailedSpeciesJobResponse:
    if request.geometry is not None:
        try:
            validate_polygon_geometry(request.geometry)
        except PolygonMetricError as exc:
            if is_oversized_polygon_error(exc):
                emit_from_request(http_request, EVENT_OVERSIZED_POLYGON, 422)
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail={"status": "invalid_request", "message": str(exc)},
            ) from exc
    queue = _require_detailed_species_queue()
    settings = get_settings()
    artifact = get_runtime_artifact_for_solution(settings, request.solution_id)
    loaded_artifact_version = _loaded_artifact_version(artifact)
    if artifact is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "status": "species_index_required",
                "message": "The detailed species index is unavailable.",
            },
        )
    species_unavailable = species_inventory_unavailable_reason(artifact)
    if species_unavailable is not None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "status": species_unavailable,
                "message": (
                    "Detailed species coverage is unavailable for this regional scenario."
                ),
            },
        )
    if not isinstance(artifact.species_index, RuntimeSpeciesBitsetIndex):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "status": "species_index_required",
                "message": "The detailed species index is unavailable.",
            },
        )
    if _artifact_version_conflict(request.artifact_version, loaded_artifact_version):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "status": "invalid_request",
                "message": "The requested artifact version is not loaded.",
            },
        )
    if (
        artifact.solution_registry is None
        or request.solution_id not in artifact.solution_registry.entries
    ):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "status": "solution_unavailable",
                "message": "The requested solution is not registered.",
            },
        )
    # Grid mismatch is aligned at load time when possible. If it still cannot
    # be loaded, enqueue anyway so range-in-AOI can be computed without overlay.
    if loaded_artifact_version is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "status": "artifact_required",
                "message": "Artifact version is unavailable.",
            },
        )

    payload = {
        "geometry": request.geometry,
        "solution_id": request.solution_id,
        "artifact_version": loaded_artifact_version,
        "coverage_scope": request.coverage_scope,
    }
    try:
        snapshot, coalesced = queue.enqueue(payload)
    except JobQueueFullError as exc:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail={
                "status": "temporarily_overloaded",
                "message": "Detailed species processing is at capacity.",
            },
            headers={"Retry-After": "10"},
        ) from exc
    except (psycopg.OperationalError, DatabaseError) as exc:
        raise _detailed_species_unavailable_exception(
            "queue_storage_unavailable"
        ) from exc
    if snapshot.status == "complete":
        response.status_code = status.HTTP_200_OK
    return _job_response(snapshot, coalesced=coalesced)


@app.get(
    "/area-profile/custom-polygon/species-coverage/jobs/{job_id}",
    response_model=DetailedSpeciesJobResponse,
)
def get_detailed_species_job(job_id: str) -> DetailedSpeciesJobResponse:
    try:
        snapshot = _require_detailed_species_queue().get(job_id)
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND) from exc
    except (psycopg.OperationalError, DatabaseError) as exc:
        raise _detailed_species_unavailable_exception(
            "queue_storage_unavailable"
        ) from exc
    return _job_response(snapshot)


@app.delete(
    "/area-profile/custom-polygon/species-coverage/jobs/{job_id}",
    response_model=DetailedSpeciesJobResponse,
)
def cancel_detailed_species_job(job_id: str) -> DetailedSpeciesJobResponse:
    try:
        snapshot = _require_detailed_species_queue().cancel(job_id)
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND) from exc
    except (psycopg.OperationalError, DatabaseError) as exc:
        raise _detailed_species_unavailable_exception(
            "queue_storage_unavailable"
        ) from exc
    return _job_response(snapshot)


@app.get(
    "/ops/custom-polygon",
    response_model=CustomPolygonOpsResponse,
    include_in_schema=False,
)
def custom_polygon_ops(
    ops_token: str | None = Header(default=None, alias="X-DMT-Ops-Token"),
) -> CustomPolygonOpsResponse:
    expected_token = get_settings().ops_token
    if (
        expected_token is None
        or ops_token is None
        or not secrets.compare_digest(ops_token, expected_token)
    ):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND)
    try:
        metrics = _require_detailed_species_queue().metrics()
    except (psycopg.OperationalError, DatabaseError) as exc:
        raise _detailed_species_unavailable_exception(
            "queue_storage_unavailable"
        ) from exc
    return CustomPolygonOpsResponse(**metrics)


def _require_detailed_species_queue() -> DetailedSpeciesJobQueue:
    if _DETAILED_SPECIES_QUEUE is None:
        raise _detailed_species_unavailable_exception("worker_unavailable")
    unavailable_reason = _DETAILED_SPECIES_QUEUE.unavailable_reason()
    if unavailable_reason is not None:
        raise _detailed_species_unavailable_exception(unavailable_reason)
    return _DETAILED_SPECIES_QUEUE


def _detailed_species_unavailable_reason() -> str | None:
    if _DETAILED_SPECIES_QUEUE is None:
        return "worker_unavailable"
    return _DETAILED_SPECIES_QUEUE.unavailable_reason()


def _detailed_species_unavailable_exception(reason: str) -> HTTPException:
    message = (
        "Detailed species queue storage is temporarily unavailable."
        if reason == "queue_storage_unavailable"
        else "The detailed species worker is unavailable."
    )
    return HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail={"status": reason, "message": message},
        headers={"Retry-After": "10"},
    )


def _calculate_detailed_species_coverage(
    payload: dict[str, Any],
    is_cancelled: Callable[[], bool],
) -> dict[str, Any]:
    settings = get_settings()
    solution_id = str(payload["solution_id"])
    artifact = get_runtime_artifact_for_solution(settings, solution_id)
    loaded_artifact_version = _loaded_artifact_version(artifact)
    if artifact is None or not isinstance(
        artifact.species_index,
        RuntimeSpeciesBitsetIndex,
    ):
        raise RuntimeError("species_index_required")
    if payload.get("artifact_version") != loaded_artifact_version:
        raise RuntimeError("artifact_version_changed")
    if artifact.reference_raster_path is None:
        raise RuntimeError("reference_raster_required")
    if artifact.solution_registry is None:
        raise RuntimeError("solution_registry_required")

    try:
        solution_raster, solution_checksum = _try_load_solution_overlay(
            artifact, solution_id
        )
    except SolutionRegistryError as exc:
        raise RuntimeError(str(exc)) from exc
    if payload.get("coverage_scope") == "full-grid":
        aoi_raster, polygon_mask = build_full_grid_presence_raster(
            artifact.reference_raster_path,
        )
    else:
        geometry = payload.get("geometry")
        if not isinstance(geometry, dict):
            raise RuntimeError("polygon_geometry_required")
        aoi_raster, polygon_mask = rasterize_custom_polygon_mask(
            artifact.reference_raster_path,
            geometry,
        )
    target_for_species: Callable[[str], float | None] | None = None
    if artifact.mesa_coverage is not None:
        species_targets = (
            artifact.mesa_coverage.species_targets_by_normalized_name(
                solution_id,
                is_cancelled=is_cancelled,
            )
        )

        def lookup_species_target(scientific_name: str) -> float | None:
            return species_targets.get(normalize_feature_name(scientific_name))

        target_for_species = lookup_species_target
    records = artifact.species_index.detailed_coverage_records(
        aoi_raster,
        solution_raster,
        is_cancelled,
        target_for_species=target_for_species,
        aoi_presence_mask=polygon_mask,
    )
    if loaded_artifact_version is None:
        raise RuntimeError("artifact_version_required")
    return {
        "artifact_version": loaded_artifact_version,
        "solution_id": solution_id,
        "solution_raster_checksum": solution_checksum,
        "records": [record.__dict__ for record in records],
    }


def _job_response(
    snapshot: JobSnapshot,
    *,
    coalesced: bool = False,
) -> DetailedSpeciesJobResponse:
    return DetailedSpeciesJobResponse(
        job_id=snapshot.job_id,
        status=snapshot.status,
        queue_position=snapshot.queue_position,
        estimated_wait_seconds=snapshot.estimated_wait_seconds,
        compute_ms=snapshot.compute_ms,
        result=snapshot.result,
        error_code=snapshot.error_code,
        coalesced=coalesced,
    )
