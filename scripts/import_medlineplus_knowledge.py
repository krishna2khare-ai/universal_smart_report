from __future__ import annotations

import argparse
import csv
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from app.services.smart_report.knowledge_ingestion.medlineplus_client import (
    lookup_lab_test, RateLimiter, MedlinePlusError, clean_display_excerpt
)

INPUT_FILE = PROJECT_ROOT / "data" / "processed" / "loinc_tests.csv"
OUTPUT_DIR = PROJECT_ROOT / "data" / "processed" / "medlineplus"
RECORDS_FILE = OUTPUT_DIR / "medlineplus_lab_matches.jsonl"
STATUS_FILE = OUTPUT_DIR / "medlineplus_lookup_status.csv"
CACHE_FILE = OUTPUT_DIR / "medlineplus_cache.json"


def load_tests(path: Path, limit: int | None = None, codes: list[str] | None = None):
    """Load canonical names from the complete LOINC CSV.

    General imports remain restricted to LAB_CANDIDATE rows. Explicit --codes
    lookups may resolve any code present in the catalogue so targeted tests
    do not silently lose their canonical name because of scope classification.
    """
    if not path.exists():
        raise FileNotFoundError(
            f"LOINC input not found: {path}. Run the existing LOINC importer first."
        )

    all_tests = {}
    eligible_tests = {}
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if not reader.fieldnames:
            raise ValueError("LOINC input CSV has no header.")
        fields = {f.strip().lower(): f for f in reader.fieldnames if f}
        code_col = fields.get("loinc_num")
        name_col = (
            fields.get("long_common_name")
            or fields.get("long_common_name")
            or fields.get("shortname")
        )
        scope_col = fields.get("catalogue_scope_status")
        if not code_col:
            raise ValueError("LOINC input must contain LOINC_NUM.")

        for row in reader:
            code = (row.get(code_col) or "").strip()
            if not code:
                continue
            name = (row.get(name_col) or "").strip() if name_col else ""
            item = {"loinc_code": code, "test_name": name}
            all_tests.setdefault(code, item)
            scope = (row.get(scope_col) or "").strip() if scope_col else ""
            if not scope or scope == "LAB_CANDIDATE":
                eligible_tests.setdefault(code, item)

    if codes:
        requested = list(dict.fromkeys(
            str(code).strip() for code in codes if str(code).strip()
        ))
        # Explicit targeted codes use the full catalogue for name resolution.
        values = [
            all_tests.get(code, {"loinc_code": code, "test_name": ""})
            for code in requested
        ]
    else:
        values = list(eligible_tests.values())

    return values[:limit] if limit else values


def read_json(path: Path):
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def migrate_cached_records(matches_by_code: dict, tests: list[dict]) -> int:
    """Backfill names and reduce legacy cached HTML summaries to short excerpts.

    This migration runs before cache export, including when every requested
    code is skipped. It prevents old full-length HTML summaries from surviving
    in the JSONL output after the importer is upgraded.
    """
    names_by_code = {
        item["loinc_code"]: item.get("test_name", "")
        for item in tests
        if item.get("test_name")
    }
    changed = 0
    for code, records in list(matches_by_code.items()):
        if not isinstance(records, list):
            continue
        canonical_name = names_by_code.get(code, "")
        for record in records:
            if not isinstance(record, dict):
                continue
            if canonical_name and record.get("test_name") != canonical_name:
                record["test_name"] = canonical_name
                changed += 1
            old_snippet = record.get("snippet", "")
            cleaned = clean_display_excerpt(old_snippet, max_chars=300)
            if cleaned != old_snippet:
                record["snippet"] = cleaned
                changed += 1
            record["snippet_policy"] = "SHORT_DISPLAY_EXCERPT_ONLY_NOT_FOR_EMBEDDING"
            record["content_policy"] = "METADATA_SHORT_EXCERPT_AND_LINK_ONLY"
    return changed


