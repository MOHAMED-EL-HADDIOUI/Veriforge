"""Asynchronous job worker: drains queued jobs from the job store (spec §7.5).

The API runs investigations inline (they are bounded by per-request token
budgets), but batch work — source syncs queued by scripts or cron, scheduled
evaluation runs — lands in the same job store with ``status="queued"``. One
worker instance polls for queued jobs, executes them and records the outcome
on the job row, exactly like the API's threaded job runner does.

Single-writer discipline: only one worker should run against a store at a
time; the claim step updates status before execution, so a restarted worker
never re-runs a completed job.
"""

from __future__ import annotations

import argparse
import os
import signal
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from veriforge.core.store import pid_alive
from veriforge.evaluation.harness import EvalRunner
from veriforge.ingestion.pipeline import IngestionPipeline
from veriforge.platform import Platform

_ZOMBIE_MAX_AGE_S = 900.0  # running rows older than 15 min with no live owner are zombies
_MAX_ATTEMPTS = 3  # a job requeued more times than this is marked failed (poison guard)


class JobWorker:
    """Polls the job store and executes queued jobs."""

    def __init__(self, platform: Platform, poll_interval: float = 1.0) -> None:
        self.platform = platform
        self.poll_interval = poll_interval
        self._stop = threading.Event()

    # -- lifecycle ------------------------------------------------------------------
    def start(self) -> None:
        """Block and process jobs until stop() is signalled."""
        self.reclaim_zombies()
        while not self._stop.is_set():
            if not self.process_batch():
                self._stop.wait(self.poll_interval)

    def stop(self) -> None:
        self._stop.set()

    def reclaim_zombies(self) -> int:
        """Re-queue jobs left "running" by a worker that died (S-4).

        A row is a zombie when its claimer is gone: either the recorded pid is
        dead, or no owner is recorded and the row is older than
        ``_ZOMBIE_MAX_AGE_S`` (in-process API job rows carry no pid but start
        with claimed_at, so slow-but-alive runs are not disturbed). The owner
        is never declared dead while the recorded process still exists.
        """
        reclaimed = 0
        for row in list(self.platform.job_store.all()):
            if row.get("status") != "running":
                continue
            pid = row.get("claimed_by")
            if pid is not None and pid_alive(pid):
                continue  # the claimed owner is still around
            if pid is None:
                age = _age_seconds(row.get("updated_at") or row.get("created_at"))
                if age is None or age < _ZOMBIE_MAX_AGE_S:
                    continue  # unknown owner, recent row — give it grace
            attempts = int(row.get("attempts") or 0)
            updates: dict[str, Any] = {"claimed_by": None, "updated_at": _now()}
            if attempts >= _MAX_ATTEMPTS:
                # Poison-job guard: requeueing forever would crash the worker
                # in the same place every cycle — record the failure instead.
                updates.update({
                    "status": "failed",
                    "completed_at": _now(),
                    "error": (
                        f"job exceeded {_MAX_ATTEMPTS} attempts "
                        f"(last owner pid {pid}); marked failed to break reclaim loops"
                    ),
                })
            else:
                updates.update({
                    "status": "queued",
                    "attempts": attempts + 1,
                    "error": f"previous owner (pid {pid}) exited before finishing; job re-queued",
                })

            def _mutate(current: dict[str, Any], _updates=updates) -> dict[str, Any]:
                merged = {**current, **_updates}
                return merged

            self.platform.job_store.transactional_update(row["id"], _mutate)
            reclaimed += 1
        return reclaimed

    def install_signal_handlers(self) -> None:
        def _handler(signum, _frame) -> None:
            self.stop()

        signal.signal(signal.SIGINT, _handler)
        signal.signal(signal.SIGTERM, _handler)

    # -- execution -------------------------------------------------------------------
    def process_batch(self) -> bool:
        """Claim and run every currently queued job. True if any ran."""
        rows = list(self.platform.job_store.all())
        queued = [row for row in rows if row.get("status") == "queued"]
        for row in queued:
            self._run(row)
        return bool(queued)

    def _claim(self, row: dict[str, Any]) -> bool:
        """Atomically claim a job row so two workers cannot double-execute.

        Uses an O_CREAT-exclusive file marker (works cross-process on both
        POSIX and Windows). If the marker already exists, another process
        holds this job — except when the recorded owner pid is dead (crashed
        mid-run): the stale marker is removed so the reclaimed job can run.
        """
        if row.get("status") != "queued":
            return False
        if not self._acquire_marker(row["id"]):
            return False
        updates = {"status": "running", "claimed_by": os.getpid(), "updated_at": _now()}
        claimed = self.platform.job_store.transactional_update(
            row["id"], lambda current: {**current, **updates}
        )
        if claimed is not None:
            row.update(updates)
        return claimed is not None

    def _marker_path(self, job_id: str) -> Path:
        lock_dir = self.platform.settings.jobs_path.parent / ".locks"
        lock_dir.mkdir(parents=True, exist_ok=True)
        return lock_dir / f"{job_id}.lock"

    def _acquire_marker(self, job_id: str) -> bool:
        """Create the exclusive marker; reuses a marker whose dead owner left it."""
        lock_file = self._marker_path(job_id)
        for _ in range(2):
            if self._try_create_marker(lock_file):
                return True
            if not self._reap_dead_marker(lock_file):
                return False  # a live owner holds the marker
        return False

    @staticmethod
    def _try_create_marker(lock_file: Path) -> bool:
        try:
            fd = os.open(lock_file, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(fd, str(os.getpid()).encode())
            os.close(fd)
            return True
        except (FileExistsError, OSError):
            return False

    def _reap_dead_marker(self, lock_file: Path) -> bool:
        """Remove a marker whose recorded owner pid is dead. False if live/unreadable."""
        try:
            owner = int(lock_file.read_text(encoding="utf-8").strip() or 0)
        except (OSError, ValueError):
            return False
        if not owner or pid_alive(owner):
            return False
        try:
            lock_file.unlink()
        except OSError:
            return False
        return True

    def _unclaim(self, row: dict[str, Any]) -> None:
        try:
            self._marker_path(row.get("id", "")).unlink()
        except OSError:
            pass

    def _run(self, row: dict[str, Any]) -> None:
        if not self._claim(row):
            return
        try:
            result = self._execute(row)
            updates = {"status": "completed", "completed_at": _now(), "result": result}
        except Exception as exc:  # noqa: BLE001 - a failed job is a record, not a crash
            updates = {"status": "failed", "completed_at": _now(), "error": str(exc)}
        finally:
            self.platform.job_store.transactional_update(
                row["id"], lambda current: {**current, **updates}
            )
            self._unclaim(row)

    def _execute(self, row: dict[str, Any]) -> dict[str, Any]:
        kind = row.get("kind")
        if kind == "source_sync":
            source = self.platform.source_store.get(row["source_id"])
            if source is None:
                raise ValueError(f"source not found: {row['source_id']}")
            project_id = row.get("project_id") or source["project_id"]
            report = IngestionPipeline(self.platform).ingest_source(
                source["kind"], source["config"], project_id, source["id"]
            )
            summary = report.to_dict()
            self.platform.source_store.transactional_update(
                source["id"], lambda current: {
                    **current, "last_synced_at": _now(), "last_sync": summary
                }
            )
            return summary
        if kind == "evaluation":
            return EvalRunner(self.platform).run(project_id=row.get("project_id", "prj_eval"))
        if kind == "demo_seed":
            from veriforge.demo import DEMO_PROJECT_ID, seed_demo

            return seed_demo(self.platform, project_id=row.get("project_id") or DEMO_PROJECT_ID)
        raise ValueError(f"unknown job kind: {kind!r}")


def _age_seconds(iso: str | None) -> float | None:
    if not iso:
        return None
    try:
        return (datetime.now(UTC) - datetime.fromisoformat(iso)).total_seconds()
    except (ValueError, TypeError):
        return None


def _now() -> str:
    return datetime.now(UTC).isoformat()


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="veriforge-worker", description="Drain queued VeriForge jobs")
    parser.add_argument("--interval", type=float, default=1.0, help="poll interval in seconds")
    parser.add_argument("--once", action="store_true", help="process the current backlog and exit")
    args = parser.parse_args(argv)

    from veriforge.platform import get_platform

    worker = JobWorker(get_platform(), poll_interval=args.interval)
    if args.once:
        reclaimed = worker.reclaim_zombies()
        ran = worker.process_batch()
        print(f"processed {'jobs' if ran else 'no queued jobs'}; reclaimed {reclaimed} zombie job(s)")
        return
    worker.install_signal_handlers()
    print(f"veriforge worker started (poll={args.interval}s) — Ctrl-C to stop")
    worker.start()
    print("worker stopped")


if __name__ == "__main__":
    main()
