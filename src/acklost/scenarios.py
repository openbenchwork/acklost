"""Scenario definitions, vendor durability claims, and pinned tool versions."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

PINNED_VERSIONS = {
    "lazyfs_commit": "3edad01aa936b81fed9bd64e47e725fc5ef6c977",
    "qdrant": "1.21.0",
    "weaviate": "1.40.1",
    "chromadb": "1.5.9",
    "lancedb": "0.42.1",
    "sqlite-vec": "0.1.9",
    "zvec": "0.9.0",
}


@dataclass(frozen=True)
class Claim:
    strength: str  # control | explicit_power_loss | explicit_crash | persistence | commit_storage | descriptive
    quote: str
    url: str
    note: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "strength": self.strength,
            "quote": self.quote,
            "url": self.url,
            "note": self.note,
        }


@dataclass(frozen=True)
class Scenario:
    name: str
    engine: str
    kind: str  # control | vector_store
    title: str
    claim: Claim
    description: str
    records: int = 16
    delay_s: float = 0.0
    extra_env: tuple[tuple[str, str], ...] = ()
    report_trials: int = 10
    expected: str = "descriptive"  # durable | loss | descriptive
    issue: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "engine": self.engine,
            "kind": self.kind,
            "title": self.title,
            "description": self.description,
            "records": self.records,
            "delay_s": self.delay_s,
            "extra_env": dict(self.extra_env),
            "report_trials": self.report_trials,
            "expected": self.expected,
            "issue": self.issue,
            "claim": self.claim.to_dict(),
        }


SQLITE_CLAIM = Claim(
    "control",
    "When synchronous is FULL (2), the SQLite database engine will use the xSync method of the "
    "VFS to ensure that all content is safely written to the disk surface prior to continuing.",
    "https://www.sqlite.org/pragma.html#pragma_synchronous",
    "SYNC ON is expected to survive; SYNC OFF is the negative control expected to lose acknowledged commits.",
)

QDRANT_CLAIM = Claim(
    "explicit_power_loss",
    "Once a change has been added to the WAL, it will not be lost even if a power loss occurs.",
    "https://qdrant.tech/documentation/manage-data/storage/",
)

WEAVIATE_CLAIM = Claim(
    "explicit_crash",
    "Each write operation is immediately persisted and also tolerant to application and system crashes. "
    "By the time Weaviate has responded with a successful status to your ingestion request, an LSM store "
    "WAL entry will have been created.",
    "https://docs.weaviate.io/weaviate/concepts/storage",
    "Issue #13563 reports that the LSM WAL is only written (not fsynced) before acknowledgement and the HNSW "
    "commit log is not fsynced until rotation.",
)

CHROMA_CLAIM = Claim(
    "persistence",
    "Chroma durably persists each collection to disk.",
    "https://docs.trychroma.com/guides/performance/single-node",
)

LANCEDB_CLAIM = Claim(
    "commit_storage",
    "A table transaction commits its changes atomically: readers see the committed table version, not a "
    "partially applied transaction. ... A committed table version is stored in the table's configured storage.",
    "https://docs.lancedb.com/enterprise/v1-14-0/basics/guarantees",
    "No explicit power-loss fsync guarantee; local filesystem storage is covered by the committed-version statement.",
)

SQLITE_VEC_CLAIM = Claim(
    "descriptive",
    "sqlite-vec is a SQLite virtual table extension; durability follows SQLite transaction and PRAGMA settings. "
    "No separate power-loss guarantee was found.",
    "https://github.com/asg017/sqlite-vec",
    "Default Python sqlite3 connection uses synchronous=FULL (2) and rollback journal mode.",
)

ZVEC_CLAIM = Claim(
    "explicit_power_loss",
    "Durable Storage: Write-ahead logging (WAL) guarantees persistence — data is never lost, even on process "
    "crash or power failure.",
    "https://zvec.org/en/docs/db/",
    "Issue #789 reports acknowledged data loss and manifest/orphan recovery corruption on power loss.",
)

SCENARIOS: tuple[Scenario, ...] = (
    Scenario(
        name="sqlite_full",
        engine="sqlite_full",
        kind="control",
        title="SQLite control — synchronous=FULL",
        claim=SQLITE_CLAIM,
        description="Insert 16 rows with per-row commits and PRAGMA synchronous=FULL on the LazyFS mount.",
        records=16,
        report_trials=50,
        expected="durable",
    ),
    Scenario(
        name="sqlite_off",
        engine="sqlite_off",
        kind="control",
        title="SQLite negative control — synchronous=OFF",
        claim=SQLITE_CLAIM,
        description="Insert 16 rows with per-row commits and PRAGMA synchronous=OFF on the LazyFS mount.",
        records=16,
        report_trials=50,
        expected="loss",
    ),
    Scenario(
        name="qdrant",
        engine="qdrant",
        kind="vector_store",
        title="Qdrant 1.21.0 — default collection, upsert wait=true",
        claim=QDRANT_CLAIM,
        description="Create a 4-D collection, checkpoint setup, upsert 32 points with wait=true, cut power.",
        records=32,
        report_trials=50,
        expected="durable",
    ),
    Scenario(
        name="weaviate",
        engine="weaviate",
        kind="vector_store",
        title="Weaviate 1.40.1 — 200-object batch, immediate power cut",
        claim=WEAVIATE_CLAIM,
        description="Create class Docs (vectorizer none), checkpoint, import 200 objects in one batch, cut immediately.",
        records=200,
        report_trials=20,
        expected="loss",
        issue="https://github.com/weaviate/weaviate/issues/13563",
    ),
    Scenario(
        name="weaviate_flush",
        engine="weaviate",
        kind="vector_store",
        title="Weaviate 1.40.1 — memtable flush (5 s) then power cut after 10 s",
        claim=WEAVIATE_CLAIM,
        description="Same 200-object batch with PERSISTENCE_MEMTABLES_FLUSH_DIRTY_AFTER_SECONDS=5 and a 10 s wait "
        "before cutting power, to test the object-store-flushed / HNSW-log-lost branch from issue #13563.",
        records=200,
        delay_s=10.0,
        extra_env=(("PERSISTENCE_MEMTABLES_FLUSH_DIRTY_AFTER_SECONDS", "5"),),
        report_trials=5,
        expected="loss",
        issue="https://github.com/weaviate/weaviate/issues/13563",
    ),
    Scenario(
        name="chroma",
        engine="chroma",
        kind="vector_store",
        title="Chroma 1.5.9 — PersistentClient, 32 records",
        claim=CHROMA_CLAIM,
        description="PersistentClient collection with explicit embeddings; add 32 records, cut power immediately.",
        records=32,
        report_trials=30,
        expected="durable",
    ),
    Scenario(
        name="lancedb",
        engine="lancedb",
        kind="vector_store",
        title="LanceDB 0.42.1 — committed append, 32 records",
        claim=LANCEDB_CLAIM,
        description="Create table with baseline row, checkpoint, append 32 rows, cut power immediately.",
        records=32,
        report_trials=30,
        expected="descriptive",
    ),
    Scenario(
        name="sqlite_vec",
        engine="sqlite_vec",
        kind="vector_store",
        title="sqlite-vec 0.1.9 — vec0 table, default SQLite synchronous",
        claim=SQLITE_VEC_CLAIM,
        description="Create vec0 virtual table with 4-D embeddings, insert 32 rows and commit, cut power immediately.",
        records=32,
        report_trials=40,
        expected="descriptive",
    ),
    Scenario(
        name="zvec",
        engine="zvec",
        kind="vector_store",
        title="zvec 0.9.0 — insert without explicit flush, 32 docs",
        claim=ZVEC_CLAIM,
        description="Create collection and insert 32 docs (status code 0 each), cut power immediately.",
        records=32,
        report_trials=30,
        expected="loss",
        issue="https://github.com/alibaba/zvec/issues/789",
    ),
    Scenario(
        name="zvec_flush",
        engine="zvec_flush",
        kind="vector_store",
        title="zvec 0.9.0 — explicit collection.flush() then power cut",
        claim=ZVEC_CLAIM,
        description="Create collection, insert 32 docs, call collection.flush() before acknowledgement, cut power.",
        records=32,
        report_trials=10,
        expected="loss",
        issue="https://github.com/alibaba/zvec/issues/789",
    ),
)

SCENARIOS_BY_NAME: dict[str, Scenario] = {scenario.name: scenario for scenario in SCENARIOS}


def scenario_manifest() -> list[dict[str, Any]]:
    return [scenario.to_dict() for scenario in SCENARIOS]
