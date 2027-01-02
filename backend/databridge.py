"""
databridge.py - Databridge (CompliGenie): invoices and bank statements to Tally files or Finix entries.

Everything here reads files on this server (text layer, local OCR). The free-AI reader runs only when the person
ticks "Also use free AI for blurry files" for that upload. No paid API is called anywhere in this module.

Routes (all under /api/databridge):
  context, clients (add / rename / remove a client that is not in the client list), settings, ledgers, rules
  documents      upload, read again, list, open, edit, confirm, delete, file preview, Excel report with the errors marked
  excel          preview (column matching), import
  masters        template, check, create
  export         preview, run;  batches: list, download, undo, reopen
Bank statements live in databridge_bank.py.
"""
from __future__ import annotations

import asyncio
import hashlib
import io
import re
import zipfile
from typing import Any, Dict, List, Optional

from bson import Binary
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field

from backend import databridge_excel as dx
from backend import databridge_tally as dt
from backend.databridge_checks import gst_type_problem, missing_numbers
from backend.databridge_common import (
    ADHOC_PREFIX, adhoc_as_client, adhoc_query, can_post_finix, can_see_finix, check_fy, current_fy, db, fy_choices, get_client, get_settings, now_iso, norm,
    party_key, require_use, rule_for, save_rule, uid,
)
from backend.dependencies import build_client_query, get_current_user
from backend.models import User
from backend.tally_groups import GROUPS
from backend.upload_limits import read_upload
from backend.request_speed import aside

router = APIRouter(prefix="/databridge", tags=["Databridge"])

MAX_FILE_BYTES = 15 * 1024 * 1024
READ_TIMEOUT_S = 100
INVOICE_EXTS = {"pdf", "png", "jpg", "jpeg", "webp", "txt", "docx", "doc", "tif", "tiff", "bmp"}
MAX_IN_ONE_FILE = 60                      # invoices read out of one PDF
SHEET_EXTS = {"xlsx", "xlsm", "xls", "csv", "tsv"}
TEST_COUNT = 3


def _truthy(v: Any) -> bool:
    return str(v).strip().lower() in ("1", "true", "yes", "on")


def safe_name(s: str) -> str:
    """File names use only letters, digits, spaces and . _ -"""
    t = re.sub(r"[^\w .\-]", " ", str(s or ""), flags=re.UNICODE).replace("_", " ")
    return re.sub(r"\s+", " ", t).strip()[:80] or "Databridge"


# ---------------------------------------------------------------------------- documents: build, check, save


def returns_query(is_return: bool) -> Dict[str, Any]:
    """Credit and debit notes are kept apart from the invoices: their own list, their own numbers."""
    return {"is_return": True if is_return else {"$ne": True}}


NOTE_NAME = {"purchase": "debit note", "sales": "credit note"}


def doc_from_reading(result: Dict[str, Any], kind: str, mode: str, client: Dict[str, Any], is_return: bool = False) -> Dict[str, Any]:
    purchase = kind == "purchase"
    party_side = "supplier" if purchase else "buyer"
    own = str(client.get("gstin") or "").strip().upper()
    if is_return and own and str(result.get(f"{party_side}_gstin") or "").upper() == own:
        party_side = "buyer" if purchase else "supplier"           # the client wrote this note itself (or the customer did)
    party = result.get(f"{party_side}_name") or ""
    gstin = result.get(f"{party_side}_gstin") or ""
    cg, sg, ig, ce = (dt.r2(result.get(k)) for k in ("cgst_amount", "sgst_amount", "igst_amount", "cess_amount"))
    items: List[Dict[str, Any]] = []
    if mode == "item":
        for li in result.get("line_items") or []:
            qty = dx.num(li.get("quantity")) or 1.0
            amt = dt.r2(li.get("taxable_amount"))
            items.append({"name": str(li.get("description") or "").strip()[:120], "hsn": str(li.get("hsn_sac") or ""),
                          "qty": qty, "unit": str(li.get("unit") or "Nos").strip() or "Nos",
                          "rate": dx.num(li.get("rate")) or (round(amt / qty, 4) if qty else amt), "amount": amt,
                          "gst_rate": dx.num(li.get("gst_rate"))})
    return {
        "kind": kind, "mode": "item" if (mode == "item") else "accounting", "party_name": str(party).strip(),
        "party_gstin": str(gstin).strip().upper(), "invoice_no": str(result.get("invoice_no") or "").strip(),
        "invoice_date": str(result.get("invoice_date") or "")[:10], "place_of_supply": str(result.get("place_of_supply") or ""),
        "taxable": dt.r2(result.get("taxable_amount")), "cgst": cg, "sgst": sg, "igst": ig, "cess": ce,
        "round_off": dt.r2(result.get("round_off")), "total": dt.r2(result.get("grand_total")),
        "items": items, "charges": [{"label": str(c.get("label") or ""), "ledger": "", "amount": dt.r2(c.get("amount"))} for c in result.get("charges") or []],
        "tds": None, "ledgers": {}, "goods_lines": [], "is_return": bool(is_return),
        "original_no": str(result.get("original_invoice_no") or "").strip() if is_return else "",
        "original_date": str(result.get("original_invoice_date") or "")[:10] if is_return else "",
    }


# reader warnings that are only true while the field is empty or wrong
_STILL_TRUE = {
    "missing_invoice_no": lambda d: not str(d.get("invoice_no") or "").strip(),
    "missing_supplier": lambda d: not str(d.get("party_name") or "").strip(),
    "missing_date": lambda d: not dt.iso_date(d.get("invoice_date")), "bad_date": lambda d: not dt.iso_date(d.get("invoice_date")),
    "missing_total": lambda d: dt.r2(d.get("total")) <= 0,
    "totals_mismatch": lambda d: dt.r2(d.get("total")) > 0 and (dt.r2(d.get("taxable")) <= 0 or abs(
        dt.r2(d.get("total")) - sum(dt.r2(d.get(k)) for k in ("taxable", "cgst", "sgst", "igst", "cess"))) > 1.0),
    "no_items_read": lambda d: d.get("wanted_mode", "item") == "item" and not d.get("items"),
}
_FIELD_OF_WARNING = {
    "supplier_name": "party_name", "buyer_name": "party_name", "supplier_gstin": "party_gstin", "buyer_gstin": "party_gstin", "invoice_no": "invoice_no",
    "invoice_date": "invoice_date", "grand_total": "total", "taxable_amount": "taxable", "cgst_amount": "cgst", "sgst_amount": "sgst",
    "igst_amount": "igst", "total_gst": "cgst", "place_of_supply": "place_of_supply",
}


def refresh_warnings(doc: Dict[str, Any], changed: Any = (), checked: bool = False) -> None:
    """Drop what the reader warned about once it is no longer so: the number has been typed in, the field was corrected, or
    a person pressed "Save" / "Mark as checked" after looking at it. Real errors come back from finalize_doc's own checks."""
    keep = []
    for w in doc.get("warnings") or []:
        code, still = w.get("code"), _STILL_TRUE.get(w.get("code"))
        if still is not None and not still(doc):
            continue
        if w.get("severity") in ("error", "warn") and code != "duplicate" and still is None:
            if checked or _FIELD_OF_WARNING.get(w.get("field") or "") in changed:
                continue
        if code == "no_items_read" and checked:
            continue
        keep.append(w)
    doc["warnings"] = keep


STATE_CODES = ("inter_state_cgst", "intra_state_igst")           # the reader's guess from the two GSTINs


def check_gst_type(doc: Dict[str, Any], own_gstin: str = "") -> None:
    """Does the GST charged fit the place of supply? Where that is printed it decides (goods billed to one state and supplied in
    another), so the reader's guess from the two GSTINs is dropped."""
    from backend.databridge_checks import state_code
    if own_gstin and not doc.get("own_state"):
        doc["own_state"] = own_gstin[:2]
    seller = doc.get("own_state") if doc.get("kind") == "sales" else doc.get("party_gstin")
    decided = bool(state_code(doc.get("place_of_supply")) and state_code(seller))
    doc["warnings"] = [w for w in doc.get("warnings") or [] if w.get("code") != "pos_gst_mismatch" and not (decided and w.get("code") in STATE_CODES)]
    problem = gst_type_problem(doc, own_gstin)
    if problem:
        doc["warnings"].append(problem)


def finalize_doc(doc: Dict[str, Any], fy: str, options: Dict[str, Any]) -> Dict[str, Any]:
    """Normalise the figures and attach the checks. Safe to call after every edit."""
    for k in ("taxable", "cgst", "sgst", "igst", "cess", "total", "round_off"):
        doc[k] = dt.r2(doc.get(k))
    doc["party_gstin"] = re.sub(r"\s+", "", str(doc.get("party_gstin") or "")).upper()
    doc["party_name"] = re.sub(r"\s+", " ", str(doc.get("party_name") or "")).strip()
    doc["invoice_no"] = str(doc.get("invoice_no") or "").strip()
    doc["is_return"] = bool(doc.get("is_return"))
    doc["original_no"] = str(doc.get("original_no") or "").strip() if doc["is_return"] else ""
    doc["original_date"] = str(doc.get("original_date") or "")[:10] if doc["is_return"] else ""
    if doc["is_return"]:
        doc["tds"] = None
    items = []
    for it in doc.get("items") or []:
        if not (str(it.get("name") or "").strip() or dt.r2(it.get("amount"))):
            continue
        qty = dx.num(it.get("qty"))
        amt = dt.r2(it.get("amount")) or (round(qty * dx.num(it.get("rate")), 2) if qty and dx.num(it.get("rate")) else 0.0)
        items.append({"name": str(it.get("name") or "").strip(), "hsn": str(it.get("hsn") or "").strip(), "qty": qty,
                      "unit": str(it.get("unit") or "Nos").strip() or "Nos",
                      "rate": dx.num(it.get("rate")) or (round(amt / qty, 4) if qty else 0.0), "amount": amt,
                      "gst_rate": dx.num(it.get("gst_rate")), "ledger": str(it.get("ledger") or "").strip()})
    doc["items"] = items
    charges = []
    for c in doc.get("charges") or []:
        amt = dt.r2(c.get("amount"))
        if amt:
            charges.append({"label": str(c.get("label") or "").strip(), "ledger": str(c.get("ledger") or "").strip(), "amount": amt})
    doc["charges"] = charges
    if doc.get("tds") and dt.r2((doc["tds"] or {}).get("amount")) > 0:
        doc["tds"] = {"rate": dx.num(doc["tds"].get("rate")), "amount": dt.r2(doc["tds"]["amount"]),
                      "ledger": str(doc["tds"].get("ledger") or "").strip()}
    else:
        doc["tds"] = None
    if doc.get("mode") == "item" and items:
        doc["taxable"] = round(sum(i["amount"] for i in items) + sum(c["amount"] for c in charges), 2)
    else:
        doc["mode"] = "accounting"
    v = dt.invoice_voucher(doc, options)
    v["_need_number"] = True
    checks = dt.check_voucher(v, fy)
    if doc.get("mode") == "item" and not items:
        checks.append({"code": "no_items", "severity": "error", "message": "Add the items, or switch to Accounting invoice."})
    doc["checks"] = checks
    doc["preview"] = {"lines": [{"ledger": e["ledger"], "dr": -e["amount"] if e["amount"] < 0 else 0.0,
                                 "cr": e["amount"] if e["amount"] > 0 else 0.0} for e in dt.flat_lines(v)],
                      "difference": v.get("round_off", 0.0)}
    return doc


