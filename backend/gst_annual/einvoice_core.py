"""GST Sphere — e-invoice core (no database, no network).

Free route, no GSP: the app builds the IRP *bulk upload* JSON (schema INV-01 v1.1, the format the e-invoice
portal's Bulk Upload and its Bulk Generation Tool use), the user uploads it on einvoice1.gst.gov.in with their
own login (captcha/OTP stay with the user), and the portal's result Excel or the signed e-invoice JSON is
imported back so each invoice gets its IRN, Ack No/Date and signed QR.

Everything here is pure functions so it can be tested without a server:
    compute_items / totals       amounts exactly as the IRP checks them (±1 rupee tolerance)
    validate                     the IRP's rejections caught before upload
    to_irp_json                  internal document -> INV-01 v1.1 request object
    excel_template / parse_excel Tally-style sales sheet (one row per item) -> documents
    from_finix                   a Finix sales invoice -> document
    parse_results                portal result Excel / CSV / signed JSON / ZIP -> IRN rows
    decode_jwt / verify_jwt / qr_details   signed QR & signed invoice (JWT, RS256) reading and checking
"""
from __future__ import annotations

import base64
import csv
import io
import json
import re
import zipfile
from datetime import date, datetime, timedelta
from typing import Any, Dict, Iterable, List, Optional, Tuple

from . import parsers as P

# ── reference data ───────────────────────────────────────────────────────────

DOC_TYPES = {"INV": "Tax Invoice", "CRN": "Credit Note", "DBN": "Debit Note"}
SUPPLY_TYPES = {"B2B": "B2B", "SEZWP": "SEZ with payment", "SEZWOP": "SEZ without payment",
                "EXPWP": "Export with payment", "EXPWOP": "Export without payment", "DEXP": "Deemed export"}
# GST slab rates the IRP accepts (40% added with the September 2025 rate rationalisation).
GST_RATES = {0.0, 0.1, 0.25, 1.0, 1.5, 3.0, 5.0, 6.0, 7.5, 12.0, 18.0, 28.0, 40.0}
# NIC unit quantity codes (UQC).
UQC = {"BAG", "BAL", "BDL", "BKL", "BOU", "BOX", "BTL", "BUN", "CAN", "CBM", "CCM", "CMS", "CTN", "DOZ", "DRM", "GGK",
       "GMS", "GRS", "GYD", "KGS", "KLR", "KME", "LTR", "MLT", "MTR", "MTS", "NOS", "OTH", "PAC", "PCS", "PRS", "QTL",
       "ROL", "SET", "SQF", "SQM", "SQY", "TBS", "TGM", "THD", "TON", "TUB", "UGS", "UNT", "YDS"}
UNIT_ALIASES = {"NO": "NOS", "NUMBER": "NOS", "NUMBERS": "NOS", "PC": "PCS", "PIECE": "PCS", "PIECES": "PCS",
                "KG": "KGS", "KGS.": "KGS", "KILOGRAM": "KGS", "GM": "GMS", "GRAM": "GMS", "GRAMS": "GMS", "LITRE": "LTR",
                "LITER": "LTR", "LTRS": "LTR", "L": "LTR", "ML": "MLT", "MTR.": "MTR", "METER": "MTR", "METRE": "MTR",
                "M": "MTR", "BOXES": "BOX", "SETS": "SET", "UNIT": "UNT", "UNITS": "UNT", "DOZEN": "DOZ", "TONNE": "TON",
                "SQ FT": "SQF", "SQFT": "SQF", "SQ M": "SQM", "SQMT": "SQM", "PAIR": "PRS", "PAIRS": "PRS",
                "SERVICE": "OTH", "SERVICES": "OTH", "HRS": "OTH", "HOURS": "OTH", "JOB": "OTH", "LS": "OTH", "LOT": "OTH"}
DOC_NO_RE = re.compile(r"^[A-Za-z1-9][A-Za-z0-9/-]{0,15}$")
TOL = 1.0          # the IRP allows ±1 rupee on item and invoice arithmetic
MAX_ROUND_OFF = 99.99
MAX_ITEMS = 1000
EXPORT_STATE = "96"


def r2(v: Any) -> float:
    return round(P.num(v) + 0.0, 2)


def r3(v: Any) -> float:
    return round(P.num(v) + 0.0, 3)


def yn(v: Any, default: str = "N") -> str:
    s = str(v or "").strip().upper()
    if s in ("Y", "YES", "TRUE", "1"):
        return "Y"
    if s in ("N", "NO", "FALSE", "0"):
        return "N"
    return default


def state_of_gstin(g: str) -> str:
    g = P.clean_gstin(g)
    return g[:2] if len(g) >= 2 and g[:2].isdigit() else ""


def split_address(text: Any, state_code: str = "") -> Dict[str, str]:
    """One-line address ('1 B, City Square, Adajan, Surat, SURAT, Gujarat, India, 395009, Gujarat') ->
    addr1/addr2 (≤100 chars each, as the IRP allows), city (the last place before state/country/pincode)
    and the pincode written in it. Repeats, state names and 'India' are dropped."""
    states = {v.lower() for v in P.STATE_CODES.values()}
    parts = [p.strip(" .") for p in re.split(r"[,\n]+", str(text or "")) if p.strip(" .")]
    pin = ""
    keep: List[str] = []
    for p in parts:
        low = p.lower()
        if re.fullmatch(r"\d{6}", p.replace(" ", "")):
            pin = pin or p.replace(" ", "")
            continue
        if low in states or low in ("india", "bharat"):
            continue
        if keep and keep[-1].lower() == low:
            continue
        keep.append(p)
    city = ""
    if len(keep) >= 2 and len(keep[-1]) <= 40 and not re.search(r"\d", keep[-1]):
        city = keep.pop()
    line = ", ".join(keep)
    if len(line) <= 100:
        a1, a2 = line, ""
    else:
        cut = line.rfind(", ", 0, 100)
        cut = cut if cut > 0 else 100
        a1, a2 = line[:cut], line[cut:].lstrip(", ")[:100]
    return {"addr1": a1, "addr2": a2, "loc": city, "pin": pin}


def pin_str(v: Any) -> str:
    s = re.sub(r"\D", "", str(v or "").split(".")[0])
    return s if len(s) == 6 else ""


def norm_unit(v: Any) -> str:
    s = str(v or "").strip().upper()
    if not s:
        return ""
    return s if s in UQC else UNIT_ALIASES.get(s, "")


def norm_rate(v: Any) -> float:
    s = str(v if v is not None else "").replace("%", "").strip()
    return round(P.num(s), 3)


def is_export(sup_typ: str) -> bool:
    return sup_typ in ("EXPWP", "EXPWOP")


def without_payment(sup_typ: str) -> bool:
    return sup_typ in ("SEZWOP", "EXPWOP")


def intra_state(doc: dict) -> bool:
    """CGST+SGST when the place of supply is the supplier's own state (B2B / deemed export), else IGST."""
    if doc.get("sup_typ") not in ("B2B", "DEXP"):
        return False
    if doc.get("igst_on_intra") == "Y":
        return False
    seller = (doc.get("seller") or {}).get("stcd") or state_of_gstin((doc.get("seller") or {}).get("gstin"))
    pos = (doc.get("buyer") or {}).get("pos")
    return bool(seller) and seller == pos


