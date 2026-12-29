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
from typing import Annotated, Any, Dict, List, Optional
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from backend import document_log
from backend.roc_errors import ExplainedRoute
from backend.roc_proofread import proofread, rounding, yellow_blanks
from backend import roc_aoc4_forms as forms
from backend import roc_eform as eform
from backend import roc_eform_aoc2 as eform_aoc2
from backend import roc_eform_aoc4 as eform_aoc4
from backend import roc_eform_extracts as eform_extracts
from backend import roc_eform_mgt7 as eform_mgt7
from backend import roc_eform_mgt7a as eform_mgt7a
from backend import roc_compliance_text as text
from backend import roc_llp_deed as deeds
from backend import roc_llp_forms as llp_forms
from backend import roc_mgt_forms as mgt_forms
from backend.roc_reader_review import address_of
from backend.roc_parts import PARTS, need_part, part_of
from backend.dependencies import check_module_permission, db
from backend.models import User
from backend.tm_doc_render import PageOptions, make_docx, make_pdf, parse_pages
from backend.request_speed import aside

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/roc-sphere/compliance", tags=["ROC annual compliance"], route_class=ExplainedRoute)
VIEW = check_module_permission("roc_sphere", "view")
EDIT = check_module_permission("roc_sphere", "edit")
IST = ZoneInfo("Asia/Kolkata")
SETTINGS_TYPE = "auditor_profile"
MAX_DOCS = 90                              # plus an attendance sheet per meeting and two disclosures per director

PVT_DOCS = [
    ("consent_request", "1. Consent request to auditor", "auditor"),
    ("auditor_consent", "2. Auditor's consent (draft)", "auditor"),
    ("auditor_certificate", "3. Auditor's certificate (draft)", "auditor"),
    ("resolution", "4. AGM resolution", "auditor"),
    ("intimation", "5. Intimation to auditor", "auditor"),
    ("directors_report", "Directors' report", "annual"),
    ("list_directors", "List of directors", "annual"),
    ("list_shareholders", "List of shareholders", "annual"),
    ("s8_declaration", "Declaration for MGT-7 (Section 8)", "annual"),
    ("agm_attendance", "AGM attendance sheet", "annual"),
    ("agm_notice", "Shorter notice of AGM", "annual"),
    ("bm_attendance", "Board meeting attendance sheets", "annual"),
    ("adt1_form", "Form ADT-1 (draft)", "form"),
    ("adt1_sheet", "ADT-1 data sheet", "sheet"),
    ("aoc4_sheet", "AOC-4 data sheet", "sheet"),
    ("aoc2", "AOC-2 (annexed to Directors' report)", "annual"),
    ("aoc4_form", "Form AOC-4 (draft)", "form"),
    ("aoc2_form", "Form AOC-2 (draft)", "form"),
    ("audit_extract", "Extract of Auditor's Report (draft)", "form"),
    ("board_extract", "Extract of Board's Report (draft)", "form"),
    ("mgt7a_form", "Form MGT-7A (draft)", "form"),
    ("mgt7_form", "Form MGT-7 (draft)", "form"),
    ("mgt8_form", "Form MGT-8 (draft)", "form"),
    ("return_sheet", "Annual return data sheet", "sheet"),
    ("mbp1", "Form MBP-1", "disclosure"),
    ("interest_list", "Interest in other entities", "disclosure"),
]
LLP_DOCS = [
    ("llp_resolution", "Partners' resolution (draft)", "annual"),
    ("llp_solvency", "Statement of solvency (draft)", "annual"),
    ("llp_partners", "List of partners and contribution (draft)", "annual"),
    ("llp_attendance", "Partners' meeting attendance (draft)", "annual"),
    ("llp_deed", "LLP agreement (deed)", "deed"),
    ("llp_supplementary", "Supplementary LLP agreement", "deed"),
    ("llp_form8", "LLP Form 8 (draft)", "form"),
    ("llp_form11", "LLP Form 11 (draft)", "form"),
]
DEED_KEYS = {"llp_deed", "llp_supplementary"}
# the drafts of the e-forms, each with the module that writes it
# a later module takes a form over from an earlier one: these lay it out as the MCA form itself is
E_FORMS = {key: module for module in (forms, mgt_forms, llp_forms, eform_aoc4, eform_aoc2, eform_extracts, eform_mgt7a,
                                   eform_mgt7)
           for key in module.FORMS}
# the forms set out as the MCA's own, with the page set-up they need
REPLICAS = {"aoc4_form": "Form AOC-4", "audit_extract": "Extract of Auditor’s Report", "board_extract": "Extract of Board’s Report",
            "mgt7a_form": "Form MGT-7A", "aoc2_form": "Form AOC-2", "mgt7_form": "Form MGT-7"}
REPLICA_SETUP = {"aoc2_form": eform_aoc2.SETUP, "mgt7_form": eform_mgt7.SETUP, "mgt7a_form": eform_mgt7a.SETUP}               # where a form's page set-up differs


class Interest(BaseModel):
    cin: str = ""                            # CIN or LLPIN
    name: str = ""
    nature: str = ""                         # director, designated partner, member, partner ...
    shareholding: str = ""
    since: str = ""                          # date the interest arose or changed