def _has_error(doc: Dict[str, Any]) -> bool:
    return any(c.get("severity") == "error" for c in doc.get("checks") or [])


def _summary(d: Dict[str, Any]) -> Dict[str, Any]:
    ws = d.get("warnings") or []
    ch = d.get("checks") or []
    return {
        "id": d["id"], "kind": d.get("kind"), "is_return": bool(d.get("is_return")), "original_no": d.get("original_no") or "", "mode": d.get("mode"), "status": d.get("status"), "party_name": d.get("party_name"),
        "party_gstin": d.get("party_gstin"), "invoice_no": d.get("invoice_no"), "invoice_date": d.get("invoice_date"),
        "taxable": d.get("taxable"), "gst": round(sum(dt.r2(d.get(k)) for k in ("cgst", "sgst", "igst", "cess")), 2),
        "total": d.get("total"), "file_name": d.get("file_name"), "source": d.get("source"),
        "confidence": d.get("confidence"), "method": d.get("extraction_method"),
        "errors": sum(1 for c in ch if c.get("severity") == "error") + sum(1 for w in ws if w.get("severity") == "error"),
        "warnings": sum(1 for w in ws if w.get("severity") == "warn") + sum(1 for c in ch if c.get("severity") == "warn"),
        "exports": [{"batch_id": e.get("batch_id"), "target": e.get("target"), "at": e.get("at")} for e in d.get("exports") or []],
        "created_at": d.get("created_at"),
        "issues": [{"code": x.get("code"), "severity": x.get("severity")} for x in
                   sorted([*ch, *ws], key=lambda x: {"error": 0, "warn": 1}.get(x.get("severity"), 2))
                   if x.get("severity") in ("error", "warn")][:4],
    }


DUPLICATE_TEXT = "An invoice with this number from this party is already in Databridge."


async def _duplicate_of(client_id: str, kind: str, doc: Dict[str, Any], exclude_id: str = "") -> Optional[Dict[str, Any]]:
    if not doc.get("invoice_no"):
        return None
    q: Dict[str, Any] = {"client_id": client_id, "kind": kind, "invoice_no": doc["invoice_no"], **returns_query(bool(doc.get("is_return")))}
    if exclude_id:
        q["id"] = {"$ne": exclude_id}
    for other in await db.databridge_documents.find(q, {"_id": 0, "id": 1, "party_name": 1, "party_gstin": 1}).to_list(20):
        if party_key(other.get("party_name"), other.get("party_gstin")) == party_key(doc.get("party_name"), doc.get("party_gstin")):
            return other
    return None


async def _apply_party_rule(client_id: str, doc: Dict[str, Any]) -> bool:
    from backend.databridge_tally_names import tally_party
    key = party_key(doc.get("party_name"), doc.get("party_gstin"))
    r = (await rule_for(client_id, "party_ledger_return", key) if doc.get("is_return") else None) or await rule_for(client_id, "party_ledger", key)
    if not r:
        name = await tally_party(client_id, doc.get("party_name"), doc.get("party_gstin"))
        if name:                                                    # the name this party already has in the client's Tally
            doc["ledgers"] = {"party": name, **{k: v for k, v in (doc.get("ledgers") or {}).items() if v}}
        return False
    doc["ledgers"] = {**(doc.get("ledgers") or {}), **{k: v for k, v in (r.get("value") or {}).items() if v}}
    return True


# ---------------------------------------------------------------------------- context, settings, ledgers


