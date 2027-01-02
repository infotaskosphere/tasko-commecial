"""
databridge_bank.py - bank statements to Payment / Receipt / Contra vouchers.

A statement is read with the same free readers the Bank Accounts page uses (CSV, Excel, text PDFs, scans through local
OCR). The paid-API style AI reader is used only if the person ticks the per-upload switch. Hundreds of lines are normal:
lines are grouped by party, so choosing one ledger settles every line of that party, and the choice can be remembered.
"""
from __future__ import annotations

import asyncio
import hashlib
import re
from collections import OrderedDict
from typing import Any, Dict, List, Optional, Tuple

from bson import Binary
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field

from backend import databridge_tally as dt
from backend.databridge_common import check_fy, db, get_client, get_settings, norm, now_iso, require_use, rule_for, save_rule, uid
from backend.dependencies import get_current_user
from backend.models import User
from backend.request_speed import aside
from backend.upload_limits import read_upload

router = APIRouter(prefix="/databridge/bank", tags=["Databridge"])

MAX_FILE_BYTES = 15 * 1024 * 1024
READ_TIMEOUT_S = 150
MAX_LINES = 20000

# (ledger, Tally group) suggested for each narration category the Bank Accounts page already recognises.
CATEGORY_LEDGER: Dict[str, Tuple[str, str]] = {
    "advertising": ("Advertisement Expenses", "Indirect Expenses"), "loan_emi": ("Loan EMI", "Loans (Liability)"),
    "insurance": ("Insurance Expenses", "Indirect Expenses"), "telecom": ("Telephone Expenses", "Indirect Expenses"),
    "software": ("Software Expenses", "Indirect Expenses"), "utilities": ("Electricity Expenses", "Indirect Expenses"),
    "govt_fees": ("Government Fees and Taxes", "Indirect Expenses"), "fuel_travel": ("Travelling Expenses", "Indirect Expenses"),
    "food": ("Staff Welfare Expenses", "Indirect Expenses"), "salary": ("Salary", "Indirect Expenses"),
    "rent": ("Rent", "Indirect Expenses"), "cash_withdrawal": ("Cash", "Cash-in-hand"), "cash_deposit": ("Cash", "Cash-in-hand"),
    "professional": ("Professional Fees", "Indirect Expenses"), "courier": ("Postage and Courier", "Indirect Expenses"),
    "freight": ("Freight", "Direct Expenses"), "repairs": ("Repairs and Maintenance", "Indirect Expenses"),
    "stationery": ("Printing and Stationery", "Indirect Expenses"), "membership": ("Membership and Subscription", "Indirect Expenses"),
    "donation": ("Donations", "Indirect Expenses"), "training": ("Training Expenses", "Indirect Expenses"),
    "vehicle": ("Vehicle Running Expenses", "Indirect Expenses"), "gateway_fee": ("Bank Charges", "Indirect Expenses"),
    "property_tax": ("Rates and Taxes", "Indirect Expenses"), "commission": ("Commission and Brokerage", "Indirect Expenses"),
    "dividend": ("Dividend Received", "Indirect Incomes"), "rent_received": ("Rent Received", "Indirect Incomes"),
    "commission_received": ("Commission Received", "Indirect Incomes"), "tax_refund": ("Tax Refund", "Indirect Incomes"),
}
_BANK_CHARGE = re.compile(r"\b(sms\s*(chg|charge)|bank\s*charge|service\s*charge|chrg|charges?\b|annual\s*fee|folio\s*chg|min(imum)?\s*bal|atm\s*(fee|chg)|neft\s*chg|imps\s*chg|gst\s*on\s*(chg|charge))", re.I)
_INTEREST_IN = re.compile(r"\b(int\.?\s*pd|interest\s*(paid|credit)|credit\s*interest|int\s*cr|savings?\s*interest)", re.I)
CASH_GROUPS = ("Bank Accounts", "Cash-in-hand")


def status_of(how: str) -> str:
    return {"rule": "matched", "you": "matched", "bill": "matched", "guess": "guessed"}.get(how or "", "needs")


def guess_for(narration: str, debit: float, credit: float) -> Optional[Dict[str, str]]:
    from backend import bank_narration
    text = narration or ""
    if debit > 0 and _BANK_CHARGE.search(text):
        return {"ledger": "Bank Charges", "group": "Indirect Expenses"}
    if credit > 0 and _INTEREST_IN.search(text):
        return {"ledger": "Interest Received", "group": "Indirect Incomes"}
    cat = bank_narration.suggest_category(text, debit, credit)
    if cat and cat["category"] in CATEGORY_LEDGER:
        led, grp = CATEGORY_LEDGER[cat["category"]]
        return {"ledger": led, "group": grp}
    return None


