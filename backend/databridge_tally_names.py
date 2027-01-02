"""
databridge_tally_names.py - the client's own ledger and stock item names, brought in from Tally.

Tally is asked for its list in one of three ways, and all three end up here:
  * the Masters file Tally exports as XML (Gateway of Tally, Export, Masters)
  * an Excel or CSV list with at least a name column
  * the OneNexa software on the computer where Tally is open (the same XML, read live)

With the names known, a party is matched by its GSTIN first and its name second, the tax and goods ledgers are set to what
this client calls them, and a masters file never creates a ledger Tally already has.
"""
from __future__ import annotations

import asyncio
import re
import xml.etree.ElementTree as ET
from io import BytesIO
from typing import Any, Dict, List, Optional

import defusedxml.ElementTree as DET
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile

from backend import databridge_tally as dt
from backend.databridge_common import db, get_client, get_settings, norm, now_iso, require_use, uid
from backend.dependencies import get_current_user
from backend.models import User
from backend.tally_groups import GROUPS
from backend.upload_limits import read_upload

router = APIRouter(prefix="/databridge/tally-names", tags=["Databridge"])

MAX_FILE_BYTES = 40 * 1024 * 1024
MAX_NAMES = 20000                         # per client and kind: what the database is asked to hold stays small
ACCOUNT_GROUPS = {norm(g): g for g in GROUPS}
ACCOUNT_GROUPS.update({norm("Loans (Liability)"): "Loans (Liability)", "bankodac": "Bank Accounts", "bankoccac": "Bank Accounts",
                       "securedloans": "Loans (Liability)", "unsecuredloans": "Loans (Liability)", "depositsasset": "Loans & Advances (Asset)",
                       "expensesdirect": "Direct Expenses", "expensesindirect": "Indirect Expenses", "incomedirect": "Direct Incomes",
                       "incomeindirect": "Indirect Incomes", "retainedearnings": "Reserves & Surplus"})


# ---------------------------------------------------------------------------- reading the list


def _xml_root(contents: bytes) -> ET.Element:
    """Tally writes UTF-16 or UTF-8, and puts characters into names (&#4;) that XML does not allow."""
    if contents[:2] in (b"\xff\xfe", b"\xfe\xff"):
        text = contents.decode("utf-16", errors="replace")
    elif contents[:200].count(b"\x00") > 20:
        text = contents.decode("utf-16-le", errors="replace")
    else:
        text = contents.decode("utf-8-sig", errors="replace")
    text = re.sub(r"^\s*<\?xml[^>]*\?>", "", text.lstrip("\ufeff"))
    text = re.sub(r"&#(x[0-9a-fA-F]+|\d+);", lambda m: m.group(0) if _allowed(m.group(1)) else "", text)
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", text)
    text = re.sub(r"<(/?)([A-Za-z]+):", r"<\1\2_", text)            # <UDF:FIELD> without its namespace declared
    text = re.sub(r"\sxmlns(:\w+)?=(\"[^\"]*\"|'[^']*')", "", text)
    try:
        return DET.fromstring(text.encode("utf-8"))
    except ET.ParseError as exc:
        raise ValueError("This XML file could not be read. In Tally choose Export, Masters, format XML (Data Interchange), and upload that file.") from exc


def _allowed(ref: str) -> bool:
    n = int(ref[1:], 16) if ref[:1] in "xX" else int(ref)
    return n in (9, 10, 13) or 32 <= n < 0xD800 or 0xE000 <= n < 0xFFFE


def _text(el: ET.Element, *tags: str) -> str:
    for t in tags:
        v = el.findtext(t) or el.findtext(f".//{t}") or ""
        if v.strip():
            return re.sub(r"\s+", " ", v).strip()
    return ""


def _name(el: ET.Element) -> str:
    return re.sub(r"\s+", " ", el.get("NAME") or el.findtext("NAME") or el.findtext(".//NAME.LIST/NAME") or "").strip()


def names_from_xml(contents: bytes) -> Dict[str, List[Dict[str, Any]]]:
    root = _xml_root(contents)
    parent = {norm(_name(g)): _text(g, "PARENT") for g in root.iter("GROUP") if _name(g)}

    def main_group(name: str) -> str:
        """The Tally group a client's own group sits under: "Debtors - Surat" -> "Sundry Debtors"."""
        seen = set()
        while norm(name) not in ACCOUNT_GROUPS and norm(name) in parent and norm(name) not in seen:
            seen.add(norm(name))
            name = parent[norm(name)]
        return ACCOUNT_GROUPS.get(norm(name), "")

    ledgers, items = [], []
    for el in root.iter("LEDGER"):
        name, own = _name(el), _text(el, "PARENT")
        if not name or not (own or el.get("NAME")):
            continue
        g = _text(el, "PARTYGSTIN", "GSTIN").upper().replace(" ", "")
        ledgers.append({"name": name, "group": main_group(own), "own_group": own, "gstin": g if dt.GSTIN_RE.fullmatch(g) else "",
                        "duty": _text(el, "GSTDUTYHEAD")})
    for el in root.iter("STOCKITEM"):
        name = _name(el)
        if name:
            items.append({"name": name, "unit": _text(el, "BASEUNITS") or "Nos", "hsn": _text(el, "HSNCODE", "HSN")[:12]})
    return {"ledgers": ledgers, "items": items}