@router.get("/context")
async def context(current_user: User = Depends(get_current_user)):
    require_use(current_user)
    from backend import purchase_reader as pr
    clients = await db.clients.find(build_client_query(current_user),
                                    {"_id": 0, "id": 1, "company_name": 1, "gstin": 1, "state": 1}).sort("company_name", 1).to_list(3000)
    others = [adhoc_as_client(a) for a in await db.databridge_clients.find(adhoc_query(current_user), {"_id": 0}).sort("name", 1).to_list(3000)]
    companies: List[Dict[str, Any]] = []
    if can_see_finix(current_user):
        try:
            from backend.quotations import get_companies
            companies = [{"id": c.get("id"), "name": c.get("name"), "gstin": c.get("gstin") or ""}
                         for c in await get_companies(current_user) if c.get("id")]
        except Exception:                                           # the picker must never take the page down
            companies = []
    return {
        "clients": clients, "other_clients": others, "fy": current_fy(), "fy_choices": fy_choices(), "companies": companies,
        "finix": {"visible": can_see_finix(current_user), "can_post": can_post_finix(current_user)},
        "tally_versions": list(dt.TALLY_VERSIONS), "fields": [{"field": f, "label": l} for f, (l, _k) in dx.FIELDS.items()],
        "reader": {"ocr": pr.tesseract_available(), "ai": pr.ai_configured()},
        "limits": {"file_mb": MAX_FILE_BYTES // (1024 * 1024), "vouchers_per_file": dt.VOUCHERS_PER_FILE},
    }


# ---------------------------------------------------------------------------- clients that are not in the client list


class AdhocClientBody(BaseModel):
    name: str = Field(..., max_length=160)
    gstin: str = Field("", max_length=20)


async def _check_adhoc(user: Any, body: AdhocClientBody, exclude_id: str = "") -> Dict[str, str]:
    name = re.sub(r"\s+", " ", body.name or "").strip()
    if len(name) < 2:
        raise HTTPException(400, "Type the client's name.")
    gstin = (body.gstin or "").strip().upper()
    if gstin and not dt.GSTIN_RE.fullmatch(gstin):
        raise HTTPException(400, "That GSTIN does not look right. It has 15 letters and digits, like 24ABCDE1234F1Z5. Leave it empty if you do not have it.")
    key = norm(name)
    for c in await db.clients.find({}, {"_id": 0, "company_name": 1}).to_list(20000):
        if norm(c.get("company_name")) == key:
            raise HTTPException(409, f"{name} is already in your client list. Choose it from the list instead.")
    for a in await db.databridge_clients.find(adhoc_query(user), {"_id": 0, "id": 1, "name": 1}).to_list(5000):
        if a["id"] != exclude_id and norm(a.get("name")) == key:
            raise HTTPException(409, f"{name} is already added. Choose it from the list instead.")
    return {"name": name, "gstin": gstin}


@router.post("/clients")
async def add_client(body: AdhocClientBody, current_user: User = Depends(get_current_user)):
    require_use(current_user)
    v = await _check_adhoc(current_user, body)
    doc = {"id": ADHOC_PREFIX + uid(), **v, "created_by": str(current_user.id), "created_at": now_iso()}
    await db.databridge_clients.insert_one(dict(doc))
    return adhoc_as_client(doc)


@router.put("/clients/{client_id}")
async def edit_client(client_id: str, body: AdhocClientBody, current_user: User = Depends(get_current_user)):
    require_use(current_user)
    c = await get_client(current_user, client_id)
    if not c.get("adhoc"):
        raise HTTPException(400, "Only clients added inside Databridge can be changed here. Change the others in ClientSync.")
    v = await _check_adhoc(current_user, body, exclude_id=client_id)
    await db.databridge_clients.update_one({"id": client_id}, {"$set": {**v, "updated_at": now_iso()}})
    await db.databridge_documents.update_many({"client_id": client_id}, {"$set": {"client_name": v["name"]}})
    return adhoc_as_client({"id": client_id, **v})


@router.delete("/clients/{client_id}")
async def remove_client(client_id: str, current_user: User = Depends(get_current_user)):
    require_use(current_user)
    c = await get_client(current_user, client_id)
    if not c.get("adhoc"):
        raise HTTPException(400, "Only clients added inside Databridge can be removed here.")
    for coll in ("databridge_documents", "databridge_statements", "databridge_batches", "databridge_ledgers", "databridge_rules"):
        if await getattr(db, coll).find_one({"client_id": client_id}, {"_id": 0, "id": 1}):
            raise HTTPException(409, "This client already has entries in Databridge, so it cannot be removed.")
    await db.databridge_settings.delete_many({"client_id": client_id})
    await db.databridge_clients.delete_one({"id": client_id})
    return {"ok": True}


@router.get("/settings")
async def read_settings(client_id: str = Query(...), current_user: User = Depends(get_current_user)):
    require_use(current_user)
    await get_client(current_user, client_id)
    return await get_settings(client_id)


class SettingsBody(BaseModel):
    options: Dict[str, Any] = Field(default_factory=dict)
    tally_version: str = ""
    tally_company: str = ""
    finix_company_id: str = ""
    bank_ledgers: List[str] = Field(default_factory=list)
    rate_ledgers: Dict[str, Dict[str, str]] = Field(default_factory=dict)


@router.put("/settings")
async def write_settings(body: SettingsBody, client_id: str = Query(...), current_user: User = Depends(get_current_user)):
    require_use(current_user)
    await get_client(current_user, client_id)
    allowed = set(dt.DEFAULT_OPTIONS)
    opts = {k: v for k, v in body.options.items() if k in allowed}
    for k, v in list(opts.items()):
        if isinstance(dt.DEFAULT_OPTIONS[k], str):
            opts[k] = re.sub(r"\s+", " ", str(v or "")).strip()
        elif isinstance(dt.DEFAULT_OPTIONS[k], bool):
            opts[k] = bool(v)
    await db.databridge_settings.update_one(
        {"client_id": client_id},
        {"$set": {"options": opts, "tally_version": body.tally_version, "tally_company": body.tally_company.strip(),
                  "finix_company_id": body.finix_company_id, "bank_ledgers": [b.strip() for b in body.bank_ledgers if b.strip()][:20],
                  "rate_ledgers": body.rate_ledgers, "updated_at": now_iso()},
         "$setOnInsert": {"client_id": client_id}}, upsert=True)
    return await get_settings(client_id)


@router.get("/ledgers")
async def ledger_names(client_id: str = Query(...), q: str = Query(""), limit: int = Query(60, le=300),
                       current_user: User = Depends(get_current_user)):
    """Names for the ledger drop-downs: this client's own ledgers, learned rules, parties already seen, then the defaults."""
    require_use(current_user)
    await get_client(current_user, client_id)
    st = await get_settings(client_id)
    seen: Dict[str, Dict[str, Any]] = {}

    def add(name: str, group: str, src: str) -> None:
        name = (name or "").strip()
        if name and norm(name) not in seen:
            seen[norm(name)] = {"name": name, "group": group, "source": src}

    for l in await db.databridge_ledgers.find({"client_id": client_id, "type": "ledger"}, {"_id": 0, "name": 1, "group": 1}).to_list(40000):
        add(l["name"], l.get("group", ""), "yours")
    for r in await db.databridge_rules.find({"client_id": client_id, "kind": {"$in": ["bank_ledger", "party_ledger", "party_ledger_return"]}}, {"_id": 0}).to_list(5000):
        v = r.get("value") or {}
        add(v.get("ledger") or v.get("party"), v.get("group", ""), "learned")
    for name in st["bank_ledgers"]:
        add(name, "Bank Accounts", "yours")
    for d in await db.databridge_documents.find({"client_id": client_id}, {"_id": 0, "party_name": 1, "kind": 1, "ledgers": 1}).to_list(5000):
        add((d.get("ledgers") or {}).get("party") or d.get("party_name"), "Sundry Creditors" if d.get("kind") == "purchase" else "Sundry Debtors", "party")
    o = st["options"]
    for k, g in (("purchase_ledger", "Purchase Accounts"), ("sales_ledger", "Sales Accounts"), ("round_off_ledger", "Indirect Expenses"),
                 ("tds_ledger", "Duties & Taxes"), ("discount_purchase", "Indirect Incomes"), ("discount_sales", "Indirect Expenses"),
                 ("freight_purchase", "Direct Expenses"), ("freight_sales", "Direct Incomes"), ("other_charge_ledger", "Indirect Expenses"),
                 *((f"{h}_{s}", "Duties & Taxes") for h in ("cgst", "sgst", "igst", "cess") for s in ("in", "out"))):
        add(o.get(k), g, "default")
    for name, g in (("Bank Charges", "Indirect Expenses"), ("Interest Received", "Indirect Incomes"), ("Cash", "Cash-in-hand"),
                    ("Suspense", "Suspense A/c")):
        add(name, g, "default")
    ql = norm(q)
    out = [v for v in seen.values() if not ql or ql in norm(v["name"])]
    order = {"yours": 0, "learned": 1, "party": 2, "default": 3}
    out.sort(key=lambda v: (order.get(v["source"], 9), v["name"].lower()))
    return {"ledgers": out[:limit], "groups": sorted(GROUPS)}


@router.get("/rules")
async def list_rules(client_id: str = Query(...), kind: str = Query(""), current_user: User = Depends(get_current_user)):
    require_use(current_user)
    await get_client(current_user, client_id)
    q: Dict[str, Any] = {"client_id": client_id}
    if kind:
        q["kind"] = kind
    rows = await db.databridge_rules.find(q, {"_id": 0}).sort("updated_at", -1).to_list(3000)
    return {"rules": rows}


@router.delete("/rules/{rule_id}")
async def delete_rule(rule_id: str, current_user: User = Depends(get_current_user)):
    require_use(current_user)
    r = await db.databridge_rules.find_one({"id": rule_id}, {"_id": 0})
    if not r:
        raise HTTPException(404, "Rule not found.")
    await get_client(current_user, r["client_id"])
    await db.databridge_rules.delete_one({"id": rule_id})
    return {"deleted": True}


# ---------------------------------------------------------------------------- documents


@router.post("/documents/upload")
async def upload_document(
    file: UploadFile = File(...), client_id: str = Form(...), kind: str = Form("purchase"), fy: str = Form(""),
    mode: str = Form("accounting"), use_ai: str = Form("false"), is_return: str = Form("false"), current_user: User = Depends(get_current_user),
):
    """Read one invoice file. The page sends files one at a time so it can show progress for hundreds of them."""
    require_use(current_user)
    client = await get_client(current_user, client_id)
    kind = "sales" if kind == "sales" else "purchase"
    fy = check_fy(fy)
    filename = file.filename or "invoice"
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if ext in SHEET_EXTS:
        raise HTTPException(415, "That is a spreadsheet. Use 'Upload an Excel file' so its columns can be matched.")
    if ext not in INVOICE_EXTS:
        raise HTTPException(415, f"'.{ext}' files cannot be read. Upload a PDF, Word, JPG, PNG or WEBP invoice.")
    contents = await read_upload(file, MAX_FILE_BYTES)
    if len(contents) > MAX_FILE_BYTES:
        raise HTTPException(413, f"This file is larger than {MAX_FILE_BYTES // (1024 * 1024)} MB.")
    if not contents:
        raise HTTPException(400, "The file is empty.")
    digest = hashlib.sha256(contents).hexdigest()
    same = await db.databridge_documents.find_one({"client_id": client_id, "kind": kind, "file_hash": digest}, {"_id": 0, "id": 1, "invoice_no": 1, "party_name": 1})
    if same:
        return {"duplicate": True, "existing_id": same["id"], "message": f"{filename} was already uploaded ({('invoice ' + same['invoice_no']) if same.get('invoice_no') else 'no invoice number read'}, {same.get('party_name') or 'party not read'})."}

    made = await _read_file(contents, filename, file.content_type or "", client, client_id, kind, fy, mode, _truthy(use_ai), digest, current_user,
                            _truthy(is_return))
    for doc, part, mime in made:
        await _keep(doc, part, mime, filename)
    return {"duplicate": False, "document": _summary(made[0][0]), "documents": [_summary(d) for d, _p, _m in made], "count": len(made)}


def _as_readable(contents: bytes, ext: str, mime: str) -> tuple:
    """(bytes, extension, mime) that the reader and the preview both understand: Word becomes PDF, TIFF and BMP become PNG."""
    if ext in ("docx", "doc"):
        import os
        import tempfile
        from backend.docmatic.to_pdf import office_to_pdf
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, f"in.{ext}")
            with open(path, "wb") as fh:
                fh.write(contents)
            with open(office_to_pdf(path, f"invoice.{ext}", folder), "rb") as fh:
                return fh.read(), "pdf", "application/pdf"
    if ext in ("tif", "tiff", "bmp"):
        from PIL import Image
        out = io.BytesIO()
        Image.open(io.BytesIO(contents)).convert("RGB").save(out, "PNG")
        return out.getvalue(), "png", "image/png"
    return contents, ext, mime or {"pdf": "application/pdf", "png": "image/png", "webp": "image/webp", "txt": "text/plain"}.get(ext, "image/jpeg")


def _split_pdf(contents: bytes) -> List[bytes]:
    """One PDF per invoice, when a file holds several (each page with its own invoice number)."""
    from pypdf import PdfReader, PdfWriter
    from backend import invoice_layout as il
    try:
        reader = PdfReader(io.BytesIO(contents))
        if len(reader.pages) < 2:
            return [contents]
        groups = il.invoice_groups(il.pages_from_pdf(contents))
        if not 2 <= len(groups) <= MAX_IN_ONE_FILE:
            return [contents]
        covered = sum(len(g) for g in groups)
        groups[-1] += list(range(covered, len(reader.pages)))
        parts = []
        for g in groups:
            w = PdfWriter()
            for i in g:
                w.add_page(reader.pages[i])
            out = io.BytesIO()
            w.write(out)
            parts.append(out.getvalue())
        return parts
    except Exception:                                               # noqa: BLE001  a file that cannot be split is read whole
        return [contents]


