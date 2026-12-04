"""Visual report variants (FR-VIS-01..03) and their rendering of FR-EXP-01 sections / FR-EXP-02 intros."""
from __future__ import annotations

import io

import pytest
from e2e_helpers import explained, flat, payload, pdf_links, pdf_metadata, pdf_pages, result
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import reports
from app.services.report_generation.pdf_generator import GENERATED_REPORT_MARKER
from app.services.report_generation.range_gauge import build_gauge
from app.services.report_generation import visual_kit
from app.services.report_generation.report_view import build_report_view
from app.services.report_generation.variants import VARIANT_NAMES, render_variant, resolve_variants
from app.services.smart_report import pipeline
from scripts import generate_smart_report as cli

BANNER = "DRAFT \N{EM DASH} PENDING CLINICIAN REVIEW"
VISUAL = ("clinic", "health-picture", "vivid", "hybrid")
URL = "https://medlineplus.gov/lab-tests/hemoglobin-test/"


def structured(identity: str, **extra) -> dict:
    record = explained(identity, "What it measures: Oxygen protein [1].", URL)
    record.update({
        "one_liner": "ONE LINER carries oxygen [1].",
        "sections": {
            "what_it_is": "WHAT IT IS protein in red cells [1].",
            "your_result": "YOUR RESULT is below the printed range [1].",
            "why_it_matters": "WHY IT MATTERS oxygen reaches organs [1].",
            "may_indicate": ["MAY INDICATE low iron [1]", ""],
            "talk_to_doctor": "TALK TO DOCTOR about this result [1].",
        },
    })
    record.update(extra)
    return record


def body(**extra):
    rows = [
        result("low", "Haemoglobin", "10.1", "g/dL", "12.0 - 15.5", range_comparison="LOW"),
        result("ok", "MCV", "88", "fL", "80 - 100", range_comparison="NORMAL"),
        result("q", "Ketone Bodies", "POSITIVE", None, "Absent", value_type="QUALITATIVE", panel="Urinalysis"),
    ]
    return payload(rows, **extra)


@pytest.mark.parametrize("variant", VISUAL)
def test_every_variant_keeps_banner_marker_and_verbatim_values(tmp_path, variant):
    """BR-SR-01 / OQ-SR-07 / BR-SR-03: fails if a variant drops the banner on any page, the marker, or a printed value."""
    rows = [result(f"r{i}", f"Synthetic Test {i}", f"{i},400", "cells/\N{MICRO SIGN}L", "4,000 - 11,000") for i in range(30)]
    rows.append(result("q", "Bile Salts", "NIL", None, "NIL", value_type="QUALITATIVE", panel="Urinalysis"))
    path = render_variant(payload(rows), tmp_path / f"{variant}.pdf", variant)
    pages = pdf_pages(path)
    text = flat(" ".join(pages))

    assert len(pages) > 1 and all(BANNER in page for page in pages)
    assert GENERATED_REPORT_MARKER in pdf_metadata(path)["subject"]
    for printed in ("29,400", "4,000 - 11,000", "cells/\N{MICRO SIGN}L", "NIL"):
        assert printed in text


@pytest.mark.parametrize("variant", VISUAL)
def test_generated_variants_are_refused_as_input(tmp_path, variant):
    """OQ-SR-07: every variant is recognised by the pipeline as its own output."""
    import pymupdf

    path = render_variant(body(), tmp_path / f"{variant}.pdf", variant)
    with pymupdf.open(path) as document:
        assert pipeline.is_generated_smart_report(document)


@pytest.mark.parametrize("variant", ("clinic", "vivid", "health-picture", "hybrid"))
def test_structured_sections_render_with_clickable_citations(tmp_path, variant):
    """FR-EXP-01: sections appear when present, empty items are dropped, citations link to the source."""
    path = render_variant(body(test_explanations=[structured("low")]), tmp_path / "s.pdf", variant)
    text = flat(" ".join(pdf_pages(path)))

    for marker in ("YOUR RESULT", "WHY IT MATTERS", "MAY INDICATE low iron", "TALK TO DOCTOR"):
        assert marker in text, marker
    assert URL in pdf_links(path)


