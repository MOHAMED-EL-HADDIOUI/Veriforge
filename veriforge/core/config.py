"""Runtime configuration loaded from environment variables (.env supported)."""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

from pydantic import BaseModel, Field


def _load_dotenv(path: Path) -> None:
    """Minimal .env loader (no external dependency)."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key, value = key.strip(), value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


def _env(key: str, default: str) -> str:
    return os.environ.get(key, os.environ.get(key.lower(), default))


class ModelGatewayConfig(BaseModel):
    provider: str = Field(default="mock")  # mock | openai | ollama
    fast_model: str = "mock-fast"
    strong_model: str = "mock-strong"
    embedding_model: str = "bge-m3"
    base_url: str | None = None
    api_key: str | None = None


class RetrievalConfig(BaseModel):
    mode: str = "hybrid"  # dense | keyword | hybrid
    top_k: int = 8
    rerank: bool = True
    graph_expansion: bool = True
    freshness_halflife_days: float = 180.0


class BudgetConfig(BaseModel):
    """Per-request budget (spec §12.2)."""

    max_total_tokens: int = 12000
    max_model_calls: int = 12
    max_latency_seconds: float = 60.0
    max_estimated_cost_usd: float = 0.25
    max_retrieved_chunks: int = 30


class QualityConfig(BaseModel):
    """Verification / abstention thresholds (spec §7.9)."""

    confidence_threshold: float = 0.55
    support_threshold: float = 0.5
    min_evidence_items: int = 1
    freshness_warning_days: float = 365.0


class IngestionConfig(BaseModel):
    """Ingestion guards (spec §17.5)."""

    max_document_bytes: int = 5_000_000


class SecurityConfig(BaseModel):
    pii_redaction: bool = True
    injection_scan: bool = True
    api_key: str | None = None  # when set, /api/* requires X-API-Key
    cors_origins: list[str] = Field(default_factory=list)  # opt-in CORS allowlist
    rate_limit_per_minute: int = 120  # per-client-IP, 0 disables
    allowed_roots: list[str] = Field(default_factory=list)  # extra filesystem roots connectors may read
    secret_key: str | None = None  # HMAC key for approval tokens


class CacheConfig(BaseModel):
    """Investigation result cache (AI-9 part 2).

    Defaults to *off*: mock runs are deterministic and cheap, and disabling
    keeps every re-run fresh. Enable with ``VF_INVESTIGATION_CACHE=true``.
    """

    enabled: bool = False


class Settings(BaseModel):
    home: Path = Field(default=Path(".vf_data"))
    host: str = "127.0.0.1"
    port: int = 8000
    log_level: str = "INFO"

    gateway: ModelGatewayConfig = ModelGatewayConfig()
    retrieval: RetrievalConfig = RetrievalConfig()
    ingestion: IngestionConfig = IngestionConfig()
    budget: BudgetConfig = BudgetConfig()
    quality: QualityConfig = QualityConfig()
    security: SecurityConfig = SecurityConfig()
    cache: CacheConfig = CacheConfig()

    model_config = {"arbitrary_types_allowed": True}

    # -- derived paths -------------------------------------------------------
    @property
    def documents_path(self) -> Path:
        return self.home / "documents.jsonl"

    @property
    def index_path(self) -> Path:
        return self.home / "index.jsonl"

    @property
    def graph_path(self) -> Path:
        return self.home / "graph.jsonl"

    @property
    def traces_path(self) -> Path:
        return self.home / "traces.jsonl"

    @property
    def feedback_path(self) -> Path:
        return self.home / "feedback.jsonl"

    @property
    def jobs_path(self) -> Path:
        return self.home / "jobs.jsonl"

    @property
    def projects_path(self) -> Path:
        return self.home / "projects.jsonl"

    @property
    def sources_path(self) -> Path:
        return self.home / "sources.jsonl"

    @property
    def evaluations_path(self) -> Path:
        return self.home / "evaluations.jsonl"

    @property
    def raw_path(self) -> Path:
        return self.home / "raw"

    @property
    def cache_path(self) -> Path:
        return self.home / "investigation_cache.jsonl"

    def ensure_home(self) -> Settings:
        self.home.mkdir(parents=True, exist_ok=True)
        self.raw_path.mkdir(parents=True, exist_ok=True)
        return self


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    _load_dotenv(Path(".env"))
    return Settings(
        home=Path(_env("VF_HOME", ".vf_data")),
        host=_env("VF_HOST", "127.0.0.1"),
        port=int(_env("VF_PORT", "8000")),
        log_level=_env("VF_LOG_LEVEL", "INFO"),
        gateway=ModelGatewayConfig(
            provider=_env("VF_MODEL_PROVIDER", "mock"),
            fast_model=_env("VF_MODEL_FAST", "mock-fast"),
            strong_model=_env("VF_MODEL_STRONG", "mock-strong"),
            embedding_model=_env("VF_MODEL_EMBEDDING", "bge-m3"),
            base_url=_env("OPENAI_BASE_URL", "") or _env("OLLAMA_BASE_URL", "") or None,
            api_key=_env("OPENAI_API_KEY", "") or None,
        ),
        retrieval=RetrievalConfig(
            mode=_env("VF_RETRIEVAL_MODE", "hybrid"),
            top_k=int(_env("VF_RETRIEVAL_TOP_K", "8")),
        ),
        ingestion=IngestionConfig(
            max_document_bytes=int(_env("VF_MAX_DOCUMENT_BYTES", "5000000")),
        ),
        budget=BudgetConfig(
            max_model_calls=int(_env("VF_MAX_MODEL_CALLS", "12")),
            max_total_tokens=int(_env("VF_MAX_TOTAL_TOKENS", "12000")),
            max_latency_seconds=float(_env("VF_MAX_LATENCY_SECONDS", "60")),
        ),
        quality=QualityConfig(
            confidence_threshold=float(_env("VF_CONFIDENCE_THRESHOLD", "0.55")),
            support_threshold=float(_env("VF_SUPPORT_THRESHOLD", "0.5")),
        ),
        security=SecurityConfig(
            pii_redaction=_env("VF_PII_REDACTION", "true").lower() == "true",
            injection_scan=_env("VF_INJECTION_SCAN", "true").lower() == "true",
            api_key=_env("VF_API_KEY", "") or None,
            cors_origins=[o.strip() for o in _env("VF_CORS_ORIGINS", "").split(",") if o.strip()],
            rate_limit_per_minute=int(_env("VF_RATE_LIMIT_PER_MINUTE", "120")),
            allowed_roots=[r.strip() for r in _env("VF_ALLOWED_ROOTS", "").split(",") if r.strip()],
            secret_key=_env("VF_SECRET_KEY", "") or None,
        ),
        cache=CacheConfig(
            enabled=_env("VF_INVESTIGATION_CACHE", "false").lower() == "true",
        ),
    ).ensure_home()


def reset_settings() -> None:
    """Clear the cached settings (used by tests)."""
    get_settings.cache_clear()


_LOG_CONFIGURED = False


def configure_logging() -> None:
    """Apply ``VF_LOG_LEVEL`` exactly once per process (idempotent)."""
    global _LOG_CONFIGURED
    if _LOG_CONFIGURED:
        return
    import logging

    level = getattr(logging, get_settings().log_level.upper(), logging.INFO)
    logging.basicConfig(
        level=level,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    logging.getLogger("veriforge").setLevel(level)
    _LOG_CONFIGURED = True
