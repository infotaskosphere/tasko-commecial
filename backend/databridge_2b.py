"""
databridge_2b.py - purchase entries from the client's GSTR-2B.

The file from the GST portal (Excel, JSON, or the ZIP of either) is read and compared with the purchase bills already in
Databridge. Only what is missing is offered; a bill is never entered twice. A credit note becomes a purchase return.
  * GST that cannot be claimed (ITC not available) is added to the purchase cost, unless the person says otherwise
  * a reverse charge bill is entered without GST, because the supplier did not charge any
  * each entry goes to the financial year of its own date
"""
from __future__ import annotations

import asyncio
import io
import json
import zipfile
from collections import OrderedDict
from typing import Any, Dict, List, Optional, Tuple

from bson import Binary
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field

from backend import databridge_tally as dt
from backend.databridge_common import check_fy, db, fy_label_of, get_client, get_settings, norm, now_iso, party_key, require_use, uid
from backend.databridge_checks import state_code
from backend.dependencies import get_current_user
from backend.models import User
from backend.purchase_exports import GST_STATE_NAMES
from backend.upload_limits import read_upload

router = APIRouter(prefix="/databridge/gstr2b", tags=["Databridge"])

MAX_FILE_BYTES = 25 * 1024 * 1024
MAX_ROWS = 20000
NOT_2B = "This is not a GSTR-2B from the GST portal. Open GSTR-2B on the portal, press Download, and upload the Excel or JSON file as it is."


# ---------------------------------------------------------------------------- reading the file


def _values_in_json(obj: Any) -> Dict[Tuple[str, str], float]:
    """The invoice value of each bill, which the shared GSTR-2B reader leaves out."""
    out: Dict[Tuple[str, str], float] = {}

    def walk(x: Any, ctin: str) -> None:
        if isinstance(x, list):
            for y in x:
                walk(y, ctin)
        elif isinstance(x, dict):
            ctin = str(x.get("ctin") or ctin).upper()
            no = x.get("inum") or x.get("ntnum")
            if no and x.get("val") is not None:
                out[(ctin, str(no).strip().lower())] = dt._f(x.get("val"))
            for y in x.values():
                if isinstance(y, (list, dict)):
                    walk(y, ctin)
    walk(obj, "")
    return out


def _read_one(contents: bytes, name: str) -> Dict[str, Any]:
    from backend.gst_annual import parsers as ga, portal_files as pf
    low = name.lower()
    if low.endswith(".json") or contents.lstrip()[:1] in (b"{", b"["):
        try:
            obj = json.loads(contents.decode("utf-8-sig", errors="replace"))
        except ValueError as exc:
            raise ValueError("This JSON file is damaged or not complete. Download it from the portal again.") from exc
        got = ga.parse_gstr2b(obj)
        if not got["records"] and '"docdata"' not in contents[:200000].decode("utf-8", errors="ignore"):
            raise ValueError(NOT_2B)
        values = _values_in_json(obj)
        for r in got["records"]:
            r["val"] = values.get((r["gstin"], str(r["inv_no"]).strip().lower()), 0.0)
        gst = ""
        for body in obj if isinstance(obj, list) else [obj]:
            inner = body.get("data") if isinstance(body, dict) and isinstance(body.get("data"), dict) else body
            gst = gst or str((inner or {}).get("gstin") or "").upper() if isinstance(inner, dict) else gst
        return {"records": got["records"], "periods": got["periods"], "gstin": gst}
    try:
        sheets = ga._sheets(contents, name)
    except Exception as exc:                                        # noqa: BLE001
        raise ValueError("This file could not be opened. Upload the GSTR-2B Excel or JSON from the GST portal.") from exc
    if not pf.is_portal_2b_workbook(sheets):
        raise ValueError(NOT_2B)
    got = pf.parse_gstr2b_excel(sheets, name, ga._rec, ga.parse_date, with_value=True)
    return {"records": got["records"], "periods": got["meta"]["periods"], "gstin": got["meta"].get("gstin") or ""}


