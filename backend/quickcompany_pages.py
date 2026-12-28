"""Read QuickCompany's trademark pages (the search results list and one mark's own page).

QuickCompany changes its page design from time to time, so nothing here depends on CSS classes or tag names:
a result is any link to /trademarks/<application number>, and its fields are found by what they say.

One rule matters more than the rest: a page we cannot make sense of is NOT "no trademark found". The callers
treat `recognised == False` as a failed page, so a changed layout can never turn into a "name available" verdict.
"""
from __future__ import annotations

import logging
import re
from typing import Any, Dict, List, Optional
from urllib.parse import urljoin

from bs4 import BeautifulSoup

logger = logging.getLogger(__name__)

BASE_URL = "https://www.quickcompany.in"

# Only the compression the server can unpack. Asking for "br" without the brotli library returned unreadable
# bytes, which parsed as an empty page.
ACCEPT_ENCODING = "gzip, deflate"

_DETAIL_HREF = re.compile(
    r"^(?:https?://(?:www\.)?quickcompany\.in)?/trademarks/(\d{3,})(?:-([^/?#]*))?/?(?:[?#].*)?$")
_DATE = r"\d{1,2}\s+[A-Za-z]{3,9}\s+\d{4}"
_STATUSES = {
    "registered", "accepted & advertised", "accepted and advertised", "accepted", "advertised",
    "advertised before acceptance", "advertised before accepted", "objected", "opposed", "under examination",
    "ready for examination", "marked for exam", "exam report issued", "new application", "formalities chk pass",
    "formalities chk fail", "send to vienna codification", "vienna codification", "send back to fo for correction",
    "abandoned", "refused", "withdrawn", "removed", "expired", "pending", "cancelled", "lapsed", "published",
    "ready for show cause hearing", "show cause hearing", "rectification filed", "processed",
}
_MARK_TYPES = {"word", "device", "combined", "sound", "colour", "color", "shape", "three dimensional", "3d",
               "collective", "certification", "series"}


def _text(el) -> str:
    return " ".join(el.get_text(" ").split())


