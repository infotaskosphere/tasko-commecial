"""LexDraft (CompliGenie): agreements, deeds and other papers outside company law.

Company law papers are prepared in ROC Sphere, trade mark replies in Trademark Sphere. Nothing typed here is stored:
a draft is made from the request and sent back, as a page for the screen or as the Word file (A4).
Plain JSON over /api/lexdraft.
"""
from __future__ import annotations

import io
import re
from datetime import datetime
from typing import Any, Dict, List

from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Cm, Pt
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field

from backend import roc_sphere as rs
from backend import lexdraft_business, lexdraft_family, lexdraft_finance_work, lexdraft_ip_tech, lexdraft_property
from backend.dependencies import get_current_user
from backend.docx_preview import to_html
from backend.governance_core import get_user_permissions
from backend.lexdraft_kit import BOX, PARTY_TYPES, Draft
from backend.models import User
from backend.request_speed import aside
from backend.tm_doc_render import PageOptions, make_pdf, parse_pages

router = APIRouter(prefix="/lexdraft", tags=["LexDraft"])
PAGE_SETUP = {"paper": "A4", "base_font": "Times New Roman", "base_size": 12, "margins": "normal"}
BLANK = "_" * 10
MAX_VALUE = 6000

DRAFTS: List[Draft] = [d for module in (lexdraft_business, lexdraft_family, lexdraft_property, lexdraft_ip_tech,
                                        lexdraft_finance_work) for d in module.DRAFTS]
BY_KEY: Dict[str, Draft] = {d.key: d for d in DRAFTS}
# the order of the tabs on the screen, and the groups under each
CATEGORIES = [
    ("business", "Business", ["Business & Trade", "Investment & Joint Venture"]),
    ("firm", "Firm & Trust", ["Firm, Trust & Society"]),
    ("property", "Property", ["Sale of Property", "Lease, Licence & Mortgage", "Development & Broking", "Family Property"]),
    ("poa", "Power of Attorney", ["Power of Attorney"]),
    ("ip", "IP & IT", ["Intellectual Property", "IT & Internet"]),
    ("banking", "Banking", ["Banking & Finance"]),
    ("employment", "Employment", ["Employment & Labour"]),
    ("family", "Wills & Family", ["Wills & Family"]),
    ("disputes", "Disputes", ["Dispute Resolution"]),
]


class Party(BaseModel):
    name: str = ""
    type: str = "Individual"
    parent: str = ""             # son / daughter / wife of
    age: str = ""
    address: str = ""
    representative: str = ""     # who signs for a firm, company, trust…


class DraftRequest(rs.EditedPage):      # edited_html: the page as changed by hand in the Word editor
    values: Dict[str, str] = Field(default_factory=dict)
    parties: Dict[str, Party] = Field(default_factory=dict)


def _allowed(action: str):
    async def check(current_user: User = Depends(get_current_user)) -> User:
        if str(getattr(current_user, "role", "") or "").lower() == "admin":
            return current_user
        perms = get_user_permissions(current_user)
        flag = perms.get("can_view_lexdraft")
        if flag is None:                                    # never set: as ROC Sphere
            flag = perms.get("can_view_roc_sphere")
        actions = (perms.get("governance_matrix") or {}).get("compliance.can_view_lexdraft")
        if not flag or (isinstance(actions, list) and action not in actions):
            raise HTTPException(403, "You don't have access to this in LexDraft. Ask your admin to tick it in the "
                                     "Permission Matrix.")
        return current_user
    return check


# ── words ───────────────────────────────────────────────────────────────────

_ONES = ("", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine", "Ten", "Eleven", "Twelve",
         "Thirteen", "Fourteen", "Fifteen", "Sixteen", "Seventeen", "Eighteen", "Nineteen")
_TENS = ("", "", "Twenty", "Thirty", "Forty", "Fifty", "Sixty", "Seventy", "Eighty", "Ninety")


def _below_hundred(n: int) -> str:
    return _ONES[n] if n < 20 else f"{_TENS[n // 10]} {_ONES[n % 10]}".strip()


def _whole(n: int) -> str:
    parts = []
    if n >= 10_000_000:
        parts.append(f"{_whole(n // 10_000_000)} Crore")
        n %= 10_000_000
    for size, name in ((100_000, "Lakh"), (1_000, "Thousand"), (100, "Hundred")):
        if n >= size:
            parts.append(f"{_below_hundred(n // size)} {name}")
            n %= size
    if n:
        parts.append(_below_hundred(n))
    return " ".join(parts)


