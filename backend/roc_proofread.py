"""Proofreading of the annual compliance papers, run when they are printed or downloaded.

A "fix" finding stops the download, so it is raised only for something plainly wrong that the person can
correct, in the details or on the page itself. Anything that may be right is a "check", which they can pass.
Fixed rules only, run on this server: nothing is sent to an outside service. It reads both the details
and the pages as they stand (a page may have been edited by hand). It does not check grammar or the law.

A finding may say where to go and what would settle it, for the screen to act on when the point is clicked:
`doc` and `find` (the paper and the words on it), and `fix` (which detail to correct).
"""
from __future__ import annotations

import html
import re
from datetime import date, datetime
from typing import Any, Dict, List

from backend import roc_aoc4_forms as forms
from backend import roc_llp_forms as llp_forms
from backend import roc_mgt_forms as mgt_forms

BLANK_RE = re.compile(r"(?<!_)_{10}(?!_)")          # a missing detail; signature lines are longer
DOUBLE_RE = re.compile(r"\b(the|of|and|to|in|is|be|for|on|by|with|was|were)[ \t]+\1\b", re.I)
# fixed sentences of the directors' report that the details can prove wrong
SAYS_NO_CHANGE_IN_BOARD = "no change in the constitution of board"
SAYS_NO_QUALIFICATION = "there were no qualifications, reservations or adverse remarks"
SAYS_NO_CHANGE_IN_CAPITAL = "there was no change in the share capital"
SAYS_NO_COMPLAINTS = "there were no cases or complaints"
CIN_RE = re.compile(r"\b[UL]\d{5}[A-Z]{2}\d{4}[A-Z]{3}\d{6}\b")
DIN_RE = re.compile(r"\bDIN\s*:\s*([0-9]+)", re.I)
DATE_RE = re.compile(r"\b(\d{2})/(\d{2})/(\d{4})\b")


def plain(page: str) -> str:
    text = re.sub(r"<(?:br|/p|/td|/tr|/li)[^>]*>", "\n", page or "", flags=re.I)
    text = html.unescape(re.sub(r"<[^>]+>", "", text)).replace("\xa0", " ").replace("\u200b", "")
    return re.sub(r"[ \t]+", " ", text)


def _number(value: Any):
    try:
        return float(str(value).replace(",", "").strip())
    except ValueError:
        return None


def _day(value: Any):
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y"):
        try:
            return datetime.strptime(str(value or "").strip(), fmt).date()
        except ValueError:
            continue
    return None


E_FORMS = {*forms.FORMS, *mgt_forms.FORMS, *llp_forms.FORMS}
TAX_KEYS = ("current_tax", "deferred_tax", "earlier_tax")


def _signed(value: Any):
    """A figure as the papers write it: (1,200) is less than nothing."""
    text = str(value or "").replace(",", "").strip()
    n = _number(text.strip("()"))
    return None if n is None else -n if text.startswith("(") else n


def rounding(data: Dict[str, Any]) -> float:
    """What rounding in the printed accounts can explain, in rupees. Accounts in hundreds or thousands may add up to
    a unit or two more or less than the total they print; where every figure ends in 00, that is the unit."""
    said = _number(data["details"].get("tolerance")) or 2
    values = [abs(n) for row in data.get("statements") or [] for n in map(_signed, row[1:3]) if n]
    step = 1
    while step < 1000 and len(values) >= 5 and all(n % (step * 10) == 0 for n in values):
        step *= 10
    return max(said, 2 * step if step > 1 else 2)


def _amount(n: float) -> str:
    return f"({abs(n):.0f})" if n < 0 else f"{n:.0f}"


def yellow_blanks(page: str) -> str:
    """A detail still to be filled goes into the Word and PDF files highlighted yellow."""
    return BLANK_RE.sub(f'<span style="{forms.MARK}">{"_" * 10}</span>', page or "")


def _on_page(text: str, n: float) -> bool:
    return bool(re.search(rf"(?<![\d.]){abs(n):.0f}(?!\d|\.\d*[1-9])", text))