def main():
    parser = argparse.ArgumentParser(description="Import MedlinePlus Connect metadata for LOINC lab tests.")
    parser.add_argument("--input", default=str(INPUT_FILE))
    parser.add_argument("--codes", default="", help="Comma- or semicolon-separated LOINC codes for a targeted test, e.g. 3187-2.")
    parser.add_argument("--limit", type=int, default=0, help="Maximum codes to process (use 5 for a smoke test).")
    parser.add_argument("--interval", type=float, default=1.0, help="Seconds between requests; default 1.0.")
    parser.add_argument("--retry-errors", action="store_true", help="Retry codes previously recorded as ERROR.")
    args = parser.parse_args()

    input_path = Path(args.input)
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    requested_codes = [part.strip() for part in args.codes.replace(";", ",").split(",") if part.strip()]
    tests = load_tests(input_path, args.limit or None, requested_codes or None)
    cache = read_json(CACHE_FILE)
    status_by_code = cache.get("status", {})
    matches_by_code = cache.get("matches", {})

    # Resolve names for all cached codes, not only the current --codes subset,
    # then migrate legacy records before any JSONL/cache export.
    cached_codes = list(matches_by_code.keys())
    cached_tests = load_tests(input_path, codes=cached_codes) if cached_codes else []
    migration_changes = migrate_cached_records(
        matches_by_code,
        [*cached_tests, *tests],
    )

    limiter = RateLimiter(max(0.7, args.interval))
    matched = no_match = errors = skipped = 0
    status_rows = []

    for index, item in enumerate(tests, start=1):
        code, name = item["loinc_code"], item["test_name"]
        previous = status_by_code.get(code)
        if previous and previous.get("status") in {"MATCHED", "NO_MATCH"}:
            # Backfill canonical names into older cache entries created by
            # targeted lookups before full-catalogue name resolution existed.
            for record in matches_by_code.get(code, []):
                if name and not record.get("test_name"):
                    record["test_name"] = name
            skipped += 1
            status_rows.append({
                "loinc_code": code,
                "test_name": name,
                "status": previous.get("status", ""),
                "detail": previous.get("detail", ""),
                "checked_at": previous.get("checked_at", ""),
            })
            continue
        if previous and previous.get("status") == "ERROR" and not args.retry_errors:
            errors += 1
            status_rows.append({
                "loinc_code": code,
                "test_name": name,
                "status": previous.get("status", ""),
                "detail": previous.get("detail", ""),
                "checked_at": previous.get("checked_at", ""),
            })
            continue

        limiter.wait()
        try:
            records = lookup_lab_test(code, name)
            if records:
                matches_by_code[code] = records
                status = "MATCHED"
                matched += 1
            else:
                matches_by_code.pop(code, None)
                status = "NO_MATCH"
                no_match += 1
            detail = ""
        except MedlinePlusError as exc:
            status = "ERROR"
            detail = str(exc)
            errors += 1

        status_by_code[code] = {
            "status": status,
            "detail": detail,
            "checked_at": datetime.now(timezone.utc).isoformat(),
        }
        status_rows.append({
            "loinc_code": code,
            "test_name": name,
            "status": status,
            "detail": detail,
            "checked_at": status_by_code[code]["checked_at"],
        })

        # Persist after each code so an interrupted run can resume safely.
        CACHE_FILE.write_text(json.dumps({
            "source": "MedlinePlus Connect",
            "updated_at": datetime.now(timezone.utc).isoformat(),
            "status": status_by_code,
            "matches": matches_by_code,
        }, ensure_ascii=False, indent=2), encoding="utf-8")

        if index % 25 == 0:
            print(f"Processed {index}/{len(tests)} codes...")

    # Persist any cache metadata backfills even when every code was cached.
    CACHE_FILE.write_text(json.dumps({
        "source": "MedlinePlus Connect",
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "status": status_by_code,
        "matches": matches_by_code,
    }, ensure_ascii=False, indent=2), encoding="utf-8")

    with STATUS_FILE.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=["loinc_code", "test_name", "status", "detail", "checked_at"],
            extrasaction="ignore",
        )
        writer.writeheader()
        writer.writerows(status_rows)

    with RECORDS_FILE.open("w", encoding="utf-8") as handle:
        for code, records in matches_by_code.items():
            for record in records:
                handle.write(json.dumps(record, ensure_ascii=False) + "\n")

    print("\nMEDLINEPLUS LOOKUP SUMMARY")
    print(f"Input eligible LOINC codes : {len(tests)}")
    print(f"New matches this run      : {matched}")
    print(f"No match this run         : {no_match}")
    print(f"Errors this run           : {errors}")
    print(f"Cached codes skipped      : {skipped}")
    print(f"Cached records normalised : {migration_changes}")
    print(f"Status CSV                : {STATUS_FILE}")
    print(f"Match JSONL               : {RECORDS_FILE}")
    print(f"Resume cache              : {CACHE_FILE}")
    print("\nMedlinePlus excerpts are short display-only text; do not embed them. Follow source terms and link to the original page.")


if __name__ == "__main__":
    main()
