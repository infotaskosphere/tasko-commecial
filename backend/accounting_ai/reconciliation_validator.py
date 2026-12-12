"""
Reconciliation Validation Engine
─────────────────────────────────
Implements the cross-report consistency checks required by the
"Accounting ↔ Invoicing single source of truth" policy:

    Revenue                = Collections + Outstanding
    Trial Balance Debits   = Trial Balance Credits
    Accounts Receivable    = Invoice-module Outstanding
    Customer Ledger Total  = Accounts Receivable
    Sales Ledger           = Invoice Revenue
    GST Sales + Non-GST Sales + Export + Exempt = Revenue

The Invoice module (backend/invoicing.py) remains the single source of
truth for Sales / Receivable / Outstanding figures. This engine never
recomputes those figures independently — it only compares the derived
accounting reports (Trial Balance, Party/Customer Ledger, GST reports)
against the invoice-module totals, and if they disagree it re-runs the
existing sync/reconcile pipeline (never a second, competing calculation)
and logs what happened so the drift can be traced back to specific
invoices.

This module intentionally does not introduce a new persistence layer for
Sales/Receivable/Outstanding — it reuses:
  • accounting_core._reconcile_one_book / _reconcile_all_books
    (invoice → journal sync, already the single write path into the GL)
  • accounting_core.trial_balance / _compute_party_ledger
  • invoicing.invoice_stats-style totals (Revenue/Collections/Outstanding)
"""

from datetime import datetime, timezone
from typing import Optional, List, Dict, Any
import logging
import math

from backend.dependencies import db

logger = logging.getLogger("reconciliation_validator")

TOLERANCE = 0.05  # rupees — floating point / rounding slack


def _round2(v: float) -> float:
    return round(float(v or 0), 2)


async def _invoice_totals(company_id: str) -> Dict[str, float]:
    """Revenue / Collections / Outstanding straight from the invoice
    module's own fields (grand_total / amount_paid / amount_due) —
    never re-derived from workflow status. Cancelled invoices are
    excluded, matching invoicing.invoice_stats()."""
    q: dict = {"invoice_type": "tax_invoice", "status": {"$ne": "cancelled"}}
    if company_id:
        q["company_id"] = company_id
    invs = await db.invoices.find(
        q, {"_id": 0, "grand_total": 1, "amount_paid": 1, "amount_due": 1,
            "total_gst": 1, "is_gst_invoice": 1, "invoice_category": 1, "gst_type": 1}
    ).to_list(200000)

    revenue = sum(_round2(i.get("grand_total")) for i in invs)
    collections = sum(_round2(i.get("amount_paid")) for i in invs)
    outstanding = sum(max(0.0, _round2(i.get("amount_due"))) for i in invs)

    def _bucket(i: dict) -> str:
        # An invoice is a GST invoice if it actually carries GST value or is
        # explicitly flagged as one; export/exempt are called out separately
        # where the data marks them, everything else is "domestic non-GST".
        gst_type = (i.get("gst_type") or i.get("invoice_category") or "").lower()
        if "export" in gst_type:
            return "export"
        if "exempt" in gst_type:
            return "exempt"
        if i.get("is_gst_invoice") or _round2(i.get("total_gst")) > 0:
            return "gst"
        return "non_gst"

    gst_sales = sum(_round2(i.get("grand_total")) for i in invs if _bucket(i) == "gst")
    non_gst_sales = sum(_round2(i.get("grand_total")) for i in invs if _bucket(i) == "non_gst")
    export_sales = sum(_round2(i.get("grand_total")) for i in invs if _bucket(i) == "export")
    exempt_sales = sum(_round2(i.get("grand_total")) for i in invs if _bucket(i) == "exempt")

    # What the invoice sync actually posts to Sales (4000): every non-cancelled invoice except
    # proforma/estimate, at total minus GST, credit notes deducted. The old check compared the
    # Sales ledger with invoice totals INCLUDING GST, so it reported a mismatch for any GST invoice.
    posted = await db.invoices.find(
        {**({"company_id": company_id} if company_id else {}), "status": {"$ne": "cancelled"},
         "invoice_type": {"$nin": ["proforma", "estimate"]}},
        {"_id": 0, "grand_total": 1, "total_gst": 1, "invoice_type": 1, "status": 1},
    ).to_list(200000)
    taxable = 0.0
    for i in posted:
        if _round2(i.get("grand_total")) <= 0:
            continue
        sign = -1 if (i.get("invoice_type") == "credit_note" or i.get("status") == "credit_note") else 1
        taxable += sign * (_round2(i.get("grand_total")) - _round2(i.get("total_gst")))

    return {
        "sales_taxable": _round2(taxable),
        "revenue": _round2(revenue),
        "collections": _round2(collections),
        "outstanding": _round2(outstanding),
        "gst_sales": _round2(gst_sales),
        "non_gst_sales": _round2(non_gst_sales),
        "export_sales": _round2(export_sales),
        "exempt_sales": _round2(exempt_sales),
    }