_COLS = {"name": ("name", "ledger", "ledgername", "nameofledger", "particulars", "accountname", "itemname", "stockitem", "nameofitem"),
         "group": ("group", "under", "undergroup", "parent", "parentgroup", "underparent", "groupname"),
         "gstin": ("gstin", "gstinuin", "gstno", "partygstin", "gstregistrationno"), "unit": ("unit", "units", "baseunits", "uom"), "hsn": ("hsn", "hsnsac", "hsncode")}


def names_from_sheet(contents: bytes, filename: str) -> Dict[str, List[Dict[str, Any]]]:
    """Every sheet with a name column. A sheet with "item" in its title or its heading holds stock items."""
    sheets: List[tuple] = []
    if filename.lower().endswith((".csv", ".tsv", ".txt")):
        import csv
        from io import StringIO
        sheets.append(("", [list(r) for r in csv.reader(StringIO(contents.decode("utf-8-sig", errors="replace")))]))
    elif filename.lower().endswith(".xls"):
        import xlrd
        try:
            wb = xlrd.open_workbook(file_contents=contents)
        except Exception as exc:                                   # noqa: BLE001
            raise ValueError("This Excel file could not be opened.") from exc
        sheets += [(s.name, [s.row_values(i) for i in range(s.nrows)]) for s in wb.sheets()]
    else:
        from openpyxl import load_workbook
        try:
            wb = load_workbook(BytesIO(contents), data_only=True, read_only=True)
        except Exception as exc:                                   # noqa: BLE001
            raise ValueError("This Excel file could not be opened.") from exc
        sheets += [(ws.title, [list(r) for r in ws.iter_rows(values_only=True)]) for ws in wb.worksheets]
    out: Dict[str, List[Dict[str, Any]]] = {"ledgers": [], "items": []}
    for title, rows in sheets:
        for at, row in enumerate(rows[:25]):
            heads = [norm(c) for c in row]
            col = {k: next((i for i, h in enumerate(heads) if h in names), None) for k, names in _COLS.items()}
            if col["name"] is None:
                continue
            item = "item" in title.lower() or heads[col["name"]] in ("itemname", "stockitem", "nameofitem")
            for r in rows[at + 1:]:
                get = lambda k: re.sub(r"\s+", " ", str(r[col[k]] if col[k] is not None and col[k] < len(r) and r[col[k]] is not None else "")).strip()   # noqa: E731,B023
                name = get("name")
                if not name or norm(name) in ("total", "grandtotal"):
                    continue
                if item:
                    out["items"].append({"name": name, "unit": get("unit") or "Nos", "hsn": get("hsn")})
                else:
                    g = get("gstin").upper().replace(" ", "")
                    out["ledgers"].append({"name": name, "group": ACCOUNT_GROUPS.get(norm(get("group")), ""), "own_group": get("group"),
                                           "gstin": g if dt.GSTIN_RE.fullmatch(g) else "", "duty": ""})
            break
    if not out["ledgers"] and not out["items"]:
        raise ValueError("No ledger names were found. The sheet needs a column headed Name or Ledger name (Under and GSTIN are useful too).")
    return out


def read_names(contents: bytes, filename: str) -> Dict[str, List[Dict[str, Any]]]:
    head = contents[:400].replace(b"\x00", b"").lstrip(b"\xff\xfe\xef\xbb\xbf \r\n\t")
    got = names_from_xml(contents) if filename.lower().endswith(".xml") or head[:1] == b"<" else names_from_sheet(contents, filename)
    for k in ("ledgers", "items"):                                   # Tally reads names without regard to capitals
        seen: Dict[str, Dict[str, Any]] = {}
        for r in got[k]:
            r["name"] = dt.xml_text(r["name"])
            seen.setdefault(r["name"].lower(), r)
        got[k] = list(seen.values())
    if not got["ledgers"] and not got["items"]:
        raise ValueError("There are no ledgers or stock items in this file. In Tally choose Export, Masters, and pick All Masters or Ledgers.")
    return got


# ---------------------------------------------------------------------------- what this client calls its usual ledgers