# ── amounts ──────────────────────────────────────────────────────────────────


def compute_items(doc: dict) -> None:
    """Fill every item's amounts the way the IRP recomputes them. Amounts given in the source (e.g. tax as
    printed on the bill) are kept when they are within the IRP's ±1 tolerance, so a document matches the
    printed invoice exactly; otherwise they are recomputed."""
    intra = intra_state(doc)
    wop = without_payment(doc.get("sup_typ", "B2B"))
    for i, it in enumerate(doc.get("items") or [], 1):
        it["sl"] = str(i)
        qty = r3(it.get("qty") if it.get("qty") not in (None, "") else 1)
        price = r3(it.get("unit_price"))
        tot = r2(it.get("tot_amt")) if it.get("tot_amt") not in (None, "") else r2(qty * price)
        if price == 0 and qty and tot:
            price = r3(tot / qty)
        disc = r2(it.get("discount"))
        ass = r2(it.get("ass_amt")) if it.get("ass_amt") not in (None, "") else r2(tot - disc)
        if it.get("ass_amt") not in (None, "") and it.get("discount") in (None, ""):
            disc = r2(tot - ass)
        rate = norm_rate(it.get("gst_rate"))
        tax = 0.0 if wop else ass * rate / 100

        def keep(key: str, calc: float) -> float:
            given = it.get(key)
            if given not in (None, "") and abs(P.num(given) - calc) <= TOL:
                return r2(given)
            return r2(calc)

        if intra:
            cg = keep("cgst", tax / 2)
            sg = keep("sgst", tax / 2)
            ig = 0.0
        else:
            cg = sg = 0.0
            ig = keep("igst", tax)
        ces_rt = norm_rate(it.get("cess_rate"))
        ces = keep("cess", ass * ces_rt / 100)
        oth = r2(it.get("oth_chrg"))
        it.update(qty=qty, unit_price=price, tot_amt=tot, discount=disc, ass_amt=ass, gst_rate=rate,
                  cgst=cg, sgst=sg, igst=ig, cess_rate=ces_rt, cess=ces, oth_chrg=oth,
                  tot_item_val=r2(ass + cg + sg + ig + ces + oth))


def totals(doc: dict, target_total: Optional[float] = None) -> dict:
    items = doc.get("items") or []
    t = {"ass_val": r2(sum(i["ass_amt"] for i in items)), "cgst": r2(sum(i["cgst"] for i in items)),
         "sgst": r2(sum(i["sgst"] for i in items)), "igst": r2(sum(i["igst"] for i in items)),
         "cess": r2(sum(i["cess"] for i in items)), "oth_chrg": r2(doc.get("oth_chrg")),
         "discount": r2(doc.get("discount")), "rnd_off": r2(doc.get("rnd_off"))}
    items_total = r2(sum(i["tot_item_val"] for i in items))
    base = r2(items_total + t["oth_chrg"] - t["discount"])
    if target_total is not None:  # take the invoice's own grand total; the gap becomes round-off
        t["rnd_off"] = r2(target_total - base)
    t["tot_inv_val"] = r2(base + t["rnd_off"])
    doc["totals"] = t
    return t


# ── validation ───────────────────────────────────────────────────────────────


def _iso(d: str) -> Optional[date]:
    try:
        return date.fromisoformat(str(d)[:10])
    except Exception:
        return None


def validate(doc: dict, today: Optional[date] = None, aato_band: str = "") -> Tuple[List[str], List[str]]:
    """Errors the IRP would reject, and warnings worth a look. *aato_band* is the seller's turnover band
    ('below5', '5to10', '10plus'); '10plus' turns on the 30-day reporting block."""
    today = today or date.today()
    err: List[str] = []
    warn: List[str] = []
    s = doc.get("seller") or {}
    b = doc.get("buyer") or {}
    sup = doc.get("sup_typ") or "B2B"

    if doc.get("doc_type") not in DOC_TYPES:
        err.append("Document type must be INV (invoice), CRN (credit note) or DBN (debit note).")
    no = str(doc.get("doc_no") or "")
    if not DOC_NO_RE.match(no):
        err.append(f"Document number '{no}' is not accepted: 1–16 characters, letters, digits, / and - only, "
                   "and it cannot start with 0, / or -.")
    d = _iso(doc.get("doc_date"))
    if not d:
        err.append("Document date is missing or not a date.")
    else:
        if d > today:
            err.append("Document date is in the future.")
        age = (today - d).days
        if aato_band == "10plus":
            if age > 30:
                err.append(f"Invoice is {age} days old. For turnover of ₹10 crore and above the IRP blocks reporting "
                           "after 30 days from the invoice date.")
            elif age >= 25:
                warn.append(f"Only {30 - age} day(s) left to report (30-day limit for turnover ₹10 crore and above).")
    if sup not in SUPPLY_TYPES:
        err.append(f"Supply type '{sup}' is not valid.")

    # seller
    if not P.gstin_ok(s.get("gstin")):
        err.append("Supplier GSTIN is missing or invalid.")
    for key, label in (("lgl_nm", "legal name"), ("addr1", "address"), ("loc", "city/location")):
        if not str(s.get(key) or "").strip():
            err.append(f"Supplier {label} is missing.")
        elif not party_text("seller", key, s.get(key)):
            err.append(f"Supplier {label} '{_txt(s.get(key))}' is too short — the IRP needs at least "
                       f"{PARTY_LIMITS['seller'][key][0]} characters.")
    if not pin_str(s.get("pin")):
        err.append("Supplier pincode must be 6 digits.")
    if s.get("stcd") and s.get("gstin") and s.get("stcd") != state_of_gstin(s.get("gstin")):
        err.append("Supplier state code does not match the first two digits of the supplier GSTIN.")

    # buyer
    if is_export(sup):
        if b.get("gstin") not in ("URP", "", None):
            warn.append("Export invoices use 'URP' as buyer GSTIN — it will be sent as URP.")
        if b.get("pos") != EXPORT_STATE:
            err.append("Place of supply for an export must be 96 (Other Country).")
    else:
        if not P.gstin_ok(b.get("gstin")):
            err.append("Buyer GSTIN is missing or invalid (B2C invoices are not e-invoiced).")
        elif P.clean_gstin(b.get("gstin")) == P.clean_gstin(s.get("gstin")):
            err.append("Buyer GSTIN cannot be the same as the supplier GSTIN.")
        if not b.get("pos") or b.get("pos") not in P.STATE_CODES:
            err.append("Place of supply (state code) is missing or invalid.")
        if not pin_str(b.get("pin")):
            err.append("Buyer pincode must be 6 digits.")
    for key, label in (("lgl_nm", "legal name"), ("addr1", "address"), ("loc", "city/location")):
        if not str(b.get(key) or "").strip():
            err.append(f"Buyer {label} is missing.")
        elif not party_text("buyer", key, b.get(key)):
            err.append(f"Buyer {label} '{_txt(b.get(key))}' is too short — the IRP needs at least "
                       f"{PARTY_LIMITS['buyer'][key][0]} characters.")
    for party, who, rec in (("seller", "Supplier", s), ("buyer", "Buyer", b)):
        for key, label in (("trd_nm", "trade name"), ("addr2", "address line 2")):
            raw = _txt(rec.get(key))
            if raw and not party_text(party, key, raw):
                warn.append(f"{who} {label} '{raw}' is shorter than 3 characters, so it is left out of the JSON.")

    # items
    items = doc.get("items") or []
    if not items:
        err.append("The invoice has no items.")
    if len(items) > MAX_ITEMS:
        err.append(f"The IRP accepts at most {MAX_ITEMS} items per invoice.")
    for it in items:
        tag = f"Item {it.get('sl')}"
        hsn = re.sub(r"\D", "", str(it.get("hsn") or ""))
        if len(hsn) not in (4, 6, 8):
            err.append(f"{tag}: HSN/SAC must be 4, 6 or 8 digits.")
        elif hsn.startswith("99") and it.get("is_service") != "Y":
            err.append(f"{tag}: SAC {hsn} is a service code — mark the item as a service.")
        elif len(hsn) == 4:
            warn.append(f"{tag}: 6-digit HSN is required once turnover exceeds ₹5 crore.")
        if 0 < len(str(it.get("desc") or "").strip()) < 3:
            warn.append(f"{tag}: description shorter than 3 characters is left out of the JSON.")
        if it.get("gst_rate") not in GST_RATES:
            err.append(f"{tag}: GST rate {it.get('gst_rate')}% is not a GST slab.")
        if it.get("is_service") != "Y" and not it.get("unit"):
            err.append(f"{tag}: unit is missing or not a GST unit code (e.g. NOS, PCS, KGS).")
        if it.get("ass_amt", 0) < 0:
            err.append(f"{tag}: taxable value cannot be negative.")
        if abs(it["tot_amt"] - it["qty"] * it["unit_price"]) > TOL:
            err.append(f"{tag}: total amount ≠ quantity × unit price.")
        if abs(it["ass_amt"] - (it["tot_amt"] - it["discount"])) > TOL:
            err.append(f"{tag}: taxable value ≠ total − discount.")
    t = doc.get("totals") or {}
    if t:
        if abs(t.get("rnd_off", 0)) > MAX_ROUND_OFF:
            err.append(f"Round-off of ₹{t['rnd_off']:.2f} is too large (the IRP allows up to ±₹99.99) — "
                       "the invoice total does not match its items.")
        if t.get("tot_inv_val", 0) <= 0 and doc.get("doc_type") == "INV":
            err.append("Invoice value must be more than zero.")
    return err, warn


