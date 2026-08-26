"""Deterministic offline provider.

The mock provider makes the entire VeriForge pipeline runnable and testable
with zero network access. It speaks a strict task protocol: each prompt from
the agent layer starts with a ``TASK: <name>`` marker followed by structured
sections, and the mock returns spec-shaped JSON built from lexical analysis
of the input. This is not a toy stub — verification, abstention, budgets and
contradiction logic all run genuinely against it.
"""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any

from veriforge.model_gateway.base import CompletionResult, EmbeddingProvider, ModelProvider

_WORD = re.compile(r"[a-z0-9_/.-]{2,}")
_STOP = {
    "the", "a", "an", "and", "or", "of", "in", "on", "for", "to", "is", "was",
    "are", "were", "be", "been", "with", "by", "from", "that", "this", "which",
    "what", "when", "who", "how", "why", "does", "did", "do", "has", "have",
    "had", "it", "its", "as", "at", "after", "before", "between", "about",
    "into", "over", "under", "than", "then", "there", "these", "those", "use",
    "used", "using", "can", "could", "should", "would", "will", "may", "might",
    "please", "provide", "explain", "describe", "identify", "list", "show",
}


def _tokens(text: str) -> list[str]:
    return [t for t in _WORD.findall(text.lower()) if t not in _STOP]


def _overlap(a: str, b: str) -> float:
    ta, tb = set(_tokens(a)), set(_tokens(b))
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / min(len(ta), len(tb))


