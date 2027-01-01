"""Before anyone punches in, today's attendance says "nothing recorded yet", so the page does not call it an absence."""
import asyncio
from types import SimpleNamespace

from backend.server_modules.routes import attendance_routes as routes


class _Empty:
    async def find_one(self, *args, **kwargs):
        return None


def test_no_record_is_flagged_as_not_marked(monkeypatch):
    monkeypatch.setattr(routes, "db", SimpleNamespace(holidays=_Empty(), attendance=_Empty()))
    answer = asyncio.run(routes.get_today_attendance(SimpleNamespace(id="u1")))
    assert answer["not_marked"] is True
    assert answer["punch_in"] is None


def test_a_real_absence_is_not_flagged(monkeypatch):
    class _Absent:
        async def find_one(self, *args, **kwargs):
            return {"user_id": "u1", "status": "absent", "auto_marked": True}

    monkeypatch.setattr(routes, "db", SimpleNamespace(holidays=_Empty(), attendance=_Absent()))
    answer = asyncio.run(routes.get_today_attendance(SimpleNamespace(id="u1")))
    assert answer["status"] == "absent"
    assert "not_marked" not in answer
