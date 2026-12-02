
import csv
import xml.etree.ElementTree as ET
from pathlib import Path
from collections import Counter


# =========================================================
# PATH CONFIGURATION
# =========================================================

PROJECT_ROOT = Path(__file__).resolve().parents[3]

UCUM_INPUT = (
    PROJECT_ROOT
    / "data"
    / "reference"
    / "ucum"
    / "ucum-essence.xml"
)

OUTPUT_DIR = PROJECT_ROOT / "data" / "processed"

OUTPUT_FILE = OUTPUT_DIR / "unit_catalogue.csv"


# =========================================================
# XML NAMESPACE
# =========================================================

NAMESPACE = {
    "ucum": "http://unitsofmeasure.org/ucum-essence"
}


# =========================================================
# OUTPUT COLUMNS
# =========================================================

OUTPUT_COLUMNS = [
    "entry_type",
    "code",
    "case_insensitive_code",
    "name",
    "print_symbol",
    "property",
    "classification",
    "is_metric",
    "is_special",
    "is_arbitrary",
    "dimension",
    "value",
    "value_unit",
    "source_version",
    "source_revision_date",
]


# =========================================================
# HELPER FUNCTIONS
# =========================================================

def get_child_text(element, tag):

    child = element.find(f"ucum:{tag}", NAMESPACE)

    if child is None:
        return ""

    return (child.text or "").strip()


def get_child_attribute(element, tag, attribute):

    child = element.find(f"ucum:{tag}", NAMESPACE)

    if child is None:
        return ""

    return child.attrib.get(attribute, "")


def get_boolean_attribute(element, attribute):

    value = element.attrib.get(attribute, "")

    if value == "":
        return ""

    return value.lower()


# =========================================================
# EXTRACT ONE UCUM RECORD
# =========================================================

def extract_record(element, entry_type, version, revision_date):

    value_element = element.find("ucum:value", NAMESPACE)

    value = ""
    value_unit = ""

    if value_element is not None:

        value = value_element.attrib.get("value", "")

        value_unit = (
            value_element.attrib.get("Unit")
            or value_element.attrib.get("UNIT")
            or ""
        )

    return {
        "entry_type": entry_type,

        # Preserve exact case-sensitive UCUM code.
        "code": element.attrib.get("Code", ""),

        # Preserve the official uppercase code separately.
        "case_insensitive_code": element.attrib.get("CODE", ""),

        "name": get_child_text(element, "name"),

        "print_symbol": get_child_text(
            element,
            "printSymbol"
        ),

        "property": get_child_text(element, "property"),

        "classification": element.attrib.get("class", ""),

        "is_metric": get_boolean_attribute(
            element,
            "isMetric"
        ),

        "is_special": get_boolean_attribute(
            element,
            "isSpecial"
        ),

        "is_arbitrary": get_boolean_attribute(
            element,
            "isArbitrary"
        ),

        "dimension": element.attrib.get("dim", ""),

        "value": value,

        "value_unit": value_unit,

        "source_version": version,

        "source_revision_date": revision_date,
    }


# =========================================================
# MAIN IMPORTER
# =========================================================

def import_ucum():

    print("\nStarting UCUM import...")

    if not UCUM_INPUT.exists():
        raise FileNotFoundError(
            f"UCUM file not found: {UCUM_INPUT}"
        )

    OUTPUT_DIR.mkdir(
        parents=True,
        exist_ok=True
    )

    tree = ET.parse(UCUM_INPUT)

    root = tree.getroot()

    version = root.attrib.get("version", "")

    revision_date = root.attrib.get(
        "revision-date",
        ""
    )

    print(f"\nUCUM version: {version}")
    print(f"Revision date: {revision_date}")

    counts = Counter()

    duplicate_codes = Counter()

    missing_codes = Counter()

    seen_codes = set()
    
    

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

        # Process the three XML record types.
        for element in root:

            entry_type = element.tag.split("}")[-1]

            if entry_type not in {
                "prefix",
                "base-unit",
                "unit"
            }:
                continue

            record = extract_record(
                element,
                entry_type,
                version,
                revision_date
            )

            code = record["code"]

            counts[entry_type] += 1

            if not code:

                missing_codes[entry_type] += 1

            else:

                unique_key = (entry_type, code)

                if unique_key in seen_codes:

                    duplicate_codes[entry_type] += 1

                else:

                    seen_codes.add(unique_key)

            writer.writerow(record)

    # =====================================================
    # SUMMARY
    # =====================================================

    total_records = sum(counts.values())

    print("\n" + "=" * 55)
    print("UCUM IMPORT COMPLETED")
    print("=" * 55)

    print(f"UCUM version       : {version}")
    print(f"Revision date      : {revision_date}")

    print(f"\nPrefixes           : {counts['prefix']:,}")
    print(f"Base units         : {counts['base-unit']:,}")
    print(f"Unit definitions   : {counts['unit']:,}")

    print(f"\nTotal records      : {total_records:,}")

    print("\nMissing codes:")

    for name, count in missing_codes.items():
        print(f"{name}: {count:,}")

    print("\nDuplicate codes:")

    for name, count in duplicate_codes.items():
        print(f"{name}: {count:,}")

    print(f"\nOutput file: {OUTPUT_FILE}")

    print("=" * 55)


if __name__ == "__main__":
    import_ucum()
