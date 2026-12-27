"""Reconciliation, classification and exception engine for GSTR-9 / GSTR-9C.

Pure functions over the parsed documents of one annual-return workspace, so
everything is reproducible and testable without a database.
"""
from __future__ import annotations

import json
import logging
import os
import re
from collections import defaultdict
from datetime import date, timedelta
from typing import Any, Dict, Iterable, List, Optional, Tuple

from .parsers import fy_bounds, parse_date, period_date, r2
from backend.groq_models import text_model, tuning

logger = logging.getLogger(__name__)

TAX = ("iamt", "camt", "samt", "csamt")
AMT = ("txval",) + TAX
VALID_RATES = {0, 0.1, 0.25, 1, 1.5, 3, 5, 6, 7.5, 12, 18, 28, 40}
TOLERANCE = 1.0  # rupees per invoice before a difference counts


def zero() -> Dict[str, float]:
    return {k: 0.0 for k in AMT}


def add_to(acc: Dict[str, float], rec: dict, sign: float = 1.0) -> Dict[str, float]:
    for k in AMT:
        acc[k] = acc.get(k, 0.0) + sign * float(rec.get(k) or 0)
    return acc


def rounded(d: Dict[str, float]) -> Dict[str, float]:
    return {k: r2(v) for k, v in d.items()}


def tax_of(rec: dict) -> float:
    return sum(float(rec.get(k) or 0) for k in TAX)


def _d(s: str) -> Optional[date]:
    try:
        return date.fromisoformat(s) if s else None
    except ValueError:
        return None


# ── dataset ──────────────────────────────────────────────────────────────────


class FY:
    def __init__(self, fy: str):
        self.label = fy
        self.start, self.end = fy_bounds(fy)
        self.cutoff = date(self.end.year, 11, 30)          # next-FY window for amendments / ITC (Apr-Oct returns)
        self.next_last_period = date(self.end.year, 10, 1)

    def in_fy(self, d: Optional[date]) -> bool:
        return bool(d) and self.start <= d <= self.end

    def period_in_fy(self, p: str) -> bool:
        pd = period_date(p)
        return bool(pd) and self.start <= pd <= self.end

    def period_in_next_window(self, p: str) -> bool:
        pd = period_date(p)
        return bool(pd) and self.end < pd <= self.next_last_period

    def months(self) -> List[str]:
        out, y, m = [], self.start.year, 4
        for _ in range(12):
            out.append(f"{m:02d}{y}")
            m += 1
            if m == 13:
                m, y = 1, y + 1
        return out


def _dedupe(records: Iterable[dict], key) -> List[dict]:
    seen: Dict[Any, dict] = {}
    for rec in records:
        seen[key(rec)] = rec  # a later upload of the same document replaces the earlier one
    return list(seen.values())


def _pkey(p: str) -> str:
    return f"{p[2:]}{p[:2]}" if p and len(p) == 6 else ""


def _fold_amendments(records: List[dict]) -> List[dict]:
    """An amended invoice (GSTR-1 9A / GSTR-2B B2BA, CDNRA) replaces the original rather than adding to it: the
    original keeps its place with the amended figures, and the amendment row is dropped. An amendment whose original
    is not in the uploaded files stays as it is."""
    from .parsers import norm_invoice

    originals: Dict[tuple, List[dict]] = {}
    for r in records:
        if not r.get("amended"):
            originals.setdefault((r.get("gstin") or "", r["doc"], r["inv_key"] or r["inv_no"]), []).append(r)
    out = []
    for r in sorted((r for r in records if r.get("amended")), key=lambda r: _pkey(r.get("period") or "")):
        key = norm_invoice(r.get("orig_inv") or r["inv_no"])[0] or r["inv_key"] or r["inv_no"]
        cands = [o for o in originals.get((r.get("gstin") or "", r["doc"], key), [])
                 if _pkey(o.get("period") or "") <= _pkey(r.get("period") or "")]
        if not cands:
            out.append(r)
            continue
        o = max(cands, key=lambda o: _pkey(o.get("period") or ""))
        for k in AMT:
            o[k] = r.get(k, 0.0)
        for k in ("inv_no", "inv_key", "num_key", "date", "pos", "rate", "itc_avl", "rcm"):
            if r.get(k) not in (None, ""):
                o[k] = r[k]
        o["amended_in"] = r.get("period") or ""
    return [r for r in records if not r.get("amended")] + out


