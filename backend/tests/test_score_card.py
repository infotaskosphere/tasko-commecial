"""The score card counts what people actually did, and shows how."""
from datetime import date

from backend.score_card import finished_on_time, score_user


def test_finishing_on_the_due_date_is_on_time():
    assert finished_on_time("2026-12-21", "2026-12-21T18:40:00+05:30") is True
    assert finished_on_time("2026-12-22T00:00:00", "2026-12-22T23:50:00+05:30") is True
    assert finished_on_time("2026-12-21", "2026-12-22T09:00:00+05:30") is False
    assert finished_on_time("", "2026-12-22T09:00:00+05:30") is None
    assert finished_on_time("2026-12-21", None) is False


def _score(**over):
    data = dict(attendance=[], desktop_logs=[], tasks=[], todos=[], holidays=set(),
                start=date(2026, 12, 1), today=date(2026, 12, 4))
    data.update(over)
    return score_user(**data)


def test_rows_add_up_to_the_total_with_the_absence_penalty_shown():
    result = _score(
        attendance=[
            {"date": "2026-12-01", "status": "present", "duration_minutes": 480},
            {"date": "2026-12-02", "status": "present", "is_late": True, "duration_minutes": 420},
            {"date": "2026-12-03", "status": "absent"},
        ],
        tasks=[{"title": "A", "status": "completed", "due_date": "2026-12-02",
                "completed_at": "2026-12-02T17:00:00+05:30"},
               {"title": "B", "status": "pending", "due_date": "2026-12-09"}],
    )
    evidence = result["evidence"]
    assert evidence["penalty"] == 2 and evidence["absent_days"] == ["2026-12-03"]
    assert round(sum(p["points"] for p in evidence["parts"]) - evidence["penalty"] + evidence["bonus"], 1) == result["overall_score"]
    # Today (4th) has nothing recorded yet, so it is not held against the person.
    assert result["attendance_percent"] == 66.7
    assert result["task_completion_percent"] == 50.0 and result["todo_ontime_percent"] == 100.0
    assert [w["title"] for w in evidence["work"]] == ["A", "B"]


def test_a_punched_in_row_beats_an_automatic_absent_one():
    result = _score(attendance=[
        {"date": "2026-12-01", "status": "absent"},
        {"date": "2026-12-01", "status": "present", "duration_minutes": 60},
    ])
    assert result["auto_absent_count"] == 0 and result["total_hours"] == 1.0
