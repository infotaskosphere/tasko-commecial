"""GSTR-9 and GSTR-9C tables.

Each row carries three values per column:
    portal  auto-populated from GSTR-1 / GSTR-3B / GSTR-2B
    books   computed from the books (registers, trial balance, financial statements)
    final   the reviewer's figure: override if set, else the preferred source
plus a `drill` spec naming the records behind the number.

Rows are finalised in dependency order, so later rows (8B = 6B + 6H, 9C 5Q =
GSTR-9 5N + 10 - 11, …) always use the final figures of the rows they depend on.
"""
from __future__ import annotations

from collections import defaultdict
from typing import Any, Callable, Dict, List, Optional

from .engine import AMT, FY, TAX, _d, add_to, rounded, tax_of, zero
from .parsers import gstin_ok, r2

C5 = ["txval", "iamt", "camt", "samt", "csamt"]
CT = ["iamt", "camt", "samt", "csamt"]
CV = ["txval"]
CA = ["amount"]
C9 = ["payable", "cash", "itc_cgst", "itc_sgst", "itc_igst", "itc_cess"]
C9_ITC = ("itc_cgst", "itc_sgst", "itc_igst", "itc_cess")
C9_TOTALS = ["total_paid", "diff"]


def _table9_totals(row: dict) -> dict:
    """GSTR-9 Table 9 columns 8 and 9 as on the portal: total tax paid (cash + ITC) and the
    difference between tax payable and tax paid. Derived, so never editable."""
    fin = row["final"]
    paid = sum(float(fin.get(c) or 0) for c in ("cash",) + C9_ITC)
    fin["total_paid"] = r2(paid)
    fin["diff"] = r2(float(fin.get("payable") or 0) - paid)
    row["cols"] = list(row["cols"]) + C9_TOTALS
    row["readonly_cols"] = list(C9_TOTALS)
    return row
C14 = ["value", "itc", "eligible"]
COL_LABELS = {"txval": "Taxable value", "iamt": "IGST", "camt": "CGST", "samt": "SGST/UTGST", "csamt": "Cess",
              "amount": "Amount", "payable": "Tax payable", "cash": "Paid in cash",
              "itc_cgst": "Paid via CGST credit", "itc_sgst": "Paid via SGST credit", "itc_igst": "Paid via IGST credit",
              "itc_cess": "Paid via Cess credit", "total_paid": "Total tax paid", "diff": "Difference (payable - paid)",
              "value": "Value", "itc": "ITC", "eligible": "Eligible ITC", "paid": "Tax paid"}


class Form:
    def __init__(self, name: str, overrides: Dict[str, float]):
        self.name, self.overrides, self.rows, self.order = name, overrides or {}, {}, []
        self._capture: Optional[list] = None

    def row(self, rid: str, table: str, label: str, cols: List[str], portal: Optional[dict] = None,
            books: Optional[dict] = None, prefer: str = "portal", fn: Optional[Callable[[], dict]] = None,
            editable: bool = True, drill: Optional[dict] = None, note: str = "", sign: str = "", info: bool = False) -> dict:
        computed = fn is not None
        refs = None
        if computed:
            self._capture = []
            base = fn()
            refs = self._capture[0] if len(self._capture) == 1 else None
            self._capture = None
        else:
            first, second = (portal, books) if prefer == "portal" else (books, portal)
            base = first if first is not None else (second if second is not None else {})
        final, overridden = {}, []
        for c in cols:
            key = f"{rid}.{c}"
            if key in self.overrides and not computed:
                final[c] = r2(self.overrides[key])
                overridden.append(c)
            else:
                final[c] = r2((base or {}).get(c) or 0)
        row = {"id": rid, "table": table, "label": label, "cols": cols, "computed": computed, "editable": editable and not computed,
               "portal": _pick(portal, cols), "books": _pick(books, cols), "final": final, "overridden": overridden,
               "prefer": prefer, "drill": drill, "note": note, "sign": sign, "info": info, "refs": refs}
        self.rows[rid] = row
        self.order.append(rid)
        return row

    def f(self, rid: str, col: Optional[str] = None) -> Any:
        fin = (self.rows.get(rid) or {}).get("final") or {}
        return fin if col is None else float(fin.get(col) or 0)

    def combine(self, plus: List[str], minus: List[str] = (), cols: List[str] = C5) -> dict:
        if self._capture is not None:
            self._capture.append({"plus": list(plus), "minus": list(minus)})
        out = {c: 0.0 for c in cols}
        for rid in plus:
            for c in cols:
                out[c] += self.f(rid, c)
        for rid in minus:
            for c in cols:
                out[c] -= self.f(rid, c)
        return out


def _pick(d: Optional[dict], cols: List[str]) -> Optional[dict]:
    return None if d is None else {c: r2(d.get(c) or 0) for c in cols}


def _sum(records, pred) -> Dict[str, float]:
    acc = zero()
    for r in records:
        if pred(r):
            add_to(acc, r)
    return rounded(acc)


def _3b(ds: dict, fy: FY, *paths: str) -> Dict[str, float]:
    acc = zero()
    for p, b in ds["gstr3b"].items():
        if not fy.period_in_fy(p):
            continue
        for path in paths:
            node: Any = b
            for part in path.split("."):
                node = (node or {}).get(part) if isinstance(node, dict) else None
            if isinstance(node, dict) and any(k in node for k in AMT):
                add_to(acc, node)
    return rounded(acc)


def _split(total: Dict[str, float], parts: Dict[str, Dict[str, float]]) -> Dict[str, Dict[str, float]]:
    """Split a 3B total across ITC types in proportion to the books classification."""
    weights = {k: tax_of(v) for k, v in parts.items()}
    s = sum(weights.values())
    out = {}
    for k in parts:
        share = (weights[k] / s) if s else (1.0 if k == "ip" else 0.0)
        out[k] = {c: r2(float(total.get(c) or 0) * share) for c in AMT}
    return out


# ── GSTR-9 ───────────────────────────────────────────────────────────────────


