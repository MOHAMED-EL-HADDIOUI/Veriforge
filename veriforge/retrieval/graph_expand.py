"""Graph-aware retrieval expansion (spec §7.5).

Uses the evidence graph to pull in chunks connected to entities mentioned in
the query or in first-pass results (multi-hop context the flat index misses).
"""

from __future__ import annotations

from veriforge.graph.models import Entity
from veriforge.graph.store import GraphStore
from veriforge.retrieval.evidence import EvidenceItem


def graph_related_chunk_ids(
    graph: GraphStore,
    query: str,
    seeds: list[EvidenceItem],
    project_id: str = "",
    max_chunks: int = 6,
) -> list[str]:
    """Return chunk ids connected to query entities or seed-evidence entities.

    Expansion follows provenance: entities/relationships record the chunks
    they were extracted from, so related graph structure points back to
    supporting chunks.
    """
    query_lower = query.lower()
    chunk_ids: list[str] = []
    seen: set[str] = set()

    def add(cid: str | None) -> None:
        if cid and cid not in seen:
            seen.add(cid)
            chunk_ids.append(cid)

    matched: list[Entity] = []
    for entity in graph.all_entities(project_id=project_id or None):
        name = entity.name.lower()
        if name and (name in query_lower or name.strip("/") in query_lower):
            matched.append(entity)

    # Also seed from entities whose provenance cites first-pass evidence chunks.
    seed_chunks = {item.chunk_id for item in seeds}
    matched_ids = {e.id for e in matched}
    for rel in graph.all_relationships(project_id=project_id or None):
        if rel.provenance.get("chunk_id") in seed_chunks:
            for ent in (graph.get_entity(rel.subject_id), graph.get_entity(rel.object_id)):
                if ent and ent.id not in matched_ids:
                    matched_ids.add(ent.id)
                    matched.append(ent)

    for entity in matched:
        add(entity.source_chunk_id)
        for rel in graph.relationships_for(entity.id):
            add(rel.provenance.get("chunk_id"))
            add(rel.attributes.get("chunk_id"))

    return chunk_ids[:max_chunks]
