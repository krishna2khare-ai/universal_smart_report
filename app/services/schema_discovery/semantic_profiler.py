
import re
from collections import Counter
from typing import Any


# ---------------------------------------------------------
# 1. SEMANTIC COLUMN ALIASES
# ---------------------------------------------------------
# These aliases describe common database terminology.
# They are not tied to any particular database or table.

COLUMN_ROLE_ALIASES = {
    "patient_identifier": {
        "pid", "patientid", "personid", "mrn", "mrno",
        "mrdno", "registrationno", "regno",
        "patientnumber", "personnumber", "patientidentifier",
    },
    "patient_name": {
        "pname", "patientname", "personname",
        "fullname", "individualname",
    },
    "age": {
        "age", "ageyear", "ageyears", "ageyr",
        "ageinyears", "patientage", "ageyer",
    },
    "sex": {
        "sex", "gender", "biologicalsex",
    },
    "test_code": {
        "testcode", "investigationcode", "servicecode",
        "procedurecode", "analytecode", "loinc",
        "observationcode",
    },
    "test_name": {
        "testname", "investigationname", "servicename",
        "procedurename", "analytename", "componentname",
        "observationname",
    },
    "result_value": {
        "result", "resultvalue", "observationvalue",
        "numericresult", "testresult", "value",
        "reportedvalue",
    },
    "unit": {
        "unit", "units", "resultunit", "unitcode",
        "measurementunit", "ucum",
    },
    "reference_range": {
        "range", "referencerange", "normalrange",
        "mrange", "frange", "crange", "vrange",
        "biologicalreferencerange",
    },
    "lower_reference_limit": {
        "min", "minimum", "minvalue", "low",
        "lowerlimit", "lowerrange", "lowerbound",
        "referencelowerlimit",
        "mmin", "fmin", "cmin", "vmin",
    },
    "upper_reference_limit": {
        "max", "maximum", "maxvalue", "high",
        "upperlimit", "upperrange", "upperbound",
        "referenceupperlimit",
        "mmax", "fmax", "cmax", "vmax",
    },
    "result_date": {
        "resultdate", "observationdate", "reportdate",
        "testdate", "collectiondate", "sampledate",
        "createdat", "performeddate",
    },
    "order_identifier": {
        "orderid", "orderno", "ordernumber", "orno", "orno1", "orno2",
        "orderreference", "accessionnumber", "requisitionid", "requestid",
        "laborderid", "nextno",  # LIS order-sequence identifier
    },
    # A case/context identifier can link a result row to its profile/order row
    # even when the source uses different order-number fields on each row.
    "case_identifier": {
        "cid", "caseid", "caseidentifier", "encounterid", "encounterno",
    },
    
    "profile_identifier": {
        "profileid", "profilecode", "panelid",
        "panelcode", "groupcode",
    },
    "parent_test_identifier": {
        "parenttestid", "parenttestcode",
        "parentcode", "parentinvestigationcode",
    },
    "sample_identifier": {
        "sampleid", "specimenid", "specimennumber",
        "samplenumber", "accessionid",
    },
    "result_status": {
        "resultstatus", "status", "verificationstatus",
        "approvalstatus", "reportstatus",
    },
}


# Prefixes frequently used for source-system column naming.
# Both the complete column name and the suffix are checked.
GENERIC_PREFIXES = {
    "cf", "nf", "df", "lf", "dt", "is", "fl",
}


# ---------------------------------------------------------
# 2. DATA TYPE EXPECTATIONS
# ---------------------------------------------------------

NUMERIC_ROLES = {
    "age",
    "result_value",
    "lower_reference_limit",
    "upper_reference_limit",
}

DATE_ROLES = {
    "result_date",
}

STRING_ROLES = {
    "patient_name",
    "test_name",
    "unit",
    "reference_range",
    "result_status",
}

IDENTIFIER_ROLES = {
    "patient_identifier",
    "test_code",
    "order_identifier",
    "case_identifier",
    "profile_identifier",
    "parent_test_identifier",
    "sample_identifier",
}


# ---------------------------------------------------------
# 3. GENERAL UTILITIES
# ---------------------------------------------------------

def normalize_name(value: str) -> str:
    """
    Normalise a database identifier without making
    assumptions about the source database.
    """
    return re.sub(r"[^a-z0-9]", "", str(value).lower())


