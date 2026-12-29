"""The draft of Form MGT-7 (annual return), set out as the MCA form is.

Where everything stands is in eform_specs/mgt7.json, measured on the form; this file only says what goes in each
place. Black is what the papers or the person said, highlighted yellow was worked out or assumed, `__________` is still needed, an
empty box does not apply. The emblem, the Registrar's number and date, and the signatures are left blank.
"""
from __future__ import annotations

import json
import re
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List

from backend import eform_sheet
from backend.roc_aoc4_forms import _Accounts, _day, _fig, _net_worth, _num, _slash, _typed, ans, marked
from backend.roc_compliance_text import BLANK, v
from backend.roc_mgt_forms import (_BODY, _attendance, _capital, _changes, _class_of, _count, _holding, _holding_of,
                                   _percent, _public, _sides)

FORMS = ("mgt7_form",)
SETUP = {"margins": "eform", "page_no": [522.0, 778.8]}
CRORE = 10_000_000


@lru_cache(maxsize=4)
def sheet(name: str) -> Dict[str, Any]:
    """A measured form (see eform_sheet)."""
    return json.loads((Path(__file__).parent / "eform_specs" / f"{name}.json").read_text(encoding="utf-8"))


def mgt7_form(d: Dict[str, Any]) -> str:
    values, lists = annual_values(d)
    return eform_sheet.render(sheet("mgt7"), values, lists)


