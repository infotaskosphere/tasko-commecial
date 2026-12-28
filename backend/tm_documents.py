"""Trademark Sphere — Trademark Document: filing documents (Affidavit per class + General Power of Attorney)
prepared from a few details, as Word or PDF.

The wording is the firm's own format (TM DOCUMENT FORMAT.docx): only the details that were highlighted in that format
change; everything else is fixed text below. One text model (`build_documents`) feeds the on-screen preview, the Word file
and the PDF, so the three can never disagree.

Self-contained: nothing here needs the browser, so the same module can later run inside the desktop software.
Agent details for the POA are kept as one small document per firm (`tm_doc_settings`), never a growing collection.
"""
from __future__ import annotations

import html
import asyncio
import io
import logging
import re
import zipfile
from datetime import date, datetime
from typing import Any, Dict, List, Optional
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from backend import document_log
from backend.dependencies import db, get_current_user
from backend.models import User
from backend.tm_doc_render import PageOptions, fonts_substituted, make_docx, make_pdf, parse_pages
from backend.governance_core import has_action_access, has_page_access
from backend.trademark_portfolio import _need_view
from backend.request_speed import aside

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/trademark-sphere/documents", tags=["Trademark Documents"])
IST = ZoneInfo("Asia/Kolkata")

SETTINGS_TYPE = "agent_profiles"          # the one settings document of a firm: {"type": "agent_profiles", "agents": {code: {...}}}
APPLICANT_TYPES = {
    # key: (label, default designation, wording for the office, whether a body-corporate style sentence is used)
    "company": ("Company", "DIRECTOR", "registered office"),
    "llp": ("LLP", "DESIGNATED PARTNER", "registered office"),
    "firm": ("Partnership firm", "PARTNER", "principal place of business at"),
    # An individual and a proprietor are the same person in law: one choice. With a trade name the wording is
    # "I X proprietor of “TRADE NAME” having principal place of business at …"; without one it is "I X, the applicant."
    "proprietor": ("Individual / Proprietor", "PROPRIETOR", "principal place of business at"),
}
APPLICANT_ALIASES = {"individual": "proprietor"}      # older drafts and callers that still send "individual"
DESIGNATIONS = ["DIRECTOR", "DESIGNATED PARTNER", "PARTNER", "PROPRIETOR", "AUTHORISED SIGNATORY", "MANAGING DIRECTOR", "TRUSTEE", "SECRETARY"]

# The agent block of the firm's own format. Used ONLY when the firm's agent code is the one in that format, so other firms
# never get someone else's address on their Power of Attorney.
KNOWN_AGENTS: Dict[str, Dict[str, str]] = {
    "25092": {
        "name": "Mr. Manthan Desai",
        "residence": "22, Ma Amba Krupa Society, Bhatar Road, Near Kapadia Health Club, Surat – 395001",
        "office": "Rajeshwar Apartment, 103–104, Athugar Street, Near Kailash Restaurant, Nanpura, Surat, Gujarat – 395001",
    }
}

POA_POWERS = [
    "Applying for registration of the following trademark(s) under the Trade Marks Act, 1999 and Rules made thereunder;",
    "Preparing, signing and submitting all applications, requests, forms, responses, and other documents;",
    "Representing me/us before the Registrar of Trade Marks or any other competent authority;",
    "Receiving and responding to all notices, objections, oppositions, and communications;",
    "Making necessary amendments or modifications to the application;",
    "Taking all necessary steps, including appearing at hearings, filing affidavits or appeals, and performing other acts, "
    "deeds and things which are necessary or incidental to the registration and protection of the said mark(s).",
]
REGISTRY_LINE = "New Delhi, Ahmedabad, Mumbai, Kolkata, Chennai"
MONTHS = ["JANUARY", "FEBRUARY", "MARCH", "APRIL", "MAY", "JUNE", "JULY", "AUGUST", "SEPTEMBER", "OCTOBER", "NOVEMBER", "DECEMBER"]
BLANK = "__________"


# ── models ─────────────────────────────────────────────────────────────────────

class ClassUse(BaseModel):
    cls: str = Field("", alias="class")
    use: str = "used"                      # "used" (has been used since a date) | "proposed" (proposed to be used)
    since: str = ""                        # date of first use, when use == "used"

    model_config = {"populate_by_name": True}


