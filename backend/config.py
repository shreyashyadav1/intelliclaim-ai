"""
IntelliClaim AI - Configuration Module

Settings come from environment variables and, for local development, from
backend/.env. Environment variables win over the file. Every setting is
listed in the repository's .env.example.
"""

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent

# API keys travel in an HTTP header, so they must be printable ASCII without
# spaces, and long enough that guessing one is hopeless.
API_KEY_MIN_LENGTH = 16


@dataclass(frozen=True)
class GenerationParams:
    """Sampling parameters for one kind of LLM call."""

    temperature: float
    max_tokens: int


# Per-task generation parameters, shared by every provider. Token budgets for
# the tasks that run on Groq include the reasoning tokens gpt-oss spends
# before it answers.
EXTRACTION_PARAMS = GenerationParams(temperature=0.0, max_tokens=2048)
VALIDATION_PARAMS = GenerationParams(temperature=0.2, max_tokens=2048)
RAG_ANSWER_PARAMS = GenerationParams(temperature=0.1, max_tokens=1024)
CLASSIFICATION_PARAMS = GenerationParams(temperature=0.0, max_tokens=20)  # OpenAI only
HEALTH_CHECK_PARAMS = GenerationParams(temperature=0.0, max_tokens=512)

# Embedding model (fastembed, local ONNX) for documents and questions, whichever
# chat provider answers. Vectors from different models are not comparable, so
# changing it requires re-indexing (POST /api/rag/index-all).
EMBEDDING_MODEL_NAME = "BAAI/bge-small-en-v1.5"

# Search index chunking (LlamaIndex SentenceSplitter, in tokens; changing it also
# requires re-indexing) and hybrid retrieval fusion, chosen from the retrieval
# evaluation (backend/evals/README.md). 384 tokens stays within the embedding
# model's 512-token input.
RAG_CHUNK_SIZE = 384
RAG_CHUNK_OVERLAP = 48
HYBRID_WEIGHTS = (0.5, 0.5)  # (vector, BM25) weights in reciprocal rank fusion
HYBRID_CANDIDATES = 20  # results each retriever contributes to the fusion
RRF_K = 60  # reciprocal rank fusion constant
# Each retrieved chunk brings this many chunks before and after it from the
# same document (the neighbouring page of a two-page summary, for example), so
# a field on one page is in context when a search hit lands on the other. 0
# turns it off; at 1 the model sees at most 3 x top_k chunks.
RAG_NEIGHBOR_CHUNKS = 1
# In hybrid mode, chunks containing a document identifier named in the
# question (INV-3023, MR-2478, POL-2026-45039) go ahead of the fused ranking,
# as long as at most top_k chunks contain it. Rank fusion alone can drop a
# chunk that BM25 ranks first but the embeddings miss (backend/evals/README.md).
RAG_EXACT_IDENTIFIERS = True

