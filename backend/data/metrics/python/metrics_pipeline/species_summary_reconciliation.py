"""Step 3: derive the ten species summary metrics from Calculator A sidecars.

Production pipeline stage (driven by ``reconcile_species_summaries.py``).

``main.py`` with the default ``--species-calculator sparse`` writes every
national-grid land solution's species metrics as ``derivation_needed``.
Calculator A (``species_goals.py``, built by
``run_species_goals_full_build.py``) independently writes the species catalog
and per-solution/per-geography compact sidecars from the sparse ``.smtx.gz``
matrices, with no GeoTIFF or network dependency. This stage joins the two:

1. Load the catalog and each geography's compact sidecar
   (``species_goals.validate_catalog`` / ``species_goals.load_compact_partition``).
2. Join catalog rows with the pinned species metadata snapshot
   (``species_pinned_metadata``) for the ``endemic`` flag the catalog lacks.
3. Rebuild the exact ``SpeciesTargetPolicy`` Calculator A used from the rows'
   ``configuredTargetPercent`` values, verified against the sidecar's
   ``targetPolicySha256`` (scalar and dual-reference policies are verified
   exactly; per-species targets are the row values by construction).
4. Feed every row into ``calculators.species.SpeciesAccumulator`` and call
   ``SpeciesScopeMetrics.from_counts`` exactly like ``main.py`` does. The metric
   formulas are NOT reimplemented here: reusing the accumulator is what keeps
   these summaries faithful to the pipeline's validated metric math.
5. Render rows with ``main.render_national_species_metric`` (the same renderer
   ``_build_metrics`` uses) and replace only ``derivation_needed`` species rows
   in the detailed metrics document. Every other row is left untouched.
6. Stamp ``metricsProvenance.speciesSummaryReconciliation`` with the
   calculator identity and the hashes of every input consumed.

SIRAP regional-packet solutions are out of scope: ``main.py`` still computes
their species metrics inline from packet-declared SMSP cells.
"""

from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence
from urllib.parse import urlsplit

import numpy as np
from calculators.species import SpeciesAccumulator, SpeciesScopeMetrics
from compact_metrics import is_compact_document
import main as pipeline_main
from local_io import _write_json_atomic, cached_download
from main import render_national_species_metric
from metric_definitions import computable_metrics, species_metric_ids
from metrics_contract import PROVENANCE_KEY, SPECIES_RECONCILIATION_KEY
from summary_metadata import SummaryMetadataError, resolve_summary_csv_url
from species_data import THREATENED_IUCN_STATUSES, SpeciesPoolSizes, SpeciesRecord, compute_pool_sizes
from species_goals import _KM2_ROUNDING_ABS as SIDECAR_KM2_ROUNDING_TOLERANCE
from species_goals import (
    CATALOG_ROW_LAYOUT,
    COMPACT_ROW_LAYOUT,
    FLAG_NO_RANGE,
    FLAG_UNAVAILABLE,
    GEOGRAPHY_LEVELS,
    canonical_sha256,
    catalog_path,
    compact_partition_path,
    load_compact_partition,
    validate_catalog,
)
from species_pinned_metadata import (
    PinnedSpeciesRecord,
    load_pinned_species_metadata,
    pinned_species_pool_sizes,
)
from species_target_policy import (
    SpeciesTargetPolicy,
    _dual_reference_policy,
    normalize_species_feature_id,
    resolve_species_target_policy,
)

RECONCILIATION_FORMAT = "species-summary-reconciliation-v1"
RECONCILIATION_CALCULATOR = "calculator-a-sparse-matrix-summary-v1"

