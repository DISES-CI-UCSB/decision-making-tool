"""Regional (SIRAP) ecosystem tables count the whole region, not only the selected cells (UCS-241)."""

import numpy as np

from regional_planning_area import RegionalPlanningArea
from test_mec_compact import _raster, _signature, _taxonomy

from mec_compact import build_mec_document, resolve_national_target


def test_regional_ecosystems_are_counted_over_the_whole_region():
    # Ecosystem 1 fills the first column (1 + 2 km²). Only its 1 km² cell is selected, and the
    # solution raster stores every other cell as nodata, as the regional GeoTIFFs do.
    selected = np.array([[True, False], [False, False]])
    raster = _raster(selected, pre_existing=selected, new_prioritizr=selected & False, valid=selected)
    region_boundary = np.array([[True, False], [False, True]])  # misses a planning cell
    other_boundary = np.array([[False, True], [False, True]])
    document = build_mec_document(
        solution_id="sirap-solution",
        geography_level="siraps",
        scopes=[
            ("thematic_eje_cafetero_1", "Eje Cafetero", region_boundary),
            ("thematic_macizo_2", "Macizo", other_boundary),
        ],
        raster=raster,
        ecosystem_values=np.array([[1.0, 2.0], [1.0, 2.0]]),
        taxonomy=_taxonomy(),
        mec_raster_source="mec.tif",
        mec_raster_sha256="a" * 64,
        crosswalk_source="crosswalk.csv",
        crosswalk_sha256="b" * 64,
        classification_summary_source=None,
        provenance_source=None,
        provenance_sha256=None,
        solution_raster_source="solution.tif",
        solution_raster_sha256="c" * 64,
        observed_biome_ids={1, 2},
        boundary_provenance={"siraps": {"sourceFingerprint": "boundary-test"}},
        national_target=resolve_national_target(
            {"id": "sirap-solution", "scope": "sirap", "finderInputs": {"structuredTargets": {}}}
        ),
        generation_signature=_signature(),
        aligned_mec_identity={},
        generated_at="2026-12-18T00:00:00Z",
        planning_area=RegionalPlanningArea(
            region_id="eje-cafetero",
            mask=np.array([[True, False], [True, True]]),
            source_url="ecosystems.tif",
            source_sha256="d" * 64,
        ),
    )

    # The region is its planning area (1 + 2 + 2 km²); another boundary is clipped to it.
    assert document["scopeStats"]["0"]["scopeAreaKm2"] == 5.0
    assert document["scopeStats"]["1"]["scopeAreaKm2"] == 2.0
    first_ecosystem = next(row for row in document["rows"] if row[0] == 0 and row[1] == 0)
    assert first_ecosystem[2:] == [3.0, 1.0, 0.0]  # a third covered, not 100%
