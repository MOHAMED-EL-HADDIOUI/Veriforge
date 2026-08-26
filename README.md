# VeriForge — Evidence-First Autonomous RAGOps Platform

VeriForge is an open-source, evidence-first RAGOps platform. Instead of generating fluent
answers from retrieved text, it **investigates questions**: every claim must be grounded in
a cited chunk, contradictions between sources are surfaced (not smoothed over), and when the
evidence is thin the system abstains — it never hallucinates confidence it does not have.

```
question ──▶ intake ──▶ retrieval ──▶ research ──▶ verification ──▶ contradiction
   ▲          (classify,   (hybrid      (claims,     (per-claim       analysis,
   │           PII scan)    dense+BM25,  citations)   verdicts)        critic, report
   └──── verdict: SUPPORTED | PARTIALLY_SUPPORTED | CONTRADICTED
              | INSUFFICIENT_EVIDENCE | REQUIRES_APPROVAL
```

## Principles

1. **Evidence first.** A supported claim carries citations with chunk-level provenance.
   No evidence, no answer — the platform abstains with an explicit reason.
2. **Contradictions are features.** When sources disagree (e.g. an older design doc says
   API keys while the current security policy says OAuth2), VeriForge reports
   `CONTRADICTED` with the conflicting evidence and temporal ordering, instead of picking
   one side silently.
3. **Honest abstention.** `INSUFFICIENT_EVIDENCE` is a first-class, measured outcome with
   its own precision/recall in the evaluation harness.
4. **Actions require humans.** Action tools (deploys, shell, repo writes, payments) are
   disabled by policy and gated behind explicit human approval tokens. Investigations stop
   at `REQUIRES_APPROVAL`.
5. **Every regression is measurable.** A golden dataset with 28 cases and 12 quality gates
   runs offline, deterministically, and is enforced in CI.

## Quickstart

Requires Python 3.11+. The default model gateway is a deterministic offline mock —
no API keys needed to run everything below.

```bash
pip install -e ".[dev]"

# 1. Seed the demo project with the golden corpus (10 docs, idempotent)
veriforge demo

# 2. Investigate — surfaces a temporal contradiction between two auth docs
veriforge investigate "Which authentication mechanism does the API use?"
#    => CONTRADICTED: sources materially disagree (API keys vs OAuth2)

# 3. Honest abstention on out-of-domain questions
veriforge investigate "What is the weather on Mars today?"
#    => INSUFFICIENT_EVIDENCE

# 4. Pure retrieval
veriforge search "How are refunds processed?" --project prj_demo

# 5. Serve the API + evidence dashboard
veriforge serve            # http://localhost:8000 (Swagger at /docs, UI at /)

# 6. Run the golden evaluation with quality gates
veriforge eval             # exits non-zero if any gate fails
```

Background jobs (source syncs, evaluation runs) are drained by:

```bash
veriforge worker           # or: veriforge worker --once
```

## Architecture

| Layer | Package | Highlights |
| --- | --- | --- |
| Ingestion | `veriforge.ingestion` | 6 connectors (file, URL, OpenAPI, GitHub repo/issues/PRs), Markdown/OpenAPI/PDF/text parsers, section-aware chunkers, content-hash idempotency, oversized-document guard |
| Retrieval | `veriforge.retrieval` | Hybrid dense + BM25 with RRF fusion, cross-encoder-style rerank, evidence-graph expansion, freshness + authority boosts, prompt-injection scan at read time |
| Evidence graph | `veriforge.graph` | Entities/relationships extracted at ingest with mandatory provenance; claim extraction and pairwise contradiction detection with temporal severity |
| Agents | `veriforge.agents` | 10 specialized agents orchestrated as a state machine: Intake, SourceSelector, Planner, Retriever, Researcher, Verifier, ContradictionAnalyst, Critic, ReportWriter, ActionAgent |
| Model gateway | `veriforge.model_gateway` | Pluggable providers (`mock`, `openai`, `ollama`), prompt registry with versioned templates, per-request budget enforcement (tokens, calls, latency, cost) |
| Security | `veriforge.security` | PII detection/redaction, secret scanning, prompt-injection heuristics, tool policy with human-approval gates |
| Observability | `veriforge.observability` | Traces with spans per agent, cost accounting, feedback store, metrics snapshot |
| Evaluation | `veriforge.evaluation` | 28 golden cases, 12 metrics, CI quality gates, persisted run-over-run reports |
| API | `veriforge.api` | FastAPI: projects, sources, sync jobs, search, investigations, traces, evaluations, feedback, health, metrics |
| Web UI | `veriforge.web` | Static evidence dashboard served by the API at `/` |
| Runtime | `veriforge.cli`, `veriforge.worker` | CLI entrypoint, background job worker, JSONL persistence under `VF_HOME` |