def amount_words(value: str) -> str:
    """"12,50,000" -> "Twelve Lakh Fifty Thousand"; anything that is not an amount stays a blank."""
    text = str(value or "").replace(",", "").strip()
    match = re.fullmatch(r"(\d{1,12})(?:\.(\d{1,2}))?", text)
    if not match:
        return BLANK
    rupees, paise = int(match[1]), int((match[2] or "0").ljust(2, "0"))
    words = _whole(rupees) or "Zero"
    return f"{words} and Paise {_below_hundred(paise)}" if paise else words


def _date_words(value: str) -> str:
    try:
        day = datetime.strptime(value[:10], "%Y-%m-%d")
    except ValueError:
        return value
    return f"{day.day} {day:%B %Y}"


def _value(draft: Draft, values: Dict[str, str], key: str) -> str:
    if key.endswith("_words"):
        return amount_words(_value(draft, values, key[:-6]).replace(BLANK, ""))
    raw = values.get(key)
    if raw is None:                                          # not sent at all: the usual value, if there is one
        raw = next((b["default"] for b in draft.boxes() if b["key"] == key), "")
    text = str(raw)[:MAX_VALUE].strip()
    if not text:
        return BLANK
    if key == "date" or key.endswith("_date"):
        return _date_words(text)
    lines = [x.strip().rstrip(";.") for x in text.splitlines() if x.strip()]
    return "; ".join(lines) if len(lines) > 1 else text.rstrip(".")


def _fill(draft: Draft, values: Dict[str, str], text: str) -> str:
    return BOX.sub(lambda m: _value(draft, values, m[1]), text)


# ── parties ─────────────────────────────────────────────────────────────────

def _party(req: DraftRequest, key: str) -> Party:
    return req.parties.get(key) or Party()


def _describe(party: Party) -> str:
    name, address = party.name.strip() or BLANK, party.address.strip() or BLANK
    person = party.representative.strip() or BLANK
    kind = party.type if party.type in PARTY_TYPES else "Individual"
    if kind == "Individual":
        return (f"{name}, son / daughter / wife of {party.parent.strip() or BLANK}, aged {party.age.strip() or BLANK} "
                f"years, residing at {address}")
    return {
        "Proprietorship": f"{name}, a sole proprietorship concern having its place of business at {address}, acting "
                          f"through its proprietor {person}",
        "Partnership firm": f"{name}, a partnership firm having its place of business at {address}, acting through its "
                            f"partner {person}",
        "Company": f"{name}, a company incorporated under the Companies Act, having its registered office at {address}, "
                   f"acting through its authorised signatory {person}",
        "LLP": f"{name}, a limited liability partnership registered under the Limited Liability Partnership Act, 2008, "
               f"having its registered office at {address}, acting through its designated partner {person}",
        "Trust": f"{name}, a trust having its office at {address}, acting through its trustee {person}",
        "Society": f"{name}, a registered society having its office at {address}, acting through {person}",
    }[kind]


def _includes(party: Party) -> str:
    if party.type in ("Individual", "Proprietorship"):
        return "heirs, executors, administrators, legal representatives and permitted assigns"
    return "successors and permitted assigns"


# ── the paper ───────────────────────────────────────────────────────────────

def _p(document, text: str, *, center=False, bold=False, justify=True, indent=None, keep=False, after=None):
    p = document.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER if center else WD_ALIGN_PARAGRAPH.JUSTIFY if justify and len(text) > 90 else None
    if indent:
        p.paragraph_format.left_indent = Cm(indent)
    if keep:
        p.paragraph_format.keep_with_next = True
    if after is not None:
        p.paragraph_format.space_after = Pt(after)
    p.add_run(text).bold = bold
    return p


def _clause(document, number: str, head: str, body: str):
    p = document.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
    if number:
        p.add_run(f"{number}. ").bold = True
    if head:
        p.add_run(f"{head}. ").bold = True
    p.add_run(body)


def _sign(document, label: str, party: Party, first: str = "Signed by"):
    lines = [f"{first} the {label}", "", "____________________"]
    if party.type == "Individual":
        lines.append(party.name.strip() or BLANK)
    else:
        lines += [f"For {party.name.strip() or BLANK}", f"Name: {party.representative.strip() or BLANK}",
                  "Designation: " + BLANK]
    for i, line in enumerate(lines):
        _p(document, line, bold=i == 0, justify=False, keep=i < len(lines) - 1, after=0 if i < len(lines) - 1 else 10)


def _witnesses(document):
    _p(document, "Witnesses:", bold=True, keep=True)
    for n in (1, 2):
        for i, line in enumerate((f"{n}. Signature: ____________________", "    Name: ____________________",
                                  "    Address: ____________________")):
            _p(document, line, justify=False, keep=not (n == 2 and i == 2), after=0 if i < 2 else 8)


