"""Read a bank narration: channel, who the other party is, and a key that stays the same every month.

Banks wrap and truncate narrations ("UPI/DR/6708228178 69/M/S.SHRE/ICIC/s hreenathk/Paid-"), so exact
text never repeats. The party key is built from the stable part only (UPI id, NEFT remitter name,
card merchant, mandate biller) with digits, reference numbers and wrap spaces removed. Learning
(bank_accounts.learn_*) and matching use this key, so once a person classifies one line from a
party, every later line from that party is recognised.

Also: `suggest_category` maps common billers/merchants to a bookkeeping category (suggestion only).
"""
from __future__ import annotations

import re
from typing import Dict, Optional

_WS = re.compile(r"\s+")
_SPLIT_DIGITS = re.compile(r"\d[\d ]*\d|\d")


def _clean(text: str) -> str:
    t = str(text or "").replace("\n", " ")
    t = re.sub(r"^\s*(by|to)\s+(transfer|debit card|clearing|cash)\s*-\s*", "", t, flags=re.I)
    t = re.sub(r"^\s*(debit|credit)\s*-\s*", "", t, flags=re.I)
    t = t.strip(" -")
    return _WS.sub(" ", t).strip()


def _letters(text: str) -> str:
    return _WS.sub(" ", re.sub(r"[^a-z ]+", " ", str(text or "").lower())).strip()


def _squash(text: str) -> str:
    return re.sub(r"[^a-z0-9@.]+", "", str(text or "").lower())


def parse_narration(description: str, reference: str = "") -> Dict[str, Optional[str]]:
    """{"channel", "party", "key"}; key is None when nothing stable can be read."""
    raw = _WS.sub(" ", str(description or "")).strip()
    text = _clean(raw)
    low = text.lower()
    out: Dict[str, Optional[str]] = {"channel": None, "party": None, "key": None}
    if not text:
        return out

    m = re.match(r"upi\s*/\s*(dr|cr)\s*/", low)
    if m:
        out["channel"] = "upi"
        parts = text.split("/")
        # UPI/DR/<ref>/<name...>/<bank>/<vpa>/<note>: the last three are bank, vpa, note.
        body = parts[3:] if len(parts) > 3 else []
        # the reference can be wrapped over two fragments ("6708228178 69"); it has no slash, so parts[2] holds it
        if len(body) >= 4:
            name = "/".join(body[:-3])
            vpa = _squash(body[-2])
        elif len(body) >= 2:
            name = body[0]
            vpa = _squash(body[-2]) if len(body) >= 3 else ""
        else:
            name, vpa = "", ""
        name = _WS.sub(" ", name).strip()
        out["party"] = name or vpa or None
        stable = vpa if len(vpa) >= 4 and re.search(r"[a-z]", vpa) else _squash(name)
        out["key"] = f"upi:{stable}" if stable else None
        return out

    m = re.match(r"neft\s*\*", low) or re.match(r"rtgs\s*\*", low)
    if m:
        out["channel"] = low[:4].strip("*").strip()
        segs = [s for s in text.split("*") if s.strip()]
        name = segs[-1] if len(segs) >= 3 else ""
        name = re.sub(r"[-\s]+$", "", name)
        out["party"] = name or None
        letters = _letters(name)
        out["key"] = f"{out['channel']}:{letters}" if letters else None
        return out

    if low.startswith("imps"):
        out["channel"] = "imps"
        tail = re.sub(r"^imps\s*/\s*[\d ]+/?", "", text, flags=re.I)
        letters = _letters(tail)
        out["party"] = letters or None
        out["key"] = f"imps:{letters}" if letters else None
        return out

    m = re.search(r"\bothpg\b|\bpos\b|\becom\b|debit card", raw, re.I) or raw.lower().startswith("by debit card")
    if m:
        out["channel"] = "card"
        tail = re.sub(r"^.*?(othpg|pos|ecom)\s*", "", text, flags=re.I)
        letters = _letters(tail)
        out["party"] = letters or None
        out["key"] = f"card:{letters}" if letters else None
        return out

    if re.search(r"\b(ach\s?d[rc]?|nach|ecs|mandate|cmp)\b", low):
        out["channel"] = "mandate"
        letters = _letters(re.sub(r"\b(ach\s?d[rc]?|nach|ecs|cmp|mandate|debit|dr|si)\b", " ", low))
        out["party"] = letters or None
        out["key"] = f"mandate:{letters}" if letters else None
        return out

    letters = _letters(text)
    out["channel"] = "other"
    out["party"] = letters or None
    out["key"] = f"txt:{letters}" if len(letters) >= 4 else None
    return out


