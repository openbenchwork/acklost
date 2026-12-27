from __future__ import annotations

import pytest

from acklost.lazyfs import LazyFS, LazyFSError
from acklost.tools import fallocate_shim, lazyfs_bin, qdrant_bin, runtime_dir, tools_dir, weaviate_bin


def test_lazyfs_config_paths_and_content(tmp_path):
    base = tmp_path / "trial_dir"  # no "-o" substring
    lfs = LazyFS(base, cache_size="64mb")
    assert lfs.config.exists()
    text = lfs.config.read_text()
    assert f'fifo_path="{lfs.fifo}"' in text
    assert 'custom_size="64mb"' in text
    assert f'logfile="{lfs.log}"' in text
    assert lfs.mnt.is_dir() and lfs.root.is_dir()
    lfs.cleanup()
    assert not base.exists()


def test_lazyfs_config_falls_back_when_path_contains_dash_o(tmp_path):
    base = tmp_path / "has-o-substring"
    lfs = LazyFS(base)
    assert "-o" not in str(lfs.config).lower()
    assert lfs.config.exists()
    # The fallback config must survive unmount so the harness can remount
    # after the simulated power cut, and only disappear on final cleanup.
    config = lfs.config
    lfs.unmount()
    assert config.exists()
    lfs.cleanup_temp_config()
    assert lfs.config.exists() is False


def test_lazyfs_mount_requires_binary(tmp_path, monkeypatch):
    monkeypatch.setattr("acklost.lazyfs.lazyfs_bin", lambda: tmp_path / "missing-lazyfs")
    lfs = LazyFS(tmp_path / "mount_case")
    try:
        with pytest.raises(LazyFSError, match="LazyFS binary not found"):
            lfs.mount()
        assert not lfs._is_mounted()
    finally:
        lfs.cleanup_temp_config()


def test_lazyfs_preload_env_requires_shim(tmp_path, monkeypatch):
    monkeypatch.setattr("acklost.lazyfs.fallocate_shim", lambda: tmp_path / "missing.so")
    lfs = LazyFS(tmp_path / "shim_case")
    try:
        with pytest.raises(LazyFSError, match="fallocate shim not found"):
            lfs.preload_env()
    finally:
        lfs.cleanup_temp_config()


def test_tools_environment_overrides(tmp_path, monkeypatch):
    monkeypatch.setenv("ACKLOST_TOOLS_DIR", str(tmp_path / "tools"))
    monkeypatch.setenv("ACKLOST_RUNTIME_DIR", str(tmp_path / "runtime"))
    assert tools_dir() == (tmp_path / "tools").resolve()
    assert runtime_dir() == (tmp_path / "runtime").resolve()
    assert lazyfs_bin().name == "lazyfs"
    assert qdrant_bin().name == "qdrant"
    assert weaviate_bin().name == "weaviate"
    assert fallocate_shim().name == "fallocate_shim.so"
