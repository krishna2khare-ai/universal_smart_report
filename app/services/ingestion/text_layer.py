"""Text-layer usability check and repair for digital PDF pages (FR-EXT-11, BR-SR-14, BR-SR-15).

Some PDFs carry a text layer that cannot be read as printed: the font has no
ToUnicode map, so the extracted "characters" are glyph indices. When the glyph
order follows the standard TrueType order, every character is shifted by one
constant code-point offset ("Scan" reads "6FDQ"). This module:

1. scores a page's text layer by how many common laboratory-report label words
   it contains (and how much of it is control characters);
2. when the layer looks garbled, tries single constant code-point offsets and
   accepts one only when the decoded text passes the same label-word check;
3. otherwise reports the layer UNUSABLE so the caller sends the page to OCR.

Glyphs outside the offset's printable ASCII band (dashes, the micro sign) are
classified from the embedded TrueType outline (a mid-height bar is a dash, a
"u" with a descender is the micro sign); anything else becomes U+FFFD and is
counted, never guessed. Invisible text (white fill with no coloured background
under it) is dropped from the words: it is not part of the printed page.

Nothing here is keyed to a producer, laboratory or document (BR-SR-14).
"""
from __future__ import annotations

import re
import struct
from collections import Counter
from dataclasses import dataclass, field
from typing import Any

NATIVE = "NATIVE"
DECODED = "SHIFT_DECODED"
UNUSABLE = "UNUSABLE"

REPLACEMENT = chr(0xFFFD)
EN_DASH = chr(0x2013)
EM_DASH = chr(0x2014)
MICRO_SIGN = chr(0x00B5)

# Common words of laboratory reports and short English function words. The
# check needs only a handful of hits; it is not a spell checker.
LABEL_WORDS = frozenset("""
test tests result results unit units reference range ranges interval biological normal value values
name patient age sex gender male female date time report reported page sample specimen collected
collection received registered method calculated blood serum plasma urine count total profile
examination department laboratory lab doctor dr ref referred by investigation parameter observed
hemoglobin haemoglobin glucose cholesterol creatinine urea protein albumin bilirubin sodium potassium
chloride calcium thyroid hematology haematology biochemistry pathology clinical cells cell differential
platelet platelets neutrophils lymphocytes monocytes eosinophils basophils fasting negative positive nil
absent present clear yellow colour color appearance mg dl ml mmol cu mm hpf iu
the and or of in to for with is are not no on at end verified certified signature id
""".split())

MIN_JUDGED_CHARACTERS = 30
GARBLED_CONTROL_RATIO = 0.05
GARBLED_MIN_WORDS = 12
GARBLED_MAX_HIT_RATE = 0.03
DECODED_MIN_HITS = 5
DECODED_MIN_HIT_RATE = 0.2
DECODED_MAX_CONTROL_RATIO = 0.02
MAX_OFFSET = 96

_PLAIN_WHITESPACE = {" ", "\n", "\t", "\r"}
_WORD = re.compile(r"[a-z]{2,}")


@dataclass
class TextQuality:
    control_ratio: float
    words: int
    hits: int

    @property
    def hit_rate(self) -> float:
        return self.hits / self.words if self.words else 0.0


def text_quality(text: str) -> TextQuality:
    characters = [c for c in text or "" if c not in _PLAIN_WHITESPACE]
    control = sum(1 for c in characters if ord(c) < 0x20 or c == REPLACEMENT)
    words = _WORD.findall((text or "").casefold())
    hits = sum(1 for word in words if word in LABEL_WORDS)
    return TextQuality(control / len(characters) if characters else 0.0, len(words), hits)


def looks_garbled(text: str) -> bool:
    """A layer with control characters or a page of words without one label word."""
    characters = [c for c in text or "" if c not in _PLAIN_WHITESPACE]
    if len(characters) < MIN_JUDGED_CHARACTERS:
        return False
    quality = text_quality(text)
    if quality.control_ratio >= GARBLED_CONTROL_RATIO:
        return True
    return quality.words >= GARBLED_MIN_WORDS and quality.hit_rate < GARBLED_MAX_HIT_RATE


def shift_character(character: str, offset: int) -> str | None:
    """The character ``offset`` code points away, when that lands on printable ASCII."""
    if character == "\n":
        return character
    code = ord(character) + offset
    return chr(code) if 0x20 <= code <= 0x7E else None