# ── IRP request (INV-01 v1.1) ────────────────────────────────────────────────


def _dmy(iso: str) -> str:
    d = _iso(iso)
    return d.strftime("%d/%m/%Y") if d else ""


def _clean(d: Dict[str, Any]) -> Dict[str, Any]:
    return {k: v for k, v in d.items() if v not in (None, "")}


# INV-01 v1.1 length rules for party text. Optional fields outside their range are left out (the IRP rejects
# e.g. a 2-letter Trade Name with "must be a string with a minimum length of 3"); required ones are checked in
# validate() so the invoice shows "Needs fixing" before any JSON is made.
PARTY_LIMITS = {
    "seller": {"lgl_nm": (3, 100), "trd_nm": (3, 100), "addr1": (1, 100), "addr2": (3, 100), "loc": (3, 50),
               "ph": (6, 12), "em": (6, 100)},
    "buyer": {"lgl_nm": (3, 100), "trd_nm": (3, 100), "addr1": (1, 100), "addr2": (3, 100), "loc": (3, 100),
              "ph": (6, 12), "em": (6, 100)},
}
_CTRL = re.compile(r"[\x00-\x1f\x7f]")


def _txt(v: Any) -> str:
    return " ".join(_CTRL.sub(" ", str(v or "")).split())


def party_text(party: str, key: str, value: Any) -> str:
    """The value as the IRP schema accepts it, or "" (left out) when an optional field is too short."""
    lo, hi = PARTY_LIMITS[party][key]
    if key == "ph":
        t = re.sub(r"\D", "", str(value or ""))[:hi]
    elif key == "em":
        t = _txt(value).replace(" ", "")[:hi]
        if t and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", t):
            return ""
    else:
        t = _txt(value)[:hi].strip()
    return t if len(t) >= lo else ""


def to_irp_json(doc: dict) -> dict:
    s = doc.get("seller") or {}
    b = doc.get("buyer") or {}
    sup = doc.get("sup_typ") or "B2B"
    exp = is_export(sup)
    t = doc.get("totals") or totals(doc)
    out: Dict[str, Any] = {
        "Version": "1.1",
        "TranDtls": _clean({"TaxSch": "GST", "SupTyp": sup, "RegRev": doc.get("reg_rev") or "N",
                            "IgstOnIntra": doc.get("igst_on_intra") or "N"}),
        "DocDtls": {"Typ": doc["doc_type"], "No": str(doc["doc_no"]).upper(), "Dt": _dmy(doc["doc_date"])},
        "SellerDtls": _clean({"Gstin": P.clean_gstin(s.get("gstin")), "LglNm": party_text("seller", "lgl_nm", s.get("lgl_nm")),
                              "TrdNm": party_text("seller", "trd_nm", s.get("trd_nm")),
                              "Addr1": party_text("seller", "addr1", s.get("addr1")),
                              "Addr2": party_text("seller", "addr2", s.get("addr2")),
                              "Loc": party_text("seller", "loc", s.get("loc")),
                              "Pin": int(pin_str(s.get("pin")) or 0) or None,
                              "Stcd": s.get("stcd") or state_of_gstin(s.get("gstin")),
                              "Ph": party_text("seller", "ph", s.get("ph")), "Em": party_text("seller", "em", s.get("em"))}),
        "BuyerDtls": _clean({"Gstin": "URP" if exp else P.clean_gstin(b.get("gstin")),
                             "LglNm": party_text("buyer", "lgl_nm", b.get("lgl_nm")),
                             "TrdNm": party_text("buyer", "trd_nm", b.get("trd_nm")),
                             "Pos": EXPORT_STATE if exp else b.get("pos"),
                             "Addr1": party_text("buyer", "addr1", b.get("addr1")),
                             "Addr2": party_text("buyer", "addr2", b.get("addr2")),
                             "Loc": party_text("buyer", "loc", b.get("loc")),
                             "Pin": 999999 if exp else (int(pin_str(b.get("pin")) or 0) or None),
                             "Stcd": EXPORT_STATE if exp else (b.get("stcd") or state_of_gstin(b.get("gstin"))),
                             "Ph": party_text("buyer", "ph", b.get("ph")), "Em": party_text("buyer", "em", b.get("em"))}),
        "ItemList": [],
        "ValDtls": {"AssVal": t["ass_val"], "CgstVal": t["cgst"], "SgstVal": t["sgst"], "IgstVal": t["igst"],
                    "CesVal": t["cess"], "StCesVal": 0, "Discount": t["discount"], "OthChrg": t["oth_chrg"],
                    "RndOffAmt": t["rnd_off"], "TotInvVal": t["tot_inv_val"]},
    }
    for it in doc.get("items") or []:
        row = {"SlNo": it["sl"], "PrdDesc": (it.get("desc") or "")[:300], "IsServc": it.get("is_service") or "N",
               "HsnCd": re.sub(r"\D", "", str(it.get("hsn") or "")), "Qty": it["qty"], "FreeQty": 0,
               "UnitPrice": it["unit_price"], "TotAmt": it["tot_amt"], "Discount": it["discount"], "PreTaxVal": 0,
               "AssAmt": it["ass_amt"], "GstRt": it["gst_rate"], "IgstAmt": it["igst"], "CgstAmt": it["cgst"],
               "SgstAmt": it["sgst"], "CesRt": it["cess_rate"], "CesAmt": it["cess"], "CesNonAdvlAmt": 0,
               "StateCesRt": 0, "StateCesAmt": 0, "StateCesNonAdvlAmt": 0, "OthChrg": it["oth_chrg"],
               "TotItemVal": it["tot_item_val"]}
        if it.get("unit"):
            row["Unit"] = it["unit"]
        if len(row["PrdDesc"].strip()) < 3:  # optional in INV-01, but 3-300 characters when present
            row.pop("PrdDesc")
        out["ItemList"].append(row)
    if exp and doc.get("export"):
        e = doc["export"]
        out["ExpDtls"] = _clean({"ShipBNo": e.get("ship_bill_no"), "ShipBDt": _dmy(e.get("ship_bill_date") or ""),
                                 "Port": e.get("port"), "ForCur": e.get("currency"), "CntCode": e.get("country")})
    return out


