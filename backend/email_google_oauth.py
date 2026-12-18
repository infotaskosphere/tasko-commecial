"""Direct Gmail OAuth integration for the existing Email Accounts feature.

The existing email integration is IMAP/App-Password based. Gmail now gets a
first-class OAuth path so the user can click "Connect with Google", choose a
Google account, approve read-only Gmail access, and return to Taskosphere.

OAuth credentials are stored using the same Fernet encryption helper already
used by email_integration.py. The existing scan/test code is adapted through
its existing _scan_mailbox_sync/_test_imap_sync function signatures, so the
rest of the email extraction pipeline remains unchanged.
"""

import base64
import email
import logging
import os
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional
from urllib.parse import urlencode, urlparse

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from google.auth.transport.requests import Request as GoogleRequest
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import Flow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

from backend.dependencies import db, check_module_permission
from backend import email_integration as _email

logger = logging.getLogger(__name__)

# This router is included inside backend.email_integration.router, which already
# has the /email prefix. Therefore this prefix deliberately starts at /oauth.
router = APIRouter(prefix="/oauth/google", tags=["email-google-oauth"])

GOOGLE_GMAIL_SCOPE = "https://www.googleapis.com/auth/gmail.readonly"
GOOGLE_OAUTH_STATE_COLLECTION = "email_oauth_states"
GOOGLE_OAUTH_HOST = "__google_gmail_oauth__"
OAUTH_PASSWORD_PREFIX = "oauth_refresh_token:"
STATE_TTL_SECONDS = 10 * 60


def _google_client_config() -> Dict[str, Any]:
    client_id = (os.getenv("GOOGLE_CLIENT_ID") or "").strip()
    client_secret = (os.getenv("GOOGLE_CLIENT_SECRET") or "").strip()
    if not client_id or not client_secret:
        raise HTTPException(
            status_code=503,
            detail="Google Gmail OAuth is not configured. Set GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET on the backend.",
        )
    return {"web": {"client_id": client_id, "client_secret": client_secret, "auth_uri": "https://accounts.google.com/o/oauth2/auth", "token_uri": "https://oauth2.googleapis.com/token"}}


CALLBACK_PATH = "/api/email/oauth/google/callback"
_WARNED: set = set()


def _warn_once(message: str, *args: Any) -> None:
    key = message % args
    if key not in _WARNED:
        _WARNED.add(key)
        logger.warning(key)


def _request_host(request: Request) -> str:
    return (request.headers.get("x-forwarded-host") or request.headers.get("host") or "").split(",")[0].strip()


def _redirect_uri(request: Request) -> str:
    """The exact address Google sends the user back to.

    It must also be listed, character for character, under Authorized redirect URIs of the Google
    OAuth client (GOOGLE_CLIENT_ID). GOOGLE_EMAIL_REDIRECT_URI overrides the derived value; a host or
    path that differs from this server is logged, because that is what produces Google's
    "Error 400: redirect_uri_mismatch" or a "Not Found" page after approval.
    """
    host = _request_host(request)
    configured = (os.getenv("GOOGLE_EMAIL_REDIRECT_URI") or "").strip()
    if configured:
        uri = configured.rstrip("/")
        parsed = urlparse(uri)
        if host and (parsed.hostname or "").lower() != host.split(":")[0].lower():
            _warn_once("Gmail OAuth: GOOGLE_EMAIL_REDIRECT_URI host %s differs from this server %s. "
                       "Expected https://%s%s", parsed.hostname, host, host, CALLBACK_PATH)
        if parsed.path != CALLBACK_PATH:
            _warn_once("Gmail OAuth: GOOGLE_EMAIL_REDIRECT_URI path %s should be %s", parsed.path or "/", CALLBACK_PATH)
        if parsed.scheme != "https" and parsed.hostname not in ("localhost", "127.0.0.1"):
            _warn_once("Gmail OAuth: GOOGLE_EMAIL_REDIRECT_URI should start with https://")
        return uri
    proto = (request.headers.get("x-forwarded-proto") or "https").split(",")[0].strip()
    if not host:
        raise HTTPException(status_code=503, detail="Unable to determine the Gmail OAuth callback URL.")
    return f"{proto}://{host}{CALLBACK_PATH}"