class Person(BaseModel):
    name: str = ""
    din: str = ""
    appointed: str = ""
    contribution: str = ""
    designation: str = ""                    # Form MGT-7: managing director, whole-time director ...
    relative: str = ""                       # MBP-1: son / daughter / spouse of
    address: str = ""                        # MBP-1: resident of
    share: str = ""                          # LLP deed: share in profit and loss, per cent
    designated: bool = True                  # LLP: designated partner
    joining: bool = False                    # supplementary deed: admitted by it
    interests: List[Interest] = Field(default_factory=list, max_length=40)


class Member(BaseModel):
    name: str = ""
    address: str = ""
    folio: str = ""
    shares: str = ""


class AuditorIn(BaseModel):
    name: str = ""
    title: str = "CHARTERED ACCOUNTANT"
    mem_no: str = ""
    address: str = ""
    proceedings: str = ""


class CertifierIn(BaseModel):
    """The practising professional who signs the declaration filed with MGT-7."""
    name: str = ""
    title: str = "Practising Company Secretary"
    cp_no: str = ""
    mem_no: str = ""


class Figures(BaseModel):
    revenue: str = ""
    other_income: str = ""
    total_expenses: str = ""
    prior_period: str = ""
    exceptional: str = ""
    current_tax: str = ""
    deferred_tax: str = ""
    earlier_tax: str = ""                    # short (or excess, as a minus) tax of earlier years


class Related(BaseModel):
    """One transaction with a related party, for Form AOC-2."""
    party: str = ""
    relation: str = ""
    nature: str = ""
    cin: str = ""                            # CIN, LLPIN or PAN of the party, for the AOC-2 form
    amount: str = ""
    include: bool = True
    answered: bool = True                    # False until the questions about it have been answered
    terms: str = ""
    arms_length: bool = True
    duration: str = ""
    approval_date: str = ""                  # empty: the date given for all of them
    advance: str = ""
    justification: str = ""                  # asked only when not at arm's length
    special_resolution: str = ""             # asked only when not at arm's length
    read: Optional[str] = None               # the amount as the papers gave it; None: the row was added by hand


class Deed(BaseModel):
    """What the LLP agreement and its supplement need beyond the company's own details."""
    deed_date: str = ""
    original_date: str = ""                  # supplementary: date of the agreement being changed
    form: str = "full"                       # supplementary: "full" replaces the old deed, "changes" records them only
    business: str = Field("", max_length=4000)
    changes: str = Field("", max_length=4000)
    interest_rate: str = "12"
    city: str = ""                           # arbitration and courts; empty: the place of signing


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
    appointing: bool = True                  # an auditor is appointed at this AGM (ADT-1 and its papers)
    auditor_since: str = ""                  # the year of the AGM at which the present auditor was appointed
    auditor_unasked: bool = False            # nobody has said; taken as due, and proofreading says so
    meeting_dates: List[str] = Field(default_factory=list, max_length=20)
    # how many board meetings were held; those without a date yet print as blanks. None: only the dated ones count
    meeting_count: Optional[int] = Field(None, ge=0, le=20)
    meeting_absent: List[List[str]] = Field(default_factory=list, max_length=20)   # per meeting_dates row: directors away
    linked_meetings: Dict[str, List[str]] = Field(default_factory=dict, max_length=60)   # what came from Yearly Compliance
    linked_agm: str = ""                                                                 # (so typing over it, or removing it, sticks)
    egm_dates: List[str] = Field(default_factory=list, max_length=20)     # extra-ordinary general meetings of the year
    linked_egms: List[str] = Field(default_factory=list, max_length=60)
    meeting_date: str = ""                   # LLP partners' meeting
    meeting_time: str = "11:00"
    disclosure_date: str = ""                # MBP-1; empty: the first board meeting of the year
    disclosure_place: str = ""               # empty: the place of signing
    posh_received: str = "0"
    posh_disposed: str = "0"
    posh_pending: str = "0"
    maternity: bool = True                   # print the Maternity Benefit Act statement
    face_value: str = "10"
    people: List[Person] = Field(default_factory=list, max_length=25)
    members: List[Member] = Field(default_factory=list, max_length=100)
    signer1: int = 0
    signer2: int = 1
    auditor: AuditorIn = Field(default_factory=AuditorIn)
    certifier: CertifierIn = Field(default_factory=CertifierIn)
    figures: Figures = Field(default_factory=Figures)
    previous: Figures = Field(default_factory=Figures)   # the year before, shown beside this year
    documents: List[str] = Field(default_factory=list, max_length=30)
    details: Dict[str, str] = Field(default_factory=dict)                  # read from the year's papers
    statements: List[List[str]] = Field(default_factory=list, max_length=80)
    related: List[Related] = Field(default_factory=list, max_length=150)
    related_approval: str = ""               # the Board meeting that approved them
    # for the AOC-4 drafts: the auditor's report section by section, the words of it read faintly, further lines
    # of the accounts [this year, previous year] and the boxes of the forms no paper answers, as typed
    report: Dict[str, str] = Field(default_factory=dict, max_length=60)
    report_unsure: Dict[str, List[str]] = Field(default_factory=dict, max_length=60)
    accounts: Dict[str, List[str]] = Field(default_factory=dict, max_length=80)     # LLP: the figures of Form 8
    aoc: Dict[str, str] = Field(default_factory=dict, max_length=100)
    deed: Deed = Field(default_factory=Deed)
    # Rectification of documents. The names of the papers read (the files stay on the office computer), what they said
    # (so a correction is told apart from a detail typed by hand) and the answers typed on the check screen
    papers: List[Dict[str, Any]] = Field(default_factory=list, max_length=40)
    read_base: Dict[str, Any] = Field(default_factory=dict, max_length=60)
    read_typed: Dict[str, List[Any]] = Field(default_factory=dict, max_length=80)
    read_filed: Dict[str, str] = Field(default_factory=dict, max_length=100)
    read_figures: Optional[Dict[str, str]] = Field(None, max_length=60)
    read_previous: Optional[Dict[str, str]] = Field(None, max_length=60)
    read_fy: Optional[int] = None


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


