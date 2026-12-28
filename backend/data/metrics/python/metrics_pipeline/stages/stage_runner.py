"""Shared logic of the stage wrappers in this folder (listing, running, refusing).

Each stage_N_*.py file holds a docstring and an ordered list of Step records; this module does the rest.
Nothing here computes anything: a wrapper only starts the existing script as a subprocess with the flags it was given.

Path labels: PIPE = backend/data/metrics/python/metrics_pipeline, PY = backend/data/metrics/python.
The working directory is passed through unchanged, because every default path in the pipeline is relative to backend/.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

PIPE = Path(__file__).resolve().parents[1]
PY = PIPE.parent
BATCHES = ("national", "sirap")
_ROOTS = {"PIPE": PIPE, "PY": PY}


@dataclass(frozen=True)
class Step:
    name: str
    batch: str  # "national" or "sirap"
    script: str  # "PIPE/<file>" or "PY/<path>", resolved by script_path()
    reads: str
    writes: str
    note: str = ""
    # Scripts that import `metrics_pipeline.*` or a sibling package need PYTHONPATH; the 3.8.0 launchers set it only for sirap_release/main.py.
    needs_pythonpath: bool = False
    # Publishing steps refuse to start when nothing follows `--`.
    refuse_without_flags: bool = False


def script_path(step: Step) -> Path:
    root, _, rest = step.script.partition("/")
    return _ROOTS[root] / rest


def child_environment(step: Step, base: dict[str, str] | None = None) -> dict[str, str]:
    env = dict(os.environ if base is None else base)
    if step.needs_pythonpath:
        parts = [str(PY), str(PIPE)]
        if env.get("PYTHONPATH"):
            parts.append(env["PYTHONPATH"])
        env["PYTHONPATH"] = os.pathsep.join(parts)
    return env


def format_listing(title: str, doc: str, steps: list[Step], empty: dict[str, str]) -> str:
    lines = doc.strip().splitlines()
    for batch in BATCHES:
        batch_steps = [s for s in steps if s.batch == batch]
        lines += ["", f"{batch} batch:"]
        if not batch_steps:
            lines.append(f"  (no script) {empty.get(batch, 'nothing to run in this stage')}")
        for number, step in enumerate(batch_steps, 1):
            lines.append(f"  {number}. {step.name}: {step.script}")
            lines.append(f"       reads:  {step.reads}")
            lines.append(f"       writes: {step.writes}")
            if step.note:
                lines.append(f"       note:   {step.note}")
            if step.needs_pythonpath:
                lines.append("       env:    PYTHONPATH is set to PY and PIPE for this script")
    lines += [
        "",
        "Run one step (everything after -- goes to the script unchanged):",
        f"  python {Path(sys.argv[0]).name} --batch <national|sirap> --step <name> -- <flags>",
        f"  python {Path(sys.argv[0]).name} --batch <batch> --step <name> -- --help",
    ]
    return "\n".join(lines)


def refusal_text(step: Step) -> str:
    return (
        f"Refusing to start {step.script} without flags: publishing must be a deliberate act.\n"
        f"Read its flags first:  {sys.executable} {script_path(step)} --help\n"
        "Then pass them after --, for example:  ... -- --dry-run"
    )


def run_stage(
    title: str,
    doc: str,
    steps: list[Step],
    empty: dict[str, str] | None = None,
    argv: list[str] | None = None,
) -> int:
    """Entry point of every wrapper: list steps, or run one step. Returns the exit code."""
    empty = empty or {}
    args = list(sys.argv[1:] if argv is None else argv)
    extra: list[str] | None = None
    if "--" in args:
        split = args.index("--")
        args, extra = args[:split], args[split + 1 :]
    parser = argparse.ArgumentParser(
        description=title + " (wrapper: lists steps; runs one script when flags follow --)",
        epilog="Without --, only the steps are printed and nothing runs.",
    )
    parser.add_argument("--batch", choices=BATCHES)
    parser.add_argument("--step")
    ns = parser.parse_args(args)

    if extra is None:
        shown = [s for s in steps if ns.batch in (None, s.batch) and ns.step in (None, s.name)]
        print(format_listing(title, doc, shown if (ns.batch or ns.step) else steps, empty))
        return 0

    if ns.batch is None:
        parser.error("--batch national|sirap is required when running a step")
    candidates = [s for s in steps if s.batch == ns.batch]
    if not candidates:
        print(f"{title}, {ns.batch} batch: {empty.get(ns.batch, 'no script in this stage')}", file=sys.stderr)
        return 2
    if ns.step is None:
        if len(candidates) != 1:
            names = ", ".join(s.name for s in candidates)
            parser.error(f"--step is required in the {ns.batch} batch (choose one of: {names})")
        step = candidates[0]
    else:
        matching = [s for s in candidates if s.name == ns.step]
        if not matching:
            names = ", ".join(s.name for s in candidates)
            parser.error(f"no step {ns.step!r} in the {ns.batch} batch (choose one of: {names})")
        step = matching[0]

    if step.refuse_without_flags and not extra:
        print(refusal_text(step), file=sys.stderr)
        return 2
    command = [sys.executable, str(script_path(step)), *extra]
    return subprocess.run(command, env=child_environment(step)).returncode