def _frontend_origin(request: Request) -> str:
    return (os.getenv("FRONTEND_URL") or request.headers.get("origin") or "").strip().rstrip("/")


def _app_origin() -> str:
    return (os.getenv("FRONTEND_URL") or "").strip().rstrip("/")


def _absolute_return_url(url: Optional[str]) -> Optional[str]:
    """A page in the app the browser can open. The callback is served by the API host, where a relative address such
    as /settings/email is a "Not Found" page; it must lead to the app's own address (FRONTEND_URL)."""
    url = (url or "").strip()
    if url.startswith(("http://", "https://")):
        return url
    origin = _app_origin()
    if origin and url.startswith("/") and not url.startswith("//"):
        return f"{origin}{url}"
    return None


def _safe_return_url(raw: Optional[str], request: Request) -> str:
    origin = _frontend_origin(request)
    if not origin:
        return "/settings/email"
    candidate = (raw or "").strip()
    if not candidate:
        return f"{origin}/settings/email"
    try:
        parsed = urlparse(candidate)
        allowed = urlparse(origin)
        if f"{parsed.scheme}://{parsed.netloc}".rstrip("/") == f"{allowed.scheme}://{allowed.netloc}".rstrip("/") and parsed.scheme in {"http", "https"}:
            return candidate
    except Exception:
        pass
    return f"{origin}/settings/email"


def _flow(redirect_uri: str, state: Optional[str] = None) -> Flow:
    flow = Flow.from_client_config(_google_client_config(), scopes=[GOOGLE_GMAIL_SCOPE], state=state)
    flow.redirect_uri = redirect_uri
    return flow


def _request_company_id(current_user: Any) -> str:
    from backend.tenant_runtime import authenticated_company_id

    return str(authenticated_company_id() or getattr(current_user, "company_id", "") or "").strip()


def _request_customer_id(current_user: Any):
    try:
        from backend.commercial_tenant_scope import authenticated_customer_id

        value = authenticated_customer_id()
    except Exception:
        value = None
    return value or getattr(current_user, "commercial_customer_id", None)


async def _save_state(*, state: str, current_user: Any, redirect_uri: str, return_url: str, linked_page: str, auto_sync: bool, label: Optional[str]) -> None:
    now = datetime.now(timezone.utc)
    collection = db[GOOGLE_OAUTH_STATE_COLLECTION]
    await collection.create_index("expires_at", expireAfterSeconds=0)
    await collection.insert_one({
        "state": state,
        "user_id": str(current_user.id),
        # The organisation this request is scoped to — the same one the Email
        # Accounts list reads. The raw user record can carry a stale company.
        "company_id": _request_company_id(current_user),
        "commercial_customer_id": _request_customer_id(current_user),
        "redirect_uri": redirect_uri,
        "return_url": return_url,
        "linked_page": linked_page or "all",
        "auto_sync": bool(auto_sync),
        "label": label or "",
        "created_at": now,
        "expires_at": now + timedelta(seconds=STATE_TTL_SECONDS),
    })


@router.get("/start")
async def start_google_gmail_oauth(request: Request, linked_page: str = Query("all"), auto_sync: bool = Query(False), label: Optional[str] = Query(None), return_url: Optional[str] = Query(None), current_user=Depends(check_module_permission("email_accounts", "create"))):
    redirect_uri = _redirect_uri(request)
    return_url = _safe_return_url(return_url, request)
    state = secrets.token_urlsafe(32)
    flow = _flow(redirect_uri, state=state)
    authorization_url, _ = flow.authorization_url(access_type="offline", include_granted_scopes="true", prompt="consent select_account", state=state)
    await _save_state(state=state, current_user=current_user, redirect_uri=redirect_uri, return_url=return_url, linked_page=linked_page, auto_sync=auto_sync, label=label)
    logger.info("Gmail OAuth start: Google will be told to return to %s", redirect_uri)
    return {"auth_url": authorization_url, "redirect_uri": redirect_uri}


