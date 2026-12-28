"""GST Sphere — E-Invoice (/api/gst-annual/einvoice). Free route, no GSP.

Flow:  create (Excel sales register, or Finix sales invoices)  ->  check (IRP rules)  ->  download the bulk-upload
JSON  ->  user uploads it on einvoice1.gst.gov.in with their own login  ->  import the portal's result Excel or the
signed e-invoice JSON  ->  IRN / Ack / signed QR attached to the document and its Finix invoice.

Also: 30-day tracker, e-invoice vs GSTR-1 check, supplier QR verification (JWT, IRP public keys),
GSTIN health monitor, and a per-client GST status board.

Storage (tenant-scoped):
    gst_einvoice_docs       one per document (seller, buyer, items, totals, status, IRN …)
    gst_einvoice_batches    one per bulk-JSON download
    gst_einvoice_settings   per-seller turnover band, IRP public keys
    gst_gstin_monitor       last known status of every client / vendor GSTIN
"""
from __future__ import annotations

import io
import json
import logging
import os
import re
import uuid
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

from fastapi import APIRouter, Body, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import StreamingResponse

from backend.dependencies import db, get_current_user
from backend.models import User

from . import einvoice_core as C
from . import gstin_sources as S
from . import parsers as P
from backend.upload_limits import read_upload
from backend.request_speed import aside

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/gst-annual/einvoice", tags=["GST Sphere — E-Invoice"])
MAX_FILE = 30 * 1024 * 1024
BANDS = ("below5", "5to10", "10plus")
OPEN_STATUSES = ["draft", "invalid", "ready", "failed", "exported"]


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _uname(u: User) -> str:
    return getattr(u, "full_name", None) or getattr(u, "email", None) or str(u.id)


def _fy(iso: str) -> str:
    try:
        d = date.fromisoformat(iso[:10])
    except Exception:
        return ""
    y = d.year if d.month >= 4 else d.year - 1
    return f"{y}-{str(y + 1)[-2:]}"


def _public(doc: dict, full: bool = False) -> dict:
    doc = {k: v for k, v in doc.items() if k != "_id"}
    if not full:
        doc.pop("signed_invoice", None)
        doc.pop("source_rows", None)
    return doc


# ── sellers (own companies + clients with a GSTIN) ───────────────────────────


def _tidy_address(s: dict) -> dict:
    """Masters often keep the whole address in one field. Take city / pincode out of it when they are not
    filled separately, and keep each address line within the IRP's 100 characters."""
    a = str(s.get("addr1") or "").strip()
    if a and (not str(s.get("loc") or "").strip() or len(a) > 100 or not s.get("pin")):
        sp = C.split_address(a, s.get("stcd") or "")
        if not str(s.get("loc") or "").strip() and sp["loc"]:
            s["loc"] = sp["loc"]
            s["addr1"], s["addr2"] = sp["addr1"] or a, sp["addr2"]
        elif len(a) > 100:
            s["addr1"], s["addr2"] = sp["addr1"] or a[:100], sp["addr2"]
        if not s.get("pin") and sp["pin"]:
            s["pin"] = sp["pin"]
    return s


def _seller_from_company(c: dict) -> dict:
    g = P.clean_gstin(c.get("gstin"))
    return _tidy_address({"kind": "company", "ref_id": c.get("id"), "gstin": g, "lgl_nm": c.get("name") or "",
            "trd_nm": c.get("name") or "", "addr1": c.get("address") or "", "loc": c.get("city") or "",
            "pin": C.pin_str(c.get("pincode")), "stcd": (c.get("state_code") or C.state_of_gstin(g))[:2],
            "ph": c.get("phone") or "", "em": c.get("email") or ""})


def _seller_from_client(c: dict) -> dict:
    g = P.clean_gstin(c.get("gstin"))
    return _tidy_address({"kind": "client", "ref_id": c.get("id"), "gstin": g,
            "lgl_nm": c.get("legal_name") or c.get("company_name") or "",
            "trd_nm": c.get("trade_name") or c.get("company_name") or "",
            "addr1": c.get("gst_address") or c.get("address") or "", "loc": c.get("gst_city") or c.get("city") or "",
            "pin": C.pin_str(c.get("gst_pin") or c.get("pincode")), "stcd": C.state_of_gstin(g),
            "ph": c.get("phone") or "", "em": c.get("email") or ""})


async def _seller(kind: str, ref_id: str) -> dict:
    if kind == "company":
        c = await db.companies.find_one({"id": ref_id}, {"_id": 0, "logo_base64": 0, "signature_base64": 0,
                                                          "smtp_password": 0})
        if not c:
            raise HTTPException(404, "Company not found.")
        s = _seller_from_company(c)
    elif kind == "client":
        c = await db.clients.find_one({"id": ref_id}, {"_id": 0})
        if not c:
            raise HTTPException(404, "Client not found.")
        s = _seller_from_client(c)
    else:
        raise HTTPException(400, "Choose the supplier: one of your companies or a client.")
    if not P.gstin_ok(s["gstin"]):
        raise HTTPException(400, f"{s['lgl_nm'] or 'This supplier'} has no valid GSTIN. Add it in "
                                 f"{'Companies' if kind == 'company' else 'Clients'} first.")
    return s


@router.get("/sellers")
async def sellers(current_user: User = Depends(get_current_user)):
    out = []
    async for c in db.companies.find({"gstin": {"$nin": [None, ""]}}, {"_id": 0, "id": 1, "name": 1, "gstin": 1}):
        if P.gstin_ok(c.get("gstin")):
            out.append({"kind": "company", "ref_id": c["id"], "name": c.get("name"), "gstin": P.clean_gstin(c["gstin"])})
    async for c in db.clients.find({"gstin": {"$nin": [None, ""]}, "status": {"$ne": "archived"}},
                                   {"_id": 0, "id": 1, "company_name": 1, "gstin": 1}).limit(5000):
        if P.gstin_ok(c.get("gstin")):
            out.append({"kind": "client", "ref_id": c["id"], "name": c.get("company_name"), "gstin": P.clean_gstin(c["gstin"])})
    bands = {s["seller_gstin"]: s.get("aato_band") async for s in db.gst_einvoice_settings.find({"type": "band"}, {"_id": 0})}
    for s in out:
        s["aato_band"] = bands.get(s["gstin"], "")
    return {"sellers": out}


async def _band(gstin: str) -> str:
    s = await db.gst_einvoice_settings.find_one({"type": "band", "seller_gstin": gstin}, {"_id": 0})
    return (s or {}).get("aato_band") or ""


@router.put("/settings/band")
async def set_band(body: dict = Body(...), current_user: User = Depends(get_current_user)):
    g = P.clean_gstin(body.get("seller_gstin"))
    band = body.get("aato_band") or ""
    if not P.gstin_ok(g) or band not in BANDS:
        raise HTTPException(400, "Give a valid supplier GSTIN and a turnover band (below5, 5to10, 10plus).")
    await db.gst_einvoice_settings.update_one({"type": "band", "seller_gstin": g},
                                              {"$set": {"type": "band", "seller_gstin": g, "aato_band": band,
                                                        "updated_at": _now(), "updated_by": _uname(current_user)}},
                                              upsert=True)
    # re-check open documents: the 30-day rule depends on the band
    async for d in db.gst_einvoice_docs.find({"seller.gstin": g, "status": {"$in": list(OPEN_STATUSES)}}, {"_id": 0}):
        await _save(C.prepare(d, aato_band=band))
    return {"seller_gstin": g, "aato_band": band}


# ── buyer details ────────────────────────────────────────────────────────────


PARTY_FIELDS = ("lgl_nm", "trd_nm", "addr1", "addr2", "loc", "pin", "ph", "em")


def _party_complete(b: dict) -> bool:
    return bool(P.gstin_ok(P.clean_gstin(b.get("gstin"))) and str(b.get("lgl_nm") or "").strip()
                and len(str(b.get("addr1") or "").strip()) >= 3 and str(b.get("loc") or "").strip()
                and len(C.pin_str(b.get("pin"))) == 6)


async def _remember_party(b: dict, source: str) -> bool:
    """Keep a buyer's full details once known, so every later invoice for that GSTIN is filled automatically."""
    if not _party_complete(b):
        return False
    g = P.clean_gstin(b["gstin"])
    rec = {k: str(b.get(k) or "").strip() for k in PARTY_FIELDS}
    rec["pin"] = C.pin_str(rec["pin"])
    await db.gst_einvoice_parties.update_one(
        {"gstin": g}, {"$set": {**rec, "gstin": g, "source": source, "updated_at": _now()},
                       "$setOnInsert": {"id": str(uuid.uuid4()), "created_at": _now()}}, upsert=True)
    return True


async def _enrich_buyer(b: dict, use_lookup: bool = True, budget: Optional[dict] = None) -> List[str]:
    """Fill blank buyer fields from the Clients master, then Companies, then the free GSTIN lookup (only data an
    outside service confirmed — never placeholders). Returns notes about where details came from."""
    notes: List[str] = []
    g = P.clean_gstin(b.get("gstin"))
    if not P.gstin_ok(g):
        return notes
    b["gstin"] = g
    b.setdefault("stcd", C.state_of_gstin(g))
    if not b.get("pos"):
        b["pos"] = C.state_of_gstin(g)

    def fill(src: dict, label: str) -> None:
        filled = []
        for key, val in src.items():
            if val and not str(b.get(key) or "").strip():
                b[key] = val
                filled.append(key)
        if filled:
            notes.append(f"Buyer details filled from {label}.")

    pm = await db.gst_einvoice_parties.find_one({"gstin": g}, {"_id": 0})
    if pm:
        fill({k: pm.get(k) or "" for k in PARTY_FIELDS}, "the party master")
    cl = await db.clients.find_one({"gstin": {"$in": [g, g.lower()]}}, {"_id": 0})
    if cl:
        s = _seller_from_client(cl)
        fill({k: s.get(k, "") for k in ("lgl_nm", "trd_nm", "addr1", "addr2", "loc", "pin", "ph", "em")}, "Clients")
    co = None if cl else await db.companies.find_one({"gstin": g}, {"_id": 0, "logo_base64": 0, "signature_base64": 0})
    if co:
        s = _seller_from_company(co)
        fill({k: s.get(k, "") for k in ("lgl_nm", "trd_nm", "addr1", "addr2", "loc", "pin", "ph", "em")}, "Companies")
    missing = [k for k in ("lgl_nm", "addr1", "loc", "pin") if not str(b.get(k) or "").strip()]
    if missing and use_lookup and budget is not None:
        if budget.get("left", 0) <= 0:
            budget["deferred"] = budget.get("deferred", 0) + 1
            use_lookup = False
        else:
            budget["left"] -= 1
    if missing and use_lookup:
        res = await _lookup_party(g)
        if res.get("ok"):
            fill({k: res["party"].get(k) or "" for k in PARTY_FIELDS}, "the GSTIN lookup")
            st = res.get("status") or ""
            if st and st.lower() not in ("active", "act"):
                notes.append(f"GSTIN status on the portal: {st}.")
            await _remember_party(b, "gstin_lookup")
    return notes


