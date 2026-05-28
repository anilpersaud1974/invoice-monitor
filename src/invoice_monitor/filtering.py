from __future__ import annotations

import logging
from typing import Any

logger = logging.getLogger(__name__)


def _domain_from_address(address: str) -> str:
    if "@" in address:
        return address.split("@", 1)[1].lower()
    return ""


def parse_internal_domains(raw: str) -> list[str]:
    parts = raw.split(",")
    return [p.strip().lower() for p in parts if p.strip()]


def get_sender_domain(from_field: dict[str, Any] | None) -> str:
    if from_field is None:
        logger.debug("from_field is None")
        return ""
    email_address = from_field.get("emailAddress")
    logger.debug("from_field emailAddress object: %s", email_address)
    address = (email_address or {}).get("address") or ""
    domain = _domain_from_address(address)
    logger.debug("Extracted address=%r, domain=%r", address, domain)
    return domain


def is_internal_sender(
    from_field: dict[str, Any] | None, internal_domains: list[str]
) -> bool:
    domain = get_sender_domain(from_field)
    result = domain in internal_domains
    logger.debug(
        "Match: domain=%r in internal_domains=%r -> %s",
        domain, internal_domains, result,
    )
    return result


def has_pdf_attachments(attachments: list[dict[str, Any]] | None) -> bool:
    for att in attachments or []:
        if att.get("isInline", False):
            continue
        ct = (att.get("contentType") or "").lower()
        name = (att.get("name") or "").lower()
        if ct == "application/pdf" or name.endswith(".pdf"):
            return True
    return False


def _get_recipient_address(recipient: dict[str, Any]) -> str:
    return (recipient.get("emailAddress") or {}).get("address") or ""


def is_external_recipient(
    recipient: dict[str, Any], internal_domains: list[str]
) -> bool:
    address = _get_recipient_address(recipient)
    if not address:
        return False
    return _domain_from_address(address) not in internal_domains


def recipient_includes_address(
    recipients: list[dict[str, Any]] | None, address: str
) -> bool:
    if not recipients:
        return False
    target = address.lower()
    for r in recipients:
        addr = (r.get("emailAddress") or {}).get("address") or ""
        if addr.lower() == target:
            return True
    return False


def find_external_recipients_from_message(
    message: dict[str, Any],
    internal_domains: list[str],
) -> list[str]:
    result: list[str] = []
    for r in (message.get("toRecipients") or []) + (
        message.get("ccRecipients") or []
    ):
        if is_external_recipient(r, internal_domains):
            addr = _get_recipient_address(r)
            if addr and addr not in result:
                result.append(addr)
    return result
