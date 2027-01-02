"""
databridge_bills.py - which invoices a bank receipt or payment settles, and one payment split over several ledgers.

An open bill is a sales invoice (for money received) or a purchase bill (for money paid) in Databridge, less the returns
against it and what other bank lines already settle. Nothing extra is stored for that: a bank line keeps
  bills  [{"doc_id", "ref", "amount"}]        doc_id is "" for a bill number typed by hand
  splits [{"ledger", "group", "amount"}]      together the whole amount of the line
and the balance is worked out from there, so undoing or deleting never leaves a wrong figure behind.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Tuple

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from backend import databridge_tally as dt
from backend.databridge_common import db, get_client, norm, require_use
from backend.dependencies import get_current_user
from backend.models import User

router = APIRouter(prefix="/databridge/bank", tags=["Databridge"])

_COMMON = {"pvt", "ltd", "private", "limited", "llp", "and", "co", "company", "the", "ms", "m", "s", "mr", "mrs", "shri", "smt", "india", "opc", "huf"}


def _words(name: Any) -> List[str]:
    return [w for w in re.findall(r"[a-z0-9]+", str(name or "").lower()) if w not in _COMMON]


def same_party(a: Any, b: Any) -> bool:
    """"KRISHNA TRADER" from a narration and "Krishna Traders Pvt Ltd": banks cut names short and leave words out."""
    x, y = _words(a), _words(b)
    if not x or not y:
        return False
    jx, jy = "".join(x), "".join(y)
    short, long = sorted((jx, jy), key=len)
    if len(short) >= 6 and long.startswith(short):
        return True
    few, many = sorted((x, y), key=len)
    return len("".join(few)) >= 6 and len(few) >= 2 and all(w in many for w in few)


def side_of(line: Dict[str, Any]) -> str:
    """Money received settles sales invoices, money paid settles purchase bills."""
    return "sales" if dt.r2(line.get("credit")) > 0 else "purchase"


def amount_of(line: Dict[str, Any]) -> float:
    return dt.r2(line.get("credit")) or dt.r2(line.get("debit"))


def party_ledger(doc: Dict[str, Any]) -> str:
    return dt.xml_text((doc.get("ledgers") or {}).get("party") or doc.get("party_name"))


async def open_bills(client_id: str, kind: str, leave_out_line: str = "") -> List[Dict[str, Any]]:
    """Every bill of this side with something left on it, oldest first."""
    docs = await db.databridge_documents.find(
        {"client_id": client_id, "kind": kind},
        {"_id": 0, "id": 1, "party_name": 1, "party_gstin": 1, "ledgers": 1, "invoice_no": 1, "invoice_date": 1, "total": 1, "tds": 1,
         "is_return": 1, "original_no": 1}).to_list(50000)
    bills: Dict[str, Dict[str, Any]] = {}
    at: Dict[Tuple[str, str], str] = {}
    for d in docs:
        if d.get("is_return") or not d.get("invoice_no"):
            continue
        total = round(dt.r2(d.get("total")) - dt.r2((d.get("tds") or {}).get("amount")), 2)
        led = party_ledger(d)
        bills[d["id"]] = {"doc_id": d["id"], "ref": dt.xml_text(d["invoice_no"]), "date": d.get("invoice_date") or "", "party": d.get("party_name") or "",
                          "ledger": led, "total": total, "returned": 0.0, "settled": 0.0}
        at[(norm(led), norm(d["invoice_no"]))] = d["id"]
    for d in docs:                                                 # a return takes off the bill it is against
        b = bills.get(at.get((norm(party_ledger(d)), norm(d.get("original_no"))), "")) if d.get("is_return") and d.get("original_no") else None
        if b:
            b["returned"] = round(b["returned"] + dt.r2(d.get("total")), 2)
    async for l in db.databridge_bank_lines.find({"client_id": client_id, "bills.0": {"$exists": True}}, {"_id": 0, "id": 1, "bills": 1}):
        if l["id"] == leave_out_line:
            continue
        for x in l["bills"]:
            if x.get("doc_id") in bills:
                bills[x["doc_id"]]["settled"] = round(bills[x["doc_id"]]["settled"] + dt.r2(x.get("amount")), 2)
    out = []
    for b in bills.values():
        b["open"] = round(b["total"] - b["returned"] - b["settled"], 2)
        if b["open"] >= 0.01:
            out.append(b)
    return sorted(out, key=lambda b: (b["date"] or "9999", b["ref"]))


def number_in_text(ref: str, text: str) -> bool:
    """Is this bill number written in the narration? Short plain numbers ("36") turn up by accident, so they do not count."""
    r = re.sub(r"[^a-z0-9]", "", ref.lower())
    return len(r) >= 5 and bool(re.search(r"\d", r)) and r in re.sub(r"[^a-z0-9]", "", text.lower())


def suggest(line: Dict[str, Any], bills: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """[{"doc_id", "ref", "amount"}] when it is clear what this line settles, else []."""
    amount, text = amount_of(line), str(line.get("narration") or "")
    take = lambda rows: [{"doc_id": b["doc_id"], "ref": b["ref"], "amount": b["open"]} for b in rows]      # noqa: E731
    mine = [b for b in bills if (line.get("ledger") and norm(b["ledger"]) == norm(line["ledger"])) or same_party(line.get("party"), b["party"])]
    named = [b for b in bills if number_in_text(b["ref"], text)]
    if named and len({b["ledger"].lower() for b in named}) == 1:
        total = round(sum(b["open"] for b in named), 2)
        if abs(total - amount) < 0.01:
            return take(named)
        if len(named) == 1 and amount < total and (named[0] in mine or not mine):
            return [{"doc_id": named[0]["doc_id"], "ref": named[0]["ref"], "amount": amount}]        # part payment of the bill it names
    if len({b["ledger"].lower() for b in mine}) != 1:
        return []
    exact = [b for b in mine if abs(b["open"] - amount) < 0.01]
    if len(exact) == 1:
        return take(exact)
    if exact:
        return []                                                  # two bills of the same amount: a person decides
    if len(mine) > 1 and abs(sum(b["open"] for b in mine) - amount) < 0.01:
        return take(mine)                                          # everything that was open, paid in one go
    return []


async def _line_or_404(user: User, line_id: str) -> Dict[str, Any]:
    ln = await db.databridge_bank_lines.find_one({"id": line_id}, {"_id": 0})
    if not ln:
        raise HTTPException(404, "Line not found.")
    await get_client(user, ln["client_id"])
    return ln


def _can_change(ln: Dict[str, Any]) -> None:
    if ln.get("exported"):
        raise HTTPException(409, "This line was already exported. Re-open its batch under Export history first.")


@router.get("/lines/{line_id}/bills")
async def bills_for_line(line_id: str, current_user: User = Depends(get_current_user)):
    """The open bills this line could settle: the same party's first, and what Databridge would choose."""
    require_use(current_user)
    ln = await _line_or_404(current_user, line_id)
    bills = await open_bills(ln["client_id"], side_of(ln), leave_out_line=line_id)
    for b in bills:
        b["mine"] = bool((ln.get("ledger") and norm(b["ledger"]) == norm(ln["ledger"])) or same_party(ln.get("party"), b["party"]))
    chosen = {x.get("doc_id") for x in ln.get("bills") or []}
    keep = sorted(bills, key=lambda b: (b["doc_id"] not in chosen, not b["mine"]))[:400]
    return {"line": ln, "side": side_of(ln), "amount": amount_of(ln), "bills": keep, "chosen": ln.get("bills") or [],
            "suggested": [] if ln.get("bills") else suggest(ln, bills)}


