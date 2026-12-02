"""Citation grounding for LLM explanations (FR-RAG-09, BR-SR-07)."""
from __future__ import annotations

import re
from dataclasses import dataclass

# Some models cite as U+3010 n U+2020 L1-L7 U+3011; built from code points.
_OPEN, _DAGGER, _CLOSE = chr(0x3010), chr(0x2020), chr(0x3011)
_BRACKET_CITATION = re.compile(
    _OPEN + r"\s*(\d+)\s*(?:" + _DAGGER + r"[^" + _CLOSE + r"]*)?" + _CLOSE
)
_CITATION = re.compile(r"\[(\d+)\]")
_CITATION_GROUP = re.compile(r"\[(\d+(?:\s*,\s*\d+)+)\]")


def normalize_citations(answer: str) -> str:
    """Convert alternative citation styles ([1, 2], U+3010 1 U+3011) into [1] [2]."""
    answer = _BRACKET_CITATION.sub(r"[\1]", answer or "")
    return _CITATION_GROUP.sub(
        lambda match: " ".join(f"[{number.strip()}]" for number in match.group(1).split(",")),
        answer,
    )


def validate_citations(answer: str, source_count: int) -> dict:
    """Check that cited reference numbers exist in the supplied source list."""
    cited = {int(number) for number in _CITATION.findall(answer or "")}
    invalid = sorted(cited - set(range(1, source_count + 1)))
    return {
        "valid": not invalid,
        "cited_references": sorted(cited),
        "invalid_references": invalid,
    }


@dataclass(frozen=True)
class GroundingResult:
    grounded: bool
    reason: str | None
    cited_references: tuple[int, ...]
    invalid_references: tuple[int, ...]


def check_grounding(answer: str, source_count: int) -> GroundingResult:
    """FR-RAG-09: output with no citations, or any citation not mapping to a
    supplied chunk, is not grounded and must be discarded."""
    validation = validate_citations(answer, source_count)
    cited = tuple(validation["cited_references"])
    invalid = tuple(validation["invalid_references"])
    if not (answer or "").strip():
        return GroundingResult(False, "EMPTY_OUTPUT", cited, invalid)
    if invalid:
        return GroundingResult(False, "CITATION_NOT_IN_SUPPLIED_SOURCES", cited, invalid)
    if not cited:
        return GroundingResult(False, "NO_CITATIONS", cited, invalid)
    return GroundingResult(True, None, cited, invalid)


# A sentence ends at . ! or ? (plus any citations right after it) followed by
# whitespace or the end of the text; "13.2", "e.g." and "i.e." do not end a sentence.
_SENTENCE_END = re.compile(r"(?<!e\.g)(?<!i\.e)[.!?](?:\s*\[\d+\])*(?=\s+\S|\s*$)", re.IGNORECASE)


def split_sentences(text: str) -> list[str]:
    sentences, start = [], 0
    for match in _SENTENCE_END.finditer(text or ""):
        piece = text[start:match.end()].strip()
        if piece:
            sentences.append(piece)
        start = match.end()
    tail = (text or "")[start:].strip()
    if tail:
        sentences.append(tail)
    return sentences


def cited_statements(text: str) -> tuple[str, int]:
    """FR-EXP-01: keep only sentences carrying a [n] citation.

    Returns (kept text, number of uncited sentences dropped). Whether the
    citation numbers exist is checked separately (``check_grounding``).
    """
    sentences = split_sentences(text)
    kept = [sentence for sentence in sentences if _CITATION.search(sentence)]
    return " ".join(kept), len(sentences) - len(kept)


def cited_references(text: str) -> set[int]:
    return {int(number) for number in _CITATION.findall(text or "")}
