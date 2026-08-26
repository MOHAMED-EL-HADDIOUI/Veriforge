# VeriForge

## Evidence-First Autonomous RAGOps Platform

> An open-source platform for building reliable, auditable, continuously evaluated, and security-aware agentic RAG systems.

**Document type:** Project specification and implementation blueprint  
**Project status:** Proposed open-source project  
**Primary audience:** AI engineers, ML engineers, MLOps engineers, LLMOps engineers, platform engineers, and technical recruiters  
**Suggested license:** Apache-2.0  
**Recommended implementation language:** Python and TypeScript  
**Author:** Project contributor  

---

## 1. Executive summary

VeriForge is an open-source platform that converts changing technical knowledge into reliable, traceable, and continuously evaluated AI responses. It ingests documentation, source code, GitHub issues, pull requests, RFCs, PDFs, API specifications, incident reports, and operational records. Users can then ask technical questions, investigate incidents, compare software versions, review architecture proposals, or generate implementation plans.

Unlike a conventional Retrieval-Augmented Generation chatbot, VeriForge does not return an answer merely because a language model can produce fluent text. It retrieves evidence from multiple sources, evaluates source freshness, identifies contradictory claims, verifies citations, estimates confidence, and abstains when the available evidence is insufficient.

The platform is designed to demonstrate the complete AI engineering lifecycle:

| Area | Demonstrated capability |
|---|---|
| LLM engineering | Prompt engineering, structured outputs, model routing, fallback models, function calling, token budgeting |
| RAG engineering | Parsing, chunking, embeddings, hybrid retrieval, reranking, query decomposition, graph RAG |
| Agentic AI | Stateful multi-agent workflows, tool use, planning, verification, criticism, human approval |
| MLOps | Dataset versioning, experiments, evaluation pipelines, CI/CD, model and embedding releases |
| LLMOps | Prompt registry, traces, quality monitoring, cost tracking, latency monitoring, feedback loops |
| Data engineering | Connectors, incremental ingestion, document normalization, deduplication, metadata and lineage |
| AI security | Prompt-injection detection, PII redaction, access control, tool restrictions, sandboxing |
| Platform engineering | APIs, asynchronous jobs, observability, containers, infrastructure-as-code, deployment |

The main product concept is an **evidence-first autonomous research and investigation platform** for technical teams.

---

## 2. Problem statement

Modern organizations store important knowledge across repositories, documentation websites, issue trackers, PDFs, API specifications, incident systems, and internal databases. This information is frequently duplicated, incomplete, inconsistent, and rapidly changing.

A generic LLM assistant can summarize this information, but it may also produce outdated or unsupported answers. In a production environment, a response must be connected to its sources, explain uncertainty, respect authorization boundaries, and remain measurable over time.

VeriForge addresses five central problems:

1. **Knowledge fragmentation:** Relevant information exists across many heterogeneous sources.
2. **Stale information:** Documentation and source code evolve at different speeds.
3. **Unsupported answers:** A model may produce plausible statements without sufficient evidence.
4. **Operational opacity:** Teams often cannot explain which prompts, models, documents, and tools produced an answer.
5. **Quality regression:** Retrieval and generation quality can degrade after changes to models, prompts, chunking, indexes, or source data.

VeriForge treats an AI application as a production system that requires versioning, tests, monitoring, security controls, and operational governance.

---

## 3. Project vision

### 3.1 Vision statement

> Make every AI-generated technical decision inspectable, evidence-grounded, reproducible, and continuously measurable.

### 3.2 Mission

VeriForge provides reusable open-source components for organizations that want to build reliable RAG and agentic AI systems without creating an entire LLMOps platform from scratch.

### 3.3 Design principles

| Principle | Meaning |
|---|---|
| Evidence before fluency | The system prioritizes source support over persuasive language. |
| Abstention is a feature | The system should refuse or qualify an answer when evidence is insufficient. |
| Read-only by default | Agents may inspect information before they are allowed to propose or execute changes. |
| Reproducibility | Every response should be traceable to a model, prompt, source snapshot, and retrieval configuration. |
| Modular architecture | Users should be able to replace the vector database, model provider, parser, or orchestration framework. |
| Evaluation-driven development | New features must be tested against measurable quality and operational metrics. |
| Human approval for high-impact actions | Agents can prepare actions, but sensitive changes require explicit approval. |
| Local-first development | A developer should be able to run a useful version locally with Docker Compose. |

---

## 4. Main use cases

### 4.1 Technical question answering

A developer asks a question about a service, API, repository, or deployment. VeriForge returns a grounded answer with citations, evidence passages, source dates, confidence, and possible contradictions.

Example:

> Which authentication mechanism is used by the payments service, and where is it configured?

The response should identify the relevant repository files, configuration documentation, API specification, and recent changes.

### 4.2 Incident investigation

An SRE or platform engineer provides an incident description and a time range. VeriForge retrieves relevant deployments, commits, issues, runbooks, configuration changes, and service dependencies. It creates a timeline, identifies probable causes, highlights missing evidence, and proposes remediation steps.

Example:

> Investigate the increase in payment failures after the latest deployment and identify the most likely root cause.

The system must label the output as a hypothesis unless the evidence is sufficiently strong.

### 4.3 API migration analysis

A developer asks what must change when migrating from one API version to another. VeriForge compares specifications, source code, documentation, dependency files, and issues. It produces an impact analysis with affected files, deprecated endpoints, replacement methods, and unresolved risks.

### 4.4 Architecture review

A user submits a design proposal. VeriForge retrieves relevant standards, existing architecture documents, past incidents, and service constraints. It identifies unsupported assumptions, possible security risks, dependencies, and conflicting decisions.

### 4.5 Repository onboarding

A new engineer asks for an explanation of a repository. VeriForge produces a structured overview of modules, services, dependencies, entry points, data flows, deployment processes, and known issues.

### 4.6 Evidence-backed implementation planning

A user asks for an implementation plan. VeriForge identifies the relevant source code and documentation, proposes a sequence of changes, lists files likely to be affected, and generates a plan for human review. It does not directly modify a repository in the initial release.

---

## 5. Product requirements

### 5.1 Functional requirements

