from __future__ import annotations

import json
import os
import select
import signal
import subprocess
import sys
import time

from acklost.py_engine import vec4


def _readline(proc: subprocess.Popen, timeout: float = 20.0) -> bytes | None:
    deadline = time.monotonic() + timeout
    buffer = b""
    fd = proc.stdout.fileno()
    while b"\n" not in buffer:
        remaining = max(0.0, deadline - time.monotonic())
        readable, _, _ = select.select([fd], [], [], remaining)
        if not readable:
            raise TimeoutError("no worker output")
        chunk = os.read(fd, 4096)
        if not chunk:
            return buffer or None
        buffer += chunk
    return buffer.split(b"\n", 1)[0]


def test_vec4_shape():
    assert vec4(0) == [1.0, 0.01, 0.0, 0.0]
    assert vec4(3) == [1.0, 0.04, 0.0, 0.0]
    assert len(vec4(10)) == 4


def test_sqlite_worker_protocol_and_verify(tmp_path):
    storage = tmp_path / "store"
    storage.mkdir()
    proc = subprocess.Popen(
        [sys.executable, "-m", "acklost.py_engine", "write", "sqlite_full", str(storage), "4"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        cwd=str(tmp_path),
        start_new_session=True,
    )
    try:
        assert _readline(proc) == b"READY"
        proc.stdin.write(b"GO\n")
        proc.stdin.flush()
        ack = _readline(proc)
        assert ack is not None and ack.startswith(b"ACK ")
        assert json.loads(ack[4:]) == ["0", "1", "2", "3"]
        assert proc.poll() is None
    finally:
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
        except ProcessLookupError:
            pass
        proc.wait(timeout=5)
    verify = subprocess.run(
        [
            sys.executable,
            "-m",
            "acklost.py_engine",
            "verify",
            "sqlite_full",
            str(storage),
            json.dumps(["0", "1", "2", "3"]),
        ],
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert verify.returncode == 0
    payload = json.loads(verify.stdout.strip().splitlines()[-1])
    assert payload["error"] is None
    assert payload["present"] == ["0", "1", "2", "3"]


def test_verify_missing_database_reports_error(tmp_path):
    verify = subprocess.run(
        [
            sys.executable,
            "-m",
            "acklost.py_engine",
            "verify",
            "sqlite_full",
            str(tmp_path / "missing"),
            json.dumps(["0"]),
        ],
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert verify.returncode == 0
    payload = json.loads(verify.stdout.strip().splitlines()[-1])
    assert payload["error"] is not None
    assert "unable to open database file" in payload["error"]


def test_engine_cli_usage_error():
    proc = subprocess.run(
        [sys.executable, "-m", "acklost.py_engine", "bogus"],
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert proc.returncode == 2
    assert "usage:" in proc.stderr
