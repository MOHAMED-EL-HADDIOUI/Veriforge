"""JSONL-backed persistence.

Local-first storage engine (spec principle: local-first development). Each
store is an append-friendly JSONL file loaded into memory on first access, so
the whole platform runs with zero external services. Docker Compose mode adds
PostgreSQL/Qdrant behind the same interfaces.

Concurrency model (spec §17.1 — the API and worker may share one volume):
every read re-syncs rows appended by *other* processes, and every write is
serialised with a pid-file lock (``O_CREAT|O_EXCL`` — atomic on both POSIX and
Windows) so appends and rewrites from concurrent processes cannot interleave
or clobber each other. Torn writes (crash mid-line) are truncated away before
appending. Locks held by dead processes are taken over.
"""

from __future__ import annotations

import json
import logging
import os
import sys
import threading
import time
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

_FS_LOCK_WAIT_S = 60.0  # give up claiming a lock after this long
_FS_LOCK_STALE_S = 120.0  # locks older than this with a dead owner may be taken over


def _pid_alive(pid: int) -> bool:
    """Best-effort liveness probe, used to reap stale file locks."""
    if pid <= 0:
        return False
    if sys.platform == "win32":
        try:
            import ctypes

            kernel32 = ctypes.windll.kernel32
            PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
            handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
            if handle:
                kernel32.CloseHandle(handle)
                return True
            return False
        except Exception:  # noqa: BLE001 - conservative: assume alive
            return True
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True  # exists, just not ours


class _FsLock:
    """Pessimistic pid-file lock: O_CREAT|O_EXCL acquisition, reaped when stale."""

    def __init__(self, path: Path) -> None:
        self.path = path

    def acquire(self) -> None:
        waited = 0.0
        while True:
            try:
                fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
                os.write(fd, f"{os.getpid()}\n".encode())
                os.close(fd)
                return
            except FileExistsError:
                if waited > _FS_LOCK_WAIT_S:
                    raise TimeoutError(f"could not acquire store lock: {self.path}") from None
                self._reap_if_stale()
                time.sleep(0.01)
                waited += 0.01
            except OSError:
                raise

    def release(self) -> None:
        try:
            os.unlink(self.path)
        except FileNotFoundError:
            pass
        except OSError:
            logger.warning("failed to release store lock %s", self.path)

    def _reap_if_stale(self) -> None:
        """Take over a lock whose owner died (crash mid-write) — S-4."""
        try:
            age = time.time() - self.path.stat().st_mtime
        except OSError:
            return
        if age < _FS_LOCK_STALE_S:
            return
        pid = 0
        try:
            pid = int(self.path.read_text(encoding="utf-8").strip().split()[0])
        except Exception:  # noqa: BLE001 - unreadable lock file is stale by definition
            pass
        if pid and _pid_alive(pid):
            return
        logger.warning("reaping stale store lock %s (owner pid %s)", self.path, pid or "?")
        try:
            os.unlink(self.path)
        except OSError:
            pass


def pid_alive(pid: Any) -> bool:
    """Public wrapper used by the worker's zombie-job sweep."""
    try:
        return _pid_alive(int(pid))
    except (TypeError, ValueError):
        return False


