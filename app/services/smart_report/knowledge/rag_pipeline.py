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


# Keep the active pipeline's existing relevance thresholds.
TOP_MATCH_THRESHOLD = 0.70
SAME_DOCUMENT_THRESHOLD = 0.50
CROSS_DOCUMENT_THRESHOLD = 0.75


def _get_document_key(chunk: dict) -> str:
    """Identify chunks belonging to the same source document."""
    source_url = chunk.get("source_url")
    if source_url:
        return source_url.strip().rstrip("/").lower()
    return (chunk.get("title") or "").strip().lower()


def _select_relevant_chunks(
    candidates: list[dict],
    top_k: int,
    min_similarity: float,
) -> list[dict]:
    """Apply the existing relevance gates to retrieved candidates."""
    if not candidates:
        return []

    best_match = candidates[0]
    if best_match.get("similarity", 0) < min_similarity:
        return []

    primary_document_key = _get_document_key(best_match)
    selected = []

    for chunk in candidates:
        similarity = chunk.get("similarity", 0)
        document_key = _get_document_key(chunk)
        same_document = document_key == primary_document_key

        if same_document:
            if similarity >= SAME_DOCUMENT_THRESHOLD:
                selected.append(chunk)
        elif similarity >= CROSS_DOCUMENT_THRESHOLD:
            selected.append(chunk)

        if len(selected) >= top_k:
            break

    return selected


def _empty_response(
    question: str,
    answer: str,
    status: str,
) -> dict:
    """Return the established response shape without retrieval or generation."""
    return {
        "question": question,
        "answer": answer,
        "sources": [],
        "retrieved_chunks": 0,
        "candidate_chunks": 0,
        "status": status,
        "citation_validation": None,
    }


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

    cleaned_question = question.strip()

    # SAFETY GATE: this must run before search_knowledge and before any LLM call.
    safety_status, safety_message = _safety_check(cleaned_question)
    if safety_status:
        return _empty_response(
            question=question,
            answer=safety_message or (
                "I cannot safely answer this request. "
                "Please consult a qualified healthcare professional."
            ),
            status="SAFETY_BLOCKED",
        )

    # Do not allow a caller to lower the relevance gate.
    effective_threshold = max(min_similarity, TOP_MATCH_THRESHOLD)

    # Retrieve additional candidates only after the safety gate passes.
    candidate_count = min(max(top_k * 3, 10), 50)
    candidates = search_knowledge(
        query=cleaned_question,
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
                "I could not find sufficiently relevant "
                "approved medical knowledge to answer this "
                "question. Please consult a qualified "
                "healthcare professional."
            ),
            "sources": [],
            "retrieved_chunks": 0,
            "candidate_chunks": len(candidates),
            "status": "INSUFFICIENT_CONTEXT",
            "citation_validation": None,
        }

    answer = generate_medical_explanation(
        question=cleaned_question,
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
