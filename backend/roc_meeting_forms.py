"""The other papers of a meeting: attendance sheet, consent to shorter notice, leave of absence, explanatory
statement, proxy form (MGT-11), attendance slip, consent to act (DIR-2) and intimation by director (DIR-8).

Written from the Companies Act, 2013, its Rules and Secretarial Standards SS-1 / SS-2. A detail nobody has given is
left as a ruled blank, to be written on. They record nothing in the meeting register: only the resolution, the
minutes and the notice do that. Plain JSON over /api/roc-sphere/meeting-forms.
"""
from __future__ import annotations

import io
from typing import Any, Dict, List

from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Cm, Pt
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from backend import roc_sphere as rs
from backend.dependencies import check_module_permission
from backend.models import User
from backend.roc_errors import ExplainedRoute
from backend.request_speed import aside

router = APIRouter(prefix="/roc-sphere/meeting-forms", tags=["ROC meeting forms"], route_class=ExplainedRoute)
VIEW = check_module_permission("roc_sphere", "view")

BLANK = "__________"
MEETINGS = {"board": "Meeting of the Board of Directors", "agm": "Annual General Meeting",
            "egm": "Extra-Ordinary General Meeting"}


class FormRequest(rs.EditedPage):
    model_config = ConfigDict(extra="ignore")
    meeting_type: str = "board"                  # board | agm | egm
    meeting_date: str = ""
    meeting_time: str = "11:00 AM"
    venue: str = "Registered Office of the Company"
    director: str = ""                           # one director; blank: every director, one page each
    meeting_number: str = ""
    person: str = ""                             # the company secretary giving consent
    resolutions: List[str] = Field(default_factory=list, max_length=30)


def _on(req: FormRequest) -> str:
    return rs._fmt_date(req.meeting_date) if req.meeting_date else BLANK


def _head(d, company: Dict[str, Any], title: str, under: str = "") -> None:
    _line = rs._para
    rs._heading(d, str(company.get("company_name") or "").upper(), size=15)
    _line(d, f"{'LLPIN' if rs._is_llp(company) else 'CIN'}: {company.get('cin') or company.get('llpin') or BLANK}", center=True)
    _line(d, f"Registered Office: {company.get('registered_office_address') or BLANK}", center=True)
    d.add_paragraph()
    rs._heading(d, title, size=13, underline=True)
    if under:
        _line(d, under, center=True, italic=True)


def _lines(d, text: str):
    """Several short lines (an address, a row of blanks): never stretched across the page."""
    p = rs._para(d, text)
    p.alignment = WD_ALIGN_PARAGRAPH.LEFT
    return p


def _table(d, shares, rows, header=True, tall=0):
    table = d.add_table(rows=len(rows), cols=len(shares))
    table.style = "Table Grid"
    for row, values in zip(table.rows, rows):
        for cell, value in zip(row.cells, values):
            cell.text = str(value)
    if tall:                                     # room to sign
        for row in list(table.rows)[1 if header else 0:]:
            row.height = Cm(tall)
    rs._columns(d, table, shares, header=header, size=10.5)
    d.add_paragraph()
    return table


def _people(company: Dict[str, Any]) -> List[Dict[str, Any]]:
    rows = company.get("designated_partners") or company.get("directors") or []
    return [p for p in rows if str(p.get("name") or "").strip() and not p.get("date_of_cessation")]


def _din(person: Dict[str, Any]) -> str:
    return str(person.get("din") or person.get("din_dpin") or "")


def _sign(d, lines: List[str]) -> None:
    first = len(d.paragraphs)
    for i, line in enumerate(lines):
        p = rs._para(d, line)
        p.paragraph_format.space_before = Pt(22) if i == 0 else Pt(0)
    rs._keep_together(d, first)


def _body_word(company) -> str:
    return "Designated Partners" if rs._is_llp(company) else "Directors"


