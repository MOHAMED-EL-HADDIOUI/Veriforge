# Changelog

All notable changes to VeriForge are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Remediation round 2 — audit gap closure

Closes the residual findings from the multi-disciplinary platform audit
(security stubs, packaging, eval integrity, concurrency, UI gaps) plus the
deferred AI-reliability items.

#### Added

- **API-key auth** (`VF_API_KEY`): `/api/*` requires `X-API-Key` when set;
  security headers, request IDs and per-IP rate limiting on every response.
- **Cryptographic approval tokens** (`POST /api/v1/approvals`): HMAC-signed,
  tool+project-scoped, expiring, single-use; `ToolPolicy` verifies them and a
  valid token grants `action_approver` for that decision. Fixed dead
  deployment/payment approval path (`ActionAgent` caller level).
- **Filesystem confinement**: file/OpenAPI connectors only read roots from
  cwd + `VF_HOME` + bundled corpus + `VF_ALLOWED_ROOTS`.
- **Model-judged faithfulness** (`judged_faithfulness` gate ≥ 0.80): every
  supported claim is re-judged by a second entailment call instead of the
  verifier grading itself; mock provides a deterministic judge offline.
- **Streaming inference**: `gateway.stream()` plus real SSE (OpenAI-compat)
  and NDJSON (Ollama) delta parsing; accounting/trace recorded on stream end.
- **Golden dataset grown 17 → 28 cases** across all categories (retrieval,
  citation, contradiction, abstention incl. zero-lexical-bridge questions,
  injection resistance, action gating, PII); manifest sha256 refreshed.
- Pagination (`items`+`total`, limit/offset) on all list endpoints,
  `GET /readyz`, opt-in CORS (`VF_CORS_ORIGINS`), Evaluations tab in the
  dashboard (run + load reports), contradiction/claim/verdict rendering.

#### Fixed

- **Wheel packaging**: `prompts/`, `web/` and the golden dataset now live
  inside the package and ship as package-data; editable installs no longer
  required (Dockerfile simplified).
- **Vectors persist** on chunk rows with model/dimension validation — startup
  no longer re-embeds the whole corpus; dimension mismatch raises a guided
  re-index error instead of crashing cosine().
- **Cross-process correctness**: reader offsets reset when the store file
  shrinks (deleted rows no longer served forever); read-modify-write job and
  source updates go through `JsonlStore.transactional_update`; worker zombie
  reclaims increment attempts and poison jobs fail after 3 attempts instead of
  crash-looping.
- **Eval integrity**: API-supplied gates can only tighten defaults; metrics
  without labeled cases fail as unmeasurable rather than scoring perfect 1.0.
- **Retry multiplication**: provider-level retries reduced (OpenAI 3→1,
  Ollama 2→1) so worst-case attempts drop ~4x; backoff jittered; pre-flight
  budget check rejects prompts that alone would exhaust the token budget.
- **Prompt pinning** enforced at registry init; cache fingerprint now covers
  thresholds/retrieval/security config; cost table warns on unknown models.
- **Injection fence escape** neutralized; PII detector order (IP before
  phone), Luhn check for card numbers, full PEM block redaction; contradiction
  relevance matcher stems plural/singular so genuine conflicts stop being
  downgraded to warnings on phrasing variance.
- **Dashboard**: approval card shows the real action fields, keyboard-
  accessible rows (WCAG 2.1.1), contrast fixes, favicon/noindex, fetch
  timeouts, polling teardown; feedback posts carry the trace id.
- Helm: worker probes + working `extraEnvFrom`; readiness split from heavy
  `/health`; compose backing-service ports unpublished and images pinned;
  benchmark workflow gets explicit permissions + `[skip ci]`.

### Audit follow-up sweep (round 1)

Audit follow-up sweep covering all 24 findings from the first
multi-discipline code audit (Senior SWE / AI / UX; 4 critical, 11 high,
8 medium, 1 low). 57 → 104 tests; all 11 golden eval gates green on the
expanded 17-case dataset.