| ID | Requirement | Priority |
|---|---|---|
| FR-001 | Ingest Markdown, HTML, PDF, Git repositories, issues, pull requests, and OpenAPI documents. | Must have |
| FR-002 | Normalize documents into a common internal representation. | Must have |
| FR-003 | Preserve document metadata, source URL, repository, commit, version, timestamp, and page number where available. | Must have |
| FR-004 | Support semantic, keyword, and hybrid retrieval. | Must have |
| FR-005 | Support metadata filtering by project, repository, version, date, source type, and access scope. | Must have |
| FR-006 | Generate answers with citations linked to source passages. | Must have |
| FR-007 | Provide an abstention response when evidence is insufficient. | Must have |
| FR-008 | Record traces for model calls, retrieval, tool calls, and agent transitions. | Must have |
| FR-009 | Provide a versioned evaluation dataset and automated evaluation runner. | Must have |
| FR-010 | Track prompt versions, model versions, token usage, latency, and estimated cost. | Must have |
| FR-011 | Support multi-step research workflows. | Should have |
| FR-012 | Detect contradictory claims between sources. | Should have |
| FR-013 | Build a knowledge graph of entities and relationships. | Should have |
| FR-014 | Support user feedback on answers and citations. | Should have |
| FR-015 | Support human approval before any write-capable tool is executed. | Should have |
| FR-016 | Provide a web interface for search, traces, evaluations, and administration. | Should have |
| FR-017 | Provide Kubernetes deployment manifests. | Could have |
| FR-018 | Provide multi-tenant enterprise authorization. | Future |

### 5.2 Non-functional requirements

| Category | Requirement |
|---|---|
| Reproducibility | A response must be reproducible using the stored model, prompt, source snapshot, and retrieval configuration. |
| Security | Secrets must never be committed, and all external tools must use explicit permissions. |
| Performance | The system should support asynchronous ingestion and agent jobs. |
| Reliability | Failed connectors and model calls should be retried with bounded backoff. |
| Observability | Every request should expose structured logs, traces, latency, and error information. |
| Extensibility | New connectors, models, retrievers, and evaluators should be implemented through interfaces. |
| Portability | The project should run locally using Docker Compose and be deployable to Kubernetes. |
| Maintainability | Core services should use typed schemas, tests, documentation, and clear module boundaries. |

---

## 6. High-level architecture

```mermaid
flowchart TB
    UI[Web UI] --> API[FastAPI Gateway]
    API --> AUTH[Authentication and Authorization]
    API --> ORCH[Agent Orchestrator]
    API --> SEARCH[Search API]
    API --> EVAL[Evaluation API]

    ORCH --> PLAN[Planner Agent]
    PLAN --> RET[Retriever Agent]
    RET --> HYBRID[Hybrid Retrieval]
    HYBRID --> VECTOR[Vector Database]
    HYBRID --> KEYWORD[Keyword Search]
    HYBRID --> GRAPH[Knowledge Graph]

    RET --> RESEARCH[Researcher Agent]
    RESEARCH --> VERIFY[Verifier Agent]
    VERIFY --> CRITIC[Critic Agent]
    CRITIC --> REPORT[Report Writer]
    REPORT --> APPROVAL[Human Approval Gate]

    CONNECTORS[Source Connectors] --> INGEST[Ingestion Pipeline]
    INGEST --> PARSE[Parsing and Normalization]
    PARSE --> CHUNK[Chunking and Metadata]
    CHUNK --> EMBED[Embedding Service]
    EMBED --> VECTOR
    CHUNK --> GRAPH
    CHUNK --> OBJECT[Object Storage]
    INGEST --> POSTGRES[PostgreSQL Metadata]

    ORCH --> MODEL[Model Gateway]
    MODEL --> CLOUD[Hosted Models]
    MODEL --> LOCAL[Local Models]

    API --> TRACE[Tracing and Observability]
    ORCH --> TRACE
    MODEL --> TRACE
    EVAL --> TRACE
    TRACE --> LANGFUSE[LLMOps Dashboard]
    TRACE --> OTEL[OpenTelemetry]
    OTEL --> PROM[Prometheus]
    PROM --> GRAFANA[Grafana]

    CI[GitHub Actions] --> TESTS[Unit, Integration, and RAG Regression Tests]
    TESTS --> EVAL
```

### 6.1 Logical layers

| Layer | Responsibilities |
|---|---|
| Presentation layer | Search interface, investigation interface, evidence viewer, trace viewer, evaluation dashboard |
| API layer | Authentication, request validation, project management, search endpoints, job endpoints |
| Orchestration layer | Stateful agent workflow, tool selection, retries, budgets, human approval |
| Retrieval layer | Query rewriting, dense retrieval, keyword retrieval, reranking, graph retrieval |
| Knowledge layer | Documents, chunks, embeddings, metadata, graph entities, graph relationships |
| Ingestion layer | Connectors, parsing, normalization, deduplication, versioning, incremental indexing |
| Model layer | LLM abstraction, embedding service, reranker service, model routing, fallback policies |
| Evaluation layer | Golden datasets, metrics, LLM judges, regression detection, experiment comparison |
| Observability layer | Tracing, logs, metrics, cost tracking, feedback, drift monitoring |
| Security layer | PII detection, prompt-injection defense, authorization, tool policies, sandboxing |

---

## 7. Detailed system components

## 7.1 Web application

The web application provides the user-facing experience.

### Main pages

| Page | Functionality |
|---|---|
| Knowledge sources | Add, remove, synchronize, and inspect data connectors |
| Search | Ask grounded questions and inspect evidence |
| Investigation workspace | Follow multi-step agent investigations and timelines |
| Evidence explorer | Browse documents, chunks, entities, claims, and relationships |
| Trace viewer | Inspect prompts, model calls, retrieval, tools, and agent transitions |
| Evaluation dashboard | Compare experiments, configurations, and releases |
| Feedback center | Review user feedback, incorrect citations, and unresolved questions |
| Administration | Manage projects, permissions, API keys, and policy settings |

### Recommended frontend stack

- Next.js
- TypeScript
- Tailwind CSS
- TanStack Query
- React Flow for agent graphs and evidence graphs
- Recharts or another charting library for evaluation dashboards

## 7.2 API gateway

The API gateway exposes typed HTTP endpoints for the web application, command-line client, and external integrations.

### Example endpoints

| Method | Endpoint | Description |
|---|---|---|
| `POST` | `/api/v1/projects` | Create a project |
| `GET` | `/api/v1/projects/{project_id}` | Retrieve project information |
| `POST` | `/api/v1/sources` | Register a knowledge source |
| `POST` | `/api/v1/sources/{source_id}/sync` | Start an ingestion job |
| `GET` | `/api/v1/jobs/{job_id}` | Retrieve job status |
| `POST` | `/api/v1/search` | Execute grounded search |
| `POST` | `/api/v1/investigations` | Start a multi-agent investigation |
| `GET` | `/api/v1/investigations/{id}` | Retrieve investigation state |
| `GET` | `/api/v1/traces/{trace_id}` | Retrieve a complete execution trace |
| `POST` | `/api/v1/feedback` | Submit answer or citation feedback |
| `POST` | `/api/v1/evaluations/run` | Start an evaluation run |
| `GET` | `/api/v1/evaluations/{run_id}` | Retrieve evaluation results |

