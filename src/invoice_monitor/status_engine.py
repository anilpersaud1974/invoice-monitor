from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any


def determine_status(
    received_at: datetime,
    now: datetime,
    overdue_threshold_hours: int,
    external_sent_message: dict[str, Any] | None = None,
    external_recipients: list[str] | None = None,
) -> dict[str, Any]:
    if external_sent_message is not None and external_recipients:
        sent_at_str = external_sent_message.get("sentDateTime", "")
        sent_at = (
            datetime.fromisoformat(sent_at_str.replace("Z", "+00:00"))
            if sent_at_str
            else None
        )
        return {
            "status": "Sent",
            "sent_to_address": "; ".join(external_recipients),
            "sent_at": sent_at,
        }

    if now >= received_at + timedelta(hours=overdue_threshold_hours):
        return {
            "status": "Overdue",
            "sent_to_address": None,
            "sent_at": None,
        }

    return {
        "status": "Pending",
        "sent_to_address": None,
        "sent_at": None,
    }
