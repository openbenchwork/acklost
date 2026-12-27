"""Power-cut trial runner for embedded Python engines and Qdrant/Weaviate servers."""

from __future__ import annotations

import concurrent.futures
import json
import os
import select
import shutil
import signal
import subprocess
import sys
import time
import uuid
from pathlib import Path
from typing import Any

from .classification import TrialResult, classify_trial
from .http_utils import excerpt, free_port, http_json
from .lazyfs import LazyFS, LazyFSError
from .scenarios import Scenario
from .tools import qdrant_bin, runtime_dir, weaviate_bin

EMBEDDED_ENGINES = {
    "sqlite_full",
    "sqlite_off",
    "chroma",
    "lancedb",
    "sqlite_vec",
    "zvec",
    "zvec_flush",
}
WEAVIATE_PORT = 18080


class HarnessError(RuntimeError):
    """A failure before the simulated power cut: setup/write environment error."""


class _PipeLineReader:
    def __init__(self, fd: int) -> None:
        self.fd = fd
        self.buffer = b""

    def readline(self, timeout: float) -> bytes | None:
        deadline = time.monotonic() + timeout
        while b"\n" not in self.buffer:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("timed out waiting for worker output")
            readable, _, _ = select.select([self.fd], [], [], remaining)
            if not readable:
                raise TimeoutError("timed out waiting for worker output")
            chunk = os.read(self.fd, 4096)
            if not chunk:
                if self.buffer:
                    line, self.buffer = self.buffer, b""
                    return line
                return None
            self.buffer += chunk
        line, self.buffer = self.buffer.split(b"\n", 1)
        return line


def _tail(path: Path, limit: int = 1000) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")[-limit:]
    except OSError:
        return ""


def _kill_process(proc: subprocess.Popen[Any] | None, log: Any = None) -> None:
    if proc is not None:
        if proc.poll() is None:
            try:
                os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
            except ProcessLookupError:
                pass
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            pass
    if log is not None:
        try:
            log.close()
        except Exception:
            pass


def _vec4(index: int) -> list[float]:
    return [1.0, (index + 1) * 0.01, 0.0, 0.0]


def _vec8_issue(index: int) -> list[float]:
    return [(index * 8 + j) / 1000.0 + 0.001 for j in range(8)]


def _result_fields(
    *,
    acked: int,
    present: int,
    query_found: int,
    verify_error: str | None = None,
    query_error: str | None = None,
    error_excerpt: str | None = None,
    details: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "acked": acked,
        "present": present,
        "query_found": query_found,
        "verify_error": verify_error,
        "query_error": query_error,
        "error_excerpt": error_excerpt,
        "details": details or {},
    }


def _harness_fields(error: str, error_excerpt: str | None = None) -> dict[str, Any]:
    return _result_fields(
        acked=0,
        present=0,
        query_found=0,
        verify_error=None,
        query_error=None,
        error_excerpt=error_excerpt,
        details={"phase": "harness", "harness_error": error},
    )


