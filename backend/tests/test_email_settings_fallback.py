"""A failed send stores only "last failed at". That must not switch off the email settings from the environment."""
import asyncio

from mongomock_motor import AsyncMongoMockClient

from backend.email_service import service


def _run(stored, monkeypatch):
    database = AsyncMongoMockClient()["t"]
    monkeypatch.setattr(service, "db", database)
    for name in ("EMAIL_PROVIDER", "SENDGRID_API_KEY", "SMTP_HOST", "SMTP_SERVER"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("BREVO_API_KEY", "test-key")

    async def go():
        if stored:
            await database.email_system_settings.insert_one({"type": "central_email_config", **stored})
        return await service.CentralEmailService().get_raw_config()

    return asyncio.run(go())


def test_partial_record_keeps_environment_settings(monkeypatch):
    cfg = _run({"last_email_failed_at": "2026-01-01T00:00:00+00:00"}, monkeypatch)
    assert cfg["provider_type"] == "brevo"
    assert cfg["brevo_api_key"] == "test-key"
    assert cfg["last_email_failed_at"] == "2026-01-01T00:00:00+00:00"


def test_saved_settings_win_over_environment(monkeypatch):
    cfg = _run({"provider_type": "smtp", "smtp_host": "mail.example.com"}, monkeypatch)
    assert cfg["provider_type"] == "smtp"
    assert cfg["smtp_host"] == "mail.example.com"
    assert "brevo_api_key" not in cfg
