# Changelog

## [0.1.0] - 2026-12-27

Initial public release.

### Added

- **Power-cut harness** (`src/acklost/lazyfs.py`, `runner.py`,
  `py_engine.py`): isolated LazyFS mounts with setup checkpoint, acknowledged
  writes, SIGKILL process-group + `lazyfs::clear-cache` + remount, and fresh
  process verification by ID and exact vector search.
- **10 built-in scenarios** (`src/acklost/scenarios.py`):
  - SQLite `synchronous=FULL` and `synchronous=OFF` controls;
  - Qdrant 1.21.0, Weaviate 1.40.1 (immediate and flush/wait variants),
    Chroma 1.5.9, LanceDB 0.42.1, sqlite-vec 0.1.9, zvec 0.9.0 (plain insert
    and explicit `flush()`);
  - vendor claim quotes, URLs, expected outcomes, and claim strengths.
- **Classification and reporting** (`classification.py`, `reporting.py`,
  `execution.py`, `cli.py`, `http_utils.py`): durable/total-loss/partial-loss/
  vector-index-incomplete/unavailable/recovery-error/harness-error outcomes,
  claim verdicts, success criteria, tool provenance, JSON/CSV/Markdown export.
- **CLI**: `acklost list`, `acklost check-tools`, `acklost run` with scenario
  selection, trial/record overrides, `--keep-failures`, and report outputs.
- **Reproducible tooling** (`experiments/`):
  - `setup_lazyfs.sh` builds pinned LazyFS commit
    `3edad01aa936b81fed9bd64e47e725fc5ef6c977` with patches for
    `RENAME_NOREPLACE` (`renameat2`) and `fallocate` preallocation support,
    bundles `libpcache.so.0` and `libfuse3.so.3`;
  - `fallocate_shim.c` preload shim for zvec through libfuse's `subdir` module;
  - `fetch_engines.sh` extracts pinned Qdrant 1.21.0 and Weaviate 1.40.1
    binaries from their Docker images;
  - `run_matrix.py` runs the full 315-trial matrix and writes `reports/`.
- **Checked-in evidence** (`reports/`):
  - 315 trials, 12,680 acknowledged records, 0 harness errors;
  - SQLite FULL 50/50 durable; SQLite OFF 50/50 total loss;
  - Qdrant 50/50 durable, Chroma 30/30 durable, sqlite-vec 40/40 durable;
  - Weaviate 20/20 immediate and 5/5 flush/wait total loss (5,000/5,000 acked
    objects lost; shard reload fails with empty prop len tracker file);
  - LanceDB 30/30 recovery error from 0-byte manifest (commit storage
    claim challenged);
  - zvec 30/30 plain-insert WAL read failure and 10/10 explicit-`flush()`
    SIGSEGV after orphan segment removal (explicit power-loss promise broken);
  - `summary.md`, `summary.csv`, `trials.json` (per-trial evidence and restart
    log tails), `scenarios.json`, `findings.md`.
- **Documentation**: `README.md`, `docs/methodology.md`, `AGENTS.md`.
- **Tests**: 23 tests (21 offline unit/CLI/reporting/worker tests + 2 live
  tests covering SQLite controls and one live trial of every engine).
- **CI**: `unit` job (ruff + offline tests) and `live` job (installs engines
  and FUSE, builds patched LazyFS, fetches pinned engine binaries, runs live
  tests and a one-trial-per-scenario matrix).

### Notes

- Uses the real engines on LazyFS; no paid APIs, model weights, GPUs, or
  secrets are used.
- Weaviate results reproduce the acknowledged-loss behavior reported in
  `weaviate/weaviate#13563`; the flush/wait variant surfaces as shard reload
  failure rather than the issue's exact objects-without-vectors state.
- zvec results independently reproduce the WAL/recovery and orphan-removal
  SIGSEGV mechanisms reported in `alibaba/zvec#789`; the root cause is prior
  art, not a new claim.
- The proposal's 1,000-cut-per-engine MVP was not executed; this release is a
  315-trial proof-of-concept snapshot. No upstream issues or PRs were filed.
