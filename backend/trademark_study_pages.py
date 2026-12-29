"""The wording and layout of the trademark search report, as pages for the Word editor.

One page set: a summary, then one document per name. Only tags the editor and the Word / PDF maker understand are
used, with inline styles; tables marked data-shade keep their fills and line colour in the downloads.
"""
from __future__ import annotations

import re
from datetime import date, datetime
from html import escape
from typing import Any, Dict, List, Optional

from backend.class_finder import CLASS_DEFS
from backend.report_engine import _norm, status_kind
from backend.trademark_study import KINDS, TYPE_LABEL, verdict_of

# band: how the name's heading is drawn — a solid block, ruled lines, or a light tint
THEMES: Dict[str, Dict[str, str]] = {
    "classic": {"label": "Classic Navy", "main": "#0D3B66", "accent": "#B4851C", "head": "#E8EEF6", "line": "#9AA7B5", "band": "solid", "font": "Calibri"},
    "executive": {"label": "Executive Gold", "main": "#1F1F1F", "accent": "#A67C1F", "head": "#F4EEDF", "line": "#C7B58A", "band": "rules", "font": "Caladea"},
    "modern": {"label": "Modern Teal", "main": "#0F766E", "accent": "#0F766E", "head": "#E3F2F0", "line": "#B9D8D4", "band": "tint", "font": "Calibri"},
    "plain": {"label": "Plain Print", "main": "#000000", "accent": "#000000", "head": "#EDEDED", "line": "#555555", "band": "rules", "font": "Calibri"},
}
TONES = {"high": ("#FEE2E2", "#B91C1C"), "medium": ("#FEF3C7", "#92400E"), "low": ("#DCFCE7", "#166534"), "unchecked": ("#E5E7EB", "#374151")}
GREYS = {"high": ("#BFBFBF", "#000000"), "medium": ("#D9D9D9", "#000000"), "low": ("#F2F2F2", "#000000"), "unchecked": ("#FFFFFF", "#000000")}
VERDICT = {"high": "High risk", "medium": "Proceed with care", "low": "Low risk", "unchecked": "Not checked"}
RISK_KEY = {"High": "high", "Medium": "medium", "Low": "low"}
CONFLICTS_SHOWN = 12
EVERY_MARK = 150
_GOODS_STOP = {"and", "the", "for", "with", "of", "in", "on", "to", "services", "service", "goods", "products", "product", "items", "other",
               "all", "kinds", "trading", "manufacturing", "business", "related"}


def theme_of(name: str) -> Dict[str, str]:
    return THEMES.get(name) or THEMES["classic"]


def _t(value: Any) -> str:
    return escape(" ".join(str(value or "").split()), quote=True)


def nice_date(value: Any) -> str:
    """01-04-2019, 2019-04-01 and 01/04/2019 as "1 April 2019"; anything else as it was typed."""
    found = as_date(value)
    return f"{found.day} {found.strftime('%B %Y')}" if found else " ".join(str(value or "").split())


def as_date(value: Any) -> Optional[date]:
    text = " ".join(str(value or "").replace(",", " ").split())
    if not text:
        return None
    for shape in ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%d.%m.%Y", "%d %B %Y", "%d %b %Y", "%d-%b-%Y", "%B %d %Y", "%b %d %Y"):
        try:
            return datetime.strptime(text[:10] if shape == "%Y-%m-%d" else text, shape).date()
        except ValueError:
            continue
    return None


