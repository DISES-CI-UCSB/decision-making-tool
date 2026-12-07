from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pytest

from summary_species_coverage import (
    compute_species_group_coverage_details,
    load_summary_csv_species_membership,
    normalize_summary_class,
)

# Real per-solution summary CSVs (see backend/data/metrics/cache/tier1/*.csv)
# use "feature_type" and "absolute_held_km2", not "type"/"absolute_held" —
# this header mirrors the real schema so these tests would have caught the
# UCS-205 column-name mismatch instead of passing against a fictional one.
_HEADER = (
    "feature,met,total_amount,absolute_target,absolute_held,absolute_shortfall,"
    "relative_target,relative_held,relative_shortfall,scenario,absolute_held_km2,"
    "feature_type,class"
)


@dataclass(frozen=True)
class _Record:
    scientific_name: str
    iucn_status: str


def _record(name: str, csv_class: str, iucn_status: str) -> _Record:
    assert normalize_summary_class(csv_class) is not None
    return _Record(scientific_name=name, iucn_status=iucn_status)


def test_compute_species_group_coverage_details_counts_groups_and_iucn(tmp_path: Path):
    summary_csv = tmp_path / "solution_summary.csv"
    summary_csv.write_text(
        "\n".join([
            _HEADER,
            "Panthera onca,true,1,1,1,0,30,30,0,demo,1,species,Mammalia",
            "Ara macao,false,1,1,0,1,30,10,20,demo,0,species,Aves",
            "Boa constrictor,true,1,1,1,0,30,30,0,demo,1,species,Squamata",
            "Crocodylus acutus,false,1,1,0,1,30,0,30,demo,0,species,Crocodylia",
            "Plantus example,true,1,1,1,0,30,30,0,demo,1,species,Magnoliospida",
            "Unknown species,true,1,1,1,0,30,30,0,demo,1,species,Mammalia",
            "Forest,false,1,1,0,1,30,0,30,demo,0,ecosystem,Ecosystem",
        ])
        + "\n",
        encoding="utf-8",
    )
    records = [
        _record("Panthera onca", "Mammalia", "NT"),
        _record("Ara macao", "Aves", "LC"),
        _record("Boa constrictor", "Squamata", "VU"),
        _record("Crocodylus acutus", "Crocodylia", "CR"),
        _record("Plantus example", "Magnoliopsida", "DD"),
    ]

    details = compute_species_group_coverage_details(summary_csv, records)

    assert details is not None
    assert details["summary"] == {"metSpeciesCount": 4, "totalSpeciesCount": 6}
    assert details["groups"]["mammals"]["metSpeciesCount"] == 2
    assert details["groups"]["mammals"]["totalSpeciesCount"] == 2
    assert details["groups"]["mammals"]["iucnStatusBreakdown"]["NT"] == {
        "metSpeciesCount": 1,
        "totalSpeciesCount": 1,
    }
    assert details["groups"]["mammals"]["iucnStatusBreakdown"]["unknown"] == {
        "metSpeciesCount": 1,
        "totalSpeciesCount": 1,
    }
    assert details["groups"]["reptiles"]["metSpeciesCount"] == 1
    assert details["groups"]["reptiles"]["totalSpeciesCount"] == 2
    assert details["groups"]["plants"]["metSpeciesCount"] == 1
    assert details["unmatchedSpeciesCount"] == 1
    assert details["ignoredSpeciesRowCount"] == 0


def test_compute_species_group_coverage_details_returns_none_without_species_rows(tmp_path: Path):
    summary_csv = tmp_path / "solution_summary.csv"
    summary_csv.write_text(
        "feature,met,scenario,feature_type,class\nForest,true,demo,ecosystem,Ecosystem\n",
        encoding="utf-8",
    )

    assert compute_species_group_coverage_details(summary_csv, []) is None


