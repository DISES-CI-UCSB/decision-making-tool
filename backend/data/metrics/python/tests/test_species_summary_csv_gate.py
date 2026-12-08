"""Tests for the summary-CSV species-total release gate (UCS-410).

The species total the UI shows for a solution is its summary CSV's species
minus rows with total range 0 km2, never the species catalog count. #2's
national totals and #28's denominator must both be that number.
"""

from __future__ import annotations

import copy
import hashlib
import json
import sys
from pathlib import Path

import pytest

PYTHON_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PYTHON_DIR / "metrics_pipeline"))
sys.path.insert(0, str(PYTHON_DIR))

import check_species_summaries  # noqa: E402
import species_summary_csv_gate as gate  # noqa: E402
from species_summary_csv_gate import (  # noqa: E402
    SummaryCsvGateError,
    SummaryCsvSpeciesTotal,
    check_document_against_summary_csv,
    read_summary_csv_species,
    solution_species_total,
    universe_species_total,
)

HEADER = "feature,feature_type,class,met,total_amount,absolute_held_km2,relative_target\n"
CATALOG = 1000

# Six species rows: two with no modelled range (one also claims met with
# nothing held), one NA range (kept), plus a non-species row and a species
# row with an unmapped class (both ignored).
SUMMARY_CSV = HEADER + "".join(
    [
        "Puma_concolor,species,Mammalia,TRUE,120.5,40,0.17\n",
        "Tapirus terrestris,species,Mammalia,FALSE,80,5,0.17\n",
        "Ara macao,species,Aves,TRUE,300,90,0.17\n",
        "Atelopus ignotus,species,Amphibia,FALSE,0,0,0.17\n",
        "Caiman crocodilus,species,Crocodylia,TRUE,0,0,0.17\n",
        "Quercus humboldtii,species,Magnoliopsida_2,FALSE,NA,,0.17\n",
        "Bosque andino,ecosystem,,TRUE,500,200,0.3\n",
        "Unknown thing,species,Actinopterygii,FALSE,10,1,0.17\n",
    ]
)
EXPECTED = SummaryCsvSpeciesTotal(source="summary.csv", listed=6, excluded=2)  # total 4

RICHNESS = (
    "species_richness_mammals",
    "species_richness_birds",
    "species_richness_amphibians",
    "species_richness_reptiles",
    "species_richness_plants",
)


def _scope(present: tuple[int, int, int, int, int], *, total: int, denominator: int, notes: str = "",
           thresholds: bool = False) -> dict:
    groups: dict = {"metricId": "species_groups_protected", "status": "ready", "value": 1}
    if thresholds:
        groups.update(status="partial", value=None)
        groups["details"] = {
            "thresholdOutcomes": [
                {"targetPercent": pct, "value": 1,
                 "details": {"summary": {"metSpeciesCount": 1, "totalSpeciesCount": total}}}
                for pct in (17.0, 30.0)
            ]
        }
    else:
        groups["details"] = {"summary": {"metSpeciesCount": 1, "totalSpeciesCount": total}}
    rows = [groups]
    rows += [
        {"metricId": metric_id, "status": "ready", "value": 0}
        for metric_id in ("threatened_species_secured", "threatened_species_count", "endemic_species_count")
    ]
    rows += [
        {"metricId": metric_id, "status": "ready", "value": value}
        for metric_id, value in zip(RICHNESS, present)
    ]
    rows.append(
        {
            "metricId": "species_pct_of_national",
            "status": "ready",
            "value": sum(present) / denominator * 100.0,
            "notes": notes,
        }
    )
    return {"metrics": rows}