def build_gstr9(ds: dict, cls: dict, r37: dict, r4243: dict, overrides: Dict[str, float]) -> Form:
    fy: FY = ds["fy"]
    F = Form("gstr9", overrides)
    g1 = [r for r in ds["gstr1"] if fy.period_in_fy(r["period"])]
    g1n = [r for r in ds["gstr1"] if fy.period_in_next_window(r["period"]) and fy.in_fy(_d(r["date"]))]
    sales = [r for r in ds["sales"] if fy.in_fy(_d(r["date"])) or not r["date"]]
    purch = [r for r in ds["purchases"] if fy.in_fy(_d(r["date"])) or not r["date"]]
    has_g1, has_books = bool(ds["gstr1"]), bool(ds["sales"])
    P = lambda pred: _sum(g1, pred) if has_g1 else None  # noqa: E731
    B = lambda pred: _sum(sales, pred) if has_books else None  # noqa: E731
    D = lambda kind, **flt: {"set": kind, **flt}  # noqa: E731

    # Table 4 — supplies on which tax is payable
    F.row("4A", "4", "Supplies made to un-registered persons (B2C)", C5, P(lambda r: r["cat"] in ("B2CS", "B2CL") and r["doc"] == "INV"),
          B(lambda r: r["cat"] == "B2C" and r["doc"] == "INV"), drill=D("outward", cats=["B2CS", "B2CL", "B2C"], doc="INV"))
    F.row("4B", "4", "Supplies made to registered persons (B2B)", C5, P(lambda r: r["cat"] == "B2B" and r["doc"] == "INV" and not r["rcm"]),
          B(lambda r: r["cat"] == "B2B" and r["doc"] == "INV"), drill=D("outward", cats=["B2B"], doc="INV"))
    F.row("4C", "4", "Zero rated supply (Export) on payment of tax", C5, P(lambda r: r["cat"] == "EXPWP" and r["doc"] == "INV"),
          B(lambda r: r["cat"] == "EXPWP" and r["doc"] == "INV"), drill=D("outward", cats=["EXPWP"], doc="INV"))
    F.row("4D", "4", "Supply to SEZs on payment of tax", C5, P(lambda r: r["cat"] == "SEZWP" and r["doc"] == "INV"),
          B(lambda r: r["cat"] == "SEZWP" and r["doc"] == "INV"), drill=D("outward", cats=["SEZWP"], doc="INV"))
    F.row("4E", "4", "Deemed exports", C5, P(lambda r: r["cat"] == "DE" and r["doc"] == "INV"),
          B(lambda r: r["cat"] == "DE" and r["doc"] == "INV"), drill=D("outward", cats=["DE"], doc="INV"))
    adv = {k: float(ds["advances"].get(k, 0)) - float(ds["advances_adjusted"].get(k, 0)) for k in AMT}
    F.row("4F", "4", "Advances on which tax paid but invoice not issued", C5, rounded(adv) if has_g1 else None, None,
          note="GSTR-1 Table 11A less 11B.")
    rcm_3b = _3b(ds, fy, "isup_rev") if ds["gstr3b"] else None
    rcm_books = _sum(purch, lambda r: r.get("rcm") and r["doc"] != "CN") if ds["purchases"] else None
    F.row("4G", "4", "Inward supplies on which tax is paid on reverse charge", C5, rcm_3b, rcm_books,
          drill=D("purchases", rcm=True), note="Portal: GSTR-3B 3.1(d).")
    F.row("4G1", "4", "Supplies on which e-commerce operator pays tax u/s 9(5)", C5, P(lambda r: r["cat"] == "ECO"), None)
    F.row("4H", "4", "Sub-total (A to G1)", C5, fn=lambda: F.combine(["4A", "4B", "4C", "4D", "4E", "4F", "4G", "4G1"]))
    taxed = ("B2B", "B2CL", "B2CS", "B2C", "EXPWP", "SEZWP", "DE")
    F.row("4I", "4", "Credit notes issued in respect of A to F (-)", C5, P(lambda r: r["cat"] in taxed and r["doc"] == "CN"),
          B(lambda r: r["cat"] in taxed and r["doc"] == "CN"), sign="-", drill=D("outward", cats=list(taxed), doc="CN"))
    F.row("4J", "4", "Debit notes issued in respect of A to F (+)", C5, P(lambda r: r["cat"] in taxed and r["doc"] == "DN"),
          B(lambda r: r["cat"] in taxed and r["doc"] == "DN"), drill=D("outward", cats=list(taxed), doc="DN"))
    amd = ds.get("g1_amend") or []
    untaxed_amd = ("EXPWOP", "SEZWOP", "RCM_OUT")

    def amd_sum(taxed: bool, up: bool) -> Dict[str, float]:
        acc = zero()
        for a in amd:
            if (a.get("cat") not in untaxed_amd) != taxed:
                continue
            for k in AMT:
                v = float(a.get(k) or 0)
                if (v > 0) == up and v:
                    acc[k] += abs(v)
        return rounded(acc)

    amd_note = "From GSTR-1 Tables 9A / 9C / 10 (net differential) of the PDFs." if amd else \
        "Enter net upward amendments (GSTR-1 Tables 9A/9C) made during the year."
    F.row("4K", "4", "Supplies / tax declared through amendments (+)", C5, (amd_sum(True, True) if amd else {}) if has_g1 else None, None,
          note=amd_note)
    F.row("4L", "4", "Supplies / tax reduced through amendments (-)", C5, (amd_sum(True, False) if amd else {}) if has_g1 else None, None,
          sign="-")
    F.row("4M", "4", "Sub-total (I to L)", C5, fn=lambda: F.combine(["4J", "4K"], ["4I", "4L"]))
    F.row("4N", "4", "Supplies and advances on which tax is to be paid (H + M)", C5, fn=lambda: F.combine(["4H", "4M"]))

    # Table 5 — supplies on which tax is not payable
    nil = ds["nil"]
    # GSTR-1 Table 8 is net of credit notes and can be negative in a month or for the year; GSTR-9 Table 5D-5F
    # cannot, so a negative net figure is reported as credit notes in Table 5H.
    nil_neg = sum(-float(nil.get(k, 0) or 0) for k in ("exempt", "nil", "nongst") if float(nil.get(k, 0) or 0) < 0)
    nilv = lambda k: ({"txval": max(0.0, float(nil.get(k, 0) or 0))} if has_g1 else None)  # noqa: E731
    F.row("5A", "5", "Zero rated supply (Export) without payment of tax", CV, P(lambda r: r["cat"] == "EXPWOP" and r["doc"] == "INV"),
          B(lambda r: r["cat"] == "EXPWOP" and r["doc"] == "INV"), drill=D("outward", cats=["EXPWOP"], doc="INV"))
    F.row("5B", "5", "Supply to SEZs without payment of tax", CV, P(lambda r: r["cat"] == "SEZWOP" and r["doc"] == "INV"),
          B(lambda r: r["cat"] == "SEZWOP" and r["doc"] == "INV"), drill=D("outward", cats=["SEZWOP"], doc="INV"))
    F.row("5C", "5", "Supplies on which tax is to be paid by the recipient (reverse charge)", CV,
          P(lambda r: r["cat"] == "RCM_OUT" and r["doc"] == "INV"), B(lambda r: r["cat"] == "RCM" and r["doc"] == "INV"),
          drill=D("outward", cats=["RCM_OUT", "RCM"], doc="INV"))
    F.row("5C1", "5", "Supplies on which tax is paid by e-commerce operator u/s 9(5) [supplier]", CV,
          P(lambda r: r["cat"] == "ECO95_SUP" and r["doc"] == "INV"), None, note="GSTR-1 Table 14(b).")
    F.row("5D", "5", "Exempted", CV, nilv("exempt"), B(lambda r: r["cat"] == "EXEMPT" and r["doc"] == "INV"), drill=D("outward", cats=["EXEMPT"]))
    F.row("5E", "5", "Nil rated", CV, nilv("nil"), B(lambda r: r["cat"] == "NIL" and r["doc"] == "INV"), drill=D("outward", cats=["NIL"]))
    F.row("5F", "5", "Non-GST supply (includes 'no supply')", CV, nilv("nongst"), B(lambda r: r["cat"] == "NONGST" and r["doc"] == "INV"),
          drill=D("outward", cats=["NONGST"]))
    F.row("5G", "5", "Sub-total (A to F)", CV, fn=lambda: F.combine(["5A", "5B", "5C", "5C1", "5D", "5E", "5F"], cols=CV))
    untaxed = ("EXPWOP", "SEZWOP", "RCM_OUT", "RCM")
    cn_5h = P(lambda r: r["cat"] in untaxed and r["doc"] == "CN")
    if cn_5h is not None and nil_neg:
        cn_5h = {**cn_5h, "txval": r2(float(cn_5h.get("txval") or 0) + nil_neg)}
    F.row("5H", "5", "Credit notes issued in respect of A to F (-)", CV, cn_5h,
          B(lambda r: r["cat"] in untaxed and r["doc"] == "CN"), sign="-", drill=D("outward", cats=list(untaxed), doc="CN"))
    F.row("5I", "5", "Debit notes issued in respect of A to F (+)", CV, P(lambda r: r["cat"] in untaxed and r["doc"] == "DN"),
          B(lambda r: r["cat"] in untaxed and r["doc"] == "DN"), drill=D("outward", cats=list(untaxed), doc="DN"))
    F.row("5J", "5", "Supplies declared through amendments (+)", CV, (amd_sum(False, True) if amd else {}) if has_g1 else None, None)
    F.row("5K", "5", "Supplies reduced through amendments (-)", CV, (amd_sum(False, False) if amd else {}) if has_g1 else None, None, sign="-")
    F.row("5L", "5", "Sub-total (H to K)", CV, fn=lambda: F.combine(["5I", "5J"], ["5H", "5K"], cols=CV))
    F.row("5M", "5", "Turnover on which tax is not to be paid (G + L)", CV, fn=lambda: F.combine(["5G", "5L"], cols=CV))
    F.row("5N", "5", "Total turnover including advances (4N + 5M − 4G − 4G1)", CV,
          fn=lambda: F.combine(["4N", "5M"], ["4G", "4G1"], cols=CV))

    # Table 6 — ITC availed
    has_3b = bool(ds["gstr3b"])
    itc_all = _3b(ds, fy, "itc_avl.IMPG", "itc_avl.IMPS", "itc_avl.ISRC", "itc_avl.ISD", "itc_avl.OTH") if has_3b else None
    books_itc = _sum(purch, lambda r: r["doc"] != "CN" and r.get("itc_avl", True)) if ds["purchases"] else None
    if books_itc is not None:
        cn = _sum(purch, lambda r: r["doc"] == "CN" and r.get("itc_avl", True))
        books_itc = {k: r2(books_itc[k] - cn[k]) for k in AMT}
    F.row("6A", "6", "Total ITC availed through GSTR-3B (Table 4A)", CT, itc_all, books_itc, editable=False,
          drill=D("purchases"), note="Auto-populated from GSTR-3B; not editable on the portal.")
    prior = _sum([r for r in ds["purchases"] if _d(r["date"]) and _d(r["date"]) < fy.start], lambda r: r["doc"] != "CN") if ds["purchases"] else None
    prior_2b = _sum([r for r in ds["gstr2b"] if fy.period_in_fy(r["period"]) and _d(r["date"]) and _d(r["date"]) < fy.start],
                    lambda r: r["doc"] != "CN" and r.get("itc_avl", True)) if ds["gstr2b"] else None
    F.row("6A1", "6", "ITC of the preceding year availed in this year (excl. rule 37/37A reclaims)", CT, prior_2b, prior,
          prefer="books", drill=D("purchases", before_fy=True),
          note="Books: register lines dated before 1 April. Portal: previous-year invoices in this year's GSTR-2B.")
    F.row("6A2", "6", "Net ITC of the year (A − A1)", CT, fn=lambda: F.combine(["6A"], ["6A1"], cols=CT))
    F.row("6H", "6", "ITC reclaimed (other than B above) under the Act", CT, None, None)
    dom = [r for r in purch if r["doc"] != "CN" and r.get("itc_avl", True) and not r.get("rcm") and r["cat"] not in ("IMPG", "IMPS")]
    rcm_unreg = [r for r in purch if r.get("rcm") and r["doc"] != "CN" and not gstin_ok(r.get("gstin", ""))]
    rcm_reg = [r for r in purch if r.get("rcm") and r["doc"] != "CN" and gstin_ok(r.get("gstin", ""))]
    imp_g = [r for r in purch if r["cat"] == "IMPG" and r["doc"] != "CN"]

    def by_type(rows, types=("ip", "cg", "is")) -> Dict[str, Dict[str, float]]:
        out = {t: zero() for t in types}
        for r in rows:
            t = r.get("itc_type_final") or "ip"
            add_to(out[t if t in out else types[0]], r)
        return {t: rounded(v) for t, v in out.items()}

    oth = _3b(ds, fy, "itc_avl.OTH") if has_3b else None
    if oth is not None:
        oth = {k: oth[k] - F.f("6A1", k) - F.f("6H", k) for k in AMT}
    names = {"ip": "Inputs", "cg": "Capital goods", "is": "Input services"}
    for prefix, label, rows, total3b, types in (
        ("6B", "Inward supplies (other than imports and RCM)", dom, oth, ("ip", "cg", "is")),
        ("6C", "Inward supplies from un-registered persons (RCM)", rcm_unreg, None, ("ip", "cg", "is")),
        ("6D", "Inward supplies from registered persons (RCM)", rcm_reg, None, ("ip", "cg", "is")),
        ("6E", "Import of goods (including supplies from SEZ)", imp_g, _3b(ds, fy, "itc_avl.IMPG") if has_3b else None, ("ip", "cg")),
    ):
        books_split = by_type(rows, types) if ds["purchases"] else None
        if prefix in ("6C", "6D") and has_3b:
            isrc = _3b(ds, fy, "itc_avl.ISRC")
            u, g = tax_of(_sum(rcm_unreg, lambda r: True)), tax_of(_sum(rcm_reg, lambda r: True))
            share = (u / (u + g)) if (u + g) else 0.0  # unregistered share; without books all RCM credit goes to 6D
            share = share if prefix == "6C" else 1 - share
            total3b = {k: isrc[k] * share for k in AMT}
        portal_split = _split(total3b, books_split or {t: zero() for t in types}) if total3b is not None else None
        for t in types:
            F.row(f"{prefix}-{t}", "6", f"{label} — {names[t]}", CT, (portal_split or {}).get(t) if portal_split else None,
                  (books_split or {}).get(t) if books_split else None, drill=D("purchases", itc_type=t, group=prefix),
                  note="Portal: GSTR-3B total split in the books' proportion." if prefix in ("6B", "6E") else "")
    F.row("6F", "6", "Import of services (excluding inward supplies from SEZs)", CT, _3b(ds, fy, "itc_avl.IMPS") if has_3b else None,
          _sum(purch, lambda r: r["cat"] == "IMPS" and r["doc"] != "CN") if ds["purchases"] else None, drill=D("purchases", cats=["IMPS"]))
    F.row("6G", "6", "Input tax credit received from ISD", CT, _3b(ds, fy, "itc_avl.ISD") if has_3b else None, None)
    six = [f"6B-{t}" for t in ("ip", "cg", "is")] + [f"6C-{t}" for t in ("ip", "cg", "is")] + [f"6D-{t}" for t in ("ip", "cg", "is")] + \
        ["6E-ip", "6E-cg", "6F", "6G", "6H"]
    F.row("6I", "6", "Sub-total (B to H)", CT, fn=lambda: F.combine(six, cols=CT))
    F.row("6J", "6", "Difference (I − A2)", CT, fn=lambda: F.combine(["6I"], ["6A2"], cols=CT),
          note="Should be nil; a difference means the split in 6B–6H does not add up to GSTR-3B.")
    F.row("6K", "6", "Transition credit through TRAN-I (including revisions)", CT, None, None)
    F.row("6L", "6", "Transition credit through TRAN-II", CT, None, None)
    F.row("6M", "6", "Any other ITC availed (ITC-01, ITC-02, ITC-02A)", CT, None, None)
    F.row("6N", "6", "Sub-total (K to M)", CT, fn=lambda: F.combine(["6K", "6L", "6M"], cols=CT))
    F.row("6O", "6", "Total ITC availed (I + N)", CT, fn=lambda: F.combine(["6I", "6N"], cols=CT))

    # Table 7 — ITC reversed and ineligible
    blocked_claimed = zero()
    for b in cls["blocked"]:
        if b.get("itc_claimed", True):
            add_to(blocked_claimed, b)
    rev_rul = _3b(ds, fy, "itc_rev.RUL") if has_3b else None
    rev_oth = _3b(ds, fy, "itc_rev.OTH") if has_3b else None
    F.row("7A", "7", "As per rule 37 (payment beyond 180 days)", CT, None, r37["total"] if ds["purchases"] else None, prefer="books",
          drill=D("rule37"))
    F.row("7A1", "7", "As per rule 37A (supplier did not file GSTR-3B)", CT, None, None)
    F.row("7A2", "7", "As per rule 38 (ITC reduced for exempt supplies by banking / financial companies)", CT, None, None)
    F.row("7B", "7", "As per rule 39 (ISD)", CT, None, None)
    F.row("7C", "7", "As per rule 42 (estimate — review)", CT, None, r4243["rule42"] if ds["purchases"] else None, prefer="books")
    F.row("7D", "7", "As per rule 43 (estimate — review)", CT, None, r4243["rule43"] if ds["purchases"] else None, prefer="books")
    F.row("7E", "7", "As per section 17(5)", CT, None, rounded(blocked_claimed) if ds["purchases"] else None, prefer="books", drill=D("blocked"))
    F.row("7F", "7", "Reversal of TRAN-I credit", CT, None, None)
    F.row("7G", "7", "Reversal of TRAN-II credit", CT, None, None)
    oth_less_37 = None if rev_oth is None else {k: max(0.0, rev_oth[k] - F.f("7A", k)) for k in AMT}
    F.row("7H", "7", "Other reversals", CT, oth_less_37, None, note="Portal: GSTR-3B 4(B)(2) less the rule 37 amount in 7A.")
    F.row("7I", "7", "Total ITC reversed (A to H)", CT, fn=lambda: F.combine(["7A", "7A1", "7A2", "7B", "7C", "7D", "7E", "7F", "7G", "7H"], cols=CT))
    F.row("7J", "7", "Net ITC available for utilisation (6O − 7I)", CT, fn=lambda: F.combine(["6O"], ["7I"], cols=CT))
    if rev_rul is not None or rev_oth is not None:
        tot3b = {k: (rev_rul or {}).get(k, 0) + (rev_oth or {}).get(k, 0) for k in AMT}
        F.row("7-3B", "7", "Check: reversals declared in GSTR-3B 4(B)(1)+(2)", CT, tot3b, None, editable=False, info=True,
              note="For comparison with 7I; not part of the return.")

    # Table 13 first (8C depends on it)
    nxt_books = [r for r in ds["purchases"] if fy.in_fy(_d(r["date"])) and fy.period_in_next_window(r.get("period") or "")]
    nxt_2b = [r for r in ds["gstr2b"] if fy.in_fy(_d(r["date"])) and fy.period_in_next_window(r["period"]) and r.get("itc_avl", True) and not r.get("rcm")]
    F.row("13", "13", "ITC of this year availed in next year (up to 30 November)", C5,
          _sum(nxt_2b, lambda r: r["doc"] != "CN") if ds["gstr2b"] else None,
          _sum(nxt_books, lambda r: r["doc"] != "CN") if ds["purchases"] else None, prefer="books", drill=D("gstr2b", next_fy=True),
          note="Books: register lines dated in the year with a claim period of Apr–Oct next year. Portal: this year's invoices in next year's GSTR-2B (candidates).")

    # Table 8 — other ITC information
    g2_8a = [r for r in ds["gstr2b"] if fy.in_fy(_d(r["date"])) and (fy.period_in_fy(r["period"]) or fy.period_in_next_window(r["period"]))
             and r.get("itc_avl", True) and not r.get("rcm") and r["cat"] in ("B2B",)]
    p8a = None
    if ds["gstr2b"]:
        p8a = _sum(g2_8a, lambda r: r["doc"] != "CN")
        cn = _sum(g2_8a, lambda r: r["doc"] == "CN")
        p8a = {k: r2(p8a[k] - cn[k]) for k in AMT}
    F.row("8A", "8", "ITC as per GSTR-2B (invoices of the year, Apr–Oct next year's 2B included)", CT, p8a, None, editable=False,
          drill=D("gstr2b"))
    F.row("8B", "8", "ITC as per sum of 6B and 6H", CT, fn=lambda: F.combine(["6B-ip", "6B-cg", "6B-is", "6H"], cols=CT))
    F.row("8C", "8", "ITC on inward supplies of the year availed in next year (Table 13)", CT, fn=lambda: F.combine(["13"], cols=CT))
    F.row("8D", "8", "Difference [A − (B + C)]", CT, fn=lambda: F.combine(["8A"], ["8B", "8C"], cols=CT))
    in_books = {(r["gstin"], r["inv_key"]) for r in ds["purchases"]}
    not_availed = [r for r in g2_8a if (r["gstin"], r["inv_key"]) not in in_books and r["doc"] != "CN"]
    F.row("8E", "8", "ITC available but not availed", CT, _sum(not_availed, lambda r: True) if ds["gstr2b"] and ds["purchases"] else None, None,
          drill=D("gstr2b", not_in_books=True), note="Suggested: GSTR-2B invoices not found in the books.")
    unclaimed_blocked = zero()
    for b in cls["blocked"]:
        if not b.get("itc_claimed", True):
            add_to(unclaimed_blocked, b)
    F.row("8F", "8", "ITC available but ineligible", CT, None, rounded(unclaimed_blocked) if ds["purchases"] else None, prefer="books")
    F.row("8G", "8", "IGST paid on import of goods (including SEZ)", CT,
          _sum([r for r in ds["gstr2b"] if r["cat"] == "IMPG" and fy.in_fy(_d(r["date"]))], lambda r: True) if ds["gstr2b"] else None,
          _sum(imp_g, lambda r: True) if ds["purchases"] else None, drill=D("imports"))
    F.row("8H", "8", "IGST credit availed on import of goods (as per 6E)", CT, fn=lambda: F.combine(["6E-ip", "6E-cg"], cols=CT))
    F.row("8H1", "8", "IGST credit on import of goods of this year availed in the next year (before the cut-off)", CT, None, None,
          note="Enter manually from GSTR-3B of April to October of the next year.")
    F.row("8I", "8", "Difference (G − (H + H1))", CT, fn=lambda: F.combine(["8G"], ["8H", "8H1"], cols=CT))
    F.row("8J", "8", "ITC available but not availed on import of goods", CT, None, None)
    F.row("8K", "8", "Total ITC to be lapsed in current year (E + F + J)", CT, fn=lambda: F.combine(["8E", "8F", "8J"], cols=CT))

    # Tables 10 / 11 — next-year amendments (needed by Table 9 payable)
    F.row("10", "10", "Supplies / tax declared through amendments (+) (net of debit notes) in next year", C5,
          _sum(g1n, lambda r: r["doc"] in ("INV", "DN")) if ds["gstr1"] else None, None, drill=D("outward_next", docs=["INV", "DN"]),
          note="This year's documents reported in GSTR-1 of Apr–Oct next year.")
    F.row("11", "11", "Supplies / tax reduced through amendments (-) (net of credit notes) in next year", C5,
          _sum(g1n, lambda r: r["doc"] == "CN") if ds["gstr1"] else None, None, sign="-", drill=D("outward_next", docs=["CN"]))
    F.row("12", "12", "Reversal of ITC of this year in next year", C5, None, None)
    F.row("14-1011", "14", "Net tax on amendments (10 − 11)", C5, fn=lambda: F.combine(["10"], ["11"]), info=True)

    # Table 9 — tax paid
    liab = _3b(ds, fy, "osup_det", "osup_zero", "isup_rev") if has_3b else None
    det = defaultdict(float)
    cash = zero()
    interest = late_fee = 0.0
    interest_by: Dict[str, float] = {}
    late_by: Dict[str, float] = {}
    any_pay = False
    for p, b in ds["gstr3b"].items():
        if not fy.period_in_fy(p):
            continue
        pay = b.get("paid") or {}
        any_pay = any_pay or bool(b.get("has_payment"))
        for k, v in (pay.get("itc_detail") or {}).items():
            det[k] += float(v or 0)
        add_to(cash, pay.get("cash") or {})
        interest += float(pay.get("interest") or 0)
        late_fee += float(pay.get("late_fee") or 0)
        for k, v in (pay.get("interest_by") or {}).items():
            interest_by[k] = interest_by.get(k, 0.0) + float(v or 0)
        for k, v in (pay.get("late_fee_by") or {}).items():
            late_by[k] = late_by.get(k, 0.0) + float(v or 0)
    books_payable = {k: F.f("4N", k) for k in TAX}
    for head, key, itc_map in (("IGST", "iamt", {"itc_igst": "i_pdi", "itc_cgst": "i_pdc", "itc_sgst": "i_pds"}),
                               ("CGST", "camt", {"itc_igst": "c_pdi", "itc_cgst": "c_pdc"}),
                               ("SGST/UTGST", "samt", {"itc_igst": "s_pdi", "itc_sgst": "s_pds"}),
                               ("Cess", "csamt", {"itc_cess": "cs_pdcs"})):
        portal = None
        if has_3b:
            portal = {"payable": (liab or {}).get(key, 0)}
            if any_pay:
                portal["cash"] = cash.get(key, 0)
                for col, src in itc_map.items():
                    portal[col] = det.get(src, 0)
        # only the credits that may pay this head are shown (as on the portal)
        row_cols = ["payable", "cash"] + [c for c in C9_ITC if c in itc_map]
        _table9_totals(F.row(f"9-{key}", "9", head, row_cols, portal, {"payable": books_payable[key]}, drill=D("gstr3b"),
                             note="" if any_pay or not has_3b else "GSTR-3B JSON has no payment details — enter tax paid."))
    # Interest, late fee, penalty and other can only be paid in cash (no ITC), so the portal shows
    # Tax payable and Paid through cash for them, plus total paid and difference.
    CP = ["payable", "cash"]
    r_int = _table9_totals(F.row("9-interest", "9", "Interest", CP, {"payable": interest, "cash": interest} if any_pay else None, None))
    r_late = _table9_totals(F.row("9-latefee", "9", "Late fee", CP, {"payable": late_fee, "cash": late_fee} if any_pay else None, None))
    r_int["heads"], r_late["heads"] = dict(interest_by), dict(late_by)
    _table9_totals(F.row("9-penalty", "9", "Penalty", CP, None, None))
    _table9_totals(F.row("9-other", "9", "Other", CP, None, None))

    # Table 14 — differential tax on 10 & 11
    for head, key in (("IGST", "iamt"), ("CGST", "camt"), ("SGST/UTGST", "samt"), ("Cess", "csamt")):
        F.row(f"14-{key}", "14", f"Differential tax paid on account of 10 & 11 — {head}", ["payable", "paid"], None,
              {"payable": max(0.0, F.f("10", key) - F.f("11", key))}, prefer="books")
    F.row("14-interest", "14", "Interest paid on differential tax", ["payable", "paid"], None, None)

    # Table 15 / 16 (manual)
    for rid, label in (("15A", "Total refund claimed"), ("15B", "Total refund sanctioned"), ("15C", "Total refund rejected"),
                       ("15D", "Total refund pending"), ("15E", "Total demand of taxes"), ("15F", "Total taxes paid in respect of E"),
                       ("15G", "Total demands pending out of E")):
        F.row(rid, "15", label, CT, None, None)
    for rid, label in (("16A", "Supplies received from composition taxpayers"), ("16B", "Deemed supply under section 143 (job work)"),
                       ("16C", "Goods sent on approval basis but not returned")):
        F.row(rid, "16", label, C5, None, None)
    return F