_C_NAME = CATALOG_ROW_LAYOUT.index("scientificName")
_C_GROUP = CATALOG_ROW_LAYOUT.index("group")
_C_IUCN = CATALOG_ROW_LAYOUT.index("iucnStatus")
_C_RANGE = CATALOG_ROW_LAYOUT.index("nationalRangeKm2")
_C_AVAILABILITY = CATALOG_ROW_LAYOUT.index("availability")
_R_SCOPE = COMPACT_ROW_LAYOUT.index("scopeIndex")
_R_SPECIES = COMPACT_ROW_LAYOUT.index("speciesIndex")
_R_RANGE = COMPACT_ROW_LAYOUT.index("rangeAreaKm2")
_R_SELECTED = COMPACT_ROW_LAYOUT.index("solutionCoveredAreaKm2")
_R_PRE_EXISTING = COMPACT_ROW_LAYOUT.index("preExistingCoveredAreaKm2")
_R_NEW_PRIORITIZR = COMPACT_ROW_LAYOUT.index("newPrioritizrCoveredAreaKm2")
_R_TARGET = COMPACT_ROW_LAYOUT.index("configuredTargetPercent")
_R_FLAGS = COMPACT_ROW_LAYOUT.index("flags")


class SpeciesSummaryReconciliationError(ValueError):
    """Raised when Step 3 inputs are missing, inconsistent, or unsupported."""


@dataclass(frozen=True)
class JoinedCatalog:
    """Catalog rows joined with pinned metadata, in catalog (speciesIndex) order."""

    records: list[SpeciesRecord]
    available: list[bool]
    pool_sizes: SpeciesPoolSizes


def join_catalog_with_pinned(
    catalog: Mapping[str, Any],
    pinned_records: Sequence[PinnedSpeciesRecord],
) -> JoinedCatalog:
    """Build ``SpeciesRecord``s from catalog rows + pinned ``endemic`` flags.

    Fails closed unless the catalog and the pinned snapshot describe exactly
    the same species with the same bucket and IUCN status: otherwise the
    endemic join and the pool-size denominators would be ambiguous.
    """

    pinned_by_id = {record.species_id: record for record in pinned_records}
    catalog_ids = [str(row[0]) for row in catalog["rows"]]
    missing = sorted(set(catalog_ids) - pinned_by_id.keys())
    extra = sorted(pinned_by_id.keys() - set(catalog_ids))
    if missing or extra:
        raise SpeciesSummaryReconciliationError(
            "pinned species metadata does not match the species-goals catalog: "
            f"{len(missing)} catalog species missing from the snapshot "
            f"{missing[:5]}, {len(extra)} snapshot species absent from the "
            f"catalog {extra[:5]}"
        )
    records: list[SpeciesRecord] = []
    available: list[bool] = []
    for row in catalog["rows"]:
        pinned = pinned_by_id[str(row[0])]
        bucket = row[_C_GROUP]
        iucn_status = str(row[_C_IUCN] or "")
        if bucket != pinned.bucket or iucn_status != (pinned.iucn_status or ""):
            raise SpeciesSummaryReconciliationError(
                f"species {row[0]!r}: catalog bucket/IUCN ({bucket!r}, "
                f"{iucn_status!r}) disagree with pinned metadata "
                f"({pinned.bucket!r}, {pinned.iucn_status!r})"
            )
        threatened = iucn_status in THREATENED_IUCN_STATUSES
        if threatened != pinned.threatened:
            raise SpeciesSummaryReconciliationError(
                f"species {row[0]!r}: pinned threatened flag disagrees with IUCN "
                f"status {iucn_status!r}"
            )
        range_km2 = row[_C_RANGE]
        records.append(
            SpeciesRecord(
                scientific_name=str(row[_C_NAME]),
                csv_class="",
                iucn_status=iucn_status,
                range_km2=None if range_km2 is None else float(range_km2),
                bucket=bucket,
                threatened=threatened,
                endemic=pinned.endemic,
            )
        )
        available.append(row[_C_AVAILABILITY] == "available")
    # main.py builds pool sizes from every catalog record (exception-excluded
    # species included); the pinned snapshot must agree.
    pool_sizes = compute_pool_sizes(records)
    if pool_sizes != pinned_species_pool_sizes(list(pinned_records)):
        raise SpeciesSummaryReconciliationError(
            "pool sizes from the catalog join differ from the pinned snapshot"
        )
    return JoinedCatalog(records=records, available=available, pool_sizes=pool_sizes)