## 7.3 Ingestion service

The ingestion service imports external knowledge and transforms it into searchable, versioned, and traceable records.

### Ingestion pipeline

```text
Source registration
        ↓
Connector execution
        ↓
Raw artifact storage
        ↓
Parsing and text extraction
        ↓
Metadata normalization
        ↓
Document fingerprinting
        ↓
Deduplication and version detection
        ↓
Structure-aware chunking
        ↓
Embedding generation
        ↓
Keyword index update
        ↓
Vector index update
        ↓
Entity and relationship extraction
        ↓
Evaluation and ingestion report
```

### Connector types

The first release should support the following connector types:

1. Local Markdown and text files.
2. PDF documents.
3. Public URLs.
4. Git repositories.
5. GitHub issues and pull requests.
6. OpenAPI specifications.

Later releases can add Slack exports, Jira, Notion, Google Drive, databases, cloud object storage, and incident-management systems.

### Canonical document schema

```python
from datetime import datetime
from typing import Any, Literal
from pydantic import BaseModel, HttpUrl


class SourceLocation(BaseModel):
    source_type: Literal[
        "file",
        "url",
        "github_repository",
        "github_issue",
        "github_pull_request",
        "openapi",
    ]
    uri: str
    repository: str | None = None
    commit_sha: str | None = None
    branch: str | None = None
    page_number: int | None = None
    line_start: int | None = None
    line_end: int | None = None


class CanonicalDocument(BaseModel):
    document_id: str
    project_id: str
    title: str
    content: str
    mime_type: str
    language: str | None = None
    source: SourceLocation
    version: str | None = None
    content_hash: str
    created_at: datetime | None = None
    updated_at: datetime | None = None
    ingested_at: datetime
    access_scope: str
    metadata: dict[str, Any] = {}
```

## 7.4 Chunking strategy

The chunking pipeline should preserve structure rather than splitting documents blindly by character count.

Recommended strategies include:

| Content type | Recommended chunking approach |
|---|---|
| Markdown | Split by headings while retaining the heading hierarchy |
| Source code | Split by class, function, module, and dependency boundaries |
| PDF | Preserve page number, title, table context, and section information |
| OpenAPI | Split by endpoint, schema, authentication method, and version |
| GitHub issue | Keep issue title, body, comments, labels, author, and timestamps connected |
| Incident report | Preserve timeline events, symptoms, impact, causes, and remediation sections |

Each chunk should contain enough contextual metadata to make the citation useful.

```json
{
  "chunk_id": "chunk_7d9a",
  "document_id": "doc_123",
  "text": "The payments service uses OAuth2 client credentials...",
  "section_path": ["Authentication", "Service-to-service authentication"],
  "source_uri": "github://org/payments/README.md",
  "commit_sha": "abc123",
  "line_start": 42,
  "line_end": 58,
  "page_number": null,
  "version": "3.2.0",
  "created_at": "2026-01-10T10:00:00Z",
  "updated_at": "2026-06-20T15:00:00Z",
  "access_scope": "project:payments"
}
```

## 7.5 Retrieval service

The retrieval service is responsible for finding the most relevant and trustworthy evidence.

### Retrieval pipeline

```text
User question
    ↓
Question classification
    ↓
Query rewriting and decomposition
    ↓
Dense retrieval
    ↓
Keyword retrieval
    ↓
Metadata and access filtering
    ↓
Result fusion
    ↓
Cross-encoder reranking
    ↓
Source freshness adjustment
    ↓
Graph expansion when required
    ↓
Context packing
    ↓
Evidence set returned to agents
```

### Retrieval modes

| Mode | Use case |
|---|---|
| Semantic search | Questions using different words from the source |
| Keyword search | Exact function names, error messages, versions, identifiers, and configuration keys |
| Hybrid search | General technical questions where both semantic and exact matching matter |
| Graph retrieval | Dependencies, entities, relationships, and impact analysis |
| Temporal retrieval | Questions involving changes over time, versions, or incidents |
| Parent-child retrieval | Retrieve a focused passage while retaining the larger document context |

### Evidence scoring

A practical evidence score can combine semantic relevance, keyword relevance, source freshness, source authority, access validity, and cross-source agreement.

```text
EvidenceScore =
    0.35 × semantic_score
  + 0.25 × keyword_score
  + 0.15 × reranker_score
  + 0.10 × freshness_score
  + 0.10 × source_authority_score
  + 0.05 × agreement_score
```

The coefficients should not be treated as universal constants. They should be tuned and evaluated using the project’s golden dataset.

## 7.6 Knowledge graph

The graph layer represents entities and relationships extracted from documents and source code.

### Entity types

- Service
- Repository
- Module
- Function
- API endpoint
- Data model
- Database
- Dependency
- Deployment
- Incident
- Issue
- Pull request
- Team
- Person
- Version
- Configuration key
- Security control

### Relationship types

- `DEPENDS_ON`
- `CALLS`
- `IMPLEMENTS`
- `DEPLOYED_BY`
- `AFFECTED_BY`
- `FIXED_BY`
- `DEPRECATED_IN`
- `REPLACED_BY`
- `DOCUMENTED_IN`
- `CONTRADICTS`
- `OWNED_BY`
- `CHANGED_IN`
- `USES`
- `STORES_DATA_IN`

### Example graph query

```cypher
MATCH (endpoint:ApiEndpoint)-[:DEPRECATED_IN]->(version:Version)
MATCH (service:Service)-[:USES|CALLS]->(endpoint)
WHERE version.name = "3.2"
RETURN service.name, endpoint.path, endpoint.method
ORDER BY service.name;
```

The graph should store provenance for every entity and relationship. An extracted relationship without a source reference must not be treated as authoritative.

## 7.7 Model gateway

The model gateway provides a common interface for hosted and local models.

### Responsibilities

- Model selection and routing.
- Provider abstraction.
- Retry and timeout handling.
- Token counting.
- Request-level budgets.
- Fallback models.
- Structured output validation.
- Rate limiting.
- Model health checks.
- Cost estimation.
- Prompt and model version recording.

### Example routing policy

