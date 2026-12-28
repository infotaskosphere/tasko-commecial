"""Trademark Sphere — share one mark's current status with the client as a firm-branded PDF, by download or WhatsApp."""
from __future__ import annotations

import base64
import io
import logging
import re
from datetime import datetime
from typing import Any, Dict, Optional
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from backend.dependencies import db, get_current_user
from backend.models import User
from backend.tm_clients import client_of, stage_of
from backend.trademark_portfolio import _calendar_events, _need_view
from backend.request_speed import aside

logger = logging.getLogger("tm_share")
router = APIRouter(prefix="/api/trademark-sphere/share", tags=["Trademark Share"])
IST = ZoneInfo("Asia/Kolkata")
STAGES = ["Filed", "Examined", "Published", "Registered"]
STAGE_INDEX = {"Registered": 3, "Advertised": 2, "Published": 2, "Accepted": 2, "Objected": 1, "Opposed": 2, "Formalities": 0,
               "Refused": 1, "Abandoned": 1, "Withdrawn": 1}


def _digits(phone: str) -> str:
    d = re.sub(r"\D", "", str(phone or ""))
    if len(d) == 10:
        d = "91" + d
    return d if 11 <= len(d) <= 15 else ""


async def firm_profile(user: User) -> Dict[str, Any]:
    """Name, contact lines and logo for the PDF header: the firm the user chose for trademark reports, else their own company."""
    uid = str(getattr(user, "id", "") or "")
    pref = await db.trademark_qc_branding.find_one({"user_id": uid}) or {}
    cid = pref.get("default_company_id") or getattr(user, "company_id", None)
    company = (await db.companies.find_one({"id": cid}, {"_id": 0}) if cid else None) or {}
    name = company.get("name") or company.get("company_name") or pref.get("default_company_name") or "Trade mark attorneys"
    contact = " · ".join(x for x in (company.get("phone"), company.get("email"), company.get("website")) if x)
    address = ", ".join(x for x in (company.get("address"), company.get("city"), company.get("state")) if x)
    return {"name": name, "address": address, "contact": contact, "logo": company.get("logo_base64") or "",
            "tagline": pref.get("tagline") or "", "footer": pref.get("footer") or ""}


async def mark_status(tm_id: str) -> Dict[str, Any]:
    m = await db.trademark_sphere.find_one({"id": tm_id}, {"_id": 0})
    if not m:
        raise HTTPException(404, "Application not found.")
    events = [e for e in await _calendar_events(datetime.now(IST).date()) if e.get("tm_id") == tm_id]
    events.sort(key=lambda e: e["date"])
    nxt = next((e for e in events if e["days_left"] >= 0), events[0] if events else None)
    status = m.get("tm_status") or "Status not fetched yet"
    return {"id": tm_id, "word_mark": m.get("word_mark") or "", "application_number": m.get("application_number") or "",
            "class_number": m.get("class_number") or "", "status": status, "stage": stage_of(m.get("tm_status")),
            "client": client_of(m), "proprietor": m.get("proprietor") or m.get("applicant_name") or "",
            "filing_date": str(m.get("filing_date") or "")[:10], "valid_upto": str(m.get("valid_upto") or "")[:10],
            "goods": (m.get("goods_services") or m.get("goods") or "")[:240],
            "next": {"kind": nxt["kind"], "date": nxt["date"], "days_left": nxt["days_left"]} if nxt else None,
            "client_id": m.get("client_id")}


def _next_text(n: Optional[Dict[str, Any]]) -> str:
    if not n:
        return "No action pending"
    label = {"reply": "Reply to examination report due", "hearing": "Hearing", "renewal": "Renewal due"}.get(n["kind"], n["kind"].replace("_", " ").capitalize() + " due")
    return f"{label} on {datetime.fromisoformat(n['date']).strftime('%d %b %Y')}"


def default_message(s: Dict[str, Any], firm: str) -> str:
    brand = s["word_mark"] or f"application {s['application_number']}"
    lines = [f"Hello {s['client']},", "", f"Current status of your trade mark {brand} (Application {s['application_number']}"
             + (f", Class {s['class_number']}" if s["class_number"] else "") + f"): {s['status']}."]
    if s["next"]:
        lines.append(_next_text(s["next"]) + ".")
    lines += ["The full status report is attached.", "", f"Regards,", firm]
    return "\n".join(lines)


