from __future__ import annotations

from datetime import datetime, timedelta, timezone

from invoice_monitor.status_engine import determine_status


def _sent_message(sent_dt: str | None = None) -> dict[str, object]:
    return {
        "id": "sent1",
        "conversationId": "conv-1",
        "sentDateTime": sent_dt if sent_dt is not None else "2026-05-22T10:00:00Z",
        "toRecipients": [
            {"emailAddress": {"address": "external@vendor.com"}},
        ],
        "ccRecipients": [],
        "bccRecipients": [],
    }


class TestDetermineStatus:
    def test_pending_when_not_overdue_and_no_sent(self) -> None:
        now = datetime(2026, 5, 22, 12, 0, 0, tzinfo=timezone.utc)
        received_at = now - timedelta(hours=2)
        result = determine_status(
            received_at=received_at,
            now=now,
            overdue_threshold_hours=24,
        )
        assert result["status"] == "Pending"
        assert result["sent_to_address"] is None
        assert result["sent_at"] is None

    def test_overdue_when_threshold_exceeded_and_no_sent(self) -> None:
        now = datetime(2026, 5, 22, 12, 0, 0, tzinfo=timezone.utc)
        received_at = now - timedelta(hours=48)
        result = determine_status(
            received_at=received_at,
            now=now,
            overdue_threshold_hours=24,
        )
        assert result["status"] == "Overdue"
        assert result["sent_to_address"] is None
        assert result["sent_at"] is None

    def test_sent_when_external_message_exists(self) -> None:
        now = datetime(2026, 5, 22, 12, 0, 0, tzinfo=timezone.utc)
        received_at = now - timedelta(hours=2)
        result = determine_status(
            received_at=received_at,
            now=now,
            overdue_threshold_hours=24,
            external_sent_message=_sent_message(),
            external_recipients=["external@vendor.com"],
        )
        assert result["status"] == "Sent"
        assert result["sent_to_address"] == "external@vendor.com"
        assert result["sent_at"] == datetime(
            2026, 5, 22, 10, 0, 0, tzinfo=timezone.utc
        )

    def test_sent_with_multiple_recipients(self) -> None:
        now = datetime(2026, 5, 22, 12, 0, 0, tzinfo=timezone.utc)
        received_at = now - timedelta(hours=2)
        result = determine_status(
            received_at=received_at,
            now=now,
            overdue_threshold_hours=24,
            external_sent_message=_sent_message(),
            external_recipients=["ext1@vendor.com", "ext2@other.com"],
        )
        assert result["status"] == "Sent"
        assert result["sent_to_address"] == "ext1@vendor.com; ext2@other.com"

    def test_overdue_can_transition_to_sent(self) -> None:
        now = datetime(2026, 5, 22, 12, 0, 0, tzinfo=timezone.utc)
        received_at = now - timedelta(hours=48)
        result = determine_status(
            received_at=received_at,
            now=now,
            overdue_threshold_hours=24,
            external_sent_message=_sent_message(),
            external_recipients=["external@vendor.com"],
        )
        assert result["status"] == "Sent"
        assert result["sent_to_address"] == "external@vendor.com"

    def test_sent_priority_over_overdue(self) -> None:
        now = datetime(2026, 5, 22, 12, 0, 0, tzinfo=timezone.utc)
        received_at = now - timedelta(hours=72)
        result = determine_status(
            received_at=received_at,
            now=now,
            overdue_threshold_hours=24,
            external_sent_message=_sent_message(),
            external_recipients=["external@vendor.com"],
        )
        assert result["status"] == "Sent"

    def test_missing_sent_datetime(self) -> None:
        now = datetime(2026, 5, 22, 12, 0, 0, tzinfo=timezone.utc)
        received_at = now - timedelta(hours=2)
        result = determine_status(
            received_at=received_at,
            now=now,
            overdue_threshold_hours=24,
            external_sent_message=_sent_message(sent_dt=""),
            external_recipients=["ext@vendor.com"],
        )
        assert result["status"] == "Sent"
        assert result["sent_at"] is None

    def test_exact_threshold_boundary(self) -> None:
        now = datetime(2026, 5, 22, 12, 0, 0, tzinfo=timezone.utc)
        received_at = now - timedelta(hours=24)
        result = determine_status(
            received_at=received_at,
            now=now,
            overdue_threshold_hours=24,
        )
        assert result["status"] == "Overdue"
