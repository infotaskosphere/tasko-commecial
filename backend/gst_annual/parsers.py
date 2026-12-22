"""Zero-prep ingestion for GSTR-9 / GSTR-9C.

Every file is recognised from its content (not its name) and turned into
normalised records:

    GSTR1_JSON        portal GSTR-1 / GSTR-1A / IFF JSON (any month, or several)
    GSTR3B_JSON       portal GSTR-3B JSON (monthly / quarterly)
    GSTR2B_JSON       portal GSTR-2B JSON
    GSTR2B_EXCEL      portal GSTR-2B Excel download
    SALES_REGISTER    books sales register / sales day book (Tally, Zoho, SAP exports, any layout)
    PURCHASE_REGISTER books purchase register (expense ledger, HSN, payment dates optional)
    TRIAL_BALANCE     trial balance / ledger summary (ledger, group, debit, credit)
    FIXED_ASSET_REGISTER
    AUDITED_FINANCIALS_PDF  audited financial statements (revenue lines extracted)
    SYS_GSTR9_JSON    system-computed GSTR-9 JSON from the portal
    ZIP               any mix of the above

A record (dict) has: src, period (MMYYYY), doc (INV/CN/DN), cat, gstin, name,
inv_no, inv_key, num_key, date (YYYY-MM-DD), pos, rcm, txval, iamt, camt,
samt, csamt, rate, hsn, desc, qty, uqc, ledger, itc_avl, itc_type,
payment_date, amended.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import re
from datetime import date, datetime, timedelta
from typing import Any, Dict, Iterable, List, Optional, Tuple

DOC_TYPES = [
    "GSTR1_JSON", "GSTR3B_JSON", "GSTR2B_JSON", "GSTR2B_EXCEL", "SALES_REGISTER", "PURCHASE_REGISTER",
    "SALES_RETURN_REGISTER", "PURCHASE_RETURN_REGISTER", "TRIAL_BALANCE", "FIXED_ASSET_REGISTER", "AUDITED_FINANCIALS_PDF", "SYS_GSTR9_JSON", "GSTR2B_PDF", "UNKNOWN",
]
DOC_LABELS = {
    "GSTR1_JSON": "GSTR-1 (portal JSON)", "GSTR3B_JSON": "GSTR-3B (portal JSON)", "GSTR2B_JSON": "GSTR-2B (portal JSON)",
    "GSTR2B_EXCEL": "GSTR-2B (portal Excel)", "SALES_REGISTER": "Sales register (books)",
    "PURCHASE_REGISTER": "Purchase register (books)", "SALES_RETURN_REGISTER": "Sales returns / credit notes (books)",
    "PURCHASE_RETURN_REGISTER": "Purchase returns / debit notes (books)", "TRIAL_BALANCE": "Trial balance",
    "FIXED_ASSET_REGISTER": "Fixed asset register", "AUDITED_FINANCIALS_PDF": "Audited financial statements",
    "SYS_GSTR9_JSON": "System-computed GSTR-9", "GSTR2B_PDF": "GSTR-2B (PDF summary)", "UNKNOWN": "Not recognised",
}

STATE_CODES = {
    "01": "Jammu and Kashmir", "02": "Himachal Pradesh", "03": "Punjab", "04": "Chandigarh", "05": "Uttarakhand",
    "06": "Haryana", "07": "Delhi", "08": "Rajasthan", "09": "Uttar Pradesh", "10": "Bihar", "11": "Sikkim",
    "12": "Arunachal Pradesh", "13": "Nagaland", "14": "Manipur", "15": "Mizoram", "16": "Tripura", "17": "Meghalaya",
    "18": "Assam", "19": "West Bengal", "20": "Jharkhand", "21": "Odisha", "22": "Chhattisgarh", "23": "Madhya Pradesh",
    "24": "Gujarat", "26": "Dadra and Nagar Haveli and Daman and Diu", "27": "Maharashtra", "29": "Karnataka",
    "30": "Goa", "31": "Lakshadweep", "32": "Kerala", "33": "Tamil Nadu", "34": "Puducherry",
    "35": "Andaman and Nicobar Islands", "36": "Telangana", "37": "Andhra Pradesh", "38": "Ladakh", "97": "Other Territory",
}
GSTIN_RE = re.compile(r"^[0-9]{2}[A-Z0-9]{10}[0-9A-Z]Z[0-9A-Z]$")

# ── basic helpers ────────────────────────────────────────────────────────────


def num(v: Any) -> float:
    if v is None or v == "":
        return 0.0
    if isinstance(v, bool):
        return float(v)
    if isinstance(v, (int, float)):
        return 0.0 if v != v else float(v)  # NaN -> 0
    s = str(v).strip().replace(",", "").replace("₹", "").replace("Rs.", "").replace("Rs", "")
    neg = s.startswith("(") and s.endswith(")")
    s = s.strip("()").strip()
    if s.lower().endswith("cr"):
        s = s[:-2].strip()
        neg = True
    elif s.lower().endswith("dr"):
        s = s[:-2].strip()
    try:
        out = float(s)
    except ValueError:
        return 0.0
    return -out if neg else out


def r2(v: float) -> float:
    return round(float(v or 0) + 0.0, 2)


def gstin_ok(g: str) -> bool:
    return bool(GSTIN_RE.match((g or "").strip().upper()))


def clean_gstin(v: Any) -> str:
    return re.sub(r"[^0-9A-Z]", "", str(v or "").upper())[:15]


_MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}


def parse_date(v: Any) -> str:
    """Any common date form -> YYYY-MM-DD ('' when unknown)."""
    if v is None or v == "":
        return ""
    if isinstance(v, datetime):
        return v.date().isoformat()
    if isinstance(v, date):
        return v.isoformat()
    if isinstance(v, (int, float)) and 20000 < float(v) < 80000:  # Excel serial
        return (date(1899, 12, 30) + timedelta(days=int(v))).isoformat()
    s = str(v).strip()
    m = re.match(r"^(\d{4})-(\d{1,2})-(\d{1,2})", s)
    if m:
        y, mo, d = map(int, m.groups())
    else:
        m = re.match(r"^(\d{1,2})[-/. ](\d{1,2}|[A-Za-z]{3,9})[-/. ,]*(\d{2,4})", s)
        if not m:
            return ""
        d, mo_s, y = m.groups()
        d, y = int(d), int(y)
        mo = int(mo_s) if mo_s.isdigit() else _MONTHS.get(mo_s[:3].lower(), 0)
        if y < 100:
            y += 2000
    try:
        return date(y, mo, d).isoformat()
    except ValueError:
        return ""


def period_from(v: Any) -> str:
    """'042025', '2025-04', 'Apr-25' ... -> 'MMYYYY'."""
    s = str(v or "").strip()
    if re.fullmatch(r"\d{6}", s):
        return s
    m = re.match(r"^(\d{4})-(\d{2})", s)
    if m:
        return f"{m.group(2)}{m.group(1)}"
    m = re.match(r"^(\d{1,2})[-/ ](\d{4})$", s)
    if m:
        return f"{int(m.group(1)):02d}{m.group(2)}"
    m = re.match(r"^([A-Za-z]{3})[a-z]*[-' ]*(\d{2,4})$", s)
    if m:
        mo = _MONTHS.get(m.group(1).lower())
        y = int(m.group(2))
        y = y + 2000 if y < 100 else y
        if mo:
            return f"{mo:02d}{y}"
    return ""


def fy_bounds(fy: str) -> Tuple[date, date]:
    """'2025-26' -> (2025-04-01, 2026-03-31)."""
    m = re.match(r"^(\d{4})", str(fy or ""))
    start = int(m.group(1)) if m else date.today().year
    return date(start, 4, 1), date(start + 1, 3, 31)


def period_date(p: str) -> Optional[date]:
    if not re.fullmatch(r"\d{6}", p or ""):
        return None
    return date(int(p[2:]), int(p[:2]), 1)


_FY_TOKEN = re.compile(r"(?<![0-9])(?:20)?(\d{2})\s*[-/]\s*(?:20)?(\d{2})(?![0-9])")


def norm_invoice(raw: Any) -> Tuple[str, str]:
    """Fuzzy invoice keys: ('INV/25-26/0042' -> ('INV42', '42')).

    Drops financial-year tags (25-26, 2025-26, 2025/26), separators and the
    leading zeros of every number. The second key is the last numeric run only,
    used as a last-resort match together with an amount check."""
    s = str(raw or "").upper().strip()
    if not s:
        return "", ""

    def _fy(m: re.Match) -> str:
        a, b = int(m.group(1)), int(m.group(2))
        return " " if (b == (a + 1) % 100) else m.group(0)

    s = _FY_TOKEN.sub(_fy, s)
    tokens = re.findall(r"[A-Z]+|\d+", s)
    key = "".join(t.lstrip("0") or "0" if t.isdigit() else t for t in tokens)
    nums = [t.lstrip("0") or "0" for t in tokens if t.isdigit()]
    return key, (nums[-1] if nums else "")


def _rec(src: str, **kw) -> Dict[str, Any]:
    rec = {
        "src": src, "period": "", "doc": "INV", "cat": "B2B", "gstin": "", "name": "", "inv_no": "",
        "date": "", "pos": "", "rcm": False, "txval": 0.0, "iamt": 0.0, "camt": 0.0, "samt": 0.0, "csamt": 0.0,
        "rate": None, "hsn": "", "desc": "", "qty": 0.0, "uqc": "", "ledger": "", "itc_avl": True,
        "itc_type": "", "payment_date": "", "amended": False, "orig_date": "",
    }
    rec.update(kw)
    rec["inv_key"], rec["num_key"] = norm_invoice(rec.get("inv_no"))
    for k in ("txval", "iamt", "camt", "samt", "csamt", "qty"):
        rec[k] = r2(num(rec.get(k)))
    return rec


def _sum_items(items: Iterable[dict], det_key: Optional[str] = None) -> Dict[str, float]:
    out = {"txval": 0.0, "iamt": 0.0, "camt": 0.0, "samt": 0.0, "csamt": 0.0, "rate": None}
    for it in items or []:
        d = (it.get(det_key) if det_key else it) or {}
        out["txval"] += num(d.get("txval"))
        out["iamt"] += num(d.get("iamt", d.get("igst")))
        out["camt"] += num(d.get("camt", d.get("cgst")))
        out["samt"] += num(d.get("samt", d.get("sgst")))
        out["csamt"] += num(d.get("csamt", d.get("cess")))
        if d.get("rt") is not None and out["rate"] is None:
            out["rate"] = num(d.get("rt"))
    return out


def _find_key(obj: Any, keys: Iterable[str], depth: int = 0) -> Optional[dict]:
    """First dict (searching nested 'data' wrappers) that has any of `keys`."""
    if depth > 4 or not isinstance(obj, dict):
        return None
    if any(k in obj for k in keys):
        return obj
    for v in obj.values():
        if isinstance(v, dict):
            hit = _find_key(v, keys, depth + 1)
            if hit is not None:
                return hit
    return None


# ── GSTN JSON ────────────────────────────────────────────────────────────────

GSTR1_KEYS = ("b2b", "b2cl", "b2cs", "exp", "cdnr", "cdnur", "nil", "hsn", "at", "txpd", "b2ba", "supeco", "doc_issue")
GSTR3B_KEYS = ("sup_details", "itc_elg", "inward_sup")
GSTR2B_KEYS = ("docdata",)


def detect_json(obj: Any) -> str:
    if isinstance(obj, list):
        return detect_json(obj[0]) if obj else "UNKNOWN"
    if not isinstance(obj, dict):
        return "UNKNOWN"
    if _find_key(obj, GSTR2B_KEYS):
        return "GSTR2B_JSON"
    if _find_key(obj, GSTR3B_KEYS):
        return "GSTR3B_JSON"
    if _find_key(obj, ("table4", "table5", "table6")) and _find_key(obj, ("table8", "table9")):
        return "SYS_GSTR9_JSON"
    if _find_key(obj, GSTR1_KEYS):
        return "GSTR1_JSON"
    return "UNKNOWN"


def parse_gstr1(obj: dict) -> Dict[str, Any]:
    """Invoice-level records + HSN summary + nil/exempt/non-GST + advances, for one or many periods."""
    bodies = obj if isinstance(obj, list) else [obj]
    records: List[dict] = []
    hsn: List[dict] = []
    summary: Dict[str, Any] = {"periods": [], "nil": {"exempt": 0.0, "nil": 0.0, "nongst": 0.0},
                               "advances": {"txval": 0.0, "iamt": 0.0, "camt": 0.0, "samt": 0.0, "csamt": 0.0},
                               "advances_adjusted": {"txval": 0.0, "iamt": 0.0, "camt": 0.0, "samt": 0.0, "csamt": 0.0}}
    for raw in bodies:
        body = _find_key(raw, GSTR1_KEYS) or {}
        period = period_from(body.get("fp") or raw.get("fp") or body.get("ret_period") or raw.get("ret_period"))
        if period:
            summary["periods"].append(period)

        def add(**kw):
            records.append(_rec("gstr1", period=period, **kw))

        for party in body.get("b2b", []) or []:
            for inv in party.get("inv", []) or []:
                t = _sum_items(inv.get("itms"), "itm_det")
                typ = str(inv.get("inv_typ") or "R").upper()
                cat = {"SEWP": "SEZWP", "SEWOP": "SEZWOP", "DE": "DE"}.get(typ, "B2B")
                rcm = str(inv.get("rchrg") or "N").upper() == "Y"
                add(cat="RCM_OUT" if rcm and cat == "B2B" else cat, gstin=clean_gstin(party.get("ctin")),
                    inv_no=inv.get("inum"), date=parse_date(inv.get("idt")), pos=str(inv.get("pos") or ""), rcm=rcm, **t)
        for party in body.get("b2ba", []) or []:
            for inv in party.get("inv", []) or []:
                t = _sum_items(inv.get("itms"), "itm_det")
                add(cat="B2B", gstin=clean_gstin(party.get("ctin")), inv_no=inv.get("inum"), date=parse_date(inv.get("idt")),
                    orig_date=parse_date(inv.get("oidt")), amended=True, orig_inv=str(inv.get("oinum") or ""),
                    pos=str(inv.get("pos") or ""), **t)
        for grp in body.get("b2cl", []) or []:
            for inv in grp.get("inv", []) or []:
                t = _sum_items(inv.get("itms"), "itm_det")
                add(cat="B2CL", inv_no=inv.get("inum"), date=parse_date(inv.get("idt")), pos=str(grp.get("pos") or ""), **t)
        for n_row, row in enumerate(body.get("b2cs", []) or []):
            add(cat="B2CS", inv_no=f"B2CS-{period}-{row.get('pos','')}-{row.get('rt','')}-{n_row}", pos=str(row.get("pos") or ""),
                txval=row.get("txval"), iamt=row.get("iamt"), camt=row.get("camt"), samt=row.get("samt"),
                csamt=row.get("csamt"), rate=num(row.get("rt")) if row.get("rt") is not None else None)
        for grp in body.get("exp", []) or []:
            cat = "EXPWP" if str(grp.get("exp_typ") or "").upper() == "WPAY" else "EXPWOP"
            for inv in grp.get("inv", []) or []:
                t = _sum_items(inv.get("itms"))
                add(cat=cat, inv_no=inv.get("inum"), date=parse_date(inv.get("idt")), **t)
        for party in body.get("cdnr", []) or []:
            for nt in party.get("nt", []) or []:
                t = _sum_items(nt.get("itms"), "itm_det")
                typ = str(nt.get("inv_typ") or "R").upper()
                cat = {"SEWP": "SEZWP", "SEWOP": "SEZWOP", "DE": "DE"}.get(typ, "B2B")
                add(doc="CN" if str(nt.get("ntty") or "C").upper() == "C" else "DN", cat=cat,
                    gstin=clean_gstin(party.get("ctin")), inv_no=nt.get("nt_num"), date=parse_date(nt.get("nt_dt")),
                    rcm=str(nt.get("rchrg") or "N").upper() == "Y", **t)
        for nt in body.get("cdnur", []) or []:
            t = _sum_items(nt.get("itms"), "itm_det")
            typ = str(nt.get("typ") or "B2CL").upper()
            cat = {"EXPWP": "EXPWP", "EXPWOP": "EXPWOP"}.get(typ, "B2CL")
            add(doc="CN" if str(nt.get("ntty") or "C").upper() == "C" else "DN", cat=cat, inv_no=nt.get("nt_num"),
                date=parse_date(nt.get("nt_dt")), **t)
        nil = body.get("nil") or {}
        for row in (nil.get("inv") if isinstance(nil, dict) else nil) or []:
            summary["nil"]["exempt"] += num(row.get("expt_amt"))
            summary["nil"]["nil"] += num(row.get("nil_amt"))
            summary["nil"]["nongst"] += num(row.get("ngsup_amt"))
        for key, bucket in (("at", "advances"), ("txpd", "advances_adjusted")):
            for row in body.get(key, []) or []:
                items = row.get("itms") or [row]
                for it in items:
                    summary[bucket]["txval"] += num(it.get("ad_amt", it.get("txval")))
                    for k in ("iamt", "camt", "samt", "csamt"):
                        summary[bucket][k] += num(it.get(k))
        hsn_block = body.get("hsn") or {}
        hsn_rows = hsn_block.get("data") if isinstance(hsn_block, dict) else hsn_block
        hsn_rows = list(hsn_rows or [])
        for key in ("hsn_b2b", "hsn_b2c"):
            hsn_rows.extend((hsn_block.get(key) if isinstance(hsn_block, dict) else None) or [])
        for row in hsn_rows:
            hsn.append({"hsn": str(row.get("hsn_sc") or "").strip(), "desc": row.get("desc") or "",
                        "uqc": row.get("uqc") or "", "qty": num(row.get("qty")), "txval": num(row.get("txval")),
                        "rate": num(row.get("rt")) if row.get("rt") is not None else None,
                        "iamt": num(row.get("iamt")), "camt": num(row.get("camt")), "samt": num(row.get("samt")),
                        "csamt": num(row.get("csamt")), "period": period})
        supeco = body.get("supeco") if isinstance(body.get("supeco"), dict) else {}
        # 14(a) TCS u/s 52: already part of Tables 4/5/7, so not added again.
        # 14(b) supplies on which the e-commerce operator pays tax u/s 9(5): GSTR-9 Table 5C1 of the supplier.
        for row in supeco.get("paytx", []) or []:
            add(cat="ECO95_SUP", inv_no=f"ECO95-{period}-{row.get('etin','')}", gstin=clean_gstin(row.get("etin")),
                txval=row.get("suppval"), iamt=row.get("igst"), camt=row.get("cgst"), samt=row.get("sgst"), csamt=row.get("cess"))
    for k in ("nil", "advances", "advances_adjusted"):
        summary[k] = {kk: r2(vv) for kk, vv in summary[k].items()}
    summary["periods"] = sorted(set(summary["periods"]))
    return {"records": records, "hsn": hsn, "summary": summary}


_ZERO = {"txval": 0.0, "iamt": 0.0, "camt": 0.0, "samt": 0.0, "csamt": 0.0}


def _amt(d: Optional[dict]) -> Dict[str, float]:
    d = d or {}
    return {"txval": r2(num(d.get("txval"))), "iamt": r2(num(d.get("iamt"))), "camt": r2(num(d.get("camt"))),
            "samt": r2(num(d.get("samt"))), "csamt": r2(num(d.get("csamt")))}


def parse_gstr3b(obj: Any) -> Dict[str, Any]:
    """One summary per return period (3.1, 4, 5 and tax payment where present)."""
    bodies = obj if isinstance(obj, list) else [obj]
    periods = []
    for raw in bodies:
        body = _find_key(raw, GSTR3B_KEYS) or {}
        period = period_from(body.get("ret_period") or raw.get("ret_period") or body.get("fp") or raw.get("fp"))
        sup = body.get("sup_details") or {}
        itc = body.get("itc_elg") or {}
        avl = {str(x.get("ty") or "").upper(): _amt(x) for x in itc.get("itc_avl", []) or []}
        rev = {str(x.get("ty") or "").upper(): _amt(x) for x in itc.get("itc_rev", []) or []}
        inelg = {str(x.get("ty") or "").upper(): _amt(x) for x in itc.get("itc_inelg", []) or []}
        inward = {}
        for x in (body.get("inward_sup") or {}).get("isup_details", []) or []:
            inward[str(x.get("ty") or "").upper()] = {"inter": r2(num(x.get("inter"))), "intra": r2(num(x.get("intra")))}
        pay = body.get("tx_pmt") or body.get("taxpayble") or {}
        paid = {"cash": dict(_ZERO), "itc": dict(_ZERO), "interest": 0.0, "late_fee": 0.0,
                "interest_by": {"iamt": 0.0, "camt": 0.0, "samt": 0.0, "csamt": 0.0}, "late_fee_by": {"camt": 0.0, "samt": 0.0}}
        for row in pay.get("pdcash", []) or []:
            for src, dst in (("ipd", "iamt"), ("cpd", "camt"), ("spd", "samt"), ("cspd", "csamt")):
                paid["cash"][dst] += num(row.get(src))
            paid["interest"] += num(row.get("i_intrpd")) + num(row.get("c_intrpd")) + num(row.get("s_intrpd")) + num(row.get("cs_intrpd"))
            paid["late_fee"] += num(row.get("c_lfeepd")) + num(row.get("s_lfeepd"))
            for src, dst in (("i_intrpd", "iamt"), ("c_intrpd", "camt"), ("s_intrpd", "samt"), ("cs_intrpd", "csamt")):
                paid["interest_by"][dst] += num(row.get(src))
            paid["late_fee_by"]["camt"] += num(row.get("c_lfeepd"))
            paid["late_fee_by"]["samt"] += num(row.get("s_lfeepd"))
        pditc = pay.get("pditc") or {}
        paid["itc_detail"] = {k: r2(num(pditc.get(k))) for k in
                              ("i_pdi", "i_pdc", "i_pds", "c_pdi", "c_pdc", "s_pdi", "s_pds", "cs_pdcs")}
        if pditc:
            paid["itc"]["iamt"] += num(pditc.get("i_pdi")) + num(pditc.get("i_pdc")) + num(pditc.get("i_pds"))
            paid["itc"]["camt"] += num(pditc.get("c_pdi")) + num(pditc.get("c_pdc"))
            paid["itc"]["samt"] += num(pditc.get("s_pdi")) + num(pditc.get("s_pds"))
            paid["itc"]["csamt"] += num(pditc.get("cs_pdcs"))
        intr = body.get("intr_ltfee") or {}
        periods.append({
            "period": period,
            "osup_det": _amt(sup.get("osup_det")), "osup_zero": _amt(sup.get("osup_zero")),
            "osup_nil_exmp": _amt(sup.get("osup_nil_exmp")), "isup_rev": _amt(sup.get("isup_rev")),
            "osup_nongst": _amt(sup.get("osup_nongst")),
            "eco": _amt((body.get("eco_dtls") or {}).get("eco_sup")),
            "itc_avl": avl, "itc_rev": rev, "itc_inelg": inelg, "itc_net": _amt(itc.get("itc_net")),
            "inward": inward, "paid": paid, "has_payment": bool(pay),
            "interest_declared": _amt((intr.get("intr_details") or {})),
        })
    periods.sort(key=lambda p: (p["period"][2:], p["period"][:2]) if p["period"] else ("", ""))
    return {"periods": periods}


def parse_gstr2b(obj: Any) -> Dict[str, Any]:
    bodies = obj if isinstance(obj, list) else [obj]
    records: List[dict] = []
    periods = []
    for raw in bodies:
        body = _find_key(raw, ("docdata",)) or {}
        period = period_from(body.get("rtnprd") or raw.get("rtnprd")
                             or ((raw.get("data") or {}).get("rtnprd") if isinstance(raw.get("data"), dict) else ""))
        if period:
            periods.append(period)
        dd = body.get("docdata") or {}

        def add(**kw):
            records.append(_rec("gstr2b", period=period, **kw))

        def tot(inv: dict) -> dict:
            if inv.get("items"):
                t = _sum_items(inv.get("items"))
            else:
                t = {"txval": num(inv.get("txval")), "iamt": num(inv.get("igst")), "camt": num(inv.get("cgst")),
                     "samt": num(inv.get("sgst")), "csamt": num(inv.get("cess")), "rate": None}
            return t

        for key, cat in (("b2b", "B2B"), ("b2ba", "B2B")):
            for party in dd.get(key, []) or []:
                for inv in party.get("inv", []) or []:
                    add(cat=cat, gstin=clean_gstin(party.get("ctin")), name=party.get("trdnm") or "",
                        inv_no=inv.get("inum"), date=parse_date(inv.get("dt")), pos=str(inv.get("pos") or ""),
                        rcm=str(inv.get("rev") or "N").upper() == "Y", itc_avl=str(inv.get("itcavl") or "Y").upper() != "N",
                        amended=key.endswith("a"), orig_inv=str(inv.get("oinum") or "") if key.endswith("a") else "", **tot(inv))
        for key in ("cdnr", "cdnra"):
            for party in dd.get(key, []) or []:
                for nt in party.get("nt", []) or []:
                    add(doc="CN" if str(nt.get("typ") or "C").upper() == "C" else "DN", cat="B2B",
                        gstin=clean_gstin(party.get("ctin")), name=party.get("trdnm") or "", inv_no=nt.get("ntnum"),
                        date=parse_date(nt.get("dt")), rcm=str(nt.get("rev") or "N").upper() == "Y",
                        itc_avl=str(nt.get("itcavl") or "Y").upper() != "N", amended=key.endswith("a"),
                        orig_inv=str(nt.get("ontnum") or nt.get("ont_num") or "") if key.endswith("a") else "", **tot(nt))
        for key in ("isd", "isda"):
            for party in dd.get(key, []) or []:
                for doc in party.get("doclist", []) or []:
                    add(cat="ISD", doc="CN" if str(doc.get("doctyp") or "I").upper() == "C" else "INV",
                        gstin=clean_gstin(party.get("ctin")), name=party.get("trdnm") or "", inv_no=doc.get("docnum"),
                        date=parse_date(doc.get("docdt")), itc_avl=str(doc.get("itcelg") or "Y").upper() != "N",
                        amended=key == "isda", orig_inv=str(doc.get("odocnum") or "") if key == "isda" else "",
                        txval=0, iamt=doc.get("igst"), camt=doc.get("cgst"), samt=doc.get("sgst"), csamt=doc.get("cess"))
        for key, cat in (("impg", "IMPG"), ("impgsez", "IMPG")):
            for doc in dd.get(key, []) or []:
                add(cat=cat, gstin=clean_gstin(doc.get("ctin")), inv_no=f"BOE-{doc.get('portcd','')}-{doc.get('boenum','')}",
                    date=parse_date(doc.get("boedt")), txval=doc.get("txval"), iamt=doc.get("igst"), csamt=doc.get("cess"))
    return {"records": records, "periods": sorted(set(periods))}


# ── spreadsheets ─────────────────────────────────────────────────────────────

ALIASES: Dict[str, List[str]] = {
    "gstin": ["gstin of supplier", "gstin of recipient", "gstin/uin of recipient", "supplier gstin", "customer gstin",
              "party gstin", "gstin/uin", "gstin no", "gst no", "gstin"],
    "name": ["trade/legal name", "supplier name", "customer name", "vendor name", "party name", "name of supplier",
             "receiver name", "buyer name", "party", "particulars"],
    "inv_no": ["invoice number", "invoice no", "inv no", "bill no", "bill number", "document number", "document no",
               "note number", "note no", "voucher no", "vch no", "doc no", "supplier invoice no"],
    "date": ["invoice date", "inv date", "bill date", "document date", "note date", "voucher date", "date"],
    "value": ["invoice value", "total invoice value", "bill amount", "gross amount", "total amount", "note value", "total value"],
    "txval": ["taxable value", "taxable amount", "assessable value", "taxable"],
    "iamt": ["integrated tax", "igst amount", "igst"],
    "camt": ["central tax", "cgst amount", "cgst"],
    "samt": ["state/ut tax", "state tax", "sgst amount", "sgst", "utgst"],
    "csamt": ["cess amount", "cess"],
    "rate": ["gst rate", "tax rate", "rate (%)", "rate of tax", "rate"],
    "hsn": ["hsn/sac", "hsn code", "sac code", "hsn", "sac"],
    "desc": ["item description", "description of goods", "description", "item name", "product", "goods/services", "item", "narration"],
    "ledger": ["expense ledger", "purchase ledger", "sales ledger", "expense head", "account head", "ledger name", "ledger",
               "account name", "account"],
    "pos": ["place of supply", "pos"],
    "rcm": ["reverse charge", "rcm"],
    "doc_type": ["document type", "note type", "type of note", "voucher type", "doc type", "vch type", "voucher"],
    "supply_type": ["supply type", "type of supply", "nature of supply", "invoice type", "gst type", "taxability", "category", "type"],
    "qty": ["quantity", "qty"],
    "uqc": ["uqc", "unit of measure", "unit"],
    "itc_type": ["itc availability", "eligibility for itc", "nature of itc", "itc type", "itc category"],
    "itc_eligible": ["itc eligible", "itc available", "eligible itc"],
    "payment_date": ["payment date", "date of payment", "paid on", "paid date"],
    "outstanding": ["outstanding amount", "balance due", "amount outstanding", "unpaid amount", "outstanding"],
    "period": ["return period", "tax period", "period"],
}
SALES_HINTS = ("gstin of recipient", "customer", "buyer", "receiver", "sales", "recipient")
PURCHASE_HINTS = ("gstin of supplier", "supplier", "vendor", "purchase", "itc", "expense")


def _norm_h(h: Any) -> str:
    return re.sub(r"\s+", " ", str(h or "").replace("\n", " ").strip().lower())


def map_columns(headers: List[Any]) -> Dict[str, int]:
    """field -> column index; each column is used once, most specific alias first."""
    hs = [_norm_h(h) for h in headers]
    used: set = set()
    out: Dict[str, int] = {}
    pairs = sorted(((len(a), f, a) for f, al in ALIASES.items() for a in al), reverse=True)
    for _, field, alias in pairs:
        if field in out:
            continue
        for i, h in enumerate(hs):
            if i in used or not h:
                continue
            if h == alias or (len(alias) > 3 and alias in h) or (len(alias) <= 3 and re.search(rf"\b{re.escape(alias)}\b", h)):
                if field == "date" and ("payment" in h or "paid" in h or "due" in h):
                    continue
                out[field] = i
                used.add(i)
                break
    return out


def _pdf_tables(content: bytes, max_pages: int = 400) -> List[Tuple[str, List[List[Any]]]]:
    """The table of a PDF register, all pages joined, the page header repeated on later pages left out."""
    try:
        import pdfplumber
    except ImportError:
        return []
    rows: List[List[Any]] = []
    head: Optional[List[Any]] = None
    try:
        with pdfplumber.open(io.BytesIO(content)) as pdf:
            for page in pdf.pages[:max_pages]:
                found = page.extract_tables() or []
                if not found:
                    t = page.extract_table({"vertical_strategy": "text", "horizontal_strategy": "text"})
                    found = [t] if t else []
                for t in found:
                    for r in t:
                        cells = [(c.strip() if isinstance(c, str) else c) for c in r]
                        if not any(cells):
                            continue
                        if head is None and len(map_columns(cells)) >= 2:
                            head = cells
                        elif head is not None and cells == head:
                            continue
                        rows.append(cells)
    except Exception:
        return []
    return [("PDF", rows)] if head is not None else []


def _xml_sheets(content: bytes) -> List[Tuple[str, List[List[Any]]]]:
    """Registers saved as XML: Excel's "XML Spreadsheet 2003" (what Tally's Export → Excel (XML) gives), or Tally's own
    report XML (Export → XML), where each line of the report is a run of tags."""
    import xml.etree.ElementTree as ET
    try:
        root = ET.fromstring(content)
    except ET.ParseError:
        text = content.decode("utf-8", errors="replace")
        text = re.sub(r"&#(?:x[0-8bcef]|[0-8]|1[0-9]|2[0-9]|3[01]);", "", text)  # control characters Tally writes
        root = ET.fromstring(text.encode("utf-8"))
    local = lambda t: t.rsplit("}", 1)[-1]  # noqa: E731
    if local(root.tag) == "Workbook":                                     # SpreadsheetML
        out = []
        for ws in root.iter():
            if local(ws.tag) != "Worksheet":
                continue
            name = next((v for k, v in ws.attrib.items() if local(k) == "Name"), "Sheet")
            rows = []
            for row in ws.iter():
                if local(row.tag) != "Row":
                    continue
                cells: List[Any] = []
                for cell in row:
                    if local(cell.tag) != "Cell":
                        continue
                    idx = next((v for k, v in cell.attrib.items() if local(k) == "Index"), None)
                    if idx:
                        while len(cells) < int(idx) - 1:
                            cells.append(None)
                    data = next((d for d in cell if local(d.tag) == "Data"), None)
                    val: Any = "".join(data.itertext()).strip() if data is not None else None
                    typ = next((v for k, v in data.attrib.items() if local(k) == "Type"), "") if data is not None else ""
                    if typ == "Number" and val not in (None, ""):
                        try:
                            val = float(val)
                        except ValueError:
                            pass
                    cells.append(val if val != "" else None)
                    across = next((v for k, v in cell.attrib.items() if local(k) == "MergeAcross"), None)
                    for _ in range(int(across or 0)):
                        cells.append(None)
                rows.append(cells)
            out.append((name, rows))
        return out
    # Tally report XML: leaf tags under one parent, a new line each time the first tag of a line comes again
    best: Tuple[int, Any] = (0, None)
    for el in root.iter():
        kids = [k for k in el if len(k) == 0]
        if len(kids) > best[0]:
            best = (len(kids), el)
    if best[1] is None:
        return []
    leaves = [k for k in best[1] if len(k) == 0]
    records: List[Dict[str, str]] = []
    cur: Dict[str, str] = {}
    first = leaves[0].tag if leaves else None
    for k in leaves:
        if k.tag == first and cur:
            records.append(cur)
            cur = {}
        cur[k.tag] = (k.text or "").strip()
    if cur:
        records.append(cur)
    tags: List[str] = []
    for r in records:
        tags.extend(t for t in r if t not in tags)
    header = [TALLY_XML_TAGS.get(t.upper(), re.sub(r"^DSP", "", t, flags=re.I).replace("_", " ").title()) for t in tags]
    return [("XML", [header] + [[r.get(t) or None for t in tags] for r in records])]


# Tally's report tags, as the column names the register reader knows
TALLY_XML_TAGS = {
    "DSPVCHDATE": "Date", "DSPVCHLEDACCOUNT": "Particulars", "DSPVCHTYPE": "Voucher Type", "DSPVCHNUMBER": "Voucher No.",
    "DSPVCHDRAMT": "Debit", "DSPVCHCRAMT": "Credit", "DSPVCHNARR": "Narration", "DSPVCHGSTIN": "GSTIN/UIN",
    "DSPVCHPARTYGSTIN": "GSTIN/UIN", "DSPVCHREFNO": "Supplier Invoice No.", "DSPVCHSUPPLIERINVNO": "Supplier Invoice No.",
    "DSPVCHAMT": "Value", "DSPVCHVALUE": "Value", "DSPVCHGROSSAMT": "Gross Total",
}


def _sheets(content: bytes, filename: str) -> List[Tuple[str, List[List[Any]]]]:
    name = filename.lower()
    if name.endswith(".xml") or content.lstrip()[:5] in (b"<?xml", b"<ENVE", b"<Work"):
        return _xml_sheets(content)
    if name.endswith(".csv") or name.endswith(".txt"):
        text = content.decode("utf-8-sig", errors="replace")
        return [("CSV", [row for row in csv.reader(io.StringIO(text))])]
    from openpyxl import load_workbook
    try:
        wb = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
        return [(ws.title, [list(r) for r in ws.iter_rows(values_only=True)]) for ws in wb.worksheets]
    except Exception:
        import pandas as pd  # .xls
        book = pd.read_excel(io.BytesIO(content), sheet_name=None, header=None, dtype=object)
        return [(n, df.where(df.notna(), None).values.tolist()) for n, df in book.items()]


def _header_row(rows: List[List[Any]]) -> Tuple[int, Dict[str, int]]:
    best = (-1, {})
    for i, row in enumerate(rows[:25]):
        cols = map_columns(row)
        score = len(cols)
        if score > len(best[1]):
            best = (i, cols)
    return best


def _classify_sheet(sheet_name: str, rows: List[List[Any]], hi: int, cols: Dict[str, int]) -> str:
    header = " ".join(_norm_h(h) for h in rows[hi]) if hi >= 0 else ""
    top = " ".join(_norm_h(c) for r in rows[:max(hi, 0)] for c in r if c)
    blob = f"{sheet_name.lower()} {top} {header}"
    if _is_tally_ledger_report(rows, hi) and ("fixed asset" in top or "asset" in sheet_name.lower()):
        return "FIXED_ASSET_REGISTER"  # Tally "Group: Fixed Assets" ledger-vouchers report
    if ("debit" in header and "credit" in header and "inv_no" not in cols) or "trial balance" in blob:
        return "TRIAL_BALANCE"
    if "fixed asset" in top and "inv_no" not in cols and "txval" not in cols:
        return "FIXED_ASSET_REGISTER"
    if "asset" in blob and ("put to use" in blob or "date of purchase" in blob or "depreciation" in blob or "block" in blob):
        return "FIXED_ASSET_REGISTER"
    if "itc availability" in header or ("gstr-2b" in blob or "gstr 2b" in blob) and "gstin of supplier" in header:
        return "GSTR2B_EXCEL"
    if "inv_no" in cols or "txval" in cols:
        s = sum(h in blob for h in SALES_HINTS)
        p = sum(h in blob for h in PURCHASE_HINTS)
        base = "PURCHASE_REGISTER" if p > s else "SALES_REGISTER"
        title = f"{sheet_name.lower()} {top}"
        if _RETURNS_TITLE.search(title):
            return RETURN_OF[base]  # "Sales Return Register", "Purchase Returns" sheet
        return base
    return "UNKNOWN"


_TYPE_WORDS = [
    ("CN", ("credit note", "credit", "cn", "c")), ("DN", ("debit note", "debit", "dn", "d")),
]


_RETURNS_TITLE = re.compile(r"\b(sales|purchases?|goods)\s+returns?\b|\breturns?\s+(inward|outward|register)\b|\brejections?\s+(in|out)\b"
                           r"|\b(credit|debit)\s+notes?\s+(register|issued|received)\b")


def _is_return(v: str) -> bool:
    """A sales / purchase return voucher ("Sales Return", "Purchase Returns", "Rejection In", "Goods returned")."""
    return bool(re.search(r"\breturns?\b|\breturned\b|\brejection", v or ""))


def _doc_and_cat(value: Any, rcm: bool, gstin: str, txval: float, tax: float) -> Tuple[str, str]:
    v = _norm_h(value).strip()
    doc = "INV"
    if re.match(r"^(c|cn|crn)\b", v) or "credit note" in v or v.startswith("credit") or _is_return(v):
        doc = "CN"  # a sales return reduces sales; a purchase return (goods sent back) reduces ITC, as a supplier's credit note
    elif re.match(r"^(d|dn|drn)\b", v) or "debit note" in v or v.startswith("debit"):
        doc = "DN"
    if "export" in v and ("without" in v or "wopay" in v or "lut" in v):
        cat = "EXPWOP"
    elif "export" in v:
        cat = "EXPWP"
    elif "sez" in v and ("without" in v or "wop" in v or "lut" in v):
        cat = "SEZWOP"
    elif "sez" in v:
        cat = "SEZWP"
    elif "deemed" in v:
        cat = "DE"
    elif "non-gst" in v or "non gst" in v or "no supply" in v:
        cat = "NONGST"
    elif "nil" in v:
        cat = "NIL"
    elif "exempt" in v:
        cat = "EXEMPT"
    elif "import" in v and "service" in v:
        cat = "IMPS"
    elif "import" in v:
        cat = "IMPG"
    elif gstin:
        cat = "B2B"
    else:
        cat = "B2C"
    if cat in ("B2B", "B2C") and rcm:
        cat = "RCM"
    if cat in ("B2B", "B2C") and txval and not tax and not rcm and "taxable" not in v:
        cat = cat  # zero-tax lines stay where they are; classified later by rate
    return doc, cat


# ── Tally / Busy columnar registers ──────────────────────────────────────────
# Tally's Sales / Purchase Register (Display > Account Books > Sales Register, exported to Excel) has fixed columns
# up to "Gross Total" and then ONE COLUMN PER LEDGER used in the vouchers: "Sales", "Purchase", "Purchase URP",
# "Transportation Expenses", "Laptop", "CGST", "SGST", "IGST", "RCM Payable", "ROUNDING OFF", "Sundry Creditors" ...
# "Value" is filled only for item-invoice vouchers; accounting-mode vouchers carry their amounts in the ledger
# columns only. So the taxable value is the sum of the goods / service / asset ledger columns, the tax is the sum of
# the duty ledger columns, and the ledger with the largest amount names the expense (for ITC type and 9C Table 14).

_TALLY_TAX = (("iamt", ("igst", "integrated tax", "integrated gst")), ("camt", ("cgst", "central tax", "central gst")),
              ("samt", ("sgst", "utgst", "state tax", "state gst", "ut tax")), ("csamt", ("cess",)))
_TALLY_RCM = ("rcm", "reverse charge", "reverse-charge")
_TALLY_SKIP = ("round", "sundry creditor", "sundry debtor", "tds", "tcs", "cash", "bank", "discount received",
               "discount allowed", "addl. cost", "gross total", "value")


def _tally_layout(headers: List[Any]) -> Optional[Dict[str, Any]]:
    """Ledger columns of a Tally-style register, or None when the sheet is not laid out that way."""
    hs = [_norm_h(h) for h in headers]
    if "gross total" not in hs:
        return None
    start = hs.index("gross total") + 1
    tax: Dict[str, List[int]] = {k: [] for k, _ in _TALLY_TAX}
    rcm: List[int] = []
    value: List[Tuple[int, str]] = []
    for i in range(start, len(hs)):
        h = hs[i]
        if not h:
            continue
        if any(w in h for w in _TALLY_RCM):
            rcm.append(i)
            continue
        head = next((k for k, words in _TALLY_TAX if any(re.search(rf"(?<![a-z]){re.escape(w)}(?![a-z])", h) for w in words)), None)
        if head:
            tax[head].append(i)
            continue
        if any(w in h for w in _TALLY_SKIP):
            continue
        value.append((i, str(headers[i]).strip()))
    if not value and not any(tax.values()):
        return None
    return {"start": start, "tax": tax, "rcm": rcm, "value": value,
            "value_col": hs.index("value") if "value" in hs else None,
            "gross_col": start - 1,
            "vch_no": next((i for i, h in enumerate(hs) if h in ("voucher no.", "voucher no", "vch no.", "vch no")), None),
            "vch_date": hs.index("date") if "date" in hs else None}


def tally_columns(headers: List[Any], cols: Dict[str, int]) -> Dict[str, int]:
    """Drop field mappings that point at Tally ledger columns ("Accounting Fees" is not a ledger-name column,
    "Electronic Items" is not a description, "RCM Payable" is an amount, not a Y/N flag)."""
    lay = _tally_layout(headers)
    if not lay:
        return cols
    return {f: i for f, i in cols.items() if i < lay["start"]}


def parse_register(rows: List[List[Any]], hi: int, cols: Dict[str, int], kind: str) -> List[dict]:
    src = "books_sales" if kind == "SALES_REGISTER" else "books_purchase"
    out: List[dict] = []
    lay = _tally_layout(rows[hi]) if hi >= 0 else None
    if lay:
        cols = {f: i for f, i in cols.items() if i < lay["start"]}
    get = lambda r, f: (r[cols[f]] if f in cols and cols[f] < len(r) else None)  # noqa: E731
    cell = lambda r, i: (r[i] if i is not None and i < len(r) else None)  # noqa: E731
    for r in rows[hi + 1:]:
        if not r or all(c in (None, "") for c in r):
            continue
        inv_no = get(r, "inv_no")
        vch_no = str(cell(r, lay["vch_no"]) or "").strip() if lay else ""
        if lay and (inv_no in (None, "") or not str(inv_no).strip()) and vch_no:
            inv_no = vch_no  # purchase vouchers without the supplier's invoice number: fall back to the voucher number
        txval = num(get(r, "txval"))
        name = str(get(r, "name") or "").strip()
        first = " ".join(str(c) for c in r[:3] if c).lower()
        if "total" in first and not inv_no:
            continue
        ledger_name = ""
        if lay:
            led = [(num(cell(r, i)), h) for i, h in lay["value"]]
            led = [(v, h) for v, h in led if v]
            if led:
                txval = sum(v for v, _ in led)
                ledger_name = max(led, key=lambda x: abs(x[0]))[1]
            elif lay["value_col"] is not None:
                txval = num(cell(r, lay["value_col"]))
        if not inv_no and not txval:
            continue
        gstin = clean_gstin(get(r, "gstin"))
        if lay:
            iamt, camt, samt, csamt = (sum(num(cell(r, i)) for i in lay["tax"][k]) for k in ("iamt", "camt", "samt", "csamt"))
            rcm = any(num(cell(r, i)) for i in lay["rcm"])
        else:
            rcm_v = _norm_h(get(r, "rcm"))
            rcm = rcm_v in ("y", "yes", "true", "1", "rcm", "reverse charge") or (bool(rcm_v) and num(rcm_v) != 0)
            iamt, camt, samt, csamt = (num(get(r, f)) for f in ("iamt", "camt", "samt", "csamt"))
        # a mistyped GSTIN is still a registered party: keep it B2B and let the review flag the format
        doc, cat = _doc_and_cat(f"{get(r, 'doc_type') or ''} {get(r, 'supply_type') or ''}", rcm, gstin if len(gstin) >= 10 else "",
                                txval, iamt + camt + samt)
        if not txval and get(r, "value") is not None:
            txval = num(get(r, "value")) - (iamt + camt + samt + csamt)
        if doc == "CN":  # registers often keep credit notes as negative numbers
            txval, iamt, camt, samt, csamt = (abs(x) for x in (txval, iamt, camt, samt, csamt))
        elif txval < 0 and doc == "INV":
            doc = "CN"
            txval, iamt, camt, samt, csamt = (abs(x) for x in (txval, iamt, camt, samt, csamt))
        rate_v = get(r, "rate")
        rate = num(str(rate_v).replace("%", "")) if rate_v not in (None, "") else None
        if rate is not None and 0 < rate < 1:
            rate = rate * 100
        if rate is None and lay and txval and (iamt + camt + samt):
            # Tally has no rate column: the effective rate of the voucher, snapped to a GST slab when it is close
            eff = 100 * (iamt + camt + samt) / abs(txval)
            slab = min((0.1, 0.25, 1, 1.5, 3, 5, 12, 18, 28, 40), key=lambda s: abs(s - eff))
            rate = float(slab) if abs(slab - eff) <= max(0.05, 0.02 * slab) else None
        if (lay and kind == "SALES_REGISTER" and doc == "INV" and cat in ("B2B", "B2C") and txval > 0 and not rcm
                and not (iamt + camt + samt + csamt)):
            cat, rate = "NIL", 0.0  # a sales voucher with no GST at all: nil-rated / exempt supply (GSTR-9 Table 5D-5F)
        itc_flag = _norm_h(get(r, "itc_eligible"))
        inv_date = parse_date(get(r, "date"))
        vch_date = parse_date(cell(r, lay["vch_date"])) if lay else ""
        rec = _rec(
            src, doc=doc, cat=cat, gstin=gstin, name=name, inv_no=inv_no, date=inv_date or vch_date,
            pos=str(get(r, "pos") or ""), rcm=rcm, txval=txval, iamt=iamt, camt=camt, samt=samt, csamt=csamt,
            rate=rate, hsn=re.sub(r"\D", "", str(get(r, "hsn") or "")), desc=str(get(r, "desc") or "").strip(),
            qty=num(get(r, "qty")), uqc=str(get(r, "uqc") or "").strip().upper(),
            ledger=ledger_name or str(get(r, "ledger") or "").strip(),
            itc_type=str(get(r, "itc_type") or "").strip(), payment_date=parse_date(get(r, "payment_date")),
            itc_avl=not (itc_flag in ("n", "no", "false", "0", "ineligible", "blocked")),
            period=period_from(get(r, "period")),
        )
        rec["vch_no"] = vch_no
        rec["vch_date"] = vch_date
        rec["outstanding"] = r2(num(get(r, "outstanding")))
        rec["gstin_invalid"] = bool(gstin) and not gstin_ok(gstin)
        out.append(rec)
    return out


def as_returns(recs: List[dict]) -> List[dict]:
    """Lines of a sales or purchase returns register: each is a credit note (Table 4I / 5H for sales; for purchases it
    reduces ITC like a supplier's credit note), unless the line itself says it is a debit note. Amounts are positive."""
    for r in recs:
        if r.get("doc") != "DN":
            r["doc"] = "CN"
        for k in ("txval", "iamt", "camt", "samt", "csamt"):
            r[k] = abs(r.get(k) or 0.0)
        r["is_return"] = True
    return recs


def sheet_unit(rows: List[List[Any]], hi: int) -> Optional[float]:
    """The unit a sheet declares above or in its header ("In ₹ Hundreds", "(Rs. in lakhs)", "Amount in thousands"), else None.
    Trial balances and registers printed from audit packs are often in hundreds / thousands / lakhs."""
    top = max(hi, 0) + 1
    for r in rows[:min(top, 15)]:
        for cell in r or []:
            if isinstance(cell, str) and cell.strip():
                unit = _unit_on_line(cell)
                if unit and unit != 1.0:
                    return unit
                if unit == 1.0:
                    return 1.0
    return None


_UNIT_NAMES = {1e2: "hundreds", 1e3: "thousands", 1e5: "lakhs", 1e6: "millions", 1e7: "crores"}


def parse_trial_balance(rows: List[List[Any]], hi: int, unit: float = 1.0) -> List[dict]:
    hs = [_norm_h(h) for h in rows[hi]] if hi >= 0 else []
    find = lambda *keys: next((i for i, h in enumerate(hs) if any(k in h for k in keys)), None)  # noqa: E731
    ci_led = find("ledger", "particular", "account", "name")
    ci_grp = find("group", "under", "head", "schedule")
    ci_dr, ci_cr = find("debit", "dr"), find("credit", "cr")
    ci_amt = find("closing", "balance", "amount")
    first = hi + 1
    if ci_dr is None and ci_cr is None:
        # Tally's Excel export: "Particulars | Closing Balance" with "Debit | Credit" on the row below (or above)
        for j in (hi + 1, hi + 2, hi - 1):
            if 0 <= j < len(rows) and rows[j]:
                sub = [_norm_h(c) for c in rows[j]]
                dr_i = next((i for i, h in enumerate(sub) if h in ("debit", "dr", "dr.", "debit balance")), None)
                cr_i = next((i for i, h in enumerate(sub) if h in ("credit", "cr", "cr.", "credit balance")), None)
                if dr_i is not None and cr_i is not None:
                    ci_dr, ci_cr = dr_i, cr_i
                    first = max(first, j + 1)
                    break
    out = []
    for r in rows[first:]:
        if not r or ci_led is None or ci_led >= len(r) or not r[ci_led]:
            continue
        name = str(r[ci_led]).strip()
        if name.lower().startswith(("total", "grand total")):
            continue
        dr = num(r[ci_dr]) if ci_dr is not None and ci_dr < len(r) else 0.0
        cr = num(r[ci_cr]) if ci_cr is not None and ci_cr < len(r) else 0.0
        if ci_dr is None and ci_cr is None and ci_amt is not None and ci_amt < len(r):
            raw = r[ci_amt]
            val = num(raw)
            if str(raw).strip().lower().endswith("cr"):
                cr = abs(val)
            else:
                dr = val
        dr, cr = dr * unit, cr * unit
        out.append({"ledger": name, "group": str(r[ci_grp]).strip() if ci_grp is not None and ci_grp < len(r) and r[ci_grp] else "",
                    "debit": r2(dr), "credit": r2(cr), "net": r2(dr - cr)})
    return _drop_group_totals(out)


# Tally's own groups. A detailed trial balance exported to Excel lists these with their total, followed by their
# ledgers: counting both would double every figure.
TALLY_GROUPS = {
    "capital account", "reserves & surplus", "current liabilities", "duties & taxes", "provisions", "sundry creditors",
    "loans (liability)", "bank od a/c", "bank od accounts", "secured loans", "unsecured loans", "current assets",
    "bank accounts", "cash-in-hand", "cash in hand", "deposits (asset)", "loans & advances (asset)", "stock-in-hand",
    "stock in hand", "sundry debtors", "fixed assets", "investments", "misc. expenses (asset)", "suspense a/c",
    "sales accounts", "purchase accounts", "direct incomes", "direct expenses", "indirect incomes", "indirect expenses",
    "branch / divisions", "opening stock", "closing stock",
}


def _drop_group_totals(ledgers: List[dict]) -> List[dict]:
    """Leave out a Tally group line (by name) that has no amount, or whose following lines add up to its amount; those
    lines get the group's name. Worked from the bottom up, so a sub-group is settled before the group holding it."""
    rows = list(ledgers)
    for i in range(len(rows) - 1, -1, -1):
        row = rows[i]
        if row["ledger"].strip().lower() not in TALLY_GROUPS:
            continue
        if not (row["debit"] or row["credit"]):
            if i + 1 < len(rows) and rows[i + 1]["ledger"].strip().lower() not in TALLY_GROUPS:
                for x in rows[i + 1:]:
                    if x["ledger"].strip().lower() in TALLY_GROUPS:
                        break
                    x["group"] = x.get("group") or row["ledger"]
            del rows[i]
            continue
        run = 0.0
        for j in range(i + 1, len(rows)):
            run += rows[j]["net"]
            if j > i and abs(run - row["net"]) <= 0.5 and run:
                for x in rows[i + 1:j + 1]:
                    x["group"] = x.get("group") or row["ledger"]
                del rows[i]
                break
    return rows


def _is_tally_ledger_report(rows: List[List[Any]], hi: int) -> bool:
    """Tally's ledger-vouchers report (a group exported with "Ledger:" blocks and Date / Particulars / Vch Type /
    Vch No. / Debit / Credit columns)."""
    if hi < 0:
        return False
    hs = [_norm_h(h) for h in rows[hi]]
    has_cols = "debit" in hs and "credit" in hs and any(h in ("vch type", "voucher type") for h in hs)
    has_ledger = any(isinstance(r[0] if r else None, str) and _norm_h(r[0]).startswith("ledger:") for r in rows[:hi + 3] if r)
    return has_cols and (has_ledger or any(isinstance(c, str) and "group:" in c.lower() for r in rows[:hi] for c in (r or [])))


def parse_tally_ledger_assets(rows: List[List[Any]], hi: int, unit: float = 1.0) -> List[dict]:
    """Additions to fixed assets from a Tally "Group: Fixed Assets" ledger-vouchers export.

    Each "Ledger: <asset>" block lists the vouchers posted to that asset ledger. Debits from Purchase / Journal /
    Payment vouchers are additions (capital goods ITC, GSTR-9 Table 6B/6E); the opening balance, depreciation,
    sales and other credits are not."""
    hs = [_norm_h(h) for h in rows[hi]]
    ci = lambda *keys: next((i for i, h in enumerate(hs) if h in keys), None)  # noqa: E731
    c_date, c_part, c_type, c_no, c_dr, c_cr = (ci("date"), ci("particulars"), ci("vch type", "voucher type"),
                                                 ci("vch no.", "vch no", "voucher no.", "voucher no"), ci("debit"), ci("credit"))
    asset = ""
    out: List[dict] = []
    for i, r in enumerate(rows):
        if not r:
            continue
        head = _norm_h(r[0]) if r and isinstance(r[0], str) else ""
        if head.startswith("ledger:"):
            asset = str(r[1] if len(r) > 1 and r[1] else r[0].split(":", 1)[-1]).strip()
            continue
        if i <= hi or not asset:
            continue
        g = lambda c: r[c] if c is not None and c < len(r) else None  # noqa: E731
        date_v = parse_date(g(c_date))
        if not date_v:
            continue
        # Tally writes "To"/"By" in Particulars and the party in the next column
        part = " ".join(str(x).strip() for x in r[(c_part or 1):(c_part or 1) + 2] if x not in (None, "") and str(x).strip().lower() not in ("to", "by"))
        vtype = _norm_h(g(c_type))
        debit = num(g(c_dr)) * unit
        low = part.lower()
        if debit <= 0 or not vtype or "opening balance" in low or "depreciation" in low:
            continue
        no = str(g(c_no) or "").strip()
        # a Tally voucher number is not the supplier's invoice number: it is matched with its date, never alone
        out.append({"asset": asset, "inv_no": no, "inv_key": "", "vch_no": no, "vch_type": str(g(c_type) or "").strip(),
                    "date": date_v, "cost": r2(debit), "supplier": part})
    return out


def parse_fixed_assets(rows: List[List[Any]], hi: int, unit: float = 1.0) -> List[dict]:
    if _is_tally_ledger_report(rows, hi):
        return parse_tally_ledger_assets(rows, hi, unit)
    hs = [_norm_h(h) for h in rows[hi]] if hi >= 0 else []
    find = lambda *keys: next((i for i, h in enumerate(hs) if any(k in h for k in keys)), None)  # noqa: E731
    ci = {"name": find("asset", "description", "particular"), "inv": find("invoice", "bill"), "date": find("date"),
          "cost": find("cost", "amount", "value"), "supplier": find("supplier", "vendor")}
    out = []
    for r in rows[hi + 1:]:
        g = lambda k: r[ci[k]] if ci[k] is not None and ci[k] < len(r) else None  # noqa: E731
        if not r or not g("name"):
            continue
        out.append({"asset": str(g("name")).strip(), "inv_no": str(g("inv") or "").strip(),
                    "inv_key": norm_invoice(g("inv"))[0], "date": parse_date(g("date")), "cost": r2(num(g("cost")) * unit),
                    "supplier": str(g("supplier") or "").strip()})
    return out


# ── Trial balance printed as a PDF (Tally / Busy / Marg "Trial Balance") ──────────

_TB_AMOUNT = re.compile(r"^\(?-?\d[\d,]*(?:\.\d+)?\)?$")
_TB_SKIP = ("trialbalance", "carriedover", "broughtforward", "continued", "page", "particulars", "closingbalance", "openingbalance")


def _tb_lines(page) -> List[List[dict]]:
    """The words of a page grouped into lines (top to bottom), each line left to right."""
    words = page.extract_words(keep_blank_chars=False, use_text_flow=False)
    words.sort(key=lambda w: (round(w["top"]), w["x0"]))
    lines: List[List[dict]] = []
    for w in words:
        if lines and abs(lines[-1][0]["top"] - w["top"]) <= 3:
            lines[-1].append(w)
        else:
            lines.append([w])
    return [sorted(ln, key=lambda w: w["x0"]) for ln in lines]


def tb_sales(ledgers: List[dict]) -> Optional[float]:
    """Turnover shown by the sales ledgers of a trial balance (credit less debit), or None when there are none."""
    rev, hit = 0.0, False
    for row in ledgers:
        name = f"{row.get('ledger', '')} {row.get('group', '')}".lower()
        if any(w in name for w in ("sales", "revenue from operations", "income from services", "service income",
                                   "professional fees received", "fees received", "turnover")) \
                and "purchase" not in name:
            # a "Sales Return" ledger has a debit balance: it reduces turnover (GSTR-9C Table 5A)
            rev += float(row.get("credit") or 0) - float(row.get("debit") or 0)
            hit = True
    return r2(rev) if hit else None


def parse_trial_balance_pdf(content: bytes, unit: Optional[float] = None) -> Dict[str, Any]:
    """A trial balance printed to PDF: groups at the left margin, their ledgers indented under them, a Debit and a
    Credit column. Only the lowest lines (the ledgers) are kept, each tagged with the group it sits under, so a group
    total and the ledgers under it are never counted twice. The unit comes from the heading ("In ₹ Hundreds"), else
    from *unit* (the one the user chose), else the figures are taken as rupees and the result says so."""
    import pdfplumber

    entries: List[dict] = []
    printed: Optional[Dict[str, float]] = None
    declared: Optional[float] = None
    heading_seen = False
    dr_x = cr_x = dr_x0 = None
    warnings: List[str] = []
    with pdfplumber.open(io.BytesIO(content)) as pdf:
        pages = pdf.pages[:80]
        for page in pages:
            page_rows: List[dict] = []
            for line in _tb_lines(page):
                text = " ".join(w["text"] for w in line)
                low = text.lower()
                squeezed = re.sub(r"\s+", "", low)
                # the column headings (the right-most Debit / Credit pair is the closing balance)
                heads = [w for w in line if w["text"].lower() in ("debit", "credit")]
                if heads and len(heads) == len(line.copy()) - sum(1 for w in line if w["text"].lower() in ("closing", "balance", "opening", "transactions")):
                    drs = [w for w in heads if w["text"].lower() == "debit"]
                    crs = [w for w in heads if w["text"].lower() == "credit"]
                    if drs and crs:
                        dr_x, cr_x, dr_x0 = drs[-1]["x1"], crs[-1]["x1"], drs[-1]["x0"]
                    continue
                if not heading_seen or not page_rows:
                    u = _unit_on_line(text)
                    if u is not None and declared is None:
                        declared = u
                # trailing amounts (right of the name area), with an optional Dr / Cr marker after each
                toks: List[tuple] = []
                i = len(line) - 1
                limit = (dr_x0 - 80) if dr_x0 is not None else 0
                while i >= 0:
                    w = line[i]
                    side = None
                    if w["text"].lower().rstrip(".") in ("dr", "cr") and i > 0:
                        side = w["text"].lower().rstrip(".")
                        i -= 1
                        w = line[i]
                    if _TB_AMOUNT.match(w["text"]) and w["x0"] >= limit and (re.search(r"[.,]", w["text"]) or side):
                        toks.insert(0, (w, side))
                        i -= 1
                        continue
                    break
                name_words = line[: i + 1] if toks else line
                name = " ".join(w["text"] for w in name_words).strip()
                sq = re.sub(r"\s+", "", name.lower())
                if not toks or not name:
                    continue
                vals = []
                for w, side in toks:
                    v = abs(num(w["text"]))
                    if side:
                        col = "cr" if side == "cr" else "dr"
                    elif dr_x is not None and cr_x is not None:
                        col = "dr" if abs(w["x1"] - dr_x) <= abs(w["x1"] - cr_x) else "cr"
                    else:
                        col = "dr"
                    vals.append((col, v))
                # keep only the closing pair when several columns print (opening / transactions / closing)
                dr = sum(v for c, v in vals[-2:] if c == "dr")
                cr = sum(v for c, v in vals[-2:] if c == "cr")
                if sq.startswith("grandtotal") or (sq.startswith("total") and len(sq) <= 6):
                    printed = {"debit": dr, "credit": cr}
                    continue
                if any(sq.startswith(k) for k in _TB_SKIP):
                    continue
                page_rows.append({"name": name, "x0": name_words[0]["x0"], "dr": dr, "cr": cr})
            # indentation → level, per page (a group sits at the left margin, its ledgers further right)
            xs = sorted({round(r["x0"], 1) for r in page_rows})
            levels: List[float] = []
            for x in xs:
                if not levels or x - levels[-1] > 3:
                    levels.append(x)
            for r in page_rows:
                r["level"] = max(i for i, lx in enumerate(levels) if r["x0"] - lx > -3)
            entries.extend(page_rows)
            heading_seen = True

    if not entries:
        return {"ledgers": [], "unit": 1.0, "unit_source": "", "warnings": [
            "No trial balance lines could be read from this PDF. If it is a scan, upload the Excel or text PDF instead."]}

    factor = unit if unit else (declared if declared else 1.0)
    source = "chosen by you" if unit else (f"declared in the heading ({_UNIT_NAMES.get(declared, 'rupees')})" if declared else "no unit line found, taken as rupees")
    ledgers: List[dict] = []
    stack: List[dict] = []
    for idx, e in enumerate(entries):
        while stack and stack[-1]["level"] >= e["level"]:
            stack.pop()
        nxt = entries[idx + 1] if idx + 1 < len(entries) else None
        is_leaf = not (nxt and nxt["level"] > e["level"])
        if is_leaf:
            dr, cr = e["dr"] * factor, e["cr"] * factor
            ledgers.append({"ledger": e["name"], "group": stack[-1]["name"] if stack else e["name"],
                            "head": stack[0]["name"] if stack else e["name"],
                            "debit": r2(dr), "credit": r2(cr), "net": r2(dr - cr)})
        stack.append(e)

    tot_dr, tot_cr = r2(sum(r["debit"] for r in ledgers)), r2(sum(r["credit"] for r in ledgers))
    if printed:
        pd_, pc_ = r2(printed["debit"] * factor), r2(printed["credit"] * factor)
        if abs(pd_ - tot_dr) > 1 or abs(pc_ - tot_cr) > 1:
            warnings.append(f"The ledgers read add up to Dr {tot_dr:,.2f} / Cr {tot_cr:,.2f} but the printed Grand Total is "
                            f"Dr {pd_:,.2f} / Cr {pc_:,.2f}. Some lines may have been missed — check this trial balance.")
    else:
        warnings.append("No Grand Total line was found to check the ledgers against.")
    if abs(tot_dr - tot_cr) > 1:
        warnings.append(f"Debits ({tot_dr:,.2f}) and credits ({tot_cr:,.2f}) do not match — a trial balance must tally.")
    return {"ledgers": ledgers, "unit": factor, "unit_source": source, "warnings": warnings,
            "totals": {"debit": tot_dr, "credit": tot_cr}, "sales": tb_sales(ledgers)}


# ── PDFs ─────────────────────────────────────────────────────────────────────

# Captions read from the statement of profit and loss / balance sheet (matched at the start of a line).
_FS_LINES = {
    "revenue_from_operations": (r"revenue\s+from\s+operations?", ("pl",)),
    "other_income": (r"other\s+income", ("pl",)),
    "total_income": (r"total\s+(?:revenue|income)", ("pl",)),
    "total_expenses": (r"total\s+expenses", ("pl",)),
    "profit_before_tax": (r"profit\s*(?:/\s*\(loss\)\s*)?before\s+tax", ("pl",)),
    "profit_after_tax": (r"profit\s*/?\s*\(?loss\)?\s+for\s+the\s+(?:period|year)", ("pl",)),
    "trade_receivables": (r"trade\s+receivables?", ("bs",)),
    "trade_payables": (r"trade\s+payables?", ("bs",)),
    "inventories": (r"inventor(?:y|ies)", ("bs",)),
    "unbilled_revenue": (r"unbilled\s+(?:revenue|receivables?)", ("bs", "notes")),
    "advance_from_customers": (r"advances?\s+(?:received\s+)?from\s+customers?", ("bs", "notes")),
}

_UNIT_WORDS = (
    (r"crores?|crs?\.?", 1e7), (r"millions?|mn", 1e6), (r"lakhs?|lacs?", 1e5),
    (r"thousands?|['’]\s?000|000['’]?s", 1e3), (r"hundreds?", 1e2),
)
# The rupee sign often comes out of PDFs as a back-tick (Rupee fonts map ₹ to `), or as "Rs", "INR", "₹".
_CUR = r"(?:₹|`|rs\.?|inr|rupees|amount|amounts|figures?)"


def _unit_on_line(line: str) -> Optional[float]:
    """The unit a heading line declares ("In ` Hundreds", "(₹ in lakhs)", "Amount in Rs.", "In `"), else None."""
    t = " " + re.sub(r"\s+", " ", (line or "").lower()) + " "
    if len(t) > 160:
        return None
    for words, mult in _UNIT_WORDS:
        if re.search(r"(?:\bin\b|" + _CUR + r")\s*(?:" + _CUR + r"\s*)?(?:in\s+)?(?:" + words + r")\b", t) \
                or re.search(r"\(\s*" + _CUR + r"?\s*(?:in\s+)?(?:" + words + r")\s*\)", t):
            return mult
    # a plain rupee declaration: "In `", "(In ₹)", "Amount in Rs.", "Figures in INR"
    if re.fullmatch(r"\s*\(?\s*(?:(?:amounts?|figures?)\s+)?(?:are\s+)?in\s+(?:₹|`|rs\.?|inr|rupees)\s*\)?\s*(?:except.*)?", t.strip() + " "):
        return 1.0
    if re.search(r"^\s*\(?\s*(?:₹|`|rs\.?|inr)\s*\)?\s*$", t):
        return 1.0
    return None


def _fs_multiplier(text: str) -> float:
    """The first unit declared anywhere in the text (kept for callers that need one number)."""
    for line in (text or "").splitlines():
        unit = _unit_on_line(line)
        if unit and unit != 1.0:
            return unit
    return 1.0


_PAGE_SECTIONS = (
    ("tax", r"computation\s+of\s+(?:total\s+)?income|computation\s+of\s+tax|statement\s+of\s+total\s+income"),
    ("pl", r"statement\s+of\s+profit\s+(?:and|&)\s+loss|profit\s+(?:and|&)\s+loss\s+(?:account|a/c|statement)|income\s+(?:and|&)\s+expenditure"),
    ("bs", r"balance\s+sheet\s+(?:as\s+(?:at|on)|for)"),
    ("notes", r"notes?\s+(?:no\.?|forming|on|to)\b|schedules?\s+(?:to|forming)"),
)
_AMT = r"\(?-?\d[\d,]*(?:\.\d+)?\)?"
_LINE_RE = re.compile(r"^(?P<cap>.*?[A-Za-z\)\]:%/&].*?)?\s*(?P<nums>(?:(?:" + _AMT + r"|-)\s+)*(?:" + _AMT + r"|-))\s*$")
_EPS_RE = re.compile(r"\b(?:basic|diluted|earnings?\s+per\s+(?:equity\s+)?share|eps|face\s+value|par\s+value|no\.?\s+of\s+shares|number\s+of\s+(?:equity\s+)?shares)\b", re.I)


def _section_of(text: str, previous: str) -> str:
    t = (text or "").lower()
    hits = {name: m.start() for name, pat in _PAGE_SECTIONS for m in [re.search(pat, t)] if m}
    if not hits:
        return previous
    # the heading nearest the top of the page wins (a notes page can mention "balance sheet" further down)
    return min(hits, key=hits.get)


def _amount(tok: str) -> Optional[float]:
    if tok == "-":
        return 0.0
    v = num(tok)
    return v


def _statement_lines(pages: List[str], force_unit: Optional[float] = None) -> Tuple[List[dict], List[str]]:
    """Every line that carries amounts, with its page, section, unit and the amounts converted to rupees."""
    out: List[dict] = []
    units_seen: List[str] = []
    unit = force_unit or 1.0
    section = "other"
    for pno, text in enumerate(pages, 1):
        new_section = _section_of(text, section)
        if new_section != section:
            section = new_section
            if section == "tax":
                unit = 1.0  # income-tax computations are always in rupees
            elif force_unit and unit == 1.0:
                unit = force_unit
        for raw in (text or "").splitlines():
            line = raw.strip()
            if not line:
                continue
            declared = _unit_on_line(line)
            if declared is not None and section != "tax":
                unit = force_unit or declared
                units_seen.append(f"p{pno}: {line[:60]} → ×{int(declared) if declared >= 1 else declared}")
                continue
            m = _LINE_RE.match(line)
            if not m:
                continue
            cap = (m.group("cap") or "").strip(" :-")
            toks = m.group("nums").split()
            note = ""
            # "Revenue from operations 16 856881.37 589885.83": a small integer before amounts is the note number
            if section in ("pl", "bs") and len(toks) >= 2 and re.fullmatch(r"\d{1,2}", toks[0]) and not re.fullmatch(r"\d{1,2}", toks[1]):
                note = toks.pop(0)
            if section in ("pl", "bs") and len(toks) == 1 and re.fullmatch(r"\d{1,2}", toks[0]) and cap:
                continue  # "Tax expense: 24" — a note reference, no amount
            values = [_amount(t) for t in toks]
            if not values or all(v is None for v in values):
                continue
            # money columns carry decimals or Indian/International grouping; share counts and % do not get scaled
            # (every amount on the line has decimals or digit grouping, so "189000 47.25" — shares and % — is not money)
            money_toks = [t for t in toks if t not in ("-", "0", "(0)")]
            is_money = not _EPS_RE.search(cap) and bool(money_toks) \
                and all(("." in t or "," in t) for t in money_toks)
            mult = unit if (is_money and section != "tax") else 1.0
            out.append({
                "page": pno, "section": section, "caption": cap, "note": note,
                "raw": toks, "unit": mult,
                "current": r2((values[0] or 0) * mult) if values else None,
                "previous": r2((values[1] or 0) * mult) if len(values) > 1 else None,
                "values": [r2((v or 0) * mult) for v in values],
            })
    return out, units_seen


def _pick_line(lines: List[dict], pattern: str, sections: Tuple[str, ...]) -> Optional[dict]:
    rx = re.compile(r"^\s*" + pattern + r"\b", re.I)
    for want in sections:
        for ln in lines:
            if ln["section"] == want and ln["caption"] and rx.search(ln["caption"]) and ln["current"] is not None:
                return ln
    return None


def parse_financials_pdf(content: bytes, unit: Optional[float] = None) -> Dict[str, Any]:
    """Audited financial statements: every page and every amount line, read with the unit that applies where it
    stands ("In ` Hundreds", "₹ in lakhs", … or rupees), then the headline figures GSTR-9C needs, cross-checked."""
    import pdfplumber
    pages: List[str] = []
    with pdfplumber.open(io.BytesIO(content)) as pdf:
        for page in pdf.pages[:120]:
            pages.append(page.extract_text() or "")
    text = "\n".join(pages)
    warnings: List[str] = []
    if not text.strip():
        return {"figures": {}, "multiplier": 1.0, "text": "", "pages": len(pages), "lines": [],
                "warnings": ["This PDF has no readable text (a scan). Upload the text PDF of the audited statements, "
                             "or enter turnover in GSTR-9C Table 5A by hand."]}

    lines, units_seen = _statement_lines(pages, unit)
    found: Dict[str, float] = {}
    previous: Dict[str, float] = {}
    sources: Dict[str, str] = {}
    for key, (pat, sections) in _FS_LINES.items():
        ln = _pick_line(lines, pat, sections)
        if ln:
            found[key] = ln["current"]
            if ln["previous"] is not None:
                previous[key] = ln["previous"]
            sources[key] = f"page {ln['page']} · {ln['caption'][:60]} · {' '.join(ln['raw'])}" + (
                f" × {int(ln['unit']):,}" if ln["unit"] and ln["unit"] != 1 else "")

    if previous.get("unbilled_revenue"):
        found["unbilled_revenue_opening"] = previous["unbilled_revenue"]

    # Cross-check 1: the income-tax computation states profit before tax in rupees.
    tax_pbt = None
    for ln in lines:
        if ln["section"] == "tax" and re.search(r"profit\s+before\s+tax", ln["caption"], re.I) and ln["current"]:
            tax_pbt = ln["current"]
            break
    stmt_pbt = _pick_line(lines, _FS_LINES["profit_before_tax"][0], ("pl",))
    if tax_pbt and stmt_pbt and stmt_pbt["current"]:
        ratio = tax_pbt / stmt_pbt["current"]
        if abs(ratio - 1) > 0.001:
            fix = next((m for m in (100.0, 1000.0, 1e5, 1e7, 1e6) if abs(ratio - m) / m < 0.001), None)
            if fix:
                # the statements' unit heading was missed or absent: scale every statement figure by what the tax
                # computation proves
                for ln in lines:
                    if ln["section"] != "tax" and ln["unit"] != 0 and not _EPS_RE.search(ln["caption"]):
                        ln["values"] = [r2(v * fix) for v in ln["values"]]
                        ln["current"] = ln["values"][0] if ln["values"] else None
                        ln["previous"] = ln["values"][1] if len(ln["values"]) > 1 else None
                        ln["unit"] = (ln["unit"] or 1) * fix
                found = {k: r2(v * fix) for k, v in found.items()}
                previous = {k: r2(v * fix) for k, v in previous.items()}
                warnings.append(f"No unit heading was found, but profit before tax in the tax computation "
                                f"(₹{tax_pbt:,.2f}) shows the statements are in units of {int(fix):,}. Figures were scaled.")
            else:
                warnings.append(f"Profit before tax differs: statements ₹{stmt_pbt['current']:,.2f}, "
                                f"tax computation ₹{tax_pbt:,.2f}. Check the turnover figure.")

    # Cross-check 2: total income = revenue from operations + other income.
    if found.get("total_income") and found.get("revenue_from_operations") is not None:
        expect = found["revenue_from_operations"] + found.get("other_income", 0.0)
        if abs(expect - found["total_income"]) > max(1.0, found["total_income"] * 0.0005):
            warnings.append(f"Total income (₹{found['total_income']:,.2f}) is not revenue from operations plus other "
                            f"income (₹{expect:,.2f}). Check the statements.")
    if "revenue_from_operations" not in found:
        warnings.append("Revenue from operations was not found in the statement of profit and loss. "
                        "Enter turnover in GSTR-9C Table 5A by hand.")

    mult = next((ln["unit"] for ln in lines if ln["section"] in ("pl", "bs") and ln["unit"] and ln["unit"] != 1), 1.0)
    keep = [{k: ln[k] for k in ("page", "section", "caption", "note", "current", "previous", "values", "unit")}
            for ln in lines if ln["section"] in ("pl", "bs", "notes", "tax")][:1500]
    return {"figures": found, "previous_year": previous, "sources": sources, "multiplier": mult,
            "units": units_seen[:60], "lines": keep, "warnings": warnings,
            "text": text[:60000], "pages": len(pages)}


def detect_pdf(content: bytes) -> str:
    try:
        import pdfplumber
        with pdfplumber.open(io.BytesIO(content)) as pdf:
            head = " ".join((p.extract_text() or "") for p in pdf.pages[:3]).lower()
    except Exception:
        return "UNKNOWN"
    if "gstr-9" in head and ("system computed" in head or "annual return" in head) and "balance sheet" not in head:
        return "SYS_GSTR9_PDF"
    if "trial balance" in head and "debit" in head and "credit" in head and "balance sheet" not in head:
        return "TRIAL_BALANCE"
    if any(w in head for w in ("balance sheet", "profit and loss", "statement of profit", "auditor", "financial statements")):
        return "AUDITED_FINANCIALS_PDF"
    return "UNKNOWN"


# ── entry point ──────────────────────────────────────────────────────────────


def checksum(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def json_gstin(obj: Any) -> str:
    """The taxpayer GSTIN a portal JSON belongs to (top level, or under "data" as in GSTR-2B)."""
    if not isinstance(obj, dict):
        return ""
    inner = obj.get("data") if isinstance(obj.get("data"), dict) else {}
    g = clean_gstin(str(obj.get("gstin") or inner.get("gstin") or ""))
    return g if gstin_ok(g) else ""


REGISTERS = {"SALES_REGISTER", "PURCHASE_REGISTER", "SALES_RETURN_REGISTER", "PURCHASE_RETURN_REGISTER"}
# A returns register is read like its register, every line being a return (a credit note for GSTR-9 / 9C).
RETURN_OF = {"SALES_REGISTER": "SALES_RETURN_REGISTER", "PURCHASE_REGISTER": "PURCHASE_RETURN_REGISTER"}
BOOK_OF = {"SALES_RETURN_REGISTER": "SALES_REGISTER", "PURCHASE_RETURN_REGISTER": "PURCHASE_REGISTER"}


def _pick(hint: Optional[str], detected: str) -> str:
    """The upload zone is a soft hint: content detection wins, except that the zone settles sales vs purchase
    registers (both look alike) and names files whose content could not be recognised."""
    if not hint or hint not in DOC_TYPES:
        return detected
    if detected in ("UNKNOWN", "", None):
        return hint
    if detected in REGISTERS and hint in REGISTERS:
        # the zone settles sales vs purchase; a sheet titled "Sales Return" in the sales zone is still the returns
        return detected if BOOK_OF.get(detected) == hint else hint
    if detected == "GSTR2B_EXCEL" and hint in ("GSTR2B_JSON", "GSTR2B_EXCEL"):
        return detected
    return detected


def parse_file(filename: str, content: bytes, hint: Optional[str] = None, _depth: int = 0, unit: Optional[float] = None) -> List[Dict[str, Any]]:
    """One or more parsed documents (an archive yields one per file inside it)."""
    from . import portal_files as PF

    unit_choice = unit  # the unit the person chose for this upload (None = read it from the file)
    name = (filename or "file").strip()
    low = name.lower()
    base = {"filename": name, "checksum": checksum(content), "size": len(content), "doc_type": "UNKNOWN",
            "records": [], "meta": {}, "warnings": []}
    try:
        members = PF.extract_archive(name, content) if _depth < 3 else None
    except PF.ArchiveError as exc:
        return [{**base, "warnings": [str(exc)], "label": DOC_LABELS["UNKNOWN"]}]
    if members is not None:
        out: List[Dict[str, Any]] = []
        for path, data in members:
            out.extend(parse_file(path.rsplit("/", 1)[-1], data, None, _depth + 1, unit))
        if not out:
            return [{**base, "warnings": ["The archive has no files in it."], "label": DOC_LABELS["UNKNOWN"]}]
        return out
    doc: Dict[str, Any] = dict(base)
    try:
        if low.endswith(".json") or content.lstrip()[:1] in (b"{", b"["):
            obj = json.loads(content.decode("utf-8-sig"))
            kind = _pick(hint, detect_json(obj))
            doc["doc_type"] = kind
            if kind == "GSTR1_JSON":
                p = parse_gstr1(obj)
                doc["records"], doc["meta"] = p["records"], {"hsn": p["hsn"], **p["summary"]}
            elif kind == "GSTR3B_JSON":
                doc["meta"] = parse_gstr3b(obj)
            elif kind == "GSTR2B_JSON":
                p = parse_gstr2b(obj)
                doc["records"], doc["meta"] = p["records"], {"periods": p["periods"]}
            elif kind == "SYS_GSTR9_JSON":
                doc["meta"] = {"gstr9": _find_key(obj, ("table4",)) or obj}
            own = json_gstin(obj)
            if own and kind != "UNKNOWN":
                doc["meta"]["gstin"] = own
        elif low.endswith(".pdf") or content[:5] == b"%PDF-":
            _parse_pdf(doc, content, hint, PF, unit)
        else:
            sheets = _sheets(content, name)
            if PF.is_portal_2b_workbook(sheets):
                p = PF.parse_gstr2b_excel(sheets, name, _rec, parse_date)
                doc["doc_type"] = "GSTR2B_EXCEL"
                doc["records"], doc["meta"] = p["records"], p["meta"]
                doc["warnings"].extend(p["warnings"])
                if not p["records"]:
                    doc["warnings"].append("No invoices found in this GSTR-2B workbook.")
            else:
                _read_sheets(doc, sheets, hint, unit_choice)
                if doc["doc_type"] == "UNKNOWN":
                    doc["warnings"].append("Could not recognise the columns. Choose the document type and upload again.")
    except Exception as exc:  # a bad file never stops the others
        doc["warnings"].append(f"Could not read this file: {exc}")
    doc["label"] = doc.get("label") or DOC_LABELS.get(doc["doc_type"], doc["doc_type"])
    return [doc]


def _read_sheets(doc: Dict[str, Any], sheets: List[Tuple[str, List[List[Any]]]], hint: Optional[str],
                 unit_choice: Optional[float]) -> None:
    """Registers, trial balances and fixed asset registers from table rows (Excel, CSV, XML, or tables in a PDF)."""
    for sheet, rows in sheets:
        hi, cols = _header_row(rows)
        kind = _pick(hint, _classify_sheet(sheet, rows, hi, cols))
        if kind == "UNKNOWN":
            continue
        if kind in REGISTERS or kind == "GSTR2B_EXCEL":
            kind_for_rows = "PURCHASE_REGISTER" if kind == "GSTR2B_EXCEL" else BOOK_OF.get(kind, kind)
            recs = parse_register(rows, hi, cols, kind_for_rows)
            if kind in BOOK_OF:
                recs = as_returns(recs)
            if kind == "GSTR2B_EXCEL":
                for rec in recs:
                    rec["src"] = "gstr2b"
            doc["records"].extend(recs)
            doc["doc_type"] = kind
            doc["meta"].setdefault("columns", {}).update({f: str(rows[hi][i]) for f, i in cols.items()})
        elif kind == "TRIAL_BALANCE":
            doc["doc_type"] = kind
            unit = unit_choice or sheet_unit(rows, hi)
            doc["meta"]["ledgers"] = parse_trial_balance(rows, hi, unit or 1.0)
            doc["meta"]["unit_source"] = ("chosen by you" if unit_choice else "declared in the sheet heading" if unit
                                          else "no unit line found, taken as rupees")
            doc["meta"]["sales"] = tb_sales(doc["meta"]["ledgers"])
            if unit and unit != 1.0:
                doc["meta"]["unit"] = unit
                doc["warnings"].append(f"Amounts in this trial balance are in {_UNIT_NAMES.get(unit, unit)}: every figure was "
                                       f"multiplied by {int(unit):,} to give rupees.")
        elif kind == "FIXED_ASSET_REGISTER":
            doc["doc_type"] = kind
            unit = unit_choice or sheet_unit(rows, hi)
            doc["meta"]["assets"] = parse_fixed_assets(rows, hi, unit or 1.0)
            if unit and unit != 1.0:
                doc["meta"]["unit"] = unit
                doc["warnings"].append(f"Costs in this fixed asset register are in {_UNIT_NAMES.get(unit, unit)}: every figure was "
                                       f"multiplied by {int(unit):,} to give rupees.")


def _parse_pdf(doc: Dict[str, Any], content: bytes, hint: Optional[str], PF: Any, unit: Optional[float] = None) -> None:
    kind, pt = PF.detect_portal_pdf(content)
    if pt is not None and pt.error and not pt.text.strip():
        doc["warnings"].append(pt.error)
        return
    if kind in ("GSTR1", "GSTR1A"):
        p = PF.parse_gstr1_pdf(pt, doc["filename"], _rec, kind)
        doc["doc_type"], doc["records"], doc["meta"] = "GSTR1_JSON", p["records"], p["meta"]
        doc["label"] = "GSTR-1A (portal PDF)" if kind == "GSTR1A" else "GSTR-1 (portal PDF)"
        doc["warnings"].extend(p["warnings"])
    elif kind == "GSTR3B":
        p = PF.parse_gstr3b_pdf(pt, doc["filename"])
        doc["doc_type"], doc["meta"] = "GSTR3B_JSON", p["meta"]
        doc["label"] = "GSTR-3B (portal PDF)"
        doc["warnings"].extend(p["warnings"])
    elif kind == "GSTR2B":
        p = PF.parse_gstr2b_pdf(pt, doc["filename"])
        doc["doc_type"], doc["meta"] = "GSTR2B_PDF", p["meta"]
        doc["warnings"].extend(p["warnings"])
    elif kind == "GSTR2A":
        doc["warnings"].append("GSTR-2A is not used for GSTR-9 (ITC is taken from GSTR-2B). Upload the GSTR-2B JSON or Excel instead.")
    elif kind in ("GSTR9", "GSTR9C") and "balance sheet" not in pt.text.lower():
        doc["warnings"].append("GSTR-9 / 9C PDFs are kept for reference; upload the GSTR-9 JSON from the portal for figures.")
    else:
        detected = detect_pdf(content)
        if hint == "TRIAL_BALANCE" or (detected == "TRIAL_BALANCE" and hint != "AUDITED_FINANCIALS_PDF"):
            doc["doc_type"] = "TRIAL_BALANCE"
            tb = parse_trial_balance_pdf(content, unit)
            doc["meta"] = {"ledgers": tb["ledgers"], "unit": tb.get("unit", 1.0), "unit_source": tb.get("unit_source", ""),
                           "totals": tb.get("totals"), "sales": tb.get("sales")}
            doc["warnings"].extend(tb.get("warnings", []))
            if not tb["ledgers"]:
                doc["doc_type"] = "UNKNOWN"
        elif detected == "AUDITED_FINANCIALS_PDF" or hint == "AUDITED_FINANCIALS_PDF":
            doc["doc_type"] = "AUDITED_FINANCIALS_PDF"
            doc["meta"] = parse_financials_pdf(content, unit)
            doc["warnings"].extend(doc["meta"].pop("warnings", []) or [])
        else:
            # a register or fixed asset register printed to PDF (Tally, Busy): read its table
            tables = _pdf_tables(content)
            if tables:
                _read_sheets(doc, tables, hint, unit)
            if doc["doc_type"] == "UNKNOWN":
                doc["warnings"].append("This PDF is not a GSTR-1, GSTR-3B or GSTR-2B from the GST portal, audited financial "
                                       "statements, or a register whose columns could be read. Upload registers as Excel "
                                       "if you can (Tally: Export → Excel).")
    if doc["doc_type"] != "UNKNOWN" and doc["meta"].get("gstin") and not gstin_ok(doc["meta"]["gstin"]):
        doc["meta"].pop("gstin", None)
