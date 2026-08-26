# Security model

VeriForge's security posture is defense-in-depth around one rule: **the platform answers
questions with cited evidence, and it never executes actions without a human.** Each layer
below is covered by `tests/test_security.py` and the smoke scripts.

## 1. Prompt injection

- **Question scan** — incoming questions pass injection heuristics in `IntakeAgent`
  (instruction-override patterns, "ignore previous instructions", role-play jailbreaks).
- **Chunk scan** — every retrieved chunk is scanned before it reaches the agents; flagged
  chunks are quarantined out of the evidence set instead of being trusted. Controlled by
  `VF_INJECTION_SCAN` (default on). The retrieval smoke demonstrates a planted malicious
  chunk being flagged while clean chunks pass.

## 2. PII and secret handling

- **Detection** — `veriforge/security/pii.py` matches emails, phone numbers, and
  contextual person names; `veriforge/security/secrets.py` matches AWS access/secret
  keys, GitHub PATs (`ghp_…`), and generic high-entropy API keys (quoted *or* env-export
  style).
- **Input redaction** — questions are scrubbed in `IntakeAgent` before any agent or model
  sees them (`Email me at jane.doe@corp.io` → `Email me at [REDACTED:EMAIL]`).
- **Output redaction** — `Platform._redact_outputs` scrubs the final answer and every
  citation excerpt at the result boundary, so PII/secrets present in retrieved chunks can
  never reach a response. Controlled by `VF_PII_REDACTION` (default on).

## 3. Tool policy — actions require humans

`veriforge/security/policies.py` defines `ToolRule`s evaluated by `ToolPolicy.evaluate`:

| Tool | Enabled | Human approval | Extra |
| --- | --- | --- | --- |
| `repository_write` | **no** | yes | sandbox required |
| `shell_execution` | **no** | — | sandbox required |
| `deployment_action` | **no** | yes | `action_approver` permission |
| `payment_action` | **no** | yes | `action_approver` permission |

Decision order: unknown tool → denied ("allowlist"); disabled → denied; insufficient
permission → denied; `requires_human_approval` without an approval token → denied with
`needs_approval=True`; otherwise allowed.

When the intake classifies a question as an action ("deploy X to production"), the
`ActionAgent` proposes a plan and the investigation returns `REQUIRES_APPROVAL` with the
pending action attached — the platform stops. Enabling a tool in policy is necessary but
never sufficient: the approval token comes from a human out-of-band.

## 4. Scope and size guards

- **Project scoping** — retrieval and investigation are always bound to one `project_id`;
  evidence never crosses project boundaries.
- **Document size** — ingestion rejects documents larger than `VF_MAX_DOCUMENT_BYTES`
  (default 5 MB) with an error in the ingest report; they are never truncated and
  partially indexed.
- **Audit trail** — raw ingested content is persisted under `$VF_HOME/raw/` for audit and
  re-chunking; every entity, claim, and citation carries chunk + document + URI provenance.

## 5. Budget guard (availability)

Every request is bounded (`VF_MAX_MODEL_CALLS=12`, `VF_MAX_TOTAL_TOKENS=12000`,
`VF_MAX_LATENCY_SECONDS=60`, cost and chunk caps). A runaway question cannot burn
unbounded tokens or time — the run aborts with a budget error instead.

## Deployment checklist

1. Keep `VF_MODEL_PROVIDER=mock` for tests; point at your real gateway in production.
2. Leave the four action tools **disabled** unless you have an approval workflow and,
   for shell/repo writes, a sandbox.
3. Keep `VF_PII_REDACTION` and `VF_INJECTION_SCAN` on.
4. Serve behind your own authn/authz — the API intentionally ships without built-in
   credentials so it slots into an existing gateway (see `.env.example`: no secrets
   committed).
5. The CI evaluation gates include `forbidden_violations = 0` and security unit tests;
   run `python -m pytest tests/ -q` before every deploy.
