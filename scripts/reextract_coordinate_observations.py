"""Re-extract laboratory observations for a document with the coordinate parser.

Thin caller of ``app.services.observation_extraction.parser`` (FR-EXT-01): the
parser is the single implementation and the single writer of
``structured_observations.json``.

Usage (from the project root):
    python scripts/reextract_coordinate_observations.py <document_id> [--pdf path]
PowerShell:
    $env:PYTHONPATH = "."; python scripts\\reextract_coordinate_observations.py <document_id>
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.paths import ingested_dir  # noqa: E402
from app.services.observation_extraction.parser import (  # noqa: E402
    extract_document,
    write_structured_observations,
)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("document_id")
    parser.add_argument("--pdf", default=None, help="Source PDF (default: <storage>/ingested/<document_id>.pdf)")
    args = parser.parse_args()

    pdf = Path(args.pdf) if args.pdf else ingested_dir() / f"{args.document_id}.pdf"
    if not pdf.is_file():
        raise SystemExit(f"Source PDF not found: {pdf}")

    payload = extract_document(pdf, args.document_id)
    target = write_structured_observations(args.document_id, payload)
    print(json.dumps({
        "document_id": args.document_id,
        "pages": payload["total_pages"],
        "observations": payload["total_observations"],
        "by_page": dict(Counter(str(o["source_page"]) for o in payload["observations"])),
        "warnings": payload["processing_warnings"],
        "output": str(target),
        "tests": [o["original_test_name"] for o in payload["observations"]],
    }, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