def _document(*, national_total: int = 4, denominator: int = 4, sub_total: int = 3,
              notes: str = "", thresholds: bool = False) -> dict:
    return {
        "solutionId": "sol-a",
        "metricsProvenance": {
            "solutionDomain": "land",
            "generationConfig": {},
            "speciesSummaryReconciliation": {"poolSizes": {"totalNonFish": CATALOG}},
        },
        "speciesCompleteness": {"catalogTotal": CATALOG},
        "geographies": {
            "national": {
                "colombia": _scope((2, 1, 0, 0, 1), total=national_total, denominator=denominator,
                                   notes=notes, thresholds=thresholds)
            },
            "departments": {
                "05": _scope((1, 1, 0, 0, 0), total=sub_total, denominator=denominator,
                             notes=notes, thresholds=thresholds),
                "08": _scope((0, 0, 0, 0, 1), total=1, denominator=denominator,
                             notes=notes, thresholds=thresholds),
            },
        },
    }


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))
    return path


def test_read_summary_csv_species_drops_zero_range_and_contradictory_rows(tmp_path: Path):
    listed, excluded = read_summary_csv_species(_write(tmp_path / "s.csv", SUMMARY_CSV))
    assert len(listed) == 6  # non-species and unmapped-class rows ignored
    assert "puma concolor" in listed and "quercus humboldtii" in listed
    assert excluded == {"atelopus ignotus", "caiman crocodilus"}  # NA range is kept


def test_contradictory_row_with_a_range_is_also_excluded(tmp_path: Path):
    text = HEADER + "Puma concolor,species,Mammalia,TRUE,120,0,0.17\nAra macao,species,Aves,TRUE,30,9,0.17\n"
    _listed, excluded = read_summary_csv_species(_write(tmp_path / "s.csv", text))
    assert excluded == {"puma concolor"}


def test_consistent_document_passes():
    assert check_document_against_summary_csv(_document(), EXPECTED) == []


def test_reference_threshold_totals_pass_when_they_match():
    assert check_document_against_summary_csv(_document(thresholds=True), EXPECTED) == []


def test_national_total_counting_zero_range_species_fails():
    issues = check_document_against_summary_csv(_document(national_total=6), EXPECTED)
    assert len(issues) == 1
    assert "national/colombia: species_groups_protected (#2) summary totalSpeciesCount is 6" in issues[0]
    assert "expected 4 = 6 summary-CSV species - 2 with total range 0 km2 (summary.csv)" in issues[0]


def test_each_reference_threshold_total_is_checked():
    issues = check_document_against_summary_csv(_document(national_total=6, thresholds=True), EXPECTED)
    assert [issue.split(" totalSpeciesCount")[0] for issue in issues] == [
        "national/colombia: species_groups_protected (#2) 17% reference outcome",
        "national/colombia: species_groups_protected (#2) 30% reference outcome",
    ]


def test_pct_of_national_over_the_catalog_count_fails_in_every_level():
    issues = check_document_against_summary_csv(_document(denominator=CATALOG), EXPECTED)
    assert any(
        "species_pct_of_national (#28) does not divide by the summary-CSV total in 1 of 1 national" in issue
        and "implied denominator 1,000.0" in issue
        for issue in issues
    )
    assert any("in 2 of 2 departments scope(s)" in issue for issue in issues)
    assert any(
        "divides by the species catalog count (1,000) in 2 departments scope(s)" in issue
        for issue in issues
    )


def test_pct_of_national_over_another_wrong_total_fails():
    issues = check_document_against_summary_csv(_document(denominator=6), EXPECTED)
    assert any("(implied denominator 6.0)" in issue for issue in issues)
    assert not any("catalog count" in issue for issue in issues)


def test_note_citing_the_catalog_count_fails():
    issues = check_document_against_summary_csv(
        _document(notes="(present) / (1,000 non-fish pool) x 100"), EXPECTED
    )
    assert any("note cites the species catalog count (1,000) in 1 national" in issue for issue in issues)


def test_sub_national_total_equal_to_the_catalog_count_fails():
    document = _document()
    document["geographies"]["departments"]["05"] = _scope(
        (1, 1, 0, 0, 0), total=CATALOG, denominator=4
    )
    issues = check_document_against_summary_csv(document, EXPECTED)
    assert issues == [
        "species_groups_protected (#2) shows the species catalog count (1,000) as a "
        "species total in 1 departments scope(s), e.g. departments/05"
    ]


