from __future__ import annotations

from app.services.smart_report.knowledge.embeddings import embed_query
from app.services.smart_report.knowledge.vector_store import get_collection


def search_knowledge(
    query: str,
    top_k: int = 5,
    source_key: str | None = None,
) -> list[dict]:
    """
    Search ChromaDB for the most relevant approved knowledge chunks.

    top_k controls the number of candidates returned.
    The RAG pipeline performs the relevance and document-selection checks.
    """

    if not query or not query.strip():
        raise ValueError("Search query cannot be empty.")

    if top_k < 1 or top_k > 50:
        raise ValueError("top_k must be between 1 and 50.")

    collection = get_collection()
    total_count = collection.count()

    if total_count == 0:
        return []

    filters = None

    if source_key:
        filters = {"source_key": source_key}

    results = collection.query(
        query_embeddings=[embed_query(query.strip())],
        n_results=min(top_k, total_count),
        where=filters,
        include=[
            "documents",
            "metadatas",
            "distances",
        ],
    )

    retrieved = []

    result_ids = results.get("ids", [[]])[0]
    result_documents = results.get("documents", [[]])[0]
    result_metadatas = results.get("metadatas", [[]])[0]
    result_distances = results.get("distances", [[]])[0]

    for i, chunk_id in enumerate(result_ids):
        metadata = result_metadatas[i] or {}
        distance = result_distances[i]

        retrieved.append({
            "chunk_id": chunk_id,
            "content": result_documents[i],
            "title": metadata.get("title"),
            "source_name": metadata.get("source_name"),
            "source_key": metadata.get("source_key"),
            "source_url": metadata.get("canonical_url"),
            "section_title": metadata.get("section_title"),
            "document_type": metadata.get("document_type"),
            "review_status": metadata.get("review_status"),
            "distance": distance,
            "similarity": round(1.0 - distance, 4),
        })

    return retrieved