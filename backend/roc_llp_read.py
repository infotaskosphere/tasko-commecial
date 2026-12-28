"""ROC Sphere → LLP Compliance: what the uploaded LLP papers say.

MCA master data, the certificate of incorporation, the LLP agreement in force, the year's accounts and the partners'
KYC cards.
Runs inside the reading process (roc_reader_worker), so it loads nothing of the server. Only what is clearly
written is taken; a person checks every item before it goes into the form.
"""
from __future__ import annotations

import io
import re
from typing import Any, Dict, List

from backend import roc_filed_forms
from backend import roc_llp_accounts as accounts_of
from backend import roc_other_papers
from backend import roc_reader_kyc as kyc
from backend import roc_reader_parse as parse

_LLPIN = re.compile(r"\b[A-Z]{3}-\d{4}\b")
_PARTY = re.compile(
    r"(?:^|[,;.:)]\s|\d{6}\s|\bAND\b\s|\bBETWEEN\b\s)\s*(?:\d{1,2}[.)]\s*)?(?:(?:Mr|Mrs|Ms|Shri|Smt)\.?\s+)?"
    r"((?:[A-Z][A-Z.]*)(?:[ \t]+[A-Z][A-Z.]*){1,4})\s*,?\s+(?i:(?:son|daughter|wife|spouse)\s+of|[sdw]\s*/\s*o)\s+"
    r"(?i:(?:mr|shri)\.?\s+)?([A-Za-z][A-Za-z. ]{2,60}?)\s*,?\s+(?i:(?:permanent(?:ly)?\s+)?(?:resident\s+of|residing\s+at|r\s*/\s*[o0]))"
    r"\s*[:\-]?\s*(?i:r\s*/\s*[o0]\s*[:\-]?)?\s*(.{8,220}?(?<!\d)\d{6})(?!\d)")


def _key(name: Any) -> str:
    return re.sub(r"[^a-z]", "", str(name or "").lower())


def _text(name: str, raw: bytes, progress) -> str:
    if name.lower().endswith(".docx"):
        from docx import Document
        doc = Document(io.BytesIO(raw))
        rows = [p.text for p in doc.paragraphs]
        rows += [" | ".join(dict.fromkeys(c.text.strip() for c in row.cells)) for t in doc.tables for row in t.rows]
        return "\n".join(x for x in rows if x.strip())
    pages = parse.read_pdf(raw, progress)
    return "\n".join(line.text for page in pages for line in page.lines)


def _day(text: str) -> str:
    """The first date written in the text, as yyyy-mm-dd."""
    m = re.search(r"(?<!\d)(\d{1,2})\s*(?:st|nd|rd|th)?\s*(?:day\s+of\s+|\s)\s*(January|February|March|April|May|June|July|August|"
                  r"September|October|November|December)\s*,?\s*(\d{4})", text, re.I)
    if m:
        months = "january february march april may june july august september october november december".split()
        if 1 <= int(m[1]) <= 31:
            return f"{m[3]}-{months.index(m[2].lower()) + 1:02d}-{int(m[1]):02d}"
    m = re.search(r"(?<!\d)(\d{1,2})[./-](\d{1,2})[./-](\d{4})(?!\d)", text)
    if m and 1 <= int(m[1]) <= 31 and 1 <= int(m[2]) <= 12:
        return f"{m[3]}-{int(m[2]):02d}-{int(m[1]):02d}"
    return ""


def read_certificate(text: str) -> Dict[str, str]:
    flat = re.sub(r"\s+", " ", text)
    out = {}
    m = _LLPIN.search(flat)
    if m:
        out["cin"] = m[0]
    m = re.search(r"certif(?:y|ied) that\s+(.{3,120}?(?:\bLLP\b|LIMITED LIABILITY PARTNERSHIP))", flat, re.I)
    if m:
        out["name"] = m[1].strip(" ,.\"“”").upper()
    day = _day(flat)
    if day:
        out["date_of_incorporation"] = day
    return out


def read_agreement(text: str) -> Dict[str, Any]:
    """The date, place, business and partners of the LLP agreement in force."""
    flat = re.sub(r"[ \t]+", " ", text)
    joined = re.sub(r"\s+", " ", flat)
    out: Dict[str, Any] = {"date": "", "place": "", "business": "", "partners": []}
    m = re.search(r"\bmade\s+(?:and\s+entered\s+into\s+)?(?:at\s+([A-Za-z ]{2,40}?)\s*,?\s+)?on\s+(?:this\s+)?(.{4,60})", joined, re.I)
    if m:
        out["date"], out["place"] = _day(m[2]), (m[1] or "").strip().title()
    business = []
    for line in flat.split("\n"):
        hit = re.search(r"objects?\b.{0,80}?\bshall be\b\s*[:\-]?\s*(.+)", line, re.I)
        said = hit[1] if hit else re.sub(r"^\s*(?:\(?[a-z0-9]{1,3}[.)]\s*)+", "", line, flags=re.I)
        if re.match(r"to carry on\b", said.strip(), re.I) and not said.strip().endswith(":"):
            business.append(said.strip())
        elif business and said and not re.search(r"[.;:]\s*$", business[-1]) and len(business[-1]) > 40:
            business[-1] += " " + said.strip()            # a PDF breaks one object over several lines
    out["business"] = "\n".join(dict.fromkeys(business))[:4000]
    seen = set()
    for m in _PARTY.finditer(joined):
        name = re.sub(r"^(?:BETWEEN|AND)\s+", "", m[1].strip())
        if _key(name) and _key(name) not in seen:
            seen.add(_key(name))
            out["partners"].append({"name": name, "relative": m[2].strip().upper(), "address": m[3].strip(" ,:-").upper()})
    return out


