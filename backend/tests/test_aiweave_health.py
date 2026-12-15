from types import SimpleNamespace as NS

from backend.ai.omni import health


def _c(provider, aid, model):
    return ({"provider": provider, "id": aid}, NS(id=model))


def setup_function(_):
    health.reset()


def test_the_model_that_answered_goes_first_and_a_hanging_one_goes_last():
    cands = [_c("gemini", "a1", "gemini-3.8-flash"), _c("gemini", "a2", "gemini-3.8-flash"),
             _c("gemini", "a1", "gemini-2.5-flash"), _c("gemini", "a1", "gemini-flash-lite-latest"), _c("openai", "o1", "gpt-x")]
    assert [m.id for _a, m in health.order(cands)] == ["gemini-3.8-flash", "gemini-3.8-flash", "gemini-2.5-flash", "gemini-flash-lite-latest", "gpt-x"]
    health.mark_failed("gemini", "a1", "gemini-3.8-flash", "TIMEOUT")                 # hung once: every account skips it for a while
    health.mark_failed("gemini", "a1", "gemini-2.5-flash", "UNKNOWN_ERROR", "404 This model is no longer available to new users")
    health.mark_ok("gemini", "gemini-flash-lite-latest", 2300)
    assert [m.id for _a, m in health.order(cands)] == ["gemini-flash-lite-latest", "gpt-x", "gemini-3.8-flash", "gemini-3.8-flash", "gemini-2.5-flash"]


def test_quota_problems_only_count_for_that_account_and_expire():
    cands = [_c("gemini", "a1", "m"), _c("gemini", "a2", "m")]
    health.mark_failed("gemini", "a1", "m", "QUOTA_EXHAUSTED", now=1000)
    assert [a["id"] for a, _m in health.order(cands, now=1010)] == ["a2", "a1"]
    assert [a["id"] for a, _m in health.order(cands, now=1000 + 301)] == ["a1", "a2"]   # penalty over
    health.mark_ok("gemini", "m", 10, now=1000)
    health.mark_failed("gemini", "a2", "m", "TIMEOUT", now=1100)
    health.mark_ok("gemini", "m", 10, now=1200)                                          # answered again: forgiven at once
    assert not health.is_bad("gemini", "a2", "m", now=1201)
