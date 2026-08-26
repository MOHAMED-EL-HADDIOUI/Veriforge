"""Investigation result cache (AI-9, part 2).

Mutating/action investigations never hit the cache; read-only questions may
be served from prior verified results when — and only when — the corpus, the
model config, and the question are all unchanged. The cache is an
optimisation for repeated questions against a stable corpus; disabling it
(``VF_INVESTIGATION_CACHE`` unset/false, the default) reproduces
investigations fresh, which keeps the mock provider's deterministic
byte-for-byte behavior trivially verifiable.

Cache keys mix four ingredients (a cache-aware key):

* the normalized question text,
* the project id,
* a fingerprint of the model gateway config (provider + model ids) — a
  model swap must invalidate answers, and
* a corpus fingerprint — the sorted content hashes of the project's
  documents — so any ingest/update/delete that changes a document content
  hash evicts stale answers automatically.

Results that required approval (REQUIRES_APPROVAL) are never cached: an
approval decision is bound to the specific run and its fresh trace (S-2/AI-9).
"""

from __future__ import annotations

import hashlib
import logging
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from veriforge.agents.graph import InvestigationResult
from veriforge.core.config import Settings
from veriforge.core.store import JsonlStore

logger = logging.getLogger(__name__)


def corpus_fingerprint(documents: list[dict[str, Any]] | list[Any]) -> str:
    """Fingerprint a corpus state from its documents' content hashes.

    Any change to any document's ``content_hash`` (add, edit, delete —
    ingestion is content-hash keyed, S-7) produces a new fingerprint, which
    evicts every cached answer computed against the old corpus.
    """
    hashes = sorted(
        (doc.get("content_hash") if isinstance(doc, dict) else getattr(doc, "content_hash", "")) or ""
        for doc in documents
    )
    return hashlib.sha256("|".join(hashes).encode()).hexdigest()[:32]


def gateway_fingerprint(settings: Settings) -> str:
    """Fingerprint of every config that can change a verified result.

    Covers the gateway (provider, models), per-request budget, retrieval
    behaviour (mode/top_k/rerank/graph expansion/freshness), quality
    thresholds that decide statuses, and security toggles that shape the
    output (redaction/injection scan). Any swap invalidates cached answers —
    a threshold change must never serve stale verdicts.
    """
    g, b, r = settings.gateway, settings.budget, settings.retrieval
    q, s = settings.quality, settings.security
    parts = [
        g.provider, g.fast_model, g.strong_model, g.embedding_model,
        str(b.max_model_calls), str(b.max_total_tokens),
        f"{b.max_latency_seconds}", f"{b.max_estimated_cost_usd}",
        r.mode, str(r.top_k), str(r.rerank), str(r.graph_expansion),
        f"{r.freshness_halflife_days}",
        f"{q.confidence_threshold}", f"{q.support_threshold}",
        str(s.pii_redaction), str(s.injection_scan),
    ]
    return hashlib.sha256(":".join(parts).encode()).hexdigest()[:16]


def cache_key(
    question: str,
    project_id: str,
    gateway_fp: str,
    corpus_fp: str,
) -> str:
    """Deterministic key for one (question, project, model, corpus) tuple."""
    normalized = " ".join(question.lower().split())
    raw = f"{normalized}\x00{project_id}\x00{gateway_fp}\x00{corpus_fp}"
    return hashlib.sha256(raw.encode()).hexdigest()


class InvestigationCache:
    """JSONL-backed result cache, keyed by the cache-aware key above."""

    def __init__(self, path: Path, enabled: bool = False) -> None:
        self.enabled = enabled
        self._store = JsonlStore(path)

    # -- read --------------------------------------------------------------------------
    def get(self, key: str, corpus_fp: str, gateway_fp: str) -> InvestigationResult | None:
        """Return the cached result iff key, corpus, and gateway fingerprints match."""
        if not self.enabled:
            return None
        row = self._store.get(key)
        if row is None:
            return None
        if row.get("corpus_fingerprint") != corpus_fp or row.get("gateway_fingerprint") != gateway_fp:
            logger.info("cache entry %s stale (corpus/gateway changed); ignoring", key[:12])
            return None
        try:
            result = InvestigationResult.model_validate(row.get("result", {}))
        except Exception:  # noqa: BLE001 - a malformed cache entry is a miss, never a crash
            logger.warning("ignoring malformed cache entry %s", key[:12])
            return None
        return result

    # -- write -------------------------------------------------------------------------
    def put(self, key: str, result: InvestigationResult, corpus_fp: str, gateway_fp: str) -> None:
        if not self.enabled:
            return
        if result.requires_approval or result.status in ("REQUIRES_APPROVAL",):
            return  # approval-bound runs are never cached
        self._store.put({
            "id": key,
            "investigation_id": result.investigation_id,
            "project_id": result.project_id,
            "created_at": _now(),
            "corpus_fingerprint": corpus_fp,
            "gateway_fingerprint": gateway_fp,
            "status": result.status,
            "result": result.model_dump(mode="json"),
        })

    def stats(self) -> dict[str, Any]:
        rows = self._store.all()
        return {
            "enabled": self.enabled,
            "entries": len(rows),
            "by_status": _count_by(rows, "status"),
        }


def _count_by(rows: list[dict[str, Any]], field: str) -> dict[str, int]:
    counts: dict[str, int] = {}
    for row in rows:
        key = str(row.get(field, "unknown"))
        counts[key] = counts.get(key, 0) + 1
    return counts


def _now() -> str:
    return datetime.now(UTC).isoformat()
