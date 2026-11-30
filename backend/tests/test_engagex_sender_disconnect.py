"""A mailbox whose Google/Microsoft sign-in ended pauses the campaign at once; no recipient is failed for it."""
import asyncio
import re

from backend.engagex import common, worker
from backend.engagex.google_sender import GoogleAccessRevoked
from backend.mail_connect import MicrosoftAccessRevoked
from backend.tests.test_engagex_deliverability import _FakeSession, _make_campaign, mail_env  # noqa: F401


class _RevokedSession(_FakeSession):
    async def send(self, *args, **kwargs):
        raise GoogleAccessRevoked("Google access was revoked or expired. Reconnect this Gmail account in MailMaster → Senders.")


def test_revoked_mailbox_pauses_and_keeps_everyone_pending(mail_env):  # noqa: F811
    raw, state = mail_env
    state["session"] = _RevokedSession()

    async def scenario():
        await raw[common.SENDERS].insert_one({"id": "exs_1", "company_id": "c1", "kind": "google",
                                              "from_email": "info.prodigist@gmail.com"})
        await worker._run_campaign(await _make_campaign(raw, recipients=3))
        doc = await raw[common.CAMPAIGNS].find_one({"id": "exc_m"})
        statuses = sorted([r["status"] async for r in raw[common.RECIPIENTS].find({"campaign_id": "exc_m"})])
        sender = await raw[common.SENDERS].find_one({"id": "exs_1"})
        return doc, statuses, sender

    doc, statuses, sender = asyncio.run(scenario())
    assert statuses == ["pending", "pending", "pending"]
    assert doc["status"] == "paused" and doc["pause_code"] == worker.SENDER_DISCONNECTED
    assert doc["stats"]["failed"] == 0
    assert "info.prodigist@gmail.com" in doc["last_error"] and "Reconnect" in doc["last_error"]
    assert doc["sender_problem"]["from_email"] == "info.prodigist@gmail.com"
    assert sender["needs_reconnect"] is True


def test_disconnect_detection_and_old_error_text():
    assert worker._is_sender_disconnected(GoogleAccessRevoked("x"))
    assert worker._is_sender_disconnected(MicrosoftAccessRevoked("x"))
    assert not worker._is_sender_disconnected(RuntimeError("550 mailbox unavailable"))
    old = "Google access was revoked or expired. Reconnect this Gmail account in MailMaster → Senders."
    assert re.search(worker.SENDER_ERROR_PATTERN, old, re.I)
    assert not re.search(worker.SENDER_ERROR_PATTERN, "550 5.1.1 The email account does not exist", re.I)
