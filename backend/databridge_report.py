"""
databridge_report.py - the Excel report of what Databridge read, errors included.

Every invoice is in it, whether or not it is ready to export. A figure or name that could not be read, or that does not
agree, has a yellow cell, and the last column says in words what to check. No database and no web server here.
"""
from __future__ import annotations

import re
from datetime import datetime
from io import BytesIO
from typing import Any, Dict, List, Optional, Set, Tuple

from backend.databridge_tally import _f, flat_lines, iso_date, r2

YELLOW = "FFFF00"

# which column a warning belongs to, by the field the reader names or by the code of the check
FIELD_COLUMN = {
    "supplier_name": "party", "buyer_name": "party", "party_name": "party", "supplier_gstin": "gstin", "buyer_gstin": "gstin",
    "invoice_no": "invoice_no", "invoice_date": "date", "grand_total": "total", "taxable_amount": "taxable", "cgst_amount": "cgst",
    "place_of_supply": "pos", "sgst_amount": "sgst", "igst_amount": "igst", "cess_amount": "cess", "total_gst": "gst", "items": "items",
}
CODE_COLUMN = {
    "date_missing": "date", "date_outside_fy": "date", "party_missing": "party", "number_missing": "invoice_no", "duplicate": "invoice_no",
    "totals_mismatch": "total", "not_balanced": "total", "no_items": "items", "item_qty": "items", "item_name_missing": "items",
    "low_confidence": "file", "unreadable": "file", "read_failed": "file", "wrong_kind": "party",
}
# the check says again what the reader already said
SAID_BY = {"date_missing": "missing_date", "number_missing": "missing_invoice_no", "party_missing": "missing_supplier"}
NOISE = {"ledger_missing", "zero_line", "no_entries"}          # what follows from a name or an amount that is missing
STATUS = {"ready": "Ready", "exported": "Exported", "needs_review": "Needs a check"}


def problems_of(doc: Dict[str, Any]) -> Tuple[Set[str], List[str]]:
    """The columns to mark and the reasons in words."""
    marked: Set[str] = set()
    said: List[str] = []
    codes = {w.get("code") for w in doc.get("warnings") or []}
    for w in [*(doc.get("warnings") or []), *(doc.get("checks") or [])]:
        if w.get("severity") not in ("error", "warn") or SAID_BY.get(w.get("code") or "") in codes or w.get("code") in NOISE:
            continue
        col = CODE_COLUMN.get(w.get("code") or "") or FIELD_COLUMN.get(w.get("field") or "") or "why"
        marked.update(("cgst", "sgst", "igst") if col == "gst" else (col,))
        if w.get("code") == "pos_gst_mismatch":                       # the place and the tax charged: one of them is wrong
            marked.update(k for k in ("cgst", "sgst", "igst") if r2(doc.get(k)) > 0)
        if w.get("code") == "totals_mismatch":
            marked.update(("taxable", "total"))
        text = re.sub(r"^[^:]{0,160} / [^:]{0,60}: ", "", str(w.get("message") or "")).strip()
        text = text[:1].upper() + text[1:]
        if text and text not in said:
            said.append(text)
    for col, empty in (("party", not doc.get("party_name")), ("invoice_no", not doc.get("invoice_no")), ("date", not iso_date(doc.get("invoice_date"))),
                       ("total", r2(doc.get("total")) <= 0)):
        if empty:
            marked.add(col)
    if r2(doc.get("total")) <= 0 or ("file" in marked and r2(doc.get("taxable")) <= 0):
        marked.add("taxable")
    return marked, said


MONEY = "[>=10000000]##\\,##\\,##\\,##0.00;[>=100000]##\\,##\\,##0.00;#,##0.00"           # 21,53,423.89