def _policy_sha256(policy: SpeciesTargetPolicy) -> str:
    # Must mirror main._species_goals_provenance's targetPolicySha256.
    return canonical_sha256(
        {
            "kind": policy.kind,
            "scalarTargetPercent": policy.scalar_target_pct,
            "targetsBySpecies": policy.targets_by_species,
            "provenance": policy.provenance,
        }
    )


def target_policy_from_compact(
    joined: JoinedCatalog,
    national_partition: Mapping[str, Any],
    solution_entry: Mapping[str, Any] | None = None,
) -> tuple[SpeciesTargetPolicy, str]:
    """Rebuild the target policy Calculator A applied to this solution.

    ``SpeciesAccumulator._target_for`` always recomputes the target from its
    own policy, so the accumulator must carry the same policy that produced
    the rows. Compact rows store ``target_policy.target_for(name)`` verbatim
    as ``configuredTargetPercent``; the candidate policy is then checked
    against the sidecar's ``targetPolicySha256``.

    Species with no range cells get a dense ``FLAG_NO_RANGE`` row whose
    target is always null, yet main.py still counts a targeted zero-range
    species in the coverage denominator. So:

    - with ``solution_entry`` (the manifest/catalog solution with
      ``finderInputs``), the policy is resolved exactly like main.py and must
      reproduce ``targetPolicySha256`` -> ``"sha256-verified"``;
    - otherwise scalar and dual-reference candidates are rebuilt from rows and
      hash-verified; a per-species policy is accepted from row values only
      when no available bucketed species lacks range cells
      (``"row-derived-per-species"``), and fails closed otherwise.
    """

    expected_sha256 = national_partition["provenance"]["targetPolicySha256"]
    available_records = [
        record for record, available in zip(joined.records, joined.available) if available
    ]
    if solution_entry is not None:
        policy = resolve_species_target_policy(
            dict(solution_entry),
            catalog_records=joined.records,
            available_records=available_records,
        )
        if _policy_sha256(policy) != expected_sha256:
            raise SpeciesSummaryReconciliationError(
                f"target policy resolved from solution {solution_entry.get('id')!r} "
                "does not match the sidecar targetPolicySha256"
            )
        return policy, "sha256-verified"

    targets: dict[str, float] = {}
    ranged_available = 0
    unranged_bucketed = 0
    for row in national_partition["rows"]:
        flags = row[_R_FLAGS]
        if flags & FLAG_UNAVAILABLE:
            continue
        record = joined.records[row[_R_SPECIES]]
        if flags & FLAG_NO_RANGE and row[_R_TARGET] is None:
            unranged_bucketed += int(record.bucket is not None)
            continue
        ranged_available += 1
        target = row[_R_TARGET]
        if target is not None:
            targets[normalize_species_feature_id(record.scientific_name)] = float(target)

    candidates: list[SpeciesTargetPolicy] = []
    if not targets:
        candidates.append(_dual_reference_policy())
    distinct = set(targets.values())
    if len(targets) == ranged_available and len(distinct) == 1:
        candidates.append(SpeciesTargetPolicy("scalar", distinct.pop(), {}, None))
    for candidate in candidates:
        if _policy_sha256(candidate) == expected_sha256:
            return candidate, "sha256-verified"
    if not targets:
        raise SpeciesSummaryReconciliationError(
            "compact rows carry no configured targets but the sidecar "
            "targetPolicySha256 does not match the dual-reference policy"
        )
    if unranged_bucketed:
        raise SpeciesSummaryReconciliationError(
            "per-species target policy cannot be recovered from compact rows: "
            f"{unranged_bucketed} available species have no range cells and "
            "their targets are not recorded; pass the solution manifest entry "
            "(--solution-manifest) so the policy is resolved and hash-verified"
        )
    return (
        SpeciesTargetPolicy("per_species", None, dict(sorted(targets.items())), None),
        "row-derived-per-species",
    )


def _row_measures(row: Sequence[Any]) -> tuple[float, float, float, float]:
    return (
        float(row[_R_SELECTED]),
        float(row[_R_RANGE]),
        float(row[_R_PRE_EXISTING]),
        float(row[_R_NEW_PRIORITIZR]),
    )