def build_dataset(docs: List[dict], fy_label: str) -> Dict[str, Any]:
    fy = FY(fy_label)
    g1, g2b, sales, purch, hsn, tb, assets = [], [], [], [], [], [], []
    g3b: Dict[str, dict] = {}
    nil = {"exempt": 0.0, "nil": 0.0, "nongst": 0.0}
    adv = zero()
    adv_adj = zero()
    fs: Dict[str, float] = {}
    sys_gstr9 = None
    g1_periods: set = set()
    g1_amend: List[dict] = []
    # A month uploaded both as portal JSON and as PDF is taken from the JSON (invoice-level); the PDF is ignored
    # for that month so nothing is counted twice.
    is_pdf = lambda m: (m or {}).get("source") == "pdf"  # noqa: E731
    json_g1 = {p for d in docs if d.get("doc_type") == "GSTR1_JSON" and not is_pdf(d.get("meta"))
               for p in (d.get("meta") or {}).get("periods") or []}
    g3b_src: Dict[str, str] = {}
    g1_pdf_periods: set = set()
    for doc in docs:
        kind = doc.get("doc_type")
        recs = doc.get("records") or []
        meta = doc.get("meta") or {}
        if kind == "GSTR1_JSON":
            pdf = is_pdf(meta)
            periods = [p for p in meta.get("periods") or [] if not (pdf and p in json_g1)]
            if pdf and not periods:
                continue
            g1.extend(r for r in recs if not (pdf and r.get("period") in json_g1))
            hsn.extend(meta.get("hsn") or [])
            for p in periods:
                if fy.period_in_fy(p):
                    g1_periods.add(p)
                    if pdf:
                        g1_pdf_periods.add(p)
            if any(fy.period_in_fy(p) for p in periods) or not meta.get("periods"):
                for k in nil:
                    nil[k] += float((meta.get("nil") or {}).get(k) or 0)
                add_to(adv, meta.get("advances") or {})
                add_to(adv_adj, meta.get("advances_adjusted") or {})
                g1_amend.extend(a for a in meta.get("amendments") or [] if fy.period_in_fy(a.get("period") or ""))
        elif kind == "GSTR3B_JSON":
            src = "pdf" if is_pdf(meta) else "json"
            for p in meta.get("periods") or []:
                key = p.get("period") or f"x{len(g3b)}"
                if src == "pdf" and g3b_src.get(key) == "json":
                    continue
                g3b[key] = p
                g3b_src[key] = src
        elif kind in ("GSTR2B_JSON", "GSTR2B_EXCEL"):
            g2b.extend(recs)
        elif kind in ("SALES_REGISTER", "SALES_RETURN_REGISTER"):     # returns come in as credit notes
            sales.extend(recs)
        elif kind in ("PURCHASE_REGISTER", "PURCHASE_RETURN_REGISTER"):
            purch.extend(recs)
        elif kind == "TRIAL_BALANCE":
            tb.extend(meta.get("ledgers") or [])
        elif kind == "FIXED_ASSET_REGISTER":
            assets.extend(meta.get("assets") or [])
        elif kind == "AUDITED_FINANCIALS_PDF":
            fs.update({k: v for k, v in (meta.get("figures") or {}).items() if v})
            fs.setdefault("_sources", {}).update(meta.get("sources") or {})
        elif kind == "SYS_GSTR9_JSON":
            sys_gstr9 = meta.get("gstr9")
    g1 = _dedupe(g1, lambda r: (r["period"], r["cat"], r["doc"], r["gstin"], r["inv_key"] or r["inv_no"], r.get("amended")))
    g2b = _dedupe(g2b, lambda r: (r["period"], r["cat"], r["doc"], r["gstin"], r["inv_key"] or r["inv_no"], r.get("amended")))
    g1 = _fold_amendments(g1)
    g2b = _fold_amendments(g2b)
    sales = _dedupe(sales, lambda r: (r["doc"], r["gstin"], r["inv_key"] or r["inv_no"], r["date"], r["hsn"], r["rate"], r["txval"]))
    purch = _dedupe(purch, lambda r: (r["doc"], r["gstin"], r["inv_key"] or r["inv_no"], r["date"], r["hsn"], r["ledger"], r["txval"]))
    for i, r in enumerate(sales):
        r["_id"] = f"S{i}"
    for i, r in enumerate(purch):
        r["_id"] = f"P{i}"
    for i, r in enumerate(g1):
        r["_id"] = f"G1-{i}"
    for i, r in enumerate(g2b):
        r["_id"] = f"G2-{i}"
    return {
        "fy": fy, "gstr1": g1, "gstr3b": g3b, "gstr2b": g2b, "sales": sales, "purchases": purch, "hsn": hsn,
        "tb": tb, "assets": assets, "fs": fs, "nil": {k: r2(v) for k, v in nil.items()}, "advances": rounded(adv),
        "advances_adjusted": rounded(adv_adj), "sys_gstr9": sys_gstr9, "gstr1_periods": sorted(g1_periods),
        "g1_amend": g1_amend, "g1_summary_periods": sorted(g1_pdf_periods),
        "g3b_pdf_periods": sorted(p for p, s in g3b_src.items() if s == "pdf"),
    }


# ── invoice matching ─────────────────────────────────────────────────────────


def _close(a: dict, b: dict, tol: float = TOLERANCE) -> bool:
    return abs(float(a.get("txval") or 0) - float(b.get("txval") or 0)) <= tol and abs(tax_of(a) - tax_of(b)) <= tol


DEFAULT_SETTINGS = {"tolerance": TOLERANCE, "fuzzy": True}


def settings_of(ret: Optional[dict]) -> Dict[str, Any]:
    s = dict(DEFAULT_SETTINGS)
    s.update({k: v for k, v in ((ret or {}).get("settings") or {}).items() if k in DEFAULT_SETTINGS or k in ("auto_ai", "auto_reasons")})
    try:
        s["tolerance"] = min(max(float(s.get("tolerance") or 0), 0.0), 100000.0)
    except (TypeError, ValueError):
        s["tolerance"] = TOLERANCE
    s["fuzzy"] = bool(s.get("fuzzy", True))
    return s


def match(books: List[dict], portal: List[dict], party_key: bool = True, tol: float = TOLERANCE, fuzzy: bool = True) -> List[dict]:
    """Exact number, then fuzzy number (FY tags / prefixes / zeros removed), then
    the last numeric run when the amounts also agree. Returns one row per pair or orphan.
    *tol* is the rupee difference still treated as matched; *fuzzy* off keeps only exact numbers."""
    def pk(r):
        return (r["gstin"] if party_key else "", r["doc"])

    pool: Dict[Tuple, Dict[str, List[dict]]] = defaultdict(lambda: {"raw": [], "key": [], "num": []})
    by_raw: Dict[Tuple, List[dict]] = defaultdict(list)
    by_key: Dict[Tuple, List[dict]] = defaultdict(list)
    by_num: Dict[Tuple, List[dict]] = defaultdict(list)
    for p in portal:
        by_raw[pk(p) + (str(p.get("inv_no") or "").strip().upper(),)].append(p)
        if p.get("inv_key"):
            by_key[pk(p) + (p["inv_key"],)].append(p)
        if p.get("num_key"):
            by_num[pk(p) + (p["num_key"],)].append(p)
    used: set = set()
    rows: List[dict] = []

    def take(bucket: List[dict], b: dict, need_close: bool) -> Optional[dict]:
        for p in bucket:
            if id(p) in used:
                continue
            if need_close and not _close(b, p, max(tol, 0.01 * float(b.get("txval") or 0))):
                continue
            used.add(id(p))
            return p
        return None

    for b in books:
        p = take(by_raw.get(pk(b) + (str(b.get("inv_no") or "").strip().upper(),), []), b, False)
        how = "exact"
        if p is None and fuzzy and b.get("inv_key"):
            p, how = take(by_key.get(pk(b) + (b["inv_key"],), []), b, False), "fuzzy"
        if p is None and fuzzy and b.get("num_key"):
            p, how = take(by_num.get(pk(b) + (b["num_key"],), []), b, True), "number+amount"
        rows.append(_pair(b, p, how, tol))
    for p in portal:
        if id(p) not in used:
            rows.append(_pair(None, p, "", tol))
    return rows


