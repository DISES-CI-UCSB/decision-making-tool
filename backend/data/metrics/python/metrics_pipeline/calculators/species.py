"""Species richness, threatened-species, and species-coverage calculators.

These eight Tier 1 metrics share a single underlying loop: for every
non-fish species in the IUCN range CSV, read its sparse exact source-grid
intersection areas and check which positive-area target cells fall inside
the solution at every geography scope.

Metrics implemented here
------------------------
  #3  — Threatened Species Secured
  #21 — Species Richness — Mammals
  #22 — Species Richness — Birds
  #23 — Species Richness — Amphibians
  #24 — Species Richness — Reptiles (Squamata + Crocodylia)
  #25 — Species Richness — Plants (Magnoliopsida)
  #26 — Threatened Species Count
  #27 — Endemic Species Count
  #28 — % of National Species Total

Algorithm
---------
For each species with at least one valid range pixel:

1.  Load sorted target indexes and exact intersection areas.
2.  Index the solution selection at those target indexes.
3.  Sum intersection area in selected cells. Zero means this species
    contributes nothing to presence/count metrics.
4.  For sub-national scopes, look up each ``boundary_id_per_pixel`` array at
    ``range_indices`` (and at the subset that's also selected) and use
    ``np.bincount`` to fan out to all boundaries simultaneously.

For the "secured" metric (#3), the per-scope coverage ratio is::

    exact_area_in_scope_selected / exact_area_in_scope_range >= solution_target_pct

i.e. "what fraction of this species's range *that exists in this region* is
captured by the priority area?".  That gives intuitive sub-national readouts
("the selection in dept X secures 25% of jaguar range in dept X") rather
than the much smaller alternative of dividing by the country-wide range.

The accumulator below is the single place that holds these counters.  It
supports incremental updates per species, then ``finalize`` produces the
final metric values.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from typing import Protocol

import numpy as np
from species_data import SpeciesPoolSizes, SpeciesRecord
from species_target_policy import REFERENCE_THRESHOLDS, SpeciesTargetPolicy
from species_taxonomy import BUCKET_LABELS as _GROUP_LABELS, CLASS_BUCKETS

IUCN_STATUS_ORDER: tuple[str, ...] = ("CR", "EN", "VU", "NT", "LC", "DD", "other", "unknown")


class SpeciesDetailSink(Protocol):
    """Optional exact-detail consumer updated in the accumulator's hot path."""

    def record_national(
        self,
        species: SpeciesRecord,
        selected_area_m2: float,
        total_area_m2: float,
        *,
        pre_existing_area_m2: float = 0.0,
        new_prioritizr_area_m2: float | None = None,
    ) -> None: ...

    def record_sub_level(
        self,
        species: SpeciesRecord,
        level: str,
        selected_per_boundary: np.ndarray,
        total_per_boundary: np.ndarray,
        *,
        pre_existing_per_boundary: np.ndarray | None = None,
        new_prioritizr_per_boundary: np.ndarray | None = None,
    ) -> None: ...


# ---------------------------------------------------------------------------
# Per-scope counters
# ---------------------------------------------------------------------------

@dataclass
class SpeciesScopeCounts:
    """Counters for one geography scope (national or one boundary feature)."""
    # Richness counts (#21–#25): species present per class bucket.
    by_bucket: dict[str, int] = field(default_factory=lambda: {b: 0 for b in CLASS_BUCKETS})
    # Species group coverage (#2): species with usable range, and subset meeting
    # the solution target in this scope.
    coverage_by_bucket: dict[str, SpeciesCoverageCounts] = field(
        default_factory=lambda: {b: SpeciesCoverageCounts() for b in CLASS_BUCKETS}
    )
    reference_coverage_by_threshold: dict[
        float, dict[str, SpeciesCoverageCounts]
    ] = field(
        default_factory=lambda: {
            threshold: {bucket: SpeciesCoverageCounts() for bucket in CLASS_BUCKETS}
            for threshold in REFERENCE_THRESHOLDS
        }
    )
    # Threatened metrics (#26 / #3) and endemic count (#27).
    threatened_present: int = 0           # CR/EN/VU non-fish whose range overlaps selection
    threatened_secured: int = 0           # subset whose coverage ratio >= solution_target_pct
    endemic_present: int = 0              # Colombia-endemic non-fish whose range overlaps selection
    reference_threatened_secured: dict[float, int] = field(
        default_factory=lambda: {threshold: 0 for threshold in REFERENCE_THRESHOLDS}
    )
    # All-non-fish present (numerator of #28).
    all_present: int = 0
    # Species that count (pass the accumulator's coverage_species_filter) and
    # have a modelled range (> 0) in the scope. Recorded for the national scope
    # only, where it is #28's denominator: the solution's summary-CSV species
    # total, never the catalog species pool (UCS-410).
    counted_species_with_range: int = 0


