"""Meeting dates stated in the papers put on ROC Sphere's "Other documents" card.

Resolutions, certified copies, minutes and notices name the meeting and the day it was held; a filed MCA form names
the board meeting that authorised it, ADT-1 the AGM too, and carries its letters inside it. Pure reading: the reading
worker loads this, so it imports nothing of the server.
"""
from __future__ import annotations

import io
import logging
import re
from datetime import date
from typing import Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

MAX_ATTACHED, ATTACHED_PAGES = 4, 3
_MONTH = (r"(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?"
          r"|nov(?:ember)?|dec(?:ember)?)\b")
# "23rd", also as a scan reads a raised "th" ("30" followed by "7™"), then "day of"
_TH = r"\s*(?:st|nd|rd|th|7[™\"']|[™\"'°]{1,2})?\s*(?:day\s+of\s+)?"
_DATE = re.compile(
    rf"(?<!\d)(?:(\d{{1,2}}){_TH}[\s,.\-]*{_MONTH}[\s,.\-']*(20\d\d)"              # 23rd February, 2026
    rf"|{_MONTH}[\s.]*(\d{{1,2}})(?:st|nd|rd|th)?[\s,]+(20\d\d)"                    # February 23, 2026
    rf"|(\d{{1,2}})\s*[./\-]\s*(\d{{1,2}})\s*[./\-]\s*(20\d\d))(?!\d)", re.I)      # 14 - 02 - 2026
# in this order: where two end at the same word, the earlier one wins
_KINDS = (
    ("egm", r"extra[\s\-]*ordinary\s+(?:general\s+)?(?:meeting|body)|\be\.?o\.?g\.?m\b|\begm\b"),
    ("agm", r"annual\s+general\s+meeting|\ba\.?g\.?m\b"),
    ("partner", r"meeting\s+of\s+(?:all\s+)?(?:the\s+)?(?:designated\s+)?partners|partners[’']?\s+meeting"),
    ("board", r"meeting\s+of\s+(?:the\s+)?board\b|board\s+meeting|meeting\s+of\s+(?:the\s+)?directors"
              r"|board\s+of\s+directors(?:(?!general|annual).){0,90}?\bmeeting"),
)
_HELD = re.compile(r"\b(?:held|convened)\b|(?<=meeting )dated\b", re.I)
_STOP = re.compile(r"\b(?:held|convened|resolved|agenda|quorum)\b|\bpresent\s*:", re.I)
# what may stand between "held" and its date: "on", "on - ", "on Monday, the "
_LEAD = re.compile(r"(?:\bon\b|\bdated\b)[\s:,.\-–]*(?:(?:mon|tues|wednes|thurs|fri|satur|sun)day[\s,]*)?(?:the\s+)?$", re.I)
_MCA_FORM = re.compile(r"form\s+no\.?\s*(?:adt|aoc|mgt|dir|sh|pas|inc|chg|ben|dpt|msme)", re.I)
_AUTHORISED = re.compile(r"authori[sz]ed by the board of directors.{0,160}?(?<!\d)(\d{2}/\d{2}/20\d\d)", re.I)
_ADT_AGM = re.compile(r"3\s*\(d\)\s*if yes,?\s*date of agm.{0,40}?(?<!\d)(\d{2}/\d{2}/20\d\d)", re.I)


def _day(match: "re.Match") -> Optional[str]:
    g = match.groups()
    try:
        if g[0]:
            day, month, year = int(g[0]), "janfebmaraprmayjunjulaugsepoctnovdec".index(g[1][:3].lower()) // 3 + 1, int(g[2])
        elif g[3]:
            day, month, year = int(g[4]), "janfebmaraprmayjunjulaugsepoctnovdec".index(g[3][:3].lower()) // 3 + 1, int(g[5])
        else:
            day, month, year = int(g[6]), int(g[7]), int(g[8])
        found = date(year, month, day)
    except ValueError:
        return None
    return found.isoformat() if 2000 <= found.year <= date.today().year + 1 else None


def _kind(before: str) -> str:
    """The meeting named last before "held"."""
    if re.search(r"\bcommittee\b", before[-80:], re.I):
        return ""
    best: Tuple[int, str] = (-1, "")
    for kind, pattern in _KINDS:
        for m in re.finditer(pattern, before, re.I):
            if m.end() > best[0]:
                best = (m.end(), kind)
    return best[1]


def find(text: str) -> List[Dict[str, str]]:
    """[{"kind": "board" | "egm" | "agm" | "partner", "date": "YYYY-MM-DD"}], in date order, each once."""
    flat = re.sub(r"\s+", " ", str(text or ""))
    found = set()
    for anchor in _HELD.finditer(flat):
        kind = _kind(flat[max(0, anchor.start() - 260):anchor.start()])
        if not kind:
            continue
        after = flat[anchor.end():anchor.end() + 350]
        stop = _STOP.search(after)
        after = after[:stop.start()] if stop else after
        when = _DATE.search(after)
        if not when:
            continue
        lead = after[:when.start()]
        if not (_LEAD.search(lead) or (anchor.group().lower() == "dated" and not lead.strip(" :,-–"))):
            continue
        day = _day(when)
        if day:
            found.add((day, kind))
    if _MCA_FORM.search(flat):
        for pattern, kind in ((_AUTHORISED, "board"), (_ADT_AGM, "agm")):
            m = pattern.search(flat)
            when = _DATE.search(m[1]) if m else None
            day = _day(when) if when else None
            if day:
                found.add((day, kind))
    return [{"kind": kind, "date": day} for day, kind in sorted(found)]


def attached(raw: bytes) -> List[Tuple[str, bytes]]:
    """The PDFs carried inside a PDF, as a filed MCA form carries its letters."""
    try:
        import pypdf
        files = pypdf.PdfReader(io.BytesIO(raw)).attachments or {}
        return [(name, datas[0]) for name, datas in list(files.items())[:MAX_ATTACHED]
                if name.lower().endswith(".pdf") and datas]
    except Exception as exc:
        logger.warning("meeting dates: attachments could not be opened: %s", exc)
        return []


def word_text(raw: bytes) -> str:
    """Every paragraph of a .docx, those in tables and boxes too, in the order they stand."""
    import docx
    from docx.oxml.ns import qn
    body = docx.Document(io.BytesIO(raw)).element.body
    return "\n".join("".join(t.text or "" for t in p.iter(qn("w:t"))) for p in body.iter(qn("w:p")))
