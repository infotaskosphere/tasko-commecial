"""Trademark Sphere — client status: each client's marks, stage and next date; PDF status report; email update; weekly/monthly digest.

Marks are grouped by their client name (else proprietor). Nothing is public: a status report is a PDF you download or an email
you choose to send, and digests go only to the addresses saved for that client.
"""
from __future__ import annotations

import io
import logging
import re
from datetime import date, datetime, timedelta
from typing import Any, Dict, List, Optional
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, EmailStr, Field

from backend.dependencies import db, get_current_user
from backend.models import User
from backend.trademark_portfolio import OWN, _calendar_events, _iso, _need_view
from backend.request_speed import aside

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/trademark-sphere/clients", tags=["Trademark Clients"])
IST = ZoneInfo("Asia/Kolkata")
UNASSIGNED = "Unassigned"
FREQ = ("off", "weekly", "monthly")


def stage_of(status: Optional[str]) -> str:
    s = (status or "").lower()
    if re.search(r"abandon|refus|withdraw|removed|expired|lapsed|reject", s):
        return "Closed"
    if "oppos" in s:
        return "Opposed"
    if "object" in s:
        return "Objected"
    if "regist" in s:
        return "Registered"
    if "advertis" in s or "accepted" in s:
        return "Advertised"
    return "Pending"


def client_of(m: Dict[str, Any]) -> str:
    return (m.get("client_name") or m.get("proprietor") or m.get("applicant_name") or UNASSIGNED).strip() or UNASSIGNED


async def build_clients(today: Optional[date] = None, only: Optional[str] = None) -> List[Dict[str, Any]]:
    today = today or datetime.now(IST).date()
    events = await _calendar_events(today, today - timedelta(days=365), today + timedelta(days=365))
    nxt: Dict[str, Dict[str, Any]] = {}
    for e in events:                                                  # earliest upcoming per mark (overdue first)
        if e.get("tm_id") and (e["tm_id"] not in nxt or e["date"] < nxt[e["tm_id"]]["date"]):
            nxt[e["tm_id"]] = e
    groups: Dict[str, Dict[str, Any]] = {}
    async for m in db.trademark_sphere.find(OWN, {"_id": 0, "id": 1, "word_mark": 1, "application_number": 1, "class_number": 1, "tm_status": 1,
                                                  "client_name": 1, "proprietor": 1, "applicant_name": 1}):
        name = client_of(m)
        if only and name != only:
            continue
        g = groups.setdefault(name, {"client": name, "marks": [], "stages": {}})
        stage = stage_of(m.get("tm_status"))
        e = nxt.get(m["id"])
        g["marks"].append({"id": m["id"], "word_mark": m.get("word_mark"), "application_number": m.get("application_number"),
                           "class_number": m.get("class_number"), "status": m.get("tm_status"), "stage": stage,
                           "next": {"kind": e["kind"], "date": e["date"], "days_left": e["days_left"]} if e else None})
        g["stages"][stage] = g["stages"].get(stage, 0) + 1
    settings = {s["client"]: s async for s in db.tm_client_settings.find({}, {"_id": 0})}
    out = []
    for g in groups.values():
        dated = [m["next"] for m in g["marks"] if m["next"]]
        g["next"] = min(dated, key=lambda n: n["date"]) if dated else None
        g["count"] = len(g["marks"])
        g["settings"] = settings.get(g["client"], {"emails": [], "frequency": "off"})
        out.append(g)
    out.sort(key=lambda g: (g["next"] is None, g["next"]["date"] if g["next"] else "", g["client"].lower()))
    return out


def summary_text(c: Dict[str, Any]) -> str:
    lines = [f"Trademark status — {c['client']}", f"As on {datetime.now(IST).strftime('%d %b %Y')}", ""]
    for m in c["marks"]:
        nxt = f" · next: {m['next']['kind']} on {m['next']['date']}" if m["next"] else ""
        lines.append(f"• {m['word_mark'] or m['application_number']} (Class {m['class_number'] or '-'}, App {m['application_number']}): {m['stage']}{nxt}")
    return "\n".join(lines)


