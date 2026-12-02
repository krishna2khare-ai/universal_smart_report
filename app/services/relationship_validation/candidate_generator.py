from itertools import product

MAX_CANDIDATES = 60

# Generic semantic relationship model. No source-specific table names or
# identifier formats are assumed.
RELATIONSHIP_RULES = {
    ("patient", "result"): {"patient_identifier"},
    ("patient", "order"): {"patient_identifier"},
    ("test_catalogue", "result"): {"test_code"},
    ("test_catalogue", "order"): {"test_code"},
    ("test_catalogue", "reference_range"): {"test_code"},
    ("order", "result"): {"order_identifier", "sample_identifier"},
}

MIN_OBJECT_CONFIDENCE = 0.35
MIN_COLUMN_CONFIDENCE = 0.65
MIN_TYPE_COMPATIBILITY = 0.70
MAX_QUALITY_PENALTY = 0.15


def _role_confidence(candidates: list[dict], role: str) -> float:
    for candidate in candidates or []:
        if candidate.get("role") == role:
            return float(candidate.get("confidence", 0) or 0)
    return 0.0


def _column_role_confidence(column: dict, role: str) -> float:
    return _role_confidence(column.get("candidate_roles", []), role)


def _column_compatibility(column: dict, role: str) -> float:
    for candidate in column.get("candidate_roles", []) or []:
        if candidate.get("role") == role:
            return float(candidate.get("data_type_compatibility", 0) or 0)
    return 0.0


def _object_role_confidence(obj: dict, role: str) -> float:
    return _role_confidence(obj.get("candidate_roles", []), role)


def _is_eligible_object(obj: dict) -> bool:
    if obj.get("type") not in {"table", "view"}:
        return False

    quality = obj.get("quality_signals", {}) or {}

    # Exclude objects explicitly marked as temporary or backup/archive.
    # These are generic metadata signals, not source-specific names.
    if quality.get("temporary_indicator") or quality.get("backup_indicator"):
        return False

    penalty = float(quality.get("quality_penalty", 0) or 0)
    return penalty <= MAX_QUALITY_PENALTY


def _build_object_columns(
    obj: dict,
    allowed_roles: set[str],
    object_role: str,
    object_confidence: float,
) -> list[dict]:
    primary_keys = set(obj.get("primary_key", []) or [])
    output = []

    for column in obj.get("column_profiles", []) or []:
        name = column.get("column_name")
        if not name:
            continue

        for role in allowed_roles:
            confidence = _column_role_confidence(column, role)
            compatibility = _column_compatibility(column, role)

            if confidence < MIN_COLUMN_CONFIDENCE:
                continue
            if compatibility < MIN_TYPE_COMPATIBILITY:
                continue

            output.append({
                "schema": obj.get("schema"),
                "table": obj.get("name"),
                "object_type": obj.get("type"),
                "object_role": object_role,
                "object_confidence": object_confidence,
                "column": name,
                "semantic_role": role,
                "column_confidence": confidence,
                "data_type": column.get("data_type"),
                "data_type_category": column.get("data_type_category"),
                "is_primary_key": name in primary_keys,
                "quality_penalty": float(
                    (obj.get("quality_signals", {}) or {}).get(
                        "quality_penalty", 0
                    ) or 0
                ),
            })

    return output


def generate_relationship_candidates(
    profiling_report: dict,
    max_candidates: int = MAX_CANDIDATES,
) -> list[dict]:
    """Generate generic directional parent-child candidates.

    Candidate generation uses semantic evidence only. Actual uniqueness,
    null rates and key coverage are measured by relationship_analyzer.py.
    """
    if max_candidates <= 0:
        return []

    objects_by_role: dict[str, list[dict]] = {}
    relevant_roles = {
        role
        for pair in RELATIONSHIP_RULES
        for role in pair
    }

    for obj in profiling_report.get("profiled_objects", []) or []:
        if not _is_eligible_object(obj):
            continue

        for role in relevant_roles:
            confidence = _object_role_confidence(obj, role)
            if confidence >= MIN_OBJECT_CONFIDENCE:
                objects_by_role.setdefault(role, []).append({
                    "object": obj,
                    "confidence": confidence,
                })

    candidates = []

    for (parent_role, child_role), allowed_roles in RELATIONSHIP_RULES.items():
        for parent_entry, child_entry in product(
            objects_by_role.get(parent_role, []),
            objects_by_role.get(child_role, []),
        ):
            parent_obj = parent_entry["object"]
            child_obj = child_entry["object"]

            if (
                parent_obj.get("schema"), parent_obj.get("name")
            ) == (
                child_obj.get("schema"), child_obj.get("name")
            ):
                continue

            parent_columns = _build_object_columns(
                parent_obj, allowed_roles, parent_role,
                parent_entry["confidence"],
            )
            child_columns = _build_object_columns(
                child_obj, allowed_roles, child_role,
                child_entry["confidence"],
            )

            for parent, child in product(parent_columns, child_columns):
                if parent["semantic_role"] != child["semantic_role"]:
                    continue

                parent_type = parent.get("data_type_category")
                child_type = child.get("data_type_category")
                if parent_type and child_type and parent_type != child_type:
                    continue

                # PK evidence helps ranking but is not mandatory: some
                # valid catalogues have unique keys without declared PKs.
                score = (
                    parent["object_confidence"] * 0.20
                    + parent["column_confidence"] * 0.25
                    + child["object_confidence"] * 0.20
                    + child["column_confidence"] * 0.20
                    + (0.10 if parent["is_primary_key"] else 0.0)
                    - parent["quality_penalty"] * 0.5
                    - child["quality_penalty"] * 0.5
                    - (0.05 if parent["object_type"] == "view" else 0.0)
                    - (0.025 if child["object_type"] == "view" else 0.0)
                )

                candidates.append({
                    "parent": parent,
                    "child": child,
                    "parent_object_role": parent_role,
                    "child_object_role": child_role,
                    "semantic_role": parent["semantic_role"],
                    "candidate_score": round(max(0.0, min(score, 1.0)), 4),
                })

    # Deduplicate before limiting. Keep the strongest semantic direction
    # when the same physical column pair is discovered through multiple roles.
    candidates.sort(
        key=lambda item: (
            item["parent"]["is_primary_key"],
            item["candidate_score"],
        ),
        reverse=True,
    )

    unique = []
    seen = set()

    for candidate in candidates:
        p, c = candidate["parent"], candidate["child"]
        key = (
            p["schema"], p["table"], p["column"],
            c["schema"], c["table"], c["column"],
            candidate["semantic_role"],
        )
        if key in seen:
            continue
        seen.add(key)
        unique.append(candidate)

    return unique[:max_candidates]
