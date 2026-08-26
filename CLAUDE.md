# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

VeriForge is an evidence-first RAGOps platform: it investigates questions instead of generating answers — every claim must be cited to a chunk, contradictions are surfaced, and thin evidence produces an explicit abstention. `VeriForge.md` is the original project spec; `docs/` (architecture, evaluation, security) is the authoritative detailed documentation.

## Commands

```bash
pip install -e ".[dev,pdf]"        # dev install (pytest, ruff, pypdf)
python -m pytest tests/ -q         # full suite: unit + integration + API + security
python -m pytest tests/test_core.py -q                          # one file
python -m pytest tests/test_core.py::test_name -q               # one test
ruff check veriforge tests         # lint (line-length 112; E501/B008 ignored)

veriforge init "<name>"            # create a project
veriforge ingest <path> --project prj_demo  # ingest a local file or directory
veriforge demo                     # seed prj_demo with the golden corpus (idempotent)
veriforge search "<query>" --project prj_demo
veriforge investigate "<question>" # run an investigation end-to-end (--json for full result)
veriforge serve                    # API + dashboard at :8000 (Swagger at /docs)
veriforge worker [--once]          # drain background jobs (syncs, eval runs)
veriforge eval                     # golden eval; exits non-zero if any quality gate fails
python scripts/benchmark.py        # golden benchmark: appends benchmarks/trend.csv, writes latest.md (or: make benchmark)
```

A `Makefile` (install, test, lint, serve, worker, eval, benchmark, up/down for Docker Compose) wraps these for convenience; Windows users can call the CLI directly.

Smoke scripts in `scripts/` are end-to-end walkthroughs, not pytest: `smoke_cli.py`, `smoke_api.py`, `smoke_agents.py`, `smoke_retrieval.py`, `smoke_ingestion.py`, `smoke_eval.py`.

Python ≥3.11. pytest is configured with `asyncio_mode = "auto"`.

## Architecture

Everything composes around one **`Platform`** object (`veriforge/platform.py`, global via `get_platform()`): it owns the JSONL stores, retrieval pipeline, model gateway, tool policy, and the agent graph. The FastAPI app (`create_app(platform)`) and CLI are thin layers over it.

- **Persistence** — append-only `JsonlStore` files under `$VF_HOME` (default `.vf_data`): documents, chunks/index, graph, traces, jobs, projects, sources, evaluations, feedback, plus `raw/` audit copies. IDs are typed (`proj_`, `doc_`, `chunk_`, `inv_`, `trace_`, `job_`, `eval_`, `fp_` fingerprints) via `core/ids.py`. Settings (`core/config.py`) hydrate from env / `.env`; call `reset_settings()` after changing env vars.
- **Agent graph** — a state machine over `InvestigationState` (`veriforge/agents/`): intake → source_selector → planner → retriever → researcher → verifier → contradiction_analyst → critic → report_writer, with action_agent only when intent=action. Each agent records a trace span; agent prompts live in `veriforge/prompts/<agent>/v*.yaml` (versioned, pinned per task by `PromptRegistry`).
- **Verdict statuses** — `SUPPORTED | PARTIALLY_SUPPORTED | CONTRADICTED | INSUFFICIENT_EVIDENCE | REQUIRES_APPROVAL`. Abstention and contradiction are first-class measured outcomes, not failures.
- **Model gateway** — providers `mock` (default, deterministic offline task protocol), `openai`, `ollama`, swapped by `VF_MODEL_PROVIDER`. A per-request budget guard (calls/tokens/latency/cost, `VF_MAX_*`) aborts runs rather than overspend.
- **Retrieval** — dense + BM25 → RRF fusion → rerank → evidence-graph expansion → freshness/authority boosts; chunks pass a prompt-injection scan before reaching agents. BM25 index is rebuilt from the chunk store at startup (`Platform.load_index`).
- **Evidence graph** (`veriforge/graph/`) — entities/relationships extracted at ingest with mandatory provenance; `ContradictionDetector` compares claims pairwise (severity 0.55, +0.15 when conflicting claims are ≥1 day apart).
- **Security** — PII/secret redaction on inputs *and* outputs (`Platform._redact_outputs`), injection heuristics, and a `ToolPolicy` where action tools are disabled by default and require approval tokens; investigations implying actions stop at `REQUIRES_APPROVAL`.
- **Evaluation** — 17 golden cases + 11 metrics in `veriforge/evaluation/golden/`, CI quality gates enforced by `veriforge eval` / `POST /api/v1/evaluations/run` (see README table for thresholds).

## Repo artifacts beyond the code

- `docs/api.md` — full REST reference (routes, schemas, long-running-job polling, curl walkthrough); `docs/deployment.md` — local/Docker Compose/Helm guide + production checklist.
- `infra/` — `docker/Dockerfile`, `docker-compose.yml` (api + worker + reference postgres/qdrant/redis/minio; backing-service ports no longer host-published), `helm/veriforge/` chart (FR-017; secrets via `extraEnvFrom`).
- `veriforge/evaluation/golden/manifest.json` — dataset provenance (sha256 per corpus doc + case file); keep in sync when the corpus changes.
- `benchmarks/` — `trend.csv` (one row per benchmark run) + `latest.md`; refreshed by `scripts/benchmark.py` and the weekly `.github/workflows/benchmark.yml` (Mondays 04:30 UTC).
- `notebooks/retrieval_analysis.ipynb` — dense vs keyword vs hybrid analysis on the golden corpus (mock-embedder caveat included).

## Conventions that matter for changes

- **Mock mode is the reference behavior.** All tests, smoke scripts, and the golden eval run offline against the deterministic mock provider — keep it deterministic; don't introduce randomness or wall-clock dependence into mock outputs.
- **Temporal contradictions depend on the `<!-- updated_at: YYYY-MM-DD -->` marker** in the first line of corpus docs (parsers read it; the golden eval's contradiction cases rely on it).
- **Ingestion is idempotent by design**: `document_id = content_id("doc", "<project>|<uri>")`, change detection via content hash (`fp_…`). Unchanged re-ingests are no-ops; changed docs are de-indexed and re-chunked.
- **Documents over `VF_MAX_DOCUMENT_BYTES` are rejected, never truncated** — preserve this in ingestion changes.
- **Test isolation**: the `platform` fixture (tests/conftest.py) points `VF_HOME` at a tmp dir and calls `reset_settings()` before/after. New tests needing a seeded corpus use the `seeded` fixture (golden corpus in `prj_demo`).
- Key thresholds to know when touching verdict logic: `VF_CONFIDENCE_THRESHOLD` (0.55), `VF_SUPPORT_THRESHOLD` (0.5), contradiction severity base 0.55.
- If a change could affect quality, run `veriforge eval` — the gates (recall@5 ≥ 0.80, faithfulness ≥ 0.80, citation precision ≥ 0.95, abstention/contradiction/status ≥ 0.90, zero empty-retrieval and zero forbidden-keyword violations) are CI-enforced.
