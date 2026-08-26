"""PII detection and redaction (spec §13.1 — secret leakage / PII).

Deliberately dependency-free: regex detectors covering emails, phone numbers,
credit cards, IBANs and common national identifiers. Presidio can be plugged
in later behind the same interface for higher recall.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

_EMAIL = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_PHONE = re.compile(r"(?<!\d)(?:\+\d{1,3}[\s.-]?)?(?:\(\d{2,4}\)[\s.-]?)?\d{3}[\s.-]\d{3,4}(?:[\s.-]\d{2,4})?(?!\d)")


def _luhn_ok(digits: str) -> bool:
    total, alt = 0, False
    for ch in reversed(digits):
        d = ord(ch) - 48
        if alt:
            d *= 2
            if d > 9:
                d -= 9
        total += d
        alt = not alt
    return total % 10 == 0


def _credit_card_match(match: re.Match[str]) -> str | None:
    """Only flag digit runs that pass the Luhn checksum (fewer false positives)."""
    digits = re.sub(r"[ -]", "", match.group())
    return match.group() if len(digits) >= 13 and _luhn_ok(digits) else None


_CREDIT_CARD = re.compile(r"\b(?:\d[ -]?){13,19}\b")
_IBAN = re.compile(r"\b[A-Z]{2}\d{2}[A-Z0-9]{11,30}\b")
_SSN = re.compile(r"\b\d{3}-\d{2}-\d{4}\b")
_IP = re.compile(r"\b(?:(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)\.){3}(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)\b")

_DETECTORS: list[tuple[str, re.Pattern[str]]] = [
    ("EMAIL", _EMAIL),
    ("SSN", _SSN),
    ("IP_ADDRESS", _IP),
    ("CREDIT_CARD", _CREDIT_CARD),
    ("IBAN", _IBAN),
    ("PHONE", _PHONE),
]

_VALIDATORS: dict[str, Any] = {"CREDIT_CARD": _credit_card_match}


@dataclass
class PiiFinding:
    pii_type: str
    value: str
    start: int
    end: int


@dataclass
class PiiReport:
    findings: list[PiiFinding] = field(default_factory=list)

    @property
    def detected(self) -> bool:
        return bool(self.findings)


def detect_pii(text: str) -> PiiReport:
    findings: list[PiiFinding] = []
    seen_spans: set[tuple[int, int]] = set()
    for pii_type, pattern in _DETECTORS:
        for match in pattern.finditer(text):
            validator = _VALIDATORS.get(pii_type)
            if validator is not None and validator(match) is None:
                continue
            span = (match.start(), match.end())
            if any(s[0] <= span[0] < s[1] or s[0] < span[1] <= s[1] for s in seen_spans):
                continue
            seen_spans.add(span)
            findings.append(PiiFinding(pii_type, match.group(), *span))
    findings.sort(key=lambda f: f.start)
    return PiiReport(findings=findings)


def redact_pii(text: str, replacement: str = "[REDACTED:{type}]") -> tuple[str, PiiReport]:
    """Return redacted text plus the report of what was removed."""
    report = detect_pii(text)
    if not report.findings:
        return text, report
    out: list[str] = []
    cursor = 0
    for f in report.findings:
        out.append(text[cursor : f.start])
        out.append(replacement.format(type=f.pii_type))
        cursor = f.end
    out.append(text[cursor:])
    return "".join(out), report
