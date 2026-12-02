
import csv
from pathlib import Path
from collections import Counter


# ---------------------------------------------------------
# PATH CONFIGURATION
# ---------------------------------------------------------

PROJECT_ROOT = Path(__file__).resolve().parents[3]

LOINC_INPUT = (
    PROJECT_ROOT
    / "data"
    / "reference"
    / "loinc"
    / "LoincTable"
    / "Loinc.csv"
)

OUTPUT_DIR = PROJECT_ROOT / "data" / "processed"
OUTPUT_FILE = OUTPUT_DIR / "loinc_tests.csv"


# ---------------------------------------------------------
# SOURCE FIELDS
# ---------------------------------------------------------

REQUIRED_COLUMNS = [
    "LOINC_NUM",
    "COMPONENT",
    "PROPERTY",
    "TIME_ASPCT",
    "SYSTEM",
    "SCALE_TYP",
    "METHOD_TYP",
    "CLASS",
    "STATUS",
    "LONG_COMMON_NAME",
    "SHORTNAME",
    "EXAMPLE_UCUM_UNITS",
    "UNITSREQUIRED",
    "RELATEDNAMES2",
]


# ---------------------------------------------------------
# LABORATORY CANDIDATE CLASSIFICATION
# ---------------------------------------------------------


# Preliminary laboratory classification.
# This is a conservative filter, NOT a clinical validation.

LAB_CLASSES = {
    "CHEM",
    "HEM/BC",
    "MICRO",
    "SERO",
    "DRUG/TOX",
    "ALLERGY",
    "ABXBACT",
    "CELLMARK",
    "CHAL",
}

LIKELY_NON_LAB_PREFIXES = (
    "SURVEY",
    "DOC.ONTOLOGY",
    "LABORDERS.ONTOLOGY",
    "H&P",
    "RAD",
)


def is_laboratory_candidate(row):

    loinc_class = (row.get("CLASS") or "").strip()
    system = (row.get("SYSTEM") or "").strip()
    component = (row.get("COMPONENT") or "").strip()
    property_type = (row.get("PROPERTY") or "").strip()

    # Clearly outside our initial laboratory scope.
    if loinc_class.startswith(LIKELY_NON_LAB_PREFIXES):
        return "LIKELY_NON_LAB"

    # Candidate classes still require later validation.
    if (
        loinc_class in LAB_CLASSES
        and system
        and system != "^Patient"
        and component
        and property_type
    ):
        return "LAB_CANDIDATE"

    # Preserve uncertain records for later review.
    return "NEEDS_REVIEW"



# ---------------------------------------------------------
# MAIN IMPORT FUNCTION
# ---------------------------------------------------------

def import_loinc():

    print("\nStarting LOINC import...")

    if not LOINC_INPUT.exists():
        raise FileNotFoundError(
            f"LOINC source file not found: {LOINC_INPUT}"
        )

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    total_records = 0
    candidate_records = 0
    missing_codes = 0

    class_counts = Counter()
    system_counts = Counter()

    with (
        open(
            LOINC_INPUT,
            "r",
            encoding="utf-8-sig",
            newline="",
        ) as source_file,
        open(
            OUTPUT_FILE,
            "w",
            encoding="utf-8-sig",
            newline="",
        ) as output_file,
    ):

        reader = csv.DictReader(source_file)

        if not reader.fieldnames:
            raise ValueError("LOINC CSV has no header row.")

        missing_columns = [
            column
            for column in REQUIRED_COLUMNS
            if column not in reader.fieldnames
        ]

        if missing_columns:
            raise ValueError(
                "Missing expected LOINC columns: "
                + ", ".join(missing_columns)
            )

        output_columns = REQUIRED_COLUMNS + [
            "catalogue_scope_status"
        ]

        writer = csv.DictWriter(
            output_file,
            fieldnames=output_columns,
            extrasaction="ignore",
        )

        writer.writeheader()

        for row in reader:

            total_records += 1

            loinc_code = (row.get("LOINC_NUM") or "").strip()

            if not loinc_code:
                missing_codes += 1
                continue

            status = is_laboratory_candidate(row)

            if status == "LAB_CANDIDATE":
                candidate_records += 1

            class_counts[
                (row.get("CLASS") or "").strip() or "UNKNOWN"
            ] += 1

            system_counts[
                (row.get("SYSTEM") or "").strip() or "UNKNOWN"
            ] += 1

            output_row = {
                column: row.get(column, "")
                for column in REQUIRED_COLUMNS
            }

            output_row["catalogue_scope_status"] = status

            writer.writerow(output_row)

            if total_records % 50000 == 0:
                print(
                    f"Processed {total_records:,} LOINC records..."
                )

    print("\n" + "=" * 55)
    print("LOINC IMPORT COMPLETED")
    print("=" * 55)

    print(f"Total records processed : {total_records:,}")
    print(f"Potential lab records   : {candidate_records:,}")
    print(f"Missing LOINC codes     : {missing_codes:,}")

    print(f"\nOutput file: {OUTPUT_FILE}")

    print("\nTop 15 LOINC classes:")

    for name, count in class_counts.most_common(15):
        print(f"{name}: {count:,}")

    print("\nTop 15 LOINC systems:")

    for name, count in system_counts.most_common(15):
        print(f"{name}: {count:,}")


if __name__ == "__main__":
    import_loinc()
