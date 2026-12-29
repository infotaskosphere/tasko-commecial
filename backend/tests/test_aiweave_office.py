"""AIWeave for an office: its own AI keys, the words of attached files, and answers saved as Word files."""
import io

import pytest

pytest.importorskip("mongomock_motor")
from fastapi.testclient import TestClient  # noqa: E402

from backend import ai_document_reader as reader  # noqa: E402
from backend import aiweave_read, aiweave_word  # noqa: E402
from backend.ai import aiweave_router as aiweave  # noqa: E402
from backend.ai import workspace_router  # noqa: E402
from backend.tests.e2e_env import headers, run, seed_company, swapped_database  # noqa: E402

GEMINI_KEY, GROQ_KEY = "test-gemini-key-000001", "test-groq-key-000000002"


@pytest.fixture(scope="module")
def env():
    with swapped_database("awoffice") as (app, raw, dep):
        mods, pages = ["aiweave"], {"aiweave": ["can_view_aiweave"]}
        for company in ("awd", "other"):
            seed_company(raw, company)
            run(raw.commercial_licenses.update_one({"customer_id": company}, {"$set": {"modules": mods, "licensed_modules": mods, "selected_features": pages}}))
            for who in ("admin", "viewer"):
                run(raw.users.update_one({"id": f"{company}-{who}"}, {"$set": {"licensed_modules": mods, "selected_features": pages,
                    "permissions": {"can_access_aiweave": True, "can_view_aiweave": True}}}))
        client = TestClient(app)
        yield {"raw": raw, "dep": dep, "client": client,
               "as": lambda user="awd-admin": headers(dep, user)}


@pytest.fixture(autouse=True)
def no_provider(monkeypatch, env):
    """No real provider is called. Every test starts with one shared key and no office keys."""
    monkeypatch.setenv("AIWEAVE_GROQ_API_KEY", "shared-groq-key-000000")
    monkeypatch.setenv("JWT_SECRET", "a-secret-for-tests-only")

    async def accepted(row, key):
        return {"message": "ok"}

    async def nothing(row, key):
        return []

    async def answered(user, row):
        return {**row, "check": {"ok": True, "at": aiweave.now(), "model": "stand-in", "latencyMs": 5, "reason": None}}

    monkeypatch.setattr(aiweave, "test_provider", accepted)
    monkeypatch.setattr(aiweave, "discover", nothing)
    monkeypatch.setattr(aiweave, "check_account", answered)
    run(env["raw"].aiweave_provider_accounts.delete_many({}))


def add(env, key=GEMINI_KEY, provider="gemini", user="awd-admin"):
    return env["client"].post("/api/aiweave/accounts/connect", headers=env["as"](user), json={"providerId": provider, "credentialSecret": key})


def accounts(env, user="awd-admin"):
    return env["client"].get("/api/aiweave/accounts", headers=env["as"](user)).json()


def test_an_office_key_is_stored_encrypted_and_never_sent_back(env):
    res = add(env)
    assert res.status_code == 200, res.text
    assert res.json()["ownKey"] and res.json()["maskedIdentity"] == "Key ending 0001" and GEMINI_KEY not in res.text
    stored = run(env["raw"].aiweave_provider_accounts.find_one({"source": "OFFICE"}))
    assert stored["company_id"] == "awd" and GEMINI_KEY not in str(stored) and aiweave.dec(stored["credential_encrypted"]) == GEMINI_KEY
    assert GEMINI_KEY not in env["client"].get("/api/aiweave/accounts", headers=env["as"]()).text
    assert add(env).status_code == 400                                   # the same key twice
    assert not [a for a in accounts(env, "other-admin") if a["ownKey"]]  # another office does not see it


def test_who_may_add_and_what_is_refused(env, monkeypatch):
    assert add(env, user="awd-viewer").status_code == 403
    assert add(env, provider="ollama").status_code == 400                 # an address on the server's own network
    assert add(env, key="short").status_code == 400

    async def rejected(row, key):
        raise aiweave.PError("NON_RETRYABLE_ACCOUNT_FAILURE", "API key not valid")

    monkeypatch.setattr(aiweave, "test_provider", rejected)
    res = add(env)
    assert res.status_code == 400 and "did not accept" in res.json()["detail"]
    assert not [a for a in accounts(env) if a["ownKey"]]