def attendance_sheet(d, company, req: FormRequest) -> None:
    board = req.meeting_type == "board"
    _head(d, company, "ATTENDANCE SHEET", MEETINGS.get(req.meeting_type, "Meeting"))
    _table(d, [30, 70], [["Meeting No.", req.meeting_number or BLANK], ["Date", _on(req)], ["Time", req.meeting_time or BLANK],
                         ["Place", req.venue or BLANK]], header=False)
    if board:
        people = [[str(i), p["name"], _din(p), p.get("designation") or "Director", "", ""] for i, p in enumerate(_people(company), 1)]
        people += [[str(len(people) + k), "", "", "In attendance / Invitee", "", ""] for k in (1, 2)]
        _table(d, [8, 30, 15, 19, 12, 16], [["S. No.", "Name", "DIN", "Capacity", "Mode", "Signature"]] + people, tall=1.1)
    else:
        rows = [[str(i), "", "", "", ""] for i in range(1, 16)]
        _table(d, [8, 34, 18, 18, 22], [["S. No.", "Name of member / proxy", "Folio No. / DP ID", "Member or proxy", "Signature"]] + rows, tall=1.0)
    _sign(d, ["Chairman of the Meeting: ______________________", "Date: ______________"])


def shorter_notice(d, company, req: FormRequest) -> None:
    board = req.meeting_type == "board"
    meeting = MEETINGS.get(req.meeting_type, "Meeting")
    _head(d, company, "CONSENT TO SHORTER NOTICE",
          "Under section 173(3) of the Companies Act, 2013" if board else "Under section 101(1) of the Companies Act, 2013")
    who = f"{_body_word(company)} of the Company" if board else "members of the Company entitled to vote at the meeting"
    rs._para(d, f"We, the undersigned {who}, hereby give our consent to the {meeting} to be held on {_on(req)} at "
                f"{req.meeting_time or BLANK} at {req.venue or BLANK} being called at shorter notice, and to the business "
                f"set out in the notice of that meeting being transacted at it.")
    if board:
        rows = [[str(i), p["name"], _din(p), ""] for i, p in enumerate(_people(company), 1)]
        _table(d, [9, 41, 20, 30], [["S. No.", "Name of director", "DIN", "Signature and date"]] + rows, tall=1.3)
    else:
        holders = company.get("shareholders") or []
        rows = [[str(i), h.get("name") or "", h.get("folio_no") or h.get("folio") or "", h.get("shares_held") or "", ""]
                for i, h in enumerate(holders, 1)] or [[str(i), "", "", "", ""] for i in range(1, 6)]
        _table(d, [8, 34, 14, 16, 28], [["S. No.", "Name of member", "Folio", "Shares held", "Signature and date"]] + rows, tall=1.3)


def _one_each(d, company, req: FormRequest, write) -> None:
    people = _people(company)
    chosen = [p for p in people if not req.director or p["name"] == req.director] or [{"name": BLANK}]
    for i, person in enumerate(chosen):
        if i:
            d.add_page_break()
        write(d, company, req, person)


def leave_of_absence(d, company, req: FormRequest) -> None:
    def write(d, company, req, person):
        rs._para(d, f"Date: {BLANK}")
        _lines(d, f"To,\nThe Board of {_body_word(company)},\n{company.get('company_name')}\n"
                    f"{company.get('registered_office_address') or BLANK}")
        rs._para(d, f"Subject: Leave of absence from the meeting to be held on {_on(req)}", bold=True)
        rs._para(d, "Dear Sir / Madam,")
        rs._para(d, f"I am unable to attend the {MEETINGS.get(req.meeting_type, 'Meeting')} to be held on {_on(req)} at "
                    f"{req.meeting_time or BLANK} at {req.venue or BLANK}. I request that I be granted leave of absence.")
        _sign(d, ["Yours faithfully,", " ", "______________________", person["name"],
                  f"{'DPIN' if rs._is_llp(company) else 'DIN'}: {_din(person) or BLANK}"])
    _one_each(d, company, req, write)


