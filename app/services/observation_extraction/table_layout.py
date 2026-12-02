"""Coordinate-aware laboratory table extraction (FR-EXT-01, FR-EXT-04, FR-EXT-05).

Generalises the working logic of ``scripts/reextract_coordinate_observations.py``
(result cells anchor rows; wrapped labels and offset ranges are gathered around
the anchor by coordinates) without fixed page geometry (BR-SR-14):

* table headers are detected per page from their wording, so column
  boundaries come from the header row plus the whitespace "river" between
  columns in the table body;
* every threshold is relative to the median text height, so PDF points
  (digital pages) and pixels (OCR pages) use the same code;
* rows are anchored on Result-column cells; wrapped test-name lines attach to
  the row they continue, and unit / reference cells printed on a different
  baseline (e.g. a reference range in another font half a line below the
  result) attach to the nearest row;
* section headings inside the table become ``section_path``; certification
  blocks, end-of-report markers and page footers end the table.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from statistics import median
from typing import Any

NAME = "NAME"
RESULT = "RESULT"
UNIT = "UNIT"
REFERENCE = "REFERENCE"
METHOD = "METHOD"
OTHER = "OTHER"

# Text that closes a results table: sign-off blocks, end markers, page footers.
_END_MARKERS = (
    re.compile(r"end\s*of\s*(the\s*)?report", re.I),
    re.compile(r"verified\s*&?\s*(and\s*)?certified", re.I),
    re.compile(r"authori[sz]ed\s*signatory", re.I),
    re.compile(r"consultant\s*pathologist", re.I),
    re.compile(r"^\s*page\s*\d+\s*of\s*\d+\s*$", re.I),
)

_CONNECTOR_END = re.compile(r"(?:[,/&+\-]|\b(?:and|of|with|by|in|for|to|the))\s*$", re.I)


@dataclass
class Token:
    text: str
    x0: float
    y0: float
    x1: float
    y1: float
    bold: bool = False
    confidence: float | None = None
    line_number: int | None = None
    size: float | None = None

    @property
    def ymid(self) -> float:
        return (self.y0 + self.y1) / 2

    @property
    def height(self) -> float:
        return self.y1 - self.y0


@dataclass
class Phrase:
    tokens: list[Token]

    @property
    def text(self) -> str:
        return " ".join(t.text for t in self.tokens).strip()

    @property
    def x0(self) -> float:
        return min(t.x0 for t in self.tokens)

    @property
    def x1(self) -> float:
        return max(t.x1 for t in self.tokens)

    @property
    def y0(self) -> float:
        return min(t.y0 for t in self.tokens)

    @property
    def y1(self) -> float:
        return max(t.y1 for t in self.tokens)

    @property
    def bold(self) -> bool:
        return all(t.bold for t in self.tokens)

    @property
    def mixed_bold(self) -> bool:
        """A bold label followed by a regular value ("Ref. by NONE")."""
        return any(t.bold for t in self.tokens) and not self.bold


@dataclass
class Line:
    tokens: list[Token]
    phrases: list[Phrase] = field(default_factory=list)
    cells: dict[str, list[Phrase]] = field(default_factory=dict)
    spanning: bool = False

    @property
    def y0(self) -> float:
        return min(t.y0 for t in self.tokens)

    @property
    def y1(self) -> float:
        return max(t.y1 for t in self.tokens)

    @property
    def ymid(self) -> float:
        return (self.y0 + self.y1) / 2

    @property
    def text(self) -> str:
        return " ".join(p.text for p in self.phrases).strip()

    def cell_text(self, kind: str) -> str:
        return " ".join(p.text for p in self.cells.get(kind, [])).strip()

    def cell_size(self, kind: str) -> float | None:
        sizes = [t.size for p in self.cells.get(kind, []) for t in p.tokens if t.size]
        return median(sizes) if sizes else None


@dataclass
class Column:
    kind: str
    x0: float
    x1: float
    header_text: str


@dataclass
class RawRow:
    """One table row before normalisation: strings exactly as printed."""

    name: str
    result: str
    unit: str | None
    reference_range: str | None
    method_column: str | None
    section_path: list[str]
    page_number: int
    boxes: dict[str, list[float] | None]
    confidence: float | None
    line_numbers: list[int]
    flag: str | None = None


@dataclass
class PageTables:
    rows: list[RawRow]
    warnings: list[str]
    header_found: bool
    department: str | None
    section_stack: list[tuple[tuple[float, int], str]]


# ---------------------------------------------------------------------------
# Token construction
# ---------------------------------------------------------------------------

def _is_bold_span(span: dict[str, Any]) -> bool:
    font = str(span.get("font") or "")
    flags = int(span.get("flags") or 0)
    return "bold" in font.casefold() or bool(flags & 16)


def tokens_from_layout(layout: dict[str, Any]) -> list[Token]:
    """Tokens from a digital page layout (``layout/page_NNN.json`` shape)."""
    spans = [
        s for s in layout.get("spans", [])
        if isinstance(s.get("bbox"), list) and len(s["bbox"]) == 4
    ]
    tokens: list[Token] = []
    for word in layout.get("words", []):
        bbox = word.get("bbox")
        text = str(word.get("text") or "").strip()
        if not text or not bbox or len(bbox) != 4:
            continue
        x0, y0, x1, y1 = (float(v) for v in bbox)
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        bold, size = False, None
        for span in spans:
            sx0, sy0, sx1, sy1 = span["bbox"]
            if sx0 - 0.5 <= cx <= sx1 + 0.5 and sy0 - 0.5 <= cy <= sy1 + 0.5:
                bold = _is_bold_span(span)
                size = float(span["font_size"]) if span.get("font_size") else None
                break
        tokens.append(Token(text, x0, y0, x1, y1, bold=bold, size=size))
    return tokens


def polygon_to_bbox(box: Any) -> list[float] | None:
    if not box:
        return None
    if len(box) == 4 and all(isinstance(v, (int, float)) for v in box):
        return [float(min(box[0], box[2])), float(min(box[1], box[3])),
                float(max(box[0], box[2])), float(max(box[1], box[3]))]
    points = [p for p in box if isinstance(p, (list, tuple)) and len(p) >= 2]
    if not points:
        return None
    xs = [float(p[0]) for p in points]
    ys = [float(p[1]) for p in points]
    return [min(xs), min(ys), max(xs), max(ys)]


# OCR drops spaces: "FastingBloodGlucose", "TotalWBCCount". Split only at
# lower->Upper-lower and lower->UPPER-run boundaries and before the last capital of an
# UPPER run followed by lowercase; "pH", "HbA1c", "IgG", "mg/dL" are unaffected.
_OCR_CAMEL = re.compile(r"(?<=[a-z])(?=[A-Z][a-z])|(?<=[a-z])(?=[A-Z]{2,})|(?<=[A-Z])(?=[A-Z][a-z]{2,})")

# Disclaimer / watermark text printed across a table; never a heading or a row.
_NOISE = re.compile(r"not\s*for\s*clinical\s*use|for\s*(?:testing|training)\s*(?:purposes\s*)?only|test\s*data\s*only", re.I)


_FULLWIDTH = {0xFF08: "(", 0xFF09: ")", 0xFF1A: ":", 0xFF0C: ",", 0xFF0F: "/"}


def tokens_from_ocr_lines(lines: list[dict[str, Any]]) -> list[Token]:
    """Tokens from OCR lines (each OCR line is one token with a polygon box)."""
    tokens: list[Token] = []
    for index, line in enumerate(lines, start=1):
        text = str(line.get("text") or "").strip().translate(_FULLWIDTH)
        bbox = polygon_to_bbox(line.get("bounding_box"))
        if not text or not bbox:
            continue
        confidence = line.get("confidence")
        tokens.append(Token(
            text, *bbox,
            confidence=float(confidence) if isinstance(confidence, (int, float)) else None,
            line_number=line.get("line_number") or index,
        ))
    return tokens


def restore_ocr_word_spacing(text: str) -> str:
    """OCR often drops spaces ("FastingBloodGlucose"); split lower->Upper-lower joins only."""
    return _OCR_CAMEL.sub(" ", text)


# ---------------------------------------------------------------------------
# Geometry helpers
# ---------------------------------------------------------------------------

def _median_height(tokens: list[Token]) -> float:
    heights = [t.height for t in tokens if t.height > 0]
    return median(heights) if heights else 10.0


def _group_lines(tokens: list[Token], h: float) -> list[Line]:
    tolerance = 0.45 * h
    lines: list[Line] = []
    for token in sorted(tokens, key=lambda t: (t.ymid, t.x0)):
        if lines:
            current = lines[-1]
            centre = sum(t.ymid for t in current.tokens) / len(current.tokens)
            if abs(token.ymid - centre) <= tolerance:
                current.tokens.append(token)
                continue
        lines.append(Line(tokens=[token]))
    gap_limit = 0.9 * h
    for line in lines:
        line.tokens.sort(key=lambda t: t.x0)
        phrases: list[Phrase] = []
        for token in line.tokens:
            if phrases and token.x0 - phrases[-1].x1 <= gap_limit:
                phrases[-1].tokens.append(token)
            else:
                phrases.append(Phrase([token]))
        line.phrases = phrases
    return lines


def _letters(text: str) -> str:
    return re.sub(r"[^a-z]", "", text.casefold())


def classify_header_cell(text: str) -> str | None:
    words = text.split()
    if not words or len(words) > 7:
        return None
    t = _letters(text)
    if not t:
        return None
    if re.search(r"ref|range|interval|normal|biological|expected", t):
        return REFERENCE
    if t.startswith("unit"):
        return UNIT
    if re.search(r"result|observed|value|observation|finding", t):
        return RESULT
    if t.startswith("method"):
        return METHOD
    if re.search(r"test|investigation|parameter|examination|analyte|description|name", t):
        return NAME
    return OTHER


def _header_columns(line: Line) -> list[Column] | None:
    columns = []
    for phrase in line.phrases:
        kind = classify_header_cell(phrase.text)
        if kind is None:
            return None
        columns.append(Column(kind, phrase.x0, phrase.x1, phrase.text))
    kinds = [c.kind for c in columns]
    if NAME not in kinds or RESULT not in kinds:
        return None
    if UNIT not in kinds and REFERENCE not in kinds:
        return None
    if kinds.count(RESULT) > 1 or kinds.count(NAME) > 1 or kinds[0] != NAME:
        return None
    return columns


# FR-EXT-12: the lab's own "(H)" / "(L)" printed before a value; kept as the flag, never in the value.
_FLAG_TOKEN = re.compile(r"^\(\s*([HL])\s*\)$")
# A "Specimen / Collected On" sub-block and date-stamped lines without a result are not rows or headings.
_SPECIMEN_BLOCK = re.compile(r"^\s*(?:specimen|sample)(?:\s+type)?\s+(?:collected|received|drawn)\b", re.I)
_DATE = re.compile(r"\b\d{1,2}[/.-]\d{1,2}[/.-]\d{2,4}\b")
_DEPARTMENT_TITLE = re.compile(r"^[A-Z][A-Z &/-]*\bREPORT$")
_NUMBER_TOKEN = re.compile(r"^(?:[<>]=?)?[-+]?\d[\d,]*(?:\.\d+)?$")


def default_is_department(text: str) -> bool:
    """An all-capitals heading ending in REPORT ("BIOCHEMISTRY REPORT") titles a department."""
    return bool(_DEPARTMENT_TITLE.match(" ".join(text.split())))


def split_value_unit(result: str) -> tuple[str, str | None]:
    """'5.4 million/cu mm' -> ('5.4', 'million/cu mm') for tables without a Unit column;
    non-numeric results ('1-2/HPF', 'PALE YELLOW') are left whole (BR-SR-11)."""
    tokens = result.split()
    if len(tokens) < 2 or not _NUMBER_TOKEN.match(tokens[0]):
        return result, None
    rest = tokens[1:]
    if len(rest) > 3 or not re.search(r"[A-Za-z%/" + chr(0x00B5) + "]", " ".join(rest)):
        return result, None
    return tokens[0], " ".join(rest)


def _is_end_marker(text: str) -> bool:
    return any(p.search(text) for p in _END_MARKERS)


def _river_boundaries(columns: list[Column], body: list[Line]) -> list[float]:
    """Boundary between adjacent columns: centre of the widest x-interval, between
    the two header cells, that the fewest body phrases cross (the whitespace river).
    Banner-like phrases wider than half the table do not vote."""
    table_width = max(1.0, columns[-1].x1 - columns[0].x0)
    phrases = [
        p for line in body for p in line.phrases
        if (p.x1 - p.x0) <= table_width / 2
    ]
    boundaries = []
    for left, right in zip(columns, columns[1:]):
        lo, hi = left.x1, right.x0
        if hi - lo < 1.0:
            boundaries.append((left.x1 + right.x0) / 2)
            continue
        steps = 200
        xs = [lo + (hi - lo) * i / steps for i in range(steps + 1)]
        counts = [sum(1 for p in phrases if p.x0 < x < p.x1) for x in xs]
        fewest = min(counts)
        best_width, best_centre = -1.0, (lo + hi) / 2
        i = 0
        while i < len(xs):
            if counts[i] != fewest:
                i += 1
                continue
            j = i
            while j + 1 < len(xs) and counts[j + 1] == fewest:
                j += 1
            if xs[j] - xs[i] > best_width:
                best_width, best_centre = xs[j] - xs[i], (xs[i] + xs[j]) / 2
            i = j + 1
        boundaries.append(best_centre)
    return boundaries


def _split_at_boundaries(phrase: Phrase, boundaries: list[float], min_gap: float) -> list[Phrase]:
    """Two cells merged into one phrase because their gap was small: split where a
    column boundary falls in a gap of at least ``min_gap``."""
    pieces, current = [], [phrase.tokens[0]]
    for left, right in zip(phrase.tokens, phrase.tokens[1:]):
        if any(left.x1 <= b <= right.x0 for b in boundaries) and right.x0 - left.x1 >= min_gap:
            pieces.append(Phrase(current))
            current = []
        current.append(right)
    pieces.append(Phrase(current))
    return pieces


def _assign_cells(line: Line, columns: list[Column], boundaries: list[float], h: float = 10.0) -> None:
    line.cells = {}
    for phrase in line.phrases:
        crossed = sum(1 for b in boundaries if phrase.x0 < b < phrase.x1)
        pieces = _split_at_boundaries(phrase, boundaries, 0.5 * h) if crossed else [phrase]
        if any(sum(1 for b in boundaries if piece.x0 < b < piece.x1) >= 2 for piece in pieces):
            line.spanning = True
        for piece in pieces:
            index = sum(1 for b in boundaries if piece.x0 >= b)
            line.cells.setdefault(columns[index].kind, []).append(piece)


def _unbalanced(text: str) -> bool:
    return text.count("(") > text.count(")") or text.count("[") > text.count("]")


def _looks_incomplete(text: str) -> bool:
    return _unbalanced(text) or bool(_CONNECTOR_END.search(text))


def _starts_as_continuation(text: str) -> bool:
    stripped = text.lstrip()
    return bool(stripped) and (stripped[0] in "([/&,-" or stripped[0].islower())


def _bbox(phrases: list[Phrase]) -> list[float] | None:
    if not phrases:
        return None
    return [round(min(p.x0 for p in phrases), 2), round(min(p.y0 for p in phrases), 2),
            round(max(p.x1 for p in phrases), 2), round(max(p.y1 for p in phrases), 2)]


@dataclass
class _Block:
    anchor: Line
    name_lines: list[Line]
    section_path: list[str]
    extra: dict[str, list[tuple[float, Phrase]]] = field(default_factory=dict)
    result_lines: list[Line] = field(default_factory=list)
    method_lines: list[Line] = field(default_factory=list)
    flag: str | None = None

    @property
    def top(self) -> float:
        return min(line.y0 for line in [self.anchor, *self.name_lines])

    @property
    def bottom(self) -> float:
        return max(line.y1 for line in [self.anchor, *self.name_lines])

    def name_text(self) -> str:
        ordered = sorted([self.anchor, *self.name_lines], key=lambda line: line.ymid)
        return " ".join(line.cell_text(NAME) for line in ordered if line.cell_text(NAME)).strip()

    def last_name_line(self) -> Line:
        named = [line for line in [self.anchor, *self.name_lines] if line.cell_text(NAME)]
        return max(named or [self.anchor], key=lambda line: line.ymid)


def _heading_level(phrase_list: list[Phrase], h: float) -> tuple[float, int]:
    x0 = min(p.x0 for p in phrase_list)
    bold = all(p.bold for p in phrase_list)
    return (round(x0 / max(h, 1.0)), 0 if bold else 1)


def _push_heading(stack: list[tuple[tuple[float, int], str]], level: tuple[float, int], text: str) -> None:
    while stack and stack[-1][0] >= level:
        stack.pop()
    stack.append((level, text))


def _continues_result(line: Line, block: _Block, h: float) -> bool:
    """A result-only line wrapping a text result of the row above (digital pages only)."""
    if any(t.confidence is not None for t in line.tokens) or line.cells.keys() - {RESULT}:
        return False
    last = (block.result_lines or [block.anchor])[-1]
    first_result = block.anchor.cell_text(RESULT).split()
    if not first_result or _NUMBER_TOKEN.match(first_result[0]):
        return False
    phrase, above = line.cells[RESULT][0], last.cells.get(RESULT, [None])[0]
    return above is not None and abs(phrase.x0 - above.x0) <= h and line.y0 - last.y1 <= 1.0 * h


def _is_method_line(line: Line, block: _Block) -> bool:
    """A non-bold NAME-column line printed in a smaller font under a row is that row's method."""
    size, anchor_size = line.cell_size(NAME), block.anchor.cell_size(NAME)
    if size is None or anchor_size is None or line.y0 < block.anchor.y0:
        return False
    return size <= 0.9 * anchor_size and not any(p.bold for p in line.cells.get(NAME, []))


