"""GST Sphere — GSTR-9 / GSTR-9C API (/api/gst-annual).

Storage (all company-scoped through the tenant layer):
    gst_annual_returns   one workspace per GSTIN + financial year (setup, overrides, reasons, last snapshot)
    gst_annual_docs      one per uploaded document (type, periods, counts, checksum; no raw file is kept)
    gst_annual_records   normalised records in chunks of 2,000 (documents can hold 100k+ invoices)
    gst_annual_audit     append-only trail of uploads, AI decisions and every manual change
"""
from __future__ import annotations

import asyncio
import io
import json
import logging
import re
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Body, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from backend.dependencies import db, get_current_user
from backend.models import User

from . import engine as E
from . import exports as X
from . import parsers as P
from . import tables as T
from backend.upload_limits import read_upload
from backend.request_speed import aside

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/gst-annual", tags=["GST Sphere — GSTR-9 / 9C"])
CHUNK = 2000
STATUSES = ("Draft", "In review", "Reviewed", "Filed")
MAX_UPLOAD = 80 * 1024 * 1024


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _uname(u: User) -> str:
    return getattr(u, "full_name", None) or getattr(u, "email", None) or str(u.id)


async def _audit(rid: str, user: User, action: str, **detail):
    await db.gst_annual_audit.insert_one({"id": str(uuid.uuid4()), "return_id": rid, "at": _now(), "user_id": str(user.id),
                                          "user_name": _uname(user), "action": action, **detail})


async def _get(rid: str) -> dict:
    doc = await db.gst_annual_returns.find_one({"id": rid}, {"_id": 0})
    if not doc:
        raise HTTPException(404, "Annual return not found.")
    return doc


class ReturnIn(BaseModel):
    client_id: Optional[str] = None
    legal_name: str = ""
    trade_name: str = ""
    gstin: str
    pan: str = ""
    fy: str
    aggregate_turnover: float = 0
    registration_type: str = "Regular"
    notes: str = ""
    address: str = ""
    email: str = ""
    phone: str = ""
    settings: Dict[str, Any] = {}


@router.get("/returns")
async def list_returns(current_user: User = Depends(get_current_user)):
    rows = await db.gst_annual_returns.find({}, {"_id": 0, "overrides": 0, "class_overrides": 0}).sort("updated_at", -1).to_list(500)
    return rows


async def open_or_create_return(body: "ReturnIn", user: Any) -> tuple:
    """(return, created). One workspace per GSTIN + FY: an existing one is returned untouched."""
    gstin = P.clean_gstin(body.gstin)
    if not P.gstin_ok(gstin):
        raise HTTPException(400, f"'{body.gstin}' is not a valid GSTIN.")
    fy = body.fy.strip()
    if not re.match(r"^\d{4}-\d{2}$", fy):
        raise HTTPException(400, "Financial year must look like 2025-26.")
    existing = await db.gst_annual_returns.find_one({"gstin": gstin, "fy": fy}, {"_id": 0})
    if existing:
        return existing, False
    rid = str(uuid.uuid4())
    doc = {"id": rid, **body.model_dump(), "gstin": gstin, "fy": fy, "pan": body.pan or gstin[2:12],
           "state": P.STATE_CODES.get(gstin[:2], ""), "status": "Draft", "overrides": {}, "class_overrides": {},
           "reasons": {}, "created_at": _now(), "updated_at": _now(), "created_by": str(user.id), "snapshot": None}
    doc["settings"] = E.settings_of(doc)
    await db.gst_annual_returns.insert_one(dict(doc))
    await _audit(rid, user, "create", detail=f"{gstin} FY {fy}")
    doc.pop("_id", None)
    return doc, True


@router.post("/returns")
async def create_return(body: ReturnIn, current_user: User = Depends(get_current_user)):
    doc, created = await open_or_create_return(body, current_user)
    if not created:
        raise HTTPException(409, {"message": f"An annual return for {doc['gstin']} / FY {doc['fy']} already exists.", "existing_id": doc["id"]})
    from .connector import file_inbox_into   # returns already captured from the portal join the new workspace
    doc["from_inbox"] = (await file_inbox_into(doc, current_user))["added"]
    return doc


@router.get("/returns/{rid}")
async def get_return(rid: str, current_user: User = Depends(get_current_user)):
    doc = await _get(rid)
    doc["documents"] = await db.gst_annual_docs.find({"return_id": rid}, {"_id": 0, "meta": 0}).sort("uploaded_at", 1).to_list(500)
    others = await db.gst_annual_returns.find({"pan": doc.get("pan"), "fy": doc["fy"], "id": {"$ne": rid}},
                                              {"_id": 0, "id": 1, "gstin": 1, "state": 1, "snapshot": 1}).to_list(50)
    doc["same_pan"] = others
    return doc


