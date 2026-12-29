from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
import rasterio
from rasterio.transform import from_origin

from ecosystem_held_split import EcosystemHeldSplitError, EcosystemHeldSplitter


def _write_raster(path: Path, data: np.ndarray, nodata: float) -> Path:
    with rasterio.open(
        path,
        "w",
        driver="GTiff",
        height=data.shape[0],
        width=data.shape[1],
        count=1,
        dtype=data.dtype,
        crs="EPSG:9377",
        transform=from_origin(0, data.shape[0] * 1000, 1000, 1000),
        nodata=nodata,
    ) as dataset:
        dataset.write(data, 1)
    return path


def _document(*, total: float, held: float) -> dict:
    """A goals document row as it comes from the summary CSV."""
    row = {
        "featureName": "Forest",
        "totalAmount": total,
        "absoluteHeld": held,
        "relativeHeld": held / total,
    }
    return {"features": {"ecosystems": [row]}}


def test_split_adds_up_to_the_summary_csv_and_a_mismatch_is_refused(tmp_path: Path):
    """UCS-241: pre-existing + new must equal the CSV's held cells, or no goals file is written."""
    # Forest (ID 1) fills five cells: two pre-existing (2), one new (1), two unselected (nodata).
    ecosystems = np.array([[1, 1, 1], [1, 1, 9]], dtype=np.uint32)
    solution = np.array([[2, 2, 1], [np.nan, np.nan, 1]], dtype=np.float32)
    ids = tmp_path / "ids.csv"
    ids.write_text("biome,biome_id\nForest,1\nOther,9\n", encoding="utf-8")
    splitter = EcosystemHeldSplitter(
        ecosystem_raster_path=_write_raster(tmp_path / "ecosystems.tif", ecosystems, 4294967295),
        ecosystem_ids_path=ids,
    )
    solution_path = _write_raster(tmp_path / "solution.tif", solution, np.nan)

    document = _document(total=5, held=3)
    assert splitter.add_to(document, solution_path) == 1
    row = document["features"]["ecosystems"][0]
    assert (row["absolutePreExisting"], row["absoluteNewPrioritizr"]) == (2.0, 1.0)

    for wrong in (_document(total=5, held=4), _document(total=6, held=3)):
        with pytest.raises(EcosystemHeldSplitError, match="do not match the summary CSV"):
            splitter.add_to(wrong, solution_path)
        assert "absolutePreExisting" not in wrong["features"]["ecosystems"][0]
