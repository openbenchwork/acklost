# Acklost findings — v0.1.0

Snapshot date: **2026-12-27**  
Host: HP EliteDesk, Ubuntu, Python 3.12.13, kernel 7.0.0-48-generic (CPU-only)  
Harness: LazyFS commit `3edad01aa936b81fed9bd64e47e725fc5ef6c977` (patched),
pinned engine versions below, **315 power-cut trials**, **12,680 acknowledged
records**, **0 harness errors**. No paid APIs, model weights, GPUs, or secrets
were used. No upstream issues or PRs were filed.

## 1. Verdict against the proposal

Proposal criteria (`acklost`: power-loss durability tests for vector stores):

| Criterion | Required | Result |
|---|---|---|
| SQLite control behaves (syncing on survives, off loses) | yes | **50/50 durable** with `synchronous=FULL`; **50/50 total loss** with `synchronous=OFF` |
| Weaviate report reproduces | acknowledged imports lost after cut | **25/25 non-durable**: 5,000/5,000 acknowledged objects not retrievable in either immediate (20 trials) or memtable-flush/wait (5 trials) variants |
| One more broken promise confirmed | yes | **zvec 0.9.0**: 30/30 plain-insert trials fail WAL recovery, 10/10 explicit-`flush()` trials log orphan segment removal then **SIGSEGV**; across 40 trials 1,280/1,280 acknowledged docs are inaccessible |
| Every confirmed write must return by ID and exact vector search | check both | done for all 10 scenarios; no ID-present-but-unsearchable cases occurred; failures were either total retrieval loss or recovery errors |
| Judge against each engine's own docs | yes | claims and URLs in `reports/scenarios.json`; Qdrant/Chroma held, LanceDB challenged, sqlite-vec descriptive |
| Kill criteria (first two fail early) | not triggered | rig works, reproduction succeeded, additional explicit promise broken |
| MVP volume: 1,000 cuts each for 5 named engines | 5,000+ trials | **Not met as written.** This snapshot has 315 trials across 10 scenarios (including SQLite controls and zvec). Results are proof-of-concept with pinned versions, not loss-rate estimates |
| Shrink each failure to a short repro | useful | each scenario is one deterministic command (`acklost run --scenario zvec --trials 1 --keep-failures`); failures include engine error/log excerpts |

Overall criteria in `reports/trials.json`:

```json
{
  "control_sync_full_durable": true,
  "control_sync_off_loses": true,
  "weaviate_report_reproduced": true,
  "weaviate_flush_variant_non_durable": true,
  "additional_broken_promises": ["zvec"],
  "additional_broken_promise_scenarios": ["zvec", "zvec_flush"],
  "challenged_commit_claims": ["lancedb"],
  "one_more_broken_promise_confirmed": true,
  "harness_errors": 0,
  "total_trials": 315,
  "success": true
}
```

## 2. Matrix summary

| Scenario | Engine | Trials | Durable | Non-durable | Acked | Present | Query found | Missing / inaccessible | Classifications | Verdict | Claim status |
|---|---|---:|---:|---:|---:|---:|---:|---:|---|---|---|
| `sqlite_full` | SQLite `synchronous=FULL` | 50 | 50 | 0 | 800 | 800 | 800 | 0 | `{"durable": 50}` | durable | observed durable |
| `sqlite_off` | SQLite `synchronous=OFF` | 50 | 0 | 50 | 800 | 0 | 0 | 800 | `{"total_loss": 50}` | not durable | observed loss |
| `qdrant` | Qdrant 1.21.0 | 50 | 50 | 0 | 1,600 | 1,600 | 1,600 | 0 | `{"durable": 50}` | durable | **held** |
| `weaviate` | Weaviate 1.40.1 | 20 | 0 | 20 | 4,000 | 0 | 0 | 4,000 | `{"total_loss": 20}` | not durable | **broken** |
| `weaviate_flush` | Weaviate 1.40.1, flush 5 s, cut 10 s later | 5 | 0 | 5 | 1,000 | 0 | 0 | 1,000 | `{"total_loss": 5}` | not durable | **broken** |
| `chroma` | Chroma 1.5.9 | 30 | 30 | 0 | 960 | 960 | 960 | 0 | `{"durable": 30}` | durable | **held** |
| `lancedb` | LanceDB 0.42.1 | 30 | 0 | 30 | 960 | 0 | 0 | 960 | `{"recovery_error": 30}` | not durable | **challenged** |
| `sqlite_vec` | sqlite-vec 0.1.9 | 40 | 40 | 0 | 1,280 | 1,280 | 1,280 | 0 | `{"durable": 40}` | durable | observed durable |
| `zvec` | zvec 0.9.0, insert only | 30 | 0 | 30 | 960 | 0 | 0 | 960 | `{"recovery_error": 30}` | not durable | **broken** |
| `zvec_flush` | zvec 0.9.0, explicit `flush()` | 10 | 0 | 10 | 320 | 0 | 0 | 320 | `{"recovery_error": 10}` | not durable | **broken** |
| **Total** | | **315** | **170** | **145** | **12,680** | **4,640** | **4,640** | **8,040** | 170 durable, 75 total loss, 70 recovery error | | |

