"""Trademark calendar: renewals, hearings, examination replies and own deadlines; reminders sent once per milestone."""
import asyncio
import sys
import types
import warnings
from datetime import date

import pytest

pytest.importorskip("mongomock_motor")
from mongomock_motor import AsyncMongoMockClient  # noqa: E402

warnings.filterwarnings("ignore")
USER = types.SimpleNamespace(id="u1", role="admin", company_id="C1", permissions={}, email="a@b", username="a")
TODAY = date(2026, 12, 13)


def run(c):
    return asyncio.run(c)


@pytest.fixture
def tp(monkeypatch):
    import backend.dependencies as dep
    import backend.trademark_portfolio as m
    new = AsyncMongoMockClient()["tm_cal_test"]
    old = dep.db
    for name, mod in list(sys.modules.items()):
        cur = getattr(mod, "db", None)
        if name.startswith("backend") and (cur is old or isinstance(cur, type(new))):
            monkeypatch.setattr(mod, "db", new, raising=False)
    monkeypatch.setattr(m, "_need_view", lambda u: None)
    sent = []

    async def notify(title, message):
        sent.append(title)
    monkeypatch.setattr(m, "_notify_managers", notify)
    m._sent = sent
    m._db = new
    return m


def seed(tp):
    db = tp._db
    run(db.trademark_sphere.insert_many([
        {"id": "m1", "word_mark": "ZED", "application_number": "111", "class_number": "25", "tm_status": "Registered", "valid_upto": "2026-12-16"},
        {"id": "m2", "word_mark": "OLD", "application_number": "222", "tm_status": "Registered", "valid_upto": "2026-12-01"},
        {"id": "m3", "word_mark": "PEND", "application_number": "333", "tm_status": "Objected", "exam_report_date": "2026-11-28"},
        {"id": "m4", "word_mark": "OPP", "application_number": "444", "tm_status": "Registered", "valid_upto": "2030-01-01", "relation": "opposition"},
    ]))
    run(db.tm_hearings.insert_one({"id": "h1", "application_number": "111", "hearing_date": "2026-12-14", "word_mark": "ZED", "state": "new", "tm_id": "m1"}))


def test_events_merge_every_source(tp):
    seed(tp)
    d = run(tp.add_deadline(tp.DeadlineIn(title="Opposition window NOVA", date="2026-12-22", kind="opposition_window"), USER))
    ev = run(tp._calendar_events(TODAY, date(2026, 12, 1), date(2026, 12, 31)))
    kinds = {(e["kind"], e["title"]) for e in ev}
    assert ("renewal", "ZED") in kinds and ("hearing", "ZED") in kinds and ("reply", "PEND") in kinds
    assert ("opposition_window", "Opposition window NOVA") in kinds
    assert not any(e["title"] == "OPP" for e in ev)                       # opposition-side marks are not the firm's own
    reply = next(e for e in ev if e["kind"] == "reply")
    assert reply["date"] == "2026-12-28" and reply["days_left"] == 15      # report date + one month
    assert [e["date"] for e in ev] == sorted(e["date"] for e in ev)
    run(tp.finish_deadline(d["id"], USER))
    assert not any(e.get("custom") for e in run(tp._calendar_events(TODAY)))


def test_calendar_endpoint_shape(tp):
    seed(tp)
    out = run(tp.calendar("2026-12", USER))                                # uses the live clock, so only the shape is fixed
    assert out["month"] == "2026-12" and out["reminder_days"] == [30, 15, 7, 1]
    assert {"events", "upcoming", "overdue", "counts", "today"} <= set(out)
    assert {e["kind"] for e in out["events"]} >= {"renewal", "hearing", "reply"}


def test_deadline_crud_validates(tp):
    with pytest.raises(Exception):
        run(tp.add_deadline(tp.DeadlineIn(title="x", date="not-a-date"), USER))
    d = run(tp.add_deadline(tp.DeadlineIn(title="File TM-A", date="2026-12-20", kind="filing"), USER))
    run(tp.update_deadline(d["id"], tp.DeadlineIn(title="File TM-A (rev)", date="2026-12-21", kind="filing"), USER))
    assert run(tp._db.tm_deadlines.find_one({"id": d["id"]}))["date"] == "2026-12-21"
    run(tp.delete_deadline(d["id"], USER))
    with pytest.raises(Exception):
        run(tp.delete_deadline(d["id"], USER))


def test_reminders_fire_once_per_milestone(tp):
    seed(tp)
    assert run(tp.send_deadline_reminders(TODAY)) >= 2                    # ZED renewal (3 days) and hearing (1 day)
    n = len(tp._sent)
    assert any("Hearing in 1 day" in t for t in tp._sent) and any("Renewal in 3 days" in t for t in tp._sent)
    assert run(tp.send_deadline_reminders(TODAY)) == 0 and len(tp._sent) == n      # same day: nothing repeats
    from datetime import timedelta
    assert run(tp.send_deadline_reminders(TODAY + timedelta(days=2))) >= 1          # renewal now 1 day away: new milestone
