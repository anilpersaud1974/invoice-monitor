from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import MagicMock

import pyodbc
import pytest

from invoice_monitor.repository import (
    InvoiceCaseRow,
    WorkerStateRow,
    delete_case,
    get_case_by_conversation_id,
    get_open_invoice_cases,
    get_worker_state,
    mark_completed_success,
    mark_failed,
    mark_started,
    update_case_status,
    update_invoice_classification,
    upsert_candidate_case,
)


@pytest.fixture
def mock_cursor() -> MagicMock:
    return MagicMock(spec=pyodbc.Cursor)


class TestGetWorkerState:
    def test_returns_row_when_exists(self, mock_cursor: MagicMock) -> None:
        now = datetime.now(timezone.utc)
        mock_cursor.fetchone.return_value = ("worker1", now, now, now, None)
        result = get_worker_state(mock_cursor, "worker1")
        assert isinstance(result, WorkerStateRow)
        assert result.worker_name == "worker1"
        assert result.last_successful_run_at == now
        assert result.last_started_at == now
        assert result.last_completed_at == now
        assert result.last_error is None

    def test_returns_none_when_missing(self, mock_cursor: MagicMock) -> None:
        mock_cursor.fetchone.return_value = None
        result = get_worker_state(mock_cursor, "nonexistent")
        assert result is None

    def test_calls_correct_query(self, mock_cursor: MagicMock) -> None:
        mock_cursor.fetchone.return_value = None
        get_worker_state(mock_cursor, "test-worker")
        expected_sql = (
            "SELECT WorkerName, LastSuccessfulRunAt, LastStartedAt, "
            "LastCompletedAt, LastError "
            "FROM dbo.WorkerState WHERE WorkerName = ?"
        )
        mock_cursor.execute.assert_called_once_with(expected_sql, "test-worker")


class TestMarkStarted:
    def test_executes_merge(self, mock_cursor: MagicMock) -> None:
        now = datetime.now(timezone.utc)
        mark_started(mock_cursor, "worker1", now)
        mock_cursor.execute.assert_called_once()
        args = mock_cursor.execute.call_args[0]
        assert "MERGE dbo.WorkerState" in args[0]
        assert args[1] == "worker1"
        assert args[2] == now


class TestMarkCompletedSuccess:
    def test_updates_row(self, mock_cursor: MagicMock) -> None:
        now = datetime.now(timezone.utc)
        mark_completed_success(mock_cursor, "worker1", now, now)
        expected_sql = (
            "UPDATE dbo.WorkerState "
            "SET LastSuccessfulRunAt = ?, LastCompletedAt = ?, LastError = NULL "
            "WHERE WorkerName = ?"
        )
        mock_cursor.execute.assert_called_once_with(expected_sql, now, now, "worker1")


class TestMarkFailed:
    def test_sets_error(self, mock_cursor: MagicMock) -> None:
        mark_failed(mock_cursor, "worker1", "something went wrong")
        mock_cursor.execute.assert_called_once()
        args = mock_cursor.execute.call_args[0]
        assert "LastError" in args[0]
        assert args[1] == "something went wrong"
        assert args[2] == "worker1"


class TestUpsertCandidateCase:
    def test_executes_merge(self, mock_cursor: MagicMock) -> None:
        now = datetime.now(timezone.utc)
        upsert_candidate_case(
            mock_cursor,
            conversation_id="conv-1",
            message_id="msg-1",
            subject="Invoice attached",
            received_at=now,
            sender_address="user@company.com",
        )
        mock_cursor.execute.assert_called_once()
        sql = mock_cursor.execute.call_args[0][0]
        assert "MERGE dbo.InvoiceCases" in sql

    def test_idempotent_same_args(self, mock_cursor: MagicMock) -> None:
        now = datetime.now(timezone.utc)
        upsert_candidate_case(
            mock_cursor,
            conversation_id="conv-1",
            message_id="msg-1",
            subject="Invoice",
            received_at=now,
            sender_address="user@company.com",
        )
        upsert_candidate_case(
            mock_cursor,
            conversation_id="conv-1",
            message_id="msg-1",
            subject="Invoice",
            received_at=now,
            sender_address="user@company.com",
        )
        assert mock_cursor.execute.call_count == 2

    def test_passes_conv_id_as_first_param(self, mock_cursor: MagicMock) -> None:
        now = datetime.now(timezone.utc)
        upsert_candidate_case(
            mock_cursor,
            conversation_id="conv-1",
            message_id="msg-1",
            subject="Invoice attached",
            received_at=now,
            sender_address="user@company.com",
        )
        params = mock_cursor.execute.call_args[0][1:]
        assert params[0] == "conv-1"