def _profit(say, data: Dict[str, Any], report_text: str, slack: float) -> None:
    """The profit the report works out must be the one the audited accounts print, unless it was corrected by hand."""
    page = re.sub(r"(?<=\d),(?=\d)", "", report_text)
    row = next((r for r in data["statements"] if r and r[0].lower() == "profit after tax"), [])
    for column, year, fin in ((1, "current", data["fin"]), (2, "previous", data.get("prev") or {})):
        printed = _signed(row[column]) if len(row) > column else None
        worked = _number(fin.get("pat_abs"))
        if printed is None or worked is None:
            continue
        worked = -worked if fin.get("is_loss") else worked
        if abs(worked - printed) <= slack:
            continue
        said = lambda n: f"a {'loss' if n < 0 else 'profit'} of Rs. {abs(n):,.0f}"
        start = "Previous year: the report" if year == "previous" else "The report"
        # one tax line with its sign turned round often accounts for the whole difference
        suggest = {}
        for key in TAX_KEYS:
            tax = _signed(fin.get(key))
            if tax and abs(worked + 2 * tax - printed) <= slack:
                suggest = {key: _amount(-tax)}
                break
        fix = {"kind": "figures", "year": year, "printed": printed, "worked": worked, "slack": slack, "suggest": suggest}
        hint = ""
        if suggest:
            key = next(iter(suggest))
            hint = (f" {key.replace('_', ' ').capitalize()} looks like a "
                    f"{'credit' if _signed(suggest[key]) < 0 else 'charge'}: {suggest[key]}.")
        fixed_by_hand = _on_page(page, printed)
        if fixed_by_hand and _on_page(page, worked):
            say("fix", f"{start} still shows Rs. {abs(worked):,.0f} in places; the audited accounts show "
                       f"{said(printed)}.{hint}", "Directors' report", "directors_report", f"{abs(worked):.0f}", fix)
        elif fixed_by_hand:
            say("check", f"{start} was corrected on the page to {said(printed)}, but Figures still works out "
                         f"{said(worked)}. Check the tax lines of the table.{hint}", "Directors' report",
                "directors_report", f"{abs(printed):.0f}", fix)
        else:
            say("fix", f"{start} works out {said(worked)}, but the audited accounts show {said(printed)}."
                       f"{hint or ' Check expenses and every tax line.'}", "Directors' report", "directors_report",
                f"{abs(worked):.0f}", fix)


def _year_later(day: date, start: date, end: date):
    """The same day in the financial year, where only the year looks mistyped."""
    for year in (day.year + 1, day.year - 1):
        try:
            moved = day.replace(year=year)
        except ValueError:
            continue
        if start <= moved <= end:
            return moved.isoformat()
    return ""


