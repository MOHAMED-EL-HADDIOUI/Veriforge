"""FastAPI dependency wiring: one process-wide Platform instance."""

from __future__ import annotations

from fastapi import Depends, Header

from veriforge.platform import Platform, get_platform


def platform() -> Platform:
    """Inject the shared platform instance into route handlers."""
    return get_platform()


def optional_api_key(x_api_key: str | None = Header(default=None)) -> str | None:
    """Pass through the caller's API key (auth enforcement is deployment-side)."""
    return x_api_key


PlatformDep = Depends(platform)
ApiKeyDep = Depends(optional_api_key)
