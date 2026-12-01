"""Books vs Invoices: puts the Sales register and the ledger side by side for one company and
period, and names every invoice whose books entry is missing or different.

The Finix dashboard cards come from the ledger (journal lines), for ONE company and the
current financial year, before GST. The Sales page totals come from the invoices themselves,
for ALL of the login's companies and every date, including GST. This report shows both on the
same basis so any remaining difference is real and traceable to a document.
"""
from __future__ import annotations

from datetime import date
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query

from backend.dependencies import db, get_current_user
from backend.models import User

router = APIRouter(prefix="/api/reports", tags=["Books vs invoices"])

TOL = 0.5
NOT_POSTED = ("proforma", "estimate")


def _r(v) -> float:
    try:
        return round(float(v or 0), 2)
    except (TypeError, ValueError):
        return 0.0


def _perm(user: User) -> bool:
    if user.role == "admin":
        return True
    perms = user.permissions if isinstance(user.permissions, dict) else (user.permissions.model_dump() if user.permissions else {})
    return bool(perms.get("can_view_accounting_reports"))


def _is_credit(inv: dict) -> bool:
    return (inv.get("invoice_type") == "credit_note") or inv.get("status") == "credit_note"


def _in(d: str, lo: Optional[str], hi: Optional[str]) -> bool:
    d = (d or "")[:10]
    return (not lo or d >= lo) and (not hi or d <= hi)


async def _account_ids(company_id: str, code: str) -> List[str]:
    rows = await db.chart_of_accounts.find(
        {"company_id": company_id, "$or": [{"code": code}, {"code": {"$regex": f"^{code}-"}}]}, {"_id": 0, "id": 1}
    ).to_list(5000)
    return [r["id"] for r in rows]


async def _balance(company_id: str, code: str, date_from: Optional[str], date_to: Optional[str], *, credit_normal: bool) -> float:
    ids = await _account_ids(company_id, code)
    if not ids:
        return 0.0
    q: dict = {"company_id": company_id, "account_id": {"$in": ids}}
    if date_from or date_to:
        q["entry_date"] = {}
        if date_from:
            q["entry_date"]["$gte"] = date_from
        if date_to:
            q["entry_date"]["$lte"] = date_to
    rows = await db.journal_lines.aggregate([
        {"$match": q}, {"$group": {"_id": None, "d": {"$sum": "$debit"}, "c": {"$sum": "$credit"}}},
    ]).to_list(1)
    d, c = (rows[0]["d"], rows[0]["c"]) if rows else (0.0, 0.0)
    return _r((c - d) if credit_normal else (d - c))


async def _sales_by_source(company_id: str, date_from: Optional[str], date_to: Optional[str]) -> Dict[str, float]:
    """Sales (4000) movement in the period, split by what posted it."""
    ids = await _account_ids(company_id, "4000")
    if not ids:
        return {}
    q: dict = {"company_id": company_id, "account_id": {"$in": ids}}
    if date_from or date_to:
        q["entry_date"] = {k: v for k, v in (("$gte", date_from), ("$lte", date_to)) if v}
    lines = await db.journal_lines.find(q, {"_id": 0, "entry_id": 1, "debit": 1, "credit": 1}).to_list(None)
    entry_ids = list({l["entry_id"] for l in lines})
    src = {e["id"]: (e.get("source") or "manual") for e in await db.journal_entries.find(
        {"id": {"$in": entry_ids}}, {"_id": 0, "id": 1, "source": 1}).to_list(None)}
    out: Dict[str, float] = {}
    for l in lines:
        key = src.get(l["entry_id"], "manual")
        out[key] = out.get(key, 0.0) + float(l.get("credit") or 0) - float(l.get("debit") or 0)
    return {k: _r(v) for k, v in out.items()}


@router.get("/books-vs-invoices")
async def books_vs_invoices(
    company_id: str = Query(..., min_length=1),
    date_from: Optional[str] = Query(None, max_length=10),
    date_to: Optional[str] = Query(None, max_length=10),
    current_user: User = Depends(get_current_user),
):
    if not _perm(current_user):
        raise HTTPException(403, "Access denied. Request access from your admin in Permission Governance.")
    return await build_report(company_id, date_from, date_to, current_user)


