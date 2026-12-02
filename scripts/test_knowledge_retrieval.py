
import sys
from pathlib import Path

# Add project root to Python import path
PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from app.services.smart_report.knowledge.retriever import search_knowledge
from app.services.smart_report.knowledge.vector_store import get_collection_count


def main():
    print("=" * 60)
    print("MEDICAL KNOWLEDGE RETRIEVAL TEST")
    print("=" * 60)

    print(f"\nChromaDB records: {get_collection_count()}")

    queries = [
        "What is a 17-hydroxyprogesterone test?",
        "What happens when acetaminophen levels are high?",
        "What are acid-fast bacillus tests used for?",
        "What does an ACTH blood test measure?",
    ]

    for query in queries:
        print("\n" + "=" * 60)
        print(f"QUERY: {query}")
        print("=" * 60)

        results = search_knowledge(query, top_k=3)

        if not results:
            print("No results found.")
            continue

        for index, result in enumerate(results, 1):
            print(f"\nResult {index}")
            print(f"Title: {result['title']}")
            print(f"Section: {result['section_title']}")
            print(f"Similarity: {result['similarity']:.4f}")
            print(f"Source: {result['source_key']}")
            print(f"Content:\n{result['content'][:500]}")


if __name__ == "__main__":
    main()