def _dated(value: Any) -> str:
    """27th day of August, 2026"""
    d = _date(value)
    return f"{d.day}{_ordinal(d.day).lower()} day of {d.strftime('%B')}, {d.year}" if d else ""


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
    pat = pbt - z["current_tax"] - z["deferred_tax"] - z["earlier_tax"]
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


def _as_printed(fin: Optional[Dict[str, Any]], statements: List[List[str]], column: int, slack: float) -> None:
    """The accounts add up in their own unit, so the profit they print can be a unit or two away from the sum of the
    lines in rupees. The papers quote the printed profit whenever rounding explains the difference."""
    printed = {str(r[0]).strip().lower(): _number(r[column]) for r in statements if len(r) > column}
    if not fin or not fin["pat"]:
        return
    for label, key, same in (("profit before tax", "pbt", ("pbt_before_prior", "pbt_before_exceptional")),
                             ("profit after tax", "pat", ())):
        worked, shown = _number(fin[key]), printed.get(label)
        if worked is None or shown is None or not 0 < abs(worked - shown) <= slack:
            continue
        for other in same:
            if fin[other] == fin[key]:
                fin[other] = _money(shown)
        fin[key] = _money(shown)
        if key == "pat":
            fin["pat_abs"], fin["is_loss"] = _money(abs(shown)), shown < 0


def _meetings(body: ComplianceIn):
    """The year's board meetings in date order, undated ones last, with the directors absent from each."""
    rows = [(day if _date(day) else "", {_clean(n).upper() for n in (body.meeting_absent[i] if i < len(body.meeting_absent) else [])})
            for i, day in enumerate(body.meeting_dates)]
    if body.meeting_count is None:
        rows = [r for r in rows if r[0]]
    else:
        rows = (rows + [("", set())] * body.meeting_count)[:body.meeting_count]
    rows.sort(key=lambda r: (not r[0], _date(r[0]) if r[0] else None))
    return [r[0] for r in rows], [r[1] for r in rows]


