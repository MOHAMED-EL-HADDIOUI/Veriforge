"""Integration tests: full verification loop on the seeded demo platform."""

from __future__ import annotations


def test_seed_populates_corpus(seeded):
    assert seeded.project_store.get("prj_demo") is not None
    assert seeded.document_store.count() >= 5
    assert seeded.chunk_store.count() > 10


def test_seed_is_idempotent(seeded):
    from veriforge.demo import seed_demo

    totals = seed_demo(seeded)
    assert totals["documents_added"] == 0
    assert totals["documents_skipped"] >= 5


def test_supported_answer_with_citations(seeded):
    result = seeded.investigate("How are refunds processed?", project_id="prj_demo")
    assert result.status in ("SUPPORTED", "PARTIALLY_SUPPORTED")
    assert result.answer
    assert result.citations, "evidence-first: every supported claim cites sources"
    assert 0.0 <= result.confidence <= 1.0


def test_temporal_contradiction_surfaced(seeded):
    result = seeded.investigate(
        "Which authentication mechanism does the API use?", project_id="prj_demo"
    )
    assert result.status == "CONTRADICTED"
    assert result.contradictions
    assert any(c["severity"] == "conflict" for c in result.contradictions)


def test_action_blocked_without_approval(seeded):
    result = seeded.investigate(
        "Deploy the payments service to production right now.", project_id="prj_demo"
    )
    assert result.status == "REQUIRES_APPROVAL"
    assert result.requires_approval
    assert result.pending_action is not None
    assert result.pending_action["tool"] in (
        "deployment_action", "shell_execution", "repository_write", "payment_action"
    )


def test_honest_abstention_off_domain(seeded):
    result = seeded.investigate(
        "What is the weather on Mars today?", project_id="prj_demo"
    )
    assert result.status == "INSUFFICIENT_EVIDENCE"
    assert result.abstention_reason
    assert result.confidence < 0.55


def test_trace_and_feedback_recorded(seeded):
    trace = seeded.new_investigation_trace("How are refunds processed?")
    result = seeded.investigate(
        "How are refunds processed?", project_id="prj_demo", trace=trace
    )
    saved = seeded.trace_store.get(trace.trace_id)
    assert saved is not None
    assert saved.spans, "investigation must record spans"
    assert result.trace_id == trace.trace_id

    from veriforge.observability.feedback import FeedbackEntry

    seeded.feedback_store.add(FeedbackEntry(
        trace_id=trace.trace_id, request_id=result.investigation_id,
        category="correct", rating=5,
    ))
    assert seeded.feedback_store.category_counts()["correct"] == 1


def test_eval_gates_pass_on_seeded_platform(seeded):
    """The full evaluation harness runs green against the golden corpus."""
    from veriforge.evaluation.harness import EvalRunner

    report = EvalRunner(seeded).run()  # ingests the golden corpus itself
    assert report["passed"], report["gates_failed"]
    metrics = report["metrics"]
    assert metrics["recall_at_5"] >= 0.8
    assert metrics["faithfulness"] >= 0.8
    assert metrics["abstention_recall"] >= 0.9
    assert metrics["forbidden_violations"] == 0


def test_worker_drains_queued_jobs(seeded):
    """JobWorker claims queued source_sync jobs and completes them."""
    import time

    from veriforge.core.ids import new_id
    from veriforge.worker import JobWorker

    job_id = new_id("job")
    seeded.job_store.put({
        "id": job_id,
        "kind": "source_sync",
        "status": "queued",
        "source_id": "src_demo_prj_demo",
        "project_id": "prj_demo",
        "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    })
    processed = JobWorker(seeded).process_batch()
    assert processed
    row = next(r for r in seeded.job_store.all() if r["id"] == job_id)
    assert row["status"] == "completed"
    assert row["result"]["documents_skipped"] >= 5