How to read the missing/inaccessible column:

- **Confirmed absent through the engine API:** 5,800 acked records
  (SQLite OFF 800, Weaviate 4,000, Weaviate flush 1,000). The engine opened
  and served requests, but none of the acknowledged objects could be retrieved.
- **Inaccessible because recovery failed:** 2,240 acked records
  (LanceDB 960, zvec 960, zvec_flush 320). The engine could not open or its
  verifier crashed; these counts mean "not retrievable", not a byte-level
  demonstration that every record was deleted.
- **Verified durable and searchable:** 4,640 acked records (SQLite FULL 800,
  Qdrant 1,600, Chroma 960, sqlite-vec 1,280). Every record found by ID was
  also found by exact vector search; no `vector_index_incomplete` or
  `vector_index_unavailable` classification occurred.

Pinned versions: LazyFS `3edad01aa936b81fed9bd64e47e725fc5ef6c977`,
Qdrant `1.21.0`, Weaviate `1.40.1`, Chroma `1.5.9`, LanceDB `0.42.1`,
sqlite-vec `0.1.9`, zvec `0.9.0`. Tool binary/package hashes and host details
are in the `tools` block of `trials.json`.

## 3. Scenario-by-scenario evidence

### 3.1 Controls — SQLite `synchronous=FULL` vs `OFF`

`PRAGMA synchronous=FULL`: "the SQLite database engine will use the xSync
method of the VFS to ensure that all content is safely written to the disk
surface prior to continuing." (`https://www.sqlite.org/pragma.html#pragma_synchronous`)

- **FULL:** 50/50 trials durable, 800/800 rows present after immediate power
  cut, duration 0.20–0.21 s/trial.
- **OFF:** 50/50 trials total loss, 0/800 rows present, 800 acked rows lost.
- The negative control proves the LazyFS `clear-cache` + remount actually drops
  un-fsynced writes; the positive control proves the pipeline preserves
  fsynced commits. A failure of either would set the matrix criterion false.

### 3.2 Qdrant 1.21.0 — explicit power-loss claim held

Claim (`https://qdrant.tech/documentation/manage-data/storage/`): "Once a change
has been added to the WAL, it will not be lost even if a power loss occurs."

- 50/50 trials durable; 1,600/1,600 points returned by scroll and by exact
  vector search; 0.80–0.94 s/trial.
- Collection creation occurred before the setup checkpoint; 32 points per trial
  were upserted with `wait=true` after the checkpoint. Cut was immediate after
  HTTP 200.

### 3.3 Chroma 1.5.9 — persistence claim held

Claim (`https://docs.trychroma.com/guides/performance/single-node`): "Chroma
durably persists each collection to disk."

- 30/30 trials durable; 960/960 records returned by `get(ids)` and vector query;
  0.96–1.09 s/trial. Embedded `PersistentClient`, 32 records/trial.
- Note the wording is a persistence statement, not an explicit per-write
  `fsync`/power-loss contract; labeled `persistence` in the matrix and held in
  this test.

### 3.4 sqlite-vec 0.1.9 — descriptive positive

No separate power-loss guarantee was found; sqlite-vec inherits SQLite
transaction behavior. Using the Python `sqlite3` default connection
(`synchronous=FULL`, rollback journal) and 32 inserted rows per trial:

- 40/40 trials durable; 1,280/1,280 rows returned by `SELECT` and by
  `embedding MATCH ... AND k = ...`; 0.26–0.46 s/trial.
- Classified `descriptive` / observed durable, not as a vendor promise.

### 3.5 Weaviate 1.40.1 — acknowledged object loss reproduced

Claims (`https://docs.weaviate.io/weaviate/concepts/storage`):

> Each write operation is immediately persisted and also tolerant to
> application and system crashes.

> By the time Weaviate has responded with a successful status to your ingestion
> request, an LSM store WAL entry will have been created.

