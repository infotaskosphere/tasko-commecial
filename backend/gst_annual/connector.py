"""GST Sphere — portal inbox and the browser connector (/api/gst-annual/connector, /api/gst-annual/inbox).

Every return file that comes from the GST portal — captured by the "GST Sphere Connector" Chrome extension
while the user downloads it from gst.gov.in, or fetched through a GSP — lands in the company's portal inbox:

* the file is recognised by content (GSTR-1 / 3B / 2B JSON or GSTR-2B Excel), with its GSTIN and month(s);
* it is kept (gzip) so bulk 2B reconciliation and later returns can use it;
* it is filed straight into every matching GSTR-9 workspace (same GSTIN, the FY of its month, or the
  Apr–Nov window of the next year for GSTR-1 / 2B), through the same ingestion as a manual upload.

The extension authenticates with a connector key (shown once, revocable) instead of a login session.
Keys live in the central database (they must be found before the tenant is known) and carry the tenant
routing captured when the key was made.

Collections:
    gst_connector_keys   central: key hash, owning company, tenant routing, who made it, last use
    gst_portal_inbox     company-scoped: received portal files
"""
from __future__ import annotations

import gzip
import hashlib
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Any, Dict, List, Optional

from bson import Binary
from fastapi import APIRouter, Body, Depends, File, Header, HTTPException, Query, UploadFile
from fastapi.responses import Response

from backend.dependencies import db, get_current_user
from backend.models import User

from . import parsers as P
from .router import _get, _now, _uname, ingest
from backend.upload_limits import read_upload

router = APIRouter(prefix="/gst-annual", tags=["GST Sphere — portal connector"])
KEY_PREFIX = "gsc_"
PORTAL_TYPES = {"GSTR1_JSON", "GSTR3B_JSON", "GSTR2B_JSON", "GSTR2B_EXCEL", "SYS_GSTR9_JSON"}
MAX_FILE = 20 * 1024 * 1024
MAX_FILES = 40


def _central():
    from backend.engagex.common import raw_db
    return raw_db()


