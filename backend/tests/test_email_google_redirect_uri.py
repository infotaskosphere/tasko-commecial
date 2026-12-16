"""The Gmail OAuth return address: derived from the request, overridable, and sanity-logged."""
import logging
from types import SimpleNamespace

import pytest

import backend.server  # noqa: F401
from backend import email_google_oauth as g

WANT = "https://tasko-commercial-backend-production.up.railway.app/api/email/oauth/google/callback"


def _req(host="tasko-commercial-backend-production.up.railway.app", proto="https"):
    return SimpleNamespace(headers={"x-forwarded-host": host, "x-forwarded-proto": proto})


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    monkeypatch.delenv("GOOGLE_EMAIL_REDIRECT_URI", raising=False)
    g._WARNED.clear()


def test_derived_from_the_public_host():
    assert g._redirect_uri(_req()) == WANT


def test_configured_value_wins_and_loses_trailing_slash(monkeypatch):
    monkeypatch.setenv("GOOGLE_EMAIL_REDIRECT_URI", WANT + "/")
    assert g._redirect_uri(_req()) == WANT


def test_wrong_host_or_path_is_logged_once(monkeypatch, caplog):
    monkeypatch.setenv("GOOGLE_EMAIL_REDIRECT_URI", "https://tasko-commecial-backend-production.up.railway.app/auth/google/callback")
    with caplog.at_level(logging.WARNING, logger=g.logger.name):
        g._redirect_uri(_req())
        g._redirect_uri(_req())
    text = caplog.text
    assert "differs from this server" in text and "should be /api/email/oauth/google/callback" in text
    assert text.count("differs from this server") == 1
    assert WANT in text            # the log tells the owner what to put in Google Cloud


def test_plain_http_override_is_flagged(monkeypatch, caplog):
    monkeypatch.setenv("GOOGLE_EMAIL_REDIRECT_URI", WANT.replace("https://", "http://"))
    with caplog.at_level(logging.WARNING, logger=g.logger.name):
        g._redirect_uri(_req())
    assert "should start with https://" in caplog.text
