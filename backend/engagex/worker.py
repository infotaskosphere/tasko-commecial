"""EngageX delivery worker.

Runs on the application's main asyncio loop (Motor is loop-bound) and delivers
queued/scheduled WhatsApp and MailMaster campaigns server-side, so a campaign
keeps going when the browser tab is closed and resumes after a restart.

Safety properties
-----------------
* Campaigns are claimed atomically with a renewable lease; an expired lease
  (crash/redeploy) makes the campaign claimable again.
* Sends are serialised per *lane* (one WhatsApp number, or one email sender
  per company) so two campaigns never double a number's send rate.
* A recipient is moved to ``sending`` before the provider call. Rows found in
  ``sending`` after a crash are marked failed ("interrupted") instead of being
  re-sent: a possible miss is preferable to a duplicate marketing message.
* Pause/cancel is honoured between messages; repeated consecutive failures or
  a disconnected WhatsApp number auto-pause the campaign with a reason.
"""
from __future__ import annotations

import asyncio
import logging
import os
import random
import socket
from datetime import timedelta
from typing import Any, Optional

from pymongo import ASCENDING, DESCENDING, ReturnDocument

from .common import (
    CAMPAIGNS,
    CONTACTS,
    LISTS,
    MEDIA,
    RECIPIENTS,
    SENDERS,
    SUPPRESSIONS,
    TEMPLATES,
    iso,
    merge_variables,
    raw_db,
    render_merge,
    tenant_context,
    tenant_db,
    utcnow,
)

from .deliverability import (
    SEND_LOG,
    STYLE_PERSONAL,
    build_personal_html,
    campaign_style,
    capacity_resume_at,
    mailbox_key,
    provider_backoff,
    record_send,
)

logger = logging.getLogger("engagex.worker")

POLL_SECONDS = 5
LEASE_SECONDS = 60
MAX_CONSECUTIVE_FAILURES = 5
WORKER_ID = f"{socket.gethostname()}:{os.getpid()}"

_state: dict[str, Any] = {"task": None, "lanes": {}, "stopping": False, "lock": None}


def _tick_lock() -> asyncio.Lock:
    if _state["lock"] is None:
        _state["lock"] = asyncio.Lock()
    return _state["lock"]


# ── Indexes ──────────────────────────────────────────────────────────────────
async def ensure_indexes() -> None:
    db = raw_db()
    specs = [
        (CAMPAIGNS, [("id", ASCENDING)], {"unique": True}),
        (CAMPAIGNS, [("company_id", ASCENDING), ("channel", ASCENDING), ("created_at", DESCENDING)], {}),
        (CAMPAIGNS, [("status", ASCENDING), ("scheduled_at", ASCENDING)], {}),
        (RECIPIENTS, [("id", ASCENDING)], {"unique": True}),
        (RECIPIENTS, [("campaign_id", ASCENDING), ("status", ASCENDING), ("seq", ASCENDING)], {}),
        (RECIPIENTS, [("company_id", ASCENDING), ("channel", ASCENDING), ("updated_at", DESCENDING)], {}),
        (RECIPIENTS, [("token", ASCENDING)], {"unique": True, "sparse": True}),
        (SENDERS, [("company_id", ASCENDING), ("id", ASCENDING)], {}),
        (LISTS, [("company_id", ASCENDING), ("id", ASCENDING)], {}),
        (CONTACTS, [("company_id", ASCENDING), ("list_id", ASCENDING), ("email", ASCENDING)], {"unique": True}),
        (TEMPLATES, [("company_id", ASCENDING), ("channel", ASCENDING)], {}),
        (SUPPRESSIONS, [("company_id", ASCENDING), ("channel", ASCENDING), ("address", ASCENDING)], {"unique": True}),
        (MEDIA, [("id", ASCENDING)], {"unique": True}),
        (MEDIA, [("public_token", ASCENDING)], {"sparse": True}),
        # Existing history collections read by the EngageX dashboard/history.
        ("whatsapp_messages", [("company_id", ASCENDING), ("sent_at", DESCENDING)], {}),
        ("whatsapp_messages", [("batch_id", ASCENDING)], {}),
        ("email_delivery_logs", [("related_user_id", ASCENDING), ("created_at", DESCENDING)], {}),
        ("email_delivery_logs", [("related_licensee_id", ASCENDING), ("created_at", DESCENDING)], {}),
        # Rolling 24-hour send counts per mailbox (see deliverability.py).
        (SEND_LOG, [("mailbox", ASCENDING), ("at", ASCENDING)], {}),
        (SEND_LOG, [("at", ASCENDING)], {"expireAfterSeconds": 2 * 24 * 3600}),
    ]
    for name, keys, options in specs:
        try:
            await db[name].create_index(keys, **options)
        except Exception as exc:  # index conflicts must never stop startup
            logger.warning("EngageX index %s %s skipped: %s", name, keys, exc)


