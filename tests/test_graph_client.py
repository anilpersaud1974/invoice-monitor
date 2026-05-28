from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from invoice_monitor.graph_client import GraphClient, classify_direction


@pytest.fixture
def client() -> GraphClient:
    with patch("invoice_monitor.graph_client.msal.ConfidentialClientApplication"):
        c = GraphClient("tenant", "client", "secret")
        c._token = "mock-token"  # noqa: SLF001
        return c


class TestGraphClient:
    @patch("invoice_monitor.graph_client.msal.ConfidentialClientApplication")
    def test_acquire_token_success(
        self, mock_confidential: MagicMock
    ) -> None:
        mock_app = MagicMock()
        mock_app.acquire_token_for_client.return_value = {"access_token": "abc123"}
        mock_confidential.return_value = mock_app

        client = GraphClient("tenant", "client", "secret")
        token = client.acquire_token()
        assert token == "abc123"
        assert client._token == "abc123"  # noqa: SLF001

    @patch("invoice_monitor.graph_client.msal.ConfidentialClientApplication")
    def test_acquire_token_failure_raises(
        self, mock_confidential: MagicMock
    ) -> None:
        mock_app = MagicMock()
        mock_app.acquire_token_for_client.return_value = {
            "error": "invalid_client",
            "error_description": "bad secret",
        }
        mock_confidential.return_value = mock_app

        client = GraphClient("tenant", "client", "secret")
        with pytest.raises(RuntimeError, match="Graph authentication failed"):
            client.acquire_token()

    @patch("invoice_monitor.graph_client.msal.ConfidentialClientApplication")
    @patch("invoice_monitor.graph_client.requests.get")
    def test_verify_auth_success(
        self, mock_get: MagicMock, mock_confidential: MagicMock
    ) -> None:
        mock_get.return_value.status_code = 200
        mock_app = MagicMock()
        mock_app.acquire_token_for_client.return_value = {"access_token": "token"}
        mock_confidential.return_value = mock_app

        client = GraphClient("tenant", "client", "secret")
        client._token = "token"  # noqa: SLF001

        assert client.verify_auth() is True
        mock_get.assert_called_once_with(
            "https://graph.microsoft.com/v1.0/organization",
            headers={"Authorization": "Bearer token"},
            timeout=10,
        )

    @patch("invoice_monitor.graph_client.msal.ConfidentialClientApplication")
    @patch("invoice_monitor.graph_client.requests.get")
    def test_verify_auth_failure(
        self, mock_get: MagicMock, mock_confidential: MagicMock
    ) -> None:
        mock_get.return_value.status_code = 401
        mock_app = MagicMock()
        mock_app.acquire_token_for_client.return_value = {"access_token": "token"}
        mock_confidential.return_value = mock_app

        client = GraphClient("tenant", "client", "secret")
        client._token = "token"  # noqa: SLF001

        assert client.verify_auth() is False

    @patch("invoice_monitor.graph_client.msal.ConfidentialClientApplication")
    @patch("invoice_monitor.graph_client.requests.get")
    def test_verify_auth_acquires_token_if_missing(
        self, mock_get: MagicMock, mock_confidential: MagicMock
    ) -> None:
        mock_get.return_value.status_code = 200
        mock_app = MagicMock()
        mock_app.acquire_token_for_client.return_value = {"access_token": "fresh"}
        mock_confidential.return_value = mock_app

        client = GraphClient("tenant", "client", "secret")

        assert client.verify_auth() is True
        mock_app.acquire_token_for_client.assert_called_once()


