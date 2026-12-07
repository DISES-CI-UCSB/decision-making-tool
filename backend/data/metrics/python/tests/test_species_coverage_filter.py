"""Pin UCS-205: species_group_coverage counts must match the summary CSV.

``SpeciesAccumulator.coverage_species_filter`` gates which species enter
``coverage_by_bucket`` (metric #2, Species Coverage Breakdown). It must not
affect the other species metrics (richness, threatened, endemic) that are
computed from the full Mesa species list.
"""

from __future__ import annotations

import hashlib

import pytest

import main as pipeline
from calculators.species import SpeciesAccumulator, SpeciesScopeMetrics
from local_io import CachedDownload
from species_data import SpeciesPoolSizes, SpeciesRecord, compute_pool_sizes
from species_target_policy import SpeciesTargetPolicy
from summary_metadata import SummaryMetadataError


def _record(name: str, bucket: str = "mammals", iucn_status: str = "LC") -> SpeciesRecord:
    return SpeciesRecord(
        scientific_name=name,
        csv_class="Mammalia",
        iucn_status=iucn_status,
        range_km2=100.0,
        bucket=bucket,
        threatened=False,
    )


def _pool_sizes() -> SpeciesPoolSizes:
    return SpeciesPoolSizes(total_non_fish=2, threatened_total=0, by_bucket={"mammals": 2})


def _scalar_policy(target_pct: float = 30.0) -> SpeciesTargetPolicy:
    return SpeciesTargetPolicy(
        kind="scalar", scalar_target_pct=target_pct, targets_by_species={}, provenance=None
    )


def test_unfiltered_accumulator_counts_every_species_with_a_bucket():
    """Baseline: with no filter, every species with range and a bucket counts."""
    accumulator = SpeciesAccumulator(
        target_pct=30.0, pool_sizes=_pool_sizes(), target_policy=_scalar_policy()
    )
    accumulator.record_species_national(_record("Panthera onca"), 40.0, 100.0)
    accumulator.record_species_national(_record("Felis catus"), 40.0, 100.0)

    summary = accumulator.national.coverage_by_bucket["mammals"].as_dict()
    assert summary == {"metSpeciesCount": 2, "totalSpeciesCount": 2}


def test_coverage_filter_restricts_species_count_to_summary_csv_membership():
    """A species absent from the summary CSV must not count (UCS-205)."""
    only_panthera = (lambda name: name == "Panthera onca")
    accumulator = SpeciesAccumulator(
        target_pct=30.0,
        pool_sizes=_pool_sizes(),
        target_policy=_scalar_policy(),
        coverage_species_filter=only_panthera,
    )
    accumulator.record_species_national(_record("Panthera onca"), 40.0, 100.0)
    # Present in the wider Mesa species list, but not in the summary CSV.
    accumulator.record_species_national(_record("Felis catus"), 40.0, 100.0)

    summary = accumulator.national.coverage_by_bucket["mammals"].as_dict()
    assert summary == {"metSpeciesCount": 1, "totalSpeciesCount": 1}


def test_coverage_filter_omits_contradictory_species_entirely():
    """A species excluded by the filter (e.g. 0-km2 contradiction) counts nowhere."""
    none_included = (lambda _name: False)
    accumulator = SpeciesAccumulator(
        target_pct=30.0,
        pool_sizes=_pool_sizes(),
        target_policy=_scalar_policy(),
        coverage_species_filter=none_included,
    )
    # Would otherwise meet its target (40/100 >= 30%).
    accumulator.record_species_national(_record("Boa constrictor", bucket="reptiles"), 40.0, 100.0)

    summary = accumulator.national.coverage_by_bucket["reptiles"].as_dict()
    assert summary == {"metSpeciesCount": 0, "totalSpeciesCount": 0}


def test_coverage_filter_does_not_affect_richness_or_presence_counts():
    """Only #2's coverage breakdown is gated; richness/presence stay on the full list."""
    excluded = (lambda _name: False)
    accumulator = SpeciesAccumulator(
        target_pct=30.0,
        pool_sizes=_pool_sizes(),
        target_policy=_scalar_policy(),
        coverage_species_filter=excluded,
    )
    sp = _record("Felis catus")
    accumulator.record_species_national(sp, 40.0, 100.0)

    metrics = SpeciesScopeMetrics.from_counts(accumulator.national, _pool_sizes())
    assert metrics.mammals_present == 1
    coverage_summary = metrics.species_group_coverage["summary"]
    assert coverage_summary == {"metSpeciesCount": 0, "totalSpeciesCount": 0}


