
import json
import uuid
import shutil

from datetime import datetime, timezone
from pathlib import Path

import pymupdf
from PIL import Image, UnidentifiedImageError

from app.services.ingestion.document_metadata_extractor import (
    extract_document_metadata,
)
from app.services.ingestion.text_layer import PageTextLayer, read_text_layer


# =========================================================
# PATH CONFIGURATION
# =========================================================

from app.core.paths import ingested_dir, processed_dir  # noqa: E402

# A page with fewer non-whitespace characters is treated as scanned.
MIN_TEXT_CHARACTERS = 30


def has_text_layer(text: str) -> bool:
    return len("".join((text or "").split())) >= MIN_TEXT_CHARACTERS

RENDER_DPI = 200
MAX_PDF_PAGES = 100

SUPPORTED_IMAGE_EXTENSIONS = {
    ".png",
    ".jpg",
    ".jpeg",
    ".webp",
}


# =========================================================
# HELPER: LOAD DOCUMENT METADATA
# =========================================================

def load_document_metadata(document_id: str):

    try:
        uuid.UUID(document_id)
    except ValueError:
        raise ValueError("Invalid document ID.")

    metadata_file = ingested_dir() / "metadata" / f"{document_id}.json"

    if not metadata_file.exists():
        raise FileNotFoundError(
            f"Metadata not found for document: {document_id}"
        )

    with open(metadata_file, "r", encoding="utf-8") as file:
        metadata = json.load(file)

    return metadata


# =========================================================
# HELPER: RESOLVE ORIGINAL FILE
# =========================================================


def resolve_original_file(metadata):
    """
    Resolve the original document safely.

    Supports projects moved to a new directory by resolving the stored
    filename inside the current ingestion directory. Never reads files
    outside the ingestion directory.
    """
    allowed_root = ingested_dir().resolve()

    # First try the recorded path.
    recorded_path = Path(metadata["storage_path"]).resolve()

    try:
        recorded_path.relative_to(allowed_root)
        if recorded_path.exists() and recorded_path.is_file():
            return recorded_path
    except ValueError:
        pass

    # Fallback for projects moved to another directory.
    stored_filename = (
        metadata.get("stored_filename")
        or Path(metadata["storage_path"]).name
    )

    fallback_path = (allowed_root / stored_filename).resolve()

    try:
        fallback_path.relative_to(allowed_root)
    except ValueError:
        raise ValueError(
            "Resolved document path is outside the ingestion directory."
        )

    if not fallback_path.exists() or not fallback_path.is_file():
        raise FileNotFoundError(
            f"Original document not found in current ingestion directory: "
            f"{fallback_path}"
        )

    # Verify file integrity when the original SHA256 is available.
    expected_hash = metadata.get("sha256")
    if expected_hash:
        import hashlib

        digest = hashlib.sha256()
        with open(fallback_path, "rb") as file:
            for chunk in iter(lambda: file.read(1024 * 1024), b""):
                digest.update(chunk)

        if digest.hexdigest().lower() != expected_hash.lower():
            raise ValueError(
                "Document SHA256 mismatch. The file in the current "
                "ingestion directory may not be the original upload."
            )

    return fallback_path



# =========================================================
# DIGITAL PDF PAGE PROCESSING
# =========================================================

def _extract_digital_layout(page, layer: PageTextLayer | None = None):
    """Return coordinate-aware words, lines and text spans from a PDF page.

    Words and spans come from the page's text layer decision (FR-EXT-11):
    decoded when the layer was shifted, invisible text removed."""
    layer = layer or read_text_layer(page)
    words = layer.words
    word_items = []
    line_groups = {}

    for item in words:
        # PyMuPDF word tuple: x0, y0, x1, y1, word, block, line, word_no.
        x0, y0, x1, y1, word = item[:5]
        block_no = int(item[5]) if len(item) > 5 else 0
        line_no = int(item[6]) if len(item) > 6 else 0
        word_no = int(item[7]) if len(item) > 7 else 0
        entry = {
            "text": str(word),
            "bbox": [round(float(x0), 2), round(float(y0), 2),
                     round(float(x1), 2), round(float(y1), 2)],
            "block_number": block_no,
            "line_number": line_no,
            "word_number": word_no,
        }
        word_items.append(entry)
        line_groups.setdefault((block_no, line_no), []).append(entry)

    lines = []
    for (block_no, line_no), entries in sorted(
        line_groups.items(), key=lambda pair: (
            min(x["bbox"][1] for x in pair[1]),
            min(x["bbox"][0] for x in pair[1])
        )
    ):
        lines.append({
            "text": " ".join(x["text"] for x in sorted(
                entries, key=lambda x: x["word_number"]
            )),
            "bbox": [
                round(min(x["bbox"][0] for x in entries), 2),
                round(min(x["bbox"][1] for x in entries), 2),
                round(max(x["bbox"][2] for x in entries), 2),
                round(max(x["bbox"][3] for x in entries), 2),
            ],
            "block_number": block_no,
            "line_number": line_no,
        })

    spans = [
        {
            "text": span["text"].strip(),
            "bbox": [round(float(v), 2) for v in span["bbox"]],
            "font": span["font"],
            "font_size": round(float(span["size"]), 2),
            "flags": span["flags"],
            "block_number": span["block_number"],
            "line_number": span["line_number"],
            "span_number": span["span_number"],
        }
        for span in layer.spans
    ]

    return {
        "coordinate_system": "PDF_POINTS_TOP_LEFT_ORIGIN",
        "page_width": round(float(page.rect.width), 2),
        "page_height": round(float(page.rect.height), 2),
        "words": word_items,
        "lines": lines,
        "spans": spans,
    }


