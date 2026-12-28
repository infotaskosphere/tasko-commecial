"""Birthday and festival emails: the wording, and sending it from the organisation's mailbox.

Everything about these emails is set in Settings → Email Accounts → Wishes. The text shown there (and in
Automation Approvals) is exactly what is sent.
"""
from __future__ import annotations

import html
from typing import Optional

from backend.engagex.common import company_profile
from backend.org_mail import send_org_email

BIRTHDAY_SUBJECT = "Happy Birthday, {name}!"
BIRTHDAY_BODY = ("Dear {name},\n\nOn behalf of our entire team, we wish you a very Happy Birthday! "
                 "Thank you for being a valued part of our journey.\n\nBest wishes,\n{company}")
FESTIVAL_SUBJECT = "Happy {festival}!"
FESTIVAL_BODY = "Dear {name},\n\nWishing you a very Happy {festival}!\n\nBest wishes,\n{company}"

_OLD_SIGNATURE = "\nTaskosphere Team"      # what the built-in texts used to be signed with


def fill(template: str, *, name: str = "", company: str = "", festival: str = "") -> str:
    """Only these three words are replaced: any other braces in the admin's text are left as typed."""
    return str(template or "").replace("{name}", name).replace("{company}", company).replace("{festival}", festival)


def current_text(stored: Optional[str], default: str, festival: str = "") -> str:
    """The saved wording; an untouched built-in one is brought up to date (signed by the firm, not by us)."""
    text = str(stored or "").strip("\n")
    if not text:
        return default
    old = default.replace("\n{company}", _OLD_SIGNATURE)
    return default if text in (old, fill(old, name="{name}", festival=festival or "{festival}")) else text


async def company_name(company_id: str) -> str:
    return (await company_profile(str(company_id or "")))["name"] or "Our team"


async def send(company_id: str, to_email: str, subject: str, body: str) -> None:
    """From the organisation's mailbox (the platform service until one is connected). Raises with the reason."""
    await send_org_email(
        company_id=str(company_id or ""), to_email=to_email, subject=" ".join(subject.split()),
        html_body=("<div style=\"font-family:Arial,sans-serif;font-size:15px;line-height:1.6;color:#333;"
                   f"white-space:pre-wrap\">{html.escape(body)}</div>"),
        text_body=body, email_type="wishes",
    )
