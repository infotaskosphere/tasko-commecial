"""GST Sphere — supplier follow-up for invoices missing from GSTR-2B (/api/gst-annual/...).

Suppliers whose invoices are in the purchase books but not in GSTR-2B (or appear there with different
values) put the buyer's input tax credit at risk. This module lists them per annual return, keeps their
contact details, sends the reminder by e-mail (the organisation mailbox) or WhatsApp (the company's
connected number, or a wa.me link when none is connected) and tracks each supplier until the invoices
show up in a later GSTR-2B — at which point the follow-up closes itself.

Collections (company-scoped through the tenant layer):
    gst_vendor_contacts    one per supplier GSTIN: name, email, phone (edited here, reused across returns)
    gst_vendor_followups   one per return + supplier: invoices chased, status, every message sent
"""
from __future__ import annotations

import csv
import html
import io
import re
import urllib.parse
import uuid
from typing import Any, Dict, List

import httpx
from fastapi import APIRouter, Body, Depends, HTTPException
from pydantic import BaseModel, Field

from backend.dependencies import db, get_current_user
from backend.models import User

from . import engine as E
from . import parsers as P
from .router import _audit, _compute, _get, _now

router = APIRouter(prefix="/gst-annual", tags=["GST Sphere — supplier follow-up"])

STATUSES = ("open", "sent", "reminded", "responded", "filed", "closed")
DEFAULT_SUBJECT = "Invoices missing from GSTR-2B — {company} ({buyer_gstin}), FY {fy}"
DEFAULT_MESSAGE = (
    "Dear {supplier},\n\n"
    "While reconciling our purchases for FY {fy}, we found {count} invoice(s) from you (GSTIN {supplier_gstin}) "
    "that do not appear correctly in our GSTR-2B. Input tax credit of Rs. {tax} depends on them.\n\n"
    "{invoices}\n\n"
    "Please report them in your GSTR-1 / IFF (or correct the values or our GSTIN, {buyer_gstin}) and confirm once done.\n\n"
    "Regards,\n{company}"
)


def _phone(v: Any) -> str:
    d = re.sub(r"\D", "", str(v or ""))
    if len(d) == 10:
        d = "91" + d
    return d if 11 <= len(d) <= 15 else ""


def _inv_key(r: dict) -> str:
    return P.norm_invoice(r.get("inv_no") or "")[0] or str(r.get("inv_no") or "").strip().upper()


async def _contacts(gstins: List[str]) -> Dict[str, dict]:
    out: Dict[str, dict] = {}
    if not gstins:
        return out
    for p in await db.party_ledgers.find({"gstin": {"$in": gstins}, "party_type": "vendor"},
                                         {"_id": 0, "gstin": 1, "name": 1, "email": 1, "mobile": 1}).to_list(5000):
        out[p["gstin"]] = {"name": p.get("name") or "", "email": p.get("email") or "", "phone": p.get("mobile") or "", "source": "ledger"}
    for c in await db.gst_vendor_contacts.find({"gstin": {"$in": gstins}}, {"_id": 0}).to_list(5000):
        base = out.get(c["gstin"], {})
        out[c["gstin"]] = {"name": c.get("name") or base.get("name", ""), "email": c.get("email") or base.get("email", ""),
                           "phone": c.get("phone") or base.get("phone", ""), "source": "saved"}
    return out


