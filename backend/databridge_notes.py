"""
databridge_notes.py - what is printed only on a credit or debit note: its own number and date, and the invoice it is
against. The invoice reader looks for invoice numbers, and on a note that is the number of the original bill.
Plain functions, no database and no web server.
"""
from __future__ import annotations

import re
from typing import Any, Dict, Tuple

from backend.databridge_excel import parse_date

_NO = r"(?:(?:no|number|num)\b\.?|#)"
_NOTE = re.compile(rf"(?:(?:credit|debit)\s*(?:note|memo)|\bnote)\s*{_NO}", re.I)
_NOTE_DATE = re.compile(r"(?:(?:credit|debit)\s*note|\bnote)\s*date\b\.?|\bdated?\b\.?", re.I)
_ORIGINAL = re.compile(rf"(?:original|against|ref(?:erence)?\.?|corresponding)\s*(?:tax\s*)?(?:invoice|bill|inv)\s*(?:{_NO})?(?:\s*(?:&|and|/)\s*dated?\.?)?"
                       rf"|(?:invoice|bill)\s*(?:ref(?:erence)?)\s*(?:{_NO})?", re.I)
_ORIGINAL_DATE = re.compile(r"(?:original|against|ref(?:erence)?\.?)\s*(?:tax\s*)?(?:invoice|bill|inv)\s*date\b\.?", re.I)
_TOKEN = re.compile(r"[A-Za-z0-9][A-Za-z0-9/\-_.]*")
_DATE = re.compile(r"\b(\d{1,2}[-/. ](?:\d{1,2}|[A-Za-z]{3,9})[-/. ,]{1,2}\d{2,4}|\d{4}-\d{2}-\d{2})\b")


def _date_in(text: str) -> str:
    for m in _DATE.finditer(text):
        got = parse_date(re.sub(r"[ ,]+", "-", m.group(1)))
        if got:
            return got
    return ""


def _number_in(text: str) -> str:
    """The first word with a digit in it that is not a date."""
    dates = [m.span() for m in _DATE.finditer(text)]
    for m in _TOKEN.finditer(text):
        if re.search(r"\d", m.group(0)) and not any(a <= m.start() < b for a, b in dates):
            return m.group(0).rstrip(".-_/")
    return ""


def _after(lines: list, i: int, end: int) -> Tuple[str, str]:
    """What stands behind a label: on its own line, else on the line below it."""
    same = lines[i][end:]
    below = next((x for x in lines[i + 1:i + 3] if x.strip()), "")
    return same, below


def note_details(text: str) -> Dict[str, Any]:
    """{"note_no", "note_date", "original_no", "original_date"}, each "" when it is not printed."""
    out = {"note_no": "", "note_date": "", "original_no": "", "original_date": ""}
    lines = [re.sub(r"[ \t\u00a0]+", " ", x).strip() for x in str(text or "").split("\n")][:200]
    for i, line in enumerate(lines):
        m = _ORIGINAL_DATE.search(line)
        if m and not out["original_date"]:
            same, below = _after(lines, i, m.end())
            out["original_date"] = _date_in(same) or ("" if _number_in(same) else _date_in(below))
        m = None if m else _ORIGINAL.search(line)
        if m and not out["original_no"]:
            same, below = _after(lines, i, m.end())
            out["original_no"] = _number_in(same) or ("" if same.strip(" :-") and not re.search(r"(?i)date", same) else _number_in(below))
            if out["original_no"]:
                out["original_date"] = out["original_date"] or _date_in(same) or _date_in(below if not _number_in(same) else "")
            continue
        m = _NOTE.search(line)
        if m and not out["note_no"]:
            same, below = _after(lines, i, m.end())
            out["note_no"] = _number_in(same) or _number_in(below)
            out["note_date"] = out["note_date"] or _date_in(same) or ("" if _number_in(same) else _date_in(below))
            continue
        m = _NOTE_DATE.search(line)
        if m and not out["note_date"]:
            same, below = _after(lines, i, m.end())
            out["note_date"] = _date_in(same) or _date_in(below)
    return out


def read_note(result: Dict[str, Any]) -> None:
    """Put the note's own number and date into what the reader found, and the bill it is against beside it."""
    got = note_details(result.get("tax_text") or result.get("raw_text_excerpt") or "")
    if got["note_no"]:
        if not got["original_no"] and result.get("invoice_no") and result["invoice_no"].lower() != got["note_no"].lower():
            got["original_no"] = result["invoice_no"]
        result["invoice_no"] = got["note_no"]
    if got["note_date"]:
        result["invoice_date"] = got["note_date"]
    if got["original_no"] and got["original_no"].lower() != str(result.get("invoice_no") or "").lower():
        result["original_invoice_no"], result["original_invoice_date"] = got["original_no"], got["original_date"]
