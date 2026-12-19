"""Filing deliverables: GSTR-9 / GSTR-9C JSON (with validation) and the audit working-paper workbook."""
from __future__ import annotations

import io
from datetime import datetime
from typing import Any, Dict, List, Optional

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from .engine import TAX
from .parsers import gstin_ok
from .tables import COL_LABELS, Form

NAVY, TEAL, GREY = "1F3A5F", "0E9F8A", "F1F5F9"


def _fp(fy: str) -> str:
    return f"03{int(str(fy)[:4]) + 1}"


def _t(F: Form, rid: str, cols=("txval", "iamt", "camt", "samt", "csamt")) -> Dict[str, float]:
    return {c: round(F.f(rid, c), 2) for c in cols}


def _tx(F: Form, rid: str) -> Dict[str, float]:
    return {"txval": round(F.f(rid, "txval"), 2)}


def _it(F: Form, rid: str) -> Dict[str, float]:
    return {c: round(F.f(rid, c), 2) for c in TAX}


def gstr9_json(F: Form, gstin: str, fy: str, hsn: Dict[str, list]) -> Dict[str, Any]:
    """GSTR-9 payload in the GSTN offline-tool layout (amounts in rupees, 2 decimals)."""
    typ = lambda prefix, types: [{"itc_typ": t, **_it(F, f"{prefix}-{t}")} for t in types]  # noqa: E731
    pay = {}
    for key in TAX:
        fin = (F.rows.get(f"9-{key}") or {}).get("final") or {}
        entry = {"txpyble": fin.get("payable", 0), "txpaid_cash": fin.get("cash", 0)}
        if key == "csamt":
            entry["tax_paid_itc_csamt"] = fin.get("itc_cess", 0)
        else:
            entry.update({"tax_paid_itc_iamt": fin.get("itc_igst", 0)})
            if key in ("iamt", "camt"):
                entry["tax_paid_itc_camt"] = fin.get("itc_cgst", 0)
            if key in ("iamt", "samt"):
                entry["tax_paid_itc_samt"] = fin.get("itc_sgst", 0)
        pay[key] = entry
    for key, rid in (("intr", "9-interest"), ("fee", "9-latefee"), ("pen", "9-penalty"), ("other", "9-other")):
        fin = (F.rows.get(rid) or {}).get("final") or {}
        pay[key] = {"txpyble": fin.get("payable", 0), "txpaid_cash": fin.get("cash", 0)}
    hsn_items = lambda rows: [{"hsn_sc": r["hsn"], "uqc": r["uqc"] or "NA", "desc": (r.get("desc") or "")[:30], "isconcesstional": "N",  # noqa: E731
                               "qty": round(r["qty"], 2), "txval": round(r["txval"], 2), "rt": r["rate"] or 0,
                               "iamt": round(r["iamt"], 2), "camt": round(r["camt"], 2), "samt": round(r["samt"], 2),
                               "csamt": round(r["csamt"], 2)} for r in rows if r.get("hsn")]
    return {
        "gstin": gstin, "fp": _fp(fy),
        "table4": {"b2c": _t(F, "4A"), "b2b": _t(F, "4B"), "exp": _t(F, "4C"), "sez": _t(F, "4D"), "deemed": _t(F, "4E"),
                   "at": _t(F, "4F"), "rchrg": _t(F, "4G"), "ecom_sup": _t(F, "4G1"), "sub_totalAG": _t(F, "4H"),
                   "cr_nt": _t(F, "4I"), "dr_nt": _t(F, "4J"), "amd_pos": _t(F, "4K"), "amd_neg": _t(F, "4L"),
                   "sub_totalIL": _t(F, "4M"), "sup_adv": _t(F, "4N")},
        "table5": {"zero_rtd": _tx(F, "5A"), "sez": _tx(F, "5B"), "rchrg": _tx(F, "5C"), "ecom_14": _tx(F, "5C1"),
                   "exmt": _tx(F, "5D"), "nil": _tx(F, "5E"), "non_gst": _tx(F, "5F"), "sub_totalAF": _tx(F, "5G"),
                   "cr_nt": _tx(F, "5H"), "dr_nt": _tx(F, "5I"), "amd_pos": _tx(F, "5J"), "amd_neg": _tx(F, "5K"),
                   "sub_totalHK": _tx(F, "5L"), "tover_tax_np": _tx(F, "5M"), "total_tover": _tx(F, "5N")},
        "table6": {"itc_3b": _it(F, "6A"), "itc_3b_prev_fy": _it(F, "6A1"), "itc_3b_curr_fy": _it(F, "6A2"),
                   "supp_non_rchrg": typ("6B", ("ip", "cg", "is")), "supp_rchrg_unreg": typ("6C", ("ip", "cg", "is")),
                   "supp_rchrg_reg": typ("6D", ("ip", "cg", "is")), "iog": typ("6E", ("ip", "cg")), "ios": _it(F, "6F"),
                   "isd": _it(F, "6G"), "itc_clmd": _it(F, "6H"), "sub_totalBH": _it(F, "6I"), "difference": _it(F, "6J"),
                   "tran1": _it(F, "6K"), "tran2": _it(F, "6L"), "other": _it(F, "6M"), "sub_totalKM": _it(F, "6N"),
                   "total_itc_availed": _it(F, "6O")},
        "table7": {"rule37": _it(F, "7A"), "rule37a": _it(F, "7A1"), "rule38": _it(F, "7A2"), "rule39": _it(F, "7B"), "rule42": _it(F, "7C"),
                   "rule43": _it(F, "7D"), "sec17": _it(F, "7E"), "revsl_tran1": _it(F, "7F"), "revsl_tran2": _it(F, "7G"),
                   "other": [{"desc": "Other reversals", **_it(F, "7H")}], "tot_itc_revd": _it(F, "7I"), "net_itc_aval": _it(F, "7J")},
        "table8": {"itc_2a": _it(F, "8A"), "itc_tot": _it(F, "8B"), "itc_inwd_supp": _it(F, "8C"), "differenceABC": _it(F, "8D"),
                   "itc_nt_availd": _it(F, "8E"), "itc_nt_eleg": _it(F, "8F"), "iog_taxpaid": _it(F, "8G"), "iog_itc_availd": _it(F, "8H"),
                   "differenceGH": _it(F, "8I"), "iog_itc_ntavaild": _it(F, "8J"), "tot_itc_lapsed": _it(F, "8K")},
        "table9": pay,
        "table10": _t(F, "10"), "table11": _t(F, "11"), "table12": _it(F, "12"), "table13": _it(F, "13"),
        "table14": {k: {"txpyble": round(F.f(f"14-{k}", "payable"), 2), "txpaid": round(F.f(f"14-{k}", "paid"), 2)} for k in TAX}
                   | {"intr": {"txpyble": round(F.f("14-interest", "payable"), 2), "txpaid": round(F.f("14-interest", "paid"), 2)}},
        "table15": {"rfd_clmd": _it(F, "15A"), "rfd_sanc": _it(F, "15B"), "rfd_rejt": _it(F, "15C"), "rfd_pend": _it(F, "15D"),
                    "tax_dmnd": _it(F, "15E"), "tax_paid": _it(F, "15F"), "dmnd_pend": _it(F, "15G")},
        "table16": {"comp_supp": _t(F, "16A"), "deemed_supp": _t(F, "16B"), "not_returned": _t(F, "16C")},
        "table17": {"items": hsn_items(hsn.get("17") or [])},
        "table18": {"items": hsn_items(hsn.get("18") or [])},
    }