def test_coverage_filter_applies_to_sub_national_recording():
    import numpy as np

    excluded = (lambda _name: False)
    accumulator = SpeciesAccumulator(
        target_pct=30.0,
        pool_sizes=_pool_sizes(),
        target_policy=_scalar_policy(),
        coverage_species_filter=excluded,
    )
    accumulator.init_sub({"departments": 1})
    sp = _record("Felis catus")
    accumulator.record_species_sub_level(
        sp,
        "departments",
        sel_per_boundary=np.array([40.0]),
        total_per_boundary=np.array([100.0]),
    )

    boundary_counts = accumulator.sub["departments"][0]
    summary = boundary_counts.coverage_by_bucket["mammals"].as_dict()
    assert summary == {"metSpeciesCount": 0, "totalSpeciesCount": 0}
    # Presence is unaffected by the coverage filter.
    assert boundary_counts.by_bucket["mammals"] == 1


# ---------------------------------------------------------------------------
# main._resolve_species_coverage_filter: a missing summary CSV is a data
# problem (the science team didn't ship one for this solution), not a case to
# silently fall back to unfiltered counting for (UCS-205).
# ---------------------------------------------------------------------------

def test_resolve_species_coverage_filter_raises_when_summary_unavailable(tmp_path):
    solution = {"id": "demo", "_metricsSummaryUnavailable": True}

    with pytest.raises(SummaryMetadataError):
        pipeline._resolve_species_coverage_filter(solution, tmp_path, False)


def test_resolve_species_coverage_filter_raises_when_no_summary_csv_url(tmp_path):
    solution = {"id": "demo"}

    with pytest.raises(SummaryMetadataError):
        pipeline._resolve_species_coverage_filter(solution, tmp_path, False)


def test_resolve_species_coverage_filter_propagates_download_failure(tmp_path, monkeypatch):
    solution = {"id": "demo", "_resolvedSummaryCsvUrl": "fixture://summary.csv"}

    def _boom(*_args, **_kwargs):
        raise OSError("network is down")

    monkeypatch.setattr(pipeline, "cached_download", _boom)

    with pytest.raises(OSError):
        pipeline._resolve_species_coverage_filter(solution, tmp_path, False)