class TestUpdateInvoiceClassification:
    def test_updates_has_invoice_and_json(self, mock_cursor: MagicMock) -> None:
        now = datetime.now(timezone.utc)
        update_invoice_classification(
            mock_cursor,
            conversation_id="conv-1",
            has_invoice=True,
            classification_json='{"is_invoice": true}',
            checked_at=now,
        )
        mock_cursor.execute.assert_called_once()
        sql = mock_cursor.execute.call_args[0][0]
        assert "UPDATE dbo.InvoiceCases" in sql
        assert "HasInvoice" in sql
        assert "InvoiceClassificationJson" in sql
        assert "LastCheckedAt" in sql
        assert "Status" not in sql
        assert "SentToAddress" not in sql
        assert "SentAt" not in sql

    def test_passes_params_in_order(self, mock_cursor: MagicMock) -> None:
        now = datetime.now(timezone.utc)
        update_invoice_classification(
            mock_cursor,
            conversation_id="conv-2",
            has_invoice=False,
            classification_json=None,
            checked_at=now,
        )
        params = mock_cursor.execute.call_args[0][1:]
        assert params[0] == 0  # has_invoice = False
        assert params[1] is None
        assert params[2] == now
        assert params[3] == "conv-2"

    def test_idempotent(self, mock_cursor: MagicMock) -> None:
        now = datetime.now(timezone.utc)
        update_invoice_classification(
            mock_cursor, "conv-1", True, '{"x": 1}', now,
        )
        update_invoice_classification(
            mock_cursor, "conv-1", True, '{"x": 1}', now,
        )
        assert mock_cursor.execute.call_count == 2


class TestGetOpenInvoiceCases:
    def test_returns_rows(self, mock_cursor: MagicMock) -> None:
        now = datetime.now(timezone.utc)
        mock_cursor.fetchall.return_value = [
            ("conv-1", "msg-1", "Invoice", now, "user@company.com",
             "Pending", now, None, None, True, '{"is_invoice": true}', now),
            ("conv-2", "msg-2", "Bill", now, "user@company.com",
             "New", now, None, None, True, None, None),
        ]
        results = get_open_invoice_cases(mock_cursor)
        assert len(results) == 2
        assert isinstance(results[0], InvoiceCaseRow)
        assert results[0].conversation_id == "conv-1"
        assert results[0].status == "Pending"
        assert results[0].has_invoice is True
        assert results[1].conversation_id == "conv-2"
        assert results[1].status == "New"

    def test_empty_result(self, mock_cursor: MagicMock) -> None:
        mock_cursor.fetchall.return_value = []
        results = get_open_invoice_cases(mock_cursor)
        assert results == []

    def test_uses_correct_filter(self, mock_cursor: MagicMock) -> None:
        mock_cursor.fetchall.return_value = []
        get_open_invoice_cases(mock_cursor)
        sql = mock_cursor.execute.call_args[0][0]
        assert "HasInvoice = 1" in sql
        assert "Status IN" in sql
        assert "'New'" in sql
        assert "'Pending'" in sql
        assert "'Overdue'" in sql


class TestGetCaseByConversationId:
    def test_returns_row_when_exists(self, mock_cursor: MagicMock) -> None:
        now = datetime.now(timezone.utc)
        mock_cursor.fetchone.return_value = (
            "conv-1", "msg-1", "Subject", now, "user@company.com",
            "New", now, None, None, True, '{}', now,
        )
        result = get_case_by_conversation_id(mock_cursor, "conv-1")
        assert isinstance(result, InvoiceCaseRow)
        assert result.conversation_id == "conv-1"
        assert result.status == "New"

    def test_returns_none_when_missing(self, mock_cursor: MagicMock) -> None:
        mock_cursor.fetchone.return_value = None
        result = get_case_by_conversation_id(mock_cursor, "nonexistent")
        assert result is None

    def test_calls_correct_query(self, mock_cursor: MagicMock) -> None:
        mock_cursor.fetchone.return_value = None
        get_case_by_conversation_id(mock_cursor, "conv-1")
        sql = mock_cursor.execute.call_args[0][0]
        assert "WHERE ConversationId = ?" in sql
        assert "FROM dbo.InvoiceCases" in sql


class TestDeleteCase:
    def test_deletes_by_conversation_id(self, mock_cursor: MagicMock) -> None:
        delete_case(mock_cursor, "conv-1")
        mock_cursor.execute.assert_called_once_with(
            "DELETE FROM dbo.InvoiceCases WHERE ConversationId = ?",
            "conv-1",
        )


class TestUpdateCaseStatus:
    def test_sets_status(self, mock_cursor: MagicMock) -> None:
        update_case_status(mock_cursor, "conv-1", "Sent",
                           sent_to_address="ext@vendor.com",
                           sent_at=datetime.now(timezone.utc))
        mock_cursor.execute.assert_called_once()
        sql = mock_cursor.execute.call_args[0][0]
        assert "UPDATE dbo.InvoiceCases" in sql
        assert "Status = ?" in sql
        assert "SentToAddress = ?" in sql
        assert "SentAt = ?" in sql
        assert "StatusUpdatedAt" in sql

    def test_pending_without_sent_fields(self, mock_cursor: MagicMock) -> None:
        update_case_status(mock_cursor, "conv-1", "Pending")
        params = mock_cursor.execute.call_args[0][1:]
        assert params[0] == "Pending"
        assert params[1] is None
        assert params[2] is None
        assert params[3] == "conv-1"