def _sheet(ws, cols: List[Tuple[str, float]], rows: List[List[Any]], dates: Set[int], amounts: Set[int], yellow: Set[Tuple[int, int]] = frozenset(), at: int = 1) -> None:
    """A plain table from row `at`: headings, borders, Indian figures, yellow cells given as (row from 0, column from 0)."""
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter
    thin = Side(style="thin", color="D0D5DD")
    box, mark = Border(left=thin, right=thin, top=thin, bottom=thin), PatternFill("solid", fgColor=YELLOW)
    for c, (title, width) in enumerate(cols, 1):
        cell = ws.cell(row=at, column=c, value=title)
        cell.fill, cell.font, cell.border = PatternFill("solid", fgColor="0D3B66"), Font(bold=True, color="FFFFFF"), box
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        ws.column_dimensions[get_column_letter(c)].width = width
    for r, row in enumerate(rows):
        for c, v in enumerate(row):
            cell = ws.cell(row=at + 1 + r, column=c + 1, value=v)
            if isinstance(v, str):
                cell.data_type = "s"                   # a name that starts with "=" stays a name
            cell.border, cell.alignment = box, Alignment(vertical="top", wrap_text=isinstance(v, str) and len(v) > cols[c][1])
            if c in dates and v:
                cell.number_format = "DD-MMM-YYYY"
            if c in amounts:
                cell.number_format = MONEY
            if (r, c) in yellow:
                cell.fill = mark
    if rows:
        ws.auto_filter.ref = f"A{at}:{get_column_letter(len(cols))}{at + len(rows)}"
        ws.cell(row=at + len(rows) + 1, column=1, value="TOTAL").font = Font(bold=True)
        for c in amounts:
            col = get_column_letter(c + 1)
            cell = ws.cell(row=at + len(rows) + 1, column=c + 1, value=f"=SUBTOTAL(109,{col}{at + 1}:{col}{at + len(rows)})")
            cell.font, cell.number_format = Font(bold=True), MONEY
    ws.freeze_panes = ws.cell(row=at + 1, column=1)


def ledger_sheet(wb, vouchers: List[Dict[str, Any]], left_out: int = 0) -> None:
    """The entries as they would go to Tally or Finix: one row for each ledger, debit and credit."""
    from openpyxl.styles import Font
    ws = wb.create_sheet("Ledger entries")
    if left_out:
        ws["A1"] = f"{left_out} entr{'y is' if left_out == 1 else 'ies are'} not here yet: see the yellow cells on the first sheet."
        ws["A1"].font = Font(bold=True)
    rows = []
    for v in vouchers:
        for e in flat_lines(v):
            amt = r2(e["amount"])
            rows.append([iso_date(v["date"]) or "", v["vtype"], v.get("number") or "", e["ledger"], e.get("group") or "", -amt if amt < 0 else None, amt if amt > 0 else None,
                         ", ".join(b["ref"] or "On account" for b in e.get("bills") or []), v.get("narration") or ""])
    _sheet(ws, [("Date", 13), ("Voucher", 13), ("Number", 18), ("Ledger", 36), ("Under", 20), ("Debit", 15), ("Credit", 15), ("Bill", 22), ("Narration", 60)],
           rows, {0}, {5, 6}, at=3 if left_out else 1)


def build_bank_excel(lines: List[Dict[str, Any]], statement: Dict[str, Any], client: str, vouchers: List[Dict[str, Any]]) -> bytes:
    """A bank statement with the ledger of every line. Lines that still need one are yellow."""
    from openpyxl import Workbook
    from openpyxl.styles import Font
    wb = Workbook()
    ws = wb.active
    ws.title = "Bank lines"
    need = sum(1 for x in lines if not x.get("ledger"))
    ws["A1"] = f"{client} - {statement.get('bank_ledger') or 'Bank'} {statement.get('fy') or ''}"
    ws["A1"].data_type, ws["A1"].font = "s", Font(bold=True, size=14)
    ws["A2"] = f"{len(lines)} lines · {need} without a ledger (yellow) · made {datetime.now().strftime('%d-%b-%Y %H:%M')}"
    how = {"rule": "Your rule", "you": "You chose", "bill": "By its bill", "guess": "Guess: please check"}
    kind = lambda x: x.get("vtype") or ("Payment" if r2(x.get("debit")) > 0 else "Receipt")                 # noqa: E731
    rows, yellow = [], set()
    for i, x in enumerate(lines):
        splits = x.get("splits") or []
        rows.append([iso_date(x.get("date")) or "", x.get("narration") or "", x.get("reference") or "", r2(x.get("debit")) or None, r2(x.get("credit")) or None,
                     x.get("balance"), kind(x), " + ".join(f"{s['ledger']} {r2(s['amount']):,.2f}" for s in splits) or x.get("ledger") or "",
                     x.get("group") or "" if not splits else "Split", ", ".join(f"{b['ref']} {r2(b['amount']):,.2f}" for b in x.get("bills") or []),
                     how.get(x.get("how") or "", "Needs a ledger")])
        if not x.get("ledger"):
            yellow |= {(i, 7), (i, 10)}
        elif x.get("how") == "guess":
            yellow.add((i, 10))
    _sheet(ws, [("Date", 13), ("Narration", 60), ("Reference", 20), ("Withdrawal", 15), ("Deposit", 15), ("Balance", 15), ("Voucher", 11), ("Ledger", 36), ("Under", 20),
                ("Bills settled", 26), ("How chosen", 20)], rows, {0}, {3, 4}, yellow, at=4)
    for r in range(5, 5 + len(rows)):
        ws.cell(row=r, column=6).number_format = MONEY
    ledger_sheet(wb, vouchers, len(lines) - len(vouchers))
    out = BytesIO()
    wb.save(out)
    return out.getvalue()