def test_missing_national_group_total_fails_closed():
    document = _document()
    del document["geographies"]["national"]["colombia"]["metrics"][0]["details"]
    issues = check_document_against_summary_csv(document, EXPECTED)
    assert issues and "shows no species total" in issues[0]


def test_empty_scopes_are_not_checked():
    document = _document(denominator=CATALOG)
    for scope in document["geographies"]["departments"].values():
        for row in scope["metrics"]:
            row["status"] = "empty"
    issues = check_document_against_summary_csv(document, EXPECTED)
    assert not any("departments" in issue for issue in issues)


def _file_entry(path: Path) -> dict:
    return {"metadataUrl": path.resolve().as_uri()}


def test_solution_total_reads_the_solutions_own_csv(tmp_path: Path):
    csv_path = _write(tmp_path / "src" / "Sol_summary.csv", SUMMARY_CSV)
    total = solution_species_total("sol-a", _file_entry(csv_path), tmp_path / "cache")
    assert (total.listed, total.excluded, total.total) == (6, 2, 4)
    assert not total.from_species_universe


def test_csv_without_species_uses_the_species_universe(tmp_path: Path):
    csv_path = _write(tmp_path / "src" / "Eco_summary.csv", HEADER + "Bosque,ecosystem,,TRUE,5,2,0.3\n")
    universe = SummaryCsvSpeciesTotal(source="u", listed=10, excluded=1, from_species_universe=True)
    total = solution_species_total(
        "eco", _file_entry(csv_path), tmp_path / "cache", universe_total=lambda: universe
    )
    assert total is universe and total.total == 9


@pytest.mark.parametrize(
    ("entry", "message"),
    [
        (None, "not in the solution manifest"),
        ({"name": "x"}, "has no metadataUrl"),
        ({"scope": "sirap", "regionalInputPacket": {}}, "no regionalInputPacket.authoritativeSummary"),
    ],
)
def test_unresolvable_summary_csv_fails_closed(tmp_path: Path, entry, message):
    with pytest.raises(SummaryCsvGateError, match=message):
        solution_species_total("sol-a", entry, tmp_path / "cache")


def _pinned_universe(tmp_path: Path, monkeypatch, sources: list[tuple[str, str]], species: list[str],
                     *, tamper: bool = False, pinned_zero_range: frozenset[str] = frozenset()) -> None:
    entries = []
    for name, text in sources:
        path = _write(tmp_path / "sources" / name, text)
        sha = hashlib.sha256(path.read_bytes()).hexdigest()
        entries.append({"source": path.resolve().as_uri(), "sha256": "0" * 64 if tamper else sha})
    universe = {
        "format": gate.SPECIES_UNIVERSE_FORMAT,
        "speciesCount": len(species),
        "sources": entries,
        "species": [{"scientificName": name, "class": "Aves"} for name in species],
    }
    universe_path = _write(tmp_path / "layer-manifest" / "universe.json", json.dumps(universe))
    config = _write(
        tmp_path / "layer-manifest" / "release-contract.json",
        json.dumps(
            {
                "speciesUniverse": {
                    "path": "layer-manifest/universe.json",
                    "sha256": hashlib.sha256(universe_path.read_bytes()).hexdigest(),
                }
            }
        ),
    )
    monkeypatch.setattr(gate, "_find_release_config", lambda: config)
    monkeypatch.setattr(gate, "load_pinned_zero_range_species", lambda: pinned_zero_range)
    gate.universe_ranges.cache_clear()


