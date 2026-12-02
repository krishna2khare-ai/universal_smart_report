"""Read-only in-memory view of the ChromaDB knowledge collection.

Loaded once per process (the store is read-only on every report path) and
shared by keyword scoring, document-topic checks and chunk selection.
Both Chroma metadata schemas in the store are supported:
legacy keys (``title``, ``review_status``, ``source_key`` ...) and export keys
(``document_title``, ``chunk_review_status_at_export`` ...).
"""
from __future__ import annotations

import math
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable

_TOKEN_RE = re.compile(r"[a-z0-9]+")

STOP_WORDS = frozenset({
    "a", "an", "and", "are", "as", "at", "be", "does", "for", "from",
    "how", "i", "in", "is", "it", "me", "my", "of", "on", "or", "the", "to",
    "used", "was", "what", "when", "where", "which", "with", "would", "your",
    "you", "this", "that", "test", "tests",
})

# Words that end in "s" but are not plurals.
_NOT_PLURAL = frozenset({
    "analysis", "bacillus", "virus", "plus", "mucus", "pus", "status", "gas",
    "basis", "diagnosis", "lupus", "rhesus", "hematuria", "electrophoresis",
    "syphilis", "trichomoniasis", "fibrosis", "tuberculosis", "pylori",
    "glucose", "ketosis", "always", "less", "process",
})

_OTHER_NAMES = re.compile(r"Other names[^:\n]{0,80}:\s*([^\n]+)", re.IGNORECASE)

REVIEW_STATUS_KEYS = (
    "review_status",
    "chunk_review_status_at_export",
    "source_review_status",
    "source_review_status_at_export",
    "document_review_status",
)
CONTENT_ALLOWED_KEYS = (
    "content_use_allowed",
    "document_content_use_allowed_at_export",
    "source_content_use_allowed_at_export",
)


def singular(token: str) -> str:
    if len(token) > 3 and token.endswith("s") and not token.endswith("ss") and token not in _NOT_PLURAL:
        return token[:-1]
    return token


def tokens(text: str | None, *, keep_stop_words: bool = False, min_length: int = 2) -> list[str]:
    raw = _TOKEN_RE.findall((text or "").lower().replace("'s ", " ").replace("\u2019s ", " "))
    return [
        singular(token)
        for token in raw
        if (keep_stop_words or token not in STOP_WORDS) and len(token) >= min_length
    ]


def metadata_value(metadata: dict[str, Any], *keys: str) -> Any:
    """First populated value across supported metadata schema versions."""
    for key in keys:
        value = metadata.get(key)
        if value is not None and str(value).strip():
            return value
    return None


def recorded_statuses(metadata: dict[str, Any]) -> dict[str, str]:
    """Every review status recorded on a chunk, by key (both schemas)."""
    return {
        key: str(metadata[key]).strip().upper()
        for key in REVIEW_STATUS_KEYS
        if metadata.get(key) is not None and str(metadata[key]).strip()
    }


def content_permission_flags(metadata: dict[str, Any]) -> dict[str, bool]:
    flags = {}
    for key in CONTENT_ALLOWED_KEYS:
        value = metadata.get(key)
        if value is None or str(value).strip() == "":
            continue
        flags[key] = str(value).strip().lower() in {"true", "1", "yes"}
    return flags


def _normalize_url(url: Any) -> str:
    return str(url or "").strip().lower().rstrip("/")


@dataclass(frozen=True)
class CorpusChunk:
    index: int
    chunk_id: str
    content: str
    metadata: dict[str, Any]
    title: str
    url: str
    section_title: str
    document_id: str | None

    @property
    def document_key(self) -> str:
        return self.url or (self.document_id or "") or self.title.lower()


VectorSearch = Callable[[list[float], int], list[tuple[str, float]]]