def get_column_name_forms(column_name: str) -> set[str]:
    """
    Generate safe comparison forms.

    Example:
        CF_PNAME -> {cfpname, pname}

    Only recognised generic prefixes are stripped.
    """
    original = str(column_name).strip().lower()
    full_name = normalize_name(original)

    forms = {full_name}

    if "_" in original:
        prefix, suffix = original.split("_", 1)

        if prefix.lower() in GENERIC_PREFIXES:
            forms.add(normalize_name(suffix))

    return forms


def identify_column_roles(column_name: str) -> list[str]:
    """
    Match a column against exact semantic aliases.
    No arbitrary substring matching is performed.
    """
    forms = get_column_name_forms(column_name)

    matches = []

    for role, aliases in COLUMN_ROLE_ALIASES.items():
        if forms.intersection(aliases):
            matches.append(role)

    return matches


def classify_data_type(data_type: str) -> str:
    """
    Classify common SQL data types into broad categories.
    """
    value = str(data_type).lower()

    if any(x in value for x in [
        "date", "time", "timestamp",
    ]):
        return "date"

    # Boolean/bit columns must not be treated as laboratory values.
    # SQL Server commonly represents these as BIT.
    if any(x in value for x in [
        "bool", "boolean", "bit",
    ]):
        return "boolean"

    if any(x in value for x in [
        "int", "decimal", "numeric", "float",
        "real", "double", "money", "number",
    ]):
        return "numeric"

    if any(x in value for x in [
        "char", "text", "string", "varchar",
        "nvarchar", "nchar", "clob",
    ]):
        return "string"

    if any(x in value for x in [
        "binary", "blob", "image",
    ]):
        return "binary"

    return "unknown"


def data_type_compatibility(role: str, data_type: str) -> float:
    """
    Return a compatibility score between 0 and 1.
    This is evidence, not proof of semantic meaning.
    """
    category = classify_data_type(data_type)

    if category == "unknown":
        return 0.60

    if role == "result_value":
        # Laboratory results can be numeric or textual (e.g. "< 3.0",
        # "Positive", "Trace"). Boolean status fields are not results.
        if category == "boolean":
            return 0.0
        if category in {"numeric", "string"}:
            return 1.0
        return 0.25

    if role == "age":
        # Age is sometimes stored as text in source systems.
        # Keep it as a semantic candidate; validate/parse its value later.
        if category == "numeric":
            return 1.0
        if category == "string":
            return 0.75
        return 0.25

    if role in NUMERIC_ROLES:
        return 1.0 if category == "numeric" else 0.25

    if role in DATE_ROLES:
        return 1.0 if category == "date" else 0.20

    if role in STRING_ROLES:
        return 1.0 if category == "string" else 0.65

    if role in IDENTIFIER_ROLES:
        return 0.90 if category in {
            "string", "numeric",
        } else 0.45

    return 0.60


# ---------------------------------------------------------
# 4. COLUMN PROFILING
# ---------------------------------------------------------

def profile_columns(columns: list[dict]) -> list[dict]:
    """
    Identify possible semantic roles for every column.
    """
    results = []

    for column in columns:
        name = column.get("name", "")
        data_type = column.get("data_type", "unknown")

        candidate_roles = identify_column_roles(name)

        role_candidates = []

        for role in candidate_roles:
            compatibility = data_type_compatibility(
                role,
                data_type,
            )

            # Exact alias match is strong initial evidence.
            base_score = 0.80

            score = (
                base_score * 0.70
                + compatibility * 0.30
            )

            role_candidates.append({
                "role": role,
                "confidence": round(score, 3),
                "data_type_compatibility": round(
                    compatibility, 3
                ),
            })

        role_candidates.sort(
            key=lambda item: item["confidence"],
            reverse=True,
        )

        results.append({
            "column_name": name,
            "data_type": data_type,
            "data_type_category": classify_data_type(
                data_type
            ),
            "candidate_roles": role_candidates,
        })

    return results


# ---------------------------------------------------------
# 5. TABLE NAME QUALITY SIGNALS
# ---------------------------------------------------------

def get_table_quality_signals(table_name: str) -> dict:
    """
    Detect generic table-name indicators.

    These are soft penalties only. A temporary or historical
    table can still contain valid laboratory information.
    """
    name = normalize_name(table_name)

    indicators = {
        "temporary_indicator": bool(
            re.search(r"(^tmp|temp)", name)
        ),
        "backup_indicator": any(
            word in name
            for word in ["backup", "bkp", "archive"]
        ),
        "operational_indicator": any(
            word in name
            for word in [
                "interface", "staging", "log",
                "audit", "graph",
            ]
        ),
    }

    penalty = 0.0

    if indicators["temporary_indicator"]:
        penalty += 0.10

    if indicators["backup_indicator"]:
        penalty += 0.10

    if indicators["operational_indicator"]:
        penalty += 0.05

    indicators["quality_penalty"] = penalty

    return indicators