def hsn_tables(ds: dict) -> Dict[str, List[dict]]:
    fy: FY = ds["fy"]

    def agg(rows, src):
        acc: Dict[tuple, dict] = {}
        for r in rows:
            key = (str(r.get("hsn") or ""), str(r.get("uqc") or "").upper(), r.get("rate"))
            a = acc.setdefault(key, {"hsn": key[0], "uqc": key[1], "rate": key[2], "desc": r.get("desc") or "", "qty": 0.0, **zero(), "src": src})
            sign = -1 if r.get("doc") == "CN" else 1
            a["qty"] += sign * float(r.get("qty") or 0)
            add_to(a, r, sign)
        return [{**v, **rounded({k: v[k] for k in AMT}), "qty": r2(v["qty"])} for v in sorted(acc.values(), key=lambda x: -x["txval"])]

    t17_portal = agg([h for h in ds["hsn"] if fy.period_in_fy(h.get("period") or "")], "gstr1")
    t17_books = agg([r for r in ds["sales"] if fy.in_fy(_d(r["date"])) and r.get("hsn")], "books")
    t18 = agg([r for r in ds["purchases"] if fy.in_fy(_d(r["date"])) and r.get("hsn")], "books")
    return {"17": t17_portal or t17_books, "17_books": t17_books, "18": t18}


