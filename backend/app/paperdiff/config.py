"""Central, environment-driven configuration for the PaperDiff backend.

All external providers are optional. The default configuration runs fully offline
with deterministic NLP/keyword scoring and a local JSON store.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Iterable


def _env(name: str, default: str = "") -> str:
    return os.getenv(name, default).strip()


def _env_int(name: str, default: int) -> int:
    try:
        return int(_env(name, str(default)))
    except ValueError:
        return default


def _env_float(name: str, default: float) -> float:
    try:
        return float(_env(name, str(default)))
    except ValueError:
        return default


def _env_bool(name: str, default: bool = False) -> bool:
    value = _env(name, "true" if default else "false").lower()
    return value in {"1", "true", "yes", "on"}


def _env_list(name: str, default: Iterable[str]) -> list[str]:
    raw = _env(name)
    if not raw:
        return list(default)
    return [item.strip() for item in raw.split(",") if item.strip()]


DEFAULT_LLM_MODEL = "gpt-4o-mini"
GEMINI_LLM_MODEL = "gemini-3.5-flash-lite"


def _llm_provider() -> str:
    return _env("PAPERDIFF_LLM_PROVIDER", "none").lower()


def _llm_model() -> str:
    configured = _env("PAPERDIFF_LLM_MODEL")
    if configured:
        return configured
    return GEMINI_LLM_MODEL if _llm_provider() == "gemini" else DEFAULT_LLM_MODEL


def _llm_api_key() -> str:
    configured = _env("PAPERDIFF_LLM_API_KEY")
    if configured:
        return configured
    if _llm_provider() == "gemini":
        return _env("GEMINI_API_KEY") or _env("GOOGLE_API_KEY")
    return _env("OPENAI_API_KEY") or _env("ANTHROPIC_API_KEY")


@dataclass(frozen=True)
class Settings:
    environment: str = field(default_factory=lambda: _env("PAPERDIFF_ENV", "development"))
    log_level: str = field(default_factory=lambda: _env("PAPERDIFF_LOG_LEVEL", "INFO").upper())

    data_dir: Path = field(
        default_factory=lambda: Path(
            _env("PAPERDIFF_DATA_DIR", str(Path(__file__).resolve().parent.parent / "data"))
        )
    )
    max_upload_mb: int = field(default_factory=lambda: _env_int("PAPERDIFF_MAX_UPLOAD_MB", 25))
    max_extracted_chars: int = field(default_factory=lambda: _env_int("PAPERDIFF_MAX_EXTRACTED_CHARS", 400_000))

    http_timeout: float = field(default_factory=lambda: _env_float("PAPERDIFF_HTTP_TIMEOUT", 12.0))
    http_retries: int = field(default_factory=lambda: _env_int("PAPERDIFF_HTTP_RETRIES", 2))
    cache_ttl_seconds: int = field(default_factory=lambda: _env_int("PAPERDIFF_CACHE_TTL_SECONDS", 600))
    contact_email: str = field(default_factory=lambda: _env("PAPERDIFF_CONTACT_EMAIL"))

    semantic_scholar_url: str = field(
        default_factory=lambda: _env(
            "PAPERDIFF_SEMANTIC_SCHOLAR_URL",
            "https://api.semanticscholar.org/graph/v1/paper/search",
        )
    )
    semantic_scholar_key: str = field(default_factory=lambda: _env("SEMANTIC_SCHOLAR_API_KEY"))
    openalex_url: str = field(
        default_factory=lambda: _env("PAPERDIFF_OPENALEX_URL", "https://api.openalex.org/works")
    )
    crossref_url: str = field(
        default_factory=lambda: _env("PAPERDIFF_CROSSREF_URL", "https://api.crossref.org/works")
    )
    default_sources: tuple[str, ...] = field(
        default_factory=lambda: tuple(
            _env_list("PAPERDIFF_DEFAULT_SOURCES", ("semantic_scholar", "openalex", "crossref"))
        )
    )
    default_max_results: int = field(default_factory=lambda: _env_int("PAPERDIFF_DEFAULT_MAX_RESULTS", 10))
    queries_per_source: int = field(default_factory=lambda: _env_int("PAPERDIFF_QUERIES_PER_SOURCE", 2))

    embeddings_provider: str = field(
        default_factory=lambda: _env("PAPERDIFF_EMBEDDINGS_PROVIDER", "lexical").lower()
    )
    embeddings_model: str = field(
        default_factory=lambda: _env("PAPERDIFF_EMBEDDINGS_MODEL", "sentence-transformers/all-MiniLM-L6-v2")
    )
    embeddings_base_url: str = field(default_factory=lambda: _env("PAPERDIFF_EMBEDDINGS_BASE_URL"))
    embeddings_api_key: str = field(default_factory=lambda: _env("PAPERDIFF_EMBEDDINGS_API_KEY"))

    llm_provider: str = field(default_factory=_llm_provider)
    llm_model: str = field(default_factory=_llm_model)
    llm_base_url: str = field(
        default_factory=lambda: _env("PAPERDIFF_LLM_BASE_URL", "https://api.openai.com/v1")
    )
    llm_api_key: str = field(default_factory=_llm_api_key)
    llm_timeout: float = field(default_factory=lambda: _env_float("PAPERDIFF_LLM_TIMEOUT", 60.0))
    llm_max_tokens: int = field(default_factory=lambda: _env_int("PAPERDIFF_LLM_MAX_TOKENS", 900))

    supabase_url: str = field(default_factory=lambda: _env("SUPABASE_URL"))
    supabase_key: str = field(
        default_factory=lambda: _env("SUPABASE_KEY") or _env("SUPABASE_SERVICE_ROLE_KEY")
    )
    use_supabase: bool = field(default_factory=lambda: _env_bool("PAPERDIFF_USE_SUPABASE", False))

    max_gaps: int = field(default_factory=lambda: _env_int("PAPERDIFF_MAX_GAPS", 12))
    max_graph_nodes: int = field(default_factory=lambda: _env_int("PAPERDIFF_MAX_GRAPH_NODES", 200))

    @property
    def supabase_enabled(self) -> bool:
        return self.use_supabase and bool(self.supabase_url and self.supabase_key)

    @property
    def upload_limit_bytes(self) -> int:
        return self.max_upload_mb * 1024 * 1024


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    settings = Settings()
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    return settings
