"""Grounded, cited, plain-language explanations for every observation of a draft report.

Production path of generate-from-file (FR-RAG-01, FR-EXP-01, FR-EXP-02):
observation -> ``retrieve_for_observation`` (hybrid + relevance check)
-> no relevant knowledge: EXPLANATION_UNAVAILABLE, no LLM call (FR-RAG-08)
-> one LLM call with test facts and up to four complementary, trimmed
   test-specific source sections (definition, purpose, result meaning, context),
   never patient identifiers (BR-SR-08); malformed JSON gets one retry
-> citations must map to supplied chunks or the output is discarded (FR-RAG-09);
   uncited statements are dropped section by section
-> safety rules over every section; a violation withholds the record (FR-RAG-10).
Then one intro per report panel from panel-level knowledge (``panel_intros``),
under the same rules; no panel knowledge means no intro.

Explanation record keys follow amendment C (``explanation_status`` and per
source ``chunk_id``, ``title``, ``url``) plus ``one_liner`` and ``sections``;
the legacy ``explanation`` text is the joined sections. Owner policy (amendment
A.1): every chunk in the store counts as approved knowledge, so nothing is
labelled pending review.
"""
from __future__ import annotations

import re
import time
from copy import deepcopy
from enum import Enum
from typing import Any, Callable, Iterable, Mapping

from app.services.smart_report.generation.grounding import check_grounding
from app.services.smart_report.generation.prompt_builder import (
    EXPLANATION_SYSTEM_PROMPT,
    PANEL_INTRO_SYSTEM_PROMPT,
    build_explanation_prompt,
    build_panel_intro_prompt,
)
from app.services.smart_report.generation.safety_rules import check_explanation_output
from app.services.smart_report.generation.structured_explanation import (
    EXPLANATION_KEYS,
    PANEL_INTRO_KEYS,
    ParsedAnswer,
    classified_comparison,
    empty_sections,
    ground_intro,
    ground_sections,
    join_sections,
    parse_answer,
    result_statement,
    section_texts,
)
from app.services.smart_report.knowledge.panel_retrieval import (
    PanelContext,
    retrieve_for_panel,
)
from app.services.smart_report.knowledge.retrieval_context import (
    RetrievalContext,
    build_query,
    context_from_observation,
)
from app.services.smart_report.knowledge.retriever_hybrid import (
    RetrievalOutcome,
    retrieve_for_observation,
)


class ExplanationStatus(str, Enum):
    EXPLAINED = "EXPLAINED"
    EXPLANATION_UNAVAILABLE = "EXPLANATION_UNAVAILABLE"
    SAFETY_BLOCKED = "SAFETY_BLOCKED"


class UnavailableReason(str, Enum):
    NO_RELEVANT_KNOWLEDGE = "NO_RELEVANT_KNOWLEDGE"
    RETRIEVAL_ERROR = "RETRIEVAL_ERROR"
    LLM_ERROR = "LLM_ERROR"
    MALFORMED_OUTPUT = "MALFORMED_OUTPUT"
    EMPTY_OUTPUT = "EMPTY_OUTPUT"
    NO_CITATIONS = "NO_CITATIONS"
    CITATION_NOT_IN_SUPPLIED_SOURCES = "CITATION_NOT_IN_SUPPLIED_SOURCES"


KNOWLEDGE_POLICY = "OWNER_POLICY_2026_12_01_ALL_CHROMA_CHUNKS_APPROVED"

UNAVAILABLE_TEXT = (
    "Explanation unavailable: no relevant medical knowledge for this test was "
    "found in the knowledge base, so no explanation was generated. "
    "Clinician review required."
)
WITHHELD_TEXT = (
    "Explanation unavailable: the automatically generated text did not meet the "
    "source-citation requirements and was discarded. Clinician review required."
)
SAFETY_BLOCKED_TEXT = (
    "Explanation withheld: the automatically generated text failed the medical "
    "safety check. Clinician review required."
)

LLMComplete = Callable[[str, str], str]
# Called with a RetrievalContext (one test) or a PanelContext (one panel intro).
Retriever = Callable[[RetrievalContext | PanelContext], Any]

# Patient-metadata keys that are not identifiers and never reach a prompt anyway.
_NON_IDENTIFIER_KEYS = {"age", "age_unit", "sex", "gender", "age_as_printed"}
_NAME_KEYS = {"patient_name", "name", "referred_by", "ref_by", "referring_doctor"}


