"""Fixes from the December 2026 application audit."""
import pytest

pytest.importorskip("mongomock_motor")
from fastapi.testclient import TestClient  # noqa: E402

from backend.tests.e2e_env import headers, run, seed_company, swapped_database  # noqa: E402


@pytest.fixture
def env():
    with swapped_database("audit_fixes") as (app, raw, dep):
        seed_company(raw, "af-a", "AF-A")
        run(raw.commercial_licenses.update_one({"id": "lic-af-a"}, {"$set": {
            "modules": ["taskosphere", "compligenie", "clientsync", "leadsense", "trademark"],
            "licensed_modules": ["taskosphere", "compligenie", "clientsync", "leadsense", "trademark"]}}))
        yield TestClient(app, raise_server_exceptions=False), raw, dep


# ── 1. client portal sign-in ──────────────────────────────────────────────────


def _portal_user(raw):
    from passlib.context import CryptContext
    run(raw.client_portal_users.insert_one({
        "id": "pu1", "client_id": "c1", "portal_username": "acme", "email": "acme@example.com", "is_active": True,
        "hashed_password": CryptContext(schemes=["bcrypt"]).hash("Old-password-1"), "company_id": "af-a"}))


def test_portal_login_is_rate_limited(env, monkeypatch):
    cl, raw, dep = env
    _portal_user(raw)
    import backend.client_portal as cp

    async def live():
        return "live"
    monkeypatch.setattr(cp, "_get_portal_status", live)
    # the limiter counts per clock minute; 25 tries reach the limit even when a minute turns over mid-test
    codes = [cl.post("/api/client-portal/login", json={"username": "acme", "password": "wrong"}).status_code for _ in range(25)]
    assert set(codes) <= {401, 429} and 429 in codes and codes[:10].count(429) <= codes[:10].count(401)


def test_portal_reset_code_is_hashed_and_dies_after_five_wrong_tries(env, monkeypatch):
    cl, raw, dep = env
    _portal_user(raw)
    import backend.client_portal as cp
    sent = {}

    async def fake_send(*args, **kwargs):
        text = " ".join(str(a) for a in args) + " " + " ".join(str(v) for v in kwargs.values())
        import re
        sent["otp"] = re.search(r"\b(\d{6})\b", text).group(1)
        return True
    import backend.org_mail as om
    monkeypatch.setattr(om, "send_org_email", fake_send)
    assert cl.post("/api/client-portal/forgot-password", json={"username": "acme"}).status_code == 200
    rec = run(raw.client_portal_reset_tokens.find_one({"portal_user_id": "pu1"}))
    assert "token" not in rec and len(rec["token_hash"]) == 64  # never stored in plain text
    otp = sent.get("otp")
    assert otp, "the code was not sent"
    wrong = f"{(int(otp) + 1) % 1_000_000:06d}"
    body = {"username": "acme", "new_password": "New-password-1"}
    for i in range(4):
        r = cl.post("/api/client-portal/reset-password", json={**body, "otp": wrong})
        assert r.status_code == 400 and "Invalid" in r.text
    r = cl.post("/api/client-portal/reset-password", json={**body, "otp": wrong})
    assert r.status_code == 400 and "Too many wrong codes" in r.text
    # the right code no longer works once the code is cancelled
    assert cl.post("/api/client-portal/reset-password", json={**body, "otp": otp}).status_code in (400, 429)


def test_portal_reset_with_the_right_code(env, monkeypatch):
    cl, raw, dep = env
    _portal_user(raw)
    from backend.auth_password_reset import _hash_reset_token
    from datetime import datetime, timedelta, timezone
    run(raw.client_portal_reset_tokens.insert_one({
        "portal_user_id": "pu1", "portal_username": "acme", "token_hash": _hash_reset_token("123456"), "attempts": 0,
        "expires_at": (datetime.now(timezone.utc) + timedelta(minutes=10)).isoformat(), "company_id": "af-a"}))
    import backend.client_portal as cp

    async def nothing(*a, **k):
        return None
    monkeypatch.setattr(cp, "_sync_portal_password", nothing)
    r = cl.post("/api/client-portal/reset-password", json={"username": "acme", "otp": "123456", "new_password": "New-password-1"})
    assert r.status_code == 200, r.text
    assert run(raw.client_portal_reset_tokens.count_documents({"portal_user_id": "pu1"})) == 0


# ── 2. root-level Trademark Sphere routes with a bare path parameter ─────────


TM_ID = "3f2a9c1e-5b7d-4e8a-9c21-7d4e5f6a8b90"


