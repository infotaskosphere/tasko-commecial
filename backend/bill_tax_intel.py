"""Tax intelligence for a purchase bill that has just been read.

What the reader already returns is the header of the bill (parties, number, date, amounts). This adds the three
things an accountant fills in by hand before booking it:

  * HSN / SAC codes - read from the text, labelled ("HSN: 8471") or from an HSN/SAC column of the item table.
  * The GST rate - worked out from the amounts, cross-checked with the rate printed on the bill, with mixed-rate
    bills flagged instead of being forced onto one slab.
  * The TDS section, rate and amount to deduct - chosen from the SAC family and the wording of the bill, the payee's
    type taken from the PAN inside their GSTIN, and the year's payments to that supplier from your books.

Nothing here posts anything: it is a suggestion shown in the editable preview. Anything it cannot decide safely is
marked `requires_review` rather than guessed, which matters most for TDS (a wrong rate is a notice later).
"""
from __future__ import annotations

import logging
import re
from collections import Counter
from datetime import date
from typing import Any, Dict, List, Optional

logger = logging.getLogger("bill_tax_intel")

# ── HSN / SAC ────────────────────────────────────────────────────────────────
_LABELLED = re.compile(r"(?i)\b(?:hsn|sac)\b(?:\s*/\s*(?:hsn|sac))?(?:\s*(?:code|no\.?|number))?\s*[:.\-#]*\s*(\d{4,8})(?![\d.])")
_HEADER = re.compile(r"(?i)\b(?:hsn|sac)\b")
_CODE_TOKEN = re.compile(r"(?<![\d.,/%-])(\d{8}|\d{6}|\d{4})(?![\d.,/%-])")
_MONEY = re.compile(r"\d[\d,]*\.\d{1,2}")


def valid_hsn_sac(code: str) -> bool:
    """4, 6 or 8 digits, chapter 01-99. (SAC are 6 digits starting 99; 2-digit codes are not accepted on invoices
    of the size this reader sees.)"""
    return bool(code) and code.isdigit() and len(code) in (4, 6, 8) and code[:2] != "00"


def code_kind(code: str) -> str:
    return "SAC" if code.startswith("99") else "HSN"


def find_hsn_sac(text: str) -> List[Dict[str, Any]]:
    """Every distinct HSN/SAC on the bill, most used first: [{code, kind, count}]."""
    counts: Counter = Counter()
    order: Dict[str, int] = {}

    def add(code: str) -> None:
        if valid_hsn_sac(code):
            counts[code] += 1
            order.setdefault(code, len(order))

    lines = [ln for ln in (text or "").splitlines() if ln.strip()]
    for ln in lines:
        for m in _LABELLED.finditer(ln):
            add(m.group(1))
    # An HSN/SAC *column*: a header line naming it, then item rows (a row has an amount; an address line does not).
    for i, ln in enumerate(lines):
        if _HEADER.search(ln) and not _LABELLED.search(ln):
            for row in lines[i + 1:i + 41]:
                if not _MONEY.search(row):
                    continue
                m = _CODE_TOKEN.search(row)
                if m:
                    add(m.group(1))
    return [{"code": c, "kind": code_kind(c), "count": n}
            for c, n in sorted(counts.items(), key=lambda kv: (-kv[1], order[kv[0]]))]


# ── GST rate ─────────────────────────────────────────────────────────────────
_BUILTIN_SLABS = (0.0, 0.1, 0.25, 1.5, 3.0, 5.0, 12.0, 18.0, 28.0, 40.0)
_RATE_A = re.compile(r"(?i)\b(cgst|sgst|utgst|igst)\b[^%\d\n]{0,24}?(\d{1,2}(?:\.\d{1,2})?)\s*%")
_RATE_B = re.compile(r"(?i)(\d{1,2}(?:\.\d{1,2})?)\s*%\s*\(?\s*(cgst|sgst|utgst|igst)\b")


def slabs_on(on_date: Any = None) -> tuple:
    """GST slabs in force on a date (Tax rules & law updates), else the built-in list."""
    try:
        from backend.statutory_rules import rule
        rates = rule("gst.valid_rates", on_date)
        if rates:
            return tuple(float(r) for r in rates)
    except Exception:
        pass
    return _BUILTIN_SLABS


def rate_from_amounts(taxable: float, total_gst: float, slabs: tuple) -> Optional[float]:
    """The slab the amounts correspond to, or None for a zero-value or odd (mixed-rate / misread) bill."""
    try:
        taxable, total_gst = float(taxable or 0), float(total_gst or 0)
    except (TypeError, ValueError):
        return None
    if taxable <= 0 or total_gst < 0:
        return None
    raw = total_gst / taxable * 100
    best = min(slabs, key=lambda s: abs(s - raw))
    return float(best) if abs(best - raw) <= max(0.35, 1.5 / taxable * 100) else None


