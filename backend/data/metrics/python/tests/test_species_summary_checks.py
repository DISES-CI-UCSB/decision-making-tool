"""Tests for the post-run species summary sanity checks (check_species_summaries.py)."""

from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

import pytest

PYTHON_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PYTHON_DIR / "metrics_pipeline"))
sys.path.insert(0, str(PYTHON_DIR))

import check_species_summaries  # noqa: E402
from species_summary_checks import check_document, check_paths  # noqa: E402

POOLS = {
    "totalNonFish": 1000,
    "threatenedTotal": 100,
    "byBucket": {"mammals": 100, "birds": 200, "amphibians": 50, "reptiles": 50, "plants": 600},
}


def _rows(
    *,
    mammals=10,
    birds=20,
    amphibians=5,
    reptiles=5,
    plants=60,
    threatened=8,
    endemic=4,
    secured=3,
    pct=10.0,
    met=40,
    evaluated=100,
    status="ready",
):
    def row(metric_id, value):
        return {"metricId": metric_id, "value": value, "status": status}

    groups = row("species_groups_protected", met)
    groups["details"] = {"summary": {"metSpeciesCount": met, "totalSpeciesCount": evaluated}}
    return [
        groups,
        row("threatened_species_secured", secured),
        row("species_richness_mammals", mammals),
        row("species_richness_birds", birds),
        row("species_richness_amphibians", amphibians),
        row("species_richness_reptiles", reptiles),
        row("species_richness_plants", plants),
        row("threatened_species_count", threatened),
        row("endemic_species_count", endemic),
        row("species_pct_of_national", pct),
        {"metricId": "some_other_metric", "value": 1.0, "status": "ready"},
    ]


def _document(national=None, department=None, *, pools=POOLS, domain="land"):
    provenance = {"solutionDomain": domain, "generationConfig": {}}
    if pools is not None:
        provenance["speciesSummaryReconciliation"] = {"poolSizes": pools}
    return {
        "solutionId": "sol-a",
        "metricsProvenance": provenance,
        "geographies": {
            "national": {"colombia": {"metrics": national if national is not None else _rows()}},
            "departments": {
                "05": {
                    "metrics": department
                    if department is not None
                    else _rows(mammals=2, birds=5, amphibians=1, reptiles=1, plants=10,
                               threatened=2, endemic=1, secured=1, pct=2.0, met=8, evaluated=20)
                }
            },
        },
    }


def test_consistent_document_passes():
    result = check_document(_document())
    assert result.ok, result.issues
    assert result.scopes_checked == 2


@pytest.mark.parametrize(
    ("national_overrides", "expected"),
    [
        ({"status": "derivation_needed"}, "has status 'derivation_needed'"),
        ({"mammals": 101}, "exceeds its mammals pool"),
        ({"threatened": 101, "secured": 0}, "exceeds the threatened pool"),
        ({"mammals": -1}, "not a non-negative whole count"),
        ({"birds": 2.5}, "not a non-negative whole count"),
        ({"pct": 120.0}, "outside 0-100"),
        ({"pct": 0.0}, "is 0 but richness counts sum"),
        ({"pct": 5.0}, "fewer than the sum of richness counts"),
        ({"secured": 9}, "exceeds threatened_species_count"),
        ({"met": 101}, "more than the 100 evaluated"),
        (
            {"mammals": 0, "birds": 0, "amphibians": 0, "reptiles": 0, "plants": 0,
             "threatened": 0, "endemic": 0, "secured": 0, "pct": 0.0, "met": 0},
            "no species present in any group",
        ),
    ],
)
def test_implausible_national_values_fail(national_overrides, expected):
    # Keep the department scope a valid subset so only the national defect fires.
    department = _rows(mammals=0, birds=0, amphibians=0, reptiles=0, plants=0,
                       threatened=0, endemic=0, secured=0, pct=0.0, met=0, evaluated=0)
    result = check_document(_document(_rows(**national_overrides), department))
    assert not result.ok
    assert any(expected in issue for issue in result.issues), result.issues