def explanatory_statement(d, company, req: FormRequest) -> None:
    _head(d, company, "EXPLANATORY STATEMENT", "Pursuant to section 102(1) of the Companies Act, 2013")
    rs._para(d, f"Annexed to the notice of the {MEETINGS.get(req.meeting_type, 'General Meeting')} to be held on {_on(req)}.")
    for i, text in enumerate([t for t in req.resolutions if t.strip()] or [BLANK], 1):
        rs._para(d, f"Item No. {i}: {text.strip()}", bold=True)
        rs._para(d, f"Material facts: {BLANK}{BLANK}{BLANK}")
        rs._para(d, "Nature of concern or interest, financial or otherwise, of every director, manager, key managerial "
                    f"personnel and their relatives: {BLANK}{BLANK}")
        rs._para(d, f"Documents available for inspection: {BLANK}")
        rs._para(d, "The Board recommends the resolution set out in this item for the approval of the members.")
    _sign(d, ["By Order of the Board", f"For {str(company.get('company_name') or '').upper()}", " ",
              "Director / Company Secretary", "Place: ______________        Date: ______________"])


def proxy_form(d, company, req: FormRequest) -> None:
    rs._heading(d, "Form No. MGT-11", size=13)
    rs._para(d, "PROXY FORM", center=True, bold=True)
    rs._para(d, "[Pursuant to section 105(6) of the Companies Act, 2013 and rule 19(3) of the Companies (Management "
                "and Administration) Rules, 2014]", center=True, italic=True)
    _table(d, [36, 64], [["CIN", company.get("cin") or ""], ["Name of the company", company.get("company_name") or ""],
                         ["Registered office", company.get("registered_office_address") or ""], ["Name of the member(s)", ""],
                         ["Registered address", ""], ["E-mail Id", ""], ["Folio No. / Client Id", ""], ["DP ID", ""]], header=False)
    rs._para(d, f"I/We, being the member(s) of {BLANK} shares of the above named company, hereby appoint:")
    for i in (1, 2, 3):
        _lines(d, f"{i}. Name: ______________________   Address: ______________________________\n"
                    f"    E-mail Id: ____________________   Signature: ______________" + (", or failing him/her" if i < 3 else ""))
    rs._para(d, f"as my/our proxy to attend and vote (on a poll) for me/us and on my/our behalf at the "
                f"{MEETINGS.get(req.meeting_type, 'General Meeting')} of the company, to be held on {_on(req)} at "
                f"{req.meeting_time or BLANK} at {req.venue or BLANK} and at any adjournment thereof, in respect of such "
                f"resolutions as are indicated below:")
    items = [t for t in req.resolutions if t.strip()] or ["", "", ""]
    _table(d, [15, 85], [["Resolution No.", "Resolution"]] + [[str(i), t] for i, t in enumerate(items, 1)])
    _sign(d, [f"Signed this ______ day of ______________ 20____          [Affix revenue stamp]", " ",
              "Signature of shareholder: ______________________", " ",
              "Signature of proxy holder(s): ______________________",
              "Note: This form of proxy, to be effective, should be duly completed and deposited at the Registered Office "
              "of the Company not less than 48 hours before the commencement of the Meeting."])
    if company.get("category") == "section_8":
        rs._para(d, "A member of a company registered under section 8 may appoint as proxy only another member.", italic=True)


def attendance_slip(d, company, req: FormRequest) -> None:
    _head(d, company, "ATTENDANCE SLIP", "To be handed over at the entrance of the meeting hall")
    rs._para(d, f"{MEETINGS.get(req.meeting_type, 'General Meeting')} held on {_on(req)} at {req.meeting_time or BLANK} "
                f"at {req.venue or BLANK}.")
    _table(d, [36, 64], [["Folio No. / DP ID and Client ID", ""], ["Name of the member", ""], ["Address", ""],
                         ["Number of shares held", ""], ["Name of the proxy, if any", ""]], header=False, tall=0.9)
    rs._para(d, "I certify that I am a member / proxy of a member of the Company and I hereby record my presence at the meeting.")
    _sign(d, ["______________________", "Signature of member / proxy"])


