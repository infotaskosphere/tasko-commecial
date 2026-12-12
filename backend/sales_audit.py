"""Sales audit: why the Sales page total and the Accounting Reports income differ.

The Sales page adds up invoice grand totals (GST included, credit notes ignored). The books credit
the taxable value only, net of credit notes, and Accounting Reports also shows income that did not
come from an invoice (bank interest, reimbursements, manual journals). This module lines the two
up, step by step, and lists every invoice whose ledger posting does not match the invoice itself.
"""
from __future__ import annotations

from typing import Optional

from backend.dependencies import db

SALES_SOURCES = ("sale", "ai_zero_touch")
TOLERANCE = 0.5


def _f(v) -> float:
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def _kind(inv: dict) -> str:
    """How the books treat an invoice: regular | credit_note | cancelled | quotation."""
    status = str(inv.get("status") or "").lower()
    itype = str(inv.get("invoice_type") or "tax_invoice").lower()
    if status == "cancelled":
        return "cancelled"
    if itype in ("proforma", "estimate"):
        return "quotation"
    if itype == "credit_note" or status == "credit_note":
        return "credit_note"
    return "regular"


async def build_sales_audit(company_id: str, date_from: Optional[str], date_to: Optional[str]) -> dict:
    inv_q: dict = {"company_id": company_id}
    if date_from or date_to:
        inv_q["invoice_date"] = {k: v for k, v in (("$gte", date_from), ("$lte", date_to)) if v}
    invoices = await db.invoices.find(inv_q, {"_id": 0}).to_list(None)
    all_ids = {i["id"] for i in await db.invoices.find({"company_id": company_id}, {"_id": 0, "id": 1}).to_list(None)}

    # what the Sales page shows
    counts = {"regular": 0, "credit_note": 0, "cancelled": 0, "quotation": 0}
    page_total = page_gst = cn_taxable = cn_total = cancelled_total = quotation_total = 0.0
    expected: dict = {}
    for inv in invoices:
        k = _kind(inv)
        counts[k] += 1
        grand, gst = round(_f(inv.get("grand_total")), 2), round(_f(inv.get("total_gst")), 2)
        taxable = round(grand - gst, 2)
        if k == "regular":
            page_total += grand
            page_gst += gst
            expected[inv["id"]] = taxable if grand > 0 else 0.0
        elif k == "credit_note":
            cn_total += grand
            cn_taxable += taxable
            expected[inv["id"]] = -taxable if grand > 0 else 0.0
        elif k == "cancelled":
            cancelled_total += grand
            expected[inv["id"]] = 0.0
        else:
            quotation_total += grand
            expected[inv["id"]] = 0.0

    # what the books hold, from invoice-sourced entries
    income = {a["id"] for a in await db.chart_of_accounts.find({"company_id": company_id, "type": "income"}, {"_id": 0, "id": 1}).to_list(5000)}
    ent_q: dict = {"company_id": company_id, "source": {"$in": list(SALES_SOURCES)}}
    ents = await db.journal_entries.find(ent_q, {"_id": 0}).to_list(None)
    ent_by_id = {e["id"]: e for e in ents}
    lines = await db.journal_lines.find({"entry_id": {"$in": list(ent_by_id)}, "account_id": {"$in": list(income)}},
                                        {"_id": 0, "entry_id": 1, "debit": 1, "credit": 1}).to_list(None) if ent_by_id and income else []
    net_by_entry: dict = {}
    for l in lines:
        net_by_entry[l["entry_id"]] = net_by_entry.get(l["entry_id"], 0.0) + _f(l.get("credit")) - _f(l.get("debit"))
    posted: dict = {}
    entries_of: dict = {}
    for eid, e in ent_by_id.items():
        posted[e.get("source_id")] = posted.get(e.get("source_id"), 0.0) + net_by_entry.get(eid, 0.0)
        entries_of.setdefault(e.get("source_id"), []).append(e)

    def in_period(d) -> bool:
        d = str(d or "")[:10]
        return (not date_from or d >= date_from) and (not date_to or d <= date_to)

    books_sales = round(sum(net_by_entry.get(eid, 0.0) for eid, e in ent_by_id.items() if in_period(e.get("entry_date"))), 2)

    findings = []
    by_inv = {i["id"]: i for i in invoices}
    for iid, inv in by_inv.items():
        exp = expected.get(iid, 0.0)
        got = round(posted.get(iid, 0.0), 2)
        n = len(entries_of.get(iid, []))
        reason = None
        if n > 1 and abs(got - exp) > TOLERANCE:
            reason = "posted_twice"
        elif abs(exp) > TOLERANCE and n == 0:
            reason = "not_in_books"
        elif abs(exp) <= TOLERANCE and abs(got) > TOLERANCE:
            reason = "should_not_be_in_books"
        elif abs(got - exp) > TOLERANCE:
            reason = "amount_differs"
        else:
            moved = [e for e in entries_of.get(iid, []) if in_period(e.get("entry_date")) != in_period(inv.get("invoice_date"))]
            if moved:
                reason = "dated_in_another_period"
        if reason:
            findings.append({"invoice_id": iid, "invoice_no": inv.get("invoice_no"), "client": inv.get("client_name"), "date": str(inv.get("invoice_date") or "")[:10],
                             "kind": _kind(inv), "status": inv.get("status"), "should_be_in_books": round(exp, 2), "in_books": got, "gap": round(got - exp, 2),
                             "entries": n, "reason": reason})
    # entries pointing at an invoice that no longer exists
    for sid, es in entries_of.items():
        if sid in all_ids or sid is None:
            continue
        got = round(posted.get(sid, 0.0), 2)
        if abs(got) > TOLERANCE and any(in_period(e.get("entry_date")) for e in es):
            findings.append({"invoice_id": sid, "invoice_no": (es[0].get("narration") or "")[:60], "client": "", "date": str(es[0].get("entry_date") or "")[:10],
                             "kind": "missing_invoice", "status": "", "should_be_in_books": 0.0, "in_books": got, "gap": got, "entries": len(es), "reason": "invoice_deleted"})
    findings.sort(key=lambda f: -abs(f["gap"]))

    # income that did not come from an invoice
    from backend.accounting_core import _income_split_impl
    split = await _income_split_impl(company_id, date_from, date_to, False)

    # reversals that cancel an entry which no longer exists: they sit on the Sales head and pull it down
    leftover = await dangling_reversals_on_sales(company_id, date_from, date_to)
    leftover_total = round(sum(x["amount"] for x in leftover), 2)

    expected_books = round(page_total - page_gst + 0.0 - cn_taxable, 2)
    gap_total = round(sum(f["gap"] for f in findings if f["reason"] != "dated_in_another_period"), 2)
    period_shift = round(books_sales - (expected_books + gap_total), 2)
    steps = [
        {"key": "sales_page", "label": "Sales page total (invoice totals, GST included)", "amount": round(page_total, 2)},
        {"key": "gst", "label": "Less: GST collected on those invoices (not income)", "amount": -round(page_gst, 2)},
        {"key": "credit_notes", "label": "Less: credit notes (the Sales page ignores them; the books reduce sales)", "amount": -round(cn_taxable, 2)},
        {"key": "expected", "label": "Sales the books should show", "amount": expected_books, "subtotal": True},
        {"key": "posting", "label": "Invoices posted wrongly, twice, late or not at all", "amount": gap_total},
        {"key": "period", "label": "Other timing differences", "amount": period_shift},
        {"key": "leftover", "label": "Leftover reversals: they cancel an entry that no longer exists", "amount": leftover_total},
        {"key": "books_sales", "label": "Sales in Accounting Reports (Sales / Fee Income line)", "amount": round(books_sales + leftover_total, 2), "subtotal": True},
        {"key": "other_income", "label": "Other income (bank interest, reimbursements, manual journals)", "amount": round(split.get("surplus", 0.0) - leftover_total, 2)},
        {"key": "total_income", "label": "Total income in Accounting Reports", "amount": round(books_sales + split.get("surplus", 0.0), 2), "subtotal": True},
    ]
    return {
        "company_id": company_id, "date_from": date_from, "date_to": date_to, "counts": counts,
        "excluded": {"cancelled": round(cancelled_total, 2), "quotations": round(quotation_total, 2)},
        "steps": steps, "findings": findings[:300], "findings_total": len(findings),
        "other_income_heads": split.get("by_head", [])[:12],
        "leftover": leftover[:100], "leftover_total": leftover_total, "leftover_count": len(leftover),
        "clean": not findings and abs(period_shift) <= TOLERANCE and not leftover,
    }