def _result_page(result: str, reason: Optional[str]) -> HTMLResponse:
    """Shown only when the app's address is not known, so there is nowhere to send the browser back to."""
    import html

    ok = result == "connected"
    headline = "Gmail connected." if ok else "Gmail could not be connected."
    detail = "You can close this tab and return to the app." if ok else (
        f"{html.escape(str(reason or 'Please try again'))}. Close this tab, open Settings, Email Accounts in the app and connect again.")
    return HTMLResponse(
        f"<!doctype html><meta charset=utf-8><title>Gmail</title>"
        f"<body style=\"font-family:Arial,sans-serif;max-width:32rem;margin:4rem auto;padding:0 1rem\">"
        f"<h2>{headline}</h2><p>{detail}</p></body>",
        status_code=200 if ok else 400,
    )


async def _redirect_result(return_url: str, result: str, reason: Optional[str] = None):
    return_url = _absolute_return_url(return_url)
    if not return_url:
        return _result_page(result, reason)
    separator = "&" if "?" in return_url else "?"
    params = {"gmail_oauth": result}
    if reason:
        params["reason"] = reason[:160]
    return RedirectResponse(f"{return_url}{separator}{urlencode(params)}", status_code=302)


@router.get("/callback")
async def google_gmail_oauth_callback_with_saved_context(
    request: Request,
    code: Optional[str] = Query(None),
    state: Optional[str] = Query(None),
    error: Optional[str] = Query(None),
):
    """Google redirects back without the user's bearer/session context, so the
    server-side OAuth state record supplies the company and customer for the
    callback. (Formerly email_google_oauth_context_compat, which swapped this
    route's endpoint.)"""
    from backend.dependencies import _raw_db
    from backend.commercial_tenant_scope import reset_authenticated_customer, set_authenticated_customer
    from backend.tenant_runtime import reset_authenticated_company, set_authenticated_company

    state_value = state or request.query_params.get("state")
    state_doc = None
    if state_value:
        state_doc = await _raw_db[GOOGLE_OAUTH_STATE_COLLECTION].find_one(
            {"state": state_value},
            {"company_id": 1, "commercial_customer_id": 1},
        )

    company_id = str((state_doc or {}).get("company_id") or "").strip()
    customer_id = str((state_doc or {}).get("commercial_customer_id") or "").strip()

    company_token = None
    customer_token = None
    try:
        if company_id:
            company_token = set_authenticated_company(company_id)
        if customer_id:
            customer_token = set_authenticated_customer(customer_id)
        return await google_gmail_oauth_callback(request, code=code, state=state, error=error)
    finally:
        if customer_token is not None:
            reset_authenticated_customer(customer_token)
        if company_token is not None:
            reset_authenticated_company(company_token)


