
import csv
from pathlib import Path
from collections import Counter


# ---------------------------------------------------------
# PATH CONFIGURATION
# ---------------------------------------------------------

PROJECT_ROOT = Path(__file__).resolve().parents[3]

PARTS_INPUT = (
    PROJECT_ROOT
    / "data"
    / "reference"
    / "loinc"
    / "AccessoryFiles"
    / "PartFile"
    / "Part.csv"
)

PART_LINKS_INPUT = (
    PROJECT_ROOT
    / "data"
    / "reference"
    / "loinc"
    / "AccessoryFiles"
    / "PartFile"
    / "LoincPartLink_Primary.csv"
)

LOINC_INPUT = (
    PROJECT_ROOT
    / "data"
    / "reference"
    / "loinc"
    / "LoincTable"
    / "Loinc.csv"
)

OUTPUT_DIR = PROJECT_ROOT / "data" / "processed"

PARTS_OUTPUT = OUTPUT_DIR / "loinc_parts.csv"
LINKS_OUTPUT = OUTPUT_DIR / "loinc_part_links.csv"


# ---------------------------------------------------------
# EXPECTED COLUMNS
# ---------------------------------------------------------

PART_COLUMNS = [
    "PartNumber",
    "PartTypeName",
    "PartName",
    "PartDisplayName",
    "Status",
]

LINK_COLUMNS = [
    "LoincNumber",
    "LongCommonName",
    "PartNumber",
    "PartName",
    "PartCodeSystem",
    "PartTypeName",
    "LinkTypeName",
    "Property",
]


def validate_columns(reader, expected, filename):

    if not reader.fieldnames:
        raise ValueError(f"{filename} has no header.")

    missing = [
        column
        for column in expected
        if column not in reader.fieldnames
    ]

    if missing:
        raise ValueError(
            f"{filename} is missing columns: {missing}"
        )


# ---------------------------------------------------------
# IMPORT PARTS
# ---------------------------------------------------------

def import_parts():

    print("\nImporting LOINC parts...")

    if not PARTS_INPUT.exists():
        raise FileNotFoundError(PARTS_INPUT)

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    part_numbers = set()
    part_types = Counter()
    statuses = Counter()

    total = 0
    duplicate_ids = 0
    missing_ids = 0

    with (
        open(
            PARTS_INPUT,
            "r",
            encoding="utf-8-sig",
            newline="",
        ) as source,
        open(
            PARTS_OUTPUT,
            "w",
            encoding="utf-8-sig",
            newline="",
        ) as destination,
    ):

        reader = csv.DictReader(source)
        validate_columns(reader, PART_COLUMNS, "Part.csv")

        writer = csv.DictWriter(
            destination,
            fieldnames=PART_COLUMNS,
            extrasaction="ignore",
        )

        writer.writeheader()

        for row in reader:

            total += 1

            part_number = (
                row.get("PartNumber") or ""
            ).strip()

            if not part_number:
                missing_ids += 1
                continue

            if part_number in part_numbers:
                duplicate_ids += 1
            else:
                part_numbers.add(part_number)

            part_types[
                (row.get("PartTypeName") or "").strip()
                or "UNKNOWN"
            ] += 1

            statuses[
                (row.get("Status") or "").strip()
                or "UNKNOWN"
            ] += 1

            writer.writerow({
                column: row.get(column, "")
                for column in PART_COLUMNS
            })

    print("\nPART IMPORT SUMMARY")
    print(f"Total rows       : {total:,}")
    print(f"Unique part IDs  : {len(part_numbers):,}")
    print(f"Duplicate IDs    : {duplicate_ids:,}")
    print(f"Missing IDs      : {missing_ids:,}")

    print("\nPart types:")

    for name, count in part_types.most_common():
        print(f"{name}: {count:,}")

    print("\nPart statuses:")

    for name, count in statuses.most_common():
        print(f"{name}: {count:,}")

    print(f"\nOutput: {PARTS_OUTPUT}")

    return part_numbers


# ---------------------------------------------------------
# LOAD LOINC IDENTIFIERS FOR LINK VALIDATION
# ---------------------------------------------------------

