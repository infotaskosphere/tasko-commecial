"""Compliance Tracker: MCA payment receipts are read, matched to the company and added as government fees.

``POST /compliance/receipts/read``    reads the uploaded files and says, for each receipt, whose it is and where it
                                      would go. Nothing is saved.
``POST /compliance/receipts/places``  the places a receipt can go once a person has picked the company.
``POST /compliance/receipts/save``    saves the rows the person confirmed.

A company is chosen without asking only when its CIN / LLPIN, or its exact name, matches one client. A look-alike name
is offered, never chosen. An SRN that is already in the tracker is not added again. The file itself is not stored.
"""
import difflib
import io
import logging
import re
import uuid
from datetime import date, datetime
from typing import Any, Dict, List, Optional

from fastapi import Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field

from backend.compliance import GovtFeeUpdate, _now, db, get_allowed_categories, router, update_assignment_govt_fee
from backend.dependencies import check_module_permission
from backend.models import User
from backend.request_speed import aside
from backend.upload_limits import read_upload

logger = logging.getLogger(__name__)
MAX_FILES, MAX_BYTES, MAX_SCANS = 40, 8 * 1024 * 1024, 6

SRN = r"[A-Z]{1,2}\d{7,8}"
CIN = r"[LUF]\d{5}[A-Z]{2}\d{4}[A-Z]{3}\d{6}"
LLPIN = r"[A-Z]{3}-?\d{4}"
# Forms of a year that is already over: a receipt of January 2026 is for 2024-25.
YEARLY = ("AOC4", "MGT7", "MGT7A", "FORM8", "FORM11")


# ── reading one receipt ──────────────────────────────────────────────────────
def _money(value: Any) -> float:
    try:
        return round(float(str(value or 0).replace(",", "")), 2)
    except ValueError:
        return 0.0


_UNITS = {w: i for i, w in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen "
    "eighteen nineteen".split())}
_TENS = {w: i * 10 for i, w in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split(), 2)}
_BIG = {"thousand": 1000, "lakh": 100000, "lakhs": 100000, "lac": 100000, "crore": 10000000, "crores": 10000000}


def words_to_number(text: str) -> Optional[int]:
    """"One Thousand Two Hundred" -> 1200; None when a word is not a number word."""
    total = part = 0
    words = re.findall(r"[a-z]+", text.lower())
    for w in words:
        if w in _UNITS:
            part += _UNITS[w]
        elif w in _TENS:
            part += _TENS[w]
        elif w == "hundred":
            part = (part or 1) * 100
        elif w in _BIG:
            total += (part or 1) * _BIG[w]
            part = 0
        elif w not in ("and", "rupees", "only"):
            return None
    return total + part if words else None


def form_codes(text: str) -> set:
    """Form numbers in a name: "MGT-7 / MGT-7A Filing" -> {"MGT7", "MGT7A"}; "LLP Form 11" -> {"FORM11"}."""
    up = str(text or "").upper()
    found = {a + n for a, n in re.findall(r"\b([A-Z]{2,7})\s*[-–]?\s*(\d{1,2}[A-Z]?)\b", up) if a not in ("FY", "AY")}
    return found | ({"RUN"} if re.search(r"\bRUN\b", up) else set())


def _same_form(codes: set) -> set:
    """A small company files MGT-7A under a tracker row called "MGT-7", and the other way round."""
    return codes | {"MGT7", "MGT7A"} if codes & {"MGT7", "MGT7A"} else codes


def _day(text: str) -> Optional[str]:
    m = re.search(r"(\d{2})[/-](\d{2})[/-](\d{4})", text or "")
    try:
        return date(int(m[3]), int(m[2]), int(m[1])).isoformat() if m else None
    except ValueError:
        return None


def fy_of(day: Optional[str], codes: Optional[set] = None) -> str:
    """Financial year of a receipt; for a yearly return, the year that had just ended."""
    if not day:
        return ""
    d = date.fromisoformat(day)
    start = d.year - (d.month < 4) - bool(codes and codes & set(YEARLY))
    return f"{start}-{str(start + 1)[2:]}"