def test_universe_excludes_species_with_no_range_in_any_source(tmp_path: Path, monkeypatch):
    _pinned_universe(
        tmp_path,
        monkeypatch,
        [
            ("a.csv", HEADER + "Ara macao,species,Aves,TRUE,30,9,0.17\nNo range,species,Aves,FALSE,0,0,0.17\n"
             "Regional gap,species,Aves,FALSE,0,0,0.17\n"),
            ("b.csv", HEADER + "No range,species,Aves,FALSE,0,0,0.17\nRegional gap,species,Aves,TRUE,12,4,0.17\n"),
        ],
        ["Ara macao", "No range", "Regional gap"],
        pinned_zero_range=frozenset({"no range"}),
    )
    total = universe_species_total(tmp_path / "cache")
    assert (total.listed, total.excluded, total.total) == (3, 1, 2)
    assert total.from_species_universe
    gate.universe_ranges.cache_clear()


def test_universe_source_checksum_mismatch_fails_closed(tmp_path: Path, monkeypatch):
    _pinned_universe(
        tmp_path, monkeypatch, [("a.csv", HEADER + "Ara macao,species,Aves,TRUE,30,9,0.17\n")],
        ["Ara macao"], tamper=True,
    )
    with pytest.raises(SummaryCsvGateError, match="the universe pins"):
        universe_species_total(tmp_path / "cache")
    gate.universe_ranges.cache_clear()


def _cli_fixture(tmp_path: Path, document: dict) -> tuple[Path, Path]:
    csv_path = _write(tmp_path / "src" / "Sol_summary.csv", SUMMARY_CSV)
    manifest = _write(
        tmp_path / "manifest.json",
        json.dumps({"solutions": [{"id": "sol-a", **_file_entry(csv_path)}]}),
    )
    metrics_dir = tmp_path / "metrics"
    _write(metrics_dir / "sol-a.metrics.json", json.dumps(document))
    return manifest, metrics_dir


# Species of SUMMARY_CSV with a nonzero total range, all with a matrix.
MATRIX_SPECIES = frozenset({"puma concolor", "tapirus terrestris", "ara macao", "quercus humboldtii"})


@pytest.fixture(autouse=True)
def _matrix_catalog(monkeypatch):
    monkeypatch.setattr(gate, "load_matrix_species", lambda _root: MATRIX_SPECIES)


def _cli(tmp_path: Path, manifest: Path, metrics_dir: Path, *extra: str) -> int:
    return check_species_summaries.main(
        [str(metrics_dir), "--solution-manifest", str(manifest),
         "--species-goals-root", str(tmp_path / "calc-a"),
         "--cache-dir", str(tmp_path / "cache"), *extra]
    )


def test_cli_gate_passes_a_document_matching_its_csv(tmp_path: Path, capsys):
    manifest, metrics_dir = _cli_fixture(tmp_path, _document())
    report = tmp_path / "report.json"
    assert _cli(tmp_path, manifest, metrics_dir, "--report", str(report)) == 0
    payload = json.loads(report.read_text(encoding="utf-8"))
    assert payload["summaryCsvGate"] is True and payload["failed"] == 0
    assert "NOT run" not in capsys.readouterr().out


def test_cli_gate_fails_the_catalog_denominator_per_solution(tmp_path: Path, capsys):
    manifest, metrics_dir = _cli_fixture(tmp_path, _document(denominator=CATALOG))
    assert _cli(tmp_path, manifest, metrics_dir) == 1
    out = capsys.readouterr().out
    assert "FAIL sol-a" in out
    assert "summary-CSV gate: species_pct_of_national (#28) does not divide" in out


def test_cli_gate_fails_closed_for_a_solution_missing_from_the_manifest(tmp_path: Path, capsys):
    manifest, metrics_dir = _cli_fixture(tmp_path, _document())
    other = copy.deepcopy(_document())
    other["solutionId"] = "sol-unknown"
    _write(metrics_dir / "sol-unknown.metrics.json", json.dumps(other))
    assert _cli(tmp_path, manifest, metrics_dir) == 1
    assert "FAIL sol-unknown" in capsys.readouterr().out


def test_cli_without_manifest_keeps_the_sanity_checks_and_says_the_gate_did_not_run(tmp_path: Path, capsys):
    _manifest, metrics_dir = _cli_fixture(tmp_path, _document(denominator=CATALOG))
    report = tmp_path / "report.json"
    assert check_species_summaries.main([str(metrics_dir), "--report", str(report)]) == 0
    assert "summary-CSV gate NOT run" in capsys.readouterr().out
    assert json.loads(report.read_text(encoding="utf-8"))["summaryCsvGate"] is False