def load_loinc_codes():

    print("\nLoading LOINC identifiers for validation...")

    loinc_codes = set()

    with open(
        LOINC_INPUT,
        "r",
        encoding="utf-8-sig",
        newline="",
    ) as source:

        reader = csv.DictReader(source)

        if not reader.fieldnames or "LOINC_NUM" not in reader.fieldnames:
            raise ValueError(
                "LOINC_NUM column missing from Loinc.csv"
            )

        for row in reader:

            code = (row.get("LOINC_NUM") or "").strip()

            if code:
                loinc_codes.add(code)

    print(f"Loaded {len(loinc_codes):,} LOINC identifiers.")

    return loinc_codes


# ---------------------------------------------------------
# IMPORT PART LINKS
# ---------------------------------------------------------

def import_part_links(part_numbers):

    print("\nImporting LOINC part links...")

    if not PART_LINKS_INPUT.exists():
        raise FileNotFoundError(PART_LINKS_INPUT)

    loinc_codes = load_loinc_codes()

    link_types = Counter()
    part_types = Counter()

    total = 0
    missing_loinc = 0
    missing_part = 0
    valid_links = 0

    with (
        open(
            PART_LINKS_INPUT,
            "r",
            encoding="utf-8-sig",
            newline="",
        ) as source,
        open(
            LINKS_OUTPUT,
            "w",
            encoding="utf-8-sig",
            newline="",
        ) as destination,
    ):

        reader = csv.DictReader(source)

        validate_columns(
            reader,
            LINK_COLUMNS,
            "LoincPartLink_Primary.csv",
        )

        output_columns = LINK_COLUMNS + [
            "loinc_exists",
            "part_exists",
        ]

        writer = csv.DictWriter(
            destination,
            fieldnames=output_columns,
            extrasaction="ignore",
        )

        writer.writeheader()

        for row in reader:

            total += 1

            loinc_number = (
                row.get("LoincNumber") or ""
            ).strip()

            part_number = (
                row.get("PartNumber") or ""
            ).strip()

            loinc_exists = loinc_number in loinc_codes
            part_exists = part_number in part_numbers

            if not loinc_exists:
                missing_loinc += 1

            if not part_exists:
                missing_part += 1

            if loinc_exists and part_exists:
                valid_links += 1

            link_types[
                (row.get("LinkTypeName") or "").strip()
                or "UNKNOWN"
            ] += 1

            part_types[
                (row.get("PartTypeName") or "").strip()
                or "UNKNOWN"
            ] += 1

            output_row = {
                column: row.get(column, "")
                for column in LINK_COLUMNS
            }

            output_row["loinc_exists"] = loinc_exists
            output_row["part_exists"] = part_exists

            writer.writerow(output_row)

            if total % 100000 == 0:
                print(
                    f"Processed {total:,} part links..."
                )

    print("\nPART LINK IMPORT SUMMARY")
    print(f"Total links          : {total:,}")
    print(f"Valid links          : {valid_links:,}")
    print(f"Missing LOINC codes  : {missing_loinc:,}")
    print(f"Missing part IDs     : {missing_part:,}")

    print("\nLink types:")

    for name, count in link_types.most_common():
        print(f"{name}: {count:,}")

    print("\nPart types in links:")

    for name, count in part_types.most_common():
        print(f"{name}: {count:,}")

    print(f"\nOutput: {LINKS_OUTPUT}")


# ---------------------------------------------------------
# MAIN
# ---------------------------------------------------------

def main():

    print("=" * 60)
    print("LOINC PARTS AND RELATIONSHIPS IMPORTER")
    print("=" * 60)

    for path in [PARTS_INPUT, PART_LINKS_INPUT, LOINC_INPUT]:
        if not path.exists():
            raise FileNotFoundError(
                f"Required reference file not found: {path}"
            )

    part_numbers = import_parts()

    import_part_links(part_numbers)

    print("\n" + "=" * 60)
    print("LOINC PARTS IMPORT COMPLETED")
    print("=" * 60)


if __name__ == "__main__":
    main()