class DocIn(BaseModel):
    applicant_type: str = "company"
    applicant_name: str = ""
    registered_office: str = ""
    signatory_name: str = ""
    designation: str = ""
    signatory_address: str = ""
    mark: str = ""
    business: str = ""                     # optional; the format says "the said BUSINESS"
    classes: List[ClassUse] = Field(default_factory=list)
    affidavit_date: str = ""
    place: str = ""
    poa_date: str = ""                     # "executed on this …" line of the POA
    agent_code: str = ""
    include_affidavits: bool = True
    include_poa: bool = True


class AgentIn(BaseModel):
    name: str = ""
    residence: str = ""
    office: str = ""


# ── small helpers ──────────────────────────────────────────────────────────────

def _up(s: Any) -> str:
    return re.sub(r"\s+", " ", str(s or "")).strip().upper()


def _text(s: Any) -> str:
    return re.sub(r"\s+", " ", str(s or "")).strip()


def _parse_date(s: Any) -> Optional[date]:
    s = _text(s)
    if not s:
        return None
    for f in ("%d/%m/%Y", "%d-%m-%Y", "%Y-%m-%d", "%d.%m.%Y", "%d/%m/%y", "%d-%m-%y"):
        try:
            return datetime.strptime(s, f).date()
        except ValueError:
            continue
    return None


def _dash(d: Optional[date]) -> str:
    return d.strftime("%d-%m-%Y") if d else ""


def _slash(d: Optional[date]) -> str:
    return d.strftime("%d/%m/%Y") if d else ""


def _suffix(n: int) -> str:
    return "TH" if 10 <= n % 100 <= 20 else {1: "ST", 2: "ND", 3: "RD"}.get(n % 10, "TH")


def _stop(s: str) -> str:
    """The text with exactly one full stop at the end (addresses are typed with or without it)."""
    s = s.rstrip(" .")
    return f"{s}." if s else s


def _class_no(v: Any) -> Optional[int]:
    m = re.search(r"\d+", str(v or ""))
    if not m:
        return None
    n = int(m.group())
    return n if 1 <= n <= 45 else None


def _r(t: str, b: bool = False, v: bool = False, sup: bool = False, size: float = 0) -> Dict[str, Any]:
    return {"t": t, "b": b, "v": v, "sup": sup, "size": size}


def _var(value: str, b: bool = True) -> Dict[str, Any]:
    """A filled-in detail (highlighted on screen). A missing value shows as a blank line so the gap is obvious."""
    return _r(value or BLANK, b=b, v=True)


def _p(runs: List[Dict[str, Any]], align: str = "both", after: int = 10) -> Dict[str, Any]:
    return {"k": "p", "runs": runs, "align": align, "after": after}


def _gap(pt: int) -> Dict[str, Any]:
    return {"k": "gap", "pt": pt}


# ── the text ───────────────────────────────────────────────────────────────────

def _opening(d: Dict[str, Any]) -> List[Dict[str, Any]]:
    """'I NAME director of “COMPANY” having registered office ADDRESS.' — the first paragraph of both documents."""
    kind = d["applicant_type"]
    if d["plain"]:
        return [_r("I "), _var(d["signatory_name"]), _r(", the applicant.")]
    _label, _desig, office_words = APPLICANT_TYPES[kind]
    lead = [_r("I "), _var(d["signatory_name"]), _r(" "), _r(d["designation"].lower() or BLANK, v=not d["designation"]),
            _r(" of “"), _var(d["applicant_name"]), _r("” ", b=True), _r(f"having {office_words} ")]
    return lead + [_var(_stop(d["registered_office"])) if d["registered_office"] else _var("")]


def _affidavit(d: Dict[str, Any], c: Dict[str, Any]) -> Dict[str, Any]:
    cls_no = c["class"]
    if c["use"] == "proposed":
        use = [_r(" and the said mark has been "), _var("proposed to be used", b=True), _r(f" for the said {d['business']}.")]
    else:
        use = [_r(" and the said mark has been used since "), _var(c["since"]), _r(f" for the said {d['business']}.")]
    blocks = [
        {"k": "title", "text": "AFFIDAVIT", "sub": "", "size": 12},
        {"k": "rule"},
        _p(_opening(d), after=10),
        _p([_r("Do hereby solely affirm as follow:")], after=12),
        _p([_r("That I am an Indian by nationality and residing at "), _var(_stop(d["signatory_address"])) if d["signatory_address"] else _var(""),
            _r(" I state that I am familiar and well conversant with the facts and circumstances of the present matters and competent "
               "and authorised to swear this affidavit and make the necessary statements in respect thereof.")], after=12),
        _p([_r("A trademark application is hereby made for registration of the accompanying trademark "), _var(f"“{d['mark']}”" if d["mark"] else ""),
            _r(" in "), _var(f"CLASS {cls_no}" if cls_no else "CLASS __")] + use, after=12),
        _p([_r("I solemnly state that the content of this affidavit is true to the best of my knowledge and belief and that it "
               "conceals nothing and that no part is false.")], after=12),
        _gap(84),
        _p([_var(d["signatory_name"])], align="left", after=0),
        _p([_r("DATE: "), _var(d["affidavit_date"], b=False)], align="left", after=0),
        _p([_r("PLACE: "), _var(d["place"], b=False)], align="left", after=0),
    ]
    return {"key": f"affidavit-{cls_no or 'x'}", "title": f"Affidavit · Class {cls_no}" if cls_no else "Affidavit", "blocks": blocks}