def _chained_block(blocks: list[_Block], kind: str, phrase: Phrase, h: float) -> _Block | None:
    """A multi-line reference interval: the line directly under a row's last attached line."""
    for block in reversed(blocks):
        attached = [p for _, p in block.extra.get(kind, [])]
        if not attached:
            continue
        last = max(attached, key=lambda p: p.y1)
        if -0.5 * h <= phrase.y0 - last.y1 <= 0.2 * h and abs(phrase.x0 - last.x0) <= h:
            return block
    return None


# ---------------------------------------------------------------------------
# Page parsing
# ---------------------------------------------------------------------------

def parse_page_tables(
    tokens: list[Token],
    page_number: int,
    *,
    previous_department: str | None = None,
    previous_stack: list[tuple[tuple[float, int], str]] | None = None,
    is_department=None,
) -> PageTables:
    warnings: list[str] = []
    if not tokens:
        return PageTables([], warnings, False, previous_department, previous_stack or [])
    is_department = is_department or default_is_department

    h = _median_height(tokens)
    flags = [t for t in tokens if _FLAG_TOKEN.match(t.text)]
    tokens = [t for t in tokens if not _FLAG_TOKEN.match(t.text)]
    lines = _group_lines(tokens, h)

    header_indexes = [i for i, line in enumerate(lines) if _header_columns(line)]
    if not header_indexes:
        return PageTables([], warnings, False, previous_department, previous_stack or [])

    rows: list[RawRow] = []
    department = previous_department
    stack = list(previous_stack or [])

    for position, header_index in enumerate(header_indexes):
        header = lines[header_index]
        columns = _header_columns(header) or []
        next_header = header_indexes[position + 1] if position + 1 < len(header_indexes) else len(lines)

        # Department / section title printed just above the column header.
        table_department = None
        title_index = None
        if header_index > 0:
            above = lines[header_index - 1]
            if (header.y0 - above.y1) <= 5 * h and len(above.phrases) == 1 and ":" not in above.text \
                    and not above.phrases[0].mixed_bold:
                table_department = above.text
                title_index = header_index - 1

        body: list[Line] = []
        for line in lines[header_index + 1:next_header]:
            if _is_end_marker(line.text):
                break
            body.append(line)
        # The next table's title line belongs to the next table, not this body.
        if position + 1 < len(header_indexes) and body:
            following = lines[next_header]
            last = body[-1]
            if (following.y0 - last.y1) <= 5 * h and len(last.phrases) == 1 and ":" not in last.text:
                body = body[:-1]

        boundaries = _river_boundaries(columns, body)
        for line in body:
            _assign_cells(line, columns, boundaries, h)
        has_unit_column = any(c.kind == UNIT for c in columns)

        first_content = next((line for line in body if not line.spanning), None)
        starts_with_row = first_content is not None and bool(first_content.cell_text(RESULT))
        if table_department is not None:
            if table_department != department or not starts_with_row:
                stack = []
            department = table_department
        elif not starts_with_row:
            stack = []

        blocks: list[_Block] = []
        orphans: list[tuple[str, Phrase]] = []
        pending_prefix: list[Line] = []
        last_heading_line: Line | None = None

        def section_path() -> list[str]:
            path = [department] if department else []
            return path + [text for _, text in stack]

        for line in body:
            if line.spanning or _NOISE.search(line.text):
                continue
            result_text = line.cell_text(RESULT)
            name_text = line.cell_text(NAME)
            if _SPECIMEN_BLOCK.match(line.text) or (not result_text and _DATE.search(line.text)):
                continue
            previous_block = blocks[-1] if blocks else None
            if (result_text and not name_text and previous_block is not None and not pending_prefix
                    and last_heading_line is None and _continues_result(line, previous_block, h)):
                previous_block.result_lines.append(line)
                continue
            if result_text:
                prefix = pending_prefix
                pending_prefix = []
                if not name_text and not prefix and last_heading_line is not None:
                    # Name printed above a vertically centred result.
                    if line.y0 - last_heading_line.y1 <= 0.9 * h and stack:
                        stack.pop()
                        prefix = [last_heading_line]
                blocks.append(_Block(anchor=line, name_lines=list(prefix), section_path=section_path()))
                last_heading_line = None
                for kind in (UNIT, REFERENCE, METHOD):
                    for phrase in line.cells.get(kind, []):
                        blocks[-1].extra.setdefault(kind, []).append((line.ymid, phrase))
                continue

            for kind in (UNIT, REFERENCE, METHOD):
                for phrase in line.cells.get(kind, []):
                    orphans.append((kind, phrase))
            if not name_text:
                continue
            if previous_block is not None and _is_method_line(line, previous_block):
                previous_block.method_lines.append(line)
                continue
            if is_department(name_text) and len(line.cells.get(NAME, [])) == 1:
                department, stack, pending_prefix, last_heading_line = name_text, [], [], None
                continue

            previous = blocks[-1] if blocks else None
            if previous is not None and not pending_prefix:
                last = previous.last_name_line()
                close = line.y0 - last.y1 <= 0.9 * h
                anchor_unnamed = not previous.anchor.cell_text(NAME) and len(previous.name_lines) == 0
                if close and (
                    _looks_incomplete(previous.name_text())
                    or _starts_as_continuation(name_text)
                    or anchor_unnamed
                ):
                    previous.name_lines.append(line)
                    continue
            if pending_prefix:
                if line.y0 - pending_prefix[-1].y1 <= 0.9 * h:
                    pending_prefix.append(line)
                    continue
                for stale in pending_prefix:
                    _push_heading(stack, _heading_level(stale.cells.get(NAME, []), h), stale.cell_text(NAME))
                pending_prefix = []
            if _looks_incomplete(name_text):
                pending_prefix = [line]
                continue
            _push_heading(stack, _heading_level(line.cells.get(NAME, []), h), name_text)
            last_heading_line = line

        # Unit / reference / method cells printed off the anchor baseline.
        window = 1.2 * h
        for kind, phrase in sorted(orphans, key=lambda item: item[1].y0):
            ymid = (phrase.y0 + phrase.y1) / 2
            candidates = [b for b in blocks if b.top - window <= ymid <= b.bottom + window]
            if not candidates:
                chained = _chained_block(blocks, kind, phrase, h)
                if chained is not None:
                    chained.extra.setdefault(kind, []).append((ymid, phrase))
                    continue
                warnings.append(
                    f"page {page_number}: {kind.lower()} text '{phrase.text}' could not be attached to a result row"
                )
                continue
            target = min(candidates, key=lambda b: abs(b.anchor.ymid - ymid))
            target.extra.setdefault(kind, []).append((ymid, phrase))

        for flag in flags:
            owner = min(blocks, key=lambda b: abs(b.anchor.ymid - flag.ymid), default=None)
            if owner is not None and abs(owner.anchor.ymid - flag.ymid) <= 0.6 * h:
                owner.flag = _FLAG_TOKEN.match(flag.text).group(1)
            else:
                warnings.append(f"page {page_number}: flag '{flag.text}' could not be attached to a result row")

        for block in blocks:
            # FR-EXT-12: leading '*' / '**' markers are not part of the printed name.
            name = re.sub(r"^\*+\s*", "", re.sub(r"\s+", " ", block.name_text()).strip())
            result_phrases = [p for line in [block.anchor, *block.result_lines] for p in line.cells.get(RESULT, [])]
            result = re.sub(r"\s+", " ", " ".join(p.text for p in result_phrases)).strip()
            if not name:
                warnings.append(
                    f"page {page_number}: result '{result}' has no test name and was not kept as an observation"
                )
                continue
            extras = {
                kind: [p for _, p in sorted(items, key=lambda item: (item[0], item[1].x0))]
                for kind, items in block.extra.items()
            }

            def joined(kind: str) -> str | None:
                text = re.sub(r"\s+", " ", " ".join(p.text for p in extras.get(kind, []))).strip()
                return text or None

            name_phrases = [p for line in [block.anchor, *block.name_lines] for p in line.cells.get(NAME, [])]
            all_tokens = [t for p in name_phrases + result_phrases for t in p.tokens]
            for kind in (UNIT, REFERENCE):
                all_tokens += [t for p in extras.get(kind, []) for t in p.tokens]
            confidences = [t.confidence for t in all_tokens if t.confidence is not None]
            line_numbers = sorted({t.line_number for t in all_tokens if t.line_number is not None})
            unit = joined(UNIT)
            if not has_unit_column and unit is None:
                result, unit = split_value_unit(result)
            method_text = joined(METHOD)
            method_lines = " ".join(line.cell_text(NAME) for line in block.method_lines).strip()
            if method_lines:
                method_text = f"{method_text}; {method_lines}" if method_text else method_lines
            rows.append(RawRow(
                name=name,
                result=result,
                unit=unit,
                reference_range=joined(REFERENCE),
                method_column=method_text,
                section_path=block.section_path,
                page_number=page_number,
                boxes={
                    "test_name": _bbox(name_phrases),
                    "result": _bbox(result_phrases),
                    "unit": _bbox(extras.get(UNIT, [])),
                    "reference_range": _bbox(extras.get(REFERENCE, [])),
                },
                confidence=round(min(confidences), 4) if confidences else None,
                line_numbers=line_numbers,
                flag=block.flag,
            ))

    return PageTables(rows, warnings, True, department, stack)