async def google_gmail_oauth_callback(request: Request, code: Optional[str] = Query(None), state: Optional[str] = Query(None), error: Optional[str] = Query(None)):
    # EngageX MailMaster "Continue with Google" reuses this registered redirect
    # URI; its states are namespaced so the Email module flow is unaffected.
    if state and state.startswith(("exg.", "pes.")):
        from backend.engagex.google_sender import handle_callback

        return await handle_callback(request, code=code, state=state, error=error)
    return_url = "/settings/email"
    try:
        if not state:
            raise HTTPException(status_code=400, detail="Missing Google OAuth state.")
        state_doc = await db[GOOGLE_OAUTH_STATE_COLLECTION].find_one_and_delete({"state": state})
        if not state_doc:
            raise HTTPException(status_code=400, detail="Google connection expired or is invalid. Start the connection again.")
        return_url = state_doc.get("return_url") or return_url
        if error:
            return await _redirect_result(return_url, "cancelled", error)
        if not code:
            return await _redirect_result(return_url, "error", "missing_code")

        flow = _flow(state_doc["redirect_uri"], state=state)
        flow.fetch_token(code=code)
        credentials = flow.credentials
        refresh_token = credentials.refresh_token
        if not refresh_token:
            raise HTTPException(status_code=400, detail="Google did not return a refresh token. Please approve offline Gmail access and reconnect.")

        service = build("gmail", "v1", credentials=credentials, cache_discovery=False)
        profile = service.users().getProfile(userId="me").execute()
        email_address = str(profile.get("emailAddress") or "").strip().lower()
        if not email_address or "@" not in email_address:
            raise HTTPException(status_code=400, detail="Google did not return a valid Gmail address.")

        user_id = str(state_doc["user_id"])
        existing = await db[_email.COL_CONNECTIONS].find_one({"user_id": user_id, "email_address": email_address}, {"_id": 0})
        # NOTE: Do not query db.users here. This callback is hit directly by
        # Google's redirect (no Authorization header), so there is no
        # authenticated-company context set on this request, and the tenant
        # isolation guard on the users collection (commercial_user_company_scope.py)
        # will raise 403 "Authenticated user is not associated with a company."
        # state_doc already carries company_id/commercial_customer_id, captured
        # safely from current_user when the flow was started under a real
        # authenticated session in /start.
        customer_id = state_doc.get("commercial_customer_id")
        company_id = state_doc.get("company_id")
        connection_doc = _inbox_connection_doc(
            existing, user_id=user_id, company_id=company_id, customer_id=customer_id,
            email_address=email_address, refresh_token=refresh_token,
            scopes=list(credentials.scopes or [GOOGLE_GMAIL_SCOPE]),
            label=state_doc.get("label"), linked_page=state_doc.get("linked_page"),
            auto_sync=state_doc.get("auto_sync"),
        )
        await db[_email.COL_CONNECTIONS].update_one({"user_id": user_id, "email_address": email_address}, {"$set": connection_doc}, upsert=True)
        logger.info("Gmail inbox connected: user=%s company=%s", user_id, company_id)
        return await _redirect_result(return_url, "connected")
    except HTTPException as exc:
        logger.warning("Gmail OAuth callback rejected: %s", exc.detail)
        return await _redirect_result(return_url, "error", str(exc.detail))
    except Exception:
        logger.exception("Gmail OAuth callback failed")
        return await _redirect_result(return_url, "error", "oauth_callback_failed")


def _inbox_connection_doc(existing, *, user_id, company_id, customer_id, email_address, refresh_token,
                          scopes, label=None, linked_page=None, auto_sync=None) -> Dict[str, Any]:
    existing = existing or {}
    now_iso = datetime.now(timezone.utc).isoformat()
    return {
        "user_id": user_id,
        "company_id": company_id or None,
        "commercial_customer_id": customer_id,
        "email_address": email_address,
        "auth_type": "google_oauth",
        "oauth_provider": "google",
        "oauth_scopes": list(scopes or [GOOGLE_GMAIL_SCOPE]),
        "app_password_enc": _email._encrypt(OAUTH_PASSWORD_PREFIX + refresh_token),
        "imap_host": GOOGLE_OAUTH_HOST,
        "imap_port": 443,
        "label": label or existing.get("label") or f"Gmail ({email_address})",
        "provider": "gmail",
        "is_active": True,
        "connected_at": existing.get("connected_at") or now_iso,
        "linked_page": linked_page or existing.get("linked_page") or "all",
        "auto_sync": bool(auto_sync if auto_sync is not None else existing.get("auto_sync")),
        "keywords": list(existing.get("keywords") or []),
        "keyword_match_mode": existing.get("keyword_match_mode") or "or",
        "keyword_case_sensitive": bool(existing.get("keyword_case_sensitive")),
        "keyword_auto_save": bool(existing.get("keyword_auto_save", True)),
        "sync_error": None,
        "updated_at": now_iso,
    }