def _poa(d: Dict[str, Any], agent: Dict[str, str]) -> Dict[str, Any]:
    ex = d["poa_date_obj"]
    executed = [_r("I/We hereby confirm and ratify all acts done by the above-mentioned attorney in pursuance of this authority executed on this ", b=True)]
    if ex:
        executed += [_var(f"{ex.day:02d}"), _r(_suffix(ex.day), b=True, v=True, sup=True), _var(f" day of {MONTHS[ex.month - 1]}, {ex.year}.")]
    else:
        executed += [_var("")]
    appoint = [_r("Do hereby appoint: "),
               _var(f"{agent['name'] or BLANK}, residing at {agent['residence'] or BLANK},", b=True), _r(" and having his office at "),
               _var(agent["office"] or BLANK, b=True), _r(", holding "), _var(f"Trade Marks Agent Code No. {agent['code'] or BLANK}.", b=True)]
    left = [[_r("Signature of Applicant(s):", b=True)], [_r("Name: "), _var(d["signatory_name"])]]
    if not d["plain"]:
        left += [[_r("Designation: "), _var(d["designation"])], [_r("For: "), _var(d["applicant_name"])]]
    right = [[_r("Accepted by:", b=True)], [_r("Name: "), _r(_up(agent["name"]).replace("MR. ", "").replace("MRS. ", "").replace("MS. ", "") or BLANK, b=True)],
             [_r("Agent Code: "), _r(agent["code"] or BLANK, b=True)]]
    blocks = [
        {"k": "title", "text": "GENERAL POWER OF ATTORNEY FOR TRADEMARK/SERVICE MARK", "sub": "(UNDER SECTION 145 OF THE TRADEMARKS ACT, 1999)"},
        {"k": "rule"},
        _p(_opening(d), after=8),
        _p(appoint, after=8),
        _p([_r("As my/our lawful Attorney to act on my/our behalf in respect of:", b=True)], after=4),
    ]
    blocks += [{"k": "num", "n": i + 1, "runs": [_r(t)]} for i, t in enumerate(POA_POWERS)]
    blocks += [_p(executed, after=8), _gap(36), {"k": "sig", "left": left, "right": right}, _gap(18),
               _p([_r("To,", b=True)], align="left", after=0),
               _p([_r("The Registrar of Trade Marks,", b=True)], align="left", after=0),
               _p([_r("The Office of the Trade Marks Registry at", b=True)], align="left", after=0),
               _p([_r(REGISTRY_LINE, b=True)], align="left", after=0), _gap(14),
               _p([_r("Date: "), _var(d["affidavit_date"])], align="left", after=0)]
    return {"key": "poa", "title": "Power of Attorney", "blocks": blocks}


def _normalise(body: DocIn) -> Dict[str, Any]:
    kind = APPLICANT_ALIASES.get(body.applicant_type, body.applicant_type)
    kind = kind if kind in APPLICANT_TYPES else "company"
    classes: List[Dict[str, Any]] = []
    for c in body.classes:
        n = _class_no(c.cls)
        sd = _parse_date(c.since)
        classes.append({"class": n, "raw_class": _text(c.cls), "use": "proposed" if c.use == "proposed" else "used",
                        "since": _slash(sd), "since_raw": _text(c.since), "since_ok": bool(sd)})
    doc_date = _parse_date(body.affidavit_date)
    poa_date = _parse_date(body.poa_date) or doc_date
    return {
        "applicant_type": kind,
        # a proprietor / individual without a trade name signs as the person (no "of the company" wording)
        "plain": kind == "proprietor" and not _up(body.applicant_name),
        "applicant_name": _up(body.applicant_name),
        "registered_office": _up(body.registered_office),
        "signatory_name": _up(body.signatory_name),
        "designation": _up(body.designation) or APPLICANT_TYPES[kind][1],
        "signatory_address": _up(body.signatory_address),
        "mark": _up(body.mark),
        "business": _up(body.business) or "BUSINESS",
        "classes": classes,
        "affidavit_date": _dash(doc_date),
        "affidavit_date_ok": bool(doc_date) or not _text(body.affidavit_date),
        "place": _up(body.place),
        "poa_date_obj": poa_date,
        "poa_date_ok": bool(_parse_date(body.poa_date)) or not _text(body.poa_date),
    }


