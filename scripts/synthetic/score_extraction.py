"""Score pipeline extraction output against answer keys (FR-SYN-04).

Compares a document's structured_observations.json (+ document_metadata.json)
with its answer key - the S1 hand-verified oracle or any synthetic key - and
prints per-document and summary scores: observation counts, exact name /
value / unit / range matches after the oracle COMPARISON RULE, normalized-name
hits, specimen, panel, percent/absolute kind, range comparison, forbidden-LOINC
violations, administrative text extracted as observations, and metadata fields.
Read-only: it never writes anywhere except an optional --json-out file.

Usage (from the project root):
    python scripts/synthetic/score_extraction.py --key K.expected.json --output OUT_DIR [--key ... --output ...]
    python scripts/synthetic/score_extraction.py --manifest tests/fixtures/synthetic_lab_reports/manifest.json \\
        --outputs-root ROOT        # ROOT/<stem>/structured_observations.json
    add --json-out scores.json to keep the full result.
"""
from __future__ import annotations

import argparse
import difflib
import json
import re
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from scripts.synthetic.oracle import fold  # noqa: E402

OBSERVATION_FIELDS = ("name", "value", "unit", "range")
QUALITY_FIELDS = ("normalized_name", "specimen", "panel", "kind", "range_comparison")
METADATA_FIELDS = ("patient_name", "patient_id", "age", "age_unit", "sex", "report_date", "registered_datetime",
                   "collected_datetime", "reported_datetime", "referred_by", "laboratory_name")
# Contract field -> key field in the S1 oracle format.
KEY_METADATA_FIELD = {"collected_datetime": "sample_collected_datetime",
                      "reported_datetime": "certified_datetime_any_of"}
# Pre-contract document_metadata.json names, used only when the contract name is absent.
LEGACY_METADATA_ALIASES = {"patient_name": ("name",), "sex": ("gender",), "patient_id": ("pid_no",),
                           "registered_datetime": ("registered_datetime_as_printed",),
                           "collected_datetime": ("sample_collected_datetime_as_printed",),
                           "referred_by": ("referring_provider",)}
KIND_OF_MEASUREMENT = {"PERCENT": "percent", "ABSOLUTE_COUNT": "absolute"}
FUZZY_NAME_RATIO = 0.6
PAGE_MARKER = re.compile(r"^page \d+ of \d+$", re.IGNORECASE)


def _lower(text: str | None) -> str | None:
    folded = fold(text)
    return folded.lower() if folded is not None else None


def _str_or_none(value) -> str | None:
    if value is None:
        return None
    if isinstance(value, dict):
        return _str_or_none(value.get("value"))
    return str(value)


def normalize_actual(observation: dict) -> dict:
    """Read one pipeline observation (contract keys first, older keys as fallback)."""
    return {
        "page": observation.get("source_page", observation.get("page")),
        "name": _str_or_none(observation.get("original_test_name") or observation.get("test_name")),
        "value": _str_or_none(observation.get("result", observation.get("value"))),
        "unit": _str_or_none(observation.get("unit")) or None,
        "range": _str_or_none(observation.get("reference_range")) or None,
        "normalized_name": _str_or_none(observation.get("normalized_test_name")),
        "specimen": _str_or_none(observation.get("specimen")),
        "panel": _str_or_none(observation.get("panel")),
        "measurement_type": _str_or_none(observation.get("measurement_type")),
        "range_comparison": _str_or_none(observation.get("range_comparison")),
        "loinc_code": _str_or_none(observation.get("loinc_code")),
    }


def load_observations(payload) -> list[dict]:
    raw = payload.get("observations", []) if isinstance(payload, dict) else payload
    return [normalize_actual(observation) for observation in raw]