# ── Stats ────────────────────────────────────────────────────────────────────
async def recompute_stats(campaign_id: str) -> dict:
    db = raw_db()
    pipeline = [
        {"$match": {"campaign_id": campaign_id}},
        {"$group": {
            "_id": "$status",
            "n": {"$sum": 1},
            "opened": {"$sum": {"$cond": [{"$ifNull": ["$opened_at", False]}, 1, 0]}},
            "unsubscribed": {"$sum": {"$cond": [{"$ifNull": ["$unsubscribed_at", False]}, 1, 0]}},
        }},
    ]
    stats = {"total": 0, "pending": 0, "sending": 0, "sent": 0, "failed": 0, "skipped": 0, "opened": 0, "unsubscribed": 0}
    async for row in db[RECIPIENTS].aggregate(pipeline):
        status = row["_id"] or "pending"
        stats[status] = stats.get(status, 0) + row["n"]
        stats["total"] += row["n"]
        stats["opened"] += row.get("opened", 0)
        stats["unsubscribed"] += row.get("unsubscribed", 0)
    await db[CAMPAIGNS].update_one({"id": campaign_id}, {"$set": {"stats": stats, "updated_at": iso()}})
    return stats


# ── Claiming ─────────────────────────────────────────────────────────────────
def _due_query(now_iso: str) -> dict:
    return {"$or": [
        {"status": "queued"},
        {"status": "scheduled", "scheduled_at": {"$lte": now_iso}},
        {"status": "running", "lease_until": {"$lt": now_iso}},
    ]}


def lane_key(campaign: dict) -> str:
    if campaign.get("channel") == "whatsapp":
        return f"wa:{campaign.get('settings', {}).get('session_id') or 'default'}"
    return f"mail:{campaign.get('company_id')}:{campaign.get('settings', {}).get('sender_id') or 'platform'}"


async def _claim(campaign_id: str) -> Optional[dict]:
    now = utcnow()
    doc = await raw_db()[CAMPAIGNS].find_one_and_update(
        {"id": campaign_id, **_due_query(iso(now))},
        {"$set": {
            "status": "running",
            "lease_owner": WORKER_ID,
            "lease_until": iso(now + timedelta(seconds=LEASE_SECONDS)),
            "last_error": None,
            "throttled_until": None,
            "updated_at": iso(now),
        }},
        return_document=ReturnDocument.AFTER,
    )
    if doc and isinstance(doc.get("audience"), dict):
        # The worker reads recipients from their own collection; don't keep the
        # campaign's (possibly 10,000-entry) typed-in list in memory for the run.
        doc["audience"].pop("recipients", None)
    return doc


async def _renew(campaign_id: str) -> None:
    await raw_db()[CAMPAIGNS].update_one(
        {"id": campaign_id, "lease_owner": WORKER_ID},
        {"$set": {"lease_until": iso(utcnow() + timedelta(seconds=LEASE_SECONDS))}},
    )


async def _sleep_with_lease(campaign_id: str, seconds: float) -> None:
    remaining = max(0.0, float(seconds))
    while remaining > 0 and not _state["stopping"]:
        step = min(remaining, 20.0)
        await asyncio.sleep(step)
        remaining -= step
        await _renew(campaign_id)