def gstr9c_json(F: Form, gstin: str, fy: str, reasons: Dict[str, List[dict]]) -> Dict[str, Any]:
    a = lambda rid: round(F.f(rid, "amount"), 2)  # noqa: E731
    letters = "ABCDEFGHIJKLMNOPQR"
    rate_rows = [r for r in F.order if r.startswith("9-") and r[2:3].isdigit()]
    return {
        "gstin": gstin, "fp": _fp(fy), "form": "GSTR-9C (self-certified)",
        "table5": {l.lower(): a(f"5{l}") for l in letters},
        "table6": [{"reason": x["text"], "amount": x.get("amount", 0)} for x in reasons.get("6", [])],
        "table7": {l.lower(): a(f"7{l}") for l in "ABCDEFG"},
        "table8": [{"reason": x["text"], "amount": x.get("amount", 0)} for x in reasons.get("8", [])],
        "table9": {"rates": [{"rate": F.rows[r]["label"], **_t(F, r)} for r in rate_rows],
                   "interest": _t(F, "9-interest"), "late_fee": _t(F, "9-latefee"), "penalty": _t(F, "9-penalty"),
                   "others": _t(F, "9-other"), "total_payable": _t(F, "9P"), "total_paid": _t(F, "9Q"), "unreconciled": _t(F, "9R")},
        "table10": [{"reason": x["text"], "amount": x.get("amount", 0)} for x in reasons.get("10", [])],
        "table11": _t(F, "11"),
        "table12": {l.lower(): a(f"12{l}") for l in "ABCDEF"},
        "table13": [{"reason": x["text"], "amount": x.get("amount", 0)} for x in reasons.get("13", [])],
        "table14": {r: {c: round(F.f(r, c), 2) for c in ("value", "itc", "eligible")} for r in F.order if r.startswith("14") and r not in ("14S", "14T")}
                   | {"14S": a("14S"), "14T": a("14T")},
        "table15": [{"reason": x["text"], "amount": x.get("amount", 0)} for x in reasons.get("15", [])],
    }