@dataclass
class SpeciesCoverageCounts:
    """Met/total counts for species target coverage, with IUCN breakdown."""
    met: int = 0
    total: int = 0
    by_status: dict[str, SpeciesCoverageCounts] = field(default_factory=dict)

    def record(self, met: bool, iucn_status: str | None = None) -> None:
        self.total += 1
        if met:
            self.met += 1
        if iucn_status is not None:
            normalized = _normalize_iucn_status(iucn_status)
            status_count = self.by_status.setdefault(normalized, SpeciesCoverageCounts())
            status_count.record(met)

    def as_dict(self) -> dict[str, int]:
        return {
            "metSpeciesCount": self.met,
            "totalSpeciesCount": self.total,
        }


@dataclass
class SpeciesAccumulator:
    """All species counters for one solution.

    One instance per solution; initialise with the boundary index sizes per
    level (e.g. 33 departments, ~1,100 municipalities, ~6 SIRAPs).
    """
    target_pct: float | None              # 17.0 or 30.0 — None means "skip secured"
    pool_sizes: SpeciesPoolSizes
    target_policy: SpeciesTargetPolicy | None = None
    # The solution's summary CSV decides which species count (UCS-205,
    # UCS-410): a species must satisfy the filter to enter coverage_by_bucket /
    # reference_coverage_by_threshold, the present counts (#21-#27, #3, #28's
    # numerator) and #28's denominator. It omits species the summary CSV does
    # not list and species whose row shows a met-target-yet-0-km2-coverage
    # contradiction. None means unfiltered (legacy tests; #28 then divides by
    # the catalog pool); the national, microbatch and SIRAP paths in main.py
    # always resolve a real filter and raise rather than passing None.
    coverage_species_filter: Callable[[str], bool] | None = None
    # Absolute area slack, in the units of the areas passed in, for every
    # "coverage >= target" comparison. 0 (main.py) keeps the exact ratio test.
    # Step 3 reconciliation replays Calculator A sidecar km² that are rounded
    # to 6 decimals, which can put a species Mesa counts as exactly on target
    # (e.g. 68 of 400 cells = 17%) a hair under it; it passes the sidecars'
    # documented 1e-6 km² rounding envelope here (UCS-410).
    target_area_tolerance: float = 0.0
    # #28's denominator when this accumulator's "national" scope is not the
    # country. A SIRAP packet's primary scope is the SIRAP region and only
    # the region's species are recorded, so counted_species_with_range would
    # be the regional species count, not Colombia's. The SIRAP path sets this
    # to the solution's summary-CSV species with a modelled national range in
    # the pinned national lookup. None derives it from the national scope.
    national_species_total_override: int | None = None
    species_expected: int = 0
    species_processed: int = 0
    species_aligned: int = 0
    species_with_range: int = 0           # range raster had >=1 valid pixel
    species_missing_tif: int = 0          # raster could not be loaded
    national: SpeciesScopeCounts = field(default_factory=SpeciesScopeCounts)
    sub: dict[str, list[SpeciesScopeCounts]] = field(default_factory=dict)
    detail_sink: SpeciesDetailSink | None = None
    # ``sub[level][i]`` corresponds to boundary index ``i`` in the matching
    # ``BoundaryIdGrid.boundary_ids`` tuple.

    def init_sub(self, sub_sizes: dict[str, int]) -> None:
        """Allocate per-boundary counter arrays for each sub-national level."""
        self.sub = {
            level: [SpeciesScopeCounts() for _ in range(n)]
            for level, n in sub_sizes.items()
        }

    # -- per-species update --------------------------------------------------

    def record_species_national(
        self,
        sp: SpeciesRecord,
        selected_range_area_m2: float,
        total_range_area_m2: float,
        *,
        pre_existing_range_area_m2: float = 0.0,
        new_prioritizr_range_area_m2: float | None = None,
    ) -> None:
        if self.detail_sink is not None:
            self.detail_sink.record_national(
                sp,
                selected_range_area_m2,
                total_range_area_m2,
                pre_existing_area_m2=pre_existing_range_area_m2,
                new_prioritizr_area_m2=new_prioritizr_range_area_m2,
            )
        target_pct = self._target_for(sp)
        target_is_applicable = target_pct is not None
        coverage_target_met = _species_coverage_target_met(
            selected_area_m2=selected_range_area_m2,
            total_area_m2=total_range_area_m2,
            target_pct=target_pct,
            area_tolerance=self.target_area_tolerance,
        )
        counts_toward_coverage = self._counts_toward_coverage(sp)
        # A species with no modelled range (0 km2) is left out of every species
        # total the UI shows, like the summary CSV rows with total range 0
        # (UCS-410): it cannot be present or meet a target, and counting it as
        # "not met" put the 6 zero-range universe species into ecosystem-only
        # solutions' #2 reference totals (8,129 instead of 8,123).
        has_range = total_range_area_m2 > 0
        if counts_toward_coverage and has_range:
            self.national.counted_species_with_range += 1
        if (
            sp.bucket is not None
            and target_is_applicable
            and counts_toward_coverage
            and has_range
        ):
            self.national.coverage_by_bucket[sp.bucket].record(
                coverage_target_met,
                sp.iucn_status,
            )
        if (
            sp.bucket is not None
            and counts_toward_coverage
            and has_range
            and self.target_policy is not None
            and self.target_policy.kind == "dual_reference"
        ):
            for threshold in REFERENCE_THRESHOLDS:
                self.national.reference_coverage_by_threshold[threshold][
                    sp.bucket
                ].record(
                    _species_coverage_target_met(
                        selected_area_m2=selected_range_area_m2,
                        total_area_m2=total_range_area_m2,
                        target_pct=threshold,
                        area_tolerance=self.target_area_tolerance,
                    ),
                    sp.iucn_status,
                )

        if selected_range_area_m2 <= 0 or not counts_toward_coverage:
            return
        self.national.all_present += 1
        if sp.bucket is not None:
            self.national.by_bucket[sp.bucket] += 1
        if sp.threatened:
            self.national.threatened_present += 1
            if target_is_applicable and _species_coverage_target_met(
                selected_area_m2=selected_range_area_m2,
                total_area_m2=total_range_area_m2,
                target_pct=target_pct,
                area_tolerance=self.target_area_tolerance,
            ):
                self.national.threatened_secured += 1
            if (
                self.target_policy is not None
                and self.target_policy.kind == "dual_reference"
                and total_range_area_m2 > 0
            ):
                for threshold in REFERENCE_THRESHOLDS:
                    if _species_coverage_target_met(
                        selected_area_m2=selected_range_area_m2,
                        total_area_m2=total_range_area_m2,
                        target_pct=threshold,
                        area_tolerance=self.target_area_tolerance,
                    ):
                        self.national.reference_threatened_secured[threshold] += 1
        if sp.endemic:
            self.national.endemic_present += 1

    def record_species_sub_level(
        self,
        sp: SpeciesRecord,
        level: str,
        sel_per_boundary: np.ndarray,
        total_per_boundary: np.ndarray,
        *,
        pre_existing_per_boundary: np.ndarray | None = None,
        new_prioritizr_per_boundary: np.ndarray | None = None,
    ) -> None:
        """Update sub-national counters for one (species, level) combination.

        Both arrays have length equal to the number of boundaries at this level
        and are precomputed via ``np.bincount`` over ``boundary_id`` arrays.
        """
        if self.detail_sink is not None:
            self.detail_sink.record_sub_level(
                sp,
                level,
                sel_per_boundary,
                total_per_boundary,
                pre_existing_per_boundary=pre_existing_per_boundary,
                new_prioritizr_per_boundary=new_prioritizr_per_boundary,
            )
        scope_counts = self.sub[level]
        is_threatened = sp.threatened
        is_endemic = sp.endemic
        target = self._target_for(sp)
        bucket = sp.bucket
        counts_toward_coverage = self._counts_toward_coverage(sp)

        if bucket is not None and target is not None and counts_toward_coverage:
            range_indices = np.flatnonzero(total_per_boundary > 0)
            for bidx in range_indices.tolist():
                denom = float(total_per_boundary[bidx])
                selected = float(sel_per_boundary[bidx])
                scope_counts[bidx].coverage_by_bucket[bucket].record(
                    _species_coverage_target_met(
                        selected_area_m2=selected,
                        total_area_m2=denom,
                        target_pct=target,
                        area_tolerance=self.target_area_tolerance,
                    ),
                    sp.iucn_status,
                )
        if (
            bucket is not None
            and counts_toward_coverage
            and self.target_policy is not None
            and self.target_policy.kind == "dual_reference"
        ):
            range_indices = np.flatnonzero(total_per_boundary > 0)
            for bidx in range_indices.tolist():
                denom = float(total_per_boundary[bidx])
                selected = float(sel_per_boundary[bidx])
                for threshold in REFERENCE_THRESHOLDS:
                    scope_counts[bidx].reference_coverage_by_threshold[threshold][
                        bucket
                    ].record(
                        _species_coverage_target_met(
                            selected_area_m2=selected,
                            total_area_m2=denom,
                            target_pct=threshold,
                            area_tolerance=self.target_area_tolerance,
                        ),
                        sp.iucn_status,
                    )

        if not counts_toward_coverage:
            return
        present_indices = np.flatnonzero(sel_per_boundary > 0)
        if present_indices.size == 0:
            return
        for bidx in present_indices.tolist():
            counts = scope_counts[bidx]
            counts.all_present += 1
            if bucket is not None:
                counts.by_bucket[bucket] += 1
            if is_endemic:
                counts.endemic_present += 1
            if is_threatened:
                counts.threatened_present += 1
                denom = float(total_per_boundary[bidx])
                if denom <= 0:
                    continue
                selected = float(sel_per_boundary[bidx])
                if target is not None and _species_coverage_target_met(
                    selected_area_m2=selected,
                    total_area_m2=denom,
                    target_pct=target,
                    area_tolerance=self.target_area_tolerance,
                ):
                    counts.threatened_secured += 1
                if (
                    self.target_policy is not None
                    and self.target_policy.kind == "dual_reference"
                ):
                    for threshold in REFERENCE_THRESHOLDS:
                        if _species_coverage_target_met(
                            selected_area_m2=selected,
                            total_area_m2=denom,
                            target_pct=threshold,
                            area_tolerance=self.target_area_tolerance,
                        ):
                            counts.reference_threatened_secured[threshold] += 1

    def _target_for(self, species: SpeciesRecord) -> float | None:
        if self.target_policy is not None:
            return self.target_policy.target_for(species.scientific_name)
        return self.target_pct

    def _counts_toward_coverage(self, species: SpeciesRecord) -> bool:
        return (
            self.coverage_species_filter is None
            or self.coverage_species_filter(species.scientific_name)
        )

    def national_species_total(self) -> int | None:
        """#28's denominator for every scope of this solution.

        The number of species the solution's summary CSV counts (the coverage
        filter admits) that have a modelled range, from the national scope.
        Sub-national scopes divide by this same national total: #28 is the
        share of the country's species. None when the accumulator has no
        coverage filter (legacy/unfiltered), which keeps the catalog pool.
        """
        if self.coverage_species_filter is None:
            return None
        if self.national_species_total_override is not None:
            return self.national_species_total_override
        return self.national.counted_species_with_range