async def _set_campaign(campaign_id: str, **fields: Any) -> None:
    fields["updated_at"] = iso()
    await raw_db()[CAMPAIGNS].update_one({"id": campaign_id}, {"$set": fields})


async def _campaign_status(campaign_id: str) -> str:
    doc = await raw_db()[CAMPAIGNS].find_one({"id": campaign_id}, {"_id": 0, "status": 1})
    return (doc or {}).get("status") or "cancelled"


# ── Per-channel delivery ─────────────────────────────────────────────────────
class _WhatsAppChannel:
    def __init__(self, campaign: dict):
        self.campaign = campaign
        self.settings = campaign.get("settings") or {}
        self.content = campaign.get("content") or {}
        self.media: list[dict] = []

    async def open(self) -> Optional[str]:
        from backend.whatsapp_integration import _get_cached_sessions

        session_id = self.settings.get("session_id")
        try:
            sessions = await _get_cached_sessions()
        except Exception as exc:
            return f"WhatsApp bridge is unreachable: {exc}"
        connected = {s.get("sessionId") for s in sessions if s.get("status") == "connected"}
        if session_id not in connected:
            return "The selected WhatsApp number is not connected. Reconnect it and resume the campaign."
        # Campaigns created before multiple attachments carry only media_id.
        refs = self.content.get("attachments") or (
            [{"id": self.content["media_id"]}] if self.content.get("media_id") else []
        )
        ids = [r.get("id") for r in refs if r.get("id")]
        if ids:
            docs = await raw_db()[MEDIA].find(
                {"id": {"$in": ids}, "company_id": self.campaign["company_id"]}, {"_id": 0}
            ).to_list(len(ids))
            by_id = {d["id"]: d for d in docs}
            missing = [i for i in ids if i not in by_id]
            if missing:
                return "A campaign attachment is missing." if len(ids) > 1 else "The campaign attachment is missing."
            self.media = [by_id[i] for i in ids]
        return None

    @staticmethod
    def _takes_caption(media: dict) -> bool:
        # The bridge sends audio as a voice/audio note, which has no caption.
        return not str(media.get("mime_type") or "").startswith("audio/")

    async def send(self, recipient: dict) -> None:
        from backend.whatsapp_integration import _bridge_post, _bridge_post_large

        variables = merge_variables(recipient, self.campaign.get("sender_company") or "")
        text = render_merge(self.content.get("message") or "", variables)
        session_id = self.settings.get("session_id")
        gap = max(0.0, float(self.settings.get("part_gap_sec") if self.settings.get("part_gap_sec") is not None else 2))

        # One file that can carry a caption: send it as a single message, as
        # before. Otherwise the text goes first, then each file in order.
        caption_on_file = len(self.media) == 1 and self._takes_caption(self.media[0])
        parts_sent = 0
        if text.strip() and not caption_on_file:
            await _bridge_post("/send", {"to": recipient["phone"], "message": text, "sessionId": session_id})
            parts_sent += 1
        for index, media in enumerate(self.media):
            if parts_sent and gap:
                await asyncio.sleep(gap)
            # A file can take up to 90 s to upload; keep the lease (60 s) so
            # another worker does not take over the campaign mid-recipient.
            await _renew(self.campaign["id"])
            try:
                await _bridge_post_large("/send-media-base64", {
                    "to": recipient["phone"],
                    "sessionId": session_id,
                    "caption": text if caption_on_file else "",
                    "base64": media["base64"],
                    "mimeType": media["mime_type"],
                    "filename": media["filename"],
                })
            except Exception as exc:
                if parts_sent:
                    detail = getattr(exc, "detail", None) or str(exc)
                    raise RuntimeError(
                        f"Sent {parts_sent} of {len(self.media) + (0 if caption_on_file or not text.strip() else 1)} parts; "
                        f"{media['filename']} failed: {detail}"
                    ) from exc
                raise
            parts_sent += 1
        names = ", ".join(m["filename"] for m in self.media)
        recipient["_rendered"] = f"[{names}] {text}".strip() if self.media else text

    async def record(self, recipient: dict, status: str, error: Optional[str]) -> None:
        """Mirror into whatsapp_messages so the existing WhatsApp History shows it."""
        try:
            await tenant_db()["whatsapp_messages"].insert_one({
                "sent_by": self.campaign.get("created_by"),
                "company_id": self.campaign["company_id"],
                "to": recipient["phone"],
                "message": recipient.get("_rendered") or self.content.get("message"),
                "message_type": "engagex_campaign",
                "context_id": recipient.get("client_id"),
                "session_id": self.settings.get("session_id"),
                "status": status,
                "error": error,
                "batch_id": self.campaign["id"],
                "batch_name": self.campaign.get("name"),
                "engagex_campaign_id": self.campaign["id"],
                "sent_at": iso(),
            })
        except Exception as exc:
            logger.warning("EngageX could not mirror WhatsApp history for %s: %s", self.campaign["id"], exc)

    def delay(self, sent_in_run: int) -> float:
        lo = max(2.0, float(self.settings.get("min_delay_sec") or 6))
        hi = max(lo, float(self.settings.get("max_delay_sec") or 12))
        pause_every = int(self.settings.get("pause_every") or 0)
        if pause_every and sent_in_run and sent_in_run % pause_every == 0:
            return float(self.settings.get("pause_sec") or 60)
        return random.uniform(lo, hi)

    async def close(self) -> None:
        return None