def _hash(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


def fy_of(period: str) -> str:
    """'042025' → '2025-26'; '022026' → '2025-26'."""
    m, y = int(period[:2]), int(period[2:])
    s = y if m >= 4 else y - 1
    return f"{s}-{str(s + 1)[2:]}"


def _target_fys(doc_type: str, periods: List[str]) -> set:
    fys = set()
    for p in periods:
        if len(p) != 6 or not p.isdigit():
            continue
        fys.add(fy_of(p))
        m, y = int(p[:2]), int(p[2:])
        # returns filed Apr–Nov carry amendments / late credit of the year before (GSTR-9 Tables 8, 10, 11, 13)
        if doc_type in ("GSTR1_JSON", "GSTR2B_JSON", "GSTR2B_EXCEL") and 4 <= m <= 11:
            fys.add(f"{y - 1}-{str(y)[2:]}")
    return fys


async def receive_portal_file(filename: str, content: bytes, user: Any, source: str,
                              expect_gstin: Optional[str] = None) -> List[Dict[str, Any]]:
    """Recognise, keep in the inbox and file into matching GSTR-9 workspaces. Returns one summary per document."""
    out = []
    if len(content) > MAX_FILE:
        return [{"filename": filename, "ok": False, "error": "File is larger than 20 MB."}]
    for parsed in P.parse_file(filename or "file", content):
        kind = parsed["doc_type"]
        meta = parsed.get("meta") or {}
        gstin = meta.get("gstin") or ""
        periods = sorted({r.get("period") for r in parsed.get("records", []) if r.get("period")} |
                         {(p.get("period") if isinstance(p, dict) else p) for p in (meta.get("periods") or [])} - {None, ""})
        item = {"filename": parsed["filename"], "doc_type": kind, "label": parsed.get("label"), "gstin": gstin, "periods": periods}
        if kind not in PORTAL_TYPES:
            out.append({**item, "ok": False, "error": "Not a GSTR-1, GSTR-3B or GSTR-2B file — ignored."})
            continue
        if expect_gstin and gstin and gstin != expect_gstin:
            out.append({**item, "ok": False, "error": f"Belongs to {gstin}, not {expect_gstin}."})
            continue
        dup = await db.gst_portal_inbox.find_one({"checksum": parsed["checksum"]}, {"_id": 0, "id": 1, "filed_to": 1})
        if dup:
            inbox_id, filed = dup["id"], list(dup.get("filed_to") or [])
        else:
            inbox_id, filed = str(uuid.uuid4()), []
            await db.gst_portal_inbox.insert_one({
                "id": inbox_id, "gstin": gstin, "doc_type": kind, "label": parsed.get("label"), "periods": periods,
                "filename": parsed["filename"], "size": len(content), "checksum": parsed["checksum"], "source": source,
                "content_gz": Binary(gzip.compress(content)), "received_at": _now(), "received_by": _uname(user), "filed_to": []})
        if gstin:
            fys = _target_fys(kind, periods)
            for ret in await db.gst_annual_returns.find({"gstin": gstin, "fy": {"$in": sorted(fys)}, "purged_at": {"$in": [None, ""]}},
                                                        {"_id": 0, "id": 1, "fy": 1, "legal_name": 1}).to_list(20):
                docs = await ingest(ret["id"], [(parsed["filename"], content)], user, None, source=source, reject_other_gstin=True)
                if any(d.get("id") or d.get("duplicate") for d in docs) and ret["id"] not in {f["return_id"] for f in filed}:
                    filed.append({"return_id": ret["id"], "fy": ret["fy"], "name": ret.get("legal_name") or gstin})
            await db.gst_portal_inbox.update_one({"id": inbox_id}, {"$set": {"filed_to": filed}})
        out.append({**item, "ok": True, "inbox_id": inbox_id, "duplicate": bool(dup), "filed_to": filed})
    return out


# ── connector keys (made by a signed-in user) ────────────────────────────────


@router.post("/connector/keys")
async def create_key(body: Dict[str, Any] = Body(default={}), current_user: User = Depends(get_current_user)):
    from backend.engagex.common import capture_tenant_context
    ctx = capture_tenant_context(current_user)
    secret = KEY_PREFIX + secrets.token_urlsafe(32)
    doc = {"id": str(uuid.uuid4()), "key_hash": _hash(secret), "hint": secret[-6:], "company_id": ctx["company_id"], "ctx": ctx,
           "label": str(body.get("label") or "Browser connector")[:80], "created_by": str(current_user.id),
           "allow_credentials": bool(body.get("allow_credentials")),
           "created_by_name": _uname(current_user), "created_at": _now(), "last_used_at": None, "revoked": False,
           "expires_at": (datetime.now(timezone.utc) + timedelta(days=180)).isoformat()}
    await _central().gst_connector_keys.insert_one(dict(doc))
    return {"id": doc["id"], "key": secret, "label": doc["label"], "expires_at": doc["expires_at"], "allow_credentials": doc["allow_credentials"]}


@router.get("/connector/keys")
async def list_keys(current_user: User = Depends(get_current_user)):
    from backend.engagex.common import workspace_company_id
    cid = workspace_company_id(current_user)
    rows = await _central().gst_connector_keys.find({"company_id": cid, "revoked": False},
                                                    {"_id": 0, "key_hash": 0, "ctx": 0}).sort("created_at", -1).to_list(50)
    return rows


@router.delete("/connector/keys/{kid}")
async def revoke_key(kid: str, current_user: User = Depends(get_current_user)):
    from backend.engagex.common import workspace_company_id
    cid = workspace_company_id(current_user)
    res = await _central().gst_connector_keys.update_one({"id": kid, "company_id": cid}, {"$set": {"revoked": True, "revoked_at": _now()}})
    if not res.matched_count:
        raise HTTPException(404, "Key not found.")
    return {"revoked": True}


async def _resolve_key(key: Optional[str]) -> dict:
    if not key or not key.startswith(KEY_PREFIX):
        raise HTTPException(401, "Connector key missing. Pair the extension again from GST Sphere → Portal Connect.")
    doc = await _central().gst_connector_keys.find_one({"key_hash": _hash(key), "revoked": False}, {"_id": 0})
    if not doc:
        raise HTTPException(401, "This connector key is not valid any more. Make a new one in GST Sphere → Portal Connect.")
    if doc.get("expires_at") and doc["expires_at"] < _now():
        raise HTTPException(401, "This connector key has expired. Make a new one in GST Sphere → Portal Connect.")
    await _central().gst_connector_keys.update_one({"id": doc["id"]}, {"$set": {"last_used_at": _now()}})
    return doc


# ── endpoints the extension calls (key instead of login) ──────────────────────


@router.post("/connector/upload")
async def connector_upload(files: List[UploadFile] = File(...), x_connector_key: Optional[str] = Header(None),
                           page_url: str = Query("")):
    key = await _resolve_key(x_connector_key)
    if len(files) > MAX_FILES:
        raise HTTPException(400, f"At most {MAX_FILES} files at a time.")
    from backend.engagex.common import tenant_context
    user = SimpleNamespace(id=key["created_by"], full_name=f"{key['created_by_name']} (browser connector)", email="")
    results = []
    with tenant_context(key["ctx"]):
        for f in files:
            content = await read_upload(f, MAX_FILE)
            results.extend(await receive_portal_file(f.filename or "download", content, user, "extension"))
    return {"results": results}


@router.get("/connector/status")
async def connector_status(x_connector_key: Optional[str] = Header(None), gstin: str = Query(""), fy: str = Query("")):
    key = await _resolve_key(x_connector_key)
    from backend.engagex.common import tenant_context
    with tenant_context(key["ctx"]):
        recent = await db.gst_portal_inbox.find({}, {"_id": 0, "content_gz": 0}).sort("received_at", -1).to_list(25)
        gstins = sorted({r["gstin"] for r in await db.gst_annual_returns.find({}, {"_id": 0, "gstin": 1}).to_list(5000)} |
                        {c["gstin"].upper() for c in await db.clients.find({"gstin": {"$nin": [None, ""]}}, {"_id": 0, "gstin": 1}).to_list(5000)
                         if P.gstin_ok(str(c.get("gstin") or "").upper())})
        coverage = await _coverage(gstin, fy) if gstin and fy else None
    return {"company_id": key["company_id"], "paired_by": key["created_by_name"], "recent": recent, "gstins": gstins, "coverage": coverage}


async def _coverage(gstin: str, fy: str) -> dict:
    g = P.clean_gstin(gstin)
    s = int(fy[:4])
    months = [f"{m:02d}{s}" for m in range(4, 13)] + [f"{m:02d}{s + 1}" for m in (1, 2, 3)]
    have: Dict[str, set] = {"GSTR1_JSON": set(), "GSTR3B_JSON": set(), "GSTR2B_JSON": set()}
    for d in await db.gst_portal_inbox.find({"gstin": g}, {"_id": 0, "doc_type": 1, "periods": 1}).to_list(5000):
        k = "GSTR2B_JSON" if d["doc_type"] == "GSTR2B_EXCEL" else d["doc_type"]
        if k in have:
            have[k].update(d.get("periods") or [])
    return {"gstin": g, "fy": fy, "months": [{"period": m, "gstr1": m in have["GSTR1_JSON"], "gstr3b": m in have["GSTR3B_JSON"],
                                               "gstr2b": m in have["GSTR2B_JSON"]} for m in months]}


# ── inbox for signed-in users ─────────────────────────────────────────────────


@router.get("/inbox")
async def list_inbox(gstin: str = Query(""), period: str = Query(""), doc_type: str = Query(""), limit: int = Query(200, le=2000),
                     current_user: User = Depends(get_current_user)):
    q: Dict[str, Any] = {}
    if gstin:
        q["gstin"] = {"$in": [P.clean_gstin(x) for x in gstin.split(",") if x.strip()]}
    if period:
        q["periods"] = period
    if doc_type:
        q["doc_type"] = {"$in": doc_type.split(",")}
    return await db.gst_portal_inbox.find(q, {"_id": 0, "content_gz": 0}).sort("received_at", -1).to_list(limit)


@router.get("/inbox/coverage")
async def inbox_coverage(gstin: str, fy: str, current_user: User = Depends(get_current_user)):
    return await _coverage(gstin, fy)


@router.get("/inbox/{iid}/content")
async def inbox_content(iid: str, current_user: User = Depends(get_current_user)):
    d = await db.gst_portal_inbox.find_one({"id": iid}, {"_id": 0, "content_gz": 1, "filename": 1})
    if not d:
        raise HTTPException(404, "Not in the inbox.")
    body = gzip.decompress(bytes(d["content_gz"]))
    mt = "application/json" if d["filename"].lower().endswith(".json") else "application/octet-stream"
    return Response(body, media_type=mt, headers={"Content-Disposition": f'attachment; filename="{d["filename"]}"'})


@router.delete("/inbox/{iid}")
async def delete_inbox(iid: str, current_user: User = Depends(get_current_user)):
    res = await db.gst_portal_inbox.delete_one({"id": iid})
    return {"deleted": res.deleted_count}


@router.post("/inbox/clear")
async def clear_inbox(body: Dict[str, Any] = Body(default={}), current_user: User = Depends(get_current_user)):
    days = int(body.get("older_than_days") or 0)
    q: Dict[str, Any] = {}
    if days > 0:
        q["received_at"] = {"$lt": (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()}
    res = await db.gst_portal_inbox.delete_many(q)
    return {"deleted": res.deleted_count}


async def file_inbox_into(ret: dict, user: Any) -> Dict[str, Any]:
    """File every inbox item of the return's GSTIN and year (and the Apr–Nov window after it) into it."""
    rid = ret["id"]
    s = int(ret["fy"][:4])
    window = [f"{m:02d}{s}" for m in range(4, 13)] + [f"{m:02d}{s + 1}" for m in range(1, 12)]
    items = await db.gst_portal_inbox.find({"gstin": ret["gstin"], "periods": {"$in": window}}, {"_id": 0}).to_list(500)
    results = []
    for it in items:
        if ret["fy"] not in _target_fys(it["doc_type"], it.get("periods") or []):
            continue
        docs = await ingest(rid, [(it["filename"], gzip.decompress(bytes(it["content_gz"])))], user, None,
                            source=it.get("source") or "inbox", reject_other_gstin=True)
        results.append({"filename": it["filename"], "added": sum(1 for d in docs if d.get("id")),
                        "duplicate": sum(1 for d in docs if d.get("duplicate"))})
    return {"files": len(results), "added": sum(r["added"] for r in results), "results": results}


@router.post("/returns/{rid}/pull-inbox")
async def pull_inbox(rid: str, current_user: User = Depends(get_current_user)):
    return await file_inbox_into(await _get(rid), current_user)
