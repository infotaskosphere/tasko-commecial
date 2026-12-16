import asyncio, os
import pytest
from fastapi import HTTPException
from backend.meetrix import ai


class _R:
    def __init__(self, code, text="hello"):
        self.status_code = code
        self._t = text
    def json(self):
        return {"candidates": [{"content": {"parts": [{"text": self._t}]}}]}


def _go(coro):
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()
        asyncio.set_event_loop(asyncio.new_event_loop())   # keep a current loop for tests that call get_event_loop()


def _client(codes):
    calls = []
    class C:
        async def __aenter__(self): return self
        async def __aexit__(self, *a): return False
        async def post(self, url, **kw):
            calls.append(url.split("/models/")[1].split(":")[0])
            return _R(codes.pop(0))
    return C, calls


def _run(codes, monkeypatch):
    import httpx
    C, calls = _client(codes)
    monkeypatch.setattr(httpx, "AsyncClient", lambda **k: C())
    monkeypatch.setenv("MEETRIX_GEMINI_API_KEY", "test-key")
    monkeypatch.setattr(ai, "_working_model", None)
    async def nosleep(_): return None
    monkeypatch.setattr(asyncio, "sleep", nosleep)
    return calls


def test_overloaded_model_falls_back_to_next(monkeypatch):
    calls = _run([503, 200], monkeypatch)
    out = _go(ai._generate([{"text": "x"}]))
    assert out == "hello" and len(calls) == 2 and calls[0] != calls[1]


def test_rate_limit_falls_back_to_next(monkeypatch):
    calls = _run([429, 200], monkeypatch)
    assert _go(ai._generate([{"text": "x"}])) == "hello"


def test_all_busy_reports_busy_not_unreachable(monkeypatch):
    _run([503] * 20, monkeypatch)
    with pytest.raises(HTTPException) as e:
        _go(ai._generate([{"text": "x"}]))
    assert e.value.status_code == 503 and "busy" in e.value.detail


def test_bad_key_message(monkeypatch):
    _run([403], monkeypatch)
    with pytest.raises(HTTPException) as e:
        _go(ai._generate([{"text": "x"}]))
    assert "API key" in e.value.detail


# ── Groq Whisper backup ────────────────────────────────────────────────────
class _G:
    def __init__(self, code, text="namaste"):
        self.status_code, self._t = code, text
    def json(self):
        return {"text": self._t}


def _groq_client(codes, seen):
    class C:
        async def __aenter__(self): return self
        async def __aexit__(self, *a): return False
        async def post(self, url, **kw):
            seen.append((url, kw.get("headers", {}).get("Authorization"), kw.get("data", {})))
            return _G(codes.pop(0))
    return C


def _env(monkeypatch, gemini=True, groq=("g-key",)):
    for n in ("MEETRIX_GEMINI_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY", "MEETRIX_GROQ_API_KEY") + tuple(
            f"AIWEAVE_GROQ_API_KEY{s}" for s in ("", "_2", "_3", "_4", "_5", "_6", "_7", "_8")):
        monkeypatch.delenv(n, raising=False)
    if gemini:
        monkeypatch.setenv("MEETRIX_GEMINI_API_KEY", "gem")
    for i, k in enumerate(groq):
        monkeypatch.setenv("MEETRIX_GROQ_API_KEY" if i == 0 else f"AIWEAVE_GROQ_API_KEY_{i + 1}", k)


def test_busy_gemini_hands_the_segment_to_groq(monkeypatch):
    import httpx
    _env(monkeypatch)
    seen = []

    async def busy(*a, **k):
        raise HTTPException(status_code=503, detail="Gemini is busy right now. Please try again in a minute.")
    monkeypatch.setattr(ai, "_generate", busy)
    monkeypatch.setattr(httpx, "AsyncClient", lambda **k: _groq_client([200], seen)())
    text, engine = _go(ai.transcribe_audio_ex(b"abc", "audio/webm;codecs=opus", "hi", ["Taskosphere"]))
    assert (text, engine) == ("namaste", "groq")
    url, auth, data = seen[0]
    assert url.endswith("/audio/transcriptions") and auth == "Bearer g-key"
    assert data["model"] == "whisper-large-v3-turbo" and data["language"] == "hi" and "Taskosphere" in data["prompt"]


def test_groq_alone_works_when_gemini_is_not_set_up(monkeypatch):
    import httpx
    _env(monkeypatch, gemini=False)
    monkeypatch.setattr(httpx, "AsyncClient", lambda **k: _groq_client([200], [])())
    assert _go(ai.transcribe_audio_ex(b"abc", "audio/webm", "mixed", []))[1] == "groq"      # "mixed" sends no language so Whisper can code-switch


def test_rate_limited_groq_key_moves_to_the_next_key(monkeypatch):
    import httpx
    _env(monkeypatch, gemini=False, groq=("k1", "k2"))
    seen = []
    monkeypatch.setattr(httpx, "AsyncClient", lambda **k: _groq_client([429, 200], seen)())
    assert _go(ai.transcribe_audio_ex(b"abc", "audio/webm", "", []))[0] == "namaste"
    assert [a for _, a, _ in seen] == ["Bearer k1", "Bearer k2"]


def test_gemini_working_means_groq_is_not_called(monkeypatch):
    _env(monkeypatch)

    async def fine(*a, **k):
        return " hello "
    monkeypatch.setattr(ai, "_generate", fine)
    assert _go(ai.transcribe_audio_ex(b"abc", "audio/webm", "", [])) == ("hello", "gemini")


def test_both_engines_failing_reports_geminis_reason(monkeypatch):
    import httpx
    _env(monkeypatch)

    async def busy(*a, **k):
        raise HTTPException(status_code=503, detail="Gemini is busy right now. Please try again in a minute.")
    monkeypatch.setattr(ai, "_generate", busy)
    monkeypatch.setattr(httpx, "AsyncClient", lambda **k: _groq_client([500], [])())
    with pytest.raises(HTTPException) as e:
        _go(ai.transcribe_audio_ex(b"abc", "audio/webm", "", []))
    assert "busy" in e.value.detail


def test_nothing_configured_keeps_the_old_signal(monkeypatch):
    _env(monkeypatch, gemini=False, groq=())
    with pytest.raises(HTTPException) as e:
        _go(ai.transcribe_audio_ex(b"abc", "audio/webm", "", []))
    assert e.value.detail == "gemini_not_configured"


def test_groq_prompt_is_kept_short_and_dropped_if_groq_refuses_it(monkeypatch):
    import httpx
    _env(monkeypatch, gemini=False)
    seen = []
    monkeypatch.setattr(httpx, "AsyncClient", lambda **k: _groq_client([400, 200], seen)())
    long_terms = ["\u0a97\u0ac1\u0a9c\u0ab0\u0abe\u0aa4\u0ac0" * 40]
    assert _go(ai._groq_transcribe(b"abc", "audio/webm", "gu", long_terms)) == "namaste"
    assert len(seen[0][2]["prompt"]) <= 180 and "prompt" not in seen[1][2]
