"""VeriForge evidence graph: entities, relationships, contradiction detection."""

from veriforge.graph.contradictions import ContradictionDetector
from veriforge.graph.models import ENTITY_TYPES, RELATIONSHIP_TYPES, Entity, Relationship
from veriforge.graph.store import GraphStore

__all__ = [
    "Entity",
    "Relationship",
    "ENTITY_TYPES",
    "RELATIONSHIP_TYPES",
    "GraphStore",
    "ContradictionDetector",
]