def consent_dir2(d, company, req: FormRequest) -> None:
    def write(d, company, req, person):
        rs._heading(d, "Form DIR-2", size=13)
        rs._para(d, "Consent to act as a director of a company", center=True, bold=True)
        rs._para(d, "[Pursuant to section 152(5) of the Companies Act, 2013 and rule 8 of the Companies (Appointment and "
                    "Qualification of Directors) Rules, 2014]", center=True, italic=True)
        _lines(d, f"To,\n{company.get('company_name')}\n{company.get('registered_office_address') or BLANK}")
        rs._para(d, "Subject: Consent to act as a director", bold=True)
        rs._para(d, f"I, {person['name']}, hereby give my consent to act as director of {company.get('company_name')}, "
                    "pursuant to sub-section (5) of section 152 of the Companies Act, 2013, and certify that I am not "
                    "disqualified to become a director under the Companies Act, 2013.")
        # identity numbers are written by the director, never filled from what is stored
        _table(d, [42, 58], [["Director Identification Number (DIN)", _din(person)], ["Name (in full)", person["name"]],
                             ["Father's name (in full)", person.get("father_name") or ""], ["Address", person.get("address") or ""],
                             ["E-mail Id", person.get("email") or ""], ["Mobile No.", ""], ["Income-tax PAN", ""],
                             ["Occupation", ""], ["Date of birth", ""], ["Nationality", ""],
                             ["Number of companies in which I am already a director, and in which I am managing director, "
                              "CEO, whole-time director, secretary, CFO or manager", ""],
                             ["Membership No. and Certificate of Practice No., if a professional (else NIL)", ""]], header=False, tall=0.7)
        rs._para(d, "Declaration: I declare that I have not been convicted of any offence in connection with the promotion, "
                    "formation or management of any company or LLP, and have not been found guilty of any fraud or "
                    "misfeasance, or of any breach of duty to any company, under this Act or any previous company law, in "
                    "the last five years. I further declare that if appointed, my total directorships will not exceed the "
                    "prescribed number of companies in which a person can be appointed as a director.")
        rs._para(d, "I further declare that (strike out whichever does not apply): I am not required to obtain security "
                    "clearance from the Ministry of Home Affairs before applying for a DIN or giving this consent; or the "
                    "security clearance required has been obtained and is attached.")
        _lines(d, "Attachments: 1. Proof of identity   2. Proof of residence")
        _sign(d, ["Signature: ______________________", person["name"], "Designation: Director",
                  "Date: ______________        Place: ______________"])
    _one_each(d, company, req, write)


def intimation_dir8(d, company, req: FormRequest) -> None:
    def write(d, company, req, person):
        rs._heading(d, "Form DIR-8", size=13)
        rs._para(d, "Intimation by Director", center=True, bold=True)
        rs._para(d, "[Pursuant to section 164(2) of the Companies Act, 2013 and rule 14(1) of the Companies (Appointment "
                    "and Qualification of Directors) Rules, 2014]", center=True, italic=True)
        _table(d, [40, 60], [["Registration No. of company (CIN)", company.get("cin") or ""],
                             ["Nominal capital (Rs.)", company.get("authorised_capital") or company.get("authorized_capital") or ""],
                             ["Paid-up capital (Rs.)", company.get("paid_up_capital") or ""],
                             ["Name of company", company.get("company_name") or ""],
                             ["Address of registered office", company.get("registered_office_address") or ""]], header=False)
        rs._para(d, f"To,\nThe Board of Directors of {company.get('company_name')}")
        rs._para(d, f"I, {person['name']}, son / daughter / wife of {person.get('father_name') or BLANK}, resident of "
                    f"{person.get('address') or BLANK}, director in the company since "
                    f"{rs._fmt_date(person.get('date_of_appointment')) if person.get('date_of_appointment') else BLANK}, hereby "
                    "give notice that I am / was a director in the following companies during the last three years:")
        _table(d, [8, 50, 21, 21], [["S. No.", "Name of the company", "Date of appointment", "Date of cessation"]]
                                   + [[str(i), "", "", ""] for i in range(1, 6)], tall=0.7)
        rs._para(d, "I further confirm that I have not incurred disqualification under section 164(2) of the Companies "
                    "Act, 2013 in any of the above companies in the previous financial year, and that I am not "
                    "disqualified to be appointed or re-appointed as a director.")
        _sign(d, ["Signature: ______________________", person["name"], f"DIN: {_din(person) or BLANK}",
                  "Date: ______________        Place: ______________"])
    _one_each(d, company, req, write)


