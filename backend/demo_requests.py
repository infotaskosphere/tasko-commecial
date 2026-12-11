"""Public "Request a demo" form on the ONENEXA front page.

POST /public/demo-request  (no sign-in) — stores the request and emails it to the ONENEXA team.
The request is saved first, so it is never lost if the email cannot be sent.
"""
import logging
import os
import re
import uuid
from datetime import datetime, timezone
from html import escape

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from backend.dependencies import db
from backend.email_service.service import email_service
from backend.security.rate_limiter import RateLimiter

logger = logging.getLogger(__name__)
router = APIRouter()

DEMO_INBOX = os.environ.get("DEMO_REQUEST_TO", "info.onenexa@gmail.com")
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]{2,}$")


class DemoRequest(BaseModel):
    name: str = Field(..., max_length=120)
    company: str = Field(..., max_length=160)
    email: str = Field(..., max_length=160)
    mobile: str = Field(..., max_length=32)
    website: str = Field("", max_length=200)          # hidden field: real people leave it empty


def _clean(v: str) -> str:
    return re.sub(r"[\r\n\t]+", " ", str(v or "")).strip()


@router.post("/public/demo-request")
async def request_demo(payload: DemoRequest, request: Request):
    if payload.website.strip():                         # a bot filled the hidden field — pretend it worked
        return {"success": True}
    name, company, email, mobile = _clean(payload.name), _clean(payload.company), _clean(payload.email).lower(), _clean(payload.mobile)
    if len(name) < 2:
        raise HTTPException(422, "Please enter your name.")
    if len(company) < 2:
        raise HTTPException(422, "Please enter your company name.")
    if not _EMAIL.match(email):
        raise HTTPException(422, "Please enter a valid email address.")
    digits = re.sub(r"\D", "", mobile)
    if not (8 <= len(digits) <= 15) or not re.fullmatch(r"\+?[\d\s\-()]+", mobile):
        raise HTTPException(422, "Please enter a valid mobile number.")

    ip = request.client.host if request and request.client else "unknown"
    try:
        if await RateLimiter.is_rate_limited(f"demo:{ip}", limit_per_minute=3):
            raise HTTPException(429, "Too many requests. Please wait a minute and try again.")
    except HTTPException:
        raise
    except Exception:
        logger.warning("Rate limiter check failed for demo request; allowing it through.")

    doc = {"id": str(uuid.uuid4()), "name": name, "company": company, "email": email, "mobile": mobile, "ip": ip,
           "user_agent": _clean(request.headers.get("user-agent", ""))[:200], "emailed": False,
           "created_at": datetime.now(timezone.utc).isoformat()}
    await db.demo_requests.insert_one(dict(doc))

    rows = [("Name", name), ("Company", company), ("Email", email), ("Mobile", mobile), ("Received", doc["created_at"][:16].replace("T", " ") + " UTC")]
    plain = "New ONENEXA demo request\n\n" + "\n".join(f"{k}: {v}" for k, v in rows)
    html = ("<p><b>New ONENEXA demo request</b></p><table cellpadding='6' style='border-collapse:collapse'>"
            + "".join(f"<tr><td style='border:1px solid #cbd5e1'><b>{k}</b></td><td style='border:1px solid #cbd5e1'>{escape(v)}</td></tr>" for k, v in rows)
            + "</table>")
    try:
        await email_service.send_email(to_email=DEMO_INBOX, subject=f"Demo request — {company} ({name})", body_plain=plain, body_html=html,
                                       template_code="DEMO_REQUEST", email_type="transactional", reply_to=email)
        await db.demo_requests.update_one({"id": doc["id"]}, {"$set": {"emailed": True}})
    except Exception as exc:                            # saved already; the team can still see it
        logger.error("Demo request %s saved but email failed: %s", doc["id"], exc)
    return {"success": True}
