"""
databridge_checks.py - two checks on what Databridge has read: does the GST type fit the place of supply, and is an
invoice missing from the client's own number series. Plain functions, no database and no web server.
"""
from __future__ import annotations

import re
from typing import Any, Dict, Iterable, List, Optional, Tuple

from backend.databridge_tally import r2
from backend.purchase_exports import GST_STATE_NAMES

# ---------------------------------------------------------------------------- place of supply and GST type


def _plain(text: Any) -> str:
    return re.sub(r"[^a-z]+", " ", str(text or "").lower().replace("&", " and ")).strip()


_OTHER_NAMES = {"orissa": "21", "uttaranchal": "05", "pondicherry": "34", "daman and diu": "26", "dadra and nagar haveli": "26", "new delhi": "07",
                "chattisgarh": "22", "telengana": "36", "tamilnadu": "33", "j and k": "01"}


def state_code(text: Any) -> str:
    """"Gujarat", "24-Gujarat", "Gujarat (24)", "24" or a GSTIN -> "24". "" when no state can be told from it."""
    raw = str(text or "").strip()
    name = f" {_plain(raw)} "
    known = [(_plain(n), c) for c, n in GST_STATE_NAMES.items()] + list(_OTHER_NAMES.items())
    hits = [(len(n), c) for n, c in known if n and f" {n} " in name]
    if hits:
        return max(hits)[1]
    m = re.match(r"^\(?0?(\d{1,2})(?!\d)", raw) or re.match(r"^(\d{2})[A-Z]{5}\d{4}[A-Z]", raw.upper())
    code = m.group(1).zfill(2) if m else ""
    return code if code in GST_STATE_NAMES else ""


def gst_type_problem(doc: Dict[str, Any], own_gstin: str = "") -> Optional[Dict[str, str]]:
    """A warning when the state printed as place of supply calls for the other kind of GST than the one charged.

    The seller is the client on a sales bill and the party on a purchase bill. Says nothing when either state is unknown
    or no GST is charged.
    """
    seller = state_code(own_gstin or doc.get("own_state")) if doc.get("kind") == "sales" else state_code(doc.get("party_gstin"))
    place = state_code(doc.get("place_of_supply"))
    local, inter = r2(doc.get("cgst")) + r2(doc.get("sgst")), r2(doc.get("igst"))
    if not seller or not place or (local > 0) == (inter > 0):
        return None
    where = GST_STATE_NAMES.get(place, place)
    if place == seller and inter > 0:
        text = f"Place of supply is {where}, the seller's own state, so CGST + SGST is expected, but IGST is charged."
    elif place != seller and local > 0:
        text = f"Place of supply is {where} and the seller is in {GST_STATE_NAMES.get(seller, seller)}, so IGST is expected, but CGST + SGST is charged."
    else:
        return None
    return {"field": "place_of_supply", "code": "pos_gst_mismatch", "severity": "warn", "message": text + " One of the two is wrong on the bill, or was misread."}


# ---------------------------------------------------------------------------- missing numbers in a series

FAR_APART = 200                 # numbers further apart than this are two series, not hundreds of missing bills


def split_number(number: Any, fy: str) -> Optional[Tuple[str, int, str, str]]:
    """"INV-2627-033" -> ("INV-2627-", 33, "", "033"); "041/26-27" -> ("", 41, "/26-27", "041"): the year is not the counter."""
    text = re.sub(r"\s+", "", str(number or "")).upper()
    m = re.match(r"(\d{4})-(\d{2})$", fy or "")
    tail = ""
    if m:
        a, b = m.group(1), m.group(2)
        years = "|".join(re.escape(y) for y in (f"{a}-{a[:2]}{b}", f"{a}-{b}", f"{a[2:]}-{b}", f"{a}{b}", f"{a[2:]}{b}", f"{a}/{b}", f"{a[2:]}/{b}"))
        end = re.search(rf"(?<=\d)([-/_.]?[A-Z]*[-/_.(]+(?:FY)?(?:{years})\)?)$", text)
        if end:
            text, tail = text[:end.start()], end.group(1)
    got = re.match(r"^(.*?)(\d{1,9})([^\d]{0,4})$", text)
    return (got.group(1), int(got.group(2)), got.group(3) + tail, got.group(2)) if got else None


def missing_numbers(numbers: Iterable[Any], fy: str) -> List[Dict[str, Any]]:
    """The series with holes: [{"series", "first", "last", "found", "count", "missing": [{"from", "to", "count"}]}].
    Only what lies between two numbers that are there is called missing."""
    groups: Dict[Tuple[str, str], Dict[int, str]] = {}
    for n in numbers:
        got = split_number(n, fy)
        if got:
            groups.setdefault((got[0], got[2]), {}).setdefault(got[1], got[3])
    out: List[Dict[str, Any]] = []
    for (before, after), have in sorted(groups.items()):
        values = sorted(have)
        width = max((len(t) for t in have.values() if t.startswith("0")), default=0)       # 031 is written with three digits, 31 is not
        show = lambda v: f"{before}{str(v).zfill(width)}{after}"                            # noqa: E731,B023
        holes = [(a + 1, b - 1) for a, b in zip(values, values[1:]) if 1 < b - a <= FAR_APART]
        if holes:
            out.append({"series": f"{before}…{after}", "first": show(values[0]), "last": show(values[-1]), "found": len(values),
                        "count": sum(b - a + 1 for a, b in holes), "missing": [{"from": show(a), "to": show(b), "count": b - a + 1} for a, b in holes]})
    return out
