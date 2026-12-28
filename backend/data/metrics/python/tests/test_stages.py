"""Tests for the thin stage wrappers in metrics_pipeline/stages/ and for check_inputs.py.

Nothing here reads the shared cache: check_inputs runs against a temporary folder tree, and the environment overrides are cleared.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

STAGES_DIR = Path(__file__).resolve().parents[1] / "metrics_pipeline" / "stages"
sys.path.insert(0, str(STAGES_DIR))

import check_inputs  # noqa: E402
import stage_runner  # noqa: E402

STAGE_FILES = sorted(STAGES_DIR.glob("stage_[0-9]*_*.py"))


def load_stage(path: Path):
    spec = importlib.util.spec_from_file_location(f"stage_under_test_{path.stem}", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_expected_stage_files_exist_and_stage_8_does_not():
    names = {p.name for p in STAGE_FILES}
    assert names == {
        "stage_1_plan.py", "stage_2_core.py", "stage_3_species.py", "stage_4_ecosystem.py", "stage_5_compact.py",
        "stage_6_checks.py", "stage_7_assemble.py", "stage_9_publish.py", "stage_10_verify.py",
    }


@pytest.mark.parametrize("path", STAGE_FILES, ids=lambda p: p.name)
def test_every_step_script_exists(path):
    module = load_stage(path)
    assert module.STEPS
    for step in module.STEPS:
        assert step.batch in stage_runner.BATCHES
        assert stage_runner.script_path(step).is_file(), f"{path.name}: {step.script}"
        assert step.reads and step.writes


def test_national_species_order_is_goals_breakdown_reconcile():
    module = load_stage(STAGES_DIR / "stage_3_species.py")
    assert [s.name for s in module.STEPS if s.batch == "national"] == ["goals", "breakdown", "reconcile"]
    assert not [s for s in module.STEPS if s.batch == "sirap"]


@pytest.mark.parametrize("path", STAGE_FILES, ids=lambda p: p.name)
def test_listing_mode_runs_nothing(path, monkeypatch, capsys):
    def forbidden(*args, **kwargs):
        raise AssertionError("listing mode must not start a process")

    monkeypatch.setattr(subprocess, "run", forbidden)
    module = load_stage(path)
    for argv in ([], ["--batch", "national"], ["--batch", "sirap"]):
        assert stage_runner.run_stage("T", module.__doc__, module.STEPS, getattr(module, "EMPTY", {}), argv) == 0
    assert "national batch:" in capsys.readouterr().out


FAKE = (
    "import os, sys\n"
    "print('ARGS=' + repr(sys.argv[1:]))\n"
    "print('CWD=' + os.getcwd())\n"
    "print('PYTHONPATH=' + os.environ.get('PYTHONPATH', ''))\n"
    "sys.exit(7)\n"
)


@pytest.fixture
def fake_roots(tmp_path, monkeypatch):
    (tmp_path / "fake.py").write_text(FAKE, encoding="utf-8")
    monkeypatch.setitem(stage_runner._ROOTS, "PY", tmp_path)
    monkeypatch.delenv("PYTHONPATH", raising=False)
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    monkeypatch.chdir(run_dir)
    return run_dir


def make_steps(**extra):
    return [
        stage_runner.Step("one", "national", "PY/fake.py", "r", "w", **extra),
        stage_runner.Step("a", "sirap", "PY/fake.py", "r", "w"),
        stage_runner.Step("b", "sirap", "PY/fake.py", "r", "w"),
    ]


def test_flags_cwd_and_exit_code_pass_through(fake_roots, capfd):
    flags = ["--x", "a b", "--", "--help", "-k=v"]
    code = stage_runner.run_stage("T", "doc", make_steps(), argv=["--batch", "national", "--", *flags])
    out = capfd.readouterr().out
    assert code == 7
    assert f"ARGS={flags!r}" in out
    assert f"CWD={fake_roots}" in out
    assert "PYTHONPATH=" in out.splitlines()


def test_pythonpath_is_set_only_when_the_step_needs_it(fake_roots, capfd, monkeypatch):
    monkeypatch.setenv("PYTHONPATH", "existing")
    stage_runner.run_stage("T", "doc", make_steps(needs_pythonpath=True), argv=["--batch", "national", "--", "--help"])
    value = next(l for l in capfd.readouterr().out.splitlines() if l.startswith("PYTHONPATH=")).split("=", 1)[1]
    assert value.split(__import__("os").pathsep) == [str(stage_runner.PY), str(stage_runner.PIPE), "existing"]


def test_step_may_be_omitted_only_when_the_batch_has_one_step(fake_roots, capfd):
    assert stage_runner.run_stage("T", "doc", make_steps(), argv=["--batch", "national", "--", "--help"]) == 7
    with pytest.raises(SystemExit) as error:
        stage_runner.run_stage("T", "doc", make_steps(), argv=["--batch", "sirap", "--", "--help"])
    assert error.value.code == 2
    assert stage_runner.run_stage("T", "doc", make_steps(), argv=["--batch", "sirap", "--step", "b", "--", "--help"]) == 7


def test_batch_without_script_returns_2_and_runs_nothing(monkeypatch, capsys):
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: pytest.fail("must not run"))
    module = load_stage(STAGES_DIR / "stage_3_species.py")
    code = stage_runner.run_stage("T", module.__doc__, module.STEPS, module.EMPTY, ["--batch", "sirap", "--", "--help"])
    assert code == 2
    assert "stage 2" in capsys.readouterr().err


def test_stage_9_refuses_without_flags_and_prints_the_help_command(monkeypatch, capsys):
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: pytest.fail("publishing must not start without flags"))
    module = load_stage(STAGES_DIR / "stage_9_publish.py")
    assert all(step.refuse_without_flags for step in module.STEPS)
    for step in module.STEPS:
        argv = ["--batch", step.batch, "--step", step.name, "--"]
        assert stage_runner.run_stage("T", module.__doc__, module.STEPS, argv=argv) == 2
        err = capsys.readouterr().err
        assert "--help" in err and str(stage_runner.script_path(step)) in err


def test_stage_9_runs_when_flags_are_given(monkeypatch):
    calls = []
    monkeypatch.setattr(subprocess, "run", lambda cmd, **k: calls.append(cmd) or subprocess.CompletedProcess(cmd, 0))
    module = load_stage(STAGES_DIR / "stage_9_publish.py")
    code = stage_runner.run_stage("T", module.__doc__, module.STEPS, argv=["--batch", "national", "--", "--help"])
    assert code == 0
    assert calls == [[sys.executable, str(stage_runner.PIPE / "publish.py"), "--help"]]


# ---- check_inputs on a temporary tree -------------------------------------------------------------------------------


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def canonical(doc) -> str:
    return sha(json.dumps(doc, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8"))


@pytest.fixture
def tree(tmp_path, monkeypatch):
    for name in ("METRICS_SPECIES_GOALS_SMSP_DIR", "METRICS_PINNED_SPECIES_METADATA_PATH", "METRICS_SPECIES_GOALS_TEMPLATE"):
        monkeypatch.delenv(name, raising=False)
    be = tmp_path / "backend"
    pipe = be / "data/metrics/python/metrics_pipeline"
    monkeypatch.setattr(check_inputs, "BE", be)
    monkeypatch.setattr(check_inputs, "PIPE", pipe)
    monkeypatch.setattr(check_inputs, "CACHE", be / "data/metrics/cache")

    def put(relative: str, data: bytes | str) -> Path:
        path = be / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data if isinstance(data, bytes) else data.encode("utf-8"))
        return path

    universe, zero = b'{"u": 1}', b'{"z": 1}'
    put("layer-manifest/species-universe/u.json", universe)
    put("layer-manifest/species-universe/z.json", zero)
    put("layer-manifest/release-contract.json", json.dumps({
        "speciesUniverse": {"path": "layer-manifest/species-universe/u.json", "sha256": sha(universe)},
        "speciesZeroRange": {"path": "layer-manifest/species-universe/z.json", "sha256": sha(zero)},
    }))
    ranges, endemic = b"ranges", b"endemic"
    put("data/metrics/python/metrics_pipeline/artifacts/species/biomod_spp_ranges_updatedIUCN.csv", ranges)
    put("data/metrics/python/metrics_pipeline/artifacts/species/biomod_spp_responsibilidad_national.csv", endemic)
    marine = b"marine"
    put("data/boundaries/sirap/siraps_marine_caribe_pacifico_v1.geojson", marine)
    put("data/boundaries/sirap/siraps_marine_caribe_pacifico_v1.metadata.json", json.dumps({"sha256": sha(marine)}))
    exception = {"policy": "x"}
    put("data/metrics/release-specs/catalog-v3-8-0/species-exception.json", json.dumps(exception))
    put("data/metrics/release-specs/catalog-v3-8-0/solution-catalog.json", json.dumps({
        "releaseId": "catalog-v3-8-0", "speciesException": {"policySha256": canonical(exception)},
    }))
    matrices = {f"{s}.smtx.gz": s.encode() for s in check_inputs.EXPECTED_SMSP_STEMS}
    smsp = "data/metrics/cache/mesa-v3/species-goals-calculator-a"
    for name, data in matrices.items():
        put(f"{smsp}/{name}", data)
    put("data/metrics/release-specs/catalog-v3-8-0/calculator-a-sparse-matrices.json", json.dumps({
        "files": [{"name": n, "bytes": len(d), "sha256": sha(d)} for n, d in matrices.items()],
    }))
    put("data/metrics/cache/mesa-v3/species-pinned-metadata/pinned-species-metadata.json", json.dumps({
        "format": "species-pinned-metadata-v1", "version": "v-test",
        "sourceSha256s": {"speciesCsv": sha(ranges), "endemicCsv": sha(endemic)},
    }))
    template = b"template"
    put("data/metrics/cache/mesa-v3/parity-inputs/template_terrestre.tif", template)
    put("data/metrics/cache/mesa-v3/parity-inputs/ecosistemas_IDs_IAVH_2024.csv", b"mesa")
    put("data/metrics/release-specs/solutions-v3-0-0/coverage-parity-contract.json", json.dumps({"grid": {"template": {"sha256": sha(template)}}}))
    return put


def statuses(results):
    return {r.name: r.status for r in results}


def test_check_inputs_reports_ok_and_no_pin(tree):
    results = check_inputs.run_checks("national", "catalog-v3-8-0", None)
    got = statuses(results)
    assert got["species universe"] == "OK"
    assert got["species exception"] == "OK"
    assert got["SMSP matrix plants"] == "OK"
    assert got["pinned species metadata"] == check_inputs.NO_PIN
    assert got["species list CSV"] == check_inputs.NO_PIN
    assert not [r for r in results if r.status in (check_inputs.MISSING, check_inputs.WRONG)]
    assert check_inputs.main(["--batch", "national"]) == 0


def test_check_inputs_reports_missing_with_a_how_line(tree, capsys):
    (check_inputs.CACHE / "mesa-v3/species-pinned-metadata/pinned-species-metadata.json").unlink()
    results = check_inputs.run_checks("national", "catalog-v3-8-0", None)
    missing = [r for r in results if r.status == check_inputs.MISSING]
    assert [r.name for r in missing] == ["pinned species metadata"]
    assert missing[0].how
    assert check_inputs.main(["--batch", "national"]) == 1
    assert "NOT checked" in capsys.readouterr().out


def test_check_inputs_reports_wrong_version(tree):
    tree("data/metrics/cache/mesa-v3/species-goals-calculator-a/birds.smtx.gz", b"other bytes")
    tree("layer-manifest/species-universe/z.json", b'{"z": 2}')
    tree("data/metrics/release-specs/catalog-v3-8-0/solution-catalog.json", json.dumps({"releaseId": "catalog-v3-7-1"}))
    got = statuses(check_inputs.run_checks("national", "catalog-v3-8-0", None))
    assert got["SMSP matrix birds"] == check_inputs.WRONG
    assert got["zero-range species list"] == check_inputs.WRONG
    assert got["solution catalog"] == check_inputs.WRONG
    assert check_inputs.main(["--batch", "national"]) == 1


def test_check_inputs_pinned_metadata_must_match_the_tracked_csvs(tree):
    tree("data/metrics/cache/mesa-v3/species-pinned-metadata/pinned-species-metadata.json", json.dumps({
        "format": "species-pinned-metadata-v1", "sourceSha256s": {"speciesCsv": "0" * 64, "endemicCsv": "0" * 64},
    }))
    assert statuses(check_inputs.run_checks("national", "catalog-v3-8-0", None))["pinned species metadata"] == check_inputs.WRONG


def test_check_inputs_environment_override_for_matrices(tree, tmp_path, monkeypatch):
    monkeypatch.setenv("METRICS_SPECIES_GOALS_SMSP_DIR", str(tmp_path / "elsewhere"))
    got = statuses(check_inputs.run_checks("national", "catalog-v3-8-0", None))
    assert got["SMSP matrix birds"] == check_inputs.MISSING


def test_check_inputs_packet_manifests(tree, tmp_path, monkeypatch):
    got = check_inputs.run_checks("sirap", "catalog-v3-8-0", None)
    assert [(r.status, r.path) for r in got if r.name.startswith("SIRAP packet")] == [(check_inputs.MISSING, "path not given")] * 2
    packets = tmp_path / "packets"
    packets.mkdir()
    (packets / "eje-cafetero.json").write_bytes(b"not the pinned bytes")
    got = statuses(check_inputs.run_checks("sirap", "catalog-v3-8-0", packets))
    assert got["SIRAP packet manifest eje-cafetero"] == check_inputs.WRONG
    assert got["SIRAP packet manifest orinoquia"] == check_inputs.MISSING
    monkeypatch.setitem(check_inputs.PACKET_MANIFEST_SHA256, "eje-cafetero", sha(b"not the pinned bytes"))
    assert statuses(check_inputs.run_checks("sirap", "catalog-v3-8-0", packets))["SIRAP packet manifest eje-cafetero"] == "OK"