@router.patch("/returns/{rid}")
async def update_return(rid: str, body: Dict[str, Any] = Body(...), current_user: User = Depends(get_current_user)):
    await _get(rid)
    allowed = {"legal_name", "trade_name", "aggregate_turnover", "registration_type", "notes", "status", "client_id", "pan_share",
               "address", "email", "phone", "settings", "assignee_id", "assignee_name"}
    upd = {k: v for k, v in body.items() if k in allowed}
    if "settings" in upd:
        upd["settings"] = E.settings_of({"settings": upd["settings"] if isinstance(upd["settings"], dict) else {}})
    if "status" in upd and upd["status"] not in STATUSES:
        raise HTTPException(400, "Unknown status.")
    upd["updated_at"] = _now()
    await db.gst_annual_returns.update_one({"id": rid}, {"$set": upd})
    await _audit(rid, current_user, "update_setup", detail=json.dumps({k: v for k, v in upd.items() if k != "updated_at"}, default=str))
    return await get_return(rid, current_user)


@router.delete("/returns/{rid}")
async def delete_return(rid: str, current_user: User = Depends(get_current_user)):
    await _get(rid)
    for coll in ("gst_annual_records", "gst_annual_docs", "gst_annual_audit"):
        await db[coll].delete_many({"return_id": rid})
    await db.gst_annual_returns.delete_one({"id": rid})
    return {"deleted": True}


@router.post("/returns/{rid}/purge")
async def purge_return(rid: str, current_user: User = Depends(get_current_user)):
    """One-click purge after filing: deletes every uploaded record, keeps the final figures and the audit trail."""
    ret = await _get(rid)
    n = (await db.gst_annual_records.delete_many({"return_id": rid})).deleted_count
    await db.gst_annual_docs.update_many({"return_id": rid}, {"$set": {"purged": True, "purged_at": _now()}})
    await db.gst_annual_returns.update_one({"id": rid}, {"$set": {"purged_at": _now(), "updated_at": _now()}})
    await _audit(rid, current_user, "purge", detail=f"{n} record chunks deleted; final figures kept (status {ret.get('status')})")
    return {"purged": True}


# ── documents ────────────────────────────────────────────────────────────────


async def _store_doc(rid: str, parsed: dict, user: User, source: str = "upload") -> dict:
    did = str(uuid.uuid4())
    records = parsed.pop("records", [])
    meta = parsed.get("meta") or {}
    periods = {r.get("period") for r in records if r.get("period")}
    for p in meta.get("periods") or []:
        periods.add(p.get("period") if isinstance(p, dict) else p)
    periods = sorted(p for p in periods if p)
    doc = {"id": did, "return_id": rid, "filename": parsed["filename"], "checksum": parsed["checksum"], "size": parsed["size"],
           "doc_type": parsed["doc_type"], "label": parsed.get("label"), "warnings": parsed.get("warnings", []),
           "record_count": len(records), "periods": periods, "meta": meta, "source": source,
           "uploaded_at": _now(), "uploaded_by": _uname(user)}
    if len(json.dumps(meta, default=str)) > 4_000_000:
        doc["meta"] = {k: v for k, v in meta.items() if k not in ("text",)}
    await db.gst_annual_docs.insert_one(dict(doc))
    for i in range(0, len(records), CHUNK):
        await db.gst_annual_records.insert_one({"id": f"{did}:{i // CHUNK}", "return_id": rid, "doc_id": did, "seq": i // CHUNK,
                                                "records": records[i:i + CHUNK]})
    doc.pop("_id", None)
    doc["meta"] = {k: v for k, v in (doc.get("meta") or {}).items() if k in ("periods", "figures", "multiplier", "columns", "nil", "sources", "previous_year", "units", "unit", "unit_source", "sales", "totals")}
    return doc


# One GST file parse at a time across the server: PDF/ZIP parsing is memory-heavy, and two large uploads at
# once could push a small instance over its memory limit.
_PARSE_LOCK = asyncio.Lock()


_HEAVY_EXT = (".pdf", ".zip", ".rar", ".7z", ".tar", ".tgz", ".gz")


def _parse_and_release(filename: str, content: bytes, hint: Optional[str], unit: Optional[float] = None) -> List[dict]:
    from . import portal_files as PF
    heavy = (filename or "").lower().endswith(_HEAVY_EXT) or content[:5] == b"%PDF-" or content[:2] == b"PK" \
        or content[:4] == b"Rar!" or len(content) > 2_000_000
    try:
        return list(P.parse_file(filename, content, hint, unit=unit))
    finally:
        if heavy:  # only PDFs / archives / big files leave a large freed heap behind
            PF.release_memory()


async def _parse_off_loop(filename: str, content: bytes, hint: Optional[str], unit: Optional[float] = None) -> List[dict]:
    """Parse in a worker thread so a long PDF/ZIP upload never freezes the server for everyone else
    (logins and other pages keep answering while a GSTR file is being read)."""
    async with _PARSE_LOCK:
        return await asyncio.to_thread(_parse_and_release, filename, content, hint, unit)


_UNIT_CHOICES = {"rupees": 1.0, "hundreds": 1e2, "thousands": 1e3, "lakhs": 1e5, "millions": 1e6, "crores": 1e7}


