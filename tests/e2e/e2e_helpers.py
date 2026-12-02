"""Synthetic payload builders and PDF readers shared by the Smart Report tests."""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pymupdf

PROJECT_ROOT = Path(__file__).resolve().parents[2]
TEST_PACK = PROJECT_ROOT / "test_documents" / "smart_report_test_pack"


def pdf_pages(path: Path) -> list[str]:
    with pymupdf.open(path) as document:
        return [page.get_text("text") for page in document]


def pdf_links(path: Path) -> list[str]:
    with pymupdf.open(path) as document:
        return [link.get("uri") for page in document for link in page.get_links() if link.get("uri")]


def pdf_metadata(path: Path) -> dict[str, Any]:
    with pymupdf.open(path) as document:
        return dict(document.metadata or {})


def flat(text: str) -> str:
    return " ".join(text.split())


def contains_identifier(text: str, identifier: str) -> bool:
    return re.search(rf"(?<![A-Za-z0-9]){re.escape(identifier)}(?![A-Za-z0-9])", text) is not None


def result(
    identity: str,
    name: str,
    value: str | None,
    unit: str | None,
    reference_range: str | None,
    *,
    panel: str | None = "Complete Blood Count",
    range_comparison: str | None = "UNCLASSIFIED",
    value_type: str | None = "NUMERIC",
    mapping_status: str = "MATCHED",
    method: str | None = None,
) -> dict[str, Any]:
    """One observation-adapter result carrying an amendment C observation record."""
    observation = {
        "original_test_name": name,
        "test_name": name,
        "result": value,
        "unit": unit,
        "reference_range": reference_range,
        "panel": panel,
        "range_comparison": range_comparison,
        "value_type": value_type,
        "mapping_status": mapping_status,
        "method": method,
        "source_page": 1,
    }
    return {
        "integration_identity": identity,
        "semantic_values": {"test_name": name, "result_value": value, "unit": unit, "reference_range": reference_range},
        "source_values": {"source_page": 1, "original_test_name": name},
        "mapping_status": mapping_status,
        "observation": {key: val for key, val in observation.items() if val is not None},
    }


def payload(results: list[dict[str, Any]], **extra: Any) -> dict[str, Any]:
    body = {
        "report_status": "DRAFT_PENDING_REVIEW",
        "release_approved": False,
        "patient_metadata": {},
        "hierarchy": {
            "standalone_tests": [{"name": "Extracted Laboratory Observations", "results": results}],
            "profiles": [],
        },
    }
    body.update(extra)
    return body


def explained(identity: str, text: str, url: str, **extra: Any) -> dict[str, Any]:
    return {
        "integration_identity": identity,
        "explanation_status": "EXPLAINED",
        "explanation": text,
        "sources": [{"chunk_id": f"chunk-{identity}", "title": f"Source for {identity}", "url": url, **extra}],
    }
