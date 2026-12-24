"""WhatsApp numbers written on a company's profile.

Several companies of one firm may list the same number. A company's people can then use that number (and its chats)
even though it was connected under another company of the SAME firm. Listing a number never reaches another firm's.
"""
from __future__ import annotations

import logging
import re
import time
from typing import Any, Dict, Iterable, List

logger = logging.getLogger(__name__)

_CACHE: Dict[tuple, tuple] = {}
_TTL = 30.0


def phone10(value: Any) -> str:
    return re.sub(r"\D", "", str(value or "").split("@")[0].split(":")[0])[-10:]


def clean_numbers(value: Any) -> List[str]:
    """A list, or text with commas / new lines, to unique numbers of 10 to 15 digits."""
    items = value if isinstance(value, (list, tuple)) else re.split(r"[,;\n/]+", str(value or ""))
    out: Dict[str, str] = {}
    for item in items:
        digits = re.sub(r"\D", "", str(item or ""))
        if 10 <= len(digits) <= 15:
            out.setdefault(digits[-10:], digits)
    return list(out.values())[:10]


async def shared_sessions(raw_db: Any, firm_ids: Iterable[str], company_id: str) -> Dict[str, str]:
    """{session_id: company that connected it} for the firm's numbers listed on this company."""
    others = sorted({str(i) for i in firm_ids or [] if i} - {str(company_id or "")})
    if not company_id or not others:
        return {}
    key = (str(company_id), tuple(others))
    hit = _CACHE.get(key)
    if hit and time.monotonic() - hit[0] < _TTL:
        return hit[1]
    found: Dict[str, str] = {}
    try:
        company = await raw_db["companies"].find_one({"id": company_id}, {"_id": 0, "whatsapp_numbers": 1})
        listed = {phone10(n) for n in (company or {}).get("whatsapp_numbers") or []} - {""}
        if listed:
            rows = await raw_db["whatsapp_sessions"].find(
                {"company_id": {"$in": others}}, {"_id": 0, "session_id": 1, "company_id": 1, "phone_number": 1}).to_list(100)
            found = {r["session_id"]: r["company_id"] for r in rows
                     if r.get("session_id") and phone10(r.get("phone_number")) in listed}
    except Exception:
        logger.warning("shared WhatsApp numbers could not be read", exc_info=True)
        return {}
    _CACHE[key] = (time.monotonic(), found)
    return found


def forget() -> None:
    _CACHE.clear()
