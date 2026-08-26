# Contributing to VeriForge

Thank you for considering a contribution to VeriForge, an open-source, evidence-first
RAGOps platform. This guide covers development setup, the contribution workflow, and
where things live.

Related documents: [LICENSE](LICENSE) (Apache-2.0) ·
[CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md) · [SECURITY.md](SECURITY.md)
(vulnerabilities are reported privately — never as public issues).

## Development setup

Requires **Python 3.11+**. From your clone of the repository:

```bash
pip install -e ".[dev,pdf]"
```

The default model gateway is a deterministic offline mock (`VF_MODEL_PROVIDER=mock`),
so the full test suite and evaluation run without any API keys. Seed the demo project
and verify your setup end to end:

```bash
veriforge demo                  # seed the golden corpus (10 docs, idempotent)
python -m pytest tests/ -q      # unit + integration + API + security tests
ruff check veriforge tests      # lint
veriforge eval                  # golden evaluation; exits non-zero on gate failure
```

Configuration is environment-driven (a `.env` in the working directory is loaded
automatically); see the configuration table in [README.md](README.md).

## Contribution workflow

1. **Issue first** — open (or comment on) an issue describing the change, unless it is
   a trivial fix.
2. **Branch** — create a branch from `main` (e.g. `feat/hyde-expansion`,
   `fix/redaction-boundary`, `docs/eval-guide`).
3. **Change** — implement the change with tests where applicable. Never edit published
   prompt template versions (see [Prompt templates are versioned](#prompt-templates-are-versioned)).
4. **Check** — run the standard checks:

   ```bash
   python -m pytest tests/ -q
   ruff check veriforge tests
   ```

5. **Evaluate** — if you touched retrieval, agents, or prompts, run `veriforge eval`
   and make sure all quality gates pass (see below).
6. **Pull request** — push and open a PR against `main`, filling in the
   [PR template](.github/PULL_REQUEST_TEMPLATE.md).

## Retrieval, agent, and prompt changes must pass `veriforge eval`

Any change to retrieval (`veriforge/retrieval/`), the agent pipeline
(`veriforge/agents/`, `veriforge/graph/`), or prompt templates (`prompts/`) must pass
the golden evaluation before it can land:

```bash
veriforge eval
```

The harness ingests the golden corpus, runs all **17 labeled cases** end-to-end through
the real investigation pipeline, and enforces **11 CI quality gates** (recall@5, MRR,
nDCG@5, empty-retrieval rate, faithfulness, citation precision, abstention precision
and recall, contradiction F1, status accuracy, forbidden-keyword violations). Metric
definitions live in [docs/evaluation.md](docs/evaluation.md).

The evaluation runs **offline and deterministically** on the default `mock` provider —
no API keys required, and results are bit-for-bit reproducible, so a failing gate is a
real regression rather than model noise. Include the gate summary from your run in the
PR's evaluation-report section.

## Repository layout

```
veriforge/           platform packages
  ingestion/         connectors, parsers, section-aware chunkers
  retrieval/         hybrid dense+BM25, RRF fusion, rerank, graph expansion
  graph/             evidence graph, claim extraction, contradiction detection
  agents/            10-agent investigation pipeline (state machine)
  model_gateway/     providers (mock/openai/ollama), prompt registry, budgets
  security/          PII/secret redaction, injection scan, tool policy
  observability/     traces, cost accounting, feedback store, metrics
  evaluation/        golden harness, metrics, quality gates
  api/               FastAPI application
  core/              shared models and JSONL persistence
  cli.py             CLI entrypoint (`veriforge`)
  worker.py          background job worker
prompts/             versioned prompt templates (YAML), one directory per agent
evaluations/golden/  golden corpus + 17 labeled cases
scripts/             smoke tests (ingestion, retrieval, agents, eval, api, cli)
tests/               pytest suite (unit, integration, api, security)
web/                 static evidence dashboard
docs/                architecture, evaluation, security documentation
```

## Prompt templates are versioned

Agent prompts live in `prompts/<agent>/v*.yaml` (e.g. `prompts/researcher/v1.yaml`).
Published versions are immutable because evaluation reports and traces reference them:

- **Never edit a published version in place.** Copy it to `v{n+1}.yaml` and make your
  changes there.
- Point the agent at the new version in the same PR.
- Prompt changes are generation changes: rerun `veriforge eval` and make sure all
  gates pass.

## Contribution areas

Use these labels when opening issues and PRs:

| Area | Scope |
| --- | --- |
| `connectors` | Source connectors in `veriforge/ingestion` (file, URL, OpenAPI, GitHub) |
| `parsers` | Markdown / OpenAPI / PDF / text parsing and chunking |
| `retrieval` | Hybrid retrieval, reranking, evidence-graph expansion |
| `agents` | Agent workflows, orchestration, contradiction analysis, evidence graph |
| `evaluation` | Golden cases, metrics, quality gates (`evaluations/golden/`, `veriforge/evaluation`) |
| `security` | PII/secret detection, injection heuristics, tool policy (`veriforge/security`) |
| `model-adapters` | Gateway providers and prompt registry (`veriforge/model_gateway`) |
| `docs` | README, `docs/`, in-code documentation |
| `frontend` | Evidence dashboard (`web/`) |

Guidance per area:

- **Connectors, parsers, model adapters** — follow the interfaces already used in the
  respective package and include at least one test. Content fetched by connectors must
  stay within the ingestion size guard (`VF_MAX_DOCUMENT_BYTES`).
- **Evaluation datasets** — new golden cases must keep `veriforge eval` passing and use
  publicly accessible, license-compatible sources with provenance (source URI, license,
  retrieval date, content hash).
- **Security policies** — changes must keep `tests/test_security.py` green and must not
  enable action tools by default.

## License of your contributions

VeriForge is licensed under **Apache-2.0**. By submitting a contribution you certify,
DCO-style, that:

- the contribution is your original work, or you have the right to submit it;
- it is contributed under the Apache-2.0 license that covers this project;
- any third-party content it includes is compatible with Apache-2.0 and attributed.

Do not commit credentials, PII, or private documents — tests and fixtures must run
offline on the mock provider.