def unit_from_choice(value: Optional[str]) -> Optional[float]:
    """The unit picked on the upload screen ("rupees", "hundreds", …) as a multiplier; empty / "auto" = read it from the file."""
    v = (value or "").strip().lower()
    if v in ("", "auto", "detect"):
        return None
    if v in _UNIT_CHOICES:
        return _UNIT_CHOICES[v]
    raise HTTPException(400, "Unit must be one of: auto, rupees, hundreds, thousands, lakhs, millions, crores.")


async def ingest(rid: str, items: List[tuple], user: Any, hint: Optional[str] = None, source: str = "upload",
                 reject_other_gstin: bool = False, unit: Optional[float] = None) -> List[dict]:
    """Parse and store files for one return. *items* are (filename, bytes). Used by uploads, the browser
    connector, the GSP fetch and bulk ZIP routing, so every route behaves the same (dedup by checksum,
    GSTIN check, audit trail)."""
    ret = await _get(rid)
    hint = hint if hint in P.DOC_TYPES and hint != "UNKNOWN" else None
    existing = {d["checksum"] for d in await db.gst_annual_docs.find({"return_id": rid, "purged": {"$ne": True}}, {"checksum": 1}).to_list(5000)}
    out = []
    for filename, content in items:
        if len(content) > MAX_UPLOAD:
            out.append({"filename": filename, "doc_type": "UNKNOWN", "warnings": ["File is larger than 80 MB."]})
            continue
        for parsed in await _parse_off_loop(filename or "file", content, hint, unit):
            if parsed["checksum"] in existing:
                out.append({"filename": parsed["filename"], "doc_type": parsed["doc_type"], "label": parsed.get("label"),
                            "duplicate": True, "warnings": ["Already uploaded (same file)."]})
                continue
            gst_warn = _gstin_warning(parsed, ret["gstin"])
            if gst_warn and reject_other_gstin:
                out.append({"filename": parsed["filename"], "doc_type": parsed["doc_type"], "label": parsed.get("label"),
                            "rejected": True, "warnings": [gst_warn + " Not added."]})
                continue
            existing.add(parsed["checksum"])
            if gst_warn:
                parsed.setdefault("warnings", []).append(gst_warn)
            stored = await _store_doc(rid, parsed, user, source)
            await _audit(rid, user, "upload", detail=f"{stored['filename']} → {stored['label']} ({stored['record_count']} records, {source})")
            out.append(stored)
    await db.gst_annual_returns.update_one({"id": rid}, {"$set": {"updated_at": _now()}})
    return out


@router.post("/returns/{rid}/upload")
async def upload(rid: str, files: List[UploadFile] = File(...), doc_type: str = Form(""), unit: str = Form(""),
                 current_user: User = Depends(get_current_user)):
    chosen = unit_from_choice(unit)
    items = [(f.filename or "file", await read_upload(f, MAX_UPLOAD)) for f in files]
    return {"documents": await ingest(rid, items, current_user, doc_type, unit=chosen)}


def _gstin_warning(parsed: dict, gstin: str) -> Optional[str]:
    meta = parsed.get("meta") or {}
    own = meta.get("gstin")
    if own and own != gstin:
        return f"This file belongs to GSTIN {own}, not {gstin}."
    return None


@router.delete("/returns/{rid}/docs/{did}")
async def delete_doc(rid: str, did: str, current_user: User = Depends(get_current_user)):
    doc = await db.gst_annual_docs.find_one({"id": did, "return_id": rid}, {"_id": 0, "filename": 1})
    if not doc:
        raise HTTPException(404, "Document not found.")
    await db.gst_annual_records.delete_many({"doc_id": did})
    await db.gst_annual_docs.delete_one({"id": did})
    await _audit(rid, current_user, "delete_document", detail=doc.get("filename"))
    return {"deleted": True}


@router.get("/sessions")
async def gst_sphere_sessions(gstin: str = "", current_user: User = Depends(get_current_user)):
    q = {"client_gstin": gstin} if gstin else {}
    rows = await db.gst_reconciliation_sessions.find(q, {"_id": 0, "id": 1, "period": 1, "client_name": 1, "client_gstin": 1,
                                                         "created_at": 1, "summary": 1}).sort("created_at", -1).to_list(200)
    return rows


def _from_session_record(r: dict, src: str, period: str) -> dict:
    t = r.get("portal") if isinstance(r.get("portal"), dict) and "gstin" in r.get("portal", {}) else r
    return P._rec(src, period=period, gstin=P.clean_gstin(t.get("gstin")), name=t.get("tradeOrLegalName") or "",
                  inv_no=t.get("invoiceNoRaw") or t.get("invoiceNo"), date=P.parse_date(t.get("invoiceDate")),
                  txval=t.get("taxableValue"), iamt=t.get("igst"), camt=t.get("cgst"), samt=t.get("sgst"), csamt=t.get("cess"),
                  rate=t.get("rate"), pos=str(t.get("placeOfSupply") or ""), rcm=str(t.get("reverseCharge") or "N").upper().startswith("Y"),
                  doc="CN" if "credit" in str(t.get("invoiceType") or "").lower() else "INV",
                  itc_type=t.get("itcAvailability") or "", ledger=t.get("ledger") or "")


