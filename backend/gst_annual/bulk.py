"""GST Sphere — bulk GSTR-9 / 9C preparation for CA firms (/api/gst-annual/batches).

A batch is a set of annual-return workspaces (one per client GSTIN, same FY) worked together:

* create the workspaces for many clients at once (existing ones are reused),
* drop one ZIP with a folder (or file-name prefix) per GSTIN — every file is routed to its client;
  portal JSON without a GSTIN in its path is routed by the GSTIN inside the file,
* "Process all" recomputes every return in the background (optionally drafting the 9C reasons),
* a status board shows document coverage, headline figures, risk, open items, status and assignee,
  and exports to Excel.

Collection: gst_annual_batches (company-scoped through the tenant layer).
"""
from __future__ import annotations

import asyncio
import io
import json
import logging
import re
import uuid
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Body, Depends, File, HTTPException, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from backend.dependencies import db, get_current_user
from backend.models import User

from . import engine as E
from . import parsers as P
from .router import (MAX_UPLOAD, ReturnIn, _audit, _get, _now, compute_and_snapshot, draft_reasons, ingest,
                     open_or_create_return)
from backend.upload_limits import read_upload
from backend.request_speed import aside

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/gst-annual", tags=["GST Sphere — bulk preparation"])
GSTIN_IN_TEXT = re.compile(r"(?<![0-9A-Z])([0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z])(?![0-9A-Z])")
_JOBS: Dict[str, asyncio.Task] = {}


class BatchClient(BaseModel):
    gstin: str
    legal_name: str = ""
    client_id: Optional[str] = None


class BatchIn(BaseModel):
    name: str = ""
    fy: str
    clients: List[BatchClient] = Field(..., min_length=1, max_length=1000)
    settings: Dict[str, Any] = {}


async def _batch(bid: str) -> dict:
    b = await db.gst_annual_batches.find_one({"id": bid}, {"_id": 0})
    if not b:
        raise HTTPException(404, "Batch not found.")
    return b


async def _add_clients(batch: dict, clients: List[BatchClient], user: User) -> Dict[str, Any]:
    ids = list(batch.get("return_ids") or [])
    created = reused = 0
    errors = []
    for c in clients:
        try:
            ret, new = await open_or_create_return(ReturnIn(gstin=c.gstin, fy=batch["fy"], legal_name=c.legal_name,
                                                            client_id=c.client_id, settings=batch.get("settings") or {}), user)
        except HTTPException as exc:
            errors.append({"gstin": c.gstin, "error": str(exc.detail)})
            continue
        created += new
        reused += not new
        if new:
            from .connector import file_inbox_into
            await file_inbox_into(ret, user)
        if ret["id"] not in ids:
            ids.append(ret["id"])
    await db.gst_annual_batches.update_one({"id": batch["id"]}, {"$set": {"return_ids": ids, "updated_at": _now()}})
    return {"created": created, "reused": reused, "errors": errors, "return_ids": ids}


@router.post("/batches")
async def create_batch(body: BatchIn, current_user: User = Depends(get_current_user)):
    if not re.match(r"^\d{4}-\d{2}$", body.fy.strip()):
        raise HTTPException(400, "Financial year must look like 2025-26.")
    batch = {"id": str(uuid.uuid4()), "name": body.name.strip() or f"GSTR-9 FY {body.fy}", "fy": body.fy.strip(),
             "return_ids": [], "settings": E.settings_of({"settings": body.settings}), "job": None,
             "created_at": _now(), "updated_at": _now(), "created_by": str(current_user.id)}
    await db.gst_annual_batches.insert_one(dict(batch))
    res = await _add_clients(batch, body.clients, current_user)
    return {**batch, **res}


@router.get("/batches")
async def list_batches(current_user: User = Depends(get_current_user)):
    batches = await db.gst_annual_batches.find({}, {"_id": 0}).sort("created_at", -1).to_list(200)
    wanted = list({i for b in batches for i in (b.get("return_ids") or [])})
    facts: Dict[str, list] = {}  # return id -> (filed, computed, high risk); the returns are read once for all batches
    if wanted:
        async for r in db.gst_annual_returns.find({"id": {"$in": wanted}}, {"_id": 0, "id": 1, "status": 1, "snapshot": 1}):
            snapshot = r.get("snapshot")
            facts.setdefault(r["id"], []).append(
                (r.get("status") == "Filed", bool(snapshot), (snapshot or {}).get("risk_level") == "High"))
    out = []
    for b in batches:
        rets = [f for i in set(b.get("return_ids") or []) for f in facts.get(i, [])]
        out.append({**b, "count": len(rets), "filed": sum(f[0] for f in rets),
                    "computed": sum(f[1] for f in rets), "high_risk": sum(f[2] for f in rets)})
    return out


