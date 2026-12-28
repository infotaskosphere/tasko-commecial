"""Trademark Sphere — AI drafting: examination (objection) replies, notices of opposition and counter-statements.

A first draft always comes from the statutory templates below, filled with the mark's own record, so it works with no
AI key. When GROQ_API_KEY or GEMINI_API_KEY is set the draft is rewritten by the model, which is told to keep every fact
and bracketed gap. Drafts are saved, edited by the person and exported to Word; filing stays on IP India's portal.
"""
from __future__ import annotations

import io
import json
import logging
import os
import re
import uuid
from datetime import datetime
from html import escape
from typing import Any, Dict, List, Optional
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field

from backend.dependencies import db, get_current_user
from backend.models import User
from backend.trademark_portfolio import _clean, _need_view
from backend.groq_models import text_model, tuning
from backend.request_speed import aside
from backend.page_export import DOCX, clean_html, page_file

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/trademark-sphere/drafting", tags=["Trademark Drafting"])
IST = ZoneInfo("Asia/Kolkata")
KINDS = ("objection", "opposition", "opposition_reply")
KIND_TITLES = {"objection": "Reply to Examination Report", "opposition": "Notice of Opposition (Form TM-O)",
               "opposition_reply": "Counter-statement (Form TM-O)"}

# Trade Marks Act, 1999 — refusal / opposition grounds and the keywords that point to them in an examination report.
GROUNDS: Dict[str, Dict[str, Any]] = {
    "9(1)(a)": {"label": "Not capable of distinguishing", "keys": ("devoid of distinctive", "9(1)(a)", "not capable of distinguishing")},
    "9(1)(b)": {"label": "Descriptive of the goods or services", "keys": ("descriptive", "9(1)(b)", "designate the kind", "quality, quantity")},
    "9(1)(c)": {"label": "Customary in the language or trade", "keys": ("customary", "9(1)(c)", "bona fide and established practices")},
    "9(2)(a)": {"label": "Likely to deceive or cause confusion", "keys": ("deceive", "9(2)(a)")},
    "9(2)(b)": {"label": "Hurts religious susceptibilities", "keys": ("religious", "9(2)(b)")},
    "9(3)": {"label": "Shape of goods", "keys": ("shape of goods", "9(3)")},
    "11(1)": {"label": "Identical or similar to an earlier mark for similar goods", "keys": ("earlier mark", "11(1)", "likelihood of confusion", "similar to")},
    "11(2)": {"label": "Earlier well-known mark (dissimilar goods)", "keys": ("11(2)", "well-known", "well known")},
    "11(3)": {"label": "Passing off / copyright", "keys": ("11(3)", "passing off", "copyright")},
    "12": {"label": "Honest concurrent use", "keys": ("honest concurrent", "section 12")},
    "18(1)": {"label": "Applicant or application not in order", "keys": ("18(1)", "proprietor", "bona fide intention", "user claim", "user date")},
}
OPPOSITION_GROUNDS = ("9(1)(a)", "9(1)(b)", "9(1)(c)", "9(2)(a)", "11(1)", "11(2)", "11(3)", "18(1)")


def detect_grounds(report_text: str) -> List[Dict[str, str]]:
    """Grounds mentioned in pasted examination-report text; section 11(1) is checked last so that a report citing a
    specific section never gets every ground from a generic phrase such as 'similar to'."""
    low = (report_text or "").lower()
    found = []
    for code, g in GROUNDS.items():
        if code == "11(1)":
            hit = "11(1)" in low or "earlier mark" in low or "likelihood of confusion" in low
        else:
            hit = any(k in low for k in g["keys"])
        if hit:
            found.append({"code": code, "label": g["label"]})
    return found


def _paras(items: List[str]) -> str:
    return "\n".join(f"{i}. {t}" for i, t in enumerate(items, 1))