# ── Excel template & import (Tally-style sales register, one row per item) ──

TEMPLATE_COLUMNS = [
    ("Document Type", "INV / CRN / DBN"), ("Document No", "Max 16 chars, A-Z 0-9 / -"), ("Document Date", "DD-MM-YYYY"),
    ("Supply Type", "B2B / SEZWP / SEZWOP / EXPWP / EXPWOP / DEXP"), ("Reverse Charge", "Y / N"),
    ("Buyer GSTIN", "Blank for exports"), ("Buyer Legal Name", "Filled from Clients / GSTIN if blank"),
    ("Buyer Address", ""), ("Buyer City", ""), ("Buyer Pincode", "6 digits"),
    ("Place of Supply", "State code e.g. 24 (from GSTIN if blank)"), ("Item Description", ""), ("HSN/SAC", "4/6/8 digits"),
    ("Is Service", "Y / N (SAC 99… = Y)"), ("Quantity", ""), ("Unit", "NOS / PCS / KGS … (blank for services)"),
    ("Unit Price", "Before tax"), ("Discount", "Item discount amount"), ("GST Rate", "e.g. 18"), ("Cess Rate", "Optional"),
    ("Other Charges", "Item-level, optional"), ("Invoice Total", "Optional — difference goes to round-off"),
]
_HEAD_ALIASES = {
    "doc_type": ["document type", "doc type", "type of document", "voucher type", "invoice type"],
    "doc_no": ["document no", "document number", "doc no", "invoice no", "invoice number", "bill no", "voucher no"],
    "doc_date": ["document date", "doc date", "invoice date", "date", "bill date", "voucher date"],
    "sup_typ": ["supply type", "type of supply", "sup typ"],
    "reg_rev": ["reverse charge", "rcm", "reverse charge y n"],
    "buyer_gstin": ["buyer gstin", "party gstin", "customer gstin", "gstin uin of recipient", "gstin of buyer", "gstin"],
    "buyer_name": ["buyer legal name", "buyer name", "party name", "customer name", "receiver name", "legal name", "particulars"],
    "buyer_addr": ["buyer address", "address", "party address", "customer address"],
    "buyer_city": ["buyer city", "city", "location", "place"],
    "buyer_pin": ["buyer pincode", "pincode", "pin code", "pin"],
    "pos": ["place of supply", "pos", "state code"],
    "desc": ["item description", "description", "item name", "product", "name of item", "stock item"],
    "hsn": ["hsn sac", "hsn", "sac", "hsn code", "hsn sac code"],
    "is_service": ["is service", "service y n", "is servc"],
    "qty": ["quantity", "qty"],
    "unit": ["unit", "uqc", "uom"],
    "unit_price": ["unit price", "rate", "price"],
    "discount": ["discount", "discount amount"],
    "ass_amt": ["taxable value", "assessable value", "taxable amount"],
    "gst_rate": ["gst rate", "tax rate", "gst", "rate of tax", "igst rate"],
    "cess_rate": ["cess rate", "cess"],
    "oth_chrg": ["other charges"],
    "inv_total": ["invoice total", "invoice value", "total invoice value", "grand total"],
}


def _hkey(h: Any) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(h or "").lower()).strip()


def excel_template() -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill

    wb = Workbook()
    ws = wb.active
    ws.title = "E-Invoices"
    ws.append([c for c, _ in TEMPLATE_COLUMNS])
    ws.append([h for _, h in TEMPLATE_COLUMNS])
    ws.append(["INV", "INV/001", date.today().strftime("%d-%m-%Y"), "B2B", "N", "24AAACX1234B1Z2", "", "", "", "",
               "", "Professional services", "998231", "Y", 1, "", 10000, 0, 18, 0, 0, ""])
    for c in ws[1]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor="0D3B66")
        c.alignment = Alignment(wrap_text=True, vertical="center")
    for c in ws[2]:
        c.font = Font(italic=True, color="64748B", size=9)
    for i, (col, _) in enumerate(TEMPLATE_COLUMNS, 1):
        ws.column_dimensions[ws.cell(1, i).column_letter].width = max(14, len(col) + 4)
    ws.freeze_panes = "A3"
    notes = wb.create_sheet("How to fill")
    for line in (
        "One row per item. Rows with the same Document Type + Document No + Date form one invoice.",
        "Row 2 is help text and is ignored. Delete the sample row in row 3.",
        "Buyer name, address, city, pincode and place of supply are filled from your Clients master (by GSTIN) when left blank.",
        "Credit / debit notes: Document Type CRN / DBN.",
        "Invoice Total (optional): the printed grand total. Any small difference to the items is sent as round-off (max ±99.99).",
    ):
        notes.append([line])
    notes.column_dimensions["A"].width = 120
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _rows(filename: str, content: bytes) -> List[List[Any]]:
    name = (filename or "").lower()
    if name.endswith(".csv") or (not name.endswith((".xlsx", ".xlsm", ".xls")) and b"," in content[:2000]
                                 and not content[:2] == b"PK"):
        text = content.decode("utf-8-sig", errors="replace")
        return [list(r) for r in csv.reader(io.StringIO(text))]
    sheets = P._sheets(content, filename or "upload.xlsx")
    best: List[List[Any]] = []
    for _name, rows in sheets:  # the sheet whose header looks most like an invoice register
        hi, cols = _find_header(rows)
        if hi >= 0 and len(cols) > len(_find_header(best)[1] if best else {}):
            best = rows
    return best or (sheets[0][1] if sheets else [])