async def classify(client_id: str, rows: List[Dict[str, Any]]) -> None:
    """Fill party, ledger and how-chosen on each row: the client's own rules first, then free narration guesses."""
    from backend import bank_narration
    rules = {r["key"]: r.get("value") or {} for r in await db.databridge_rules.find({"client_id": client_id, "kind": "bank_ledger"}, {"_id": 0}).to_list(20000)}
    for r in rows:
        parsed = bank_narration.parse_narration(r.get("narration") or "", r.get("reference") or "")
        r["party"] = parsed.get("party") or ""
        r["party_key"] = parsed.get("key") or ""
        r["channel"] = parsed.get("channel") or ""
        hit = rules.get(r["party_key"]) if r["party_key"] else None
        if hit and hit.get("ledger"):
            r.update(ledger=hit["ledger"], group=hit.get("group") or "", vtype=hit.get("vtype") or "", how="rule")
            continue
        g = guess_for(r.get("narration") or "", r["debit"], r["credit"])
        if g:
            r.update(ledger=g["ledger"], group=g["group"], vtype="Contra" if g["group"] in CASH_GROUPS else "", how="guess")
        else:
            r.update(ledger="", group="", vtype="", how="")


async def _read_pdf_local(contents: bytes, filename: str, password: Optional[str]) -> Dict[str, Any]:
    """Free readers only, in the order the Bank Accounts page tries them. No AI."""
    from backend import bank_statement_parser as bsp
    tables, texts = await asyncio.to_thread(bsp.parse_pdf_tables, contents, password)
    if tables and tables["check"].get("ok"):
        return tables
    cands: List[Dict[str, Any]] = [tables] if tables and tables.get("transactions") else []
    for fn, args in ((bsp.parse_pdf_text, (texts,)), (bsp.parse_pdf_words, (contents, password))):
        try:
            res = await asyncio.to_thread(fn, *args)
            res = res[0] if isinstance(res, tuple) else res
        except Exception:                                           # noqa: BLE001
            res = None
        if res and res.get("transactions"):
            if res["check"].get("ok"):
                return res
            cands.append(res)
    if not any((t or "").strip() for t in (texts or [])):
        try:
            ocr = await asyncio.to_thread(bsp.parse_scanned_ocr, contents, password)
        except Exception:                                           # noqa: BLE001
            ocr = None
        if ocr and ocr.get("transactions") and ocr["check"].get("ok"):
            return ocr
    if not cands:
        return bsp.finalize([])
    return min(cands, key=lambda c: (c["check"]["breaks"], -c["check"]["rows"]))


