import asyncio
import io
import sys
import types

import pytest
from fastapi import HTTPException
from PIL import Image

from backend import ai_document_reader, client_portal, gemini_reader, purchases, recruitment
from backend.ai import ai_provider


@pytest.fixture
def only_aiweave_key(monkeypatch):
    for name in gemini_reader.KEY_NAMES + ("AI_PROVIDER", "GEMINI_VISION_MODEL", "GROQ_VISION_MODEL"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("AIWEAVE_GEMINI_API_KEY", "test-key")
    monkeypatch.setenv("GROQ_API_KEY", "test-groq")


def fake_gemini(monkeypatch, reply, finish="STOP", status=200):
    seen = {}

    class Reply:
        status_code = status
        text = "refused"

        def json(self):
            return {"candidates": [{"finishReason": finish, "content": {"parts": [{"text": "hmm", "thought": True}, {"text": reply}]}}]}

    class Client:
        def __init__(self, **_):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            return False

        async def post(self, url, headers, json):
            seen.update(url=url, headers=headers, body=json)
            return Reply()

    import httpx
    monkeypatch.setattr(httpx, "AsyncClient", Client)
    return seen


def test_aiweave_key_is_used_and_never_put_in_the_address(only_aiweave_key, monkeypatch):
    seen = fake_gemini(monkeypatch, "the words on the page")
    assert ai_provider.get_provider() == "gemini" and ai_document_reader._provider() == "gemini"
    for read in (ai_document_reader._groq_vision("aGk=", "image/jpeg", "read"),
                 ai_provider.ocr_pages([("aGk=", "image/jpeg")], "read")):
        assert asyncio.run(read) == "the words on the page"
        assert "test-key" not in seen["url"] and seen["headers"]["x-goog-api-key"] == "test-key"


def test_a_cut_off_reading_is_refused_rather_than_returned_short(only_aiweave_key, monkeypatch):
    fake_gemini(monkeypatch, "half a page", finish="MAX_TOKENS")
    with pytest.raises(HTTPException) as e:
        asyncio.run(gemini_reader.read_images([("aGk=", "image/jpeg")], "read"))
    assert "fewer pages" in e.value.detail


def test_gemini_error_is_shown_not_a_retired_groq_model(only_aiweave_key, monkeypatch):
    fake_gemini(monkeypatch, "", status=400)
    for read in (ai_document_reader._groq_vision("aGk=", "image/jpeg", "read"),
                 ai_provider.vision_multipage([("aGk=", "image/jpeg")], "read")):
        with pytest.raises(HTTPException) as e:
            asyncio.run(read)
        assert e.value.detail.startswith("Gemini API error 400")


def scanned_pdf():
    out = io.BytesIO()
    Image.new("RGB", (200, 280), "white").save(out, "PDF")
    return out.getvalue()


def test_scanned_resume_is_read_by_gemini(only_aiweave_key, monkeypatch):
    async def read(images, prompt, **_):
        assert len(images) == 1 and images[0][1] == "image/jpeg"
        return '```json\n{"full_name": "Asha Sample"}\n```' if "JSON" in prompt else "Asha Sample\nAccountant"

    monkeypatch.setattr(recruitment, "read_images", read)
    assert asyncio.run(recruitment._extract_resume_text(scanned_pdf(), "cv.pdf")) == "Asha Sample\nAccountant"
    assert asyncio.run(recruitment._vision_structured_resume(["aGk="], "cv.pdf")) == {"full_name": "Asha Sample"}


def test_portal_picture_is_sorted_by_gemini(only_aiweave_key, monkeypatch):
    async def read(images, prompt, **_):
        return '{"suggested_folder": "GST", "document_type": "GST certificate", "confidence": "high"}'

    monkeypatch.setattr(client_portal, "read_images", read)
    png = io.BytesIO()
    Image.new("RGB", (40, 40), "white").save(png, "PNG")
    found = asyncio.run(client_portal._ai_classify_document("scan.png", png.getvalue(), "image/png", ["GST", "Documents"]))
    assert found["document_type"] == "GST certificate" and found["suggested_folder"] == "GST"


def text_pdf():
    from reportlab.pdfgen import canvas
    out = io.BytesIO()
    page = canvas.Canvas(out)
    page.drawString(72, 700, "Asha Sample, Accountant, GST returns and bank statement work")
    page.save()
    return out.getvalue()


def test_text_readers_use_the_same_key_and_a_model_google_still_serves(only_aiweave_key, monkeypatch):
    used = []

    class Model:
        def __init__(self, name):
            used.append(name)

        async def generate_content_async(self, prompt):
            return types.SimpleNamespace(text='{"suggested_folder": "GST", "full_name": "Asha Sample"}')

    fake = types.ModuleType("google.generativeai")
    fake.configure = lambda api_key: used.append(api_key)
    fake.GenerativeModel = Model
    import google
    monkeypatch.setitem(sys.modules, "google.generativeai", fake)
    monkeypatch.setattr(google, "generativeai", fake, raising=False)

    pdf = text_pdf()
    asyncio.run(recruitment._extract_resume_text(pdf, "cv.pdf"))
    assert asyncio.run(recruitment._ai_structure_resume("Asha Sample"))["full_name"] == "Asha Sample"
    asyncio.run(recruitment._ai_assess_resume("Asha Sample", "Accountant"))
    assert asyncio.run(purchases._ai_extract_fields("Invoice"))["full_name"] == "Asha Sample"
    assert asyncio.run(client_portal._ai_classify_document("a.pdf", pdf, "application/pdf", ["GST"]))["suggested_folder"] == "GST"
    assert used.count("test-key") == 5 and used.count(gemini_reader.MODEL) == 5


def test_scanned_resume_upload_route(only_aiweave_key, monkeypatch):
    async def read(images, prompt, **_):
        return '{"full_name": "Asha Sample"}' if "JSON" in prompt else "Asha Sample\nAccountant"

    async def upload(*_, **__):
        return scanned_pdf()

    async def no_ai(*_, **__):
        return {}

    monkeypatch.setattr(recruitment, "read_images", read)
    monkeypatch.setattr(recruitment, "read_upload", upload)
    monkeypatch.setattr(recruitment, "_ai_structure_resume", no_ai)
    monkeypatch.setattr(recruitment, "_get_perm", lambda *a, **k: True, raising=False)
    admin = types.SimpleNamespace(id="u1", role="admin", permissions={})
    out = asyncio.run(recruitment.parse_resume(file=types.SimpleNamespace(filename="cv.pdf"), current_user=admin))
    assert "Asha Sample" in str(out)


def test_no_feature_still_asks_for_a_gemini_model_google_shut_down():
    import pathlib
    import re
    root = pathlib.Path(gemini_reader.__file__).parent
    asked = re.compile(r"""["']gemini-(1\.\d|2\.0)[\w.-]*["']""")
    left = [str(p.relative_to(root)) for p in root.rglob("*.py")
            if "tests" not in p.parts and asked.search(p.read_text(encoding="utf-8", errors="ignore"))]
    assert left == []