def shares_of(text: str, name: str) -> Dict[str, str]:
    """Contribution and profit share from the table rows that carry this partner's name."""
    out: Dict[str, str] = {}
    want = _key(name)
    if not want:
        return out
    for line in text.split("\n"):
        if want not in _key(line) or len(line) > 160:
            continue
        percent = re.findall(r"(?<![\d.])(\d{1,3}(?:\.\d+)?)\s*%", line)
        if percent and float(percent[-1]) <= 100:
            out["share"] = percent[-1]                    # the profit table follows the capital table
        money = re.search(r"(?<![\d.])((?:\d{1,3}(?:,\d{2,3})+|\d{3,9})(?:\.\d{1,2})?)\s*/-", line)
        if money:
            out["contribution"] = money[1].replace(",", "")
    return out


def read(job: Dict[str, Any], say) -> Dict[str, Any]:
    """`job`: {"master": {...}, "certificate": (name, raw), "deed": (name, raw), "kyc": [...], "names": [...]}"""
    master = job.get("master") or {}
    found: Dict[str, str] = {}
    notes: List[str] = []
    for key, source in (("name", "company_name"), ("cin", "cin"), ("office", "registered_office_address"), ("email", "email")):
        if master.get(source):
            found[key] = str(master[source]).strip()
    if job.get("certificate"):
        say("Reading the certificate")
        certificate = read_certificate(_text(*job["certificate"], lambda n, t: say(f"Reading the certificate: page {n} of {t}")))
        if not certificate:
            notes.append("Nothing could be read from the certificate.")
        for key, value in certificate.items():
            found.setdefault(key, value)

    partners: List[Dict[str, Any]] = []
    for p in master.get("_directors") or []:
        if p.get("date_of_cessation"):
            continue
        role = str(p.get("designation") or "").lower()
        partners.append({"name": str(p.get("name") or "").upper(), "din": str(p.get("din") or ""),
                         "designated": "designated" in role or "partner" not in role})
    agreement = {"date": "", "place": "", "business": "", "partners": []}
    if job.get("deed"):
        say("Reading the LLP agreement")
        text = _text(*job["deed"], lambda n, t: say(f"Reading the LLP agreement: page {n} of {t}"))
        agreement = read_agreement(text)
        if not any((agreement["date"], agreement["business"], agreement["partners"])):
            notes.append("Nothing could be read from the LLP agreement.")
        for party in agreement["partners"]:
            mine = next((p for p in partners if _key(p["name"]) == _key(party["name"])), None)
            if mine is None and master.get("_directors"):
                notes.append(f"{party['name']} is in the agreement but not in the master data.")
                continue
            if mine is None:
                partners.append(dict(party))
            else:
                mine.update({k: v for k, v in party.items() if k != "name" and v})
        known = [p["name"] for p in partners] or job.get("names") or []
        for name in known:
            numbers = shares_of(text, name)
            if not numbers:
                continue
            mine = next((p for p in partners if _key(p["name"]) == _key(name)), None)
            if mine is None:
                partners.append({"name": name.upper(), **numbers})
            else:
                mine.update(numbers)

    forms, more_cards, papers = roc_other_papers.sort(job["other"], say) if job.get("other") else ([], [], [])
    card_files = list(job.get("kyc") or []) + more_cards
    if card_files:
        say("Reading the partners' KYC")
        names = [p["name"] for p in partners] or [n for n in job.get("names") or [] if n]
        cards = kyc.read_cards(card_files, names)
        for card in cards.get("people", []):
            mine = next((p for p in partners if _key(p["name"]) == _key(card["director"])), None)
            if mine is None:
                mine = {"name": card["director"].upper()}
                partners.append(mine)
            mine.update({k: card[k] for k in ("relative", "address") if card.get(k)})
        notes += [f"{name}: could not be matched to a partner." for name in cards.get("unmatched", [])]

    accounts = {"accounts": {}, "year": 0, "llp": ""}
    if job.get("accounts"):
        say("Reading the accounts")
        try:
            accounts = accounts_of.read(*job["accounts"], lambda n, t: say(f"Reading the accounts: page {n} of {t}"))
            notes += accounts["notes"]
        except Exception as e:                        # a damaged file must not lose what the other papers gave
            notes.append(f"The accounts could not be read: {str(e)[:160]}")

    filed = None
    if job.get("other"):                          # last year's Form 8 and Form 11, and any other paper
        facts = job.get("facts") or {"llp": True}
        filed = roc_filed_forms.combine(forms, facts, facts.get("fy_end") or 0)
        roc_other_papers.add_to(filed, papers, {"name": found.get("name") or facts.get("name"), "cin": found.get("cin") or facts.get("cin")})
        notes += filed.pop("notes")
        for key, value in (("office", filed.get("office")), ("email", filed.get("email")),
                           ("date_of_incorporation", filed["details"].get("date_of_incorporation"))):
            if value and not found.get(key):
                found[key] = value

    return {"llp": True, "filed": filed, "found": found, "partners": partners, "original_date": agreement["date"],
            "business": agreement["business"], "place": agreement["place"], "notes": notes,
            "accounts": accounts["accounts"], "accounts_year": accounts["year"], "accounts_llp": accounts["llp"]}
