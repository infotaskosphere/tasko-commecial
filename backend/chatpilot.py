"""EngageX > ChatPilot: WhatsApp auto-replies for people who message the firm's chosen number(s).

Someone writes to a selected WhatsApp number (a one-to-one chat, never a group). ChatPilot greets them with the firm's
pre-drafted message and a short menu, then walks them through a question-and-answer flow:

  1. Documents checklist  -> asks which service, sends that service's checklist (the same lists Quotations uses)
  2. Get a quotation      -> asks the service, their name (and e-mail), creates a quotation in Quotations and sends
                             the PDF on WhatsApp (or keeps it as a draft for the team to check, if chosen)
  3. Share a requirement  -> takes the requirement in their own words and their name
  4. Talk to our team     -> tells the team and stays quiet in that chat

Every chat that gives a name, a service or a requirement becomes a lead in LeadSense (one lead per phone number; a
returning person updates their lead). Common questions can be answered from the firm's own Q&A list.

Safety rules:
  * Nothing is answered until an Admin switches ChatPilot on and picks the number(s).
  * Groups, and numbers on the "never answer" list, are ignored. Optionally existing clients are ignored too.
  * When a person from the team replies in a chat (from WhatsApp Hub or the phone), ChatPilot stays quiet there.
  * "STOP" switches ChatPilot off for that chat. At most a few automatic messages per chat per hour.
  * It runs in the background after the message is stored, so it can never break the WhatsApp webhook.
"""
from __future__ import annotations

import asyncio
import base64
import copy
import logging
import re
import uuid
from datetime import date, datetime, timedelta, timezone
from typing import Any, Awaitable, Callable, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from backend.dependencies import db, get_current_user
from backend.models import User

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/engagex/whatsapp/chatpilot", tags=["engagex-chatpilot"])

SETTINGS, CHATS, EVENTS = "chatpilot_settings", "chatpilot_chats", "chatpilot_events"
PAGE_FLAG = "can_view_engagex_whatsapp"
MAX_PER_HOUR = 14              # automatic messages per chat per hour (stops loops with other bots)
SIM_PREFIX = "sim:"

DETAIL_KEYS = ("name", "mobile", "email")
ANSWER_MODES = ("everyone", "new_only", "known_on_request")
GENERIC_SHORTCUTS = {"#checklist", "#documents", "#docs"}
DEFAULT_SHORTCUTS = {
    "GST Registration": "#gst", "GST Return Filing": "#gstreturn", "GST Annual Return (GSTR-9)": "#gstr9",
    "Income Tax Return (ITR) - Individual": "#itr", "Income Tax Return (ITR) - Business": "#itrbusiness", "TDS Return Filing": "#tds",
    "Tax Audit (Form 3CA/3CB)": "#taxaudit", "Company Registration (Pvt. Ltd.)": "#company", "LLP Registration": "#llp",
    "ROC Annual Compliance": "#roc", "Trademark Registration": "#trademark", "MSME / Udyam Registration": "#msme",
    "Accounting & Bookkeeping": "#accounting", "Payroll Processing": "#payroll", "FEMA / RBI Compliance": "#fema",
    "DSC (Digital Signature Certificate)": "#dsc", "Other / Custom Service": "#other",
}
YES_WORDS = {"yes", "y", "yes same", "same", "same number", "this", "this one", "this number", "ok", "okay", "haan", "ha", "han", "ji",
             "yes this", "correct", "right"}
MENU_ITEMS = [("checklist", "Documents checklist for a service"), ("quote", "Get a quotation"),
              ("requirement", "Share your requirement"), ("team", "Talk to our team")]
NUM_EMOJI = ["1️⃣", "2️⃣", "3️⃣", "4️⃣", "5️⃣", "6️⃣", "7️⃣", "8️⃣", "9️⃣", "🔟"]

DEFAULT_MESSAGES: Dict[str, str] = {
    "welcome": "Hello{name_part}! 👋 Welcome to *{firm_name}*.\nI'm the automatic assistant and can help you right away.\n\n{menu}",
    "menu": "Please reply with a number:\n{menu_items}",
    "pick_service": "Which service is this for? Please reply with the number:\n{services_list}",
    "welcome_details": "Hello! 👋 Welcome to *{firm_name}*.\nTo help you quickly, I'll take a few details first.",
    "ask_name": "May I have your name, please?{skip_hint}",
    "ask_mobile": "Thank you, {name}. Is this WhatsApp number the best one to call you on? Reply *yes*, or type another mobile number.{skip_hint}",
    "ask_email": "Thank you, {name}. Your e-mail address, please?{skip_hint}",
    "invalid_name": "Sorry, I didn't get your name. Please type your name.{skip_hint}",
    "invalid_mobile": "That doesn't look like a mobile number. Please type the 10-digit number, or reply *yes* to use this WhatsApp number.{skip_hint}",
    "invalid_email": "That doesn't look like an e-mail address (like name@example.com). Please type it again.{skip_hint}",
    "skip_hint": "\n(Reply *skip* to continue without it.)",
    "details_done": "Thank you, {name}! 🙏\n\n{menu}",
    "menu_checklist": "Documents checklist for a service",
    "menu_quote": "Get a quotation",
    "menu_requirement": "Share your requirement",
    "menu_team": "Talk to our team",
    "checklist_empty": "Our team will tell you the documents for your case.",
    "quote_caption": "Quotation {quotation_no} - {service}",
    "ask_requirement": "Please type your requirement in one message - what you need, and any deadline. Our team will read it.",
    "checklist_header": "📋 *Documents needed for {service}*",
    "checklist_footer": "You can send these on this chat or by e-mail.\nReply *2* for a quotation or *4* to talk to our team.",
    "quote_sent": "Here is your quotation for *{service}*, {name}. 📄\nTotal: *{total}*. It is valid for {validity_days} days.\nReply *4* if you would like to talk to our team.",
    "quote_review": "Thank you, {name}. Our team is preparing your quotation for *{service}* and will send it here shortly.",
    "quote_no_price": "Thank you, {name}. The fee for *{service}* depends on your case, so our team will send you a quotation here shortly.",
    "requirement_thanks": "Thank you, {name}! 🙏 We have noted your requirement and our team will get back to you shortly.",
    "handoff": "Sure - our team has been told and will reply to you here shortly. 🙏",
    "not_understood": "Sorry, I didn't get that. Reply *MENU* to see the options, or *4* to talk to our team.",
    "stopped": "Okay, you won't get automatic replies on this chat any more. Our team can still reply to you here.",
}

DEFAULT_SETTINGS: Dict[str, Any] = {
    "enabled": False,
    "session_ids": [],                # WhatsApp numbers ChatPilot answers on
    "answer": "everyone",             # everyone | new_only (never known numbers) | known_on_request (known: only documents/quotation)
    "firm_name": "",
    "quotation_company_id": "",       # Quotations company profile the quotation is issued from
    "quote_mode": "send",             # send (PDF goes out at once) | review (draft for the team, then they send it)
    "ask_email": True,                # kept for older saved settings; the details list below decides now
    "details": [],                    # the details to collect, in order: [{key: name|mobile|email, enabled, required}]
    "details_when": "start",          # start (before anything else) | needed (only before a quotation or requirement)
    "use_whatsapp_name": False,       # True: take the WhatsApp profile name instead of asking for the name
    "create_leads": True,
    "notify_team": True,
    "human_pause_hours": 12,          # stay quiet in a chat for this long after someone from the team replied
    "restart_hours": 24,              # after this much silence the next message starts from the welcome again
    "blocked_numbers": [],
    "messages": DEFAULT_MESSAGES,
    "services": [],                   # filled from the Quotations checklists on first read
    "faqs": [],                       # {id, question, keywords[], answer}
}

QUOTE_WORDS = ["quote", "quotation", "price", "prices", "pricing", "fee", "fees", "charge", "charges", "cost", "costs", "rate", "rates",
               "kitna", "kitne", "kharcha", "estimate", "budget", "proposal"]
