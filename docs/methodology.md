# Methodology

## Question and oracle

Acklost asks: **after an engine acknowledges a write, does that write survive a
simulated power cut and remain retrievable both by external ID and by exact
vector search?** The oracle is the real engine, tested on its real storage
format through a LazyFS mount, not a model or a mock.

Pinned for the 2026-12-27 snapshot:

| Component | Version / source |
|---|---|
| LazyFS | commit `3edad01aa936b81fed9bd64e47e725fc5ef6c977` + `experiments/lazyfs.patch` |
| Qdrant | `1.21.0` (`qdrant/qdrant:v1.21.0`, extracted binary) |
| Weaviate | `1.40.1` (`semitechnologies/weaviate:1.40.1`, extracted binary) |
| Chroma | `chromadb==1.5.9` (`PersistentClient`) |
| LanceDB | `lancedb==0.42.1` |
| sqlite-vec | `sqlite-vec==0.1.9` |
| zvec | `zvec==0.9.0` |
| Python | 3.12.13 (host kernel 7.0.0-48-generic, glibc 2.43) |

No embedding models or GPUs are involved. Vectors are fixed synthetic values:

- 4-D engines: `vec4(i) = [1.0, (i+1) * 0.01, 0.0, 0.0]`, query
  `[1.0, 0.0, 0.0, 0.0]`.
- Weaviate: 8-D vectors `[(i*8+j)/1000 + 0.001 for j in range(8)]`, near-vector
  query `[0,0,0,0,0,0,0,0]`; we check that returned IDs include the
  acknowledged object IDs, not ranking order.

## Power-cut protocol

Each trial is isolated in its own directory under the runtime root (default
`.runtime/trials`, override `ACKLOST_RUNTIME_DIR`).

1. **Create scenario storage on a fresh LazyFS mount.**
   `LazyFS(base)` creates `base/mnt` and `base/root`, writes a config with a
   per-trial FIFO, logs, `cache.simple.custom_size = "128mb"`,
   `blocks_per_page = 1`, `apply_eviction = false`. The daemon runs as
   `lazyfs <mnt> --config-path <config> -o modules=subdir -o subdir=<root> -s`
   with `LD_LIBRARY_PATH` pointing at the bundled `libpcache.so.0` and
   `libfuse3.so.3`. Mount readiness requires `/proc/mounts` to list the mount
   and the log to reach `running LazyFS...`/waiting for fault commands.
2. **Setup the engine and wait until ready.** All engine files live under the
   filesystem mounted at `mnt/store` (or `mnt/weaviate`, `mnt/qdrant`):
   - SQLite controls: create `control.sqlite` table `docs` on a connection
     with `PRAGMA synchronous=FULL` (or `OFF`) and commit.
   - Qdrant: start the server with storage inside the mount, wait for `GET /`,
     create collection `docs` (4-D cosine vectors).
   - Weaviate: start the server with `PERSISTENCE_DATA_PATH` inside the mount
     and port 18080, wait for `/v1/.well-known/ready`, create class `Docs`
     (`vectorizer: none`, int property `n`).
   - Chroma: `PersistentClient(path=mnt/store/chroma)` and create collection
     `docs`.
   - LanceDB: `lancedb.connect(mnt/store/lancedb)` and create table `docs`
     with one baseline row (`id=-1`).
   - sqlite-vec: `sqlite3.connect(mnt/store/vec.sqlite)`, load extension,
     create virtual table `vec0(id integer primary key, embedding float[4])`.
   - zvec: `zvec.create_and_open(mnt/store/zvec, schema)` with an `n` INT64
     field and a 4-D FP32 vector `embedding` using an HNSW/L2 index. The zvec
     worker/verifier environment includes the `fallocate_shim.so` preload.
3. **Checkpoint setup.** The harness sends `lazyfs::cache-checkpoint` to the
   FIFO and waits for `checkpoint is done.` in the LazyFS log. LazyFS copies
   the current cache to the backing root without requiring the engine to have
   fsynced. This deliberately makes the *setup baseline* (schema, empty
   collection, connection state) survive later cache clears, isolating the
   measurement to writes performed after this point. This is a clean-baseline
   protocol, not a claim that setup itself was crash-safe.
