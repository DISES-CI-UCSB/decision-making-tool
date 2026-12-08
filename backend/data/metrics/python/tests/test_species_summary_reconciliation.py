"""Step 3 species-summary reconciliation from Calculator A sidecars.

All inputs are small synthetic fixtures written with the real Calculator A
writers (``species_goals.build_catalog`` / ``SpeciesGoalsPipeline``) and the
real pinned-metadata builder. No GeoTIFF and no network is involved anywhere.

Fixture species (national planning-unit cells: total / selected / pre / new):

    Aa one    mammals     VU  endemic  10 / 5 / 2 / 3   -> 50%
    Bb two    birds       LC           10 / 1 / 0 / 1   -> 10%
    Cc three  plants      EN            4 / 1 / 0 / 1   -> 25%
    Dd four   amphibians  CR            5 / 0 / 0 / 0   ->  0%
    Ee five   reptiles    NT           no range cells

Departments (d1, d2): A 6/5 in d1 + 4/0 in d2, B 10/1 in d2, C 4/1 in d1,
D 5/0 in d2. Expected values below are computed by hand from these numbers.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path

import numpy as np
import main as pipeline_main
import pytest
import reconcile_species_summaries as cli
from main import _species_goals_provenance, render_national_species_metric
from metric_definitions import computable_metrics, species_metric_ids
from metric_output import metric_value
from metrics_contract import (
    PROVENANCE_KEY,
    SPECIES_RECONCILIATION_KEY,
    build_metrics_provenance,
    regular_artifact_completeness_issues,
    release_gate_allows_species_derivation,
    species_summaries_pending_reconciliation,
)
from species_data import SpeciesRecord
from species_goals import (
    SpeciesGoalsPipeline,
    build_catalog,
    catalog_path,
    compact_partition_path,
    load_compact_partition,
    write_catalog,
)
from species_pinned_metadata import build_pinned_species_metadata
from species_summary_reconciliation import (
    SpeciesSummaryReconciliationError,
    accumulate_national,
    reconcile_solution_file,
    resolve_solution_coverage_filter,
)
from species_target_policy import SpeciesTargetPolicy, _dual_reference_policy

def _include_all(_scientific_name: str) -> bool:
    return True


@pytest.fixture(autouse=True)
def _stub_summary_csv_resolver(monkeypatch):
    """Stand in for main._resolve_species_coverage_filter (reads a summary CSV)."""

    calls: list[dict] = []

    def fake_resolver(solution, cache_dir, force_download):
        calls.append(
            {"solution": dict(solution), "cache_dir": cache_dir, "force": force_download}
        )
        return _include_all

    monkeypatch.setattr(pipeline_main, "_resolve_species_coverage_filter", fake_resolver)
    return calls


RECORDS = [
    SpeciesRecord("Aa one", "Mammalia", "VU", 100.0, "mammals", True, True),
    SpeciesRecord("Bb two", "Aves", "LC", 50.0, "birds", False, False),
    SpeciesRecord("Cc three", "Magnoliopsida", "EN", 80.0, "plants", True, False),
    SpeciesRecord("Dd four", "Amphibia", "CR", 10.0, "amphibians", True, False),
    SpeciesRecord("Ee five", "Squamata", "NT", 5.0, "reptiles", False, False),
]
# name -> (total, selected, pre_existing, new_prioritizr)
NATIONAL_CELLS = {
    "Aa one": (10, 5, 2, 3),
    "Bb two": (10, 1, 0, 1),
    "Cc three": (4, 1, 0, 1),
    "Dd four": (5, 0, 0, 0),
}
# name -> per-department [(total, selected, pre, new) for d1, d2]
DEPARTMENT_CELLS = {
    "Aa one": [(6, 5, 2, 3), (4, 0, 0, 0)],
    "Bb two": [(0, 0, 0, 0), (10, 1, 0, 1)],
    "Cc three": [(4, 1, 0, 1), (0, 0, 0, 0)],
    "Dd four": [(0, 0, 0, 0), (5, 0, 0, 0)],
}
DEPARTMENT_SCOPES = [["d1", "Dept One"], ["d2", "Dept Two"]]
SPECIES_IDS = set(species_metric_ids())


def _write_sidecars(root: Path, tmp: Path, solution_id: str, policy) -> None:
    catalog = build_catalog(
        RECORDS,
        provenance={
            "releaseId": "fixture-release",
            "speciesCsvSha256": "a" * 64,
            "exceptionSourceSha256": None,
            "exceptionPolicySha256": None,
            "exceptionBindingSha256": None,
            "inventory": {"catalogTotal": 5, "unavailable": 0, "zeroRange": 0},
        },
        generated_at="2026-12-01T00:00:00+00:00",
    )
    if not catalog_path(root).exists():
        write_catalog(catalog_path(root), catalog)
    provenance = _species_goals_provenance(
        release_id="fixture-release",
        species_csv_sha256="a" * 64,
        species_exception_source_sha256=None,
        species_exception_binding=None,
        alignment_provenance={"targetGridSha256": "c" * 64, "sha256": "d" * 64},
        solution_raster_sha256="e" * 64,
        target_policy=policy,
        boundary_provenance_sha256="f" * 64,
        catalog_sha256=catalog["catalogSha256"],
    )
    pipeline = SpeciesGoalsPipeline(
        catalog,
        solution_id=solution_id,
        target_policy=policy,
        provenance=provenance,
        spool_dir=tmp / "spool",
    )
    try:
        by_name = {record.scientific_name: record for record in RECORDS}
        for name, (total, selected, pre, new) in NATIONAL_CELLS.items():
            pipeline.record_national(
                by_name[name],
                float(selected),
                float(total),
                pre_existing_area_m2=float(pre),
                new_prioritizr_area_m2=float(new),
            )
        for name, scopes in DEPARTMENT_CELLS.items():
            arrays = np.asarray(scopes, dtype=np.float64).T
            pipeline.record_sub_level(
                by_name[name],
                "departments",
                arrays[1],
                arrays[0],
                pre_existing_per_boundary=arrays[2],
                new_prioritizr_per_boundary=arrays[3],
            )
        pipeline.write_partition(
            compact_partition_path(root, solution_id, "national"),
            geography_level="national",
            scope_catalog=[["colombia", "Colombia"]],
        )
        pipeline.write_partition(
            compact_partition_path(root, solution_id, "departments"),
            geography_level="departments",
            scope_catalog=DEPARTMENT_SCOPES,
        )
    finally:
        pipeline.close()


def _write_pinned(path: Path) -> Path:
    document = build_pinned_species_metadata(
        RECORDS,
        version="fixture-v1",
        source_sha256s={"species.csv": "a" * 64},
        generated_at="2026-12-01T00:00:00+00:00",
    )
    path.write_text(json.dumps(document), encoding="utf-8")
    return path


def _scope_metrics(definitions, species_status: str = "derivation_needed"):
    metrics = []
    for definition in definitions:
        if definition.metric_id in SPECIES_IDS:
            if species_status == "derivation_needed":
                metrics.append(render_national_species_metric(definition, None, None, None))
            else:
                metrics.append(
                    metric_value(definition, value=None, status=species_status, notes=None, source="n/a")
                )
        else:
            metrics.append(
                metric_value(
                    definition,
                    value=1.234567891,
                    status="ready",
                    notes="non-species fixture row",
                    source="fixture",
                    details={"untouched": [1, 2, 3]},
                )
            )
    return metrics


def _metrics_document(solution_id: str, *, national_only: bool = False) -> dict:
    definitions = computable_metrics()
    geographies = {"national": {"colombia": {"name": "Colombia", "metrics": _scope_metrics(definitions)}}}
    if not national_only:
        geographies["departments"] = {
            "d1": {"name": "Dept One", "metrics": _scope_metrics(definitions)},
            "d2": {"name": "Dept Two", "metrics": _scope_metrics(definitions)},
            # Proven-empty scope: species rows are 'empty', not owed by Step 3.
            "d3": {"name": "Dept Three", "metrics": _scope_metrics(definitions, "empty")},
        }
    provenance = build_metrics_provenance(
        "land",
        national_only=national_only,
        skip_species=True,
        species_calculator={
            "format": "species-calculator-provenance-v1",
            "speciesCalculator": "sparse",
            "speciesPass": "deferred-to-step3-reconciliation",
            "inputs": {},
        },
    )
    return {
        "solutionId": solution_id,
        "solutionRaster": {"solutionBasename": f"{solution_id}.tif", "sha256": "e" * 64},
        PROVENANCE_KEY: provenance,
        "geographies": geographies,
    }


def _setup(tmp_path: Path, solution_id: str, policy, *, national_only=False):
    root = tmp_path / "species-goals-root"
    _write_sidecars(root, tmp_path, solution_id, policy)
    pinned = _write_pinned(tmp_path / "pinned-species-metadata.json")
    metrics_dir = tmp_path / "metrics"
    path = metrics_dir / "cache" / f"{solution_id}.metrics.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    document = _metrics_document(solution_id, national_only=national_only)
    path.write_text(json.dumps(document, indent=2), encoding="utf-8")
    return root, pinned, metrics_dir, path, document


def _species_rows(document: dict, level: str, scope: str) -> dict[str, dict]:
    return {
        metric["metricId"]: metric
        for metric in document["geographies"][level][scope]["metrics"]
        if metric["metricId"] in SPECIES_IDS
    }


def _values(rows: dict[str, dict]) -> dict[str, object]:
    return {metric_id: row["value"] for metric_id, row in rows.items()}


def _outcomes(row: dict) -> list[tuple[float, int]]:
    return [
        (outcome["targetPercent"], outcome["value"])
        for outcome in row["details"]["thresholdOutcomes"]
    ]


# --------------------------------------------------------------------------
# Targeted (scalar 30%) and untargeted (dual-reference) approved expectations
# --------------------------------------------------------------------------

TARGETED_EXPECTED = {
    ("national", "colombia"): {
        "species_groups_protected": 1,  # A (50%); B 10, C 25, D 0, E no range
        "threatened_species_secured": 1,  # A
        "species_richness_mammals": 1,
        "species_richness_birds": 1,
        "species_richness_amphibians": 0,
        "species_richness_reptiles": 0,
        "species_richness_plants": 1,
        "threatened_species_count": 2,  # A, C (D has no selected cells)
        "endemic_species_count": 1,  # A
        # 3 present / 4 summary-CSV species with a range (Ee five has none),
        # never the 5-species catalog pool (UCS-410).
        "species_pct_of_national": 75.0,
    },
    ("departments", "d1"): {
        "species_groups_protected": 1,  # A 83%; C 25%
        "threatened_species_secured": 1,
        "species_richness_mammals": 1,
        "species_richness_birds": 0,
        "species_richness_amphibians": 0,
        "species_richness_reptiles": 0,
        "species_richness_plants": 1,
        "threatened_species_count": 2,
        "endemic_species_count": 1,
        "species_pct_of_national": 50.0,  # 2 / the same national total of 4
    },
    ("departments", "d2"): {
        "species_groups_protected": 0,  # A 0%, B 10%, D 0%
        "threatened_species_secured": 0,
        "species_richness_mammals": 0,
        "species_richness_birds": 1,
        "species_richness_amphibians": 0,
        "species_richness_reptiles": 0,
        "species_richness_plants": 0,
        "threatened_species_count": 0,
        "endemic_species_count": 0,
        "species_pct_of_national": 25.0,  # 1 / the same national total of 4
    },
}


def test_targeted_solution_matches_hand_computed_summaries(tmp_path):
    policy = SpeciesTargetPolicy("scalar", 30.0, {}, None)
    _, pinned, _, path, before = _setup(tmp_path, "eco30_esp30", policy)
    result = reconcile_solution_file(
        path, species_goals_root=tmp_path / "species-goals-root", pinned_metadata_path=pinned,
        coverage_species_filter=_include_all,
    )
    document = json.loads(path.read_text(encoding="utf-8"))

    assert result["targetPolicyKind"] == "scalar"
    assert result["targetPolicyVerification"] == "sha256-verified"
    assert result["patchedMetricRows"] == 30  # 10 species rows x 3 scopes
    for (level, scope), expected in TARGETED_EXPECTED.items():
        rows = _species_rows(document, level, scope)
        assert _values(rows) == pytest.approx(expected), (level, scope)
        assert {row["status"] for row in rows.values()} == {"ready"}
    national_coverage = _species_rows(document, "national", "colombia")[
        "species_groups_protected"
    ]["details"]
    # Zero-range Ee five is left out of the species total, like a summary-CSV
    # row with total range 0 km2 (UCS-410): 4 species, not 5.
    assert national_coverage["summary"] == {"metSpeciesCount": 1, "totalSpeciesCount": 4}
    # Empty-scope species rows are not touched.
    assert document["geographies"]["departments"]["d3"] == before["geographies"]["departments"]["d3"]


def test_untargeted_solution_reports_dual_reference_outcomes(tmp_path):
    policy = _dual_reference_policy()
    _, pinned, _, path, _ = _setup(tmp_path, "eco30_runap", policy)
    result = reconcile_solution_file(
        path, species_goals_root=tmp_path / "species-goals-root", pinned_metadata_path=pinned,
        coverage_species_filter=_include_all,
    )
    document = json.loads(path.read_text(encoding="utf-8"))

    assert result["targetPolicyKind"] == "dual_reference"
    assert result["targetPolicyVerification"] == "sha256-verified"
    expected_outcomes = {
        ("national", "colombia"): ([(17.0, 2), (30.0, 1)], [(17.0, 2), (30.0, 1)]),
        ("departments", "d1"): ([(17.0, 2), (30.0, 1)], [(17.0, 2), (30.0, 1)]),
        ("departments", "d2"): ([(17.0, 0), (30.0, 0)], [(17.0, 0), (30.0, 0)]),
    }
    for (level, scope), (coverage, secured) in expected_outcomes.items():
        rows = _species_rows(document, level, scope)
        assert rows["species_groups_protected"]["status"] == "partial"
        assert rows["species_groups_protected"]["value"] is None
        assert _outcomes(rows["species_groups_protected"]) == coverage
        assert _outcomes(rows["threatened_species_secured"]) == secured
        untargeted_values = {
            key: value
            for key, value in TARGETED_EXPECTED[(level, scope)].items()
            if key not in {"species_groups_protected", "threatened_species_secured"}
        }
        assert {
            key: rows[key]["value"] for key in untargeted_values
        } == pytest.approx(untargeted_values)
    stamp = document[PROVENANCE_KEY][SPECIES_RECONCILIATION_KEY]
    assert stamp["speciesTargetPolicy"]["kind"] == "dual_reference"


ESPRN_ENTRY = {
    "id": "esprn_fixture",
    "name": "esprn_fixture",
    "finderInputs": {
        "targetFeatureSet": "esp_rn",
        "structuredTargets": {
            "format": "solution-target-metadata-v1",
            "sourceEvaluation": "final_summary_csv",
            "speciesRepresentation": [],
            "espRn": [
                {"featureId": "aa_one", "targetPercent": 30},
                {"featureId": "cc_three", "targetPercent": 20},
                # Ee five has no range cells: its target never reaches a row.
                {"featureId": "ee_five", "targetPercent": 30},
            ],
        },
    },
}


def _esprn_policy():
    from species_target_policy import resolve_species_target_policy

    return resolve_species_target_policy(
        ESPRN_ENTRY, catalog_records=RECORDS, available_records=RECORDS
    )


def test_per_species_policy_resolved_from_manifest_and_hash_verified(tmp_path):
    _, pinned, _, path, _ = _setup(tmp_path, "esprn_fixture", _esprn_policy(), national_only=True)
    result = reconcile_solution_file(
        path,
        species_goals_root=tmp_path / "species-goals-root",
        pinned_metadata_path=pinned,
        solution_entry=ESPRN_ENTRY,
        coverage_species_filter=_include_all,
    )
    rows = _species_rows(json.loads(path.read_text(encoding="utf-8")), "national", "colombia")
    assert result["targetPolicyKind"] == "per_species"
    assert result["targetPolicyVerification"] == "sha256-verified"
    # Targeted species only: A 50>=30 met, C 25>=20 met; zero-range E is left
    # out of the total, as main.py's record_species_national(sp, 0, 0) does (UCS-410).
    assert rows["species_groups_protected"]["details"]["summary"] == {
        "metSpeciesCount": 2,
        "totalSpeciesCount": 2,
    }
    assert rows["threatened_species_secured"]["value"] == 2


def test_per_species_policy_without_manifest_fails_closed(tmp_path):
    _, pinned, _, path, before = _setup(tmp_path, "esprn_fixture", _esprn_policy(), national_only=True)
    with pytest.raises(SpeciesSummaryReconciliationError, match="--solution-manifest"):
        reconcile_solution_file(
            path, species_goals_root=tmp_path / "species-goals-root", pinned_metadata_path=pinned,
            coverage_species_filter=_include_all,
        )
    assert json.loads(path.read_text(encoding="utf-8")) == before


# --------------------------------------------------------------------------
# Integration: CLI over national + departments, zero GeoTIFFs
# --------------------------------------------------------------------------


def test_cli_reconciles_two_geography_levels_without_geotiffs(tmp_path, monkeypatch):
    import local_io

    def no_network(*_args, **_kwargs):
        raise AssertionError("Step 3 must not download anything")

    monkeypatch.setattr(local_io, "cached_download", no_network)
    # The summary-CSV filter is resolved through main.py's resolver; that is the
    # only place Step 3 may touch the download cache, and it is stubbed here.
    policy = SpeciesTargetPolicy("scalar", 30.0, {}, None)
    root, pinned, metrics_dir, path, before = _setup(tmp_path, "eco30_esp30", policy)
    assert not list(tmp_path.rglob("*.tif"))
    assert species_summaries_pending_reconciliation(before)
    assert not release_gate_allows_species_derivation(before)

    report = tmp_path / "report.json"
    assert (
        cli.main(
            [
                "--metrics-dir",
                str(metrics_dir),
                "--species-goals-root",
                str(root),
                "--pinned-metadata",
                str(pinned),
                "--report",
                str(report),
            ]
        )
        == 0
    )
    after = json.loads(path.read_text(encoding="utf-8"))
    assert json.loads(report.read_text(encoding="utf-8"))["failures"] == []

    for level, scopes in after["geographies"].items():
        for scope_id, scope in scopes.items():
            for old, new in zip(
                before["geographies"][level][scope_id]["metrics"],
                scope["metrics"],
                strict=True,
            ):
                if old["metricId"] not in SPECIES_IDS:
                    # Non-species rows are byte-for-byte untouched.
                    assert json.dumps(new, sort_keys=True) == json.dumps(old, sort_keys=True)
    for (level, scope), expected in TARGETED_EXPECTED.items():
        assert _values(_species_rows(after, level, scope)) == pytest.approx(expected)

    stamp = after[PROVENANCE_KEY][SPECIES_RECONCILIATION_KEY]
    assert stamp["calculator"] == "calculator-a-sparse-matrix-summary-v1"
    assert stamp["reconciledLevels"] == ["departments", "national"]
    inputs = stamp["inputs"]
    assert set(inputs["compactPartitions"]) == {"national", "departments"}
    assert set(inputs["compactPartitionFileSha256s"]) == {"national", "departments"}
    assert inputs["pinnedSpeciesMetadata"]["version"] == "fixture-v1"
    assert len(inputs["catalogFileSha256"]) == 64
    assert not species_summaries_pending_reconciliation(after)
    # Every other provenance field is preserved.
    assert {
        k: v
        for k, v in after[PROVENANCE_KEY].items()
        if k not in (SPECIES_RECONCILIATION_KEY, "speciesCompleteness")
    } == before[PROVENANCE_KEY]
    # Every level is filled, so the deferred species pass is now complete.
    assert after["speciesCompleteness"] == after[PROVENANCE_KEY]["speciesCompleteness"]
    assert after["speciesCompleteness"]["complete"] is True
    counts = after["speciesCompleteness"]
    assert counts["expected"] == counts["aligned"] == counts["processed"] == 5

    # Idempotent: a second run patches nothing and keeps the stamp.
    assert cli.main(["--metrics-dir", str(metrics_dir), "--species-goals-root", str(root), "--pinned-metadata", str(pinned)]) == 0
    assert json.loads(path.read_text(encoding="utf-8")) == after


def test_cli_skips_marine_and_refreshes_the_publish_report(tmp_path):
    """UCS-410: a full release directory also holds marine documents.

    Marine is skipped instead of failing the run, and the publish report main.py
    wrote is re-synced with the rewritten land document. Otherwise the publisher
    rejects it with "local artifact checksum differs from publish inventory".
    """

    policy = SpeciesTargetPolicy("scalar", 30.0, {}, None)
    root, pinned, metrics_dir, path, _ = _setup(tmp_path, "eco30_esp30", policy)
    marine = _metrics_document("marine_demo")
    marine[PROVENANCE_KEY]["solutionDomain"] = "marine"
    marine_path = metrics_dir / "cache" / "marine_demo.metrics.json"
    marine_path.write_text(json.dumps(marine), encoding="utf-8")
    marine_before = marine_path.read_bytes()
    stale_entry = {
        "solutionId": "eco30_esp30",
        "artifactSha256": "0" * 64,
        "nationalMetricStatusCounts": {"derivation_needed": 10},
        "speciesExpected": 0,
        "speciesAligned": 0,
        "speciesProcessed": 0,
    }
    marine_entry = {"solutionId": "marine_demo", "artifactSha256": "1" * 64}
    (metrics_dir / "publish-report.json").write_text(
        json.dumps({"entries": [stale_entry, marine_entry]}), encoding="utf-8"
    )
    report = tmp_path / "report.json"

    assert cli.main([
        "--metrics-dir", str(metrics_dir),
        "--species-goals-root", str(root),
        "--pinned-metadata", str(pinned),
        "--report", str(report),
    ]) == 0

    run = json.loads(report.read_text(encoding="utf-8"))
    assert run["failures"] == []
    assert [item["solutionId"] for item in run["skipped"]] == ["marine_demo"]
    assert run["publishReportEntriesRefreshed"] == 1
    assert marine_path.read_bytes() == marine_before
    entries = json.loads((metrics_dir / "publish-report.json").read_text(encoding="utf-8"))["entries"]
    land, sea = entries
    import hashlib
    assert land["artifactSha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
    assert "derivation_needed" not in land["nationalMetricStatusCounts"]
    assert land["speciesExpected"] == land["speciesAligned"] == land["speciesProcessed"] == 5
    assert sea == marine_entry
    # Naming a marine solution explicitly is still an error.
    assert cli.main([
        "--metrics-dir", str(metrics_dir),
        "--species-goals-root", str(root),
        "--pinned-metadata", str(pinned),
        "--solution-id", "marine_demo",
    ]) == 2


def test_partial_level_run_leaves_species_incomplete(tmp_path):
    policy = SpeciesTargetPolicy("scalar", 30.0, {}, None)
    root, pinned, metrics_dir, path, _ = _setup(tmp_path, "eco30_esp30", policy)
    assert cli.main([
        "--metrics-dir", str(metrics_dir),
        "--species-goals-root", str(root),
        "--pinned-metadata", str(pinned),
        "--geography-level", "national",
    ]) == 0
    after = json.loads(path.read_text(encoding="utf-8"))
    assert "speciesCompleteness" not in after


def test_release_gate_requires_reconciliation_for_sparse_runs(tmp_path):
    policy = SpeciesTargetPolicy("scalar", 30.0, {}, None)
    _, pinned, _, path, before = _setup(tmp_path, "eco30_esp30", policy, national_only=True)
    pending = "have not been reconciled"

    def species_issues(document):
        issues = regular_artifact_completeness_issues(
            document, national_only=True, domain="land", skip_species=False
        )
        return [
            issue
            for issue in issues
            if pending in issue or any(f"/{metric_id}" in issue for metric_id in SPECIES_IDS)
        ]

    # (a) sparse pre-reconciliation = incomplete.
    assert any(pending in issue for issue in species_issues(before))
    reconcile_solution_file(
        path, species_goals_root=tmp_path / "species-goals-root", pinned_metadata_path=pinned,
        coverage_species_filter=_include_all,
    )
    # (b) sparse post-reconciliation = species rows complete.
    assert species_issues(json.loads(path.read_text(encoding="utf-8"))) == []
    # An explicit --skip-species run (no sparse deferral) may stay derivation_needed.
    skipped = copy.deepcopy(before)
    skipped[PROVENANCE_KEY]["speciesCalculator"]["speciesPass"] = "skipped"
    assert release_gate_allows_species_derivation(skipped)


# --------------------------------------------------------------------------
# Fail-closed inputs
# --------------------------------------------------------------------------


def test_missing_compact_sidecar_fails_closed(tmp_path):
    policy = SpeciesTargetPolicy("scalar", 30.0, {}, None)
    root, pinned, _, path, before = _setup(tmp_path, "eco30_esp30", policy)
    compact_partition_path(root, "eco30_esp30", "departments").unlink()
    with pytest.raises(ValueError, match="compact sidecar is missing"):
        reconcile_solution_file(
            path,
            species_goals_root=root,
            pinned_metadata_path=pinned,
            coverage_species_filter=_include_all,
        )
    assert json.loads(path.read_text(encoding="utf-8")) == before


def test_pinned_metadata_must_match_catalog(tmp_path):
    policy = SpeciesTargetPolicy("scalar", 30.0, {}, None)
    root, _, _, path, _ = _setup(tmp_path, "eco30_esp30", policy)
    partial = build_pinned_species_metadata(
        RECORDS[:4], version="short", source_sha256s={"species.csv": "a" * 64}
    )
    pinned = tmp_path / "short.json"
    pinned.write_text(json.dumps(partial), encoding="utf-8")
    with pytest.raises(SpeciesSummaryReconciliationError, match="does not match the species-goals catalog"):
        reconcile_solution_file(
            path,
            species_goals_root=root,
            pinned_metadata_path=pinned,
            coverage_species_filter=_include_all,
        )


def test_load_compact_partition_validates_identity(tmp_path):
    policy = SpeciesTargetPolicy("scalar", 30.0, {}, None)
    root, *_ = _setup(tmp_path, "eco30_esp30", policy)
    path = compact_partition_path(root, "eco30_esp30", "national")
    assert load_compact_partition(path, expected_solution_id="eco30_esp30")["rows"]
    with pytest.raises(ValueError, match="does not match"):
        load_compact_partition(path, expected_geography_level="departments")
    tampered = json.loads(path.read_text(encoding="utf-8"))
    tampered["rows"][0][3] = 1.0
    path.write_text(json.dumps(tampered), encoding="utf-8")
    with pytest.raises(ValueError):
        load_compact_partition(path)


# --------------------------------------------------------------------------
# UCS-205 parity: the per-solution summary-CSV coverage filter
# --------------------------------------------------------------------------


def test_reconciliation_applies_the_summary_csv_coverage_filter(tmp_path):
    policy = SpeciesTargetPolicy("scalar", 30.0, {}, None)
    root, pinned, _, path, _ = _setup(tmp_path, "eco30_esp30", policy)
    reconcile_solution_file(
        path,
        species_goals_root=root,
        pinned_metadata_path=pinned,
        # Summary CSV omits Aa one (the only species meeting its 30% target).
        coverage_species_filter=lambda name: name != "Aa one",
    )
    document = json.loads(path.read_text(encoding="utf-8"))
    summary = _species_rows(document, "national", "colombia")["species_groups_protected"][
        "details"
    ]["summary"]
    # Bb, Cc, Dd: Aa one is filtered out and zero-range Ee five has no range.
    assert summary == {"metSpeciesCount": 0, "totalSpeciesCount": 3}
    # Every species number follows the summary CSV (UCS-410): Aa one (present,
    # VU, endemic, mammal) counts nowhere, and #28 divides by the 3 summary-CSV
    # species with a range (Bb, Cc, Dd), not the 5-species catalog pool.
    for level, scope, expected in (
        (
            "national",
            "colombia",
            {
                "species_richness_mammals": 0,
                "species_richness_birds": 1,
                "species_richness_plants": 1,
                "threatened_species_count": 1,
                "threatened_species_secured": 0,
                "endemic_species_count": 0,
                "species_pct_of_national": 2 / 3 * 100.0,
            },
        ),
        (
            "departments",
            "d1",
            {
                "species_richness_mammals": 0,
                "species_richness_plants": 1,
                "threatened_species_count": 1,
                "threatened_species_secured": 0,
                "endemic_species_count": 0,
                "species_pct_of_national": 1 / 3 * 100.0,
            },
        ),
    ):
        rows = _species_rows(document, level, scope)
        assert {key: rows[key]["value"] for key in expected} == pytest.approx(expected)
    pct_row = _species_rows(document, "national", "colombia")["species_pct_of_national"]
    assert "3 summary-CSV species" in pct_row["notes"]
    stamp = document[PROVENANCE_KEY][SPECIES_RECONCILIATION_KEY]
    assert stamp["nationalSpeciesTotal"] == 3
    assert stamp["poolSizes"]["totalNonFish"] == 5


def test_coverage_filter_is_a_required_argument(tmp_path):
    policy = SpeciesTargetPolicy("scalar", 30.0, {}, None)
    root, pinned, _, path, _ = _setup(tmp_path, "eco30_esp30", policy)
    with pytest.raises(TypeError, match="coverage_species_filter"):
        reconcile_solution_file(path, species_goals_root=root, pinned_metadata_path=pinned)
    with pytest.raises(TypeError, match="coverage_species_filter"):
        accumulate_national(None, {}, policy)


def test_resolver_receives_the_manifest_solution_and_cache_settings(
    tmp_path, _stub_summary_csv_resolver
):
    entry = {"id": "s1", "metadataUrl": "https://example.test/s1_summary.csv"}
    result = resolve_solution_coverage_filter("s1", entry, tmp_path, True)
    assert result is _include_all
    (call,) = _stub_summary_csv_resolver
    assert call["cache_dir"] == tmp_path and call["force"] is True
    assert call["solution"]["id"] == "s1"
    assert call["solution"]["_resolvedSummaryCsvUrl"] == "https://example.test/s1_summary.csv"
    assert "_metricsSummaryUnavailable" not in call["solution"]


def test_unresolvable_summary_marks_solution_unavailable(tmp_path, _stub_summary_csv_resolver):
    resolve_solution_coverage_filter("s1", None, tmp_path)
    (call,) = _stub_summary_csv_resolver
    assert "_resolvedSummaryCsvUrl" not in call["solution"]


def test_real_resolver_raises_without_a_summary_csv(tmp_path, monkeypatch):
    from summary_metadata import SummaryMetadataError

    monkeypatch.undo()  # drop the autouse stub: exercise main's real resolver
    with pytest.raises(SummaryMetadataError, match="no metadataUrl"):
        resolve_solution_coverage_filter("s1", None, tmp_path)
    with pytest.raises(SummaryMetadataError, match="no resolvable summary CSV"):
        resolve_solution_coverage_filter(
            "s1", {"metadataUrl": "ftp://bad.test/x.txt"}, tmp_path
        )


def test_sidecar_km2_rounding_does_not_flip_an_exactly_met_target():
    """UCS-410: Mimosa quitensis holds 68 of 400 Mesa cells, exactly 17%.

    Its 6-decimal sidecar km² (68.526315 of 403.095973) give 16.9999999%, so
    the exact ratio test called it not met although the science-team CSV says
    met. Reconciliation allows the sidecars' 1e-6 km² rounding envelope;
    main.py's default (no tolerance) keeps the exact test.
    """

    from calculators.species import _species_coverage_target_met
    from species_summary_reconciliation import SIDECAR_KM2_ROUNDING_TOLERANCE

    held, total = 68.526315, 403.095973
    assert not _species_coverage_target_met(
        selected_area_m2=held, total_area_m2=total, target_pct=17.0
    )
    assert _species_coverage_target_met(
        selected_area_m2=held,
        total_area_m2=total,
        target_pct=17.0,
        area_tolerance=SIDECAR_KM2_ROUNDING_TOLERANCE,
    )
    # One fewer cell (67/400) is a real miss and stays one.
    assert not _species_coverage_target_met(
        selected_area_m2=round(total * 67 / 400, 6),
        total_area_m2=total,
        target_pct=17.0,
        area_tolerance=SIDECAR_KM2_ROUNDING_TOLERANCE,
    )
