# API reference

VeriForge exposes a single FastAPI application (created by `create_app()` in
`veriforge/api/app.py`) that serves both the JSON API and the static dashboard.
The API is a typed gateway over one `Platform` instance — responses are the
platform's own serializable models, never re-shaped, so what a client receives
is exactly what the pipeline produced (spec §7.2).

- **Base URL:** `http://<host>:<port>` (defaults `0.0.0.0:8000`, configurable
  via `VF_HOST` / `VF_PORT`).
- **Interactive docs:** Swagger UI at `/docs`, OpenAPI JSON at `/openapi.json`.
- **Content type:** `application/json` for all request and response bodies.

## Authentication

There is no built-in authentication. A pass-through `X-API-Key` header is
accepted but not enforced in-process — enforcement (keys, rate limits, TLS)
is expected to live in front of the service (reverse proxy, API gateway,
service mesh). Deploy the app behind an authenticating proxy for anything
beyond a trusted network.

## Error shape

Every error is returned as a flat object with a single `error` field carrying
the detail message:

```json
{"error": "project not found: prj_missing"}
```

| status | when |
| --- | --- |
| 404 | unknown project / source / job / trace / evaluation / investigation id |
| 422 | invalid request body (pydantic validation), unknown connector `kind` |

## Long-running jobs

Source syncs and evaluation runs are asynchronous. The POST returns `202` with
a `job_id`; the work runs in a background thread that updates a job row in the
job store. Poll `GET /api/v1/jobs/{job_id}` until `status` is `completed` or
`failed`:

```bash
# register + sync a file source, then poll
job=$(curl -s -X POST localhost:8000/api/v1/sources/src_abc/sync \
       -H 'content-type: application/json' -d '{}' | python -c 'import sys,json;print(json.load(sys.stdin)["job_id"])')
curl -s localhost:8000/api/v1/jobs/$job
```

Job rows look like:

```json
{
  "id": "job_01j...", "kind": "source_sync", "status": "completed",
  "created_at": "...", "updated_at": "...", "completed_at": "...",
  "source_id": "src_...", "project_id": "prj_...", "result": { ... }
}
```

`status` is one of `running | completed | failed`; failures carry an `error`
string instead of `result`. (For durable, restart-safe job processing run
`veriforge worker` alongside the API — it drains the same job store.)

## Operations

### `GET /health`

Liveness probe. Returns:

```json
{"status": "ok", "version": "0.1.0", "projects": 2, "documents": 9, "chunks": 27}
```

### `GET /metrics`

Operational + quality metrics aggregated from the last 500 traces, feedback
and model usage. Shape:

```json
{
  "requests":  {"total": 12, "by_status": {"completed": 12}, "avg_latency_ms": 140.2, "abstention_rate": 0.167},
  "models":    {"total_tokens": 8200, "total_estimated_cost_usd": 0.0, "calls_by_kind": {"llm": 96, "retrieval": 12}},
  "retrieval": {"queries": 12, "empty_rate": 0.0},
  "feedback":  {"by_category": {"correct": 3, "incorrect_citation": 1}, "review_queue": 1},
  "cache":     {"enabled": false, "entries": 0, "by_status": {}}
}
```

Metrics are computed from local stores — no external collector is required.
The same JSON can be scraped by Prometheus via an exporter if desired.

## Projects

### `POST /api/v1/projects` — create a project

Request: `{"name": str (1–120 chars), "description": str = ""}`

`201` response: `{"id": "proj_...", "name", "description", "created_at"}`.

### `GET /api/v1/projects/{project_id}` — fetch one project

`200` returns the project row; `404` if unknown.

## Sources

Six connector kinds are supported:
`file | url | openapi | github_repository | github_issue | github_pull_request`.

### `POST /api/v1/sources` — register a source

Request:

```json
{
  "project_id": "proj_...",          // must exist (404 otherwise)
  "name": "Payments docs",
  "kind": "file",                    // one of the six kinds (422 otherwise)
  "config": {"path": "evaluations/golden/corpus"}
}
```

`201` response is the source row (`id: "src_..."`, `last_synced_at: null`,
`last_sync: null` until the first sync).

