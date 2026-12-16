"""A blocked SMTP port must produce an actionable error, not "[Errno 101]".

Railway Free/Hobby plans block outgoing SMTP, which surfaces as
"[Errno 101] Network is unreachable". Password-reset OTPs then silently never
arrive, and the only trace was that bare socket error.
"""
import asyncio
import errno
import smtplib
import socket

import pytest

from backend.email_service import providers
from backend.email_service.providers import SMTPProvider, SMTPUnreachableError


def _provider():
    return SMTPProvider(
        host="smtp.gmail.com", port=587, username="u@example.com", password="x",
        default_from_email="u@example.com",
    )


def _send(p):
    return asyncio.run(p.send("to@example.com", "Hi", "body"))


def test_network_unreachable_becomes_actionable_error(monkeypatch):
    def boom(*a, **k):
        raise OSError(errno.ENETUNREACH, "Network is unreachable")

    monkeypatch.setattr(providers.smtplib, "SMTP", boom)
    with pytest.raises(SMTPUnreachableError) as ei:
        _send(_provider())
    msg = str(ei.value)
    assert "smtp.gmail.com:587" in msg
    assert "Railway" in msg and "Brevo" in msg and "Google" in msg
    assert "Network is unreachable" in msg  # original cause is kept


def test_ssl_port_and_timeout_are_covered(monkeypatch):
    p = SMTPProvider(host="smtp.example.com", port=465, use_ssl=True, default_from_email="u@example.com")

    def boom(*a, **k):
        raise socket.timeout("timed out")

    monkeypatch.setattr(providers.smtplib, "SMTP_SSL", boom)
    with pytest.raises(SMTPUnreachableError):
        _send(p)


def test_login_and_protocol_errors_are_not_rewritten(monkeypatch):
    def boom(*a, **k):
        raise smtplib.SMTPAuthenticationError(535, b"bad credentials")

    monkeypatch.setattr(providers.smtplib, "SMTP", boom)
    with pytest.raises(smtplib.SMTPAuthenticationError):
        _send(_provider())


def test_dns_failure_is_not_reported_as_blocked(monkeypatch):
    def boom(*a, **k):
        raise socket.gaierror(-2, "Name or service not known")

    monkeypatch.setattr(providers.smtplib, "SMTP", boom)
    with pytest.raises(socket.gaierror):
        _send(_provider())


def test_verify_connection_reports_the_same_advice(monkeypatch):
    def boom(*a, **k):
        raise OSError(errno.ENETUNREACH, "Network is unreachable")

    monkeypatch.setattr(providers.smtplib, "SMTP", boom)
    out = asyncio.run(_provider().verify_connection())
    assert out["status"] == "error"
    assert "Railway" in out["message"] and "Brevo" in out["message"]
