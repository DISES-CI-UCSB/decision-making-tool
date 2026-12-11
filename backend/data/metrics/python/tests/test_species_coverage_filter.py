"""Pin UCS-205/UCS-410: species counts must match the summary CSV.

``SpeciesAccumulator.coverage_species_filter`` gates which species enter
``coverage_by_bucket`` (metric #2, Species Coverage Breakdown), the present
counts (richness #21-#25, threatened #26, endemic #27, threatened secured #3)
and both sides of % of National Species Total (#28). The UI never shows a
species number against the wider catalog species pool.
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


def _threatened_endemic(name: str) -> SpeciesRecord:
    return SpeciesRecord(
        scientific_name=name,
        csv_class="Mammalia",
        iucn_status="EN",
        range_km2=100.0,
        bucket="mammals",
        threatened=True,
        endemic=True,
    )


def test_coverage_filter_gates_richness_and_presence_counts():
    """A species the summary CSV rejects counts in no present count (UCS-410)."""
    only_panthera = (lambda name: name == "Panthera onca")
    accumulator = SpeciesAccumulator(
        target_pct=30.0,
        pool_sizes=_pool_sizes(),
        target_policy=_scalar_policy(),
        coverage_species_filter=only_panthera,
    )
    accumulator.record_species_national(_threatened_endemic("Panthera onca"), 40.0, 100.0)
    # Present and meeting its target, but not in the summary CSV.
    accumulator.record_species_national(_threatened_endemic("Felis catus"), 40.0, 100.0)

    metrics = SpeciesScopeMetrics.from_counts(
        accumulator.national,
        _pool_sizes(),
        national_species_total=accumulator.national_species_total(),
    )
    assert metrics.mammals_present == 1
    assert metrics.threatened_present == 1
    assert metrics.endemic_present == 1
    assert metrics.threatened_secured == 1
    assert accumulator.national.all_present == 1
    coverage_summary = metrics.species_group_coverage["summary"]
    assert coverage_summary == {"metSpeciesCount": 1, "totalSpeciesCount": 1}


def test_pct_of_national_divides_by_summary_csv_species_with_range():
    """#28 is present / (summary-CSV species with a range), never the pool."""
    in_csv = {"Panthera onca", "Puma concolor", "Tapirus terrestris"}
    accumulator = SpeciesAccumulator(
        target_pct=30.0,
        pool_sizes=SpeciesPoolSizes(total_non_fish=5, threatened_total=0, by_bucket={"mammals": 5}),
        target_policy=_scalar_policy(),
        coverage_species_filter=in_csv.__contains__,
    )
    accumulator.record_species_national(_record("Panthera onca"), 40.0, 100.0)  # present
    accumulator.record_species_national(_record("Puma concolor"), 0.0, 100.0)  # range only
    accumulator.record_species_national(_record("Tapirus terrestris"), 0.0, 0.0)  # no range
    accumulator.record_species_national(_record("Felis catus"), 40.0, 100.0)  # not in CSV
    accumulator.record_species_national(_record("Canis lupus"), 0.0, 100.0)  # not in CSV

    assert accumulator.national_species_total() == 2
    metrics = SpeciesScopeMetrics.from_counts(
        accumulator.national,
        accumulator.pool_sizes,
        national_species_total=accumulator.national_species_total(),
    )
    assert metrics.pct_of_national == pytest.approx(50.0)  # 1 / 2, not 2 / 5
    assert metrics.pct_denominator == 2
    assert metrics.pct_denominator_from_summary_csv
    definition = next(
        d for d in pipeline.computable_metrics() if d.metric_id == "species_pct_of_national"
    )
    row = pipeline.render_national_species_metric(definition, metrics, _scalar_policy(), None)
    assert row["value"] == pytest.approx(50.0)
    assert "2 summary-CSV species" in row["notes"]
    assert "8,300" not in row["notes"]


