import asyncio
from types import SimpleNamespace

from backend import answer_cache, dependencies
from backend import client_list_cache as watched


def _user(uid, **extra):
    return SimpleNamespace(id=uid, role="staff", company_id="c1", commercial_customer_id="", departments=[],
                           permissions={}, **extra)


def test_an_answer_is_reused_until_its_records_change(monkeypatch):
    monkeypatch.setattr(watched, "_watching", True)
    answer_cache.clear()
    calls = []

    async def compute():
        calls.append(1)
        return {"n": len(calls)}

    async def ask(user, **kw):
        return await answer_cache.answer(dependencies.db, "t", user, ("answer_test",), compute, **kw)

    async def go():
        first = await ask(_user("a"))
        first["n"] = 99                                  # a caller cannot change what is kept
        assert await ask(_user("a")) == {"n": 1}
        assert await ask(_user("b")) == {"n": 2}         # another person has their own answer
        rights = _user("a")
        rights.permissions = {"can_view_all_tasks": True}
        assert await ask(rights) == {"n": 3}             # changed rights are worked out again
        assert await ask(_user("a"), params=("x",)) == {"n": 4}
        watched.changed("answer_test")
        assert await ask(_user("a")) == {"n": 5}
        assert await answer_cache.answer(object(), "t", _user("a"), (), compute) == {"n": 6}   # unwatched: fresh

    asyncio.run(go())
    answer_cache.clear()