def _months(fy: str) -> List[str]:
    s = int(fy[:4])
    return [f"{m:02d}{s}" for m in range(4, 13)] + [f"{m:02d}{s + 1}" for m in (1, 2, 3)]


async def board_rows(batch: dict) -> List[dict]:
    ids = batch.get("return_ids") or []
    rets = {r["id"]: r for r in await db.gst_annual_returns.find({"id": {"$in": ids}}, {"_id": 0, "overrides": 0, "class_overrides": 0}).to_list(2000)}
    docs = await db.gst_annual_docs.find({"return_id": {"$in": ids}, "purged": {"$ne": True}},
                                         {"_id": 0, "return_id": 1, "doc_type": 1, "periods": 1}).to_list(50000)
    months = set(_months(batch["fy"]))
    cov: Dict[str, Dict[str, set]] = {}
    for d in docs:
        c = cov.setdefault(d["return_id"], {})
        key = {"GSTR2B_EXCEL": "GSTR2B_JSON"}.get(d["doc_type"], d["doc_type"])
        c.setdefault(key, set()).update(p for p in d.get("periods") or [] if p in months)
    rows = []
    for rid in ids:
        r = rets.get(rid)
        if not r:
            continue
        c = cov.get(rid, {})
        snap = r.get("snapshot") or {}
        rows.append({
            "id": rid, "gstin": r["gstin"], "legal_name": r.get("legal_name") or r.get("trade_name") or "", "state": r.get("state"),
            "client_id": r.get("client_id"), "status": r.get("status"), "assignee_id": r.get("assignee_id"),
            "assignee_name": r.get("assignee_name"), "purged": bool(r.get("purged_at")), "updated_at": r.get("updated_at"),
            "coverage": {"gstr1": len(c.get("GSTR1_JSON", ())), "gstr3b": len(c.get("GSTR3B_JSON", ())), "gstr2b": len(c.get("GSTR2B_JSON", ())),
                         "sales": "SALES_REGISTER" in c, "purchases": "PURCHASE_REGISTER" in c,
                         "sales_returns": "SALES_RETURN_REGISTER" in c, "purchase_returns": "PURCHASE_RETURN_REGISTER" in c, "tb": "TRIAL_BALANCE" in c,
                         "far": "FIXED_ASSET_REGISTER" in c, "fs": "AUDITED_FINANCIALS_PDF" in c},
            "snapshot": snap or None,
        })
    return rows


@router.get("/batches/{bid}")
async def get_batch(bid: str, current_user: User = Depends(get_current_user)):
    b = await _batch(bid)
    return {"batch": b, "rows": await board_rows(b)}


@router.patch("/batches/{bid}")
async def update_batch(bid: str, body: Dict[str, Any] = Body(...), current_user: User = Depends(get_current_user)):
    b = await _batch(bid)
    upd: Dict[str, Any] = {"updated_at": _now()}
    if "name" in body:
        upd["name"] = str(body["name"] or "").strip()[:120] or b["name"]
    if "remove_return_ids" in body:
        upd["return_ids"] = [x for x in b.get("return_ids") or [] if x not in set(body["remove_return_ids"] or [])]
    await db.gst_annual_batches.update_one({"id": bid}, {"$set": upd})
    res = {}
    if body.get("add_clients"):
        res = await _add_clients({**b, **upd}, [BatchClient(**c) for c in body["add_clients"]], current_user)
    return {**(await get_batch(bid, current_user)), **res}


@router.delete("/batches/{bid}")
async def delete_batch(bid: str, current_user: User = Depends(get_current_user)):
    await _batch(bid)
    await db.gst_annual_batches.delete_one({"id": bid})
    return {"deleted": True, "note": "The returns themselves are kept."}


# ── one ZIP for many clients ────────────────────────────────────────────────


