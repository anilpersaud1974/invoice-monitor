from __future__ import annotations

from invoice_monitor.filtering import (
    find_external_recipients_from_message,
    get_sender_domain,
    has_pdf_attachments,
    is_external_recipient,
    is_internal_sender,
    parse_internal_domains,
    recipient_includes_address,
)


class TestParseInternalDomains:
    def test_normal_list(self) -> None:
        result = parse_internal_domains("company.com,subsidiary.com")
        assert result == ["company.com", "subsidiary.com"]

    def test_lowercases_and_strips(self) -> None:
        result = parse_internal_domains("  Company.COM , Subsidiary.COM  ")
        assert result == ["company.com", "subsidiary.com"]

    def test_skips_empty_entries(self) -> None:
        result = parse_internal_domains("company.com,,subsidiary.com,")
        assert result == ["company.com", "subsidiary.com"]

    def test_single_domain(self) -> None:
        result = parse_internal_domains("only.com")
        assert result == ["only.com"]

    def test_with_onmicrosoft(self) -> None:
        result = parse_internal_domains(
            "company.com,subsidiary.com,company.onmicrosoft.com"
        )
        assert result == ["company.com", "subsidiary.com", "company.onmicrosoft.com"]


class TestGetSenderDomain:
    def test_normal_sender(self) -> None:
        from_field = {"emailAddress": {"address": "user@company.com"}}
        assert get_sender_domain(from_field) == "company.com"

    def test_case_normalized(self) -> None:
        from_field = {"emailAddress": {"address": "User@Company.COM"}}
        assert get_sender_domain(from_field) == "company.com"

    def test_none_from_field(self) -> None:
        assert get_sender_domain(None) == ""

    def test_missing_email_address(self) -> None:
        assert get_sender_domain({}) == ""

    def test_missing_address_key(self) -> None:
        assert get_sender_domain({"emailAddress": {}}) == ""

    def test_no_at_sign(self) -> None:
        from_field = {"emailAddress": {"address": "bogus"}}
        assert get_sender_domain(from_field) == ""

    def test_subdomain(self) -> None:
        from_field = {"emailAddress": {"address": "user@sub.company.com"}}
        assert get_sender_domain(from_field) == "sub.company.com"


class TestIsInternalSender:
    def test_matching_domain(self) -> None:
        from_field = {"emailAddress": {"address": "user@company.com"}}
        assert is_internal_sender(from_field, ["company.com", "subsidiary.com"]) is True

    def test_non_matching_domain(self) -> None:
        from_field = {"emailAddress": {"address": "user@external.com"}}
        assert is_internal_sender(from_field, ["company.com"]) is False

    def test_none_from_field(self) -> None:
        assert is_internal_sender(None, ["company.com"]) is False

    def test_empty_domains_list(self) -> None:
        from_field = {"emailAddress": {"address": "user@company.com"}}
        assert is_internal_sender(from_field, []) is False

    def test_onmicrosoft_domain(self) -> None:
        from_field = {"emailAddress": {"address": "bot@company.onmicrosoft.com"}}
        assert is_internal_sender(from_field, ["company.onmicrosoft.com"]) is True


class TestHasPdfAttachments:
    def test_pdf_by_content_type(self) -> None:
        attachments = [{"contentType": "application/pdf", "isInline": False}]
        assert has_pdf_attachments(attachments) is True

    def test_pdf_by_extension(self) -> None:
        attachments = [
            {"name": "invoice.PDF", "contentType": "image/png", "isInline": False}
        ]
        assert has_pdf_attachments(attachments) is True

    def test_inline_pdf_ignored(self) -> None:
        attachments = [{"contentType": "application/pdf", "isInline": True}]
        assert has_pdf_attachments(attachments) is False

    def test_mixed_inline_and_real(self) -> None:
        attachments = [
            {"contentType": "application/pdf", "isInline": True},
            {
                "name": "doc.pdf",
                "contentType": "application/octet-stream",
                "isInline": False,
            },
        ]
        assert has_pdf_attachments(attachments) is True

    def test_non_pdf_attachment(self) -> None:
        attachments = [
            {"name": "image.png", "contentType": "image/png", "isInline": False}
        ]
        assert has_pdf_attachments(attachments) is False

    def test_empty_attachments(self) -> None:
        assert has_pdf_attachments([]) is False

    def test_none_attachments(self) -> None:
        assert has_pdf_attachments(None) is False

    def test_multiple_attachments_one_pdf(self) -> None:
        attachments = [
            {"name": "readme.txt", "contentType": "text/plain", "isInline": False},
            {"name": "report.pdf", "contentType": "application/pdf", "isInline": False},
            {"name": "data.csv", "contentType": "text/csv", "isInline": False},
        ]
        assert has_pdf_attachments(attachments) is True