async def save_gmail_inbox(collection, *, user_id: str, company_id: str, customer_id, email_address: str,
                           refresh_token: str, scopes) -> None:
    """Connect a Gmail inbox for Email Accounts from a Google sign-in that was
    made elsewhere (Organisation Email asks for send + read in one go).
    ``collection`` is the raw email_connections collection; company_id is
    always stamped explicitly."""
    email_address = str(email_address or "").strip().lower()
    if not user_id or not company_id or "@" not in email_address:
        return
    key = {"user_id": user_id, "company_id": company_id, "email_address": email_address}
    existing = await collection.find_one(key, {"_id": 0})
    doc = _inbox_connection_doc(existing, user_id=user_id, company_id=company_id, customer_id=customer_id,
                                email_address=email_address, refresh_token=refresh_token, scopes=scopes)
    await collection.update_one(key, {"$set": doc}, upsert=True)
    logger.info("Gmail inbox connected with organisation mailbox: user=%s company=%s", user_id, company_id)


def _credentials_from_marker(marker: str) -> Credentials:
    if not marker.startswith(OAUTH_PASSWORD_PREFIX):
        raise RuntimeError("Google Gmail authorization is missing. Reconnect this account.")
    refresh_token = marker[len(OAUTH_PASSWORD_PREFIX):]
    credentials = Credentials(token=None, refresh_token=refresh_token, token_uri="https://oauth2.googleapis.com/token", client_id=(os.getenv("GOOGLE_CLIENT_ID") or "").strip(), client_secret=(os.getenv("GOOGLE_CLIENT_SECRET") or "").strip(), scopes=[GOOGLE_GMAIL_SCOPE])
    credentials.refresh(GoogleRequest())
    return credentials


def _gmail_service_from_password(password: str):
    return build("gmail", "v1", credentials=_credentials_from_marker(password), cache_discovery=False)


def _decode_gmail_raw(raw_message: Dict[str, Any]) -> email.message.Message:
    raw_b64 = raw_message.get("raw") or ""
    return email.message_from_bytes(base64.urlsafe_b64decode(raw_b64 + "=" * (-len(raw_b64) % 4)))


def _gmail_received_at(message: email.message.Message, raw_message: Dict[str, Any]) -> str:
    internal_ms = raw_message.get("internalDate")
    if internal_ms:
        try:
            return datetime.fromtimestamp(int(internal_ms) / 1000, tz=timezone.utc).isoformat()
        except Exception:
            pass
    try:
        return _email._parse_email_received_at(message.get("Date", "")).isoformat()
    except Exception:
        return datetime.now(timezone.utc).isoformat()


def _gmail_record(raw_message: Dict[str, Any]) -> Dict[str, Any]:
    message = _decode_gmail_raw(raw_message)
    from_raw = _email._decode_header_str(message.get("From", ""))
    return {
        "subject": _email._clean_text(_email._decode_header_str(message.get("Subject", "")), 200),
        "from_addr": from_raw,
        "sender_email": _email._extract_sender_email(from_raw),
        "msg_date": message.get("Date", ""),
        "body": _email._get_plain_body(message, max_chars=4000),
        "message_id": (message.get("Message-ID") or "").strip(),
        "uid": str(raw_message.get("id") or ""),
        "received_at": _gmail_received_at(message, raw_message),
        "matched_keywords": [],
    }


def _gmail_query(since_date: Optional[str], keywords: Optional[List[str]], mode: str) -> str:
    parts = ["in:inbox"]
    if since_date:
        try:
            dt = datetime.fromisoformat(str(since_date)[:10])
            parts.append(f"after:{dt.strftime('%Y/%m/%d')}")
        except Exception:
            parts.append("newer_than:30d")
    else:
        parts.append("newer_than:30d")
    clean = [str(k).strip() for k in (keywords or []) if str(k).strip()]
    if clean:
        if (mode or "or").lower() == "and":
            parts.extend(f"subject:{k}" for k in clean)
        else:
            parts.append("{" + " ".join(f"subject:{k}" for k in clean) + "}")
    return " ".join(parts)


