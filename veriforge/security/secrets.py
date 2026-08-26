"""Secret scanning for documents, logs and model outputs (spec §13.1)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("AWS_ACCESS_KEY", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("AWS_SECRET_KEY", re.compile(r"(?i)aws.{0,20}secret.{0,20}['\"]?[0-9A-Za-z/+=]{40}['\"]?")),
    ("GITHUB_TOKEN", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{36,255}\b")),
    ("GENERIC_API_KEY", re.compile(r"(?i)\b(?:api[_-]?key|apikey|token|secret|password|passwd)\b\s*[:=]\s*['\"]?[^'\"\s]{12,}")),
    ("PRIVATE_KEY", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |PGP )?PRIVATE KEY-----[\s\S]*?-----END (?:RSA |EC |OPENSSH |PGP )?PRIVATE KEY-----")),
    ("JWT", re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b")),
    ("SLACK_TOKEN", re.compile(r"\bxox[baprs]-[0-9A-Za-z-]{10,}\b")),
    ("CONNECTION_STRING", re.compile(r"(?i)\b(?:postgres(?:ql)?|mysql|mongodb(?:\+srv)?|redis|amqp)://[^\s:@]+:[^\s@]+@"),),
]


@dataclass
class SecretFinding:
    secret_type: str
    snippet: str
    start: int
    end: int


@dataclass
class SecretReport:
    findings: list[SecretFinding] = field(default_factory=list)

    @property
    def detected(self) -> bool:
        return bool(self.findings)


def scan_for_secrets(text: str) -> SecretReport:
    findings: list[SecretFinding] = []
    for secret_type, pattern in _PATTERNS:
        for match in pattern.finditer(text):
            value = match.group()
            snippet = value[:8] + "…" + value[-4:] if len(value) > 16 else value
            findings.append(SecretFinding(secret_type, snippet, match.start(), match.end()))
    findings.sort(key=lambda f: f.start)
    return SecretReport(findings=findings)


def redact_secrets(text: str) -> tuple[str, SecretReport]:
    report = scan_for_secrets(text)
    if not report.findings:
        return text, report
    out: list[str] = []
    cursor = 0
    for f in report.findings:
        out.append(text[cursor : f.start])
        out.append(f"[REDACTED_SECRET:{f.secret_type}]")
        cursor = f.end
    out.append(text[cursor:])
    return "".join(out), report
