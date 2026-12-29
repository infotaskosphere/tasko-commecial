"""The four-step trademark search report: other forms of a name, judging the marks, the pages, the files and the routes.
All names here are made up."""
import asyncio
import base64
import io
import sys
import types

import pytest
from mongomock_motor import AsyncMongoMockClient

from backend import trademark_study as study_
from backend.trademark_study import assess, mark_risk, mark_type, other_forms
from backend.trademark_study_files import Brand, read_picture, report_file
from backend.trademark_study_pages import build_pages


def _rows():
    return [
        {"application_id": "9000001", "name": "SAMPLINA", "applicant": "Fictional Labs", "status": "Registered", "class": 5, "filing_date": "01-04-2019"},
        {"application_id": "9000002", "name": "Samplyna Gold", "applicant": "Made <script>x</script> Foods", "status": "Accepted", "class": 29},
        {"application_id": "9000003", "name": "Samplina Care", "applicant": "Example Traders", "status": "Abandoned", "class": 5},
        {"application_id": "9000004", "name": "Sampla", "applicant": "Example Two", "status": "", "class": 5},
        {"application_id": "9000005", "name": "Totally Other", "applicant": "Example Three", "status": "Registered", "class": 5},
    ]


def _saved(rows=None, **study):
    base = {"classes": [5, 29], "checks": list(study_.CHECKS), "forms": other_forms("Samplina", list(study_.KINDS)), "unread": [],
            "sources": ["quickcompany.in"], "details": {}, "extra": []}
    return {"query": "Samplina", "all_results": _rows() if rows is None else rows, "study": {**base, **study}}


def test_other_forms_sound_alike_and_keep_to_the_telling_word():
    forms = other_forms("Demora Foods", list(study_.KINDS))
    assert {"sound", "spelling", "joined"} == {f["kind"] for f in forms}
    assert all("food" in f["form"] for f in forms if f["kind"] == "joined")
    assert all("food" not in f["form"] for f in forms if f["kind"] != "joined")      # "demora" is what tells the mark apart
    assert max(sum(f["kind"] == k for f in forms) for k in study_.KINDS) <= study_.PER_KIND
    assert {"form": "health mart", "kind": "joined"} in other_forms("Healthmart", ["joined"])
    assert other_forms("Samplina", []) == [] and other_forms("ab", list(study_.KINDS)) == []


def test_how_a_mark_relates_to_the_name():
    forms = other_forms("Samplina", list(study_.KINDS))
    assert mark_type("Samplina", "SAMPLINA", forms) == "exact"
    assert mark_type("Samplina", "Sam Plina", forms) == "joined"
    assert mark_type("Samplina", "Samplyna", forms) == "sound"
    assert mark_type("Samplina", "Samplyna Gold", forms) == "sound"
    assert mark_type("Samplina", "Samplina Care", forms) == "containing"
    assert mark_type("Samplina", "Totally Other", forms) == "weak"


def test_in_doubt_a_mark_stays_red():
    assert mark_risk("exact", "", True, 1.0) == "High"                     # a status that cannot be read is treated as live
    assert mark_risk("exact", "Abandoned", True, 1.0) == "Low"
    assert mark_risk("exact", "Registered", False, 1.0) == "Medium"
    assert mark_risk("sound", "Objected", True, 0.8) == "High"
    assert mark_risk("containing", "Registered", True, 0.7) == "Medium"
    assert mark_risk("weak", "Registered", True, 0.3) == "Low"


def test_the_person_can_leave_a_mark_out_or_change_its_rating():
    first = assess(_saved())
    assert first["verdict"] == "high" and [m["name"] for m in first["conflicts"]][0] == "SAMPLINA"
    calls = {"9000001": {"use": False}, "9000002": {"risk": "Low"}, "9000004": {"risk": "Low", "note": "  different   goods "}}
    after = assess(_saved(), calls)
    assert after["verdict"] == "low" and after["left_out"] == 1 and not after["conflicts"]
    assert next(m for m in after["marks"] if m["application_id"] == "9000004")["note"] == "different goods"


