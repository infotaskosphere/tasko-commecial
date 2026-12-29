"""Business Partners: the people and firms who refer clients and who audit them.

One list per company (tenant-scoped collection ``business_partners``). A partner can hold either role or both:

* ``referrer`` — offered in every "Referred By" dropdown (client form, lead form, convert-to-client, invoicing
  quick-add client, admin Master Data client form);
* ``auditor``  — offered in every "Auditor" dropdown (client form, bulk auditor, Master Data) and in ROC Sphere's
  statutory auditor, where the membership number and FRN are filled from the partner.

Clients, leads and invoices keep storing the partner's *name* in ``referred_by`` / ``auditor`` (as they always
have), so existing reports, filters and exports keep working. Renaming a partner here renames it on every record.

The legacy ``/referrers`` and ``/auditors`` endpoints are served from this list (see ``legacy_*`` helpers used by
``server_modules/routes/auth_routes.py``); on first use the old lists and the names already typed on clients and
leads are imported, so nothing is lost.
"""
from __future__ import annotations

import re
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

from backend.governance_core import has_admin_page_tick
from backend.dependencies import db, get_current_user
from backend.models import User

router = APIRouter(prefix="/business-partners", tags=["Business Partners"])

ROLES = ("referrer", "auditor")
# "Our Client" is a built-in choice of the client form's Referred By (referred by an existing client), not a partner
NOT_A_PARTNER = {"our client", "self", "none", "na", "n/a", "-", "direct"}
DETAIL_FIELDS = ("firm_name", "contact_person", "phone", "email", "address", "city", "state", "pincode",
                 "pan", "membership_no", "firm_reg_no", "commission_type", "commission_value", "notes")
# where a partner's name is stored, per role: (collection, field)
USES = {"referrer": (("clients", "referred_by"), ("leads", "referred_by"), ("invoices", "referred_by")),
        "auditor": (("clients", "auditor"),)}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _clean_name(v: Any) -> str:
    return re.sub(r"\s+", " ", str(v or "")).strip()


def _name_q(name: str) -> dict:
    return {"name": {"$regex": f"^{re.escape(name)}$", "$options": "i"}}


def _require_admin(user: User) -> None:
    if getattr(user, "role", None) != "admin":
        raise HTTPException(status_code=403, detail="Only an admin can change business partner details.")


class PartnerIn(BaseModel):
    model_config = ConfigDict(extra="ignore")
    name: str = Field(..., min_length=1, max_length=200)
    roles: List[str] = Field(default_factory=lambda: ["referrer"])
    firm_name: Optional[str] = ""
    contact_person: Optional[str] = ""
    phone: Optional[str] = ""
    email: Optional[str] = ""
    address: Optional[str] = ""
    city: Optional[str] = ""
    state: Optional[str] = ""
    pincode: Optional[str] = ""
    pan: Optional[str] = ""
    membership_no: Optional[str] = ""
    firm_reg_no: Optional[str] = ""
    commission_type: Optional[str] = ""  # "percent" | "fixed" | ""
    commission_value: Optional[float] = None
    notes: Optional[str] = ""
    active: bool = True


