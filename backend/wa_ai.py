"""AI reading of WhatsApp messages for ChatPilot and Documents Depot.

Only the client's MESSAGE (and the names of the firm's own services, questions and document types) goes to the AI
service; no file, file name or client record does. The AI only picks from the firm's lists, so it cannot invent an
answer or a document. Any failure returns None and the keyword rules work as before.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from typing import Optional

logger = logging.getLogger(__name__)

TIMEOUT = 20
MAX_PER_HOUR = 400          # a ceiling on AI calls, so a flood of messages cannot run up the bill
_calls: list = []


def available() -> bool:
    from backend import whatsapp_lead_ai as ai

    return bool(ai._gemini_key() or ai._groq_key())


async def ask_json(prompt: str) -> Optional[dict]:
    from backend import whatsapp_lead_ai as ai

    if not available():
        return None
    now = time.monotonic()
    _calls[:] = [t for t in _calls if now - t < 3600]
    if len(_calls) >= MAX_PER_HOUR:
        return None
    _calls.append(now)
    gemini = (ai._gemini_key(), ai._call_gemini)
    groq = (ai._groq_key(), ai._call_groq)
    order = [gemini, groq] if ai._provider() == "gemini" else [groq, gemini]
    for key, call in order:
        if not key:
            continue
        try:
            data = ai._extract_json_text(await asyncio.wait_for(call(prompt), TIMEOUT))
            return data if isinstance(data, dict) else None
        except Exception as exc:
            logger.warning("wa_ai: the AI service did not answer: %s", type(exc).__name__)
    return None


def quoted(text: str) -> str:
    """The message as data inside the prompt."""
    return json.dumps(re.sub(r"\s+", " ", str(text or ""))[:600], ensure_ascii=False)