async def dangling_reversals_on_sales(company_id: str, date_from: Optional[str] = None, date_to: Optional[str] = None) -> list:
    """Reversal entries on a Sales head whose original entry has been deleted. A reversal only makes sense next
    to the entry it cancels; alone it leaves Sales (and whatever else it touched) one-sided."""
    accts = await db.chart_of_accounts.find({"company_id": company_id, "type": "income"}, {"_id": 0, "id": 1, "code": 1, "sub_type": 1}).to_list(5000)
    sales_ids = {a["id"] for a in accts if str(a.get("code")) == "4000" or a.get("sub_type") == "operating_income"}
    if not sales_ids:
        return []
    q: dict = {"company_id": company_id, "account_id": {"$in": list(sales_ids)}}
    lines = await db.journal_lines.find(q, {"_id": 0, "entry_id": 1, "debit": 1, "credit": 1}).to_list(None)
    if not lines:
        return []
    net: dict = {}
    for l in lines:
        net[l["entry_id"]] = net.get(l["entry_id"], 0.0) + _f(l.get("credit")) - _f(l.get("debit"))
    revs = await db.journal_entries.find({"id": {"$in": list(net)}, "source": "reversal"}, {"_id": 0}).to_list(None)
    if not revs:
        return []
    origin_ids = [r.get("source_id") for r in revs if r.get("source_id")]
    present = {e["id"] for e in await db.journal_entries.find({"id": {"$in": origin_ids}}, {"_id": 0, "id": 1}).to_list(None)} if origin_ids else set()
    out = []
    for r in revs:
        if r.get("source_id") in present:
            continue
        d = str(r.get("entry_date") or "")[:10]
        if (date_from and d < date_from) or (date_to and d > date_to):
            continue
        amt = round(net.get(r["id"], 0.0), 2)
        if abs(amt) <= TOLERANCE:
            continue
        out.append({"entry_id": r["id"], "date": d, "narration": r.get("narration") or "", "amount": amt})
    out.sort(key=lambda x: -abs(x["amount"]))
    return out
