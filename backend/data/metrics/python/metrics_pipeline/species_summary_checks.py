"""Post-run sanity checks for the ten species summary metrics.

Run after the pipeline (``main.py`` -> Calculator A -> step 3
``reconcile_species_summaries.py``) on the produced regular metrics documents,
detailed or compact. ``verify_artifacts.py`` already proves step 3 *ran* (no
``derivation_needed`` species rows, reconciliation stamped). These checks prove
the values it wrote are *plausible*, catching the failure modes a structurally
valid but wrong derivation produces: all-zero species counts, counts larger
than their species pool, subsets larger than their superset, and a
sub-geography reporting more species than the whole country.

Every check is an invariant of ``calculators.species.SpeciesAccumulator``:

- #21-#25 (richness per bucket), #26 (threatened), #27 (endemic) are counts of
  species present in the scope, so each is a non-negative integer, at most its
  pool size, and at most the scope's all-species presence count.
- #28 is ``all_present / national species total * 100``, in [0, 100], where
  the total is the solution's summary-CSV species with a modelled range
  (``nationalSpeciesTotal`` in the reconciliation stamp; older stamps carry
  only the catalog pool ``totalNonFish``). The implied ``all_present`` must be
  at least the sum of #21-#25 (species without a bucket count toward
  ``all_present`` only) and at least #26 and #27.
- #3 (threatened secured) counts present threatened species meeting the
  target, so it is at most #26.
- #2's ``value`` (species meeting target) is at most its
  ``details.summary.totalSpeciesCount``.
- A sub-geography scope is part of the country, so its present-species counts
  are at most the national scope's.
- A land solution's national scope must have at least one species present.

Pool sizes come from ``metricsProvenance.speciesSummaryReconciliation.poolSizes``
when step 3 stamped them; pool-based checks are skipped otherwise (for example
SIRAP regional packets, whose species are computed inline by ``main.py``).

Documents from an explicit ``--skip-species`` run are reported as skipped, not
checked: they are intentionally partial.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Mapping

from compact_metrics import is_compact_document, to_verbose_document
from metrics_contract import (
    PROVENANCE_KEY,
    SPECIES_RECONCILIATION_KEY,
    release_gate_allows_species_derivation,
)
from metric_definitions import species_metric_ids

RICHNESS_BY_BUCKET = {
    "mammals": "species_richness_mammals",
    "birds": "species_richness_birds",
    "amphibians": "species_richness_amphibians",
    "reptiles": "species_richness_reptiles",
    "plants": "species_richness_plants",
}
GROUPS_PROTECTED = "species_groups_protected"
THREATENED_SECURED = "threatened_species_secured"
THREATENED_COUNT = "threatened_species_count"
ENDEMIC_COUNT = "endemic_species_count"
PCT_OF_NATIONAL = "species_pct_of_national"

PRESENCE_COUNT_IDS = (*RICHNESS_BY_BUCKET.values(), THREATENED_COUNT, ENDEMIC_COUNT)
UNFINISHED_STATUSES = {"derivation_needed", "pending", "error"}
SKIPPED_SCOPE_STATUSES = {"empty", "not_applicable"}

# #28 is rendered as a float; allow half a species of rounding slack when
# converting it back to an implied all-species presence count.
_IMPLIED_COUNT_SLACK = 0.5


@dataclass
class DocumentCheck:
    path: str
    solution_id: str | None
    skipped: str | None = None
    scopes_checked: int = 0
    issues: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.issues


def _numeric(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return float(value)


def _rows_by_id(scope: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    metrics = scope.get("metrics")
    if not isinstance(metrics, list):
        return {}
    return {
        row["metricId"]: row
        for row in metrics
        if isinstance(row, dict) and isinstance(row.get("metricId"), str)
    }


def _pool_sizes(provenance: Mapping[str, Any]) -> dict[str, Any] | None:
    stamp = provenance.get(SPECIES_RECONCILIATION_KEY)
    pools = stamp.get("poolSizes") if isinstance(stamp, dict) else None
    if not isinstance(pools, dict):
        return None
    national_total = stamp.get("nationalSpeciesTotal")
    return {**pools, "nationalSpeciesTotal": national_total} if national_total else pools


def check_scope(
    label: str,
    rows: Mapping[str, Mapping[str, Any]],
    *,
    pools: Mapping[str, Any] | None,
    national_counts: Mapping[str, float] | None,
    require_presence: bool,
) -> tuple[list[str], dict[str, float]]:
    """Check one scope's species rows. Returns (issues, presence counts)."""

    issues: list[str] = []
    counts: dict[str, float] = {}
    species_rows = {metric_id: rows.get(metric_id) for metric_id in species_metric_ids()}

    for metric_id, row in species_rows.items():
        if row is None:
            issues.append(f"{label}: species metric {metric_id} is missing")
            continue
        status = row.get("status")
        if status in UNFINISHED_STATUSES:
            issues.append(f"{label}: {metric_id} has status {status!r}")
        elif status in SKIPPED_SCOPE_STATUSES:
            # Empty or not-applicable scopes carry no species values.
            return [], {}

    for metric_id in PRESENCE_COUNT_IDS:
        row = species_rows.get(metric_id)
        if row is None or row.get("status") in UNFINISHED_STATUSES:
            continue
        value = _numeric(row.get("value"))
        if value is None:
            issues.append(f"{label}: {metric_id} has non-numeric value {row.get('value')!r}")
            continue
        if value < 0 or value != int(value):
            issues.append(f"{label}: {metric_id}={value:g} is not a non-negative whole count")
            continue
        counts[metric_id] = value

    if pools is not None:
        by_bucket = pools.get("byBucket") if isinstance(pools.get("byBucket"), dict) else {}
        for bucket, metric_id in RICHNESS_BY_BUCKET.items():
            pool = _numeric(by_bucket.get(bucket))
            if metric_id in counts and pool is not None and counts[metric_id] > pool:
                issues.append(
                    f"{label}: {metric_id}={counts[metric_id]:g} exceeds its "
                    f"{bucket} pool of {pool:g}"
                )
        threatened_pool = _numeric(pools.get("threatenedTotal"))
        if (
            THREATENED_COUNT in counts
            and threatened_pool is not None
            and counts[THREATENED_COUNT] > threatened_pool
        ):
            issues.append(
                f"{label}: {THREATENED_COUNT}={counts[THREATENED_COUNT]:g} exceeds "
                f"the threatened pool of {threatened_pool:g}"
            )

    richness_sum = sum(counts.get(metric_id, 0.0) for metric_id in RICHNESS_BY_BUCKET.values())
    pct_row = species_rows.get(PCT_OF_NATIONAL)
    pct = _numeric(pct_row.get("value")) if pct_row is not None else None
    if pct_row is not None and pct_row.get("status") not in UNFINISHED_STATUSES:
        if pct is None:
            issues.append(f"{label}: {PCT_OF_NATIONAL} has non-numeric value {pct_row.get('value')!r}")
        elif not 0.0 <= pct <= 100.0:
            issues.append(f"{label}: {PCT_OF_NATIONAL}={pct:g} is outside 0-100")
        else:
            if pct == 0 and richness_sum > 0:
                issues.append(
                    f"{label}: {PCT_OF_NATIONAL} is 0 but richness counts sum to "
                    f"{richness_sum:g}"
                )
            total_pool = (
                _numeric(pools.get("nationalSpeciesTotal"))
                or _numeric(pools.get("totalNonFish"))
                if pools is not None
                else None
            )
            if total_pool:
                implied_present = pct * total_pool / 100.0
                for name, needed in (
                    ("the sum of richness counts", richness_sum),
                    (THREATENED_COUNT, counts.get(THREATENED_COUNT, 0.0)),
                    (ENDEMIC_COUNT, counts.get(ENDEMIC_COUNT, 0.0)),
                ):
                    if implied_present + _IMPLIED_COUNT_SLACK < needed:
                        issues.append(
                            f"{label}: {PCT_OF_NATIONAL}={pct:g}% implies "
                            f"{implied_present:.1f} species present, fewer than "
                            f"{name} ({needed:g})"
                        )

    secured_row = species_rows.get(THREATENED_SECURED)
    secured = _numeric(secured_row.get("value")) if secured_row is not None else None
    if secured is not None:
        if secured < 0:
            issues.append(f"{label}: {THREATENED_SECURED}={secured:g} is negative")
        elif THREATENED_COUNT in counts and secured > counts[THREATENED_COUNT]:
            issues.append(
                f"{label}: {THREATENED_SECURED}={secured:g} exceeds "
                f"{THREATENED_COUNT}={counts[THREATENED_COUNT]:g}"
            )

    groups_row = species_rows.get(GROUPS_PROTECTED)
    met = _numeric(groups_row.get("value")) if groups_row is not None else None
    if met is not None:
        details = groups_row.get("details")
        summary = details.get("summary") if isinstance(details, dict) else None
        total = _numeric(summary.get("totalSpeciesCount")) if isinstance(summary, dict) else None
        if met < 0:
            issues.append(f"{label}: {GROUPS_PROTECTED}={met:g} is negative")
        elif total is not None and met > total:
            issues.append(
                f"{label}: {GROUPS_PROTECTED}={met:g} species meet target, more "
                f"than the {total:g} evaluated"
            )

    if national_counts is not None:
        for metric_id, value in counts.items():
            national_value = national_counts.get(metric_id)
            if national_value is not None and value > national_value:
                issues.append(
                    f"{label}: {metric_id}={value:g} exceeds the national "
                    f"scope's {national_value:g}"
                )

    if require_presence and len(counts) == len(PRESENCE_COUNT_IDS) and richness_sum == 0:
        issues.append(
            f"{label}: no species present in any group (all five richness counts are 0)"
        )
    return issues, counts


