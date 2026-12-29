"""The drafts of the two extracts filed with AOC-4 (Auditor's report and Board's report), set out as the MCA forms are.

The MCA's own wording is kept as it prints it. Long passages sit in ruled boxes that carry over to the next page.
"""
from __future__ import annotations

import html
from datetime import date
from typing import Any, Dict, List, Sequence, Tuple

from backend import roc_compliance_text as text
from backend.roc_aoc4_forms import (CARO_ROWS, CRORE, _Accounts, _day, _fig, _figures, _is_csr, _net_worth, _num, _paragraphs,
                                    _qualified, _typed, ans, marked)
from backend.roc_compliance_text import BLANK, v
from backend.roc_eform import B, C, H, box, circle, grid, head, line, q, radios, rule, space

FORMS = ("audit_extract", "board_extract")


def _say(body: str, sure: bool = True) -> str:
    return body if sure else marked(body)


def _title(name: str, about: str) -> str:
    return (space(8) + grid([33, 300, 437, 515, 576], [
        (22, [C(f'<span style="font-size:14pt">{name}</span>', bold=True), C(), C('<span style="font-size:12pt">Form language</span>', colspan=2)]),
        (44, [C(f'<p style="margin:0"><span style="font-size:8.5pt">{about}</span></p>'), C(), C(circle("English", True)), C(circle("Hindi", False))])],
        after=14) +
        line("Refer instruction kit for filing the form", italic=True, x=33, after=8) +
        line("All fields marked in * are mandatory", italic=True, x=33, after=14) + rule(after=14))


def _wide(label: str, body: str, x1: float = 40, x2: float = 566, after: float = 14, height: float = 26) -> str:
    """A label with a ruled box of running text under it."""
    return line(label, x=33, after=8, keep=True) + grid([x1, x2], [(height, [box(body)])], after=after, split=True)


def _beside(label: str, body: str, edges: Tuple[float, float] = (400.0, 545.0), x: float = 33, after: float = 14,
            height: float = 24) -> str:
    """A label on the left and its box, which may run long, on the right."""
    return grid([x, edges[0], edges[1]], [(height, [C(label, pad="2pt 10pt 0pt 0pt"), box(body)])], after=after, split=True)


def _ruled(xs: Sequence[float], heads: Sequence[str], rows: Sequence[Tuple[float, Sequence[C]]], after: float = 14,
           head_height: float = 34) -> str:
    return grid(xs, [(head_height, [H(x) for x in heads])] + list(rows), after=after, head=1)


def _signature(d: Dict[str, Any]) -> str:
    return "Director" if d["sign1"].get("name") else ""


# ── Extract of Auditor's Report (Standalone) ───────────────────────────────────

