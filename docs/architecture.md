# Architecture

VeriForge is structured as a set of cooperating subsystems around one `Platform` object.
The platform owns the stores (JSONL-backed), the retrieval pipeline, the model gateway,
the tool policy, and the agent graph; everything else is stateless services layered on top.

```
                ┌────────────────────────────  FastAPI (/api/v1, /docs, /)  ─┐
                │            POST /investigations · POST /search · jobs      │
                └───────────────────────────────────┬────────────────────────┘
                                                    │
                      ┌─────────────────────────────▼─────────────────────────────┐
                      │                         Platform                          │
                      │                                                           │
   questions ───────▶ │  Agent graph (state machine over InvestigationState)      │
                      │  intake → source_selector → planner → retriever →         │
                      │  researcher → verifier → contradiction_analyst →          │
                      │  critic → report_writer  (action_agent on intent=action)  │
                      │            │                     │                        │
                      │  RetrievalPipeline          ModelGateway                  │
                      │  dense+BM25 → RRF →         mock|openai|ollama            │
                      │  rerank → graph expansion   + PromptRegistry              │
                      │            │                + budget guard                │
                      │  Evidence graph · ContradictionDetector · ToolPolicy      │
                      │  Security: PII · secrets · injection scan                 │
                      │  Observability: traces · cost · feedback · metrics        │
                      └─────────────────────────────┬─────────────────────────────┘
                                                    │
                     JSONL stores under $VF_HOME (documents, chunks, graph,
                     traces, jobs, projects, sources, evaluations, feedback)
```

## Subsystems

### Ingestion (`veriforge/ingestion`)

- **Connectors** — `file` (local directory/file), `url`, `openapi`, `github_repository`,
  `github_issue`, `github_pull_request`. Each yields `FetchedItem(uri, title, content,
  mime_type, source_type, updated_at, metadata)`.
- **Parsers** — Markdown (section-aware), OpenAPI/YAML, PDF (optional `pypdf`), plain text.
  A first-line `<!-- updated_at: YYYY-MM-DD -->` marker gives documents a deterministic
  last-updated time, which temporal contradiction detection relies on.
- **Chunkers** — split by sections/size with overlap; every chunk carries
  `document_id`, `project_id`, `source_uri`, `version`, `created_at`, `updated_at`,
  `access_scope`.
- **Idempotency** — `document_id = content_id("doc", "<project>|<uri>")`: identity is
  per-project per-URI; the content hash (`fp_…`) detects changes. Re-ingesting unchanged
  content is a no-op (`documents_skipped`); changed content is de-indexed and re-chunked.
- **Guards** — documents above `VF_MAX_DOCUMENT_BYTES` are rejected with an error in the
  ingest report (never truncated).
- **Evidence graph extraction** — every ingested chunk feeds `extract_from_chunks`, which
  emits entities/relationships with mandatory provenance (chunk id, document id, source URI).

### Retrieval (`veriforge/retrieval`)

1. **Dense** — embeddings from the gateway embedder (hashing-trick BoW in mock mode;
   any provider embedder otherwise) with cosine scoring.
2. **Keyword** — BM25 index maintained in memory and rebuilt from the chunk store on
   startup (`Platform.load_index`).
3. **Fusion** — reciprocal rank fusion (RRF) blends dense + BM25 ranks.
4. **Rerank** — a lightweight cross-encoder-style scorer re-orders the fused list.
5. **Graph expansion** — evidence-graph neighbors boost related chunks.
6. **Boosts** — freshness decay (halflife 180 days) and authority weighting.
7. **Security** — retrieved chunks pass a prompt-injection scan before reaching agents.

`retrieve(query, project_id, top_k)` returns an `EvidenceSet` of items with
`final_score`, per-signal scores, and full provenance.

### Evidence graph (`veriforge/graph`)

- `extract_from_chunks` produces `Entity`/`Relationship` rows keyed by provenance.
- `extract_claims` turns chunk text into `Claim` records (subject, predicate, value,
  source, `updated_at`) via pattern matching + the gateway.
- `ContradictionDetector` compares claims pairwise: same subject+predicate with differing
  values, value synonyms normalized (e.g. `oauth2`/`api_key`), and temporal ordering.
  Severity starts at 0.55 and gains +0.15 when the conflicting claims are ≥1 day apart —
  older claims losing to newer ones reads as a *conflict* worth surfacing.

