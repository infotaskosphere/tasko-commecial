"""
databridge_excel.py - Databridge's spreadsheet side. Pure functions, no database, no FastAPI.

  * read_table()          first sheet of an .xlsx / .xls / .csv as rows (finds the header row for you)
  * auto_map()            match the sheet's columns to Databridge fields (saved mapping first, then keywords)
  * invoices_from_rows()  group rows into invoices (several rows with one invoice number = items of one invoice)
  * masters_template()    the blank Excel for bulk ledger / stock item creation
  * check_ledger_rows() / check_item_rows()   new / already there / needs fixing, with "did you mean ...?"
"""
from __future__ import annotations

import csv
import difflib
import re
from collections import OrderedDict
from datetime import date, datetime
from io import BytesIO, StringIO
from typing import Any, Dict, Iterable, List, Optional, Tuple

from backend.databridge_tally import GSTIN_RE, iso_date, r2
from backend.purchase_exports import _f, _s, state_name

# field -> (label, keywords). Keywords are matched against the header with spaces / punctuation removed.
FIELDS: "OrderedDict[str, Tuple[str, Tuple[str, ...]]]" = OrderedDict([
    ("invoice_no", ("Invoice no.", ("invoiceno", "invoicenumber", "billno", "billnumber", "invno", "voucherno", "vchno", "documentno", "docno", "refno"))),
    ("invoice_date", ("Invoice date", ("invoicedate", "billdate", "invdate", "date", "voucherdate", "docdate"))),
    ("party_name", ("Party name", ("partyname", "party", "customername", "customer", "suppliername", "supplier", "vendorname", "vendor", "buyername", "buyer", "ledgername", "name", "tradename", "receiver", "billedto"))),
    ("party_gstin", ("Party GSTIN", ("gstin", "gstno", "gstnumber", "partygstin", "gstinuin", "customergstin", "suppliergstin", "gstinofsupplier", "gstinofrecipient", "gstinofcustomer"))),
    ("place_of_supply", ("Place of supply", ("placeofsupply", "pos", "state", "statename", "supplystate"))),
    ("item_name", ("Item name", ("itemname", "item", "productname", "product", "description", "particulars", "goodsdescription", "stockitem"))),
    ("hsn", ("HSN / SAC", ("hsn", "hsncode", "sac", "hsnsac", "hsnsaccode"))),
    ("qty", ("Quantity", ("qty", "quantity", "qtyno", "nos"))),
    ("unit", ("Unit", ("unit", "uom", "units"))),
    ("rate", ("Rate", ("rate", "price", "unitprice", "rateperunit", "itemrate"))),
    ("taxable", ("Taxable value", ("taxablevalue", "taxableamount", "taxable", "basicamount", "basicvalue", "netamount", "amountbeforetax", "assessablevalue", "value"))),
    ("gst_rate", ("GST rate %", ("gstrate", "gst", "taxrate", "rateofgst", "gstpercent", "gstperc", "igstrate", "rateoftax"))),
    ("cgst", ("CGST", ("cgst", "cgstamount", "centraltax", "cgstamt"))),
    ("sgst", ("SGST", ("sgst", "sgstamount", "statetax", "utgst", "sgstutgst", "sgstamt"))),
    ("igst", ("IGST", ("igst", "igstamount", "integratedtax", "igstamt"))),
    ("cess", ("Cess", ("cess", "cessamount"))),
    ("discount", ("Discount", ("discount", "discountamount", "tradediscount", "disc"))),
    ("freight", ("Freight / other charges", ("freight", "freightcharges", "othercharges", "transport", "packing", "courier", "shipping", "carriage"))),
    ("tds", ("TDS", ("tds", "tdsamount", "tdsdeducted"))),
    ("round_off", ("Round off", ("roundoff", "roundingoff", "rounding"))),
    ("original_no", ("Original invoice no. (returns)", ("originalinvoiceno", "originalinvoicenumber", "originalbillno", "againstinvoiceno", "againstbillno", "againstinvoice", "originalinvoice", "refinvoiceno"))),
    ("original_date", ("Original invoice date (returns)", ("originalinvoicedate", "originalbilldate", "againstinvoicedate"))),
    ("total", ("Invoice total", ("invoicetotal", "total", "totalamount", "grandtotal", "invoicevalue", "invoiceamount", "billamount", "netpayable", "totalinvoicevalue", "amount"))),
])

_SQUASH = re.compile(r"[^a-z0-9]+")