def audit_extract(d: Dict[str, Any]) -> str:
    report = d["report"]
    have = bool(report.get("opinion") or report.get("legal"))
    qualified = _qualified(d)
    applies = report.get("caro_applies", "")
    # CARO 2020, paragraph 1(2)(iii), leaves out every Section 8 company, so a silent report still answers "No"
    exempt = d["details"].get("company_type") == "section_8" and applies != "yes"
    applies = "no" if exempt else applies
    out: List[str] = [_title("Extract of Auditor's Report (Standalone)",
                             "[<i>Pursuant to Section 143(2) of the Companies Act,<br>2013 read with Rule 12 of the Companies<br>(Accounts) "
                             "Rules, 2014 and Rule 11 of the<br>Companies (Audit and Auditors) Rules, 2014 </i>]")]
    add = out.append
    if not have:
        add(line(marked("The auditor's report has not been read for this company yet. Upload it in step 1 (Upload documents) "
                     "to fill this extract."), x=33))

    def said(key: str, missing: str = "NA") -> str:
        return _paragraphs(d, key, missing)

    basis = "qualified_basis" if report.get("qualified_basis") else "basis"
    emphasis = "emphasis" if report.get("emphasis") or not report.get("uncertainty") else "uncertainty"
    add(q("*Name of the company", ans(d["name"]), x=33, edges=(396.0, 567.0), h=20))
    add(head("1 Report of the auditor", x=33))
    add(_wide(f"(a) *Opinion of the auditor{f' ({qualified})' if qualified else ''}", said("opinion", ""), 36, 551))
    add(_wide("(b) *Basis of Opinion", said(basis, ""), 36, 551))
    add(_wide("(c) *Emphasis of matter", said(emphasis), 33, 551, height=40))
    add(_beside("(d) *Key audit matters", said("kam"), (375.0, 549.0)))
    add(_beside("(e) *Other information (if any)", said("other_info"), (375.0, 549.0)))
    add(rule(after=14))
    add(head("Auditor’s remarks", x=33))
    add(q("2 Number of qualifications, reservation or adverse remark or disclaimer", ans("1" if qualified else "0", have and not qualified),
          x=33, edges=(371.0, 546.0), h=24, after=18))
    add(_ruled([57, 132, 296, 567], ["S. No.", "Type of remark", "Auditor's comments based on the remark"],
               [(33, [B("1" if qualified else ""), B(ans(qualified, False) if qualified else ""), B("See 1(b) above" if qualified else "")])],
               head_height=33))

    add(rule(after=14))
    add(head("Management responsibility", x=33))
    add(_wide("3 *Responsibilities of Management and Those Charged with Governance for the Financial Statements", said("management", ""), 36, 551))
    add(rule(after=14))
    add(head("Auditor responsibility", x=33))
    add(_wide("4 *Auditor’s Responsibilities for the Audit of the Standalone Financial Statements", said("auditor_resp", ""), 36, 551, after=22))
    add(head("Other details", x=33))
    add(_wide("5 (a) *State other matters as per Rule 11 of Companies (Audit and Auditors) Rules, 2014.", said("rule11", ""), 36, 551))
    add(_wide("5 (b) State any other matters, if any", said("other_matter"), 40, 551, height=36))
    add(_wide("6 (a) *Report on Other Legal and Regulatory requirements", said("legal", ""), 33, 551, after=16))
    picked = {"yes": "Yes", "no": "No"}.get(applies)
    add(line("6 (b) *Whether companies auditors report order(CARO) is applicable on company", x=33, after=16))
    add(radios("", (("Yes", 70.0), ("No", 155.0)), picked, exempt or (bool(picked) and not report.get("scanned")), x=70))

    add(line("(c) Auditors’ comment on the items specified under Companies (Auditors’ Report) Order (CARO)", x=42, after=8, keep=True))
    rows = []
    for label, clause in CARO_ROWS:
        label = label.replace("placement or Preferential", "placement of Preferential")      # as the form words it
        words = report.get(f"caro_{clause}", "") if clause else ""
        if applies == "no":
            second, third = "", ""
        elif words:
            body = html.escape(words, quote=False).replace("\n", "<br>")
            second, third = f"Clause 3({clause})", marked(body) if d["unsure"].get(f"caro_{clause}") else body
        else:
            second, third = BLANK, BLANK
        rows.append((24, [C(label, "all"), C(second, "all"), C(third, "all")]))
    add(grid([37, 233, 408, 566], [(29, [H(x, align="left") for x in ("Particulars", "Auditor's comments on the report",
                                                                     "Details on the comments provided")])] + rows, after=14, split=True, head=1))
    add(_wide("(d) *Reporting on the Internal Financial Controls", said("ifc", ""), 36, 566))
    add(rule(after=18))
    add(head("Attachments", x=33, after=18))
    add(q("(a) Optional attachment(s) - if any", "", x=33, edges=(391.0, 534.0), after=40))
    add(rule(after=18))
    add(head("Declaration by director", x=33))
    add(line("I am authorised to sign this form and declare that all the requirements of Companies Act, 2013 and the rules made thereunder in"
             "<br>respect of the subject matter of this form and matters incidental thereto have been compiled with.", x=33, after=12))
    add(line("I also declare that the information stated in this form is in line with the Auditor’s Report attached with form AOC-4.", x=33, after=22))
    signer = d["sign1"]
    add(q("<b>* To be digitally signed by</b>", "", x=33, edges=(392.0, 567.0), h=36))
    add(q("*Name", ans(signer.get("name")), x=33, edges=(392.0, 567.0), h=24))
    add(q("*Designation <i>(Director/Liquidator/Interim Resolution Professional (IRP)/<br>Resolution Professional (RP))</i>",
          ans(_signature(d)), x=33, edges=(392.0, 567.0), h=26))
    add(q("*Director identification number of the director or<br>PAN of the Interim Resolution Professional (IRP)/ Resolution Professional<br>"
          "(RP)/ Liquidator", ans(signer.get("din")), x=33, edges=(392.0, 567.0), h=24, tall=38))
    add(rule(after=12))
    add(head("Note: Attention is drawn to provisions of Section 448 and 449 of the Companies Act, 2013 which provide for punishment for<br>"
             "false statement / certificate and punishment for false evidence respectively.", x=33, after=2))
    return "".join(out)