class Sheet:
    """Builds one page's HTML in the colours of the chosen theme."""

    def __init__(self, theme: str):
        self.key = theme if theme in THEMES else "classic"
        self.th = THEMES[self.key]
        self.parts: List[str] = []

    def tone(self, verdict: str):
        return (GREYS if self.key == "plain" else TONES)[verdict]

    def html(self) -> str:
        return "".join(self.parts)

    @staticmethod
    def line(text: str, size: float = 0, bold: bool = False, color: str = "", align: str = "", before: float = 0, after: float = 4,
             bg: str = "", italic: bool = False, keep: bool = False) -> str:
        css = [f"margin-top:{before}pt", f"margin-bottom:{after}pt"]
        if size:
            css.append(f"font-size:{size}pt")
        if bold:
            css.append("font-weight:bold")
        if italic:
            css.append("font-style:italic")
        if color:
            css.append(f"color:{color}")
        if align:
            css.append(f"text-align:{align}")
        if bg:
            css.append(f"background-color:{bg}")
        if keep:
            css.append("page-break-after:avoid")
        return f'<p style="{";".join(css)}">{text or "<br>"}</p>'

    def add(self, text: str, **style: Any) -> None:
        self.parts.append(self.line(text, **style))

    def heading(self, text: str) -> None:
        self.add(_t(text), size=13, bold=True, color=self.th["main"], before=9, after=5, keep=True)

    def sub(self, text: str) -> None:
        self.add(_t(text), size=11, bold=True, color=self.th["accent"], before=6, after=2, keep=True)

    def bullets(self, items: List[str]) -> None:
        self.parts.append('<ul style="margin-bottom:4pt">' + "".join(f"<li>{_t(x)}</li>" for x in items) + "</ul>")

    def cell(self, inner: str, width: Optional[float] = None, fill: str = "", border: str = "", span: int = 1) -> str:
        css = [f"border:1px solid {border or self.th['line']}", "padding:3px 6px", "vertical-align:top"]
        if width:
            css.append(f"width:{width}%")
        if fill:
            css.append(f"background-color:{fill}")
        more = f' colspan="{span}"' if span > 1 else ""
        return f'<td{more} style="{";".join(css)}">{inner}</td>'

    def table(self, rows: List[List[str]], widths: List[float], head: Optional[List[str]] = None, labels: bool = False, size: float = 9.5) -> None:
        """rows hold ready HTML (use line() / _t()). `labels` shades the first column."""
        out = [f'<table data-shade="1" style="border-collapse:collapse;width:100%;margin-bottom:6pt;border:1px solid {self.th["line"]}">']
        if head:
            out.append("<thead><tr>" + "".join(
                self.cell(self.line(_t(h), size=size, bold=True, color=self.th["main"], after=0), widths[i], self.th["head"])
                for i, h in enumerate(head)) + "</tr></thead>")
        out.append("<tbody>")
        for n, row in enumerate(rows):
            cells = []
            for i, inner in enumerate(row):
                if not inner.startswith("<"):
                    inner = self.line(inner, size=size, after=0, bold=labels and i == 0)
                fill = self.th["head"] if labels and i == 0 else ""
                cells.append(self.cell(inner, widths[i] if n == 0 and not head else None, fill))
            out.append("<tr>" + "".join(cells) + "</tr>")
        out.append("</tbody></table>")
        self.parts.append("".join(out))

    def chip(self, verdict: str, size: float = 9.5) -> str:
        fill, ink = self.tone(verdict)
        return self.line(_t(VERDICT[verdict]), size=size, bold=True, color=ink, bg=fill, after=0, align="center")

    def band(self, small: str, name: str, under: str) -> None:
        th = self.th
        if th["band"] == "solid":
            fill, ink, soft = th["main"], "#FFFFFF", "#DCE6F2"
        elif th["band"] == "tint":
            fill, ink, soft = th["head"], th["main"], "#374151"
        else:
            fill, ink, soft = "", th["main"], "#374151"
        inner = (self.line(_t(small), size=8.5, bold=True, color=soft, after=1) + self.line(_t(name), size=19, bold=True, color=ink, after=1)
                 + self.line(_t(under), size=9.5, color=soft, after=1))
        edge = th["accent"] if th["band"] == "rules" else (fill or th["line"])
        self.parts.append(f'<table data-shade="1" style="border-collapse:collapse;width:100%;margin-bottom:5pt;border:1px solid {edge}">'
                          f"<tbody><tr>{self.cell(inner, 100, fill, edge)}</tr></tbody></table>")


