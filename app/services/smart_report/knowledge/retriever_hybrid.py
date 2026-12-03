"""Hybrid knowledge retrieval used by generate-from-file (FR-RAG-01..04).

Production path: ``rag_report_integration`` -> ``retrieve_for_observation``.
Candidates come from three sources (FR-RAG-03): semantic search over the
existing BGE vectors, BM25 keyword search, and deterministic curated
test-to-document links (OQ-SR-02). Every candidate then passes the relevance
check in ``relevance.py``; similarity only orders admitted chunks.

Review metadata is read from both Chroma schemas (legacy ``review_status`` /
``source_review_status`` and export ``chunk_review_status_at_export`` /
``source_review_status_at_export``). Owner policy of 2026-12-01 (amendment
A.1): every chunk in the store is approved and usable unless it is explicitly
REJECTED or SUPERSEDED.
"""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Any, Callable, Mapping

from app.services.smart_report.knowledge.corpus import (
    CorpusChunk,
    KnowledgeCorpus,
    load_corpus,
    metadata_value,
    tokens,
)
from app.services.smart_report.knowledge.curated_links import (
    CuratedConcept,
    match_concept,
)
from app.services.smart_report.knowledge.relevance import (
    EXCLUDED_STATUSES,
    RelevanceBasis,
    RelevanceTier,
    RelevanceVerdict,
    assess_chunk,
    term_cores,
    title_cores,
)
from app.services.smart_report.knowledge.retrieval_context import (
    RetrievalContext,
    build_query,
    context_from_observation,
)

VECTOR_WEIGHT = 0.65
LEXICAL_WEIGHT = 0.35

# Amendment A.1: owner decision that every chunk in the Chroma store is approved.
KNOWLEDGE_STATUS = "APPROVED"
KNOWLEDGE_STATUS_BASIS = "OWNER_POLICY_2026_12_01_ALL_CHROMA_CHUNKS_APPROVED"

_SECTION_PRIORITY = (
    (re.compile(r"^\s*what (?:is|are) (?:a|an|the)?", re.IGNORECASE), 0),
    (re.compile(r"used for|why (?:is|do|would)|purpose", re.IGNORECASE), 1),
    (re.compile(r"what do the results mean|high (?:or|and) low|results? (?:may )?mean", re.IGNORECASE), 2),
    (re.compile(r"anything else|other (?:information|considerations)|limitations?", re.IGNORECASE), 3),
)

Embedder = Callable[[str], list[float]]


def _default_embedder(query: str) -> list[float]:
    from app.services.smart_report.knowledge.embeddings import embed_query

    return embed_query(query)


def section_priority(section_title: str) -> int:
    for pattern, priority in _SECTION_PRIORITY:
        if pattern.search(section_title or ""):
            return priority
    return 4


def chunk_record(
    chunk: CorpusChunk,
    *,
    vector_similarity: float = 0.0,
    lexical_score: float = 0.0,
    verdict: RelevanceVerdict | None = None,
) -> dict[str, Any]:
    """Explanation-ready view of a chunk (field names kept from the old retriever)."""
    metadata = chunk.metadata
    hybrid = VECTOR_WEIGHT * vector_similarity + LEXICAL_WEIGHT * lexical_score
    return {
        "chunk_id": chunk.chunk_id,
        "content": chunk.content,
        "title": chunk.title or None,
        "section_title": chunk.section_title or None,
        "source_url": metadata_value(metadata, "canonical_url", "source_url"),
        "source_name": metadata_value(metadata, "source_name", "source"),
        "source_key": metadata_value(metadata, "source_key"),
        "publisher": metadata_value(metadata, "publisher"),
        "attribution_text": metadata_value(metadata, "attribution_text", "attribution"),
        "document_id": chunk.document_id,
        "document_type": metadata_value(metadata, "document_type"),
        "language_code": metadata_value(metadata, "language_code"),
        "content_use_policy": metadata_value(metadata, "content_use_policy", "permitted_use"),
        "content_hash": metadata_value(metadata, "content_hash"),
        # Both schemas: the old code read only the legacy keys (known bug).
        "recorded_review_status": metadata_value(
            metadata, "review_status", "chunk_review_status_at_export"),
        "recorded_source_review_status": metadata_value(
            metadata, "source_review_status", "source_review_status_at_export",
            "document_review_status"),
        "review_status": KNOWLEDGE_STATUS,
        "review_status_basis": KNOWLEDGE_STATUS_BASIS,
        "similarity": round(hybrid, 4),
        "vector_similarity": round(vector_similarity, 4),
        "lexical_score": round(lexical_score, 4),
        "relevance_tier": verdict.tier.value if verdict and verdict.tier else None,
        "relevance_basis": verdict.basis.value if verdict and verdict.basis else None,
        "curated_link": bool(verdict and verdict.basis in {
            RelevanceBasis.CURATED_LINK, RelevanceBasis.CURATED_PANEL_LINK}),
    }