class _MailChannel:
    def __init__(self, campaign: dict):
        self.campaign = campaign
        self.settings = campaign.get("settings") or {}
        self.content = campaign.get("content") or {}
        self.sender = None
        self.session = None
        self.attachments: list = []
        self.style = campaign_style(self.settings)
        self.limits = None
        self.mailbox = ""

    async def open(self) -> Optional[str]:
        from .mailer import resolve_sender

        try:
            self.sender = await resolve_sender(self.campaign["company_id"], self.settings.get("sender_id"))
            if self.settings.get("from_name"):
                self.sender.from_name = self.settings["from_name"]
        except Exception as exc:
            return f"Email sender is unavailable: {getattr(exc, 'detail', exc)}"
        try:
            from .mailer import load_attachments

            self.attachments = await load_attachments(self.campaign["company_id"], self.content.get("attachments"))
        except Exception as exc:
            return str(getattr(exc, "detail", exc))
        from .mailer import open_session

        self.session = open_session(self.sender)
        if self.sender.kind == "platform" and not self.sender.from_email:
            return "The platform email service has no From address configured in the Commercial Console."
        self.limits = self.sender.limits()
        self.mailbox = mailbox_key(self.sender.from_email)
        return None

    async def capacity_wait(self) -> Optional[tuple]:
        """(resume_at, reason) when this mailbox has used its daily allowance."""
        if not self.limits or not self.mailbox:
            return None
        resume_at = await capacity_resume_at(self.mailbox, self.limits)
        if resume_at is None:
            return None
        return resume_at, (
            f"Daily sending limit reached for {self.sender.from_email} ({self.limits.daily} emails per 24 hours, "
            f"kept below {self.limits.provider}'s limit of {self.limits.provider_daily} to protect the account). "
            "The rest will be sent automatically when the limit resets."
        )

    def backoff(self, error: str) -> Optional[tuple]:
        return provider_backoff(error) if self.sender and self.sender.kind != "platform" else None

    async def send(self, recipient: dict) -> None:
        from .mailer import banner_html, build_email_html, html_to_text, send_one

        personal = self.style == STYLE_PERSONAL
        base = (self.campaign.get("public_base_url") or "").rstrip("/")
        token = recipient.get("token") or ""
        unsubscribe_url = f"{base}/api/engagex-public/u/{token}" if base and token else ""
        tracking = not personal and self.settings.get("track_opens", True)
        pixel_url = f"{base}/api/engagex-public/o/{token}.gif" if base and token and tracking else ""
        variables = merge_variables(recipient, self.campaign.get("sender_company") or "")
        # A {{unsubscribe_url}} the user typed into the message still works.
        variables["unsubscribe_url"] = unsubscribe_url
        subject = render_merge(self.content.get("subject") or "", variables)
        body = render_merge(self.content.get("html") or "", variables, escape_html=True)
        text_body = html_to_text(body)
        if personal:
            # Letter-style message: none of the bulk-mail signals that make
            # Gmail file it under Promotions (see deliverability.py). Opens are
            # still counted when the recipient's mail app loads one of the
            # campaign's own images (banner / uploaded pictures): those URLs
            # carry this recipient's token. No extra tracking pixel is added.
            banner = dict(self.content.get("banner") or {})
            if banner.get("url"):
                banner["url"] = tag_asset_urls(banner["url"], base, token)
            body = tag_asset_urls(body, base, token)
            html_body = build_personal_html(body_html=body, banner_markup=banner_html(banner or None))
            header_unsubscribe, campaign_header = "", ""
        else:
            preview = render_merge(self.content.get("preview_text") or "", variables)
            html_body = build_email_html(
                body_html=body,
                preview_text=preview,
                footer_company=self.sender.from_name or self.campaign.get("sender_company") or "",
                footer_address=self.settings.get("footer_address") or "",
                unsubscribe_url=unsubscribe_url,
                open_pixel_url=pixel_url,
                banner=self.content.get("banner"),
            )
            if unsubscribe_url:
                text_body += f"\n\n--\nUnsubscribe: {unsubscribe_url}"
            header_unsubscribe, campaign_header = unsubscribe_url, self.campaign["id"]
        await send_one(
            sender=self.sender,
            session=self.session,
            to_email=recipient["email"],
            subject=subject,
            html_body=html_body,
            text_body=text_body,
            unsubscribe_url=header_unsubscribe,
            campaign_id=campaign_header,
            related_user_id=self.campaign.get("created_by"),
            related_licensee_id=self.campaign.get("tenant", {}).get("customer_id"),
            attachments=self.attachments,
        )
        recipient["_subject"] = subject
        if self.limits and self.mailbox:
            await record_send(self.mailbox, self.campaign["company_id"], self.campaign["id"])

    async def record(self, recipient: dict, status: str, error: Optional[str]) -> None:
        return None

    def delay(self, sent_in_run: int) -> float:
        # Batching (as in WhatsApp): a longer pause after every N emails.
        pause_every = int(self.settings.get("pause_every") or 0)
        if pause_every and sent_in_run and sent_in_run % pause_every == 0:
            return float(self.settings.get("pause_sec") or 300)
        per_minute = max(1, min(600, int(self.settings.get("per_minute") or 30)))
        if not self.limits:
            return 60.0 / per_minute
        # Personal mailboxes: never faster than the safe pace, and not at a
        # machine-regular interval (steady bursts are what get accounts flagged).
        base = 60.0 / min(per_minute, self.limits.per_minute)
        return base * random.uniform(0.8, 1.6)

    async def close(self) -> None:
        if self.session is not None:
            await self.session.close()