def _class_list(classes: List[int]) -> str:
    return ", ".join(str(c) for c in classes) if classes else "all classes"


def _classes_text(classes: List[int]) -> str:
    return f"Class{'es' if len(classes) != 1 else ''} {_class_list(classes)}" if classes else "All classes"


def _why(mark: Dict[str, Any]) -> str:
    kind, inside = mark["type"], mark["in_class"]
    text = {"exact": "Identical name", "joined": "The same name, only written differently", "sound": "Would be said the same way",
            "spelling": "Only a letter or two differ", "containing": "Carries the name within a longer mark",
            "similar": "Looks close to the name", "weak": "Marked as relevant by the preparer"}[kind]
    if not inside:
        text += ", in another class; an objection is possible if the goods are related"
    elif mark["risk"] != "Low":
        text += ", in a class you want"
    if mark["live"] == "unknown":
        text += " (status could not be read, so treat it as live)"
    elif mark["live"] == "dead":
        text += " (the record is no longer live)"
    return text + "."


def _goods_clash(name: str, goods: str) -> List[str]:
    words = {w for w in re.findall(r"[a-z]{4,}", (goods or "").lower()) if w not in _GOODS_STOP}
    flat = _norm(name)
    return sorted(w for w in words if w in flat or (w.endswith("s") and len(w) > 4 and w[:-1] in flat))


def _opinion(study: Dict[str, Any]) -> str:
    name, verdict = study["name"], study["verdict"]
    if verdict == "high":
        return f"We advise against filing {name} as it stands. A mark that stands in its way was found."
    if verdict == "medium":
        if not study["conflicts"]:
            return f"We found no mark against {name} in what could be read, but the search is not complete."
        return f"{name} can be considered for filing, but not before the marks noted below have been looked at."
    if verdict == "low":
        return f"We found no mark that we consider an obstacle to filing {name} in the classes searched."
    return f"The search for {name} could not be completed, so we give no opinion on it."


def _incomplete_note(study: Dict[str, Any]) -> str:
    if study["nothing_read"]:
        return "The records could not be read. Run the search again before any decision."
    bits = []
    if study.get("search_failed"):
        bits.append("some result pages for the name itself could not be read")
    if study["unread"]:
        bits.append("these other forms could not be searched: " + ", ".join(study["unread"]))
    if study["truncated"]:
        bits.append("the source lists only its top matches, so there are more marks than were read")
    return f"Treat this as provisional: {'; '.join(bits)}." if bits else ""


def _advice(study: Dict[str, Any], who: Dict[str, str]) -> List[str]:
    verdict, classes = study["verdict"], _classes_text(study["classes"])
    if verdict == "high":
        out = ["Choose a different name, preferably a coined word that is not close to the marks below.",
               "Hold back spending on packaging and publicity under this name until this is settled."]
        if not who.get("used_since"):
            out.insert(1, "If you already use this name, send us dated proof of the first use (bills, advertisements) before deciding.")
    elif verdict == "medium":
        out = ["Let us review the marks below before anything is filed.",
               "Describe the goods or services narrowly, keeping clear of those of the marks noted.",
               "Consider filing with a distinctive logo as well as the plain word."]
    elif verdict == "low":
        out = [f"File the word mark (Form TM-A) in {classes} without delay.", "File the logo separately if you use one.",
               "Keep dated proof of use from the first day."]
    else:
        out = ["Run the search again. No decision should be taken on this name yet."]
    if who.get("used_since") and verdict != "unchecked":
        out.append(f"Keep your proof of use since {nice_date(who['used_since'])} ready; it supports your claim.")
    return out


def _by_class(study: Dict[str, Any], cls: int) -> List[Dict[str, Any]]:
    return [m for m in study["used"] if m.get("class") == cls]


def _class_verdict(study: Dict[str, Any], cls: int) -> str:
    return verdict_of(_by_class(study, cls), study["incomplete"], study["nothing_read"])


