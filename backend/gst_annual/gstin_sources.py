"""Where GST Sphere gets a buyer's registered name, address and pincode from a GSTIN.

Tried in this order, moving on when one is not set up or does not answer:
  1. Cashfree Secure ID — GSTIN verification API (client id + secret; the server's IP must be whitelisted at
     Cashfree, and a 2FA public key can be added for the x-cf-signature header).
  2. GSTINCheck — sheet.gstincheck.co.in with an API key.
  3. The GST portal's own "Search Taxpayer" (services.gst.gov.in) — free; the person types the captcha shown in
     the app. Nothing here reads or solves the captcha.

Every source returns {"ok": True, "party": {...}, "status": "Active", "source": "..."} or
{"ok": False, "reason": "not_set" | "not_found" | "refused" | "quota" | "network" | "captcha", "message": "..."}.
"""
from __future__ import annotations

import base64
import logging
import re
import secrets
import time
from typing import Any, Dict, Optional

import httpx

from backend.gst_annual import einvoice_core as C

CASHFREE_BASE = {"production": "https://api.cashfree.com/verification",
                 "sandbox": "https://sandbox.cashfree.com/verification"}
GSTINCHECK_URL = "https://sheet.gstincheck.co.in/check/{key}/{gstin}"
PORTAL = "https://services.gst.gov.in"
PORTAL_PAGE = f"{PORTAL}/services/searchtp"
PORTAL_CAPTCHA = f"{PORTAL}/services/captcha"
PORTAL_SEARCH = f"{PORTAL}/services/api/search/taxpayerDetails"
BROWSER_HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
                                 "Chrome/131.0 Safari/537.36",
                   "Accept-Language": "en-IN,en;q=0.9"}


def _client(**kw: Any) -> httpx.AsyncClient:  # one place to build HTTP clients (tests swap the transport)
    return httpx.AsyncClient(timeout=kw.pop("timeout", 15.0), follow_redirects=True, **kw)


def _party(lgl: Any, trd: Any, split: Dict[str, Any], full: Any = "") -> dict:
    """Name + split address -> party fields; falls back to splitting the one-line address."""
    split = split if isinstance(split, dict) else {}
    g = lambda *ks: next((str(split.get(k) or "").strip() for k in ks if str(split.get(k) or "").strip()), "")  # noqa: E731
    line1 = ", ".join(x for x in (g("building_number", "bno"), g("flat_number", "flno"), g("building_name", "bnm")) if x)
    line2 = ", ".join(x for x in (g("street", "st"), g("locality"), g("landMark")) if x)
    city = g("city", "loc", "location", "district", "dst")
    pin = C.pin_str(g("pincode", "pncd"))
    if not line1:
        line1, line2 = line2, ""
    if (not line1 or not pin or not city) and full:
        sp = C.split_address(full)
        line1 = line1 or sp["addr1"]
        line2 = line2 or sp["addr2"]
        city = city or sp["loc"]
        pin = pin or sp["pin"]
    return {"lgl_nm": str(lgl or "").strip(), "trd_nm": str(trd or "").strip(), "addr1": line1[:100],
            "addr2": line2[:100], "loc": city[:100], "pin": pin, "ph": "", "em": ""}


def party_from_registry(data: dict) -> dict:
    """GST registry record (GST portal search / GSTINCheck: lgnm, tradeNam, sts, pradr{adr, addr{...}})."""
    pr = data.get("pradr") if isinstance(data.get("pradr"), dict) else {}
    return _party(data.get("lgnm"), data.get("tradeNam"), pr.get("addr") or {}, pr.get("adr") or "")


def party_from_cashfree(data: dict) -> dict:
    return _party(data.get("legal_name_of_business"), data.get("trade_name_of_business"),
                  data.get("principal_place_split_address") or {}, data.get("principal_place_address") or "")


# ── 1. Cashfree ─────────────────────────────────────────────────────────────


def cashfree_signature(client_id: str, public_key_pem: str, now: Optional[int] = None) -> str:
    """x-cf-signature: Base64(RSA-OAEP-SHA1(public key, "<clientId>.<unix seconds>")), valid for 5 minutes."""
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import padding

    key = serialization.load_pem_public_key(public_key_pem.strip().encode())
    msg = f"{client_id}.{int(now if now is not None else time.time())}".encode()
    enc = key.encrypt(msg, padding.OAEP(mgf=padding.MGF1(algorithm=hashes.SHA1()), algorithm=hashes.SHA1(), label=None))
    return base64.b64encode(enc).decode()


