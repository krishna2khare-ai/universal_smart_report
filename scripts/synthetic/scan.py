"""Turn selected pages of a digital PDF into "scanned" pages (FR-SYN-01).

A scanned page is the digital page rasterised to grayscale, rotated by a small
seeded skew, given seeded sensor noise and a slight blur, JPEG-compressed and
placed as the only content of a new page: it has no text layer. Unlisted pages
are copied through untouched, so a mixed document keeps its digital pages'
text layer.
"""
from __future__ import annotations

import io
import random

import fitz
import numpy as np
from PIL import Image, ImageFilter

SCAN_DPI = 150
JPEG_QUALITY = 72


def _scanned_image(page: fitz.Page, rng: random.Random) -> bytes:
    pixmap = page.get_pixmap(dpi=SCAN_DPI, colorspace=fitz.csGRAY, alpha=False)
    image = Image.frombytes("L", (pixmap.width, pixmap.height), pixmap.samples)
    angle = rng.choice((-1, 1)) * rng.uniform(0.35, 1.1)
    image = image.rotate(angle, resample=Image.Resampling.BICUBIC, expand=False, fillcolor=255)
    image = image.filter(ImageFilter.GaussianBlur(radius=0.45))
    noise_rng = np.random.default_rng(rng.randrange(2**32))
    pixels = np.asarray(image, dtype=np.int16)
    pixels = pixels + noise_rng.normal(0.0, 7.0, pixels.shape).round().astype(np.int16)
    tint = int(rng.uniform(4, 14))
    pixels = np.clip(pixels - tint, 0, 255).astype(np.uint8)
    out = io.BytesIO()
    Image.fromarray(pixels, mode="L").save(out, format="JPEG", quality=JPEG_QUALITY, optimize=False)
    return out.getvalue()


def apply_scans(pdf_bytes: bytes, scanned_pages: list[int], seed: int) -> bytes:
    """Return a new PDF where the 1-based pages in scanned_pages are image-only scans."""
    if not scanned_pages:
        return pdf_bytes
    rng = random.Random(seed)
    source = fitz.open(stream=pdf_bytes, filetype="pdf")
    output = fitz.open()
    for index, page in enumerate(source):
        if index + 1 in scanned_pages:
            image = _scanned_image(page, rng)
            new_page = output.new_page(width=page.rect.width, height=page.rect.height)
            new_page.insert_image(new_page.rect, stream=image)
        else:
            output.insert_pdf(source, from_page=index, to_page=index)
    output.set_metadata({
        "title": source.metadata.get("title", ""),
        "author": "synthetic-lab-report-generator",
        "creator": "synthetic-lab-report-generator",
        "producer": "synthetic-lab-report-generator",
        "subject": source.metadata.get("subject", ""),
        "creationDate": "",
        "modDate": "",
    })
    data = output.tobytes(garbage=3, deflate=True, no_new_id=True)
    output.close()
    source.close()
    return data
