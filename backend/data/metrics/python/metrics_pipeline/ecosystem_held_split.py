"""Split each ecosystem goal's held cells into pre-existing and new protection.

The summary CSV gives one held number per ecosystem: the selected 1 km planning
cells in that ecosystem. This module counts the same cells in the solution
raster and separates raster value 2 (pre-existing) from value 1 (new
Prioritizr), so the two parts add up to the CSV number (UCS-241). Areas
measured on the MEC ecosystem map do not: they use another grid.

The CSV stays the source of truth. Any row whose cell counts differ from it
raises, so a goals document is never written with parts that miss its total.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np

from mesa_ecosystem_coverage import load_ecosystem_catalog, load_ecosystem_values
from raster_metrics import RasterFingerprint, read_solution_raster

#: Cell counts must equal the CSV amounts; this only absorbs float formatting.
CELL_TOLERANCE = 1e-6
RELATIVE_TOLERANCE = 1e-9


class EcosystemHeldSplitError(ValueError):
    """Raised when the solution raster does not reproduce the summary CSV."""


class EcosystemHeldSplitter:
    """Adds the split to goals documents, reading the ecosystem raster once."""

    def __init__(self, *, ecosystem_raster_path: Path, ecosystem_ids_path: Path) -> None:
        self._ecosystem_raster_path = ecosystem_raster_path
        self._ids_by_name = load_ecosystem_catalog(ecosystem_ids_path)
        self._bin_count = max(self._ids_by_name.values()) + 1
        self._fingerprint: RasterFingerprint | None = None
        self._cell_ids = np.empty(0, dtype=np.int64)
        self._inside = np.empty(0, dtype=bool)

    def _load_ecosystem_cells(self, fingerprint: RasterFingerprint) -> None:
        if self._fingerprint is not None and self._fingerprint.matches(fingerprint):
            return
        values = load_ecosystem_values(self._ecosystem_raster_path, fingerprint)
        self._inside = np.isfinite(values)
        self._cell_ids = values[self._inside].astype(np.int64)
        self._fingerprint = fingerprint

    def _count(self, mask: np.ndarray | None = None) -> np.ndarray:
        ids = self._cell_ids if mask is None else self._cell_ids[mask[self._inside]]
        return np.bincount(ids, minlength=self._bin_count)

    def add_to(self, document: dict[str, Any], solution_raster_path: Path) -> int:
        """Write the split on every ecosystem row in place; returns the row count."""

        rows = document["features"]["ecosystems"]
        if not rows:
            return 0
        raster = read_solution_raster(solution_raster_path)
        self._load_ecosystem_cells(raster.fingerprint)
        totals = self._count()
        pre_existing = self._count(raster.pre_existing_mask)
        new_prioritizr = self._count(raster.new_prioritizr_mask)

        problems: list[str] = []
        for row in rows:
            name = row["featureName"]
            ecosystem_id = self._ids_by_name.get(name)
            if ecosystem_id is None:
                problems.append(f"{name}: not in the ecosystem ID table")
                continue
            total = int(totals[ecosystem_id])
            pre = int(pre_existing[ecosystem_id])
            new = int(new_prioritizr[ecosystem_id])
            expected_held = row["absoluteHeld"]
            expected_relative = row["relativeHeld"]
            if row["totalAmount"] is None or abs(row["totalAmount"] - total) > CELL_TOLERANCE:
                problems.append(f"{name}: {total} cells, CSV total_amount {row['totalAmount']}")
            elif expected_held is None or abs(expected_held - (pre + new)) > CELL_TOLERANCE:
                problems.append(f"{name}: {pre} + {new} held cells, CSV absolute_held {expected_held}")
            elif total and (
                expected_relative is None
                or abs(expected_relative - (pre + new) / total) > RELATIVE_TOLERANCE
            ):
                problems.append(f"{name}: {(pre + new) / total}, CSV relative_held {expected_relative}")
            else:
                row["absolutePreExisting"] = float(pre)
                row["absoluteNewPrioritizr"] = float(new)
        if problems:
            raise EcosystemHeldSplitError(
                f"{len(problems)} of {len(rows)} ecosystem rows do not match the summary CSV: "
                + "; ".join(problems[:5])
            )
        return len(rows)