def _slug(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", (value or "").lower()).strip("-")


# ── Search results ───────────────────────────────────────────────────────────

def _card_of(link, number: str):
    """The block that holds one result: the link itself, or the closest wrapper that mentions only this mark."""
    card = link
    while not re.search(r"Filed\b|\[\s*Class|Proprietor", _text(card)):
        parent = card.parent
        if parent is None or parent.name in ("body", "html", "[document]"):
            break
        numbers = {m.group(1) for a in parent.find_all("a", href=True) if (m := _DETAIL_HREF.match(a["href"]))}
        if numbers - {number}:
            break
        card = parent
    return card


def _labelled(strings: List[str], label: str) -> Optional[str]:
    for i, s in enumerate(strings):
        m = re.match(rf"^{label}\s*:?\s*(.*)$", s, re.I)
        if m:
            value = m.group(1).strip(" ·:") or (strings[i + 1] if i + 1 < len(strings) else "")
            return value.strip(" ·:") or None
    return None


def _name_of(card, slug: str, strings: List[str], number: str) -> str:
    """The mark's name. The link address spells it out ("…/1234-niva-fashion"), so match against that first."""
    wanted = {s for s in (slug.lower(), re.sub(r"^[0-9a-f]{4}(?:-|$)", "", slug.lower())) if s}
    if wanted:
        for el in [card, *card.find_all(True)]:
            value = " ".join(el.get_text("").split())  # "" keeps a highlighted part of a word together
            if value and len(value) <= 200 and _slug(value) in wanted:
                return value
    heading = card.find(re.compile(r"^h[1-6]$"))
    if heading is not None:
        return " ".join(heading.get_text("").split())
    for s in strings:
        low = s.lower().strip(" ·:")
        if (not low or low == number or low in _STATUSES or low in _MARK_TYPES or low == "tm"
                or re.match(r"^(filed|proprietor|attorney|agent|class|ipindia|not applicable|\[)", low)
                or re.fullmatch(_DATE, s)):
            continue
        return s
    return ""


def _card_fields(card, number: str, slug: str, href: str) -> Dict[str, Any]:
    strings = [" ".join(s.split()) for s in card.stripped_strings]
    strings = [s for s in strings if s]
    whole = " ".join(strings)

    filed = re.search(rf"Filed\s*:?\s*({_DATE})", whole)
    tm_class = re.search(r"\[\s*Class\s*:?\s*(\d{1,2})\s*\]", whole, re.I)
    if not tm_class:
        tm_class = re.search(r"\bClass\s*:?\s*(\d{1,2})\b", whole)

    status = next((s for s in strings if s.lower() in _STATUSES), None)
    if not status and number in strings:  # the status badge follows the application number
        i = strings.index(number)
        if i + 1 < len(strings) and len(strings[i + 1]) < 45 and not strings[i + 1].lower().startswith("class"):
            status = strings[i + 1]

    description = None
    for el in card.find_all(True):
        value = _text(el)
        if value.startswith("[Class") and "Proprietor" not in value:
            description = value
            break
    if not description:
        m = re.search(r"(\[\s*Class.*?)(?:\s+Proprietor\b|\s+Attorney\b|$)", whole)
        description = m.group(1) if m else None

    image = None
    for img in card.find_all("img"):
        src = img.get("src") or img.get("data-src") or img.get("data-lazy-src") or ""
        if src and not src.startswith("data:") and "placeholder" not in src.lower() and not src.endswith(".svg"):
            image = urljoin(BASE_URL, src)
            break

    return {
        "application_id": number,
        "name": _name_of(card, slug, strings, number),
        "applicant": _labelled(strings, "Proprietor"),
        "attorney": _labelled(strings, "(?:Attorney|Agent)"),
        "status": status or "Unknown",
        "class": int(tm_class.group(1)) if tm_class else None,
        "mark_type": next((s for s in strings if s.lower() in _MARK_TYPES), None),
        "filing_date": filed.group(1) if filed else None,
        "description": description,
        "detail_url": urljoin(BASE_URL, href),
        "mark_image_url": image,
    }


def parse_search_page(html: str) -> Dict[str, Any]:
    """{"cards", "total", "last_page", "recognised"} for one page of search results."""
    soup = BeautifulSoup(html or "", "lxml")
    cards: List[Dict[str, Any]] = []
    seen = set()
    last_page = 0
    for link in soup.find_all("a", href=True):
        href = link["href"]
        page = re.search(r"[?&]page=(\d+)", href)
        if page and "/trademarks?" in href:
            last_page = max(last_page, int(page.group(1)))
        match = _DETAIL_HREF.match(href)
        if not match or match.group(1) in seen:
            continue
        number, slug = match.group(1), match.group(2) or ""
        card = _card_of(link, number)
        if not re.search(r"Filed\b|\[\s*Class|Proprietor|Class\s*:?\s*\d", _text(card)):
            continue  # a link to a mark somewhere else on the page, not a result
        fields = _card_fields(card, number, slug, href)
        if not fields["name"]:
            logger.warning("QuickCompany result %s has no readable name", number)
            continue
        seen.add(number)
        cards.append(fields)

    body = soup.get_text(" ", strip=True)
    count = re.search(r"([\d,]+)\s+results?\s+for\b", body) or re.search(r"([\d,]+)\s+(?:trademarks?|applications?)\s+found", body, re.I)
    total = int(count.group(1).replace(",", "")) if count else None
    nothing = total == 0 or bool(re.search(r"No trademarks found", body, re.I))
    return {"cards": cards, "total": 0 if nothing and not cards else total,
            "last_page": last_page or None, "recognised": bool(cards) or nothing}


def find_detail_path(html: str, app_number: str) -> Optional[str]:
    """The address of one mark's own page, as linked from a search for its application number."""
    for link in BeautifulSoup(html or "", "lxml").find_all("a", href=True):
        match = _DETAIL_HREF.match(link["href"])
        if match and match.group(1) == str(app_number).strip():
            return link["href"]
    return None


# ── One mark's page ──────────────────────────────────────────────────────────

_LABELS = {
    "application id": "application_number", "application number": "application_number",
    "status": "status", "date of application": "filing_date", "filing date": "filing_date",
    "date of registration": "registration_date", "registration date": "registration_date",
    "classes": "class_number", "class": "class_number", "type": "mark_type", "proprietor": "proprietor",
    "agent": "attorney", "attorney": "attorney", "state": "state", "filing mode": "filing_mode",
    "ip office": "ip_office", "used since": "used_since", "valid / upto": "valid_upto",
    "valid upto": "valid_upto", "valid / up to": "valid_upto",
}


def _labelled_values(soup) -> Dict[str, Any]:
    """label → the element that follows it, for every "Label / value" pair on the page."""
    found: Dict[str, Any] = {}
    for el in soup.find_all(["div", "span", "dt", "th", "td", "strong", "h3", "h4", "p", "b", "label"]):
        key = _LABELS.get(_text(el).lower().rstrip(":"))
        if not key or key in found:
            continue
        value = el.find_next_sibling(True)
        if value is None and el.parent is not None:
            value = el.parent.find_next_sibling(True)
        if value is not None and _text(value):
            found[key] = value
    return found


def parse_detail_page(html: str, app_number: str) -> Optional[Dict[str, Any]]:
    """The mark's details, or None when the page is not the page of this application number."""
    soup = BeautifulSoup(html or "", "lxml")
    values = _labelled_values(soup)
    number = str(app_number).strip()
    shown = re.sub(r"\D", "", _text(values["application_number"])) if "application_number" in values else ""
    if "status" not in values or (shown and shown != number):
        return None

    def get(key: str) -> str:
        return _text(values[key]) if key in values else ""

    def name_and_address(key: str):
        if key not in values:
            return "", ""
        parts = [" ".join(s.split()) for s in values[key].stripped_strings]
        parts = [p for p in parts if p]
        return (parts[0], " ".join(parts[1:])) if parts else ("", "")

    proprietor, address = name_and_address("proprietor")
    attorney, _ = name_and_address("attorney")

    heading = soup.find("h1")
    word_mark = " ".join(heading.get_text(" ").split()) if heading else ""
    if proprietor and word_mark.lower().endswith(proprietor.lower()):
        word_mark = word_mark[: -len(proprietor)].rstrip(" –—-")
    elif " – " in word_mark:
        word_mark = word_mark.rsplit(" – ", 1)[0]

    goods: List[str] = []
    title = next((h for h in soup.find_all(re.compile(r"^h[2-4]$"))
                  if re.match(r"goods\s*(&|and)\s*services", _text(h), re.I)), None)
    if title is not None:
        for el in title.find_all_next(["p", "h2"]):
            if el.name == "h2":
                break
            line = re.sub(r"^(Class\s+\d+)\s+", r"\1: ", _text(el))
            if line:
                goods.append(line)

    image = ""
    for img in soup.find_all("img"):
        if "device mark" in (img.get("alt") or "").lower() and img.get("src") and not img["src"].startswith("data:"):
            image = urljoin(BASE_URL, img["src"])
            break

    documents: List[Dict[str, str]] = []
    for row in soup.find_all(["div", "tr", "li"]):
        cells = row.find_all(True, recursive=False)
        if len(cells) < 3 or not re.fullmatch(r"\d{1,3}", _text(cells[0])) or not re.fullmatch(_DATE, _text(cells[-1])):
            continue
        link = row.find("a", href=True)
        documents.append({"name": " ".join(_text(c) for c in cells[1:-1]).strip(), "date": _text(cells[-1]),
                          "pdf_link": urljoin(BASE_URL, link["href"]) if link else ""})

    notice = next((d for d in documents if re.search(r"notice|hearing", d["name"], re.I)), None)
    class_no = re.search(r"\d+", get("class_number"))
    return {
        "application_number": number,
        "word_mark": word_mark,
        "tm_status_raw": get("status"),
        "class_number": class_no.group(0) if class_no else "",
        "proprietor": proprietor,
        "applicant_name": proprietor,
        "filing_date": get("filing_date"),
        "registration_date": get("registration_date"),
        "valid_upto": get("valid_upto"),
        "goods_and_services": "; ".join(goods),
        "address": address,
        "trademark_image_url": image,
        "state": get("state"),
        "ip_office": get("ip_office"),
        "filing_mode": get("filing_mode"),
        "used_since": get("used_since"),
        "mark_type": get("mark_type"),
        "attorney": attorney,
        "documents": documents,
        "hearings": {"date": notice["date"], "officer": ""} if notice else None,
        "scrape_source": "quickcompany",
    }
