"""GST Sphere — GST portal logins kept in the Password Vault (/api/gst-annual/credentials).

When a GST portal username (and, optionally, the password) is entered to fetch returns — GSP OTP login
for GSTR-2B / 9 / 9C, single or bulk — it is saved as a Password Vault entry (portal type GST, tagged
with the GSTIN) and filled in automatically next time. The vault's own rules apply throughout:

* saving needs the vault edit right (admin or can_edit_passwords);
* the username is shown to users who can view the vault; the password is revealed only to users the
  vault would reveal it to (admin, or can_view_passwords for that department);
* passwords are Fernet-encrypted by the vault and every reveal is written to password_access_logs.

The browser connector may fill the gst.gov.in login form from the vault only when its connector key
was created with that option, and only with the rights of the user who created the key.
"""
from __future__ import annotations

import re
import uuid
from datetime import datetime, timezone
from types import SimpleNamespace
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from pydantic import BaseModel

from backend.dependencies import db, get_current_user
from backend.models import User

from . import parsers as P

router = APIRouter(prefix="/gst-annual", tags=["GST Sphere — portal logins"])
LOGIN_URL = "https://services.gst.gov.in/services/login"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _tag(gstin: str) -> str:
    return f"GSTIN:{gstin}"


def _vault():
    from backend import passwords as V
    return V


def can_view_vault(user: Any) -> bool:
    return getattr(user, "role", "") == "admin" or bool(_vault()._get_user_perms(user).get("can_view_passwords"))


def can_save_vault(user: Any) -> bool:
    return bool(_vault()._can_edit(user))


async def find_entry(gstin: str) -> Optional[dict]:
    """Newest GST vault entry for this GSTIN: tagged by GST Sphere, or linked to a client with this GSTIN,
    or mentioning the GSTIN in its notes / name."""
    g = P.clean_gstin(gstin)
    cands = await db.passwords.find({"portal_type": "GST", "tags": _tag(g)}, {"_id": 0}).sort("updated_at", -1).to_list(5)
    if not cands:
        client_ids = [c["id"] for c in await db.clients.find({"gstin": {"$in": [g, g.lower()]}}, {"_id": 0, "id": 1}).to_list(20) if c.get("id")]
        q: Dict[str, Any] = {"portal_type": "GST", "$or": [{"notes": {"$regex": re.escape(g)}}, {"portal_name": {"$regex": re.escape(g)}}]}
        if client_ids:
            q["$or"].append({"client_id": {"$in": client_ids}})
        cands = await db.passwords.find(q, {"_id": 0}).sort("updated_at", -1).to_list(5)
    return cands[0] if cands else None


def _public(entry: dict, user: Any) -> Dict[str, Any]:
    V = _vault()
    return {"found": True, "entry_id": entry["id"], "portal_name": entry.get("portal_name"), "username": entry.get("username") or "",
            "has_password": bool(entry.get("_password_set")), "can_reveal": bool(V._can_reveal(user, entry)),
            "updated_at": entry.get("updated_at")}


async def _log(action: str, entry: dict, user: Any, note: str = ""):
    await db.password_access_logs.insert_one({"id": str(uuid.uuid4()), "action": action, "entry_id": entry["id"],
                                              "portal_name": entry.get("portal_name", ""), "user_id": str(getattr(user, "id", "")),
                                              "user_name": getattr(user, "full_name", "") or "", "timestamp": _now(),
                                              "ip": None, "via": f"GST Sphere{(' — ' + note) if note else ''}"})


@router.get("/credentials/{gstin}")
async def get_login(gstin: str, current_user: User = Depends(get_current_user)):
    g = P.clean_gstin(gstin)
    base = {"gstin": g, "can_save": can_save_vault(current_user), "can_view": can_view_vault(current_user)}
    if not base["can_view"]:
        return {**base, "found": False, "reason": "no_vault_access"}
    entry = await find_entry(g)
    return {**base, **(_public(entry, current_user) if entry else {"found": False})}


class LoginIn(BaseModel):
    gstin: str
    username: str
    password: Optional[str] = None      # optional: the GSP OTP login needs only the username
    legal_name: str = ""
    client_id: Optional[str] = None
    mobile: Optional[str] = None