def consent_cs(d, company, req: FormRequest) -> None:
    """Consent of a person to act as Company Secretary (section 203)."""
    name = req.person.strip() or BLANK
    rs._para(d, f"Date: {BLANK}")
    _lines(d, f"To,\nThe Board of Directors\n{company.get('company_name')}\n{company.get('registered_office_address') or BLANK}")
    rs._para(d, f"Subject: Consent to act as Company Secretary of {company.get('company_name')}", bold=True)
    rs._para(d, "Dear Sir / Madam,")
    rs._para(d, f"I, {name}, son / daughter of {BLANK}, resident of {BLANK}{BLANK}, an Associate / Fellow member of the "
                f"Institute of Company Secretaries of India holding membership number {BLANK}, hereby give my consent to "
                f"act as Company Secretary of {company.get('company_name')} with effect from {BLANK}, and declare that I "
                "am not disqualified to act as such.")
    _sign(d, ["Yours faithfully,", " ", "______________________", name, f"Membership No.: {BLANK}",
              f"Place: {BLANK}        Date: {BLANK}"])


# key: (builder, file name, does it fit an LLP)
FORMS = {
    "attendance-sheet": (attendance_sheet, "Attendance_Sheet", True),
    "shorter-notice": (shorter_notice, "Consent_Shorter_Notice", False),
    "leave-of-absence": (leave_of_absence, "Leave_of_Absence", True),
    "explanatory-statement": (explanatory_statement, "Explanatory_Statement", False),
    "proxy-form": (proxy_form, "MGT-11_Proxy_Form", False),
    "attendance-slip": (attendance_slip, "Attendance_Slip", False),
    "dir-2": (consent_dir2, "DIR-2_Consent", False),
    "dir-8": (intimation_dir8, "DIR-8_Intimation", False),
    "cs-consent": (consent_cs, "Consent_Company_Secretary", False),
}


def build(kind: str, company: Dict[str, Any], req: FormRequest) -> bytes:
    d = rs._base_doc(1.9)
    FORMS[kind][0](d, company, req)
    out = io.BytesIO()
    d.save(out)
    return out.getvalue()


@router.post("/{company_id}/{kind}")
async def make(company_id: str, kind: str, req: FormRequest, current_user: User = Depends(VIEW), preview: bool = False):
    if kind not in FORMS:
        raise HTTPException(404, "That format is not available")
    company = await rs.COMPANIES.find_one({"id": company_id})
    if not company:
        raise HTTPException(404, "Company not found")
    if rs._is_llp(company) and not FORMS[kind][2]:
        raise HTTPException(400, "That format is for a company, not an LLP")
    content = None if preview else rs.edited_doc(req)
    content = content or (await aside(build, kind, company, req))
    if preview:
        return rs._preview(content)
    fname = f"{FORMS[kind][1]}_{rs._safe(company.get('company_name'))}.docx"
    await rs._log_doc(company_id, f"format_{kind}", fname, current_user, content)
    return rs._docx_response(content, fname)