def _pair(b: Optional[dict], p: Optional[dict], how: str, tol: float = TOLERANCE) -> dict:
    if b and p:
        status = "matched" if _close(b, p, tol) else "mismatch"
    else:
        status = "books_only" if b else "portal_only"
    base = b or p
    diff = {k: r2(float((b or {}).get(k) or 0) - float((p or {}).get(k) or 0)) for k in AMT}
    return {"status": status, "how": how, "gstin": base.get("gstin"), "name": (b or {}).get("name") or (p or {}).get("name") or "",
            "doc": base.get("doc"), "inv_no": (b or p).get("inv_no"), "date": (b or p).get("date"),
            "books": _slim(b), "portal": _slim(p), "diff": diff}


def _slim(r: Optional[dict]) -> Optional[dict]:
    if not r:
        return None
    keep = ("_id", "src", "period", "doc", "cat", "gstin", "name", "inv_no", "date", "txval", "iamt", "camt", "samt",
            "csamt", "rate", "hsn", "ledger", "rcm", "itc_avl", "itc_type", "amended")
    return {k: r.get(k) for k in keep}


# ── outward / inward matrices ────────────────────────────────────────────────

OUT_TAXED = {"B2B", "B2CL", "B2CS", "B2C", "EXPWP", "SEZWP", "DE", "ECO"}  # ECO95_SUP: tax paid by the operator


def _month(d: str) -> str:
    dd = _d(d)
    return f"{dd.month:02d}{dd.year}" if dd else ""


def outward(ds: dict, settings: Optional[dict] = None) -> Dict[str, Any]:
    st = settings or DEFAULT_SETTINGS
    fy: FY = ds["fy"]
    g1_cur = [r for r in ds["gstr1"] if fy.period_in_fy(r["period"])]
    g1_next = [r for r in ds["gstr1"] if fy.period_in_next_window(r["period"]) and fy.in_fy(_d(r["date"]))]
    sales = [r for r in ds["sales"] if fy.in_fy(_d(r["date"])) or not r["date"]]
    # B2C sales are reported as state/rate summaries and nil/exempt/non-GST as totals: compared in aggregate below
    inv_level = lambda rs: [r for r in rs if r["cat"] not in ("B2CS", "B2C", "ECO", "ECO95_SUP", "NIL", "EXEMPT", "NONGST")  # noqa: E731
                            and not r.get("summary")]
    # months whose GSTR-1 came as a PDF have table totals only: those months are compared in total, not invoice by invoice
    summary_months = set(ds.get("g1_summary_periods") or [])
    sales_inv = [r for r in sales if _month(r["date"]) not in summary_months] if summary_months else sales
    rows = match(inv_level(sales_inv), inv_level(g1_cur + g1_next), tol=st["tolerance"], fuzzy=st["fuzzy"])
    for row in rows:
        p = row.get("portal") or {}
        row["spillover"] = bool(p and fy.period_in_next_window(p.get("period") or ""))
    months = []
    for m in fy.months():
        bk = zero()
        for r in sales:
            if _month(r["date"]) == m and r["cat"] not in ("NIL", "EXEMPT", "NONGST"):
                add_to(bk, r, -1 if r["doc"] == "CN" else 1)
        g1 = zero()
        for r in g1_cur:
            if r["period"] == m:
                add_to(g1, r, -1 if r["doc"] == "CN" else 1)
        for a in ds.get("g1_amend") or []:  # GSTR-1 amendments (9A/9C/10) feed GSTR-3B of the month they are made in
            if a.get("period") == m and a.get("cat") not in ("EXPWOP", "SEZWOP", "RCM_OUT"):
                add_to(g1, a)
        b3 = ds["gstr3b"].get(m) or {}
        t3 = zero()
        for key in ("osup_det", "osup_zero"):
            add_to(t3, b3.get(key) or {})
        months.append({"period": m, "books": rounded(bk), "gstr1": rounded(g1), "gstr3b": rounded(t3),
                       "has_3b": bool(b3), "g1_vs_3b_tax": r2(tax_of(g1) - tax_of(t3)), "books_vs_g1_tax": r2(tax_of(bk) - tax_of(g1))})
    b2c_books = zero()
    for r in sales:
        if r["cat"] in ("B2C",):
            add_to(b2c_books, r, -1 if r["doc"] == "CN" else 1)
    b2c_portal = zero()
    for r in g1_cur:
        if r["cat"] in ("B2CS", "B2CL"):
            add_to(b2c_portal, r, -1 if r["doc"] == "CN" else 1)
    return {"rows": rows, "months": months, "b2c": {"books": rounded(b2c_books), "gstr1": rounded(b2c_portal)},
            "counts": _counts(rows), "spillover": [r for r in rows if r["spillover"]],
            "summary_months": sorted(summary_months)}