def squash(h: Any) -> str:
    return _SQUASH.sub("", _s(h).lower())


# ---------------------------------------------------------------------------- reading


def _cell(v: Any) -> Any:
    if isinstance(v, datetime):
        return v.date().isoformat()
    if isinstance(v, date):
        return v.isoformat()
    if isinstance(v, float) and v.is_integer():
        return int(v)
    return v


def read_table(contents: bytes, filename: str, max_rows: int = 20000) -> Dict[str, Any]:
    """{"headers": [...], "rows": [[...]], "header_row": n, "sheet": name}. Raises ValueError with a plain message."""
    name = filename.lower()
    raw: List[List[Any]] = []
    sheet = ""
    if name.endswith((".csv", ".txt", ".tsv")):
        text = contents.decode("utf-8-sig", errors="replace")
        dialect = csv.excel_tab if name.endswith(".tsv") else csv.excel
        raw = [list(r) for r in csv.reader(StringIO(text), dialect)]
    elif name.endswith((".xlsx", ".xlsm")):
        from openpyxl import load_workbook
        wb = load_workbook(BytesIO(contents), data_only=True, read_only=True)
        ws = wb[wb.sheetnames[0]]
        sheet = ws.title
        for row in ws.iter_rows(values_only=True):
            raw.append([_cell(c) for c in row])
            if len(raw) > max_rows + 30:
                break
    elif name.endswith(".xls"):
        try:
            import pandas as pd
            df = pd.read_excel(BytesIO(contents), header=None, engine="xlrd")
        except Exception as exc:                                    # noqa: BLE001
            raise ValueError("This .xls file could not be opened. Save it as .xlsx and upload again.") from exc
        raw = [[_cell(None if str(c) == "nan" else c) for c in r] for r in df.values.tolist()]
    else:
        raise ValueError("Upload an Excel (.xlsx, .xls) or CSV file.")
    numbered = [(i + 1, r) for i, r in enumerate(raw) if any(_s(c) for c in r)]      # keep the sheet's own row numbers
    if not numbered:
        raise ValueError("The file is empty.")
    raw = [r for _n, r in numbered]
    hdr = _find_header(raw)
    headers = [_s(c) or f"Column {i + 1}" for i, c in enumerate(raw[hdr])]
    width = len(headers)
    rows = [(list(r) + [None] * width)[:width] for r in raw[hdr + 1:hdr + 1 + max_rows]]
    return {"headers": headers, "rows": rows, "header_row": numbered[hdr][0], "sheet": sheet, "truncated": len(raw) - hdr - 1 > max_rows}


def _find_header(raw: List[List[Any]]) -> int:
    keys = {k for _l, ks in FIELDS.values() for k in ks}
    best, best_score = 0, -1
    for i, r in enumerate(raw[:15]):
        cells = [squash(c) for c in r if _s(c)]
        score = sum(1 for c in cells if c in keys) * 2 + (1 if len(cells) >= 3 else 0)
        if score > best_score:
            best, best_score = i, score
    return best


# ---------------------------------------------------------------------------- column mapping


def auto_map(headers: List[str], saved: Optional[Dict[str, str]] = None) -> List[Dict[str, Any]]:
    """One entry per column: {"column", "field", "how"}; how is "saved" | "auto" | "check" (a guess to confirm) | "".

    `saved` is {column header -> field} from the last upload for this client."""
    saved = {squash(k): v for k, v in (saved or {}).items()}
    used: set = set()
    out: List[Dict[str, Any]] = []
    for h in headers:
        sq = squash(h)
        field, how = "", ""
        if saved.get(sq) in FIELDS and saved[sq] not in used:
            field, how = saved[sq], "saved"
        else:
            exact = [f for f, (_l, ks) in FIELDS.items() if sq in ks and f not in used]
            if exact:
                field, how = exact[0], "auto"
            else:
                near = [(f, k) for f, (_l, ks) in FIELDS.items() if f not in used for k in ks if len(k) >= 4 and (k in sq or sq in k) and sq]
                if near:
                    field, how = near[0][0], "check"
        if field:
            used.add(field)
        out.append({"column": h, "field": field, "how": how})
    return out