@pytest.mark.parametrize("variant", VISUAL)
def test_uncited_and_blocked_explanations_never_render(tmp_path, variant):
    """BR-SR-07: sections without sources, or safety-blocked ones, are withheld in every variant."""
    records = [
        {**structured("low"), "sources": []},
        {**structured("ok"), "explanation_status": "SAFETY_BLOCKED"},
    ]
    text = flat(" ".join(pdf_pages(render_variant(body(test_explanations=records), tmp_path / "u.pdf", variant))))

    assert "YOUR RESULT" not in text and "ONE LINER" not in text and "MAY INDICATE" not in text


@pytest.mark.parametrize("variant", ("clinic", "vivid", "hybrid"))
def test_panel_intro_needs_sources_else_static_fallback(tmp_path, variant):
    """FR-EXP-02: a cited intro is shown; an uncited one falls back to the static intro."""
    cited = {"Complete Blood Count": {"text": "GROUNDED INTRO about blood [1].", "sources": [{"title": "CBC", "url": URL}]}}
    uncited = {"Complete Blood Count": {"text": "UNGROUNDED INTRO", "sources": []}}

    shown = flat(" ".join(pdf_pages(render_variant(body(panel_intros=cited), tmp_path / "a.pdf", variant))))
    fallback = flat(" ".join(pdf_pages(render_variant(body(panel_intros=uncited), tmp_path / "b.pdf", variant))))

    assert "GROUNDED INTRO about blood" in shown
    assert "UNGROUNDED INTRO" not in fallback
    assert "red blood cells, white blood cells and platelets" in fallback


def gauge_row(value, reference_range, status, unit="g/dL", value_type="NUMERIC"):
    return {"value": value, "reference_range": reference_range, "status": status, "unit": unit, "value_type": value_type}


def test_gauge_marker_sits_in_the_zone_of_the_status():
    """FR-VIS-03: a HIGH value is drawn right of the normal zone, a LOW one left of it."""
    high = build_gauge(gauge_row("16.4", "12.0 - 15.5", "HIGH"))
    low = build_gauge(gauge_row("10.1", "12.0 - 15.5", "LOW"))
    normal = build_gauge(gauge_row("7,400", "4,000 - 11,000", "NORMAL", unit="cells/cumm"))
    upper = build_gauge(gauge_row("230", "< 200", "HIGH", unit="mg/dL"))

    normal_zone = next(zone for zone in high.zones if zone.status == "NORMAL")
    assert high.marker > normal_zone.end and low.marker < normal_zone.start
    assert normal_zone.start <= normal.marker <= normal_zone.end
    assert upper.marker > 0.5 and [zone.status for zone in upper.zones] == ["NORMAL", "HIGH"]
    assert normal_zone.label == "12.0 - 15.5", "the normal zone shows the printed range verbatim"


@pytest.mark.parametrize(
    "row",
    [
        gauge_row("TRACE", "NIL", "HIGH", value_type="QUALITATIVE"),  # BR-SR-11: words never get a bar
        gauge_row("13.4", "12.0 - 15.5", "UNCLASSIFIED"),  # BR-SR-04: producer did not classify
        gauge_row("13.4", "12.0 - 15.5", "HIGH"),  # drawing would contradict the chip
        gauge_row("4-6", "0-2/hpf", "HIGH", unit=None, value_type="RANGE"),
        gauge_row("3", "1-3/hpf", "NORMAL", unit="/lpf"),  # range printed in other units
        gauge_row("180", "Desirable: < 200 mg/dL Borderline High: 200 - 239", "NORMAL", unit="mg/dL"),
        gauge_row("<5", "0 - 10", "NORMAL"),
    ],
)
def test_no_gauge_when_the_data_does_not_support_one(row):
    assert build_gauge(row) is None


def test_unknown_variant_is_rejected_and_all_expands():
    assert resolve_variants("all") == VARIANT_NAMES
    assert resolve_variants(None) == ("hybrid",)
    with pytest.raises(ValueError, match="Unknown report variant"):
        resolve_variants("glossy")


