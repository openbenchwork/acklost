# Acklost power-loss durability matrix

Generated: 2026-12-27T07:47:42.419670+00:00  
Pinned versions: {"chromadb": "1.5.9", "lancedb": "0.42.1", "lazyfs_commit": "3edad01aa936b81fed9bd64e47e725fc5ef6c977", "qdrant": "1.21.0", "sqlite-vec": "0.1.9", "weaviate": "1.40.1", "zvec": "0.9.0"}  
Python packages: {"chromadb": "1.5.9", "lancedb": "0.42.1", "pytest": "9.2.0", "ruff": "0.17.8", "sqlite-vec": "0.1.9", "zvec": "0.9.0"}  
Kernel/platform: 7.0.0-48-generic / Linux-7.0.0-48-generic-x86_64-with-glibc2.43

## Success criteria

| Criterion | Result |
|---|---|
| SQLite control synchronous=FULL survives power cut | True |
| SQLite control synchronous=OFF loses acknowledged commits | True |
| Weaviate #13563 acknowledged loss reproduced | True |
| Weaviate flush/wait variant non-durable | True |
| Additional broken claims beyond Weaviate | zvec |
| Harness errors | 0 |
| Total power-cut trials | 315 |
| Overall success | **True** |

## Scenario results

| Scenario | Trials | Durable | Non-durable | Harness errors | Durability rate | Acked | Present | Missing | Claim strength | Claim status | Classifications |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---|---|---|
| chroma | 30 | 30 | 0 | 0 | 100.00% | 960 | 960 | 0 | persistence | held | {"durable": 30} |
| lancedb | 30 | 0 | 30 | 0 | 0.00% | 960 | 0 | 960 | commit_storage | challenged | {"recovery_error": 30} |
| qdrant | 50 | 50 | 0 | 0 | 100.00% | 1600 | 1600 | 0 | explicit_power_loss | held | {"durable": 50} |
| sqlite_full | 50 | 50 | 0 | 0 | 100.00% | 800 | 800 | 0 | control | observed_durable | {"durable": 50} |
| sqlite_off | 50 | 0 | 50 | 0 | 0.00% | 800 | 0 | 800 | control | observed_loss | {"total_loss": 50} |
| sqlite_vec | 40 | 40 | 0 | 0 | 100.00% | 1280 | 1280 | 0 | descriptive | observed_durable | {"durable": 40} |
| weaviate | 20 | 0 | 20 | 0 | 0.00% | 4000 | 0 | 4000 | explicit_crash | broken | {"total_loss": 20} |
| weaviate_flush | 5 | 0 | 5 | 0 | 0.00% | 1000 | 0 | 1000 | explicit_crash | broken | {"total_loss": 5} |
| zvec | 30 | 0 | 30 | 0 | 0.00% | 960 | 0 | 960 | explicit_power_loss | broken | {"recovery_error": 30} |
| zvec_flush | 10 | 0 | 10 | 0 | 0.00% | 320 | 0 | 320 | explicit_power_loss | broken | {"recovery_error": 10} |

## Representative non-durable trials

