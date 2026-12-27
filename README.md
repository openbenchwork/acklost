# acklost

[![CI](https://github.com/openbenchwork/acklost/actions/workflows/ci.yml/badge.svg)](https://github.com/openbenchwork/acklost/actions/workflows/ci.yml)

**Power-loss durability tests for vector stores — acknowledged writes that vanish.**

Acklost mounts each engine's storage on an isolated [LazyFS](https://github.com/dsrhaslab/lazyfs)
fault-injection filesystem, checkpoints its setup, makes real writes against the
real engine, waits for the engine to acknowledge them, cuts power (SIGKILL the
process + drop every cached page that was not fsynced + unmount/remount), and
opens the storage in a fresh process. Every acknowledged record must come back
**both by ID and by exact vector search** to count as durable.

Everything is CPU-only, local, and repeatable: small synthetic 4-D/8-D
vectors, no embedding models, no GPU, no paid APIs, no network beyond fetching
the pinned open-source tools and engines at setup time.

## Snapshot — 2026-12-27

**315 power-cut trials**, **12,680 acknowledged records**, **0 harness errors**.
The rig's own controls behave, the Weaviate acknowledged-loss report reproduces,
and one more explicit durability promise breaks: **zvec**.

| Scenario | Engine | Trials | Durable | Outcome | Claim strength | Claim status | Acked records |
|---|---|---:|---:|---|---|---|---:|
| `sqlite_full` | SQLite, `synchronous=FULL` | 50 | 50 | durable 50/50 | control | observed durable | 800 |
| `sqlite_off` | SQLite, `synchronous=OFF` | 50 | 0 | total loss 50/50 | control | observed loss | 800 |
| `qdrant` | Qdrant 1.21.0 | 50 | 50 | durable 50/50 | explicit power loss | **held** | 1,600 |
| `weaviate` | Weaviate 1.40.1 | 20 | 0 | total loss 20/20 | explicit crash | **broken** | 4,000 |
| `weaviate_flush` | Weaviate 1.40.1, flush 5 s, cut at 10 s | 5 | 0 | total loss 5/5 | explicit crash | **broken** | 1,000 |
| `chroma` | Chroma 1.5.9 | 30 | 30 | durable 30/30 | persistence | **held** | 960 |
| `lancedb` | LanceDB 0.42.1 | 30 | 0 | recovery error 30/30 | commit storage | **challenged** | 960 |
| `sqlite_vec` | sqlite-vec 0.1.9 | 40 | 40 | durable 40/40 | descriptive | observed durable | 1,280 |
| `zvec` | zvec 0.9.0, insert only | 30 | 0 | recovery error 30/30 | explicit power loss | **broken** | 960 |
| `zvec_flush` | zvec 0.9.0, explicit `flush()` | 10 | 0 | recovery error 10/10 | explicit power loss | **broken** | 320 |
| **Total** | | **315** | **170** | **145 non-durable** | | | **12,680** |

Pinned versions: LazyFS commit `3edad01aa936b81fed9bd64e47e725fc5ef6c977`
(patched), Qdrant `1.21.0` (`qdrant/qdrant:v1.21.0`), Weaviate `1.40.1`
(`semitechnologies/weaviate:1.40.1`), Chroma `1.5.9`, LanceDB `0.42.1`,
sqlite-vec `0.1.9`, zvec `0.9.0`; Python 3.12.13.

### What happened

- **Controls validate the rig.** SQLite `PRAGMA synchronous=FULL` survived 50/50
  immediate power cuts (800/800 rows present and queryable); `synchronous=OFF`
  lost all 50/50 (0/800 rows). A harness that cannot tell these apart would be
  untrustworthy, so both are hard success criteria.
- **Weaviate loses every acknowledged object in this test.** 25 trials (20
  immediate + 5 with the 5 s memtable-flush setting and a 10 s wait before the
  cut) acknowledged 5,000 objects, then returned **0/5,000** after restart.
  The class schema survives (`class_present: true`) but the shard fails to
  reload: `init prop length tracker: failed sanity check, empty prop len tracker
  file .../proplengths has length 0`, and GraphQL list/near-vector both fail
  with `tried to browse non-existing index for Docs`. This reproduces the
  acknowledged-loss part of
  [weaviate/weaviate#13563](https://github.com/weaviate/weaviate/issues/13563);
  the flush variant surfaced as shard-load failure, not the secondary
  "objects present but HNSW vectors missing" state.
- **zvec is explicitly broken twice.** Plain inserts: all 30 verifiers fail to
  open the collection with `Failed to prepare WAL file for reading:
  path[.../zvec/0/0.wal], segment[0], ret[-1]` (960 acknowledged docs
  inaccessible). Explicit `collection.flush()`: all 10 verifiers log
  `Recovery removed orphan segment directory not referenced by manifest` and
  then die with **SIGSEGV** (320 acknowledged docs inaccessible). This matches
  the mechanisms in [alibaba/zvec#789](https://github.com/alibaba/zvec/issues/789);
  zvec's docs still promise "Write-ahead logging (WAL) guarantees persistence —
  data is never lost, even on process crash or power failure."
- **LanceDB challenged, not declared a broken power-loss promise.** All 30
  restarts fail with `Encountered corrupt file .../_versions/
  18446744073709551613.manifest: Invalid format: manifest is only 0 bytes
  (minimum 16)`; 960 acknowledged rows are inaccessible. The public Guarantees
  page says a committed table version is stored in configured storage but makes
  no explicit fsync/power-loss guarantee, so the claim is marked **challenged**,
  not broken.
- **Claims that held:** Qdrant 50/50 (1,600/1,600 by ID and exact vector
  search), Chroma 30/30 (960/960), sqlite-vec 40/40 (1,280/1,280 with SQLite's
  default rollback journal and `synchronous=FULL`).

No partial-loss or vector-index-only failure cases occurred: every trial that
retrieved records also found them by exact vector search, and every failing
engine either retrieved none (total loss) or could not open/recover at all
(`recovery_error`). No harness errors were counted as passes.

### Success criteria (all true in `reports/trials.json`)

| Criterion | Result |
|---|---|
| SQLite control `synchronous=FULL` survives power cut | true |
| SQLite control `synchronous=OFF` loses acknowledged commits | true |
| Weaviate #13563 acknowledged loss reproduced | true |
| Weaviate flush/wait variant non-durable | true |
| Additional broken promise beyond Weaviate | `zvec` (`zvec`, `zvec_flush`) |
| Commit-storage claim challenged | `lancedb` |
| Harness errors | **0** |
| Total trials | **315** |

Reports:
[`reports/summary.md`](reports/summary.md) ·
[`reports/summary.csv`](reports/summary.csv) ·
[`reports/trials.json`](reports/trials.json) (full per-trial evidence, error
excerpts, engine restart logs) ·
[`reports/scenarios.json`](reports/scenarios.json) (claims, quotes, URLs) ·
[`reports/findings.md`](reports/findings.md) (narrative, prior art, limits) ·
[`docs/methodology.md`](docs/methodology.md).

## Quick start

Requirements: Linux with FUSE (`/dev/fuse`, `fusermount3`), Python 3.11+,
[`uv`](https://docs.astral.sh/uv/), Docker (used by the setup scripts to build
LazyFS and extract engine binaries), and a C compiler (or Docker fallback).

```bash
uv sync --extra dev --extra engines

# 1. Build patched LazyFS + fallocate shim into .runtime/tools/
bash experiments/setup_lazyfs.sh

# 2. Extract pinned Qdrant 1.21.0 and Weaviate 1.40.1 binaries
bash experiments/fetch_engines.sh

# 3. Verify prerequisites and run offline tests
uv run acklost check-tools
uv run ruff check .
uv run pytest -q -m "not live"

# 4. Live power-cut tests (needs FUSE + tooling + engines)
uv run pytest -q -m live

# 5. Reproduce the checked-in 315-trial matrix (~6 minutes)
uv run python experiments/run_matrix.py --output-dir reports

# Or run individual scenarios
uv run acklost list
uv run acklost run --scenario sqlite_full --scenario sqlite_off --trials 5
uv run acklost run --scenario zvec --trials 1 --keep-failures \
  --json-out /tmp/zvec-trial.json
```

`acklost run --trials 1` runs one trial of all 10 scenarios with the same
criteria and exits 0 when the matrix succeeds. `--keep-failures` keeps the
trial directory and its engine logs for inspection.

### Python API

```python
from acklost.runner import run_trial
from acklost.scenarios import SCENARIOS_BY_NAME

result = run_trial(SCENARIOS_BY_NAME["qdrant"], 0)
print(result.classification, result.acked, result.present, result.query_found)
```

### Environment overrides

`ACKLOST_TOOLS_DIR`, `ACKLOST_RUNTIME_DIR`, `ACKLOST_LAZYFS_BIN`,
`ACKLOST_FALLOCATE_SHIM`, `ACKLOST_QDRANT_BIN`, `ACKLOST_WEAVIATE_BIN`,
`ACKLOST_FUSERMOUNT`.

## How a power-cut trial works

1. **Isolated mount.** Each trial gets a fresh LazyFS mount with its own
   backing root, config, 128 MiB cache, and FIFO. LazyFS caches writes and only
   copies them to the backing root on `fsync`/`cache-checkpoint` (or a
   `clear-cache` fault drops them).
2. **Setup + checkpoint.** The engine creates its collection/table/schema on
   the mount and becomes ready. The harness sends `lazyfs::cache-checkpoint`,
   which writes the current cache to the backing root so the setup baseline is
   preserved regardless of engine fsync behavior during setup. Only writes made
   *after* this point face the simulated power cut.
3. **Acknowledged writes.** The worker receives `GO`, performs the engine's
   real write API, checks every returned success/status, and prints `ACK`
   only after all writes are acknowledged (per-row commits for SQLite,
   `wait=true` for Qdrant, HTTP 200 + per-object `SUCCESS` for Weaviate,
   `add` return for Chroma/LanceDB, status code 0 for zvec, `commit` for
   sqlite-vec).
4. **Power cut.** The harness SIGKILLs the engine/worker process group, sends
   `lazyfs::clear-cache` (drops every cached page not yet on the backing root,
   including un-fsynced WAL/data writes), then unmounts and remounts LazyFS.
5. **Fresh verification.** A new process opens the storage from scratch and
   checks every acknowledged ID by ID and by exact vector search (tiny fixed
   query vector). An open/recovery failure is a `recovery_error`; missing
   records are `total_loss`/`partial_loss`; indexed-but-unsearchable records
   are `vector_index_incomplete`/`vector_index_unavailable`.

Classification definitions:

| Classification | Meaning |
|---|---|
| `durable` | All acknowledged records returned by ID and exact vector search. |
| `total_loss` | Engine opened, but 0 acknowledged records were retrievable. |
| `partial_loss` | Some acknowledged records retrievable, some lost. |
| `vector_index_incomplete` | Records returned by ID but not by vector search (no query error). |
| `vector_index_unavailable` | Records returned by ID but vector query failed. |
| `recovery_error` | Fresh process could not open/recover the storage (e.g., corrupt manifest, WAL read failure, SIGSEGV). |
| `harness_error` | Setup/ack/mount failure before the cut; never counted as a pass. |

Claims are judged against each engine's own documentation (`claim_strength`:
`explicit_power_loss`, `explicit_crash`, `persistence`, `commit_storage`,
`descriptive`, or `control`). A non-durable explicit promise is **broken**; a
non-durable `commit_storage` claim is **challenged**; descriptive scenarios are
observed only.

## The LazyFS harness

- **Pinned patched LazyFS.** `experiments/setup_lazyfs.sh` builds LazyFS at
  commit `3edad01aa936b81fed9bd64e47e725fc5ef6c977` inside Ubuntu 24.04 and
  applies [`experiments/lazyfs.patch`](experiments/lazyfs.patch):
  - accept `RENAME_NOREPLACE` in `lfs_rename` and forward `renameat2` (zvec
    creates index files with `renameat2(..., RENAME_NOREPLACE)`);
  - add a `fallocate` operation that succeeds for `mode=0`/`FALLOC_FL_KEEP_SIZE`
    and returns `-EOPNOTSUPP` for hole-punch/other modes.
- **Bundled libraries.** The built binary is run with `LD_LIBRARY_PATH`
  pointing at the bundled `libpcache.so.0` and `libfuse3.so.3`.
- **`fallocate` shim.** libfuse's `subdir` module does not forward `fallocate`
  on the tested version (`EOPNOTSUPP`), which zvec treats as an index-creation
  failure. [`experiments/fallocate_shim.c`](experiments/fallocate_shim.c) is
  preloaded only for zvec worker/verifier processes and turns
  `FALLOC_FL_KEEP_SIZE`/`fallocate(0)` and `posix_fallocate` into success.
  It only covers preallocation hints; writes still go through LazyFS's cache
  and data is still dropped by `clear-cache`.
- **Config path quirk.** LazyFS's hand-written argument parser treats any
  `--config-path` containing `-o` as absent (`strcasestr(path, "-o")`), so when
  the trial path contains `-o` (e.g., pytest's `pytest-of-moy` temp dirs) the
  harness keeps the config in `/dev/shm/acklost-cfg-<pid>-<hex>/` across
  remounts and removes it after the trial.
- **Execution.** Trials run one at a time in unique directories; Qdrant uses
  free loopback ports, Weaviate uses loopback port 18080 and a fresh data dir,
  embedded engines run in isolated worker/verifier subprocesses.

## Scope and limitations

- LazyFS simulates a power cut by dropping cached, un-fsynced writes and
  reloading the backing directory. It is not a hardware block-layer fault
  injector: no torn sectors, reordered device caches, or filesystem metadata
  corruption beyond dropped un-fsynced pages. Setup state is explicitly
  checkpointed before the measured write phase, so the test covers the
  measured writes, not setup ordering.
- Small deterministic datasets (16–200 records/trial), single-node default
  configurations, one batch per trial, no replication, snapshots, compaction
  stress, fsync-tuning sweeps, or partial-write mid-request cuts.
- "Present" means retrievable through the engine's own API, not forensic file
  existence. For `recovery_error` cases the 0 present/missing counts mean
  "unverifiable because recovery failed", not a byte-level proof of deletion.
- Weaviate flush variant: the checked-in 5 trials show shard reload failure
  (`empty prop len tracker file`), not the exact "objects back without
  vectors" intermediate branch described in #13563.
- The 30 LanceDB failures challenge the commit-storage wording; that page has
  no explicit fsync/power-loss guarantee, so it is not labeled a broken
  promise. No matching public LanceDB issue was found in the bounded search.
- zvec results are classified `recovery_error` (collection cannot open or
  verifier crashes with SIGSEGV), not measured "some acked records were
  deleted"; the latter cannot be enumerated when recovery itself fails.
- The proposal's full MVP of 1,000 cuts per engine was not run; this snapshot
  has 315 trials across 10 scenarios. Results are version-pinned and do not
  establish behavior on other versions, filesystems, or hardware.
- No upstream issues or PRs were filed. Reports are for human review.

## Prior art and honesty

- **[LazyFS](https://github.com/dsrhaslab/lazyfs)** (INESC TEC) is the
  fault-injection filesystem doing the power-loss simulation. Acklost is a
  harness and cross-engine test matrix built on it, not a new simulator.
  [`qdrant/crasher`](https://github.com/qdrant/crasher) also predates this work
  for Qdrant, but kills the process without discarding unsynced page cache.
- **[weaviate/weaviate#13563](https://github.com/weaviate/weaviate/issues/13563)**
  (open, 2026-10-20) already reports acknowledged Weaviate import loss after
  power failure and analyzes LSM WAL / HNSW commit-log fsync behavior. Our
  trials reproduce acknowledged object loss on 1.40.1; the flush variant
  surfaces as shard-load failure rather than the issue's secondary branch.
- **[alibaba/zvec#789](https://github.com/alibaba/zvec/issues/789)** (open,
  2026-09-28) already reports that power loss can lose acknowledged data and
  that a damaged manifest makes recovery delete segments then SIGSEGV. Our
  zvec/zvec_flush trials reproduce the WAL-open failure and the
  orphan-cleanup-then-SIGSEGV failure on 0.9.0. The root cause is prior art,
  not a new claim.
- **Positive results** for Qdrant, Chroma, sqlite-vec and the SQLite controls
  are single-node observations on the pinned versions/configs, not a general
  durability certification. Chroma and LanceDB documentation quotes are
  "durably persists" and "committed table version stored in configured
  storage", weaker than explicit per-write fsync promises.

Full evidence and limitations: [`reports/findings.md`](reports/findings.md) and
[`docs/methodology.md`](docs/methodology.md).

## Repository layout

```text
src/acklost/
  scenarios.py    10 scenarios, vendor quotes/URLs, expected outcomes, versions
  lazyfs.py       LazyFS mount/unmount, checkpoint/clear-cache, fallback config
  py_engine.py    embedded worker/verifier for SQLite, Chroma, LanceDB, sqlite-vec, zvec
  runner.py       power-cut orchestration for embedded engines, Qdrant, Weaviate
  classification.py  result model, claims/verdicts, criteria, aggregation
  reporting.py    JSON/CSV/Markdown summaries and tool provenance
  execution.py    sequential trial planner
  cli.py          acklost list|check-tools|run
  http_utils.py   stdlib HTTP helpers
experiments/
  setup_lazyfs.sh  build pinned LazyFS + bundle libs + fallocate shim
  fetch_engines.sh extract pinned Qdrant/Weaviate binaries from images
  lazyfs.patch     RENAME_NOREPLACE + fallocate support
  fallocate_shim.c zvec preallocation shim
  run_matrix.py    full 315-trial matrix + reports
reports/
  trials.json      full per-trial evidence, errors, restart-log excerpts, provenance
  summary.csv      one row per scenario
  summary.md       criteria, scenario table, representative failures, claims
  scenarios.json   scenario/claim manifest
  findings.md      narrative findings, prior art, limitations
docs/methodology.md  protocol, oracle, LazyFS patch, scoring, limits
tests/             21 offline + 2 live tests (controls + every engine)
```

## License

Apache-2.0. See [LICENSE](LICENSE).
