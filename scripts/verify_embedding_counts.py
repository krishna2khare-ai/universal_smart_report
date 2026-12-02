import os
import psycopg
from dotenv import load_dotenv

load_dotenv()

conn = psycopg.connect(os.getenv("KNOWLEDGE_DATABASE_URL"))
cur = conn.cursor()

cur.execute("""
    SELECT
        embedding_model,
        embedding_dimension,
        COUNT(*)
    FROM knowledge_chunks
    WHERE review_status = 'APPROVED'
      AND is_embeddable = TRUE
      AND content_use_allowed = TRUE
      AND embedding IS NOT NULL
    GROUP BY embedding_model, embedding_dimension
    ORDER BY embedding_model
""")

print("MODEL | DIMENSION | EMBEDDED CHUNKS")
for row in cur.fetchall():
    print(" | ".join(str(v) for v in row))

cur.close()
conn.close()
