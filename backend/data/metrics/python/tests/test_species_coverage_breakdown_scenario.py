"""UCS-205 scenario walkthrough: run with ``pytest -s -v -k scenario`` to read
the printed report. This test exists to be read, not just to pass — it is a
human-checkable narration of the two policy decisions behind the Species
Coverage Breakdown (metric #2) fix, run against a small made-up catalog so the
before/after numbers fit on screen.

Decision 1 — the summary CSV is the source of truth for *which* species count.
A species can have a modeled range (a GeoTIFF / sparse matrix) in the Mesa
species catalog without being listed in a given solution's summary CSV. If the
science team's summary CSV doesn't mention a species, the breakdown doesn't
count it either — even though we technically have range data for it.

Decision 2 — a summary CSV row that claims a species met its target while
reporting 0 km^2 of held coverage is treated as a science-team data error, not
a real result, and the species is dropped entirely (neither met nor not-met).
"""

from __future__ import annotations

from calculators.species import SpeciesAccumulator
from species_data import SpeciesPoolSizes, SpeciesRecord
from species_target_policy import SpeciesTargetPolicy
from summary_species_coverage import load_summary_csv_species_membership

_TARGET_PCT = 30.0

# name -> (bucket, selected_km2, total_km2): the raster-computed range overlap
# every species in the wider Mesa catalog has, independent of the summary CSV.
_CATALOG = {
    "Panthera onca": ("mammals", 40.0, 100.0),       # 40% >= 30% -> meets target
    "Ara macao": ("birds", 5.0, 100.0),              # 5% < 30% -> falls short
    "Aotus lemurinus": ("mammals", 35.0, 100.0),     # 35% >= 30% -> meets target
    "Felis catus": ("mammals", 50.0, 100.0),         # has range data, but...
    "Boa constrictor": ("reptiles", 0.0, 100.0),     # ...and this one too, see below
}

# The summary CSV the science team shipped for this solution. Notice it has no
# row for "Felis catus" at all, and its "Boa constrictor" row claims met=true
# with zero held coverage even though every other field says 0/100.
_SUMMARY_CSV = """feature,met,total_amount,absolute_target,absolute_held,absolute_shortfall,relative_target,relative_held,relative_shortfall,scenario,absolute_held_km2,feature_type,class
Panthera onca,true,100,30,40,0,30,40,0,demo,40,species,Mammalia
Ara macao,false,100,30,5,25,30,5,25,demo,5,species,Aves
Aotus lemurinus,true,100,30,35,0,30,35,0,demo,35,species,Mammalia
Boa constrictor,true,100,30,0,30,30,0,30,demo,0,species,Squamata
"""


def _record(name: str, bucket: str) -> SpeciesRecord:
    return SpeciesRecord(
        scientific_name=name,
        csv_class="",
        iucn_status="LC",
        range_km2=100.0,
        bucket=bucket,
        threatened=False,
    )


def test_scenario_species_coverage_breakdown_count_matches_summary_csv(tmp_path):
    summary_csv = tmp_path / "solution_summary.csv"
    summary_csv.write_text(_SUMMARY_CSV, encoding="utf-8")

    membership = load_summary_csv_species_membership(summary_csv)
    accumulator = SpeciesAccumulator(
        target_pct=_TARGET_PCT,
        pool_sizes=SpeciesPoolSizes(total_non_fish=5, threatened_total=0, by_bucket={}),
        target_policy=SpeciesTargetPolicy(
            kind="scalar", scalar_target_pct=_TARGET_PCT, targets_by_species={}, provenance=None
        ),
        coverage_species_filter=membership.should_include,
    )

    print("\nUCS-205 scenario: 5 species have range data; the summary CSV lists 4.\n")
    print(f"{'species':<18}{'in summary CSV?':<18}{'contradiction?':<16}{'counted?':<10}")
    for name, (bucket, selected_km2, total_km2) in _CATALOG.items():
        in_csv = name.lower() in membership.included_names
        contradictory = name.lower() in membership.contradictory_names
        counted = membership.should_include(name)
        print(f"{name:<18}{str(in_csv):<18}{str(contradictory):<16}{str(counted):<10}")
        accumulator.record_species_national(_record(name, bucket), selected_km2, total_km2)

    summary = {
        bucket: accumulator.national.coverage_by_bucket[bucket].as_dict()
        for bucket in ("mammals", "birds", "reptiles")
        if accumulator.national.coverage_by_bucket[bucket].total > 0
    }
    print(f"\nFinal Species Coverage Breakdown, by taxon: {summary}")

    # Decision 1: "Felis catus" has range data but no summary CSV row -> dropped.
    assert "felis catus" not in membership.included_names
    assert not membership.should_include("Felis catus")
    # Decision 2: "Boa constrictor" is listed but contradictory -> dropped too.
    assert "boa constrictor" in membership.included_names
    assert not membership.should_include("Boa constrictor")

    # Only the 3 consistent species count: 2 meet target (Panthera, Aotus),
    # 1 falls short (Ara macao). Mammals: 2 met of 2 counted. Birds: 0 of 1.
    # Reptiles: nothing counted at all (Boa constrictor's only reptile row
    # was dropped as contradictory).
    assert summary["mammals"] == {"metSpeciesCount": 2, "totalSpeciesCount": 2}
    assert summary["birds"] == {"metSpeciesCount": 0, "totalSpeciesCount": 1}
    assert "reptiles" not in summary