async def _revenue_culprits(company_id: str, limit: int = 20) -> List[Dict[str, Any]]:
    """Pinpoint which invoice(s) are breaking Revenue = Collections + Outstanding.

    The aggregate check in `_check()` only tells you the totals disagree by
    some rupee amount — it can't tell you *which* invoice caused it. Since
    Revenue/Collections/Outstanding are summed straight from each invoice's
    own grand_total / amount_paid / amount_due, any single invoice where
    those three don't add up is, by construction, the source of some (or
    all) of the aggregate drift. This walks every invoice and reports the
    ones that don't reconcile individually, worst offenders first, so the
    drift can be fixed at its source instead of just re-observed."""
    q: dict = {"invoice_type": "tax_invoice", "status": {"$ne": "cancelled"}}
    if company_id:
        q["company_id"] = company_id
    invs = await db.invoices.find(
        q, {"_id": 0, "id": 1, "invoice_number": 1, "client_name": 1,
            "grand_total": 1, "amount_paid": 1, "amount_due": 1}
    ).to_list(200000)

    culprits = []
    for i in invs:
        grand = _round2(i.get("grand_total"))
        paid = _round2(i.get("amount_paid"))
        due = _round2(i.get("amount_due"))
        diff = _round2(grand - (paid + due))
        if abs(diff) > TOLERANCE:
            culprits.append({
                "id": i.get("id"),
                "invoice_number": i.get("invoice_number") or "(no number)",
                "client_name": i.get("client_name") or "",
                "grand_total": grand, "amount_paid": paid, "amount_due": due,
                "diff": diff,
            })

    culprits.sort(key=lambda c: abs(c["diff"]), reverse=True)
    return culprits[:limit]


async def _trial_balance_snapshot(company_id: str) -> Dict[str, Any]:
    """Pull the account-level totals the validator needs directly from
    journal_lines / chart_of_accounts — the same data trial_balance()
    in accounting_core.py reports, without going through the HTTP layer."""
    acct_q = {"company_id": company_id} if company_id else {}
    accounts = await db.chart_of_accounts.find(acct_q, {"_id": 0}).to_list(20000)
    line_q = {"company_id": company_id} if company_id else {}
    lines = await db.journal_lines.find(line_q, {"_id": 0}).to_list(200000)

    totals: Dict[str, Dict[str, float]] = {}
    for l in lines:
        t = totals.setdefault(l["account_id"], {"debit": 0.0, "credit": 0.0})
        t["debit"] += l["debit"]
        t["credit"] += l["credit"]

    sum_debit = sum(t["debit"] for t in totals.values())
    sum_credit = sum(t["credit"] for t in totals.values())

    def _net_for_code(code: str) -> float:
        ids = {a["id"] for a in accounts if a["code"] == code}
        debit = sum(totals.get(i, {}).get("debit", 0.0) for i in ids)
        credit = sum(totals.get(i, {}).get("credit", 0.0) for i in ids)
        return debit - credit

    return {
        "total_debit": _round2(sum_debit),
        "total_credit": _round2(sum_credit),
        "accounts_receivable": _round2(_net_for_code("1100")),
        "sales_ledger": _round2(-_net_for_code("4000")),  # income is credit-normal
    }