async def _lookup_cfg() -> dict:
    cfg = await db.gst_einvoice_settings.find_one({"type": "lookup"}, {"_id": 0}) or {}
    if not cfg.get("cashfree_client_id"):
        cfg["cashfree_client_id"] = os.environ.get("CASHFREE_CLIENT_ID", "")
    if not cfg.get("cashfree_client_secret"):
        cfg["cashfree_client_secret"] = os.environ.get("CASHFREE_CLIENT_SECRET", "")
    return cfg


async def _lookup_key() -> str:
    """GSTINCheck key: GST Sphere lookup settings, else the app's GST API settings, else the environment."""
    cfg = await _lookup_cfg()
    if str(cfg.get("gstincheck_key") or "").strip():
        return str(cfg["gstincheck_key"]).strip()
    api = await db.gst_api_config.find_one({"id": "global_config"}, {"_id": 0}) or {}
    return (str(api.get("api_key") or "").strip() or os.environ.get("GSTINCHECK_API_KEY", "").strip()
            or os.environ.get("GST_API_KEY", "").strip() or os.environ.get("SHEETGST_API_KEY", "").strip())


async def _lookup_ready() -> bool:
    cfg = await _lookup_cfg()
    return bool((cfg.get("cashfree_client_id") and cfg.get("cashfree_client_secret")) or await _lookup_key())


_party_from_registry = S.party_from_registry


SOURCES = ("cashfree", "gstincheck", "gst_portal")
SOURCE_LABELS = {"cashfree": "Cashfree", "gstincheck": "GSTINCheck", "gst_portal": "GST portal (captcha)"}


async def _note_health(name: str, ok: bool, message: str = "") -> None:
    """Remember whether a source last worked from this server, so Pull only offers working ones."""
    await db.gst_einvoice_settings.update_one(
        {"type": "lookup"}, {"$set": {f"health.{name}": {"ok": ok, "message": message[:300], "at": _now()}}},
        upsert=True)


async def _sources_state() -> Dict[str, dict]:
    cfg = await _lookup_cfg()
    health = cfg.get("health") or {}
    configured = {"cashfree": bool(cfg.get("cashfree_client_id") and cfg.get("cashfree_client_secret")),
                  "gstincheck": bool(await _lookup_key()), "gst_portal": True}
    out = {}
    for n in SOURCES:
        h = health.get(n) or {}
        working = configured[n] and h.get("ok") is not False
        out[n] = {"label": SOURCE_LABELS[n], "configured": configured[n], "working": working,
                  "last_ok": h.get("ok"), "last_message": h.get("message") or "", "last_at": h.get("at") or ""}
    return out


async def _lookup_party(gstin: str, skip: Optional[set] = None, only: Optional[List[str]] = None) -> dict:
    """Cashfree, then GSTINCheck — only sources that are set up and not known to be failing (or just `only`).
    One that refuses or runs out of credit is marked failing and added to `skip` for the rest of the batch.
    When none finds the GSTIN the answer says so ('needs_portal'); the GST portal captcha search comes last."""
    skip = skip if skip is not None else set()
    state = await _sources_state()
    cfg = await _lookup_cfg()
    tried: List[str] = []
    for name in ("cashfree", "gstincheck"):
        if name in skip or (only is not None and name not in only):
            continue
        if not state[name]["configured"] or (only is None and not state[name]["working"]):
            continue
        res = (await S.cashfree_lookup(gstin, cfg) if name == "cashfree"
               else await S.gstincheck_lookup(gstin, await _lookup_key()))
        if res.get("ok"):
            if state[name]["last_ok"] is not True:
                await _note_health(name, True)
            return res
        if res.get("reason") == "not_set":
            continue
        tried.append(res.get("message") or name)
        if res.get("reason") in ("refused", "quota"):
            skip.add(name)
            await _note_health(name, False, res.get("message") or "")
    return {"ok": False, "reason": "needs_portal", "tried": tried,
            "message": (" ".join(tried) + " " if tried else "") + "Search it on the GST portal (type the captcha)."}


async def _refill_open_docs(gstin: str, skip_id: str = "") -> int:
    """After a party's details become known, fill and re-check every open invoice for that buyer."""
    g = P.clean_gstin(gstin)
    n = 0
    bands: Dict[str, str] = {}
    async for d in db.gst_einvoice_docs.find({"buyer.gstin": g, "status": {"$in": OPEN_STATUSES}}, {"_id": 0}):
        if d["id"] == skip_id:
            continue
        before = dict(d.get("buyer") or {})
        await _enrich_buyer(d["buyer"], use_lookup=False)
        if d["buyer"] == before:
            continue
        sg = d["seller"]["gstin"]
        if sg not in bands:
            bands[sg] = await _band(sg)
        if d.get("status") != "exported":
            d["status"] = "draft"
        C.prepare(d, aato_band=bands[sg])
        await _save(d)
        n += 1
    return n


# ── saving / preparing ───────────────────────────────────────────────────────


async def _save(doc: dict) -> dict:
    doc["updated_at"] = _now()
    await db.gst_einvoice_docs.update_one({"id": doc["id"]}, {"$set": {k: v for k, v in doc.items() if k != "_id"}},
                                          upsert=True)
    return doc


LOOKUPS_PER_IMPORT = 15  # the free GSTIN lookup has a small daily quota — the party master does the heavy lifting


async def _ingest(docs: List[dict], seller: dict, user: User, source: str) -> Dict[str, Any]:
    """Save documents from a file. Re-uploading the same register is safe: an invoice whose content hasn't changed
    is left exactly as it is (status, edits, downloaded JSON), a changed one is replaced and re-checked — flagged
    when its JSON had already been downloaded — and documents of the same months that are no longer in the file
    are listed so they can be removed."""
    band = await _band(seller["gstin"])
    created, updated, skipped, unchanged, changed_after_export = [], [], [], [], []
    for d in docs:
        d["content_hash"] = C.content_fingerprint(d)
    has_key = await _lookup_ready()
    budget = {"left": LOOKUPS_PER_IMPORT if has_key else 0, "deferred": 0}
    seen: Dict[str, Tuple[dict, List[str]]] = {}  # one enrichment per buyer GSTIN per file
    for d in docs:
        for k in [k for k in d if k.startswith("file_")]:
            d.pop(k)
        d["seller"] = {k: v for k, v in seller.items()}
        if not d.get("doc_date"):
            d["doc_date"] = ""
        g = P.clean_gstin(d["buyer"].get("gstin"))
        if g in seen:
            known, notes = seen[g]
            for k, v in known.items():
                if v and not str(d["buyer"].get(k) or "").strip():
                    d["buyer"][k] = v
        else:
            notes = await _enrich_buyer(d["buyer"], use_lookup=True, budget=budget)
            seen[g] = ({k: d["buyer"].get(k) for k in PARTY_FIELDS}, notes)
        key = {"seller.gstin": seller["gstin"], "doc_type": d["doc_type"], "doc_no": d["doc_no"],
               "fy": _fy(d.get("doc_date") or "")}
        existing = await db.gst_einvoice_docs.find_one(key, {"_id": 0})
        if existing and existing.get("status") in ("registered", "cancelled"):
            skipped.append({"doc_no": d["doc_no"], "reason": f"Already {existing['status']} (IRN {existing.get('irn', '')[:12]}…)."})
            continue
        if existing and (existing.get("content_hash") or C.content_fingerprint(existing)) == d["content_hash"]:
            unchanged.append(existing["id"])
            if not existing.get("content_hash"):
                await db.gst_einvoice_docs.update_one({"id": existing["id"]}, {"$set": {"content_hash": d["content_hash"]}})
            continue
        was_downloaded = bool(existing) and existing.get("status") in ("exported", "failed")
        if was_downloaded:
            notes = list(notes or []) + ["Changed in the re-uploaded register after its JSON was downloaded — "
                                         "download it again and upload the new JSON on the portal."]
            changed_after_export.append({"id": existing["id"], "doc_no": d["doc_no"]})
        d.update({"id": existing["id"] if existing else str(uuid.uuid4()), "fy": _fy(d.get("doc_date") or ""),
                  "notes": notes, "status": "draft", "source": source, "changed_after_export": was_downloaded,
                  "created_at": (existing or {}).get("created_at") or _now(),
                  "created_by": (existing or {}).get("created_by") or _uname(user)})
        C.prepare(d, aato_band=band)
        await _save(d)
        (updated if existing else created).append(d["id"])
    missing = len({P.clean_gstin(d["buyer"].get("gstin")) for d in docs
                   if not _party_complete(d["buyer"]) and P.gstin_ok(P.clean_gstin(d["buyer"].get("gstin")))})
    # Documents of the same supplier and months that this file no longer has (deleted or renumbered in the register).
    not_in_file: List[dict] = []
    months = sorted({(d.get("doc_date") or "")[:7] for d in docs if d.get("doc_date")})
    if source == "excel" and months:
        in_file = {(d["doc_type"], d["doc_no"]) for d in docs}
        async for o in db.gst_einvoice_docs.find(
                {"seller.gstin": seller["gstin"], "status": {"$nin": ["registered", "cancelled"]},
                 "doc_date": {"$regex": "^(" + "|".join(re.escape(m) for m in months) + ")"}},
                {"_id": 0, "id": 1, "doc_type": 1, "doc_no": 1, "doc_date": 1, "status": 1}):
            if (o.get("doc_type"), o.get("doc_no")) not in in_file:
                not_in_file.append(o)
    return {"created": len(created), "updated": len(updated), "unchanged": len(unchanged),
            "changed_after_export": changed_after_export, "not_in_file": not_in_file, "months": months,
            "skipped": skipped,
            "ids": created + updated, "parties_missing": missing,
            "lookups_deferred": budget.get("deferred", 0) if has_key else 0, "lookup_available": has_key}


