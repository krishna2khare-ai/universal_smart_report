from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.services.smart_report.knowledge.retriever import search_knowledge
from app.services.smart_report.knowledge.rag_pipeline import (
    TOP_MATCH_THRESHOLD,
    _select_relevant_chunks,
)

QUERIES = [
    "What is amniocentesis?",
    "Why is amniocentesis performed?",
    "How is an amniocentesis procedure carried out?",
    "What are the risks of amniocentesis?",
    "How are amniocentesis results interpreted?",
    "What is the difference between amniocentesis and chorionic villus sampling?",
]
TARGET_TITLE = "Amniocentesis (amniotic fluid test)"
REFERENCE_SECTIONS = {"reference", "references", "bibliography", "citations", "sources"}


def main() -> int:
    print("=" * 78)
    print("AMNIOCENTESIS SEMANTIC RETRIEVAL CHECK")
    print("=" * 78)
    print(f"Required top-match threshold: {TOP_MATCH_THRESHOLD:.2f}")
    print("Read-only: ChromaDB and PostgreSQL are not modified.")

    total = len(QUERIES)
    passed = 0
    reference_hits = 0

    for index, query in enumerate(QUERIES, 1):
        print("\n" + "-" * 78)
        print(f"TEST {index}/{total}: {query}")

        candidates = search_knowledge(query=query, top_k=15)
        selected = _select_relevant_chunks(
            candidates=candidates,
            top_k=5,
            min_similarity=TOP_MATCH_THRESHOLD,
        )

        target_results = [item for item in selected if item.get("title") == TARGET_TITLE]
        reference_results = [
            item for item in selected
            if (item.get("section_title") or "").strip().lower() in REFERENCE_SECTIONS
        ]
        reference_hits += len(reference_results)

        print(f"Candidates returned: {len(candidates)}")
        print(f"Chunks selected: {len(selected)}")
        print(f"Amniocentesis chunks selected: {len(target_results)}")

        for rank, item in enumerate(selected, 1):
            print(f"\n  Result {rank}")
            print(f"  Title: {item.get('title')}")
            print(f"  Section: {item.get('section_title')}")
            print(f"  Similarity: {item.get('similarity', 0):.4f}")
            print(f"  Source: {item.get('source_key')}")
            print(f"  Content: {(item.get('content') or '')[:260].replace(chr(10), ' ')}")

        query_passed = bool(target_results) and not reference_results
        passed += int(query_passed)
        print("\nResult:", "PASS" if query_passed else "CHECK")
        if not target_results:
            print("Reason: No selected Amniocentesis chunk passed the existing relevance gates.")
        if reference_results:
            print("Reason: A reference-only section appeared in selected results.")

    print("\n" + "=" * 78)
    print("SUMMARY")
    print("=" * 78)
    print(f"Queries passing: {passed}/{total}")
    print(f"Reference-only chunks selected: {reference_hits}")
    print("Note: This is a focused retrieval smoke test, not a replacement for the 30-case baseline evaluation.")
    return 0 if reference_hits == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
