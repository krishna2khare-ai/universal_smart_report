"""Patient and report header fields from page coordinates (FR-EXT-06).

Label-driven and layout-independent (BR-SR-14): a label is a known phrase
followed by a colon; its value is the text after the colon up to the next
label on the same visual line. Works on PDF words and on OCR lines (OCR often
glues "Label:value" into one token, which is split at the colon first).
A field that is not printed is None - never inferred.
"""
from __future__ import annotations

import re
from typing import Any

from app.schemas.smart_report import PATIENT_METADATA_KEYS
from app.services.observation_extraction.table_layout import (
    Token,
    _group_lines,
    _header_columns,
    _median_height,
)

# (field, label variants). Longest folded label wins at a given position.
_LABELS: list[tuple[str, tuple[str, ...]]] = [
    ("patient_name", ("patient name", "name of patient", "patient", "name", "pt name")),
    ("age_sex", ("age / gender", "age / sex", "age & sex", "age and sex", "age & gender", "sex / age", "gender / age")),
    ("age", ("age",)),
    ("sex", ("gender", "sex")),
    ("patient_id", ("patient id", "pid no", "pid", "uhid", "mrn", "mr no", "patient no", "registration no", "reg no")),
    ("referred_by", ("ref by", "referred by", "ref doctor", "referring doctor", "ref dr", "referred doctor", "referral")),
    ("client_name", ("client name", "client")),
    ("registered_datetime", ("registered date", "registered on", "registration date", "reg date", "registered")),
    ("collected_datetime", (
        "sample collected date", "sample collected on", "sample collected", "sample collection date",
        "collected on", "collection date", "collected date", "collected",
    )),
    ("reported_datetime", (
        "certified date / time", "certified date", "reported on", "report date", "reported date",
        "reported", "approved on", "authenticated on", "released on", "date",
    )),
    ("laboratory_name", ("laboratory name", "lab name", "laboratory")),
]

_LAB_WORDS = re.compile(
    r"\b(laborator(?:y|ies)|diagnostics?|labs?|hospital|clinic|healthcare|health care|imaging)\b", re.I
)
_DATE = re.compile(r"\d{1,2}\s*[/\-.]\s*(?:\d{1,2}|[A-Za-z]{3,9})\s*[/\-.]\s*\d{2,4}")
_AGE = re.compile(
    r"(\d{1,3}(?:\.\d+)?)\s*(years?|yrs?|yr|y|months?|mths?|mos?|days?|d|weeks?|wks?)?\b", re.I
)
_SEX = re.compile(r"(?<![a-z])(male|female|other|transgender|m|f)(?![a-z])", re.I)


def _fold(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.casefold())


def _label_index() -> list[tuple[str, str]]:
    pairs = [(field, _fold(label)) for field, labels in _LABELS for label in labels]
    return sorted(pairs, key=lambda pair: len(pair[1]), reverse=True)


_LABEL_INDEX = _label_index()


def _split_glued(tokens: list[Token]) -> list[Token]:
    """'Patient:TEST' -> 'Patient:' + 'TEST' (OCR glues label and value)."""
    out: list[Token] = []
    for token in tokens:
        head, sep, tail = token.text.partition(":")
        if sep and head and tail and not re.fullmatch(r"\d{1,2}", head):
            width = token.x1 - token.x0
            cut = token.x0 + width * (len(head) + 1) / max(len(token.text), 1)
            out.append(Token(head + ":", token.x0, token.y0, cut, token.y1))
            out.append(Token(tail, cut, token.y0, token.x1, token.y1))
        else:
            out.append(token)
    return out


def _cell_gap(left: Token, right: Token) -> bool:
    """True when the horizontal gap between two tokens is column-sized, not word spacing."""
    height = max(left.y1 - left.y0, right.y1 - right.y0, 1.0)
    return (right.x0 - left.x1) >= max(6.0, 1.0 * height)