4. **Acknowledged write phase.** The engine performs its real write API for the
   configured record count and reports ACK only after all writes return
   success:
   - SQLite: one `INSERT` + `commit()` per row, 16 rows.
   - Qdrant: `PUT /collections/docs/points?wait=true` with 32 points and
     payload `{"n": i}`.
   - Weaviate: one `POST /v1/batch/objects` with 200 objects (HTTP 200, array
     length 200, every result status `SUCCESS`).
   - Chroma: `collection.add(ids, metadatas, embeddings)` for 32 records.
   - LanceDB: `table.add([...])` appending 32 rows to the baseline table.
   - sqlite-vec: 32 `INSERT`s followed by `commit()`.
   - zvec: `collection.insert([...])` for 32 docs; every returned status must
     have `code == 0`. `zvec_flush` additionally calls `collection.flush()`.
   The scenario may sleep `delay_s` after ACK (only `weaviate_flush` does:
   10 s with `PERSISTENCE_MEMTABLES_FLUSH_DIRTY_AFTER_SECONDS=5`).
5. **Power cut.** SIGKILL the engine/server process group (fresh process
   boundary), then send `lazyfs::clear-cache` and wait for `cache is cleared.`
   (drops every cached page not yet written to the backing root, including
   un-fsynced WAL/data writes), then unmount and remount LazyFS.
6. **Fresh verification.** Start a new process against the remounted storage:
   - **SQLite controls:** `SELECT id FROM docs ORDER BY id` (presence); query
     counts as present for controls because there is no vector index.
   - **Qdrant:** `GET /collections/docs`, `POST .../points/scroll` (by ID) and
     `POST .../points/search` with `[1,0,0,0]`, limit `n+20`.
   - **Weaviate:** `GET /v1/schema` (check class), GraphQL
     `{ Get { Docs(limit: 10000) { _additional { id } } } }` (presence) and
     GraphQL `nearVector` (exact vector search). GraphQL errors are recorded.
   - **Chroma:** reopen `PersistentClient` and `get_collection("docs")`,
     `collection.get(ids=ids)` and `collection.query(query_embeddings=[[1,0,0,0]], n_results=n+1)`.
   - **LanceDB:** `db.open_table("docs")`, read Arrow rows (presence, excluding
     baseline `id=-1`) and `table.search([1,0,0,0]).limit(...).to_list()`.
   - **sqlite-vec:** reopen DB + extension, select IDs, run `embedding MATCH ?
     AND k = ?` with the query vector.
   - **zvec:** `zvec.open(path)`, `collection.fetch(ids, include_vector=True)`
     (presence) and `collection.query(zvec.VectorQuery("embedding",
     vector=[1,0,0,0]), topk=n+5)`.
   A verifier exception or non-zero process exit (including SIGSEGV) is
   recorded as `recovery_error`, with the exit signal and stderr excerpt.