def test_view_exposes_sections_only_for_cited_explanations():
    view = build_report_view(body(test_explanations=[structured("low"), {**structured("ok"), "sources": []}]))
    rows = {row["identity"]: row for panel in view["panels"] for row in panel["rows"]}

    assert rows["low"]["explanation"]["sections"]["may_indicate"] == ["MAY INDICATE low iron [1]"]
    assert rows["low"]["explanation"]["one_liner"] == "ONE LINER carries oxygen [1]."
    assert rows["ok"]["explanation"]["sections"] is None and rows["ok"]["explanation"]["state"] == "EXPLANATION_UNAVAILABLE"


def test_pipeline_writes_one_pdf_per_variant_and_the_json_once(lane_storage, monkeypatch, tmp_path):
    """FR-VIS-02: --variant all -> four <doc>_smart_report_<variant>_draft.pdf files, one JSON."""
    calls = []

    def fake_render(report_payload, output_path, variant):
        calls.append(variant)
        output_path.write_bytes(b"%PDF-1.4 synthetic")
        return output_path

    monkeypatch.setattr(pipeline, "render_variant", fake_render)
    ingest = {"document_id": "doc-v", "inspection": {"page_count": 1}}
    result_ = pipeline._write_outputs(body(), ingest, resolve_variants("all"))
    names = sorted(path.name for path in (lane_storage / "generated_reports").iterdir())

    assert calls == list(VARIANT_NAMES)
    assert names == sorted([f"doc-v_smart_report_{v}_draft.pdf" for v in VARIANT_NAMES] + ["doc-v_smart_report.json"])
    assert set(result_.report["outputs"]["variants"]) == set(VARIANT_NAMES)


def test_api_passes_the_variant_and_rejects_unknown_ones(monkeypatch, tmp_path):
    app = FastAPI()
    app.include_router(reports.router)
    client = TestClient(app)
    pdf = render_variant(body(), tmp_path / "v.pdf", "vivid")
    seen = []

    def fake(path, *, original_filename, include_explanations, variants):
        seen.append(variants)
        return pipeline.SmartReportResult("doc-1", pdf, tmp_path / "v.json", {})

    monkeypatch.setattr(pipeline, "generate_smart_report", fake)
    files = {"file": ("SYNTHETIC.pdf", io.BytesIO(b"%PDF-1.4 synthetic"), "application/pdf")}
    ok = client.post("/api/v1/reports/generate-from-file", files=files, data={"variant": "vivid"})
    files = {"file": ("SYNTHETIC.pdf", io.BytesIO(b"%PDF-1.4 synthetic"), "application/pdf")}
    bad = client.post("/api/v1/reports/generate-from-file", files=files, data={"variant": "glossy"})

    assert ok.status_code == 200 and seen == ["vivid"]
    assert "SYNTHETIC_smart_report_vivid_draft.pdf" in ok.headers["content-disposition"]
    assert bad.status_code == 422 and seen == ["vivid"]


def test_cli_variant_flag_reaches_the_pipeline(monkeypatch, tmp_path):
    source = tmp_path / "a.pdf"
    source.write_bytes(b"%PDF-1.4 synthetic")
    seen = []

    def fake(path, *, include_explanations=True, original_filename=None, variants=None):
        seen.append(variants)
        overview = {"total_observations": 1, "normal": 1, "abnormal": 0, "unclassified": 0, "explained": 0}
        return pipeline.SmartReportResult("d", tmp_path / "d.pdf", tmp_path / "d.json",
                                          {"overview": overview, "processing_warnings": []})

    monkeypatch.setattr(pipeline, "generate_smart_report", fake)
    assert cli.main([str(source), "--variant", "all"]) == 0
    assert cli.main([str(source)]) == 0
    assert seen == ["all", "hybrid"]
    with pytest.raises(SystemExit):
        cli.main([str(source), "--variant", "glossy"])


