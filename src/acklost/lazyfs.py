"""LazyFS mount lifecycle and fault command helpers."""

from __future__ import annotations

import os
import shutil
import signal
import subprocess
import time
import uuid
from pathlib import Path

from .tools import fallocate_shim, fusermount_bin, lazyfs_bin, lazyfs_lib_dir


class LazyFSError(RuntimeError):
    """Raised when the LazyFS fault-injection filesystem cannot be controlled."""


class LazyFS:
    """One isolated LazyFS mount with its own backing root, cache, and FIFO."""

    def __init__(self, base: Path | str, *, cache_size: str = "128mb") -> None:
        self.base = Path(base).resolve()
        self.mnt = self.base / "mnt"
        self.root = self.base / "root"
        self.fifo = self.base / "faults.fifo"
        self.log = self.base / "lazyfs.log"
        self.out = self.base / "lazyfs.out"
        if self.mnt.exists():
            self._force_unmount()
        shutil.rmtree(self.base, ignore_errors=True)
        self.base.mkdir(parents=True, exist_ok=True)
        self.mnt.mkdir()
        self.root.mkdir()
        # LazyFS's hand-written argument parser tests the config path with
        # strcasestr(path, "-o") and falls back to config/default.toml if the
        # path contains "-o". Keep the config outside such a path.
        config_base = self.base
        if "-o" in str(self.base).lower():
            config_base = Path("/dev/shm") / f"acklost-cfg-{os.getpid()}-{uuid.uuid4().hex[:8]}"
            config_base.mkdir(parents=True, exist_ok=True)
            self._temp_config_dir: Path | None = config_base
        else:
            self._temp_config_dir = None
        self.config = config_base / "lazyfs.toml"
        self.config.write_text(
            f"""[faults]
fifo_path="{self.fifo}"

[cache]
apply_eviction=false

[cache.simple]
custom_size="{cache_size}"
blocks_per_page=1

[filesystem]
log_all_operations=false
logfile="{self.log}"
""",
            encoding="utf-8",
        )
        self.proc: subprocess.Popen[bytes] | None = None

    def _is_mounted(self) -> bool:
        target = str(self.mnt)
        try:
            text = Path("/proc/mounts").read_text(encoding="utf-8", errors="replace")
        except OSError:
            return False
        for line in text.splitlines():
            parts = line.split()
            if len(parts) >= 2 and parts[1] == target:
                return True
        return False

    def _run_fusermount(self, lazy: bool = False) -> None:
        cmd = [fusermount_bin(), "-u"]
        if lazy:
            cmd = [fusermount_bin(), "-uz"]
        subprocess.run([*cmd, str(self.mnt)], capture_output=True, check=False, timeout=10)

    def _force_unmount(self) -> None:
        if not self._is_mounted():
            return
        self._run_fusermount(False)
        time.sleep(0.1)
        if self._is_mounted():
            self._run_fusermount(True)
            time.sleep(0.1)

    def mount(self, *, timeout: float = 15.0) -> None:
        if self.proc is not None and self.proc.poll() is None:
            raise LazyFSError("LazyFS process already running")
        if self._is_mounted():
            raise LazyFSError(f"mount point already mounted: {self.mnt}")
        binary = lazyfs_bin()
        if not binary.is_file() or not os.access(binary, os.X_OK):
            raise LazyFSError(
                f"LazyFS binary not found: {binary}. Run experiments/setup_lazyfs.sh first."
            )
        for path in (self.fifo, self.log, self.out):
            try:
                path.unlink()
            except FileNotFoundError:
                pass
        env = os.environ.copy()
        env["LD_LIBRARY_PATH"] = str(lazyfs_lib_dir())
        out = open(self.out, "ab")
        try:
            self.proc = subprocess.Popen(
                [
                    str(binary),
                    str(self.mnt),
                    "--config-path",
                    str(self.config),
                    "-o",
                    "modules=subdir",
                    "-o",
                    f"subdir={self.root}",
                    "-s",
                ],
                env=env,
                stdout=out,
                stderr=subprocess.STDOUT,
                start_new_session=True,
            )
        finally:
            out.close()
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self._is_mounted() and self.fifo.exists() and "waiting for fault commands..." in self._log_text():
                return
            if self.proc.poll() is not None:
                break
            time.sleep(0.02)
        if self.proc.poll() is None:
            try:
                os.killpg(os.getpgid(self.proc.pid), signal.SIGKILL)
            except ProcessLookupError:
                pass
            try:
                self.proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                pass
        self.proc = None
        out_text = self.out.read_text(encoding="utf-8", errors="replace") if self.out.exists() else ""
        log_text = self._log_text()
        raise LazyFSError(
            f"LazyFS mount failed: mounted={self._is_mounted()} "
            f"out={out_text[-800:]!r} log={log_text[-800:]!r}"
        )

    def _log_text(self) -> str:
        try:
            return self.log.read_text(encoding="utf-8", errors="replace")
        except FileNotFoundError:
            return ""

    def _send_command(self, command: str, marker: str, *, timeout: float = 15.0) -> None:
        before = self._log_text().count(marker)
        deadline = time.monotonic() + timeout
        fd: int | None = None
        while time.monotonic() < deadline:
            try:
                fd = os.open(str(self.fifo), os.O_WRONLY | os.O_NONBLOCK)
                break
            except OSError as exc:
                if exc.errno != 6:  # ENXIO: FIFO reader not ready yet
                    raise LazyFSError(f"cannot open LazyFS FIFO {self.fifo}: {exc}") from exc
                time.sleep(0.02)
        if fd is None:
            raise LazyFSError(f"timed out opening LazyFS FIFO {self.fifo}")
        try:
            os.write(fd, (command + "\n").encode("ascii"))
        finally:
            os.close(fd)
        while time.monotonic() < deadline:
            if self._log_text().count(marker) > before:
                return
            time.sleep(0.01)
        raise LazyFSError(
            f"LazyFS did not acknowledge {command!r} within {timeout}s; log tail: {self._log_text()[-1200:]!r}"
        )

    def clear_cache(self) -> None:
        """Drop every un-fsynced page from the LazyFS cache (power cut)."""

        self._send_command("lazyfs::clear-cache", "cache is cleared.")

    def checkpoint(self) -> None:
        """Write all currently cached data to the backing root without fsync.

        Used after engine setup/checkpoint records so a later power cut only
        discards writes made during the measured write phase.
        """

        self._send_command("lazyfs::cache-checkpoint", "checkpoint is done.")

    def unmount(self, *, timeout: float = 10.0) -> None:
        if self._is_mounted():
            self._run_fusermount(False)
            deadline = time.monotonic() + timeout
            while self._is_mounted() and time.monotonic() < deadline:
                time.sleep(0.05)
            if self._is_mounted():
                self._run_fusermount(True)
                time.sleep(0.1)
        if self.proc is not None:
            if self.proc.poll() is None:
                try:
                    os.killpg(os.getpgid(self.proc.pid), signal.SIGTERM)
                except ProcessLookupError:
                    pass
                try:
                    self.proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    try:
                        os.killpg(os.getpgid(self.proc.pid), signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                    try:
                        self.proc.wait(timeout=3)
                    except subprocess.TimeoutExpired:
                        pass
            self.proc = None
        deadline = time.monotonic() + timeout
        while self._is_mounted() and time.monotonic() < deadline:
            self._run_fusermount(True)
            time.sleep(0.05)
        if self._is_mounted():
            raise LazyFSError(f"LazyFS mount still active after unmount: {self.mnt}")

    def cleanup_temp_config(self) -> None:
        """Remove the fallback config dir after all remounts are finished."""

        if self._temp_config_dir is not None:
            shutil.rmtree(self._temp_config_dir, ignore_errors=True)
            self._temp_config_dir = None

    def cleanup(self) -> None:
        self.unmount()
        self.cleanup_temp_config()
        shutil.rmtree(self.base, ignore_errors=True)

    def preload_env(self) -> dict[str, str]:
        """Environment needed by zvec's KEEP_SIZE fallocate preallocation."""

        shim = fallocate_shim()
        if not shim.is_file():
            raise LazyFSError(f"fallocate shim not found: {shim}. Run experiments/setup_lazyfs.sh.")
        return {"LD_PRELOAD": str(shim)}