class BillsBody(BaseModel):
    bills: List[Dict[str, Any]] = Field(default_factory=list)


@router.put("/lines/{line_id}/bills")
async def set_bills(line_id: str, body: BillsBody, current_user: User = Depends(get_current_user)):
    """Keep which bills this line settles. An empty list takes the matching away again."""
    require_use(current_user)
    ln = await _line_or_404(current_user, line_id)
    _can_change(ln)
    if not body.bills:
        await db.databridge_bank_lines.update_one({"id": line_id}, {"$set": {"bills": []}})
        return {**ln, "bills": []}
    if ln.get("vtype") == "Contra":
        raise HTTPException(400, "This line moves money between your own accounts, so it settles no bill.")
    open_now = {b["doc_id"]: b for b in await open_bills(ln["client_id"], side_of(ln), leave_out_line=line_id)}
    keep: List[Dict[str, Any]] = []
    ledgers: Dict[str, str] = {}
    for x in body.bills[:200]:
        amt, doc_id = dt.r2(x.get("amount")), str(x.get("doc_id") or "")
        ref = dt.xml_text(x.get("ref"))
        if amt <= 0:
            continue
        if doc_id:
            b = open_now.get(doc_id)
            if not b:
                raise HTTPException(409, f"Bill {ref or ''} is no longer open. Close this box and open it again.")
            if amt > b["open"] + 0.005:
                raise HTTPException(400, f"Only {b['open']:,.2f} is open on bill {b['ref']}.")
            ref = b["ref"]
            ledgers[b["ledger"].lower()] = b["ledger"]
        elif not ref:
            raise HTTPException(400, "Type the bill number.")
        if any(k["ref"].lower() == ref.lower() for k in keep):
            raise HTTPException(400, f"Bill {ref} is there twice.")
        keep.append({"doc_id": doc_id, "ref": ref, "amount": amt})
    if len(ledgers) > 1:
        raise HTTPException(400, "These bills are of different parties. Split the line first, one part for each party.")
    sets: Dict[str, Any] = {"bills": keep, "bills_how": "you"}
    splits = ln.get("splits") or []
    room = amount_of(ln)
    if splits:
        part = next((s for s in splits if s.get("group") in dt.PARTY_GROUPS), splits[0])
        room = dt.r2(part.get("amount"))
        if ledgers and part["ledger"].lower() not in ledgers:
            raise HTTPException(400, f"The first party in this split is {part['ledger']}, but the bill is of {next(iter(ledgers.values()))}.")
    elif ledgers:
        sets.update(_party_side(ln, next(iter(ledgers.values())), "you"))
    elif not ln.get("ledger"):
        raise HTTPException(400, "Choose the party's ledger for this line first.")
    if round(sum(k["amount"] for k in keep), 2) > room + 0.005:
        raise HTTPException(400, f"The bills add up to more than {room:,.2f}.")
    await db.databridge_bank_lines.update_one({"id": line_id}, {"$set": sets})
    return {**ln, **sets}


