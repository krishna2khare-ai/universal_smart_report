"""FR-SYN-01..03: the committed synthetic corpus agrees with its answer keys and the spec's mix.

Every test here reads the committed PDFs under tests/fixtures/synthetic_lab_reports/
and fails when a PDF, its key or the manifest drift apart.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path

import fitz
import pytest

from scripts.synthetic import render_pack, render_s1
from scripts.synthetic.catalog import S1
from scripts.synthetic.generate_synthetic_lab_reports import SPECS, build_document, generate
from scripts.synthetic.oracle import MICRO_SIGN, fold, parse_number

PROJECT_ROOT = Path(__file__).resolve().parents[2]
FIXTURES = PROJECT_ROOT / "tests" / "fixtures" / "synthetic_lab_reports"
MANIFEST = json.loads((FIXTURES / "manifest.json").read_text(encoding="utf-8"))
DOCUMENTS = MANIFEST["documents"]
FOOTER_LINE = "SYNTHETIC TEST DOCUMENT - NOT FOR CLINICAL USE"
VALUE_TYPES = {"numeric", "qualitative", "range", "text"}
SPECIMENS = {"blood", "serum", "plasma", "urine", "stool", "other"}
PACK_FAMILIES = {"biochemistry", "lipid", "liver", "kidney", "thyroid", "serology", "urine"}


def _key(entry: dict) -> dict:
    return json.loads((FIXTURES / entry["answer_key"]).read_text(encoding="utf-8"))


def _pdf(entry: dict) -> fitz.Document:
    return fitz.open(FIXTURES / entry["pdf"])


def _ids(entries):
    return [entry["stem"] for entry in entries]


def _row_text(observation: dict) -> str:
    """Name, value, unit and range as the text layer reads them in drawing order."""
    parts = [observation["test_name"], observation["value"]]
    if observation["unit"] is not None:
        parts.append(observation["unit"])
    parts.append(observation["reference_range"])
    return fold(" ".join(parts))


def _assert_rows_in_text(pdf: fitz.Document, key: dict, pages: set[int]) -> None:
    for page_number in pages:
        text = fold(pdf[page_number - 1].get_text())
        for observation in key["observations"]:
            if observation["page"] == page_number:
                assert _row_text(observation) in text, (key["sample_key"], page_number, observation["test_name"])


# ---- manifest and corpus mix (FR-SYN-01) ----

def test_manifest_lists_twenty_documents_that_exist_with_matching_hashes():
    assert MANIFEST["document_count"] == 20
    assert len(DOCUMENTS) == 20
    assert len({entry["stem"] for entry in DOCUMENTS}) == 20
    for entry in DOCUMENTS:
        pdf_bytes = (FIXTURES / entry["pdf"]).read_bytes()
        assert hashlib.sha256(pdf_bytes).hexdigest() == entry["sha256"], entry["stem"]
        assert (FIXTURES / entry["answer_key"]).is_file(), entry["stem"]


def test_corpus_mix_meets_the_spec():
    layouts = [entry["layout"] for entry in DOCUMENTS]
    kinds = [entry["document_kind"] for entry in DOCUMENTS]
    assert layouts.count("S1") >= 10
    assert kinds.count("scanned") >= 3
    assert kinds.count("mixed") >= 1
    pack_families = {family for entry in DOCUMENTS if entry["layout"] == "PACK" for family in entry["test_families"]}
    assert PACK_FAMILIES <= pack_families
    all_families = {family for entry in DOCUMENTS for family in entry["test_families"]}
    assert PACK_FAMILIES | {"hematology"} <= all_families


# ---- each key against its PDF (FR-SYN-01, FR-SYN-03) ----

@pytest.mark.parametrize("entry", DOCUMENTS, ids=_ids(DOCUMENTS))
def test_key_counts_pages_and_hash_agree_with_the_pdf(entry):
    key = _key(entry)
    pdf_bytes = (FIXTURES / entry["pdf"]).read_bytes()
    pdf = fitz.open(stream=pdf_bytes, filetype="pdf")
    assert key["page_count"] == pdf.page_count == entry["page_count"]
    assert key["source_sha256_prefix"] == hashlib.sha256(pdf_bytes).hexdigest()[:12]
    assert key["observation_count"] == len(key["observations"]) == entry["observation_count"]
    assert sum(key["observations_per_page"].values()) == key["observation_count"]
    for page in range(1, pdf.page_count + 1):
        on_page = sum(1 for observation in key["observations"] if observation["page"] == page)
        assert key["observations_per_page"][str(page)] == on_page


@pytest.mark.parametrize("entry", DOCUMENTS, ids=_ids(DOCUMENTS))
def test_scanned_pages_have_no_text_layer_and_digital_pages_do(entry):
    key = _key(entry)
    pdf = _pdf(entry)
    for page, kind in zip(pdf, key["page_kinds"]):
        if kind == "scanned":
            assert page.get_text().strip() == "", (entry["stem"], page.number + 1)
            images = page.get_images()
            assert len(images) == 1
            image_rect = page.get_image_rects(images[0][0])[0]
            assert image_rect.get_area() >= 0.97 * page.rect.get_area()
        else:
            assert FOOTER_LINE in page.get_text(), (entry["stem"], page.number + 1)
            assert page.get_images() == []
    expected = {"digital": {"digital"}, "scanned": {"scanned"}, "mixed": {"digital", "scanned"}}
    assert set(key["page_kinds"]) == expected[entry["document_kind"]]


DIGITAL = [entry for entry in DOCUMENTS if "digital" in entry["page_kinds"]]


@pytest.mark.parametrize("entry", DIGITAL, ids=_ids(DIGITAL))
def test_digital_text_layer_prints_every_key_row_on_its_page(entry):
    """Name (wrapped lines joined), value, unit and range of every key row appear together on that page."""
    key = _key(entry)
    digital_pages = {page for page, kind in enumerate(key["page_kinds"], start=1) if kind == "digital"}
    _assert_rows_in_text(_pdf(entry), key, digital_pages)


SCANNED = [entry for entry in DOCUMENTS if "scanned" in entry["page_kinds"]]


@pytest.mark.parametrize("entry", SCANNED, ids=_ids(SCANNED))
def test_scanned_pages_keys_match_the_digital_page_they_were_rasterised_from(entry):
    """The scan has no text, so check its key against the pre-scan render of the same seeded document."""
    spec = next(spec for spec in SPECS if entry["stem"].startswith(f"SYN_{spec[0]:02d}_"))
    document = build_document(spec, MANIFEST["seed"])
    if document.layout == S1:
        digital = render_s1.render(document, MANIFEST["seed"])
    else:
        digital = render_pack.render(document)
    key = _key(entry)
    pdf = fitz.open(stream=digital, filetype="pdf")
    scanned_pages = {page for page, kind in enumerate(key["page_kinds"], start=1) if kind == "scanned"}
    _assert_rows_in_text(pdf, key, scanned_pages)


def _without_hashes(value):
    if isinstance(value, dict):
        return {k: _without_hashes(v) for k, v in value.items() if k not in ("sha256", "source_sha256_prefix")}
    if isinstance(value, list):
        return [_without_hashes(item) for item in value]
    return value


def test_generator_is_seeded_and_reproduces_the_committed_corpus(tmp_path):
    """Same seed, same corpus. Digital PDFs and every key are compared exactly. Scanned pages are compared by
    pixels (mean difference), because rasterising and JPEG coding may differ in the last bit across CPUs."""
    generate(tmp_path, MANIFEST["seed"])
    committed = sorted(path.name for path in FIXTURES.iterdir() if path.name.startswith("SYN_"))
    regenerated = sorted(path.name for path in tmp_path.iterdir() if path.name.startswith("SYN_"))
    assert committed == regenerated
    for name in ["manifest.json"] + [name for name in committed if name.endswith(".json")]:
        fresh = json.loads((tmp_path / name).read_text(encoding="utf-8"))
        assert _without_hashes(fresh) == _without_hashes(json.loads((FIXTURES / name).read_text(encoding="utf-8")))
    for entry in DOCUMENTS:
        fresh_bytes, committed_bytes = (tmp_path / entry["pdf"]).read_bytes(), (FIXTURES / entry["pdf"]).read_bytes()
        if entry["document_kind"] == "digital":
            assert fresh_bytes == committed_bytes, entry["stem"]
            continue
        fresh, old = fitz.open(stream=fresh_bytes, filetype="pdf"), fitz.open(stream=committed_bytes, filetype="pdf")
        assert fresh.page_count == old.page_count
        for kind, new_page, old_page in zip(entry["page_kinds"], fresh, old):
            if kind == "digital":
                assert new_page.get_text() == old_page.get_text()
                continue
            a = fitz.Pixmap(fresh, new_page.get_images()[0][0])
            b = fitz.Pixmap(old, old_page.get_images()[0][0])
            assert (a.width, a.height) == (b.width, b.height)
            diff = sum(abs(x - y) for x, y in zip(a.samples[::97], b.samples[::97])) / len(a.samples[::97])
            assert diff < 1.0, (entry["stem"], new_page.number + 1, diff)


# ---- key content (FR-SYN-03) ----

def test_every_observation_follows_the_oracle_schema():
    for entry in DOCUMENTS:
        for observation in _key(entry)["observations"]:
            where = (entry["stem"], observation["test_name"])
            assert observation["value_type"] in VALUE_TYPES, where
            assert observation["specimen"] in SPECIMENS, where
            assert observation["unit"] is None or observation["unit"].strip(), where
            assert observation["reference_range"].strip(), where
            assert observation["panel_any_of"] and observation["normalized_name_any_of"], where
            assert observation.get("kind") in (None, "percent", "absolute"), where
            assert observation["test_name"] == fold(observation["test_name"]), where
            numeric = parse_number(observation["value"]) is not None
            # BR-SR-11: a qualitative / range / text value is never something that reads as a number.
            assert numeric == (observation["value_type"] == "numeric"), where
            if observation["value_type"] == "range":
                assert re.fullmatch(r"\d+-\d+", observation["value"]), where


def test_corpus_covers_the_value_shapes_the_spec_names():
    observations = [observation for entry in DOCUMENTS for observation in _key(entry)["observations"]]
    values = {observation["value"].upper() for observation in observations}
    references = [observation["reference_range"] for observation in observations]
    units = {observation["unit"] for observation in observations if observation["unit"]}
    assert {"ABSENT", "NIL", "TRACE", "POSITIVE"} <= values
    assert any(observation["value_type"] == "range" for observation in observations)
    assert values & {"PALE YELLOW", "STRAW", "YELLOW", "DARK YELLOW", "AMBER"}
    assert any(ref.startswith("<") for ref in references) and any(ref.startswith(">") for ref in references)
    assert any("," in observation["value"] and observation["value_type"] == "numeric" for observation in observations)
    assert any(MICRO_SIGN in unit for unit in units)
    assert any(observation["unit"] is None for observation in observations)
    statuses = {observation["range_comparison"] for observation in observations}
    assert {"NORMAL", "HIGH", "LOW", "UNCLASSIFIED"} <= statuses
    assert any(observation.get("kind") == "percent" for observation in observations)
    assert any(observation.get("kind") == "absolute" for observation in observations)


# ---- synthetic identities (FR-SYN-02) ----

def test_identities_and_laboratories_are_visibly_synthetic():
    for entry in DOCUMENTS:
        metadata = _key(entry)["patient_metadata"]
        assert "SYNTHETIC PATIENT" in metadata["patient_name"]
        assert metadata["patient_id"].startswith("SYN")
        for field in ("referred_by", "client_name", "laboratory_name", "signing_pathologist"):
            assert metadata[field] is None or "SYNTHETIC" in metadata[field], (entry["stem"], field)


def _storage_dir() -> Path:
    return Path(os.environ.get("SMART_REPORT_STORAGE_DIR") or PROJECT_ROOT / "storage")


def test_no_identity_from_the_real_sample_appears_in_the_corpus():
    """Reads the real S1 key at test time so its identities are never written into this repo (FR-SYN-02).

    Fails, not skips, when the real key is absent (FR-QA-05 policy for real-data tests).
    """
    s1_key = _storage_dir() / "validation" / "expected" / "S1_58c919b7.expected.json"
    assert s1_key.is_file(), f"real S1 key not found at {s1_key}; set SMART_REPORT_STORAGE_DIR"
    s1 = json.loads(s1_key.read_text(encoding="utf-8"))["patient_metadata"]
    needles = [s1[field] for field in ("patient_name", "patient_id", "secondary_id_as_printed",
                                       "registered_datetime", "sample_collected_datetime", "report_date",
                                       "signing_pathologist") if s1.get(field)]
    needles += list(s1.get("certified_datetime_any_of", []))
    needles += [word for word in re.findall(r"[A-Za-z]{4,}", s1["patient_name"])]
    corpus = [(FIXTURES / entry["answer_key"]).read_text(encoding="utf-8") for entry in DOCUMENTS]
    corpus += [page.get_text() for entry in DIGITAL for page in _pdf(entry)]
    haystack = "\n".join(corpus).lower()
    leaked = [needle for needle in needles if needle.lower() in haystack]
    assert not leaked, f"{len(leaked)} real-sample identity strings found in the synthetic corpus"


# ---- S1 layout fidelity (FR-SYN-01) ----

S1_DIGITAL = [entry for entry in DIGITAL if entry["layout"] == "S1"]
S1_FULLY_DIGITAL = [entry for entry in S1_DIGITAL if entry["document_kind"] == "digital"]
S1_HEADER_LABELS = ("Name", "Age / Gender", "Registered Date", "PID No.", "Ref By", "Sample Collected Date",
                    "Client Name", "Certified Date/Time", "Test Name - specimen & method", "Result", "Unit",
                    "Biological Ref. Interval")


@pytest.mark.parametrize("entry", S1_DIGITAL, ids=_ids(S1_DIGITAL))
def test_s1_layout_repeats_its_header_and_page_numbers_on_every_page(entry):
    pdf = _pdf(entry)
    for page in pdf:
        if entry["page_kinds"][page.number] != "digital":
            continue
        text = page.get_text()
        for label in S1_HEADER_LABELS:
            assert label in text, (entry["stem"], page.number + 1, label)
        assert f"Page {page.number + 1} of {pdf.page_count}" in text
        assert any(title in text for title in entry["departments"])
        qr_cells = [d for d in page.get_drawings() if d["rect"].x0 > 500 and d["rect"].y1 < 126]
        assert len(qr_cells) > 50, "QR-like block missing"


def test_s1_layout_has_wrapped_method_names_end_markers_and_a_signature_only_page():
    wrapped = signature_only = 0
    for entry in S1_FULLY_DIGITAL:
        key, pdf = _key(entry), _pdf(entry)
        for observation in key["observations"]:
            lines = {fold(line) for line in pdf[observation["page"] - 1].get_text().splitlines()}
            if observation["test_name"] not in lines and "(" in observation["test_name"]:
                wrapped += 1
        text = "\n".join(page.get_text() for page in pdf)
        assert text.count("--End of Report --") == len(entry["departments"]), entry["stem"]
        assert text.count("Verified & Certified By") == len(entry["departments"]), entry["stem"]
        last = pdf[-1].get_text()
        if key["observations_per_page"][str(pdf.page_count)] == 0 and "Verified & Certified By" in last:
            signature_only += 1
    assert wrapped >= 10
    assert signature_only >= 1


def test_s1_qualitative_pages_print_serif_ranges_half_a_line_below_the_result():
    found = 0
    for entry in S1_FULLY_DIGITAL:
        if not {"CLINICAL PATHOLOGY", "SEROLOGY"} & set(entry["departments"]):
            continue
        for page in _pdf(entry):
            spans = [span for block in page.get_text("dict")["blocks"] for line in block.get("lines", [])
                     for span in line["spans"]]
            results = [span["bbox"][1] for span in spans if abs(span["bbox"][0] - render_s1.X_RESULT) < 1]
            serif_refs = [span["bbox"][1] for span in spans
                          if abs(span["bbox"][0] - render_s1.X_REF) < 1 and "Times" in span["font"]]
            for top in serif_refs:
                assert any(4.0 < top - result_top < 10.0 for result_top in results), (entry["stem"], top)
                found += 1
    assert found >= 20
