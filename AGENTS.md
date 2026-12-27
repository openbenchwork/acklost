# AGENTS.md — acklost

## Project

Power-loss durability tests for vector stores. Mounts each real engine on an
isolated LazyFS filesystem, checkpoints setup, makes acknowledged writes, cuts
power (SIGKILL + drop un-fsynced cache + remount), and verifies fresh-process
recovery by ID and exact vector search.

Public repo: `openbenchwork/acklost` (Apache-2.0).

## Rules

- Work only in this repo; do not touch sibling projects or workspace-level
  docs. No paid APIs, real models, model weights, GPUs, or secrets. All engine
  services bind loopback only.
- Keep engine versions, hypothesis/claims quotes, URLs, and scenario names
  pinned in `src/acklost/scenarios.py`; changing them changes the report.
- Run trials sequentially (never concurrently): Weaviate uses fixed loopback
  port 18080/50051 and each trial needs exclusive LazyFS mounts/processes.
  Always clean up mounts/process groups on failure.
- Never count harness errors as passes. Setup/mount/ACK failures are
  `harness_error`; open/recovery failures (corrupt manifest, WAL read error,
  verifier crash) are `recovery_error`; engine-served but unretrievable records
  are `total_loss`/`partial_loss`. Do not relax criteria in
  `classification.py` or hide recovery errors.
- Distinguish **confirmed absent through the engine API** from **inaccessible
  because recovery failed**. Keep claim strengths honest: `explicit_power_loss`
  / `explicit_crash` / `persistence` vs `commit_storage` (challenged, not
  broken) vs `descriptive`.
- Keep the checked-in evidence in `reports/` regenerated from the current code
  with `experiments/run_matrix.py`; do not hand-edit numbers in reports or
  docs without matching the JSON.
- `experiments/setup_lazyfs.sh` builds pinned LazyFS
  `3edad01aa936b81fed9bd64e47e725fc5ef6c977` patched for `RENAME_NOREPLACE` and
  `fallocate`; zvec worker/verifier needs `fallocate_shim.so` preloaded. Do not
  remove these or drop the bundled `libfuse3.so.3`/`libpcache.so.0`.
- LazyFS's argument parser treats any config path containing `-o` as missing
  (`strcasestr`). Keep the `/dev/shm/acklost-cfg-*` fallback config alive
  across remounts and remove it only with `cleanup_temp_config()` after the
  trial; a regression test guards this.
- No automatic upstream issue/PR filing. Reports are for human review; state
  clearly what is a known prior-art reproduction (Weaviate #13563, zvec #789)
  vs. unconfirmed observation (LanceDB 0-byte manifest).

## Pinned snapshot (2026-12-27)

- LazyFS commit `3edad01aa936b81fed9bd64e47e725fc5ef6c977` (patched)
- Qdrant `1.21.0` (`qdrant/qdrant:v1.21.0`), Weaviate `1.40.1`
  (`semitechnologies/weaviate:1.40.1`)
- Chroma `1.5.9`, LanceDB `0.42.1`, sqlite-vec `0.1.9`, zvec `0.9.0`
- Python 3.12.13; pytest 9.2.0; ruff 0.17.8
- Snapshot matrix: 315 trials, 0 harness errors, all criteria true
  (Qdrant/Chroma/sqlite-vec + SQLite controls durable; Weaviate total loss;
  LanceDB recovery error; zvec recovery error + flush SIGSEGV)

## Commands

```bash
uv sync --extra dev --extra engines
bash experiments/setup_lazyfs.sh        # patched LazyFS + fallocate shim
bash experiments/fetch_engines.sh       # pinned Qdrant/Weaviate binaries
uv run acklost check-tools

uv run ruff check .
uv run pytest -q -m "not live"          # offline unit/CLI/report/worker tests
uv run pytest -q -m live                # FUSE controls + one trial per engine
uv run pytest -q                        # all 23 tests when tools+engines present

uv run acklost run --scenario sqlite_full --scenario sqlite_off --trials 5
uv run acklost run --scenario zvec --trials 1 --keep-failures
uv run python experiments/run_matrix.py --output-dir reports
```

Environment overrides: `ACKLOST_TOOLS_DIR`, `ACKLOST_RUNTIME_DIR`,
`ACKLOST_LAZYFS_BIN`, `ACKLOST_FALLOCATE_SHIM`, `ACKLOST_QDRANT_BIN`,
`ACKLOST_WEAVIATE_BIN`, `ACKLOST_FUSERMOUNT`.

## Layout

- `src/acklost/scenarios.py` — 10 scenarios, claims/quotes/URLs, pinned versions
- `src/acklost/lazyfs.py` — mount lifecycle, cache checkpoint/clear, fallback config
- `src/acklost/runner.py` — trial orchestration for embedded engines/Qdrant/Weaviate
- `src/acklost/py_engine.py` — embedded write/verify subprocess protocol
- `src/acklost/classification.py` — classifications, verdicts, criteria
- `src/acklost/reporting.py` — tool provenance and JSON/CSV/Markdown export
- `src/acklost/execution.py` — sequential trial planner
- `src/acklost/cli.py` — `acklost list|check-tools|run`
- `src/acklost/http_utils.py` — stdlib HTTP helpers
- `experiments/` — setup/fetch scripts, `lazyfs.patch`, `fallocate_shim.c`, `run_matrix.py`
- `reports/` — `trials.json`, `summary.csv`, `summary.md`, `scenarios.json`, `findings.md`
- `docs/methodology.md` — protocol, engine APIs, patches/shims, scoring, limits
- `tests/` — 21 offline + 2 live tests
