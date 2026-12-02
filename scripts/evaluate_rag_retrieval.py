"""Evaluate the retrieval that generate-from-file really uses (FR-RAG-01).

Runs ``retrieve_for_observation`` - the function behind
``rag_report_integration.attach_rag_explanations`` - over:
  * the 40 tests of sample S1 (test name, specimen, panel and normalized names
    only, read from the hand-verified answer key; values and patient fields are
    never read), and
  * the 12 tests the owner listed as missing knowledge (owner wording).
Each result is compared with hand-labelled gold documents
(tests/retrieval/fixtures/retrieval_eval_gold.json) and classified for the
knowledge-coverage report (FR-KNOW-01/02). Read-only: Chroma is opened with
get_collection and queried; nothing is written to any database.

Optional ``--llm-sample N`` sends N covered tests through the full explanation
path with SYNTHETIC values (never S1's values) to check grounding/citations.

PowerShell:
    $env:PYTHONPATH = "."
    $env:CHROMA_DB_PATH = "data\\vector_db\\chroma"
    python scripts\\evaluate_rag_retrieval.py --output-dir data\\evaluation\\reports
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.services.smart_report.knowledge.corpus import KnowledgeCorpus, load_corpus  # noqa: E402
from app.services.smart_report.knowledge.curated_links import match_concept, normalize_term  # noqa: E402
from app.services.smart_report.knowledge.retrieval_context import (  # noqa: E402
    RetrievalContext,
    context_from_observation,
)
from app.services.smart_report.knowledge.retriever_hybrid import retrieve_for_observation  # noqa: E402

GOLD_PATH = ROOT / "tests" / "retrieval" / "fixtures" / "retrieval_eval_gold.json"
S1_KEY_NAME = "S1_58c919b7.expected.json"

_MEASUREMENT = {"percent": "PERCENT", "absolute": "ABSOLUTE_COUNT"}

# Single words too generic to count as a mention of a specific test.
_GENERIC_WORDS = {
    "volume", "colour", "color", "appearance", "bacteria", "casts", "cast", "protein", "proteins",
    "glucose", "blood", "reaction", "platelets", "ketones", "bilirubin", "sugar", "crystals",
}


class CoverageClass:
    COVERED_APPROVED = "COVERED_APPROVED"
    MISSING_KNOWLEDGE = "MISSING_KNOWLEDGE"
    MISSING_KNOWLEDGE_INCIDENTAL_MENTION = "MISSING_KNOWLEDGE_INCIDENTAL_MENTION_ONLY"
    INCORRECT_RETRIEVAL = "INCORRECT_RETRIEVAL"


NOT_DETERMINABLE_WITHOUT_POSTGRES = [
    "EXISTS_BUT_NOT_INDEXED (PostgreSQL chunk not in Chroma)",
    "EXISTS_BUT_NOT_APPROVED (PostgreSQL review status)",
]


def default_storage_dir() -> Path:
    try:
        from app.core.paths import storage_dir  # owned by lane sr-extract
        return Path(storage_dir())
    except ImportError:
        configured = os.getenv("SMART_REPORT_STORAGE_DIR", "").strip()
        return Path(configured) if configured else ROOT / "storage"


def load_s1_cases(key_path: Path) -> list[dict[str, Any]]:
    """Test identity only: name, specimen, panel, section, normalized names."""
    key = json.loads(key_path.read_text(encoding="utf-8"))
    cases = []
    for number, item in enumerate(key["observations"], 1):
        names = item.get("normalized_name_any_of") or []
        cases.append({
            "case_id": f"S1-{number:02d}",
            "source": "S1",
            "observation": {
                "original_test_name": item["test_name"],
                "normalized_test_name": names[0] if names else None,
                "specimen": item.get("specimen"),
                "panel": (item.get("panel_any_of") or [None])[0],
                "measurement_type": _MEASUREMENT.get(item.get("kind") or ""),
                "section_path": [part.strip() for part in (item.get("section") or "").split(">") if part.strip()],
            },
            "gold_names": names,
        })
    return cases


def load_owner_cases(gold: dict[str, Any]) -> list[dict[str, Any]]:
    cases = []
    for number, item in enumerate(gold["owner_missing_knowledge_cases"], 1):
        cases.append({
            "case_id": f"OWNER-{number:02d}",
            "source": "owner list of 12",
            # No normalized name: proves the owner wording alone is handled.
            "observation": {
                "original_test_name": item["original_test_name"],
                "specimen": item["specimen"],
                "panel": item["panel"],
            },
            "gold_names": [item["gold"]],
        })
    return cases


def gold_entry(names: list[str], gold: dict[str, Any]) -> dict[str, Any] | None:
    keys = {normalize_term(name) for name in names}
    for entry in gold["concepts"]:
        if keys & {normalize_term(name) for name in entry["match_any"]}:
            return entry
    return None


def mention_scan(corpus: KnowledgeCorpus, context: RetrievalContext) -> list[str]:
    """Documents whose text names this test (distinctive terms only).

    Known conflations (curated never_documents, e.g. 'Procalcitonin Test' for
    plateletcrit 'PCT') are not mentions of this test and are skipped.
    """
    concept = match_concept(context)
    excluded = set(concept.never_documents) if concept else set()
    terms = []
    for term in context.test_terms():
        key = normalize_term(term)
        words = key.split()
        if len(words) >= 2 or (len(key) >= 3 and key not in _GENERIC_WORDS):
            terms.append(key)
    if not terms:
        return []
    pattern = re.compile(r"\b(?:" + "|".join(re.escape(term) for term in terms) + r")\b")
    hits = []
    for document_key, chunks in corpus.documents().items():
        if document_key in excluded:
            continue
        if any(pattern.search(normalize_term(chunk.content)) for chunk in chunks):
            hits.append(chunks[0].title)
    return sorted(hits)


def evaluate_case(case: dict[str, Any], gold: dict[str, Any], corpus: KnowledgeCorpus) -> dict[str, Any]:
    context = context_from_observation(case["observation"])
    outcome = retrieve_for_observation(context, corpus=corpus)
    without_curated = retrieve_for_observation(context, corpus=corpus, use_curated_links=False)
    entry = gold_entry(case["gold_names"], gold)

    test_documents = sorted({item["title"] for item in outcome.selected if item["relevance_tier"] == "TEST"})
    acceptable = set((entry or {}).get("acceptable", []))
    expect_gap = bool(entry and entry.get("expect_gap"))
    semantic_top = outcome.top_semantic[0]["title"] if outcome.top_semantic else None

    if outcome.has_relevant_knowledge:
        correct = None if entry is None else (not expect_gap and set(test_documents) <= acceptable)
        coverage = CoverageClass.COVERED_APPROVED if correct is not False else CoverageClass.INCORRECT_RETRIEVAL
        mentions = []
    else:
        correct = None if entry is None else expect_gap
        mentions = mention_scan(corpus, context)
        coverage = (CoverageClass.MISSING_KNOWLEDGE_INCIDENTAL_MENTION if mentions
                    else CoverageClass.MISSING_KNOWLEDGE)

    return {
        "case_id": case["case_id"],
        "source": case["source"],
        "test_name": context.display_name,
        "normalized_test_name": context.normalized_test_name,
        "specimen": context.specimen.value if context.specimen else None,
        "panel": context.panel,
        "curated_concept": outcome.concept,
        "relevant_source_found": outcome.has_relevant_knowledge,
        "primary_document": outcome.primary_document,
        "test_documents": test_documents,
        "panel_documents": sorted({item["title"] for item in outcome.selected if item["relevance_tier"] == "PANEL"}),
        "relevance_basis": sorted({item["relevance_basis"] for item in outcome.selected}),
        "selected_chunk_ids": [item["chunk_id"] for item in outcome.selected],
        "gold_acceptable": sorted(acceptable),
        "gold_expect_gap": expect_gap,
        "correct": correct,
        "coverage_class": coverage,
        "not_determinable_without_postgresql": NOT_DETERMINABLE_WITHOUT_POSTGRES if not outcome.has_relevant_knowledge else [],
        "incidental_mentions": mentions,
        "gap_note": outcome.concept_gap_note,
        "found_without_curated_links": without_curated.has_relevant_knowledge,
        "similarity_only_top1": semantic_top,
        "similarity_only_top1_acceptable": (semantic_top in acceptable) if entry and not expect_gap else None,
        "rejection_counts": outcome.rejection_counts,
        "warnings": outcome.warnings,
    }


def llm_sample(rows: list[dict[str, Any]], cases: list[dict[str, Any]], count: int) -> list[dict[str, Any]]:
    """Full explanation path on SYNTHETIC values for a handful of covered tests."""
    from app.services.smart_report.generation.rag_report_integration import attach_rag_explanations

    by_id = {case["case_id"]: case for case in cases}
    chosen = [row for row in rows if row["relevant_source_found"]][:count]
    results = []
    for number, row in enumerate(chosen, 1):
        observation = dict(by_id[row["case_id"]]["observation"])
        observation["range_comparison"] = "UNCLASSIFIED"
        payload = {
            "patient_metadata": {"patient_name": "SYNTHETIC PATIENT 01", "patient_id": "SYN-000001"},
            "source_document": {"document_id": "synthetic-eval"},
            "hierarchy": {"standalone_tests": [{"results": [{
                "integration_identity": f"synthetic:{number}",
                "semantic_values": {"test_name": observation["original_test_name"],
                                    "result_value": "SYNTHETIC-VALUE", "unit": None,
                                    "reference_range": None},
                "observation": observation,
            }]}]},
        }
        record = attach_rag_explanations(payload)["test_explanations"][0]
        results.append({
            "case_id": row["case_id"],
            "test_name": row["test_name"],
            "explanation_status": record["explanation_status"],
            "unavailable_reason": record.get("unavailable_reason"),
            "citation_validation": record.get("citation_validation"),
            "safety_violations": record.get("safety_violations"),
            "sources": [(s["reference"], s["title"], s["cited"]) for s in record.get("sources", [])],
            "explanation": record["explanation"],
        })
    return results


def summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
    s1 = [row for row in rows if row["source"] == "S1"]
    labelled = [row for row in s1 if row["correct"] is not None]
    similarity_scored = [row for row in s1 if row["similarity_only_top1_acceptable"] is not None]
    return {
        "s1_tests": len(s1),
        "s1_relevant_source_found": sum(row["relevant_source_found"] for row in s1),
        "s1_no_relevant_source": sum(not row["relevant_source_found"] for row in s1),
        "s1_correct_against_gold": sum(bool(row["correct"]) for row in labelled),
        "s1_labelled": len(labelled),
        "s1_incorrect_retrieval": sum(row["coverage_class"] == CoverageClass.INCORRECT_RETRIEVAL for row in s1),
        "s1_found_only_via_curated_link": sum(
            row["relevant_source_found"] and not row["found_without_curated_links"] for row in s1),
        "s1_similarity_only_top1_acceptable": sum(bool(row["similarity_only_top1_acceptable"]) for row in similarity_scored),
        "s1_similarity_only_scored": len(similarity_scored),
        # Proxy for the pre-fix behaviour: taking the top semantic hit as the source
        # is wrong for every gap test (nothing is about it) plus covered misses.
        "s1_similarity_only_top1_wrong_total": sum(
            row["similarity_only_top1_acceptable"] is False
            or (row["gold_expect_gap"] and row["similarity_only_top1"] is not None)
            for row in s1),
        "coverage_classes_s1": dict(Counter(row["coverage_class"] for row in s1)),
        "owner_12_still_missing": sum(
            not row["relevant_source_found"] for row in rows if row["source"] != "S1"),
    }


def to_markdown(report: dict[str, Any]) -> str:
    summary = report["summary"]
    lines = [
        "# Knowledge retrieval evaluation (production path)",
        "",
        f"Generated {report['generated_at']}. Function: `{report['function']}`. Chroma: `{report['chroma_path']}`.",
        "",
        "## Summary",
        "",
    ]
    lines += [f"- {key}: {value}" for key, value in summary.items()]
    lines += ["", "PostgreSQL was not consulted: " + "; ".join(NOT_DETERMINABLE_WITHOUT_POSTGRES)
              + " cannot be determined for the gaps below.", "",
              "## Per test", "",
              "| Case | Test (as printed) | Specimen | Relevant source | Primary document | Coverage | Gold OK | Similarity-only top-1 |",
              "|---|---|---|---|---|---|---|---|"]
    for row in report["cases"]:
        lines.append("| {case_id} | {test_name} | {specimen} | {found} | {primary} | {coverage} | {ok} | {top1} |".format(
            case_id=row["case_id"], test_name=row["test_name"].replace("|", "/"), specimen=row["specimen"],
            found="yes" if row["relevant_source_found"] else "no", primary=row["primary_document"] or "-",
            coverage=row["coverage_class"] + (" (" + ", ".join(row["incidental_mentions"]) + ")" if row["incidental_mentions"] else ""),
            ok={True: "yes", False: "NO", None: "-"}[row["correct"]], top1=row["similarity_only_top1"] or "-",
        ))
    if report.get("llm_sample"):
        lines += ["", "## LLM sample (synthetic values)", ""]
        for item in report["llm_sample"]:
            lines.append(f"- {item['case_id']} {item['test_name']}: {item['explanation_status']}"
                         f" {item.get('unavailable_reason') or ''} citations={item.get('citation_validation')}")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--answer-key", type=Path, default=None,
                        help=f"S1 answer key (default <storage>/validation/expected/{S1_KEY_NAME})")
    parser.add_argument("--output-dir", type=Path, default=ROOT / "data" / "evaluation" / "reports")
    parser.add_argument("--llm-sample", type=int, default=0, help="explain N covered tests with the real LLM")
    parser.add_argument("--env-file", type=Path, default=None, help="dotenv file holding GROQ_API_KEY")
    args = parser.parse_args(argv)

    key_path = args.answer_key or default_storage_dir() / "validation" / "expected" / S1_KEY_NAME
    if not key_path.is_file():
        print(f"S1 answer key not found: {key_path}", file=sys.stderr)
        return 2

    gold = json.loads(GOLD_PATH.read_text(encoding="utf-8"))
    cases = load_s1_cases(key_path) + load_owner_cases(gold)
    corpus = load_corpus()
    rows = [evaluate_case(case, gold, corpus) for case in cases]

    from app.services.smart_report.knowledge.vector_store import chroma_db_path

    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "function": "app.services.smart_report.knowledge.retriever_hybrid.retrieve_for_observation",
        "chroma_path": str(chroma_db_path()),
        "chunks_in_store": len(corpus.chunks),
        "documents_in_store": len(corpus.documents()),
        "summary": summarize(rows),
        "cases": rows,
    }

    if args.llm_sample:
        if args.env_file:
            from dotenv import load_dotenv
            load_dotenv(args.env_file)
        report["llm_sample"] = llm_sample(rows, cases, args.llm_sample)

    args.output_dir.mkdir(parents=True, exist_ok=True)
    (args.output_dir / "rag_retrieval_evaluation.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    (args.output_dir / "rag_retrieval_evaluation.md").write_text(to_markdown(report), encoding="utf-8")

    for key, value in report["summary"].items():
        print(f"{key}: {value}")
    print("Report:", args.output_dir / "rag_retrieval_evaluation.md")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
