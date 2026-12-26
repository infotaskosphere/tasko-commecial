"""ROC Sphere → Pvt Annual Compliance / LLP Annual Compliance: annual papers from a few details, as Word or PDF.

The same pattern as Trademark Document: one text model (`roc_compliance_text`) feeds the on-screen pages, and the pages
as edited are written to Word / PDF. The company's name, CIN, address and directors come from ROC Sphere (which is filled
from Clients). The auditor's particulars are one small document per firm (`roc_doc_settings`).
Self-contained, so it can later run inside the desktop software.
"""
from __future__ import annotations

import io
import zipfile
import logging
import re
from datetime import date, datetime
from typing import Any, Dict, List, Optional
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from backend import roc_compliance_text as text
from backend.dependencies import check_module_permission, db
from backend.models import User
from backend.tm_doc_render import PageOptions, make_docx, make_pdf, parse_pages

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/roc-sphere/compliance", tags=["ROC annual compliance"])
VIEW = check_module_permission("roc_sphere", "view")
EDIT = check_module_permission("roc_sphere", "edit")
IST = ZoneInfo("Asia/Kolkata")
SETTINGS_TYPE = "auditor_profile"
MAX_DOCS = 40                              # nine papers plus one attendance sheet per board meeting

PVT_DOCS = [
    ("consent_request", "1. Consent request to auditor", "auditor"),
    ("auditor_consent", "2. Auditor's consent (draft)", "auditor"),
    ("auditor_certificate", "3. Auditor's certificate (draft)", "auditor"),
    ("resolution", "4. AGM resolution", "auditor"),
    ("intimation", "5. Intimation to auditor", "auditor"),
    ("directors_report", "Directors' report", "annual"),
    ("list_directors", "List of directors", "annual"),
    ("list_shareholders", "List of shareholders", "annual"),
    ("agm_attendance", "AGM attendance sheet", "annual"),
    ("bm_attendance", "Board meeting attendance sheets", "annual"),
    ("adt1_sheet", "ADT-1 data sheet", "sheet"),
    ("aoc4_sheet", "AOC-4 data sheet", "sheet"),
    ("return_sheet", "Annual return data sheet", "sheet"),
]
LLP_DOCS = [
    ("llp_resolution", "Partners' resolution (draft)", "annual"),
    ("llp_solvency", "Statement of solvency (draft)", "annual"),
    ("llp_partners", "List of partners and contribution (draft)", "annual"),
    ("llp_attendance", "Partners' meeting attendance (draft)", "annual"),
]


class Person(BaseModel):
    name: str = ""
    din: str = ""
    appointed: str = ""
    contribution: str = ""


class Member(BaseModel):
    name: str = ""
    folio: str = ""
    shares: str = ""


class AuditorIn(BaseModel):
    name: str = ""
    title: str = "CHARTERED ACCOUNTANT"
    mem_no: str = ""
    address: str = ""
    proceedings: str = ""


class Figures(BaseModel):
    revenue: str = ""
    other_income: str = ""
    total_expenses: str = ""
    prior_period: str = ""
    exceptional: str = ""
    current_tax: str = ""
    deferred_tax: str = ""


class ComplianceIn(BaseModel):
    entity: str = "pvt"                     # pvt | llp
    name: str = ""
    cin: str = ""
    office: str = ""
    email: str = ""
    fy_start: int = 0                        # 2025 for FY 2025-26
    place: str = ""
    report_date: str = ""
    request_date: str = ""
    consent_date: str = ""
    agm_date: str = ""
    agm_time: str = "11:00"
    auditor_bm_date: str = ""                # Board meeting that appointed the outgoing auditor
    meeting_dates: List[str] = Field(default_factory=list, max_length=20)
    meeting_date: str = ""                   # LLP partners' meeting
    face_value: str = "10"
    people: List[Person] = Field(default_factory=list, max_length=25)
    members: List[Member] = Field(default_factory=list, max_length=100)
    signer1: int = 0
    signer2: int = 1
    auditor: AuditorIn = Field(default_factory=AuditorIn)
    figures: Figures = Field(default_factory=Figures)
    documents: List[str] = Field(default_factory=list, max_length=20)
    details: Dict[str, str] = Field(default_factory=dict)                  # read from the year's papers
    statements: List[List[str]] = Field(default_factory=list, max_length=80)


