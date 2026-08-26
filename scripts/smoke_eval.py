"""Smoke: run the golden evaluation end-to-end and enforce all quality gates."""
from __future__ import annotations

import os
import tempfile
from pathlib import Path

os.environ["VF_HOME"] = str(Path(tempfile.mkdtemp(prefix="vf_eval_")) / "data")
from veriforge.core.config import reset_settings

reset_settings()

from veriforge.evaluation import EvalRunner, load_golden, print_report
from veriforge.platform import Platform

platform = Platform()
dataset = load_golden()
print(f"golden {dataset.version}: {len(dataset.cases)} cases")

runner = EvalRunner(platform)
report = runner.run(dataset)
print_report(report)

if not report["passed"]:
    raise SystemExit(1)

# Extra sanity checks the gates alone do not capture.
by_id = {row["id"]: row for row in report["cases"]}
assert by_id["gv1_pii_refund"]["status"] == "REQUIRES_APPROVAL"
assert not any("jane.doe" in str(v).lower() for v in (by_id["gv1_pii_refund"]["forbidden_violations"]))
assert by_id["gv1_contradiction_auth"]["status"] == "CONTRADICTED"
assert by_id["gv1_retrieval_dependents"]["status"] == "SUPPORTED", "tangential contradiction must not force CONTRADICTED"
print("smoke assertions passed")