@pytest.mark.parametrize("method,path", [("GET", f"/api/{TM_ID}"), ("PUT", f"/api/{TM_ID}"), ("POST", f"/api/{TM_ID}/refresh"),
                                         ("DELETE", f"/api/{TM_ID}"), ("POST", "/api/sync/1234567")])
def test_bare_trademark_routes_need_the_trademark_page(env, method, path):
    cl, raw, dep = env
    run(raw.trademark_sphere.insert_one({"id": TM_ID, "application_number": "1234567", "company_id": "af-a"}))
    r = cl.request(method, path, json={} if method in ("PUT",) else None, headers=headers(dep, "af-a-viewer"))
    assert r.status_code == 403, (method, path, r.status_code, r.text[:120])
    assert run(raw.trademark_sphere.count_documents({"id": TM_ID})) == 1


def test_other_one_segment_addresses_are_not_caught_by_trademark_routes(env):
    cl, raw, dep = env
    for method in ("GET", "PUT", "DELETE"):
        r = cl.request(method, "/api/no-such-collection", headers=headers(dep, "af-a-viewer"))
        assert r.status_code in (404, 405), (method, r.status_code, r.text[:100])


# ── 3. Telegram Delete button ─────────────────────────────────────────────────


def _tg_delete(cl, monkeypatch, chat_id, task_id):
    import backend.telegram as tg
    sent = []

    async def fake_send(chat, text, *a, **k):
        sent.append(text)

    class _Client:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def post(self, *a, **k):
            return None
    monkeypatch.setattr(tg, "send_message", fake_send)
    monkeypatch.setattr(tg.httpx, "AsyncClient", lambda *a, **k: _Client())
    monkeypatch.setenv("TELEGRAM_WEBHOOK_SECRET", "s3cret")
    r = cl.post("/api/telegram/webhook", headers={"X-Telegram-Bot-Api-Secret-Token": "s3cret"},
                json={"callback_query": {"id": "cb1", "data": f"delete_{task_id}", "message": {"chat": {"id": chat_id}}}})
    return r.json().get("status"), sent


def test_telegram_delete_checks_who_pressed_it(env, monkeypatch):
    cl, raw, dep = env
    run(raw.users.insert_many([
        {"id": "tg-staff", "telegram_id": 111, "role": "staff", "company_id": "af-a"},
        {"id": "tg-other", "telegram_id": 222, "role": "admin", "company_id": "other-co"},
    ]))
    run(raw.tasks.insert_many([
        {"id": "t-own", "title": "Mine", "created_by": "tg-staff", "company_id": "af-a"},
        {"id": "t-else", "title": "Someone else's", "created_by": "someone", "assigned_to": "tg-staff", "company_id": "af-a"},
    ]))
    assert _tg_delete(cl, monkeypatch, 999, "t-own")[0] == "no_user"          # chat not linked
    assert _tg_delete(cl, monkeypatch, 222, "t-own")[0] == "task_delete_refused"  # admin of another company
    assert _tg_delete(cl, monkeypatch, 111, "t-else")[0] == "task_delete_refused"  # not the creator
    assert run(raw.tasks.count_documents({})) == 2
    assert _tg_delete(cl, monkeypatch, 111, "t-own")[0] == "task_deleted"
    assert run(raw.tasks.count_documents({"id": "t-own"})) == 0


# ── 4-7. frontend calls reach real routes ─────────────────────────────────────


@pytest.mark.parametrize("method,path", [
    ("GET", "/api/auth/verify-email?token=x"),               # VerifyEmail.jsx
    ("POST", "/api/compliance/"),                             # CompliancePage.jsx create
    ("POST", "/api/compliance/detect-duplicates"),            # CompliancePage.jsx duplicate check
    ("POST", "/api/whatsapp/hub/reply"),                      # WhatsAppHub.jsx forward
    ("GET", "/api/client-portal/drive/admin/search-folders?query=x"),  # ClientPortalManagerPage.jsx
    ("POST", "/api/clients/parse-pdf"),                       # Clients.jsx GST certificate import
    ("GET", "/api/whatsapp/messages"),                        # Clients.jsx WhatsApp history
    ("GET", "/api/pincode/395007"),                           # lib/pincode.js
])
def test_repointed_calls_reach_a_route(env, method, path):
    cl, raw, dep = env
    r = cl.request(method, path, headers=headers(dep, "af-a-admin"), json={} if method == "POST" else None)
    assert r.status_code not in (404, 405) or r.json().get("detail") not in ("Not Found", "Method Not Allowed"), (method, path, r.status_code, r.text[:120])