# ---------------------------------------------------------------------------
# Per-scope metric value extraction (used by main.py to inject results)
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class SpeciesScopeMetrics:
    """Bundle of derived species metric values for one scope.

    Built from a ``SpeciesScopeCounts`` plus the relevant pool sizes; this is
    what main._build_metrics uses to fill in #3, #21–#27, #28.
    """
    mammals_present: int
    birds_present: int
    amphibians_present: int
    reptiles_present: int
    plants_present: int
    threatened_present: int               # #26
    endemic_present: int                  # #27
    threatened_secured: int               # #3
    pct_of_national: float                # #28: all_present / pct_denominator * 100
    species_group_coverage: dict[str, object]  # #2 details payload
    species_group_reference_outcomes: list[dict[str, object]]
    threatened_secured_reference_outcomes: list[dict[str, object]]
    # #28's denominator, and whether it is the solution's summary-CSV species
    # total (True) or the legacy unfiltered catalog pool (False).
    pct_denominator: int = 0
    pct_denominator_from_summary_csv: bool = False

    @classmethod
    def from_counts(
        cls,
        counts: SpeciesScopeCounts,
        pool_sizes: SpeciesPoolSizes,
        *,
        national_species_total: int | None = None,
    ) -> SpeciesScopeMetrics:
        """Derive one scope's species metric values.

        ``national_species_total`` is ``SpeciesAccumulator.national_species_total()``:
        the solution's summary-CSV species with a modelled range in the
        country. #28 divides by it at every scope. The UI must never show #28
        against the catalog species pool, so a filtered total of 0 fails
        closed. None (no coverage filter) keeps the legacy pool denominator.
        """
        if national_species_total is None:
            denom = pool_sizes.total_non_fish
        else:
            if national_species_total <= 0:
                raise ValueError(
                    "species_pct_of_national: the solution's summary-CSV species "
                    "total is 0, so there is no national species total to divide "
                    "by; refusing to fall back to the catalog species pool."
                )
            if counts.all_present > national_species_total:
                raise ValueError(
                    "species_pct_of_national: "
                    f"{counts.all_present} counted species are present, more than "
                    f"the solution's national species total of {national_species_total}."
                )
            denom = national_species_total
        pct = (counts.all_present / denom) * 100.0 if denom else 0.0
        return cls(
            mammals_present=counts.by_bucket["mammals"],
            birds_present=counts.by_bucket["birds"],
            amphibians_present=counts.by_bucket["amphibians"],
            reptiles_present=counts.by_bucket["reptiles"],
            plants_present=counts.by_bucket["plants"],
            threatened_present=counts.threatened_present,
            endemic_present=counts.endemic_present,
            threatened_secured=counts.threatened_secured,
            pct_of_national=pct,
            species_group_coverage=_species_group_coverage_details(counts),
            species_group_reference_outcomes=[
                {
                    "targetPercent": threshold,
                    "value": _coverage_met_count(
                        counts.reference_coverage_by_threshold[threshold]
                    ),
                    "details": _species_group_coverage_details_for_buckets(
                        counts.reference_coverage_by_threshold[threshold]
                    ),
                }
                for threshold in REFERENCE_THRESHOLDS
            ],
            threatened_secured_reference_outcomes=[
                {
                    "targetPercent": threshold,
                    "value": counts.reference_threatened_secured[threshold],
                }
                for threshold in REFERENCE_THRESHOLDS
            ],
            pct_denominator=denom,
            pct_denominator_from_summary_csv=national_species_total is not None,
        )


