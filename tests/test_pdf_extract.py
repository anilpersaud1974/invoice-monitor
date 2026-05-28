from __future__ import annotations

import io
from unittest.mock import MagicMock, patch

import fitz
from PIL import Image

from invoice_monitor.pdf_extract import ExtractionSource, extract_pdf_text


def _make_pdf(text: str) -> bytes:
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((50, 50), text)
    result: bytes = doc.tobytes()
    doc.close()
    return result


def _make_multi_page_pdf(pages: list[str]) -> bytes:
    doc = fitz.open()
    for text in pages:
        page = doc.new_page()
        page.insert_text((50, 50), text)
    result: bytes = doc.tobytes()
    doc.close()
    return result


class TestExtractPdfText:
    def test_extracts_text(self) -> None:
        pdf_bytes = _make_pdf("Hello World Invoice")
        text, source = extract_pdf_text(pdf_bytes, max_pages=3, max_chars=12000)
        assert "Invoice" in text
        assert "Hello World" in text
        assert source == ExtractionSource.NATIVE_TEXT.value

    def test_max_pages_respected(self) -> None:
        pdf_bytes = _make_multi_page_pdf(["Page ONE", "Page TWO", "Page THREE"])
        text, source = extract_pdf_text(pdf_bytes, max_pages=2, max_chars=12000)
        assert "Page ONE" in text
        assert "Page TWO" in text
        assert "Page THREE" not in text
        assert source == ExtractionSource.NATIVE_TEXT.value

    def test_max_chars_respected(self) -> None:
        pdf_bytes = _make_pdf("A" * 5000)
        text, _ = extract_pdf_text(pdf_bytes, max_pages=3, max_chars=100)
        assert len(text) <= 100

    def test_empty_pdf_returns_empty(self) -> None:
        doc = fitz.open()
        doc.new_page()
        pdf_bytes = doc.tobytes()
        doc.close()
        text, source = extract_pdf_text(pdf_bytes, max_pages=3, max_chars=12000)
        assert text == ""
        assert source == ExtractionSource.FAILED.value

    def test_max_chars_zero_returns_empty(self) -> None:
        pdf_bytes = _make_pdf("Some text")
        text, source = extract_pdf_text(pdf_bytes, max_pages=3, max_chars=0)
        assert text == ""
        assert source == ExtractionSource.FAILED.value

    def test_max_pages_zero_returns_empty(self) -> None:
        pdf_bytes = _make_pdf("Some text")
        text, source = extract_pdf_text(pdf_bytes, max_pages=0, max_chars=12000)
        assert text == ""
        assert source == ExtractionSource.FAILED.value

    def test_truncates_at_page_boundary(self) -> None:
        pdf_bytes = _make_multi_page_pdf(["Page1 text", "Page2 longer text here"])
        text, _ = extract_pdf_text(pdf_bytes, max_pages=2, max_chars=10)
        assert len(text) <= 10

    def test_native_text_source(self) -> None:
        pdf_bytes = _make_pdf("Some readable text")
        _, source = extract_pdf_text(pdf_bytes, max_pages=3, max_chars=12000)
        assert source == ExtractionSource.NATIVE_TEXT.value

    @patch("invoice_monitor.pdf_extract.pytesseract.image_to_string")
    def test_ocr_fallback_for_image_pages(self, mock_ocr: MagicMock) -> None:
        mock_ocr.return_value = "OCR extracted text"
        doc = fitz.open()
        page = doc.new_page()
        img = Image.new("RGB", (100, 30), (255, 255, 255))
        img_bytes = io.BytesIO()
        img.save(img_bytes, format="PNG")
        page.insert_image(page.rect, stream=img_bytes.getvalue())
        pdf_bytes = doc.tobytes()
        doc.close()

        text, source = extract_pdf_text(pdf_bytes, max_pages=3, max_chars=12000)

        assert "OCR extracted text" in text
        assert source == ExtractionSource.OCR_IMAGE.value

    @patch("invoice_monitor.pdf_extract.pytesseract.image_to_string")
    def test_ocr_fallback_for_vector_pages(self, mock_ocr: MagicMock) -> None:
        mock_ocr.return_value = "Vector OCR text"
        doc = fitz.open()
        page = doc.new_page()
        # Insert a vector drawing (a rectangle)
        page.draw_rect(page.rect, color=(0, 0, 0), width=1)
        pdf_bytes = doc.tobytes()
        doc.close()

        text, source = extract_pdf_text(pdf_bytes, max_pages=3, max_chars=12000)

        assert "Vector OCR text" in text
        assert source == ExtractionSource.OCR_VECTOR.value