def build_report(docs: List[Dict[str, Any]], client: str, fy: str, kind: str, gaps: Optional[List[Dict[str, Any]]] = None,
                 returns: bool = False, vouchers: Optional[List[Dict[str, Any]]] = None) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    head_fill, head_font = PatternFill("solid", fgColor="0D3B66"), Font(bold=True, color="FFFFFF")
    yellow = PatternFill("solid", fgColor=YELLOW)
    thin = Side(style="thin", color="D0D5DD")
    box = Border(left=thin, right=thin, top=thin, bottom=thin)
    money = "[>=10000000]##\\,##\\,##\\,##0.00;[>=100000]##\\,##\\,##0.00;#,##0.00"           # 21,53,423.89
    party = "Customer" if kind == "sales" else "Supplier"

    def put(ws, row: int, col: int, value: Any, fmt: str = "", mark: bool = False, wrap: bool = False) -> None:
        cell = ws.cell(row=row, column=col)
        cell.value = value
        if isinstance(value, str):
            cell.data_type = "s"                       # a name that starts with "=" stays a name
        cell.border = box
        cell.alignment = Alignment(vertical="top", wrap_text=wrap)
        if fmt:
            cell.number_format = fmt
        if mark:
            cell.fill = yellow

    def heading(ws, row: int, cols: List[Tuple[str, str, float]]) -> None:
        for c, (_k, title, width) in enumerate(cols, 1):
            cell = ws.cell(row=row, column=c, value=title)
            cell.fill, cell.font, cell.border = head_fill, head_font, box
            cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            ws.column_dimensions[get_column_letter(c)].width = width

    cols = [("n", "#", 5), ("status", "Status", 15), ("party", party, 34), ("gstin", "GSTIN", 18), ("invoice_no", "Invoice no.", 18),
            ("date", "Invoice date", 13), ("pos", "Place of supply", 16), ("taxable", "Taxable value", 15), ("cgst", "CGST", 12), ("sgst", "SGST", 12),
            ("igst", "IGST", 12), ("cess", "Cess", 10), ("round_off", "Round off", 10), ("total", "Invoice total", 15), ("items", "Items read", 9),
            ("file", "File", 30), ("why", "What to check", 70)]
    if returns:
        cols = [(k, {"invoice_no": "Note no.", "date": "Note date", "total": "Note total"}.get(k, t), w) for k, t, w in cols]
        cols.insert(6, ("orig", "Against invoice", 18))
    at = {k: i for i, (k, _t, _w) in enumerate(cols, 1)}
    found = [(d, *problems_of(d)) for d in docs]
    bad = sum(1 for _d, marked, _s in found if marked)

    ws = wb.active
    word = ("credit note" if kind == "sales" else "debit note") if returns else "invoice"
    ws.title = "Returns" if returns else "Invoices"
    ws["A1"] = f"{client} - {'Sales' if kind == 'sales' else 'Purchase'} {'returns (' + word + 's)' if returns else 'invoices'} {fy}"
    ws["A1"].data_type, ws["A1"].font = "s", Font(bold=True, size=14)
    ws["A2"] = f"{len(docs)} {word}{'' if len(docs) == 1 else 's'} · {bad} to check · made {datetime.now().strftime('%d-%b-%Y %H:%M')}"
    lost = sum(g["count"] for g in gaps or [])
    if lost:
        ws["A2"] = f"{ws['A2'].value} · {lost} invoice number{'' if lost == 1 else 's'} missing (see the sheet Missing numbers)"
    ws["A3"] = "Yellow = not read, or does not agree. Check it with the invoice. The last column says what to look at."
    ws["A3"].font = Font(bold=True)
    for c in range(1, len(cols) + 1):
        ws.cell(row=3, column=c).fill = yellow
    first = 5
    heading(ws, first, cols)
    for i, (d, marked, said) in enumerate(found, 1):
        r = first + i
        day = iso_date(d.get("invoice_date"))
        calc = r2(r2(d.get("total")) - sum(r2(d.get(k)) for k in ("taxable", "cgst", "sgst", "igst", "cess")))
        row = {"n": i, "status": STATUS.get(d.get("status") or "", "Needs a check"), "party": d.get("party_name") or "", "gstin": d.get("party_gstin") or "",
               "invoice_no": d.get("invoice_no") or "", "orig": d.get("original_no") or "", "date": day or "", "pos": d.get("place_of_supply") or "", "taxable": r2(d.get("taxable")),
               **{k: r2(d.get(k)) for k in ("cgst", "sgst", "igst", "cess")}, "round_off": calc if abs(calc) <= 1 else 0.0, "total": r2(d.get("total")),
               "items": len(d.get("items") or []), "file": d.get("file_name") or "", "why": " ".join(said)}
        for k, c in at.items():
            put(ws, r, c, row[k], "DD-MMM-YYYY" if k == "date" and day else money if k in ("taxable", "cgst", "sgst", "igst", "cess", "round_off", "total") else "",
                k in marked or (k in ("status", "why") and bool(marked)), wrap=k in ("party", "file", "why"))
    last = first + len(docs)
    if docs:
        ws.cell(row=last + 1, column=at["party"], value="TOTAL").font = Font(bold=True)
        for k in ("taxable", "cgst", "sgst", "igst", "cess", "round_off", "total"):
            col = get_column_letter(at[k])
            cell = ws.cell(row=last + 1, column=at[k], value=f"=SUBTOTAL(109,{col}{first + 1}:{col}{last})")
            cell.font, cell.number_format = Font(bold=True), money
        ws.auto_filter.ref = f"A{first}:{get_column_letter(len(cols))}{last}"
    ws.freeze_panes = ws.cell(row=first + 1, column=at["gstin"])
    ws.page_setup.orientation, ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = "landscape", 1, 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True

    wi = wb.create_sheet("Items")
    icols = [("party", party, 34), ("invoice_no", "Invoice no.", 18), ("date", "Invoice date", 13), ("name", "Item", 44), ("hsn", "HSN / SAC", 12),
             ("qty", "Qty", 10), ("unit", "Unit", 8), ("rate", "Rate", 13), ("amount", "Amount", 14), ("gst_rate", "GST %", 8)]
    heading(wi, 1, icols)
    r = 2
    for d, marked, _said in found:
        day = iso_date(d.get("invoice_date"))
        base = {"party": d.get("party_name") or "", "invoice_no": d.get("invoice_no") or "", "date": day or ""}
        lines = [{"name": it.get("name") or "", "hsn": str(it.get("hsn") or ""), "qty": _f(it.get("qty")), "unit": it.get("unit") or "", "rate": _f(it.get("rate")),
                  "amount": r2(it.get("amount")), "gst_rate": _f(it.get("gst_rate"))} for it in d.get("items") or []]
        none = not lines
        for line in lines or [{"name": "Items were not read from this invoice" if d.get("source") != "excel" else "No items", "hsn": "", "qty": None, "unit": "",
                               "rate": None, "amount": None, "gst_rate": None}]:
            full = {**base, **line}
            for c, (k, _t, _w) in enumerate(icols, 1):
                put(wi, r, c, full[k], "DD-MMM-YYYY" if k == "date" and day else money if k in ("rate", "amount") else "",
                    (k in marked and k in ("party", "invoice_no", "date")) or (k == "name" and (none or "items" in marked)), wrap=k in ("party", "name"))
            r += 1
    wi.freeze_panes = "A2"
    if r > 2:
        wi.auto_filter.ref = f"A1:{get_column_letter(len(icols))}{r - 1}"
    if vouchers is not None:
        ledger_sheet(wb, vouchers, len(docs) - len(vouchers))
    if gaps is not None:
        wg = wb.create_sheet("Missing numbers")
        heading(wg, 1, [("series", "Series", 24), ("from", "Missing from", 20), ("to", "Missing to", 20), ("count", "How many", 10),
                        ("range", "Series runs from - to", 40), ("note", "What to do", 60)])
        r = 2
        for g in gaps:
            for hole in g["missing"]:
                for c, v in enumerate((g["series"], hole["from"], hole["to"], hole["count"], f"{g['first']} - {g['last']} ({g['found']} found)",
                                       "Upload this invoice, or note that it was cancelled."), 1):
                    put(wg, r, c, v, mark=c in (2, 3, 4))
                r += 1
        if r == 2:
            put(wg, 2, 1, "No number is missing between the first and the last invoice of each series.")
        wg.freeze_panes = "A2"
    out = BytesIO()
    wb.save(out)
    return out.getvalue()
