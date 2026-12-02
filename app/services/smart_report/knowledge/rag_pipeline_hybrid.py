from __future__ import annotations

from app.services.smart_report.knowledge.retriever import search_knowledge
from app.services.smart_report.generation.explanation_generator import (
    generate_medical_explanation,
)
# FR-RAG-10: one rule set shared with the report path (generation/safety_rules.py).
from app.services.smart_report.generation.grounding import (
    normalize_citations as _normalize_citations,
    validate_citations as _validate_citations,
)
from app.services.smart_report.generation.safety_rules import (
    QUESTION_RULES as _SAFETY_RULES,
    check_question as _safety_check,
)


# Retain the existing conservative relevance thresholds.
TOP_MATCH_THRESHOLD = 0.70
SAME_DOCUMENT_THRESHOLD = 0.50
CROSS_DOCUMENT_THRESHOLD = 0.75


def _get_document_key(chunk: dict) -> str:
    source_url = chunk.get("source_url")
    if source_url:
        return source_url.strip().rstrip("/").lower()
    return (chunk.get("title") or "").strip().lower()


def _select_relevant_chunks(
    candidates: list[dict],
    top_k: int,
    min_similarity: float,
) -> list[dict]:
    """
    Select at most one highest-ranked chunk per document first.
    This prevents repeated chunks from crowding out other documents.
    """
    if not candidates:
        return []

    if candidates[0].get("similarity", 0) < min_similarity:
        return []

    best_per_document: dict[str, dict] = {}
    for chunk in candidates:
        key = _get_document_key(chunk)
        if not key:
            key = chunk.get("chunk_id", "")
        existing = best_per_document.get(key)
        if existing is None or chunk.get("similarity", 0) > existing.get("similarity", 0):
            best_per_document[key] = chunk

    ranked = sorted(
        best_per_document.values(),
        key=lambda item: item.get("similarity", 0),
        reverse=True,
    )

    selected = []
    for chunk in ranked:
        if chunk.get("similarity", 0) >= min_similarity:
            selected.append(chunk)
        if len(selected) >= top_k:
            break
    return selected


def ask_medical_question(
    question: str,
    top_k: int = 5,
    min_similarity: float = TOP_MATCH_THRESHOLD,
) -> dict:
    if not question or not question.strip():
        raise ValueError("Question cannot be empty.")
    if top_k < 1 or top_k > 20:
        raise ValueError("top_k must be between 1 and 20.")
    if not 0 <= min_similarity <= 1:
        raise ValueError("min_similarity must be between 0 and 1.")

    clean_question = question.strip()

    # Safety routing happens before retrieval and before the LLM call.
    safety_status, safety_message = _safety_check(clean_question)
    if safety_status:
        return {
            "question": question,
            "answer": safety_message,
            "sources": [],
            "retrieved_chunks": 0,
            "candidate_chunks": 0,
            "status": safety_status,
            "citation_validation": None,
        }

    effective_threshold = max(min_similarity, TOP_MATCH_THRESHOLD)
    candidate_count = min(max(top_k * 6, 20), 50)

    candidates = search_knowledge(
        query=clean_question,
        top_k=candidate_count,
    )

    relevant_chunks = _select_relevant_chunks(
        candidates=candidates,
        top_k=top_k,
        min_similarity=effective_threshold,
    )

    if not relevant_chunks:
        return {
            "question": question,
            "answer": (
                "I could not find sufficiently relevant approved medical "
                "knowledge to answer this question. Please consult a qualified "
                "healthcare professional."
            ),
            "sources": [],
            "retrieved_chunks": 0,
            "candidate_chunks": len(candidates),
            "status": "INSUFFICIENT_CONTEXT",
            "citation_validation": None,
        }

    answer = generate_medical_explanation(
        question=clean_question,
        retrieved_chunks=relevant_chunks,
    )
    answer = _normalize_citations(answer)

    sources = []
    for index, chunk in enumerate(relevant_chunks, 1):
        sources.append({
            "reference": f"[{index}]",
            "title": chunk.get("title"),
            "section": chunk.get("section_title"),
            "url": chunk.get("source_url"),
            "similarity": round(chunk.get("similarity", 0), 4),
            "vector_similarity": chunk.get("vector_similarity"),
            "lexical_score": chunk.get("lexical_score"),
        })

    citation_validation = _validate_citations(
        answer=answer,
        source_count=len(sources),
    )

    return {
        "question": question,
        "answer": answer,
        "sources": sources,
        "retrieved_chunks": len(relevant_chunks),
        "candidate_chunks": len(candidates),
        "status": "SUCCESS",
        "citation_validation": citation_validation,
    }