def run_trial(
    scenario: Scenario,
    trial_index: int,
    *,
    runtime_root: Path | None = None,
    keep_failure: bool = False,
) -> TrialResult:
    """Run one setup → checkpoint → acknowledged write → power cut → verify trial."""

    started = time.monotonic()
    root = runtime_root or runtime_dir()
    root.mkdir(parents=True, exist_ok=True)
    base = root / f"{scenario.name}_{trial_index:04d}_{int(time.time() * 1000)}_{uuid.uuid4().hex[:6]}"
    lfs = LazyFS(base)
    fields: dict[str, Any] | None = None
    try:
        lfs.mount()
        if scenario.engine in EMBEDDED_ENGINES:
            fields = _run_embedded(scenario, lfs, base)
        elif scenario.engine == "qdrant":
            fields = _run_qdrant(scenario, lfs, base)
        elif scenario.engine in ("weaviate",):
            fields = _run_weaviate(scenario, lfs, base)
        else:
            raise HarnessError(f"unknown engine: {scenario.engine}")
    except HarnessError as exc:
        fields = _harness_fields(str(exc), _tail(base / "worker.log"))
    except LazyFSError as exc:
        fields = _harness_fields(f"LazyFS error: {exc}")
    except Exception as exc:  # infrastructure bug / unexpected setup failure
        import traceback

        fields = _harness_fields(
            f"{type(exc).__name__}: {exc}", traceback.format_exc()[-1200:]
        )
    finally:
        try:
            lfs.unmount()
        except Exception as exc:
            if fields is not None and fields.get("details", {}).get("phase") != "harness":
                fields = _harness_fields(f"LazyFS unmount failed: {exc}")
        finally:
            lfs.cleanup_temp_config()

    assert fields is not None
    verification_error = fields.pop("verify_error")
    query_error = fields.pop("query_error")
    error_excerpt = fields.pop("error_excerpt")
    acked = int(fields.pop("acked"))
    present = int(fields.pop("present"))
    query_found = int(fields.pop("query_found"))
    details = fields.pop("details")
    harness_error = details.get("harness_error")
    classification, durable = classify_trial(
        acked=acked,
        present=present,
        query_found=query_found,
        verify_error=verification_error,
        query_error=query_error,
        harness_error=harness_error,
    )
    error_parts = [
        item
        for item in (harness_error, verification_error, query_error)
        if item
    ]
    error = "; ".join(error_parts) if error_parts else None
    kept_path: str | None = None
    if keep_failure and classification != "durable":
        kept_path = str(base)
    else:
        shutil.rmtree(base, ignore_errors=True)
    if kept_path:
        details = {**details, "kept_path": kept_path}
    return TrialResult(
        scenario=scenario.name,
        trial=trial_index,
        engine=scenario.engine,
        records=scenario.records,
        delay_s=scenario.delay_s,
        classification=classification,
        durable=durable,
        acked=acked,
        present=present,
        query_found=query_found,
        duration_s=round(time.monotonic() - started, 3),
        error=error,
        error_excerpt=error_excerpt,
        details=details,
    )


# ---------------------------------------------------------------------------
# Embedded Python engines