def build(draft: Draft, req: DraftRequest) -> bytes:
    values = req.values
    fill = lambda text: _fill(draft, values, text)          # noqa: E731
    document = rs._base_doc(2.5)
    style = draft.style
    word = "Deed" if style == "deed" else "Agreement"

    if style == "letter":
        for line in fill(draft.intro).split("\n"):
            _p(document, line, justify=False, after=0)
    heading = rs._heading(document, fill(draft.heading) if "{" in draft.heading else draft.heading, size=14, underline=True)
    heading.paragraph_format.space_before = Pt(6)
    parties = [(key, label, _party(req, key)) for key, label in draft.parties]

    if style in ("agreement", "deed"):
        _p(document, f"THIS {word.upper()} is made at {_value(draft, values, 'place')} on {_value(draft, values, 'date')}")
        _p(document, "BETWEEN", center=True, bold=True, keep=True)
        ordinals = ["ONE", "OTHER"] if len(parties) == 2 else ["FIRST", "SECOND", "THIRD", "FOURTH"]
        for i, (_, label, party) in enumerate(parties):
            if i:
                _p(document, "AND", center=True, bold=True, keep=True)
            _p(document, f"{_describe(party)} (hereinafter called the \"{label}\", which expression includes, where the "
                         f"context allows, {_includes(party)}) of the {ordinals[i]} PART.")
        if draft.recitals:
            _p(document, "WHEREAS:", bold=True, keep=True)
            for i, text in enumerate(draft.recitals):
                _p(document, f"({'abcdefgh'[i]}) {fill(text)}", indent=0.6)
        _p(document, f"NOW THIS {word.upper()} WITNESSES AND IT IS AGREED AS FOLLOWS:", bold=True, keep=True)
    elif style == "poa":
        _, label, maker = parties[0]
        _, attorney_label, attorney = parties[1]
        many = maker.type != "Individual"
        for text in draft.recitals:
            _p(document, f"WHEREAS {fill(text)}")
        _p(document, f"KNOW ALL MEN BY THESE PRESENTS THAT {'WE' if many else 'I'}, {_describe(maker)} (the \"{label}\"), "
                     f"do hereby appoint {_describe(attorney)} (the \"Attorney\") to be {'our' if many else 'my'} true and "
                     f"lawful attorney, in {'our' if many else 'my'} name and on {'our' if many else 'my'} behalf:")
    elif style == "will":
        maker = parties[0][2]
        _p(document, f"I, {_describe(maker)}, declare as follows:")
    elif style == "bond":
        bound = parties[:-1]
        _, lender_label, lender = parties[-1]
        who = " and ".join(f"{_describe(party)} (the \"{label}\")" for _, label, party in bound)
        _p(document, f"KNOW ALL MEN BY THESE PRESENTS THAT {'WE' if len(bound) > 1 else 'I'}, {who}, "
                     f"{'are' if len(bound) > 1 else 'am'} held and firmly bound to {_describe(lender)} (the "
                     f"\"{lender_label}\") on the terms that follow.")
    elif style == "note":
        _p(document, f"Place: {_value(draft, values, 'place')}        Date: {_value(draft, values, 'date')}", justify=False)
        _p(document, f"I, {_describe(parties[0][2])}:")

    number = 0
    many_poa = style == "poa" and parties[0][2].type != "Individual"
    for head, body in draft.clauses:
        text = fill(body)
        if many_poa:
            text = re.sub(r"\bI agree\b", "We agree", re.sub(r"\bmy\b", "our", re.sub(r"\bMy\b", "Our", text)))
        if style in ("letter", "note"):
            _p(document, text)
        else:
            number += 1
            _clause(document, str(number), head, text)

    if draft.schedule:
        _p(document, "THE SCHEDULE ABOVE REFERRED TO", center=True, bold=True, keep=True)
        table = document.add_table(rows=0, cols=2)
        table.style = "Table Grid"
        table.alignment = WD_TABLE_ALIGNMENT.CENTER
        for label, content in draft.schedule:
            cells = table.add_row().cells
            cells[0].width, cells[1].width = Cm(5), Cm(11)
            cells[0].text = label
            key = BOX.fullmatch(content)
            lines = str(values.get(key[1], "") if key else "").strip().splitlines()
            cells[1].text = "\n".join(lines) if len(lines) > 1 else fill(content)
        table.autofit = False                                # Word and LibreOffice take widths from the columns
        for column, width in zip(table.columns, (Cm(5), Cm(11))):
            column.width = width
        for row in table.rows[:-1]:                          # the schedule starts and ends on one page
            for cell in row.cells:
                for paragraph in cell.paragraphs:
                    paragraph.paragraph_format.keep_with_next = True
        _p(document, "")

    closing = len(document.paragraphs)
    place, date = (_value(draft, values, "place"), _value(draft, values, "date"))
    if style in ("agreement", "deed"):
        _p(document, f"IN WITNESS WHEREOF the parties have signed this {word} at the place and on the date first written "
                     "above.", keep=True)
        for _, label, party in parties:
            _sign(document, label, party)
        if draft.witnesses:
            _witnesses(document)
    elif style == "poa":
        _p(document, f"Signed at {place} on {date}.", keep=True)
        _sign(document, parties[0][1], parties[0][2])
        _sign(document, "Attorney", parties[1][2], "Accepted by")
        _witnesses(document)
        _p(document, "Before me,", justify=False, keep=True)
        _p(document, "Notary Public", justify=False)
    elif style == "will":
        _p(document, f"Signed at {place} on {date}.", keep=True)
        _sign(document, parties[0][1], parties[0][2])
        _p(document, "Signed by the testator in the presence of both of us, present together; and we, at the testator's "
                     "request, in the testator's presence and in the presence of each other, sign as witnesses.", keep=True)
        _witnesses(document)
    elif style == "bond":
        _p(document, f"Signed and delivered at {place} on {date}.", keep=True)
        for _, label, party in parties[:-1]:
            _sign(document, label, party)
        _witnesses(document)
    elif style == "note":
        _p(document, "[Revenue stamp]", justify=False, keep=True)
        _sign(document, parties[0][1], parties[0][2])
    elif style == "letter":
        for line in fill(draft.closing).split("\n"):
            _p(document, line, justify=False, after=0, keep=True)
    elif style == "plain" and draft.witnesses:
        _p(document, f"Signed at {place} on {date}.", keep=True)
        _witnesses(document)
    if style not in ("plain", "clauses", "letter"):
        rs._keep_together(document, closing)

    out = io.BytesIO()
    document.save(out)
    return out.getvalue()


