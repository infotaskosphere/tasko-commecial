# backend/services/ipindia_portals.py
# ----------------------------------------------------------------------------
# Real scrapers for two IP India portals:
#
#   1) EstatusPortal           https://tmrsearch.ipindia.gov.in/estatus
#      Flow:  email  +  captcha  ->  OTP sent to email  ->  verify OTP
#             -> list of trademark application numbers tied to the email.
#
#   2) AgentEfilingPortal      https://ipindiaonline.gov.in/trademarkefiling/
#      Uses Playwright (headless Chromium) to handle JS, dynamic captchas,
#      and Cloudflare bot-protection that blocks plain requests.
#      Flow:  open login page -> screenshot captcha -> user types captcha
#             -> submit -> auto-browse ALL pages of My Applications
#             -> for each TM number, fetch full details from IP India portal
#
# NOTE: If field names/selectors change, check logs for HTML output and update
# the selector constants near each class.
# ----------------------------------------------------------------------------

from __future__ import annotations

import base64
import logging
import re
import threading
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

import requests
from bs4 import BeautifulSoup

logger = logging.getLogger("ipindia.portals")

# ── Shared constants ─────────────────────────────────────────────────────────

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/124.0.0.0 Safari/537.36"
)
DEFAULT_HEADERS = {
    "User-Agent": UA,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-GB,en;q=0.9",
}
SESSION_TTL = 20 * 60   # 20 minutes
_GC_LOCK = threading.Lock()

# ── eFiling browser: kept small, because the whole app shares one 512 MB server ─────────────────────────────
import os as _os
from pathlib import Path as _Path

# Install/look for Chromium inside the app folder. Render keeps the project folder from build to run, but not
# its default cache (~/.cache/ms-playwright), so a browser installed there at build time was gone at runtime.
_os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", str(_Path(__file__).resolve().parents[2] / ".playwright-browsers"))

AGENT_SESSION_TTL = 3 * 60          # a sign-in left open is closed after 3 minutes
DETAIL_FETCH_SECONDS = 45           # after sign-in, read details for this long, then close the browser
BROWSER_MIN_FREE_MB = int(_os.environ.get("BROWSER_MIN_FREE_MB", "190"))  # browser ~162 MB + margin
LEAN_CHROMIUM_ARGS = [
    "--no-sandbox", "--disable-setuid-sandbox", "--disable-dev-shm-usage", "--disable-gpu",
    "--disable-extensions", "--disable-background-networking", "--disable-default-apps", "--disable-sync",
    "--no-first-run", "--mute-audio", "--renderer-process-limit=1", "--disable-site-isolation-trials",
    "--js-flags=--max-old-space-size=128", "--window-size=1024,700",
    # One page only, so run it in a single process: ~162 MB instead of ~180 MB (measured).
    "--single-process", "--no-zygote",
    "--disable-features=Translate,BackForwardCache,MediaRouter,OptimizationHints",
]


def _read_int(path: str) -> Optional[int]:
    try:
        raw = open(path).read().strip()
        return None if raw in ("", "max") else int(raw)
    except (OSError, ValueError):
        return None