NEG_OK = {"4M", "5L", "6J", "8D", "8I", "5R", "7G", "12F", "14T", "9R", "5M", "5N", "5O", "14-1011"}


def validate(g9: Form, g9c: Optional[Form], gstin: str, hsn: Dict[str, list], required_digits: int, needs_9c: bool,
             reasons: Dict[str, list]) -> Dict[str, List[dict]]:
    errors, warnings = [], []
    if not gstin_ok(gstin):
        errors.append({"where": "GSTIN", "msg": f"'{gstin}' is not a valid GSTIN."})
    # GSTR-9C is checked cell by cell once it has its starting point (turnover per the financial statements);
    # before that its later tables are differences against nothing, and the missing input is reported instead.
    fs_in = g9c is not None and bool(g9c.f("5A", "amount") or g9c.f("5P", "amount"))
    for form in (g9, g9c if fs_in else None):
        if form is None:
            continue
        for rid, row in form.rows.items():
            if row.get("info"):
                continue
            for c, v in (row.get("final") or {}).items():
                if v < 0 and rid not in NEG_OK and not rid.startswith("9-"):
                    errors.append({"where": f"{form.name.upper()} {rid}", "msg": f"{COL_LABELS.get(c, c)} is negative ({v:,.2f}); the portal rejects negative values here."})
                if abs(v) >= 1e14:
                    errors.append({"where": f"{form.name.upper()} {rid}", "msg": "Value exceeds 15 digits."})
    for c in TAX:
        if abs(g9.f("6J", c)) > 1:
            warnings.append({"where": "GSTR-9 6J", "msg": f"6B to 6H do not add up to GSTR-3B ITC ({COL_LABELS[c]} difference {g9.f('6J', c):,.2f})."})
        fin = (g9.rows.get(f"9-{c}") or {}).get("final") or {}
        paid = sum(float(fin.get(k) or 0) for k in ("cash", "itc_igst", "itc_cgst", "itc_sgst", "itc_cess"))
        if float(fin.get("payable") or 0) - paid > 1:
            warnings.append({"where": "GSTR-9 Table 9", "msg": f"{COL_LABELS[c]} payable exceeds paid by {float(fin.get('payable') or 0) - paid:,.2f} — pay through DRC-03 / Table 9 before filing."})
    if g9.f("8D", "iamt") + g9.f("8D", "camt") + g9.f("8D", "samt") < -1:
        warnings.append({"where": "GSTR-9 8D", "msg": "Negative 8D: ITC availed exceeds GSTR-2B."})
    for row in hsn.get("17") or []:
        code = str(row.get("hsn") or "")
        if not code or len(code) < required_digits:
            warnings.append({"where": "GSTR-9 Table 17", "msg": f"HSN '{code or 'blank'}' — {required_digits} digits required."})
            break
    if needs_9c and g9c is not None and not g9c.f("5A", "amount") and not g9c.f("5P", "amount"):
        errors.append({"where": "GSTR-9C Table 5", "msg": "GSTR-9C starts from the turnover in the audited financial statements — "
                                                          "upload the financial statements (PDF) or trial balance, then the sales / purchase registers."})
    elif needs_9c and g9c is not None:
        for table, rid in (("6", "5R"), ("8", "7G"), ("10", "9R"), ("13", "12F"), ("15", "14T")):
            diff = sum(g9c.f(rid, c) for c in TAX) if rid == "9R" else g9c.f(rid, "amount")
            given = reasons.get(table) or []
            total = sum(float(x.get("amount") or 0) for x in given)
            if abs(diff) >= 1 and not given and table in ("6", "8", "13"):
                errors.append({"where": f"GSTR-9C Table {table}", "msg": f"Un-reconciled amount in {rid} ({diff:,.2f}) has no reasons."})
            elif given and abs(total - diff) >= 1:
                errors.append({"where": f"GSTR-9C Table {table}",
                               "msg": f"Reasons add up to {total:,.2f} but the un-reconciled amount in {rid} is {diff:,.2f} "
                                      f"(gap {total - diff:,.2f}). The figures changed after the reasons were written: "
                                      "redraft them (Auto-Bridge) or correct the amounts."})
        if not g9c.f("5A", "amount"):
            warnings.append({"where": "GSTR-9C 5A", "msg": "Turnover as per audited financial statements is blank."})
    return {"errors": errors, "warnings": warnings}