def status_pdf(c: Dict[str, Any]) -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=16 * mm, rightMargin=16 * mm, topMargin=14 * mm, bottomMargin=14 * mm)
    st = getSampleStyleSheet()
    rows = [["Mark", "Class", "Application", "Stage", "Next date"]] + [
        [m["word_mark"] or "-", m["class_number"] or "-", m["application_number"], m["stage"],
         f"{m['next']['kind']} {m['next']['date']}" if m["next"] else "-"] for m in c["marks"]]
    t = Table(rows, repeatRows=1)
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0D3B66")), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                           ("FONTSIZE", (0, 0), (-1, -1), 8), ("GRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#cbd5e1"))]))
    doc.build([Paragraph(f"Trademark status — {c['client']}", st["Title"]), Paragraph(datetime.now(IST).strftime("As on %d %B %Y"), st["Normal"]),
               Spacer(1, 6 * mm), t])
    return buf.getvalue()


class SettingsIn(BaseModel):
    client: str = Field(..., min_length=1, max_length=160)
    emails: List[EmailStr] = Field(default_factory=list, max_length=5)
    frequency: str = Field("off", max_length=10)


class EmailIn(BaseModel):
    client: str = Field(..., min_length=1, max_length=160)
    to_email: EmailStr


async def _send(to: str, c: Dict[str, Any]) -> bool:
    from backend.email_service.service import email_service
    body = summary_text(c)
    return bool(await email_service.send_email(to_email=to, subject=f"Trademark status — {c['client']}", body_plain=body,
                                               body_html="<pre style=\"font-family:Arial,sans-serif;font-size:14px\">" + body.replace("<", "&lt;") + "</pre>",
                                               email_type="transactional"))


@router.get("")
async def clients(user: User = Depends(get_current_user)):
    _need_view(user)
    return {"clients": await build_clients()}


@router.get("/report")
async def report(client: str = Query(..., max_length=160), user: User = Depends(get_current_user)):
    _need_view(user)
    rows = await build_clients(only=client)
    if not rows:
        raise HTTPException(404, "Client not found.")
    safe = re.sub(r"[^A-Za-z0-9 ._-]+", "", client).strip() or "Client"
    return StreamingResponse(io.BytesIO((await aside(status_pdf, rows[0]))), media_type="application/pdf",
                             headers={"Content-Disposition": f'attachment; filename="Status-{safe}.pdf"'})


@router.post("/email")
async def email_update(body: EmailIn, user: User = Depends(get_current_user)):
    _need_view(user)
    rows = await build_clients(only=body.client)
    if not rows:
        raise HTTPException(404, "Client not found.")
    if not await _send(str(body.to_email), rows[0]):
        raise HTTPException(502, "The email could not be sent. Check the email service in settings.")
    return {"sent": True}


@router.put("/settings")
async def save_settings(body: SettingsIn, user: User = Depends(get_current_user)):
    _need_view(user)
    if body.frequency not in FREQ:
        raise HTTPException(400, "Frequency must be off, weekly or monthly.")
    if body.frequency != "off" and not body.emails:
        raise HTTPException(400, "Add at least one email address for the digest.")
    await db.tm_client_settings.update_one({"client": body.client}, {"$set": {"client": body.client, "emails": [str(e) for e in body.emails],
                                                                             "frequency": body.frequency}}, upsert=True)
    return {"ok": True}


async def send_client_digests(today: Optional[date] = None) -> int:
    """Weekly or monthly status email to the addresses saved for each client; runs with the daily check."""
    today = today or datetime.now(IST).date()
    sent = 0
    async for s in db.tm_client_settings.find({"frequency": {"$in": ["weekly", "monthly"]}}, {"_id": 0}):
        gap = 7 if s["frequency"] == "weekly" else 28
        last = _iso(s.get("last_sent"))
        if last and (today - last).days < gap:
            continue
        rows = await build_clients(today, only=s["client"])
        if not rows or not s.get("emails"):
            continue
        ok = False
        for to in s["emails"]:
            try:
                ok = await _send(to, rows[0]) or ok
            except Exception:
                logger.warning("client digest to %s failed", to, exc_info=True)
        if ok:                                                 # an unsent digest is retried on the next daily run
            await db.tm_client_settings.update_one({"client": s["client"]}, {"$set": {"last_sent": today.isoformat()}})
            sent += 1
    return sent
