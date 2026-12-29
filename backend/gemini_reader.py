"""Reading scans and photos with Gemini, kept in one place.

Groq no longer serves the Llama 4 vision models this app asked for, and Google shut down
gemini-2.0-flash on 1 June 2026. The server's Gemini key may be saved under any of KEY_NAMES.
"""
import os

from fastapi import HTTPException

KEY_NAMES = ("GEMINI_API_KEY", "GOOGLE_API_KEY", "GOOGLE_AI_STUDIO_API_KEY", "AIWEAVE_GEMINI_API_KEY")
MODEL = "gemini-3.8-flash"


def gemini_key() -> str:
    for name in KEY_NAMES:
        value = (os.environ.get(name) or "").strip()
        if value:
            return value
    return ""


def vision_model() -> str:
    return (os.environ.get("GEMINI_VISION_MODEL") or MODEL).strip()


async def read_images(images, prompt: str, max_tokens: int = 16384, timeout: int = 120, key: str = "") -> str:
    """Gemini's answer to the prompt about these pictures, given as (base64, mime type) pairs in page order.

    The key travels in a header, never in the address, so it cannot reach the request log.
    """
    import httpx

    key = key or gemini_key()
    if not key:
        raise HTTPException(status_code=500, detail="Gemini API key is not configured on the server.")
    parts = [{"text": prompt}]
    parts += [{"inline_data": {"mime_type": mime, "data": data}} for data, mime in images]
    body = {"contents": [{"role": "user", "parts": parts}],
            "generationConfig": {"temperature": 0.2, "maxOutputTokens": max_tokens}}
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{vision_model()}:generateContent"
    async with httpx.AsyncClient(timeout=timeout) as client:
        resp = await client.post(url, headers={"x-goog-api-key": key, "Content-Type": "application/json"}, json=body)
    if resp.status_code == 429:
        raise HTTPException(status_code=429, detail="Gemini quota exceeded. Please wait a moment and try again.")
    if resp.status_code != 200:
        raise HTTPException(status_code=422, detail=f"Gemini API error {resp.status_code}: {resp.text[:300]}")
    try:
        candidate = resp.json()["candidates"][0]
        text = "".join(p.get("text", "") for p in candidate["content"]["parts"] if isinstance(p, dict) and not p.get("thought"))
    except (KeyError, IndexError, TypeError, ValueError):
        raise HTTPException(status_code=422, detail="Gemini returned an empty response.")
    if candidate.get("finishReason") == "MAX_TOKENS":
        raise HTTPException(status_code=422, detail="The document is too long to read in one go. Please upload fewer pages at a time.")
    return text
