"""
whatsapp_hub.py — v3.0 (media support + SSE real-time + full history)
  ★ filename/file_size stored on all incoming messages
  ★ SSE /events endpoint for real-time frontend push
  ★ _push_sse called on every incoming webhook message
  ★ hub_conversation default limit raised to 200
  ★ Groups support + @lid safety (unchanged from v2.1)
"""

from __future__ import annotations
import re

import asyncio
import base64
import hashlib
import hmac
import json
import logging
import mimetypes
import os
import secrets
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel, Field

from backend.tenant_runtime import shared_whatsapp
from backend.bounded_gather import chunks, gather_limited
from backend.dependencies import get_current_user, get_user_permissions, require_admin
from backend.models import User
from backend.commercial_user_company_scope import _scope_user_query
from backend.platform_owner import is_platform_owner as _is_platform_owner

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/whatsapp/hub", tags=["whatsapp-hub"])


# ── WhatsApp natural-language lead automation (additive) ────────────────────
# This feature is intentionally isolated from Telegram and from the existing
# WhatsApp message/inbox behavior. It runs in a background task after the
# incoming message has already been stored successfully.
WHATSAPP_LEAD_AI_MIN_CONFIDENCE = 0.75
# Every group message used to go to the AI, so ordinary chatter used up the free daily limit (which other AI features
# share). Messages too short to ask for anything are skipped, and after a "limit used up" answer nothing more is sent
# for a while.
_LEAD_AI_MIN_LETTERS = 12
_LEAD_AI_PAUSE_SECONDS = 15 * 60
_lead_ai_paused_until = 0.0


def _worth_reading_for_leads(message: str) -> bool:
    return sum(ch.isalnum() for ch in message or "") >= _LEAD_AI_MIN_LETTERS


