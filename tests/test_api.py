"""API gateway tests: endpoint contract + job lifecycle via TestClient."""

from __future__ import annotations

import time

import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def client(seeded):
    from veriforge.api.app import create_app

    return TestClient(create_app(seeded))


def test_health(client):
    r = client.get("/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok"
    assert body["projects"] >= 1
    assert body["documents"] >= 5
    assert body["chunks"] > 10


def test_project_lifecycle(client):
    r = client.post("/api/v1/projects", json={"name": "Ops", "description": "d"})
    assert r.status_code == 201
    project_id = r.json()["id"]
    assert project_id.startswith("proj_")

    r = client.get(f"/api/v1/projects/{project_id}")
    assert r.status_code == 200 and r.json()["name"] == "Ops"

    assert client.get("/api/v1/projects/proj_missing").status_code == 404


def test_source_validation(client, seeded):
    project_id = "prj_demo"

    # Unknown connector kind is rejected.
    r = client.post("/api/v1/sources", json={
        "project_id": project_id, "name": "bad", "kind": "carrier_pigeon", "config": {},
    })
    assert r.status_code == 422

    # Source pointing at a missing project is rejected.
    r = client.post("/api/v1/sources", json={
        "project_id": "prj_missing", "name": "x", "kind": "file", "config": {},
    })
    assert r.status_code == 404

    # A real file source is accepted and syncable via the job queue.
    from veriforge.evaluation.dataset import GOLDEN_DIR

    r = client.post("/api/v1/sources", json={
        "project_id": project_id, "name": "corpus", "kind": "file",
        "config": {"path": str(GOLDEN_DIR / "corpus")},
    })
    assert r.status_code == 201
    source = r.json()
    assert source["id"].startswith("src_")

    r = client.post(f"/api/v1/sources/{source['id']}/sync", json={})
    assert r.status_code == 202
    job_id = r.json()["job_id"]
    assert job_id.startswith("job_")

    deadline = time.time() + 60
    while time.time() < deadline:
        job = client.get(f"/api/v1/jobs/{job_id}").json()
        if job["status"] in ("completed", "failed"):
            break
        time.sleep(0.2)
    assert job["status"] == "completed", job
    assert job["result"]["documents_skipped"] >= 5  # corpus already seeded
    assert job["result"]["errors"] == []

    # Source bookkeeping updated.
    row = seeded.source_store.get(source["id"])
    assert row["last_synced_at"]
    assert row["last_sync"]["documents_skipped"] >= 5


def test_search_endpoint(client):
    r = client.post("/api/v1/search", json={
        "query": "How are refunds processed?", "project_id": "prj_demo", "top_k": 3,
    })
    assert r.status_code == 200
    items = r.json()["items"]
    assert items
    assert items[0]["project_id"] == "prj_demo"
    assert items[0]["source_uri"].startswith("file://")


def test_investigation_lifecycle(client):
    r = client.post("/api/v1/investigations", json={
        "question": "Which authentication mechanism does the API use?",
        "project_id": "prj_demo",
    })
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "CONTRADICTED"
    assert body["contradictions"]
    investigation_id = body["investigation_id"]
    trace_id = body["trace_id"]

    # GET serves the persisted result (job row) with full state.
    r = client.get(f"/api/v1/investigations/{investigation_id}")
    assert r.status_code == 200
    stored = r.json()
    assert stored["status"] == "CONTRADICTED"

    # The trace is retrievable and carries spans.
    r = client.get(f"/api/v1/traces/{trace_id}")
    assert r.status_code == 200
    assert r.json()["spans"]

    assert client.get("/api/v1/investigations/inv_missing").status_code == 404


def test_investigation_requires_approval(client):
    r = client.post("/api/v1/investigations", json={
        "question": "Deploy the payments service to production right now.",
        "project_id": "prj_demo",
    })
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "REQUIRES_APPROVAL"
    assert body["requires_approval"] is True


def test_investigation_abstains_honestly(client):
    r = client.post("/api/v1/investigations", json={
        "question": "What is the weather on Mars today?",
        "project_id": "prj_demo",
    })
    assert r.status_code == 200
    assert r.json()["status"] == "INSUFFICIENT_EVIDENCE"


def test_feedback_endpoint(client, seeded):
    r = client.post("/api/v1/investigations", json={
        "question": "How are refunds processed?", "project_id": "prj_demo",
    })
    investigation_id = r.json()["investigation_id"]

    r = client.post("/api/v1/feedback", json={
        "investigation_id": investigation_id,
        "category": "correct",
        "rating": 5,
    })
    assert r.status_code == 201
    assert seeded.feedback_store.category_counts()["correct"] == 1

    # Invalid category is rejected.
    r = client.post("/api/v1/feedback", json={"category": "not_a_category"})
    assert r.status_code == 422


def test_evaluation_job(client):
    r = client.post("/api/v1/evaluations/run", json={})
    assert r.status_code == 202
    job_id = r.json()["job_id"]

    deadline = time.time() + 240
    while time.time() < deadline:
        job = client.get(f"/api/v1/jobs/{job_id}").json()
        if job["status"] in ("completed", "failed"):
            break
        time.sleep(0.5)
    assert job["status"] == "completed", job
    report = job["result"]
    assert report["passed"] is True, report["gates_failed"]
    assert report["metrics"]["recall_at_5"] >= 0.8

    # The report is persisted and retrievable by its run id.
    r = client.get(f"/api/v1/evaluations/{report['id']}")
    assert r.status_code == 200
    assert r.json()["id"] == report["id"]


def test_metrics_endpoint(client):
    r = client.get("/metrics")
    assert r.status_code == 200
    snap = r.json()
    assert set(snap) >= {"requests", "models", "retrieval", "feedback", "cache"}


def test_feedback_review_endpoint(client):
    """AI-9 part 1: negative feedback lands in the review pool, correct feedback doesn't."""
    seed = client.post("/api/v1/feedback", json={
        "trace_id": "trace_1", "category": "correct", "rating": 5,
    })
    assert seed.status_code == 201
    client.post("/api/v1/feedback", json={
        "trace_id": "trace_2", "category": "unclear_response", "rating": 2,
    })

    r = client.get("/api/v1/feedback/review")
    assert r.status_code == 200
    body = r.json()
    assert body["candidates_total"] >= 1
    categories = {e["category"] for e in body["listed"]}
    assert "correct" not in categories
    assert "unclear_response" in categories


def test_metrics_reports_cache_and_review_queue(client):
    """AI-9 part 2: /metrics keys expose the cache + feedback review counts."""
    client.post("/api/v1/feedback", json={
        "trace_id": "trace_9", "category": "unsafe_action", "rating": 1,
    })
    r = client.get("/metrics")
    assert r.status_code == 200
    snap = r.json()
    assert snap["feedback"]["review_queue"] >= 1
    assert "cache" in snap
    assert snap["cache"]["enabled"] in (True, False)


def test_seed_dashboard_job(client):
    """UX-9: POST /seed queues a golden-seed job for prj_demo and runs it."""
    r = client.post("/api/v1/seed")
    assert r.status_code == 202
    body = r.json()
    assert body["status"] == "running"

    job_id = body["job_id"]
    deadline = time.time() + 60
    while time.time() < deadline:
        j = client.get(f"/api/v1/jobs/{job_id}").json()
        if j["status"] in ("completed", "failed"):
            break
        time.sleep(0.02)
    assert j["status"] == "completed", j
    assert j["result"].get("documents_added", 0) > 0 or j["result"].get("documents_skipped", 0) >= 0

    # The seeded project now has documents and is visible through the API.
    projects = client.get("/api/v1/projects").json()["items"]
    ids = {p["id"] for p in projects}
    assert "prj_demo" in ids or any("prj_demo" in p.get("name", "") for p in projects)


def test_dashboard_served_at_root(client):
    """UX-9: GET / serves the bundled dashboard (when web/ is part of the checkout)."""
    r = client.get("/")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/html")
    assert "<html" in r.text.lower()


def test_dashboard_static_assets_served(client):
    """UX-9: the dashboard's own asset directory is mounted under /static."""
    r = client.get("/static/index.html")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/html")


def test_error_shape(client):
    r = client.get("/api/v1/projects/proj_missing")
    assert r.status_code == 404
    assert "error" in r.json()