Prior report: [weaviate/weaviate#13563](https://github.com/weaviate/weaviate/issues/13563)
(open, 2026-10-20): acknowledged imports lost after power failure; LSM WAL
`write()`n but not fsynced before ack, HNSW commit log fsynced only at
rotation; some objects return without vectors.

Observed on Weaviate 1.40.1 (`semitechnologies/weaviate:1.40.1`, class `Docs`,
`vectorizer: none`, 200 objects per trial, 8-D vectors):

- **`weaviate` (immediate cut):** 20/20 `total_loss`, 4,000/4,000 acknowledged
  objects not retrievable. Every restart log contains:
  `init prop length tracker: failed sanity check, empty prop len tracker file
  .../proplengths has length 0. Delete file and set environment variable
  RECOUNT_PROPERTIES_AT_STARTUP to true` and
  `failed to reload local index` / `tried to browse non-existing index for Docs`.
  Class schema itself survives (`GET /v1/schema` 200, `class_present: true`).
- **`weaviate_flush` (flush 5 s, wait 10 s):** 5/5 `total_loss`,
  1,000/1,000 acknowledged objects not retrievable. Same shard reload failure
  (`empty prop len tracker file`, `has length 0`) and GraphQL errors; every
  log tail in `trials.json` contains the empty tracker message.
- All 25 trials: `acked=200`, `present=0`, `query_found=0`; total 5,000
  acknowledged objects lost. `w2_log_tail` is recorded in each trial's details.
- **Honest deviation from #13563:** the issue also describes an intermediate
  state where objects return but their vectors are missing from HNSW after a
  memtable flush. In our 1.40.1 trials with `PERSISTENCE_MEMTABLES_FLUSH_DIRTY_AFTER_SECONDS=5`
  and a 10 s wait, restart instead failed to reload the shard (`empty prop len
  tracker file`) and GraphQL list/search failed with "non-existing index". We
  reproduced acknowledged loss and the failure of the "immediately persisted"
  promise, but not the precise objects-present/vectors-missing branch.

### 3.6 zvec 0.9.0 — explicit "never lost" promise broken

Claim (`https://zvec.org/en/docs/db/`): "Durable Storage: Write-ahead logging
(WAL) guarantees persistence — data is never lost, even on process crash or
power failure."

Prior report: [alibaba/zvec#789](https://github.com/alibaba/zvec/issues/789)
(open, 2026-09-28): no caller-visible way to know a write survives power loss;
a checkpoint/flush deletes the WAL before replacement files are fsynced; a
damaged manifest causes recovery to delete segments and then SIGSEGV.

Observed on zvec 0.9.0 (32 docs per trial, 4-D embeddings, HNSW/L2 index):

- **`zvec` (no explicit flush):** 30/30 `recovery_error`. Every fresh verifier
  fails to open the collection:
  `RuntimeError: Failed to prepare WAL file for reading:
  path[.../mnt/store/zvec/0/0.wal], segment[0], ret[-1]`.
  960 acknowledged docs inaccessible.
- **`zvec_flush` (explicit `collection.flush()` after insert):** 10/10
  `recovery_error`. Every verifier prints
  `[ WARN ... collection.cc:2572] Recovery removed orphan segment directory not
  referenced by manifest: path=.../mnt/store/zvec/0` and then terminates with
  `verify process exited rc=-11 (signal SIGSEGV)`. 320 acknowledged docs
  inaccessible.
- The explicit-`flush()` crash path matches the orphan-cleanup-then-SIGSEGV
  failure described in #789 (the issue attributes it to a non-atomic,
  checksum-less manifest; this harness records the observed warning, signal,
  and error excerpt rather than inspecting manifest bytes).
- Both scenarios are labeled `explicit_power_loss` and `broken`: zvec promises
  data is never lost on power failure in its documentation, yet none of the 40
  trials yields a reopenable collection.

### 3.7 LanceDB 0.42.1 — commit-storage claim challenged

Claim (`https://docs.lancedb.com/enterprise/v1-14-0/basics/guarantees`):
"A table transaction commits its changes atomically: readers see the committed
table version, not a partially applied transaction. ... A committed table
version is stored in the table's configured storage." The page does not state
an explicit fsync/power-loss guarantee for local embedded storage, so
`claim_strength` is `commit_storage`.

Observed on LanceDB 0.42.1, 32 appended rows per trial after a baseline table
and setup checkpoint:

- 30/30 `recovery_error`: `RuntimeError: lance error: Encountered corrupt file
  .../mnt/store/lancedb/docs.lance/_versions/18446744073709551613.manifest:
  Invalid format: manifest is only 0 bytes (minimum 16)`.
  960 acknowledged rows inaccessible.
- Because no explicit power-loss promise was found, the claim is marked
  **challenged** (not counted in `additional_broken_promises`). The observation
  is still a serious durability concern for local LanceDB users. A bounded
  GitHub issue search on 2026-12-27 found no matching public report for the
  0-byte manifest signature; this is **not maintainer-confirmed**.

## 4. Rig validation and failure classification

- **Harness errors:** 0 across 315 trials. A trial with setup/ACK/mount failure
  or a missing tool would be `harness_error`; criteria require zero.
- **Recovery vs loss:** Weaviate (open/serve but no data retrievable) is
  `total_loss`; LanceDB/zvec (open/recover fails or verifier segfaults) are
  `recovery_error`. Neither is silently treated as a pass.
- **Vector-index check:** 4,640 retrieved records all passed exact vector
  search; no partial losses occurred. The two-part oracle is still important:
  it is the failure mode reported in #13563.
- **Artifacts:** per-trial details include missing-ID samples, classification,
  duration, error excerpt, and for Weaviate the restart log tail. For
  `zvec_flush`, stderr excerpt contains the orphan-removal warning before
  SIGSEGV. Full JSON is `reports/trials.json`.

## 5. Prior art, novelty, and honesty

| Work | What it already establishes | Acklost's relationship |
|---|---|---|
| [LazyFS](https://github.com/dsrhaslab/lazyfs) (INESC TEC) | FUSE filesystem that caches writes and drops un-fsynced pages via `clear-cache`; crash-consistency harness for POSIX apps | Acklost uses LazyFS; adds two small patches (`RENAME_NOREPLACE`, `fallocate` handling), a zvec `fallocate` shim, and a cross-engine vector-store matrix. Not a new fault-injection method |
| [qdrant/crasher](https://github.com/qdrant/crasher) | Process-kill crash tests for Qdrant | Process kill alone does not discard page-cache/unsynced writes; LazyFS `clear-cache` adds power-loss semantics |
| [weaviate/weaviate#13563](https://github.com/weaviate/weaviate/issues/13563) (open) | Acknowledged Weaviate imports lost on power failure; LSM WAL/HNSW commit-log fsync analysis | Our 25 trials independently reproduce acknowledged loss on 1.40.1; flush variant manifests as shard-load failure, not the issue's exact objects-without-vectors state |
| [alibaba/zvec#789](https://github.com/alibaba/zvec/issues/789) (open) | Acknowledged data loss on power loss; flush/recovery deletes segments after damaged manifest then SIGSEGV | Our 40 zvec trials reproduce WAL-open failure (30/30) and orphan-removal-then-SIGSEGV after explicit flush (10/10) on 0.9.0; root cause is prior art, not a new claim |
| Vendor docs (SQLite, Qdrant, Chroma, LanceDB, sqlite-vec, zvec) | Durability/persistence claims | Quotes and URLs pinned in `reports/scenarios.json`; Qdrant/Chroma/sqlite-vec positive, LanceDB challenged, zvec broken, Weaviate broken |

**Novelty assessment:** medium. The value is a reproducible, CPU-only,
cross-engine power-cut harness with documented claims and minimal repro
commands, plus evidence that existing promises differ sharply. It is not a new
filesystem/simulator, and the two failing engines reproduce existing public
issue reports. Positive results on Qdrant/Chroma/sqlite-vec are single-node
observations on pinned versions, not a general certification.

**What this snapshot does not establish:**

- No 1,000-cut-per-engine MVP; 315 trials total, small synthetic datasets,
  single writer, single node, default configs.
- LazyFS drops unsynced cached writes; it does not simulate torn writes,
  device reordering, or filesystem metadata damage. Setup is checkpointed
  before measurement, so setup crash-safety is not tested.
- Weaviate object-presence is judged through GraphQL list/search because its
  shard load failed; raw on-disk object bytes were not separately counted.
- LanceDB has no explicit power-loss guarantee on the cited page; the 0-byte
  manifest finding needs maintainer review. No matching issue was found in a
  bounded search.
- zvec failures are recovery failures; whether some acknowledged docs still
  exist on disk is not enumerable while the collection cannot open or crashes.
- No upstream issues or PRs were filed automatically; these reports are for
  human review.

## 6. Reproduce

```bash
uv sync --extra dev --extra engines
bash experiments/setup_lazyfs.sh
bash experiments/fetch_engines.sh
uv run acklost check-tools
uv run pytest -q                      # 21 offline + 2 live tests
uv run python experiments/run_matrix.py --output-dir reports

# Single-scenario repros:
uv run acklost run --scenario sqlite_full --scenario sqlite_off --trials 5 --quiet
uv run acklost run --scenario weaviate_flush --trials 1 --keep-failures
uv run acklost run --scenario zvec_flush --trials 1 --keep-failures
```

Methodology: [`../docs/methodology.md`](../docs/methodology.md). Raw evidence:
[`trials.json`](trials.json), [`summary.csv`](summary.csv),
[`summary.md`](summary.md), [`scenarios.json`](scenarios.json).