# ── create ───────────────────────────────────────────────────────────────────


@router.get("/template")
async def template(current_user: User = Depends(get_current_user)):
    return StreamingResponse(io.BytesIO((await aside(C.excel_template))),
                             media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                             headers={"Content-Disposition": 'attachment; filename="e-invoice-template.xlsx"'})


@router.post("/import-excel")
async def import_excel(seller_kind: str = Form(...), seller_id: str = Form(...), file: UploadFile = File(...),
                       default_unit: str = Form("NOS"), current_user: User = Depends(get_current_user)):
    seller = await _seller(seller_kind, seller_id)
    content = await read_upload(file, MAX_FILE)
    if len(content) > MAX_FILE:
        raise HTTPException(413, "File is larger than 30 MB.")
    docs, problems = (await aside(C.parse_excel, file.filename or "upload.xlsx", content, default_unit=default_unit or "NOS"))
    if not docs:
        raise HTTPException(400, problems[0] if problems else "No invoices found in the file.")
    file_gstin = docs[0].get("file_seller_gstin") or ""
    if file_gstin and file_gstin != seller["gstin"]:
        raise HTTPException(400, f"This file is for GSTIN {file_gstin} ({docs[0].get('file_seller_name') or 'another business'}), "
                                 f"but you chose {seller['lgl_nm']} ({seller['gstin']}). Choose the right supplier and upload again.")
    b2c = docs[0].get("file_b2c_skipped")
    res = await _ingest(docs, seller, current_user, "excel")
    res["problems"] = problems
    if b2c is not None:
        res["b2c_skipped"] = b2c
    return res


@router.post("/from-finix")
async def from_finix(body: dict = Body(...), current_user: User = Depends(get_current_user)):
    company_id = body.get("company_id")
    seller = await _seller("company", company_id)
    q: Dict[str, Any] = {"company_id": company_id, "invoice_type": {"$in": list(C.FINIX_DOC)},
                         "status": {"$nin": ["cancelled", "draft"]}}
    if body.get("invoice_ids"):
        q["id"] = {"$in": list(body["invoice_ids"])[:2000]}
    else:
        if body.get("date_from"):
            q.setdefault("invoice_date", {})["$gte"] = body["date_from"]
        if body.get("date_to"):
            q.setdefault("invoice_date", {})["$lte"] = body["date_to"]
    docs, skipped_b2c = [], 0
    async for inv in db.invoices.find(q, {"_id": 0}).limit(2000):
        if (inv.get("einvoice") or {}).get("irn"):
            continue
        d = C.from_finix(inv)
        if d is None:
            skipped_b2c += 1
            continue
        docs.append(d)
    if not docs:
        return {"created": 0, "updated": 0, "skipped": [], "ids": [],
                "message": "No e-invoiceable sales invoices found (B2B invoices with a buyer GSTIN and no IRN yet)."}
    res = await _ingest(docs, seller, current_user, "finix")
    res["b2c_skipped"] = skipped_b2c
    return res


# ── list / edit ──────────────────────────────────────────────────────────────


@router.get("/docs")
async def list_docs(seller_gstin: str = "", status: str = "", period: str = "", q: str = "",
                    current_user: User = Depends(get_current_user)):
    flt: Dict[str, Any] = {}
    if seller_gstin:
        flt["seller.gstin"] = P.clean_gstin(seller_gstin)
    if status:
        flt["status"] = {"$in": status.split(",")}
    if period:  # YYYY-MM
        flt["doc_date"] = {"$regex": f"^{re.escape(period)}"}
    if q:
        rx = {"$regex": re.escape(q), "$options": "i"}
        flt["$or"] = [{"doc_no": rx}, {"buyer.lgl_nm": rx}, {"buyer.gstin": rx}, {"irn": rx}]
    docs = await db.gst_einvoice_docs.find(flt, {"_id": 0, "signed_invoice": 0, "source_rows": 0}) \
        .sort([("doc_date", -1), ("doc_no", -1)]).to_list(5000)
    counts: Dict[str, int] = {}  # per status for the same supplier / month / search, whatever status is picked
    cflt = {k: v for k, v in flt.items() if k != "status"}
    async for row in db.gst_einvoice_docs.aggregate([{"$match": cflt}, {"$group": {"_id": "$status", "n": {"$sum": 1}}}]):
        counts[row["_id"] or ""] = row["n"]
    type_counts: Dict[str, int] = {}
    for d in docs:
        d["problem_texts"] = C.problem_texts(d)
        d["problem_kinds"] = list(d["problem_texts"])
        type_counts[d.get("doc_type") or ""] = type_counts.get(d.get("doc_type") or "", 0) + 1
        if d.get("status") == "registered":
            d["cancel_hours_left"] = C.cancel_window_left(d.get("ack_dt"))
        dl = C.deadline(d.get("doc_date"))
        d["deadline"] = dl.isoformat() if dl else ""
    return {"docs": docs, "counts": counts, "type_counts": type_counts}


@router.get("/docs/{did}")
async def get_doc(did: str, current_user: User = Depends(get_current_user)):
    d = await db.gst_einvoice_docs.find_one({"id": did}, {"_id": 0})
    if not d:
        raise HTTPException(404, "E-invoice document not found.")
    d["irp_json"] = C.to_irp_json(d)
    return _public(d, full=True)


EDITABLE = ("doc_no", "doc_date", "doc_type", "sup_typ", "reg_rev", "igst_on_intra", "buyer", "items", "oth_chrg",
            "discount", "inv_total", "export")


@router.put("/docs/{did}")
async def edit_doc(did: str, body: dict = Body(...), current_user: User = Depends(get_current_user)):
    d = await db.gst_einvoice_docs.find_one({"id": did}, {"_id": 0})
    if not d:
        raise HTTPException(404, "E-invoice document not found.")
    if d.get("status") in ("registered", "cancelled"):
        raise HTTPException(409, "This invoice already has an IRN. Changes need a credit/debit note, or cancel the IRN "
                                 "on the portal within 24 hours and mark it cancelled here.")
    for k in EDITABLE:
        if k in body:
            d[k] = body[k]
    if "doc_no" in body:
        d["doc_no"] = str(body["doc_no"]).strip().upper()
    if "buyer" in body:
        d["buyer"]["gstin"] = P.clean_gstin(d["buyer"].get("gstin"))
        d["buyer"]["pin"] = C.pin_str(d["buyer"].get("pin"))
    if "items" in body:
        for it in d["items"]:
            for k in ("cgst", "sgst", "igst", "cess", "tot_amt", "ass_amt"):
                it.pop(k, None)  # recompute from qty / price / discount / rate
            it["unit"] = C.norm_unit(it.get("unit")) or ("" if it.get("is_service") == "Y" else "")
    d["fy"] = _fy(d.get("doc_date") or "")
    d["status"] = "draft"
    C.prepare(d, aato_band=await _band(d["seller"]["gstin"]))
    await _save(d)
    out = _public(d)
    if "buyer" in body and await _remember_party(d["buyer"], "edited"):
        out["other_invoices_updated"] = await _refill_open_docs(d["buyer"]["gstin"], skip_id=did)
    return out


@router.post("/docs/{did}/fetch-party")
async def fetch_party(did: str, current_user: User = Depends(get_current_user)):
    d = await db.gst_einvoice_docs.find_one({"id": did}, {"_id": 0})
    if not d:
        raise HTTPException(404, "E-invoice document not found.")
    notes = await _enrich_buyer(d["buyer"], use_lookup=True)
    if d.get("status") not in ("registered", "cancelled"):
        d["status"] = "draft"
        C.prepare(d, aato_band=await _band(d["seller"]["gstin"]))
    d["notes"] = list(dict.fromkeys((d.get("notes") or []) + notes))
    await _save(d)
    others = await _refill_open_docs(d["buyer"]["gstin"], skip_id=did) if _party_complete(d["buyer"]) else 0
    if others:
        notes = notes + [f"{others} other invoice(s) for this buyer updated too."]
    return {"doc": _public(d), "notes": notes or ["Nothing new found — fill the missing buyer details by hand."]}


# ── party master (buyer name / address / pincode, filled once per GSTIN) ─────

PARTY_HEADERS = {
    "gstin": ["gstin", "gst no", "gstin no", "gst number", "gstin uin", "party gstin"],
    "lgl_nm": ["legal name", "party name", "name", "buyer name", "customer name", "ledger name", "account name"],
    "trd_nm": ["trade name"],
    "addr1": ["address", "address 1", "address1", "address line 1", "addr1"],
    "addr2": ["address 2", "address2", "address line 2", "addr2"],
    "loc": ["city", "location", "place", "town"],
    "pin": ["pincode", "pin code", "pin", "postal code", "zip"],
    "ph": ["phone", "mobile", "phone no", "mobile no", "contact no"],
    "em": ["email", "e mail", "email id"],
}