def _data(body: ComplianceIn) -> Dict[str, Any]:
    llp = body.entity == "llp"
    start = body.fy_start or (datetime.now(IST).year - 1)
    agm = _date(body.agm_date)
    first = (agm.year if agm.month >= 4 else agm.year - 1) if agm else start + 1
    people = [{**x.model_dump(), "name": _clean(x.name).upper(), "din": _clean(x.din), "appointed": _slash(x.appointed) or _clean(x.appointed),
               "relative": _clean(x.relative).upper(), "address": _clean(x.address).upper(),
               "share": _clean(x.share).rstrip("% "), "_contribution": _number(x.contribution) or 0,
               "interests": [{"cin": _clean(i.cin).upper(), "name": _clean(i.name).upper(), "nature": _clean(i.nature),
                              "shareholding": _clean(i.shareholding), "since": _slash(i.since) or _clean(i.since)}
                             for i in x.interests if _clean(i.name)]}
              for x in body.people if _clean(x.name)]
    face = _number(body.face_value)
    members = []
    for i, m in enumerate([m for m in body.members if _clean(m.name)], 1):
        shares = _number(m.shares)
        # a shareholder who is also a director or partner lives at the same address
        home = _clean(m.address) or address_of(m.name, [{"name": p["name"], "address": p["address"]} for p in people])
        members.append({"name": _clean(m.name).upper(), "address": home.upper(), "folio": _clean(m.folio) or str(i), "shares": _money(shares),
                        "amount": _money(shares * face) if shares is not None and face is not None else "", "_n": shares or 0})
    total = sum(m["_n"] for m in members)
    blank = {"name": "", "din": ""}
    sign1 = people[body.signer1] if 0 <= body.signer1 < len(people) else blank
    sign2 = people[body.signer2] if 0 <= body.signer2 < len(people) else blank
    contribution = sum(x["_contribution"] for x in people)
    shares = [_number(x["share"]) for x in people]
    share_total = _money(round(sum(x or 0 for x in shares), 4)) if any(x is not None for x in shares) else ""
    deed = body.deed
    agreement = {"deed_long": _dated(deed.deed_date), "original_long": _slash(deed.original_date), "form": deed.form,
                 "business": deed.business, "changes": deed.changes, "interest_rate": _clean(deed.interest_rate).rstrip("% "),
                 "city": _clean(deed.city or body.place).upper()}
    fin = _figures(body.figures)
    auditor = {k: _clean(v) for k, v in body.auditor.model_dump().items()}
    auditor["name"] = auditor["name"].upper()
    # where the audit report is signed for a firm, it is the firm that is appointed; the person signs for it
    auditor["firm"] = re.sub(r"(?i)^m/s\.?\s*", "", _clean(body.details.get("firm_name"))).upper()
    auditor["frn"] = _clean(body.details.get("frn"))
    auditor["role"] = _clean(body.details.get("auditor_role")) or "Partner"
    auditor["bm_date_long"] = _mixed(body.auditor_bm_date)
    since = _clean(body.auditor_since)
    since = int(since) if re.fullmatch(r"(19|20)\d\d", since) else 0
    meetings, absent = _meetings(body)
    held = len(meetings)
    for x in people:
        x["attended"] = str(held - sum(x["name"] in away for away in absent)) if held else ""
        x["attendance"] = f"{int(x['attended']) * 100 / held:.0f}%" if held else ""
    data = {
        "name": _clean(body.name).upper(), "cin": _clean(body.cin).upper(), "office": _clean(body.office).upper(), "email": _clean(body.email),
        "id_label": "LLPIN" if llp else "CIN", "din_label": "DPIN" if llp else "DIN", "title": "DESIGNATED PARTNER" if llp else "DIRECTOR",
        "place": _clean(body.place).upper(), "report_date": _slash(body.report_date), "request_date": _slash(body.request_date),
        "consent_date": _slash(body.consent_date), "agm_long": _long(body.agm_date), "agm_day": _day_of(body.agm_date),
        "agm_time": _clock(body.agm_time), "until_year": str(first + 5) if agm else "",
        "next_fy": f"{first}-{(first + 1) % 100:02d}" if agm else "", "last_fy": f"{first + 4}-{(first + 5) % 100:02d}" if agm else "",
        "fy": f"{start}-{(start + 1) % 100:02d}", "fy_long": f"{start}-{start + 1}",
        "year_end": f"31/03/{start + 1}", "year_end_long": f"31ST MARCH, {start + 1}",
        "year_end_mixed": f"31st March, {start + 1}", "year_end_intro": f"31ST March, {start + 1}",
        "meeting_count": str(held) if held else "", "meeting_count_words": _words(held) if held else "",
        "meeting_present": [str(sum(x["name"] not in away for x in people)) for away in absent],
        "meeting_away": absent,
        "meetings": [_slash(x) if x else "" for x in meetings], "meeting_days": [_day_of(x) if x else "" for x in meetings],
        "egms": [_slash(x) for x in sorted({d for d in body.egm_dates if _date(d) and date(start, 4, 1) <= _date(d) <= date(start + 1, 3, 31)})],
        "meeting_time": _clock(body.meeting_time),
        "disclosure_date": _slash(body.disclosure_date) or (_slash(meetings[0]) if meetings and meetings[0] else ""),
        "disclosure_place": _clean(body.disclosure_place or body.place).upper(),
        "posh": [_clean(body.posh_received), _clean(body.posh_disposed), _clean(body.posh_pending)], "maternity": body.maternity,
        "meeting_long": _long(body.meeting_date), "meeting_day": _day_of(body.meeting_date),
        "people": people, "sign1": sign1, "sign2": sign2, "members": members, "face_value": _money(face),
        "total_shares": _money(total) if members else "", "total_amount": _money(total * face) if members and face is not None else "",
        "total_contribution": _money(contribution) if contribution else "",
        "share_total": share_total, "deed": agreement,
        "fin": fin, "is_loss": fin["is_loss"], "auditor": auditor,
        "appointing": body.appointing, "auditor_since": since,
        "certifier": {k: _clean(x)[:120] for k, x in body.certifier.model_dump().items()},
        "prev": _figures(body.previous) if any(_clean(x) for x in body.previous.model_dump().values()) else None,
        # a company formed on or after 1 January has its first year end on 31 March of the following year (section 2(41))
        "first_year": bool((born := _date(body.details.get("date_of_incorporation"))) and born >= date(start, 4 if llp else 1, 1)),
        "prev_year_end_mixed": f"31st March, {start}",
        "details": {k: _clean(x)[:200] for k, x in body.details.items()},
        "statements": [[_clean(c)[:120] for c in row[:3]] for row in body.statements],
        "related": _related(body),
        "related_amounts": [r.amount for r in body.related if _clean(r.party) and _number(r.amount) is not None],
        "agm": _slash(body.agm_date),
        "report": {k: str(x)[:10_000] for k, x in body.report.items()},
        "unsure": {k: [str(w)[:40] for w in x[:40]] for k, x in body.report_unsure.items()},
        "accounts": {k: [str(c)[:24] for c in x[:3]] for k, x in body.accounts.items()},
        "aoc": {k: _clean(x)[:600 if k.startswith("m8_") else 200] for k, x in body.aoc.items()},
    }
    slack = rounding(data)
    _as_printed(data["fin"], data["statements"], 1, slack)
    _as_printed(data["prev"], data["statements"], 2, slack)
    data["is_loss"] = data["fin"]["is_loss"]
    return data