@router.post("/read")
async def read_statement(
    file: UploadFile = File(...), client_id: str = Form(...), fy: str = Form(""), bank_ledger: str = Form(...),
    password: str = Form(""), use_ai: str = Form("false"), current_user: User = Depends(get_current_user),
):
    require_use(current_user)
    await get_client(current_user, client_id)
    fy = check_fy(fy)
    bank_ledger = re.sub(r"\s+", " ", bank_ledger or "").strip()
    if not bank_ledger:
        raise HTTPException(400, "Choose the bank ledger this statement belongs to.")
    contents = await read_upload(file, MAX_FILE_BYTES)
    if len(contents) > MAX_FILE_BYTES:
        raise HTTPException(413, f"This file is larger than {MAX_FILE_BYTES // (1024 * 1024)} MB.")
    filename = file.filename or "statement"
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    from backend import bank_statement_parser as bsp
    from backend.bank_accounts import _read_pdf_statement, _statement_warnings
    try:
        if ext in ("csv", "xlsx", "xls", "xlsm", "txt", "tsv", "htm", "html", "xml"):
            summary = await asyncio.wait_for(asyncio.to_thread(bsp.parse_file, contents, filename), READ_TIMEOUT_S)
        elif ext == "pdf":
            ai = str(use_ai).lower() in ("1", "true", "yes", "on")
            reader = _read_pdf_statement(contents, filename, password or None) if ai else _read_pdf_local(contents, filename, password or None)
            summary = await asyncio.wait_for(reader, READ_TIMEOUT_S)
        else:
            raise HTTPException(415, f"'.{ext}' files cannot be read. Upload a PDF, Excel or CSV statement.")
    except bsp.PasswordRequired as pe:
        raise HTTPException(422, {"code": "pdf_password_required", "message": str(pe) or "This PDF needs its password."})
    except asyncio.TimeoutError:
        raise HTTPException(504, "Reading this statement took too long. Try the Excel or CSV version from your bank.")
    except HTTPException:
        raise
    except Exception as exc:                                        # noqa: BLE001
        raise HTTPException(422, f"This statement could not be read: {exc}") from exc
    txns = summary.get("transactions") or []
    if not txns:
        raise HTTPException(422, "No transactions could be read from this file. Try the Excel or CSV version from your bank.")
    if len(txns) > MAX_LINES:
        raise HTTPException(413, f"This statement has more than {MAX_LINES:,} lines. Split it by period.")

    existing = await db.databridge_bank_lines.find({"client_id": client_id, "bank_ledger": bank_ledger},
                                                   {"_id": 0, "date": 1, "debit": 1, "credit": 1, "reference": 1, "narration": 1}).to_list(200000)

    def dup_key(t: Dict[str, Any]) -> Tuple[Any, ...]:
        ref = str(t.get("reference") or "").strip().lower()
        if ref in ("", "-", ".", "0", "nan", "none", "n/a", "null"):
            ref = ""
        return (str(t.get("date"))[:10], round(float(t.get("debit") or 0), 2), round(float(t.get("credit") or 0), 2),
                ref or re.sub(r"\s+", " ", str(t.get("narration") or t.get("description") or "").strip().lower()))

    seen: Dict[Tuple[Any, ...], int] = {}
    for e in existing:
        seen[dup_key(e)] = seen.get(dup_key(e), 0) + 1
    sid, now = uid(), now_iso()
    lines, dups = [], 0
    for i, t in enumerate(txns):
        row = {"narration": str(t.get("description") or "").strip(), "reference": str(t.get("reference") or "").strip(),
               "date": str(t["date"])[:10], "debit": dt.r2(t.get("debit")), "credit": dt.r2(t.get("credit"))}
        k = dup_key(row)
        if seen.get(k, 0) > 0:
            seen[k] -= 1
            dups += 1
            continue
        bal = t.get("balance_after")
        lines.append({"id": uid(), "client_id": client_id, "statement_id": sid, "bank_ledger": bank_ledger, "fy": fy,
                      "seq": i, **row, "balance": dt.r2(bal) if bal is not None else None, "exported": False, "exports": [],
                      "created_at": now})
    await classify(client_id, lines)
    b = dt.fy_bounds(fy)
    outside = sum(1 for l in lines if b and not (b[0] <= (dt.iso_date(l["date"]) or b[0]) <= b[1]))
    warnings = list(_statement_warnings(summary))
    if outside:
        warnings.append(f"{outside} line(s) are dated outside {fy}. They cannot be exported until you choose the right financial year.")
    if dups:
        warnings.append(f"{dups} line(s) were already in Databridge from an earlier upload and were skipped.")
    chk = summary.get("check") or {}
    stmt = {"id": sid, "client_id": client_id, "fy": fy, "bank_ledger": bank_ledger, "file_name": filename, "count": len(lines),
            "skipped_duplicates": dups, "opening": summary.get("opening_balance"), "closing": summary.get("closing_balance"),
            "stated_closing": summary.get("stated_closing_balance"), "period_from": summary.get("period_from"),
            "period_to": summary.get("period_to"), "total_debit": dt.r2(sum(l["debit"] for l in lines)),
            "total_credit": dt.r2(sum(l["credit"] for l in lines)), "check": chk, "reader": summary.get("reader") or ext,
            "warnings": warnings, "created_by": current_user.id, "created_at": now}
    await db.databridge_statements.insert_one(dict(stmt))
    for i in range(0, len(lines), 1000):
        await db.databridge_bank_lines.insert_many(lines[i:i + 1000])
    await db.databridge_files.insert_one({"id": uid(), "doc_id": sid, "client_id": client_id, "purpose": "statement", "name": filename,
                                          "mime": file.content_type or "", "content": Binary(contents),
                                          "hash": hashlib.sha256(contents).hexdigest(), "created_at": now})
    return {"statement": stmt, "counts": await _counts(sid)}