async def cashfree_lookup(gstin: str, cfg: dict) -> dict:
    cid, secret = str(cfg.get("cashfree_client_id") or "").strip(), str(cfg.get("cashfree_client_secret") or "").strip()
    if not (cid and secret):
        return {"ok": False, "reason": "not_set", "message": "Cashfree is not set up."}
    headers = {"x-client-id": cid, "x-client-secret": secret, "x-api-version": "2022-09-13",
               "Content-Type": "application/json"}
    if str(cfg.get("cashfree_public_key") or "").strip():
        try:
            headers["x-cf-signature"] = cashfree_signature(cid, cfg["cashfree_public_key"])
        except Exception:
            return {"ok": False, "reason": "refused", "message": "The Cashfree public key is not a valid PEM key."}
    base = CASHFREE_BASE.get(str(cfg.get("cashfree_env") or "production"), CASHFREE_BASE["production"])
    try:
        async with _client() as cl:
            r = await cl.post(f"{base}/gstin", json={"GSTIN": gstin}, headers=headers)
        body = r.json() if r.content else {}
    except Exception:
        return {"ok": False, "reason": "network", "message": "Cashfree did not answer."}
    if r.status_code in (401, 403):
        return {"ok": False, "reason": "refused",
                "message": f"Cashfree refused the request ({body.get('message') or r.status_code}) — check the client "
                           "ID / secret and that the server's IP is whitelisted in Cashfree."}
    if r.status_code == 429 or re.search(r"balance|insufficient|credit", str(body.get("message") or ""), re.I):
        return {"ok": False, "reason": "quota", "message": f"Cashfree: {body.get('message') or 'limit reached'}."}
    if r.status_code != 200 or not body.get("valid") or not body.get("legal_name_of_business"):
        return {"ok": False, "reason": "not_found", "message": f"Cashfree: {body.get('message') or 'GSTIN not found'}."}
    return {"ok": True, "party": party_from_cashfree(body), "status": str(body.get("gst_in_status") or ""),
            "source": "cashfree"}


# ── 2. GSTINCheck ───────────────────────────────────────────────────────────


async def gstincheck_lookup(gstin: str, key: str) -> dict:
    if not key:
        return {"ok": False, "reason": "not_set", "message": "GSTINCheck is not set up."}
    try:
        async with _client(timeout=12.0) as cl:
            r = await cl.get(GSTINCHECK_URL.format(key=key, gstin=gstin))
        body = r.json() if r.status_code == 200 else {}
    except Exception:
        return {"ok": False, "reason": "network", "message": "GSTINCheck did not answer."}
    data = body.get("data") if isinstance(body.get("data"), dict) else None
    if not (body.get("flag") is True and data):
        msg = str(body.get("message") or "GSTIN not found.")
        reason = "quota" if re.search(r"credit|limit|quota|expired|invalid api|key", msg, re.I) else "not_found"
        return {"ok": False, "reason": reason, "message": f"GSTINCheck: {msg}"}
    return {"ok": True, "party": party_from_registry(data), "status": str(data.get("sts") or ""),
            "source": "gstincheck"}


# ── 3. GST portal search, captcha typed by the person ───────────────────────

logger = logging.getLogger(__name__)

_SESSIONS: Dict[str, dict] = {}


def _dump_cookies(jar: httpx.Cookies) -> list:
    """Keep every cookie with its domain and path — the portal sets the same name on several paths, so a plain
    name→value dict would raise CookieConflict."""
    return [{"name": c.name, "value": c.value, "domain": c.domain, "path": c.path} for c in jar.jar]


def _load_cookies(items: Optional[list]) -> httpx.Cookies:
    jar = httpx.Cookies()
    for c in items or []:
        jar.set(c["name"], c["value"], domain=c.get("domain") or "", path=c.get("path") or "/")
    return jar
SESSION_TTL = 600


def _prune() -> None:
    now = time.time()
    for sid in [s for s, v in _SESSIONS.items() if now - v["at"] > SESSION_TTL]:
        _SESSIONS.pop(sid, None)
    while len(_SESSIONS) > 300:
        _SESSIONS.pop(next(iter(_SESSIONS)))