async def _read_file(contents: bytes, filename: str, mime: str, client: Dict[str, Any], client_id: str, kind: str, fy: str, mode: str,
                     ai_wanted: bool, digest: str, user: Any, is_return: Optional[bool] = False) -> List[tuple]:
    """[(document, its file, mime)]: what an uploaded file holds, checked and ready to be kept. Nothing is saved here.
    A file headed CREDIT NOTE is taken as a return by itself, whichever list it was dropped on."""
    from backend import purchase_reader as pr
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    unreadable = ""
    try:
        data, ext, mime = await asyncio.to_thread(_as_readable, contents, ext, mime)
    except Exception as exc:                                        # noqa: BLE001
        data, unreadable = contents, str(exc) if type(exc).__name__ == "Problem" else "This file could not be opened. Fill the fields by hand."
    parts = await asyncio.to_thread(_split_pdf, data) if ext == "pdf" and not unreadable else [data]
    st = await get_settings(client_id)
    known = [{"name": d.get("party_name"), "gstin": d.get("party_gstin")} for d in
             await db.databridge_documents.find({"client_id": client_id}, {"_id": 0, "party_name": 1, "party_gstin": 1}).to_list(500)
             if d.get("party_name")]
    own_side = "supplier" if kind == "sales" else "buyer"
    own_hint = {"name": client.get("company_name") or "", "gstin": client.get("gstin") or "", "side": own_side}
    made: List[tuple] = []
    for n, part in enumerate(parts):
        label = filename if len(parts) == 1 else f"{filename} (invoice {n + 1} of {len(parts)})"
        try:
            if unreadable:
                raise ValueError(unreadable)
            result = await asyncio.wait_for(pr.read_purchase_invoice(part, f"invoice.{ext}", known, use_ai=ai_wanted, own=own_hint), timeout=READ_TIMEOUT_S)
        except Exception as exc:                                    # noqa: BLE001  never lose the upload over a read failure
            result = pr._blank_result(filename)
            result["warnings"] = [pr._w("file", "read_failed", "error", unreadable or (
                "Reading took too long." if isinstance(exc, asyncio.TimeoutError) else "This file could not be read. Fill the fields by hand."))]
            result["extraction_method"] = "none"

        returned = bool(is_return) or result.get("document_type") == "credit_note"
        if returned:
            from backend.databridge_notes import read_note
            read_note(result)
        doc = doc_from_reading(result, kind, mode, client, returned)
        # the reader words its warnings for a purchase bill; on a sales bill the seller is the client, who is known
        warnings = [w for w in (result.get("warnings") or []) if isinstance(w, dict) and not (
            kind == "sales" and w.get("field") in ("supplier_name", "supplier_gstin") and w.get("code") != "wrong_kind")]
        own = (client.get("gstin") or "").strip().upper()
        other_side = (result.get("buyer_gstin") if kind == "purchase" else result.get("supplier_gstin")) or ""
        wrong_side = (result.get("supplier_gstin") if kind == "purchase" else result.get("buyer_gstin")) or ""
        if returned and not is_return:
            warnings.insert(0, pr._w("document_type", "taken_as_return", "info", f"This file is headed Credit Note, so it was taken as a {NOTE_NAME[kind]}."))
        if own and not returned and wrong_side.upper() == own and other_side.upper() != own:
            warnings.insert(0, pr._w("party_name", "wrong_kind", "warn",
                                     f"{client.get('company_name') or 'This client'} is the {'supplier' if kind == 'purchase' else 'buyer'} on this invoice, "
                                     f"so it looks like a {'sales' if kind == 'purchase' else 'purchase'} invoice."))
        if mode == "item" and not doc["items"]:
            warnings.append(pr._w("items", "no_items_read", "warn",
                                  "Item rows could not be read from this file, so it was taken as an accounting invoice. Add the items below if you need them."))
        doc["warnings"] = warnings
        check_gst_type(doc, own or str(result.get("supplier_gstin" if kind == "sales" else "buyer_gstin") or "").upper())
        warnings = doc["warnings"]
        doc["ledgers"] = {}
        if await _apply_party_rule(client_id, doc):
            warnings.append(pr._w("party_name", "rule_applied", "info", "Ledgers filled in from what you chose for this party before."))
        now = now_iso()
        doc.update({
            "id": uid(), "client_id": client_id, "client_name": client.get("company_name") or "", "fy": fy, "source": "upload", "wanted_mode": mode,
            "file_name": label, "file_hash": digest, "file_size": len(part), "file_mime": mime,
            "pages": result.get("pages") or 0, "extraction_method": result.get("extraction_method") or "none",
            "confidence": round(float(result.get("parse_confidence") or 0), 2), "ai_used": bool(result.get("ai_used")),
            "warnings": warnings, "exports": [], "created_by": user.id, "created_at": now, "updated_at": now,
        })
        made.append((doc, part, mime))
    seen: set = set()
    for doc, _part, _mime in made:
        await _settle(doc, st["options"], seen)
    return made


async def _settle(doc: Dict[str, Any], options: Dict[str, Any], seen: Optional[set] = None) -> None:
    """Duplicate check, sums and the status of a document that has just been read."""
    key = (norm(doc["invoice_no"]), party_key(doc["party_name"], doc["party_gstin"]))
    doc["warnings"] = [w for w in doc["warnings"] if w.get("code") != "duplicate"]
    if (seen is not None and doc["invoice_no"] and key in seen) or await _duplicate_of(doc["client_id"], doc["kind"], doc, exclude_id=doc["id"]):
        doc["warnings"].insert(0, {"field": "invoice_no", "code": "duplicate", "severity": "error",
                                   "message": DUPLICATE_TEXT})
    if seen is not None:
        seen.add(key)
    finalize_doc(doc, doc["fy"], options)
    refresh_warnings(doc)
    clean = (doc["confidence"] >= 0.85 and not _has_error(doc) and not any(w.get("severity") in ("error", "warn") for w in doc["warnings"]))
    doc["status"] = "ready" if clean else "needs_review"


async def _keep(doc: Dict[str, Any], part: bytes, mime: str, filename: str) -> None:
    await db.databridge_documents.insert_one(dict(doc))
    await db.databridge_files.insert_one({"id": uid(), "doc_id": doc["id"], "client_id": doc["client_id"], "purpose": "invoice", "name": filename,
                                          "mime": mime, "content": Binary(part), "created_at": doc["created_at"]})


@router.post("/documents/{doc_id}/reread")
async def reread_document(doc_id: str, use_ai: bool = Query(False), current_user: User = Depends(get_current_user)):
    """Read the kept file again, for invoices uploaded before the reader learned their layout. What a person typed in stays."""
    require_use(current_user)
    d = await _doc_or_404(current_user, doc_id)
    if d.get("status") == "exported":
        raise HTTPException(409, "This invoice was already exported. Re-open its batch under Export history first.")
    f = await db.databridge_files.find_one({"doc_id": doc_id}, {"_id": 0})
    if not f:
        raise HTTPException(404, "The original file of this invoice is not available, so it cannot be read again.")
    client = await get_client(current_user, d["client_id"])
    name = str(f.get("name") or d.get("file_name") or "invoice.pdf")
    mime = str(f.get("mime") or "")
    if "pdf" in mime and not name.lower().endswith(".pdf"):          # a Word file is kept as the PDF made from it
        name += ".pdf"
    elif mime == "image/png" and not name.lower().endswith(".png"):
        name += ".png"
    made = await _read_file(bytes(f["content"]), name, mime, client, d["client_id"], d["kind"], d.get("fy") or current_fy(),
                            d.get("wanted_mode") or ("item" if d.get("mode") == "item" else "accounting"), use_ai, d.get("file_hash") or "", current_user, bool(d.get("is_return")))
    st = await get_settings(d["client_id"])
    new = made[0][0]
    hand = list(d.get("hand_fields") or [])
    if not hand:                                                     # edited before hand-typed fields were noted: a field the reader had missed
        codes = {w.get("code") for w in d.get("warnings") or []}
        hand = [k for k, code in (("invoice_no", "missing_invoice_no"), ("invoice_date", "missing_date"), ("party_name", "missing_supplier"))
                if code in codes and d.get(k)]
    for k in hand:
        new[k] = d.get(k)
    if "is_return" in hand or d.get("is_return"):
        new["is_return"] = bool(d.get("is_return"))
        for k in ("original_no", "original_date"):
            new[k] = d.get(k) or new.get(k) or ""
    new.update({"id": doc_id, "created_at": d.get("created_at"), "created_by": d.get("created_by"), "hand_fields": hand, "exports": d.get("exports") or [],
                "file_name": d.get("file_name") if len(made) == 1 else new["file_name"],
                "ledgers": {**new["ledgers"], **{k: v for k, v in (d.get("ledgers") or {}).items() if v}}})
    await _settle(new, st["options"])
    await db.databridge_documents.replace_one({"id": doc_id}, dict(new))
    if len(made) > 1:                                                # the file held several invoices: this one and the others
        await db.databridge_files.update_one({"id": f["id"]}, {"$set": {"content": Binary(made[0][1])}})
        for doc, part, part_mime in made[1:]:
            await _settle(doc, st["options"])
            await _keep(doc, part, part_mime, str(f.get("name") or ""))
    return {"document": _summary(new), "added": len(made) - 1}


class ReportRequest(BaseModel):
    client_id: str
    kind: str = "purchase"
    fy: str = ""
    returns: bool = False                                          # the credit / debit notes instead of the invoices
    ids: List[str] = Field(default_factory=list)                   # empty = every invoice of this kind and year