### Verdict statuses (§7.9)

| Status | Meaning |
| --- | --- |
| `SUPPORTED` | Claims verified against cited evidence above the confidence threshold |
| `PARTIALLY_SUPPORTED` | Some claims verified, others weaker — surfaced, not hidden |
| `CONTRADICTED` | Retrieved sources materially disagree; conflicting evidence attached |
| `INSUFFICIENT_EVIDENCE` | Honest abstention with an explicit `abstention_reason` |
| `REQUIRES_APPROVAL` | The question implies an action; the platform stops and asks a human |

## Configuration

Everything is environment-driven (`.env` in the working directory is loaded automatically).

| Variable | Default | Purpose |
| --- | --- | --- |
| `VF_HOME` | `.vf_data` | Data directory (JSONL stores + raw audit copies) |
| `VF_HOST` / `VF_PORT` | `127.0.0.1` / `8000` | API bind address (bind `0.0.0.0` only behind a proxy) |
| `VF_API_KEY` | — | When set, `/api/*` requires an `X-API-Key` header |
| `VF_CORS_ORIGINS` / `VF_RATE_LIMIT_PER_MINUTE` | off / `120` | Opt-in CORS allowlist; per-IP POST rate limit |
| `VF_ALLOWED_ROOTS` | cwd + data dir | Extra filesystem roots the file/OpenAPI connectors may read |
| `VF_SECRET_KEY` | dev fallback | HMAC key signing human-approval tokens |
| `VF_MODEL_PROVIDER` | `mock` | `mock` \| `openai` \| `ollama` |
| `VF_MODEL_FAST` / `VF_MODEL_STRONG` | `mock-fast` / `mock-strong` | Model aliases for the gateway |
| `VF_MODEL_EMBEDDING` | `bge-m3` | Embedding model name |
| `OPENAI_API_KEY` / `OPENAI_BASE_URL` / `OLLAMA_BASE_URL` | — | Provider endpoints (leave unset for mock) |
| `VF_RETRIEVAL_MODE` | `hybrid` | `dense` \| `keyword` \| `hybrid` |
| `VF_RETRIEVAL_TOP_K` | `8` | Retrieval depth per investigation |
| `VF_MAX_DOCUMENT_BYTES` | `5000000` | Ingestion size guard (rejected, not truncated) |
| `VF_MAX_MODEL_CALLS` / `VF_MAX_TOTAL_TOKENS` / `VF_MAX_LATENCY_SECONDS` | `12` / `12000` / `60` | Per-request budget |
| `VF_CONFIDENCE_THRESHOLD` | `0.55` | Minimum confidence for a supported answer |
| `VF_SUPPORT_THRESHOLD` | `0.5` | Minimum retrieval score to consider evidence sufficient |
| `VF_PII_REDACTION` | `true` | Scrub PII from inputs and outputs |
| `VF_INJECTION_SCAN` | `true` | Scan retrieved chunks and questions for prompt injection |
| `VF_INVESTIGATION_CACHE` | `false` | Reuse verified results for repeated read-only questions; invalidated by any corpus, model, or config change. Approval-bound and errored runs are never cached. |

## Quality gates

`veriforge eval` (and `POST /api/v1/evaluations/run`) enforces these gates on the golden
dataset — see [`docs/evaluation.md`](docs/evaluation.md) for metric definitions.

| Gate | Threshold |
| --- | --- |
| recall@5 | ≥ 0.80 |
| MRR | ≥ 0.60 |
| nDCG@5 | ≥ 0.70 |
| empty-retrieval rate | = 0 |
| faithfulness | ≥ 0.80 |
| judged faithfulness (model entailment) | ≥ 0.80 |
| citation precision | ≥ 0.95 |
| abstention precision / recall | ≥ 0.90 / ≥ 0.90 |
| contradiction F1 | ≥ 0.90 |
| status accuracy | ≥ 0.90 |
| forbidden-keyword violations | = 0 |

