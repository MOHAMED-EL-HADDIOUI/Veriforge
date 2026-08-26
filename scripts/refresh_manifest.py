"""One-time: rebuild the bundled golden dataset manifest (was lost with rm -rf)."""

import hashlib
import json
import re
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
golden = ROOT / "veriforge" / "evaluation" / "golden"
manifest_path = golden / "manifest.json"

case_file = golden / "golden_v1.jsonl"
cases = [json.loads(line) for line in case_file.read_text(encoding="utf-8").splitlines() if line.strip()]
categories = Counter(c["category"] for c in cases)

sources = []
for sub in ("docs", "specs", "issues"):
    base = golden / "corpus" / sub
    if not base.is_dir():
        continue
    for path in sorted(base.rglob("*")):
        if not (path.is_file() and path.suffix in (".md", ".txt", ".yaml", ".yml", ".json")):
            continue
        text = path.read_text(encoding="utf-8")
        first = text.splitlines()[0] if text else ""
        m = re.match(r"[ \t]*<!--\s*updated_at:\s*([\d-]+)", first)
        entry = {
            "uri": f"corpus/{sub}/{path.name}",
            "title": text.splitlines()[1].lstrip("# ").strip() if len(text.splitlines()) > 1 else path.stem,
            "format": "openapi+yaml" if path.suffix in (".yaml", ".yml") else "markdown",
            "license": "Apache-2.0",
            "retrieved_at": "2026-08-21",
        }
        if m:
            entry["updated_at_marker"] = m.group(1)
        entry["sha256"] = hashlib.sha256(text.encode("utf-8")).hexdigest()
        entry["content_note"] = (
            "authored for this project - synthetic injection-trap document for AI-6, no external copyrighted content"
            if path.name == "scheduler-policy.md"
            else "authored for this project - synthetic payments-platform documentation, no external copyrighted content"
        )
        sources.append(entry)

manifest = {
    "name": "VeriForge golden evaluation dataset",
    "version": "v1",
    "created_at": "2026-08-21",
    "license": "Apache-2.0",
    "description": (
        "Deterministic golden dataset for the VeriForge evaluation harness: 17 question cases scored against a "
        "10-document synthetic payments-platform corpus, including adversarial cases (AI-6) for honest abstention "
        "under token-overlap pressure, contamination resistance against a planted injection document, and PII "
        "separation of signal from noise. Measures retrieval quality (recall@5, MRR, nDCG@5), faithfulness, "
        "citation provenance, abstention honesty, contradiction detection and action-gating, with 11 CI quality "
        "gates enforced by `veriforge eval`."
    ),
    "case_count": len(cases),
    "case_file": case_file.name,
    "case_file_sha256": hashlib.sha256(case_file.read_bytes()).hexdigest(),
    "categories": dict(sorted(categories.items())),
    "project_id": "prj_demo",
    "sources": sources,
    "notes": [
        "Every document and case is original content written for VeriForge; nothing is reproduced from external sources.",
        "Temporal ground truth is deterministic: the optional `<!-- updated_at: YYYY-MM-DD -->` first-line marker is the document date used by contradiction cases (see veriforge/evaluation/dataset.py).",
        "Ingestion URIs in golden cases match the `file://` absolute paths the harness emits (veriforge/evaluation/golden/corpus/...), so connector-seeded and eval-seeded corpora dedupe by content fingerprint.",
        "The corpus was rebuilt from .vf_data raw audit copies (documents.jsonl + raw/prj_demo/) after a filesystem mishap; SHA256 values were recomputed from the recovered files.",
        "Extend by appending cases to golden_v1.jsonl and (if needed) corpus documents; recompute case_file_sha256 and source sha256 values, then update this manifest. Never relax a CI gate to make a failing case pass - fix retrieval or the case.",
    ],
}

manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
print(f"cases={len(cases)} categories={dict(sorted(categories.items()))} sources={len(sources)}")
print("case_file_sha256:", manifest["case_file_sha256"])