def _ground_reply(code: str, mark: str, goods: str, conflict: str) -> str:
    g = f"Section {code} of the Trade Marks Act, 1999"
    if code.startswith("9(1)"):
        return (f"As to the objection under {g}, the applicant submits that the mark {mark} is inherently distinctive in relation to "
                f"{goods}. It does not describe the character, quality, quantity or intended purpose of the goods or services, and it is "
                f"not a term customary in the language or trade. [Add: meaning or origin of the mark, date of first use, extent of sales and "
                f"advertising, and any evidence of acquired distinctiveness under the proviso to section 9(1).]")
    if code == "11(1)" or code.startswith("11"):
        other = f"the cited mark {conflict}" if conflict else "the cited mark"
        return (f"As to the objection under {g}, the applicant submits that {mark} and {other} are not deceptively similar when compared "
                f"as wholes, visually, phonetically and conceptually, and that the average consumer of {goods} is unlikely to be confused. "
                f"[Add: points of difference between the marks, differences in goods/trade channels, coexistence on the register, and "
                f"consent from the proprietor of the cited mark if available.]")
    if code.startswith("9(2)"):
        return (f"As to the objection under {g}, the applicant submits that {mark} is not likely to deceive the public or to cause confusion, "
                f"nor does it offend any section of the public. [Add: explanation of the mark and its use.]")
    return (f"As to the objection under {g}, the applicant submits that the objection does not apply to {mark} for {goods}. "
            f"[Add: facts and supporting documents.]")


def build_draft(kind: str, mark: Dict[str, Any], grounds: List[str], facts: str = "", opponent: Optional[Dict[str, Any]] = None,
                conflict: str = "") -> str:
    """Statutory template draft. Anything the system cannot know is left in [square brackets] for the person to fill."""
    opponent = opponent or {}
    name = mark.get("word_mark") or "[mark]"
    no = mark.get("application_number") or "[application number]"
    klass = mark.get("class_number") or "[class]"
    goods = (mark.get("goods_and_services") or "").strip()[:300] or "the goods/services applied for"
    applicant = mark.get("proprietor") or mark.get("applicant_name") or "[applicant]"
    today = datetime.now(IST).strftime("%d %B %Y")
    facts_line = facts.strip() or "[Add the facts of the applicant's adoption and use of the mark.]"
    if kind == "objection":
        body = [f"{_ground_reply(g, name, goods, conflict)}" for g in (grounds or ["9(1)(b)"])]
        body.append(f"Use of the mark: {facts_line}")
        body.append("The applicant prays that the objections be withdrawn and the application be accepted and advertised. "
                    "In the alternative, the applicant requests a hearing under section 18(5) before any adverse order is made.")
        return (f"BEFORE THE REGISTRAR OF TRADE MARKS\n\nReply to Examination Report\nApplication No. {no} · Class {klass}\n"
                f"Mark: {name}\nApplicant: {applicant}\nDate: {today}\n\nRespectfully showeth:\n\n" + _paras(
                    [f"The applicant has received the examination report in respect of the above application and submits this reply "
                     f"within the time allowed by rule 33(4) of the Trade Marks Rules, 2017."] + body) +
                "\n\n[Name], Agent for the Applicant\n[Agent code]")
    other = opponent.get("word_mark") or conflict or "[opposed mark]"
    other_no = opponent.get("application_number") or "[opposed application number]"
    if kind == "opposition":
        g_text = [f"Section {g}: {GROUNDS.get(g, {}).get('label', '')}." for g in (grounds or ["11(1)"])]
        return (f"BEFORE THE REGISTRAR OF TRADE MARKS\n\nNotice of Opposition (Form TM-O) under section 21 of the Trade Marks Act, 1999\n"
                f"Opposed application No. {other_no} · Mark: {other}\nOpponent: {applicant}\nDate: {today}\n\n" + _paras(
                    [f"The opponent, {applicant}, is the proprietor of the mark {name} (application/registration No. {no}, Class {klass}) "
                     f"for {goods}.",
                     f"The opponent opposes registration of {other} (application No. {other_no}) advertised in the Trade Marks Journal. "
                     f"This notice is filed within four months of the advertisement, as required by section 21(1) and rule 42.",
                     "The grounds of opposition are:", *g_text,
                     f"Facts and use: {facts_line}",
                     f"The marks {name} and {other} are visually, phonetically and conceptually similar and are used for identical or "
                     f"similar goods, so that confusion or association among the public is likely. [Add: dates of the opponent's first use "
                     f"and registration, sales and advertising figures.]",
                     "The opponent prays that the opposed application be refused and for costs."]) +
                "\n\n[Name], Agent for the Opponent\n[Agent code]")
    # opposition_reply — counter-statement by the applicant of the opposed mark
    return (f"BEFORE THE REGISTRAR OF TRADE MARKS\n\nCounter-statement under rule 44 of the Trade Marks Rules, 2017\n"
            f"Application No. {no} · Mark: {name} · Class {klass}\nApplicant: {applicant}\nOpponent's mark: {other}\nDate: {today}\n\n" + _paras(
                [f"The applicant has received the notice of opposition and files this counter-statement within two months of receiving it.",
                 "The applicant denies each ground of opposition and puts the opponent to strict proof of it.",
                 *[_ground_reply(g, name, goods, other) for g in (grounds or ["11(1)"])],
                 f"Use of the mark: {facts_line}",
                 "The applicant prays that the opposition be dismissed with costs and the application proceed to registration."]) +
            "\n\n[Name], Agent for the Applicant\n[Agent code]")