def tag_asset_urls(html: str, base: str, token: str) -> str:
    """Add ?r=<recipient token> to this server's hosted email-image URLs so an
    image load can be counted as an open (personal style)."""
    if not html or not base or not token:
        return html
    import re as _re

    pattern = _re.compile(_re.escape(base) + r"/api/engagex-public/a/[A-Za-z0-9_\-]+/[^\"'\s<>?]+")
    return pattern.sub(lambda m: f"{m.group(0)}?r={token}", html)


# ── Campaign runner ──────────────────────────────────────────────────────────
async def _run_campaign(campaign: dict) -> None:
    db = raw_db()
    campaign_id = campaign["id"]
    if not campaign.get("started_at"):
        await _set_campaign(campaign_id, started_at=iso())
    # Rows left in "sending" by a crashed run: never resend (duplicate risk).
    await db[RECIPIENTS].update_many(
        {"campaign_id": campaign_id, "status": "sending"},
        {"$set": {"status": "failed", "error": "Interrupted during delivery; not resent to avoid a duplicate.", "updated_at": iso()}},
    )
    channel = _WhatsAppChannel(campaign) if campaign.get("channel") == "whatsapp" else _MailChannel(campaign)
    with tenant_context(campaign.get("tenant") or {"company_id": campaign["company_id"]}):
        problem = await channel.open()
        if problem:
            await _set_campaign(campaign_id, status="paused", last_error=problem, lease_owner=None, lease_until=None)
            logger.warning("EngageX campaign %s paused: %s", campaign_id, problem)
            return
        sent_in_run = 0
        consecutive_failures = 0
        try:
            while not _state["stopping"]:
                status = await _campaign_status(campaign_id)
                if status != "running":
                    break
                wait = await _spread_wait(campaign)
                if not wait and hasattr(channel, "capacity_wait"):
                    wait = await channel.capacity_wait()
                if wait:
                    resume_at, reason = wait
                    await _throttle(campaign_id, resume_at, reason)
                    return
                recipient = await db[RECIPIENTS].find_one_and_update(
                    {"campaign_id": campaign_id, "status": "pending"},
                    {"$set": {"status": "sending", "updated_at": iso()}, "$inc": {"attempts": 1}},
                    sort=[("seq", ASCENDING)],
                    return_document=ReturnDocument.AFTER,
                )
                if recipient is None:
                    stats = await recompute_stats(campaign_id)
                    final = "failed" if stats["total"] and stats["sent"] == 0 and stats["failed"] > 0 else "completed"
                    await _set_campaign(campaign_id, status=final, completed_at=iso(), lease_owner=None, lease_until=None)
                    logger.info("EngageX campaign %s %s: %s", campaign_id, final, stats)
                    return
                error = None
                try:
                    await channel.send(recipient)
                except Exception as exc:
                    if _is_sender_disconnected(exc):
                        # The MAILBOX lost its permission (Google/Microsoft ended the sign-in): nothing was
                        # sent and no recipient is at fault. Put this one back in the queue and pause the
                        # whole campaign at once, with what to do, instead of failing people one by one.
                        await db[RECIPIENTS].update_one({"id": recipient["id"]}, {"$set": {"status": "pending", "updated_at": iso()}})
                        await _sender_disconnected(campaign, channel, str(exc))
                        return
                    error = str(getattr(exc, "detail", None) or exc)[:500] or type(exc).__name__
                backoff = channel.backoff(error) if error and hasattr(channel, "backoff") else None
                if backoff:
                    # The provider refused because of volume, not because of
                    # this recipient: the message was not accepted, so it goes
                    # back in the queue and the whole run stops for a while.
                    wait_for, reason = backoff
                    await db[RECIPIENTS].update_one({"id": recipient["id"]}, {"$set": {"status": "pending", "updated_at": iso()}})
                    await _throttle(campaign_id, utcnow() + wait_for, f"{reason} Sending stopped to protect the account and "
                                    f"continues automatically later. Provider message: {error[:200]}")
                    return
                now = iso()
                if error:
                    consecutive_failures += 1
                    await db[RECIPIENTS].update_one({"id": recipient["id"]}, {"$set": {"status": "failed", "error": error, "updated_at": now}})
                else:
                    consecutive_failures = 0
                    sent_in_run += 1
                    await db[RECIPIENTS].update_one({"id": recipient["id"]}, {"$set": {
                        "status": "sent", "error": None, "sent_at": now, "updated_at": now,
                        "rendered_subject": recipient.get("_subject"),
                    }})
                await db[CAMPAIGNS].update_one({"id": campaign_id}, {
                    "$inc": {"stats.sent": 0 if error else 1, "stats.failed": 1 if error else 0, "stats.pending": -1},
                    "$set": {"updated_at": now, "last_error": error} if error else {"updated_at": now},
                })
                await channel.record(recipient, "failed" if error else "sent", error)
                if consecutive_failures >= MAX_CONSECUTIVE_FAILURES:
                    await recompute_stats(campaign_id)
                    await _set_campaign(
                        campaign_id, status="paused", lease_owner=None, lease_until=None,
                        last_error=f"Paused after {consecutive_failures} consecutive failures. Last error: {error}",
                    )
                    return
                await _sleep_with_lease(campaign_id, channel.delay(sent_in_run))
        finally:
            await channel.close()
    # Left the loop because of pause/cancel/shutdown: release the lease.
    await recompute_stats(campaign_id)
    await raw_db()[CAMPAIGNS].update_one(
        {"id": campaign_id, "lease_owner": WORKER_ID},
        {"$set": {"lease_owner": None, "lease_until": None}},
    )


