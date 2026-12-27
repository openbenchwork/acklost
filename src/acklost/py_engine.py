"""Subprocess worker/verifier for embedded engines (Chroma, LanceDB, sqlite-vec, zvec, SQLite).

Protocol:
  python -m acklost.py_engine write <engine> <storage_path> <n>
      prints ``READY``, waits for ``GO\\n`` on stdin, performs writes, prints
      ``ACK <json list of external ids>`` and stays alive until killed.
  python -m acklost.py_engine verify <engine> <storage_path> <ids_json>
      opens the storage as a fresh process, checks by-ID presence and exact
      vector search, prints one JSON object, and exits.
"""

from __future__ import annotations

import json
import sqlite3
import sys
import time
from typing import Any

QUERY_VECTOR = [1.0, 0.0, 0.0, 0.0]


def vec4(index: int) -> list[float]:
    return [1.0, (index + 1) * 0.01, 0.0, 0.0]


def _sqlite_mode(engine: str) -> str:
    return "FULL" if "full" in engine else "OFF"


def _write(engine: str, path: str, n: int) -> None:
    if engine in ("sqlite_full", "sqlite_off"):
        conn = sqlite3.connect(path + "/control.sqlite")
        conn.execute(f"PRAGMA synchronous={_sqlite_mode(engine)}")
        conn.execute("CREATE TABLE IF NOT EXISTS docs (id INTEGER PRIMARY KEY, body TEXT)")
        conn.commit()
        print("READY", flush=True)
        if sys.stdin.readline().strip() != "GO":
            raise SystemExit(3)
        for index in range(n):
            conn.execute(
                "INSERT INTO docs(id, body) VALUES (?, ?)", (index + 1, f"doc-{index}")
            )
            conn.commit()
        print("ACK " + json.dumps([str(i) for i in range(n)]), flush=True)
        while True:
            time.sleep(1)
    if engine == "chroma":
        import chromadb

        client = chromadb.PersistentClient(path=path + "/chroma")
        collection = client.create_collection("docs", embedding_function=None)
        print("READY", flush=True)
        if sys.stdin.readline().strip() != "GO":
            raise SystemExit(3)
        collection.add(
            ids=[str(i) for i in range(n)],
            embeddings=[vec4(i) for i in range(n)],
            metadatas=[{"n": i} for i in range(n)],
        )
        print("ACK " + json.dumps([str(i) for i in range(n)]), flush=True)
        while True:
            time.sleep(1)
    if engine == "lancedb":
        import lancedb

        db = lancedb.connect(path + "/lancedb")
        db.create_table(
            "docs", data=[{"id": -1, "vector": vec4(-1), "text": "baseline"}]
        )
        print("READY", flush=True)
        if sys.stdin.readline().strip() != "GO":
            raise SystemExit(3)
        table = db.open_table("docs")
        table.add(
            [{"id": i, "vector": vec4(i), "text": f"doc-{i}"} for i in range(n)]
        )
        print("ACK " + json.dumps([str(i) for i in range(n)]), flush=True)
        while True:
            time.sleep(1)
    if engine == "sqlite_vec":
        import sqlite_vec

        conn = sqlite3.connect(path + "/vec.sqlite")
        conn.enable_load_extension(True)
        sqlite_vec.load(conn)
        conn.execute(
            "CREATE VIRTUAL TABLE docs USING vec0(id integer primary key, embedding float[4])"
        )
        print("READY", flush=True)
        if sys.stdin.readline().strip() != "GO":
            raise SystemExit(3)
        for index in range(n):
            conn.execute(
                "INSERT INTO docs(id, embedding) VALUES (?, ?)",
                (index + 1, json.dumps(vec4(index))),
            )
        conn.commit()
        print("ACK " + json.dumps([str(i) for i in range(n)]), flush=True)
        while True:
            time.sleep(1)
    if engine in ("zvec", "zvec_flush"):
        import zvec

        schema = zvec.CollectionSchema(
            name="docs",
            fields=[zvec.FieldSchema("n", zvec.DataType.INT64)],
            vectors=[
                zvec.VectorSchema(
                    "embedding",
                    zvec.DataType.VECTOR_FP32,
                    dimension=4,
                    index_param=zvec.HnswIndexParam(metric_type=zvec.MetricType.L2),
                )
            ],
        )
        collection = zvec.create_and_open(path + "/zvec", schema)
        print("READY", flush=True)
        if sys.stdin.readline().strip() != "GO":
            raise SystemExit(3)
        ids = [str(i) for i in range(n)]
        statuses = collection.insert(
            [
                zvec.Doc(id=ids[i], vectors={"embedding": vec4(i)}, fields={"n": i})
                for i in range(n)
            ]
        )
        if not isinstance(statuses, list):
            statuses = [statuses]
        if not all(status.ok() for status in statuses):
            raise RuntimeError(f"zvec insert status failure: {statuses}")
        if engine == "zvec_flush":
            collection.flush()
        print("ACK " + json.dumps(ids), flush=True)
        while True:
            time.sleep(1)
    raise SystemExit(f"unknown embedded engine: {engine}")


