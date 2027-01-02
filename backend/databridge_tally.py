"""
databridge_tally.py - Databridge's Tally writer. Pure functions, no database, no FastAPI.

What it makes
-------------
  * a MASTERS file (REPORTNAME "All Masters": ledgers, units, stock items) - import this first
  * a VOUCHERS file (REPORTNAME "Vouchers") - import this second
  * a register workbook (Excel) for reading, filing or checking by eye

Voucher types: Purchase, Sales, Debit Note (purchase return), Credit Note (sales return), in accounting mode or
item/inventory mode; Payment, Receipt, Contra.

Every voucher is built as a plain dict first (see `invoice_voucher` / `bank_voucher`), checked by
`check_voucher`, and only then written as XML. Amounts use Tally's own sign: NEGATIVE = debit,
POSITIVE = credit, and ISDEEMEDPOSITIVE is "Yes" for a debit line. A voucher whose lines do not
add up to exactly 0.00 is never written.

Voucher dict
------------
  Party and bank lines may carry "bills": [{"ref", "amount", "type": "New Ref"|"Agst Ref"|"On Account"}] (Tally's sign).
  {"vtype", "date" (YYYY-MM-DD), "number", "reference", "party", "party_gstin", "pos" (state name),
   "narration", "mode": "accounting" | "item",
   "entries": [{"ledger", "amount", "role", "group", "party": bool, "bill_ref", "duty"}],
   "items":   [{"name", "unit", "qty", "rate", "amount", "ledger", "hsn", "gst_rate"}],
   "source_id": id of the Databridge document / bank line it came from}
"""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
import defusedxml.ElementTree as DET  # safe parser for uploaded XML (no entity expansion)
from collections import OrderedDict
from datetime import date, datetime
from io import BytesIO
from typing import Any, Dict, Iterable, List, Optional, Tuple

from backend.purchase_exports import _amt, _f, _s, _sub, state_name, tally_date, xml_text

TALLY_VERSIONS = ("TallyPrime 4.x or later", "TallyPrime 3.x", "TallyPrime 1.x or 2.x", "Tally.ERP 9")
VOUCHERS_PER_FILE = 250
GSTIN_RE = re.compile(r"\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]")

DEFAULT_OPTIONS: Dict[str, Any] = {
    "tally_company": "",                    # blank = whichever company is open in Tally
    "purchase_ledger": "Purchases",
    "sales_ledger": "Sales",
    "cgst_in": "Input CGST", "sgst_in": "Input SGST", "igst_in": "Input IGST", "cess_in": "Input Cess",
    "cgst_out": "Output CGST", "sgst_out": "Output SGST", "igst_out": "Output IGST", "cess_out": "Output Cess",
    "round_off_ledger": "Round Off",
    "tds_ledger": "TDS Payable",
    "discount_purchase": "Discount Received", "discount_sales": "Discount Allowed",
    "freight_purchase": "Freight Inward", "freight_sales": "Freight Outward",
    "other_charge_ledger": "Other Charges",
    "rate_wise_ledgers": False,             # "Input CGST 9%" instead of "Input CGST"
    "voucher_number_mode": "invoice_no",    # invoice_no | auto
    "bill_allocations": True,               # carry the bill number into Tally's bill-wise outstanding
    "narration_purchase": "Purchase from {party} - Bill No. {invoice_no} dt. {date}",
    "narration_sales": "Sale to {party} - Invoice No. {invoice_no} dt. {date}",
    "narration_purchase_return": "Purchase return to {party} - Debit Note No. {invoice_no} dt. {date}",
    "narration_sales_return": "Sales return from {party} - Credit Note No. {invoice_no} dt. {date}",
    "fy_start": "",                         # YYYY-MM-DD, used as "applicable from" on ledger GST details
}

# the voucher types made from an invoice or a return, and the side their goods are on
GOODS_VOUCHERS = ("Purchase", "Sales", "Debit Note", "Credit Note")
PURCHASE_SIDE = ("Purchase", "Debit Note")
GOODS_DEBITED = ("Purchase", "Credit Note")          # goods come in: debit = negative in Tally

DUTY_HEAD = {"cgst": "Central Tax", "sgst": "State Tax", "igst": "Integrated Tax", "cess": "Cess"}


def opts_with(options: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    return {**DEFAULT_OPTIONS, **{k: v for k, v in (options or {}).items() if v is not None}}


def fy_bounds(fy: str) -> Optional[Tuple[date, date]]:
    """'2025-26' -> (2025-04-01, 2026-03-31)."""
    m = re.fullmatch(r"\s*(\d{4})\s*[-/]\s*(\d{2}|\d{4})\s*", _s(fy))
    if not m:
        return None
    y = int(m.group(1))
    return date(y, 4, 1), date(y + 1, 3, 31)


def iso_date(v: Any) -> Optional[date]:
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})", _s(v))
    if not m:
        return None
    try:
        return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    except ValueError:
        return None


