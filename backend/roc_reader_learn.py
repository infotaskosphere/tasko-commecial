"""What the reader learns from a person's corrections, used on the papers read after.

Three small things are kept, one record for the whole firm, each with a fixed upper size:
  labels    what a line of a balance sheet or profit and loss account is called, when the built-in names missed it
  words     a word the scan reading got wrong in an address, and the word the person typed instead
  auditors  by firm registration number: the firm, the signing auditor and the membership number
No scans, card numbers or figures are kept. No web or database code here: the same functions can run inside the
desktop software.
"""
from __future__ import annotations

import difflib
import re
from typing import Any, Dict, List

MAX_LABELS, MAX_WORDS, MAX_AUDITORS = 200, 300, 50

# towns and states that a smudged letter often changes; a word read close to one of these is that one
_PLACES = ("Ahmedabad Ahmadabad Surat Vadodara Rajkot Gandhinagar Bhavnagar Jamnagar Junagadh Anand Vapi Navsari Bharuch "
           "Mumbai Pune Nagpur Nashik Thane Delhi Jaipur Udaipur Indore Bhopal Lucknow Kanpur Kolkata Chennai Bengaluru "
           "Bangalore Hyderabad Gujarat Maharashtra Rajasthan Karnataka Telangana Kerala Punjab Haryana Bihar Odisha Assam").split()


def empty() -> Dict[str, Any]:
    return {"labels": {}, "words": {}, "auditors": {}}


def label_key(label: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^a-z ]", " ", label.lower())).strip()


def _trim(table: Dict[str, Any], size: int) -> Dict[str, Any]:
    while len(table) > size:
        table.pop(next(iter(table)))            # the oldest goes first
    return table


# ── using what was learnt ─────────────────────────────────────────────────────

def mend_words(text: str, words: Dict[str, str]) -> str:
    """An address with the known misreadings put right."""
    places = {p.lower() for p in _PLACES}

    def mend(m: re.Match) -> str:
        word = m[0]
        low = word.lower()
        if low in words:
            good = words[low]
        elif len(low) >= 5 and low not in places:
            near = difflib.get_close_matches(low, sorted(places), n=1, cutoff=0.86)
            good = near[0].title() if near else word
        else:
            return word
        return good.upper() if word.isupper() else good

    return re.sub(r"[A-Za-z]{4,}", mend, text or "")


def recall_auditor(read: Dict[str, str], known: Dict[str, Any]) -> Dict[str, str]:
    """The remembered details of this audit firm that stand in for what is missing or slightly misread. A clearly
    different reading (another partner signing) is left alone."""
    saved = known.get(str(read.get("frn") or "").lstrip("0")) or {}
    out = {}
    for key, value in saved.items():
        now = str(read.get(key) or "")
        if value and now != value and (not now or difflib.SequenceMatcher(None, now.upper(), value.upper()).ratio() >= 0.8):
            out[key] = value
    return out


# ── learning ──────────────────────────────────────────────────────────────────

def learn_labels(lines: List[Dict[str, Any]], typed: Dict[str, float], read: Dict[str, float],
                 learned: Dict[str, str]) -> Dict[str, str]:
    """`lines`: the statement lines as read, {"statement", "label", "current"}. `typed`: figures the person gave,
    `read`: what had been read for the same rows. A line whose amount is exactly the typed one, when there is only
    one such line, is what the row is called in these accounts."""
    out = dict(learned)
    for key, value in typed.items():
        if not value or read.get(key) == value:
            continue
        hits = {label_key(x["label"]) for x in lines if abs((x.get("current") or 0) - value) < 0.005}
        hits = {name for name in hits if len(name) >= 4}       # a line with no name of its own teaches nothing
        if len(hits) != 1:
            continue
        label = hits.pop()
        if 4 <= len(label) <= 60 and 1 <= len(label.split()) <= 8 and not label.startswith("total"):
            out.pop(label, None)
            out[label] = key
    return _trim(out, MAX_LABELS)


def learn_words(read: str, final: str, learned: Dict[str, str]) -> Dict[str, str]:
    """Words of an address that the person respelt."""
    out = dict(learned)
    before, after = re.findall(r"[A-Za-z]+", read or ""), re.findall(r"[A-Za-z]+", final or "")
    matcher = difflib.SequenceMatcher(None, [w.lower() for w in before], [w.lower() for w in after], autojunk=False)
    for tag, a, b, c, d in matcher.get_opcodes():
        if tag != "replace" or b - a != d - c:
            continue
        for bad, good in zip(before[a:b], after[c:d]):
            if (len(bad) >= 5 and len(good) >= 4 and bad.lower() != good.lower()
                    and difflib.SequenceMatcher(None, bad.lower(), good.lower()).ratio() >= 0.7):
                out.pop(bad.lower(), None)
                out[bad.lower()] = good.title() if good.isupper() else good
    return _trim(out, MAX_WORDS)


def learn_auditor(values: Dict[str, Any], learned: Dict[str, Any]) -> Dict[str, Any]:
    out = dict(learned)
    frn = str(values.get("frn") or "").replace(" ", "").upper()
    entry = {k: str(values.get(k) or "").strip()[:120] for k in ("firm_name", "auditor_name", "membership_no")}
    if re.fullmatch(r"\d{6,7}[A-Z]", frn) and entry["auditor_name"] and re.fullmatch(r"\d{6}", entry["membership_no"]):
        out.pop(frn.lstrip("0"), None)
        out[frn.lstrip("0")] = entry
    return _trim(out, MAX_AUDITORS)
