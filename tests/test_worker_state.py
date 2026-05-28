from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any
from unittest.mock import MagicMock, patch

import pyodbc
import pytest

from invoice_monitor.worker_state import execute_cycle


@pytest.fixture
def config() -> MagicMock:
    cfg = MagicMock()
    cfg.worker_name = "test-worker"
    cfg.scan_overlap_minutes = 10
    cfg.get_initial_backfill_start.return_value = datetime(
        2026, 5, 20, 4, 0, 0, tzinfo=timezone.utc
    )
    cfg.graph_shared_mailbox = "invoices@test.com"
    cfg.parsed_internal_domains = ["company.com"]
    cfg.pdf_max_pages = 3
    cfg.pdf_max_chars = 12000
    cfg.invoice_confidence_threshold = 70
    cfg.local_llm_endpoint = "http://localhost:11434/api/chat"
    cfg.local_llm_model = "qwen2.5:7b"
    cfg.local_llm_timeout_seconds = 120
    cfg.overdue_threshold_hours = 24
    return cfg


@pytest.fixture
def mock_conn() -> MagicMock:
    conn = MagicMock(spec=pyodbc.Connection)
    cursor = MagicMock(spec=pyodbc.Cursor)
    conn.cursor.return_value = cursor
    return conn


@pytest.fixture
def mock_graph_client() -> MagicMock:
    return MagicMock()


def _make_msg(
    msg_id: str,
    sender: str,
    conversation_id: str | None = None,
    has_attachments: bool = True,
) -> dict[str, Any]:
    return {
        "id": msg_id,
        "conversationId": conversation_id or f"conv-{msg_id}",
        "subject": f"Subject {msg_id}",
        "receivedDateTime": "2026-05-20T12:00:00Z",
        "sentDateTime": "2026-05-20T12:00:00Z",
        "from": {"emailAddress": {"address": sender}},
        "toRecipients": [{"emailAddress": {"address": f"to-{sender}"}}],
        "ccRecipients": [],
        "hasAttachments": has_attachments,
        "internetMessageId": f"msg-{msg_id}@host",
    }