def fmt_dmy(iso: str) -> str:
    d = iso_date(iso)
    return d.strftime("%d-%m-%Y") if d else _s(iso)


def r2(v: Any) -> float:
    return round(_f(v), 2)


# ---------------------------------------------------------------------------- vouchers from documents


def _rate_name(base: str, tax: float, taxable: float, parts: int) -> str:
    if taxable <= 0 or tax <= 0:
        return base
    rate = tax / taxable * 100 * parts
    for std in (0.1, 0.25, 1.5, 3.0, 5.0, 12.0, 18.0, 28.0):
        if abs(rate - std) <= 0.25:
            return f"{base} {std / parts:g}%"
    return base


def invoice_voucher(doc: Dict[str, Any], options: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Purchase or Sales voucher from a Databridge document, or Debit Note / Credit Note when it is a return.

    doc: kind ("purchase"|"sales"), mode ("accounting"|"item"), party_name, party_gstin, invoice_no,
         invoice_date, place_of_supply, taxable, cgst, sgst, igst, cess, total, items[], charges[], tds{},
         ledgers{party, purchase|sales, cgst, sgst, igst, cess, round_off, tds}.
    A return (is_return) carries the original bill as original_no / original_date, and every side is the other way round.
    Charges: [{"label", "ledger", "amount"}] - positive adds to the bill (freight), negative takes off (discount).
    """
    o = opts_with(options)
    purchase = _s(doc.get("kind")) != "sales"
    ret = bool(doc.get("is_return"))
    s = -1.0 if purchase != ret else 1.0     # sign of goods / tax / charge-added lines (purchase: debit = negative)
    led = doc.get("ledgers") or {}
    mode = "item" if _s(doc.get("mode")) == "item" and doc.get("items") else "accounting"
    party = xml_text(led.get("party") or doc.get("party_name"))
    inv_no = xml_text(doc.get("invoice_no"))
    total = r2(doc.get("total"))
    cg, sg, ig, ce = (r2(doc.get(k)) for k in ("cgst", "sgst", "igst", "cess"))
    gst = round(cg + sg + ig + ce, 2)
    tds_amt = r2((doc.get("tds") or {}).get("amount")) if purchase and not ret else 0.0

    charges: List[Dict[str, Any]] = []
    for c in doc.get("charges") or []:
        amt = r2(c.get("amount"))
        if amt == 0:
            continue
        label = _s(c.get("label")).lower()
        default = (o["discount_purchase"] if purchase else o["discount_sales"]) if "disc" in label else \
                  (o["freight_purchase"] if purchase else o["freight_sales"]) if re.search(r"freight|carriage|transport|cartage|shipping|courier", label) \
                  else o["other_charge_ledger"]
        charges.append({"ledger": xml_text(c.get("ledger")) or default, "amount": amt, "label": _s(c.get("label"))})
    charge_sum = round(sum(c["amount"] for c in charges), 2)

    items: List[Dict[str, Any]] = []
    if mode == "item":
        goods_ledger = xml_text(led.get("purchase" if purchase else "sales")) or o["purchase_ledger" if purchase else "sales_ledger"]
        for it in doc.get("items") or []:
            qty, amt = _f(it.get("qty")), r2(it.get("amount"))
            rate = _f(it.get("rate")) or (round(amt / qty, 4) if qty else 0.0)
            items.append({"name": xml_text(it.get("name")), "unit": xml_text(it.get("unit")) or "Nos", "qty": qty,
                          "rate": rate, "amount": amt, "hsn": _s(it.get("hsn")), "gst_rate": _f(it.get("gst_rate")),
                          "ledger": xml_text(it.get("ledger")) or goods_ledger})
        base = round(sum(i["amount"] for i in items), 2)
    else:
        goods_ledger = xml_text(led.get("purchase" if purchase else "sales")) or o["purchase_ledger" if purchase else "sales_ledger"]
        taxable = r2(doc.get("taxable"))
        base = round(taxable - charge_sum, 2) if taxable else round(total - gst - charge_sum, 2)

    calc = round(base + charge_sum + gst, 2)
    round_off = round(total - calc, 2)
    rw = bool(o.get("rate_wise_ledgers"))
    taxable_for_rate = round(base + charge_sum, 2)

    entries: List[Dict[str, Any]] = []
    party_amt = round(-s * (total - tds_amt), 2)
    orig_no = xml_text(doc.get("original_no")) if ret else ""
    ref = orig_no or inv_no
    entries.append({"ledger": party, "amount": party_amt, "role": "party", "party": True, "bill_ref": ref,
                    "bills": [{"ref": ref, "amount": party_amt, "type": "Agst Ref" if orig_no else "New Ref"}] if ref else [], "group": "Sundry Creditors" if purchase else "Sundry Debtors"})
    if mode == "accounting" and base != 0:
        split = [(xml_text(g.get("ledger")) or goods_ledger, r2(g.get("amount"))) for g in doc.get("goods_lines") or []
                 if r2(g.get("amount")) != 0]
        if split and abs(sum(a for _l, a in split) - base) > 0.05:
            split = []                     # the per-rate split does not add up to the taxable value: use one line
        for lname, amt in (split or [(goods_ledger, base)]):
            entries.append({"ledger": lname, "amount": round(s * amt, 2), "role": "goods",
                            "group": "Purchase Accounts" if purchase else "Sales Accounts"})
    for c in charges:
        sign = s if c["amount"] > 0 else -s
        is_disc = c["amount"] < 0
        entries.append({"ledger": c["ledger"], "amount": round(sign * abs(c["amount"]), 2), "role": "charge",
                        "group": ("Indirect Incomes" if purchase else "Indirect Expenses") if is_disc else
                                 ("Direct Expenses" if purchase else "Direct Incomes")})
    suffix = "in" if purchase else "out"
    for key, val, parts in (("cgst", cg, 2), ("sgst", sg, 2), ("igst", ig, 1), ("cess", ce, 1)):
        if val > 0:
            name = xml_text(led.get(key)) or o[f"{key}_{suffix}"]
            if rw and key != "cess" and not led.get(key):
                name = _rate_name(name, val, taxable_for_rate, parts)
            entries.append({"ledger": name, "amount": round(s * val, 2), "role": key, "group": "Duties & Taxes",
                            "duty": DUTY_HEAD[key]})
    if abs(round_off) >= 0.005:
        entries.append({"ledger": xml_text(led.get("round_off")) or o["round_off_ledger"], "amount": round(s * round_off, 2),
                        "role": "round_off", "group": "Indirect Expenses"})
    if tds_amt > 0:
        entries.append({"ledger": xml_text((doc.get("tds") or {}).get("ledger") or led.get("tds")) or o["tds_ledger"],
                        "amount": round(-s * tds_amt, 2), "role": "tds", "group": "Duties & Taxes"})

    date_iso = _s(doc.get("invoice_date"))[:10]
    tmpl = o[("narration_purchase" if purchase else "narration_sales") + ("_return" if ret else "")]
    try:
        narr = tmpl.format(party=party, invoice_no=inv_no, date=fmt_dmy(date_iso), total=_amt(total))
    except (KeyError, IndexError, ValueError):
        narr = f"{party} - {inv_no}"
    if orig_no:
        narr += f" against {'Bill' if purchase else 'Invoice'} No. {orig_no}" + (f" dt. {fmt_dmy(doc['original_date'])}" if iso_date(doc.get("original_date")) else "")
    gstin = _s(doc.get("party_gstin")).upper()
    pos = _s(doc.get("place_of_supply")) or state_name(_s(doc.get("buyer_gstin") or gstin))
    return {
        "vtype": ("Debit Note" if purchase else "Credit Note") if ret else ("Purchase" if purchase else "Sales"),
        "date": date_iso, "number": inv_no, "reference": inv_no if purchase else (orig_no or inv_no),
        "reference_date": _s(doc.get("original_date"))[:10] if orig_no and not purchase else "",
        "party": party, "party_gstin": gstin if GSTIN_RE.fullmatch(gstin) else "", "pos": pos,
        "narration": xml_text(narr), "mode": mode, "entries": entries, "items": items,
        "source_id": _s(doc.get("id")), "round_off": round_off, "total": total,
    }


PARTY_GROUPS = ("Sundry Creditors", "Sundry Debtors")


def bank_voucher(line: Dict[str, Any], bank_ledger: str) -> Dict[str, Any]:
    """Payment / Receipt / Contra for one bank statement line.

    line: date, narration, debit (money out), credit (money in), ledger (the other side),
          vtype ("Payment"|"Receipt"|"Contra"), ref (cheque / UTR number),
          splits [{ledger, group, amount}] when one payment goes to several ledgers (together the whole amount),
          bills [{ref, amount}] the bills this payment settles; what is left over is kept on account.
    """
    debit, credit = r2(line.get("debit")), r2(line.get("credit"))
    out = debit > 0
    amount = debit if out else credit
    vtype = _s(line.get("vtype")) or ("Payment" if out else "Receipt")
    bank = xml_text(bank_ledger)
    sign = -1.0 if out else 1.0                 # the other side: a payment debits it, a receipt credits it
    splits = [x for x in line.get("splits") or [] if r2(x.get("amount"))]
    if splits:
        sides = [(xml_text(x.get("ledger")), r2(x.get("amount")), _s(x.get("group"))) for x in splits]
    else:
        sides = [(xml_text(line.get("ledger")) or "Suspense", amount, _s(line.get("group")))]
    default_group = "Bank Accounts" if vtype == "Contra" else "Indirect Expenses" if out else "Indirect Incomes"
    others: List[Dict[str, Any]] = []
    for name, amt, group in sides:
        others.append({"ledger": name, "amount": round(sign * amt, 2), "role": "contra" if vtype == "Contra" else "other",
                       "group": group or default_group, **({} if vtype == "Contra" else {"party": True})})
    bills = [(xml_text(x.get("ref")), r2(x.get("amount"))) for x in line.get("bills") or [] if _s(x.get("ref")) and r2(x.get("amount")) > 0]
    if bills and vtype != "Contra":
        # the bills belong to the party's line: the first debtor or creditor, else the first line
        at = next((i for i, e in enumerate(others) if e["group"] in PARTY_GROUPS), 0)
        rows = [{"ref": ref, "amount": round(sign * amt, 2), "type": "Agst Ref"} for ref, amt in bills]
        rest = round(others[at]["amount"] - sum(x["amount"] for x in rows), 2)
        if abs(rest) >= 0.005:
            rows.append({"ref": "", "amount": rest, "type": "On Account"})
        others[at]["bills"] = rows
    bank_side = {"ledger": bank, "amount": round(-sign * amount, 2), "role": "bank", "group": "Bank Accounts"}
    entries = [*others, bank_side] if out else [bank_side, *others]
    return {
        "vtype": vtype, "date": _s(line.get("date"))[:10], "number": "", "reference": xml_text(line.get("ref")),
        "party": next((e["ledger"] for e in others if e.get("bills")), others[0]["ledger"]), "party_gstin": "", "pos": "",
        "narration": xml_text(line.get("narration"))[:250],
        "mode": "accounting", "entries": entries, "items": [], "source_id": _s(line.get("id")),
        "round_off": 0.0, "total": amount,
    }


# ---------------------------------------------------------------------------- checks


def check_voucher(v: Dict[str, Any], fy: str = "") -> List[Dict[str, str]]:
    """Problems that stop this voucher from importing cleanly. severity "error" blocks it; "warn" does not."""
    out: List[Dict[str, str]] = []
    label = f"{v.get('party') or '?'} / {v.get('number') or v.get('reference') or fmt_dmy(v.get('date'))}"

    def add(code: str, msg: str, sev: str = "error") -> None:
        out.append({"code": code, "message": f"{label}: {msg}", "severity": sev})

    d = iso_date(v.get("date"))
    if not d:
        add("date_missing", "the date is missing or not understood.")
    else:
        b = fy_bounds(fy) if fy else None
        if b and not (b[0] <= d <= b[1]):
            add("date_outside_fy", f"{fmt_dmy(v['date'])} is outside the financial year {fy}.")
    if not _s(v.get("party")):
        add("party_missing", "the party / ledger name is missing.")
    entries = v.get("entries") or []
    if not entries:
        add("no_entries", "there are no ledger lines.")
        return out
    for e in entries:
        if not _s(e.get("ledger")):
            add("ledger_missing", "a line has no ledger name.")
        if abs(_f(e.get("amount"))) < 0.005:
            add("zero_line", f"the line for {e.get('ledger') or '?'} has no amount.", "warn")
    inv_total = sum(_f(i.get("amount")) for i in v.get("items") or [])
    # item mode: the item allocations carry the goods amount (same sign as the goods side)
    inv_signed = 0.0
    if v.get("items"):
        inv_signed = -inv_total if v.get("vtype") in GOODS_DEBITED else inv_total
    net = round(sum(_f(e.get("amount")) for e in entries) + inv_signed, 2)
    if abs(net) > 0.005:
        add("not_balanced", f"debits and credits differ by {abs(net):,.2f}. Check the amounts.")
    if abs(_f(v.get("round_off"))) > 1.0:
        add("totals_mismatch", f"the invoice total does not match items + tax (difference {abs(_f(v['round_off'])):,.2f}).")
    for e in entries:
        over = [x for x in e.get("bills") or [] if x["type"] == "On Account" and x["amount"] * _f(e.get("amount")) < 0]
        if over:
            add("bills_over", f"the bills chosen add up to more than the amount, by {abs(over[0]['amount']):,.2f}.")
    if v.get("vtype") in GOODS_VOUCHERS and not _s(v.get("number")) and v.get("_need_number"):
        add("number_missing", "the invoice number is missing.")
    if v.get("items"):
        for it in v["items"]:
            if not _s(it.get("name")):
                add("item_name_missing", "an item has no name.")
            elif _f(it.get("qty")) <= 0:
                add("item_qty", f"item {it['name']} has no quantity.")
    if v.get("vtype") == "Contra" and len({e["ledger"] for e in entries}) < 2:
        add("contra_same", "a Contra needs two different bank or cash ledgers.")
    return out


def flat_lines(v: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Every ledger line of a voucher, with the goods side of an item invoice added (grouped by ledger).
    Same sign rule as the XML: negative = debit, positive = credit."""
    lines = [dict(e) for e in v["entries"]]
    if v.get("items"):
        debit, purchase = v.get("vtype") in GOODS_DEBITED, v.get("vtype") in PURCHASE_SIDE
        goods: "OrderedDict[str, float]" = OrderedDict()
        for it in v["items"]:
            goods[it["ledger"]] = round(goods.get(it["ledger"], 0.0) + _f(it["amount"]), 2)
        for led, amt in goods.items():
            lines.append({"ledger": led, "amount": -amt if debit else amt, "role": "goods",
                          "group": "Purchase Accounts" if purchase else "Sales Accounts"})
    return lines


def duplicate_numbers(vouchers: Iterable[Dict[str, Any]]) -> List[str]:
    seen: Dict[Tuple[str, str], int] = {}
    for v in vouchers:
        if v.get("vtype") in GOODS_VOUCHERS and _s(v.get("number")):
            k = (v["vtype"], v["number"].lower())
            seen[k] = seen.get(k, 0) + 1
    return [f"{t} voucher number {n} appears {c} times in this file." for (t, n), c in seen.items() if c > 1]


# ---------------------------------------------------------------------------- XML


def _envelope(report: str, company: str) -> Tuple[ET.Element, ET.Element]:
    env = ET.Element("ENVELOPE")
    _sub(_sub(env, "HEADER"), "TALLYREQUEST", "Import Data")
    imp = _sub(_sub(env, "BODY"), "IMPORTDATA")
    rd = _sub(imp, "REQUESTDESC")
    _sub(rd, "REPORTNAME", report)
    if _s(company):
        _sub(_sub(rd, "STATICVARIABLES"), "SVCURRENTCOMPANY", xml_text(company))
    return env, _sub(imp, "REQUESTDATA")


def _to_xml(env: ET.Element) -> str:
    ET.indent(env, space="  ")
    return '<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(env, encoding="unicode")


def _message(data: ET.Element) -> ET.Element:
    return _sub(data, "TALLYMESSAGE", **{"xmlns:UDF": "TallyUDF"})


def _inventory_entry(v: ET.Element, it: Dict[str, Any], debit: bool) -> None:
    ie = _sub(v, "ALLINVENTORYENTRIES.LIST")
    _sub(ie, "STOCKITEMNAME", xml_text(it["name"]))
    _sub(ie, "ISDEEMEDPOSITIVE", "Yes" if debit else "No")
    amt = -it["amount"] if debit else it["amount"]
    rate = it["rate"]
    rate_txt = f"{rate:.2f}" if abs(round(rate, 2) * it["qty"] - it["amount"]) <= 0.01 else f"{rate:.4f}"
    unit = xml_text(it["unit"])
    qty = f"{it['qty']:g}"
    _sub(ie, "RATE", f"{rate_txt}/{unit}")
    _sub(ie, "AMOUNT", _amt(amt))
    _sub(ie, "ACTUALQTY", f" {qty} {unit}")
    _sub(ie, "BILLEDQTY", f" {qty} {unit}")
    aa = _sub(ie, "ACCOUNTINGALLOCATIONS.LIST")
    _sub(aa, "LEDGERNAME", xml_text(it["ledger"]))
    _sub(aa, "ISDEEMEDPOSITIVE", "Yes" if debit else "No")
    _sub(aa, "AMOUNT", _amt(amt))


def _ledger_entry(v: ET.Element, e: Dict[str, Any], bill_alloc: bool) -> None:
    amount = _f(e["amount"])
    le = _sub(v, "LEDGERENTRIES.LIST")
    _sub(le, "LEDGERNAME", xml_text(e["ledger"]))
    _sub(le, "ISDEEMEDPOSITIVE", "Yes" if amount < 0 else "No")
    if e.get("role") == "party":
        _sub(le, "ISPARTYLEDGER", "Yes")
    _sub(le, "AMOUNT", _amt(amount))
    for b in (e.get("bills") or []) if bill_alloc else []:
        ba = _sub(le, "BILLALLOCATIONS.LIST")
        if _s(b.get("ref")):
            _sub(ba, "NAME", xml_text(b["ref"]))
        _sub(ba, "BILLTYPE", b["type"])
        _sub(ba, "AMOUNT", _amt(b["amount"]))


def build_vouchers_xml(vouchers: List[Dict[str, Any]], company: str = "", bill_allocations: bool = True,
                       number_mode: str = "invoice_no") -> Dict[str, Any]:
    """Tally 'Import Data' file for the vouchers. The caller has already removed vouchers that failed `check_voucher`."""
    env, data = _envelope("Vouchers", company)
    grand = 0.0
    for v in vouchers:
        purchase = v["vtype"] in PURCHASE_SIDE
        item_mode = v.get("mode") == "item" and bool(v.get("items"))
        view = "Invoice Voucher View" if item_mode else "Accounting Voucher View"
        msg = _message(data)
        el = _sub(msg, "VOUCHER", VCHTYPE=v["vtype"], ACTION="Create", OBJVIEW=view)
        d = tally_date(v["date"])
        _sub(el, "DATE", d)
        _sub(el, "EFFECTIVEDATE", d)
        _sub(el, "VOUCHERTYPENAME", v["vtype"])
        if number_mode != "auto" and _s(v.get("number")):
            _sub(el, "VOUCHERNUMBER", xml_text(v["number"]))
        if v["vtype"] in GOODS_VOUCHERS:
            if _s(v.get("reference")):
                _sub(el, "REFERENCE", xml_text(v["reference"]))
                _sub(el, "REFERENCEDATE", tally_date(v["reference_date"]) if iso_date(v.get("reference_date")) else d)
            _sub(el, "PARTYLEDGERNAME", xml_text(v["party"]))
            _sub(el, "PARTYNAME", xml_text(v["party"]))
            if not purchase:
                _sub(el, "BASICBUYERNAME", xml_text(v["party"]))
            if v.get("party_gstin"):
                _sub(el, "GSTREGISTRATIONTYPE", "Regular")
                _sub(el, "PARTYGSTIN", v["party_gstin"])
                if state_name(v["party_gstin"]):
                    _sub(el, "STATENAME", state_name(v["party_gstin"]))
            else:
                _sub(el, "GSTREGISTRATIONTYPE", "Unregistered")
            if _s(v.get("pos")):
                _sub(el, "PLACEOFSUPPLY", xml_text(v["pos"]))
            _sub(el, "COUNTRYOFRESIDENCE", "India")
        elif _s(v.get("reference")):
            _sub(el, "REFERENCE", xml_text(v["reference"]))
        _sub(el, "NARRATION", xml_text(v.get("narration")))
        _sub(el, "PERSISTEDVIEW", view)
        _sub(el, "ISINVOICE", "Yes" if item_mode else "No")
        if item_mode:
            for it in v["items"]:
                _inventory_entry(el, it, v["vtype"] in GOODS_DEBITED)
        for e in v["entries"]:
            _ledger_entry(el, e, bill_allocations)
        grand += _f(v.get("total"))
    return {"xml": _to_xml(env), "count": len(vouchers), "total": round(grand, 2)}


def collect_masters(vouchers: List[Dict[str, Any]], party_info: Optional[Dict[str, Dict[str, Any]]] = None,
                    extra_ledgers: Optional[List[Dict[str, Any]]] = None,
                    extra_items: Optional[List[Dict[str, Any]]] = None) -> Dict[str, List[Dict[str, Any]]]:
    """Every ledger, unit and stock item the vouchers use, each once. party_info: name -> {gstin}."""
    party_info = party_info or {}
    ledgers: "OrderedDict[str, Dict[str, Any]]" = OrderedDict()
    units: "OrderedDict[str, None]" = OrderedDict()
    items: "OrderedDict[str, Dict[str, Any]]" = OrderedDict()
    for v in vouchers:
        for e in v["entries"]:
            name = xml_text(e["ledger"])
            if not name or name in ledgers:
                continue
            info = {"name": name, "group": _s(e.get("group")) or "Indirect Expenses"}
            if e.get("duty"):
                info["duty"] = e["duty"]
            if e.get("role") == "party":
                g = _s(party_info.get(name, {}).get("gstin") or v.get("party_gstin")).upper()
                if GSTIN_RE.fullmatch(g):
                    info["gstin"] = g
                info["bill_wise"] = True
            elif e.get("bills"):
                info["bill_wise"] = True
            ledgers[name] = info
        for it in v.get("items") or []:
            units[it["unit"]] = None
            led = xml_text(it["ledger"])
            if led and led not in ledgers:
                ledgers[led] = {"name": led, "group": "Purchase Accounts" if v["vtype"] in PURCHASE_SIDE else "Sales Accounts"}
            items.setdefault(xml_text(it["name"]), {"name": xml_text(it["name"]), "unit": it["unit"],
                                                    "hsn": it.get("hsn", ""), "gst_rate": it.get("gst_rate", 0)})
    for l in extra_ledgers or []:
        ledgers.setdefault(xml_text(l["name"]), {**l, "name": xml_text(l["name"])})
    for it in extra_items or []:
        units[_s(it.get("unit")) or "Nos"] = None
        items.setdefault(xml_text(it["name"]), {**it, "name": xml_text(it["name"])})
    return {"ledgers": list(ledgers.values()), "units": list(units), "items": list(items.values())}


def build_masters_xml(masters: Dict[str, List[Dict[str, Any]]], company: str = "") -> Dict[str, Any]:
    """Tally 'All Masters' import file: units first, then ledgers, then stock items."""
    env, data = _envelope("All Masters", company)
    n = 0
    for u in masters.get("units") or []:
        msg = _message(data)
        el = _sub(msg, "UNIT", NAME=xml_text(u), ACTION="Create")
        _sub(el, "NAME", xml_text(u))
        _sub(el, "ISSIMPLEUNIT", "Yes")
        n += 1
    for l in masters.get("ledgers") or []:
        msg = _message(data)
        el = _sub(msg, "LEDGER", NAME=l["name"], ACTION="Create")
        names = _sub(el, "LANGUAGENAME.LIST")
        _sub(_sub(names, "NAME.LIST", TYPE="String"), "NAME", l["name"])
        _sub(names, "LANGUAGEID", "1033")
        _sub(el, "PARENT", l["group"])
        if l.get("duty"):
            _sub(el, "TAXTYPE", "GST")
            _sub(el, "GSTDUTYHEAD", l["duty"])
        if l.get("bill_wise"):
            _sub(el, "ISBILLWISEON", "Yes")
        if l.get("gstin"):
            _sub(el, "GSTREGISTRATIONTYPE", "Regular")
            _sub(el, "PARTYGSTIN", l["gstin"])
            if state_name(l["gstin"]):
                _sub(el, "LEDSTATENAME", state_name(l["gstin"]))
            _sub(el, "COUNTRYOFRESIDENCE", "India")
        elif l.get("bill_wise"):
            _sub(el, "GSTREGISTRATIONTYPE", "Unregistered")
        n += 1
    for it in masters.get("items") or []:
        msg = _message(data)
        el = _sub(msg, "STOCKITEM", NAME=it["name"], ACTION="Create")
        names = _sub(el, "LANGUAGENAME.LIST")
        _sub(_sub(names, "NAME.LIST", TYPE="String"), "NAME", it["name"])
        _sub(names, "LANGUAGEID", "1033")
        _sub(el, "BASEUNITS", xml_text(it.get("unit")) or "Nos")
        n += 1
    return {"xml": _to_xml(env), "count": n}


def split_for_files(vouchers: List[Dict[str, Any]], size: int = VOUCHERS_PER_FILE) -> List[List[Dict[str, Any]]]:
    return [vouchers[i:i + size] for i in range(0, len(vouchers), size)] or [[]]


# ---------------------------------------------------------------------------- reading it back (self-check)


def verify_xml(xml: str, expect_vouchers: Optional[int] = None) -> List[str]:
    """Parse a file we wrote and look for what Tally would reject. Returns problems (empty = clean)."""
    problems: List[str] = []
    try:
        root = DET.fromstring(xml.encode("utf-8"))
    except ET.ParseError as exc:
        return [f"The file is not well-formed XML: {exc}"]
    report = root.findtext("./BODY/IMPORTDATA/REQUESTDESC/REPORTNAME")
    if report not in ("Vouchers", "All Masters"):
        problems.append(f"Unexpected report name {report!r}.")
    vs = root.findall(".//VOUCHER")
    if expect_vouchers is not None and len(vs) != expect_vouchers:
        problems.append(f"Expected {expect_vouchers} vouchers but the file holds {len(vs)}.")
    for v in vs:
        label = f"{v.findtext('VOUCHERTYPENAME')} {v.findtext('VOUCHERNUMBER') or ''} {v.findtext('DATE')}".strip()
        if not re.fullmatch(r"\d{8}", v.findtext("DATE") or ""):
            problems.append(f"{label}: date is not in Tally's YYYYMMDD form.")
        net = 0.0
        for amt in v.findall("./LEDGERENTRIES.LIST/AMOUNT") + v.findall("./ALLINVENTORYENTRIES.LIST/ACCOUNTINGALLOCATIONS.LIST/AMOUNT"):
            net += float(amt.text or 0)
        if abs(net) > 0.005:
            problems.append(f"{label}: lines add up to {net:.2f}, not 0.00.")
        for le in v.findall("./LEDGERENTRIES.LIST"):
            amt = float(le.findtext("AMOUNT") or 0)
            flag = le.findtext("ISDEEMEDPOSITIVE")
            bills = [float(x.text or 0) for x in le.findall("./BILLALLOCATIONS.LIST/AMOUNT")]
            if bills and abs(sum(bills) - amt) > 0.005:
                problems.append(f"{label}: the bills of {le.findtext('LEDGERNAME')} add up to {sum(bills):.2f}, not {amt:.2f}.")
            if (amt < 0) != (flag == "Yes"):
                problems.append(f"{label}: {le.findtext('LEDGERNAME')} has a sign that does not match its Dr/Cr flag.")
    return problems


# ---------------------------------------------------------------------------- register workbook


def build_register_xlsx(vouchers: List[Dict[str, Any]], meta: Optional[Dict[str, Any]] = None) -> bytes:
    """Excel register: one sheet of vouchers, one of every ledger line. For reading and filing, not for Tally import."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    meta = meta or {}
    wb = Workbook()
    head_fill, head_font = PatternFill("solid", fgColor="0D3B66"), Font(bold=True, color="FFFFFF")
    thin = Side(style="thin", color="D0D5DD")
    box = Border(left=thin, right=thin, top=thin, bottom=thin)
    money = "#,##0.00;[Red]-#,##0.00"

    def header(ws, row: int, cols: List[Tuple[str, float]]) -> None:
        for c, (h, w) in enumerate(cols, 1):
            cell = ws.cell(row=row, column=c, value=h)
            cell.fill, cell.font, cell.border = head_fill, head_font, box
            cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            ws.column_dimensions[get_column_letter(c)].width = w

    ws = wb.active
    ws.title = "Vouchers"
    ws["A1"] = meta.get("title") or "Databridge register"
    ws["A1"].font = Font(bold=True, size=14)
    ws["A2"] = f"{meta.get('client') or ''}  {meta.get('fy') or ''}  ·  {len(vouchers)} voucher(s)  ·  made {datetime.now().strftime('%d-%b-%Y %H:%M')}"
    header(ws, 4, [("#", 5), ("Date", 12), ("Type", 11), ("Number", 18), ("Party / Ledger", 34), ("Party GSTIN", 18),
                   ("Amount", 15), ("Narration", 50)])
    for i, v in enumerate(vouchers, 1):
        row = [i, iso_date(v["date"]) or v["date"], v["vtype"], v.get("number") or "", v.get("party") or "",
               v.get("party_gstin") or "", r2(v.get("total")), v.get("narration") or ""]
        for c, val in enumerate(row, 1):
            cell = ws.cell(row=4 + i, column=c, value=val)
            cell.border = box
            if c == 2:
                cell.number_format = "DD-MMM-YYYY"
            if c == 7:
                cell.number_format = money
    last = 4 + len(vouchers)
    if vouchers:
        ws.cell(row=last + 1, column=5, value="TOTAL").font = Font(bold=True)
        t = ws.cell(row=last + 1, column=7, value=f"=SUBTOTAL(109,G5:G{last})")
        t.font, t.number_format = Font(bold=True), money
        ws.auto_filter.ref = f"A4:H{last}"
    ws.freeze_panes = "A5"

    wl = wb.create_sheet("Ledger lines")
    header(wl, 1, [("Date", 12), ("Type", 11), ("Number", 18), ("Ledger", 34), ("Debit", 15), ("Credit", 15), ("Narration", 50)])
    r = 2
    for v in vouchers:
        for e in flat_lines(v):
            amt = _f(e["amount"])
            vals = [iso_date(v["date"]) or v["date"], v["vtype"], v.get("number") or "", e["ledger"],
                    -amt if amt < 0 else None, amt if amt > 0 else None, v.get("narration") or ""]
            for c, val in enumerate(vals, 1):
                cell = wl.cell(row=r, column=c, value=val)
                cell.border = box
                if c == 1:
                    cell.number_format = "DD-MMM-YYYY"
                if c in (5, 6):
                    cell.number_format = money
            r += 1
        for it in v.get("items") or []:
            wl.cell(row=r, column=4, value=f"      item: {it['name']} ({it['qty']:g} {it['unit']} @ {it['rate']:,.2f}) = {it['amount']:,.2f}")
            r += 1
    wl.freeze_panes = "A2"
    out = BytesIO()
    wb.save(out)
    return out.getvalue()