@router.post("/returns/{rid}/link-session")
async def link_session(rid: str, body: Dict[str, Any] = Body(...), current_user: User = Depends(get_current_user)):
    """Use a saved GST Sphere Books vs GSTR-2B reconciliation as GSTR-2B + purchase register."""
    await _get(rid)
    sess = await db.gst_reconciliation_sessions.find_one({"id": body.get("session_id")}, {"_id": 0})
    if not sess:
        raise HTTPException(404, "Session not found.")
    full = sess.get("full_result") or {}
    period = P.period_from(sess.get("period")) or ""
    portal, books = [], []
    for row in full.get("matched", []) + full.get("mismatch", []):
        if isinstance(row.get("portal"), dict):
            portal.append(_from_session_record(row["portal"].get("portal") or row["portal"], "gstr2b", period))
        if isinstance(row.get("books"), dict):
            books.append(_from_session_record(row["books"], "books_purchase", period))
    portal += [_from_session_record(r.get("portal") or r, "gstr2b", period) for r in full.get("portalOnly", [])]
    books += [_from_session_record(r.get("books") or r, "books_purchase", period) for r in full.get("booksOnly", [])]
    if not portal and not books:
        raise HTTPException(400, "That session has no invoice detail saved.")
    name = f"GST Sphere session {sess.get('period') or ''} ({sess.get('client_name') or ''})".strip()
    stored = []
    for kind, recs in (("GSTR2B_JSON", portal), ("PURCHASE_REGISTER", books)):
        if recs:
            parsed = {"filename": name, "checksum": f"session:{sess['id']}:{kind}", "size": 0, "doc_type": kind,
                      "label": P.DOC_LABELS[kind] + " — from GST Sphere", "records": recs, "meta": {"periods": [period] if period else []},
                      "warnings": [] if period else ["The session has no period; GSTR-2B period could not be set."]}
            if await db.gst_annual_docs.find_one({"return_id": rid, "checksum": parsed["checksum"]}, {"_id": 1}):
                continue
            stored.append(await _store_doc(rid, parsed, current_user, source="gst_sphere_session"))
    await _audit(rid, current_user, "link_session", detail=name)
    return {"documents": stored}


# ── compute ──────────────────────────────────────────────────────────────────


async def _load_docs(rid: str) -> List[dict]:
    docs = await db.gst_annual_docs.find({"return_id": rid, "purged": {"$ne": True}}, {"_id": 0}).to_list(1000)
    chunks: Dict[str, List[dict]] = {}
    async for ch in db.gst_annual_records.find({"return_id": rid}, {"_id": 0, "doc_id": 1, "seq": 1, "records": 1}).sort("seq", 1):
        chunks.setdefault(ch["doc_id"], []).extend(ch.get("records") or [])
    for d in docs:
        d["records"] = chunks.get(d["id"], [])
    return docs


async def _compute(ret: dict) -> Dict[str, Any]:
    docs = await _load_docs(ret["id"])
    ds = E.build_dataset(docs, ret["fy"])
    turnover = float(ret.get("aggregate_turnover") or 0)
    cls = E.classify_purchases(ds, ret.get("class_overrides") or {})
    r37 = E.rule37(ds)
    st = E.settings_of(ret)
    rec_out, rec_in = E.outward(ds, st), E.inward(ds, st)
    ov = {k.replace("~", "."): v for k, v in (ret.get("overrides") or {}).items()}
    overrides9 = {k[6:]: v for k, v in ov.items() if k.startswith("gstr9|")}
    overrides9c = {k[7:]: v for k, v in ov.items() if k.startswith("gstr9c|")}
    # Rule 42 needs the turnover split; take it from a first pass of Table 5
    pre = T.build_gstr9(ds, cls, r37, {"rule42": E.zero(), "rule43": E.zero()}, overrides9)
    exempt = pre.f("5D", "txval") + pre.f("5E", "txval") + pre.f("5F", "txval")
    r4243 = E.rule42_43(ds, cls, {"exempt": exempt, "total": pre.f("5N", "txval")})
    g9 = T.build_gstr9(ds, cls, r37, r4243, overrides9)
    g9c = T.build_gstr9c(ds, g9, cls, overrides9c)
    hsn = T.hsn_tables(ds)
    if not turnover:
        turnover = g9.f("5N", "txval")
    hsn_val = E.hsn_checks(hsn["17"] + hsn["18"], turnover, "17/18")
    reasons = ret.get("reasons") or {}
    risk = E.risk_checks(g9.rows, g9c.rows, ds, rec_out, rec_in, cls, r37, hsn_val, turnover, reasons)
    br = T.bridge(ds, g9, g9c, rec_out, rec_in, cls)
    needs_9c = turnover > 5e7
    validation = X.validate(g9, g9c, ret["gstin"], hsn, hsn_val["required_digits"], needs_9c, reasons)
    validation["warnings"].extend(X.source_warnings(ds, hsn, g9))
    return {"ds": ds, "cls": cls, "r37": r37, "r4243": r4243, "rec_out": rec_out, "rec_in": rec_in, "g9": g9, "g9c": g9c,
            "hsn": hsn, "hsn_val": hsn_val, "risk": risk, "bridge": br, "validation": validation, "turnover": turnover, "needs_9c": needs_9c}


