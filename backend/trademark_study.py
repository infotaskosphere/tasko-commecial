"""The four-step trademark search report: which other forms of a name are searched, and how each mark found is judged.

One name is searched per call (search_name). Judging (assess) is worked out again from the saved record each time,
so nothing here depends on the page it is shown on. The report's wording is in trademark_study_pages.py and the
Word / PDF files in trademark_study_files.py.
"""
from __future__ import annotations

import asyncio
import logging
import re
from typing import Any, Dict, List, Optional, Tuple

import httpx

from backend import scraper
from backend.quickcompany_pages import parse_detail_page
from backend.report_engine import _norm, _phonetic_match, _similarity, status_kind
from backend.trademark_sources import availability_search

logger = logging.getLogger(__name__)

KINDS = ("sound", "spelling", "joined")            # the checks that search other forms of the name
CHECKS = KINDS + ("containing",)
PER_KIND = 3                                       # other forms searched for each check
VARIANT_CLASSES = 3                                # more classes than this: each other form is searched in all classes
AT_ONCE = 3                                        # pages of the other forms read at the same time
DETAILS = 8                                        # conflicts whose own page is read for address, use and goods
EXTRA_MARKS = 120                                  # marks outside the chosen classes kept with the saved report
RISK_ORDER = {"High": 0, "Medium": 1, "Low": 2}
TYPE_ORDER = {"exact": 0, "joined": 1, "sound": 2, "spelling": 3, "containing": 4, "similar": 5, "weak": 6}
TYPE_LABEL = {"exact": "Same name", "joined": "Same name, written differently", "sound": "Sounds alike", "spelling": "Spelling variant",
              "containing": "Contains the name", "similar": "Looks similar", "weak": "Distant"}

# ── other forms of a name ──────────────────────────────────────────────────────

# how the same sound is commonly written; a form is kept only if it still sounds like the name
_SOUND_SWAPS = [("i", "y"), ("i", "ee"), ("ee", "i"), ("y", "i"), ("s", "z"), ("z", "s"), ("ph", "f"), ("f", "ph"), ("ck", "k"),
                ("c", "k"), ("k", "c"), ("q", "k"), ("oo", "u"), ("u", "oo"), ("x", "ks"), ("ks", "x"), ("v", "w"), ("w", "v"),
                ("ai", "ay"), ("ay", "ai"), ("th", "t"), ("j", "g"), ("er", "ar"), ("a", "aa"), ("aa", "a")]
_ENDINGS = ("tech", "mart", "care", "foods", "food", "soft", "kart", "cart", "labs", "wear", "life", "world", "zone",
            "point", "craft", "bazaar", "ware", "house", "india", "plus", "shop", "farm", "fresh", "herbal", "agro")


def _swaps(base: str) -> List[str]:
    out = []
    for old, new in _SOUND_SWAPS:
        at = base.rfind(old)
        if at >= 0:                                 # the later letter first: names are usually told apart at the start
            out.append(base[:at] + new + base[at + len(old):])
    return out


def _sound_forms(base: str) -> List[str]:
    return [f for f in _swaps(base) if f != base and _phonetic_match(base, f)]


def _spelling_forms(base: str) -> List[str]:
    out = []
    doubled = re.search(r"([a-z])\1", base)
    if doubled:
        out.append(base[:doubled.start()] + base[doubled.end() - 1:])
    single = None if doubled else re.search(r"(?<=[aeiou])([lmnprst])(?=[aeiou])", base)
    if single:
        out.append(base[:single.end()] + base[single.start():])
    if base.endswith("a"):
        out.append(base + "h")
    elif base.endswith("ah"):
        out.append(base[:-1])
    if base.endswith("e") and len(base) > 4:
        out.append(base[:-1])
    elif not base.endswith(("a", "e")):
        out.append(base + "e")
    vowel = re.search(r"[aeiou](?=[^aeiou]+[aeiou]?$)", base)
    if vowel:
        swap = {"a": "e", "e": "a", "i": "e", "o": "a", "u": "o"}[vowel.group(0)]
        out.append(base[:vowel.start()] + swap + base[vowel.end():])
    return out


def _joined_forms(text: str) -> List[str]:
    """Joined or split words and the plural (or singular) of the name."""
    words = [w for w in re.split(r"[\s\-_.&]+", text) if w]
    out = []
    if len(words) > 1:
        out.append("".join(words))
    else:
        word = words[0] if words else ""
        for end in _ENDINGS:
            if word.endswith(end) and len(word) - len(end) >= 3:
                out.append(f"{word[:-len(end)]} {end}")
                break
    if text.endswith("s") and len(text) > 4:
        out.append(text[:-1])
    elif text.endswith(("x", "ch", "sh")):
        out.append(text + "es")
    else:
        out.append(text + "s")
    return out