async def _process_whatsapp_lead_in_background(
    *,
    message: str,
    jid: str,
    session_id: str,
    message_id: str,
    sender_phone: Optional[str],
    sender_name: Optional[str],
    group_subject: Optional[str],
) -> None:
    """
    AI-read one WhatsApp group message and create/update an existing Lead.

    This is deliberately best-effort: a failure here must NEVER make the
    existing WhatsApp webhook fail or affect message storage/SSE.
    """
    global _lead_ai_paused_until
    if not _worth_reading_for_leads(message) or time.monotonic() < _lead_ai_paused_until:
        return
    try:
        from backend.whatsapp_lead_ai import detect_and_extract_whatsapp_lead

        try:
            result = await detect_and_extract_whatsapp_lead(message)
        except HTTPException as exc:
            if exc.status_code != 429:
                raise
            if time.monotonic() >= _lead_ai_paused_until:
                logger.warning("WhatsApp lead reading paused for %d minutes: the AI service's limit is used up",
                               _LEAD_AI_PAUSE_SECONDS // 60)
            _lead_ai_paused_until = time.monotonic() + _LEAD_AI_PAUSE_SECONDS
            return
        if not result.get("is_lead"):
            return

        confidence = float(result.get("confidence") or 0.0)
        if confidence < WHATSAPP_LEAD_AI_MIN_CONFIDENCE:
            logger.info(
                "WhatsApp lead AI skipped low-confidence message: confidence=%.2f group=%s message_id=%s",
                confidence, group_subject, message_id,
            )
            return

        lead = result.get("lead") or {}
        db = _db()

        phone = (lead.get("phone") or sender_phone or "").strip() or None
        contact_name = (lead.get("contact_name") or sender_name or "").strip() or None
        company_name = (lead.get("company_name") or "").strip() or None
        trademark_name = (lead.get("trademark_name") or "").strip() or None
        services = lead.get("services") or []
        notes = (lead.get("notes") or "").strip() or None

        # Existing LeadCreate historically requires company_name. Until that
        # field is made optional in a separate additive update, use the most
        # meaningful available identity rather than inventing a company.
        if not company_name:
            company_name = contact_name or trademark_name or "WhatsApp Lead"

        # Prevent duplicate creation when the same WhatsApp lead is received
        # again. Phone is the strongest match; otherwise use contact/company
        # + trademark when available.
        existing = None
        if phone:
            digits = "".join(ch for ch in phone if ch.isdigit())
            if len(digits) >= 7:
                existing = await db.leads.find_one({
                    "phone": {"$regex": digits[-10:] + "$"}
                })

        if not existing and contact_name and trademark_name:
            existing = await db.leads.find_one({
                "contact_name": contact_name,
                "whatsapp_original_message": {"$exists": True},
                "whatsapp_group_jid": jid,
                "trademark_name": trademark_name,
            })

        if existing:
            lead_id = str(existing.get("_id"))
            await db.leads.update_one(
                {"_id": existing["_id"]},
                {"$set": {
                    "updated_at": datetime.now(timezone.utc),
                    "whatsapp_message_id": message_id,
                    "whatsapp_original_message": message,
                    "whatsapp_group_name": group_subject,
                    "whatsapp_group_jid": jid,
                    "whatsapp_sender_phone": sender_phone,
                    "whatsapp_sender_name": sender_name,
                }, "$addToSet": {
                    "services": {"$each": services},
                }},
            )
            await db.whatsapp_hub_messages.update_one(
                {"message_id": message_id, "session_id": session_id},
                {"$set": {
                    "lead_automation": "duplicate_updated",
                    "lead_id": lead_id,
                    "lead_ai_confidence": confidence,
                }},
            )
            logger.info("WhatsApp lead duplicate updated: lead_id=%s group=%s", lead_id, group_subject)
            return

        # Use an admin account as the system creator so normal Lead Management
        # ownership/visibility rules remain compatible with existing leads.
        creator = await db.users.find_one(
            {"role": {"$in": ["admin", "Admin"]}},
            {"id": 1},
        )
        created_by = (creator or {}).get("id")
        if not created_by:
            logger.warning("WhatsApp lead not created: no admin user available for created_by")
            return

        now = datetime.now(timezone.utc)
        lead_doc = {
            "company_name": company_name,
            "contact_name": contact_name,
            "email": lead.get("email"),
            "phone": phone,
            "services": services,
            "status": "new",
            "source": "whatsapp",
            "notes": notes,
            "assigned_to": None,
            "created_by": created_by,
            "created_at": now,
            "updated_at": now,
            "checklist_sent": False,
            "documents_received": False,
            "whatsapp_group_jid": jid,
            "whatsapp_group_name": group_subject,
            "whatsapp_message_id": message_id,
            "whatsapp_sender_phone": sender_phone,
            "whatsapp_sender_name": sender_name,
            "whatsapp_original_message": message,
            "lead_ai_confidence": confidence,
        }
        if trademark_name:
            lead_doc["trademark_name"] = trademark_name

        result = await db.leads.insert_one(lead_doc)
        lead_id = str(result.inserted_id)

        await db.whatsapp_hub_messages.update_one(
            {"message_id": message_id, "session_id": session_id},
            {"$set": {
                "lead_automation": "lead_created",
                "lead_id": lead_id,
                "lead_ai_confidence": confidence,
            }},
        )
        logger.info(
            "WhatsApp lead created: lead_id=%s contact=%s group=%s",
            lead_id, contact_name, group_subject,
        )
    except Exception:
        logger.exception(
            "WhatsApp lead automation failed without affecting message webhook: group=%s message_id=%s",
            group_subject, message_id,
        )

# ── SSE client registry ──────────────────────────────────────────────────────
_sse_queues: List[asyncio.Queue] = []


def _sse_company(value: Any) -> str:
    return str(value or "").strip()


def _subscribe_sse(current_user) -> "asyncio.Queue":
    """A queue for one open Hub page. A company's page only ever receives that company's events.

    The Platform Owner operates across companies by design and keeps seeing every event; a user with no company sees none.
    """
    queue: asyncio.Queue = asyncio.Queue()
    if _is_platform_owner(current_user):
        queue.sees_all = True                                                          # type: ignore[attr-defined]
    else:
        queue.company_id = _sse_company(getattr(current_user, "company_id", "")) or None   # type: ignore[attr-defined]
        queue.shared = set(shared_whatsapp())                                             # type: ignore[attr-defined]
    _sse_queues.append(queue)
    return queue


def _push_sse(event: str, data: dict, company_id: Any = None) -> None:
    """Push an event to the open Hub pages of ONE company (non-blocking).

    company_id is the company that owns the WhatsApp number the event came from. A page never receives another
    company's events, and an event whose company is not known is not shown to any company's page.
    """
    if not _sse_queues:
        return
    owner = _sse_company(company_id)
    payload = {"event": event, "data": data}
    dead = []
    for q in list(_sse_queues):
        if not getattr(q, "sees_all", False):
            mine = getattr(q, "company_id", None)
            shared = data.get("session_id") in getattr(q, "shared", ())
            if not shared and (not mine or not owner or _sse_company(mine) != owner):
                continue
        try:
            q.put_nowait(payload)
        except Exception:
            dead.append(q)
    for q in dead:
        try:
            _sse_queues.remove(q)
        except ValueError:
            pass


def _safe(doc: dict) -> dict:
    """Strip MongoDB _id (ObjectId) so FastAPI can serialize the document."""
    if not doc:
        return {}
    from bson import ObjectId
    from datetime import datetime
    out = {}
    for k, v in doc.items():
        if k == "_id":
            continue
        if isinstance(v, ObjectId):
            out[k] = str(v)
        elif isinstance(v, datetime):
            out[k] = v.isoformat()
        elif isinstance(v, dict):
            out[k] = _safe(v)
        elif isinstance(v, list):
            out[k] = [_safe(i) if isinstance(i, dict) else i for i in v]
        else:
            out[k] = v
    return out


def _is_favorite(contact: Optional[dict], user: User) -> bool:
    """True when this person has starred the chat. Favourites are personal, so the list of people is never sent out."""
    return bool(contact and user.id in (contact.get("favorited_by") or []))


def _db():
    from backend.server import db
    return db


def _is_real_name(name: Optional[str], phone: str) -> bool:
    """A 'real' name is non-empty and isn't just the phone number/digits."""
    if not name:
        return False
    name = name.strip()
    if not name:
        return False
    digits_only = name.replace("+", "").replace(" ", "")
    if digits_only.isdigit():
        return False
    if phone and name == phone:
        return False
    return True


def _better_name(candidate: Optional[str], existing: Optional[str], phone: str) -> Optional[str]:
    """
    Decide what a contact's display_name should become.

    Root cause this guards against: every incoming message (and every row in
    a bulk history sync) used to unconditionally overwrite the contact's
    stored display_name with that single message's `contact_name`. Since
    `contact_name` is sourced from WhatsApp's `pushName` field — which is
    frequently empty/unreliable on synced history and, for some message
    shapes, reflects the *connected account's own* profile name rather than
    the actual sender — a contact's real, address-book-derived name kept
    getting clobbered back down to a phone number (or someone else's name)
    on the very next message. This makes the update an "upgrade only" merge:
    a real name is never replaced by a worse one (missing, or just digits).
    """
    if _is_real_name(candidate, phone) and not _is_real_name(existing, phone):
        return candidate.strip()
    if _is_real_name(existing, phone):
        return existing
    return candidate if candidate else (existing or phone)


def _last10(phone: str) -> str:
    digits = "".join(ch for ch in str(phone or "") if ch.isdigit())
    return digits[-10:] if len(digits) >= 10 else digits


_CRM_MAP_TTL_S = 300
_crm_maps: Dict[str, tuple] = {}   # company -> ({last 10 digits: name}, fetched at)


def _crm_scope_key() -> str:
    """The company this request or bridge callback runs for. Names are looked up per company and never shared."""
    try:
        from backend import tenant_runtime as _tr
        return str(_tr.authenticated_company_id() or "")
    except Exception:
        return ""


async def _crm_phone_names(db) -> Dict[str, str]:
    """Last 10 digits of a phone number -> the name this company already has on file for it.

    WhatsApp's own address-book sync (through the unofficial library) is inconsistent: sometimes a saved contact's name
    never arrives. For a practice-management tool the phone numbers of real contacts are usually already on file, so the
    firm's own Clients (the firm's phone, and each contact person as "Person (Firm)") and staff are a reliable second
    source. Both are read once and kept for a few minutes, so naming thousands of chats costs two queries, not thousands.
    The map is kept per company: one firm's client names must never appear in another firm's Hub.
    """
    import time
    scope = _crm_scope_key()
    hit = _crm_maps.get(scope)
    if hit and (time.monotonic() - hit[1]) < _CRM_MAP_TTL_S:
        return hit[0]
    found: Dict[str, str] = {}
    try:
        users = await db["users"].find(
            _scope_user_query({"phone": {"$nin": [None, ""]}}),
            {"_id": 0, "full_name": 1, "name": 1, "email": 1, "phone": 1},
        ).to_list(5000)
        for u in users:
            p10 = _last10(u.get("phone") or "")
            nm = u.get("full_name") or u.get("name") or u.get("email")
            if len(p10) >= 7 and nm:
                found[p10] = str(nm)
        clients = await db["clients"].find({}, {"_id": 0, "company_name": 1, "phone": 1, "contact_persons": 1}).to_list(20000)
        for c in clients:
            company = str(c.get("company_name") or "").strip()
            p10 = _last10(c.get("phone") or "")
            if len(p10) >= 7 and company:
                found[p10] = company
            for cp in c.get("contact_persons") or []:
                cp10 = _last10((cp or {}).get("phone") or "")
                person = str((cp or {}).get("name") or "").strip()
                if len(cp10) >= 7 and person:
                    found[cp10] = f"{person} ({company})" if company else person
    except Exception as exc:
        logger.warning("WA Hub: could not read Clients/Users to name chats: %s", exc)
        _crm_maps[scope] = ({}, time.monotonic() - _CRM_MAP_TTL_S + 60)   # try again in a minute
        return {}
    _crm_maps[scope] = (found, time.monotonic())
    return found


async def _lookup_crm_name(db, phone: str) -> Optional[str]:
    """The name on file (Clients, then staff) for this phone number, if any."""
    p10 = _last10(phone)
    if len(p10) < 7:
        return None
    return (await _crm_phone_names(db)).get(p10)


async def _fill_names_from_crm(db, limit: int = 500, company_id: Any = None) -> int:
    """Name the chats that only have a phone number from the firm's own Clients and staff. Returns how many were named.

    Only chats without a real name are touched: never a name WhatsApp supplied and never one set by hand. A name from
    the phone's address book that arrives later still replaces this one.
    """
    crm = await _crm_phone_names(db)
    if not crm:
        return 0
    rows = await db["whatsapp_hub_contacts"].find(
        {"is_group": {"$ne": True}, "name_locked": {"$ne": True},
         "$or": [{"display_name": {"$regex": r"^\+?[\d\s]*$"}}, {"display_name": None}]},
        {"_id": 0, "jid": 1, "phone": 1},
    ).sort("last_message_at", -1).limit(limit).to_list(limit)
    ops = []
    for r in rows:
        jid = r.get("jid") or ""
        if not jid.endswith("@s.whatsapp.net"):
            continue
        name = crm.get(_last10(r.get("phone") or jid.split("@")[0]))
        if name:
            ops.append(db["whatsapp_hub_contacts"].update_one(
                {"jid": jid, "name_locked": {"$ne": True}},
                {"$set": {"display_name": name, "name_source": "crm"}}))
    if ops:
        await gather_limited(ops, 24, "chat names from clients")
        _push_sse("names", {"count": len(ops)}, company_id)
    return len(ops)


_CRM_FILL_AT: Dict[str, float] = {}
_CRM_FILL_EVERY_S = 600


def _schedule_crm_fill(db, company_id: Any = None) -> None:
    """From a Hub page load: name number-only chats from the Clients list, at most every 10 minutes per company, in
    the background so the page never waits for it."""
    import time
    scope = _crm_scope_key()
    now = time.monotonic()
    if now - _CRM_FILL_AT.get(scope, -1e9) < _CRM_FILL_EVERY_S:
        return
    _CRM_FILL_AT[scope] = now

    async def _run():
        try:
            await _fill_names_from_crm(db, company_id=company_id)
        except Exception:
            logger.warning("WA Hub: naming chats from Clients failed", exc_info=True)

    try:
        asyncio.get_running_loop().create_task(_run())
    except RuntimeError:
        pass


async def _resolve_contact_name(
    db, jid: str, phone: str, candidate: Optional[str], existing_doc: Optional[dict],
    is_group: bool, group_subject: Optional[str] = None,
) -> str:
    """
    Single source of truth for what a contact's display_name should be,
    in priority order: a manual rename always wins (never auto-overwritten);
    then a CRM match (Clients/Users — Taskosphere's own, reliable data);
    then whatever real name WhatsApp itself supplied; finally the phone
    number as a last resort, exactly like WhatsApp Web does for unsaved
    numbers.
    """
    if is_group:
        return group_subject or (existing_doc or {}).get("display_name") or "Group"
    if existing_doc and existing_doc.get("name_locked"):
        return existing_doc.get("display_name") or phone
    crm_name = await _lookup_crm_name(db, phone)
    if crm_name:
        return crm_name
    existing_name = (existing_doc or {}).get("display_name")
    return _better_name(candidate, existing_name, phone) or phone


def _matrix_allows_hub(user: User, action: str) -> bool:
    """The Permission Matrix's "WhatsApp Hub" tick and its View / Create / Edit / Delete boxes."""
    permissions = get_user_permissions(user) or {}
    if not permissions.get("can_access_whatsapp_hub"):
        return False
    actions = (permissions.get("governance_matrix") or {}).get("records.can_access_whatsapp_hub")
    return not isinstance(actions, list) or action in actions


async def _has_hub_access(user: User, action: str = "view") -> bool:
    if user.role == "admin" or _matrix_allows_hub(user, action):
        return True
    # Users are stored with a UUID string in the "id" field, not MongoDB's "_id".
    # Querying by "_id" (ObjectId) against a UUID string always returns None →
    # every non-admin call was silently returning False (403). Fixed to use "id".
    doc = await _db()["users"].find_one({"id": user.id})
    return bool(doc and doc.get("wa_hub_access"))


async def _resolve_send_jid(jid: str, session_id: str) -> Optional[str]:
    if jid.endswith("@g.us") or jid.endswith("@s.whatsapp.net"):
        return jid
    if not jid.endswith("@lid"):
        return jid
    from backend.whatsapp_integration import _bridge_get
    try:
        import urllib.parse
        encoded = urllib.parse.quote(jid, safe="")
        result  = await _bridge_get(f"/sessions/{session_id}/resolve-jid?jid={encoded}")
        if result.get("safe_to_send"):
            return result.get("resolved_jid")
        return None
    except Exception as e:
        logger.warning("JID resolution failed for %s: %s", jid, e)
        return None


# ── Pydantic ─────────────────────────────────────────────────────────────────

class HubReply(BaseModel):
    jid: str
    message: str = Field(..., min_length=1, max_length=4096)
    session_id: Optional[str] = None


class HubReplyMedia(BaseModel):
    jid: str
    session_id: Optional[str] = None
    base64: str
    mime_type: str
    filename: str = "file"
    caption: Optional[str] = None


class ConversationAssign(BaseModel):
    user_id: Optional[str] = None


class HubAccessUpdate(BaseModel):
    user_id: str
    grant: bool


async def _company_for_unowned_session(raw_db: Any, record: Dict[str, Any]) -> str:
    """The company a WhatsApp number belongs to when its record names none.

    A number added by the Platform Owner is saved with no company, so the bridge's pushes were saved with no company
    either and the owner's Hub (which reads its own workspace) showed "0 chats - 0 groups" although every push
    succeeded. Resolve the company exactly as a login by the user who added the number would, so what is saved here
    is what that user's Hub reads.
    """
    added_by = str(record.get("added_by") or "").strip()
    if not added_by:
        return ""
    doc = await raw_db["users"].find_one({"id": added_by}, {"_id": 0})
    if not doc:
        return ""
    from backend import dependencies as _deps
    user = _deps._auth_normalise_user(doc, added_by)
    if _is_platform_owner(user):
        user = await _deps._canonicalize_platform_owner_company(user)
    return str(getattr(user, "company_id", "") or "").strip()


_SCOPE_LOGGED: Dict[str, float] = {}


async def _tenant_database_for_company(raw_db: Any, company_id: str, added_by: str = "") -> Optional[str]:
    """The licensee's own database for a company, from the central customer registry (never from a request).

    The customer is the company's commercial customer, else the commercial customer of the user who added the number,
    else (a company registered under its customer's id) the company id itself. Nothing is returned for a customer
    whose database is not marked ready, so those keep using the shared database as before.
    """
    from backend import auth_cache as _auth_cache
    from backend.tenant_database_manager import tenant_database_for_customer

    async def compute() -> Dict[str, Any]:
        company = await raw_db["companies"].find_one({"id": company_id}, {"_id": 0, "commercial_customer_id": 1, "is_platform_owner_workspace": 1})
        if (company or {}).get("is_platform_owner_workspace"):
            return {"name": None}
        candidates = [str((company or {}).get("commercial_customer_id") or "").strip()]
        if added_by:
            adder = await raw_db["users"].find_one({"id": added_by}, {"_id": 0, "commercial_customer_id": 1})
            candidates.append(str((adder or {}).get("commercial_customer_id") or "").strip())
        candidates.append(company_id)
        for customer_id in dict.fromkeys(c for c in candidates if c):
            customer = await raw_db["commercial_license_customers"].find_one(
                {"id": customer_id}, {"_id": 0, "tenant_database_name": 1, "tenant_database_status": 1})
            if customer:
                return {"name": tenant_database_for_customer(customer_id, customer)}
        return {"name": None}

    return (await _auth_cache.cached(("wa_hub_tenant_db", company_id, added_by), 60.0, compute)).get("name")


def _log_scope_once(session_id: str, record: Optional[Dict[str, Any]], company_id: str, tenant_db: Optional[str] = None) -> None:
    """Say, at most once every five minutes per number, which company the bridge's pushes are saved under."""
    import time as _time
    now = _time.monotonic()
    if now - _SCOPE_LOGGED.get(session_id, -1e9) < 300:
        return
    _SCOPE_LOGGED[session_id] = now
    if record is None:
        logger.warning("WA Hub webhook: number %s has no record in this app, so its chats cannot be given a company", session_id)
    else:
        logger.info("WA Hub webhook: number %s is saved under company %r in database %s (added by %r)",
                    session_id, company_id, tenant_db or "shared", record.get("added_by"))


async def _scope_webhook_to_session_company(session_id: str) -> str:
    """Run this bridge callback inside the company that owns the WhatsApp number.

    Bridge callbacks carry no user login, so their writes used to reach the
    tenant collections with no company_id: contacts and messages of different
    companies were mixed under one key and no tenant-scoped read could find
    them. The session record says which company owns the number; from here on
    every hub read/write in this request is stamped and scoped to it. A number
    saved with no company (one the Platform Owner added) takes the company of
    the user who added it, and that is written onto the number's record so the
    lookup happens once.
    """
    try:
        from backend import dependencies as _deps
        from backend.tenant_runtime import set_authenticated_company, set_authenticated_tenant_database
        record = await _deps._raw_db["whatsapp_sessions"].find_one(
            {"session_id": session_id}, {"_id": 0, "company_id": 1, "added_by": 1}
        )
        company_id = str((record or {}).get("company_id") or "").strip()
        if not company_id and record:
            company_id = await _company_for_unowned_session(_deps._raw_db, record)
            if company_id:
                await _deps._raw_db["whatsapp_sessions"].update_one(
                    {"session_id": session_id, "$or": [{"company_id": None}, {"company_id": ""}, {"company_id": {"$exists": False}}]},
                    {"$set": {"company_id": company_id}},
                )
                logger.info("WhatsApp number %s had no company; it now belongs to %s (the company of the user who added it)", session_id, company_id)
        tenant_db = None
        if company_id:
            set_authenticated_company(company_id)
            # A licensee with its own database reads the Hub from there (every logged-in request is routed to it).
            # A bridge callback is not logged in, so without this its chats were saved in the shared database,
            # where that licensee's Hub can never see them.
            tenant_db = await _tenant_database_for_company(_deps._raw_db, company_id, str((record or {}).get("added_by") or ""))
            if tenant_db:
                set_authenticated_tenant_database(tenant_db)
                client = getattr(_db(), "_mongo_client", None)
                if client is not None:
                    await _ensure_hub_indexes(client[tenant_db], tenant_db)
        _log_scope_once(session_id, record, company_id, tenant_db)
        return company_id
    except Exception as exc:  # never lose an incoming message over bookkeeping
        logger.warning("Could not scope WhatsApp webhook to a company: %s", exc)
        return ""


_CLAIM_MEMO: Dict[str, float] = {}


_INDEXED_DBS: set = set()
_INDEX_RETRY_AT: Dict[str, float] = {}
_INDEX_LOCKS: Dict[str, "asyncio.Lock"] = {}


async def _remove_duplicate_chats(coll: Any) -> int:
    """Delete extra copies of a chat/group (same company and jid), keeping the one with a name, then the newest."""
    rows = await coll.aggregate([
        {"$match": {"jid": {"$ne": None}}},
        {"$group": {"_id": {"c": "$company_id", "j": "$jid"}, "k": {"$sum": 1},
                    "rows": {"$push": {"i": "$_id", "t": {"$ifNull": ["$last_message_at", ""]}, "n": {"$ifNull": ["$display_name", {"$ifNull": ["$subject", ""]}]}}}}},
        {"$match": {"k": {"$gt": 1}}},
    ], allowDiskUse=True).to_list(100000)
    extra: List[Any] = []
    for grp in rows:
        keep = max(grp["rows"], key=lambda r: (bool(r.get("n")), str(r.get("t") or ""), str(r["i"])))
        extra.extend(r["i"] for r in grp["rows"] if r["i"] != keep["i"])
    for part in chunks(extra, 500):
        await coll.delete_many({"_id": {"$in": part}})
    return len(extra)


async def _remove_duplicate_messages(coll: Any) -> int:
    """Delete extra copies of a message (same number and message id)."""
    rows = await coll.aggregate([
        {"$match": {"message_id": {"$ne": None}}},
        {"$group": {"_id": {"s": "$session_id", "m": "$message_id"}, "k": {"$sum": 1}, "ids": {"$push": "$_id"}}},
        {"$match": {"k": {"$gt": 1}}},
    ], allowDiskUse=True).to_list(100000)
    extra: List[Any] = []
    for grp in rows:
        keep = max(grp["ids"], key=str)
        extra.extend(i for i in grp["ids"] if i != keep)
    for part in chunks(extra, 500):
        await coll.delete_many({"_id": {"$in": part}})
    return len(extra)


async def _ensure_hub_indexes(database: Any, label: str) -> None:
    """Give a licensee's own database the Hub indexes the shared database has, after removing the copies that built up
    without them. A chat is unique within its company; without that rule two pushes arriving together (or a copy made
    while a push was running) each saved the same group, and every group showed up two or three times."""
    import time as _time
    if label in _INDEXED_DBS or _time.monotonic() < _INDEX_RETRY_AT.get(label, 0):
        return
    lock = _INDEX_LOCKS.setdefault(label, asyncio.Lock())
    async with lock:
        if label in _INDEXED_DBS:
            return
        removed = 0
        try:
            removed += await _remove_duplicate_chats(database["whatsapp_hub_contacts"])
            removed += await _remove_duplicate_chats(database["whatsapp_hub_groups"])
            removed += await _remove_duplicate_messages(database["whatsapp_hub_messages"])
            for name in ("whatsapp_hub_contacts", "whatsapp_hub_groups"):
                await database[name].create_index([("company_id", 1), ("jid", 1)], unique=True, background=True, name="uq_company_jid")
            await database["whatsapp_hub_contacts"].create_index("session_id", background=True)
            await database["whatsapp_hub_contacts"].create_index([("last_message_at", -1)], background=True)
            await database["whatsapp_hub_messages"].create_index([("message_id", 1), ("session_id", 1)], background=True, sparse=True)
            await database["whatsapp_hub_messages"].create_index([("jid", 1), ("timestamp", -1)], background=True)
            _INDEXED_DBS.add(label)
        except Exception as exc:
            _INDEX_RETRY_AT[label] = _time.monotonic() + 300
            logger.warning("WA Hub: could not finish the chat indexes of database %s (will retry in 5 minutes): %s", label, exc)
        if removed:
            logger.info("WA Hub: removed %d duplicate chats/groups/messages from database %s", removed, label)


async def ensure_hub_indexes_for_request() -> None:
    """For the current request: make sure the licensee's own database (if it has one) has the Hub indexes."""
    from backend.tenant_runtime import authenticated_tenant_database_name
    name = authenticated_tenant_database_name()
    client = getattr(_db(), "_mongo_client", None)
    if name and client is not None:
        await _ensure_hub_indexes(client[name], name)


_RUN_HEAL_IN_BACKGROUND = True
_HEALING: set = set()
_BG_TASKS: set = set()


async def _move_shared_chats_to_own_database(raw: Any, sids: List[str], company: str) -> int:
    """Copy the chats, groups and messages of the user's numbers that were saved in the shared database into the
    licensee's own database, where the Hub reads them. Each copy keeps its id, so a second copy is refused as a duplicate and changes nothing, and
    what was copied is marked in the shared database so it is not read again."""
    from backend.tenant_runtime import authenticated_tenant_database_name

    tenant_name = authenticated_tenant_database_name()
    client = getattr(_db(), "_mongo_client", None)
    if not tenant_name or client is None or not sids:
        return 0
    target = client[tenant_name]
    await _ensure_hub_indexes(target, tenant_name)
    copied = 0
    for coll in ("whatsapp_hub_contacts", "whatsapp_hub_groups", "whatsapp_hub_messages"):
        while True:
            docs = await raw[coll].find(
                {"session_id": {"$in": sids}, "company_id": company, "moved_to_tenant_db": {"$exists": False}}).to_list(1000)
            if not docs:
                break
            to_copy = docs
            if coll == "whatsapp_hub_messages":   # messages have no unique rule: leave out the ones already there
                ids = [d.get("message_id") for d in docs if d.get("message_id")]
                have = {(m.get("session_id"), m.get("message_id")) for m in await target[coll].find(
                    {"session_id": {"$in": sids}, "message_id": {"$in": ids}}, {"_id": 0, "session_id": 1, "message_id": 1}).to_list(len(ids) + 5)} if ids else set()
                to_copy = [d for d in docs if (d.get("session_id"), d.get("message_id")) not in have]
            try:
                if to_copy:
                    await target[coll].insert_many(to_copy, ordered=False)
            except Exception as exc:  # a chat the licensee's database already has (same jid) is refused; the rest are still saved
                logger.info("WA Hub: some %s were already in the company's own database: %s", coll, str(exc)[:200])
            await raw[coll].update_many({"_id": {"$in": [d["_id"] for d in docs]}}, {"$set": {"moved_to_tenant_db": tenant_name}})
            copied += len(docs)
            if len(docs) < 1000:
                break
    if copied:
        logger.info("WA Hub: %d chats/groups/messages of the user's numbers moved from the shared database to the company's own (%s)", copied, tenant_name)
    return copied


async def _check_and_repair_hub_rows(raw: Any, current_user: User, company: str, owner: bool) -> int:
    """Log where this user's numbers and their saved chats sit, and bring chats saved in the wrong place back.

    Two things made a chat of one of the user's own numbers invisible to their Hub: being saved under another company,
    and (for a licensee with its own database) being saved in the shared database. Both are put right here; a chat that
    already exists in the right place is left alone. Never done for the Platform Owner, whose reach is every company.
    """
    from backend.whatsapp_integration import _whatsapp_session_scope_query
    from backend.tenant_runtime import authenticated_tenant_database_name

    scope = await _whatsapp_session_scope_query(current_user)
    numbers = await raw["whatsapp_sessions"].find(scope, {"_id": 0, "session_id": 1, "company_id": 1, "added_by": 1}).to_list(50)
    # Never re-file the chats of a number shared from another company of the firm: they stay with its owner.
    sids = [n["session_id"] for n in numbers if n.get("session_id") and (owner or n.get("company_id") in (company, None, ""))]
    tenant_name = authenticated_tenant_database_name()
    shared_waiting = 0
    if sids and not owner:
        shared_waiting = await _move_shared_chats_to_own_database(raw, sids, company)
    client = getattr(_db(), "_mongo_client", None)
    hub = client[tenant_name] if (tenant_name and client is not None and not owner) else raw   # where this user's Hub reads
    by_company: Dict[str, int] = {}
    if sids:
        for row in await hub["whatsapp_hub_contacts"].aggregate(
                [{"$match": {"session_id": {"$in": sids}}}, {"$group": {"_id": "$company_id", "n": {"$sum": 1}}}]).to_list(50):
            by_company[str(row.get("_id"))] = int(row.get("n") or 0)
    logger.info("WA Hub inbox check: user=%s reads_as=%r owner=%s own_database=%s numbers=%s chats_by_company=%s moved_from_shared=%d",
                current_user.id, company, owner, tenant_name or "no (shared)",
                [(n.get("session_id"), n.get("company_id"), n.get("added_by")) for n in numbers], by_company, shared_waiting)
    if owner or not sids or not company:
        return shared_waiting

    moved = 0
    for coll in ("whatsapp_hub_contacts", "whatsapp_hub_groups"):
        try:
            wrong = await hub[coll].find({"session_id": {"$in": sids}, "company_id": {"$ne": company}}, {"_id": 1, "jid": 1}).to_list(5000)
            if not wrong:
                continue
            taken = {d.get("jid") for d in await hub[coll].find(
                {"company_id": company, "jid": {"$in": [w.get("jid") for w in wrong]}}, {"_id": 0, "jid": 1}).to_list(len(wrong) + 5)}
            movable = []
            for w in wrong:
                if w.get("jid") in taken:
                    continue
                taken.add(w.get("jid"))
                movable.append(w["_id"])
            for part in chunks(movable, 500):
                res = await hub[coll].update_many({"_id": {"$in": part}}, {"$set": {"company_id": company}})
                moved += int(getattr(res, "modified_count", 0) or 0)
        except Exception as exc:
            logger.warning("Could not bring %s of the user's numbers back into company %s: %s", coll, company, exc)
    try:
        res = await hub["whatsapp_hub_messages"].update_many(
            {"session_id": {"$in": sids}, "company_id": {"$ne": company}}, {"$set": {"company_id": company}})
        moved += int(getattr(res, "modified_count", 0) or 0)
    except Exception as exc:
        logger.warning("Could not bring messages of the user's numbers back into company %s: %s", company, exc)
    if moved:
        logger.info("WA Hub: %d saved chats/messages of the user's numbers were under another company; moved to %s", moved, company)
    return moved + shared_waiting


async def _claim_unowned_numbers(current_user: User) -> int:
    """Give a WhatsApp number that has no company to the user who owns it, and the chats already pushed for it.

    A number the Platform Owner added is saved with no company, so what the bridge pushed was saved with no company
    and the owner's Hub (which reads only its own workspace) stayed empty although every push succeeded. The Hub
    request itself knows exactly which company its reads use, so that company is written onto the owner's own
    company-less numbers and onto the rows already saved for them. Only numbers added by this user (or by nobody)
    are touched for the owner, and only the company's own people's numbers for a company user. Returns how many
    numbers and rows were claimed. Runs at most once a minute per user.
    """
    import time as _time
    from backend import dependencies as _deps
    from backend import tenant_runtime as _tr

    key = str(current_user.id)
    now = _time.monotonic()
    if now - _CLAIM_MEMO.get(key, -1e9) < 60:
        return 0
    _CLAIM_MEMO[key] = now
    try:
        owner = _is_platform_owner(current_user)
        company = str((_tr._owner_default_company_id() if owner else _tr.authenticated_company_id()) or "").strip()
        if not company or company.startswith("__"):
            return 0
        raw = _deps._raw_db
        blank = {"company_id": {"$in": [None, ""]}}
        if owner:
            mine: Dict[str, Any] = {"$or": [{"added_by": current_user.id}, {"added_by": {"$in": [None, ""]}}]}
        else:
            from backend.whatsapp_integration import _whatsapp_user_ids_for_scope
            mine = {"added_by": {"$in": await _whatsapp_user_ids_for_scope(current_user)}}
        numbers = await raw["whatsapp_sessions"].find({"$and": [blank, mine]}, {"_id": 0, "session_id": 1}).to_list(50)
        claimed = 0
        for n in numbers:
            sid = n.get("session_id")
            if not sid:
                continue
            await raw["whatsapp_sessions"].update_one({"session_id": sid, **blank}, {"$set": {"company_id": company}})
            claimed += 1
            for coll in ("whatsapp_hub_contacts", "whatsapp_hub_groups", "whatsapp_hub_messages"):
                try:
                    res = await raw[coll].update_many({"session_id": sid, **blank}, {"$set": {"company_id": company}})
                    claimed += int(getattr(res, "modified_count", 0) or 0)
                except Exception as exc:  # e.g. a chat that already exists in the company: leave the duplicate alone
                    logger.warning("Could not move %s of number %s into company %s: %s", coll, sid, company, exc)
            logger.info("WhatsApp number %s had no company; it and its chats now belong to %s", sid, company)
        async def _check() -> int:
            try:
                return await _check_and_repair_hub_rows(raw, current_user, company, owner)
            except Exception as exc:  # the check must never undo what was claimed above
                logger.warning("WA Hub inbox check failed: %s", exc)
                return 0

        if _RUN_HEAL_IN_BACKGROUND:
            # Moving thousands of saved chats takes a while: do it beside the request (it keeps this request's company
            # and database), and the Hub fills in on its next refresh.
            if key not in _HEALING:
                _HEALING.add(key)

                async def _bg() -> None:
                    try:
                        await _check()
                    finally:
                        _HEALING.discard(key)
                task = asyncio.get_running_loop().create_task(_bg())
                _BG_TASKS.add(task)
                task.add_done_callback(_BG_TASKS.discard)
        else:
            claimed += await _check()
        return claimed
    except Exception as exc:
        logger.warning("Could not claim company-less WhatsApp numbers for %s: %s", key, exc)
        return 0


# ── Webhook: single incoming message ─────────────────────────────────────────

# ── Photos, videos and files ─────────────────────────────────────────────────
# A received photo used to be a link to the bridge's temporary disk that stopped working after 15 minutes (and when
# the bridge restarted). The bridge now sends the file itself; it is kept in this app's own database next to the
# message, and shown through a signed link that is made fresh every time the chat is loaded.

_MEDIA_KIND = "wa_media"
_MEDIA_WINDOW = 6 * 3600                  # one link works for between one and two windows
_MAX_STORED_MEDIA = 16 * 1024 * 1024
# The database is small (the free plan holds 512 MB in all), so received files are kept only for a while:
#   * videos are not kept at all (24 videos took 178 MB in two days); the chat keeps the phone's link while it works;
#   * other files are kept for _KEEP_MEDIA_DAYS, and all of them together never take more than _MEDIA_TOTAL_CAP
#     (the oldest go first). A message whose file was removed says so instead of showing a broken picture.
_KEEP_MEDIA_DAYS = int(os.getenv("WA_KEEP_MEDIA_DAYS", "30") or 30)
_MEDIA_TOTAL_CAP = int(float(os.getenv("WA_MEDIA_TOTAL_CAP_MB", "150") or 150) * 1024 * 1024)
_PRUNE_EVERY = 600.0                      # seconds between clean-ups, per company
_LAST_PRUNE: Dict[str, float] = {}
# Shown inside the page; anything else is only ever offered as a download.
_INLINE_MEDIA = {
    "image/jpeg", "image/png", "image/webp", "image/gif",
    "video/mp4", "video/3gpp", "video/quicktime", "video/webm",
    "audio/ogg", "audio/mpeg", "audio/mp4", "audio/aac", "audio/opus",
    "application/pdf",
}
_MEDIA_NAME = re.compile(r"[\w.\-]{1,200}")


def _media_key() -> bytes:
    from backend.dependencies import JWT_SECRET
    return f"hub-media|{JWT_SECRET}".encode()


def _media_sig(session_id: str, name: str, exp: int) -> str:
    return hmac.new(_media_key(), f"{session_id}|{name}|{exp}".encode(), hashlib.sha256).hexdigest()


def _media_expiry(now: Optional[float] = None) -> int:
    """The end of the next window: the same value all through a window, so a photo's link does not change every time
    the chat is reloaded and the browser can keep the picture instead of downloading it again."""
    now = int(time.time() if now is None else now)
    return (now // _MEDIA_WINDOW + 2) * _MEDIA_WINDOW


def _signed_media_url(session_id: str, name: str) -> str:
    # Relative to the API, like every other call the page makes.
    from urllib.parse import quote
    exp = _media_expiry()
    return f"/whatsapp/hub/media/{quote(name)}?s={quote(session_id or '')}&e={exp}&sig={_media_sig(session_id or '', name, exp)}"


def _resigned_bridge_url(url: str) -> str:
    """An older photo is a link to the bridge's temporary disk, valid for 15 minutes. Where the file is still there,
    this makes the link work again."""
    secret = str(os.getenv("WA_BRIDGE_SECRET") or "").strip()
    if not secret or "/media/" not in url:
        return url
    base, _, rest = url.partition("/media/")
    filename = rest.split("?", 1)[0]
    if not _MEDIA_NAME.fullmatch(filename):
        return url
    exp = _media_expiry()
    sig = hmac.new(secret.encode(), f"{filename}.{exp}".encode(), hashlib.sha256).hexdigest()
    return f"{base}/media/{filename}?expires={exp}&sig={sig}"


def _fresh_media_url(m: dict) -> Optional[str]:
    ref = m.get("media_ref")
    if isinstance(ref, dict) and ref.get("name"):
        return _signed_media_url(str(m.get("session_id") or ""), str(ref["name"]))
    url = m.get("media_url")
    if isinstance(url, str) and url.startswith(("http://", "https://")) and "/media/" in url:
        return _resigned_bridge_url(url)
    return url  # a small preview picture (data:) or nothing


def _media_file_name(session_id: str, message_id: str, mime: str) -> str:
    ext = mimetypes.guess_extension((mime or "").split(";")[0].strip()) or ".bin"
    if ext in (".jpe", ".jpeg"):
        ext = ".jpg"
    stem = re.sub(r"[^\w\-]", "_", f"{session_id}__{message_id or secrets.token_hex(8)}")[:150]
    return f"{stem}{ext}"


def _media_not_kept(data: bytes, mime: str) -> bool:
    """A file that is never copied into the database (see _KEEP_MEDIA_DAYS above)."""
    return bool(data) and (str(mime or "").lower().startswith("video/") or len(data) > _MAX_STORED_MEDIA)


async def _prune_media(company_id: Optional[str], force: bool = False) -> int:
    """Remove kept files past their time or over the total cap, and mark their messages. Never raises."""
    key = str(company_id or "")
    now = time.time()
    if not force and now - _LAST_PRUNE.get(key, 0.0) < _PRUNE_EVERY:
        return 0
    _LAST_PRUNE[key] = now
    try:
        from backend import file_store
        cutoff = datetime.now(timezone.utc) - timedelta(days=_KEEP_MEDIA_DAYS)
        # An office computer keeps them: it copies every file down and only then is the database's copy removed.
        # Nothing is trimmed here then, not by age and not by the size cap, or files it has not copied yet are lost.
        # If the check itself fails, nothing is trimmed either.
        try:
            from backend.documents_depot_local import selected_computer
            if await selected_computer():
                return 0
        except Exception:
            logger.warning("WA Hub: could not check for an office computer; not trimming kept files", exc_info=True)
            return 0
        names = await file_store.prune_files(_MEDIA_KIND, company_id=company_id or None, older_than=cutoff, max_total_bytes=_MEDIA_TOTAL_CAP)
        for i in range(0, len(names), 500):
            await _db()["whatsapp_hub_messages"].update_many(
                {"media_ref.name": {"$in": names[i:i + 500]}}, {"$set": {"media_ref": None, "media_note": "removed"}})
        if names:
            logger.info("WA Hub: removed %d kept files to save database space", len(names))
        return len(names)
    except Exception:
        logger.warning("WA Hub: could not clean up kept files", exc_info=True)
        return 0


async def _keep_media(data: bytes, *, session_id: str, message_id: str, mime: str, company_id: Optional[str]) -> Optional[dict]:
    """Keep the file with the company's data. Returns what the message must remember, or None if it could not be kept."""
    if not data or _media_not_kept(data, mime):
        return None
    from backend import file_store
    name = _media_file_name(session_id, message_id, mime)
    try:
        await file_store.put_file(
            data, name=name, content_type=mime or "application/octet-stream",
            company_id=company_id or None, kind=_MEDIA_KIND, session_id=session_id, message_id=message_id,
        )
    except Exception:
        logger.warning("WA Hub: could not keep a received file (%s)", name, exc_info=True)
        return None
    await _prune_media(company_id)
    return {"name": name, "mime": mime, "size": len(data)}


@router.get("/media/{name}")
async def hub_media(name: str, s: str, e: int, sig: str):
    """A photo, video, voice note or document of a chat. No login (a picture tag cannot send one): the link itself is
    signed for one number and one file and stops working after a few hours; a fresh one comes with every chat load."""
    if not _MEDIA_NAME.fullmatch(name or "") or not s:
        raise HTTPException(404, "Not found")
    if e < int(time.time()) or not hmac.compare_digest(str(sig), _media_sig(s, name, e)):
        raise HTTPException(401, "This link has expired. Open the chat again.")
    company_id = await _scope_webhook_to_session_company(s)
    from backend import file_store
    found = await file_store.get_file(name, company_id=company_id or None, kind=_MEDIA_KIND)
    if not found:
        # Moved to the office computer: it sends the file up when asked.
        from backend.documents_depot_local import media_from_computer
        found = await media_from_computer(name, company_id or None)
    if not found:
        raise HTTPException(404, "Not found")
    data, meta = found
    mime = str(meta.get("content_type") or "application/octet-stream").split(";")[0].strip().lower()
    inline = mime in _INLINE_MEDIA
    return Response(
        content=data,
        media_type=mime if inline else "application/octet-stream",
        headers={
            "Cache-Control": "private, max-age=86400",
            "X-Content-Type-Options": "nosniff",
            "Content-Disposition": f'{"inline" if inline else "attachment"}; filename="{name}"',
        },
    )


@router.post("/webhook/message")
async def hub_incoming_message(request: Request):
    try:
        payload: Dict[str, Any] = await request.json()
    except Exception:
        raise HTTPException(400, "Invalid JSON")

    jid          = (payload.get("jid") or "").strip()
    session_id   = payload.get("session_id", "unknown")
    msg_id       = payload.get("message_id", "")
    body         = payload.get("body", "")
    is_group     = bool(payload.get("is_group"))
    sender_jid   = payload.get("sender_jid")
    sender_phone = payload.get("sender_phone")
    group_subj   = payload.get("group_subject")

    if not jid or not body:
        return {"ok": True}

    company_id = await _scope_webhook_to_session_company(session_id)

    ts_raw = payload.get("timestamp")
    ts     = datetime.fromtimestamp(ts_raw, tz=timezone.utc) if ts_raw else datetime.now(timezone.utc)
    db     = _db()

    if msg_id and await db["whatsapp_hub_messages"].find_one({"message_id": msg_id, "session_id": session_id}):
        return {"ok": True, "duplicate": True}

    phone = jid.split("@")[0]
    media_ref = None
    media_note = None
    media_b64 = payload.get("media_b64")
    if media_b64 and isinstance(media_b64, str):
        try:
            raw_media = base64.b64decode(media_b64, validate=False)
        except Exception:
            raw_media = b""
        media_ref = await _keep_media(
            raw_media, session_id=session_id, message_id=msg_id,
            mime=str(payload.get("media_mime") or ""), company_id=company_id,
        )
        if media_ref and not payload.get("file_size"):
            payload["file_size"] = media_ref["size"]
        if not media_ref and _media_not_kept(raw_media, str(payload.get("media_mime") or "")):
            payload["file_size"] = payload.get("file_size") or len(raw_media)
            media_note = "not_kept"
    stored_message = {
        "jid":           jid,
        "message_id":    msg_id,
        "session_id":    session_id,
        "session_label": payload.get("session_label", session_id),
        "direction":     "in",
        "from":          payload.get("from", phone),
        "to":            session_id,
        "is_group":      is_group,
        "sender_jid":    sender_jid,
        "sender_phone":  sender_phone,
        "contact_name":  payload.get("contact_name"),
        "body":          body,
        "media_url":     None if media_ref else payload.get("media_url"),   # kept in the database, or only a preview
        "media_ref":     media_ref,
        "media_note":    media_note,                  # not_kept (videos, very large files) | removed (cleaned up later)
        "media_type":    payload.get("media_type"),
        "filename":      payload.get("filename"),     # ★ v3.0
        "file_size":     payload.get("file_size"),    # ★ v3.0
        "timestamp":     ts,
        "read":          False,
        "assigned_to":   None,
    }
    inserted = await db["whatsapp_hub_messages"].insert_one(stored_message)
    stored_message["_id"] = inserted.inserted_id

    # Additive WhatsApp lead automation. The existing message processing above
    # remains synchronous and unchanged; AI runs in the background so it cannot
    # slow down or break the WhatsApp webhook. Telegram is not involved.
    if is_group and body.strip():
        asyncio.create_task(
            _process_whatsapp_lead_in_background(
                message=body,
                jid=jid,
                session_id=session_id,
                message_id=msg_id,
                sender_phone=sender_phone,
                sender_name=payload.get("contact_name"),
                group_subject=group_subj,
            )
        )

    # Documents Depot (ClientSync): a linked client group asking for a document. Cheap when the group is not linked,
    # runs in the background, and can never break message storage.
    if is_group and body.strip():
        try:
            from backend.documents_depot import schedule_group_message

            schedule_group_message(
                session_id=session_id, jid=jid, message_id=msg_id, sender_phone=sender_phone,
                sender_name=payload.get("contact_name"), text=body, group_subject=group_subj,
            )
        except Exception:
            logger.warning("Documents Depot hook failed without affecting the webhook", exc_info=True)

    # EngageX ChatPilot: automatic question-and-answer replies on the number(s) an Admin chose. One-to-one chats only;
    # runs in the background and can never break message storage.
    if not is_group and (body.strip() or payload.get("media_type")):
        try:
            from backend.chatpilot import schedule_message

            schedule_message(session_id=session_id, jid=jid, message_id=msg_id, text=body,
                             sender_phone=sender_phone, sender_name=payload.get("contact_name"),
                             quoted_text=payload.get("quoted_text"), media_type=payload.get("media_type"))
        except Exception:
            logger.warning("ChatPilot hook failed without affecting the webhook", exc_info=True)

    contact_name = group_subj if is_group else payload.get("contact_name")
    media_type   = payload.get("media_type")
    existing_contact = await db["whatsapp_hub_contacts"].find_one({"jid": jid}, {"display_name": 1})
    resolved_name = group_subj if is_group else _better_name(
        contact_name, existing_contact.get("display_name") if existing_contact else None, phone
    )
    if not is_group and not _is_real_name(resolved_name, phone):
        # Nothing from WhatsApp: use the name the firm already has on file for this number, if any.
        resolved_name = (await _lookup_crm_name(db, phone)) or resolved_name
    await db["whatsapp_hub_contacts"].update_one(
        {"jid": jid},
        {"$set": {
            "jid": jid, "phone": phone,
            "display_name": resolved_name,
            "is_group": is_group,
            "last_message_at": ts,
            "session_id": session_id,
            **({"left_group": False} if is_group else {}),   # a message arrived, so the number is in this group
            # Cache latest message inline — eliminates the N+1 per-contact query in GET /inbox
            "latest_message": {
                "body":         body,
                "direction":    "in",
                "timestamp":    ts,
                "sender_phone": sender_phone,
                "media_type":   media_type,
            },
        },
         "$inc": {"unread_count": 1}},
        upsert=True,
    )

    # ★ Push real-time event to all SSE subscribers. The event carries the message itself and the chat's new list entry,
    # so an open page shows both at once instead of downloading the chat list and the conversation again.
    _push_sse("message", {
        "jid":        jid,
        "session_id": session_id,
        "body":       body[:80],
        "timestamp":  ts.isoformat(),
        "message":    _format_message(stored_message),
        "contact": {
            "jid": jid, "phone": phone, "display_name": resolved_name, "is_group": is_group,
            "session_id": session_id, "last_message_at": _iso_utc(ts),
            "latest_message": {"body": body, "direction": "in", "timestamp": _iso_utc(ts),
                               "sender_phone": sender_phone, "media_type": media_type},
        },
    }, company_id)
    return {"ok": True}


# ── Webhook: contact names ───────────────────────────────────────────────────

@router.post("/webhook/contact-names")
async def hub_contact_names(request: Request):
    """Contact names learned by the bridge: names only.

    Names used to travel as if they were chats, which stamped every named contact "active just now" (they jumped to the
    top of the inbox) and created an empty chat for every contact in the phone book. This renames chats that already
    exist and nothing else: it never creates a chat and never changes when a chat was last active.

    tier 2 is a name saved in the phone's address book and replaces whatever name the chat had (unless the name was set
    by hand). tier 1 is the name the person set for themselves and is only used while the chat has no real name.
    """
    try:
        raw: Dict[str, Any] = await request.json()
    except Exception:
        raise HTTPException(400, "Invalid JSON")

    session_id = raw.get("session_id", "unknown")
    company_id = await _scope_webhook_to_session_company(session_id)
    db = _db()

    incoming: Dict[str, Dict[str, Any]] = {}
    for n in raw.get("names", []) or []:
        jid = str(n.get("jid") or "").strip()
        name = str(n.get("display_name") or n.get("name") or "").strip()
        if not jid.endswith("@s.whatsapp.net") or not name:
            continue
        phone = str(n.get("phone") or jid.split("@")[0])
        if not _is_real_name(name, phone):
            continue
        try:
            tier = 2 if int(n.get("tier") or 1) >= 2 else 1
        except (TypeError, ValueError):
            tier = 1
        prev = incoming.get(jid)
        if prev and prev["tier"] > tier:
            continue
        incoming[jid] = {"name": name, "tier": tier, "phone": phone}

    ops = []
    for part in chunks(list(incoming), 500):
        for d in await db["whatsapp_hub_contacts"].find(
            {"jid": {"$in": part}}, {"_id": 0, "jid": 1, "display_name": 1, "name_locked": 1}
        ).to_list(len(part) + 5):
            if d.get("name_locked"):
                continue
            new = incoming.get(d["jid"])
            if not new:
                continue
            current = d.get("display_name")
            has_real = _is_real_name(current, new["phone"])
            if new["tier"] == 1 and has_real:
                continue                      # a self-set name never replaces a real one
            if new["tier"] == 2 and has_real and str(current).strip() == new["name"]:
                continue                      # already shows this name
            ops.append(db["whatsapp_hub_contacts"].update_one(
                {"jid": d["jid"], "name_locked": {"$ne": True}},
                {"$set": {"display_name": new["name"], "name_source": "saved" if new["tier"] == 2 else "push"}}))
    if ops:
        await gather_limited(ops, 24, "contact names")

    named_from_clients = 0
    try:
        named_from_clients = await _fill_names_from_crm(db, company_id=company_id)
    except Exception:
        logger.warning("WA Hub: naming chats from Clients failed", exc_info=True)

    if ops:
        _push_sse("names", {"count": len(ops)}, company_id)
    logger.info("WA Hub contact-names: session=%s received=%d renamed=%d from_clients=%d",
                session_id, len(incoming), len(ops), named_from_clients)
    return {"ok": True, "received": len(incoming), "renamed": len(ops), "named_from_clients": named_from_clients}


# ── Webhook: bulk history sync ───────────────────────────────────────────────

def _utc(value: Any) -> Optional[datetime]:
    if not isinstance(value, datetime):
        return None
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def _chat_unchanged(saved: Optional[Dict[str, Any]], chat: Dict[str, Any], name: str, session_id: str) -> bool:
    """True when saving this chat from a sync would change nothing."""
    if not saved or saved.get("display_name") != name or saved.get("phone") != chat["phone"]:
        return False
    if saved.get("is_group") != chat["is_group"] or saved.get("session_id") != session_id:
        return False
    last = _utc(saved.get("last_message_at"))
    return not chat["timed"] or (last is not None and last >= chat["last_at"])


@router.post("/webhook/bulk-sync")
async def hub_bulk_sync(request: Request):
    """Chats and message history pushed by the bridge after a number connects or on Force Sync.

    The database is far from this server, so every round trip is slow. This used to look up and write each contact and
    each message one after another (hundreds of round trips, minutes in all), the bridge gave up after 15 seconds and
    retried, and the Hub stayed empty. It now looks everything up in a few queries and writes a couple of dozen rows at a
    time, so a few hundred chats finish in seconds.
    """
    try:
        raw: Dict[str, Any] = await request.json()
    except Exception:
        raise HTTPException(400, "Invalid JSON")

    session_id    = raw.get("session_id", "unknown")
    session_label = raw.get("session_label", session_id)
    company_id = await _scope_webhook_to_session_company(session_id)
    db = _db()

    # ── contacts ──
    parsed: List[Dict[str, Any]] = []
    seen_contacts: Dict[str, Dict[str, Any]] = {}
    for c in raw.get("contacts", []):
        jid = (c.get("jid") or "").strip()
        if not jid:
            continue
        last_at = None
        ts_str  = c.get("last_message_at")
        if ts_str:
            try:
                last_at = datetime.fromisoformat(ts_str.rstrip("Z")).replace(tzinfo=timezone.utc)
            except Exception:
                pass
        entry = {
            "jid": jid, "is_group": bool(c.get("is_group")) or jid.endswith("@g.us"),
            "phone": c.get("phone") or jid.split("@")[0], "name": c.get("display_name"),
            "last_at": last_at or datetime.now(timezone.utc), "timed": last_at is not None,
        }
        # The same chat can be listed twice (a phone number and its hidden id); merge so two writes never race for one chat.
        prev = seen_contacts.get(jid)
        if prev:
            prev["name"] = entry["name"] or prev["name"]
            prev["last_at"] = max(prev["last_at"], entry["last_at"])
            prev["timed"] = prev["timed"] or entry["timed"]
            continue
        seen_contacts[jid] = entry
        parsed.append(entry)

    # Names already saved, for every jid in this push, in a few queries instead of one per contact.
    names: Dict[str, Optional[str]] = {}
    saved: Dict[str, Dict[str, Any]] = {}
    contact_jids = list({p["jid"] for p in parsed})
    for part in chunks(contact_jids, 500):
        for d in await db["whatsapp_hub_contacts"].find(
                {"jid": {"$in": part}},
                {"_id": 0, "jid": 1, "display_name": 1, "phone": 1, "is_group": 1, "session_id": 1,
                 "last_message_at": 1}).to_list(len(part) + 5):
            names[d["jid"]] = d.get("display_name")
            saved[d["jid"]] = d

    contact_ops = []
    for p in parsed:
        existing_name = names.get(p["jid"])
        if p["is_group"]:
            display_name = p["name"] or existing_name or "Group"
        else:
            display_name = _better_name(p["name"], existing_name, p["phone"])
        names[p["jid"]] = display_name
        # The bridge sends its whole list again after every reconnect. Writing the unchanged chats one by one used
        # up the database's allowance and slowed every screen.
        if _chat_unchanged(saved.get(p["jid"]), p, display_name, session_id):
            continue
        # $set (not $setOnInsert) for display_name so contacts get their real name on every sync; the merge above makes
        # sure this can only ever upgrade a name, never replace a real one with a worse value.
        contact_ops.append(db["whatsapp_hub_contacts"].update_one(
            {"jid": p["jid"]},
            {"$set":         {"jid": p["jid"], "phone": p["phone"], "is_group": p["is_group"],
                              "display_name": display_name, "session_id": session_id},
             "$setOnInsert": {"unread_count": 0},
             "$max":         {"last_message_at": p["last_at"]}},
            upsert=True))
    contacts_upserted = len(parsed)
    await gather_limited(contact_ops, 24, "chat saves")

    # ── messages ──
    msgs = [m for m in raw.get("messages", []) if (m.get("jid") or "").strip() and m.get("body", "")]
    ids = list({m.get("message_id") for m in msgs if m.get("message_id")})
    have = set()
    for part in chunks(ids, 500):
        for d in await db["whatsapp_hub_messages"].find({"message_id": {"$in": part}}, {"_id": 0, "message_id": 1, "session_id": 1}).to_list(len(part) * 3 + 5):
            have.add((d.get("message_id"), d.get("session_id")))

    new_docs: List[Dict[str, Any]] = []
    latest: Dict[str, Dict[str, Any]] = {}
    for m in msgs:
        jid       = m["jid"].strip()
        body      = m.get("body", "")
        msg_id    = m.get("message_id", "")
        m_session = m.get("session_id", session_id)
        direction = m.get("direction", "in")
        is_group  = bool(m.get("is_group")) or jid.endswith("@g.us")
        ts_raw    = m.get("timestamp")
        ts        = datetime.fromtimestamp(ts_raw, tz=timezone.utc) if ts_raw else datetime.now(timezone.utc)
        if msg_id:
            if (msg_id, m_session) in have:
                continue
            have.add((msg_id, m_session))
        phone      = jid.split("@")[0]
        contact_nm = m.get("contact_name")
        media_type = m.get("media_type")
        new_docs.append({
            "jid":           jid,
            "message_id":    msg_id,
            "session_id":    m_session,
            "session_label": m.get("session_label", session_label),
            "direction":     direction,
            "from":          m.get("from_phone", m.get("from", phone)),
            "to":            m_session if direction == "out" else phone,
            "is_group":      is_group,
            "sender_jid":    m.get("sender_jid"),
            "sender_phone":  m.get("sender_phone"),
            "contact_name":  contact_nm,
            "body":          body,
            "media_url":     m.get("media_url"),
            "media_type":    media_type,
            "filename":      m.get("filename"),
            "file_size":     None,
            "timestamp":     ts,
            "read":          direction == "out",
            "assigned_to":   None,
        })
        # The chat row shows the newest message of that chat; the name is upgraded as better ones appear.
        cur = latest.setdefault(jid, {"ts": ts, "m_session": m_session, "is_group": is_group, "phone": phone, "cache": None, "max_ts": ts})
        if is_group:
            names[jid] = contact_nm or names.get(jid) or "Group"
        else:
            names[jid] = _better_name(contact_nm, names.get(jid), phone)
        if cur["cache"] is None or ts >= cur["ts"]:
            cur.update(ts=ts, m_session=m_session,
                       cache={"body": body, "direction": direction, "timestamp": ts, "sender_phone": m.get("sender_phone"), "media_type": media_type})
        cur["max_ts"] = max(cur["max_ts"], ts)

    for part in chunks(new_docs, 400):
        await db["whatsapp_hub_messages"].insert_many(part, ordered=False)
    messages_stored = len(new_docs)

    # Chats that only appear through messages: look up the names we did not already have, once.
    missing = [j for j in latest if j not in names]
    for part in chunks(missing, 500):
        for d in await db["whatsapp_hub_contacts"].find({"jid": {"$in": part}}, {"_id": 0, "jid": 1, "display_name": 1}).to_list(len(part) + 5):
            names.setdefault(d["jid"], d.get("display_name"))

    await gather_limited([
        db["whatsapp_hub_contacts"].update_one(
            {"jid": jid},
            {"$set":         {"jid": jid, "phone": v["phone"], "session_id": v["m_session"], "is_group": v["is_group"],
                              "display_name": names.get(jid) or ("Group" if v["is_group"] else v["phone"]), "latest_message": v["cache"]},
             "$max":         {"last_message_at": v["max_ts"]},
             "$setOnInsert": {"unread_count": 0}},
            upsert=True)
        for jid, v in latest.items()], 24, "chat previews")

    visible_now = -1
    if contacts_upserted:
        try:  # read back inside the same company: proves the chats just saved can be found by that company
            visible_now = await db["whatsapp_hub_contacts"].count_documents({"session_id": session_id})
        except Exception as exc:
            logger.warning("WA Hub bulk-sync read-back failed: %s", exc)
    logger.info("WA Hub bulk-sync: session=%s contacts=%d messages=%d (found again by the number's company: %d)",
                session_id, contacts_upserted, messages_stored, visible_now)
    _push_sse("sync", {"session_id": session_id, "contacts": contacts_upserted, "messages": messages_stored}, company_id)
    return {"ok": True, "contacts_upserted": contacts_upserted, "messages_stored": messages_stored}


# ── Webhook: group metadata ──────────────────────────────────────────────────

@router.post("/webhook/groups")
async def hub_groups_sync(request: Request):
    try:
        raw: Dict[str, Any] = await request.json()
    except Exception:
        raise HTTPException(400, "Invalid JSON")

    session_id = raw.get("session_id", "unknown")
    company_id = await _scope_webhook_to_session_company(session_id)
    db = _db()
    now = datetime.now(timezone.utc)
    ops = []
    stored = 0
    seen_groups = set()
    for g in raw.get("groups", []) or []:
        jid = (g.get("jid") or "").strip()
        if not jid.endswith("@g.us") or jid in seen_groups:
            continue
        seen_groups.add(jid)
        ops.append(db["whatsapp_hub_groups"].update_one(
            {"jid": jid},
            {"$set": {
                "jid":          jid,
                "subject":      g.get("subject"),
                "description":  g.get("description"),
                "owner":        g.get("owner"),
                "participants": g.get("participants", []),
                "created_at":   g.get("created_at"),
                "session_id":   session_id,
                "updated_at":   now,
            }},
            upsert=True))
        ops.append(db["whatsapp_hub_contacts"].update_one(
            {"jid": jid},
            {"$set":         {"jid": jid, "phone": jid.split("@")[0],
                              "display_name": g.get("subject") or "Group",
                              "is_group": True, "session_id": session_id, "left_group": False},
             "$setOnInsert": {"unread_count": 0, "last_message_at": now}},
            upsert=True))
        stored += 1
    # Two writes per group, a couple of dozen at a time (they used to run one after another and timed out).
    await gather_limited(ops, 24, "group saves")
    if stored:
        _push_sse("groups", {"session_id": session_id, "groups": stored}, company_id)   # pages showing the group list update by themselves
    return {"ok": True, "groups_stored": stored}


# ── Inbox ────────────────────────────────────────────────────────────────────

@router.get("/inbox")
async def hub_inbox(
    session_id: Optional[str] = None,
    unread_only: bool = False,
    include_groups: bool = True,
    groups_only: bool = False,
    archived: bool = False,
    favorites_only: bool = False,
    limit: int = 200,
    skip: int = 0,
    current_user: User = Depends(get_current_user),
):
    if not await _has_hub_access(current_user):
        raise HTTPException(403, "You do not have WhatsApp Hub access.")
    db = _db()
    filt: Dict[str, Any] = {}
    if session_id:  filt["session_id"]   = session_id
    if unread_only: filt["unread_count"] = {"$gt": 0}
    # Favourites are personal: this matches only the chats the person asking has starred.
    if favorites_only: filt["favorited_by"] = current_user.id
    filt["archived"] = True if archived else {"$ne": True}
    if groups_only:
        filt["is_group"] = True
    elif not include_groups:
        filt["is_group"] = {"$ne": True}

    async def _page():
        # The list and the count do not depend on each other; the database is far away, so ask for both at once.
        return await asyncio.gather(
            db["whatsapp_hub_contacts"].find(filt).sort("last_message_at", -1).skip(skip).limit(limit).to_list(limit),
            db["whatsapp_hub_contacts"].count_documents(filt),
        )

    contacts, total = await _page()
    if skip == 0 and await _claim_unowned_numbers(current_user):
        contacts, total = await _page()
    if skip == 0:
        _schedule_crm_fill(db)

    result = []
    from datetime import datetime as _dt
    def _ts(v):
        return v.isoformat() if isinstance(v, _dt) else v

    seen_chats: set = set()
    for c in contacts:
        if (c.get("session_id"), c["jid"]) in seen_chats:
            continue
        seen_chats.add((c.get("session_id"), c["jid"]))
        # Use the latest_message cached inline on the contact doc (written by both the
        # incoming-message webhook and the bulk-sync handler). This avoids the previous
        # N+1 pattern (one extra DB query per contact) which caused 500ms+ inbox loads.
        cached_latest = c.get("latest_message")
        result.append({
            "jid":             c["jid"],
            "phone":           c.get("phone"),
            "display_name":    c.get("display_name"),
            "is_group":        bool(c.get("is_group")),
            "last_message_at": _ts(c.get("last_message_at")),
            "unread_count":    c.get("unread_count", 0),
            "session_id":      c.get("session_id"),
            "profile_pic_url": _avatar_url(c),
            "archived":        bool(c.get("archived")),
            "starred":         bool(c.get("starred")),
            "favorite":        _is_favorite(c, current_user),
            "latest_message": {
                "body":         cached_latest.get("body", "") if cached_latest else "",
                "direction":    cached_latest.get("direction", "in") if cached_latest else "in",
                "timestamp":    _ts(cached_latest.get("timestamp")) if cached_latest else None,
                "sender_phone": cached_latest.get("sender_phone") if cached_latest else None,
                "media_type":   cached_latest.get("media_type") if cached_latest else None,
            } if cached_latest else None,
        })
    return {"contacts": result, "total": total}


# ── Groups list ──────────────────────────────────────────────────────────────

@router.get("/groups")
async def hub_groups_list(
    session_id: Optional[str] = None,
    current_user: User = Depends(get_current_user),
):
    if not await _has_hub_access(current_user):
        raise HTTPException(403, "No access")
    db    = _db()
    filt: Dict[str, Any] = {}
    if session_id: filt["session_id"] = session_id
    groups = await db["whatsapp_hub_groups"].find(filt).sort("subject", 1).to_list(500)
    return {"groups": [_safe(g) for g in groups]}


@router.get("/groups/{group_jid:path}/participants")
async def hub_group_participants(
    group_jid: str,
    current_user: User = Depends(get_current_user),
):
    if not await _has_hub_access(current_user):
        raise HTTPException(403, "No access")
    db  = _db()
    grp = await db["whatsapp_hub_groups"].find_one({"jid": group_jid})
    if not grp:
        raise HTTPException(404, "Group not found")
    return {
        "jid":          grp["jid"],
        "subject":      grp.get("subject"),
        "participants": grp.get("participants", []),
        "owner":        grp.get("owner"),
    }


# ── Contact profile pic ──────────────────────────────────────────────────────

@router.get("/contacts/{contact_jid:path}/profile-pic")
async def hub_contact_profile_pic(
    contact_jid: str,
    session_id: Optional[str] = None,
    current_user: User = Depends(get_current_user),
):
    if not await _has_hub_access(current_user):
        raise HTTPException(403, "No access")
    from backend.whatsapp_integration import _get_cached_sessions, _bridge_get
    try:
        sessions = await _get_cached_sessions()
        conn     = [s for s in sessions if s.get("status") == "connected"]
        if not conn:
            raise HTTPException(503, "No connected session")
        sid = session_id or conn[0]["sessionId"]
        import urllib.parse
        encoded = urllib.parse.quote(contact_jid, safe="")
        result  = await _bridge_get(f"/sessions/{sid}/contacts/{encoded}/profile-pic")
        return result
    except HTTPException:
        raise
    except Exception as e:
        return {"url": None, "error": str(e)}


# ── Profile pictures ─────────────────────────────────────────────────────────
# The page asks for the pictures of the chats on screen. A picture is fetched from WhatsApp once, kept with the company's
# data (like a photo in a chat) and shown through the same signed, cacheable link, so WhatsApp is not asked again every
# time the page opens, and the picture does not vanish when WhatsApp's own link expires.

_AVATAR_FRESH      = 7 * 86400     # a kept picture is looked up again after a week
_AVATAR_NONE_FRESH = 2 * 86400     # "no picture" or "hidden from us" is asked again after two days
_AVATAR_RETRY      = 10 * 60       # after a failure, wait a little before asking again
_AVATAR_BATCH      = 15            # chats per request
_AVATAR_BUDGET     = 25.0          # seconds one request may spend asking the bridge
_AVATAR_GAP        = 0.25          # a short pause between questions to WhatsApp
_AVATAR_MAX        = 400 * 1024
_AVATAR_MIMES      = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp"}
_AVATAR_GATE       = asyncio.Semaphore(1)   # one picture question to the bridge at a time


def _avatar_url(contact: Optional[dict]) -> Optional[str]:
    ref = (contact or {}).get("avatar_ref")
    sid = str((contact or {}).get("session_id") or "")
    if isinstance(ref, dict) and ref.get("name") and sid:
        return _signed_media_url(sid, str(ref["name"]))
    return None


def _avatar_needs_asking(contact: dict, now: float) -> str:
    """'fresh' (use what is kept), 'wait' (it failed a moment ago) or 'ask'."""
    if float(contact.get("avatar_retry_after") or 0) > now:
        return "wait"
    checked = contact.get("avatar_checked")
    if checked is None:
        return "ask"
    limit = _AVATAR_FRESH if contact.get("avatar_ref") else _AVATAR_NONE_FRESH
    return "fresh" if now - float(checked) < limit else "ask"


async def _fetch_avatar(contact: dict, company_id: Optional[str]) -> str:
    """Ask the bridge for one chat's picture and keep the answer. Returns 'kept', 'none' or 'error'."""
    from urllib.parse import quote
    from backend.whatsapp_integration import _bridge_get
    db = _db()
    jid, sid, now = str(contact["jid"]), str(contact.get("session_id") or ""), time.time()
    if not sid:
        return "error"

    async def _retry_later() -> str:
        await db["whatsapp_hub_contacts"].update_one({"_id": contact["_id"]}, {"$set": {"avatar_retry_after": now + _AVATAR_RETRY}})
        return "error"

    try:
        answer = await _bridge_get(f"/sessions/{quote(sid, safe='')}/contacts/{quote(jid, safe='')}/profile-pic-image", retries=1)
    except Exception:
        return await _retry_later()
    if not isinstance(answer, dict):
        return await _retry_later()

    if answer.get("found"):
        mime = str(answer.get("mime") or "").split(";")[0].strip().lower()
        try:
            data = base64.b64decode(str(answer.get("b64") or ""), validate=True)
        except Exception:
            data = b""
        if mime not in _AVATAR_MIMES or not data or len(data) > _AVATAR_MAX:
            return await _retry_later()
        digest = hashlib.sha1(data).hexdigest()
        ref = contact.get("avatar_ref") if isinstance(contact.get("avatar_ref"), dict) else None
        if not (ref and ref.get("sha1") == digest and ref.get("name")):        # a picture that did not change is not kept twice
            from backend import file_store
            name = "avatar__" + re.sub(r"[^\w\-]", "_", jid)[:150] + _AVATAR_MIMES[mime]
            try:
                await file_store.put_file(data, name=name, content_type=mime, company_id=company_id or None,
                                          kind=_MEDIA_KIND, session_id=sid, message_id=f"avatar:{jid}")
            except Exception:
                logger.warning("WA Hub: could not keep a profile picture (%s)", name, exc_info=True)
                return await _retry_later()
            ref = {"name": name, "mime": mime, "size": len(data), "sha1": digest}
        await db["whatsapp_hub_contacts"].update_one(
            {"_id": contact["_id"]},
            {"$set": {"avatar_ref": ref, "avatar_checked": now}, "$unset": {"avatar_retry_after": ""}})
        contact["avatar_ref"] = ref
        return "kept"

    if answer.get("reason") == "none":
        await db["whatsapp_hub_contacts"].update_one(
            {"_id": contact["_id"]},
            {"$set": {"avatar_checked": now}, "$unset": {"avatar_ref": "", "avatar_retry_after": ""}})
        contact.pop("avatar_ref", None)
        return "none"
    return await _retry_later()


@router.post("/avatars")
async def hub_avatars(request: Request, current_user: User = Depends(get_current_user)):
    """Profile pictures for the chats the page is showing. Body: {"jids": [...]}. Answers {"avatars": {jid: link or null}};
    a chat that could not be asked just now is left out, so the page asks again later."""
    if not await _has_hub_access(current_user):
        raise HTTPException(403, "You do not have WhatsApp Hub access.")
    try:
        body = await request.json()
    except Exception:
        body = {}
    asked = body.get("jids") if isinstance(body, dict) else None
    jids: List[str] = []
    for j in asked if isinstance(asked, list) else []:
        if isinstance(j, str) and 3 <= len(j) <= 120 and "@" in j and j not in jids:
            jids.append(j)
        if len(jids) >= _AVATAR_BATCH:
            break
    if not jids:
        return {"avatars": {}}

    rows = await _db()["whatsapp_hub_contacts"].find({"jid": {"$in": jids}}).to_list(length=len(jids) * 4)
    contacts: Dict[str, dict] = {}
    for r in rows:
        contacts.setdefault(r["jid"], r)

    now, out, todo = time.time(), {}, []
    for jid in jids:
        c = contacts.get(jid)
        if c is None:
            out[jid] = None                            # not a chat of this company: nothing to show
        elif _avatar_needs_asking(c, now) == "ask":
            todo.append(c)
        else:
            out[jid] = _avatar_url(c)

    if todo:
        from backend.tenant_runtime import authenticated_company_id
        company_id = authenticated_company_id()
        deadline = time.monotonic() + _AVATAR_BUDGET
        async with _AVATAR_GATE:
            for c in todo:
                if time.monotonic() > deadline:
                    break
                if await _fetch_avatar(c, company_id) != "error":
                    out[c["jid"]] = _avatar_url(c)
                await asyncio.sleep(_AVATAR_GAP)
    return {"avatars": out}


# ── Conversation ─────────────────────────────────────────────────────────────

def _iso_utc(ts: Any) -> Any:
    """A time the way the database hands it back: UTC with no zone suffix. The page adds the "Z" itself, so a time that
    already ends in "+00:00" (what a freshly built, zone-aware time gives) would show as an invalid date."""
    if isinstance(ts, datetime):
        if ts.tzinfo is not None:
            ts = ts.astimezone(timezone.utc).replace(tzinfo=None)
        return ts.isoformat()
    return ts


def _format_message(m: dict) -> dict:
    """One stored message as the Hub shows it (the same shape for the conversation and for the live event)."""
    ts = _iso_utc(m.get("timestamp"))
    media_url = _fresh_media_url(m)
    ref = m.get("media_ref") if isinstance(m.get("media_ref"), dict) else None
    fname = m.get("filename") or (ref.get("name") if ref else None) \
        or (media_url.split("?", 1)[0].rsplit("/", 1)[-1] if media_url and not media_url.startswith("data:") else None)
    return {
        "id":            str(m["_id"]),
        "message_id":    m.get("message_id"),
        "session_id":    m.get("session_id"),
        "session_label": m.get("session_label"),
        "direction":     m.get("direction", "in"),
        "from":          m.get("from"),
        "is_group":      bool(m.get("is_group")),
        "sender_jid":    m.get("sender_jid"),
        "sender_phone":  m.get("sender_phone"),
        "contact_name":  m.get("contact_name"),
        "body":          m.get("body", ""),
        "media_url":     media_url,
        "media_note":    m.get("media_note"),
        "media_type":    m.get("media_type"),
        "filename":      fname,
        "file_size":     m.get("file_size") or (ref.get("size") if ref else None),
        "timestamp":     ts,
        "read":          m.get("read", False),
        "starred":       bool(m.get("starred")),
        "assigned_to":   m.get("assigned_to"),
    }


@router.get("/conversations/{contact_jid:path}")
async def hub_conversation(
    contact_jid: str,
    limit: int = 200,
    before: Optional[str] = None,
    after: Optional[str] = None,
    current_user: User = Depends(get_current_user),
):
    """A chat's messages, newest `limit`. `before` pages back to older ones. `after` returns only what was stored after
    that message (oldest first), which is all an open page needs to stay current."""
    if not await _has_hub_access(current_user):
        raise HTTPException(403, "No access")
    db = _db()

    query: Dict[str, Any] = {"jid": contact_jid}
    from bson import ObjectId as ObjId
    newer_only = False
    if after:
        try:
            query["_id"] = {"$gt": ObjId(after)}
            newer_only = True
        except Exception:
            pass
    elif before:
        try:
            query["_id"] = {"$lt": ObjId(before)}
        except Exception:
            pass

    cursor = db["whatsapp_hub_messages"].find(query)
    cursor = cursor.sort("_id", 1) if newer_only else cursor.sort("timestamp", -1)
    # The two reads do not depend on each other; the database is far away, so ask for both at once.
    msgs, contact = await asyncio.gather(
        cursor.limit(limit).to_list(limit),
        db["whatsapp_hub_contacts"].find_one({"jid": contact_jid}),
    )
    if not newer_only:
        msgs.reverse()

    # Messages older than 7 days are kept on the office computer (backend/desktop_wa_archive.py). Scrolling up past
    # the database's oldest message asks that computer for the older ones.
    older_on_computer = False
    if not newer_only:
        from backend import desktop_wa_archive as wa_archive
        if len(msgs) < limit and await wa_archive.has_older(contact_jid):
            older_on_computer = True
            if before:
                start = str(msgs[0]["_id"]) if msgs else before
                older, older_on_computer = await wa_archive.older_from_computer(contact_jid, start, limit - len(msgs))
                msgs = older + msgs

    logger.info("WA Hub conversation: jid=%s messages_found=%d%s", contact_jid, len(msgs), " (newer only)" if newer_only else "")

    shown = _safe(contact) if contact else None
    if shown is not None:
        shown.pop("favorited_by", None)               # other people's favourites are private
        shown["favorite"] = _is_favorite(contact, current_user)
        for internal in ("avatar_ref", "avatar_checked", "avatar_retry_after"):
            shown.pop(internal, None)
        shown["profile_pic_url"] = _avatar_url(contact)

    return {
        "contact":  shown,
        "is_group": bool(contact and contact.get("is_group")),
        "messages": [_format_message(m) for m in msgs],
        "older_on_computer": older_on_computer,
    }


# ── Reply — text ─────────────────────────────────────────────────────────────

@router.post("/reply")
async def hub_reply(body: HubReply, current_user: User = Depends(get_current_user)):
    if not await _has_hub_access(current_user, "create"):
        raise HTTPException(403, "No access")
    from backend.whatsapp_integration import _bridge_post, _bridge_post_large, resolve_sendable_session

    # Only a number that belongs to the caller's company; never the bridge default.
    session_id = await resolve_sendable_session(current_user, body.session_id)
    if not session_id:
        raise HTTPException(503, "No connected WhatsApp session.")

    send_jid = await _resolve_send_jid(body.jid, session_id)
    if not send_jid:
        raise HTTPException(422, "Cannot send: @lid JID could not be resolved to a real phone number. Try again after receiving a message from this contact.")

    db = _db()
    attachment = None
    try:        # ChatPilot shortcut: a reply that is only "#gst" goes out as that service's documents checklist
        from backend.chatpilot import expand_shortcut, shortcut_pdf

        attachment = await shortcut_pdf(body.message)
        expanded = await expand_shortcut(body.message)
        if expanded:
            body.message = expanded[:4096]
    except Exception:
        logger.warning("ChatPilot shortcut could not be expanded", exc_info=True)
    result = await _bridge_post("/send", {"to": send_jid, "message": body.message, "sessionId": session_id})
    if not result.get("success"):
        raise HTTPException(502, result.get("error", "Bridge send failed"))

    ts   = datetime.now(timezone.utc)
    phone = body.jid.split("@")[0]
    await db["whatsapp_hub_messages"].insert_one({
        "jid": body.jid, "message_id": result.get("messageId", ""),
        "session_id": session_id,
        "session_label": session_id,
        "direction": "out",
        "from": session_id,
        "to": phone,
        "is_group": body.jid.endswith("@g.us"),
        "body": body.message,
        "media_url": None, "media_type": None, "filename": None, "file_size": None,
        "timestamp": ts,
        "read": True, "assigned_to": None,
    })
    await db["whatsapp_hub_contacts"].update_one(
        {"jid": body.jid},
        {"$set": {
            "last_message_at": ts,
            "latest_message": {
                "body":         body.message,
                "direction":    "out",
                "timestamp":    ts,
                "sender_phone": None,
                "media_type":   None,
            },
        }},
        upsert=False,
    )
    if attachment:
        data, filename, caption = attachment
        sent = await _bridge_post_large("/send-media-base64", {
            "to": send_jid, "sessionId": session_id, "base64": base64.b64encode(data).decode(),
            "mimeType": "application/pdf", "filename": filename, "caption": caption})
        if not sent.get("success"):
            raise HTTPException(502, "The message was sent, but the checklist PDF could not be. Try again in a minute.")
        await db["whatsapp_hub_messages"].insert_one({
            "jid": body.jid, "message_id": sent.get("messageId", ""), "session_id": session_id, "session_label": session_id,
            "direction": "out", "from": session_id, "to": phone, "is_group": body.jid.endswith("@g.us"), "body": caption,
            "media_url": None, "media_type": "document", "filename": filename, "file_size": len(data), "timestamp": ts,
            "read": True, "assigned_to": None})
    return {"ok": True, "messageId": result.get("messageId")}


# ── Reply — media ────────────────────────────────────────────────────────────

@router.post("/reply-media")
async def hub_reply_media(body: HubReplyMedia, current_user: User = Depends(get_current_user)):
    if not await _has_hub_access(current_user, "create"):
        raise HTTPException(403, "No access")
    from backend.whatsapp_integration import _bridge_post, resolve_sendable_session

    # Only a number that belongs to the caller's company; never the bridge default.
    session_id = await resolve_sendable_session(current_user, body.session_id)
    if not session_id:
        raise HTTPException(503, "No connected WhatsApp session.")

    send_jid = await _resolve_send_jid(body.jid, session_id)
    if not send_jid:
        raise HTTPException(422, "Cannot send: @lid JID could not be resolved.")

    result = await _bridge_post("/send-media-base64", {
        "to": send_jid, "sessionId": session_id,
        "base64": body.base64, "mimeType": body.mime_type,
        "filename": body.filename, "caption": body.caption,
    })
    if not result.get("success"):
        raise HTTPException(502, result.get("error", "Bridge media send failed"))

    db  = _db()
    ts  = datetime.now(timezone.utc)
    phone = body.jid.split("@")[0]
    media_type = "image" if body.mime_type.startswith("image/") \
        else "video"    if body.mime_type.startswith("video/") \
        else "audio"    if body.mime_type.startswith("audio/") \
        else "document"
    # Keep what was sent, so the picture shows in the chat (it used to show as an empty bubble).
    media_ref = None
    try:
        sent_bytes = base64.b64decode(body.base64.split(",", 1)[-1], validate=False)
    except Exception:
        sent_bytes = b""
    if sent_bytes:
        from backend.tenant_runtime import authenticated_company_id
        media_ref = await _keep_media(
            sent_bytes, session_id=session_id, message_id=str(result.get("messageId") or ""),
            mime=body.mime_type, company_id=shared_whatsapp().get(session_id) or authenticated_company_id(),
        )
    await db["whatsapp_hub_messages"].insert_one({
        "jid": body.jid, "message_id": result.get("messageId", ""),
        "session_id": session_id,
        "direction": "out",
        "from": session_id,
        "to": phone,
        "is_group": body.jid.endswith("@g.us"),
        "body": body.caption or f"[{media_type}]",
        "media_url": None, "media_ref": media_ref, "media_type": media_type,
        "media_note": None if media_ref or not _media_not_kept(sent_bytes, body.mime_type) else "not_kept",
        "filename": body.filename, "file_size": len(sent_bytes) or None,
        "timestamp": ts,
        "read": True, "assigned_to": None,
    })
    await db["whatsapp_hub_contacts"].update_one(
        {"jid": body.jid},
        {"$set": {"last_message_at": ts, "latest_message": {
            "body": body.caption or f"[{media_type}]", "direction": "out", "timestamp": ts,
            "sender_phone": None, "media_type": media_type}}},
        upsert=False,
    )
    return {"ok": True, "messageId": result.get("messageId")}


# ── Mark read ────────────────────────────────────────────────────────────────

@router.patch("/conversations/{contact_jid:path}/read")
async def hub_mark_read(contact_jid: str, current_user: User = Depends(get_current_user)):
    if not await _has_hub_access(current_user):
        raise HTTPException(403, "No access")
    db = _db()
    await db["whatsapp_hub_messages"].update_many({"jid": contact_jid, "direction": "in"}, {"$set": {"read": True}})
    await db["whatsapp_hub_contacts"].update_one({"jid": contact_jid}, {"$set": {"unread_count": 0}})
    return {"ok": True}


# ── Unread count ─────────────────────────────────────────────────────────────

@router.get("/unread-count")
async def hub_unread_count(current_user: User = Depends(get_current_user)):
    if not await _has_hub_access(current_user):
        raise HTTPException(403, "No access")
    db    = _db()
    total = await db["whatsapp_hub_contacts"].aggregate([
        {"$match": {"unread_count": {"$gt": 0}, "archived": {"$ne": True}}},
        {"$group": {"_id": None, "total": {"$sum": "$unread_count"}}},
    ]).to_list(1)
    return {"total": total[0]["total"] if total else 0}


# ── Delete conversation ──────────────────────────────────────────────────────

@router.delete("/conversations/{contact_jid:path}")
async def hub_delete_conversation(contact_jid: str, current_user: User = Depends(get_current_user)):
    if not await _has_hub_access(current_user, "delete"):
        raise HTTPException(403, "No access")
    db = _db()
    await db["whatsapp_hub_messages"].delete_many({"jid": contact_jid})
    try:
        from backend import desktop_wa_archive as wa_archive
        await wa_archive.forget_chat(contact_jid)          # and the office computer's copy of its older messages
    except Exception:
        logger.warning("WA Hub: could not ask the office computer to delete its copy of %s", contact_jid, exc_info=True)
    await db["whatsapp_hub_contacts"].delete_one({"jid": contact_jid})
    return {"ok": True}


# ── Assign ───────────────────────────────────────────────────────────────────

@router.patch("/conversations/{contact_jid:path}/assign")
async def hub_assign(contact_jid: str, body: ConversationAssign, current_user: User = Depends(get_current_user)):
    if not await _has_hub_access(current_user):
        raise HTTPException(403, "No access")
    db = _db()
    await db["whatsapp_hub_messages"].update_many({"jid": contact_jid}, {"$set": {"assigned_to": body.user_id}})
    return {"ok": True, "assigned_to": body.user_id}


# ── Archive ──────────────────────────────────────────────────────────────────

@router.patch("/conversations/{contact_jid:path}/archive")
async def hub_archive_conversation(
    contact_jid: str,
    request: Request,
    current_user: User = Depends(get_current_user),
):
    if not await _has_hub_access(current_user):
        raise HTTPException(403, "No access")
    try:
        data = await request.json()
        archived = bool(data.get("archived", True))
    except Exception:
        archived = True
    db = _db()
    await db["whatsapp_hub_contacts"].update_one({"jid": contact_jid}, {"$set": {"archived": archived}})
    return {"ok": True, "archived": archived}


# ── Favourite ────────────────────────────────────────────────────────────────

@router.patch("/conversations/{contact_jid:path}/favorite")
async def hub_favorite_conversation(
    contact_jid: str,
    request: Request,
    current_user: User = Depends(get_current_user),
):
    """Star or un-star a chat for the person asking. Each person keeps their own favourites."""
    if not await _has_hub_access(current_user):
        raise HTTPException(403, "No access")
    try:
        data = await request.json()
    except Exception:
        data = {}
    if not isinstance(data, dict):
        data = {}
    favorite = bool(data.get("favorite", True))
    # A chat is one record per company (whichever number it arrived on), so the chat id alone finds it.
    change = {"$addToSet": {"favorited_by": current_user.id}} if favorite else {"$pull": {"favorited_by": current_user.id}}
    done = await _db()["whatsapp_hub_contacts"].update_many({"jid": contact_jid}, change)
    if not done.matched_count:
        raise HTTPException(404, "Chat not found")
    return {"ok": True, "favorite": favorite}


# ── Star message ─────────────────────────────────────────────────────────────

@router.patch("/messages/{message_id}/star")
async def hub_star_message(
    message_id: str,
    request: Request,
    current_user: User = Depends(get_current_user),
):
    if not await _has_hub_access(current_user):
        raise HTTPException(403, "No access")
    from bson import ObjectId
    try:
        data = await request.json()
        starred = bool(data.get("starred", True))
    except Exception:
        starred = True
    db = _db()
    await db["whatsapp_hub_messages"].update_one({"_id": ObjectId(message_id)}, {"$set": {"starred": starred}})
    return {"ok": True, "starred": starred}


# ── Starred messages ─────────────────────────────────────────────────────────

@router.get("/starred")
async def hub_starred_messages(
    session_id: Optional[str] = None,
    limit: int = 100,
    current_user: User = Depends(get_current_user),
):
    if not await _has_hub_access(current_user):
        raise HTTPException(403, "No access")
    db   = _db()
    filt: Dict[str, Any] = {"starred": True}
    if session_id: filt["session_id"] = session_id
    msgs = await db["whatsapp_hub_messages"].find(filt).sort("timestamp", -1).limit(limit).to_list(limit)
    return {"messages": [{
        "id":        str(m["_id"]),
        "jid":       m.get("jid"),
        "body":      m.get("body"),
        "direction": m.get("direction"),
        "timestamp": m.get("timestamp"),
    } for m in msgs]}


# ── Conversation search ──────────────────────────────────────────────────────

@router.get("/conversations/{contact_jid:path}/search")
async def hub_conversation_search(
    contact_jid: str,
    q: str = "",
    limit: int = 50,
    current_user: User = Depends(get_current_user),
):
    if not await _has_hub_access(current_user):
        raise HTTPException(403, "No access")
    if not q.strip():
        return {"messages": []}
    db  = _db()
    pat = {"$regex": re.escape(q.strip()), "$options": "i"}
    msgs = await db["whatsapp_hub_messages"].find({"jid": contact_jid, "body": pat}) \
        .sort("timestamp", -1).limit(limit).to_list(limit)
    return {"messages": [{
        "id":        str(m["_id"]),
        "body":      m.get("body"),
        "direction": m.get("direction"),
        "timestamp": m.get("timestamp"),
    } for m in msgs]}


# ── SSE: real-time event stream ──────────────────────────────────────────────

async def _consume_stream_token(raw_token: str):
    """Consume a short-lived, single-use SSE credential atomically."""
    from backend import dependencies as _dependencies

    if not raw_token:
        return None
    raw_db = getattr(_dependencies, "_raw_db", None)
    if raw_db is None:
        return None
    token_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
    now = datetime.now(timezone.utc)
    record = await raw_db.whatsapp_sse_tokens.find_one({
        "token_hash": token_hash,
        "used": False,
        "expires_at": {"$gt": now},
    })
    if not record:
        return None
    result = await raw_db.whatsapp_sse_tokens.update_one(
        {"_id": record.get("_id"), "used": False},
        {"$set": {"used": True, "used_at": now}},
    )
    if getattr(result, "modified_count", 0) != 1:
        return None
    return record


async def _resolve_stream_user(request: Request, token: Optional[str]):
    """The EventSource cannot send headers: ``?token=`` carries a 60-second,
    single-use stream credential (POST /events-token). An Authorization
    header (opaque SaaS session or legacy JWT) is accepted for internal
    callers. (Formerly whatsapp_sse_compat.)"""
    import jwt as _jwt
    from backend import dependencies as _dependencies

    auth_header = request.headers.get("Authorization", "")
    bearer_token = auth_header[7:] if auth_header.startswith("Bearer ") else None

    if token:
        record = await _consume_stream_token(token)
        if record:
            raw_db = getattr(_dependencies, "_raw_db", None)
            user_doc = None
            if raw_db is not None:
                user_doc = await raw_db.users.find_one(
                    {"id": str(record.get("user_id") or ""), "status": "active"}
                )
            if user_doc:
                stored_company_id = str(user_doc.get("company_id") or "").strip()
                minted_company_id = str(record.get("company_id") or "").strip()
                if minted_company_id and stored_company_id and minted_company_id != stored_company_id:
                    raise HTTPException(401, "Invalid stream credential")
                user_doc.pop("_id", None)
                user_doc = _dependencies._normalize_permissions(user_doc)
                try:
                    return _dependencies.User(**user_doc)
                except Exception:
                    pass
        raise HTTPException(401, "Invalid or expired stream credential")

    if not bearer_token:
        raise HTTPException(401, "Authentication required")

    # Licensee opaque-session resolver (as used here in production).
    user = await _dependencies._licensee_saas_session_user(bearer_token)
    if user is not None:
        return user

    try:
        payload = _jwt.decode(bearer_token, _dependencies.JWT_SECRET, algorithms=[_dependencies.ALGORITHM])
        user_id = payload.get("sub")
    except _jwt.PyJWTError:
        user_id = None

    if not user_id:
        raise HTTPException(401, "Invalid token")

    db = _db()
    user_doc = await db["users"].find_one({"id": str(user_id)})
    if not user_doc:
        raise HTTPException(401, "User not found")

    user_doc.pop("_id", None)
    user_doc = _dependencies._normalize_permissions(user_doc)
    try:
        return User(**user_doc)
    except Exception:
        raise HTTPException(401, "Invalid user session")


@router.get("/events")
async def hub_events(request: Request, token: Optional[str] = None):
    """Server-Sent Events: streams new-message events to the frontend."""
    current_user = await _resolve_stream_user(request, token)
    if not await _has_hub_access(current_user):
        raise HTTPException(403, "No WhatsApp Hub access")

    queue = _subscribe_sse(current_user)

    async def generator():
        try:
            yield "event: connected\ndata: {}\n\n"
            while True:
                if await request.is_disconnected():
                    break
                try:
                    payload = await asyncio.wait_for(queue.get(), timeout=15)
                except asyncio.TimeoutError:
                    # SSE comment keeps the Render/browser connection alive.
                    yield ": keepalive\n\n"
                    continue

                event_name = payload.get("event", "message")
                data = payload.get("data", {})
                yield f"event: {event_name}\ndata: {json.dumps(data, default=str)}\n\n"
        finally:
            try:
                _sse_queues.remove(queue)
            except ValueError:
                pass

    return StreamingResponse(
        generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )


# ── Global search ────────────────────────────────────────────────────────────

@router.get("/search")
async def hub_global_search(
    q: str = "",
    limit: int = 30,
    current_user: User = Depends(get_current_user),
):
    if not await _has_hub_access(current_user):
        raise HTTPException(403, "No access")
    if not q.strip():
        return {"contacts": [], "messages": []}
    db      = _db()
    pattern = {"$regex": re.escape(q.strip()), "$options": "i"}

    contacts = await db["whatsapp_hub_contacts"].find({
        "$or": [{"display_name": pattern}, {"phone": pattern}]
    }).limit(limit).to_list(limit)

    messages = await db["whatsapp_hub_messages"].find({
        "body": pattern
    }).sort("timestamp", -1).limit(limit).to_list(limit)

    return {
        "contacts": [{"jid": c["jid"], "display_name": c.get("display_name"), "phone": c.get("phone")} for c in contacts],
        "messages": [{"id": str(m["_id"]), "jid": m.get("jid"), "body": m.get("body"), "timestamp": m.get("timestamp")} for m in messages],
    }


# ── Access management ─────────────────────────────────────────────────────────

@router.get("/access")
async def hub_list_access(current_user: User = Depends(require_admin())):
    db    = _db()
    users = await db["users"].find({}, {"_id": 0, "id": 1, "name": 1, "email": 1, "role": 1, "wa_hub_access": 1}).to_list(200)
    return {"users": [{"id": u.get("id"), "name": u.get("name"), "email": u.get("email"), "role": u.get("role"), "wa_hub_access": u.get("wa_hub_access", False)} for u in users]}


@router.patch("/access/{user_id}")
async def hub_update_access(user_id: str, body: HubAccessUpdate, current_user: User = Depends(require_admin())):
    # Users are keyed by UUID string in the "id" field, not by MongoDB ObjectId "_id".
    db = _db()
    user_query = {"id": user_id}
    if not _is_platform_owner(current_user):
        user_query = _scope_user_query(user_query)
    result = await db["users"].update_one(user_query, {"$set": {"wa_hub_access": body.grant}})
    if result.matched_count == 0:
        raise HTTPException(404, "User not found")
    return {"ok": True, "user_id": user_id, "wa_hub_access": body.grant}


class HubAccessRequest(BaseModel):
    reason: str = Field(..., min_length=5, max_length=500)


@router.post("/access/request")
async def hub_request_access(body: HubAccessRequest, current_user: User = Depends(get_current_user)):
    if current_user.role == "admin" or await _has_hub_access(current_user):
        return {"message": "Already have access"}
    db       = _db()
    existing = await db["whatsapp_hub_access_requests"].find_one({"user_id": str(current_user.id), "status": "pending"})
    if existing:
        return {"message": "Request already pending"}
    await db["whatsapp_hub_access_requests"].insert_one({
        "user_id": str(current_user.id), "company_id": getattr(current_user, "company_id", None),
        "user_name": current_user.name, "user_email": current_user.email,
        "reason": body.reason, "status": "pending", "created_at": datetime.now(timezone.utc),
    })
    return {"message": "Access request submitted."}


@router.get("/access/requests")
async def hub_list_requests(current_user: User = Depends(require_admin())):
    db   = _db()
    query = {"status": "pending"}
    if not _is_platform_owner(current_user):
        query["company_id"] = getattr(current_user, "company_id", None)
    reqs = await db["whatsapp_hub_access_requests"].find(query).to_list(100)
    return {"requests": [{"id": str(r["_id"]), "user_id": r["user_id"], "user_name": r.get("user_name"), "user_email": r.get("user_email"), "reason": r.get("reason"), "created_at": r.get("created_at")} for r in reqs]}


class HubAccessDecision(BaseModel):
    request_id: str
    approved: bool


@router.post("/access/decide")
async def hub_decide_access(body: HubAccessDecision, current_user: User = Depends(require_admin())):
    from bson import ObjectId
    db  = _db()
    req_query = {"_id": ObjectId(body.request_id)}
    if not _is_platform_owner(current_user):
        req_query["company_id"] = getattr(current_user, "company_id", None)
    req = await db["whatsapp_hub_access_requests"].find_one(req_query)
    if not req:
        raise HTTPException(404, "Not found")
    status = "approved" if body.approved else "rejected"
    await db["whatsapp_hub_access_requests"].update_one(req_query, {"$set": {"status": status}})
    if body.approved:
        # req["user_id"] is a UUID string stored in the "id" field (not MongoDB "_id")
        user_query = {"id": req["user_id"]}
        if not _is_platform_owner(current_user):
            user_query = _scope_user_query(user_query)
        result = await db["users"].update_one(user_query, {"$set": {"wa_hub_access": True}})
        if result.matched_count == 0:
            raise HTTPException(404, "Requested user is outside your tenant scope.")
    return {"ok": True, "status": status}


# Registered last, as it was when whatsapp_sse_compat appended it.
@router.post("/events-token")
async def issue_stream_token(current_user=Depends(get_current_user)):
    """Mint the 60-second, single-use credential the EventSource sends."""
    from backend import dependencies as _dependencies

    raw_db = getattr(_dependencies, "_raw_db", None)
    if raw_db is None:
        raise HTTPException(503, "Session store unavailable")
    raw_token = secrets.token_urlsafe(32)
    token_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
    now = datetime.now(timezone.utc)
    await raw_db.whatsapp_sse_tokens.insert_one({
        "token_hash": token_hash,
        "user_id": str(getattr(current_user, "id", "") or ""),
        "company_id": str(getattr(current_user, "company_id", "") or ""),
        "created_at": now,
        "expires_at": now + timedelta(seconds=60),
        "used": False,
    })
    return {"stream_token": raw_token, "expires_in": 60}
