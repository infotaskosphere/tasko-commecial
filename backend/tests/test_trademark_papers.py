"""Trademark Document → "Fill from documents", and ROC Sphere's "Other documents" card taking any paper.

Every name, number and address here is made up."""
import asyncio
import base64
import io
import shutil

import pytest

from backend import roc_other_papers as other
from backend import trademark_papers as tp

needs_ocr = pytest.mark.skipif(not (shutil.which("tesseract") and shutil.which("pdftoppm")), reason="OCR tools not installed")

GST = """Government of India
Form GST REG-06
Registration Certificate
Registration Number : 24AAAPZ0000A1Z5
1. Legal Name ASHA SAMPLE
2. Trade Name, if any SAMPLE AGRO TRADERS
3. Constitution of Business Proprietorship
4. Address of Principal Place of
Business
12, Example Market, Ring Road, Surat, Gujarat, 395002
5. Date of Liability
6. Period of Validity From 01/07/2023 To NA
7. Type of Registration Regular
"""
AADHAAR = """Government of India
Asha Sample
DOB: 02/03/1990
Female
1234 5678 9012
Unique Identification Authority of India
Address: D/O Ravi Sample, 101, Example Residency, Adajan, Surat, Gujarat - 395009
1234 5678 9012
"""
PAN = """INCOME TAX DEPARTMENT
GOVT. OF INDIA
Permanent Account Number Card
AAAPZ0000A
Name
ASHA SAMPLE
Father's Name
RAVI SAMPLE
"""
UDYAM = """UDYAM REGISTRATION CERTIFICATE
UDYAM REGISTRATION NUMBER UDYAM-GJ-01-0123456
NAME OF ENTERPRISE SAMPLE AGRO TRADERS
MAJOR ACTIVITY Trading
Flat/Door/Block No. 5 Premises/ Old Example House
Road/Street/Lane Old Example Lane City Surat
State GUJARAT District SURAT , Pin 395003
Mobile 9800000001 Email: accounts@example.com
DATE OF INCORPORATION / 01/02/2022
"""
STARTUP = """CERTIFICATE OF RECOGNITION
This is to certify that SAMPLE FOODS PRIVATE LIMITED incorporated as a Private Limited Company on 05-04-2021,
is recognized as a startup by the Department for Promotion of Industry and Internal Trade. The startup is working in
'Food Processing' Industry and 'Packaged Food' sector. Startup India.
"""
COI = """GOVERNMENT OF INDIA
Certificate of Incorporation
I hereby certify that SAMPLE FOODS PRIVATE LIMITED is incorporated on this Fifth day of April Two thousand twenty one
under the Companies Act, 2013 and that the company is limited by shares.
The Corporate Identity Number of the company is U15000GJ2021PTC000000.
The Permanent Account Number (PAN) of the company is AAACS0000A
Mailing Address as per record available in Registrar of Companies office:
SAMPLE FOODS PRIVATE LIMITED
9, Example Industrial Estate, Sachin, Surat, Gujarat, India, 394230
"""


def one(name, text, sources=None):
    return {"file": name, **tp.read_one(name, text, b"", sources)}


def by_key(result):
    return {f["key"]: f for f in result["fields"]}


def test_each_paper_gives_its_details():
    gst = one("gst.jpg", GST)
    assert gst["kind"] == "gst" and gst["dated"] == "2023-07-01"
    assert gst["values"]["applicant_type"] == "proprietor"
    assert gst["values"]["applicant_name"] == "SAMPLE AGRO TRADERS" and gst["values"]["signatory_name"] == "Asha Sample"
    assert gst["values"]["registered_office"].startswith("12, Example Market") and gst["values"]["registered_office"].endswith("395002")

    aadhaar = one("aadhaar.jpg", AADHAAR)
    assert aadhaar["values"]["signatory_name"] == "Asha Sample"
    assert "101, Example Residency" in aadhaar["values"]["signatory_address"]

    pan = one("pan.jpg", PAN)
    assert pan["values"] == {"applicant_type": "proprietor", "signatory_name": "Asha Sample"}

    start = one("startup.pdf", STARTUP)
    assert start["values"]["applicant_name"] == "SAMPLE FOODS PRIVATE LIMITED"
    assert start["values"]["applicant_type"] == "company" and start["values"]["business"] == "Food Processing business"

    coi = one("coi.pdf", COI)
    assert coi["values"]["applicant_type"] == "company" and coi["dated"] == ""
    assert coi["values"]["registered_office"].startswith("9, Example Industrial Estate")