CHECKLIST_WORDS = ["document", "documents", "docs", "checklist", "check list", "papers", "required", "requirements", "kya chahiye",
                   "kaunse", "kagaz", "what do you need", "what is needed", "list"]
TEAM_WORDS = ["talk", "speak", "call", "call me", "human", "agent", "person", "staff", "team", "executive", "callback", "call back"]
GREET_WORDS = {"hi", "hii", "hiii", "hello", "helo", "hey", "hy", "namaste", "namaskar", "good morning", "good afternoon",
               "good evening", "start", "menu", "options", "help", "hlo", "jai shree krishna", "kem cho"}
STOP_WORDS = {"stop", "unsubscribe", "stop bot", "no more messages"}
SKIP_WORDS = {"skip", "no", "na", "nahi", "none", "later", "-"}
SERVICE_HINTS: Dict[str, List[str]] = {
    "GST Registration": ["gst registration", "gst number", "gstin", "new gst", "gst reg"],
    "GST Return Filing": ["gst return", "gstr1", "gstr 1", "gstr3b", "gstr 3b", "gst filing", "monthly return"],
    "GST Annual Return (GSTR-9)": ["gstr9", "gstr 9", "annual return", "gst annual"],
    "Income Tax Return (ITR) - Individual": ["itr", "income tax return", "salary return", "form 16", "it return"],
    "Income Tax Return (ITR) - Business": ["business itr", "itr business", "itr 3", "itr 4", "business return"],
    "TDS Return Filing": ["tds", "24q", "26q", "tds return"],
    "Tax Audit (Form 3CA/3CB)": ["tax audit", "3cd", "3ca", "3cb", "audit"],
    "Company Registration (Pvt. Ltd.)": ["company registration", "private limited", "pvt ltd", "incorporation", "new company", "company formation"],
    "LLP Registration": ["llp"],
    "ROC Annual Compliance": ["roc", "mca", "annual filing", "aoc 4", "mgt 7"],
    "Trademark Registration": ["trademark", "trade mark", "brand name", "logo registration", "tm"],
    "MSME / Udyam Registration": ["msme", "udyam", "udyog aadhaar"],
    "Accounting & Bookkeeping": ["accounting", "bookkeeping", "book keeping", "accounts", "tally"],
    "Payroll Processing": ["payroll", "salary processing", "pf", "esic"],
    "FEMA / RBI Compliance": ["fema", "rbi", "fdi", "odi"],
    "DSC (Digital Signature Certificate)": ["dsc", "digital signature"],
    "Other / Custom Service": [],
}


# ── small helpers ───────────────────────────────────────────────────────────

def now() -> datetime:
    return datetime.now(timezone.utc)


def iso(v: Optional[datetime] = None) -> str:
    return (v or now()).isoformat()


def norm(text: Any) -> str:
    s = str(text or "").lower().replace("&", " and ")
    s = re.sub(r"[^a-z0-9@.\u0900-\u097f\u0a80-\u0aff]+", " ", s)
    return " ".join(s.split())


def hit(text: str, words) -> bool:
    t = f" {norm(text)} "
    return any(w and f" {norm(w)} " in t for w in words or [])


def phone10(value: Any) -> str:
    d = "".join(ch for ch in str(value or "") if ch.isdigit())
    return d[-10:] if len(d) >= 7 else ""


def _parse_dt(v: Any) -> Optional[datetime]:
    if isinstance(v, datetime):
        return v if v.tzinfo else v.replace(tzinfo=timezone.utc)
    try:
        d = datetime.fromisoformat(str(v))
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except Exception:
        return None


def money(v: float) -> str:
    try:
        return "₹" + f"{float(v):,.2f}".rstrip("0").rstrip(".")
    except Exception:
        return f"₹{v}"


def fill(template: str, **values) -> str:
    out = str(template or "")
    for k, v in values.items():
        out = out.replace("{" + k + "}", "" if v is None else str(v))
    return re.sub(r"\{[a-z_]+\}", "", out).strip()


def real_name(name: Any, phone: str = "") -> str:
    n = " ".join(str(name or "").split()).strip()
    if not n or len(n) > 60 or phone10(n) or (phone and phone10(n) == phone10(phone)):
        return ""
    if not re.search(r"[A-Za-z\u0900-\u097f\u0a80-\u0aff]", n):
        return ""
    return n[:60]


def default_services() -> List[dict]:
    try:
        from backend.quotations import SERVICE_CHECKLISTS
    except Exception:
        SERVICE_CHECKLISTS = {}
    out = []
    for name, docs in SERVICE_CHECKLISTS.items():
        out.append({"id": re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")[:40], "name": name, "enabled": True,
                    "keywords": list(SERVICE_HINTS.get(name, [])), "price": 0, "checklist": list(docs),
                    "shortcut": DEFAULT_SHORTCUTS.get(name, "")})
    return out