Connector `config` keys follow the connectors (`veriforge/ingestion/connectors.py`):
`file` takes `path`; `url` takes `urls` (list); `openapi` takes `path`/`url`;
the GitHub kinds take `repo` (and token via env, never in config).

### `POST /api/v1/sources/{source_id}/sync` — start a sync job

Request body (optional): `{"project_id": null}` — set to override the source's
own project for this sync.

`202` response: `{"job_id": "job_...", "source_id": "src_...", "status": "running"}`.
Poll via `GET /api/v1/jobs/{job_id}`. On completion the `result` is the ingest
report and the source row's `last_synced_at` / `last_sync` are updated.
Ingestion is idempotent: unchanged documents are skipped via content
fingerprinting, changed ones are de-indexed and re-chunked.

## Jobs

### `GET /api/v1/jobs/{job_id}`

Returns the job row (see [Long-running jobs](#long-running-jobs)). `404` if
unknown.

## Retrieval

### `POST /api/v1/search` — hybrid retrieval only

Request:

```json
{"query": "How are refunds processed?", "project_id": "prj_demo", "top_k": 5}
```

Constraints: `query` 1–2000 chars, `top_k` 1–20 (default 5). Runs the same
pipeline as investigations (dense + BM25 → RRF → graph expansion → injection
scan → rerank) but stops before the agent graph.

`200` response:

```json
{
  "query": "...", "project_id": "prj_demo",
  "items": [
    {"chunk_id": "chunk_...", "source_uri": "file://...", "document_id": "doc_...",
     "section_path": ["Refunds"], "final_score": 0.93, "relevance_score": 1.0,
     "semantic_score": 0.8, "keyword_score": 0.7, "freshness_score": 1.0,
     "authority_score": 0.5, "injection_verdict": "clean", "text": "..."}
  ]
}
```

## Investigations

### `POST /api/v1/investigations` — run the full agent pipeline

Request:

```json
{"question": "What is the refund SLA?", "project_id": "prj_demo", "approval_token": null}
```

Constraints: `question` 1–4000 chars. Runs **synchronously** inside the
request — the run is bounded by the per-request budget guard
(`VF_MAX_MODEL_CALLS`, `VF_MAX_TOTAL_TOKENS`, `VF_MAX_LATENCY_SECONDS`), which
aborts with an error rather than overspend.

`200` response — the full `InvestigationResult`:

```json
{
  "investigation_id": "inv_...", "project_id": "prj_demo",
  "question": "...", "answer": "...",
  "status": "SUPPORTED",
  "confidence": 0.87,
  "abstention_reason": null,
  "citations": [
    {"id": "cit_...", "chunk_id": "chunk_...", "source_uri": "file://...",
     "section_path": ["Refunds", "SLA"], "version": null,
     "updated_at": "2024-03-01", "excerpt": "..."}
  ],
  "evidence_chunk_ids": ["chunk_..."],
  "contradictions": [], "claims": [], "verdicts": [],
  "plan": ["..."], "question_type": "factual_question", "risk_level": "low",
  "pii_redacted": false, "iterations": 1, "events": [],
  "latency_ms": 143.0, "requires_approval": false, "pending_action": null,
  "trace_id": "trace_..."
}
```

`status` is one of `SUPPORTED | PARTIALLY_SUPPORTED | CONTRADICTED |
INSUFFICIENT_EVIDENCE | REQUIRES_APPROVAL`. Action-seeking questions stop at
`REQUIRES_APPROVAL` with a `pending_action` payload unless an `approval_token`
validated by the `ToolPolicy` is supplied. See `docs/security.md`.

**Result cache.** When `VF_INVESTIGATION_CACHE=true`, a repeat of a read-only
question whose corpus, models and budget are all unchanged is served from the
previously verified result — same status/answer/citations, but a fresh
`investigation_id` and `trace_id` so the request stays observable. The cache is
keyed on the question + project + a fingerprint of the gateway/budget config +
a fingerprint of the project's document content hashes, so any ingest, edit,
delete, or model/budget change evicts stale answers automatically. Runs that
required approval (`REQUIRES_APPROVAL`) or that errored into an
`INSUFFICIENT_EVIDENCE` abstention are never cached. The cache is off by
default.

### `GET /api/v1/investigations/{investigation_id}` — fetch a persisted run

Returns the persisted investigation row (with its trace embedded when one was
recorded). `404` if unknown.

## Observability

### `GET /api/v1/traces/{trace_id}`

Returns the full trace: every agent span with kind, timing, token/cost
attributes and metadata. `404` if unknown. Use the `trace_id` from an
investigation result to follow one request through the whole graph.

### `POST /api/v1/feedback` — submit feedback

Request:

```json
{
  "trace_id": "trace_...", "investigation_id": "inv_...", "citation_id": "cit_...",
  "category": "incorrect_citation", "rating": 3, "comment": "cites the 2023 doc, not the 2024 one"
}
```

`category` is required, one of: `correct | partially_correct | incorrect_answer |
incorrect_citation | outdated_source | missing_source | unsafe_action |
unclear_response`. `rating` is optional 1–5; `comment` ≤ 4000 chars.

`201` returns the stored entry (`id: "fb_..."`). Feedback is stored verbatim
and only becomes an evaluation candidate after human review.

## Evaluations

### `POST /api/v1/evaluations/run` — start a golden-eval job

Request (all optional):

```json
{"project_id": "prj_eval", "gates": {"recall_at_5": 0.85}}
```

`gates` overrides the default gate thresholds for this run only. `202`
response: `{"job_id": "job_...", "status": "running"}` — poll via
`GET /api/v1/jobs/{job_id}`. The job `result` is the full evaluation report
(same document stored by `veriforge eval`).

### `GET /api/v1/evaluations/{run_id}`

Returns a persisted evaluation report:

```json
{
  "id": "eval_...", "version": "v1", "created_at": "...",
  "project_ids": ["prj_eval"], "corpus_totals": {"prj_eval": {"documents": 9, "chunks": 27, "skipped": 0}},
  "metrics": {"cases": 14.0, "recall_at_5": 0.889, "mrr": 0.87, "ndcg_at_5": 0.819,
              "faithfulness": 1.0, "citation_precision": 1.0, "abstention_precision": 1.0,
              "abstention_recall": 1.0, "contradiction_f1": 1.0, "status_accuracy": 1.0,
              "empty_retrieval_rate": 0.0, "forbidden_violations": 0.0, "avg_latency_ms": 12.0},
  "gates": {"recall_at_5": 0.8, "mrr": 0.6, "...": "..."},
  "gates_failed": [], "passed": true, "cases": [ ]
}
```

## Dashboard

`GET /` serves the bundled single-file dashboard (`web/index.html`) with
static assets under `/static`. The dashboard is optional — the API boots
without it.

## Full curl walkthrough

```bash
BASE=localhost:8000

# 1. project
prj=$(curl -s -X POST $BASE/api/v1/projects -H 'content-type: application/json' \
      -d '{"name": "payments", "description": "demo"}')
prj_id=$(echo "$prj" | python -c 'import sys,json;print(json.load(sys.stdin)["id"])')

# 2. source (file connector over the golden corpus)
src=$(curl -s -X POST $BASE/api/v1/sources -H 'content-type: application/json' \
      -d "{\"project_id\": \"$prj_id\", \"name\": \"corpus\", \"kind\": \"file\",
           \"config\": {\"path\": \"evaluations/golden/corpus\"}}")
src_id=$(echo "$src" | python -c 'import sys,json;print(json.load(sys.stdin)["id"])')

# 3. sync (job) and poll
job=$(curl -s -X POST $BASE/api/v1/sources/$src_id/sync -H 'content-type: application/json' -d '{}')
job_id=$(echo "$job" | python -c 'import sys,json;print(json.load(sys.stdin)["job_id"])')
until curl -s $BASE/api/v1/jobs/$job_id | grep -q '"status": "completed"'; do sleep 0.5; done

# 4. investigate
curl -s -X POST $BASE/api/v1/investigations -H 'content-type: application/json' \
     -d "{\"question\": \"How are refunds processed?\", \"project_id\": \"$prj_id\"}"
```
