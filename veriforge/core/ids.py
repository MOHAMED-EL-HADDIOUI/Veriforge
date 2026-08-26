"""Identifier generation.

IDs are stable, prefixed and time-sortable: ``<prefix>_<epoch_ms>_<random>``.
Deterministic content-based ids (``doc_<sha256[:16]>``) are used for documents
so re-ingestion is idempotent.
"""

from __future__ import annotations

import hashlib
import secrets
import time

_PREFIXES = (
    "doc",
    "chunk",
    "req",
    "inv",
    "trace",
    "span",
    "llm_req",
    "cit",
    "job",
    "proj",
    "src",
    "run",
    "ent",
    "rel",
    "ctr",
    "fb",
    "claim",
    "eval",
)


def new_id(prefix: str) -> str:
    if prefix not in _PREFIXES:
        raise ValueError(f"unknown id prefix: {prefix!r}")
    return f"{prefix}_{int(time.time() * 1000):x}_{secrets.token_hex(4)}"


def content_id(prefix: str, content: str, salt: str = "") -> str:
    """Deterministic id derived from content (idempotent ingestion)."""
    digest = hashlib.sha256(f"{salt}:{content}".encode()).hexdigest()
    return f"{prefix}_{digest[:16]}"
