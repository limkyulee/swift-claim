from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    database_url: str
    ollama_base_url: str
    embedding_provider: str
    embedding_model: str
    embedding_dimension: int
    embedding_metric: str
    chunk_method: str
    chunk_size: int
    chunk_overlap: int
    search_top_k: int
    min_similarity: float
    embed_retry_count: int
    embed_retry_backoff_seconds: float


def get_settings() -> Settings:
    return Settings(
        database_url=os.getenv(
            "EMBEDDING_DAEMON_DATABASE_URL",
            "postgresql+psycopg://swift_claim:swift_claim@localhost:5434/core_db",
        ),
        ollama_base_url=os.getenv("OLLAMA_BASE_URL", "http://localhost:11434"),
        embedding_provider="ollama",
        embedding_model=os.getenv("EMBEDDING_MODEL", "bge-m3"),
        embedding_dimension=int(os.getenv("EMBEDDING_DIMENSION", "1024")),
        embedding_metric="cosine",
        chunk_method="recursive",
        chunk_size=int(os.getenv("CHUNK_SIZE", "1000")),
        chunk_overlap=int(os.getenv("CHUNK_OVERLAP", "150")),
        search_top_k=int(os.getenv("SEARCH_TOP_K", "5")),
        min_similarity=float(os.getenv("MIN_SIMILARITY", "0.50")),
        embed_retry_count=int(os.getenv("EMBED_RETRY_COUNT", "3")),
        embed_retry_backoff_seconds=float(os.getenv("EMBED_RETRY_BACKOFF_SECONDS", "1.0")),
    )