def status_pdf(s: Dict[str, Any], firm: Dict[str, Any]) -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import Image, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    navy = colors.HexColor("#0D3B66")
    st = getSampleStyleSheet()
    small = ParagraphStyle("s", parent=st["Normal"], fontSize=8, textColor=colors.HexColor("#475569"), leading=11)
    firm_name = ParagraphStyle("f", parent=st["Normal"], fontSize=15, textColor=navy, leading=18, fontName="Helvetica-Bold")
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=16 * mm, rightMargin=16 * mm, topMargin=12 * mm, bottomMargin=16 * mm,
                            title=f"Trademark status - {s['word_mark'] or s['application_number']}", author=firm["name"])
    story = []
    left = [Paragraph(firm["name"], firm_name)]
    for line in (firm["tagline"], firm["address"], firm["contact"]):
        if line:
            left.append(Paragraph(line, small))
    logo = None
    if firm["logo"]:
        try:
            raw = firm["logo"].split(",", 1)[-1]
            logo = Image(io.BytesIO(base64.b64decode(raw)), width=22 * mm, height=22 * mm, kind="proportional")
        except Exception:
            logo = None
    head = Table([[logo or "", left]], colWidths=[26 * mm, None] if logo else [1 * mm, None])
    head.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("LINEBELOW", (0, 0), (-1, 0), 2, navy), ("BOTTOMPADDING", (0, 0), (-1, 0), 6)]))
    story += [head, Spacer(1, 6 * mm), Paragraph("Trademark status report", ParagraphStyle("t", parent=st["Title"], fontSize=16, textColor=navy, alignment=0)),
              Paragraph(datetime.now(IST).strftime("As on %d %B %Y"), small), Spacer(1, 4 * mm)]
    rows = [["Brand", s["word_mark"] or "-"], ["Application no.", s["application_number"] or "-"], ["Class", s["class_number"] or "-"],
            ["Proprietor / client", s["proprietor"] or s["client"] or "-"], ["Filing date", s["filing_date"] or "-"],
            ["Current status", s["status"]], ["Next date", _next_text(s["next"])]]
    if s["valid_upto"]:
        rows.append(["Valid up to", s["valid_upto"]])
    if s["goods"]:
        rows.append(["Goods / services", Paragraph(s["goods"], small)])
    t = Table(rows, colWidths=[42 * mm, None])
    t.setStyle(TableStyle([("FONTSIZE", (0, 0), (-1, -1), 9), ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#f1f5f9")),
                           ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#cbd5e1")), ("VALIGN", (0, 0), (-1, -1), "TOP"),
                           ("FONTNAME", (1, 5), (1, 5), "Helvetica-Bold")]))
    story += [t, Spacer(1, 6 * mm)]
    idx = STAGE_INDEX.get(s["stage"], STAGE_INDEX.get(s["status"], 0))
    cells = [[f"{'■' if i <= idx else '□'} {name}" for i, name in enumerate(STAGES)]]
    tl = Table(cells)
    tl.setStyle(TableStyle([("FONTSIZE", (0, 0), (-1, -1), 9), ("TEXTCOLOR", (0, 0), (-1, -1), navy), ("BOX", (0, 0), (-1, -1), 0.4, colors.HexColor("#cbd5e1"))]))
    story += [Paragraph("Progress", st["Heading4"]), tl, Spacer(1, 8 * mm),
              Paragraph("This report shows the status held on our records from the Trade Marks Registry data on the date above. "
                        "It is for information and is not a legal opinion.", small)]

    def footer(canvas, d):
        canvas.saveState()
        canvas.setFont("Helvetica", 7.5)
        canvas.setFillColor(colors.HexColor("#64748b"))
        canvas.drawString(16 * mm, 9 * mm, (firm["footer"] or firm["name"])[:110])
        canvas.drawRightString(A4[0] - 16 * mm, 9 * mm, f"Page {d.page}")
        canvas.restoreState()
    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    return buf.getvalue()


