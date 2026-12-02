
import csv
import json
from collections import Counter, defaultdict
from pathlib import Path
from datetime import datetime, timezone


# =========================================================
# PATH CONFIGURATION
# =========================================================

PROJECT_ROOT = Path(__file__).resolve().parents[3]

PROCESSED_DIR = PROJECT_ROOT / "data" / "processed"

LOINC_TESTS_FILE = PROCESSED_DIR / "loinc_tests.csv"
LOINC_PARTS_FILE = PROCESSED_DIR / "loinc_parts.csv"
LOINC_LINKS_FILE = PROCESSED_DIR / "loinc_part_links.csv"
UCUM_FILE = PROCESSED_DIR / "unit_catalogue.csv"

OUTPUT_FILE = PROCESSED_DIR / "laboratory_test_catalogue.csv"
VALIDATION_FILE = PROCESSED_DIR / "catalogue_validation_report.json"


# =========================================================
# PART TYPES TO ATTACH TO EACH TEST
# =========================================================

RELEVANT_PART_TYPES = {
    "COMPONENT",
    "SYSTEM",
    "PROPERTY",
    "SCALE",
    "TIME",
    "METHOD",
}

OUTPUT_COLUMNS = [
    "loinc_code",
    "component",
    "property",
    "time_aspect",
    "system",
    "scale_type",
    "method_type",
    "loinc_class",
    "long_common_name",
    "short_name",
    "example_ucum_units",
    "units_required",
    "related_names",
    "catalogue_scope_status",
    "linked_parts_json",
]


# =========================================================
# CSV HELPERS
# =========================================================

def read_csv(path):
    """Read a CSV file using UTF-8 with BOM support."""

    if not path.exists():
        raise FileNotFoundError(f"Required file not found: {path}")

    with open(path, "r", encoding="utf-8-sig", newline="") as file:
        reader = csv.DictReader(file)

        if not reader.fieldnames:
            raise ValueError(f"CSV has no header: {path}")

        return list(reader)


def get_value(row, *possible_names):
    """Find a column without depending on header capitalization."""

    normalized = {
        str(key).strip().lower(): value
        for key, value in row.items()
        if key is not None
    }

    for name in possible_names:
        value = normalized.get(name.lower())

        if value is not None:
            return str(value).strip()

    return ""


def require_columns(rows, filename, required_columns):
    """Check that expected columns exist."""

    if not rows:
        raise ValueError(f"{filename} contains no data rows.")

    available = {
        str(column).strip().lower()
        for column in rows[0].keys()
        if column is not None
    }

    missing = [
        column
        for column in required_columns
        if column.lower() not in available
    ]

    if missing:
        raise ValueError(
            f"{filename} is missing required columns: {missing}"
        )


# =========================================================
# LOAD LOINC PART DEFINITIONS
# =========================================================

def load_parts():

    print("\nLoading LOINC parts...")

    rows = read_csv(LOINC_PARTS_FILE)

    require_columns(
        rows,
        "loinc_parts.csv",
        ["PartNumber", "PartTypeName"]
    )

    parts = {}

    duplicate_part_numbers = 0

    for row in rows:

        part_number = get_value(row, "PartNumber")

        if not part_number:
            continue

        if part_number in parts:
            duplicate_part_numbers += 1

        parts[part_number] = {
            "part_number": part_number,
            "part_type": get_value(row, "PartTypeName"),
            "part_name": get_value(row, "PartName"),
            "display_name": get_value(row, "PartDisplayName"),
            "status": get_value(row, "Status"),
        }

    print(f"Unique parts loaded: {len(parts):,}")
    print(f"Repeated part numbers: {duplicate_part_numbers:,}")

    return parts, duplicate_part_numbers


# =========================================================
# LOAD AND GROUP LOINC PART RELATIONSHIPS
# =========================================================

def load_part_links(parts):

    print("\nLoading LOINC part relationships...")

    rows = read_csv(LOINC_LINKS_FILE)

    require_columns(
        rows,
        "loinc_part_links.csv",
        ["LoincNumber", "PartNumber", "PartTypeName"]
    )

    grouped_links = defaultdict(list)

    total_links = 0
    relevant_links = 0
    missing_part_references = 0
    missing_loinc_codes = 0

    link_type_counts = Counter()

    for row in rows:

        total_links += 1

        loinc_code = get_value(row, "LoincNumber")
        part_number = get_value(row, "PartNumber")
        part_type = get_value(row, "PartTypeName")

        if not loinc_code:
            missing_loinc_codes += 1
            continue

        if part_number not in parts:
            missing_part_references += 1

        link_type_counts[part_type] += 1

        # Retain relevant attributes in the main test catalogue.
        if part_type not in RELEVANT_PART_TYPES:
            continue

        relevant_links += 1

        part_definition = parts.get(part_number, {})

        grouped_links[loinc_code].append({
            "part_number": part_number,
            "part_type": part_type,
            "part_name": (
                part_definition.get("part_name")
                or get_value(row, "PartName")
            ),
            "display_name": part_definition.get("display_name", ""),
            "part_status": part_definition.get("status", ""),
            "part_code_system": get_value(row, "PartCodeSystem"),
            "link_type": get_value(row, "LinkTypeName"),
            "property": get_value(row, "Property"),
        })

    print(f"Total relationships: {total_links:,}")
    print(f"Relevant relationships: {relevant_links:,}")
    print(f"LOINC codes with relevant links: {len(grouped_links):,}")
    print(f"Missing part references: {missing_part_references:,}")

    return {
        "grouped_links": grouped_links,
        "total_links": total_links,
        "relevant_links": relevant_links,
        "missing_part_references": missing_part_references,
        "missing_loinc_codes": missing_loinc_codes,
        "link_type_counts": link_type_counts,
    }


