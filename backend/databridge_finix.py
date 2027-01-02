"""
databridge_finix.py - post Databridge vouchers into a company's Finix books, and take them out again.

Posting goes through Finix's own guarded poster (period lock, balance check, voucher numbering, audit), never around it.
One export is one batch: either every voucher in it is posted, or none are (a failure removes what was posted so far).
Undo removes a batch's entries, but only when the books are not locked over them and nobody has corrected them.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

from fastapi import HTTPException

from backend.databridge_common import db, norm, now_iso, uid
from backend.databridge_tally import flat_lines, iso_date, r2

# Tally's usual ledger names -> the default account code every Finix company already has.
ALIAS_CODES = {
    "purchases": "5000", "purchase": "5000", "purchaseaccount": "5000", "purchaseaccounts": "5000",
    "sales": "4000", "salesaccount": "4000", "salesaccounts": "4000",
    "inputcgst": "1210", "inputsgst": "1220", "inputigst": "1230", "inputcess": "1240",
    "outputcgst": "2110", "outputsgst": "2120", "outputigst": "2130", "outputcess": "2140",
    "roundoff": "5900", "roundingoff": "5900", "tdspayable": "2200", "tds": "2200",
    "discountreceived": "4130", "discountallowed": "5340", "freightinward": "5040", "freightoutward": "5500",
    "bankcharges": "5400", "bankcharge": "5400", "cashinhand": "1000", "cash": "1000",
    "suspense": "2300", "suspenseaccount": "2300",
}

GROUP_TYPES: Dict[str, Tuple[str, str]] = {
    "Purchase Accounts": ("expense", "cost_of_service"), "Direct Expenses": ("expense", "direct_expense"),
    "Indirect Expenses": ("expense", "operating_expense"), "Sales Accounts": ("income", "operating_income"),
    "Direct Incomes": ("income", "operating_income"), "Indirect Incomes": ("income", "other_income"),
    "Duties & Taxes": ("liability", "current_liability"), "Current Liabilities": ("liability", "current_liability"),
    "Provisions": ("liability", "current_liability"), "Loans (Liability)": ("liability", "long_term_liability"),
    "Bank Accounts": ("asset", "current_asset"), "Cash-in-hand": ("asset", "current_asset"),
    "Current Assets": ("asset", "current_asset"), "Loans & Advances (Asset)": ("asset", "current_asset"),
    "Deposits (Asset)": ("asset", "current_asset"), "Fixed Assets": ("asset", "fixed_asset"),
    "Stock-in-hand": ("asset", "inventory"), "Investments": ("asset", "investment"),
    "Capital Account": ("equity", "equity"), "Reserves & Surplus": ("equity", "equity"),
    "Suspense A/c": ("liability", "current_liability"),
}

SOURCE_FOR = {"Purchase": "databridge_purchase", "Sales": "databridge_sales",
              "Debit Note": "databridge_debit_note", "Credit Note": "databridge_credit_note"}


def _source(v: Dict[str, Any]) -> str:
    return SOURCE_FOR.get(v["vtype"], "databridge_bank")


def _base_name(name: str) -> str:
    """'Input CGST 9%' -> 'Input CGST' so rate-wise Tally ledgers still find their default account."""
    return re.sub(r"\s*\d+(\.\d+)?\s*%\s*$", "", name or "")


async def plan_accounts(company_id: str, vouchers: List[Dict[str, Any]], create_missing: bool) -> Dict[str, Any]:
    """Work out, before anything is written, which Finix account each ledger name lands on.

    Returns {"resolved": {key: {...}}, "to_create": [...], "party_ledgers": [...], "problems": [...]}."""
    from backend.accounting_core import ensure_default_chart_of_accounts
    await ensure_default_chart_of_accounts(company_id, "databridge")
    coa = await db.chart_of_accounts.find({"company_id": company_id}, {"_id": 0}).to_list(20000)
    by_name = {norm(a.get("name")): a for a in coa if a.get("is_active") is not False}
    by_code = {str(a.get("code")): a for a in coa if a.get("is_active") is not False}

    resolved: Dict[str, Dict[str, Any]] = {}
    to_create: List[Dict[str, Any]] = []
    parties: List[Dict[str, Any]] = []
    problems: List[str] = []
    for v in vouchers:
        for e in flat_lines(v):
            name = (e.get("ledger") or "").strip()
            key = norm(name)
            if not key or key in resolved:
                continue
            group = e.get("group") or ""
            is_party = group in ("Sundry Creditors", "Sundry Debtors") or e.get("role") == "party"
            if is_party:
                if group == "Sundry Debtors":
                    ptype = "customer"
                elif group == "Sundry Creditors":
                    ptype = "vendor"
                else:
                    ptype = "customer" if v["vtype"] in ("Sales", "Receipt") else "vendor"
                resolved[key] = {"name": name, "action": "party", "party_type": ptype, "gstin": v.get("party_gstin") or ""}
                parties.append({"name": name, "party_type": ptype})
                continue
            acct = by_name.get(key) or by_name.get(norm(_base_name(name)))
            if not acct:
                code = ALIAS_CODES.get(norm(_base_name(name)))
                acct = by_code.get(code) if code else None
            if acct:
                resolved[key] = {"name": name, "action": "existing", "account_id": acct["id"], "account_name": acct["name"]}
                continue
            typ, sub = GROUP_TYPES.get(group, ("expense", "operating_expense"))
            if create_missing:
                resolved[key] = {"name": name, "action": "create", "type": typ, "sub_type": sub, "group": group}
                to_create.append({"name": name, "type": typ, "sub_type": sub, "group": group})
            else:
                resolved[key] = {"name": name, "action": "missing"}
                problems.append(f"'{name}' is not in this company's books. Tick 'Also create missing ledgers' or pick an existing ledger.")
    return {"resolved": resolved, "to_create": to_create, "party_ledgers": parties, "problems": problems}


async def _create_account(company_id: str, spec: Dict[str, Any], user_id: str) -> str:
    from backend.account_classification import classify_account
    doc = {
        "id": uid(), "company_id": company_id, "code": f"DB-{uid()[:8]}", "name": spec["name"], "type": spec["type"],
        "sub_type": spec["sub_type"], "is_system": False, "is_active": True, "created_by": user_id,
        "created_at": now_iso(), "created_via": "databridge",
    }
    doc.update(classify_account(doc))
    await db.chart_of_accounts.insert_one(dict(doc))
    return doc["id"]


def journal_lines(v: Dict[str, Any], accounts: Dict[str, Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Finix journal lines for a voucher. accounts: normalised ledger name -> {account_id, account_name}."""
    lines: List[Dict[str, Any]] = []
    for e in flat_lines(v):
        a = accounts[norm(e["ledger"])]
        amt = r2(e["amount"])
        if abs(amt) < 0.005:
            continue
        lines.append({"account_id": a["account_id"], "account_name": a["account_name"],
                      "debit": -amt if amt < 0 else 0.0, "credit": amt if amt > 0 else 0.0,
                      "memo": (v.get("reference") or v.get("number") or "")[:120]})
    return lines