def proofread(body, data: Dict[str, Any], pages: List[Dict[str, str]]) -> List[Dict[str, Any]]:
    """`data` is what the papers are written from; `pages` are the pages about to leave."""
    found: List[Dict[str, Any]] = []

    def say(level: str, text: str, where: str = "", doc: str = "", find: str = "", fix: Dict[str, Any] = None):
        extra = {k: v for k, v in (("doc", doc), ("find", find), ("fix", fix)) if v}
        found.append({"level": level, "where": where, "text": text, **extra})

    def side(tab: str, section: str) -> Dict[str, str]:
        return {"kind": "section", "tab": tab, "section": section}

    name, cin = data["name"], data["cin"]
    kinds = {re.sub(r"_\d+$", "", p.get("key", "")) for p in pages}
    filing = bool(kinds - {"mbp1", "interest_list", "llp_deed", "llp_supplementary"})   # a paper of the financial year
    if getattr(body, "auditor_unasked", False) and kinds & {"consent_request", "auditor_consent", "auditor_certificate",
                                                          "resolution", "intimation", "adt1_form"}:
        say("check", "The year the present auditor was appointed is not chosen, so ADT-1 is taken as due. Confirm the five "
                     "years are over.", "ADT-1")
    report_text = ""
    directors = {p["din"] for p in data["people"] if p["din"]}
    for page in pages:
        where, text = page.get("title") or page.get("key") or "Page", plain(page.get("html", ""))
        flat = re.sub(r"\s+", " ", text).upper()
        kind = re.sub(r"_\d+$", "", page.get("key", ""))
        if kind == "directors_report":
            report_text = flat.lower()
        key = page.get("key", "")
        blanks = len(BLANK_RE.findall(text))
        if blanks:
            # a data sheet is a working paper; some of its lines are filled on the MCA portal itself
            # a data sheet or an e-form draft has boxes that are filled by hand or on the MCA portal
            working = kind.endswith("_sheet") or kind in E_FORMS
            need = "" if working or not data.get("missing") else f" Still needed: {'; '.join(data['missing'])}."
            wants = not working and any("shareholders\u2019 addresses" in x or "shareholders' addresses" in x
                                        for x in data.get("missing") or []) and kind in ("list_shareholders", "return_sheet")
            say("check" if working else "fix",
                f"{blanks} blank{'s' if blanks > 1 else ''} still to be filled, highlighted yellow on the page.{need}", where,
                key, "__________", {"kind": "addresses"} if wants else None)
        highlights = page.get("html", "").count(forms.MARK) if kind in E_FORMS else 0
        if highlights > 2:               # two are the heading's own: the word DRAFT and the word "yellow"
            say("check", "Some answers are highlighted in yellow: worked out, assumed or faintly read. Check each before filing.", where, key)
        if name and name not in flat:
            say("fix", f"The company name is not written as “{name}” anywhere on this page.", where, key)
        other = sorted(set(CIN_RE.findall(flat)) - {cin}) if cin and kind not in ("mbp1", "interest_list", "aoc2_form", "llp_form11") else []
        if other:
            say("fix", f"Another company's CIN is on this page: {', '.join(other)}.", where, key, other[0])
        wrong = sorted(set(DIN_RE.findall(flat)) - directors)
        if wrong and directors:
            say("fix", f"DIN {', '.join(wrong)} does not belong to any director listed.", where, key, wrong[0])
        for d, m, y in DATE_RE.findall(text):
            try:
                date(int(y), int(m), int(d))
            except ValueError:
                say("fix", f"{d}/{m}/{y} is not a real date.", where, key, f"{d}/{m}/{y}")
        double = DOUBLE_RE.search(text)
        if double:
            say("check", f"A word is repeated: “{double[0]}”.", where, key, double[0])

    if kinds & {"llp_deed", "llp_supplementary"}:
        for wanted in data.get("missing", []):
            if wanted.startswith(("profit shares adding", "two designated")):
                say("fix", f"An LLP agreement needs {wanted}.", "LLP agreement")

    if "llp_form8" in kinds:
        for text in llp_forms.problems(data["accounts"]):
            say("fix", text, "LLP Form 8")

    waiting = sum(not r.answered for r in body.related)
    if "aoc2" in kinds and waiting:
        say("fix", f"Answer the questions on {waiting} related party transaction{'s' if waiting > 1 else ''} "
                   "(Related parties on the right).", "Form AOC-2", fix={"kind": "related"})

    if cin and len(cin) == 21 and not CIN_RE.fullmatch(cin):
        say("fix", f"The CIN {cin} is not in the usual pattern.", find=cin, fix={"kind": "field", "name": "cin", "label": "CIN"})
    elif cin and len(cin) != 21 and body.entity == "pvt":
        say("fix", f"A CIN has 21 characters; {cin} has {len(cin)}.", find=cin, fix={"kind": "field", "name": "cin", "label": "CIN"})
    if body.email and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", body.email.strip()):
        say("fix", f"The email address {body.email.strip()} does not look complete.",
            find=body.email.strip(),
            fix={"kind": "field", "name": "email", "label": "Company email"})
    dins = [p["din"] for p in data["people"] if p["din"]]
    for din in sorted(set(dins)):
        if not re.fullmatch(r"\d{8}", din):
            say("fix", f"A DIN has 8 digits; check {din}.", find=din, fix=side("disclosures", "interests"))
        if dins.count(din) > 1:
            say("fix", f"DIN {din} is given to two directors.", find=din, fix=side("aoc4", "directors"))
    if filing and body.signer1 == body.signer2 and body.signer1 >= 0 and len(data["people"]) > 1:
        say("fix", "The same person is chosen to sign twice.", fix=side("aoc4", "signing"))

    member = data["auditor"]["mem_no"]
    if member and not re.fullmatch(r"\d{6}", member):
        say("check", f"An ICAI membership number has 6 digits; check {member}.",
            fix={"kind": "auditor", "name": "mem_no", "label": "Membership no."})
    udin = str(data["details"].get("udin") or "").replace(" ", "")
    if udin and (len(udin) != 18 or (member and udin[2:8] != member)):
        said = f"it has {len(udin)} characters, not 18" if len(udin) != 18 else f"it carries {udin[2:8]}, not {member}"
        say("check", f"The UDIN does not agree with the auditor's membership number: {said}. Check it against the audit report.",
            fix={"kind": "detail", "name": "udin", "label": "UDIN"})
    signed_in = _day(data["details"].get("signed_on"))
    if len(udin) == 18 and signed_in and udin[:2] not in (f"{signed_in.year % 100:02d}", f"{(signed_in.year + 1) % 100:02d}"):
        say("check", f"The UDIN starts with {udin[:2]}, but the audit report was signed in {signed_in.year}. Check both.",
            fix={"kind": "detail", "name": "udin", "label": "UDIN"})

    year_end = date(int(data["fy_long"][-4:]), 3, 31)
    signed, report, audit = _day(body.report_date), "directors_report" in kinds, _day(data["details"].get("signed_on"))
    if filing and signed and signed <= year_end:
        say("fix", "The signing date is before the financial year had ended.", find=signed.strftime("%d/%m/%Y"),
            fix={"kind": "field", "name": "report_date", "type": "date", "label": "Signing date"})
    if report and signed and audit and signed < audit:
        say("fix", "The directors' report is dated before the audit report was signed.", find=signed.strftime("%d/%m/%Y"),
            fix={"kind": "field", "name": "report_date", "type": "date", "label": "Signing date"})

    # what the fixed wording says, against what the details show. Rewording the sentence on the page clears it.
    if report:
        where = "Directors' report"
        slack = rounding(data)
        _profit(say, data, report_text, slack)
        if body.related and not any(r.include for r in body.related):
            say("check", "The accounts list related party transactions, but none is included in Form AOC-2.", where,
                fix=side("aoc4", "related"))
        start = date(year_end.year - 1, 4, 1)
        born = _day(data["details"].get("date_of_incorporation"))          # first directors did not "change" the Board
        joined = [p["name"] for p in data["people"]
                  if start <= (_day(p["appointed"]) or date.min) <= year_end and _day(p["appointed"]) != born]
        if joined and SAYS_NO_CHANGE_IN_BOARD in report_text:
            say("fix", f"{', '.join(joined)} joined during the year, but the report says the Board did not change. "
                       "Reword that sentence with Edit.", where, "directors_report", SAYS_NO_CHANGE_IN_BOARD)
        opinion = str(data["details"].get("opinion") or "")
        if opinion and not re.search(r"unqualified|unmodified|clean", opinion, re.I) and SAYS_NO_QUALIFICATION in report_text:
            say("fix", f"The audit opinion reads “{opinion}”, but the report says there is no qualification.", where,
                "directors_report", SAYS_NO_QUALIFICATION, {"kind": "detail", "name": "opinion", "label": "Audit opinion"})
        for row in data["statements"]:
            if row and "share capital" in row[0].lower() and len(row) > 2 and SAYS_NO_CHANGE_IN_CAPITAL in report_text:
                now, before = _number(row[1]), _number(row[2])
                if now is not None and before is not None and now != before:
                    say("fix", "Share capital differs from last year, but the report says it did not change.", where,
                        "directors_report", SAYS_NO_CHANGE_IN_CAPITAL)
        posh = [_number(x) for x in data["posh"]]
        if None in posh:
            say("fix", "Give a number for each sexual harassment complaint count.", where, fix=side("aoc4", "workplace"))
        elif any(posh) and SAYS_NO_COMPLAINTS in report_text:
            say("fix", "Complaints are counted, but the report also says none were filed. Reword that sentence with Edit.",
                where, "directors_report", SAYS_NO_COMPLAINTS)

    # the capital at the year end, as the accounts show it: shares issued after formation may not be in the master data
    printed = next((_number(row[1]) for row in data["statements"] if len(row) > 1 and row[0].lower() == "share capital"), None)
    paid, face = printed or _number(data["details"].get("paid_up_capital")), _number(body.face_value)
    shares = sum(m["_n"] for m in data["members"])
    # accounts in hundreds or thousands cannot show the last rupees of the capital: that much is not a difference
    if kinds & {"list_shareholders", "return_sheet"} and paid and face and shares and abs(shares * face - paid) >= rounding(data) / 2:
        say("check", f"Shareholders hold Rs. {shares * face:,.0f}, but the paid-up capital is Rs. {paid:,.0f}.",
            fix=side("mgt", "members"))
    names = [m["name"] for m in data["members"]]
    for twice in sorted({n for n in names if names.count(n) > 1}):
        say("check", f"{twice} is listed twice among the shareholders.", fix=side("mgt", "members"))
    days = [d for d in body.meeting_dates if d] if kinds & {"directors_report", "bm_attendance", "return_sheet"} else []
    meeting = lambda value, suggest="": {"kind": "meeting", "value": value, "suggest": suggest}
    for twice in sorted({d for d in days if days.count(d) > 1}):
        say("fix", "Two board meetings have the same date.", find=f"{_day(twice):%d/%m/%Y}" if _day(twice) else "",
            fix=meeting(twice))
    opening = date(year_end.year - 1, 4, 1)
    for value in dict.fromkeys(days):
        day = _day(value)
        if not day or body.entity == "llp":
            continue
        if not opening <= day <= year_end:
            later = _year_later(day, opening, year_end)
            say("check", f"The board meeting on {day:%d/%m/%Y} is outside FY {data['fy_long']}."
                         + (f" Is the year mistyped? {_day(later):%d/%m/%Y} is in the year." if later else ""),
                fix=meeting(value, later))
        if day.weekday() == 6:
            say("check", f"The board meeting on {day:%d/%m/%Y} falls on a Sunday.", fix=meeting(value))
    agm = _day(body.agm_date) if filing else None
    if agm and (agm.month, agm.day) in ((1, 26), (8, 15), (10, 2)):
        say("fix", "The AGM date is a National Holiday (section 96).", find=data.get("agm_long") or "",
            fix={"kind": "field", "name": "agm_date", "type": "date", "label": "AGM date"})
    # the same point once, however many pages raise it
    return list({(f["level"], f["where"], f["text"]): f for f in found}.values())
