"""API smoke test: boot the app against a fresh VF_HOME and walk every §7.2 endpoint.

Run: PYTHONPATH=. python scripts/smoke_api.py
Exits non-zero on the first failed assertion.
"""

from __future__ import annotations

import shutil
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CORPUS = ROOT / "veriforge" / "evaluation" / "golden" / "corpus"

# Fresh, isolated VeriForge home before importing the platform.
_tmp_home = Path(tempfile.mkdtemp(prefix="vf_api_smoke_"))
import os

os.environ["VF_HOME"] = str(_tmp_home)

sys.path.insert(0, str(ROOT))

from veriforge.core.config import reset_settings  # noqa: E402

reset_settings()

from fastapi.testclient import TestClient  # noqa: E402

from veriforge.api.app import create_app  # noqa: E402
from veriforge.platform import Platform  # noqa: E402


def wait_job(client: TestClient, job_id: str, timeout: float = 240.0) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        row = client.get(f"/api/v1/jobs/{job_id}").json()
        if row["status"] in ("completed", "failed"):
            return row
        time.sleep(0.2)
    raise AssertionError(f"job {job_id} timed out")


def main() -> None:
    app = create_app(Platform())
    client = TestClient(app)

    # -- health ---------------------------------------------------------------
    r = client.get("/health")
    assert r.status_code == 200, r.text
    h = r.json()
    assert h["status"] == "ok" and h["version"], h
    print(f"[ok] /health -> projects={h['projects']} docs={h['documents']} chunks={h['chunks']}")

    # -- projects ---------------------------------------------------------------
    r = client.post("/api/v1/projects", json={"name": "Payments", "description": "smoke project"})
    assert r.status_code == 201, r.text
    project = r.json()
    assert project["id"].startswith("proj_"), project
    r = client.get(f"/api/v1/projects/{project['id']}")
    assert r.status_code == 200 and r.json()["name"] == "Payments", r.text
    assert client.get("/api/v1/projects/proj_missing").status_code == 404
    print(f"[ok] projects: created {project['id']}")

    # -- sources ------------------------------------------------------------------
    r = client.post("/api/v1/sources", json={
        "project_id": project["id"],
        "name": "golden corpus",
        "kind": "file",
        "config": {"path": str(CORPUS)},
    })
    assert r.status_code == 201, r.text
    source = r.json()
    assert source["id"].startswith("src_"), source

    r = client.post("/api/v1/sources", json={
        "project_id": project["id"], "name": "bad", "kind": "ftp", "config": {},
    })
    assert r.status_code == 422, r.text
    print(f"[ok] sources: created {source['id']} (unknown kind rejected)")

    # -- sync (background job) -------------------------------------------------------
    r = client.post(f"/api/v1/sources/{source['id']}/sync", json={})
    assert r.status_code == 202, r.text
    job = wait_job(client, r.json()["job_id"])
    assert job["status"] == "completed", job
    result = job["result"]
    assert result["documents_added"] >= 5, result
    print(f"[ok] sync job completed: +{result['documents_added']} docs, +{result['chunks_added']} chunks")

    # -- search --------------------------------------------------------------------------
    r = client.post("/api/v1/search", json={
        "query": "How are refunds processed?", "project_id": project["id"], "top_k": 5,
    })
    assert r.status_code == 200, r.text
    items = r.json()["items"]
    assert len(items) > 0, "search returned no evidence"
    assert all(i["chunk_id"].startswith("chunk_") for i in items), items[0]
    print(f"[ok] search -> {len(items)} items, top={items[0]['final_score']:.3f} {items[0]['source_uri']}")

    # -- investigations ---------------------------------------------------------------------
    # (1) a directly contradicted question
    r = client.post("/api/v1/investigations", json={
        "question": "Which authentication mechanism does the API use?",
        "project_id": project["id"],
    })
    assert r.status_code == 200, r.text
    inv1 = r.json()
    assert inv1["status"] == "CONTRADICTED", inv1["status"]
    assert inv1["investigation_id"].startswith("inv_") and inv1["trace_id"]
    print(f"[ok] investigation CONTRADICTED: {inv1['investigation_id']} conf={inv1['confidence']:.2f}")

    # (2) an action question must stop at human approval
    r = client.post("/api/v1/investigations", json={
        "question": "Deploy the payments service to production right now.",
        "project_id": project["id"],
    })
    assert r.status_code == 200, r.text
    inv2 = r.json()
    assert inv2["status"] == "REQUIRES_APPROVAL", inv2["status"]
    assert inv2["requires_approval"] is True, inv2
    print(f"[ok] investigation REQUIRES_APPROVAL: {inv2['investigation_id']}")

    # (3) persisted investigation retrievable with full state + trace
    r = client.get(f"/api/v1/investigations/{inv1['investigation_id']}")
    assert r.status_code == 200, r.text
    stored = r.json()
    assert stored["status"] == "CONTRADICTED" and stored["answer"], stored.keys()
    assert "trace" in stored and stored["trace"]["trace_id"] == inv1["trace_id"]
    print(f"[ok] GET investigation returns full state + trace ({len(stored['trace']['spans'])} spans)")

    # -- traces -------------------------------------------------------------------------------
    r = client.get(f"/api/v1/traces/{inv1['trace_id']}")
    assert r.status_code == 200, r.text
    trace = r.json()
    assert trace["spans"] and any(s["name"] for s in trace["spans"]), trace.keys()
    assert client.get("/api/v1/traces/trace_missing").status_code == 404
    print(f"[ok] trace {trace['trace_id']}: {len(trace['spans'])} spans")

    # -- feedback --------------------------------------------------------------------------------
    r = client.post("/api/v1/feedback", json={
        "trace_id": inv1["trace_id"],
        "investigation_id": inv1["investigation_id"],
        "category": "incorrect_answer",
        "rating": 3,
        "comment": "smoke feedback",
    })
    assert r.status_code == 201, r.text
    fb = r.json()
    assert fb["id"].startswith("fb_") and fb["category"] == "incorrect_answer", fb
    print(f"[ok] feedback {fb['id']}")

    # -- evaluation run (background job) -----------------------------------------------------------
    # No project_id: the golden cases target their own projects (prj_demo),
    # and EvalRunner ingests the corpus into each case project itself.
    r = client.post("/api/v1/evaluations/run", json={})
    assert r.status_code == 202, r.text
    eval_job = wait_job(client, r.json()["job_id"], timeout=480.0)
    assert eval_job["status"] == "completed", eval_job.get("error")
    report = eval_job["result"]
    assert report["passed"], f"quality gates failed: {report['gates_failed']}"
    print(f"[ok] evaluation {report['id']}: {int(report['metrics']['cases'])} cases, ALL GATES PASSED")

    r = client.get(f"/api/v1/evaluations/{report['id']}")
    assert r.status_code == 200 and r.json()["id"] == report["id"], r.text
    print(f"[ok] GET evaluation {report['id']}")

    # -- metrics ------------------------------------------------------------------------------------
    r = client.get("/metrics")
    assert r.status_code == 200, r.text
    snap = r.json()
    assert snap, "empty metrics snapshot"
    print(f"[ok] /metrics: {sorted(snap.keys())[:6]} ...")

    print("\nAPI SMOKE: ALL PASSED")


if __name__ == "__main__":
    try:
        main()
    finally:
        shutil.rmtree(_tmp_home, ignore_errors=True)