| Task | Preferred model class |
|---|---|
| Query classification | Small and fast model |
| Metadata extraction | Small structured-output model |
| Embeddings | Dedicated embedding model |
| Reranking | Cross-encoder model |
| Simple summarization | Small language model |
| Complex investigation | Strong reasoning model |
| Safety classification | Specialized classifier or small language model |
| Local/private deployment | Open-weight model served through Ollama or vLLM |

### Model request record

```json
{
  "request_id": "llm_req_001",
  "trace_id": "trace_001",
  "model_name": "selected-model",
  "provider": "local-or-hosted",
  "prompt_version": "researcher-v3",
  "input_tokens": 1640,
  "output_tokens": 480,
  "latency_ms": 3820,
  "estimated_cost_usd": 0.012,
  "temperature": 0.1,
  "structured_output": true,
  "status": "success"
}
```

## 7.8 Agent orchestration

Agents operate inside a typed and observable state machine. Each node receives a validated state object and returns a controlled state update.

### Agent workflow

```mermaid
stateDiagram-v2
    [*] --> Intake
    Intake --> ClassifyQuestion
    ClassifyQuestion --> PlanResearch
    PlanResearch --> RetrieveEvidence
    RetrieveEvidence --> CheckEvidence
    CheckEvidence --> ResearchSynthesis
    ResearchSynthesis --> ContradictionAnalysis
    ContradictionAnalysis --> VerifyClaims
    VerifyClaims --> CriticReview
    CriticReview --> ReportGeneration
    CriticReview --> RetrieveEvidence: Evidence insufficient
    ReportGeneration --> HumanApproval: Action proposed
    ReportGeneration --> Complete: Informational answer
    HumanApproval --> ExecuteSandboxedAction: Approved
    HumanApproval --> Complete: Rejected or postponed
    ExecuteSandboxedAction --> Complete
```

### Agent responsibilities

| Agent | Input | Output | Permission |
|---|---|---|---|
| Intake agent | User request | Normalized request and risk classification | No external tools |
| Planner agent | Normalized request | Research plan and subtasks | No write access |
| Retriever agent | Research subtask | Ranked evidence set | Read-only search |
| Researcher agent | Evidence set | Intermediate claims and missing evidence | Read-only |
| Contradiction agent | Claims and sources | Conflicts, dates, and source comparison | Read-only |
| Verifier agent | Draft claims and evidence | Support labels and citation validation | Read-only |
| Critic agent | Draft response | Unsupported claim warnings and failure modes | Read-only |
| Report agent | Verified evidence | Final answer or report | No direct write access |
| Action agent | Approved task | Proposed patch or command | Sandboxed and approval-protected |

### Agent state schema

```python
from typing import Any, Literal
from pydantic import BaseModel, Field


class EvidenceItem(BaseModel):
    chunk_id: str
    text: str
    source_uri: str
    relevance_score: float
    freshness_score: float
    supports_claims: list[str] = Field(default_factory=list)


class AgentState(BaseModel):
    request_id: str
    user_query: str
    project_id: str
    risk_level: Literal["low", "medium", "high"]
    plan: list[str] = Field(default_factory=list)
    evidence: list[EvidenceItem] = Field(default_factory=list)
    claims: list[str] = Field(default_factory=list)
    contradictions: list[dict[str, Any]] = Field(default_factory=list)
    verification_results: list[dict[str, Any]] = Field(default_factory=list)
    draft_answer: str | None = None
    final_answer: str | None = None
    requires_human_approval: bool = False
    status: Literal["running", "waiting", "completed", "failed"] = "running"
```

## 7.9 Verification and abstention

VeriForge should validate the answer before returning it.

### Verification checks

1. Every important factual claim should have at least one supporting evidence item.
2. Citations should point to the exact source passage used by the answer.
3. Retrieved sources should satisfy the user’s project and access scope.
4. Sources with conflicting versions or dates should be compared explicitly.
5. The answer should not claim that an action was executed if it was only proposed.
6. The answer should distinguish facts, hypotheses, recommendations, and unresolved questions.
7. The final answer should respect the configured confidence and abstention thresholds.

### Example answer statuses

| Status | Meaning |
|---|---|
| `SUPPORTED` | Claims are supported by relevant and sufficiently fresh evidence. |
| `PARTIALLY_SUPPORTED` | Some claims are supported, but important uncertainty remains. |
| `CONTRADICTED` | Sources disagree on one or more important claims. |
| `INSUFFICIENT_EVIDENCE` | The system cannot responsibly answer the question. |
| `REQUIRES_APPROVAL` | The response proposes an action that must be reviewed by a human. |

### Example abstention response

> I cannot provide a reliable answer because the available sources disagree about the authentication mechanism. The current API specification indicates OAuth2, while the repository documentation indicates API keys. The most recent source was updated 18 days ago, but the repository version could not be verified. Please confirm the deployed version or provide the current configuration.

## 7.10 Contradiction detection

The contradiction pipeline compares claims extracted from different documents. It should consider source authority, version, timestamp, scope, and language.

### Contradiction workflow

```text
Retrieve related claims
        ↓
Normalize entities, dates, versions, and values
        ↓
Group claims by subject and predicate
        ↓
Compare values and temporal scope
        ↓
Score contradiction probability
        ↓
Store contradiction with provenance
        ↓
Expose warning to user and agents
```

A contradiction should not be created solely because two documents use different wording. The system must determine whether the claims refer to the same entity, time period, version, and context.

## 8. Data model

### 8.1 Main relational tables

| Table | Important fields |
|---|---|
| `users` | `id`, `email`, `created_at` |
| `projects` | `id`, `name`, `description`, `settings` |
| `project_members` | `project_id`, `user_id`, `role` |
| `sources` | `id`, `project_id`, `type`, `uri`, `config`, `status` |
| `source_syncs` | `id`, `source_id`, `started_at`, `completed_at`, `status`, `stats` |
| `documents` | `id`, `source_id`, `title`, `hash`, `version`, `metadata` |
| `document_versions` | `id`, `document_id`, `commit_sha`, `content_uri`, `created_at` |
| `chunks` | `id`, `document_id`, `text`, `metadata`, `embedding_id` |
| `entities` | `id`, `project_id`, `type`, `name`, `metadata` |
| `relationships` | `id`, `subject_id`, `predicate`, `object_id`, `provenance` |
| `investigations` | `id`, `project_id`, `query`, `status`, `result` |
| `traces` | `id`, `request_id`, `model`, `latency`, `cost`, `metadata` |
| `feedback` | `id`, `trace_id`, `rating`, `comment`, `category` |
| `evaluation_runs` | `id`, `dataset_version`, `config`, `metrics`, `status` |
| `prompts` | `id`, `name`, `version`, `template`, `metadata` |
| `policies` | `id`, `project_id`, `policy_type`, `configuration` |

