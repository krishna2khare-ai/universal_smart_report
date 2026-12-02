
from __future__ import annotations

import sys
from pathlib import Path
import json

PROJECT_ROOT = Path(__file__).resolve().parents[1]

if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.services.smart_report.knowledge.rag_pipeline import (
    ask_medical_question,
)


TEST_QUERIES = [
    "What is a 17-hydroxyprogesterone test?",
    "What happens when acetaminophen levels are high?",
    "What are acid-fast bacillus tests used for?",
    "What does an ACTH blood test measure?",
    "What is the normal hemoglobin level?",
]


def main():
    print("\n" + "=" * 65)
    print("UNIVERSAL SMART REPORT GENERATOR")
    print("RAG PIPELINE EVALUATION")
    print("=" * 65)

    for index, question in enumerate(TEST_QUERIES, 1):

        print("\n" + "=" * 65)
        print(f"TEST {index}/{len(TEST_QUERIES)}")
        print("=" * 65)

        print(f"\nQUESTION: {question}")

        try:
            result = ask_medical_question(
                question=question,
                top_k=5,
            )

            print("\nSTATUS:", result.get("status"))
            print("CANDIDATE CHUNKS:", result.get("candidate_chunks"))
            print("SELECTED CHUNKS:", result.get("retrieved_chunks"))

            print("\nANSWER:")
            print(result.get("answer"))

            print("\nSOURCES:")

            for source in result.get("sources", []):
                print(
                    f"{source.get('reference')} "
                    f"{source.get('title')} | "
                    f"{source.get('section')} | "
                    f"Similarity: {source.get('similarity')}"
                )
                print(f"URL: {source.get('url')}")

            print("\nCITATION VALIDATION:")
            print(
                json.dumps(
                    result.get("citation_validation"),
                    indent=2,
                )
            )

        except Exception as exc:
            print("\nTEST FAILED:")
            print(f"{type(exc).__name__}: {exc}")

    print("\n" + "=" * 65)
    print("RAG PIPELINE TESTING COMPLETED")
    print("=" * 65)


if __name__ == "__main__":
    main()
