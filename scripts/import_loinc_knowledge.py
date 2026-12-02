from __future__ import annotations
import argparse, csv, json, os, sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_INPUT = ROOT / "data" / "processed" / "loinc_tests.csv"
SOURCE_KEY = "loinc_2_83"

def clean(v):
    if v is None: return None
    v = str(v).strip()
    return v or None

def load_records(path: Path, limit: int | None = None):
    if not path.exists():
        raise FileNotFoundError(f"LOINC CSV not found: {path}")
    counts, records, seen = Counter(), [], set()
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        fields = {str(x).strip().lower(): x for x in (reader.fieldnames or []) if x}
        code_col = fields.get("loinc_num")
        name_col = fields.get("long_common_name") or fields.get("shortname")
        scope_col = fields.get("catalogue_scope_status")
        if not code_col or not name_col or not scope_col:
            raise ValueError("Required columns: LOINC_NUM, LONG_COMMON_NAME (or SHORTNAME), catalogue_scope_status. Refusing to import an unclassified catalogue.")
        for row in reader:
            code, name = clean(row.get(code_col)), clean(row.get(name_col))
            scope = clean(row.get(scope_col)) or "UNCLASSIFIED"
            counts[scope] += 1
            if scope != "LAB_CANDIDATE" or not code or not name or code in seen:
                continue
            seen.add(code)
            props = {}
            for key in ("component","property","time_aspct","system","scale_typ","method_typ","class","classtype","order_obs","status","versionlastchanged","version_firstreleased"):
                col = fields.get(key)
                if col and clean(row.get(col)):
                    props[key] = clean(row.get(col))
            short_col = fields.get("shortname")
            synonyms = []
            short = clean(row.get(short_col)) if short_col else None
            if short and short.casefold() != name.casefold():
                synonyms.append(short)
            records.append({
                "code": code, "name": name, "synonyms": synonyms,
                "category": props.get("class"), "specimen": props.get("system"),
                "properties": props
            })
            if limit and len(records) >= limit: break
    return records, dict(counts)

def main():
    ap = argparse.ArgumentParser(description="Import LAB_CANDIDATE LOINC terminology.")
    ap.add_argument("--input", default=str(DEFAULT_INPUT))
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    if args.limit < 0: ap.error("--limit must be >= 0")
    try:
        records, counts = load_records(Path(args.input), args.limit or None)
        print("LOINC KNOWLEDGE IMPORT SUMMARY")
        print(f"Eligible records loaded: {len(records)}")
        print(f"Scope counts: {json.dumps(counts, sort_keys=True)}")
        if args.dry_run:
            print("Mode: DRY RUN (no database writes)")
            for r in records[:5]: print(f"{r['code']} | {r['name']}")
            return 0
        url = os.getenv("KNOWLEDGE_DATABASE_URL", "").strip()
        if not url: raise ValueError("KNOWLEDGE_DATABASE_URL is not set.")
        import psycopg
        from psycopg.types.json import Jsonb
        with psycopg.connect(url) as conn:
            with conn.cursor() as cur:
                cur.execute("""
                    INSERT INTO knowledge_sources
                    (source_key, source_name, publisher, source_type, permitted_use,
                     content_use_allowed, requires_attribution, attribution_text)
                    VALUES (%s, %s, %s, 'TERMINOLOGY', 'METADATA_ONLY', FALSE, TRUE, %s)
                    ON CONFLICT (source_key) DO UPDATE SET
                      source_name=EXCLUDED.source_name, publisher=EXCLUDED.publisher,
                      source_type=EXCLUDED.source_type, updated_at=NOW()
                    RETURNING source_id
                """, (SOURCE_KEY, "LOINC version 2.83", "Regenstrief Institute",
                      "LOINC terminology; terminology data only, not patient-specific clinical interpretation."))
                source_id = cur.fetchone()[0]
                for r in records:
                    cur.execute("""
                        INSERT INTO laboratory_test_concepts
                        (canonical_name, category, specimen, loinc_code, loinc_display,
                         synonyms, properties, review_status)
                        VALUES (%s,%s,%s,%s,%s,%s,%s,'PENDING_REVIEW')
                        ON CONFLICT (loinc_code) DO UPDATE SET
                          canonical_name=EXCLUDED.canonical_name,
                          category=COALESCE(EXCLUDED.category, laboratory_test_concepts.category),
                          specimen=COALESCE(EXCLUDED.specimen, laboratory_test_concepts.specimen),
                          loinc_display=EXCLUDED.loinc_display,
                          synonyms=EXCLUDED.synonyms,
                          properties=EXCLUDED.properties,
                          updated_at=NOW()
                    """, (r["name"], r["category"], r["specimen"], r["code"], r["name"],
                          Jsonb(r["synonyms"]), Jsonb({**r["properties"], "terminology_source_key": SOURCE_KEY, "knowledge_role": "TERMINOLOGY_ONLY"})))
                cur.execute("""
                    INSERT INTO knowledge_ingestion_runs
                    (source_id, run_type, status, records_seen, records_created, metadata)
                    VALUES (%s,'LOINC_TERMINOLOGY_IMPORT','COMPLETED',%s,%s,%s)
                """, (source_id, len(records), len(records), Jsonb({
                    "source_file": str(args.input), "scope_filter": "LAB_CANDIDATE",
                    "limit": args.limit or None, "source_version": "2.83"
                })))
            conn.commit()
        print(f"Database records upserted: {len(records)}")
        print("Review status: PENDING_REVIEW for new concepts")
        print("Embeddings: NOT CREATED (terminology only)")
        print("Status: COMPLETED")
        return 0
    except Exception as exc:
        print(f"LOINC import failed: {type(exc).__name__}: {exc}")
        return 1

if __name__ == "__main__":
    raise SystemExit(main())