async def _bank_reality_check(company_id: str) -> Dict[str, float]:
    """Compares the GL's Bank Accounts (1010) balance against the real,
    ground-truth balance of every connected bank account (opening_balance +
    imported statement transactions, or the statement's own running
    balance_after where available — see bank_accounts.list_bank_accounts).

    Unlike the other six checks, this one is NOT self-healing: a mismatch
    here almost always means a real-world receipt/payment got posted to the
    ledger twice (e.g. once via manual payment entry, once via bank
    reconciliation) or a bank transaction was imported but never matched —
    re-running the invoice→journal sync pipeline does not fix either case.
    It only widens the two figures being compared, so it is reported as a
    hard mismatch every time rather than attempted-and-cleared."""
    acct_q = {"code": "1010"}
    if company_id:
        acct_q["company_id"] = company_id
    bank_gl_ids = {a["id"] for a in await db.chart_of_accounts.find(acct_q, {"_id": 0, "id": 1}).to_list(2000)}
    gl_balance = 0.0
    if bank_gl_ids:
        lines = await db.journal_lines.find(
            {"account_id": {"$in": list(bank_gl_ids)}}, {"_id": 0, "debit": 1, "credit": 1}
        ).to_list(200000)
        gl_balance = sum((l.get("debit") or 0) - (l.get("credit") or 0) for l in lines)

    ba_q = {"company_id": company_id} if company_id else {}
    bank_accounts = await db.bank_accounts.find(ba_q, {"_id": 0, "id": 1, "opening_balance": 1}).to_list(500)
    real_balance = 0.0
    for ba in bank_accounts:
        latest_txn = await db.bank_transactions.find_one(
            {"bank_account_id": ba["id"], "balance_after": {"$ne": None}},
            sort=[("date", -1), ("stmt_seq", -1), ("created_at", -1)],
        )
        if latest_txn and latest_txn.get("balance_after") is not None:
            # Defensive: balance_after can originate from an AI-parsed bank
            # statement import. Skip anything that isn't a finite number
            # (NaN/Infinity/garbage) rather than letting it into the report,
            # where it would later crash JSON serialization of the response
            # (Starlette's JSONResponse rejects NaN/Infinity outright) and
            # surface to the client as an opaque generic 500 instead of a
            # useful error.
            try:
                val = float(latest_txn["balance_after"])
            except (TypeError, ValueError):
                val = None
            if val is not None and math.isfinite(val):
                real_balance += val
        else:
            txns = await db.bank_transactions.find(
                {"bank_account_id": ba["id"]}, {"_id": 0, "debit": 1, "credit": 1}
            ).to_list(100000)
            real_balance += float(ba.get("opening_balance") or 0) + sum(
                float(t.get("credit") or 0) - float(t.get("debit") or 0) for t in txns
            )

    return {"gl_balance": _round2(gl_balance), "real_balance": _round2(real_balance)}


async def _attributable_ar_entry_ids(company_id: str, entries: List[Dict[str, Any]]) -> set:
    """Ids of the entries (from `entries`, each with id/source/source_id) that belong to a named customer:
    an invoice's sale entry, a receipt entered by hand, a bank line matched to an invoice, and the reversal
    of any of these. A bank receipt that settled an invoice is just as much "the customer's money" as a
    receipt typed on the Sales page."""
    base_q: dict = {"company_id": company_id} if company_id else {}
    named = {"client_name": {"$exists": True, "$ne": ""}}
    inv_ids = {i["id"] for i in await db.invoices.find({**base_q, **named}, {"_id": 0, "id": 1}).to_list(200000)}
    pay_ids = {p["id"] for p in await db.payments.find({**base_q, **named}, {"_id": 0, "id": 1}).to_list(200000)}
    bank_src = [e["source_id"] for e in entries if e.get("source") == "bank" and e.get("source_id")]
    bank_ok: set = set()
    if bank_src:
        for t in await db.bank_transactions.find({"id": {"$in": bank_src}, "matched_type": "sale"}, {"_id": 0, "id": 1, "matched_id": 1}).to_list(200000):
            if t.get("matched_id") in inv_ids:
                bank_ok.add(t["id"])
    ok = {e["id"] for e in entries
          if (e.get("source") in ("sale", "payment") and e.get("source_id") in (inv_ids | pay_ids))
          or (e.get("source") == "bank" and e.get("source_id") in bank_ok)}
    for e in entries:                                   # a reversal follows the entry it reverses
        if e.get("source") == "reversal" and e.get("source_id") in ok:
            ok.add(e["id"])
    return ok


