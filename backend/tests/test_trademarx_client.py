import asyncio

import httpx
import pytest

from backend.services import trademarx_client as tmx

BASE = "https://admin.trademarx.in/api/public/v1/trademarks"


def _patch(monkeypatch, handler):
    monkeypatch.setenv("TRADEMARX_API_KEY", "test-key")
    monkeypatch.setattr(tmx, "_QUOTA", {})
    calls = []

    def wrapped(req):
        calls.append(req)
        return handler(req)

    real = httpx.AsyncClient

    class Client(real):
        def __init__(self, *a, **k):
            k["transport"] = httpx.MockTransport(wrapped)
            super().__init__(*a, **k)

    monkeypatch.setattr(tmx.httpx, "AsyncClient", Client)
    return calls


def _quota(remaining, limit=200, reset=4102444800):
    return {"X-RateLimit-Limit": str(limit), "X-RateLimit-Remaining": str(remaining), "X-RateLimit-Reset": str(reset)}


def test_sends_the_key_as_x_api_key_and_reports_shapes_only(monkeypatch):
    def handler(req):
        assert req.headers["x-api-key"] == "test-key" and "authorization" not in req.headers
        if req.url.path.endswith("/search"):
            return httpx.Response(200, json=[{"applicationNo": "1234567", "name": "X"}], headers=_quota(150))
        if req.url.path.endswith("/status"):
            return httpx.Response(200, json={"applicationNo": "1234567"}, headers=_quota(40, 50))
        return httpx.Response(200, json=[], headers=_quota(199))
    _patch(monkeypatch, handler)
    report = asyncio.run(tmx.self_test())
    assert report["working"] is True and report["search"]["count"] == 1
    assert "1234567" not in str(report)
    q = tmx.quota()
    assert q["search"]["remaining"] == 150 and q["status"]["remaining"] == 40 and q["status"]["limit"] == 50


def test_stops_calling_once_the_days_limit_is_used(monkeypatch):
    calls = _patch(monkeypatch, lambda req: httpx.Response(429, json={"message": "slow down"}, headers={"Retry-After": "3600"}))
    with pytest.raises(tmx.TradeMarxError) as first:
        asyncio.run(tmx.status("1234567"))
    assert first.value.status == 429 and len(calls) == 1
    with pytest.raises(tmx.TradeMarxError) as second:
        asyncio.run(tmx.status("7654321"))
    assert second.value.status == 429 and len(calls) == 1  # refused locally, no request spent
    assert tmx.available("search") is True                  # each kind has its own quota


def test_journal_follows_the_link_header_until_the_last_page(monkeypatch):
    def handler(req):
        page = int(req.url.params.get("page", 0))
        headers = {**_quota(190 - page), "X-Total-Count": "45"}
        if page < 2:
            headers["Link"] = f'<{BASE}/journal?journalNo=2251&page={page + 1}>; rel="next"'
        rows = [{"applicationNo": str(page * 100 + i), "name": f"M{i}"} for i in range(20 if page < 2 else 5)]
        return httpx.Response(200, json=rows, headers=headers)
    calls = _patch(monkeypatch, handler)
    out = asyncio.run(tmx.journal_all("2251"))
    assert out["pages"] == 3 and len(out["records"]) == 45 and out["total"] == 45 and out["complete"] is True
    assert [c.url.params.get("page") for c in calls] == [None, "1", "2"]


def test_journal_reading_pauses_when_quota_runs_low(monkeypatch):
    def handler(req):
        page = int(req.url.params.get("page", 0))
        return httpx.Response(200, json=[{"applicationNo": str(page)}],
                              headers={**_quota(6 - page), "Link": f'<{BASE}/journal?journalNo=1&page={page + 1}>; rel="next"'})
    _patch(monkeypatch, handler)
    out = asyncio.run(tmx.journal_all("1", reserve=4))
    assert out["complete"] is False and out["pages"] == 3  # 6, 5, 4 left → stops at the reserve of 4


def test_needs_a_key_and_digit_application_numbers(monkeypatch):
    _patch(monkeypatch, lambda req: httpx.Response(200, json={}))
    with pytest.raises(tmx.TradeMarxError):
        asyncio.run(tmx.status("12a"))
    monkeypatch.delenv("TRADEMARX_API_KEY")
    assert asyncio.run(tmx.self_test()) == {"configured": False, "base_url": tmx.BASE_URL}