# =========================================================
# LOAD UCUM REFERENCE DATA
# =========================================================

def inspect_ucum():

    print("\nInspecting UCUM reference data...")

    rows = read_csv(UCUM_FILE)

    require_columns(
        rows,
        "unit_catalogue.csv",
        ["entry_type", "code"]
    )

    entry_counts = Counter()
    exact_codes = set()

    for row in rows:

        entry_type = get_value(row, "entry_type")
        code = get_value(row, "code")

        entry_counts[entry_type] += 1

        if code:
            exact_codes.add(code)

    print(f"UCUM records: {len(rows):,}")
    print(f"Distinct exact UCUM codes: {len(exact_codes):,}")

    return {
        "total_records": len(rows),
        "entry_counts": dict(entry_counts),
        "distinct_exact_codes": len(exact_codes),
    }


# =========================================================
# BUILD ONE CATALOGUE RECORD
# =========================================================

def build_catalogue_record(loinc_row, linked_parts):

    return {
        "loinc_code": get_value(loinc_row, "LOINC_NUM"),
        "component": get_value(loinc_row, "COMPONENT"),
        "property": get_value(loinc_row, "PROPERTY"),
        "time_aspect": get_value(loinc_row, "TIME_ASPCT"),
        "system": get_value(loinc_row, "SYSTEM"),
        "scale_type": get_value(loinc_row, "SCALE_TYP"),
        "method_type": get_value(loinc_row, "METHOD_TYP"),
        "loinc_class": get_value(loinc_row, "CLASS"),
        "long_common_name": get_value(loinc_row, "LONG_COMMON_NAME"),
        "short_name": get_value(loinc_row, "SHORTNAME"),
        "example_ucum_units": get_value(
            loinc_row, "EXAMPLE_UCUM_UNITS"
        ),
        "units_required": get_value(loinc_row, "UNITSREQUIRED"),
        "related_names": get_value(loinc_row, "RELATEDNAMES2"),
        "catalogue_scope_status": get_value(
            loinc_row, "catalogue_scope_status"
        ),
        "linked_parts_json": json.dumps(
            linked_parts,
            ensure_ascii=False
        ),
    }


# =========================================================
# MAIN CATALOGUE BUILDER
# =========================================================

