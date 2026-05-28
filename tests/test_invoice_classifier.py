from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from invoice_monitor.invoice_classifier import classify_invoice


@pytest.fixture
def config() -> MagicMock:
    cfg = MagicMock()
    cfg.local_llm_endpoint = "http://localhost:11434/api/chat"
    cfg.local_llm_model = "qwen2.5:7b"
    cfg.local_llm_timeout_seconds = 120
    return cfg


class TestClassifyInvoice:
    @patch("invoice_monitor.invoice_classifier.requests.post")
    def test_valid_invoice_response(
        self, mock_post: MagicMock, config: MagicMock
    ) -> None:
        mock_post.return_value.json.return_value = {
            "message": {
                "content": (
                    '{"is_invoice": true, "confidence": 92, '
                    '"reason": "Contains invoice number and total.", '
                    '"signals": ["invoice number", "total"]}'
                )
            }
        }
        mock_post.return_value.raise_for_status = MagicMock()

        result = classify_invoice(
            "inv-123.pdf", "Invoice total $100", config,
        )
        assert result["is_invoice"] is True
        assert result["confidence"] == 92

    @patch("invoice_monitor.invoice_classifier.requests.post")
    def test_valid_non_invoice_response(
        self, mock_post: MagicMock, config: MagicMock
    ) -> None:
        mock_post.return_value.json.return_value = {
            "message": {
                "content": (
                    '{"is_invoice": false, "confidence": 85, '
                    '"reason": "This is a contract.", '
                    '"signals": ["agreement"]}'
                )
            }
        }
        mock_post.return_value.raise_for_status = MagicMock()

        result = classify_invoice(
            "contract.pdf", "Agreement terms", config,
        )
        assert result["is_invoice"] is False
        assert result["confidence"] == 85

    @patch("invoice_monitor.invoice_classifier.requests.post")
    def test_missing_fields_returns_defaults(
        self, mock_post: MagicMock, config: MagicMock
    ) -> None:
        mock_post.return_value.json.return_value = {
            "message": {"content": "{}"}
        }
        mock_post.return_value.raise_for_status = MagicMock()

        result = classify_invoice("doc.pdf", "", config)
        assert result["is_invoice"] is False
        assert result["confidence"] == 0
        assert result["signals"] == []

    @patch("invoice_monitor.invoice_classifier.requests.post")
    def test_preamble_text_before_json(
        self, mock_post: MagicMock, config: MagicMock
    ) -> None:
        mock_post.return_value.json.return_value = {
            "message": {
                "content": (
                    "Based on the extracted text, here is the response:\n"
                    '{"is_invoice": true, "confidence": 85, '
                    '"reason": "Valid invoice.", '
                    '"signals": ["total"]}'
                )
            }
        }
        mock_post.return_value.raise_for_status = MagicMock()

        result = classify_invoice("inv.pdf", "total $100", config)
        assert result["is_invoice"] is True
        assert result["confidence"] == 85

    @patch("invoice_monitor.invoice_classifier.requests.post")
    def test_trailing_commas_in_json(
        self, mock_post: MagicMock, config: MagicMock
    ) -> None:
        mock_post.return_value.json.return_value = {
            "message": {
                "content": (
                    '{"is_invoice": true, "confidence": 90, '
                    '"reason": "Trailing comma test.", '
                    '"signals": ["invoice"], }'
                )
            }
        }
        mock_post.return_value.raise_for_status = MagicMock()

        result = classify_invoice("inv.pdf", "text", config)
        assert result["is_invoice"] is True
        assert result["confidence"] == 90

    @patch("invoice_monitor.invoice_classifier.requests.post")
    def test_confidence_clamped_at_100(
        self, mock_post: MagicMock, config: MagicMock
    ) -> None:
        mock_post.return_value.json.return_value = {
            "message": {"content": '{"is_invoice": true, "confidence": 999}'}
        }
        mock_post.return_value.raise_for_status = MagicMock()

        result = classify_invoice("doc.pdf", "text", config)
        assert result["confidence"] == 100

    @patch("invoice_monitor.invoice_classifier.requests.post")
    def test_empty_text_still_sends_request(
        self, mock_post: MagicMock, config: MagicMock
    ) -> None:
        mock_post.return_value.json.return_value = {
            "message": {
                "content": (
                    '{"is_invoice": false, "confidence": 10, '
                    '"reason": "No text extracted."}'
                )
            }
        }
        mock_post.return_value.raise_for_status = MagicMock()

        result = classify_invoice("empty.pdf", "", config)
        assert result["is_invoice"] is False

    @patch("invoice_monitor.invoice_classifier.requests.post")
    def test_strips_markdown_fences(
        self, mock_post: MagicMock, config: MagicMock
    ) -> None:
        mock_post.return_value.json.return_value = {
            "message": {
                "content": (
                    "```json\n"
                    '{"is_invoice": true, "confidence": 88, '
                    '"reason": "Seems like invoice.", '
                    '"signals": ["invoice"]}\n'
                    "```"
                )
            }
        }
        mock_post.return_value.raise_for_status = MagicMock()

        result = classify_invoice("doc.pdf", "total $50", config)
        assert result["is_invoice"] is True
        assert result["confidence"] == 88

    @patch("invoice_monitor.invoice_classifier.requests.post")
    def test_http_error_fail_fast(
        self, mock_post: MagicMock, config: MagicMock
    ) -> None:
        from requests.exceptions import HTTPError

        mock_response = MagicMock()
        mock_response.raise_for_status.side_effect = HTTPError("500 Server Error")
        mock_post.return_value = mock_response

        with pytest.raises(HTTPError):
            classify_invoice("doc.pdf", "text", config)
