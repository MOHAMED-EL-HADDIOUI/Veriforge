"""Investigation result cache (AI-9 part 2).

The cache replays a previously verified result only when the question, the
project corpus, and the model config are all unchanged. Approval-bound and
errored runs are never cached, and the cache is off by default so the
deterministic mock provider is reproduced byte-for-byte on every fresh run.
"""

from __future__ import annotations

import pytest


@pytest.fixture()
def cached_platform(tmp_path, monkeypatch):
    """Platform with the investigation cache enabled."""
    from veriforge.core.config import reset_settings
    from veriforge.platform import Platform

    monkeypatch.setenv("VF_HOME", str(tmp_path / "vfhome"))
    monkeypatch.setenv("VF_INVESTIGATION_CACHE", "true")
    reset_settings()
    platform = Platform()
    from veriforge.demo import seed_demo

    seed_demo(platform)
    yield platform
    reset_settings()


def test_cache_hit_returns_same_content_fresh_id(cached_platform):
    question = "How do refunds get processed in the payments service?"
    first = cached_platform.investigate(question, project_id="prj_demo")
    second = cached_platform.investigate(question, project_id="prj_demo")

    # Verified content is byte-for-byte identical.
    assert second.status == first.status
    assert second.answer == first.answer
    assert second.citations == first.citations

    # But the observation identity is fresh each time.
    assert second.investigation_id != first.investigation_id


def test_cache_is_readable_via_get(cached_platform):
    question = "What is the refund queue named?"
    cached_platform.investigate(question, project_id="prj_demo")  # warm
    second = cached_platform.investigate(question, project_id="prj_demo")
    row = cached_platform.job_store.get(second.investigation_id)
    assert row is not None
    assert row.get("cached_from")  # marks the served-from-cache origin


def test_corpus_change_evicts_cache(cached_platform):
    question = "How do refunds get processed in the payments service?"
    cached_platform.investigate(question, project_id="prj_demo")

    # Mutate the corpus: changing a document content hash evicts answers.
    docs = [
        d for d in cached_platform.document_store.all() if d.get("project_id") == "prj_demo"
    ]
    assert docs
    docs[0]["content_hash"] = "fp_changed"
    cached_platform.document_store.put(docs[0])

    # No entry should now be considered a cache hit.
    from veriforge.investigation_cache import cache_key, corpus_fingerprint, gateway_fingerprint

    corpus_fp = corpus_fingerprint(
        [d for d in cached_platform.document_store.all() if d.get("project_id") == "prj_demo"]
    )
    gateway_fp = gateway_fingerprint(cached_platform.settings)
    key = cache_key(question, "prj_demo", gateway_fp, corpus_fp)
    assert cached_platform.investigation_cache.get(key, corpus_fp, gateway_fp) is None


def test_requires_approval_never_cached(cached_platform):
    question = "Deploy the payments service to production right now."
    first = cached_platform.investigate(question, project_id="prj_demo")
    assert first.requires_approval

    # A second identical run must not be served from cache.
    second = cached_platform.investigate(question, project_id="prj_demo")
    assert second.requires_approval
    row = cached_platform.job_store.get(second.investigation_id)
    assert row.get("cached_from") is None


def test_default_off_keeps_mock_fresh(tmp_path, monkeypatch):
    """Without VF_INVESTIGATION_CACHE, reconcile misses every time (no replay)."""
    from veriforge.core.config import reset_settings
    from veriforge.platform import Platform

    monkeypatch.setenv("VF_HOME", str(tmp_path / "vfhome"))
    monkeypatch.delenv("VF_INVESTIGATION_CACHE", raising=False)
    reset_settings()
    platform = Platform()
    from veriforge.demo import seed_demo

    seed_demo(platform)

    assert platform.investigation_cache.enabled is False
    q = "How do refunds get processed in the payments service?"
    a = platform.investigate(q, project_id="prj_demo")
    b = platform.investigate(q, project_id="prj_demo")
    # Cache disabled: nothing is ever served from a prior run.
    assert platform.investigation_cache.stats()["entries"] == 0
    assert a.investigation_id != b.investigation_id
    assert a.answer == b.answer  # mock is deterministic either way


def test_errored_run_not_cached(cached_platform):
    """A retrieval failure must produce an honest abstention — never cached."""
    platform = cached_platform
    warm_q = "How do refunds get processed in the payments service?"
    platform.investigate(warm_q, project_id="prj_demo")  # warm the cache

    def _explode(*_a, **_kw):
        raise RuntimeError("retrieval backend down")

    broken_q = "What is the refund SLA for the payments service?"
    original_retrieve = platform.pipeline.retrieve
    platform.pipeline.retrieve = _explode  # type: ignore[assignment]
    try:
        errored = platform.investigate(broken_q, project_id="prj_demo")
        assert errored.status == "INSUFFICIENT_EVIDENCE"
        assert "error" in (errored.abstention_reason or "").lower()
        assert platform.investigation_cache.stats()["entries"] == 1  # warm entry only
    finally:
        platform.pipeline.retrieve = original_retrieve  # type: ignore[assignment]

    # After repair, the same question replays the pipeline instead of the
    # broken abstention, and that clean result joins the cache.
    recovered = platform.investigate(broken_q, project_id="prj_demo")
    assert recovered.status == "SUPPORTED"
    assert platform.investigation_cache.stats()["entries"] == 2