def inward(ds: dict, settings: Optional[dict] = None) -> Dict[str, Any]:
    st = settings or DEFAULT_SETTINGS
    fy: FY = ds["fy"]
    g2_fy = [r for r in ds["gstr2b"] if fy.in_fy(_d(r["date"])) and (fy.period_in_fy(r["period"]) or fy.period_in_next_window(r["period"]) or not r["period"])]
    purch = [r for r in ds["purchases"] if (fy.in_fy(_d(r["date"])) or not r["date"]) and r["cat"] not in ("IMPS",)]
    rows = match([r for r in purch if r["cat"] not in ("IMPG",)], [r for r in g2_fy if r["cat"] not in ("IMPG", "ISD")],
                 tol=st["tolerance"], fuzzy=st["fuzzy"])
    for row in rows:
        p = row.get("portal") or {}
        row["next_fy_2b"] = bool(p and fy.period_in_next_window(p.get("period") or ""))
    months = []
    for m in fy.months():
        bk = zero()
        for r in purch:
            if _month(r["date"]) == m and not r["rcm"]:
                add_to(bk, r, -1 if r["doc"] == "CN" else 1)
        g2 = zero()
        for r in ds["gstr2b"]:
            if r["period"] == m and r["itc_avl"] and not r["rcm"]:
                add_to(g2, r, -1 if r["doc"] == "CN" else 1)
        b3 = ds["gstr3b"].get(m) or {}
        avl, rcm_itc = zero(), zero()
        for ty, v in (b3.get("itc_avl") or {}).items():
            # reverse-charge ITC (4A(3)) never appears in GSTR-2B, so it is kept out of the 3B-vs-2B comparison
            add_to(rcm_itc if str(ty).upper() == "ISRC" else avl, v)
        months.append({"period": m, "books": rounded(bk), "gstr2b": rounded(g2), "gstr3b_itc": rounded(avl),
                       "gstr3b_rcm_itc": rounded(rcm_itc), "has_3b": bool(b3),
                       "itc_3b_vs_2b": r2(tax_of(avl) - tax_of(g2)), "books_vs_2b": r2(tax_of(bk) - tax_of(g2))})
    prior_fy = [r for r in ds["gstr2b"] if fy.period_in_fy(r["period"]) and _d(r["date"]) and _d(r["date"]) < fy.start]
    next_fy = [r for r in g2_fy if fy.period_in_next_window(r["period"])]
    return {"rows": rows, "months": months, "counts": _counts(rows),
            "prior_fy_2b": [_slim(r) for r in prior_fy], "next_fy_2b": [_slim(r) for r in next_fy]}


def _counts(rows: List[dict]) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    for st in ("matched", "mismatch", "books_only", "portal_only"):
        sel = [r for r in rows if r["status"] == st]
        out[st] = {"count": len(sel),
                   "books_tax": r2(sum(tax_of(r["books"] or {}) for r in sel)),
                   "portal_tax": r2(sum(tax_of(r["portal"] or {}) for r in sel))}
    total = len(rows) or 1
    out["match_rate"] = r2(100.0 * out["matched"]["count"] / total)
    out["auto_paired"] = r2(100.0 * sum(1 for r in rows if r["books"] and r["portal"]) / total)
    return out


# ── ITC classification & exceptions ──────────────────────────────────────────

CG_WORDS = ("fixed asset", "capital", "plant", "machinery", "machine", "computer", "laptop", "server", "printer",
            "furniture", "fixture", "equipment", "air condition", "air conditioner", "generator", "vehicle", "tools", "mould",
            "building", "electrical installation", "office equipment", "mobile phone", "television", "refrigerator", "camera",
            "cctv", "projector", "inverter", "ups")
# goods even when the ledger name also says "printing" (Tally's "Printing and Stationery", packing material)
GOODS_WORDS = ("stationery", "stationary", "packing material", "packaging material", "consumable")
# a ledger that is an expense on such an item (mobile phone bills, computer repairs) is not the item itself
CG_EXPENSE_WORDS = ("expense", "charges", "bill", "recharge", "repair", "maintenance", "maintanace", "rent", "hire", "amc", "insurance")
SERVICE_WORDS = ("rent", "professional", "legal", "audit", "consult", "freight", "courier", "transport", "telephone",
                 "mobile", "internet", "broadband", "software subscription", "saas", "cloud", "repair", "maintenance",
                 "advertis", "marketing", "commission", "brokerage", "security", "housekeeping", "manpower", "travel",
                 "hotel", "insurance", "bank charges", "service", "contract labour", "job work", "testing", "training",
                 "event", "printing", "hire charges", "licence fee", "subscription",
                 # full words for the stems above (matching is whole-word): Tally ledger names as people write them
                 "transportation", "consultancy", "consultant", "consulting", "advertisement", "advertising", "accounting fee",
                 "audit fee", "professional fee", "legal fee", "seminar", "conference", "software", "repair and maintanace",
                 "maintanace", "travelling", "traveling", "courier services")
CG_CHAPTERS = ("84", "85", "87", "90", "94")
BLOCKED = [
    ("17(5)(a)", "Motor vehicle for transport of persons", ("motor car", " car ", "car purchase", "scooter", "motorcycle", "motor bike", "two wheeler", "four wheeler")),
    ("17(5)(ab)", "Insurance / repair of such motor vehicles", ("car insurance", "vehicle insurance", "car repair", "car service", "car servicing", "vehicle servicing")),
    ("17(5)(b)(i)", "Food, beverages, outdoor catering", ("food", "beverage", "catering", "canteen", "restaurant", "meal", "lunch", "dinner", "snacks", "refreshment", "tea and coffee", "coffee", "sweets")),
    ("17(5)(b)(i)", "Beauty / health / cosmetic services", ("beauty", "salon", " spa", "cosmetic", "plastic surgery", "medical treatment", "hospital")),
    ("17(5)(b)(i)", "Life or health insurance", ("life insurance", "health insurance", "mediclaim", "group medical")),
    ("17(5)(b)(i)", "Renting / hiring of motor vehicles", ("rent a cab", "rent-a-cab", "cab hire", "car hire", "car rental", "taxi")),
    ("17(5)(b)(ii)", "Club / health & fitness membership", ("club", "membership fee", "gym", "fitness")),
    ("17(5)(b)(iii)", "Travel benefits to employees on vacation", ("leave travel", " ltc", "holiday package", "vacation")),
    ("17(5)(c)/(d)", "Works contract / construction of immovable property", ("construction", "civil work", "works contract", "building work", "renovation", "interior work")),
    ("17(5)(g)", "Personal consumption", ("personal", "for director use", "residence")),
    ("17(5)(h)", "Gifts, free samples, goods lost or written off", ("gift", "free sample", "written off", "write off", "stolen", "destroyed")),
]
NOT_BLOCKED = ("goods carriage", "truck", "tempo", "transport of goods", "freight", "employee transport as per law")