def build_documents(body: DocIn, agent: Optional[Dict[str, str]] = None) -> List[Dict[str, Any]]:
    d = _normalise(body)
    agent = {"code": _text(agent.get("code")) if agent else "", "name": _text(agent.get("name")) if agent else "",
             "residence": _text(agent.get("residence")) if agent else "", "office": _text(agent.get("office")) if agent else ""}
    docs: List[Dict[str, Any]] = []
    if body.include_affidavits:
        seen: set = set()
        for c in d["classes"]:
            if c["class"] and c["class"] in seen:      # one affidavit per class; a repeated row would clash on screen
                continue
            seen.add(c["class"])
            docs.append(_affidavit(d, c))
        if not d["classes"]:
            docs.append(_affidavit(d, {"class": None, "use": "used", "since": ""}))
    if body.include_poa:
        docs.append(_poa(d, agent))
    return docs


def missing_details(body: DocIn, agent: Optional[Dict[str, str]]) -> List[str]:
    """Plain-language list of what must still be filled in before a file can be made."""
    d = _normalise(body)
    out: List[str] = []
    if not d["applicant_name"] and d["applicant_type"] != "proprietor":
        out.append("the applicant's name")
    if not d["signatory_name"]:
        out.append("the signatory's name")
    if not d["plain"] and not _text(body.designation) and not APPLICANT_TYPES[d["applicant_type"]][1]:
        out.append("the signatory's designation")
    if not d["registered_office"] and not d["plain"]:
        out.append("the registered office / principal place of business")
    if not d["signatory_address"]:
        out.append("the signatory's residential address")
    if body.include_affidavits:
        if not d["mark"]:
            out.append("the trademark")
        if not d["classes"]:
            out.append("at least one class")
        listed = [c["class"] for c in d["classes"] if c["class"]]
        for n in sorted({x for x in listed if listed.count(x) > 1}, key=int):
            out.append(f"class {n} is listed more than once (only one affidavit is made for it, so remove the extra row)")
        for c in d["classes"]:
            if not c["class"]:
                out.append(f"a class number between 1 and 45 (\"{c['raw_class'] or 'blank'}\" is not valid)")
            if c["use"] == "used" and not c["since_ok"]:
                out.append(f"the date of first use for class {c['class'] or '?'} (or choose \"Proposed to be used\")")
        if not d["affidavit_date"]:
            out.append("the affidavit date")
        if not d["place"]:
            out.append("the place")
    if body.include_poa:
        if not d["affidavit_date"] and not body.include_affidavits:
            out.append("the date")
        if not d["poa_date_obj"]:
            out.append("the date the Power of Attorney is executed")
        a = agent or {}
        if not (a.get("name") and a.get("code") and a.get("residence") and a.get("office")):
            out.append("the agent's name, code, residence and office (saved once for your firm)")
    if not (body.include_affidavits or body.include_poa):
        out.append("at least one document to include")
    return out


# ── the text as editable HTML ──────────────────────────────────────────────────
# Plain HTML with inline styles: it is what the Word-style editor shows and edits, and what comes back to be written as
# Word / PDF. Nothing is highlighted: a detail that is still missing shows as a bold blank line.

LINE = "1.15"


def _run_html(r: Dict[str, Any]) -> str:
    t = html.escape(r["t"], quote=False)
    if r.get("sup"):
        t = f"<sup>{t}</sup>"
    if r.get("size"):
        t = f'<span style="font-size:{r["size"]:g}pt">{t}</span>'
    return f"<b>{t}</b>" if r["b"] else t


def _runs_html(runs: List[Dict[str, Any]]) -> str:
    return "".join(_run_html(r) for r in runs)