def parse_receipt(text: str) -> Optional[dict]:
    """The facts on one MCA receipt (G.A.R.7), or None when the text is not one."""
    flat = re.sub(r"[ \t\xa0]+", " ", text or "")
    srn = re.search(rf"\bSRN\s*:?\s*({SRN})\b", flat)
    if not srn or not re.search(r"corporate\s+affairs|G\.?\s?A\.?\s?R\.?\s?-?7|remittance", flat, re.I):
        return None
    paid = re.search(r"SRN Date\s*:?\s*([\d/-]{10}(?:\s+\d{2}:\d{2}(?::\d{2})?)?)", flat, re.I) \
        or re.search(r"Service Request Date\s*:?\s*([\d/-]{10})", flat, re.I)
    whose = re.split(r"on\s+whose\s+behalf", flat, maxsplit=1, flags=re.I)
    entity = re.split(r"full\s+particulars", whose[1], maxsplit=1, flags=re.I)[0] if len(whose) > 1 else ""
    ident = re.search(rf"\b({CIN}|{LLPIN}|\d{{8}})\b", entity)
    name = re.search(r"\bName\s*:\s*(.+)", entity)
    payer = re.search(r"\bName\s*:\s*(.+)", whose[0])
    fees = re.split(r"mode\s+of\s+payment", re.split(r"full\s+particulars", flat, maxsplit=1, flags=re.I)[-1],
                    maxsplit=1, flags=re.I)[0]
    lines = []
    for m in re.finditer(r"(?:Fees?\s+for|(Stamp\s+Duty)\s+for)\s+(?:e-?Form\s+|Form\s+(?=[A-Z]))?(.+?)\s+Normal\s+([\d,]+(?:\.\d+)?)"
                         r"(?:\s+Additional\s+([\d,]+(?:\.\d+)?))?", fees, re.I | re.S):
        form = " ".join(m[2].split())
        lines.append({"form": f"{form} stamp duty" if m[1] else form, "normal": _money(m[3]), "additional": _money(m[4])})
    totals = re.findall(r"\bTotal\s*:?\s*([\d,]+(?:\.\d+)?)", fees, re.I)
    worked = round(sum(r["normal"] + r["additional"] for r in lines), 2)
    amount = _money(totals[-1]) if totals else worked
    words = re.search(r"Rupees\s*:\s*(.+?)\s+Only", flat, re.I | re.S)
    spoken = words_to_number(words[1]) if words else None
    day = _day(paid[1]) if paid else None
    label = " + ".join(dict.fromkeys(r["form"] for r in lines))
    notes = []
    if not amount and spoken:
        amount = float(spoken)
        notes.append("The amount was read from the words on the receipt. Please check it.")
    elif not amount:
        notes.append("The amount could not be read. Please type it.")
    elif (spoken is not None and abs(spoken - amount) >= 1) or (lines and totals and abs(worked - amount) >= 1):
        notes.append("The amount in figures and the rest of the receipt do not agree. Please check it.")
    return {"srn": srn[1], "payment_date": day, "paid_at": paid[1] if paid else "", "cin": ident[1] if ident else "",
            "company": " ".join(name[1].split()) if name else "", "payer": " ".join(payer[1].split()) if payer else "",
            "form": label, "lines": lines, "normal": round(sum(r["normal"] for r in lines), 2),
            "additional": round(sum(r["additional"] for r in lines), 2), "amount": amount,
            "fy_year": fy_of(day, form_codes(label)), "notes": notes + ([] if label else ["The form name could not be read. Please type it."])}


def split_receipts(pages: List[str]) -> List[dict]:
    """Every receipt in a file: one a page, or one that runs over to the next page."""
    found: List[str] = []
    for page in pages:
        if re.search(rf"\bSRN\s*:?\s*{SRN}\b", page) or not found:
            found.append(page)
        else:
            found[-1] += "\n" + page
    return [r for r in map(parse_receipt, found) if r]


def _pdf_pages(raw: bytes) -> List[str]:
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(raw))
    if reader.is_encrypted:
        reader.decrypt("")
    return [p.extract_text() or "" for p in reader.pages[:60]]


def _scan_text(raw: bytes, picture: bool) -> str:
    if picture:
        from backend.aiweave_read import _ocr

        return _ocr(raw)
    from backend.roc_forms_dump import _ocr_pdf_text

    return _ocr_pdf_text(raw)[0]


