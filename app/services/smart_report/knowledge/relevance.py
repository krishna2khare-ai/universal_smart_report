"""Relevance check run on every candidate chunk before it can reach the LLM.

FR-RAG-04: a chunk is admitted only when its document is ABOUT this test
(curated link, title or "Other names" match) and is specimen-consistent.
A similarity score never admits a chunk; it only orders admitted ones.
FR-RAG-06 / amendment A.1: every chunk in the store is approved by owner
policy, but an explicit REJECTED / SUPERSEDED / NEEDS_CHANGES status and
non-permitted or excluded-licence content are still refused.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum

from app.services.smart_report.knowledge.corpus import (
    CorpusChunk,
    KnowledgeCorpus,
    content_permission_flags,
    metadata_value,
    recorded_statuses,
    tokens,
)
from app.services.smart_report.knowledge.curated_links import CuratedConcept
from app.services.smart_report.knowledge.retrieval_context import (
    RetrievalContext,
    Specimen,
    specimen_family,
)


class RelevanceTier(str, Enum):
    TEST = "TEST"      # knowledge about this test: may justify an explanation
    PANEL = "PANEL"    # knowledge about the panel: supporting context only


class RelevanceBasis(str, Enum):
    CURATED_LINK = "CURATED_LINK"
    CURATED_PANEL_LINK = "CURATED_PANEL_LINK"
    TITLE_MATCH = "TITLE_MATCH"
    OTHER_NAMES_MATCH = "OTHER_NAMES_MATCH"
    PANEL_TITLE_MATCH = "PANEL_TITLE_MATCH"
    PANEL_MENTION = "PANEL_MENTION"  # sentences naming the panel inside a member-test page


class RejectionReason(str, Enum):
    STATUS_EXCLUDED = "STATUS_EXCLUDED"
    CONTENT_NOT_PERMITTED = "CONTENT_NOT_PERMITTED"
    LICENSING_EXCLUDED = "LICENSING_EXCLUDED"
    CONFLATION_GUARD = "CONFLATION_GUARD"
    SPECIMEN_MISMATCH = "SPECIMEN_MISMATCH"
    NOT_ABOUT_TEST = "NOT_ABOUT_TEST"
    PROCEDURAL_SECTION = "PROCEDURAL_SECTION"
    EMPTY_CONTENT = "EMPTY_CONTENT"


EXCLUDED_STATUSES = frozenset({"REJECTED", "SUPERSEDED", "NEEDS_CHANGES"})

# CLAUDE.md licensing: Labcorp and Mayo content is excluded.
_EXCLUDED_PUBLISHERS = ("labcorp", "mayo clinic", "mayoclinic", "mayo foundation")

# Sections about the blood draw / preparation say nothing about what a result
# means; they are never sent as explanation evidence.
_PROCEDURAL_SECTION = re.compile(
    r"^\s*(?:are there any risks|will i need to do anything to prepare|"
    r"what happens during|how is (?:the|a|an|this) .{0,60}(?:done|performed|collected))",
    re.IGNORECASE,
)

_TITLE_SUFFIX = re.compile(r"\s+(?:blood test|test|tests|testing|level|levels)\s*$", re.IGNORECASE)
_PARENTHETICAL = re.compile(r"\(([^)]*)\)")

# Specimen evidence in a document title or URL. Order matters: "Blood in Urine"
# is a urine document, "White Blood Cell (WBC) in Stool" a stool document.
_DOCUMENT_SPECIMEN_WORDS: tuple[tuple[str, Specimen], ...] = (
    ("urine", Specimen.URINE),
    ("urinalysis", Specimen.URINE),
    ("stool", Specimen.STOOL),
    ("fecal", Specimen.STOOL),
    ("cerebrospinal", Specimen.OTHER),
    ("csf", Specimen.OTHER),
    ("semen", Specimen.OTHER),
    ("sputum", Specimen.OTHER),
    ("pleural", Specimen.OTHER),
    ("synovial", Specimen.OTHER),
    ("amniotic", Specimen.OTHER),
    ("sweat", Specimen.OTHER),
    ("blood", Specimen.BLOOD),
)

_SPECIMEN_TERM = {"URINE": "urine", "BLOOD": "blood", "STOOL": "stool"}


@dataclass(frozen=True)
class RelevanceVerdict:
    accepted: bool
    tier: RelevanceTier | None = None
    basis: RelevanceBasis | None = None
    reason: RejectionReason | None = None
    detail: str = ""
    document_specimen: str | None = None


def document_specimen(chunk: CorpusChunk) -> Specimen | None:
    """Specimen a document is about, from its title (URL as tiebreak)."""
    words = set(tokens(chunk.title, keep_stop_words=True))
    words |= set(tokens(chunk.url.rsplit("/", 1)[-1].replace("-", " "), keep_stop_words=True))
    for word, specimen in _DOCUMENT_SPECIMEN_WORDS:
        if word in words:
            return specimen
    return None


def is_procedural_section(section_title: str | None) -> bool:
    return bool(_PROCEDURAL_SECTION.search(section_title or ""))


def _core(text: str) -> frozenset[str]:
    # Single letters are kept: "Protein C and Protein S" must not reduce to "protein".
    return frozenset(tokens(text, min_length=1))


def title_cores(title: str) -> set[frozenset[str]]:
    """Token sets a document title can be known by.

    'Red Blood Cell (RBC) Count' -> {red, blood, cell, count} and {rbc};
    'MPV Blood Test' -> {mpv}; 'Glucose in Urine Test' -> {glucose, urine}.
    """
    variants = {title, _PARENTHETICAL.sub(" ", title)}
    variants.update(match.group(1) for match in _PARENTHETICAL.finditer(title))
    cores = set()
    for variant in variants:
        stripped = _TITLE_SUFFIX.sub("", variant.strip())
        for text in (variant, stripped):
            core = _core(text)
            if core:
                cores.add(core)
    return cores


def _admissible_single(core: frozenset[str]) -> bool:
    """One-word names must be real words, not acronyms (PCT, PCR, MPV...)."""
    if len(core) != 1:
        return True
    (word,) = core
    return len(word) >= 5 and word.isalpha()


def term_cores(context: RetrievalContext) -> set[frozenset[str]]:
    """Token sets for the observation's names, plus specimen-qualified forms."""
    family = specimen_family(context.specimen)
    specimen_word = _SPECIMEN_TERM.get(family or "")
    cores = set()
    for term in context.test_terms():
        core = _core(term)
        if not core:
            continue
        cores.add(core)
        if specimen_word:
            cores.add(core | {specimen_word})
    return cores


