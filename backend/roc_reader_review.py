"""Puts the year's papers side by side: one value per detail, what is doubtful about it, and what the client record
would gain. No web or database code here.
"""
from __future__ import annotations

import base64
import difflib
import io
import re
from datetime import date, datetime
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Dict, List, Optional, Tuple

from backend import roc_aoc4_parse as aoc4
from backend import roc_reader_ai as ai_reader
from backend import roc_reader_learn as learn
from backend import roc_reader_parse as parse
from backend import roc_related
from backend.roc_reader_parse import CIN_RE, PAN_RE, SURE, TAN_RE, Found

FILE_LABELS = {"master": "Master data", "certificate": "Certificate", "audit": "Audit report",
               "financials": "Financial statements", "shareholders": "Shareholder list"}

# key, label, group, needed
FIELDS = [
    ("company_name", "Company name", "company", True), ("cin", "CIN", "company", True),
    ("pan", "PAN", "company", False), ("tan", "TAN", "company", False),
    ("date_of_incorporation", "Date of incorporation", "company", False),
    ("registered_office_address", "Registered office", "company", True), ("email", "Email", "company", False),
    ("authorized_capital", "Authorised capital", "company", False),
    ("paid_up_capital", "Paid-up capital", "company", False),
    ("auditor_name", "Auditor", "auditor", True), ("auditor_role", "Auditor is", "auditor", False),
    ("firm_name", "Firm", "auditor", False), ("frn", "Firm registration no. (FRN)", "auditor", False),
    ("membership_no", "Membership no.", "auditor", True), ("udin", "UDIN", "auditor", False),
    ("signed_on", "Report signed on", "auditor", False), ("place", "Place", "auditor", False),
    ("opinion", "Opinion", "auditor", False),
]
FAINT = "The print here is faint or covered, so the reading is not certain."
MEETINGS_SHORT = "Some board meeting dates could not be read."
MONEY_FIELDS = {"authorized_capital", "paid_up_capital"}
FIGURE_ROWS = [("revenue", "Revenue from operations"), ("other_income", "Other income"),
               ("total_income", "Total income"), ("total_expenses", "Total expenses"),
               ("exceptional", "Exceptional items"), ("prior_period", "Prior period items"),
               ("profit_before_tax", "Profit before tax"), ("current_tax", "Current tax"),
               ("deferred_tax", "Deferred tax"), ("earlier_tax", "Tax of earlier years"),
               ("profit_after_tax", "Profit after tax")]
BALANCE_ROWS = [(k, k.replace("_", " ").capitalize()) for k in parse.LIABILITIES + parse.ASSETS]
# the figures that go into the papers: a doubtful one of these is always asked about
USED_ROWS = {"share_capital", "revenue", "other_income", "total_expenses", "exceptional", "prior_period",
             "current_tax", "deferred_tax", "earlier_tax", "profit_before_tax", "profit_after_tax"}
FORMATS = {"cin": CIN_RE, "pan": PAN_RE, "tan": TAN_RE, "udin": re.compile(r"\d{8}[A-Z0-9]{10}"),
           "frn": re.compile(r"\d{6,7}[A-Z]"), "membership_no": re.compile(r"\d{6}")}


