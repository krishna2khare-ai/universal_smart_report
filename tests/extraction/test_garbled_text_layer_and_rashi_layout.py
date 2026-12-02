"""FR-EXT-11 (garbled text layer) and FR-EXT-12 (Rashi-style layout), fictional data only."""
from __future__ import annotations

from app.services.ingestion import text_layer
from app.services.ingestion.text_layer import (
    EN_DASH, MICRO_SIGN, GlyphBox, classify_outline, find_shift, looks_garbled, shift_text,
)
from app.services.observation_extraction.parser import build_observation
from app.services.observation_extraction.table_layout import Token, parse_page_tables, split_value_unit

PLAIN = ("Scan to view report Name SYNTHETIC PATIENT 07 Age / Sex 40 Year(s) / Male Test Parameter Result(s) "
         "Biological Reference Interval BIOCHEMISTRY REPORT FASTING BLOOD SUGAR 92.0 mg/dl 70 - 110 mg/dl "
         "Glucose Oxidase method Page 1 of 1")


def _shifted(text: str, offset: int) -> str:
    return "".join(chr(ord(c) - offset) for c in text)


def test_shifted_layer_is_detected_and_decoded_by_one_offset():
    garbled = _shifted(PLAIN, 29)
    assert looks_garbled(garbled)
    assert not looks_garbled(PLAIN)
    offset = find_shift(garbled)
    assert offset == 29
    assert shift_text(garbled, offset) == PLAIN


def test_scrambled_glyph_order_is_garbled_but_not_decodable_so_ocr_is_needed():
    """Subset fonts that renumber glyphs scramble letters (no constant offset): must go to OCR."""
    letters = "abcdefghijklmnopqrstuvwxyz"
    scrambled = dict(zip(letters + letters.upper(), "qwertyuiopasdfghjklzxcvbnm" + "QWERTYUIOPASDFGHJKLZXCVBNM"))
    garbled = "".join(scrambled.get(c, c) for c in PLAIN)
    assert looks_garbled(garbled)
    assert find_shift(garbled) is None


def test_out_of_band_glyphs_are_classified_from_outlines_or_left_unknown():
    em = 2048
    u = GlyphBox(1, 177, -31, 1111, 1117)
    assert classify_outline(GlyphBox(1, 153, 572, 1149, 732), u, em) == EN_DASH
    assert classify_outline(GlyphBox(1, 153, 561, 777, 742), u, em) == "-"
    assert classify_outline(GlyphBox(1, 190, -412, 1124, 1117), u, em) == MICRO_SIGN
    assert classify_outline(GlyphBox(2, 100, 0, 1200, 1400), u, em) is None
    assert shift_text("\x97", 29) == text_layer.REPLACEMENT


def _tok(text, x0, y0, size=10.0, bold=False, width=None):
    return Token(text, x0, y0, x0 + (width or 6.0 * len(text)), y0 + 13.5, bold=bold, size=size)


def _rashi_page() -> list[Token]:
    t = [
        _tok("Test", 68, 165, 8, True), _tok("Parameter", 95, 165, 8, True),
        _tok("Result(s)", 235, 165, 8, True), _tok("Biological", 382, 165, 8, True),
        _tok("Reference", 432, 165, 8, True), _tok("Interval", 482, 165, 8, True),
        _tok("BIOCHEMISTRY", 47, 184, bold=True), _tok("REPORT", 130, 184, bold=True),
        _tok("Specimen", 61, 202, 8, True), _tok("Collected", 159, 202, 8, True), _tok("On", 200, 202, 8, True),
        _tok("Serum", 61, 216, 8), _tok("01/02/2030", 159, 216, 8), _tok("09:15", 205, 216, 8, width=18),
        _tok("LIPID", 32, 242, bold=True), _tok("PROFILE", 70, 242, bold=True),
        _tok("*CHOLESTEROL", 32, 258), _tok("TOTAL", 112, 258),
        _tok("188.00", 226, 258), _tok("mg/dl", 266, 258),
        _tok("Desirable:", 369, 258), _tok("<", 432, 258), _tok("200", 442, 258), _tok("mg/dL", 465, 258),
        _tok("Borderline", 369, 270), _tok("High:", 432, 270), _tok("200", 465, 270),
        _tok("-", 487, 270), _tok("239", 495, 270), _tok("mg/dL", 517, 270, width=28),
        _tok("Enzymatic", 38, 288, 8), _tok("method", 90, 288, 8),
        _tok("**HDL", 32, 304), _tok("CHOLESTEROL", 70, 304),
        _tok("(H)", 208, 302, bold=True, width=19), _tok("71.00", 226, 304), _tok("mg/dl", 260, 304),
        _tok(">40", 369, 304), _tok("mg/dl", 392, 304),
        _tok("Direct", 38, 322, 8), _tok("method", 70, 322, 8),
        _tok("*RATIO", 32, 338), _tok("2.65", 226, 338), _tok("Upto", 369, 338), _tok("5", 400, 338),
    ]
    return t


def test_rashi_layout_rows_flags_methods_and_multiline_ranges():
    parsed = parse_page_tables(_rashi_page(), 1)
    rows = {row.name: row for row in parsed.rows}
    assert list(rows) == ["CHOLESTEROL TOTAL", "HDL CHOLESTEROL", "RATIO"]  # '*' stripped, specimen block skipped
    chol, hdl, ratio = rows["CHOLESTEROL TOTAL"], rows["HDL CHOLESTEROL"], rows["RATIO"]
    assert (chol.result, chol.unit) == ("188.00", "mg/dl")
    assert chol.reference_range == "Desirable: < 200 mg/dL Borderline High: 200 - 239 mg/dL"
    assert chol.method_column == "Enzymatic method"
    assert (hdl.result, hdl.unit, hdl.flag) == ("71.00", "mg/dl", "H")
    assert hdl.method_column == "Direct method"
    assert (ratio.result, ratio.unit, ratio.flag) == ("2.65", None, None)
    assert chol.section_path == ["BIOCHEMISTRY REPORT", "LIPID PROFILE"]
    observation = build_observation(hdl, "PYMUPDF_COORDINATES")
    assert observation["lab_flag"] == "H" and observation["result"] == "71.00"


def test_value_unit_split_never_coerces_qualitative_results():
    assert split_value_unit("5.4 million/cu mm") == ("5.4", "million/cu mm")
    assert split_value_unit("1-2/HPF") == ("1-2/HPF", None)
    assert split_value_unit("PALE YELLOW") == ("PALE YELLOW", None)
    assert split_value_unit("00") == ("00", None)
