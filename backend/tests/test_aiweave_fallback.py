"""A rejected key must not burn the attempt budget on the same account's other models."""
import asyncio

from backend.ai.omni import engine as eng
from backend.ai.omni.adapters.base import ProviderError
from backend.ai.omni.models import OmniRequest


class FakeCap:
    def __init__(self, mid):
        self.id, self.name = mid, mid


class FakeAdapter:
    def __init__(self, behaviour):
        self.behaviour, self.calls = behaviour, []

    def validate_request(self, req, model):
        pass

    async def stream_response(self, account, key, model, req, timeout=0):
        self.calls.append(model)
        err = self.behaviour(model)
        if err:
            raise err
        from backend.ai.omni.models import OmniStreamChunk
        yield OmniStreamChunk(id="c1", event="chunk", delta="hello")
        yield OmniStreamChunk(id="c2", event="finish", finish_reason="stop")


def build(monkeypatch, gem_err):
    from backend.ai.omni import health
    health.reset()   # what earlier tests taught the router must not leak in
    gem = {"id": "g", "provider": "gemini", "credential_encrypted": "x"}
    grq = {"id": "q", "provider": "groq", "credential_encrypted": "x"}
    cands = [(gem, FakeCap(f"gem-{i}")) for i in range(10)] + [(grq, FakeCap("llama"))]
    adapters = {"gemini": FakeAdapter(lambda m: gem_err), "groq": FakeAdapter(lambda m: None)}
    monkeypatch.setattr(eng.CANDIDATE_SELECTOR, "build_candidate_list", lambda *a, **k: cands)
    monkeypatch.setattr(eng.ADAPTER_REGISTRY, "get_adapter", lambda pid: adapters[pid])
    touched = []

    async def touch(account, ok, kind=None, **kw):
        touched.append((account["id"], ok, kind))

    async def rec(*a, **k):
        return "exec1"
    return eng.FallbackEngine(lambda s: "k", touch, rec), adapters, touched


async def collect(engine):
    req = OmniRequest(prompt="hi") if "prompt" in OmniRequest.model_fields else OmniRequest(messages=[{"role": "user", "content": "hi"}])
    return [c async for c in engine.stream_request(req, [], [], {})]


def test_rejected_key_skips_remaining_models_and_reaches_next_provider(monkeypatch):
    engine, adapters, touched = build(monkeypatch, ProviderError("AUTH_REQUIRED", "403", 403))
    events = asyncio.run(collect(engine))
    assert adapters["gemini"].calls == ["gem-0"]            # one try, not ten
    assert adapters["groq"].calls == ["llama"]              # and the next provider got its turn
    assert events[-1].event == "done" and events[-1].provider == "groq"


def test_model_level_error_still_tries_the_next_model(monkeypatch):
    engine, adapters, _ = build(monkeypatch, ProviderError("PROVIDER_UNAVAILABLE", "boom", 503, retryable=True))
    asyncio.run(collect(engine))
    assert len(adapters["gemini"].calls) == 10


def test_trail_summary_is_plain_and_secret_free():
    from backend.ai.omni.models import FallbackAttempt
    t = [FallbackAttempt(attempt=i, provider="gemini", model=f"m{i}", status="AUTH_REQUIRED", reason="key=SECRET") for i in range(3)]
    t.append(FallbackAttempt(attempt=4, provider="groq", model="l", status="RATE_LIMITED", reason="x"))
    s = eng.summarize_trail(t)
    assert s == "gemini: the key was rejected (3 tries); groq: rate limited" and "SECRET" not in s


def test_non_chat_models_are_never_candidates():
    from backend.ai.omni.registry import is_chat_model
    for bad in ("gemini-2.5-flash-preview-tts", "gemini-2.5-flash-image", "text-embedding-004", "whisper-large-v3", "llama-guard-3-8b", "gemini-3-pro-image-preview", "dall-e-3"):
        assert not is_chat_model(bad), bad
    for ok in ("gemini-2.5-flash", "gemini-3.8-flash", "llama-3.3-70b-versatile", "gpt-5.6-sol", "claude-sonnet-5", "mistral-large-latest", "deepseek-chat", "openrouter/auto"):
        assert is_chat_model(ok), ok


def test_selector_drops_non_chat_discovered_models():
    from backend.ai.omni.selector import CANDIDATE_SELECTOR
    acct = {"id": "g", "provider": "gemini", "enabled": True, "status": "CONNECTED", "health": "HEALTHY", "allowed_task_types": ["*"], "capabilities": ["chat"]}
    disc = [{"provider": "gemini", "id": "gemini-2.5-flash-preview-tts"}, {"provider": "gemini", "id": "gemini-2.5-flash-image"}]
    req = OmniRequest(prompt="hi") if "prompt" in OmniRequest.model_fields else OmniRequest(messages=[{"role": "user", "content": "hi"}])
    ids = [m.id for _, m in CANDIDATE_SELECTOR.build_candidate_list(req, [acct], disc, {})]
    assert ids and not any(("tts" in i or "image" in i) for i in ids)
