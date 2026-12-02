from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Iterable

LIST_ITEM_RE = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+")
HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")


def clean_spacing(text: str) -> str:
    """Conservative typography cleanup; does not paraphrase or remove content."""
    text = text.replace("\u00a0", " ")
    # Remove extraction spaces before punctuation and inside paired punctuation.
    text = re.sub(r"[ \t]+([,.;:!?])", r"\1", text)
    text = re.sub(r"([([{])[ \t]+", r"\1", text)
    text = re.sub(r"[ \t]+([)\]}])", r"\1", text)
    # Repair spaces around apostrophes in common possessive/contraction forms.
    text = re.sub(r"([A-Za-z0-9])[ \t]+(['’])([A-Za-z])", r"\1\2\3", text)
    text = re.sub(r"([,.;:!?])([A-Za-z])", r"\1 \2", text)
    # Apply abbreviation repair last so punctuation spacing does not undo it.
    text = re.sub(r"(?<![A-Za-z])U\.\s*S\.", "U.S.", text)
    text = re.sub(r"[ \t]+", " ", text)
    return text.strip()


def is_list_block(block: str) -> bool:
    lines = [line for line in block.splitlines() if line.strip()]
    return bool(lines) and all(
        LIST_ITEM_RE.match(line) or line.startswith(("  ", "\t"))
        for line in lines
    ) and any(LIST_ITEM_RE.match(line) for line in lines)


def split_into_blocks(section_body: str) -> list[str]:
    """Split on blank lines, retaining each contiguous list block as one unit."""
    raw_blocks = re.split(r"\n\s*\n", section_body.strip())
    return [b.strip() for b in raw_blocks if b.strip()]


def word_count(text: str) -> int:
    """Count whitespace-separated tokens consistently with output validation."""
    return len(text.split())


def split_oversized_paragraph(block: str, max_words: int) -> list[str]:
    """Split long prose by sentences; never silently discard a fragment."""
    sentences = re.split(r"(?<=[.!?])\s+(?=[A-Z0-9(\"'])", block.strip())
    if len(sentences) == 1:
        # No safe sentence boundary: preserve the full block rather than truncate.
        return [block]
    result, current = [], []
    for sentence in sentences:
        candidate = " ".join(current + [sentence]).strip()
        if current and word_count(candidate) > max_words:
            result.append(" ".join(current).strip())
            current = [sentence]
        else:
            current.append(sentence)
    if current:
        result.append(" ".join(current).strip())
    return result


def split_oversized_list(block: str, max_words: int) -> list[str]:
    """Split only between complete list items; preserve each item's text."""
    lines = block.splitlines()
    groups: list[str] = []
    current: list[str] = []
    for line in lines:
        # A new bullet starts a new item; indented continuation lines stay attached.
        if LIST_ITEM_RE.match(line) and current:
            groups.append("\n".join(current).strip())
            current = [line]
        else:
            current.append(line)
    if current:
        groups.append("\n".join(current).strip())

    pieces: list[str] = []
    current_items: list[str] = []
    for item in groups:
        candidate = "\n\n".join(current_items + [item]).strip()
        if current_items and word_count(candidate) > max_words:
            pieces.append("\n\n".join(current_items).strip())
            current_items = [item]
        else:
            current_items.append(item)
    if current_items:
        pieces.append("\n\n".join(current_items).strip())
    return pieces or [block]


def parse_sections(markdown: str) -> list[tuple[str, str]]:
    """Return ordered (heading, body) sections; retain preamble if present."""
    sections: list[tuple[str, str]] = []
    current_heading = "Overview"
    current_lines: list[str] = []
    saw_heading = False

    for line in markdown.splitlines():
        match = HEADING_RE.match(line.strip())
        if match:
            if current_lines or not saw_heading:
                body = "\n".join(current_lines).strip()
                if body:
                    sections.append((current_heading, body))
            current_heading = match.group(2).strip()
            current_lines = []
            saw_heading = True
        else:
            current_lines.append(line)

    body = "\n".join(current_lines).strip()
    if body:
        sections.append((current_heading, body))
    return sections


