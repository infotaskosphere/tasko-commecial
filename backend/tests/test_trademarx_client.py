import asyncio

import httpx
import pytest

from backend.services import trademarx_client as tmx


@pytest.fixture
def mock_tmx(monkeypatch):
    monkeypatch.setenv("TRADEMARX_API_KEY", "test-key")
    monkeypatch.setattr(tmx, "_working_style", None)
    calls = []

    def handler(req):
        calls.append(req)
        if req.headers.get("authorization"):  # this server wants X-API-Key
            return httpx.Response(401, json={"message": "bad key"})
        if req.url.path.endswith("/search"):
            return httpx.Response(200, json={"data": [{"applicationNo": "1234567", "journalNo": "2200"}], "total": 1})
        if req.url.path.endswith("/status"):
            return httpx.Response(200, json={"applicationNo": "1234567", "status": "Registered"})
        return httpx.Response(200, json={"data": []})

    real = httpx.AsyncClient

    class Client(real):
        def __init__(self, *a, **k):
            k["transport"] = httpx.MockTransport(handler)
            super().__init__(*a, **k)

    monkeypatch.setattr(tmx.httpx, "AsyncClient", Client)
    return calls


def test_self_test_reports_all_three_and_learns_the_header(mock_tmx):
    report = asyncio.run(tmx.self_test())
    assert report["working"] is True
    assert report["search"]["auth"] == "x-api-key" and report["search"]["count"] == 1
    assert report["status"]["http"] == 200 and report["journal"]["http"] == 200
    # Bearer tried once, then X-API-Key remembered for the rest
    assert sum(1 for r in mock_tmx if r.headers.get("authorization")) == 1
    assert "1234567" not in str(report)  # shapes only — no record values in logs


def test_status_rejects_non_digits_and_needs_a_key(mock_tmx, monkeypatch):
    with pytest.raises(tmx.TradeMarxError):
        asyncio.run(tmx.status("12a"))
    monkeypatch.delenv("TRADEMARX_API_KEY")
    assert asyncio.run(tmx.self_test()) == {"configured": False, "base_url": tmx.BASE_URL}
