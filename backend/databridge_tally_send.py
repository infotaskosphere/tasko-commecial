"""
databridge_tally_send.py - an export batch sent straight into Tally by the OneNexa software on the office computer.

Tally answers only on the computer it runs on, so the server never talks to it. The web page takes the batch from here in
pieces (one voucher each), hands them to the OneNexa software (dsc-agent/modules/tally.js), and brings every answer back:
  done    Tally made the voucher
  failed  Tally refused it, with its reason. It can be sent again, or given back for editing
  unsure  no answer came. It is never sent again by itself, because that could enter it twice: a person looks in Tally
What was answered is kept after every few vouchers, so a closed page or a power cut goes on from where it stopped.
"""
from __future__ import annotations

import xml.etree.ElementTree as ET
from typing import Any, Dict, List

import defusedxml.ElementTree as DET
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from backend.databridge_common import db, now_iso, require_use
from backend.dependencies import get_current_user
from backend.models import User

router = APIRouter(prefix="/databridge/tally-send", tags=["Databridge"])


async def _batch(user: User, batch_id: str) -> Dict[str, Any]:
    from backend.databridge import _batch_or_404
    require_use(user)
    b = await _batch_or_404(user, batch_id)
    if not b.get("direct"):
        raise HTTPException(400, "This export was made as files. Import the files in Tally yourself.")
    if b["status"] != "active":
        raise HTTPException(409, "This batch was re-opened, so it cannot be sent any more.")
    return b


def _state(b: Dict[str, Any]) -> Dict[str, Any]:
    t = b.get("tally") or {}
    done, failed, unsure = (t.get(k) or [] for k in ("done", "failed", "unsure"))
    return {"company": t.get("company") or b.get("tally_company") or "", "total": len(b.get("source_ids") or []), "done": len(done), "failed": failed, "unsure": unsure,
            "left": len(set(b.get("source_ids") or []) - set(done) - {x["id"] for x in [*failed, *unsure]}), "masters": t.get("masters") or {}, "at": t.get("at")}


@router.get("/{batch_id}")
async def pieces(batch_id: str, current_user: User = Depends(get_current_user)):
    """What is still to be sent: the masters, and one piece of XML for each voucher with its name in words."""
    b = await _batch(current_user, batch_id)
    st = _state(b)
    settled = set((b.get("tally") or {}).get("done") or []) | {x["id"] for x in [*st["failed"], *st["unsure"]]}
    masters: List[Dict[str, str]] = []
    vouchers: List[Dict[str, str]] = []
    ids = iter(b.get("sent_order") or b.get("source_ids") or [])      # the order of the vouchers in the files
    mine = set(b.get("source_ids") or [])
    for meta in b["files"]:
        if meta["kind"] not in ("masters", "vouchers"):
            continue
        f = await db.databridge_files.find_one({"batch_id": batch_id, "name": meta["name"]}, {"_id": 0, "content": 1})
        if not f:
            raise HTTPException(404, "The files of this export are no longer here.")
        for msg in DET.fromstring(bytes(f["content"])).iter("TALLYMESSAGE"):
            el = msg[0]
            xml = ET.tostring(el, encoding="unicode").strip()
            if el.tag != "VOUCHER":
                masters.append({"kind": {"LEDGER": "ledger", "UNIT": "unit", "STOCKITEM": "item"}[el.tag], "name": el.get("NAME") or "", "xml": xml})
                continue
            sid = next(ids, "")
            if sid in mine and sid not in settled:
                who = el.findtext("PARTYLEDGERNAME") or next((x.text or "" for x in el.findall("./LEDGERENTRIES.LIST/LEDGERNAME")), "")
                d = el.findtext("DATE") or ""
                label = " ".join(x for x in (el.findtext("VOUCHERTYPENAME"), el.findtext("VOUCHERNUMBER"), f"{d[6:8]}-{d[4:6]}-{d[:4]}", who) if x)
                vouchers.append({"id": sid, "label": label, "xml": xml})
    return {"state": st, "masters": masters if vouchers else [], "vouchers": vouchers, "count": b["count"], "sum": b["total"]}


class Answer(BaseModel):
    id: str
    ok: Any = None                                 # true = made, false = refused, null = no answer came
    label: str = ""
    message: str = ""


class AnswersBody(BaseModel):
    company: str = ""
    answers: List[Answer] = Field(default_factory=list)
    masters: Dict[str, Any] = Field(default_factory=dict)


