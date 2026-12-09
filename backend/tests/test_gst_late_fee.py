import importlib.util
from datetime import date
from pathlib import Path

_p = Path(__file__).resolve().parents[1] / "gst_annual" / "late_fee.py"
_s = importlib.util.spec_from_file_location("late_fee_mod", _p)
lf = importlib.util.module_from_spec(_s)
_s.loader.exec_module(lf)

DUE = lf.due_date_for(2026)


def test_due_date_is_31_december_after_the_year():
    assert DUE == date(2026, 12, 31)


def test_on_time_has_no_fee():
    r = lf.compute_late_fee(3e7, None, DUE, date(2026, 12, 31))
    assert r["days_late"] == 0 and r["total"] == 0


def test_small_taxpayer_per_day_then_cap():
    # Rs 4 crore turnover: Rs 25/day per head, cap 0.02% = Rs 8,000 per head
    r = lf.compute_late_fee(4e7, None, DUE, date(2027, 1, 11))
    assert r["days_late"] == 11 and r["cgst"] == 275 and r["total"] == 550 and not r["capped"]
    r = lf.compute_late_fee(4e7, None, DUE, date(2027, 12, 31))
    assert r["cgst"] == 8000 and r["total"] == 16000 and r["capped"]


def test_mid_and_large_slabs():
    assert lf.compute_late_fee(1e8, None, DUE, date(2027, 1, 2))["per_day_per_head"] == 50
    r = lf.compute_late_fee(5e8, None, DUE, date(2027, 1, 2))
    assert r["per_day_per_head"] == 100 and r["cap_percent_per_head"] == 0.25


def test_state_turnover_drives_the_cap():
    r = lf.compute_late_fee(4e7, 1e7, DUE, date(2027, 12, 31))
    assert r["cap_per_head"] == 2000
