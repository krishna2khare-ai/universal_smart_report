
import json
import uuid

from datetime import datetime, timezone
from pathlib import Path

from app.core.paths import processed_dir


OCR_CONFIDENCE_THRESHOLD = 0.50

_OCR_ENGINE = None


def get_ocr_engine():
    """Initialise the OCR engine once, on first use (loading it is slow)."""
    global _OCR_ENGINE
    if _OCR_ENGINE is None:
        from rapidocr_onnxruntime import RapidOCR

        _OCR_ENGINE = RapidOCR()
    return _OCR_ENGINE


# =========================================================
# LOAD PAGE MANIFEST
# =========================================================

def load_manifest(document_id):

    try:
        uuid.UUID(document_id)
    except ValueError:
        raise ValueError("Invalid document ID.")

    root = processed_dir()
    document_dir = (root / document_id).resolve()

    try:
        document_dir.relative_to(root.resolve())
    except ValueError:
        raise ValueError("Invalid document storage path.")

    manifest_file = document_dir / "page_manifest.json"

    if not manifest_file.exists():
        raise FileNotFoundError(
            "Page manifest not found. Process the document first."
        )

    with open(manifest_file, "r", encoding="utf-8") as file:
        manifest = json.load(file)

    return manifest, document_dir


# =========================================================
# OCR ONE PAGE
# =========================================================

def run_ocr(image_path):

    if not image_path.exists():
        raise FileNotFoundError(
            f"Page image not found: {image_path}"
        )

    result, elapsed_time = get_ocr_engine()(str(image_path))

    return _recognised_lines(result), elapsed_time


def run_ocr_on_page(page, dpi: int) -> list[dict]:
    """OCR a PyMuPDF page in memory (no files written); same line shape as run_ocr.

    The page is rendered exactly as page_processor renders scanned pages and is
    handed to the engine as PNG bytes, so the engine decodes it the same way as
    the saved page image (a raw RGB array would reach it with swapped channels)."""
    import pymupdf

    pixmap = page.get_pixmap(
        matrix=pymupdf.Matrix(dpi / 72, dpi / 72),
        colorspace=pymupdf.csRGB,
        alpha=False,
    )
    result, _ = get_ocr_engine()(pixmap.tobytes("png"))
    lines = _recognised_lines(result)
    for number, line in enumerate(lines, start=1):
        line["line_number"] = number
    return lines


def _recognised_lines(result) -> list[dict]:
    recognised_lines = []

    if result:

        for item in result:

            if len(item) < 3:
                continue

            box = item[0]
            text = str(item[1]).strip()

            try:
                confidence = float(item[2])
            except (TypeError, ValueError):
                confidence = 0.0

            if not text:
                continue

            recognised_lines.append({
                "text": text,
                "confidence": round(confidence, 4),
                "confidence_status": (
                    "ACCEPTED"
                    if confidence >= OCR_CONFIDENCE_THRESHOLD
                    else "LOW_CONFIDENCE"
                ),
                "bounding_box": box.tolist()
                if hasattr(box, "tolist")
                else box,
            })

    return recognised_lines


# =========================================================
# PROCESS OCR PAGES
# =========================================================

