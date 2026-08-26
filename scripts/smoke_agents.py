"""Smoke test: full multi-agent investigation pipeline offline."""

import os
import tempfile

os.environ["VF_HOME"] = tempfile.mkdtemp(prefix="vf_agents_")

from datetime import UTC, datetime, timedelta

from veriforge.core.schema import Chunk
from veriforge.platform import Platform

platform = Platform()
settings = platform.settings
# Lower support threshold so the synthetic corpus clears it deterministically.
settings.quality.support_threshold = 0.2
settings.quality.confidence_threshold = 0.3

now = datetime.now(UTC)

def chunk(cid, doc, text, days_old=0, source="file", uri=None):
    return Chunk(
        chunk_id=cid,
        document_id=doc,
        project_id="proj_demo",
        text=text,
        section_path=["Docs"],
        source_uri=uri or f"file://{doc}.md",
        updated_at=now - timedelta(days=days_old),
        metadata={"source_type": source},
    )

corpus = [
    chunk("chunk_auth", "doc_api", "The /v1/payments endpoint uses OAuth2 bearer token authentication and returns 201 Created on success."),
    chunk("chunk_auth2", "doc_guide", "All payment API requests use OAuth2 bearer token authentication. The /v1/payments endpoint is stable."),
    chunk("chunk_dep", "doc_legacy", "The /v1/legacy_payments endpoint is deprecated and was replaced by /v1/payments in the 2025.06 release."),
    chunk("chunk_incident", "doc_incident", "Incident INC-241: payment timeouts were caused by connection pool exhaustion in the billing-service after the 2025.06 deploy."),
]
for c in corpus:
    platform.index_chunk(c)

trace = platform.new_investigation_trace("auth question")
result = platform.investigate(
    "What authentication does the /v1/payments endpoint use?",
    project_id="proj_demo",
    trace=trace,
)

print("status:", result.status)
print("confidence:", result.confidence)
print("citations:", len(result.citations))
print("claims:", len(result.claims), "verdicts:", len(result.verdicts))
print("answer:", result.answer[:200])
assert result.status in ("SUPPORTED", "PARTIALLY_SUPPORTED"), f"expected supported, got {result.status}"
assert result.citations, "no citations"
assert result.confidence > 0, "zero confidence"
assert "[cit_" in result.answer, "answer missing inline citations"

# --- abstention: question with no evidence -----------------------------------
r2 = platform.investigate("What is the capital of the moon base Zeta?", project_id="proj_demo")
print("\nabstention status:", r2.status, "| reason:", r2.abstention_reason)
assert r2.status == "INSUFFICIENT_EVIDENCE", f"expected abstention, got {r2.status}"
assert r2.abstention_reason, "no abstention reason"

# --- contradiction: two sources disagree on auth ------------------------------
platform.index_chunk(chunk(
    "chunk_conflict", "doc_old",
    "The /v1/payments endpoint uses API key authentication for all merchants.",
    days_old=400,
))
trace3 = platform.new_investigation_trace("conflict question")
r3 = platform.investigate(
    "What authentication does the /v1/payments endpoint use?",
    project_id="proj_demo",
    trace=trace3,
)
print("\ncontradiction status:", r3.status, "| contradictions:", len(r3.contradictions))
for c in r3.contradictions:
    print("  -", c["explanation"][:120])
assert r3.status == "CONTRADICTED", f"expected CONTRADICTED, got {r3.status}"
assert r3.contradictions, "no contradictions recorded"

# --- action request: approval gate --------------------------------------------
r4 = platform.investigate(
    "Deploy the fix for the payment timeouts to production",
    project_id="proj_demo",
)
print("\naction status:", r4.status, "| pending:", (r4.pending_action or {}).get("tool"))
assert r4.status == "REQUIRES_APPROVAL", f"expected REQUIRES_APPROVAL, got {r4.status}"
assert r4.pending_action and r4.pending_action["tool"] == "deployment_action"

# --- PII redaction -------------------------------------------------------------
r5 = platform.investigate(
    "Email me at jane.doe@example.com about /v1/payments OAuth2 bearer token authentication",
    project_id="proj_demo",
)
assert "jane.doe@example.com" not in r5.question, "PII not redacted"
assert "[REDACTED:EMAIL]" in r5.question, "redaction marker missing"
print("\nPII redacted question:", r5.question)

print("\nOK — agent pipeline smoke test passed")