# ── GSTR-9C ──────────────────────────────────────────────────────────────────

EXPENSE_HEADS = [
    ("14A", "Purchases", ("purchase", "raw material", "stock", "goods", "material")),
    ("14B", "Freight / carriage", ("freight", "carriage", "transport", "courier", "cartage")),
    ("14C", "Power and fuel", ("power", "fuel", "electricity", "diesel", "petrol")),
    ("14D", "Imported material", ("import",)),
    ("14E", "Rent and insurance", ("rent", "insurance", "lease")),
    ("14F", "Goods lost, stolen, destroyed, written off, gifts, free samples", ("gift", "sample", "written off", "lost", "stolen")),
    ("14G", "Royalties", ("royalt",)),
    ("14H", "Employees' cost (salaries, wages, bonus etc.)", ("salary", "wages", "bonus", "staff welfare", "employee")),
    ("14I", "Conveyance charges", ("conveyance", "travel", "cab", "taxi")),
    ("14J", "Bank charges", ("bank charge", "bank")),
    ("14K", "Entertainment charges", ("entertainment", "food", "hotel", "restaurant", "catering")),
    ("14L", "Stationery expenses (including postage)", ("stationery", "printing", "postage")),
    ("14M", "Repair and maintenance", ("repair", "maintenance", "amc")),
    ("14O", "Capital goods", ()),
    ("14N", "Other miscellaneous expenses", ()),
]