def mapping_problems(mapping: Dict[str, str], kind: str) -> List[str]:
    """What the mapping still lacks before invoices can be made. mapping: field -> column."""
    need = [("invoice_no", "an invoice number column"), ("invoice_date", "an invoice date column"),
            ("party_name", "a party name column")]
    out = [f"Choose {label}." for f, label in need if f not in mapping]
    if not any(f in mapping for f in ("taxable", "total", "qty")):
        out.append("Choose a taxable value or an invoice total column.")
    return out


# ---------------------------------------------------------------------------- numbers and dates


def num(v: Any) -> float:
    if isinstance(v, (int, float)):
        return float(v)
    t = re.sub(r"[^\d.\-()]", "", _s(v).replace(",", ""))
    if not t:
        return 0.0
    neg = t.startswith("(") and t.endswith(")")
    t = t.strip("()")
    try:
        return -float(t) if neg else float(t)
    except ValueError:
        return 0.0


def parse_date(v: Any) -> str:
    """Any common date text -> YYYY-MM-DD ('' if not understood). Indian order (day first) for ambiguous dates."""
    if isinstance(v, (datetime, date)):
        return (v.date() if isinstance(v, datetime) else v).isoformat()
    t = _s(v)
    if not t:
        return ""
    if iso_date(t):
        return t[:10]
    m = re.fullmatch(r"(\d{1,2})[-/.](\d{1,2})[-/.](\d{2}|\d{4})(?:\s.*)?", t)
    if m:
        d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        y = y + 2000 if y < 100 else y
        try:
            return date(y, mo, d).isoformat()
        except ValueError:
            return ""
    for fmt in ("%d-%b-%Y", "%d %b %Y", "%d-%B-%Y", "%d %B %Y", "%d-%b-%y", "%b %d, %Y"):
        try:
            return datetime.strptime(t, fmt).date().isoformat()
        except ValueError:
            continue
    if re.fullmatch(r"\d{5}(\.\d+)?", t):                             # an Excel serial date that arrived as text
        try:
            return (date(1899, 12, 30) + __import__("datetime").timedelta(days=int(float(t)))).isoformat()
        except (ValueError, OverflowError):
            return ""
    return ""


_STATE_CODES = None


def _party_state(gstin: str, pos: str) -> str:
    """Two-digit state code of the party: from its GSTIN, else from a place-of-supply name or code."""
    global _STATE_CODES
    if re.fullmatch(r"\d{2}[A-Z0-9]{13}", gstin or ""):
        return gstin[:2]
    t = _s(pos)
    if re.fullmatch(r"\d{2}", t):
        return t
    if _STATE_CODES is None:
        from backend.purchase_exports import GST_STATE_NAMES
        _STATE_CODES = {re.sub(r"[^a-z]", "", n.lower()): c for c, n in GST_STATE_NAMES.items()}
    return _STATE_CODES.get(re.sub(r"[^a-z]", "", t.lower()), "")


# ---------------------------------------------------------------------------- rows -> invoices