def _species_all_unfilled(geographies: Mapping[str, Any]) -> bool:
    species_ids = set(species_metric_ids())
    statuses = [
        row.get("status")
        for scopes in geographies.values()
        if isinstance(scopes, dict)
        for scope in scopes.values()
        if isinstance(scope, dict)
        for metric_id, row in _rows_by_id(scope).items()
        if metric_id in species_ids
    ]
    return bool(statuses) and all(
        status in UNFINISHED_STATUSES | SKIPPED_SCOPE_STATUSES for status in statuses
    )


def check_document(document: Mapping[str, Any], *, path: str = "") -> DocumentCheck:
    verbose = to_verbose_document(dict(document)) if is_compact_document(dict(document)) else document
    result = DocumentCheck(path=path, solution_id=verbose.get("solutionId"))
    provenance = verbose.get(PROVENANCE_KEY)
    if not isinstance(provenance, dict):
        result.issues.append("document has no metricsProvenance")
        return result
    if provenance.get("solutionDomain") != "land":
        result.skipped = f"domain {provenance.get('solutionDomain')!r} has no species metrics"
        return result
    geographies = verbose.get("geographies")
    if not isinstance(geographies, dict) or not geographies:
        result.issues.append("document has no geographies")
        return result
    if release_gate_allows_species_derivation(dict(verbose)) and _species_all_unfilled(geographies):
        # A --skip-species run that nothing has filled in yet. Once a repair
        # tool (e.g. UCS-202's reconcile_all_species_metrics.py) fills the
        # rows, the skip-species flag stays in provenance but the values are
        # real, so they are checked like any other.
        result.skipped = "explicit --skip-species run, species not filled in (intentionally partial)"
        return result

    pools = _pool_sizes(provenance)
    national_scopes = geographies.get("national")
    national_counts: dict[str, float] | None = None
    if isinstance(national_scopes, dict):
        for scope_id, scope in national_scopes.items():
            if not isinstance(scope, dict):
                continue
            issues, counts = check_scope(
                f"national/{scope_id}",
                _rows_by_id(scope),
                pools=pools,
                national_counts=None,
                require_presence=True,
            )
            result.issues.extend(issues)
            result.scopes_checked += 1
            national_counts = counts
    for level, scopes in geographies.items():
        if level == "national" or not isinstance(scopes, dict):
            continue
        for scope_id, scope in scopes.items():
            if not isinstance(scope, dict):
                continue
            issues, _ = check_scope(
                f"{level}/{scope_id}",
                _rows_by_id(scope),
                pools=pools,
                national_counts=national_counts,
                require_presence=False,
            )
            result.issues.extend(issues)
            result.scopes_checked += 1
    return result


def discover_metric_documents(paths: Iterable[Path]) -> list[Path]:
    found: list[Path] = []
    for path in paths:
        if path.is_dir():
            found.extend(sorted(p for p in path.rglob("*.json") if p.is_file()))
        else:
            found.append(path)
    return found


def check_paths(paths: Iterable[Path]) -> list[DocumentCheck]:
    results: list[DocumentCheck] = []
    for path in discover_metric_documents(paths):
        try:
            document = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            results.append(DocumentCheck(path=str(path), solution_id=None, issues=[f"unreadable: {exc}"]))
            continue
        if not isinstance(document, dict) or not (
            "geographies" in document or is_compact_document(document)
        ):
            continue  # not a regular metrics document (manifest, sidecar, report...)
        try:
            results.append(check_document(document, path=str(path)))
        except (KeyError, TypeError, ValueError, IndexError) as exc:
            results.append(
                DocumentCheck(
                    path=str(path),
                    solution_id=document.get("solutionId"),
                    issues=[f"could not be checked: {type(exc).__name__}: {exc}"],
                )
            )
    return results