def read_2b(contents: bytes, filename: str) -> Dict[str, Any]:
    """{"rows": [...], "periods": [...], "gstin", "left": {"import": n, "isd": n}}. One row per bill, its tax rates added up."""
    files = [(contents, filename)]
    if contents[:2] == b"PK" and filename.lower().endswith(".zip"):
        with zipfile.ZipFile(io.BytesIO(contents)) as z:
            inside = [i for i in z.infolist() if i.filename.lower().endswith((".json", ".xlsx", ".xls")) and not i.is_dir()][:20]
            if not inside or sum(i.file_size for i in inside) > 8 * MAX_FILE_BYTES:
                raise ValueError("There is no GSTR-2B Excel or JSON file in this ZIP." if not inside else "The files in this ZIP are too large.")
            files = [(z.read(i), i.filename) for i in inside]
    records, periods, gstin = [], [], ""
    for data, name in files:
        got = _read_one(data, name)
        records += got["records"]
        periods += got["periods"]
        gstin = gstin or got["gstin"]
    left = {"import": 0, "isd": 0}
    rows: "OrderedDict[str, Dict[str, Any]]" = OrderedDict()
    for r in records:
        if r["cat"] in ("IMPG", "ISD"):
            left["import" if r["cat"] == "IMPG" else "isd"] += 1
            continue
        no = str(r["inv_no"] or "").strip()
        key = f"{r['gstin']}|{norm(no)}|{r['doc']}{'|A' if r['amended'] else ''}"
        row = rows.setdefault(key, {
            "key": key, "gstin": r["gstin"], "name": str(r["name"] or "").strip(), "no": no, "date": r["date"], "doc": r["doc"], "pos": r["pos"], "rcm": bool(r["rcm"]),
            "itc": bool(r["itc_avl"]), "amended": bool(r["amended"]), "original_no": str(r.get("orig_inv") or ""), "taxable": 0.0, "igst": 0.0, "cgst": 0.0, "sgst": 0.0,
            "cess": 0.0, "value": 0.0})
        for k, f in (("taxable", "txval"), ("igst", "iamt"), ("cgst", "camt"), ("sgst", "samt"), ("cess", "csamt")):
            row[k] = round(row[k] + abs(dt._f(r[f])), 2)
        row["value"] = max(row["value"], abs(dt._f(r.get("val"))))
        row["itc"] = row["itc"] and bool(r["itc_avl"])
    if len(rows) > MAX_ROWS:
        raise ValueError(f"This GSTR-2B has more than {MAX_ROWS:,} bills. Upload one month at a time.")
    for row in rows.values():
        worked = round(sum(row[k] for k in ("taxable", "igst", "cgst", "sgst", "cess")), 2)
        bare = row["taxable"] if row["rcm"] else worked
        # the printed value is used when it is the same bill with its round-off; TCS or a typing slip makes it something else
        row["total"] = row["value"] if row["value"] and abs(row["value"] - bare) <= 1.0 else bare
        place = state_code(row["pos"])
        row["pos"] = GST_STATE_NAMES.get(place, "") if place else ""
    return {"rows": list(rows.values()), "periods": sorted(set(periods)), "gstin": gstin, "left": left}


# ---------------------------------------------------------------------------- compared with what is there