LLM_MAX_ATTEMPTS = 6
# Groq limits are per minute: short waits just burn the attempts (observed 2026-12-01: 18 of 28
# S1 explanations lost to RateLimitError / empty responses with 1-2 s backoff). A server
# retry-after wins over this table.
LLM_BACKOFF_SECONDS = (5.0, 10.0, 20.0, 30.0, 45.0)
# gpt-oss spends part of the budget on hidden reasoning; JSON sections need >= 900 (CEO).
LLM_MAX_TOKENS = 1000
# Four complementary sections per test: definition, purpose, result meaning and context.
PROMPT_CHUNKS = 4
RETRY_NOTE = (
    "\n\nYour previous answer was not a valid JSON object with the keys above. "
    "Reply with the JSON object only."
)


def _is_transient(exc: Exception) -> bool:
    """Groq rate limit (429), server errors (5xx), connection/timeouts and empty answers are retried.

    A per-day quota (429 "tokens per day (TPD)", seen 2026-12-01) is not: waiting
    minutes cannot clear it, and 6 attempts x 90 s per test would stall a report.
    """
    if "per day" in str(exc).lower():
        return False
    status = getattr(exc, "status_code", None)
    if isinstance(status, int) and (status == 429 or status >= 500):
        return True
    if isinstance(exc, RuntimeError) and "empty response" in str(exc):
        return True
    return type(exc).__name__ in {"RateLimitError", "InternalServerError", "APIConnectionError", "APITimeoutError"}


def _default_llm(system_prompt: str, user_prompt: str) -> str:
    """Groq JSON-mode completion with up to LLM_MAX_ATTEMPTS attempts on transient errors;
    then the error propagates and the caller records EXPLANATION_UNAVAILABLE (OQ-SR-06).
    Groq's own JSON rejection counts as a malformed answer (the caller retries once)."""
    from app.services.smart_report.generation import llm_client

    for attempt in range(1, LLM_MAX_ATTEMPTS + 1):
        try:
            return llm_client.generate_completion(
                system_prompt, user_prompt, temperature=0.1, max_tokens=LLM_MAX_TOKENS, json_mode=True,
            )
        except Exception as exc:
            if llm_client.is_json_validation_error(exc):
                return ""
            if attempt == LLM_MAX_ATTEMPTS or not _is_transient(exc):
                raise
            wait = llm_client.retry_after_seconds(exc)
            time.sleep(wait if wait is not None else LLM_BACKOFF_SECONDS[min(attempt - 1, len(LLM_BACKOFF_SECONDS) - 1)])
    raise RuntimeError("unreachable")


def search_knowledge(
    query: str, top_k: int = PROMPT_CHUNKS, *, context: RetrievalContext | PanelContext,
) -> RetrievalOutcome | list[dict[str, Any]]:
    """Retrieval seam of the report path (tests/e2e replace this name).

    Production: the relevance-checked ``RetrievalOutcome`` for one observation
    (``retriever_hybrid.retrieve_for_observation``), or the panel-level chunks
    for a ``PanelContext`` (``panel_retrieval.retrieve_for_panel``). A test
    double may return a plain list of chunk dicts instead; ``_as_outcome``
    treats those as already relevance-checked, test-level knowledge.
    """
    if isinstance(context, PanelContext):
        return retrieve_for_panel(context, max_chunks=top_k)
    return retrieve_for_observation(context, query=query, max_test_chunks=top_k, max_panel_chunks=0)


def _as_outcome(found: Any, context: RetrievalContext, query: str) -> RetrievalOutcome:
    if isinstance(found, RetrievalOutcome):
        return found
    if not isinstance(found, list):
        raise TypeError(f"search_knowledge returned {type(found).__name__}, expected RetrievalOutcome or list")
    selected = [
        {
            **chunk,
            "source_url": chunk.get("source_url") or chunk.get("url"),
            "relevance_tier": chunk.get("relevance_tier") or "TEST",
            "relevance_basis": chunk.get("relevance_basis") or "SUPPLIED_BY_RETRIEVAL_SEAM",
        }
        for chunk in found
        if isinstance(chunk, dict)
    ]
    return RetrievalOutcome(
        context=context, query=query, concept=None, concept_gap_note=None,
        selected=selected, rejected=[], rejection_counts={}, top_semantic=[],
        candidates_considered=len(selected),
    )


def _default_retriever(context: RetrievalContext | PanelContext) -> RetrievalOutcome | list[dict[str, Any]]:
    # Module-global lookup on purpose: the seam can be replaced at runtime.
    if isinstance(context, PanelContext):
        return search_knowledge(context.query, context=context)
    query = build_query(context)
    return _as_outcome(search_knowledge(query, context=context), context, query)