def _route(path: str, content: bytes, known: Dict[str, str]) -> Optional[str]:
    """Return id for a file: GSTIN in its folder or file name first, then the GSTIN inside portal JSON."""
    for g in GSTIN_IN_TEXT.findall(path.upper()):
        if g in known:
            return known[g]
    if path.lower().endswith(".json"):
        try:
            obj = json.loads(content.decode("utf-8-sig"))
        except Exception:
            return None
        inner = obj.get("data") if isinstance(obj.get("data"), dict) else {}
        g = P.clean_gstin(str(obj.get("gstin") or inner.get("gstin") or ""))
        return known.get(g)
    if path.lower().endswith(".pdf") or content[:5] == b"%PDF-":
        from . import portal_files as PF
        return known.get(PF.gstin_in(PF.first_page_text(content)))
    if path.lower().endswith((".xlsx", ".xls", ".xlsm")):
        try:
            for d in P.parse_file(path.rsplit("/", 1)[-1], content):
                g = (d.get("meta") or {}).get("gstin")
                if g in known:
                    return known[g]
        except Exception:
            return None
    return None


def _expand(name: str, content: bytes, depth: int = 0) -> List[tuple]:
    """Files inside ZIP / RAR / 7z / TAR archives (and archives inside them), keeping folder names for routing."""
    from . import portal_files as PF

    if depth >= 3:
        return [(name, content)]
    try:
        members = PF.extract_archive(name, content)
    except PF.ArchiveError:
        return [(name, content)]  # parse_file reports why it could not be opened
    if members is None:
        return [(name, content)]
    out = []
    for path, data in members:
        if len(data) > MAX_UPLOAD:
            continue
        inner = f"{name.rsplit('.', 1)[0]}/{path}" if depth else path
        out.extend(_expand(inner, data, depth + 1))
    return out


@router.post("/batches/{bid}/upload")
async def batch_upload(bid: str, files: List[UploadFile] = File(...), current_user: User = Depends(get_current_user)):
    b = await _batch(bid)
    rets = await db.gst_annual_returns.find({"id": {"$in": b.get("return_ids") or []}}, {"_id": 0, "id": 1, "gstin": 1, "legal_name": 1}).to_list(2000)
    known = {r["gstin"]: r["id"] for r in rets}
    names = {r["id"]: r.get("legal_name") or r["gstin"] for r in rets}
    routed: Dict[str, List[tuple]] = {}
    unmatched = []
    for f in files:
        raw = await read_upload(f, 500 * 1024 * 1024, refuse=True)
        for path, content in _expand(f.filename or "file", raw):
            rid = _route(path, content, known)
            if rid:
                # keep the GSTIN folder out of the stored file name
                routed.setdefault(rid, []).append((path.rsplit("/", 1)[-1], content))
            else:
                unmatched.append(path)
    summary = []
    for rid, items in routed.items():
        docs = await ingest(rid, items, current_user, None, source="bulk", reject_other_gstin=True)
        summary.append({"return_id": rid, "name": names.get(rid), "files": len(items),
                        "added": sum(1 for d in docs if d.get("id")), "duplicates": sum(1 for d in docs if d.get("duplicate")),
                        "rejected": sum(1 for d in docs if d.get("rejected")),
                        "unknown": sum(1 for d in docs if d.get("doc_type") == "UNKNOWN")})
    return {"routed": summary, "unmatched": unmatched[:200], "unmatched_count": len(unmatched)}


# ── process all in the background ───────────────────────────────────────────


async def _run_batch(bid: str, user: User, draft: bool, use_ai: bool):
    b = await _batch(bid)
    ids = b.get("return_ids") or []
    job = {"state": "running", "total": len(ids), "done": 0, "current": "", "errors": [], "started_at": _now(), "finished_at": None}
    await db.gst_annual_batches.update_one({"id": bid}, {"$set": {"job": job}})
    for rid in ids:
        try:
            ret = await _get(rid)
            job["current"] = ret.get("legal_name") or ret["gstin"]
            await db.gst_annual_batches.update_one({"id": bid}, {"$set": {"job": job}})
            if ret.get("purged_at") or not await db.gst_annual_docs.count_documents({"return_id": rid, "purged": {"$ne": True}}):
                job["errors"].append({"return_id": rid, "name": job["current"], "error": "No documents yet — skipped."})
            else:
                c, snap = await compute_and_snapshot(ret)
                if draft:
                    for table in snap.get("reasons_pending") or []:
                        reasons, source, _ = await draft_reasons(ret, table, use_ai, c)
                        await db.gst_annual_returns.update_one({"id": rid}, {"$set": {f"reasons.{table}": reasons}})
                    if snap.get("reasons_pending"):
                        ret = await _get(rid)
                        await compute_and_snapshot(ret)
                        await _audit(rid, user, "reasons_generated", detail=f"Bulk: tables {', '.join(snap['reasons_pending'])}")
        except Exception as exc:  # one bad return must not stop the batch
            logger.exception("Batch %s: return %s failed", bid, rid)
            job["errors"].append({"return_id": rid, "name": job.get("current"), "error": str(getattr(exc, "detail", "") or exc)[:300]})
        job["done"] += 1
        await db.gst_annual_batches.update_one({"id": bid}, {"$set": {"job": job}})
    job.update(state="done", current="", finished_at=_now())
    await db.gst_annual_batches.update_one({"id": bid}, {"$set": {"job": job, "updated_at": _now()}})