def _normalise(body: Dict[str, Any]) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    for k in DETAIL_FIELDS:
        if k in body:
            v = body.get(k)
            if k == "commission_value":
                try:
                    out[k] = round(float(v), 2) if v not in (None, "") else None
                except (TypeError, ValueError):
                    raise HTTPException(400, "Commission must be a number.")
                if out[k] is not None and out[k] < 0:
                    raise HTTPException(400, "Commission cannot be negative.")
            elif k == "commission_type":
                out[k] = v if v in ("percent", "fixed") else ""
            elif k in ("pan", "firm_reg_no"):
                out[k] = _clean_name(v).upper()
            else:
                out[k] = _clean_name(v) if k != "notes" else str(v or "").strip()
    if out.get("commission_type") == "percent" and (out.get("commission_value") or 0) > 100:
        raise HTTPException(400, "Commission percentage cannot exceed 100.")
    if out.get("pan") and not re.fullmatch(r"[A-Z]{5}[0-9]{4}[A-Z]", out["pan"]):
        raise HTTPException(400, f"'{out['pan']}' is not a valid PAN.")
    if out.get("email") and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", out["email"]):
        raise HTTPException(400, f"'{out['email']}' is not a valid email address.")
    if "roles" in body:
        roles = [r for r in (body.get("roles") or []) if r in ROLES]
        if not roles:
            raise HTTPException(400, "Choose at least one role: Referrer or Auditor.")
        out["roles"] = sorted(set(roles))
    if "active" in body:
        out["active"] = bool(body.get("active"))
    return out


# ── import of the old lists (runs once per company, then only when new names appear) ──────────────


async def ensure_seeded() -> None:
    """Bring the old referrer / auditor lists, and names typed directly on clients and leads, into the partner list."""
    found: Dict[str, Dict[str, Any]] = {}

    def add(name: Any, role: str, source: str) -> None:
        n = _clean_name(name)
        if not n or n.lower() in NOT_A_PARTNER or len(n) > 200:
            return
        rec = found.setdefault(n.lower(), {"name": n, "roles": set(), "source": source})
        rec["roles"].add(role)

    for coll, role in (("referrers", "referrer"), ("auditors", "auditor")):
        try:
            async for d in db[coll].find({}, {"_id": 0, "name": 1}):
                add(d.get("name"), role, "old list")
        except Exception:  # the old collection may not exist
            pass
    for role, places in USES.items():
        for coll, field in places:
            if coll == "invoices":
                continue  # invoices copy the client's referrer; the client already brings it in
            try:
                for v in await db[coll].distinct(field):
                    add(v, role, f"{coll}")
            except Exception:
                pass
    if not found:
        return
    existing = {(_clean_name(d.get("name")).lower()): d
                async for d in db.business_partners.find({}, {"_id": 0, "id": 1, "name": 1, "roles": 1, "dismissed_roles": 1})}
    now = _now()
    for key, rec in found.items():
        have = existing.get(key)
        if have is None:
            await db.business_partners.insert_one({
                "id": str(uuid.uuid4()), "name": rec["name"], "roles": sorted(rec["roles"]), "active": True,
                **{k: "" for k in DETAIL_FIELDS if k != "commission_value"}, "commission_value": None,
                "imported_from": rec["source"], "created_at": now, "updated_at": now, "created_by": "import"})
        else:
            # a role someone removed from a dropdown is not brought back by the names still on old records
            new_roles = rec["roles"] - set(have.get("dismissed_roles") or [])
            if not new_roles <= set(have.get("roles") or []):
                await db.business_partners.update_one({"id": have["id"]}, {"$set": {
                    "roles": sorted(set(have.get("roles") or []) | new_roles), "deleted": False, "updated_at": now}})


async def _usage(name: str) -> Dict[str, int]:
    out = {}
    q = {"$regex": f"^{re.escape(name)}$", "$options": "i"}
    for key, (coll, field) in (("clients_referred", ("clients", "referred_by")), ("clients_audited", ("clients", "auditor")),
                               ("leads_referred", ("leads", "referred_by"))):
        try:
            out[key] = await db[coll].count_documents({field: q})
        except Exception:
            out[key] = 0
    return out


async def _rename_everywhere(old: str, new: str) -> Dict[str, int]:
    changed: Dict[str, int] = {}
    q = {"$regex": f"^{re.escape(old)}$", "$options": "i"}
    for places in USES.values():
        for coll, field in places:
            try:
                res = await db[coll].update_many({field: q}, {"$set": {field: new}})
                changed[f"{coll}.{field}"] = changed.get(f"{coll}.{field}", 0) + int(getattr(res, "modified_count", 0) or 0)
            except Exception:
                pass
    return changed