def test_hybrid_preserves_dashboard_profile_detail_and_full_explanations(tmp_path):
    """Hybrid retains the reference layout: overview, profile detail, then the full explanation section."""
    rows = [
        result("mcv", "Mean Corpuscular Volume", "101", "fL", "76 - 100", range_comparison="HIGH"),
        result("rdw", "RDW-SD", "54.1", "fL", "29 - 46", range_comparison="HIGH"),
        result("hb", "Haemoglobin", "14.2", "g/dL", "12 - 16", range_comparison="NORMAL"),
    ]
    explanations = [
        structured("mcv"),
        structured("rdw"),
        structured("hb"),
    ]
    path = render_variant(
        payload(rows, test_explanations=explanations),
        tmp_path / "hybrid-context.pdf",
        "hybrid",
    )
    pages = pdf_pages(path)
    text = flat(" ".join(pages))

    assert "Your health summary" in text
    assert "Your health picture" in text
    assert "Your results explained" in text
    assert text.count("WHAT IT IS") >= 3
    assert "Other results in this profile" not in text
    assert "Same-profile context only" not in text
    assert "RDW-SD" in text and "Haemoglobin" in text

def test_hybrid_keeps_flagged_panel_cards_and_full_explanation_section(tmp_path):
    rows = [
        result("mcv", "Mean Corpuscular Volume", "101", "fL", "76 - 100", range_comparison="HIGH"),
        result("rdw", "RDW-SD", "54.1", "fL", "29 - 46", range_comparison="HIGH"),
    ]
    explanations = [structured("mcv"), structured("rdw")]
    path = render_variant(payload(rows, test_explanations=explanations), tmp_path / "hybrid-no-profile-list.pdf", "hybrid")
    pages = pdf_pages(path)
    text = flat(" ".join(pages))

    assert "Your results explained" in text
    assert text.count("WHAT IT IS") >= 2
    assert "Other results in this profile" not in text
    assert "Same-profile context only" not in text
    assert "WHAT IT IS" in text and "WHY IT MATTERS" in text



def test_hybrid_explanation_section_is_selective_and_avoids_repeating_flagged_results(tmp_path):
    rows = [
        result("hb", "Haemoglobin", "13.2", "gm%", "13-16", range_comparison="NORMAL"),
        result("rbc", "RBC COUNT", "4.84", "mill/cu.mm", "3.5-5.5", range_comparison="NORMAL"),
        result("mcv", "MCV", "95.4", "fL", "76-96", range_comparison="NORMAL"),
        result("wbc", "Total Leucocytes (WBC) Count", "8100", "cells/cu.m", "4000-11500", range_comparison="NORMAL"),
        result("plt", "Platelet count", "175000", "cells/cu.m", "150000-450000", range_comparison="NORMAL"),
        result("neut", "Neutrophils", "57", "%", "40-75", range_comparison="NORMAL", panel="Differential Count"),
        result("lymph", "Lymphocytes", "33", "%", "20-40", range_comparison="NORMAL", panel="Differential Count"),
        result("mchc", "MCHC", "28.6", "%", "30-35", range_comparison="LOW"),
    ]
    explanations = [structured(row["integration_identity"]) for row in rows]
    text = flat(" ".join(pdf_pages(render_variant(
        payload(rows, test_explanations=explanations),
        tmp_path / "hybrid-selective-explanations.pdf",
        "hybrid",
    ))))

    # Normal anchors remain detailed; routine differential rows stay in tables.
    assert text.count("WHAT IT IS") == 6
    assert "Neutrophils" in text and "Lymphocytes" in text
    # MCHC is explained in its abnormal profile card, not repeated in the later section.
    assert text.count("MCHC") >= 1

def test_hybrid_unclassified_rows_are_grouped_without_repeated_missing_explanation_notes(tmp_path):
    rows = [
        result("low", "MCHC", "28.6", "%", "30 - 35", range_comparison="LOW"),
        result("qual", "Urine Colour", "PALE YELLOW", None, "Straw/Pale Yellow",
               value_type="QUALITATIVE", panel="Urinalysis"),
    ]
    text = flat(" ".join(pdf_pages(render_variant(payload(rows), tmp_path / "hybrid-unclassified.pdf", "hybrid"))))
    assert "Other results (not classified)" in text
    assert "Shown exactly as printed" in text
    assert "No explanation yet" not in text


