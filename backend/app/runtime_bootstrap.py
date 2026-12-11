"""Prepare missing runtime files in the background when the container starts.

A fresh container has an empty runtime-artifacts folder. With DMT_AUTO_HYDRATE on,
startup builds whatever is missing, one subprocess per output, while the API keeps
serving /health:

1. download_catalog: the Signable File Registry (scripts.build_download_catalog)
2. national_artifact: the national runtime artifact (scripts.build_runtime_artifact)
3. sirap_<id>: each regional SIRAP kit (scripts.build_sirap_runtime_artifact)

An output that already exists is rebuilt only when it belongs to another catalog release:
a registry whose recorded release indexes do not include the configured one
($DMT_CATALOG_RELEASE_INDEX_URL), or a SIRAP kit whose release_id is not the sirap-* batch
of that index. The national artifact and the SIRAP kits are also rebuilt when they record no
counted species universe, or another one than this image pins (app.counted_species, UCS-410),
or were built from another public data host than $DMT_PUBLIC_DATA_HOST (public_data_host_stale_reason).
So a new image pointing at a new catalog release or species universe refreshes a persistent
artifact volume by itself, while the old outputs keep serving until the new ones are written.
Everything else that exists is never rebuilt. Progress is kept in memory for
/ready and copied to bootstrap-status.json in the artifact folder, because some
hosts give no log access. The status holds step names, timestamps, and single
lines with URL query strings removed: no secrets, signed URLs, or stack traces.
"""

from __future__ import annotations

import json
import logging
import os
import re
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from threading import Lock, Thread
from typing import Callable, Literal

from pydantic import BaseModel, Field

from . import counted_species
from .artifacts import forget_sirap_runtime_artifacts, reload_runtime_artifact, warmup_artifacts
from .config import SIRAP_SOLUTION_ID_PREFIXES, Settings, _env_bool

# metrics_pipeline is on sys.path once .artifacts is imported (app.solution_registry adds it).
from public_data_host import PUBLIC_DATA_HOST_ENV, VERCEL_BLOB_HOST, public_data_host  # noqa: E402

LOGGER = logging.getLogger(__name__)

AUTO_HYDRATE_ENV = "DMT_AUTO_HYDRATE"
STATUS_FILE_NAME = "bootstrap-status.json"
BACKEND_ROOT = Path(__file__).resolve().parents[1]
STATUS_FILE_WRITE_INTERVAL_SECONDS = 5.0
MAX_STATUS_LINE_CHARS = 300
# Query strings and fragments are where tokens and signatures live.
_URL_QUERY = re.compile(r"(https?://[^\s?#'\"]+)[?#][^\s'\"]*")

BootstrapState = Literal["disabled", "not_needed", "running", "succeeded", "failed"]
StepState = Literal["already_present", "skipped", "pending", "running", "succeeded", "failed"]


class BootstrapStep(BaseModel):
    name: str
    status: StepState
    detail: str | None = None
    started_at: str | None = None
    finished_at: str | None = None


class BootstrapStatus(BaseModel):
    status: BootstrapState
    step: str | None = None
    progress: str | None = None
    started_at: str | None = None
    finished_at: str | None = None
    error_summary: str | None = None
    steps: list[BootstrapStep] = Field(default_factory=list)


@dataclass(frozen=True)
class BootstrapTask:
    name: str
    output: Path | None
    command: list[str]
    skip_reason: str | None = None
    # Set when the output exists but belongs to another catalog release.
    stale_reason: str | None = None


# (command, on_line) -> (exit code, last output line)
CommandRunner = Callable[[list[str], Callable[[str], None]], tuple[int, str]]

_STATUS_LOCK = Lock()
_STATUS = BootstrapStatus(status="disabled")


def current_bootstrap_status() -> BootstrapStatus:
    with _STATUS_LOCK:
        return _STATUS.model_copy(deep=True)


def bootstrap_status_path(settings: Settings) -> Path:
    return settings.artifact_dir / STATUS_FILE_NAME


def safe_status_line(text: str) -> str:
    """One trimmed line with URL query strings removed."""
    line = " ".join(_URL_QUERY.sub(r"\1", text).split())
    if len(line) > MAX_STATUS_LINE_CHARS:
        return line[: MAX_STATUS_LINE_CHARS - 3] + "..."
    return line


def _read_json_object(path: Path) -> dict | None:
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return document if isinstance(document, dict) else None


def configured_release_index_url() -> str | None:
    try:
        from scripts.build_download_catalog import default_release_index_url

        return default_release_index_url()
    except (Exception, SystemExit):  # noqa: BLE001 - no index means nothing is stale
        return None


