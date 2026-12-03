"""Structured plain-language explanation sections (FR-EXP-01, FR-EXP-02).

One raw LLM answer becomes validated sections:
parse (JSON; the older headed-text format is still read) -> keep only cited
statements -> enforce comparison-specific sections. The caller checks that
citations exist in supplied sources and runs safety rules on every section.
The laboratory's printed result statement is prepended to your_result; the
LLM cannot change the printed value, unit or reference interval. Normal results
may include reassurance and separately labelled low/high possibilities.
Abnormal results may include possible body effects and causes for the observed
direction only.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Mapping

from app.services.smart_report.generation.grounding import (
    cited_references,
    cited_statements,
    normalize_citations,
    split_sentences,
)

SECTION_KEYS = (
    "what_it_is", "your_result", "why_it_matters", "why_reassuring",
    "how_it_may_affect_you", "may_indicate", "if_abnormal", "talk_to_doctor",
)
TEXT_SECTION_KEYS = (
    "what_it_is", "your_result", "why_it_matters", "why_reassuring",
    "how_it_may_affect_you", "talk_to_doctor",
)
LIST_SECTION_KEYS = frozenset({"may_indicate", "if_abnormal"})
EXPLANATION_KEYS = ("one_liner", *SECTION_KEYS)
PANEL_INTRO_KEYS = ("intro",)

ONE_LINER_MAX_WORDS = 25  # spec: about 20 words
MAY_INDICATE_MAX_ITEMS = 6
DIRECTIONAL = frozenset({"LOW", "HIGH"})

# Labels of the joined legacy ``explanation`` text. The first four are the
# headings the classic PDF renderer already shows in bold.
EXPLANATION_LABELS = {
    "what_it_is": "What it measures",
    "your_result": "Understanding your result",
    "why_it_matters": "Why it matters",
    "why_reassuring": "Why this is reassuring",
    "how_it_may_affect_you": "How it may affect your body",
    "may_indicate": "Possible reasons for this result",
    "if_abnormal": "If this result were outside range",
    "talk_to_doctor": "What to discuss next",
}

_LEGACY_COMPARISON = {"WITHIN_INTERVAL": "NORMAL", "BELOW_RANGE": "LOW", "ABOVE_RANGE": "HIGH"}


class AnswerFormat(str, Enum):
    JSON = "JSON"
    HEADINGS = "HEADINGS"


@dataclass(frozen=True)
class ParsedAnswer:
    format: AnswerFormat
    fields: dict[str, Any]


def empty_sections() -> dict[str, Any]:
    return {key: [] if key in LIST_SECTION_KEYS else "" for key in SECTION_KEYS}


# ---------------------------------------------------------------------------
# Parsing
# ---------------------------------------------------------------------------

_FENCE = re.compile(r"^\s*```(?:json)?\s*|\s*```\s*$", re.IGNORECASE)

# Older headed-text answers ("What it measures: ..."), still produced by the
# e2e LLM stub and by models that ignore JSON mode.
_HEADING = re.compile(r"^\s*(?:\d+[.)]\s*)?\**\s*([A-Za-z][A-Za-z ']{2,48}?)\s*\**\s*:\s*\**\s*(.*)$")
_HEADING_KEYS = {
    "what it measures": "what_it_is",
    "what it is": "what_it_is",
    "what this test measures": "what_it_is",
    "why it matters": "why_it_matters",
    "why it is performed": "why_it_matters",
    "understanding your result": "your_result",
    "your result": "your_result",
    "what it may indicate": "may_indicate",
    "may indicate": "may_indicate",
    "what high or low results may indicate": "may_indicate",
    "why this is reassuring": "why_reassuring",
    "why your result is reassuring": "why_reassuring",
    "how it may affect you": "how_it_may_affect_you",
    "how it may affect your body": "how_it_may_affect_you",
    "if this result were outside range": "if_abnormal",
    "what if the result were abnormal": "if_abnormal",
    "what to discuss next": "talk_to_doctor",
    "talk to your doctor": "talk_to_doctor",
    "limitations": "talk_to_doctor",
    "important limitations": "talk_to_doctor",
    "in short": "one_liner",
    "summary": "one_liner",
}
_BULLET = re.compile(r"^\s*(?:[-*•]|\d+[.)])\s+")


def _json_object(raw: str) -> dict[str, Any] | None:
    text = _FENCE.sub("", raw or "").strip()
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        value = json.loads(text[start:end + 1])
    except (ValueError, RecursionError):
        return None
    if isinstance(value, dict) and isinstance(value.get("sections"), dict):
        value = {**value["sections"], **{k: v for k, v in value.items() if k != "sections"}}
    return value if isinstance(value, dict) else None


def _headed_fields(raw: str) -> dict[str, Any] | None:
    fields: dict[str, list[str]] = {}
    current = None
    for line in (raw or "").splitlines():
        match = _HEADING.match(line)
        key = _HEADING_KEYS.get(match.group(1).strip().lower()) if match else None
        if key:
            current = key
            body = match.group(2).strip()
            fields.setdefault(key, [])
            if body:
                fields[key].append(body)
        elif current and line.strip():
            fields[current].append(line.strip())
    if not fields:
        return None
    parsed: dict[str, Any] = {}
    for key, lines in fields.items():
        if key == "may_indicate":
            parsed[key] = [_BULLET.sub("", line) for line in lines]
        else:
            parsed[key] = " ".join(_BULLET.sub("", line) for line in lines)
    return parsed


def parse_answer(raw: str, keys: tuple[str, ...] = EXPLANATION_KEYS, *, allow_headings: bool = True) -> ParsedAnswer | None:
    """Parse an LLM answer; None means malformed (no usable expected key)."""
    found = _json_object(raw)
    if found is not None and any(key in found for key in keys):
        return ParsedAnswer(AnswerFormat.JSON, {key: found.get(key) for key in keys})
    if allow_headings:
        headed = _headed_fields(raw)
        if headed:
            return ParsedAnswer(AnswerFormat.HEADINGS, {key: headed.get(key) for key in keys})
    return None


def _as_text(value: Any) -> str:
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, list):
        return " ".join(item.strip() for item in value if isinstance(item, str) and item.strip())
    return ""


def _as_items(value: Any) -> list[str]:
    if isinstance(value, str):
        value = re.split(r"\n|;", value)
    if not isinstance(value, list):
        return []
    return [_BULLET.sub("", item).strip() for item in value if isinstance(item, str) and item.strip()]


# ---------------------------------------------------------------------------
# Grounding of every section
# ---------------------------------------------------------------------------

def _words(text: str) -> int:
    return len(re.sub(r"\[\d+\]", " ", text).split())


@dataclass
class GroundedSections:
    one_liner: str
    sections: dict[str, Any]
    raw_text: str  # everything the LLM wrote, for the citation check
    cited: set[int] = field(default_factory=set)
    dropped_statements: int = 0

    @property
    def has_content(self) -> bool:
        return bool(self.one_liner) or any(self.sections[key] for key in SECTION_KEYS)


def ground_sections(fields: Mapping[str, Any], *, comparison: str) -> GroundedSections:
    """Keep cited text only in sections appropriate to the validated comparison.

    Normal results may describe low/high possibilities only in the explicitly
    labelled if_abnormal section. Causes for a current abnormal result remain
    restricted to the direction actually observed.
    """
    raw_parts: list[str] = []
    sections = empty_sections()
    dropped = 0

    for key in TEXT_SECTION_KEYS:
        text = normalize_citations(_as_text(fields.get(key)))
        raw_parts.append(text)
        direction_allowed = (
            key not in {"why_reassuring", "how_it_may_affect_you"}
            or (key == "why_reassuring" and comparison == "NORMAL")
            or (key == "how_it_may_affect_you" and comparison in DIRECTIONAL)
        )
        if not direction_allowed:
            sections[key] = ""
            dropped += len(split_sentences(text))
            continue
        sections[key], removed = cited_statements(text)
        dropped += removed

    for key in LIST_SECTION_KEYS:
        items = [normalize_citations(item) for item in _as_items(fields.get(key))]
        raw_parts.extend(items)
        allowed = (
            comparison in DIRECTIONAL if key == "may_indicate"
            else comparison == "NORMAL"
        )
        if allowed:
            kept = [item for item in items if cited_references(item)]
            if key == "if_abnormal":
                # A normal result may mention causes only when the direction is explicit.
                labelled = [item for item in kept if re.match(r"^\\s*(?:LOW|HIGH)\\s*:", item, re.IGNORECASE)]
                dropped += len(kept) - len(labelled)
                kept = labelled
            dropped += len(items) - len(kept) - (len(items) - len([item for item in items if cited_references(item)])) if key == "if_abnormal" else len(items) - len(kept)
            sections[key] = kept[:MAY_INDICATE_MAX_ITEMS]
        else:
            dropped += len(items)

    one_liner = normalize_citations(_as_text(fields.get("one_liner")))
    raw_parts.append(one_liner)
    one_liner, removed = cited_statements(one_liner)
    dropped += removed
    if not one_liner or _words(one_liner) > ONE_LINER_MAX_WORDS:
        first = (split_sentences(sections["what_it_is"]) or [""])[0]
        one_liner = first if first and _words(first) <= ONE_LINER_MAX_WORDS else ""

    grounded = GroundedSections(
        one_liner, sections, "\n".join(part for part in raw_parts if part),
        dropped_statements=dropped,
    )
    grounded.cited = cited_references(one_liner) | {
        number
        for key in SECTION_KEYS
        for part in _section_parts(sections[key])
        for number in cited_references(part)
    }
    return grounded


def ground_intro(fields: Mapping[str, Any]) -> tuple[str, str]:
    """(cited intro text, raw text) for a panel intro."""
    raw = normalize_citations(_as_text(fields.get("intro")))
    return cited_statements(raw)[0], raw


def _section_parts(value: Any) -> list[str]:
    return list(value) if isinstance(value, list) else [value]


def section_texts(one_liner: str, sections: Mapping[str, Any]) -> list[tuple[str, str]]:
    """(section name, text) pairs for the safety rules: every section, every item."""
    pairs = [("one_liner", one_liner)] if one_liner else []
    for key in SECTION_KEYS:
        pairs.extend((key, part) for part in _section_parts(sections[key]) if part)
    return pairs


# ---------------------------------------------------------------------------
# Patient facts and the legacy text
# ---------------------------------------------------------------------------

def classified_comparison(raw: Any, value_type: Any) -> str:
    """LOW / HIGH / NORMAL / UNCLASSIFIED, with the BR-SR-04 consumer guard the
    report view applies: a non-numeric value is never classified."""
    value = str(raw or "").strip().upper()
    value = _LEGACY_COMPARISON.get(value, value)
    if value not in {"LOW", "HIGH", "NORMAL"}:
        return "UNCLASSIFIED"
    if value_type and str(value_type).strip().upper() != "NUMERIC":
        return "UNCLASSIFIED"
    return value


def result_statement(facts: Mapping[str, Any]) -> str:
    """Plain restatement of the printed result and range (source data, no LLM)."""
    def fact(key: str) -> str:
        value = facts.get(key)
        return str(value).strip() if value is not None else ""

    value, unit, reference = fact("value"), fact("unit"), fact("reference_range")
    if not value:
        return ""
    sentences = [f"Your result is {value}{' ' + unit if unit else ''}."]
    if reference and any(character.isdigit() for character in reference):
        shown = reference if (not unit or re.search(r"[A-Za-z%]", reference)) else f"{reference} {unit}"
        sentences.append(f"The lab's normal range is {shown}.")
        comparison = fact("comparison").upper()
        if comparison == "LOW":
            sentences.append("Your result is below this range.")
        elif comparison == "HIGH":
            sentences.append("Your result is above this range.")
        elif comparison == "NORMAL":
            sentences.append("Your result is within this range.")
    elif reference:
        sentences.append(f"The lab's expected result is {reference}.")
    return " ".join(sentences)


def join_sections(one_liner: str, sections: Mapping[str, Any]) -> str:
    """Legacy ``explanation`` text: the one-liner, then one labelled line per section."""
    lines = [one_liner] if one_liner else []
    for key in SECTION_KEYS:
        value = sections[key]
        if key in LIST_SECTION_KEYS:
            if value:
                lines.append(f"{EXPLANATION_LABELS[key]}:")
                lines.extend(f"- {item}" for item in value)
        elif value:
            lines.append(f"{EXPLANATION_LABELS[key]}: {value}")
    return "\n".join(lines)
