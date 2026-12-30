"""
Bank Accounts — "Accounts › Bank" page.

Upload a bank statement (any bank, CSV/XLSX/PDF export) for any of the
firm's bank accounts. The app reads the transaction rows, auto-matches each
one against existing Purchase invoices (money out) and Sale invoices (money
in) by amount + date proximity, and — once matched — posts the
corresponding Journal Entry automatically so the transaction shows up in
the ledger and every report without manual re-entry.

Design note (cash-basis auto-posting): a matched transaction posts a single
journal entry — Dr Purchases / Cr Bank for a payment, or Dr Bank / Cr Sales
Income for a receipt — rather than a two-step accrual (invoice booked, then
payment against Accounts Payable/Receivable separately). That keeps
auto-posting simple and matches how most small firms actually work day to
day; the Accounts Payable/Receivable accounts are still in the Chart of
Accounts for anyone who wants to post accrual entries by hand through
Journal Entries.

A line with no confident match is auto-parked to the Suspense Account
(9998) rather than left fully unposted — the same posting the "Park to
Suspense" button already makes for a manual match. Every bank statement
line must land in the ledger at import time, matched or not: leaving a
line completely unposted means the real cash movement happened in the
bank but never in the books, so the GL Bank Accounts balance silently
drifts away from the real bank balance (and, for an unmatched receipt,
Accounts Receivable stays overstated because nothing told the ledger the
money arrived) — with no error anywhere to surface it. Suspense keeps the
bank side always correct; the unclassified side sits visibly in the
Suspense Review workflow until it's reclassified to its real head.
"""

import asyncio
import re
from functools import lru_cache
import math
import uuid
import base64
from io import BytesIO
from datetime import datetime, date, timezone, timedelta
from typing import Optional, List

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from pydantic import BaseModel

from backend import pdf_text
from backend.finix_action_permissions import require_finix_action
from backend.dependencies import db, get_current_user
from backend.modules.finix_ai.banking.models_banking import BankAccountCreate, ManualMatchInput, UnmatchInput, AIAutoMatchInput, IgnoreInput, BankRulePayload, ManualReconcilePayload, BackfillSuspenseInput, _mask_account_number, auto_match_similar_transactions, _log_recon_audit

from backend.models import User
from backend import bank_statement_parser as _bsp
from backend import bank_line_rules as _blr
from backend import bank_narration as _bn
from backend import tds_shortfall as _tds_sf
from backend.accounting_core import get_default_account_id, try_auto_post
from backend.platform_owner import is_platform_owner
from backend.tenant_runtime import (
    platform_owner_company_ids,
    reset_bank_master_scope,
    reset_platform_owner,
    reset_platform_owner_company_ids,
    reset_tenant_company_ids,
    set_bank_master_scope,
    set_platform_owner,
    set_platform_owner_company_ids,
    set_tenant_company_ids,
    tenant_company_ids,
)
from backend.upload_limits import read_upload

router = APIRouter(tags=["Bank Accounts"])

MAX_FILE_BYTES = 15 * 1024 * 1024  # 15 MB — statements can run to many pages


def _is_admin_role(user: User) -> bool:
    """Handle both string and UserRole enum representations of the admin role."""
    role = getattr(user, "role", "")
    value = getattr(role, "value", None)
    name = getattr(role, "name", None)
    for candidate in (value, name, role):
        normalized = str(candidate or "").strip().lower()
        if normalized == "admin" or normalized.endswith(".admin"):
            return True
    return False


def _perm_view_bank(user: User) -> bool:
    if _is_admin_role(user):
        return True
    perms = user.permissions if isinstance(user.permissions, dict) else (user.permissions.model_dump() if user.permissions else {})
    return bool(perms.get("can_view_bank"))


def _perm_use_bank_picker(user: User) -> bool:
    """Allow the Master Data bank-account picker without granting Bank-page access.

    The picker is embedded in Admin → Master Data → Company Profile. It only
    reads bank-account metadata so a master-data operator can link a company
    to an existing bank account. Full Bank Accounts page access remains
    protected by _perm_view_bank().
    """
    if _is_admin_role(user):
        return True
    perms = (
        user.permissions
        if isinstance(user.permissions, dict)
        else (user.permissions.model_dump() if user.permissions else {})
    )
    return bool(
        perms.get("can_view_bank")
        or perms.get("can_view_master_data")
    )


def _perm_match_bank(user: User) -> bool:
    """Gate for actions that change reconciliation state (Match / Edit Match /
    Unmatch / Ignore) — distinct from _perm_view_bank, which only gates read
    access to the page. Admin: always allowed. Manager: allowed by default
    (can_match_bank defaults True in DEFAULT_ROLE_PERMISSIONS). Staff: view
    only unless an admin grants can_match_bank via Permission Governance."""
    if _is_admin_role(user):
        return True
    perms = user.permissions if isinstance(user.permissions, dict) else (user.permissions.model_dump() if user.permissions else {})
    return bool(perms.get("can_match_bank"))


async def _bank_master_company_scope(current_user: User = Depends(get_current_user)):
    """Resolve the Bank Accounts scope from the authenticated Master Data list.

    Bank-account IDs are used to navigate to transactions across legal companies
    belonging to the same login. Resolve the list on the server and restore the
    request-local context afterward; client-supplied company IDs never grant
    themselves access.
    """
    owner = is_platform_owner(current_user)
    owner_context_token = set_platform_owner(owner)
    bank_scope_token = set_bank_master_scope(True)
    tenant_ids_token = None
    owner_ids_token = None

    try:
        visible_ids = set()
        list_loaded = False
        try:
            from backend.quotations import list_companies as list_visible_companies
            rows = await list_visible_companies(current_user)
            visible_ids = {
                str(row.get("id") or "").strip()
                for row in (rows or [])
                if isinstance(row, dict) and str(row.get("id") or "").strip()
            }
            list_loaded = True
        except HTTPException:
            raise
        except Exception:
            # Keep existing single-company access if Master Data is temporarily
            # unavailable; do not derive additional IDs from request input.
            visible_ids = set()

        if owner:
            # Only owner-operational companies returned from Master Data are
            # admitted. If the list call failed, retain the existing auth list.
            scoped_ids = visible_ids if list_loaded else set(platform_owner_company_ids())
            owner_ids_token = set_platform_owner_company_ids(scoped_ids)
        else:
            # The request may select any legal company returned by this user's
            # Master Data, but no company from another customer or the owner.
            scoped_ids = visible_ids if list_loaded else set(tenant_company_ids())
            tenant_ids_token = set_tenant_company_ids(scoped_ids)

        yield
    finally:
        if tenant_ids_token is not None:
            reset_tenant_company_ids(tenant_ids_token)
        if owner_ids_token is not None:
            reset_platform_owner_company_ids(owner_ids_token)
        reset_bank_master_scope(bank_scope_token)
        reset_platform_owner(owner_context_token)


# This scope applies only to Bank Accounts routes. Tenant runtime uses it to
# default banking queries to the verified company allow-list; invoicing, tasks,
# clients and other operational modules retain their original company scope.
router.dependencies.append(Depends(_bank_master_company_scope))


# ── Models ────────────────────────────────────────────────────────────────

# ── Cross-place sync helpers ────────────────────────────────────────────────
# Bank details are entered in three places: this Bank Accounts page, Invoice
# Settings and Quotation Settings. The company record holds the single source
# of truth for the firm's primary bank account; these helpers mirror changes
# between the company record and the bank_accounts collection so a bank account
# added/updated in any one place shows up in the other two automatically.

async def sync_bank_account_to_company(account: dict, full_account_number: str = ""):
    """Push a bank account's details onto its linked company record."""
    company_id = account.get("company_id")
    if not company_id:
        return
    update = {
        "bank_name": account.get("bank_name", ""),
        "bank_account_name": account.get("account_holder", ""),
        "bank_account_holder": account.get("account_holder", ""),
        "bank_account_no": full_account_number or account.get("account_number_full", ""),
        "bank_ifsc": account.get("ifsc", ""),
        "bank_branch": account.get("branch", ""),
        "bank_account_type": (account.get("account_type", "current") or "current").capitalize(),
    }
    if account.get("upi_id"):
        update["upi_id"] = account["upi_id"]
    await db.companies.update_one({"id": company_id}, {"$set": update})


async def sync_company_primary_bank_account(company: dict):
    """Upsert the primary bank_accounts doc for a company from its bank fields."""
    if not company:
        return
    company_id = company.get("id")
    if not company_id:
        return
    bank_name = (company.get("bank_name") or "").strip()
    acc_no = (company.get("bank_account_no") or "").strip()
    if not bank_name and not acc_no:
        return  # nothing meaningful to sync yet
    now = datetime.now(timezone.utc).isoformat()
    fields = {
        "company_id": company_id,
        "bank_name": bank_name,
        "account_holder": (company.get("bank_account_name") or company.get("bank_account_holder") or "").strip(),
        "account_number_masked": _mask_account_number(acc_no),
        "account_number_full": acc_no,
        "ifsc": (company.get("bank_ifsc") or "").strip().upper(),
        "branch": (company.get("bank_branch") or "").strip(),
        "account_type": (company.get("bank_account_type") or "current").lower(),
        "upi_id": (company.get("upi_id") or "").strip(),
        "is_primary": True,
        "updated_at": now,
    }
    existing = await db.bank_accounts.find_one({"company_id": company_id, "is_primary": True})
    if existing:
        await db.bank_accounts.update_one({"id": existing["id"]}, {"$set": fields})
    else:
        fields.update({
            "id": str(uuid.uuid4()),
            "opening_balance": 0.0,
            "notes": "Synced from Invoice / Quotation settings",
            "created_by": company.get("created_by", ""),
            "created_at": now,
        })
        await db.bank_accounts.insert_one(fields)


@router.post("/bank-accounts")
async def create_bank_account(payload: BankAccountCreate, current_user: User = Depends(get_current_user)):
    if not _perm_view_bank(current_user):
        raise HTTPException(403, "Access denied. Request access from your admin in Permission Governance.")
    now = datetime.now(timezone.utc).isoformat()
    full_acc_no = re.sub(r"\s+", "", payload.account_number or "")
    doc = {
        "id": str(uuid.uuid4()), "company_id": payload.company_id, "bank_name": payload.bank_name.strip(),
        "account_holder": payload.account_holder.strip(), "account_number_masked": _mask_account_number(payload.account_number),
        "account_number_full": full_acc_no,
        "ifsc": payload.ifsc.strip().upper(), "branch": payload.branch.strip(), "account_type": payload.account_type,
        "opening_balance": float(payload.opening_balance or 0), "upi_id": payload.upi_id.strip(),
        "is_primary": True, "notes": payload.notes.strip(),
        "created_by": current_user.id, "created_at": now,
    }
    # A newly added account becomes this company's primary — clear the flag on
    # any previous primary so exactly one stays marked.
    if payload.company_id:
        await db.bank_accounts.update_many(
            {"company_id": payload.company_id, "is_primary": True}, {"$set": {"is_primary": False}}
        )
    await db.bank_accounts.insert_one(doc)
    # Mirror onto the company record so Invoice + Quotation settings pick it up.
    try:
        await sync_bank_account_to_company(doc, full_acc_no)
    except Exception:
        pass
    doc.pop("_id", None)
    doc.pop("account_number_full", None)
    return doc


@router.get("/bank-accounts/picker-list")
async def get_bank_accounts_picker(company_id: Optional[str] = Query(None), current_user: User = Depends(get_current_user)):
    if not _perm_use_bank_picker(current_user):
        raise HTTPException(403, "Access denied to the bank-account picker.")
    q = {"company_id": company_id} if company_id else {}
    accounts = await db.bank_accounts.find(q, {"_id": 0}).sort("created_at", -1).to_list(500)
    return accounts


@router.get("/bank-accounts")
async def list_bank_accounts(company_id: Optional[str] = Query(None), current_user: User = Depends(get_current_user)):
    if not _perm_view_bank(current_user):
        raise HTTPException(403, "Access denied. Request access from your admin in Permission Governance.")
    q = {"company_id": company_id} if company_id else {}
    accounts = await db.bank_accounts.find(q, {"_id": 0, "account_number_full": 0}).sort("created_at", -1).to_list(500)
    ids = [a["id"] for a in accounts]
    # The listed accounts' lines are read once, not once per account.
    credits, debits = {i: [] for i in ids}, {i: [] for i in ids}
    async for t in db.bank_transactions.find({"bank_account_id": {"$in": ids}},
                                             {"_id": 0, "bank_account_id": 1, "debit": 1, "credit": 1}):
        credits[t["bank_account_id"]].append(float(t.get("credit") or 0))
        debits[t["bank_account_id"]].append(float(t.get("debit") or 0))

    # Last row of the latest date, in the statement's own row order (stmt_seq). Sorting by
    # created_at/id picked a random row of that day, since a whole upload shares created_at.
    # One row per account, asked for together.
    latest = await asyncio.gather(*[
        db.bank_transactions.find_one(
            {"bank_account_id": i, "balance_after": {"$ne": None}},
            {"_id": 0, "balance_after": 1},
            sort=[("date", -1), ("stmt_seq", -1), ("created_at", -1)],
        )
        for i in ids
    ])

    for a, latest_txn in zip(accounts, latest):
        if latest_txn and latest_txn.get("balance_after") is not None:
            balance = latest_txn["balance_after"]
        else:
            balance = a["opening_balance"] + sum(credits[a["id"]]) - sum(debits[a["id"]])

        a["current_balance"] = round(balance, 2)
        a["transaction_count"] = len(credits[a["id"]])
    return accounts