def _form_out(F: T.Form) -> List[dict]:
    return [F.rows[r] for r in F.order]


def _doc_summary(ds: dict) -> Dict[str, Any]:
    fy: E.FY = ds["fy"]
    return {"gstr1_records": len(ds["gstr1"]), "gstr1_periods": ds["gstr1_periods"],
            "gstr3b_periods": sorted(p for p in ds["gstr3b"] if fy.period_in_fy(p)),
            "gstr2b_records": len(ds["gstr2b"]), "sales_records": len(ds["sales"]), "purchase_records": len(ds["purchases"]),
            "tb_ledgers": len(ds["tb"]), "assets": len(ds["assets"]), "fs": ds["fs"],
            "missing_gstr1": [m for m in fy.months() if m not in ds["gstr1_periods"]] if ds["gstr1"] else fy.months(),
            "missing_gstr3b": [m for m in fy.months() if m not in ds["gstr3b"]],
            "gstr1_from_pdf": [m for m in fy.months() if m in (ds.get("g1_summary_periods") or [])],
            "gstr3b_from_pdf": [m for m in fy.months() if m in (ds.get("g3b_pdf_periods") or [])]}


REASON_ROWS = {"6": "5R", "8": "7G", "10": "9R", "13": "12F", "15": "14T"}


def _open_items(ret: dict, c: dict) -> dict:
    """Counts the bulk board shows without recomputing: reasons still to give, suppliers to chase."""
    reasons = ret.get("reasons") or {}
    pending = [t for t, row in REASON_ROWS.items() if abs(c["g9c"].f(row, "amount") if row != "9R" else
               sum(c["g9c"].f("9R", k) for k in E.TAX)) >= 1 and not reasons.get(t)]
    missing_in_2b = {r["gstin"] for r in c["rec_in"]["rows"] if r["status"] in ("books_only", "mismatch") and r.get("gstin")}
    return {"reasons_pending": pending, "suppliers_to_chase": len(missing_in_2b),
            "match_out": c["rec_out"]["counts"].get("match_rate"), "match_in": c["rec_in"]["counts"].get("match_rate")}


async def compute_and_snapshot(ret: dict) -> tuple:
    c = await _compute(ret)
    snapshot = {"computed_at": _now(), "risk_score": c["risk"]["score"], "risk_level": c["risk"]["level"],
                "turnover": E.r2(c["g9"].f("5N", "txval")), "tax_payable": E.r2(sum(c["g9"].f("4N", k) for k in E.TAX)),
                "net_itc": E.r2(sum(c["g9"].f("7J", k) for k in E.TAX)), "unreconciled_turnover": E.r2(c["g9c"].f("5R", "amount")),
                "unreconciled_itc": E.r2(c["g9c"].f("12F", "amount")), "errors": len(c["validation"]["errors"]),
                "warnings": len(c["validation"]["warnings"]), **_open_items(ret, c)}
    await db.gst_annual_returns.update_one({"id": ret["id"]}, {"$set": {"snapshot": snapshot}})
    return c, snapshot


@router.get("/returns/{rid}/compute")
async def compute(rid: str, current_user: User = Depends(get_current_user)):
    ret = await _get(rid)
    c, snapshot = await compute_and_snapshot(ret)
    lite = lambda rows: rows[:1500]  # noqa: E731
    return {
        "return": {k: v for k, v in ret.items() if k not in ("overrides", "class_overrides")},
        "sources": _doc_summary(c["ds"]),
        "gstr9": _form_out(c["g9"]), "gstr9c": _form_out(c["g9c"]),
        "outward": {**{k: v for k, v in c["rec_out"].items() if k not in ("rows", "spillover")}, "rows": lite(c["rec_out"]["rows"]),
                    "spillover": c["rec_out"]["spillover"][:300], "total_rows": len(c["rec_out"]["rows"])},
        "inward": {**{k: v for k, v in c["rec_in"].items() if k != "rows"}, "rows": lite(c["rec_in"]["rows"]), "total_rows": len(c["rec_in"]["rows"])},
        "classification": {**{k: v for k, v in c["cls"].items() if k != "lines"}, "lines": c["cls"]["lines"][:3000]},
        "rule37": c["r37"], "rule42_43": c["r4243"], "hsn": c["hsn"], "hsn_validation": c["hsn_val"],
        "risk": c["risk"], "bridge": c["bridge"], "reasons": ret.get("reasons") or {}, "validation": c["validation"],
        "aggregate_turnover": c["turnover"], "needs_9c": c["needs_9c"], "snapshot": snapshot,
        "col_labels": T.COL_LABELS,
    }