def shift_text(text: str, offset: int, extra: dict[str, str] | None = None) -> str:
    extra = extra or {}
    out = []
    for character in text:
        shifted = shift_character(character, offset)
        out.append(shifted if shifted is not None else extra.get(character, REPLACEMENT))
    return "".join(out)


def decoded_text_passes(text: str) -> bool:
    """The word/label verification an offset decode must pass."""
    quality = text_quality(text)
    return (
        quality.control_ratio <= DECODED_MAX_CONTROL_RATIO
        and quality.hits >= DECODED_MIN_HITS
        and quality.hit_rate >= DECODED_MIN_HIT_RATE
    )


def find_shift(text: str) -> int | None:
    """The single constant code-point offset that makes ``text`` readable, else None.

    The likeliest offsets (most frequent characters read as a space) are tried
    first; every offset up to MAX_OFFSET is tried before giving up."""
    characters = [c for c in text if c != "\n"]
    if not characters:
        return None
    likely = [0x20 - ord(c) for c, _ in Counter(characters).most_common(3)]
    ordered = list(dict.fromkeys([*likely, *range(-MAX_OFFSET, MAX_OFFSET + 1)]))
    best: tuple[int, int] | None = None
    for offset in ordered:
        if offset == 0:
            continue
        decoded = shift_text(text, offset)
        if decoded_text_passes(decoded):
            hits = text_quality(decoded).hits
            if best is None or hits > best[1]:
                best = (offset, hits)
            if offset in likely:
                break
    return best[0] if best else None


# ---------------------------------------------------------------------------
# Out-of-band glyphs: classify from the embedded TrueType outline
# ---------------------------------------------------------------------------

@dataclass
class GlyphBox:
    contours: int
    x0: int
    y0: int
    x1: int
    y1: int

    @property
    def width(self) -> int:
        return self.x1 - self.x0


class TrueTypeOutlines:
    """Glyph bounding boxes read from the 'head', 'loca' and 'glyf' tables."""

    def __init__(self, buffer: bytes):
        self.buffer = buffer
        count = struct.unpack(">H", buffer[4:6])[0]
        self.tables: dict[str, tuple[int, int]] = {}
        for index in range(count):
            tag, _, offset, length = struct.unpack(">4sIII", buffer[12 + 16 * index: 28 + 16 * index])
            self.tables[tag.decode("latin-1")] = (offset, length)
        head = self.tables["head"][0]
        self.units_per_em = struct.unpack(">H", buffer[head + 18: head + 20])[0]
        self.long_offsets = struct.unpack(">h", buffer[head + 50: head + 52])[0] == 1

    def glyph(self, glyph_id: int) -> GlyphBox | None:
        loca, loca_length = self.tables["loca"]
        width = 4 if self.long_offsets else 2
        if glyph_id < 0 or (glyph_id + 2) * width > loca_length:
            return None
        fmt = ">I" if self.long_offsets else ">H"
        scale = 1 if self.long_offsets else 2
        start = struct.unpack(fmt, self.buffer[loca + glyph_id * width: loca + (glyph_id + 1) * width])[0] * scale
        end = struct.unpack(fmt, self.buffer[loca + (glyph_id + 1) * width: loca + (glyph_id + 2) * width])[0] * scale
        if end <= start:
            return None
        glyf = self.tables["glyf"][0] + start
        contours, x0, y0, x1, y1 = struct.unpack(">hhhhh", self.buffer[glyf: glyf + 10])
        return GlyphBox(contours, x0, y0, x1, y1)


def classify_outline(box: GlyphBox | None, reference_u: GlyphBox | None, units_per_em: int) -> str | None:
    """A dash (bar at mid height) or the micro sign (the font's own 'u' with a descender); else None."""
    if box is None or box.contours < 1:
        return None
    em = float(units_per_em)
    height = box.y1 - box.y0
    if box.contours == 1 and height <= 0.12 * em and box.y0 >= 0.15 * em and box.y1 <= 0.65 * em \
            and box.width >= 0.2 * em:
        if box.width >= 0.85 * em:
            return EM_DASH
        return EN_DASH if box.width >= 0.42 * em else "-"
    if reference_u is not None and reference_u.y0 >= -0.05 * em and reference_u.width > 0:
        if (box.contours == reference_u.contours and box.y0 <= -0.12 * em
                and abs(box.y1 - reference_u.y1) <= 0.06 * em
                and abs(box.width - reference_u.width) <= 0.15 * reference_u.width):
            return MICRO_SIGN
    return None