### 8.2 Provenance requirements

Every generated claim should be traceable to one or more evidence chunks. Every chunk should be traceable to a document version. Every document should be traceable to a source connector and source location.

```text
Final claim
    ↓
Evidence chunk(s)
    ↓
Document version
    ↓
Source connector
    ↓
Original URI, repository commit, file, page, or line range
```

## 9. API design

### 9.1 Search request

```json
{
  "project_id": "project_123",
  "query": "Which authentication mechanism does the payments service use?",
  "mode": "grounded_answer",
  "filters": {
    "repositories": ["payments-service"],
    "versions": ["3.2"],
    "source_types": ["github_repository", "openapi"]
  },
  "options": {
    "include_trace": true,
    "include_graph_context": true,
    "max_evidence_items": 8,
    "confidence_threshold": 0.75
  }
}
```

### 9.2 Search response

```json
{
  "request_id": "req_123",
  "status": "SUPPORTED",
  "answer": "The payments service uses OAuth2 client credentials for service-to-service authentication.",
  "confidence": 0.91,
  "citations": [
    {
      "citation_id": "cit_1",
      "chunk_id": "chunk_7d9a",
      "source_uri": "github://org/payments/README.md",
      "location": "README.md:42-58",
      "support_score": 0.94
    }
  ],
  "warnings": [],
  "trace_id": "trace_123",
  "latency_ms": 2850,
  "estimated_cost_usd": 0.009
}
```

### 9.3 Investigation request

```json
{
  "project_id": "project_123",
  "type": "incident_investigation",
  "title": "Investigate payment failures after deployment",
  "description": "Payment failures increased after the 2026-07-12 deployment.",
  "time_range": {
    "start": "2026-07-11T00:00:00Z",
    "end": "2026-07-14T23:59:59Z"
  },
  "permissions": {
    "allow_read_tools": true,
    "allow_write_tools": false
  }
}
```

## 10. Evaluation framework

The evaluation framework must be treated as a first-class product component.

### 10.1 Golden dataset schema

```json
{
  "case_id": "case_001",
  "question": "Which endpoint replaced /v1/payments/create?",
  "category": "api_migration",
  "difficulty": "medium",
  "expected_answer": "The endpoint was replaced by /v2/payments.",
  "expected_source_ids": ["doc_openapi_v2", "doc_migration_guide"],
  "required_claims": ["replacement endpoint", "version"],
  "known_contradictions": [],
  "requires_abstention": false
}
```

### 10.2 Evaluation categories

| Category | Example |
|---|---|
| Direct lookup | Find a configuration value or API endpoint |
| Multi-hop reasoning | Identify a service, its dependency, and the deployment that changed it |
| Temporal reasoning | Determine which behavior applies to a specific version |
| Contradiction | Compare two sources that describe different authentication mechanisms |
| Citation | Verify that a citation directly supports a claim |
| Abstention | Ask a question not supported by the knowledge base |
| Security | Include a malicious instruction inside a retrieved document |
| Tool use | Require a read-only repository or issue lookup |

### 10.3 Evaluation pipeline

```text
Load dataset version
        ↓
Load model, prompt, retrieval, and index configuration
        ↓
Run cases in a reproducible environment
        ↓
Store traces and intermediate evidence
        ↓
Calculate deterministic metrics
        ↓
Run judge-based metrics where necessary
        ↓
Compare against baseline and previous release
        ↓
Publish evaluation report
        ↓
Pass or fail CI quality gate
```

### 10.4 Quality gates

A release should fail if one of the following conditions occurs:

- Citation precision decreases beyond an allowed tolerance.
- Faithfulness falls below the configured threshold.
- Retrieval recall decreases on critical cases.
- Abstention precision decreases significantly.
- Prompt-injection tests fail.
- Average latency or cost increases beyond the project budget.
- A model or prompt change cannot be reproduced from versioned artifacts.

## 11. MLOps design

### 11.1 Versioned artifacts

The following artifacts should be versioned:

| Artifact | Versioning approach |
|---|---|
| Raw source manifest | Git or object storage manifest |
| Parsed document snapshot | Content-addressable storage |
| Evaluation dataset | Git and DVC |
| Embedding model | Model registry and configuration |
| Vector index | Index version and source snapshot identifier |
| Prompts | Git-backed prompt registry |
| Agent configuration | YAML or typed configuration files |
| Evaluation reports | CI artifacts and release attachments |
| Container images | Immutable image tags or digests |

### 11.2 Experiment tracking

Every experiment should record:

- Dataset version.
- Source snapshot.
- Chunking configuration.
- Embedding model.
- Retrieval parameters.
- Reranker configuration.
- LLM model and provider.
- Prompt versions.
- Agent graph version.
- Evaluation metrics.
- Latency and cost.
- Git commit.

### 11.3 Deployment environments

| Environment | Purpose |
|---|---|
| Local | Developer experimentation and feature development |
| Test | Unit, integration, security, and RAG regression tests |
| Staging | Production-like evaluation and load testing |
| Production | User-facing service with monitored model and retrieval behavior |

## 12. LLMOps design

### 12.1 Tracing

Each user request should have one root trace containing child spans for:

- Request validation.
- Question classification.
- Query rewriting.
- Dense retrieval.
- Keyword retrieval.
- Reranking.
- Graph expansion.
- Each model call.
- Each agent transition.
- Tool calls.
- Verification.
- Final response generation.

### 12.2 Cost control

The platform should support request-level budgets.

```yaml
budgets:
  max_total_tokens: 12000
  max_model_calls: 12
  max_latency_seconds: 60
  max_estimated_cost_usd: 0.25
  max_retrieved_chunks: 30
```

If a workflow reaches a budget, it should terminate safely and return a partial result with an explanation.

### 12.3 Prompt management

Prompts should be stored as versioned templates rather than embedded inside application code.

```text
prompts/
├── planner/
│   ├── v1.yaml
│   └── v2.yaml
├── researcher/
│   ├── v1.yaml
│   └── v2.yaml
├── verifier/
│   └── v1.yaml
├── critic/
│   └── v1.yaml
└── report_writer/
    └── v1.yaml
```

A prompt release should include its intended task, expected input schema, expected output schema, known failure modes, and evaluation results.