def _related(body: ComplianceIn) -> Dict[str, List[Dict[str, Any]]]:
    """The chosen transactions, party by party, apart for those at arm's length and those not."""
    out: Dict[str, Dict[str, Dict[str, Any]]] = {"arms": {}, "other": {}}
    for row in body.related:
        if not row.include or not _clean(row.party):
            continue
        group = out["arms" if row.arms_length else "other"]
        party = group.setdefault(_clean(row.party).upper(), {"party": _clean(row.party).upper(), "relation": _clean(row.relation), "deals": [], "cin": ""})
        party["cin"] = party["cin"] or _clean(row.cin).upper()
        amount = _number(row.amount)
        party["deals"].append({
            "nature": _clean(row.nature), "answered": row.answered,
            "amount": " - ".join(x for x in (_clean(row.terms), f"{_money(amount)}/-" if amount is not None else "") if x),
            "duration": _clean(row.duration) or "-", "advance": _clean(row.advance) or "-",
            "approval": _slash(row.approval_date or body.related_approval),
            "justification": _clean(row.justification), "special": _slash(row.special_resolution) or _clean(row.special_resolution) or "-"})
    return {k: list(v.values()) for k, v in out.items()}


def _catalog(entity: str):
    return LLP_DOCS if entity == "llp" else PVT_DOCS


def build_documents(body: ComplianceIn) -> List[Dict[str, str]]:
    d = _data(body)
    llp = body.entity == "llp"
    if llp:
        picked = [d["people"][i] for i in (body.signer1, body.signer2) if 0 <= i < len(d["people"])]
        blank = {"name": "", "din": ""}
        partners = [x for x in picked if x["designated"]]
        partners += [x for x in d["people"] if x["designated"] and x not in partners]
        d["sign1"], d["sign2"] = (partners + [blank, blank])[:2]
    out: List[Dict[str, str]] = []
    for key, title, _group in _catalog(body.entity):
        if key not in body.documents:
            continue
        if key == "bm_attendance":
            for i, day in enumerate(d["meeting_days"] or [""], 1):
                out.append({"key": f"{key}_{i}", "title": f"Board meeting {i} attendance", "html": text.bm_attendance(d, day, i)})
        elif key in ("mbp1", "interest_list"):               # one paper for each director
            for i, person in enumerate(d["people"], 1):
                out.append({"key": f"{key}_{i}", "title": f"{title} - {person['name']}", "html": getattr(text, key)(d, person)})
        elif key in DEED_KEYS:
            out.append({"key": key, "title": title, "html": getattr(deeds, key)(d)})
        else:
            # the yearly LLP papers are passed and signed by the designated partners; the list shows every partner
            seen = {**d, "people": [x for x in d["people"] if x["designated"]]} if llp and key != "llp_partners" else d
            seen = d if key in llp_forms.FORMS else seen       # the e-forms count every partner
            out.append({"key": key, "title": title, "html": getattr(E_FORMS.get(key, text), key)(seen)})
            if key in REPLICAS:
                out[-1]["options"] = {**eform.setup(REPLICAS[key], d["name"], d["fy"]), **REPLICA_SETUP.get(key, {})}
    return out


def warnings(body: ComplianceIn) -> List[str]:
    """Dates that do not fit the Companies Act. The papers are still made."""
    if body.entity == "llp":
        return []
    d, out = _data(body), []
    start = body.fy_start or (datetime.now(IST).year - 1)
    first, last = date(start, 4, 1), date(start + 1, 3, 31)
    kind = body.details.get("company_type")
    small = body.details.get("form") == "MGT-7A" and kind not in ("section_8", "public")
    days = sorted(x for x in (_date(m) for m in body.meeting_dates) if x)
    if any(not first <= x <= last for x in days):
        out.append(f"A board meeting date is outside FY {d['fy']}.")
    held = len(d["meetings"])
    need = 2 if small or kind == "section_8" else 4
    if kind == "section_8":
        if body.meeting_count is not None and 0 < held < need:
            out.append("A Section 8 company needs a board meeting within every six calendar months.")
        if any((b.year - a.year) * 12 + b.month - a.month > 6 for a, b in zip(days, days[1:])):
            out.append("More than six calendar months between two board meetings (Section 8 company).")
    if kind == "public":
        paid, turnover = _number(body.details.get("paid_up_capital")) or 0, _number(body.figures.revenue) or 0
        if paid >= 100_000_000:
            out.append("Paid-up capital of Rs. 10 crore or more: check independent directors and audit committee.")
        if paid >= 500_000_000 or turnover >= 2_500_000_000:
            out.append("A public company of this size needs a secretarial audit (section 204). The report says it does not apply.")
    if kind != "section_8" and body.meeting_count is not None and 0 < held < need:
        out.append(f"Section 173 asks for at least {need} board meetings a year" + (" for a small company." if small else "."))
    gaps = [(b - a).days for a, b in zip(days, days[1:])]
    if kind != "section_8" and not small and any(g > 120 for g in gaps):
        out.append("More than 120 days between two board meetings (section 173).")
    if small and len(days) == held == 2 and gaps and gaps[0] < 90:
        out.append("A small company's two board meetings must be at least 90 days apart (section 173).")
    agm = _date(body.agm_date)
    born = _date(body.details.get("date_of_incorporation"))
    first = bool(born) and born >= date(start, 1, 1)          # the first AGM has nine months from the year end (section 96)
    if agm and agm > (date(start + 1, 12, 31) if first else date(start + 1, 9, 30)):
        out.append(f"The first AGM is after 31 December {start + 1}. It must be held within nine months of the year end (section 96)."
                   if first else f"The AGM is after 30 September {start + 1}. Check for an extension (section 96).")
    if agm and agm <= last:
        out.append("The AGM date is inside the financial year it reports on.")
    # the papers print these figures as they stand, so say plainly when they cannot be relied on
    accounts = forms._Accounts(d)
    printed = {"directors_report", "aoc4_form", "aoc4_sheet"} & set(body.documents)
    if not printed:
        pass
    elif not accounts.read[0]:
        out.append("The balance sheet was not read, so it is blank in Form AOC-4. Upload the signed financial statements again "
                   "and check every figure before using these papers.")
    elif not accounts.tallies[0]:
        out.append("The balance sheet does not tally. Check every figure against the signed accounts.")
    typed = [_number(getattr(body.figures, k, "")) for k in ("revenue", "other_income", "total_expenses")]
    if printed and not any(typed):
        out.append("Revenue, other income and total expenses are all nil or blank. Check them against the profit and loss account.")
    appointed, audited = _date(body.auditor_bm_date), _date(body.details.get("signed_on"))
    if appointed and audited and appointed > audited:
        out.append("The Board meeting that appointed the auditor is dated after the auditor signed the accounts.")
    signed = _date(body.report_date)
    if agm and signed and signed > agm:
        out.append("The signing date is after the AGM. The directors' report is signed before the AGM notice goes out.")
    return out