@router.post("/batches/{bid}/process")
async def process_batch(bid: str, body: Dict[str, Any] = Body(default={}), current_user: User = Depends(get_current_user)):
    b = await _batch(bid)
    running = _JOBS.get(bid)
    if running and not running.done():
        raise HTTPException(409, "This batch is already being processed.")
    st = E.settings_of({"settings": b.get("settings") or {}})
    draft = bool(body.get("draft_reasons", st.get("auto_reasons", True)))
    use_ai = bool(body.get("use_ai", False))   # rule-based by default: predictable for a whole batch
    if body.get("wait"):          # inline run, for scripts and tests
        await _run_batch(bid, current_user, draft, use_ai)
        return {"started": True, "finished": True, "total": len(b.get("return_ids") or [])}
    _JOBS[bid] = asyncio.create_task(_run_batch(bid, current_user, draft, use_ai))
    return {"started": True, "total": len(b.get("return_ids") or [])}


@router.get("/batches/{bid}/export.xlsx")
async def export_board(bid: str, current_user: User = Depends(get_current_user)):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill

    b = await _batch(bid)
    rows = await board_rows(b)
    wb = Workbook()
    ws = wb.active
    ws.title = "Board"
    head = ["Client", "GSTIN", "State", "Status", "Assignee", "GSTR-1 months", "GSTR-3B months", "GSTR-2B months", "Sales reg.",
            "Purchase reg.", "Trial balance", "Asset reg.", "Audited FS", "Turnover (5N)", "Tax payable", "Net ITC",
            "Un-reconciled turnover (5R)", "Un-reconciled ITC (12F)", "Risk score", "Risk", "Validation errors",
            "Reasons pending", "Suppliers to chase", "Computed at"]
    ws.append([f"{b['name']} — FY {b['fy']}"])
    ws["A1"].font = Font(bold=True, size=13)
    ws.append(head)
    for cell in ws[2]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="1E3A8A")
    yn = lambda v: "Yes" if v else "No"  # noqa: E731
    for r in rows:
        s, c = r["snapshot"] or {}, r["coverage"]
        ws.append([r["legal_name"], r["gstin"], r["state"], r["status"], r.get("assignee_name") or "", c["gstr1"], c["gstr3b"], c["gstr2b"],
                   yn(c["sales"]), yn(c["purchases"]), yn(c["tb"]), yn(c["far"]), yn(c["fs"]), s.get("turnover"), s.get("tax_payable"),
                   s.get("net_itc"), s.get("unreconciled_turnover"), s.get("unreconciled_itc"), s.get("risk_score"), s.get("risk_level"),
                   s.get("errors"), ", ".join(s.get("reasons_pending") or []), s.get("suppliers_to_chase"), s.get("computed_at")])
    for i, w in enumerate([34, 18, 14, 11, 16] + [10] * 8 + [16] * 5 + [10, 9, 10, 14, 12, 22], start=1):
        ws.column_dimensions[ws.cell(row=2, column=i).column_letter].width = w
    for row in ws.iter_rows(min_row=3, min_col=14, max_col=18):
        for cell in row:
            cell.number_format = "#,##0.00"
    ws.freeze_panes = "C3"
    buf = io.BytesIO()
    (await aside(wb.save, buf))
    name = re.sub(r"[^A-Za-z0-9]+", "_", b["name"]).strip("_") or "batch"
    return StreamingResponse(io.BytesIO(buf.getvalue()), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                             headers={"Content-Disposition": f'attachment; filename="{name}_FY{b["fy"]}_board.xlsx"'})
