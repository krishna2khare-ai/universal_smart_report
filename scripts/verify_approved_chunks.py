import os
import psycopg
from dotenv import load_dotenv

load_dotenv()

conn = psycopg.connect(os.getenv("KNOWLEDGE_DATABASE_URL"))
cur = conn.cursor()

cur.execute("""
    SELECT
        review_status,
        content_use_allowed,
        is_embeddable,
        COUNT(*),
        COUNT(cleaned_content)
    FROM knowledge_chunks
    WHERE review_status = 'APPROVED'
      AND content_use_allowed = TRUE
    GROUP BY 1, 2, 3
    ORDER BY 1, 2, 3
""")

print("STATUS | ALLOWED | EMBEDDABLE | COUNT | CLEANED")
for row in cur.fetchall():
    print(" | ".join(str(value) for value in row))

cur.close()
conn.close()
