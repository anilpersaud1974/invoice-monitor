from __future__ import annotations

import io
from enum import Enum

import fitz
import pytesseract
from PIL import Image


class ExtractionSource(str, Enum):
    NATIVE_TEXT = "native_text"
    OCR_IMAGE = "ocr_image"
    OCR_VECTOR = "ocr_vector_flattened"
    FAILED = "failed"


def extract_pdf_text(
    pdf_bytes: bytes, max_pages: int, max_chars: int
) -> tuple[str, str]:
    doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    parts: list[str] = []
    sources: list[str] = []
    total = 0
    for page_num in range(min(len(doc), max_pages)):
        page = doc[page_num]
        text, source = _extract_page(page)
        sources.append(source)
        remaining = max_chars - total
        if remaining <= 0:
            break
        parts.append(text[:remaining])
        total += len(parts[-1])
    doc.close()

    if not parts:
        return "", ExtractionSource.FAILED.value

    overall = _best_source(sources)
    return "".join(parts), overall


def _extract_page(page: fitz.Page) -> tuple[str, str]:
    text = page.get_text().strip()
    if text:
        return text, ExtractionSource.NATIVE_TEXT.value

    images = page.get_images()
    if images:
        ocr_text = _ocr_page(page)
        return ocr_text, ExtractionSource.OCR_IMAGE.value

    drawings = page.get_drawings()
    if drawings:
        ocr_text = _ocr_page(page)
        return ocr_text, ExtractionSource.OCR_VECTOR.value

    return "", ExtractionSource.FAILED.value


def _ocr_page(page: fitz.Page, dpi: int = 300) -> str:
    pix = page.get_pixmap(dpi=dpi)
    img_data = pix.tobytes("png")
    img = Image.open(io.BytesIO(img_data))
    result: str = pytesseract.image_to_string(img).strip()
    return result


def _best_source(sources: list[str]) -> str:
    if any(s == ExtractionSource.NATIVE_TEXT.value for s in sources):
        return ExtractionSource.NATIVE_TEXT.value
    if ExtractionSource.OCR_IMAGE.value in sources:
        return ExtractionSource.OCR_IMAGE.value
    if ExtractionSource.OCR_VECTOR.value in sources:
        return ExtractionSource.OCR_VECTOR.value
    return ExtractionSource.FAILED.value
