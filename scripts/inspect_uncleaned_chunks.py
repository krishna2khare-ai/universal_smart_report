import os
import psycopg
from dotenv import load_dotenv

load_dotenv()

conn = psycopg.connect(os.getenv("KNOWLEDGE_DATABASE_URL"))
cur = conn.cursor()

cur.execute("""
    SELECT
        d.title,
        k.chunk_index,
        k.section_title,
        k.cleaning_version,
        LEFT(k.content, 250)
    FROM knowledge_chunks k
    JOIN knowledge_documents d ON d.document_id = k.document_id
    WHERE k.review_status = 'APPROVED'
      AND k.content_use_allowed = TRUE
      AND k.is_embeddable = TRUE
      AND (k.cleaned_content IS NULL OR TRIM(k.cleaned_content) = '')
    ORDER BY d.title, k.chunk_index
""")

rows = cur.fetchall()

print(f"Chunks requiring cleaning: {len(rows)}")
for title, index, section, version, preview in rows:
    print(f"\n{title} | Chunk {index}")
    print(f"Section: {section}")
    print(f"Cleaning version: {version}")
    print(f"Content: {preview}")

cur.close()
conn.close()