def status_rejection(chunk: CorpusChunk) -> RelevanceVerdict | None:
    statuses = recorded_statuses(chunk.metadata)
    excluded = {key: value for key, value in statuses.items() if value in EXCLUDED_STATUSES}
    if excluded:
        return RelevanceVerdict(False, reason=RejectionReason.STATUS_EXCLUDED, detail=str(excluded))

    policy = str(metadata_value(chunk.metadata, "content_use_policy", "permitted_use") or "").upper()
    if policy != "FULL_TEXT_ALLOWED":
        return RelevanceVerdict(
            False, reason=RejectionReason.CONTENT_NOT_PERMITTED,
            detail=f"content_use_policy={policy or 'NOT_RECORDED'}",
        )
    denied = [key for key, allowed in content_permission_flags(chunk.metadata).items() if not allowed]
    if denied:
        return RelevanceVerdict(False, reason=RejectionReason.CONTENT_NOT_PERMITTED, detail=",".join(denied))

    source_text = " ".join(
        str(metadata_value(chunk.metadata, key) or "")
        for key in ("publisher", "source", "source_name", "source_key")
    ).lower() + " " + chunk.url
    if any(name in source_text for name in _EXCLUDED_PUBLISHERS):
        return RelevanceVerdict(False, reason=RejectionReason.LICENSING_EXCLUDED, detail=source_text.strip())
    return None


def _topic(
    context: RetrievalContext,
    chunk: CorpusChunk,
    corpus: KnowledgeCorpus,
    concept: CuratedConcept | None,
) -> tuple[RelevanceTier, RelevanceBasis] | None:
    if concept is not None and chunk.url in concept.documents:
        return RelevanceTier.TEST, RelevanceBasis.CURATED_LINK

    names = term_cores(context)
    if names & {core for core in title_cores(chunk.title) if _admissible_single(core)}:
        return RelevanceTier.TEST, RelevanceBasis.TITLE_MATCH

    other_names = {_core(name) for name in corpus.other_names.get(chunk.document_key, [])}
    if names & {core for core in other_names if len(core) >= 2}:
        return RelevanceTier.TEST, RelevanceBasis.OTHER_NAMES_MATCH

    if concept is not None and chunk.url in concept.panel_documents:
        return RelevanceTier.PANEL, RelevanceBasis.CURATED_PANEL_LINK

    panel_names = {_core(name) for name in (context.panel, *context.section_path) if name}
    if panel_names & {core for core in title_cores(chunk.title) if len(core) >= 2}:
        return RelevanceTier.PANEL, RelevanceBasis.PANEL_TITLE_MATCH
    return None


def assess_chunk(
    context: RetrievalContext,
    chunk: CorpusChunk,
    corpus: KnowledgeCorpus,
    concept: CuratedConcept | None = None,
) -> RelevanceVerdict:
    """Decide whether one chunk may be used to explain this observation."""
    if not chunk.content.strip():
        return RelevanceVerdict(False, reason=RejectionReason.EMPTY_CONTENT)

    rejection = status_rejection(chunk)
    if rejection is not None:
        return rejection

    doc_specimen = document_specimen(chunk)
    doc_family = specimen_family(doc_specimen)

    if concept is not None and chunk.url in concept.never_documents:
        return RelevanceVerdict(
            False, reason=RejectionReason.CONFLATION_GUARD,
            detail=f"'{chunk.title}' is a known conflation for {concept.concept}",
            document_specimen=doc_family,
        )

    obs_family = specimen_family(context.specimen)
    if obs_family and doc_family and obs_family != doc_family:
        return RelevanceVerdict(
            False, reason=RejectionReason.SPECIMEN_MISMATCH,
            detail=f"observation {obs_family}, document {doc_family}",
            document_specimen=doc_family,
        )

    topic = _topic(context, chunk, corpus, concept)
    if topic is None:
        return RelevanceVerdict(
            False, reason=RejectionReason.NOT_ABOUT_TEST,
            detail=f"'{chunk.title}' is not about this test",
            document_specimen=doc_family,
        )

    if is_procedural_section(chunk.section_title):
        return RelevanceVerdict(
            False, reason=RejectionReason.PROCEDURAL_SECTION,
            detail=chunk.section_title, document_specimen=doc_family,
        )

    tier, basis = topic
    return RelevanceVerdict(True, tier=tier, basis=basis, document_specimen=doc_family)