def invoices_from_rows(headers: List[str], rows: List[List[Any]], mapping: Dict[str, str], kind: str,
                       own_state_code: str = "", rate_ledgers: Optional[Dict[str, str]] = None,
                       default_unit: str = "Nos", is_return: bool = False) -> Dict[str, Any]:
    """Group sheet rows into Databridge documents.

    mapping: field -> column header. rate_ledgers: {"18": "Purchase 18%"} to post each GST rate to its own ledger.
    A sheet of returns (is_return) may show its figures with a minus sign; they are kept without it.
    Returns {"invoices": [...], "problems": [{"row", "message"}], "rows_read": n}."""
    idx = {f: headers.index(c) for f, c in mapping.items() if c in headers}
    problems: List[Dict[str, Any]] = []

    def get(r: List[Any], f: str) -> Any:
        v = r[idx[f]] if f in idx and idx[f] < len(r) else None
        if is_return and f in ("qty", "taxable", "cgst", "sgst", "igst", "cess", "total", "freight"):
            return abs(num(v)) if _s(v) else v
        return v

    groups: "OrderedDict[Tuple[str, str], List[Tuple[int, List[Any]]]]" = OrderedDict()
    for n, r in enumerate(rows, 1):
        if not any(_s(c) for c in r):
            continue
        no, party = _s(get(r, "invoice_no")), _s(get(r, "party_name"))
        if not no and not party and not num(get(r, "taxable")) and not num(get(r, "total")):
            continue                                                  # a totals / blank line
        if not no:
            problems.append({"row": n, "message": "Row has no invoice number - skipped."})
            continue
        groups.setdefault((no.lower(), party.lower()), []).append((n, r))

    invoices: List[Dict[str, Any]] = []
    all_rates: set = set()
    has_item_cols = "item_name" in idx and ("qty" in idx or "rate" in idx)
    for (_k, _p), lines in groups.items():
        first_n, first = lines[0]
        gstin = _s(get(first, "party_gstin")).upper().replace(" ", "")
        d = parse_date(get(first, "invoice_date"))
        label = f"Invoice {_s(get(first, 'invoice_no'))}"
        if not d:
            problems.append({"row": first_n, "message": f"{label}: the date '{_s(get(first, 'invoice_date'))}' is not understood."})
        if gstin and not GSTIN_RE.fullmatch(gstin):
            problems.append({"row": first_n, "message": f"{label}: GSTIN {gstin} does not look right."})
        items, taxable, cg, sg, ig, ce = [], 0.0, 0.0, 0.0, 0.0, 0.0
        disc = frt = tds = ro = 0.0
        by_rate: "OrderedDict[str, float]" = OrderedDict()
        total_seen: List[float] = []
        for n, r in lines:
            qty, rate = num(get(r, "qty")), num(get(r, "rate"))
            amt = num(get(r, "taxable")) or (round(qty * rate, 2) if qty and rate else 0.0)
            gr = num(get(r, "gst_rate"))
            line_cg, line_sg, line_ig, line_ce = (num(get(r, k)) for k in ("cgst", "sgst", "igst", "cess"))
            if gr and not (line_cg or line_sg or line_ig):
                if not own_state_code or _party_state(gstin, _s(get(r, "place_of_supply"))) in ("", own_state_code):
                    line_cg = line_sg = round(amt * gr / 200, 2)        # same state (or unknown): CGST + SGST
                else:
                    line_ig = round(amt * gr / 100, 2)
            taxable += amt
            cg, sg, ig, ce = cg + line_cg, sg + line_sg, ig + line_ig, ce + line_ce
            key = f"{gr:g}" if gr else (f"{round((line_cg + line_sg + line_ig) / amt * 100):g}" if amt and (line_cg + line_sg + line_ig) else "0")
            by_rate[key] = by_rate.get(key, 0.0) + amt
            disc += num(get(r, "discount"))
            frt += num(get(r, "freight"))
            tds += num(get(r, "tds"))
            ro += num(get(r, "round_off"))
            if num(get(r, "total")):
                total_seen.append(num(get(r, "total")))
            if has_item_cols and _s(get(r, "item_name")):
                items.append({"name": _s(get(r, "item_name")), "hsn": _s(get(r, "hsn")), "qty": qty or 1.0,
                              "unit": _s(get(r, "unit")) or default_unit, "rate": rate or (round(amt / qty, 4) if qty else amt),
                              "amount": round(amt, 2), "gst_rate": gr})
        all_rates.update(k for k, v in by_rate.items() if v)
        gst = round(cg + sg + ig + ce, 2)
        charges = []
        if disc:
            charges.append({"label": "Discount", "amount": -abs(round(disc, 2))})
        if frt:
            charges.append({"label": "Freight / other charges", "amount": round(frt, 2)})
        charge_sum = sum(c["amount"] for c in charges)
        calc_total = round(taxable + charge_sum + gst, 2)
        uniq = {round(t, 2) for t in total_seen}
        if not total_seen:
            total = calc_total
        elif len(uniq) == 1:
            total = next(iter(uniq))                                  # printed once, or repeated on every row
        elif abs(sum(total_seen) - calc_total) <= 1.0:
            total = round(sum(total_seen), 2)                         # one total per item row: add them up
        else:
            total = max(total_seen)
        if total_seen and abs(total - calc_total - ro) > 1.0:
            problems.append({"row": first_n, "message": f"{label}: the total {total:,.2f} differs from taxable + GST by {abs(total - calc_total):,.2f}."})
        doc = {
            "kind": kind, "mode": "item" if items else "accounting", "party_name": _s(get(first, "party_name")),
            "party_gstin": gstin if GSTIN_RE.fullmatch(gstin) else "", "invoice_no": _s(get(first, "invoice_no")),
            "invoice_date": d, "place_of_supply": _s(get(first, "place_of_supply")) or state_name(gstin),
            "taxable": round(taxable + charge_sum, 2), "cgst": round(cg, 2), "sgst": round(sg, 2), "igst": round(ig, 2),
            "cess": round(ce, 2), "total": round(total, 2), "items": items, "charges": charges,
            "tds": {"amount": round(abs(tds), 2)} if tds else None, "round_off": round(ro, 2),
            "source_rows": [n for n, _r in lines],
            "original_no": _s(get(first, "original_no")) if is_return else "",
            "original_date": (parse_date(get(first, "original_date")) or "") if is_return else "",
        }
        if rate_ledgers and not items:
            gl = [{"ledger": rate_ledgers.get(k) or rate_ledgers.get("*") or "", "amount": round(v, 2)} for k, v in by_rate.items()]
            if len([g for g in gl if g["ledger"]]) == len(gl) and len(gl) > 1:
                scale = round(taxable + charge_sum, 2) - round(taxable, 2)
                if abs(scale) < 0.005:
                    doc["goods_lines"] = gl
        invoices.append(doc)
    return {"invoices": invoices, "problems": problems, "rows_read": len(rows),
            "rates": sorted(all_rates, key=lambda k: float(k))}


