from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

import pyodbc


@dataclass
class WorkerStateRow:
    worker_name: str
    last_successful_run_at: datetime | None
    last_started_at: datetime | None
    last_completed_at: datetime | None
    last_error: str | None


def get_worker_state(cursor: pyodbc.Cursor, worker_name: str) -> WorkerStateRow | None:
    cursor.execute(
        "SELECT WorkerName, LastSuccessfulRunAt, LastStartedAt, "
        "LastCompletedAt, LastError "
        "FROM dbo.WorkerState WHERE WorkerName = ?",
        worker_name,
    )
    row: tuple[Any, ...] | None = cursor.fetchone()
    if row is None:
        return None
    return WorkerStateRow(
        worker_name=row[0],
        last_successful_run_at=row[1],
        last_started_at=row[2],
        last_completed_at=row[3],
        last_error=row[4],
    )


def mark_started(cursor: pyodbc.Cursor, worker_name: str, started_at: datetime) -> None:
    cursor.execute(
        "MERGE dbo.WorkerState AS target "
        "USING (SELECT ? AS WorkerName) AS source "
        "ON target.WorkerName = source.WorkerName "
        "WHEN MATCHED THEN UPDATE SET LastStartedAt = ? "
        "WHEN NOT MATCHED THEN INSERT (WorkerName, LastStartedAt) VALUES (?, ?);",
        worker_name,
        started_at,
        worker_name,
        started_at,
    )


def mark_completed_success(
    cursor: pyodbc.Cursor,
    worker_name: str,
    last_successful_run_at: datetime,
    completed_at: datetime,
) -> None:
    cursor.execute(
        "UPDATE dbo.WorkerState "
        "SET LastSuccessfulRunAt = ?, LastCompletedAt = ?, LastError = NULL "
        "WHERE WorkerName = ?",
        last_successful_run_at,
        completed_at,
        worker_name,
    )


def mark_failed(cursor: pyodbc.Cursor, worker_name: str, error_message: str) -> None:
    cursor.execute(
        "UPDATE dbo.WorkerState SET LastError = ? WHERE WorkerName = ?",
        error_message,
        worker_name,
    )


def upsert_candidate_case(
    cursor: pyodbc.Cursor,
    conversation_id: str,
    message_id: str | None,
    subject: str | None,
    received_at: datetime,
    sender_address: str,
) -> None:
    cursor.execute(
        "MERGE dbo.InvoiceCases AS target "
        "USING (SELECT ? AS ConversationId) AS source "
        "ON target.ConversationId = source.ConversationId "
        "WHEN NOT MATCHED THEN "
        "    INSERT (ConversationId, MessageId, Subject, ReceivedAt, SenderAddress, "
        "            Status, StatusUpdatedAt, HasInvoice) "
        "    VALUES (?, ?, ?, ?, ?, 'New', SYSUTCDATETIME(), 0) "
        "WHEN MATCHED THEN "
        "    UPDATE SET "
        "        MessageId = COALESCE(?, target.MessageId), "
        "        Subject = COALESCE(?, target.Subject), "
        "        ReceivedAt = COALESCE(?, target.ReceivedAt), "
        "        SenderAddress = COALESCE(?, target.SenderAddress);",
        conversation_id,
        conversation_id,
        message_id,
        subject,
        received_at,
        sender_address,
        message_id,
        subject,
        received_at,
        sender_address,
    )


def update_invoice_classification(
    cursor: pyodbc.Cursor,
    conversation_id: str,
    has_invoice: bool,
    classification_json: str | None,
    checked_at: datetime,
) -> None:
    cursor.execute(
        "UPDATE dbo.InvoiceCases "
        "SET HasInvoice = ?, InvoiceClassificationJson = ?, LastCheckedAt = ? "
        "WHERE ConversationId = ?",
        has_invoice,
        classification_json,
        checked_at,
        conversation_id,
    )


@dataclass
class InvoiceCaseRow:
    conversation_id: str
    message_id: str | None
    subject: str | None
    received_at: datetime
    sender_address: str
    status: str
    status_updated_at: datetime
    sent_to_address: str | None
    sent_at: datetime | None
    has_invoice: bool
    classification_json: str | None
    last_checked_at: datetime | None


def get_open_invoice_cases(cursor: pyodbc.Cursor) -> list[InvoiceCaseRow]:
    cursor.execute(
        "SELECT ConversationId, MessageId, Subject, ReceivedAt, SenderAddress, "
        "Status, StatusUpdatedAt, SentToAddress, SentAt, HasInvoice, "
        "InvoiceClassificationJson, LastCheckedAt "
        "FROM dbo.InvoiceCases "
        "WHERE HasInvoice = 1 AND Status IN ('New', 'Pending', 'Overdue')"
    )
    return [
        InvoiceCaseRow(
            conversation_id=row[0],
            message_id=row[1],
            subject=row[2],
            received_at=row[3].replace(tzinfo=timezone.utc) if row[3] else row[3],
            sender_address=row[4],
            status=row[5],
            status_updated_at=row[6],
            sent_to_address=row[7],
            sent_at=row[8],
            has_invoice=row[9],
            classification_json=row[10],
            last_checked_at=row[11],
        )
        for row in cursor.fetchall()
    ]


def get_case_by_conversation_id(
    cursor: pyodbc.Cursor, conversation_id: str
) -> InvoiceCaseRow | None:
    cursor.execute(
        "SELECT ConversationId, MessageId, Subject, ReceivedAt, SenderAddress, "
        "Status, StatusUpdatedAt, SentToAddress, SentAt, HasInvoice, "
        "InvoiceClassificationJson, LastCheckedAt "
        "FROM dbo.InvoiceCases WHERE ConversationId = ?",
        conversation_id,
    )
    row: tuple[Any, ...] | None = cursor.fetchone()
    if row is None:
        return None
    return InvoiceCaseRow(
        conversation_id=row[0],
        message_id=row[1],
        subject=row[2],
        received_at=row[3].replace(tzinfo=timezone.utc) if row[3] else row[3],
        sender_address=row[4],
        status=row[5],
        status_updated_at=row[6],
        sent_to_address=row[7],
        sent_at=row[8],
        has_invoice=row[9],
        classification_json=row[10],
        last_checked_at=row[11],
    )


def delete_case(cursor: pyodbc.Cursor, conversation_id: str) -> None:
    cursor.execute(
        "DELETE FROM dbo.InvoiceCases WHERE ConversationId = ?",
        conversation_id,
    )


def update_case_status(
    cursor: pyodbc.Cursor,
    conversation_id: str,
    status: str,
    sent_to_address: str | None = None,
    sent_at: datetime | None = None,
) -> None:
    cursor.execute(
        "UPDATE dbo.InvoiceCases "
        "SET Status = ?, SentToAddress = ?, SentAt = ?, "
        "StatusUpdatedAt = SYSUTCDATETIME() "
        "WHERE ConversationId = ?",
        status,
        sent_to_address,
        sent_at,
        conversation_id,
    )