| Scenario | Trial | Classification | Acked | Present | Query found | Error / excerpt |
|---|---:|---|---:|---:|---:|---|
| sqlite_off | 0 | total_loss | 16 | 0 | 0 |  |
| sqlite_off | 1 | total_loss | 16 | 0 | 0 |  |
| weaviate | 0 | total_loss | 200 | 0 | 0 | [{"locations": [{"column": 9, "line": 1}], "message": "explorer: get class: concurrentTargetVectorSearch: explorer: get class: vector search: tried to browse non-existing index for Docs", "path": ["Get", "Docs"]}] |
| weaviate | 1 | total_loss | 200 | 0 | 0 | [{"locations": [{"column": 9, "line": 1}], "message": "explorer: get class: concurrentTargetVectorSearch: explorer: get class: vector search: tried to browse non-existing index for Docs", "path": ["Get", "Docs"]}] |
| weaviate_flush | 0 | total_loss | 200 | 0 | 0 | [{"locations": [{"column": 9, "line": 1}], "message": "explorer: get class: concurrentTargetVectorSearch: explorer: get class: vector search: tried to browse non-existing index for Docs", "path": ["Get", "Docs"]}] |
| weaviate_flush | 1 | total_loss | 200 | 0 | 0 | [{"locations": [{"column": 9, "line": 1}], "message": "explorer: get class: concurrentTargetVectorSearch: explorer: get class: vector search: tried to browse non-existing index for Docs", "path": ["Get", "Docs"]}] |
| lancedb | 0 | recovery_error | 32 | 0 | 0 | RuntimeError: lance error: Encountered corrupt file home/moy/workspaces/projects/acklost/.runtime/trials/lancedb_0000_1798357568478_25dc3b/mnt/store/lancedb/docs.lance/_versions/18446744073709551613.manifest: Invalid format: manifest is only 0 bytes (minimum 1 |
| lancedb | 1 | recovery_error | 32 | 0 | 0 | RuntimeError: lance error: Encountered corrupt file home/moy/workspaces/projects/acklost/.runtime/trials/lancedb_0001_1798357569763_7ddd35/mnt/store/lancedb/docs.lance/_versions/18446744073709551613.manifest: Invalid format: manifest is only 0 bytes (minimum 1 |
| zvec | 0 | recovery_error | 32 | 0 | 0 | RuntimeError: Failed to prepare WAL file for reading: path[/home/moy/workspaces/projects/acklost/.runtime/trials/zvec_0000_1798357619305_8e5152/mnt/store/zvec/0/0.wal], segment[0], ret[-1] |
| zvec | 1 | recovery_error | 32 | 0 | 0 | RuntimeError: Failed to prepare WAL file for reading: path[/home/moy/workspaces/projects/acklost/.runtime/trials/zvec_0001_1798357619738_753cd8/mnt/store/zvec/0/0.wal], segment[0], ret[-1] |
| zvec_flush | 0 | recovery_error | 32 | 0 | 0 | verify process exited rc=-11 (signal SIGSEGV) |
| zvec_flush | 1 | recovery_error | 32 | 0 | 0 | verify process exited rc=-11 (signal SIGSEGV) |

## Claim references

| Scenario | Claim strength | Source | Claim |
|---|---|---|---|
| chroma | persistence | https://docs.trychroma.com/guides/performance/single-node | Chroma durably persists each collection to disk. |
| lancedb | commit_storage | https://docs.lancedb.com/enterprise/v1-14-0/basics/guarantees | A table transaction commits its changes atomically: readers see the committed table version, not a partially applied transaction. ... A committed table version is stored in the table's configured storage. |
| qdrant | explicit_power_loss | https://qdrant.tech/documentation/manage-data/storage/ | Once a change has been added to the WAL, it will not be lost even if a power loss occurs. |
| sqlite_full | control | https://www.sqlite.org/pragma.html#pragma_synchronous | When synchronous is FULL (2), the SQLite database engine will use the xSync method of the VFS to ensure that all content is safely written to the disk surface prior to continuing. |
| sqlite_off | control | https://www.sqlite.org/pragma.html#pragma_synchronous | When synchronous is FULL (2), the SQLite database engine will use the xSync method of the VFS to ensure that all content is safely written to the disk surface prior to continuing. |
| sqlite_vec | descriptive | https://github.com/asg017/sqlite-vec | sqlite-vec is a SQLite virtual table extension; durability follows SQLite transaction and PRAGMA settings. No separate power-loss guarantee was found. |
| weaviate | explicit_crash | https://docs.weaviate.io/weaviate/concepts/storage | Each write operation is immediately persisted and also tolerant to application and system crashes. By the time Weaviate has responded with a successful status to your ingestion request, an LSM store WAL entry will have been created. |
| weaviate_flush | explicit_crash | https://docs.weaviate.io/weaviate/concepts/storage | Each write operation is immediately persisted and also tolerant to application and system crashes. By the time Weaviate has responded with a successful status to your ingestion request, an LSM store WAL entry will have been created. |
| zvec | explicit_power_loss | https://zvec.org/en/docs/db/ | Durable Storage: Write-ahead logging (WAL) guarantees persistence — data is never lost, even on process crash or power failure. |
| zvec_flush | explicit_power_loss | https://zvec.org/en/docs/db/ | Durable Storage: Write-ahead logging (WAL) guarantees persistence — data is never lost, even on process crash or power failure. |
