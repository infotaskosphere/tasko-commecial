"""Learning shared by ChatPilot and Documents Depot: what a message meant, remembered so the same mistake is not made twice.

It learns in two ways:
  * From the team: a message ChatPilot did not understand is given its meaning on the page ("this means a GST
    registration checklist"), a Depot request is answered with a file the team picked, or a Depot message is marked
    "not a document request".
  * From the conversation: when ChatPilot did not understand a message and the person's next message (within a few
    minutes) was understood, the first wording is linked to that meaning.

A later message is matched to what was learned by wording, allowing for small changes (word order, spelling,
extra words). Everything learned is listed on the page and can be removed. One record per (scope, key, wording).
"""
from __future__ import annotations

import re
import uuid
from datetime import datetime, timezone
from difflib import SequenceMatcher
from typing import Any, Dict, List, Optional

from backend.dependencies import db

COLL = "assistant_learning"
STOP = {"the", "a", "an", "is", "are", "am", "i", "me", "my", "you", "your", "we", "our", "to", "for", "of", "and", "or", "in",
        "on", "please", "pls", "plz", "kindly", "sir", "madam", "mam", "ji", "bhai", "hi", "hello", "hey", "can", "could", "will",
        "would", "do", "does", "it", "this", "that", "with", "send", "share", "give", "need", "want", "required", "us", "be", "have", "has"}


def norm(text: Any) -> str:
    s = str(text or "").lower()
    s = re.sub(r"[^a-z0-9\u0900-\u097f\u0a80-\u0aff]+", " ", s)
    return " ".join(s.split())


def tokens(text: Any) -> List[str]:
    out = []
    for w in norm(text).split():
        if w in STOP or len(w) < 2:
            continue
        w = w[:-1] if len(w) > 4 and w.endswith("s") else w      # documents -> document, returns -> return
        out.append(w)
    return out


def similarity(a: Any, b: Any) -> float:
    """0..1: how alike two messages are, by their words (any order) and by spelling."""
    na, nb = norm(a), norm(b)
    if not na or not nb:
        return 0.0
    if na == nb:
        return 1.0
    ta, tb = set(tokens(na)), set(tokens(nb))
    jac = len(ta & tb) / len(ta | tb) if ta and tb else 0.0
    seq = SequenceMatcher(None, na, nb).ratio()
    soft = 0.0
    if ta and tb:          # words that are spelt nearly the same count as the same ("registartion" ~ "registration")
        hits = sum(1 for w in ta if w in tb or any(SequenceMatcher(None, w, x).ratio() >= 0.85 for x in tb))
        soft = hits / max(len(ta), len(tb))
    return max(jac, seq, soft * 0.97)


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


async def learn(scope: str, phrase: str, meaning: Dict[str, Any], *, key: Optional[str] = None, source: str = "team",
                by: Optional[str] = None) -> Optional[dict]:
    """Remember that `phrase` means `meaning` (for this scope and key). The same wording again updates the record."""
    n = norm(phrase)
    if not n or len(n) > 600:
        return None
    existing = await db[COLL].find_one({"scope": scope, "key": key, "norm": n}, {"_id": 0})
    t = now_iso()
    if existing:
        same = existing.get("meaning") == meaning
        upd = {"meaning": meaning, "updated_at": t, "active": True,
               "confirmations": int(existing.get("confirmations") or 1) + (1 if same else 0) if same else 1}
        if source == "team" or existing.get("source") != "team":
            upd["source"] = source
        if by:
            upd["by"] = by
        await db[COLL].update_one({"id": existing["id"]}, {"$set": upd})
        return {**existing, **upd}
    doc = {"id": uuid.uuid4().hex, "scope": scope, "key": key, "phrase": str(phrase)[:600], "norm": n, "tokens": tokens(n),
           "meaning": meaning, "source": source, "by": by, "confirmations": 1, "hits": 0, "active": True, "created_at": t, "updated_at": t}
    await db[COLL].insert_one(dict(doc))
    return doc


async def recall(scope: str, text: str, *, key: Optional[str] = None, min_sim: float = 0.82,
                 min_confirmations: int = 1) -> Optional[dict]:
    """The learned meaning closest to `text`, if one is close enough. Counts the use."""
    n = norm(text)
    if not n:
        return None
    q: Dict[str, Any] = {"scope": scope, "active": True}
    if key is not None:
        q["key"] = key
    rows = await db[COLL].find(q, {"_id": 0}).sort("updated_at", -1).to_list(2000)
    best, best_sim = None, 0.0
    for r in rows:
        if int(r.get("confirmations") or 1) < min_confirmations:
            continue
        sim = similarity(n, r.get("norm"))
        # Very short messages ("ok", "yes") must match exactly, or they would match everything.
        if len(n.split()) <= 2 and sim < 1.0:
            continue
        if sim > best_sim:
            best, best_sim = r, sim
    if not best or best_sim < min_sim:
        return None
    await db[COLL].update_one({"id": best["id"]}, {"$inc": {"hits": 1}, "$set": {"last_used_at": now_iso()}})
    return {**best, "similarity": round(best_sim, 3)}


async def forget(learning_id: str, scope: Optional[str] = None) -> bool:
    q: Dict[str, Any] = {"id": learning_id}
    if scope:
        q["scope"] = scope
    r = await db[COLL].delete_one(q)
    return bool(r.deleted_count)


async def list_learned(scope: str, limit: int = 300) -> List[dict]:
    return await db[COLL].find({"scope": scope}, {"_id": 0, "tokens": 0}).sort("updated_at", -1).to_list(limit)