async def _get(pid: str) -> dict:
    doc = await db.business_partners.find_one({"id": pid, "deleted": {"$ne": True}}, {"_id": 0})
    if not doc:
        raise HTTPException(404, "Business partner not found.")
    return doc


# ── routes ───────────────────────────────────────────────────────────────────────────────────────────


@router.get("")
async def list_partners(role: Optional[str] = Query(None), include_inactive: bool = Query(True),
                        current_user: User = Depends(get_current_user)):
    await ensure_seeded()
    q: Dict[str, Any] = {"deleted": {"$ne": True}}
    if role in ROLES:
        q["roles"] = role
    if not include_inactive:
        q["active"] = {"$ne": False}
    rows = await db.business_partners.find(q, {"_id": 0}).sort("name", 1).to_list(5000)
    # usage counts in three grouped queries rather than per partner
    counts: Dict[str, Dict[str, int]] = {}
    for key, coll, field in (("clients_referred", "clients", "referred_by"), ("clients_audited", "clients", "auditor"),
                             ("leads_referred", "leads", "referred_by")):
        try:
            async for g in db[coll].aggregate([{"$match": {field: {"$nin": [None, ""]}}}, {"$group": {"_id": f"${field}", "n": {"$sum": 1}}}]):
                k = _clean_name(g.get("_id")).lower()
                counts.setdefault(k, {})[key] = counts.get(k, {}).get(key, 0) + int(g.get("n") or 0)
        except Exception:
            pass
    for r in rows:
        c = counts.get(_clean_name(r.get("name")).lower(), {})
        r["usage"] = {k: c.get(k, 0) for k in ("clients_referred", "clients_audited", "leads_referred")}
    return rows


# ── duplicates and merge ─────────────────────────────────────────────────────────────────────────────
# Possible duplicates are only shortlisted; nothing is merged until an admin presses Merge.

_TITLES = r"^(?:ca|cs|cma|adv|advocate|dr|mr|mrs|ms|shri|smt|m/s|messrs)\.?\s+"
_SUFFIX_WORDS = {"and", "co", "company", "associates", "associate", "assoc", "pvt", "private", "ltd", "limited", "llp",
                 "chartered", "accountants", "accountant", "firm", "the", "of"}


def _name_key(name: str) -> str:
    """'CA Suresh Shah & Co.' and 'suresh shah and co' give the same key."""
    n = re.sub(_TITLES, "", _clean_name(name).lower())
    words = [w for w in re.split(r"[^a-z0-9]+", n) if w]
    core = [w for w in words if w not in _SUFFIX_WORDS]
    return " ".join(core or words)


def _digits(v: Any) -> str:
    d = re.sub(r"\D", "", str(v or ""))
    return d[-10:] if len(d) >= 10 else ""


def _similar(a: str, b: str) -> bool:
    if not a or not b:
        return False
    if a == b:
        return True
    from difflib import SequenceMatcher
    if min(len(a), len(b)) >= 5 and SequenceMatcher(None, a, b).ratio() >= 0.88:
        return True  # spelling slips: "Ramesh Patel" / "Ramesh Patil"
    ta, tb = set(a.split()), set(b.split())
    # same words in another order, or one name is the other plus a word ("Suresh Shah" / "Suresh Kumar Shah")
    return len(ta) >= 2 and len(tb) >= 2 and (ta == tb or (ta <= tb or tb <= ta) and len(ta & tb) >= 2)


def _pair(a: str, b: str) -> str:
    return "|".join(sorted((a, b)))