def expense_head(r: dict) -> str:
    text = f"{r.get('ledger', '')} {r.get('desc', '')}".lower()
    if r.get("itc_type_final") == "cg":
        return "14O"
    if r.get("cat") in ("IMPG",):
        return "14D"
    return next((h for h, _, words in EXPENSE_HEADS if words and any(w in text for w in words)), "14N")


def _tb_find(tb: List[dict], *words: str) -> float:
    total = 0.0
    for row in tb:
        name = f"{row.get('ledger', '')} {row.get('group', '')}".lower()
        if any(w in name for w in words):
            total += abs(float(row.get("net") or 0))
    return r2(total)


def fs_revenue(ds: dict) -> Optional[float]:
    if ds["fs"].get("revenue_from_operations"):
        return float(ds["fs"]["revenue_from_operations"])
    rev = 0.0
    hit = False
    for row in ds["tb"]:
        name = f"{row.get('ledger', '')} {row.get('group', '')}".lower()
        if any(w in name for w in ("sales", "revenue from operations", "income from services", "service income", "professional fees received",
                                   "fees received", "turnover")) and "purchase" not in name and "return" not in name:
            rev += float(row.get("credit") or 0) - float(row.get("debit") or 0)
            hit = True
    return r2(rev) if hit else None


def build_gstr9c(ds: dict, g9: Form, cls: dict, overrides: Dict[str, float]) -> Form:
    fy: FY = ds["fy"]
    F = Form("gstr9c", overrides)
    amt = lambda v: None if v is None else {"amount": v}  # noqa: E731
    tb = ds["tb"]
    has_tb = bool(tb)
    rev = fs_revenue(ds)

    # Table 5 — turnover
    fs = ds["fs"]
    src = (fs.get("_sources") or {}).get("revenue_from_operations")
    F.row("5A", "5", "Turnover (including exports) as per audited financial statements", CA, None, amt(rev), prefer="books",
          note=(f"From the audited statements: {src}." if src and fs.get("revenue_from_operations")
                else "From the financial statements PDF (Revenue from operations) or the trial balance sales ledgers."))
    F.row("5B", "5", "Unbilled revenue at the beginning of the year (+)", CA, None,
          amt(fs.get("unbilled_revenue_opening")) if fs.get("unbilled_revenue_opening") else None, prefer="books", sign="+")
    F.row("5C", "5", "Unadjusted advances at the end of the year (+)", CA, None,
          amt(_tb_find(tb, "advance from customer", "advances from customer", "advance received", "customer advance")) if has_tb
          else amt(fs.get("advance_from_customers")) if fs.get("advance_from_customers") else None,
          prefer="books", sign="+")
    F.row("5D", "5", "Deemed supply under Schedule I (+)", CA, None, None, sign="+")
    F.row("5E", "5", "Credit notes issued after the end of the year but reflected in the annual return (-)", CA, None, None, sign="-",
          note="Only credit notes dated after 31 March (booked next year) that were netted in this year's GSTR-9. "
               "Credit notes dated within the year but reported next year (GSTR-9 Table 11) are already in the books — do not enter them here.")
    F.row("5F", "5", "Trade discounts accounted in the financial statements but not permissible under GST (+)", CA, None, None, sign="+")
    F.row("5G", "5", "Turnover from April 2017 to June 2017 (-)", CA, None, None, sign="-", note="Not applicable after FY 2017-18.")
    F.row("5H", "5", "Unbilled revenue at the end of the year (-)", CA, None,
          amt(_tb_find(tb, "unbilled revenue", "unbilled receivable", "accrued revenue")) if has_tb
          else amt(fs.get("unbilled_revenue")) if fs.get("unbilled_revenue") else None, prefer="books", sign="-")
    F.row("5I", "5", "Unadjusted advances at the beginning of the year (-)", CA, None, None, sign="-")
    F.row("5J", "5", "Credit notes accounted in the financial statements but not permissible under GST (+)", CA, None, None, sign="+")
    F.row("5K", "5", "Adjustments on account of supply of goods by SEZ units to DTA units (-)", CA, None, None, sign="-")
    F.row("5L", "5", "Turnover for the period under composition scheme (-)", CA, None, None, sign="-")
    F.row("5M", "5", "Adjustments in turnover under section 15 and rules thereunder (+/-)", CA, None, None, sign="±")
    fx = _tb_find(tb, "exchange gain", "exchange loss", "foreign exchange", "forex") if has_tb else 0
    F.row("5N", "5", "Adjustments in turnover due to foreign exchange fluctuations (+/-)", CA, None, None, sign="±",
          note=(f"Trial balance shows a foreign-exchange ledger of Rs. {fx:,.2f}. Enter only the part that changed the value of export "
                "turnover in revenue (GST values exports at the invoice-date rate); a gain booked in other income needs no adjustment.") if fx else "")
    F.row("5O", "5", "Adjustments in turnover due to reasons not listed above (+/-)", CA, None, None, sign="±")
    F.row("5P", "5", "Annual turnover after adjustments", CA,
          fn=lambda: F.combine(["5A", "5B", "5C", "5D", "5F", "5J", "5M", "5N", "5O"], ["5E", "5G", "5H", "5I", "5K", "5L"], cols=CA))
    F.row("5Q", "5", "Turnover as declared in the annual return (GSTR-9 5N + 10 − 11)", CA,
          fn=lambda: {"amount": g9.f("5N", "txval") + g9.f("10", "txval") - g9.f("11", "txval")})
    F.row("5R", "5", "Un-reconciled turnover (Q − P)", CA, fn=lambda: {"amount": F.f("5Q", "amount") - F.f("5P", "amount")})

    # Table 7 — taxable turnover
    F.row("7A", "7", "Annual turnover after adjustments (5P)", CA, fn=lambda: {"amount": F.f("5P", "amount")})
    F.row("7B", "7", "Value of exempted, nil rated, non-GST supplies, no-supply turnover", CA,
          fn=lambda: {"amount": g9.f("5D", "txval") + g9.f("5E", "txval") + g9.f("5F", "txval")})
    F.row("7C", "7", "Zero rated supplies without payment of tax", CA, fn=lambda: {"amount": g9.f("5A", "txval") + g9.f("5B", "txval")})
    F.row("7D", "7", "Supplies on which tax is to be paid by the recipient on reverse charge", CA, fn=lambda: {"amount": g9.f("5C", "txval")})
    F.row("7E", "7", "Taxable turnover as per adjustments above (A − B − C − D)", CA,
          fn=lambda: {"amount": F.f("7A", "amount") - F.f("7B", "amount") - F.f("7C", "amount") - F.f("7D", "amount")})
    F.row("7F", "7", "Taxable turnover as per liability declared in the annual return", CA,
          fn=lambda: {"amount": g9.f("4N", "txval") - g9.f("4G", "txval") - g9.f("4G1", "txval") + g9.f("10", "txval") - g9.f("11", "txval")})
    F.row("7G", "7", "Un-reconciled taxable turnover (F − E)", CA, fn=lambda: {"amount": F.f("7F", "amount") - F.f("7E", "amount")})

    # Table 9 — rate-wise liability
    sales = [r for r in ds["sales"] if fy.in_fy(_d(r["date"])) and r["cat"] not in ("NIL", "EXEMPT", "NONGST", "EXPWOP", "SEZWOP")]
    by_rate: Dict[tuple, Dict[str, float]] = defaultdict(zero)
    split_count = 0
    for r in sales:
        rate = r.get("rate")
        sign = -1 if r["doc"] == "CN" else 1
        rc = bool(r.get("rcm")) or r["cat"] == "RCM"
        txv = float(r.get("txval") or 0)
        if rate is None and txv:
            parts = split_by_slab(r)
            if len(parts) > 1:
                split_count += 1
            for rt, share in parts:
                add_to(by_rate[(rt, rc)], share, sign)
            continue
        add_to(by_rate[(float(rate or 0), rc)], r, sign)
    # tax on inward supplies under reverse charge is part of the liability paid in Table 9 (GSTR-9 4G)
    for r in ds["purchases"]:
        if r.get("rcm") and fy.in_fy(_d(r["date"])):
            sign = -1 if r["doc"] == "CN" else 1
            for rt, share in (split_by_slab(r) if r.get("rate") is None else [(float(r["rate"]), r)]):
                add_to(by_rate[(rt, True)], share, sign)
    rate_rows = []
    for (rate, rc), v in sorted(by_rate.items()):
        rid = f"9-{rate:g}{'RC' if rc else ''}"
        rate_rows.append(rid)
        F.row(rid, "9", f"{rate:g}%{' (reverse charge)' if rc else ''}", C5, None, rounded(v), prefer="books", drill=D9(rate, rc),
              note=(f"{split_count} sales invoice(s) carry more than one GST rate in a single tax ledger; their value was split between "
                    "the two GST rates that give the tax charged. Check against HSN-wise sales." if split_count and not rc else ""))
    # Interest, late fee, penalty and others are reported in the tax columns (Central, State/UT, Integrated,
    # Cess) of Table 9, rows L to O of the form, never in the taxable value column. The head split comes from
    # GSTR-3B; where it is not known, late fee is shared equally between CGST and SGST (it is levied under
    # both) and the other items go to Integrated tax until edited.
    def split(rid: str, col: str) -> Dict[str, float]:
        row = g9.rows.get(rid) or {}
        total = float((row.get("final") or {}).get(col) or 0)
        heads = {k: float(v or 0) for k, v in (row.get("heads") or {}).items()}
        base = sum(heads.values())
        if total and base > 0:
            return {k: round(total * heads.get(k, 0.0) / base, 2) for k in TAX}
        if rid == "9-latefee":
            return {"iamt": 0.0, "camt": round(total / 2, 2), "samt": round(total - round(total / 2, 2), 2), "csamt": 0.0}
        return {"iamt": round(total, 2), "camt": 0.0, "samt": 0.0, "csamt": 0.0}

    CHARGE_ROWS = (("9-interest", "Interest"), ("9-latefee", "Late fee"), ("9-penalty", "Penalty"), ("9-other", "Others"))
    for rid, label in CHARGE_ROWS:
        F.row(rid, "9", label, C5, None, split(rid, "payable"), prefer="books")
    F.row("9P", "9", "Total amount to be paid as per tables above", C5,
          fn=lambda: F.combine(rate_rows + [r for r, _ in CHARGE_ROWS]))
    paid = {}
    for key in TAX:
        r = g9.rows.get(f"9-{key}") or {}
        fin = r.get("final") or {}
        paid[key] = sum(float(fin.get(c) or 0) for c in ("cash", "itc_igst", "itc_cgst", "itc_sgst", "itc_cess"))
    for rid, _ in CHARGE_ROWS:
        for key, share in split(rid, "cash").items():
            paid[key] += share
    F.row("9Q", "9", "Total amount paid as declared in the annual return (GSTR-9 Table 9)", C5, {**paid, "txval": 0.0}, None, editable=False)
    F.row("9R", "9", "Un-reconciled payment of amount (Q − P)", C5, fn=lambda: F.combine(["9Q"], ["9P"]))
    F.row("11", "11", "Additional amount payable but not paid (due to reasons in Tables 6, 8 and 10)", C5,
          fn=lambda: {c: max(0.0, -F.f("9R", c)) for c in C5})

    # Table 12 — ITC
    purch = [r for r in ds["purchases"] if fy.in_fy(_d(r["date"]))]
    itc_books = sum(tax_of(r) * (-1 if r["doc"] == "CN" else 1) for r in purch if r.get("itc_avl", True))
    blocked = sum(tax_of(b) for b in cls["blocked"])
    F.row("12A", "12", "ITC availed as per audited financial statements / books", CA, None,
          amt(r2(itc_books - blocked)) if ds["purchases"] else None, prefer="books",
          note="Books: purchase register ITC of the year less blocked credit.")
    F.row("12B", "12", "ITC booked in earlier years claimed in this year (+)", CA, None,
          amt(r2(sum(g9.f("6A1", k) for k in TAX))), prefer="books", sign="+", note="From GSTR-9 Table 6A1.")
    F.row("12C", "12", "ITC booked in this year to be claimed in subsequent years (-)", CA, None,
          amt(r2(sum(g9.f("13", k) for k in TAX))), prefer="books", sign="-", note="From GSTR-9 Table 13.")
    F.row("12D", "12", "ITC availed as per audited financial statements (A + B − C)", CA,
          fn=lambda: {"amount": F.f("12A", "amount") + F.f("12B", "amount") - F.f("12C", "amount")})
    F.row("12E", "12", "ITC claimed in the annual return (GSTR-9 7J)", CA, fn=lambda: {"amount": sum(g9.f("7J", k) for k in TAX)})
    F.row("12F", "12", "Un-reconciled ITC (E − D)", CA, fn=lambda: {"amount": F.f("12E", "amount") - F.f("12D", "amount")})

    # Table 14 — ITC by expense head
    heads: Dict[str, Dict[str, float]] = {h[0]: {"value": 0.0, "itc": 0.0, "eligible": 0.0} for h in EXPENSE_HEADS}
    blocked_ids = {b["id"] for b in cls["blocked"]}
    for r in purch:
        sign = -1 if r["doc"] == "CN" else 1
        hid = expense_head(r)
        heads[hid]["value"] += sign * float(r.get("txval") or 0)
        heads[hid]["itc"] += sign * tax_of(r)
        if r.get("_id") not in blocked_ids and r.get("itc_avl", True):
            heads[hid]["eligible"] += sign * tax_of(r)
    for hid, label, _ in sorted(EXPENSE_HEADS, key=lambda h: h[0]):
        F.row(hid, "14", label, C14, None, {k: r2(v) for k, v in heads[hid].items()} if ds["purchases"] else None, prefer="books",
              drill={"set": "expense_head", "head": hid})
    F.row("14R", "14", "Total amount of eligible ITC availed", C14, fn=lambda: F.combine([h[0] for h in EXPENSE_HEADS], cols=C14))
    F.row("14S", "14", "ITC claimed in the annual return (GSTR-9 7J)", CA, fn=lambda: {"amount": sum(g9.f("7J", k) for k in TAX)})
    F.row("14T", "14", "Un-reconciled ITC (S − R eligible)", CA, fn=lambda: {"amount": F.f("14S", "amount") - F.f("14R", "eligible")})
    return F


