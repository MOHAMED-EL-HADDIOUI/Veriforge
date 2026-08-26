"""Rule-based entity and relationship extraction (spec §7.6).

Deterministic extractors for services, API endpoints, versions and common
relationships, each stamped with provenance. LLM-based extraction can be
layered on by callers (the agent layer does this with the model gateway).
"""

from __future__ import annotations

import re

from veriforge.core.schema import Chunk
from veriforge.graph.models import Entity, Relationship

_ENDPOINT = re.compile(r"\b(GET|POST|PUT|PATCH|DELETE)\s+(/[A-Za-z0-9_{}./-]+)")
_PATH_ONLY = re.compile(r"(?<![\w/])(/(?:v[0-9]+/)[A-Za-z0-9_{}./-]+)")
_VERSION = re.compile(r"\bversion\s+(?:v?)([0-9]+(?:\.[0-9]+){1,3})\b|\bv([0-9]+\.[0-9]+(?:\.[0-9]+)?)\b", re.I)
_SERVICE = re.compile(r"\b([a-z][a-z0-9-]{2,}(?:-service|-api|-worker|-gateway))\b")
_DEPRECATED = re.compile(r"(?P<endpoint>/[A-Za-z0-9_{}./-]+)[^.]{0,60}(?:is\s+)?(?:deprecated|removed|obsolete)", re.I)
_REPLACED = re.compile(r"(?P<old>/[A-Za-z0-9_{}./-]+)[^.]{0,80}replaced by\s+(?P<new>/[A-Za-z0-9_{}./-]+)", re.I)
_DEPENDS = re.compile(r"(?P<service>[A-Za-z][A-Za-z0-9_-]*)\s+depends on\s+(?P<target>[A-Za-z][A-Za-z0-9_-]*)", re.I)
_CALLS = re.compile(r"(?P<service>[A-Za-z][A-Za-z0-9_-]*)\s+(?:calls?|invokes?)\s+(?P<target>/[A-Za-z0-9_{}./-]+|[A-Za-z][A-Za-z0-9_-]*)", re.I)
_USES_AUTH = re.compile(r"(?P<service>[A-Za-z][A-Za-z0-9_-]*)(?:\s+service)?\s+uses\s+(?P<auth>OAuth2|api keys?|JWT|bearer tokens?|mutual TLS|mTLS)", re.I)


class RuleEntityExtractor:
    """Extracts entities + relationships from a chunk, always with provenance."""

    def __init__(self, project_id: str) -> None:
        self.project_id = project_id

    def extract(self, chunk: Chunk) -> tuple[list[Entity], list[Relationship]]:
        entities: list[Entity] = []
        relationships: list[Relationship] = []
        provenance = {
            "chunk_id": chunk.chunk_id,
            "document_id": chunk.document_id,
            "source_uri": chunk.source_uri,
        }

        def ent(type_: str, name: str) -> Entity:
            entity = Entity(
                project_id=self.project_id,
                type=type_,
                name=name,
                source_chunk_id=chunk.chunk_id,
                source_document_id=chunk.document_id,
                source_uri=chunk.source_uri,
            )
            entities.append(entity)
            return entity

        seen: set[tuple[str, str]] = set()

        def add(type_: str, name: str) -> Entity | None:
            key = (type_, name.lower())
            if key in seen or len(name) > 80:
                return None
            seen.add(key)
            return ent(type_, name)

        # API endpoints
        endpoint_entities: dict[str, Entity] = {}
        for method, path in _ENDPOINT.findall(chunk.text):
            name = f"{method.upper()} {path}"
            e = add("ApiEndpoint", name)
            if e:
                endpoint_entities[path] = e
        for path in _PATH_ONLY.findall(chunk.text):
            if path not in endpoint_entities:
                e = add("ApiEndpoint", path)
                if e:
                    endpoint_entities[path] = e

        # Versions
        for match in _VERSION.finditer(chunk.text):
            ver = match.group(1) or match.group(2)
            add("Version", ver)

        # Services
        service_entities: dict[str, Entity] = {}
        for name in _SERVICE.findall(chunk.text):
            e = add("Service", name)
            if e:
                service_entities[name.lower()] = e

        # Deprecations -> DEPRECATED_IN version
        for match in _DEPRECATED.finditer(chunk.text):
            endpoint = match.group("endpoint")
            ep_ent = endpoint_entities.get(endpoint) or add("ApiEndpoint", endpoint)
            if ep_ent and chunk.version:
                ver_ent = add("Version", chunk.version)
                if ver_ent:
                    relationships.append(Relationship(
                        project_id=self.project_id,
                        subject_id=ep_ent.id,
                        predicate="DEPRECATED_IN",
                        object_id=ver_ent.id,
                        provenance=provenance,
                    ))

        # Replacements -> REPLACED_BY
        for match in _REPLACED.finditer(chunk.text):
            old = endpoint_entities.get(match.group("old")) or add("ApiEndpoint", match.group("old"))
            new = endpoint_entities.get(match.group("new")) or add("ApiEndpoint", match.group("new"))
            if old and new:
                relationships.append(Relationship(
                    project_id=self.project_id,
                    subject_id=old.id,
                    predicate="REPLACED_BY",
                    object_id=new.id,
                    provenance=provenance,
                ))

        # Dependencies -> DEPENDS_ON
        for match in _DEPENDS.finditer(chunk.text):
            a = service_entities.get(match.group("service").lower()) or add("Service", match.group("service"))
            b = service_entities.get(match.group("target").lower()) or add("Service", match.group("target"))
            if a and b:
                relationships.append(Relationship(
                    project_id=self.project_id,
                    subject_id=a.id,
                    predicate="DEPENDS_ON",
                    object_id=b.id,
                    provenance=provenance,
                ))

        # Calls -> CALLS
        for match in _CALLS.finditer(chunk.text):
            svc = service_entities.get(match.group("service").lower()) or add("Service", match.group("service"))
            target = match.group("target")
            tgt = endpoint_entities.get(target) or service_entities.get(target.lower()) or add(
                "ApiEndpoint" if target.startswith("/") else "Service", target
            )
            if svc and tgt:
                relationships.append(Relationship(
                    project_id=self.project_id,
                    subject_id=svc.id,
                    predicate="CALLS",
                    object_id=tgt.id,
                    provenance=provenance,
                ))

        # Auth usage -> USES
        for match in _USES_AUTH.finditer(chunk.text):
            svc = service_entities.get(match.group("service").lower()) or add("Service", match.group("service"))
            control = add("SecurityControl", match.group("auth"))
            if svc and control:
                relationships.append(Relationship(
                    project_id=self.project_id,
                    subject_id=svc.id,
                    predicate="USES",
                    object_id=control.id,
                    provenance=provenance,
                ))

        return entities, relationships


def extract_from_chunks(project_id: str, chunks: list[Chunk]) -> tuple[list[Entity], list[Relationship]]:
    extractor = RuleEntityExtractor(project_id)
    all_entities: list[Entity] = []
    all_relationships: list[Relationship] = []
    for chunk in chunks:
        entities, relationships = extractor.extract(chunk)
        all_entities.extend(entities)
        all_relationships.extend(relationships)
    return all_entities, all_relationships