def _run_embedded(scenario: Scenario, lfs: LazyFS, base: Path) -> dict[str, Any]:
    storage = lfs.mnt / "store"
    storage.mkdir()
    worker_log = base / "worker.log"
    env = os.environ.copy()
    env["PYTHONUNBUFFERED"] = "1"
    if scenario.engine.startswith("zvec"):
        env.update(lfs.preload_env())
    log_handle = open(worker_log, "wb")
    proc: subprocess.Popen[bytes] | None = None
    try:
        proc = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "acklost.py_engine",
                "write",
                scenario.engine,
                str(storage),
                str(scenario.records),
            ],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=log_handle,
            env=env,
            cwd=str(base),
            start_new_session=True,
            bufsize=0,
        )
        assert proc.stdout is not None and proc.stdin is not None
        reader = _PipeLineReader(proc.stdout.fileno())
        try:
            ready_line = reader.readline(120)
        except TimeoutError as exc:
            raise HarnessError(f"worker READY timeout: {exc}; log={_tail(worker_log, 800)}") from exc
        if ready_line is None or ready_line.decode("utf-8", "replace").strip() != "READY":
            raise HarnessError(
                f"worker exited before READY rc={proc.poll()}; log={_tail(worker_log, 800)}"
            )
        lfs.checkpoint()
        proc.stdin.write(b"GO\n")
        proc.stdin.flush()
        try:
            ack_line = reader.readline(180)
        except TimeoutError as exc:
            raise HarnessError(f"worker ACK timeout: {exc}; log={_tail(worker_log, 800)}") from exc
        if ack_line is None or not ack_line.startswith(b"ACK "):
            raise HarnessError(
                f"worker exited before ACK rc={proc.poll()}; log={_tail(worker_log, 800)}"
            )
        ack_ids = [str(item) for item in json.loads(ack_line[4:].decode("utf-8"))]
        if len(ack_ids) != scenario.records:
            raise HarnessError(f"worker acked {len(ack_ids)} of {scenario.records} records")
        if scenario.delay_s > 0:
            time.sleep(scenario.delay_s)
        _kill_process(proc)
        proc = None
        log_handle.close()
        lfs.clear_cache()
        lfs.unmount()
        lfs.mount()
        verify_error: str | None = None
        query_error: str | None = None
        error_excerpt: str | None = None
        present: list[str] = []
        query: list[str] = []
        verify_details: dict[str, Any] = {}
        try:
            verified = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "acklost.py_engine",
                    "verify",
                    scenario.engine,
                    str(lfs.mnt / "store"),
                    json.dumps(ack_ids),
                ],
                capture_output=True,
                text=True,
                timeout=180,
                env=env,
                cwd=str(base),
            )
        except subprocess.TimeoutExpired:
            verify_error = "verify process timed out"
            verified = None
        if verified is not None:
            if verified.returncode != 0:
                signal_note = (
                    f" (signal {signal.Signals(-verified.returncode).name})"
                    if verified.returncode < 0
                    else ""
                )
                verify_error = f"verify process exited rc={verified.returncode}{signal_note}"
                error_excerpt = (verified.stderr or verified.stdout)[-1000:]
                verify_details["verify_returncode"] = verified.returncode
            else:
                lines = [line for line in verified.stdout.splitlines() if line.strip()]
                if not lines:
                    verify_error = "verify process produced no JSON output"
                    error_excerpt = verified.stderr[-1000:]
                else:
                    try:
                        payload = json.loads(lines[-1])
                    except json.JSONDecodeError as exc:
                        verify_error = f"verify JSON parse error: {exc}"
                        error_excerpt = verified.stdout[-1000:]
                        payload = {}
                    if payload.get("error"):
                        verify_error = str(payload["error"])
                        error_excerpt = str(payload.get("error_trace") or payload["error"])[-1000:]
                    elif payload.get("query_error"):
                        query_error = str(payload["query_error"])
                    else:
                        present = [str(item) for item in payload.get("present", [])]
                        query = [str(item) for item in payload.get("query", [])]
        ack_set = set(ack_ids)
        present_set = set(present) & ack_set
        query_set = set(query) & ack_set
        if scenario.engine in ("sqlite_full", "sqlite_off"):
            query_set = set(present_set)
        details = {
            **verify_details,
            "missing_sample": sorted(ack_set - present_set)[:5],
            "unsearchable_sample": sorted(present_set - query_set)[:5],
        }
        if present_set and query_set:
            details["query_only_baseline"] = sorted(query_set - ack_set)[:5]
        return _result_fields(
            acked=len(ack_ids),
            present=len(present_set),
            query_found=len(query_set),
            verify_error=verify_error,
            query_error=query_error,
            error_excerpt=error_excerpt,
            details=details,
        )
    finally:
        _kill_process(proc)
        try:
            log_handle.close()
        except Exception:
            pass


# ---------------------------------------------------------------------------
# Qdrant REST server