def _party_side(ln: Dict[str, Any], ledger: str, how: str) -> Dict[str, Any]:
    return {"ledger": ledger, "group": "Sundry Debtors" if side_of(ln) == "sales" else "Sundry Creditors", "vtype": "", "how": how}


class MatchBody(BaseModel):
    statement_id: str


@router.post("/match")
async def match_statement(body: MatchBody, current_user: User = Depends(get_current_user)):
    """Match every line of a statement to its bills where there is only one answer. Lines already decided stay as they are."""
    require_use(current_user)
    s = await db.databridge_statements.find_one({"id": body.statement_id}, {"_id": 0})
    if not s:
        raise HTTPException(404, "Statement not found.")
    await get_client(current_user, s["client_id"])
    pools = {k: await open_bills(s["client_id"], k) for k in ("sales", "purchase")}
    rows = await db.databridge_bank_lines.find({"statement_id": body.statement_id, "exported": {"$ne": True}}, {"_id": 0}).sort("seq", 1).to_list(20100)
    todo = [r for r in rows if not r.get("bills") and not r.get("splits") and r.get("vtype") != "Contra"]
    matched = 0
    for r in todo:
        pool = pools[side_of(r)]
        got = suggest(r, pool)
        if not got:
            continue
        first = next(b for b in pool if b["doc_id"] == got[0]["doc_id"])
        if r.get("how") in ("rule", "you") and norm(r.get("ledger")) != norm(first["ledger"]) and not same_party(r.get("ledger"), first["party"]):
            continue                                               # a person gave this line another ledger
        await db.databridge_bank_lines.update_one({"id": r["id"]}, {"$set": {"bills": got, "bills_how": "auto", **_party_side(r, first["ledger"], "bill")}})
        for g in got:
            b = next(x for x in pool if x["doc_id"] == g["doc_id"])
            b["open"] = round(b["open"] - g["amount"], 2)
        pools[side_of(r)] = [b for b in pool if b["open"] >= 0.01]
        matched += 1
    return {"matched": matched, "looked_at": len(todo)}


class SplitBody(BaseModel):
    splits: List[Dict[str, Any]] = Field(default_factory=list)


@router.put("/lines/{line_id}/splits")
async def set_splits(line_id: str, body: SplitBody, current_user: User = Depends(get_current_user)):
    """Share one bank line over several ledgers. An empty list makes it one ledger again."""
    require_use(current_user)
    from backend.databridge_bank import CASH_GROUPS
    ln = await _line_or_404(current_user, line_id)
    _can_change(ln)
    rows = [{"ledger": dt.xml_text(x.get("ledger")), "group": str(x.get("group") or "").strip(), "amount": dt.r2(x.get("amount"))} for x in body.splits[:50]]
    rows = [x for x in rows if x["ledger"] or x["amount"]]
    if not rows:
        await db.databridge_bank_lines.update_one({"id": line_id}, {"$set": {"splits": []}})
        return {**ln, "splits": []}
    if len(rows) < 2:
        raise HTTPException(400, "A split needs two or more ledgers.")
    for x in rows:
        if not x["ledger"]:
            raise HTTPException(400, "Choose a ledger for every part.")
        if x["amount"] == 0:
            raise HTTPException(400, f"Type the amount for {x['ledger']}.")
        if x["group"] in CASH_GROUPS:
            raise HTTPException(400, f"{x['ledger']} is a bank or cash account. Money moved between your own accounts cannot be part of a split.")
    total, want = round(sum(x["amount"] for x in rows), 2), amount_of(ln)
    if abs(total - want) >= 0.005:
        raise HTTPException(400, f"The parts add up to {total:,.2f}, but the bank line is {want:,.2f}.")
    if len({x["ledger"].lower() for x in rows}) < len(rows):
        raise HTTPException(400, "The same ledger is there twice. Put its amount in one part.")
    sets = {"splits": rows, "ledger": rows[0]["ledger"], "group": rows[0]["group"], "vtype": "", "how": "you", "bills": []}
    await db.databridge_bank_lines.update_one({"id": line_id}, {"$set": sets})
    return {**ln, **sets}