_TAX = {"cgst": r"c\s*\.?gst|central\s*tax", "sgst": r"(?:s|ut)\s*\.?gst|state\s*tax", "igst": r"i\s*\.?gst|integrated\s*tax", "cess": r"\bcess\b"}
_IN, _OUT = r"input|itc|receivable|credit|purchase|\bi/?p\b", r"output|payable|sales?\b|collected|\bo/?p\b"
_OTHER = {"purchase_ledger": ("Purchase Accounts", r"^purchases?(\s*(a/?c|accounts?))?$"), "sales_ledger": ("Sales Accounts", r"^sales?(\s*(a/?c|accounts?))?$"),
          "round_off_ledger": ("", r"^round(ed|ing)?\s*-?\s*off(\s*(a/?c|accounts?))?$"), "tds_ledger": ("Duties & Taxes", r"^tds\s*payable")}


def usual_ledgers(ledgers: List[Dict[str, Any]], options: Dict[str, Any]) -> Dict[str, str]:
    """{option: this client's name} for the usual ledgers that are not in Tally under the name set now.
    Only a clear match is taken: one ledger that fits, or the one without a rate in its name ("Input CGST" beside "Input CGST 9%")."""
    have = {x["name"].lower() for x in ledgers}
    out: Dict[str, str] = {}

    def choose(key: str, hits: List[str]) -> None:
        if str(options.get(key) or "").lower() in have:
            return
        plain = [h for h in hits if not re.search(r"\d", h)]
        pick = hits if len(hits) == 1 else plain if len(plain) == 1 else []
        if pick:
            out[key] = pick[0]

    for tax, rx in _TAX.items():
        for side, mine, other in (("in", _IN, _OUT), ("out", _OUT, _IN)):
            choose(f"{tax}_{side}", [x["name"] for x in ledgers if re.search(rx, x["name"], re.I) and re.search(mine, x["name"], re.I)
                                     and not re.search(other, x["name"], re.I) and not re.search(r"tds|tcs|rcm|reverse|ineligible|blocked", x["name"], re.I)
                                     and (x.get("group") or "Duties & Taxes") in ("Duties & Taxes", "Current Liabilities", "Current Assets", "Loans & Advances (Asset)")])
    for key, (group, rx) in _OTHER.items():
        choose(key, [x["name"] for x in ledgers if re.search(rx, x["name"], re.I) and (not group or not x.get("group") or x["group"] == group)])
    for key, group in (("purchase_ledger", "Purchase Accounts"), ("sales_ledger", "Sales Accounts")):
        if key not in out:
            choose(key, [x["name"] for x in ledgers if x.get("group") == group])
    return out


# ---------------------------------------------------------------------------- keeping and using the names


async def tally_party(client_id: str, name: Any, gstin: Any) -> str:
    """The ledger this party has in the client's Tally: by GSTIN, else by name. "" when it has none (or none was brought in)."""
    g = str(gstin or "").strip().upper()
    base = {"client_id": client_id, "type": "ledger", "source": "tally"}
    if dt.GSTIN_RE.fullmatch(g):
        hits = await db.databridge_ledgers.find({**base, "gstin": g}, {"_id": 0, "name": 1}).to_list(5)
        if len(hits) == 1:
            return hits[0]["name"]
        same = [h["name"] for h in hits if norm(h["name"]) == norm(name)]
        if same:
            return same[0]
        if hits:
            return ""                                                # two ledgers with one GSTIN: a person has to choose
    key = norm(name)
    if not key:
        return ""
    hits = await db.databridge_ledgers.find({**base, "key": key}, {"_id": 0, "name": 1, "gstin": 1}).to_list(5)
    hits = [h for h in hits if not (h.get("gstin") and dt.GSTIN_RE.fullmatch(g) and h["gstin"] != g)]      # another branch of the same name
    return hits[0]["name"] if len(hits) == 1 else ""


async def in_tally(client_id: str) -> Dict[str, set]:
    """Lower-case names Tally already has, so a masters file does not make them again."""
    rows = await db.databridge_ledgers.find({"client_id": client_id, "source": "tally"}, {"_id": 0, "name": 1, "type": 1}).to_list(2 * MAX_NAMES)
    return {t: {r["name"].lower() for r in rows if r["type"] == t} for t in ("ledger", "item")}