def to_html(doc: Dict[str, Any]) -> str:
    out: List[str] = []
    blocks = doc["blocks"]
    i = 0
    while i < len(blocks):
        b = blocks[i]
        k = b["k"]
        if k == "title":
            out.append(f'<p style="text-align:center;margin:0 0 {2 if b.get("sub") else 4}pt;line-height:{LINE}">{_runs_html([_r(b["text"], b=True, size=b.get("size", 0))])}</p>')
            if b.get("sub"):
                out.append(f'<p style="text-align:center;margin:0 0 4pt;line-height:{LINE}">{html.escape(b["sub"], quote=False)}</p>')
        elif k == "rule":
            out.append('<hr style="border:0;border-top:1px dashed #808080;margin:0 0 10pt">')
        elif k == "p":
            al = "justify" if b["align"] == "both" else b["align"]
            out.append(f'<p style="text-align:{al};margin:0 0 {b["after"]}pt;line-height:{LINE}">{_runs_html(b["runs"])}</p>')
        elif k == "gap":
            out.extend(f'<p style="margin:0;line-height:{LINE}"><br></p>' for _ in range(max(1, round(b["pt"] / 18))))
        elif k == "num":
            items = []
            while i < len(blocks) and blocks[i]["k"] == "num":
                items.append(f'<li style="text-align:justify;margin:0 0 2pt;line-height:{LINE}">{_runs_html(blocks[i]["runs"])}</li>')
                i += 1
            out.append(f'<ol style="margin:0 0 10pt;padding-left:36pt">{"".join(items)}</ol>')
            continue
        elif k == "sig":
            def cell(lines, width):
                return (f'<td style="width:{width}%;vertical-align:top">' +
                        "".join(f'<p style="margin:0;text-align:left;line-height:{LINE}">{_runs_html(ln)}</p>' for ln in lines) + "</td>")
            out.append(f'<table style="width:100%;border-collapse:collapse"><tbody><tr>{cell(b["left"], 62)}{cell(b["right"], 38)}</tr></tbody></table>')
        i += 1
    return "".join(out)


# ── agent details (one small document per firm) ────────────────────────────────

async def _saved_profiles() -> Dict[str, Dict[str, str]]:
    doc = await db.tm_doc_settings.find_one({"type": SETTINGS_TYPE}, {"_id": 0}) or {}
    return doc.get("agents") or {}


def _profile_for(code: str, name_hint: str, saved: Dict[str, Dict[str, str]]) -> Dict[str, Any]:
    p = dict(KNOWN_AGENTS.get(code, {}))
    p.update({k: v for k, v in (saved.get(code) or {}).items() if v})
    name = p.get("name") or (name_hint.title() if name_hint else "")
    prof = {"code": code, "name": name, "residence": p.get("residence", ""), "office": p.get("office", "")}
    prof["complete"] = all(prof[k] for k in ("code", "name", "residence", "office"))
    return prof


async def _agent_for(code: str) -> Optional[Dict[str, Any]]:
    code = _text(code)
    if not code:
        return None
    row = await db.tm_agents.find_one({"agent_code": code}) or {}
    return _profile_for(code, _text(row.get("name")), await _saved_profiles())


# ── routes ─────────────────────────────────────────────────────────────────────

# ── permissions ────────────────────────────────────────────────────────────────
# Two ticks in the Permission Matrix (CompliGenie): "Trademark Sphere" for the page and "Trademark Document" for this tab.
# The matrix's own actions of the "Trademark Document" row are honoured, so an admin can let someone open the tab
# without letting them download or change things:
#   view   → open the tab, see the preview          edit   → save the firm's agent details
#   export → download Word / PDF                    print  → print (the button is hidden without it)
DOC_FLAG = "can_view_trademark_document"
_ACTION_WORDS = {"edit": "save the agent details", "export": "download the documents"}


def _need(user: User, action: str = "view") -> None:
    _need_view(user)                                            # the Trademark Sphere page
    if getattr(user, "role", None) == "admin":                  # an admin always has everything, as everywhere in Trademark Sphere
        return
    if not has_page_access(user, "compliance", DOC_FLAG):
        raise HTTPException(403, "You don't have access to Trademark Document. "
                                 "Ask your admin to tick \"Trademark Document\" for you in the Permission Matrix.")
    if action != "view" and not has_action_access(user, "compliance", DOC_FLAG, action):
        raise HTTPException(403, f"You can open Trademark Document but not {_ACTION_WORDS.get(action, action)}. "
                                 f"Ask your admin to tick \"{action.title()}\" for Trademark Document in the Permission Matrix.")


