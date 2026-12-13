"""Trademark Sphere — analytics, risk scoring and one-click reports (PDF, Excel, PowerPoint).

Risk: every open look-alike / journal match gets a 0-100 score from how alike the marks are, whether they share a class and
whether the other mark is alive, then a level (Critical / High / Medium / Low) and a recommended action.
Health: a 0-100 score for the whole portfolio, from overdue replies and renewals, open serious risks and renewals due soon.
"""
from __future__ import annotations

import io
import re
from collections import Counter
from datetime import date, datetime, timedelta
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse

from backend.dependencies import db, get_current_user
from backend.models import User
from backend.trademark_portfolio import IST, OWN, _clean, _exam_rows, _iso, _need_view, _notify_managers

router = APIRouter(prefix="/api/trademark-sphere/analytics", tags=["Trademark Analytics"])

BASE = {"exact": 80, "phonetic": 60, "contains": 45, "similar": 35}
LEVELS = (("Critical", 80), ("High", 60), ("Medium", 40), ("Low", 0))
ACTIONS = {
    "Critical": "Act now: consider an opposition (TM-O) or a cease-and-desist, and keep evidence of your earlier use.",
    "High": "Review this week: compare the marks and goods, and prepare an opposition if it is advertised.",
    "Medium": "Watch: keep it on the list and re-check when its status changes.",
    "Low": "No action needed now.",
}


def risk_score(match_type: str, same_class: bool, their_status: Optional[str]) -> int:
    from backend.report_engine import status_kind
    score = BASE.get(match_type or "", 30) + (15 if same_class else 0)
    kind = status_kind(their_status)
    if kind == "dead":
        score *= 0.3
    elif kind == "registered" or "regist" in str(their_status or "").lower():
        score += 5
    return int(max(0, min(100, round(score))))


def risk_level(score: int) -> str:
    return next(name for name, floor in LEVELS if score >= floor)


def health_score(overdue_replies: int, overdue_renewals: int, serious_risks: int, due_30: int) -> int:
    return int(max(0, 100 - min(30, 8 * overdue_replies) - min(30, 10 * overdue_renewals) - min(25, 3 * serious_risks) - min(10, 2 * due_30)))


def _month_keys(today: date, n: int = 12) -> List[str]:
    out, y, m = [], today.year, today.month
    for _ in range(n):
        out.append(f"{y}-{m:02d}")
        m -= 1
        if m == 0:
            y, m = y - 1, 12
    return out[::-1]