def other_forms(name: str, checks: List[str]) -> List[Dict[str, str]]:
    """[{"kind", "form"}] — the other ways of writing the name that the chosen checks search for."""
    text = " ".join((name or "").lower().split())
    base = re.sub(r"[^a-z0-9 ]", "", text).strip()
    if len(base) < 3:
        return []
    # in "Demora Foods" it is "demora" that tells the mark apart: other spellings of "foods" find nothing useful
    words = base.split()
    own = max((w for w in words if w not in _ENDINGS and len(w) >= 3), key=len, default=base) if len(words) > 1 else base
    makers = {"sound": lambda: _sound_forms(own), "spelling": lambda: _spelling_forms(own), "joined": lambda: _joined_forms(base)}
    seen = {base, own}
    out: List[Dict[str, str]] = []
    for kind in KINDS:
        if kind not in checks:
            continue
        taken = 0
        for form in makers[kind]():
            form = form.strip()
            if len(form) < 3 or form in seen:
                continue
            seen.add(form)
            out.append({"kind": kind, "form": form})
            taken += 1
            if taken == PER_KIND:
                break
    return out


# ── judging a mark ─────────────────────────────────────────────────────────────

def mark_type(name: str, mark: str, forms: List[Dict[str, str]]) -> str:
    """How a registered or applied-for mark relates to the searched name."""
    q, h = _norm(name), _norm(mark)
    if not q or not h:
        return "weak"
    if q == h:
        return "exact" if len(name.split()) == len(mark.split()) else "joined"
    if h in (q + "s", q + "es") or q in (h + "s", h + "es"):
        return "joined"
    alike = _similarity(name, mark)
    if alike >= 0.6 and _phonetic_match(name, mark):
        return "sound"
    if alike >= 0.85:
        return "spelling"
    if q in h or (len(h) >= 4 and h in q):
        return "containing"
    words = [w for w in (_norm(w) for w in mark.split()) if len(w) >= 3]
    if len(name.split()) == 1:
        for word in words:                          # "SAMPLYNA GOLD" carries a word that sounds like the name
            if _similarity(q, word) >= 0.6 and _phonetic_match(q, word):
                return "sound"
    for kind in KINDS:
        if any(f["kind"] == kind and _norm(f["form"]) in h for f in forms):
            return "containing" if kind == "joined" else kind
    return "similar" if alike >= 0.75 else "weak"


def mark_risk(kind: str, status: str, in_class: bool, alike: float) -> str:
    """High / Medium / Low. A status that cannot be read is treated as a live mark: in doubt, it stays red."""
    if kind == "weak" or status_kind(status) == "dead":
        return "Low"
    if kind in ("exact", "joined"):
        return "High" if in_class else "Medium"
    if not in_class:
        return "Low"
    if kind == "sound":
        return "High"
    if kind == "spelling":
        return "High" if alike >= 0.9 else "Medium"
    return "Medium"


def _slim(row: Dict[str, Any]) -> Dict[str, Any]:
    keep = ("application_id", "name", "applicant", "status", "class", "filing_date", "detail_url", "mark_image_url", "mark_type", "found_in",
            "found_by")
    out = {k: row.get(k) for k in keep if row.get(k) not in (None, "")}
    if isinstance(row.get("description"), str):
        out["description"] = row["description"][:300]
    return out


def judge_rows(name: str, rows: List[Dict[str, Any]], classes: List[int], forms: List[Dict[str, str]],
               checks: List[str]) -> List[Dict[str, Any]]:
    """Every mark with its type and risk, the most serious first."""
    out = []
    seen = set()
    for row in rows:
        number = str(row.get("application_id") or "")
        if number and number in seen:
            continue
        seen.add(number)
        kind = mark_type(name, str(row.get("name") or ""), forms)
        if kind == "containing" and "containing" not in checks:
            kind = "weak"
        in_class = not classes or row.get("class") is None or row.get("class") in classes
        alike = _similarity(name, str(row.get("name") or ""))
        out.append({**_slim(row), "application_id": number, "type": kind, "type_label": TYPE_LABEL[kind], "in_class": in_class,
                    "similarity": round(alike * 100), "live": status_kind(row.get("status")),
                    "risk": mark_risk(kind, str(row.get("status") or ""), in_class, alike)})
    out.sort(key=lambda m: (RISK_ORDER[m["risk"]], not m["in_class"], TYPE_ORDER[m["type"]], m["live"] == "dead", -m["similarity"]))
    return out