@dataclass
class KnowledgeCorpus:
    chunks: list[CorpusChunk]
    vector_search: VectorSearch | None = None
    by_id: dict[str, CorpusChunk] = field(init=False)
    by_document: dict[str, list[CorpusChunk]] = field(init=False)
    other_names: dict[str, list[str]] = field(init=False)
    _bm25_terms: list[Counter] = field(init=False, repr=False)
    _bm25_lengths: list[int] = field(init=False, repr=False)
    _bm25_df: Counter = field(init=False, repr=False)

    def __post_init__(self) -> None:
        self.by_id = {chunk.chunk_id: chunk for chunk in self.chunks}
        self.by_document = defaultdict(list)
        self.other_names = defaultdict(list)
        for chunk in self.chunks:
            self.by_document[chunk.document_key].append(chunk)
            for match in _OTHER_NAMES.finditer(chunk.content):
                for name in match.group(1).split(","):
                    name = name.strip().strip(".")
                    if name and name not in self.other_names[chunk.document_key]:
                        self.other_names[chunk.document_key].append(name)

        self._bm25_terms = []
        self._bm25_lengths = []
        self._bm25_df = Counter()
        for chunk in self.chunks:
            terms = tokens(chunk.title) * 3 + tokens(chunk.content)
            counts = Counter(terms)
            self._bm25_terms.append(counts)
            self._bm25_lengths.append(len(terms))
            self._bm25_df.update(set(counts))

    @classmethod
    def from_records(
        cls,
        ids: Iterable[str],
        documents: Iterable[str | None],
        metadatas: Iterable[dict[str, Any] | None],
        vector_search: VectorSearch | None = None,
    ) -> "KnowledgeCorpus":
        chunks = []
        for index, (chunk_id, document, metadata) in enumerate(zip(ids, documents, metadatas)):
            metadata = dict(metadata or {})
            chunks.append(CorpusChunk(
                index=index,
                chunk_id=str(chunk_id),
                content=document or "",
                metadata=metadata,
                title=str(metadata_value(metadata, "title", "document_title") or ""),
                url=_normalize_url(metadata_value(metadata, "canonical_url", "source_url")),
                section_title=str(metadata_value(metadata, "section_title") or ""),
                document_id=metadata_value(metadata, "document_id"),
            ))
        return cls(chunks=chunks, vector_search=vector_search)

    def documents(self) -> dict[str, list[CorpusChunk]]:
        return self.by_document

    def bm25_scores(self, query: str) -> list[float]:
        """Small-corpus BM25 (title terms weighted x3), normalized to 0..1."""
        query_terms = list(dict.fromkeys(tokens(query)))
        total = len(self.chunks)
        if not total or not query_terms:
            return [0.0] * total

        average_length = sum(self._bm25_lengths) / total
        k1, b = 1.5, 0.75
        scores = []
        for counts, length in zip(self._bm25_terms, self._bm25_lengths):
            score = 0.0
            for term in query_terms:
                frequency = counts.get(term, 0)
                if not frequency:
                    continue
                df = self._bm25_df[term]
                idf = math.log(1 + (total - df + 0.5) / (df + 0.5))
                denominator = frequency + k1 * (1 - b + b * length / max(average_length, 1))
                score += idf * frequency * (k1 + 1) / denominator
            scores.append(score)
        maximum = max(scores, default=0.0)
        return [score / maximum if maximum > 0 else 0.0 for score in scores]


def _chroma_vector_search(collection) -> VectorSearch:
    def search(embedding: list[float], n_results: int) -> list[tuple[str, float]]:
        result = collection.query(
            query_embeddings=[embedding],
            n_results=max(1, min(n_results, collection.count())),
            include=["distances"],
        )
        ids = (result.get("ids") or [[]])[0]
        distances = (result.get("distances") or [[]])[0]
        # Collection space is cosine: similarity = 1 - distance.
        return [
            (str(chunk_id), max(0.0, min(1.0, 1.0 - float(distance))))
            for chunk_id, distance in zip(ids, distances)
        ]

    return search


_CORPUS_CACHE: dict[str, KnowledgeCorpus] = {}


def load_corpus() -> KnowledgeCorpus:
    """Load the collection once per store path (read-only: get + query only)."""
    from app.services.smart_report.knowledge.vector_store import (
        chroma_db_path,
        get_collection,
    )

    key = str(chroma_db_path())
    cached = _CORPUS_CACHE.get(key)
    if cached is not None:
        return cached

    collection = get_collection()
    stored = collection.get(include=["documents", "metadatas"])
    ids = stored.get("ids") or []
    corpus = KnowledgeCorpus.from_records(
        ids,
        stored.get("documents") or [""] * len(ids),
        stored.get("metadatas") or [{} for _ in ids],
        vector_search=_chroma_vector_search(collection),
    )
    _CORPUS_CACHE[key] = corpus
    return corpus


def clear_corpus_cache() -> None:
    _CORPUS_CACHE.clear()