async def build_report(company_id: str, date_from: Optional[str], date_to: Optional[str], current_user: Optional[User] = None) -> Dict[str, Any]:
    date_to = date_to or date.today().isoformat()
    fields = {"_id": 0, "id": 1, "invoice_no": 1, "invoice_number": 1, "client_name": 1, "invoice_date": 1,
              "grand_total": 1, "total_gst": 1, "amount_paid": 1, "amount_due": 1, "status": 1, "invoice_type": 1,
              "company_id": 1, "import_source": 1, "paid_bank_txn_id": 1}
    all_invoices = await db.invoices.find({"company_id": company_id}, fields).to_list(None)
    posted = [i for i in all_invoices if i.get("status") != "cancelled" and (i.get("invoice_type") or "tax_invoice") not in NOT_POSTED]
    in_period = [i for i in posted if _in(i.get("invoice_date"), date_from, date_to)]

    def totals(rows):
        sign = lambda i: -1 if _is_credit(i) else 1  # noqa: E731
        gross = sum(sign(i) * _r(i.get("grand_total")) for i in rows)
        gst = sum(sign(i) * _r(i.get("total_gst")) for i in rows)
        return {"count": len(rows), "gross": _r(gross), "gst": _r(gst), "taxable": _r(gross - gst),
                "received": _r(sum(_r(i.get("amount_paid")) for i in rows if not _is_credit(i))),
                "outstanding": _r(sum(max(0.0, _r(i.get("amount_due"))) for i in rows if not _is_credit(i)))}

    reg = totals(in_period)
    reg_all_time = totals(posted)
    upto = [i for i in posted if (i.get("invoice_date") or "")[:10] <= date_to]
    outstanding_upto = totals(upto)["outstanding"]

    # Per-invoice check against its own sale entry.
    sale_entries = await db.journal_entries.find(
        {"company_id": company_id, "source": "sale"}, {"_id": 0, "id": 1, "source_id": 1, "total_debit": 1, "entry_date": 1}
    ).to_list(None)
    by_source = {}
    duplicates = set()
    for e in sale_entries:
        sid = e.get("source_id")
        if sid in by_source:
            duplicates.add(sid)
        by_source[sid] = e
    posted_ids = {i["id"] for i in posted}
    issues: List[Dict[str, Any]] = []

    def issue(inv, kind, text, books=None):
        issues.append({"invoice_id": inv.get("id"), "invoice_no": inv.get("invoice_no") or inv.get("invoice_number") or "",
                       "client_name": inv.get("client_name") or "", "invoice_date": (inv.get("invoice_date") or "")[:10],
                       "invoice_amount": _r(inv.get("grand_total")), "books_amount": books, "kind": kind, "detail": text})

    for inv in posted:
        if _r(inv.get("grand_total")) <= 0:
            continue
        e = by_source.get(inv["id"])
        if not e:
            issue(inv, "not_posted", "Not in the books: this invoice has no sales entry.")
        else:
            if abs(_r(e.get("total_debit")) - _r(inv.get("grand_total"))) > TOL:
                issue(inv, "amount_differs", "The books entry amount differs from the invoice.", _r(e.get("total_debit")))
            if (e.get("entry_date") or "")[:10] != (inv.get("invoice_date") or "")[:10]:
                issue(inv, "date_differs", f"Booked on {(e.get('entry_date') or '')[:10]}, invoice dated {(inv.get('invoice_date') or '')[:10]}.",
                      _r(e.get("total_debit")))
        if inv["id"] in duplicates:
            issue(inv, "duplicate", "Posted more than once in the books.", _r((e or {}).get("total_debit")))
        paid, due, grand = _r(inv.get("amount_paid")), _r(inv.get("amount_due")), _r(inv.get("grand_total"))
        if not _is_credit(inv) and abs(grand - paid - max(0.0, due)) > TOL:
            issue(inv, "paid_plus_due", f"Received ₹{paid:,.2f} + due ₹{max(0.0, due):,.2f} does not add up to the invoice total.")
    orphan_entries = [e for e in sale_entries if e.get("source_id") not in posted_ids]

    # Receipts the system created itself (invoices marked paid with no receipt on file).
    pay_rows = await db.payments.find({"company_id": company_id}, {"_id": 0, "amount": 1, "auto_generated": 1, "payment_date": 1}).to_list(None)
    auto = [p for p in pay_rows if p.get("auto_generated")]
    auto_in_period = [p for p in auto if _in(p.get("payment_date"), date_from, date_to)]

    sales_ledger = await _balance(company_id, "4000", date_from, date_to, credit_normal=True)
    gst_ledger = await _balance(company_id, "2100", date_from, date_to, credit_normal=True)
    ar_ledger = await _balance(company_id, "1100", None, date_to, credit_normal=False)
    cash_bank_ledger = _r(await _balance(company_id, "1000", None, date_to, credit_normal=False)
                          + await _balance(company_id, "1010", None, date_to, credit_normal=False))
    by_src = await _sales_by_source(company_id, date_from, date_to)

    bank_real = None
    try:
        from backend.accounting_ai.reconciliation_validator import _bank_reality_check
        bank_real = (await _bank_reality_check(company_id)).get("real_balance")
    except Exception:
        bank_real = None

    # What the Sales page adds on top: other companies of this login.
    other = {"count": 0, "gross": 0.0}
    if current_user is not None:
        try:
            from backend.invoicing import _all_visible_companies_filter
            scope = await _all_visible_companies_filter(current_user)
            ids = (scope or {}).get("$in") if isinstance(scope, dict) else None
            if ids:
                others = [c for c in ids if c != company_id]
                if others:
                    rows = await db.invoices.find(
                        {"company_id": {"$in": others}, "invoice_type": "tax_invoice", "status": {"$ne": "cancelled"}},
                        {"_id": 0, "grand_total": 1}).to_list(None)
                    other = {"count": len(rows), "gross": _r(sum(_r(r.get("grand_total")) for r in rows))}
        except Exception:
            pass

    sales_from_invoices = _r(by_src.get("sale", 0.0))
    sales_other = _r(sales_ledger - sales_from_invoices)
    rows = [
        {"key": "sales", "label": "Sales before GST (period)", "invoices": reg["taxable"], "books": sales_ledger,
         "note": "Dashboard 'Sales & Revenue'. Invoices: total minus GST, credit notes deducted."},
        {"key": "gst", "label": "Output GST (period)", "invoices": reg["gst"], "books": gst_ledger,
         "note": "Books also include GST from reverse-charge bills, if any."},
        {"key": "receivable", "label": "Receivable (all open invoices)", "invoices": outstanding_upto, "books": ar_ledger,
         "note": "Dashboard 'Accounts Receivable'. Invoices: amount due on every invoice dated up to this day."},
    ]
    for r in rows:
        r["difference"] = _r(r["books"] - r["invoices"])
        r["matches"] = abs(r["difference"]) <= TOL

    counts: Dict[str, int] = {}
    for i in issues:
        counts[i["kind"]] = counts.get(i["kind"], 0) + 1
    issues.sort(key=lambda i: (i["kind"] != "not_posted", i["invoice_date"]))

    return {
        "company_id": company_id, "date_from": date_from, "date_to": date_to,
        "rows": rows,
        "register": reg, "register_all_time": reg_all_time,
        "outside_period": {"count": reg_all_time["count"] - reg["count"], "gross": _r(reg_all_time["gross"] - reg["gross"])},
        "other_companies": other,
        "sales_by_source": by_src, "sales_not_from_invoices": sales_other,
        "cash_bank": {"books": cash_bank_ledger, "bank_statements": bank_real,
                      "system_receipts": {"count": len(auto), "amount": _r(sum(_r(p.get("amount")) for p in auto)),
                                          "in_period_amount": _r(sum(_r(p.get("amount")) for p in auto_in_period))}},
        "orphan_entries": len(orphan_entries),
        "issue_counts": counts, "issues": issues[:300], "issues_total": len(issues),
        "all_clear": all(r["matches"] for r in rows) and not issues and not orphan_entries,
    }
