
from __future__ import annotations

import json
import sys
from pathlib import Path
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parents[1]

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.services.smart_report.knowledge.retriever import search_knowledge
from app.services.smart_report.knowledge.rag_pipeline import (
    TOP_MATCH_THRESHOLD,
    _select_relevant_chunks,
)

CASES_PATH = ROOT / "data" / "evaluation" / "rag_eval_cases.json"
REPORT_DIR = ROOT / "data" / "evaluation" / "reports"

CANDIDATE_SIZES = [15, 20, 30, 40]
SELECTED_TOP_K = 5
MAX_CANDIDATES = max(CANDIDATE_SIZES)


def calculate_metrics(rows):
    total_relevant = 0
    total_selected = 0
    total_available_relevant = 0

    correct = 0

    for row in rows:
        total_relevant += row["relevant_selected"]
        total_selected += row["selected_count"]
        total_available_relevant += row["relevant_available"]

        if row["passed"]:
            correct += 1

    precision = (
        total_relevant / total_selected
        if total_selected else 0.0
    )

    recall = (
        total_relevant / total_available_relevant
        if total_available_relevant else 0.0
    )

    f1 = (
        2 * precision * recall / (precision + recall)
        if precision + recall else 0.0
    )

    accuracy = correct / len(rows) if rows else 0.0

    return {
        "passed": correct,
        "total_cases": len(rows),
        "precision": round(precision, 3),
        "recall_within_candidates": round(recall, 3),
        "f1": round(f1, 3),
        "decision_accuracy": round(accuracy, 3),
        "average_selected_chunks": round(
            sum(r["selected_count"] for r in rows) / len(rows), 2
        ) if rows else 0,
    }


def main():
    cases = json.loads(CASES_PATH.read_text(encoding="utf-8"))

    # Retrieve once per question. Every candidate-size experiment
    # uses the same original ranked result list.
    cached_results = []

    print("Retrieving candidate lists once...")

    for index, case in enumerate(cases, start=1):
        candidates = search_knowledge(
            case["query"],
            top_k=MAX_CANDIDATES,
        )

        cached_results.append({
            "case": case,
            "candidates": candidates,
        })

        print(f"Retrieved {index}/{len(cases)}")

    all_results = {}

    for candidate_size in CANDIDATE_SIZES:
        rows = []

        for item in cached_results:
            case = item["case"]
            candidates = item["candidates"][:candidate_size]

            selected = _select_relevant_chunks(
                candidates=candidates,
                top_k=SELECTED_TOP_K,
                min_similarity=TOP_MATCH_THRESHOLD,
            )

            expected = set(case["expected_documents"])
            selected_titles = [
                chunk.get("title") for chunk in selected
            ]

            relevant_selected = sum(
                1 for title in selected_titles if title in expected
            )

            relevant_available = sum(
                1 for chunk in candidates
                if chunk.get("title") in expected
            )

            expected_abstain = bool(case["should_abstain"])
            predicted_abstain = len(selected) == 0

            passed = expected_abstain == predicted_abstain

            if expected:
                passed = passed and relevant_selected > 0

            rows.append({
                "id": case["id"],
                "query": case["query"],
                "expected_documents": list(expected),
                "retrieved_documents": selected_titles,
                "candidate_count": len(candidates),
                "selected_count": len(selected),
                "relevant_selected": relevant_selected,
                "relevant_available": relevant_available,
                "expected_abstain": expected_abstain,
                "predicted_abstain": predicted_abstain,
                "passed": passed,
            })

        all_results[str(candidate_size)] = {
            "summary": calculate_metrics(rows),
            "cases": rows,
        }

    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "experiment": "Current chunk selection with different candidate sizes",
        "candidate_sizes": CANDIDATE_SIZES,
        "selected_top_k": SELECTED_TOP_K,
        "selection_threshold": TOP_MATCH_THRESHOLD,
        "same_candidates_used_for_all_sizes": True,
        "results": all_results,
    }

    REPORT_DIR.mkdir(parents=True, exist_ok=True)

    output = REPORT_DIR / "candidate_size_comparison.json"

    output.write_text(
        json.dumps(report, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )

    print("\n" + "=" * 65)
    print("CANDIDATE SIZE COMPARISON")
    print("=" * 65)

    for size, result in all_results.items():
        summary = result["summary"]

        print(f"\nCANDIDATES: {size}")
        print(f"Passed: {summary['passed']}/{summary['total_cases']}")
        print(f"Precision: {summary['precision']}")
        print(f"Recall: {summary['recall_within_candidates']}")
        print(f"F1: {summary['f1']}")
        print(f"Decision accuracy: {summary['decision_accuracy']}")
        print(
            "Average selected chunks:",
            summary["average_selected_chunks"],
        )

    print("\nReport saved:", output)


if __name__ == "__main__":
    main()