@router.get("/duplicates")
async def find_duplicates(current_user: User = Depends(get_current_user)):
    """Groups of partners that look like the same person or firm, with the reasons."""
    await ensure_seeded()
    rows = await db.business_partners.find({"deleted": {"$ne": True}}, {"_id": 0}).to_list(5000)
    by_id = {r["id"]: r for r in rows}
    keys = {r["id"]: _name_key(r.get("name")) for r in rows}
    reasons: Dict[str, set] = {}

    def link(a: dict, b: dict, why: str) -> None:
        if a["id"] == b["id"]:
            return
        pk = _pair(a["id"], b["id"])
        if pk in set(a.get("not_duplicates") or []) or pk in set(b.get("not_duplicates") or []):
            return  # an admin said these are different
        reasons.setdefault(pk, set()).add(why)

    # exact matches on identifiers, grouped by value
    for field, why, norm in (("phone", "Same phone", _digits), ("email", "Same email", lambda v: _clean_name(v).lower()),
                             ("pan", "Same PAN", lambda v: _clean_name(v).upper()),
                             ("membership_no", "Same membership no.", lambda v: re.sub(r"\D", "", str(v or "")).lstrip("0")),
                             ("firm_reg_no", "Same FRN", lambda v: re.sub(r"[^A-Z0-9]", "", str(v or "").upper()))):
        groups: Dict[str, List[dict]] = {}
        for r in rows:
            v = norm(r.get(field))
            if v:
                groups.setdefault(v, []).append(r)
        for g in groups.values():
            for i in range(len(g)):
                for j in range(i + 1, len(g)):
                    link(g[i], g[j], why)
    # names: same key, or close enough
    ordered = sorted(rows, key=lambda r: keys[r["id"]])
    for i, a in enumerate(ordered):
        for b in ordered[i + 1:]:
            ka, kb = keys[a["id"]], keys[b["id"]]
            if ka == kb:
                link(a, b, "Same name")
            elif _similar(ka, kb):
                link(a, b, "Similar name")
    # clusters: partners linked directly or through another partner
    parent = {r["id"]: r["id"] for r in rows}

    def find(x: str) -> str:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    for pk in reasons:
        a, b = pk.split("|")
        parent[find(a)] = find(b)
    clusters: Dict[str, set] = {}
    for pk in reasons:
        a, b = pk.split("|")
        clusters.setdefault(find(a), set()).update((a, b))
    counts: Dict[str, Dict[str, int]] = {}
    for key, coll, field in (("clients_referred", "clients", "referred_by"), ("clients_audited", "clients", "auditor"),
                             ("leads_referred", "leads", "referred_by")):
        try:
            async for g in db[coll].aggregate([{"$match": {field: {"$nin": [None, ""]}}}, {"$group": {"_id": f"${field}", "n": {"$sum": 1}}}]):
                k = _clean_name(g.get("_id")).lower()
                counts.setdefault(k, {})[key] = counts.get(k, {}).get(key, 0) + int(g.get("n") or 0)
        except Exception:
            pass
    out = []
    for ids in clusters.values():
        members = sorted((by_id[i] for i in ids), key=lambda r: r["name"].lower())
        for m in members:
            c = counts.get(_clean_name(m.get("name")).lower(), {})
            m["usage"] = {k: c.get(k, 0) for k in ("clients_referred", "clients_audited", "leads_referred")}
        why = sorted({w for pk, ws in reasons.items() if set(pk.split("|")) <= ids for w in ws})
        strong = any(w != "Similar name" for w in why)
        out.append({"key": "|".join(sorted(ids)), "reasons": why, "strong": strong, "partners": members})
    out.sort(key=lambda g: (not g["strong"], g["partners"][0]["name"].lower()))
    return out


@router.post("/not-duplicates")
async def mark_not_duplicates(body: Dict[str, Any], current_user: User = Depends(get_current_user)):
    """Take a shortlisted group off the duplicates list: these partners are different people."""
    _require_admin(current_user)
    ids = [str(i) for i in (body.get("ids") or []) if i]
    if len(set(ids)) < 2:
        raise HTTPException(400, "Choose at least two partners.")
    for pid in ids:
        await _get(pid)
    pairs = [_pair(a, b) for i, a in enumerate(ids) for b in ids[i + 1:]]
    for pid in ids:
        await db.business_partners.update_one({"id": pid}, {"$addToSet": {"not_duplicates": {"$each": pairs}}})
    return {"ok": True}