GST_SLABS = (0.0, 0.1, 0.25, 1.0, 1.5, 3.0, 5.0, 12.0, 18.0, 28.0, 40.0)
MAIN_SLABS = (0.0, 5.0, 12.0, 18.0, 28.0, 40.0)


def split_by_slab(r: dict) -> List[tuple]:
    """[(rate, part-record)] for a voucher with no rate: on a GST slab when its tax gives one, otherwise split between
    the two main slabs around its effective rate so that both value and tax are kept exactly (Tally invoices with 5%
    and 12% items posted to one Sales and one CGST ledger)."""
    txv = float(r.get("txval") or 0)
    tax = tax_of(r)
    if not txv:
        return [(0.0, r)]
    eff = 100 * tax / txv
    near = min(GST_SLABS, key=lambda s: abs(s - eff))
    if abs(near - eff) <= max(0.05, 0.02 * near):
        return [(near, r)]
    lo = max((s for s in MAIN_SLABS if s <= eff), default=0.0)
    hi = min((s for s in MAIN_SLABS if s >= eff), default=MAIN_SLABS[-1])
    if hi == lo:
        return [(lo, r)]
    w_hi = (eff - lo) / (hi - lo)  # share of value at the higher rate
    parts = []
    for rate, w in ((lo, 1 - w_hi), (hi, w_hi)):
        part = {k: float(r.get(k) or 0) * w for k in AMT}
        part["txval"] = txv * w
        # each head's tax follows the rate of its part (lo part carries lo% tax, hi part hi%)
        scale = (rate * txv * w / 100) / tax if tax else 0
        for k in TAX:
            part[k] = float(r.get(k) or 0) * scale
        parts.append((rate, part))
    return parts


