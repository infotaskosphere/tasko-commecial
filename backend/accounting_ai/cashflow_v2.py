"""13-week cash-flow forecast for a company, built from its own books.

The earlier forecast put every open invoice and bill into three buckets (30/60/90 days) at fixed collection rates.
That cannot say WHEN cash gets tight, ignores rent, salaries and EMIs that repeat every month, and ignores the GST,
TDS and PF that fall due on fixed dates. This one is week by week:

  money in   open invoices, each on the date THAT customer usually pays (their own history, else the company's),
             overdue ones spread over the coming weeks at a lower chance, plus new sales at the recent run-rate
  money out  open bills on their due dates; expense heads that repeat every month on their usual day; GST, TDS,
             PF/ESI/PT that are payable in the ledger on their statutory due dates; everything else at the recent
             monthly average
  cases      expected, low (customers pay later and less) and high (customers pay on time)

Estimates, not promises: the response lists every assumption so the number can be challenged.
"""
from __future__ import annotations

import calendar
import logging
import statistics
from collections import defaultdict
from datetime import date, timedelta
from typing import Any, Dict, List, Optional, Tuple

from backend.dependencies import db

logger = logging.getLogger("cashflow_v2")

WEEKS = 13
_NON_CASH = {"5800", "5900", "5950", "5960", "5970", "5700", "5720", "5740", "5105"}   # depreciation, round-off, tax, provisions, FX, write-offs
_GST_PAYABLE = ("2100", "2110", "2120", "2130", "2140", "2150")
_GST_INPUT = ("1200", "1210", "1220", "1230", "1240")
_TDS = ("2200", "2201", "2202", "2203", "2204", "2205", "2210")
_PF = ("2220", "2230", "2240")


def _f(v: Any) -> float:
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def _d(v: Any) -> Optional[date]:
    try:
        return date.fromisoformat(str(v)[:10]) if v else None
    except ValueError:
        return None


def _month_add(d: date, n: int) -> date:
    y, m = divmod(d.month - 1 + n, 12)
    return date(d.year + y, m + 1, 1)


def _on_day(month_start: date, day: int) -> date:
    return month_start.replace(day=min(day, calendar.monthrange(month_start.year, month_start.month)[1]))


def _key(name: Any) -> str:
    return "".join(ch for ch in str(name or "").lower() if ch.isalnum())


def _week(d: date, today: date) -> Optional[int]:
    """0 for today..+6 days. Overdue things land in week 0."""
    i = max((d - today).days, 0) // 7
    return i if i < WEEKS else None


def _stat_due_day(name: str, default: int) -> int:
    try:
        from backend.statutory_rules import rule
        v = rule(name, None)
        return int(v) if v else default
    except Exception:
        return default


async def collection_behaviour(company_id: str) -> Tuple[Dict[str, float], float, float]:
    """(days later than due that each customer paid, company median delay, company average days from invoice to cash)."""
    inv = {i["id"]: i for i in await db.invoices.find({"company_id": company_id}, {"_id": 0}).to_list(100000) if i.get("id")}
    paid: Dict[str, List[float]] = defaultdict(list)
    delays: List[float] = []
    lags: List[float] = []
    for p in await db.payments.find({"company_id": company_id}, {"_id": 0}).to_list(100000):
        i = inv.get(p.get("invoice_id"))
        pd, idate = _d(p.get("payment_date")), _d(i.get("invoice_date")) if i else None
        if not i or not pd or not idate:
            continue
        due = _d(i.get("due_date")) or idate + timedelta(days=30)
        delay = max(-30, min(120, (pd - due).days))
        paid[_key(i.get("client_name"))].append(delay)
        delays.append(delay)
        lags.append(max(0, (pd - idate).days))
    per_client = {k: statistics.median(v) for k, v in paid.items() if len(v) >= 2}
    return per_client, (statistics.median(delays) if len(delays) >= 3 else 0.0), (statistics.mean(lags) if len(lags) >= 3 else 30.0)


