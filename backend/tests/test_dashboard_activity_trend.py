import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from backend import dashboard_activity_trend as trend


class _Rows:
    def __init__(self, rows):
        self.rows, self.queries = rows, []

    def find(self, query, projection=None):
        self.queries.append(query)

        async def to_list(length=None):
            return list(self.rows)

        return SimpleNamespace(to_list=to_list)


def _run(monkeypatch, user, leads, attendance):
    fake = SimpleNamespace(leads=_Rows(leads), attendance=_Rows(attendance))
    monkeypatch.setattr(trend, "db", fake)
    return asyncio.run(trend.activity_trend(current_user=user)), fake


def test_counts_leads_and_staff_present(monkeypatch):
    now = datetime.now(timezone.utc)
    today = now.astimezone(trend.IST).date().isoformat()
    admin = SimpleNamespace(id="a", role="admin", company_id="c1", permissions={})
    leads = [
        {"status": "new", "created_at": now},
        {"status": "won", "created_at": now - timedelta(days=30), "closed_at": now.isoformat()},
        {"status": "lost", "created_at": now - timedelta(days=30), "updated_at": now},
    ]
    attendance = [
        {"user_id": "u1", "date": today, "punch_in": now},
        {"user_id": "u1", "date": today, "punch_in": now},
        {"user_id": "u2", "date": today, "punch_in": None},
    ]
    result, _ = _run(monkeypatch, admin, leads, attendance)
    last = result["days"][-1]
    assert len(result["days"]) == 7
    assert (last["leads_added"], last["leads_closed"], last["present"]) == (1, 1, 1)


def test_staff_count_only_their_own_records(monkeypatch):
    # The Attendance page permission alone must not open the firm's headcount.
    staff = SimpleNamespace(id="s", role="staff", company_id="c1", permissions={"can_view_attendance": True})
    result, fake = _run(monkeypatch, staff, [], [])
    assert fake.leads.queries[0] == {"$or": [{"assigned_to": {"$in": ["s"]}}, {"created_by": {"$in": ["s"]}}]}
    assert fake.attendance.queries[0]["user_id"] == {"$in": ["s"]}
    assert result["own_leads_only"] and result["own_attendance_only"]


def test_granted_access_widens_only_what_was_granted(monkeypatch):
    staff = SimpleNamespace(
        id="s", role="staff", company_id="c1",
        permissions={"can_view_all_leads": True, "view_other_attendance": ["t"]},
    )
    result, fake = _run(monkeypatch, staff, [], [])
    assert fake.leads.queries[0] == {}
    assert fake.attendance.queries[0]["user_id"] == {"$in": ["s", "t"]}
    assert not result["own_leads_only"] and not result["own_attendance_only"]