def _classify_page_content(text):
    """Classify page content without changing the extraction page type."""
    compact = " ".join((text or "").lower().split())
    if not compact:
        return "EMPTY"

    analyte_markers = (
        "haemoglobin", "hemoglobin", "rbc count", "pcv", "mcv", "mch",
        "mchc", "rdw", "total leucocytes", "wbc count", "neutrophils",
        "lymphocytes", "monocytes", "eosinophils", "basophils",
        "platelet count", "mean platelet volume", "mpv", "pdw", "plcr",
        "pct", "urine routine analysis", "specific gravity",
        "reaction, ph", "pus cells", "epithelial cell", "ketone bodies",
        "bile pigments", "bile salts",
    )
    if any(marker in compact for marker in analyte_markers):
        return "CLINICAL_RESULTS"
    if any(marker in compact for marker in (
        "verified & certified", "consultant pathologist", "end of report"
    )):
        return "ADMINISTRATIVE"
    if any(marker in compact for marker in (
        "name", "registered date", "pid no", "age / gender"
    )):
        return "HEADER_ONLY"
    return "TEXT_ONLY"


def process_digital_page(page, page_number, output_dir, layer: PageTextLayer | None = None):

    layer = layer or read_text_layer(page)
    text = layer.text

    text_dir = output_dir / "extracted_text"
    text_dir.mkdir(parents=True, exist_ok=True)
    text_file = text_dir / f"page_{page_number:03d}.txt"

    with open(text_file, "w", encoding="utf-8") as file:
        file.write(text)

    layout_dir = output_dir / "layout"
    layout_dir.mkdir(parents=True, exist_ok=True)
    layout_file = layout_dir / f"page_{page_number:03d}.json"
    layout = _extract_digital_layout(page, layer)
    with open(layout_file, "w", encoding="utf-8") as file:
        json.dump(layout, file, indent=2, ensure_ascii=False)

    return {
        "page_number": page_number,
        "page_type": "DIGITAL_TEXT",
        "content_type": _classify_page_content(text),
        "width": round(page.rect.width, 2),
        "height": round(page.rect.height, 2),
        "text_character_count": len(text.strip()),
        "text_file": str(text_file),
        "layout_file": str(layout_file),
        "image_file": None,
        "ocr_required": False,
        "processing_status": "TEXT_EXTRACTED",
        "text_layer_status": layer.status,
        "text_layer_offset": layer.offset,
        "warnings": list(layer.warnings),
    }


# =========================================================
# SCANNED PDF PAGE PROCESSING
# =========================================================

def process_scanned_page(page, page_number, output_dir):

    pages_dir = output_dir / "pages"
    pages_dir.mkdir(parents=True, exist_ok=True)

    image_file = pages_dir / f"page_{page_number:03d}.png"

    matrix = pymupdf.Matrix(
        RENDER_DPI / 72,
        RENDER_DPI / 72
    )

    pixmap = page.get_pixmap(
        matrix=matrix,
        colorspace=pymupdf.csRGB,
        alpha=False
    )

    pixmap.save(image_file)

    return {
        "page_number": page_number,
        "page_type": "POTENTIALLY_SCANNED",
        "width": round(page.rect.width, 2),
        "height": round(page.rect.height, 2),
        "rendered_width_pixels": pixmap.width,
        "rendered_height_pixels": pixmap.height,
        "text_character_count": 0,
        "text_file": None,
        "image_file": str(image_file),
        "ocr_required": True,
        "processing_status": "IMAGE_RENDERED",
    }


# =========================================================
# PDF PROCESSING
# =========================================================

def process_pdf(original_file, output_dir):

    document = pymupdf.open(original_file)

    try:

        if document.is_encrypted:
            raise ValueError(
                "Password-protected PDFs cannot be processed."
            )

        page_count = len(document)

        if page_count == 0:
            raise ValueError("PDF contains no pages.")

        if page_count > MAX_PDF_PAGES:
            raise ValueError(
                f"PDF exceeds the {MAX_PDF_PAGES}-page limit."
            )

        page_results = []

        for index, page in enumerate(document):

            page_number = index + 1

            # FR-EXT-11: a garbled text layer is decoded when one constant
            # code-point offset makes it readable, otherwise the page is OCRed.
            layer = read_text_layer(page)

            # Use the same initial threshold as ingestion.
            if layer.usable and has_text_layer(layer.text):

                result = process_digital_page(
                    page,
                    page_number,
                    output_dir,
                    layer,
                )

            else:

                result = process_scanned_page(
                    page,
                    page_number,
                    output_dir
                )
                if not layer.usable:
                    result["text_layer_status"] = layer.status
                    result["warnings"] = list(layer.warnings)

            page_results.append(result)

        return page_results

    finally:
        document.close()


