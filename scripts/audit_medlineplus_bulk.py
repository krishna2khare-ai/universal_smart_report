
import json
from pathlib import Path
from collections import Counter

ROOT = Path(__file__).resolve().parents[1]

INPUT = (
    ROOT / "data" / "knowledge_crawler"
    / "output_medlineplus_bulk" / "documents.jsonl"
)

documents = []

with INPUT.open("r", encoding="utf-8") as file:
    for line in file:
        if line.strip():
            documents.append(json.loads(line))

titles = Counter(
    (doc.get("title") or "").strip().casefold()
    for doc in documents
)

urls = Counter(
    (doc.get("canonical_url") or "").strip().rstrip("/").casefold()
    for doc in documents
)

external_ids = Counter(
    doc.get("external_id")
    for doc in documents
)

missing_titles = []
missing_content = []
short_content = []
long_content = []

for doc in documents:
    title = doc.get("title", "").strip()
    content = doc.get("content", "").strip()

    if not title:
        missing_titles.append(doc.get("canonical_url"))

    if not content:
        missing_content.append(doc.get("canonical_url"))
    elif len(content) < 500:
        short_content.append({
            "title": title,
            "characters": len(content),
        })

    if len(content) > 30000:
        long_content.append({
            "title": title,
            "characters": len(content),
        })

duplicate_titles = {
    title: count for title, count in titles.items()
    if title and count > 1
}

duplicate_urls = {
    url: count for url, count in urls.items()
    if url and count > 1
}

duplicate_ids = {
    key: count for key, count in external_ids.items()
    if key and count > 1
}

lengths = [
    len(doc.get("content", "").strip())
    for doc in documents
]

print("=" * 65)
print("MEDLINEPLUS BULK DATA QUALITY AUDIT")
print("=" * 65)

print("Total documents:", len(documents))
print("Unique titles:", len(titles))
print("Unique URLs:", len(urls))
print("Unique external IDs:", len(external_ids))

print("\nCONTENT QUALITY")
print("Missing titles:", len(missing_titles))
print("Missing content:", len(missing_content))
print("Content below 500 characters:", len(short_content))
print("Content above 30,000 characters:", len(long_content))

print("\nDUPLICATES")
print("Duplicate titles:", len(duplicate_titles))
print("Duplicate URLs:", len(duplicate_urls))
print("Duplicate external IDs:", len(duplicate_ids))

if lengths:
    print("\nCONTENT LENGTH")
    print("Minimum:", min(lengths))
    print("Maximum:", max(lengths))
    print("Average:", round(sum(lengths) / len(lengths)))

print("\nSHORT DOCUMENTS")
for item in short_content[:15]:
    print(item)

print("\nDUPLICATE TITLES")
for title, count in list(duplicate_titles.items())[:15]:
    print(f"{title}: {count}")

print("\nAUDIT COMPLETED")