@router.post("/merge")
async def merge_partners(body: Dict[str, Any], current_user: User = Depends(get_current_user)):
    """Merge partners into the one kept: every client, lead and invoice that names a merged partner is changed to the
    kept partner's name, roles are combined, blank details are filled from the merged ones, and the merged partners
    are deleted permanently."""
    _require_admin(current_user)
    keep_id = str(body.get("keep_id") or "")
    merge_ids = [str(i) for i in (body.get("merge_ids") or []) if i and str(i) != keep_id]
    merge_ids = list(dict.fromkeys(merge_ids))
    if not keep_id or not merge_ids:
        raise HTTPException(400, "Choose the partner to keep and at least one partner to merge into it.")
    keep = await _get(keep_id)
    merged = [await _get(i) for i in merge_ids]
    roles = set(keep.get("roles") or [])
    fill: Dict[str, Any] = {}
    notes = [keep.get("notes") or ""]
    moved: Dict[str, int] = {}
    for m in merged:
        roles |= set(m.get("roles") or [])
        for k in DETAIL_FIELDS:
            if k in ("notes", "commission_type", "commission_value"):
                continue
            have = fill.get(k, keep.get(k))
            if have in (None, "") and m.get(k) not in (None, ""):
                fill[k] = m[k]
        if m.get("notes"):
            notes.append(f"From {m['name']}: {m['notes']}")
        # commission type and amount travel together
        if not (fill.get("commission_type") or keep.get("commission_type")) and m.get("commission_type"):
            fill["commission_type"], fill["commission_value"] = m["commission_type"], m.get("commission_value")
        for where, n in (await _rename_everywhere(m["name"], keep["name"])).items():
            moved[where] = moved.get(where, 0) + n
    update = {**fill, "roles": sorted(roles), "notes": "\n".join(n for n in notes if n).strip(), "updated_at": _now(),
              "dismissed_roles": sorted(set(keep.get("dismissed_roles") or []) - roles)}
    await db.business_partners.update_one({"id": keep_id}, {"$set": update})
    for m in merged:
        await db.business_partners.delete_one({"id": m["id"]})
        for coll in ("referrers", "auditors"):  # the old lists must not bring a merged name back
            try:
                await db[coll].delete_many(_name_q(m["name"]))
            except Exception:
                pass
    out = await _get(keep_id)
    out["moved"] = moved
    out["merged_names"] = [m["name"] for m in merged]
    return out


@router.get("/{pid}")
async def get_partner(pid: str, current_user: User = Depends(get_current_user)):
    p = await _get(pid)
    q = {"$regex": f"^{re.escape(p['name'])}$", "$options": "i"}
    proj = {"_id": 0, "id": 1, "company_name": 1, "client_type": 1, "status": 1, "city": 1, "phone": 1, "email": 1,
            "referred_by": 1, "auditor": 1, "created_at": 1}
    p["clients_referred"] = await db.clients.find({"referred_by": q}, proj).sort("company_name", 1).to_list(2000)
    p["clients_audited"] = await db.clients.find({"auditor": q}, proj).sort("company_name", 1).to_list(2000)
    p["leads_referred"] = await db.leads.find(
        {"referred_by": q}, {"_id": 0, "id": 1, "company_name": 1, "contact_name": 1, "status": 1, "phone": 1, "email": 1,
                             "created_at": 1}).sort("created_at", -1).to_list(2000)
    p["usage"] = {"clients_referred": len(p["clients_referred"]), "clients_audited": len(p["clients_audited"]),
                  "leads_referred": len(p["leads_referred"])}
    return p