async def _ai_polish(kind: str, draft: str) -> Optional[str]:
    """Rewrite with the configured model; None when no key is set or the call fails (the template draft stands)."""
    prompt = ("You are an Indian trade mark attorney. Improve the wording of this draft, keep every fact, section reference and "
              "[bracketed gap] exactly, add no new facts, citations or case names, and return only the revised text.\n\n" + draft)
    groq, gem = os.getenv("GROQ_API_KEY", ""), os.getenv("GEMINI_API_KEY", "")
    try:
        if groq:
            from openai import AsyncOpenAI
            client = AsyncOpenAI(api_key=groq, base_url="https://api.groq.com/openai/v1")
            model = text_model("TM_DRAFT_LLM_MODEL")
            r = await client.chat.completions.create(model=model, extra_body=tuning(model),
                                                     messages=[{"role": "user", "content": prompt}], temperature=0.2, max_tokens=4000)
            return (r.choices[0].message.content or "").strip() or None
        if gem:
            from google import genai
            r = await genai.Client(api_key=gem).aio.models.generate_content(
                model=os.getenv("TM_DRAFT_GEMINI_MODEL", "gemini-2.5-flash"), contents=prompt, config={"temperature": 0.2})
            return (r.text or "").strip() or None
    except Exception:
        logger.warning("trademark draft AI call failed", exc_info=True)
    return None


class GenerateIn(BaseModel):
    tm_id: str = Field(..., max_length=60)
    kind: str = Field("objection", max_length=20)
    grounds: List[str] = Field(default_factory=list, max_length=12)
    report_text: str = Field("", max_length=20000)
    facts: str = Field("", max_length=4000)
    conflict: str = Field("", max_length=200)
    opponent_mark: str = Field("", max_length=200)
    opponent_application_no: str = Field("", max_length=20)
    use_ai: bool = True


class SaveIn(BaseModel):
    id: Optional[str] = None
    tm_id: str = Field(..., max_length=60)
    kind: str = Field(..., max_length=20)
    title: str = Field("", max_length=200)
    body: str = Field(..., max_length=60000)
    html: str = Field("", max_length=200_000)         # the page as laid out in the Word editor, when it was edited
    grounds: List[str] = Field(default_factory=list, max_length=12)


class ExportIn(BaseModel):
    title: str = Field("Draft", max_length=200)
    body: str = Field(..., max_length=60000)
    html: str = Field("", max_length=200_000)
    options: Dict[str, Any] = Field(default_factory=dict)


@router.get("/grounds")
async def grounds(user: User = Depends(get_current_user)):
    _need_view(user)
    return {"grounds": [{"code": c, "label": g["label"]} for c, g in GROUNDS.items()], "opposition": list(OPPOSITION_GROUNDS)}


@router.post("/detect")
async def detect(body: Dict[str, Any], user: User = Depends(get_current_user)):
    _need_view(user)
    return {"grounds": detect_grounds(str(body.get("report_text") or "")[:20000])}


@router.post("/generate")
async def generate(body: GenerateIn, user: User = Depends(get_current_user)):
    _need_view(user)
    if body.kind not in KINDS:
        raise HTTPException(400, "Unknown draft type.")
    mark = await db.trademark_sphere.find_one({"id": body.tm_id})
    if not mark:
        raise HTTPException(404, "Application not found.")
    picked = [g for g in body.grounds if g in GROUNDS] or [g["code"] for g in detect_grounds(body.report_text)]
    text = build_draft(body.kind, _clean(mark), picked, body.facts, {"word_mark": body.opponent_mark,
                       "application_number": body.opponent_application_no}, body.conflict)
    source = "template"
    if body.use_ai:
        better = await _ai_polish(body.kind, text)
        if better:
            text, source = better, "ai"
    return {"title": f"{KIND_TITLES[body.kind]} — {mark.get('word_mark') or mark.get('application_number')}",
            "body": text, "grounds": picked, "source": source}