def test_load_summary_csv_species_membership_matches_summary_csv_species_count(
    tmp_path: Path,
):
    """The species count must come from the summary CSV, not a larger species list.

    Mirrors UCS-205: a species the Mesa species list carries but the summary
    CSV omits (here, "Extra species") must not be included.
    """
    summary_csv = tmp_path / "solution_summary.csv"
    summary_csv.write_text(
        "\n".join(
            [
                _HEADER,
                "Panthera onca,true,1,1,1,0,30,30,0,demo,1,species,Mammalia",
                "Ara macao,false,1,1,0,1,30,10,20,demo,0,species,Aves",
                "Forest,false,1,1,0,1,30,0,30,demo,0,ecosystem,Ecosystem",
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    membership = load_summary_csv_species_membership(summary_csv)

    assert membership.included_names == {"panthera onca", "ara macao"}
    assert membership.should_include("Panthera onca")
    assert membership.should_include("Ara macao")
    # "Extra species" is in a wider Mesa species list but absent from the
    # summary CSV, so it must not count toward the breakdown.
    assert not membership.should_include("Extra species")


def test_load_summary_csv_species_membership_omits_met_target_yet_zero_km2_coverage(
    tmp_path: Path,
):
    """met==true with zero held km² is a contradiction; omit it entirely."""
    summary_csv = tmp_path / "solution_summary.csv"
    summary_csv.write_text(
        "\n".join(
            [
                _HEADER,
                # Contradictory: met is true but absolute_held_km2 is 0.
                "Boa constrictor,true,1,1,0,1,30,0,30,demo,0,species,Squamata",
                # Consistent: met true with positive held coverage.
                "Panthera onca,true,1,1,1,0,30,30,0,demo,1,species,Mammalia",
                # met false with zero held coverage is not a contradiction.
                "Ara macao,false,1,1,0,1,30,0,30,demo,0,species,Aves",
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    membership = load_summary_csv_species_membership(summary_csv)

    assert membership.included_names == {"boa constrictor", "panthera onca", "ara macao"}
    assert not membership.should_include("Boa constrictor")
    assert membership.should_include("Panthera onca")
    assert membership.should_include("Ara macao")


def test_load_summary_csv_species_membership_uses_relative_held_when_km2_column_missing(
    tmp_path: Path,
):
    """Older/alternate formats without absolute_held_km2 fall back to relative_held."""
    summary_csv = tmp_path / "solution_summary.csv"
    summary_csv.write_text(
        "\n".join(
            [
                "feature,met,relative_held,scenario,feature_type,class",
                "Boa constrictor,true,0,demo,species,Squamata",
                "Panthera onca,true,0.4,demo,species,Mammalia",
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    membership = load_summary_csv_species_membership(summary_csv)

    assert not membership.should_include("Boa constrictor")
    assert membership.should_include("Panthera onca")


def test_load_summary_csv_species_membership_against_a_real_cached_summary_csv():
    """Regression guard, not just a synthetic fixture.

    A hand-written fixture using the wrong column names (``type`` /
    ``absolute_held``) passed every test while silently reading zero species
    from every real summary CSV (UCS-205) — real files use ``feature_type`` /
    ``absolute_held_km2``. This runs the loader against one real cached file
    so that exact class of bug can't quietly return. Skips where the shared
    local metrics cache isn't present (e.g. CI).
    """
    real_summary_csv = (
        Path(__file__).resolve().parents[2] / "cache" / "tier1" / "0005002dbaa0f04c.csv"
    )
    if not real_summary_csv.is_file():
        pytest.skip("shared metrics cache is not present in this environment")

    membership = load_summary_csv_species_membership(real_summary_csv)

    # This real file reports exactly 8,129 species rows with a mapped class;
    # the bug this guards against would silently read 0.
    assert len(membership.included_names) > 1000


def test_load_summary_csv_species_membership_ignores_unmapped_class_rows(tmp_path: Path):
    summary_csv = tmp_path / "solution_summary.csv"
    summary_csv.write_text(
        "\n".join(
            [
                _HEADER,
                "Weird thing,true,1,1,1,0,30,30,0,demo,1,species,NotAClass",
                "Panthera onca,true,1,1,1,0,30,30,0,demo,1,species,Mammalia",
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    membership = load_summary_csv_species_membership(summary_csv)

    assert membership.included_names == {"panthera onca"}
    assert not membership.should_include("Weird thing")