def _check_row_target(
    row: Sequence[Any],
    record: SpeciesRecord,
    policy: SpeciesTargetPolicy,
    level: str,
) -> None:
    expected = policy.target_for(record.scientific_name)
    observed = row[_R_TARGET]
    if observed is None and row[_R_FLAGS] & FLAG_NO_RANGE:
        # Calculator A never records a target for a species with no range
        # cells; the accumulator still uses the policy's target, like main.py.
        return
    if (expected is None) != (observed is None) or (
        expected is not None and abs(float(observed) - float(expected)) > 1e-9
    ):
        raise SpeciesSummaryReconciliationError(
            f"{level}: species {record.scientific_name!r} configuredTargetPercent "
            f"{observed!r} does not match the reconstructed policy ({expected!r})"
        )


def resolve_solution_coverage_filter(
    solution_id: str,
    solution_entry: Mapping[str, Any] | None,
    cache_dir: Path,
    force_download: bool = False,
) -> Callable[[str], bool]:
    """The per-solution species-coverage filter main.py would use (UCS-205).

    Resolves the solution's summary CSV URL from its ``metadataUrl`` exactly as
    main.py's source-identity preflight does, then delegates to
    ``main._resolve_species_coverage_filter``. Raises ``SummaryMetadataError``
    when the solution has no resolvable summary CSV (no manifest entry, no
    ``metadataUrl``, or an unreadable summary) instead of returning an
    unfiltered default.
    """

    solution: dict[str, Any] = {**(solution_entry or {}), "id": solution_id}
    metadata_url = str(solution.get("metadataUrl") or "")
    if metadata_url:
        download_url = str(solution.get("_localMetadataUrl") or metadata_url)
        try:
            metadata_document = None
            if urlsplit(download_url).path.lower().endswith(".json"):
                download = cached_download(download_url, cache_dir, force=force_download)
                metadata_document = json.loads(download.path.read_text(encoding="utf-8"))
            solution["_resolvedSummaryCsvUrl"] = resolve_summary_csv_url(
                download_url, metadata_document=metadata_document
            )
        except Exception:  # noqa: BLE001 - same fail-closed handling as main.py preflight
            solution["_metricsSummaryUnavailable"] = True
    return pipeline_main._resolve_species_coverage_filter(
        solution, cache_dir, force_download
    )


def accumulate_national(
    joined: JoinedCatalog,
    partition: Mapping[str, Any],
    policy: SpeciesTargetPolicy,
    coverage_species_filter: Callable[[str], bool],
) -> SpeciesAccumulator:
    """Replay the dense national partition through ``SpeciesAccumulator``.

    Mirrors main.py: every available species is recorded (zero-range species
    as ``(0, 0)``); exception-excluded (unavailable) species are not.
    ``coverage_species_filter`` is the per-solution summary-CSV gate main.py
    resolves via ``_resolve_species_coverage_filter`` (required, UCS-205).
    """

    accumulator = SpeciesAccumulator(
        target_pct=policy.scalar_target_pct,
        pool_sizes=joined.pool_sizes,
        target_policy=policy,
        species_expected=sum(joined.available),
        coverage_species_filter=coverage_species_filter,
        target_area_tolerance=SIDECAR_KM2_ROUNDING_TOLERANCE,
    )
    for row in partition["rows"]:
        if row[_R_FLAGS] & FLAG_UNAVAILABLE:
            continue
        record = joined.records[row[_R_SPECIES]]
        _check_row_target(row, record, policy, "national")
        selected, total, pre_existing, new_prioritizr = _row_measures(row)
        accumulator.species_processed += 1
        accumulator.species_with_range += int(total > 0)
        accumulator.record_species_national(
            record,
            selected,
            total,
            pre_existing_range_area_m2=pre_existing,
            new_prioritizr_range_area_m2=new_prioritizr,
        )
    if accumulator.species_processed != accumulator.species_expected:
        raise SpeciesSummaryReconciliationError(
            "national partition does not cover every available catalog species"
        )
    return accumulator