def _label_hits(tokens: list[Token]) -> list[tuple[str, int, int]]:
    """(field, first_token, index_after_colon) for every 'label :' on a line."""
    folds = [_fold(t.text) for t in tokens]
    hits = []
    i = 0
    while i < len(tokens):
        if not folds[i]:
            i += 1
            continue
        matched = None
        for field, key in _LABEL_INDEX:
            accumulated, j = "", i
            while j < len(tokens) and len(accumulated) < len(key):
                accumulated += folds[j]
                j += 1
                if not key.startswith(accumulated):
                    break
            if accumulated != key:
                continue
            # A label must be followed by a colon (attached or as the next token) ...
            if tokens[j - 1].text.rstrip().endswith(":"):
                matched = (field, i, j)
            elif j < len(tokens) and tokens[j].text.strip().startswith(":"):
                matched = (field, i, j + 1 if tokens[j].text.strip() == ":" else j)
            # ... or, in colon-less header grids (label cell | value cell), start its own cell
            # (line start or a column-sized gap before it) and then either be followed by a
            # column-sized gap (any label) or be a distinctive multi-word label such as
            # "Reg. No." / "Age / Sex" / "Ref. by", whose value may follow at word spacing.
            # Single generic words ("Name") need the gap, so table headers like
            # "Test Name - specimen" are never read as a patient-name label.
            elif j < len(tokens) and (i == 0 or _cell_gap(tokens[i - 1], tokens[i])) and (
                _cell_gap(tokens[j - 1], tokens[j]) or (j - i) >= 2
            ):
                matched = (field, i, j)
            if matched:
                break
        if matched:
            hits.append(matched)
            i = matched[2]
        else:
            i += 1
    return hits


def _clean(value: str) -> str | None:
    value = re.sub(r"\s+", " ", value).strip().lstrip(":").strip()
    return value or None


def _parse_age_sex(text: str | None) -> tuple[str | None, str | None, str | None]:
    if not text:
        return None, None, None
    age = unit = sex = None
    match = _AGE.search(text)
    if match:
        age, unit = match.group(1), match.group(2)
    sex_match = _SEX.search(_AGE.sub(" ", text) if match else text)
    if sex_match:
        sex = sex_match.group(1)
    return age, unit, sex


def _table_top(lines) -> float | None:
    for line in lines:
        if _header_columns(line):
            return line.y0
    return None


def extract_header_fields(pages_tokens: list[list[Token]]) -> dict[str, Any]:
    """Return the amendment C patient block (all keys present, None when not printed)."""
    raw: dict[str, str | None] = {}
    lab_name: str | None = None
    for page_index, tokens in enumerate(pages_tokens):
        if not tokens:
            continue
        h = _median_height(tokens)
        lines = _group_lines(tokens, h)
        top = _table_top(lines)
        first_label_y = None
        for line in lines:
            if top is not None and line.y0 >= top:
                break
            line_tokens = _split_glued(sorted(line.tokens, key=lambda t: t.x0))
            hits = _label_hits(line_tokens)
            if hits and first_label_y is None:
                first_label_y = line.y0
            for position, (field, _start, value_start) in enumerate(hits):
                end = hits[position + 1][1] if position + 1 < len(hits) else len(line_tokens)
                value = _clean(" ".join(t.text for t in line_tokens[value_start:end]))
                if field not in raw or raw[field] is None:
                    raw[field] = value
        if page_index == 0 and first_label_y is not None:
            for line in lines:
                if line.y1 > first_label_y:
                    break
                text = " ".join(t.text for t in sorted(line.tokens, key=lambda t: t.x0)).strip()
                if lab_name is None and _LAB_WORDS.search(text) and ":" not in text:
                    lab_name = text

    age, age_unit, sex = _parse_age_sex(raw.get("age_sex"))
    if age is None:
        age, age_unit, _ = _parse_age_sex(raw.get("age"))
    if sex is None and raw.get("sex"):
        sex = raw["sex"]

    patient_id = raw.get("patient_id")
    secondary_id = None
    if patient_id and " / " in patient_id:
        patient_id, secondary_id = (part.strip() or None for part in patient_id.split(" / ", 1))

    reported = raw.get("reported_datetime")
    date_match = _DATE.search(reported or "")

    block = {key: None for key in PATIENT_METADATA_KEYS}
    block.update({
        "patient_name": raw.get("patient_name"),
        "patient_id": patient_id,
        "age": age,
        "age_unit": age_unit,
        "sex": sex,
        "report_date": date_match.group(0) if date_match else None,
        "registered_datetime": raw.get("registered_datetime"),
        "collected_datetime": raw.get("collected_datetime"),
        "reported_datetime": reported,
        "referred_by": raw.get("referred_by"),
        "laboratory_name": raw.get("laboratory_name") or lab_name,
    })
    block["secondary_id_as_printed"] = secondary_id
    block["client_name"] = raw.get("client_name")
    return block