async def _compare(client_id: str, rows: List[Dict[str, Any]]) -> None:
    """status: new | have | differs | amended. "differs" = the bill is in Databridge with other figures."""
    from backend.gst_annual.parsers import norm_invoice
    have: Dict[str, List[Dict[str, Any]]] = {}
    for d in await db.databridge_documents.find({"client_id": client_id, "kind": "purchase"}, {
            "_id": 0, "id": 1, "party_name": 1, "party_gstin": 1, "invoice_no": 1, "total": 1, "is_return": 1, "cgst": 1, "sgst": 1, "igst": 1, "cess": 1, "source": 1}).to_list(50000):
        d["_exact"], d["_loose"] = norm(d.get("invoice_no")), norm_invoice(d.get("invoice_no"))[0]
        have.setdefault(party_key(d.get("party_name"), d.get("party_gstin")), []).append(d)
    for r in rows:
        ret = r["doc"] == "CN"
        pool = [d for k in {party_key(r["name"], r["gstin"]), party_key(r["name"])} for d in have.get(k, []) if bool(d.get("is_return")) == ret]
        nos = [n for n in (r["no"], r["original_no"]) if n]
        hit = next((d for d in pool if d["_exact"] in {norm(n) for n in nos}), None) or next(
            (d for d in pool if d["_loose"] and d["_loose"] == norm_invoice(r["no"])[0] and abs(dt.r2(d.get("total")) - r["total"]) <= 1.0), None)
        if not hit:
            r["status"] = "new"
            continue
        r["doc_id"], r["have_total"] = hit["id"], dt.r2(hit.get("total"))
        gst_here = round(sum(dt.r2(hit.get(k)) for k in ("cgst", "sgst", "igst", "cess")), 2)
        gst_2b = round(sum(r[k] for k in ("cgst", "sgst", "igst", "cess")), 2)
        same = abs(r["have_total"] - r["total"]) <= 1.0 and (abs(gst_here - gst_2b) <= 1.0 or r["rcm"] or hit.get("source") == "gstr2b")
        r["status"] = "amended" if r["amended"] else "have" if same else "differs"