# ---------------------------------------------------------
# 6. TABLE ROLE EVIDENCE
# ---------------------------------------------------------

TABLE_ROLE_REQUIREMENTS = {
    "patient": {
        "patient_identifier": 0.35,
        "patient_name": 0.15,
        "age": 0.10,
        "sex": 0.10,
    },
    "result": {
        "result_value": 0.35,
        "test_code": 0.20,
        "test_name": 0.10,
        "patient_identifier": 0.10,
        "result_date": 0.05,
        "unit": 0.05,
    },
    "test_catalogue": {
        "test_code": 0.35,
        "test_name": 0.35,
        "unit": 0.05,
        "reference_range": 0.05,
    },
    "reference_range": {
        "reference_range": 0.35,
        "lower_reference_limit": 0.20,
        "upper_reference_limit": 0.20,
        "test_code": 0.15,
    },
    "order": {
        "order_identifier": 0.35,
        "patient_identifier": 0.20,
        "test_code": 0.15,
        "sample_identifier": 0.10,
        "result_date": 0.05,
    },
}


TABLE_NAME_HINTS = {
    "patient": [
        "patient", "person", "individual",
    ],
    "result": [
        "result", "observation", "measurement",
    ],
    "test_catalogue": [
        "test", "investigation", "analyte",
        "procedure", "catalogue",
    ],
    "reference_range": [
        "range", "reference", "normal",
    ],
    "order": [
        "order", "request", "requisition",
        "accession",
    ],
}



def calculate_table_role_scores(
    table_name: str,
    columns: list[dict],
) -> list[dict]:
    """
    Calculate table-level semantic scores using:
    - Positive column evidence
    - Discriminative role evidence
    - Contradictory column evidence
    - Data quality indicators

    No source-specific table names are used.
    """

    column_profiles = profile_columns(columns)

    best_column_scores = {}

    for profile in column_profiles:
        for candidate in profile["candidate_roles"]:
            role = candidate["role"]

            best_column_scores[role] = max(
                best_column_scores.get(role, 0.0),
                candidate["confidence"],
            )

    table_name_normalized = normalize_name(table_name)

    quality = get_table_quality_signals(table_name)

    # Evidence that helps distinguish overlapping table roles.
    has_result_value = (
        best_column_scores.get("result_value", 0) > 0
    )
    has_patient_id = (
        best_column_scores.get("patient_identifier", 0) > 0
    )
    has_test_code = (
        best_column_scores.get("test_code", 0) > 0
    )
    has_test_name = (
        best_column_scores.get("test_name", 0) > 0
    )
    has_order_id = (
        best_column_scores.get("order_identifier", 0) > 0
    )
    has_sample_id = (
        best_column_scores.get("sample_identifier", 0) > 0
    )
    has_patient_name = (
        best_column_scores.get("patient_name", 0) > 0
    )

    role_results = []

    for table_role, requirements in (
        TABLE_ROLE_REQUIREMENTS.items()
    ):
        evidence_score = 0.0
        total_weight = sum(requirements.values())

        matched_roles = []

        for column_role, weight in requirements.items():
            score = best_column_scores.get(
                column_role, 0.0
            )

            evidence_score += score * weight

            if score > 0:
                matched_roles.append(column_role)

        if total_weight:
            evidence_score /= total_weight

        name_hint_match = any(
            hint in table_name_normalized
            for hint in TABLE_NAME_HINTS[table_role]
        )

        # Small name bonus; column evidence remains dominant.
        name_bonus = 0.05 if name_hint_match else 0.0

        role_bonus = 0.0
        role_penalty = 0.0

        if table_role == "result":
            if has_result_value and has_test_code:
                role_bonus += 0.08

            if has_result_value and has_patient_id:
                role_bonus += 0.08

            if has_result_value and has_test_name:
                role_bonus += 0.04

        elif table_role == "test_catalogue":
            # A catalogue usually defines tests rather than
            # storing patient-specific observations.
            if has_result_value and has_patient_id:
                role_penalty += 0.18
            elif has_result_value or has_patient_id:
                role_penalty += 0.08

        elif table_role == "patient":
            if has_patient_id and has_patient_name:
                role_bonus += 0.08

            if has_test_code and has_result_value:
                role_penalty += 0.10

        elif table_role == "order":
            if has_order_id and has_patient_id:
                role_bonus += 0.08

            if has_order_id and has_test_code:
                role_bonus += 0.05

            if has_sample_id:
                role_bonus += 0.03

        elif table_role == "reference_range":
            if (
                best_column_scores.get(
                    "lower_reference_limit", 0
                ) > 0
                and best_column_scores.get(
                    "upper_reference_limit", 0
                ) > 0
            ):
                role_bonus += 0.08

            if has_result_value and has_patient_id:
                role_penalty += 0.12

        final_score = (
            evidence_score * 0.90
            + name_bonus
            + role_bonus
            - role_penalty
            - quality["quality_penalty"]
        )

        final_score = max(
            0.0,
            min(1.0, final_score),
        )

        role_results.append({
            "role": table_role,
            "confidence": round(final_score, 3),
            "column_evidence_score": round(
                evidence_score, 3
            ),
            "matched_column_roles": matched_roles,
            "table_name_hint": name_hint_match,
            "discriminative_bonus": round(
                role_bonus, 3
            ),
            "contradictory_evidence_penalty": round(
                role_penalty, 3
            ),
        })

    role_results.sort(
        key=lambda item: item["confidence"],
        reverse=True,
    )

    return role_results



