"""Coordinate-aware extraction of report metadata from digital laboratory PDFs.

The extractor uses PDF word positions to associate header labels with values.
It preserves raw text and page provenance, does not infer blank fields, and
leaves scanned pages pending OCR.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pymupdf

from app.schemas.smart_report import PATIENT_METADATA_KEYS
from app.services.ingestion.text_layer import PageTextLayer, read_text_layer
from app.services.observation_extraction.table_layout import tokens_from_layout
from app.services.patient_metadata.header_fields import extract_header_fields


def _field(value: str | None, pages: list[int] | None = None) -> dict[str, Any]:
    value = value.strip() if isinstance(value, str) else value
    return {
        "value": value or None,
        "status": "EXTRACTED" if value else "NOT_FOUND",
        "source_pages": pages or [],
    }


def _normalise_words(page, layer: PageTextLayer | None = None) -> list[dict[str, Any]]:
    layer = layer or read_text_layer(page)
    words = []
    for item in layer.words:
        x0, y0, x1, y1, text = item[:5]
        words.append({
            "text": str(text),
            "x0": float(x0), "y0": float(y0),
            "x1": float(x1), "y1": float(y1),
            "ymid": (float(y0) + float(y1)) / 2,
        })
    return words


def _row_words(words: list[dict[str, Any]], y: float, tolerance: float = 3.0):
    return sorted(
        [w for w in words if abs(w["ymid"] - y) <= tolerance],
        key=lambda w: w["x0"],
    )


def _find_label(words: list[dict[str, Any]], label_words: tuple[str, ...],
                y_min: float = 90, y_max: float = 205):
    """Find a label sequence on one visual row and return its row and bounds."""
    candidates = [w for w in words if y_min <= w["ymid"] <= y_max]
    for word in candidates:
        if word["text"].casefold().rstrip(":") != label_words[0].casefold():
            continue
        row = _row_words(words, word["ymid"])
        try:
            start = next(i for i, item in enumerate(row)
                         if item is word or (
                             item["text"] == word["text"]
                             and abs(item["x0"] - word["x0"]) < 0.1
                         ))
        except StopIteration:
            continue
        matched = [word]
        cursor = start + 1
        for expected in label_words[1:]:
            while cursor < len(row) and row[cursor]["text"].casefold().rstrip(":") != expected.casefold():
                # Labels may contain spaces but should not jump across columns.
                if row[cursor]["x0"] - matched[-1]["x1"] > 18:
                    break
                cursor += 1
            if cursor >= len(row) or row[cursor]["text"].casefold().rstrip(":") != expected.casefold():
                break
            matched.append(row[cursor])
            cursor += 1
        if len(matched) == len(label_words):
            return row, min(w["x0"] for w in matched), max(w["x1"] for w in matched), word["ymid"]
    return None


def _value_after_label(words, label_words, *, y_min=90, y_max=205,
                       next_column_x=1_000, tolerance=3.0,
                       preserve_separators=False):
    found = _find_label(words, label_words, y_min, y_max)
    if not found:
        return None
    _, _, label_right, y = found
    row = _row_words(words, y, tolerance)
    # Ignore punctuation colon and only collect words in the label's own column.
    values = [
        w["text"] for w in row
        if w["x0"] > label_right + 1
        and w["x0"] < next_column_x
        and w["text"] != ":"
        and (preserve_separators or w["text"] not in {"/", "|"})
    ]
    return " ".join(values).strip() or None


def _page_certification(page, page_number: int, layer: PageTextLayer | None = None) -> dict[str, Any] | None:
    layer = layer or read_text_layer(page)
    if not layer.usable:
        return None
    words = _normalise_words(page, layer)
    text = layer.text
    if not any(token in text.casefold() for token in ("certified", "pathologist", "verified")):
        return None

    cert_datetime = _value_after_label(
        words, ("certified", "date/time"), y_min=100, y_max=210,
        next_column_x=610,
    )

    # Certifier and designation usually appear in the footer. Use explicit
    # source phrases, not nearby dates or patient/header fields.
    lines = [re.sub(r"\s+", " ", line).strip() for line in text.splitlines()]
    certifier = None
    designation = None
    for i, line in enumerate(lines):
        if re.search(r"verified\s*&?\s*certified\s+by", line, re.I):
            if i + 1 < len(lines):
                certifier = lines[i + 1]
            if i + 2 < len(lines):
                designation = lines[i + 2]
            break

    return {
        "page_number": page_number,
        "certification_datetime": cert_datetime,
        "certifier": certifier,
        "designation": designation,
        "status": "EXTRACTED" if any((cert_datetime, certifier, designation))
                  else "PENDING_REVIEW",
    }


def extract_document_metadata(pdf_path: str | Path, document_id: str) -> dict[str, Any]:
    pdf_path = Path(pdf_path)
    doc = pymupdf.open(pdf_path)
    page_texts: list[tuple[int, str]] = []
    page_words: dict[int, list[dict[str, Any]]] = {}
    page_status = []
    scanned_pages = []

    layers: dict[int, PageTextLayer] = {}
    try:
        for i, page in enumerate(doc):
            number = i + 1
            # FR-EXT-11: header fields come from the decoded layer; an unusable layer is OCR's job.
            layer = layers[number] = read_text_layer(page)
            text = layer.text if layer.usable else ""
            words = _normalise_words(page, layer)
            readable = len("".join(text.split())) >= 30  # same rule as page_processor.has_text_layer
            page_status.append({
                "page_number": number,
                "text_character_count": len(text.strip()),
                "text_extraction_status": "TEXT_EXTRACTED" if readable else "OCR_REQUIRED",
            })
            if readable:
                page_texts.append((number, text))
                page_words[number] = words
            else:
                scanned_pages.append(number)

        # Label-driven header fields (FR-EXT-06): any layout, page 1 first,
        # later pages only fill fields page 1 does not print.
        header = extract_header_fields([
            tokens_from_layout({"words": [
                {"text": w["text"], "bbox": [w["x0"], w["y0"], w["x1"], w["y1"]]}
                for w in page_words[number]
            ]})
            for number in sorted(page_words)
        ])
        patient_name = header.get("patient_name")
        age_value = (
            " ".join(part for part in (header.get("age"), header.get("age_unit")) if part) or None
        )
        gender_value = header.get("sex")
        age_gender = " / ".join(part for part in (age_value, gender_value) if part) or None
        pid = header.get("patient_id")
        if pid and header.get("secondary_id_as_printed"):
            pid = f"{pid} / {header['secondary_id_as_printed']}"
        registered = header.get("registered_datetime")
        collected = header.get("collected_datetime")
        ref_by = header.get("referred_by")
        client = header.get("client_name")

        certifications = []
        for number, page in enumerate(doc, start=1):
            cert = _page_certification(page, number, layers.get(number))
            if cert:
                certifications.append(cert)
    finally:
        doc.close()

    status = "PENDING_OCR" if scanned_pages and not page_texts else (
        "EXTRACTED_WITH_REVIEW" if any((patient_name, age_gender, pid, registered, collected))
        else "PENDING_REVIEW"
    )

    return {
        "schema_version": "1.1",
        "document_id": document_id,
        "source_file": pdf_path.name,
        "extracted_at_utc": datetime.now(timezone.utc).isoformat(),
        "extraction_status": status,
        "patient": {
            "name": _field(patient_name, [1] if patient_name else []),
            "age_as_printed": _field(age_value, [1] if age_value else []),
            "gender": _field(gender_value, [1] if gender_value else []),
            "age_gender_as_printed": _field(age_gender, [1] if age_gender else []),
            "pid_no": _field(pid, [1] if pid else []),
            # Amendment C contract keys: plain values, None when not printed.
            **{key: header.get(key) for key in PATIENT_METADATA_KEYS},
            "secondary_id_as_printed": header.get("secondary_id_as_printed"),
            "client_name": header.get("client_name"),
        },
        "report": {
            "registered_datetime_as_printed": _field(registered, [1] if registered else []),
            "sample_collected_datetime_as_printed": _field(collected, [1] if collected else []),
            "referring_provider": _field(ref_by, [1] if ref_by else []),
            "client_name": _field(client, [1] if client else []),
            "certifications_by_page": certifications,
        },
        "pages": page_status,
        "ocr_required_pages": scanned_pages,
        "source_text": [{"page_number": n, "text": t} for n, t in page_texts],
        "review_note": (
            "Values are extracted from source coordinates/text and require verification. "
            "Missing values are not inferred; scanned pages require OCR."
        ),
    }
