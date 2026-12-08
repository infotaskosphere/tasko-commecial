"""Shared test setup."""
import pytest


@pytest.fixture(autouse=True)
def _fresh_auth_cache():
    """Tests edit their fake registries by hand: never reuse login lookups across tests."""
    try:
        from backend import auth_cache
        auth_cache.clear()
    except Exception:
        pass
    yield


@pytest.fixture(autouse=True)
def _offline_cause_list(monkeypatch):
    """Tests never call IP India: the hearing cause list is empty unless a test supplies one."""
    try:
        from backend import tm_hearings
    except Exception:
        yield
        return

    async def empty(force=False):
        return {"day": None, "rows": [], "fetched_at": None, "error": None}

    monkeypatch.setattr(tm_hearings, "fetch_cause_list", empty)
    yield