def recurring_heads(ledger: Any, today: date, months: int = 6) -> List[Dict[str, Any]]:
    """Expense heads that repeat: posted in at least 4 of the last 6 complete months with a steady amount."""
    first_of_this = today.replace(day=1)
    windows = [_month_add(first_of_this, -k) for k in range(months, 0, -1)]
    start, end = windows[0].isoformat(), (first_of_this - timedelta(days=1)).isoformat()
    by_head: Dict[str, Dict[str, Dict[str, Any]]] = defaultdict(lambda: defaultdict(lambda: {"amt": 0.0, "days": []}))
    names = {str(v.get("code")): v.get("name") for v in ledger.accounts.values() if v.get("code")}
    for l in ledger.lines:
        a = ledger.accounts.get(l.get("account_id")) or {}
        code = str(ledger.group_code(l.get("account_id")) or a.get("code") or "")
        if a.get("type") != "expense" or code in _NON_CASH:
            continue
        dt = ledger.entry_date.get(l.get("entry_id"), "")
        if not (start <= dt <= end):
            continue
        amt = _f(l.get("debit")) - _f(l.get("credit"))
        cell = by_head[code][dt[:7]]
        cell["amt"] += amt
        if amt > 0:
            cell["days"].append(int(dt[8:10]))
    out = []
    for code, cells in by_head.items():
        vals = [c["amt"] for c in cells.values() if c["amt"] > 0]
        if len(vals) < 4:
            continue
        med = statistics.median(vals)
        if med <= 0 or statistics.pstdev(vals) / (statistics.mean(vals) or 1) > 0.4:
            continue
        days = [d for c in cells.values() for d in c["days"]] or [1]
        out.append({"code": code, "head": names.get(code, code), "monthly_amount": round(med, 2), "day": int(statistics.median(days))})
    return sorted(out, key=lambda r: -r["monthly_amount"])


def _bal(ledger: Any, codes: Tuple[str, ...], nature: str, end: Optional[str] = None) -> float:
    return round(sum(ledger.balance(c, nature, end=end) for c in codes), 2)