def process_ocr_document(document_id):

    print(f"\nStarting OCR for document: {document_id}")

    manifest, document_dir = load_manifest(document_id)

    ocr_dir = document_dir / "ocr"
    ocr_text_dir = ocr_dir / "text"
    ocr_json_dir = ocr_dir / "json"

    ocr_text_dir.mkdir(parents=True, exist_ok=True)
    ocr_json_dir.mkdir(parents=True, exist_ok=True)

    page_results = []

    total_ocr_pages = 0
    successful_pages = 0
    failed_pages = 0
    low_confidence_lines = 0
    total_lines = 0

    for page in manifest.get("pages", []):

        if not page.get("ocr_required"):
            continue

        total_ocr_pages += 1

        page_number = page["page_number"]

        image_path = Path(page["image_file"]).resolve()

        # Ensure image belongs to this document's processed folder.
        try:
            image_path.relative_to(document_dir.resolve())
        except ValueError:
            raise ValueError(
                f"Invalid image path for page {page_number}."
            )

        try:

            lines, elapsed_time = run_ocr(image_path)

            total_lines += len(lines)

            low_confidence_count = sum(
                1 for line in lines
                if line["confidence_status"] == "LOW_CONFIDENCE"
            )

            low_confidence_lines += low_confidence_count

            extracted_text = "\n".join(
                line["text"] for line in lines
            )

            text_file = (
                ocr_text_dir
                / f"page_{page_number:03d}.txt"
            )

            json_file = (
                ocr_json_dir
                / f"page_{page_number:03d}.json"
            )

            with open(
                text_file,
                "w",
                encoding="utf-8"
            ) as file:

                file.write(extracted_text)

            page_ocr_data = {
                "document_id": document_id,
                "page_number": page_number,
                "source_image": str(image_path),
                "ocr_engine": "RapidOCR",
                "ocr_engine_time": elapsed_time,
                "total_lines": len(lines),
                "low_confidence_lines": low_confidence_count,
                "lines": lines,
                "extracted_text_file": str(text_file),
            }

            with open(
                json_file,
                "w",
                encoding="utf-8"
            ) as file:

                json.dump(
                    page_ocr_data,
                    file,
                    indent=4,
                    ensure_ascii=False
                )

            successful_pages += 1

            page_results.append({
                "page_number": page_number,
                "status": "OCR_COMPLETED",
                "total_lines": len(lines),
                "low_confidence_lines": low_confidence_count,
                "text_file": str(text_file),
                "json_file": str(json_file),
            })

        except Exception as exc:

            failed_pages += 1

            page_results.append({
                "page_number": page_number,
                "status": "OCR_FAILED",
                "error": str(exc),
            })

    # =====================================================
    # SAVE DOCUMENT OCR SUMMARY
    # =====================================================

    ocr_summary = {
        "document_id": document_id,
        "ocr_engine": "RapidOCR",
        "processing_status": (
            "OCR_COMPLETED"
            if failed_pages == 0
            else "OCR_PARTIALLY_COMPLETED"
            if successful_pages > 0
            else "OCR_FAILED"
        ),
        "processed_at_utc": datetime.now(
            timezone.utc
        ).isoformat(),
        "total_ocr_pages": total_ocr_pages,
        "successful_pages": successful_pages,
        "failed_pages": failed_pages,
        "total_recognised_lines": total_lines,
        "low_confidence_lines": low_confidence_lines,
        "confidence_threshold": OCR_CONFIDENCE_THRESHOLD,
        "pages": page_results,
    }

    summary_file = ocr_dir / "ocr_summary.json"

    with open(
        summary_file,
        "w",
        encoding="utf-8"
    ) as file:

        json.dump(
            ocr_summary,
            file,
            indent=4,
            ensure_ascii=False
        )

    print("\n" + "=" * 55)
    print("OCR PROCESSING COMPLETED")
    print("=" * 55)

    print(f"Total OCR pages: {total_ocr_pages}")
    print(f"Successful pages: {successful_pages}")
    print(f"Failed pages: {failed_pages}")
    print(f"Recognised lines: {total_lines}")
    print(f"Low-confidence lines: {low_confidence_lines}")
    print(f"Summary: {summary_file}")

    return ocr_summary


if __name__ == "__main__":

    import argparse

    parser = argparse.ArgumentParser(
        description="Run OCR on processed document pages."
    )

    parser.add_argument(
        "document_id",
        help="Document UUID."
    )

    args = parser.parse_args()

    summary = process_ocr_document(args.document_id)

    print(json.dumps(summary, indent=4, ensure_ascii=False))