async def _counts(statement_id: str) -> Dict[str, Any]:
    c = {"total": 0, "needs": 0, "guessed": 0, "matched": 0, "exported": 0, "debit": 0.0, "credit": 0.0}
    for l in await db.databridge_bank_lines.find({"statement_id": statement_id}, {"_id": 0, "how": 1, "exported": 1, "debit": 1, "credit": 1}).to_list(MAX_LINES + 10):
        c["total"] += 1
        c[status_of(l.get("how"))] += 1
        c["exported"] += 1 if l.get("exported") else 0
        c["debit"] = round(c["debit"] + l.get("debit", 0), 2)
        c["credit"] = round(c["credit"] + l.get("credit", 0), 2)
    return c


async def _statement_or_404(user: User, statement_id: str) -> Dict[str, Any]:
    s = await db.databridge_statements.find_one({"id": statement_id}, {"_id": 0})
    if not s:
        raise HTTPException(404, "Statement not found.")
    await get_client(user, s["client_id"])
    return s


@router.get("/statements")
async def statements(client_id: str = Query(...), current_user: User = Depends(get_current_user)):
    require_use(current_user)
    await get_client(current_user, client_id)
    rows = await db.databridge_statements.find({"client_id": client_id}, {"_id": 0}).sort("created_at", -1).to_list(500)
    for r in rows:
        r["counts"] = await _counts(r["id"])
    return {"statements": rows}


@router.get("/statements/{statement_id}")
async def statement(statement_id: str, current_user: User = Depends(get_current_user)):
    require_use(current_user)
    s = await _statement_or_404(current_user, statement_id)
    return {"statement": s, "counts": await _counts(statement_id)}


def _line_query(statement_id: str, status: str = "", q: str = "") -> Dict[str, Any]:
    query: Dict[str, Any] = {"statement_id": statement_id}
    if status == "needs":
        query["how"] = {"$in": ["", None]}
    elif status == "guessed":
        query["how"] = "guess"
    elif status == "matched":
        query["how"] = {"$in": ["rule", "you", "bill"]}
    if q.strip():
        rx = {"$regex": re.escape(q.strip()), "$options": "i"}
        query["$or"] = [{"narration": rx}, {"party": rx}, {"ledger": rx}, {"reference": rx}]
    return query


@router.get("/lines")
async def lines(statement_id: str = Query(...), status: str = Query(""), q: str = Query(""), party_key: str = Query(""),
                page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=200), current_user: User = Depends(get_current_user)):
    require_use(current_user)
    await _statement_or_404(current_user, statement_id)
    query = _line_query(statement_id, status, q)
    if party_key:
        if party_key.startswith("line:"):
            query["id"] = party_key[5:]
        else:
            query["party_key"] = party_key
    total = await db.databridge_bank_lines.count_documents(query)
    rows = await db.databridge_bank_lines.find(query, {"_id": 0}).sort("seq", 1).skip((page - 1) * page_size).limit(page_size).to_list(page_size)
    for r in rows:
        r["status"] = status_of(r.get("how"))
    return {"lines": rows, "total": total, "page": page, "page_size": page_size}


@router.get("/parties")
async def parties(statement_id: str = Query(...), status: str = Query(""), q: str = Query(""), page: int = Query(1, ge=1),
                  page_size: int = Query(50, ge=1, le=200), current_user: User = Depends(get_current_user)):
    """The default view for a long statement: one row per party, most lines first."""
    require_use(current_user)
    await _statement_or_404(current_user, statement_id)
    rows = await db.databridge_bank_lines.find(_line_query(statement_id, status, q), {"_id": 0}).sort("seq", 1).to_list(MAX_LINES + 10)
    groups: "OrderedDict[str, Dict[str, Any]]" = OrderedDict()
    for r in rows:
        key = r.get("party_key") or f"line:{r['id']}"
        g = groups.setdefault(key, {"key": key, "party": r.get("party") or r.get("narration", "")[:60] or "(no name)", "count": 0,
                                    "debit": 0.0, "credit": 0.0, "ledgers": {}, "how": {}, "sample": r.get("narration", "")[:90],
                                    "first_date": r["date"], "last_date": r["date"], "line_ids": [], "stored": bool(r.get("party_key")), "contra": 0,
                                    "split": 0, "billed": 0})
        g["split"] += 1 if r.get("splits") else 0
        g["billed"] += 1 if r.get("bills") else 0
        g["count"] += 1
        if r.get("vtype") == "Contra":
            g["contra"] += 1
        g["debit"] = round(g["debit"] + r["debit"], 2)
        g["credit"] = round(g["credit"] + r["credit"], 2)
        g["last_date"] = r["date"]
        g["ledgers"][r.get("ledger") or ""] = g["ledgers"].get(r.get("ledger") or "", 0) + 1
        g["how"][r.get("how") or ""] = g["how"].get(r.get("how") or "", 0) + 1
        if len(g["line_ids"]) < 500:
            g["line_ids"].append(r["id"])
    out = []
    for g in groups.values():
        ledgers = g.pop("ledgers")
        how = g.pop("how")
        top = max(ledgers, key=ledgers.get)
        g["ledger"] = top if len(ledgers) == 1 else ""
        g["mixed"] = len(ledgers) > 1
        g["vtype"] = "Contra" if g.pop("contra") == g["count"] else ""
        g["how"] = next(iter(how)) if len(how) == 1 else "mixed"
        g["status"] = status_of(g["how"]) if g["how"] != "mixed" else "needs"
        out.append(g)
    out.sort(key=lambda g: (-g["count"], g["party"].lower()))
    start = (page - 1) * page_size
    return {"parties": out[start:start + page_size], "total": len(out), "page": page, "page_size": page_size, "lines": len(rows)}