def test_resolve_species_coverage_filter_returns_working_filter_on_success(
    tmp_path, monkeypatch
):
    summary_csv = tmp_path / "solution_summary.csv"
    summary_csv.write_text(
        "\n".join(
            [
                "feature,met,absolute_held_km2,scenario,feature_type,class",
                "Panthera onca,true,1,demo,species,Mammalia",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    solution = {"id": "demo", "_resolvedSummaryCsvUrl": "fixture://summary.csv"}
    monkeypatch.setattr(
        pipeline,
        "cached_download",
        lambda *_args, **_kwargs: CachedDownload(
            url="fixture://summary.csv", path=summary_csv, sha256="a" * 64, bytes=1
        ),
    )

    coverage_filter = pipeline._resolve_species_coverage_filter(solution, tmp_path, False)

    assert coverage_filter("Panthera onca")
    assert not coverage_filter("Felis catus")


# ---------------------------------------------------------------------------
# SIRAP solutions: the filter comes from the packet's checksum-pinned
# authoritativeSummary CSV, which uses the same schema as national summaries.
# ---------------------------------------------------------------------------

_SIRAP_SUMMARY_CSV = (
    "feature,met,absolute_held_km2,scenario,feature_type,class\n"
    "Panthera onca,TRUE,4.5,demo,species,Mammalia\n"
    "Boa constrictor,TRUE,0,demo,species,Squamata\n"
    "paramos,TRUE,10,demo,strategic ecosystem,NA\n"
)


def _sirap_solution(tmp_path, summary_text=_SIRAP_SUMMARY_CSV, sha256=None):
    summary_csv = tmp_path / "sirap.summary.csv"
    summary_csv.write_text(summary_text, encoding="utf-8")
    digest = sha256 or hashlib.sha256(summary_csv.read_bytes()).hexdigest()
    return {
        "id": "sirap-demo",
        "scope": "sirap",
        "regionalInputPacket": {
            "authoritativeSummary": {
                "url": summary_csv.as_uri(),
                "sha256": digest,
                "schema": "prioritizr-summary-v1",
            }
        },
    }


def test_resolve_species_coverage_filter_uses_sirap_authoritative_summary(tmp_path):
    coverage_filter = pipeline._resolve_species_coverage_filter(
        _sirap_solution(tmp_path), tmp_path / "cache", False
    )

    assert coverage_filter("Panthera onca")
    assert not coverage_filter("Felis catus")
    assert not coverage_filter("Boa constrictor")


def test_resolve_species_coverage_filter_raises_when_sirap_summary_missing(tmp_path):
    solution = {"id": "sirap-demo", "scope": "sirap", "regionalInputPacket": {}}

    with pytest.raises(SummaryMetadataError):
        pipeline._resolve_species_coverage_filter(solution, tmp_path, False)


def test_resolve_species_coverage_filter_rejects_sirap_summary_checksum_mismatch(tmp_path):
    from local_io import DownloadError

    solution = _sirap_solution(tmp_path, sha256="0" * 64)

    with pytest.raises(DownloadError):
        pipeline._resolve_species_coverage_filter(solution, tmp_path / "cache", False)


# ---------------------------------------------------------------------------
# Microbatch execution: each member gets its own solution's filter, and a
# missing summary CSV fails only that member.
# ---------------------------------------------------------------------------

def _microbatch_policies():
    return {
        solution_id: SpeciesTargetPolicy(
            kind="scalar", scalar_target_pct=30.0, targets_by_species={}, provenance=None
        )
        for solution_id in ("first", "second")
    }


def test_microbatch_members_get_their_own_solution_coverage_filter():
    filters = {
        "first": lambda name: name == "Panthera onca",
        "second": lambda name: name == "Felis catus",
    }

    _sinks, accumulators, failures = pipeline._initialize_species_microbatch_members(
        ordered_ids=["first", "second"],
        target_policies=_microbatch_policies(),
        pool_sizes=compute_pool_sizes([_record("Panthera onca")]),
        species_expected=1,
        sub_sizes={},
        sink_factory=lambda *_args: None,
        coverage_filter_factory=filters.__getitem__,
    )

    assert failures == {}
    for accumulator in accumulators:
        accumulator.record_species_national(_record("Panthera onca"), 40.0, 100.0)
    first, second = (a.national.coverage_by_bucket["mammals"].total for a in accumulators)
    assert (first, second) == (1, 0)


def test_microbatch_member_without_summary_csv_fails_alone():
    def coverage_filter_factory(solution_id):
        if solution_id == "second":
            raise SummaryMetadataError("no summary CSV")
        return lambda _name: True

    _sinks, accumulators, failures = pipeline._initialize_species_microbatch_members(
        ordered_ids=["first", "second"],
        target_policies=_microbatch_policies(),
        pool_sizes=compute_pool_sizes([_record("Panthera onca")]),
        species_expected=1,
        sub_sizes={},
        sink_factory=lambda *_args: None,
        coverage_filter_factory=coverage_filter_factory,
    )

    assert [value is not None for value in accumulators] == [True, False]
    assert list(failures) == ["second"]
    assert "no summary CSV" in failures["second"][0]


def test_resolve_species_coverage_filter_uses_pinned_universe_when_csv_lists_no_species(
    tmp_path, monkeypatch
):
    """Ecosystem-only solutions report species as a post-hoc outcome (UCS-205).

    Their summary CSV has no species rows, so they count the pinned species
    universe instead of nothing (and never the wider range catalog).
    """
    summary_csv = tmp_path / "ecosystem_only_summary.csv"
    summary_csv.write_text(
        "feature,met,relative_held,feature_type,class\n"
        "Forest,TRUE,0.2,ecosystem,NA\n",
        encoding="utf-8",
    )
    solution = {"id": "demo", "_resolvedSummaryCsvUrl": "fixture://summary.csv"}
    monkeypatch.setattr(
        pipeline,
        "cached_download",
        lambda *_args, **_kwargs: CachedDownload(
            url="fixture://summary.csv", path=summary_csv, sha256="a" * 64, bytes=1
        ),
    )

    coverage_filter = pipeline._resolve_species_coverage_filter(solution, tmp_path, False)

    assert coverage_filter("Panthera onca")
    assert not coverage_filter("Felis catus")
