
from pathlib import Path
import os
import psycopg
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")

DB_URL = os.getenv("KNOWLEDGE_DATABASE_URL")

TARGETS = [
    "Ammonia Levels",
    "Blood Glucose Test",
]

SQL = """
SELECT
    d.title,
    c.chunk_index,
    c.review_status,
    c.is_embeddable,
    c.content_use_allowed,
    c.content,
    c.cleaned_content,
    c.content_hash,
    c.metadata
FROM knowledge_chunks c
JOIN knowledge_documents d
    ON d.document_id = c.document_id
WHERE d.title = ANY(%s)
ORDER BY d.title, c.chunk_index;
"""

def main():
    with psycopg.connect(DB_URL) as conn:
        with conn.cursor() as cur:
            cur.execute(SQL, (TARGETS,))
            rows = cur.fetchall()

    for row in rows:
        (
            title, index, status, embeddable,
            allowed, content, cleaned_content,
            content_hash, metadata
        ) = row

        print("\n" + "=" * 85)
        print(f"DOCUMENT       : {title}")
        print(f"CHUNK          : {index}")
        print(f"REVIEW STATUS  : {status}")
        print(f"EMBEDDABLE     : {embeddable}")
        print(f"CONTENT ALLOWED: {allowed}")
        print(f"CONTENT HASH   : {content_hash}")
        print("-" * 85)

        print("\nORIGINAL CONTENT:\n")
        print(content or "[EMPTY]")

        print("\nCLEANED CONTENT:\n")
        print(cleaned_content or "[NOT CLEANED]")

        print("\nMETADATA:\n")
        print(metadata)

if __name__ == "__main__":
    main()