async def keep_names(client_id: str, got: Dict[str, List[Dict[str, Any]]], company: str, user_id: str) -> Dict[str, Any]:
    now = now_iso()
    lists = {"ledger": got["ledgers"], "item": got["items"]}
    if any(len(v) > MAX_NAMES for v in lists.values()):
        raise HTTPException(413, f"This list has more than {MAX_NAMES:,} names.")
    result: Dict[str, Any] = {"new": 0, "known": 0}
    for kind, rows in lists.items():
        if not rows:
            continue                                                 # a file with ledgers only leaves the items alone
        old = await db.databridge_ledgers.find({"client_id": client_id, "type": kind}, {"_id": 0}).to_list(3 * MAX_NAMES)
        before = {r["name"].lower() for r in old}
        mine = {r["name"].lower(): r for r in old if r.get("source") != "tally"}
        docs = []
        for r in rows:
            result["known" if r["name"].lower() in before else "new"] += 1
            docs.append({"id": uid(), "client_id": client_id, "type": kind, "source": "tally", "key": norm(r["name"]), "exported": True,
                         "created_by": user_id, "created_at": now, **{k: v for k, v in r.items() if v}})
        await db.databridge_ledgers.delete_many({"client_id": client_id, "type": kind, "source": "tally"})
        double = [mine[r["name"].lower()]["id"] for r in rows if r["name"].lower() in mine]
        if double:                                                   # made here earlier and now in Tally: one entry is enough
            await db.databridge_ledgers.delete_many({"id": {"$in": double}})
        for i in range(0, len(docs), 2000):
            await db.databridge_ledgers.insert_many(docs[i:i + 2000])
    st = await get_settings(client_id)
    set_to = usual_ledgers(got["ledgers"], st["options"]) if got["ledgers"] else {}
    before = {k: st["options"].get(k) or "" for k in set_to}
    sets: Dict[str, Any] = {"tally_names": {"at": now, "company": company, "ledgers": len(got["ledgers"]), "items": len(got["items"]), "by": user_id}}
    sets.update({f"options.{k}": v for k, v in set_to.items()})
    if company and not st["tally_company"]:
        sets["tally_company"] = company
    await db.databridge_settings.update_one({"client_id": client_id}, {"$set": sets, "$setOnInsert": {"client_id": client_id}}, upsert=True)
    matched, missing = await _rename_parties(client_id)
    result.update({"ledgers": len(got["ledgers"]), "items": len(got["items"]), "invoices_matched": matched, "parties_not_in_tally": missing[:60],
                   "missing_count": len(missing), "usual": [{"field": k, "was": before[k], "now": v} for k, v in set_to.items()]})
    return result


async def _rename_parties(client_id: str) -> tuple:
    """Give invoices that are not exported yet the party's Tally name, unless a person already chose a ledger."""
    from backend.databridge import finalize_doc
    st = await get_settings(client_id)
    matched, missing, seen = 0, [], {}
    for d in await db.databridge_documents.find({"client_id": client_id, "status": {"$ne": "exported"}}, {"_id": 0}).to_list(20000):
        party = str(d.get("party_name") or "").strip()
        chosen = str((d.get("ledgers") or {}).get("party") or "").strip()
        if not party:
            continue
        key = (norm(party), d.get("party_gstin") or "")
        if key not in seen:
            seen[key] = await tally_party(client_id, party, d.get("party_gstin"))
            if not seen[key] and not (chosen and await tally_party(client_id, chosen, "")):
                missing.append(party)
        if seen[key] and not chosen:
            d["ledgers"] = {**(d.get("ledgers") or {}), "party": seen[key]}
            matched += 1
        finalize_doc(d, d.get("fy") or "", st["options"])
        await db.databridge_documents.update_one({"id": d["id"]}, {"$set": {"ledgers": d.get("ledgers") or {}, "preview": d["preview"], "checks": d["checks"]}})
    return matched, sorted(set(missing), key=str.lower)


@router.post("")
async def bring_in(file: UploadFile = File(...), client_id: str = Form(...), company: str = Form(""), current_user: User = Depends(get_current_user)):
    """Take over the ledger and stock item names of the client's Tally company. Bringing them in again replaces the earlier list."""
    require_use(current_user)
    await get_client(current_user, client_id)
    contents = await read_upload(file, MAX_FILE_BYTES)
    if len(contents) > MAX_FILE_BYTES:
        raise HTTPException(413, f"This file is larger than {MAX_FILE_BYTES // (1024 * 1024)} MB.")
    try:
        got = await asyncio.to_thread(read_names, contents, file.filename or "masters.xml")
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return await keep_names(client_id, got, re.sub(r"\s+", " ", company).strip()[:160], str(current_user.id))


@router.delete("")
async def forget(client_id: str, current_user: User = Depends(get_current_user)):
    """Forget the names brought in (the wrong company was chosen, say). Invoices and the ledgers made here stay."""
    require_use(current_user)
    await get_client(current_user, client_id)
    r = await db.databridge_ledgers.delete_many({"client_id": client_id, "source": "tally"})
    await db.databridge_settings.update_one({"client_id": client_id}, {"$unset": {"tally_names": ""}})
    return {"removed": r.deleted_count}
