from __future__ import annotations

from invoice_monitor.invoice_heuristics import weighted_invoice_heuristic


class TestWeightedInvoiceHeuristic:
    def test_empty_text_returns_not_invoice(self) -> None:
        result = weighted_invoice_heuristic("")
        assert result["score"] == 0
        assert result["classification"] == "not_invoice"
        assert result["matched_signals"] == []

    def test_no_matches_returns_not_invoice(self) -> None:
        result = weighted_invoice_heuristic("Hello world nothing here")
        assert result["score"] == 0
        assert result["classification"] == "not_invoice"

    def test_invoice_label_via_service_invoice(self) -> None:
        result = weighted_invoice_heuristic("Service Invoice")
        assert result["score"] == 25
        assert "invoice_label" in result["matched_signals"]

    def test_invoice_label_via_parts_invoice(self) -> None:
        result = weighted_invoice_heuristic("Parts Invoice #123")
        assert result["score"] == 25
        assert "invoice_label" in result["matched_signals"]

    def test_invoice_label_via_colon(self) -> None:
        result = weighted_invoice_heuristic("INVOICE: 12345")
        assert result["score"] == 25
        assert "invoice_label" in result["matched_signals"]

    def test_invoice_label_via_broad_pattern(self) -> None:
        result = weighted_invoice_heuristic("This document is an invoice")
        assert result["score"] == 25
        assert "invoice_label" in result["matched_signals"]

    def test_invoice_label_via_invoiced_to_typo(self) -> None:
        result = weighted_invoice_heuristic("lnvoiced to ABC Corp")
        assert result["score"] == 37
        assert "invoice_label" in result["matched_signals"]
        assert "customer_billing_section" in result["matched_signals"]

    def test_invoice_number_observed(self) -> None:
        result = weighted_invoice_heuristic("SCINV-2026-0421")
        assert result["score"] == 15
        assert "invoice_number_pattern_observed" in result["matched_signals"]

    def test_invoice_number_inv_format(self) -> None:
        result = weighted_invoice_heuristic("INV-12345")
        assert result["score"] == 15
        assert "invoice_number_pattern_observed" in result["matched_signals"]

    def test_invoice_number_flexible_inv_format(self) -> None:
        result = weighted_invoice_heuristic("Ref: INV 12345")
        assert result["score"] == 15
        assert "invoice_number_pattern_observed" in result["matched_signals"]

    def test_invoice_date_label_10_points(self) -> None:
        result = weighted_invoice_heuristic("Invoice Date: 2026-01-15")
        assert result["score"] >= 10
        assert "invoice_date_label" in result["matched_signals"]

    def test_customer_billing_and_currency(self) -> None:
        result = weighted_invoice_heuristic(
            "Sold to: ABC Corp\nCurrency: USD"
        )
        assert result["score"] == 17
        assert "customer_billing_section" in result["matched_signals"]
        assert "currency_label" in result["matched_signals"]

    def test_payment_and_billing_section(self) -> None:
        result = weighted_invoice_heuristic(
            "Payment Per: Net 30\nInvoice Account: 12345"
        )
        assert result["score"] == 45
        assert result["classification"] == "probable_invoice"
        assert "payment_or_terms" in result["matched_signals"]
        assert "customer_billing_section" in result["matched_signals"]
        assert "invoice_label" in result["matched_signals"]

    def test_keyword_group_requires_min_matches(self) -> None:
        result = weighted_invoice_heuristic("Quantity: 5")
        assert "line_item_structure" not in result["matched_signals"]

    def test_keyword_group_two_matches_triggers(self) -> None:
        result = weighted_invoice_heuristic(
            "Quantity: 5\nUnit: each\nSales Price: 10"
        )
        assert "line_item_structure" in result["matched_signals"]
        assert result["score"] >= 10

    def test_classification_threshold_not_invoice(self) -> None:
        result = weighted_invoice_heuristic("Currency: USD")
        assert result["classification"] == "not_invoice"

    def test_classification_threshold_probable(self) -> None:
        text = (
            "Sold to: ABC\nPayment Per: Net 30\n"
            "Service Call Number: SC-456\n"
            "Sub Total: $100\nCurrency: USD\n"
            "Quantity: 5\nUnit: each"
        )
        result = weighted_invoice_heuristic(text)
        assert result["score"] == 50
        assert result["classification"] == "probable_invoice"

    def test_classification_threshold_invoice(self) -> None:
        text = (
            "Service Invoice\nInvoice Date: 2026-01-15\n"
            "Net 30 Days\nSold to: ABC\nCurrency: USD\n"
            "VAT: 20%\nTotal Invoice Amount: $100\nQuantity: 5"
        )
        result = weighted_invoice_heuristic(text)
        assert result["score"] == 84
        assert result["classification"] == "invoice"

    def test_high_score_without_anchor_is_not_invoice(self) -> None:
        text = (
            "Customer Requisition PO: 12345\n"
            "Payment per Net 30\n"
            "Service Call Number: SC-456\n"
            "Quantity: 5\nUnit: each\nAmount: $100\n"
            "Sub Total: $500\nCurrency: USD\n"
            "Total Lines: 10\nTotal Weight: 50kg\n"
            "VAT: 20%\n"
            "Wire Transfer Information\nBeneficiary Name: Bank\n"
            "FIN: 1234567\n"
            "Contact: John\nTelephone: 555-0100\n"
            "CAT ABC123\n"
        )
        result = weighted_invoice_heuristic(text)
        assert result["score"] >= 80
        assert result["classification"] == "probable_invoice"

    def test_case_insensitive_matching(self) -> None:
        result = weighted_invoice_heuristic("SERVICE INVOICE")
        assert result["score"] >= 25

    def test_score_capped_at_100(self) -> None:
        text = (
            "Service Invoice SCINV-1234 Invoice Date Sold To "
            "Customer Reference Payment Terms Service Call Number "
            "Quantity Unit Sales Price Amount Sub Total Currency"
        )
        result = weighted_invoice_heuristic(text)
        assert result["score"] == 100
        assert result["classification"] == "invoice"

    def test_lnvoiced_to_matches_customer_billing(self) -> None:
        result = weighted_invoice_heuristic("lnvoiced to: Company XYZ")
        assert "customer_billing_section" in result["matched_signals"]

    def test_customer_requisition_matches_order_reference(self) -> None:
        result = weighted_invoice_heuristic("Customer Requisition: PO-456")
        assert "customer_order_reference" in result["matched_signals"]

    def test_tax_vat_label_via_vat(self) -> None:
        result = weighted_invoice_heuristic("VAT: 20%")
        assert "tax_vat_label" in result["matched_signals"]

    def test_tax_vat_label_via_tax(self) -> None:
        result = weighted_invoice_heuristic("Tax Amount: $50")
        assert "tax_vat_label" in result["matched_signals"]

    def test_tax_vat_label_via_btw(self) -> None:
        result = weighted_invoice_heuristic("Incl. BTW 21%")
        assert "tax_vat_label" in result["matched_signals"]

    def test_parts_invoice_totals_weight(self) -> None:
        result = weighted_invoice_heuristic("Total Weight: 10kg")
        assert "parts_invoice_totals" in result["matched_signals"]

    def test_parts_invoice_totals_lines(self) -> None:
        result = weighted_invoice_heuristic("Total Lines: 5")
        assert "parts_invoice_totals" in result["matched_signals"]

    def test_payment_bank_details(self) -> None:
        result = weighted_invoice_heuristic(
            "Wire Transfer Information\nBeneficiary Name: ACME Bank"
        )
        assert "payment_bank_details" in result["matched_signals"]

    def test_payment_bank_details_not_enough(self) -> None:
        result = weighted_invoice_heuristic("Beneficiary Name: ACME Bank")
        assert "payment_bank_details" not in result["matched_signals"]

    def test_part_number_line_item(self) -> None:
        result = weighted_invoice_heuristic("CAT ABC123")
        assert "part_number_line_item" in result["matched_signals"]

    def test_customer_contact_block(self) -> None:
        result = weighted_invoice_heuristic(
            "Contact: John Doe\nTelephone: 555-0100"
        )
        assert "customer_contact_block" in result["matched_signals"]

    def test_customer_contact_block_not_enough(self) -> None:
        result = weighted_invoice_heuristic("Email Address: john@test.com")
        assert "customer_contact_block" not in result["matched_signals"]

    def test_financial_account_reference(self) -> None:
        result = weighted_invoice_heuristic("FIN: 1234567")
        assert "financial_account_reference" in result["matched_signals"]

    def test_amount_due_matches_total_section(self) -> None:
        result = weighted_invoice_heuristic("Amount Due: $500")
        assert "invoice_total_section" in result["matched_signals"]

    def test_total_invoice_amount_matches_total_section(self) -> None:
        result = weighted_invoice_heuristic("Total Invoice Amount: $1000")
        assert "invoice_total_section" in result["matched_signals"]