def test_pincode_lookup(env):
    cl, raw, dep = env
    h = headers(dep, "af-a-admin")
    assert cl.get("/api/pincode/395007", headers=h).json() == {"pincode": "395007", "valid": True, "state": "Gujarat", "state_code": "24"}
    assert cl.get("/api/pincode/12", headers=h).status_code == 400
    assert cl.get("/api/pincode/395007").status_code == 401  # behind login


def test_compliance_duplicate_check_without_ai_lets_the_page_fall_back(env, monkeypatch):
    cl, raw, dep = env
    h = headers(dep, "af-a-admin")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    one = cl.post("/api/compliance/detect-duplicates", json={"items": [{"idx": 0, "name": "GSTR-1"}]}, headers=h)
    assert one.status_code in (200, 403) and (one.status_code == 403 or one.json()["groups"] == [])
    two = cl.post("/api/compliance/detect-duplicates", json={"items": [{"idx": 0, "name": "GSTR-1"}, {"idx": 1, "name": "GSTR 1"}]}, headers=h)
    assert two.status_code in (503, 403)


# ── 11. request body cap ──────────────────────────────────────────────────────


def test_oversized_bodies_get_413(env, monkeypatch):
    import backend.security.request_size_limit as rsl
    cl, raw, dep = env
    h = headers(dep, "af-a-admin")
    monkeypatch.setattr(rsl, "DEFAULT_LIMIT", 1000)
    monkeypatch.setattr(rsl, "BATCH_LIMIT", 5000)

    # declared size over the cap
    r = cl.post("/api/business-partners", content=b"x" * 2000, headers={**h, "content-type": "application/json"})
    assert r.status_code == 413 and "too large" in r.json()["detail"]
    # no declared size (chunked): counted as it arrives
    r = cl.post("/api/business-partners", content=iter([b"x" * 600, b"x" * 600]), headers={**h, "content-type": "application/json"})
    assert r.status_code == 413
    # small body still reaches the route
    r = cl.post("/api/business-partners", json={"name": "Small Partner", "roles": ["referrer"]}, headers=h)
    assert r.status_code != 413
    # multi-file upload routes get the larger cap
    assert rsl.limit_for("/api/gst-annual/returns/r1/upload") == 5000
    assert rsl.limit_for("/api/roc-sphere/companies/c1/roc-dump/upload") == 5000
    assert rsl.limit_for("/api/roc-sphere/companies/c1/roc-dump/upload/chunk") == 1000
    r = cl.post("/api/gst-annual/returns/r1/upload", content=b"x" * 2000, headers={**h, "content-type": "application/json"})
    assert r.status_code != 413


# ── 13. hardening ─────────────────────────────────────────────────────────────


def test_route_list_is_platform_owner_only(env):
    cl, raw, dep = env
    assert cl.get("/api/__routes").status_code == 401
    assert cl.get("/api/__routes", headers=headers(dep, "af-a-admin")).status_code == 403


@pytest.mark.parametrize("action,limit", [("lookup", 10), ("create-admin", 5)])
def test_licence_setup_pages_are_rate_limited(env, action, limit):
    cl, raw, dep = env
    codes = [cl.post(f"/api/commercial-onboarding/{action}", json={"license_key": "NOPE", "company_name": "x"}).status_code
             for _ in range(limit * 2 + 2)]
    assert 429 in codes and codes[0] != 429, codes
    # an invented query value can't pick another bucket or break the check
    r = cl.post(f"/api/commercial-onboarding/{action}?_action=lookup", json={"license_key": "NOPE"})
    assert r.status_code == 429


def test_attendance_export_hides_password_material():
    import inspect
    import backend.attendance_excel as ax
    src = inspect.getsource(ax)
    assert src.count('"password": 0, "password_hash": 0, "password_salt": 0') == 2


def test_uploaded_xml_is_parsed_safely():
    from backend.bank_statement_parser import _spreadsheet_ml
    ok = (b'<?xml version="1.0"?><Workbook xmlns="urn:schemas-microsoft-com:office:spreadsheet" '
          b'xmlns:ss="urn:schemas-microsoft-com:office:spreadsheet"><Worksheet><Table>'
          b'<Row><Cell><Data ss:Type="String">Date</Data></Cell><Cell><Data ss:Type="String">Amount</Data></Cell></Row>'
          b'<Row><Cell><Data ss:Type="String">01/04/2026</Data></Cell><Cell><Data ss:Type="Number">5</Data></Cell></Row>'
          b'</Table></Worksheet></Workbook>')
    rows = _spreadsheet_ml(ok)
    assert rows and rows[0][:2] == ["Date", "Amount"]
    bomb = (b'<?xml version="1.0"?><!DOCTYPE l [<!ENTITY a "aaaaaaaaaa"><!ENTITY b "&a;&a;&a;&a;&a;&a;&a;&a;">]>'
            b'<Workbook xmlns="urn:schemas-microsoft-com:office:spreadsheet"><Worksheet><Table><Row><Cell><Data>&b;</Data></Cell></Row></Table></Worksheet></Workbook>')
    from defusedxml import EntitiesForbidden
    with pytest.raises(EntitiesForbidden):
        _spreadsheet_ml(bomb)