# ── whose receipt is it ──────────────────────────────────────────────────────
def _plain(name: str) -> str:
    text = re.sub(r"[^a-z0-9 ]", " ", str(name or "").lower().replace("&", " and "))
    text = re.sub(r"\bpvt\b", "private", re.sub(r"\bltd\b", "limited", text))
    return " ".join(text.split())


def _core(name: str) -> str:
    return " ".join(w for w in _plain(name).split() if w not in ("private", "limited", "llp", "opc", "the", "india"))


def _ids(client: dict) -> set:
    return {re.sub(r"[^A-Z0-9]", "", str(client.get(k) or "").upper()) for k in ("cin", "llpin")} - {""}


def find_company(receipt: dict, clients: List[dict]) -> dict:
    """{"client_id", "matched_by", "candidates", "note"}; client_id only when there is no doubt."""
    ident = re.sub(r"[^A-Z0-9]", "", receipt["cin"].upper())
    show = lambda c: {"id": c["id"], "name": c.get("company_name") or "", "cin": c.get("cin") or c.get("llpin") or ""}
    by_id = [c for c in clients if ident and ident in _ids(c)]
    by_name = [c for c in clients if receipt["company"] and _plain(c.get("company_name")) == _plain(receipt["company"])]
    if len(by_id) == 1:
        return {"client_id": by_id[0]["id"], "matched_by": "cin", "candidates": [show(by_id[0])], "note": ""}
    if len(by_id) > 1 or len(by_name) > 1:
        return {"client_id": None, "matched_by": "", "candidates": [show(c) for c in (by_id or by_name)[:6]],
                "note": "This company is in your client list more than once. Please pick one."}
    if by_name:
        other = ident and _ids(by_name[0]) and ident not in _ids(by_name[0])
        return {"client_id": None if other else by_name[0]["id"], "matched_by": "" if other else "name",
                "candidates": [show(by_name[0])],
                "note": "The name is the same, but the CIN on the client is different. Please confirm." if other else ""}
    mine, near = _core(receipt["company"]), []
    for c in clients:
        people = [p.get("name") for p in c.get("contact_persons") or [] if isinstance(p, dict)]
        if mine and any(_plain(p) == _plain(receipt["company"]) for p in people if p):
            near.append((1.0, c))
        else:
            score = difflib.SequenceMatcher(None, mine, _core(c.get("company_name"))).ratio() if mine else 0
            if score >= .55:
                near.append((score, c))
    near.sort(key=lambda x: -x[0])
    return {"client_id": None, "matched_by": "", "candidates": [show(c) for _, c in near[:5]],
            "note": "No client has this name or CIN. Is it one of these?" if near
            else "No client has this name or CIN. Please pick the client."}


# ── where does the amount go ─────────────────────────────────────────────────
async def _places(client_ids: List[str], user: User, compliance_id: Optional[str] = None) -> Dict[str, List[dict]]:
    """{client id: the tracker rows of that client}, open compliances only (plus the one the person is looking at)."""
    allowed = get_allowed_categories(user, write=True)
    query: dict = {} if allowed is None else {"category": {"$in": allowed}}
    masters = {m["id"]: m for m in await db.compliance_masters.find(query, {"_id": 0}).to_list(5000)
               if not m.get("is_closed") or m["id"] == compliance_id}
    rows = await db.compliance_assignments.find(
        {"client_id": {"$in": client_ids}, "compliance_id": {"$in": list(masters)}},
        {"_id": 0, "id": 1, "client_id": 1, "compliance_id": 1, "govt_fees_amount": 1, "govt_fees_srn": 1}
    ).to_list(20000) if client_ids and masters else []
    out: Dict[str, List[dict]] = {c: [] for c in client_ids}
    for r in rows:
        m = masters[r["compliance_id"]]
        out[r["client_id"]].append({
            "compliance_id": m["id"], "assignment_id": r["id"], "name": m.get("name") or "", "fy_year": m.get("fy_year") or "",
            "period_label": m.get("period_label") or "", "category": m.get("category") or "OTHER",
            "amount": _money(r.get("govt_fees_amount")), "srn": (r.get("govt_fees_srn") or "").strip()})
    return out