def test_sub_geography_cannot_exceed_national():
    department = _rows(mammals=11, birds=5, amphibians=1, reptiles=1, plants=10,
                       threatened=2, endemic=1, secured=1, pct=2.9, met=8, evaluated=20)
    result = check_document(_document(department=department))
    assert any(
        issue.startswith("departments/05: species_richness_mammals=11 exceeds the national")
        for issue in result.issues
    ), result.issues


def test_missing_species_row_fails():
    national = [row for row in _rows() if row["metricId"] != "endemic_species_count"]
    result = check_document(_document(national))
    assert any("endemic_species_count is missing" in issue for issue in result.issues)


def test_empty_scope_is_not_checked():
    department = [
        {"metricId": row["metricId"], "value": None, "status": "empty"} for row in _rows()
    ]
    assert check_document(_document(department=department)).ok


def test_pool_checks_skip_without_reconciliation_stamp():
    # A repair-tool or SIRAP document has no step 3 pool sizes; value checks
    # that need pools are skipped, the rest still run.
    result = check_document(_document(_rows(mammals=150, pct=50.0), pools=None))
    assert result.ok, result.issues
    result = check_document(_document(_rows(secured=9), pools=None))
    assert any("exceeds threatened_species_count" in issue for issue in result.issues)


def test_marine_and_unfilled_skip_species_documents_are_skipped():
    assert check_document(_document(domain="marine")).skipped

    unfilled = _document(_rows(status="derivation_needed"), _rows(status="derivation_needed"))
    unfilled["metricsProvenance"]["generationConfig"]["speciesSkipped"] = True
    result = check_document(unfilled)
    assert result.skipped and "skip-species" in result.skipped


def test_sparse_run_before_step3_fails_instead_of_skipping():
    # main.py's sparse default also sets speciesSkipped, but step 3 owes the
    # values: an unreconciled sparse document is a failure, not a skip.
    pending = _document(_rows(status="derivation_needed"), _rows(status="derivation_needed"), pools=None)
    provenance = pending["metricsProvenance"]
    provenance["generationConfig"]["speciesSkipped"] = True
    provenance["speciesCalculator"] = {"speciesPass": "deferred-to-step3-reconciliation"}
    result = check_document(pending)
    assert result.skipped is None
    assert any("derivation_needed" in issue for issue in result.issues)


def test_filled_skip_species_document_is_still_checked():
    filled = _document(_rows(secured=9))
    filled["metricsProvenance"]["generationConfig"]["speciesSkipped"] = True
    result = check_document(filled)
    assert result.skipped is None
    assert not result.ok


def test_cli_reports_failures_and_ignores_non_metrics_json(tmp_path: Path, capsys):
    good = _document()
    bad = copy.deepcopy(good)
    bad["solutionId"] = "sol-bad"
    bad["geographies"]["national"]["colombia"]["metrics"] = _rows(secured=9)
    (tmp_path / "good.metrics.json").write_text(json.dumps(good), encoding="utf-8")
    (tmp_path / "bad.metrics.json").write_text(json.dumps(bad), encoding="utf-8")
    (tmp_path / "manifest.json").write_text(json.dumps({"solutions": []}), encoding="utf-8")
    report = tmp_path / "out" / "report.json"

    exit_code = check_species_summaries.main([str(tmp_path), "--report", str(report)])

    assert exit_code == 1
    assert "FAIL sol-bad" in capsys.readouterr().out
    payload = json.loads(report.read_text(encoding="utf-8"))
    assert payload["checked"] == 2 and payload["failed"] == 1
    assert len(check_paths([tmp_path])) == 2


def test_cli_passes_on_clean_output(tmp_path: Path):
    (tmp_path / "a.metrics.json").write_text(json.dumps(_document()), encoding="utf-8")
    assert check_species_summaries.main([str(tmp_path)]) == 0


def test_cli_fails_when_nothing_found(tmp_path: Path):
    assert check_species_summaries.main([str(tmp_path)]) == 1