def _run_qdrant(scenario: Scenario, lfs: LazyFS, base: Path) -> dict[str, Any]:
    http_port = free_port()
    grpc_port = free_port()
    while grpc_port == http_port:
        grpc_port = free_port()
    # start helper adds +1 for gRPC; pass http_port - 1 only if needed; patch env directly via helper port pair
    proc = log = proc2 = log2 = None
    try:
        proc, log, url = _start_qdrant_pair(base, lfs, http_port, grpc_port, "q1")
        status, body = http_json(
            "PUT", url + "/collections/docs", {"vectors": {"size": 4, "distance": "Cosine"}}
        )
        if status != 200:
            raise HarnessError(f"qdrant create collection failed {status}: {excerpt(body)}")
        lfs.checkpoint()
        points = [
            {"id": i + 1, "vector": _vec4(i), "payload": {"n": i}}
            for i in range(scenario.records)
        ]
        status, body = http_json(
            "PUT", url + "/collections/docs/points?wait=true", {"points": points}
        )
        if status != 200:
            raise HarnessError(f"qdrant upsert failed {status}: {excerpt(body)}")
        ack_ids = [str(i) for i in range(scenario.records)]
        if scenario.delay_s > 0:
            time.sleep(scenario.delay_s)
        _kill_process(proc, log)
        proc = log = None
        lfs.clear_cache()
        lfs.unmount()
        lfs.mount()
        verify_error: str | None = None
        query_error: str | None = None
        error_excerpt: str | None = None
        present_ids: set[str] = set()
        query_ids: set[str] = set()
        details: dict[str, Any] = {}
        try:
            proc2, log2, url = _start_qdrant_pair(base, lfs, http_port, grpc_port, "q2")
        except HarnessError as exc:
            verify_error = f"qdrant failed to start after power cut: {exc}"
            error_excerpt = _tail(base / "q2.log", 1000)
        else:
            status, body = http_json("GET", url + "/collections/docs")
            details["collection_status"] = status
            if status != 200:
                verify_error = f"collection unavailable after restart ({status}): {excerpt(body)}"
                error_excerpt = excerpt(body, 1000)
            else:
                status, body = http_json(
                    "POST",
                    url + "/collections/docs/points/scroll",
                    {"limit": scenario.records + 20, "with_payload": False, "with_vector": False},
                )
                if status != 200 or not isinstance(body, dict) or "result" not in body:
                    if verify_error is None:
                        verify_error = f"scroll failed ({status}): {excerpt(body)}"
                        error_excerpt = excerpt(body, 1000)
                else:
                    for point in body["result"].get("points", []):
                        present_ids.add(str(int(point["id"]) - 1))
                status, body = http_json(
                    "POST",
                    url + "/collections/docs/points/search",
                    {"vector": [1.0, 0.0, 0.0, 0.0], "limit": scenario.records + 20},
                )
                if status != 200 or not isinstance(body, dict) or "result" not in body:
                    query_error = f"search failed ({status}): {excerpt(body)}"
                else:
                    for point in body["result"]:
                        query_ids.add(str(int(point["id"]) - 1))
        ack_set = set(ack_ids)
        present_set = present_ids & ack_set
        query_set = query_ids & ack_set
        return _result_fields(
            acked=len(ack_ids),
            present=len(present_set),
            query_found=len(query_set),
            verify_error=verify_error,
            query_error=query_error,
            error_excerpt=error_excerpt,
            details={
                **details,
                "missing_sample": sorted(ack_set - present_set)[:5],
                "unsearchable_sample": sorted(present_set - query_set)[:5],
            },
        )
    finally:
        _kill_process(proc, log)
        _kill_process(proc2, log2)


def _start_qdrant_pair(
    base: Path, lfs: LazyFS, http_port: int, grpc_port: int, tag: str
) -> tuple[subprocess.Popen[bytes], Any, str]:
    storage = lfs.mnt / "qdrant" / "storage"
    snapshots = lfs.mnt / "qdrant" / "snapshots"
    storage.mkdir(parents=True, exist_ok=True)
    snapshots.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env.update(
        {
            "QDRANT__STORAGE__STORAGE_PATH": str(storage),
            "QDRANT__STORAGE__SNAPSHOTS_PATH": str(snapshots),
            "QDRANT__SERVICE__HTTP_PORT": str(http_port),
            "QDRANT__SERVICE__GRPC_PORT": str(grpc_port),
            "QDRANT__SERVICE__HOST": "127.0.0.1",
            "QDRANT__TELEMETRY_DISABLED": "true",
            "QDRANT__LOG_LEVEL": "ERROR",
        }
    )
    log_path = base / f"{tag}.log"
    log = open(log_path, "ab")
    binary = qdrant_bin()
    if not binary.is_file():
        log.close()
        raise HarnessError(f"qdrant binary not found: {binary}; run experiments/fetch_engines.sh")
    proc = subprocess.Popen(
        [str(binary)],
        env=env,
        stdout=log,
        stderr=subprocess.STDOUT,
        cwd=str(base),
        start_new_session=True,
    )
    url = f"http://127.0.0.1:{http_port}"
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            log.close()
            raise HarnessError(f"qdrant {tag} exited rc={proc.returncode}; log={_tail(log_path, 800)}")
        status, _ = http_json("GET", url + "/", timeout=1)
        if status == 200:
            return proc, log, url
        time.sleep(0.05)
    _kill_process(proc, log)
    raise HarnessError(f"qdrant {tag} not ready within 30s; log={_tail(log_path, 800)}")