async def build_analytics(nice_class: Optional[str] = None, agent: Optional[str] = None, today: Optional[date] = None) -> Dict[str, Any]:
    today = today or datetime.now(IST).date()
    flt: Dict[str, Any] = dict(OWN)
    if nice_class:
        flt["class_number"] = str(nice_class)
    if agent:
        flt["agent_codes"] = agent
    marks = [d async for d in db.trademark_sphere.find(flt, {"_id": 0, "id": 1, "word_mark": 1, "application_number": 1, "class_number": 1,
                                                              "tm_status": 1, "filing_date": 1, "valid_upto": 1, "proprietor": 1})]
    ids = {m["id"] for m in marks}
    by_status: Counter = Counter()
    by_class: Counter = Counter()
    trend: Counter = Counter()
    due_30 = due_90 = overdue_renewals = 0
    for m in marks:
        s = str(m.get("tm_status") or "Unknown").strip() or "Unknown"
        by_status[s] += 1
        by_class[str(m.get("class_number") or "-")] += 1
        fd = _iso(m.get("filing_date"))
        if fd:
            trend[fd.strftime("%Y-%m")] += 1
        if "regist" in s.lower():
            up = _iso(m.get("valid_upto"))
            if up:
                if up < today:
                    overdue_renewals += 1
                elif up <= today + timedelta(days=30):
                    due_30 += 1
                    due_90 += 1
                elif up <= today + timedelta(days=90):
                    due_90 += 1
    exam = [r for r in await _exam_rows(today) if r["id"] in ids and r["exam_state"] == "pending"]
    overdue_replies = sum(1 for r in exam if r.get("exam_days_left") is not None and r["exam_days_left"] < 0)
    risks: List[Dict[str, Any]] = []
    for coll, src in ((db.tm_lookalikes, "look-alike"), (db.tm_journal_hits, "journal")):
        async for d in coll.find({"state": {"$ne": "dismissed"}}, {"_id": 0}).limit(3000):
            if d.get("tm_id") not in ids:
                continue
            sc = risk_score(d.get("match_type"), bool(d.get("same_class")), d.get("their_status"))
            lv = risk_level(sc)
            risks.append({"id": d.get("id"), "source": src, "my_mark": d.get("my_mark"), "their_mark": d.get("their_mark"),
                          "their_class": d.get("their_class"), "their_status": d.get("their_status"), "match_type": d.get("match_type"),
                          "score": sc, "level": lv, "action": ACTIONS[lv], "url": d.get("their_url")})
    risks.sort(key=lambda r: -r["score"])
    levels = Counter(r["level"] for r in risks)
    serious = levels["Critical"] + levels["High"]
    objected = sum(c for s, c in by_status.items() if "object" in s.lower())
    opposed = sum(c for s, c in by_status.items() if "oppos" in s.lower())
    active = sum(c for s, c in by_status.items() if not re.search(r"abandon|refus|withdraw|removed|expired|lapsed|rejected", s, re.I))
    months = _month_keys(today)
    return {
        "generated": today.isoformat(),
        "health": health_score(overdue_replies, overdue_renewals, serious, due_30),
        "health_factors": {"overdue_replies": overdue_replies, "overdue_renewals": overdue_renewals, "serious_risks": serious, "renewals_due_30": due_30},
        "tiles": {"marks": len(marks), "active": active, "objected": objected, "opposed": opposed, "renewals_90": due_90,
                  "replies_pending": len(exam), "replies_overdue": overdue_replies},
        "by_status": [{"label": k, "count": v} for k, v in by_status.most_common()],
        "by_class": [{"label": k, "count": v} for k, v in sorted(by_class.items(), key=lambda kv: (-kv[1], kv[0]))],
        "trend": [{"month": k, "filed": trend.get(k, 0)} for k in months],
        "risk_levels": {name: levels.get(name, 0) for name, _ in LEVELS},
        "top_risks": risks[:25],
    }


@router.get("")
async def analytics(nice_class: Optional[str] = Query(None, max_length=3), agent: Optional[str] = Query(None, max_length=20),
                    user: User = Depends(get_current_user)):
    _need_view(user)
    return await build_analytics(nice_class, agent)


def report_pdf(a: Dict[str, Any], firm: str = "") -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=16 * mm, rightMargin=16 * mm, topMargin=14 * mm, bottomMargin=14 * mm)
    st = getSampleStyleSheet()
    navy = colors.HexColor("#0D3B66")

    def table(rows, widths=None):
        t = Table(rows, colWidths=widths, repeatRows=1)
        t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), navy), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white), ("FONTSIZE", (0, 0), (-1, -1), 8),
                               ("GRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#cbd5e1")), ("VALIGN", (0, 0), (-1, -1), "TOP")]))
        return t
    t = a["tiles"]
    story = [Paragraph(f"Trademark portfolio report{(' — ' + firm) if firm else ''}", st["Title"]), Paragraph(f"Generated {a['generated']}", st["Normal"]), Spacer(1, 6 * mm),
             Paragraph(f"Portfolio health: <b>{a['health']}/100</b>", st["Heading2"]),
             table([["Marks", "Active", "Objected", "Opposed", "Renewals ≤90d", "Replies overdue"],
                    [t["marks"], t["active"], t["objected"], t["opposed"], t["renewals_90"], t["replies_overdue"]]]), Spacer(1, 5 * mm),
             Paragraph("Marks by class", st["Heading3"]), table([["Class", "Marks"]] + [[r["label"], r["count"]] for r in a["by_class"][:20]], [40 * mm, 30 * mm]),
             Spacer(1, 5 * mm), Paragraph("Open risks", st["Heading3"]),
             table([["Level", "Score", "Your mark", "Their mark", "Class", "Status"]] +
                   [[r["level"], r["score"], r["my_mark"], r["their_mark"], r["their_class"], r["their_status"]] for r in a["top_risks"][:20]])]
    doc.build(story)
    return buf.getvalue()