@dataclass
class RetrievalOutcome:
    context: RetrievalContext
    query: str
    concept: str | None
    concept_gap_note: str | None
    selected: list[dict[str, Any]]
    rejected: list[dict[str, Any]]
    rejection_counts: dict[str, int]
    top_semantic: list[dict[str, Any]]
    candidates_considered: int
    warnings: list[str] = field(default_factory=list)

    @property
    def has_relevant_knowledge(self) -> bool:
        """BR-SR-07: at least one TEST-tier chunk is required to explain."""
        return any(item["relevance_tier"] == RelevanceTier.TEST.value for item in self.selected)

    @property
    def primary_document(self) -> str | None:
        for item in self.selected:
            if item["relevance_tier"] == RelevanceTier.TEST.value:
                return item["title"]
        return None


def _topic_documents(
    context: RetrievalContext,
    corpus: KnowledgeCorpus,
    concept: CuratedConcept | None,
) -> set[str]:
    """Documents that could be about this test (scanned over every title)."""
    keys: set[str] = set()
    if concept is not None:
        keys.update(concept.documents)
        keys.update(concept.panel_documents)
        keys.update(concept.never_documents)

    names = term_cores(context)
    panels = {frozenset(tokens(name, min_length=1)) for name in (context.panel, *context.section_path) if name}
    for document_key, chunks in corpus.documents().items():
        cores = title_cores(chunks[0].title)
        others = {frozenset(tokens(name, min_length=1)) for name in corpus.other_names.get(document_key, [])}
        if names & cores or names & others or panels & cores:
            keys.add(document_key)
    return keys


def _select(accepted: list[tuple[CorpusChunk, RelevanceVerdict, dict]], max_test_chunks: int,
            max_panel_chunks: int) -> list[dict[str, Any]]:
    """Select complementary test-specific source sections: definition, purpose, result meaning, then limitations/context."""
    def order(item):
        chunk, verdict, record = item
        return (section_priority(chunk.section_title), -record["similarity"])

    test_items = [item for item in accepted if item[1].tier is RelevanceTier.TEST]
    # "Other names" matches are a fallback: a broad page (e.g. "Diabetes Tests") that
    # merely lists this test is not used when a document about the test itself exists.
    if any(item[1].basis is not RelevanceBasis.OTHER_NAMES_MATCH for item in test_items):
        test_items = [item for item in test_items if item[1].basis is not RelevanceBasis.OTHER_NAMES_MATCH]
    panel_items = [item for item in accepted if item[1].tier is RelevanceTier.PANEL]

    # Rank documents by their best hybrid score; curated/title evidence before "other names".
    best_by_document: dict[str, tuple[int, float]] = {}
    for chunk, verdict, record in test_items:
        weak = 1 if verdict.basis is RelevanceBasis.OTHER_NAMES_MATCH else 0
        current = best_by_document.get(chunk.document_key)
        candidate = (weak, -record["similarity"])
        if current is None or candidate < current:
            best_by_document[chunk.document_key] = candidate
    document_order = sorted(best_by_document, key=best_by_document.get)

    selected: list[dict[str, Any]] = []
    seen_text: set[str] = set()
    per_document: Counter = Counter()
    for document_key in document_order:
        for chunk, verdict, record in sorted(
            (item for item in test_items if item[0].document_key == document_key), key=order
        ):
            if len(selected) >= max_test_chunks:
                break
            fingerprint = record["content_hash"] or chunk.content.strip()
            if fingerprint in seen_text or per_document[document_key] >= 4:
                continue
            seen_text.add(fingerprint)
            per_document[document_key] += 1
            selected.append(record)

    if selected:
        for chunk, verdict, record in sorted(panel_items, key=order)[:max_panel_chunks]:
            fingerprint = record["content_hash"] or chunk.content.strip()
            if fingerprint not in seen_text:
                seen_text.add(fingerprint)
                selected.append(record)
    return selected