# ---------------------------------------------------------
# 7. CONFIDENCE LABELS
# ---------------------------------------------------------

def confidence_label(score: float) -> str:
    if score >= 0.75:
        return "HIGH"

    if score >= 0.50:
        return "MEDIUM"

    if score >= 0.30:
        return "LOW"

    return "VERY_LOW"


# ---------------------------------------------------------
# 8. DATABASE SCHEMA PROFILER
# ---------------------------------------------------------

def profile_database_schema(
    schema_report: dict,
) -> dict:
    """
    Profile discovered database tables and views.

    Input:
        Output from discover_database_schema()

    Output:
        Metadata-only semantic profiling report.
    """
    all_objects = []

    all_objects.extend(
        schema_report.get("tables", [])
    )

    all_objects.extend(
        schema_report.get("views", [])
    )

    profiled_objects = []

    role_summary = Counter()

    for database_object in all_objects:
        object_name = database_object.get(
            "name", "unknown"
        )

        columns = database_object.get(
            "columns", []
        )

        column_profiles = profile_columns(columns)

        table_role_scores = calculate_table_role_scores(
            object_name,
            columns,
        )

        # Keep all roles above a minimum evidence threshold.
        candidate_roles = []

        for role_result in table_role_scores:
            score = role_result["confidence"]

            if score >= 0.35:
                candidate_roles.append({
                    **role_result,
                    "confidence_label": confidence_label(
                        score
                    ),
                })

                role_summary[role_result["role"]] += 1

        best_role = (
            candidate_roles[0]
            if candidate_roles
            else None
        )

        quality_signals = get_table_quality_signals(
            object_name
        )

        profiled_objects.append({
            "schema": database_object.get("schema"),
            "name": object_name,
            "type": database_object.get("type"),
            "column_count": len(columns),
            "primary_key": database_object.get(
                "primary_key", []
            ),
            "foreign_keys_count": len(
                database_object.get("foreign_keys", [])
            ),
            "index_count": len(
                database_object.get("indexes", [])
            ),
            "primary_candidate_role": (
                best_role["role"] if best_role else None
            ),
            "primary_candidate_confidence": (
                best_role["confidence"] if best_role else 0.0
            ),
            "primary_candidate_confidence_label": (
                best_role["confidence_label"]
                if best_role else "VERY_LOW"
            ),
            "candidate_roles": candidate_roles,
            "column_profiles": column_profiles,
            "quality_signals": quality_signals,
        })

    # Sort objects by their strongest candidate score.
    profiled_objects.sort(
        key=lambda item: item[
            "primary_candidate_confidence"
        ],
        reverse=True,
    )

    summary = {
        "objects_profiled": len(profiled_objects),
        "tables_profiled": sum(
            1 for obj in profiled_objects
            if obj["type"] == "table"
        ),
        "views_profiled": sum(
            1 for obj in profiled_objects
            if obj["type"] == "view"
        ),
        "role_candidate_counts": dict(role_summary),
    }

    return {
        "source_type": schema_report.get(
            "source_type", "database"
        ),
        "database_engine": schema_report.get(
            "database_engine"
        ),
        "database_name": schema_report.get(
            "database_name"
        ),
        "summary": summary,
        "profiled_objects": profiled_objects,
        "status": "SUCCESS",
        "profiling_version": "2.1",
        "note": (
            "Semantic classifications are heuristic candidates. "
            "They are not verified relationships or clinical mappings. "
            "Ambiguous candidates require validation."
        ),
    }
