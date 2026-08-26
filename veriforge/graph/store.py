"""Graph store backed by the JSONL persistence layer.

Provides the graph half of graph-aware retrieval: entity lookup, relationship
traversal (bounded hops) and impact analysis. PostgreSQL/Neo4j can back the
same interface in Docker Compose mode.
"""

from __future__ import annotations

import json
from collections.abc import Iterable

from veriforge.core.store import JsonlStore
from veriforge.graph.models import Entity, Relationship


class GraphStore:
    def __init__(self, store: JsonlStore) -> None:
        self.store = store
        self._entities: dict[str, Entity] = {}
        self._relationships: dict[str, Relationship] = {}
        self._loaded = False

    # -- loading ---------------------------------------------------------------
    def _ensure_loaded(self) -> None:
        if self._loaded:
            return
        for row in self.store.all():
            kind = row.get("_kind")
            if kind == "entity":
                ent = Entity.model_validate(row["data"])
                self._entities[ent.id] = ent
            elif kind == "relationship":
                rel = Relationship.model_validate(row["data"])
                self._relationships[rel.id] = rel
        self._loaded = True

    # -- entities ------------------------------------------------------------
    def upsert_entity(self, entity: Entity) -> Entity:
        self._ensure_loaded()
        key = f"{entity.project_id}:{entity.type}:{entity.name.lower()}"
        for existing in self._entities.values():
            if f"{existing.project_id}:{existing.type}:{existing.name.lower()}" == key:
                existing.attributes.update(entity.attributes)
                existing.source_chunk_id = entity.source_chunk_id or existing.source_chunk_id
                self.store.put({"id": existing.id, "_kind": "entity", "data": json.loads(existing.model_dump_json())})
                return existing
        self._entities[entity.id] = entity
        self.store.put({"id": entity.id, "_kind": "entity", "data": json.loads(entity.model_dump_json())})
        return entity

    def find_entities(self, project_id: str, type: str | None = None, name: str | None = None) -> list[Entity]:
        self._ensure_loaded()
        results = []
        for ent in self._entities.values():
            if ent.project_id != project_id:
                continue
            if type and ent.type != type:
                continue
            if name and name.lower() not in ent.name.lower():
                continue
            results.append(ent)
        return results

    def get_entity(self, entity_id: str) -> Entity | None:
        self._ensure_loaded()
        return self._entities.get(entity_id)

    # -- relationships -----------------------------------------------------------
    def add_relationship(self, rel: Relationship) -> Relationship:
        self._ensure_loaded()
        # Deduplicate identical subject/predicate/object.
        for existing in self._relationships.values():
            if (
                existing.subject_id == rel.subject_id
                and existing.predicate == rel.predicate
                and existing.object_id == rel.object_id
            ):
                return existing
        self._relationships[rel.id] = rel
        self.store.put({"id": rel.id, "_kind": "relationship", "data": json.loads(rel.model_dump_json())})
        return rel

    def relationships_for(self, entity_id: str, predicate: str | None = None, direction: str = "both") -> list[Relationship]:
        self._ensure_loaded()
        results = []
        for rel in self._relationships.values():
            if predicate and rel.predicate != predicate:
                continue
            if direction in ("out", "both") and rel.subject_id == entity_id:
                results.append(rel)
            elif direction in ("in", "both") and rel.object_id == entity_id:
                results.append(rel)
        return results

    def neighbors(self, entity_id: str, predicate: str | None = None, hops: int = 1) -> set[str]:
        """Bounded multi-hop traversal returning reachable entity ids."""
        self._ensure_loaded()
        frontier = {entity_id}
        visited = {entity_id}
        for _ in range(hops):
            next_frontier: set[str] = set()
            for eid in frontier:
                for rel in self.relationships_for(eid, predicate):
                    other = rel.object_id if rel.subject_id == eid else rel.subject_id
                    if other not in visited:
                        visited.add(other)
                        next_frontier.add(other)
            frontier = next_frontier
            if not frontier:
                break
        return visited

    def impact_analysis(self, entity_id: str, hops: int = 2) -> list[Entity]:
        """Entities affected by a change to ``entity_id`` (reverse dependency walk)."""
        reachable = self.neighbors(entity_id, hops=hops)
        return [self._entities[eid] for eid in reachable if eid in self._entities]

    # -- bulk -----------------------------------------------------------------
    def all_entities(self, project_id: str | None = None) -> list[Entity]:
        self._ensure_loaded()
        return [e for e in self._entities.values() if not project_id or e.project_id == project_id]

    def all_relationships(self, project_id: str | None = None) -> list[Relationship]:
        self._ensure_loaded()
        return [r for r in self._relationships.values() if not project_id or r.project_id == project_id]

    def bulk_add(self, entities: Iterable[Entity], relationships: Iterable[Relationship]) -> None:
        for ent in entities:
            self.upsert_entity(ent)
        for rel in relationships:
            self.add_relationship(rel)

    def prune_chunk(self, chunk_id: str) -> int:
        """Drop graph rows whose only provenance was ``chunk_id``.

        De-indexed chunks must not keep feeding graph expansion with stale
        nodes (§7.6 provenance lifecycle). Entities/relationships re-asserted
        by a surviving chunk keep their newest provenance and stay.
        """
        self._ensure_loaded()
        removed = 0
        stale_rels = [
            rel.id for rel in self._relationships.values()
            if getattr(rel, "source_chunk_id", None) == chunk_id
        ]
        for rel_id in stale_rels:
            self._relationships.pop(rel_id, None)
            self.store.delete(rel_id)
            removed += 1
        stale_ents = [
            ent.id for ent in self._entities.values()
            if getattr(ent, "source_chunk_id", None) == chunk_id
        ]
        for ent_id in stale_ents:
            self._entities.pop(ent_id, None)
            self.store.delete(ent_id)
            removed += 1
        return removed