def chunk_document(document: dict, target_words: int = 450,
                   max_words: int = 650, overlap_words: int = 60) -> list[dict]:
    if target_words < 1 or max_words < target_words or overlap_words < 0:
        raise ValueError("Require target_words >= 1, max_words >= target_words, overlap_words >= 0")

    content = document.get("content")
    if not isinstance(content, str) or not content.strip():
        return []

    chunks: list[dict] = []
    for section_index, (heading, body) in enumerate(parse_sections(content)):
        if heading.strip().lower() == "references":
            continue

        blocks: list[str] = []
        for block in split_into_blocks(body):
            if is_list_block(block) and word_count(block) > max_words:
                blocks.extend(split_oversized_list(block, max_words))
            elif not is_list_block(block) and word_count(block) > max_words:
                blocks.extend(split_oversized_paragraph(block, max_words))
            else:
                blocks.append(block)

        current: list[str] = []
        current_words = 0
        previous_tail = ""

        def emit():
            nonlocal current, current_words, previous_tail
            if not current:
                return
            body_text = "\n\n".join(current).strip()
            cleaned = clean_spacing(body_text)
            if cleaned:
                text = f"{heading}\n\n{cleaned}"
                chunks.append({
                    "source_key": document.get("source_key"),
                    "external_id": document.get("external_id"),
                    "title": document.get("title"),
                    "canonical_url": document.get("canonical_url"),
                    "section_title": heading,
                    "section_index": section_index,
                    "chunk_index": len(chunks),
                    "content": text,
                    "word_count": word_count(text),
                    "content_use_policy": document.get("content_use_policy"),
                    "content_use_allowed": document.get("content_use_allowed"),
                    "attribution_text": document.get("attribution_text"),
                    "metadata": {
                        "chunking_version": "1.2",
                        "list_preserving": True,
                        "source_section_preserved": True,
                    },
                })
            current = []
            current_words = 0
            previous_tail = ""

        for block in blocks:
            count = word_count(block)
            if current and current_words + count > target_words:
                emit()
            # Do not split a list block unless it exceeds max_words; oversized lists
            # have already been divided between complete bullet items above.
            current.append(block)
            current_words += count
            if current_words >= target_words:
                emit()
        emit()

    return chunks


def main() -> int:
    parser = argparse.ArgumentParser(description="Create section-aware, list-preserving chunks from crawler JSONL.")
    parser.add_argument("--input", required=True, help="V2 documents.jsonl")
    parser.add_argument("--output", required=True, help="Output chunks.jsonl")
    parser.add_argument("--include-title", action="append", default=[],
                        help="Exact document title to include; may be repeated. Omit to include all.")
    parser.add_argument("--target-words", type=int, default=450)
    parser.add_argument("--max-words", type=int, default=650)
    parser.add_argument("--overlap-words", type=int, default=60,
                        help="Reserved for future paragraph-boundary overlap; currently no overlap is added to avoid duplicating clinical statements.")
    args = parser.parse_args()

    input_path = Path(args.input)
    output_path = Path(args.output)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    docs = []
    with input_path.open("r", encoding="utf-8") as f:
        for line_no, line in enumerate(f, 1):
            if not line.strip():
                continue
            try:
                doc = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"Invalid JSON on line {line_no}: {exc}") from exc
            if args.include_title and doc.get("title") not in args.include_title:
                continue
            docs.append(doc)

    all_chunks = []
    for doc in docs:
        all_chunks.extend(chunk_document(doc, args.target_words, args.max_words, args.overlap_words))

    with output_path.open("w", encoding="utf-8") as f:
        for chunk in all_chunks:
            f.write(json.dumps(chunk, ensure_ascii=False) + "\n")

    print("SEMANTIC CHUNKING COMPLETED")
    print(f"Documents processed : {len(docs)}")
    print(f"Chunks generated    : {len(all_chunks)}")
    print(f"Output              : {output_path}")
    print("Database writes     : NONE")
    print("Original documents  : UNCHANGED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