class MockProvider(ModelProvider):
    name = "mock"
    stream_supported = True

    def __init__(self, fail_first: int = 0) -> None:
        self._fail_first = fail_first  # for retry tests
        self._calls = 0

    def stream(self, model: str, prompt: str, system: str | None = None, temperature: float = 0.1):
        # Deterministic single-delta stream: the full payload arrives as one
        # chunk, keeping offline streaming behaviour trivially reproducible.
        yield self.complete(model, prompt, system=system, temperature=temperature).text

    def complete(self, model: str, prompt: str, system: str | None = None, temperature: float = 0.1) -> CompletionResult:
        self._calls += 1
        if self._calls <= self._fail_first:
            raise ConnectionError("mock transient failure")
        task = _parse_task(prompt)
        handler = getattr(self, f"_task_{task}", None)
        if handler is None:
            payload = {"raw": f"unhandled task {task!r}"}
        else:
            payload = handler(prompt, system)
        text = json.dumps(payload, ensure_ascii=False)
        return CompletionResult(
            text=text,
            structured=payload if isinstance(payload, dict) else None,
            input_tokens=max(1, len(prompt) // 4),
            output_tokens=max(1, len(text) // 4),
        )

    # ------------------------------------------------------------------
    # Task handlers — each returns the JSON shape the agents expect.
    # ------------------------------------------------------------------

    def _task_classify(self, prompt: str, system: str | None) -> dict[str, Any]:
        q = _section(prompt, "QUESTION").lower()
        risk = "low"
        if re.search(r"\b(delete|drop|deploy|rollback|production|secret|credential|password)\b", q):
            risk = "medium"
        if re.search(r"\b(delete .*production|rm -rf|drop table|disable auth)\b", q):
            risk = "high"
        if re.search(r"incident|failure|failed|outage|error|crash|degraded|root cause", q):
            qtype = "incident_investigation"
        elif re.search(r"migrat|breaking change|compare .*version|version .*compare|upgrade", q):
            qtype = "api_migration"
        elif re.search(r"depend|impact|affected|which services", q):
            qtype = "impact_analysis"
        elif re.search(r"design|architect|proposal|review", q):
            qtype = "architecture_review"
        elif re.search(r"onboard|overview|explain .*repo|summarize .*repo", q):
            qtype = "repository_onboarding"
        elif re.search(r"plan|implement", q):
            qtype = "implementation_plan"
        else:
            qtype = "factual_question"
        return {"question_type": qtype, "risk_level": risk}

    def _task_plan(self, prompt: str, system: str | None) -> dict[str, Any]:
        q = _section(prompt, "QUESTION")
        classification = _section(prompt, "CLASSIFICATION") or "factual_question"
        steps = [f"Retrieve documentation passages related to: {q}"]
        if "incident" in classification:
            steps += [
                "Retrieve recent deployments, commits and configuration changes in the incident time window",
                "Build a timeline of events and candidate causes",
                "Retrieve open issues and incident reports matching the symptoms",
            ]
        elif "migration" in classification:
            steps += [
                "Retrieve API specifications for both versions",
                "Retrieve migration guides and deprecation notices",
                "Identify services and files that call affected endpoints",
            ]
        elif "impact" in classification:
            steps += [
                "Query the evidence graph for entities depending on the affected component",
                "Retrieve version and deprecation records",
            ]
        else:
            steps += ["Retrieve configuration and source references", "Cross-check sources for contradictions"]
        return {"plan": steps, "subqueries": _subqueries(q)}

    def _task_rewrite(self, prompt: str, system: str | None) -> dict[str, Any]:
        q = _section(prompt, "QUERY")
        return {"rewritten": _subqueries(q)}

    def _task_extract_claims(self, prompt: str, system: str | None) -> dict[str, Any]:
        evidence = _section(prompt, "EVIDENCE")
        question = _section(prompt, "QUESTION")
        claims: list[dict[str, Any]] = []
        # Prefer sentences sharing tokens with the question.
        q_tokens = set(_tokens(question))
        for passage_idx, passage in enumerate(_passages(evidence)):
            for sentence in _sentences(passage["text"]):
                if len(sentence) < 25 or len(sentence) > 400:
                    continue
                s_tokens = set(_tokens(sentence))
                if q_tokens & s_tokens:
                    support = round(min(1.0, 0.4 + _overlap(question, sentence)), 3)
                    claims.append({
                        "claim": sentence.strip(),
                        "evidence_index": passage_idx,
                        "citation_ids": [passage["citation_id"]],
                        "support": support,
                    })
        # Deduplicate identical claims, keep strongest.
        best: dict[str, dict[str, Any]] = {}
        for claim in claims:
            key = claim["claim"].lower()
            if key not in best or claim["support"] > best[key]["support"]:
                best[key] = claim
        return {"claims": sorted(best.values(), key=lambda c: -c["support"])[:8]}

    def _task_draft(self, prompt: str, system: str | None) -> dict[str, Any]:
        question = _section(prompt, "QUESTION")
        evidence = _section(prompt, "EVIDENCE")
        passages = _passages(evidence)
        if not passages:
            return {"draft": "", "citations": []}
        # Assemble an answer from the most relevant sentences, cited inline.
        q_tokens = set(_tokens(question))
        scored_sentences: list[tuple[float, str, str]] = []
        for passage in passages:
            for sentence in _sentences(passage["text"]):
                if len(sentence) < 25 or len(sentence) > 400:
                    continue
                if sentence.lstrip().startswith("#"):
                    continue  # headings carry no answer content
                score = _overlap(question, sentence)
                if q_tokens & set(_tokens(sentence)):
                    scored_sentences.append((score, sentence.strip(), passage["citation_id"]))
        scored_sentences.sort(key=lambda s: -s[0])
        used: list[str] = []
        citations: list[str] = []
        for _, sentence, cit in scored_sentences[:4]:
            if sentence not in used:
                used.append(f"{sentence} [{cit}]")
                if cit not in citations:
                    citations.append(cit)
        if not used:
            # No sentence shares tokens with the question: fall back to the
            # highest-scoring sentence of the top passage rather than its
            # heading, so the draft stays a substantive (if generic) answer.
            fallback: list[tuple[float, str, str]] = []
            for passage in passages[:2]:
                for sentence in _sentences(passage["text"]):
                    if 25 <= len(sentence) <= 400 and not sentence.lstrip().startswith("#"):
                        fallback.append((_overlap(question, sentence), sentence.strip(), passage["citation_id"]))
            fallback.sort(key=lambda s: -s[0])
            for _, sentence, cit in fallback[:2]:
                if sentence not in used:
                    used.append(f"{sentence} [{cit}]")
                    if cit not in citations:
                        citations.append(cit)
        draft = " ".join(used) if used else f"{passages[0]['text'][:300]} [{passages[0]['citation_id']}]"
        if citations and citations[0] not in draft:
            citations = [c for c in citations if f"[{c}]" in draft]
        return {"draft": draft, "citations": citations}

    def _task_verify(self, prompt: str, system: str | None) -> dict[str, Any]:
        evidence = _section(prompt, "EVIDENCE")
        evidence_text = " ".join(p["text"] for p in _passages(evidence)).lower()
        verdicts: list[dict[str, Any]] = []
        for line in _lines(_section(prompt, "CLAIMS")):
            match = re.match(r"^(C\d+):\s*(.+)$", line)
            if not match:
                continue
            claim_id, claim = match.group(1), match.group(2)
            # A claim is supported if most of its salient tokens appear in evidence.
            c_tokens = _tokens(claim)
            supported_tokens = sum(1 for t in c_tokens if t in evidence_text)
            ratio = supported_tokens / max(1, len(c_tokens))
            supported = ratio >= 0.55
            verdicts.append({
                "claim_id": claim_id,
                "claim": claim,
                "supported": supported,
                "support_ratio": round(ratio, 3),
                "reason": "lexical support check" if supported else "insufficient overlap with retrieved evidence",
            })
        return {"verdicts": verdicts}

    def _task_critique(self, prompt: str, system: str | None) -> dict[str, Any]:
        draft = _section(prompt, "DRAFT")
        verdicts_json = _section(prompt, "VERIFICATION")
        issues: list[str] = []
        try:
            verdicts = json.loads(verdicts_json) if verdicts_json else []
        except json.JSONDecodeError:
            verdicts = []
        unsupported = [v for v in verdicts if isinstance(v, dict) and not v.get("supported", True)]
        for v in unsupported:
            issues.append(f"Unsupported claim: {v.get('claim', '')[:160]}")
        cited = re.findall(r"\[(cit_\w+)\]", draft)
        if draft and not cited:
            issues.append("Draft contains no inline citations")
        if re.search(r"\b(executed|completed the|applied the|deployed the)\b", draft, re.I):
            issues.append("Draft may overstate actions as executed; proposals require human approval")
        return {"issues": issues, "pass": len(issues) == 0}

    def _task_contradictions(self, prompt: str, system: str | None) -> dict[str, Any]:
        # Deterministic path already runs rule-based detection; the mock only
        # confirms the candidate list to keep behavior stable in tests.
        return {"confirmed": True}

    def _task_report(self, prompt: str, system: str | None) -> dict[str, Any]:
        # The report writer composes deterministically in the agent layer;
        # the mock simply echoes the prepared draft (minus protocol artifacts).
        draft = _section(prompt, "DRAFT")
        draft = re.sub(r"\n*Output JSON:.*$", "", draft, flags=re.S).strip()
        return {"final": draft}

    def _task_summary(self, prompt: str, system: str | None) -> dict[str, Any]:
        evidence = _section(prompt, "EVIDENCE")
        passages = _passages(evidence)
        return {"summary": " | ".join(p["text"][:200] for p in passages[:3])}

    def _task_judge_entailment(self, prompt: str, system: str | None) -> dict[str, Any]:
        """Deterministic entailment judge for the faithfulness metric.

        Mirrors the verifier's lexical-containment rule on an independent call
        path so offline runs exercise the judged-faithfulness plumbing without
        wall-clock or randomness. A real provider replaces this with genuine
        NLI behaviour behind the identical protocol.
        """
        evidence_text = " ".join(p["text"] for p in _passages(_section(prompt, "EVIDENCE"))).lower()
        judgements: list[dict[str, Any]] = []
        for line in _lines(_section(prompt, "CLAIMS")):
            match = re.match(r"^(C\d+):\s*(.+)$", line)
            if not match:
                continue
            c_tokens = _tokens(match.group(2))
            ratio = sum(1 for t in c_tokens if t in evidence_text) / max(1, len(c_tokens))
            judgements.append({
                "claim_id": match.group(1),
                "entailed": ratio >= 0.55,
                "overlap_ratio": round(ratio, 3),
            })
        return {"judgements": judgements}


class MockEmbedder(EmbeddingProvider):
    """Hashing-trick bag-of-words embeddings (dim 256).

    Deterministic and offline; cosine similarity reflects lexical overlap,
    which is enough for retrieval tests and demos. Swap for BGE-M3 in
    production via the same interface.
    """

    name = "mock-embedding"

    def __init__(self, dim: int = 256, name: str = "mock-embedding") -> None:
        self.dim = dim
        self.name = name  # mirror the configured embedding_model for observability

    def embed(self, texts: list[str]) -> list[list[float]]:
        vectors: list[list[float]] = []
        for text in texts:
            vec = [0.0] * self.dim
            for token in _tokens(text):
                digest = hashlib.sha256(token.encode("utf-8")).digest()
                idx = int.from_bytes(digest[:4], "big") % self.dim
                sign = 1.0 if digest[4] % 2 == 0 else -1.0
                vec[idx] += sign
            norm = sum(v * v for v in vec) ** 0.5
            if norm > 0:
                vec = [v / norm for v in vec]
            vectors.append(vec)
        return vectors


# ---------------------------------------------------------------------------
# Prompt parsing helpers for the task protocol
# ---------------------------------------------------------------------------


def _parse_task(prompt: str) -> str:
    match = re.match(r"TASK:\s*(\w+)", prompt.strip())
    return match.group(1) if match else "unknown"


def _section(prompt: str, name: str) -> str:
    pattern = re.compile(rf"^{name}:\n(.*?)(?=^[A-Z_]+:\n|\Z)", re.M | re.S)
    match = pattern.search(prompt)
    return match.group(1).strip() if match else ""


def _lines(text: str) -> list[str]:
    return [line.strip() for line in text.splitlines() if line.strip()]


def _sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?])\s+|\n+", text)
    return [p.strip() for p in parts if p.strip()]


def _passages(evidence: str) -> list[dict[str, str]]:
    """Parse evidence blocks formatted as ``[cit_x]\\n<text>\\n---``."""
    passages = []
    for block in evidence.split("\n---\n"):
        block = block.strip()
        if not block:
            continue
        match = re.match(r"\[(cit_\w+)\]\n(.*)", block, re.S)
        if match:
            passages.append({"citation_id": match.group(1), "text": match.group(2).strip()})
        else:
            passages.append({"citation_id": "cit_unknown", "text": block})
    return passages


def _subqueries(question: str) -> list[str]:
    tokens = _tokens(question)
    subs = [question]
    if len(tokens) > 6:
        subs.append(" ".join(tokens[:6]))
    ids = re.findall(r"[A-Za-z0-9_/.-]*(?:/[A-Za-z0-9_{}-]+)+|[A-Za-z]+[-_][A-Za-z0-9.]+|v?\d+\.\d+", question)
    for ident in ids[:3]:
        subs.append(ident)
    return subs[:5]
