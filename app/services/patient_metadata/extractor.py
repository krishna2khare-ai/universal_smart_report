
import re
from collections import defaultdict
from typing import Any


def _normalise(value: str) -> str:
    return re.sub(r"\s+", " ", value).strip()


def _group_layout_words(layout: dict[str, Any]) -> list[dict]:
    """Reconstruct lines from coordinate-aware PDF words."""

    groups = defaultdict(list)

    for word in layout.get("words", []):
        key = (
            word.get("block_number"),
            word.get("line_number"),
        )
        groups[key].append(word)

    lines = []

    for words in groups.values():
        words.sort(key=lambda item: item.get("word_number", 0))

        text = _normalise(" ".join(w["text"] for w in words))

        if not text:
            continue

        boxes = [w.get("bbox") for w in words if w.get("bbox")]

        bbox = None
        if boxes:
            bbox = [
                min(b[0] for b in boxes),
                min(b[1] for b in boxes),
                max(b[2] for b in boxes),
                max(b[3] for b in boxes),
            ]

        lines.append({
            "text": text,
            "bbox": bbox,
        })

    return lines


def _extract_field(lines, pattern, page_number):
    for line in lines:
        text = line["text"]
        match = re.search(pattern, text, re.IGNORECASE)

        if match:
            value = _normalise(match.group(1))

            if value:
                return {
                    "value": value,
                    "source_text": text,
                    "source_page": page_number,
                    "bounding_box": line.get("bbox"),
                    "confidence": line.get("confidence"),
                }

    return None


def _field_value(field):
    return field["value"] if field else None


def extract_patient_metadata(
    unified_extraction: dict,
    layout_pages: dict[int, dict] | None = None,
) -> dict:
    """
    Extract patient metadata from unified extraction and page layouts.

    layout_pages format:
        {1: page_001_layout_json, 2: page_002_layout_json}
    """

    layout_pages = layout_pages or {}

    pages = unified_extraction.get("pages", [])

    if not pages:
        raise ValueError("No pages found in unified extraction.")

    page_records = []

    for page in pages:
        page_number = page.get("page_number")

        if not page_number:
            continue

        layout = layout_pages.get(page_number, {})

        # Prefer coordinate-aware layout when available.
        if layout.get("words"):
            lines = _group_layout_words(layout)
        else:
            lines = []

            for item in page.get("lines", []):
                lines.append({
                    "text": _normalise(item.get("text", "")),
                    "bbox": item.get("bounding_box"),
                    "confidence": item.get("confidence"),
                })

            if not lines and page.get("text"):
                lines = [
                    {
                        "text": _normalise(line),
                        "bbox": None,
                        "confidence": None,
                    }
                    for line in page["text"].splitlines()
                    if line.strip()
                ]

        page_records.append({
            "page_number": page_number,
            "lines": lines,
        })

    # Extract candidate values from each page.
    candidates = defaultdict(list)

    patterns = {
        "patient_name": (
            r"\bName\s*[:：]\s*(.+?)"
            r"(?=\s+(?:Age\s*/\s*(?:Gender|Sex)|"
            r"Registered\s+Date|PID\s+No\.?|$))"
        ),
        "age_gender": (
            r"\bAge\s*/\s*(?:Gender|Sex)\s*:?\s*"
            r"(\d{1,3}\s*(?:Years?|Yrs?|Months?|Days?)?"
            r"\s*/\s*(?:Male|Female|M|F))\b"
        ),
        "patient_id": (
            r"\bPID\s*No\.?\s*:?\s*(.+?)"
            r"(?=\s+(?:Ref\s+By|Client\s+Name|$))"
        ),
        "registered_date": (
            r"\bRegistered\s+Date\s*:?\s*"
            r"(\d{1,2}[/-]\d{1,2}[/-]\d{2,4}"
            r"(?:\s+\d{1,2}:\d{2}\s*(?:am|pm)?)?)"
        ),
        "sample_collected_date": (
            r"\bSample\s+Collected\s+Date\s*:?\s*"
            r"(\d{1,2}[/-]\d{1,2}[/-]\d{2,4}"
            r"(?:\s+\d{1,2}:\d{2}\s*(?:am|pm)?)?)"
        ),
        "certified_date_time": (
            r"\bCertified\s+Date\s*/?\s*Time\s*:?\s*"
            r"(\d{1,2}[/-]\d{1,2}[/-]\d{2,4}"
            r"(?:\s+\d{1,2}:\d{2}\s*(?:am|pm)?)?)"
        ),
    }

    for page in page_records:
        page_number = page["page_number"]
        lines = page["lines"]

        # Header fields can share a visual line.
        combined_text = page.get("text", "") or "\n".join(
            line["text"] for line in lines
        )

        # Preserve line-level provenance by finding the matching line.
        for field_name, pattern in patterns.items():
            match = re.search(pattern, combined_text, re.IGNORECASE)

            if not match:
                continue

            matched_value = _normalise(match.group(1))

            source_line = next(
                (
                    line for line in lines
                    if re.search(pattern, line["text"], re.IGNORECASE)
                ),
                None,
            )

            # When labels and values are in separate layout columns,
            # retain the combined text as evidence if no single line matches.
            candidates[field_name].append({
                "value": matched_value,
                "source_text": (
                    source_line["text"]
                    if source_line
                    else matched_value
                ),
                "source_page": page_number,
                "bounding_box": (
                    source_line.get("bbox")
                    if source_line
                    else None
                ),
                "confidence": (
                    source_line.get("confidence")
                    if source_line
                    else None
                ),
            })

    # Resolve repeated headers conservatively.
    resolved = {}
    conflicts = {}

    for field_name, values in candidates.items():
        unique_values = {}

        for item in values:
            key = _normalise(item["value"]).casefold()
            unique_values.setdefault(key, item)

        if len(unique_values) == 1:
            resolved[field_name] = next(iter(unique_values.values()))
        else:
            conflicts[field_name] = list(unique_values.values())

    name = _field_value(resolved.get("patient_name"))
    age_gender = _field_value(resolved.get("age_gender"))

    age = None
    age_unit = None
    sex = None

    if age_gender:
        match = re.match(
            r"(\d{1,3})\s*(Years?|Yrs?|Months?|Days?)?"
            r"\s*/\s*(Male|Female|M|F)",
            age_gender,
            re.IGNORECASE,
        )

        if match:
            age = int(match.group(1))
            age_unit = match.group(2) or None

            sex_text = match.group(3).casefold()
            sex = (
                "Male" if sex_text in ("male", "m")
                else "Female"
            )

    # Keep source date strings unchanged.
    metadata = {
        "patient_name": name,
        "age": age,
        "age_unit": age_unit,
        "sex": sex,
        "patient_id": _field_value(resolved.get("patient_id")),
        "registered_date": _field_value(
            resolved.get("registered_date")
        ),
        "sample_collected_date": _field_value(
            resolved.get("sample_collected_date")
        ),
        "certified_date_time": _field_value(
            resolved.get("certified_date_time")
        ),
        "field_provenance": resolved,
        "field_conflicts": conflicts,
        "review_status": (
            "PENDING_REVIEW"
            if resolved or conflicts
            else "METADATA_NOT_FOUND"
        ),
    }

    return metadata