def test_an_office_with_its_own_key_never_uses_the_shared_ones(env, monkeypatch):
    used = []

    async def answer(req, rows, *args, **kwargs):
        used.append(sorted({r.get("source") for r in rows}))
        raise aiweave.HTTPException(418, "stop here")

    monkeypatch.setattr(aiweave._omni_engine, "execute_request", answer)
    ask = lambda user="awd-admin": env["client"].post("/api/aiweave/omni", headers=env["as"](user), json={"prompt": "Draft a lease"})
    accounts(env)
    ask()
    own = add(env, GROQ_KEY, "groq").json()
    ask()
    ask("awd-viewer")            # everyone in the office
    ask("other-admin")           # but not another office
    assert used == [["ENV"], ["OFFICE"], ["OFFICE"], ["ENV"]]

    shared = next(a for a in accounts(env) if not a["ownKey"])
    assert env["client"].delete(f"/api/aiweave/accounts/{shared['id']}", headers=env["as"]()).status_code == 400
    assert env["client"].delete(f"/api/aiweave/accounts/{own['id']}", headers=env["as"]("other-admin")).status_code == 404
    assert env["client"].delete(f"/api/aiweave/accounts/{own['id']}", headers=env["as"]()).status_code == 200
    ask()
    assert used[-1] == ["ENV"]


def test_a_rejected_office_key_is_not_replaced_by_a_shared_one(env):
    add(env, GROQ_KEY, "groq")
    run(env["raw"].aiweave_provider_accounts.update_one({"source": "OFFICE"}, {"$set": {"status": "AUTH_REQUIRED"}}))
    res = env["client"].post("/api/aiweave/omni", headers=env["as"](), json={"prompt": "Draft a lease"})
    assert res.status_code == 503 and "rejected" in res.json()["detail"]


def typed_pdf(*lines) -> bytes:
    from reportlab.pdfgen import canvas

    out = io.BytesIO()
    page = canvas.Canvas(out)
    for i, line in enumerate(lines or ["Sample lease between Asha Rao and Kabir Das, rent 10,000 a month."]):
        page.drawString(72, 750 - 20 * i, line)
    page.save()
    return out.getvalue()


def scanned_pdf() -> bytes:
    from PIL import Image

    out = io.BytesIO()
    Image.new("RGB", (600, 800), "white").save(out, "PDF")
    return out.getvalue()


def word_file() -> bytes:
    from docx import Document

    doc = Document()
    doc.add_paragraph("Old deed of Asha Rao")
    doc.add_table(rows=1, cols=2).rows[0].cells[1].text = "Rent 10,000"
    out = io.BytesIO()
    doc.save(out)
    return out.getvalue()


def read(env, *files, user="awd-admin"):
    return env["client"].post("/api/aiweave/read", headers=env["as"](user),
                              files=[("files", (name, data, "application/octet-stream")) for name, data in files])


def test_typed_files_give_their_own_words_and_go_nowhere(env, monkeypatch):
    async def never(*args, **kwargs):
        raise AssertionError("a typed file was sent out to be read")

    monkeypatch.setattr(aiweave_read, "_gemini", never)
    res = read(env, ("lease.pdf", typed_pdf()), ("old.docx", word_file()), ("list.csv", b"name,rent\nAsha Rao,10\n"),
               ("virus.exe", b"MZ"), ("broken.pdf", b"not a pdf"))
    assert res.status_code == 200, res.text
    texts = {r["filename"]: r["text"] for r in res.json()["results"]}
    assert "Kabir Das, rent 10,000" in texts["lease.pdf"]
    assert "Old deed of Asha Rao" in texts["old.docx"] and "Rent 10,000" in texts["old.docx"]
    assert "Asha Rao\t10" in texts["list.csv"]
    assert {e["filename"] for e in res.json()["errors"]} == {"virus.exe", "broken.pdf"}


