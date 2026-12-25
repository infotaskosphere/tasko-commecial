from datetime import datetime, timedelta, timezone

from backend.whatsapp_hub import _chat_unchanged

NOW = datetime(2026, 12, 1, tzinfo=timezone.utc)
SAVED = {"display_name": "A", "phone": "1", "is_group": False, "session_id": "s", "last_message_at": NOW.replace(tzinfo=None)}


def chat(**kw):
    return {"phone": "1", "is_group": False, "last_at": NOW, "timed": True, **kw}


def test_only_changed_chats_are_written():
    assert _chat_unchanged(SAVED, chat(), "A", "s")
    assert _chat_unchanged(SAVED, chat(last_at=NOW + timedelta(days=1), timed=False), "A", "s")
    assert not _chat_unchanged(None, chat(), "A", "s")
    assert not _chat_unchanged(SAVED, chat(), "B", "s")
    assert not _chat_unchanged(SAVED, chat(), "A", "other")
    assert not _chat_unchanged(SAVED, chat(last_at=NOW + timedelta(seconds=1)), "A", "s")