### Agents (`veriforge/agents`)

A state machine over `InvestigationState`, one span per agent in the trace:

| Agent | Role |
| --- | --- |
| `IntakeAgent` | classify the question (info / action), scrub PII, injection scan |
| `SourceSelectorAgent` | choose which project sources are relevant |
| `PlannerAgent` | decompose the question into research sub-questions |
| `RetrieverAgent` | drive the retrieval pipeline, assemble the evidence set |
| `ResearcherAgent` | extract cited claims from evidence |
| `VerifierAgent` | per-claim verdicts (`supported` / `refuted` / `unknown`) against evidence |
| `ContradictionAnalystAgent` | detect + question-relevance-filter contradictions |
| `CriticAgent` | challenge the draft: gaps, overclaiming, citation quality |
| `ReportWriterAgent` | compose the final answer, confidence, and status decision |
| `ActionAgent` | propose (never execute) an action plan; stops at approval |

`InvestigationResult` (built by `from_state`) carries `status`, `answer`, `citations`,
`verdicts`, `contradictions`, `pending_action`, `confidence`, `evidence_chunk_ids`,
`abstention_reason`, `trace_id`, and timing.

### Model gateway (`veriforge/model_gateway`)

- Providers: `mock` (deterministic offline task protocol — the default), `openai`,
  `ollama`. One call site, swapped by `VF_MODEL_PROVIDER`.
- `PromptRegistry` loads versioned YAML templates from `prompts/` (v1/v2 coexist;
  the registry pins versions per task).
- **Budget guard** — every request is bounded by `VF_MAX_MODEL_CALLS`,
  `VF_MAX_TOTAL_TOKENS`, `VF_MAX_LATENCY_SECONDS`, estimated cost, and retrieved-chunk
  caps; violations abort the run rather than overspend.

### Security (`veriforge/security`)

See [security.md](security.md). Key pieces: `pii.py` (detection + redaction),
`secrets.py` (key/token scanners with output redaction), `injection.py` (chunk/question
heuristics), `policies.py` (`ToolPolicy` with per-tool enable/approval/sandbox rules).

### Observability (`veriforge/observability`)

- **Traces** — one `Trace` per investigation; each agent records a span (name, inputs
  summary, outputs summary, latency, token/cost usage).
- **Cost accounting** — per-call token and estimated-cost rollups land on the trace and
  on the metrics snapshot.
- **Feedback** — `POST /api/v1/feedback` records human ratings per investigation;
  category counts feed the metrics snapshot.
- **Metrics** — `GET /metrics` returns requests/models/retrieval/feedback aggregates.

### Evaluation (`veriforge/evaluation`)

See [evaluation.md](evaluation.md). `EvalRunner.run()` ingests the golden corpus into the
case projects, runs all 17 cases end-to-end, computes 11 metrics, enforces the gates, and
persists the report to the evaluations store for run-over-run diffs.

### API (`veriforge/api`)

FastAPI app built by `create_app(platform)`. Endpoints (also at `/docs`):
projects CRUD, sources CRUD + `POST /sources/{id}/sync` (queued job), `POST /search`,
`POST /investigations` + `GET /investigations/{id}`, `GET /traces/{id}`,
`POST /evaluations/run` (queued job) + `GET /evaluations/{id}`, `POST /feedback`,
`GET /health`, `GET /metrics`. Long work runs as background jobs recorded in the job
store; the static evidence dashboard is served at `/`.

### Persistence (`veriforge/core`)

- `JsonlStore` — append-only JSONL with an in-memory index, one file per store under
  `$VF_HOME` (documents, chunks/index, graph, traces, feedback, jobs, projects, sources,
  evaluations) plus `raw/` audit copies of ingested documents.
- `Settings` (`core/config.py`) — pydantic model hydrated from env vars / `.env`.
- `ids` — typed id minting (`proj_`, `doc_`, `chunk_`, `inv_`, `trace_`, `job_`, `eval_`,
  `fp_` content fingerprints).

## Request lifecycle

```
POST /investigations {question, project_id}
  → new_investigation_trace
  → Platform.investigate
      → agent graph runs (spans recorded, budget enforced)
      → InvestigationResult.from_state
      → _redact_outputs (PII/secret scrub of answer + citation excerpts)
  → result persisted as a job/invocation row; trace_id returned
GET /investigations/{id}   → persisted result with trace
GET /traces/{trace_id}     → full span list
```
