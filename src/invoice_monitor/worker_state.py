from __future__ import annotations

import json
import logging
import pathlib
from datetime import datetime, timedelta, timezone
from typing import Any

import pyodbc

from .config import Settings
from .filtering import (
    find_external_recipients_from_message,
    has_pdf_attachments,
    is_internal_sender,
    recipient_includes_address,
)
from .graph_client import GraphClient, classify_direction
from .invoice_classifier import classify_invoice
from .invoice_heuristics import weighted_invoice_heuristic
from .pdf_extract import extract_pdf_text
from .repository import (
    delete_case,
    get_case_by_conversation_id,
    get_open_invoice_cases,
    get_worker_state,
    mark_completed_success,
    mark_started,
    update_case_status,
    update_invoice_classification,
    upsert_candidate_case,
)
from .status_engine import determine_status

logger = logging.getLogger(__name__)


def _save_extracted_text(
    directory: str, attachment_name: str, conversation_id: str, text: str
) -> None:
    safe_name = pathlib.Path(attachment_name).name
    out_name = f"{safe_name}_{conversation_id}.txt"
    out_path = pathlib.Path(directory) / out_name
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(text, encoding="utf-8")
    logger.debug("Saved extracted text to %s", out_path)


def _is_pdf_attachment(att: dict[str, Any]) -> bool:
    if att.get("isInline", False):
        return False
    ct = (att.get("contentType") or "").lower()
    name = (att.get("name") or "").lower()
    return ct == "application/pdf" or name.endswith(".pdf")


def _find_trigger_message(
    conv_messages: list[dict[str, Any]],
    config: Settings,
    graph_client: GraphClient,
) -> dict[str, Any] | None:
    for msg in conv_messages:
        if msg["_direction"] != "received":
            continue
        if not is_internal_sender(msg.get("from"), config.parsed_internal_domains):
            continue
        all_recipients = (msg.get("toRecipients") or []) + (
            msg.get("ccRecipients") or []
        )
        if not recipient_includes_address(
            all_recipients, config.graph_shared_mailbox
        ):
            continue
        if not msg.get("hasAttachments"):
            continue
        attachments = graph_client.get_attachment_metadata(
            config.graph_shared_mailbox, msg["id"]
        )
        if not has_pdf_attachments(attachments):
            continue
        return msg
    return None


def _create_and_classify_case(
    cursor: pyodbc.Cursor,
    conn: pyodbc.Connection,
    config: Settings,
    graph_client: GraphClient,
    msg: dict[str, Any],
    now: datetime,
) -> None:
    sender = msg["from"]["emailAddress"]["address"]
    received = datetime.fromisoformat(
        msg["receivedDateTime"].replace("Z", "+00:00")
    )

    attachments = graph_client.get_attachment_metadata(
        config.graph_shared_mailbox, msg["id"]
    )
    pdf_attachments = [a for a in attachments if _is_pdf_attachment(a)]

    best: dict[str, Any] | None = None
    for att in pdf_attachments:
        fname = att.get("name", "?")
        content = graph_client.download_attachment(
            config.graph_shared_mailbox, msg["id"], att["id"]
        )
        logger.debug("Downloaded %s (%d bytes)", fname, len(content))

        text, source = extract_pdf_text(
            content, config.pdf_max_pages, config.pdf_max_chars
        )
        if text:
            logger.debug(
                "Extracted %d chars from %s [source=%s]",
                len(text), fname, source,
            )
            if config.debug_extract_dir:
                _save_extracted_text(
                    config.debug_extract_dir, fname,
                    msg["conversationId"], text,
                )
        else:
            logger.warning(
                "No text extracted from %s (%d bytes, source=%s)",
                fname, len(content), source,
            )

        heuristic = weighted_invoice_heuristic(text)
        logger.debug(
            "Heuristic for %s: score=%d, classification=%s",
            fname, heuristic["score"], heuristic["classification"],
        )

        if heuristic["classification"] in ("invoice", "not_invoice"):
            signals_text = ", ".join(heuristic["matched_signals"])
            result = {
                "is_invoice": heuristic["classification"] == "invoice",
                "confidence": heuristic["score"],
                "classification": heuristic["classification"],
                "reason": f"Heuristic matched: {signals_text}",
                "signals": heuristic["matched_signals"],
            }
            logger.debug(
                "Heuristic-only result for %s (score=%d, classification=%s)",
                fname, heuristic["score"], heuristic["classification"],
            )
        else:
            result = classify_invoice(fname, text, config)
            result["classification"] = heuristic["classification"]
            logger.debug(
                "Classification for %s: is_invoice=%s, confidence=%d, "
                "reason=%s, source=%s",
                fname, result.get("is_invoice"),
                result.get("confidence"), result.get("reason", "N/A"),
                source,
            )

        result["extraction_source"] = source
        result["heuristic_score"] = heuristic["score"]

        threshold = config.invoice_confidence_threshold
        if result.get("is_invoice") and result.get("confidence", 0) >= threshold:
            if best is None or result["confidence"] > best["confidence"]:
                best = result

    if best:
        upsert_candidate_case(
            cursor,
            conversation_id=msg["conversationId"],
            message_id=msg.get("internetMessageId"),
            subject=msg.get("subject"),
            received_at=received,
            sender_address=sender,
        )
        update_invoice_classification(
            cursor,
            msg["conversationId"],
            True,
            json.dumps(best),
            datetime.now(timezone.utc),
        )

    conn.commit()