def _missing_for_deed(body: ComplianceIn, d: Dict[str, Any], chosen: set) -> List[str]:
    people, deed = d["people"], body.deed
    changes_only = chosen == {"llp_supplementary"} and deed.form == "changes"
    out = []
    if people and sum(x["designated"] for x in people) < 2:
        out.append("two designated partners")
    if not d["deed"]["deed_long"]:
        out.append("date of this agreement")
    if "llp_supplementary" in chosen:
        if not d["deed"]["original_long"]:
            out.append("date of the original agreement")
        if not _clean(deed.changes) and not any(x["joining"] for x in people):
            out.append("what the supplementary agreement changes")
    if not changes_only and not _clean(deed.business):
        out.append("business of the LLP")
    if people:
        if any(not x["_contribution"] for x in people):
            out.append("contribution of every partner")
        if any(_number(x["share"]) is None for x in people):
            out.append("profit share of every partner")
        elif abs((_number(d["share_total"]) or 0) - 100) > 0.01:
            out.append(f"profit shares adding up to 100% (now {d['share_total']}%)")
    if "llp_deed" in chosen and any(not x["relative"] or not x["address"] for x in people):
        out.append("every partner's parent or spouse name and address")
    return out


def missing_details(body: ComplianceIn) -> List[str]:
    d, chosen = _data(body), set(body.documents)
    llp = body.entity == "llp"
    yearly = not chosen or bool(chosen - DEED_KEYS)
    missing = [label for label, ok in (
        ("name", d["name"]), ("LLPIN" if llp else "CIN", d["cin"] or not (yearly or "llp_supplementary" in chosen)),
        ("registered office address", d["office"]), ("email", d["email"] or not yearly),
        ("partners" if llp else "directors", d["people"]), ("place", d["place"])) if not ok]
    if chosen & DEED_KEYS:
        missing += _missing_for_deed(body, d, chosen)
    if yearly and d["people"] and any(not x["din"] for x in d["people"] if x["designated"] or not llp):
        missing.append("DPIN / DIN of every partner" if llp else "DIN of every director")
    auditor_docs = chosen & {"consent_request", "auditor_consent", "auditor_certificate", "resolution", "intimation", "adt1_form"}
    if auditor_docs or "directors_report" in chosen:
        missing += [f"auditor's {label}" for label, ok in (("name", d["auditor"]["name"]), ("membership number", d["auditor"]["mem_no"])) if not ok]
    if auditor_docs and not d["agm_long"]:
        missing.append("AGM date")
    if auditor_docs and not d["auditor"]["address"]:
        missing.append("auditor's address")
    if chosen & {"agm_attendance", "agm_notice"} and not d["agm_long"] and "AGM date" not in missing:
        missing.append("AGM date")
    if chosen & {"directors_report", "bm_attendance", "mgt7a_form", "mgt7_form"}:
        if not d["meetings"]:
            missing.append("number of board meetings" if body.meeting_count is not None else "board meeting dates")
        elif not all(d["meetings"]):
            missing.append("board meeting dates")
    if "directors_report" in chosen:
        if not d["fin"]["pat"]:
            missing.append("revenue and total expenses")
        if not d["first_year"] and not (d["prev"] or {}).get("pat"):
            missing.append("previous year's revenue and total expenses")
        if not d["auditor"]["bm_date_long"] and (d["first_year"] or not d["auditor_since"]):
            missing.append("date the auditor was appointed by the Board")
    if "aoc2" in chosen:
        deals = [x for side in d["related"].values() for party in side for x in party["deals"]]
        if any(not x["approval"] for x in deals):
            missing.append("date the Board approved the related party transactions")
        if any(not x["justification"] for party in d["related"]["other"] for x in party["deals"]):
            missing.append("justification for each transaction not at arm's length")
    if chosen & {"list_shareholders", "agm_attendance", "mgt7a_form", "mgt7_form"} and not d["members"]:
        missing.append("shareholders")
    if "list_shareholders" in chosen and any(not m["address"] for m in d["members"]):
        missing.append("shareholders' addresses")
    if "s8_declaration" in chosen:
        missing += [f"certifying professional's {label}" for label, key in
                    (("name", "name"), ("CP number", "cp_no"), ("membership number", "mem_no")) if not d["certifier"][key]]
    if "mbp1" in chosen:
        if any(not x["relative"] or not x["address"] for x in d["people"]):
            missing.append("each director's parent or spouse name and home address")
        if not d["disclosure_date"]:
            missing.append("date of the MBP-1")
    if chosen & {"llp_resolution", "llp_attendance"} and not d["meeting_long"]:
        missing.append("partners' meeting date")
    if chosen & set(llp_forms.FORMS) and d["people"] and any(not x["_contribution"] for x in d["people"]):
        missing.append("contribution of every partner")
    if "llp_form8" in chosen and not llp_forms.statements(d["accounts"])[0].entered:
        missing.append("figures of the year for Form 8")
    return missing