def match_observations(expected: list[dict], actual: list[dict]) -> list[int | None]:
    """For each expected row, the index of its actual row (or None). Greedy in key order.

    Order of preference: same page and same folded name; same folded name on any page;
    same page and the most similar name (difflib ratio >= FUZZY_NAME_RATIO).
    """
    used: set[int] = set()
    pairs: list[int | None] = [None] * len(expected)

    def take(position: int, predicate) -> bool:
        for index, candidate in enumerate(actual):
            if index not in used and predicate(candidate):
                used.add(index)
                pairs[position] = index
                return True
        return False

    for position, row in enumerate(expected):
        name = fold(row["test_name"])
        take(position, lambda c: c["page"] == row["page"] and fold(c["name"]) == name)
    for position, row in enumerate(expected):
        if pairs[position] is None:
            name = fold(row["test_name"])
            take(position, lambda c: fold(c["name"]) == name)
    for position, row in enumerate(expected):
        if pairs[position] is not None:
            continue
        name = _lower(row["test_name"])
        best, best_ratio = None, FUZZY_NAME_RATIO
        for index, candidate in enumerate(actual):
            if index in used or candidate["page"] != row["page"] or not candidate["name"]:
                continue
            ratio = difflib.SequenceMatcher(None, name, _lower(candidate["name"])).ratio()
            if ratio >= best_ratio:
                best, best_ratio = index, ratio
        if best is not None:
            used.add(best)
            pairs[position] = best
    return pairs


def _field_hits(row: dict, actual: dict) -> dict[str, bool | None]:
    """None = not applicable for this row (e.g. no kind in the key)."""
    hits: dict[str, bool | None] = {
        "name": fold(actual["name"]) == fold(row["test_name"]),
        "value": fold(actual["value"]) == fold(row["value"]),
        "unit": fold(actual["unit"]) == fold(row["unit"]),
        "range": fold(actual["range"]) == fold(row["reference_range"]),
        "normalized_name": _lower(actual["normalized_name"]) in {_lower(n) for n in row["normalized_name_any_of"]},
        "specimen": _lower(actual["specimen"]) == _lower(row["specimen"]),
        "panel": _lower(actual["panel"]) in {_lower(p) for p in row["panel_any_of"]},
        "kind": None,
        "range_comparison": None,
    }
    if row.get("kind"):
        hits["kind"] = KIND_OF_MEASUREMENT.get((actual["measurement_type"] or "").upper()) == row["kind"]
    if row.get("range_comparison"):
        hits["range_comparison"] = (actual["range_comparison"] or "").upper() == row["range_comparison"]
    return hits


def _metadata_value(metadata: dict, field: str):
    blocks = [metadata.get("patient") or {}, metadata, metadata.get("report") or {}]
    for name in (field, *LEGACY_METADATA_ALIASES.get(field, ())):
        for block in blocks:
            if isinstance(block, dict) and name in block:
                return _str_or_none(block[name])
    return None


def score_metadata(key_metadata: dict, metadata: dict | None) -> dict[str, dict]:
    results = {}
    for field in METADATA_FIELDS:
        expected = key_metadata.get(KEY_METADATA_FIELD.get(field, field))
        actual = _metadata_value(metadata or {}, field)
        if isinstance(expected, list):
            hit = fold(actual) in {fold(option) for option in expected} if expected else actual is None
        else:
            hit = fold(actual) == fold(expected)
        results[field] = {"expected": expected, "actual": actual, "match": hit}
    return results


def _is_admin_text(name: str | None, excluded: set[str]) -> bool:
    lowered = _lower(name) or ""
    return lowered in excluded or "end of report" in lowered or bool(PAGE_MARKER.match(lowered))


