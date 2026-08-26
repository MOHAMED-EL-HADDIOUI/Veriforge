"""Demo seeding: load the golden corpus into the demo project (spec §19).

``veriforge demo`` (or ``seed_demo``) makes a fresh VeriForge home instantly
explorable: one project, the full demo corpus (docs, OpenAPI specs, issue
snapshots) ingested with deterministic temporal metadata, ready for
``veriforge search`` / ``veriforge investigate``.

The corpus is ingested through the normal file connector, so document URIs
match what a later ``source_sync`` produces — re-syncs are idempotent skips,
and ``<!-- updated_at: ... -->`` markers supply the temporal metadata.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from veriforge.evaluation.dataset import GOLDEN_DIR
from veriforge.ingestion import IngestionPipeline
from veriforge.platform import Platform

DEMO_PROJECT_ID = "prj_demo"


def seed_demo(platform: Platform, project_id: str = DEMO_PROJECT_ID) -> dict[str, Any]:
    """Create the demo project (if absent) and ingest the corpus. Idempotent."""
    if platform.project_store.get(project_id) is None:
        platform.project_store.put({
            "id": project_id,
            "name": "Demo — Payments Platform",
            "description": "Seeded from the golden corpus (docs, OpenAPI specs, issue snapshots)",
            "created_at": datetime.now(UTC).isoformat(),
            "seeded": True,
        })

    corpus_path = str(GOLDEN_DIR / "corpus")
    source_id = f"src_demo_{project_id}"
    if platform.source_store.get(source_id) is None:
        platform.source_store.put({
            "id": source_id,
            "project_id": project_id,
            "name": "golden corpus",
            "kind": "file",
            "config": {"path": corpus_path},
            "created_at": datetime.now(UTC).isoformat(),
        })

    pipeline = IngestionPipeline(platform)
    report = pipeline.ingest_source("file", {"path": corpus_path}, project_id, source_id)
    totals = report.to_dict()
    totals.update({
        "project_id": project_id,
        "documents": platform.document_store.count(),
        "chunks": platform.chunk_store.count(),
    })
    return totals