def source_warnings(ds: dict, hsn: Dict[str, list], g9: Form) -> List[dict]:
    """Warnings about what the uploaded files can and cannot fill (PDF returns carry table totals only)."""
    out: List[dict] = []
    pdf_months = ds.get("g1_summary_periods") or []
    if pdf_months and not (hsn.get("17") or []):
        out.append({"where": "GSTR-9 Table 17", "msg": "GSTR-1 came as PDF, which has only the HSN total — upload the GSTR-1 JSON "
                                                       "or the sales register (with HSN) to fill the HSN-wise summary."})
    if pdf_months:
        out.append({"where": "Outward recon", "msg": f"GSTR-1 for {len(pdf_months)} month(s) came as PDF: books are compared "
                                                     "with it month by month (not invoice by invoice). Upload the JSON for invoice-level matching."})
    if g9.f("5M", "txval") < 0:
        out.append({"where": "GSTR-9 5M", "msg": "Credit notes on nil-rated / exempt / non-GST supplies exceed those supplies for the year "
                                                 f"({g9.f('5M', 'txval'):,.2f}). Check GSTR-1 Table 8 — the portal may not accept a negative 5M."})
    out.extend(unit_mismatch_warnings(ds, g9))
    return out


def unit_mismatch_warnings(ds: dict, g9: Form) -> List[dict]:
    """Ask for confirmation when the books' turnover is almost exactly 100 / 1,000 / 1 lakh / 1 crore times smaller (or larger)
    than the turnover on the returns, which is what unscaled "in hundreds / thousands / lakhs" statements look like."""
    from .parsers import tb_sales
    from .tables import fs_revenue
    out: List[dict] = []
    # the trial balance and the audited statements describe the same books: they must agree
    try:
        fs_rev, tb_rev = float(ds["fs"].get("revenue_from_operations") or 0), tb_sales(ds.get("tb") or [])
    except Exception:
        fs_rev, tb_rev = 0.0, None
    if fs_rev > 0 and tb_rev and tb_rev > 0 and abs(fs_rev - tb_rev) > max(1000.0, fs_rev * 0.005):
        ratio = tb_rev / fs_rev
        factor = next(((f, n) for f, n in ((1e2, "hundreds"), (1e3, "thousands"), (1e5, "lakhs"), (1e7, "crores"))
                       for r in (ratio, 1 / ratio) if abs(r - f) / f <= 0.02), None)
        if factor:
            out.append({"where": "Trial balance vs audited statements",
                        "msg": f"Sales in the trial balance (₹{tb_rev:,.2f}) and revenue in the audited statements (₹{fs_rev:,.2f}) differ by "
                               f"exactly {int(factor[0]):,} times. One of the two files is probably in {factor[1]}. Choose the unit "
                               f"printed on that file (\"Amounts are in\") and upload it again."})
        else:
            out.append({"where": "Trial balance vs audited statements",
                        "msg": f"Sales in the trial balance (₹{tb_rev:,.2f}) and revenue in the audited statements (₹{fs_rev:,.2f}) do not agree "
                               f"(difference ₹{abs(tb_rev - fs_rev):,.2f}). Check that both files are for the same company and year."})
    try:
        books, filed = fs_revenue(ds), g9.f("5N", "txval")
    except Exception:
        return out
    if not books or not filed or books <= 0 or filed <= 0:
        return out
    ratio = filed / books
    for factor, name in ((1e2, "hundreds"), (1e3, "thousands"), (1e5, "lakhs"), (1e7, "crores")):
        for r, direction in ((ratio, "smaller"), (1 / ratio, "larger")):
            if abs(r - factor) / factor <= 0.35:
                out.append({"where": "Books vs returns",
                            "msg": f"Turnover in the books ({books:,.2f}) is about {int(factor):,} times {direction} than the turnover in the returns "
                                   f"({filed:,.2f}). The statements may be printed in {name}. Please confirm the unit — check the heading "
                                   f"on the audit report ('In ₹ {name.capitalize()}') and upload the file again so it is read in rupees."})
                return out
    return out