@router.get("/parties")
async def list_parties(q: str = "", current_user: User = Depends(get_current_user)):
    """Saved parties, plus buyers on open e-invoices whose details are still incomplete (to fill once)."""
    flt: Dict[str, Any] = {}
    if q:
        rx = {"$regex": re.escape(q.strip()), "$options": "i"}
        flt = {"$or": [{"gstin": rx}, {"lgl_nm": rx}, {"loc": rx}]}
    saved = await db.gst_einvoice_parties.find(flt, {"_id": 0}).sort("lgl_nm", 1).to_list(3000)
    need: Dict[str, dict] = {}
    async for d in db.gst_einvoice_docs.find({"status": {"$in": OPEN_STATUSES}}, {"_id": 0, "buyer": 1, "doc_no": 1}):
        b = d.get("buyer") or {}
        g = P.clean_gstin(b.get("gstin"))
        if not P.gstin_ok(g) or _party_complete(b):
            continue
        row = need.setdefault(g, {"gstin": g, "invoices": 0, "doc_nos": [],
                                  **{k: b.get(k) or "" for k in PARTY_FIELDS}})
        row["invoices"] += 1
        if len(row["doc_nos"]) < 5:
            row["doc_nos"].append(d.get("doc_no"))
        row["missing"] = [lbl for k, lbl in (("lgl_nm", "name"), ("addr1", "address"), ("loc", "city"), ("pin", "pincode"))
                          if not (len(C.pin_str(b.get("pin"))) == 6 if k == "pin" else str(b.get(k) or "").strip())]
    needs = sorted(need.values(), key=lambda r: -r["invoices"])
    if q:
        ql = q.strip().lower()
        needs = [r for r in needs if ql in f"{r['gstin']} {r.get('lgl_nm', '')}".lower()]
    return {"parties": saved, "needs_details": needs, "count": len(saved)}


@router.put("/parties/{gstin}")
async def save_party(gstin: str, body: dict = Body(...), current_user: User = Depends(get_current_user)):
    b = {k: str(body.get(k) or "").strip() for k in PARTY_FIELDS}
    b["gstin"] = P.clean_gstin(gstin)
    b["pin"] = C.pin_str(b["pin"])
    if not P.gstin_ok(b["gstin"]):
        raise HTTPException(400, "Not a valid GSTIN.")
    if not _party_complete(b):
        raise HTTPException(400, "Name, address, city and a 6-digit pincode are all needed.")
    await _remember_party(b, "edited")
    return {"saved": True, "invoices_updated": await _refill_open_docs(b["gstin"])}


@router.delete("/parties/{gstin}")
async def delete_party(gstin: str, current_user: User = Depends(get_current_user)):
    res = await db.gst_einvoice_parties.delete_one({"gstin": P.clean_gstin(gstin)})
    return {"deleted": res.deleted_count}


async def _save_pulled(g: str, found: dict) -> Tuple[dict, bool, int]:
    party = {"gstin": g, **found["party"]}
    existing = await db.gst_einvoice_parties.find_one({"gstin": g}, {"_id": 0}) or {}
    for f in PARTY_FIELDS:
        if not party.get(f) and existing.get(f):
            party[f] = existing[f]
    ok = await _remember_party(party, found.get("source") or "gstin_lookup")
    return party, ok, (await _refill_open_docs(g) if ok else 0)


@router.post("/parties/pull")
async def pull_parties(body: dict = Body(...), current_user: User = Depends(get_current_user)):
    """Fetch registered name + address + pincode for buyer GSTINs: Cashfree, then GSTINCheck. Complete answers go
    to the party master and every open invoice for that buyer is re-checked. GSTINs no source could answer come
    back in 'portal_queue' for the GST portal search, where the person types each captcha."""
    gstins = list(dict.fromkeys(P.clean_gstin(g) for g in (body.get("gstins") or [])))
    gstins = [g for g in gstins if P.gstin_ok(g)][:50]
    if not gstins:
        raise HTTPException(400, "Select at least one valid GSTIN.")
    source = str(body.get("source") or "auto")
    if source not in ("auto", *SOURCES):
        raise HTTPException(400, "Unknown source.")
    state = await _sources_state()
    if source != "auto" and not state[source]["configured"]:
        raise HTTPException(400, f"{SOURCE_LABELS[source]} is not set up. Choose another source.")
    results, saved, invoices, queue = [], 0, 0, []
    skip: set = set()
    for g in gstins:
        if source == "gst_portal" or (source == "auto" and not (state["cashfree"]["working"] or state["gstincheck"]["working"])):
            queue.append(g)
            results.append({"gstin": g, "ok": False, "needs_portal": True, "message": "Search on the GST portal."})
            continue
        res = await _lookup_party(g, skip, only=None if source == "auto" else [source])
        if not res.get("ok"):
            if source == "auto" and state["gst_portal"]["working"]:
                queue.append(g)
                results.append({"gstin": g, "ok": False, "needs_portal": True, "message": res["message"]})
            else:
                results.append({"gstin": g, "ok": False, "message": res["message"]})
            continue
        party, ok, n = await _save_pulled(g, res)
        saved += int(ok)
        invoices += n
        results.append({"gstin": g, "ok": True, "saved": ok, "party": party, "status": res.get("status"),
                        "source": res.get("source"), "invoices_updated": n,
                        "message": "" if ok else "Found, but the registry has no full address / pincode — complete it by hand."})
    return {"results": results, "saved": saved, "invoices_updated": invoices, "portal_queue": queue,
            "sources_used_up": sorted(skip), "source": source}


@router.post("/lookup/portal/captcha")
async def portal_captcha(body: dict = Body(...), current_user: User = Depends(get_current_user)):
    g = P.clean_gstin(body.get("gstin"))
    if not P.gstin_ok(g):
        raise HTTPException(400, "Not a valid GSTIN.")
    res = await S.portal_captcha(g, str(body.get("sid") or ""))
    if res.get("ok") or res.get("reason") == "refused":
        await _note_health("gst_portal", bool(res.get("ok")), res.get("message") or "")
    return res


@router.post("/lookup/portal/search")
async def portal_search(body: dict = Body(...), current_user: User = Depends(get_current_user)):
    g = P.clean_gstin(body.get("gstin"))
    cap = str(body.get("captcha") or "").strip()
    if not P.gstin_ok(g) or not cap:
        raise HTTPException(400, "GSTIN and the captcha text are needed.")
    res = await S.portal_search(str(body.get("sid") or ""), g, cap)
    if res.get("reason") == "refused":
        await _note_health("gst_portal", False, res.get("message") or "")
    if not res.get("ok"):
        return res
    await _note_health("gst_portal", True)
    party, ok, n = await _save_pulled(g, res)
    return {"ok": True, "party": party, "saved": ok, "invoices_updated": n, "status": res.get("status"),
            "message": "" if ok else "Found, but the portal shows no full address / pincode — complete it by hand."}


def _mask(v: Any) -> str:
    v = str(v or "")
    return "" if not v else ("•" * 6 + v[-4:] if len(v) > 6 else "••••")


LOOKUP_FIELDS = ("cashfree_client_id", "cashfree_client_secret", "cashfree_public_key", "gstincheck_key")


@router.get("/lookup-settings")
async def get_lookup_settings(current_user: User = Depends(get_current_user)):
    cfg = await _lookup_cfg()
    key = await _lookup_key()
    return {"order": ["cashfree", "gstincheck", "gst_portal"],
            "cashfree": {"configured": bool(cfg.get("cashfree_client_id") and cfg.get("cashfree_client_secret")),
                         "client_id": _mask(cfg.get("cashfree_client_id")),
                         "has_secret": bool(cfg.get("cashfree_client_secret")),
                         "has_public_key": bool(str(cfg.get("cashfree_public_key") or "").strip()),
                         "env": cfg.get("cashfree_env") or "production"},
            "gstincheck": {"configured": bool(key), "key": _mask(key)},
            "gst_portal": {"configured": True},
            "sources": await _sources_state(),
            "can_edit": current_user.role == "admin"}


@router.put("/lookup-settings")
async def put_lookup_settings(body: dict = Body(...), current_user: User = Depends(get_current_user)):
    if current_user.role != "admin":
        raise HTTPException(403, "Only an admin can change the lookup keys.")
    upd: Dict[str, Any] = {}
    for f in LOOKUP_FIELDS:
        v = str(body.get(f) or "").strip()
        if v:  # a blank box keeps the saved value; 'clear' removes it
            upd[f] = v
    for f in body.get("clear") or []:
        if f in LOOKUP_FIELDS:
            upd[f] = ""
    if body.get("cashfree_env") in ("production", "sandbox"):
        upd["cashfree_env"] = body["cashfree_env"]
    if any(k.startswith("cashfree") for k in upd):
        upd["health.cashfree"] = {}
    if "gstincheck_key" in upd:
        upd["health.gstincheck"] = {}
    if upd.get("cashfree_public_key"):
        try:
            S.cashfree_signature("check", upd["cashfree_public_key"], now=0)
        except Exception:
            raise HTTPException(400, "The Cashfree public key is not a valid PEM key "
                                     "(it starts with -----BEGIN PUBLIC KEY-----).")
    await db.gst_einvoice_settings.update_one(
        {"type": "lookup"}, {"$set": {**upd, "type": "lookup", "updated_at": _now(), "updated_by": current_user.id}},
        upsert=True)
    return await get_lookup_settings(current_user)


@router.post("/lookup-settings/test")
async def test_lookup(body: dict = Body(default={}), current_user: User = Depends(get_current_user)):
    """Try each source with one GSTIN so an admin can see which ones work from this server."""
    g = P.clean_gstin(body.get("gstin") or "")
    if not P.gstin_ok(g):
        raise HTTPException(400, "Enter a valid GSTIN to test with.")
    cfg = await _lookup_cfg()
    out: Dict[str, Any] = {}
    for name in ("cashfree", "gstincheck"):
        res = (await S.cashfree_lookup(g, cfg) if name == "cashfree"
               else await S.gstincheck_lookup(g, await _lookup_key()))
        out[name] = {"ok": bool(res.get("ok")), "name": (res.get("party") or {}).get("lgl_nm"),
                     "message": "Works" if res.get("ok") else res.get("message")}
        if res.get("reason") != "not_set":
            # a GSTIN the source simply doesn't know still means the source works
            await _note_health(name, bool(res.get("ok")) or res.get("reason") == "not_found", out[name]["message"] or "")
    cap = await S.portal_captcha(g)
    await _note_health("gst_portal", bool(cap.get("ok")), cap.get("message") or "")
    out["gst_portal"] = {"ok": bool(cap.get("ok")),
                         "message": "Captcha received — the GST portal answers this server" if cap.get("ok")
                         else cap.get("message")}
    return out


