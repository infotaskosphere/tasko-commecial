"""AI drafting: grounds are read from the report, template drafts carry the mark's facts, Word export opens."""
import asyncio
import io
import sys
import types
import warnings

import pytest

pytest.importorskip("mongomock_motor")
from mongomock_motor import AsyncMongoMockClient  # noqa: E402

import backend.tm_drafting as td  # noqa: E402

warnings.filterwarnings("ignore")
USER = types.SimpleNamespace(id="u1", role="admin", company_id="C1", permissions={}, email="a@b", username="a")
MARK = {"id": "m1", "word_mark": "ACME", "application_number": "5551234", "class_number": "25", "proprietor": "Acme Pvt Ltd",
        "goods_and_services": "Clothing, footwear"}


def run(c):
    return asyncio.run(c)


@pytest.fixture
def d(monkeypatch):
    import backend.dependencies as dep
    new = AsyncMongoMockClient()["tm_draft_test"]
    old = dep.db
    for name, mod in list(sys.modules.items()):
        cur = getattr(mod, "db", None)
        if name.startswith("backend") and (cur is old or isinstance(cur, type(new))):
            monkeypatch.setattr(mod, "db", new, raising=False)
    monkeypatch.setattr(td, "_need_view", lambda u: None)
    monkeypatch.setattr(td, "_ai_polish", lambda *a, **k: _none())
    run(new.trademark_sphere.insert_one(dict(MARK)))
    td._db = new
    return td


async def _none():
    return None


def test_grounds_are_read_from_report_text():
    g = {x["code"] for x in td.detect_grounds("The mark is devoid of any distinctive character, Section 9(1)(a). Also similar to earlier mark 11(1).")}
    assert {"9(1)(a)", "11(1)"} <= g and "9(3)" not in g
    assert td.detect_grounds("") == []


def test_each_kind_builds_a_draft_with_the_marks_facts():
    for kind in td.KINDS:
        text = td.build_draft(kind, MARK, ["9(1)(b)", "11(1)"], "Used since 2015.", {"word_mark": "ACMEE", "application_number": "999"})
        assert "ACME" in text and "5551234" in text and "Used since 2015." in text
    obj = td.build_draft("objection", MARK, ["11(1)"], "", None, "ACMEX")
    assert "rule 33(4)" in obj and "ACMEX" in obj and "[Add:" in obj                 # gaps left for the person
    assert "section 21" in td.build_draft("opposition", MARK, [], "", {"word_mark": "Z"})
    assert "rule 44" in td.build_draft("opposition_reply", MARK, [], "")


def test_generate_save_approve_export(d):
    out = run(d.generate(d.GenerateIn(tm_id="m1", kind="objection", report_text="Objection under section 9(1)(b) descriptive"), USER))
    assert out["source"] == "template" and out["grounds"] == ["9(1)(b)"] and "ACME" in out["body"]
    saved = run(d.save_draft(d.SaveIn(tm_id="m1", kind="objection", body=out["body"], grounds=out["grounds"]), USER))
    run(d.save_draft(d.SaveIn(id=saved["id"], tm_id="m1", kind="objection", body=out["body"] + "\nEdited."), USER))
    run(d.approve_draft(saved["id"], USER))
    items = run(d.drafts("m1", USER))["items"]
    assert len(items) == 1 and items[0]["status"] == "approved" and items[0]["body"].endswith("Edited.")
    from docx import Document
    doc = Document(io.BytesIO(d.make_docx("t", items[0]["body"])))
    assert any("Edited." in p.text for p in doc.paragraphs)
    run(d.delete_draft(saved["id"], USER))
    with pytest.raises(Exception):
        run(d.delete_draft(saved["id"], USER))


def test_bad_inputs_are_refused(d):
    with pytest.raises(Exception):
        run(d.generate(d.GenerateIn(tm_id="m1", kind="nope"), USER))
    with pytest.raises(Exception):
        run(d.generate(d.GenerateIn(tm_id="missing", kind="objection"), USER))


def test_an_edited_page_is_kept_and_needs_approving_again(d):
    saved = run(d.save_draft(d.SaveIn(tm_id="m1", kind="objection", body="Title\nBody"), USER))
    run(d.approve_draft(saved["id"], USER))
    again = run(d.save_draft(d.SaveIn(id=saved["id"], tm_id="m1", kind="objection", body="Title\nBody"), USER))
    assert "status" not in again                                                   # nothing changed: still approved
    page = "<p><b>Title</b></p><p>Body</p><table><tr><td>Exhibit A</td></tr></table>"
    out = run(d.save_draft(d.SaveIn(id=saved["id"], tm_id="m1", kind="objection", body="Title\nBody", html=page), USER))
    assert out["status"] == "draft" and "<table>" in out["html"]
    assert run(d.drafts("m1", USER))["items"][0]["status"] == "draft"


def test_a_saved_page_keeps_its_layout_and_nothing_that_runs():
    dirty = ('<p onclick="x()" style="text-align:center">Hi <img src=x onerror=alert(1)><a href="javascript:alert(1)">there</a></p>'
             '<script>alert(2)</script><iframe src="//e"></iframe><!--note--><div style="background:url(//e)">d</div>'
             '<table><tr><td colspan="2" style="width:50%">c</td></tr></table><hr data-pb="1">')
    clean = td.clean_html(dirty)
    for gone in ("onclick", "onerror", "<img", "<a ", "javascript", "<script", "alert", "<iframe", "note", "url("):
        assert gone not in clean
    for kept in ('style="text-align:center"', "Hi there", 'colspan="2"', 'style="width:50%"', 'data-pb="1"'):
        assert kept in clean


def test_word_and_pdf_of_the_page(d):
    from docx import Document
    from pypdf import PdfReader

    async def bytes_of(body, fmt):
        res = await d.export_draft(body, fmt, USER)
        return res.body

    edited = d.ExportIn(title="Reply", body="x", html="<p>Typed in the editor</p><table><tr><td>Exhibit A</td></tr></table>")
    doc = Document(io.BytesIO(run(bytes_of(edited, "docx"))))
    assert doc.tables and "Exhibit A" in doc.tables[0].cell(0, 0).text
    assert "Typed in the editor" in PdfReader(io.BytesIO(run(bytes_of(edited, "pdf")))).pages[0].extract_text()
    plain = d.ExportIn(title="Reply", body="BEFORE THE REGISTRAR\n\nPlain <draft> words")
    assert any("Plain <draft> words" in p.text for p in Document(io.BytesIO(run(bytes_of(plain, "docx")))).paragraphs)
    assert "Plain <draft> words" in PdfReader(io.BytesIO(run(bytes_of(plain, "pdf")))).pages[0].extract_text()