class JsonlStore:
    """One JSONL file per table, keyed by ``id_field``, safe across processes."""

    def __init__(self, path: Path, id_field: str = "id") -> None:
        self.path = Path(path)
        self.id_field = id_field
        self._lock_path = self.path.with_suffix(self.path.suffix + ".lock")
        self._lock = threading.RLock()  # in-process; fs lock orders across processes
        self._rows: dict[str, dict[str, Any]] = {}
        self._offset = 0  # bytes consumed from the JSONL file
        self._stuck_at: dict[int, int] = {}  # parse-failure retries keyed by line offset

    # -- cross-process coordination ---------------------------------------------------
    def _fs_lock(self):
        class _Ctx:
            def __init__(self, store):
                self._fs = _FsLock(store._lock_path)

            def __enter__(self):
                self._fs.acquire()
                return self._fs

            def __exit__(self, *exc):
                self._fs.release()
                return False

        return _Ctx(self)

    # -- disk sync ---------------------------------------------------------------------
    def _sync_from_disk(self) -> None:
        """Consume complete lines appended since the last read (any writer)."""
        if not self.path.exists():
            self._offset = 0
            return
        try:
            size = self.path.stat().st_size
        except OSError:
            return
        if size < self._offset:
            # Another process rewrote (delete) or cleared the file: our byte
            # offset points past EOF, so rescan from scratch instead of
            # silently serving deleted rows forever (S-7 cross-process).
            logger.warning("store %s shrank on disk; rescanning from offset 0", self.path)
            self._offset = 0
            self._rows = {}
            self._stuck_at.clear()
        try:
            with self.path.open("rb") as fh:
                fh.seek(max(0, self._offset))
                chunk = fh.read()
        except OSError:
            return
        if not chunk:
            return
        end = chunk.rfind(b"\n")
        if end < 0:
            return  # no complete line yet (write may be in progress)
        complete = chunk[: end + 1]
        line_start_abs = self._offset
        for raw in complete.split(b"\n")[:-1]:
            size = len(raw) + 1
            if raw.strip():
                try:
                    row = json.loads(raw.decode("utf-8"))
                except (UnicodeDecodeError, json.JSONDecodeError):
                    retries = self._stuck_at.get(line_start_abs, 0)
                    if retries < 3:
                        self._stuck_at[line_start_abs] = retries + 1
                        return  # leave the offset here; the write may still be landing
                    logger.warning(
                        "skipping undecodable line at offset %s in %s", line_start_abs, self.path
                    )
                    self._stuck_at.pop(line_start_abs, None)
                else:
                    if isinstance(row, dict):
                        self._rows[str(row.get(self.id_field))] = row
                    self._stuck_at.pop(line_start_abs, None)
            line_start_abs += size
        self._offset += len(complete)

    # -- read ----------------------------------------------------------------------------
    def get(self, row_id: str) -> dict[str, Any] | None:
        with self._lock:
            self._sync_from_disk()
            return self._rows.get(str(row_id))

    def all(self) -> list[dict[str, Any]]:
        with self._lock:
            self._sync_from_disk()
            return list(self._rows.values())

    def find(self, predicate: Callable[[dict[str, Any]], bool]) -> list[dict[str, Any]]:
        return [r for r in self.all() if predicate(r)]

    def count(self) -> int:
        with self._lock:
            self._sync_from_disk()
            return len(self._rows)

    # -- write ----------------------------------------------------------------------------
    def put(self, row: dict[str, Any]) -> dict[str, Any]:
        with self._lock, self._fs_lock():
            self._sync_from_disk()
            self._truncate_torn_tail()
            self._rows[str(row.get(self.id_field))] = row
            self._append(row)
        return row

    def put_many(self, rows: Iterable[dict[str, Any]]) -> None:
        rows = list(rows)
        with self._lock, self._fs_lock():
            self._sync_from_disk()
            self._truncate_torn_tail()
            for row in rows:
                self._rows[str(row.get(self.id_field))] = row
            with self.path.open("a", encoding="utf-8") as fh:
                for row in rows:
                    fh.write(json.dumps(row, default=str, ensure_ascii=False) + "\n")
                fh.flush()
                os.fsync(fh.fileno())

    def transactional_update(
        self,
        row_id: str,
        mutate: Callable[[dict[str, Any]], dict[str, Any] | None],
    ) -> dict[str, Any] | None:
        """Read-modify-write under the cross-process lock.

        The fs lock serialises the *whole* get→mutate→append sequence, so two
        processes updating the same row cannot lose each other's fields the
        way back-to-back ``get``/``put`` calls can. Return ``None`` from
        ``mutate`` to cancel the write.
        """
        with self._lock, self._fs_lock():
            self._sync_from_disk()
            current = self._rows.get(str(row_id))
            if current is None:
                return None
            updated = mutate(dict(current))
            if updated is None:
                return current
            self._truncate_torn_tail()
            self._rows[str(updated.get(self.id_field))] = updated
            self._append(updated)
            return updated

    def delete(self, row_id: str) -> bool:
        with self._lock, self._fs_lock():
            self._sync_from_disk()
            existed = self._rows.pop(str(row_id), None) is not None
            self._rewrite()
        return existed

    def clear(self) -> None:
        with self._lock, self._fs_lock():
            self._rows = {}
            self._offset = 0
            self._stuck_at.clear()
            try:
                self.path.unlink()
            except FileNotFoundError:
                pass

    # -- disk -----------------------------------------------------------------------------
    def _truncate_torn_tail(self) -> None:
        """Drop a trailing partial line (writer crashed) before appending — S-4."""
        if not self.path.exists():
            return
        size = self.path.stat().st_size
        if size == 0:
            self._offset = 0
            return
        with self.path.open("rb") as fh:
            fh.seek(max(0, size - 65536))
            tail = fh.read()
        cut = tail.rfind(b"\n")
        good = size - len(tail) + (cut + 1 if cut >= 0 else 0)
        if good < size:
            logger.warning("truncating %s at %s (torn tail of %s bytes)", self.path, good, size - good)
            with self.path.open("r+b") as fh:
                fh.truncate(good)
            size = good
        if self._offset > size:
            self._offset = size

    def _append(self, row: dict[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        line = json.dumps(row, default=str, ensure_ascii=False) + "\n"
        with self.path.open("a", encoding="utf-8") as fh:
            fh.write(line)
            fh.flush()
            os.fsync(fh.fileno())
        self._offset += len(line.encode("utf-8"))

    def _rewrite(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(f".tmp.{os.getpid()}")
        with tmp.open("w", encoding="utf-8") as fh:
            for row in self._rows.values():
                fh.write(json.dumps(row, default=str, ensure_ascii=False) + "\n")
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, self.path)
        self._offset = self.path.stat().st_size