@router.get("/drafts")
async def drafts(tm_id: Optional[str] = None, user: User = Depends(get_current_user)):
    _need_view(user)
    flt = {"tm_id": tm_id} if tm_id else {}
    return {"items": [_clean(d) async for d in db.tm_drafts.find(flt).sort("updated_at", -1).limit(200)]}


@router.post("/drafts")
async def save_draft(body: SaveIn, user: User = Depends(get_current_user)):
    _need_view(user)
    if body.kind not in KINDS:
        raise HTTPException(400, "Unknown draft type.")
    now = datetime.now(IST).isoformat()
    fields = {"tm_id": body.tm_id, "kind": body.kind, "title": body.title or KIND_TITLES[body.kind], "body": body.body,
              "html": clean_html(body.html), "grounds": body.grounds, "updated_at": now,
              "updated_by": getattr(user, "id", None)}
    if body.id:
        old = await db.tm_drafts.find_one({"id": body.id})
        if not old:
            raise HTTPException(404, "Draft not found.")
        if old.get("body") != body.body or (old.get("html") or "") != fields["html"]:
            fields["status"] = "draft"                   # what was approved is not what is there now
        await db.tm_drafts.update_one({"id": body.id}, {"$set": fields})
        return {"id": body.id, **fields}
    doc = {"id": str(uuid.uuid4()), "status": "draft", "created_at": now, **fields}
    await db.tm_drafts.insert_one(dict(doc))
    return doc


@router.put("/drafts/{draft_id}/approve")
async def approve_draft(draft_id: str, user: User = Depends(get_current_user)):
    _need_view(user)
    res = await db.tm_drafts.update_one({"id": draft_id}, {"$set": {"status": "approved", "approved_by": getattr(user, "id", None),
                                                                     "updated_at": datetime.now(IST).isoformat()}})
    if not res.matched_count:
        raise HTTPException(404, "Draft not found.")
    return {"ok": True}


@router.delete("/drafts/{draft_id}")
async def delete_draft(draft_id: str, user: User = Depends(get_current_user)):
    _need_view(user)
    res = await db.tm_drafts.delete_one({"id": draft_id})
    if not res.deleted_count:
        raise HTTPException(404, "Draft not found.")
    return {"ok": True}


def make_docx(title: str, body: str) -> bytes:
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Pt
    from backend.docx_layout import a4
    doc = Document()
    a4(doc.sections[0])
    st = doc.styles["Normal"]
    st.font.name, st.font.size = "Times New Roman", Pt(12)
    for i, line in enumerate((body or "").split("\n")):
        p = doc.add_paragraph(line)
        if i < 2 and line.strip():
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            for r in p.runs:
                r.bold = True
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


@router.post("/export")
async def export_draft(body: ExportIn, format: str = Query("docx", pattern="^(docx|pdf)$"),
                       user: User = Depends(get_current_user)):
    _need_view(user)
    html = clean_html(body.html)
    options = body.options or {"base_font": "Times New Roman", "base_size": 12}
    if format == "docx" and not html:                     # not edited: the draft's own Word layout
        name = re.sub(r"[^A-Za-z0-9 ._-]+", "", body.title).strip() or "Draft"
        return Response(content=(await aside(make_docx, body.title, body.body)), media_type=DOCX,
                        headers={"Content-Disposition": f'attachment; filename="{name}.docx"'})
    return await aside(page_file, html or text_html(body.body), options, format, body.title or "Draft")


def text_html(body: str) -> str:
    """A plain-text draft as a page, laid out as its Word file is: the two title lines centred and bold."""
    out = []
    for i, line in enumerate((body or "").split("\n")):
        text = escape(line) or "<br>"
        out.append(f'<p style="text-align:center"><b>{text}</b></p>' if i < 2 and line.strip()
                   else f'<p style="white-space:pre-wrap">{text}</p>')
    return "".join(out)
