"""Panel-level knowledge for report panel intros (FR-EXP-02).

A panel intro may only use knowledge ABOUT the panel, found in this order:
1. a curated panel page (``curated_panel_links.json``), e.g. "Complete Blood Count (CBC)";
2. any page whose title or "Other names" is the panel name (works for panels the
   curated map does not know, e.g. "Basic Metabolic Panel");
3. for a curated panel with no page of its own (urinalysis), the sentences that
   name the panel inside curated member-test pages; nothing else from those pages.
A curated panel with neither (``gap_note``) is a known gap: the generic title match
is not tried, because e.g. the creatinine page lists "kidney function test" as an
other name but is about one test, not the panel.
Status, content-use and licensing checks are the same as for test knowledge
(``relevance.status_rejection``) and procedural sections are never used.
No match returns no chunks: the renderer keeps its static intro.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

from app.services.smart_report.knowledge.corpus import (
    CorpusChunk,
    KnowledgeCorpus,
    load_corpus,
    tokens,
)
from app.services.smart_report.knowledge.curated_links import normalize_term, normalize_url
from app.services.smart_report.knowledge.relevance import (
    RelevanceBasis,
    RelevanceTier,
    RelevanceVerdict,
    is_procedural_section,
    status_rejection,
    title_cores,
)
from app.services.smart_report.knowledge.retriever_hybrid import chunk_record

CURATED_PANEL_LINKS_PATH = Path(__file__).with_name("curated_panel_links.json")

# Intro evidence: what the panel is first, then what it is used for. "Used for" is
# tested first: "What is it used for?" also starts with "What is".
_INTRO_SECTIONS = (
    (re.compile(r"used for|why do i need", re.IGNORECASE), 1),
    (re.compile(r"^\s*what (?:is|are)\b", re.IGNORECASE), 0),
)
_SOURCE_SENTENCE_BREAK = re.compile(r"(?<=[.!?])\s+|\n+")
# Chunk header and alias lines are not statements about the panel.
_NOT_PROSE = ("document:", "section:", "other names")


@dataclass(frozen=True)
class PanelContext:
    """Retrieval input for one report panel: only its printed/canonical name."""

    panel: str

    @property
    def query(self) -> str:
        return f"{self.panel} - what this group of tests checks and why it is done"


@dataclass(frozen=True)
class CuratedPanel:
    panel: str
    aliases: tuple[str, ...]
    documents: tuple[str, ...]
    mention: str | None
    mention_documents: tuple[str, ...]
    gap_note: str | None


@lru_cache(maxsize=4)
def load_curated_panels(path: Path = CURATED_PANEL_LINKS_PATH) -> tuple[CuratedPanel, ...]:
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    base_url = raw["base_url"]

    def urls(slugs: list[str]) -> tuple[str, ...]:
        return tuple(normalize_url(base_url + slug) for slug in slugs)

    return tuple(
        CuratedPanel(
            panel=entry["panel"],
            aliases=tuple(dict.fromkeys(
                normalize_term(term) for term in (entry["panel"], *entry.get("aliases", [])) if term
            )),
            documents=urls(entry.get("documents", [])),
            mention=(entry.get("mention") or None),
            mention_documents=urls(entry.get("mention_documents", [])),
            gap_note=entry.get("gap_note"),
        )
        for entry in raw["panels"]
    )


def match_panel(panel: str, panels: tuple[CuratedPanel, ...] | None = None) -> CuratedPanel | None:
    """The curated panel whose longest alias appears as whole words in ``panel``."""
    name = normalize_term(panel)
    if not name:
        return None
    best: tuple[int, CuratedPanel] | None = None
    for candidate in panels if panels is not None else load_curated_panels():
        for alias in candidate.aliases:
            if re.search(rf"(?<![a-z0-9]){re.escape(alias)}(?![a-z0-9])", name):
                if best is None or len(alias) > best[0]:
                    best = (len(alias), candidate)
    return best[1] if best else None


def _intro_rank(chunk: CorpusChunk) -> int | None:
    for pattern, rank in _INTRO_SECTIONS:
        if pattern.search(chunk.section_title or ""):
            return rank
    return None


def _usable(chunk: CorpusChunk) -> bool:
    return (
        bool(chunk.content.strip())
        and status_rejection(chunk) is None
        and not is_procedural_section(chunk.section_title)
    )


def _panel_record(chunk: CorpusChunk, basis: RelevanceBasis, content: str | None = None) -> dict[str, Any]:
    record = chunk_record(chunk, verdict=RelevanceVerdict(True, tier=RelevanceTier.PANEL, basis=basis))
    if content is not None:
        record["content"] = content
    return record


def _document_chunks(corpus: KnowledgeCorpus, documents: list[str], basis: RelevanceBasis,
                     max_chunks: int) -> list[dict[str, Any]]:
    """Intro sections of the panel pages, what-is first."""
    ranked = []
    for order, document in enumerate(documents):
        for chunk in corpus.by_document.get(document, []):
            rank = _intro_rank(chunk)
            if rank is not None and _usable(chunk):
                ranked.append((rank, order, chunk.index, chunk))
    ranked.sort(key=lambda item: item[:3])
    selected, seen = [], set()
    for rank, _order, _index, chunk in ranked:
        # One chunk per section kind: a definition and a "used for", not two definitions.
        if rank in seen:
            continue
        seen.add(rank)
        selected.append(_panel_record(chunk, basis))
        if len(selected) >= max_chunks:
            break
    return selected


def _mention_chunks(corpus: KnowledgeCorpus, curated: CuratedPanel, max_chunks: int) -> list[dict[str, Any]]:
    """Only the sentences that name the panel, from curated member-test pages."""
    term = re.compile(rf"\b{re.escape(curated.mention or '')}\b", re.IGNORECASE)
    ranked = []
    for order, document in enumerate(curated.mention_documents):
        for chunk in corpus.by_document.get(document, []):
            rank = _intro_rank(chunk)
            if rank is None or not _usable(chunk):
                continue
            sentences = [
                sentence.strip(" -*\t")
                for sentence in _SOURCE_SENTENCE_BREAK.split(chunk.content)
                if term.search(sentence) and not sentence.lstrip().lower().startswith(_NOT_PROSE)
            ]
            if sentences:
                ranked.append((rank, order, chunk.index, chunk, " ".join(sentences)))
    ranked.sort(key=lambda item: item[:3])
    selected, seen = [], set()
    for rank, _order, _index, chunk, text in ranked:
        if rank in seen:
            continue
        seen.add(rank)
        selected.append(_panel_record(chunk, RelevanceBasis.PANEL_MENTION, content=text))
        if len(selected) >= max_chunks:
            break
    return selected


def _title_documents(corpus: KnowledgeCorpus, panel: str) -> list[str]:
    """Pages whose title or "Other names" is the panel name (two words or more)."""
    core = frozenset(tokens(panel, min_length=1))
    if len(core) < 2:
        return []
    found = []
    for document, chunks in corpus.documents().items():
        names = {name for name in title_cores(chunks[0].title)}
        names.update(frozenset(tokens(other, min_length=1)) for other in corpus.other_names.get(document, []))
        if core in names:
            found.append(document)
    return found


def retrieve_for_panel(
    panel: str | PanelContext,
    *,
    corpus: KnowledgeCorpus | None = None,
    max_chunks: int = 2,
) -> list[dict[str, Any]]:
    """Relevance-checked chunks about one panel (tier PANEL), best intro evidence first."""
    name = panel.panel if isinstance(panel, PanelContext) else str(panel or "")
    if not name.strip():
        return []
    corpus = corpus if corpus is not None else load_corpus()
    curated = match_panel(name)

    if curated is None:
        return _document_chunks(corpus, _title_documents(corpus, name), RelevanceBasis.PANEL_TITLE_MATCH, max_chunks)
    if curated.documents:
        return _document_chunks(corpus, list(curated.documents), RelevanceBasis.CURATED_PANEL_LINK, max_chunks)
    if curated.mention:
        return _mention_chunks(corpus, curated, max_chunks)
    return []  # known gap (gap_note)