@router.get("/statements/{statement_id}/excel")
async def statement_excel(statement_id: str, current_user: User = Depends(get_current_user)):
    """The statement with its ledgers as an Excel file. Nothing is marked as exported."""
    require_use(current_user)
    s = await _statement_or_404(current_user, statement_id)
    client = (await get_client(current_user, s["client_id"])).get("company_name") or "Client"
    rows = await db.databridge_bank_lines.find({"statement_id": statement_id}, {"_id": 0}).sort("seq", 1).to_list(MAX_LINES + 10)
    vouchers, _left = await bank_vouchers_for(statement_id, "", include_exported=True)
    from backend.databridge import safe_name
    from backend.databridge_report import build_bank_excel
    data = await aside(build_bank_excel, rows, s, client, vouchers)
    return Response(data, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="{safe_name(client)} {s.get("fy") or ""} bank entries.xlsx"'})


class AssignBody(BaseModel):
    statement_id: str
    ledger: str
    group: str = ""
    line_ids: List[str] = Field(default_factory=list)
    party_keys: List[str] = Field(default_factory=list)
    all_matching: bool = False
    status: str = ""
    q: str = ""
    remember: bool = True


@router.post("/assign")
async def assign(body: AssignBody, current_user: User = Depends(get_current_user)):
    """Choose a ledger for lines, for whole parties, or for everything the current filter shows."""
    require_use(current_user)
    s = await _statement_or_404(current_user, body.statement_id)
    ledger = re.sub(r"\s+", " ", body.ledger or "").strip()
    if not ledger:
        raise HTTPException(400, "Choose a ledger.")
    group = body.group.strip()
    query = _line_query(body.statement_id, body.status, body.q) if body.all_matching else {"statement_id": body.statement_id}
    if not body.all_matching:
        ors: List[Dict[str, Any]] = []
        if body.line_ids:
            ors.append({"id": {"$in": body.line_ids}})
        if body.party_keys:
            ors.append({"party_key": {"$in": [k for k in body.party_keys if not k.startswith("line:")]}})
            lone = [k[5:] for k in body.party_keys if k.startswith("line:")]
            if lone:
                ors.append({"id": {"$in": lone}})
        if not ors:
            raise HTTPException(400, "Choose at least one line or party.")
        query["$or"] = ors
    query["exported"] = {"$ne": True}
    affected = await db.databridge_bank_lines.find(query, {"_id": 0, "id": 1, "party_key": 1}).to_list(MAX_LINES + 10)
    if not affected:
        return {"updated": 0, "remembered": 0}
    contra = group in CASH_GROUPS
    ids = {"id": {"$in": [a["id"] for a in affected]}}
    await db.databridge_bank_lines.update_many({**ids, "ledger": {"$ne": ledger}}, {"$set": {"bills": []}})       # those bills were another party's
    await db.databridge_bank_lines.update_many(ids, {"$set": {"ledger": ledger, "group": group, "vtype": "Contra" if contra else "", "how": "you", "splits": []}})
    remembered = 0
    if body.remember:
        for key in {a.get("party_key") for a in affected if a.get("party_key")}:
            await save_rule(s["client_id"], "bank_ledger", key, {"ledger": ledger, "group": group, "vtype": "Contra" if contra else ""},
                            current_user.id, label=key.split(":", 1)[-1])
            remembered += 1
    return {"updated": len(affected), "remembered": remembered, "counts": await _counts(body.statement_id)}


class LinePatch(BaseModel):
    ledger: Optional[str] = None
    group: Optional[str] = None
    narration: Optional[str] = None
    vtype: Optional[str] = None
    remember: bool = False


@router.patch("/lines/{line_id}")
async def patch_line(line_id: str, body: LinePatch, current_user: User = Depends(get_current_user)):
    require_use(current_user)
    ln = await db.databridge_bank_lines.find_one({"id": line_id}, {"_id": 0})
    if not ln:
        raise HTTPException(404, "Line not found.")
    await get_client(current_user, ln["client_id"])
    if ln.get("exported"):
        raise HTTPException(409, "This line was already exported. Re-open its batch under Export history first.")
    sets: Dict[str, Any] = {}
    if body.ledger is not None:
        sets.update(ledger=body.ledger.strip(), how="you" if body.ledger.strip() else "", splits=[])
        if norm(body.ledger) != norm(ln.get("ledger")):
            sets["bills"] = []
        if body.group is not None:
            sets["group"] = body.group.strip()
            sets["vtype"] = "Contra" if body.group.strip() in CASH_GROUPS else ""
    if body.narration is not None:
        sets["narration"] = body.narration.strip()[:500]
    if body.vtype in ("Payment", "Receipt", "Contra", ""):
        if body.vtype is not None:
            sets["vtype"] = body.vtype
    if sets:
        await db.databridge_bank_lines.update_one({"id": line_id}, {"$set": sets})
    if body.remember and sets.get("ledger") and ln.get("party_key"):
        await save_rule(ln["client_id"], "bank_ledger", ln["party_key"], {"ledger": sets["ledger"], "group": sets.get("group", ln.get("group", "")),
                                                                           "vtype": sets.get("vtype", "")}, current_user.id, label=ln.get("party", ""))
    return {**ln, **sets, "status": status_of(sets.get("how", ln.get("how")))}


@router.delete("/statements/{statement_id}")
async def delete_statement(statement_id: str, current_user: User = Depends(get_current_user)):
    require_use(current_user)
    await _statement_or_404(current_user, statement_id)
    if await db.databridge_bank_lines.count_documents({"statement_id": statement_id, "exported": True}):
        raise HTTPException(409, "Some lines of this statement were exported. Re-open or undo those batches first.")
    await db.databridge_bank_lines.delete_many({"statement_id": statement_id})
    await db.databridge_files.delete_many({"doc_id": statement_id})
    await db.databridge_statements.delete_one({"id": statement_id})
    return {"deleted": True}


# ---------------------------------------------------------------------------- for the export step


async def bank_vouchers_for(statement_id: str, fy: str, include_exported: bool = False) -> Tuple[List[Dict[str, Any]], List[Dict[str, str]]]:
    """(vouchers, left_out). A line with no ledger, a date outside the year, or an export already done is left out, never guessed."""
    s = await db.databridge_statements.find_one({"id": statement_id}, {"_id": 0})
    if not s:
        raise HTTPException(404, "Statement not found.")
    rows = await db.databridge_bank_lines.find({"statement_id": statement_id}, {"_id": 0}).sort("seq", 1).to_list(MAX_LINES + 10)
    vouchers: List[Dict[str, Any]] = []
    left: List[Dict[str, str]] = []
    for r in rows:
        tag = f"{dt.fmt_dmy(r['date'])} {r.get('narration', '')[:40]}"
        if r.get("exported") and not include_exported:
            continue
        if not r.get("ledger"):
            left.append({"id": r["id"], "label": tag, "reason": "no ledger chosen"})
            continue
        v = dt.bank_voucher({"id": r["id"], "date": r["date"], "debit": r["debit"], "credit": r["credit"], "ledger": r["ledger"],
                             "group": r.get("group"), "vtype": r.get("vtype"), "narration": r.get("narration"), "ref": r.get("reference"),
                             "splits": r.get("splits"), "bills": r.get("bills")},
                            s["bank_ledger"])
        probs = [p for p in dt.check_voucher(v, fy) if p["severity"] == "error"]
        if probs:
            left.append({"id": r["id"], "label": tag, "reason": probs[0]["message"].split(": ", 1)[-1]})
            continue
        vouchers.append(v)
    return vouchers, left