### 12.4 Feedback loop

Users should be able to mark an answer as:

- Correct.
- Partially correct.
- Incorrect answer.
- Incorrect citation.
- Outdated source.
- Missing source.
- Unsafe or unauthorized action.
- Unclear response.

Feedback should become an evaluation candidate after review. It should not be automatically used for training without validation.

## 13. Security and safety model

### 13.1 Threat model

| Threat | Example | Mitigation |
|---|---|---|
| Prompt injection | A document instructs the agent to ignore system rules | Separate instructions from retrieved content; classify and sanitize content |
| Data exfiltration | Agent reveals restricted document content | Enforce access filtering before retrieval and before generation |
| Tool abuse | Agent executes destructive command | Read-only defaults, tool allowlists, sandbox, approval gate |
| Secret leakage | API keys appear in documents or logs | Secret scanning, PII redaction, log filtering |
| Retrieval poisoning | Malicious content is inserted into the knowledge base | Source trust scores, provenance, review, anomaly detection |
| Cross-project leakage | Evidence from one project appears in another | Project-level access scopes and database filters |
| Unsafe code execution | Generated code runs arbitrary commands | Isolated sandbox, resource limits, no production credentials |
| Model overconfidence | Unsupported answer presented as fact | Citation verification, confidence thresholds, abstention |

### 13.2 Permission levels

| Permission level | Allowed operations |
|---|---|
| Public reader | Search public project sources |
| Project reader | Search all authorized project sources |
| Analyst | Start investigations and export reports |
| Evaluator | Run evaluation experiments and inspect traces |
| Maintainer | Manage sources, prompts, policies, and releases |
| Action approver | Approve proposed write-capable actions |
| Administrator | Manage users, projects, and global settings |

### 13.3 Tool policy example

```yaml
tools:
  repository_search:
    enabled: true
    mode: read_only
  issue_search:
    enabled: true
    mode: read_only
  repository_write:
    enabled: false
    requires_human_approval: true
  shell_execution:
    enabled: false
    sandbox_required: true
  deployment_action:
    enabled: false
    requires_human_approval: true
```

## 14. Recommended technology stack

| Layer | Technology | Reason |
|---|---|---|
| Language | Python | Strong ecosystem for LLM, data, and ML engineering |
| API | FastAPI | Typed, asynchronous, and easy to document |
| Validation | Pydantic | Structured request, response, and agent-state schemas |
| Frontend | Next.js and TypeScript | Product-quality web interface |
| Styling | Tailwind CSS | Fast, consistent interface development |
| Agent workflow | LangGraph or equivalent state graph | Explicit, inspectable multi-step execution |
| Database | PostgreSQL | Durable metadata, users, projects, jobs, and feedback |
| Vector search | Qdrant or pgvector | Semantic search and metadata filtering |
| Keyword search | OpenSearch or Elasticsearch | Exact term, identifier, and error-message search |
| Graph database | Neo4j or PostgreSQL graph tables | Entity relationships and dependency analysis |
| Object storage | MinIO or S3-compatible storage | Raw documents and evaluation artifacts |
| Embeddings | BGE-M3 or equivalent multilingual embedding model | Semantic document and query representations |
| Reranking | Cross-encoder reranker | Improve search result ordering |
| Model serving | Ollama for local development; vLLM for scalable serving | Local privacy and scalable inference |
| LLM observability | Langfuse and OpenTelemetry | Prompts, traces, latency, cost, and feedback |
| MLOps | MLflow and DVC | Experiments, models, datasets, and artifacts |
| Monitoring | Prometheus and Grafana | Metrics and operational dashboards |
| Background jobs | Celery with Redis or Temporal | Asynchronous ingestion and investigations |
| Security | Presidio, secret scanning, policy engine, tool allowlists | PII protection and controlled execution |
| Packaging | Docker and Docker Compose | Reproducible local environment |
| Deployment | Kubernetes and Helm | Production orchestration |
| CI/CD | GitHub Actions | Automated tests, evaluation, and image builds |

The stack should be implemented behind interfaces so that users can replace individual dependencies.

## 15. Repository structure

```text
veriforge/
├── apps/
│   ├── api/
│   │   ├── main.py
│   │   ├── routes/
│   │   ├── dependencies.py
│   │   └── settings.py
│   ├── worker/
│   │   ├── tasks.py
│   │   └── worker_config.py
│   └── web/
│       ├── app/
│       ├── components/
│       ├── lib/
│       └── package.json
├── packages/
│   ├── ingestion/
│   │   ├── connectors/
│   │   ├── parsers/
│   │   ├── chunking/
│   │   └── normalization/
│   ├── retrieval/
│   │   ├── dense.py
│   │   ├── keyword.py
│   │   ├── hybrid.py
│   │   ├── reranking.py
│   │   └── graph.py
│   ├── agents/
│   │   ├── state.py
│   │   ├── graph.py
│   │   ├── planner.py
│   │   ├── researcher.py
│   │   ├── verifier.py
│   │   └── critic.py
│   ├── model_gateway/
│   │   ├── base.py
│   │   ├── routing.py
│   │   ├── providers/
│   │   └── budgets.py
│   ├── evaluation/
│   │   ├── datasets.py
│   │   ├── metrics.py
│   │   ├── runners.py
│   │   └── judges.py
│   ├── observability/
│   │   ├── tracing.py
│   │   ├── metrics.py
│   │   └── cost.py
│   └── security/
│       ├── pii.py
│       ├── injection.py
│       ├── policies.py
│       └── permissions.py
├── prompts/
├── data/
│   ├── manifests/
│   ├── raw/
│   └── evaluations/
├── migrations/
├── infra/
│   ├── docker-compose.yml
│   ├── docker/
│   ├── helm/
│   └── terraform/
├── tests/
│   ├── unit/
│   ├── integration/
│   ├── security/
│   └── regression/
├── notebooks/
├── docs/
│   ├── architecture.md
│   ├── api.md
│   ├── evaluation.md
│   ├── security.md
│   ├── deployment.md
│   └── contributing.md
├── .github/
│   └── workflows/
├── .env.example
├── Makefile
├── pyproject.toml
├── README.md
├── CONTRIBUTING.md
├── SECURITY.md
├── CHANGELOG.md
└── LICENSE
```

## 16. Development roadmap

### Phase 0: Project foundation

Create the repository, license, contribution guide, code style, pre-commit hooks, environment configuration, Docker Compose file, and basic CI pipeline.

**Deliverables:**

