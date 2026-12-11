"""Spot TDS in a short payment.

When a customer pays less than an invoice (they deducted TDS) or we pay a supplier less than a bill (we
deducted TDS), the shortfall is compared with the TDS rates applied to the bill's TAXABLE value, the way
the deductor works it out. A close match is offered to the user as a question; nothing is booked without
their confirmation, and a shortfall that matches no rate is treated as an ordinary part payment.

Pure functions, no database access.
"""
from __future__ import annotations

from datetime import date
from typing import Any, Dict, List, Optional

# Section -> (label, ledger code used for TDS Payable on the purchase side)
SECTIONS: Dict[str, Dict[str, str]] = {
    "194C": {"label": "Contractors", "payable": "2201"},
    "194J": {"label": "Professional / technical fees", "payable": "2202"},
    "194I": {"label": "Rent", "payable": "2203"},
    "194H": {"label": "Commission / brokerage", "payable": "2204"},
}
PAYABLE_FALLBACK = "2200"          # TDS Payable (general)
RECEIVABLE_CODE = "1250"           # TDS Receivable / Advance Tax
MAX_SHARE_OF_TAXABLE = 0.30        # no TDS rate comes close to this; anything bigger is not TDS
ROUNDING = 1.01                    # TDS is rounded to the nearest rupee, so allow a rupee of difference

# Built-in rates (percent) used when the Tax rules screen has no value.
_FALLBACK_RATES: Dict[str, List[float]] = {
    "194C": [1.0, 2.0],
    "194J": [10.0, 2.0],
    "194I": [10.0, 2.0],
    "194H": [2.0],
}


def _on(value: Any) -> Optional[date]:
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def rates_for(section: str, on_date: Any = None) -> List[float]:
    """TDS rates (percent) in force for a section on a date: Tax rules first, else the built-in list."""
    on = _on(on_date) or date.today()
    found: List[float] = []
    if section in ("194C", "194J", "194I"):
        try:
            from backend.statutory_rules import rule
            cfg = rule(f"tds.{section}", on) or {}
            found = sorted({round(float(v) * 100, 4) for k, v in cfg.items()
                            if str(k).startswith("rate_") and 0 < float(v) < 1}, reverse=True)
        except Exception:
            found = []
    if section == "194H":
        found = [5.0] if on < date(2024, 10, 1) else [2.0]      # 5% until 30 Sep 2024, 2% from 1 Oct 2024
    return found or list(_FALLBACK_RATES.get(section, []))


def payable_code(section: str) -> str:
    return SECTIONS.get(section, {}).get("payable", PAYABLE_FALLBACK)


def detect(taxable: float, due: float, amount: float, on_date: Any = None) -> Dict[str, Any]:
    """The TDS sections whose rate explains the gap between what was due and what was paid.

    `due` is what the document still needs; `amount` is what is being paid now. Closest match first.
    """
    taxable, due, amount = round(float(taxable or 0), 2), round(float(due or 0), 2), round(float(amount or 0), 2)
    shortfall = round(due - amount, 2)
    out: Dict[str, Any] = {"shortfall": shortfall, "taxable": taxable, "matches": []}
    if taxable <= 0 or amount <= 0 or shortfall < 1.0 or shortfall > taxable * MAX_SHARE_OF_TAXABLE:
        return out
    for section in SECTIONS:
        for rate in rates_for(section, on_date):
            expected = round(taxable * rate / 100)                 # TDS is deducted in whole rupees
            exact = round(taxable * rate / 100, 2)
            gap = min(abs(shortfall - expected), abs(shortfall - exact))
            if gap <= ROUNDING:
                out["matches"].append({
                    "section": section, "label": SECTIONS[section]["label"], "rate": rate,
                    "expected": float(expected), "gap": round(gap, 2),
                    "share_of_taxable": round(shortfall / taxable * 100, 2),
                })
    out["matches"].sort(key=lambda m: (m["gap"], -m["rate"]))
    return out


def verify(taxable: float, due: float, amount: float, tds_amount: float, section: str, on_date: Any = None) -> Dict[str, Any]:
    """Re-check a TDS split the user confirmed. Raises ValueError (message shown to the user) if it does not hold."""
    section = (section or "").strip().upper()
    if section not in SECTIONS:
        raise ValueError("Choose the TDS section (194C, 194J, 194I or 194H).")
    tds_amount = round(float(tds_amount or 0), 2)
    if tds_amount <= 0:
        raise ValueError("TDS amount must be greater than zero.")
    res = detect(taxable, due, amount, on_date)
    if abs(round(float(amount) + tds_amount, 2) - round(float(due), 2)) > 0.01:
        raise ValueError("Payment plus TDS must equal what is due on the document. Otherwise record it as a part payment.")
    hit = next((m for m in res["matches"] if m["section"] == section), None)
    if not hit:
        raise ValueError(f"₹{tds_amount:,.2f} does not match the {section} rate on the taxable value. Record it as a part payment instead.")
    return hit


def verify_manual(due: float, amount: float, tds_amount: float, section: str) -> None:
    """TDS typed in on a receipt: the customer's own figure may differ from the standard rate (lower-deduction
    certificate, rounding, a different base), so only the arithmetic is checked. Raises ValueError (shown to the user)."""
    section = (section or "").strip().upper()
    if section not in SECTIONS:
        raise ValueError("Choose the TDS section (194C, 194J, 194I or 194H).")
    if float(tds_amount or 0) <= 0:
        raise ValueError("TDS amount must be greater than zero.")
    if round(float(amount) + float(tds_amount), 2) > round(float(due), 2) + 0.01:
        raise ValueError("Amount received plus TDS is more than what is due on this invoice.")