@router.post("/recheck")
async def recheck(body: dict = Body(default={}), current_user: User = Depends(get_current_user)):
    """Re-read supplier details from Clients / Companies and buyer details from the party master, then re-check
    every open invoice (after fixing a client's address, for example)."""
    flt: Dict[str, Any] = {"status": {"$in": OPEN_STATUSES}}
    if body.get("seller_gstin"):
        flt["seller.gstin"] = P.clean_gstin(body["seller_gstin"])
    sellers: Dict[Tuple[str, str], Optional[dict]] = {}
    bands: Dict[str, str] = {}
    n = 0
    async for d in db.gst_einvoice_docs.find(flt, {"_id": 0}):
        sk = (d["seller"].get("kind") or "", d["seller"].get("ref_id") or "")
        if sk not in sellers:
            try:
                sellers[sk] = await _seller(*sk)
            except HTTPException:
                sellers[sk] = None
        if sellers[sk]:
            d["seller"] = dict(sellers[sk])
        await _enrich_buyer(d["buyer"], use_lookup=False)
        _tidy_address(d["buyer"])
        g = d["seller"]["gstin"]
        if g not in bands:
            bands[g] = await _band(g)
        if d.get("status") != "exported":
            d["status"] = "draft"
        C.prepare(d, aato_band=bands[g])
        await _save(d)
        n += 1
    return {"rechecked": n}


@router.get("/parties/template")
async def party_template(current_user: User = Depends(get_current_user)):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill

    wb = Workbook()
    ws = wb.active
    ws.title = "Parties"
    ws.append(["GSTIN", "Legal Name", "Address", "City", "Pincode", "Phone", "Email"])
    for c in ws[1]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor="0D3B66")
    need = (await list_parties("", current_user))["needs_details"]
    for r in need:  # pre-filled with the buyers that are missing details right now
        ws.append([r["gstin"], r.get("lgl_nm") or "", r.get("addr1") or "", r.get("loc") or "", r.get("pin") or "", "", ""])
    for col, w in zip("ABCDEFG", (20, 38, 48, 18, 10, 14, 26)):
        ws.column_dimensions[col].width = w
    bio = io.BytesIO()
    (await aside(wb.save, bio))
    return StreamingResponse(io.BytesIO(bio.getvalue()),
                             media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                             headers={"Content-Disposition": 'attachment; filename="e-invoice-parties.xlsx"'})


@router.post("/parties/import")
async def import_parties(file: UploadFile = File(...), current_user: User = Depends(get_current_user)):
    content = await read_upload(file, MAX_FILE)
    if len(content) > MAX_FILE:
        raise HTTPException(413, "File is larger than 30 MB.")
    try:
        rows = C._rows(file.filename or "parties.xlsx", content)
        if not any(P.gstin_ok(P.clean_gstin(c)) for r in rows[:60] for c in r):
            for _n, srows in (await aside(P._sheets, content, file.filename or "parties.xlsx")):
                if any(P.gstin_ok(P.clean_gstin(c)) for r in srows[:60] for c in r):
                    rows = srows
                    break
    except Exception:
        raise HTTPException(400, "Could not read the file. Upload Excel (.xlsx/.xls) or CSV.")
    hi, cols = -1, {}
    for ri, row in enumerate(rows[:30]):
        keys = [C._hkey(c) for c in row]
        found = {}
        for f, aliases in PARTY_HEADERS.items():
            for a in aliases:
                if a in keys:
                    found.setdefault(f, keys.index(a))
                    break
        if "gstin" in found and len(found) > len(cols):
            hi, cols = ri, found
    if hi < 0:
        raise HTTPException(400, "Could not find a GSTIN column. Use the party template (GSTIN, Legal Name, Address, City, Pincode).")
    saved, incomplete, touched = 0, [], set()
    for n, row in enumerate(rows[hi + 1:], hi + 2):
        def cell(f: str) -> str:
            i = cols.get(f)
            v = row[i] if i is not None and i < len(row) else ""
            return "" if v is None else str(v).strip()
        g = P.clean_gstin(cell("gstin"))
        if not P.gstin_ok(g):
            continue
        b = {"gstin": g, **{f: cell(f) for f in PARTY_FIELDS}}
        existing = await db.gst_einvoice_parties.find_one({"gstin": g}, {"_id": 0}) or {}
        for f in PARTY_FIELDS:  # keep what we already know when the file leaves a cell blank
            if not b[f] and existing.get(f):
                b[f] = existing[f]
        if await _remember_party(b, "imported"):
            saved += 1
            touched.add(g)
        else:
            incomplete.append(f"Row {n}: {g} — needs name, address, city and 6-digit pincode.")
    updated = 0
    for g in touched:
        updated += await _refill_open_docs(g)
    return {"saved": saved, "incomplete": incomplete[:50], "incomplete_count": len(incomplete),
            "invoices_updated": updated}


@router.delete("/docs/{did}")
async def delete_doc(did: str, current_user: User = Depends(get_current_user)):
    d = await db.gst_einvoice_docs.find_one({"id": did}, {"_id": 0, "status": 1})
    if not d:
        raise HTTPException(404, "E-invoice document not found.")
    if d.get("status") in ("registered", "cancelled"):
        raise HTTPException(409, "Documents with an IRN are kept for the record and cannot be deleted.")
    await db.gst_einvoice_docs.delete_one({"id": did})
    return {"deleted": True}


@router.post("/docs/bulk-delete")
async def bulk_delete(body: dict = Body(...), current_user: User = Depends(get_current_user)):
    """Delete the selected documents; ones with an IRN (registered / cancelled) are always kept."""
    ids = [str(i) for i in (body.get("doc_ids") or []) if i]
    if not ids:
        raise HTTPException(400, "Select the invoices to delete.")
    res = await db.gst_einvoice_docs.delete_many({"id": {"$in": ids}, "status": {"$nin": ["registered", "cancelled"]}})
    return {"deleted": res.deleted_count, "kept": len(ids) - res.deleted_count}


@router.post("/docs/reset")
async def reset_docs(body: dict = Body(...), current_user: User = Depends(get_current_user)):
    """Start a supplier (optionally one month) afresh before uploading a full new register. Documents with an IRN
    are kept — they are on the government's record and the portal would refuse them again anyway."""
    gstin = P.clean_gstin(body.get("seller_gstin"))
    if not P.gstin_ok(gstin):
        raise HTTPException(400, "Choose the supplier to reset.")
    flt: Dict[str, Any] = {"seller.gstin": gstin, "status": {"$nin": ["registered", "cancelled"]}}
    period = str(body.get("period") or "").strip()
    if period:
        if not re.fullmatch(r"\d{4}-\d{2}", period):
            raise HTTPException(400, "Month must look like 2026-11.")
        flt["doc_date"] = {"$regex": f"^{re.escape(period)}"}
    expect = body.get("expected_count")
    count = await db.gst_einvoice_docs.count_documents(flt)
    if expect is not None and int(expect) != count:
        raise HTTPException(409, f"The list changed — {count} invoices would be removed now. Refresh and try again.")
    res = await db.gst_einvoice_docs.delete_many(flt)
    kept = await db.gst_einvoice_docs.count_documents({**{k: v for k, v in flt.items() if k != "status"},
                                                       "status": {"$in": ["registered", "cancelled"]}})
    logger.info("e-invoice reset: %s %s — %d removed by %s", gstin, period or "all months", res.deleted_count,
                _uname(current_user))
    return {"deleted": res.deleted_count, "kept_with_irn": kept}


EXCEL_COLUMNS = [
    ("Status", 12), ("Doc type", 9), ("Doc no", 14), ("Doc date", 11), ("Supplier GSTIN", 17), ("Buyer GSTIN", 17),
    ("Buyer name", 30), ("Buyer address", 34), ("City", 14), ("Pincode", 9), ("State", 6), ("Sl", 4), ("HSN", 10),
    ("Qty", 9), ("Unit", 6), ("Taxable value", 14), ("GST %", 7), ("CGST", 11), ("SGST", 11), ("IGST", 11),
    ("Cess", 9), ("Item total", 13), ("Invoice value", 14), ("IRN", 30), ("Ack no", 16), ("Ack date", 18),
    ("Problems", 60),
]