def _is_sender_disconnected(exc: Exception) -> bool:
    try:
        from .google_sender import GoogleAccessRevoked
        if isinstance(exc, GoogleAccessRevoked):
            return True
    except Exception:
        pass
    try:
        from backend.mail_connect import MicrosoftAccessRevoked
        if isinstance(exc, MicrosoftAccessRevoked):
            return True
    except Exception:
        pass
    return False


SENDER_DISCONNECTED = "sender_disconnected"
# Errors written on recipients by earlier versions when the mailbox (not the person) was the problem.
SENDER_ERROR_PATTERN = r"revoked or expired|did not grant permission to send|Reconnect this (Gmail|Outlook)"


async def _sender_disconnected(campaign: dict, channel, detail: str) -> None:
    sender = getattr(channel, "sender", None)
    email = getattr(sender, "from_email", "") or ""
    kind = getattr(sender, "kind", "") or ""
    provider = {"google": "Google", "microsoft": "Microsoft"}.get(kind, "The provider")
    now = iso()
    await recompute_stats(campaign["id"])
    await _set_campaign(
        campaign["id"], status="paused", lease_owner=None, lease_until=None, pause_code=SENDER_DISCONNECTED,
        sender_problem={"sender_id": getattr(sender, "id", None), "from_email": email, "kind": kind, "at": now,
                        "detail": detail[:300]},
        last_error=(f"{provider} ended this app's access to {email or 'the sending mailbox'}, so sending stopped. "
                    "Nothing was lost: no one was marked failed for it. Reconnect the mailbox, and the campaign "
                    "continues from where it stopped."),
    )
    sender_id = getattr(sender, "id", None)
    if sender_id:
        from .common import SENDERS as _SENDERS
        await raw_db()[_SENDERS].update_one({"id": sender_id}, {"$set": {
            "needs_reconnect": True, "last_error": f"{provider} access ended: reconnect this mailbox.", "updated_at": now}})
    logger.warning("EngageX campaign %s paused: sender %s disconnected (%s)", campaign["id"], email, detail[:200])


