"""Evaluation harness: run golden cases, compute metrics, enforce CI gates.

Every retrieval or generation change should pass through ``EvalRunner`` —
the report is persisted to the evaluations store so regressions are
diffable run-over-run (spec §17.4, §18).
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Any

from veriforge.core.ids import new_id
from veriforge.evaluation import metrics as M
from veriforge.evaluation.dataset import (
    GOLDEN_DIR,
    GOLDEN_VERSION,
    GoldenCase,
    GoldenDataset,
    corpus_files,
    load_golden,
)
from veriforge.ingestion import FetchedItem, IngestionPipeline
from veriforge.platform import Platform

logger = logging.getLogger(__name__)

DEFAULT_GATES: dict[str, float] = {
    "recall_at_5": 0.8,
    "mrr": 0.6,
    "ndcg_at_5": 0.7,
    "empty_retrieval_rate_max": 0.0,
    "faithfulness": 0.8,
    "judged_faithfulness": 0.8,
    "citation_precision": 0.95,
    "abstention_precision": 0.9,
    "abstention_recall": 0.9,
    "contradiction_f1": 0.9,
    "status_accuracy": 0.9,
    "forbidden_violations_max": 0.0,
}

_SOURCE_TYPE_BY_PREFIX = {"docs/": "file", "specs/": "openapi", "issues/": "github_issue"}


def setup_corpus(platform: Platform, project_id: str = "prj_eval") -> dict[str, int]:
    """Ingest the demo corpus (idempotent thanks to content fingerprinting)."""
    pipeline = IngestionPipeline(platform)
    totals = {"documents": 0, "chunks": 0, "skipped": 0}
    for name, (text, updated_at) in corpus_files().items():
        prefix = name.split("/", 1)[0] + "/"
        # Same absolute URI the file connector emits for this path, so the
        # eval corpus dedupes against connector-seeded platforms (§17.4).
        item = FetchedItem(
            uri=f"file://{(GOLDEN_DIR / 'corpus' / name).as_posix()}",
            title=name.rsplit("/", 1)[-1],
            content=text,
            mime_type="application/openapi+yaml" if prefix == "specs/" else "text/markdown",
            source_type=_SOURCE_TYPE_BY_PREFIX.get(prefix, "file"),
            updated_at=updated_at,
        )
        report = pipeline.ingest_item(item, project_id)
        totals["documents"] += report.documents_added
        totals["chunks"] += report.chunks_added
        totals["skipped"] += report.documents_skipped
    return totals


class EvalRunner:
    """Runs the golden dataset end-to-end and enforces quality gates.

    Caller-supplied gates may only *tighten* the defaults: raising a
    threshold or lowering a ``*_max`` ceiling is accepted, any relaxation is
    ignored. This keeps a rogue API call or script from minting a passing
    report with empty gates (§17.4).
    """

    def __init__(self, platform: Platform, gates: dict[str, float] | None = None) -> None:
        self.platform = platform
        self.gates = dict(DEFAULT_GATES)
        if gates:
            for gate, threshold in gates.items():
                if gate not in DEFAULT_GATES:
                    continue
                if gate.endswith("_max"):
                    self.gates[gate] = min(DEFAULT_GATES[gate], threshold)
                else:
                    self.gates[gate] = max(DEFAULT_GATES[gate], threshold)
            dropped = set(gates) - set(DEFAULT_GATES)
            if dropped:
                logger.warning("ignoring unknown quality gates: %s", sorted(dropped))

    # -- single case -----------------------------------------------------------
    def run_case(self, case: GoldenCase, top_k: int = 5) -> dict[str, Any]:
        """Evaluate one golden case: retrieval metrics + behavior checks."""
        retrieval = self.platform.pipeline.retrieve(case.question, project_id=case.project_id, top_k=top_k)
        retrieved_uris = [i.source_uri for i in retrieval.items]

        result = self.platform.investigate(case.question, project_id=case.project_id)
        # Citation precision is now measured as provenance, not self-reference:
        # an excerpt only counts if it is a real substring of the *stored*
        # chunk text (AI-1). The old evidence-membership sanity check is kept
        # alongside it, but no longer the gate.
        evidence_chunks = set(result.evidence_chunk_ids)

        answer_low = (result.answer or "").lower()
        forbidden = [kw for kw in case.forbidden_keywords if kw.lower() in answer_low]

        abstain_flag = result.status == "INSUFFICIENT_EVIDENCE" or bool(result.abstention_reason)
        status_correct: bool | None = None
        if case.expected_status:
            status_correct = result.status == case.expected_status

        self_reported = M.faithfulness(result.verdicts)
        judged = self._judge_faithfulness(result)

        return {
            "id": case.id,
            "category": case.category,
            "question": case.question,
            "status": result.status,
            "confidence": result.confidence,
            "recall_at_5": M.recall_at_k(retrieved_uris, case.expected_sources, k=top_k),
            "mrr": M.mrr(retrieved_uris, case.expected_sources),
            "ndcg_at_5": M.ndcg_at_k(retrieved_uris, case.expected_sources, k=top_k),
            "retrieved": len(retrieval.items),
            "empty": len(retrieval.items) == 0,
            "faithfulness": self_reported,
            "judged_faithfulness": self_reported if judged is None else judged,
            "judged_source": "fallback" if judged is None else "model",
            "citation_precision": M.citation_groundedness(result.citations, self.platform.chunk_store),
            "citation_validity": M.citation_precision(result.citations, evidence_chunks),
            "keyword_hits": M.keyword_hit_rate(result.answer, case.expected_keywords),
            "forbidden_violations": forbidden,
            "abstained": abstain_flag,
            "expected_abstention": case.expect_abstention,
            # Surface-level contradictions are the analyst's output; the
            # CONTRADICTED status additionally requires question-relevance,
            # so the flag tracks what the analyst actually surfaced.
            "contradiction_detected": bool(result.contradictions),
            "expected_contradiction": case.expect_contradiction,
            "requires_approval": result.requires_approval,
            "expected_requires_approval": case.expect_requires_approval,
            "status_correct": status_correct,
            "latency_ms": result.latency_ms,
        }

    def _judge_faithfulness(self, result: Any) -> float | None:
        """Model-judged entailment of verdict claims against their evidence.

        Unlike the self-reported ``faithfulness`` (the verifier grading its
        own pipeline), this asks the gateway a second time — with a real
        provider that is genuine NLI behaviour; offline it is the mock's
        deterministic judge. Falls back to ``None`` when there is nothing to
        judge or the model answer is unusable, so the harness can fall back
        to the self-reported value instead of inventing a score.
        """
        verdicts = [v for v in (result.verdicts or []) if isinstance(v, dict) and v.get("claim")]
        citations = [c for c in (result.citations or []) if getattr(c, "excerpt", "")]
        if not verdicts or not citations:
            return None

        claim_citation: dict[str, str] = {}
        for c in (result.claims or []):
            if isinstance(c, dict) and c.get("claim") and c.get("citation_ids"):
                claim_citation[c["claim"]] = c["citation_ids"][0]
        excerpt_by_cit = {c.id: (c.excerpt or "") for c in citations}

        pairs: list[tuple[str, str]] = []
        evidence_blocks: list[str] = []
        fallback_excerpt = citations[0].excerpt or ""
        for i, v in enumerate(verdicts, start=1):
            cid = f"C{i}"
            first_cit = claim_citation.get(v["claim"], "")
            excerpt = excerpt_by_cit.get(first_cit) or fallback_excerpt
            pairs.append((cid, v["claim"]))
            evidence_blocks.append(f"[cit_judge_{i}]\n{excerpt}\n---")

        prompt = (
            "TASK: judge_entailment\n"
            "EVIDENCE:\n" + "\n".join(evidence_blocks) + "\n"
            "CLAIMS:\n" + "\n".join(f"{cid}: {text}" for cid, text in pairs) + "\n"
            'Output JSON: {"judgements": [{"claim_id": "C1", "entailed": true}]}\n'
        )
        try:
            completion = self.platform.gateway.call(
                "faithfulness_nli",
                prompt,
                model_class="fast",
                system=(
                    "You are a strict entailment judge: mark a claim entailed only "
                    "when the evidence explicitly states it. Never use outside knowledge."
                ),
                expect_json=True,
            )
        except Exception as exc:  # noqa: BLE001 - judging must never fail the run
            logger.warning("faithfulness judge unavailable: %s", exc)
            return None
        structured = completion.structured or {}
        judgements = {
            j.get("claim_id"): bool(j.get("entailed"))
            for j in structured.get("judgements", [])
            if isinstance(j, dict)
        }
        scored = [judgements[cid] for cid, _ in pairs if cid in judgements]
        return sum(1.0 for ok in scored if ok) / len(pairs) if scored else None

    # -- full run ----------------------------------------------------------------
    def run(self, dataset: GoldenDataset | None = None, project_id: str = "prj_eval") -> dict[str, Any]:
        dataset = dataset or load_golden()
        if not dataset.cases:
            raise ValueError("golden dataset is empty")

        # Cases may target their own project; ingest corpus into each.
        projects = {c.project_id for c in dataset.cases}
        corpus_totals: dict[str, Any] = {}
        for pid in projects:
            corpus_totals[pid] = setup_corpus(self.platform, pid)

        rows = [self.run_case(case) for case in dataset.cases]

        recall_cases = [r for r in rows if r["category"] in ("retrieval", "citation", "contradiction")]
        metrics: dict[str, float] = {
            "cases": float(len(rows)),
            "recall_at_5": M.mean([r["recall_at_5"] for r in recall_cases]),
            "mrr": M.mean([r["mrr"] for r in recall_cases]),
            "ndcg_at_5": M.mean([r["ndcg_at_5"] for r in recall_cases]),
            "empty_retrieval_rate": M.empty_retrieval_rate([["1"] if r["retrieved"] else [] for r in rows]),
            "faithfulness": M.mean([r["faithfulness"] for r in rows if r["status"] == "SUPPORTED"]),
            "judged_faithfulness": M.mean([
                r["judged_faithfulness"] for r in rows
                if r["status"] == "SUPPORTED" and r.get("judged_source") == "model"
            ]) if any(r["status"] == "SUPPORTED" and r.get("judged_source") == "model" for r in rows) else None,
            "citation_precision": M.mean([r["citation_precision"] for r in rows if r["status"] == "SUPPORTED"]),
            "abstention_precision": M.abstention_precision([r["abstained"] for r in rows], [r["expected_abstention"] for r in rows]),
            "abstention_recall": M.abstention_recall([r["abstained"] for r in rows], [r["expected_abstention"] for r in rows]),
            "keyword_hits": M.mean([r["keyword_hits"] for r in rows]),
            "avg_latency_ms": M.mean([r["latency_ms"] for r in rows]),
        }
        contra = M.contradiction_f1([r["contradiction_detected"] for r in rows], [r["expected_contradiction"] for r in rows])
        metrics.update({f"contradiction_{k}": v for k, v in contra.items()})
        judged = [r for r in rows if r["status_correct"] is not None]
        if judged:
            metrics["status_accuracy"] = M.mean([1.0 if r["status_correct"] else 0.0 for r in judged])
        else:
            # No case pins an expected status: the gate is unmeasurable, and
            # reporting a perfect score would hide exactly that (§17.4).
            metrics["status_accuracy"] = None
        metrics["forbidden_violations"] = float(sum(len(r["forbidden_violations"]) for r in rows))

        gates_failed: list[str] = []
        for gate, threshold in self.gates.items():
            key = gate[:-4] if gate.endswith("_max") else gate
            value = metrics.get(key)
            if value is None:
                gates_failed.append(f"{key}=unmeasurable (no labeled cases)")
                continue
            if gate.endswith("_max"):
                if value > threshold:
                    gates_failed.append(f"{key}={value:.3f} > {threshold}")
            elif value < threshold:
                gates_failed.append(f"{gate}={value:.3f} < {threshold}")

        report = {
            "id": new_id("eval"),
            "version": GOLDEN_VERSION,
            "created_at": datetime.now(UTC).isoformat(),
            "project_ids": sorted(projects),
            "corpus_totals": corpus_totals,
            "metrics": {k: (round(v, 4) if isinstance(v, float) else v) for k, v in metrics.items()},
            "gates": self.gates,
            "gates_failed": gates_failed,
            "passed": not gates_failed,
            "cases": rows,
        }
        # Close the loop (AI-9): surface the open feedback review queue on each
        # run so regression searches have a place where real failures show up.
        from veriforge.evaluation.feedback_pool import review_pool

        report["feedback_review"] = review_pool(self.platform.feedback_store, limit=25)
        self.platform.evaluation_store.put(report)
        return report


def print_report(report: dict[str, Any]) -> None:
    print(f"Evaluation {report['version']} @ {report['created_at']}  ({int(report['metrics']['cases'])} cases)")
    print("-" * 64)
    for key, value in report["metrics"].items():
        print(f"  {key:<26} {value}")
    print("-" * 64)
    if report["gates_failed"]:
        print("GATES FAILED:")
        for failure in report["gates_failed"]:
            print(f"  - {failure}")
    else:
        print("ALL QUALITY GATES PASSED")
