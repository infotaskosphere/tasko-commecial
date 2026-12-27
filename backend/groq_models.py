"""Which Groq model the text features ask for, kept in one place.

Groq retired llama-3.3-70b-versatile for free and developer accounts on 16 August 2026;
openai/gpt-oss-120b is the replacement it recommends. It reads text only, so image reading is not covered here.
"""
import os

TEXT_MODEL = "openai/gpt-oss-120b"
RETIRED = frozenset({"llama-3.3-70b-versatile", "llama-3.1-8b-instant"})


def text_model(*env_names: str) -> str:
    """The model named by the first of these settings, unless Groq has retired it; else TEXT_MODEL."""
    for name in env_names:
        value = (os.environ.get(name) or "").strip()
        if value and value not in RETIRED:
            return value
    return TEXT_MODEL


def tuning(model: str) -> dict:
    """gpt-oss thinks before answering and that thinking uses up max_tokens, so ask for little and leave it out."""
    return {"reasoning_effort": "low", "include_reasoning": False} if model.startswith("openai/gpt-oss") else {}