# ── routes ─────────────────────────────────────────────────────────────────────

@router.get("/config")
async def config(entity: str = Query("pvt", pattern="^(pvt|llp)$"), user: User = Depends(VIEW)):
    saved = await db.roc_doc_settings.find_one({"type": SETTINGS_TYPE}, {"_id": 0}) or {}
    return {"documents": [{"key": k, "title": t, "group": g} for k, t, g in _catalog(entity)],
            "auditor": {**AuditorIn().model_dump(), **(saved.get("auditor") or {})},
            "certifier": {**CertifierIn().model_dump(), **(saved.get("certifier") or {})},
            "today": datetime.now(IST).strftime("%Y-%m-%d")}


@router.put("/auditor")
async def save_auditor(body: AuditorIn, user: User = Depends(EDIT)):
    entry = {k: _clean(v)[:300] for k, v in body.model_dump().items()}
    await db.roc_doc_settings.update_one({"type": SETTINGS_TYPE}, {"$set": {"type": SETTINGS_TYPE, "auditor": entry}}, upsert=True)
    return entry


@router.put("/certifier")
async def save_certifier(body: CertifierIn, user: User = Depends(EDIT)):
    """Typed once: the same professional signs for every Section 8 company of the firm."""
    entry = {k: _clean(v)[:120] for k, v in body.model_dump().items()}
    await db.roc_doc_settings.update_one({"type": SETTINGS_TYPE}, {"$set": {"type": SETTINGS_TYPE, "certifier": entry}}, upsert=True)
    return entry


def _part(body: ComplianceIn) -> str:
    return "llp" if body.entity == "llp" else "s8" if body.details.get("company_type") == "section_8" else "pvt"


@router.post("/preview")
async def preview(body: ComplianceIn, user: User = Depends(VIEW)):
    need_part(user, _part(body))
    documents, missing = build_documents(body), missing_details(body)
    # what is wrong on these pages, for the screen to highlight
    marks = [{"doc": f.get("doc", ""), "find": f["find"]}
             for f in proofread(body, {**_data(body), "missing": missing}, documents)
             if f["level"] == "fix" and f.get("find") and set(f["find"]) != {"_"}]
    return {"documents": documents, "missing": missing, "warnings": warnings(body), "marks": marks}


class SinceIn(BaseModel):
    year: int = Field(ge=1990, le=2100)


@router.put("/companies/{company_id}/auditor-since")
async def save_auditor_since(company_id: str, body: SinceIn, user: User = Depends(EDIT)):
    """The year of the AGM that appointed the present auditor: next year's ADT-1 is worked out from it."""
    company = await db.roc_companies.find_one({"id": company_id}, {"_id": 0, "category": 1})
    if company is None:
        raise HTTPException(404, "Company not found")
    need_part(user, part_of(company.get("category")), "edit")
    await db.roc_companies.update_one({"id": company_id}, {"$set": {"auditor_since": body.year}})
    return {"year": body.year}


class PageIn(BaseModel):
    key: str = ""
    title: str = ""
    html: str = ""
    folder: str = ""                     # in a ZIP of several forms, the form the paper belongs to
    options: Optional[Dict[str, Any]] = None   # its own page setup, where the papers differ
    first_page: Optional[int] = None           # minutes: the minute book page they start on


class DownloadIn(BaseModel):
    company: str = ""
    pages: List[PageIn] = Field(default_factory=list)
    options: Dict[str, Any] = Field(default_factory=dict)
    name: str = ""
    part: str = ""                       # pvt, s8 or llp: whose "Export" tick applies


class ProofIn(BaseModel):
    data: ComplianceIn
    pages: List[PageIn] = Field(default_factory=list, max_length=MAX_DOCS)