@router.get("/returns/{rid}/late-fee")
async def late_fee(rid: str, filed_on: Optional[str] = None, state_turnover: Optional[float] = None,
                   current_user: User = Depends(get_current_user)):
    """Late fee for GSTR-9 if filed on `filed_on` (default: today). Informational: enter the figure in Table 9."""
    from datetime import date as _date
    from . import late_fee as LF
    ret = await _get(rid)
    try:
        when = _date.fromisoformat(filed_on) if filed_on else _date.today()
    except ValueError:
        raise HTTPException(400, "filed_on must be YYYY-MM-DD")
    fy = E.FY(ret["fy"])
    return LF.compute_late_fee(float(ret.get("aggregate_turnover") or 0), state_turnover, LF.due_date_for(fy.end.year), when)


# ── review actions ───────────────────────────────────────────────────────────


class CellIn(BaseModel):
    form: str
    row: str
    col: str
    value: Optional[float] = None    # None clears the override
    reason: str = ""


@router.put("/returns/{rid}/cells")
async def set_cell(rid: str, body: CellIn, current_user: User = Depends(get_current_user)):
    ret = await _get(rid)
    if body.form not in ("gstr9", "gstr9c"):
        raise HTTPException(400, "Unknown form.")
    if not re.fullmatch(r"[\w\-]+", body.row) or not re.fullmatch(r"[\w]+", body.col):
        raise HTTPException(400, "Unknown cell.")
    key = f"{body.form}|{body.row}~{body.col}"   # MongoDB field names cannot contain "."
    old = (ret.get("overrides") or {}).get(key)
    if body.value is None:
        await db.gst_annual_returns.update_one({"id": rid}, {"$unset": {f"overrides.{key}": ""}, "$set": {"updated_at": _now()}})
    else:
        await db.gst_annual_returns.update_one({"id": rid}, {"$set": {f"overrides.{key}": float(body.value), "updated_at": _now()}})
    await _audit(rid, current_user, "override" if body.value is not None else "clear_override", form=body.form, row=body.row,
                 col=body.col, old=old, new=body.value, reason=body.reason)
    return {"ok": True}


@router.put("/returns/{rid}/classification")
async def set_classification(rid: str, body: Dict[str, Any] = Body(...), current_user: User = Depends(get_current_user)):
    await _get(rid)
    line, typ = str(body.get("line_id") or ""), body.get("itc_type")
    if typ not in ("ip", "cg", "is", None):
        raise HTTPException(400, "ITC type must be ip, cg or is.")
    if typ is None:
        await db.gst_annual_returns.update_one({"id": rid}, {"$unset": {f"class_overrides.{line}": ""}})
    else:
        await db.gst_annual_returns.update_one({"id": rid}, {"$set": {f"class_overrides.{line}": typ, "updated_at": _now()}})
    await _audit(rid, current_user, "classify", row=line, new=typ, reason="manual")
    return {"ok": True}


@router.post("/returns/{rid}/ai/classify")
async def ai_classify(rid: str, current_user: User = Depends(get_current_user)):
    ret = await _get(rid)
    docs = await _load_docs(rid)
    ds = E.build_dataset(docs, ret["fy"])
    cls = E.classify_purchases(ds, ret.get("class_overrides") or {})
    found = await E.ai_classify(cls["lines"])
    if not found and cls["low_confidence"]:
        raise HTTPException(503, "AI classification is not available (no AI key configured or the service did not answer). Rule-based classification is still applied.")
    keep = {k: v for k, v in found.items() if k not in (ret.get("class_overrides") or {})}
    if keep:
        await db.gst_annual_returns.update_one({"id": rid}, {"$set": {**{f"class_overrides.{k}": v for k, v in keep.items()}, "updated_at": _now()}})
    await _audit(rid, current_user, "ai_classify", detail=f"{len(keep)} line(s) classified by AI", new=len(keep))
    return {"classified": len(keep)}


@router.post("/returns/{rid}/ai/hsn")
async def ai_hsn(rid: str, current_user: User = Depends(get_current_user)):
    ret = await _get(rid)
    c = await _compute(ret)
    items = []
    for i, row in enumerate(c["hsn_val"]["issues"]):
        items.append({"key": f"{row['hsn']}|{i}", "hsn": row["hsn"], "desc": row.get("desc") or ""})
    found = await E.ai_hsn_suggest([i for i in items if i["desc"] or i["hsn"]])
    if not found and items:
        raise HTTPException(503, "AI HSN suggestions are not available right now.")
    await _audit(rid, current_user, "ai_hsn", detail=f"{len(found)} suggestion(s)")
    return {"suggestions": list(found.values())}


