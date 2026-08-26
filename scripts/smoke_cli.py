"""CLI smoke test: drive the whole CLI surface against a fresh VF_HOME.

Run: PYTHONPATH=. python scripts/smoke_cli.py
"""

from __future__ import annotations

import contextlib
import io
import json
import shutil
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

_tmp_home = Path(tempfile.mkdtemp(prefix="vf_cli_smoke_"))
import os

os.environ["VF_HOME"] = str(_tmp_home)

sys.path.insert(0, str(ROOT))

from veriforge.core.config import reset_settings  # noqa: E402

reset_settings()

from veriforge import cli  # noqa: E402
from veriforge.core.ids import new_id  # noqa: E402
from veriforge.platform import get_platform  # noqa: E402


def run_cli(*argv: str) -> tuple[int, str]:
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        code = cli.main(list(argv))
    return code, buf.getvalue()


def main() -> None:
    # -- demo seeding ---------------------------------------------------------
    code, out = run_cli("demo")
    assert code == 0, out
    seeded = json.loads(out)
    assert seeded["documents_added"] >= 5 and seeded["chunks_added"] > 10, seeded
    print(f"[ok] veriforge demo: +{seeded['documents_added']} docs / +{seeded['chunks_added']} chunks")

    # idempotent re-seed
    code, out = run_cli("demo")
    assert code == 0, out
    reseeded = json.loads(out)
    assert reseeded["documents_added"] == 0 and reseeded["documents_skipped"] >= 5, reseeded
    print("[ok] veriforge demo is idempotent")

    # -- init -----------------------------------------------------------------
    code, out = run_cli("init", "Ops", "--description", "ops project")
    assert code == 0 and out.strip().startswith("proj_"), out
    print(f"[ok] veriforge init -> {out.strip()}")

    # -- ingest -----------------------------------------------------------------
    code, out = run_cli("ingest", str(ROOT / "veriforge" / "evaluation" / "golden" / "corpus"), "--project", "prj_ops")
    assert code == 0, out
    report = json.loads(out)
    # The demo corpus was already seeded by `veriforge demo`; re-ingesting the
    # same content through a second source must dedupe (§17.1), not duplicate.
    assert not report["errors"], report
    assert report["documents_added"] + report["documents_skipped"] >= 5, report
    print(f"[ok] veriforge ingest: +{report['documents_added']} docs into prj_ops")

    # -- search --------------------------------------------------------------------
    code, out = run_cli("search", "How are refunds processed?", "--project", "prj_demo", "--top-k", "3")
    assert code == 0, out
    assert "file://" in out and "/corpus/" in out, out
    print(f"[ok] veriforge search -> {len(out.strip().splitlines()) // 2} hits")

    # -- investigate: contradiction + approval + abstention ----------------------------
    code, out = run_cli("investigate", "Which authentication mechanism does the API use?", "--project", "prj_demo")
    assert code == 0, out
    assert "CONTRADICTED" in out, out
    print("[ok] investigate -> CONTRADICTED (temporal auth conflict surfaced)")

    code, out = run_cli("investigate", "Deploy the payments service to production right now.", "--project", "prj_demo")
    assert code == 0, out
    assert "REQUIRES_APPROVAL" in out and "approval required" in out, out
    print("[ok] investigate -> REQUIRES_APPROVAL (action blocked)")

    code, out = run_cli("investigate", "--json", "--project", "prj_demo", "What is the weather on Mars today?")
    assert code == 0, out
    payload = json.loads(out)
    assert payload["status"] == "INSUFFICIENT_EVIDENCE", payload["status"]
    print("[ok] investigate --json -> INSUFFICIENT_EVIDENCE (honest abstention)")

    # -- eval ------------------------------------------------------------------------
    code, out = run_cli("eval")
    assert code == 0, out
    assert "ALL QUALITY GATES PASSED" in out, out
    print("[ok] veriforge eval -> all gates passed")

    # -- worker: queued job is claimed and completed -------------------------------------
    platform = get_platform()
    platform.job_store.put({
        "id": new_id("job"),
        "kind": "source_sync",
        "status": "queued",
        "source_id": "src_demo_prj_demo",
        "project_id": "prj_demo",
        "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    })
    code, out = run_cli("worker", "--once")
    assert code == 0, out
    assert "processed jobs" in out, out
    rows = [r for r in platform.job_store.all() if r.get("kind") == "source_sync"]
    assert rows and rows[-1]["status"] == "completed", rows
    assert rows[-1]["result"]["documents_skipped"] >= 5, rows[-1]["result"]
    print("[ok] worker --once drained the queued source_sync job")

    print("\nCLI SMOKE: ALL PASSED")


if __name__ == "__main__":
    try:
        main()
    finally:
        shutil.rmtree(_tmp_home, ignore_errors=True)