def test_an_address_that_wraps_around_its_label_in_a_return_is_put_together():
    ack = """INDIAN INCOME TAX RETURN ACKNOWLEDGEMENT
PAN AAAPZ0000A
Name ASHA SAMPLE
101 EXAMPLE RESIDENCY, ADAJAN, SURAT, 11-Gujarat,
Address
91- INDIA, 395009
Status Individual Form Number ITR-4
"""
    got = one("itr.pdf", ack)["values"]
    assert got["signatory_name"] == "Asha Sample"
    assert got["signatory_address"] == "101 EXAMPLE RESIDENCY, ADAJAN, SURAT, Gujarat, 395009"


def test_no_card_number_ever_comes_out():
    result = tp.merge([one("aadhaar.jpg", AADHAAR), one("pan.jpg", PAN), one("gst.jpg", GST)])
    said = str(result)
    assert "1234 5678 9012" not in said and "123456789012" not in said
    assert "AAAPZ0000A" not in said and "24AAAPZ0000A1Z5" not in said


def test_the_papers_are_put_together_and_differences_are_asked():
    result = tp.merge([one("udyam.pdf", UDYAM), one("aadhaar.jpg", AADHAAR), one("gst.jpg", GST), one("pan.jpg", PAN)])
    got = by_key(result)
    assert got["applicant_name"]["value"] == "SAMPLE AGRO TRADERS" and got["applicant_name"]["choices"] == []
    assert got["registered_office"]["from"] == ["GST certificate"]           # the GST address first, the other offered
    assert [c["from"] for c in got["registered_office"]["choices"]] == [["GST certificate"], ["Udyam certificate"]]
    assert got["signatory_name"]["value"] == "Asha Sample"
    assert set(got["signatory_name"]["from"]) == {"Aadhaar card", "PAN card", "GST certificate"}
    assert got["place"]["value"] == "Surat" and got["business"]["value"] == "Trading business"
    assert result["oldest"] == {"date": "2022-02-01", "document": "Udyam certificate"}
    assert "since" not in got                                                # date of first use is never filled


def test_a_file_that_cannot_be_opened_does_not_lose_the_others(monkeypatch):
    def text_of(name, raw):
        if name == "bad.pdf":
            raise ValueError("broken")
        return GST, None

    monkeypatch.setattr(tp, "text_of", text_of)
    monkeypatch.setattr(tp.cert_readers, "_parse_gst_reg06_pdf", lambda raw: {})
    result = tp.read_all([("bad.pdf", b"x"), ("gst.jpg", b"x")])
    assert by_key(result)["applicant_name"]["value"] == "SAMPLE AGRO TRADERS"
    assert result["files"][0]["file"] == "bad.pdf" and "Could not be opened" in result["files"][0]["note"]


def _pdf(text):
    from reportlab.pdfgen import canvas
    out = io.BytesIO()
    page = canvas.Canvas(out)
    y = 800
    for line in text.splitlines():
        page.drawString(40, y, line)
        y -= 18
    page.save()
    return out.getvalue()


def _photo(text):
    from PIL import Image, ImageDraw, ImageFont
    picture = Image.new("RGB", (1400, 100 + 58 * len(text.splitlines())), "white")
    draw = ImageDraw.Draw(picture)
    font = ImageFont.load_default(size=34)
    for number, line in enumerate(text.splitlines()):
        draw.text((50, 50 + 58 * number), line, fill="black", font=font)
    out = io.BytesIO()
    picture.save(out, "JPEG", quality=92)
    return out.getvalue()


@needs_ocr
def test_real_files_are_read_in_their_own_process(tmp_path):
    from backend import trademark_papers_api as api

    result = api._read({}, [("GST certificate.pdf", _pdf(GST)), ("udyam.jpg", _photo(UDYAM))])
    got = by_key(result)
    assert got["applicant_name"]["value"] == "SAMPLE AGRO TRADERS"
    assert "Example Market" in got["registered_office"]["value"]
    assert [f["note"] for f in result["files"]] == ["", ""]


# ── ROC Sphere: the "Other documents" card ─────────────────────────────────

