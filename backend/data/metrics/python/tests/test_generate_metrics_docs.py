"""The metrics block in PIPE/README.md is generated from METRIC_CATALOG; it must stay current and cover every metric once."""

from __future__ import annotations

import subprocess
import sys

import pytest

import generate_metrics_docs as docs
from metric_definitions import METRIC_CATALOG


def test_readme_metrics_block_is_current():
    assert docs.OUTPUT_PATH.read_bytes() == docs.render().encode("utf-8"), (
        f"The metrics block in README.md is out of date. Run: {docs.REGENERATE_COMMAND}"
    )


def test_generated_block_uses_lf_newlines():
    assert "\r" not in docs.render_block()


def _readme_with_markers(tmp_path, monkeypatch, before="# Title\r\n\r\nIntro.\r\n", after="\r\n## After\r\nTail.\r\n"):
    path = tmp_path / "README.md"
    path.write_bytes((before + docs.BEGIN_MARKER + "\nstale\n" + docs.END_MARKER + after).encode("utf-8"))
    monkeypatch.setattr(docs, "OUTPUT_PATH", path)
    return path


def test_text_outside_the_markers_is_preserved(tmp_path, monkeypatch):
    path = _readme_with_markers(tmp_path, monkeypatch)
    old = path.read_bytes().decode("utf-8")
    new = docs.render()
    assert new.startswith("# Title\r\n\r\nIntro.\r\n" + docs.BEGIN_MARKER + "\n")
    assert new.endswith(docs.END_MARKER + "\r\n## After\r\nTail.\r\n")
    assert "stale" not in new
    assert old != new


def test_missing_marker_fails(tmp_path, monkeypatch):
    path = _readme_with_markers(tmp_path, monkeypatch)
    path.write_bytes(path.read_bytes().replace(docs.END_MARKER.encode(), b""))
    with pytest.raises(docs.CoverageError, match="END GENERATED METRICS"):
        docs.render()


def test_repeated_marker_fails(tmp_path, monkeypatch):
    path = _readme_with_markers(tmp_path, monkeypatch)
    path.write_bytes(path.read_bytes() + docs.BEGIN_MARKER.encode())
    with pytest.raises(docs.CoverageError, match="BEGIN GENERATED METRICS"):
        docs.render()


def test_every_catalog_metric_has_exactly_one_entry():
    catalog_ids = [definition.metric_id for definition in METRIC_CATALOG]
    assert len(set(catalog_ids)) == len(catalog_ids)
    assert sorted(docs.ENTRIES) == sorted(catalog_ids)


def test_every_metric_appears_once_in_the_rendered_tables():
    text = docs.render()
    for definition in METRIC_CATALOG:
        assert text.count(f"| `{definition.metric_id}` |") == 1, definition.metric_id


def test_land_families_hold_the_44_land_metrics():
    land = [d for d in METRIC_CATALOG if docs.ENTRIES[d.metric_id][0] in docs.FAMILIES]
    assert len(land) == 44
    assert all(d.kind != "deferred_pairwise" and "land" in d.applicable_domains for d in land)


def test_missing_entry_is_detected(monkeypatch):
    trimmed = dict(docs.ENTRIES)
    del trimmed["species_pct_of_national"]
    monkeypatch.setattr(docs, "ENTRIES", trimmed)
    with pytest.raises(docs.CoverageError, match="species_pct_of_national"):
        docs.check_coverage(METRIC_CATALOG)


def test_entry_without_catalog_metric_is_detected(monkeypatch):
    extended = {**docs.ENTRIES, "not_a_metric": ("A", "x", "x")}
    monkeypatch.setattr(docs, "ENTRIES", extended)
    with pytest.raises(docs.CoverageError, match="not_a_metric"):
        docs.check_coverage(METRIC_CATALOG)


def test_breakdown_field_without_meaning_is_detected(monkeypatch):
    monkeypatch.setattr(docs, "MEC_ROW_MEANINGS", {})
    with pytest.raises(docs.CoverageError, match="scopeIndex"):
        docs.render()


def test_sirap_not_applicable_ids_are_marked_in_the_tables():
    sirap_na = docs.read_source_constant("metrics_contract.py", "SIRAP_NOT_APPLICABLE_METRIC_IDS")
    text = docs.render()
    for metric_id in sirap_na:
        row = next(line for line in text.splitlines() if line.startswith(f"| ") and f"`{metric_id}`" in line)
        assert row.endswith("| not applicable |"), metric_id


def test_check_flag_fails_on_stale_block_and_writes_nothing(tmp_path, monkeypatch):
    path = _readme_with_markers(tmp_path, monkeypatch)
    before = path.read_bytes()
    assert docs.main(["--check"]) == 1
    assert path.read_bytes() == before


def test_check_flag_passes_when_current_and_writes_nothing():
    before = docs.OUTPUT_PATH.read_bytes()
    result = subprocess.run(
        [sys.executable, str(docs.PIPELINE_DIR / "generate_metrics_docs.py"), "--check"],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    assert docs.OUTPUT_PATH.read_bytes() == before


def test_importing_metric_definitions_does_not_load_heavy_modules():
    code = (
        "import sys; sys.path.insert(0, r'%s'); import metric_definitions; "
        "heavy = [m for m in ('numpy', 'rasterio', 'pyproj', 'shapely') if m in sys.modules]; "
        "sys.exit(1 if heavy else 0)" % docs.PIPELINE_DIR
    )
    assert subprocess.run([sys.executable, "-c", code]).returncode == 0
