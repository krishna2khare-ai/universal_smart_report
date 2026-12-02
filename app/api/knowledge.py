from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.services.smart_report.knowledge.embeddings import embed_query
from app.services.smart_report.knowledge.vector_store import get_collection

router = APIRouter(prefix="/api/v1/knowledge", tags=["Knowledge"])


class KnowledgeSearchRequest(BaseModel):
    query: str = Field(..., min_length=2, max_length=1000)
    top_k: int = Field(default=5, ge=1, le=20)
    source: str | None = Field(
        default=None,
        description="Optional exact source metadata filter. Omit for an unfiltered search.",
    )


def clean_metadata(metadata: dict[str, Any] | None) -> dict[str, Any]:
    metadata = metadata or {}
    return {
        "document_id": metadata.get("document_id"),
        "external_id": metadata.get("external_id"),
        "document_title": metadata.get("document_title") or metadata.get("title"),
        "section_title": metadata.get("section_title"),
        "source": metadata.get("source") or metadata.get("source_name"),
        "publisher": metadata.get("publisher"),
        "attribution": metadata.get("attribution"),
        "source_url": metadata.get("canonical_url") or metadata.get("source_url"),
        "source_review_status_at_export": metadata.get("source_review_status_at_export"),
        "chunk_review_status_at_export": metadata.get("chunk_review_status_at_export"),
        "content_use_policy": metadata.get("content_use_policy"),
        "permitted_use": metadata.get("permitted_use"),
    }


@router.post("/search", summary="Search medical knowledge")
def search_medical_knowledge(request: KnowledgeSearchRequest):
    query = request.query.strip()
    if len(query) < 2:
        raise HTTPException(status_code=422, detail="Query must contain at least 2 characters.")

    try:
        collection = get_collection()

        # ChromaDB count() is unfiltered in some installed versions.
        # Apply metadata filters only in query(), which supports `where`.
        total_count = collection.count()
        if total_count == 0:
            return {
                "success": True,
                "query": query,
                "collection": "medical_knowledge",
                "total_records": 0,
                "returned": 0,
                "results": [],
            }

        query_embedding = embed_query(query)
        where = {"source": request.source} if request.source else None

        response = collection.query(
            query_embeddings=[query_embedding],
            n_results=min(request.top_k, total_count),
            where=where,
            include=["documents", "metadatas", "distances"],
        )

        ids = response.get("ids", [[]])[0]
        docs = response.get("documents", [[]])[0]
        metas = response.get("metadatas", [[]])[0]
        distances = response.get("distances", [[]])[0]

        results = []
        for i, chunk_id in enumerate(ids):
            distance = float(distances[i]) if distances and distances[i] is not None else None
            results.append({
                "chunk_id": chunk_id,
                "content": docs[i] if docs else "",
                "metadata": clean_metadata(metas[i] if metas else {}),
                "distance": distance,
                "similarity": round(1.0 - distance, 4) if distance is not None else None,
            })

        return {
            "success": True,
            "query": query,
            "collection": "medical_knowledge",
            "total_records": total_count,
            "returned": len(results),
            "results": results,
            "notice": (
                "Review statuses are export-time metadata. Search results are educational "
                "references, not clinical approval or diagnosis."
            ),
        }

    except HTTPException:
        raise
    except Exception as exc:
        print(f"Knowledge search failed: {type(exc).__name__}: {exc}")
        raise HTTPException(
            status_code=503,
            detail="Knowledge search is temporarily unavailable. Check embedding and ChromaDB configuration.",
        ) from exc