async def weekly_forecast(company_id: str, today: Optional[date] = None, ledger: Any = None, cash: Optional[float] = None) -> Dict[str, Any]:
    from backend.accounting_ai import finix_metrics as fm
    today = today or date.today()
    ledger = ledger or await fm.load_ledger(company_id)
    cash = fm.safe_float(cash) if cash is not None else await fm.bank_cash_from_books(ledger)
    per_client, median_delay, avg_lag = await collection_behaviour(company_id)

    # ── money in: open invoices ────────────────────────────────────────────
    rec: List[Tuple[date, float, int]] = []                       # (expected date, amount, days overdue)
    sales_rows = await db.invoices.find({"company_id": company_id}, {"_id": 0}).to_list(100000)
    for i in sales_rows:
        if i.get("status") == "cancelled" or (i.get("invoice_type") or "tax_invoice") != "tax_invoice":
            continue
        due_amt = _f(i.get("amount_due"))
        if due_amt <= 0:
            continue
        idate = _d(i.get("invoice_date")) or today
        due = _d(i.get("due_date")) or idate + timedelta(days=30)
        exp = due + timedelta(days=int(per_client.get(_key(i.get("client_name")), median_delay)))
        rec.append((exp, due_amt, max((today - due).days, 0)))

    # ── money out: open bills ──────────────────────────────────────────────
    bills: List[Tuple[date, float]] = []
    for b in await db.purchase_invoices.find({"company_id": company_id}, {"_id": 0}).to_list(100000):
        if b.get("status") == "cancelled":
            continue
        amt = _f(b.get("amount_due")) if b.get("amount_due") is not None else _f(b.get("grand_total")) - _f(b.get("paid_amount"))
        if amt > 0.005 and str(b.get("payment_status") or "") != "paid":
            bills.append((_d(b.get("due_date")) or (_d(b.get("invoice_date")) or today) + timedelta(days=30), amt))

    # ── recurring expenses and the rest of the monthly spend ───────────────
    recurring = recurring_heads(ledger, today)
    rec_codes = {r["code"] for r in recurring}
    first = today.replace(day=1)
    spend_from = _month_add(first, -3).isoformat()
    other_total = 0.0
    for l in ledger.lines:
        a = ledger.accounts.get(l.get("account_id")) or {}
        code = str(ledger.group_code(l.get("account_id")) or a.get("code") or "")
        if a.get("type") != "expense" or code in _NON_CASH or code in rec_codes:
            continue
        dt = ledger.entry_date.get(l.get("entry_id"), "")
        if spend_from <= dt <= (first - timedelta(days=1)).isoformat():
            other_total += _f(l.get("debit")) - _f(l.get("credit"))
    other_weekly = max(other_total, 0.0) / 3 / 4.345

    month_hits: Dict[str, bool] = {}                                 # head posted already this month?
    for l in ledger.lines:
        dt = ledger.entry_date.get(l.get("entry_id"), "")
        if dt >= first.isoformat() and _f(l.get("debit")) > 0:
            month_hits[str(ledger.group_code(l.get("account_id")) or "")] = True

    # ── statutory dues already payable in the ledger ───────────────────────
    prev_end = (first - timedelta(days=1)).isoformat()
    statutory: List[Dict[str, Any]] = []

    def due_item(name: str, owed: float, owed_prev: float, day: int) -> None:
        if owed_prev > 0.5:                                           # earlier months' dues: this month's date, or now if it has passed
            d = _on_day(first, day)
            statutory.append({"name": name, "amount": round(owed_prev, 2), "due_date": (d if d >= today else today).isoformat(), "overdue": d < today})
        cur = owed - max(owed_prev, 0.0)
        if cur > 0.5:
            statutory.append({"name": name, "amount": round(cur, 2), "due_date": _on_day(_month_add(first, 1), day).isoformat(), "overdue": False})

    gst_now = _bal(ledger, _GST_PAYABLE, "cr") - _bal(ledger, _GST_INPUT, "dr")
    gst_prev = _bal(ledger, _GST_PAYABLE, "cr", prev_end) - _bal(ledger, _GST_INPUT, "dr", prev_end)
    if gst_now > 0.5:
        due_item("GST (GSTR-3B)", gst_now, max(min(gst_prev, gst_now), 0.0), 20)
    due_item("TDS / TCS deposit", _bal(ledger, _TDS, "cr"), _bal(ledger, _TDS, "cr", prev_end), _stat_due_day("tds.challan_due_day", 7))
    due_item("PF / ESI / PT", _bal(ledger, _PF, "cr"), _bal(ledger, _PF, "cr", prev_end), 15)

    # ── run-rates from the last three complete months of invoices ──────────
    lo, hi = _month_add(first, -3).isoformat(), (first - timedelta(days=1)).isoformat()
    billed = [i for i in sales_rows if i.get("status") != "cancelled" and (i.get("invoice_type") or "tax_invoice") == "tax_invoice"
              and lo <= str(i.get("invoice_date") or "")[:10] <= hi]
    monthly_billed = sum(_f(i.get("grand_total")) for i in billed) / 3
    monthly_gst_out = sum(_f(i.get("total_gst")) for i in billed) / 3
    gst_in = 0.0
    for b in await db.purchase_invoices.find({"company_id": company_id}, {"_id": 0}).to_list(100000):
        if b.get("status") != "cancelled" and lo <= str(b.get("invoice_date") or "")[:10] <= hi:
            gst_in += _f(b.get("total_gst"))
    monthly_net_gst = max(monthly_gst_out - gst_in / 3, 0.0)

    starts = [today + timedelta(weeks=w) for w in range(WEEKS)]

    def project(p_future: float, p_overdue: float, shift: int, run_rate: float) -> Tuple[List[Dict[str, float]], List[float]]:
        rows = [{"receivables": 0.0, "new_sales": 0.0, "payables": 0.0, "recurring": 0.0, "statutory": 0.0, "other": 0.0} for _ in range(WEEKS)]
        for exp, amt, overdue_days in rec:
            if overdue_days > 0 or exp < today:
                p = p_overdue * (1.0 if overdue_days <= 60 else 0.65 if overdue_days <= 120 else 0.35)
                for w in range(1, 5):                                 # chased over the next four weeks
                    rows[w]["receivables"] += amt * p / 4
            else:
                w = _week(exp + timedelta(days=shift), today)
                if w is not None:
                    rows[w]["receivables"] += amt * p_future
        lag_w = max(1, int(round(avg_lag / 7)) + shift // 7)
        for w in range(lag_w, WEEKS):
            rows[w]["new_sales"] += monthly_billed / 4.345 * run_rate
        for due, amt in bills:
            w = _week(due, today)
            if w is not None:
                rows[w]["payables"] += amt
        for r in recurring:
            for k in range(0, 4):
                m = _month_add(first, k)
                d = _on_day(m, r["day"])
                if d <= today or (k == 0 and month_hits.get(r["code"])):
                    continue
                w = _week(d, today)
                if w is not None:
                    rows[w]["recurring"] += r["monthly_amount"]
        for s in statutory:
            w = _week(date.fromisoformat(s["due_date"]), today)
            if w is not None:
                rows[w]["statutory"] += s["amount"]
        for k in range(1, 4):                                         # GST on future sales, due the 20th of the following month
            d = _on_day(_month_add(first, k + 1), 20)
            w = _week(d, today)
            if w is not None:
                rows[w]["statutory"] += monthly_net_gst * run_rate
        for w in range(WEEKS):
            rows[w]["other"] += other_weekly
        bal, closes = cash, []
        for r in rows:
            bal += r["receivables"] + r["new_sales"] - r["payables"] - r["recurring"] - r["statutory"] - r["other"]
            closes.append(round(bal, 2))
        return rows, closes

    exp_rows, exp_close = project(0.90, 0.60, 0, 0.90)
    _, low_close = project(0.75, 0.35, 14, 0.70)
    _, high_close = project(1.00, 0.80, 0, 1.00)

    weekly = []
    opening = cash
    for w, r in enumerate(exp_rows):
        end = starts[w] + timedelta(days=6)
        inflow, outflow = r["receivables"] + r["new_sales"], r["payables"] + r["recurring"] + r["statutory"] + r["other"]
        weekly.append({"week": w + 1, "start": starts[w].isoformat(), "end": end.isoformat(), "opening": round(opening, 2),
                       "inflow": {"existing_invoices": round(r["receivables"], 2), "new_sales": round(r["new_sales"], 2), "total": round(inflow, 2)},
                       "outflow": {"bills": round(r["payables"], 2), "recurring": round(r["recurring"], 2), "statutory": round(r["statutory"], 2),
                                   "other_spend": round(r["other"], 2), "total": round(outflow, 2)},
                       "closing": exp_close[w], "closing_low": low_close[w], "closing_high": high_close[w]})
        opening = exp_close[w]

    def first_below_zero(series: List[float]) -> Optional[Dict[str, Any]]:
        for w, v in enumerate(series):
            if v < 0:
                return {"week": w + 1, "start": starts[w].isoformat(), "shortfall": round(-v, 2)}
        return None

    low_i = min(range(WEEKS), key=lambda i: exp_close[i])
    return {
        "starting_cash": round(cash, 2), "weeks": weekly,
        "lowest_point": {"week": low_i + 1, "start": starts[low_i].isoformat(), "cash": exp_close[low_i]},
        "shortfall": {"expected": first_below_zero(exp_close), "low_case": first_below_zero(low_close)},
        "recurring": recurring, "statutory": sorted(statutory, key=lambda s: s["due_date"]),
        "collection": {"customers_with_history": len(per_client), "median_days_late": round(median_delay, 1), "avg_days_to_collect": round(avg_lag, 1)},
        "assumptions": [
            "Each open invoice is collected on its due date plus how late that customer has paid before (the company's median if they have no history).",
            "Overdue invoices are chased over the next four weeks: 60% collected if up to 60 days overdue, 39% up to 120 days, 21% beyond.",
            "New sales continue at the average of the last three complete months and are collected after your usual collection time, at 90%.",
            "Bills are paid on their due date. Rent, salary, EMIs and other heads that repeat monthly fall on their usual day.",
            "GST, TDS and PF/ESI/PT already payable in your ledger are paid on their due dates (overdue ones this week).",
            "All other spending continues at the last three months' average. Low case: customers pay two weeks later and 25% less. High case: customers pay on time.",
        ],
    }