# ── Category suggestions (billers and merchants everyone has) ───────────────────────────────────
# (category, label, side, words that must appear in the narration, head keywords for the chart of accounts)
_CATEGORIES = [
    ("loan_emi", "Loan / EMI payment", "debit", ("bajaj finance", "bajaj fin", "hdfc ltd", "home loan", "loan emi", "emi ", "tata capital", "fullerton", "svc bank", "svcb"), ["loan", "emi", "bank loan"]),
    ("insurance", "Insurance premium", "debit", ("lic of india", "lic premium", "insurance", "star health", "icici lombard", "hdfc ergo", "niva bupa"), ["insurance"]),
    ("telecom", "Telephone / internet", "debit", ("vodafone", "airtel", "jio", "bsnl", "vi prepaid", "act fibernet", "hathway", "tata play"), ["telephone", "telecom", "internet", "mobile"]),
    ("software", "Software / subscription", "debit", ("spotify", "google", "microsoft", "adobe", "zoho", "notion", "canva", "openai", "anthropic", "aws", "amazon web", "github", "vercel", "godaddy", "hostinger", "zoom", "netflix"), ["software", "subscription", "computer", "it expense", "website"]),
    ("utilities", "Electricity / utilities", "debit", ("torrent power", "dgvcl", "uvvnl", "bescom", "mseb", "electricity", "water bill", "gas bill", "piped gas", "adani gas", "mahanagar gas"), ["electricity", "utilities", "power"]),
    ("govt_fees", "Government fee / tax payment", "debit", ("sbiepay", "ntrp pfm", "pfmscgamofsbi", "mca", "gst challan", "gstn", "income tax", "cbdt", "epfo", "esic", "traces"), ["government fee", "statutory", "filing fee", "roc fee", "fees and"]),
    ("fuel_travel", "Fuel / travel", "debit", ("petrol", "fuel", "irctc", "makemytrip", "redbus", "uber", "ola ", "indigo", "air india", "fastag", "hpcl", "bpcl", "iocl"), ["travel", "fuel", "conveyance"]),
    ("food", "Food / meals", "debit", ("zomato", "swiggy", "restaurant", "cafe", "hotel"), ["food", "meals", "staff welfare", "refreshment"]),
    ("salary", "Salary / staff payment", "debit", ("salary", "payroll", "stipend", "wages"), ["salary", "wages"]),
    ("rent", "Rent", "debit", ("rent",), ["rent"]),
    ("cash_withdrawal", "Cash withdrawal", "debit", ("atm wdl", "atm withdrawal", "cash wdl", "self cheque", "cash withdrawal"), ["cash"]),
    ("cash_deposit", "Cash deposit", "credit", ("cash deposit", "cdm", "cash dep"), ["cash"]),
    ("tax_refund", "Tax refund", "credit", ("refund", "income tax", "gst refund"), ["refund", "tax"]),
]


def suggest_category(description: str, debit: float, credit: float) -> Optional[Dict]:
    text = _WS.sub(" ", str(description or "").lower())
    side = "debit" if float(debit or 0) > 0 else "credit"
    for cat, label, cat_side, words, heads in _CATEGORIES:
        if cat_side == side and any(w in text for w in words):
            return {"category": cat, "label": label, "head_keywords": heads}
    return None
