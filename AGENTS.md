# AGENTS.md

VeriForge is an evidence-first RAGOps platform: it investigates questions instead of generating answers — every claim must be cited to a chunk, contradictions are surfaced, and thin evidence produces `INSUFFICIENT_EVIDENCE` (never a confident guess). `VeriForge.md` is the original spec; `docs/` holds the authoritative detailed docs.

## Commands

```bash
pip install -e ".[dev,pdf]"              # dev install (add ,security for bandit/pip-audit)
python -m pytest tests/ -q               # full suite (asyncio_mode=auto, timeout 240s)
python -m pytest tests/test_core.py -q   # one file
python -m pytest tests/test_core.py::test_name -q  # one test
ruff check veriforge tests scripts       # lint — line-length 112, E501/B008 ignored (pyproject.toml:64)

veriforge init "<name>"                  # create a project
veriforge ingest <path> --project prj_demo  # ingest file or directory
veriforge demo                           # seed prj_demo with golden corpus (idempotent, 10 docs)
veriforge search "<query>" --project prj_demo
veriforge investigate "<question>"       # end-to-end (--json for full result)
veriforge serve                          # API + dashboard at :8000 (Swagger /docs)
veriforge worker [--once]                # drain background jobs (syncs, eval runs)
veriforge eval                           # golden eval — exits non-zero if any gate fails
python scripts/benchmark.py              # benchmark: appends benchmarks/trend.csv, writes latest.md
```

- CI order is enforced: `ruff` → `bandit`/`pip-audit` → `pytest` → smoke scripts → `veriforge eval` on Python 3.11 and 3.12 (`ci.yml:16`, `harness.py:28`). Run all three before claiming done.
- Smoke scripts are not pytest — run directly: `smoke_cli.py`, `smoke_api.py`, `smoke_agents.py`, `smoke_retrieval.py`, `smoke_ingestion.py`, `smoke_eval.py` (`scripts/`).
- `Makefile` wraps these for POSIX shells; Windows users call the CLI/pytest directly.
- Everything runs offline by default: `VF_MODEL_PROVIDER=mock` (deterministic), no API keys needed.

## Architecture

Single composition root: `Platform` (`veriforge/platform.py:34`, process-wide via `get_platform():336`) owns JSONL stores, retrieval pipeline, model gateway, tool policy, and the agent graph. FastAPI (`create_app(platform)`) and CLI are thin layers over it.

- **Persistence** — append-only `JsonlStore` files under `$VF_HOME` (default `.vf_data`, `core/config.py:92`): documents, chunks/index, graph, traces, jobs, projects, sources, evaluations, feedback, plus `raw/` audit copies. Typed IDs (`proj_`, `doc_`, `chunk_`, `inv_`, `trace_`, `job_`, `eval_`, `fp_`) via `core/ids.py:18`. Settings hydrate from env/`.env` (`core/config.py:159`); call `reset_settings()` after changing env vars in-process. Cross-process RMW uses `JsonlStore.transactional_update` with pid-file lock; vectors persist on chunk rows and are re-embedded only when missing or model-mismatched (`platform.py:89`).
- **Agent graph** — state machine over `InvestigationState` (`agents/graph.py:1`): `intake → planner → source_selector → retriever → researcher → contradiction_analyst → verifier → critic → report_writer` (plus `action_agent` only when intent=action; critic can loop back to retriever). Each agent records a trace span; prompts live in `veriforge/prompts/<agent>/v*.yaml` pinned at startup by `PromptRegistry`.
- **Verdict statuses** — `SUPPORTED | PARTIALLY_SUPPORTED | CONTRADICTED | INSUFFICIENT_EVIDENCE | REQUIRES_APPROVAL`. Abstention and contradiction are first-class measured outcomes; genuine bugs set `internal_error` → HTTP 500.
- **Retrieval** — dense + BM25 → RRF fusion → rerank → evidence-graph expansion → freshness/authority boosts; chunks pass injection scan before reaching agents. BM25 index is rebuilt from chunk store at startup (`Platform.load_index:89`).
- **Evidence graph** — entities/relationships extracted at ingest with mandatory provenance; `ContradictionDetector` compares claims pairwise (severity base 0.55, +0.15 when ≥1 day apart); de-indexing a chunk prunes graph rows whose only provenance was that chunk (`platform.py:149`).
- **Security** — optional API-key auth (`VF_API_KEY`), localhost-default bind, connector root allowlist (`VF_ALLOWED_ROOTS`), PII/secret redaction on inputs *and* outputs (`platform.py:304`), injection heuristics with quarantine fence, `ToolPolicy` with HMAC-signed project-scoped expiring single-use approval tokens (`POST /api/v1/approvals`). Investigations implying actions stop at `REQUIRES_APPROVAL`.
- **Investigation cache** — off by default, opt-in via `VF_INVESTIGATION_CACHE=true` (`core/config.py:82`); invalidated by any corpus/model/config change; approval-bound and errored runs are never cached (`platform.py:186`).

