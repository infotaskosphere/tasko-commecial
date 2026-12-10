"""AI suggestions of the ledger head for bank parties no rule recognises.

Only SUGGESTIONS: the head is pre-filled on the Classify by party screen with a confidence tag and a short
reason, and nothing is posted until a person applies it. What leaves the server is the cleaned narration text,
the direction, the line count and the total for each party, plus the names of the company's ledger heads. No
account numbers, balances or personal identifiers are sent.

The model picks a head by its number in the list it was given (never an id of its own), so an answer that is
not one of the offered heads is simply dropped.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
from datetime import datetime, timezone
from typing import Dict, List, Optional

logger = logging.getLogger("bank_ai_suggest")

BATCH = 30            # parties per model call
MIN_CONFIDENCE = 0.5  # weaker answers are not shown
_NEVER = {"1000", "1010", "9998"}   # cash, bank and the parking account are not classification targets


def _scrub(text: str) -> str:
    """Narration for the model: long digit runs (account / reference numbers) removed."""
    t = re.sub(r"\d{6,}", " ", str(text or ""))
    return re.sub(r"\s+", " ", t).strip()[:140]


def offered_heads(coa: List[dict], sales_booked: bool) -> List[dict]:
    """Heads the model may choose from: active ledgers except cash/bank/Suspense and, when invoices already book
    the sales, the Sales income heads (a receipt must settle the invoice, never be counted as sales again)."""
    out = []
    for a in coa:
        if not a.get("id") or a.get("is_active") is False:
            continue
        if str(a.get("code") or "") in _NEVER or a.get("type") == "suspense":
            continue
        if sales_booked and a.get("type") == "income" and (str(a.get("code") or "") == "4000" or a.get("sub_type") == "operating_income"):
            continue
        out.append(a)
    out.sort(key=lambda a: (str(a.get("code") or ""), str(a.get("name") or "")))
    return out


def build_prompt(batch: List[dict], heads: List[dict]) -> str:
    head_lines = "\n".join(f"{i}|{h.get('code', '')}|{h.get('name', '')}|{h.get('type', '')}" for i, h in enumerate(heads))
    items = [{"i": i, "direction": g["direction"], "narration": _scrub(g.get("sample") or g.get("party")),
              "lines": g.get("count"), "total": round(float(g.get("total") or 0))} for i, g in enumerate(batch)]
    return (
        "You are an Indian Chartered Accountant classifying bank statement parties into ledger heads.\n"
        "Choose, for each party, the ONE best ledger head from the numbered list (columns: number|code|name|type). "
        "Use the number only. A debit is money paid out, a credit is money received.\n"
        "Rules: never invent a head; if the narration does not tell you what the money was for, answer null with low "
        "confidence; money received from a customer or client belongs in Accounts Receivable, not income; payments to "
        "banks/NBFCs for loans are liabilities (EMI/loan repayment), not expenses, unless it is clearly interest or "
        "charges; GST, TDS, PF and ESI payments go to the matching statutory liability head; personal withdrawals by "
        "an owner go to a drawings head if one exists.\n"
        "Confidence is 0.0 to 1.0 and must be honest: use 0.9 or more only when the narration is unambiguous.\n\n"
        f"HEADS:\n{head_lines}\n\nPARTIES (JSON):\n{json.dumps(items, ensure_ascii=False)}\n\n"
        'Answer with JSON only: {"results":[{"i":<party i>,"head":<head number or null>,"confidence":<0-1>,"why":"<=12 words"}]}'
    )


def parse_answer(raw: str, batch: List[dict], heads: List[dict]) -> List[dict]:
    """Validated suggestions from the model's text: only offered heads, only confident enough."""
    if not raw:
        return []
    cleaned = re.sub(r"^```(?:json)?\s*", "", raw.strip())
    cleaned = re.sub(r"\s*```$", "", cleaned)
    try:
        data = json.loads(cleaned)
    except Exception:
        return []
    rows = data.get("results") if isinstance(data, dict) else data
    out = []
    for r in rows or []:
        try:
            gi, hi = int(r.get("i")), r.get("head")
            if hi is None:
                continue
            hi = int(hi)
            conf = float(r.get("confidence", 0))
        except Exception:
            continue
        if not (0 <= gi < len(batch) and 0 <= hi < len(heads)) or conf < MIN_CONFIDENCE:
            continue
        out.append({"group": batch[gi], "head": heads[hi], "confidence": round(min(conf, 0.99), 2),
                    "why": str(r.get("why") or "")[:120]})
    return out


async def _call_model(prompt: str) -> str:
    """One Gemini call (JSON out). Raises if the AI is not configured; the caller treats that as 'no suggestions'."""
    from backend.services.gemini_client import get_gemini_client
    from google.genai import types as genai_types
    client = get_gemini_client()

    def _go():
        cfg = genai_types.GenerateContentConfig(temperature=0.0, response_mime_type="application/json")
        return client.models.generate_content(model="gemini-2.5-flash", contents=[prompt], config=cfg)

    res = await asyncio.to_thread(_go)
    return getattr(res, "text", "") or ""


async def suggest_for_groups(db, company_id: str, groups: List[dict], coa: List[dict], sales_booked: bool) -> Dict[str, int]:
    """Ask the model about the parties still without any suggestion and remember its answers per company
    (`bank_party_ai`) so each party is asked once. Returns {"asked", "suggested", "available"}."""
    asked = suggested = 0
    available = True
    heads = offered_heads(coa, sales_booked)
    if not groups or not heads:
        return {"asked": 0, "suggested": 0, "available": True}
    now = datetime.now(timezone.utc).isoformat()
    for start in range(0, len(groups), BATCH):
        batch = groups[start:start + BATCH]
        try:
            raw = await _call_model(build_prompt(batch, heads))
        except Exception as exc:        # no key, no network, quota: classification simply stays manual
            logger.warning("AI suggestion unavailable: %s", exc)
            available = False
            break
        asked += len(batch)
        answered = set()
        for s in parse_answer(raw, batch, heads):
            g, h = s["group"], s["head"]
            flt = {"company_id": company_id, "key": g["key"], "direction": g["direction"]}
            fields = {"coa_account_id": h["id"], "label": h.get("name", ""), "confidence": s["confidence"], "why": s["why"], "updated_at": now}
            if await db.bank_party_ai.find_one(flt, {"_id": 0, "key": 1}):
                await db.bank_party_ai.update_one(flt, {"$set": fields})
            else:
                await db.bank_party_ai.insert_one({**flt, **fields, "created_at": now})
            answered.add((g["direction"], g["key"]))
            suggested += 1
        # parties the model could not place are remembered too, so they are not asked again on every visit
        for g in batch:
            if (g["direction"], g["key"]) in answered:
                continue
            flt = {"company_id": company_id, "key": g["key"], "direction": g["direction"]}
            if not await db.bank_party_ai.find_one(flt, {"_id": 0, "key": 1}):
                await db.bank_party_ai.insert_one({**flt, "coa_account_id": None, "label": "", "confidence": 0, "why": "", "created_at": now, "updated_at": now})
    return {"asked": asked, "suggested": suggested, "available": available}