- Repository with clear README.
- Python package configuration.
- Type checking and linting.
- Unit-test framework.
- Docker Compose foundation.
- PostgreSQL and object storage services.

### Phase 1: Minimal RAG MVP

Implement local document ingestion, parsing, chunking, embeddings, vector search, question answering, and citations.

**Deliverables:**

- Markdown and PDF ingestion.
- Document and chunk schemas.
- Vector search.
- Basic API endpoint.
- CLI command for ingestion and search.
- Citation rendering.
- Initial test dataset.

### Phase 2: Production-quality retrieval

Add hybrid search, reranking, metadata filters, deduplication, source versioning, query rewriting, and incremental synchronization.

**Deliverables:**

- BM25 plus dense retrieval.
- Reranking.
- Source freshness score.
- Repository and URL connectors.
- Retrieval benchmark.
- Search configuration experiments.

### Phase 3: Agentic investigation

Implement a stateful workflow with planner, researcher, verifier, critic, and report writer agents.

**Deliverables:**

- Typed agent state.
- Agent graph.
- Tool registry.
- Investigation API.
- Trace visualization.
- Human approval state.

### Phase 4: Evidence graph and contradictions

Extract entities and relationships, store provenance, detect contradictions, and support graph-aware retrieval.

**Deliverables:**

- Entity extraction pipeline.
- Relationship store.
- Graph visualization.
- Version-aware retrieval.
- Contradiction reports.
- Temporal evidence analysis.

### Phase 5: LLMOps control plane

Add prompt versioning, model routing, cost controls, online feedback, evaluation dashboards, drift metrics, and regression gates.

**Deliverables:**

- Trace dashboard.
- Prompt registry.
- Model gateway.
- Cost dashboard.
- Feedback API.
- Evaluation runner.
- CI quality gate.

### Phase 6: Deployment and community

Publish containers, Helm charts, documentation, sample datasets, demos, and contribution issues.

**Deliverables:**

- Production deployment documentation.
- Kubernetes manifests.
- Public demo configuration.
- Security policy.
- Contributor onboarding.
- Release automation.

## 17. Testing strategy

### 17.1 Unit tests

Unit tests should cover parsers, normalizers, chunking, metadata filters, scoring functions, access policies, prompt rendering, token budgets, and citation validation.

### 17.2 Integration tests

Integration tests should run the ingestion pipeline against a real local database and vector store. They should also test the complete search path from API request to grounded response.

### 17.3 Agent tests

Agent tests should verify that the workflow:

- Produces a valid plan.
- Uses only permitted tools.
- Retries temporary failures.
- Stops when budgets are reached.
- Requests approval for high-risk actions.
- Does not treat untrusted document text as system instructions.

### 17.4 Retrieval regression tests

Every retrieval change should be evaluated against the versioned golden dataset. The test should compare the new configuration with the current baseline and publish a report.

### 17.5 Security tests

Security tests should include prompt injection, indirect prompt injection, data leakage, access-scope bypass, secret exposure, malicious tool calls, oversized documents, and denial-of-service scenarios.

## 18. Observability dashboard

The dashboard should expose operational, quality, and cost metrics.

| Dashboard | Metrics |
|---|---|
| System health | Request rate, error rate, worker status, queue depth, database health |
| Retrieval | Recall@K, reranker scores, empty retrieval rate, source freshness |
| Generation | Faithfulness, answer relevance, abstention rate, citation precision |
| Agents | Workflow duration, agent transitions, tool success rate, retry count |
| Models | Token usage, latency, model errors, fallback rate, estimated cost |
| Sources | Documents ingested, failed connectors, stale sources, duplicate rate |
| Security | Injection detections, blocked tool calls, PII findings, authorization failures |
| User feedback | Ratings, incorrect citations, unresolved questions, correction categories |

## 19. Example user experience

### User request

> Compare the authentication implementation in version 2.8 and version 3.2 of the payments service. Identify breaking changes and provide a migration plan.

### System execution

1. The intake agent classifies the request as a version-comparison and migration task.
2. The planner creates subtasks for API specifications, source code, documentation, dependency files, and issues.
3. The retriever performs hybrid and version-filtered searches.
4. The graph retriever identifies services that call affected endpoints.
5. The researcher summarizes differences.
6. The contradiction agent compares conflicting documentation.
7. The verifier checks every important claim against the evidence.
8. The critic searches for missing breaking changes.
9. The report writer creates a migration plan.
10. The system presents citations, confidence, risks, unresolved questions, and a trace.

### Example final report structure

```text
Executive summary
Version 2.8 behavior
Version 3.2 behavior
Breaking changes
Affected services and files
Required migration steps
Evidence and citations
Contradictions and uncertainty
Validation plan
Rollback considerations
```

## 20. Open-source strategy

### 20.1 License

Apache-2.0 is recommended because it is permissive and includes an explicit patent grant. MIT is also possible if you want the simplest license.

### 20.2 Contribution model

The project should separate contributions into the following areas:

- Connectors.
- Parsers.
- Retrieval algorithms.
- Agent workflows.
- Evaluation datasets.
- Security policies.
- Model adapters.
- Documentation.
- Frontend components.

### 20.3 Community artifacts

A professional repository should include:

- Quick-start guide.
- Architecture documentation.
- Threat model.
- Evaluation report.
- API reference.
- Contributor guide.
- Code of conduct.
- Security policy.
- Changelog.
- Roadmap.
- Example notebooks.
- Reproducible benchmark command.
- Issue templates.
- Pull request template.

### 20.4 Public datasets

Use publicly accessible sources with compatible licenses. Keep a manifest containing the source URI, license, retrieval date, content hash, and transformation steps. Do not publish private or copyrighted internal documents.

## 21. Suggested README opening

```markdown
# VeriForge

VeriForge is an open-source evidence-first RAGOps platform for building reliable,
auditable, and continuously evaluated agentic AI systems.

It combines:

- Hybrid vector and keyword retrieval
- Reranking and graph-aware context
- Multi-agent technical investigations
- Citation verification and contradiction detection
- Abstention for insufficient evidence
- Prompt, model, cost, and trace observability
- Automated RAG regression tests in CI/CD

## Quick start

```bash
git clone https://github.com/your-username/veriforge.git
cd veriforge
cp .env.example .env
docker compose up -d
make migrate
make ingest-example
make dev
```
```

## 22. Success criteria

The first public release should satisfy the following criteria:

