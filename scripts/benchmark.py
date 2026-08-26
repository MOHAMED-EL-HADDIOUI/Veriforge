"""Benchmark: weekly trend of retrieval quality, citation accuracy, latency, cost.

Implements the spec §12 requirement — "a weekly automated benchmark that publishes
a trend chart showing whether the latest version improved retrieval quality,
citation accuracy, latency, and cost".

Runs the golden evaluation (17 cases, 11 quality gates) against a fresh, isolated
VF_HOME, then publishes:

  - ``benchmarks/trend.csv`` — one row per run (appended, deduped by run_id)
  - ``benchmarks/latest.md`` — gates, metrics, delta vs previous run, per-category
    breakdown and an ASCII spark trend over the last <=12 runs

Everything runs offline against the deterministic mock model provider.
Exit code: 0 when all quality gates pass, 1 otherwise (artifacts are written first).
"""

from __future__ import annotations

import argparse
import csv
import os
import subprocess
import sys
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

# Isolate the benchmark run in a throwaway VF_HOME BEFORE any settings import,
# so the evaluation stores never touch the developer's data (see tests/conftest.py).
os.environ["VF_HOME"] = str(Path(tempfile.mkdtemp(prefix="vf_bench_")) / "data")

from veriforge.core.config import reset_settings  # noqa: E402

reset_settings()

from veriforge.evaluation.harness import EvalRunner  # noqa: E402
from veriforge.platform import Platform  # noqa: E402

CSV_COLUMNS = [
    "run_id",
    "created_at",
    "git_commit",
    "version",
    "recall_at_5",
    "mrr",
    "ndcg_at_5",
    "faithfulness",
    "citation_precision",
    "abstention_precision",
    "abstention_recall",
    "contradiction_f1",
    "status_accuracy",
    "empty_retrieval_rate",
    "forbidden_violations",
    "avg_latency_ms",
    "cases",
    "gates_failed",
    "passed",
]

# Metric order for the markdown tables (gated metrics first).
TABLE_METRICS = [
    "recall_at_5",
    "mrr",
    "ndcg_at_5",
    "empty_retrieval_rate",
    "faithfulness",
    "citation_precision",
    "abstention_precision",
    "abstention_recall",
    "contradiction_f1",
    "status_accuracy",
    "forbidden_violations",
    "keyword_hits",
    "avg_latency_ms",
    "cases",
]

# Metrics where a lower value is the improvement.
LOWER_IS_BETTER = {"avg_latency_ms", "empty_retrieval_rate", "forbidden_violations"}

# Categories whose retrieval metrics feed the aggregate gates (see harness.run()).
RETRIEVAL_CATEGORIES = {"retrieval", "citation", "contradiction"}

SPARK_BLOCKS = "▁▂▃▄▅▆▇█"


# -- helpers ------------------------------------------------------------------------
def git_commit() -> str:
    """Short HEAD SHA, or ``nogit`` when not inside a git repository."""
    try:
        out = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            capture_output=True,
            text=True,
            timeout=10,
        )
        if out.returncode == 0 and out.stdout.strip():
            return out.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        pass
    return "nogit"


def fmt_metric(metric: str, value: float) -> str:
    if metric == "avg_latency_ms":
        return f"{value:.0f} ms"
    if metric in ("cases", "forbidden_violations"):
        return str(int(value))
    return f"{value:.3f}"


def spark(values: list[float]) -> str:
    """Scaled block-character sparkline (stdlib only)."""
    if not values:
        return ""
    lo, hi = min(values), max(values)
    if hi - lo < 1e-12:
        return SPARK_BLOCKS[3] * len(values)
    span = hi - lo
    return "".join(SPARK_BLOCKS[int((v - lo) / span * (len(SPARK_BLOCKS) - 1))] for v in values)


def mean(values: list[float]) -> float:
    return sum(values) / len(values) if values else 0.0


# -- trend CSV ------------------------------------------------------------------------
def write_trend(csv_path: Path, row: dict[str, str]) -> list[dict[str, str]]:
    """Append ``row`` to the trend CSV (created with header if missing), dedupe by run_id."""
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    rows: list[dict[str, str]] = []
    if csv_path.exists():
        with csv_path.open(newline="", encoding="utf-8") as fh:
            rows = [dict(r) for r in csv.DictReader(fh)]
    rows = [r for r in rows if r.get("run_id") != row["run_id"]]
    rows.append(row)
    with csv_path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=CSV_COLUMNS)
        writer.writeheader()
        writer.writerows(rows)
    return rows


