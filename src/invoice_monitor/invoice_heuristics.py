from __future__ import annotations

import re
from typing import Any

SIGNAL_DEFS: list[dict[str, Any]] = [
    {
        "signal": "invoice_label",
        "match_type": "regex",
        "patterns": [
            r"\bservice invoice\b",
            r"\bparts invoice\b",
            r"\binvoice\s*:",
            r"\b[a-z0-9&., \-]{0,30}\binvoice\b",
            r"\b(?:invoiced|lnvoiced)\s+to\b",
        ],
        "weight": 25,
    },
    {
        "signal": "invoice_number_pattern_observed",
        "match_type": "regex",
        "patterns": [
            r"\bscinv[-_ ]?\d{4,}\b",
            r"\binv[-_ ]?\d{4,}\b",
            r"\binv[-_ ]?\d[\d _-]{3,}\b",
        ],
        "weight": 15,
    },
    {
        "signal": "invoice_date_label",
        "match_type": "regex",
        "patterns": [
            r"\binvoice date\b",
        ],
        "weight": 10,
    },
    {
        "signal": "customer_billing_section",
        "match_type": "regex",
        "patterns": [
            r"\bsold to\b",
            r"\binvoiced to\b",
            r"\blnvoiced to\b",
            r"\binvoice account\b",
        ],
        "weight": 12,
    },
    {
        "signal": "customer_order_reference",
        "match_type": "regex",
        "patterns": [
            r"\bcustomer'?s ponumber\b",
            r"\bcustomer requisition po\b",
            r"\bcustomer requisition\b",
            r"\bcustomer reference\b",
        ],
        "weight": 9,
    },
    {
        "signal": "payment_or_terms",
        "match_type": "regex",
        "patterns": [
            r"\bpayment per\b",
            r"\bpaymentterms\b",
            r"\bnet\s*\d+\s*days\b",
            r"\bpayment\b",
        ],
        "weight": 8,
    },
    {
        "signal": "sales_or_fulfillment_reference",
        "match_type": "regex",
        "patterns": [
            r"\bservice call number\b",
            r"\bsales order\b",
            r"\bpacking slip\b",
        ],
        "weight": 7,
    },
    {
        "signal": "line_item_structure",
        "match_type": "keyword_group",
        "patterns": [
            r"\bquantity\b",
            r"\bunit\b",
            r"\bsales price\b",
            r"\bamount\b",
            r"\bwarehouse\b",
            r"\bshipvia\b",
        ],
        "min_matches": 2,
        "weight": 10,
    },
    {
        "signal": "invoice_total_section",
        "match_type": "regex",
        "patterns": [
            r"\bsub total\b",
            r"\btotalinv\.?\s*amount\b",
            r"\btotal\s*inv\.?\s*amount\b",
            r"\btotal\s*invoice\s*amount\b",
            r"\bsegment parts total\b",
            r"\bsegment\s*\d+\s*total\b",
            r"\bamount due\b",
        ],
        "weight": 8,
    },
    {
        "signal": "currency_label",
        "match_type": "regex",
        "patterns": [
            r"\bcurrency\b",
        ],
        "weight": 5,
    },
    {
        "signal": "financial_account_reference",
        "match_type": "regex",
        "patterns": [
            r"\bfin\s*:\s*\d{6,}\b",
        ],
        "weight": 4,
    },
    {
        "signal": "customer_contact_block",
        "match_type": "keyword_group",
        "patterns": [
            r"\bcontact\b",
            r"\btelephone\b",
            r"\bemail address\b",
        ],
        "min_matches": 2,
        "weight": 5,
    },
    {
        "signal": "parts_invoice_totals",
        "match_type": "regex",
        "patterns": [
            r"\btotal weight\b",
            r"\btotal lines\b",
        ],
        "weight": 6,
    },
    {
        "signal": "tax_vat_label",
        "match_type": "regex",
        "patterns": [
            r"\bvat\b",
            r"\btax\b",
            r"\bbtw\b",
            r"\bincl\.?\s*btw\b",
            r"\binlc\s+btw\b",
        ],
        "weight": 6,
    },
    {
        "signal": "payment_bank_details",
        "match_type": "keyword_group",
        "patterns": [
            r"\bwire transfer information\b",
            r"\bbeneficiary name\b",
            r"\bbeneficiary bank\b",
            r"\bswift\b",
            r"\bcorrespondent bank\b",
            r"\baccount info\b",
        ],
        "min_matches": 2,
        "weight": 8,
    },
    {
        "signal": "part_number_line_item",
        "match_type": "regex",
        "patterns": [
            r"\bcat\s+[a-z0-9]{2,}\d+[a-z0-9]*\b",
            r"\b\d+\s+cat\s+[a-z0-9]{4,}\b",
        ],
        "weight": 7,
    },
]

ANCHOR_SIGNALS: set[str] = {
    "invoice_label",
    "invoice_number_pattern_observed",
    "invoice_date_label",
    "customer_billing_section",
}


def weighted_invoice_heuristic(text: str) -> dict[str, Any]:
    if not text.strip():
        return {
            "score": 0,
            "classification": "not_invoice",
            "matched_signals": [],
        }

    lower = text.lower()
    total = 0
    matched: list[str] = []

    for sd in SIGNAL_DEFS:
        if sd["match_type"] == "regex":
            if any(re.search(p, lower) for p in sd["patterns"]):
                total += sd["weight"]
                matched.append(sd["signal"])
        elif sd["match_type"] == "keyword_group":
            count = sum(1 for p in sd["patterns"] if re.search(p, lower))
            if count >= sd["min_matches"]:
                total += sd["weight"]
                matched.append(sd["signal"])

    score = min(total, 100)

    matched_set = set(matched)
    if score >= 80 and matched_set & ANCHOR_SIGNALS:
        classification = "invoice"
    elif score >= 45:
        classification = "probable_invoice"
    else:
        classification = "not_invoice"

    return {
        "score": score,
        "classification": classification,
        "matched_signals": matched,
    }