def _find_header(rows: List[List[Any]]) -> Tuple[int, Dict[str, int]]:
    best = (-1, {})
    for ri, row in enumerate(rows[:20]):
        keys = [_hkey(c) for c in row]
        cols: Dict[str, int] = {}
        for field, aliases in _HEAD_ALIASES.items():
            for alias in aliases:
                if alias in keys:
                    cols.setdefault(field, keys.index(alias))
                    break
        if "doc_no" in cols and ("hsn" in cols or "unit_price" in cols or "ass_amt" in cols) and len(cols) > len(best[1]):
            best = (ri, cols)
    return best


GSTIN_RE = re.compile(r"\b(\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z])\b")


def _g1_header(rows: List[List[Any]]) -> Tuple[int, List[str]]:
    """Header row of a billing software's 'GSTR1 details' report (one row per invoice, then one row per HSN)."""
    for ri, row in enumerate(rows[:40]):
        keys = [_hkey(c) for c in row]
        if ("taxable amount" in keys and "hsn code" in keys and any(k.startswith("invoice no") for k in keys)
                and any(k.startswith("local") for k in keys)):
            return ri, keys
    return -1, []


def parse_gstr1_detail(rows: List[List[Any]], default_unit: str = "NOS") -> Tuple[List[dict], List[str], dict]:
    """'GSTR1 DETAILS FOR THE PERIOD' report (Marg-style): sections B2B / B2C / … / Less: Credit/Debit Note.
    Invoice row: S.No, party, GSTIN, date, invoice no, invoice value, Local/Central, type, first HSN line;
    following rows without S.No are more HSN lines. SGST/CGST/IGST each span two columns (%age, Amount).
    B2B -> INV, credit/debit section -> CRN; B2C, nil-rated and other sections are not e-invoiced."""
    hi, keys = _g1_header(rows)
    meta: Dict[str, Any] = {"format": "gstr1_detail", "seller_gstin": "", "seller_name": "", "skipped": {}}
    for row in rows[:hi]:
        for c in row:
            m = GSTIN_RE.search(str(c or "").upper())
            if m and not meta["seller_gstin"]:
                meta["seller_gstin"] = m.group(1)
            elif str(c or "").strip() and not meta["seller_name"] and "gstr" not in str(c).lower():
                meta["seller_name"] = str(c).strip()

    def col(*names: str) -> int:
        for n in names:
            for i, k in enumerate(keys):
                if k == n or k.startswith(n):
                    return i
        return -1

    c_sno, c_name, c_gstin = col("s no", "sno", "sr no"), col("desc", "party", "particulars"), col("gstin")
    c_date, c_no, c_val = col("invoice date"), col("invoice no"), col("invoice value")
    c_loc, c_hsn, c_qty, c_tax = col("local"), col("hsn code"), col("quantity", "qty"), col("taxable amount")
    c_sg, c_cg, c_ig, c_cess = col("sgst"), col("cgst"), col("igst"), col("cess")
    unit = norm_unit(default_unit) or "NOS"

    def at(row: List[Any], i: int) -> Any:
        return row[i] if 0 <= i < len(row) else None

    docs: List[dict] = []
    problems: List[str] = []
    section, typ, cur = "", None, None
    default_unit_used = 0
    for n, row in enumerate(rows[hi + 1:], hi + 2):
        if not row or all(c in (None, "") for c in row):
            continue
        sno = str(at(row, c_sno) or "").strip()
        name = str(at(row, c_name) or "").strip()
        no = str(at(row, c_no) or "").strip()
        if not sno and name and not no and not str(at(row, c_hsn) or "").strip():
            section = name.lower()
            typ = ("INV" if "b2b" in section else "CRN" if "credit" in section or "debit" in section else None)
            cur = None
            continue
        if sno and no:  # a new invoice
            cur = None
            if typ is None:
                label = section.title() or "Unknown section"
                meta["skipped"][label] = meta["skipped"].get(label, 0) + 1
                continue
            gstin = P.clean_gstin(at(row, c_gstin))
            if not P.gstin_ok(gstin):
                problems.append(f"Row {n}: {no} has no valid buyer GSTIN — skipped (B2C is not e-invoiced).")
                continue
            dtyp = typ
            if typ == "CRN" and re.match(r"^D(N|B)", no.upper()):
                dtyp = "DBN"
            cur = {"doc_type": dtyp, "doc_no": no.upper(), "doc_date": P.parse_date(at(row, c_date)),
                   "sup_typ": "B2B", "reg_rev": "N", "igst_on_intra": "N",
                   "buyer": {"gstin": gstin, "lgl_nm": name, "addr1": "", "loc": "", "pin": "",
                             "pos": state_of_gstin(gstin), "stcd": state_of_gstin(gstin)},
                   "items": [], "inv_total": P.num(at(row, c_val)) or None, "source": "gstr1_detail",
                   "source_rows": [], "file_local_central": str(at(row, c_loc) or "").strip()}
            docs.append(cur)
        if cur is None:
            continue
        hsn = re.sub(r"\D", "", str(at(row, c_hsn) or "").split(".")[0])
        if not hsn:
            continue
        taxable = P.num(at(row, c_tax))
        qty = P.num(at(row, c_qty))
        sg_rt, cg_rt, ig_rt = P.num(at(row, c_sg)), P.num(at(row, c_cg)), P.num(at(row, c_ig))
        svc = "Y" if hsn.startswith("99") else "N"
        it = {"desc": "", "hsn": hsn, "is_service": svc, "qty": qty if qty > 0 else 1,
              "tot_amt": taxable, "ass_amt": taxable, "discount": 0,
              "gst_rate": round(ig_rt if ig_rt else sg_rt + cg_rt, 3),
              "sgst": P.num(at(row, c_sg + 1)) if c_sg >= 0 else None,
              "cgst": P.num(at(row, c_cg + 1)) if c_cg >= 0 else None,
              "igst": P.num(at(row, c_ig + 1)) if c_ig >= 0 else None,
              "cess": P.num(at(row, c_cess)) if c_cess >= 0 else None,
              "unit": "" if svc == "Y" else unit}
        if svc == "N":
            default_unit_used += 1
        cur["items"].append(it)
        cur["source_rows"].append(n)
    for label, count in meta["skipped"].items():
        problems.append(f"{label}: {count} document(s) skipped — not e-invoiced.")
    if default_unit_used:
        problems.append(f"The file has no unit column — {unit} used for {default_unit_used} goods line(s). "
                        "Change it on an invoice if needed.")
    meta["default_unit_used"] = default_unit_used
    return docs, problems, meta