@router.post("/documents/report")
async def documents_report(body: ReportRequest, current_user: User = Depends(get_current_user)):
    """An Excel report of what was read, with the errors left in and marked yellow. Nothing needs to be ready first."""
    require_use(current_user)
    client = await get_client(current_user, body.client_id)
    fy = check_fy(body.fy)
    kind = "sales" if body.kind == "sales" else "purchase"
    q: Dict[str, Any] = {"client_id": body.client_id, "kind": kind}
    q.update({"id": {"$in": body.ids[:5000]}} if body.ids else {"fy": fy, **returns_query(body.returns)})
    docs = await db.databridge_documents.find(q, {"_id": 0, "preview": 0}).to_list(5000)
    if not docs:
        raise HTTPException(400, "There are no invoices to put in the report.")
    docs.sort(key=lambda d: (d.get("invoice_date") or "9999", d.get("invoice_no") or ""))
    own = str(client.get("gstin") or "").upper()
    for d in docs:                                                # uploaded before this check existed, and not yet looked at by a person
        if "own_state" not in d and d.get("source") != "excel" and not d.get("reviewed_by") and d.get("status") != "exported":
            check_gst_type(d, own)
    gaps = missing_numbers([d.get("invoice_no") for d in docs], fy) if kind == "sales" and not body.ids else None
    from backend.databridge_report import build_report
    opts = (await get_settings(body.client_id))["options"]
    vouchers = []
    for d in docs:                                                # the entries of every invoice that is complete; none is marked as exported
        if not any(x.get("severity") == "error" for x in [*(d.get("checks") or []), *(d.get("warnings") or [])]):
            v = dt.invoice_voucher(d, opts)
            if not any(p["severity"] == "error" for p in dt.check_voucher(v)):
                vouchers.append(v)
    name = client.get("company_name") or "Client"
    data = await aside(build_report, docs, name, fy, kind, gaps, body.returns, vouchers)
    return Response(data, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="{safe_name(name)} {fy} {NOTE_NAME[kind] + "s" if body.returns else kind + " invoices"} report.xlsx"'})


@router.get("/documents")
async def list_documents(
    client_id: str = Query(...), fy: str = Query(""), kind: str = Query("purchase"), status: str = Query(""),
    q: str = Query(""), page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=200), returns: bool = Query(False),
    current_user: User = Depends(get_current_user),
):
    require_use(current_user)
    await get_client(current_user, client_id)
    side = {"client_id": client_id, "kind": "sales" if kind == "sales" else "purchase"}
    base: Dict[str, Any] = {**side, **returns_query(returns)}
    if fy:
        base["fy"] = check_fy(fy)
    query = dict(base)
    if status:
        query["status"] = status
    if q.strip():
        rx = {"$regex": re.escape(q.strip()), "$options": "i"}
        query["$or"] = [{"party_name": rx}, {"invoice_no": rx}, {"file_name": rx}, {"party_gstin": rx}]
    total = await db.databridge_documents.count_documents(query)
    rows = await db.databridge_documents.find(query, {"_id": 0}).sort("created_at", -1).skip((page - 1) * page_size).limit(page_size).to_list(page_size)
    counts = {"total": 0, "needs_review": 0, "ready": 0, "exported": 0, "ready_amount": 0.0, "attention": 0}
    numbers: List[str] = []
    for d in await db.databridge_documents.find(base, {"_id": 0, "status": 1, "total": 1, "checks": 1, "warnings": 1, "invoice_no": 1}).to_list(50000):
        numbers.append(d.get("invoice_no") or "")
        counts["total"] += 1
        if d.get("status") != "exported" and any(x.get("severity") == "error" for x in [*(d.get("checks") or []), *(d.get("warnings") or [])]):
            counts["attention"] += 1
        counts[d.get("status") or "needs_review"] = counts.get(d.get("status") or "needs_review", 0) + 1
        if d.get("status") == "ready":
            counts["ready_amount"] = round(counts["ready_amount"] + dt.r2(d.get("total")), 2)
    return {"documents": [_summary(d) for d in rows], "total": total, "page": page, "page_size": page_size, "counts": counts,
            "other_total": await db.databridge_documents.count_documents({**side, **({"fy": base["fy"]} if base.get("fy") else {}), **returns_query(not returns)}),
            # only the client's own sales bills run in one series; a year must be chosen, as most start again each April
            "gaps": missing_numbers(numbers, base["fy"]) if base["kind"] == "sales" and base.get("fy") else []}


async def _doc_or_404(user: User, doc_id: str) -> Dict[str, Any]:
    d = await db.databridge_documents.find_one({"id": doc_id}, {"_id": 0})
    if not d:
        raise HTTPException(404, "Document not found.")
    await get_client(user, d["client_id"])
    return d


@router.get("/documents/{doc_id}")
async def get_document(doc_id: str, current_user: User = Depends(get_current_user)):
    require_use(current_user)
    d = await _doc_or_404(current_user, doc_id)
    d["has_file"] = bool(await db.databridge_files.find_one({"doc_id": doc_id}, {"_id": 0, "id": 1}))
    return d


@router.get("/documents/{doc_id}/file")
async def document_file(doc_id: str, current_user: User = Depends(get_current_user)):
    require_use(current_user)
    await _doc_or_404(current_user, doc_id)
    f = await db.databridge_files.find_one({"doc_id": doc_id}, {"_id": 0})
    if not f:
        raise HTTPException(404, "No file is stored for this document.")
    return Response(bytes(f["content"]), media_type=f.get("mime") or "application/octet-stream",
                    headers={"Content-Disposition": f'inline; filename="{safe_name(f.get("name"))}"'})


class DocPatch(BaseModel):
    party_name: Optional[str] = None
    party_gstin: Optional[str] = None
    invoice_no: Optional[str] = None
    invoice_date: Optional[str] = None
    place_of_supply: Optional[str] = None
    mode: Optional[str] = None
    taxable: Optional[float] = None
    cgst: Optional[float] = None
    sgst: Optional[float] = None
    igst: Optional[float] = None
    cess: Optional[float] = None
    round_off: Optional[float] = None
    total: Optional[float] = None
    items: Optional[List[Dict[str, Any]]] = None
    charges: Optional[List[Dict[str, Any]]] = None
    tds: Optional[Dict[str, Any]] = None
    ledgers: Optional[Dict[str, str]] = None
    goods_lines: Optional[List[Dict[str, Any]]] = None
    is_return: Optional[bool] = None
    original_no: Optional[str] = None
    original_date: Optional[str] = None
    confirm: bool = False
    remember: bool = False


@router.patch("/documents/{doc_id}")
async def edit_document(doc_id: str, body: DocPatch, current_user: User = Depends(get_current_user)):
    """Save changes. With confirm=true the document becomes Ready if nothing is wrong; remember=true keeps the ledgers chosen for this party."""
    require_use(current_user)
    d = await _doc_or_404(current_user, doc_id)
    if d.get("status") == "exported":
        raise HTTPException(409, "This document was already exported. Re-open its batch under Export history to edit it.")
    changes = body.model_dump(exclude_unset=True, exclude={"confirm", "remember"})
    fields = set(changes)
    same = lambda a, b: (a or "") == (b or "") or (isinstance(a, (int, float)) and isinstance(b, (int, float)) and abs(a - b) < 0.005)     # noqa: E731
    typed = {k for k in fields & {"party_name", "party_gstin", "invoice_no", "invoice_date", "place_of_supply", "taxable", "cgst", "sgst", "igst", "cess", "total"}
             if not same(changes[k], d.get(k))}                    # the page sends every field each time it saves
    if "is_return" in fields and bool(changes["is_return"]) != bool(d.get("is_return")):
        typed.add("is_return")
    for k, v in changes.items():
        d[k] = v
    d["hand_fields"] = sorted({*(d.get("hand_fields") or []), *typed})
    if "tds" in fields and not (body.tds or {}).get("amount"):
        d["tds"] = None
    st = await get_settings(d["client_id"])
    d["warnings"] = [w for w in d.get("warnings") or [] if w.get("code") != "duplicate"]
    dup = await _duplicate_of(d["client_id"], d["kind"], d, exclude_id=d["id"])
    if dup:
        d["warnings"].insert(0, {"field": "invoice_no", "code": "duplicate", "severity": "error",
                                 "message": DUPLICATE_TEXT})
    finalize_doc(d, d.get("fy") or current_fy(), st["options"])
    refresh_warnings(d, typed, checked=body.confirm)
    if not body.confirm and typed & {"place_of_supply", "party_gstin", "cgst", "sgst", "igst"}:
        check_gst_type(d, str((await get_client(current_user, d["client_id"])).get("gstin") or "").upper())
    blocked = _has_error(d) or any(w.get("severity") == "error" for w in d["warnings"])
    if body.confirm:
        d["status"] = "needs_review" if blocked else "ready"
    elif d.get("status") == "ready" and blocked:
        d["status"] = "needs_review"
    d["updated_at"] = now_iso()
    d["reviewed_by"] = current_user.id if body.confirm and not blocked else d.get("reviewed_by")
    await db.databridge_documents.replace_one({"id": doc_id}, d)
    if body.remember and d.get("ledgers"):
        await save_rule(d["client_id"], "party_ledger_return" if d.get("is_return") else "party_ledger", party_key(d["party_name"], d["party_gstin"]),
                        {k: v for k, v in d["ledgers"].items() if v}, current_user.id, label=d["party_name"])
    return {**d, "saved_ok": not blocked}


class IdList(BaseModel):
    ids: List[str]


@router.post("/documents/confirm")
async def confirm_documents(body: IdList, current_user: User = Depends(get_current_user)):
    """Mark documents Ready in bulk. Anything with an error stays in Needs review and is reported back."""
    require_use(current_user)
    ok, held = 0, []
    for i in body.ids[:2000]:
        d = await _doc_or_404(current_user, i)
        if d.get("status") == "exported":
            continue
        refresh_warnings(d, checked=True)
        blocked = _has_error(d) or any(w.get("severity") == "error" for w in d.get("warnings") or [])
        if blocked:
            held.append({"id": i, "party_name": d.get("party_name"), "invoice_no": d.get("invoice_no")})
            continue
        await db.databridge_documents.update_one({"id": i}, {"$set": {"status": "ready", "warnings": d["warnings"], "updated_at": now_iso(), "reviewed_by": current_user.id}})
        ok += 1
    return {"confirmed": ok, "held": held}


@router.post("/documents/delete")
async def delete_documents(body: IdList, current_user: User = Depends(get_current_user)):
    require_use(current_user)
    gone, kept = 0, 0
    for i in body.ids[:2000]:
        d = await _doc_or_404(current_user, i)
        if d.get("status") == "exported":
            kept += 1
            continue
        await db.databridge_documents.delete_one({"id": i})
        await db.databridge_files.delete_many({"doc_id": i})
        gone += 1
    return {"deleted": gone, "kept_because_exported": kept}


# ---------------------------------------------------------------------------- Excel bulk upload


@router.post("/excel/preview")
async def excel_preview(file: UploadFile = File(...), client_id: str = Form(...), kind: str = Form("purchase"), is_return: str = Form("false"),
                        current_user: User = Depends(get_current_user)):
    """Step 1 of the Excel upload: read the sheet, match its columns (last time's mapping first), keep the file for step 2."""
    require_use(current_user)
    await get_client(current_user, client_id)
    kind = "sales" if kind == "sales" else "purchase"
    contents = await read_upload(file, MAX_FILE_BYTES)
    if len(contents) > MAX_FILE_BYTES:
        raise HTTPException(413, f"This file is larger than {MAX_FILE_BYTES // (1024 * 1024)} MB.")
    try:
        table = await asyncio.to_thread(dx.read_table, contents, file.filename or "sheet.xlsx")
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    saved = await rule_for(client_id, "excel_mapping", kind + ("_return" if _truthy(is_return) else ""))
    mapping = dx.auto_map(table["headers"], (saved or {}).get("value", {}).get("mapping"))
    upload_id = uid()
    await db.databridge_files.insert_one({"id": upload_id, "client_id": client_id, "purpose": "excel", "name": file.filename or "sheet",
                                          "content": Binary(contents), "created_at": now_iso()})
    return {"upload_id": upload_id, "file_name": file.filename, "headers": table["headers"], "header_row": table["header_row"],
            "rows": len(table["rows"]), "truncated": table["truncated"], "sample": table["rows"][:6], "mapping": mapping,
            "used_saved": bool(saved), "kind": kind}