def test_a_search_that_could_not_be_read_never_clears_a_name():
    assert assess(_saved(rows=[], nothing_read=True))["verdict"] == "unchecked"
    assert assess(_saved(rows=[], unread=["samplyna"]))["verdict"] == "medium"
    assert assess(_saved(rows=[]))["verdict"] == "low"
    cut = _saved(rows=[])
    cut["truncated"] = [{"class": 5, "total": 900, "read": 100}]
    assert assess(cut)["verdict"] == "medium"


def test_the_pages_have_a_summary_and_a_document_for_each_name():
    studies = [assess(_saved()), assess({**_saved(rows=[]), "query": "Zyvora"})]
    pages = build_pages(studies, {"client_name": "Sample <b>Client</b>", "used_since": "2018-03-01", "report_date": "2026-12-29"},
                        "executive", "Example Firm")
    assert [p["title"] for p in pages] == ["Summary", "1. Samplina", "2. Zyvora"]
    assert pages[1]["running"] == "NAME 1 OF 2: Samplina (continued)"
    everything = "".join(p["html"] for p in pages)
    assert "<script>" not in everything and "<b>Client" not in everything       # what came from outside is written as text
    assert "1.3 Conflicts that matter" in pages[1]["html"] and "sections 12 and 34" in pages[1]["html"]
    assert "Annexure A" in pages[1]["html"] and "Scope of this search" in pages[2]["html"]
    assert "Do not file Samplina" in pages[0]["html"] and "Caladea" not in pages[0]["html"]


def _picture(fmt="PNG", size=(400, 120)):
    from PIL import Image

    out = io.BytesIO()
    Image.new("RGB", size, (20, 60, 100)).save(out, fmt)
    return f"data:image/{fmt.lower()};base64," + base64.b64encode(out.getvalue()).decode()


def test_only_real_pictures_are_taken():
    assert read_picture(_picture()).width == 400
    for bad in ("", "data:image/svg+xml;base64,PHN2Zz4=", "data:image/png;base64,bm90IGEgcGljdHVyZQ==", "https://example.com/logo.png"):
        assert read_picture(bad) is None
    assert Brand.read({"header": "letterhead"}).header == "logo"                # no picture given: the logo header instead


@pytest.mark.parametrize("header", ["logo", "letterhead"])
def test_downloads_carry_the_firm_on_every_sheet_and_say_which_name(header):
    from docx import Document
    from pypdf import PdfReader

    pages = build_pages([assess(_saved()), assess({**_saved(), "query": "Zyvora"})], {"client_name": "Sample Client"})
    brand = Brand.read({"header": header, "logo": _picture(), "letterhead": _picture("JPEG", (1600, 240)), "firm": "Example Firm",
                        "services": "ROC Compliance | Trademark", "client": "Sample Client", "watermark": "Draft"})
    pdf = PdfReader(io.BytesIO(report_file(pages, brand, "classic", "pdf", "Report")))
    texts = [p.extract_text() for p in pdf.pages]
    assert all("OUR SERVICES" in t and "Prepared for Sample Client" in t and f"of {len(texts)}" in t for t in texts)
    assert any("NAME 1 OF 2: Samplina (continued)" in t for t in texts)
    assert all(len(p.images) >= 1 for p in pdf.pages)

    word = Document(io.BytesIO(report_file(pages, brand, "classic", "docx", "Report")))
    assert len(word.sections) == 3                                              # the summary, then one for each name
    for section, line in zip(word.sections, ("Trademark search report", "NAME 1 OF 2", "NAME 2 OF 2")):
        assert line in " ".join(p.text for p in section.header.paragraphs)
        assert line not in " ".join(p.text for p in section.first_page_header.paragraphs)
        assert "ROC Compliance" in " ".join(p.text for p in section.footer.paragraphs)


# ── routes ─────────────────────────────────────────────────────────────────────

def run(c):
    return asyncio.run(c)