# ---------------------------------------------------------------------------- masters: template + checks

LEDGER_COLUMNS = ["Ledger name", "Under group", "GSTIN (optional)"]
ITEM_COLUMNS = ["Item name", "Unit", "HSN / SAC (optional)", "GST rate % (optional)"]


def masters_template() -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    wb = Workbook()
    head_fill, head_font = PatternFill("solid", fgColor="0D3B66"), Font(bold=True, color="FFFFFF")
    ws = wb.active
    ws.title = "Ledgers"
    for c, h in enumerate(LEDGER_COLUMNS, 1):
        cell = ws.cell(row=1, column=c, value=h)
        cell.fill, cell.font = head_fill, head_font
        ws.column_dimensions[chr(64 + c)].width = 34
    ws.append(["Shree Traders", "Sundry Creditors", "24AABCS1234F1Z5"])
    ws.append(["Mehta Stores", "Sundry Debtors", ""])
    ws.append(["Office Rent", "Indirect Expenses", ""])
    wi = wb.create_sheet("Stock items")
    for c, h in enumerate(ITEM_COLUMNS, 1):
        cell = wi.cell(row=1, column=c, value=h)
        cell.fill, cell.font = head_fill, head_font
        wi.column_dimensions[chr(64 + c)].width = 28
    wi.append(["Steel rod 12mm", "Kg", "7214", 18])
    wi.append(["A4 paper ream", "Nos", "4802", 12])
    wn = wb.create_sheet("Read me")
    for line in ("Fill one row per ledger or stock item. Delete the example rows first.",
                 "Under group must be a Tally group, for example Sundry Creditors, Sundry Debtors, Bank Accounts, "
                 "Indirect Expenses, Indirect Incomes, Purchase Accounts, Sales Accounts, Duties & Taxes.",
                 "Databridge checks every row before anything is created."):
        wn.append([line])
    wn.column_dimensions["A"].width = 110
    for r in wn.iter_rows():
        for c in r:
            c.alignment = Alignment(wrap_text=True)
    out = BytesIO()
    wb.save(out)
    return out.getvalue()


def read_masters_workbook(contents: bytes, filename: str) -> Dict[str, List[Dict[str, Any]]]:
    """Ledgers and stock items from the template (sheets 'Ledgers' / 'Stock items'), or a single-sheet CSV of either."""
    def as_items(rows):
        return [{"row": i + 2, "name": _s(r[0]), "unit": _s(r[1] if len(r) > 1 else ""), "hsn": _s(r[2] if len(r) > 2 else ""),
                 "gst_rate": num(r[3] if len(r) > 3 else 0)} for i, r in enumerate(rows)]

    def as_ledgers(rows):
        return [{"row": i + 2, "name": _s(r[0]), "group": _s(r[1] if len(r) > 1 else ""),
                 "gstin": _s(r[2] if len(r) > 2 else "").upper()} for i, r in enumerate(rows)]

    if filename.lower().endswith((".xlsx", ".xlsm")):
        from openpyxl import load_workbook
        wb = load_workbook(BytesIO(contents), data_only=True, read_only=True)
        out: Dict[str, List[Dict[str, Any]]] = {"ledgers": [], "items": []}
        for ws in wb.worksheets:
            low = ws.title.lower()
            rows = [[_cell(c) for c in r] for r in ws.iter_rows(values_only=True)]
            rows = [r for r in rows if any(_s(c) for c in r)]
            if len(rows) < 2 or low.startswith("read"):
                continue
            head = [squash(c) for c in rows[0]]
            is_items = "item" in low or "stock" in low or "unit" in head or "itemname" in head
            is_ledgers = "ledger" in low or "undergroup" in head or "group" in head or "ledgername" in head
            if is_items and not (is_ledgers and "ledger" in low):
                out["items"] += as_items(rows[1:])
            else:
                out["ledgers"] += as_ledgers(rows[1:])
        return out
    t = read_table(contents, filename)
    hs = [squash(h) for h in t["headers"]]
    if "unit" in hs or "itemname" in hs:
        return {"ledgers": [], "items": as_items(t["rows"])}
    return {"ledgers": as_ledgers(t["rows"]), "items": []}


