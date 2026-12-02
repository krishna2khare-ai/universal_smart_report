
import hashlib
import json
import re
import uuid

from datetime import datetime, timezone
from pathlib import Path

import pymupdf
from PIL import Image, UnidentifiedImageError


# =========================================================
# PATH CONFIGURATION
# =========================================================

from app.core.paths import ingested_dir


def _storage_dir() -> Path:
    return ingested_dir()


def _metadata_dir() -> Path:
    return ingested_dir() / "metadata"

ALLOWED_EXTENSIONS = {
    ".pdf",
    ".png",
    ".jpg",
    ".jpeg",
    ".webp",
}

MAX_FILE_SIZE = 25 * 1024 * 1024  # 25 MB

MAX_PDF_PAGES = 100

CHUNK_SIZE = 1024 * 1024  # 1 MB

# A page with fewer characters is considered potentially scanned.
MIN_TEXT_CHARACTERS = 30


# =========================================================
# FILE VALIDATION
# =========================================================

def validate_file_signature(file_path: Path, extension: str):

    with open(file_path, "rb") as file:
        header = file.read(16)

    if extension == ".pdf":
        if not header.startswith(b"%PDF-"):
            raise ValueError("Invalid PDF file signature.")

    elif extension == ".png":
        if not header.startswith(b"\x89PNG\r\n\x1a\n"):
            raise ValueError("Invalid PNG file signature.")

    elif extension in {".jpg", ".jpeg"}:
        if not header.startswith(b"\xff\xd8\xff"):
            raise ValueError("Invalid JPEG file signature.")

    elif extension == ".webp":
        if (
            len(header) < 12
            or header[:4] != b"RIFF"
            or header[8:12] != b"WEBP"
        ):
            raise ValueError("Invalid WEBP file signature.")


def validate_image(file_path: Path):

    try:
        with Image.open(file_path) as image:

            image.verify()

        # Reopen after verify because verify invalidates the image object.
        with Image.open(file_path) as image:

            width, height = image.size
            image_format = image.format

            if width <= 0 or height <= 0:
                raise ValueError("Invalid image dimensions.")

            return {
                "width": width,
                "height": height,
                "image_format": image_format,
            }

    except (UnidentifiedImageError, OSError) as exc:
        raise ValueError(
            "The uploaded image is corrupted or unsupported."
        ) from exc


# =========================================================
# PDF CLASSIFICATION
# =========================================================

def inspect_pdf(file_path: Path):

    try:
        document = pymupdf.open(file_path)

    except Exception as exc:
        raise ValueError(
            "Unable to open the uploaded PDF."
        ) from exc

    try:
        if document.is_encrypted:
            raise ValueError(
                "Password-protected PDFs are not supported yet."
            )

        page_count = len(document)

        if page_count == 0:
            raise ValueError("The PDF contains no pages.")

        if page_count > MAX_PDF_PAGES:
            raise ValueError(
                f"PDF exceeds the {MAX_PDF_PAGES}-page limit."
            )

        page_details = []

        text_pages = 0
        scanned_pages = 0

        total_characters = 0

        for page_number, page in enumerate(document, start=1):

            text = page.get_text("text")

            character_count = len(
                re.sub(r"\s+", "", text)
            )

            total_characters += character_count

            if character_count >= MIN_TEXT_CHARACTERS:
                text_pages += 1
                page_type = "DIGITAL_TEXT"
            else:
                scanned_pages += 1
                page_type = "POTENTIALLY_SCANNED"

            page_details.append({
                "page_number": page_number,
                "width": round(page.rect.width, 2),
                "height": round(page.rect.height, 2),
                "text_character_count": character_count,
                "page_type": page_type,
            })

        if text_pages == page_count:
            document_type = "DIGITAL_PDF"

        elif scanned_pages == page_count:
            document_type = "SCANNED_PDF"

        else:
            document_type = "MIXED_PDF"

        return {
            "document_type": document_type,
            "page_count": page_count,
            "text_pages": text_pages,
            "potentially_scanned_pages": scanned_pages,
            "total_text_characters": total_characters,
            "pages": page_details,
        }

    finally:
        document.close()


# =========================================================
# FILE HASH
# =========================================================

def calculate_sha256(file_path: Path):

    sha256 = hashlib.sha256()

    with open(file_path, "rb") as file:

        while True:

            chunk = file.read(CHUNK_SIZE)

            if not chunk:
                break

            sha256.update(chunk)

    return sha256.hexdigest()


# =========================================================
# DOCUMENT INGESTION
# =========================================================

async def ingest_document(upload_file):

    original_filename = upload_file.filename or "uploaded_file"

    extension = Path(original_filename).suffix.lower()

    if extension not in ALLOWED_EXTENSIONS:
        raise ValueError(
            "Unsupported file type. "
            "Allowed formats: PDF, PNG, JPG, JPEG and WEBP."
        )

    document_id = str(uuid.uuid4())

    _storage_dir().mkdir(
        parents=True,
        exist_ok=True
    )

    _metadata_dir().mkdir(
        parents=True,
        exist_ok=True
    )

    saved_file = _storage_dir() / f"{document_id}{extension}"

    total_size = 0

    try:

        # -------------------------------------------------
        # Save uploaded file in chunks.
        # -------------------------------------------------

        with open(saved_file, "wb") as output:

            while True:

                chunk = await upload_file.read(CHUNK_SIZE)

                if not chunk:
                    break

                total_size += len(chunk)

                if total_size > MAX_FILE_SIZE:
                    raise ValueError(
                        "File exceeds the 25 MB upload limit."
                    )

                output.write(chunk)

        if total_size == 0:
            raise ValueError("Uploaded file is empty.")

        # -------------------------------------------------
        # Validate actual file signature.
        # -------------------------------------------------

        validate_file_signature(
            saved_file,
            extension
        )

        # -------------------------------------------------
        # Inspect and classify document.
        # -------------------------------------------------

        if extension == ".pdf":

            inspection = inspect_pdf(saved_file)

            document_type = inspection["document_type"]

        else:

            inspection = validate_image(saved_file)

            document_type = "IMAGE"

        # -------------------------------------------------
        # Calculate file hash.
        # -------------------------------------------------

        sha256 = calculate_sha256(saved_file)

        # -------------------------------------------------
        # Create metadata.
        # -------------------------------------------------

        metadata = {
            "document_id": document_id,
            "original_filename": Path(
                original_filename
            ).name,
            "stored_filename": saved_file.name,
            "file_extension": extension,
            "file_size_bytes": total_size,
            "sha256": sha256,
            "document_type": document_type,
            "ingestion_status": "INGESTED",
            "ingested_at_utc": datetime.now(
                timezone.utc
            ).isoformat(),
            "storage_path": str(saved_file),
            "inspection": inspection,
            "processing_stage": "INGESTION_COMPLETED",
        }

        metadata_file = (
            _metadata_dir() / f"{document_id}.json"
        )

        with open(
            metadata_file,
            "w",
            encoding="utf-8"
        ) as file:

            json.dump(
                metadata,
                file,
                indent=4,
                ensure_ascii=False
            )

        return metadata

    except Exception:

        # Remove incomplete or rejected files.
        if saved_file.exists():
            saved_file.unlink()

        raise

    finally:

        await upload_file.close()