def test_marine_documents_are_skipped_by_the_gate(tmp_path: Path):
    document = _document(denominator=CATALOG)
    document["metricsProvenance"]["solutionDomain"] = "marine"
    manifest, metrics_dir = _cli_fixture(tmp_path, document)
    assert _cli(tmp_path, manifest, metrics_dir) == 0


def _sirap_entry(path: Path) -> dict:
    return {
        "scope": "sirap",
        "regionalInputPacket": {
            "authoritativeSummary": {
                "url": path.resolve().as_uri(),
                "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            }
        },
    }


def test_sirap_total_counts_national_range_not_the_regional_total_amount(tmp_path: Path):
    # SIRAP total_amount is the regional range: a 0 there is not a reason to
    # drop the species. The national lookup's range decides (sirap_packet).
    csv_path = _write(tmp_path / "src" / "sirap.summary.csv", SUMMARY_CSV)
    ranged = frozenset({"puma concolor", "tapirus terrestris", "atelopus ignotus", "caiman crocodilus",
                        "quercus humboldtii"})
    total = solution_species_total(
        "sirap-1", _sirap_entry(csv_path), tmp_path / "cache", national_range=lambda: ranged,
        zero_range=lambda: frozenset({"atelopus ignotus"}),
    )
    # 6 listed; Caiman claims met with 0 held; Ara macao has no national range;
    # Atelopus has a national-lookup range but 0 km2 in every summary CSV.
    assert (total.listed, total.excluded, total.total) == (6, 3, 3)
    assert not total.national_scope_is_country


def test_sirap_regional_group_totals_are_not_compared_but_pct_is():
    expected = SummaryCsvSpeciesTotal(source="s", listed=6, excluded=2, national_scope_is_country=False)
    assert check_document_against_summary_csv(_document(national_total=3), expected) == []
    issues = check_document_against_summary_csv(_document(national_total=3, denominator=CATALOG), expected)
    assert any("does not divide by the summary-CSV total in 1 of 1 national" in issue for issue in issues)


def test_sirap_checksum_mismatch_fails_closed(tmp_path: Path):
    csv_path = _write(tmp_path / "src" / "sirap.summary.csv", SUMMARY_CSV)
    entry = _sirap_entry(csv_path)
    entry["regionalInputPacket"]["authoritativeSummary"]["sha256"] = "0" * 64
    with pytest.raises(Exception, match="checksum mismatch"):
        solution_species_total(
            "sirap-1", entry, tmp_path / "cache", national_range=frozenset, zero_range=frozenset
        )


def test_pinned_zero_range_list_must_match_the_universe_sources(tmp_path: Path, monkeypatch):
    _pinned_universe(
        tmp_path,
        monkeypatch,
        [("a.csv", HEADER + "Ara macao,species,Aves,TRUE,30,9,0.17\nNo range,species,Aves,FALSE,0,0,0.17\n")],
        ["Ara macao", "No range"],
        pinned_zero_range=frozenset(),
    )
    with pytest.raises(SummaryCsvGateError, match="speciesZeroRange"):
        universe_species_total(tmp_path / "cache")
    gate.universe_ranges.cache_clear()


@pytest.mark.parametrize("national_scope_is_country", [True, False])
def test_ecosystem_only_and_sirap_expect_8123_and_fail_on_8129(national_scope_is_country):
    """The 6 zero-range universe species never count (UCS-410)."""
    expected = SummaryCsvSpeciesTotal(
        source="universe", listed=8129, excluded=6, from_species_universe=True,
        national_scope_is_country=national_scope_is_country,
    )
    assert expected.total == 8123

    def document(total: int) -> dict:
        doc = _document()
        present = (100, 900, 50, 50, 6000)
        doc["geographies"] = {
            "national": {"colombia": _scope(present, total=total, denominator=total, thresholds=True)}
        }
        return doc

    assert check_document_against_summary_csv(document(8123), expected) == []
    issues = check_document_against_summary_csv(document(8129), expected)
    assert any("implied denominator 8,129.0" in issue for issue in issues)
    if national_scope_is_country:
        assert any("totalSpeciesCount is 8,129, expected 8,123" in issue for issue in issues)


def test_ranged_csv_species_without_a_matrix_are_named(tmp_path: Path):
    csv_path = _write(tmp_path / "src" / "Sol_summary.csv", SUMMARY_CSV)
    total = solution_species_total("sol-a", _file_entry(csv_path), tmp_path / "cache")
    # Zero-range Atelopus/Caiman and NA-range Quercus need no matrix.
    assert total.ranged_species == {"puma concolor", "tapirus terrestris", "ara macao"}
    assert gate.missing_matrix_issue(total, MATRIX_SPECIES) is None
    issue = gate.missing_matrix_issue(total, MATRIX_SPECIES - {"ara macao"})
    assert issue is not None
    assert issue.startswith("1 species with a nonzero range in ")
    assert issue.endswith("have no species matrix in the pinned inputs (species-goals catalog), "
                          "so every species total would come out short: ara macao")


def test_universe_species_with_a_range_need_a_matrix():
    total = SummaryCsvSpeciesTotal(
        source="universe", listed=3, excluded=1, from_species_universe=True,
        ranged_species=frozenset({"ara macao", "puma concolor"}),
    )
    assert "puma concolor" in gate.missing_matrix_issue(total, frozenset({"ara macao"}))


def test_sirap_totals_are_not_checked_against_the_national_matrices():
    total = SummaryCsvSpeciesTotal(source="s", listed=3, excluded=0, national_scope_is_country=False)
    assert gate.missing_matrix_issue(total, frozenset()) is None


def test_cli_fails_the_solution_whose_csv_species_has_no_matrix(tmp_path: Path, monkeypatch, capsys):
    monkeypatch.setattr(gate, "load_matrix_species", lambda _root: MATRIX_SPECIES - {"tapirus terrestris"})
    manifest, metrics_dir = _cli_fixture(tmp_path, _document())
    assert _cli(tmp_path, manifest, metrics_dir) == 1
    out = capsys.readouterr().out
    assert "FAIL sol-a" in out
    assert "have no species matrix in the pinned inputs" in out and "tapirus terrestris" in out


def test_cli_gate_requires_the_species_goals_root(tmp_path: Path, capsys):
    manifest, metrics_dir = _cli_fixture(tmp_path, _document())
    exit_code = check_species_summaries.main(
        [str(metrics_dir), "--solution-manifest", str(manifest), "--cache-dir", str(tmp_path / "cache")]
    )
    assert exit_code == 1
    assert "needs --species-goals-root" in capsys.readouterr().err


def test_matrix_species_are_the_available_catalog_rows(tmp_path: Path, monkeypatch):
    import species_goals

    monkeypatch.undo()  # drop the autouse stub so the real loader runs
    rows = [
        ["ara_macao", "Ara macao", "birds", "LC", 10.0, "available"],
        ["puma_concolor", "Puma_concolor", "mammals", "LC", 5.0, "available"],
        ["gone_species", "Gone species", "birds", "LC", 3.0, "unavailable"],
    ]
    catalog = {"format": "species-goals-catalog-v1", "rowLayout": list(species_goals.CATALOG_ROW_LAYOUT),
               "rows": rows}
    _write(species_goals.catalog_path(tmp_path), json.dumps(catalog))
    # The catalog's own contract (provenance, checksum) is species_goals' to test.
    monkeypatch.setattr(species_goals, "validate_catalog", lambda document: document)
    assert gate.load_matrix_species(tmp_path) == {"ara macao", "puma concolor"}
    with pytest.raises(SummaryCsvGateError, match="catalog is missing"):
        gate.load_matrix_species(tmp_path / "nowhere")
