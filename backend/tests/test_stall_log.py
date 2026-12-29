import asyncio
import gc
import logging
import time

from backend import db_timing


def test_cleanups_are_timed_and_small_ones_left_out(monkeypatch):
    clock = iter([10.0, 10.5, 20.0, 20.001])
    monkeypatch.setattr(db_timing.time, "perf_counter", lambda: next(clock))
    db_timing._cleanups.clear()
    began = time.monotonic()
    for _ in range(2):
        db_timing._note_cleanup("start", {"generation": 2})
        db_timing._note_cleanup("stop", {"generation": 2})
    total, longest, count = db_timing.cleanup_since(began)
    assert count == 1 and 499 < total < 501 and longest == total


def test_a_stuck_server_is_logged_with_its_reason(monkeypatch, caplog):
    monkeypatch.setattr(db_timing, "STALL_MS", 300.0)
    monkeypatch.setattr(db_timing, "_watching_stalls", False)

    async def run():
        await db_timing.watch_stalls()
        await asyncio.sleep(0.3)
        time.sleep(0.9)                 # stuck, but not working
        await asyncio.sleep(0.4)

    try:
        with caplog.at_level(logging.WARNING, logger="db_timing"):
            asyncio.run(run())
    finally:
        while db_timing._note_cleanup in gc.callbacks:
            gc.callbacks.remove(db_timing._note_cleanup)
    text = caplog.text
    assert "server busy for over 300 ms" in text
    assert "processor time" in text and "memory clean-ups" in text