@router.post("/credentials")
async def save_login(body: LoginIn, current_user: User = Depends(get_current_user)):
    if not can_save_vault(current_user):
        raise HTTPException(403, "You do not have permission to save to the Password Vault. Ask an admin for 'Edit passwords'.")
    g = P.clean_gstin(body.gstin)
    if not P.gstin_ok(g):
        raise HTTPException(400, "Not a valid GSTIN.")
    username = body.username.strip()
    if not username:
        raise HTTPException(400, "Enter the GST portal username.")
    V = _vault()
    entry = await find_entry(g)
    now = _now()
    if entry:
        upd: Dict[str, Any] = {"username": username, "updated_at": now, "url": entry.get("url") or LOGIN_URL}
        if body.password:
            upd.update(password_encrypted=V._encrypt(body.password), _password_set=True)
        tags = list(entry.get("tags") or [])
        for t in (_tag(g), "GST Sphere"):
            if t not in tags:
                tags.append(t)
        upd["tags"] = tags
        if body.client_id and not entry.get("client_id"):
            upd["client_id"] = body.client_id
        await db.passwords.update_one({"id": entry["id"]}, {"$set": upd})
        entry.update(upd)
        await _log("UPDATE", entry, current_user, "portal login saved while fetching returns")
        created = False
    else:
        client = await db.clients.find_one({"id": body.client_id}, {"_id": 0, "company_name": 1}) if body.client_id else None
        name = body.legal_name.strip() or (client or {}).get("company_name") or g
        entry = {"id": str(uuid.uuid4()), "portal_name": f"GST Portal — {name}"[:120], "portal_type": "GST", "url": LOGIN_URL,
                 "username": username, "password_encrypted": V._encrypt(body.password or ""), "_password_set": bool(body.password),
                 "department": "GST", "holder_type": "COMPANY", "holder_name": None, "holder_pan": g[2:12], "holder_din": None,
                 "mobile": (body.mobile or "").strip() or None, "trade_name": name if name != g else None,
                 "client_name": (client or {}).get("company_name") or (name if name != g else None), "client_id": body.client_id or None,
                 "notes": f"GSTIN {g}. Saved from GST Sphere.", "tags": [_tag(g), "GST Sphere"], "created_by": current_user.id,
                 "created_at": now, "updated_at": now, "last_accessed_at": now}
        await db.passwords.insert_one(dict(entry))
        await _log("CREATE", entry, current_user, "portal login saved while fetching returns")
        created = True
    return {**_public(entry, current_user), "created": created}


async def reveal_for(gstin: str, user: Any, note: str) -> Dict[str, Any]:
    V = _vault()
    entry = await find_entry(gstin)
    if not entry:
        raise HTTPException(404, "No GST portal login saved for this GSTIN in the Password Vault.")
    if not V._can_reveal(user, entry):
        raise HTTPException(403, "The Password Vault does not allow revealing this password to you.")
    plain = V._decrypt(entry.get("password_encrypted") or "") if entry.get("_password_set") else ""
    if plain == V.DECRYPT_FAILED:
        raise HTTPException(422, "The saved password could not be decrypted. Save it again in the Password Vault.")
    await db.passwords.update_one({"id": entry["id"]}, {"$set": {"last_accessed_at": _now()}})
    await _log("REVEAL", entry, user, note)
    return {"gstin": P.clean_gstin(gstin), "username": entry.get("username") or "", "password": plain, "login_url": LOGIN_URL}


@router.get("/credentials/{gstin}/reveal")
async def reveal_login(gstin: str, current_user: User = Depends(get_current_user)):
    return await reveal_for(gstin, current_user, "revealed for a portal login")


# ── the browser connector (connector key, opt-in) ─────────────────────────────


@router.get("/connector/credentials")
async def connector_login(gstin: str = Query(...), x_connector_key: Optional[str] = Header(None)):
    from backend.engagex.common import tenant_context

    from .connector import _resolve_key
    key = await _resolve_key(x_connector_key)
    if not key.get("allow_credentials"):
        raise HTTPException(403, "This browser was connected without vault access. Create a new connector code with "
                                 "“Fill GST portal logins from the Password Vault” ticked.")
    with tenant_context(key["ctx"]):
        u = await db.users.find_one({"id": key["created_by"]}, {"_id": 0, "role": 1, "permissions": 1, "departments": 1,
                                                                     "full_name": 1, "id": 1, "status": 1, "is_active": 1})
        if not u or u.get("is_active") is False or str(u.get("status") or "").lower() in ("inactive", "disabled", "suspended"):
            raise HTTPException(403, "The person who connected this browser no longer has access.")
        role = u.get("role")
        role = getattr(role, "value", role)
        user = SimpleNamespace(id=u.get("id"), role=role, permissions=u.get("permissions") or {}, departments=u.get("departments") or [],
                               full_name=f"{u.get('full_name') or ''} (browser connector)")
        return await reveal_for(gstin, user, "filled into gst.gov.in by the browser connector")
