# Security Policy

## Supported versions

| Version | Supported |
| ------- | --------- |
| 0.1.x   | ✅        |

Older versions are not supported; please upgrade before reporting.

## Reporting a vulnerability

**Please do not open a public issue for security vulnerabilities.**

Report privately by email to **veriforge-maintainers@example.com**. Please include:

- a description of the vulnerability and its impact;
- reproduction steps (commands, configuration, minimal corpus/question);
- the affected version or commit;
- the `trace_id` of a failing investigation, if you have one — traces make
  reproduction much faster;
- any suggested fix, if you have one.

We ask that you give us a reasonable opportunity to address the issue before
public disclosure, and that you do not access or exfiltrate data beyond what is
needed to demonstrate the problem.

### Response timeline

- **Acknowledgement** — we aim to acknowledge your report within **~3 business days**.
- **Triage** — we will confirm whether the report is in scope and provide an initial
  assessment and expected fix timeline.
- **Fix and disclosure** — fixes land in a supported release; we coordinate disclosure
  with you and credit reporters in the release notes unless they prefer to stay
  anonymous.

## Scope

The following vulnerability classes are in scope. Each is covered by
[`tests/test_security.py`](tests/test_security.py) and the smoke scripts — a report
that bypasses any of these layers is exactly what we want to hear about:

- **Prompt injection** — instruction-override or jailbreak payloads in questions or in
  ingested/retrieved chunks that escape the `IntakeAgent` heuristics or the per-chunk
  scan and influence agent behavior.
- **PII and secret leakage** — emails, phone numbers, contextual person names, AWS
  keys, GitHub tokens, or high-entropy API keys surviving redaction and reaching an
  answer or citation excerpt (inputs are scrubbed on the way in, outputs at the result
  boundary).
- **Tool-policy bypass** — any way to execute `repository_write`, `shell_execution`,
  `deployment_action`, or `payment_action` without the required permission, approval
  token, and (where marked) sandbox.
- **Cross-project data leakage** — evidence from one `project_id` appearing in
  another project's retrieval or investigation results.

Security fixes are held to the same bar as other changes: the full test suite and the
`veriforge eval` quality gates must stay green (see [CONTRIBUTING.md](CONTRIBUTING.md)).

## Action tools are disabled by default

`repository_write`, `shell_execution`, `deployment_action`, and `payment_action` are
disabled by default in the tool policy (`veriforge/security/policies.py`). Enabling one
is necessary but never sufficient: it additionally requires an approval token issued by
a human out-of-band and, where marked, a sandbox and the `action_approver` permission.
Investigations that imply an action stop at `REQUIRES_APPROVAL` — nothing executes
autonomously. We recommend leaving these tools disabled unless you operate an approval
workflow.

More detail on the security model in [docs/security.md](docs/security.md).