def memory_free_mb() -> Optional[int]:
    """Free memory left in this container (cgroup v2 or v1), in MB; None when the limit can't be read."""
    for limit_path, used_path in (
        ("/sys/fs/cgroup/memory.max", "/sys/fs/cgroup/memory.current"),
        ("/sys/fs/cgroup/memory/memory.limit_in_bytes", "/sys/fs/cgroup/memory/memory.usage_in_bytes"),
    ):
        limit, used = _read_int(limit_path), _read_int(used_path)
        if limit and used is not None and limit < (1 << 50):  # v1 reports a huge number when unlimited
            return max(0, (limit - used) // (1024 * 1024))
    return None


def ensure_memory_for_browser() -> None:
    free = memory_free_mb()
    if free is not None and free < BROWSER_MIN_FREE_MB:
        raise RuntimeError(
            f"The server is short of memory right now ({free} MB free), so the eFiling sign-in wasn't opened "
            "to keep the app running for everyone. Try again in a minute, or use Upload list."
        )


def _new_requests_session() -> requests.Session:
    s = requests.Session()
    s.headers.update(DEFAULT_HEADERS)
    return s


def _extract_hidden_fields(html: str) -> Dict[str, str]:
    soup = BeautifulSoup(html, "html.parser")
    out: Dict[str, str] = {}
    for inp in soup.find_all("input", {"type": "hidden"}):
        name = inp.get("name")
        if name:
            out[name] = inp.get("value", "") or ""
    return out


def _img_to_data_url(content: bytes, mime: str = "image/jpeg") -> str:
    return f"data:{mime};base64,{base64.b64encode(content).decode('ascii')}"


_APP_NUM_RE = re.compile(r"\b(\d{6,10})\b")


def _scrape_application_numbers(html: str) -> List[str]:
    """
    Compatibility shim — delegates to _parse_gridview_page which understands
    ASP.NET GridView structure.  Returns only the application numbers list.
    """
    nums, _, _ = _parse_gridview_page(html)
    return nums


def _clean(v: Any) -> str:
    return " ".join(str(v or "").split()).strip()


def _normalise_status(raw: str) -> str:
    if not raw:
        return ""
    r = raw.strip().lower()
    for k, v in {
        "registered": "Registered", "pending": "Pending",
        "formalities chk pass": "Pending", "new application": "Pending",
        "marked for exam": "Under Examination", "under examination": "Under Examination",
        "objected": "Objected", "opposed": "Opposed",
        "accepted and advertised": "Accepted & Advertised",
        "accepted & advertised": "Accepted & Advertised",
        "advertised before acceptance": "Advertised Before Acceptance",
        "refused": "Refused", "abandoned": "Abandoned",
        "withdrawn": "Withdrawn", "removed": "Abandoned", "expired": "Abandoned",
    }.items():
        if k in r:
            return v
    return raw.strip().title()


# ════════════════════════════════════════════════════════════════════════════
# 1)  Estatus portal — email + captcha + OTP
# ════════════════════════════════════════════════════════════════════════════

@dataclass
class _EstatusSession:
    session_id: str
    http: requests.Session
    created_at: float
    hidden: Dict[str, str] = field(default_factory=dict)
    email: str = ""
    otp_sent: bool = False


class EstatusPortal:
    BASE = "https://tmrsearch.ipindia.gov.in/estatus"
    FIELDS = {
        "email_input":     "txtEmail",
        "captcha_input":   "txtCaptcha",
        "captcha_img":     "imgCaptcha",
        "send_otp_button": "btnSendOTP",
        "otp_input":       "txtOTP",
        "verify_button":   "btnVerifyOTP",
    }

    def __init__(self) -> None:
        self._sessions: Dict[str, _EstatusSession] = {}

    def _gc(self) -> None:
        cutoff = time.time() - SESSION_TTL
        with _GC_LOCK:
            for sid in [k for k, v in self._sessions.items() if v.created_at < cutoff]:
                self._sessions.pop(sid, None)

    def _get(self, sid: str) -> _EstatusSession:
        s = self._sessions.get(sid)
        if not s:
            raise ValueError("Session expired. Please reload the captcha and start over.")
        return s

    def open(self) -> Dict[str, str]:
        self._gc()
        sess = _new_requests_session()
        r = sess.get(self.BASE, timeout=30)
        r.raise_for_status()
        hidden = _extract_hidden_fields(r.text)
        soup = BeautifulSoup(r.text, "html.parser")
        img = soup.find("img", {"id": self.FIELDS["captcha_img"]}) or \
              soup.find("img", src=re.compile(r"[Cc]aptcha"))
        if not img or not img.get("src"):
            raise RuntimeError("Estatus: captcha image not found in page.")
        cap_url = requests.compat.urljoin(self.BASE, img["src"])
        cap = sess.get(cap_url, timeout=30, headers={"Referer": self.BASE})
        cap.raise_for_status()
        sid = str(uuid.uuid4())
        self._sessions[sid] = _EstatusSession(
            session_id=sid, http=sess, created_at=time.time(), hidden=hidden,
        )
        return {"session_id": sid,
                "captcha_image": _img_to_data_url(cap.content,
                                                  cap.headers.get("Content-Type", "image/jpeg"))}

    def send_otp(self, session_id: str, email: str, captcha: str) -> Dict[str, str]:
        s = self._get(session_id)
        s.email = email.strip().lower()
        payload = dict(s.hidden)
        payload[self.FIELDS["email_input"]]   = email.strip()
        payload[self.FIELDS["captcha_input"]] = captcha.strip()
        payload["__EVENTTARGET"]   = self.FIELDS["send_otp_button"]
        payload["__EVENTARGUMENT"] = ""
        r = s.http.post(self.BASE, data=payload, timeout=30, headers={"Referer": self.BASE})
        r.raise_for_status()
        s.hidden = _extract_hidden_fields(r.text)
        if self.FIELDS["otp_input"] not in r.text and "OTP" not in r.text.upper():
            raise RuntimeError("Estatus: OTP request rejected — captcha or email wrong.")
        s.otp_sent = True
        return {"session_id": session_id, "message": "OTP sent to your email."}

    def verify_otp_and_list(self, session_id: str, otp: str) -> Dict[str, List[str]]:
        s = self._get(session_id)
        if not s.otp_sent:
            raise RuntimeError("Estatus: no OTP requested for this session.")
        payload = dict(s.hidden)
        payload[self.FIELDS["otp_input"]] = otp.strip()
        payload["__EVENTTARGET"]   = self.FIELDS["verify_button"]
        payload["__EVENTARGUMENT"] = ""
        r = s.http.post(self.BASE, data=payload, timeout=45, headers={"Referer": self.BASE})
        r.raise_for_status()
        nums = _scrape_application_numbers(r.text)
        if not nums:
            raise RuntimeError("Estatus: no applications found (OTP wrong or register empty).")
        return {"application_numbers": nums, "email": s.email}


# ════════════════════════════════════════════════════════════════════════════
# 2)  Agent eFiling portal — Playwright headless Chromium
# ════════════════════════════════════════════════════════════════════════════

@dataclass
class _AgentPWSession:
    session_id: str
    created_at: float
    user_id: str = ""


class AgentEfilingPortal:
    """
    Playwright-based scraper for:
      https://ipindiaonline.gov.in/trademarkefiling/user/frmLoginNew.aspx

    Why Playwright:
    - The login page uses JavaScript to render the captcha dynamically.
    - Simple requests.get() returns a page without the captcha <img> tag.
    - Playwright runs real headless Chromium, rendering JS fully.
    - Also handles Cloudflare-style anti-bot protection transparently.
    """

    LOGIN_URL = "https://ipindiaonline.gov.in/trademarkefiling/user/frmLoginNew.aspx"
    DASHBOARD_URLS = [
        "https://ipindiaonline.gov.in/trademarkefiling/user/frmMyApplication.aspx",
        "https://ipindiaonline.gov.in/trademarkefiling/user/frmAgentApplications.aspx",
        "https://ipindiaonline.gov.in/trademarkefiling/user/frmDashboard.aspx",
    ]
    DETAIL_URLS = [
        "https://ipindiaonline.gov.in/trademarkefiling/user/frmViewApplicationDetails.aspx?id={num}",
        "https://ipindiaonline.gov.in/trademarkefiling/user/frmTMDetails.aspx?appno={num}",
    ]

    def __init__(self) -> None:
        self._sessions:  Dict[str, _AgentPWSession] = {}
        self._pages:     Dict[str, Any] = {}   # Playwright Page objects
        self._browsers:  Dict[str, Any] = {}
        self._pws:       Dict[str, Any] = {}   # sync_playwright() instances

    def close_all(self) -> None:
        """Only one eFiling browser at a time: a new captcha closes any earlier one."""
        with _GC_LOCK:
            for sid in list(self._sessions) + list(self._pws):
                self._close_pw(sid)
                self._sessions.pop(sid, None)

    def _gc(self) -> None:
        cutoff = time.time() - AGENT_SESSION_TTL
        with _GC_LOCK:
            for sid in [k for k, v in self._sessions.items() if v.created_at < cutoff]:
                self._close_pw(sid)
                self._sessions.pop(sid, None)

    def _close_pw(self, sid: str) -> None:
        for store, action in [(self._pages, "close"), (self._browsers, "close"), (self._pws, "stop")]:
            obj = store.pop(sid, None)
            if obj:
                try:
                    getattr(obj, action)()
                except Exception:
                    pass

    def _get_page(self, sid: str):
        page = self._pages.get(sid)
        if not page:
            raise ValueError("Browser session not found. Please reload the captcha and try again.")
        return page

    # ── A: Open login page, return captcha screenshot ────────────────────────

    def open(self) -> Dict[str, str]:
        """
        Launch headless Chromium, open IP India eFiling login page,
        screenshot the CAPTCHA area, return as PNG data-URL.
        """
        self.close_all()
        ensure_memory_for_browser()
        sid = str(uuid.uuid4())

        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            raise RuntimeError(
                "Playwright not installed. "
                "Run: pip install playwright && playwright install chromium"
            )

        pw = browser = None
        try:
            pw = sync_playwright().start()
            browser = pw.chromium.launch(headless=True, args=LEAN_CHROMIUM_ARGS)
            ctx = browser.new_context(
                user_agent=UA,
                locale="en-IN",
                viewport={"width": 1024, "height": 700},
                extra_http_headers={"Accept-Language": "en-IN,en;q=0.9"},
            )
            # Hide webdriver flag
            ctx.add_init_script(
                "Object.defineProperty(navigator,'webdriver',{get:()=>undefined})"
            )
            # Fonts and media are never needed; images only until the captcha has been captured.
            state = {"captcha_done": False}

            def _route(route):
                kind = route.request.resource_type
                if kind in ("font", "media") or (kind == "image" and state["captcha_done"]):
                    return route.abort()
                return route.continue_()

            ctx.route("**/*", _route)
            page = ctx.new_page()

            logger.info("Opening IP India eFiling login page …")
            page.goto(self.LOGIN_URL, wait_until="networkidle", timeout=60000)
            time.sleep(2)  # let JS finish rendering captcha

            captcha_bytes = self._screenshot_captcha(page)
            if captcha_bytes is None:
                # Fallback: whole-page screenshot
                captcha_bytes = page.screenshot()
            state["captcha_done"] = True

            self._pws[sid]      = pw
            self._browsers[sid] = browser
            self._pages[sid]    = page
            self._sessions[sid] = _AgentPWSession(
                session_id=sid, created_at=time.time()
            )

            return {
                "session_id":    sid,
                "captcha_image": f"data:image/png;base64,"
                                 f"{base64.b64encode(captcha_bytes).decode()}",
            }

        except Exception as exc:
            logger.exception("AgentEfilingPortal.open() failed")
            self._close_pw(sid)
            # Stop what was started before it was stored, or this worker thread keeps Playwright's event loop
            # and every later attempt fails with "Sync API inside the asyncio loop".
            for obj, action in ((browser, "close"), (pw, "stop")):
                if obj is not None:
                    try:
                        getattr(obj, action)()
                    except Exception:
                        pass
            if "Executable doesn't exist" in str(exc):
                raise RuntimeError(
                    "The IP India eFiling login needs a browser that isn't installed on this server. "
                    "Use Upload list for now."
                )
            raise RuntimeError(f"Agent eFiling: could not open login page — {exc}")

    def _screenshot_captcha(self, page) -> Optional[bytes]:
        """Try multiple selectors to screenshot just the captcha image."""
        selectors = [
            "img#imgCaptcha",
            "img[src*='captcha' i]",
            "img[id*='aptcha' i]",
            "#captchaImageDiv img",
            ".captcha img",
            "img[alt*='captcha' i]",
        ]
        for sel in selectors:
            try:
                el = page.query_selector(sel)
                if el and el.is_visible():
                    logger.info("Found captcha via selector: %s", sel)
                    return el.screenshot()
            except Exception:
                continue

        # Try fetching captcha via its src URL within the browser context
        for sel in selectors:
            try:
                el = page.query_selector(sel)
                if el:
                    src = el.get_attribute("src") or ""
                    if src:
                        if not src.startswith("http"):
                            src = f"https://ipindiaonline.gov.in/{src.lstrip('/')}"
                        resp = page.request.get(src)
                        if resp.ok:
                            return resp.body()
            except Exception:
                continue

        logger.warning("Captcha element not found — using full page screenshot as fallback")
        return None

    # ── B: Submit login, scrape all pages, fetch full details ────────────────

    def login_and_list(
        self,
        session_id: str,
        user_id: str,
        password: str,
        captcha: str,
    ) -> Dict[str, Any]:
        """
        1. Fill credentials + captcha in Playwright page
        2. Click Login
        3. Auto-navigate ALL paginated pages of My Applications
        4. For each TM number, fetch full detail from IP India portal
        5. Return complete results
        """
        s    = self._sessions.get(session_id)
        page = self._pages.get(session_id)
        if not s or not page:
            raise ValueError("Session not found or expired. Please reload the captcha.")

        s.user_id = user_id.strip()

        # Pop-ups (alert/confirm) are accepted, and their text kept: Playwright dismisses them by
        # default, which cancels a confirm() on submit and hides alerts such as "Invalid Captcha".
        dialog_messages: List[str] = []

        def _on_dialog(dialog):
            try:
                if dialog.type == "alert":  # confirm questions are not errors
                    dialog_messages.append((dialog.message or "").strip())
                dialog.accept()
            except Exception:
                pass

        try:
            page.on("dialog", _on_dialog)
        except Exception:
            pass

        try:
            # ── Fill and submit login form ──────────────────────────────────
            logger.info("Filling login form for user: %s", user_id)
            self._choose_login_with(page)
            self._fill_field(page, [
                "#txtUserID", "input[name='txtUserID']",
                "input[id*='UserID' i]", "input[type='text']:first-of-type",
            ], user_id.strip())

            self._fill_field(page, [
                "#txtPassword", "input[name='txtPassword']",
                "input[type='password']", "input[id*='Password' i]",
            ], password)

            # The portal says its captcha "contains numerals and capital letters".
            filled = self._fill_field(page, [
                "#txtCaptcha", "input[name='txtCaptcha']",
                "input[id*='aptcha' i]", "input[name*='aptcha' i]", "input[placeholder*='captcha' i]",
            ], captcha.strip().upper())
            if not filled:
                self._log_login_form(page)
                raise RuntimeError("Could not find the captcha box on the IP India sign-in page. Use Upload list for now.")

            # Click login button
            clicked = False
            for sel in ["#btnLogin", "input[name='btnLogin']", "[id*='btnLogin' i]", "[name*='btnLogin' i]",
                         "input[type='submit']", "button[type='submit']", "input[type='image']",
                         "input[value*='Login' i]", "input[value*='Sign in' i]",
                         "button:has-text('Login')", "a[id*='Login' i]"]:
                try:
                    el = page.query_selector(sel)
                    if el and el.is_visible():
                        el.click()
                        clicked = True
                        break
                except Exception:
                    continue
            if not clicked:
                page.keyboard.press("Enter")

            # Wait for navigation
            try:
                page.wait_for_load_state("networkidle", timeout=30000)
            except Exception:
                pass
            time.sleep(2.5)

            current_url = page.url
            logger.info("Post-login URL: %s", current_url)

            # Still on the sign-in page means IP India did not accept the sign-in.
            if "frmloginnew" in current_url.lower() or "/login" in current_url.lower():
                self._log_login_form(page)
                reason = next((m for m in dialog_messages if m), "") or self._login_error_text(page)
                logger.info("eFiling sign-in not accepted (clicked=%s, dialogs=%s, message=%r)",
                            clicked, len(dialog_messages), reason[:200])
                if reason:
                    raise RuntimeError(f"IP India did not accept the sign-in: {reason[:200]}")
                raise RuntimeError(
                    "IP India did not accept the sign-in and stayed on its login page. "
                    "Check the user ID and password, and type the captcha exactly as shown "
                    "(numbers and capital letters), using a fresh captcha."
                )

            # ── Scrape all application numbers ──────────────────────────────
            # Only an "Application No" column counts; the welcome page first, then the
            # read-only list pages its own menu links to.
            self._describe_page(page, "after sign-in")
            # The agent's filings are listed under Form History → "Filed Applications", searched by receipt date.
            history = self._read_form_history(page)
            if history["numbers"]:
                logger.info("Found %d application numbers in Form History for agent %s",
                            len(history["numbers"]), user_id)
                return {
                    "application_numbers": history["numbers"],
                    "full_details":        history["details"],
                    "user_id":             s.user_id,
                    "total_found":         len(history["numbers"]),
                    "complete":            history["complete"],
                }
            all_nums = self._scrape_all_pages(page, strict=True)
            if not all_nums:
                all_nums = self._discover_and_scrape(page)

            if not all_nums:
                logger.info("eFiling signed in at %s but no application list was found", page.url)
                raise RuntimeError(
                    "Signed in to IP India, but no applications were found on the agent's pages. "
                    "Use Upload list with the eFiling history export for now."
                )

            logger.info("Found %d application numbers for agent %s", len(all_nums), user_id)

            # ── Fetch full details for each number ──────────────────────────
            full_details = self._fetch_all_details(page, all_nums)

            return {
                "application_numbers": all_nums,
                "full_details":        full_details,
                "user_id":             s.user_id,
                "total_found":         len(all_nums),
            }

        except RuntimeError:
            raise
        except Exception as exc:
            logger.exception("login_and_list failed")
            raise RuntimeError(f"Agent eFiling error: {exc}")
        finally:
            self._close_pw(session_id)
            self._sessions.pop(session_id, None)

    HISTORY_URL = "https://ipindiaonline.gov.in/trademarkefiling/online/frmFormFilingHistory.aspx"
    HISTORY_SECONDS = 150   # time allowed for reading the filing history before returning what was found

    def _set_receipt_dates(self, page, start: str, end: str) -> bool:
        """Fill the From/To receipt-date boxes (dd/mm/yyyy); they may be read-only date pickers."""
        boxes = []
        try:
            for b in page.query_selector_all("input"):
                key = (b.get_attribute("id") or "") + " " + (b.get_attribute("name") or "")
                kind = (b.get_attribute("type") or "text").lower()
                if kind in ("text", "date", "") and b.is_visible() and re.search(r"date|from|to", key, re.I):
                    boxes.append(b)
        except Exception:
            return False
        if len(boxes) < 2:
            return False
        for box, value in ((boxes[0], start), (boxes[1], end)):
            try:
                box.evaluate(
                    "(el, v) => { el.removeAttribute('readonly'); el.value = v;"
                    " el.dispatchEvent(new Event('input', {bubbles: true}));"
                    " el.dispatchEvent(new Event('change', {bubbles: true})); }", value)
            except Exception:
                return False
        return True

    def _press_submit(self, page) -> bool:
        for sel in ["input[type='submit']", "input[type='button']", "button"]:
            for btn in page.query_selector_all(sel):
                try:
                    label = ((btn.get_attribute("value") or "") + " " + (btn.inner_text() or "")).strip().lower()
                except Exception:
                    continue
                if btn.is_visible() and re.search(r"submit|search|show|view|go\b", label) \
                        and not re.search(r"pay|sign|delete|discard|save|upload|logout", label):
                    try:
                        btn.click(timeout=8000)
                        page.wait_for_load_state("networkidle", timeout=45000)
                    except Exception:
                        pass
                    time.sleep(0.8)
                    return True
        return False

    def _history_pages(self, page, deadline: float, rows: Dict[str, Dict[str, Any]],
                       refs: Dict[str, Dict[str, Any]]) -> bool:
        """Read every page of the history grid currently shown. Returns False if time ran out."""
        visited = set()
        for _ in range(400):
            html = page.content()
            found, extra_refs = _parse_history_page(html)
            for no, det in found.items():
                rows.setdefault(no, det)
            for no, ref in extra_refs.items():
                cur = refs.setdefault(no, {"forms": [], "date": "", "reply_date": ""})
                cur["forms"] = list(dict.fromkeys(cur["forms"] + ref["forms"]))
                cur["date"] = max(cur["date"], ref["date"])
                cur["reply_date"] = max(cur["reply_date"], ref["reply_date"])
            _, grid_id, page_args = _parse_gridview_page(html)
            nxt = next((a for a in page_args if a not in visited), None)
            if not nxt:
                return True
            if time.time() > deadline:
                return False
            visited.add(nxt)
            ok = self._aspnet_postback(page, grid_id, nxt) if grid_id else self._click_pager_link(page, nxt)
            if not ok:
                return True
            try:
                page.wait_for_load_state("networkidle", timeout=30000)
            except Exception:
                pass
            time.sleep(0.5)
        return True

    def _read_form_history(self, page) -> Dict[str, Any]:
        """Form History → Filed Applications: search by receipt date and read the grid.

        Tries the whole period at once; if the portal returns nothing (some limit the range), it searches
        one year at a time, newest first. Applications come from TM-A / APPLICATION rows, plus the
        applications later forms refer to; transaction numbers are never taken."""
        from datetime import date
        out = {"numbers": [], "details": [], "complete": True}
        try:
            page.goto(self.HISTORY_URL, wait_until="networkidle", timeout=30000)
        except Exception as exc:
            logger.info("Form History did not open: %s", exc)
            return out
        self._describe_page(page, "Form History")
        if "error" in page.url.lower() or not self._set_receipt_dates(page, "01/01/2000", "01/01/2000"):
            logger.info("Form History page has no receipt-date boxes (%s)", page.url)
            return out

        deadline = time.time() + self.HISTORY_SECONDS
        rows: Dict[str, Dict[str, Any]] = {}
        refs: Dict[str, Dict[str, Any]] = {}
        today = date.today()

        def search(start: date, end: date) -> bool:
            self._set_receipt_dates(page, start.strftime("%d/%m/%Y"), end.strftime("%d/%m/%Y"))
            self._press_submit(page)
            before = len(rows)
            done = self._history_pages(page, deadline, rows, refs)
            logger.info("Form History %s → %s: +%d applications (total %d)",
                        start.isoformat(), end.isoformat(), len(rows) - before, len(rows))
            return done

        complete = search(date(2000, 1, 1), today)
        if not rows:
            self._describe_page(page, "Form History (whole period)")
            complete = True
            for year in range(today.year, 1999, -1):
                if time.time() > deadline:
                    complete = False
                    break
                end = today if year == today.year else date(year, 12, 31)
                if not search(date(year, 1, 1), end):
                    complete = False
                    break
        details = history_details(rows, refs)
        numbers = [d["application_number"] for d in details]
        out.update(numbers=numbers, details=details, complete=complete)
        if not complete:
            logger.info("Form History: time budget used; returning %d applications found so far", len(numbers))
        return out

    # Menu entries that only show lists. Anything that files, pays, signs or deletes is skipped.
    _LIST_WORDS = (
        ("filed application", 10), ("my application", 10), ("filed form", 9), ("application status", 8),
        ("view application", 8), ("application history", 8), ("history", 6), ("filed", 5),
        ("status", 4), ("view details", 4), ("applications", 3), ("report", 2),
    )
    _NEVER_WORDS = (
        "logout", "log out", "sign out", "new application", "new form", "file tm", "form filing", "draft",
        "discard", "delete", "remove", "make payment", "pay now", "pending transaction", "verify",
        "change password", "profile", "digital signature", "renew dsc", "upload", "sign document",
        "esign", "help", "manual", "faq", "download", "home", "contact",
    )

    def _describe_page(self, page, label: str) -> None:
        """Log the page address, title and table headings (no row data) for diagnosis."""
        try:
            info = page.evaluate(
                """() => ({
                    title: document.title,
                    tables: [...document.querySelectorAll('table')].filter(t => t.rows.length > 1).slice(0, 8)
                      .map(t => (t.id || '-') + ':' + t.rows.length + ':' +
                           [...(t.rows[0] ? t.rows[0].cells : [])].map(c => (c.innerText || '').trim().slice(0, 24)).join('/')),
                    dates: [...document.querySelectorAll('input')].filter(i => /date|from|to/i.test(i.id + i.name) && i.offsetParent).map(i => i.id || i.name).slice(0, 6),
                })"""
            )
            logger.info("eFiling page (%s): %s | title=%r | tables=%s | date fields=%s",
                        label, page.url, info.get("title"), info.get("tables"), info.get("dates"))
        except Exception as exc:
            logger.debug("describe page failed: %s", exc)

    def _menu_links(self, page) -> List[Dict[str, str]]:
        try:
            links = page.eval_on_selector_all(
                "a",
                "els => els.map(a => ({t: (a.innerText || a.textContent || '').replace(/\\s+/g, ' ').trim(), "
                "h: a.getAttribute('href') || '', o: a.getAttribute('onclick') || ''}))",
            )
        except Exception:
            return []
        out, seen = [], set()
        for link in links:
            text, href = (link.get("t") or "")[:80], link.get("h") or ""
            key = (text.lower(), href)
            if not text or key in seen or href.startswith("mailto:"):
                continue
            seen.add(key)
            out.append({"text": text, "href": href, "onclick": link.get("o") or ""})
        return out

    def _rank_list_links(self, links: List[Dict[str, str]]) -> List[Dict[str, str]]:
        ranked = []
        for link in links:
            low = link["text"].lower()
            if any(w in low for w in self._NEVER_WORDS) and "history" not in low:
                continue
            score = max((pts for word, pts in self._LIST_WORDS if word in low), default=0)
            if "payment" in low and "history" not in low:
                score = 0
            if score:
                ranked.append((score, link))
        ranked.sort(key=lambda pair: -pair[0])
        return [link for _, link in ranked]

    def _open_link(self, page, link: Dict[str, str]) -> bool:
        from urllib.parse import urljoin
        href = link["href"]
        try:
            if href.lower().startswith("javascript:"):
                m = _DOPOSTBACK_RE.search(href)
                if not m:
                    return False
                if not self._aspnet_postback(page, m.group(1), m.group(2)):
                    return False
            elif href and href != "#":
                page.goto(urljoin(page.url, href), wait_until="networkidle", timeout=25000)
            else:
                page.get_by_text(link["text"], exact=True).first.click(timeout=8000)
            try:
                page.wait_for_load_state("networkidle", timeout=20000)
            except Exception:
                pass
            time.sleep(1.0)
            return True
        except Exception as exc:
            logger.info("eFiling menu %r did not open: %s", link["text"], exc)
            return False

    def _search_wide_range(self, page) -> bool:
        """If the list page wants a date range, ask for everything since 2000 and press its search button."""
        from datetime import date
        try:
            boxes = [b for b in page.query_selector_all("input[type='text'], input[type='date'], input:not([type])")
                     if b.is_visible() and re.search(r"date|from|to", (b.get_attribute("id") or "") + (b.get_attribute("name") or ""), re.I)]
        except Exception:
            boxes = []
        if not boxes:
            return False
        today = date.today()
        for i, box in enumerate(boxes[:2]):
            kind = (box.get_attribute("type") or "").lower()
            value = (f"2000-01-01" if i == 0 else today.isoformat()) if kind == "date" else \
                    ("01/01/2000" if i == 0 else today.strftime("%d/%m/%Y"))
            try:
                box.fill(value)
                box.dispatch_event("change")
            except Exception:
                pass
        for sel in ["input[type='submit']", "input[type='button']", "button"]:
            for btn in page.query_selector_all(sel):
                label = ((btn.get_attribute("value") or "") + " " + (btn.inner_text() or "")).strip().lower()
                if btn.is_visible() and re.search(r"search|show|view|go\b|get|find|submit", label) \
                        and not re.search(r"pay|sign|delete|discard|save|upload|file|logout", label):
                    try:
                        btn.click(timeout=8000)
                        page.wait_for_load_state("networkidle", timeout=30000)
                    except Exception:
                        pass
                    time.sleep(1.0)
                    logger.info("eFiling list searched with a wide date range (%r)", label[:30])
                    return True
        return False

    def _discover_and_scrape(self, page) -> List[str]:
        home = page.url
        links = self._menu_links(page)
        logger.info("eFiling menu after sign-in: %s",
                    [f"{l['text']} -> {l['href'][:70]}" for l in links[:60]])
        for link in self._rank_list_links(links)[:6]:
            if page.url != home:
                try:
                    page.goto(home, wait_until="networkidle", timeout=25000)
                except Exception:
                    pass
            if not self._open_link(page, link):
                continue
            self._describe_page(page, link["text"])
            nums = self._scrape_all_pages(page, strict=True)
            if not nums and self._search_wide_range(page):
                self._describe_page(page, link["text"] + " (searched)")
                nums = self._scrape_all_pages(page, strict=True)
            if nums:
                logger.info("eFiling: %d application numbers from %r", len(nums), link["text"])
                return nums
        return []

    def _choose_login_with(self, page) -> None:
        """Set the "Login With" choice to User ID when nothing usable is selected."""
        try:
            for sel in page.query_selector_all("select"):
                if not sel.is_visible():
                    continue
                options = sel.eval_on_selector_all(
                    "option", "els => els.map(o => ({v: o.value, t: (o.textContent || '').trim(), s: o.selected}))"
                )
                chosen = next((o for o in options if o["s"]), None)
                if chosen and chosen["v"] not in ("", "0", "-1") and "select" not in chosen["t"].lower():
                    continue
                target = next((o for o in options if "user" in o["t"].lower()), None) or next(
                    (o for o in options if o["v"] not in ("", "0", "-1")), None
                )
                if target:
                    sel.select_option(value=target["v"])
                    logger.info("eFiling 'Login With' set to %r", target["t"])
        except Exception as exc:
            logger.debug("Login With choice not set: %s", exc)

    def _log_login_form(self, page) -> None:
        """Log the sign-in form's field names and types (never values) to show selector mismatches."""
        try:
            fields = page.eval_on_selector_all(
                "input, select, button, a[onclick], a[href*='doPostBack']",
                "els => els.filter(e => e.offsetParent !== null).slice(0, 30).map(e => "
                "[e.tagName.toLowerCase(), e.type || '', e.id || '', e.name || '', "
                "(e.type === 'password' ? '' : (e.value || e.textContent || '')).trim().slice(0, 30)].join('|'))",
            )
            logger.info("eFiling login form fields: %s", fields)
        except Exception as exc:
            logger.debug("Could not read login form: %s", exc)

    def _login_error_text(self, page) -> str:
        """The portal's own error line on the sign-in page, if it shows one."""
        for sel in ["[id*='lblMsg' i]", "[id*='lblError' i]", "[id*='Error' i]", "[id*='Msg' i]",
                    ".error", ".alert-danger", ".text-danger", "span[style*='red' i]", "font[color*='red' i]"]:
            try:
                for el in page.query_selector_all(sel):
                    text = (el.inner_text() or "").strip()
                    if text and el.is_visible() and len(text) < 300:
                        return text
            except Exception:
                continue
        try:
            body = page.inner_text("body")
        except Exception:
            return ""
        for line in body.splitlines():
            low = line.strip().lower()
            if any(k in low for k in ("invalid", "incorrect", "wrong", "not match", "expired", "locked", "blocked")):
                return line.strip()[:200]
        return ""

    def _fill_field(self, page, selectors: List[str], value: str) -> bool:
        for sel in selectors:
            try:
                el = page.query_selector(sel)
                if el and el.is_visible():
                    el.fill(value)  # fill() clears the field first (ElementHandle has no triple_click)
                    try:
                        el.dispatch_event("change")
                        el.dispatch_event("blur")
                    except Exception:
                        pass
                    return True
            except Exception:
                continue
        return False


    # ── ASP.NET GridView pagination ─────────────────────────────────────────

    def _scrape_all_pages(self, page, skip_first: bool = False, strict: bool = False) -> List[str]:
        """
        Paginate through an ASP.NET WebForms GridView and collect all
        TM application numbers.

        ASP.NET GridView pagination works via __doPostBack, not normal
        href navigation.  Each "page" link looks like:
          <a href="javascript:__doPostBack('ctl00$ContentPlaceHolder1$GridView1','Page$3')">3</a>
        Clicking it submits a hidden form with __EVENTTARGET set to the
        GridView's control ID and __EVENTARGUMENT set to "Page$N".

        Strategy:
          1. Parse the current page HTML with BeautifulSoup to find the
             GridView's pager row and extract all page-link arguments.
          2. For each page, POST the __doPostBack payload directly via
             Playwright's evaluate() so we don't depend on link text.
          3. After each POST wait for networkidle, then parse again.
          4. Stop when we've visited every page number in the pager.
        """
        all_nums: List[str] = []
        seen:     set       = set()
        visited_args:  set  = set()   # "Page$N" args we've already submitted

        # We iterate up to 200 pages as a hard safety cap
        for iteration in range(200):
            html = page.content()

            # ── Parse rows from the GridView on the current page ────────────
            new_nums, grid_id, page_args = _parse_gridview_page(html, strict=strict)
            if strict and not new_nums and iteration == 0:
                break
            for n in new_nums:
                if n not in seen:
                    seen.add(n)
                    all_nums.append(n)

            logger.info(
                "GridView page %d: +%d rows (total %d), pager args=%s",
                iteration + 1, len(new_nums), len(all_nums), page_args,
            )

            # ── Find an unvisited page to go to next ─────────────────────
            next_arg = None
            for arg in page_args:
                if arg not in visited_args:
                    next_arg = arg
                    break

            if not next_arg:
                logger.info("No more GridView pages — done after %d iterations.", iteration + 1)
                break

            visited_args.add(next_arg)

            # ── Trigger ASP.NET postback for the next page ────────────────
            if grid_id:
                ok = self._aspnet_postback(page, grid_id, next_arg)
            else:
                # Fallback: click the rendered link text in the pager row
                ok = self._click_pager_link(page, next_arg)

            if not ok:
                logger.warning("Could not navigate to GridView page arg=%s — stopping.", next_arg)
                break

            try:
                page.wait_for_load_state("networkidle", timeout=20000)
            except Exception:
                pass
            time.sleep(0.8)

        return all_nums

    def _aspnet_postback(self, page, event_target: str, event_argument: str) -> bool:
        """
        Trigger an ASP.NET __doPostBack by injecting a JS call.
        This is more reliable than clicking rendered link text because:
        - The pager may render as "..." ellipsis for distant pages.
        - Link text varies by GridView AllowCustomPaging config.
        - __doPostBack is always present on WebForms pages.
        """
        try:
            page.evaluate(
                f"__doPostBack({event_target!r}, {event_argument!r})"
            )
            return True
        except Exception as e:
            logger.debug("__doPostBack inject failed: %s", e)
            return False

    def _click_pager_link(self, page, event_argument: str) -> bool:
        """
        Fallback: find and click the pager <a> whose href contains
        the target event_argument string.
        """
        # event_argument is like "Page$3"; the link text is usually "3"
        page_num = event_argument.split("$")[-1]
        for sel in [
            f"a:has-text('{page_num}')",
            f"a[href*='Page${page_num}']",
            f"a[href*='{event_argument}']",
            "a:has-text('Next')",
            "a:has-text('>')",
            "a:has-text('\u00bb')",
        ]:
            try:
                el = page.query_selector(sel)
                if el and el.is_visible() and el.is_enabled():
                    el.click()
                    return True
            except Exception:
                continue
        return False

    def _fetch_all_details(self, page, app_numbers: List[str]) -> List[Dict[str, Any]]:
        """Fetch full trademark details for each application number — for DETAIL_FETCH_SECONDS at most, so the
        browser is closed quickly; the rest are filled in afterwards from TradeMarx / the public record."""
        results = []
        total = len(app_numbers)
        deadline = time.time() + DETAIL_FETCH_SECONDS
        for idx, num in enumerate(app_numbers, 1):
            if time.time() > deadline:
                logger.info("eFiling details: time budget used after %d/%d; the rest come later", idx - 1, total)
                break
            logger.info("Fetching details %d/%d: %s", idx, total, num)
            try:
                detail = self._fetch_one_detail(page, num)
                results.append(detail)
            except Exception as e:
                logger.warning("Detail fetch failed for %s: %s", num, e)
                results.append({"application_number": num, "error": str(e)})
            time.sleep(0.4)
        return results

    def _fetch_one_detail(self, page, app_number: str) -> Dict[str, Any]:
        """Fetch detail for a single trademark from IP India portal."""
        # Try the authenticated detail pages first
        for pattern in self.DETAIL_URLS:
            url = pattern.format(num=app_number)
            try:
                page.goto(url, wait_until="domcontentloaded", timeout=20000)
                time.sleep(0.8)
                html = page.content()
                if len(html) < 300:
                    continue
                parsed = _parse_detail_page(html, app_number)
                if parsed.get("word_mark") or parsed.get("tm_status"):
                    parsed["source"]     = "agent_efiling_portal"
                    parsed["detail_url"] = url
                    return parsed
            except Exception as e:
                logger.debug("Detail URL %s: %s", url, e)

        # Fallback: public TMR search
        try:
            detail = _public_tmr_search(app_number)
            if detail:
                detail["source"] = "tmr_public_search"
                return detail
        except Exception as e:
            logger.debug("TMR public search fallback for %s: %s", app_number, e)

        return {"application_number": app_number, "source": "agent_efiling"}




# ════════════════════════════════════════════════════════════════════════════
# ASP.NET GridView page parser
# ════════════════════════════════════════════════════════════════════════════

# Matches: __doPostBack('ctl00$...$GridView1','Page$3')
_DOPOSTBACK_RE  = re.compile(
    r"""__doPostBack\s*\(\s*['"]([^'"]+)['"]\s*,\s*['"]([^'"]+)['"]\s*\)"""
)
# Matches IP India 6-10 digit application numbers
_APP_NUM_RE     = re.compile(r"\b(\d{6,10})\b")


def _parse_gridview_page(html: str, strict: bool = False):
    """
    Parse one page of an ASP.NET GridView and return:
      (app_numbers, grid_control_id, pager_page_args)

    app_numbers     – list of TM application numbers found in data rows
    grid_control_id – the full ASP.NET control ID, e.g.
                      "ctl00$ContentPlaceHolder1$GridView1"
                      (used as __EVENTTARGET in postbacks)
    pager_page_args – ordered list of "Page$N" strings from the pager row,
                      preserving document order so we always step forward

    How ASP.NET GridView renders:
      <table id="ctl00_ContentPlaceHolder1_GridView1">
        <tr>  ← header row (th cells)
        <tr>  ← data row 1 (td cells)
        ...
        <tr>  ← data row N
        <tr>  ← pager row: contains <td colspan=N><table><tr><td>1</td><td><a ...>2</a></td>...
      </table>

    The pager row <a> tags have href="javascript:__doPostBack('...','Page$N')".
    The currently active page is a plain <span> or <td> with no link.
    """
    soup = BeautifulSoup(html, "html.parser")
    app_numbers:    List[str] = []
    grid_control_id: str      = ""
    pager_page_args: List[str] = []

    # ── Find the GridView table ───────────────────────────────────────────
    # IP India uses id="ctl00_ContentPlaceHolder1_GridView1" (underscores in HTML)
    grid_table = None
    for tbl in soup.find_all("table"):
        tbl_id = (tbl.get("id") or "").lower()
        if "gridview" in tbl_id or "gvapplication" in tbl_id or "gvtm" in tbl_id:
            grid_table = tbl
            # Convert HTML id underscores back to $ for postback
            grid_control_id = (tbl.get("id") or "").replace("_", "$", 3)
            break

    # Fallback: find any table that has application-number-like column headers
    if not grid_table:
        for tbl in soup.find_all("table"):
            headers = [th.get_text(" ", strip=True).lower() for th in tbl.find_all("th")]
            if any("application" in h or "app no" in h or "tm no" in h for h in headers):
                grid_table = tbl
                break

    if not grid_table:
        if strict:
            return [], grid_control_id, []
        # Last resort: scan all tables for 6-10 digit patterns in rows
        return _fallback_number_scan(html), grid_control_id, []

    rows = grid_table.find_all("tr")
    if not rows:
        return [], grid_control_id, []

    # ── Identify header and pager rows ───────────────────────────────────
    # Header row: first row with <th> elements
    # Pager row:  last row that contains __doPostBack links
    header_row = None
    pager_row  = None
    data_rows  = []

    for row in rows:
        row_html = str(row)
        if "__doPostBack" in row_html and ("Page$" in row_html or "page$" in row_html):
            pager_row = row
        elif row.find("th"):
            header_row = row
        else:
            cells = row.find_all("td")
            if cells:
                data_rows.append(row)

    # ── Parse pager row to get page args ─────────────────────────────────
    if pager_row:
        for a in pager_row.find_all("a", href=True):
            href = a["href"]
            m = _DOPOSTBACK_RE.search(href)
            if m:
                arg = m.group(2)           # e.g. "Page$3"
                if arg.startswith("Page$") and arg not in pager_page_args:
                    pager_page_args.append(arg)
                    if not grid_control_id:
                        grid_control_id = m.group(1)  # e.g. "ctl00$...$GridView1"

    if header_row is None and strict and data_rows:
        header_row = data_rows.pop(0)  # some grids render the heading row with <td>

    # ── Determine which column holds the application number ───────────────
    app_col_idx: Optional[int] = None
    if header_row:
        headers = [_clean(th.get_text()) for th in header_row.find_all(["th", "td"])]
        for i, h in enumerate(headers):
            hl = h.lower()
            if any(kw in hl for kw in ["application no", "app no", "tm no", "appl no", "application num",
                                         "application number", "tm number", "tm application"]):
                app_col_idx = i
                break

    # ── Extract application numbers from data rows ────────────────────────
    seen_in_page: set = set()
    for row in data_rows:
        # Skip sub-header rows (all cells are th or bold)
        if row.find("th") and not row.find("td"):
            continue

        cells = row.find_all("td")
        if not cells:
            continue

        candidates: List[str] = []

        if strict and app_col_idx is None:
            break  # no "Application No" column: never guess (transaction numbers look the same)
        if app_col_idx is not None and app_col_idx < len(cells):
            # Prefer the known application-number column
            cell_text = _clean(cells[app_col_idx].get_text())
            candidates = _APP_NUM_RE.findall(cell_text)
        else:
            # Scan every cell for 6-10 digit numbers
            for cell in cells:
                text = _clean(cell.get_text())
                candidates.extend(_APP_NUM_RE.findall(text))

        for num in candidates:
            if num not in seen_in_page:
                seen_in_page.add(num)
                app_numbers.append(num)

    logger.debug(
        "_parse_gridview_page: %d app numbers, grid_id=%r, pager_args=%s",
        len(app_numbers), grid_control_id, pager_page_args,
    )
    return app_numbers, grid_control_id, pager_page_args


_FORM_CODE_RE = re.compile(r"^(TM|MIS|SCH)[-A-Z0-9]*$", re.I)
_DDMMYYYY_RE = re.compile(r"^(\d{1,2})[/-](\d{1,2})[/-](\d{4})")


def _iso_date(text: str) -> str:
    m = _DDMMYYYY_RE.match(text or "")
    return f"{m.group(3)}-{int(m.group(2)):02d}-{int(m.group(1)):02d}" if m else (text or "")


def _parse_history_page(html: str):
    """Rows of the eFiling Form History grid: Sr | Form | Transaction no | Application no | Class | Date |
    APPLICATION/Other Forms | Related application | Status (the same columns as its Excel export).

    Returns ({application_number: details} for TM-A / APPLICATION rows,
             {related application number: {"forms": [...], "date": latest ISO date of a form referring to it}})."""
    soup = BeautifulSoup(html, "html.parser")
    found: Dict[str, Dict[str, Any]] = {}
    refs: Dict[str, Dict[str, Any]] = {}
    for tbl in soup.find_all("table"):
        rows = tbl.find_all("tr", recursive=False) or tbl.find_all("tr")
        head = None
        for row in rows:
            cells = [_clean(c.get_text(" ")) for c in row.find_all(["td", "th"], recursive=False)]
            if len(cells) < 8:
                continue
            low = [c.lower() for c in cells]
            if head is None and any("application" in c for c in low) and any("form" in c for c in low):
                head = low
                continue
            # Column positions: from the heading when it names them, else the export's layout.
            def col(words, default, avoid=()):
                if head:
                    for i, h in enumerate(head):
                        if any(w in h for w in words) and not any(a in h for a in avoid):
                            return i
                return default
            i_form = col(("form",), 1, ("other",))
            i_app = col(("application no", "application number", "app no", "appl"), 3, ("related", "other", "type"))
            i_cls = col(("class",), 4)
            i_date = col(("date",), 5)
            i_kind = col(("other form", "type", "application/"), 6)
            i_rel = col(("related", "ref"), 7)
            i_status = col(("status",), 8)
            if max(i_form, i_app) >= len(cells) or not _FORM_CODE_RE.match(cells[i_form] or ""):
                continue
            app = cells[i_app].replace(" ", "")
            if not re.fullmatch(r"\d{5,9}", app or ""):
                continue
            kind = cells[i_kind].upper() if i_kind < len(cells) else ""
            if cells[i_form].upper() == "TM-A" or kind == "APPLICATION":
                found.setdefault(app, {
                    "application_number": app,
                    "class_number": cells[i_cls] if i_cls < len(cells) else "",
                    "filing_date": _iso_date(cells[i_date]) if i_date < len(cells) else "",
                    "tm_status": cells[i_status] if i_status < len(cells) else "",
                    "scrape_source": "ipindia-efiling",
                })
            rel = cells[i_rel].replace(" ", "") if i_rel < len(cells) else ""
            if re.fullmatch(r"\d{5,9}", rel or ""):
                ref = refs.setdefault(rel, {"forms": [], "date": "", "reply_date": ""})
                form = cells[i_form].upper()
                when = _iso_date(cells[i_date]) if i_date < len(cells) else ""
                if form not in ref["forms"]:
                    ref["forms"].append(form)
                ref["date"] = max(ref["date"], when)
                if form == "MIS-R":  # reply to an examination report (rule 33(4))
                    ref["reply_date"] = max(ref["reply_date"], when)
    return found, refs


def history_details(own: Dict[str, Dict[str, Any]], refs: Dict[str, Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Import rows from Form History: TM-A applications are the agent's own; a number only other forms refer to
    is own too, unless a TM-O (opposition / rectification) refers to it — then it is someone else's mark in an
    opposition matter. MIS-R rows record the reply to the examination report."""
    out = []
    for no, det in own.items():
        row = {**det, "relation": "own"}
        ref = refs.get(no)
        if ref:
            row["ref_forms"] = ref["forms"]
            if ref.get("reply_date"):
                row.update(exam_reply_date=ref["reply_date"], exam_reply_form="MIS-R")
        out.append(row)
    for no, ref in refs.items():
        if no in own:
            continue
        row = {"application_number": no, "ref_forms": ref["forms"],
               "relation": "opposition" if "TM-O" in ref["forms"] else "own", "scrape_source": "ipindia-efiling"}
        if ref.get("reply_date"):
            row.update(exam_reply_date=ref["reply_date"], exam_reply_form="MIS-R")
        out.append(row)
    return out


def _fallback_number_scan(html: str) -> List[str]:
    """
    Last-resort scan: look for 6-10 digit numbers anywhere in the page
    that appear inside table cells.  Deduplicates and returns in order.
    """
    soup = BeautifulSoup(html, "html.parser")
    seen, out = set(), []
    for td in soup.find_all(["td", "a"]):
        for m in _APP_NUM_RE.findall(_clean(td.get_text())):
            if m not in seen:
                seen.add(m)
                out.append(m)
    return out


# ════════════════════════════════════════════════════════════════════════════
# IP India detail page parser (works for both agent portal and public search)
# ════════════════════════════════════════════════════════════════════════════

def _parse_detail_page(html: str, app_number: str) -> Dict[str, Any]:
    """
    Parse an IP India trademark detail page and extract all available fields.
    Handles both table-row layouts and label/value element pairs.
    """
    soup = BeautifulSoup(html, "html.parser")
    result: Dict[str, Any] = {"application_number": app_number}

    # Build a flat key→value map from all table rows
    kv: Dict[str, str] = {}
    for tr in soup.find_all("tr"):
        cells = tr.find_all(["td", "th"])
        if len(cells) >= 2:
            k = _clean(cells[0].get_text()).lower().strip(": ")
            v = _clean(cells[1].get_text())
            if k and v:
                kv[k] = v

    # Also scan label/span pairs
    for lbl in soup.find_all(["label", "strong", "b", "th"]):
        txt = _clean(lbl.get_text())
        if txt and len(txt) < 80:
            sib = lbl.find_next_sibling()
            if sib:
                v = _clean(sib.get_text())
                if v and len(v) < 500:
                    kv[txt.lower().strip(": ")] = v

    def g(*keys: str) -> str:
        for k in keys:
            if k in kv:
                return kv[k]
            for kk, vv in kv.items():
                if k in kk:
                    return vv
        return ""

    result["application_number"]  = g("application number", "app no", "application no") or app_number
    result["word_mark"]           = g("trade mark", "trademark", "mark", "word mark", "brand name")
    result["tm_status"]           = _normalise_status(g("status", "tm status", "current status", "application status"))
    result["class_number"]        = g("class", "class no", "class number", "nice class")
    result["filing_date"]         = g("filing date", "date of application", "application date")
    result["registration_date"]   = g("registration date", "date of registration")
    result["valid_upto"]          = g("valid upto", "valid up to", "expiry date", "renewal date", "date of expiry")
    result["proprietor"]          = g("proprietor", "applicant name", "applicant", "owner")
    result["goods_and_services"]  = g("goods and services", "goods/services", "description", "specification")
    result["address"]             = g("address", "applicant address", "correspondence address")
    result["attorney"]            = g("agent", "attorney", "authorised agent", "trade mark agent")
    result["attorney_code"]       = g("agent code", "attorney code", "agent no")

    # Trademark image
    for img in soup.find_all("img"):
        src = img.get("src", "")
        alt = (img.get("alt", "") or "").lower()
        if "trademark" in alt or "mark" in alt or "logo" in alt or "TM" in src:
            if src and not src.endswith((".ico", ".gif")):
                if not src.startswith("http"):
                    src = f"https://ipindiaonline.gov.in/{src.lstrip('/')}"
                result["trademark_image_url"] = src
                break

    # Document links
    docs = []
    for a in soup.find_all("a", href=True):
        href = a["href"]
        if any(ext in href.lower() for ext in [".pdf", ".doc", "download", "document"]):
            if not href.startswith("http"):
                href = f"https://ipindiaonline.gov.in/{href.lstrip('/')}"
            docs.append({"name": _clean(a.get_text()) or "Document", "url": href})
    if docs:
        result["documents"] = docs

    return result


def _public_tmr_search(app_number: str) -> Optional[Dict[str, Any]]:
    """Fallback: use IP India public TMR search to get trademark details."""
    TMR_MAIN   = "https://tmrsearch.ipindia.gov.in/tmrpublicsearch/frmmain.aspx"
    TMR_SEARCH = "https://tmrsearch.ipindia.gov.in/tmrpublicsearch/tmsearch.aspx"
    sess = _new_requests_session()
    try:
        r = sess.get(TMR_MAIN, timeout=20)
        r.raise_for_status()
        hidden = _extract_hidden_fields(r.text)
        payload = {
            **hidden,
            "__EVENTTARGET": "", "__EVENTARGUMENT": "",
            "ctl00$ContentPlaceHolder1$RadioButton1":     "rdApplicationNumber",
            "ctl00$ContentPlaceHolder1$txtApplicationNo": app_number,
            "ctl00$ContentPlaceHolder1$btnSearch":        "Search",
        }
        r2 = sess.post(TMR_SEARCH, data=payload, timeout=30, headers={"Referer": TMR_MAIN})
        r2.raise_for_status()
        result = _parse_detail_page(r2.text, app_number)
        return result if (result.get("word_mark") or result.get("tm_status")) else None
    except Exception as e:
        logger.debug("Public TMR search for %s: %s", app_number, e)
        return None


# ── Singleton instances ──────────────────────────────────────────────────────
estatus_portal       = EstatusPortal()
agent_efiling_portal = AgentEfilingPortal()