def classify_itc(rec: dict, asset_keys: set) -> Tuple[str, str, float]:
    """(itc_type, reason, confidence) — ip inputs, cg capital goods, is input services."""
    raw = (rec.get("itc_type") or "").lower()
    if raw:
        if "capital" in raw:
            return "cg", "ITC type given in the register", 0.99
        if "service" in raw:
            return "is", "ITC type given in the register", 0.99
        if "input" in raw:
            return "ip", "ITC type given in the register", 0.99
    if rec.get("inv_key") and rec["inv_key"] in asset_keys:
        return "cg", "Invoice is in the fixed asset register", 0.97
    if asset_match(rec, asset_keys):
        return "cg", "Voucher is an addition in the fixed asset register", 0.97
    text = f" {rec.get('ledger', '')} {rec.get('desc', '')} ".lower()
    hsn = str(rec.get("hsn") or "")
    if hsn.startswith("99"):
        return "is", f"SAC {hsn} (services)", 0.95
    if _has(text, GOODS_WORDS) and not hsn.startswith("99"):
        return "ip", "Goods ledger (stationery / packing material)", 0.8
    if _has(text, CG_WORDS) and not _has(text, CG_EXPENSE_WORDS):
        return "cg", "Capital asset in ledger / description", 0.85
    if hsn[:2] in CG_CHAPTERS and any(w in text for w in ("asset", "capital", "machine", "equipment", "computer")):
        return "cg", f"HSN chapter {hsn[:2]} with capital wording", 0.8
    if _has(text, SERVICE_WORDS):
        return "is", "Service ledger / description", 0.8
    if hsn:
        return "ip", f"HSN {hsn} (goods)", 0.75
    return "ip", "Default: goods / inputs", 0.55


def _has(text: str, words: Iterable[str]) -> bool:
    """Whole-word match that also accepts plurals ("Furnitures", "Laptops", "Air Conditioners")."""
    return any(re.search(r"(?<![a-z])" + re.escape(w.strip()) + r"(?:s|es)?(?![a-z])", text) for w in words)


def asset_keys_of(assets: List[dict]) -> set:
    """Keys that tie a purchase voucher to a fixed asset addition: the invoice number, the Tally voucher number with
    its date, and the date with the cost (a Tally ledger report gives the voucher number, not the supplier's)."""
    keys = set()
    for a in assets:
        if a.get("inv_key"):
            keys.add(a["inv_key"])
        if a.get("vch_no") and a.get("date"):
            keys.add(("vch", str(a["vch_no"]).strip().upper(), a["date"]))
        if a.get("date") and a.get("cost"):
            keys.add(("cost", a["date"], round(float(a["cost"]))))
    return keys


def asset_match(rec: dict, keys: set) -> bool:
    vch = str(rec.get("vch_no") or "").strip().upper()
    for d in {rec.get("vch_date"), rec.get("date")} - {None, ""}:
        if vch and ("vch", vch, d) in keys:
            return True
        if ("cost", d, round(float(rec.get("txval") or 0))) in keys:
            return True
    return False


def blocked_credit(rec: dict) -> Optional[Tuple[str, str]]:
    text = f" {rec.get('ledger', '')} {rec.get('desc', '')} ".lower()
    if _has(text, NOT_BLOCKED):
        return None
    for sec, label, words in BLOCKED:
        if _has(text, words):
            return sec, label
    return None