def retrieve_for_observation(
    observation: Mapping[str, Any] | RetrievalContext,
    *,
    corpus: KnowledgeCorpus | None = None,
    embed: Embedder | None = None,
    use_curated_links: bool = True,
    max_test_chunks: int = 4,
    max_panel_chunks: int = 1,
    candidate_pool: int = 50,
    query: str | None = None,
) -> RetrievalOutcome:
    """Retrieve relevance-checked knowledge for one observation.

    ``query`` overrides the text used for semantic/keyword ranking; by default
    it is ``build_query(context)``. Admission never depends on it.
    """
    context = (
        observation if isinstance(observation, RetrievalContext)
        else context_from_observation(observation)
    )
    corpus = corpus if corpus is not None else load_corpus()
    embed = embed or _default_embedder
    concept = match_concept(context) if use_curated_links else None
    query = query or build_query(context)
    warnings: list[str] = []

    vector_scores: dict[str, float] = {}
    if corpus.vector_search is not None:
        try:
            vector_scores = dict(corpus.vector_search(embed(query), candidate_pool))
        except Exception as exc:  # keyword + curated retrieval still work
            warnings.append(f"semantic search failed: {type(exc).__name__}: {exc}")
    lexical = corpus.bm25_scores(query)

    candidate_indexes: set[int] = {
        corpus.by_id[chunk_id].index for chunk_id in vector_scores if chunk_id in corpus.by_id
    }
    candidate_indexes.update(
        sorted(range(len(lexical)), key=lexical.__getitem__, reverse=True)[:candidate_pool]
    )
    for document_key in _topic_documents(context, corpus, concept):
        candidate_indexes.update(chunk.index for chunk in corpus.by_document.get(document_key, []))

    accepted = []
    rejected = []
    for index in sorted(candidate_indexes):
        chunk = corpus.chunks[index]
        verdict = assess_chunk(context, chunk, corpus, concept)
        record = chunk_record(
            chunk,
            vector_similarity=vector_scores.get(chunk.chunk_id, 0.0),
            lexical_score=lexical[index],
            verdict=verdict,
        )
        if verdict.accepted:
            accepted.append((chunk, verdict, record))
        else:
            rejected.append({
                "chunk_id": chunk.chunk_id,
                "title": chunk.title,
                "section_title": chunk.section_title,
                "reason": verdict.reason.value if verdict.reason else None,
                "detail": verdict.detail,
                "similarity": record["similarity"],
            })

    rejected.sort(key=lambda item: item["similarity"], reverse=True)
    top_semantic = [
        {"title": corpus.by_id[chunk_id].title, "similarity": round(score, 4)}
        for chunk_id, score in sorted(vector_scores.items(), key=lambda kv: kv[1], reverse=True)[:5]
        if chunk_id in corpus.by_id
    ]

    return RetrievalOutcome(
        context=context,
        query=query,
        concept=concept.concept if concept else None,
        concept_gap_note=concept.gap_note if concept else None,
        selected=_select(accepted, max_test_chunks, max_panel_chunks),
        rejected=rejected,
        rejection_counts=dict(Counter(item["reason"] for item in rejected)),
        top_semantic=top_semantic,
        candidates_considered=len(candidate_indexes),
        warnings=warnings,
    )


def search_knowledge(
    query: str,
    top_k: int = 5,
    source_key: str | None = None,
    *,
    corpus: KnowledgeCorpus | None = None,
    embed: Embedder | None = None,
) -> list[dict]:
    """Free-text hybrid search (kept for callers of the old API).

    Returns permitted, non-excluded chunks ranked by hybrid score. It performs
    no topic relevance check: report explanations must use
    ``retrieve_for_observation`` instead.
    """
    if not query or not query.strip():
        raise ValueError("Search query cannot be empty.")
    if top_k < 1 or top_k > 50:
        raise ValueError("top_k must be between 1 and 50.")

    corpus = corpus if corpus is not None else load_corpus()
    if not corpus.chunks:
        return []
    embed = embed or _default_embedder

    vector_scores: dict[str, float] = {}
    if corpus.vector_search is not None:
        vector_scores = dict(corpus.vector_search(embed(query.strip()), max(top_k * 10, 50)))
    lexical = corpus.bm25_scores(query)

    results = []
    for chunk in corpus.chunks:
        if source_key and not _matches_source(chunk, source_key):
            continue
        policy = str(metadata_value(chunk.metadata, "content_use_policy", "permitted_use") or "")
        if policy.strip().upper() != "FULL_TEXT_ALLOWED":
            continue
        record = chunk_record(
            chunk,
            vector_similarity=vector_scores.get(chunk.chunk_id, 0.0),
            lexical_score=lexical[chunk.index],
        )
        statuses = {record["recorded_review_status"], record["recorded_source_review_status"]}
        if {str(status).upper() for status in statuses if status} & EXCLUDED_STATUSES:
            continue
        if chunk.chunk_id not in vector_scores and lexical[chunk.index] == 0:
            continue
        results.append(record)

    results.sort(key=lambda item: (item["similarity"], item["lexical_score"]), reverse=True)
    return results[:top_k]


def _matches_source(chunk: CorpusChunk, source_key: str) -> bool:
    actual = str(chunk.metadata.get("source_key") or "").strip()
    if actual == source_key:
        return True
    if source_key == "medlineplus_medical_tests":
        source_text = " ".join(
            str(metadata_value(chunk.metadata, key) or "") for key in ("source_name", "source", "publisher")
        ).lower()
        return "medlineplus" in source_text or chunk.url.startswith("https://medlineplus.gov")
    return False