def recorded_release_index_urls(document: dict | None) -> list[str]:
    """The catalog release indexes a registry was built from (both registry formats)."""
    if document is None:
        return []
    recorded = document.get("releaseIndexUrls")
    if isinstance(recorded, list) and recorded:
        return [url for url in recorded if isinstance(url, str)]
    single = document.get("releaseIndexUrl")
    return [single] if isinstance(single, str) else []


def registry_stale_reason(catalog_path: Path, index_url: str | None) -> str | None:
    """Why an existing registry belongs to another release, or None. A registry that records no index is kept."""
    document = _read_json_object(catalog_path) if index_url else None
    recorded = recorded_release_index_urls(document)
    if not recorded or index_url in recorded:
        return None
    return safe_status_line(f"registry was built from {recorded[0]}; the configured index is {index_url}")


def indexed_sirap_release_id(index_url: str | None) -> str | None:
    """The sirap-* batch id of the configured index, or None when it cannot be read."""
    if not index_url:
        return None
    try:
        from scripts.build_sirap_runtime_artifact import fetch_json, sirap_release_id_from_index

        return sirap_release_id_from_index(fetch_json(index_url), index_url)
    except (Exception, SystemExit):  # noqa: BLE001 - an unreadable index leaves the kits alone
        LOGGER.warning("Could not read the SIRAP release from the catalog release index", exc_info=True)
        return None


def sirap_stale_reason(kit_manifest: Path, expected_release: Callable[[], str | None]) -> str | None:
    """Why an existing SIRAP kit belongs to another release or species universe, or lacks IUCN status, or None."""
    document = _read_json_object(kit_manifest)
    built = document.get("release_id") if document else None
    if not isinstance(built, str) or not built:
        return None
    expected = expected_release()
    if expected and expected != built:
        return f"kit was built from {built}; the catalog release index names {expected}"
    host = public_data_host_stale_reason(document)
    if host:
        return safe_status_line(f"kit {host}")
    universe = counted_species.artifact_stale_reason(document)
    if universe:
        return safe_status_line(f"kit {universe}")
    if document.get("species_bitset") and not document.get("species_metadata_lookup"):
        # Regional matrices carry no IUCN status: without the lookup, #26 is unavailable.
        return "kit records no species metadata lookup (IUCN status for threatened species)"
    return None


def configured_hydrate_manifest_url() -> str | None:
    """The catalog manifest the national artifact is built from (MANIFEST_BLOB_URL, as scripts.hydrate reads it)."""
    url = (os.environ.get("MANIFEST_BLOB_URL") or os.environ.get("DMT_MANIFEST_URL") or "").strip()
    return url or None


def recorded_hydrate_manifest_url(document: dict | None) -> str | None:
    """The catalog manifest an existing national artifact was built from, or None when it records none."""
    source = document.get("source_manifest") if document else None
    url = source.get("url") if isinstance(source, dict) else None
    return url if isinstance(url, str) and url else None


def recorded_public_data_host(document: dict | None) -> str | None:
    """The public data host an existing artifact or kit was built from, or None when it records none."""
    source = document.get("source_manifest") if document else None
    host = source.get("public_data_host") if isinstance(source, dict) else None
    return host.rstrip("/") if isinstance(host, str) and host.strip() else None


def public_data_host_stale_reason(document: dict | None) -> str | None:
    """Why an artifact or kit must be rebuilt for the configured public data host, or None.

    A raster artifact records $DMT_PUBLIC_DATA_HOST (UCS-410) and the source URLs it read from
    there, which the API downloads solution rasters from later. Rebuilt when the recorded host
    differs from the configured one, or when it records none while the host is set to something
    other than Vercel Blob: so artifacts built before the GCS switch are rebuilt once, and the
    DigitalOcean VM, which leaves the variable unset, never is. Placeholders without a reference
    raster are left alone.
    """
    if not isinstance(document, dict) or not document.get("reference_raster_path"):
        return None
    configured = public_data_host()
    recorded = recorded_public_data_host(document)
    if recorded is None:
        if not os.environ.get(PUBLIC_DATA_HOST_ENV, "").strip() or configured == VERCEL_BLOB_HOST:
            return None
        return f"records no public data host; {PUBLIC_DATA_HOST_ENV} is {configured}"
    if recorded != configured:
        return f"was built from public data host {recorded}; the configured host is {configured}"
    return None


