from __future__ import annotations

import logging
import urllib.parse
from datetime import datetime
from typing import Any, cast

import msal
import requests

logger = logging.getLogger(__name__)


def classify_direction(msg: dict[str, Any], shared_mailbox: str) -> str:
    sender = (
        (msg.get("from") or {})
        .get("emailAddress") or {}
    ).get("address") or ""
    if sender.lower() == shared_mailbox.lower():
        return "sent"
    return "received"


class GraphClient:
    def __init__(self, tenant_id: str, client_id: str, client_secret: str) -> None:
        self._app = msal.ConfidentialClientApplication(
            client_id,
            authority=f"https://login.microsoftonline.com/{tenant_id}",
            client_credential=client_secret,
        )
        self._token: str | None = None

    def _get_headers(self) -> dict[str, str]:
        token = self._token or self.acquire_token()
        return {"Authorization": f"Bearer {token}"}

    def acquire_token(self) -> str:
        result = self._app.acquire_token_for_client(
            scopes=["https://graph.microsoft.com/.default"],
        )
        if "access_token" not in result:
            error = result.get(
                "error_description", result.get("error", "unknown error")
            )
            raise RuntimeError(f"Graph authentication failed: {error}")
        self._token = result["access_token"]
        return self._token

    def verify_auth(self) -> bool:
        token = self._token or self.acquire_token()
        resp = requests.get(
            "https://graph.microsoft.com/v1.0/organization",
            headers={"Authorization": f"Bearer {token}"},
            timeout=10,
        )
        return resp.status_code == 200

    def scan_mailbox(self, mailbox: str, scan_from: datetime) -> list[dict[str, Any]]:
        select_fields = (
            "id,conversationId,subject,receivedDateTime,sentDateTime,"
            "from,toRecipients,ccRecipients,hasAttachments,internetMessageId"
        )
        filter_str = (
            f"receivedDateTime ge {scan_from.strftime('%Y-%m-%dT%H:%M:%SZ')}"
        )
        url: str | None = (
            f"https://graph.microsoft.com/v1.0/users/{urllib.parse.quote(mailbox)}"
            f"/messages"
            f"?$filter={urllib.parse.quote(filter_str)}"
            f"&$select={urllib.parse.quote(select_fields)}"
        )
        messages: list[dict[str, Any]] = []
        while url:
            resp = requests.get(url, headers=self._get_headers(), timeout=30)
            resp.raise_for_status()
            data: dict[str, Any] = resp.json()
            messages.extend(data.get("value", []))
            url = data.get("@odata.nextLink")
        return messages

    def get_attachment_metadata(
        self, mailbox: str, message_id: str
    ) -> list[dict[str, Any]]:
        url = (
            f"https://graph.microsoft.com/v1.0/users/{urllib.parse.quote(mailbox)}"
            f"/messages/{urllib.parse.quote(message_id)}/attachments"
            f"?$select=id,name,contentType,size,isInline"
        )
        resp = requests.get(url, headers=self._get_headers(), timeout=30)
        resp.raise_for_status()
        data: dict[str, Any] = resp.json()
        return cast(list[dict[str, Any]], data.get("value", []))

    def download_attachment(
        self, mailbox: str, message_id: str, attachment_id: str
    ) -> bytes:
        url = (
            f"https://graph.microsoft.com/v1.0/users/{urllib.parse.quote(mailbox)}"
            f"/messages/{urllib.parse.quote(message_id)}"
            f"/attachments/{urllib.parse.quote(attachment_id)}/$value"
        )
        resp = requests.get(url, headers=self._get_headers(), timeout=30)
        resp.raise_for_status()
        return resp.content

    def find_sent_messages_by_conversation_id(
        self, mailbox: str, conversation_id: str
    ) -> list[dict[str, Any]]:
        url: str | None = (
            f"https://graph.microsoft.com/v1.0/users/{urllib.parse.quote(mailbox)}"
            f"/messages"
            f"?$filter=conversationId eq '{urllib.parse.quote(conversation_id)}'"
            f"&$select=id,conversationId,sentDateTime,from,toRecipients,ccRecipients"
        )
        messages: list[dict[str, Any]] = []
        while url:
            resp = requests.get(url, headers=self._get_headers(), timeout=30)
            resp.raise_for_status()
            data: dict[str, Any] = resp.json()
            messages.extend(data.get("value", []))
            url = data.get("@odata.nextLink")
        return messages