async def draft_reasons(ret: dict, table: str, use_ai: bool, c: Optional[dict] = None) -> tuple:
    c = c or await _compute(ret)
    diff = T.unreconciled_amount(c["g9c"], table)
    bridge = c["bridge"].get(table, [])
    reasons = E.rule_reasons(table, diff, bridge)
    source = "rule"
    if use_ai and abs(diff) >= 1:
        rid_row = T.UNRECONCILED[table][0]
        ctx = {"table": table, "unreconciled_row": rid_row, "label": T.UNRECONCILED[table][1], "difference": diff,
               "fy": ret["fy"], "bridge_items": bridge,
               "figures": {r: c["g9c"].rows[r]["final"] for r in c["g9c"].order if c["g9c"].rows[r]["table"] in ("5", "7", "12")}}
        ai = await E.ai_reasons(table, ctx)
        # AI wording is kept only when its amounts add up to the difference it explains (within Rs. 1); an AI
        # draft that does not reconcile is dropped for the rule-based reasons, which always close exactly.
        if ai and abs(sum(float(x.get("amount") or 0) for x in ai) - diff) < 1:
            reasons, source = ai, "ai"
    return reasons, source, diff


@router.post("/returns/{rid}/reasons/{table}/generate")
async def generate_reasons(rid: str, table: str, use_ai: bool = Query(True), current_user: User = Depends(get_current_user)):
    if table not in T.UNRECONCILED:
        raise HTTPException(400, "Reasons are drafted for GSTR-9C Tables 6, 8, 10, 13 and 15.")
    ret = await _get(rid)
    reasons, source, diff = await draft_reasons(ret, table, use_ai)
    await db.gst_annual_returns.update_one({"id": rid}, {"$set": {f"reasons.{table}": reasons, "updated_at": _now()}})
    await _audit(rid, current_user, "reasons_generated", form="gstr9c", row=f"Table {table}", detail=f"{len(reasons)} reason(s) by {source}")
    return {"reasons": reasons, "source": source, "difference": diff}


@router.put("/returns/{rid}/reasons/{table}")
async def save_reasons(rid: str, table: str, body: List[Dict[str, Any]] = Body(...), current_user: User = Depends(get_current_user)):
    if table not in T.UNRECONCILED:
        raise HTTPException(400, "Unknown reasons table.")
    await _get(rid)
    clean = [{"text": str(x.get("text") or "")[:1000], "amount": E.r2(float(x.get("amount") or 0)), "source": x.get("source") or "user"}
             for x in body if str(x.get("text") or "").strip()]
    await db.gst_annual_returns.update_one({"id": rid}, {"$set": {f"reasons.{table}": clean, "updated_at": _now()}})
    await _audit(rid, current_user, "reasons_saved", form="gstr9c", row=f"Table {table}", detail=f"{len(clean)} reason(s)")
    return {"reasons": clean}


@router.get("/returns/{rid}/audit")
async def audit_log(rid: str, current_user: User = Depends(get_current_user)):
    return await db.gst_annual_audit.find({"return_id": rid}, {"_id": 0}).sort("at", -1).to_list(2000)


# ── drill-down ───────────────────────────────────────────────────────────────


def _select(ds: dict, c: dict, spec: dict) -> List[dict]:
    fy: E.FY = ds["fy"]
    kind = spec.get("set")
    cats, doc = spec.get("cats"), spec.get("doc")
    pick = lambda r: (not cats or r.get("cat") in cats) and (not doc or r.get("doc") == doc)  # noqa: E731
    if kind == "outward":
        g1 = [r for r in ds["gstr1"] if fy.period_in_fy(r["period"]) and pick(r)]
        bk = [r for r in ds["sales"] if (fy.in_fy(E._d(r["date"])) or not r["date"]) and pick(r)]
        return g1 + bk
    if kind == "outward_next":
        return [r for r in ds["gstr1"] if fy.period_in_next_window(r["period"]) and fy.in_fy(E._d(r["date"])) and r["doc"] in (spec.get("docs") or [])]
    if kind == "purchases":
        rows = [r for r in ds["purchases"]]
        if spec.get("before_fy"):
            return [r for r in rows if E._d(r["date"]) and E._d(r["date"]) < fy.start]
        rows = [r for r in rows if fy.in_fy(E._d(r["date"])) or not r["date"]]
        if spec.get("rcm"):
            rows = [r for r in rows if r.get("rcm")]
        if spec.get("itc_type"):
            rows = [r for r in rows if r.get("itc_type_final") == spec["itc_type"]]
            grp = spec.get("group")
            if grp == "6B":
                rows = [r for r in rows if not r.get("rcm") and r["cat"] not in ("IMPG", "IMPS")]
            elif grp == "6C":
                rows = [r for r in rows if r.get("rcm") and not P.gstin_ok(r.get("gstin", ""))]
            elif grp == "6D":
                rows = [r for r in rows if r.get("rcm") and P.gstin_ok(r.get("gstin", ""))]
            elif grp == "6E":
                rows = [r for r in rows if r["cat"] == "IMPG"]
        if cats:
            rows = [r for r in rows if r.get("cat") in cats]
        return rows
    if kind == "gstr2b":
        rows = [r for r in ds["gstr2b"] if fy.in_fy(E._d(r["date"]))]
        if spec.get("next_fy"):
            return [r for r in rows if fy.period_in_next_window(r["period"])]
        if spec.get("not_in_books"):
            in_books = {(r["gstin"], r["inv_key"]) for r in ds["purchases"]}
            return [r for r in rows if (r["gstin"], r["inv_key"]) not in in_books and r.get("itc_avl", True)]
        return [r for r in rows if r.get("itc_avl", True) and not r.get("rcm") and r["cat"] == "B2B"]
    if kind == "imports":
        return [r for r in ds["gstr2b"] + ds["purchases"] if r["cat"] == "IMPG" and fy.in_fy(E._d(r["date"]))]
    if kind == "rule37":
        ids = {x["id"] for x in c["r37"]["rows"]}
        return [r for r in ds["purchases"] if r["_id"] in ids]
    if kind == "blocked":
        ids = {x["id"] for x in c["cls"]["blocked"]}
        return [r for r in ds["purchases"] if r["_id"] in ids]
    if kind == "sales_rate":
        return [r for r in ds["sales"] if fy.in_fy(E._d(r["date"])) and (r.get("rate") == spec.get("rate"))]
    if kind == "expense_head":
        return [r for r in ds["purchases"] if fy.in_fy(E._d(r["date"])) and T.expense_head(r) == spec.get("head")]
    return []