# Risk scores of at least this are rated "high" and validation marks the claim
# as flagged. Medium risk, and the flagged-claims list, start at the
# RISK_FLAG_THRESHOLD setting (services/risk_levels.py).
HIGH_RISK_THRESHOLD = 60.0


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    model_config = SettingsConfigDict(
        env_file=BACKEND_DIR / ".env",
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore",
        # Some settings are secrets (API_KEYS, the provider keys, a MONGODB_URI with a
        # password), so a validation error names the setting but never echoes its value.
        hide_input_in_errors=True,
    )

    # AI providers
    GROQ_API_KEY: str | None = Field(default=None, description="Groq API key")
    GROQ_MODEL: str = Field(
        default="openai/gpt-oss-120b",
        description="Groq chat model; Groq retires models over time (https://console.groq.com/docs/deprecations)",
    )
    GROQ_REASONING_EFFORT: Literal["low", "medium", "high", ""] = Field(
        default="low",
        description="reasoning_effort for Groq reasoning models such as gpt-oss; empty for models without it",
    )
    OPENAI_API_KEY: str | None = Field(
        default=None, description="OpenAI API key; when set, OpenAI is tried before Groq"
    )
    OPENAI_MODEL: str = Field(default="gpt-4o", description="OpenAI chat model")
    LLM_TIMEOUT_SECONDS: float = Field(default=20.0, gt=0, description="Per-request timeout for AI providers")
    LLM_MAX_RETRIES: int = Field(default=1, ge=0, le=5, description="Retries for failed AI provider requests")
    MOCK_LLM: bool = Field(
        default=False,
        description="Return clearly labelled mock AI output instead of calling a provider (demos and tests)",
    )
    EXTRACTION_MAX_INPUT_CHARS: int = Field(
        default=4000, ge=500, description="Characters of document text sent to the model for extraction"
    )

    # MongoDB
    MONGODB_URI: str = Field(default="mongodb://localhost:27017", description="MongoDB connection URI")
    MONGODB_DB_NAME: str = Field(default="intelliclaim", description="MongoDB database name")

    # File storage and uploads
    LOCAL_STORAGE_PATH: str = Field(
        default="./uploads", description="Directory for uploaded files (relative to the working directory, or absolute)"
    )
    MAX_UPLOAD_MB: int = Field(default=50, ge=1, description="Largest accepted upload, in MB")
    MAX_DOCUMENT_PAGES: int = Field(default=50, ge=1, description="Most pages (PDF) or frames (TIFF) per upload")

    # Vector search
    CHROMA_PERSIST_DIR: str = Field(default="./chroma_data", description="ChromaDB persistence directory")
    RAG_RETRIEVAL_MODE: Literal["vector", "hybrid"] = Field(
        default="hybrid",
        description="Search retrieval: vector (embeddings only) or hybrid (embeddings fused with BM25 keyword search)",
    )
    FASTEMBED_CACHE_PATH: str | None = Field(
        default=None, description="Directory holding the fastembed model files (the Docker image pre-downloads them)"
    )

    # Risk scoring
    RISK_FLAG_THRESHOLD: float = Field(
        default=15.0,
        gt=0,
        lt=HIGH_RISK_THRESHOLD,
        description=(
            "Risk score from which a claim is rated medium risk and listed as flagged; the default "
            "maximises F1 on the risk evaluation (backend/evals/README.md)"
        ),
    )

    # API protection
    API_KEYS: Annotated[list[SecretStr], NoDecode] = Field(
        default_factory=list,
        description=(
            "Comma-separated keys (or a JSON array). When set, every endpoint that changes data requires "
            "one in the X-API-Key header or as Authorization: Bearer; empty leaves them open (demo mode)"
        ),
    )
    ADMIN_API_KEY: str | None = Field(
        default=None,
        description="When set, destructive and costly endpoints require this value in the X-Admin-Key header",
    )
    RATE_LIMIT_ENABLED: bool = Field(default=True, description="Per-client rate limits on write and AI endpoints")
    TRUSTED_PROXY_COUNT: int = Field(
        default=1,
        ge=0,
        description="Reverse proxies in front of the API whose X-Forwarded-For entries are trusted (0 = none)",
    )

    # Tracing and AI cost accounting (services/tracing.py)
    TRACING_ENABLED: bool = Field(
        default=False,
        description="Export OpenTelemetry spans over OTLP; spans and trace ids exist either way",
    )
    OTEL_EXPORTER_OTLP_ENDPOINT: str = Field(
        default="http://localhost:4317", description="OTLP gRPC endpoint that receives spans (Jaeger, a collector)"
    )
    OTEL_SERVICE_NAME: str = Field(default="intelliclaim-api", description="service.name on exported spans")
    # Groq on-demand list price for openai/gpt-oss-120b (the default GROQ_MODEL), USD per
    # million tokens, from https://console.groq.com/docs/models (checked 2026-10-05). Update
    # them with GROQ_MODEL. OpenAI has no default price, so its calls are counted as unpriced.
    GROQ_INPUT_USD_PER_MTOK: float | None = Field(default=0.15, ge=0, description="Groq input price, USD/M tokens")
    GROQ_OUTPUT_USD_PER_MTOK: float | None = Field(default=0.60, ge=0, description="Groq output price, USD/M tokens")
    OPENAI_INPUT_USD_PER_MTOK: float | None = Field(default=None, ge=0, description="OpenAI input price, USD/M tokens")
    OPENAI_OUTPUT_USD_PER_MTOK: float | None = Field(
        default=None, ge=0, description="OpenAI output price, USD/M tokens"
    )

    # CORS: accepts a comma-separated string or a JSON array.
    ALLOWED_ORIGINS: Annotated[list[str], NoDecode] = Field(
        default=[
            "http://localhost:5173",
            "http://localhost:5177",
            "http://127.0.0.1:5173",
            "https://intelliclaim-ai.vercel.app",
        ],
        description="Allowed CORS origins",
    )

    @field_validator("GROQ_API_KEY", "OPENAI_API_KEY", "FASTEMBED_CACHE_PATH", "ADMIN_API_KEY", mode="before")
    @classmethod
    def _blank_to_none(cls, value: Any) -> Any:
        """Treat empty or whitespace-only values (e.g. `GROQ_API_KEY=`) as unset."""
        if isinstance(value, str):
            value = value.strip()
            return value or None
        return value

    @field_validator(
        "GROQ_INPUT_USD_PER_MTOK",
        "GROQ_OUTPUT_USD_PER_MTOK",
        "OPENAI_INPUT_USD_PER_MTOK",
        "OPENAI_OUTPUT_USD_PER_MTOK",
        mode="before",
    )
    @classmethod
    def _blank_price_to_none(cls, value: Any) -> Any:
        """An empty price (e.g. `OPENAI_INPUT_USD_PER_MTOK=`) means the price is unknown."""
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("API_KEYS", mode="before")
    @classmethod
    def _parse_api_keys(cls, value: Any) -> Any:
        """A comma-separated string or a JSON array; blank entries (e.g. `API_KEYS=`) are dropped."""
        if isinstance(value, str):
            text = value.strip()
            if text.startswith("["):
                try:
                    value = json.loads(text)
                except json.JSONDecodeError as exc:
                    raise ValueError("API_KEYS is not a valid JSON array") from exc
            else:
                value = text.split(",")
        if isinstance(value, list | tuple):
            stripped = (item.strip() if isinstance(item, str) else item for item in value)
            return [item for item in stripped if item != ""]
        return value

    @field_validator("API_KEYS")
    @classmethod
    def _check_api_keys(cls, keys: list[SecretStr]) -> list[SecretStr]:
        """Reject keys that are easy to guess or cannot be sent in a header; drop duplicates.

        The messages never include a key, and hide_input_in_errors keeps pydantic from
        appending the raw value.
        """
        unique: dict[str, SecretStr] = {}
        for key in keys:
            text = key.get_secret_value()
            if len(text) < API_KEY_MIN_LENGTH:
                raise ValueError(f"every API key needs at least {API_KEY_MIN_LENGTH} characters")
            if not (text.isascii() and text.isprintable()) or any(char.isspace() for char in text):
                raise ValueError("API keys may only contain printable ASCII characters, without spaces")
            unique.setdefault(text, key)
        return list(unique.values())

    @field_validator("RAG_RETRIEVAL_MODE", mode="before")
    @classmethod
    def _normalise_mode(cls, value: Any) -> Any:
        return value.strip().lower() if isinstance(value, str) else value

    @field_validator("ALLOWED_ORIGINS", mode="before")
    @classmethod
    def _parse_origins(cls, value: Any) -> Any:
        if isinstance(value, str):
            text = value.strip()
            if text.startswith("["):
                try:
                    value = json.loads(text)
                except json.JSONDecodeError as exc:
                    raise ValueError("ALLOWED_ORIGINS is not a valid JSON array") from exc
            else:
                value = text.split(",")
        if isinstance(value, list | tuple):
            # Browsers send origins without a trailing slash, so normalise it away.
            return [str(origin).strip().rstrip("/") for origin in value if str(origin).strip()]
        return value

    @property
    def has_openai_key(self) -> bool:
        """Check if OpenAI API key is configured."""
        return bool(self.OPENAI_API_KEY and self.OPENAI_API_KEY.strip())

    @property
    def has_groq_key(self) -> bool:
        """Check if Groq API key is configured."""
        return bool(self.GROQ_API_KEY and self.GROQ_API_KEY.strip())

    @property
    def api_keys_enabled(self) -> bool:
        """True when endpoints that change data require one of API_KEYS."""
        return bool(self.API_KEYS)

    @property
    def max_upload_bytes(self) -> int:
        return self.MAX_UPLOAD_MB * 1024 * 1024

    @property
    def llm_configured(self) -> bool:
        """True when at least one real AI provider has an API key."""
        return self.has_openai_key or self.has_groq_key

    @property
    def ai_provider(self) -> str:
        """The provider that AI features use first: mock, openai, groq or none."""
        if self.MOCK_LLM:
            return "mock"
        if self.has_openai_key:
            return "openai"
        if self.has_groq_key:
            return "groq"
        return "none"


settings = Settings()
