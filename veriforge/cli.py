"""VeriForge command-line interface: one entry point over the whole platform.

Subcommands mirror the operational surface of the API (spec §7.2): project
and source management, ingestion, retrieval, investigations, evaluation,
demo seeding, serving the API and running the job worker.

Every subcommand operates on the shared ``get_platform()`` instance, so the
CLI and the API see the same stores when run against the same VF_HOME.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC
from typing import Any

from veriforge.platform import get_platform


# -- output helpers ---------------------------------------------------------------
def _print_investigation(result) -> None:
    print(f"status      {result.status}")
    print(f"confidence  {result.confidence:.2f}")
    if result.pii_redacted:
        print("note        PII/secret tokens were redacted from the question")
    print()
    print(result.answer or "(no answer produced)")
    if result.abstention_reason:
        print(f"\nabstention  {result.abstention_reason}")
    if result.requires_approval:
        print("\naction blocked: human approval required before any side effect executes")
    if result.contradictions:
        print("\ncontradictions:")
        for c in result.contradictions:
            print(f"  - [{c.get('severity', '?')}] {c.get('subject')} / {c.get('predicate')}"
                  f" (score={c.get('score', 0):.2f}, hint={c.get('resolution_hint')})")
    if result.citations:
        print("\ncitations:")
        for i, cit in enumerate(result.citations, 1):
            d = cit.model_dump(mode="json")
            print(f"  [{i}] {d.get('source_uri') or d.get('chunk_id')}  chunk={d.get('chunk_id')}")
    print(f"\nlatency {result.latency_ms:.0f}ms  trace_id={result.trace_id}")


def _print_search(query: str, items: list[Any]) -> None:
    if not items:
        print(f"no evidence for: {query}")
        return
    for i, item in enumerate(items, 1):
        print(f"[{i}] {item.final_score:.3f}  {item.source_uri}")
        snippet = " ".join(item.text.split())[:160]
        print(f"    {snippet}")


# -- subcommand handlers ---------------------------------------------------------------
def cmd_init(args) -> int:
    platform = get_platform()
    from datetime import datetime

    from veriforge.core.ids import new_id

    row = {
        "id": new_id("proj"),
        "name": args.name,
        "description": args.description,
        "created_at": datetime.now(UTC).isoformat(),
    }
    platform.project_store.put(row)
    print(row["id"])
    return 0


def cmd_ingest(args) -> int:
    from veriforge.ingestion.pipeline import IngestionPipeline

    report = IngestionPipeline(get_platform()).ingest_source(
        "file", {"path": args.path}, args.project
    )
    summary = report.to_dict()
    print(json.dumps(summary, indent=2))
    return 0 if not report.errors else 1


def cmd_search(args) -> int:
    result = get_platform().pipeline.retrieve(args.query, project_id=args.project, top_k=args.top_k)
    _print_search(args.query, result.items)
    return 0


def cmd_investigate(args) -> int:
    from veriforge.observability.tracing import new_trace

    trace = new_trace(name="investigation", request_id=None)
    result = get_platform().investigate(args.question, project_id=args.project, trace=trace)
    if args.json:
        print(json.dumps(result.model_dump(mode="json"), indent=2))
    else:
        _print_investigation(result)
    return 0


def cmd_eval(args) -> int:
    from veriforge.evaluation.harness import EvalRunner, print_report

    report = EvalRunner(get_platform()).run(project_id=args.project)
    print_report(report)
    return 0 if report["passed"] else 1


def cmd_demo(args) -> int:
    from veriforge.demo import seed_demo

    summary = seed_demo(get_platform())
    print(json.dumps(summary, indent=2))
    return 0


def cmd_serve(args) -> int:
    import uvicorn

    from veriforge.api.app import create_app
    from veriforge.core.config import get_settings

    settings = get_settings()
    host = args.host or settings.host
    port = args.port or settings.port
    print(f"VeriForge API on http://{host}:{port} (docs at /docs)")
    uvicorn.run(create_app(get_platform()), host=host, port=port)
    return 0


def cmd_worker(args) -> int:
    from veriforge.worker import JobWorker

    worker = JobWorker(get_platform(), poll_interval=args.interval)
    if args.once:
        ran = worker.process_batch()
        print(f"processed {'jobs' if ran else 'no queued jobs'}")
        return 0
    worker.install_signal_handlers()
    print(f"veriforge worker started (poll={args.interval}s) — Ctrl-C to stop")
    worker.start()
    print("worker stopped")
    return 0


# -- entry point ---------------------------------------------------------------------------
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="veriforge",
        description="VeriForge — evidence-first autonomous RAGOps platform",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("init", help="Create a project")
    p.add_argument("name")
    p.add_argument("--description", default="")
    p.set_defaults(func=cmd_init)

    p = sub.add_parser("ingest", help="Ingest a local file or directory")
    p.add_argument("path")
    p.add_argument("--project", default="prj_demo")
    p.set_defaults(func=cmd_ingest)

    p = sub.add_parser("search", help="Hybrid retrieval over the evidence store")
    p.add_argument("query")
    p.add_argument("--project", default="")
    p.add_argument("--top-k", type=int, default=5)
    p.set_defaults(func=cmd_search)

    p = sub.add_parser("investigate", help="Run the multi-agent verification pipeline")
    p.add_argument("question")
    p.add_argument("--project", default="")
    p.add_argument("--json", action="store_true", help="Emit the full result as JSON")
    p.set_defaults(func=cmd_investigate)

    p = sub.add_parser("eval", help="Run the golden evaluation with quality gates")
    p.add_argument("--project", default="prj_eval")
    p.set_defaults(func=cmd_eval)

    p = sub.add_parser("demo", help="Seed the demo project with the golden corpus")
    p.set_defaults(func=cmd_demo)

    p = sub.add_parser("serve", help="Serve the FastAPI application")
    p.add_argument("--host", default=None)
    p.add_argument("--port", type=int, default=None)
    p.set_defaults(func=cmd_serve)

    p = sub.add_parser("worker", help="Drain queued background jobs")
    p.add_argument("--interval", type=float, default=1.0)
    p.add_argument("--once", action="store_true")
    p.set_defaults(func=cmd_worker)

    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