@router.post("/{batch_id}/answers")
async def keep_answers(batch_id: str, body: AnswersBody, current_user: User = Depends(get_current_user)):
    b = await _batch(current_user, batch_id)
    t = b.get("tally") or {}
    done = list(t.get("done") or [])
    rest = {k: [x for x in t.get(k) or []] for k in ("failed", "unsure")}
    mine = set(b.get("source_ids") or [])
    for a in body.answers:
        if a.id not in mine or a.id in done:
            continue
        for k in rest:
            rest[k] = [x for x in rest[k] if x["id"] != a.id]
        if a.ok is True:
            done.append(a.id)
        else:
            rest["failed" if a.ok is False else "unsure"].append({"id": a.id, "label": a.label[:200], "message": a.message[:400]})
    t = {**t, "done": done, **rest, "company": (body.company or t.get("company") or "")[:160], "at": now_iso(), "by": current_user.id}
    if body.masters:
        t["masters"] = {"made": int(body.masters.get("made") or 0), "there": int(body.masters.get("there") or 0),
                        "failed": [{"name": str(x.get("name") or "")[:160], "message": str(x.get("message") or "")[:300]} for x in (body.masters.get("failed") or [])[:200]]}
        made = [str(n).lower() for n in (body.masters.get("names") or [])[:5000]]
        if made:
            await _remember_made(b["client_id"], made)
    await db.databridge_batches.update_one({"id": batch_id}, {"$set": {"tally": t}})
    return _state({**b, "tally": t})


async def _remember_made(client_id: str, names: List[str]) -> None:
    """Ledgers this client made in Databridge are in Tally now, so they need not go into the next masters file."""
    rows = await db.databridge_ledgers.find({"client_id": client_id, "exported": {"$ne": True}}, {"_id": 0, "id": 1, "name": 1}).to_list(50000)
    ids = [r["id"] for r in rows if r["name"].lower() in set(names)]
    if ids:
        await db.databridge_ledgers.update_many({"id": {"$in": ids}}, {"$set": {"exported": True}})


class SettleBody(BaseModel):
    ids: List[str] = Field(default_factory=list)   # empty = all of them


@router.post("/{batch_id}/again")
async def send_again(batch_id: str, body: SettleBody, current_user: User = Depends(get_current_user)):
    """Put refused vouchers, or ones a person did not find in Tally, back in line."""
    b = await _batch(current_user, batch_id)
    t = dict(b.get("tally") or {})
    for k in ("failed", "unsure"):
        t[k] = [x for x in t.get(k) or [] if (x["id"] not in body.ids if body.ids else k == "unsure")]
    await db.databridge_batches.update_one({"id": batch_id}, {"$set": {"tally": t}})
    return _state({**b, "tally": t})


@router.post("/{batch_id}/found")
async def found_in_tally(batch_id: str, body: SettleBody, current_user: User = Depends(get_current_user)):
    """A person looked: the vouchers without an answer are in Tally."""
    b = await _batch(current_user, batch_id)
    t = dict(b.get("tally") or {})
    hit = [x["id"] for x in t.get("unsure") or [] if x["id"] in body.ids]
    t["unsure"] = [x for x in t.get("unsure") or [] if x["id"] not in hit]
    t["done"] = [*(t.get("done") or []), *hit]
    await db.databridge_batches.update_one({"id": batch_id}, {"$set": {"tally": t}})
    return _state({**b, "tally": t})


@router.post("/{batch_id}/give-back")
async def give_back(batch_id: str, current_user: User = Depends(get_current_user)):
    """Take the refused vouchers out of this batch, so their invoices or bank lines can be corrected and exported again."""
    from backend.databridge import _release_sources
    b = await _batch(current_user, batch_id)
    t = dict(b.get("tally") or {})
    ids = [x["id"] for x in t.get("failed") or []]
    if not ids:
        raise HTTPException(400, "No voucher was refused.")
    keep = [i for i in b["source_ids"] if i not in set(ids)]
    await _release_sources({**b, "source_ids": ids})
    t["failed"] = []
    sets: Dict[str, Any] = {"tally": t, "source_ids": keep, "count": len(keep), "given_back": [*(b.get("given_back") or []), *ids]}
    if not keep:
        sets.update(status="reopened", reopened_at=now_iso(), reopened_by=current_user.id)
    await db.databridge_batches.update_one({"id": batch_id}, {"$set": sets})
    return {**_state({**b, **sets}), "given_back": len(ids), "empty": not keep}