# ── Excel working papers ─────────────────────────────────────────────────────

_thin = Side(style="thin", color="CBD5E1")
_box = Border(left=_thin, right=_thin, top=_thin, bottom=_thin)


def _head(ws, row: int, values: List[Any], fill: str = NAVY):
    for i, v in enumerate(values, start=1):
        c = ws.cell(row=row, column=i, value=v)
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor=fill)
        c.alignment = Alignment(vertical="center", wrap_text=True)
        c.border = _box


def _title(ws, text: str, sub: str = ""):
    ws["A1"] = text
    ws["A1"].font = Font(bold=True, size=14, color=NAVY)
    if sub:
        ws["A2"] = sub
        ws["A2"].font = Font(italic=True, color="64748B")


def _widths(ws, widths: List[int]):
    for i, w in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(i)].width = w


def _form_sheet(wb: Workbook, F: Form, title: str, sub: str):
    ws = wb.create_sheet(title)
    _title(ws, title, sub)
    r = 4
    loc: Dict[tuple, str] = {}  # (row id, col) -> cell of the FINAL value
    tables = []
    for rid in F.order:
        t = F.rows[rid]["table"]
        if t not in tables:
            tables.append(t)
    for t in tables:
        rows = [F.rows[x] for x in F.order if F.rows[x]["table"] == t]
        cols = rows[0]["cols"]
        if any(rw["cols"] != cols for rw in rows):
            cols = sorted({c for rw in rows for c in rw["cols"]}, key=lambda c: list(COL_LABELS).index(c))
        ws.cell(row=r, column=1, value=f"Table {t}").font = Font(bold=True, size=12, color=TEAL)
        r += 1
        header = ["Row", "Particulars"]
        for c in cols:
            header += [f"{COL_LABELS[c]} — Portal", f"{COL_LABELS[c]} — Books", f"{COL_LABELS[c]} — Final"]
        header += ["Source / note"]
        _head(ws, r, header)
        r += 1
        for row in rows:
            ws.cell(row=r, column=1, value=row["id"]).border = _box
            lab = ws.cell(row=r, column=2, value=row["label"] + (" (override)" if row["overridden"] else ""))
            lab.border = _box
            if row["computed"]:
                lab.font = Font(bold=True)
            for j, c in enumerate(cols):
                base = 3 + j * 3
                if c not in row["cols"]:
                    continue
                for k, side in enumerate(("portal", "books")):
                    val = (row.get(side) or {}).get(c) if row.get(side) is not None else None
                    cell = ws.cell(row=r, column=base + k, value=val)
                    cell.number_format = "#,##0.00"
                    cell.border = _box
                fcell = ws.cell(row=r, column=base + 2)
                refs = row.get("refs")
                if row["computed"] and refs and all((x, c) in loc for x in refs["plus"] + refs["minus"]):
                    terms = [f"+{loc[(x, c)]}" for x in refs["plus"]] + [f"-{loc[(x, c)]}" for x in refs["minus"]]
                    fcell.value = "=" + "".join(terms).lstrip("+")
                else:
                    fcell.value = row["final"].get(c, 0)
                fcell.number_format = "#,##0.00"
                fcell.border = _box
                fcell.fill = PatternFill("solid", fgColor="FEF3C7" if row["overridden"] else ("E0F2FE" if row["computed"] else "FFFFFF"))
                if row["computed"]:
                    fcell.font = Font(bold=True)
                loc[(row["id"], c)] = f"{get_column_letter(base + 2)}{r}"
            ws.cell(row=r, column=3 + len(cols) * 3, value=row.get("note") or "").alignment = Alignment(wrap_text=True)
            r += 1
        r += 1
    _widths(ws, [8, 58] + [15] * 30)
    ws.freeze_panes = "C4"
    return ws


