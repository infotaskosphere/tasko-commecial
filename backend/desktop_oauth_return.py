"""Connecting Google / Microsoft from the OneNexa computer software returns to the software, not to the website.

Google does not allow its sign-in inside an app window, so the software opens it in the person's browser - where the
flow used to end on onenexa.in, asking them to sign in again. The software's "connect" request carries ?desktop=1; the
`state` of the sign-in address it gets back is remembered here, and when the provider calls back with that state the
final redirect goes to /desktop-return, which hands over to the software. Browser connections are not touched.

One place for every connect flow (Gmail, Drive, Outlook, mail senders). Kept in memory: the server is one process, and
a state lost to a restart only means the old behaviour for that one connection.
"""
import json
import time
from urllib.parse import parse_qs, urlencode, urlsplit

_TTL = 30 * 60
_states: dict = {}          # state -> expiry


def _state_of(url: str) -> str:
    return (parse_qs(urlsplit(url).query).get("state") or [""])[0]


def remember(auth_url: str) -> None:
    now = time.time()
    for k in [k for k, v in _states.items() if v < now]:
        _states.pop(k, None)
    state = _state_of(auth_url)
    if state and len(_states) < 500:
        _states[state] = now + _TTL


def desktop_location(location: str) -> str:
    """https://onenexa.in/settings/email?x=1 -> https://onenexa.in/desktop-return?next=/settings/email?x=1"""
    u = urlsplit(location)
    if not u.scheme or not u.netloc:
        return location
    path = (u.path or "/") + (f"?{u.query}" if u.query else "")
    return f"{u.scheme}://{u.netloc}/desktop-return?{urlencode({'next': path})}"


class DesktopOAuthReturnMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http":
            return await self.app(scope, receive, send)
        query = parse_qs(scope.get("query_string", b"").decode("latin-1"))
        state = (query.get("state") or [""])[0]
        if state and _states.get(state, 0) > time.time():               # the provider calling back
            async def redirect(message):
                if message["type"] == "http.response.start" and 300 <= message["status"] < 400:
                    headers = []
                    for k, v in message.get("headers", []):
                        if k.lower() == b"location":
                            v = desktop_location(v.decode("latin-1")).encode("latin-1")
                            _states.pop(state, None)
                        headers.append((k, v))
                    message = {**message, "headers": headers}
                await send(message)
            return await self.app(scope, receive, redirect)
        if query.get("desktop") == ["1"]:                                # the software asking to connect
            body = bytearray()

            async def watch(message):
                if message["type"] == "http.response.body":
                    body.extend(message.get("body", b""))
                    if not message.get("more_body") and len(body) < 20000:
                        try:
                            remember(str(json.loads(bytes(body)).get("auth_url") or ""))
                        except Exception:
                            pass                                         # not a connect answer
                await send(message)
            return await self.app(scope, receive, watch)
        return await self.app(scope, receive, send)