### Added

- **S-1 — atomic job claiming in the worker**: `veriforge worker` claims jobs
  with a compare-and-set against the job store, so concurrent workers can no
  longer double-run source syncs or evaluations; stale jobs left by a crashed
  worker are reclaimed on startup and on the next `--once` pass.
- **S-2 — SSRF guard on URL connectors**: `http(s)`/`file`-backed connectors
  validate destination hosts against loopback/link-local/private ranges (env
  allowlist `VF_TRUSTED_DOMAINS` for deliberate local targets) and refuse to
  follow redirects that leave the validated host.
- **S-3 — degraded fallback is always flagged**: a primary-provider outage can
  hand work to the mock provider, but only with `status="degraded"` and a
  trace span — never presented as verified output. A double failure reports
  `status="error"` with both reasons.
- **AI-9 — investigation result cache** (`VF_INVESTIGATION_CACHE`, off by
  default): keys on question + project + gateway/budget fingerprint + corpus
  content-hash fingerprint, so hits are byte-equivalent to a fresh run and a
  changed corpus silently invalidates stale entries; `REQUIRES_APPROVAL` and
  errored runs are never cached; `/metrics` reports cache health.
- **AI-9 — feedback → eval review pool**: negative feedback lands in a review
  queue (`GET /api/v1/feedback/review`) with golden-escalation candidates, and
  `/metrics` counts the queue.
- **UX-9/10/11 — dashboard overhaul**: results badges, verdict-chip color key,
  loading/error states per section, keyboard + ARIA support, and responsive
  layout down to mobile widths; `/seed` endpoint onboarded so an empty deploy
  can self-populate the golden project.
- **S-6 — production-path test coverage**: 14 offline provider/gateway tests
  pin the retry/backoff, Retry-After handling, index-reordering, and fallback
  behavior of the real OpenAI/Ollama providers (not just mock mode).

### Changed

- **S-4 — process-safe stores**: `JsonlStore` acquires a pid-file lock around
  appends, recovers torn tails (crash mid-write) on startup, and merges unfinished
  writes from a crash-recovery sidecar — concurrent API + worker processes can no
  longer corrupt a store.
- **S-5 — per-request model budgets**: every investigation runs under a
  hard token/latency/call/cost budget (`VF_MAX_*`); on overrun the run ends as
  `INSUFFICIENT_EVIDENCE` with an abstention reason instead of overspending or a
  traceback, and the budget is reported through traces.
- **AI-7 — PII redaction is end-to-end now**: questions, retrieved chunk excerpts
  fed to agents, and final answers all pass the redactor; redaction counts are
  visible in traces and metrics.
- **S-7 — connector config is validated against the documented schema**: a typo in
  connector config is rejected at `POST /api/v1/sources` with an actionable 422
  instead of failing later as a sync job; the connector config schemas are now
  documented in `docs/api.md`.
- **AI-1/AI-2/AI-4 — measurements match reality**: citation precision now scores
  every citation against the actual evidence chunk (not just the presence of a
  chunk ID); embeddings are persisted once per chunk with a content-hash key and
  consistent RRF fusion; retrieval health metrics (empty-retrieval rate) were
  audited and dead code paths were removed.
- **AI-5/AI-6 — agent-loop controls**: verification failures trigger a bounded
  critique → re-retrieval loop (no infinite ping-pong); prompt registry versions
  are model-keyed so a prompt/model pair can no longer be shipped out of sync;
  agents cannot retroactively modify the final report.
- **UX-12/13/14 — error surfaces honestly**: synchronous API errors (422
  validation, 404s) return single-sentence human messages instead of raw
  tracebacks; `/metrics` exposes additional latency/cost/model_call aggregates
  for the dashboard.
- **AI-3 — production providers hardened**: OpenAI-compatible and Ollama
  providers retry 408/429/5xx with capped exponential backoff that honors
  `Retry-After` (including `0`), never retry other 4xx, limit output with
  `max_tokens`/`num_ctx`, and echo token usage for budget bookkeeping.