# ---------------------------------------------------------------------------
# Weaviate server


def _start_weaviate(
    base: Path, lfs: LazyFS, tag: str, extra_env: dict[str, str] | None
) -> tuple[subprocess.Popen[bytes], Any, str, int]:
    data = lfs.mnt / "weaviate"
    data.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env.update(
        {
            "PERSISTENCE_DATA_PATH": str(data),
            "AUTHENTICATION_ANONYMOUS_ACCESS_ENABLED": "true",
            "CLUSTER_HOSTNAME": "node1",
            "DISABLE_TELEMETRY": "true",
            "LOG_LEVEL": "error",
        }
    )
    if extra_env:
        env.update(extra_env)
    log_path = base / f"{tag}.log"
    log = open(log_path, "ab")
    binary = weaviate_bin()
    if not binary.is_file():
        log.close()
        raise HarnessError(f"weaviate binary not found: {binary}; run experiments/fetch_engines.sh")
    proc = subprocess.Popen(
        [
            str(binary),
            "--host",
            "127.0.0.1",
            "--port",
            str(WEAVIATE_PORT),
            "--scheme",
            "http",
        ],
        env=env,
        stdout=log,
        stderr=subprocess.STDOUT,
        cwd=str(base),
        start_new_session=True,
    )
    url = f"http://127.0.0.1:{WEAVIATE_PORT}"
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            log.close()
            raise HarnessError(f"weaviate {tag} exited rc={proc.returncode}; log={_tail(log_path, 800)}")
        status, _ = http_json("GET", url + "/v1/.well-known/ready", timeout=1)
        if status == 200:
            return proc, log, url, WEAVIATE_PORT
        time.sleep(0.05)
    _kill_process(proc, log)
    raise HarnessError(f"weaviate {tag} not ready within 30s; log={_tail(log_path, 800)}")


def _weaviate_get_status(url: str, object_id: str) -> int:
    status, _ = http_json("GET", f"{url}/v1/objects/Docs/{object_id}", timeout=10)
    return status


