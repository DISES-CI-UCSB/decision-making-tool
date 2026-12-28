# Rules for AI coding agents: metrics pipeline

Read [`README.md`](README.md) first. Use its words (batch, scenario, AOI, AOI level, scope, stage 1 to 10) in code, comments, commits and replies. Section 8 translates them into the names the code uses.

## Never

- **Never bulk-delete, move or overwrite `data/metrics/cache/` or `data/metrics/generated/`.** In a worktree they are often links into the main checkout, shared by everyone, and take days to rebuild.
- **Never let an experiment use the default folders.** Pass your own `--output-dir` and `--cache-dir`. Both defaults point into the shared folders.
- **Never publish (stage 9) or write to Vercel Blob or a GCS bucket** unless the user asked for that upload in this conversation. Published files are permanent: use a new release id, never overwrite.
- **Never change a number, unit, JSON key or file format as a side effect.** Refactors must leave outputs identical. A deliberate change needs the user's agreement and a new release.
- **Never run `pip install` into an environment you did not create.**

## Before you change code

- Find the stage first: run `python stages/stage_<n>_<name>.py` with no arguments to see its scripts, reads and writes.
- Long runs must be able to resume: use `--cache-policy use-cache`, and create release plans with it. `recompute-all` throws away finished work on every rerun.
- Changing a metric definition, a flag default or an environment variable marks every cached result as out of date, which means a full recompute. Say so before doing it.
- `scope == "sirap"` sends a scenario down a different path in many places. Check both batches.
- Departments, municipalities and other AOIs have no ground truth. If one of those numbers moves, explain why; no check will catch it for you.

## After you change code

Run from `backend/`, with a Python that has `data/metrics/python/requirements.txt` installed:

| You changed | Run |
| -- | -- |
| anything | `python -m pytest data/metrics/python/tests` for the files you touched |
| a metric definition | `python data/metrics/python/metrics_pipeline/generate_metrics_docs.py`, then commit the updated `README.md` |
| which script a stage runs, or a path it reads | the step list in `stages/`, the script's header, and sections 2 and 4 of `README.md` |
| how a number is calculated | one scenario before and after, in private folders, and compare every value |

Report what you ran and what you didn't. Most tests use made-up data, and several real-data tests skip themselves when the files are absent, so passing tests do not prove the numbers are unchanged.