@router.get("/config")
async def config(user: User = Depends(get_current_user)):
    _need(user, "view")
    saved = await _saved_profiles()
    agents = []
    async for a in db.tm_agents.find({}):
        code = _text(a.get("agent_code"))
        if code:
            agents.append(_profile_for(code, _text(a.get("name")), saved))
    for code in saved:                                   # a code typed in by hand and saved earlier
        if code not in {a["code"] for a in agents}:
            agents.append(_profile_for(code, "", saved))
    return {"agents": agents, "designations": DESIGNATIONS,
            "applicant_types": [{"id": k, "label": v[0], "designation": v[1]} for k, v in APPLICANT_TYPES.items()],
            "today": datetime.now(IST).strftime("%Y-%m-%d")}


@router.put("/agents/{code}")
async def save_agent(code: str, body: AgentIn, user: User = Depends(get_current_user)):
    _need(user, "edit")
    code = _text(code)
    if not re.fullmatch(r"[A-Za-z0-9-]{1,20}", code):
        raise HTTPException(400, "Enter the agent code as it appears on the Trade Marks Registry.")
    entry = {"name": _text(body.name)[:120], "residence": _text(body.residence)[:300], "office": _text(body.office)[:300]}
    await db.tm_doc_settings.update_one({"type": SETTINGS_TYPE}, {"$set": {"type": SETTINGS_TYPE, f"agents.{code}": entry}}, upsert=True)
    return _profile_for(code, "", {code: entry})


class PageIn(BaseModel):
    key: str = ""
    title: str = ""
    html: str = ""


class GenerateIn(BaseModel):
    pages: List[PageIn] = Field(default_factory=list)
    options: Dict[str, Any] = Field(default_factory=dict)
    mark: str = ""


def _each_as_a_file(pages: List[PageIn], opt) -> bytes:
    """A ZIP with each document on its own, as Word and as PDF, named after the document."""
    out, used = io.BytesIO(), set()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for page in pages:
            title = re.sub(r"[\u2013\u2014]", "-", _text(page.title or page.key))
            base = re.sub(r"\s+", " ", re.sub(r"[^A-Za-z0-9 ._-]+", " ", title)).strip(" .")[:80] or "Document"
            name, n = base, 1
            while name.lower() in used:
                n += 1
                name = f"{base} {n}"
            used.add(name.lower())
            flow = parse_pages([page.html])
            z.writestr(f"{name}.docx", make_docx(flow, opt))
            z.writestr(f"{name}.pdf", make_pdf(flow, opt))
    return out.getvalue()


@router.post("/preview")
async def preview(body: DocIn, user: User = Depends(get_current_user)):
    _need(user, "view")
    agent = await _agent_for(body.agent_code)
    docs = build_documents(body, agent)
    return {"documents": [{"key": d["key"], "title": d["title"], "html": to_html(d)} for d in docs], "missing": missing_details(body, agent)}


@router.post("/download")
async def generate(body: GenerateIn, format: str = Query("docx", pattern="^(docx|pdf|zip)$"), user: User = Depends(get_current_user)):
    """Write the pages exactly as they are in the editor (including the person's own formatting) to Word or PDF.
    "zip" is every document as its own Word and PDF file."""
    _need(user, "export")
    kept = [p for p in body.pages if _text(re.sub(r"<[^>]*>", " ", p.html))]
    pages = [p.html for p in kept]
    if not pages:
        raise HTTPException(422, "There is nothing to download yet. Fill in the details on the left first.")
    opt = PageOptions.read(body.options)
    try:
        if format == "zip":
            data = await asyncio.to_thread(_each_as_a_file, kept, opt)
        else:
            flow = parse_pages(pages)
            data = (await aside(make_pdf, flow, opt)) if format == "pdf" else (await aside(make_docx, flow, opt))
    except ValueError as e:
        raise HTTPException(422, str(e))
    except Exception:
        logger.exception("Trademark document export failed")
        raise HTTPException(500, "The file could not be made. Please try again; if it keeps failing, remove any unusual formatting.")
    mark = re.sub(r"[^A-Za-z0-9 ._-]+", "", _text(body.mark)).strip() or "Documents"
    mt, how = {"pdf": ("application/pdf", "PDF"), "zip": ("application/zip", "ZIP"),
               "docx": ("application/vnd.openxmlformats-officedocument.wordprocessingml.document", "Word")}[format]
    await document_log.record(user, "Trademark Sphere", mark, [p.title or p.key for p in body.pages], how)
    return StreamingResponse(io.BytesIO(data), media_type=mt, headers={"Content-Disposition": f'attachment; filename="TM Documents - {mark}.{format}"'})