def _legal(sheet: Sheet, study: Dict[str, Any], who: Dict[str, str]) -> None:
    name, conflicts = study["name"], study["conflicts"]
    sheet.sub("Distinctiveness (section 9)")
    clash = _goods_clash(name, who.get("goods", ""))
    sheet.add("Under section 9 of the Trade Marks Act, 1999 a mark can be refused if it has no distinctive character, or if it only "
              "describes the kind, quality or purpose of the goods or services. "
              + (_t(f"The name carries the word “{', '.join(clash)}” from the description of your goods, so expect this point to be raised.")
                 if clash else "We see no word in the name that merely repeats the goods or services described to us, though the examiner may take another view."))
    sheet.sub("Earlier marks (section 11)")
    said = ("Under section 11 registration can be refused where the mark is identical with or similar to an earlier mark for the same or similar "
            "goods or services, so that the public is likely to be confused. ")
    if conflicts:
        top = conflicts[0]
        where = f" in Class {top['class']}" if top.get("class") else ""
        cited = "One mark found" if len(conflicts) == 1 else f"{len(conflicts)} of the marks found"
        said += _t(f"{cited} could be cited on this ground. The closest is “{top.get('name')}”{where} ({top.get('status') or 'status not read'}).")
    else:
        said += "No mark found by this search appears likely to be cited on this ground."
    sheet.add(said)
    if conflicts:
        sheet.sub("Your own earlier use (sections 12 and 34)")
        since = who.get("used_since")
        if since:
            text = (f"You tell us the mark has been used since {nice_date(since)}. Section 34 protects a person who has used a mark "
                    "continuously from before the registered proprietor's use or registration, and section 12 lets the Registrar allow more "
                    "than one proprietor in a case of honest concurrent use or other special circumstances. Both depend on proof.")
            mine = as_date(since)
            theirs = [d for d in (as_date(m.get("filing_date")) for m in conflicts) if d]
            if mine and theirs and mine < min(theirs):
                text += " Your date is earlier than the filing dates read for the conflicting marks; their own dates of use must still be checked."
        else:
            text = ("You have not told us of any earlier use. If you already use the name, send us dated proof: section 34 (prior use) and "
                    "section 12 (honest concurrent use) may then help.")
        sheet.add(_t(text))
    sheet.sub("Opposition (section 21)")
    sheet.add("Once an application is accepted it is advertised in the Trade Marks Journal, and any person may oppose it within four months "
              "of the advertisement." + (" The owners of the marks noted here could do so." if conflicts else ""))


def _checks_table(sheet: Sheet, study: Dict[str, Any]) -> None:
    by_kind = {k: [f["form"] for f in study["forms"] if f["kind"] == k] for k in KINDS}
    counts = study["counts"]
    rows = [["Same name", _t(study["name"]), str(counts["exact"])]]
    for kind, label in (("sound", "Sounds alike"), ("spelling", "Spelling variants"), ("joined", "Joined, split and plural")):
        if kind not in study["checks"]:
            rows.append([label, "Not asked for", "—"])
            continue
        forms = [f + (" (could not be read)" if f in study["unread"] else "") for f in by_kind[kind]]
        found = sum(1 for m in study["used"] if m["type"] == kind)
        rows.append([label, _t(", ".join(forms)) or "No other form to search", str(found)])
    if "containing" in study["checks"]:
        rows.append(["Names containing the word", _t(study["name"]), str(counts["containing"])])
    else:
        rows.append(["Names containing the word", "Not asked for", "—"])
    sheet.table(rows, [26, 62, 12], head=["Check", "Forms searched", "Found"])