def parse_excel(filename: str, content: bytes, default_unit: str = "NOS") -> Tuple[List[dict], List[str]]:
    """Sales register -> documents (seller filled in later). Returns (documents, problems).
    Also reads a billing software's 'GSTR1 details' report; then each document carries 'file_seller_gstin'."""
    rows = _rows(filename, content)
    if _g1_header(rows)[0] < 0:  # _rows picks by template headers; look for the GSTR-1 report in every sheet
        try:
            for _n, srows in P._sheets(content, filename or "upload.xlsx"):
                if _g1_header(srows)[0] >= 0:
                    rows = srows
                    break
        except Exception:
            pass
    if _g1_header(rows)[0] >= 0:
        docs, problems, meta = parse_gstr1_detail(rows, default_unit)
        for d in docs:
            d["file_seller_gstin"] = meta["seller_gstin"]
            d["file_seller_name"] = meta["seller_name"]
            d["file_b2c_skipped"] = sum(n for k, n in meta["skipped"].items() if "b2c" in k.lower())
        if not docs:
            problems.insert(0, "This GSTR-1 report has no B2B invoices or credit/debit notes with a buyer GSTIN "
                               "— nothing to e-invoice.")
        return docs, problems
    hi, cols = _find_header(rows)
    if hi < 0:
        return [], ["Could not find the header row. Use the template, or make sure the sheet has columns like "
                    "Document No / Invoice No, HSN/SAC and Unit Price / Rate."]
    problems: List[str] = []
    docs: Dict[Tuple[str, str, str], dict] = {}
    order: List[Tuple[str, str, str]] = []

    def cell(row: List[Any], field: str) -> Any:
        i = cols.get(field)
        return row[i] if i is not None and i < len(row) else None

    for n, row in enumerate(rows[hi + 1:], hi + 2):
        if not row or all(c in (None, "") for c in row):
            continue
        no = str(cell(row, "doc_no") or "").strip()
        if no.lower().startswith(("max 16", "document no")):  # the template's help row
            continue
        if not no:
            problems.append(f"Row {n}: no document number — skipped.")
            continue
        typ_raw = str(cell(row, "doc_type") or "INV").strip().upper()
        typ = {"INVOICE": "INV", "TAX INVOICE": "INV", "SALES": "INV", "CREDIT NOTE": "CRN", "CN": "CRN",
               "DEBIT NOTE": "DBN", "DN": "DBN"}.get(typ_raw, typ_raw[:3] if typ_raw[:3] in DOC_TYPES else "INV")
        dt = P.parse_date(cell(row, "doc_date"))
        key = (typ, no.upper(), dt)
        if key not in docs:
            gstin = P.clean_gstin(cell(row, "buyer_gstin"))
            pos_raw = re.sub(r"\D", "", str(cell(row, "pos") or ""))[:2]
            sup = str(cell(row, "sup_typ") or "B2B").strip().upper().replace(" ", "") or "B2B"
            docs[key] = {
                "doc_type": typ, "doc_no": no.upper(), "doc_date": dt, "sup_typ": sup if sup in SUPPLY_TYPES else "B2B",
                "reg_rev": yn(cell(row, "reg_rev")), "igst_on_intra": "N",
                "buyer": {"gstin": gstin, "lgl_nm": str(cell(row, "buyer_name") or "").strip(),
                          "addr1": str(cell(row, "buyer_addr") or "").strip(),
                          "loc": str(cell(row, "buyer_city") or "").strip(), "pin": pin_str(cell(row, "buyer_pin")),
                          "pos": pos_raw.zfill(2) if pos_raw else state_of_gstin(gstin),
                          "stcd": state_of_gstin(gstin)},
                "items": [], "inv_total": None, "source": "excel", "source_rows": [],
            }
            order.append(key)
        d = docs[key]
        d["source_rows"].append(n)
        hsn = re.sub(r"\D", "", str(cell(row, "hsn") or "").split(".")[0])
        svc = cell(row, "is_service")
        it = {"desc": str(cell(row, "desc") or "").strip(), "hsn": hsn,
              "is_service": yn(svc, "Y" if hsn.startswith("99") else "N"),
              "qty": cell(row, "qty"), "unit_price": cell(row, "unit_price"), "discount": cell(row, "discount"),
              "gst_rate": cell(row, "gst_rate"), "cess_rate": cell(row, "cess_rate"), "oth_chrg": cell(row, "oth_chrg")}
        if cell(row, "ass_amt") not in (None, ""):
            it["ass_amt"] = cell(row, "ass_amt")
        unit_raw = cell(row, "unit")
        it["unit"] = norm_unit(unit_raw)
        if unit_raw not in (None, "") and not it["unit"]:
            problems.append(f"Row {n}: unit '{unit_raw}' is not a GST unit code — set to OTH.")
            it["unit"] = "OTH"
        if it["is_service"] == "Y" and not it["unit"]:
            it["unit"] = ""
        d["items"].append(it)
        tot = cell(row, "inv_total")
        if tot not in (None, ""):
            d["inv_total"] = P.num(tot)
    return [docs[k] for k in order], problems


# ── Finix sales invoice -> document ──────────────────────────────────────────

FINIX_DOC = {"tax_invoice": "INV", "credit_note": "CRN", "debit_note": "DBN"}


def from_finix(inv: dict) -> Optional[dict]:
    """None when the invoice is not e-invoiceable (proforma/estimate, or no buyer GSTIN = B2C)."""
    typ = FINIX_DOC.get(inv.get("invoice_type") or "tax_invoice")
    gstin = P.clean_gstin(inv.get("client_gstin"))
    if not typ or not P.gstin_ok(gstin):
        return None
    pos = (inv.get("client_state_code") or state_of_gstin(gstin) or "")[:2]
    items = []
    for it in inv.get("items") or []:
        hsn = re.sub(r"\D", "", str(it.get("hsn_sac") or ""))
        unit = norm_unit(it.get("unit"))
        is_svc = "Y" if hsn.startswith("99") or str(it.get("unit") or "").lower() in ("service", "services") else "N"
        qty = P.num(it.get("quantity") or 1)
        price = P.num(it.get("unit_price"))
        tot = r2(qty * price)
        taxable = it.get("taxable_value")
        items.append({"desc": it.get("description") or it.get("item_details") or "", "hsn": hsn, "is_service": is_svc,
                      "unit": "" if is_svc == "Y" and unit in ("", "OTH") else (unit or "OTH"),
                      "qty": qty, "unit_price": price, "tot_amt": tot,
                      "ass_amt": taxable if taxable not in (None, "") else None,
                      "gst_rate": it.get("gst_rate"), "cgst": it.get("cgst_amount"), "sgst": it.get("sgst_amount"),
                      "igst": it.get("igst_amount")})
    return {
        "doc_type": typ, "doc_no": str(inv.get("invoice_no") or "").upper(), "doc_date": P.parse_date(inv.get("invoice_date")),
        "sup_typ": "B2B", "reg_rev": "N", "igst_on_intra": "N",
        "buyer": {"gstin": gstin, "lgl_nm": inv.get("client_name") or "", "addr1": inv.get("client_address") or "",
                  "loc": inv.get("client_city") or "", "pin": pin_str(inv.get("client_pincode")), "pos": pos,
                  "stcd": state_of_gstin(gstin), "em": inv.get("client_email") or "", "ph": inv.get("client_phone") or ""},
        "items": items, "oth_chrg": r2(P.num(inv.get("shipping_charges")) + P.num(inv.get("other_charges"))),
        "discount": r2(inv.get("discount_amount")), "inv_total": P.num(inv.get("grand_total")) or None,
        "source": "finix", "invoice_id": inv.get("id"), "company_id": inv.get("company_id"),
    }