def classify_purchases(ds: dict, overrides: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
    fy: FY = ds["fy"]
    overrides = overrides or {}
    asset_keys = asset_keys_of(ds["assets"])
    lines, blocked = [], []
    totals = {t: zero() for t in ("ip", "cg", "is")}
    for r in ds["purchases"]:
        if r["doc"] == "CN" or not (fy.in_fy(_d(r["date"])) or not r["date"]):
            continue
        typ, why, conf = classify_itc(r, asset_keys)
        if r["_id"] in overrides:
            typ, why, conf = overrides[r["_id"]], "Set by reviewer", 1.0
        r["itc_type_final"] = typ
        add_to(totals[typ], r)
        lines.append({"id": r["_id"], "name": r.get("name"), "inv_no": r.get("inv_no"), "date": r.get("date"),
                      "ledger": r.get("ledger"), "desc": r.get("desc"), "hsn": r.get("hsn"), "tax": r2(tax_of(r)),
                      "itc_type": typ, "reason": why, "confidence": conf, "rcm": r.get("rcm"), "cat": r.get("cat")})
        hit = blocked_credit(r)
        if hit and tax_of(r) > 0:
            blocked.append({"id": r["_id"], "section": hit[0], "reason": hit[1], "name": r.get("name"), "inv_no": r.get("inv_no"),
                            "date": r.get("date"), "ledger": r.get("ledger"), "desc": r.get("desc"),
                            **{k: r2(r.get(k) or 0) for k in AMT}, "itc_claimed": r.get("itc_avl", True)})
    return {"lines": lines, "totals": {k: rounded(v) for k, v in totals.items()}, "blocked": blocked,
            "low_confidence": sum(1 for l in lines if l["confidence"] < 0.7)}


def rule37(ds: dict) -> Dict[str, Any]:
    """Invoices not paid within 180 days of the invoice date (ITC to be reversed)."""
    fy: FY = ds["fy"]
    rows, have_info = [], False
    for r in ds["purchases"]:
        if r["doc"] == "CN" or not fy.in_fy(_d(r["date"])) or r.get("rcm"):
            continue
        inv_d = _d(r["date"])
        pay_d = _d(r.get("payment_date") or "")
        outstanding = float(r.get("outstanding") or 0)
        if pay_d or outstanding:
            have_info = True
        due = inv_d + timedelta(days=180)
        late = (pay_d and (pay_d - inv_d).days > 180) or (not pay_d and outstanding > 0 and due <= fy.end)
        if late:
            share = 1.0
            gross = float(r.get("txval") or 0) + tax_of(r)
            if not pay_d and outstanding > 0 and gross > 0:
                share = min(1.0, outstanding / gross)
            rows.append({"id": r["_id"], "name": r.get("name"), "inv_no": r.get("inv_no"), "date": r["date"],
                         "payment_date": r.get("payment_date") or "", "days": (pay_d - inv_d).days if pay_d else (fy.end - inv_d).days,
                         "outstanding": r2(outstanding), **{k: r2(float(r.get(k) or 0) * share) for k in TAX}})
    tot = zero()
    for row in rows:
        add_to(tot, row)
    return {"rows": rows, "total": rounded(tot), "has_payment_data": have_info}


def rule42_43(ds: dict, cls: dict, turnover: dict) -> Dict[str, Any]:
    """Estimated proportionate reversal for exempt / non-GST turnover (to be reviewed)."""
    exempt = float(turnover.get("exempt", 0))
    total = float(turnover.get("total", 0))
    ratio = exempt / total if total > 0 else 0.0
    common = zero()
    for k in ("ip", "is"):
        add_to(common, cls["totals"][k])
    r42 = {k: r2(common[k] * ratio) for k in TAX}
    fy: FY = ds["fy"]
    r43 = {k: 0.0 for k in TAX}
    for r in ds["purchases"]:
        if r.get("itc_type_final") == "cg" and fy.in_fy(_d(r["date"])):
            d = _d(r["date"])
            months_left = (fy.end.year - d.year) * 12 + (fy.end.month - d.month) + 1
            for k in TAX:
                r43[k] += float(r.get(k) or 0) / 60.0 * months_left * ratio
    return {"ratio": round(ratio, 6), "exempt_turnover": r2(exempt), "total_turnover": r2(total),
            "rule42": r42, "rule43": {k: r2(v) for k, v in r43.items()},
            "note": "Estimate: assumes all inputs / input services and capital goods are common credit. Adjust for credit used exclusively for taxable or exempt supplies."}


def hsn_checks(rows: List[dict], aggregate_turnover: float, kind: str) -> Dict[str, Any]:
    need = 6 if aggregate_turnover > 5e7 else 4
    issues, by_hsn = [], defaultdict(set)
    for row in rows:
        code = str(row.get("hsn") or "")
        if row.get("rate") is not None:
            by_hsn[code].add(float(row["rate"]))
        problems = []
        if not code:
            problems.append("HSN/SAC missing")
        elif not code.isdigit():
            problems.append("HSN/SAC must be digits")
        elif len(code) < need:
            problems.append(f"{len(code)}-digit code; {need} digits required at this turnover")
        if row.get("rate") is not None and float(row["rate"]) not in VALID_RATES:
            problems.append(f"Rate {row['rate']}% is not a GST rate")
        if code.startswith("99") and str(row.get("uqc") or "").upper() not in ("", "NA", "OTH", "OTHERS"):
            problems.append("SAC (service) reported with a goods unit (UQC should be NA)")
        if problems:
            issues.append({"hsn": code, "desc": row.get("desc", ""), "txval": r2(row.get("txval") or 0), "rate": row.get("rate"),
                           "problems": problems})
    for code, rates in by_hsn.items():
        if len(rates) > 1 and code:
            issues.append({"hsn": code, "desc": "", "txval": 0, "rate": None,
                           "problems": [f"Same code reported at several rates: {', '.join(str(r) for r in sorted(rates))}% — check the rate schedule"]})
    return {"required_digits": need, "issues": issues, "kind": kind}


# ── AI layer (optional; everything above works without it) ───────────────────


async def llm_json(prompt: str, max_tokens: int = 1800) -> Optional[Any]:
    """JSON from the configured model (Groq, else Gemini). None when unavailable.
    Only aggregated figures / ledger text are sent, never documents."""
    groq = os.getenv("GROQ_API_KEY", "")
    try:
        if groq:
            from openai import AsyncOpenAI
            client = AsyncOpenAI(api_key=groq, base_url="https://api.groq.com/openai/v1")
            model = text_model("GST_ANNUAL_LLM_MODEL")
            resp = await client.chat.completions.create(
                model=model, extra_body=tuning(model),
                messages=[{"role": "system", "content": "You are an Indian GST expert (CA). Reply with JSON only."},
                          {"role": "user", "content": prompt}],
                temperature=0.1, max_tokens=max_tokens + 1200, response_format={"type": "json_object"},
            )
            return json.loads(resp.choices[0].message.content or "null")
        gem = os.getenv("GEMINI_API_KEY", "")
        if gem:
            from google import genai
            client = genai.Client(api_key=gem)
            resp = await client.aio.models.generate_content(
                model=os.getenv("GST_ANNUAL_GEMINI_MODEL", "gemini-2.5-flash"),
                contents="You are an Indian GST expert (CA). Reply with JSON only.\n\n" + prompt,
                config={"response_mime_type": "application/json", "temperature": 0.1},
            )
            return json.loads(resp.text or "null")
    except Exception:
        logger.warning("GST annual AI call failed", exc_info=True)
    return None


async def ai_classify(lines: List[dict]) -> Dict[str, str]:
    """Refine low-confidence ITC types. Returns id -> ip/cg/is."""
    todo = [l for l in lines if l["confidence"] < 0.7][:150]
    if not todo:
        return {}
    # no party names or GSTINs leave the server: ledger, description and HSN are enough to classify
    payload = [{"id": l["id"], "ledger": l.get("ledger"), "desc": l.get("desc"), "hsn": l.get("hsn")} for l in todo]
    out = await llm_json(
        "Classify each purchase line's input tax credit for GSTR-9 Table 6B as 'ip' (inputs: goods used in business), "
        "'cg' (capital goods: assets capitalised) or 'is' (input services). Return {\"items\":[{\"id\":..,\"type\":..}]}.\n"
        + json.dumps(payload, ensure_ascii=False))
    res = {}
    for item in (out or {}).get("items", []) if isinstance(out, dict) else []:
        if item.get("type") in ("ip", "cg", "is") and item.get("id"):
            res[str(item["id"])] = item["type"]
    return res


async def ai_hsn_suggest(items: List[dict]) -> Dict[str, dict]:
    todo = items[:100]
    if not todo:
        return {}
    out = await llm_json(
        "For each item suggest the most likely 6-digit (or 8-digit) Indian HSN/SAC code and the GST rate in force "
        "(rates changed on 22-Sep-2025 to 5/18/40 slabs for most goods). Return "
        "{\"items\":[{\"key\":..,\"hsn\":..,\"rate\":..,\"confidence\":0-1,\"note\":..}]}.\n"
        + json.dumps([{"key": i["key"], "desc": i.get("desc"), "current_hsn": i.get("hsn")} for i in todo], ensure_ascii=False))
    return {str(i.get("key")): i for i in ((out or {}).get("items") or []) if isinstance(out, dict) and i.get("key")}


def rule_reasons(table: str, diff: float, bridge: List[dict]) -> List[dict]:
    """Deterministic, reviewable reason drafts (used as-is or as the AI's starting point)."""
    out = []
    for item in bridge:
        if abs(item.get("amount", 0)) >= 1:
            out.append({"text": item["reason"], "amount": r2(item["amount"]), "source": "rule"})
    rest = diff - sum(i["amount"] for i in out)
    if abs(rest) >= 1:
        label = {"6": "turnover", "8": "taxable turnover", "10": "tax paid", "13": "input tax credit", "15": "input tax credit"}.get(table, "amount")
        if out and abs(rest) <= 5000:
            text = f"Rounding difference of Rs. {abs(rest):,.2f} (financial statements are presented in rounded units)."
        else:
            text = f"Balance difference in {label} of Rs. {abs(rest):,.2f} under review; supporting reconciliation to be attached."
        out.append({"text": text, "amount": r2(rest), "source": "rule"})
    return out


async def ai_reasons(table: str, context: dict) -> Optional[List[dict]]:
    out = await llm_json(
        f"Draft concise, legally sound reasons for GSTR-9C Table {table} (unreconciled difference). Use the exact figures. "
        "Each reason must state the cause, the amount and the statutory basis (e.g. section 15, Schedule I, rule 37) where relevant. "
        "Do not invent causes not supported by the figures. Return {\"reasons\":[{\"text\":..,\"amount\":..}]}.\n"
        + json.dumps(context, ensure_ascii=False, default=str), max_tokens=1200)
    reasons = (out or {}).get("reasons") if isinstance(out, dict) else None
    if not reasons:
        return None
    return [{"text": str(r.get("text") or "")[:800], "amount": r2(float(r.get("amount") or 0)), "source": "ai"} for r in reasons if r.get("text")]


# ── risk simulator ───────────────────────────────────────────────────────────

SEV_POINTS = {"High": 25, "Medium": 10, "Low": 3}


def risk_checks(g9: Dict[str, dict], g9c: Dict[str, dict], ds: dict, rec_out: dict, rec_in: dict, cls: dict, r37: dict,
                hsn: dict, aggregate_turnover: float, reasons: Optional[Dict[str, List[dict]]] = None) -> Dict[str, Any]:
    v = lambda form, row, col="tax": _val(form, row, col, g9 if form == "gstr9" else g9c)  # noqa: E731
    checks: List[dict] = []

    def add(cid, sev, title, amount, detail, fix, tables):
        checks.append({"id": cid, "severity": sev, "title": title, "amount": r2(amount), "detail": detail,
                       "resolution": fix, "tables": tables})

    # 1. GSTR-1 liability vs GSTR-3B paid, month by month
    short = [(m["period"], m["g1_vs_3b_tax"]) for m in rec_out["months"] if m["has_3b"] and m["g1_vs_3b_tax"] > max(1000, TOLERANCE)]
    if short:
        amt = sum(x for _, x in short)
        add("g1_gt_3b", "High", "GSTR-1 tax liability is higher than tax declared in GSTR-3B", amt,
            f"{len(short)} month(s): " + ", ".join(f"{p[:2]}/{p[2:]} Rs.{a:,.0f}" for p, a in short[:6]),
            "Pay the difference with interest through DRC-03 (or in GSTR-9 Table 9 / 14) before filing; scrutiny under ASMT-10 is likely otherwise.",
            ["9", "14"])
    # 2. 3B ITC vs 2B ITC
    itc3b = sum(tax_of(m["gstr3b_itc"]) for m in rec_in["months"])
    itc2b = sum(tax_of(m["gstr2b"]) for m in rec_in["months"])
    if itc3b - itc2b > max(5000, 0.05 * itc2b):
        add("itc_3b_gt_2b", "High", "ITC claimed in GSTR-3B exceeds ITC available in GSTR-2B", itc3b - itc2b,
            f"GSTR-3B ITC Rs.{itc3b:,.0f} vs GSTR-2B Rs.{itc2b:,.0f} (section 16(2)(aa)).",
            "Identify the invoices behind the excess (Inward matrix: books-only rows); reverse ineligible ITC in Table 7H / DRC-03.",
            ["6", "8"])
    # 3. Table 8D negative
    d8 = v("gstr9", "8D")
    if d8 < -1000:
        add("8d_negative", "High", "ITC availed is more than ITC appearing in GSTR-2B (Table 8D negative)", -d8,
            "Table 8D = 8A − (8B + 8C) is negative.", "Verify 8B/8C; excess ITC must be reversed with interest.", ["8"])
    elif d8 > 10000:
        add("8d_lapse", "Low", "ITC in GSTR-2B not availed (will lapse)", d8,
            "Positive 8D: ITC available but not claimed by the time limit.", "Confirm whether it is ineligible (8F) or genuinely not availed (8E).", ["8"])
    # 4. RCM
    rcm_books = sum(tax_of(r) for r in ds["purchases"] if r.get("rcm") and r["doc"] != "CN" and ds["fy"].in_fy(_d(r["date"])))
    rcm_paid = v("gstr9", "4G")
    rcm_itc = v("gstr9", "6C") + v("gstr9", "6D")
    if rcm_books - rcm_paid > 1000:
        add("rcm_unpaid", "High", "Reverse-charge liability in books not paid in GSTR-3B", rcm_books - rcm_paid,
            f"RCM per books Rs.{rcm_books:,.0f} vs Table 4G Rs.{rcm_paid:,.0f}.", "Pay RCM through DRC-03 with interest (cash only).", ["4G", "6C", "6D"])
    if rcm_itc - rcm_paid > 1000:
        add("rcm_itc_gt_paid", "High", "RCM ITC claimed exceeds RCM tax paid", rcm_itc - rcm_paid,
            f"Tables 6C+6D Rs.{rcm_itc:,.0f} vs 4G Rs.{rcm_paid:,.0f}.", "Reverse the excess ITC (Table 7H).", ["6C", "6D", "4G"])
    # 5. HSN summary vs turnover
    hsn_tx = sum(float(h.get("txval") or 0) for h in ds["hsn"] if ds["fy"].period_in_fy(h.get("period") or ""))
    t4 = v("gstr9", "4N", "txval") + v("gstr9", "5M", "txval") - v("gstr9", "4G", "txval")
    if hsn_tx and abs(hsn_tx - t4) > max(10000, 0.01 * t4):
        add("hsn_vs_t4", "Medium", "HSN summary (Table 17) does not agree with turnover in Tables 4 and 5", hsn_tx - t4,
            f"HSN taxable Rs.{hsn_tx:,.0f} vs Tables 4/5 Rs.{t4:,.0f}.", "Correct HSN-wise summary in Table 17; departmental analytics compare these.", ["17", "4", "5"])
    # 6. Books vs GSTR-1
    bk = sum(m["books"]["txval"] for m in rec_out["months"])
    g1 = sum(m["gstr1"]["txval"] for m in rec_out["months"])
    if ds["sales"] and abs(bk - g1) > max(50000, 0.01 * max(bk, g1)):
        add("books_vs_g1", "Medium" if abs(bk - g1) < 0.05 * max(bk, g1, 1) else "High",
            "Turnover in books differs from GSTR-1", bk - g1, f"Books Rs.{bk:,.0f} vs GSTR-1 Rs.{g1:,.0f}.",
            "Review the Outward matrix (books-only / portal-only invoices); report missed supplies in Table 10 or pay via DRC-03.", ["4", "10", "11"])
    # 7. Blocked credit
    blk = sum(tax_of(b) for b in cls["blocked"] if b.get("itc_claimed", True))
    if blk > 1000:
        add("blocked_17_5", "Medium", "Possible blocked credit under section 17(5)", blk,
            f"{len(cls['blocked'])} purchase line(s) look blocked (food, motor vehicles, club, gifts…).",
            "Confirm each line; report ineligible ITC in Table 7E and reverse if it was claimed.", ["7E"])
    # 8. Rule 37
    r37_tax = tax_of(r37["total"])
    if r37_tax > 1000:
        add("rule37", "High", "Suppliers not paid within 180 days (Rule 37)", r37_tax,
            f"{len(r37['rows'])} invoice(s) unpaid beyond 180 days.", "Reverse the ITC in GSTR-3B (Table 7A); it can be re-claimed on payment.", ["7A"])
    elif not r37["has_payment_data"] and ds["purchases"]:
        add("rule37_data", "Low", "Rule 37 not checked", 0, "The purchase register has no payment date / outstanding column.",
            "Add payment dates (or an outstanding amount) to the purchase register and upload again.", ["7A"])
    # 9. HSN quality
    if hsn["issues"]:
        add("hsn_quality", "Low", "HSN / rate issues in Table 17", 0, f"{len(hsn['issues'])} line(s) with missing, short or invalid codes / rates.",
            f"Use {hsn['required_digits']}-digit codes and valid rates; see the HSN validator.", ["17", "18"])
    # 10. Unreconciled 9C differences (only meaningful once books / financial statements are in)
    has_fin = bool(ds["fs"] or ds["tb"] or ds["sales"] or ds["purchases"])
    if not has_fin and aggregate_turnover > 5e7:
        add("9c_inputs", "Medium", "GSTR-9C needs the books", 0,
            "Only returns were uploaded, so GSTR-9C Tables 5-14 cannot be reconciled yet.",
            "Upload the audited financial statements (PDF) or trial balance, and the sales / purchase registers.", ["9C"])
    nine_c = (("5R", "Unreconciled turnover (GSTR-9C 5R)", "6"), ("7G", "Unreconciled taxable turnover (7G)", "8"),
              ("12F", "Unreconciled ITC (12F)", "13"))
    for row, title, tbl in (nine_c if has_fin else ()):
        amt = _val("gstr9c", row, "amount", g9c)
        if abs(amt) > 1000:
            given = (reasons or {}).get(tbl) or []
            explained = sum(float(x.get("amount") or 0) for x in given)
            if given and abs(explained - amt) < 1:
                add(f"9c_{row}", "Low", f"{title} — explained", amt, f"{len(given)} reason(s) in GSTR-9C Table {tbl} account for the difference.",
                    "Keep the supporting reconciliation on file; pay any tax that the reasons show as short.", [row])
            else:
                add(f"9c_{row}", "Medium", title, amt,
                    "Needs reasons in GSTR-9C and, where tax is short, payment." + (f" Reasons cover Rs. {explained:,.0f} of it." if given else ""),
                    f"Use Auto-Bridge / AI Reasons for Table {tbl}.", [row])
    # 11. Spillover
    spill = rec_out.get("spillover") or []
    if spill:
        add("spillover", "Low", "Current-year supplies reported in next year's GSTR-1", sum(float((r.get("portal") or {}).get("txval") or 0) for r in spill),
            f"{len(spill)} document(s) dated in the year were reported in returns of Apr–Oct next year.", "They are carried to Tables 10 / 11; confirm tax was paid with interest.", ["10", "11"])
    # 12. Filing obligations
    if aggregate_turnover > 5e7:
        add("9c_required", "Low", "GSTR-9C (self-certified) is mandatory", 0, "Aggregate turnover above Rs. 5 crore.", "Complete Step 5 before filing GSTR-9.", ["9C"])
    score = min(100, sum(SEV_POINTS[c["severity"]] for c in checks if c["id"] not in ("9c_required",)))
    level = "High" if score >= 50 else "Medium" if score >= 20 else "Low"
    order = {"High": 0, "Medium": 1, "Low": 2}
    checks.sort(key=lambda c: (order[c["severity"]], -abs(c["amount"])))
    return {"score": score, "level": level, "checks": checks}


def _val(form: str, row: str, col: str = "tax", table: Optional[Dict[str, dict]] = None) -> float:
    r = (table or {}).get(row)
    if not r:
        return 0.0
    f = r.get("final") or {}
    if col == "tax":
        return float(sum(float(f.get(k) or 0) for k in TAX))
    return float(f.get(col) or 0)
