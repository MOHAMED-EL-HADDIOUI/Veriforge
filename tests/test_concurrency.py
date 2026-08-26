"""Cross-process safety for JsonlStore + worker (S-4 / S-6).

Docker Compose runs api + worker against one shared volume: the store must
see rows written by other processes, survive concurrent writers, and dropped
jobs must be recoverable instead of vanishing.
"""

from __future__ import annotations

import os
import subprocess
import sys

from veriforge.core.store import JsonlStore


def _dead_pid() -> int:
    """Return a pid that is guaranteed not alive."""
    p = subprocess.Popen([sys.executable, "-c", "import sys; sys.exit(0)"])
    p.wait()
    return p.pid  # exited process


def test_store_sync_sees_rows_appended_by_another_store(tmp_path):
    """A second store instance (fresh cache) must see rows an earlier read missed."""
    path = tmp_path / "t.jsonl"
    a = JsonlStore(path)
    b = JsonlStore(path)
    a.put({"id": "r1", "v": 1})
    b.get("r1")  # primes b's offset
    a.put({"id": "r2", "v": 2})
    assert b.get("r2") == {"id": "r2", "v": 2}  # appended after b opened


def test_concurrent_writers_lose_no_rows(tmp_path):
    """Two stores interleaving puts with distinct ids keep every row."""
    path = tmp_path / "t.jsonl"
    a, b = JsonlStore(path), JsonlStore(path)
    for i in range(25):
        a.put({"id": f"a{i}", "i": i})
        b.put({"id": f"b{i}", "i": i})
        _ = a.all()  # force cross-store syncs mid-stream
        _ = b.all()
    assert a.count() == 50 and b.count() == 50
    lines = [line for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert len(lines) == 50  # no interleaved garbage, no duplicates lost


def test_torn_tail_is_truncated_not_poisoned(tmp_path):
    """A partial last line (writer crashed mid-row) must not poison readers."""
    path = tmp_path / "t.jsonl"
    store = JsonlStore(path)
    store.put({"id": "good", "v": 1})
    with path.open("a", encoding="utf-8") as fh:
        fh.write('{"id": "half", "v": 2')  # torn: no newline, no closing brace
    fresh = JsonlStore(path)
    fresh.put({"id": "after", "v": 3})  # triggers torn-tail cleanup on write
    rows = {r["id"] for r in JsonlStore(path).all()}
    assert rows == {"good", "after"}  # torn row dropped, good rows intact


def test_delete_survives_concurrent_appends(tmp_path):
    """Rewriting after delete must not clobber rows appended by the peer."""
    path = tmp_path / "t.jsonl"
    a, b = JsonlStore(path), JsonlStore(path)
    a.put({"id": "keep"})
    a.put({"id": "gone"})
    b.get("keep")
    a.delete("gone")  # full rewrite of a's view
    b.put({"id": "other"})  # appended after a rewrote
    rows = {r["id"] for r in JsonlStore(path).all()}
    assert rows == {"keep", "other"}


def test_worker_reclaims_zombie_with_dead_owner(platform):
    """Jobs left 'running' by a dead worker are re-queued at startup (S-4)."""
    from veriforge.worker import JobWorker

    dead = _dead_pid()
    platform.job_store.put({
        "id": "job_zombie", "kind": "source_sync", "status": "running",
        "claimed_by": dead, "updated_at": "2026-01-01T00:00:00+00:00",
    })
    reclaimed = JobWorker(platform).reclaim_zombies()
    row = platform.job_store.get("job_zombie")
    assert reclaimed == 1
    assert row["status"] == "queued" and row["claimed_by"] is None


def test_worker_leaves_live_owner_running(platform):
    """A running row owned by a live pid must never be re-queued."""
    from veriforge.worker import JobWorker

    platform.job_store.put({
        "id": "job_live", "kind": "source_sync", "status": "running",
        "claimed_by": os.getpid(),
    })
    assert JobWorker(platform).reclaim_zombies() == 0
    assert platform.job_store.get("job_live")["status"] == "running"


def test_worker_graces_ownerless_recent_rows(platform):
    """API job rows (no claimed_by) are owned by the API process; fresh ones get grace."""
    from datetime import UTC, datetime

    from veriforge.worker import JobWorker

    platform.job_store.put({
        "id": "job_api", "kind": "evaluation", "status": "running", "claimed_by": None,
        "updated_at": datetime.now(UTC).isoformat(),
    })
    assert JobWorker(platform).reclaim_zombies() == 0


def test_claim_clears_marker_left_by_crashed_worker(platform):
    """An O_EXCL marker left behind by a dead worker must not block re-claim."""
    from veriforge.worker import JobWorker

    worker = JobWorker(platform)
    dead = _dead_pid()
    row = {"id": "job_stale", "kind": "unknown", "status": "queued"}
    platform.job_store.put(row)
    marker = worker._marker_path("job_stale")  # noqa: SLF001
    marker.write_text(str(dead), encoding="utf-8")
    assert worker._claim(platform.job_store.get("job_stale")) is True
    claimed = platform.job_store.get("job_stale")
    assert claimed["status"] == "running" and claimed["claimed_by"] == os.getpid()
    worker._unclaim(claimed)
    assert not marker.exists()