# ---------------------------------------------------------------------------
# Convenience helpers
# ---------------------------------------------------------------------------

def filter_records_with_pool(records: Iterable[SpeciesRecord]) -> list[SpeciesRecord]:
    """Return only records that contribute to at least one richness pool.

    Currently this matches the project decision to count only the five class
    buckets used by #21–#25.  Records with unmapped classes are excluded from
    *both* the bucket-specific counts and the all-species denominator (#28).

    The vast majority of CSV rows fall into one of the five buckets, so this
    is mostly a no-op safety filter.  If a future revision wants to broaden
    the pool, change ``CLASS_BUCKETS`` (and ``_CLASS_TO_BUCKET``) in
    ``species_taxonomy`` rather than here.
    """
    return [r for r in records if r.bucket is not None]


def _species_coverage_target_met(
    *,
    selected_area_m2: float,
    total_area_m2: float,
    target_pct: float | None,
    area_tolerance: float = 0.0,
) -> bool:
    if target_pct is None or total_area_m2 <= 0:
        return False
    if (selected_area_m2 / total_area_m2) * 100.0 >= target_pct:
        return True
    # With no tolerance this is the exact ratio test above, unchanged.
    return area_tolerance > 0 and (
        selected_area_m2 >= total_area_m2 * (target_pct / 100.0) - area_tolerance
    )


