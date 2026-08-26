"""Shared fixtures: every test runs against an isolated VF_HOME.

VeriForge is local-first, so a temp home gives each test a fully private
platform: stores, indexes and settings never leak between tests.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


@pytest.fixture()
def platform(tmp_path, monkeypatch):
    """A fresh Platform rooted in a temp VF_HOME."""
    from veriforge.core.config import reset_settings
    from veriforge.platform import Platform

    monkeypatch.setenv("VF_HOME", str(tmp_path / "vfhome"))
    reset_settings()
    yield Platform()
    reset_settings()


@pytest.fixture()
def seeded(platform):
    """Platform with the golden demo corpus ingested into prj_demo."""
    from veriforge.demo import seed_demo

    seed_demo(platform)
    return platform