## Conventions that matter

- **Mock is the reference.** All tests, smoke scripts, and the golden eval run offline against the deterministic mock provider — keep it deterministic; no randomness or wall-clock dependence in mock outputs.
- **Temporal contradictions depend on `<!-- updated_at: YYYY-MM-DD -->`** in the first line of corpus docs (`ingestion/pipeline.py:53`). Golden eval's contradiction cases rely on it (e.g. `docs/auth-legacy.md` vs `docs/security.md`).
- **Ingestion is idempotent**: `document_id = content_id("doc", "<project>|<uri>")` (`core/ids.py:29`), change detection via content hash (`fp_…`). Unchanged re-ingests are no-ops; changed docs are de-indexed and re-chunked.
- **Oversized documents are rejected, never truncated** (`VF_MAX_DOCUMENT_BYTES=5000000`, `core/config.py:67`).
- **Test isolation**: `platform` fixture (`tests/conftest.py:18`) points `VF_HOME` at a tmp dir and calls `reset_settings()` before/after; use `seeded` fixture for tests needing the golden corpus in `prj_demo`.
- **Thresholds** when touching verdict logic: `VF_CONFIDENCE_THRESHOLD=0.55`, `VF_SUPPORT_THRESHOLD=0.5` (`core/config.py:58`), contradiction severity base 0.55.
- **No repo-level `opencode.json`** — OpenCode config lives at `~/.config/opencode/opencode.json`; no `AGENTS.md` overrides via `instructions` field.

## Quality gates

If a change could affect retrieval or verdict quality, run `veriforge eval`. Gates are CI-enforced on the 28-case golden dataset (`veriforge/evaluation/golden/golden_v1.jsonl`, corpus in `evaluation/golden/corpus/`). `DEFAULT_GATES` in `evaluation/harness.py:28` — gates may only be tightened, never relaxed; unmeasurable metrics fail loudly.

| Gate | Threshold |
|---|---|
| recall@5 | ≥ 0.80 |
| MRR | ≥ 0.60 |
| nDCG@5 | ≥ 0.70 |
| empty-retrieval rate | = 0 |
| faithfulness | ≥ 0.80 |
| judged_faithfulness | ≥ 0.80 |
| citation precision | ≥ 0.95 |
| abstention precision/recall | ≥ 0.90 / ≥ 0.90 |
| contradiction F1 | ≥ 0.90 |
| status accuracy | ≥ 0.90 |
| forbidden-keyword violations | = 0 |

Changing anything under `veriforge/evaluation/golden/corpus/` requires updating `manifest.json` (sha256 provenance — run `python scripts/refresh_manifest.py`).

## Bundled assets & deployment

- `prompts/`, `web/`, and the golden dataset live **inside** the `veriforge` package (`veriforge/prompts`, `veriforge/web`, `veriforge/evaluation/golden`) and ship as `package-data` (`pyproject.toml:49`) — wheels work; no editable-install coupling. If a stale `VF_HOME` references pre-move corpus URIs, wipe it (duplicate docs under old+new URIs skew retrieval).
- Docker/Helm package one process; JSONL state under a volume caps api at `replicas=1` (single-writer). Helm secrets flow via `extraEnvFrom` (`infra/helm/veriforge`).
