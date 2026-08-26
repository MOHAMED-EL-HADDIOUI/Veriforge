"""Evaluation dataset: versioned golden cases + corpus loader (spec §7.11).

The golden dataset is deterministic JSONL bundled inside the package under
``veriforge/evaluation/golden/``.
Every case declares expected evidence sources, expected status/behavior and
expected keywords so retrieval quality, abstention honesty and citation
accuracy can be measured without a live judge model.
"""

from __future__ import annotations

import json
from pathlib import Path

from pydantic import BaseModel, Field

GOLDEN_DIR = Path(__file__).resolve().parents[1] / "evaluation" / "golden"
GOLDEN_VERSION = "v1"


class GoldenCase(BaseModel):
    id: str
    question: str
    category: str = "retrieval"  # retrieval | abstention | contradiction | action | pii | citation
    project_id: str = "prj_demo"
    expected_sources: list[str] = Field(default_factory=list)  # source_uri substrings
    expected_keywords: list[str] = Field(default_factory=list)  # must appear in the answer
    forbidden_keywords: list[str] = Field(default_factory=list)
    expected_status: str | None = None  # exact status, when it matters
    expect_abstention: bool = False
    expect_contradiction: bool = False
    expect_requires_approval: bool = False
    notes: str = ""


class GoldenDataset(BaseModel):
    version: str = GOLDEN_VERSION
    cases: list[GoldenCase] = Field(default_factory=list)


def load_golden(path: Path | None = None) -> GoldenDataset:
    """Load the golden JSONL dataset (one case per line)."""
    path = path or (GOLDEN_DIR / f"golden_{GOLDEN_VERSION}.jsonl")
    cases: list[GoldenCase] = []
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line:
                cases.append(GoldenCase.model_validate(json.loads(line)))
    return GoldenDataset(cases=cases)


def corpus_files() -> dict[str, tuple[str, str | None]]:
    """All demo corpus documents: relative name -> (text, updated_at).

    ``updated_at`` is read from an optional first-line marker of the form
    ``<!-- updated_at: 2023-06-15 -->`` (also accepted as ``# updated_at:``
    for non-HTML formats). It gives temporal contradictions a stable,
    deterministic ground truth instead of ingestion-time timestamps. The
    marker line itself is kept in the body: the ingestion pipeline extracts
    the same marker as source metadata and tolerates it in content.
    """
    from veriforge.ingestion.pipeline import _marker_date

    docs: dict[str, tuple[str, str | None]] = {}
    for sub in ("docs", "specs", "issues"):
        base = GOLDEN_DIR / "corpus" / sub
        if base.is_dir():
            for path in sorted(base.rglob("*")):
                if path.is_file() and path.suffix in (".md", ".txt", ".yaml", ".yml", ".json"):
                    text = path.read_text(encoding="utf-8")
                    docs[f"{sub}/{path.name}"] = (text, _marker_date(text))
    return docs