class TestExecuteCycle:
    @patch("invoice_monitor.worker_state.is_internal_sender")
    @patch("invoice_monitor.worker_state.has_pdf_attachments")
    @patch("invoice_monitor.worker_state.extract_pdf_text")
    @patch("invoice_monitor.worker_state.weighted_invoice_heuristic")
    @patch("invoice_monitor.worker_state.classify_invoice")
    @patch("invoice_monitor.worker_state.update_invoice_classification")
    def test_scans_inbox_and_filters(
        self,
        mock_update_class: MagicMock,
        mock_classify: MagicMock,
        mock_heuristic: MagicMock,
        mock_extract: MagicMock,
        mock_has_pdf: MagicMock,
        mock_is_internal: MagicMock,
        config: MagicMock,
        mock_conn: MagicMock,
        mock_graph_client: MagicMock,
    ) -> None:
        mock_conn.cursor().fetchone.return_value = None
        mock_graph_client.scan_mailbox.return_value = [
            _make_msg("1", "user@company.com"),
            _make_msg("2", "user@external.com"),
        ]
        mock_is_internal.side_effect = (
            lambda f, _: f is not None
            and f["emailAddress"]["address"].endswith("@company.com")
        )
        mock_has_pdf.return_value = True
        mock_graph_client.get_attachment_metadata.return_value = [
            {"id": "att1", "contentType": "application/pdf", "isInline": False}
        ]
        mock_graph_client.download_attachment.return_value = b"pdf bytes"
        mock_extract.return_value = ("invoice text", "native_text")
        mock_heuristic.return_value = {
            "score": 30, "classification": "probable_invoice", "matched_signals": [],
        }
        mock_classify.return_value = {
            "is_invoice": True,
            "confidence": 85,
            "reason": "Looks like invoice",
            "signals": ["invoice"],
        }

        now = datetime.now(timezone.utc)
        with patch("invoice_monitor.worker_state.datetime") as mock_dt:
            mock_dt.now.return_value = now
            mock_dt.timezone = timezone
            mock_dt.timedelta = timedelta
            with patch(
                "invoice_monitor.worker_state.recipient_includes_address",
                return_value=True,
            ):
                with patch(
                    "invoice_monitor.worker_state.get_case_by_conversation_id",
                    return_value=None,
                ):
                    execute_cycle(config, mock_conn, mock_graph_client)

        mock_graph_client.scan_mailbox.assert_called_once()
        mock_graph_client.download_attachment.assert_called_once()
        mock_extract.assert_called_once()
        mock_classify.assert_called_once()
        mock_update_class.assert_called_once()

    @patch("invoice_monitor.worker_state.is_internal_sender")
    @patch("invoice_monitor.worker_state.has_pdf_attachments")
    @patch("invoice_monitor.worker_state.extract_pdf_text")
    @patch("invoice_monitor.worker_state.weighted_invoice_heuristic")
    @patch("invoice_monitor.worker_state.classify_invoice")
    @patch("invoice_monitor.worker_state.update_invoice_classification")
    def test_no_internal_candidates_skips_classification(
        self,
        mock_update_class: MagicMock,
        mock_classify: MagicMock,
        mock_heuristic: MagicMock,
        mock_extract: MagicMock,
        mock_has_pdf: MagicMock,
        mock_is_internal: MagicMock,
        config: MagicMock,
        mock_conn: MagicMock,
        mock_graph_client: MagicMock,
    ) -> None:
        mock_conn.cursor().fetchone.return_value = None
        mock_graph_client.scan_mailbox.return_value = []
        mock_is_internal.return_value = False

        now = datetime.now(timezone.utc)
        with patch("invoice_monitor.worker_state.datetime") as mock_dt:
            mock_dt.now.return_value = now
            mock_dt.timezone = timezone
            mock_dt.timedelta = timedelta
            with patch(
                "invoice_monitor.worker_state.recipient_includes_address",
                return_value=True,
            ):
                with patch(
                    "invoice_monitor.worker_state.get_case_by_conversation_id",
                    return_value=None,
                ):
                    execute_cycle(config, mock_conn, mock_graph_client)

        mock_classify.assert_not_called()
        mock_update_class.assert_not_called()
        mock_extract.assert_not_called()

    @patch("invoice_monitor.worker_state.is_internal_sender")
    @patch("invoice_monitor.worker_state.has_pdf_attachments")
    @patch("invoice_monitor.worker_state.extract_pdf_text")
    @patch("invoice_monitor.worker_state.weighted_invoice_heuristic")
    @patch("invoice_monitor.worker_state.classify_invoice")
    @patch("invoice_monitor.worker_state.update_invoice_classification")
    def test_marks_started_and_completed(
        self,
        mock_update_class: MagicMock,
        mock_classify: MagicMock,
        mock_heuristic: MagicMock,
        mock_extract: MagicMock,
        mock_has_pdf: MagicMock,
        mock_is_internal: MagicMock,
        config: MagicMock,
        mock_conn: MagicMock,
        mock_graph_client: MagicMock,
    ) -> None:
        mock_conn.cursor().fetchone.return_value = None
        mock_graph_client.scan_mailbox.return_value = []
        mock_is_internal.return_value = False

        now = datetime.now(timezone.utc)
        with patch("invoice_monitor.worker_state.datetime") as mock_dt:
            mock_dt.now.return_value = now
            mock_dt.timezone = timezone
            mock_dt.timedelta = timedelta
            with patch(
                "invoice_monitor.worker_state.recipient_includes_address",
                return_value=True,
            ):
                with patch(
                    "invoice_monitor.worker_state.get_case_by_conversation_id",
                    return_value=None,
                ):
                    execute_cycle(config, mock_conn, mock_graph_client)

        execute_calls = [
            str(c) for c in mock_conn.cursor().execute.call_args_list
        ]
        merge_calls = [c for c in execute_calls if "MERGE dbo.WorkerState" in c]
        update_calls = [
            c for c in execute_calls
            if "UPDATE dbo.WorkerState" in c and "LastSuccessfulRunAt" in c
        ]
        assert len(merge_calls) == 1
        assert len(update_calls) == 1

    @patch("invoice_monitor.worker_state.is_internal_sender")
    @patch("invoice_monitor.worker_state.has_pdf_attachments")
    @patch("invoice_monitor.worker_state.extract_pdf_text")
    @patch("invoice_monitor.worker_state.weighted_invoice_heuristic")
    @patch("invoice_monitor.worker_state.classify_invoice")
    @patch("invoice_monitor.worker_state.update_invoice_classification")
    def test_upserts_and_classifies(
        self,
        mock_update_class: MagicMock,
        mock_classify: MagicMock,
        mock_heuristic: MagicMock,
        mock_extract: MagicMock,
        mock_has_pdf: MagicMock,
        mock_is_internal: MagicMock,
        config: MagicMock,
        mock_conn: MagicMock,
        mock_graph_client: MagicMock,
    ) -> None:
        mock_conn.cursor().fetchone.return_value = None
        mock_graph_client.scan_mailbox.return_value = [
            _make_msg("1", "user@company.com"),
        ]
        mock_is_internal.return_value = True
        mock_has_pdf.return_value = True
        mock_graph_client.get_attachment_metadata.return_value = [
            {"id": "att1", "contentType": "application/pdf", "isInline": False}
        ]
        mock_graph_client.download_attachment.return_value = b"pdf content"
        mock_extract.return_value = ("invoice text", "native_text")
        mock_heuristic.return_value = {
            "score": 30, "classification": "probable_invoice", "matched_signals": [],
        }
        mock_classify.return_value = {
            "is_invoice": True,
            "confidence": 85,
            "reason": "Invoice detected",
            "signals": ["invoice"],
        }

        now = datetime.now(timezone.utc)
        with patch("invoice_monitor.worker_state.datetime") as mock_dt:
            mock_dt.now.return_value = now
            mock_dt.timezone = timezone
            mock_dt.timedelta = timedelta
            with patch(
                "invoice_monitor.worker_state.recipient_includes_address",
                return_value=True,
            ):
                with patch(
                    "invoice_monitor.worker_state.get_case_by_conversation_id",
                    return_value=None,
                ):
                    execute_cycle(config, mock_conn, mock_graph_client)

        execute_calls = [
            str(c) for c in mock_conn.cursor().execute.call_args_list
        ]
        merge_calls = [c for c in execute_calls if "MERGE dbo.InvoiceCases" in c]
        assert len(merge_calls) == 1
        mock_update_class.assert_called_once()
        args = mock_update_class.call_args[0]
        assert args[1] == "conv-1"
        assert args[2] is True  # has_invoice

    @patch("invoice_monitor.worker_state.is_internal_sender")
    @patch("invoice_monitor.worker_state.has_pdf_attachments")
    @patch("invoice_monitor.worker_state.extract_pdf_text")
    @patch("invoice_monitor.worker_state.weighted_invoice_heuristic")
    @patch("invoice_monitor.worker_state.classify_invoice")
    @patch("invoice_monitor.worker_state.update_invoice_classification")
    def test_multiple_pdfs_one_invoice(
        self,
        mock_update_class: MagicMock,
        mock_classify: MagicMock,
        mock_heuristic: MagicMock,
        mock_extract: MagicMock,
        mock_has_pdf: MagicMock,
        mock_is_internal: MagicMock,
        config: MagicMock,
        mock_conn: MagicMock,
        mock_graph_client: MagicMock,
    ) -> None:
        mock_conn.cursor().fetchone.return_value = None
        mock_graph_client.scan_mailbox.return_value = [
            _make_msg("1", "user@company.com"),
        ]
        mock_is_internal.return_value = True
        mock_has_pdf.return_value = True
        mock_graph_client.get_attachment_metadata.return_value = [
            {"id": "att1", "name": "doc1.pdf",
             "contentType": "application/pdf", "isInline": False},
            {"id": "att2", "name": "doc2.pdf",
             "contentType": "application/pdf", "isInline": False},
        ]
        mock_graph_client.download_attachment.return_value = b"pdf content"
        mock_extract.return_value = ("text", "native_text")
        mock_heuristic.return_value = {
            "score": 0, "classification": "probable_invoice", "matched_signals": [],
        }
        mock_classify.side_effect = [
            {"is_invoice": False, "confidence": 10,
             "reason": "Not invoice", "signals": []},
            {"is_invoice": True, "confidence": 95,
             "reason": "Invoice detected", "signals": ["total"]},
        ]

        now = datetime.now(timezone.utc)
        with patch("invoice_monitor.worker_state.datetime") as mock_dt:
            mock_dt.now.return_value = now
            mock_dt.timezone = timezone
            mock_dt.timedelta = timedelta
            with patch(
                "invoice_monitor.worker_state.recipient_includes_address",
                return_value=True,
            ):
                with patch(
                    "invoice_monitor.worker_state.get_case_by_conversation_id",
                    return_value=None,
                ):
                    execute_cycle(config, mock_conn, mock_graph_client)

        assert mock_graph_client.download_attachment.call_count == 2
        assert mock_classify.call_count == 2
        mock_update_class.assert_called_once()
        args = mock_update_class.call_args[0]
        assert args[1] == "conv-1"
        assert args[2] is True  # best result was True

    @patch("invoice_monitor.worker_state.is_internal_sender")
    @patch("invoice_monitor.worker_state.has_pdf_attachments")
    @patch("invoice_monitor.worker_state.extract_pdf_text")
    @patch("invoice_monitor.worker_state.weighted_invoice_heuristic")
    @patch("invoice_monitor.worker_state.classify_invoice")
    @patch("invoice_monitor.worker_state.update_invoice_classification")
    def test_low_confidence_below_threshold(
        self,
        mock_update_class: MagicMock,
        mock_classify: MagicMock,
        mock_heuristic: MagicMock,
        mock_extract: MagicMock,
        mock_has_pdf: MagicMock,
        mock_is_internal: MagicMock,
        config: MagicMock,
        mock_conn: MagicMock,
        mock_graph_client: MagicMock,
    ) -> None:
        mock_conn.cursor().fetchone.return_value = None
        mock_graph_client.scan_mailbox.return_value = [
            _make_msg("1", "user@company.com"),
        ]
        mock_is_internal.return_value = True
        mock_has_pdf.return_value = True
        mock_graph_client.get_attachment_metadata.return_value = [
            {"id": "att1", "name": "doc.pdf",
             "contentType": "application/pdf", "isInline": False},
        ]
        mock_graph_client.download_attachment.return_value = b"pdf"
        mock_extract.return_value = ("some text", "native_text")
        mock_heuristic.return_value = {
            "score": 5, "classification": "probable_invoice", "matched_signals": [],
        }
        mock_classify.return_value = {
            "is_invoice": True,
            "confidence": 40,
            "reason": "Maybe",
            "signals": [],
        }

        now = datetime.now(timezone.utc)
        with patch("invoice_monitor.worker_state.datetime") as mock_dt:
            mock_dt.now.return_value = now
            mock_dt.timezone = timezone
            mock_dt.timedelta = timedelta
            with patch(
                "invoice_monitor.worker_state.recipient_includes_address",
                return_value=True,
            ):
                with patch(
                    "invoice_monitor.worker_state.get_case_by_conversation_id",
                    return_value=None,
                ):
                    execute_cycle(config, mock_conn, mock_graph_client)

        mock_update_class.assert_not_called()

    @patch("invoice_monitor.worker_state.is_internal_sender")
    @patch("invoice_monitor.worker_state.has_pdf_attachments")
    @patch("invoice_monitor.worker_state.extract_pdf_text")
    @patch("invoice_monitor.worker_state.weighted_invoice_heuristic")
    @patch("invoice_monitor.worker_state.classify_invoice")
    @patch("invoice_monitor.worker_state.update_invoice_classification")
    def test_heuristic_high_score_skips_llm(
        self,
        mock_update_class: MagicMock,
        mock_classify: MagicMock,
        mock_heuristic: MagicMock,
        mock_extract: MagicMock,
        mock_has_pdf: MagicMock,
        mock_is_internal: MagicMock,
        config: MagicMock,
        mock_conn: MagicMock,
        mock_graph_client: MagicMock,
    ) -> None:
        mock_conn.cursor().fetchone.return_value = None
        mock_graph_client.scan_mailbox.return_value = [
            _make_msg("1", "user@company.com"),
        ]
        mock_is_internal.return_value = True
        mock_has_pdf.return_value = True
        mock_graph_client.get_attachment_metadata.return_value = [
            {"id": "att1", "name": "doc.pdf",
             "contentType": "application/pdf", "isInline": False},
        ]
        mock_graph_client.download_attachment.return_value = b"pdf"
        mock_extract.return_value = ("invoice text", "native_text")
        mock_heuristic.return_value = {
            "score": 75, "classification": "invoice",
            "matched_signals": ["service_invoice_label", "invoice_date_label"],
        }

        now = datetime.now(timezone.utc)
        with patch("invoice_monitor.worker_state.datetime") as mock_dt:
            mock_dt.now.return_value = now
            mock_dt.timezone = timezone
            mock_dt.timedelta = timedelta
            with patch(
                "invoice_monitor.worker_state.recipient_includes_address",
                return_value=True,
            ):
                with patch(
                    "invoice_monitor.worker_state.get_case_by_conversation_id",
                    return_value=None,
                ):
                    execute_cycle(config, mock_conn, mock_graph_client)

        mock_classify.assert_not_called()
        mock_update_class.assert_called_once()
        args = mock_update_class.call_args[0]
        assert args[1] == "conv-1"
        assert args[2] is True  # heuristic said invoice

    @patch("invoice_monitor.worker_state.is_internal_sender")
    @patch("invoice_monitor.worker_state.has_pdf_attachments")
    @patch("invoice_monitor.worker_state.extract_pdf_text")
    @patch("invoice_monitor.worker_state.weighted_invoice_heuristic")
    @patch("invoice_monitor.worker_state.classify_invoice")
    @patch("invoice_monitor.worker_state.update_invoice_classification")
    @patch("invoice_monitor.worker_state.get_open_invoice_cases")
    @patch("invoice_monitor.worker_state.update_case_status")
    @patch("invoice_monitor.worker_state.find_external_recipients_from_message")
    def test_phase2_sent_status_via_completion(
        self,
        mock_find_ext: MagicMock,
        mock_update_case_status: MagicMock,
        mock_get_open: MagicMock,
        mock_update_class: MagicMock,
        mock_classify: MagicMock,
        mock_heuristic: MagicMock,
        mock_extract: MagicMock,
        mock_has_pdf: MagicMock,
        mock_is_internal: MagicMock,
        config: MagicMock,
        mock_conn: MagicMock,
        mock_graph_client: MagicMock,
    ) -> None:
        mock_conn.cursor().fetchone.return_value = None
        mock_graph_client.scan_mailbox.return_value = [
            _make_msg("1", "user@company.com"),
        ]
        mock_is_internal.return_value = True
        mock_has_pdf.return_value = True
        mock_graph_client.get_attachment_metadata.return_value = [
            {"id": "att1", "name": "doc.pdf",
             "contentType": "application/pdf", "isInline": False},
        ]
        mock_graph_client.download_attachment.return_value = b"pdf"
        mock_extract.return_value = ("invoice text", "native_text")
        mock_heuristic.return_value = {
            "score": 75, "classification": "invoice",
            "matched_signals": ["invoice_label"],
        }

        now = datetime(2026, 5, 22, 12, 0, 0, tzinfo=timezone.utc)
        mock_get_open.return_value = [
            MagicMock(
                conversation_id="conv-1",
                received_at=now - timedelta(hours=2),
                spec=[],
            ),
        ]
        mock_graph_client.find_sent_messages_by_conversation_id.return_value = [
            {"id": "sent1", "conversationId": "conv-1",
             "sentDateTime": "2026-05-22T10:00:00Z",
             "from": {"emailAddress": {"address": "invoices@test.com"}},
             "toRecipients": [{"emailAddress": {"address": "ext@vendor.com"}}],
             "ccRecipients": []},
        ]
        mock_find_ext.return_value = ["ext@vendor.com"]

        with patch("invoice_monitor.worker_state.datetime") as mock_dt:
            mock_dt.now.return_value = now
            mock_dt.timezone = timezone
            mock_dt.timedelta = timedelta
            with patch(
                "invoice_monitor.worker_state.recipient_includes_address",
                return_value=True,
            ):
                with patch(
                    "invoice_monitor.worker_state.get_case_by_conversation_id",
                    return_value=MagicMock(status="New"),
                ):
                    execute_cycle(config, mock_conn, mock_graph_client)

        mock_get_open.assert_called_once()
        mock_graph_client.find_sent_messages_by_conversation_id.assert_called_once_with(
            config.graph_shared_mailbox, "conv-1"
        )
        mock_update_case_status.assert_called_once()
        kwargs = mock_update_case_status.call_args[1] or {}
        assert mock_update_case_status.call_args[0][1] == "conv-1"
        assert mock_update_case_status.call_args[0][2] == "Sent"
        assert kwargs.get("sent_to_address") == "ext@vendor.com"

    @patch("invoice_monitor.worker_state.is_internal_sender")
    @patch("invoice_monitor.worker_state.has_pdf_attachments")
    @patch("invoice_monitor.worker_state.extract_pdf_text")
    @patch("invoice_monitor.worker_state.weighted_invoice_heuristic")
    @patch("invoice_monitor.worker_state.classify_invoice")
    @patch("invoice_monitor.worker_state.update_invoice_classification")
    @patch("invoice_monitor.worker_state.get_open_invoice_cases")
    @patch("invoice_monitor.worker_state.update_case_status")
    @patch("invoice_monitor.worker_state.find_external_recipients_from_message")
    def test_completion_overdue_when_no_sent_message(
        self,
        mock_find_ext: MagicMock,
        mock_update_case_status: MagicMock,
        mock_get_open: MagicMock,
        mock_update_class: MagicMock,
        mock_classify: MagicMock,
        mock_heuristic: MagicMock,
        mock_extract: MagicMock,
        mock_has_pdf: MagicMock,
        mock_is_internal: MagicMock,
        config: MagicMock,
        mock_conn: MagicMock,
        mock_graph_client: MagicMock,
    ) -> None:
        mock_conn.cursor().fetchone.return_value = None
        mock_graph_client.scan_mailbox.return_value = []
        mock_is_internal.return_value = False

        now = datetime(2026, 5, 22, 12, 0, 0, tzinfo=timezone.utc)
        mock_get_open.return_value = [
            MagicMock(
                conversation_id="conv-1",
                received_at=now - timedelta(hours=48),
                spec=[],
            ),
        ]
        mock_graph_client.find_sent_messages_by_conversation_id.return_value = []
        mock_find_ext.return_value = []

        with patch("invoice_monitor.worker_state.datetime") as mock_dt:
            mock_dt.now.return_value = now
            mock_dt.timezone = timezone
            mock_dt.timedelta = timedelta
            with patch(
                "invoice_monitor.worker_state.recipient_includes_address",
                return_value=True,
            ):
                with patch(
                    "invoice_monitor.worker_state.get_case_by_conversation_id",
                    return_value=MagicMock(
                        status="New",
                        received_at=now - timedelta(hours=48),
                    ),
                ):
                    execute_cycle(config, mock_conn, mock_graph_client)

        mock_get_open.assert_called_once()
        mock_graph_client.find_sent_messages_by_conversation_id.assert_called_once_with(
            config.graph_shared_mailbox, "conv-1"
        )
        mock_update_case_status.assert_called_once()
        kwargs = mock_update_case_status.call_args[1] or {}
        assert mock_update_case_status.call_args[0][1] == "conv-1"
        assert mock_update_case_status.call_args[0][2] == "Overdue"
        assert kwargs.get("sent_to_address") is None
