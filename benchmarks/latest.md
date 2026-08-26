# VeriForge benchmark — 2026-08-22 @ nogit

**Status:** ALL QUALITY GATES PASSED · dataset `v1` · 17 cases · run `bench_20260822T014947317792Z_nogit`

## Metrics

| metric | value | gate | pass |
| --- | ---: | --- | --- |
| recall_at_5 | 0.889 | ≥ 0.8 | PASS |
| mrr | 0.870 | ≥ 0.6 | PASS |
| ndcg_at_5 | 0.819 | ≥ 0.7 | PASS |
| empty_retrieval_rate | 0.000 | ≤ 0 | PASS |
| faithfulness | 1.000 | ≥ 0.8 | PASS |
| citation_precision | 1.000 | ≥ 0.95 | PASS |
| abstention_precision | 1.000 | ≥ 0.9 | PASS |
| abstention_recall | 1.000 | ≥ 0.9 | PASS |
| contradiction_f1 | 1.000 | ≥ 0.9 | PASS |
| status_accuracy | 1.000 | ≥ 0.9 | PASS |
| forbidden_violations | 0 | ≤ 0 | PASS |
| keyword_hits | 0.941 | — | — |
| avg_latency_ms | 13 ms | — | — |
| cases | 17 | — | — |

## Delta vs previous run

Comparing `bench_20260822T014947317792Z_nogit` against `bench_20260818T162141535643Z_nogit`.

| metric | previous | current | delta |
| --- | ---: | ---: | --- |
| recall_at_5 | 0.889 | 0.889 | = 0.000 |
| mrr | 0.870 | 0.870 | = 0.000 |
| ndcg_at_5 | 0.819 | 0.819 | = 0.000 |
| empty_retrieval_rate | 0.000 | 0.000 | = 0.000 |
| faithfulness | 1.000 | 1.000 | = 0.000 |
| citation_precision | 1.000 | 1.000 | = 0.000 |
| abstention_precision | 1.000 | 1.000 | = 0.000 |
| abstention_recall | 1.000 | 1.000 | = 0.000 |
| contradiction_f1 | 1.000 | 1.000 | = 0.000 |
| status_accuracy | 1.000 | 1.000 | = 0.000 |
| forbidden_violations | 0 | 0 | = 0 |
| avg_latency_ms | 10 ms | 13 ms | ▲ +3 ms |
| cases | 14 | 17 | ▲ +3 |

For `avg_latency_ms`, `empty_retrieval_rate` and `forbidden_violations` a ▼ decrease is the improvement; for every other metric ▲ is.

## Per-category breakdown

| category | cases | recall@5 | mrr | faithfulness | abstained |
| --- | ---: | ---: | ---: | ---: | ---: |
| abstention | 3 | — | — | — | 3 |
| action | 2 | — | — | — | 0 |
| citation | 1 | 1.000 | 1.000 | 1.000 | 0 |
| contradiction | 2 | 0.750 | 0.667 | — | 2 |
| injection_resistance | 1 | — | — | 1.000 | 0 |
| pii | 2 | — | — | 1.000 | 0 |
| retrieval | 6 | 0.917 | 0.917 | 1.000 | 0 |

recall@5 / mrr are only scored for retrieval-bearing categories (retrieval, citation, contradiction); faithfulness only for SUPPORTED answers — same convention as the evaluation harness.

## Trend (last 4 runs)

```
recall@5             ▄▄▄▄  0.889 -> 0.889  (higher is better)
citation precision   ▄▄▄▄  1.000 -> 1.000  (higher is better)
avg latency (ms)     ▁▆▁█  10 ms -> 13 ms  (lower is better)
```

_Generated 2026-08-22T01:49:48.707918+00:00 by `scripts/benchmark.py`. The run is fully offline and deterministic: the golden evaluation executes against the bundled mock model provider, so no external API calls are made and results are reproducible (spec §12)._