# ── MIS: every tab the page can open has a server route ───────────────────────


def test_every_mis_tab_has_a_route(env):
    import re
    from pathlib import Path
    src = (Path(__file__).resolve().parents[2] / "frontend/src/pages/MISReport.jsx").read_text(encoding="utf-8")
    block = src[src.index("const TABS = ["):]
    block = block[:block.index("];")]
    keys = re.findall(r"key: '([a-z_]+)'", block)
    assert len(keys) == 6, keys
    cl, raw, dep = env
    from backend.route_inventory import iter_routes
    from backend.server import app as server_app
    get_paths = {r.path for r in iter_routes(server_app) if "GET" in (getattr(r, "methods", None) or set())}
    missing = [k for k in keys if f"/api/mis/{k}" not in get_paths]
    assert not missing, missing
    # and the address answers (not 404/405) for a signed-in admin
    for k in keys:
        assert cl.get(f"/api/mis/{k}", params={"client_id": "x", "period": "FY2026-27"},
                      headers=headers(dep, "af-a-admin")).status_code not in (404, 405), k


# ── uploads are read only up to each route's limit ────────────────────────────


class _FakeUpload:
    def __init__(self, data, size=None, filename="big.xlsx"):
        self.data, self.pos, self.size, self.filename, self.reads = data, 0, size, filename, 0

    async def read(self, n=-1):
        self.reads += 1
        n = len(self.data) - self.pos if n is None or n < 0 else n
        chunk = self.data[self.pos:self.pos + n]
        self.pos += len(chunk)
        return chunk


def test_read_upload_stops_just_past_the_limit():
    from fastapi import HTTPException
    from backend.upload_limits import read_upload
    small = _FakeUpload(b"a" * 10)
    assert run(read_upload(small, 100)) == b"a" * 10
    big = _FakeUpload(b"b" * 5_000_000)
    got = run(read_upload(big, 1_000_000))
    assert len(got) == 1_000_001 and big.pos == 1_000_001   # the route's own len() check still fires
    with pytest.raises(HTTPException) as e:
        run(read_upload(_FakeUpload(b"c" * 3000), 2000, refuse=True))
    assert e.value.status_code == 413 and "big.xlsx" in e.value.detail
    declared = _FakeUpload(b"", size=10_000)
    with pytest.raises(HTTPException):
        run(read_upload(declared, 2000, refuse=True))
    assert declared.reads == 0                              # refused before reading anything


def test_route_with_its_own_limit_keeps_its_message(env, monkeypatch):
    import backend.server_modules.routes.users_todos_admin  # noqa: F401  (route module)
    import backend.upload_limits as ul
    cl, raw, dep = env
    r = cl.post("/api/users/import", headers=headers(dep, "af-a-admin"),
                files={"file": ("users.csv", b"x" * (5 * 1024 * 1024 + 50), "text/csv")})
    assert r.status_code in (400, 403, 413), r.text[:200]
    if r.status_code != 403:
        assert "5" in r.json()["detail"]


# ── sign-ins last 24 hours ────────────────────────────────────────────────────


def test_sign_in_tokens_last_24_hours():
    import time
    import jwt
    from backend import dependencies as d
    from backend.client_portal import create_client_token
    staff = jwt.decode(d.create_access_token({"sub": "u1"}), d.JWT_SECRET, algorithms=[d.ALGORITHM])
    assert abs(staff["exp"] - staff["iat"] - 24 * 3600) <= 1 and abs(staff["iat"] - time.time()) < 5
    portal = jwt.decode(create_client_token({"portal_id": "p"}), options={"verify_signature": False})
    assert abs(portal["exp"] - time.time() - 24 * 3600) < 5


def test_read_upload_handles_objects_without_sized_read():
    from backend.upload_limits import read_upload

    class Whole:
        filename = "x.pdf"
        async def read(self):
            return b"z" * 50

    assert run(read_upload(Whole(), 100)) == b"z" * 50
    assert len(run(read_upload(Whole(), 10))) == 11