async def _customer_ledger_total(company_id: str) -> float:
    """Sum of the Accounts Receivable movements that resolve to a named
    customer. invoicing.py posts every sale/payment onto the single
    control account (code 1100, resolved via get_default_account_id) —
    it does not use party_ledgers.py's per-party sub-accounts — so
    'Customer Ledger Total' here means: of everything sitting on 1100,
    how much of it is attributable to an actual invoice/payment (or a bank
    line matched to an invoice) with a client_name. Any gap versus the full
    Accounts Receivable balance is an orphaned posting that isn't showing
    up in any customer's statement — the real-world case this check exists
    to catch."""
    acct_q = {"code": "1100"}
    if company_id:
        acct_q["company_id"] = company_id
    ar_ids = {a["id"] for a in await db.chart_of_accounts.find(acct_q, {"_id": 0, "id": 1}).to_list(2000)}
    if not ar_ids:
        return 0.0

    lines = await db.journal_lines.find(
        {"account_id": {"$in": list(ar_ids)}}, {"_id": 0, "entry_id": 1, "debit": 1, "credit": 1}
    ).to_list(200000)
    if not lines:
        return 0.0

    entry_ids = list({l["entry_id"] for l in lines})
    entries = await db.journal_entries.find(
        {"id": {"$in": entry_ids}, "source": {"$in": ["sale", "payment", "bank", "reversal"]}},
        {"_id": 0, "id": 1, "source": 1, "source_id": 1},
    ).to_list(200000)
    ok = await _attributable_ar_entry_ids(company_id, entries)

    total = 0.0
    for l in lines:
        if l["entry_id"] in ok:
            total += (l.get("debit") or 0) - (l.get("credit") or 0)
    return _round2(total)


async def _manual_entries_on_account(company_id: str, code: str, auto_sources: set, limit: int = 20, skip_attributable: bool = False) -> List[Dict[str, Any]]:
    """Find journal entries touching account `code` whose source is NOT
    one of the invoice-sync pipeline's own sources (e.g. not 'sale' /
    'payment'). Re-running the invoice→journal sync can only rebuild
    entries IT created — it has no authority to touch or undo an entry
    someone posted by hand (source='manual'), via an opening balance, or
    via another subsystem (e.g. GST intelligence). When a rule still
    fails after resync, one of these is almost always why, so we name it
    instead of only re-reporting the aggregate diff."""
    acct_q: dict = {"code": code}
    if company_id:
        acct_q["company_id"] = company_id
    acct_ids = {a["id"] for a in await db.chart_of_accounts.find(acct_q, {"_id": 0, "id": 1}).to_list(2000)}
    if not acct_ids:
        return []

    lines = await db.journal_lines.find(
        {"account_id": {"$in": list(acct_ids)}}, {"_id": 0, "entry_id": 1, "debit": 1, "credit": 1}
    ).to_list(200000)
    if not lines:
        return []

    net_by_entry: Dict[str, float] = {}
    for l in lines:
        net_by_entry[l["entry_id"]] = net_by_entry.get(l["entry_id"], 0.0) + (l.get("debit") or 0) - (l.get("credit") or 0)

    entries = await db.journal_entries.find(
        {"id": {"$in": list(net_by_entry.keys())}, "source": {"$nin": list(auto_sources)}},
        {"_id": 0, "id": 1, "entry_date": 1, "narration": 1, "source": 1, "source_id": 1},
    ).to_list(200000)
    skip = await _attributable_ar_entry_ids(company_id, entries) if skip_attributable else set()

    culprits = []
    for e in entries:
        if e["id"] in skip:
            continue
        net = _round2(net_by_entry.get(e["id"], 0.0))
        if abs(net) <= TOLERANCE:
            continue
        culprits.append({
            "entry_id": e["id"],
            "date": e.get("entry_date"),
            "narration": e.get("narration") or "(no narration)",
            "source": e.get("source") or "manual",
            "net_amount": net,
        })

    culprits.sort(key=lambda c: abs(c["net_amount"]), reverse=True)
    return culprits[:limit]