class TestIsExternalRecipient:
    def test_external_domain(self) -> None:
        recipient = {"emailAddress": {"address": "user@vendor.com"}}
        assert is_external_recipient(recipient, ["company.com"]) is True

    def test_internal_domain(self) -> None:
        recipient = {"emailAddress": {"address": "user@company.com"}}
        assert is_external_recipient(recipient, ["company.com"]) is False

    def test_empty_address(self) -> None:
        recipient = {"emailAddress": {"address": ""}}
        assert is_external_recipient(recipient, ["company.com"]) is False

    def test_missing_email_address(self) -> None:
        assert is_external_recipient({}, ["company.com"]) is False

    def test_case_insensitive(self) -> None:
        recipient = {"emailAddress": {"address": "user@VENDOR.COM"}}
        assert is_external_recipient(recipient, ["company.com"]) is True


class TestFindExternalRecipientsFromMessage:
    def test_returns_all_external_from_to(self) -> None:
        message = {
            "toRecipients": [
                {"emailAddress": {"address": "internal@company.com"}},
                {"emailAddress": {"address": "ext1@vendor.com"}},
                {"emailAddress": {"address": "ext2@other.com"}},
            ],
            "ccRecipients": [],
        }
        result = find_external_recipients_from_message(message, ["company.com"])
        assert result == ["ext1@vendor.com", "ext2@other.com"]

    def test_includes_cc_after_to(self) -> None:
        message = {
            "toRecipients": [{"emailAddress": {"address": "internal@company.com"}}],
            "ccRecipients": [
                {"emailAddress": {"address": "ext1@vendor.com"}},
                {"emailAddress": {"address": "ext2@other.com"}},
            ],
        }
        result = find_external_recipients_from_message(message, ["company.com"])
        assert result == ["ext1@vendor.com", "ext2@other.com"]

    def test_deduplicates_within_message(self) -> None:
        message = {
            "toRecipients": [{"emailAddress": {"address": "ext@vendor.com"}}],
            "ccRecipients": [{"emailAddress": {"address": "ext@vendor.com"}}],
        }
        result = find_external_recipients_from_message(message, ["company.com"])
        assert result == ["ext@vendor.com"]

    def test_no_external_recipients(self) -> None:
        message = {
            "toRecipients": [{"emailAddress": {"address": "a@company.com"}}],
            "ccRecipients": [],
        }
        assert find_external_recipients_from_message(message, ["company.com"]) == []

    def test_missing_recipient_keys(self) -> None:
        assert find_external_recipients_from_message({}, ["company.com"]) == []

    def test_empty_recipient_lists(self) -> None:
        message: dict[str, list[dict[str, str]]] = {
            "toRecipients": [], "ccRecipients": []
        }
        assert find_external_recipients_from_message(message, ["company.com"]) == []


class TestRecipientIncludesAddress:
    def test_matches_address(self) -> None:
        recipients = [{"emailAddress": {"address": "user@company.com"}}]
        assert recipient_includes_address(recipients, "user@company.com") is True

    def test_case_insensitive(self) -> None:
        recipients = [{"emailAddress": {"address": "User@Company.COM"}}]
        assert recipient_includes_address(recipients, "user@company.com") is True

    def test_not_matching(self) -> None:
        recipients = [{"emailAddress": {"address": "other@company.com"}}]
        assert recipient_includes_address(recipients, "user@company.com") is False

    def test_matches_in_cc(self) -> None:
        recipients = [{"emailAddress": {"address": "invoice@company.com"}}]
        assert recipient_includes_address(recipients, "invoice@company.com") is True

    def test_empty_recipients(self) -> None:
        assert recipient_includes_address([], "user@company.com") is False

    def test_none_recipients(self) -> None:
        assert recipient_includes_address(None, "user@company.com") is False

    def test_missing_email_address(self) -> None:
        recipients: list[dict[str, object]] = [{}]
        assert recipient_includes_address(recipients, "user@company.com") is False