class TestScanMailbox:
    @patch("invoice_monitor.graph_client.requests.get")
    def test_single_scan(self, mock_get: MagicMock, client: GraphClient) -> None:
        mock_get.return_value.json.return_value = {
            "value": [
                {
                    "id": "msg1",
                    "conversationId": "conv1",
                    "internetMessageId": "msg1@host",
                    "from": {"emailAddress": {"address": "a@b.com"}},
                }
            ],
        }
        mock_get.return_value.raise_for_status = MagicMock()

        scan_from = datetime(2026, 5, 20, 0, 0, 0, tzinfo=timezone.utc)
        result = client.scan_mailbox("shared@test.com", scan_from)

        assert len(result) == 1
        url_used = mock_get.call_args[0][0]
        assert "/messages" in url_used
        assert "mailFolders" not in url_used
        assert "receivedDateTime" in url_used

    @patch("invoice_monitor.graph_client.requests.get")
    def test_empty_results(self, mock_get: MagicMock, client: GraphClient) -> None:
        mock_get.return_value.json.return_value = {"value": []}
        mock_get.return_value.raise_for_status = MagicMock()

        scan_from = datetime(2026, 5, 20, 0, 0, 0, tzinfo=timezone.utc)
        result = client.scan_mailbox("shared@test.com", scan_from)

        assert result == []
        assert mock_get.call_count == 1

    @patch("invoice_monitor.graph_client.requests.get")
    def test_pagination(self, mock_get: MagicMock, client: GraphClient) -> None:
        def make_response(
            values: list[dict], next_link: str | None = None
        ) -> MagicMock:
            data: dict[str, Any] = {"value": values}
            if next_link:
                data["@odata.nextLink"] = next_link
            m = MagicMock()
            m.json.return_value = data
            m.raise_for_status = MagicMock()
            return m

        mock_get.side_effect = [
            make_response(
                [{"id": "r1", "internetMessageId": "r1@h"}],
                "https://graph.microsoft.com/v1.0/next",
            ),
            make_response([{"id": "r2", "internetMessageId": "r2@h"}]),
        ]

        scan_from = datetime(2026, 5, 20, 0, 0, 0, tzinfo=timezone.utc)
        result = client.scan_mailbox("shared@test.com", scan_from)

        assert len(result) == 2
        assert mock_get.call_count == 2

    @patch("invoice_monitor.graph_client.requests.get")
    def test_http_error_fail_fast(
        self, mock_get: MagicMock, client: GraphClient
    ) -> None:
        from requests.exceptions import HTTPError

        mock_response = MagicMock()
        mock_response.raise_for_status.side_effect = HTTPError("403 Forbidden")
        mock_get.return_value = mock_response

        scan_from = datetime(2026, 5, 20, 0, 0, 0, tzinfo=timezone.utc)
        with pytest.raises(HTTPError):
            client.scan_mailbox("shared@test.com", scan_from)


class TestClassifyDirection:
    def test_shared_mailbox_sender_returns_sent(self) -> None:
        msg = {"from": {"emailAddress": {"address": "shared@test.com"}}}
        assert classify_direction(msg, "shared@test.com") == "sent"

    def test_different_sender_returns_received(self) -> None:
        msg = {"from": {"emailAddress": {"address": "user@other.com"}}}
        assert classify_direction(msg, "shared@test.com") == "received"

    def test_case_insensitive_match(self) -> None:
        msg = {"from": {"emailAddress": {"address": "SHARED@TEST.COM"}}}
        assert classify_direction(msg, "shared@test.com") == "sent"

    def test_missing_from_returns_received(self) -> None:
        msg: dict[str, Any] = {}
        assert classify_direction(msg, "shared@test.com") == "received"

    def test_missing_email_address_returns_received(self) -> None:
        msg = {"from": {}}
        assert classify_direction(msg, "shared@test.com") == "received"


class TestGetAttachmentMetadata:
    @patch("invoice_monitor.graph_client.requests.get")
    def test_returns_attachments(
        self, mock_get: MagicMock, client: GraphClient
    ) -> None:
        mock_get.return_value.json.return_value = {
            "value": [
                {"id": "att1", "name": "doc.pdf", "contentType": "application/pdf"},
            ]
        }
        mock_get.return_value.raise_for_status = MagicMock()

        result = client.get_attachment_metadata("mailbox@test.com", "msg1")

        assert len(result) == 1
        assert result[0]["id"] == "att1"
        assert "messages/msg1/attachments" in mock_get.call_args[0][0]

    @patch("invoice_monitor.graph_client.requests.get")
    def test_empty_attachments(self, mock_get: MagicMock, client: GraphClient) -> None:
        mock_get.return_value.json.return_value = {"value": []}
        mock_get.return_value.raise_for_status = MagicMock()

        result = client.get_attachment_metadata("mailbox@test.com", "msg1")
        assert result == []

    @patch("invoice_monitor.graph_client.requests.get")
    def test_http_error_fail_fast(
        self, mock_get: MagicMock, client: GraphClient
    ) -> None:
        from requests.exceptions import HTTPError

        mock_response = MagicMock()
        mock_response.raise_for_status.side_effect = HTTPError("404 Not Found")
        mock_get.return_value = mock_response

        with pytest.raises(HTTPError):
            client.get_attachment_metadata("mailbox@test.com", "msg1")


