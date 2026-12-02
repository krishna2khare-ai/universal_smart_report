
import csv
from collections import Counter
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]

INPUT_FILE = (
    PROJECT_ROOT
    / "data"
    / "processed"
    / "loinc_tests.csv"
)

status_counts = Counter()
candidate_classes = Counter()
candidate_systems = Counter()

candidate_examples = []

with open(
    INPUT_FILE,
    "r",
    encoding="utf-8-sig",
    newline=""
) as file:

    reader = csv.DictReader(file)

    for row in reader:

        status = row["catalogue_scope_status"]
        status_counts[status] += 1

        if status == "LAB_CANDIDATE":

            candidate_classes[row["CLASS"]] += 1
            candidate_systems[row["SYSTEM"]] += 1

            if len(candidate_examples) < 20:
                candidate_examples.append({
                    "code": row["LOINC_NUM"],
                    "component": row["COMPONENT"],
                    "system": row["SYSTEM"],
                    "class": row["CLASS"],
                    "unit": row["EXAMPLE_UCUM_UNITS"],
                })

print("\nSTATUS DISTRIBUTION")
for name, count in status_counts.most_common():
    print(f"{name}: {count:,}")

print("\nLAB CANDIDATE CLASSES")
for name, count in candidate_classes.most_common():
    print(f"{name}: {count:,}")

print("\nLAB CANDIDATE SYSTEMS")
for name, count in candidate_systems.most_common(20):
    print(f"{name}: {count:,}")

print("\nFIRST 20 LAB CANDIDATES")
for item in candidate_examples:
    print(item)