def accumulate_sub_level(
    joined: JoinedCatalog,
    partition: Mapping[str, Any],
    policy: SpeciesTargetPolicy,
    level: str,
    coverage_species_filter: Callable[[str], bool],
) -> SpeciesAccumulator:
    """Replay one sparse sub-national partition through ``SpeciesAccumulator``.

    Each species' per-boundary arrays are rebuilt from its rows (omitted
    scopes are the "no range in scope" zeros main.py would also pass).
    """

    scope_count = len(partition["scopeCatalog"])
    accumulator = SpeciesAccumulator(
        target_pct=policy.scalar_target_pct,
        pool_sizes=joined.pool_sizes,
        target_policy=policy,
        coverage_species_filter=coverage_species_filter,
        target_area_tolerance=SIDECAR_KM2_ROUNDING_TOLERANCE,
    )
    accumulator.init_sub({level: scope_count})
    rows_by_species: dict[int, list[Sequence[Any]]] = defaultdict(list)
    for row in partition["rows"]:
        rows_by_species[row[_R_SPECIES]].append(row)
    for species_index in sorted(rows_by_species):
        if not joined.available[species_index]:
            raise SpeciesSummaryReconciliationError(
                f"{level}: unavailable species index {species_index} has rows"
            )
        record = joined.records[species_index]
        selected = np.zeros(scope_count, dtype=np.float64)
        total = np.zeros(scope_count, dtype=np.float64)
        pre_existing = np.zeros(scope_count, dtype=np.float64)
        new_prioritizr = np.zeros(scope_count, dtype=np.float64)
        for row in rows_by_species[species_index]:
            _check_row_target(row, record, policy, level)
            scope = row[_R_SCOPE]
            (
                selected[scope],
                total[scope],
                pre_existing[scope],
                new_prioritizr[scope],
            ) = _row_measures(row)
        accumulator.record_species_sub_level(
            record,
            level,
            selected,
            total,
            pre_existing_per_boundary=pre_existing,
            new_prioritizr_per_boundary=new_prioritizr,
        )
    return accumulator


def scope_metrics_by_id(
    joined: JoinedCatalog,
    partition: Mapping[str, Any],
    policy: SpeciesTargetPolicy,
    coverage_species_filter: Callable[[str], bool],
    *,
    national_species_total: int | None = None,
) -> dict[str, SpeciesScopeMetrics]:
    """Ten-metric bundles keyed by the partition's scope IDs.

    ``national_species_total`` is #28's denominator, which comes from the
    national partition (``national_species_total``). The national level
    derives it from its own rows; a sub-national level requires it.
    """

    level = partition["geographyLevel"]
    if level == "national":
        accumulator = accumulate_national(joined, partition, policy, coverage_species_filter)
        own_total = accumulator.national_species_total()
        if national_species_total is not None and national_species_total != own_total:
            raise SpeciesSummaryReconciliationError(
                f"national species total {national_species_total} does not match "
                f"the national partition's {own_total}"
            )
        return {
            partition["scopeCatalog"][0][0]: SpeciesScopeMetrics.from_counts(
                accumulator.national,
                joined.pool_sizes,
                national_species_total=own_total,
            )
        }
    if national_species_total is None:
        raise SpeciesSummaryReconciliationError(
            f"{level}: species_pct_of_national needs the national species total "
            "from the national partition"
        )
    accumulator = accumulate_sub_level(
        joined, partition, policy, level, coverage_species_filter
    )
    return {
        scope_id: SpeciesScopeMetrics.from_counts(
            accumulator.sub[level][index],
            joined.pool_sizes,
            national_species_total=national_species_total,
        )
        for index, (scope_id, _name) in enumerate(partition["scopeCatalog"])
    }


def national_species_total(
    joined: JoinedCatalog,
    national_partition: Mapping[str, Any],
    policy: SpeciesTargetPolicy,
    coverage_species_filter: Callable[[str], bool],
) -> int:
    """#28's denominator: summary-CSV species with a modelled national range.

    Replays the national partition exactly as ``scope_metrics_by_id`` does, so
    every level of a solution divides by the same total main.py would use.
    """

    total = accumulate_national(
        joined, national_partition, policy, coverage_species_filter
    ).national_species_total()
    assert total is not None  # a coverage filter is always given here
    return total