def _key(s: Any) -> str:
    return re.sub(r"\s+", " ", _s(s).lower())


def check_ledger_rows(rows: List[Dict[str, Any]], existing: Iterable[str], groups: Iterable[str]) -> List[Dict[str, Any]]:
    """Each row gets status 'new' | 'exists' | 'fix' and, for 'fix', a message and a suggestion."""
    existing_keys = {_key(e) for e in existing}
    group_list = list(groups)
    group_keys = {_key(g): g for g in group_list}
    seen: set = set()
    out: List[Dict[str, Any]] = []
    for r in rows:
        row = dict(r)
        name, grp, gstin = _s(r.get("name")), _s(r.get("group")), _s(r.get("gstin")).upper()
        row.update(status="new", message="", suggestion="")
        if not name:
            row.update(status="fix", message="No ledger name.")
        elif _key(name) in seen:
            row.update(status="fix", message="This name appears twice in your file.")
        elif _key(grp) not in group_keys:
            near = difflib.get_close_matches(grp, group_list, n=1, cutoff=0.5) if grp else []
            alias = {"creditor": "Sundry Creditors", "creditors": "Sundry Creditors", "debtor": "Sundry Debtors",
                     "debtors": "Sundry Debtors", "bank": "Bank Accounts", "cash": "Cash-in-hand",
                     "purchase": "Purchase Accounts", "sales": "Sales Accounts", "expenses": "Indirect Expenses",
                     "expense": "Indirect Expenses", "income": "Indirect Incomes", "tax": "Duties & Taxes", "gst": "Duties & Taxes"}.get(_key(grp))
            sug = alias or (near[0] if near else "")
            row.update(status="fix", message=f"'{grp}' is not a Tally group." if grp else "No group given.", suggestion=sug)
        elif gstin and not GSTIN_RE.fullmatch(gstin):
            row.update(status="fix", message=f"GSTIN {gstin} does not look right.")
        elif _key(name) in existing_keys:
            row.update(status="exists", message="Already in your books - will be skipped.")
        else:
            row["group"] = group_keys[_key(grp)]
        seen.add(_key(name))
        out.append(row)
    return out


UNIT_ALIASES = {"nos": "Nos", "no": "Nos", "pcs": "Nos", "pc": "Nos", "piece": "Nos", "pieces": "Nos", "kg": "Kg", "kgs": "Kg",
                "kilogram": "Kg", "ltr": "Ltr", "litre": "Ltr", "liter": "Ltr", "mtr": "Mtr", "meter": "Mtr", "metre": "Mtr",
                "box": "Box", "set": "Set", "gm": "Gm", "gms": "Gm", "pkt": "Pkt", "pack": "Pkt", "ton": "Ton", "sqft": "Sqft"}


def check_item_rows(rows: List[Dict[str, Any]], existing: Iterable[str]) -> List[Dict[str, Any]]:
    existing_keys = {_key(e) for e in existing}
    seen: set = set()
    out: List[Dict[str, Any]] = []
    for r in rows:
        row = dict(r)
        name = _s(r.get("name"))
        unit = _s(r.get("unit"))
        row.update(status="new", message="", suggestion="")
        if not name:
            row.update(status="fix", message="No item name.")
        elif _key(name) in seen:
            row.update(status="fix", message="This item appears twice in your file.")
        elif not unit:
            row.update(status="fix", message="No unit (Nos, Kg, Ltr ...).", suggestion="Nos")
        elif _key(name) in existing_keys:
            row.update(status="exists", message="Already in your books - will be skipped.")
        else:
            row["unit"] = UNIT_ALIASES.get(_key(unit), unit)
        seen.add(_key(name))
        out.append(row)
    return out