@router.post("")
async def create_partner(body: Dict[str, Any], current_user: User = Depends(get_current_user)):
    """Anyone may add a partner (the client and lead forms add names on the fly). The details are kept only from an
    administrator or someone ticked for the Business Partners page."""
    name = _clean_name(body.get("name"))
    if not name:
        raise HTTPException(400, "Partner name is required.")
    if name.lower() in NOT_A_PARTNER:
        raise HTTPException(400, f"'{name}' is a built-in choice, not a business partner.")
    data = _normalise({**body, "roles": body.get("roles") or ["referrer"]})
    await ensure_seeded()  # so a name already on clients / leads is matched, not added again in other letters
    existing = await db.business_partners.find_one(_name_q(name), {"_id": 0})
    if existing:
        roles = sorted(set([] if existing.get("deleted") else existing.get("roles") or []) | set(data.get("roles") or []))
        dismissed = sorted(set(existing.get("dismissed_roles") or []) - set(data.get("roles") or []))
        await db.business_partners.update_one({"id": existing["id"]}, {"$set": {
            "roles": roles, "dismissed_roles": dismissed, "deleted": False, "updated_at": _now()}})
        existing.update(roles=roles, dismissed_roles=dismissed, deleted=False)
        return existing
    may_fill = has_admin_page_tick(current_user, "can_view_business_partners", "create")
    details = {k: (data.get(k) if may_fill else ("" if k != "commission_value" else None))
               for k in DETAIL_FIELDS}
    for k in DETAIL_FIELDS:
        if details[k] is None and k != "commission_value":
            details[k] = ""
    doc = {"id": str(uuid.uuid4()), "name": name, "roles": data.get("roles") or ["referrer"],
           "active": data.get("active", True), **details,
           "created_at": _now(), "updated_at": _now(), "created_by": str(getattr(current_user, "id", ""))}
    await db.business_partners.insert_one(doc)
    doc.pop("_id", None)
    return doc


@router.put("/{pid}")
async def update_partner(pid: str, body: Dict[str, Any], current_user: User = Depends(get_current_user)):
    if not has_admin_page_tick(current_user, "can_view_business_partners", "edit"):
        raise HTTPException(403, "Only an admin, or someone ticked to edit Business Partners, can change these details.")
    p = await _get(pid)
    data = _normalise(body)
    new_name = _clean_name(body.get("name")) if "name" in body else p["name"]
    if not new_name:
        raise HTTPException(400, "Partner name is required.")
    renamed: Dict[str, int] = {}
    if new_name != p["name"]:
        clash = await db.business_partners.find_one(_name_q(new_name), {"_id": 0, "id": 1, "deleted": 1})
        if clash and clash["id"] != pid and clash.get("deleted"):
            await db.business_partners.delete_one({"id": clash["id"]})
        elif clash and clash["id"] != pid:
            raise HTTPException(409, f'"{new_name}" is already in the business partner list.')
        data["name"] = new_name
        renamed = await _rename_everywhere(p["name"], new_name)
    data["updated_at"] = _now()
    await db.business_partners.update_one({"id": pid}, {"$set": data})
    out = await _get(pid)
    out["renamed_on"] = renamed
    return out