def _name_page(study: Dict[str, Any], who: Dict[str, str], theme: str, at: int, total: int, alternatives: List[str]) -> Sheet:
    s = Sheet(theme)
    found = len(study["used"])
    s.band(f"NAME {at} OF {total}" if total > 1 else "NAME SEARCHED", study["name"],
           f"Word mark  |  {_classes_text(study['classes'])}  |  {found} mark{'' if found == 1 else 's'} found")
    fill, ink = s.tone(study["verdict"])
    s.add(_t(f"OVERALL: {VERDICT[study['verdict']].upper()}"), size=11.5, bold=True, color=ink, bg=fill, after=6, align="center")

    s.heading(f"{at}.1 Our opinion")
    if study["classes"]:
        rows = []
        for cls in study["classes"]:
            marks = _by_class(study, cls)
            rows.append([f"Class {cls} — {_t(CLASS_DEFS.get(cls, {}).get('title', ''))}", str(len(marks)),
                         str(sum(m["risk"] != "Low" for m in marks)), s.chip(_class_verdict(study, cls))])
        s.table(rows, [46, 15, 15, 24], head=["Class", "Marks found", "Conflicts", "Risk"])
    s.add(_t(_opinion(study)))
    note = _incomplete_note(study)
    if note:
        s.add(_t(note), bold=True, color="#000000" if s.key == "plain" else "#B91C1C")

    s.heading(f"{at}.2 What we advise")
    s.bullets(_advice(study, who))

    s.heading(f"{at}.3 Conflicts that matter")
    conflicts = study["conflicts"]
    if conflicts:
        rows = []
        for m in conflicts[:CONFLICTS_SHOWN]:
            mark = s.line(_t(m.get("name")), size=9.5, bold=True, after=0)
            if m.get("applicant"):
                mark += s.line(_t(m["applicant"]), size=8.5, after=0, color="#4B5563")
            why = s.line(_t(_why(m)), size=9.5, after=0)
            if m["note"]:
                why += s.line(_t("Note: " + m["note"]), size=9, italic=True, after=0)
            fill, ink = s.tone(RISK_KEY[m["risk"]])
            why = s.line(_t(f"{m['risk']} risk"), size=8.5, bold=True, color=ink, bg=fill, after=1) + why
            rows.append([mark, _t(m["type_label"]), _t(m.get("class") or "—"), _t(m.get("status") or "Not read"), why])
        s.table(rows, [23, 14, 7, 16, 40], head=["Mark", "Match", "Class", "Status", "Why it matters"])
        if len(conflicts) > CONFLICTS_SHOWN:
            s.add(_t(f"{len(conflicts) - CONFLICTS_SHOWN} more are listed in the annexures."))
    elif study["nothing_read"]:
        s.add("Nothing can be listed: the records could not be read.")
    else:
        s.add("No mark was found that we consider a conflict.")

    s.heading(f"{at}.4 Legal opinion")
    _legal(s, study, who)

    s.heading(f"{at}.5 Sound-alike and spelling checks")
    _checks_table(s, study)

    if alternatives:
        s.heading("Other names you could consider")
        s.add("Ideas only. No identical or like-sounding mark showed on the first page of results; run a full search before using one.")
        s.bullets(alternatives)
    return s


def _detail_rows(mark: Dict[str, Any]) -> List[List[str]]:
    d = mark.get("detail") or {}
    pairs = [("Application number", mark.get("application_id")), ("Class", mark.get("class")), ("Status", mark.get("status")),
             ("Match", mark.get("type_label")), ("Filed on", nice_date(mark.get("filing_date"))), ("Used since", nice_date(d.get("used_since"))),
             ("Valid up to", nice_date(d.get("valid_upto"))), ("Risk", mark.get("risk")),
             ("Proprietor", d.get("proprietor") or mark.get("applicant")), ("Address", d.get("address")),
             ("Goods and services", d.get("goods_and_services") or mark.get("description")), ("Note", mark.get("note"))]
    return [[label, _t(value)] for label, value in pairs if str(value or "").strip()]


