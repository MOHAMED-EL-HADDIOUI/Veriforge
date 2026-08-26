# Deployment guide

VeriForge is local-first: a single Python process with JSONL persistence runs
the whole platform. Everything in this guide builds on that — Docker and
Kubernetes package the same process; they do not change its behavior.

For the HTTP surface see [docs/api.md](api.md). For the security model see
[docs/security.md](security.md).

## 1. Local development

Requires Python 3.11+.

```bash
pip install -e ".[dev,pdf]"

cp .env.example .env        # optional — defaults are mock/offline
veriforge demo              # seed prj_demo with the golden corpus (idempotent)
veriforge serve             # API + dashboard on :8000 (Swagger at /docs)
veriforge worker            # optional second terminal: drain background jobs
```

- **State** lives under `VF_HOME` (default `./.vf_data`): append-only JSONL
  stores (documents, chunks/index, graph, traces, jobs, projects, sources,
  evaluations, feedback) plus `raw/` audit copies. Back this directory up —
  it is the source of truth.
- **Config** is environment-driven; a `.env` in the working directory is
  loaded. Full variable list in `.env.example`.
- **Offline by default**: `VF_MODEL_PROVIDER=mock` runs a deterministic mock
  gateway — no API keys, no network. Tests, smoke scripts, `veriforge eval`
  and the CI quality gates all run this way.
- Switch providers with `VF_MODEL_PROVIDER=openai` (needs `OPENAI_API_KEY`,
  optional `OPENAI_BASE_URL`) or `ollama` (needs `OLLAMA_BASE_URL`).

The `Makefile` mirrors the common commands: `make install-dev test lint eval demo serve`.

## 2. Docker Compose

```bash
make up          # == docker compose -f infra/docker-compose.yml up -d --build
make down        # stop and remove the stack
```

Services:

| service | what it is |
| --- | --- |
| `api` | `veriforge serve` on port 8000, state on the `vf-data` volume |
| `worker` | `veriforge worker` sharing `vf-data`; drains source-sync and evaluation jobs |
| `postgres`, `qdrant`, `redis`, `minio` | reference stack for the scaled storage path (spec storage table). The JSONL runtime is self-contained and does not talk to these yet — they are provided ready-wired via `.env` (`POSTGRES_DSN`, `QDRANT_URL`, `REDIS_URL`, `MINIO_ENDPOINT`) for the provider-swap phase |

The image (`infra/docker/Dockerfile`) is `python:3.12-slim`, runs as a
non-root `veriforge` user, and uses an **editable install against the copied
source tree** — required because the prompt registry and the golden dataset
resolve `prompts/` and `evaluations/golden/` relative to the installed
package. A wheel install would detach those paths.

Environment for the containers comes from `../.env` if present (optional);
`VF_HOME=/data` is pinned to the shared volume. Health checks use `GET /health`.

## 3. Kubernetes (Helm)

The chart lives at `infra/helm/veriforge` (FR-017):

```bash
helm install veriforge infra/helm/veriforge \
  --set image.repository=your-registry/veriforge --set image.tag=0.1.0
```

- `deployment-api.yaml` — `veriforge serve`, liveness/readiness probes on
  `/health`, env from `values.env`, PVC mounted at `/data` (`VF_HOME=/data`).
- `deployment-worker.yaml` — `veriforge worker`, gated by `worker.enabled`.
- `service.yaml` — ClusterIP on port 8000 (configurable).
- `pvc.yaml` — 5Gi by default; the JSONL stores are the source of truth, so
  persistence should stay enabled outside throwaway clusters.
- `ingress.yaml` — opt-in (`ingress.enabled=true`); put authentication in
  front of it — the API itself has no built-in auth.

Key values: `image.*`, `api.replicas`, `api.service.type`, `worker.enabled`,
`persistence.{enabled,size,storageClass}`, `env` (map of VF_* vars),
`ingress.*`. Render without applying with `helm template`.

## 4. Production checklist

- **Model provider** — switch from mock: `VF_MODEL_PROVIDER=openai` +
  `OPENAI_API_KEY` (from your secret manager, never in values/`.env`
  committed to a repo), or `ollama` + `OLLAMA_BASE_URL`.
- **Budgets** — per-request guards abort runaway runs; tune to the provider:
  `VF_MAX_MODEL_CALLS` (12), `VF_MAX_TOTAL_TOKENS` (12000),
  `VF_MAX_LATENCY_SECONDS` (60).
- **Security** — keep `VF_PII_REDACTION=true` and `VF_INJECTION_SCAN=true`
  unless you have a measured reason not to. Action tools stay disabled until
  a sandboxed executor + approval tokens are wired (see `docs/security.md`).
  Terminate TLS and enforce API keys at a reverse proxy / gateway — the app
  trusts its network edge.
- **Persistence** — back up `$VF_HOME` (JSONL is append-only and the single
  source of truth); the BM25 index rebuilds from the chunk store at startup.
- **Worker** — the API runs job threads in-process; run `veriforge worker`
  alongside for durability across API restarts. One worker instance is the
  intended single-writer discipline.
- **Quality gates in CI** — `veriforge eval` exits non-zero on any gate
  failure; the repo's `.github/workflows/ci.yml` already runs it in the
  matrix. The weekly benchmark workflow publishes trend data under
  `benchmarks/` (`scripts/benchmark.py`).
- **Observability** — `GET /metrics` aggregates requests, tokens, cost,
  retrieval emptiness and feedback; set `OTEL_EXPORTER_OTLP_ENDPOINT` to
  export traces via OTLP.

## 5. What is intentionally deferred

Per the project spec ("avoid starting with Kubernetes"): Terraform/cloud IaC
and the PostgreSQL/Qdrant/Redis/MinIO storage adapters are the next phase.
The compose file ships those services ready-wired, and the storage layer is
isolated behind `JsonlStore` so the swap is contained. Everything needed for
a single-node production deployment is covered above without them.
