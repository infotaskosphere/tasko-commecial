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