def content_fingerprint(doc: dict) -> str:
    """What the sales register says about a document — buyer, date, value and every line's HSN, quantity, rate,
    taxable value and tax. Two uploads with the same fingerprint describe the same invoice, so a re-upload can
    leave it (and its status) alone."""
    import hashlib

    def n(v: Any) -> str:
        try:
            return f"{float(v):.2f}"
        except (TypeError, ValueError):
            return ""

    lines = sorted(
        "|".join([re.sub(r"\D", "", str(it.get("hsn") or "")), n(it.get("qty")), n(it.get("ass_amt") or it.get("tot_amt")),
                  n(it.get("gst_rate")), n(it.get("sgst")), n(it.get("cgst")), n(it.get("igst")), n(it.get("cess"))])
        for it in (doc.get("items") or []))
    raw = "#".join([str(doc.get("doc_type") or ""), str(doc.get("doc_no") or "").upper(), str(doc.get("doc_date") or ""),
                    str((doc.get("buyer") or {}).get("gstin") or "").upper(), n(doc.get("inv_total")), *lines])
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()


def problem_kinds(doc: dict) -> List[str]:
    """Group a document's errors/warnings into the kinds people filter by."""
    return list(problem_texts(doc))


def problem_texts(doc: dict) -> Dict[str, str]:
    """kind -> the first message of that kind (errors before warnings), so a filtered list can show it."""
    out: Dict[str, str] = {}
    texts = [str(x) for x in (doc.get("errors") or []) + (doc.get("warnings") or [])]
    rules = (
        ("hsn", ("HSN", "SAC")), ("buyer_address", ("Buyer pincode", "Buyer address", "Buyer city", "Buyer legal", "Buyer trade",
                                                     "Buyer location", "Buyer state")),
        ("buyer_gstin", ("Buyer GSTIN", "Place of supply")), ("supplier", ("Supplier",)),
        ("amounts", ("GST rate", "taxable", "total amount", "Round-off", "Invoice value", "negative")),
        ("unit", ("unit is missing",)), ("date_number", ("Document date", "Document number", "days old", "left to report")),
        ("items", ("no items", "at most")),
    )
    for kind, needles in rules:
        hit = next((t for t in texts if any(nd in t for nd in needles)), None)
        if hit:
            out[kind] = hit
    if doc.get("portal_error"):
        out["portal"] = str(doc["portal_error"])
    if texts and not out:
        out["other"] = texts[0]
    return out


def prepare(doc: dict, today: Optional[date] = None, aato_band: str = "") -> dict:
    """Compute amounts + totals and run the checks; sets status invalid/ready (keeps later statuses)."""
    compute_items(doc)
    totals(doc, doc.get("inv_total"))
    errors, warnings = validate(doc, today, aato_band)
    doc["errors"], doc["warnings"] = errors, warnings
    if doc.get("status") in (None, "", "invalid", "ready", "draft"):
        doc["status"] = "invalid" if errors else "ready"
    return doc


# ── JWT (signed QR / signed invoice) ─────────────────────────────────────────


def _b64url(s: str) -> bytes:
    s = s.strip()
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def decode_jwt(token: str) -> Tuple[dict, dict]:
    """(header, payload) without checking the signature. Raises ValueError for anything that is not a JWT."""
    token = (token or "").strip().strip('"')
    parts = token.split(".")
    if len(parts) != 3:
        raise ValueError("Not a signed QR / signed invoice (expected a JWT with 3 parts).")
    try:
        header = json.loads(_b64url(parts[0]))
        payload = json.loads(_b64url(parts[1]))
    except Exception as exc:
        raise ValueError("The signed QR / invoice could not be decoded.") from exc
    return header, payload


def _payload_data(payload: dict) -> dict:
    data = payload.get("data", payload)
    if isinstance(data, str):
        try:
            data = json.loads(data)
        except Exception:
            data = {}
    return data if isinstance(data, dict) else {}


def qr_details(token: str) -> dict:
    """Readable fields of an e-invoice signed QR."""
    header, payload = decode_jwt(token)
    d = _payload_data(payload)
    return {"issuer": payload.get("iss") or header.get("iss") or "", "algorithm": header.get("alg"),
            "seller_gstin": d.get("SellerGstin"), "buyer_gstin": d.get("BuyerGstin"), "doc_no": d.get("DocNo"),
            "doc_type": d.get("DocTyp"), "doc_date": P.parse_date(d.get("DocDt")), "total": d.get("TotInvVal"),
            "item_count": d.get("ItemCnt"), "main_hsn": d.get("MainHsnCode"), "irn": d.get("Irn"),
            "irn_date": d.get("IrnDt")}


def load_public_keys(texts: Iterable[str]) -> List[Any]:
    """PEM public keys or certificates (as published on the e-invoice portal's Downloads > Public Keys)."""
    from cryptography import x509
    from cryptography.hazmat.primitives.serialization import load_der_public_key, load_pem_public_key

    keys = []
    for text in texts:
        if not text:
            continue
        blob = text if isinstance(text, bytes) else str(text).encode()
        for block in re.findall(rb"-----BEGIN [A-Z ]+-----.*?-----END [A-Z ]+-----", blob, re.S) or [blob]:
            try:
                if b"CERTIFICATE" in block:
                    keys.append(x509.load_pem_x509_certificate(block).public_key())
                elif b"BEGIN" in block:
                    keys.append(load_pem_public_key(block))
                else:
                    raw = block.strip()
                    try:
                        raw = base64.b64decode(raw, validate=True)
                    except Exception:
                        pass
                    try:
                        keys.append(x509.load_der_x509_certificate(raw).public_key())
                    except Exception:
                        keys.append(load_der_public_key(raw))
            except Exception:
                continue
    return keys


def verify_jwt(token: str, keys: List[Any]) -> Optional[bool]:
    """True = signed by one of the IRP keys, False = signature does not match, None = no key to check with."""
    if not keys:
        return None
    import jwt

    header, _ = decode_jwt(token)
    alg = header.get("alg") or "RS256"
    for key in keys:
        try:
            jwt.decode(token.strip().strip('"'), key=key, algorithms=[alg],
                       options={"verify_aud": False, "verify_exp": False, "verify_iat": False, "verify_nbf": False})
            return True
        except Exception:
            continue
    return False


# ── portal results -> IRN rows ───────────────────────────────────────────────

_RES_ALIASES = {
    "irn": ["irn", "irn no", "invoice reference number"],
    "ack_no": ["ack no", "ack number", "acknowledgement no", "acknowledgement number", "ackno"],
    "ack_dt": ["ack date", "ack dt", "acknowledgement date", "ackdt"],
    "doc_no": ["document no", "document number", "doc no", "invoice no", "docno"],
    "doc_type": ["document type", "doc type", "doc typ", "type"],
    "doc_date": ["document date", "doc date", "invoice date", "docdt"],
    "status": ["status", "irn status"],
    "error": ["error", "errors", "error details", "error message", "remarks", "message"],
    "seller_gstin": ["supplier gstin", "seller gstin", "gstin of supplier", "gstin"],
    "signed_qr": ["signed qr code", "signedqrcode", "qr code"],
}