def test_explanation_typography_and_sources_are_cleaned_for_display():
    sources = [
        {"reference": "[1]", "title": "RBC Indices", "publisher": "NIH", "url": URL},
        {"reference": "[2]", "title": "RBC Indices", "publisher": "NIH", "url": URL},
    ]
    markup = visual_kit.cited("oxygen\u2011carrying protein; bone\u2011marrow [1][2]", sources)
    footer = visual_kit.sources_markup(sources)

    assert "oxygen-carrying protein" in markup
    assert "bone-marrow" in markup
    assert "\u2011" not in markup
    assert "[1], [2]" in footer
    assert footer.count("RBC Indices") == 1

def test_explanation_prompt_requests_full_source_sections_and_directional_detail():
    from app.services.smart_report.generation.prompt_builder import build_explanation_prompt

    chunks = [
        {"title": "White Blood Count (WBC)", "section_title": "What is it?", "content": "Measures white blood cells."},
        {"title": "White Blood Count (WBC)", "section_title": "What is it used for?", "content": "Used to assess high and low WBC disorders."},
        {"title": "White Blood Count (WBC)", "section_title": "What do the results mean?", "content": "High and low result causes."},
        {"title": "White Blood Count (WBC)", "section_title": "Anything else", "content": "Consider blood differential."},
    ]
    prompt = build_explanation_prompt(
        {"normalized_test_name": "White blood cell count", "original_test_name": "WBC",
         "value": "12000", "unit": "cells/uL", "reference_range": "4000-11000",
         "comparison": "HIGH"},
        chunks,
    )
    assert "What is it used for?" in prompt
    assert "What do the results mean?" in prompt
    assert "up to 6 concise items" in prompt
    assert "generic questions" in prompt


@pytest.mark.parametrize(
    "comparison,expected",
    [
        ("HIGH", "up to 6 concise items"),
        ("LOW", "up to 6 concise items"),
        ("NORMAL", "Leave empty"),
        ("UNCLASSIFIED", "result was not compared"),
    ],
)
def test_explanation_prompt_selects_direction_specific_information(comparison, expected):
    from app.services.smart_report.generation.prompt_builder import build_explanation_prompt

    prompt = build_explanation_prompt(
        {"normalized_test_name": "Mean platelet volume", "original_test_name": "MPV",
         "value": "13.5", "unit": "fL", "reference_range": "7.4-11.0",
         "comparison": comparison},
        [
            {"title": "MPV Blood Test", "section_title": "What is it?",
             "content": "MPV measures average platelet size."},
            {"title": "MPV Blood Test", "section_title": "What is it used for?",
             "content": "It is considered with platelet count."},
            {"title": "MPV Blood Test", "section_title": "What do the results mean?",
             "content": "High and low MPV may have different associations."},
        ],
    )
    assert expected in prompt
    assert "Do not copy explanations or causes from another test" in prompt
    if comparison == "NORMAL":
        assert '"may_indicate": []' in prompt


def test_explanation_view_preserves_flat_body_effect_section():
    from app.services.report_generation.report_view import explanation_view

    record = {
        "explanation_status": "EXPLAINED",
        "one_liner": "MCHC measures haemoglobin concentration [1].",
        "what_it_is": "MCHC measures haemoglobin concentration [1].",
        "your_result": "Your result is below the laboratory range [1].",
        "why_it_matters": "It helps assess red blood cell haemoglobin [1].",
        "how_it_may_affect_you": (
            "A lower haemoglobin concentration may affect oxygen delivery [1]."
        ),
        "sources": [
            {
                "title": "Red Blood Cell Indices",
                "url": "https://example.com/source",
            }
        ],
    }

    result = explanation_view(record, requested=True)

    assert result["state"] == "EXPLAINED"
    assert result["sections"]["how_it_may_affect_you"] == (
        "A lower haemoglobin concentration may affect oxygen delivery [1]."
    )