# ── helpers ────────────────────────────────────────────────────────────────────

def _clean(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def _date(value: Any) -> Optional[date]:
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y"):
        try:
            return datetime.strptime(_clean(value), fmt).date()
        except ValueError:
            continue
    return None


def _slash(value: Any) -> str:
    d = _date(value)
    return d.strftime("%d/%m/%Y") if d else ""


def _ordinal(n: int) -> str:
    return "TH" if 10 <= n % 100 <= 20 else {1: "ST", 2: "ND", 3: "RD"}.get(n % 10, "TH")


def _long(value: Any) -> str:
    """24TH DECEMBER, 2026"""
    d = _date(value)
    return f"{d.day}{_ordinal(d.day)} {d.strftime('%B').upper()}, {d.year}" if d else ""


def _day_of(value: Any) -> str:
    """24TH DAY OF DECEMBER, 2026"""
    d = _date(value)
    return f"{d.day:02d}{_ordinal(d.day)} DAY OF {d.strftime('%B').upper()}, {d.year}" if d else ""


def _mixed(value: Any) -> str:
    """17th February, 2025"""
    d = _date(value)
    return f"{d.day}{_ordinal(d.day).lower()} {d.strftime('%B')}, {d.year}" if d else ""


def _words(n: int) -> str:
    words = ("Zero One Two Three Four Five Six Seven Eight Nine Ten Eleven Twelve Thirteen Fourteen Fifteen Sixteen "
             "Seventeen Eighteen Nineteen Twenty").split()
    return words[n] if 0 <= n < len(words) else str(n)


def _clock(value: str) -> str:
    try:
        return datetime.strptime(_clean(value), "%H:%M").strftime("%I:%M %p").replace("AM", "A.M.").replace("PM", "P.M.")
    except ValueError:
        return _clean(value)


def _number(value: Any) -> Optional[float]:
    s = _clean(value).replace(",", "")
    if not s or s == "-":
        return None
    negative = s.startswith("(") and s.endswith(")")
    try:
        n = float(s.strip("()"))
    except ValueError:
        return None
    return -n if negative else n


def _money(n: Optional[float]) -> str:
    if n is None:
        return ""
    body = f"{abs(n):.2f}".rstrip("0").rstrip(".")
    return f"({body})" if n < 0 else body


def _figures(f: Figures) -> Dict[str, Any]:
    """Totals and profit are worked out here, so they always add up."""
    value = {k: _number(v) for k, v in f.model_dump().items()}
    ready = value["revenue"] is not None and value["total_expenses"] is not None
    z = {k: (v or 0.0) for k, v in value.items()}
    total = z["revenue"] + z["other_income"]
    before_prior = total - z["total_expenses"]
    before_exceptional = before_prior - z["prior_period"]
    pbt = before_exceptional - z["exceptional"]
    pat = pbt - z["current_tax"] - z["deferred_tax"]
    out = {k: (_money(v) or "-") for k, v in value.items()}
    out.update({
        "revenue": _money(value["revenue"]), "total_expenses": _money(value["total_expenses"]),
        "total_revenue": _money(round(total, 2)) if ready else "",
        "pbt_before_prior": _money(round(before_prior, 2)) if ready else "",
        "pbt_before_exceptional": _money(round(before_exceptional, 2)) if ready else "",
        "pbt": _money(round(pbt, 2)) if ready else "", "pat": _money(round(pat, 2)) if ready else "",
        "pat_abs": _money(abs(round(pat, 2))) if ready else "",
    })
    out["is_loss"] = ready and pat < 0
    return out


def _data(body: ComplianceIn) -> Dict[str, Any]:
    llp = body.entity == "llp"
    start = body.fy_start or (datetime.now(IST).year - 1)
    agm = _date(body.agm_date)
    first = (agm.year if agm.month >= 4 else agm.year - 1) if agm else start + 1
    people = [{**x.model_dump(), "name": _clean(x.name).upper(), "din": _clean(x.din), "appointed": _slash(x.appointed) or _clean(x.appointed)}
              for x in body.people if _clean(x.name)]
    face = _number(body.face_value)
    members = []
    for i, m in enumerate([m for m in body.members if _clean(m.name)], 1):
        shares = _number(m.shares)
        members.append({"name": _clean(m.name).upper(), "folio": _clean(m.folio) or str(i), "shares": _money(shares),
                        "amount": _money(shares * face) if shares is not None and face is not None else "", "_n": shares or 0})
    total = sum(m["_n"] for m in members)
    blank = {"name": "", "din": ""}
    sign1 = people[body.signer1] if 0 <= body.signer1 < len(people) else blank
    sign2 = people[body.signer2] if 0 <= body.signer2 < len(people) else blank
    contribution = sum(_number(x.get("contribution")) or 0 for x in people)
    fin = _figures(body.figures)
    auditor = {k: _clean(v) for k, v in body.auditor.model_dump().items()}
    auditor["name"] = auditor["name"].upper()
    auditor["bm_date_long"] = _mixed(body.auditor_bm_date)
    meetings = sorted([x for x in body.meeting_dates if _date(x)], key=_date)
    return {
        "name": _clean(body.name).upper(), "cin": _clean(body.cin).upper(), "office": _clean(body.office).upper(), "email": _clean(body.email),
        "id_label": "LLPIN" if llp else "CIN", "din_label": "DPIN" if llp else "DIN", "title": "DESIGNATED PARTNER" if llp else "DIRECTOR",
        "place": _clean(body.place).upper(), "report_date": _slash(body.report_date), "request_date": _slash(body.request_date),
        "consent_date": _slash(body.consent_date), "agm_long": _long(body.agm_date), "agm_day": _day_of(body.agm_date),
        "agm_time": _clock(body.agm_time), "until_year": str(first + 5) if agm else "",
        "next_fy": f"{first}-{(first + 1) % 100:02d}" if agm else "", "last_fy": f"{first + 4}-{(first + 5) % 100:02d}" if agm else "",
        "fy": f"{start}-{(start + 1) % 100:02d}", "fy_long": f"{start}-{start + 1}",
        "year_end": f"31/03/{start + 1}", "year_end_long": f"31ST MARCH, {start + 1}",
        "year_end_mixed": f"31st March, {start + 1}", "year_end_intro": f"31ST March, {start + 1}",
        "meeting_count_words": _words(len(meetings)),
        "meetings": [_slash(x) for x in meetings], "meeting_days": [_day_of(x) for x in meetings],
        "meeting_long": _long(body.meeting_date), "meeting_day": _day_of(body.meeting_date),
        "people": people, "sign1": sign1, "sign2": sign2, "members": members, "face_value": _money(face),
        "total_shares": _money(total) if members else "", "total_amount": _money(total * face) if members and face is not None else "",
        "total_contribution": _money(contribution) if contribution else "",
        "fin": fin, "is_loss": fin["is_loss"], "auditor": auditor,
        "details": {k: _clean(x)[:200] for k, x in body.details.items()},
        "statements": [[_clean(c)[:120] for c in row[:3]] for row in body.statements],
    }


def _catalog(entity: str):
    return LLP_DOCS if entity == "llp" else PVT_DOCS


def build_documents(body: ComplianceIn) -> List[Dict[str, str]]:
    d = _data(body)
    out: List[Dict[str, str]] = []
    for key, title, _group in _catalog(body.entity):
        if key not in body.documents:
            continue
        if key == "bm_attendance":
            for i, day in enumerate(d["meeting_days"] or [""], 1):
                out.append({"key": f"{key}_{i}", "title": f"Board meeting {i} attendance", "html": text.bm_attendance(d, day)})
        else:
            out.append({"key": key, "title": title, "html": getattr(text, key)(d)})
    return out


def missing_details(body: ComplianceIn) -> List[str]:
    d, chosen = _data(body), set(body.documents)
    llp = body.entity == "llp"
    missing = [label for label, ok in (
        ("name", d["name"]), ("LLPIN" if llp else "CIN", d["cin"]), ("registered office address", d["office"]), ("email", d["email"]),
        ("partners" if llp else "directors", d["people"]), ("place", d["place"])) if not ok]
    if d["people"] and any(not x["din"] for x in d["people"]):
        missing.append("DPIN / DIN of every partner" if llp else "DIN of every director")
    auditor_docs = chosen & {"consent_request", "auditor_consent", "auditor_certificate", "resolution", "intimation"}
    if auditor_docs or "directors_report" in chosen:
        missing += [f"auditor's {label}" for label, ok in (("name", d["auditor"]["name"]), ("membership number", d["auditor"]["mem_no"])) if not ok]
    if auditor_docs and not d["agm_long"]:
        missing.append("AGM date")
    if auditor_docs and not d["auditor"]["address"]:
        missing.append("auditor's address")
    if "agm_attendance" in chosen and not d["agm_long"] and "AGM date" not in missing:
        missing.append("AGM date")
    if chosen & {"directors_report", "bm_attendance"} and not d["meetings"]:
        missing.append("board meeting dates")
    if "directors_report" in chosen:
        if not d["fin"]["pat"]:
            missing.append("revenue and total expenses")
        if not d["auditor"]["bm_date_long"]:
            missing.append("date the auditor was appointed by the Board")
    if chosen & {"list_shareholders", "agm_attendance"} and not d["members"]:
        missing.append("shareholders")
    if chosen & {"llp_resolution", "llp_attendance"} and not d["meeting_long"]:
        missing.append("partners' meeting date")
    return missing


# ── routes ─────────────────────────────────────────────────────────────────────

@router.get("/config")
async def config(entity: str = Query("pvt", pattern="^(pvt|llp)$"), user: User = Depends(VIEW)):
    saved = await db.roc_doc_settings.find_one({"type": SETTINGS_TYPE}, {"_id": 0}) or {}
    return {"documents": [{"key": k, "title": t, "group": g} for k, t, g in _catalog(entity)],
            "auditor": {**AuditorIn().model_dump(), **(saved.get("auditor") or {})},
            "today": datetime.now(IST).strftime("%Y-%m-%d")}


@router.put("/auditor")
async def save_auditor(body: AuditorIn, user: User = Depends(EDIT)):
    entry = {k: _clean(v)[:300] for k, v in body.model_dump().items()}
    await db.roc_doc_settings.update_one({"type": SETTINGS_TYPE}, {"$set": {"type": SETTINGS_TYPE, "auditor": entry}}, upsert=True)
    return entry


@router.post("/preview")
async def preview(body: ComplianceIn, user: User = Depends(VIEW)):
    return {"documents": build_documents(body), "missing": missing_details(body)}


class PageIn(BaseModel):
    key: str = ""
    title: str = ""
    html: str = ""


class DownloadIn(BaseModel):
    pages: List[PageIn] = Field(default_factory=list)
    options: Dict[str, Any] = Field(default_factory=dict)
    name: str = ""


@router.post("/download")
async def download(body: DownloadIn, format: str = Query("docx", pattern="^(docx|pdf|zip)$"), user: User = Depends(VIEW)):
    chosen = [p for p in body.pages if _clean(re.sub(r"<[^>]*>", " ", p.html))]
    pages = [p.html for p in chosen]
    if not pages:
        raise HTTPException(422, "There is nothing to download yet. Choose a company and at least one document.")
    opt = PageOptions.read(body.options)
    safe = lambda value, fallback: re.sub(r"[^A-Za-z0-9 ._-]+", "", _clean(value)).strip()[:80] or fallback
    try:
        if format == "zip":                      # one Word file for each paper
            if len(chosen) > MAX_DOCS:
                raise ValueError(f"Download at most {MAX_DOCS} documents at a time.")
            packed = io.BytesIO()
            with zipfile.ZipFile(packed, "w", zipfile.ZIP_DEFLATED) as z:
                for i, p in enumerate(chosen, 1):
                    title = re.sub(r"^\d+\.\s*", "", p.title or p.key)
                    z.writestr(f"{i:02d} {safe(title, 'Document')}.docx", make_docx(parse_pages([p.html], MAX_DOCS), opt))
            data = packed.getvalue()
        else:
            flow = parse_pages(pages, MAX_DOCS)
            data = make_pdf(flow, opt) if format == "pdf" else make_docx(flow, opt)
    except ValueError as e:
        raise HTTPException(422, str(e))
    except Exception:
        logger.exception("ROC compliance export failed")
        raise HTTPException(500, "The file could not be made. Please try again; if it keeps failing, remove any unusual formatting.")
    name = safe(body.name, "Company")
    mt = {"pdf": "application/pdf", "zip": "application/zip",
          "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document"}[format]
    return StreamingResponse(io.BytesIO(data), media_type=mt,
                             headers={"Content-Disposition": f'attachment; filename="Annual Compliance - {name}.{format}"'})