def _panel_chunks(found: Any) -> list[dict[str, Any]]:
    """Panel retrieval result as chunk dicts (a retriever may return an outcome)."""
    if isinstance(found, RetrievalOutcome):
        found = found.selected
    if not isinstance(found, list):
        raise TypeError(f"panel retrieval returned {type(found).__name__}, expected a list of chunks")
    return [
        {
            **chunk,
            "source_url": chunk.get("source_url") or chunk.get("url"),
            "relevance_tier": chunk.get("relevance_tier") or "PANEL",
            "relevance_basis": chunk.get("relevance_basis") or "SUPPLIED_BY_RETRIEVAL_SEAM",
        }
        for chunk in found
        if isinstance(chunk, dict)
    ]


def _walk_results(node: Any, found: list[dict[str, Any]]) -> None:
    if isinstance(node, dict):
        results = node.get("results")
        if isinstance(results, list):
            found.extend(item for item in results if isinstance(item, dict))
        for key, value in node.items():
            if key != "results":
                _walk_results(value, found)
    elif isinstance(node, list):
        for item in node:
            _walk_results(item, found)


def _text(value: Any) -> str | None:
    return str(value).strip() if value is not None and str(value).strip() else None


def collect_identifiers(report_payload: Mapping[str, Any]) -> list[str]:
    """Strings that must never appear in an LLM prompt (BR-SR-08)."""
    identifiers: set[str] = set()
    patient = report_payload.get("patient_metadata") or {}
    for key, value in patient.items():
        if key in _NON_IDENTIFIER_KEYS:
            continue
        if isinstance(value, Mapping):  # {"value": ...} shaped fields
            value = value.get("value")
        text = _text(value)
        # Short numbers are skipped: they collide with result values (sodium 135).
        if not text or len(text) < 3 or (text.isdigit() and len(text) < 6):
            continue
        identifiers.add(text)
        if key in _NAME_KEYS:
            identifiers.update(part for part in text.replace(".", " ").split() if len(part) >= 4)
    source = report_payload.get("source_document") or {}
    for key in ("document_id", "original_filename"):
        text = _text(source.get(key))
        if text and len(text) >= 3:
            identifiers.add(text)
    return sorted(identifiers, key=len, reverse=True)


def redact_identifiers(prompt: str, identifiers: Iterable[str]) -> tuple[str, int]:
    """Remove any identifier string from a prompt; return (prompt, count)."""
    total = 0
    for identifier in identifiers:
        prompt, count = re.subn(re.escape(identifier), "[REDACTED]", prompt, flags=re.IGNORECASE)
        total += count
    return prompt, total