# ── Extract of Board's Report ──────────────────────────────────────────────────

SEC186 = ("Corporate identity number (CIN) or foreign company<br>registration number (FCRN) or Limited Liability Partnership number (LLPIN) or"
          "<br>Foreign Limited Liability Partnership number (FLLPIN) or Permanent Account<br>Number (PAN)/Passport for individuals or any other "
          "registration number", "Name of the Party", "Type of person <i>(Individual / Entity)</i>", "Nature of transaction",
          "In case of loan, rate of interest would be enquired", "Brief on the transaction", "Amount (in INR)",
          "Date of passing Board resolution <i>(DD/MM/YYYY)</i>")
DEPOSITS = ("(i) Deposits accepted during year", "(ii) Deposits remained unpaid or unclaimed at end of year",
            "(iii) Amount of default in repayment of deposits or payment of interest thereon beginning of year",
            "(iv) Maximum amount of default in repayment of deposits or payment of interest thereon during year",
            "(v) Amount of default in repayment of deposits or payment of interest thereon end of year",
            "(vi) Number of cases of default in repayment of deposits or payment of interest<br>thereon beginning of year",
            "(vii) Maximum number of cases of default in repayment of deposits or payment of<br>interest thereon during year",
            "(viii) Number of cases of default in repayment of deposits or payment of interest thereon end of year",
            "(ix) Details of deposits which are not in compliance with requirements of Chapter V of<br>Act")