def test_roc_takes_a_certificate_and_sends_a_persons_card_to_kyc(monkeypatch):
    monkeypatch.setattr(other, "_own_text", lambda raw: COI if raw == b"coi" else "")
    monkeypatch.setattr(other.roc_filed_forms, "read", lambda name, raw: {"file": name, "kind": "", "boxes": {}})
    monkeypatch.setattr(other.papers_of, "_page_ocr", lambda raw: AADHAAR)
    forms, cards, papers = other.sort([("coi.pdf", b"coi"), ("aadhaar.jpg", b"card")], lambda text: None)
    assert forms == [] and [c[0] for c in cards] == ["aadhaar.jpg"]
    assert papers[0]["values"]["pan"] == "AAACS0000A" and papers[0]["values"]["date_of_incorporation"] == "2021-04-05"
    assert papers[0]["values"]["office"].startswith("9, Example Industrial Estate")

    filed = other.add_to({}, papers, {"name": "Sample Foods Pvt Ltd", "cin": "U15000GJ2021PTC000000"})
    assert filed["details"] == {"pan": "AAACS0000A", "date_of_incorporation": "2021-04-05"} and filed["office"]
    someone_else = other.add_to({}, papers, {"name": "Another Company Limited", "cin": "U99999GJ2000PTC999999"})
    assert someone_else["details"] == {} and "does not name this company" in someone_else["notes"][0]


def test_roc_still_reads_filed_forms_as_forms(monkeypatch):
    monkeypatch.setattr(other, "_own_text", lambda raw: "x" * 300)
    monkeypatch.setattr(other.roc_filed_forms, "read", lambda name, raw: {"file": name, "kind": "AOC-4", "boxes": {}})
    forms, cards, papers = other.sort([("aoc4.pdf", b"x")], lambda text: None)
    assert forms[0]["kind"] == "AOC-4" and cards == [] and papers == []


def test_a_persons_pan_is_never_taken_as_the_companys():
    values = other._details("itr", "itr.pdf", b"", "NAME OF ASSESSEE SAMPLE FOODS PRIVATE LIMITED\nPAN AAAPZ0000A")
    assert "pan" not in values


# ── the routes ─────────────────────────────────────────────────────────────

pytest.importorskip("mongomock_motor")
from backend import documents_depot as dd  # noqa: E402
from backend import documents_depot_local as dl  # noqa: E402
from backend import trademark_papers_api as papers_api  # noqa: E402
from backend.tests.e2e_env import headers, run, seed_company, swapped_database  # noqa: E402

CO = "tmp1"
AGENT = "agent-tm-office"


@pytest.fixture(scope="module")
def env():
    with swapped_database("trademark_papers") as e:
        raw = e[1]
        seed_company(raw, CO, "Papers Test Co")
        mods = ["finix", "records", "compliance", "clientsync", "taskosphere"]
        run(raw.commercial_licenses.update_one({"customer_id": CO}, {"$set": {"modules": mods, "licensed_modules": mods}}))
        run(raw.users.update_one({"id": f"{CO}-viewer"}, {"$set": {"permissions": {}}}))
        run(raw.clients.insert_one({"id": "c1", "company_id": CO, "company_name": "Sample Agro Traders", "created_by": f"{CO}-admin"}))
        run(raw.depot_groups.insert_one({"id": "g1", "company_id": CO, "client_id": "c1", "source": "local",
                                         "local_folder": "Sample Agro", "group_jid": "1@g.us"}))
        run(raw.depot_settings.insert_one({"id": "local_source", "company_id": CO, "agent_id": AGENT}))
        run(raw.depot_local_computers.insert_one({"agent_id": AGENT, "company_id": CO, "machine_name": "OFFICE", "owner_is_admin": True,
                                                  "sharing": True, "last_seen": dd.now_iso()}))
        for rel, size in (("Sample Agro/GST certificate.pdf", 900), ("Sample Agro/notes.xlsx", 100), ("Other Client/PAN.pdf", 100)):
            run(raw.depot_local_files.insert_one({"id": dl.file_id_for(AGENT, rel), "agent_id": AGENT, "company_id": CO, "rel": rel,
                                                  "name": rel.rsplit("/", 1)[1], "size": size, "mtime": "2026-01-01T00:00:00Z"}))
        yield e


@pytest.fixture(scope="module")
def api(env):
    from fastapi.testclient import TestClient
    return TestClient(env[0], raise_server_exceptions=False)


def H(env, who="admin"):
    return headers(env[2], f"{CO}-{who}")


def test_the_clients_folder_lists_only_its_pdfs_and_photos(api, env):
    r = api.get("/api/trademark-sphere/documents/papers/client-files?client_id=c1", headers=H(env))
    assert r.status_code == 200, r.text
    assert [f["name"] for f in r.json()["files"]] == ["GST certificate.pdf"]
    assert api.get("/api/trademark-sphere/documents/papers/client-files?client_id=nobody", headers=H(env)).status_code == 404