def choose_place(receipt: dict, rows: List[dict], compliance_id: Optional[str] = None) -> dict:
    """{"place", "places", "note"}: the tracker row this receipt pays for, or "direct" (a payment of its own)."""
    codes = _same_form(form_codes(receipt["form"]))
    fits = [r for r in rows if codes & form_codes(r["name"])
            or (r["compliance_id"] == compliance_id and not form_codes(r["name"]) and r["category"] == "ROC")]
    free = sorted((r for r in fits if not r["srn"]), key=lambda r: r["fy_year"], reverse=True)
    here = next((r for r in free if r["compliance_id"] == compliance_id), None)
    year = [r for r in free if r["fy_year"] == receipt["fy_year"]]
    pick, note = None, ""
    early = here and codes & set(YEARLY) and receipt["fy_year"] and here["fy_year"] > receipt["fy_year"]
    if early:          # paid before that year was over, so it cannot be that year's return
        pick = year[0] if len(year) == 1 else None
        note = f"This was paid before FY {here['fy_year']} ended, so it looks like FY {receipt['fy_year']}. Please check the year."
    elif here:
        pick = here
    elif compliance_id:
        full = next((r for r in fits if r["compliance_id"] == compliance_id), None)
        note = (f"This row already has SRN {full['srn']}, so this receipt is kept as a payment of its own." if full else
                f"This is a {receipt['form'] or 'different'} receipt, not one for this compliance. Please check where it goes.")
        pick = year[0] if len(year) == 1 and not full else None
    elif len(year) == 1:
        pick = year[0]
    elif free:
        pick = free[0]
        note = ("It fits more than one compliance. Please pick the year." if len(free) > 1 else
                f"The receipt looks like it is for FY {receipt['fy_year']}, but the tracker has FY {free[0]['fy_year'] or 'not set'}.")
    if pick and pick["amount"] and abs(pick["amount"] - receipt["amount"]) >= 1:
        note = f"This row has ₹{pick['amount']:,.0f} typed in. Saving changes it to ₹{receipt['amount']:,.0f}."
    return {"place": pick["assignment_id"] if pick else "direct", "places": free, "note": note}


async def _already_added(srns: List[str]) -> Dict[str, str]:
    """{SRN: where it is already recorded}."""
    srns = sorted({s.upper() for s in srns if s})
    if not srns:
        return {}
    same = {"$regex": r"^\s*(" + "|".join(map(re.escape, srns)) + r")\s*$", "$options": "i"}
    found = {}
    for r in await db.compliance_assignments.find({"govt_fees_srn": same}, {"_id": 0}).to_list(500):
        m = await db.compliance_masters.find_one({"id": r["compliance_id"]}, {"_id": 0, "name": 1, "fy_year": 1}) or {}
        found[r["govt_fees_srn"].strip().upper()] = " · ".join(
            filter(None, [r.get("client_name"), m.get("name"), m.get("fy_year") and f"FY {m['fy_year']}"]))
    fees = await db.standalone_govt_fees.find({"srn": same}, {"_id": 0}).to_list(500)
    names = {c["id"]: c.get("company_name") for c in await db.clients.find(
        {"id": {"$in": [f.get("client_id") for f in fees]}}, {"_id": 0, "id": 1, "company_name": 1}).to_list(500)}
    for f in fees:
        found.setdefault(f["srn"].strip().upper(), " · ".join(filter(None, [names.get(f.get("client_id")), f.get("title"), "Direct payment"])))
    return found


CLIENT_FIELDS = {"_id": 0, "id": 1, "company_name": 1, "cin": 1, "llpin": 1, "contact_persons": 1}