@router.get("/returns/{rid}/drill")
async def drill(rid: str, form: str, row: str, current_user: User = Depends(get_current_user)):
    ret = await _get(rid)
    c = await _compute(ret)
    F = c["g9"] if form == "gstr9" else c["g9c"]
    rw = F.rows.get(row)
    if not rw:
        raise HTTPException(404, "Row not found.")
    spec = rw.get("drill") or {}
    recs = _select(c["ds"], c, spec) if spec else []
    out = [E._slim(r) | {"desc": r.get("desc"), "payment_date": r.get("payment_date")} for r in recs[:2000]]
    status = {}
    for side in (c["rec_out"]["rows"], c["rec_in"]["rows"]):
        for pair in side:
            for k in ("books", "portal"):
                if pair.get(k) and pair[k].get("_id"):
                    status[pair[k]["_id"]] = pair["status"]
    for r in out:
        r["recon_status"] = status.get(r.get("_id"), "")
    return {"row": rw, "records": out, "total": len(recs), "spec": spec}


@router.get("/returns/{rid}/recon/{kind}")
async def recon_rows(rid: str, kind: str, status: str = "", search: str = "", page: int = 1, page_size: int = 100,
                     current_user: User = Depends(get_current_user)):
    ret = await _get(rid)
    c = await _compute(ret)
    rows = (c["rec_out"] if kind == "outward" else c["rec_in"])["rows"]
    if status:
        rows = [r for r in rows if r["status"] == status or (status == "spillover" and (r.get("spillover") or r.get("next_fy_2b")))]
    if search:
        s = search.lower()
        rows = [r for r in rows if s in f"{r.get('gstin')} {r.get('name')} {r.get('inv_no')}".lower()]
    start = max(0, (page - 1) * page_size)
    return {"rows": rows[start:start + page_size], "total": len(rows), "page": page, "page_size": page_size}


# ── exports ──────────────────────────────────────────────────────────────────


def _download(data: bytes, name: str, media: str) -> StreamingResponse:
    return StreamingResponse(io.BytesIO(data), media_type=media, headers={"Content-Disposition": f'attachment; filename="{name}"',
                                                                          "Cache-Control": "no-store"})


@router.get("/returns/{rid}/export/{what}")
async def export(rid: str, what: str, force: bool = False, current_user: User = Depends(get_current_user)):
    ret = await _get(rid)
    c = await _compute(ret)
    base = f"{ret['gstin']}_FY{ret['fy']}"
    if what in ("gstr9.json", "gstr9c.json"):
        if c["validation"]["errors"] and not force:
            raise HTTPException(422, detail={"message": "Fix the validation errors before exporting (or export anyway).",
                                             "errors": c["validation"]["errors"]})
        payload = X.gstr9_json(c["g9"], ret["gstin"], ret["fy"], c["hsn"]) if what == "gstr9.json" else \
            X.gstr9c_json(c["g9c"], ret["gstin"], ret["fy"], ret.get("reasons") or {})
        await _audit(rid, current_user, "export", detail=what)
        return _download(json.dumps(payload, indent=1).encode(), f"{'GSTR9' if what == 'gstr9.json' else 'GSTR9C'}_{base}.json", "application/json")
    if what == "working-papers.xlsx":
        audit = await db.gst_annual_audit.find({"return_id": rid}, {"_id": 0}).sort("at", 1).to_list(5000)
        data = (await aside(X.working_papers, {**ret, "aggregate_turnover": c["turnover"]}, c["g9"], c["g9c"], c["rec_out"], c["rec_in"], c["cls"],
                                c["r37"], c["r4243"], c["hsn"], c["hsn_val"], c["risk"], ret.get("reasons") or {}, audit, c["validation"]))
        await _audit(rid, current_user, "export", detail=what)
        return _download(data, f"GSTR9_9C_Working_Papers_{base}.xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    raise HTTPException(404, "Unknown export.")