def _font_outlines(document, page) -> dict[str, list[TrueTypeOutlines]]:
    """Identity-encoded embedded TrueType fonts of the page by base name (subset tag removed)."""
    fonts: dict[str, list[TrueTypeOutlines]] = {}
    for xref, extension, font_type, basefont, _name, encoding in page.get_fonts():
        if extension != "ttf" or font_type != "Type0" or not str(encoding).startswith("Identity"):
            continue
        try:
            buffer = document.extract_font(xref)[3]
            outlines = TrueTypeOutlines(buffer) if buffer else None
        except (ValueError, KeyError, struct.error, RuntimeError):
            outlines = None
        if outlines is not None:
            fonts.setdefault(str(basefont).split("+")[-1], []).append(outlines)
    return fonts


def out_of_band_glyphs(page, raw: dict[str, Any], offset: int) -> dict[str, str]:
    """Characters the offset cannot place, resolved from their glyph outlines where unambiguous."""
    wanted: dict[str, set[str]] = {}
    for span in _raw_spans(raw):
        for char in span.get("chars", []):
            character = char.get("c", "")
            if character and shift_character(character, offset) is None:
                wanted.setdefault(character, set()).add(str(span.get("font") or ""))
    if not wanted:
        return {}
    fonts = _font_outlines(page.parent, page)
    resolved: dict[str, str] = {}
    for character, font_names in wanted.items():
        answers = set()
        for font_name in font_names:
            for outlines in fonts.get(font_name, []):
                reference_code = ord("u") - offset
                try:
                    answers.add(classify_outline(
                        outlines.glyph(ord(character)),
                        outlines.glyph(reference_code) if reference_code >= 0 else None,
                        outlines.units_per_em,
                    ))
                except (struct.error, KeyError, IndexError):
                    answers.add(None)
        if len(answers) == 1 and None not in answers:
            resolved[character] = answers.pop()
    return resolved


# ---------------------------------------------------------------------------
# Invisible text
# ---------------------------------------------------------------------------

def _near_white(color: int | None) -> bool:
    if color is None:
        return False
    r, g, b = (color >> 16) & 0xFF, (color >> 8) & 0xFF, color & 0xFF
    return min(r, g, b) >= 0xF0


def _rect_overlaps(a, b) -> bool:
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def invisible_span_boxes(page, spans: list[dict[str, Any]]) -> list[list[float]]:
    """Boxes of white text that has no coloured fill or image beneath it (unreadable on paper)."""
    white = [span["bbox"] for span in spans if _near_white(span.get("color"))]
    if not white:
        return []
    backgrounds = []
    for drawing in page.get_drawings():
        fill = drawing.get("fill")
        if fill is not None and min(fill) < 0.94:
            backgrounds.append(tuple(drawing["rect"]))
    for image in page.get_image_info():
        backgrounds.append(tuple(image["bbox"]))
    return [list(box) for box in white if not any(_rect_overlaps(box, bg) for bg in backgrounds)]


def _inside(word: tuple, boxes: list[list[float]]) -> bool:
    cx, cy = (word[0] + word[2]) / 2, (word[1] + word[3]) / 2
    return any(b[0] - 0.5 <= cx <= b[2] + 0.5 and b[1] - 0.5 <= cy <= b[3] + 0.5 for b in boxes)


# ---------------------------------------------------------------------------
# Page-level entry point
# ---------------------------------------------------------------------------

@dataclass
class PageTextLayer:
    status: str
    text: str
    words: list[tuple] = field(default_factory=list)
    spans: list[dict[str, Any]] = field(default_factory=list)
    offset: int = 0
    undecoded_glyphs: int = 0
    hidden_words: int = 0
    warnings: list[str] = field(default_factory=list)

    @property
    def usable(self) -> bool:
        return self.status != UNUSABLE


def _raw_spans(raw: dict[str, Any]):
    for block in raw.get("blocks", []):
        for line in block.get("lines", []):
            yield from line.get("spans", [])