def _annexures(s: Sheet, study: Dict[str, Any], letter: List[int]) -> None:
    def next_letter() -> str:
        n = letter[0]
        letter[0] += 1
        return (chr(65 + n // 26 - 1) if n >= 26 else "") + chr(65 + n % 26)

    if study["conflicts"]:
        s.heading(f"Annexure {next_letter()} — Full details of the conflicts: {study['name']}")
        for m in study["conflicts"][:CONFLICTS_SHOWN * 2]:
            s.add(_t(m.get("name")), bold=True, before=4, after=2, keep=True)
            s.table(_detail_rows(m), [24, 76], labels=True, size=9)
    if study["used"]:
        s.heading(f"Annexure {next_letter()} — Every mark found: {study['name']}")
        rows = [[_t(m.get("name")), _t(m.get("class") or "—"), _t(m.get("status") or "Not read"), _t(TYPE_LABEL[m["type"]]),
                 _t(nice_date(m.get("filing_date")) or "—")] for m in study["used"][:EVERY_MARK]]
        s.table(rows, [34, 8, 22, 18, 18], head=["Mark", "Class", "Status", "Match", "Filed on"], size=8.5)
        if len(study["used"]) > EVERY_MARK:
            s.add(_t(f"{len(study['used']) - EVERY_MARK} more marks, all less close than those above, are not listed."), size=9, italic=True)
    classes = sorted({m["class"] for m in study["used"] if isinstance(m.get("class"), int)} | set(study["classes"]))
    if classes:
        s.heading(f"Annexure {next_letter()} — Class-wise position: {study['name']}")
        rows = []
        for cls in classes:
            marks = _by_class(study, cls)
            live = sum(status_kind(m.get("status")) != "dead" for m in marks)
            rows.append([str(cls), _t(CLASS_DEFS.get(cls, {}).get("title", "")), str(len(marks)), str(live), str(len(marks) - live)])
        s.table(rows, [10, 45, 15, 15, 15], head=["Class", "Heading", "Found", "Live", "Not live"])


def _summary(studies: List[Dict[str, Any]], who: Dict[str, str], theme: str, firm: str) -> Sheet:
    s = Sheet(theme)
    classes = sorted({c for st in studies for c in st["classes"]})
    searched_on = nice_date(who.get("report_date")) or nice_date(date.today().isoformat())
    s.add("TRADEMARK SEARCH REPORT", size=18, bold=True, color=s.th["main"], align="center", after=2)
    names = f"{len(studies)} name{'s' if len(studies) != 1 else ''} searched"
    s.add(_t(f"{names}  |  {_classes_text(classes)}  |  {searched_on}"), size=10, align="center", color="#4B5563", after=10)

    sources = sorted({x for st in studies for x in st["sources"]})
    source_text = " and ".join({"quickcompany.in": "QuickCompany", "trademarx.in": "TradeMarx"}.get(x, x) for x in sources)
    pairs = [("Applicant", who.get("client_name")), ("Applicant type", who.get("client_type")), ("Address", who.get("address")),
             ("Contact", ", ".join(x for x in (who.get("contact_person"), who.get("client_mobile")) if x)),
             ("Goods and services", who.get("goods")), ("Kind of mark", who.get("mark_kind")),
             ("Used since", nice_date(who.get("used_since")) if who.get("used_since") else ""),
             ("Records searched", f"{source_text} trademark records"), ("Prepared by", who.get("prepared_by"))]
    s.table([[label, _t(value)] for label, value in pairs if str(value or "").strip()], [26, 74], labels=True)

    s.heading("The names at a glance")
    columns = studies[0]["classes"] if len({tuple(st["classes"]) for st in studies}) == 1 and 0 < len(studies[0]["classes"]) <= 4 else []
    head = ["No.", "Name"] + [f"Class {c}" for c in columns] + ["Overall"]
    name_width = 94 - 6 - (len(columns) + 1) * 17
    widths = [6, max(name_width, 22)] + [17] * (len(columns) + 1)
    total = sum(widths)
    widths = [round(w * 100 / total, 1) for w in widths]
    rows = []
    for i, st in enumerate(studies, 1):
        rows.append([str(i), s.line(_t(st["name"]), size=10, bold=True, after=0)]
                    + [s.chip(_class_verdict(st, c), 9) for c in columns] + [s.chip(st["verdict"], 9)])
    s.table(rows, widths, head=head)

    s.heading("Our recommendation")
    for text in recommendation(studies):
        s.add(_t(text))
    s.add("The reasons for each name, and the marks we found, follow.", size=9.5, italic=True, before=4)
    return s


def recommendation(studies: List[Dict[str, Any]]) -> List[str]:
    of = {v: [st for st in studies if st["verdict"] == v] for v in VERDICT}
    out = []
    if of["low"]:
        best = of["low"][0]
        out.append(f"{best['name']} is clear on this search. We recommend filing it in {_classes_text(best['classes'])}.")
        if len(of["low"]) > 1:
            out.append(", ".join(st["name"] for st in of["low"][1:]) + " also showed no obstacle.")
    elif of["medium"]:
        out.append(f"No name is completely clear. {of['medium'][0]['name']} is the most workable; have the marks noted reviewed before it is filed.")
    elif of["high"]:
        out.append("We do not recommend filing the name as it stands." if len(studies) == 1 else "We do not recommend filing any of these names as they stand.")
    if of["high"] and (of["low"] or of["medium"]):
        out.append("Do not file " + ", ".join(st["name"] for st in of["high"]) + " as it stands.")
    if of["unchecked"]:
        out.append(", ".join(st["name"] for st in of["unchecked"]) + " could not be searched; no opinion is given on it.")
    return out


def _closing(s: Sheet, studies: List[Dict[str, Any]], who: Dict[str, str], firm: str) -> None:
    sources = sorted({x for st in studies for x in st["sources"]})
    source_text = " and ".join({"quickcompany.in": "QuickCompany", "trademarx.in": "TradeMarx"}.get(x, x) for x in sources)
    s.heading("Scope of this search")
    text = (f"This search read {source_text} trademark records on {nice_date(who.get('report_date')) or nice_date(date.today().isoformat())}. "
            "It is not a search of the official Trade Marks Registry, and it does not cover unregistered marks, company names or domain names. "
            "Logos and other devices were not compared; only words were searched. Records can be incomplete or out of date, so check the "
            "IP India public search before filing. This report is an opinion to help you decide, not a promise of registration.")
    s.add(_t(text), size=9.5)
    left = sum(st["left_out"] for st in studies)
    if left:
        s.add(_t(f"{left} mark{'s' if left != 1 else ''} found by the search {'were' if left != 1 else 'was'} left out of this report after review."), size=9.5)
    s.add(_t(f"For {firm}") if firm else "For the firm", bold=True, before=16, after=28, keep=True)
    s.add("Authorised signatory")


def build_pages(studies: List[Dict[str, Any]], who: Dict[str, str], theme: str = "classic", firm: str = "",
                alternatives: Optional[List[List[str]]] = None) -> List[Dict[str, Any]]:
    """[{key, title, running, html}]: the summary, then a document for each name. `running` is the line repeated on
    the second and later sheets of that document."""
    total = len(studies)
    alternatives = alternatives or [[] for _ in studies]
    summary = _summary(studies, who, theme, firm)
    pages = [{"key": "summary", "title": "Summary", "running": "Trademark search report (continued)", "html": summary.html()}]
    letter = [0]
    for at, study in enumerate(studies, 1):
        sheet = _name_page(study, who, theme, at, total, alternatives[at - 1] if at <= len(alternatives) else [])
        _annexures(sheet, study, letter)
        if at == total:
            _closing(sheet, studies, who, firm)
        short = study["name"] if len(study["name"]) <= 24 else study["name"][:23] + "…"
        running = f"NAME {at} OF {total}: {study['name']} (continued)" if total > 1 else f"{study['name']} (continued)"
        pages.append({"key": f"name{at}", "title": f"{at}. {short}", "running": running, "html": sheet.html()})
    return pages