@router.post("/receipts/read")
async def read_receipts(
    files: List[UploadFile] = File(...),
    compliance_id: Optional[str] = Form(None),
    client_id: Optional[str] = Form(None),
    current_user: User = Depends(check_module_permission("compliance", "create")),
):
    """Read receipts and propose, for each, the company and the place. Saves nothing.

    ``compliance_id`` / ``client_id`` say from which compliance or row the files were uploaded: they settle a tie and
    raise a question when the receipt says something else; they never override what the receipt says.
    """
    if len(files) > MAX_FILES:
        raise HTTPException(400, f"Please upload up to {MAX_FILES} receipts at a time")
    rows, scans = [], 0
    for upload in files:
        name = (upload.filename or "receipt.pdf").rsplit("/", 1)[-1]
        why = "No MCA receipt was found in this file. You can fill in the details yourself."
        found: List[dict] = []
        raw = await read_upload(upload, MAX_BYTES)
        picture = name.lower().endswith((".jpg", ".jpeg", ".png"))
        if len(raw) > MAX_BYTES:
            why = "This file is larger than 8 MB."
        elif not picture and not raw[:1024].lstrip().startswith(b"%PDF"):
            why = "This is not a PDF or a photo."
        else:
            try:
                pages = [] if picture else await aside(_pdf_pages, raw)
                found = split_receipts(pages)
                if not found and sum(len(p.strip()) for p in pages) < 60:
                    if scans >= MAX_SCANS:
                        why = f"Only {MAX_SCANS} scanned files are read at a time. Please upload this one again."
                    else:
                        scans += 1
                        found = split_receipts([await aside(_scan_text, raw, picture)])
                        for r in found:
                            r["notes"].append("Read from a scan. Please check the SRN and the amount.")
            except Exception as exc:
                logger.warning("Receipt could not be read (%s)", type(exc).__name__)
                why = "This file could not be opened. It may be damaged or locked with a password."
        if not found:
            rows.append({"key": uuid.uuid4().hex, "file": name, "status": "unreadable", "notes": [why], "srn": "", "cin": "",
                         "company": "", "form": "", "amount": 0, "normal": 0, "additional": 0, "payment_date": None,
                         "fy_year": "", "client_id": None, "matched_by": "", "candidates": [], "place": "direct", "places": []})
        rows += [{"key": uuid.uuid4().hex, "file": name, **r} for r in found]

    clients = await db.clients.find({}, CLIENT_FIELDS).to_list(50000)
    good = [r for r in rows if r.get("status") != "unreadable"]
    added = await _already_added([r["srn"] for r in good])
    for r in good:
        who = find_company(r, clients)
        if not who["client_id"] and client_id and any(c["id"] == client_id for c in who["candidates"]):
            who["candidates"].sort(key=lambda c: c["id"] != client_id)
        r.update(client_id=who["client_id"], matched_by=who["matched_by"], candidates=who["candidates"])
        if who["note"]:
            r["notes"].append(who["note"])
    spots = await _places(sorted({r["client_id"] for r in good if r["client_id"]}), current_user, compliance_id)
    seen, taken = set(), set()
    for r in good:
        if r["srn"] in seen or r["srn"] in added:
            r.update(status="duplicate", place="direct", places=[],
                     notes=[f"Already added: {added[r['srn']]}" if r["srn"] in added else "The same receipt is in this upload twice."])
            continue
        seen.add(r["srn"])
        to = choose_place(r, spots.get(r["client_id"], []), compliance_id)
        if to["place"] in taken:
            to.update(place="direct", note="Another receipt in this upload already goes to that compliance, so this one is kept "
                                           "as a payment of its own.")
        elif to["place"] != "direct":
            taken.add(to["place"])
        r.update(place=to["place"], places=to["places"])
        if r["client_id"] and to["note"]:
            r["notes"].append(to["note"])
        if client_id and r["client_id"] and r["client_id"] != client_id:
            r["notes"].insert(0, "This receipt belongs to another company, not to the row you opened.")
        r["status"] = "check" if r["notes"] or not r["client_id"] else "ready"
    return {"items": rows}


class PlacesIn(BaseModel):
    client_id: str
    form: str = ""
    fy_year: str = ""
    amount: float = 0
    compliance_id: Optional[str] = None


@router.post("/receipts/places")
async def receipt_places(data: PlacesIn, current_user: User = Depends(check_module_permission("compliance", "create"))):
    rows = (await _places([data.client_id], current_user, data.compliance_id))[data.client_id]
    return choose_place(data.model_dump(), rows, data.compliance_id)