async def whatsapp_state(user: User) -> Dict[str, Any]:
    """Is there a connected WhatsApp number this user may send from? Never raises; says why not."""
    try:
        from backend.whatsapp_integration import _has_wa_access, resolve_sendable_session
        if not await _has_wa_access(user):
            return {"connected": False, "reason": "You don't have WhatsApp access yet. Request it on the WhatsApp page."}
        sid = await resolve_sendable_session(user, None)
        if not sid:
            return {"connected": False, "reason": "No WhatsApp number is connected. Connect one in Admin, WhatsApp."}
        return {"connected": True, "session_id": sid}
    except HTTPException as e:
        return {"connected": False, "reason": "No WhatsApp number is connected. Connect one in Admin, WhatsApp." if e.status_code == 503 else str(e.detail)}
    except Exception:
        logger.warning("whatsapp state failed", exc_info=True)
        return {"connected": False, "reason": "WhatsApp could not be reached right now. Try again in a minute."}


async def client_phone(s: Dict[str, Any]) -> str:
    cl = None
    if s.get("client_id"):
        cl = await db.clients.find_one({"id": s["client_id"]}, {"_id": 0, "phone": 1, "contact_persons": 1})
    if not cl and s.get("client"):
        cl = await db.clients.find_one({"company_name": s["client"]}, {"_id": 0, "phone": 1, "contact_persons": 1})
    if not cl:
        return ""
    for ph in [cl.get("phone")] + [c.get("phone") for c in cl.get("contact_persons") or []]:
        if _digits(ph):
            return _digits(ph)
    return ""


@router.get("/{tm_id}")
async def preview(tm_id: str, user: User = Depends(get_current_user)):
    _need_view(user)
    s = await mark_status(tm_id)
    firm = await firm_profile(user)
    return {"mark": s, "firm": {k: v for k, v in firm.items() if k != "logo"}, "has_logo": bool(firm["logo"]),
            "phone": await client_phone(s), "message": default_message(s, firm["name"]), "whatsapp": await whatsapp_state(user)}


def _file_name(s: Dict[str, Any]) -> str:
    base = re.sub(r"[^A-Za-z0-9 ._-]+", "", f"{s['word_mark'] or s['application_number']} status").strip() or "Trademark status"
    return base + ".pdf"


@router.get("/{tm_id}/pdf")
async def download(tm_id: str, user: User = Depends(get_current_user)):
    _need_view(user)
    s = await mark_status(tm_id)
    data = (await aside(status_pdf, s, await firm_profile(user)))
    return StreamingResponse(io.BytesIO(data), media_type="application/pdf", headers={"Content-Disposition": f'attachment; filename="{_file_name(s)}"'})


class WhatsAppShare(BaseModel):
    to: str = Field(..., min_length=8, max_length=20)
    message: str = Field("", max_length=1500)


@router.post("/{tm_id}/whatsapp")
async def send_whatsapp(tm_id: str, body: WhatsAppShare, user: User = Depends(get_current_user)):
    """One click: build the branded PDF and send it, with the message as the caption, from the firm's connected WhatsApp."""
    _need_view(user)
    to = _digits(body.to)
    if not to:
        raise HTTPException(400, "Enter the client's WhatsApp number with country code, for example 98765 43210.")
    state = await whatsapp_state(user)
    if not state["connected"]:
        raise HTTPException(409, state["reason"])
    s = await mark_status(tm_id)
    firm = await firm_profile(user)
    from backend.whatsapp_integration import WASendMediaRequest, send_media
    res = await send_media(WASendMediaRequest(
        to=to, caption=body.message.strip() or default_message(s, firm["name"]), base64=base64.b64encode((await aside(status_pdf, s, firm))).decode(),
        mime_type="application/pdf", filename=_file_name(s), message_type="trademark", context_id=tm_id, session_id=state["session_id"]), user)
    await db.trademark_sphere.update_one({"id": tm_id}, {"$set": {"last_shared_at": datetime.now(IST).isoformat(), "last_shared_to": to}})
    return {"ok": True, "to": to, "filename": res.get("filename")}