async def supplier_issues(ret: dict) -> Dict[str, Any]:
    """Group the inward reconciliation by supplier and fold in follow-up tracking."""
    c = await _compute(ret)
    rows = c["rec_in"]["rows"]
    present = {(r["gstin"], _inv_key(r)) for r in rows if r.get("portal")}       # in GSTR-2B (this year or the next-year window)
    by: Dict[str, dict] = {}
    for r in rows:
        if r["status"] not in ("books_only", "mismatch") or not r.get("books") or not r.get("gstin"):
            continue
        b, p = r["books"], r.get("portal") or {}
        gap = E.tax_of(b) - E.tax_of(p)
        if r["status"] == "mismatch" and abs(gap) < 1 and abs(float(b.get("txval") or 0) - float(p.get("txval") or 0)) < 1:
            continue
        s = by.setdefault(r["gstin"], {"gstin": r["gstin"], "name": r.get("name") or "", "invoices": [], "tax_at_risk": 0.0})
        s["invoices"].append({"inv_no": r["inv_no"], "date": r.get("date"), "txval": E.r2(float(b.get("txval") or 0)),
                              "tax": E.r2(E.tax_of(b)), "issue": "Not in GSTR-2B" if r["status"] == "books_only" else
                              f"Different in GSTR-2B (tax {E.r2(E.tax_of(p)):,.2f})", "status": r["status"]})
        s["tax_at_risk"] += max(gap, 0.0)
    fups = {f["gstin"]: f for f in await db.gst_vendor_followups.find({"return_id": ret["id"]}, {"_id": 0}).to_list(5000)}
    # suppliers chased earlier whose invoices have all reached GSTR-2B since
    for g, f in fups.items():
        if g not in by:
            by[g] = {"gstin": g, "name": f.get("name") or "", "invoices": [], "tax_at_risk": 0.0}
    contacts = await _contacts(list(by))
    out = []
    for g, s in by.items():
        f = fups.get(g)
        chased = (f or {}).get("invoices") or []
        resolved = [i for i in chased if (g, P.norm_invoice(i["inv_no"])[0] or i["inv_no"].upper()) in present]
        status = (f or {}).get("status") or "open"
        if f and chased and len(resolved) == len(chased) and not s["invoices"] and status not in ("closed",):
            status = "filed"
            if f.get("status") != "filed":
                await db.gst_vendor_followups.update_one({"return_id": ret["id"], "gstin": g},
                                                         {"$set": {"status": "filed", "filed_detected_at": _now()}})
        con = contacts.get(g) or {}
        out.append({**s, "tax_at_risk": E.r2(s["tax_at_risk"]), "name": s["name"] or con.get("name") or "",
                    "contact": {"email": con.get("email", ""), "phone": con.get("phone", ""), "source": con.get("source", "")},
                    "followup": {"status": status, "sent_count": len([h for h in (f or {}).get("history", []) if h.get("ok") or h.get("via") == "link"]),
                                 "last_sent_at": (f or {}).get("last_sent_at"), "history": ((f or {}).get("history") or [])[-10:],
                                 "note": (f or {}).get("note", ""), "chased": len(chased), "resolved": len(resolved)}})
    out.sort(key=lambda x: (x["followup"]["status"] in ("filed", "closed"), -x["tax_at_risk"]))
    totals = {"suppliers": len([x for x in out if x["invoices"]]), "invoices": sum(len(x["invoices"]) for x in out),
              "tax_at_risk": E.r2(sum(x["tax_at_risk"] for x in out)),
              "by_status": {st: sum(1 for x in out if x["followup"]["status"] == st) for st in STATUSES}}
    return {"suppliers": out, "totals": totals, "template": {"subject": DEFAULT_SUBJECT, "message": DEFAULT_MESSAGE}}


@router.get("/returns/{rid}/vendors")
async def list_vendors(rid: str, current_user: User = Depends(get_current_user)):
    return await supplier_issues(await _get(rid))


class ContactIn(BaseModel):
    name: str = ""
    email: str = ""
    phone: str = ""


@router.put("/vendors/contacts/{gstin}")
async def save_contact(gstin: str, body: ContactIn, current_user: User = Depends(get_current_user)):
    g = P.clean_gstin(gstin)
    if not P.gstin_ok(g):
        raise HTTPException(400, "Not a valid GSTIN.")
    email = body.email.strip().lower()
    if email and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        raise HTTPException(400, "Not a valid email address.")
    doc = {"gstin": g, "name": body.name.strip()[:200], "email": email, "phone": _phone(body.phone) or body.phone.strip()[:20],
           "updated_at": _now(), "updated_by": str(current_user.id)}
    await db.gst_vendor_contacts.update_one({"gstin": g}, {"$set": doc, "$setOnInsert": {"id": str(uuid.uuid4())}}, upsert=True)
    return doc


class SendIn(BaseModel):
    gstins: List[str] = Field(..., min_length=1, max_length=500)
    channel: str = "email"               # email | whatsapp
    subject: str = DEFAULT_SUBJECT
    message: str = DEFAULT_MESSAGE


def _fill(tpl: str, ctx: Dict[str, Any]) -> str:
    return re.sub(r"\{(\w+)\}", lambda m: str(ctx.get(m.group(1), m.group(0))), tpl)


def _invoice_lines(invs: List[dict]) -> str:
    return "\n".join(f"  • {i['inv_no']} dated {i.get('date') or '-'} — taxable Rs. {i['txval']:,.2f}, tax Rs. {i['tax']:,.2f} ({i['issue']})"
                     for i in invs)


def _invoice_csv(invs: List[dict]) -> bytes:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Invoice no", "Date", "Taxable value", "Tax", "Issue"])
    for i in invs:
        w.writerow([i["inv_no"], i.get("date") or "", i["txval"], i["tax"], i["issue"]])
    return buf.getvalue().encode()


async def _send_whatsapp(user: User, phone: str, text: str) -> Dict[str, Any]:
    link = f"https://wa.me/{phone}?text={urllib.parse.quote(text)}"
    try:
        from backend.whatsapp_integration import WA_BRIDGE_URL, resolve_sendable_session
        session_id = await resolve_sendable_session(user, None)
    except Exception:
        return {"ok": False, "link": link, "error": "No WhatsApp number is connected — opened as a WhatsApp link instead."}
    if not session_id:
        return {"ok": False, "link": link, "error": "No WhatsApp number is connected — opened as a WhatsApp link instead."}
    try:
        async with httpx.AsyncClient(timeout=20) as c:
            r = await c.post(f"{WA_BRIDGE_URL}/send", json={"to": phone, "message": text, "sessionId": session_id})
            r.raise_for_status()
        return {"ok": True}
    except Exception as exc:  # bridge down: still let the user send it by hand
        return {"ok": False, "link": link, "error": f"WhatsApp bridge did not accept the message ({exc.__class__.__name__})."}


