"""National-only calculator-A rebuild invoke-path guards."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

BUILD_SCRIPT = Path(__file__).resolve().parents[1] / "run_species_goals_full_build.py"
REQUIRED = [
    "--output-root",
    "--cache-dir",
    "--release-cache",
    "--goals-dir",
    "--species-csv",
    "--species-exception",
    "--solution-catalog",
]


def _full_build():
    spec = importlib.util.spec_from_file_location(
        "run_species_goals_full_build", BUILD_SCRIPT
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _required_paths(tmp_path: Path) -> list[str]:
    argv: list[str] = []
    for flag in REQUIRED:
        argv.extend([flag, str(tmp_path / flag.removeprefix("--"))])
    return argv


def test_skip_published_fingerprint_requires_flag_and_known_inventory(monkeypatch):
    module = _full_build()
    local = {"availableExpected": 8300, "excluded": 0}
    published = {"availableExpected": 8298, "excluded": 2}
    assert (
        module._skip_published_target_policy_fingerprint(
            local_provenance=local,
            published_provenance=published,
            national_only=False,
        )
        is False
    )
    monkeypatch.setenv("METRICS_SPECIES_GOALS_SKIP_PUBLISHED_FINGERPRINT", "1")
    assert (
        module._skip_published_target_policy_fingerprint(
            local_provenance=local,
            published_provenance=published,
            national_only=False,
        )
        is True
    )
    assert (
        module._skip_published_target_policy_fingerprint(
            local_provenance=local,
            published_provenance=published,
            national_only=True,
        )
        is True
    )
    assert (
        module._skip_published_target_policy_fingerprint(
            local_provenance=local,
            published_provenance={"availableExpected": 8290, "excluded": 10},
            national_only=False,
        )
        is False
    )


SOLUTION_ID = "eco17_estr17_esprep17_runap_iheh2022"


def _write_local_inputs(
    tmp_path: Path, *, structured_targets, alignment_sha: str = "a" * 64
) -> tuple[Path, Path]:
    goals_dir = tmp_path / "goals"
    release_cache = tmp_path / "release-cache"
    goals_path = goals_dir / "cache" / f"{SOLUTION_ID}.goals.json"
    goals_path.parent.mkdir(parents=True)
    release_cache.mkdir()
    goals_path.write_text(
        json.dumps(
            {
                "solutionId": SOLUTION_ID,
                "targetContext": {
                    "targetFeatureSet": "species",
                    "finderTargetPercent": 17,
                    "structuredTargets": structured_targets,
                },
            }
        ),
        encoding="utf-8",
    )
    (release_cache / f"{SOLUTION_ID}.metrics.json").write_text(
        json.dumps(
            {"metricsProvenance": {"inputAlignment": {"sha256": alignment_sha}}}
        ),
        encoding="utf-8",
    )
    return goals_dir, release_cache


def _stub_policy(monkeypatch, module):
    seen = {}

    def fake(solution, **_kwargs):
        seen["solution"] = solution
        return SimpleNamespace(provenance={"availableExpected": 8300, "excluded": 0})

    monkeypatch.setattr(module, "resolve_species_target_policy", fake)
    return seen


def test_target_policy_reads_local_goals_and_step1_alignment_without_network(
    monkeypatch, tmp_path: Path
):
    module = _full_build()
    goals_dir, release_cache = _write_local_inputs(
        tmp_path, structured_targets={"sourceEvaluation": "final_summary_csv"}
    )
    seen = _stub_policy(monkeypatch, module)

    def no_network(*_args, **_kwargs):
        raise AssertionError("target policy must not touch published releases")

    monkeypatch.setattr(module, "cached_download", no_network)
    monkeypatch.setattr(module, "_published_document", no_network)
    solution, policy, alignment = module._target_policy(
        SOLUTION_ID, goals_dir, release_cache, [], []
    )
    assert alignment == "a" * 64
    assert policy.provenance == {"availableExpected": 8300, "excluded": 0}
    assert solution["finderInputs"]["structuredTargets"] == {
        "sourceEvaluation": "final_summary_csv"
    }
    assert seen["solution"] is solution


def test_target_policy_errors_clearly_when_local_goals_missing(
    monkeypatch, tmp_path: Path
):
    module = _full_build()
    _stub_policy(monkeypatch, module)
    (tmp_path / "release-cache").mkdir()
    with pytest.raises(ValueError, match="local goals missing.*conservation_goals"):
        module._target_policy(
            SOLUTION_ID, tmp_path / "goals", tmp_path / "release-cache", [], []
        )


def test_target_policy_errors_when_goals_lack_structured_targets(
    monkeypatch, tmp_path: Path
):
    module = _full_build()
    goals_dir, release_cache = _write_local_inputs(tmp_path, structured_targets=None)
    _stub_policy(monkeypatch, module)
    with pytest.raises(ValueError, match="structured targets are missing"):
        module._target_policy(SOLUTION_ID, goals_dir, release_cache, [], [])


def test_target_policy_errors_when_step1_metrics_missing_or_unpinned(
    monkeypatch, tmp_path: Path
):
    module = _full_build()
    goals_dir, release_cache = _write_local_inputs(
        tmp_path, structured_targets={"sourceEvaluation": "final_summary_csv"}
    )
    _stub_policy(monkeypatch, module)
    (release_cache / f"{SOLUTION_ID}.metrics.json").write_text(
        json.dumps({"metricsProvenance": {}}), encoding="utf-8"
    )
    with pytest.raises(ValueError, match="input alignment provenance is invalid"):
        module._target_policy(SOLUTION_ID, goals_dir, release_cache, [], [])
    (release_cache / f"{SOLUTION_ID}.metrics.json").unlink()
    with pytest.raises(ValueError, match="step-1 metrics missing"):
        module._target_policy(SOLUTION_ID, goals_dir, release_cache, [], [])


def test_parse_args_requires_goals_dir(tmp_path: Path):
    module = _full_build()
    required = _required_paths(tmp_path)
    assert module._parse_args(required).goals_dir == tmp_path / "goals-dir"
    without = [a for i, a in enumerate(required) if required[max(i - 1, 0)] != "--goals-dir" and a != "--goals-dir"]
    with pytest.raises(SystemExit):
        module._parse_args(without)


def test_national_only_active_levels_skip_aoi_partitions(monkeypatch):
    module = _full_build()
    monkeypatch.setenv("METRICS_SPECIES_GOALS_NATIONAL_ONLY", "1")
    assert module._active_geography_levels() == ("national",)
    monkeypatch.setenv("METRICS_SPECIES_GOALS_NATIONAL_ONLY", "0")
    assert module._active_geography_levels() == module.GEOGRAPHY_LEVELS


def test_worker_count_defaults_and_allows_one_to_eight_workers():
    module = _full_build()
    assert module._resolve_worker_count(national_only=True, requested=None) == 6
    assert module._resolve_worker_count(national_only=True, requested=6) == 6
    assert module._resolve_worker_count(national_only=False, requested=None) == 3
    assert module._resolve_worker_count(national_only=False, requested=6) == 6
    for national_only in (True, False):
        with pytest.raises(ValueError, match="between 1 and 8"):
            module._resolve_worker_count(national_only=national_only, requested=9)
        with pytest.raises(ValueError, match="between 1 and 8"):
            module._resolve_worker_count(national_only=national_only, requested=0)


def test_parse_args_accepts_one_to_eight_workers_and_rejects_nine(tmp_path: Path):
    module = _full_build()
    required = _required_paths(tmp_path)
    parsed = module._parse_args([*required, "--national-only", "--workers", "6"])
    assert parsed.national_only is True
    assert parsed.workers == 6
    assert module._parse_args([*required, "--workers", "6"]).workers == 6
    with pytest.raises(SystemExit):
        module._parse_args([*required, "--workers", "9"])


def test_smsp_paths_reject_split_plant_and_stub_amphibian_cache(
    tmp_path: Path, monkeypatch
):
    module = _full_build()
    cache = tmp_path / "species"
    cache.mkdir()
    for stem in ("amphibians", "birds", "mammals", "plants", "plants-1", "reptiles"):
        (cache / f"{stem}.smtx.gz").write_bytes(b"x")
    monkeypatch.setattr(module, "DEFAULT_SMSP_DIR", cache)
    with pytest.raises(ValueError, match="species-goals-calculator-a"):
        module._species_goals_matrix_paths()


def test_full_geo_worker_scores_from_smsp_without_maxent_tiffs():
    module = _full_build()
    source = Path(module.__file__).read_text(encoding="utf-8")
    assert "record_species_goals_from_smsp(" in source
    assert "_process_species_for_solution(" not in source
    assert "require MAXENT TIFFs" in source


def test_smsp_paths_accept_calculator_a_stems(tmp_path: Path, monkeypatch):
    module = _full_build()
    cache = tmp_path / "species-goals-calculator-a"
    cache.mkdir()
    for stem in ("amphibians", "birds", "mammals", "plants", "reptiles"):
        (cache / f"{stem}.smtx.gz").write_bytes(b"x")
    monkeypatch.setattr(module, "DEFAULT_SMSP_DIR", cache)
    paths = module._species_goals_matrix_paths()
    assert [path.name.removesuffix(".smtx.gz") for path in paths] == [
        "amphibians",
        "birds",
        "mammals",
        "plants",
        "reptiles",
    ]


def test_parity_release_defaults_to_source_release(monkeypatch) -> None:
    monkeypatch.setenv("METRICS_SPECIES_GOALS_SOURCE_RELEASE_ID", "catalog-v3-7-0")
    monkeypatch.delenv("METRICS_SPECIES_GOALS_PARITY_RELEASE_ID", raising=False)
    module = _full_build()

    assert module._solution_url({"solutionBasename": "A.tif"}).endswith(
        "/releases/catalog-v3-7-0/solutions/land/A.tif"
    )
    assert "/releases/catalog-v3-7-0/regular/compact/" in module._published_metrics_url("a")


def test_parity_release_can_differ_from_source_release(monkeypatch) -> None:
    monkeypatch.setenv("METRICS_SPECIES_GOALS_SOURCE_RELEASE_ID", "catalog-v3-7-0")
    monkeypatch.setenv("METRICS_SPECIES_GOALS_PARITY_RELEASE_ID", "catalog-v3-7-1")
    module = _full_build()

    assert "/releases/catalog-v3-7-0/solutions/land/" in module._solution_url(
        {"solutionBasename": "A.tif"}
    )
    assert "/releases/catalog-v3-7-1/regular/compact/" in module._published_metrics_url("a")