def build_catalogue():

    print("\n" + "=" * 65)
    print("UNIFIED LABORATORY TEST CATALOGUE BUILDER")
    print("=" * 65)

    # -----------------------------------------------------
    # 1. Load LOINC test records
    # -----------------------------------------------------

    print("\nLoading LOINC test catalogue...")

    loinc_rows = read_csv(LOINC_TESTS_FILE)

    require_columns(
        loinc_rows,
        "loinc_tests.csv",
        [
            "LOINC_NUM",
            "COMPONENT",
            "PROPERTY",
            "TIME_ASPCT",
            "SYSTEM",
            "SCALE_TYP",
            "METHOD_TYP",
            "CLASS",
            "LONG_COMMON_NAME",
            "SHORTNAME",
            "EXAMPLE_UCUM_UNITS",
            "UNITSREQUIRED",
            "RELATEDNAMES2",
            "catalogue_scope_status",
        ]
    )

    loinc_codes = [
        get_value(row, "LOINC_NUM")
        for row in loinc_rows
    ]

    if any(not code for code in loinc_codes):
        raise ValueError(
            "Some LOINC records have missing LOINC_NUM values. "
            "Fix the source catalogue before building."
        )

    duplicate_loinc_codes = [
        code
        for code, count in Counter(loinc_codes).items()
        if count > 1
    ]

    if duplicate_loinc_codes:
        raise ValueError(
            f"Duplicate LOINC codes found: "
            f"{len(duplicate_loinc_codes)}. "
            f"Example: {duplicate_loinc_codes[:10]}"
        )

    loinc_code_set = set(loinc_codes)

    print(f"LOINC records loaded: {len(loinc_rows):,}")
    print(f"Unique LOINC codes: {len(loinc_code_set):,}")

    # -----------------------------------------------------
    # 2. Load part definitions and relationships
    # -----------------------------------------------------

    parts, duplicate_part_numbers = load_parts()

    link_data = load_part_links(parts)

    grouped_links = link_data["grouped_links"]

    # -----------------------------------------------------
    # 3. Inspect UCUM reference data
    # -----------------------------------------------------

    ucum_data = inspect_ucum()

    # -----------------------------------------------------
    # 4. Build the unified catalogue
    # -----------------------------------------------------

    print("\nBuilding unified catalogue...")

    scope_counts = Counter()
    records_with_parts = 0
    records_without_parts = 0
    links_to_unknown_loinc = 0

    for linked_loinc_code in grouped_links:

        if linked_loinc_code not in loinc_code_set:
            links_to_unknown_loinc += len(
                grouped_links[linked_loinc_code]
            )

    with open(
        OUTPUT_FILE,
        "w",
        encoding="utf-8-sig",
        newline=""
    ) as output_file:

        writer = csv.DictWriter(
            output_file,
            fieldnames=OUTPUT_COLUMNS
        )

        writer.writeheader()

        for loinc_row in loinc_rows:

            loinc_code = get_value(loinc_row, "LOINC_NUM")

            linked_parts = grouped_links.get(loinc_code, [])

            if linked_parts:
                records_with_parts += 1
            else:
                records_without_parts += 1

            scope_status = get_value(
                loinc_row,
                "catalogue_scope_status"
            )

            scope_counts[scope_status] += 1

            record = build_catalogue_record(
                loinc_row,
                linked_parts
            )

            writer.writerow(record)

    # -----------------------------------------------------
    # 5. Build validation report
    # -----------------------------------------------------

    validation_report = {
        "generated_at_utc": datetime.now(
            timezone.utc
        ).isoformat(),

        "project": "Universal Smart Report Generator",

        "phase": 1,

        "source_files": {
            "loinc_tests": str(LOINC_TESTS_FILE),
            "loinc_parts": str(LOINC_PARTS_FILE),
            "loinc_part_links": str(LOINC_LINKS_FILE),
            "ucum_catalogue": str(UCUM_FILE),
        },

        "output_file": str(OUTPUT_FILE),

        "loinc": {
            "total_records": len(loinc_rows),
            "unique_codes": len(loinc_code_set),
            "duplicate_codes": len(duplicate_loinc_codes),
            "records_with_relevant_parts": records_with_parts,
            "records_without_relevant_parts": records_without_parts,
            "scope_status_counts": dict(scope_counts),
        },

        "parts": {
            "unique_part_definitions": len(parts),
            "duplicate_part_numbers": duplicate_part_numbers,
        },

        "relationships": {
            "total_links": link_data["total_links"],
            "relevant_links": link_data["relevant_links"],
            "missing_part_references": (
                link_data["missing_part_references"]
            ),
            "missing_loinc_codes_in_source": (
                link_data["missing_loinc_codes"]
            ),
            "links_to_unknown_loinc_codes": links_to_unknown_loinc,
            "link_type_counts": dict(
                link_data["link_type_counts"]
            ),
        },

        "ucum": ucum_data,

        "validation": {
            "unique_loinc_codes": len(loinc_code_set)
            == len(loinc_rows),

            "no_missing_loinc_codes": all(loinc_codes),

            "all_source_loinc_records_preserved": (
                len(loinc_rows) == len(loinc_code_set)
            ),

            "ucum_reference_loaded": (
                ucum_data["total_records"] > 0
            ),
        },
    }

    with open(
        VALIDATION_FILE,
        "w",
        encoding="utf-8"
    ) as report_file:

        json.dump(
            validation_report,
            report_file,
            indent=4,
            ensure_ascii=False
        )

    # -----------------------------------------------------
    # 6. Print final summary
    # -----------------------------------------------------

    print("\n" + "=" * 65)
    print("UNIFIED CATALOGUE BUILD COMPLETED")
    print("=" * 65)

    print(f"\nLOINC records: {len(loinc_rows):,}")
    print(f"Unique LOINC codes: {len(loinc_code_set):,}")

    print(f"Records with relevant parts: {records_with_parts:,}")
    print(f"Records without relevant parts: {records_without_parts:,}")

    print(f"Total part relationships: {link_data['total_links']:,}")
    print(f"Relevant part relationships: {link_data['relevant_links']:,}")

    print(f"Links to unknown LOINC codes: {links_to_unknown_loinc:,}")
    print(
        "Missing part references: "
        f"{link_data['missing_part_references']:,}"
    )

    print("\nCatalogue scope classification:")

    for status, count in sorted(scope_counts.items()):
        print(f"{status}: {count:,}")

    print(f"\nUCUM records: {ucum_data['total_records']:,}")

    print(f"\nCatalogue output:\n{OUTPUT_FILE}")
    print(f"\nValidation report:\n{VALIDATION_FILE}")

    print("\n" + "=" * 65)


if __name__ == "__main__":
    build_catalogue()