@router.post("/returns/{rid}/vendors/send")
async def send_followups(rid: str, body: SendIn, current_user: User = Depends(get_current_user)):
    if body.channel not in ("email", "whatsapp"):
        raise HTTPException(400, "Channel must be email or whatsapp.")
    ret = await _get(rid)
    data = await supplier_issues(ret)
    by = {s["gstin"]: s for s in data["suppliers"]}
    company = ret.get("legal_name") or ret.get("trade_name") or "Our company"
    from backend.engagex.common import workspace_company_id
    company_id = workspace_company_id(current_user)
    results = []
    for g in dict.fromkeys(P.clean_gstin(x) for x in body.gstins):
        s = by.get(g)
        if not s or not s["invoices"]:
            results.append({"gstin": g, "ok": False, "error": "Nothing outstanding for this supplier."})
            continue
        ctx = {"supplier": s["name"] or g, "supplier_gstin": g, "company": company, "buyer_gstin": ret["gstin"], "fy": ret["fy"],
               "count": len(s["invoices"]), "tax": f"{s['tax_at_risk']:,.2f}", "invoices": _invoice_lines(s["invoices"])}
        text = _fill(body.message or DEFAULT_MESSAGE, ctx)
        entry: Dict[str, Any] = {"id": str(uuid.uuid4()), "at": _now(), "channel": body.channel, "by": str(current_user.id)}
        if body.channel == "email":
            to = s["contact"]["email"]
            if not to:
                results.append({"gstin": g, "ok": False, "error": "No email address saved for this supplier."})
                continue
            entry["to"] = to
            subject = _fill(body.subject or DEFAULT_SUBJECT, ctx)
            html_body = ("<div style='font-family:Arial,sans-serif;font-size:14px;line-height:1.5'>"
                         + "<br>".join(html.escape(line) for line in text.split("\n")) + "</div>")
            try:
                from backend.org_mail import attachment, send_org_email
                await send_org_email(company_id=company_id, to_email=to, subject=subject, html_body=html_body, text_body=text,
                                     attachments=[attachment(f"Missing_invoices_{g}.csv", _invoice_csv(s["invoices"]), "text/csv")],
                                     email_type="gst_vendor_followup", acting_user_id=str(current_user.id))
                entry["ok"] = True
            except HTTPException as exc:
                entry.update(ok=False, error=str(exc.detail))
            except Exception as exc:
                entry.update(ok=False, error=str(exc) or exc.__class__.__name__)
        else:
            phone = _phone(s["contact"]["phone"])
            if not phone:
                results.append({"gstin": g, "ok": False, "error": "No mobile number saved for this supplier."})
                continue
            entry["to"] = phone
            entry.update(await _send_whatsapp(current_user, phone, text))
        prev = await db.gst_vendor_followups.find_one({"return_id": rid, "gstin": g}, {"_id": 0, "status": 1, "history": 1})
        sent_before = any(h.get("ok") for h in (prev or {}).get("history", []))
        upd: Dict[str, Any] = {"name": s["name"], "invoices": s["invoices"], "updated_at": _now()}
        if entry.get("ok") or entry.get("link"):
            upd["status"] = "reminded" if sent_before else "sent"
            upd["last_sent_at"] = entry["at"]
        await db.gst_vendor_followups.update_one(
            {"return_id": rid, "gstin": g},
            {"$set": upd, "$push": {"history": {**{k: v for k, v in entry.items() if k != "link"}, **({"via": "link"} if entry.get("link") else {})}},
             "$setOnInsert": {"id": str(uuid.uuid4()), "created_at": _now()}}, upsert=True)
        results.append({"gstin": g, **{k: v for k, v in entry.items() if k in ("ok", "error", "link", "to")}})
    ok = sum(1 for r in results if r.get("ok"))
    await _audit(rid, current_user, "vendor_followup", detail=f"{body.channel}: {ok} sent, {len(results) - ok} not sent")
    return {"results": results, "sent": ok}


@router.patch("/returns/{rid}/vendors/{gstin}")
async def update_followup(rid: str, gstin: str, body: Dict[str, Any] = Body(...), current_user: User = Depends(get_current_user)):
    await _get(rid)
    upd: Dict[str, Any] = {"updated_at": _now()}
    if "status" in body:
        if body["status"] not in STATUSES:
            raise HTTPException(400, "Unknown status.")
        upd["status"] = body["status"]
    if "note" in body:
        upd["note"] = str(body["note"] or "")[:1000]
    g = P.clean_gstin(gstin)
    await db.gst_vendor_followups.update_one({"return_id": rid, "gstin": g}, {"$set": upd, "$setOnInsert": {"id": str(uuid.uuid4()),
                                             "created_at": _now(), "history": [], "invoices": []}}, upsert=True)
    await _audit(rid, current_user, "vendor_followup_status", detail=f"{g}: {upd.get('status', '')} {upd.get('note', '')}".strip())
    return {"ok": True}