def _norm_type(v: Any) -> str:
    s = str(v or "").strip().upper()
    return {"INVOICE": "INV", "TAX INVOICE": "INV", "CREDIT NOTE": "CRN", "DEBIT NOTE": "DBN"}.get(s, s[:3])


def _row_from_irp_obj(o: dict) -> Optional[dict]:
    """A signed e-invoice / API response / portal download object -> result row."""
    data = o
    signed_inv = o.get("SignedInvoice")
    if isinstance(signed_inv, str) and signed_inv.count(".") == 2:
        try:
            data = {**_payload_data(decode_jwt(signed_inv)[1]), **{k: v for k, v in o.items() if k != "SignedInvoice"}}
        except ValueError:
            data = o
    doc = data.get("DocDtls") or {}
    irn = data.get("Irn") or data.get("IRN")
    if not irn and isinstance(data.get("SignedQRCode"), str):
        try:
            irn = qr_details(data["SignedQRCode"]).get("irn")
        except ValueError:
            pass
    if not irn and not doc:
        return None
    seller = (data.get("SellerDtls") or {}).get("Gstin") or data.get("SellerGstin")
    if not doc and isinstance(data.get("SignedQRCode"), str):
        try:
            q = qr_details(data["SignedQRCode"])
            doc = {"No": q["doc_no"], "Typ": q["doc_type"], "Dt": q["doc_date"]}
            seller = seller or q["seller_gstin"]
        except ValueError:
            pass
    status = str(data.get("Status") or ("ACT" if irn else "")).upper()
    return {"doc_no": str(doc.get("No") or "").upper(), "doc_type": _norm_type(doc.get("Typ")),
            "doc_date": P.parse_date(doc.get("Dt")), "seller_gstin": P.clean_gstin(seller), "irn": irn or "",
            "ack_no": str(data.get("AckNo") or ""), "ack_dt": str(data.get("AckDt") or ""),
            "signed_qr": data.get("SignedQRCode") or "", "signed_invoice": signed_inv or "",
            "status": "cancelled" if status in ("CNL", "CANCELLED") else ("registered" if irn else "failed"),
            "error": ""}


def _walk_json(obj: Any, out: List[dict], depth: int = 0) -> None:
    if depth > 6:
        return
    if isinstance(obj, list):
        for x in obj:
            _walk_json(x, out, depth + 1)
    elif isinstance(obj, dict):
        row = _row_from_irp_obj(obj) if ("Irn" in obj or "SignedInvoice" in obj or "DocDtls" in obj
                                         or "SignedQRCode" in obj) else None
        if row:
            out.append(row)
            return
        for v in obj.values():
            if isinstance(v, (dict, list)):
                _walk_json(v, out, depth + 1)


def _rows_from_table(rows: List[List[Any]]) -> List[dict]:
    hi, cols = -1, {}
    for ri, row in enumerate(rows[:25]):
        keys = [_hkey(c) for c in row]
        found: Dict[str, int] = {}
        for field, aliases in _RES_ALIASES.items():
            for a in aliases:
                if a in keys:
                    found.setdefault(field, keys.index(a))
                    break
        if "doc_no" in found and ("irn" in found or "error" in found or "status" in found):
            hi, cols = ri, found
            break
    if hi < 0:
        return []
    out = []
    for row in rows[hi + 1:]:
        def c(f: str) -> Any:
            i = cols.get(f)
            return row[i] if i is not None and i < len(row) else None

        no = str(c("doc_no") or "").strip().upper()
        if not no:
            continue
        irn = str(c("irn") or "").strip()
        err = str(c("error") or "").strip()
        st = str(c("status") or "").strip().upper()
        good = len(irn) == 64 and not ("ERROR" in st or "FAIL" in st or "REJECT" in st)
        out.append({"doc_no": no, "doc_type": _norm_type(c("doc_type")) if c("doc_type") else "",
                    "doc_date": P.parse_date(c("doc_date")), "seller_gstin": P.clean_gstin(c("seller_gstin")),
                    "irn": irn if good else "", "ack_no": str(c("ack_no") or "").split(".")[0] if good else "",
                    "ack_dt": str(c("ack_dt") or "") if good else "", "signed_qr": str(c("signed_qr") or "") if good else "",
                    "signed_invoice": "",
                    "status": ("cancelled" if "CANCEL" in st or st == "CNL" else "registered") if good else "failed",
                    "error": "" if good else (err or st or "Not generated")})
    return out


def parse_results(filename: str, content: bytes, depth: int = 0) -> List[dict]:
    """Portal bulk-upload result Excel/CSV, signed e-invoice JSON (single, list, or the monthly bulk download),
    or a ZIP of those -> one row per document."""
    name = (filename or "").lower()
    if content[:2] == b"PK" and not name.endswith((".xlsx", ".xlsm")) and depth < 2:
        out: List[dict] = []
        with zipfile.ZipFile(io.BytesIO(content)) as z:
            for info in z.infolist():
                if info.is_dir() or info.file_size > 50 * 1024 * 1024:
                    continue
                out.extend(parse_results(info.filename, z.read(info), depth + 1))
        return out
    text_head = content[:200].lstrip()
    if name.endswith(".json") or text_head[:1] in (b"{", b"["):
        try:
            obj = json.loads(content.decode("utf-8-sig"))
        except Exception:
            return []
        out = []
        _walk_json(obj, out)
        return out
    if text_head.count(b".") >= 2 and b" " not in text_head[:80] and text_head[:2] == b"ey":  # a bare JWT
        try:
            return [r for r in [_row_from_irp_obj({"SignedInvoice": content.decode().strip()})] if r]
        except Exception:
            return []
    rows = _rows(filename, content)
    return _rows_from_table(rows)


def result_key(doc_type: str, doc_no: str, doc_date: str) -> Tuple[str, str, str]:
    return (doc_type or "", str(doc_no or "").upper(), (doc_date or "")[:10])


def cancel_window_left(ack_dt: str, now: Optional[datetime] = None) -> Optional[float]:
    """Hours left to cancel an IRN on the portal (cancellation is allowed within 24 hours of generation)."""
    s = str(ack_dt or "").strip()
    if not s:
        return None
    for fmt in ("%Y-%m-%d %H:%M:%S", "%d/%m/%Y %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%d-%m-%Y %H:%M:%S", "%Y-%m-%d %H:%M"):
        try:
            gen = datetime.strptime(s[:19], fmt)
            break
        except ValueError:
            continue
    else:
        return None
    now = now or datetime.now()
    return round(24 - (now - gen).total_seconds() / 3600, 1)


def deadline(doc_date: str) -> Optional[date]:
    d = _iso(doc_date)
    return d + timedelta(days=30) if d else None
