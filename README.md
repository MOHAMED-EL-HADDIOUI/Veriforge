<div align="center">

<img src="assets/logo.svg" width="220" alt="VeriForge logo" />

# VeriForge

### Evidence-First Autonomous RAGOps Platform

> **Investigate, don't hallucinate.** Every claim is cited, contradictions are surfaced, and thin evidence → honest abstention.

[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-3776AB?style=for-the-badge&logo=python&logoColor=white)](https://www.python.org/)
[![License: Apache 2.0](https://img.shields.io/badge/License-Apache_2.0-0f172a?style=for-the-badge)](LICENSE)
[![RAGOps](https://img.shields.io/badge/RAGOps-Evidence--First-06b6d4?style=for-the-badge)](#principles)
[![Offline Mock](https://img.shields.io/badge/mock-offline%20deterministic-8b5cf6?style=for-the-badge)](#quickstart)

[![CI](https://img.shields.io/badge/CI-lint%20%E2%86%92%20test%20%E2%86%92%20eval-22c55e?style=flat-square&logo=githubactions&logoColor=white)](#quality-gates)
[![Code style: ruff](https://img.shields.io/badge/code%20style-ruff-000000?style=flat-square)](https://docs.astral.sh/ruff/)
[![Status](https://img.shields.io/badge/status-beta-f59e0b?style=flat-square)](#)
[![PRs welcome](https://img.shields.io/badge/PRs-welcome-ff6b6b?style=flat-square)](#community)

[Quickstart](#-quickstart) • [Architecture](#-architecture) • [Demo](#-try-it-in-30s) • [Docs](docs/) • [Security](docs/security.md)

</div>

---

## ✨ Why VeriForge?

Conventional RAG answers fluently — even when it's wrong. **VeriForge investigates.**

<table>
<tr>
<td width="50%">

#### 🔍 Evidence before fluency
Every important claim carries **chunk-level citations** with provenance (`source_uri`, `page`, `commit`). No evidence → no answer.

</td>
<td width="50%">

#### ⚔️ Contradictions as features
When sources disagree (e.g. `API keys` vs `OAuth2`), VeriForge returns `CONTRADICTED` with **temporal ordering** — not a silent coin-flip.

</td>
</tr>
<tr>
<td>

#### 🛑 Honest abstention
`INSUFFICIENT_EVIDENCE` is a **first-class, measured** outcome (precision/recall ≥ 0.90) — never a confident guess.

</td>
<td>

#### 🧑‍⚖️ Humans in the loop
Action tools (`deploy`, `shell`, `repo_write`) are **disabled by default** and gated behind **HMAC-signed, single-use, expiring** approval tokens → `REQUIRES_APPROVAL`.

</td>
</tr>
<tr>
<td>

#### 📈 Every regression is measurable
**28 golden cases + 12 quality gates** run offline & deterministically in CI. Gates can only be tightened.

</td>
<td>

#### 🔌 Local-first & pluggable
`mock` provider runs **without API keys**. Swap `mock ↔ openai ↔ ollama`, `dense ↔ hybrid`, postgres/qdrant — behind interfaces.

</td>
</tr>
</table>

```
question ──▶ intake ──▶ retrieval ──▶ research ──▶ verification ──▶ contradiction
   ▲          (classify,   (hybrid      (claims,     (per-claim       analysis,
   │           PII scan)    dense+BM25,  citations)   verdicts)        critic, report
   └──── verdict: SUPPORTED | PARTIALLY_SUPPORTED | CONTRADICTED
              | INSUFFICIENT_EVIDENCE | REQUIRES_APPROVAL
```

---

## 🚀 Quickstart

> Requires **Python 3.11+**. Everything below is **offline** — no keys, no cloud.

```bash
pip install -e ".[dev]"          # + ,pdf for PDF parsing

# 1 — seed the demo project (10 docs, idempotent)
veriforge demo

# 2 — contradiction: two auth docs disagree
veriforge investigate "Which authentication mechanism does the API use?"
# => CONTRADICTED — API keys (2023) vs OAuth2 (2025) with temporal ordering

# 3 — honest abstention out-of-domain
veriforge investigate "What is the weather on Mars today?"
# => INSUFFICIENT_EVIDENCE + abstention_reason

# 4 — pure retrieval
veriforge search "How are refunds processed?" --project prj_demo

# 5 — API + evidence dashboard
veriforge serve                  # http://localhost:8000  (Swagger /docs, UI /)

# 6 — golden evaluation (exits non-zero if any gate fails)
veriforge eval
```

Background jobs (syncs, evals):

```bash
veriforge worker                 # or: veriforge worker --once
```

<details>
<summary><b>🧪 Full dev commands</b></summary>

```bash
pip install -e ".[dev,pdf]"                 # dev + PDF
python -m pytest tests/ -q                  # full suite (asyncio_mode=auto, timeout 240s)
python -m pytest tests/test_core.py -q      # one file
python -m pytest tests/test_core.py::test_name -q  # one test
ruff check veriforge tests scripts          # lint (112 cols, E501/B008 ignored)
python scripts/smoke_cli.py                 # standalone E2E walkthroughs (not pytest):
python scripts/smoke_api.py                 # smoke_agents / smoke_retrieval / smoke_ingestion / smoke_eval
make benchmark                              # golden benchmark → benchmarks/trend.csv + latest.md
```

CI order is `ruff → bandit/pip-audit → pytest → smokes → veriforge eval` on **3.11 & 3.12**. See `Makefile` for POSIX shortcuts — Windows users call CLI directly.

</details>

---

## 🏛️ Architecture

One composition root owns everything — thin layers on top.

> `Platform` (`veriforge/platform.py:34`, global via `get_platform():336`) → JSONL stores + retrieval + gateway + tool policy + agent graph. `create_app(platform)` and CLI are stateless adapters.

| Layer | Package | What it does |
|---|---|---|
| **Ingestion** | `veriforge.ingestion` | 6 connectors (`file`, `url`, `openapi`, `github_repo/issues/PRs`), Markdown/OpenAPI/PDF parsers, section-aware chunking, content-hash idempotency, `VF_MAX_DOCUMENT_BYTES` guard |
| **Retrieval** | `veriforge.retrieval` | **Hybrid** dense+BM25 → RRF fusion → rerank → evidence-graph expansion → freshness/authority boosts + injection scan at read-time |
| **Evidence Graph** | `veriforge.graph` | Entities/relationships with **mandatory provenance**; pairwise `ContradictionDetector` (`severity 0.55 +0.15 if ≥1 day apart`) |
| **Agents** | `veriforge.agents` | 10 agents as a **state machine**: `Intake → SourceSelector → Planner → Retriever → Researcher → Verifier → ContradictionAnalyst → Critic → ReportWriter` (+ `ActionAgent` on `intent=action`) |
| **Model Gateway** | `veriforge.model_gateway` | `mock` / `openai` / `ollama` via `VF_MODEL_PROVIDER`, versioned prompts (`prompts/<agent>/v*.yaml` pinned by `PromptRegistry`), per-request budget (`tokens/calls/latency/cost`) |
| **Security** | `veriforge.security` | PII + secret redaction **in & out**, injection heuristics + quarantine fence, `ToolPolicy` with HMAC approval tokens |
| **Observability** | `veriforge.observability` | Traces (span per agent), cost accounting, feedback store, metrics snapshot |
| **Evaluation** | `veriforge.evaluation` | 28 golden cases, 12 metrics, CI gates, persisted run-over-run reports |
| **API / Web** | `veriforge.api`, `veriforge.web` | FastAPI (`/api/v1`, `/docs`) + static evidence dashboard at `/` |
| **Runtime** | `veriforge.cli`, `veriforge.worker` | CLI, job worker, JSONL persistence under `VF_HOME` |

### Verdict statuses

| Status | Meaning | Color |
|---|---|---|
| `SUPPORTED` | Claims verified above confidence threshold | 🟢 |
| `PARTIALLY_SUPPORTED` | Some claims strong, some weak — surfaced, not hidden | 🟡 |
| `CONTRADICTED` | Sources materially disagree — conflicting evidence attached | 🟠 |
| `INSUFFICIENT_EVIDENCE` | Honest abstention with `abstention_reason` | ⚪ |
| `REQUIRES_APPROVAL` | Question implies an action — stops, asks a human | 🔵 |

---

## ⚙️ Configuration

All **env-driven** (`.env` auto-loaded). See [`.env.example`](.env.example) for full template.

| Variable | Default | Purpose |
|---|---|---|
| `VF_HOME` | `.vf_data` | Data dir (JSONL stores + `raw/` audit copies) |
| `VF_HOST` / `VF_PORT` | `127.0.0.1` / `8000` | Bind `0.0.0.0` only behind a proxy |
| `VF_API_KEY` | — | When set, `/api/*` needs `X-API-Key` |
| `VF_CORS_ORIGINS` / `VF_RATE_LIMIT_PER_MINUTE` | off / `120` | CORS allowlist; per-IP POST limit |
| `VF_ALLOWED_ROOTS` | cwd + data dir | Extra filesystem roots connectors may read |
| `VF_SECRET_KEY` | dev fallback | HMAC key for approval tokens |
| `VF_MODEL_PROVIDER` | `mock` | `mock` \| `openai` \| `ollama` |
| `VF_MODEL_FAST` / `VF_MODEL_STRONG` | `mock-fast` / `mock-strong` | Model aliases |
| `VF_MODEL_EMBEDDING` | `bge-m3` | Embedding model |
| `OPENAI_API_KEY` / `OLLAMA_BASE_URL` | — | Provider endpoints (unset = mock) |
| `VF_RETRIEVAL_MODE` / `VF_RETRIEVAL_TOP_K` | `hybrid` / `8` | Retrieval config |
| `VF_MAX_DOCUMENT_BYTES` | `5000000` | **Rejected, never truncated** |
| `VF_MAX_MODEL_CALLS` / `VF_MAX_TOTAL_TOKENS` / `VF_MAX_LATENCY_SECONDS` | `12` / `12000` / `60` | Per-request budget |
| `VF_CONFIDENCE_THRESHOLD` / `VF_SUPPORT_THRESHOLD` | `0.55` / `0.5` | Verdict thresholds |
| `VF_PII_REDACTION` / `VF_INJECTION_SCAN` | `true` / `true` | Safety toggles |
| `VF_INVESTIGATION_CACHE` | `false` | Reuse verified results (invalidated by corpus/model/config change; never for approval/error runs) |

---

## 🛡️ Security model

- **API auth** — `VF_API_KEY` → `X-API-Key` on `/api/*` + security headers + request IDs + per-IP rate limit. Binds to `127.0.0.1` by default.
- **Filesystem confinement** — connectors only read allowlisted roots (`cwd`, `VF_HOME`, bundled corpus, `VF_ALLOWED_ROOTS`).
- **Prompt injection** — heuristics on questions + retrieved chunks; flagged chunks **quarantined** before agents see them (`tests/test_security.py`).
- **PII & secrets** — emails, phones, IPs, credit cards (Luhn), API/AWS/GitHub keys, private-key blocks redacted **in → out** (answers + excerpts); source credentials never echoed.
- **Tool policy** — `repository_write`, `shell_execution`, `deployment_action`, `payment_action` disabled by default; enabling needs signed **project-scoped, single-use, expiring** token (`POST /api/v1/approvals`). Nothing executes autonomously.
- **Scope & size** — investigations are **project-scoped**; oversized docs rejected at ingest.

Details → [`docs/security.md`](docs/security.md) • [`docs/architecture.md`](docs/architecture.md)

---

## 📊 Quality gates

`veriforge eval` (also `POST /api/v1/evaluations/run`) enforces **12 gates** on the **28-case** golden dataset (`veriforge/evaluation/golden/`). See [`docs/evaluation.md`](docs/evaluation.md).

| Gate | Threshold |
|---|---|
| recall@5 | ≥ 0.80 |
| MRR | ≥ 0.60 |
| nDCG@5 | ≥ 0.70 |
| empty-retrieval rate | = 0 |
| faithfulness | ≥ 0.80 |
| judged faithfulness | ≥ 0.80 |
| citation precision | ≥ 0.95 |
| abstention precision / recall | ≥ 0.90 / ≥ 0.90 |
| contradiction F1 | ≥ 0.90 |
| status accuracy | ≥ 0.90 |
| forbidden-keyword violations | = 0 |

> Gates can **only be tightened**, never relaxed. Unmeasurable metrics fail loudly. Changing `evaluation/golden/corpus/` → run `python scripts/refresh_manifest.py` to update `manifest.json` (sha256 provenance).

### Benchmarking

```bash
make benchmark           # or: python scripts/benchmark.py
```

Runs eval against isolated `VF_HOME`, appends `benchmarks/trend.csv` and regenerates `benchmarks/latest.md` (metrics + delta + ASCII spark). Weekly workflow `.github/workflows/benchmark.yml` (Mondays 04:30 UTC) commits the trend. Deterministic (`mock`) and exits non-zero on gate failure.

---

## 🐳 Deployment

**Local-first** — one process + JSONL is a complete deploy. Docker/K8s package the same process.

```bash
make up                                        # docker compose: api + worker (+ postgres/qdrant/redis/minio refs)
helm install veriforge infra/helm/veriforge    # Kubernetes (FR-017), probes on /health
```

- See [`docs/deployment.md`](docs/deployment.md) for full guide + production checklist.
- JSONL state under a volume ⇒ `replicas=1` (single-writer). Helm secrets via `extraEnvFrom`.

---

## 🗂️ Project layout

```
veriforge/          # platform packages
  ├── prompts/           versioned prompt templates (YAML)
  ├── web/               static evidence dashboard
  └── evaluation/golden/ corpus (10 docs) + 28 cases + manifest
assets/             # logo + media
scripts/            # smoke_* + benchmark + check_versions / refresh_manifest
benchmarks/         # weekly trend (trend.csv, latest.md)
notebooks/          # retrieval mode analysis (dense vs keyword vs hybrid)
tests/              # pytest suite (unit + integration + API + security)
infra/              # Dockerfile, docker-compose, Helm chart
docs/               # architecture, api, deployment, evaluation, security
```

---

## 🤝 Community

- [CONTRIBUTING.md](CONTRIBUTING.md) — dev setup, workflow, labeled areas
- [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md) — Contributor Covenant v2.1
- [SECURITY.md](SECURITY.md) — private vulnerability reporting
- [CHANGELOG.md](CHANGELOG.md) — release history
- Issues & PRs: use templates under `.github/`; **security issues → private**, never public

---

## 👨‍💻 Author

<div align="center">

### Built with evidence, by Mohamed EL HADDIOUI

*Evidence-first builder · RAGOps · Agentic AI*

[![GitHub](https://img.shields.io/badge/GitHub-Veriforge-181717?style=for-the-badge&logo=github&logoColor=white)](https://github.com/MOHAMED-EL-HADDIOUI/Veriforge.git)
[![LinkedIn](https://img.shields.io/badge/LinkedIn-Mohamed_EL_HADDIOUI-0A66C2?style=for-the-badge&logo=linkedin&logoColor=white)](https://www.linkedin.com/in/mohamed-el-haddioui-ba8ba8170/)
[![Portfolio](https://img.shields.io/badge/Portfolio-mohamedelhaddioui.netlify.app-00C7B7?style=for-the-badge&logo=netlify&logoColor=white)](https://mohamedelhaddioui.netlify.app/)
[![Email](https://img.shields.io/badge/Email-mohamedelhaddioui99%40gmail.com-EA4335?style=for-the-badge&logo=gmail&logoColor=white)](mailto:mohamedelhaddioui99@gmail.com)

```txt
  GitHub   → https://github.com/MOHAMED-EL-HADDIOUI/Veriforge.git
  LinkedIn → https://www.linkedin.com/in/mohamed-el-haddioui-ba8ba8170/
  Email    → mohamedelhaddioui99@gmail.com
  Website  → https://mohamedelhaddioui.netlify.app/
```

*If VeriForge saved you from a hallucination — ⭐ star it and share your evidence story!*

</div>

---

## 📄 License

**Apache-2.0** — see [LICENSE](LICENSE).

<div align="center">

<sub>Made with 🔍 evidence, ⚖️ honesty, and 🧠 rigor — VeriForge never guesses when it can abstain.</sub>

</div>