@router.delete("/{pid}")
async def delete_partner(pid: str, clear_records: bool = Query(False), current_user: User = Depends(get_current_user)):
    """Delete a partner permanently. A partner still named on clients or leads is deleted only with
    ``clear_records=true``, which first removes its name from those clients' Referred By / Auditor and those leads'
    Referred By (invoices already issued keep the name they were issued with). To keep the records pointing at
    someone, merge the partner into another one instead."""
    _require_admin(current_user)
    p = await _get(pid)
    used = await _usage(p["name"])
    cleared: Dict[str, int] = {}
    if any(used.values()):
        if not clear_records:
            raise HTTPException(409, f'"{p["name"]}" is still used on {used["clients_referred"]} client(s) as referrer, '
                                     f'{used["clients_audited"]} client(s) as auditor and {used["leads_referred"]} lead(s). '
                                     "Merge it into another partner, or delete it and remove the name from those records.")
        q = {"$regex": f"^{re.escape(p['name'])}$", "$options": "i"}
        for coll, field in (("clients", "referred_by"), ("clients", "auditor"), ("leads", "referred_by")):
            try:
                res = await db[coll].update_many({field: q}, {"$set": {field: ""}})
                cleared[f"{coll}.{field}"] = int(getattr(res, "modified_count", 0) or 0)
            except Exception:
                pass
    await db.business_partners.delete_one({"id": pid})
    for coll in ("referrers", "auditors"):  # keep the old lists from bringing it back on the next import
        try:
            await db[coll].delete_many(_name_q(p["name"]))
        except Exception:
            pass
    return {"ok": True, "cleared": cleared}


# ── legacy /referrers and /auditors (client form, invoicing) ────────────────────────────────────────


async def legacy_list(role: str) -> List[dict]:
    await ensure_seeded()
    rows = await db.business_partners.find({"roles": role, "active": {"$ne": False}, "deleted": {"$ne": True}}, {"_id": 0}).sort("name", 1).to_list(5000)
    return [{"id": r["id"], "name": r["name"], "firm_name": r.get("firm_name") or "", "membership_no": r.get("membership_no") or "",
             "firm_reg_no": r.get("firm_reg_no") or "", "phone": r.get("phone") or ""} for r in rows]


async def legacy_add(role: str, name: str, user: User) -> dict:
    return await create_partner({"name": name, "roles": [role]}, user)


async def legacy_rename(role: str, old_name: str, new_name: str) -> dict:
    old_name, new_name = _clean_name(old_name), _clean_name(new_name)
    if not old_name or not new_name:
        raise HTTPException(400, "old_name and new_name are required")
    await ensure_seeded()
    p = await db.business_partners.find_one({**_name_q(old_name), "deleted": {"$ne": True}}, {"_id": 0})
    if not p:
        raise HTTPException(404, f'"{old_name}" not found')
    clash = await db.business_partners.find_one(_name_q(new_name), {"_id": 0, "id": 1, "deleted": 1})
    if clash and clash["id"] != p["id"] and clash.get("deleted"):
        await db.business_partners.delete_one({"id": clash["id"]})
    elif clash and clash["id"] != p["id"]:
        raise HTTPException(400, f'"{new_name}" already exists in the business partner list')
    await db.business_partners.update_one({"id": p["id"]}, {"$set": {"name": new_name, "updated_at": _now()}})
    await _rename_everywhere(p["name"], new_name)
    for coll in ("referrers", "auditors"):
        try:
            await db[coll].update_many(_name_q(old_name), {"$set": {"name": new_name}})
        except Exception:
            pass
    return {"ok": True, "name": new_name}


async def legacy_remove(role: str, name: str) -> dict:
    """Take the role off the partner (the dropdown's delete). The partner itself goes only when it has no role left."""
    name = _clean_name(name)
    if not name:
        raise HTTPException(400, "name query param required")
    await ensure_seeded()
    p = await db.business_partners.find_one({**_name_q(name), "deleted": {"$ne": True}}, {"_id": 0})
    if not p or role not in (p.get("roles") or []):
        raise HTTPException(404, f'"{name}" not found')
    roles = [r for r in p.get("roles") or [] if r != role]
    dismissed = sorted(set(p.get("dismissed_roles") or []) | {role})
    # kept as a record (hidden when it has no role left) so the import does not bring the name back
    await db.business_partners.update_one({"id": p["id"]}, {"$set": {
        "roles": roles, "dismissed_roles": dismissed, "deleted": not roles, "updated_at": _now()}})
    try:
        await db["referrers" if role == "referrer" else "auditors"].delete_many(_name_q(name))
    except Exception:
        pass
    return {"ok": True}