def _span_entries(raw: dict[str, Any], decode) -> list[dict[str, Any]]:
    spans = []
    for block_index, block in enumerate(raw.get("blocks", [])):
        for line_index, line in enumerate(block.get("lines", [])):
            for span_index, span in enumerate(line.get("spans", [])):
                if "chars" in span:
                    text = "".join(decode(c.get("c", "")) for c in span["chars"])
                else:
                    text = decode(span.get("text", ""))
                spans.append({
                    "text": text,
                    "bbox": [float(v) for v in span.get("bbox", [])],
                    "font": span.get("font"),
                    "size": float(span.get("size", 0)),
                    "flags": int(span.get("flags", 0)),
                    "color": span.get("color"),
                    "block_number": block_index,
                    "line_number": line_index,
                    "span_number": span_index,
                })
    return spans


def _words_from_chars(raw: dict[str, Any], decode, hidden: list[list[float]]) -> list[tuple]:
    """get_text('words')-shaped tuples rebuilt from decoded characters.

    MuPDF splits words on any code point <= 0x20, so on a shifted layer it cuts
    words at digits and punctuation; words are rebuilt here from the decoded
    characters, split on decoded whitespace."""
    words: list[tuple] = []
    for block_index, block in enumerate(raw.get("blocks", [])):
        for line_index, line in enumerate(block.get("lines", [])):
            current: list[tuple[str, list[float]]] = []
            number = 0

            def flush() -> None:
                nonlocal current, number
                if current:
                    text = "".join(c for c, _ in current)
                    boxes = [b for _, b in current]
                    words.append((
                        min(b[0] for b in boxes), min(b[1] for b in boxes),
                        max(b[2] for b in boxes), max(b[3] for b in boxes),
                        text, block_index, line_index, number,
                    ))
                    number += 1
                current = []

            for span in line.get("spans", []):
                for char in span.get("chars", []):
                    character = decode(char.get("c", ""))
                    box = [float(v) for v in char.get("bbox", (0, 0, 0, 0))]
                    if character.isspace() or _inside((*box,), hidden):
                        flush()
                        continue
                    current.append((character, box))
            flush()
    words.sort(key=lambda w: (round(w[1], 1), w[0]))
    return words


def read_text_layer(page) -> PageTextLayer:
    """Decide how a digital page's text may be used and return its visible words.

    NATIVE: text as extracted. SHIFT_DECODED: one constant code-point offset made
    the layer readable (verified by label words). UNUSABLE: garbled and not
    decodable; the caller must OCR the page."""
    import pymupdf

    native_text = page.get_text("text") or ""
    if not looks_garbled(native_text):
        page_dict = page.get_text("dict", sort=True)
        spans = [s for s in _span_entries(page_dict, lambda t: t) if s["text"].strip()]
        hidden = invisible_span_boxes(page, spans)
        all_words = page.get_text("words", sort=True)
        words = [w for w in all_words if not _inside(w, hidden)]
        layer = PageTextLayer(NATIVE, native_text, words, [s for s in spans if s["bbox"] not in hidden])
        layer.hidden_words = len(all_words) - len(words)
        return layer

    offset = find_shift(native_text)
    if offset is None:
        return PageTextLayer(UNUSABLE, native_text, warnings=[
            "text layer is unusable (garbled; no single code-point offset makes it readable); page sent to OCR"
        ])

    raw = page.get_text("rawdict", sort=True, flags=pymupdf.TEXTFLAGS_RAWDICT & ~pymupdf.TEXT_PRESERVE_IMAGES)
    extra = out_of_band_glyphs(page, raw, offset)

    def decode(text: str) -> str:
        return shift_text(text, offset, extra)

    spans = [s for s in _span_entries(raw, decode) if s["text"].strip()]
    hidden = invisible_span_boxes(page, spans)
    words = _words_from_chars(raw, decode, hidden)
    text = shift_text(native_text, offset, extra)
    undecoded = sum(w[4].count(REPLACEMENT) for w in words)
    layer = PageTextLayer(
        DECODED, text, words, [s for s in spans if s["bbox"] not in hidden], offset, undecoded,
    )
    layer.warnings.append(
        f"text layer was garbled (constant code-point shift); decoded with offset {offset:+d} and verified by label words"
    )
    if undecoded:
        layer.warnings.append(
            f"{undecoded} glyph(s) could not be decoded and are shown as U+FFFD; verify against the source"
        )
    return layer
