from __future__ import annotations

import importlib.util
import shutil
from pathlib import Path

import pytest

from acklost.runner import run_trial
from acklost.scenarios import SCENARIOS_BY_NAME
from acklost.tools import fallocate_shim, lazyfs_bin, qdrant_bin, weaviate_bin


def _fuse_available() -> bool:
    return (
        lazyfs_bin().is_file()
        and Path("/dev/fuse").exists()
        and shutil.which("fusermount3") is not None
    )


def _engines_available() -> bool:
    if not _fuse_available():
        return False
    if not qdrant_bin().is_file() or not weaviate_bin().is_file() or not fallocate_shim().is_file():
        return False
    return all(
        importlib.util.find_spec(name) is not None
        for name in ("chromadb", "lancedb", "sqlite_vec", "zvec")
    )


@pytest.mark.live
@pytest.mark.skipif(not _fuse_available(), reason="FUSE/LazyFS tooling not available")
def test_live_sqlite_control_power_cut(tmp_path):
    full = SCENARIOS_BY_NAME["sqlite_full"]
    off = SCENARIOS_BY_NAME["sqlite_off"]
    for index in range(2):
        result_full = run_trial(full, index, runtime_root=tmp_path)
        assert result_full.classification == "durable", result_full
        assert result_full.present == full.records
        result_off = run_trial(off, index, runtime_root=tmp_path)
        assert result_off.classification == "total_loss", result_off
        assert result_off.present == 0
        assert result_off.acked == off.records


@pytest.mark.live
@pytest.mark.engines
@pytest.mark.skipif(not _engines_available(), reason="optional engines/binaries not available")
def test_live_engines_one_trial_each(tmp_path):
    expected = {
        "qdrant": {"durable"},
        "chroma": {"durable"},
        "sqlite_vec": {"durable"},
        "lancedb": {"recovery_error"},
        "zvec": {"recovery_error"},
        "zvec_flush": {"recovery_error"},
        "weaviate": {"total_loss", "partial_loss", "recovery_error", "vector_index_unavailable"},
    }
    for name, classifications in expected.items():
        scenario = SCENARIOS_BY_NAME[name]
        result = run_trial(scenario, 0, runtime_root=tmp_path)
        assert result.classification in classifications, (name, result)
        assert result.acked == scenario.records, (name, result)