# -- markdown report ------------------------------------------------------------------------
def gate_label(metric: str, gates: dict[str, float]) -> str:
    if metric in gates:
        return f"≥ {gates[metric]:g}"
    if metric + "_max" in gates:
        return f"≤ {gates[metric + '_max']:g}"
    return "—"


def build_report_md(
    report: dict[str, Any],
    rows: list[dict[str, str]],
    run_id: str,
    commit: str,
) -> str:
    metrics = report["metrics"]
    gates = report["gates"]
    failed_keys = {f.split("=")[0] for f in report["gates_failed"]}
    now = datetime.now(UTC)
    lines: list[str] = []

    lines.append(f"# VeriForge benchmark — {now.date().isoformat()} @ {commit}")
    lines.append("")
    status = "ALL QUALITY GATES PASSED" if report["passed"] else "QUALITY GATES FAILED"
    lines.append(f"**Status:** {status} · dataset `{report['version']}` · "
                 f"{int(metrics['cases'])} cases · run `{run_id}`")
    if report["gates_failed"]:
        lines.append("")
        lines.append("Failed gates:")
        for failure in report["gates_failed"]:
            lines.append(f"- `{failure}`")

    # Metrics table -------------------------------------------------------------
    lines += ["", "## Metrics", "", "| metric | value | gate | pass |", "| --- | ---: | --- | --- |"]
    for metric in TABLE_METRICS:
        value = metrics[metric]
        label = gate_label(metric, gates)
        verdict = "—" if label == "—" else ("FAIL" if metric in failed_keys else "PASS")
        lines.append(f"| {metric} | {fmt_metric(metric, value)} | {label} | {verdict} |")

    # Delta table vs previous run ------------------------------------------------
    lines += ["", "## Delta vs previous run", ""]
    if len(rows) >= 2:
        prev, curr = rows[-2], rows[-1]
        lines += [
            f"Comparing `{curr['run_id']}` against `{prev['run_id']}`.",
            "",
            "| metric | previous | current | delta |",
            "| --- | ---: | ---: | --- |",
        ]
        for metric in TABLE_METRICS:
            if metric not in CSV_COLUMNS:  # keyword_hits is report-only, not trended
                continue
            p, c = float(prev[metric]), float(curr[metric])
            delta = c - p
            arrow = "▲" if delta > 1e-9 else "▼" if delta < -1e-9 else "="
            sign = "+" if delta > 1e-9 else ""
            lines.append(
                f"| {metric} | {fmt_metric(metric, p)} | {fmt_metric(metric, c)} "
                f"| {arrow} {sign}{fmt_metric(metric, abs(delta))} |"
            )
        lines.append("")
        lines.append(
            "For `avg_latency_ms`, `empty_retrieval_rate` and `forbidden_violations`"
            " a ▼ decrease is the improvement; for every other metric ▲ is."
        )
    else:
        lines.append("_No previous run in `trend.csv` yet — this is the baseline._")

    # Per-category breakdown -------------------------------------------------------
    lines += ["", "## Per-category breakdown", ""]
    by_cat: dict[str, list[dict[str, Any]]] = {}
    for row in report["cases"]:
        by_cat.setdefault(row["category"], []).append(row)
    lines += [
        "| category | cases | recall@5 | mrr | faithfulness | abstained |",
        "| --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    for category in sorted(by_cat):
        cat_rows = by_cat[category]
        rec = mean([r["recall_at_5"] for r in cat_rows]) if category in RETRIEVAL_CATEGORIES else None
        mrr = mean([r["mrr"] for r in cat_rows]) if category in RETRIEVAL_CATEGORIES else None
        supported = [r["faithfulness"] for r in cat_rows if r["status"] == "SUPPORTED"]
        abstained = sum(1 for r in cat_rows if r["abstained"])
        lines.append(
            f"| {category} | {len(cat_rows)} "
            f"| {f'{rec:.3f}' if rec is not None else '—'} "
            f"| {f'{mrr:.3f}' if mrr is not None else '—'} "
            f"| {f'{mean(supported):.3f}' if supported else '—'} "
            f"| {abstained} |"
        )
    lines.append("")
    lines.append(
        "recall@5 / mrr are only scored for retrieval-bearing categories"
        " (retrieval, citation, contradiction); faithfulness only for SUPPORTED answers —"
        " same convention as the evaluation harness."
    )

    # ASCII trend sparks ------------------------------------------------------------
    recent = rows[-12:]
    lines += ["", f"## Trend (last {len(recent)} run{'s' if len(recent) != 1 else ''})", ""]
    lines.append("```")
    for key, label, hint in (
        ("recall_at_5", "recall@5", "higher is better"),
        ("citation_precision", "citation precision", "higher is better"),
        ("avg_latency_ms", "avg latency (ms)", "lower is better"),
    ):
        values = [float(r[key]) for r in recent]
        lines.append(f"{label:<20} {spark(values)}  {fmt_metric(key, values[0])} -> {fmt_metric(key, values[-1])}  ({hint})")
    lines.append("```")
    lines.append("")
    lines.append(
        f"_Generated {now.isoformat()} by `scripts/benchmark.py`. The run is fully offline"
        " and deterministic: the golden evaluation executes against the bundled mock model"
        " provider, so no external API calls are made and results are reproducible (spec §12)._"
    )
    lines.append("")
    return "\n".join(lines)


# -- main ------------------------------------------------------------------------
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="VeriForge golden benchmark: trend CSV + markdown report")
    parser.add_argument("--out", default="benchmarks", help="output directory (default: benchmarks)")
    args = parser.parse_args(argv)

    out_dir = Path(args.out)
    commit = git_commit()
    now = datetime.now(UTC)
    run_id = f"bench_{now.strftime('%Y%m%dT%H%M%S%f')}Z_{commit}"

    platform = Platform()
    report = EvalRunner(platform).run()
    metrics = report["metrics"]

    row = {
        "run_id": run_id,
        "created_at": report["created_at"],
        "git_commit": commit,
        "version": report["version"],
        "recall_at_5": str(metrics["recall_at_5"]),
        "mrr": str(metrics["mrr"]),
        "ndcg_at_5": str(metrics["ndcg_at_5"]),
        "faithfulness": str(metrics["faithfulness"]),
        "citation_precision": str(metrics["citation_precision"]),
        "abstention_precision": str(metrics["abstention_precision"]),
        "abstention_recall": str(metrics["abstention_recall"]),
        "contradiction_f1": str(metrics["contradiction_f1"]),
        "status_accuracy": str(metrics["status_accuracy"]),
        "empty_retrieval_rate": str(metrics["empty_retrieval_rate"]),
        "forbidden_violations": str(int(metrics["forbidden_violations"])),
        "avg_latency_ms": str(metrics["avg_latency_ms"]),
        "cases": str(int(metrics["cases"])),
        "gates_failed": str(len(report["gates_failed"])),
        "passed": "true" if report["passed"] else "false",
    }

    rows = write_trend(out_dir / "trend.csv", row)
    report_md = build_report_md(report, rows, run_id, commit)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "latest.md").write_text(report_md, encoding="utf-8")

    # Short summary -----------------------------------------------------------------
    print(f"benchmark {run_id}  ({report['version']}, {int(metrics['cases'])} cases, commit {commit})")
    print("-" * 64)
    print(f"  recall@5={metrics['recall_at_5']:.3f}  mrr={metrics['mrr']:.3f}  ndcg@5={metrics['ndcg_at_5']:.3f}")
    print(f"  faithfulness={metrics['faithfulness']:.3f}  citation_precision={metrics['citation_precision']:.3f}")
    print(f"  abstention P/R={metrics['abstention_precision']:.3f}/{metrics['abstention_recall']:.3f}"
          f"  contradiction_f1={metrics['contradiction_f1']:.3f}  status_accuracy={metrics['status_accuracy']:.3f}")
    print(f"  avg_latency={metrics['avg_latency_ms']:.0f}ms  forbidden_violations={int(metrics['forbidden_violations'])}")
    print("-" * 64)
    if report["gates_failed"]:
        print("GATES FAILED:")
        for failure in report["gates_failed"]:
            print(f"  - {failure}")
    else:
        print("ALL QUALITY GATES PASSED")
    print(f"trend   {out_dir / 'trend.csv'} ({len(rows)} run{'s' if len(rows) != 1 else ''})")
    print(f"report  {out_dir / 'latest.md'}")
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