def working_papers(meta: Dict[str, Any], g9: Form, g9c: Optional[Form], rec_out: dict, rec_in: dict, cls: dict, r37: dict,
                   r4243: dict, hsn: Dict[str, list], hsn_val: dict, risk: dict, reasons: Dict[str, list], audit: List[dict],
                   validation: Dict[str, list]) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "Summary"
    _title(ws, f"GSTR-9 / GSTR-9C working papers — {meta.get('legal_name', '')}",
           f"GSTIN {meta.get('gstin')} · FY {meta.get('fy')} · prepared {datetime.now().strftime('%d-%b-%Y %H:%M')}")
    rows = [("Aggregate turnover", meta.get("aggregate_turnover", 0)),
            ("GSTR-9 5N Total turnover", g9.f("5N", "txval")),
            ("GSTR-9 4N Tax payable (IGST+CGST+SGST+Cess)", sum(g9.f("4N", k) for k in TAX)),
            ("GSTR-9 6O Total ITC availed", sum(g9.f("6O", k) for k in TAX)),
            ("GSTR-9 7I ITC reversed", sum(g9.f("7I", k) for k in TAX)),
            ("GSTR-9 7J Net ITC", sum(g9.f("7J", k) for k in TAX)),
            ("GSTR-9 8D ITC difference vs GSTR-2B", sum(g9.f("8D", k) for k in TAX))]
    if g9c is not None:
        rows += [("GSTR-9C 5R Un-reconciled turnover", g9c.f("5R", "amount")),
                 ("GSTR-9C 7G Un-reconciled taxable turnover", g9c.f("7G", "amount")),
                 ("GSTR-9C 12F Un-reconciled ITC", g9c.f("12F", "amount"))]
    _head(ws, 4, ["Key figure", "Amount (Rs.)"])
    for i, (k, v) in enumerate(rows, start=5):
        ws.cell(row=i, column=1, value=k)
        ws.cell(row=i, column=2, value=round(v, 2)).number_format = "#,##0.00"
    r = 6 + len(rows)
    ws.cell(row=r, column=1, value=f"Risk score: {risk['score']}/100 ({risk['level']})").font = Font(bold=True, size=12,
                                                                                                        color={"High": "B91C1C", "Medium": "B45309"}.get(risk["level"], "047857"))
    r += 1
    _head(ws, r, ["Severity", "Check", "Amount", "Detail", "Resolution", "Tables"])
    for c in risk["checks"]:
        r += 1
        for j, v in enumerate([c["severity"], c["title"], c["amount"], c["detail"], c["resolution"], ", ".join(c["tables"])], start=1):
            cell = ws.cell(row=r, column=j, value=v)
            cell.alignment = Alignment(wrap_text=True, vertical="top")
            if j == 3:
                cell.number_format = "#,##0.00"
    r += 2
    _head(ws, r, ["Validation", "Where", "Message"])
    for kind in ("errors", "warnings"):
        for item in validation.get(kind, []):
            r += 1
            ws.cell(row=r, column=1, value=kind[:-1].title())
            ws.cell(row=r, column=2, value=item["where"])
            ws.cell(row=r, column=3, value=item["msg"]).alignment = Alignment(wrap_text=True)
    _widths(ws, [44, 30, 16, 60, 60, 14])

    _form_sheet(wb, g9, "GSTR-9", "Portal = GSTR-1/3B/2B · Books = registers · Final = figure to file (yellow = reviewer override, blue = formula).")
    if g9c is not None:
        ws9c = _form_sheet(wb, g9c, "GSTR-9C", "Self-certified reconciliation statement.")
        r = ws9c.max_row + 2
        ws9c.cell(row=r, column=1, value="Reasons for un-reconciled differences").font = Font(bold=True, size=12, color=TEAL)
        for table in ("6", "8", "10", "13", "15"):
            for item in reasons.get(table, []):
                r += 1
                ws9c.cell(row=r, column=1, value=f"Table {table}")
                ws9c.cell(row=r, column=2, value=item["text"]).alignment = Alignment(wrap_text=True)
                ws9c.cell(row=r, column=3, value=item.get("amount", 0)).number_format = "#,##0.00"
                ws9c.cell(row=r, column=4, value=item.get("source", ""))

    def recon_sheet(title: str, data: dict, portal_label: str):
        s = wb.create_sheet(title)
        _title(s, title, f"Match rate {data['counts']['match_rate']}% · paired {data['counts']['auto_paired']}%")
        _head(s, 4, ["Status", "Match", "GSTIN", "Party", "Doc", "Invoice no", "Date", "Books taxable", "Books tax",
                     f"{portal_label} taxable", f"{portal_label} tax", "Diff taxable", "Diff tax", "Flag"])
        for i, row in enumerate(data["rows"], start=5):
            b, p = row.get("books") or {}, row.get("portal") or {}
            vals = [row["status"], row.get("how"), row.get("gstin"), row.get("name"), row.get("doc"), row.get("inv_no"), row.get("date"),
                    b.get("txval"), sum(float(b.get(k) or 0) for k in TAX) if b else None,
                    p.get("txval"), sum(float(p.get(k) or 0) for k in TAX) if p else None,
                    row["diff"]["txval"], sum(row["diff"][k] for k in TAX),
                    "Next-year return" if row.get("spillover") or row.get("next_fy_2b") else ""]
            for j, v in enumerate(vals, start=1):
                c = s.cell(row=i, column=j, value=v)
                if j >= 8 and j <= 13:
                    c.number_format = "#,##0.00"
        s.freeze_panes = "A5"
        _widths(s, [12, 14, 18, 30, 6, 18, 12, 14, 14, 14, 14, 13, 13, 16])

    recon_sheet("Outward recon", rec_out, "GSTR-1")
    recon_sheet("Inward recon", rec_in, "GSTR-2B")

    s = wb.create_sheet("Monthly matrix")
    _title(s, "Month-wise 4-way matrix", "Outward: books vs GSTR-1 vs GSTR-3B · Inward: books vs GSTR-2B vs GSTR-3B")
    _head(s, 4, ["Period", "Books sales tax", "GSTR-1 tax", "GSTR-3B 3.1 tax", "GSTR-1 − 3B", "Books ITC", "GSTR-2B ITC", "GSTR-3B 4A ITC", "3B − 2B"])
    for i, (mo, mi) in enumerate(zip(rec_out["months"], rec_in["months"]), start=5):
        t = lambda d: sum(float(d.get(k) or 0) for k in TAX)  # noqa: E731
        for j, v in enumerate([f"{mo['period'][:2]}/{mo['period'][2:]}", t(mo["books"]), t(mo["gstr1"]), t(mo["gstr3b"]),
                               f"=C{i}-D{i}", t(mi["books"]), t(mi["gstr2b"]), t(mi["gstr3b_itc"]), f"=H{i}-G{i}"], start=1):
            c = s.cell(row=i, column=j, value=v)
            if j > 1:
                c.number_format = "#,##0.00"
    _widths(s, [10] + [16] * 8)

    s = wb.create_sheet("ITC classification")
    _title(s, "Table 6 — ITC classification (inputs / capital goods / input services)")
    _head(s, 4, ["Line", "Supplier", "Invoice", "Date", "Ledger", "Description", "HSN/SAC", "ITC", "Type", "Reason", "Confidence"])
    names = {"ip": "Inputs", "cg": "Capital goods", "is": "Input services"}
    for i, l in enumerate(cls["lines"], start=5):
        for j, v in enumerate([l["id"], l.get("name"), l.get("inv_no"), l.get("date"), l.get("ledger"), l.get("desc"), l.get("hsn"),
                               l["tax"], names[l["itc_type"]], l["reason"], l["confidence"]], start=1):
            s.cell(row=i, column=j, value=v)
    _widths(s, [8, 28, 16, 12, 22, 30, 10, 14, 16, 34, 10])

    s = wb.create_sheet("Exceptions")
    _title(s, "Section 17(5) · Rule 37 · Rule 42/43 exception schedules")
    r = 4
    _head(s, r, ["Section", "Reason", "Supplier", "Invoice", "Date", "Ledger / description", "IGST", "CGST", "SGST", "Cess", "ITC claimed?"])
    for b in cls["blocked"]:
        r += 1
        for j, v in enumerate([b["section"], b["reason"], b.get("name"), b.get("inv_no"), b.get("date"),
                               f"{b.get('ledger') or ''} {b.get('desc') or ''}".strip(), b["iamt"], b["camt"], b["samt"], b["csamt"],
                               "Yes" if b.get("itc_claimed", True) else "No"], start=1):
            s.cell(row=r, column=j, value=v)
    r += 2
    _head(s, r, ["Rule 37", "Supplier", "Invoice", "Invoice date", "Payment date", "Days", "Outstanding", "IGST", "CGST", "SGST", "Cess"])
    for x in r37["rows"]:
        r += 1
        for j, v in enumerate(["Unpaid > 180 days", x.get("name"), x.get("inv_no"), x["date"], x["payment_date"], x["days"], x["outstanding"],
                               x["iamt"], x["camt"], x["samt"], x["csamt"]], start=1):
            s.cell(row=r, column=j, value=v)
    r += 2
    s.cell(row=r, column=1, value="Rule 42/43 estimate").font = Font(bold=True)
    for k, v in (("Exempt + nil + non-GST turnover", r4243["exempt_turnover"]), ("Total turnover", r4243["total_turnover"]),
                 ("Ratio", r4243["ratio"]), ("Rule 42 (IGST/CGST/SGST/Cess)", ", ".join(f"{r4243['rule42'][t]:,.2f}" for t in TAX)),
                 ("Rule 43 (IGST/CGST/SGST/Cess)", ", ".join(f"{r4243['rule43'][t]:,.2f}" for t in TAX)), ("Note", r4243["note"])):
        r += 1
        s.cell(row=r, column=1, value=k)
        s.cell(row=r, column=2, value=v)
    _widths(s, [22, 40, 26, 16, 12, 34, 13, 13, 13, 11, 10])

    s = wb.create_sheet("HSN 17-18")
    _title(s, "Tables 17 and 18 — HSN summary", f"{hsn_val['required_digits']}-digit codes required at this turnover")
    r = 4
    for t, rows_ in (("17 (outward)", hsn.get("17") or []), ("18 (inward)", hsn.get("18") or [])):
        s.cell(row=r, column=1, value=f"Table {t}").font = Font(bold=True, color=TEAL)
        r += 1
        _head(s, r, ["HSN/SAC", "Description", "UQC", "Qty", "Rate", "Taxable", "IGST", "CGST", "SGST", "Cess"])
        for x in rows_:
            r += 1
            for j, v in enumerate([x["hsn"], x.get("desc"), x["uqc"], x["qty"], x["rate"], x["txval"], x["iamt"], x["camt"], x["samt"], x["csamt"]], start=1):
                s.cell(row=r, column=j, value=v)
        r += 2
    s.cell(row=r, column=1, value="Validation").font = Font(bold=True, color=TEAL)
    for x in hsn_val["issues"]:
        r += 1
        s.cell(row=r, column=1, value=x["hsn"])
        s.cell(row=r, column=2, value="; ".join(x["problems"]))
    _widths(s, [12, 36, 8, 10, 8, 16, 14, 14, 14, 12])

    s = wb.create_sheet("Audit trail")
    _title(s, "Audit trail — automated decisions and manual overrides")
    _head(s, 4, ["When", "Who", "Action", "Form", "Row", "Column", "Old", "New", "Reason / detail"])
    for i, a in enumerate(audit, start=5):
        for j, v in enumerate([a.get("at"), a.get("user_name") or a.get("user_id"), a.get("action"), a.get("form"), a.get("row"),
                               a.get("col"), a.get("old"), a.get("new"), a.get("reason") or a.get("detail")], start=1):
            s.cell(row=i, column=j, value=v if not isinstance(v, (dict, list)) else str(v))
    _widths(s, [20, 20, 18, 8, 10, 12, 14, 14, 60])

    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()