async def post_vouchers(company_id: str, vouchers: List[Dict[str, Any]], plan: Dict[str, Any], batch_id: str,
                        user: Any) -> Tuple[List[str], List[str]]:
    """Post every voucher or none. Returns (journal entry ids, ids of accounts created for this batch)."""
    from backend import accounting_core as ac
    from backend.accounting_lock import audit_ledger_event
    from backend.party_ledgers import get_or_create_party_account

    user_id = str(getattr(user, "id", "") or "databridge")
    accounts: Dict[str, Dict[str, Any]] = {}
    created_ids: List[str] = []
    for key, r in plan["resolved"].items():
        if r["action"] == "existing":
            accounts[key] = {"account_id": r["account_id"], "account_name": r["account_name"]}
        elif r["action"] == "create":
            aid = await _create_account(company_id, r, user_id)
            created_ids.append(aid)
            accounts[key] = {"account_id": aid, "account_name": r["name"]}
        elif r["action"] == "party":
            p = await get_or_create_party_account(company_id, r["party_type"], r["name"], gstin=r.get("gstin") or None,
                                                  created_by=user_id)
            if not p:
                raise HTTPException(400, f"Could not create the ledger for {r['name']}.")
            accounts[key] = {"account_id": p["account_id"], "account_name": p["account_name"]}
        else:
            raise HTTPException(400, f"'{r['name']}' is not in this company's books.")

    entry_ids: List[str] = []
    try:
        for v in vouchers:
            lines = journal_lines(v, accounts)
            entry = await ac.post_journal_entry(
                company_id, v["date"][:10], v.get("narration") or f"{v['vtype']} - {v.get('party', '')}", lines,
                _source(v), f"{batch_id}:{v.get('source_id') or uid()}", user_id)
            if entry and entry.get("id"):
                entry_ids.append(entry["id"])
    except Exception as exc:                                        # all or nothing
        await _remove_entries(entry_ids)
        if created_ids:
            await db.chart_of_accounts.delete_many({"id": {"$in": created_ids}, "created_via": "databridge"})
        msg = str(exc.detail) if isinstance(exc, HTTPException) else str(exc)
        raise HTTPException(400, f"Nothing was posted. {msg}") from exc
    await audit_ledger_event(company_id, "databridge_post", user,
                             {"batch_id": batch_id, "vouchers": len(entry_ids), "created_ledgers": len(created_ids)}, batch_id)
    return entry_ids, created_ids