def _iso(value: Any) -> str:
    text = str(value or "").strip()[:10]
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y"):
        try:
            return datetime.strptime(text, fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    return ""


def _shown(amount: float) -> str:
    """Two decimals, or three where the accounts print three."""
    text = f"{amount:,.3f}"
    return text[:-1] if text.endswith("0") else text


def _key_text(value: Any) -> str:
    return re.sub(r"[^a-z0-9]", "", str(value or "").lower())


def _crop(raw: bytes, page: parse.Page, box) -> Optional[str]:
    """The line in question, cut out of the page, as a PNG."""
    try:
        image = parse.render_page(raw, page.number, page.turned, page.size).convert("RGB")
        from PIL import ImageDraw
        left, top, right, bottom = box
        pad = 46
        ImageDraw.Draw(image).rectangle((left - 5, top - 5, right + 5, bottom + 5), outline=(220, 38, 38), width=3)
        piece = image.crop((max(0, left - pad), max(0, top - pad),
                            min(image.width, right + pad), min(image.height, bottom + pad)))
        if piece.width > 1100:
            piece = piece.resize((1100, max(1, piece.height * 1100 // piece.width)))
        out = io.BytesIO()
        piece.save(out, "PNG")
        return base64.b64encode(out.getvalue()).decode()
    except Exception:                      # the question is still asked, only without the picture
        parse.logger.warning("roc reader: could not cut page %s", page.number, exc_info=True)
        return None


def build_review(files: Dict[str, Dict[str, Any]], master: Dict[str, Any], shareholders: List[Dict[str, Any]],
                 learned: Optional[Dict[str, Any]] = None, ai: Optional[Dict[str, Any]] = None,
                 ai_error: str = "") -> Dict[str, Any]:
    """`files`: kind -> {"raw": bytes, "pages": [Page]} for the PDFs. `master`: the MCA master data as read.
    `learned`: what earlier corrections taught (roc_reader_learn). `ai`: a second reading (roc_reader_ai.read)."""
    learned = {**learn.empty(), **(learned or {})}
    certificate = parse.parse_certificate(files["certificate"]["pages"]) if "certificate" in files else {}
    audit_pages = files.get("audit", {}).get("pages", [])
    audit = parse.parse_audit_report(audit_pages) if audit_pages else {}
    unread_udin = None
    if audit_pages:
        close = parse.read_udin_closely(files["audit"]["raw"], audit_pages, audit.get("udin"))
        if close is not None and close.value:
            audit["udin"] = close
        elif close is not None and "udin" not in audit:
            unread_udin = close
    fin_kind = "financials" if "financials" in files else "audit"
    fin_pages = files.get(fin_kind, {}).get("pages", [])
    fin = parse.parse_financials(fin_pages, learned["labels"]) if fin_pages else {"rows": {}, "totals": [], "unit": 1, "lines": [],
                                                                "unit_name": "Rupees", "columns": 1,
                                                                "has_statements": False}
    holdings = parse.parse_holdings(fin_pages) if fin_pages else []
    members = parse.parse_member_list(audit_pages or fin_pages) or parse.parse_member_list(fin_pages)
    extra = parse.parse_audit_report(fin_pages) if "financials" in files else {}
    tally: Dict[str, Any] = {}
    asked: List[Dict[str, Any]] = []
    notes_ai: List[str] = []
    if ai:
        ai_reader.add_details(audit, extra, ai)
        fin, asked = ai_reader.merge_statements(fin, ai, tally)
        ai_reader.merge_borrowings(fin, ai)
        audit["directors"] = ai_reader.merge_directors(audit.get("directors") or [], ai, notes_ai)

    def scanned(kind: str, number: int) -> bool:
        pages = files.get(kind, {}).get("pages", [])
        return 0 < number <= len(pages) and pages[number - 1].scanned

    fields: Dict[str, Dict[str, Any]] = {}
    doubts: List[Dict[str, Any]] = []
    checks: List[Dict[str, str]] = []

    def doubt(key: str, label: str, reason: str, options: List[Dict[str, Any]], found: Optional[Found] = None,
              kind: str = "", money: bool = False):
        existing = next((d for d in doubts if d["key"] == key), None)
        if existing:
            existing["reason"] += " " + reason
            seen = {str(o["value"]) for o in existing["options"]}
            existing["options"] += [o for o in options if str(o["value"]) not in seen]
            return
        item = {"key": key, "label": label, "reason": reason, "options": options, "money": money,
                "page": None, "file": "", "file_kind": kind, "crop": None}
        if found is not None and found.page and kind in files:
            item.update(page=found.page, file=FILE_LABELS[kind])
            if found.box:
                item["crop"] = _crop(files[kind]["raw"], files[kind]["pages"][found.page - 1], found.box)
        doubts.append(item)

    def offer(kind: str, source: Dict[str, Any], key: str) -> Optional[tuple]:
        got = source.get(key)
        if isinstance(got, Found):
            return (got.value, kind, got)
        return (got, kind, None) if got not in (None, "", 0) else None

    for key, label, group, needed in FIELDS:
        candidates = []
        order = [("master", master), ("certificate", certificate), ("audit", audit), ("financials", extra)]
        if key in ("pan", "tan", "date_of_incorporation"):
            order = [("certificate", certificate), ("master", master), ("audit", audit), ("financials", extra)]
        for kind, source in order:
            got = offer(kind, source, key)
            if got:
                candidates.append(got)
        if key == "authorized_capital" and not candidates and fin.get("authorised"):
            found_ = fin["authorised"]
            candidates.append((found_.value * fin["unit"], fin_kind, found_))
        if key == "paid_up_capital" and "share_capital" in fin["rows"]:
            row = fin["rows"]["share_capital"]["current"]
            # shares can be issued at any time after formation, so the balance sheet at the year end is what these papers show
            candidates.insert(0 if row.value else len(candidates), (row.value * fin["unit"], fin_kind, row))
        if not candidates:
            fields[key] = {"label": label, "group": group, "value": "", "sources": [], "sure": not needed}
            if needed and (audit_pages or group != "auditor"):
                doubt(key, label, "This could not be found in your files. Please type it.", [])
            continue
        value, kind, found = candidates[0]
        if key == "date_of_incorporation":
            value = _iso(value) or value
        sources = []
        for other, other_kind, other_found in candidates:
            name = FILE_LABELS[other_kind] + (f" p.{other_found.page}" if other_found and other_found.page else "")
            if name not in sources:
                sources.append(name)
        fields[key] = {"label": label, "group": group, "value": value, "sources": sources, "sure": True}

        money = key in MONEY_FIELDS
        again = found is not None and found.note.startswith("Also read as")
        low = found is not None and scanned(kind, found.page) and found.conf < SURE and not again
        options = [{"value": value, "why": f"as read from the {FILE_LABELS[kind].lower()}"}]
        # documents that disagree
        same = (lambda v: _iso(v)) if key == "date_of_incorporation" else _key_text
        for other, other_kind, other_found in candidates[1:]:
            different = abs(float(other) - float(value)) > 1 if money else same(other) != same(value)
            if different and key == "paid_up_capital":
                options.append({"value": other, "why": f"as read from the {FILE_LABELS[other_kind].lower()}"})
                _capital_moved(checks, other, value, FILE_LABELS[other_kind].lower())
            elif different and key in ("cin", "company_name", "date_of_incorporation", "pan", "udin", "frn"):
                options.append({"value": _iso(other) or other if key == "date_of_incorporation" else other,
                                "why": f"as read from the {FILE_LABELS[other_kind].lower()}"})
                doubt(key, label, f"The {FILE_LABELS[kind].lower()} and the {FILE_LABELS[other_kind].lower()} "
                                  "do not agree.", options, other_found or found,
                      other_kind if other_found else kind, money)
                fields[key]["sure"] = False
        if low:
            doubt(key, label, FAINT, options, found, kind, money)
            fields[key]["sure"] = False
        if again:
            others = [x.strip() for x in found.note[len("Also read as "):].split(",") if x.strip()]
            doubt(key, label, "This was read several times and the readings differ. Compare it with the picture, "
                              "character by character.",
                  options + [{"value": x, "why": "another reading"} for x in others], found, kind)
            fields[key]["sure"] = False
        if found is not None and found.note == ai_reader.AI_ONLY:
            doubt(key, label, "Only the AI reader found this. Compare it with the page.", options, found, kind)
            fields[key]["sure"] = False
        if found is not None and found.note == "From the UDIN":
            doubt(key, label, "Not printed in these files; taken from digits 3 to 8 of the UDIN. Please confirm.",
                  options, found, kind)
            fields[key]["sure"] = False
        if found is not None and found.note.startswith("Also printed as"):
            others = [x.strip() for x in found.note[len("Also printed as "):].split(",")]
            doubt(key, label, f"The document prints it in more than one way ({found.note.lower()}).",
                  options + [{"value": x, "why": "also printed in the document"} for x in others], found, kind)
            fields[key]["sure"] = False
        if key in FORMATS and not FORMATS[key].fullmatch(str(value)):
            doubt(key, label, "This is not in the usual format.", options, found, kind)
            fields[key]["sure"] = False

    remembered = learn.recall_auditor({k: str(f.get("value") or "") for k, f in fields.items()}, learned["auditors"])
    signer = str(fields.get("udin", {}).get("value") or "")[2:8]
    if signer and remembered.get("membership_no") not in (None, signer):       # another partner signed this one
        remembered = {}
    for key, value_ in remembered.items():
        if key in fields:
            fields[key].update(value=value_, sure=True, sources=fields[key]["sources"] + ["Remembered from before"])
            doubts[:] = [d for d in doubts if d["key"] != key]

    for key, label, _, _ in FIELDS if ai else []:
        theirs, field = ai["details"].get(key), fields.get(key) or {}
        ours = str(field.get("value") or "")
        if not theirs or not ours or "Remembered from before" in field.get("sources", []):
            continue
        if not ai_reader.same_detail(key, ours, theirs):
            doubt(key, label, "The AI reader reads this differently. Check the page.",
                  [{"value": field["value"], "why": "as read"}, {"value": theirs, "why": "AI reading"}],
                  audit.get(key) or extra.get(key), "audit")
            field["sure"] = False
        elif key != "udin":                        # two readers agree: a faint print needs no second look
            faint = [d for d in doubts if d["key"] == key and d["reason"] == FAINT]
            if faint:
                doubts.remove(faint[0])
                field["sure"] = True

    value = lambda k: fields.get(k, {}).get("value") or ""
    # a UDIN carries the signing member's number in digits 3 to 8
    udin, member = str(value("udin")), str(value("membership_no"))
    if len(udin) == 18 and member and udin[2:8] != member:
        found = audit.get("membership_no")
        doubt("membership_no", "Membership no.",
              f"The UDIN belongs to member {udin[2:8]}, but {member} is printed beside the signature.",
              [{"value": member, "why": "as printed"}, {"value": udin[2:8], "why": "from the UDIN"}], found, "audit")
        fields["membership_no"]["sure"] = False
    # ... and starts with the year it was made, which is the year of signing or the next (it is made within 60 days)
    signed = _iso(value("signed_on"))[:4]
    if len(udin) == 18 and signed.isdigit() and udin[:2] not in (signed[2:], f"{(int(signed) + 1) % 100:02d}"):
        doubt("udin", "UDIN", f"The UDIN starts with {udin[:2]}, but the report was signed in {signed}. Check both.",
              [{"value": udin, "why": "as read"}], audit.get("udin"), "audit")
        fields["udin"]["sure"] = False
    if unread_udin is not None and not udin:
        doubt("udin", "UDIN", "A UDIN is written on this page but could not be read. Please type it from the picture.",
              [], unread_udin, "audit")
        fields["udin"]["sure"] = False
    short = "" if udin else parse.short_udin(audit_pages)
    if short:
        checks.append({"level": "amber", "title": "The UDIN in the report is not complete.",
                       "text": f"It is printed as {short} ({len(short)} characters); a UDIN has 18. Confirm it with the auditor."})
    # an O and a 0, or an I and a 1, look the same on a scan and a UDIN has no check digit: the person looks once
    got = audit.get("udin")
    if got is not None and udin == str(got.value) and scanned("audit", got.page) and not any(d["key"] == "udin" for d in doubts):
        doubt("udin", "UDIN", "Read from a scan. Compare it with the picture once, character by character.",
              [{"value": udin, "why": "as read"}], got, "audit")
        fields["udin"]["sure"] = False
    # the CIN carries the year of incorporation
    cin, born = str(value("cin")), _iso(value("date_of_incorporation"))
    if len(cin) == 21 and born and cin[8:12] != born[:4]:
        checks.append({"level": "red", "title": "Date of incorporation and CIN disagree.",
                       "text": f"The CIN shows {cin[8:12]}; the date read is {born[8:]}/{born[5:7]}/{born[:4]}."})
    notes = " ".join(p.text for p in fin_pages)
    if fin["unit"] != 1 and re.search(r"(?:absolute|actual)\s+(?:figures?|numbers?|amounts?)\s+(?:of\s+)?(?:indian\s+)?(?:rupees|inr)",
                                      re.sub(r"\s+", " ", notes), re.I):
        checks.append({"level": "amber", "title": "The notes and the statements give different units.",
                       "text": f"The notes say the figures are in rupees, but the statements are headed {fin['unit_name']}. "
                               f"They were taken in {fin['unit_name']}. Ask the auditor to correct the note."})
    m = re.search(r"incorporated[^.]{0,120}?\bon\s+(\d{1,2}[./-]\d{1,2}[./-]\d{4})", re.sub(r"\s+", " ", notes), re.I)
    if m and len(cin) == 21 and _iso(m[1]) and _iso(m[1])[:4] != cin[8:12]:
        checks.append({"level": "red", "title": "Notes to accounts: incorporation date looks wrong.",
                       "text": f"The notes say {m[1]}, but the CIN shows {cin[8:12]}. Ask the auditor before filing."})

    # ── figures ──
    def rows_of(names) -> List[Dict[str, Any]]:
        out = []
        for key, label in names:
            row = fin["rows"].get(key)
            if not row:
                continue
            current, previous = row["current"], row.get("previous")
            only_ai = current.note == ai_reader.AI_ONLY
            unsure = only_ai or scanned(fin_kind, current.page) and current.conf < SURE
            # a dash is often scored low; when the statement adds up, the figure or the nil is confirmed
            if unsure and (key in confirmed or current.value == 0 and proved):
                unsure = False
            out.append({"key": key, "label": label, "current": current.value,
                        "previous": previous.value if previous else None, "page": current.page, "sure": not unsure})
            if unsure and key in USED_ROWS:
                doubt(f"row:{key}", label, "Only the AI reader found this line. Compare it with the page." if only_ai else FAINT,
                      [{"value": current.value, "why": "as read"}], current, fin_kind, True)
        return out

    problems = parse.check_financials(fin) if fin["has_statements"] else []
    proved = "profit_before_tax" in fin["rows"] and not any(p["key"].startswith("profit") for p in problems)
    confirmed = set()          # lines that another printed line of the statement agrees with
    wrong = {p["key"] for p in problems}
    for total, parts in (("total_income", ("revenue", "other_income")), ("profit_before_tax", ("total_expenses",)),
                         ("profit_after_tax", ("current_tax", "deferred_tax", "earlier_tax"))):
        if total in fin["rows"] and total not in wrong and fin["has_statements"]:
            confirmed.update((total, *parts))
    figures, balance = rows_of(FIGURE_ROWS), rows_of([("share_capital", "Share capital")] +
                                                     [r for r in BALANCE_ROWS if r[0] != "share_capital"])
    for p in problems:
        printed = p["printed"]
        if p["key"].startswith("total_") and p["key"] != "total_income":
            # the balance sheet's own totals feed no paper: one question to have the lines looked at is enough
            if any(d["key"] == "total:balance" for d in doubts):
                continue
            weak = ", ".join(f"{f['label'].lower()} {_shown(f['current'])}" for f in balance
                             if not f["sure"] and f["current"] is not None)
            doubt("total:balance", "Balance sheet total",
                  f"We read {_shown(printed.value)}, but the lines read above it add up to {_shown(p['added'])}, so a line "
                  "was missed or misread." + (f" Read with low certainty: {weak}." if weak else "")
                  + " Correct the line under Details read, Figures.",
                  [{"value": printed.value, "why": "the total as read"}], printed, fin_kind, True)
            continue
        key = f"row:{p['key']}" if p["key"] in fin["rows"] else f"total:{p['key']}"
        doubt(key, p["label"], f"We read {_shown(printed.value)}, but the lines above it add up to {_shown(p['added'])}.",
              [{"value": printed.value, "why": "as read"}, {"value": p["added"], "why": "total of the lines read"}],
              printed, fin_kind, True)
    labels = dict(FIGURE_ROWS + BALANCE_ROWS)
    for a in asked:                        # a figure proved by the statement's own sums is noted, not asked about
        if a["proved"] or a["key"] not in USED_ROWS:
            notes_ai.append(f"{labels[a['key']]}: we read {a['ours']:,.2f}, the AI reader {a['theirs']:,.2f}"
                            + (". Ours adds up and was kept." if a["proved"] else ". Check the page."))
        else:
            doubt(f"row:{a['key']}", labels[a["key"]], "The AI reader reads this differently. Check the page.",
                  [{"value": a["ours"], "why": "as read"}, {"value": a["theirs"], "why": "AI reading"}],
                  a["found"], fin_kind, True)
    if fin["has_statements"]:
        if not problems and fin["totals"]:
            checks.append({"level": "green", "title": "Balance sheet tallies.", "text": "Totals were re-added from the lines."})
        before = parse.check_financials(fin, "previous")
        if before:
            checks.append({"level": "amber", "title": "Last year's column does not add up.",
                           "text": "; ".join(f"{p['label']}: read {_shown(p['printed'].value)}, lines add up to {_shown(p['added'])}"
                                             for p in before)
                                   + ". Check the previous year figures in the Documents step."})
        for key, label in (("revenue", "Revenue from operations"), ("total_expenses", "Total expenses")):
            if key not in fin["rows"]:
                doubt(f"row:{key}", label, "This could not be read from the profit and loss account. Please type it "
                      "(type 0 if it is nil).", [], None, "", True)
    else:
        text = "Upload the financial statements to fill the figures."
        photographed = sum(p.scanned for p in fin_pages)
        if photographed:
            text = (f"{photographed} scanned {'page was' if photographed == 1 else 'pages were'} read and none could be made "
                    "out as a balance sheet or profit and loss account. If they are in this file, scan those pages again "
                    "flat and in good light, or type the figures.")
        checks.append({"level": "red", "title": "No balance sheet or profit and loss found.", "text": text})
    if fin["has_statements"] and not fin["rows"]:
        checks.append({"level": "red", "title": "The statements were found but no figure could be read.",
                       "text": "Scan those pages again flat and in good light, or type the figures."})
    if audit_pages and not audit.get("has_report"):
        checks.append({"level": "red", "title": "No independent auditor's report in this file.",
                       "text": "Upload the signed report as well."})
    if audit.get("caro_year") and audit["caro_year"].value == "2016":
        checks.append({"level": "amber", "title": "Old order cited.",
                       "text": "The report names CARO 2016; CARO 2020 is the current order."})
    if audit.get("opinion") and not audit["opinion"].value.startswith("Unqualified"):
        checks.append({"level": "red", "title": f"{audit['opinion'].value}.",
                       "text": "The directors' report must answer each remark."})
    if fin.get("consolidated"):
        checks.append({"level": "red", "title": "These are consolidated (group) accounts.",
                       "text": "AOC-4 and the Directors' report take the company's own figures. Upload the standalone "
                               "financial statements."})
    if any(re.match(r"unbilled\s*revenue", str(x.get("label") or ""), re.I) for x in fin.get("lines", [])):
        checks.append({"level": "amber", "title": "Unbilled revenue counted as inventories.",
                       "text": "Move it to other current assets if that is where your auditor puts it."})
    if audit.get("emphasis_of_matter") and audit["emphasis_of_matter"].value:
        checks.append({"level": "amber", "title": "Emphasis of matter.", "text": "Read it before making the directors' report."})
    if master.get("date_of_balance_sheet") and fin["has_statements"]:
        years = re.findall(r"31(?:st)?[\s./-]*(?:03|march),?[\s./-]*(20\d\d)", notes, re.I)
        balance_date = _iso(master["date_of_balance_sheet"])
        if years and balance_date and int(balance_date[:4]) < max(map(int, years)):
            checks.append({"level": "amber", "title": "Master data is older than these accounts.",
                           "text": "Its AGM and balance sheet dates are last year's. Capital and directors may have changed."})

    # ── people ──
    directors = [dict(d) for d in master.get("_directors") or [] if not d.get("date_of_cessation")]
    known = {d.get("din") for d in directors}
    listed = bool(known)
    for d in audit.get("directors") or []:
        din = d["din"].value
        if din not in known:
            directors.append({"name": d.get("name", ""), "din": din, "designation": "Director"})
            if listed:
                checks.append({"level": "amber", "title": f"DIN {din} signed the accounts.",
                               "text": "It is not among the directors in the master data."})
    holders = [{"name": h.get("name", ""), "folio": str(h.get("folio_no") or h.get("folio") or ""),
                "shares": h.get("shares_held") or h.get("shares") or 0,
                "address": h.get("address") or ""} for h in shareholders]
    holders_from = "Shareholder list"
    paid_up = float(value("paid_up_capital") or 0)
    if ai and not holders and not _whole_list(members, paid_up, _capital_slack(fin)):
        theirs = [{"name": h["name"], "shares": Found(h["shares"]), "percent": None} for h in ai["shareholders"]]
        if _whole_list(theirs, paid_up, _capital_slack(fin)) or not holdings:
            members = theirs
            if theirs and not _whole_list(theirs, paid_up, _capital_slack(fin)):
                holders = [{"name": h["name"], "folio": "", "shares": h["shares"].value} for h in theirs]
                holders_from = "AI reading of the report"
    if not holders and _whole_list(members, float(value("paid_up_capital") or 0), _capital_slack(fin)):
        holders = [{"name": h["name"], "folio": "", "shares": h["shares"].value} for h in members]
        holders_from = "Shareholder list in the report"
    if not holders:
        holders = [{"name": h["name"], "folio": "", "shares": h["shares"].value} for h in holdings]
        holders_from = "Notes to accounts (holders above 5% and promoters only)"
    total_shares = sum(float(h["shares"] or 0) for h in holders)
    paid = float(value("paid_up_capital") or 0)
    face = 10.0
    if holders and paid:
        if abs(total_shares * face - paid) <= _capital_slack(fin):
            checks.append({"level": "green", "title": "Share capital agrees with the shareholders.",
                           "text": f"{total_shares:,.0f} shares of Rs. {face:g}."})
        else:
            checks.append({"level": "amber", "title": "Shareholders do not add up to the paid-up capital.",
                           "text": f"Listed: {total_shares:,.0f} shares. Capital: Rs. {paid:,.0f} (at Rs. {face:g} a share)."})

    for d in directors:
        # the holder whose first and last names are both in what was read over the signature ("XY ASHA RAO")
        read_ = set(d["name"].upper().split())
        fuller = [h["name"] for h in holders if len(str(h.get("name") or "").split()) >= 2
                  and {h["name"].upper().split()[0], h["name"].upper().split()[-1]} <= read_ | ({h["name"].upper().split()[0]} if card_of(d["name"], [h], "name") else set())]
        if fuller and len(set(fuller)) == 1 and not listed:
            d["name"] = fuller[0]

    related = _related_rows(files, fin_kind, fin["unit"], checks, ai, notes_ai)
    for r in related:                   # a director is written as the MCA master data spells the name
        # a scan can turn one letter ("Ravl" for "Ravi"), so the whole name is compared, not word by word
        who = card_of(r["party"], directors, "name") or next((d for d in directors if roc_related.alike(r["party"], d.get("name") or "") >= 0.9), None)
        if who:
            r["party"] = who["name"]
    full = [d["name"].split() for d in directors if d.get("name")]
    for r in related:                   # a director who is named only as key managerial personnel
        words = r["party"].upper().split()
        if r["relation"] in ("KMP", "Key Managerial Personnel") and len(words) > 1 and any(
                words[0] == n[0].upper() and words[-1] == n[-1].upper() for n in full):
            r["relation"] = "Director"

    meetings, said = _board_meetings(files, "audit" if audit_pages else fin_kind, checks)
    if ai:
        signed = _iso(value("signed_on"))
        year_end = int(signed[:4]) - (signed[5:7] < "04") if signed else 0
        meetings, warned = ai_reader.merge_meetings(meetings, said, ai, year_end)
        if said and len(meetings) >= said:
            checks[:] = [c for c in checks if c["title"] != MEETINGS_SHORT]
        if warned:
            notes_ai.append(warned)
        checks.insert(0, _ai_note(tally, notes_ai))
    elif ai_error:
        checks.insert(0, {"level": "amber", "title": "The AI reading did not run.",
                          "text": f"{ai_error} The usual reading is shown."})
    return {"report_meetings": meetings,
            "fields": fields, "doubts": doubts, "checks": checks, "directors": directors, "shareholders": holders,
            "shareholders_from": holders_from, "figures": figures, "balance": balance, "lines": fin.get("lines", []),
            "related": related,
            "borrowings": [{"key": key, "secured": state, "lender": lender, "current": f.value}
                           for key, parts in (fin.get("borrowings") or {}).items() for (state, lender), f in parts.items()],
            "unit": fin["unit"], "unit_name": fin["unit_name"], "paise": fin.get("paise", 0), "face_value": face,
            # what the AOC-4 drafts quote: the report's own words and the lines only that form asks for
            "report": aoc4.report_sections(audit_pages or fin_pages),
            "caro_applies": audit["caro_applies"].value if audit.get("caro_applies") else None,
            # from the statements onwards: the audit report before them also says "audit", "rent" and "interest"
            "accounts": aoc4.account_lines(_from_statements(fin_pages), fin.get("columns", 2), fin.get("paise", 0))}


def _ai_note(tally: Dict[str, Any], notes: List[str]) -> Dict[str, str]:
    """What the second reading did, in one line."""
    if tally.get("unit_differs"):
        return {"level": "red", "title": "The two readings differ on the unit of the figures.",
                "text": "Check the heading of the balance sheet (rupees, hundreds, thousands or lakhs) before going on."}
    said = []
    if tally.get("agreed"):
        said.append(f"{tally['agreed']} figures agree.")
    if tally.get("taken"):
        how = ", and these add up" if tally.get("sound") else ": compare them with the page"
        said.append(f"{tally['taken']} figures were taken from the AI reading{how}.")
    return {"level": "amber" if notes or (tally.get("taken") and not tally.get("sound")) else "green",
            "title": "Read a second time by AI.", "text": " ".join(said + notes[:6]) or "Nothing was changed."}


def _capital_slack(fin: Dict[str, Any]) -> float:
    """Accounts in hundreds or thousands print the capital rounded, so the shares agree to within that rounding."""
    return max(1.0, fin.get("unit", 1) / 10 ** (fin.get("paise") or 0) / 2)


def _board_meetings(files: Dict[str, Dict[str, Any]], kind: str,
                    checks: List[Dict[str, str]]) -> Tuple[List[str], int]:
    """The board meeting dates of the directors' report, and a word when some of them could not be made out."""
    raw, pages = files.get(kind, {}).get("raw"), files.get(kind, {}).get("pages", [])

    def reread(page: parse.Page) -> List[str]:
        if not raw or not page.scanned:
            return []
        try:
            return [x["text"] for x in roc_related.ocr_backup.read([roc_related._level(raw, page)])[0]]
        except Exception:                                    # the first reading stands
            return []

    got = parse.parse_board_meetings(pages, reread)
    if got["dates"] and len(got["dates"]) < got["said"]:
        checks.append({"level": "amber", "title": MEETINGS_SHORT,
                       "text": f"The report says {got['said']} meetings; {len(got['dates'])} dates were read "
                               f"({', '.join('/'.join(reversed(d.split('-'))) for d in got['dates'])}). Add the others by hand."})
    return got["dates"], got["said"]


def _whole_list(members: List[Dict[str, Any]], paid: float, slack: float = 1.0) -> bool:
    """A list of members is taken only when it proves itself complete: its shares make up the paid-up capital, or
    every row's percentage agrees with its shares and the percentages make up the whole."""
    total = sum(m["shares"].value for m in members)
    if not total:
        return False
    if paid and any(abs(total * face - paid) <= slack for face in (1, 2, 5, 10, 100, 1000)):
        return True
    return all(m["percent"] is not None and abs(m["shares"].value * 100 / total - m["percent"]) <= 0.02 for m in members) \
        and abs(sum(m["percent"] for m in members) - 100) <= 0.5


def _from_statements(pages: List[parse.Page]) -> List[parse.Page]:
    found = parse.statement_pages(pages)
    first = min((p.number for p in found["bs"] + found["pl"]), default=1)
    return [p for p in pages if p.number >= first]


def _capital_moved(checks: List[Dict[str, str]], before: Any, at_year_end: Any, source: str) -> None:
    """The paid-up capital the balance sheet shows differs from the one on record."""
    was, now = float(before or 0), float(at_year_end or 0)
    if not was or not now or any(c["title"].startswith("Paid-up capital") for c in checks):
        return
    said = f"Rs. {was:,.0f} in the {source}, Rs. {now:,.0f} in the balance sheet."
    if now > was:
        checks.append({"level": "green", "title": "Paid-up capital went up.",
                       "text": f"{said} The balance sheet figure is used. Shares issued after formation need Form PAS-3; check it is filed."})
    else:
        checks.append({"level": "amber", "title": "Paid-up capital is lower in the balance sheet.",
                       "text": f"{said} The balance sheet figure is used: check it, or whether shares were issued after the year end."})


def _related_rows(files: Dict[str, Any], fin_kind: str, unit: int, checks: List[Dict[str, str]],
                  ai: Optional[Dict[str, Any]] = None, notes: Optional[List[str]] = None) -> List[Dict[str, Any]]:
    """The transactions of the related party note, from whichever file holds it, and what a person should look at."""
    rows: List[Dict[str, Any]] = []
    printed, noted = 0, False
    for kind in dict.fromkeys((fin_kind, "financials", "audit")):
        pages = files.get(kind, {}).get("pages", [])
        if not pages:
            continue
        noted = noted or any(re.search(r"related\s+part(?:y|ies)\s+(?:transaction|disclosure)", p.text, re.I) for p in pages)
        table = roc_related.read(files[kind].get("raw"), pages)
        printed = table["printed"]
        rows = table["rows"] or parse.parse_related_parties(pages)
        if rows:
            for row in rows:
                said = parse.unit_said(next((p.text for p in pages if p.number == row.get("page")), ""))
                row["unit"] = table["unit"] or said or unit
            break
    if ai:
        rows = ai_reader.merge_related(rows, ai, unit, notes if notes is not None else [])
    for row in rows:
        row["why"] = roc_related.outside_188(row["nature"], row["relation"])
        row["sure"] = row.get("sure", True) and row.get("conf", 100) >= parse.SURE
    if rows:
        wanted = sum(not r["why"] for r in rows)
        doubtful = [f"{r['party']} ({r['nature']})" for r in rows if not r["sure"]]
        short = printed > len(rows)
        text = f"{wanted} may go into Form AOC-2; {len(rows) - wanted} are loans, shares or the like, which section 188 does not cover."
        if doubtful:
            text += f" Check the amount against the page for: {', '.join(doubtful[:6])}."
        if short:
            text += f" The table numbers {printed} rows: compare with the page and add any that is missing."
        checks.append({"level": "amber" if doubtful or short else "green",
                       "title": f"Related party note: {len(rows)} transaction{'s' if len(rows) != 1 else ''} read.", "text": text})
    elif noted:
        checks.append({"level": "amber", "title": "No related party transaction could be read.",
                       "text": "The accounts have a related party note. Compare it, and add the transactions under Related parties (AOC-2)."})
    return rows


# ── the KYC cards ─────────────────────────────────────────────────────────────

def _closeness(a: str, b: str) -> float:
    """How alike two names are, 0 when they are not the same person: every word of the shorter name must be in the
    longer one, allowing a slip of spelling ("Samplehsana" for "Sampleshana")."""
    x, y = sorted((re.findall(r"[a-z]{2,}", str(n).lower()) for n in (a, b)), key=len)
    if len(x) < 2:
        return 0.0
    best = [max((difflib.SequenceMatcher(None, w, v).ratio() for v in y), default=0.0) for w in x]
    return sum(best) / len(best) if min(best) >= 0.85 else 0.0


def same_person(a: str, b: str) -> bool:
    """"Asha Sample" and "SAMPLE ASHA RAVI" are the same person."""
    return _closeness(a, b) > 0


def card_of(name: str, people: List[Dict[str, Any]], key: str = "director") -> Optional[Dict[str, Any]]:
    """Whoever on this list is closest to the name, or nobody."""
    score, found = max(((_closeness(name, p.get(key) or ""), p) for p in people), key=lambda x: x[0], default=(0.0, None))
    return found if score else None


def address_of(name: str, people: List[Dict[str, Any]], key: str = "name") -> str:
    """The home address of that person."""
    found = card_of(name, [p for p in people if p.get("address")], key)
    return found["address"] if found else ""


def card_names(directors: List[str], holders: List[str]) -> List[str]:
    """Whose cards may be among the KYC files: the directors, then the shareholders who are not directors."""
    names: List[str] = []
    for name in [*directors, *holders]:
        if name and not any(name.lower() == n.lower() or same_person(name, n) for n in names):
            names.append(name)
    return names


def add_cards(result: Dict[str, Any], cards: Dict[str, Any], learned: Optional[Dict[str, Any]] = None) -> None:
    """The KYC reading joins the review: known misreadings put right, and a shareholder who is also a director gets
    the home address for the list of shareholders."""
    words = (learned or {}).get("words") or {}
    for person in cards.get("people", []):
        person["address"] = learn.mend_words(person["address"], words)
        person["address_read"] = person["address"]
    result["kyc"] = cards
    for holder in result["shareholders"]:
        if not holder.get("address"):
            holder["address"] = address_of(holder["name"], cards.get("people", []), "director")


# ── the client record ─────────────────────────────────────────────────────────

CLIENT_FIELDS = [  # review key, client key, label
    ("company_name", "company_name", "Company name"), ("cin", "cin", "CIN"), ("pan", "pan", "PAN"),
    ("tan", "tan_number", "TAN"), ("date_of_incorporation", "date_of_incorporation", "Date of incorporation"),
    ("registered_office_address", "address", "Registered office"), ("email", "email", "Email"),
]


def directory_changes(client: Dict[str, Any], values: Dict[str, Any], directors: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """What the client record would gain. action: add (it is blank), ask (it differs), keep (the person's own email
    stays), same, flag (a saved director who is not in the master data)."""
    out = []
    for key, client_key, label in CLIENT_FIELDS:
        new = values.get(key)
        if new in (None, ""):
            continue
        now = client.get(client_key) or ""
        if key == "date_of_incorporation":
            now, new = _iso(now) or str(now), _iso(new) or str(new)
        if not now:
            action = "add"
        elif _key_text(now) == _key_text(new):
            action = "same"
        else:
            action = "keep" if key == "email" else "ask"
        out.append({"key": key, "label": label, "now": str(now), "new": str(new), "action": action})

    saved = [p for p in client.get("contact_persons") or [] if p]
    din = lambda p: str(p.get("din") or "").strip().lstrip("0")
    name = lambda p: re.sub(r"[^a-z]", "", str(p.get("name") or "").lower())
    for d in directors:
        if not d.get("name"):
            continue
        match = next((p for p in saved if din(p) and din(p) == din(d)), None) or next(
            (p for p in saved if name(p) == name(d) and not (din(p) and din(d))), None)
        action = "add" if match is None or not din(match) else "same"
        out.append({"key": f"director:{d.get('din')}", "label": f"Director: {d['name'].title()}",
                    "now": "" if match is None else (f"DIN {match.get('din')}" if din(match) else "Saved, without DIN"),
                    "new": f"DIN {d.get('din')}", "action": action})
    listed = {din(d) for d in directors if din(d)}
    for p in saved:
        if din(p) and listed and din(p) not in listed and "director" in str(p.get("designation") or "").lower():
            out.append({"key": f"flag:{p.get('din')}", "label": f"Director: {str(p.get('name') or '').title()}",
                        "now": "Saved as director", "new": "Not in the master data", "action": "flag"})
    return out


def figure_inputs(review: Dict[str, Any], values: Dict[str, Any]) -> Dict[str, str]:
    """The directors' report works in rupees; the statements may be in hundreds or thousands."""
    out = {}
    rows = {r["key"]: r["current"] for r in review["figures"]}
    for key in ("revenue", "other_income", "total_expenses", "prior_period", "exceptional", "current_tax", "deferred_tax",
                "earlier_tax"):
        amount = values.get(f"row:{key}", rows.get(key))
        if amount not in (None, ""):
            number = to_number(amount)
            if number is not None:
                out[key] = in_rupees(number, review["unit"])
    return out


def previous_inputs(review: Dict[str, Any]) -> Dict[str, str]:
    """Last year's column of the same figures, in whole rupees."""
    last = {**review, "figures": [{**r, "current": r.get("previous")} for r in review["figures"]]}
    return figure_inputs(last, {})


def account_inputs(review: Dict[str, Any]) -> Dict[str, List[str]]:
    """The extra lines of the accounts as whole rupees, [this year, previous year]; earnings per share stay as printed."""
    out: Dict[str, List[str]] = {}
    for key, row in (review.get("accounts") or {}).items():
        if key in aoc4.PER_SHARE:
            pair = ["" if row.get(y) is None else f"{row[y]:.2f}" for y in ("current", "previous")]
        else:
            pair = [in_rupees(row.get(y), review["unit"]) for y in ("current", "previous")]
        out[key] = pair + ([] if row.get("sure", True) else ["?"])          # "?": read from a faint scan
    return out


UNIT_NAMES = {"Rupees": 1, "Hundreds": 100, "Thousands": 1_000, "Lakhs": 100_000, "Millions": 1_000_000,
              "Crores": 10_000_000}


def in_rupees(amount: Any, unit: int) -> str:
    """A figure of the statements as whole rupees: 1.1 in lakhs is 110000."""
    number = to_number(amount) if amount not in (None, "") else None
    if number is None:
        return ""
    return str(int((Decimal(str(number)) * unit).quantize(Decimal(1), rounding=ROUND_HALF_UP)))


def with_unit(review: Dict[str, Any], name: str) -> Dict[str, Any]:
    """The reading with the unit a person chose, where the one read from the page was wrong."""
    unit = UNIT_NAMES.get(str(name).strip())
    if unit is None or unit == review["unit"]:
        return review
    return {**review, "unit": unit, "unit_name": str(name).strip()}


def to_number(text: Any) -> Optional[float]:
    """A figure as a person types it: commas, Rs. or ₹, brackets for a loss, a dash for nil. None if it is not one."""
    s = re.sub(r"(?i)rs\.?|inr|₹|/-|,|\s", "", str(text))
    if s in ("-", "–", "—") or s.lower() == "nil":
        return 0.0
    if re.fullmatch(r"\(\d+(\.\d+)?\)", s):
        s = "-" + s[1:-1]
    return float(s) if re.fullmatch(r"-?(\d+(\.\d*)?|\.\d+)", s) else None


def bad_figures(review: Dict[str, Any], values: Dict[str, Any]) -> List[str]:
    """Names of the figure boxes that hold something other than a number."""
    labels = {r["key"]: r["label"] for r in review["figures"] + review.get("balance", [])}
    labels.update({d["key"][4:]: d["label"] for d in review.get("doubts", []) if d["key"].startswith("row:")})
    return [labels.get(k[4:], k[4:]) for k, v in values.items()
            if k.startswith("row:") and str(v).strip() and to_number(v) is None]


def today_iso() -> str:
    return date.today().isoformat()
