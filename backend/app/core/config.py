from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "WikiLens API"
    app_env: str = "development"
    wikipedia_user_agent: str = "WikiLens/1.0 (contact@example.com)"
    cohere_api_key: str = ""

    # Use "./qdrant_local" for zero-Docker local persistence, or "http://localhost:6333"
    qdrant_url: str = "./qdrant_local"
    qdrant_api_key: str | None = None
    qdrant_collection: str = "wikilens_chunks"
    redis_url: str = "redis://localhost:6379/0"

    # Cohere Models
    cohere_embed_model: str = "embed-v4.0"
    cohere_rerank_model: str = "rerank-v3.5"
    cohere_chat_model: str = "command-a-03-2025"

    # Retrieval & Abstinence Thresholds
    hybrid_prefetch_limit: int = 25
    rerank_top_n: int = 5
    rerank_min_score: float = 0.65

    # Chunking parameters
    parent_chunk_tokens: int = 900
    child_chunk_tokens: int = 240
    child_chunk_overlap: int = 40

    model_config = SettingsConfigDict(
        env_file="../.env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


@lru_cache
def get_settings() -> Settings:
    return Settings()