USER = types.SimpleNamespace(id="u1", role="admin", company_id="C1", licensed_modules=["compliance"], permissions={}, email="a@b", username="a")


@pytest.fixture
def api(monkeypatch):
    import backend.dependencies as dep
    from backend import trademark_study_router as router

    new = AsyncMongoMockClient()["tm_study_test"]
    old = dep.db
    for name, mod in list(sys.modules.items()):
        cur = getattr(mod, "db", None)
        if name.startswith("backend") and (cur is old or isinstance(cur, type(new))):
            monkeypatch.setattr(mod, "db", new, raising=False)

    async def found(name, classes, checks, reserve=0):
        saved = _saved()["study"]
        return ({"results": _rows(), "complete": True, "sources": ["quickcompany.in"], "source": "quickcompany.in"},
                {**saved, "classes": classes, "checks": checks, "found_by": {}})

    monkeypatch.setattr(router, "search_name", found)
    return router, new


def test_a_name_is_searched_saved_and_made_into_pages(api):
    router, db = api
    who = router.Particulars(client_name="Sample Client", used_since="2018-01-01")
    got = run(router.search(router.SearchIn(name="  Samplina ", classes=[29, 5, 99], particulars=who), user=USER))
    assert got["name"] == "Samplina" and got["classes"] == [5, 29] and got["verdict"] == "high"
    assert got["particulars"]["client_name"] == "Sample Client" and got["marks"][0]["risk"] == "High"
    saved = run(db.trademark_qc_reports.find_one({"_id": got["id"]}))
    assert saved["user_id"] == "u1" and saved["report"]["query"] == "Samplina"       # it is in the usual saved searches

    calls = {got["id"]: {m["application_id"]: {"use": False} for m in got["marks"] if m["risk"] != "Low"}}
    made = run(router.pages(router.PagesIn(ids=[got["id"]], choices=calls, firm="Example Firm"), user=USER))
    assert [p["title"] for p in made["pages"]] == ["Summary", "1. Samplina"] and made["studies"][0]["verdict"] == "low"
    again = run(router.pages(router.PagesIn(ids=[got["id"]]), user=USER))            # the calls are remembered
    assert again["studies"][0]["verdict"] == "low"


def test_another_person_cannot_open_a_saved_search(api):
    router, _db = api
    got = run(router.search(router.SearchIn(name="Samplina"), user=USER))
    other = types.SimpleNamespace(**{**vars(USER), "id": "u9"})
    with pytest.raises(router.HTTPException) as refused:
        run(router.pages(router.PagesIn(ids=[got["id"]]), user=other))
    assert refused.value.status_code == 404


def test_the_firm_keeps_one_look_for_its_reports(api):
    router, db = api
    run(router.put_branding(router.BrandingIn(company_id="c1", header="letterhead", letterhead=_picture("JPEG"),
                                              services="  ROC   |  GST ", theme="modern"), user=USER))
    run(router.put_branding(router.BrandingIn(company_id="c1", services="GST", theme="nonsense"), user=USER))
    assert run(db.trademark_report_branding.count_documents({})) == 1
    got = run(router.get_branding(company_id="c1", user=USER))
    assert got == {"header": "logo", "letterhead": "", "address": "", "services": "GST", "theme": "classic"}
    with pytest.raises(router.HTTPException):
        run(router.put_branding(router.BrandingIn(letterhead="data:image/png;base64,bm9wZQ=="), user=USER))


def test_the_saved_list_shows_names_without_sending_whole_reports(api):
    from backend import quickcompany_trademark_router as qc_router

    router, _db = api
    got = run(router.search(router.SearchIn(name="Samplina", particulars=router.Particulars(client_name="Sample Client")), user=USER))
    listed = run(qc_router.qc_list_searches(user=USER))["items"]
    assert listed[0]["query"] == "Samplina" and listed[0]["client_name"] == "Sample Client" and listed[0]["has_study"]
    assert listed[0]["overall_status"] and "report" not in listed[0] and "all_results" not in listed[0]
    assert run(router.saved(got["id"], user=USER))["name"] == "Samplina"
