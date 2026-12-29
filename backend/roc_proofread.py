"""Proofreading of the annual compliance papers, run when they are printed or downloaded.

A "fix" finding stops the download, so it is raised only for something plainly wrong that the person can
correct, in the details or on the page itself. Anything that may be right is a "check", which they can pass.
Fixed rules only, run on this server: nothing is sent to an outside service. It reads both the details
and the pages as they stand (a page may have been edited by hand). It does not check grammar or the law.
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


def proofread(body, data: Dict[str, Any], pages: List[Dict[str, str]]) -> List[Dict[str, str]]:
    """`data` is what the papers are written from; `pages` are the pages about to leave."""
    found: List[Dict[str, str]] = []

    def say(level: str, text: str, where: str = ""):
        found.append({"level": level, "where": where, "text": text})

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
        blanks = len(BLANK_RE.findall(text))
        if blanks:
            # a data sheet is a working paper; some of its lines are filled on the MCA portal itself
            # a data sheet or an e-form draft has boxes that are filled by hand or on the MCA portal
            working = kind.endswith("_sheet") or kind in E_FORMS
            need = "" if working or not data.get("missing") else f" Still needed: {'; '.join(data['missing'])}."
            say("check" if working else "fix",
                f"{blanks} blank{'s' if blanks > 1 else ''} still to be filled, marked red on the page.{need}", where)
        reds = page.get("html", "").count(forms.RED_MARK) if kind in E_FORMS else 0
        if reds > 2:                     # two are the heading's own: the word DRAFT and the word "red"
            say("check", "Some answers are in red: worked out, assumed or faintly read. Check each before filing.", where)
        if name and name not in flat:
            say("fix", f"The company name is not written as “{name}” anywhere on this page.", where)
        other = sorted(set(CIN_RE.findall(flat)) - {cin}) if cin and kind not in ("mbp1", "interest_list", "aoc2_form", "llp_form11") else []
        if other:
            say("fix", f"Another company's CIN is on this page: {', '.join(other)}.", where)
        wrong = sorted(set(DIN_RE.findall(flat)) - directors)
        if wrong and directors:
            say("fix", f"DIN {', '.join(wrong)} does not belong to any director listed.", where)
        for d, m, y in DATE_RE.findall(text):
            try:
                date(int(y), int(m), int(d))
            except ValueError:
                say("fix", f"{d}/{m}/{y} is not a real date.", where)
        double = DOUBLE_RE.search(text)
        if double:
            say("check", f"A word is repeated: “{double[0]}”.", where)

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
                   "(Related parties on the right).", "Form AOC-2")

    if cin and len(cin) == 21 and not CIN_RE.fullmatch(cin):
        say("fix", f"The CIN {cin} is not in the usual pattern.")
    elif cin and len(cin) != 21 and body.entity == "pvt":
        say("fix", f"A CIN has 21 characters; {cin} has {len(cin)}.")
    if body.email and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", body.email.strip()):
        say("fix", f"The email address {body.email.strip()} does not look complete.")
    dins = [p["din"] for p in data["people"] if p["din"]]
    for din in sorted(set(dins)):
        if not re.fullmatch(r"\d{8}", din):
            say("fix", f"A DIN has 8 digits; check {din}.")
        if dins.count(din) > 1:
            say("fix", f"DIN {din} is given to two directors.")
    if filing and body.signer1 == body.signer2 and body.signer1 >= 0 and len(data["people"]) > 1:
        say("fix", "The same person is chosen to sign twice.")

    member = data["auditor"]["mem_no"]
    if member and not re.fullmatch(r"\d{6}", member):
        say("check", f"An ICAI membership number has 6 digits; check {member}.")
    udin = str(data["details"].get("udin") or "").replace(" ", "")
    if udin and (len(udin) != 18 or (member and udin[2:8] != member)):
        said = f"it has {len(udin)} characters, not 18" if len(udin) != 18 else f"it carries {udin[2:8]}, not {member}"
        say("check", f"The UDIN does not agree with the auditor's membership number: {said}. Check it against the audit report.")
    signed_in = _day(data["details"].get("signed_on"))
    if len(udin) == 18 and signed_in and udin[:2] not in (f"{signed_in.year % 100:02d}", f"{(signed_in.year + 1) % 100:02d}"):
        say("check", f"The UDIN starts with {udin[:2]}, but the audit report was signed in {signed_in.year}. Check both.")

    year_end = date(int(data["fy_long"][-4:]), 3, 31)
    signed, report, audit = _day(body.report_date), "directors_report" in kinds, _day(data["details"].get("signed_on"))
    if filing and signed and signed <= year_end:
        say("fix", "The signing date is before the financial year had ended.")
    if report and signed and audit and signed < audit:
        say("fix", "The directors' report is dated before the audit report was signed.")

    # what the fixed wording says, against what the details show. Rewording the sentence on the page clears it.
    if report:
        where = "Directors' report"
        # the profit or loss worked out from the figures must be the one the audited accounts print
        printed = next((_number(row[1]) for row in data["statements"]
                        if len(row) > 1 and row[0].lower() == "profit after tax"), None)
        worked = _number(data["fin"].get("pat_abs"))
        if printed is not None and worked is not None:
            worked = -worked if data["is_loss"] else worked
            if abs(worked - printed) > (_number(data["details"].get("tolerance")) or 2):
                said = lambda n: f"a {'loss' if n < 0 else 'profit'} of Rs. {abs(n):,.0f}"
                say("fix", f"The report works out {said(worked)}, but the audited accounts show {said(printed)}. "
                           "Check expenses and every tax line under Figures.", where)
        last = next((_number(row[2]) for row in data["statements"]
                     if len(row) > 2 and row[0].lower() == "profit after tax"), None)
        before = data.get("prev") or {}
        worked_last = _number(before.get("pat_abs"))
        if last is not None and worked_last is not None:
            worked_last = -worked_last if before.get("is_loss") else worked_last
            if abs(worked_last - last) > (_number(data["details"].get("tolerance")) or 2):
                say("fix", f"Previous year: the report works out Rs. {worked_last:,.0f}, but the accounts show Rs. {last:,.0f}. "
                           "Check the previous year's figures on the right.", where)
        if body.related and not any(r.include for r in body.related):
            say("check", "The accounts list related party transactions, but none is included in Form AOC-2.", where)
        start = date(year_end.year - 1, 4, 1)
        born = _day(data["details"].get("date_of_incorporation"))          # first directors did not "change" the Board
        joined = [p["name"] for p in data["people"]
                  if start <= (_day(p["appointed"]) or date.min) <= year_end and _day(p["appointed"]) != born]
        if joined and SAYS_NO_CHANGE_IN_BOARD in report_text:
            say("fix", f"{', '.join(joined)} joined during the year, but the report says the Board did not change. "
                       "Reword that sentence with Edit.", where)
        opinion = str(data["details"].get("opinion") or "")
        if opinion and not re.search(r"unqualified|unmodified|clean", opinion, re.I) and SAYS_NO_QUALIFICATION in report_text:
            say("fix", f"The audit opinion reads “{opinion}”, but the report says there is no qualification.", where)
        for row in data["statements"]:
            if row and "share capital" in row[0].lower() and len(row) > 2 and SAYS_NO_CHANGE_IN_CAPITAL in report_text:
                now, before = _number(row[1]), _number(row[2])
                if now is not None and before is not None and now != before:
                    say("fix", "Share capital differs from last year, but the report says it did not change.", where)
        posh = [_number(x) for x in data["posh"]]
        if None in posh:
            say("fix", "Give a number for each sexual harassment complaint count.", where)
        elif any(posh) and SAYS_NO_COMPLAINTS in report_text:
            say("fix", "Complaints are counted, but the report also says none were filed. Reword that sentence with Edit.", where)

    # the capital at the year end, as the accounts show it: shares issued after formation may not be in the master data
    printed = next((_number(row[1]) for row in data["statements"] if len(row) > 1 and row[0].lower() == "share capital"), None)
    paid, face = printed or _number(data["details"].get("paid_up_capital")), _number(body.face_value)
    shares = sum(m["_n"] for m in data["members"])
    if kinds & {"list_shareholders", "return_sheet"} and paid and face and shares and abs(shares * face - paid) > 0.5:
        say("check", f"Shareholders hold Rs. {shares * face:,.0f}, but the paid-up capital is Rs. {paid:,.0f}.")
    names = [m["name"] for m in data["members"]]
    for twice in sorted({n for n in names if names.count(n) > 1}):
        say("check", f"{twice} is listed twice among the shareholders.")
    days = [d for d in body.meeting_dates if d] if kinds & {"directors_report", "bm_attendance", "return_sheet"} else []
    if len(days) != len(set(days)):
        say("fix", "Two board meetings have the same date.")
    for meeting in sorted({x for x in (_day(d) for d in days) if x and x.weekday() == 6}):
        say("check", f"The board meeting on {meeting:%d/%m/%Y} falls on a Sunday.")
    agm = _day(body.agm_date) if filing else None
    if agm and (agm.month, agm.day) in ((1, 26), (8, 15), (10, 2)):
        say("fix", "The AGM date is a National Holiday (section 96).")
    # the same point once, however many pages raise it
    return list({(f["level"], f["where"], f["text"]): f for f in found}.values())
