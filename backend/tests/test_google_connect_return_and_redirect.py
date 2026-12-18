"""Connecting Google Drive and Gmail: where the browser is sent, and which callback address Google is given.

- After a failed Gmail connection the browser was redirected to the relative address /settings/email. The callback is
  served by the API host, where that is a "Not Found" page. It now goes to the app (FRONTEND_URL), or, when that is not
  known, shows a short page that says what happened.
- Drive's callback address came only from GOOGLE_REDIRECT_URI / BACKEND_URL, which falls back to the old Render host.
  It is now this server's own address."""
import logging
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

import backend.run as run_module
from backend import company_drive, dependencies, email_google_oauth as gmail
from backend import google_drive_service as gds
from backend.models import User
from backend.tenant_runtime import reset_authenticated_company, set_authenticated_company
from backend.tests.e2e_env import run

HOST = "tasko-commercial-backend-production.up.railway.app"
DRIVE_WANT = f"https://{HOST}/auth/google/callback"
OLD_RENDER = "https://final-taskosphere-backend.onrender.com/auth/google/callback"


@pytest.fixture
def mongo(monkeypatch):
    mongomock_motor = pytest.importorskip("mongomock_motor")
    raw = mongomock_motor.AsyncMongoMockClient()["connect_test"]
    monkeypatch.setattr(dependencies, "_raw_db", raw)
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "client-id.apps.googleusercontent.com")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "client-secret")
    monkeypatch.setenv("FRONTEND_URL", "https://app.example.com")
    company_drive._WARNED_REDIRECTS.clear()
    return raw


def _request(host=HOST, proto="https"):
    from starlette.requests import Request

    headers = []
    if host:
        headers += [(b"x-forwarded-host", host.encode()), (b"x-forwarded-proto", proto.encode())]
    return Request({"type": "http", "headers": headers, "method": "POST", "path": "/", "scheme": "http", "server": ("internal", 8080)})


def _admin():
    return User(id="admin-1", email="admin@licensee.example", role="admin", full_name="Admin", company_id="company-a")


# ── Drive: the callback address ───────────────────────────────────────────────
def test_drive_callback_address_is_this_servers_even_when_the_setting_points_at_the_old_host(mongo, monkeypatch, caplog):
    monkeypatch.setenv("GOOGLE_REDIRECT_URI", OLD_RENDER)
    with caplog.at_level(logging.WARNING, logger=company_drive.logger.name):
        started = run(company_drive.drive_connect(_request(), {}, _admin()))
    assert started["redirect_uri"] == DRIVE_WANT
    assert parse_qs(urlparse(started["auth_url"]).query)["redirect_uri"] == [DRIVE_WANT]      # what Google is told
    assert "GOOGLE_REDIRECT_URI" in caplog.text and DRIVE_WANT in caplog.text                  # the log tells the owner what to register


def test_drive_callback_address_with_a_matching_setting_is_not_reported(mongo, monkeypatch, caplog):
    monkeypatch.setenv("GOOGLE_REDIRECT_URI", DRIVE_WANT + "/")
    with caplog.at_level(logging.WARNING, logger=company_drive.logger.name):
        started = run(company_drive.drive_connect(_request(), {}, _admin()))
    assert started["redirect_uri"] == DRIVE_WANT and "GOOGLE_REDIRECT_URI" not in caplog.text


def test_drive_callback_address_with_no_host_and_no_setting_is_unchanged(mongo, monkeypatch):
    monkeypatch.delenv("GOOGLE_REDIRECT_URI", raising=False)
    started = run(company_drive.drive_connect(_request(host=None), {}, _admin()))
    from backend.google_auth import REDIRECT_URI
    assert started["redirect_uri"] == REDIRECT_URI


def test_drive_token_exchange_uses_the_same_address_the_sign_in_started_with(mongo, monkeypatch):
    monkeypatch.setenv("GOOGLE_REDIRECT_URI", OLD_RENDER)
    run(mongo.companies.insert_one({"id": "company-a", "name": "Acme Advisors"}))
    started = run(company_drive.drive_connect(_request(), {}, _admin()))
    state = parse_qs(urlparse(started["auth_url"]).query)["state"][0]
    seen = []

    def fake_fetch(self, code):
        seen.append(self.redirect_uri)          # Google rejects the exchange when this differs from the sign-in's address
        raise RuntimeError("stop here")

    monkeypatch.setattr("google_auth_oauthlib.flow.Flow.fetch_token", fake_fetch)
    client = TestClient(run_module.app)
    response = client.get(f"/auth/google/callback?code=c&state={state}", follow_redirects=False,
                          headers={"x-forwarded-host": HOST, "x-forwarded-proto": "https"})
    assert seen == [DRIVE_WANT]
    assert response.status_code == 302 and response.headers["location"].startswith("https://app.example.com/settings/general?drive=error")


# ── Gmail: after a failure the browser goes to the app ────────────────────────
def test_gmail_return_address_is_always_a_page_of_the_app(monkeypatch):
    monkeypatch.setenv("FRONTEND_URL", "https://app.example.com/")
    assert gmail._absolute_return_url("/settings/email") == "https://app.example.com/settings/email"
    assert gmail._absolute_return_url("https://app.example.com/x?y=1") == "https://app.example.com/x?y=1"
    assert gmail._absolute_return_url("//evil.example/x") is None                  # never a foreign host
    assert gmail._absolute_return_url("") is None
    monkeypatch.delenv("FRONTEND_URL")
    assert gmail._absolute_return_url("/settings/email") is None                   # nowhere to send the browser


def test_a_gmail_callback_that_arrives_with_nothing_leads_back_to_the_app_not_to_a_not_found_page(monkeypatch):
    monkeypatch.setenv("FRONTEND_URL", "https://app.example.com")
    client = TestClient(run_module.app)
    r = client.get("/api/email/oauth/google/callback", follow_redirects=False)        # what was logged on the 16th: no state, no code
    assert r.status_code == 302
    location = r.headers["location"]
    assert location.startswith("https://app.example.com/settings/email?") and "gmail_oauth=error" in location
    assert "Missing" in location


def test_without_a_known_app_address_the_failure_is_a_short_page_not_a_broken_redirect(monkeypatch):
    monkeypatch.delenv("FRONTEND_URL", raising=False)
    client = TestClient(run_module.app)
    r = client.get("/api/email/oauth/google/callback", follow_redirects=False)
    assert r.status_code == 400 and "text/html" in r.headers["content-type"]
    assert "could not be connected" in r.text and "Missing Google OAuth state" in r.text
    assert "location" not in r.headers


def test_the_failure_page_does_not_echo_markup(monkeypatch):
    page = gmail._result_page("error", "<script>alert(1)</script>")
    assert "<script>" not in page.body.decode() and "&lt;script&gt;" in page.body.decode()


# ── Documents Depot: says what is wrong ───────────────────────────────────────
def test_the_depot_tells_a_firm_without_a_drive_to_connect_it(monkeypatch):
    from backend import documents_depot

    monkeypatch.setattr(gds, "_company_state_loader", lambda cid: {"connection": None, "licensee": True})
    gds.invalidate_company_drive(None)
    token = set_authenticated_company("company-no-drive")
    try:
        with pytest.raises(HTTPException) as exc:
            documents_depot._list_tree_sync("folder123")
        assert exc.value.status_code == 503 and "not connected" in exc.value.detail and "Google Drive" in exc.value.detail
    finally:
        reset_authenticated_company(token)
        gds.invalidate_company_drive(None)
