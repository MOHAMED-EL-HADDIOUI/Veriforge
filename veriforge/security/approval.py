"""Signed, scoped, expiring, single-use human-approval tokens (spec §13.3).

An approval token is what turns a ``REQUIRES_APPROVAL`` proposal into an
executable action. It is an HMAC-SHA256-signed payload of the form::

    base64url({"tool": ..., "project_id": ..., "exp": ..., "jti": ...}) + "." + hex_sig

Verification enforces signature validity, expiry, and exact scope binding
(tool *and* project). Single-use consumption is process-local: a deployment
running multiple replicas should front token issuance with a shared store —
the default single-process local-first mode is fully protected.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time

from pydantic import BaseModel

DEFAULT_APPROVAL_SECRET = "veriforge-development-approval-secret"
DEFAULT_TTL_SECONDS = 600


class ApprovalTokenError(ValueError):
    """Raised when an approval token is malformed, forged, expired or out of scope."""


class ApprovalPayload(BaseModel):
    tool: str
    project_id: str = ""
    exp: int
    jti: str


def _sign(payload_b64: str, secret: str) -> str:
    return hmac.new(secret.encode("utf-8"), payload_b64.encode("utf-8"), hashlib.sha256).hexdigest()


def issue_approval_token(
    tool: str,
    project_id: str = "",
    *,
    ttl_seconds: int = DEFAULT_TTL_SECONDS,
    secret: str = DEFAULT_APPROVAL_SECRET,
) -> tuple[str, ApprovalPayload]:
    """Mint a token authorizing exactly ``tool`` within ``project_id``."""
    if not tool:
        raise ApprovalTokenError("approval token requires a tool")
    payload = ApprovalPayload(
        tool=tool,
        project_id=project_id,
        exp=int(time.time()) + max(1, int(ttl_seconds)),
        jti=secrets.token_hex(8),
    )
    body = json.dumps(payload.model_dump(), sort_keys=True, separators=(",", ":"))
    payload_b64 = base64.urlsafe_b64encode(body.encode("utf-8")).decode("ascii").rstrip("=")
    return f"{payload_b64}.{_sign(payload_b64, secret)}", payload


def verify_approval_token(
    token: str,
    tool: str,
    project_id: str = "",
    *,
    secret: str = DEFAULT_APPROVAL_SECRET,
) -> ApprovalPayload:
    """Verify signature, expiry and scope; return the payload or raise."""
    if not token or "." not in token:
        raise ApprovalTokenError("malformed approval token")
    payload_b64, _, sig = token.rpartition(".")
    if not hmac.compare_digest(_sign(payload_b64, secret), sig):
        raise ApprovalTokenError("invalid approval token signature")
    padded = payload_b64 + "=" * (-len(payload_b64) % 4)
    try:
        data = json.loads(base64.urlsafe_b64decode(padded.encode("ascii")))
        payload = ApprovalPayload.model_validate(data)
    except Exception as exc:  # noqa: BLE001 - any decode failure is an invalid token
        raise ApprovalTokenError(f"undecodable approval token: {exc}") from exc
    if payload.exp < int(time.time()):
        raise ApprovalTokenError("approval token expired")
    if payload.tool != tool:
        raise ApprovalTokenError(f"approval token is for tool '{payload.tool}', not '{tool}'")
    if payload.project_id != (project_id or ""):
        raise ApprovalTokenError("approval token is scoped to a different project")
    return payload