def national_stale_reason(manifest_path: Path) -> str | None:
    """Why an existing national artifact must be rebuilt for this image, or None.

    Three causes. Its catalog manifest differs from the configured one: the artifact's
    solution raster registry would fetch the old catalog's rasters, which may be gone
    (404), failing every custom AOI request that names a national scenario. Or it was
    built from another public data host (public_data_host_stale_reason). Or its species
    universe is missing or from other pins, which leaves the custom-AOI species metrics
    unavailable.
    """
    document = _read_json_object(manifest_path)
    configured = configured_hydrate_manifest_url()
    recorded = recorded_hydrate_manifest_url(document)
    if configured and recorded and configured != recorded:
        return safe_status_line(f"national artifact was built from {recorded}; the configured manifest is {configured}")
    host = public_data_host_stale_reason(document)
    if host:
        return safe_status_line(f"national artifact {host}")
    reason = counted_species.artifact_stale_reason(document)
    return safe_status_line(f"national artifact {reason}") if reason else None


def planned_tasks(settings: Settings, catalog_path: str | None) -> list[BootstrapTask]:
    """Every output a ready container needs, in build order. The registry is first because it takes seconds."""
    from scripts.hydrate import prepend_default_args

    python = sys.executable
    index_url = configured_release_index_url()
    sirap_release: list[str | None] = []

    def expected_sirap_release() -> str | None:
        # Read once, and only when a kit exists to compare.
        if not sirap_release:
            sirap_release.append(indexed_sirap_release_id(index_url))
        return sirap_release[0]

    catalog_output = Path(catalog_path) if catalog_path else None
    tasks = [
        BootstrapTask(
            name="download_catalog",
            output=catalog_output,
            command=[python, "-m", "scripts.build_download_catalog", "--output", str(catalog_path)],
            skip_reason=None if catalog_path else "DMT_DOWNLOAD_CATALOG_PATH is not set.",
            stale_reason=registry_stale_reason(catalog_output, index_url)
            if catalog_output is not None and catalog_output.is_file()
            else None,
        ),
        BootstrapTask(
            name="national_artifact",
            output=settings.artifact_manifest_path,
            stale_reason=national_stale_reason(settings.artifact_manifest_path)
            if settings.artifact_manifest_path.is_file()
            else None,
            command=[
                python,
                "-m",
                "scripts.build_runtime_artifact",
                *prepend_default_args(["--artifact-dir", str(settings.artifact_dir)]),
            ],
        ),
    ]
    for sirap_id in dict.fromkeys(sirap_id for _, sirap_id in SIRAP_SOLUTION_ID_PREFIXES):
        kit_manifest = settings.sirap_artifact_root / sirap_id / "manifest.json"
        tasks.append(
            BootstrapTask(
                name=f"sirap_{sirap_id}",
                output=kit_manifest,
                stale_reason=sirap_stale_reason(kit_manifest, expected_sirap_release)
                if kit_manifest.is_file()
                else None,
                command=[
                    python,
                    "-m",
                    "scripts.build_sirap_runtime_artifact",
                    "--sirap-id",
                    sirap_id,
                    "--artifact-dir",
                    str(settings.sirap_artifact_root),
                ],
            )
        )
    return tasks


def task_needed(task: BootstrapTask) -> bool:
    if task.skip_reason is not None or task.output is None:
        return False
    return not task.output.is_file() or task.stale_reason is not None


def initial_steps(tasks: list[BootstrapTask]) -> list[BootstrapStep]:
    steps = []
    for task in tasks:
        if task.skip_reason is not None:
            steps.append(BootstrapStep(name=task.name, status="skipped", detail=task.skip_reason))
        elif task_needed(task):
            steps.append(BootstrapStep(name=task.name, status="pending", detail=task.stale_reason))
        else:
            steps.append(BootstrapStep(name=task.name, status="already_present"))
    return steps


def start_runtime_bootstrap(settings: Settings, catalog_path: str | None) -> Thread | None:
    """Start building missing outputs in a daemon thread. Returns None when nothing runs."""
    if not _env_bool(AUTO_HYDRATE_ENV, default=False):
        _publish(BootstrapStatus(status="disabled"), status_path=None)
        return None

    tasks = planned_tasks(settings, catalog_path)
    steps = initial_steps(tasks)
    status_path = bootstrap_status_path(settings)
    if not any(task_needed(task) for task in tasks):
        _publish(
            BootstrapStatus(status="not_needed", finished_at=_utc_now(), steps=steps),
            status_path,
        )
        return None

    # Published before the thread starts, so the first /ready already reads "running".
    _publish(BootstrapStatus(status="running", started_at=_utc_now(), steps=steps), status_path)
    thread = Thread(
        target=_bootstrap_then_warm,
        args=(settings, tasks, status_path),
        name="runtime-bootstrap",
        daemon=True,
    )
    thread.start()
    return thread