class ExcelImport(BaseModel):
    upload_id: str
    client_id: str
    kind: str = "purchase"
    fy: str = ""
    mapping: Dict[str, str]                       # field -> column header
    rate_ledgers: Dict[str, str] = Field(default_factory=dict)
    save_mapping: bool = True
    mapping_name: str = ""
    dry_run: bool = True
    is_return: bool = False
    own_state_code: str = ""


@router.post("/excel/import")
async def excel_import(body: ExcelImport, current_user: User = Depends(get_current_user)):
    """Steps 2 and 3. dry_run=true only checks and reports; dry_run=false creates the documents."""
    require_use(current_user)
    client = await get_client(current_user, body.client_id)
    kind = "sales" if body.kind == "sales" else "purchase"
    fy = check_fy(body.fy)
    lacking = dx.mapping_problems(body.mapping, kind)
    if lacking:
        raise HTTPException(400, " ".join(lacking))
    f = await db.databridge_files.find_one({"id": body.upload_id, "client_id": body.client_id, "purpose": "excel"}, {"_id": 0})
    if not f:
        raise HTTPException(404, "The uploaded sheet is no longer here. Upload it again.")
    table = await asyncio.to_thread(dx.read_table, bytes(f["content"]), f.get("name") or "sheet.xlsx")
    own = body.own_state_code or (client.get("gstin") or "")[:2]
    out = await asyncio.to_thread(dx.invoices_from_rows, table["headers"], table["rows"], body.mapping, kind, own, body.rate_ledgers, "Nos", body.is_return)
    st = await get_settings(body.client_id)
    docs, problems = [], list(out["problems"])
    seen: set = set()
    now = now_iso()
    for inv in out["invoices"]:
        doc = {**inv, "is_return": body.is_return, "ledgers": {}, "warnings": [], "exports": [], "id": uid(), "client_id": body.client_id,
               "client_name": client.get("company_name") or "", "fy": fy, "source": "excel", "file_name": f.get("name"),
               "confidence": 1.0, "extraction_method": "excel", "ai_used": False, "created_by": current_user.id,
               "created_at": now, "updated_at": now}
        await _apply_party_rule(body.client_id, doc)
        key = (norm(doc["invoice_no"]), party_key(doc["party_name"], doc["party_gstin"]))
        if key in seen or await _duplicate_of(body.client_id, kind, doc):
            problems.append({"row": (doc.get("source_rows") or [0])[0], "message": f"{'Note' if body.is_return else 'Invoice'} {doc['invoice_no']} from {doc['party_name']} is already in Databridge - skipped."})
            continue
        seen.add(key)
        finalize_doc(doc, fy, st["options"])
        if kind == "sales":                     # a purchase sheet's "State" is the supplier's own, not the place of supply
            check_gst_type(doc, str(client.get("gstin") or "").upper())
        doc["status"] = "needs_review" if _has_error(doc) or doc["warnings"] else "ready"
        docs.append(doc)
    summary = {"invoices": len(docs), "ready": sum(1 for d in docs if d["status"] == "ready"),
               "needs_review": sum(1 for d in docs if d["status"] == "needs_review"),
               "total": round(sum(d["total"] for d in docs), 2), "rows_read": out["rows_read"], "skipped": len(out["invoices"]) - len(docs),
               "rates": out.get("rates", [])}
    sample = [{**_summary(d), "problems": [c["message"] for c in [*d["checks"], *d["warnings"]] if c["severity"] == "error" or c["code"] == "pos_gst_mismatch"][:2]}
              for d in docs[:100]]
    if body.dry_run:
        return {"dry_run": True, "summary": summary, "sample": sample, "problems": problems[:200], "problem_count": len(problems)}
    if docs:
        await db.databridge_documents.insert_many([dict(d) for d in docs])
    if body.save_mapping:
        await save_rule(body.client_id, "excel_mapping", kind + ("_return" if body.is_return else ""), {"mapping": {col: fld for fld, col in body.mapping.items()}},
                        current_user.id, label=(body.mapping_name or "").strip()[:60] or f"{kind} sheet columns")
    await db.databridge_files.delete_one({"id": body.upload_id})
    return {"dry_run": False, "summary": summary, "sample": sample, "problems": problems[:200], "problem_count": len(problems)}


# ---------------------------------------------------------------------------- masters (bulk ledgers and stock items)


