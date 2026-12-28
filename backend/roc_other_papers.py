"""ROC Sphere's "Other documents" card takes any paper.

Last year's filed MCA forms are read as before (roc_filed_forms). A person's PAN or Aadhaar joins the KYC cards. A
certificate, a company PAN card or a return of this company gives the few details the drafts ask for, only into
blanks. Loaded by the reading worker, so it imports nothing of the server.
"""
from __future__ import annotations

import io
import logging
import re
from typing import Any, Callable, Dict, List, Tuple

from backend import cert_readers
from backend import roc_filed_forms
from backend import roc_reader_parse as parse
from backend import trademark_papers as papers_of

logger = logging.getLogger(__name__)
_GSTIN = re.compile(r"\b\d{2}([A-Z]{5}\d{4}[A-Z])[0-9A-Z]Z[0-9A-Z]\b")
_PAN = re.compile(r"\b([A-Z]{5}\d{4}[A-Z])\b")
_OF_A_BODY = re.compile(r"\b(private limited|pvt\.? ?ltd\.?|limited|llp|limited liability partnership)\b", re.I)
_IDENTITY = re.compile(r"election commission|passport|driving licen[cs]e", re.I)
LABELS = {"pan": "PAN", "date_of_incorporation": "date of incorporation", "office": "registered office", "email": "email"}


def _own_text(raw: bytes) -> str:
    try:
        import pdfplumber
        with pdfplumber.open(io.BytesIO(raw)) as pdf:
            return "\n".join(p.extract_text() or "" for p in pdf.pages[:papers_of.MAX_PAGES]).strip()
    except Exception:
        return ""


def _details(kind: str, name: str, raw: bytes, text: str) -> Dict[str, str]:
    """The company's own details that this paper states."""
    values: Dict[str, str] = {}
    whole = re.sub(r"\s+", " ", text)
    upper = text.upper()
    numbers = _GSTIN.findall(upper) if kind == "gst" else _PAN.findall(upper)
    theirs = next((n for n in numbers if n[3] in "CF"), "")               # a company's or firm's, not a person's
    if theirs:
        values["pan"] = theirs
    if kind == "incorporation":
        m = re.search(r"incorporated on this\s+([A-Za-z\- ]+?)\s+day of\s+([A-Za-z]+),?\s+([A-Za-z\- ]+?)\s+under", whole, re.I)
        born = parse.words_date(m[1], m[2], m[3]) if m else None             # "05/04/2021"
        if born:
            values["date_of_incorporation"] = "-".join(reversed(born.split("/")))      # as the date box takes it
        office = papers_of.read_one(name, text, raw)["values"].get("registered_office")
        if office:
            values["office"] = office
    elif kind in ("startup", "udyam"):
        one = papers_of.read_one(name, text, raw)
        if one["dated"]:
            values["date_of_incorporation"] = one["dated"]
        if kind == "udyam":
            email = str(cert_readers._parse_udyam_pdf(raw, [text]).get("email") or "")
            if re.fullmatch(r"[\w.+-]+@[\w-]+(\.[\w-]+)+", email):
                values["email"] = email.lower()
    return values


def read_paper(name: str, raw: bytes) -> Tuple[str, Dict[str, Any]]:
    """("form" | "card" | "paper", what was read)."""
    pdf = name.lower().endswith(".pdf")
    own = _own_text(raw) if pdf else ""
    if pdf:
        form = roc_filed_forms.read(name, raw)
        if form.get("kind"):
            return "form", form
    if len(own) >= 200:
        text = own
    elif pdf:
        text = "\n".join(cert_readers._pdf_page_texts(raw, papers_of.MAX_PAGES))
    else:
        text = papers_of._page_ocr(raw)
    if any(re.search(pattern, text, re.I) for _, pattern in roc_filed_forms.KINDS):          # a form that is a scan
        return "form", {"file": name, "kind": "", "boxes": {}, "scanned": True}
    kind = papers_of.classify(text)
    cin = (roc_filed_forms.CIN.search(text.upper()) or ["", ""])[1]
    bodies = [x.strip()[:200] for x in text.splitlines() if _OF_A_BODY.search(x)][:40]
    paper = {"file": name, "kind": kind, "cin": cin, "names": bodies,
             "values": _details(kind, name, raw, text) if kind in ("incorporation", "gst", "udyam", "startup", "itr", "pan") else {}}
    company_card = kind == "pan" and "pan" in paper["values"]
    a_persons = kind == "aadhaar" or (kind == "pan" and not company_card) or bool(_IDENTITY.search(text))
    if a_persons or (kind == "other" and len(own) < 40):           # a photo or scan: perhaps the back of a card
        return "card", paper
    return "paper", paper


def sort(files: List[tuple], say: Callable[[str], None]) -> Tuple[List[dict], List[tuple], List[dict]]:
    """(filed forms read, KYC cards, other papers) of the files on the card."""
    forms: List[dict] = []
    cards: List[tuple] = []
    others: List[dict] = []
    for number, (name, raw) in enumerate(files, 1):
        say(f"Reading the other documents: {number} of {len(files)}")
        try:
            what, read = read_paper(name, raw)
        except Exception as exc:                          # one unreadable extra file must not lose the whole reading
            logger.warning("roc other papers: %s could not be read: %s", name, exc)
            what, read = "form", {"file": name, "kind": "", "boxes": {}, "failed": True}
        if what == "form":
            forms.append(read)
        elif what == "card":
            cards.append((name, raw))
        else:
            others.append(read)
    return forms, cards, others


def _bare(text: Any) -> str:
    return re.sub(r"[^a-z0-9]", "", str(text or "").lower().replace("private", "pvt").replace("limited", "ltd"))


def add_to(filed: Dict[str, Any], others: List[dict], company: Dict[str, Any]) -> Dict[str, Any]:
    """The other papers' details join what the filed forms gave. Only papers that name this company count."""
    filed.setdefault("details", {})
    filed.setdefault("notes", [])
    name, cin = _bare(company.get("name")), str(company.get("cin") or "").upper()
    for paper in others:
        file = paper["file"]
        if not paper["values"]:
            filed["notes"].append(f"{file}: nothing for these documents was found in it.")
            continue
        if not ((cin and paper["cin"] == cin) or (name and any(name in _bare(x) for x in paper["names"]))):
            filed["notes"].append(f"{file}: it does not name this company, so nothing was taken from it.")
            continue
        for key, value in paper["values"].items():
            if key in ("office", "email"):
                filed.setdefault(key, value)
            else:
                filed["details"].setdefault(key, value)
        filed["notes"].append(f"{file}: {', '.join(LABELS[k] for k in paper['values'])} read. Only blank boxes are filled.")
    return filed
