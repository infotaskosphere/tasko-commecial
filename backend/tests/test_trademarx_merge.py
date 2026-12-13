"""TradeMarx stays the source of truth; the registry lookup only fills what it lacks."""
import asyncio

import backend.trademark_portfolio as tp


def run(c):
    return asyncio.run(c)


def _setup(monkeypatch, scrape_result):
    monkeypatch.setattr(tp.tmx, "configured", lambda: True)

    async def status(num):
        return {"applicationNo": num, "name": "PRODIGIST", "tmClass": "35", "trademarkStatus": "Registered", "proprietorName": "ACME"}
    monkeypatch.setattr(tp.tmx, "status", status)
    calls = []

    async def scrape(num, _):
        calls.append(num)
        if isinstance(scrape_result, Exception):
            raise scrape_result
        return scrape_result
    import backend.trademark_sphere as ts
    monkeypatch.setattr(ts, "scrape_trademark", scrape)
    return calls


def test_gaps_are_filled_and_tradeMarx_values_win(monkeypatch):
    calls = _setup(monkeypatch, {"source": "quickcompany", "word_mark": "OTHER NAME", "tm_status": "Pending", "valid_upto": "2034-01-01",
                                 "exam_report_date": "2026-05-01"})
    out = run(tp._fetch_details("123"))
    assert out["word_mark"] == "PRODIGIST" and out["tm_status"] == "Registered"     # TradeMarx wins
    assert out["valid_upto"] == "2034-01-01" and out["exam_report_date"] == "2026-05-01"   # gaps filled
    assert out["scrape_source"].startswith("trademarx+") and calls == ["123"]


def test_failed_lookup_changes_nothing_and_scheduled_checks_skip_it(monkeypatch):
    _setup(monkeypatch, RuntimeError("down"))
    out = run(tp._fetch_details("123"))
    assert out["word_mark"] == "PRODIGIST" and out["scrape_source"] == "trademarx"
    calls = _setup(monkeypatch, {"valid_upto": "2034-01-01"})
    out = run(tp._fetch_details("123", scrape=False))
    assert calls == [] and "valid_upto" not in out or not out["valid_upto"]