@router.put("/bank-accounts/{bank_account_id}")
async def update_bank_account(bank_account_id: str, payload: BankAccountCreate, current_user: User = Depends(get_current_user)):
    require_finix_action(current_user, "can_view_bank", "edit")
    if not _perm_view_bank(current_user):
        raise HTTPException(403, "Access denied.")
    existing = await db.bank_accounts.find_one({"id": bank_account_id})
    if not existing:
        raise HTTPException(404, "Bank account not found.")
    
    full_acc_no = re.sub(r"\s+", "", payload.account_number or "")
    if "•" in full_acc_no:
        full_acc_no = existing.get("account_number_full") or ""
        masked_acc_no = existing.get("account_number_masked") or ""
    else:
        masked_acc_no = _mask_account_number(payload.account_number)

    doc = {
        "company_id": payload.company_id,
        "bank_name": payload.bank_name.strip(),
        "account_holder": payload.account_holder.strip(),
        "account_number_masked": masked_acc_no,
        "account_number_full": full_acc_no,
        "ifsc": payload.ifsc.strip().upper(),
        "branch": payload.branch.strip(),
        "account_type": payload.account_type,
        "opening_balance": float(payload.opening_balance or 0),
        "upi_id": payload.upi_id.strip(),
        "notes": payload.notes.strip(),
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    
    await db.bank_accounts.update_one({"id": bank_account_id}, {"$set": doc})
    
    if payload.company_id:
        try:
            await sync_bank_account_to_company({**doc, "id": bank_account_id}, full_acc_no)
        except Exception:
            pass
            
    return {"status": "success", "id": bank_account_id}


@router.delete("/bank-accounts/{bank_account_id}")
async def delete_bank_account(bank_account_id: str, current_user: User = Depends(get_current_user)):
    require_finix_action(current_user, "can_view_bank", "delete")
    if not _perm_view_bank(current_user):
        raise HTTPException(403, "Access denied.")
    await db.bank_transactions.delete_many({"bank_account_id": bank_account_id})
    result = await db.bank_accounts.delete_one({"id": bank_account_id})
    if result.deleted_count == 0:
        raise HTTPException(404, "Bank account not found.")
    return {"success": True}



# ── Reset a bank account's statement data (start the upload again) ─────────
class ResetBankInput(BaseModel):
    confirm: str = ""


async def _reset_plan(bank_account_id: str) -> dict:
    acct = await db.bank_accounts.find_one({"id": bank_account_id}, {"_id": 0})
    if not acct:
        raise HTTPException(404, "Bank account not found.")
    txns = await db.bank_transactions.find({"bank_account_id": bank_account_id}, {"_id": 0}).to_list(200000)
    txn_ids = [t["id"] for t in txns if t.get("id")]
    entry_ids = {t["journal_entry_id"] for t in txns if t.get("journal_entry_id")}
    if txn_ids:
        for e in await db.journal_entries.find({"source": "bank", "source_id": {"$in": txn_ids}}, {"_id": 0, "id": 1}).to_list(200000):
            entry_ids.add(e["id"])
    if entry_ids:
        for e in await db.journal_entries.find({"source": "reversal", "source_id": {"$in": list(entry_ids)}}, {"_id": 0, "id": 1}).to_list(200000):
            entry_ids.add(e["id"])
    entries = await db.journal_entries.find({"id": {"$in": list(entry_ids)}}, {"_id": 0}).to_list(200000) if entry_ids else []
    company_id = acct.get("company_id") or next((t.get("company_id") for t in txns if t.get("company_id")), "")
    locked_hits = []
    if entries:
        from backend.accounting_lock import active_lock_through, _coerce_date
        through = await active_lock_through(company_id)
        if through is not None:
            locked_hits = [e["id"] for e in entries if (_coerce_date(e.get("entry_date")) is not None and _coerce_date(e.get("entry_date")) <= through)]
    kinds = {"sale": 0, "purchase": 0, "zte": 0, "other": 0}
    for t in txns:
        mt = t.get("matched_type") or ""
        if mt == "sale": kinds["sale"] += 1
        elif mt == "purchase": kinds["purchase"] += 1
        elif mt.startswith("zte_"): kinds["zte"] += 1
        elif mt: kinds["other"] += 1
    return {"acct": acct, "txns": txns, "entry_ids": sorted(entry_ids), "company_id": company_id,
            "locked": locked_hits, "kinds": kinds}


@router.get("/bank-accounts/{bank_account_id}/reset-preview")
async def reset_bank_preview(bank_account_id: str, current_user: User = Depends(get_current_user)):
    """What a reset would remove and restore — nothing is changed."""
    require_finix_action(current_user, "can_view_bank", "delete")
    if not _perm_view_bank(current_user):
        raise HTTPException(403, "Access denied.")
    plan = await _reset_plan(bank_account_id)
    k = plan["kinds"]
    return {
        "bank_account": plan["acct"].get("bank_name") or plan["acct"].get("account_name") or "Bank account",
        "transactions": len(plan["txns"]),
        "journal_entries": len(plan["entry_ids"]),
        "sales_invoices_set_back": k["sale"], "purchase_bills_set_back": k["purchase"],
        "zero_touch_documents_set_back": k["zte"],
        "blocked_by_lock": len(plan["locked"]),
        "can_reset": not plan["locked"],
        "keeps": ["Sales invoices and every payment recorded on them", "Purchase bills and their payments",
                  "Manual journal entries", "Chart of accounts, parties and settings"],
    }


@router.post("/bank-accounts/{bank_account_id}/reset")
async def reset_bank_account(bank_account_id: str, payload: ResetBankInput, current_user: User = Depends(get_current_user)):
    """Clears one bank account's imported statement so it can be uploaded again.

    Removes the statement lines and every journal entry they created (matches, suspense, reclassify,
    TDS), and puts invoices/bills the bank had settled back to the status they had before. Sales invoices,
    their recorded payments, purchase bills and manual journals are never touched. Refused if any of the
    entries lies in a locked accounting period. This is a deliberate, audited exception to the rule that
    system entries are not deleted, so the ledger ends up as if the statement had never been uploaded."""
    require_finix_action(current_user, "can_view_bank", "delete")
    if not _perm_view_bank(current_user):
        raise HTTPException(403, "Access denied.")
    if (payload.confirm or "").strip().upper() != "RESET":
        raise HTTPException(400, "Type RESET to confirm.")
    plan = await _reset_plan(bank_account_id)
    if plan["locked"]:
        raise HTTPException(400, f"{len(plan['locked'])} journal entr{'y is' if len(plan['locked']) == 1 else 'ies are'} in a locked "
                                 "accounting period. Unlock the period first, then reset.")
    from backend.accounting_lock import snapshot_journal, restore_journal, audit_ledger_event
    entry_ids = plan["entry_ids"]
    snap = await snapshot_journal(entry_ids) if entry_ids else {"entries": [], "lines": []}
    txns = plan["txns"]
    await audit_ledger_event(plan["company_id"], "bank_account_reset", current_user,
                             {"bank_account_id": bank_account_id, "transactions": len(txns), "journal_entries": len(entry_ids)})
    try:
        for t in txns:                                        # invoices/bills the bank had settled go back
            if t.get("matched_type"):
                await _revert_match_effects(t, reverse_journal=False)
        if entry_ids:
            await db.journal_lines.delete_many({"entry_id": {"$in": entry_ids}})
            await db.journal_entries.delete_many({"id": {"$in": entry_ids}})
        await db.bank_transactions.delete_many({"bank_account_id": bank_account_id})
    except Exception:
        await restore_journal(snap)
        raise
    return {"success": True, "transactions_removed": len(txns), "journal_entries_removed": len(entry_ids)}


# ── Statement parsing ─────────────────────────────────────────────────────
def _parse_amount(val) -> float:
    v = _bsp.parse_amount(val)
    return float(v) if v is not None else 0.0


def _clean_balance(val):
    """Running balance from an AI-read row: a finite number or None."""
    v = _bsp.parse_amount(val)
    return v if v is not None and math.isfinite(v) else None


def _statement_warnings(summary: dict) -> List[str]:
    """Plain-language findings of the running-balance check."""
    out: List[str] = []
    chk = summary.get("check") or {}
    if chk.get("rows") and not chk.get("with_balance"):
        out.append("This statement has no running balance column, so the rows could not be cross-checked. "
                   "Compare the totals with the bank's own statement.")
    if chk.get("breaks"):
        out.append(f"{chk['breaks']} place(s) where the running balance does not follow from the row before "
                   "(a row is missing from the file or was misread). Check the period around those dates.")
    if chk.get("swapped"):
        out.append(f"{chk['swapped']} row(s) had debit and credit the wrong way round in the file; "
                   "corrected using the running balance.")
    if chk.get("closing_matches") is False:
        out.append(f"The statement's closing balance ({summary.get('stated_closing_balance')}) differs from the "
                   f"last row's balance ({summary.get('closing_balance')}).")
    if chk.get("skipped"):
        out.append(f"{chk['skipped']} row(s) with an amount but no readable date were left out.")
    return out


async def _read_pdf_statement(contents: bytes, filename: str, password: Optional[str]) -> dict:
    """Text PDFs are read from their tables directly (exact, no AI). Only if that fails or the
    result does not agree with the running balance is the AI reader used; the better of the two
    (fewest balance breaks, then most rows) is kept."""
    import asyncio as _asyncio
    tables, _texts = await _asyncio.to_thread(_bsp.parse_pdf_tables, contents, password)
    if tables and tables["check"].get("ok"):
        tables["reader"] = "pdf_tables"
        return tables
    # Rows laid out as plain text lines (no table grid): read them without AI, using the
    # running balance to tell debits from credits.
    text_read = None
    try:
        text_read, _ = await _asyncio.to_thread(_bsp.parse_pdf_text, _texts)
    except Exception:
        text_read = None
    if text_read and text_read["transactions"]:
        text_read["reader"] = "pdf_text"
        if text_read["check"].get("ok") and (not tables or text_read["check"]["rows"] >= tables["check"]["rows"]):
            return text_read
    # Browser-printed statements (e.g. SBI YONO) whose date and amounts wrap over several lines.
    words_read = None
    try:
        words_read = await _asyncio.to_thread(_bsp.parse_pdf_words, contents, password)
    except Exception:
        words_read = None
    if words_read and words_read["transactions"]:
        words_read["reader"] = "pdf_words"
        if words_read["check"].get("ok") and (not tables or words_read["check"]["rows"] >= tables["check"]["rows"]):
            return words_read
    # Photographed / scanned pages (no text layer): OCR is used only when every row reconciles; a
    # partial OCR read is never accepted, the AI reader gets the file instead.
    ocr_read = None
    if not any((t or "").strip() for t in (_texts or [])):
        try:
            ocr_read = await _asyncio.to_thread(_bsp.parse_scanned_ocr, contents, password)
        except Exception:
            ocr_read = None
        if ocr_read and ocr_read["transactions"] and ocr_read["check"].get("ok"):
            ocr_read["reader"] = "pdf_ocr"
            return ocr_read
        ocr_read = None
    ai_rows = await _parse_pdf_statement_via_ai(contents, filename, password)
    ai = _bsp.finalize(ai_rows) if ai_rows else None
    if ai:
        ai["reader"] = "ai"
    candidates = [c for c in (tables, text_read, words_read, ai) if c and c["transactions"]]
    if not candidates:
        return _bsp.finalize([])
    # Fewest balance breaks first, then the most rows.
    best = min(candidates, key=lambda c: (c["check"]["breaks"], -c["check"]["rows"]))
    if best is tables:
        best["reader"] = "pdf_tables"
    return best


async def _parse_pdf_statement_via_ai(contents: bytes, filename: str, password: Optional[str] = None) -> List[dict]:
    """Scanned / exported PDF statements — use Gemini 2.0 Flash text extraction when
    a digital text layer is present; otherwise fall back to the vision pipeline."""
    from backend.ai_document_reader import _groq_vision_multipage, _get_gemini_model
    import pdfplumber
    import json as _json

    # Try extracting digital text layer first for 100% accuracy and speed
    extracted_pages = []
    try:
        with pdfplumber.open(BytesIO(contents), password=password or "") as pdf:
            for i, text in enumerate(pdf_text.read(contents, pdf.pages[:300], password=password)):
                if text and text.strip():
                    extracted_pages.append((i + 1, text.strip()))
    except Exception:
        extracted_pages = []

    out = []
    if extracted_pages:
        # High-precision digital PDF statement - use text-layer with Gemini 2.0 Flash page-by-page
        try:
            model = _get_gemini_model()
            for page_num, page_text in extracted_pages:
                prompt = (
                    "You are an expert financial data extraction system. Extract EVERY transaction row from this page of a bank statement.\n"
                    f"Page Number: {page_num}\n\n"
                    "Extract each row into a JSON array of objects, with these exact keys:\n"
                    '- "date": string in YYYY-MM-DD format (normalize input dates like "15 Apr 2026", "14/04/26", "23-05-2023", "01/05/23" to YYYY-MM-DD)\n'
                    '- "description": string (the full transaction description/narration/particulars)\n'
                    '- "reference": string (cheque number, UTR number, UPI transaction reference, reference number or empty string if not shown)\n'
                    '- "debit": number (withdrawal / debit / payment amount, positive number, or 0 if none)\n'
                    '- "credit": number (deposit / credit / receipt amount, positive number, or 0 if none)\n'
                    '- "balance_after": number or null (running balance or closing balance after this transaction)\n\n'
                    "Strict Constraints:\n"
                    "1. DO NOT omit any transaction. Extract ALL transactions present on this page.\n"
                    "2. Ensure debit and credit are positive numbers.\n"
                    "3. Return ONLY a valid JSON array of objects. Do not wrap in markdown fences or include any other text.\n\n"
                    f"PAGE TEXT:\n{page_text}"
                )
                try:
                    response = await model.generate_content_async(prompt)
                    answer = response.text
                    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", answer.strip(), flags=re.I | re.S).strip()
                    m = re.search(r"\[.*\]", cleaned, re.S)
                    if m:
                        cleaned = m.group(0)
                    rows = _json.loads(cleaned)
                    for r in rows if isinstance(rows, list) else []:
                        d = _bsp.parse_date(r.get("date"))
                        if not d:
                            continue
                        out.append({
                            "date": d,
                            "description": str(r.get("description", "")).strip(),
                            "reference": str(r.get("reference", "")).strip(),
                            "debit": round(abs(_parse_amount(r.get("debit"))), 2),
                            "credit": round(abs(_parse_amount(r.get("credit"))), 2),
                            "balance_after": _clean_balance(r.get("balance_after")),
                        })
                except Exception as page_err:
                    import logging
                    logging.getLogger("bank_accounts").warning(f"Failed to parse page {page_num}: {page_err}")
                    continue
            if out:
                return out
        except Exception:
            # Fall back to image-based pipeline if digital extraction or parsing fails
            pass

    # Render pages as images and route through the batched OCR pipeline. The
    # ai_provider helper transparently batches Groq to <=3 images/request
    # (retry+split, ordered merge) so callers no longer need a hard 10-page
    # cap. We still cap at 50 pages to keep memory bounded.
    page_images = []
    try:
        with pdfplumber.open(BytesIO(contents), password=password or "") as pdf:
            for page in pdf.pages[:100]:
                try:
                    pil_img = page.to_image(resolution=150).original
                    if pil_img.mode not in ("RGB", "L"):
                        pil_img = pil_img.convert("RGB")
                    buf = BytesIO()
                    pil_img.save(buf, format="JPEG", quality=85)
                    page_images.append((base64.b64encode(buf.getvalue()).decode(), "image/jpeg"))
                    del pil_img, buf
                except Exception:
                    # Skip only the broken page; keep processing the rest.
                    continue
    except Exception:
        return []
    if not page_images:
        return []
    prompt = (
        "This is a bank statement. Extract every transaction row as a JSON array, "
        "one object per row, with keys: date (YYYY-MM-DD), description, reference, "
        "debit (number, 0 if none), credit (number, 0 if none), balance_after (number or null). "
        "Return ONLY the JSON array, no markdown fences, no explanation."
    )
    try:
        answer = await _groq_vision_multipage(page_images, prompt)
    except Exception:
        # Batched OCR failed entirely — return empty so the caller can surface
        # a structured "no transactions read" response instead of a hard 500.
        return []
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", (answer or "").strip(), flags=re.I | re.S).strip()
    m = re.search(r"\[.*\]", cleaned, re.S)
    if m:
        cleaned = m.group(0)
    try:
        rows = _json.loads(cleaned)
    except Exception:
        return []
    out = []
    for r in rows if isinstance(rows, list) else []:
        d = _bsp.parse_date(r.get("date"))
        if not d:
            continue
        out.append({
            "date": d, "description": str(r.get("description", "")).strip(),
            "reference": str(r.get("reference", "")).strip(),
            "debit": round(abs(_parse_amount(r.get("debit"))), 2),
            "credit": round(abs(_parse_amount(r.get("credit"))), 2),
            "balance_after": _clean_balance(r.get("balance_after")),
        })
    return out


# ── NLP Normalization and Machine Learning Learner ─────────────────────────
def normalize_description(desc: str) -> str:
    if not desc:
        return ""
    # Convert to lowercase
    s = desc.lower()
    # Strip all digits (removes transaction numbers, dates, times, cheques, timestamps)
    s = re.sub(r'\d+', ' ', s)
    # Strip common non-alphabetic punctuation and noise characters
    s = re.sub(r'[\/\-\_\,\.\:\;\#\*\+\=\[\]\(\)\{\}\&]', ' ', s)
    # Normalize whitespaces to single space
    s = re.sub(r'\s+', ' ', s)
    return s.strip()


async def learn_transaction_match(description: str, matched_type: str, matched_id: str, matched_label: str,
                                  company_id: str = "", debit: float = 0.0, credit: float = 0.0, reference: str = "",
                                  party_key: str = "", party_name: str = ""):
    """Remember how a person classified a bank line, so the same party is recognised next time.

    Two memories, both kept per company: the exact narration pattern (old behaviour) and the PARTY
    (UPI id / NEFT remitter / card merchant / mandate biller) in `bank_party_rules`, which survives
    the wrapping, truncation and changing reference numbers that make exact text never repeat."""
    now = datetime.now(timezone.utc).isoformat()
    normalized = normalize_description(description)
    if len(normalized) >= 4:
        flt = {"pattern": normalized, "company_id": company_id or ""}
        old = await db.bank_learned_mappings.find_one(flt, {"_id": 0})
        fields = {"matched_type": matched_type, "matched_id": matched_id, "matched_label": matched_label, "updated_at": now,
                  "score": int((old or {}).get("score") or 0) + 1}
        if old:
            await db.bank_learned_mappings.update_one(flt, {"$set": fields})
        else:
            await db.bank_learned_mappings.insert_one({**flt, **fields})
    parsed_party = _bn.parse_narration(description, reference)
    if party_key:                                      # a line a person split out of a group: it has its own party
        parsed_party = {**parsed_party, "key": party_key, "party": party_name or parsed_party.get("party")}
    key = parsed_party.get("key")
    if not key or not company_id:
        return
    direction = "debit" if float(debit or 0) > 0 else "credit"
    flt = {"company_id": company_id, "key": key, "direction": direction}
    existing = await db.bank_party_rules.find_one(flt, {"_id": 0})
    fields = {"matched_type": matched_type, "matched_id": matched_id, "matched_label": matched_label, "updated_at": now,
              "party": parsed_party.get("party") or ""}
    if not existing:
        await db.bank_party_rules.insert_one({**flt, **fields, "hits": 1, "conflicts": 0, "created_at": now})
    elif existing.get("matched_type") == matched_type and existing.get("matched_id") == matched_id:
        await db.bank_party_rules.update_one(flt, {"$set": {**fields, "hits": int(existing.get("hits") or 0) + 1}})
    else:
        # The person chose something different: latest choice wins, but the disagreement is remembered so the
        # rule is only suggested (never posted by itself) until it has been confirmed again.
        await db.bank_party_rules.update_one(flt, {"$set": {**fields, "hits": 1, "conflicts": int(existing.get("conflicts") or 0) + 1}})


def _is_sales_income(acct: Optional[dict]) -> bool:
    """The operating-sales income head (Sales / Fee Income and its siblings)."""
    if not acct or str(acct.get("type") or "").lower() != "income":
        return False
    return str(acct.get("code") or "") == "4000" or str(acct.get("sub_type") or "") == "operating_income"


async def _sales_already_booked(company_id: str) -> bool:
    """True when this company raises invoices. Their sales income is booked by the invoice itself
    (Dr Receivable / Cr Sales), so the money arriving in the bank must settle the receivable and
    must never be booked as sales a second time."""
    return bool(await db.invoices.find_one(
        {"company_id": company_id, "status": {"$ne": "cancelled"}, "invoice_type": {"$nin": ["proforma", "estimate"]}},
        {"_id": 0, "id": 1}))


async def _credit_to_sales_blocked(company_id: str, acct: Optional[dict], is_credit: bool) -> bool:
    return bool(is_credit and _is_sales_income(acct) and await _sales_already_booked(company_id))


_SALES_DOUBLE_MSG = ("Sales income is already booked from your invoices, so money received from a customer must settle the "
                     "invoice (or go to Accounts Receivable), not be posted to Sales again. Pick the invoice, "
                     "Accounts Receivable, or another income head such as Other Income.")


async def _similar_party_rule(company_id: str, key: str, direction: str, rules: Optional[List[dict]] = None) -> Optional[dict]:
    """A taught rule for a party spelled a little differently. Only account-head rules count, and the caller
    treats the result as a SUGGESTION: two similar names are not proof of the same payee."""
    if rules is None:
        rules = await db.bank_party_rules.find({"company_id": company_id, "direction": direction}, {"_id": 0}).to_list(5000)
    best = None
    for r in rules:
        if r.get("direction") != direction or r.get("matched_type") not in ("expense", "asset", "liability", "revenue", "equity"):
            continue
        if _bn.similar_keys(key, r.get("key")) and (not best or int(r.get("hits") or 0) > int(best.get("hits") or 0)):
            best = r
    return best


async def _party_rule_match(company_id: str, txn: dict) -> Optional[dict]:
    """A match learned for this party. Account heads post by themselves once a person has taught them
    (unless the rule was contradicted and not yet re-confirmed); a bill/invoice party only matches an open
    document of about the same amount."""
    parsed = _bn.parse_narration(txn.get("description", ""), txn.get("reference", ""))
    key = parsed.get("key")
    if not key or not company_id:
        return None
    direction = "debit" if float(txn.get("debit") or 0) > 0 else "credit"
    rule = await db.bank_party_rules.find_one({"company_id": company_id, "key": key, "direction": direction}, {"_id": 0})
    if not rule and txn.get("party_key"):
        rule = await db.bank_party_rules.find_one({"company_id": company_id, "key": txn["party_key"], "direction": direction}, {"_id": 0})
    if not rule:
        for cand in _bn.split_candidates(txn.get("description", "")):
            rule = await db.bank_party_rules.find_one({"company_id": company_id, "key": cand, "direction": direction}, {"_id": 0})
            if rule:
                break
    if not rule:
        sim = await _similar_party_rule(company_id, key, direction)
        if sim:
            acct = await db.chart_of_accounts.find_one({"id": sim.get("matched_id"), "company_id": company_id}, {"_id": 0, "id": 1, "name": 1, "type": 1, "code": 1, "sub_type": 1})
            if acct and await _credit_to_sales_blocked(company_id, acct, direction == "credit"):
                return None
            if acct:
                return {"type": sim["matched_type"], "id": sim["matched_id"], "label": sim.get("matched_label") or acct.get("name", "Account"),
                        "company_id": company_id, "source": "ml_party_similar"}
        return None
    sure = int(rule.get("hits") or 0) >= 2 or (int(rule.get("hits") or 0) >= 1 and not int(rule.get("conflicts") or 0))
    mtype, mid, mlabel = rule.get("matched_type"), rule.get("matched_id"), rule.get("matched_label")
    if mtype in ("expense", "asset", "liability", "revenue", "equity"):
        acct = await db.chart_of_accounts.find_one({"id": mid, "company_id": company_id}, {"_id": 0, "id": 1, "name": 1, "type": 1, "code": 1, "sub_type": 1})
        if not acct:
            return None
        if await _credit_to_sales_blocked(company_id, acct, direction == "credit"):
            return None   # an old rule that would book a customer's receipt as sales a second time
        match = {"type": mtype, "id": mid, "label": mlabel or acct.get("name", "Account"), "company_id": company_id}
        if not sure:
            match["source"] = "ml_party"
        else:
            match["learned"] = True
        return match
    amount = float(txn.get("debit") or txn.get("credit") or 0)
    if mtype == "purchase" and txn.get("debit"):
        bill = await db.purchase_invoices.find_one({"company_id": company_id, "payment_status": {"$ne": "paid"}, "supplier_name": mlabel}, {"_id": 0})
        gt = float((bill or {}).get("grand_total") or 0)
        if bill and abs(gt - amount) <= max(1.0, amount * 0.05):
            return {"type": "purchase", "id": bill["id"], "label": bill.get("supplier_name") or "Purchase invoice", "grand_total": gt, "source": "ml_party"}
    if mtype == "sale" and txn.get("credit"):
        # A person has said this payer pays this client. Among that client's open invoices, the one of exactly
        # this amount (oldest first) is settled by itself; anything only close is left as a suggestion.
        taught = await db.invoices.find_one({"id": mid, "company_id": company_id}, {"_id": 0, "client_name": 1})
        client = (taught or {}).get("client_name") or mlabel
        open_inv = await db.invoices.find({"company_id": company_id, "status": {"$nin": ["paid", "cancelled"]}, "client_name": client,
                                           "invoice_type": {"$nin": ["proforma", "estimate", "credit_note"]}}, {"_id": 0}).to_list(500)

        def _gt(i):
            due = i.get("amount_due")
            return float(due) if due is not None else float(i.get("grand_total") or i.get("total_amount") or i.get("total") or 0)
        exact = sorted([i for i in open_inv if abs(_gt(i) - amount) <= 1.0], key=lambda i: str(i.get("invoice_date") or ""))
        if exact:
            inv = exact[0]
            m = {"type": "sale", "id": inv.get("id"), "label": inv.get("client_name") or "Sale invoice", "grand_total": float(inv.get("grand_total") or 0)}
            if sure and not await _has_real_receipts(inv.get("id")):
                m["learned"] = True
            else:
                m["source"] = "ml_party"
            return m
        near = [i for i in open_inv if abs(_gt(i) - amount) <= max(1.0, amount * 0.05)]
        if near:
            inv = near[0]
            return {"type": "sale", "id": inv.get("id"), "label": inv.get("client_name") or "Sale invoice",
                    "grand_total": float(inv.get("grand_total") or 0), "source": "ml_party"}
    return None


# ── Matching + auto journal posting ───────────────────────────────────────
# ── Matching evidence ────────────────────────────────────────────────────────
# A bank line is posted against an invoice/bill automatically only when exactly
# ONE open document has the same amount (within Rs 1) AND the narration names
# that party or carries its invoice number. Anything weaker (amount only, two or
# more equal amounts, a short or part payment) is only SUGGESTED for a person to
# confirm, because identical amounts across clients are common.
_GENERIC_NAME_WORDS = {
    "PRIVATE", "PVT", "LIMITED", "LTD", "LLP", "AND", "THE", "COMPANY", "CO", "CORP", "CORPORATION",
    "INDIA", "ENTERPRISE", "ENTERPRISES", "SERVICES", "SERVICE", "SOLUTIONS", "SOLUTION", "TRADERS",
    "INDUSTRIES", "GROUP", "INTERNATIONAL", "ASSOCIATES", "AGENCY", "OPC", "HUF", "M/S", "MS",
}


_DOC_LOOKBACK_DAYS = 365   # an invoice can be paid long after it was raised


@lru_cache(maxsize=100000)
def _norm_text_cached(value: str) -> str:
    return " ".join(re.sub(r"[^A-Z0-9]+", " ", value.upper()).split())


def _norm_text(value) -> str:
    return _norm_text_cached(str(value or ""))



def _name_evidence(desc_norm: str, name: str) -> bool:
    """The narration names this party: two distinctive words of its name (or its only one)."""
    tokens = [t for t in _norm_text(name).split() if len(t) >= 3 and t not in _GENERIC_NAME_WORDS]
    if not tokens:
        return False
    padded = f" {desc_norm} "
    hits = sum(1 for t in dict.fromkeys(tokens) if f" {t} " in padded)
    return hits >= min(2, len(set(tokens)))


def _ref_evidence(desc_compact: str, doc_no: str) -> bool:
    """The narration carries this document's number (separators ignored)."""
    no = re.sub(r"[^A-Z0-9]", "", str(doc_no or "").upper())
    return len(no) >= 5 and no in desc_compact


@lru_cache(maxsize=20000)
def _ordinal(value: str) -> Optional[int]:
    try:
        return date.fromisoformat(value[:10]).toordinal()
    except Exception:
        return None


def _days_apart(a, b) -> Optional[int]:
    x, y = _ordinal(str(a or "")), _ordinal(str(b or ""))
    return None if x is None or y is None else abs(x - y)


def _pick_document(amount: float, desc: str, candidates: List[dict], amount_of, name_of, no_of, date_of=None, txn_date=None):
    """(document, how) where how is "auto" or a suggestion reason; (None, None) if nothing fits.

    Customers usually pay weeks after the invoice, so an old open document is a fair candidate when the
    narration names the party or carries its number. With no such evidence only a document dated within
    30 days of the payment may be suggested (an amount alone proves little over a long period)."""
    desc_norm = _norm_text(desc)
    desc_compact = desc_norm.replace(" ", "")
    scored = []
    for c in candidates:
        due = float(amount_of(c) or 0)
        if due <= 0:
            continue
        diff = abs(due - amount)
        if due < amount - max(1.0, amount * 0.01):
            continue    # smaller than the payment: cannot be an exact, close or part match
        evidence = _name_evidence(desc_norm, name_of(c)) or _ref_evidence(desc_compact, no_of(c))
        gap = _days_apart(date_of(c), txn_date) if (date_of and txn_date) else None
        scored.append({"c": c, "exact": diff <= 1.0, "near": diff <= max(1.0, amount * 0.01),
                       "part": evidence and amount < due - 1.0, "evidence": evidence,
                       "recent": gap is None or gap <= 30, "date": str(date_of(c) or "")[:10] if date_of else ""})
    sure = [x for x in scored if x["exact"] and x["evidence"]]
    if len(sure) == 1:
        return sure[0]["c"], "auto"
    names = {_norm_text(name_of(x["c"])) for x in sure}
    if len(sure) > 1 and len(names) == 1 and "" not in names:
        # the same customer has several open invoices of this very amount (a monthly fee, say): the
        # money settles the oldest first. Only which one is closed differs, never the totals.
        return sorted(sure, key=lambda x: x["date"])[0]["c"], "auto"
    for group, why in (
        (sure, "ambiguous"),
        ([x for x in scored if x["near"] and x["evidence"]], "short_payment"),
        ([x for x in scored if x["part"]], "part_payment"),
        ([x for x in scored if x["exact"] and x["recent"]], "amount_only"),
        ([x for x in scored if x["near"] and x["recent"]], "amount_only"),
    ):
        if group:
            return group[0]["c"], why
    return None, None


async def _has_real_receipts(invoice_id: str) -> bool:
    return bool(await db.payments.find_one({"invoice_id": invoice_id, "auto_generated": {"$ne": True}}, {"_id": 0, "id": 1}))


async def _match_transaction(company_id: str, txn: dict, cache: Optional[dict] = None) -> Optional[dict]:
    """The best match for a bank line: a certain invoice/bill match first; otherwise what a person has already
    taught Finix about this party (account heads post by themselves); otherwise weaker suggestions."""
    doc_match = await _match_documents(company_id, txn, cache)
    if doc_match and not doc_match.get("source"):
        return doc_match
    party = await _party_rule_match(company_id, txn)
    if party and party.get("learned"):
        return party
    return doc_match or party


async def _fetch_candidates(cache: Optional[dict], name: str, collection, base_query: dict, date_of, date_field: str,
                            window_from: str, window_to: str, limit: int) -> List[dict]:
    """Open documents dated within the window. During a statement import the whole statement's window is read
    once and filtered per line (one query per kind instead of one per row); documents already settled by an
    earlier line of the same import are left out."""
    if cache is None:
        return await collection.find({**base_query, date_field: {"$gte": window_from, "$lte": window_to}}, {"_id": 0}).to_list(limit)
    if name not in cache:
        lo, hi = cache["range"]
        cache[name] = await collection.find({**base_query, date_field: {"$gte": lo, "$lte": hi}}, {"_id": 0}).to_list(limit * 4)
    used = cache.setdefault("used", set())
    return [d for d in cache[name] if window_from <= str(date_of(d) or "")[:10] <= window_to and d.get("id") not in used]


async def _match_documents(company_id: str, txn: dict, cache: Optional[dict] = None) -> Optional[dict]:
    """Find the invoice / bill (or a legacy Zero-Touch document) a bank line settles,
    within +/-30 days of the document date and in the bank account's own company.

    Returns a match dict. A match WITHOUT a "source" key is posted automatically;
    one WITH "source" is stored as a suggestion for a person to approve (see
    _pick_document for when each applies). Falls back to learned patterns."""
    txn_date = txn["date"]
    try:
        dt = datetime.strptime(txn_date, "%Y-%m-%d")
    except Exception:
        return None
    window_from = (dt - timedelta(days=_DOC_LOOKBACK_DAYS)).date().isoformat()
    window_to = (dt + timedelta(days=30)).date().isoformat()
    desc = txn.get("description") or ""

    def _as_suggestion(match: dict, why: str) -> dict:
        if why != "auto":
            match["source"] = why
        return match

    if txn["debit"] > 0:
        amount = txn["debit"]
        zte = await _fetch_candidates(
            cache, "zte_purchase", db.zte_processed_documents,
            {"company_id": company_id, "status": "posted", "settled": {"$ne": True}, "extracted.document_type": "PURCHASE"},
            lambda d: (d.get("extracted") or {}).get("invoice_date"), "extracted.invoice_date", window_from, window_to, 2000)
        doc, why = _pick_document(
            amount, desc, zte,
            lambda c: c.get("amount_inr") or (c.get("extracted") or {}).get("total_invoice_value"),
            lambda c: (c.get("extracted") or {}).get("vendor_or_customer_name"),
            lambda c: (c.get("extracted") or {}).get("invoice_number"),
            lambda c: (c.get("extracted") or {}).get("invoice_date"), txn_date)
        if doc:
            inr_total = doc.get("amount_inr") or float((doc.get("extracted") or {}).get("total_invoice_value") or 0)
            vendor = (doc.get("extracted") or {}).get("vendor_or_customer_name") or "Zero-Touch purchase"
            return _as_suggestion({"type": "zte_purchase", "id": doc["id"], "label": vendor, "ap_amount": inr_total}, why)

        bills = await _fetch_candidates(
            cache, "bills", db.purchase_invoices,
            {"company_id": company_id, "payment_status": {"$ne": "paid"}, "status": {"$ne": "cancelled"}},
            lambda d: d.get("invoice_date"), "invoice_date", window_from, window_to, 2000)
        doc, why = _pick_document(amount, desc, bills, lambda c: c.get("grand_total"),
                                  lambda c: c.get("supplier_name"), lambda c: c.get("invoice_no"),
                                  lambda c: c.get("invoice_date"), txn_date)
        if doc:
            if why == "auto" and float(doc.get("paid_amount") or 0) > 0:
                why = "already_part_paid"
            return _as_suggestion({"type": "purchase", "id": doc["id"],
                                   "label": doc.get("supplier_name") or doc.get("invoice_no") or "Purchase invoice",
                                   "grand_total": float(doc.get("grand_total") or 0)}, why)

    elif txn["credit"] > 0:
        amount = txn["credit"]
        zte = await _fetch_candidates(
            cache, "zte_sale", db.zte_processed_documents,
            {"company_id": company_id, "status": "posted", "settled": {"$ne": True}, "extracted.document_type": "SALE"},
            lambda d: (d.get("extracted") or {}).get("invoice_date"), "extracted.invoice_date", window_from, window_to, 2000)
        doc, why = _pick_document(
            amount, desc, zte,
            lambda c: c.get("amount_inr") or (c.get("extracted") or {}).get("total_invoice_value"),
            lambda c: (c.get("extracted") or {}).get("vendor_or_customer_name"),
            lambda c: (c.get("extracted") or {}).get("invoice_number"),
            lambda c: (c.get("extracted") or {}).get("invoice_date"), txn_date)
        if doc:
            inr_total = doc.get("amount_inr") or float((doc.get("extracted") or {}).get("total_invoice_value") or 0)
            customer = (doc.get("extracted") or {}).get("vendor_or_customer_name") or "Zero-Touch sale"
            return _as_suggestion({"type": "zte_sale", "id": doc["id"], "label": customer, "ar_amount": inr_total}, why)

        invoices = await _fetch_candidates(
            cache, "invoices", db.invoices,
            {"company_id": company_id, "status": {"$ne": "cancelled"},
             "invoice_type": {"$nin": ["proforma", "estimate", "credit_note"]}},
            lambda d: d.get("invoice_date"), "invoice_date", window_from, window_to, 5000)
        # An invoice marked "paid" with no real receipt (typical of imported invoices) only has a
        # receipt the system created to match its status. The real money arrives as this bank line:
        # it must settle that invoice (replacing the system receipt), not be parked in Suspense,
        # or the same money is counted in Bank twice.
        paid_ids = [c["id"] for c in invoices if c.get("status") == "paid" and not c.get("paid_bank_txn_id")]
        really_paid = set()
        if paid_ids:
            really_paid = {p["invoice_id"] for p in await db.payments.find(
                {"invoice_id": {"$in": paid_ids}, "auto_generated": {"$ne": True}}, {"_id": 0, "invoice_id": 1}).to_list(None)}
        invoices = [c for c in invoices if c.get("status") != "paid"
                    or (not c.get("paid_bank_txn_id") and c["id"] not in really_paid)]

        def _due(c):
            if c.get("status") == "paid":  # paid only on paper: the whole amount is what arrives
                return float(c.get("grand_total") or 0)
            due = c.get("amount_due")
            return float(due) if due is not None else float(c.get("grand_total") or c.get("total_amount") or c.get("total") or 0)
        doc, why = _pick_document(amount, desc, invoices, _due, lambda c: c.get("client_name"), lambda c: c.get("invoice_no"),
                                  lambda c: c.get("invoice_date"), txn_date)
        if doc:
            if why == "auto" and await _has_real_receipts(doc.get("id")):
                why = "receipt_already_recorded"
            total = float(doc.get("grand_total") or doc.get("total_amount") or doc.get("total") or 0)
            return _as_suggestion({"type": "sale", "id": doc.get("id"),
                                   "label": doc.get("client_name") or doc.get("invoice_no") or "Sale invoice",
                                   "grand_total": total}, why)

    # ── FALLBACK: Check Machine Learning Learned Mappings ──
    normalized = normalize_description(txn.get("description", ""))
    if normalized:
        learned = await db.bank_learned_mappings.find_one({"pattern": normalized, "company_id": company_id or ""})
        if learned:
            mtype = learned.get("matched_type")
            mid = learned.get("matched_id")
            mlabel = learned.get("matched_label")
            if mtype in ("expense", "suspense", "asset", "liability", "revenue", "equity"):
                acct = await db.chart_of_accounts.find_one({"id": mid})
                if acct and await _credit_to_sales_blocked(company_id, acct, float(txn.get("credit") or 0) > 0):
                    acct = None
                if acct:
                    return {
                        "type": mtype,
                        "id": mid,
                        "label": mlabel or acct.get("name", "Account"),
                        "source": "ml_learned"
                    }
            elif mtype == "purchase":
                amount = txn.get("debit") or 0.0
                if amount > 0:
                    bill = await db.purchase_invoices.find_one({
                        "company_id": company_id,
                        "payment_status": {"$ne": "paid"},
                        "supplier_name": mlabel,
                    })
                    if bill:
                        gt = float(bill.get("grand_total") or 0)
                        if abs(gt - amount) <= max(1.0, amount * 0.05):
                            return {
                                "type": "purchase",
                                "id": bill["id"],
                                "label": bill.get("supplier_name") or bill.get("invoice_no") or "Purchase invoice",
                                "grand_total": gt,
                                "source": "ml_learned_bill"
                            }
            elif mtype == "sale":
                amount = txn.get("credit") or 0.0
                if amount > 0:
                    invoice = await db.invoices.find_one({
                        "company_id": company_id,
                        "status": {"$nin": ["paid", "cancelled"]},
                        "client_name": mlabel,
                    })
                    if invoice:
                        gt = float(invoice.get("grand_total") or invoice.get("total_amount") or invoice.get("total") or 0)
                        if abs(gt - amount) <= max(1.0, amount * 0.05):
                            return {
                                "type": "sale",
                                "id": invoice.get("id"),
                                "label": invoice.get("client_name") or invoice.get("invoice_no") or "Sale invoice",
                                "grand_total": gt,
                                "source": "ml_learned_invoice"
                            }

    return None


async def _snapshot_prev_match_status(match: dict) -> Optional[str]:
    """Reads the matched record's current status *before* a match overwrites
    it, so Unmatch / Edit Match can restore the exact prior value instead of
    guessing a generic 'unpaid' state. Read-only — never mutates anything."""
    if match["type"] == "purchase":
        rec = await db.purchase_invoices.find_one({"id": match["id"]}, {"_id": 0, "payment_status": 1})
        return (rec or {}).get("payment_status")
    if match["type"] in ("sale",):
        rec = await db.invoices.find_one({"id": match["id"]}, {"_id": 0, "status": 1})
        return (rec or {}).get("status")
    if match["type"] in ("zte_purchase", "zte_sale"):
        rec = await db.zte_processed_documents.find_one({"id": match["id"]}, {"_id": 0, "settled": 1})
        return "settled" if (rec or {}).get("settled") else "unsettled"
    return None


async def _revert_match_effects(txn: dict, reverse_journal: bool = True):
    """Reverses only the reconciliation side-effects of a match — the journal
    entry it posted and the paid/settled flag it set on the matched record —
    restoring the record's exact prior status. Never touches the invoice,
    purchase bill, receipt, GST filing, or audit history themselves; the
    record stays fully intact and simply becomes available to match again.
    Shared by Unmatch and Edit Match so both behave identically."""
    if txn.get("linked_payment_id"):
        # The line was linked to a receipt entered by hand: that receipt (and its entry) belongs to the invoice,
        # not to this bank line, so only the link is removed.
        ids = list(txn.get("linked_payment_ids") or []) or [txn["linked_payment_id"]]
        await db.payments.update_many({"id": {"$in": ids}}, {"$unset": {"bank_txn_id": ""}})
        if txn.get("id"):
            await db.bank_transactions.update_one({"id": txn["id"]}, {"$set": {"linked_payment_id": None, "linked_payment_ids": []}})
        return

    if txn.get("journal_entry_id") and reverse_journal:
        from backend.accounting_lock import reverse_journal_entry
        try:
            await reverse_journal_entry(
                txn["journal_entry_id"],
                "Bank reconciliation match removed or changed",
                "system",
            )
        except HTTPException:
            raise
        except Exception as exc:
            import logging
            logging.getLogger("bank_accounts").exception(
                "Unable to reverse bank reconciliation journal entry %s", txn["journal_entry_id"]
            )
            raise HTTPException(500, "Bank reconciliation could not be safely reversed.") from exc

    mtype, mid = txn.get("matched_type"), txn.get("matched_id")
    prev_status = txn.get("prev_match_status")
    now = datetime.now(timezone.utc).isoformat()

    if mtype == "purchase" and mid:
        bill = await db.purchase_invoices.find_one({"id": mid}, {"_id": 0, "grand_total": 1, "status": 1}) or {}
        prev_paid = round(float(txn.get("prev_amount_paid") or 0), 2)
        bill_total = float(bill.get("grand_total") or 0)
        reg = {}
        if bill.get("status") != "cancelled":
            reg = {"status": "paid" if bill_total and prev_paid >= bill_total - 1.0 else ("partially_paid" if prev_paid > 0 else "outstanding"),
                   "amount_paid": prev_paid, "amount_due": round(max(0.0, bill_total - prev_paid), 2)}
        await db.purchase_invoices.update_one(
            {"id": mid},
            {
                "$set": {"payment_status": prev_status, "paid_amount": prev_paid, **reg,
                         "updated_at": now},
                "$unset": {"paid_date": "", "paid_bank_txn_id": "", "journal_entry_id": ""},
            },
        )
    elif mtype == "sale" and mid:
        restored_status = prev_status or "sent"
        history_entry = {"status": restored_status, "changed_at": now, "changed_by": "system (bank unmatch)"}
        rec = await db.invoices.find_one({"id": mid}, {"_id": 0, "grand_total": 1, "total_amount": 1, "total": 1})
        due_total = float((rec or {}).get("grand_total") or (rec or {}).get("total_amount") or (rec or {}).get("total") or 0)
        prev_paid = float(txn.get("prev_amount_paid") or 0)
        await db.invoices.update_one(
            {"id": mid},
            {
                "$set": {"status": restored_status, "amount_paid": round(prev_paid, 2),
                         "amount_due": round(max(due_total - prev_paid, 0.0), 2), "updated_at": now},
                "$unset": {"paid_bank_txn_id": "", "journal_entry_id": ""},
                "$push": {"status_history": history_entry},
            },
        )
    elif mtype in ("zte_purchase", "zte_sale") and mid:
        await db.zte_processed_documents.update_one(
            {"id": mid},
            {"$set": {"settled": False}, "$unset": {"settled_bank_txn_id": "", "settled_journal_entry_id": ""}},
        )


async def _auto_post_for_match(company_id: str, txn: dict, match: dict, created_by: str) -> Optional[str]:
    txn["prev_match_status"] = await _snapshot_prev_match_status(match)
    bank_acct_id = await get_default_account_id(company_id, "1010")  # Bank Accounts
    if not bank_acct_id:
        return None

    if match["type"] == "zte_purchase":
        # This invoice already posted Dr Expense / Dr ITC / Cr Accounts
        # Payable via the Zero-Touch Entry Engine — settle that payable
        # rather than booking the expense a second time.
        ap_acct_id = await get_default_account_id(company_id, "2000")  # Accounts Payable
        if not ap_acct_id:
            return None
        entry = await try_auto_post(
            company_id, txn["date"], f"Payment to {match['label']} — settles Zero-Touch Entry invoice (bank statement)",
            [
                {"account_id": ap_acct_id, "account_name": "Accounts Payable", "debit": txn["debit"], "credit": 0},
                {"account_id": bank_acct_id, "account_name": "Bank Accounts", "debit": 0, "credit": txn["debit"]},
            ],
            "bank", txn["id"], created_by,
        )
        if entry:
            await db.zte_processed_documents.update_one(
                {"id": match["id"]},
                {"$set": {"settled": True, "settled_bank_txn_id": txn["id"], "settled_journal_entry_id": entry["id"]}},
            )
        return entry["id"] if entry else None

    if match["type"] == "zte_sale":
        ar_acct_id = await get_default_account_id(company_id, "1100")  # Accounts Receivable
        if not ar_acct_id:
            return None
        entry = await try_auto_post(
            company_id, txn["date"], f"Receipt from {match['label']} — settles Zero-Touch Entry invoice (bank statement)",
            [
                {"account_id": bank_acct_id, "account_name": "Bank Accounts", "debit": txn["credit"], "credit": 0},
                {"account_id": ar_acct_id, "account_name": "Accounts Receivable", "debit": 0, "credit": txn["credit"]},
            ],
            "bank", txn["id"], created_by,
        )
        if entry:
            await db.zte_processed_documents.update_one(
                {"id": match["id"]},
                {"$set": {"settled": True, "settled_bank_txn_id": txn["id"], "settled_journal_entry_id": entry["id"]}},
            )
        return entry["id"] if entry else None

    if match["type"] in ("expense", "suspense", "asset", "liability", "revenue", "equity"):
        # Match a bank line directly to a chart-of-accounts head (any expense
        # ledger, or the parking "Suspense Account" 9998). match["id"] is the
        # chart_of_accounts.id — NOT an invoice id.
        #
        # Debit line (money paid out) → Dr <chosen head>  / Cr Bank
        # Credit line (money received) → Dr Bank            / Cr <chosen head>
        #
        # "Suspense" is just the same posting against account 9998, chosen
        # explicitly when the correct head isn't known yet. Later, the user
        # opens the Suspense ledger, unmatches, and re-matches to the real
        # expense head — the reversal + fresh posting keeps the trail clean.
        acct = await db.chart_of_accounts.find_one({"id": match["id"]}, {"_id": 0})
        if not acct:
            return None
        acct_name = acct.get("name", "Account")
        amt = float(txn.get("debit") or 0) or float(txn.get("credit") or 0)
        is_debit = bool(txn.get("debit"))
        if await _credit_to_sales_blocked(match.get("company_id") or txn.get("company_id", "") or company_id, acct, not is_debit):
            raise HTTPException(409, _SALES_DOUBLE_MSG)
        if is_debit:
            lines = [
                {"account_id": acct["id"], "account_name": acct_name, "debit": amt, "credit": 0},
                {"account_id": bank_acct_id, "account_name": "Bank Accounts", "debit": 0, "credit": amt},
            ]
            narration_verb = "Payment"
        else:
            lines = [
                {"account_id": bank_acct_id, "account_name": "Bank Accounts", "debit": amt, "credit": 0},
                {"account_id": acct["id"], "account_name": acct_name, "debit": 0, "credit": amt},
            ]
            narration_verb = "Receipt"
        note = " (parked — reclassify from Suspense Review)" if match["type"] == "suspense" else ""
        entry = await try_auto_post(
            match.get("company_id") or txn.get("company_id", ""), txn["date"],
            f"{narration_verb} — {acct_name}{note} (bank statement)",
            lines, "bank", txn["id"], created_by,
        )
        return entry["id"] if entry else None


    if match["type"] == "purchase":
        # NOTE: the purchase invoice's own expense (Dr <expense head> / Dr GST
        # Input, Cr Accounts Payable) was already posted when the bill was
        # first saved (see sync_purchase_journal_entry). Settling it via a
        # bank statement match is a PAYMENT, not a fresh purchase — it must
        # clear the payable, not re-debit the expense a second time. This
        # mirrors the zte_purchase branch above, which does this correctly.
        payable_acct_id = await get_default_account_id(company_id, "2000")  # Accounts Payable
        if not payable_acct_id:
            return None
        # TDS the user confirmed we held back from this payment: the bill is cleared in full, the bank pays the
        # net amount and the difference is owed to the government (TDS Payable) until it is deposited.
        tds_amt = round(float(match.get("tds_amount") or 0), 2)
        tds_sec = str(match.get("tds_section") or "")
        lines = [
            {"account_id": payable_acct_id, "account_name": "Accounts Payable", "debit": round(txn["debit"] + tds_amt, 2), "credit": 0},
            {"account_id": bank_acct_id, "account_name": "Bank Accounts", "debit": 0, "credit": txn["debit"]},
        ]
        if tds_amt > 0:
            tds_acct_id = (await get_default_account_id(company_id, _tds_sf.payable_code(tds_sec))
                           or await get_default_account_id(company_id, _tds_sf.PAYABLE_FALLBACK))
            if not tds_acct_id:
                raise HTTPException(409, "The company's chart of accounts has no TDS Payable account, so the TDS could not be posted.")
            lines.append({"account_id": tds_acct_id, "account_name": f"TDS Payable ({tds_sec})", "debit": 0, "credit": tds_amt})
        entry = await try_auto_post(
            company_id, txn["date"], f"Payment to {match['label']} — settles Purchase Bill (bank statement)"
            + (f", TDS {tds_sec} ₹{tds_amt:,.2f} held back" if tds_amt > 0 else ""),
            lines, "bank", txn["id"], created_by,
        )
        if entry:
            # Close the purchase invoice itself — this is what actually makes
            # it disappear from an "outstanding purchases" view, not just the
            # bank_transactions row.
            bill = await db.purchase_invoices.find_one({"id": match["id"]}, {"_id": 0, "grand_total": 1, "paid_amount": 1})
            prev_paid = float((bill or {}).get("paid_amount") or 0)
            txn["prev_amount_paid"] = prev_paid
            paid_now = round(prev_paid + float(txn["debit"]) + tds_amt, 2)
            bill_total = float((bill or {}).get("grand_total") or match.get("grand_total") or txn["debit"])
            # A short payment leaves the bill part-paid, not paid.
            pay_status = "paid" if paid_now >= bill_total - 1.0 else "partially_paid"
            await db.purchase_invoices.update_one(
                {"id": match["id"]},
                {"$set": {
                    "payment_status": pay_status, "paid_amount": paid_now, "paid_date": txn["date"],
                    # the Purchase register reads these three, so it shows the bill settled too
                    "status": pay_status, "amount_paid": paid_now, "amount_due": round(max(0.0, bill_total - paid_now), 2),
                    "paid_bank_txn_id": txn["id"], "journal_entry_id": entry["id"],
                    "updated_at": datetime.now(timezone.utc).isoformat(),
                }},
            )
    else:
        ar_acct_id = await get_default_account_id(company_id, "1100")  # Accounts Receivable
        if not ar_acct_id:
            return None

        # ── Guard: refuse to settle an invoice a DIFFERENT bank transaction
        # already settled ──────────────────────────────────────────────────
        # If invoice.status is already "paid" with a journal_entry_id from an
        # earlier match, and this call is for a different bank transaction,
        # posting again would Dr Bank / Cr AR a second time for money that
        # was only received once — turning "invoice already shows Paid" into
        # a duplicate ledger entry instead of a no-op. This is the case the
        # de-dup block below does NOT cover (that one only handles a manual
        # `payments` receipt recorded before the bank line arrives — the
        # opposite order to this one).
        current_inv = await db.invoices.find_one(
            {"id": match["id"]}, {"_id": 0, "status": 1, "journal_entry_id": 1, "paid_bank_txn_id": 1}
        )
        if (current_inv and current_inv.get("status") == "paid" and current_inv.get("paid_bank_txn_id")
                and current_inv.get("paid_bank_txn_id") != txn.get("id")):
            import logging
            logging.getLogger("bank_accounts").warning(
                f"[dup-match-blocked] invoice={match['id']} already settled by bank_txn="
                f"{current_inv.get('paid_bank_txn_id')}; refused second settlement from "
                f"bank_txn={txn.get('id')}"
            )
            return None

        # ── A receipt already recorded for this invoice ────────────────────────
        # A real receipt (entered by hand before the bank line arrived) already
        # posted Dr Bank / Cr Receivable. Posting the bank line too would count
        # the money twice, and deleting that receipt's entry (as this used to)
        # left the receipt without an entry for the clean-up to re-post later.
        # So: refuse, and let the person link the bank line to that receipt.
        if await db.payments.find_one({"invoice_id": match["id"], "auto_generated": {"$ne": True}}, {"_id": 0, "id": 1}):
            raise HTTPException(
                409,
                "This invoice already has a receipt recorded by hand, which is already in the books. "
                "Use \"Link to receipt\" on this bank line to tie it to that receipt (nothing is posted twice), "
                "or delete / adjust the receipt first.",
            )
        # Automatic "marked Paid" receipts were never real money: remove them
        # through the normal path so their entries go too.
        auto_pmts = await db.payments.find({"invoice_id": match["id"], "auto_generated": True}, {"_id": 0, "id": 1}).to_list(100)
        if auto_pmts:
            from backend.invoicing import sync_payment_journal_entry
            await db.payments.delete_many({"id": {"$in": [p["id"] for p in auto_pmts]}, "auto_generated": True})
            for p in auto_pmts:
                await sync_payment_journal_entry(p["id"])

        # TDS the customer deducted and the user confirmed: the invoice is cleared in full, the bank gets the net
        # amount and the difference is a credit we claim in the income-tax return (TDS Receivable).
        tds_amt = round(float(match.get("tds_amount") or 0), 2)
        tds_sec = str(match.get("tds_section") or "")
        lines = [
            {"account_id": bank_acct_id, "account_name": "Bank Accounts", "debit": txn["credit"], "credit": 0},
            {"account_id": ar_acct_id, "account_name": "Accounts Receivable", "debit": 0, "credit": round(txn["credit"] + tds_amt, 2)},
        ]
        if tds_amt > 0:
            tds_acct_id = await get_default_account_id(company_id, _tds_sf.RECEIVABLE_CODE)
            if not tds_acct_id:
                raise HTTPException(409, "The company's chart of accounts has no TDS Receivable account (1250), so the TDS could not be posted.")
            lines.insert(1, {"account_id": tds_acct_id, "account_name": f"TDS Receivable ({tds_sec})", "debit": tds_amt, "credit": 0})
        entry = await try_auto_post(
            company_id, txn["date"], f"Receipt from {match['label']} — settles Invoice {match.get('label')} (bank statement)"
            + (f", TDS {tds_sec} ₹{tds_amt:,.2f} deducted by customer" if tds_amt > 0 else ""),
            lines, "bank", txn["id"], created_by,
        )
        if entry:
            # Same convention as PATCH /invoices/{id}/status when a user
            # manually marks an invoice paid, so reports/status filters agree
            # regardless of which path closed the invoice.
            inv_doc = await db.invoices.find_one({"id": match["id"]}, {"_id": 0, "grand_total": 1, "amount_paid": 1})
            grand_total = float((inv_doc or {}).get("grand_total") or match.get("grand_total") or txn["credit"])
            # Receipts recorded earlier were automatic ones (removed above), so the
            # bank money is what has been received; a short receipt is part-paid.
            prev_paid = 0.0 if auto_pmts else float((inv_doc or {}).get("amount_paid") or 0)
            txn["prev_amount_paid"] = prev_paid
            paid_now = round(min(prev_paid + float(txn["credit"]) + tds_amt, grand_total), 2)
            due_now = round(max(grand_total - paid_now, 0.0), 2)
            new_status = "paid" if due_now <= 1.0 else "partially_paid"
            history_entry = {
                "status": new_status, "changed_at": datetime.now(timezone.utc).isoformat(),
                "changed_by": "system (bank reconciliation)",
            }
            await db.invoices.update_one(
                {"id": match["id"]},
                {
                    "$set": {
                        "status": new_status, "amount_paid": paid_now, "amount_due": 0.0 if new_status == "paid" else due_now,
                        "paid_bank_txn_id": txn["id"], "journal_entry_id": entry["id"],
                        "updated_at": datetime.now(timezone.utc).isoformat(),
                    },
                    "$push": {"status_history": history_entry},
                },
            )
    return entry["id"] if entry else None


async def _already_settled_by_other_txn(matched_type: str, matched_id: str, txn_id: str) -> Optional[str]:
    """Returns the OTHER bank_transaction id that already settled this
    invoice/purchase, or None if it's free to settle. Used by manual/edit
    match (which pick a target explicitly, bypassing the "already paid"
    filter that protects the candidate-search paths in _match_transaction)
    so a user picking an already-settled invoice gets a clear 409 instead
    of a transaction silently left "matched" with no journal entry — see
    the matching guard inside _auto_post_for_match's sale branch."""
    if matched_type == "sale":
        inv = await db.invoices.find_one(
            {"id": matched_id, "status": "paid", "journal_entry_id": {"$ne": None}},
            {"_id": 0, "paid_bank_txn_id": 1},
        )
        if inv and inv.get("paid_bank_txn_id") and inv.get("paid_bank_txn_id") != txn_id:
            return inv["paid_bank_txn_id"]
    elif matched_type == "purchase":
        pur = await db.purchase_invoices.find_one(
            {"id": matched_id, "payment_status": "paid", "journal_entry_id": {"$ne": None}},
            {"_id": 0, "paid_bank_txn_id": 1},
        )
        if pur and pur.get("paid_bank_txn_id") and pur.get("paid_bank_txn_id") != txn_id:
            return pur["paid_bank_txn_id"]
    return None




@router.post("/bank-accounts/{bank_account_id}/upload-statement")
async def upload_statement(
    bank_account_id: str, file: UploadFile = File(...), auto_match: bool = Form(default=True),
    password: Optional[str] = Form(default=None),
    current_user: User = Depends(get_current_user),
):
    if not _perm_view_bank(current_user):
        raise HTTPException(403, "Access denied. Request access from your admin in Permission Governance.")
    bank_acct = await db.bank_accounts.find_one({"id": bank_account_id}, {"_id": 0})
    if not bank_acct:
        raise HTTPException(404, "Bank account not found.")

    contents = await read_upload(file, MAX_FILE_BYTES)
    if len(contents) > MAX_FILE_BYTES:
        raise HTTPException(413, "File too large — please upload a statement under 15 MB.")
    filename = file.filename or "statement"
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""

    warnings: List[str] = []
    parsed_rows: List[dict] = []
    summary: Optional[dict] = None
    try:
        if ext in ("csv", "xlsx", "xls", "xlsm", "txt", "tsv", "htm", "html", "xml"):
            summary = _bsp.parse_file(contents, filename)
        elif ext == "pdf":
            summary = await _read_pdf_statement(contents, filename, password)
        else:
            raise HTTPException(415, f"Unsupported file type '.{ext}'. Upload a CSV, XLS, XLSX or PDF bank statement.")
        parsed_rows = summary["transactions"]
        warnings.extend(_statement_warnings(summary))
    except _bsp.PasswordRequired as pe:
        raise HTTPException(422, {"code": "pdf_password_required", "message": str(pe)})
    except HTTPException as he:
        # Structural / provider errors — surface the real reason instead of a generic message.
        if he.status_code in (413, 415):
            raise
        warnings.append(str(he.detail) if he.detail else f"HTTP {he.status_code}")
        parsed_rows = []
    except Exception as e:
        # Never bubble a 500 to the frontend; return a structured "no rows" response.
        warnings.append(f"Could not read this statement: {e}")
        parsed_rows = []

    if not parsed_rows:
        return {
            "success": False,
            "bank_account_id": bank_account_id,
            "transactions_saved": 0,
            "auto_matched": 0,
            "auto_posted": 0,
            "transactions": [],
            "warnings": warnings or [
                "No transactions could be read from this file. Try exporting the "
                "statement as CSV or XLSX for the most reliable reading."
            ],
        }

    now = datetime.now(timezone.utc).isoformat()
    saved, matched_count, posted_count, auto_suspensed_count = [], 0, 0, 0
    auto_classified_count = 0
    bank_coa: List[dict] = []
    if auto_match:
        bank_coa = await db.chart_of_accounts.find(
            {"company_id": bank_acct.get("company_id", "")}, {"_id": 0, "id": 1, "name": 1, "code": 1, "type": 1, "account_type": 1, "category": 1}
        ).to_list(5000)

    # ── Duplicates (re-uploading an overlapping statement) ──
    # A row is a duplicate only when the same date, amount and direction are already on file
    # with the same reference (or, without one, the same narration), counted as a multiset so
    # two genuine identical rows in a statement are both kept. The old rule skipped ANY row whose
    # reference had ever been seen, which silently dropped real transactions (cheque numbers,
    # "NEFT", reversal entries reuse references).
    def _dup_key(t) -> tuple:
        ref = str(t.get("reference") or "").strip().lower()
        if ref in ("", "-", ".", "0", "nan", "none", "n/a", "null"):
            ref = ""
        desc = re.sub(r"\s+", " ", str(t.get("description") or "").strip().lower())
        return (t["date"], round(float(t.get("debit") or 0.0), 2), round(float(t.get("credit") or 0.0), 2), ref or desc)

    db_txns = await db.bank_transactions.find(
        {"bank_account_id": bank_account_id},
        {"_id": 0, "date": 1, "debit": 1, "credit": 1, "reference": 1, "description": 1, "balance_after": 1, "stmt_seq": 1, "created_at": 1},
    ).to_list(None)
    db_counts: dict = {}
    for t in db_txns:
        db_counts[_dup_key(t)] = db_counts.get(_dup_key(t), 0) + 1
    uploaded_counts: dict = {}
    duplicates = 0
    # Row order of this statement (oldest first), so the closing balance is the last row's.
    import time as _time
    seq_base = int(_time.time() * 1000) * 100000

    # Does this statement continue from the last one on file?
    if summary and summary.get("opening_balance") is not None and summary.get("period_from"):
        earlier = [t for t in db_txns if t.get("date") and t["date"] < summary["period_from"] and t.get("balance_after") is not None]
        if earlier:
            last = max(earlier, key=lambda t: (t["date"], t.get("stmt_seq") or 0, t.get("created_at") or ""))
            if abs(float(last["balance_after"]) - float(summary["opening_balance"])) > 0.5:
                warnings.append(
                    f"This statement opens at {summary['opening_balance']:,.2f}, but the balance on file on "
                    f"{last['date']} is {float(last['balance_after']):,.2f}: a statement for the days in between "
                    "may be missing.")

    # One read of open invoices/bills for the whole statement (+/-30 days) instead of one per line.
    _dates = sorted(r["date"] for r in parsed_rows if r.get("date"))
    match_cache: Optional[dict] = None
    if _dates:
        try:
            match_cache = {"range": ((datetime.strptime(_dates[0], "%Y-%m-%d") - timedelta(days=_DOC_LOOKBACK_DAYS)).date().isoformat(),
                                     (datetime.strptime(_dates[-1], "%Y-%m-%d") + timedelta(days=30)).date().isoformat())}
        except Exception:
            match_cache = None

    for idx, row in enumerate(parsed_rows):
        doc = {
            "id": str(uuid.uuid4()), "bank_account_id": bank_account_id, "company_id": bank_acct.get("company_id", ""),
            "date": row["date"], "description": row.get("description", ""), "reference": row.get("reference", ""),
            "debit": row.get("debit", 0.0), "credit": row.get("credit", 0.0), "balance_after": row.get("balance_after"),
            "stmt_seq": seq_base + int(row.get("seq", idx)),
            "matched_type": None, "matched_id": None, "matched_label": None, "journal_entry_id": None,
            "source_file": filename, "created_by": current_user.id, "created_at": now,
        }
        key = _dup_key(doc)
        if uploaded_counts.get(key, 0) < db_counts.get(key, 0):
            uploaded_counts[key] = uploaded_counts.get(key, 0) + 1
            duplicates += 1
            continue
        uploaded_counts[key] = uploaded_counts.get(key, 0) + 1

        if auto_match:
            match = await _match_transaction(bank_acct.get("company_id", ""), doc, match_cache)
            if match:
                if match.get("source") in ("ml_learned", "ml_learned_bill", "ml_learned_invoice") or "source" in match:
                    doc["suggested_match"] = {
                        "matched_type": match["type"],
                        "matched_id": match["id"],
                        "matched_label": match["label"],
                        "pending_approval": True,
                        "reason": match.get("source"),
                    }
                else:
                    doc["matched_type"] = match["type"]
                    doc["matched_id"] = match["id"]
                    doc["matched_label"] = match["label"]
                    matched_count += 1
                    if match_cache is not None and match.get("type") in ("purchase", "sale", "zte_purchase", "zte_sale"):
                        match_cache.setdefault("used", set()).add(match.get("id"))
                    if match.get("learned"):
                        doc["auto_classified"] = "learned"
                    try:
                        entry_id = await _auto_post_for_match(bank_acct.get("company_id", ""), doc, match, current_user.id)
                    except HTTPException:
                        # refused (e.g. it would book a customer's receipt as sales twice): leave it unmatched,
                        # it is parked in Suspense below for a person to settle against the invoice.
                        entry_id = None
                        doc.update({"matched_type": None, "matched_id": None, "matched_label": None})
                        doc.pop("auto_classified", None)
                        matched_count -= 1
                        match = None
                    if entry_id:
                        doc["journal_entry_id"] = entry_id
                        posted_count += 1
                    elif doc.get("matched_type"):
                        # nothing was posted (e.g. that invoice was just settled by an earlier line): do not leave a
                        # "matched" line without a journal entry; it is parked in Suspense below.
                        doc.update({"matched_type": None, "matched_id": None, "matched_label": None})
                        doc.pop("auto_classified", None)
                        matched_count -= 1
                        match = None
            else:
                # ── Lines the bank writes itself (charges, interest credited) ──
                # No document exists for these, so they used to land in Suspense every month.
                # With a matching head in the chart of accounts they are posted straight to it;
                # anything less certain (GST on charges, interest debited) becomes a suggestion.
                rule = _blr.classify_bank_line(doc["description"], doc["debit"], doc["credit"])
                head = _blr.pick_head(rule, bank_coa) if rule else None
                if rule and head and rule.get("auto"):
                    rule_match = {"type": rule["kind"], "id": head["id"], "label": head.get("name") or rule["label"]}
                    entry_id = await _auto_post_for_match(bank_acct.get("company_id", ""), doc, rule_match, current_user.id)
                    if entry_id:
                        doc["matched_type"] = rule["kind"]
                        doc["matched_id"] = head["id"]
                        doc["matched_label"] = head.get("name") or rule["label"]
                        doc["journal_entry_id"] = entry_id
                        doc["auto_classified"] = rule["category"]
                        auto_classified_count += 1
                        posted_count += 1
                        matched_count += 1
                elif rule and head:
                    doc["suggested_match"] = {"matched_type": rule["kind"], "matched_id": head["id"],
                                              "matched_label": head.get("name") or rule["label"],
                                              "pending_approval": True, "reason": f"bank_rule:{rule['category']}"}
                if not doc.get("matched_type") and not doc.get("suggested_match"):
                    # Common billers and merchants (loan EMI, telecom, subscriptions, government fees ...):
                    # suggest the matching head so one tap teaches Finix the party for good.
                    cat = _bn.suggest_category(doc["description"], doc["debit"], doc["credit"])
                    if cat:
                        doc["category_hint"] = cat["label"]
                        fixed = _bn.CATEGORY_HEAD_CODE.get(cat["category"])      # cash / loan EMI: a balance-sheet head
                        cat_head = next((c for c in bank_coa if fixed and str(c.get("code")) == fixed[0]), None) if fixed else \
                            _blr.pick_head({"kind": "revenue" if doc["credit"] > 0 else "expense", "head_keywords": cat["head_keywords"]}, bank_coa)
                        if cat_head:
                            mtype = fixed[1] if fixed else ("revenue" if doc["credit"] > 0 else "expense")
                            doc["suggested_match"] = {"matched_type": mtype, "matched_id": cat_head["id"],
                                                      "matched_label": cat_head.get("name") or cat["label"],
                                                      "pending_approval": True, "reason": f"category:{cat['category']}"}
            if auto_match and not doc.get("matched_type") and not match:
                # ── No confident match: park to Suspense instead of dropping the line ──
                # A statement line that matches nothing used to stay completely
                # unposted — matched_type/journal_entry_id both None, zero impact
                # on the ledger. That's silent and cumulative: the real cash
                # movement happened in the bank, but the GL "1010 Bank Accounts"
                # balance never moved with it, so it drifts further from the
                # actual bank balance with every unmatched line. For an
                # unmatched credit specifically, it also leaves Accounts
                # Receivable overstated — the invoice still shows "due" even
                # though the money already arrived, because nothing ever told
                # the ledger this receipt happened.
                #
                # Fix: auto-park every unmatched line to the Suspense Account
                # (9998) the moment it's imported — the exact same posting the
                # "Park to Suspense" button already does for a manual match
                # (see _auto_post_for_match's "suspense" branch). This keeps
                # Bank Accounts always equal to the real statement; the
                # unclassified side sits in Suspense, visible in the Suspense
                # Review workflow, until someone reclassifies it to its real
                # expense/income head.
                suspense_id = await get_default_account_id(bank_acct.get("company_id", ""), "9998")
                if suspense_id:
                    suspense_match = {"type": "suspense", "id": suspense_id, "label": "Unclassified (auto-parked)"}
                    doc["matched_type"] = "suspense"
                    doc["matched_id"] = suspense_id
                    doc["matched_label"] = "Unclassified (auto-parked)"
                    doc["auto_suspensed"] = True
                    entry_id = await _auto_post_for_match(bank_acct.get("company_id", ""), doc, suspense_match, current_user.id)
                    if entry_id:
                        doc["journal_entry_id"] = entry_id
                        posted_count += 1
                        auto_suspensed_count += 1

        await db.bank_transactions.insert_one(doc)
        doc.pop("_id", None)
        saved.append(doc)

    statement = None
    if summary:
        statement = {k: summary.get(k) for k in ("opening_balance", "closing_balance", "stated_closing_balance",
                                                  "period_from", "period_to", "total_debit", "total_credit", "check", "reader")}
        acct_update = {"last_statement": {**statement, "file": filename, "uploaded_at": now}}
        # First statement of an account with no opening balance set: take it from the statement.
        if not db_txns and not float(bank_acct.get("opening_balance") or 0) and summary.get("opening_balance"):
            acct_update["opening_balance"] = round(float(summary["opening_balance"]), 2)
            acct_update["opening_balance_date"] = summary.get("period_from")
            warnings.append(f"Opening balance set to {summary['opening_balance']:,.2f} from this statement.")
        await db.bank_accounts.update_one({"id": bank_account_id}, {"$set": acct_update})
    if duplicates:
        warnings.append(f"{duplicates} row(s) were already imported earlier and were skipped.")

    return {
        "success": True,
        "bank_account_id": bank_account_id, "transactions_saved": len(saved),
        "auto_matched": matched_count, "auto_posted": posted_count,
        "auto_suspensed": auto_suspensed_count, "auto_classified": auto_classified_count, "duplicates_skipped": duplicates,
        "closing_summary": {
            # What is left for a person to do once the statement is in.
            "lines_read": len(parsed_rows),
            "lines_saved": len(saved),
            "settled_to_documents": matched_count - auto_classified_count,
            "posted_to_bank_heads": auto_classified_count,
            "parked_in_suspense": auto_suspensed_count,
            "parked_debit_total": round(sum(float(t.get("debit") or 0) for t in saved if t.get("auto_suspensed")), 2),
            "parked_credit_total": round(sum(float(t.get("credit") or 0) for t in saved if t.get("auto_suspensed")), 2),
            "awaiting_approval": sum(1 for t in saved if t.get("suggested_match")),
            "opening_balance": (summary or {}).get("opening_balance"),
            "closing_balance": (summary or {}).get("closing_balance"),
            "balances_agree": bool(((summary or {}).get("check") or {}).get("ok")),
        },
        "statement": statement, "transactions": saved,
        "warnings": warnings,
    }



# ── Classify by party ────────────────────────────────────────────────────────
_HEAD_TYPES = ("expense", "asset", "liability", "revenue", "equity")
_COA_TO_MATCH_TYPE = {"income": "revenue"}


class ClassifyPartyItem(BaseModel):
    txn_ids: List[str]
    coa_account_id: str
    learn: Optional[bool] = None      # overrides the request-wide switch (a single line is not a whole party)


class SplitPartyInput(BaseModel):
    txn_ids: List[str]


class NoteInput(BaseModel):
    note: str = ""


class ClassifyPartiesInput(BaseModel):
    items: List[ClassifyPartyItem]
    learn: bool = True


@router.get("/bank-accounts/{bank_account_id}/party-groups")
async def party_groups(bank_account_id: str, current_user: User = Depends(get_current_user)):
    """Lines still waiting for a head (unmatched, or parked in Suspense on import), grouped by party so a
    person picks the head once per party. A head Finix already knows for the party (a taught rule, or the
    suggestion made on import) comes back pre-filled."""
    if not _perm_view_bank(current_user):
        raise HTTPException(403, "Access denied.")
    acct = await db.bank_accounts.find_one({"id": bank_account_id}, {"_id": 0, "company_id": 1})
    if not acct:
        raise HTTPException(404, "Bank account not found.")
    company_id = acct.get("company_id", "")
    rows = await db.bank_transactions.find({"bank_account_id": bank_account_id}, {"_id": 0}).sort("date", 1).to_list(20000)
    open_rows = [t for t in rows if not t.get("ignored") and (not t.get("matched_type") or (t.get("matched_type") == "suspense" and t.get("auto_suspensed")))]
    groups: dict = {}
    for t in open_rows:
        direction = "debit" if float(t.get("debit") or 0) > 0 else "credit"
        parsed = _bn.parse_narration(t.get("description", ""), t.get("reference", ""))
        key = t.get("party_key") or parsed.get("key") or f"txt:{_norm_text(t.get('description', ''))[:24]}"
        g = groups.setdefault((direction, key), {
            "key": key, "direction": direction, "party": t.get("party_name") or parsed.get("party") or (t.get("description") or "")[:40],
            "channel": parsed.get("channel") or "other", "sample": t.get("description", ""), "count": 0, "total": 0.0,
            "txn_ids": [], "lines": [], "hint": None, "category": None,
        })
        g["count"] += 1
        g["notes"] = g.get("notes", 0) + (1 if t.get("note") else 0)
        g["total"] += float(t.get("debit") or t.get("credit") or 0)
        g["txn_ids"].append(t["id"])
        g["lines"].append({"id": t["id"], "date": t.get("date"), "description": t.get("description", ""),
                           "amount": float(t.get("debit") or t.get("credit") or 0), "note": t.get("note", ""),
                           "split": bool(t.get("party_key"))})
        sm = t.get("suggested_match") or {}
        if not g["hint"] and sm.get("matched_type") in _HEAD_TYPES and sm.get("matched_id"):
            g["hint"] = {"coa_account_id": sm["matched_id"], "label": sm.get("matched_label", ""), "source": "suggested"}
        if t.get("category_hint") and not g["category"]:
            g["category"] = t["category_hint"]
    out = []
    all_rules = await db.bank_party_rules.find({"company_id": company_id}, {"_id": 0}).to_list(5000)
    exact = {(r.get("direction"), r.get("key")): r for r in all_rules}
    for (direction, key), g in groups.items():
        rule = exact.get((direction, key))
        if rule and rule.get("matched_type") in _HEAD_TYPES:
            g["hint"] = {"coa_account_id": rule.get("matched_id"), "label": rule.get("matched_label", ""), "source": "learned"}
        elif not g["hint"] or g["hint"].get("source") == "suggested":
            sim = await _similar_party_rule(company_id, key, direction, [r for r in all_rules if r.get("direction") == direction])
            if sim:
                body = (sim.get("party") or (sim.get("key") or "").split(":", 1)[-1]).strip()
                g["hint"] = {"coa_account_id": sim.get("matched_id"), "label": sim.get("matched_label", ""), "source": "similar", "similar_to": body}
        g["total"] = round(g["total"], 2)
        out.append(g)
    # AI suggestions fill only the parties nothing else knows
    if any(not g["hint"] for g in out):
        ai = {(r.get("direction"), r.get("key")): r for r in await db.bank_party_ai.find({"company_id": company_id}, {"_id": 0}).to_list(20000) if r.get("coa_account_id")}
        live = {a["id"] for a in await db.chart_of_accounts.find({"company_id": company_id}, {"_id": 0, "id": 1}).to_list(20000)} if ai else set()
        sales_booked = await _sales_already_booked(company_id) if ai else False
        sales_ids = {a["id"] for a in await db.chart_of_accounts.find({"company_id": company_id, "type": "income"}, {"_id": 0, "id": 1, "code": 1, "type": 1, "sub_type": 1}).to_list(500) if _is_sales_income(a)} if sales_booked else set()
        for g in out:
            r = ai.get((g["direction"], g["key"]))
            if g["hint"] or not r or r["coa_account_id"] not in live or r["coa_account_id"] in sales_ids:
                continue
            g["hint"] = {"coa_account_id": r["coa_account_id"], "label": r.get("label", ""), "source": "ai",
                         "confidence": r.get("confidence"), "why": r.get("why", "")}
    out.sort(key=lambda g: (-g["count"], -g["total"]))
    return {"groups": out, "lines": len(open_rows)}


@router.post("/bank-accounts/{bank_account_id}/ai-suggest")
async def ai_suggest_parties(bank_account_id: str, current_user: User = Depends(get_current_user)):
    """Ask the AI about the parties that still have no suggestion (at most 90 per call, biggest first). The
    answers are only suggestions: they are stored and pre-filled on the Classify by party screen."""
    if not _perm_view_bank(current_user):
        raise HTTPException(403, "Access denied.")
    acct = await db.bank_accounts.find_one({"id": bank_account_id}, {"_id": 0, "company_id": 1})
    if not acct:
        raise HTTPException(404, "Bank account not found.")
    company_id = acct.get("company_id", "")
    data = await party_groups(bank_account_id, current_user)
    asked_before = {(r.get("direction"), r.get("key")) for r in await db.bank_party_ai.find({"company_id": company_id}, {"_id": 0, "direction": 1, "key": 1}).to_list(50000)}
    todo = [g for g in data["groups"] if not g["hint"] and (g["direction"], g["key"]) not in asked_before][:90]
    if not todo:
        return {"asked": 0, "suggested": 0, "available": True}
    coa = await db.chart_of_accounts.find({"company_id": company_id}, {"_id": 0}).to_list(5000)
    from backend import bank_ai_suggest as _ai
    return await _ai.suggest_for_groups(db, company_id, todo, coa, await _sales_already_booked(company_id))


@router.post("/bank-accounts/{bank_account_id}/split-party")
async def split_party(bank_account_id: str, payload: SplitPartyInput, current_user: User = Depends(get_current_user)):
    """Take lines out of a wrongly merged party. Each line is regrouped under the payee named in its own
    narration; the choice is stored on the line so it stays split on every reload and upload."""
    require_finix_action(current_user, "can_view_bank", "edit")
    txns = await db.bank_transactions.find({"id": {"$in": payload.txn_ids}, "bank_account_id": bank_account_id}, {"_id": 0}).to_list(None)
    done = 0
    for txn in txns:
        if txn.get("ignored") or (txn.get("matched_type") and not (txn.get("matched_type") == "suspense" and txn.get("auto_suspensed"))):
            continue
        parsed = _bn.parse_narration(txn.get("description", ""), txn.get("reference", ""))
        current = txn.get("party_name") if txn.get("party_key") else parsed.get("party")
        name = _bn.split_name(txn.get("description", ""), current or "")
        key = _bn.split_key(name) if name else f"line:{txn['id']}"
        await db.bank_transactions.update_one({"id": txn["id"]}, {"$set": {"party_key": key, "party_name": name or (txn.get("description") or "")[:40]}})
        done += 1
    return {"split": done}


@router.post("/bank-transactions/{txn_id}/note")
async def set_transaction_note(txn_id: str, payload: NoteInput, current_user: User = Depends(get_current_user)):
    require_finix_action(current_user, "can_view_bank", "edit")
    txn = await db.bank_transactions.find_one({"id": txn_id}, {"_id": 0, "id": 1})
    if not txn:
        raise HTTPException(404, "Bank transaction not found.")
    note = (payload.note or "").strip()[:1000]
    await db.bank_transactions.update_one({"id": txn_id}, {"$set": {
        "note": note, "note_by": getattr(current_user, "name", None) or current_user.id,
        "note_at": datetime.now(timezone.utc).isoformat()}})
    return {"id": txn_id, "note": note}


class ReclassifyInput(BaseModel):
    coa_account_id: Optional[str] = None
    to_suspense: bool = False


@router.post("/bank-transactions/{txn_id}/reclassify")
async def reclassify_transaction(txn_id: str, payload: ReclassifyInput, current_user: User = Depends(get_current_user)):
    """Move a bank line that was posted to a ledger head onto another head (or back to Suspense, from where
    Re-match can settle it against its invoice). The old entry is reversed and the new one posted; if the new
    posting cannot be made the line goes to Suspense so Bank in the books still equals the statement."""
    require_finix_action(current_user, "can_view_bank", "edit")
    txn = await db.bank_transactions.find_one({"id": txn_id}, {"_id": 0})
    if not txn:
        raise HTTPException(404, "Bank transaction not found.")
    company_id = txn.get("company_id", "")
    old_type = txn.get("matched_type")
    if not old_type or not txn.get("journal_entry_id"):
        raise HTTPException(400, "This line is not posted to a ledger head. Use Classify by party instead.")
    if old_type in ("sale", "purchase", "zte_sale", "zte_purchase"):
        raise HTTPException(400, "This line settles an invoice or bill. Use Unmatch on the Bank Accounts page to change that.")
    suspense_id = await get_default_account_id(company_id, "9998")
    if payload.to_suspense:
        head = await db.chart_of_accounts.find_one({"id": suspense_id}, {"_id": 0}) if suspense_id else None
    else:
        head = await db.chart_of_accounts.find_one({"id": payload.coa_account_id or "", "company_id": company_id}, {"_id": 0})
    if not head:
        raise HTTPException(404, "That ledger head was not found.")
    if str(head.get("code")) in ("1000", "1010"):
        raise HTTPException(400, "Cash and bank accounts cannot be the head of a bank line.")
    is_credit = float(txn.get("credit") or 0) > 0
    if await _credit_to_sales_blocked(company_id, head, is_credit):
        raise HTTPException(409, _SALES_DOUBLE_MSG)
    if head["id"] == txn.get("matched_id"):
        raise HTTPException(400, "It is already on that head.")
    is_susp = str(head.get("code")) == "9998" or head.get("type") == "suspense"
    htype = "suspense" if is_susp else _COA_TO_MATCH_TYPE.get(head.get("type"), head.get("type"))
    if htype not in _HEAD_TYPES + ("suspense",):
        htype = "expense"
    match = {"type": htype, "id": head["id"], "label": head.get("name", "Account"), "company_id": company_id}
    previous = {"type": old_type, "id": txn.get("matched_id"), "label": txn.get("matched_label")}
    await _revert_match_effects(txn)          # raises (and changes nothing) if the old entry cannot be reversed
    fresh = {**txn, "matched_type": htype, "matched_id": head["id"], "matched_label": match["label"], "journal_entry_id": None}
    try:
        entry_id = await _auto_post_for_match(company_id, fresh, match, current_user.id)
    except HTTPException:
        entry_id = None
    if not entry_id:
        await _restore_to_suspense(company_id, txn, current_user)
        raise HTTPException(409, "That line could not be moved, so it was put in Suspense. Nothing was lost; try again or pick another head.")
    await db.bank_transactions.update_one({"id": txn_id}, {"$set": {
        "matched_type": htype, "matched_id": head["id"], "matched_label": match["label"], "journal_entry_id": entry_id,
        "auto_suspensed": is_susp, "pending_approval": False, "suggested_match": None, "classified_by_party": False,
        "reclassified_by": current_user.id, "reclassified_at": datetime.now(timezone.utc).isoformat()}})
    await _log_recon_audit(fresh, "matched", current_user, previous_match=previous, new_match={"type": htype, "id": head["id"], "label": match["label"]},
                           reason="Reclassified from the dashboard's surplus income list")
    return {"success": True, "matched_label": match["label"], "journal_entry_id": entry_id}


@router.post("/bank-accounts/{bank_account_id}/classify-parties")
async def classify_parties(bank_account_id: str, payload: ClassifyPartiesInput, current_user: User = Depends(get_current_user)):
    """Give every line of each chosen party the picked ledger head (posting the journal entries) and, when
    asked, teach Finix the party so future uploads classify it by themselves."""
    require_finix_action(current_user, "can_view_bank", "edit")
    acct = await db.bank_accounts.find_one({"id": bank_account_id}, {"_id": 0, "company_id": 1})
    if not acct:
        raise HTTPException(404, "Bank account not found.")
    company_id = acct.get("company_id", "")
    classified = failed = taught = 0
    for item in payload.items:
        head = await db.chart_of_accounts.find_one({"id": item.coa_account_id}, {"_id": 0})
        if not head:
            failed += len(item.txn_ids)
            continue
        htype = _COA_TO_MATCH_TYPE.get(head.get("type"), head.get("type"))
        if htype not in _HEAD_TYPES:
            htype = "expense"
        match = {"type": htype, "id": head["id"], "label": head.get("name", "Account"), "company_id": company_id}
        txns = await db.bank_transactions.find({"id": {"$in": item.txn_ids}, "bank_account_id": bank_account_id}, {"_id": 0}).sort("date", 1).to_list(None)
        first = None
        for txn in txns:
            parked = txn.get("matched_type") == "suspense" and txn.get("auto_suspensed")
            if txn.get("ignored") or (txn.get("matched_type") and not parked):
                continue
            try:
                if parked:
                    await _revert_match_effects(txn)
                fresh = {**txn, "matched_type": htype, "matched_id": head["id"], "matched_label": match["label"], "journal_entry_id": None}
                entry_id = await _auto_post_for_match(company_id, fresh, match, current_user.id)
            except HTTPException:
                failed += 1
                continue
            if not entry_id:
                failed += 1
                continue
            await db.bank_transactions.update_one({"id": txn["id"]}, {"$set": {
                "matched_type": htype, "matched_id": head["id"], "matched_label": match["label"], "journal_entry_id": entry_id,
                "auto_suspensed": False, "pending_approval": False, "suggested_match": None, "classified_by_party": True}})
            await _log_recon_audit(fresh, "matched", current_user, new_match={"type": htype, "id": head["id"], "label": match["label"]},
                                   reason="Classified by party")
            classified += 1
            first = first or txn
        if (payload.learn if item.learn is None else item.learn) and first:
            try:
                await learn_transaction_match(first.get("description", ""), htype, head["id"], match["label"], company_id,
                                              first.get("debit", 0), first.get("credit", 0), first.get("reference", ""),
                                              party_key=first.get("party_key", ""), party_name=first.get("party_name", ""))
                key = first.get("party_key") or _bn.parse_narration(first.get("description", ""), first.get("reference", "")).get("key")
                if key:
                    direction = "debit" if float(first.get("debit") or 0) > 0 else "credit"
                    rule = await db.bank_party_rules.find_one({"company_id": company_id, "key": key, "direction": direction}, {"_id": 0})
                    if rule and int(rule.get("hits") or 0) < 2:
                        # a whole party classified on purpose counts as confirmed
                        await db.bank_party_rules.update_one({"company_id": company_id, "key": key, "direction": direction},
                                                              {"$set": {"hits": 2, "conflicts": 0}})
                taught += 1
            except Exception:
                pass
    return {"classified": classified, "failed": failed, "taught": taught}


async def _restore_to_suspense(company_id: str, txn: dict, current_user) -> bool:
    """A parked line's Suspense entry was reversed to re-post it elsewhere, but the new posting did not happen.
    Put it back in Suspense so Bank in the books still equals the statement; if even that fails, leave the line
    plainly unmatched (and without an entry) rather than claiming a posting that no longer exists."""
    suspense_id = await get_default_account_id(company_id, "9998")
    entry_id = None
    if suspense_id:
        fresh = {**txn, "matched_type": "suspense", "matched_id": suspense_id, "matched_label": "Unclassified (auto-parked)", "journal_entry_id": None}
        try:
            entry_id = await _auto_post_for_match(company_id, fresh, {"type": "suspense", "id": suspense_id, "label": "Unclassified (auto-parked)"}, current_user.id)
        except HTTPException:
            entry_id = None
    if entry_id:
        await db.bank_transactions.update_one({"id": txn["id"]}, {"$set": {
            "matched_type": "suspense", "matched_id": suspense_id, "matched_label": "Unclassified (auto-parked)",
            "journal_entry_id": entry_id, "auto_suspensed": True, "classified_by_party": False, "suggested_match": None}})
        return True
    await db.bank_transactions.update_one({"id": txn["id"]}, {"$set": {
        "matched_type": None, "matched_id": None, "matched_label": None, "journal_entry_id": None, "auto_suspensed": False}})
    return False


async def _repair_receipts_booked_as_sales(bank_account_id: str, company_id: str, current_user) -> int:
    """Customer receipts that were posted straight to the Sales head on top of the invoice's own sales entry
    (which counts the same sale twice). Each is reversed and goes back to Suspense, from where the normal
    re-match settles it against its invoice. Returns how many lines were put right."""
    if not await _sales_already_booked(company_id):
        return 0
    heads = await db.chart_of_accounts.find({"company_id": company_id, "type": "income"}, {"_id": 0, "id": 1, "code": 1, "type": 1, "sub_type": 1}).to_list(500)
    sales_ids = [h["id"] for h in heads if _is_sales_income(h)]
    if not sales_ids:
        return 0
    suspense_id = await get_default_account_id(company_id, "9998")
    if not suspense_id:
        return 0
    bad = await db.bank_transactions.find(
        {"bank_account_id": bank_account_id, "matched_type": "revenue", "matched_id": {"$in": sales_ids}, "credit": {"$gt": 0}},
        {"_id": 0}).to_list(None)
    fixed = 0
    for txn in bad:
        try:
            await _revert_match_effects(txn)
        except HTTPException:
            continue
        if not await _restore_to_suspense(company_id, txn, current_user):
            continue
        await _log_recon_audit(txn, "unmatched", current_user, previous_match={"type": "revenue", "id": txn.get("matched_id"), "label": txn.get("matched_label")},
                               reason="Receipt was booked as Sales on top of the invoice; moved back to Suspense")
        fixed += 1
    return fixed


@router.post("/bank-accounts/{bank_account_id}/rematch-parked")
async def rematch_parked_lines(bank_account_id: str, current_user: User = Depends(get_current_user)):
    """Try again to settle lines that were parked in Suspense on import.

    Lines imported before an invoice existed, or before imported "paid on paper" invoices could be
    matched, went to Suspense; with a system receipt also on the invoice, the same money sat in Bank
    twice. A line that now matches one invoice/bill with certainty is moved from Suspense to it
    (the Suspense entry is reversed, the settlement posted); uncertain ones become suggestions."""
    require_finix_action(current_user, "can_view_bank", "edit")
    bank_acct = await db.bank_accounts.find_one({"id": bank_account_id}, {"_id": 0, "company_id": 1})
    if not bank_acct:
        raise HTTPException(404, "Bank account not found.")
    company_id = bank_acct.get("company_id", "")
    repaired = await _repair_receipts_booked_as_sales(bank_account_id, company_id, current_user)   # first, so they are re-matched below
    parked = await db.bank_transactions.find(
        {"bank_account_id": bank_account_id, "matched_type": "suspense", "auto_suspensed": True}, {"_id": 0}
    ).sort([("date", 1), ("stmt_seq", 1)]).to_list(None)
    settled = suggested = 0
    for txn in parked:
        match = await _match_transaction(company_id, txn)
        if not match or match.get("type") in ("suspense",):
            continue
        if "source" in match:
            await db.bank_transactions.update_one({"id": txn["id"]}, {"$set": {"suggested_match": {
                "matched_type": match["type"], "matched_id": match["id"], "matched_label": match["label"],
                "pending_approval": True, "reason": match.get("source")}}})
            suggested += 1
            continue
        if match["type"] == "sale" and await _has_real_receipts(match["id"]):
            continue  # a receipt entered by hand already holds this money: leave it for a person
        reverted = False
        try:
            await _revert_match_effects(txn)
            reverted = True
            fresh = {**txn, "matched_type": match["type"], "matched_id": match["id"], "matched_label": match["label"],
                     "journal_entry_id": None}
            entry_id = await _auto_post_for_match(company_id, fresh, match, current_user.id)
        except HTTPException:
            entry_id = None
        if not entry_id:
            if reverted:
                await _restore_to_suspense(company_id, txn, current_user)   # never leave Bank short by the reversed entry
            continue
        await db.bank_transactions.update_one({"id": txn["id"]}, {"$set": {
            "matched_type": match["type"], "matched_id": match["id"], "matched_label": match["label"],
            "journal_entry_id": entry_id, "auto_suspensed": False, "prev_match_status": fresh.get("prev_match_status"),
            "prev_amount_paid": fresh.get("prev_amount_paid"), "suggested_match": None}})
        await _log_recon_audit(fresh, "rematched_from_suspense", current_user,
                               previous_match={"type": "suspense", "id": txn.get("matched_id"), "label": txn.get("matched_label")})
        settled += 1
    return {"checked": len(parked), "settled": settled, "suggested": suggested, "repaired": repaired}


@router.get("/bank-accounts/{bank_account_id}/transactions")
async def list_transactions(
    bank_account_id: str, matched: Optional[str] = Query(None, description="matched | unmatched | all"),
    current_user: User = Depends(get_current_user),
):
    if not _perm_view_bank(current_user):
        raise HTTPException(403, "Access denied.")
    q: dict = {"bank_account_id": bank_account_id}
    if matched == "matched":
        q["matched_type"] = {"$nin": [None, "suspense"]}   # parked lines are not matched
    elif matched == "suspense":
        q["matched_type"] = "suspense"
    elif matched == "unmatched":
        q["matched_type"] = None
    items = await db.bank_transactions.find(q, {"_id": 0}).sort("date", -1).to_list(20000)
    return items


@router.get("/bank-accounts/{bank_account_id}/intelligence")
async def get_bank_account_intelligence(bank_account_id: str, current_user: User = Depends(get_current_user)):
    """
    Reconciliation statistics + fraud/anomaly flags computed directly from
    the live `bank_transactions` collection — i.e. the same data
    /upload-statement and /transactions actually use.

    (The older Phase 8 BankStatistics module reads from
    bank_transaction_history / bank_reconciliation instead, which nothing
    in the live upload path writes to, so it always reports zeros. This
    endpoint reuses Phase 8's FraudDetector — which is DB-agnostic, just a
    pure function over a transaction list — against the real data instead.)
    """
    if not _perm_view_bank(current_user):
        raise HTTPException(403, "Access denied.")

    txns = await db.bank_transactions.find({"bank_account_id": bank_account_id}, {"_id": 0}).sort("date", -1).to_list(20000)

    total = len(txns)
    matched = sum(1 for t in txns if t.get("matched_type") and t.get("matched_type") != "suspense")
    suspensed = sum(1 for t in txns if t.get("matched_type") == "suspense")
    unmatched = total - matched - suspensed
    total_debit = round(sum(float(t.get("debit") or 0) for t in txns), 2)
    total_credit = round(sum(float(t.get("credit") or 0) for t in txns), 2)

    statistics = {
        "total_transactions": total,
        "matched": matched,
        "auto_suspensed": suspensed,
        "unmatched": unmatched,
        "reconciliation_rate": round((matched / total) * 100, 1) if total else 0.0,
        "total_debit": total_debit,
        "total_credit": total_credit,
        "net_movement": round(total_credit - total_debit, 2),
    }

    # Normalise into the generic {id, amount, date, narration, type, bank_account_id}
    # shape FraudDetector.analyse_transactions expects.
    normalised = []
    for t in txns:
        debit, credit = float(t.get("debit") or 0), float(t.get("credit") or 0)
        normalised.append({
            "id": t.get("id"),
            "amount": debit or credit,
            "date": t.get("date"),
            "narration": t.get("description") or "",
            "type": "debit" if debit else "credit",
            "bank_account_id": t.get("bank_account_id"),
        })

    anomalies = []
    try:
        from backend.bank_ai.fraud_detector import FraudDetector
        anomalies = await FraudDetector.analyse_transactions(normalised)
    except Exception as e:
        import logging
        logging.getLogger(__name__).warning(f"[bank_intelligence] fraud scan failed: {e}")

    return {"statistics": statistics, "anomalies": anomalies}





@router.post("/bank-transactions/ai-auto-match")
async def run_ai_auto_match(payload: Optional[AIAutoMatchInput] = None, current_user: User = Depends(get_current_user)):
    require_finix_action(current_user, "can_view_bank", "edit")
    bank_acc_id = payload.bank_account_id if payload else None
    
    query = {"matched_type": {"$in": [None, ""]}}
    if bank_acc_id:
        query["bank_account_id"] = bank_acc_id
    
    unmatched = await db.bank_transactions.find(query).to_list(1000)
    if not unmatched:
        return {"success": True, "message": "No unmatched transactions found.", "matchedCount": 0}

    # NOTE: not pre-filtered by company_id — a multi-company setup mixes
    # every open invoice/bill here, so the per-candidate loop below checks
    # company_id against the transaction's own company before considering it.
    from backend.tenant_runtime import own_companies_filter
    mine = own_companies_filter()
    scope = {"company_id": mine} if mine else {}
    open_sales = await db.invoices.find({**scope, "status": {"$nin": ["paid", "cancelled"]}}, {"_id": 0}).to_list(5000)
    open_purchases = await db.purchase_invoices.find({**scope, "payment_status": {"$ne": "paid"}}, {"_id": 0}).to_list(5000)
    coa_items = await db.chart_of_accounts.find(scope, {"_id": 0}).to_list(5000)

    matched_count = 0
    posted_count = 0
    suggested_count = 0
    taken: set = set()          # a document settled earlier in this same run is not offered again

    async def _suggest(txn_id: str, mtype: str, mid: str, label: str, why: str):
        await db.bank_transactions.update_one({"id": txn_id}, {"$set": {"suggested_match": {
            "matched_type": mtype, "matched_id": mid, "matched_label": label,
            "pending_approval": True, "reason": why}}})

    for txn in unmatched:
        txn_id = txn.get("id")
        txn_company = txn.get("company_id", "")
        desc = (txn.get("description") or "").strip()
        debit = float(txn.get("debit") or 0)
        credit = float(txn.get("credit") or 0)

        def _same_company(d):
            return not txn_company or d.get("company_id", "") == txn_company

        # Same rule as statement upload: post only when exactly one open document
        # has this amount AND the narration names the party or its number.
        if credit > 0:
            pool = [s_ for s_ in open_sales if _same_company(s_) and s_.get("id") not in taken
                    and s_.get("status") != "cancelled"
                    and s_.get("invoice_type", "tax_invoice") not in ("proforma", "estimate", "credit_note")]

            def _due(c):
                due = c.get("amount_due")
                return float(due) if due is not None else float(c.get("grand_total") or c.get("total_amount") or 0)
            doc, why = _pick_document(credit, desc, pool, _due, lambda c: c.get("client_name") or c.get("party_name"),
                                      lambda c: c.get("invoice_no"))
            if doc and why == "auto" and await _has_real_receipts(doc.get("id")):
                why = "receipt_already_recorded"
            if doc:
                label = f"Invoice #{doc.get('invoice_no', '')} - {doc.get('client_name', '')}"
                if why == "auto":
                    try:
                        entry_id = await _auto_post_for_match(
                            txn_company, txn,
                            {"type": "sale", "id": doc.get("id"),
                             "label": doc.get("client_name") or doc.get("invoice_no") or "Sale invoice",
                             "grand_total": float(doc.get("grand_total") or 0)},
                            current_user.id)
                    except HTTPException:
                        entry_id = None
                    if entry_id:
                        await db.bank_transactions.update_one({"id": txn_id}, {"$set": {
                            "matched_type": "sale", "matched_id": doc.get("id"), "matched_label": label,
                            "confidence_score": 95, "pending_approval": False, "journal_entry_id": entry_id,
                            "prev_match_status": txn.get("prev_match_status"),
                            "prev_amount_paid": txn.get("prev_amount_paid")},
                            "$unset": {"suggested_match": ""}})
                        taken.add(doc.get("id"))
                        matched_count += 1
                        posted_count += 1
                        continue
                    why = "needs_review"
                await _suggest(txn_id, "sale", doc.get("id"), label, why)
                suggested_count += 1
                continue

        if debit > 0:
            pool = [p_ for p_ in open_purchases if _same_company(p_) and p_.get("id") not in taken
                    and p_.get("payment_status") != "paid" and p_.get("status") != "cancelled"]
            doc, why = _pick_document(debit, desc, pool, lambda c: c.get("grand_total") or c.get("total_amount"),
                                      lambda c: c.get("supplier_name") or c.get("vendor_name"), lambda c: c.get("invoice_no"))
            if doc and why == "auto" and float(doc.get("paid_amount") or 0) > 0:
                why = "already_part_paid"
            if doc:
                label = f"Bill #{doc.get('invoice_no', '')} - {doc.get('supplier_name', '')}"
                if why == "auto":
                    try:
                        entry_id = await _auto_post_for_match(
                            txn_company, txn,
                            {"type": "purchase", "id": doc.get("id"),
                             "label": doc.get("supplier_name") or doc.get("invoice_no") or "Purchase invoice",
                             "grand_total": float(doc.get("grand_total") or 0)},
                            current_user.id)
                    except HTTPException:
                        entry_id = None
                    if entry_id:
                        await db.bank_transactions.update_one({"id": txn_id}, {"$set": {
                            "matched_type": "purchase", "matched_id": doc.get("id"), "matched_label": label,
                            "confidence_score": 92, "pending_approval": False, "journal_entry_id": entry_id,
                            "prev_match_status": txn.get("prev_match_status"),
                            "prev_amount_paid": txn.get("prev_amount_paid")},
                            "$unset": {"suggested_match": ""}})
                        taken.add(doc.get("id"))
                        matched_count += 1
                        posted_count += 1
                        continue
                    why = "needs_review"
                await _suggest(txn_id, "purchase", doc.get("id"), label, why)
                suggested_count += 1
                continue

        # Salary / rent / interest / bank charges: only a SUGGESTED head, never a
        # silent match (a match with no journal entry used to leave the bank
        # ledger short of the real statement).
        low = desc.lower()
        target_coa = None
        company_coa = [c for c in coa_items if _same_company(c)]
        if "salary" in low or "wage" in low:
            target_coa = next((c for c in company_coa if "salary" in c.get("name", "").lower()), None)
        elif "rent" in low:
            target_coa = next((c for c in company_coa if "rent" in c.get("name", "").lower()), None)
        elif "interest" in low:
            target_coa = next((c for c in company_coa if "interest" in c.get("name", "").lower()), None)
        elif "bank charge" in low or "charges" in low or " fee" in f" {low}":
            target_coa = next((c for c in company_coa if "bank charge" in c.get("name", "").lower()), None)
        if target_coa:
            await _suggest(txn_id, "expense" if debit > 0 else "revenue", target_coa.get("id"),
                           target_coa.get("name"), "keyword")
            suggested_count += 1

    return {
        "success": True,
        "message": (f"Auto-match complete: {posted_count} posted (one clear match each), "
                    f"{suggested_count} suggested for you to confirm."),
        "matchedCount": matched_count,
        "suggestedCount": suggested_count,
    }


async def _confirmed_bank_tds(txn: dict, payload) -> Optional[dict]:
    """The TDS split the user confirmed on a sale / purchase match, re-checked against the document. None if none."""
    tds_amt = round(float(getattr(payload, "tds_amount", 0) or 0), 2)
    if tds_amt <= 0:
        return None
    if payload.matched_type not in ("sale", "purchase") or not payload.post_journal:
        raise HTTPException(400, "TDS can only be split off when the line is matched to an invoice or bill with the journal on.")
    sale = payload.matched_type == "sale"
    doc = await (db.invoices if sale else db.purchase_invoices).find_one({"id": payload.matched_id}, {"_id": 0})
    if not doc:
        raise HTTPException(404, "Matched record not found.")
    amount = float(txn.get("credit") if sale else txn.get("debit") or 0)
    paid = float((doc.get("amount_paid") if sale else doc.get("paid_amount")) or 0)
    due = round(float(doc.get("grand_total") or 0) - paid, 2)
    taxable = float((doc.get("total_taxable") if sale else doc.get("taxable_amount")) or 0)
    try:
        _tds_sf.verify(taxable, due, amount, tds_amt, payload.tds_section or "", txn.get("date"))
    except ValueError as ex:
        raise HTTPException(400, str(ex))
    return {"tds_amount": tds_amt, "tds_section": (payload.tds_section or "").strip().upper()}


@router.post("/bank-transactions/{txn_id}/match")
async def manual_match_transaction(txn_id: str, payload: ManualMatchInput, current_user: User = Depends(get_current_user)):
    require_finix_action(current_user, "can_view_bank", "edit")
    txn = await db.bank_transactions.find_one({"id": txn_id}, {"_id": 0})
    if not txn:
        raise HTTPException(404, "Bank transaction not found.")
    if txn.get("matched_type") == payload.matched_type and txn.get("matched_id") == payload.matched_id:
        raise HTTPException(400, "This transaction is already matched to that record.")
    # A line parked in Suspense is waiting to be classified, not matched: matching it replaces the parking entry.
    parked = txn.get("matched_type") == "suspense"
    if txn.get("matched_type") and not parked:
        raise HTTPException(400, "This transaction is already matched — use Edit Match to change it.")
    if parked and not payload.post_journal:
        raise HTTPException(400, "A line parked in Suspense is already in the books; classify it with the journal posting on.")

    if payload.post_journal and payload.matched_type in ("sale", "purchase"):
        other_txn_id = await _already_settled_by_other_txn(payload.matched_type, payload.matched_id, txn_id)
        if other_txn_id:
            kind = "invoice" if payload.matched_type == "sale" else "bill"
            raise HTTPException(
                409,
                f"That {kind} is already marked Paid — it was settled by a different bank "
                f"transaction (id {other_txn_id}). Matching this transaction to it too would "
                f"post a second receipt for money that was only received once. If this really "
                f"is a separate payment, match it to the correct invoice/bill instead; if it's "
                f"a duplicate bank line, ignore or delete this transaction.",
            )

    tds = await _confirmed_bank_tds(txn, payload)
    update = {"matched_type": payload.matched_type, "matched_id": payload.matched_id, "matched_label": payload.matched_label}
    if parked:
        update["auto_suspensed"] = payload.matched_type == "suspense"
    if tds:
        update.update(tds)
    if payload.post_journal:
        reverted = False
        try:
            if parked:
                await _revert_match_effects(txn)    # the Suspense entry comes out, the real posting goes in
                reverted = True
                txn = {**txn, "matched_type": payload.matched_type, "matched_id": payload.matched_id,
                       "matched_label": payload.matched_label, "journal_entry_id": None}
            entry_id = await _auto_post_for_match(
                txn.get("company_id", ""), txn,
                {"type": payload.matched_type, "id": payload.matched_id, "label": payload.matched_label, **(tds or {})},
                current_user.id,
            )
            if parked and not entry_id:
                raise HTTPException(409, "That match could not be posted to the books, so the line stays in Suspense.")
        except HTTPException:
            if reverted:
                await _restore_to_suspense(txn.get("company_id", ""), txn, current_user)   # Bank must never be left short
            raise
        update["prev_match_status"] = txn.get("prev_match_status")
        update["prev_amount_paid"] = txn.get("prev_amount_paid")
        if entry_id:
            update["journal_entry_id"] = entry_id
    await db.bank_transactions.update_one({"id": txn_id}, {"$set": update, "$unset": {"suggested_match": ""}})

    # Learn this pattern for machine learning feedback loops
    try:
        await learn_transaction_match(txn.get("description", ""), payload.matched_type, payload.matched_id, payload.matched_label,
                                      txn.get("company_id", ""), txn.get("debit", 0), txn.get("credit", 0), txn.get("reference", ""))
    except Exception:
        pass
    await _learn_bank_signal_for_bill(txn, payload.matched_type, payload.matched_id, current_user.id)

    # Auto-match other similar transactions across the system
    try:
        await auto_match_similar_transactions(
            txn.get("company_id", ""), txn.get("description", ""),
            payload.matched_type, payload.matched_id, payload.matched_label,
            payload.post_journal, current_user.id
        )
    except Exception as e:
        import logging
        logging.error(f"Error in auto-matching similar transactions: {e}")

    await _log_recon_audit(
        txn, "matched", current_user,
        new_match={"type": payload.matched_type, "id": payload.matched_id, "label": payload.matched_label},
        confidence=payload.confidence, reason=payload.reason,
    )
    return {"success": True}


async def _learn_bank_signal_for_bill(txn: dict, matched_type: str, bill_id: str, user_id: str) -> None:
    """Finix learning: a person paid/matched a purchase bill from the bank. Best-effort — never blocks matching."""
    if matched_type != "purchase" or not bill_id:
        return
    try:
        from backend.accounting_ai import invoice_learning as _il
        bill = await db.purchase_invoices.find_one({"id": bill_id}, {"_id": 0})
        if bill:
            await _il.learn_from_bank_bill_match(txn.get("company_id", "") or bill.get("company_id", ""), bill,
                                                 txn_id=txn.get("id", ""), user_id=user_id)
    except Exception:
        pass


class LinkReceiptInput(BaseModel):
    payment_id: Optional[str] = None            # one receipt …
    payment_ids: Optional[List[str]] = None     # … or several that together make up the deposit


async def _link_candidates(txn: dict, invoice_id: str) -> list:
    """Receipts entered by hand for an invoice, and whether each one can be tied to this bank line."""
    amount = round(float(txn.get("credit") or 0), 2)
    out = []
    for p in await db.payments.find({"invoice_id": invoice_id, "auto_generated": {"$ne": True}, "payment_mode": {"$ne": "tds"}},
                                    {"_id": 0}).sort("payment_date", 1).to_list(100):
        taken = p.get("bank_txn_id") and p.get("bank_txn_id") != txn.get("id")
        diff = round(float(p.get("amount") or 0) - amount, 2)
        out.append({"id": p["id"], "amount": p.get("amount"), "payment_date": p.get("payment_date"), "payment_mode": p.get("payment_mode"),
                    "reference_no": p.get("reference_no") or "", "difference": diff,
                    "linked_to_other_line": bool(taken), "fits": (not taken) and abs(diff) <= 1.0})
    return out


@router.get("/bank-transactions/{txn_id}/link-candidates")
async def link_receipt_candidates(txn_id: str, invoice_id: str, current_user: User = Depends(get_current_user)):
    require_finix_action(current_user, "can_view_bank", "edit")
    txn = await db.bank_transactions.find_one({"id": txn_id}, {"_id": 0})
    if not txn:
        raise HTTPException(404, "Bank transaction not found.")
    inv = await db.invoices.find_one({"id": invoice_id}, {"_id": 0, "invoice_no": 1, "client_name": 1, "company_id": 1})
    if not inv or str(inv.get("company_id") or "") != str(txn.get("company_id") or ""):
        raise HTTPException(404, "Invoice not found for this bank line.")
    return {"invoice_no": inv.get("invoice_no"), "client_name": inv.get("client_name"), "bank_amount": txn.get("credit"),
            "bank_date": txn.get("date"), "receipts": await _link_candidates(txn, invoice_id)}


@router.post("/bank-transactions/{txn_id}/link-receipt")
async def link_bank_line_to_receipt(txn_id: str, payload: LinkReceiptInput, current_user: User = Depends(get_current_user)):
    """The money on this bank line is the receipt already recorded by hand: tie them together without posting
    anything new (the receipt already debited Bank). A line parked in Suspense has its parking entry taken out,
    because the receipt now carries that money."""
    require_finix_action(current_user, "can_view_bank", "edit")
    txn = await db.bank_transactions.find_one({"id": txn_id}, {"_id": 0})
    if not txn:
        raise HTTPException(404, "Bank transaction not found.")
    if float(txn.get("credit") or 0) <= 0:
        raise HTTPException(400, "Only a deposit can be linked to a receipt.")
    parked = txn.get("matched_type") == "suspense"
    if txn.get("matched_type") and not parked:
        raise HTTPException(400, "This bank line is already matched. Unmatch it first.")
    ids = list(dict.fromkeys([*(payload.payment_ids or []), *([payload.payment_id] if payload.payment_id else [])]))
    if not ids:
        raise HTTPException(400, "Choose at least one receipt to link.")
    pays = []
    for pid in ids:
        pay = await db.payments.find_one({"id": pid}, {"_id": 0})
        if not pay or pay.get("auto_generated") or pay.get("payment_mode") == "tds":
            raise HTTPException(404, "That receipt was not found.")
        if pay.get("bank_txn_id") and pay["bank_txn_id"] != txn_id:
            raise HTTPException(409, "A chosen receipt is already linked to another bank line.")
        pays.append(pay)
    invs = {}
    for pay in pays:
        iv = invs.get(pay.get("invoice_id")) or await db.invoices.find_one(
            {"id": pay.get("invoice_id")}, {"_id": 0, "id": 1, "invoice_no": 1, "client_name": 1, "company_id": 1})
        if not iv or str(iv.get("company_id") or "") != str(txn.get("company_id") or ""):
            raise HTTPException(400, "A chosen receipt belongs to a different company.")
        invs[iv["id"]] = iv
    total = round(sum(float(p.get("amount") or 0) for p in pays), 2)
    diff = round(total - float(txn.get("credit") or 0), 2)
    if abs(diff) > 1.0:
        word = "receipt" if len(pays) == 1 else "receipts"
        raise HTTPException(400, f"The {word} (₹{total:,.2f}) and the bank line (₹{float(txn.get('credit') or 0):,.2f}) are different amounts"
                                 + (f" — ₹{abs(diff):,.2f} {'short' if diff < 0 else 'too much'}." if len(pays) > 1 else ".")
                                 + " Correct the receipt amount first, or choose the right receipts.")
    first = next(iter(invs.values()))
    if len(invs) == 1:
        label = f"{first.get('invoice_no') or ''} · {first.get('client_name') or ''}".strip(" ·")
    else:
        label = f"{len(invs)} invoices: " + ", ".join(str(v.get("invoice_no") or "") for v in invs.values()) + (f" · {first.get('client_name')}" if first.get("client_name") else "")
    reverted = False
    try:
        if parked:
            await _revert_match_effects(txn)          # the Suspense entry comes out; the receipts already hold the money
            reverted = True
        await db.bank_transactions.update_one(
            {"id": txn_id},
            {"$set": {"matched_type": "sale", "matched_id": first["id"], "matched_label": label, "linked_payment_id": pays[0]["id"],
                      "linked_payment_ids": [p["id"] for p in pays],
                      "journal_entry_id": None, "auto_suspensed": False, "prev_match_status": None, "tds_amount": 0.0, "tds_section": ""},
             "$unset": {"suggested_match": ""}})
        await db.payments.update_many({"id": {"$in": [p["id"] for p in pays]}}, {"$set": {"bank_txn_id": txn_id}})
    except Exception:
        if reverted:
            await _restore_to_suspense(txn.get("company_id", ""), txn, current_user)
        raise
    await _log_recon_audit(txn, "matched", current_user, new_match={"type": "sale", "id": first["id"], "label": label},
                           reason=f"Linked to {len(pays)} receipt(s) totalling ₹{total:,.2f} (no new posting)")
    return {"success": True, "linked_payment_ids": [p["id"] for p in pays]}


@router.post("/bank-transactions/{txn_id}/edit-match")
async def edit_match_transaction(txn_id: str, payload: ManualMatchInput, current_user: User = Depends(get_current_user)):
    """Atomically replaces an existing match: reverses the previous
    reconciliation's ledger/status effects, then applies the new one. Refuses
    to 're-edit' onto the exact same record (duplicate reconciliation)."""
    require_finix_action(current_user, "can_view_bank", "edit")
    txn = await db.bank_transactions.find_one({"id": txn_id}, {"_id": 0})
    if not txn:
        raise HTTPException(404, "Bank transaction not found.")
    if not txn.get("matched_type"):
        raise HTTPException(400, "This transaction isn't matched yet — use Match instead of Edit Match.")
    if txn.get("matched_type") == payload.matched_type and txn.get("matched_id") == payload.matched_id:
        raise HTTPException(400, "This transaction is already matched to that record.")

    if payload.post_journal and payload.matched_type in ("sale", "purchase"):
        other_txn_id = await _already_settled_by_other_txn(payload.matched_type, payload.matched_id, txn_id)
        if other_txn_id:
            kind = "invoice" if payload.matched_type == "sale" else "bill"
            raise HTTPException(
                409,
                f"That {kind} is already marked Paid — it was settled by a different bank "
                f"transaction (id {other_txn_id}). Re-matching this transaction to it too would "
                f"post a second receipt for money that was only received once. If this really "
                f"is a separate payment, match it to the correct invoice/bill instead; if it's "
                f"a duplicate bank line, ignore or delete this transaction.",
            )

    previous_match = {"type": txn.get("matched_type"), "id": txn.get("matched_id"), "label": txn.get("matched_label")}
    await _revert_match_effects(txn)      # also frees the invoice/bill, so the TDS check below sees its true balance
    tds = await _confirmed_bank_tds(txn, payload)

    update = {"matched_type": payload.matched_type, "matched_id": payload.matched_id, "matched_label": payload.matched_label,
              "journal_entry_id": None, "prev_match_status": None, "auto_suspensed": payload.matched_type == "suspense",
              "tds_amount": (tds or {}).get("tds_amount", 0.0), "tds_section": (tds or {}).get("tds_section", "")}
    # txn still carries the OLD journal_entry_id/matched_* in memory — clear
    # them before re-posting so _auto_post_for_match snapshots the record's
    # freshly-reverted status, not the stale one.
    txn["journal_entry_id"] = None
    if payload.post_journal:
        try:
            entry_id = await _auto_post_for_match(
                txn.get("company_id", ""), txn,
                {"type": payload.matched_type, "id": payload.matched_id, "label": payload.matched_label, **(tds or {})},
                current_user.id,
            )
        except HTTPException:
            # the old entry is already reversed: park the line so Bank still equals the statement, then report
            await _restore_to_suspense(txn.get("company_id", ""), txn, current_user)
            raise
        update["prev_match_status"] = txn.get("prev_match_status")
        if entry_id:
            update["journal_entry_id"] = entry_id
    await db.bank_transactions.update_one({"id": txn_id}, {"$set": update, "$unset": {"suggested_match": ""}})

    # Learn this pattern for machine learning feedback loops
    try:
        await learn_transaction_match(txn.get("description", ""), payload.matched_type, payload.matched_id, payload.matched_label,
                                      txn.get("company_id", ""), txn.get("debit", 0), txn.get("credit", 0), txn.get("reference", ""))
    except Exception:
        pass
    await _learn_bank_signal_for_bill(txn, payload.matched_type, payload.matched_id, current_user.id)

    # Auto-match other similar transactions across the system
    try:
        await auto_match_similar_transactions(
            txn.get("company_id", ""), txn.get("description", ""),
            payload.matched_type, payload.matched_id, payload.matched_label,
            payload.post_journal, current_user.id
        )
    except Exception as e:
        import logging
        logging.error(f"Error in auto-matching similar transactions in edit-match: {e}")

    new_match = {"type": payload.matched_type, "id": payload.matched_id, "label": payload.matched_label}
    await _log_recon_audit(
        txn, "edited", current_user, previous_match=previous_match, new_match=new_match,
        confidence=payload.confidence, reason=payload.reason,
    )
    return {"success": True}


@router.post("/bank-transactions/{txn_id}/unmatch")
async def unmatch_transaction(txn_id: str, payload: UnmatchInput = UnmatchInput(), current_user: User = Depends(get_current_user)):
    require_finix_action(current_user, "can_view_bank", "edit")
    txn = await db.bank_transactions.find_one({"id": txn_id}, {"_id": 0})
    if not txn:
        raise HTTPException(404, "Bank transaction not found.")
    if not txn.get("matched_type"):
        raise HTTPException(400, "This transaction isn't matched.")

    previous_match = {"type": txn.get("matched_type"), "id": txn.get("matched_id"), "label": txn.get("matched_label")}
    await _revert_match_effects(txn)
    await db.bank_transactions.update_one(
        {"id": txn_id},
        {"$set": {"matched_type": None, "matched_id": None, "matched_label": None, "journal_entry_id": None,
                  "prev_match_status": None, "auto_suspensed": False, "tds_amount": 0.0, "tds_section": "",
                  "linked_payment_id": None, "linked_payment_ids": []}}
    )
    await _log_recon_audit(txn, "unmatched", current_user, previous_match=previous_match, reason=payload.reason)
    return {"success": True}



@router.post("/bank-transactions/{txn_id}/ignore")
async def ignore_transaction(txn_id: str, payload: IgnoreInput = IgnoreInput(), current_user: User = Depends(get_current_user)):
    """Marks an unmatched transaction as ignored (e.g. an internal transfer or
    bank charge that will never have an invoice) so it stops showing up in
    the Unmatched queue. Persisted — unlike a client-side-only flag, it
    survives a page reload. Does not touch matched_type/matched_id, so an
    ignored transaction can still be matched later if that changes."""
    require_finix_action(current_user, "can_view_bank", "edit")
    txn = await db.bank_transactions.find_one({"id": txn_id}, {"_id": 0})
    if not txn:
        raise HTTPException(404, "Bank transaction not found.")
    await db.bank_transactions.update_one({"id": txn_id}, {"$set": {"ignored": bool(payload.ignored)}})
    return {"success": True, "ignored": bool(payload.ignored)}


@router.post("/bank-transactions/{txn_id}/reject-suggestion")
async def reject_suggestion(txn_id: str, current_user: User = Depends(get_current_user)):
    """Rejects/dismisses a suggested match on an unmatched bank transaction."""
    require_finix_action(current_user, "can_view_bank", "edit")
    txn = await db.bank_transactions.find_one({"id": txn_id}, {"_id": 0})
    if not txn:
        raise HTTPException(404, "Bank transaction not found.")
    await db.bank_transactions.update_one({"id": txn_id}, {"$unset": {"suggested_match": ""}})
    return {"success": True}


@router.delete("/bank-transactions/{txn_id}")
async def delete_transaction(txn_id: str, current_user: User = Depends(get_current_user)):
    require_finix_action(current_user, "can_view_bank", "delete")
    if not _perm_view_bank(current_user):
        raise HTTPException(403, "Access denied.")
    txn = await db.bank_transactions.find_one({"id": txn_id}, {"_id": 0})
    if txn and txn.get("journal_entry_id"):
        await db.journal_lines.delete_many({"entry_id": txn["journal_entry_id"]})
        await db.journal_entries.delete_one({"id": txn["journal_entry_id"]})
    result = await db.bank_transactions.delete_one({"id": txn_id})
    if result.deleted_count == 0:
        raise HTTPException(404, "Bank transaction not found.")
    return {"success": True}


# ═══════════════════════════════════════════════════════════
# PHASE 8 – BANK INTELLIGENCE & AUTO RECONCILIATION ROUTER
# ═══════════════════════════════════════════════════════════



@router.post("/bank-accounts/{bank_account_id}/process-statement")
async def process_statement_intelligence(
    bank_account_id: str,
    company_id: str = Form(""),
    file: UploadFile = File(...),
    current_user: User = Depends(get_current_user)
):
    """
    Autonomous Statement processing pipeline (Phase 8).
    Extracts, classifies, matches, posts journals and calculates statistics.
    """
    require_finix_action(current_user, "can_view_bank", "edit")
    if not _perm_view_bank(current_user):
        raise HTTPException(403, "Access denied.")
    
    file_bytes = await read_upload(file, MAX_FILE_BYTES)
    if len(file_bytes) > MAX_FILE_BYTES:
        raise HTTPException(413, "File exceeds maximum size limits.")

    from backend.bank_ai.bank_engine import BankIntelligenceEngine
    try:
        res = await BankIntelligenceEngine.process_bank_statement(
            file_bytes=file_bytes,
            filename=file.filename or "statement",
            bank_account_id=bank_account_id,
            company_id=company_id,
            user_id=current_user.id
        )
        return res
    except Exception as e:
        raise HTTPException(500, f"Autonomous processing pipeline failed: {e}")


@router.get("/bank-accounts/{bank_account_id}/statistics")
async def get_bank_account_statistics(bank_account_id: str, current_user: User = Depends(get_current_user)):
    """
    Retrieves aggregated reconciliation rates and cash inflows/outflows volumes.
    """
    if not _perm_view_bank(current_user):
        raise HTTPException(403, "Access denied.")
    
    from backend.bank_ai.bank_statistics import BankStatistics
    stats = await BankStatistics.compute_and_save(bank_account_id)
    return stats


@router.get("/bank-accounts/{bank_account_id}/cashflow")
async def get_cashflow_projections(bank_account_id: str, company_id: str = "", current_user: User = Depends(get_current_user)):
    """
    Retrieves 30-60-90 days cash flow projections and historical daily trends.
    """
    if not _perm_view_bank(current_user):
        raise HTTPException(403, "Access denied.")
    
    from backend.bank_ai.cashflow_engine import CashflowEngine
    projections = await CashflowEngine.analyse_and_project(bank_account_id, company_id)
    return projections


@router.get("/bank-accounts/rules")
async def list_active_routing_rules(current_user: User = Depends(get_current_user)):
    """
    Exposes configured bank rules.
    """
    if not _perm_view_bank(current_user):
        raise HTTPException(403, "Access denied.")
    
    from backend.bank_ai.bank_rules import BankRulesManager
    rules = await BankRulesManager.get_all_rules()
    return rules


@router.post("/bank-accounts/rules")
async def create_routing_rule(payload: BankRulePayload, current_user: User = Depends(get_current_user)):
    """
    Adds a new ledger routing rule for automated matching.
    """
    if not _perm_view_bank(current_user):
        raise HTTPException(403, "Access denied.")
    
    from backend.bank_ai.bank_rules import BankRulesManager
    rule_id = await BankRulesManager.create_rule(
        name=payload.name,
        pattern=payload.pattern,
        category=payload.category,
        account_id=payload.account_id,
        account_name=payload.account_name,
        priority=payload.priority
    )
    return {"success": True, "rule_id": rule_id}


@router.delete("/bank-accounts/rules/{rule_id}")
async def delete_routing_rule(rule_id: str, current_user: User = Depends(get_current_user)):
    """
    Deactivates a custom matching rule.
    """
    require_finix_action(current_user, "can_view_bank", "delete")
    if not _perm_view_bank(current_user):
        raise HTTPException(403, "Access denied.")
    
    from backend.bank_ai.bank_rules import BankRulesManager
    success = await BankRulesManager.delete_rule(rule_id)
    if not success:
        raise HTTPException(404, "Rule not found or could not be deactivated.")
    return {"success": True}


@router.post("/bank-transactions/{txn_id}/manual-reconcile")
async def manual_reconcile_transaction_api(
    txn_id: str,
    payload: ManualReconcilePayload,
    current_user: User = Depends(get_current_user)
):
    """
    Triggers manual reconciliation, posting necessary ledger updates and ML feedback.

    NOTE: this used to delegate to backend.bank_ai.reconciliation_engine.
    ReconciliationEngine.manual_reconcile, a legacy module that (a) looked the
    transaction up in `bank_transaction_history` — a collection nothing in the
    live app writes to, so real transactions were never found — and (b) when it
    did post, set invoice.status="paid" without updating amount_paid/amount_due
    and tagged the journal entry with a source the invoice-sync engine doesn't
    recognize as "already settled." That caused the sync job to later post a
    SECOND Dr Bank / Cr Accounts Receivable entry for the same receipt, which
    Verify & Fix could never repair (it can only rebuild entries it created
    itself). This now posts through the same guarded, single write path
    (_auto_post_for_match) that /bank-accounts/run-ai-auto-match already uses,
    so there is exactly one journal entry per receipt and the invoice's
    amount_paid/amount_due/status stay in sync with it.
    """
    require_finix_action(current_user, "can_view_bank", "edit")
    if not _perm_view_bank(current_user):
        raise HTTPException(403, "Access denied.")

    txn = await db.bank_transactions.find_one({"id": txn_id}, {"_id": 0})
    if not txn:
        raise HTTPException(404, "Transaction not found.")

    company_id = payload.company_id or txn.get("company_id", "")
    match: Optional[dict] = None
    matched_label = None
    acct: Optional[dict] = None

    if payload.matched_record_type == "invoice" and payload.matched_record_id:
        inv = await db.invoices.find_one({"id": payload.matched_record_id}, {"_id": 0})
        if not inv:
            raise HTTPException(404, "Matched invoice not found.")
        matched_label = f"Invoice #{inv.get('invoice_no', '')} - {inv.get('client_name', '')}"
        match = {
            "type": "sale", "id": inv["id"],
            "label": inv.get("client_name") or inv.get("invoice_no") or "Sale invoice",
            "grand_total": float(inv.get("grand_total") or 0),
        }
    elif payload.matched_record_type in ("bill", "purchase") and payload.matched_record_id:
        bill = await db.purchase_invoices.find_one({"id": payload.matched_record_id}, {"_id": 0})
        if not bill:
            raise HTTPException(404, "Matched purchase bill not found.")
        matched_label = f"Bill #{bill.get('invoice_no', '')} - {bill.get('supplier_name', '')}"
        match = {
            "type": "purchase", "id": bill["id"],
            "label": bill.get("supplier_name") or bill.get("invoice_no") or "Purchase invoice",
            "grand_total": float(bill.get("grand_total") or 0),
        }
    elif payload.coa_account_id:
        acct = await db.chart_of_accounts.find_one({"id": payload.coa_account_id}, {"_id": 0})
        if not acct:
            raise HTTPException(404, "Ledger account not found.")
        acct_type = acct.get("type") if acct.get("type") in (
            "expense", "suspense", "asset", "liability", "revenue"
        ) else "expense"
        matched_label = acct.get("name", "Account")
        match = {"type": acct_type, "id": acct["id"], "label": acct.get("name", "Account"), "company_id": company_id}
    else:
        raise HTTPException(400, "Provide either matched_record_id/matched_record_type or coa_account_id.")

    entry_id = await _auto_post_for_match(company_id, txn, match, current_user.id)
    if not entry_id:
        raise HTTPException(
            409,
            "Could not post this match — the invoice/bill may already be settled by a "
            "different bank transaction. Check Bank Accounts \u2192 unmatched transactions."
        )

    await db.bank_transactions.update_one(
        {"id": txn_id},
        {"$set": {
            "matched_type": match["type"], "matched_id": match["id"],
            "matched_label": matched_label, "journal_entry_id": entry_id,
            "pending_approval": False,
        }},
    )

    # Finix learning: a person matched this bank line to a bill, or categorised it to an expense ledger.
    if match["type"] == "purchase":
        await _learn_bank_signal_for_bill(txn, "purchase", match["id"], current_user.id)
    if match["type"] in ("expense", "asset", "liability", "revenue", "equity", "purchase", "sale"):
        try:
            await learn_transaction_match(txn.get("description", ""), match["type"], match["id"], match.get("label") or matched_label,
                                          company_id, txn.get("debit", 0), txn.get("credit", 0), txn.get("reference", ""))
        except Exception:
            pass
    if match["type"] == "expense":
        try:
            from backend.accounting_ai import invoice_learning as _il
            await _il.learn_from_bank_categorization(
                company_id, txn.get("description", ""), (acct or {}).get("code", ""), (acct or {}).get("name", ""),
                txn_id=txn_id, user_id=current_user.id)
        except Exception:
            pass

    # Reinforcement learning feedback — unchanged behavior from before.
    if payload.category and txn.get("description"):
        import re as _re
        pattern = _re.sub(r"\d+", "", txn.get("description", "")).strip()[:30]
        if len(pattern) > 5:
            from backend.bank_ai.bank_storage import BankStorage
            await BankStorage.update_reinforcement_feedback(pattern, payload.category, +1)

    return {"status": "success", "message": "Transaction reconciled.", "journal_entry_id": entry_id}


@router.get("/bank-transactions/{txn_id}/audit-trail")
async def get_reconciliation_audit_trail_api(txn_id: str, current_user: User = Depends(get_current_user)):
    """
    Exposes auditable matching factors and confidence reasons for reconciliation choices.
    """
    if not _perm_view_bank(current_user):
        raise HTTPException(403, "Access denied.")
    
    from backend.bank_ai.reconciliation_audit import ReconciliationAudit
    audit = await ReconciliationAudit.get_audit_trail(txn_id)
    return audit



@router.post("/bank-transactions/backfill-unmatched-to-suspense")
async def backfill_unmatched_to_suspense(
    payload: Optional[BackfillSuspenseInput] = None, current_user: User = Depends(get_current_user),
):
    """One-time fix-up for statement lines imported *before* upload_statement
    started auto-parking unmatched lines to Suspense: every bank transaction
    still sitting with matched_type=None (and not explicitly ignored) never
    posted a journal entry, so the GL "Bank Accounts" balance has been
    silently understating/overstating the real bank balance ever since —
    and, for unmatched receipts, Accounts Receivable has stayed overstated
    because the ledger was never told the money arrived. This finds every
    such line (optionally scoped to one company) and parks each one to
    Suspense (9998) exactly like a manual "Park to Suspense" match, so
    Trial Balance / Balance Sheet / the Bank & Cash dashboard card start
    agreeing with the real statement again. Safe to re-run — only rows
    still unmatched are touched."""
    require_finix_action(current_user, "can_view_bank", "edit")
    if not _perm_view_bank(current_user):
        raise HTTPException(403, "Access denied. Request access from your admin in Permission Governance.")

    q: dict = {"matched_type": {"$in": [None, ""]}, "ignored": {"$ne": True}}
    if payload and payload.company_id:
        q["company_id"] = payload.company_id
    unmatched = await db.bank_transactions.find(q, {"_id": 0}).to_list(200000)

    parked, skipped = 0, 0
    for txn in unmatched:
        company_id = txn.get("company_id", "")
        suspense_id = await get_default_account_id(company_id, "9998")
        if not suspense_id:
            skipped += 1
            continue
        match = {"type": "suspense", "id": suspense_id, "label": "Unclassified (auto-parked)"}
        entry_id = await _auto_post_for_match(company_id, txn, match, current_user.id)
        if not entry_id:
            skipped += 1
            continue
        await db.bank_transactions.update_one(
            {"id": txn["id"]},
            {"$set": {
                "matched_type": "suspense", "matched_id": suspense_id,
                "matched_label": "Unclassified (auto-parked)",
                "journal_entry_id": entry_id, "auto_suspensed": True,
            }},
        )
        parked += 1

    return {"success": True, "scanned": len(unmatched), "parked_to_suspense": parked, "skipped": skipped}
