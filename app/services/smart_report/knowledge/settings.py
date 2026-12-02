"""Configuration for the RAG knowledge foundation."""
from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class KnowledgeSettings:
    database_url: str
    embedding_model: str = "BAAI/bge-small-en-v1.5"
    embedding_dimension: int = 384

    @classmethod
    def from_env(cls) -> "KnowledgeSettings":
        url = os.getenv("KNOWLEDGE_DATABASE_URL", "").strip()
        return cls(
            database_url=url,
            embedding_model=os.getenv(
                "KNOWLEDGE_EMBEDDING_MODEL",
                "BAAI/bge-small-en-v1.5",
            ),
            embedding_dimension=int(
                os.getenv("KNOWLEDGE_EMBEDDING_DIMENSION", "384")
            ),
        )

    def validate(self) -> None:
        if not self.database_url:
            raise ValueError(
                "KNOWLEDGE_DATABASE_URL is not set. Configure a dedicated PostgreSQL "
                "database for reusable medical knowledge."
            )
        if self.embedding_dimension != 384:
            raise ValueError(
                "This initial migration uses vector(384). Keep dimension 384 until "
                "a deliberate embedding-model migration is created."
            )
