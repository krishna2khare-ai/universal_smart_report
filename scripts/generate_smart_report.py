"""Generate draft Smart Reports from original laboratory PDFs (FR-PDF-01).

Runs the same pipeline as POST /api/v1/reports/generate-from-file on one PDF, a
folder of PDFs, or several of either. Each input is either GENERATED (PDF + JSON
under <storage>/generated_reports/), REJECTED with a reason (image, unreadable
PDF, previously generated Smart Report, no laboratory observations) or FAILED
at a named stage. Set SMART_REPORT_STORAGE_DIR to choose <storage>.

macOS / Linux:
    python scripts/generate_smart_report.py path/to/report.pdf
Windows PowerShell:
    $env:PYTHONPATH = "."
    python scripts\\generate_smart_report.py path\\to\\folder --summary run_summary.json
    python scripts\\generate_smart_report.py path\\to\\report.pdf --variant all

--variant picks the design (FR-VIS-02): classic (default), clinic, health-picture,
vivid, or all. Each variant is written as <doc_id>_smart_report_<variant>_draft.pdf;
the JSON payload is written once.

Exit code: 0 when every input was generated or rejected with a reason,
1 when any input failed, 2 when no input file was found.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.services.report_generation.variants import (  # noqa: E402
    ALL_VARIANTS,
    DEFAULT_VARIANT,
    VARIANT_NAMES,
)
from app.services.smart_report import pipeline  # noqa: E402


def collect_inputs(paths: list[Path]) -> list[Path]:
    """Files given directly, plus the visible report-like files (PDFs and images) inside given folders.

    Images are kept so they are REJECTED with a reason; other files in a folder (answer keys, notes)
    are skipped. A file named directly is always processed."""
    report_like = {".pdf", ".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp"}
    files: list[Path] = []
    for path in paths:
        if path.is_dir():
            files.extend(
                sorted(
                    item for item in path.iterdir()
                    if item.is_file() and not item.name.startswith(".") and item.suffix.lower() in report_like
                )
            )
        else:
            files.append(path)
    return files


def convert(path: Path, include_explanations: bool, variant: str = DEFAULT_VARIANT) -> dict[str, Any]:
    """Run the pipeline on one file and describe the outcome."""
    outcome: dict[str, Any] = {"input": str(path)}
    try:
        result = pipeline.generate_smart_report(path, include_explanations=include_explanations, variants=variant)
    except pipeline.InputRejected as exc:
        return {**outcome, "status": "REJECTED", "reason": exc.reason.value, "stage": exc.stage, "message": exc.message}
    except pipeline.PipelineStageError as exc:
        return {**outcome, "status": "FAILED", "stage": exc.stage, "message": exc.message}
    except FileNotFoundError as exc:
        return {**outcome, "status": "FAILED", "stage": "input", "message": str(exc)}

    overview = result.report["overview"]
    return {
        **outcome,
        "status": "GENERATED",
        "document_id": result.document_id,
        "pdf": str(result.pdf_path),
        "pdfs": {name: str(pdf) for name, pdf in (result.pdf_paths or {}).items()},
        "json": str(result.json_path),
        "observations": overview["total_observations"],
        "normal": overview["normal"],
        "abnormal": overview["abnormal"],
        "unclassified": overview["unclassified"],
        "explained": overview["explained"],
        "warnings": len(result.report["processing_warnings"]),
    }


def describe(outcome: dict[str, Any]) -> str:
    name = Path(outcome["input"]).name
    if outcome["status"] == "GENERATED":
        return (
            f"GENERATED {name}: {outcome['observations']} observations, "
            f"{outcome['explained']} explained, {outcome['warnings']} warnings -> {outcome['pdf']}"
        )
    if outcome["status"] == "REJECTED":
        return f"REJECTED  {name}: {outcome['reason']} - {outcome['message']}"
    return f"FAILED    {name}: {outcome['stage']} - {outcome['message']}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("inputs", nargs="+", type=Path, help="PDF files and/or folders of PDFs")
    parser.add_argument("--no-explanations", action="store_true", help="skip knowledge retrieval and the LLM")
    parser.add_argument("--summary", type=Path, help="also write the run summary as JSON to this file")
    parser.add_argument(
        "--variant",
        choices=(*VARIANT_NAMES, ALL_VARIANTS),
        default=DEFAULT_VARIANT,
        help=f"report design (default {DEFAULT_VARIANT}); 'all' writes every variant",
    )
    args = parser.parse_args(argv)

    files = collect_inputs(args.inputs)
    if not files:
        print("No input files found.", file=sys.stderr)
        return 2

    outcomes = []
    for path in files:
        outcome = convert(path, include_explanations=not args.no_explanations, variant=args.variant)
        outcomes.append(outcome)
        print(describe(outcome), flush=True)

    counts = {status: sum(item["status"] == status for item in outcomes) for status in ("GENERATED", "REJECTED", "FAILED")}
    print(f"\n{counts['GENERATED']} generated, {counts['REJECTED']} rejected, {counts['FAILED']} failed")
    if args.summary:
        args.summary.parent.mkdir(parents=True, exist_ok=True)
        args.summary.write_text(json.dumps({"counts": counts, "outcomes": outcomes}, indent=2), encoding="utf-8")
    return 1 if counts["FAILED"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
