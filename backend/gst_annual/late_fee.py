"""Late fee for filing GSTR-9 after the due date (section 47(2), CGST Act, as notified).

Per day and per head (CGST and SGST each), capped at a percentage of the turnover in the State or Union
territory. Slabs by aggregate turnover:
    up to Rs 5 crore         Rs 25 a day, cap 0.02 %
    Rs 5 to 20 crore         Rs 50 a day, cap 0.02 %
    above Rs 20 crore        Rs 100 a day, cap 0.25 %
No late fee applies to GSTR-9C. The slabs and caps are notification values: confirm them against the
current notification before paying, and edit the amount in Table 9 if the portal shows a different fee."""
from datetime import date
from typing import Any, Dict, Optional

CRORE = 1e7
SLABS = (  # (upper bound of aggregate turnover, per day per head, cap as fraction of turnover per head)
    (5 * CRORE, 25.0, 0.0002),
    (20 * CRORE, 50.0, 0.0002),
    (float("inf"), 100.0, 0.0025),
)


def due_date_for(fy_end_year: int) -> date:
    """GSTR-9 / 9C for a financial year are due on 31 December after the year ends."""
    return date(fy_end_year, 12, 31)


def compute_late_fee(aggregate_turnover: float, state_turnover: Optional[float], due: date, filed_on: date) -> Dict[str, Any]:
    days = max(0, (filed_on - due).days)
    base = float(state_turnover if state_turnover else aggregate_turnover or 0)
    per_day, cap_pct = next((d, c) for limit, d, c in SLABS if float(aggregate_turnover or 0) <= limit)
    cap = round(base * cap_pct, 2)
    per_head = round(min(days * per_day, cap), 2) if days else 0.0
    return {
        "due_date": due.isoformat(), "filed_on": filed_on.isoformat(), "days_late": days,
        "per_day_per_head": per_day, "cap_percent_per_head": round(cap_pct * 100, 2), "cap_per_head": cap,
        "cgst": per_head, "sgst": per_head, "total": round(per_head * 2, 2),
        "capped": bool(days and days * per_day > cap),
        "note": "Notified slabs: verify against the current notification. The fee is payable in cash through the electronic cash ledger.",
    }