async def _remove_entries(entry_ids: List[str]) -> None:
    if not entry_ids:
        return
    await db.journal_lines.delete_many({"entry_id": {"$in": entry_ids}})
    await db.journal_entries.delete_many({"id": {"$in": entry_ids}})


async def undo_check(batch: Dict[str, Any]) -> Optional[str]:
    """Why this batch cannot be undone (None = it can)."""
    return (await undo_checks([batch]))[0]


async def undo_checks(batches: list) -> list:
    """undo_check for a page of batches, reading their entries and each company's book lock only once."""
    from backend.accounting_lock import active_lock_through, _coerce_date
    wanted = list({i for b in batches for i in (b.get("entry_ids") or [])})
    found: Dict[str, list] = {}
    if wanted:
        async for e in db.journal_entries.find(
            {"id": {"$in": wanted}}, {"_id": 0, "id": 1, "has_adjustment_history": 1, "reversed": 1, "entry_date": 1}
        ):
            found.setdefault(e["id"], []).append(e)
    locks: Dict[Any, Any] = {}

    async def why(batch):
        ids = batch.get("entry_ids") or []
        if not ids:
            return "This batch has nothing posted in Finix."
        entries = [e for i in set(ids) for e in found.get(i, [])]
        if len(entries) < len(ids):
            return "Some of these entries were already removed in Finix."
        if any(e.get("has_adjustment_history") for e in entries):
            return "Some entries were corrected through an Adjustment Note, so they are part of the permanent audit trail."
        if any(e.get("reversed") for e in entries):
            return "Some entries were already reversed in Finix."
        company = batch.get("finix_company_id")
        if company not in locks:
            locks[company] = await active_lock_through(company)
        locked = locks[company]
        if locked is not None:
            for e in entries:
                d = _coerce_date(e.get("entry_date"))
                if d is not None and d <= locked:
                    return f"Books are locked through {locked.strftime('%d-%m-%Y')}, and this batch has entries on or before that date."
        return None

    return [await why(b) for b in batches]


async def undo_batch(batch: Dict[str, Any], user: Any) -> int:
    from backend.accounting_lock import audit_ledger_event
    why = await undo_check(batch)
    if why:
        raise HTTPException(400, why)
    ids = batch["entry_ids"]
    await _remove_entries(ids)
    await db.voucher_numbers.delete_many({"company_id": batch.get("finix_company_id"),
                                          "source_id": {"$regex": f"^{re.escape(batch['id'])}:"}})
    if batch.get("created_account_ids"):
        used = await db.journal_lines.count_documents({"account_id": {"$in": batch["created_account_ids"]}})
        if not used:
            await db.chart_of_accounts.delete_many({"id": {"$in": batch["created_account_ids"]}, "created_via": "databridge"})
    await audit_ledger_event(batch.get("finix_company_id"), "databridge_undo", user,
                             {"batch_id": batch["id"], "vouchers": len(ids)}, batch["id"])
    return len(ids)