def D9(rate: float, rc: bool) -> dict:
    return {"set": "sales_rate", "rate": rate, "rc": rc}


# ── auto-bridge (suggested causes for each 9C difference) ────────────────────


def _tax(d: Optional[dict]) -> float:
    return sum(float((d or {}).get(k) or 0) for k in TAX)


def _g9tax(g9: Form, rid: str) -> float:
    return sum(g9.f(rid, k) for k in TAX)


def _finish(items: List[dict], target: float, label: str) -> List[dict]:
    """Keep the items that matter and close the list exactly on *target*: the reasons in a 9C table must add up to
    the un-reconciled amount they explain, or the portal (and any reviewer) rejects them."""
    out = [dict(i, amount=r2(i["amount"])) for i in items if abs(float(i.get("amount") or 0)) >= 1]
    rest = r2(target - sum(i["amount"] for i in out))
    if abs(rest) >= 1:
        out.append({"reason": f"Other differences in {label} not identified from the uploaded files (Rs. {abs(rest):,.2f}); "
                              "to be explained by the reviewer with a supporting working.", "amount": rest, "source_ref": "residual"})
    elif out and rest:
        out[-1]["amount"] = r2(out[-1]["amount"] + rest)  # paise of rounding go to the last item
    return out


def _month_gaps(rec_out: dict, n: int = 4) -> str:
    gaps = [(m["period"], float((m.get("gstr1") or {}).get("txval") or 0) - float((m.get("books") or {}).get("txval") or 0))
            for m in rec_out.get("months") or []]
    gaps = sorted((g for g in gaps if abs(g[1]) >= 1), key=lambda g: -abs(g[1]))[:n]
    return ", ".join(f"{p[:2]}/{p[2:]} Rs. {v:,.2f}" for p, v in gaps)