def _species_group_coverage_details(counts: SpeciesScopeCounts) -> dict[str, object]:
    return _species_group_coverage_details_for_buckets(counts.coverage_by_bucket)


def _coverage_met_count(
    coverage_by_bucket: dict[str, SpeciesCoverageCounts],
) -> int:
    return sum(count.met for count in coverage_by_bucket.values())


def _species_group_coverage_details_for_buckets(
    coverage_by_bucket: dict[str, SpeciesCoverageCounts],
) -> dict[str, object]:
    total = SpeciesCoverageCounts()
    groups: dict[str, object] = {}

    for group in CLASS_BUCKETS:
        group_count = coverage_by_bucket[group]
        if group_count.total == 0:
            continue
        total.met += group_count.met
        total.total += group_count.total
        groups[group] = {
            "label": _GROUP_LABELS[group],
            **group_count.as_dict(),
            "iucnStatusBreakdown": {
                status: group_count.by_status[status].as_dict()
                for status in IUCN_STATUS_ORDER
                if status in group_count.by_status and group_count.by_status[status].total > 0
            },
        }

    return {
        "summary": total.as_dict(),
        "groups": groups,
    }


def _normalize_iucn_status(value: str) -> str:
    status = value.strip().upper()
    if status in {"CR", "EN", "VU", "NT", "LC", "DD"}:
        return status
    if status:
        return "other"
    return "unknown"
