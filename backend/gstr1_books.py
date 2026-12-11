"""GSTR-1 worked out from the books (sales invoices, credit notes, debit notes).

Pure function: `build_gstr1(invoices, company_gstin, month)`. It never touches the database, so the
numbers can be tested and reused by any screen or export. The totals follow the same rules as the
GSTR-3B summary (invoices + debit notes - credit notes, cancelled documents left out) so that Table 3.1(a)
and (c) of GSTR-3B always equal the outward supplies reported here.

Tables produced (portal names in brackets):
  b2b   registered buyers           (4A)      cdnr   notes to registered buyers (9B)
  b2cl  inter-state unregistered over the large-invoice limit (5)
  b2cs  every other unregistered sale, summed by state/rate (7)
  cdnur notes to unregistered buyers on a B2CL sale (9B)
  nil   nil-rated / exempt (8)   hsn  HSN/SAC summary (12)   docs  documents issued (13)
Exports are not separated yet: an invoice with a foreign place of supply is flagged for review.
"""
from __future__ import annotations

import re
from collections import defaultdict
from typing import Any, Dict, Iterable, List, Optional

GSTIN_RE = re.compile(r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")
B2CL_LIMIT = 100000.0      # inter-state, unregistered buyer, invoice value above this -> B2CL (from Aug 2024)
NOTE_TYPES = ("credit_note", "debit_note")
VALID_TYPES = ("tax_invoice",) + NOTE_TYPES
HEADS = ("igst", "cgst", "sgst", "cess")


def _f(v: Any) -> float:
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def _r(v: float) -> float:
    return round(v + 0.0, 2)


def _state_of(gstin: str, code: str = "") -> str:
    g = (gstin or "").strip().upper()
    if GSTIN_RE.match(g):
        return g[:2]
    c = re.sub(r"\D", "", str(code or ""))
    return c.zfill(2) if c else ""


def _lines(inv: dict) -> List[dict]:
    """Per-item amounts. Falls back to the invoice totals as one line when the items are missing."""
    out = []
    for it in inv.get("items") or []:
        out.append({
            "hsn": re.sub(r"\s", "", str(it.get("hsn_sac") or "")),
            "unit": (it.get("unit") or "OTH").upper()[:3],
            "qty": _f(it.get("quantity")),
            "rate": _f(it.get("gst_rate")),
            "taxable": _f(it.get("taxable_value")),
            "igst": _f(it.get("igst_amount")), "cgst": _f(it.get("cgst_amount")),
            "sgst": _f(it.get("sgst_amount")), "cess": _f(it.get("cess_amount")),
        })
    if out:
        return out
    taxable = _f(inv.get("total_taxable"))
    tax = _f(inv.get("total_igst")) + _f(inv.get("total_cgst")) + _f(inv.get("total_sgst"))
    return [{
        "hsn": "", "unit": "OTH", "qty": 0.0,
        "rate": round(tax / taxable * 100, 2) if taxable > 0 else 0.0,
        "taxable": taxable, "igst": _f(inv.get("total_igst")), "cgst": _f(inv.get("total_cgst")),
        "sgst": _f(inv.get("total_sgst")), "cess": _f(inv.get("total_cess")),
    }]


def _blank() -> dict:
    return {"taxable": 0.0, **{h: 0.0 for h in HEADS}}


def _acc(a: dict, sign: float, ln: dict) -> None:
    a["taxable"] += sign * ln["taxable"]
    for h in HEADS:
        a[h] += sign * ln[h]


def _clean(a: dict) -> dict:
    return {k: _r(v) for k, v in a.items()}


def build_gstr1(invoices: Iterable[dict], company_gstin: str, month: str,
                valid_rates: Optional[Iterable[float]] = None) -> Dict[str, Any]:
    own_state = _state_of(company_gstin)
    rates_ok = {float(r) for r in valid_rates} if valid_rates else None

    b2b: Dict[str, list] = defaultdict(list)
    cdnr: Dict[str, list] = defaultdict(list)
    b2cl: List[dict] = []
    cdnur: List[dict] = []
    b2cs: Dict[tuple, dict] = {}
    nil = {k: _blank() for k in ("inter_registered", "intra_registered", "inter_unregistered", "intra_unregistered")}
    hsn: Dict[tuple, dict] = {}
    docs: Dict[str, dict] = {}
    totals = _blank()
    issues: List[dict] = []
    seen_numbers: Dict[tuple, int] = defaultdict(int)
    counts = defaultdict(int)

    def issue(code: str, inv: dict, msg: str, severity: str = "fix") -> None:
        issues.append({"code": code, "severity": severity, "invoice_no": inv.get("invoice_no") or "",
                       "client": inv.get("client_name") or "", "message": msg})

    for inv in invoices:
        kind = inv.get("invoice_type") or "tax_invoice"
        if kind not in VALID_TYPES:
            continue                                   # proforma / estimate are not returns documents
        no = str(inv.get("invoice_no") or "").strip()
        d = docs.setdefault(kind, {"count": 0, "cancelled": 0, "numbers": []})
        if inv.get("status") == "cancelled":
            d["cancelled"] += 1
            d["numbers"].append(no)
            continue
        d["count"] += 1
        d["numbers"].append(no)
        counts["documents"] += 1
        if inv.get("status") == "draft":
            counts["drafts"] += 1
            issue("draft", inv, "Still a draft. It is counted here, so send or cancel it before filing.", "check")

        if no:
            seen_numbers[(kind, no)] += 1
            if seen_numbers[(kind, no)] == 2:
                issue("duplicate_number", inv, f"Number {no} is used more than once. Each document number must be unique.")
        else:
            issue("no_number", inv, "Document has no number.")

        sign = -1.0 if kind == "credit_note" else 1.0
        gstin = str(inv.get("client_gstin") or "").strip().upper()
        registered = bool(GSTIN_RE.match(gstin))
        if gstin and not registered:
            issue("bad_gstin", inv, f"Buyer GSTIN {gstin} is not in a valid format, so it is treated as an unregistered buyer.")
        pos = _state_of(gstin, inv.get("client_state_code")) or own_state
        if not _state_of(gstin, inv.get("client_state_code")):
            issue("no_pos", inv, "Place of supply (buyer state) is missing, so the supplier's state was assumed.", "check")
        lines = _lines(inv)
        inter = bool(inv.get("is_interstate")) or any(l["igst"] > 0 for l in lines)
        if own_state and pos and not inter and pos != own_state:
            inter = True
            issue("pos_mismatch", inv, "Buyer is in another state but the invoice charges CGST/SGST. It should be IGST.")
        if own_state and pos and pos == own_state and any(l["igst"] > 0 for l in lines):
            issue("pos_mismatch", inv, "Buyer is in the same state but the invoice charges IGST. It should be CGST + SGST.")

        value = _f(inv.get("grand_total")) or sum(l["taxable"] + l["igst"] + l["cgst"] + l["sgst"] for l in lines)
        for ln in lines:
            if ln["taxable"] > 0:
                expect = ln["taxable"] * ln["rate"] / 100
                got = ln["igst"] + ln["cgst"] + ln["sgst"]
                if abs(expect - got) > max(1.0, ln["taxable"] * 0.005):
                    issue("tax_mismatch", inv, f"Tax {got:.2f} does not match {ln['rate']:g}% of {ln['taxable']:.2f}.")
                if rates_ok is not None and ln["rate"] not in rates_ok:
                    issue("bad_rate", inv, f"{ln['rate']:g}% is not a valid GST rate.")
            h = ln["hsn"] or "NA"
            if not ln["hsn"] and (ln["taxable"] > 0):
                counts["no_hsn"] += 1
            key = (h, ln["unit"], ln["rate"])
            row = hsn.setdefault(key, {"hsn_sc": h, "uqc": ln["unit"], "rate": ln["rate"], "qty": 0.0, **_blank()})
            row["qty"] += sign * ln["qty"]
            _acc(row, sign, ln)

        # nil / exempt supplies: a tax invoice with no tax at all
        tax_total = sum(l["igst"] + l["cgst"] + l["sgst"] for l in lines)
        if kind == "tax_invoice" and tax_total <= 0:
            bucket = ("inter_" if inter else "intra_") + ("registered" if registered else "unregistered")
            for ln in lines:
                _acc(nil[bucket], 1.0, ln)
            continue
        for ln in lines:
            _acc(totals, sign, ln)

        note_ref = {"note_no": no, "note_date": inv.get("invoice_date"), "note_type": "C" if kind == "credit_note" else "D",
                    "orig_no": inv.get("original_invoice_no") or inv.get("reference_no") or "",
                    "val": _r(value)}
        by_rate: Dict[float, dict] = {}
        for ln in lines:
            _acc(by_rate.setdefault(ln["rate"], _blank()), 1.0, ln)
        itms = [{"rt": rt, **_clean(a)} for rt, a in sorted(by_rate.items())]

        if kind == "tax_invoice":
            if registered:
                b2b[gstin].append({"inum": no, "idt": inv.get("invoice_date"), "val": _r(value), "pos": pos,
                                   "rchrg": "N", "inv_typ": "R", "itms": itms})
            elif inter and value > B2CL_LIMIT:
                b2cl.append({"inum": no, "idt": inv.get("invoice_date"), "val": _r(value), "pos": pos, "itms": itms})
            else:
                _into_b2cs(b2cs, pos, inter, lines, 1.0)
        else:
            if registered:
                cdnr[gstin].append({**note_ref, "pos": pos, "itms": itms})
            elif inter and value > B2CL_LIMIT:
                cdnur.append({**note_ref, "pos": pos, "itms": itms})
            else:
                _into_b2cs(b2cs, pos, inter, lines, -1.0 if kind == "credit_note" else 1.0)

    doc_summary = []
    for kind, label in (("tax_invoice", "Invoices for outward supply"), ("debit_note", "Debit notes"),
                        ("credit_note", "Credit notes")):
        d = docs.get(kind)
        if not d:
            continue
        nums = sorted(n for n in d["numbers"] if n)
        doc_summary.append({"type": kind, "label": label, "from": nums[0] if nums else "", "to": nums[-1] if nums else "",
                            "total": d["count"] + d["cancelled"], "cancelled": d["cancelled"], "net": d["count"]})

    tables = {
        "b2b": [{"ctin": c, "inv": v} for c, v in sorted(b2b.items())],
        "b2cl": b2cl,
        "b2cs": [{"sply_ty": "INTER" if k[1] else "INTRA", "pos": k[0], "rt": k[2], **_clean(a)}
                 for k, a in sorted(b2cs.items()) if abs(a["taxable"]) > 0.004 or abs(a["igst"] + a["cgst"] + a["sgst"]) > 0.004],
        "cdnr": [{"ctin": c, "nt": v} for c, v in sorted(cdnr.items())],
        "cdnur": cdnur,
        "nil": {k: _clean(a) for k, a in nil.items()},
        "hsn": [{**{k: _r(v) if isinstance(v, float) else v for k, v in row.items()}} for row in
                sorted(hsn.values(), key=lambda x: (x["hsn_sc"], x["rate"]))],
        "docs": doc_summary,
    }
    if counts["no_hsn"]:
        issues.append({"code": "hsn_missing", "severity": "fix", "invoice_no": "", "client": "",
                       "message": f"{counts['no_hsn']} item line(s) have no HSN/SAC. Table 12 shows them as NA, "
                                  "which the portal rejects for most taxpayers."})
    return {
        "gstin": company_gstin, "month": month,
        "totals": {"outward": _clean(totals),
                   "nil_exempt": _clean({"taxable": sum(a["taxable"] for a in nil.values()),
                                         **{h: 0.0 for h in HEADS}}),
                   "tax": _r(totals["igst"] + totals["cgst"] + totals["sgst"] + totals["cess"])},
        "counts": {"documents": counts["documents"], "b2b": sum(len(v) for v in b2b.values()),
                   "b2cl": len(b2cl), "b2cs_rows": len(tables["b2cs"]),
                   "credit_debit_notes": sum(len(v) for v in cdnr.values()) + len(cdnur)},
        "tables": tables,
        "issues": issues,
        "ready_to_file": not any(i["severity"] == "fix" for i in issues),
    }


def _into_b2cs(acc: Dict[tuple, dict], pos: str, inter: bool, lines: List[dict], sign: float) -> None:
    for ln in lines:
        a = acc.setdefault((pos, inter, ln["rate"]), _blank())
        _acc(a, sign, ln)
