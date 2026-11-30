"""Saving MailMaster senders connected by account (Microsoft OAuth, auto-detected SMTP)."""
from __future__ import annotations

from typing import Any, Optional

from .common import SENDERS, company_profile, encrypt_secret, iso, new_id, raw_db

KIND_LABEL = {"google": "Gmail", "microsoft": "Outlook"}


async def ensure_first_mailbox_is_default(company_id: str) -> None:
    """The first mailbox an organisation connects becomes its default.

    The organisation's default mailbox is what every module sends from
    (backend/org_mail.py). Once an organisation has picked a default
    (or several mailboxes exist) nothing is changed.
    """
    senders = raw_db()[SENDERS]
    # Personal mailboxes (owner_user_id set) are never the organisation default.
    live = {"company_id": company_id, "deleted": {"$ne": True}, "owner_user_id": None}
    if await senders.count_documents(live) != 1:
        return
    if await senders.find_one({**live, "is_default": True}, {"_id": 1}):
        return
    await senders.update_one(live, {"$set": {"is_default": True}})


async def save_oauth_sender(*, company_id: str, user_id: Optional[str], kind: str, email: str,
                            refresh_token: str, scopes: list[str], owner_user_id: Optional[str] = None) -> None:
    """``owner_user_id`` set → a personal mailbox usable only by that user."""
    profile = await company_profile(company_id)
    now = iso()
    await raw_db()[SENDERS].update_one(
        {"company_id": company_id, "kind": kind, "from_email": email, "owner_user_id": owner_user_id},
        {
            "$set": {
                "owner_user_id": owner_user_id,
                "visibility": "personal" if owner_user_id else "organisation",
                "kind": kind,
                "label": f"{KIND_LABEL.get(kind, kind.title())} · {email}",
                "from_email": email,
                "username": email,
                "refresh_token_enc": encrypt_secret(refresh_token),
                "scopes": sorted(scopes),
                "verified_at": now,
                "last_error": None,
                "needs_reconnect": False,
                "deleted": False,
                "updated_at": now,
            },
            "$setOnInsert": {
                "id": new_id("exs"),
                "company_id": company_id,
                "from_name": profile.get("name") or email,
                "reply_to": None,
                "is_default": False,
                "created_by": user_id,
                "created_at": now,
            },
        },
        upsert=True,
    )
    await ensure_first_mailbox_is_default(company_id)


async def store_rotated_refresh_token(company_id: str, sender_id: str, refresh_token: str) -> None:
    await raw_db()[SENDERS].update_one(
        {"company_id": company_id, "id": sender_id},
        {"$set": {"refresh_token_enc": encrypt_secret(refresh_token), "updated_at": iso()}},
    )


async def save_smtp_sender(*, company_id: str, user_id: str, email: str, password: str, cfg: dict[str, Any],
                           from_name: Optional[str], label: Optional[str], owner_user_id: Optional[str] = None) -> dict:
    """Upsert an auto-connected SMTP mailbox (re-adding the same address refreshes it).

    ``owner_user_id`` set → a personal mailbox usable only by that user.
    """
    profile = await company_profile(company_id)
    now = iso()
    existing = await raw_db()[SENDERS].find_one(
        {"company_id": company_id, "kind": {"$in": ["smtp", None]}, "from_email": email, "deleted": {"$ne": True},
         "owner_user_id": owner_user_id}, {"_id": 0})
    fields = {
        "owner_user_id": owner_user_id,
        "visibility": "personal" if owner_user_id else "organisation",
        "kind": "smtp",
        "label": label or existing and existing.get("label") or f"{cfg.get('provider_label') or 'Email'} · {email}",
        "from_email": email,
        "smtp_host": cfg["host"],
        "smtp_port": int(cfg["port"]),
        "security": cfg["security"],
        "username": cfg.get("username") or email,
        "password_enc": encrypt_secret(password),
        "provider": cfg.get("provider"),
        "verified_at": now,
        "last_error": None,
        "deleted": False,
        "updated_at": now,
    }
    if from_name:
        fields["from_name"] = from_name
    if existing:
        await raw_db()[SENDERS].update_one({"company_id": company_id, "id": existing["id"]}, {"$set": fields})
        await ensure_first_mailbox_is_default(company_id)
        return {**existing, **fields}
    doc = {
        "id": new_id("exs"), "company_id": company_id, "reply_to": None, "is_default": False,
        "from_name": from_name or profile.get("name") or email, "created_by": user_id, "created_at": now, **fields,
    }
    await raw_db()[SENDERS].insert_one(dict(doc))
    await ensure_first_mailbox_is_default(company_id)
    doc["is_default"] = bool(await raw_db()[SENDERS].find_one({"company_id": company_id, "id": doc["id"], "is_default": True}, {"_id": 1}))
    return doc
