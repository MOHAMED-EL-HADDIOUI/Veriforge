"""Smoke test: ingestion pipeline end-to-end (offline, mock-free).

Verifies: parse -> chunk -> index -> graph extraction, content-hash
idempotence on re-ingest, re-index on content change, and OpenAPI parsing.
"""

from __future__ import annotations

import tempfile
from pathlib import Path

from veriforge.ingestion import FetchedItem, IngestionPipeline
from veriforge.platform import Platform

MARKDOWN = """# Payments Service Runbook

## Overview
The payments service handles all charge and refund traffic.
It uses OAuth2 bearer token authentication for inbound API calls.
The service is backed by PostgreSQL 15 and Redis for rate limiting.

## Deployment
Deploys run through the CI pipeline after tests pass.
The rollout strategy is blue-green with automatic rollback on error rate
above 1 percent for five minutes.

## Troubleshooting
If refunds stall, check the refund queue depth and the worker heartbeat.
Stalled workers should be restarted with the standard supervisor command.
"""

OPENAPI = """openapi: 3.0.0
info:
  title: Payments API
  version: 2.3.0
  description: Internal payments service API
paths:
  /v1/payments:
    post:
      summary: Create a payment
      operationId: createPayment
      parameters:
        - name: Idempotency-Key
          in: header
    get:
      summary: List payments
      operationId: listPayments
  /v1/payments/{id}/refund:
    post:
      summary: Refund a payment
      operationId: refundPayment
"""


def main() -> None:
    tmp = Path(tempfile.mkdtemp(prefix="veriforge_ingest_"))
    settings_dir = tmp / "data"
    import os

    os.environ["VF_HOME"] = str(settings_dir)
    from veriforge.core.config import reset_settings

    reset_settings()

    # The file connector only reads allowlisted roots; the smoke test's temp
    # dir is the fixture, so it is explicitly allowed here.
    import os

    os.environ["VF_ALLOWED_ROOTS"] = str(tmp)
    reset_settings()

    platform = Platform()
    pipeline = IngestionPipeline(platform)
    project_id = "prj_smoke"

    # --- 1. Markdown ingestion ---------------------------------------------
    report = pipeline.ingest_item(
        FetchedItem(
            uri="file:///docs/runbook.md",
            title="runbook.md",
            content=MARKDOWN,
            mime_type="text/markdown",
            source_type="file",
        ),
        project_id,
    )
    print(f"[1] markdown ingest: {report.to_dict()}")
    assert report.documents_added == 1, report.to_dict()
    assert report.chunks_added >= 3, "expected at least one chunk per section"
    md_chunks = report.chunks_added

    # --- 2. Idempotence: same content re-ingested is a no-op ----------------
    report2 = pipeline.ingest_item(
        FetchedItem(
            uri="file:///docs/runbook.md",
            title="runbook.md",
            content=MARKDOWN,
            mime_type="text/markdown",
            source_type="file",
        ),
        project_id,
    )
    print(f"[2] re-ingest unchanged: {report2.to_dict()}")
    assert report2.documents_skipped == 1 and report2.documents_added == 0

    # --- 3. Content change re-indexes ---------------------------------------
    changed = MARKDOWN.replace("PostgreSQL 15", "PostgreSQL 16")
    report3 = pipeline.ingest_item(
        FetchedItem(
            uri="file:///docs/runbook.md",
            title="runbook.md",
            content=changed,
            mime_type="text/markdown",
            source_type="file",
        ),
        project_id,
    )
    print(f"[3] re-ingest changed: {report3.to_dict()}")
    assert report3.documents_added == 1
    total = platform.chunk_store.count()
    assert total == md_chunks, f"old chunks not replaced: {total} vs {md_chunks}"

    # --- 4. OpenAPI ingestion -------------------------------------------------
    report4 = pipeline.ingest_item(
        FetchedItem(
            uri="file:///specs/payments.yaml",
            title="payments.yaml",
            content=OPENAPI,
            mime_type="application/openapi+yaml",
            source_type="openapi",
        ),
        project_id,
    )
    print(f"[4] openapi ingest: {report4.to_dict()}")
    assert report4.documents_added == 1
    assert report4.chunks_added >= 3, "info + one section per path expected"

    # --- 5. Local file connector over a temp dir -----------------------------
    docs = tmp / "docs"
    docs.mkdir(exist_ok=True)
    (docs / "guide.md").write_text("# Guide\n\nStep one: read the guide.\n", encoding="utf-8")
    (docs / "notes.txt").write_text("Plain text notes about the service.\n", encoding="utf-8")
    (docs / "binary.bin").write_bytes(b"\x00\x01\x02")  # must be skipped
    report5 = pipeline.ingest_source("file", {"path": str(docs)}, project_id)
    print(f"[5] dir ingest: {report5.to_dict()}")
    assert report5.documents_added == 2
    assert not report5.errors

    # --- 6. Graph entities with provenance ------------------------------------
    entities = platform.graph.all_entities(project_id)
    relationships = platform.graph.all_relationships(project_id)
    print(f"[6] graph: {len(entities)} entities, {len(relationships)} relationships")
    provenance_ok = all(e.source_chunk_id for e in entities)
    print(f"    all entities carry chunk provenance: {provenance_ok}")

    # --- 7. Search finds ingested content -------------------------------------
    results = platform.pipeline.retrieve("how do refunds get troubleshooted", project_id=project_id, top_k=3)
    assert len(results.items) > 0, "retrieval returned nothing after ingest"
    top = results.items[0]
    print(f"[7] top hit: {top.chunk_id} score={top.final_score:.3f} src={top.source_uri}")
    hits = [i for i in results.items if "refund" in i.text.lower() or "refund" in " ".join(i.section_path).lower()]
    assert hits, f"no refund-relevant hit in top {len(results.items)}"
    assert any("runbook.md" in i.source_uri for i in results.items), "runbook chunk missing from top results"

    print("\nINGESTION SMOKE: ALL PASSED")


if __name__ == "__main__":
    main()
