from __future__ import annotations

import argparse
import os
from pathlib import Path
import sys

PROJECT_ROOT = Path(__file__).resolve().parents[1]
MIGRATION = PROJECT_ROOT / "sql" / "knowledge" / "001_create_knowledge_foundation.sql"


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Initialize the separate PostgreSQL + pgvector knowledge database."
    )
    parser.add_argument("--check", action="store_true", help="Only test connection and pgvector.")
    args = parser.parse_args()

    database_url = os.getenv("KNOWLEDGE_DATABASE_URL", "").strip()
    if not database_url:
        print("ERROR: Set KNOWLEDGE_DATABASE_URL before running this script.")
        return 2

    try:
        import psycopg
    except ImportError:
        print("ERROR: psycopg is missing. Install with: pip install 'psycopg[binary]>=3.1'")
        return 2

    try:
        with psycopg.connect(database_url, connect_timeout=10) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT current_database(), current_user, version()")
                db_name, db_user, version = cur.fetchone()
                print(f"Connected database : {db_name}")
                print(f"Connected user     : {db_user}")
                print(f"PostgreSQL         : {version.splitlines()[0]}")

                if args.check:
                    cur.execute("SELECT name, default_version, installed_version FROM pg_available_extensions WHERE name='vector'")
                    row = cur.fetchone()
                    if not row:
                        print("pgvector extension is not available on this PostgreSQL server.")
                        return 3
                    print(f"pgvector available : {row[0]} (installed={row[2] or 'not yet installed'})")
                    return 0

                sql = MIGRATION.read_text(encoding="utf-8")
                cur.execute(sql)
            conn.commit()
        print("Knowledge schema migration completed successfully.")
        print("Created source, document, test, profile, membership, chunk, link and ingestion-run tables.")
        print("MedlinePlus Connect is registered as metadata/link-only and is not embeddable.")
        return 0
    except Exception as exc:
        print(f"Knowledge database initialization failed: {type(exc).__name__}: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
