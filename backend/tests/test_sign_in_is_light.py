"""Signing in must not rewrite the set-up administrator's password every time, and must still follow a new one."""
import asyncio

import pytest

pytest.importorskip("mongomock_motor")

from backend.tests.e2e_env import swapped_database  # noqa: E402


def test_the_set_up_password_is_written_only_when_it_differs():
    # the stand-ins are taken off again before the shared test database is, or they would outlive it
    with swapped_database("bootstrap"), pytest.MonkeyPatch.context() as monkeypatch:
        from backend.server_modules.routes import auth_routes

        writes = []

        class Users:
            def __init__(self):
                self.row = {"_id": 1, "email": "boss@sample.test", "role": "admin", "status": "active",
                            "bootstrap_managed": True}

            async def find_one(self, *_a, **_k):
                return dict(self.row)

            async def update_one(self, _query, change):
                writes.append(change["$set"])
                self.row.update(change["$set"])

        class Db:
            users = Users()

        monkeypatch.setattr(auth_routes, "db", Db())
        monkeypatch.setenv("SAAS_BOOTSTRAP_ADMIN_EMAIL", "boss@sample.test")
        monkeypatch.setenv("SAAS_BOOTSTRAP_ADMIN_PASSWORD", "first-made-up-word")

        async def twice():
            await auth_routes._sync_saas_bootstrap_password()
            await auth_routes._sync_saas_bootstrap_password()

        asyncio.run(twice())
        assert len(writes) == 1
        monkeypatch.setenv("SAAS_BOOTSTRAP_ADMIN_PASSWORD", "second-made-up-word")
        asyncio.run(twice())
        assert len(writes) == 2
        assert auth_routes._verify_saas_password("second-made-up-word", Db.users.row)