def printed_rates(text: str) -> List[float]:
    """GST rates printed on the bill, each as the total rate of that line/band (9% CGST + 9% SGST = 18)."""
    comp: Dict[str, List[float]] = {"c": [], "s": [], "i": []}
    for m in _RATE_A.finditer(text or ""):
        comp[_bucket(m.group(1))].append(float(m.group(2)))
    for m in _RATE_B.finditer(text or ""):
        comp[_bucket(m.group(2))].append(float(m.group(1)))
    out = set(comp["i"])
    n = min(len(comp["c"]), len(comp["s"]))
    for k in range(n):
        out.add(round(comp["c"][k] + comp["s"][k], 2))
    return sorted(out)


def _bucket(name: str) -> str:
    n = name.lower()
    return "c" if n == "cgst" else ("i" if n == "igst" else "s")


def _w(field: str, code: str, severity: str, message: str) -> Dict[str, str]:
    return {"field": field, "code": code, "severity": severity, "message": message}


def clean_line_items(items: Any, slabs: tuple) -> List[Dict[str, Any]]:
    """The AI's line items made safe: numbers as floats, HSN/SAC digits only, a rate only when it is a real slab."""
    out: List[Dict[str, Any]] = []
    for it in items if isinstance(items, list) else []:
        if not isinstance(it, dict):
            continue
        code = re.sub(r"\D", "", str(it.get("hsn_sac") or ""))
        try:
            rate = float(it.get("gst_rate")) if it.get("gst_rate") not in (None, "") else None
        except (TypeError, ValueError):
            rate = None
        out.append({
            "description": str(it.get("description") or "").strip()[:200],
            "hsn_sac": code if valid_hsn_sac(code) else "",
            "quantity": _num(it.get("quantity")), "unit": str(it.get("unit") or "").strip()[:12],
            "rate": _num(it.get("rate")), "taxable_amount": _num(it.get("taxable_amount")),
            "gst_rate": rate if rate is not None and any(abs(rate - s) < 0.01 for s in slabs) else None,
        })
    return [i for i in out if i["description"] or i["taxable_amount"]]


def _num(v: Any) -> float:
    try:
        return round(float(str(v).replace(",", "")), 4)
    except (TypeError, ValueError):
        return 0.0


def analyse(result: Dict[str, Any], text: str) -> Dict[str, Any]:
    """HSN/SAC, GST rate and rate bands for a read bill, plus the warnings that go with them."""
    on = result.get("invoice_date") or None
    slabs = slabs_on(on)
    warnings: List[Dict[str, str]] = []
    taxable, gst = float(result.get("taxable_amount") or 0), float(result.get("total_gst") or 0)

    codes = find_hsn_sac(text)
    items = clean_line_items(result.get("line_items"), slabs)
    for it in items:                                   # codes the AI read from item rows join the text ones
        if it["hsn_sac"] and not any(c["code"] == it["hsn_sac"] for c in codes):
            codes.append({"code": it["hsn_sac"], "kind": code_kind(it["hsn_sac"]), "count": 1})
    ai_code = re.sub(r"\D", "", str(result.get("hsn_sac") or ""))
    if valid_hsn_sac(ai_code) and not any(c["code"] == ai_code for c in codes):
        codes.append({"code": ai_code, "kind": code_kind(ai_code), "count": 1})

    amount_rate = rate_from_amounts(taxable, gst, slabs)
    shown = printed_rates(text)
    mixed = len([s for s in shown if s > 0]) > 1 or len({i["gst_rate"] for i in items if i["gst_rate"] is not None}) > 1
    rate, source = (amount_rate, "amounts") if amount_rate is not None else (None, None)
    if rate is None and len(shown) == 1 and shown[0] in slabs:
        rate, source = shown[0], "printed"
    if mixed:
        rate, source = None, "mixed"
        warnings.append(_w("total_gst", "mixed_rate", "info",
                           "This bill has more than one GST rate (" + ", ".join(f"{r:g}%" for r in (shown or sorted({i['gst_rate'] for i in items if i['gst_rate'] is not None}))) +
                           "). Book it with the correct split, not one rate."))
    elif amount_rate is not None and len(shown) == 1 and abs(shown[0] - amount_rate) > 0.01 and shown[0] in slabs:
        warnings.append(_w("total_gst", "rate_mismatch", "warn",
                           f"The GST amount works out to {amount_rate:g}% but the bill prints {shown[0]:g}%. One of them was misread."))
    if gst == 0 and taxable > 0 and not mixed:
        rate, source = 0.0, "amounts"

    breakup: List[Dict[str, Any]] = []
    by_rate: Dict[Optional[float], float] = {}
    for it in items:
        by_rate[it["gst_rate"]] = by_rate.get(it["gst_rate"], 0.0) + it["taxable_amount"]
    for r, amt in sorted(by_rate.items(), key=lambda kv: (kv[0] is None, kv[0] or 0)):
        breakup.append({"gst_rate": r, "taxable_amount": round(amt, 2), "gst_amount": round(amt * r / 100, 2) if r is not None else None})
    if items and taxable > 0:
        # freight or a discount printed apart from the items is part of the taxable value, not of the items
        line_sum = round(sum(i["taxable_amount"] for i in items) + sum(float(c.get("amount") or 0) for c in result.get("charges") or []), 2)
        if line_sum > 0 and abs(line_sum - taxable) > max(1.0, taxable * 0.005):
            warnings.append(_w("taxable_amount", "lines_not_total", "warn",
                               f"The item lines add up to ₹{line_sum:,.2f} but the taxable value is ₹{taxable:,.2f}. Check for a missed or doubled line."))

    if gst > 0 and not codes:
        warnings.append(_w("hsn_sac", "hsn_missing", "info", "No HSN/SAC code was found on this bill. Add it (needed for the GST return's HSN summary and ITC claim)."))
    return {
        "hsn_sac": codes, "primary_hsn_sac": codes[0]["code"] if codes else "",
        "gst_rate": rate, "rate_source": source, "printed_rates": shown, "mixed_rate": mixed,
        "line_items": items, "rate_breakup": breakup, "warnings": warnings,
    }