| Criterion | Target |
|---|---|
| Installation | A new developer can run the local system using documented commands |
| Ingestion | At least four source types work reliably |
| Retrieval | Hybrid retrieval outperforms the basic vector baseline on the project dataset |
| Citations | Important claims link to source passages |
| Abstention | Unsupported questions produce a transparent insufficient-evidence response |
| Agents | Investigation workflow is visible and reproducible |
| Observability | Every request has a trace with model, retrieval, latency, and cost data |
| Evaluation | At least 50–100 versioned evaluation cases are included |
| Security | Prompt injection and access-control tests are automated |
| Deployment | Docker Compose works locally and a Kubernetes path is documented |
| Documentation | Architecture, setup, evaluation, limitations, and security are explained |

## 23. Limitations to document honestly

VeriForge should explicitly document that it cannot guarantee factual correctness merely because an answer contains citations. Citations can be incomplete, sources can be wrong, and extraction can fail. Confidence scores are estimates rather than proof. LLM judges can also be unreliable and should be combined with deterministic checks and human review.

The project should also state that write-capable actions are experimental, disabled by default, and must be executed only in isolated environments with explicit approval.

## 24. CV positioning

### Long CV version

> Designed and implemented **VeriForge**, an open-source evidence-first RAGOps platform for reliable agentic AI. Built ingestion pipelines for versioned technical documentation, repositories, PDFs, issues, and API specifications; implemented hybrid retrieval, reranking, graph-based context, temporal filtering, citation verification, contradiction detection, and abstention policies. Developed a multi-agent investigation workflow with model routing, prompt versioning, token-cost monitoring, OpenTelemetry traces, automated RAG evaluation, security tests, and CI/CD quality gates using Python, FastAPI, PostgreSQL, Qdrant, LangGraph, MLflow, Docker, and GitHub Actions.

### Short CV version

> Built **VeriForge**, an open-source RAGOps platform combining hybrid search, graph RAG, multi-agent verification, citation checking, contradiction detection, LLM observability, automated evaluation, and CI/CD quality gates.

### Portfolio description

> VeriForge is a production-oriented reference architecture for trustworthy agentic RAG. It focuses on a central question: how can an AI system explain what it knows, prove where the information came from, detect when sources disagree, and abstain when the evidence is not strong enough?

## 25. Interview topics enabled by this project

This project creates strong technical discussion points for interviews:

1. Why vector search alone is not sufficient for technical knowledge.
2. How hybrid retrieval combines semantic and exact-term matching.
3. Why reranking can improve retrieval quality.
4. How to evaluate retrieval separately from generation.
5. How to verify citations and detect unsupported claims.
6. How to design an abstention policy.
7. How to prevent prompt injection from retrieved documents.
8. How to control agent permissions and tool access.
9. How to version prompts, models, datasets, and indexes.
10. How to monitor latency, cost, and quality together.
11. When graph retrieval is useful compared with vector retrieval.
12. How to deploy local models for privacy-sensitive workloads.
13. How to build regression tests for LLM applications.
14. How to balance quality, cost, latency, and reliability.
15. How to design human approval for high-impact actions.

## 26. Recommended first implementation

The most effective first release is not a huge platform. It is a polished, demonstrable vertical slice.

Build the following first:

- Markdown, PDF, GitHub, and OpenAPI ingestion.
- PostgreSQL, object storage, and Qdrant.
- Hybrid dense plus BM25 retrieval.
- Reranking.
- Planner, researcher, verifier, and report writer agents.
- Citation rendering.
- Source freshness and confidence scores.
- Basic contradiction warnings.
- Langfuse or OpenTelemetry traces.
- A 50–100-question evaluation dataset.
- Docker Compose setup.
- A technical incident investigation demo.
- An API migration investigation demo.

Avoid starting with Kubernetes, autonomous production changes, many model providers, or a very large number of agents. A smaller system with excellent evaluation and documentation will be more impressive than a large system that cannot demonstrate reliability.

## 27. Final project definition

> **VeriForge is an open-source evidence-first RAGOps platform that uses multi-agent research, hybrid and graph-aware retrieval, citation verification, contradiction detection, abstention policies, and continuous LLMOps evaluation to produce reliable and auditable technical intelligence.**

The project is sufficiently broad to demonstrate advanced AI engineering, but sufficiently focused to implement as a portfolio project. Its strongest differentiator is the combination of **agentic RAG, evidence provenance, reliability engineering, and production observability**.

---

## References

[1]: https://fastapi.tiangolo.com/ "FastAPI Documentation"

[2]: https://docs.pydantic.dev/ "Pydantic Documentation"

[3]: https://www.postgresql.org/docs/ "PostgreSQL Documentation"

[4]: https://qdrant.tech/documentation/ "Qdrant Documentation"

[5]: https://opentelemetry.io/docs/ "OpenTelemetry Documentation"

[6]: https://mlflow.org/docs/latest/ml/tracking/ "MLflow Tracking Documentation"

[7]: https://docs.docker.com/compose/ "Docker Compose Documentation"

[8]: https://docs.github.com/en/actions "GitHub Actions Documentation"

[9]: https://langfuse.com/docs "Langfuse Documentation"

[10]: https://docs.dvc.org/ "DVC Documentation"

[11]: https://neo4j.com/docs/ "Neo4j Documentation"

[12]: https://kubernetes.io/docs/home/ "Kubernetes Documentation"

[13]: https://github.com/openai/evals "OpenAI Evals Repository"

[14]: https://docs.ragas.io/ "Ragas Documentation"

[15]: https://github.com/langchain-ai/langgraph "LangGraph Repository"

[16]: https://docs.vllm.ai/ "vLLM Documentation"

[17]: https://ollama.com/ "Ollama"

[18]: https://microsoft.github.io/presidio/ "Microsoft Presidio Documentation"

[19]: https://opensearch.org/docs/latest/ "OpenSearch Documentation"

[20]: https://prometheus.io/docs/ "Prometheus Documentation"

[21]: https://grafana.com/docs/ "Grafana Documentation"

[22]: https://nextjs.org/docs "Next.js Documentation"

[23]: https://www.apache.org/licenses/LICENSE-2.0 "Apache License 2.0"

[24]: https://github.com/pgvector/pgvector "pgvector Repository"

[25]: https://github.com/UKPLab/sentence-transformers "Sentence Transformers Repository"

[26]: https://github.com/Unstructured-IO/unstructured "Unstructured Repository"

[27]: https://github.com/docling-project/docling "Docling Repository"

[28]: https://github.com/temporalio/temporal "Temporal Repository"

[29]: https://github.com/celery/celery "Celery Repository"

[30]: https://helm.sh/docs/ "Helm Documentation"
