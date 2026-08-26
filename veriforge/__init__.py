"""VeriForge — Evidence-First Autonomous RAGOps Platform.

Core package layout mirrors the specification (VeriForge.md §15):

- veriforge.core          settings, ids, canonical schemas, persistence
- veriforge.ingestion     connectors, parsers, chunking, pipeline
- veriforge.retrieval     dense/keyword/hybrid search, reranking, graph, pipeline
- veriforge.model_gateway provider abstraction, routing, budgets, cost
- veriforge.agents        typed state machine, verification loop
- veriforge.graph         evidence graph, contradiction detection
- veriforge.security      PII, injection defense, secrets, tool policies
- veriforge.observability traces, metrics, cost accounting, feedback
- veriforge.evaluation    golden datasets, metrics, runners, quality gates
- veriforge.api           FastAPI application
- veriforge.worker        asynchronous job runner
"""

__version__ = "0.1.0"