def clean_settings(raw: Optional[dict]) -> dict:
    """Merge a saved or posted settings document with the defaults and keep every value in range."""
    s = copy.deepcopy(DEFAULT_SETTINGS)
    raw = dict(raw or {})
    for k in ("enabled", "ask_email", "create_leads", "notify_team", "use_whatsapp_name"):
        if k in raw:
            s[k] = bool(raw[k])
    s["session_ids"] = [str(x)[:80] for x in (raw.get("session_ids") or []) if str(x).strip()][:10]
    s["answer"] = raw.get("answer") if raw.get("answer") in ANSWER_MODES else "everyone"
    s["quote_mode"] = raw.get("quote_mode") if raw.get("quote_mode") in ("send", "review") else "send"
    s["firm_name"] = str(raw.get("firm_name") or "").strip()[:120]
    s["details_when"] = raw.get("details_when") if raw.get("details_when") in ("start", "needed") else "start"
    details, seen_keys = [], set()
    for d in raw.get("details") or []:
        key = str((d or {}).get("key") or "")
        if key in DETAIL_KEYS and key not in seen_keys:
            seen_keys.add(key)
            details.append({"key": key, "enabled": d.get("enabled", True) is not False, "required": bool(d.get("required"))})
    if not details:      # older settings: name, then mobile, then e-mail (e-mail as the old "Ask for e-mail" switch said)
        details = [{"key": "name", "enabled": True, "required": True}, {"key": "mobile", "enabled": True, "required": False},
                   {"key": "email", "enabled": s["ask_email"], "required": False}]
    for key in DETAIL_KEYS:
        if key not in {d["key"] for d in details}:
            details.append({"key": key, "enabled": False, "required": False})
    s["details"] = details
    s["quotation_company_id"] = str(raw.get("quotation_company_id") or "").strip()[:80]
    for k, lo, hi, dflt in (("human_pause_hours", 0, 168, 12), ("restart_hours", 1, 720, 24)):
        try:
            s[k] = max(lo, min(hi, float(raw.get(k, dflt))))
        except Exception:
            s[k] = dflt
    s["blocked_numbers"] = sorted({phone10(x) for x in (raw.get("blocked_numbers") or []) if phone10(x)})[:500]
    msgs = dict(DEFAULT_MESSAGES)
    for k, v in (raw.get("messages") or {}).items():
        if k in msgs and (str(v or "").strip() or k == "skip_hint"):      # the "reply skip" line may be left empty
            msgs[k] = str(v or "")[:2000]
    s["messages"] = msgs
    services = []
    seen = set()
    taken = set(GENERIC_SHORTCUTS)
    for i, sv in enumerate(raw.get("services") or default_services()):
        name = " ".join(str((sv or {}).get("name") or "").split())[:100]
        if not name or name.lower() in seen:
            continue
        seen.add(name.lower())
        try:
            price = max(0.0, round(float(sv.get("price") or 0), 2))
        except Exception:
            price = 0.0
        services.append({
            "id": str(sv.get("id") or re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_") or f"s{i}")[:40], "name": name,
            "enabled": sv.get("enabled", True) is not False, "price": price,
            "keywords": [str(k).strip()[:60] for k in (sv.get("keywords") or []) if str(k).strip()][:30],
            "checklist": [str(c).strip()[:200] for c in (sv.get("checklist") or []) if str(c).strip()][:40],
            "shortcut": _clean_shortcut(sv.get("shortcut") if "shortcut" in sv else DEFAULT_SHORTCUTS.get(name, ""), taken),
        })
    s["services"] = services[:60]
    faqs = []
    for f in raw.get("faqs") or []:
        q, a = str((f or {}).get("question") or "").strip()[:200], str((f or {}).get("answer") or "").strip()[:1500]
        kws = [str(k).strip()[:60] for k in (f.get("keywords") or []) if str(k).strip()][:20]
        if a and (q or kws):
            faqs.append({"id": str(f.get("id") or uuid.uuid4().hex[:10])[:40], "question": q, "keywords": kws or [q], "answer": a})
    s["faqs"] = faqs[:50]
    return s


def _clean_shortcut(value: Any, taken: set) -> str:
    """A shortcut is one word starting with # (added when missing), unique across services."""
    v = re.sub(r"[^a-z0-9_]+", "", str(value or "").strip().lower().lstrip("#/"))[:24]
    if not v:
        return ""
    v = "#" + v
    if v in taken:
        return ""
    taken.add(v)
    return v


async def load_settings() -> dict:
    doc = await db[SETTINGS].find_one({"_key": "main"}, {"_id": 0}) or {}
    return clean_settings(doc)


def enabled_services(s: dict) -> List[dict]:
    return [x for x in s["services"] if x.get("enabled")]


def find_service(text: str, s: dict) -> Optional[dict]:
    """The service a message is about: its name, or one of its keywords, as whole words. Longest match wins."""
    best, best_len = None, 0
    for sv in enabled_services(s):
        for kw in [sv["name"], *sv.get("keywords", [])]:
            k = norm(kw)
            if k and f" {k} " in f" {norm(text)} " and len(k) > best_len:
                best, best_len = sv, len(k)
    return best


def pick_number(text: str, count: int) -> Optional[int]:
    m = re.fullmatch(r"\s*(?:option\s*)?(\d{1,2})\s*[.)]?\s*", str(text or "").lower())
    if m and 1 <= int(m.group(1)) <= count:
        return int(m.group(1))
    for i, e in enumerate(NUM_EMOJI[:count]):
        if str(text or "").strip() == e:
            return i + 1
    return None


def find_shortcut(text: str, s: dict) -> Optional[dict]:
    """A message that is a service's shortcut (e.g. "#gst") -> that service. "#checklist" alone -> {} (show the list)."""
    first = str(text or "").strip().lower().split(" ")[0] if str(text or "").strip() else ""
    if not first.startswith("#"):
        return None
    first = "#" + re.sub(r"[^a-z0-9_]+", "", first.lstrip("#"))
    if first in GENERIC_SHORTCUTS:
        return {}
    return next((sv for sv in enabled_services(s) if sv.get("shortcut") == first), None)


def checklist_text(s: dict, chat: dict, svc: dict, footer: bool = True) -> str:
    docs = svc.get("checklist") or []
    body = _say(s, {**chat, "service": svc["name"]}, "checklist_header") + "\n\n" + (
        "\n".join(f"{i + 1}. {d}" for i, d in enumerate(docs)) or _say(s, chat, "checklist_empty"))
    return body + ("\n\n" + _say(s, chat, "checklist_footer") if footer else "")


def find_faq(text: str, s: dict) -> Optional[dict]:
    for f in s["faqs"]:
        if hit(text, f["keywords"]):
            return f
    return None


def menu_items_text(s: dict) -> str:
    return "\n".join(f"{NUM_EMOJI[i]} {s['messages'].get('menu_' + key) or label}" for i, (key, label) in enumerate(MENU_ITEMS))


def menu_text(s: dict) -> str:
    return fill(s["messages"]["menu"], menu_items=menu_items_text(s))


def services_text(s: dict) -> str:
    return "\n".join(f"{i + 1}. {sv['name']}" for i, sv in enumerate(enabled_services(s)))


# ── sending ────────────────────────────────────────────────────────────────

class Outbox:
    """Where replies go: WhatsApp for real chats, a list for the page's "Try it" simulator."""

    def __init__(self, session_id: str, jid: str, simulate: bool = False):
        self.session_id, self.jid, self.simulate = session_id, jid, simulate
        self.sent: List[dict] = []
        self.actions: List[str] = []

    async def text(self, body: str) -> None:
        if not body:
            return
        self.sent.append({"type": "text", "text": body})
        if self.simulate:
            return
        from backend.whatsapp_integration import _bridge_post

        res = await _bridge_post("/send", {"to": self.jid, "message": body, "sessionId": self.session_id})
        if not res.get("success"):
            raise RuntimeError(res.get("error") or "WhatsApp could not send the message")
        await _log_out(self.session_id, self.jid, body, res.get("messageId", ""))

    async def document(self, data: bytes, filename: str, caption: str, mime: str = "application/pdf") -> None:
        self.sent.append({"type": "document", "filename": filename, "text": caption})
        if self.simulate:
            return
        from backend.whatsapp_integration import _bridge_post_large

        res = await _bridge_post_large("/send-media-base64", {"to": self.jid, "sessionId": self.session_id,
                                                              "base64": base64.b64encode(data).decode(), "mimeType": mime,
                                                              "filename": filename, "caption": caption})
        if not res.get("success"):
            raise RuntimeError(res.get("error") or "WhatsApp could not send the file")
        await _log_out(self.session_id, self.jid, caption or f"[document] {filename}", res.get("messageId", ""),
                       filename=filename, media_type="document")


async def _log_out(session_id, jid, body, message_id, filename=None, media_type=None) -> None:
    """Show what ChatPilot sent in the WhatsApp Hub conversation, marked so it is never mistaken for a staff reply."""
    try:
        ts = now()
        await db["whatsapp_hub_messages"].insert_one({
            "jid": jid, "message_id": message_id, "session_id": session_id, "direction": "out", "from": session_id,
            "to": jid.split("@")[0], "is_group": False, "body": body, "media_url": None, "media_type": media_type,
            "filename": filename, "file_size": None, "timestamp": ts, "read": True, "assigned_to": None, "sent_by": "chatpilot"})
        await db["whatsapp_hub_contacts"].update_one({"jid": jid}, {"$set": {"last_message_at": ts, "latest_message": {
            "body": body, "direction": "out", "timestamp": ts, "sender_phone": None, "media_type": media_type}}}, upsert=False)
    except Exception:
        logger.warning("chatpilot: could not log the outgoing message", exc_info=True)


async def _event(chat: dict, kind: str, **extra) -> None:
    if chat.get("sim"):
        return
    try:
        await db[EVENTS].insert_one({"id": uuid.uuid4().hex, "chat_id": chat["id"], "kind": kind, "at": iso(),
                                     "phone": chat.get("phone"), "name": chat.get("name"), **extra})
    except Exception:
        logger.warning("chatpilot: could not record the event", exc_info=True)


# ── who gets an answer ─────────────────────────────────────────────────────

async def _staff_replied_recently(session_id: str, jid: str, hours: float) -> bool:
    if hours <= 0:
        return False
    rows = await db["whatsapp_hub_messages"].find(
        {"jid": jid, "session_id": session_id, "direction": "out", "sent_by": {"$exists": False}},
        {"_id": 0, "timestamp": 1}).sort("timestamp", -1).to_list(1)
    last = _parse_dt(rows[0].get("timestamp")) if rows else None
    return bool(last and now() - last < timedelta(hours=hours))


async def _is_client(phone: str) -> bool:
    return bool((await known_contact(phone) or {}).get("kind") == "client")


async def known_contact(phone: str) -> Optional[dict]:
    """Is this a known number: a client (its phone or a contact person's) or a team member? Returns what is on file."""
    p = phone10(phone)
    if not p:
        return None
    rx = {"$regex": r"\D*".join(p) + r"\D*$"}         # numbers are saved with spaces and dashes: "+91 98250 12345"
    q = {"$or": [{"phone": rx}, {"mobile": rx}, {"contact_persons.phone": rx}, {"whatsapp": rx}]}
    c = await db.clients.find_one(q, {"_id": 0, "id": 1, "company_name": 1, "email": 1, "phone": 1, "contact_persons": 1})
    if c:
        person = next((cp for cp in c.get("contact_persons") or [] if phone10((cp or {}).get("phone")) == p), None) or {}
        return {"kind": "client", "client_id": c.get("id"), "company": c.get("company_name"),
                "name": real_name(person.get("name")) or real_name(c.get("company_name")) or None,
                "email": person.get("email") or c.get("email") or None}
    try:
        from backend.whatsapp_hub import _db as hub_db, _lookup_crm_name

        name = await _lookup_crm_name(hub_db(), phone)
    except Exception:
        name = None
    if name:
        return {"kind": "team", "name": real_name(str(name).split(" (")[0]) or None, "email": None}
    return None


# ── leads and quotations ──────────────────────────────────────────────────

async def _creator_id(s: dict) -> Optional[str]:
    if s.get("updated_by"):
        return s["updated_by"]
    admin = await db.users.find_one({"role": {"$in": ["admin", "Admin"]}}, {"_id": 0, "id": 1})
    return (admin or {}).get("id")


async def _find_lead(chat: dict):
    if chat.get("lead_id"):
        from bson import ObjectId

        if ObjectId.is_valid(chat["lead_id"]):
            doc = await db.leads.find_one({"_id": ObjectId(chat["lead_id"])})
            if doc:
                return doc
    p = phone10(chat.get("phone"))
    if p:
        return await db.leads.find_one({"phone": {"$regex": r"\D*".join(p) + r"\D*$"}})
    return None


def _alt_mobile(chat: dict) -> str:
    """The mobile number the person gave, when it is not the WhatsApp number they wrote from."""
    m = chat.get("mobile") or ""
    return m if m and phone10(m) != phone10(chat.get("phone")) else ""


async def save_lead(chat: dict, s: dict, out: Outbox, note: str = "", **flags) -> Optional[str]:
    """Create the person's lead in LeadSense, or update the one already there for this phone number."""
    if not s.get("create_leads") or chat.get("known"):
        return chat.get("lead_id")      # known numbers are clients or the team: no lead
    service = chat.get("service")
    name = chat.get("name") or ""
    if chat.get("sim"):
        out.actions.append(("Would update the lead" if chat.get("lead_id") else "Would add a new lead to LeadSense")
                           + (f" for {name}" if name else "") + (f" ({service})" if service else ""))
        chat["lead_id"] = chat.get("lead_id") or "simulated"
        return chat["lead_id"]
    stamp = f"[{datetime.now().strftime('%d %b %Y %H:%M')}] ChatPilot: {note}" if note else ""
    existing = await _find_lead(chat)
    if existing:
        upd: Dict[str, Any] = {"updated_at": now(), **flags}
        if name and not existing.get("contact_name"):
            upd["contact_name"] = name
        if chat.get("email") and not existing.get("email"):
            upd["email"] = chat["email"]
        if _alt_mobile(chat) and existing.get("alternate_phone") != _alt_mobile(chat):
            upd["alternate_phone"] = _alt_mobile(chat)
            stamp = (stamp + "\n" if stamp else "") + f"Mobile to call: +{_alt_mobile(chat)}"
        push = {}
        if service:
            push["services"] = service
        ops: Dict[str, Any] = {"$set": upd}
        if push:
            ops["$addToSet"] = push
        if stamp:
            upd["notes"] = ((existing.get("notes") or "") + "\n" + stamp).strip()[-6000:]
        await db.leads.update_one({"_id": existing["_id"]}, ops)
        chat["lead_id"] = str(existing["_id"])
        return chat["lead_id"]
    creator = await _creator_id(s)
    if not creator:
        logger.warning("chatpilot: no admin user to own the lead")
        return None
    t = now()
    doc = {
        "company_name": name or f"WhatsApp enquiry {chat.get('phone') or ''}".strip(), "contact_name": name or None,
        "email": chat.get("email"), "phone": chat.get("phone") or None, "services": [service] if service else [],
        "status": "new", "source": "whatsapp_chatpilot", "notes": stamp or None, "assigned_to": None,
        "created_by": creator, "created_at": t, "updated_at": t, "checklist_sent": False, "documents_received": False,
        "whatsapp_sender_phone": chat.get("phone"), "whatsapp_sender_name": name or None,
        "whatsapp_original_message": (chat.get("first_message") or "")[:1000] or None, **flags,
    }
    if _alt_mobile(chat):
        doc["alternate_phone"] = _alt_mobile(chat)
        doc["notes"] = ((doc["notes"] or "") + f"\nMobile to call: +{_alt_mobile(chat)}").strip()
    res = await db.leads.insert_one(doc)
    chat["lead_id"] = str(res.inserted_id)
    await _event(chat, "lead_created", lead_id=chat["lead_id"])
    await _notify(s, "New lead from WhatsApp", f"{name or chat.get('phone')} wrote on WhatsApp"
                  + (f" about {service}" if service else "") + ". Added to LeadSense by ChatPilot.")
    return chat["lead_id"]


async def _notify(s: dict, title: str, message: str) -> None:
    if not s.get("notify_team"):
        return
    try:
        from backend.notifications import create_notification
        from backend.tenant_runtime import authenticated_company_id

        q: Dict[str, Any] = {"role": {"$in": ["admin", "Admin"]}}
        co = authenticated_company_id()
        if co:
            q["company_id"] = co
        ids = [u["id"] for u in await db.users.find(q, {"_id": 0, "id": 1}).to_list(20) if u.get("id")]
        for uid in ids:
            await create_notification(uid, title, message, type="lead")
    except Exception:
        logger.warning("chatpilot: could not notify the team", exc_info=True)


async def make_quotation(chat: dict, s: dict, sv: dict, out: Outbox) -> str:
    """Create the quotation in Quotations and send it (or keep it as a draft). Returns the message key used."""
    company_id = s.get("quotation_company_id")
    company = await db.companies.find_one({"id": company_id}, {"_id": 0}) if company_id else None
    if not sv.get("price") or not company:
        await save_lead(chat, s, out, note=f"Asked for a quotation for {sv['name']} (to be sent by the team).")
        return "quote_no_price"
    from backend import quotations as qm

    gst = 18.0 if await qm._company_has_gst(company_id) else 0.0
    item = qm.QuotationItem(description=sv["name"], quantity=1, unit="service", unit_price=float(sv["price"]))
    item.amount = qm._compute_item_amount(item)
    subtotal, gst_amount, total = qm._compute_totals([item], gst)
    review = s.get("quote_mode") == "review"
    chat["quote_total"] = money(total)
    if chat.get("sim"):
        out.actions.append(f"Would create a quotation for {sv['name']}: {money(total)}"
                           + (" and keep it as a draft for the team" if review else " and send the PDF here"))
        await save_lead(chat, s, out)
        if not review:
            out.sent.append({"type": "document", "filename": f"Quotation_{sv['name']}.pdf", "text": "(quotation PDF)"})
        return "quote_review" if review else "quote_sent"
    lead_id = await save_lead(chat, s, out, note=f"Asked for a quotation for {sv['name']}.")
    t = iso()
    q = {
        "id": str(uuid.uuid4()), "quotation_no": await qm._next_qtn_number(company_id=company_id), "date": date.today().isoformat(),
        "company_id": company_id, "lead_id": lead_id, "client_id": (chat.get("known") or {}).get("client_id"), "client_name": chat.get("name") or chat.get("phone") or "Client",
        "client_address": "", "client_email": chat.get("email") or "", "client_phone": chat.get("mobile") or chat.get("phone") or "", "service": sv["name"],
        "subject": f"Quotation for {sv['name']}", "scope_of_work": [], "items": [item.model_dump()], "gst_rate": gst,
        "payment_terms": "", "timeline": "", "validity_days": 30, "advance_terms": "", "extra_terms": [], "notes": "",
        "extra_checklist_items": [], "attach_checklist": True, "status": "draft" if review else "sent",
        "invoice_template": "", "invoice_theme": "", "invoice_custom_color": "", "invoice_id": None, "invoice_no": None, "converted_at": None,
        "subtotal": subtotal, "gst_amount": gst_amount, "total": total, "created_by": await _creator_id(s), "created_at": t, "updated_at": t,
        "source": "chatpilot",
    }
    await db.quotations.insert_one(dict(q))
    chat["quotation_id"], chat["quotation_no"] = q["id"], q["quotation_no"]
    if lead_id:
        from bson import ObjectId

        if ObjectId.is_valid(lead_id):
            await db.leads.update_one({"_id": ObjectId(lead_id)}, {"$set": {"quotation_amount": total}})
        await qm._update_lead_status_for_quotation(lead_id, "proposal")
    await _event(chat, "quotation_created", quotation_id=q["id"], quotation_no=q["quotation_no"], total=total, sent=not review)
    if review:
        await _notify(s, "Quotation to check", f"ChatPilot drafted quotation {q['quotation_no']} for {q['client_name']} ({sv['name']}). "
                      "Check it in Quotations and send it.")
        return "quote_review"
    pdf = await asyncio.to_thread(lambda: qm._build_quotation_pdf(q, company).getvalue())
    safe_no = re.sub(r"[^A-Za-z0-9_-]+", "-", q["quotation_no"])
    await out.document(pdf, f"Quotation_{safe_no}.pdf", _say(s, chat, "quote_caption", quotation_no=q["quotation_no"]))
    return "quote_sent"


# ── the conversation ──────────────────────────────────────────────────────

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+'-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")


def parse_detail(key: str, raw: str, chat: dict) -> str:
    """The value of a name / mobile / e-mail answer, or "" when the answer is not one."""
    t = norm(raw)
    if key == "name":
        return real_name(re.sub(r"(?i)^(my name is|i am|i'm|this is|mera naam|naam|name)\s*[:\-]?\s+", "", raw).strip(" .,!"))
    if key == "email":
        m = EMAIL_RE.search(raw)
        return m.group(0).lower() if m else ""
    if key == "mobile":
        if t in YES_WORDS and chat.get("phone"):
            return chat["phone"]
        digits = "".join(ch for ch in raw if ch.isdigit())
        if digits.startswith("00"):
            digits = digits[2:]
        if len(digits) == 11 and digits.startswith("0"):
            digits = digits[1:]
        if len(digits) == 10 and digits[0] in "6789":
            return "91" + digits
        if 11 <= len(digits) <= 13:
            return digits
        return ""
    return ""


def _say(s: dict, chat: dict, key: str, **extra) -> str:
    name = chat.get("name") or ""
    first = name.split(" ")[0] if name else ""
    return fill(s["messages"].get(key) or DEFAULT_MESSAGES[key], firm_name=s.get("firm_name") or "our office",
                name=first or "there", name_part=(" " + first) if first else "", menu=menu_text(s),
                menu_items=menu_items_text(s),
                services_list=services_text(s), service=chat.get("service") or "", total=chat.get("quote_total") or "",
                validity_days=30, **extra)


def next_detail(chat: dict, s: dict, purpose: str) -> Optional[dict]:
    """The next detail (name / mobile / e-mail, in the firm's order) still to ask for this purpose, if any."""
    if chat.get("known") or (chat.get("direct") and purpose == "checklist"):
        return None                     # a known number, or a shortcut: no questions about who they are
    if s["details_when"] == "needed" and purpose not in ("quote", "requirement"):
        return None
    for d in s["details"]:
        if d["enabled"] and not chat.get(d["key"]) and d["key"] not in (chat.get("skipped") or []):
            return d
    return None


async def _ask_detail(chat: dict, s: dict, out: Outbox, d: dict, purpose: str, key: Optional[str] = None) -> None:
    chat["step"], chat["purpose"], chat["asking"] = "ask_detail", purpose, d["key"]
    hint = "" if d.get("required") else s["messages"].get("skip_hint", DEFAULT_MESSAGES["skip_hint"])
    await out.text(_say(s, chat, key or f"ask_{d['key']}", skip_hint=hint))


async def _ask_for(chat: dict, s: dict, out: Outbox, purpose: str) -> None:
    """Move the flow on to what it still needs for `purpose` (menu | checklist | quote | requirement | team), or finish it."""
    if s["details_when"] == "start":         # the firm's details first, in its order, then whatever was asked for
        d = next_detail(chat, s, purpose)
        if d:
            await _ask_detail(chat, s, out, d, purpose)
            return
    chat["asking"] = None
    if purpose == "menu":
        chat["step"], chat["purpose"] = "idle", None
        await out.text(_say(s, chat, "details_done"))
        return
    if purpose == "team":
        await _handoff(chat, s, out, "Asked to talk to the team.")
        return
    svc = next((x for x in enabled_services(s) if x["name"] == chat.get("service")), None)
    if purpose in ("checklist", "quote") and not svc:
        chat["step"], chat["purpose"] = "pick_service", purpose
        await out.text(_say(s, chat, "pick_service"))
        return
    if purpose == "checklist":
        await out.text(checklist_text(s, chat, svc, footer=not chat.get("known")))
        chat["step"], chat["purpose"], chat["direct"] = "idle", None, False
        chat["checklists"] = sorted(set((chat.get("checklists") or []) + [svc["name"]]))
        await _event(chat, "checklist_sent", service=svc["name"])
        await save_lead(chat, s, out, note=f"Documents checklist for {svc['name']} sent.", checklist_sent=True)
        return
    if purpose == "requirement" and not chat.get("requirement"):
        chat["step"], chat["purpose"] = "ask_requirement", purpose
        await out.text(_say(s, chat, "ask_requirement"))
        return
    d = next_detail(chat, s, purpose)
    if d:
        await _ask_detail(chat, s, out, d, purpose)
        return
    if purpose == "quote":
        key = await make_quotation(chat, s, svc, out)
        await out.text(_say(s, chat, key))
        chat["step"], chat["purpose"], chat["direct"] = "idle", None, False
        return
    if purpose == "requirement":
        await save_lead(chat, s, out, note=f"Requirement: {chat.get('requirement')}")
        await _event(chat, "requirement", text=(chat.get("requirement") or "")[:500])
        await out.text(_say(s, chat, "requirement_thanks"))
        chat["step"], chat["purpose"], chat["requirement"] = "idle", None, None
        return


async def _handoff(chat: dict, s: dict, out: Outbox, why: str) -> None:
    chat["step"], chat["purpose"] = "handoff", None
    chat["handoff_at"] = iso()
    await save_lead(chat, s, out, note=why)
    await _event(chat, "handoff", reason=why)
    if not chat.get("sim"):
        await _notify(s, "WhatsApp chat needs a reply", f"{chat.get('name') or chat.get('phone')}: {why} Reply from WhatsApp Hub.")
    await out.text(_say(s, chat, "handoff"))


async def converse(chat: dict, s: dict, text: str, out: Outbox) -> None:
    """One incoming message -> the replies. `chat` is changed in place (the caller saves it)."""
    raw = " ".join(str(text or "").split())
    t = norm(raw)
    if not t:
        return
    chat.setdefault("first_message", raw[:1000])

    sc = find_shortcut(raw, s)
    if sc is not None:                  # a shortcut: the checklist straight away, whoever wrote it
        chat["misses"], chat["direct"] = 0, True
        if sc:
            chat["service"] = sc["name"]
        else:
            chat["service"] = None
        await _event(chat, "shortcut", shortcut=raw.split(" ")[0][:30])
        await _ask_for(chat, s, out, "checklist")
        return

    if t in STOP_WORDS:
        if chat.get("known") and not chat.get("replies"):
            return                      # ChatPilot never wrote to this known number: nothing to stop
        chat["stopped"], chat["step"] = True, "stopped"
        await _event(chat, "stopped")
        await out.text(_say(s, chat, "stopped"))
        return

    step = chat.get("step") or "new"
    if step in ("ask_name", "ask_email"):          # chats saved before the details sequence existed
        chat["asking"], step = step[4:], "ask_detail"
        chat["step"] = step
    last = _parse_dt(chat.get("last_in_at"))
    if step not in ("new", "handoff") and last and now() - last > timedelta(hours=s["restart_hours"]):
        step = chat["step"] = "new"
    if step == "handoff":
        if t in ("menu", "start"):
            step = chat["step"] = "idle"
        else:
            return                      # the team has it; stay quiet

    # Free-text answers first: a name, a mobile number, an e-mail or a requirement is taken as typed.
    if step == "ask_detail" and chat.get("asking") in DETAIL_KEYS:
        key = chat["asking"]
        d = next((x for x in s["details"] if x["key"] == key), {"key": key, "required": False})
        value = parse_detail(key, raw, chat)
        if value:
            chat[key] = value
        elif t in SKIP_WORDS and not d.get("required"):
            chat["skipped"] = sorted(set((chat.get("skipped") or []) + [key]))
        else:
            await _ask_detail(chat, s, out, d, chat.get("purpose") or "menu", key=f"invalid_{key}")
            return
        await _ask_for(chat, s, out, chat.get("purpose") or "menu")
        return
    if step == "ask_requirement" and t not in ("menu", "start"):
        chat["requirement"] = raw[:1500]
        sv = find_service(raw, s)
        if sv and not chat.get("service"):
            chat["service"] = sv["name"]
        await _ask_for(chat, s, out, "requirement")
        return
    if step == "pick_service":
        n = pick_number(raw, len(enabled_services(s)))
        sv = enabled_services(s)[n - 1] if n else find_service(raw, s)
        if sv:
            chat["service"] = sv["name"]
            await _ask_for(chat, s, out, chat.get("purpose") or "checklist")
            return

    # A brand-new chat (or one coming back after a long gap) is greeted first, unless it already says what it wants.
    sv = find_service(raw, s)
    wants_quote, wants_list, wants_team = hit(raw, QUOTE_WORDS), hit(raw, CHECKLIST_WORDS), hit(raw, TEAM_WORDS)
    if chat.get("known"):
        # A known number (client or team): no greeting, menu or "didn't understand". Only a request for documents or a
        # quotation is answered; everything else is left for the team.
        if not (wants_quote or wants_list):
            if step == "new":
                chat["step"] = "idle"
            return
        if sv:
            chat["service"] = sv["name"]
        chat["misses"] = 0
        await _event(chat, "known_request", request="quote" if wants_quote else "checklist")
        await _ask_for(chat, s, out, "quote" if wants_quote else "checklist")
        return
    if step == "new" and s["details_when"] == "start" and next_detail(chat, s, "menu"):
        # A new chat: welcome, then the firm's details in order, then what the person asked for (or the menu).
        if sv:
            chat["service"] = sv["name"]
        if wants_team and not (wants_quote or wants_list):
            purpose = "team"
        elif wants_quote or wants_list:
            purpose = "quote" if wants_quote else "checklist"
        elif sv:
            purpose = "checklist"
        elif len(t.split()) >= 6 and not find_faq(raw, s):
            purpose, chat["requirement"] = "requirement", raw[:1500]
        else:
            purpose = "menu"
        chat["welcomed"], chat["misses"] = True, 0
        await _event(chat, "chat_started")
        await out.text(_say(s, chat, "welcome_details"))
        await _ask_for(chat, s, out, purpose)
        return
    if step in ("idle", "menu", "pick_service"):
        n = pick_number(raw, len(MENU_ITEMS))
        if n:
            choice = MENU_ITEMS[n - 1][0]
            chat["misses"] = 0
            if choice == "team":
                await _ask_for(chat, s, out, "team")
            else:
                if choice == "requirement":
                    chat["requirement"] = None
                else:
                    chat["service"] = None      # picked from the menu: ask which service, don't reuse an old one
                await _ask_for(chat, s, out, choice)
            return
    if sv:
        chat["service"] = sv["name"]
    if wants_team and not (wants_quote or wants_list):
        chat["misses"] = 0
        if next_detail(chat, s, "team"):
            await _ask_for(chat, s, out, "team")
        else:
            await _handoff(chat, s, out, f"Asked to talk to the team: \"{raw[:200]}\"")
        return
    if wants_quote or wants_list:
        chat["misses"] = 0
        if step == "new":
            chat["greeted"] = True
        await _ask_for(chat, s, out, "quote" if wants_quote else "checklist")
        return
    faq = find_faq(raw, s)
    if faq:
        chat["misses"] = 0
        await _event(chat, "faq", question=faq.get("question"))
        await out.text(fill(faq["answer"], firm_name=s.get("firm_name") or "our office"))
        if step == "new":
            chat["step"] = "idle"
        return
    if step == "new" or t in GREET_WORDS or t.split(" ")[0] in GREET_WORDS and len(t.split()) <= 3:
        chat["step"], chat["purpose"], chat["misses"] = "idle", None, 0
        chat["greeted"] = True
        await out.text(_say(s, chat, "welcome") if step == "new" or not chat.get("welcomed") else menu_text(s))
        chat["welcomed"] = True
        if step == "new":
            await _event(chat, "chat_started")
        return
    if sv:          # named a service without saying what for: offer its checklist
        await _ask_for(chat, s, out, "checklist")
        return
    if len(t.split()) >= 6:     # a longer message is most likely a requirement in their own words
        chat["requirement"] = raw[:1500]
        await _ask_for(chat, s, out, "requirement")
        return
    if step == "pick_service":       # still waiting for a service: show the list again
        await out.text(_say(s, chat, "pick_service"))
        return
    chat["misses"] = int(chat.get("misses") or 0) + 1
    if chat["misses"] >= 3:
        await _handoff(chat, s, out, f"ChatPilot could not understand: \"{raw[:200]}\"")
        return
    await out.text(_say(s, chat, "not_understood"))


# ── receiving a message ───────────────────────────────────────────────────

def schedule_message(**kw) -> None:
    """Called by the WhatsApp webhook for a one-to-one chat. Background only; can never break the webhook."""
    asyncio.create_task(_safe_handle(**kw))


async def _safe_handle(**kw) -> None:
    try:
        await handle_message(**kw)
    except Exception:
        logger.exception("chatpilot: could not handle a message")


async def handle_message(*, session_id: str, jid: str, message_id: str, text: str, sender_phone: Optional[str] = None,
                         sender_name: Optional[str] = None) -> Optional[dict]:
    if not jid or jid.endswith("@g.us") or jid.endswith("@broadcast") or jid.endswith("@newsletter") or not str(text or "").strip():
        return None
    s = await load_settings()
    if not s["enabled"] or session_id not in s["session_ids"]:
        return None
    phone = jid.split("@")[0] if jid.endswith("@s.whatsapp.net") else (sender_phone or "")
    phone = "".join(ch for ch in str(phone) if ch.isdigit())
    if phone10(phone) and phone10(phone) in s["blocked_numbers"]:
        return None
    chat_id = f"{session_id}|{jid}"
    chat = await db[CHATS].find_one({"id": chat_id}, {"_id": 0})
    if chat and message_id and message_id in (chat.get("seen_ids") or []):
        return None
    if chat and (chat.get("stopped") or chat.get("paused")):
        return None
    shortcut = find_shortcut(text, s) is not None
    if not shortcut and await _staff_replied_recently(session_id, jid, s["human_pause_hours"]):
        return None
    known = await known_contact(phone) if s["answer"] != "everyone" else None
    if known and s["answer"] == "new_only" and not shortcut:
        return None
    if not chat:
        chat = {"id": chat_id, "session_id": session_id, "jid": jid, "phone": phone, "step": "new", "created_at": iso()}
    chat["known"] = known if s["answer"] == "known_on_request" else None
    if known:
        chat.setdefault("name", None)
        chat["name"] = chat.get("name") or known.get("name")
        chat["email"] = chat.get("email") or known.get("email")
    chat["wa_name"] = real_name(sender_name, phone) or chat.get("wa_name")
    if s["use_whatsapp_name"] and not chat.get("name") and chat.get("wa_name"):
        chat["name"] = chat["wa_name"]
    hour_ago = now() - timedelta(hours=1)
    recent = [x for x in chat.get("sent_times") or [] if (_parse_dt(x) or hour_ago) > hour_ago]
    if len(recent) >= MAX_PER_HOUR:
        return None
    out = Outbox(session_id, jid)
    try:
        await converse(chat, s, text, out)
    finally:
        chat["last_in_at"] = iso()
        chat["last_text"] = str(text)[:300]
        chat["updated_at"] = iso()
        chat["seen_ids"] = ([*(chat.get("seen_ids") or []), message_id] if message_id else chat.get("seen_ids") or [])[-30:]
        chat["sent_times"] = (recent + [iso() for _ in out.sent])[-MAX_PER_HOUR * 2:]
        chat["replies"] = int(chat.get("replies") or 0) + len(out.sent)
        await db[CHATS].update_one({"id": chat_id}, {"$set": chat}, upsert=True)
    return {"chat": chat, "sent": out.sent}


# ── the page's API ─────────────────────────────────────────────────────────

def _role(user) -> str:
    r = getattr(user, "role", "")
    return str(getattr(r, "value", r) or "").strip().lower()


def _can_view(user) -> bool:
    from backend.engagex.common import has_page

    return has_page(user, PAGE_FLAG)


def _can_manage(user) -> bool:
    from backend.platform_owner import is_platform_owner

    return is_platform_owner(user) or _role(user) == "admin"


def _need_view(user) -> None:
    if not _can_view(user):
        raise HTTPException(403, "You do not have access to ChatPilot.")


def _need_manage(user) -> None:
    _need_view(user)
    if not _can_manage(user):
        raise HTTPException(403, "Only an Admin can change ChatPilot.")


async def _firm_name_default(user) -> str:
    try:
        from backend.engagex.common import company_profile, workspace_company_id

        prof = await company_profile(workspace_company_id(user))
        return str((prof or {}).get("name") or (prof or {}).get("company_name") or "").strip()
    except Exception:
        return ""


class SettingsBody(BaseModel):
    settings: Dict[str, Any]


class SimBody(BaseModel):
    text: str = Field("", max_length=2000)
    reset: bool = False
    settings: Optional[Dict[str, Any]] = None
    name: Optional[str] = Field(None, max_length=60)
    known: bool = False                 # test as a known number (an existing client)


@router.get("/settings")
async def get_settings(current_user: User = Depends(get_current_user)):
    _need_view(current_user)
    s = await load_settings()
    if not s["firm_name"]:
        s["firm_name"] = await _firm_name_default(current_user)
    return {"settings": s, "defaults": {"messages": DEFAULT_MESSAGES, "services": default_services()},
            "menu": [label for _, label in MENU_ITEMS], "can_manage": _can_manage(current_user)}


@router.put("/settings")
async def put_settings(body: SettingsBody, current_user: User = Depends(get_current_user)):
    _need_manage(current_user)
    s = clean_settings(body.settings)
    if s["enabled"] and not s["session_ids"]:
        raise HTTPException(400, "Choose at least one WhatsApp number for ChatPilot to answer on.")
    if s["session_ids"]:
        from backend.whatsapp_integration import resolve_sendable_session

        for sid in s["session_ids"]:
            await resolve_sendable_session(current_user, sid)      # 403 when the number is not this firm's
    if s["quotation_company_id"] and not await db.companies.find_one({"id": s["quotation_company_id"]}, {"_id": 0, "id": 1}):
        raise HTTPException(400, "The company chosen for quotations was not found. Pick it again.")
    await db[SETTINGS].update_one({"_key": "main"}, {"$set": {**s, "_key": "main", "updated_by": current_user.id, "updated_at": iso()}},
                                  upsert=True)
    return {"settings": s}


@router.get("/chats")
async def list_chats(status: str = Query("all"), limit: int = Query(100, ge=1, le=300), current_user: User = Depends(get_current_user)):
    _need_view(current_user)
    q: Dict[str, Any] = {"sim": {"$ne": True}}
    if status == "handoff":
        q["step"] = "handoff"
    elif status == "paused":
        q["$or"] = [{"paused": True}, {"stopped": True}]
    rows = await db[CHATS].find(q, {"_id": 0, "seen_ids": 0, "sent_times": 0}).sort("updated_at", -1).to_list(limit)
    return {"chats": rows}


@router.get("/stats")
async def stats(days: int = Query(30, ge=1, le=365), current_user: User = Depends(get_current_user)):
    _need_view(current_user)
    since = iso(now() - timedelta(days=days))
    out = {}
    for kind in ("chat_started", "lead_created", "checklist_sent", "quotation_created", "handoff", "requirement", "faq"):
        out[kind] = await db[EVENTS].count_documents({"kind": kind, "at": {"$gte": since}})
    out["waiting"] = await db[CHATS].count_documents({"step": "handoff", "sim": {"$ne": True}})
    return {"days": days, "counts": out}


async def expand_shortcut(text: str) -> Optional[str]:
    """For WhatsApp Hub: a reply that is only a shortcut ("#gst") becomes that service's checklist message."""
    t = str(text or "").strip()
    if not t.startswith("#") or " " in t:
        return None
    s = await load_settings()
    svc = find_shortcut(t, s)
    return checklist_text(s, {}, svc, footer=False) if svc else None


class SendChecklistBody(BaseModel):
    session_id: str = Field(..., max_length=80)
    to: str = Field(..., max_length=40)
    service: str = Field(..., max_length=100)
    note: Optional[str] = Field(None, max_length=500)


@router.post("/send-checklist")
async def send_checklist(body: SendChecklistBody, current_user: User = Depends(get_current_user)):
    """Staff shortcut: send a service's documents checklist to any number, straight away."""
    _need_view(current_user)
    from backend.whatsapp_integration import resolve_sendable_session

    s = await load_settings()
    svc = next((x for x in s["services"] if x["name"] == body.service), None)
    if not svc:
        raise HTTPException(400, "Choose a service from the list.")
    digits = "".join(ch for ch in body.to if ch.isdigit())
    if digits.startswith("0") and len(digits) == 11:
        digits = digits[1:]
    if len(digits) == 10:
        digits = "91" + digits
    if not 11 <= len(digits) <= 13:
        raise HTTPException(400, "Type the mobile number with 10 digits, e.g. 98250 12345.")
    session_id = await resolve_sendable_session(current_user, body.session_id)
    if not session_id:
        raise HTTPException(503, "That WhatsApp number is not connected.")
    jid = f"{digits}@s.whatsapp.net"
    text = checklist_text(s, {}, svc, footer=False)
    if (body.note or "").strip():
        text = body.note.strip() + "\n\n" + text
    out = Outbox(session_id, jid)
    try:
        await out.text(text)
    except RuntimeError as exc:
        raise HTTPException(502, str(exc))
    await db[EVENTS].insert_one({"id": uuid.uuid4().hex, "chat_id": f"{session_id}|{jid}", "kind": "checklist_sent", "at": iso(),
                                 "phone": digits, "service": svc["name"], "by": current_user.id})
    return {"ok": True, "to": digits, "service": svc["name"]}


class ChatEdit(BaseModel):
    name: Optional[str] = Field(None, max_length=60)
    mobile: Optional[str] = Field(None, max_length=20)
    email: Optional[str] = Field(None, max_length=120)
    service: Optional[str] = Field(None, max_length=100)
    note: Optional[str] = Field(None, max_length=2000)


@router.patch("/chats/{chat_id:path}")
async def edit_chat(chat_id: str, body: ChatEdit, current_user: User = Depends(get_current_user)):
    """Correct what ChatPilot saved for a chat. The lead in LeadSense, and a quotation still in draft, follow."""
    _need_view(current_user)
    chat = await db[CHATS].find_one({"id": chat_id, "sim": {"$ne": True}}, {"_id": 0})
    if not chat:
        raise HTTPException(404, "Chat not found")
    upd: Dict[str, Any] = {}
    fields = body.model_dump(exclude_unset=True)
    if "name" in fields:
        name = real_name(fields["name"]) if (fields["name"] or "").strip() else ""
        if (fields["name"] or "").strip() and not name:
            raise HTTPException(400, "Please type a real name.")
        upd["name"] = name or None
    if "mobile" in fields:
        mob = parse_detail("mobile", fields["mobile"] or "", chat) if (fields["mobile"] or "").strip() else ""
        if (fields["mobile"] or "").strip() and not mob:
            raise HTTPException(400, "That mobile number does not look right.")
        upd["mobile"] = mob or None
    if "email" in fields:
        em = parse_detail("email", fields["email"] or "", chat) if (fields["email"] or "").strip() else ""
        if (fields["email"] or "").strip() and not em:
            raise HTTPException(400, "That e-mail address does not look right.")
        upd["email"] = em or None
    if "service" in fields:
        upd["service"] = " ".join((fields["service"] or "").split())[:100] or None
    if "note" in fields:
        upd["note"] = (fields["note"] or "").strip()[:2000] or None
    upd.update({"edited_at": iso(), "edited_by": getattr(current_user, "full_name", None) or current_user.id, "updated_at": iso()})
    await db[CHATS].update_one({"id": chat_id}, {"$set": upd})
    chat.update(upd)

    lead_updated = False
    if chat.get("lead_id"):
        lead = await _find_lead(chat)
        if lead:
            lset: Dict[str, Any] = {"updated_at": now()}
            if "name" in upd and upd["name"]:
                lset["contact_name"] = upd["name"]
                if not lead.get("company_name") or str(lead.get("company_name")).startswith("WhatsApp enquiry"):
                    lset["company_name"] = upd["name"]
            if "email" in upd:
                lset["email"] = upd["email"]
            if "mobile" in upd:
                lset["alternate_phone"] = _alt_mobile(chat) or None
            if upd.get("note"):
                lset["notes"] = ((lead.get("notes") or "") + f"\n[{datetime.now().strftime('%d %b %Y %H:%M')}] Note: {upd['note']}").strip()[-6000:]
            ops: Dict[str, Any] = {"$set": lset}
            if upd.get("service"):
                ops["$addToSet"] = {"services": upd["service"]}
            await db.leads.update_one({"_id": lead["_id"]}, ops)
            lead_updated = True
    if chat.get("quotation_id"):
        qset = {k: v for k, v in (("client_name", upd.get("name")), ("client_email", upd.get("email")),
                                  ("client_phone", upd.get("mobile"))) if k and v}
        if qset:
            await db.quotations.update_one({"id": chat["quotation_id"], "status": "draft"}, {"$set": {**qset, "updated_at": iso()}})
    out = await db[CHATS].find_one({"id": chat_id}, {"_id": 0, "seen_ids": 0, "sent_times": 0})
    return {"chat": out, "lead_updated": lead_updated}


@router.get("/chats/{chat_id:path}/messages")
async def chat_messages(chat_id: str, current_user: User = Depends(get_current_user)):
    """The conversation as WhatsApp Hub has it: what the person wrote and what ChatPilot or the team replied."""
    _need_view(current_user)
    chat = await db[CHATS].find_one({"id": chat_id, "sim": {"$ne": True}}, {"_id": 0, "jid": 1, "session_id": 1})
    if not chat:
        raise HTTPException(404, "Chat not found")
    rows = await db["whatsapp_hub_messages"].find(
        {"jid": chat["jid"], "session_id": chat["session_id"]},
        {"_id": 0, "direction": 1, "body": 1, "timestamp": 1, "sent_by": 1, "filename": 1, "media_type": 1},
    ).sort("timestamp", -1).to_list(150)
    items = []
    for r in reversed(rows):
        ts = r.get("timestamp")
        items.append({"direction": r.get("direction"), "body": r.get("body"), "filename": r.get("filename"),
                      "by": "person" if r.get("direction") == "in" else (r.get("sent_by") or "team"),
                      "at": ts.isoformat() if hasattr(ts, "isoformat") else ts})
    return {"messages": items}


@router.post("/chats/{chat_id:path}/pause")
async def pause_chat(chat_id: str, current_user: User = Depends(get_current_user)):
    _need_view(current_user)
    r = await db[CHATS].update_one({"id": chat_id}, {"$set": {"paused": True, "updated_at": iso()}})
    if not r.matched_count:
        raise HTTPException(404, "Chat not found")
    return {"ok": True}


@router.post("/chats/{chat_id:path}/resume")
async def resume_chat(chat_id: str, current_user: User = Depends(get_current_user)):
    _need_view(current_user)
    r = await db[CHATS].update_one({"id": chat_id}, {"$set": {"paused": False, "stopped": False, "step": "idle", "misses": 0,
                                                               "updated_at": iso()}})
    if not r.matched_count:
        raise HTTPException(404, "Chat not found")
    return {"ok": True}


@router.post("/simulate")
async def simulate(body: SimBody, current_user: User = Depends(get_current_user)):
    """The page's "Try it": runs the same flow on the (unsaved) settings. Sends nothing, creates no lead or quotation."""
    _need_view(current_user)
    s = clean_settings(body.settings) if body.settings is not None else await load_settings()
    if not s["firm_name"]:
        s["firm_name"] = await _firm_name_default(current_user)
    chat_id = f"{SIM_PREFIX}{current_user.id}"
    chat = None if body.reset else await db[CHATS].find_one({"id": chat_id}, {"_id": 0})
    if not chat:
        chat = {"id": chat_id, "sim": True, "session_id": "simulator", "jid": "simulator", "phone": "919800000000", "step": "new",
                "wa_name": real_name(body.name or "")}
        if s["use_whatsapp_name"] and chat["wa_name"]:
            chat["name"] = chat["wa_name"]
    chat["known"] = {"kind": "client", "name": "Test Client", "email": None} if body.known and s["answer"] == "known_on_request" else None
    if body.known and s["answer"] == "new_only" and body.text.strip() and find_shortcut(body.text, s) is None:
        return {"replies": [], "actions": ["No reply: this number is a known client, and ChatPilot answers only unknown numbers."],
                "step": chat.get("step"), "known": {}}
    if chat["known"]:
        chat["name"] = chat.get("name") or "Test Client"
    out = Outbox("simulator", "simulator", simulate=True)
    if body.text.strip():
        await converse(chat, s, body.text, out)
        chat["last_in_at"] = iso()
    await db[CHATS].update_one({"id": chat_id}, {"$set": chat}, upsert=True)
    return {"replies": out.sent, "actions": out.actions, "step": chat.get("step"),
            "known": {k: chat.get(k) for k in ("name", "mobile", "service", "email")}}