def _payload(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    out = {"bills": len(rows), "new": 0, "have": 0, "differs": 0, "amended": 0, "no_itc": 0, "rcm": 0, "notes": 0, "new_total": 0.0}
    for r in rows:
        out[r["status"]] += 1
        if r["status"] == "new":
            out["new_total"] = round(out["new_total"] + (-r["total"] if r["doc"] == "CN" else r["total"]), 2)
            out["no_itc"] += 0 if r["itc"] else 1
            out["rcm"] += 1 if r["rcm"] else 0
            out["notes"] += 1 if r["doc"] == "CN" else 0
    return out


@router.post("/read")
async def read_file(file: UploadFile = File(...), client_id: str = Form(...), current_user: User = Depends(get_current_user)):
    """Read a GSTR-2B and say which of its bills are not in Databridge yet. Nothing is entered."""
    require_use(current_user)
    client = await get_client(current_user, client_id)
    contents = await read_upload(file, MAX_FILE_BYTES)
    if len(contents) > MAX_FILE_BYTES:
        raise HTTPException(413, f"This file is larger than {MAX_FILE_BYTES // (1024 * 1024)} MB.")
    name = file.filename or "gstr2b.xlsx"
    try:
        got = await asyncio.to_thread(read_2b, contents, name)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except zipfile.BadZipFile as exc:
        raise HTTPException(400, "This ZIP file is damaged.") from exc
    if not got["rows"]:
        raise HTTPException(400, "There are no supplier bills in this GSTR-2B.")
    await _compare(client_id, got["rows"])
    upload_id = uid()
    await db.databridge_files.delete_many({"client_id": client_id, "purpose": "gstr2b"})         # an earlier one that was only looked at
    await db.databridge_files.insert_one({"id": upload_id, "client_id": client_id, "purpose": "gstr2b", "name": name, "content": Binary(contents), "created_at": now_iso()})
    own = str(client.get("gstin") or "").strip().upper()
    order = {"new": 0, "differs": 1, "amended": 2, "have": 3}
    rows = sorted(got["rows"], key=lambda r: (order[r["status"]], r["date"] or "9999", r["name"].lower()))
    return {"upload_id": upload_id, "file_name": name, "periods": got["periods"], "gstin": got["gstin"], "left": got["left"], "summary": _payload(rows), "rows": rows,
            "other_gstin": bool(own and got["gstin"] and own != got["gstin"]), "client_gstin": own}


class CreateBody(BaseModel):
    client_id: str
    upload_id: str
    fy: str = ""
    keys: List[str] = Field(default_factory=list)
    no_itc_to_cost: bool = True


def _as_document(r: Dict[str, Any], to_cost: bool) -> Dict[str, Any]:
    tax = {k: r[k] for k in ("cgst", "sgst", "igst", "cess")}
    notes: List[Dict[str, str]] = []
    taxable = r["taxable"]
    if r["rcm"]:
        gst = round(sum(tax.values()), 2)
        tax = dict.fromkeys(tax, 0.0)
        notes.append({"field": "igst_amount", "code": "reverse_charge", "severity": "warn",
                      "message": f"Reverse charge: the supplier did not charge GST, so the entry has none. Pass the reverse charge entry for {gst:,.2f} GST yourself."})
    elif not r["itc"] and to_cost:
        taxable = round(taxable + sum(tax.values()), 2)
        tax = dict.fromkeys(tax, 0.0)
        notes.append({"field": "taxable_amount", "code": "itc_to_cost", "severity": "info", "message": "ITC is not available on this bill, so its GST was added to the purchase cost."})
    elif not r["itc"]:
        notes.append({"field": "igst_amount", "code": "itc_not_available", "severity": "warn", "message": "The GST portal says ITC is not available on this bill."})
    return {"kind": "purchase", "is_return": r["doc"] == "CN", "original_no": r["original_no"] if r["doc"] == "CN" and not r["amended"] else "", "original_date": "", "mode": "accounting",
            "party_name": r["name"] or r["gstin"], "party_gstin": r["gstin"], "invoice_no": r["no"], "invoice_date": r["date"], "place_of_supply": r["pos"], "taxable": taxable, **tax,
            "total": r["total"], "round_off": 0.0, "items": [], "charges": [], "tds": None, "ledgers": {}, "goods_lines": [], "warnings": notes}


@router.post("/create")
async def create_entries(body: CreateBody, current_user: User = Depends(get_current_user)):
    """Make purchase entries of the ticked bills. The comparison is done again, so nothing is entered twice."""
    require_use(current_user)
    from backend.databridge import _apply_party_rule, _has_error, check_gst_type, finalize_doc
    client = await get_client(current_user, body.client_id)
    fy = check_fy(body.fy)
    f = await db.databridge_files.find_one({"id": body.upload_id, "client_id": body.client_id, "purpose": "gstr2b"}, {"_id": 0})
    if not f:
        raise HTTPException(404, "The uploaded GSTR-2B is no longer here. Upload it again.")
    got = await asyncio.to_thread(read_2b, bytes(f["content"]), f.get("name") or "gstr2b.xlsx")
    wanted = set(body.keys)
    rows = [r for r in got["rows"] if r["key"] in wanted]
    await _compare(body.client_id, rows)
    st = await get_settings(body.client_id)
    now, docs, skipped = now_iso(), [], 0
    years: Dict[str, int] = {}
    for r in rows:
        if r["status"] != "new":
            skipped += 1
            continue
        doc = _as_document(r, body.no_itc_to_cost)
        day: Optional[Any] = dt.iso_date(r["date"])
        doc.update({"id": uid(), "client_id": body.client_id, "client_name": client.get("company_name") or "", "fy": fy_label_of(day) if day else fy, "source": "gstr2b",
                    "file_name": f.get("name"), "confidence": 1.0, "extraction_method": "gstr2b", "ai_used": False, "exports": [], "created_by": current_user.id,
                    "created_at": now, "updated_at": now, "gstr2b": {"period": ", ".join(got["periods"]), "itc": r["itc"], "rcm": r["rcm"],
                                                                   **{k: r[k] for k in ("cgst", "sgst", "igst", "cess")}}})
        await _apply_party_rule(body.client_id, doc)
        finalize_doc(doc, doc["fy"], st["options"])
        check_gst_type(doc)
        doc["status"] = "needs_review" if _has_error(doc) or any(w["severity"] in ("error", "warn") for w in doc["warnings"]) else "ready"
        years[doc["fy"]] = years.get(doc["fy"], 0) + 1
        docs.append(doc)
    for i in range(0, len(docs), 1000):
        await db.databridge_documents.insert_many([dict(d) for d in docs[i:i + 1000]])
    await db.databridge_files.delete_one({"id": body.upload_id})
    return {"created": len(docs), "returns": sum(1 for d in docs if d["is_return"]), "ready": sum(1 for d in docs if d["status"] == "ready"),
            "needs_review": sum(1 for d in docs if d["status"] != "ready"), "skipped": skipped, "years": years, "total": round(sum(d["total"] for d in docs), 2)}