class ReceiptRow(BaseModel):
    key: str = ""
    client_id: str
    srn: str
    amount: float
    form: str = ""
    payment_date: Optional[str] = None
    fy_year: str = ""
    cin: str = ""
    company: str = ""
    normal: float = 0
    additional: float = 0
    file: str = ""
    place: str = "direct"                 # an assignment id, or "direct"
    bill_in_next_cycle: bool = False


class ReceiptsIn(BaseModel):
    rows: List[ReceiptRow] = Field(max_length=MAX_FILES * 5)


async def _save_one(row: ReceiptRow, user: User) -> dict:
    srn = re.sub(r"\s", "", row.srn).upper()
    if not srn or row.amount <= 0:
        return {"error": "The SRN and the amount are needed"}
    try:
        day = date.fromisoformat((row.payment_date or "")[:10]).isoformat()
    except ValueError:
        return {"error": "The payment date is needed"}
    client = await db.clients.find_one({"id": row.client_id}, {"_id": 0, "id": 1, "company_name": 1})
    if not client:
        return {"error": "Please pick the client"}
    added = await _already_added([srn])
    if srn in added:
        return {"error": f"Already added: {added[srn]}"}
    receipt = {"srn": srn, "cin": row.cin, "company": row.company, "form": row.form, "normal": row.normal,
               "additional": row.additional, "file": row.file[:200], "added_by": user.id, "added_at": _now()}
    if row.place != "direct":
        spot = next((r for r in (await _places([row.client_id], user, None))[row.client_id] if r["assignment_id"] == row.place), None)
        if not spot:      # a closed compliance that the person is looking at
            a = await db.compliance_assignments.find_one({"id": row.place, "client_id": row.client_id}, {"_id": 0})
            spot = next((r for r in (await _places([row.client_id], user, a["compliance_id"]))[row.client_id]
                         if r["assignment_id"] == row.place), None) if a else None
        if not spot:
            return {"error": "That compliance is no longer there for this client"}
        if spot["srn"]:
            return {"error": f"That compliance already has SRN {spot['srn']}"}
        await update_assignment_govt_fee(spot["compliance_id"], row.place, GovtFeeUpdate(
            govt_fees_amount=row.amount, govt_fees_srn=srn, bill_in_next_cycle=row.bill_in_next_cycle), user)
        await db.compliance_assignments.update_one({"id": row.place}, {"$set": {"payment_date": day, "govt_fee_receipt": receipt}})
        # a fee shows in All Payments and in the client's bill only when the compliance is marked as having one
        await db.compliance_masters.update_one({"id": spot["compliance_id"], "govt_fees": {"$ne": True}}, {"$set": {"govt_fees": True}})
        return {"place": row.place, "compliance_id": spot["compliance_id"], "client_name": client.get("company_name")}
    now = _now()
    doc = {"id": str(uuid.uuid4()), "client_id": row.client_id, "title": (row.form or "MCA fee").strip()[:200], "category": "ROC",
           "period_label": None, "fy_year": row.fy_year or fy_of(day), "due_date": None, "payment_date": day,
           "amount": round(row.amount, 2), "srn": srn, "notes": None, "status": "paid", "is_standalone": True,
           "reimbursed": False, "reimbursed_amount": None, "bill_in_next_cycle": bool(row.bill_in_next_cycle),
           "created_at": now, "updated_at": now, "created_by": user.id, "govt_fee_receipt": receipt}
    if row.bill_in_next_cycle:
        doc["govt_fee_deferred_at"] = now
    res = await db.standalone_govt_fees.update_one({"srn": srn}, {"$setOnInsert": doc}, upsert=True)
    if res.upserted_id is None:
        return {"error": "Already added"}
    return {"place": "direct", "id": doc["id"], "client_name": client.get("company_name")}


@router.post("/receipts/save")
async def save_receipts(data: ReceiptsIn, current_user: User = Depends(check_module_permission("compliance", "create"))):
    """Save the confirmed rows one by one; a row that cannot be saved says why and does not stop the others."""
    results = [{"key": row.key, "srn": row.srn, **await _save_one(row, current_user)} for row in data.rows]
    done = [r for r in results if not r.get("error")]
    return {"saved": len(done), "failed": len(results) - len(done), "results": results}
