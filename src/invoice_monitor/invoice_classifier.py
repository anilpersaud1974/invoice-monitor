from __future__ import annotations

import logging
import re
from typing import Any

import requests

from .config import Settings

logger = logging.getLogger(__name__)

CLASSIFIER_SYSTEM_PROMPT = (
    "You are a document classifier. "
    "Determine whether the given PDF content appears to be an invoice. "
    "Respond with strict JSON only, no other text."
)


def _build_user_prompt(filename: str, extracted_text: str) -> str:
    text_excerpt = extracted_text[:2000] if extracted_text else "[no text extracted]"
    return (
        f"Analyze this PDF:\n\n"
        f"Filename: {filename}\n"
        f"Extracted text (truncated):\n{text_excerpt}\n\n"
        f"Is this an invoice? Respond with JSON:\n"
        f'{{"is_invoice": true/false, "confidence": 0-100, '
        f'"reason": "...", "signals": ["..."]}}'
    )


def _parse_llm_response(content: str) -> dict[str, Any]:
    lower = content.lower()

    is_invoice = bool(re.search(r'"is_invoice"\s*:\s*true', lower))

    confidence = 0
    m = re.search(r'"confidence"\s*:\s*(\d+)', lower)
    if m:
        confidence = min(int(m.group(1)), 100)

    reason = ""
    m = re.search(r'"reason"\s*:\s*"([^"]*)"', content)
    if m:
        reason = m.group(1)

    signals: list[str] = []
    m = re.search(r'"signals"\s*:\s*\[(.*?)\]', content, re.DOTALL)
    if m:
        signals = re.findall(r'"([^"]*)"', m.group(1))

    return {
        "is_invoice": is_invoice,
        "confidence": confidence,
        "reason": reason,
        "signals": signals,
    }


def classify_invoice(
    filename: str,
    extracted_text: str,
    config: Settings,
) -> dict[str, Any]:
    user_prompt = _build_user_prompt(filename, extracted_text)
    payload: dict[str, Any] = {
        "model": config.local_llm_model,
        "messages": [
            {"role": "system", "content": CLASSIFIER_SYSTEM_PROMPT},
            {"role": "user", "content": user_prompt},
        ],
        "stream": False,
        "options": {"temperature": 0.1},
    }
    logger.debug("Prompt for %s:\n%s", filename, user_prompt)
    resp = requests.post(
        f"{config.local_llm_endpoint}/api/chat",
        json=payload,
        timeout=config.local_llm_timeout_seconds,
    )
    resp.raise_for_status()
    data: dict[str, Any] = resp.json()
    content: str = data.get("message", {}).get("content", "")
    result: dict[str, Any] = _parse_llm_response(content)
    return result