# =========================================================
# IMAGE PROCESSING
# =========================================================

def process_image(original_file, output_dir):

    extension = original_file.suffix.lower()

    if extension not in SUPPORTED_IMAGE_EXTENSIONS:
        raise ValueError("Unsupported image format.")

    pages_dir = output_dir / "pages"
    pages_dir.mkdir(parents=True, exist_ok=True)

    image_file = pages_dir / "page_001.png"

    try:

        with Image.open(original_file) as image:

            image.load()

            # Normalise orientation and colour mode.
            image = image.convert("RGB")

            width, height = image.size

            image.save(
                image_file,
                format="PNG",
                optimize=True
            )

    except (UnidentifiedImageError, OSError) as exc:

        raise ValueError(
            "Unable to process the uploaded image."
        ) from exc

    return [{
        "page_number": 1,
        "page_type": "IMAGE",
        "width": width,
        "height": height,
        "text_character_count": 0,
        "text_file": None,
        "image_file": str(image_file),
        "ocr_required": True,
        "processing_status": "IMAGE_NORMALISED",
    }]


# =========================================================
# MAIN DOCUMENT PROCESSOR
# =========================================================

def process_document(document_id: str):

    print(f"\nProcessing document: {document_id}")

    metadata = load_document_metadata(document_id)

    original_file = resolve_original_file(metadata)

    output_dir = processed_dir() / document_id

    # Reset only page-processor-owned folders; preserve other pipeline outputs.
    output_dir.mkdir(parents=True, exist_ok=True)
    for folder_name in ("extracted_text", "layout", "pages"):
        owned_folder = output_dir / folder_name
        if owned_folder.exists():
            shutil.rmtree(owned_folder)

    old_manifest = output_dir / "page_manifest.json"
    if old_manifest.exists():
        old_manifest.unlink()

    extension = original_file.suffix.lower()

    # -----------------------------------------------------
    # Route based on actual file extension.
    # -----------------------------------------------------

    if extension == ".pdf":

        page_results = process_pdf(original_file, output_dir)
        document_metadata = extract_document_metadata(original_file, document_id)

    elif extension in SUPPORTED_IMAGE_EXTENSIONS:

        page_results = process_image(original_file, output_dir)
        document_metadata = {
            "schema_version": "1.0",
            "document_id": document_id,
            "source_file": original_file.name,
            "extraction_status": "PENDING_OCR",
            "patient": {},
            "report": {},
            "pages": [{"page_number": 1, "text_extraction_status": "OCR_REQUIRED"}],
            "ocr_required_pages": [1],
            "review_note": "Image text has not yet been processed by OCR.",
        }

    else:

        raise ValueError("Unsupported document format for page processing.")

    metadata_output = output_dir / "document_metadata.json"
    with open(metadata_output, "w", encoding="utf-8") as file:
        json.dump(document_metadata, file, indent=2, ensure_ascii=False)

    # -----------------------------------------------------
    # Generate page manifest.
    # -----------------------------------------------------

    digital_pages = sum(
        1 for page in page_results
        if page["page_type"] == "DIGITAL_TEXT"
    )

    ocr_pages = sum(
        1 for page in page_results
        if page["ocr_required"]
    )

    manifest = {
        "document_id": document_id,
        "original_filename": (metadata.get("original_filename") or metadata.get("filename") or original_file.name),
        "original_document_type": metadata["document_type"],
        "processing_status": "PAGE_PROCESSING_COMPLETED",
        "processed_at_utc": datetime.now(
            timezone.utc
        ).isoformat(),
        "total_pages": len(page_results),
        "digital_text_pages": digital_pages,
        "pages_requiring_ocr": ocr_pages,
        "render_dpi": RENDER_DPI,
        "document_metadata_file": str(metadata_output),
        "pages": page_results,
    }

    manifest_file = output_dir / "page_manifest.json"

    with open(
        manifest_file,
        "w",
        encoding="utf-8"
    ) as file:

        json.dump(
            manifest,
            file,
            indent=4,
            ensure_ascii=False
        )

    print("\n" + "=" * 55)
    print("PAGE PROCESSING COMPLETED")
    print("=" * 55)

    print(f"Document ID: {document_id}")
    print(f"Total pages: {len(page_results)}")
    print(f"Digital text pages: {digital_pages}")
    print(f"Pages requiring OCR: {ocr_pages}")
    print(f"Output directory: {output_dir}")
    print(f"Metadata extraction: {document_metadata.get('extraction_status', 'PENDING_REVIEW')}")

    return manifest


if __name__ == "__main__":

    import argparse

    parser = argparse.ArgumentParser(
        description="Process an ingested laboratory document."
    )

    parser.add_argument(
        "document_id",
        help="UUID of an already ingested document."
    )

    args = parser.parse_args()

    result = process_document(args.document_id)

    print("\nManifest:")
    print(json.dumps(result, indent=4, ensure_ascii=False))