async def _spread_wait(campaign: dict) -> Optional[tuple]:
    """Daily limit / sending hours chosen for this campaign (both channels)."""
    from .spread import spread_wait

    async def sent_since(since_utc) -> int:
        return await raw_db()[RECIPIENTS].count_documents(
            {"campaign_id": campaign["id"], "status": "sent", "sent_at": {"$gte": iso(since_utc)}})

    try:
        return await spread_wait(campaign, sent_since)
    except Exception as exc:  # a bad setting must never stop delivery
        logger.warning("EngageX campaign %s spread settings ignored: %s", campaign.get("id"), exc)
        return None


async def _throttle(campaign_id: str, resume_at, reason: str) -> None:
    """Stop this run and hand the campaign back to the scheduler at resume_at.

    The campaign stays ``running`` with its lease ending at resume_at, so the
    regular claim query (running + expired lease) picks it up again then, and
    pause/cancel keep working in the meantime."""
    await recompute_stats(campaign_id)
    await _set_campaign(campaign_id, lease_owner=None, lease_until=iso(resume_at), throttled_until=iso(resume_at),
                        last_error=reason)
    logger.info("EngageX campaign %s throttled until %s: %s", campaign_id, iso(resume_at), reason)


async def _lane_task(key: str, campaign: dict) -> None:
    try:
        await _run_campaign(campaign)
    except Exception:
        logger.exception("EngageX campaign %s crashed", campaign.get("id"))
        try:
            await _set_campaign(campaign["id"], status="paused", lease_owner=None, lease_until=None,
                                last_error="Delivery stopped unexpectedly. Resume to continue.")
        except Exception:
            pass
    finally:
        _state["lanes"].pop(key, None)


