
import csv
import os
from pathlib import Path

import psycopg
from dotenv import load_dotenv
from psycopg.rows import dict_row

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")

CSV_PATH = ROOT / "data/knowledge_crawler/output_medlineplus_bulk/medlineplus_review_classification_v2.csv"
OUTPUT = ROOT / "data/knowledge_crawler/output_medlineplus_bulk/mapping_diagnostic.csv"

def norm(value):
    return str(value or "").strip()

with CSV_PATH.open("r", encoding="utf-8-sig", newline="") as f:
    rows = list(csv.DictReader(f))

csv_ids = {norm(r.get("document_id")) for r in rows}
csv_external = {norm(r.get("external_id")) for r in rows}
csv_titles = {norm(r.get("title")).casefold() for r in rows}

query = """
SELECT DISTINCT
    d.document_id::text AS document_id,
    d.external_id,
    d.title,
    COUNT(c.chunk_id) AS pending_chunks
FROM knowledge_documents d
JOIN knowledge_sources s ON s.source_id = d.source_id
JOIN knowledge_chunks c ON c.document_id = d.document_id
WHERE d.review_status = 'APPROVED'
  AND c.review_status = 'PENDING_REVIEW'
  AND s.source_key = 'medlineplus_medical_tests'
GROUP BY d.document_id, d.external_id, d.title
ORDER BY d.title
"""

db_url = os.getenv("KNOWLEDGE_DATABASE_URL")
if not db_url:
    raise RuntimeError("KNOWLEDGE_DATABASE_URL missing from .env")

with psycopg.connect(db_url, row_factory=dict_row) as conn:
    with conn.cursor() as cur:
        cur.execute(query)
        documents = cur.fetchall()

report = []

for doc in documents:
    did = norm(doc["document_id"])
    external = norm(doc["external_id"])
    title = norm(doc["title"])

    if did in csv_ids:
        status = "MATCH_DOCUMENT_ID"
    elif external and external in csv_external:
        status = "MATCH_EXTERNAL_ID"
    elif title.casefold() in csv_titles:
        status = "TITLE_MATCH_ONLY"
    elif not external:
        status = "MISSING_EXTERNAL_ID"
    else:
        status = "NO_MATCH"

    report.append({
        "title": title,
        "document_id": did,
        "external_id": external,
        "pending_chunks": doc["pending_chunks"],
        "mapping_status": status,
    })

OUTPUT.parent.mkdir(parents=True, exist_ok=True)

with OUTPUT.open("w", encoding="utf-8-sig", newline="") as f:
    writer = csv.DictWriter(
        f,
        fieldnames=[
            "title", "document_id", "external_id",
            "pending_chunks", "mapping_status"
        ]
    )
    writer.writeheader()
    writer.writerows(report)

from collections import Counter
counts = Counter(r["mapping_status"] for r in report)

print("\nMAPPING DIAGNOSTIC")
print("Database documents:", len(documents))
print("CSV documents:", len(rows))
for status, count in counts.items():
    print(f"{status}: {count}")

print("\nReport:", OUTPUT)
print("READ ONLY: Database was not modified.")