async def run_validation_engine(company_id: str = "", auto_fix: bool = True) -> Dict[str, Any]:
    """Run every consistency check for one book (company_id="" = the
    default/manual book). Rebuilds the GL from invoices first via the
    existing reconcile pipeline, checks the six equations, and — on any
    mismatch — reruns the reconcile pipeline once more (the only 'fix'
    this engine performs; it never patches figures directly) before
    logging a reconciliation event."""
    from backend.accounting_core import _reconcile_one_book  # local import: avoid circular import at module load

    await _reconcile_one_book(company_id)

    async def _snapshot():
        inv = await _invoice_totals(company_id)
        tb = await _trial_balance_snapshot(company_id)
        cust_total = await _customer_ledger_total(company_id)
        bank = await _bank_reality_check(company_id)
        return inv, tb, cust_total, bank

    inv, tb, cust_total, bank = await _snapshot()

    def _check(inv, tb, cust_total, bank) -> List[Dict[str, Any]]:
        mismatches = []

        diff = _round2(inv["revenue"] - (inv["collections"] + inv["outstanding"]))
        if abs(diff) > TOLERANCE:
            mismatches.append({
                "rule": "Revenue = Collections + Outstanding",
                "expected": inv["revenue"], "actual": _round2(inv["collections"] + inv["outstanding"]),
                "diff": diff,
            })

        diff = _round2(tb["total_debit"] - tb["total_credit"])
        if abs(diff) > TOLERANCE:
            mismatches.append({
                "rule": "Trial Balance Debits = Credits",
                "expected": tb["total_debit"], "actual": tb["total_credit"], "diff": diff,
            })

        diff = _round2(tb["accounts_receivable"] - inv["outstanding"])
        if abs(diff) > TOLERANCE:
            mismatches.append({
                "rule": "Accounts Receivable = Outstanding",
                "expected": inv["outstanding"], "actual": tb["accounts_receivable"], "diff": diff,
            })

        diff = _round2(cust_total - tb["accounts_receivable"])
        if abs(diff) > TOLERANCE:
            mismatches.append({
                "rule": "Customer Ledger Total = Accounts Receivable",
                "expected": tb["accounts_receivable"], "actual": cust_total, "diff": diff,
            })

        diff = _round2(tb["sales_ledger"] - inv["sales_taxable"])
        if abs(diff) > TOLERANCE:
            mismatches.append({
                "rule": "Sales Ledger = Invoice Revenue",
                "expected": inv["sales_taxable"], "actual": tb["sales_ledger"], "diff": diff,
            })

        gst_total = inv["gst_sales"] + inv["non_gst_sales"] + inv["export_sales"] + inv["exempt_sales"]
        diff = _round2(gst_total - inv["revenue"])
        if abs(diff) > TOLERANCE:
            mismatches.append({
                "rule": "GST + Non-GST + Export + Exempt Sales = Revenue",
                "expected": inv["revenue"], "actual": gst_total, "diff": diff,
            })

        diff = _round2(bank["gl_balance"] - bank["real_balance"])
        if abs(diff) > TOLERANCE:
            mismatches.append({
                "rule": "Bank Accounts (GL) = Real Bank Statement Balance",
                "expected": bank["real_balance"], "actual": bank["gl_balance"], "diff": diff,
                "note": "Not auto-fixable by re-sync — usually means a receipt/payment was "
                        "posted to the ledger twice, or a bank transaction hasn't been matched "
                        "yet. Check Bank Accounts \u2192 unmatched transactions and look for "
                        "invoices whose journal entry was posted from both a manual payment "
                        "and a bank match.",
            })

        return mismatches

    mismatches = _check(inv, tb, cust_total, bank)
    healed = False

    if mismatches and auto_fix:
        # Never recompute figures by hand — rerun the single write path
        # (invoice → journal sync) and re-check once. If it still
        # disagrees after that, the drift is real and gets logged for
        # investigation rather than silently patched.
        await _reconcile_one_book(company_id)
        inv, tb, cust_total, bank = await _snapshot()
        remaining = _check(inv, tb, cust_total, bank)
        healed = len(remaining) < len(mismatches)
        mismatches = remaining

    # If Revenue = Collections + Outstanding is still broken after the
    # rebuild, it's not something re-syncing can fix (the invoice's own
    # fields don't add up) — name the specific invoice(s) so the mismatch
    # can be resolved at the source instead of only being re-reported.
    if any(m["rule"] == "Revenue = Collections + Outstanding" for m in mismatches):
        culprits = await _revenue_culprits(company_id)
        for m in mismatches:
            if m["rule"] == "Revenue = Collections + Outstanding":
                m["culprits"] = culprits
                m["note"] = (
                    f"{len(culprits)} invoice(s) have grand_total != amount_paid + "
                    "amount_due individually — see 'culprits' for exact invoice IDs. "
                    "Re-running Verify & Fix will not resolve this until those "
                    "invoices' amount_paid/amount_due are corrected (e.g. by opening "
                    "and re-saving them, or via Import if they came in from a legacy "
                    "migration)." if culprits else
                    "Aggregate mismatch persists but no single invoice is individually "
                    "broken — likely several invoices each off by a sub-tolerance "
                    "rounding amount that adds up. Check recently edited invoices."
                )

    # AR = Outstanding and Customer Ledger = AR both key off the same
    # control account (1100). If either survives the resync, the usual
    # cause is a journal entry posted straight to 1100 outside the
    # invoice→journal pipeline (source != sale/payment) — name it instead
    # of only re-reporting the diff.
    if any(m["rule"] in ("Accounts Receivable = Outstanding", "Customer Ledger Total = Accounts Receivable")
           for m in mismatches):
        ar_culprits = await _manual_entries_on_account(company_id, "1100", {"sale", "payment"}, skip_attributable=True)
        for m in mismatches:
            if m["rule"] in ("Accounts Receivable = Outstanding", "Customer Ledger Total = Accounts Receivable"):
                m["culprits"] = ar_culprits
                m["note"] = (
                    f"{len(ar_culprits)} journal entry(ies) post directly to Accounts "
                    "Receivable (1100) outside the invoice/payment sync — see "
                    "'culprits'. Re-running Verify & Fix will not resolve this; open "
                    "each entry in Journal Entries and confirm it's correct (e.g. a "
                    "manual write-off or opening balance) or remove it if it's a "
                    "duplicate of something the invoice sync already posted." if ar_culprits else
                    "Aggregate mismatch persists but no single manual entry accounts "
                    "for it — likely several small manual postings to 1100 adding up, "
                    "or a client_name missing on a recent invoice/payment (Customer "
                    "Ledger only counts postings it can attribute to a named client)."
                )

    # Sales Ledger = Invoice Revenue keys off account 4000. Same logic:
    # a manual entry posted straight to Sales outside the invoice sync is
    # the usual reason it survives a resync.
    if any(m["rule"] == "Sales Ledger = Invoice Revenue" for m in mismatches):
        sales_culprits = await _manual_entries_on_account(company_id, "4000", {"sale"})
        for m in mismatches:
            if m["rule"] == "Sales Ledger = Invoice Revenue":
                m["culprits"] = sales_culprits
                m["note"] = (
                    f"{len(sales_culprits)} journal entry(ies) post directly to Sales "
                    "(4000) outside the invoice sync — see 'culprits'. Re-running "
                    "Verify & Fix will not resolve this; open each entry in Journal "
                    "Entries and confirm it's a legitimate manual adjustment (e.g. a "
                    "discount or write-off) or remove it if it duplicates an invoice "
                    "posting." if sales_culprits else
                    "Aggregate mismatch persists but no single manual entry accounts "
                    "for it — likely several small manual postings to 4000 adding up. "
                    "Check recently added Journal Entries for account code 4000."
                )

    report = {
        "company_id": company_id,
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "passed": len(mismatches) == 0,
        "mismatches": mismatches,
        "healed_by_rebuild": healed,
        "figures": {
            "revenue": inv["revenue"], "collections": inv["collections"], "outstanding": inv["outstanding"],
            "trial_balance_debit": tb["total_debit"], "trial_balance_credit": tb["total_credit"],
            "accounts_receivable": tb["accounts_receivable"], "sales_ledger": tb["sales_ledger"],
            "customer_ledger_total": cust_total,
            "gst_sales": inv["gst_sales"], "non_gst_sales": inv["non_gst_sales"],
            "export_sales": inv["export_sales"], "exempt_sales": inv["exempt_sales"],
            "bank_gl_balance": bank["gl_balance"], "bank_real_balance": bank["real_balance"],
        },
    }

    if mismatches:
        logger.warning(f"[reconciliation-event] company={company_id or '(default book)'} "
                        f"mismatches={[m['rule'] for m in mismatches]}")
        await db.reconciliation_events.insert_one({**report})
        report.pop("_id", None)

    return report


async def run_validation_engine_all_books() -> List[Dict[str, Any]]:
    """Run the engine across every book — used by the 'All Companies'
    view and by the scheduled/health-check entry point.

    Each book is isolated: if one book's reconcile/check pipeline throws
    (bad data, a missing account, etc.), that book gets an error entry
    instead of killing the request for every other book's report."""
    from backend.accounting_core import _all_book_ids

    reports = []
    for book_id in await _all_book_ids():
        try:
            reports.append(await run_validation_engine(book_id))
        except Exception as exc:
            logger.exception(f"[reconciliation-event] book={book_id or '(default book)'} crashed")
            reports.append({
                "company_id": book_id,
                "checked_at": datetime.now(timezone.utc).isoformat(),
                "passed": False,
                "error": f"{type(exc).__name__}: {exc}",
                "mismatches": [],
                "healed_by_rebuild": False,
            })
    return reports