def _process_completion(
    cursor: pyodbc.Cursor,
    conn: pyodbc.Connection,
    config: Settings,
    graph_client: GraphClient,
    conversation_id: str,
    now: datetime,
) -> None:
    case = get_case_by_conversation_id(cursor, conversation_id)
    if case is None or case.status == "Sent":
        return

    conv_messages = graph_client.find_sent_messages_by_conversation_id(
        config.graph_shared_mailbox, conversation_id
    )

    sent_messages = [
        m for m in conv_messages
        if classify_direction(m, config.graph_shared_mailbox) == "sent"
    ]
    sent_messages.sort(key=lambda m: m.get("sentDateTime") or "")

    external_sent_message: dict[str, Any] | None = None
    external_recipients: list[str] | None = None

    for sm in sent_messages:
        exts = find_external_recipients_from_message(
            sm, config.parsed_internal_domains
        )
        if exts:
            if external_sent_message is None:
                external_sent_message = sm
            external_recipients = exts
            break

    if external_sent_message is not None and external_recipients:
        sent_at_str = external_sent_message.get("sentDateTime", "")
        sent_at = (
            datetime.fromisoformat(sent_at_str.replace("Z", "+00:00"))
            if sent_at_str
            else None
        )
        update_case_status(
            cursor,
            conversation_id,
            "Sent",
            sent_to_address="; ".join(external_recipients),
            sent_at=sent_at,
        )
        conn.commit()
        logger.info(
            "Case %s marked Sent -> %s at %s",
            conversation_id, "; ".join(external_recipients), sent_at,
        )
        return

    result = determine_status(
        received_at=case.received_at,
        now=now,
        overdue_threshold_hours=config.overdue_threshold_hours,
        external_sent_message=None,
        external_recipients=None,
    )

    if result["status"] != case.status:
        update_case_status(
            cursor,
            conversation_id,
            result["status"],
            sent_to_address=result["sent_to_address"],
            sent_at=result["sent_at"],
        )
        conn.commit()
        logger.info(
            "Case %s status updated to %s",
            conversation_id, result["status"],
        )


def execute_cycle(
    config: Settings, conn: pyodbc.Connection, graph_client: GraphClient
) -> None:
    now = datetime.now(timezone.utc)
    cursor = conn.cursor()

    state = get_worker_state(cursor, config.worker_name)

    if state is not None and state.last_successful_run_at is not None:
        overlap = timedelta(minutes=config.scan_overlap_minutes)
        scan_from = state.last_successful_run_at - overlap
    else:
        scan_from = config.get_initial_backfill_start(now)

    logger.info("Scan window: %s to %s", scan_from, now)

    mark_started(cursor, config.worker_name, now)
    conn.commit()
    logger.info("Marked worker as started")

    logger.info("Scanning mailbox for messages since %s", scan_from)
    messages = graph_client.scan_mailbox(config.graph_shared_mailbox, scan_from)
    logger.info("Messages scanned: %d", len(messages))

    for msg in messages:
        msg["_direction"] = classify_direction(msg, config.graph_shared_mailbox)

    received_count = sum(1 for m in messages if m["_direction"] == "received")
    sent_count = sum(1 for m in messages if m["_direction"] == "sent")
    logger.info(
        "Messages received: %d, Messages sent: %d",
        received_count, sent_count,
    )

    conv_groups: dict[str, list[dict[str, Any]]] = {}
    for msg in messages:
        cid = msg.get("conversationId") or ""
        conv_groups.setdefault(cid, []).append(msg)

    for group in conv_groups.values():
        group.sort(key=lambda m: m.get("receivedDateTime") or "")

    logger.info("Conversations in window: %d", len(conv_groups))

    trigger_count = 0
    processed_convos: set[str] = set()

    for conv_id, conv_messages in conv_groups.items():
        processed_convos.add(conv_id)

        existing = get_case_by_conversation_id(cursor, conv_id)
        if existing is not None:
            if not existing.has_invoice:
                logger.debug(
                    "Conversation %s: existing has_invoice=0, deleting case",
                    conv_id,
                )
                delete_case(cursor, conv_id)
                conn.commit()
                continue
            if existing.status == "Sent":
                logger.debug(
                    "Conversation %s: existing status=Sent, skipping", conv_id,
                )
                continue
            logger.debug(
                "Conversation %s: existing status=%s, checking for new trigger",
                conv_id, existing.status,
            )
        else:
            logger.debug(
                "Conversation %s: no existing case, checking for trigger", conv_id,
            )

        trigger_msg = _find_trigger_message(conv_messages, config, graph_client)
        if trigger_msg is not None:
            trigger_count += 1
            logger.debug(
                "Conversation %s: trigger message found, classifying", conv_id,
            )
            _create_and_classify_case(
                cursor, conn, config, graph_client, trigger_msg, now
            )
        else:
            logger.debug(
                "Conversation %s: no trigger message found", conv_id,
            )

        case = get_case_by_conversation_id(cursor, conv_id)
        if case is not None and case.has_invoice and case.status != "Sent":
            logger.debug(
                "Conversation %s: running completion (status=%s)",
                conv_id, case.status,
            )
            _process_completion(
                cursor, conn, config, graph_client, conv_id, now
            )
        else:
            logger.debug(
                "Conversation %s: no active case after classification, "
                "skipping completion",
                conv_id,
            )

    logger.info("Checking completion for open cases not in scan window")
    open_cases = get_open_invoice_cases(cursor)
    remaining = [c for c in open_cases if c.conversation_id not in processed_convos]
    logger.info("Open cases outside scan window to check: %d", len(remaining))

    for case in remaining:
        _process_completion(
            cursor, conn, config, graph_client, case.conversation_id, now
        )

    logger.info("Triggers fired: %d", trigger_count)

    mark_completed_success(cursor, config.worker_name, now, now)
    conn.commit()
    logger.info("Marked worker as completed successfully")