@router.post("/export-excel")
async def export_excel(body: dict = Body(...), current_user: User = Depends(get_current_user)):
    """The same documents as a spreadsheet to check or share — one row per item line. Downloading it changes
    nothing (only the JSON download moves invoices to "JSON downloaded")."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill

    ids = [str(i) for i in (body.get("doc_ids") or []) if i]
    if not ids:
        raise HTTPException(400, "Nothing to export.")
    docs = await db.gst_einvoice_docs.find({"id": {"$in": ids}}, {"_id": 0, "signed_invoice": 0}).to_list(len(ids))
    docs.sort(key=lambda d: (d.get("doc_date") or "", d.get("doc_type") or "", d.get("doc_no") or ""))
    label = {k: v for k, v in (("invalid", "Needs fixing"), ("ready", "Ready"), ("exported", "JSON downloaded"),
                                ("registered", "IRN generated"), ("failed", "Portal error"), ("cancelled", "Cancelled"),
                                ("draft", "Draft"))}
    wb = Workbook()
    ws = wb.active
    ws.title = "E-invoices"
    ws.append([c for c, _ in EXCEL_COLUMNS])
    for i, (_, w) in enumerate(EXCEL_COLUMNS, 1):
        ws.column_dimensions[ws.cell(1, i).column_letter].width = w
        cell = ws.cell(1, i)
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="0D3B66")
        cell.alignment = Alignment(vertical="center", wrap_text=True)
    for d in docs:
        b, t = d.get("buyer") or {}, d.get("totals") or {}
        problems = "; ".join([str(x) for x in (d.get("errors") or [])] + [str(x) for x in (d.get("warnings") or [])]
                             + ([str(d["portal_error"])] if d.get("portal_error") else []))
        items = d.get("items") or [{}]
        for it in items:
            ws.append([label.get(d.get("status"), d.get("status")), d.get("doc_type"), d.get("doc_no"), d.get("doc_date"),
                       (d.get("seller") or {}).get("gstin"), b.get("gstin"), b.get("lgl_nm"),
                       ", ".join(x for x in (b.get("addr1"), b.get("addr2")) if x), b.get("loc"), b.get("pin"), b.get("stcd"),
                       it.get("sl"), it.get("hsn"), it.get("qty"), it.get("unit"), it.get("ass_amt"), it.get("gst_rate"),
                       it.get("cgst"), it.get("sgst"), it.get("igst"), it.get("cess"), it.get("tot_item_val"),
                       t.get("tot_inv_val"), d.get("irn"), d.get("ack_no"), d.get("ack_dt"), problems])
    ws.freeze_panes = "D2"
    ws.auto_filter.ref = ws.dimensions
    out = io.BytesIO()
    (await aside(wb.save, out))
    out.seek(0)
    seller = (docs[0].get("seller") or {}).get("gstin") if docs else "einvoice"
    fname = f"einvoices_{seller}_{datetime.now().strftime('%Y%m%d_%H%M')}.xlsx"
    return StreamingResponse(out, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                             headers={"Content-Disposition": f'attachment; filename="{fname}"',
                                      "Access-Control-Expose-Headers": "Content-Disposition"})


# ── bulk JSON for the portal ─────────────────────────────────────────────────


PORTAL_MAX_BYTES = 2 * 1024 * 1024  # the portal's bulk upload takes one JSON file of up to 2 MB


@router.post("/export")
async def export_json(body: dict = Body(...), current_user: User = Depends(get_current_user)):
    ids = list(body.get("doc_ids") or [])
    if not ids:
        raise HTTPException(400, "Select the invoices to export.")
    docs = await db.gst_einvoice_docs.find({"id": {"$in": ids}}, {"_id": 0}).to_list(len(ids))
    ready = [d for d in docs if d.get("status") in ("ready", "exported", "failed") and not d.get("errors")]
    if not ready:
        raise HTTPException(400, "None of the selected invoices are ready. Fix the errors shown first.")
    sellers = {d["seller"]["gstin"] for d in ready}
    if len(sellers) > 1:
        raise HTTPException(400, "Export one supplier GSTIN at a time — the portal takes a file per GSTIN login.")
    payload = [C.to_irp_json(d) for d in ready]
    data = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")  # compact = smallest file
    if len(data) > PORTAL_MAX_BYTES:
        per = len(data) / len(ready)
        fit = int(PORTAL_MAX_BYTES / per)
        raise HTTPException(400, f"These {len(ready)} invoices make a {len(data) / 1048576:.1f} MB file, and the portal accepts "
                                 f"one file of up to 2 MB. Select about {fit} invoices or fewer (for example one month, or "
                                 "tick them in the list) and download again. Nothing was marked as downloaded.")
    bid = str(uuid.uuid4())
    seller = ready[0]["seller"]["gstin"]
    fname = f"einvoice_{seller}_{datetime.now().strftime('%Y%m%d_%H%M')}.json"
    await db.gst_einvoice_batches.insert_one({"id": bid, "seller_gstin": seller, "doc_ids": [d["id"] for d in ready],
                                              "count": len(ready), "file_name": fname, "created_at": _now(),
                                              "created_by": _uname(current_user)})
    await db.gst_einvoice_docs.update_many({"id": {"$in": [d["id"] for d in ready]}},
                                           {"$set": {"status": "exported", "exported_at": _now(), "batch_id": bid},
                                            "$addToSet": {"batch_ids": bid}})
    return StreamingResponse(io.BytesIO(data), media_type="application/json",
                             headers={"Content-Disposition": f'attachment; filename="{fname}"',
                                      "X-Exported-Count": str(len(ready)),
                                      "X-Skipped-Count": str(len(ids) - len(ready)),
                                      "Access-Control-Expose-Headers": "Content-Disposition, X-Exported-Count, X-Skipped-Count"})


# ── portal results -> IRN ────────────────────────────────────────────────────


async def _write_back_finix(d: dict) -> None:
    info = {"irn": d.get("irn", ""), "ack_no": d.get("ack_no", ""), "ack_dt": d.get("ack_dt", ""),
            "signed_qr": d.get("signed_qr", ""), "status": d.get("status"), "doc_id": d["id"],
            "cancelled_at": d.get("cancelled_at", ""), "updated_at": _now()}
    if d.get("invoice_id"):
        await db.invoices.update_one({"id": d["invoice_id"]}, {"$set": {"einvoice": info}})
    elif (d.get("seller") or {}).get("kind") == "company":
        await db.invoices.update_one({"company_id": d["seller"]["ref_id"],
                                      "invoice_no": {"$regex": f"^{re.escape(d['doc_no'])}$", "$options": "i"},
                                      "invoice_type": {"$in": list(C.FINIX_DOC)}}, {"$set": {"einvoice": info}})


@router.post("/import-results")
async def import_results(files: List[UploadFile] = File(...), seller_gstin: str = Form(""),
                         current_user: User = Depends(get_current_user)):
    rows: List[dict] = []
    for f in files:
        content = await read_upload(f, MAX_FILE)
        if len(content) > MAX_FILE:
            raise HTTPException(413, f"{f.filename} is larger than 30 MB.")
        rows.extend(C.parse_results(f.filename or "results", content))
    if not rows:
        raise HTTPException(400, "No e-invoice results found. Upload the Excel downloaded after Bulk Upload on the "
                                 "e-invoice portal, or the signed e-invoice JSON.")
    g = P.clean_gstin(seller_gstin)
    matched, failed, unmatched = 0, 0, []
    for r in rows:
        flt: Dict[str, Any] = {"doc_no": r["doc_no"]}
        sg = r.get("seller_gstin") or g
        if sg:
            flt["seller.gstin"] = sg
        if r.get("doc_type"):
            flt["doc_type"] = r["doc_type"]
        cands = await db.gst_einvoice_docs.find(flt, {"_id": 0}).to_list(20)
        if r.get("doc_date") and len(cands) > 1:
            cands = [c for c in cands if c.get("doc_date") == r["doc_date"]] or cands
        if not cands:
            unmatched.append(r["doc_no"])
            continue
        d = cands[0]
        if r["status"] == "failed":
            if d.get("status") not in ("registered", "cancelled"):
                d["status"] = "failed"
                d["portal_error"] = r.get("error") or "Not generated"
                await _save(d)
            failed += 1
            continue
        d.update({"irn": r["irn"] or d.get("irn", ""), "ack_no": r.get("ack_no") or d.get("ack_no", ""),
                  "ack_dt": r.get("ack_dt") or d.get("ack_dt", ""), "status": r["status"], "portal_error": "",
                  "registered_at": d.get("registered_at") or _now(),
                  # the portal accepted it — our pre-upload checks no longer apply
                  "errors": [], "warnings": []})
        if r.get("signed_qr"):
            d["signed_qr"] = r["signed_qr"]
        if r.get("signed_invoice"):
            d["signed_invoice"] = r["signed_invoice"]
        if r["status"] == "cancelled" and not d.get("cancelled_at"):
            d["cancelled_at"] = _now()
        await _save(d)
        await _write_back_finix(d)
        matched += 1
    return {"rows": len(rows), "registered": matched, "failed": failed, "unmatched": unmatched[:50],
            "unmatched_count": len(unmatched)}


@router.post("/docs/{did}/cancel")
async def mark_cancelled(did: str, body: dict = Body(default={}), current_user: User = Depends(get_current_user)):
    d = await db.gst_einvoice_docs.find_one({"id": did}, {"_id": 0})
    if not d:
        raise HTTPException(404, "E-invoice document not found.")
    if d.get("status") != "registered":
        raise HTTPException(409, "Only an invoice with an IRN can be marked cancelled.")
    left = C.cancel_window_left(d.get("ack_dt"))
    reasons = {"1": "Duplicate", "2": "Data entry mistake", "3": "Order cancelled", "4": "Others"}
    d.update({"status": "cancelled", "cancelled_at": _now(), "cancelled_by": _uname(current_user),
              "cancel_reason": reasons.get(str(body.get("reason") or "4"), "Others"),
              "cancel_remark": str(body.get("remark") or "")[:100]})
    await _save(d)
    await _write_back_finix(d)
    warn = None
    if left is not None and left < 0:
        warn = ("The IRN is older than 24 hours — the portal does not allow cancelling it. Issue a credit note instead; "
                "marked cancelled here only for your records.")
    return {"doc": _public(d), "warning": warn}


# ── 30-day tracker ───────────────────────────────────────────────────────────


@router.get("/history")
async def history(seller_gstin: str = "", current_user: User = Depends(get_current_user)):
    """Download log (one row per bulk JSON) with how each batch turned out, plus a timeline of IRN registrations and cancellations."""
    g = P.clean_gstin(seller_gstin) if seller_gstin else ""
    bflt: Dict[str, Any] = {"seller_gstin": g} if g else {}
    batches = await db.gst_einvoice_batches.find(bflt, {"_id": 0}).sort("created_at", -1).to_list(500)
    ids = [b["id"] for b in batches]
    by_batch: Dict[str, Dict[str, int]] = {}
    if ids:
        async for r in db.gst_einvoice_docs.aggregate([{"$match": {"batch_ids": {"$in": ids}}}, {"$unwind": "$batch_ids"},
                                                       {"$match": {"batch_ids": {"$in": ids}}},
                                                       {"$group": {"_id": {"b": "$batch_ids", "s": "$status"}, "n": {"$sum": 1}}}]):
            by_batch.setdefault(r["_id"]["b"], {})[r["_id"]["s"] or ""] = r["n"]
    out = []
    for b in batches:
        c = by_batch.get(b["id"], {})
        out.append({**{k: b.get(k) for k in ("id", "file_name", "seller_gstin", "count", "created_at", "created_by")},
                    "registered": c.get("registered", 0), "cancelled": c.get("cancelled", 0), "failed": c.get("failed", 0),
                    "waiting": c.get("exported", 0)})
    dflt: Dict[str, Any] = {"seller.gstin": g} if g else {}
    events: List[Dict[str, Any]] = []
    proj = {"_id": 0, "doc_no": 1, "doc_type": 1, "irn": 1, "buyer.lgl_nm": 1, "seller.gstin": 1, "registered_at": 1,
            "cancelled_at": 1, "cancelled_by": 1, "cancel_reason": 1}
    async for d in db.gst_einvoice_docs.find({**dflt, "$or": [{"registered_at": {"$exists": True, "$ne": ""}},
                                                                {"cancelled_at": {"$exists": True, "$ne": ""}}]}, proj) \
            .sort("registered_at", -1).limit(400):
        base = {"doc_no": d.get("doc_no"), "doc_type": d.get("doc_type"), "irn": d.get("irn", ""),
                "buyer": (d.get("buyer") or {}).get("lgl_nm", ""), "seller_gstin": (d.get("seller") or {}).get("gstin", "")}
        if d.get("registered_at"):
            events.append({**base, "at": d["registered_at"], "event": "IRN generated"})
        if d.get("cancelled_at"):
            events.append({**base, "at": d["cancelled_at"], "event": "IRN cancelled", "by": d.get("cancelled_by", ""),
                           "note": d.get("cancel_reason", "")})
    events.sort(key=lambda e: e["at"], reverse=True)
    return {"batches": out, "events": events[:300]}


@router.get("/tracker")
async def tracker(seller_gstin: str = "", current_user: User = Depends(get_current_user)):
    today = date.today()
    bands = {s["seller_gstin"]: s.get("aato_band") async for s in db.gst_einvoice_settings.find({"type": "band"}, {"_id": 0})}
    flt: Dict[str, Any] = {"status": {"$in": list(OPEN_STATUSES)}}
    if seller_gstin:
        flt["seller.gstin"] = P.clean_gstin(seller_gstin)
    rows = []
    seen = set()
    async for d in db.gst_einvoice_docs.find(flt, {"_id": 0, "signed_invoice": 0}):
        seen.add((d.get("invoice_id") or "", d["seller"]["gstin"], d["doc_no"]))
        rows.append(_track_row(d["seller"]["gstin"], d["seller"].get("lgl_nm"), d["doc_type"], d["doc_no"],
                               d.get("doc_date"), (d.get("totals") or {}).get("tot_inv_val"), d.get("buyer", {}).get("lgl_nm"),
                               d["status"], bands.get(d["seller"]["gstin"], ""), today, doc_id=d["id"]))
    # Finix B2B invoices not yet turned into e-invoices (own companies)
    since = (today - timedelta(days=60)).isoformat()
    companies = {c["id"]: c async for c in db.companies.find({}, {"_id": 0, "id": 1, "name": 1, "gstin": 1})}
    q = {"invoice_type": {"$in": list(C.FINIX_DOC)}, "invoice_date": {"$gte": since},
         "status": {"$nin": ["cancelled", "draft"]}, "client_gstin": {"$nin": [None, ""]}, "einvoice.irn": {"$in": [None, ""]}}
    async for inv in db.invoices.find(q, {"_id": 0, "id": 1, "company_id": 1, "invoice_no": 1, "invoice_type": 1,
                                         "invoice_date": 1, "grand_total": 1, "client_name": 1, "client_gstin": 1}).limit(3000):
        co = companies.get(inv.get("company_id")) or {}
        g = P.clean_gstin(co.get("gstin"))
        if not P.gstin_ok(g) or (seller_gstin and g != P.clean_gstin(seller_gstin)):
            continue
        if bands.get(g) == "below5" or not P.gstin_ok(P.clean_gstin(inv.get("client_gstin"))):
            continue
        no = str(inv.get("invoice_no") or "").upper()
        if (inv["id"], g, no) in seen or ("", g, no) in seen:
            continue
        rows.append(_track_row(g, co.get("name"), C.FINIX_DOC.get(inv.get("invoice_type"), "INV"), no, inv.get("invoice_date"),
                               inv.get("grand_total"), inv.get("client_name"), "not_created", bands.get(g, ""), today,
                               invoice_id=inv["id"], company_id=inv.get("company_id")))
    rows.sort(key=lambda r: (r["days_left"] if r["days_left"] is not None else 999))
    summary = {"total": len(rows), "overdue": sum(1 for r in rows if r["state"] == "overdue"),
               "due_soon": sum(1 for r in rows if r["state"] == "due_soon"),
               "not_created": sum(1 for r in rows if r["status"] == "not_created")}
    return {"rows": rows, "summary": summary}


def _track_row(gstin, seller_name, typ, no, doc_date, total, buyer, status, band, today, **extra) -> dict:
    dl = C.deadline(doc_date or "")
    left = (dl - today).days if dl else None
    if band == "10plus":
        state = "overdue" if left is not None and left < 0 else ("due_soon" if left is not None and left <= 5 else "ok")
    else:
        state = "no_limit" if band in ("5to10",) else "band_unknown"
    return {"seller_gstin": gstin, "seller_name": seller_name, "doc_type": typ, "doc_no": no, "doc_date": doc_date,
            "total": total, "buyer": buyer, "status": status, "aato_band": band, "deadline": dl.isoformat() if dl else "",
            "days_left": left, "state": state, **extra}


# ── e-invoice vs GSTR-1 ──────────────────────────────────────────────────────


@router.get("/gstr1-check")
async def gstr1_check(seller_gstin: str, period: str = Query(..., description="YYYY-MM"),
                      current_user: User = Depends(get_current_user)):
    g = P.clean_gstin(seller_gstin)
    if not re.match(r"^\d{4}-\d{2}$", period or ""):
        raise HTTPException(400, "Period must be YYYY-MM.")
    einv = await db.gst_einvoice_docs.find({"seller.gstin": g, "doc_date": {"$regex": f"^{period}"},
                                            "status": {"$in": ["registered", "cancelled"]}},
                                           {"_id": 0, "signed_invoice": 0}).to_list(20000)
    # GSTR-1 from any GSTR-9 workspace of this GSTIN (uploaded or fetched there)
    ret_ids = [r["id"] async for r in db.gst_annual_returns.find({"gstin": g}, {"_id": 0, "id": 1})]
    g1: Dict[tuple, dict] = {}
    if ret_ids:
        async for ch in db.gst_annual_records.find({"return_id": {"$in": ret_ids}}, {"_id": 0, "records": 1}):
            for rec in ch.get("records") or []:
                if rec.get("src") != "gstr1":
                    continue
                if not (str(rec.get("date") or "").startswith(period) or _period_match(rec.get("period"), period)):
                    continue
                if rec.get("cat") not in ("B2B", "SEZWP", "SEZWOP", "DE", "EXPWP", "EXPWOP", "RCM_OUT"):
                    continue
                typ = {"CN": "CRN", "DN": "DBN"}.get(rec.get("doc"), "INV")
                g1[(typ, rec.get("inv_key"))] = rec
    have_g1 = bool(g1)
    in_einv_not_g1, mismatch, cancelled_in_g1, matched = [], [], [], 0
    einv_keys = set()
    for d in einv:
        key = (d["doc_type"], P.norm_invoice(d["doc_no"])[0])
        einv_keys.add(key)
        rec = g1.get(key)
        t = d.get("totals") or {}
        if d["status"] == "cancelled":
            if rec:
                cancelled_in_g1.append({"doc_no": d["doc_no"], "irn": d.get("irn"), "gstr1_value": rec.get("txval")})
            continue
        if not have_g1:
            continue
        if not rec:
            in_einv_not_g1.append({"doc_no": d["doc_no"], "doc_date": d["doc_date"], "buyer": d["buyer"].get("lgl_nm"),
                                   "taxable": t.get("ass_val"), "irn": d.get("irn")})
            continue
        tax_e = round((t.get("igst", 0) + t.get("cgst", 0) + t.get("sgst", 0)), 2)
        tax_g = round(rec.get("iamt", 0) + rec.get("camt", 0) + rec.get("samt", 0), 2)
        if abs((t.get("ass_val") or 0) - rec.get("txval", 0)) > 1 or abs(tax_e - tax_g) > 1:
            mismatch.append({"doc_no": d["doc_no"], "einv_taxable": t.get("ass_val"), "gstr1_taxable": rec.get("txval"),
                             "einv_tax": tax_e, "gstr1_tax": tax_g})
        else:
            matched += 1
    in_g1_not_einv = [{"doc_no": r.get("inv_no"), "doc_date": r.get("date"), "buyer_gstin": r.get("gstin"),
                       "taxable": r.get("txval")} for k, r in g1.items() if k not in einv_keys]
    return {"seller_gstin": g, "period": period, "gstr1_available": have_g1, "einvoices": len(einv), "matched": matched,
            "in_einvoice_not_gstr1": in_einv_not_g1, "in_gstr1_without_irn": in_g1_not_einv,
            "value_mismatch": mismatch, "cancelled_irn_in_gstr1": cancelled_in_g1,
            "hint": None if have_g1 else ("No GSTR-1 data for this GSTIN yet. Upload the GSTR-1 JSON/PDF in a GSTR-9 "
                                         "workspace for this client (GST Sphere → GSTR-9) and run the check again.")}


def _period_match(p: Any, period: str) -> bool:
    s = str(p or "")
    if s.startswith(period):
        return True
    try:  # GSTR-1 'fp' style MMYYYY
        return len(s) == 6 and f"{s[2:]}-{s[:2]}" == period
    except Exception:
        return False


# ── supplier QR verification ─────────────────────────────────────────────────


async def _irp_keys() -> List[Any]:
    texts = [os.environ.get("EINVOICE_IRP_PUBLIC_KEYS") or ""]
    s = await db.gst_einvoice_settings.find_one({"type": "irp_keys"}, {"_id": 0})
    texts += [k.get("pem", "") for k in (s or {}).get("keys", [])]
    return C.load_public_keys([t for t in texts if t])


@router.post("/verify-qr")
async def verify_qr(body: dict = Body(...), current_user: User = Depends(get_current_user)):
    token = str(body.get("qr") or "").strip()
    try:
        details = C.qr_details(token)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    keys = await _irp_keys()
    verified = C.verify_jwt(token, keys)
    verdict = {True: "Genuine — signed by the Invoice Registration Portal.",
               False: "NOT verified — the signature does not match the IRP keys. Treat this e-invoice with caution.",
               None: "Details read. Add the IRP public key (Settings below) to also check the government signature."}[verified]
    # cross-check with Purchase bills booked in Finix
    match = None
    if details.get("doc_no") and details.get("seller_gstin"):
        p = await db.purchase_invoices.find_one({"supplier_gstin": details["seller_gstin"],
                                                 "invoice_no": {"$regex": f"^{re.escape(str(details['doc_no']))}$", "$options": "i"}},
                                                {"_id": 0, "id": 1, "invoice_no": 1, "grand_total": 1})
        if p:
            booked = P.num(p.get("grand_total"))
            match = {"purchase_id": p.get("id"), "bill_no": p.get("invoice_no"), "booked_total": booked,
                     "same_total": abs(booked - P.num(details.get("total"))) <= 1}
    return {"details": details, "verified": verified, "verdict": verdict, "purchase_match": match,
            "keys_configured": bool(keys)}


@router.get("/irp-keys")
async def get_keys(current_user: User = Depends(get_current_user)):
    s = await db.gst_einvoice_settings.find_one({"type": "irp_keys"}, {"_id": 0})
    keys = [{"name": k.get("name"), "added_at": k.get("added_at")} for k in (s or {}).get("keys", [])]
    return {"keys": keys, "env_keys": bool(os.environ.get("EINVOICE_IRP_PUBLIC_KEYS"))}


@router.post("/irp-keys")
async def add_key(file: UploadFile = File(...), current_user: User = Depends(get_current_user)):
    raw = await read_upload(file, 200_000)
    if len(raw) > 200_000:
        raise HTTPException(413, "Key file too large.")
    text = raw.decode("utf-8", errors="ignore") if b"-----BEGIN" in raw else __import__("base64").b64encode(raw).decode()
    if not C.load_public_keys([text]):
        raise HTTPException(400, "That file is not a public key or certificate. Download it from the e-invoice portal "
                                 "(Help → Downloads → Public Keys).")
    await db.gst_einvoice_settings.update_one({"type": "irp_keys"},
                                              {"$set": {"type": "irp_keys"},
                                               "$push": {"keys": {"name": file.filename, "pem": text, "added_at": _now(),
                                                                  "added_by": _uname(current_user)}}}, upsert=True)
    return {"added": file.filename}


# ── GSTIN health monitor ─────────────────────────────────────────────────────


async def _all_party_gstins() -> Dict[str, dict]:
    out: Dict[str, dict] = {}
    async for c in db.clients.find({"gstin": {"$nin": [None, ""]}}, {"_id": 0, "id": 1, "company_name": 1, "gstin": 1}):
        g = P.clean_gstin(c.get("gstin"))
        if P.gstin_ok(g):
            out.setdefault(g, {"gstin": g, "name": c.get("company_name"), "kind": "client", "ref_id": c.get("id")})
    async for v in db.purchase_invoices.find({"supplier_gstin": {"$nin": [None, ""]}},
                                             {"_id": 0, "supplier_gstin": 1, "supplier_name": 1}).limit(20000):
        g = P.clean_gstin(v.get("supplier_gstin"))
        if P.gstin_ok(g):
            out.setdefault(g, {"gstin": g, "name": v.get("supplier_name"), "kind": "vendor"})
    async for d in db.gst_einvoice_docs.find({}, {"_id": 0, "buyer.gstin": 1, "buyer.lgl_nm": 1}).limit(20000):
        g = P.clean_gstin((d.get("buyer") or {}).get("gstin"))
        if P.gstin_ok(g):
            out.setdefault(g, {"gstin": g, "name": (d.get("buyer") or {}).get("lgl_nm"), "kind": "customer"})
    return out


@router.get("/gstin-monitor")
async def gstin_monitor(current_user: User = Depends(get_current_user)):
    parties = await _all_party_gstins()
    snaps = {s["gstin"]: s async for s in db.gst_gstin_monitor.find({}, {"_id": 0})}
    rows = []
    for g, p in parties.items():
        s = snaps.get(g) or {}
        rows.append({**p, "status": s.get("status") or "", "confirmed": bool(s.get("confirmed")),
                     "previous_status": s.get("previous_status") or "", "changed_at": s.get("changed_at") or "",
                     "checked_at": s.get("checked_at") or "", "legal_name": s.get("legal_name") or "",
                     "format_ok": True})
    bad = [r for r in rows if r["confirmed"] and r["status"] and r["status"].lower() not in ("active", "act")]
    return {"rows": sorted(rows, key=lambda r: (r["status"].lower() in ("active", "act", ""), r["name"] or "")),
            "summary": {"parties": len(rows), "checked": sum(1 for r in rows if r["checked_at"]),
                        "confirmed": sum(1 for r in rows if r["confirmed"]), "not_active": len(bad)}}


@router.post("/gstin-monitor/run")
async def gstin_monitor_run(body: dict = Body(default={}), current_user: User = Depends(get_current_user)):
    """Check the GSTINs not checked for the longest time (default 20 per run — the free lookup has a small quota)."""
    from backend.free_gst_api import lookup_gstin_details

    limit = max(1, min(int(body.get("limit") or 20), 200))
    parties = await _all_party_gstins()
    snaps = {s["gstin"]: s async for s in db.gst_gstin_monitor.find({}, {"_id": 0})}
    order = sorted(parties, key=lambda g: (snaps.get(g) or {}).get("checked_at") or "")
    checked, confirmed, changed = 0, 0, []
    for g in order[:limit]:
        try:
            info = await lookup_gstin_details(g, force_refresh=True)
        except Exception:
            continue
        checked += 1
        prev = snaps.get(g) or {}
        status = str(info.get("status") or "")
        ok = bool(info.get("status_confirmed"))
        confirmed += ok
        doc = {"gstin": g, "name": parties[g].get("name"), "kind": parties[g].get("kind"), "checked_at": _now(),
               "confirmed": ok, "status": status if ok else (prev.get("status") or ""),
               "legal_name": info.get("legal_name") if ok else (prev.get("legal_name") or ""),
               "previous_status": prev.get("status") or "", "changed_at": prev.get("changed_at") or ""}
        if ok and prev.get("status") and prev.get("status") != status:
            doc["changed_at"] = _now()
            changed.append({"gstin": g, "name": doc["name"], "from": prev.get("status"), "to": status})
        await db.gst_gstin_monitor.update_one({"gstin": g}, {"$set": doc}, upsert=True)
    note = None
    if checked and not confirmed:
        note = ("The free GSTIN lookup did not answer, so portal status could not be confirmed. Add a free lookup key "
                "under GST Portal Sync → API Settings, or check these GSTINs on the GST portal.")
    return {"checked": checked, "confirmed": confirmed, "changed": changed, "remaining": max(0, len(order) - limit),
            "note": note}


# ── per-client status board ──────────────────────────────────────────────────


@router.get("/status-board")
async def status_board(fy: str = "", current_user: User = Depends(get_current_user)):
    today = date.today()
    fy = fy or _fy(today.isoformat())
    clients = await db.clients.find({"gstin": {"$nin": [None, ""]}, "status": {"$ne": "archived"}},
                                    {"_id": 0, "id": 1, "company_name": 1, "gstin": 1}).to_list(5000)
    rows: Dict[str, dict] = {}
    for c in clients:
        g = P.clean_gstin(c.get("gstin"))
        if P.gstin_ok(g):
            rows[g] = {"gstin": g, "name": c.get("company_name"), "client_id": c.get("id"),
                       "einvoice": {"registered": 0, "pending": 0, "failed": 0, "overdue": 0},
                       "gstr9": None, "reco_2b": None, "gstin_status": ""}
    async for c in db.companies.find({"gstin": {"$nin": [None, ""]}}, {"_id": 0, "id": 1, "name": 1, "gstin": 1}):
        g = P.clean_gstin(c.get("gstin"))
        if P.gstin_ok(g) and g not in rows:
            rows[g] = {"gstin": g, "name": c.get("name"), "company_id": c.get("id"), "own": True,
                       "einvoice": {"registered": 0, "pending": 0, "failed": 0, "overdue": 0},
                       "gstr9": None, "reco_2b": None, "gstin_status": ""}
    bands = {s["seller_gstin"]: s.get("aato_band") async for s in db.gst_einvoice_settings.find({"type": "band"}, {"_id": 0})}
    async for d in db.gst_einvoice_docs.find({"fy": fy}, {"_id": 0, "seller.gstin": 1, "status": 1, "doc_date": 1}):
        r = rows.get((d.get("seller") or {}).get("gstin"))
        if not r:
            continue
        st = d.get("status")
        e = r["einvoice"]
        if st == "registered":
            e["registered"] += 1
        elif st == "failed":
            e["failed"] += 1
        elif st in ("invalid", "ready", "exported"):
            e["pending"] += 1
            dl = C.deadline(d.get("doc_date") or "")
            if bands.get(r["gstin"]) == "10plus" and dl and dl < today:
                e["overdue"] += 1
    # The annual return due now is for the financial year that has just ended (FY 2025-26 is filed by
    # 31 Dec 2026), not the running year, so the GSTR-9 column looks at that year.
    gstr9_fy = f"{int(fy[:4]) - 1}-{fy[:4][-2:]}"
    async for ret in db.gst_annual_returns.find({"fy": gstr9_fy}, {"_id": 0, "gstin": 1, "status": 1, "form": 1, "id": 1,
                                                                   "updated_at": 1}):
        r = rows.get(P.clean_gstin(ret.get("gstin")))
        if r:
            r["gstr9"] = {"status": ret.get("status") or "Draft", "return_id": ret.get("id"), "form": ret.get("form"),
                          "updated_at": ret.get("updated_at")}
    async for s in db.gst_reconciliation_sessions.find({}, {"_id": 0, "client_gstin": 1, "period": 1, "created_at": 1})\
            .sort("created_at", -1).limit(5000):
        r = rows.get(P.clean_gstin(s.get("client_gstin")))
        if r and not r["reco_2b"]:
            r["reco_2b"] = {"period": s.get("period"), "at": s.get("created_at")}
    async for m in db.gst_gstin_monitor.find({"confirmed": True}, {"_id": 0, "gstin": 1, "status": 1}):
        if m["gstin"] in rows:
            rows[m["gstin"]]["gstin_status"] = m.get("status") or ""
    for r in rows.values():
        r["aato_band"] = bands.get(r["gstin"], "")
    out = sorted(rows.values(), key=lambda r: (-(r["einvoice"]["overdue"] + r["einvoice"]["failed"]),
                                                -r["einvoice"]["pending"], r["name"] or ""))
    return {"fy": fy, "gstr9_fy": gstr9_fy, "rows": out}