def annual_values(d: Dict[str, Any]):
    """What goes in each place of an annual return, and how long its lists are (Form MGT-7A takes these too)."""
    acc = _Accounts(d)
    details, signer, certifier = d["details"], d["sign1"], d["certifier"]
    c = _capital(d, acc)
    fy_end = int(d["year_end"][-4:])
    start = date(fy_end - 1, 4, 1)
    agm = d["agm"]
    held = bool(agm) and _day(agm) is not None and _day(agm) <= date.today()
    n_members = len(d["members"])
    members = str(n_members) if n_members else ""
    sides = _sides(d)
    turnover = _num((d["fin"] or {}).get("revenue"))
    worth = _net_worth(acc, 0)
    attendance = _attendance(d)
    meetings = attendance["meetings"]
    klass, klass_sure = _class_of(d)
    holding = _holding(d)
    changes = _changes(d, start)
    public = _public(d)
    bodies = sum(1 for m in d["members"] if _BODY.search(m["name"]))
    female = _num(d["aoc"].get("female_members"))
    male = None if female is None or not n_members else n_members - bodies - female
    needs_mgt8 = (c["paid"] or 0) >= 10 * CRORE or (turnover or 0) >= 50 * CRORE
    certified = needs_mgt8 or bool(d["aoc"].get("certify_mgt7"))
    typed = lambda key: str(d["aoc"].get(key, "") or "").strip()
    given = lambda key: v(typed(key)) if typed(key) else ""          # a box only a typed answer fills
    nil = lambda key: typed(key).lower() in ("", "nil", "-", "0", "no", "none")
    out: Dict[str, str] = {}

    def put(name: str, fields: str, values: List[str]) -> None:
        out.update({f"{name}.{f}": x for f, x in zip(fields.split(), values)})

    def option(name: str, on: bool, sure: bool = True) -> None:
        picture = "◉" if on else "○"
        out[name] = picture if sure else marked(picture)

    # ── the company ──
    office = d["office"]
    out.update({
        "cin": ans(d["cin"]), "fy_from": ans(_slash(details.get("date_of_incorporation")) if d["first_year"] else f"01/04/{fy_end - 1}"),
        "fy_to": ans(d["year_end"]), "earlier_srn": given("earlier_srn"), "name_now": ans(d["name"]), "name_then": ans(d["name"]),
        "office_now": ans(office), "office_then": ans(office, False), "lat_now": _typed(d, "latitude"), "lat_then": _typed(d, "latitude"),
        "long_now": _typed(d, "longitude"), "long_then": _typed(d, "longitude"), "photo": marked("To attach"), "pan": ans(details.get("pan")),
        "email": ans(d["email"]), "phone": _typed(d, "telephone"), "website": given("website"),
        "doi": ans(_slash(details.get("date_of_incorporation"))), "class": ans(klass, klass_sure),
        "category": _typed(d, "company_category", "Company limited by shares"),
        "subcategory": _typed(d, "company_subcategory", "Indian Non-Government company"), "rta_count": _typed(d, "rta", "0"),
        "agm_date": ans(agm, held), "agm_due": ans(f"31/12/{fy_end}" if d["first_year"] else f"30/09/{fy_end}"), "gnl1_srn": given("gnl1_srn"),
        "extended_agm": given("extended_agm_date"), "agm_not_held": given("agm_not_held"),
    })
    revised = "revis" in typed("filing_type").lower()
    option("type_original", not revised)
    option("type_revised", revised)
    option("sharecap_yes", True, c["paid"] is not None)
    option("sharecap_no", False)
    private = klass.startswith("Private")
    option("listed_yes", False, klass_sure and private)
    option("listed_no", True, klass_sure and private)
    option("agm_yes", bool(agm) and held, held)
    option("agm_no", bool(agm) and not held, held)
    extended = typed("agm_extension").lower().startswith("y")
    option("ext_yes", extended)
    option("ext_no", not extended)

    # ── what it does, and the companies it is tied to ──
    activity = [typed(k) for k in ("activity_group", "activity_group_desc", "activity_code", "activity_desc", "activity_turnover")]
    out.update({"act_count": ans("1") if any(activity) else marked("1"), "act_sn": "1",
                **{k: ans(x) if x else BLANK for k, x in
                   zip(("act_group", "act_group_desc", "act_code", "act_desc", "act_turnover"), activity)},
                "holding_count": _typed(d, "associates", str(len(holding)))})
    for i, company in enumerate(holding):
        put(f"hold{i}", "sn cin name kind percent", [str(i + 1), _typed(d, "holding_cin"), ans(company["name"]), marked("Holding"),
                                                     ans(f"{company['percent']:.2f}", False)])

    # ── share capital ──
    exact = lambda value, sure=True: BLANK if value is None else ans(f"{value:.2f}", sure)
    count = [_count(c["auth_shares"])] + [_count(c["shares"], c["agrees"])] * 3
    amount = [_count(c["authorised"])] + [_count(c["paid"])] * 3
    face = _count(c["face"], False)
    put("eq", "auth_n iss_n sub_n paid_n", [exact(c["auth_shares"])] + [exact(c["shares"], c["agrees"])] * 3)
    put("eq", "auth_a iss_a sub_a paid_a", [exact(c["authorised"])] + [exact(c["paid"])] * 3)
    put("cls", "auth_n iss_n sub_n paid_n", count)
    put("face", "auth iss sub paid", [face] * 4)
    put("cls", "auth_a iss_a sub_a paid_a", amount)
    put("pref", "auth_n iss_n sub_n paid_n", [marked("0.00")] * 4)
    put("pref", "auth_a iss_a sub_a paid_a", [marked("0.00")] * 4)
    out.update({"eq_classes": ans("1", False), "share_class": _typed(d, "share_class", "EQUITY"), "pref_classes": marked("0"),
                "unclassified": marked("0")})

    # ── how the paid-up capital moved ──
    rise = c["paid"] - c["before"] if c["paid"] is not None and c["before"] is not None else None
    same = rise is not None and abs(rise) < 0.5
    each = c["face"]
    demat = _num(typed("demat_shares")) or 0.0

    def position(name: str, value: Any, sure: bool) -> None:
        shares = value / each if value is not None and each else None
        if shares is None:
            put(name, "p d t n a", [BLANK] * 5)
            return
        put(name, "p d t n a", [ans(_fig(shares - demat), sure), ans(_fig(demat), sure), ans(f"{shares:.2f}", sure),
                                ans(_fig(value), sure), ans(_fig(value), sure)])

    def movement(name: str, value: Any, premium: bool = True) -> None:
        shares = value / each if value is not None and each else None
        put(name, "p d t n a x", [exact(shares, same), ans("0.00") if same else BLANK, exact(shares, same), exact(value, same),
                                  exact(value, same), ans("0") if premium and same else ""])

    position("begin", c["before"], True)
    position("end", c["paid"], c["agrees"])
    movement("inc", max(rise, 0) if rise is not None else None)
    movement("dec", max(0, -rise) if rise is not None else None)
    none_came = same or c["first"]
    still = [ans("0") if none_came else BLANK] * 2 + [ans("0.00") if none_came else BLANK] + [ans("0") if none_came else BLANK] * 2
    for name in ("pub", "rights", "bonus", "private", "esop", "sweat", "pconv", "dconv", "gdr", "buyback", "forfeit", "reduce",
                 "decoth"):
        put(name, "p d t n a", still)
    put("incoth", "p d t", still[:3])
    out.update({"incoth_name": "NIL", "decoth_name": "NIL"})
    if c["first"] and rise:
        shares = rise / each if each else None
        put("incoth", "p d t", [exact(shares, same), ans("0.00"), exact(shares, same)])
        out["incoth_name"] = "Subscribers to the Memorandum"
    none = [marked("0")] * 2 + [marked("0.00")] + [marked("0")] * 2
    for name in ("pbegin", "pissue", "preissue", "predeem", "pforfeit", "preduce", "pdecoth"):
        put(name, "p d t n a", none)
    put("pincoth", "p d t", none[:3])
    put("pend", "p d t n a", [marked("0.00")] * 5)
    for name in ("pinc", "pdec"):
        put(name, "p d t n a x", [marked("0.00")] * 5 + [marked("0")])
    out.update({"pincoth_name": "NIL", "pdecoth_name": "NIL", "split_count": _typed(d, "stock_split", "0"), "isin": given("isin")})
    moved = not nil("transfers")
    out.update({"transfers_nil": "" if moved else "✓", "transfers_count": given("transfers") if moved else ""})

    # ── debentures and other securities ──
    out.update({"deb_nc": _typed(d, "debentures_nc", "0"), "deb_pc": marked("0"), "deb_fc": marked("0"), "securities": marked("0")})
    for name in ("debt_nc", "debt_pc", "debt_fc", "debt_total"):
        put(name, "open up down close", [marked("0.00")] * 4)
    out.update({"turnover": _count(turnover), "net_worth": _count(worth, acc.tallies[0])})

    # ── who holds the shares ──
    total_shares = sum(m["_n"] for m in d["members"])

    def holding_row(name: str, shares: float, sums: bool = False) -> None:
        if not d["members"]:
            put(name, "n p pn pp", [BLANK, BLANK, marked("0"), marked("0.00")])
            return
        percent = shares * 100 / total_shares if total_shares else 0.0
        put(name, "n p pn pp", [marked(f"{shares:.2f}" if sums else _fig(shares)), marked(f"{percent:.2f}"),
                                marked("0.00" if sums else "0"), marked("0" if sums else "0.00")])

    for prefix, total_name, side in (("pro", "protot", True), ("oth", "othtot", False)):
        by = {0: 0.0, 12: 0.0}
        for m in sides[side]:
            by[12 if _BODY.search(m["name"]) else 0] += m["_n"]
        for i in range(14):                                          # the form's thirteen kinds, and "others"
            holding_row(f"{prefix}{i}", by.get(i, 0.0))
        holding_row(total_name, sum(by.values()), True)
    promoters = ans(str(len(sides[True])), False) if members else BLANK
    others = ans(str(len(sides[False])), False) if members else BLANK
    out.update({"promoters": promoters, "others": others, "holders": ans(f"{n_members:.2f}") if members else BLANK,
                "female": _count(female), "male": _count(male, False), "trans": marked("0"),
                "bodies": ans(str(bodies), False) if n_members else BLANK, "holders_total": ans(f"{n_members:.2f}") if members else BLANK,
                "fii_count": "", "pro_begin": promoters, "pro_end": promoters, "mem_begin": others, "mem_end": others,
                "debh_begin": marked("0"), "debh_end": marked("0")})

    # ── the board ──
    new = {x["name"] for x in changes}
    promoter = [x for x in d["people"] if _holding_of(d, x["name"]) and x["name"] not in public]
    rest = [x for x in d["people"] if x not in promoter]

    def composition(row: int, group: List[Dict[str, Any]], known: bool = True) -> None:
        begun = sum(x["name"] not in new for x in group)
        share = sum(_holding_of(d, x["name"]) for x in group) * 100 / total_shares if total_shares else 0.0
        mark = (lambda t: marked(t)) if known else (lambda t: t)
        put(f"comp{row}", "eb nb ee ne ep np", [mark(str(begun)), "0", mark(str(len(group))), "0",
                                               mark(f"{share:.2f}" if group else "0.00"), "0"])

    composition(0, promoter)
    composition(1, rest)
    composition(2, rest)
    for row in (3, 4, 5, 6, 7, 8, 9):
        put(f"comp{row}", "eb nb ee ne ep np", ["0"] * 4 + (["0.00"] * 2 if row == 4 else ["0"] * 2))
    composition(10, d["people"], False)
    out["kmp_count"] = ans(str(len(d["people"])), False) if d["people"] else BLANK
    for i, person in enumerate(d["people"]):
        designation = person.get("designation")
        put(f"dirs{i}", "name din designation shares cessation",
            [ans(person["name"]), ans(person["din"]), ans(designation or "Director", bool(designation)),
             ans(_fig(_holding_of(d, person["name"])), bool(d["members"])), ""])
    if not d["people"]:
        put("dirs0", "name din designation shares", [BLANK] * 4)
    out["changes_count"] = ans(str(len(changes)), False)
    for i, person in enumerate(changes):
        designation = person.get("designation")
        put(f"changes{i}", "name din was when what",
            [ans(person["name"]), ans(person["din"]), ans(designation or "Director", bool(designation)), ans(person["appointed"]),
             marked("Appointment")])

    # ── meetings ──
    # the general meetings held in the year: last year's AGM, and any EGM
    previous = _slash(d["aoc"].get("previous_agm_date", ""))
    everyone = ans(members, False) if members else BLANK
    general = [] if d["first_year"] else [("ANNUAL GENERAL MEETING", ans(previous or f"30/09/{fy_end - 1}", bool(previous)))]
    general += [("EXTRA-ORDINARY GENERAL MEETING", ans(day)) for day in d.get("egms") or []]
    # a first year's only meetings are its EGMs; no meeting at all is left to be confirmed
    out["mm_count"] = ans(str(len(general)), bool(d.get("egms"))) if general else marked("0")
    for i, (kind, day) in enumerate(general):
        put(f"mm{i}", "type date there came percent", [kind, day, everyone, everyone, marked("100")])
    out.update({"board_count": ans(d["meeting_count"]), "committee_count": _typed(d, "committee_meetings", "0")})
    for i, (day, there, came) in enumerate(meetings):
        put(f"meet{i}", "sn date there came percent", [str(i + 1), ans(day), ans(str(there)), ans(str(came)), ans(_percent(came, there))])
    if not meetings:
        put("meet0", "sn date there came percent", ["1", BLANK, BLANK, BLANK, BLANK])
    out["agm_box"] = v(agm) if agm else BLANK
    for i, person in enumerate(d["people"]):
        there, came = attendance["people"][person["name"]] if meetings else ("", "")
        put(f"att{i}", "sn name bh bc bp ch cc cp agm",
            [str(i + 1), ans(person["name"]), ans(str(there)), ans(str(came)), ans(_percent(came, there)) if meetings else BLANK,
             marked("0"), marked("0"), marked("0"), marked("Yes") if held else BLANK])

    # ── pay, compliances, penalties ──
    out.update({"rem_nil": "✓" if nil("remuneration") else "", "rem_md": "" if nil("remuneration") else given("remuneration"),
                "rem_kmp": "", "rem_other": "", "pen_nil": "✓" if nil("penalties") else "",
                "pen_count": "" if nil("penalties") else given("penalties"), "comp_nil": "✓" if nil("compounding") else "",
                "comp_count": "" if nil("compounding") else given("compounding")})
    complied = not typed("compliances").lower().startswith("n")
    option("comply_yes", complied, bool(typed("compliances")))
    option("comply_no", not complied, bool(typed("compliances")))
    out.update({"compliance_reasons": "" if complied else given("compliances"), "holders_attached": ans(members) if members else BLANK,
                "attach_list": "Details of shareholder or debenture holder (Excel)", "attach_other": given("mgt_optional")})

    # ── certification and signing ──
    cert = (lambda x: ans(x)) if certified else (lambda x: "")
    # a company secretary countersigns this return whether or not Form MGT-8 is due (section 92(1))
    secretary = certified or bool(certifier.get("name") or certifier.get("mem_no"))
    signs = (lambda x: ans(x)) if secretary else (lambda x: "")
    out.update({"cert_company": v(d["name"]) if certified else "", "cert_year_end": v(d["year_end"]) if certified else "",
                "cert_sign": "", "cert_name": cert(certifier.get("name")), "cert_date": "", "cert_place": "",
                "cert_cop": cert(certifier.get("cp_no")), "designated_din": ans(signer.get("din"), False),
                "designated_name": ans(signer.get("name"), False), "res_no": _typed(d, "resolution_no"),
                "res_date": _typed(d, "resolution_date", agm), "designation": ans("Director" if signer.get("name") else ""),
                "sign_din": ans(signer.get("din")), "sign_mem": signs(certifier.get("mem_no")),
                "sign_cop": signs(certifier.get("cp_no")), "srn": "", "filed_on": ""})
    fellow = re.match(r"\s*F", str(certifier.get("mem_no") or ""), re.I)
    associate = re.match(r"\s*A", str(certifier.get("mem_no") or ""), re.I)
    for prefix, on in (("cert", certified), ("sign", secretary)):
        option(f"{prefix}_fellow", on and bool(fellow))
        option(f"{prefix}_assoc", on and bool(associate))
    in_practice = certified or bool(certifier.get("cp_no"))           # these two stand in the signature block
    option("cert_cs", secretary and not in_practice)
    option("cert_pcs", secretary and in_practice)

    lists = {"holdings": len(holding), "dirs": len(d["people"]), "meetings": len(meetings), "changes": len(changes),
             "mmeets": len(general)}
    return out, lists