def score_document(key: dict, observations_payload, metadata_payload: dict | None = None) -> dict:
    expected = key["observations"]
    actual = load_observations(observations_payload)
    pairs = match_observations(expected, actual)
    totals = {field: 0 for field in OBSERVATION_FIELDS + QUALITY_FIELDS}
    applicable = {field: 0 for field in totals}
    all_four = 0
    page_mismatches = 0
    forbidden = []
    rows = []
    for row, index in zip(expected, pairs):
        if index is None:
            rows.append({"test_name": row["test_name"], "matched": False})
            for field in totals:
                # A missing row misses every field that would have applied to it.
                if field in OBSERVATION_FIELDS + ("normalized_name", "specimen", "panel") or row.get(field):
                    applicable[field] += 1
            continue
        candidate = actual[index]
        hits = _field_hits(row, candidate)
        for field, hit in hits.items():
            if hit is None:
                continue
            applicable[field] += 1
            totals[field] += int(hit)
        if all(hits[field] for field in OBSERVATION_FIELDS):
            all_four += 1
        if candidate["page"] != row["page"]:
            page_mismatches += 1
        if candidate["loinc_code"] and candidate["loinc_code"] in row.get("forbidden_loinc", []):
            forbidden.append({"test_name": row["test_name"], "loinc_code": candidate["loinc_code"]})
        misses = [field for field, hit in hits.items() if hit is False]
        rows.append({"test_name": row["test_name"], "matched": True, "misses": misses,
                     "actual": {field: candidate[field] for field in ("name", "value", "unit", "range")}})
    matched_indexes = {index for index in pairs if index is not None}
    extras = [actual[i] for i in range(len(actual)) if i not in matched_indexes]
    excluded = {_lower(text) for text in key.get("non_observation_text_must_be_excluded", [])}
    admin = [extra["name"] for extra in extras if _is_admin_text(extra["name"], excluded)]
    expected_per_page = {int(page): count for page, count in key["observations_per_page"].items()}
    actual_per_page: dict[int, int] = {}
    for candidate in actual:
        if isinstance(candidate["page"], int):
            actual_per_page[candidate["page"]] = actual_per_page.get(candidate["page"], 0) + 1
    metadata = score_metadata(key.get("patient_metadata", {}), metadata_payload)
    return {
        "document": key.get("sample_key"),
        "expected_count": len(expected),
        "extracted_count": len(actual),
        "count_exact": len(actual) == len(expected),
        "matched": len(matched_indexes),
        "missing": [row["test_name"] for row, index in zip(expected, pairs) if index is None],
        "extra": [extra["name"] for extra in extras],
        "page_mismatches": page_mismatches,
        "per_page": {page: {"expected": count, "extracted": actual_per_page.get(page, 0)}
                     for page, count in sorted(expected_per_page.items())},
        "field_matches": totals,
        "field_applicable": applicable,
        "all_four_exact": all_four,
        "forbidden_loinc_violations": forbidden,
        "admin_text_as_observation": admin,
        "metadata": metadata,
        "metadata_matches": sum(1 for result in metadata.values() if result["match"]),
        "rows": rows,
    }


def _read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def score_output_dir(key_path: Path, output_dir: Path) -> dict:
    """Score one pipeline output directory; a missing observations file scores as an empty extraction."""
    key = _read_json(key_path)
    observations_path = output_dir / "structured_observations.json"
    metadata_path = output_dir / "document_metadata.json"
    observations = _read_json(observations_path) if observations_path.exists() else {"observations": []}
    metadata = _read_json(metadata_path) if metadata_path.exists() else None
    result = score_document(key, observations, metadata)
    result["key_path"] = str(key_path)
    result["output_dir"] = str(output_dir)
    result["errors"] = [f"missing {path.name}" for path in (observations_path, metadata_path) if not path.exists()]
    return result


def summarize(results: list[dict]) -> dict:
    fields = OBSERVATION_FIELDS + QUALITY_FIELDS
    matches = {field: sum(r["field_matches"][field] for r in results) for field in fields}
    applicable = {field: sum(r["field_applicable"][field] for r in results) for field in fields}
    return {
        "documents": len(results),
        "documents_count_exact": sum(1 for r in results if r["count_exact"]),
        "expected_observations": sum(r["expected_count"] for r in results),
        "extracted_observations": sum(r["extracted_count"] for r in results),
        "matched_observations": sum(r["matched"] for r in results),
        "all_four_exact": sum(r["all_four_exact"] for r in results),
        "field_rate": {field: (matches[field] / applicable[field] if applicable[field] else None)
                       for field in fields},
        "forbidden_loinc_violations": sum(len(r["forbidden_loinc_violations"]) for r in results),
        "admin_text_as_observation": sum(len(r["admin_text_as_observation"]) for r in results),
        "metadata_matches": sum(r["metadata_matches"] for r in results),
        "metadata_fields": len(METADATA_FIELDS) * len(results),
    }