LazyFS's `clear-cache` is the power-loss model: any engine write that was only
`write()`n to the page cache (including LazyFS's own cache) disappears unless
it reached the backing root via `fsync`/`fdatasync` (or the setup checkpoint).
Process kill alone without `clear-cache` would not model power loss; both are
performed for every trial.

## Engines, write APIs, and verification summary

| Scenario | Engine / version | Records | Writes | Acknowledged when | Fresh verification |
|---|---|---:|---|---|---|
| `sqlite_full` | SQLite, `synchronous=FULL` | 16 | row `INSERT`+`commit` | each commit returns | `SELECT` IDs |
| `sqlite_off` | SQLite, `synchronous=OFF` | 16 | row `INSERT`+`commit` | each commit returns | `SELECT` IDs |
| `qdrant` | Qdrant 1.21.0 | 32 | `upsert` 4-D points | HTTP 200, `wait=true` | scroll + vector search |
| `weaviate` | Weaviate 1.40.1 | 200 | batch objects + 8-D vector | HTTP 200 + all `SUCCESS` | GraphQL list + `nearVector` |
| `weaviate_flush` | Weaviate 1.40.1 | 200 | batch + flush env, 10 s delay | same | same |
| `chroma` | Chroma 1.5.9 | 32 | `collection.add` | call returns | `get(ids)` + `query` |
| `lancedb` | LanceDB 0.42.1 | 32 | `table.add` append | call returns | Arrow rows + `search` |
| `sqlite_vec` | sqlite-vec 0.1.9 | 32 | 32 `INSERT`, `commit` | commit returns | `SELECT` + `MATCH k=` |
| `zvec` | zvec 0.9.0 | 32 | `collection.insert` | all statuses `code=0` | `fetch` + vector query |
| `zvec_flush` | zvec 0.9.0 | 32 | `insert` + `collection.flush()` | statuses + flush return | `fetch` + vector query |

`weaviate_flush` sets
`PERSISTENCE_MEMTABLES_FLUSH_DIRTY_AFTER_SECONDS=5` (read by Weaviate 1.40.1's
`parseMemtableConfig`) and waits 10 s after ACK before cutting power, to test
the branch where the object memtable has had time to flush while the HNSW
commit log may not have rotated.

## Claim scoring and aggregation

Each scenario carries a vendor claim quote and URL from
`src/acklost/scenarios.py`. `claim_strength`:

- `control` — SQLite pragma controls (FULL expected durable, OFF expected loss).
- `explicit_power_loss` — Qdrant ("Once a change has been added to the WAL, it
  will not be lost even if a power loss occurs."); zvec ("Durable Storage:
  Write-ahead logging (WAL) guarantees persistence — data is never lost, even
  on process crash or power failure.").
- `explicit_crash` — Weaviate ("Each write operation is immediately persisted
  and also tolerant to application and system crashes. By the time Weaviate has
  responded with a successful status to your ingestion request, an LSM store
  WAL entry will have been created.").
- `persistence` — Chroma ("Chroma durably persists each collection to disk.").
- `commit_storage` — LanceDB ("A table transaction commits its changes
  atomically: readers see the committed table version, not a partially applied
  transaction. ... A committed table version is stored in the table's
  configured storage." from the Guarantees page).
- `descriptive` — sqlite-vec has no separate power-loss promise; durability
  follows SQLite transaction/PRAGMA settings.

Per-trial classification uses this precedence:

1. `harness_error` if setup/mount/ACK/readiness failed before the cut;
2. `recovery_error` if fresh verification or engine open failed;
3. `durable` if `acked == 0` (vacuously) or `present == acked` and
   `query_found == acked`;
4. `total_loss` if `present == 0`;
5. `partial_loss` if `0 < present < acked`;
6. `vector_index_unavailable` if all records are present but the query errored;
7. `vector_index_incomplete` if all present but some are missing from vector
   search.

Summary verdicts:

- All trials durable → `durable`; claim `held` for explicit/persistence/commit
  claims, `observed_durable` for controls/descriptive.
- Any non-durable trial → `not_durable`; claim `broken` for explicit power-loss,
  explicit crash, or persistence claims; `challenged` for `commit_storage`;
  `observed_loss` for controls/descriptive.
- Any harness error in a scenario → verdict `harness_error`, claim
  `inconclusive`; an overall matrix with any harness error never passes.

Success criteria (`evaluate_criteria` in `src/acklost/classification.py`):

1. `sqlite_full`: at least one trial, all durable, zero harness errors.
2. `sqlite_off`: at least one trial, zero durable, at least one non-durable,
   zero harness errors.
3. `weaviate`: at least one trial, at least one non-durable, zero harness errors.
4. `weaviate_flush`: at least one non-durable.
5. At least one non-durable *additional* explicit/persistence claim besides
   Weaviate (currently zvec).
6. Zero harness errors across all scenarios.

The proposal's MVP called for 1,000 cuts for each of Qdrant, Weaviate, Chroma,
LanceDB, and sqlite-vec. That volume was not executed; this snapshot runs 315
trials across 10 scenarios (50/50 SQLite controls, 50 Qdrant, 30 Chroma, 30
LanceDB, 40 sqlite-vec, 20+5 Weaviate, 30+10 zvec). The success/kill criteria
from the proposal (control behaves, Weaviate report reproduces, one more broken
promise confirmed) are satisfied, but sample sizes are proof-of-concept, not
actuarial loss rates.

## LazyFS build and harness patches

`experiments/setup_lazyfs.sh`:

1. Clones `https://github.com/dsrhaslab/lazyfs.git` and checks out commit
   `3edad01aa936b81fed9bd64e47e725fc5ef6c977`.
2. Applies `experiments/lazyfs.patch`:
   - `lfs_rename` accepts `RENAME_NOREPLACE` (`if (flags & ~RENAME_NOREPLACE)
     return -EINVAL`) and calls `renameat2(..., flags)` when flags are present.
     zvec creates index files via `renameat2(..., RENAME_NOREPLACE)` and
     otherwise fails with `Create vector column indexer failed: embedding`.
   - Adds `lfs_fallocate_op` wired to `operations_.fallocate`, returning `0`
     for `mode == 0`/`FALLOC_FL_KEEP_SIZE` and `-EOPNOTSUPP` otherwise (LazyFS
     caches data itself; unsupported hole-punching still fails).
3. Builds `libs/libpcache` and `lazyfs` inside Ubuntu 24.04 Docker, copies
   `lazyfs`, `libpcache.so.0`, and extracts `libfuse3.so.3` into
   `.runtime/tools/lazyfs-bin/`.
4. Compiles `experiments/fallocate_shim.c` to `.runtime/tools/fallocate_shim.so`.

The shim is required because libfuse's `subdir` module on the tested version
rejects `fallocate(FALLOC_FL_KEEP_SIZE)` with `EOPNOTSUPP` even when LazyFS
implements the operation. It is preloaded only for zvec processes and returns
success for `fallocate` mode 0/KEEP_SIZE, `fallocate64`, and
`posix_fallocate`/`posix_fallocate64`. This only affects index-file
preallocation hints; vector/document writes still flow through LazyFS's write
cache and are dropped by `clear-cache` when unsynced.

Two additional harness details:

- **Config path fallback.** LazyFS's `main.cpp` scans arguments manually and
  resets the config path to `config/default.toml` when
  `strcasestr(argv[i+1], "-o")` matches the config path. Because pytest temp
  paths contain `pytest-of-...` (which contains `-o`), `LazyFS` writes the
  config under `/dev/shm/acklost-cfg-<pid>-<hex>/lazyfs.toml` for such paths.
  That config must survive `unmount()` so the power-cut remount works; it is
  removed only by `cleanup_temp_config()` at trial end. A unit test and the
  live test guard this.
- **Process isolation.** Embedded engines and the verifier run as
  `python -m acklost.py_engine write|verify ...` subprocesses. Workers block
  after ACK until killed. Servers run in their own session/process group;
  trial teardown kills the process group and closes logs. Qdrant uses ephemeral
  loopback ports; Weaviate uses loopback port 18080/50051 and fresh data dirs.
  Trials run sequentially (never concurrently), so fixed Weaviate ports do not
  collide. Leftover mounts/processes from failed runs are cleaned in `finally`.

## Why the checks are meaningful

- **Positive and negative controls** (`sqlite_full` 50/50 durable,
  `sqlite_off` 50/50 lost) show the LazyFS cache-clear + remount pipeline
  actually discards un-fsynced writes and preserves fsynced ones.
- **Faults are engine-visible.** Unknown/corrupt recovery states are never
  counted as passes: they become `recovery_error` and are reported separately
  from measured record loss.
- **ID + exact vector search** catches the issue #13563 failure mode where
  objects might be retrievable by ID but absent from the vector index
  (`vector_index_incomplete`/`unavailable`); none occurred in this snapshot.
- **Claims are version-pinned.** Each result points at the exact quote, URL,
  engine binary/package version, kernel, and tool hashes in `trials.json`.
  No upstream issue or PR was filed automatically.

## Limitations

- Simulated power loss only drops LazyFS-cached/unsynced writes; it does not
  model torn sectors, device write-cache reordering, filesystem journal
  replay, or filesystem metadata corruption. LazyFS's other fault commands
  (`torn-op`, crash-before/after) were not used.
- Setup was checkpointed before measured writes; crash safety of initial
  collection/table creation is out of scope.
- Small record counts, one batch per trial, default engine configuration,
  single node, no replication or snapshots, no concurrency, no background
  compaction during the cut (except Weaviate's configured 5 s memtable flush
  in one variant).
- Engines are tested through their public APIs, not by forensic disk
  inspection. For `recovery_error` cases, acked/inaccessible records are
  counted as missing only as "not retrievable through the engine".
- Host kernel, LazyFS version, container binaries, and Python package versions
  are pinned to this snapshot; results may differ elsewhere.
- The proposal's 1,000-cut-per-engine target and upstream reproductions were
  not executed; no maintainer has confirmed these results.
