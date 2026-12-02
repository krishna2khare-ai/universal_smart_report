"""Renderer tests for the draft Smart Report PDF (FR-PDF-02..06, BR-SR-01/04/07, OQ-SR-07, amendment A.1)."""
from __future__ import annotations

import re

from e2e_helpers import explained, flat, payload, pdf_links, pdf_metadata, pdf_pages, result

from app.services.report_generation.pdf_generator import GENERATED_REPORT_MARKER, generate_report_pdf
from app.services.report_generation.report_view import DRAFT_BANNER, build_report_view

EM_DASH_BANNER = "DRAFT \N{EM DASH} PENDING CLINICIAN REVIEW"


def render(tmp_path, body, name="report.pdf"):
    return generate_report_pdf(body, tmp_path / name)


def test_banner_uses_em_dash_on_every_page(tmp_path):
    """BR-SR-01: fails if the banner is missing from any page or loses U+2014."""
    rows = [result(f"r{i}", f"Synthetic Test {i}", str(i), "mg/dL", "1 - 99") for i in range(45)]
    pages = pdf_pages(render(tmp_path, payload(rows)))

    assert DRAFT_BANNER == EM_DASH_BANNER
    assert len(pages) > 1
    assert all(EM_DASH_BANNER in page for page in pages)


def test_generated_report_marker_is_stamped(tmp_path):
    """OQ-SR-07: the marker the pipeline uses to refuse its own output."""
    metadata = pdf_metadata(render(tmp_path, payload([result("r1", "Haemoglobin", "13.4", "g/dL", "12.0 - 15.5")])))

    assert GENERATED_REPORT_MARKER in metadata["subject"]
    assert GENERATED_REPORT_MARKER in metadata["keywords"]


def test_source_values_units_and_ranges_are_verbatim(tmp_path):
    """BR-SR-03/11: printed exactly as extracted, never coerced or re-formatted."""
    rows = [
        result("r1", "Total WBC Count", "7,400", "cells/µL", "4,000 - 11,000"),
        result("r2", "Pus cells", "2-3", "/hpf", "0 - 5", value_type="RANGE", panel="Urinalysis"),
        result("r3", "Bile Salts", "NIL", None, "NIL", value_type="QUALITATIVE", panel="Urinalysis"),
        result("r4", "Total Cholesterol", "178", "mg/dL", "< 200", panel="Lipid Profile"),
    ]
    text = flat(" ".join(pdf_pages(render(tmp_path, payload(rows)))))

    for expected in ("7,400", "cells/µL", "4,000 - 11,000", "2-3", "/hpf", "NIL", "< 200"):
        assert expected in text


def test_overview_counts_follow_br_sr_04(tmp_path):
    """Normal/abnormal only for numeric values with a comparison; everything else unclassified."""
    rows = [
        result("n", "Haemoglobin", "13.4", "g/dL", "12.0 - 15.5", range_comparison="NORMAL"),
        result("h", "Total WBC Count", "12,400", "cells/µL", "4,000 - 11,000", range_comparison="HIGH"),
        result("l", "Platelet Count", "1.1", "lakh/µL", "1.5 - 4.5", range_comparison="LOW"),
        # A qualitative value claimed HIGH is never shown as abnormal.
        result("q", "Protein", "TRACE", None, "NIL", value_type="QUALITATIVE", range_comparison="HIGH"),
        result("m", "MCV", "88", "fL", "80 - 100", range_comparison=None),
    ]
    body = payload(rows)
    overview = build_report_view(body)["overview"]
    text = flat(" ".join(pdf_pages(render(tmp_path, body))))

    assert (overview["normal"], overview["high"], overview["low"], overview["unclassified"]) == (1, 1, 1, 2)
    assert overview["abnormal"] == 2
    assert "Total observations 5" in text
    assert "Abnormal (high / low) 2 (1 / 1)" in text
    assert "Not classified 2" in text