def _scan_gmail_sync(host: str, port: int, email_addr: str, password: str, max_msgs: int = 50, sender_whitelist: Optional[List[str]] = None, since_date: Optional[str] = None, keywords: Optional[List[str]] = None, keyword_match_mode: str = "or", keyword_case_sensitive: bool = False) -> List[Dict[str, Any]]:
    service = _gmail_service_from_password(password)
    refs = service.users().messages().list(userId="me", q=_gmail_query(since_date, keywords, keyword_match_mode), maxResults=min(max(max_msgs or 50, 1), 500), includeSpamTrash=False).execute().get("messages") or []
    clean_keywords = [str(k).strip() for k in (keywords or []) if str(k).strip()]
    output: List[Dict[str, Any]] = []
    for ref in refs[:max_msgs or 50]:
        try:
            record = _gmail_record(service.users().messages().get(userId="me", id=ref["id"], format="raw").execute())
            subject = record["subject"] or ""
            if clean_keywords:
                haystack = subject if keyword_case_sensitive else subject.lower()
                matched = [kw for kw in clean_keywords if (kw if keyword_case_sensitive else kw.lower()) in haystack]
                if (keyword_match_mode or "or").lower() == "and" and len(matched) != len(clean_keywords):
                    continue
                if (keyword_match_mode or "or").lower() == "or" and not matched:
                    continue
                record["matched_keywords"] = matched
            if sender_whitelist and not _email._sender_matches_whitelist(record["sender_email"], sender_whitelist):
                continue
            output.append(record)
        except Exception as exc:
            logger.warning("Skipping Gmail message %s: %s", ref.get("id"), exc)
    return output


def _test_gmail_sync(host: str, port: int, email_addr: str, password: str):
    try:
        service = _gmail_service_from_password(password)
        actual = str(service.users().getProfile(userId="me").execute().get("emailAddress") or "").strip().lower()
        if actual != email_addr.lower():
            return "Google returned a different Gmail account than the connected address. Reconnect this account."
        return None
    except HttpError as exc:
        status_code = getattr(getattr(exc, "resp", None), "status", None)
        if status_code in (401, 403):
            return "Google authorization has expired or been revoked. Reconnect this Gmail account."
        return f"Gmail API test failed: {exc}"
    except Exception as exc:
        return f"Gmail API test failed: {exc}"


_ORIGINAL_SCAN = _email._scan_mailbox_sync
_ORIGINAL_TEST = _email._test_imap_sync


def _scan_dispatch(host, port, email_addr, password, *args, **kwargs):
    if host == GOOGLE_OAUTH_HOST:
        return _scan_gmail_sync(host, port, email_addr, password, *args, **kwargs)
    return _ORIGINAL_SCAN(host, port, email_addr, password, *args, **kwargs)


def _test_dispatch(host, port, email_addr, password):
    if host == GOOGLE_OAUTH_HOST:
        return _test_gmail_sync(host, port, email_addr, password)
    return _ORIGINAL_TEST(host, port, email_addr, password)


_email._scan_mailbox_sync = _scan_dispatch
_email._test_imap_sync = _test_dispatch

_ORIGINAL_CONN_DOC_TO_OUT = _email._conn_doc_to_out

def _conn_doc_to_out(doc: Dict[str, Any]):
    """Serialise a connection; Gmail OAuth connections show the Gmail API host.

    The legacy serializer returns a ConnectionOut model, so work on a dict
    copy and validate back (ConnectionOut has no auth_type/oauth_provider)."""
    out = _ORIGINAL_CONN_DOC_TO_OUT(doc)
    if hasattr(out, "model_dump"):
        data = out.model_dump()
    elif isinstance(out, dict):
        data = dict(out)
    else:
        return out

    if doc.get("auth_type") == "google_oauth":
        data["imap_host"] = "Google Gmail API"
        data["imap_port"] = 443

    connection_model = getattr(_email, "ConnectionOut", None)
    if connection_model is not None and hasattr(connection_model, "model_validate"):
        return connection_model.model_validate(data)
    return data

_email._conn_doc_to_out = _conn_doc_to_out

# email_integration already has the /email prefix. Mounting this router here
# exposes exactly /api/email/oauth/google/start and /callback.
_email.router.include_router(router)

# "Continue with Microsoft" callback lives beside Google's:
# /api/email/oauth/microsoft/callback (see backend.mail_connect_routes).
from backend.mail_connect_routes import router as _microsoft_router  # noqa: E402

_email.router.include_router(_microsoft_router)
