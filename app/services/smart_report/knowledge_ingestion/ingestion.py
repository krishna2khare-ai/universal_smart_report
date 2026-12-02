from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from typing import Any

ALLOWED_POLICIES = {"SHORT_EXCERPT", "FULL_TEXT_ALLOWED", "INTERNAL_LICENSED"}
NON_CONTENT_POLICIES = {"LINK_ONLY", "METADATA_ONLY"}


@dataclass
class PreparedChunk:
    chunk_index: int
    section_title: str | None
    content: str
    content_hash: str
    token_count_estimate: int
    metadata: dict[str, Any]


def normalise_text(value: str) -> str:
    value = value.replace("\x00", " ")
    value = value.replace("\r\n", "\n").replace("\r", "\n")
    value = re.sub(r"[ \t]+", " ", value)
    value = re.sub(r"\n{3,}", "\n\n", value)
    return value.strip()


def split_sections(content: str) -> list[tuple[str | None, str]]:
    """Split on Markdown headings while preserving the heading as metadata."""
    sections: list[tuple[str | None, list[str]]] = []
    current_title: str | None = None
    current_lines: list[str] = []
    for line in normalise_text(content).splitlines():
        match = re.match(r"^\s{0,3}#{1,6}\s+(.+?)\s*#*\s*$", line)
        if match:
            if current_lines:
                sections.append((current_title, current_lines))
            current_title = match.group(1).strip()
            current_lines = []
        else:
            current_lines.append(line)
    if current_lines:
        sections.append((current_title, current_lines))
    return [(title, "\n".join(lines).strip()) for title, lines in sections if "\n".join(lines).strip()]


def prepare_chunks(content: str, max_chars: int = 1800, overlap_chars: int = 180) -> list[PreparedChunk]:
    if max_chars < 300 or overlap_chars < 0 or overlap_chars >= max_chars:
        raise ValueError("Use max_chars >= 300 and 0 <= overlap_chars < max_chars.")
    prepared: list[PreparedChunk] = []
    for section_title, section_text in split_sections(content):
        paragraphs = re.split(r"\n\s*\n", section_text)
        current = ""
        pieces: list[str] = []
        for paragraph in paragraphs:
            paragraph = paragraph.strip()
            if not paragraph:
                continue
            if len(paragraph) > max_chars:
                if current:
                    pieces.append(current)
                    current = ""
                start = 0
                while start < len(paragraph):
                    end = min(len(paragraph), start + max_chars)
                    pieces.append(paragraph[start:end].strip())
                    if end == len(paragraph):
                        break
                    start = max(start + 1, end - overlap_chars)
                continue
            candidate = f"{current}\n\n{paragraph}".strip() if current else paragraph
            if len(candidate) <= max_chars:
                current = candidate
            else:
                pieces.append(current)
                current = paragraph
        if current:
            pieces.append(current)
        for piece in pieces:
            digest = hashlib.sha256(piece.encode("utf-8")).hexdigest()
            prepared.append(PreparedChunk(
                chunk_index=len(prepared),
                section_title=section_title,
                content=piece,
                content_hash=digest,
                token_count_estimate=max(1, len(piece.split())),
                metadata={"chunking": "section_paragraph_v1"},
            ))
    return prepared


def validate_content_permission(policy: str, content_use_allowed: bool, content: str | None) -> None:
    if policy not in ALLOWED_POLICIES | NON_CONTENT_POLICIES:
        raise ValueError(f"Unsupported content-use policy: {policy}")
    if policy in NON_CONTENT_POLICIES and content:
        raise ValueError(
            f"{policy} sources may store metadata and links only; do not supply document content."
        )
    if content and (not content_use_allowed or policy not in ALLOWED_POLICIES):
        raise ValueError(
            "Reusable text requires explicit content-use permission and an allowed policy."
        )
    if content_use_allowed and policy not in ALLOWED_POLICIES:
        raise ValueError("The selected policy does not permit reusable content.")
