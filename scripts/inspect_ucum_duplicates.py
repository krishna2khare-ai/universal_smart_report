
import csv
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

FILE = ROOT / "data/processed/unit_catalogue.csv"

codes = defaultdict(list)

with open(FILE, encoding="utf-8-sig", newline="") as f:
    reader = csv.DictReader(f)

    for row in reader:
        codes[row["code"]].append({
            "entry_type": row["entry_type"],
            "name": row["name"],
            "print_symbol": row["print_symbol"],
        })

print("\nREPEATED UCUM CODES")
print("=" * 60)

for code, records in codes.items():
    if len(records) > 1:
        print(f"\nCode: {code}")

        for record in records:
            print(record)

print("\nRepeated code groups:", sum(
    1 for records in codes.values() if len(records) > 1
))
