"""The draft of Form MGT-7A (abridged annual return), set out as the MCA form is.

Where everything stands is in eform_specs/mgt7a.json, measured on the form; this file only says what goes in each
place. What it shares with Form MGT-7 comes from roc_eform_mgt7. Black is what the papers or the person said, highlighted yellow was
worked out or assumed, `__________` is still needed, an empty box does not apply.
"""
from __future__ import annotations

import re
from datetime import date
from typing import Any, Dict, List

from backend import eform_sheet
from backend.roc_aoc4_forms import _Accounts, _day, _num, _typed, ans, marked
from backend.roc_compliance_text import BLANK
from backend.roc_eform_mgt7 import CRORE, annual_values, sheet
from backend.roc_mgt_forms import _attendance, _capital, _count

FORMS = ("mgt7a_form",)
SETUP = {"margins": "eform", "page_no": [522.0, 778.8]}


def mgt7a_form(d: Dict[str, Any]) -> str:
    out, lists = annual_values(d)
    acc = _Accounts(d)
    c = _capital(d, acc)
    agm = d["agm"]
    held = bool(agm) and _day(agm) is not None and _day(agm) <= date.today()
    opc = bool(re.search(r"\bOPC\b|ONE PERSON", d["name"]))
    members = str(len(d["members"])) if d["members"] else ""
    typed = lambda key: str(d["aoc"].get(key, "") or "").strip()
    nil = lambda key: typed(key).lower() in ("", "nil", "-", "0", "no", "none")

    def put(name: str, fields: str, values: List[str]) -> None:
        out.update({f"{name}.{f}": x for f, x in zip(fields.split(), values)})

    # ── the company ──
    out.update({"class": ans("One Person Company" if opc else "Private", not opc),
                "subcategory": _typed(d, "company_subcategory", "Non-government company"),
                "holding_count": _typed(d, "associates", "0")})
    out["filed_opc"] = "◉" if opc else "○"
    out["filed_small"] = "○" if opc else marked("◉")                       # small is taken for granted: shown in highlighted yellow
    if opc:
        out["agm_due"] = ""

    # ── share capital, in whole numbers as this form prints them ──
    count = [_count(c["auth_shares"])] + [_count(c["shares"], c["agrees"])] * 3
    exact = lambda value, sure=True: BLANK if value is None else ans(f"{value:.2f}", sure)
    put("eq", "auth_n iss_n sub_n paid_n", count)
    put("eq", "auth_a iss_a sub_a paid_a", [exact(c["authorised"])] + [exact(c["paid"])] * 3)
    put("pref", "auth_n iss_n sub_n paid_n", [marked("0")] * 4)

    # ── how the paid-up capital moved ──
    rise = c["paid"] - c["before"] if c["paid"] is not None and c["before"] is not None else None
    same = rise is not None and abs(rise) < 0.5
    each = c["face"]

    def moved(name: str, value: Any, sure: bool, two: bool = True) -> None:
        shown = (lambda x: exact(x, sure)) if two else (lambda x: _count(x, sure))
        shares = value / each if value is not None and each else None
        put(name, "s n a", [shown(shares), shown(value), shown(value)])

    moved("abeg", c["before"], True, False)
    moved("ainc", max(rise, 0) if rise is not None else None, same)
    moved("adec", max(0, -rise) if rise is not None else None, same)
    moved("aend", c["paid"], c["agrees"])
    out.update({"ainc.x": ans("0"), "adec.x": ans("0")})
    for name in ("arights", "abonus", "aprivate", "aesop", "asweat", "apconv", "adconv", "aoth", "abuyback", "aforfeit",
                 "areduce", "adecoth"):
        put(name, "s n a", [ans("0") if same or c["first"] else BLANK] * 3)
    for name in ("apbeg", "apissue", "apreissue", "apincoth", "apredeem", "apforfeit", "apreduce", "apdecoth"):
        put(name, "s n a", [marked("0")] * 3)
    for name in ("apinc", "apdec"):
        put(name, "s n a x", [marked("0.00")] * 3 + [marked("0")])
    put("apend", "s n a", [marked("0.00")] * 3)
    if c["first"]:
        moved("aoth", rise, same, False)
    out.update({"aoth_name": "Subscribers to the Memorandum" if c["first"] and rise else "NIL",
                "adecoth_name": "NIL", "apincoth_name": "NIL", "apdecoth_name": "NIL",
                "holders_total": ans(members) if members else BLANK})

    # ── meetings and attendance ──
    if opc:                                     # a one person company holds no general meetings
        out["mm_count"] = marked("0")
        out.update({f"mm0.{key}": "" for key in ("type", "date", "there", "came", "percent")})
    attendance = _attendance(d)
    meetings = attendance["meetings"]

    def share(came: int, there: int) -> str:
        return BLANK if not there else ans(f"{came * 100 / there:.2f}".rstrip("0").rstrip("."))

    for i, (_day_of, there, came) in enumerate(meetings):
        out[f"meet{i}.percent"] = share(came, there)
    for i, person in enumerate(d["people"]):
        there, came = attendance["people"][person["name"]] if meetings else ("", "")
        put(f"att{i}", "sn din name bh bc bp agm",
            [str(i + 1), ans(person["din"]), ans(person["name"]), ans(str(there)), ans(str(came)),
             share(came, there) if meetings else BLANK, marked("Yes") if held else BLANK])

    # ── pay, attachments ──
    paid = "" if nil("remuneration") else ans(typed("remuneration"))
    turnover = _num((d["fin"] or {}).get("revenue"))
    needs = (c["paid"] or 0) >= 10 * CRORE or (turnover or 0) >= 50 * CRORE
    out.update({"rem_md": BLANK if paid else marked("0"), "rem_other": BLANK if paid else marked("0"), "rem_text": paid,
                "attach_list": "List of shareholders",
                "attach_other": marked("Form MGT-8: certificate of a company secretary in practice") if needs else ""})

    lists["mmeets"] = 1 if opc else lists["mmeets"]
    return eform_sheet.render(sheet("mgt7a"), out, lists)