def _ratio(hit: int, total: int) -> str:
    return f"{hit}/{total}" if total else "n/a"


def format_report(results: list[dict], summary: dict) -> str:
    header = (f"{'document':<40} {'count':>9} {'name':>7} {'value':>7} {'unit':>7} {'range':>7} {'4/4':>7} "
              f"{'norm':>7} {'spec':>7} {'panel':>7} {'loinc!':>6} {'admin':>5} {'meta':>6}")
    lines = [header, "-" * len(header)]
    for r in results:
        m, a = r["field_matches"], r["field_applicable"]
        lines.append(
            f"{str(r['document'])[:40]:<40} {r['extracted_count']:>4}/{r['expected_count']:<4} "
            f"{_ratio(m['name'], a['name']):>7} {_ratio(m['value'], a['value']):>7} "
            f"{_ratio(m['unit'], a['unit']):>7} {_ratio(m['range'], a['range']):>7} "
            f"{_ratio(r['all_four_exact'], r['expected_count']):>7} "
            f"{_ratio(m['normalized_name'], a['normalized_name']):>7} {_ratio(m['specimen'], a['specimen']):>7} "
            f"{_ratio(m['panel'], a['panel']):>7} {len(r['forbidden_loinc_violations']):>6} "
            f"{len(r['admin_text_as_observation']):>5} {r['metadata_matches']:>3}/{len(METADATA_FIELDS):<2}")
        for error in r.get("errors", []):
            lines.append(f"    ! {error}")
    lines.append("-" * len(header))
    rates = ", ".join(f"{field}={rate:.3f}" if rate is not None else f"{field}=n/a"
                      for field, rate in summary["field_rate"].items())
    lines.append(f"documents {summary['documents']} (count exact {summary['documents_count_exact']}); "
                 f"observations extracted {summary['extracted_observations']} / expected "
                 f"{summary['expected_observations']}, matched {summary['matched_observations']}, "
                 f"all-four exact {summary['all_four_exact']}")
    lines.append(f"rates: {rates}")
    lines.append(f"forbidden-LOINC violations {summary['forbidden_loinc_violations']}; admin text as observation "
                 f"{summary['admin_text_as_observation']}; metadata {summary['metadata_matches']}/"
                 f"{summary['metadata_fields']}")
    return "\n".join(lines)


def _pairs_from_args(args: argparse.Namespace) -> list[tuple[Path, Path]]:
    pairs = []
    if args.key or args.output:
        if len(args.key or []) != len(args.output or []):
            raise SystemExit("--key and --output must be given the same number of times")
        pairs += list(zip(args.key, args.output))
    if args.manifest:
        if not args.outputs_root:
            raise SystemExit("--manifest needs --outputs-root")
        manifest = _read_json(args.manifest)
        for entry in manifest["documents"]:
            pairs.append((args.manifest.parent / entry["answer_key"], args.outputs_root / entry["stem"]))
    if not pairs:
        raise SystemExit("nothing to score: give --key/--output pairs or --manifest/--outputs-root")
    return pairs


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Score extraction output against answer keys (FR-SYN-04).")
    parser.add_argument("--key", type=Path, action="append", help="answer key (*.expected.json)")
    parser.add_argument("--output", type=Path, action="append", help="pipeline output dir for the matching --key")
    parser.add_argument("--manifest", type=Path, help="synthetic corpus manifest.json")
    parser.add_argument("--outputs-root", type=Path, help="dir holding one output dir per manifest stem")
    parser.add_argument("--json-out", type=Path, help="write the full per-document result here")
    args = parser.parse_args(argv)
    results = [score_output_dir(key, output) for key, output in _pairs_from_args(args)]
    summary = summarize(results)
    print(format_report(results, summary))
    if args.json_out:
        args.json_out.write_text(json.dumps({"summary": summary, "documents": results}, indent=2,
                                            ensure_ascii=False) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
