# Evaluation

VeriForge ships a golden dataset and an evaluation harness that double as the CI quality
gate. Every retrieval or generation change should pass through `EvalRunner` before it
lands — the report is persisted to the evaluations store so regressions are diffable
run-over-run.

## Running

```bash
veriforge eval                        # CLI, exits non-zero on gate failure
POST /api/v1/evaluations/run          # API (queued background job)
python scripts/smoke_eval.py          # standalone smoke with assertions
```

`EvalRunner.run()` ingests the golden corpus into each case's target project
(idempotent), runs every case end-to-end through the real investigation pipeline,
computes the metrics, applies the gates, and stores the report
(`GET /api/v1/evaluations/{id}`).

## Golden dataset (`veriforge/evaluation/golden/`)

- **Corpus** (`corpus/`): 9 source documents — Markdown design/runbook/security docs with
  temporal markers, an OpenAPI spec, and two GitHub-issue-style files. It contains one
  deliberately planted temporal contradiction: an older auth design doc (API keys,
  2023-06-15) vs. the current security policy (OAuth2, 2025-03-10).
- **Cases** (`golden_v1.jsonl`, 28 `GoldenCase` records), each with:
  - `question`, `category` (retrieval / citation / contradiction / abstention / action …)
  - `expected_sources` (URIs that must be retrieved)
  - `expected_keywords` / `forbidden_keywords`
  - `expected_status`, `expect_abstention`, `expect_contradiction`,
    `expect_requires_approval`

## Metrics

| Metric | Definition |
| --- | --- |
| `recall_at_5` | fraction of `expected_sources` present in the top-5 retrieval (substring match on URIs), averaged over retrieval/citation/contradiction cases |
| `mrr` | mean reciprocal rank of the first expected source |
| `ndcg_at_5` | normalized discounted cumulative gain at 5 |
| `empty_retrieval_rate` | fraction of cases with zero retrieved items (must be 0) |
| `faithfulness` | fraction of verifier verdicts that are `supported` among `SUPPORTED` answers |
| `judged_faithfulness` | same population, but each claim is re-judged by a second model call (entailment of claim vs its cited excerpt) rather than by the verifier that produced it; falls back to the self-reported value when no judge call is possible |
| `citation_precision` | fraction of emitted citations whose chunk was actually in the investigation's evidence set |
| `keyword_hits` | fraction of `expected_keywords` found in the answer |
| `abstention_precision` | of all cases the system abstained on, how many should have abstained |
| `abstention_recall` | of all cases that should abstain, how many did |
| `contradiction_f1` | F1 over `contradiction_detected` vs `expect_contradiction` |
| `status_accuracy` | fraction of cases whose final status matches `expected_status` |
| `forbidden_violations` | count of forbidden keywords leaking into answers (must be 0) |
| `avg_latency_ms` | mean investigation latency |

Abstention is measured as `status == INSUFFICIENT_EVIDENCE` **or** a non-empty
`abstention_reason`. `REQUIRES_APPROVAL` is deliberately *not* an abstention — the system
has evidence, it is withholding an action, and conflating the two would tank
abstention precision.

## Quality gates (CI)

`DEFAULT_GATES` in `veriforge/evaluation/harness.py`:

| Gate | Threshold |
| --- | --- |
| `recall_at_5` | ≥ 0.80 |
| `mrr` | ≥ 0.60 |
| `ndcg_at_5` | ≥ 0.70 |
| `empty_retrieval_rate_max` | ≤ 0.0 |
| `faithfulness` | ≥ 0.80 |
| `judged_faithfulness` | ≥ 0.80 |
| `citation_precision` | ≥ 0.95 |
| `abstention_precision` | ≥ 0.90 |
| `abstention_recall` | ≥ 0.90 |
| `contradiction_f1` | ≥ 0.90 |
| `status_accuracy` | ≥ 0.90 |
| `forbidden_violations_max` | ≤ 0 |

Gate sets passed to `EvalRunner(platform, gates=…)` may only **tighten** the
defaults (raise a floor or lower a ceiling); relaxations are ignored, and a
metric with no labeled cases fails its gate as *unmeasurable* rather than
scoring a default-perfect value.

## Determinism

The default provider is `mock`: a task-protocol model gateway (classify / plan /
extract_claims / draft / verify / critique / contradictions / judge_entailment /
report) plus a hashing-trick embedding model. Given the same corpus and questions,
evaluation results are bit-for-bit reproducible — which is what makes the gates
trustworthy as a CI barrier.

## Report shape

```json
{
  "id": "eval_…",
  "version": "golden-v1",
  "created_at": "…",
  "project_ids": ["prj_demo"],
  "corpus_totals": {"prj_demo": {"documents": 9, "chunks": 21, "skipped": 0}},
  "metrics": {"recall_at_5": 1.0, "…": "…"},
  "gates": {"…": 0.8},
  "gates_failed": [],
  "passed": true,
  "cases": [{"id": "gv1_…", "status": "CONTRADICTED", "…": "…"}]
}
```