async def tick() -> None:
    """One scheduling pass: start due campaigns on free lanes."""
    async with _tick_lock():
        await _tick()


async def _tick() -> None:
    candidates = await raw_db()[CAMPAIGNS].find(
        _due_query(iso()),
        {"_id": 0, "id": 1, "channel": 1, "company_id": 1, "settings": 1},
    ).sort("created_at", ASCENDING).limit(50).to_list(50)
    for candidate in candidates:
        key = lane_key(candidate)
        if key in _state["lanes"]:
            continue
        campaign = await _claim(candidate["id"])
        if not campaign:
            continue
        _state["lanes"][key] = asyncio.create_task(_lane_task(key, campaign))


# ── Keep the server awake while campaigns have work left ─────────────────────
# Hosts such as Render's free plan put the server to sleep after ~15 minutes
# without incoming requests, which would stop delivery once everyone logs out.
# While any campaign is queued, running, waiting for tomorrow's slot or
# scheduled, the worker requests its own public URL every few minutes; that
# request counts as traffic, so the server stays up and finishes the job.
KEEPALIVE_SECONDS = int(os.getenv("ENGAGEX_KEEPALIVE_SECONDS", "540") or 540)


def _keepalive_url() -> str:
    base = (os.getenv("ENGAGEX_KEEPALIVE_URL") or os.getenv("RENDER_EXTERNAL_URL")
            or os.getenv("PUBLIC_BACKEND_URL") or "").strip().rstrip("/")
    return f"{base}/health" if base and not base.endswith("/health") else base


async def _has_pending_work() -> bool:
    if await raw_db()[CAMPAIGNS].find_one({"status": {"$in": ["queued", "running", "scheduled"]}}, {"_id": 1}):
        return True
    try:  # WhatsApp Hub's older scheduled bulk sends
        return bool(await raw_db()["whatsapp_scheduled_bulk"].find_one({"status": {"$in": ["scheduled", "pending", "running"]}}, {"_id": 1}))
    except Exception:
        return False


async def _keepalive() -> None:
    url = _keepalive_url()
    if not url or os.getenv("ENGAGEX_KEEPALIVE_DISABLED", "").strip().lower() in {"1", "true", "yes"}:
        return
    if not await _has_pending_work():
        return
    import httpx

    try:
        async with httpx.AsyncClient(timeout=20) as client:
            await client.get(url)
        logger.info("EngageX keep-alive: campaigns pending, server kept awake")
    except Exception as exc:
        logger.warning("EngageX keep-alive request failed: %s", exc)


async def _loop() -> None:
    await ensure_indexes()
    logger.info("EngageX delivery worker started (%s).", WORKER_ID)
    last_keepalive = 0.0
    while not _state["stopping"]:
        try:
            await tick()
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("EngageX scheduling pass failed")
        now = asyncio.get_running_loop().time()
        if now - last_keepalive >= KEEPALIVE_SECONDS:
            last_keepalive = now
            try:
                await _keepalive()
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("EngageX keep-alive check failed")
        await asyncio.sleep(POLL_SECONDS)


def kick() -> None:
    """Start pending work promptly (called after a campaign is queued)."""
    task = _state.get("task")
    if task is not None and not task.done():
        asyncio.get_running_loop().create_task(tick())


def install(app) -> None:
    if os.getenv("ENGAGEX_WORKER_DISABLED", "").strip().lower() in {"1", "true", "yes"}:
        logger.info("EngageX delivery worker disabled by ENGAGEX_WORKER_DISABLED.")
        return

    async def _start() -> None:
        if _state.get("task") is None or _state["task"].done():
            _state["stopping"] = False
            _state["task"] = asyncio.get_running_loop().create_task(_loop())

    async def _stop() -> None:
        _state["stopping"] = True
        task = _state.get("task")
        if task is not None:
            task.cancel()
        for lane in list(_state["lanes"].values()):
            lane.cancel()

    # Same registration style as backend/server_modules/lifecycle.py.
    app.on_event("startup")(_start)
    app.on_event("shutdown")(_stop)