def _verify(engine: str, path: str, ids: list[str]) -> dict[str, Any]:
    out: dict[str, Any] = {"present": [], "query": [], "error": None, "error_trace": None}
    try:
        if engine in ("sqlite_full", "sqlite_off"):
            conn = sqlite3.connect(path + "/control.sqlite")
            rows = conn.execute("SELECT id FROM docs ORDER BY id").fetchall()
            out["present"] = [str(int(row[0]) - 1) for row in rows]
            conn.close()
        elif engine == "chroma":
            import chromadb

            client = chromadb.PersistentClient(path=path + "/chroma")
            collection = client.get_collection("docs")
            out["present"] = list(collection.get(ids=ids)["ids"])
            result = collection.query(
                query_embeddings=[QUERY_VECTOR], n_results=len(ids) + 1
            )
            out["query"] = list(result["ids"][0])
        elif engine == "lancedb":
            import lancedb

            db = lancedb.connect(path + "/lancedb")
            table = db.open_table("docs")
            rows = table.to_arrow().to_pylist()
            out["present"] = [str(row["id"]) for row in rows if int(row["id"]) >= 0]
            hits = table.search(QUERY_VECTOR).limit(len(ids) + 5).to_list()
            out["query"] = [str(hit["id"]) for hit in hits if int(hit["id"]) >= 0]
        elif engine == "sqlite_vec":
            import sqlite_vec

            conn = sqlite3.connect(path + "/vec.sqlite")
            conn.enable_load_extension(True)
            sqlite_vec.load(conn)
            rows = conn.execute("SELECT id FROM docs ORDER BY id").fetchall()
            out["present"] = [str(int(row[0]) - 1) for row in rows]
            if rows:
                hits = conn.execute(
                    "SELECT id FROM docs WHERE embedding MATCH ? AND k = ?",
                    (json.dumps(QUERY_VECTOR), len(rows) + 1),
                ).fetchall()
                out["query"] = [str(int(row[0]) - 1) for row in hits]
            conn.close()
        elif engine in ("zvec", "zvec_flush"):
            import zvec

            collection = zvec.open(path + "/zvec")
            fetched = collection.fetch(ids, include_vector=True)
            out["present"] = [item for item in ids if item in fetched]
            query = zvec.VectorQuery("embedding", vector=QUERY_VECTOR)
            docs = collection.query(query, topk=len(ids) + 5)
            out["query"] = [doc.id for doc in docs]
            collection.close()
        else:
            out["error"] = f"unknown embedded engine: {engine}"
    except Exception as exc:
        import traceback

        out["error"] = f"{type(exc).__name__}: {exc}"
        out["error_trace"] = traceback.format_exc()[-2000:]
    return out


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) == 4 and args[0] == "write":
        _write(args[1], args[2], int(args[3]))
        return 0
    if len(args) == 4 and args[0] == "verify":
        result = _verify(args[1], args[2], json.loads(args[3]))
        print(json.dumps(result), flush=True)
        return 0
    print("usage: python -m acklost.py_engine write|verify <engine> <path> <n|ids_json>", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