def test_sub_national_pct_of_national_divides_by_the_national_total():
    import numpy as np

    in_csv = {"Panthera onca", "Puma concolor"}
    accumulator = SpeciesAccumulator(
        target_pct=30.0,
        pool_sizes=SpeciesPoolSizes(total_non_fish=3, threatened_total=0, by_bucket={"mammals": 3}),
        target_policy=_scalar_policy(),
        coverage_species_filter=in_csv.__contains__,
    )
    accumulator.init_sub({"departments": 2})
    for name, national, per_boundary in (
        ("Panthera onca", (40.0, 100.0), ([40.0, 0.0], [60.0, 40.0])),
        ("Puma concolor", (0.0, 50.0), ([0.0, 0.0], [0.0, 50.0])),
        ("Felis catus", (10.0, 10.0), ([0.0, 10.0], [0.0, 10.0])),  # not in CSV
    ):
        record = _record(name)
        accumulator.record_species_national(record, *national)
        accumulator.record_species_sub_level(
            record,
            "departments",
            sel_per_boundary=np.array(per_boundary[0]),
            total_per_boundary=np.array(per_boundary[1]),
        )

    total = accumulator.national_species_total()
    assert total == 2
    first, second = (
        SpeciesScopeMetrics.from_counts(
            counts, accumulator.pool_sizes, national_species_total=total
        )
        for counts in accumulator.sub["departments"]
    )
    assert first.pct_of_national == pytest.approx(50.0)
    # Felis catus is present here but not in the summary CSV.
    assert second.pct_of_national == 0.0
    assert second.mammals_present == 0


def test_pct_of_national_fails_closed_without_a_summary_csv_total():
    accumulator = SpeciesAccumulator(
        target_pct=30.0,
        pool_sizes=_pool_sizes(),
        target_policy=_scalar_policy(),
        coverage_species_filter=lambda _name: False,
    )
    accumulator.record_species_national(_record("Felis catus"), 40.0, 100.0)

    assert accumulator.national_species_total() == 0
    with pytest.raises(ValueError, match="catalog species pool"):
        SpeciesScopeMetrics.from_counts(
            accumulator.national, _pool_sizes(), national_species_total=0
        )


def test_unfiltered_pct_of_national_keeps_the_pool_denominator():
    """No coverage filter (legacy/unfiltered tests): #28 still divides by the pool."""
    accumulator = SpeciesAccumulator(
        target_pct=30.0, pool_sizes=_pool_sizes(), target_policy=_scalar_policy()
    )
    accumulator.record_species_national(_record("Panthera onca"), 40.0, 100.0)

    assert accumulator.national_species_total() is None
    metrics = SpeciesScopeMetrics.from_counts(
        accumulator.national,
        _pool_sizes(),
        national_species_total=accumulator.national_species_total(),
    )
    assert metrics.pct_of_national == pytest.approx(50.0)  # 1 / pool of 2
    assert metrics.pct_denominator == 2
    assert not metrics.pct_denominator_from_summary_csv
    assert metrics.mammals_present == 1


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
    # Presence follows the summary CSV too (UCS-410).
    assert boundary_counts.by_bucket["mammals"] == 0
    assert boundary_counts.all_present == 0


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


@pytest.mark.parametrize("kind", ["scalar", "dual_reference"])
def test_zero_range_species_are_left_out_of_national_species_totals(kind):
    """A species with no modelled range counts in no #2 total (UCS-410).

    Ecosystem-only solutions (dual_reference) count the pinned species
    universe, which lists 6 species with 0 km2 range; counting them as "not
    met" showed 8,129 species while #28 divided by 8,123.
    """
    policy = (
        _scalar_policy()
        if kind == "scalar"
        else SpeciesTargetPolicy("dual_reference", None, {}, {"kind": "dual_reference"})
    )
    accumulator = SpeciesAccumulator(
        target_pct=policy.scalar_target_pct,
        pool_sizes=_pool_sizes(),
        target_policy=policy,
        coverage_species_filter=lambda _name: True,
    )
    accumulator.record_species_national(_record("Panthera onca"), 40.0, 100.0)
    accumulator.record_species_national(_record("Felis catus"), 0.0, 0.0)

    metrics = SpeciesScopeMetrics.from_counts(
        accumulator.national,
        _pool_sizes(),
        national_species_total=accumulator.national_species_total(),
    )
    assert accumulator.national_species_total() == 1
    if kind == "scalar":
        assert metrics.species_group_coverage["summary"] == {
            "metSpeciesCount": 1,
            "totalSpeciesCount": 1,
        }
    else:
        assert [
            outcome["details"]["summary"]["totalSpeciesCount"]
            for outcome in metrics.species_group_reference_outcomes
        ] == [1, 1]
