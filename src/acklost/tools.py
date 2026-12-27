"""Runtime paths for LazyFS, the fallocate shim, and engine binaries."""

from __future__ import annotations

import os
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]


def tools_dir() -> Path:
    return Path(os.environ.get("ACKLOST_TOOLS_DIR", str(PROJECT_ROOT / ".runtime" / "tools"))).resolve()


def runtime_dir() -> Path:
    return Path(os.environ.get("ACKLOST_RUNTIME_DIR", str(PROJECT_ROOT / ".runtime" / "trials"))).resolve()


def lazyfs_bin() -> Path:
    return Path(os.environ.get("ACKLOST_LAZYFS_BIN", str(tools_dir() / "lazyfs-bin" / "lazyfs"))).resolve()


def lazyfs_lib_dir() -> Path:
    return lazyfs_bin().parent


def fallocate_shim() -> Path:
    return Path(
        os.environ.get("ACKLOST_FALLOCATE_SHIM", str(tools_dir() / "fallocate_shim.so"))
    ).resolve()


def qdrant_bin() -> Path:
    return Path(os.environ.get("ACKLOST_QDRANT_BIN", str(tools_dir() / "bins" / "qdrant"))).resolve()


def weaviate_bin() -> Path:
    return Path(os.environ.get("ACKLOST_WEAVIATE_BIN", str(tools_dir() / "bins" / "weaviate"))).resolve()


def fusermount_bin() -> str:
    return os.environ.get("ACKLOST_FUSERMOUNT", "fusermount3")