def test_the_depot_and_client_rules_apply(api, env):
    url = "/api/trademark-sphere/documents/papers/client-files?client_id=c1"
    viewer = {"id": f"{CO}-viewer"}
    run(env[1].users.update_one(viewer, {"$set": {"permissions": {"can_view_documents_depot": False}}}))
    assert api.get(url, headers=H(env, "viewer")).status_code == 403
    assert api.post("/api/trademark-sphere/documents/papers/read", data={"client_id": "c1", "picked": '["x"]'},
                    headers=H(env, "viewer")).status_code == 403
    # Documents Depot allowed, but not the client list: the same rule as the client search on the page
    run(env[1].users.update_one(viewer, {"$set": {"permissions": {"can_view_documents_depot": True, "can_view_all_clients": False}}}))
    assert api.get(url, headers=H(env, "viewer")).status_code == 403
    assert api.get("/api/clients/search", headers=H(env, "viewer")).status_code == 403


def test_only_pdf_and_photos_are_taken(api, env):
    r = api.post("/api/trademark-sphere/documents/papers/read", files={"files": ("a.exe", b"x")}, headers=H(env))
    assert r.status_code == 400 and "PDF, JPG or PNG" in r.json()["detail"]
    assert api.post("/api/trademark-sphere/documents/papers/read", data={"picked": "[]"}, headers=H(env)).status_code == 400


def test_a_file_is_fetched_from_the_office_computer_and_not_kept(env):
    """The request waits in the database only until the computer answers; the file itself is never written there."""
    class _User:
        id = f"{CO}-admin"

    async def go():
        from backend.tenant_runtime import reset_authenticated_company, set_authenticated_company
        token = set_authenticated_company(CO)
        try:
            comp = await dl._source_or_raise()
            meta = await dl.local_meta({"local_folder": "Sample Agro"}, dl.file_id_for(AGENT, "Sample Agro/GST certificate.pdf"))
            assert meta and comp
            waiting = asyncio.create_task(papers_api._from_office(meta, _User()))
            for _ in range(100):
                row = await dl.db.depot_local_fetches.find_one({"kind": "read"}, {"_id": 0})
                if row:
                    break
                await asyncio.sleep(0.02)
            assert row["rel"] == "Sample Agro/GST certificate.pdf" and row["request_id"] is None
            assert dl._answer_read(row["id"], b"%PDF-from-office")
            assert await waiting == b"%PDF-from-office"
            assert await dl.db.depot_local_fetches.count_documents({}) == 0
            assert not dl._answer_read(row["id"], b"late")                  # nothing waits any more
        finally:
            reset_authenticated_company(token)

    run(go())


def test_the_agents_upload_reaches_the_waiting_reader(api, env, monkeypatch):
    answered = []
    monkeypatch.setattr(dl, "_answer_read", lambda fetch_id, data=None, error="": answered.append((fetch_id, data, error)) or True)

    async def this_computer(*a, **k):
        return {"agent_id": AGENT}

    monkeypatch.setattr(dl, "_this_computer", this_computer)
    run(env[1].depot_local_fetches.insert_one({"id": "f1", "company_id": CO, "kind": "read", "request_id": None, "agent_id": AGENT,
                                               "rel": "Sample Agro/GST certificate.pdf", "max_bytes": 1000, "status": "delivered"}))
    r = api.post("/api/desktop/depot-share/upload/f1", json={"agent_id": AGENT, "name": "x.pdf",
                                                             "data_b64": base64.b64encode(b"%PDF").decode()}, headers=H(env))
    assert r.json() == {"success": True} and answered == [("f1", b"%PDF", "")]
    assert run(env[1].depot_local_fetches.find_one({"id": "f1"})) is None


def test_a_job_reads_what_was_uploaded(env, monkeypatch):
    monkeypatch.setattr(papers_api, "_read", lambda job, files: {"fields": [], "oldest": None,
                                                                 "files": [{"file": n, "kind": "", "note": ""} for n, _ in files]})

    class _User:
        id = f"{CO}-admin"

    async def go():
        papers_api.JOBS["j1"] = {"at": 0, "user": _User.id, "status": "reading", "progress": "", "missed": []}
        await papers_api._run("j1", [("a.pdf", b"x")], "", [], _User())
        return papers_api.JOBS.pop("j1")

    job = run(go())
    assert job["status"] == "done" and job["result"]["files"][0]["file"] == "a.pdf"
