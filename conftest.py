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