### Golden dataset

- Corpus grew from 9 → 10 documents; labeled cases from 14 → 17, adding
  adversarial categories (prompt injection, PII traps, citation-precision traps,
  multi-hop retrieval). Manifest (`evaluations/golden/manifest.json`) now carries
  sha256 for every corpus document. CI gate thresholds unchanged
  (`recall@5 ≥ 0.80`, `mrr ≥ 0.6`, `ndcg@5 ≥ 0.7`, `faithfulness ≥ 0.80`,
  `citation_precision ≥ 0.95`, abstention/contradiction/status `≥ 0.90`, zero
  empty-retrieval, zero forbidden-keyword violations).

### Docs and ops

- `docs/api.md` — full REST reference with long-running-job polling and connector
  config schemas; `docs/deployment.md` — local / Docker Compose / Helm guide with
  a production checklist; `docs/security.md` — threat model + auth position
  (no built-in auth — put an auth proxy in front of it).
- `infra/` — Dockerfile (editable install so prompt/evaluation data resolves
  from the source tree), `docker-compose.yml` (api + worker), Helm chart.
- `benchmarks/` — `trend.csv` + `latest.md` kept up to date by
  `scripts/benchmark.py`, scheduled weekly in CI.
- Notebook `retrieval_analysis.ipynb` refreshed against the 17-case corpus
  (previous stored outputs referenced the 14-case set).

## [0.1.0] - 2026-08-18

Initial release of VeriForge, an evidence-first autonomous RAGOps platform.

### Added

- **Ingestion** — 6 source connectors (file, URL, OpenAPI, GitHub repository, issues,
  pull requests); Markdown, OpenAPI, PDF, and text parsers; section-aware chunkers;
  content-hash idempotency; oversized-document guard (`VF_MAX_DOCUMENT_BYTES`, rejected
  rather than truncated).
- **Hybrid retrieval** — dense + BM25 with RRF fusion, cross-encoder-style rerank,
  evidence-graph expansion, freshness and authority boosts, and prompt-injection
  scanning of chunks at read time.
- **Agent pipeline** — 10 specialized agents orchestrated as a state machine (Intake,
  SourceSelector, Planner, Retriever, Researcher, Verifier, ContradictionAnalyst,
  Critic, ReportWriter, ActionAgent) with per-request budget enforcement (tokens,
  calls, latency, cost) and verdict statuses `SUPPORTED`, `PARTIALLY_SUPPORTED`,
  `CONTRADICTED`, `INSUFFICIENT_EVIDENCE`, and `REQUIRES_APPROVAL`.
- **Evidence graph and contradiction detection** — entities and relationships extracted
  at ingest with mandatory provenance; claim extraction and pairwise contradiction
  detection with temporal severity; honest abstention with explicit `abstention_reason`.
- **Evaluation** — golden dataset with a 9-document corpus and 14 labeled cases;
  11 metrics enforced as CI quality gates (`veriforge eval` exits non-zero on gate
  failure); offline, deterministic runs on the `mock` provider; persisted run-over-run
  reports.
- **API and dashboard** — FastAPI application covering projects, sources, sync jobs,
  search, investigations, traces, evaluations, feedback, health, and metrics; static
  evidence dashboard served at `/`.
- **Background worker** — `veriforge worker` (or `--once`) drains source syncs and
  evaluation jobs.
- **Security** — PII detection and redaction, secret scanning, prompt-injection
  heuristics, tool policy with human-approval gates; action tools
  (`repository_write`, `shell_execution`, `deployment_action`, `payment_action`)
  disabled by default.
- **Observability** — traces with spans per agent, cost accounting, feedback store,
  and metrics snapshot.
- **CLI and runtime** — `veriforge` command (`demo`, `ingest`, `investigate`, `search`,
  `serve`, `eval`, `worker`); environment-driven configuration with automatic `.env`
  loading; JSONL persistence under `VF_HOME`.
- **Documentation** — architecture, evaluation, and security docs; Apache-2.0 license.