def test_who_reads_a_scan(env, monkeypatch):
    asked = []

    async def gemini(images, ask, key):
        asked.append((len(images), key))
        return "--- Page 1 ---\nStamped deed"

    monkeypatch.setattr(aiweave_read, "_gemini", gemini)
    monkeypatch.setattr(aiweave_read.pdf_text, "with_scans",
                        lambda raw, pages, password=None, most=10: ["Read by the server itself" for _ in pages])
    text = lambda: read(env, ("scan.pdf", scanned_pdf())).json()

    assert "Stamped deed" in text()["results"][0]["text"] and asked[-1] == (1, "")          # no office key: as before
    add(env)
    text()
    assert asked[-1] == (1, GEMINI_KEY)                                                      # the office's own Gemini key
    run(env["raw"].aiweave_provider_accounts.delete_many({"source": "OFFICE"}))
    add(env, GROQ_KEY, "groq")
    count = len(asked)
    assert "Read by the server itself" in text()["results"][0]["text"] and len(asked) == count  # never the shared key


def test_an_answer_becomes_a_word_file_with_its_own_numbering(env):
    from docx import Document

    draft = ("# LEAVE AND LICENCE AGREEMENT\n\nThis is made on ______ between **Asha Rao** and *Kabir Das*.\n\n"
             "1. The licence runs 11 months.\n\n## Money\n\n2. Rent is 10,000.\n(a) paid monthly\n- by bank\n\n"
             "| Item | Amount |\n|---|---:|\n| Deposit | 30,000 |\n")
    res = env["client"].post("/api/aiweave/word", headers=env["as"](), json={"text": draft + "\x07"})
    assert res.status_code == 200 and res.headers["content-type"] == aiweave_word.MIME
    assert "LEAVE AND LICENCE AGREEMENT.docx" in res.headers["content-disposition"].replace("%20", " ")
    doc = Document(io.BytesIO(res.content))
    lines = [p.text for p in doc.paragraphs]
    assert "This is made on ______ between Asha Rao and Kabir Das." in lines
    assert "1.\tThe licence runs 11 months." in lines and "2.\tRent is 10,000." in lines and "(a)\tpaid monthly" in lines
    assert [c.text for c in doc.tables[0].rows[1].cells] == ["Deposit", "30,000"]
    assert [r.text for p in doc.paragraphs for r in p.runs if r.bold and not p.style.name.startswith("Heading")] == ["Asha Rao"]
    assert env["client"].post("/api/aiweave/word", json={"text": "x"}).status_code in (401, 403)


def test_the_older_documents_page_keeps_off_the_shared_keys_for_such_an_office(env):
    add(env)
    res = env["client"].post("/api/ai/workspace/query", headers=env["as"](), json={"question": "What is the rent?"})
    assert res.status_code == 400 and "own AI keys" in res.json()["detail"]


@pytest.mark.parametrize("name,data", [("lease.pdf", typed_pdf()), ("list.csv", b"name,amount\nAsha Rao,10\n")])
def test_the_documents_page_reads_a_typed_file(env, monkeypatch, name, data):
    seen = []

    async def answered(prompt, current_user):
        seen.append(current_user.id)
        return "It is a lease.", {"provider": "openai", "model": "stand-in"}

    async def quiet(*args, **kwargs):
        return "notes"

    monkeypatch.setattr(reader, "_generate_text_with_fallback", answered)
    monkeypatch.setattr(reader, "_get_gemini_model", lambda: None)
    monkeypatch.setattr(workspace_router, "_text_ai", quiet)
    res = env["client"].post("/api/ai/workspace/analyze-documents", headers=env["as"](),
                             files=[("files", (name, data, "application/octet-stream"))])
    assert res.status_code == 200, res.text
    assert res.json()["errors"] == [] and res.json()["results"][0]["analysis"] == "It is a lease." and seen == ["awd-admin"]