## Benchmarking

`scripts/benchmark.py` runs the golden evaluation against a fresh, isolated `VF_HOME`
and publishes run-over-run trend data (spec §12):

- `benchmarks/trend.csv` — one row per run: retrieval quality, citation precision,
  abstention, contradiction F1, latency, gate results (appended, deduped by run id).
- `benchmarks/latest.md` — gates, metrics table, delta vs the previous run,
  per-category breakdown, and an ASCII trend spark over the last runs.

The run is fully offline and deterministic (mock provider), and exits non-zero if any
quality gate fails. A weekly GitHub Actions workflow (`.github/workflows/benchmark.yml`,
Mondays 04:30 UTC + manual trigger) runs it and commits the trend back to the branch;
the CI matrix additionally enforces `veriforge eval` on every PR.

```bash
make benchmark            # or: python scripts/benchmark.py
```

## Security model

- **API auth** — set `VF_API_KEY` to require an `X-API-Key` header on `/api/*`;
  requests get security headers, request IDs and a per-IP rate limit. The server
  binds to `127.0.0.1` unless told otherwise.
- **Filesystem confinement** — the file/OpenAPI connectors only read paths under
  the allowlisted roots (cwd, `VF_HOME`, the bundled corpus, `VF_ALLOWED_ROOTS`).
- **Prompt injection** — heuristic scanning of questions and retrieved chunks; flagged
  chunks are quarantined before they reach the agents (covered by `tests/test_security.py`).
- **PII & secrets** — emails, phone numbers, IP addresses, credit cards (Luhn-checked),
  API keys, AWS keys, GitHub tokens and private-key blocks are redacted on the way in
  (questions) *and* on the way out (answers, citation excerpts); source credentials
  are never echoed back by the API.
- **Tool policy** — `repository_write`, `shell_execution`, `deployment_action`, and
  `payment_action` are disabled by default; enabling them additionally requires a
  signed, project-scoped, single-use, expiring approval token (`POST /api/v1/approvals`
  mints one). Investigations that imply actions return `REQUIRES_APPROVAL` with the
  proposed action attached — nothing executes autonomously.
- **Scope & size** — investigations are scoped to one project; oversized documents are
  rejected at ingestion.

Details in [`docs/security.md`](docs/security.md).

## Deployment

Local-first: one process + JSONL persistence is a complete deployment. Docker and
Kubernetes package the same process — see [`docs/deployment.md`](docs/deployment.md)
for the full guide and production checklist.

```bash
make up                   # docker compose: API + worker (+ reference postgres/qdrant/redis/minio)
helm install veriforge infra/helm/veriforge   # Kubernetes (FR-017), probes on /health
```

## Development

```bash
pip install -e ".[dev,pdf]"
python -m pytest tests/ -q          # 104 tests: unit + integration + API + security
python scripts/smoke_cli.py          # end-to-end CLI walkthrough
python scripts/smoke_api.py          # end-to-end API walkthrough
ruff check veriforge tests
```

Layout:

```
veriforge/          platform packages (see Architecture table)
                    ├── prompts/           versioned prompt templates (YAML)
                    ├── web/               static evidence dashboard
                    └── evaluation/golden/ golden corpus + 17 labeled cases + provenance manifest
scripts/            smoke tests + benchmark (retrieval, ingestion, agents, eval, api, cli)
benchmarks/         weekly benchmark trend (trend.csv, latest.md)
notebooks/          retrieval mode analysis (dense vs keyword vs hybrid)
tests/              pytest suite
infra/              Dockerfile, docker-compose, Helm chart
docs/               architecture, api, deployment, evaluation, security
```

## Community

- [CONTRIBUTING.md](CONTRIBUTING.md) — dev setup, workflow, labeled contribution areas
- [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md) — Contributor Covenant v2.1
- [SECURITY.md](SECURITY.md) — private vulnerability reporting
- [CHANGELOG.md](CHANGELOG.md) — release history
- Issues & PRs: use the templates under `.github/`; report security issues
  privately per SECURITY.md, never as public issues.

## License

Apache-2.0 — see [LICENSE](LICENSE).