def test_no_pending_review_labels_on_knowledge(tmp_path):
    """Amendment A.1: knowledge is never labelled pending, whatever its recorded status."""
    record = {
        "integration_identity": "r1",
        "status": "DRAFT_PENDING_KNOWLEDGE_REVIEW",
        "contains_pending_knowledge": True,
        "explanation": "What it measures: Haemoglobin carries oxygen in red blood cells [1].",
        "sources": [{
            "reference": "[1]", "title": "Hemoglobin Test", "source_url": "https://medlineplus.gov/lab-tests/hemoglobin-test/",
            "review_status": "PENDING_REVIEW", "source_review_status": "PENDING_REVIEW",
        }],
    }
    body = payload([result("r1", "Haemoglobin", "13.4", "g/dL", "12.0 - 15.5")], test_explanations=[record])
    text = " ".join(pdf_pages(render(tmp_path, body)))

    assert "Haemoglobin carries oxygen" in text
    without_banner = text.replace(EM_DASH_BANNER, "")
    assert "pending" not in without_banner.lower()


def test_explanation_without_cited_sources_is_not_shown(tmp_path):
    """BR-SR-07: an uncited explanation is withheld and the row asks for clinician review."""
    record = {"integration_identity": "r1", "explanation_status": "EXPLAINED", "explanation": "UNSUPPORTED CLAIM", "sources": []}
    body = payload([result("r1", "Haemoglobin", "13.4", "g/dL", "12.0 - 15.5")], test_explanations=[record])
    text = flat(" ".join(pdf_pages(render(tmp_path, body))))

    assert "UNSUPPORTED CLAIM" not in text
    assert "Unavailable - clinician review required" in text
    assert build_report_view(body)["overview"]["explained"] == 0


def test_safety_blocked_explanation_is_withheld(tmp_path):
    record = {**explained("r1", "BLOCKED TEXT about a diagnosis [1]", "https://medlineplus.gov/x/"), "explanation_status": "SAFETY_BLOCKED"}
    body = payload([result("r1", "Haemoglobin", "13.4", "g/dL", "12.0 - 15.5")], test_explanations=[record])
    text = flat(" ".join(pdf_pages(render(tmp_path, body))))

    assert "BLOCKED TEXT" not in text
    assert "Withheld by safety check - clinician review required" in text


def test_citations_are_clickable_links(tmp_path):
    """FR-PDF-04: both the [n] marker and the source line link to the source URL."""
    url = "https://medlineplus.gov/lab-tests/hemoglobin-test/"
    body = payload(
        [result("r1", "Haemoglobin", "13.4", "g/dL", "12.0 - 15.5")],
        test_explanations=[explained("r1", "What it measures: Oxygen-carrying protein [1].", url)],
    )
    path = render(tmp_path, body)
    text = flat(" ".join(pdf_pages(path)))

    assert pdf_links(path).count(url) >= 2
    assert "Source for r1" in text
    assert "See explanation below" in text


def test_non_http_source_urls_are_not_linked(tmp_path):
    body = payload(
        [result("r1", "Haemoglobin", "13.4", "g/dL", "12.0 - 15.5")],
        test_explanations=[explained("r1", "What it measures: text [1].", "javascript:alert(1)")],
    )
    assert pdf_links(render(tmp_path, body)) == []


def test_patient_details_come_only_from_the_payload(tmp_path):
    """FR-PDF-02: printed values are shown, absent ones say so, nothing is invented."""
    body = payload(
        [result("r1", "Haemoglobin", "13.4", "g/dL", "12.0 - 15.5")],
        patient_metadata={
            "patient_name": {"value": "SYNTHETIC PATIENT 07", "status": "EXTRACTED"},
            "patient_id": "SYN-PID-0007",
            "age": "35",
            "age_unit": "Years",
            "sex": None,
        },
    )
    text = flat(" ".join(pdf_pages(render(tmp_path, body))))

    assert "Patient name SYNTHETIC PATIENT 07" in text
    assert "Patient ID SYN-PID-0007" in text
    assert "Age 35 Years" in text
    assert "Sex Not stated in source" in text
    assert "Report date Not stated in source" in text


