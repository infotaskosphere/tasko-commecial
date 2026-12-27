import asyncio
import pathlib

from backend import groq_models as g
from backend import lead_ai, whatsapp_lead_ai


def test_retired_model_in_a_setting_is_not_used(monkeypatch):
    for name in ("GROQ_TEXT_MODEL", "GROQ_MODEL"):
        monkeypatch.delenv(name, raising=False)
    assert whatsapp_lead_ai._groq_model() == lead_ai._groq_model() == g.TEXT_MODEL
    monkeypatch.setenv("GROQ_MODEL", "llama-3.3-70b-versatile")
    assert whatsapp_lead_ai._groq_model() == g.TEXT_MODEL
    monkeypatch.setenv("GROQ_TEXT_MODEL", "openai/gpt-oss-20b")
    assert lead_ai._groq_model() == "openai/gpt-oss-20b"


def test_reasoning_settings_only_go_to_gpt_oss():
    assert g.tuning(g.TEXT_MODEL) == {"reasoning_effort": "low", "include_reasoning": False}
    assert g.tuning("some-other-model") == {}


def test_whatsapp_lead_request(monkeypatch):
    sent = {}

    class Reply:
        status_code = 200

        def json(self):
            return {"choices": [{"message": {"content": "{}"}}]}

    class Client:
        def __init__(self, **_):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            return False

        async def post(self, url, headers, json):
            sent.update(json)
            return Reply()

    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    monkeypatch.delenv("GROQ_TEXT_MODEL", raising=False)
    monkeypatch.delenv("GROQ_MODEL", raising=False)
    monkeypatch.setattr(whatsapp_lead_ai.httpx, "AsyncClient", Client)
    assert asyncio.run(whatsapp_lead_ai._call_groq("Reply in JSON")) == "{}"
    assert sent["model"] == g.TEXT_MODEL and sent["reasoning_effort"] == "low" and sent["include_reasoning"] is False
    assert sent["response_format"] == {"type": "json_object"}


def test_no_feature_still_asks_for_a_retired_model():
    root = pathlib.Path(g.__file__).parent
    left = [str(p.relative_to(root)) for p in root.rglob("*.py")
            if "tests" not in p.parts and p.name != "groq_models.py"
            and any(m in p.read_text(encoding="utf-8", errors="ignore") for m in g.RETIRED)]
    assert left == []
