"""Curated test-concept -> knowledge-document links (OQ-SR-02 fallback).

The PostgreSQL link tables are empty, so ``curated_test_links.json`` maps a
laboratory test concept to MedlinePlus documents by canonical URL. A match is
a relevance signal labelled CURATED; it never bypasses specimen, status or
content-use checks (see ``relevance.py``).
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from app.services.smart_report.knowledge.retrieval_context import (
    RetrievalContext,
    parse_specimen,
    specimen_family,
)

CURATED_LINKS_PATH = Path(__file__).with_name("curated_test_links.json")

_NON_WORD = re.compile(r"[^a-z0-9%]+")


def normalize_term(text: str | None) -> str:
    """Case/punctuation-insensitive key: 'RDW -SD' == 'rdw-sd' == 'RDW SD'."""
    return _NON_WORD.sub(" ", (text or "").lower()).strip()


def normalize_url(url: str | None) -> str:
    return (url or "").strip().lower().rstrip("/")


@dataclass(frozen=True)
class CuratedConcept:
    concept: str
    specimen_family: str | None
    terms: frozenset[str]
    loinc_codes: frozenset[str]
    documents: tuple[str, ...]
    panel_documents: tuple[str, ...]
    never_documents: tuple[str, ...]
    gap_note: str | None = None

    @property
    def is_known_gap(self) -> bool:
        return not self.documents


def _urls(base_url: str, slugs: list[str]) -> tuple[str, ...]:
    return tuple(normalize_url(base_url + slug) for slug in slugs)


@lru_cache(maxsize=4)
def load_curated_concepts(path: Path = CURATED_LINKS_PATH) -> tuple[CuratedConcept, ...]:
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    base_url = raw["base_url"]
    concepts = []
    for entry in raw["concepts"]:
        terms = {normalize_term(entry["concept"])}
        terms.update(normalize_term(alias) for alias in entry.get("aliases", []))
        concepts.append(CuratedConcept(
            concept=entry["concept"],
            specimen_family=specimen_family(parse_specimen(entry.get("specimen"))),
            terms=frozenset(term for term in terms if term),
            loinc_codes=frozenset(entry.get("loinc", [])),
            documents=_urls(base_url, entry.get("documents", [])),
            panel_documents=_urls(base_url, entry.get("panel_documents", [])),
            never_documents=_urls(base_url, entry.get("never_documents", [])),
            gap_note=entry.get("gap_note"),
        ))
    return tuple(concepts)


def _specimen_compatible(concept: CuratedConcept, family: str | None) -> bool:
    return family is None or concept.specimen_family in (None, family)


def _lookup_terms(context: RetrievalContext) -> list[str]:
    """Observation names to try, with specimen-qualified variants."""
    keys = []
    for name in context.test_terms():
        key = normalize_term(name)
        if key and key not in keys:
            keys.append(key)
    return keys


def match_concept(
    context: RetrievalContext,
    concepts: tuple[CuratedConcept, ...] | None = None,
) -> CuratedConcept | None:
    """Return the single curated concept for this observation, or None.

    Order: validated LOINC, then exact name/alias terms. Specimen must agree
    when the observation states one. An ambiguous name (several concepts and
    no specimen to separate them) returns None rather than guessing.
    """
    concepts = concepts if concepts is not None else load_curated_concepts()
    family = specimen_family(context.specimen)
    eligible = [c for c in concepts if _specimen_compatible(c, family)]

    if context.loinc_code:
        by_loinc = [c for c in eligible if context.loinc_code in c.loinc_codes]
        if len(by_loinc) == 1:
            return by_loinc[0]

    for key in _lookup_terms(context):
        hits = [c for c in eligible if key in c.terms]
        if len(hits) == 1:
            return hits[0]
        if len(hits) > 1:
            return None
    return None
