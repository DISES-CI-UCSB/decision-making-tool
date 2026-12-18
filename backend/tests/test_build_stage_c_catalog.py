from __future__ import annotations

import copy

import pytest

from scripts import build_stage_c_catalog as stage_c


def _solution(solution_id: str, species: list[dict], strategic: list[dict]) -> dict:
    return {
        "id": solution_id,
        "finderInputs": {
            "structuredTargets": {
                "format": "solution-target-metadata-v1",
                "ecosystems": [],
                "strategicEcosystems": strategic,
                "speciesRepresentation": species,
                "espRn": [],
            }
        },
    }


def _manifest() -> dict:
    def species(percent: int) -> list[dict]:
        return [{"featureId": f"species_{i}", "targetPercent": percent} for i in range(50)]

    strategic = [{"featureId": "paramos", "targetPercent": 100}]
    return {
        "layers": [],
        "solutions": [
            _solution("a", species(17), strategic),
            _solution("b", species(17), []),
            _solution("c", species(30), strategic),
            {"id": "no-targets", "finderInputs": {}},
        ],
    }


def test_stage_c_stores_each_target_list_once_and_expands_back_to_the_source() -> None:
    source = _manifest()
    manifest = copy.deepcopy(source)

    assert stage_c.share_target_sets(manifest) == 3  # two species lists and one strategic list

    a, b, c, _ = (solution["finderInputs"].get("structuredTargets", {}) for solution in manifest["solutions"])
    assert a["targetSetIds"]["speciesRepresentation"] == b["targetSetIds"]["speciesRepresentation"]
    assert a["targetSetIds"]["speciesRepresentation"] != c["targetSetIds"]["speciesRepresentation"]
    assert "speciesRepresentation" not in a  # a pipeline reader fails instead of seeing no species targets
    assert a["ecosystems"] == []
    assert stage_c.expand_target_sets(manifest) == source


def test_expanding_refuses_an_unknown_target_list() -> None:
    manifest = _manifest()
    stage_c.share_target_sets(manifest)
    manifest["targetSets"].popitem()

    with pytest.raises(stage_c.StageCError, match="unknown target set"):
        stage_c.expand_target_sets(manifest)


def test_stage_c_keys_replace_the_stage_b_suffix_and_never_reuse_a_stage_b_path() -> None:
    assert stage_c.stage_c_key("releases/catalog-v3-8-0-test-site-stage-b/manifest.json", "stage-c") == (
        "releases/catalog-v3-8-0-test-site-stage-c/manifest.json"
    )
    assert stage_c.stage_c_key("releases/x/species.json", "stage-c") == "releases/x-stage-c/species.json"
    assert stage_c.release_index_key(
        "catalog-releases/3.8.0-test-site-stage-b/catalog-release-index.json", "stage-c"
    ) == "catalog-releases/3.8.0-test-site-stage-c/catalog-release-index.json"
    with pytest.raises(stage_c.StageCError, match="not a Stage B catalog release index"):
        stage_c.release_index_key("catalog-releases/3.8.0/catalog-release-index.json", "stage-c")