# ── the screen's requests ───────────────────────────────────────────────────

def catalogue() -> Dict[str, Any]:
    return {
        "categories": [{"key": k, "label": label, "groups": groups} for k, label, groups in CATEGORIES],
        "party_types": PARTY_TYPES,
        "drafts": [{"key": d.key, "group": d.group, "title": d.title, "note": d.note,
                    "parties": [{"key": k, "label": label} for k, label in d.parties], "fields": d.boxes()}
                   for d in DRAFTS],
    }


@router.get("/drafts")
async def list_drafts(current_user: User = Depends(_allowed("view"))):
    return catalogue()


@router.get("/clients-match")
async def match_client(company_name: str = Query(""), current_user: User = Depends(_allowed("view"))):
    """Asked before a new client is saved from LexDraft, so it does not need ROC Sphere."""
    return {"match": await rs.client_already_there(company_name)}


@router.post("/drafts/{key}")
async def make_draft(key: str, req: DraftRequest, preview: bool = False,
                     format: str = Query("docx", pattern="^(docx|pdf)$"),
                     current_user: User = Depends(_allowed("view"))):
    draft = BY_KEY.get(key)
    if not draft:
        raise HTTPException(404, "That draft is not in LexDraft.")
    if preview:                                             # shown on the screen only
        return rs._preview((await aside(build, draft, req)))
    await _allowed("export")(current_user)
    first = next((req.parties[k].name for k, _ in draft.parties if k in req.parties and req.parties[k].name.strip()), "")
    name = "_".join(x for x in (rs._safe(draft.title), rs._safe(first) if first else "") if x)[:110]
    if format == "pdf":
        return Response(content=(await aside(_pdf, draft, req)), media_type="application/pdf",
                           headers={"Content-Disposition": f'attachment; filename="{name}.pdf"',
                                    "Access-Control-Expose-Headers": "Content-Disposition"})
    content = (await aside(rs.edited_doc, req)) or (await aside(build, draft, req))
    return rs._docx_response(content, f"{name}.docx")


def _pdf(draft: Draft, req: DraftRequest) -> bytes:
    """The edited page where there is one, else the page as it is shown."""
    html = req.edited_html if re.sub(r"<[^>]*>|&nbsp;|\s", "", req.edited_html or "") else to_html(build(draft, req))
    try:
        return make_pdf(parse_pages([html]), PageOptions.read(req.edited_options or PAGE_SETUP), draft.title)
    except ValueError as e:
        raise HTTPException(422, str(e))