def board_extract(d: Dict[str, Any]) -> str:
    acc = _Accounts(d)
    words = text.report_words(d)
    fixed = dict(words["fixed"])
    by = lambda start: next(body for title, body in fixed.items() if title.startswith(start))
    now = _figures(d, 0)
    kind = d["details"].get("company_type")
    capital, revenue = acc.balance("share_capital", 0), now["revenue"]
    known = capital is not None and revenue is not None
    small = kind not in ("public", "section_8") and known and capital <= 10 * CRORE and revenue <= 100 * CRORE
    applies, csr_known = _is_csr(d, acc)
    qualified = _qualified(d)
    held = any(acc.balance(k, 0) for k in ("non_current_investments", "current_investments", "long_term_loans", "short_term_loans"))
    pat = now["pat"]
    fy_end = int(d["year_end"][-4:])
    born = _day(d["details"].get("date_of_incorporation"))        # first directors did not "change" the Board
    joined = any(date(fy_end - 1, 4, 1) <= (_day(x["appointed"]) or date.min) <= date(fy_end, 3, 31) and _day(x["appointed"]) != born
                 for x in d["people"])
    complaints = any(_num(x) for x in d["posh"])
    csr = BLANK if applies else ""          # nothing under CSR is asked when section 135 does not apply
    out: List[str] = [_title("Extract of Board's Report", "<b>[Pursunat to Section 134 of the Companies Act 2013<br>and Rule 8, 8A and 12 of the "
                                                          "Companies(Accounts) Rules,2014]</b>")]
    add = out.append
    web = (395.0, 570.0)

    # ── page 1 ──
    add(q("*Name of the Company", ans(d["name"]), x=33, edges=web, h=22, after=18))
    add(head("Web address", x=37, after=6))
    add(q("1 Web address, if any, where annual return referred to in sub-section (3) of section 92<br>&nbsp;&nbsp;has been placed",
          _typed(d, "web_address", "NA"), x=37, edges=web, h=26))
    add(rule(after=18))
    add(line("2 Disclosure with regard to Meetings of the Board", x=33, after=16))
    add(radios("(a) *Whether Company is an OPC or Small Company as at the FY end date", (("Yes", 397.0), ("No", 470.0)),
               "Yes" if small else "No", known, x=45, after=22))
    add(head("(b) BOARD MEETINGS", x=45, after=8))
    add(q("(i) *Number of meetings held", ans(d["meeting_count"]), x=60, edges=web, h=24, after=18))

    def attendance(edges: Sequence[float], first: Sequence[str], rows: Sequence[Tuple[float, Sequence[C]]]) -> str:
        top = [(30, [H(x, rowspan=2, valign="top") for x in first] + [H("Attendance", colspan=2)]),
               (28, [H("Number of directors<br>attended"), H("% of attendance")])]
        return grid(edges, top + list(rows), after=18, head=2)

    meetings = []
    for i, day in enumerate(d["meetings"], 1):
        present = d["meeting_present"][i - 1]
        meetings.append((24, [B(str(i)), B(v(day)), B(str(len(d["people"]))), B(ans(present)),
                              B(ans(f"{int(present) * 100 / len(d['people']):.2f}" if d["people"] else ""))]))
    add(attendance([33, 60, 190, 325, 445, 576], ["S. No.", "Date of meeting (DD/MM/YYYY)", "Total Number of directors as on<br>the date of meeting"], meetings))
    add(head("(c) COMMITTEE MEETINGS", x=45, after=8))
    add(q("(i) *Number of meetings held", ans("0"), x=60, edges=web, h=20, after=12))
    committee = [33, 60, 176, 284, 416, 504, 576]
    heads = ["S. No.", "Type of meeting", "Date of meeting<br>(DD/MM/YYYY)", "Total Number of directors as<br>on the date of meeting"]
    add(attendance(committee, heads, []))

    # ── page 2 ──
    add(attendance(committee, heads, [(24, [B("1")] + [B("") for _ in range(5)])]))
    add(rule(after=18))
    add(head("Important disclosures", x=33, after=8))
    duties = ('<p style="margin:0">In accordance with the provisions of Section 134(5) of the Companies Act 2013, your directors confirm that:</p>' +
              "".join(f'<p style="margin:0">{letter}) {body}</p>' for letter, body in zip("abcde", words["duties"])))
    add(_wide("3*Directors’ Responsibility Statement", duties, 50, 566))
    add(_wide("4 *State the details in respect of frauds reported by auditors under sub-section (12) of section 143 other than those which are "
              "reportable to the Central Government", by("Details Of Fraud"), 50, 566))
    add(_wide("5 Disclosure of statement on declaration given by Independent Directors under section 149(6)", words["independent"], 45, 566))
    add(_wide("6 Disclosure for Companies covered under section 178(1) on Directors appointment and remuneration including other matters provided "
              "under section 178(3)", words["s178"], 45, 566))
    add(head("Audit Remarks", x=33, after=8))
    add(line("Explanations / comments on qualification, reservation or adverse remark or disclaimer made by the auditor and company secretary in"
             "<br>the audit reports", x=33, after=12))
    add(line("7 Auditor's Remarks", x=33, after=12))
    add(_ruled([37, 64, 300, 576], ["S. No.", "Auditors' qualifications, reservations or adverse<br>remarks or disclaimer in the auditors' report",
                                    "Directors' comments on qualifications, reservations or adverse<br>remarks or disclaimer of the auditors as per Board's report"],
               [(33, [B("1"), B(marked(html.escape((d["report"].get("qualified_basis") or qualified)[:600], quote=False)) if qualified else "NIL"),
                      B(marked(words["comment"]) if qualified else "NIL")])]))
    add(line("8 Secretarial auditor's remarks", x=33, after=2))

    # ── page 3 ──
    add(_ruled([37, 66, 295, 576], ["S. No", "Qualification, reservations or adverse remarks or<br>disclaimer in the secretarial auditor's report",
                                    "Directors' comments on qualifications, reservations or adverse<br>remarks or disclaimer of the secretarial auditors "
                                    "as per Board's<br>report"], [(24, [B("1"), B("NA"), B("NA")])], head_height=43))
    add(rule(after=16))
    add(head("Section 186 details", x=33, after=8))
    add(line("9 Details of loan, guarantee, investment or security is given by the company as per section 186", x=33, after=16))
    yes_no = (("Yes", 450.0), ("No", 512.0))
    add(radios("(a) *Whether any loan, guarantee is given by the company or securities of any other<br>body corporate purchased?", yes_no,
               "No", not held, x=50, h=26, after=4))
    add(radios("(b) Whether the Company falls in the category provided under section 186(11)?", yes_no, "", True, x=50, after=10))
    add(radios("(c) *Are there any reportable transactions on which section 186 applies? (whether or not<br>threshold exceeds 60% of its paid-up "
               "share capital, free reserves and securities premium<br>account or 100%&nbsp; of its free reserves and securities premium account)",
               yes_no, "No", not held, x=50, h=38, after=6))
    add(q("(d) Brief details as to why transaction is not reportable", "NA", x=50, edges=(398.0, 541.0), h=18, after=6))
    add(line("10 Table for enquiring&nbsp; the details", x=33, after=14))
    add(q("*Number of transactions", ans("0", not held), x=33, edges=(398.0, 541.0), h=18))
    add(grid([49, 377, 566], [(29, [C("Block-1", "all", colspan=2, bold=True, valign="middle")])] +
             [(87 if not i else 34, [C(label, "all", bold=True, valign="middle"), C("", "all")]) for i, label in enumerate(SEC186)], after=2))

    # ── page 4 (and what runs on to page 5) ──
    add(grid([49, 377, 566], [(72, [C("Whether the threshold of 60% of paid-up share capital, free reserves and<br>securities premium account or "
                                     "100% of its free reserves and securities premium<br>account breached?", "all", bold=True, valign="middle"), C("", "all")]),
                              (48, [C("Whether the transaction falls under the purview of proviso to Section 186(3) and<br>Company is not required "
                                      "to pass SR.", "all", bold=True, valign="middle"), C("", "all")]),
                              (29, [C("SRN of MGT-14", "all", bold=True, valign="middle"), C("", "all")])], after=18))
    narrow = (401.0, 539.0)
    reserves = words["reserves"] if pat is not None else BLANK
    state = words["state"] if revenue is not None else BLANK
    add(_beside("11 *Description of state of company’s affairs", state, narrow))
    add(line("12 Disclosure relating to amounts if any which is proposed to carry to any reserves", x=33, after=10))
    add(_beside("(a) Brief description", reserves, narrow, x=42))
    add(_beside("(b) Amount (in INR)", ans(_fig(pat), False), narrow, x=42, height=14))
    add(line("13 Disclosures relating to amount recommended to be paid as dividend", x=33, after=10))
    add(_beside("(a) Brief description", words["dividend"], narrow, x=42, height=14))
    add(_beside("(b) Amount (in INR)", "0", narrow, x=42, height=14))
    add(_beside("14 *Details of material changes and commitment occurred during period between the<br>&nbsp;&nbsp;&nbsp;end of FY and the date of "
                "report, affecting financial position of company", by("Material changes"), narrow))
    add(_beside("15 *Disclosure of statement on development and implementation of risk management<br>&nbsp;&nbsp;&nbsp;policy",
                by("Risk Management"), narrow))

    # ── CSR ──
    add(rule(after=10))
    add(head("CSR details", x=33, after=12))
    add(line("16 Details on policy development and implementation by company on corporate social responsibility initiatives taken during year", x=33, after=12))
    add(radios("(a)(i) *Whether CSR is applicable as per section 135", (("Yes", 392.0), ("No", 470.0)), "Yes" if applies else "No",
               csr_known and not applies, x=42, after=16))
    small_box = (401.0, 538.0)
    add(q("(ii) Turnover (in Rs.)", ans(_fig(revenue), False) if applies else "", x=57, edges=small_box, h=18, after=14))
    add(q("(iii) Net worth (in Rs.)", ans(_fig(_net_worth(acc, 0)), False) if applies else "", x=57, edges=small_box, h=18, after=12))
    add(line("(b) Net profits for last three financial years", x=42, after=8))
    add(grid([42, 75, 212, 314, 415, 517], [
        (25 if i < 2 else 52, [C(number, "all", bold=True), C(label, "all", bold=True)] + [B(csr) for _ in range(3)])
        for i, (number, label) in enumerate((("(i)", "Financial year ended"), ("(ii)", "Profit before tax (In Rs.)"),
                                             ("(iii)", "Net Profit computed u/s 198<br>adjusted as per rule 2(1)(f) of the<br>Companies (CSR "
                                                       "policy) Rules,<br>2014(in Rs.)")))], after=18))
    for label, x in (("17 Average net profit of the company for last three financial years (as defined in<br>&nbsp;&nbsp;Explanation to sub-section "
                      "(5) section 135 of the Act) (in Rupees)", 33), ("18 Prescribed CSR Expenditure (two percent. of the amount as in item 17 "
                      "above)<br>&nbsp;&nbsp;(in Rupees)", 33), ("19 (a) Total amount spent on CSR for the financial year (in Rupees)", 33),
                     ("(b) Amount spent in local area (in Rupees)", 47)):
        add(q(label, csr, x=x, edges=(401.0, 539.0), h=18, tall=28 if "<br>" in label else 0, after=14))
    add(line("(c) Manner in which the amount spent during the financial year as detailed below", x=47, after=8))
    add(q("Number of CSR activities<br><i>(if number of programmes/ projects/ activities is more than twenty, submit the<br>remaining details in "
          "EXCEL sheet as specified in instruction kit):</i>", csr, x=55, edges=(401.0, 539.0), h=18, tall=38, after=8))
    csr_table = [43, 64, 128, 192, 255, 319, 383, 447, 510, 564]
    add(grid(csr_table, [
        (136, [H(x, valign="top", size=9) for x in (
            "S.<br>No.", "CSR project or<br>activity<br>identified", "Sector in<br>which the<br>project is<br>covered",
            "Projects or<br>programs<br>- Specify the<br>State /Union<br>Territory<br>where the<br>Project/<br>Program was<br>undertaken",
            "Projects or<br>programs-<br>Specify the<br>district where<br>projects or<br>programs was<br>undertaken",
            "Amount<br>outlay<br>(budget)<br>project or<br>programs wise<br>(in Rs.)", "Amount spent<br>on the<br>projects or<br>programs<br>(in Rs.)",
            "Expenditure<br>on<br>Administrativ<br>e overheads<br>(in Rs.)", "Mode of<br>Amount<br>spent")]),
        (29, [H(f"({n})") for n in range(1, 10)]), (17, [B("") for _ in range(9)])], after=2))

    # ── page 6 ──
    add(grid(csr_table, [(33, [B(""), H("TOTAL", align="left")] + [B("") for _ in range(7)])], after=18))
    add(q("20 *Give details (name, address and email address) of implementing agency(ies)", csr, x=33, edges=(392.0, 551.0), h=18, after=20))
    add(q("21 (a)&nbsp; Explanation for not spending<br><i>&nbsp;&nbsp;&nbsp;(Inability of company to formulate a well-conceived CSR Policy/Adoption "
          "of long<br>&nbsp;&nbsp;&nbsp;gestation CSR programmes or projects/Suitable implementing agencies not<br>&nbsp;&nbsp;&nbsp;found/ Non-receipt "
          "of utilization certificate from implementing agencies/Delay<br>&nbsp;&nbsp;&nbsp;in formation of CSR committee/Delay in implementation of "
          "plan/ Restructuring<br>&nbsp;&nbsp;&nbsp;of CSR Policies etc./Budget advanced to NGO’s but not spent/Delay in project<br>&nbsp;&nbsp;&nbsp;"
          "identification/Lack of prior expertise/Delay in capacity building/Others)</i>", csr, x=33, edges=(389.0, 551.0), h=18, tall=92))
    add(q("(b) If others, specify", csr, x=47, edges=(389.0, 548.0), h=18, after=18))
    add(radios("22 Whether a responsibility statement of the CSR Committee on the implementation<br>&nbsp;&nbsp;&nbsp;and monitoring of CSR Policy is "
               "enclosed to the Board’s Report", (("Yes", 392.0), ("No", 466.0)), "" if not applies else None, True, x=33, h=26, after=8))
    add(rule(after=18))
    add(head("Rule 8/8A disclosures", x=33, after=18))
    add(line("23 Disclosures under Rule 8/8A of Companies Accounts Rules 2014", x=33, after=12))
    mid = (399.0, 542.0)
    energy = by("Conservation of Energy")
    add(_beside("(a) Details regarding technology absorption as per Rule 8(3)(B)", energy, mid, x=47))
    add(_beside("(b) Details regarding energy conservation as per Rule 8(3)(A)", energy, mid, x=47))
    add(_beside("(c) Details regarding foreign exchange earnings and outgo as per Rule 8(3)(C)",
                marked("There were no Foreign Exchange Earnings and Outgo during the year."), mid, x=47))
    add(_beside("(d) Report on highlights on performance of subsidiaries, associates and joint venture<br>companies and their contribution to "
                "overall performance of the companies during the period under report", by("Details of Subsidiary"), mid, x=47, height=36))

    # ── pages 7 to 9 ──
    add(line("<b>(e) Disclosure as per rule 8(5) of Companies Accounts Rules 2014</b>", x=33, after=22))
    for label, body, height in (
            ("(i)*Disclosure of companies which have become or ceased to be its subsidiaries, joint<br>ventures or associate companies during year", "NA", 32),
            ("(ii) Statement regarding opinion of the Board with regard to integrity, expertise and<br>&nbsp;&nbsp;&nbsp;experience (including the "
             "proficiency) of the independent directors appointed<br>&nbsp;&nbsp;&nbsp;during the year", "NA", 32),
            ("(iii) The details in respect of adequacy of internal financial controls with reference to<br>&nbsp;&nbsp;&nbsp;the Financial Statements.",
             words["ifc"], 30),
            ("(iv) A disclosure, as to whether maintenance of cost records as specified by the<br>&nbsp;&nbsp;&nbsp;Central Government under sub-section "
             "(1) of section 148 of the Companies Act,<br>&nbsp;&nbsp;&nbsp;2013, is required by the Company and accordingly such accounts and records "
             "are<br>&nbsp;&nbsp;&nbsp;made and maintained.", words["cost"], 44),
            ("(v) The details of application made or any proceeding pending under the Insolvency<br>&nbsp;&nbsp;&nbsp;and Bankruptcy Code, 2016 (31 of "
             "2016) during the year along with their status as<br>&nbsp;&nbsp;&nbsp;at the end of the financial year", marked("NA"), 40),
            ("(vi) The details of difference between amount of the valuation done at the time of one<br>&nbsp;&nbsp;&nbsp;time settlement and the valuation "
             "done while taking loan from the Banks or<br>&nbsp;&nbsp;&nbsp;Financial Institutions along with the reasons thereof", marked("NA"), 40),
            ("(vii) *Disclosure of financial summary or highlights", state, 24),
            ("(viii) *Disclosure of change in nature of business", words["business"], 24),
            ("(ix) *Details of directors or key managerial personnel who were appointed or have<br>&nbsp;&nbsp;&nbsp;resigned during year",
             _say(words["board_change"], not joined), 26)):
        add(_beside(label, body, mid, height=height, after=18))
    add(head("(f) Other disclosures relating to deposits covered under Chapter V of Companies Act<br>under Rule 8(5)", x=47, after=16))
    for label in DEPOSITS:
        add(q(label, "0", x=47, edges=(411.0, 553.0), h=24, after=14))
    add(_beside("(g) Details of significant and material orders passed by regulators or courts or tribunals<br>&nbsp;&nbsp;&nbsp;impacting going "
                "concern status and company’s operations in future", by("Details of significant"), (410.0, 553.0), x=47))
    add(_beside("(h) A statement indicating the manner in which formal annual evaluation has been<br>&nbsp;&nbsp;&nbsp;made by the Board of its own "
                "performance and that of its committees and individual<br>&nbsp;&nbsp;&nbsp;directors", "NA", (410.0, 553.0), x=47, height=30))
    add(line("<b>(i) Disclosure for compliance with other statutory laws</b>", x=55, after=14))
    wide = (410.0, 552.0)
    add(_beside("(a) A statement that the company has complied with provisions relating to the<br>constitutionof Internal Complaints Committee under "
                "the Sexual Harassment of Women "
                "at Workplace (Prevention, Prohibition and Redressal) Act, 2013.", words["posh"], wide, x=47, height=40))
    for label, value in (("(i) Number of Sexual Harassment Complaints received", ans(d["posh"][0])),
                         ("(ii) Number of Sexual Harassment Complaints disposed off", ans(d["posh"][1])),
                         ("(iii) Number of Sexual Harassment Complaints beyond 90 days.", _say(v(d["posh"][2]), not complaints))):
        add(q(label, value, x=47, edges=wide, h=24, after=14))
    add(_beside("(b) Statement that the company has complied with Maternity Benefit Act.",
                words["maternity"] if d["maternity"] else marked("NA"), wide, x=47))
    add(line("(j) Number of employees as on the closure of financial year", x=47, after=14))
    for label, key in (("Female", "employees_female"), ("Male", "employees_male"), ("Transgender", "employees_transgender")):
        add(q(label, _typed(d, key), x=90, edges=wide, h=24))
    add(q("24 (i) Number of other matters to be included in Director’s Report.", ans("0"), x=47, edges=wide, h=24))
    add(q("(ii) Heading for the matter", "", x=58, edges=wide, h=24))
    add(q("(iii) Reference to section/rule to which it pertains", "", x=58, edges=wide, h=24))
    add(q("(iv) Brief description of the matter", "", x=58, edges=wide, h=24, after=20))
    add(rule(after=30))
    add(head("Attachments", x=33, after=12))
    add(q("(a) Company CSR policy as per sub-section (4) of section 135", "To attach" if applies else "", x=47, edges=(415.0, 553.0), h=20, after=18))
    add(q("(b)Details of other entity(s)", "", x=47, edges=(417.0, 554.0), h=20, after=18))
    add(q("(c) Details of remaining CSR activities", "", x=47, edges=(416.0, 553.0), h=20, after=2))

    # ── page 10 ──
    add(q("(d) Optional attachment(s) -if any", "", x=47, edges=(417.0, 554.0), h=20, after=14))
    add(rule(after=16))
    add(head("Declaration", x=42, after=14))
    add(grid([42, 372, 510, 520, 576], [(20, [C("I am authorised by the Board of Directors of the Company vide resolution no*", pad="4pt 0pt 0pt 0pt"),
                                             box(_typed(d, "resolution_no"), pad="3pt 4pt 2pt 7pt"), C(), C("Dated*", pad="4pt 0pt 0pt 0pt")])], after=10))
    add(grid([42, 180, 186, 576], [(20, [box(_typed(d, "resolution_date"), pad="3pt 4pt 2pt 7pt"), C(),
                                        C("to sign this is form and declare that all the requirements of Companies Act, 2013 and the", pad="4pt 0pt 0pt 0pt")])], after=6))
    add(line("rules made thereunder in respectof the subject matter of this form and matters incidental thereto have been complied with.", x=42, after=14))
    add(line("I further declare that:", x=42, after=14))
    add(line("1 Whatever is stated in this form and in the attachments thereto is true, correct and complete and no information material to the<br>"
             "&nbsp;&nbsp;&nbsp;subject matter of this form has been suppressed or concealed and is as per the original records maintained by the company.",
             x=42, after=14))
    add(line("2 All the required attachments have been completely and legibly attached to this form.", x=42, after=36))
    signer = d["sign1"]
    add(q("<b>To be digitally signed by</b>", "", x=42, edges=(408.0, 552.0), h=30, after=12))
    add(q("* Designation" + "<br><i><span style=\"font-size:8pt\">&nbsp;&nbsp;&nbsp;&nbsp;((Director/Liquidator/Interim Resolution Professional "
          "(IRP)Resolution Professional (RP))</span></i>", ans(_signature(d)), x=42, edges=(408.0, 552.0), h=24, tall=30))
    add(q("* Director identification number of the director or<br>PAN of the Interim Resolution Professional (IRP) or Resolution Professional (RP)"
          "<br>-or Liquidator", ans(signer.get("din")), x=42, edges=(408.0, 552.0), h=20, tall=40))
    return "".join(out)