@router.get("/masters/template")
async def masters_template(current_user: User = Depends(get_current_user)):
    require_use(current_user)
    return Response((await aside(dx.masters_template)), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": 'attachment; filename="Databridge ledgers and items template.xlsx"'})


async def _existing_names(client_id: str, finix_company_id: str = "") -> Dict[str, List[str]]:
    mine = await db.databridge_ledgers.find({"client_id": client_id}, {"_id": 0, "name": 1, "type": 1}).to_list(50000)
    ledgers = [m["name"] for m in mine if m.get("type") == "ledger"]
    items = [m["name"] for m in mine if m.get("type") == "item"]
    if finix_company_id:
        ledgers += [a["name"] for a in await db.chart_of_accounts.find({"company_id": finix_company_id}, {"_id": 0, "name": 1}).to_list(20000)]
        items += [a["name"] for a in await db.stock_items.find({"company_id": finix_company_id}, {"_id": 0, "name": 1}).to_list(20000)]
    return {"ledgers": ledgers, "items": items}


@router.post("/masters/check")
async def masters_check(file: UploadFile = File(...), client_id: str = Form(...), finix_company_id: str = Form(""),
                        current_user: User = Depends(get_current_user)):
    require_use(current_user)
    await get_client(current_user, client_id)
    contents = await read_upload(file, MAX_FILE_BYTES)
    if len(contents) > MAX_FILE_BYTES:
        raise HTTPException(413, "This file is too large.")
    try:
        got = await asyncio.to_thread(dx.read_masters_workbook, contents, file.filename or "masters.xlsx")
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    have = await _existing_names(client_id, finix_company_id)
    led = dx.check_ledger_rows(got["ledgers"], have["ledgers"], GROUPS.keys())
    itm = dx.check_item_rows(got["items"], have["items"])
    cnt = lambda rows, s: sum(1 for r in rows if r["status"] == s)             # noqa: E731
    return {"ledgers": led, "items": itm,
            "counts": {"new": cnt(led, "new") + cnt(itm, "new"), "exists": cnt(led, "exists") + cnt(itm, "exists"),
                       "fix": cnt(led, "fix") + cnt(itm, "fix")}}


class MastersCreate(BaseModel):
    client_id: str
    ledgers: List[Dict[str, Any]] = Field(default_factory=list)
    items: List[Dict[str, Any]] = Field(default_factory=list)
    finix_company_id: str = ""


@router.post("/masters/create")
async def masters_create(body: MastersCreate, current_user: User = Depends(get_current_user)):
    """Save the rows that passed the check. They then appear in every ledger drop-down and in the next Tally masters file."""
    require_use(current_user)
    await get_client(current_user, body.client_id)
    have = await _existing_names(body.client_id, body.finix_company_id)
    led = [r for r in dx.check_ledger_rows(body.ledgers, have["ledgers"], GROUPS.keys()) if r["status"] == "new"]
    itm = [r for r in dx.check_item_rows(body.items, have["items"]) if r["status"] == "new"]
    now = now_iso()
    docs = [{"id": uid(), "client_id": body.client_id, "type": "ledger", "name": r["name"].strip(), "group": r["group"],
             "gstin": r.get("gstin") or "", "created_by": current_user.id, "created_at": now, "exported": False} for r in led]
    docs += [{"id": uid(), "client_id": body.client_id, "type": "item", "name": r["name"].strip(), "unit": r["unit"],
              "hsn": r.get("hsn") or "", "gst_rate": r.get("gst_rate") or 0, "created_by": current_user.id, "created_at": now, "exported": False} for r in itm]
    if docs:
        await db.databridge_ledgers.insert_many(docs)
    finix_created = 0
    if body.finix_company_id and led:
        if not can_post_finix(current_user):
            raise HTTPException(403, "You do not have permission to add ledgers to Finix.")
        from backend.databridge_finix import GROUP_TYPES, _create_account
        for r in led:
            if r["group"] in ("Sundry Creditors", "Sundry Debtors"):
                from backend.party_ledgers import get_or_create_party_account
                await get_or_create_party_account(body.finix_company_id, "customer" if r["group"] == "Sundry Debtors" else "vendor",
                                                  r["name"], gstin=r.get("gstin") or None, created_by=str(current_user.id))
            else:
                typ, sub = GROUP_TYPES.get(r["group"], ("expense", "operating_expense"))
                await _create_account(body.finix_company_id, {"name": r["name"], "type": typ, "sub_type": sub}, str(current_user.id))
            finix_created += 1
    return {"ledgers_created": len(led), "items_created": len(itm), "skipped": len(body.ledgers) + len(body.items) - len(docs),
            "finix_created": finix_created}


@router.get("/masters")
async def masters_list(client_id: str = Query(...), kind: str = Query("ledger"), count_only: bool = Query(False), current_user: User = Depends(get_current_user)):
    require_use(current_user)
    await get_client(current_user, client_id)
    if count_only:
        return {"count": await db.databridge_ledgers.count_documents({"client_id": client_id})}
    rows = await db.databridge_ledgers.find({"client_id": client_id, "type": "item" if kind == "item" else "ledger"}, {"_id": 0}).sort("name", 1).to_list(20000)
    return {"rows": rows}


class MastersFile(BaseModel):
    client_id: str
    tally_company: str = ""
    only_new: bool = True


@router.post("/masters/tally-file")
async def masters_tally_file(body: MastersFile, current_user: User = Depends(get_current_user)):
    """A Tally 'All Masters' XML for the ledgers and stock items created in bulk. Marks them as exported."""
    require_use(current_user)
    client = await get_client(current_user, body.client_id)
    st = await get_settings(body.client_id)
    rows = await db.databridge_ledgers.find({"client_id": body.client_id}, {"_id": 0}).sort("name", 1).to_list(50000)
    if body.only_new:
        rows = [r for r in rows if not r.get("exported")]
    if not rows:
        raise HTTPException(400, "There is nothing new to put in a masters file. Create ledgers or stock items first.")
    led = [{"name": r["name"], "group": r["group"], **({"gstin": r["gstin"]} if r.get("gstin") else {}),
            **({"bill_wise": True} if r["group"] in ("Sundry Creditors", "Sundry Debtors") else {})} for r in rows if r.get("type") == "ledger"]
    itm = [{"name": r["name"], "unit": r.get("unit") or "Nos", "hsn": r.get("hsn") or "", "gst_rate": r.get("gst_rate") or 0} for r in rows if r.get("type") == "item"]
    m = dt.collect_masters([], extra_ledgers=led, extra_items=itm)
    out = dt.build_masters_xml(m, (body.tally_company or st["tally_company"] or "").strip())
    bad = dt.verify_xml(out["xml"])
    if bad:
        raise HTTPException(500, "The masters file failed its own check: " + bad[0])
    await db.databridge_ledgers.update_many({"id": {"$in": [r["id"] for r in rows]}}, {"$set": {"exported": True}})
    name = f"{safe_name(client.get('company_name') or 'Client')} Databridge masters.xml"
    return Response(out["xml"].encode("utf-8"), media_type="application/xml",
                    headers={"Content-Disposition": f'attachment; filename="{name}"', "X-Masters-Count": str(out["count"])})


# ---------------------------------------------------------------------------- export (Tally file or Finix entries)


class ExportRequest(BaseModel):
    client_id: str
    fy: str = ""
    source: str = "documents"                 # documents | bank
    kind: str = "purchase"                    # purchase | sales   (documents)
    ids: List[str] = Field(default_factory=list)
    statement_id: str = ""                    # bank
    target: str = "tally"                     # tally | finix
    fmt: str = "xml"                          # xml | register
    tally_company: str = ""
    tally_version: str = ""
    create_masters: bool = True
    with_register: bool = False
    finix_company_id: str = ""
    create_missing: bool = False
    test_first: bool = False
    include_exported: bool = False
    direct: bool = False                      # the OneNexa software puts it into Tally; see databridge_tally_send.py
    options: Dict[str, Any] = Field(default_factory=dict)


async def _prepare(req: ExportRequest, user: User) -> Dict[str, Any]:
    client = await get_client(user, req.client_id)
    fy = check_fy(req.fy)
    st = await get_settings(req.client_id)
    opts = {**st["options"], **{k: v for k, v in req.options.items() if k in dt.DEFAULT_OPTIONS and v is not None}}
    company = (req.tally_company or st["tally_company"] or "").strip()    # blank = whichever company is open in Tally
    vouchers: List[Dict[str, Any]] = []
    left: List[Dict[str, str]] = []
    warnings: List[str] = []
    sources: List[str] = []
    if req.source == "bank":
        if not req.statement_id:
            raise HTTPException(400, "Choose a bank statement.")
        from backend.databridge_bank import bank_vouchers_for
        s = await db.databridge_statements.find_one({"id": req.statement_id, "client_id": req.client_id}, {"_id": 0})
        if not s:
            raise HTTPException(404, "Statement not found.")
        vouchers, left = await bank_vouchers_for(req.statement_id, fy, req.include_exported)
    else:
        if not req.ids:
            raise HTTPException(400, "Select at least one document.")
        for i in req.ids[:5000]:
            d = await db.databridge_documents.find_one({"id": i, "client_id": req.client_id}, {"_id": 0})
            if not d:
                continue
            label = f"{d.get('party_name') or 'Unknown party'} / {d.get('invoice_no') or 'no number'}"
            if d.get("status") == "exported" and not req.include_exported:
                left.append({"id": i, "label": label, "reason": "already exported"})
                continue
            if d.get("status") != "ready":
                left.append({"id": i, "label": label, "reason": "still needs review"})
                continue
            v = dt.invoice_voucher(d, opts)
            v["_need_number"] = True
            probs = dt.check_voucher(v, fy)
            errs = [p for p in probs if p["severity"] == "error"]
            if errs:
                left.append({"id": i, "label": label, "reason": errs[0]["message"].split(": ", 1)[-1]})
                continue
            warnings += [p["message"] for p in probs if p["severity"] == "warn"]
            vouchers.append(v)
    warnings += dt.duplicate_numbers(vouchers)
    plan: Optional[Dict[str, Any]] = None
    finix_name = ""
    if req.target == "finix":
        if not can_post_finix(user):
            raise HTTPException(403, "You do not have permission to post entries in Finix.")
        if req.test_first:
            raise HTTPException(400, "'Test first' is for Tally files. For Finix, you can undo the whole batch instead.")
        from backend.quotations import get_companies
        comp = next((c for c in await get_companies(user) if c.get("id") == req.finix_company_id), None)
        if not comp:
            raise HTTPException(400, "Choose which company's books to post into.")
        finix_name = comp.get("name") or ""
        from backend.accounting_lock import active_lock_through, _coerce_date
        locked = await active_lock_through(req.finix_company_id)
        if locked is not None:
            keep = []
            for v in vouchers:
                d = _coerce_date(v["date"])
                if d is not None and d <= locked:
                    left.append({"id": v.get("source_id", ""), "label": f"{v.get('party')} / {v.get('number') or dt.fmt_dmy(v['date'])}",
                                 "reason": f"books are locked through {locked.strftime('%d-%m-%Y')}"})
                else:
                    keep.append(v)
            vouchers = keep
        from backend.databridge_finix import plan_accounts
        plan = await plan_accounts(req.finix_company_id, vouchers, req.create_missing)
    if req.direct:
        if req.target != "tally" or req.fmt != "xml":
            raise HTTPException(400, "Only Tally entries can be sent straight to Tally.")
        if req.test_first:
            raise HTTPException(400, "To try it out, open a test company in Tally and choose that one.")
        if not company:
            raise HTTPException(400, "Choose the company that is open in Tally.")
    if req.test_first:
        vouchers = vouchers[:TEST_COUNT]
    masters = dt.collect_masters(vouchers) if vouchers else {"ledgers": [], "units": [], "items": []}
    already, fresh = 0, None
    if req.target == "tally":
        from backend.databridge_tally_names import in_tally
        there = await in_tally(req.client_id)
        if there["ledger"] or there["item"]:
            keep_l = [x for x in masters["ledgers"] if x["name"].lower() not in there["ledger"]]
            keep_i = [x for x in masters["items"] if x["name"].lower() not in there["item"]]
            already = len(masters["ledgers"]) + len(masters["items"]) - len(keep_l) - len(keep_i)
            used = {x.get("unit") for x in keep_i}
            fresh = {"ledgers": keep_l, "items": keep_i, "units": [u for u in masters["units"] if u in used]}
    # a file must leave out what Tally had when its names were brought in; sent straight, Tally itself is asked at that moment
    masters, sent = fresh or masters, masters
    sources = [v.get("source_id", "") for v in vouchers]
    return {"client": client, "fy": fy, "opts": opts, "company": company, "vouchers": vouchers, "left": left, "warnings": warnings,
            "plan": plan, "finix_name": finix_name, "masters": masters, "masters_file": sent if req.direct else masters, "sources": sources, "already_in_tally": already,
            "total": round(sum(dt.r2(v.get("total")) for v in vouchers), 2)}


def _preview_payload(req: ExportRequest, p: Dict[str, Any]) -> Dict[str, Any]:
    by_type: Dict[str, int] = {}
    for v in p["vouchers"]:
        by_type[v["vtype"]] = by_type.get(v["vtype"], 0) + 1
    out: Dict[str, Any] = {
        "count": len(p["vouchers"]), "total": p["total"], "by_type": by_type, "left_out": p["left"][:300], "left_out_count": len(p["left"]),
        "warnings": p["warnings"][:50], "tally_company": p["company"], "files": [],
        "will_create": {"ledgers": len(p["masters"]["ledgers"]), "stock_items": len(p["masters"]["items"]), "units": len(p["masters"]["units"]), "names": [x["name"] for x in p["masters"]["ledgers"]][:60]},
        "already_in_tally": p.get("already_in_tally", 0),
    }
    if req.target == "tally" and req.fmt == "xml":
        if req.create_masters and (p["masters"]["ledgers"] or p["masters"]["items"]):
            out["files"].append({"kind": "masters", "label": "Masters file - import this first"})
        parts = dt.split_for_files(p["vouchers"])
        for n, part in enumerate(parts, 1):
            if part:
                out["files"].append({"kind": "vouchers", "label": f"Vouchers file{'' if len(parts) == 1 else f' {n} of {len(parts)}'} - {len(part)} vouchers"})
    if req.target == "finix" and p["plan"]:
        out["finix"] = {"company": p["finix_name"], "will_create_ledgers": [x["name"] for x in p["plan"]["to_create"]][:100],
                        "party_ledgers": [x["name"] for x in p["plan"]["party_ledgers"]][:100], "problems": p["plan"]["problems"][:50]}
    return out


@router.post("/export/preview")
async def export_preview(req: ExportRequest, current_user: User = Depends(get_current_user)):
    require_use(current_user)
    p = await _prepare(req, current_user)
    return _preview_payload(req, p)


def _file_name(client: str, fy: str, what: str, ext: str) -> str:
    return f"{safe_name(client)} {fy} {what}.{ext}"


@router.post("/export/run")
async def export_run(req: ExportRequest, current_user: User = Depends(get_current_user)):
    require_use(current_user)
    p = await _prepare(req, current_user)
    if not p["vouchers"]:
        raise HTTPException(400, "Nothing can be exported. Fix the entries listed under 'left out' first.")
    client_name = p["client"].get("company_name") or "Client"
    batch_id, now = uid(), now_iso()
    files: List[Dict[str, Any]] = []
    entry_ids: List[str] = []
    created_accounts: List[str] = []
    label = ("TEST " if req.test_first else "") + (req.kind if req.source == "documents" else "bank")

    if req.target == "finix":
        if p["plan"]["problems"]:
            raise HTTPException(400, p["plan"]["problems"][0])
        from backend.databridge_finix import post_vouchers
        entry_ids, created_accounts = await post_vouchers(req.finix_company_id, p["vouchers"], p["plan"], batch_id, current_user)
        if req.with_register:
            files.append({"name": _file_name(client_name, p["fy"], f"{label} register", "xlsx"), "kind": "register",
                          "bytes": (await aside(dt.build_register_xlsx, p["vouchers"], {"client": client_name, "fy": p["fy"], "title": "Databridge register"}))})
    else:
        if req.fmt == "xml":
            if req.create_masters and (p["masters_file"]["ledgers"] or p["masters_file"]["items"]):
                m = dt.build_masters_xml(p["masters_file"], p["company"])
                bad = dt.verify_xml(m["xml"])
                if bad:
                    raise HTTPException(500, "The masters file failed its own check: " + bad[0])
                files.append({"name": _file_name(client_name, p["fy"], f"{label} 1 masters", "xml"), "kind": "masters", "bytes": m["xml"].encode("utf-8"), "count": m["count"]})
            parts = dt.split_for_files(p["vouchers"])
            for n, part in enumerate(parts, 1):
                if not part:
                    continue
                vx = dt.build_vouchers_xml(part, p["company"], bool(p["opts"].get("bill_allocations")), p["opts"].get("voucher_number_mode", "invoice_no"))
                bad = dt.verify_xml(vx["xml"], len(part))
                if bad:
                    raise HTTPException(500, "A vouchers file failed its own check: " + bad[0])
                tag = f"2 vouchers" if len(parts) == 1 else f"2 vouchers part {n} of {len(parts)}"
                files.append({"name": _file_name(client_name, p["fy"], f"{label} {tag}", "xml"), "kind": "vouchers", "bytes": vx["xml"].encode("utf-8"), "count": vx["count"]})
        if req.fmt == "register" or req.with_register:
            files.append({"name": _file_name(client_name, p["fy"], f"{label} register", "xlsx"), "kind": "register",
                          "bytes": (await aside(dt.build_register_xlsx, p["vouchers"], {"client": client_name, "fy": p["fy"], "title": "Databridge register"}))})

    batch = {
        "id": batch_id, "client_id": req.client_id, "client_name": client_name, "fy": p["fy"], "source": req.source,
        "kind": req.kind if req.source == "documents" else "bank", "target": req.target, "fmt": req.fmt, "test": bool(req.test_first),
        "count": len(p["vouchers"]), "total": p["total"], "tally_company": p["company"], "tally_version": req.tally_version,
        "finix_company_id": req.finix_company_id if req.target == "finix" else "", "finix_company_name": p["finix_name"],
        "entry_ids": entry_ids, "created_account_ids": created_accounts, "source_ids": p["sources"],
        **({"direct": True, "sent_order": p["sources"]} if req.direct else {}),
        "files": [{"name": f["name"], "kind": f["kind"], "size": len(f["bytes"]), "count": f.get("count")} for f in files],
        "left_out": p["left"][:500], "warnings": p["warnings"][:100], "status": "active", "created_by": current_user.id,
        "created_by_name": getattr(current_user, "full_name", "") or getattr(current_user, "name", "") or "", "created_at": now,
        "will_create": {"ledgers": len(p["masters"]["ledgers"]), "stock_items": len(p["masters"]["items"])},
    }
    await db.databridge_batches.insert_one(dict(batch))
    for f in files:
        await db.databridge_files.insert_one({"id": uid(), "batch_id": batch_id, "client_id": req.client_id, "purpose": "export",
                                              "name": f["name"], "content": Binary(f["bytes"]), "created_at": now})
    if not req.test_first and p["sources"]:
        mark = {"batch_id": batch_id, "target": req.target, "at": now}
        if req.source == "bank":
            await db.databridge_bank_lines.update_many({"id": {"$in": p["sources"]}}, {"$set": {"exported": True}, "$push": {"exports": mark}})
        else:
            await db.databridge_documents.update_many({"id": {"$in": p["sources"]}}, {"$set": {"status": "exported", "updated_at": now}, "$push": {"exports": mark}})
    batch.pop("_id", None)
    return {"batch": batch, "preview": _preview_payload(req, p)}


# ---------------------------------------------------------------------------- batches (Export history)


async def _batch_or_404(user: User, batch_id: str) -> Dict[str, Any]:
    b = await db.databridge_batches.find_one({"id": batch_id}, {"_id": 0})
    if not b:
        raise HTTPException(404, "Export not found.")
    await get_client(user, b["client_id"])
    return b


@router.get("/batches")
async def list_batches(client_id: str = Query(...), page: int = Query(1, ge=1), page_size: int = Query(30, ge=1, le=100),
                       current_user: User = Depends(get_current_user)):
    require_use(current_user)
    await get_client(current_user, client_id)
    rows = await db.databridge_batches.find({"client_id": client_id}, {"_id": 0, "entry_ids": 0, "source_ids": 0, "sent_order": 0}).sort("created_at", -1).skip((page - 1) * page_size).limit(page_size).to_list(page_size)
    for r in rows:
        if r.get("tally"):                                          # counts are enough for the list
            r["tally"] = {"done": len(r["tally"].get("done") or []), "failed": len(r["tally"].get("failed") or []), "unsure": len(r["tally"].get("unsure") or []),
                          "company": r["tally"].get("company") or "", "at": r["tally"].get("at")}
    posted = [r for r in rows if r["target"] == "finix" and r["status"] == "active"]
    if posted:
        from backend.databridge_finix import undo_checks
        full = {b["id"]: b async for b in db.databridge_batches.find(
            {"id": {"$in": [r["id"] for r in posted]}}, {"_id": 0, "id": 1, "entry_ids": 1, "finix_company_id": 1})}
        for r, why in zip(posted, await undo_checks([full[r["id"]] for r in posted])):
            r["undo_blocked"] = why
    return {"batches": rows, "total": await db.databridge_batches.count_documents({"client_id": client_id})}


@router.get("/batches/{batch_id}/file")
async def batch_file(batch_id: str, name: str = Query(...), current_user: User = Depends(get_current_user)):
    require_use(current_user)
    await _batch_or_404(current_user, batch_id)
    f = await db.databridge_files.find_one({"batch_id": batch_id, "name": name}, {"_id": 0})
    if not f:
        raise HTTPException(404, "File not found.")
    mime = "application/xml" if name.endswith(".xml") else "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    return Response(bytes(f["content"]), media_type=mime, headers={"Content-Disposition": f'attachment; filename="{safe_name(name)}"'})


@router.get("/batches/{batch_id}/zip")
async def batch_zip(batch_id: str, current_user: User = Depends(get_current_user)):
    require_use(current_user)
    b = await _batch_or_404(current_user, batch_id)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for f in await db.databridge_files.find({"batch_id": batch_id}, {"_id": 0}).to_list(50):
            z.writestr(f["name"], bytes(f["content"]))
    return Response(buf.getvalue(), media_type="application/zip",
                    headers={"Content-Disposition": f'attachment; filename="{safe_name(b["client_name"])} {b["fy"]} Databridge export.zip"'})


async def _release_sources(b: Dict[str, Any]) -> None:
    """Give the documents or bank lines of a batch back, so they can be edited and exported again."""
    ids = b.get("source_ids") or []
    if not ids or b.get("test"):
        return
    if b["source"] == "bank":
        await db.databridge_bank_lines.update_many({"id": {"$in": ids}}, {"$set": {"exported": False}, "$pull": {"exports": {"batch_id": b["id"]}}})
    else:
        await db.databridge_documents.update_many({"id": {"$in": ids}}, {"$set": {"status": "ready", "updated_at": now_iso()},
                                                                         "$pull": {"exports": {"batch_id": b["id"]}}})


@router.post("/batches/{batch_id}/undo")
async def undo_batch(batch_id: str, current_user: User = Depends(get_current_user)):
    """Take a Finix batch out of the books again. Refused when the books are locked over it or the entries were corrected."""
    require_use(current_user)
    b = await _batch_or_404(current_user, batch_id)
    if b["target"] != "finix":
        raise HTTPException(400, "Only Finix batches can be undone. For a Tally file, use 'Re-open for editing'.")
    if b["status"] != "active":
        raise HTTPException(409, "This batch was already undone.")
    if not can_post_finix(current_user):
        raise HTTPException(403, "You do not have permission to change entries in Finix.")
    from backend.databridge_finix import undo_batch as _undo
    removed = await _undo(b, current_user)
    await _release_sources(b)
    await db.databridge_batches.update_one({"id": batch_id}, {"$set": {"status": "undone", "undone_at": now_iso(), "undone_by": current_user.id}})
    return {"undone": True, "entries_removed": removed}


@router.post("/batches/{batch_id}/reopen")
async def reopen_batch(batch_id: str, current_user: User = Depends(get_current_user)):
    """Release the documents or lines of a Tally batch for editing. This does not touch Tally: delete what you imported there yourself."""
    require_use(current_user)
    b = await _batch_or_404(current_user, batch_id)
    if b["target"] != "tally":
        raise HTTPException(400, "A Finix batch is taken back with Undo.")
    if b["status"] != "active":
        raise HTTPException(409, "This batch is already re-opened.")
    await _release_sources(b)
    await db.databridge_batches.update_one({"id": batch_id}, {"$set": {"status": "reopened", "reopened_at": now_iso(), "reopened_by": current_user.id}})
    return {"reopened": True}