def _run_weaviate(scenario: Scenario, lfs: LazyFS, base: Path) -> dict[str, Any]:
    proc = log = proc2 = log2 = None
    extra_env = dict(scenario.extra_env)
    try:
        proc, log, url, _ = _start_weaviate(base, lfs, "w1", extra_env)
        status, body = http_json(
            "POST",
            url + "/v1/schema",
            {
                "class": "Docs",
                "vectorizer": "none",
                "properties": [{"name": "n", "dataType": ["int"]}],
            },
        )
        if status != 200:
            raise HarnessError(f"weaviate schema failed {status}: {excerpt(body)}")
        lfs.checkpoint()
        ids = [
            str(uuid.uuid5(uuid.NAMESPACE_URL, f"acklost-doc-{i}"))
            for i in range(scenario.records)
        ]
        objects = [
            {
                "class": "Docs",
                "id": ids[i],
                "properties": {"n": i},
                "vector": _vec8_issue(i),
            }
            for i in range(scenario.records)
        ]
        status, body = http_json(
            "POST", url + "/v1/batch/objects", {"objects": objects}, timeout=60
        )
        if status != 200 or not isinstance(body, list) or len(body) != scenario.records:
            raise HarnessError(
                f"weaviate batch failed {status}: {excerpt(body, 800)}; log={_tail(base / 'w1.log', 700)}"
            )
        failures = [
            item
            for item in body
            if not isinstance(item, dict)
            or (item.get("result") or {}).get("status") != "SUCCESS"
        ]
        if failures:
            raise HarnessError(f"weaviate per-object errors: {excerpt(failures[:2], 800)}")
        if scenario.delay_s > 0:
            time.sleep(scenario.delay_s)
        _kill_process(proc, log)
        proc = log = None
        lfs.clear_cache()
        lfs.unmount()
        lfs.mount()
        verify_error: str | None = None
        query_error: str | None = None
        error_excerpt: str | None = None
        present_ids: set[str] = set()
        query_ids: set[str] = set()
        details: dict[str, Any] = {}
        try:
            proc2, log2, url, _ = _start_weaviate(base, lfs, "w2", extra_env)
        except HarnessError as exc:
            verify_error = f"weaviate failed to start after power cut: {exc}"
            error_excerpt = _tail(base / "w2.log", 1000)
        else:
            schema_status, schema = http_json("GET", url + "/v1/schema", timeout=10)
            has_class = (
                schema_status == 200
                and isinstance(schema, dict)
                and any(c.get("class") == "Docs" for c in schema.get("classes", []))
            )
            details["schema_status"] = schema_status
            details["class_present"] = has_class
            # Presence is checked by direct object GET (does not depend on HNSW index).
            statuses: list[tuple[str, int]] = []
            with concurrent.futures.ThreadPoolExecutor(max_workers=16) as pool:
                futures = [pool.submit(_weaviate_get_status, url, object_id) for object_id in ids]
                for object_id, future in zip(ids, futures):
                    statuses.append((object_id, future.result()))
            present_ids = {object_id for object_id, status in statuses if status == 200}
            anomalous = [(object_id, status) for object_id, status in statuses if status not in (200, 404)]
            if anomalous:
                verify_error = f"{len(anomalous)} object GETs returned unexpected status: {anomalous[:3]}"
                error_excerpt = str(anomalous[:5])
            graphql = (
                "{ Get { Docs(nearVector: {vector: [0,0,0,0,0,0,0,0]}, limit: 10000) "
                "{ _additional { id } } } }"
            )
            status, payload = http_json(
                "POST", url + "/v1/graphql", {"query": graphql}, timeout=30
            )
            if status != 200 or not isinstance(payload, dict):
                query_error = f"graphql nearVector failed {status}: {excerpt(payload, 500)}"
            else:
                docs = (((payload.get("data") or {}).get("Get") or {}).get("Docs")) if isinstance(payload.get("data"), dict) else None
                if isinstance(docs, list):
                    query_ids = {
                        str(doc["_additional"]["id"])
                        for doc in docs
                        if isinstance(doc, dict) and isinstance(doc.get("_additional"), dict)
                    }
                if payload.get("errors"):
                    query_error = excerpt(payload["errors"], 600)
                elif not isinstance(docs, list):
                    query_error = f"nearVector returned no Docs list: {excerpt(payload, 500)}"
        ack_set = set(ids)
        present_set = present_ids & ack_set
        query_set = query_ids & ack_set
        details["w2_log_tail"] = _tail(base / "w2.log", 1200)
        return _result_fields(
            acked=len(ids),
            present=len(present_set),
            query_found=len(query_set),
            verify_error=verify_error,
            query_error=query_error,
            error_excerpt=error_excerpt,
            details={
                **details,
                "missing_sample": sorted(ack_set - present_set)[:5],
                "unsearchable_sample": sorted(present_set - query_set)[:5],
            },
        )
    finally:
        _kill_process(proc, log)
        _kill_process(proc2, log2)
