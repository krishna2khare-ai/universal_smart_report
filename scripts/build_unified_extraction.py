"""Build the Phase 1 unified extraction JSON for an already processed document."""

import argparse
import json

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.paths import processed_dir  # noqa: E402
from app.services.unified_extraction import save_unified_extraction  # noqa: E402



def get_word_count(page):
    # Digital PDF: use actual coordinate-aware words.
    digital_words = page.get("layout", {}).get("words", [])

    if digital_words:
        return len(digital_words)

    # Scanned PDF: count whitespace-separated tokens
    # from the OCR-recognised lines.
    return sum(
        len(line.get("text", "").split())
        for line in page.get("lines", [])
        if line.get("text")
    )


def main():
    parser = argparse.ArgumentParser(
        description="Combine existing PyMuPDF and RapidOCR outputs for a document."
    )
    parser.add_argument("document_id", help="UUID from the document upload response")
    args = parser.parse_args()

    result = save_unified_extraction(args.document_id)
    print(json.dumps({
        "document_id": result["document_id"],
        "extraction_status": result["extraction_status"],
        "total_pages": result["total_pages"],
        "output": str(processed_dir() / result["document_id"] / "unified_extraction.json"),
        "page_statuses": [
            {"page_number": page["page_number"], "status": page["status"],
             "method": page["extraction_method"],
             "content_type": page.get("content_type", "UNKNOWN"),
            "word_count": get_word_count(page)}
            for page in result["pages"]
        ],
    }, indent=2))


if __name__ == "__main__":
    main()