def verdict_of(marks: List[Dict[str, Any]], incomplete: bool, nothing_read: bool) -> str:
    """high / medium / low / unchecked, from the marks that are used in the report."""
    if any(m["risk"] == "High" for m in marks):
        return "high"
    if nothing_read:
        return "unchecked"
    if incomplete or any(m["risk"] == "Medium" for m in marks):
        return "medium"
    return "low"


def assess(report: Dict[str, Any], choices: Optional[Dict[str, Dict[str, Any]]] = None) -> Dict[str, Any]:
    """One saved name as the report sees it. `choices` are the person's own calls, by application number:
    {"use": False} leaves a mark out, {"risk": "Low"} changes its rating, {"note": "…"} adds a remark."""
    study = report.get("study") or {}
    name = str(report.get("query") or "")
    classes = [int(c) for c in study.get("classes") or []]
    checks = study.get("checks") or list(CHECKS)
    forms = study.get("forms") or []
    rows = list(report.get("all_results") or []) + list(study.get("extra") or [])
    found_by = study.get("found_by") or {}
    rows = [{**r, "found_by": found_by.get(str(r.get("application_id")))} for r in rows]
    marks = judge_rows(name, rows, classes, forms, checks)
    details = study.get("details") or {}
    choices = choices or {}
    used, left_out = [], 0
    for mark in marks:
        own = choices.get(mark["application_id"]) or {}
        mark["detail"] = details.get(mark["application_id"])
        mark["use"] = own.get("use") is not False
        mark["found_risk"] = mark["risk"]
        if own.get("risk") in RISK_ORDER:
            mark["risk"] = own["risk"]
        mark["note"] = " ".join(str(own.get("note") or "").split())[:400]
        if mark["use"]:
            used.append(mark)
        elif mark["found_risk"] != "Low":
            left_out += 1
    used.sort(key=lambda m: (RISK_ORDER[m["risk"]], not m["in_class"], TYPE_ORDER[m["type"]], m["live"] == "dead", -m["similarity"]))
    truncated = bool(report.get("truncated"))                  # the source lists only its top matches
    incomplete = bool(study.get("unread")) or bool(report.get("search_incomplete")) or truncated
    nothing_read = bool(study.get("nothing_read"))
    close = [m for m in used if m["type"] != "weak"]
    counts = {"exact": sum(m["type"] == "exact" for m in close), "sound": sum(m["type"] == "sound" for m in close),
              "spelling": sum(m["type"] in ("spelling", "joined") for m in close),
              "containing": sum(m["type"] in ("containing", "similar") for m in close), "all": len(marks)}
    return {"name": name, "classes": classes, "checks": checks, "forms": forms, "marks": marks, "used": used,
            "conflicts": [m for m in used if m["risk"] != "Low"], "left_out": left_out, "counts": counts,
            "incomplete": incomplete, "truncated": truncated, "unread": study.get("unread") or [], "nothing_read": nothing_read,
            "search_failed": bool(report.get("search_incomplete")),
            "sources": study.get("sources") or ["quickcompany.in"], "searched_on": study.get("searched_on") or "",
            "verdict": verdict_of(used, incomplete, nothing_read)}


# ── searching ──────────────────────────────────────────────────────────────────

async def _first_page(client: httpx.AsyncClient, form: str, cls: Optional[int], gate: asyncio.Semaphore) -> Tuple[List[Dict], bool]:
    """The first result page of one form: (marks, read). Read is False when the page could not be had."""
    async with gate:
        failed: List[Dict] = []
        token = scraper._FAILED_PAGES.set(failed)
        try:
            found, _total, _read = await scraper._scrape_all_pages(client, form, 30.0, class_filter=cls, max_pages=1)
        except Exception as exc:                    # one form not read must not lose the whole search
            logger.warning("trademark form %r could not be searched: %s", form, exc)
            return [], False
        finally:
            scraper._FAILED_PAGES.reset(token)
        await asyncio.sleep(scraper.PAGE_DELAY)
        return found, not failed


async def _search_forms(name: str, forms: List[Dict[str, str]], classes: List[int]) -> Tuple[List[Dict], List[str]]:
    """Marks found under the other forms, and the forms that could not be read."""
    if not forms:
        return [], []
    scopes: List[Optional[int]] = list(classes) if 0 < len(classes) <= VARIANT_CLASSES else [None]
    gate = asyncio.Semaphore(AT_ONCE)
    async with httpx.AsyncClient(timeout=30.0, follow_redirects=True) as client:
        jobs = [(f, cls) for f in forms for cls in scopes]
        answers = await asyncio.gather(*[_first_page(client, f["form"], cls, gate) for f, cls in jobs])
    rows: List[Dict] = []
    unread: List[str] = []
    for (form, _cls), (found, read) in zip(jobs, answers):
        if not read and form["form"] not in unread:
            unread.append(form["form"])
        for card in found:
            related = _norm(form["form"]) in _norm(card.get("name")) or mark_type(name, str(card.get("name") or ""), []) != "weak"
            if related:
                rows.append({**card, "found_by": form["kind"]})
    return rows, unread