@router.post("/proofread")
async def proof(body: ProofIn, user: User = Depends(VIEW)):
    """Run when the papers are printed or downloaded. Nothing is stored or sent outside."""
    need_part(user, _part(body.data))
    pages = [p.model_dump() for p in body.pages]
    if sum(len(p["html"]) for p in pages) > 3_000_000:
        raise HTTPException(422, "Too much to proofread at once. Download fewer documents at a time.")
    findings = proofread(body.data, {**_data(body.data), "missing": missing_details(body.data)}, pages)
    # a meeting outside the year that the proofreading lists, with the date to correct, is not said twice
    listed = any(" is outside FY " in f["text"] for f in findings)
    findings += [{"level": "check", "where": "", "text": text} for text in warnings(body.data)
                 if not (listed and text.startswith("A board meeting date is outside"))]
    return {"findings": findings, "pages": len(pages)}


@router.post("/download")
async def download(body: DownloadIn, format: str = Query("docx", pattern="^(docx|pdf|zip)$"),
                   files: Annotated[str, Query(pattern="^(word|pdf|both)$")] = "word", user: User = Depends(VIEW)):
    """`files`: what a ZIP holds for each paper."""
    if body.part in PARTS:
        need_part(user, body.part, "export")
    chosen = [p for p in body.pages if _clean(re.sub(r"<[^>]*>", " ", p.html))]
    for page in chosen:
        page.html = yellow_blanks(page.html)
    pages = [p.html for p in chosen]
    if not pages:
        raise HTTPException(422, "There is nothing to download yet. Choose a company and at least one document.")
    opt = PageOptions.read(body.options)
    setup = lambda p: PageOptions.read(p.options) if p.options else opt

    async def word(p):
        content = await aside(make_docx, parse_pages([p.html], MAX_DOCS), setup(p))
        if p.key == "meeting_minutes" and p.first_page:      # page numbers and the Chairman's initials
            from backend.roc_sphere import _with_minutes_footer
            content = _with_minutes_footer(content, p.first_page)
        return content

    safe = lambda value, fallback: re.sub(r"[^A-Za-z0-9 ._-]+", "", _clean(value)).strip()[:80] or fallback
    try:
        if format == "zip":                      # each paper as its own Word file, PDF, or both
            if len(chosen) > MAX_DOCS:
                raise ValueError(f"Download at most {MAX_DOCS} documents at a time.")
            packed = io.BytesIO()
            with zipfile.ZipFile(packed, "w", zipfile.ZIP_DEFLATED) as z:
                for i, p in enumerate(chosen, 1):
                    title = re.sub(r"^\d+\.\s*", "", p.title or p.key)
                    folder = safe(p.folder, "").strip(". ")
                    stem = f"{folder + '/' if folder else ''}{i:02d} {safe(title, 'Document')}"
                    if files != "pdf":
                        z.writestr(f"{stem}.docx", (await word(p)))
                    if files != "word":
                        z.writestr(f"{stem}.pdf", (await aside(make_pdf, parse_pages([p.html], MAX_DOCS), setup(p), title or "Document")))
            data = packed.getvalue()
        elif format == "pdf" and any(p.options for p in chosen):   # each paper in its own setup, one after another
            from pypdf import PdfWriter
            joined, out = PdfWriter(), io.BytesIO()
            for p in chosen:
                joined.append(io.BytesIO(await aside(make_pdf, parse_pages([p.html], MAX_DOCS), setup(p), p.title or "Document")))
            joined.write(out)
            data = out.getvalue()
        else:
            flow = parse_pages(pages, MAX_DOCS, [setup(p) for p in chosen] if format == "docx" and any(p.options for p in chosen) else None)
            if len(pages) == 1:
                opt = setup(chosen[0])
            title = f"{_clean(body.company or body.name)} - " + (
                "meeting document" if all(p.key.startswith("meeting_") for p in chosen) else "annual compliance")
            data = (await aside(make_pdf, flow, opt, title)) if format == "pdf" else (await aside(make_docx, flow, opt))
    except ValueError as e:
        raise HTTPException(422, str(e))
    except Exception:
        logger.exception("ROC compliance export failed")
        raise HTTPException(500, "The file could not be made. Please try again; if it keeps failing, remove any unusual formatting.")
    name = safe(body.name, "Company")
    kinds = {p.key for p in chosen}
    meeting = all(k.startswith("meeting_") for k in kinds)        # a meeting paper keeps its own name
    what = (("Meeting papers" if len(chosen) > 1 else safe(chosen[0].title, "Meeting document")) if meeting
            else "LLP Agreement" if kinds == {"llp_deed"} else "Supplementary LLP Agreement" if kinds == {"llp_supplementary"}
            else "LLP Compliance" if all(k.startswith("llp_") for k in kinds) else "Annual Compliance")
    await document_log.record(user, "ROC Sphere", body.company or body.name, [p.title or p.key for p in chosen],
                              {"docx": "Word", "pdf": "PDF"}.get(format)
                              or {"word": "Word (zip)", "pdf": "PDF (zip)", "both": "Word and PDF (zip)"}[files])
    mt = {"pdf": "application/pdf", "zip": "application/zip",
          "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document"}[format]
    return StreamingResponse(io.BytesIO(data), media_type=mt,
                             headers={"Content-Disposition": f'attachment; filename="{what} - {name}.{format}"'})
