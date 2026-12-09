"""
MODULE 4 — System Integrity & Architecture Logic
=================================================
1. CONTROL BOUNDARIES: every system-generated journal entry (source in
   {"ai_zero_touch", "purchase", "sale", "bank"}) is locked — it can never be
   silently edited or hard-deleted through the normal accounting_core
   endpoints once posted - for EVERY role, admins included. A system entry
   is a projection of its source document (invoice, payment, bill, bank
   match), so it changes only when that document changes, and never inside a
   locked accounting period. Entries with adjustment-note history can never
   be deleted, so the audit trail can't be erased.
2. CORRECTIONS: staff raise an `AdjustmentNoteOverride` to fix a
   mis-categorised or mis-keyed locked entry. This *replaces the lines on the
   original entry itself* (so the ledger, trial balance, and every report
   reflect the corrected account/amount immediately — no orphaned second
   entry sitting next to it) while keeping a full before/after snapshot in
   `adjustment_note_overrides` for the permanent audit trail. Nothing is
   silently changed: every correction is logged with who made it, when, why,
   and exactly what the lines looked like before.
"""

import uuid
import logging
from datetime import datetime, date, timezone
from decimal import Decimal
from typing import Optional, List

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from backend.dependencies import db, client as mongo_client, get_current_user
from backend.models import User
from backend import accounting_core as ac
from backend.accounting_ai.accounting_controls import (
    AccountingControlError,
    parse_accounting_date,
    validate_balanced_lines,
    ensure_source_key,
)

router = APIRouter(prefix="/api/accounting-integrity", tags=["Accounting Integrity"])

LOCKED_SOURCES = {"ai_zero_touch", "purchase", "sale", "bank"}
logger = logging.getLogger(__name__)


# ── Shared ledger-change guards ─────────────────────────────────────────────
# Every path that removes or rewrites ledger history (journal delete/edit,
# invoice / payment / bank-transaction delete, ledger re-sync after an edit)
# goes through these helpers so the rules are identical everywhere:
#   1. the accounting period must be open for the date being changed,
#   2. the change is written to the hash-chained audit trail BEFORE it happens
#      (fail closed: if the audit trail is unavailable the change is refused).

def _coerce_date(value) -> Optional[date]:
    """Best-effort YYYY-MM-DD parse for legacy/ISO-datetime strings (None if unusable)."""
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value or "").strip()[:10]
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


async def active_lock_through(company_id: Optional[str]) -> Optional[date]:
    """Return the last locked day for this company's books, or None when open.

    Fails closed: an unreadable or malformed lock record blocks the change
    instead of being treated as "no lock".
    """
    try:
        doc = await db.accounting_locks.find_one(
            {"company_id": str(company_id or ""), "is_active": True}, {"_id": 0}
        )
    except Exception as exc:
        logger.exception("Unable to read accounting lock for company=%s", company_id)
        raise HTTPException(503, "Unable to verify the accounting period lock; the change was blocked.") from exc
    if not doc or not doc.get("locked_until_date"):
        return None
    locked = _coerce_date(doc.get("locked_until_date"))
    if locked is None:
        raise HTTPException(500, "The accounting period lock is misconfigured; the change was blocked.")
    return locked


async def assert_period_open(company_id: Optional[str], on_date, action: str = "change this entry") -> None:
    """Raise HTTP 400 if ``on_date`` falls inside the company's locked period."""
    day = _coerce_date(on_date)
    if day is None:
        return  # legacy row with no usable date: nothing to compare against
    locked = await active_lock_through(company_id)
    if locked is not None and day <= locked:
        raise HTTPException(
            400,
            f"Cannot {action}: the accounting period is locked through {locked.isoformat()} "
            f"and this record is dated {day.isoformat()}.",
        )


async def audit_ledger_event(company_id: Optional[str], event_type: str, user, payload: dict,
                             document_id: Optional[str] = None) -> None:
    """Append a hash-chained audit event. Fail closed (HTTP 503) if it cannot be written."""
    from backend.accounting_ai.accounting_controls import _append_audit
    try:
        await _append_audit(
            str(company_id or ""), event_type, getattr(user, "id", None) or "system", payload, document_id
        )
    except Exception as exc:
        logger.exception("Accounting audit write failed for %s", event_type)
        raise HTTPException(503, "The accounting audit trail is unavailable; the change was blocked.") from exc


