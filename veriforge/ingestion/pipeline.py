"""Ingestion pipeline: fetch -> fingerprint -> parse -> chunk -> index -> graph.

Idempotent by content hash: re-ingesting an unchanged source is a no-op,
changed content re-indexes. Every ingested chunk also feeds the evidence
graph extractor so entities/relationships carry provenance.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from veriforge.core.ids import content_id
from veriforge.core.schema import CanonicalDocument, SourceLocation, utcnow
from veriforge.graph.extraction import extract_from_chunks
from veriforge.ingestion.chunkers import chunk_document
from veriforge.ingestion.connectors import FetchedItem, make_connector
from veriforge.ingestion.parsers import ParsedDocument, parse_markdown, parse_openapi, parse_pdf, parse_text
from veriforge.platform import Platform


@dataclass
class IngestReport:
    source_uri: str = ""
    documents_added: int = 0
    documents_skipped: int = 0
    chunks_added: int = 0
    entities_added: int = 0
    relationships_added: int = 0
    errors: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "source_uri": self.source_uri,
            "documents_added": self.documents_added,
            "documents_skipped": self.documents_skipped,
            "chunks_added": self.chunks_added,
            "entities_added": self.entities_added,
            "relationships_added": self.relationships_added,
            "errors": self.errors,
        }


def _parse(item: FetchedItem) -> ParsedDocument:
    mime = item.mime_type.lower()
    if isinstance(item.content, bytes):
        return parse_pdf(item.content, title=item.title)
    if "markdown" in mime or item.title.lower().endswith((".md", ".markdown")):
        return parse_markdown(item.content, title=item.title)
    if "openapi" in mime or "swagger" in mime:
        return parse_openapi(item.content, title=item.title)
    return parse_text(item.content, title=item.title)


def _parse_updated(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


# Optional first-line temporal marker: ``<!-- updated_at: 2025-03-10 -->``
# (``# updated_at:`` also accepted for non-HTML formats). It gives source
# documents a deterministic last-updated time instead of the ingestion
# timestamp, which temporal contradiction detection relies on.
_UPDATED_MARKER = re.compile(r"^\s*(?:<!--|#)\s*updated_at:\s*([0-9T:+.\- ]+?)\s*(?:-->)?\s*$")


def _marker_date(text: str) -> str | None:
    first = text.splitlines()[0] if text else ""
    match = _UPDATED_MARKER.match(first)
    return match.group(1).strip() if match else None


class IngestionPipeline:
    def __init__(self, platform: Platform) -> None:
        self.platform = platform

    # -- public API -----------------------------------------------------------
    def ingest_source(self, kind: str, config: dict[str, Any], project_id: str, source_id: str | None = None) -> IngestReport:
        """Fetch everything a connector yields and ingest it."""
        report = IngestReport(source_uri=config.get("path") or config.get("url") or config.get("location") or config.get("repo", ""))
        try:
            connector = make_connector(kind, config)
            items = connector.fetch()
        except Exception as exc:  # noqa: BLE001 - connector failures are reported, not raised
            report.errors.append(str(exc))
            return report
        for item in items:
            self._ingest_item(item, project_id, source_id, report)
        return report

    def ingest_item(self, item: FetchedItem, project_id: str, source_id: str | None = None) -> IngestReport:
        report = IngestReport(source_uri=item.uri)
        self._ingest_item(item, project_id, source_id, report)
        return report

    def ingest_text(self, text: str, title: str, project_id: str, source_type: str = "text") -> IngestReport:
        item = FetchedItem(uri=f"text://{title}", title=title, content=text, mime_type="text/plain", source_type=source_type)
        return self.ingest_item(item, project_id)

    # -- internals ------------------------------------------------------------
    def _ingest_item(self, item: FetchedItem, project_id: str, source_id: str | None, report: IngestReport) -> None:
        settings = self.platform.settings
        raw_text = item.content.decode("utf-8", errors="replace") if isinstance(item.content, bytes) else item.content
        # §17.5 size guard: oversized documents are rejected, not truncated.
        byte_size = len(raw_text.encode("utf-8"))
        if byte_size > settings.ingestion.max_document_bytes:
            report.errors.append(
                f"document too large: {byte_size} bytes exceeds the "
                f"{settings.ingestion.max_document_bytes}-byte limit"
            )
            return
        # Identity follows the source URI within a project; the fingerprint
        # detects changes. Projects are tenant boundaries (§17.2): the same
        # canonical file served to two projects gets two document records.
        document_id = content_id("doc", f"{project_id}|{item.uri}")
        content_hash = content_id("fp", raw_text).removeprefix("fp_")

        # Idempotency: unchanged content is skipped (per project).
        existing = self.platform.document_store.get(document_id)
        if existing and existing.get("content_hash") == content_hash:
            report.documents_skipped += 1
            return

        updated_at = _parse_updated(item.updated_at) or _parse_updated(_marker_date(raw_text)) or utcnow()
        doc = CanonicalDocument(
            document_id=document_id,
            project_id=project_id,
            source_id=source_id,
            title=item.title,
            content=raw_text[:200_000],
            mime_type=item.mime_type,
            source=SourceLocation(
                source_type=item.source_type if item.source_type in (
                    "file", "url", "github_repository", "github_issue", "github_pull_request", "openapi", "pdf", "text",
                ) else "text",
                uri=item.uri,
                repository=item.metadata.get("repository"),
                commit_sha=item.metadata.get("commit_sha"),
                branch=item.metadata.get("branch"),
            ),
            version=item.metadata.get("version"),
            content_hash=content_hash,
            created_at=updated_at,
            updated_at=updated_at,
            access_scope=item.metadata.get("access_scope", "project"),
            metadata={"source_type": item.source_type, **{k: v for k, v in item.metadata.items() if k != "access_scope"}},
        )

        # Persist raw copy for audit + re-chunking.
        try:
            raw_dir = settings.raw_path / project_id
            raw_dir.mkdir(parents=True, exist_ok=True)
            (raw_dir / f"{document_id}.txt").write_text(raw_text, encoding="utf-8")
        except OSError as exc:
            report.errors.append(f"raw persist failed: {exc}")

        parsed = _parse(item)
        doc.title = parsed.title or doc.title

        # Replace prior chunks when content changed.
        if existing:
            old_id = existing["document_id"]
            for old in self.platform.chunk_store.find(lambda row: row.get("document_id") == old_id):
                self.platform.deindex_chunk(old["chunk_id"])
            if old_id != document_id:
                # Superseded by a new canonical URI: drop the stale document row.
                self.platform.document_store.delete(old_id)

        chunks = chunk_document(
            parsed,
            document_id=document_id,
            project_id=project_id,
            source_uri=item.uri,
            version=doc.version,
            created_at=doc.created_at,
            updated_at=doc.updated_at,
            access_scope=doc.access_scope,
            extra_metadata={"source_type": item.source_type, "title": doc.title},
        )
        self.platform.index_chunks(chunks)

        self.platform.document_store.put(doc.model_dump(mode="json"))
        report.documents_added += 1
        report.chunks_added += len(chunks)

        # Evidence graph extraction with mandatory provenance.
        entities, relationships = extract_from_chunks(project_id, chunks)
        if entities or relationships:
            self.platform.graph.bulk_add(entities, relationships)
            report.entities_added += len(entities)
            report.relationships_added += len(relationships)