class TestDownloadAttachment:
    @patch("invoice_monitor.graph_client.requests.get")
    def test_downloads_attachment(
        self, mock_get: MagicMock, client: GraphClient
    ) -> None:
        original = b"fake pdf content bytes"
        mock_response = MagicMock()
        mock_response.content = original
        mock_response.raise_for_status = MagicMock()
        mock_get.return_value = mock_response

        result = client.download_attachment("mailbox@test.com", "msg1", "att1")

        assert result == original
        assert "/attachments/att1/$value" in mock_get.call_args[0][0]

    @patch("invoice_monitor.graph_client.requests.get")
    def test_http_error_fail_fast(
        self, mock_get: MagicMock, client: GraphClient
    ) -> None:
        from requests.exceptions import HTTPError

        mock_response = MagicMock()
        mock_response.raise_for_status.side_effect = HTTPError("404 Not Found")
        mock_get.return_value = mock_response

        with pytest.raises(HTTPError):
            client.download_attachment("mailbox@test.com", "msg1", "att1")


class TestFindSentMessagesByConversationId:
    @patch("invoice_monitor.graph_client.requests.get")
    def test_finds_messages(self, mock_get: MagicMock, client: GraphClient) -> None:
        mock_get.return_value.json.return_value = {
            "value": [
                {
                    "id": "sent1",
                    "conversationId": "conv-1",
                    "sentDateTime": "2026-05-22T10:00:00Z",
                    "toRecipients": [
                        {"emailAddress": {"address": "ext@vendor.com"}}
                    ],
                    "ccRecipients": [],
                }
            ]
        }
        mock_get.return_value.raise_for_status = MagicMock()

        result = client.find_sent_messages_by_conversation_id(
            "mailbox@test.com", "conv-1"
        )

        assert len(result) == 1
        assert result[0]["id"] == "sent1"
        url_used = mock_get.call_args[0][0]
        assert "/messages" in url_used
        assert "mailFolders" not in url_used
        assert "conv-1" in url_used

    @patch("invoice_monitor.graph_client.requests.get")
    def test_empty_result(self, mock_get: MagicMock, client: GraphClient) -> None:
        mock_get.return_value.json.return_value = {"value": []}
        mock_get.return_value.raise_for_status = MagicMock()

        result = client.find_sent_messages_by_conversation_id(
            "mailbox@test.com", "conv-none"
        )
        assert result == []

    @patch("invoice_monitor.graph_client.requests.get")
    def test_pagination(self, mock_get: MagicMock, client: GraphClient) -> None:
        mock_get.side_effect = [
            MagicMock(
                json=lambda: {
                    "value": [{"id": "s1"}],
                    "@odata.nextLink": "https://graph.microsoft.com/v1.0/next",
                },
                raise_for_status=lambda: None,
            ),
            MagicMock(
                json=lambda: {
                    "value": [{"id": "s2"}],
                },
                raise_for_status=lambda: None,
            ),
        ]

        result = client.find_sent_messages_by_conversation_id(
            "mailbox@test.com", "conv-1"
        )
        assert len(result) == 2
        assert mock_get.call_count == 2

    @patch("invoice_monitor.graph_client.requests.get")
    def test_http_error_fail_fast(
        self, mock_get: MagicMock, client: GraphClient
    ) -> None:
        from requests.exceptions import HTTPError

        mock_response = MagicMock()
        mock_response.raise_for_status.side_effect = HTTPError("403 Forbidden")
        mock_get.return_value = mock_response

        with pytest.raises(HTTPError):
            client.find_sent_messages_by_conversation_id(
                "mailbox@test.com", "conv-1"
            )