# ── TDS ──────────────────────────────────────────────────────────────────────
# SAC families (first 4-5 digits) -> (section, nature). Checked longest prefix first, so advertising (99836...) is
# a 194C contract even though 9983 as a whole is professional/technical services.
_SAC_SECTION = {
    "99836": ("194C", "Advertising contract"), "99851": ("194C", "Manpower supply"), "99852": ("194C", "Security / investigation"),
    "99853": ("194C", "Cleaning / housekeeping"), "99854": ("194C", "Packaging"), "99859": ("194C", "Support services"),
    "9954": ("194C", "Construction / works contract"), "9987": ("194C", "Maintenance and repair"),
    "9988": ("194C", "Job work / manufacturing service"), "9989": ("194C", "Printing / publishing"),
    "9965": ("194C", "Goods transport"), "9967": ("194C", "Transport support services"), "9968": ("194C", "Courier / postal"),
    "9982": ("194J", "Legal and accounting services"), "9983": ("194J", "Professional / technical / business services"),
    "9984": ("194J", "Telecom / information services"),
    "9972": ("194I", "Renting of land or building"), "9973": ("194I", "Renting of machinery / equipment"),
}
_KEYWORDS = [
    ("194I", "Rent", re.compile(r"(?i)\b(rent|rental|lease rent|licence fee|license fee)\b")),
    ("194H", "Commission / brokerage", re.compile(r"(?i)\b(commission|brokerage)\b")),
    ("194J", "Professional / technical fees", re.compile(r"(?i)\b(professional fees?|consultan\w*|legal fees?|advocate|chartered accountant|audit fees?|architect|technical services?|royalty|retainer)\b")),
    ("194C", "Contract work", re.compile(r"(?i)\b(contractor|job work|labou?r charges|transport\w*|freight|catering|housekeeping|security services|advertis\w*|printing)\b")),
]
_NO_TDS_DOCS = {"utility_bill", "receipt", "credit_note"}
_SECTION_LABEL = {"194C": "Contractors (194C)", "194J": "Professional / technical fees (194J)", "194I": "Rent (194I)",
                  "194H": "Commission / brokerage (194H)"}
_PAN_TYPE = {"P": "individual", "H": "individual"}      # everyone else (company, firm, LLP, AOP, trust ...) pays the 'others' rate
_COMPANY_WORDS = re.compile(r"(?i)\b(pvt|private|limited|ltd|llp|corporation|company|inc)\b")


