from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from species_universe import (
    SpeciesUniverseError,
    build_species_universe,
    build_zero_range_species,
    load_pinned_species_universe,
    load_pinned_zero_range_species,
    load_species_universe,
    render_species_universe,
    universe_zero_range_names,
)

_HEADER = "feature,met,relative_held,absolute_held_km2,feature_type,class"


def _csv(tmp_path: Path, name: str, rows: list[str]) -> tuple[str, Path]:
    path = tmp_path / name
    path.write_text("\n".join([_HEADER, *rows]) + "\n", encoding="utf-8")
    return name, path


def test_universe_is_the_union_of_species_rows_across_summary_csvs(tmp_path):
    document = build_species_universe(
        [
            _csv(tmp_path, "esprep.csv", [
                "Panthera onca,TRUE,0.4,40,species,Mammalia",
                "Ara macao,TRUE,0,0,species,Aves",
                "paramos,TRUE,1,10,strategic ecosystem,NA",
                "Weird thing,TRUE,1,1,species,NotAClass",
            ]),
            _csv(tmp_path, "esprn.csv", [
                "Panthera onca,FALSE,0.1,10,species,Mammalia",
                "Magnolia sp,TRUE,0.5,5,species,Magnoliopsida_2",
            ]),
            _csv(tmp_path, "ecosystem-only.csv", ["Forest,TRUE,0.2,20,ecosystem,NA"]),
        ]
    )

    assert document["speciesCount"] == 3
    assert document["byGroup"] == {
        "mammals": 1, "birds": 1, "amphibians": 0, "reptiles": 0, "plants": 1,
    }
    assert [entry["scientificName"] for entry in document["species"]] == [
        "Ara macao", "Magnolia sp", "Panthera onca",
    ]
    assert [source["source"] for source in document["sources"]] == ["esprep.csv", "esprn.csv"]


def test_a_species_with_conflicting_groups_across_csvs_is_rejected(tmp_path):
    with pytest.raises(SpeciesUniverseError, match="Panthera onca"):
        build_species_universe(
            [
                _csv(tmp_path, "a.csv", ["Panthera onca,TRUE,0.4,40,species,Mammalia"]),
                _csv(tmp_path, "b.csv", ["Panthera onca,TRUE,0.4,40,species,Aves"]),
            ]
        )


def test_rendered_universe_loads_back_and_rejects_a_checksum_mismatch(tmp_path):
    document = build_species_universe(
        [_csv(tmp_path, "a.csv", ["Panthera onca,TRUE,0.4,40,species,Mammalia"])]
    )
    path = tmp_path / "universe.json"
    path.write_bytes(render_species_universe(document))
    sha256 = hashlib.sha256(path.read_bytes()).hexdigest()

    universe = load_species_universe(path, sha256)

    assert universe.should_include("Panthera onca")
    assert not universe.should_include("Felis catus")
    with pytest.raises(SpeciesUniverseError, match="SHA-256"):
        load_species_universe(path, "0" * 64)


def test_the_release_contract_pins_the_8129_species_the_summary_csvs_list():
    """Guards the committed pin: path, checksum and count agree (UCS-205)."""
    universe = load_pinned_species_universe()

    assert len(universe.included_names) == 8129
    assert universe.contradictory_names == frozenset()


_RANGE_HEADER = "feature,met,absolute_held_km2,total_amount,feature_type,class"


def _ranged_universe(tmp_path: Path) -> tuple[dict, dict[str, Path]]:
    sources = {}
    for name, rows in (
        ("national.csv", [
            "Ara macao,TRUE,9,30,species,Aves",
            "No range,FALSE,0,0,species,Aves",
            "Regional gap,FALSE,0,50,species,Aves",
            "Unknown range,FALSE,0,NA,species,Aves",
        ]),
        ("sirap.csv", [
            "No range,FALSE,0,0,species,Aves",
            "Regional gap,FALSE,0,0,species,Aves",
            "Unknown range,FALSE,0,0,species,Aves",
        ]),
    ):
        path = tmp_path / name
        path.write_text("\n".join([_RANGE_HEADER, *rows]) + "\n", encoding="utf-8")
        sources[name] = path
    universe = build_species_universe(list(sources.items()))
    return universe, sources


def test_zero_range_species_have_no_range_in_any_universe_source(tmp_path):
    universe, sources = _ranged_universe(tmp_path)
    # A regional 0 does not make a species zero-range; NA is not 0.
    assert universe_zero_range_names(universe, sources) == {"no range"}
    document = build_zero_range_species(universe, "u" * 64, sources)
    assert document["speciesCount"] == 1
    assert document["species"] == [{"scientificName": "No range", "class": "Aves"}]


def test_zero_range_build_rejects_an_altered_source(tmp_path):
    universe, sources = _ranged_universe(tmp_path)
    sources["sirap.csv"].write_text(_RANGE_HEADER + "\nNo range,FALSE,0,4,species,Aves\n", encoding="utf-8")
    with pytest.raises(SpeciesUniverseError, match="the universe pins"):
        universe_zero_range_names(universe, sources)


def test_the_release_contract_pins_the_6_zero_range_universe_species():
    load_pinned_zero_range_species.cache_clear()
    names = load_pinned_zero_range_species()
    assert names == {
        "hemiphractus fasciatus",
        "megaceryle alcyon",
        "nymphargus siren",
        "pristimantis malkini",
        "pristimantis martiae",
        "pteronotus davyi",
    }
    assert len(load_pinned_species_universe().included_names) - len(names) == 8123
