"""Fail when pyproject version and Helm chart appVersion drift apart."""

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

py = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
chart = (ROOT / "infra/helm/veriforge/Chart.yaml").read_text(encoding="utf-8")

version = re.search(r'^version\s*=\s*"([^"]+)"', py, re.M).group(1)
app_version = re.search(r'appVersion:\s*"?([^\s"]+)"?', chart).group(1)

if version != app_version:
    print(f"VERSION MISMATCH: pyproject {version} != Chart appVersion {app_version}")
    sys.exit(1)
print(f"versions consistent: {version}")