def _check_exception_binding(
    catalog: Mapping[str, Any],
    partitions: Mapping[str, Mapping[str, Any]],
    binding: Mapping[str, Any] | None,
) -> None:
    unavailable = sum(row[_C_AVAILABILITY] == "unavailable" for row in catalog["rows"])
    observed = canonical_sha256(dict(binding)) if binding is not None else None
    for level, partition in partitions.items():
        expected = partition["provenance"]["exceptionBindingSha256"]
        if expected != observed:
            raise SpeciesSummaryReconciliationError(
                f"{level}: species exception binding does not match the sidecar "
                f"(sidecar exceptionBindingSha256={expected!r}, "
                f"provided={observed!r}); pass the release species exception "
                "contract the sidecars were built with"
            )
    if unavailable and binding is None:
        raise SpeciesSummaryReconciliationError(
            f"catalog marks {unavailable} species unavailable; the species "
            "exception contract is required"
        )


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def reconcile_document(
    document: dict[str, Any],
    *,
    catalog: Mapping[str, Any],
    partitions: Mapping[str, Mapping[str, Any]],
    pinned_document: Mapping[str, Any],
    pinned_records: Sequence[PinnedSpeciesRecord],
    coverage_species_filter: Callable[[str], bool],
    species_exception_binding: Mapping[str, Any] | None = None,
    input_identities: Mapping[str, Any] | None = None,
    solution_entry: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Patch ``derivation_needed`` species rows in a verbose metrics document.

    ``partitions`` maps geography level -> validated compact partition; the
    ``national`` partition is required (it carries the target policy). Returns
    a summary of what changed. Mutates ``document`` in place.
    """

    solution_id = document.get("solutionId")
    provenance = document.get(PROVENANCE_KEY)
    if not isinstance(provenance, dict):
        raise SpeciesSummaryReconciliationError("metrics document has no provenance")
    if provenance.get("solutionDomain") != "land":
        raise SpeciesSummaryReconciliationError(
            f"{solution_id}: species summaries apply to land solutions only"
        )
    config = provenance.get("generationConfig") or {}
    if config.get("regionalPacket"):
        raise SpeciesSummaryReconciliationError(
            f"{solution_id}: SIRAP regional-packet species metrics are computed "
            "inline by main.py; Step 3 reconciliation does not apply"
        )
    if "national" not in partitions:
        raise SpeciesSummaryReconciliationError(
            f"{solution_id}: the national compact partition is required"
        )
    for level, partition in partitions.items():
        if partition["solutionId"] != solution_id:
            raise SpeciesSummaryReconciliationError(
                f"{level} partition belongs to {partition['solutionId']!r}, "
                f"not {solution_id!r}"
            )
        if partition["catalogSha256"] != catalog["catalogSha256"]:
            raise SpeciesSummaryReconciliationError(
                f"{level} partition is bound to a different catalog"
            )
    _check_exception_binding(catalog, partitions, species_exception_binding)

    joined = join_catalog_with_pinned(catalog, pinned_records)
    policy, policy_verification = target_policy_from_compact(
        joined, partitions["national"], solution_entry
    )
    binding = dict(species_exception_binding) if species_exception_binding else None
    definitions = {definition.metric_id: definition for definition in computable_metrics()}
    species_ids = set(species_metric_ids())
    geographies = document.get("geographies")
    if not isinstance(geographies, dict):
        raise SpeciesSummaryReconciliationError("metrics document has no geographies")

    species_total = national_species_total(
        joined, partitions["national"], policy, coverage_species_filter
    )
    patched = 0
    patched_by_level: dict[str, int] = {}
    for level, partition in partitions.items():
        scopes = geographies.get(level)
        if not isinstance(scopes, dict):
            raise SpeciesSummaryReconciliationError(
                f"{solution_id}: metrics document has no {level!r} geography"
            )
        bundles = scope_metrics_by_id(
            joined,
            partition,
            policy,
            coverage_species_filter,
            national_species_total=species_total,
        )
        level_patched = 0
        for scope_id, scope in scopes.items():
            metrics = scope.get("metrics") if isinstance(scope, dict) else None
            if not isinstance(metrics, list):
                continue
            for index, metric in enumerate(metrics):
                if (
                    not isinstance(metric, dict)
                    or metric.get("metricId") not in species_ids
                    or metric.get("status") != "derivation_needed"
                ):
                    continue
                bundle = bundles.get(scope_id)
                if bundle is None:
                    raise SpeciesSummaryReconciliationError(
                        f"{level}/{scope_id}: scope is absent from the compact "
                        "sidecar scopeCatalog"
                    )
                metrics[index] = render_national_species_metric(
                    definitions[metric["metricId"]],
                    bundle,
                    policy,
                    binding,
                )
                level_patched += 1
        patched_by_level[level] = level_patched
        patched += level_patched

    previous = provenance.get(SPECIES_RECONCILIATION_KEY)
    previous_levels = (
        set(previous.get("reconciledLevels", []))
        if isinstance(previous, dict)
        else set()
    )
    stamp = {
        "format": RECONCILIATION_FORMAT,
        "calculator": RECONCILIATION_CALCULATOR,
        "metricMath": "calculators.species.SpeciesAccumulator+SpeciesScopeMetrics.from_counts",
        "reconciledLevels": sorted(previous_levels | set(partitions)),
        "speciesTargetPolicy": policy.provenance,
        "targetPolicyKind": policy.kind,
        "targetPolicySha256": partitions["national"]["provenance"]["targetPolicySha256"],
        "targetPolicyVerification": policy_verification,
        "speciesException": binding,
        "poolSizes": {
            "totalNonFish": joined.pool_sizes.total_non_fish,
            "threatenedTotal": joined.pool_sizes.threatened_total,
            "byBucket": dict(joined.pool_sizes.by_bucket),
        },
        # #28's denominator: this solution's summary-CSV species with a
        # modelled national range (never the catalog pool above).
        "nationalSpeciesTotal": species_total,
        "inputs": {
            "catalogSha256": catalog["catalogSha256"],
            "compactPartitions": {
                level: {
                    "payloadSha256": partition["completion"]["payloadSha256"],
                    "rowCount": partition["completion"]["rowCount"],
                    "algorithmVersion": partition["provenance"][
                        "exactOverlapAlgorithmVersion"
                    ],
                }
                for level, partition in sorted(partitions.items())
            },
            "pinnedSpeciesMetadata": {
                "format": pinned_document["format"],
                "version": pinned_document["version"],
                "sourceSha256s": dict(pinned_document["sourceSha256s"]),
            },
            **(dict(input_identities) if input_identities else {}),
        },
    }
    if patched or not isinstance(previous, dict):
        provenance[SPECIES_RECONCILIATION_KEY] = stamp
    species_complete = _mark_species_complete_if_reconciled(
        document,
        reconciled_levels=stamp["reconciledLevels"],
        catalog_total=len(joined.records),
        available_expected=sum(joined.available),
        exception_binding=binding,
    )
    return {
        "solutionId": solution_id,
        "patchedMetricRows": patched,
        "patchedByLevel": patched_by_level,
        "targetPolicyKind": policy.kind,
        "targetPolicyVerification": policy_verification,
        "speciesComplete": species_complete,
    }


def _mark_species_complete_if_reconciled(
    document: dict[str, Any],
    *,
    reconciled_levels: Sequence[str],
    catalog_total: int,
    available_expected: int,
    exception_binding: Mapping[str, Any] | None,
) -> bool:
    """Record that the deferred species pass is complete once every level is filled.

    With the sparse calculator, main.py writes ``speciesCompleteness`` with
    zero aligned/processed species because it never touches species data. The
    regular-artifact contract (compact, assemble) requires those counts to equal
    the species actually covered, so this stage owns setting them, but only
    when every geography level in the document is reconciled and no species
    row is still ``derivation_needed``. Otherwise the document stays incomplete.
    """

    geographies = document.get("geographies") or {}
    if not set(geographies) <= set(reconciled_levels):
        return False
    species_ids = set(species_metric_ids())
    for scopes in geographies.values():
        for scope in (scopes or {}).values():
            for metric in (scope or {}).get("metrics") or []:
                if (
                    isinstance(metric, dict)
                    and metric.get("metricId") in species_ids
                    and metric.get("status") == "derivation_needed"
                ):
                    return False
    if exception_binding is not None and (
        exception_binding["catalogTotal"] != catalog_total
        or exception_binding["availableExpected"] != available_expected
    ):
        raise SpeciesSummaryReconciliationError(
            f"{document.get('solutionId')}: species-goals catalog has "
            f"{catalog_total} species ({available_expected} available) but the "
            f"species exception binding declares {exception_binding['catalogTotal']} "
            f"({exception_binding['availableExpected']} available)"
        )
    completeness = {
        "catalogTotal": catalog_total,
        "availableExpected": available_expected,
        "excluded": catalog_total - available_expected,
        "expected": available_expected,
        "aligned": available_expected,
        "processed": available_expected,
        "missing": 0,
        "missingUnexpected": 0,
        "exception": dict(exception_binding) if exception_binding else None,
        "complete": True,
    }
    document["speciesCompleteness"] = completeness
    document[PROVENANCE_KEY]["speciesCompleteness"] = json.loads(json.dumps(completeness))
    return True


def reconcile_solution_file(
    metrics_path: Path,
    *,
    species_goals_root: Path,
    pinned_metadata_path: Path,
    coverage_species_filter: Callable[[str], bool],
    species_exception_binding: Mapping[str, Any] | None = None,
    levels: Sequence[str] | None = None,
    output_path: Path | None = None,
    solution_entry: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Load inputs from disk, reconcile one solution document, write it back.

    ``levels`` defaults to every species-goals geography present in the
    document; a missing compact sidecar for a requested level fails closed.
    """

    document = json.loads(metrics_path.read_text(encoding="utf-8"))
    if not isinstance(document, dict) or is_compact_document(document):
        raise SpeciesSummaryReconciliationError(
            f"{metrics_path} must be the detailed (verbose) metrics document "
            "main.py writes under <output-dir>/cache/; compact artifacts are "
            "derived from it after reconciliation"
        )
    solution_id = document.get("solutionId")
    if not isinstance(solution_id, str) or not solution_id:
        raise SpeciesSummaryReconciliationError(f"{metrics_path} has no solutionId")

    catalog_file = catalog_path(species_goals_root)
    if not catalog_file.is_file():
        raise SpeciesSummaryReconciliationError(
            f"species-goals catalog is missing: {catalog_file}"
        )
    catalog = validate_catalog(json.loads(catalog_file.read_text(encoding="utf-8")))
    pinned_document, pinned_records = load_pinned_species_metadata(pinned_metadata_path)

    geographies = document.get("geographies") or {}
    selected_levels = (
        [level for level in GEOGRAPHY_LEVELS if level in geographies]
        if levels is None
        else list(levels)
    )
    if "national" not in selected_levels:
        selected_levels.insert(0, "national")
    partitions: dict[str, dict[str, Any]] = {}
    partition_files: dict[str, str] = {}
    for level in selected_levels:
        path = compact_partition_path(species_goals_root, solution_id, level)
        partitions[level] = load_compact_partition(
            path,
            catalog=catalog,
            expected_solution_id=solution_id,
            expected_geography_level=level,
        )
        partition_files[level] = _file_sha256(path)

    summary = reconcile_document(
        document,
        catalog=catalog,
        partitions=partitions,
        pinned_document=pinned_document,
        pinned_records=pinned_records,
        coverage_species_filter=coverage_species_filter,
        species_exception_binding=species_exception_binding,
        solution_entry=solution_entry,
        input_identities={
            "catalogFileSha256": _file_sha256(catalog_file),
            "compactPartitionFileSha256s": partition_files,
            "pinnedSpeciesMetadataFileSha256": _file_sha256(pinned_metadata_path),
        },
    )
    target = output_path or metrics_path
    # Same atomic writer and formatting main.py uses for this document.
    _write_json_atomic(target, document)
    return {**summary, "outputPath": str(target)}