def _observation_sources(result: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    """Where amendment C keys can live on a report-hierarchy result."""
    return [
        source for source in (
            result.get("observation"),
            result.get("semantic_values"),
            result.get("source_values"),
            result,
        )
        if isinstance(source, Mapping)
    ]


def _range_comparison(sources: list[Mapping[str, Any]], result: Mapping[str, Any]) -> str:
    for source in sources:
        value = source.get("range_comparison")
        if isinstance(value, str) and value.strip():
            return value.strip()
    checks = (result.get("validation") or {}).get("checks") or {}
    legacy = (checks.get("range_comparison") or {}).get("status")
    return _text(legacy) or "UNCLASSIFIED"


def _facts(context: RetrievalContext, sources: list[Mapping[str, Any]], result: Mapping[str, Any]) -> dict:
    def first(*keys: str) -> str | None:
        for source in sources:
            for key in keys:
                text = _text(source.get(key))
                if text:
                    return text
        return None

    range_comparison = _range_comparison(sources, result)
    return {
        "original_test_name": context.original_test_name,
        "normalized_test_name": context.normalized_test_name,
        "specimen": context.specimen.value if context.specimen else None,
        "value": first("result_value", "result", "value"),
        "unit": first("unit"),
        "reference_range": first("reference_range"),
        "range_comparison": range_comparison,
        "comparison": classified_comparison(range_comparison, first("value_type")),
    }


def _source_entries(selected: list[dict[str, Any]], cited: Iterable[int] = ()) -> list[dict[str, Any]]:
    cited = set(cited)
    entries = []
    for index, chunk in enumerate(selected, 1):
        entries.append({
            "reference": f"[{index}]",
            "chunk_id": chunk.get("chunk_id"),
            "title": chunk.get("title"),
            "url": chunk.get("source_url"),
            "source_url": chunk.get("source_url"),
            "section_title": chunk.get("section_title"),
            "publisher": chunk.get("publisher"),
            "attribution_text": chunk.get("attribution_text"),
            "document_id": chunk.get("document_id"),
            "review_status": chunk.get("review_status"),
            "review_status_basis": chunk.get("review_status_basis"),
            "similarity": chunk.get("similarity"),
            "relevance_tier": chunk.get("relevance_tier"),
            "relevance_basis": chunk.get("relevance_basis"),
            "curated_link": chunk.get("curated_link"),
            "cited": index in cited,
        })
    return entries


def _retrieval_summary(outcome: Any) -> dict[str, Any]:
    return {
        "query": outcome.query,
        "concept": outcome.concept,
        "concept_gap_note": outcome.concept_gap_note,
        "primary_document": outcome.primary_document,
        "selected_chunk_ids": [chunk["chunk_id"] for chunk in outcome.selected],
        "candidates_considered": outcome.candidates_considered,
        "rejection_counts": outcome.rejection_counts,
        "top_rejected": outcome.rejected[:5],
        "top_semantic": outcome.top_semantic,
        "warnings": outcome.warnings,
    }


def explain_observation(
    sources: list[Mapping[str, Any]],
    *,
    identity: Any,
    result: Mapping[str, Any] | None = None,
    identifiers: Iterable[str] = (),
    retrieve: Retriever | None = None,
    llm: LLMComplete | None = None,
) -> tuple[dict[str, Any], list[dict[str, str]]]:
    """Explain one observation. Returns (explanation record, processing warnings)."""
    result = result or {}
    retrieve = retrieve or _default_retriever
    llm = llm or _default_llm
    warnings: list[dict[str, str]] = []

    context = context_from_observation(*sources)
    facts = _facts(context, sources, result)
    identifiers = list(identifiers)
    # Warnings land in the payload and logs: never echo an identifier there either.
    label = redact_identifiers(context.display_name, identifiers)[0]
    record: dict[str, Any] = {
        "integration_identity": identity,
        "test_name": context.display_name,
        "normalized_test_name": context.normalized_test_name,
        "patient_result": facts["value"],
        "unit": facts["unit"],
        "reference_range": facts["reference_range"],
        "range_comparison": facts["range_comparison"],
        "one_liner": "",
        "sections": empty_sections(),
        "sources": [],
        "safety_violations": [],
        "citation_validation": None,
        "llm_called": False,
        "contains_pending_knowledge": False,
        "knowledge_policy": KNOWLEDGE_POLICY,
        "clinical_release_eligible": False,
    }

    def finish(status: ExplanationStatus, text: str, reason: UnavailableReason | None = None):
        record["explanation_status"] = status.value
        record["status"] = status.value
        record["explanation"] = text
        record["unavailable_reason"] = reason.value if reason else None
        record["clinician_review_required"] = status is not ExplanationStatus.EXPLAINED
        return record, warnings

    try:
        outcome = retrieve(context)
    except Exception as exc:
        warnings.append({
            "stage": "knowledge_retrieval",
            "message": f"{label}: retrieval failed ({type(exc).__name__}: {exc})",
        })
        return finish(ExplanationStatus.EXPLANATION_UNAVAILABLE, UNAVAILABLE_TEXT,
                      UnavailableReason.RETRIEVAL_ERROR)

    record["retrieval"] = _retrieval_summary(outcome)
    for message in outcome.warnings:
        warnings.append({"stage": "knowledge_retrieval", "message": f"{label}: {message}"})

    # FR-RAG-08 / BR-SR-07: no relevant knowledge, no LLM call.
    if not outcome.has_relevant_knowledge:
        return finish(ExplanationStatus.EXPLANATION_UNAVAILABLE, UNAVAILABLE_TEXT,
                      UnavailableReason.NO_RELEVANT_KNOWLEDGE)

    selected = outcome.selected[:PROMPT_CHUNKS]
    prompt, redactions = redact_identifiers(build_explanation_prompt(facts, selected), identifiers)
    if redactions:
        warnings.append({
            "stage": "explanation",
            "message": f"{label}: {redactions} patient identifier occurrence(s) "
                       "removed from the LLM prompt",
        })

    try:
        record["llm_called"] = True
        parsed, attempts = _ask_structured(llm, EXPLANATION_SYSTEM_PROMPT, prompt, EXPLANATION_KEYS)
    except Exception as exc:  # OQ-SR-06: report still generated
        warnings.append({
            "stage": "explanation",
            "message": f"{label}: LLM unavailable ({type(exc).__name__})",
        })
        return finish(ExplanationStatus.EXPLANATION_UNAVAILABLE, UNAVAILABLE_TEXT,
                      UnavailableReason.LLM_ERROR)
    record["llm_attempts"] = attempts
    if parsed is None:
        warnings.append({
            "stage": "explanation",
            "message": f"{label}: the LLM answer was not valid JSON after one retry",
        })
        return finish(ExplanationStatus.EXPLANATION_UNAVAILABLE, WITHHELD_TEXT,
                      UnavailableReason.MALFORMED_OUTPUT)
    record["answer_format"] = parsed.format.value

    grounded = ground_sections(parsed.fields, comparison=facts["comparison"])
    grounding = check_grounding(grounded.raw_text, len(selected))
    record["citation_validation"] = {
        "valid": grounding.grounded,
        "cited_references": list(grounding.cited_references),
        "invalid_references": list(grounding.invalid_references),
        "dropped_statements": grounded.dropped_statements,
    }
    if not grounding.grounded:
        return finish(ExplanationStatus.EXPLANATION_UNAVAILABLE, WITHHELD_TEXT,
                      UnavailableReason(grounding.reason))
    if not grounded.has_content:
        return finish(ExplanationStatus.EXPLANATION_UNAVAILABLE, WITHHELD_TEXT,
                      UnavailableReason.NO_CITATIONS)

    sections = grounded.sections
    sections["your_result"] = " ".join(
        part for part in (result_statement(facts), sections["your_result"]) if part
    )
    violations = [
        (section, violation)
        for section, text in section_texts(grounded.one_liner, sections)
        for violation in check_explanation_output(text, source_reference_range=facts["reference_range"])
    ]
    if violations:
        record["safety_violations"] = [
            {"rule": violation.rule, "excerpt": violation.excerpt, "section": section}
            for section, violation in violations
        ]
        warnings.append({
            "stage": "explanation",
            "message": f"{label}: explanation withheld by safety rule(s) "
                       + ", ".join(dict.fromkeys(violation.rule for _, violation in violations)),
        })
        return finish(ExplanationStatus.SAFETY_BLOCKED, SAFETY_BLOCKED_TEXT)

    record["one_liner"] = grounded.one_liner
    record["sections"] = sections
    record["sources"] = _source_entries(selected, grounded.cited)
    return finish(ExplanationStatus.EXPLAINED, join_sections(grounded.one_liner, sections))


def _ask_structured(
    llm: LLMComplete, system_prompt: str, prompt: str, keys: tuple[str, ...],
) -> tuple[ParsedAnswer | None, int]:
    """One LLM call; a malformed answer gets exactly one retry. Returns (parsed, attempts)."""
    allow_headings = keys == EXPLANATION_KEYS
    parsed = parse_answer(llm(system_prompt, prompt) or "", keys, allow_headings=allow_headings)
    if parsed is not None:
        return parsed, 1
    return parse_answer(llm(system_prompt, prompt + RETRY_NOTE) or "", keys, allow_headings=allow_headings), 2


def explain_panel(
    panel: str,
    *,
    identifiers: Iterable[str] = (),
    retrieve: Retriever | None = None,
    llm: LLMComplete | None = None,
) -> tuple[dict[str, Any] | None, list[dict[str, str]], int]:
    """FR-EXP-02: one grounded intro for a panel. Returns (intro or None, warnings, LLM calls).

    No panel-level knowledge means no intro and no LLM call; the renderer keeps
    its static intro. Every failure is a warning (BR-SR-15), never an exception.
    """
    retrieve = retrieve or _default_retriever
    llm = llm or _default_llm
    identifiers = list(identifiers)
    label = redact_identifiers(panel, identifiers)[0]

    def warn(message: str) -> list[dict[str, str]]:
        return [{"stage": "panel_intro", "message": f"{label}: {message}"}]

    try:
        chunks = _panel_chunks(retrieve(PanelContext(panel)))[:PROMPT_CHUNKS]
    except Exception as exc:
        return None, warn(f"panel knowledge retrieval failed ({type(exc).__name__}: {exc})"), 0
    if not chunks:
        return None, [], 0

    prompt = redact_identifiers(build_panel_intro_prompt(panel, chunks), identifiers)[0]
    try:
        parsed, calls = _ask_structured(llm, PANEL_INTRO_SYSTEM_PROMPT, prompt, PANEL_INTRO_KEYS)
    except Exception as exc:
        return None, warn(f"intro not generated, LLM unavailable ({type(exc).__name__})"), 1
    if parsed is None:
        return None, warn("intro not generated, the LLM answer was not valid JSON after one retry"), calls

    text, raw = ground_intro(parsed.fields)
    grounding = check_grounding(raw, len(chunks))
    if not grounding.grounded or not text:
        reason = grounding.reason or UnavailableReason.NO_CITATIONS.value
        return None, warn(f"intro discarded ({reason})"), calls
    violations = check_explanation_output(text)
    if violations:
        rules = ", ".join(dict.fromkeys(violation.rule for violation in violations))
        return None, warn(f"intro withheld by safety rule(s) {rules}"), calls

    cited = {int(number) for number in re.findall(r"\[(\d+)\]", text)}
    sources = [source for source in _source_entries(chunks, cited) if source["cited"]]
    return {"text": text, "sources": sources}, [], calls


def attach_rag_explanations(
    report_payload: dict[str, Any],
    *,
    retrieve: Retriever | None = None,
    llm: LLMComplete | None = None,
) -> dict[str, Any]:
    """Return a copy of the report payload with one explanation per distinct result.

    Original hierarchy and source values are not modified. The report stays a
    draft: ``report_status=DRAFT_PENDING_REVIEW``, ``release_approved=False``.
    """
    if not isinstance(report_payload, dict):
        raise TypeError("report_payload must be a dictionary.")

    payload = deepcopy(report_payload)
    raw_results: list[dict[str, Any]] = []
    _walk_results(payload.get("hierarchy") or {}, raw_results)

    unique_results: list[dict[str, Any]] = []
    seen: set[str] = set()
    for index, result in enumerate(raw_results):
        identity = str(result.get("integration_identity") or f"fallback:{index}")
        if identity not in seen:
            seen.add(identity)
            unique_results.append(result)

    identifiers = collect_identifiers(payload)
    # Per-run cache: one retrieval per (test name, specimen) across the report.
    base_retrieve = retrieve or _default_retriever
    cache: dict[tuple[str, Any], Any] = {}

    def cached_retrieve(context: RetrievalContext):
        key = (
            (context.normalized_test_name or context.original_test_name or "").strip().lower(),
            context.specimen,
        )
        if key not in cache:
            cache[key] = base_retrieve(context)
        return cache[key]

    explanations = []
    warnings: list[dict[str, str]] = []
    for result in unique_results:
        record, record_warnings = explain_observation(
            _observation_sources(result),
            identity=result.get("integration_identity"),
            result=result,
            identifiers=identifiers,
            retrieve=cached_retrieve,
            llm=llm,
        )
        explanations.append(record)
        warnings.extend(record_warnings)

    # FR-EXP-02: one intro per panel, one LLM call per panel per run.
    panel_intros: dict[str, dict[str, Any]] = {}
    panel_calls = 0
    panels = dict.fromkeys(
        context.panel for context in (context_from_observation(*_observation_sources(r)) for r in unique_results)
        if context.panel
    )
    for panel in panels:
        intro, intro_warnings, calls = explain_panel(panel, identifiers=identifiers, retrieve=base_retrieve, llm=llm)
        panel_calls += calls
        warnings.extend(intro_warnings)
        if intro is not None:
            panel_intros[panel] = intro

    def count(status: ExplanationStatus) -> int:
        return sum(item["explanation_status"] == status.value for item in explanations)

    payload["test_explanations"] = explanations
    payload["panel_intros"] = panel_intros
    payload["explanation_generation"] = {
        "status": "COMPLETED",
        "total_results": len(unique_results),
        "explained": count(ExplanationStatus.EXPLAINED),
        "explanation_unavailable": count(ExplanationStatus.EXPLANATION_UNAVAILABLE),
        "safety_blocked": count(ExplanationStatus.SAFETY_BLOCKED),
        "llm_calls": sum(bool(item["llm_called"]) for item in explanations),
        "panel_intros": len(panel_intros),
        "panel_intro_llm_calls": panel_calls,
        "knowledge_policy": KNOWLEDGE_POLICY,
        "contains_pending_knowledge": False,
        "clinical_release_eligible": False,
    }
    payload.setdefault("processing_warnings", []).extend(warnings)
    payload["report_status"] = "DRAFT_PENDING_REVIEW"
    payload["release_approved"] = False
    return payload