def test_unmatched_tests_are_displayed(tmp_path):
    """FR-NORM-07 / UX: an unmatched test is shown, marked, and not explained."""
    rows = [result("u1", "Mystery Marker X", "4.2", "U/L", "1 - 5", mapping_status="UNMATCHED", panel="Biochemistry")]
    text = flat(" ".join(pdf_pages(render(tmp_path, payload(rows)))))

    assert "Mystery Marker X" in text
    assert "Test name not matched to a standard test" in text


def test_panels_follow_source_order(tmp_path):
    rows = [
        result("a", "Haemoglobin", "13.4", "g/dL", "12.0 - 15.5", panel="Complete Blood Count"),
        result("b", "Neutrophils", "62", "%", "40 - 75", panel="Differential Count"),
        result("c", "Colour", "Pale Yellow", None, "Pale Yellow", panel="Urinalysis", value_type="QUALITATIVE"),
        result("d", "MCV", "88", "fL", "80 - 100", panel="Complete Blood Count"),
    ]
    body = payload(rows)
    panels = build_report_view(body)["overview"]["panels"]
    text = flat(" ".join(pdf_pages(render(tmp_path, body))))

    assert [panel["name"] for panel in panels] == ["Complete Blood Count", "Differential Count", "Urinalysis"]
    assert [panel["observation_count"] for panel in panels] == [2, 1, 1]
    positions = [text.index(f"{name} (") for name in ("Complete Blood Count", "Differential Count", "Urinalysis")]
    assert positions == sorted(positions)


def test_legacy_profile_payload_still_renders(tmp_path):
    """Payloads without amendment C keys (generate-pdf route) group by profile and map validator statuses."""
    def legacy(identity, name, value, status):
        return {
            "integration_identity": identity,
            "semantic_values": {"test_name": name, "result_value": value, "unit": "U/L", "reference_range": "40 - 129"},
            "validation": {"checks": {"range_comparison": {"status": status}}},
        }

    body = {
        "hierarchy": {
            "profiles": [{"code": "3470", "name": "LIVER PROFILE", "source_defined_tests": [
                {"code": "347010", "name": "ALP", "results": [legacy("p1", "ALP", "87", "WITHIN_INTERVAL")]},
                {"code": "347011", "name": "GGT", "results": [legacy("p2", "GGT", "190", "ABOVE_RANGE")]},
            ]}],
        },
    }
    view = build_report_view(body)
    text = flat(" ".join(pdf_pages(render(tmp_path, body))))

    assert [panel["name"] for panel in view["panels"]] == ["LIVER PROFILE"]
    assert [row["status"] for row in view["panels"][0]["rows"]] == ["NORMAL", "HIGH"]
    assert re.search(r"ALP 87 U/L 40 - 129 Normal", text)
    assert re.search(r"GGT 190 U/L 40 - 129 High", text)


def test_explanation_longer_than_a_page_still_renders(tmp_path):
    """A single-cell card taller than the frame raises LayoutError; sections must split across pages."""
    sections = "\n".join(
        f"{heading}: " + " ".join(["Synthetic explanatory sentence about this measurement [1]."] * 40)
        for heading in ("What it measures", "Why it matters", "Understanding your result", "What to discuss next", "Limitations")
    )
    body = payload(
        [result("r1", "Haemoglobin", "13.4", "g/dL", "12.0 - 15.5")],
        test_explanations=[explained("r1", sections, "https://medlineplus.gov/lab-tests/hemoglobin-test/")],
    )
    pages = pdf_pages(render(tmp_path, body))

    assert len(pages) >= 2
    assert "Limitations" in " ".join(pages)