def _blocked(r: httpx.Response) -> bool:
    return r.status_code in (401, 403, 451) or (r.status_code >= 400 and "access denied" in r.text[:2000].lower())


BLOCKED_MSG = ("The GST portal refused our server (it only answers connections from India). Use Cashfree or "
               "GSTINCheck, or fill this buyer by hand.")


async def portal_captcha(gstin: str, sid: str = "") -> dict:
    """Start (or refresh) a GST portal search session and return its captcha image for the person to read."""
    _prune()
    sess = _SESSIONS.get(sid) if sid else None
    try:
        async with _client(headers=BROWSER_HEADERS, cookies=_load_cookies((sess or {}).get("cookies"))) as cl:
            if not sess:
                page = await cl.get(PORTAL_PAGE)
                if _blocked(page):
                    return {"ok": False, "reason": "refused", "message": BLOCKED_MSG}
            img = await cl.get(PORTAL_CAPTCHA, params={"rnd": str(time.time())}, headers={"Referer": PORTAL_PAGE})
            cookies = _dump_cookies(cl.cookies)
    except Exception as exc:
        logger.warning("GST portal captcha failed: %s: %s", type(exc).__name__, exc)
        return {"ok": False, "reason": "network", "message": "The GST portal did not answer. Try again in a minute."}
    if _blocked(img):
        return {"ok": False, "reason": "refused", "message": BLOCKED_MSG}
    ctype = img.headers.get("content-type", "image/png").split(";")[0]
    if img.status_code != 200 or not ctype.startswith("image/"):
        return {"ok": False, "reason": "network", "message": "The GST portal did not send a captcha. Try again."}
    sid = sid if sess else secrets.token_urlsafe(16)
    _SESSIONS[sid] = {"cookies": cookies, "gstin": gstin, "at": time.time()}
    return {"ok": True, "sid": sid, "image": f"data:{ctype};base64,{base64.b64encode(img.content).decode()}"}


async def portal_search(sid: str, gstin: str, captcha: str) -> dict:
    """Submit the GSTIN with the captcha the person typed. A wrong captcha returns a fresh image."""
    _prune()
    sess = _SESSIONS.get(sid)
    if not sess:
        fresh = await portal_captcha(gstin)
        return {**fresh, "ok": False, "reason": "captcha", "message": "The captcha expired — type the new one.",
                "retry": fresh.get("ok", False)}
    try:
        async with _client(headers=BROWSER_HEADERS, cookies=_load_cookies(sess["cookies"])) as cl:
            r = await cl.post(PORTAL_SEARCH, json={"gstin": gstin, "captcha": captcha.strip()},
                              headers={"Referer": PORTAL_PAGE, "Origin": PORTAL, "Content-Type": "application/json"})
            sess["cookies"] = _dump_cookies(cl.cookies)
    except Exception as exc:
        logger.warning("GST portal search failed: %s: %s", type(exc).__name__, exc)
        return {"ok": False, "reason": "network", "message": "The GST portal did not answer. Try again."}
    if _blocked(r):
        return {"ok": False, "reason": "refused", "message": BLOCKED_MSG}
    try:
        body = r.json()
    except Exception:
        body = {}
    if body.get("lgnm") or body.get("pradr"):
        _SESSIONS.pop(sid, None)
        return {"ok": True, "party": party_from_registry(body), "status": str(body.get("sts") or ""),
                "source": "gst_portal"}
    err = body.get("error") if isinstance(body.get("error"), dict) else {}
    code = str(body.get("errorCode") or err.get("error_cd") or "")
    msg = str(body.get("message") or err.get("message") or "")
    if code == "SWEB_9000" or re.search(r"captcha", f"{code} {msg}", re.I):
        fresh = await portal_captcha(gstin, sid)
        return {**fresh, "ok": False, "reason": "captcha", "message": "Wrong captcha — type the new one.",
                "retry": fresh.get("ok", False)}
    if re.search(r"not\s*found|invalid gstin|no records", msg, re.I) or code in ("SWEB_9035", "FO8000"):
        _SESSIONS.pop(sid, None)
        return {"ok": False, "reason": "not_found", "message": "The GST portal has no taxpayer with this GSTIN."}
    _SESSIONS.pop(sid, None)
    logger.warning("GST portal search: unexpected answer %s %s", r.status_code, r.text[:300])
    return {"ok": False, "reason": "network", "message": f"The GST portal answered unexpectedly{(': ' + msg) if msg else ''}."}