def bridge(ds: dict, g9: Form, g9c: Form, rec_out: dict, rec_in: Optional[dict] = None,
           cls: Optional[dict] = None) -> Dict[str, List[dict]]:
    """Suggested causes for each GSTR-9C difference, built from named components of the figures so that the
    reasons of each table add up exactly to its un-reconciled amount (R = annual return − financial statements).
    Components the uploaded files cannot explain are shown as one clearly labelled "other differences" line,
    never spread over invented causes."""
    out: Dict[str, List[dict]] = {"6": [], "8": [], "10": [], "13": [], "15": []}
    fy: FY = ds["fy"]
    sales = [r for r in ds["sales"] if fy.in_fy(_d(r["date"])) or not r["date"]]
    has_sales = bool(sales)
    NONTAX = ("NIL", "EXEMPT", "NONGST", "EXPWOP", "SEZWOP")
    sm = lambda rs, doc, pred=lambda r: True: sum(float(r.get("txval") or 0) for r in rs if r["doc"] == doc and pred(r))  # noqa: E731
    reg_gross, reg_cn, reg_dn = sm(sales, "INV"), sm(sales, "CN"), sm(sales, "DN")
    reg_net = reg_gross - reg_cn + reg_dn
    taxable = lambda r: r["cat"] not in NONTAX and r["cat"] != "RCM"  # noqa: E731
    rt_gross, rt_cn, rt_dn = sm(sales, "INV", taxable), sm(sales, "CN", taxable), sm(sales, "DN", taxable)
    reg_tax_net = rt_gross - rt_cn + rt_dn
    t10 = g9.f("10", "txval") - g9.f("11", "txval")
    p5 = g9c.f("5P", "amount")
    months_txt = _month_gaps(rec_out)

    # ── Table 6: 5R = 5Q (GSTR-9) − 5P (financial statements) ──
    q = g9c.f("5Q", "amount")
    target6 = g9c.f("5R", "amount")
    if abs(target6) >= 1:
        if has_sales:
            cn9 = g9.f("4I", "txval") + g9.f("5H", "txval")
            dn9 = g9.f("4J", "txval") + g9.f("5I", "txval")
            am9 = g9.f("4K", "txval") - g9.f("4L", "txval") + g9.f("5J", "txval") - g9.f("5K", "txval")
            gross9 = q + cn9 - dn9 - am9 - t10
            out["6"] = _finish([
                {"reason": "Supplies (invoices) reported in GSTR-1 / GSTR-9 Tables 4 and 5 differ from the sales register for the year"
                           + (f"; largest monthly gaps: {months_txt}" if months_txt else "") + ".",
                 "amount": gross9 - reg_gross, "source_ref": "outward:gross"},
                {"reason": f"Credit notes reported in GSTR-1 (GSTR-9 4I + 5H, Rs. {cn9:,.2f}) against credit notes in the sales register "
                           f"(Rs. {reg_cn:,.2f}).", "amount": reg_cn - cn9, "source_ref": "outward:cn"},
                {"reason": f"Debit notes reported in GSTR-1 (GSTR-9 4J + 5I, Rs. {dn9:,.2f}) against debit notes in the sales register "
                           f"(Rs. {reg_dn:,.2f}).", "amount": dn9 - reg_dn, "source_ref": "outward:dn"},
                {"reason": "Amendments to supplies of earlier periods declared in GSTR-9 Tables 4K/4L/5J/5K, not part of this year's books.",
                 "amount": am9, "source_ref": "gstr9:4K"},
                {"reason": "Supplies of the year declared in the next year's returns (GSTR-9 Tables 10 and 11).",
                 "amount": t10, "source_ref": "gstr9:10"},
                {"reason": f"Sales register for the year (net Rs. {reg_net:,.2f}) differs from the turnover per the audited financial "
                           f"statements after adjustments (Table 5P, Rs. {p5:,.2f}): sales returns, credit notes, discounts or other "
                           "operating revenue booked outside the sales register.", "amount": reg_net - p5, "source_ref": "books:fs"},
            ], target6, "turnover")
        else:
            out["6"] = _finish([], target6, "turnover (upload the sales register to identify the causes)")

    # ── Table 8: 7G = 7F (taxable per GSTR-9) − 7E (taxable per financial statements) ──
    target8 = g9c.f("7G", "amount")
    if abs(target8) >= 1:
        if has_sales:
            f7 = g9c.f("7F", "amount")
            cn4, dn4 = g9.f("4I", "txval"), g9.f("4J", "txval")
            am4 = g9.f("4K", "txval") - g9.f("4L", "txval")
            gross4 = f7 + cn4 - dn4 - am4 - t10
            nontax9 = g9c.f("7B", "amount") + g9c.f("7C", "amount") + g9c.f("7D", "amount")
            out["8"] = _finish([
                {"reason": "Taxable supplies reported in GSTR-1 / GSTR-9 Table 4 differ from taxable sales in the sales register"
                           + (f"; largest monthly gaps: {months_txt}" if months_txt else "") + ".",
                 "amount": gross4 - rt_gross, "source_ref": "outward:gross_taxable"},
                {"reason": f"Credit notes on taxable supplies in GSTR-9 4I (Rs. {cn4:,.2f}) against the sales register (Rs. {rt_cn:,.2f}).",
                 "amount": rt_cn - cn4, "source_ref": "outward:cn"},
                {"reason": f"Debit notes on taxable supplies in GSTR-9 4J (Rs. {dn4:,.2f}) against the sales register (Rs. {rt_dn:,.2f}).",
                 "amount": dn4 - rt_dn, "source_ref": "outward:dn"},
                {"reason": "Amendments to taxable supplies of earlier periods in GSTR-9 Tables 4K/4L.", "amount": am4, "source_ref": "gstr9:4K"},
                {"reason": "Supplies of the year declared in the next year's returns (GSTR-9 Tables 10 and 11).", "amount": t10, "source_ref": "gstr9:10"},
                {"reason": f"Exempt, nil-rated, non-GST, zero-rated and reverse-charge supplies: GSTR-9 Rs. {nontax9:,.2f} against "
                           f"the sales register Rs. {reg_net - reg_tax_net:,.2f}.",
                 "amount": nontax9 - (reg_net - reg_tax_net), "source_ref": "outward:nontaxable"},
                {"reason": f"Sales register (net Rs. {reg_net:,.2f}) differs from the turnover per the audited financial statements "
                           f"(Table 5P, Rs. {p5:,.2f}): returns, credit notes, discounts or other revenue booked outside the register.",
                 "amount": reg_net - p5, "source_ref": "books:fs"},
            ], target8, "taxable turnover")
        else:
            out["8"] = _finish([], target8, "taxable turnover (upload the sales register to identify the causes)")

    # ── Table 10: 9R = 9Q (paid per GSTR-9) − 9P (payable per books, rate-wise) ──
    target10 = sum(g9c.f("9R", c) for c in TAX)
    if abs(target10) >= 1:
        payable9 = sum(float(((g9.rows.get(f"9-{k}") or {}).get("final") or {}).get("payable") or 0) for k in TAX)
        paid9 = sum(g9c.f("9Q", c) for c in TAX) - sum(g9c.f(r, c) for r in ("9-interest", "9-latefee", "9-penalty", "9-other") for c in TAX)
        out_tax9 = _g9tax(g9, "4N") - _g9tax(g9, "4G") - _g9tax(g9, "4G1") + _g9tax(g9, "10") - _g9tax(g9, "11")
        books_out = sum(_tax(r) * (-1 if r["doc"] == "CN" else 1) for r in sales if r["cat"] not in NONTAX)
        purch = [r for r in ds["purchases"] if fy.in_fy(_d(r["date"]))]
        books_rcm = sum(_tax(r) * (-1 if r["doc"] == "CN" else 1) for r in purch if r.get("rcm"))
        rcm9 = _g9tax(g9, "4G")
        items = [{"reason": f"Tax paid as declared in GSTR-9 Table 9 (Rs. {paid9:,.2f}) against tax payable in Table 9 "
                            f"(Rs. {payable9:,.2f}).", "amount": paid9 - payable9, "source_ref": "gstr9:9"},
                 {"reason": f"Tax payable in GSTR-9 Table 9 against tax on supplies in Table 4 (Rs. {out_tax9 + rcm9:,.2f}).",
                  "amount": payable9 - (out_tax9 + rcm9), "source_ref": "gstr9:9v4"}]
        if has_sales:
            items.append({"reason": f"Output tax in GSTR-1 / GSTR-9 Table 4 (Rs. {out_tax9:,.2f}) against output tax in the sales register "
                                    f"(Rs. {books_out:,.2f}): credit notes, rate or classification differences.",
                          "amount": out_tax9 - books_out, "source_ref": "outward:tax"})
        if ds["purchases"]:
            items.append({"reason": f"Tax on inward supplies under reverse charge: GSTR-9 4G (Rs. {rcm9:,.2f}) against RCM in the "
                                    f"purchase register (Rs. {books_rcm:,.2f}).", "amount": rcm9 - books_rcm, "source_ref": "inward:rcm"})
        out["10"] = _finish(items, target10, "tax paid")

    # ── Tables 13 and 15: 12F = 12E − 12D, 14T = 14S − 14R (eligible) ──
    rec_in = rec_in or {}
    groups = {"portal_only": 0.0, "books_only": 0.0, "mismatch": 0.0}
    counts = {k: 0 for k in groups}
    rows_portal = 0.0  # GSTR-2B ITC on invoices dated in the year, whatever 2B month it came in
    for row in rec_in.get("rows") or []:
        st = row.get("status")
        if st not in groups:
            continue
        b, p = row.get("books") or {}, row.get("portal") or {}
        sb = -1 if b.get("doc") == "CN" else 1
        sp = -1 if p.get("doc") == "CN" else 1
        if p and not p.get("itc_avl", True):
            continue
        if b and b.get("rcm") and not p:
            continue  # reverse-charge purchases never appear in GSTR-2B; they are explained by the RCM line below
        groups[st] += (_tax(p) * sp if p else 0.0) - (_tax(b) * sb if b and b.get("itc_avl", True) else 0.0)
        counts[st] += 1
    for row in rec_in.get("rows") or []:
        p = row.get("portal") or {}
        if p and p.get("itc_avl", True) and not p.get("rcm"):
            rows_portal += _tax(p) * (-1 if p.get("doc") == "CN" else 1)
    rcm3b = sum(_tax(m.get("gstr3b_rcm_itc")) for m in rec_in.get("months") or [])
    purch = [r for r in ds["purchases"] if fy.in_fy(_d(r["date"]))]
    books_rcm_itc = sum(_tax(r) * (-1 if r["doc"] == "CN" else 1) for r in purch if r.get("rcm") and r.get("itc_avl", True))
    blocked = r2(sum(tax_of(b) for b in ((cls or {}).get("blocked") or [])))
    claimed = sum(g9.f("7J", k) for k in TAX)
    g2b_net = sum(_tax(m.get("gstr2b")) for m in rec_in.get("months") or [])
    itc_items = []
    if ds["purchases"]:
        itc_items = [
            {"reason": f"ITC in GSTR-2B not booked in the purchase register ({counts['portal_only']} document(s); includes invoices "
                       "booked inclusive of GST or not booked at all).", "amount": groups["portal_only"], "source_ref": "inward:portal_only"},
            {"reason": f"ITC booked in the purchase register but not in GSTR-2B ({counts['books_only']} document(s)).",
             "amount": groups["books_only"], "source_ref": "inward:books_only"},
            {"reason": f"Tax differences between the purchase register and GSTR-2B on the same invoices ({counts['mismatch']} document(s)).",
             "amount": groups["mismatch"], "source_ref": "inward:mismatch"},
            {"reason": f"Reverse-charge ITC claimed in GSTR-3B 4A(3) (Rs. {rcm3b:,.2f}) against RCM tax in the purchase register "
                       f"(Rs. {books_rcm_itc:,.2f}).", "amount": rcm3b - books_rcm_itc, "source_ref": "inward:rcm"},
            {"reason": f"ITC claimed in GSTR-3B / GSTR-9 (7J, Rs. {claimed:,.2f}) against GSTR-2B (Rs. {g2b_net:,.2f}) and RCM ITC: "
                       "reversals in GSTR-9 Table 7, prior-year credit and ITC taken in a different month.",
             "amount": claimed - g2b_net - rcm3b, "source_ref": "gstr9:7J"},
            {"reason": "Blocked credit under section 17(5) left out of ITC as per books (12A / 14R).", "amount": blocked,
             "source_ref": "books:blocked"},
            {"reason": f"GSTR-2B of the year's return periods (Rs. {g2b_net:,.2f}) against GSTR-2B entries for invoices dated in the "
                       f"year (Rs. {rows_portal:,.2f}): previous-year invoices reported this year and this year's invoices reported "
                       "in the next year's GSTR-2B.", "amount": g2b_net - rows_portal, "source_ref": "inward:2b_timing"},
        ]
    f12 = g9c.f("12F", "amount")
    if abs(f12) >= 1:
        b12, c12 = g9c.f("12B", "amount"), g9c.f("12C", "amount")
        out["13"] = _finish(itc_items + [
            {"reason": "ITC of earlier years claimed this year (12B).", "amount": -b12, "source_ref": "9c:12B"},
            {"reason": "ITC of this year to be claimed in later years (12C).", "amount": c12, "source_ref": "9c:12C"},
        ] if ds["purchases"] else [], f12, "input tax credit" + ("" if ds["purchases"] else " (upload the purchase register to identify the causes)"))
    t14 = g9c.f("14T", "amount")
    if abs(t14) >= 1:
        out["15"] = _finish([dict(i) for i in itc_items], t14,
                            "input tax credit on expenses" + ("" if ds["purchases"] else " (upload the purchase register to identify the causes)"))
    return out


UNRECONCILED = {"6": ("5R", "Un-reconciled turnover"), "8": ("7G", "Un-reconciled taxable turnover"),
                "10": ("9R", "Un-reconciled payment of tax"), "13": ("12F", "Un-reconciled ITC"), "15": ("14T", "Un-reconciled ITC (expense heads)")}


def unreconciled_amount(g9c: Form, table: str) -> float:
    rid = UNRECONCILED[table][0]
    if rid == "9R":
        return sum(g9c.f("9R", c) for c in TAX)
    return g9c.f(rid, "amount")