async def snapshot_journal(entry_ids: List[str]) -> dict:
    """Capture entries + lines so a failed rewrite can be restored exactly."""
    entries = await db.journal_entries.find({"id": {"$in": list(entry_ids)}}, {"_id": 0}).to_list(len(entry_ids) or 1)
    lines = await db.journal_lines.find({"entry_id": {"$in": list(entry_ids)}}, {"_id": 0}).to_list(10000)
    return {"entries": entries, "lines": lines}


async def restore_journal(snapshot: dict) -> None:
    """Re-insert a snapshot taken by :func:`snapshot_journal` (idempotent)."""
    for entry in snapshot.get("entries", []):
        if not await db.journal_entries.find_one({"id": entry["id"]}, {"_id": 0, "id": 1}):
            await db.journal_entries.insert_one(dict(entry))
    have = {l["id"] for l in await db.journal_lines.find(
        {"entry_id": {"$in": [e["id"] for e in snapshot.get("entries", [])]}}, {"_id": 0, "id": 1}).to_list(10000)}
    missing = [dict(l) for l in snapshot.get("lines", []) if l["id"] not in have]
    if missing:
        await db.journal_lines.insert_many(missing)


async def record_posting_failure(company_id: Optional[str], source: str, source_id: Optional[str], error_type: str,
                                 message: str, entry_date: Optional[str] = None, narration: str = "",
                                 lines: Optional[List[dict]] = None, created_by: str = "system") -> None:
    """Persist a ledger sync/posting problem so it shows up in Accounting Integrity
    (approve/reject workflow) instead of vanishing into a log line. Never raises."""
    doc = {
        "id": str(uuid.uuid4()),
        "company_id": str(company_id or ""),
        "entry_date": str(entry_date or ""),
        "source": str(source or ""),
        "source_id": str(source_id) if source_id is not None else None,
        "narration": str(narration or ""),
        "lines": lines or [],
        "error_type": error_type,
        "error": message,
        "status": "POSTING_FAILED",
        "created_by": str(created_by or "system"),
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    try:
        await db.accounting_posting_failures.update_one(
            {"company_id": doc["company_id"], "source": doc["source"], "source_id": doc["source_id"]},
            {"$set": doc},
            upsert=True,
        )
    except Exception:
        logger.exception("Unable to persist posting failure: %s", doc)


async def resolve_posting_failures(company_id: Optional[str], source: str, source_id: Optional[str]) -> None:
    """Mark earlier POSTING_FAILED records for this document as superseded once it syncs cleanly."""
    try:
        await db.accounting_posting_failures.update_many(
            {"company_id": str(company_id or ""), "source": str(source or ""),
             "source_id": str(source_id) if source_id is not None else None, "status": "POSTING_FAILED"},
            {"$set": {"status": "SUPERSEDED", "resolved_at": datetime.now(timezone.utc).isoformat()}},
        )
    except Exception:
        logger.exception("Unable to resolve posting failures for %s:%s", source, source_id)


def journal_audit_summary(entry: dict, lines: List[dict]) -> dict:
    """Compact, complete description of an entry for the audit trail."""
    return {
        "entry_id": entry.get("id"),
        "entry_date": entry.get("entry_date"),
        "narration": entry.get("narration"),
        "source": entry.get("source"),
        "source_id": entry.get("source_id"),
        "total_debit": entry.get("total_debit"),
        "total_credit": entry.get("total_credit"),
        "lines": [
            {"account_id": l.get("account_id"), "account_name": l.get("account_name"),
             "debit": l.get("debit"), "credit": l.get("credit"), "memo": l.get("memo")}
            for l in lines
        ],
    }


def _perm_post(user: User) -> bool:
    if user.role == "admin":
        return True
    perms = user.permissions if isinstance(user.permissions, dict) else (
        user.permissions.model_dump() if user.permissions else {}
    )
    return bool(perms.get("can_post_journal_entries"))


def _perm_admin_override(user: User) -> bool:
    # Overrides touch the audit trail of an already-posted, system-generated
    # entry, so this is intentionally a higher bar than ordinary posting.
    if user.role == "admin":
        return True
    perms = user.permissions if isinstance(user.permissions, dict) else (
        user.permissions.model_dump() if user.permissions else {}
    )
    return bool(perms.get("can_manage_chart_of_accounts"))


class AdjustmentNoteOverride(BaseModel):
    original_entry_id: str
    company_id: str = ""
    reason: str = Field(..., min_length=10, description="Mandatory justification, min 10 chars.")
    correcting_lines: List[ac.JournalLine]
    entry_date: str = Field(default_factory=lambda: date.today().isoformat())


@router.post("/adjustment-note")
async def raise_adjustment_note(body: AdjustmentNoteOverride, current_user: User = Depends(get_current_user)):
    # An adjustment rewrites the figures of a posted entry: it is an edit of
    # Journal Entries, allowed for admins or an explicit Permission Matrix grant.
    from backend.finix_action_permissions import require_finix_action
    require_finix_action(current_user, "can_view_journal_entries", "edit")

    original = await db.journal_entries.find_one({"id": body.original_entry_id}, {"_id": 0})
    if not original:
        raise HTTPException(404, "Original journal entry not found.")

    new_lines = [l.model_dump() for l in body.correcting_lines]
    try:
        total_debit, total_credit = validate_balanced_lines(new_lines, tolerance=Decimal("0.00"))
    except AccountingControlError as exc:
        raise HTTPException(400, str(exc))

    previous_lines = await db.journal_lines.find({"entry_id": body.original_entry_id}, {"_id": 0}).to_list(1000)

    now = datetime.now(timezone.utc).isoformat()
    company_id = body.company_id or original["company_id"]

    # Validate every correction account belongs to the same book and is active.
    account_ids = {line["account_id"] for line in new_lines}
    accounts = await db.chart_of_accounts.find(
        {"company_id": company_id, "id": {"$in": list(account_ids)}},
        {"_id": 0, "id": 1, "name": 1, "is_active": 1, "is_group": 1, "is_postable": 1},
    ).to_list(len(account_ids))
    by_id = {a["id"]: a for a in accounts}
    for account_id in account_ids:
        account = by_id.get(account_id)
        if not account:
            raise HTTPException(400, f"Account {account_id} does not belong to company {company_id}.")
        if account.get("is_active") is False:
            raise HTTPException(400, f"Account {account_id} is inactive and cannot receive postings.")
        if account.get("is_group") is True or account.get("is_postable") is False:
            raise HTTPException(400, f"Account {account_id} is a non-postable/group account.")

    if original.get("reversed") or original.get("superseded_at"):
        raise HTTPException(400, "This journal entry has already been corrected. Raise the adjustment against the latest active entry.")

    # Adjustment is append-only: preserve the original lines, create one
    # reversing entry, then create a fresh corrected entry. Nothing in the
    # historical journal is deleted or rewritten.
    note_id = str(uuid.uuid4())
    reversal_entry = await reverse_journal_entry(
        body.original_entry_id,
        body.reason.strip(),
        current_user.id,
    )
    from backend import accounting_core as _ac
    try:
        corrected_entry = await _ac.post_journal_entry(
            company_id=company_id,
            entry_date=original.get("entry_date") or body.entry_date,
            narration=original.get("narration", "") + f" — Adjustment: {body.reason.strip()}",
            lines=new_lines,
            source="adjustment",
            source_id=note_id,
            created_by=current_user.id,
        )
    except Exception:
        # The original remains intact and already has its auditable reversal.
        # Do not delete either record to hide a failed correction attempt.
        raise

    await db.journal_entries.update_one(
        {"id": body.original_entry_id},
        {"$set": {
            "has_adjustment_history": True,
            "last_corrected_at": now,
            "last_corrected_by": current_user.id,
            "adjustment_note_id": note_id,
            "corrected_by_entry_id": corrected_entry.get("id"),
        }},
    )

    note_doc = {
        "id": note_id,
        "original_entry_id": body.original_entry_id,
        "reversal_entry_id": reversal_entry.get("id"),
        "corrected_entry_id": corrected_entry.get("id"),
        "company_id": company_id,
        "reason": body.reason.strip(),
        "previous_lines": [{k: v for k, v in pl.items() if k != "id"} for pl in previous_lines],
        "previous_total_debit": original.get("total_debit", 0),
        "previous_total_credit": original.get("total_credit", 0),
        "new_lines": new_lines,
        "new_total_debit": float(total_debit),
        "new_total_credit": float(total_credit),
        "raised_by": current_user.id,
        "raised_at": now,
        "status": "POSTED",
    }
    await db.adjustment_note_overrides.insert_one(dict(note_doc))
    note_doc.pop("_id", None)

    await _learn_from_adjustment(original, previous_lines, new_lines, company_id, current_user.id, note_id)

    return {"adjustment_note": note_doc, "updated_entry": corrected_entry}


async def _expense_head_of(lines: list, company_id: str) -> Optional[dict]:
    """The expense/asset account carrying the biggest debit in a purchase entry (not GST input / TDS)."""
    ids = list({l.get("account_id") for l in lines if l.get("account_id")})
    if not ids:
        return None
    accts = {a["id"]: a async for a in db.chart_of_accounts.find(
        {"company_id": company_id, "id": {"$in": ids}}, {"_id": 0, "id": 1, "code": 1, "name": 1, "type": 1})}
    best, best_amt = None, 0.0
    for l in lines:
        a = accts.get(l.get("account_id"))
        amt = float(l.get("debit") or 0)
        nm = (a or {}).get("name", "").lower()
        if not a or amt <= best_amt or a.get("type") not in ("expense", "asset"):
            continue
        if str(a.get("code")) == "1200" or "gst" in nm or "tds" in nm or "input" in nm:
            continue
        best, best_amt = a, amt
    return best


async def _learn_from_adjustment(original: dict, previous_lines: list, new_lines: list, company_id: str,
                                 user_id: str, note_id: str) -> None:
    """Finix learning: an Adjustment Note that re-posts a purchase bill to a different expense head is a
    correction of where that vendor's bills should go. Best-effort; never blocks the note."""
    try:
        if original.get("source") != "purchase" or not original.get("source_id"):
            return
        bill = await db.purchase_invoices.find_one({"id": original["source_id"]}, {"_id": 0})
        if not bill:
            return
        old, new = await _expense_head_of(previous_lines, company_id), await _expense_head_of(new_lines, company_id)
        if not new or (old and old.get("code") == new.get("code")):
            return
        from backend.accounting_ai import invoice_learning as _il
        await _il.record_ledger_signal(
            company_id, gstin=bill.get("supplier_gstin") or "", name=bill.get("supplier_name") or "",
            to_code=str(new.get("code")), to_name=new.get("name") or "", from_code=str((old or {}).get("code") or ""),
            signal="adjustment", user_id=user_id, ref=f"adjustment:{note_id}", create=True)
    except Exception as ex:
        logger.warning("Finix could not learn from adjustment note %s: %s", note_id, ex)


@router.get("/adjustment-notes")
async def list_adjustment_notes(
    company_id: str = Query(""), original_entry_id: Optional[str] = Query(None),
    current_user: User = Depends(get_current_user),
):
    q: dict = {"company_id": company_id} if company_id else {}
    if original_entry_id:
        q["original_entry_id"] = original_entry_id
    return await db.adjustment_note_overrides.find(q, {"_id": 0}).sort("raised_at", -1).to_list(2000)


@router.get("/locked-entries")
async def list_locked_entries(company_id: str = Query(""), current_user: User = Depends(get_current_user)):
    """System-generated entries that cannot be edited/deleted directly —
    useful for the UI to grey out the edit/delete controls."""
    entries = await db.journal_entries.find(
        {**({"company_id": company_id} if company_id else {}), "source": {"$in": list(LOCKED_SOURCES)}}, {"_id": 0}
    ).sort("entry_date", -1).to_list(2000)
    return entries


async def is_dangling_reversal(entry: dict) -> bool:
    """A reversal entry whose original entry no longer exists.

    A reversal only makes sense next to the entry it cancels. When the original is
    gone (for example removed by an old hard-delete) the reversal alone leaves a
    one-sided credit in the books - negative sales, GST and receivables - with no
    document behind it. It is safe to remove (period lock and audit still apply).
    """
    if not entry or entry.get("source") != "reversal" or not entry.get("source_id"):
        return False
    return await db.journal_entries.find_one({"id": entry["source_id"]}, {"_id": 0, "id": 1}) is None


# Source document collection for each system-generated journal source.
_SOURCE_COLLECTIONS = {
    "sale": "invoices",
    "payment": "payments",
    "purchase": "purchase_invoices",
    "purchase_payment": "purchase_payments",
}


def _unscoped(collection_name: str):
    """The tenant-routed collection without the single active-company filter.

    Used only to check whether a document with a given id exists anywhere in
    this customer's books (any of their legal companies), so an entry is never
    called orphaned just because its document sits under another company.
    """
    coll = db[collection_name]
    return getattr(coll, "_collection", coll)


async def orphaned_auto_payment(entry: dict) -> Optional[dict]:
    """The automatic receipt behind a payment entry whose invoice no longer exists."""
    if not entry or entry.get("source") != "payment" or not entry.get("source_id"):
        return None
    pay = await _unscoped("payments").find_one({"id": entry["source_id"]}, {"_id": 0})
    if not pay or not pay.get("auto_generated") or not pay.get("invoice_id"):
        return None
    if await _unscoped("invoices").find_one({"id": pay["invoice_id"]}, {"_id": 0, "id": 1}):
        return None
    return pay


async def is_orphaned_system_entry(entry: dict) -> bool:
    """A system-generated entry whose source document is gone.

    Such an entry is left over from a document that was deleted (or an
    automatic receipt whose invoice was deleted). Keeping it leaves sales,
    receipts or receivables in the books with nothing behind them, so it may be
    removed; period locks, adjustment history and the audit trail still apply.
    """
    if not entry:
        return False
    collection = _SOURCE_COLLECTIONS.get(str(entry.get("source") or ""))
    source_id = entry.get("source_id")
    if not collection or not source_id:
        return False
    if not await _unscoped(collection).find_one({"id": source_id}, {"_id": 0, "id": 1}):
        return True
    return await orphaned_auto_payment(entry) is not None


async def remove_orphaned_auto_payment(entry: dict) -> None:
    """After its entry is deleted, drop the automatic receipt whose invoice is gone."""
    pay = await orphaned_auto_payment(entry)
    if pay:
        await _unscoped("payments").delete_one({"id": pay["id"], "auto_generated": True})


async def guard_deletion(entry_id: str, user: Optional[User] = None) -> None:
    """Call this before any hard-delete of a journal entry — raises if deletion
    would erase ledger history.

    The rules apply to EVERY role, admins included (they used to be exempt, which
    let an admin silently erase locked or AI-posted history through the bulk
    endpoints even though the single-entry endpoint refused the same request):

    * entries with adjustment-note history are part of the permanent audit trail;
    * system-generated entries (anything whose source is not "manual") belong to
      a source document — fix the document or raise an Adjustment Note instead;
    * an entry dated inside a locked accounting period can never be removed.
    """
    entry = await db.journal_entries.find_one({"id": entry_id}, {"_id": 0})
    if not entry:
        return
    if entry.get("has_adjustment_history"):
        raise HTTPException(
            400,
            "This entry has adjustment-note history and is part of the permanent audit trail — "
            "it cannot be deleted. Raise a further Adjustment Note Override instead.",
        )
    if (
        entry.get("source") != "manual"
        and not await is_dangling_reversal(entry)
        and not await is_orphaned_system_entry(entry)
    ):
        raise HTTPException(
            400,
            f"This entry was system-generated (source='{entry.get('source')}') and is locked. "
            "Correct the source document or use an Adjustment Note Override instead of deleting it.",
        )
    await assert_period_open(entry.get("company_id"), entry.get("entry_date"), "delete this journal entry")


async def reverse_journal_entry(entry_id: str, reason: str, reversed_by: str) -> dict:
    """Create one immutable reversing journal for an existing entry.
    
    The original entry and its lines are never deleted. Reversal is idempotent
    on the original entry id and is itself posted through the same accounting
    boundary, so financial-period locks and account validation remain enforced.
    """
    original = await db.journal_entries.find_one({"id": entry_id}, {"_id": 0})
    if not original:
        raise HTTPException(404, "Journal entry not found.")

    existing_reversal = await db.journal_entries.find_one(
        {"source": "reversal", "source_id": entry_id}, {"_id": 0}
    )
    if existing_reversal:
        return existing_reversal

    lines = await db.journal_lines.find(
        {"entry_id": entry_id}, {"_id": 0}
    ).to_list(1000)
    if not lines:
        raise HTTPException(400, "Journal entry has no lines and cannot be reversed.")

    reversed_lines = [
        {
            "account_id": line["account_id"],
            "account_name": line.get("account_name", ""),
            "debit": float(line.get("credit") or 0),
            "credit": float(line.get("debit") or 0),
            "memo": f"Reversal: {reason.strip()}",
        }
        for line in lines
    ]

    from backend import accounting_core as ac
    reversal = await ac.post_journal_entry(
        company_id=original.get("company_id") or "",
        entry_date=original.get("entry_date") or date.today().isoformat(),
        narration=f"Reversal of {original.get('id')} — {reason.strip()}",
        lines=reversed_lines,
        source="reversal",
        source_id=entry_id,
        created_by=reversed_by,
    )
    now = datetime.now(timezone.utc).isoformat()
    await db.journal_entries.update_one(
        {"id": entry_id},
        {"$set": {
            "reversed": True,
            "reversal_entry_id": reversal.get("id"),
            "reversed_at": now,
            "reversed_by": reversed_by,
            "reversal_reason": reason.strip(),
        }},
    )
    return reversal


async def create_accounting_integrity_indexes():
    await db.adjustment_note_overrides.create_index("original_entry_id")
    await db.adjustment_note_overrides.create_index("company_id")
    # Non-unique index: legacy duplicate source records may exist, so a unique
    # migration must not be forced during application startup. The posting
    # boundary below still performs deterministic idempotency checks.
    await db.journal_entries.create_index([("company_id", 1), ("source", 1), ("source_id", 1)])
    await db.journal_lines.create_index([("company_id", 1), ("entry_id", 1)])
    # Voucher numbering: one counter per (company, financial year, type), one number per source document.
    await db.voucher_counters.create_index([("company_id", 1), ("fy", 1), ("kind", 1)], unique=True)
    await db.voucher_numbers.create_index([("company_id", 1), ("source", 1), ("source_id", 1)], unique=True)


# ── Harden the actual ledger boundary ───────────────────────────────────────
# accounting_core.py is intentionally kept as the single reporting/route
# module. This guard is installed here because this module is imported after
# accounting_core by server.py. All runtime calls through accounting_core's
# global `post_journal_entry` and `try_auto_post` then pass through this
# deterministic boundary without duplicating the 80KB reporting module.
_original_try_auto_post = ac.try_auto_post


_TXN_UNSUPPORTED = False


def _is_txn_unsupported(exc: Exception) -> bool:
    text = str(exc)
    return (getattr(exc, "code", None) == 20 or "IllegalOperation" in text
            or "Transaction numbers are only allowed on a replica set member or mongos" in text
            or "does not support transactions" in text.lower())


async def _safe_post_journal_entry(
    company_id: str, entry_date: str, narration: str, lines: List[dict],
    source: str, source_id: Optional[str], created_by: str,
) -> dict:
    """Production posting boundary: validate, scope, idempotently post.

    This deliberately does not call the legacy implementation because that
    implementation inserts the header before the lines and uses binary floats.
    The guarded implementation writes the complete balanced journal itself and
    uses a Mongo transaction where the deployment supports transactions.
    """
    if company_id is None:
        raise ValueError("company_id is required for every ledger posting.")
    company_id = str(company_id).strip()
    if not company_id:
        # Empty company_id is a supported legacy/default book in this system,
        # so preserve it rather than inventing a company. Tenant-scoped account
        # validation below still prevents cross-company account leakage.
        company_id = ""

    try:
        parsed_date = parse_accounting_date(entry_date)
        if str(entry_date).strip() != parsed_date.isoformat():
            raise AccountingControlError("Accounting date must be exactly YYYY-MM-DD.")
        normalized_source, normalized_source_id = ensure_source_key(source, source_id)
        total_debit, total_credit = validate_balanced_lines(lines, tolerance=Decimal("0.00"))
    except AccountingControlError as exc:
        raise ValueError(str(exc)) from exc

    # The posting boundary must prove the period is open before any write.
    try:
        from backend.accounting_ai.financial_validator import FinancialValidator
        period_ok, period_message = await FinancialValidator.check_period_lock(company_id, parsed_date.isoformat())
    except Exception as exc:
        logger.exception("Period-lock verification failed for company=%s", company_id)
        raise ValueError(f"Unable to verify accounting period lock; posting blocked ({type(exc).__name__}).") from exc
    if not period_ok:
        raise ValueError(period_message)

    # Idempotency: a source document may be retried by the AI pipeline, web
    # request, queue worker, or reconciliation job. Return the already-posted
    # complete entry instead of creating a second journal.
    if normalized_source_id:
        existing = await db.journal_entries.find_one(
            {
                "company_id": company_id,
                "source": normalized_source,
                "source_id": normalized_source_id,
                "reversed": {"$ne": True},
                "superseded_at": {"$exists": False},
            },
            {"_id": 0},
        )
        if existing:
            existing_line_count = await db.journal_lines.count_documents({"entry_id": existing.get("id")})
            if existing_line_count == 0:
                raise ValueError(
                    f"An incomplete journal entry already exists for {normalized_source}:{normalized_source_id}; "
                    "posting is blocked until the incomplete record is repaired."
                )
            return existing

    # Account validation is tenant-scoped and fail-closed. A line may never
    # point at another company's ledger or at a disabled/group account.
    account_ids = [str(line.get("account_id") or "") for line in lines]
    accounts = await db.chart_of_accounts.find(
        {"company_id": company_id, "id": {"$in": list(set(account_ids))}},
        {"_id": 0, "id": 1, "name": 1, "is_active": 1, "is_group": 1, "is_postable": 1, "code": 1, "type": 1, "sub_type": 1},
    ).to_list(max(1, len(set(account_ids))))
    by_id = {account.get("id"): account for account in accounts}
    for account_id in account_ids:
        account = by_id.get(account_id)
        if not account:
            raise ValueError(f"Account {account_id} does not belong to company {company_id}.")
        if account.get("is_active") is False:
            raise ValueError(f"Account {account_id} is inactive and cannot receive postings.")
        if account.get("is_group") is True or account.get("is_postable") is False:
            raise ValueError(f"Account {account_id} is a non-postable/group account.")

    # Tally-style voucher type and number. Never allowed to block a posting: an entry without a number is still a
    # valid entry, and POST /accounting-books/vouchers/backfill numbers any that were missed.
    voucher_type, voucher_no = "", ""
    try:
        from backend.account_classification import classify_account, H_CASH
        from backend.voucher_numbering import stamp_voucher
        legs = []
        for l in lines:
            acct = by_id[str(l.get("account_id") or "")]
            is_cash = acct.get("type") == "asset" and classify_account(acct).get("schedule3_head") == H_CASH
            legs.append((float(l.get("debit") or 0), float(l.get("credit") or 0), is_cash))
        voucher_type, voucher_no = await stamp_voucher(db, company_id, normalized_source, normalized_source_id, parsed_date, legs)
    except Exception:
        logger.warning("Voucher numbering skipped for %s:%s", normalized_source, normalized_source_id, exc_info=True)

    now = datetime.now(timezone.utc).isoformat()
    entry_id = str(uuid.uuid4())
    entry_doc = {
        "id": entry_id,
        "company_id": company_id,
        "entry_date": parsed_date.isoformat(),
        "narration": str(narration or "").strip(),
        "source": normalized_source,
        "source_id": normalized_source_id,
        "voucher_type": voucher_type,
        "voucher_no": voucher_no,
        "total_debit": float(total_debit),
        "total_credit": float(total_credit),
        "created_by": str(created_by or "system"),
        "created_at": now,
    }
    line_docs = [
        {
            "id": str(uuid.uuid4()),
            "entry_id": entry_id,
            "company_id": company_id,
            "entry_date": parsed_date.isoformat(),
            "account_id": line["account_id"],
            "account_name": by_id[line["account_id"]].get("name", ""),
            "debit": float(line.get("debit") or 0),
            "credit": float(line.get("credit") or 0),
            "memo": str(line.get("memo") or ""),
            "created_at": now,
        }
        for line in lines
    ]

    async def _write(session=None):
        kwargs = {"session": session} if session is not None else {}
        await db.journal_entries.insert_one(dict(entry_doc), **kwargs)
        await db.journal_lines.insert_many(line_docs, **kwargs)

    # Prefer Mongo transactions. If the deployment is a standalone Mongo
    # server without transaction support, use a compensating rollback so a
    # failed line insert never leaves a header-only journal entry behind.
    # `db` is a TenantAwareDatabase: db.client resolves to a collection proxy,
    # not the underlying Motor client. Use the raw client for sessions/transactions.
    transaction_client = mongo_client
    transaction_written = False
    global _TXN_UNSUPPORTED
    if transaction_client is not None and hasattr(transaction_client, "start_session") and not _TXN_UNSUPPORTED:
        try:
            session = await transaction_client.start_session()
            try:
                async with session.start_transaction():
                    await _write(session=session)
                    transaction_written = True
            finally:
                await session.end_session()
        except Exception as exc:
            if transaction_written:
                raise
            # Unsupported transactions fall through to the safe compensating
            # write below. Other failures are also cleaned up before raising.
            if _is_txn_unsupported(exc):
                # A standalone MongoDB (not a replica set) can never run transactions: remember it
                # for this process so every later posting goes straight to the rollback-safe write.
                _TXN_UNSUPPORTED = True
                logger.warning("MongoDB transactions are not available on this server (standalone, not a replica set); "
                               "journal postings use the rollback-safe write from now on.")
            else:
                logger.warning("Mongo transaction unavailable/failed; using rollback-safe journal write: %s", exc)
            try:
                await db.journal_entries.delete_one({"id": entry_id, "company_id": company_id})
                await db.journal_lines.delete_many({"entry_id": entry_id, "company_id": company_id})
            except Exception:
                logger.exception("Failed to clean up failed journal transaction for entry=%s", entry_id)
                raise ValueError("Journal posting failed and automatic cleanup could not be verified.") from exc
            # Continue to fallback only for transaction capability failures.
            # A second write can safely retry because no journal exists now.

    if not transaction_written:
        try:
            await _write()
        except Exception as exc:
            try:
                await db.journal_entries.delete_one({"id": entry_id, "company_id": company_id})
                await db.journal_lines.delete_many({"entry_id": entry_id, "company_id": company_id})
            except Exception:
                logger.exception("Failed journal rollback for entry=%s", entry_id)
                raise ValueError("Journal posting failed and automatic cleanup could not be verified.") from exc
            raise ValueError(f"Journal posting failed: {type(exc).__name__}.") from exc

    entry_doc["lines"] = line_docs
    return entry_doc


async def _safe_try_auto_post(company_id: str, entry_date: str, narration: str, lines: List[dict],
                              source: str, source_id: Optional[str], created_by: str) -> Optional[dict]:
    """Do not silently discard accounting failures.

    Existing purchase/sale/bank callers historically expect this helper to
    return None rather than raise. Preserve that API contract but persist a
    structured failure so the Accounting/Approval workflow can surface and
    resolve the exception instead of creating an invisible unposted document.
    """
    try:
        return await _safe_post_journal_entry(company_id, entry_date, narration, lines, source, source_id, created_by)
    except Exception as exc:
        failure = {
            "id": str(uuid.uuid4()),
            "company_id": str(company_id or ""),
            "entry_date": str(entry_date or ""),
            "source": str(source or ""),
            "source_id": str(source_id) if source_id is not None else None,
            "narration": str(narration or ""),
            "error_type": type(exc).__name__,
            "error": str(exc),
            "status": "POSTING_FAILED",
            "created_by": str(created_by or "system"),
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        try:
            await db.accounting_posting_failures.update_one(
                {"company_id": failure["company_id"], "source": failure["source"], "source_id": failure["source_id"]},
                {"$set": failure},
                upsert=True,
            )
        except Exception:
            logger.exception("Unable to persist accounting posting failure: %s", failure)
        logger.error(
            "Accounting posting failed: company=%s source=%s source_id=%s error=%s",
            company_id, source, source_id, exc,
        )
        return None


# Install the boundary after accounting_core has been imported by this module.
# Any runtime call through accounting_core's globals now reaches the hardened
# validator/poster above.
ac.post_journal_entry = _safe_post_journal_entry
ac.try_auto_post = _safe_try_auto_post