def tds_section_hint(result: Dict[str, Any], text: str = "") -> Optional[Dict[str, Any]]:
    """Which TDS section this bill most likely falls under, and why. None when no TDS is expected."""
    if str(result.get("document_type") or "") in _NO_TDS_DOCS:
        return None
    sup_g = str(result.get("supplier_gstin") or "").upper()
    if sup_g and not re.fullmatch(r"\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]", sup_g):
        sup_g = ""                                       # OIDAR / foreign ids carry no PAN
    hsn = [c["code"] for c in (result.get("tax_intel") or {}).get("hsn_sac", [])] or [c["code"] for c in find_hsn_sac(text)]
    from_sac = None
    for code in hsn:
        for n in (5, 4):
            hit = _SAC_SECTION.get(code[:n])
            if hit and code_kind(code) == "SAC":
                from_sac = (hit[0], hit[1], code)
                break
        if from_sac:
            break
    hay = " ".join([str(result.get("supplier_name") or ""), text[:6000]])
    from_kw = next(((s, n) for s, n, rx in _KEYWORDS if rx.search(hay)), None)
    if from_sac and from_kw and from_kw[0] == from_sac[0]:
        return {"section": from_sac[0], "nature": from_sac[1], "confidence": 0.95, "reason": f"SAC {from_sac[2]} ({from_sac[1]}) and the wording of the bill agree."}
    if from_sac:
        return {"section": from_sac[0], "nature": from_sac[1], "confidence": 0.85, "reason": f"SAC {from_sac[2]} is {from_sac[1].lower()}."}
    if from_kw:
        return {"section": from_kw[0], "nature": from_kw[1], "confidence": 0.65, "reason": f"The bill mentions {from_kw[1].lower()}; no SAC code confirms it."}
    return None


def deductee_type(supplier_gstin: str, supplier_name: str) -> Optional[str]:
    """'individual' or 'company' (the 'others' rate), from the PAN inside the GSTIN, else from the name; None if unknown."""
    g = str(supplier_gstin or "").upper()
    if len(g) == 15 and g[5].isalpha():
        return _PAN_TYPE.get(g[5], "company")
    if _COMPANY_WORDS.search(str(supplier_name or "")):
        return "company"
    return None


def _fy_bounds(on: str) -> tuple:
    d = date.fromisoformat(on[:10])
    start = d.year if d.month >= 4 else d.year - 1
    return f"{start}-04-01", f"{start + 1}-03-31"


async def suggest_tds(db: Any, company_id: str, result: Dict[str, Any], text: str = "") -> Optional[Dict[str, Any]]:
    """TDS to consider on this bill: section, rate, amount, with the reason. Needs the bill date and a company
    (the year's earlier payments to the supplier come from that company's books)."""
    hint = tds_section_hint(result, text)
    if not hint:
        return None
    out: Dict[str, Any] = {**hint, "label": _SECTION_LABEL.get(hint["section"], hint["section"]), "applicable": False,
                           "rate": None, "amount": 0.0, "requires_review": True}
    on = str(result.get("invoice_date") or "")
    taxable = float(result.get("taxable_amount") or 0)
    if hint["section"] not in ("194C", "194J", "194I"):
        out["note"] = "Finix has no rate/threshold configured for this section yet - work out the deduction by hand."
        return out
    if not on or taxable <= 0:
        out["note"] = "Needs the invoice date and taxable value to decide."
        return out
    prior = 0.0
    try:
        lo, hi = _fy_bounds(on)
        gstin = str(result.get("supplier_gstin") or "").upper()
        q: Dict[str, Any] = {"company_id": company_id, "invoice_date": {"$gte": lo, "$lte": hi}}
        q["supplier_gstin" if gstin else "supplier_name"] = gstin or result.get("supplier_name")
        for b in await db.purchase_invoices.find(q, {"_id": 0}).to_list(5000):
            if b.get("status") == "cancelled":
                continue
            prior += float(b.get("taxable_amount") or b.get("taxable_value") or (float(b.get("grand_total") or 0) - float(b.get("total_gst") or 0)))
    except Exception:
        logger.exception("Could not total this year's payments to the supplier")
    entity = deductee_type(result.get("supplier_gstin") or "", result.get("supplier_name") or "")
    try:
        from backend.accounting_ai.tds_engine import TDSEngine
        calc = TDSEngine.evaluate_tds(
            account_code="", taxable_value=taxable, cumulative_vendor_annual_spend=round(prior, 2), transaction_date=on,
            section=hint["section"], deductee_type=entity or "individual",
            pan_available=True if re.fullmatch(r"\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]", str(result.get("supplier_gstin") or "").upper()) else None)
    except Exception:
        logger.exception("TDS engine failed")
        out["note"] = "Could not compute the amount - check the section and rate by hand."
        return out
    out.update({"applicable": bool(calc.get("applicable")), "rate": calc.get("rate"), "amount": calc.get("deduction_amount") or 0.0,
                "requires_review": bool(calc.get("requires_review")) or entity is None or hint["confidence"] < 0.8,
                "paid_earlier_this_year": round(prior, 2), "deductee_type": entity or "unknown", "engine_reason": calc.get("reason"),
                "statutory_reference": calc.get("statutory_reference")})
    if entity is None:
        out["note"] = "Supplier type is unknown (no GSTIN/PAN), so the individual rate was assumed. Confirm it."
    return out