def report_xlsx(a: Dict[str, Any]) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    wb = Workbook()
    head = PatternFill("solid", fgColor="0D3B66")

    def sheet(name, header, rows, first=False):
        ws = wb.active if first else wb.create_sheet()
        ws.title = name
        ws.append(header)
        for c in ws[1]:
            c.font, c.fill = Font(bold=True, color="FFFFFF"), head
        for r in rows:
            ws.append(r)
        for col in ws.columns:
            ws.column_dimensions[col[0].column_letter].width = min(40, max(10, max(len(str(c.value or "")) for c in col) + 2))
    t = a["tiles"]
    sheet("Summary", ["Measure", "Value"], [["Health score", a["health"]], *[[k.replace("_", " ").title(), v] for k, v in t.items()]], first=True)
    sheet("By class", ["Class", "Marks"], [[r["label"], r["count"]] for r in a["by_class"]])
    sheet("By status", ["Status", "Marks"], [[r["label"], r["count"]] for r in a["by_status"]])
    sheet("Filing trend", ["Month", "Filed"], [[r["month"], r["filed"]] for r in a["trend"]])
    sheet("Risks", ["Level", "Score", "Your mark", "Their mark", "Class", "Status", "Match", "Action"],
          [[r["level"], r["score"], r["my_mark"], r["their_mark"], r["their_class"], r["their_status"], r["match_type"], r["action"]] for r in a["top_risks"]])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def report_pptx(a: Dict[str, Any]) -> bytes:
    from pptx import Presentation
    from pptx.util import Pt
    prs = Presentation()
    s = prs.slides.add_slide(prs.slide_layouts[0])
    s.shapes.title.text = "Trademark portfolio review"
    s.placeholders[1].text = f"Generated {a['generated']} · health {a['health']}/100"
    t = a["tiles"]
    s = prs.slides.add_slide(prs.slide_layouts[1])
    s.shapes.title.text = "At a glance"
    tf = s.placeholders[1].text_frame
    tf.text = f"{t['marks']} marks, {t['active']} active"
    for line in (f"{t['objected']} objected, {t['opposed']} opposed", f"{t['renewals_90']} renewals in 90 days", f"{t['replies_overdue']} examination replies overdue"):
        tf.add_paragraph().text = line
    s = prs.slides.add_slide(prs.slide_layouts[1])
    s.shapes.title.text = "Top risks"
    tf = s.placeholders[1].text_frame
    risks = a["top_risks"][:6]
    tf.text = f"{risks[0]['level']} · {risks[0]['my_mark']} vs {risks[0]['their_mark']} ({risks[0]['score']})" if risks else "No open risks"
    for r in risks[1:]:
        p = tf.add_paragraph()
        p.text = f"{r['level']} · {r['my_mark']} vs {r['their_mark']} ({r['score']})"
        p.font.size = Pt(18)
    buf = io.BytesIO()
    prs.save(buf)
    return buf.getvalue()


@router.get("/report")
async def report(format: str = Query("pdf", pattern="^(pdf|xlsx|pptx)$"), nice_class: Optional[str] = Query(None, max_length=3),
                 agent: Optional[str] = Query(None, max_length=20), user: User = Depends(get_current_user)):
    _need_view(user)
    a = await build_analytics(nice_class, agent)
    data, media = {"pdf": (report_pdf, "application/pdf"),
                   "xlsx": (report_xlsx, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
                   "pptx": (report_pptx, "application/vnd.openxmlformats-officedocument.presentationml.presentation")}[format]
    return StreamingResponse(io.BytesIO(data(a)), media_type=media,
                             headers={"Content-Disposition": f'attachment; filename="Trademark-report-{a["generated"]}.{format}"'})


async def send_weekly_digest(today: Optional[date] = None) -> bool:
    """Once a week: the open Critical / High risks and the portfolio health, as an in-app notification to the team."""
    today = today or datetime.now(IST).date()
    st = await db.tm_portfolio_settings.find_one({"type": "digest"}, {"_id": 0}) or {}
    last = _iso(st.get("last_sent"))
    if last and (today - last).days < 7:
        return False
    a = await build_analytics(today=today)
    serious = [r for r in a["top_risks"] if r["level"] in ("Critical", "High")]
    top = "; ".join(f"{r['my_mark']} vs {r['their_mark']} ({r['level']} {r['score']})" for r in serious[:3]) or "no Critical or High risks"
    await _notify_managers(f"Weekly trademark digest · health {a['health']}/100",
                           f"{len(serious)} serious risk(s): {top}. Open Trademark Sphere → Analytics for the full list and a PDF.")
    await db.tm_portfolio_settings.update_one({"type": "digest"}, {"$set": {"type": "digest", "last_sent": today.isoformat()}}, upsert=True)
    return True
