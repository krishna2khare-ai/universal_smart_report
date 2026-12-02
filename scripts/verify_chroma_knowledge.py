
from pathlib import Path
import os
import chromadb
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")

db_path = Path(os.getenv(
    "CHROMA_DB_PATH",
    str(ROOT / "data" / "vector_db" / "chroma")
))

if not db_path.is_absolute():
    db_path = ROOT / db_path

client = chromadb.PersistentClient(path=str(db_path))
collection = client.get_collection("medical_knowledge")

total = collection.count()

approved = 0
correct_model = 0
wrong_model = 0
missing_metadata = 0

for offset in range(0, total, 100):
    result = collection.get(
        limit=100,
        offset=offset,
        include=["metadatas"]
    )

    for metadata in result["metadatas"]:
        if metadata.get("review_status") == "APPROVED":
            approved += 1

        if metadata.get("embedding_model") == "BAAI/bge-small-en-v1.5":
            correct_model += 1
        else:
            wrong_model += 1

        required = [
            "document_id",
            "title",
            "source_key",
            "review_status",
            "embedding_model"
        ]

        if any(not metadata.get(key) for key in required):
            missing_metadata += 1

print("\nCHROMADB VERIFICATION")
print("=====================")
print("Total records       :", total)
print("Approved records    :", approved)
print("Correct model       :", correct_model)
print("Wrong model         :", wrong_model)
print("Missing metadata    :", missing_metadata)

if total == 125 and approved == 125 and correct_model == 125:
    print("\nRESULT: VERIFICATION PASSED")
else:
    print("\nRESULT: INVESTIGATION REQUIRED")