async def _read_details(marks: List[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    """Address, date of use, goods and validity from the mark's own page, for the most serious conflicts."""
    wanted = [m for m in marks if m["risk"] != "Low" and str(m.get("detail_url") or "").startswith(scraper.BASE_URL + "/")][:DETAILS]
    if not wanted:
        return {}
    gate = asyncio.Semaphore(AT_ONCE)
    out: Dict[str, Dict[str, Any]] = {}

    async def one(client: httpx.AsyncClient, mark: Dict[str, Any]) -> None:
        async with gate:
            try:
                page = await client.get(mark["detail_url"], headers=scraper.HEADERS, timeout=25.0)
                if page.status_code != 200 or not str(page.url).startswith(scraper.BASE_URL + "/"):
                    return
                data = await asyncio.to_thread(parse_detail_page, page.text, mark["application_id"])
            except Exception as exc:                # the report goes on without this mark's extra details
                logger.info("trademark detail %s not read: %s", mark["application_id"], exc)
                return
            finally:
                await asyncio.sleep(scraper.PAGE_DELAY)
            if not data:
                return
            keep = ("address", "used_since", "valid_upto", "registration_date", "goods_and_services", "attorney", "proprietor")
            out[mark["application_id"]] = {k: str(data[k])[:600] for k in keep if data.get(k)}

    async with httpx.AsyncClient(follow_redirects=True) as client:
        await asyncio.gather(*[one(client, m) for m in wanted])
    return out


_IDEA_ENDINGS = ("vera", "ora", "ivo", "exa", "ovia", "ana", "iq", "uno")


async def suggest_alternatives(name: str, wanted: int = 4) -> List[str]:
    """A few other names, each checked against the first page of results: nothing identical or like-sounding there."""
    words = [w for w in re.sub(r"[^a-z0-9 ]", "", name.lower()).split() if w not in _ENDINGS]
    stem = re.match(r"[^aeiou]*[aeiou]+[^aeiou]?", max(words, key=len) if words else "")
    if not stem or len(stem.group(0)) < 2:
        return []
    ideas = [stem.group(0) + end for end in _IDEA_ENDINGS]
    ideas = [i for i in ideas if i != _norm(name)][:wanted + 2]
    gate = asyncio.Semaphore(AT_ONCE)
    async with httpx.AsyncClient(timeout=30.0, follow_redirects=True) as client:
        answers = await asyncio.gather(*[_first_page(client, idea, None, gate) for idea in ideas])
    free = [idea for idea, (found, read) in zip(ideas, answers)
            if read and not any(mark_type(idea, str(c.get("name") or ""), []) in ("exact", "joined", "sound") for c in found)]
    return [i.capitalize() for i in free[:wanted]]


async def search_name(name: str, classes: List[int], checks: List[str], reserve: int = 0) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """Search one name and its other forms. Returns (scraped, study): `scraped` is what report_engine.build_report
    takes, `study` is what assess() needs on top of the report."""
    scraped = await availability_search(name, class_filters=classes or None, reserve=reserve)
    results = list(scraped.get("results") or [])
    nothing_read = not results and not scraped.get("complete", True)
    forms = other_forms(name, checks)
    more, unread = await _search_forms(name, forms, classes)
    known = {str(r.get("application_id")) for r in results}
    found_by: Dict[str, str] = {}
    for row in more:
        number = str(row.get("application_id") or "")
        if number and number not in known:
            known.add(number)
            results.append(row)
            found_by[number] = row["found_by"]
    scraped["results"] = results
    marks = judge_rows(name, results, classes, forms, checks)
    details = await _read_details(marks)
    # the saved report keeps only the chosen classes; keep the marks it would drop that still matter
    extra = [_slim(m) for m in marks if (not m["in_class"] or m.get("class") is None) and m["type"] != "weak"][:EXTRA_MARKS]
    study = {"classes": classes, "checks": checks, "forms": forms, "unread": unread, "nothing_read": nothing_read,
             "found_by": found_by, "details": details, "extra": extra, "sources": scraped.get("sources") or ["quickcompany.in"]}
    return scraped, study
