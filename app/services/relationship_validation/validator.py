
from app.services.relationship_validation.candidate_generator import (
    generate_relationship_candidates,
)
from app.services.relationship_validation.relationship_analyzer import (
    analyze_relationship,
)


def validate_database_relationships(
    engine,
    profiling_report: dict,
    max_candidates: int = 60,
) -> dict:
    candidates = generate_relationship_candidates(
        profiling_report=profiling_report,
        max_candidates=max_candidates,
    )

    validated = []
    failed_checks = 0

    for candidate in candidates:
        try:
            result = analyze_relationship(engine, candidate)
            validated.append(result)
        except Exception:
            # Do not expose SQL errors, connection details or source data.
            failed_checks += 1

    validated.sort(
        key=lambda item: (
            item["validation"]["status"] == "STRONG_CANDIDATE",
            item["validation"]["match_rate"],
            item["candidate_score"],
        ),
        reverse=True,
    )

    strong = sum(
        item["validation"]["status"] == "STRONG_CANDIDATE"
        for item in validated
    )
    review = sum(
        item["validation"]["status"] == "REVIEW_REQUIRED"
        for item in validated
    )
    weak = sum(
        item["validation"]["status"] in {
            "WEAK_CANDIDATE",
            "INSUFFICIENT_DATA",
        }
        for item in validated
    )

    return {
        "status": "COMPLETED",
        "summary": {
            "candidates_generated": len(candidates),
            "relationships_checked": len(validated),
            "strong_candidates": strong,
            "review_required": review,
            "weak_or_insufficient": weak,
            "failed_checks": failed_checks,
        },
        "relationships": validated,
        "note": (
            "Relationships are inferred from semantic roles and aggregate "
            "key matching. They are candidates, not confirmed database "
            "constraints. Review is required before using them for "
            "patient-level report retrieval."
        ),
    }