def run_bootstrap(
    tasks: list[BootstrapTask],
    status_path: Path | None,
    run_command: CommandRunner | None = None,
) -> BootstrapStatus:
    """Run every needed task in order. A failed task does not stop the ones after it."""
    runner = run_command or _run_command
    failures: list[str] = []
    for index, task in enumerate(tasks):
        if not task_needed(task):
            continue
        _update_step(index, status="running", started_at=_utc_now())
        _update(step=task.name, progress=None)
        _write_status_file(status_path)
        last_write = time.monotonic()

        def on_line(line: str) -> None:
            nonlocal last_write
            _update(progress=safe_status_line(line))
            if time.monotonic() - last_write >= STATUS_FILE_WRITE_INTERVAL_SECONDS:
                _write_status_file(status_path)
                last_write = time.monotonic()

        try:
            exit_code, last_line = runner(task.command, on_line)
        except OSError as exc:
            exit_code, last_line = 1, type(exc).__name__
        if exit_code == 0 and task.output is not None and task.output.is_file():
            _update_step(index, status="succeeded", finished_at=_utc_now())
        else:
            detail = safe_status_line(f"exit code {exit_code}: {last_line}")
            _update_step(index, status="failed", detail=detail, finished_at=_utc_now())
            failures.append(f"{task.name} {detail}")
        _write_status_file(status_path)

    _update(
        status="failed" if failures else "succeeded",
        step=None,
        finished_at=_utc_now(),
        error_summary=safe_status_line("; ".join(failures)) if failures else None,
    )
    _write_status_file(status_path)
    return current_bootstrap_status()


def _bootstrap_then_warm(settings: Settings, tasks: list[BootstrapTask], status_path: Path) -> None:
    try:
        result = run_bootstrap(tasks, status_path)
        LOGGER.info("Runtime bootstrap finished", extra={"bootstrap_status": result.status})
    except Exception as exc:
        _update(
            status="failed",
            step=None,
            finished_at=_utc_now(),
            error_summary=f"Bootstrap stopped unexpectedly ({type(exc).__name__}).",
        )
        _write_status_file(status_path)
        LOGGER.exception("Runtime bootstrap stopped unexpectedly")
    # Load the new artifacts now instead of on the next request. A request during the build may
    # have cached a SIRAP kit that was just rebuilt, so the next request loads it again.
    forget_sirap_runtime_artifacts()
    if _step_succeeded("national_artifact"):
        # A loaded national artifact otherwise stays until restart, so a stale one rebuilt in
        # place would keep serving.
        reload_runtime_artifact(settings)
    else:
        warmup_artifacts(settings)


def _step_succeeded(name: str) -> bool:
    return any(step.name == name and step.status == "succeeded" for step in current_bootstrap_status().steps)


def _run_command(command: list[str], on_line: Callable[[str], None]) -> tuple[int, str]:
    """Run a build script, copying its output to the container log line by line."""
    process = subprocess.Popen(
        command,
        cwd=BACKEND_ROOT,
        env={**os.environ, "PYTHONUNBUFFERED": "1"},
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1,
    )
    last_line = ""
    assert process.stdout is not None
    for line in process.stdout:
        print(line, end="", flush=True)
        if line.strip():
            last_line = line.strip()
            on_line(last_line)
    return process.wait(), last_line


def _publish(status: BootstrapStatus, status_path: Path | None) -> None:
    global _STATUS
    with _STATUS_LOCK:
        _STATUS = status
    _write_status_file(status_path)


def _update(**fields: object) -> None:
    global _STATUS
    with _STATUS_LOCK:
        _STATUS = _STATUS.model_copy(update=fields)


def _update_step(index: int, **fields: object) -> None:
    global _STATUS
    with _STATUS_LOCK:
        steps = list(_STATUS.steps)
        steps[index] = steps[index].model_copy(update=fields)
        _STATUS = _STATUS.model_copy(update={"steps": steps})


def _write_status_file(status_path: Path | None) -> None:
    if status_path is None:
        return
    document = current_bootstrap_status().model_dump_json(indent=1) + "\n"
    try:
        status_path.parent.mkdir(parents=True, exist_ok=True)
        # /ready readers and humans may open it mid-write, so replace it in one step.
        temporary = status_path.with_name(f".{status_path.name}.tmp")
        temporary.write_text(document, encoding="utf-8")
        os.replace(temporary, status_path)
    except OSError:
        LOGGER.warning("Could not write the bootstrap status file", exc_info=True)


def _utc_now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
