"""Structure-aware chunking with parent-child links (spec §7.4).

Small, focused child chunks carry the exact text for retrieval precision;
each points at a larger parent chunk for context expansion.
"""

from __future__ import annotations

import re

from veriforge.ingestion.parsers import ParsedDocument, ParsedSection

DEFAULT_MAX_CHARS = 900
DEFAULT_OVERLAP = 120
PARENT_TARGET_CHARS = 2400


def _split_long(text: str, max_chars: int, overlap: int) -> list[str]:
    """Split an overlong block on paragraph/sentence boundaries."""
    if len(text) <= max_chars:
        return [text]
    parts = re.split(r"\n\s*\n", text)
    out: list[str] = []
    current = ""
    for part in parts:
        if len(current) + len(part) + 2 <= max_chars:
            current = f"{current}\n\n{part}" if current else part
        else:
            if current:
                out.append(current)
            # Oversized single paragraph: hard split with overlap.
            while len(part) > max_chars:
                out.append(part[:max_chars])
                part = part[max_chars - overlap :]
            current = part
    if current:
        out.append(current)
    return [p for p in out if p.strip()]


def chunk_document(
    doc: ParsedDocument,
    *,
    document_id: str,
    project_id: str,
    source_uri: str,
    version: str | None = None,
    updated_at=None,
    created_at=None,
    access_scope: str = "project",
    max_chars: int = DEFAULT_MAX_CHARS,
    overlap: int = DEFAULT_OVERLAP,
    extra_metadata: dict | None = None,
) -> list:
    """Produce Chunk objects (child + parent) for one parsed document."""
    from veriforge.core.ids import content_id
    from veriforge.core.schema import Chunk

    chunks: list[Chunk] = []

    def make(text: str, section_path: list[str], parent: str | None, line_start=None, line_end=None) -> Chunk:
        key = f"{document_id}|{'/'.join(section_path)}|{text[:64]}"
        return Chunk(
            chunk_id=content_id("chunk", key),
            document_id=document_id,
            project_id=project_id,
            text=text,
            section_path=section_path,
            source_uri=source_uri,
            line_start=line_start,
            line_end=line_end,
            version=version,
            created_at=created_at,
            updated_at=updated_at,
            access_scope=access_scope,
            parent_chunk_id=parent,
            metadata=dict(extra_metadata or {}),
        )

    for section in doc.sections:
        if not section.text.strip():
            continue
        path = ([doc.title] if doc.title != "untitled" else []) + section.section_path
        sub_blocks = _split_long(section.text, max_chars, overlap)

        if len(sub_blocks) == 1:
            chunks.append(make(sub_blocks[0], path, None, section.line_start, section.line_end))
            continue

        # One parent chunk per section holds the full context; children are
        # the focused retrieval units pointing back at it.
        parent = make("\n\n".join(sub_blocks), path, None, section.line_start, section.line_end)
        parent.metadata["is_parent_chunk"] = True
        chunks.append(parent)
        for piece in sub_blocks:
            child = make(piece, path, parent.chunk_id, section.line_start, section.line_end)
            child.metadata["is_child_chunk"] = True
            chunks.append(child)

    return chunks


def chunk_section(section: ParsedSection, **kwargs) -> list:
    doc = ParsedDocument(title=kwargs.pop("title", "untitled"), sections=[section])
    return chunk_document(doc, **kwargs)
