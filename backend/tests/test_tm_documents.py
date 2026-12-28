"""Trademark Document: the filing text matches the firm's format, edits made in the editor reach Word and PDF, and the
routes check what they should."""
import asyncio
import io
import sys
import types
import warnings

import pytest
from fastapi import HTTPException

pytest.importorskip("mongomock_motor")
from mongomock_motor import AsyncMongoMockClient  # noqa: E402

import backend.tm_doc_render as R  # noqa: E402
import backend.tm_documents as tm  # noqa: E402

warnings.filterwarnings("ignore")
USER = types.SimpleNamespace(id="u1", role="admin", company_id="C1", permissions={}, email="a@b", username="a")

OFFICE = "Shop No 622 D R India, Textile Hub Dumbhal, Parvat Patia, Surat, Choryasi, Gujarat, India, 395010"
HOME = "A-99 Reshma Row House, Puna Magob Road, Surat, Gujarat – 394230"


def body(**kw):
    base = dict(applicant_type="company", applicant_name="Lehriya Crafts Private Limited", registered_office=OFFICE,
                signatory_name="Hastimal Mangilal", signatory_address=HOME, mark="Lehriya Crafts",
                classes=[{"class": "24", "use": "used", "since": "2025-07-25"}, {"class": "25", "use": "proposed"}],
                affidavit_date="2026-01-16", place="Surat", poa_date="2026-01-06", agent_code="25092")
    base.update(kw)
    return tm.DocIn(**base)


AGENT = tm._profile_for("25092", "MANTHAN DESAI", {})


def pages_for(b=None, agent=AGENT):
    return [tm.to_html(d) for d in tm.build_documents(b or body(), agent)]


def docx_lines(data: bytes):
    """Every non-empty line of a .docx, in reading order, tables included."""
    from docx import Document
    from docx.oxml.ns import qn
    doc = Document(io.BytesIO(data))
    out = []

    def para_text(p):
        out_ = []
        for n in p.iter():
            if n.tag == qn("w:t"):
                out_.append(n.text or "")
            elif n.tag == qn("w:tab") and n.getparent().tag == qn("w:r"):
                out_.append("\t")
        return "".join(out_).strip()

    for el in doc.element.body.iterchildren():
        if el.tag == qn("w:p"):
            t = para_text(el)
            if t:
                out.append(t)
        elif el.tag == qn("w:tbl"):
            for cell in el.iter(qn("w:tc")):
                for p in cell.iter(qn("w:p")):
                    t = para_text(p)
                    if t:
                        out.append(t)
    return out


# ── the wording is the firm's format ───────────────────────────────────────────

OPENING = ("I HASTIMAL MANGILAL director of “LEHRIYA CRAFTS PRIVATE LIMITED” having registered office SHOP NO 622 D R INDIA, "
           "TEXTILE HUB DUMBHAL, PARVAT PATIA, SURAT, CHORYASI, GUJARAT, INDIA, 395010.")
FAMILIAR = ("That I am an Indian by nationality and residing at A-99 RESHMA ROW HOUSE, PUNA MAGOB ROAD, SURAT, GUJARAT – 394230. "
            "I state that I am familiar and well conversant with the facts and circumstances of the present matters and competent and "
            "authorised to swear this affidavit and make the necessary statements in respect thereof.")
SOLEMN = "I solemnly state that the content of this affidavit is true to the best of my knowledge and belief and that it conceals nothing and that no part is false."


def test_word_file_has_exactly_the_wording_of_the_format():
    lines = docx_lines(R.make_docx(R.parse_pages(pages_for()), R.PageOptions()))
    expected = [
        "AFFIDAVIT", OPENING, "Do hereby solely affirm as follow:", FAMILIAR,
        "A trademark application is hereby made for registration of the accompanying trademark “LEHRIYA CRAFTS” in CLASS 24 and the said mark "
        "has been used since 25/07/2025 for the said BUSINESS.",
        SOLEMN, "HASTIMAL MANGILAL", "DATE: 16-01-2026", "PLACE: SURAT",
        "AFFIDAVIT", OPENING, "Do hereby solely affirm as follow:", FAMILIAR,
        "A trademark application is hereby made for registration of the accompanying trademark “LEHRIYA CRAFTS” in CLASS 25 and the said mark "
        "has been proposed to be used for the said BUSINESS.",
        SOLEMN, "HASTIMAL MANGILAL", "DATE: 16-01-2026", "PLACE: SURAT",
        "GENERAL POWER OF ATTORNEY FOR TRADEMARK/SERVICE MARK", "(UNDER SECTION 145 OF THE TRADEMARKS ACT, 1999)", OPENING,
        "Do hereby appoint: Mr. Manthan Desai, residing at 22, Ma Amba Krupa Society, Bhatar Road, Near Kapadia Health Club, Surat – 395001, "
        "and having his office at Rajeshwar Apartment, 103–104, Athugar Street, Near Kailash Restaurant, Nanpura, Surat, Gujarat – 395001, "
        "holding Trade Marks Agent Code No. 25092.",
        "As my/our lawful Attorney to act on my/our behalf in respect of:",
        "1.\tApplying for registration of the following trademark(s) under the Trade Marks Act, 1999 and Rules made thereunder;",
        "2.\tPreparing, signing and submitting all applications, requests, forms, responses, and other documents;",
        "3.\tRepresenting me/us before the Registrar of Trade Marks or any other competent authority;",
        "4.\tReceiving and responding to all notices, objections, oppositions, and communications;",
        "5.\tMaking necessary amendments or modifications to the application;",
        "6.\tTaking all necessary steps, including appearing at hearings, filing affidavits or appeals, and performing other acts, deeds and "
        "things which are necessary or incidental to the registration and protection of the said mark(s).",
        "I/We hereby confirm and ratify all acts done by the above-mentioned attorney in pursuance of this authority executed on this "
        "06TH day of JANUARY, 2026.",
        "Signature of Applicant(s):", "Name: HASTIMAL MANGILAL", "Designation: DIRECTOR", "For: LEHRIYA CRAFTS PRIVATE LIMITED",
        "Accepted by:", "Name: MANTHAN DESAI", "Agent Code: 25092",
        "To,", "The Registrar of Trade Marks,", "The Office of the Trade Marks Registry at", "New Delhi, Ahmedabad, Mumbai, Kolkata, Chennai",
        "Date: 16-01-2026",
    ]
    assert lines == expected


def test_nothing_is_highlighted_and_the_look_is_the_formats():
    from docx import Document
    from docx.oxml.ns import qn
    data = R.make_docx(R.parse_pages(pages_for()), R.PageOptions())
    xml = Document(io.BytesIO(data)).element.xml
    assert "w:highlight" not in xml and 'w:fill="FFFF00"' not in xml
    doc = Document(io.BytesIO(data))
    assert doc.styles["Normal"].font.name == "Cambria" and doc.styles["Normal"].font.size.pt == 11
    assert round(doc.sections[0].page_width.cm, 1) == 21.0 and round(doc.sections[0].left_margin.cm, 2) == 2.54
    assert "w:br w:type=\"page\"" in xml or "pageBreakBefore" in xml


def test_each_document_is_one_page_in_word_and_pdf():
    from pypdf import PdfReader
    flow = R.parse_pages(pages_for())
    pdf = PdfReader(io.BytesIO(R.make_pdf(flow, R.PageOptions())))
    assert len(pdf.pages) == 3
    assert "proposed to be used" in pdf.pages[1].extract_text() and "Agent Code No. 25092" in pdf.pages[2].extract_text()


def test_the_typo_in_the_sample_is_not_carried_over():
    text = " ".join(docx_lines(R.make_docx(R.parse_pages(pages_for()), R.PageOptions())))
    assert "has been since to be used" not in text and "has been used since 25/07/2025" in text


# ── details ────────────────────────────────────────────────────────────────────

def test_details_are_capitalised_dates_normalised_and_ordinals_right():
    txt = " ".join(docx_lines(R.make_docx(R.parse_pages(pages_for(body(mark="lehriya crafts", classes=[{"class": "class 24", "use": "used", "since": "5.7.25"}]))), R.PageOptions())))
    assert "“LEHRIYA CRAFTS”" in txt and "CLASS 24" not in txt.replace("in CLASS 24", "")  # only the one in the sentence
    assert tm._suffix(1) == "ST" and tm._suffix(2) == "ND" and tm._suffix(3) == "RD" and tm._suffix(4) == "TH"
    assert tm._suffix(11) == "TH" and tm._suffix(12) == "TH" and tm._suffix(13) == "TH" and tm._suffix(21) == "ST" and tm._suffix(22) == "ND"
    for day, word in ((1, "01ST"), (22, "22ND"), (23, "23RD"), (30, "30TH")):
        t = " ".join(docx_lines(R.make_docx(R.parse_pages(pages_for(body(poa_date=f"2026-03-{day:02d}"))), R.PageOptions())))
        assert f"{word} day of MARCH, 2026." in t


def test_missing_details_are_listed_in_plain_words():
    gaps = tm.missing_details(body(applicant_name="", mark="", classes=[{"class": "99", "use": "used", "since": ""}], place=""), AGENT)
    joined = "; ".join(gaps)
    assert "applicant's name" in joined and "the trademark" in joined and "between 1 and 45" in joined and "the place" in joined
    assert tm.missing_details(body(), AGENT) == []
    # a used-since class needs its date; a proposed one does not
    assert any("date of first use for class 24" in g for g in tm.missing_details(body(classes=[{"class": "24", "use": "used", "since": ""}]), AGENT))
    assert tm.missing_details(body(classes=[{"class": "24", "use": "proposed"}]), AGENT) == []
    assert any("agent" in g for g in tm.missing_details(body(), tm._profile_for("77777", "", {})))


def test_a_missing_detail_shows_as_a_blank_not_as_nothing():
    pages = pages_for(body(mark=""))
    assert "__________" in pages[0]


def test_applicant_types_change_only_what_they_must():
    ind = " ".join(docx_lines(R.make_docx(R.parse_pages(pages_for(body(applicant_type="individual", applicant_name=""))), R.PageOptions())))
    assert "I HASTIMAL MANGILAL, the applicant." in ind and "Designation:" not in ind and "For:" not in ind
    firm = " ".join(docx_lines(R.make_docx(R.parse_pages(pages_for(body(applicant_type="firm", designation=""))), R.PageOptions())))
    assert "partner of “LEHRIYA CRAFTS PRIVATE LIMITED” having principal place of business at SHOP NO 622" in firm and "Designation: PARTNER" in firm
    llp = " ".join(docx_lines(R.make_docx(R.parse_pages(pages_for(body(applicant_type="llp"))), R.PageOptions())))
    assert "designated partner of" in llp and "having registered office" in llp


def test_choosing_what_to_include():
    assert [d["key"] for d in tm.build_documents(body(include_poa=False), AGENT)] == ["affidavit-24", "affidavit-25"]
    assert [d["key"] for d in tm.build_documents(body(include_affidavits=False), AGENT)] == ["poa"]


# ── what the person does in the editor reaches the file ───────────────────────

RICH = (
    '<p style="text-align:center;line-height:2"><span style="font-family:Arial, sans-serif;font-size:16pt;color:#FF0000">Big red <i>italic</i></span></p>'
    '<p style="text-align:right"><u>under</u> <s>struck</s> H<sub>2</sub>O x<sup>2</sup> <span style="background-color:rgb(255, 255, 0)">marked</span></p>'
    '<ul><li>first</li><li>second<ol><li>inner</li></ol></li></ul>'
    '<ol><li>one</li><li>two</li></ol>'
    '<blockquote style="margin:0 0 0 40px">indented</blockquote>'
    '<table style="width:100%;border:1px solid #000"><tr><td>A1</td><td>B1</td></tr><tr><td>A2</td><td>B2</td></tr></table>'
    '<hr data-pb="1"><p style="background-color:#DDDDDD;border:1px solid #000">after the break</p>'
    '<script>alert(1)</script><p>tail</p>'
)


def test_formatting_made_in_the_editor_is_kept_in_word():
    from docx import Document
    flow = R.parse_pages([RICH])
    doc = Document(io.BytesIO(R.make_docx(flow, R.PageOptions())))
    paras = doc.paragraphs
    first = paras[0]
    assert first.alignment == 1 and first.paragraph_format.line_spacing == 2
    big = next(r for r in first.runs if r.text.startswith("Big red"))
    assert big.font.name == "Arial" and big.font.size.pt == 16 and str(big.font.color.rgb) == "FF0000"
    assert next(r for r in first.runs if r.text == "italic").italic
    second = paras[1]
    assert second.alignment == 2
    runs = {r.text: r for r in second.runs}
    assert runs["under"].underline and runs["struck"].font.strike and runs["2"].font.subscript is not None
    assert any(r.font.superscript for r in second.runs)
    assert 'w:fill="FFFF00"' in second._p.xml                         # a highlight the person chose is kept
    lines = docx_lines(R.make_docx(flow, R.PageOptions()))
    assert "•\tfirst" in lines and "•\tsecond" in lines and "a.\tinner" in lines or "–\tinner" in lines
    assert "1.\tone" in lines and "2.\ttwo" in lines
    assert len(doc.tables) == 1 and len(doc.tables[0].rows) == 2 and "w:tblBorders" in doc.tables[0]._tbl.xml or doc.tables[0].style.name == "Table Grid"
    after = next(p for p in paras if p.text == "after the break")
    assert after.paragraph_format.page_break_before is True and 'w:fill="DDDDDD"' in after._p.xml and "w:pBdr" in after._p.xml
    assert not any("alert" in p.text for p in paras)                  # scripts are never carried over
    indented = next(p for p in paras if p.text == "indented")
    assert round(indented.paragraph_format.left_indent.pt) == 40 or round(indented.paragraph_format.left_indent.pt) == 30


def test_formatting_made_in_the_editor_is_kept_in_pdf():
    from pypdf import PdfReader
    reader = PdfReader(io.BytesIO(R.make_pdf(R.parse_pages([RICH]), R.PageOptions())))
    assert len(reader.pages) == 2                                    # the page break
    page1 = reader.pages[0].extract_text()
    assert "Big red italic" in page1 and "first" in page1 and "A1" in page1 and "alert" not in page1


def test_pdf_reports_fonts_it_cannot_carry():
    flow = R.parse_pages(['<p><span style="font-family:\'Century Gothic\'">x</span> <span style="font-family:Arial">y</span> <span style="font-family:Cambria">z</span></p>'])
    assert R.fonts_substituted(flow, R.PageOptions(base_font="Times New Roman")) == ["Cambria", "Century Gothic"]
    assert R.family_kind("Courier New") == "mono" and R.family_kind("Georgia") == "serif" and R.family_kind("Verdana") == "sans"


def test_an_individual_and_a_proprietor_are_one_choice():
    assert "individual" not in tm.APPLICANT_TYPES and tm.APPLICANT_TYPES["proprietor"][0] == "Individual / Proprietor"
    # with a trade name: the proprietor wording, whichever of the two names the caller sends
    for kind in ("proprietor", "individual"):
        b = body(applicant_type=kind, applicant_name="Ravi Traders", registered_office="12 Ring Road, Surat", designation="")
        text = " ".join(docx_lines(R.make_docx(R.parse_pages(pages_for(b)), R.PageOptions())))
        assert "proprietor of “RAVI TRADERS” having principal place of business at 12 RING ROAD, SURAT." in text and "Designation: PROPRIETOR" in text
        assert tm.missing_details(b, AGENT) == []
    # without a trade name: the person alone, and nothing is asked about a business
    b = body(applicant_type="proprietor", applicant_name="", registered_office="", designation="")
    text = " ".join(docx_lines(R.make_docx(R.parse_pages(pages_for(b)), R.PageOptions())))
    assert "I HASTIMAL MANGILAL, the applicant." in text and "For:" not in text
    assert tm.missing_details(b, AGENT) == []


def test_a_class_listed_twice_gets_one_affidavit_and_a_plain_warning():
    b = body(classes=[{"class": "25", "use": "used", "since": "2024-01-01"}, {"class": "25", "use": "proposed"}, {"class": "30", "use": "proposed"}])
    docs = tm.build_documents(b, AGENT)
    keys = [d["key"] for d in docs]
    assert keys == ["affidavit-25", "affidavit-30", "poa"], "screen pages are keyed by class, so a repeated row must not make two"
    assert any("class 25 is listed more than once" in m for m in tm.missing_details(b, AGENT))


def test_page_options_paper_margins_orientation_and_numbers():
    from docx import Document
    flow = R.parse_pages(["<p>hello</p>"])
    d = Document(io.BytesIO(R.make_docx(flow, R.PageOptions.read({"paper": "Letter", "landscape": True, "margins": "narrow", "page_numbers": True,
                                                                  "base_font": "Georgia", "base_size": 13}))))
    s = d.sections[0]
    assert round(s.page_width.cm, 2) == 27.94 and round(s.page_height.cm, 2) == 21.59 and round(s.left_margin.cm, 2) == 1.27
    assert d.styles["Normal"].font.name == "Georgia" and d.styles["Normal"].font.size.pt == 13
    assert "PAGE" in s.footer._element.xml
    junk = R.PageOptions.read({"paper": "Tabloid", "margins": "huge", "base_size": "abc", "base_font": ""})
    assert junk.paper == "A4" and junk.margins == "normal" and junk.base_size == 11.0 and junk.base_font == "Cambria"


def test_unusual_text_does_not_break_the_pdf():
    from pypdf import PdfReader
    reader = PdfReader(io.BytesIO(R.make_pdf(R.parse_pages(["<p>Mark: नमस्ते &amp; 100 &lt; 200 – ok</p>"]), R.PageOptions())))
    assert "100 < 200" in reader.pages[0].extract_text()


def test_too_much_is_refused():
    with pytest.raises(ValueError):
        R.parse_pages(["<p>x</p>"] * (R.MAX_PAGES + 1))
    with pytest.raises(ValueError):
        R.parse_html("<p>" + "a" * (R.MAX_PAGE_HTML + 1) + "</p>")


# ── routes ─────────────────────────────────────────────────────────────────────

def run(c):
    return asyncio.run(c)


@pytest.fixture
def api(monkeypatch):
    import backend.dependencies as dep
    new = AsyncMongoMockClient()["tm_doc_test"]
    old = dep.db
    for name, mod in list(sys.modules.items()):
        cur = getattr(mod, "db", None)
        if name.startswith("backend") and (cur is old or isinstance(cur, type(new))):
            monkeypatch.setattr(mod, "db", new, raising=False)
    monkeypatch.setattr(tm, "_need_view", lambda u: None)
    run(new.tm_agents.insert_many([{"agent_code": "25092", "name": "MANTHAN DESAI"}, {"agent_code": "31000", "name": "RAVI SHAH"}]))
    return tm


def test_agent_details_come_from_the_format_only_for_its_own_agent_code(api):
    cfg = run(api.config(USER))
    by = {a["code"]: a for a in cfg["agents"]}
    assert by["25092"]["complete"] and "Rajeshwar Apartment" in by["25092"]["office"] and by["25092"]["name"] == "Mr. Manthan Desai"
    assert not by["31000"]["complete"] and by["31000"]["residence"] == "" and by["31000"]["name"] == "Ravi Shah"   # nobody else gets that address
    assert cfg["today"] and len(cfg["today"]) == 10


def _staff(matrix=None, document=True):
    perms = {"can_access_compliance": True, "can_view_trademark_sphere": True, "can_view_trademark_document": document}
    if matrix is not None:
        perms["governance_matrix"] = {"compliance.can_view_trademark_document": matrix}
    return types.SimpleNamespace(id="u2", role="staff", company_id="C1", licensed_modules=["compliance"], permissions=perms, email="s@b", username="s")


def test_trademark_document_is_its_own_row_in_the_permission_matrix():
    from backend.modules.people_matrix.permissions.catalog import INCLUDED_PAGE_FLAGS, MODULE_HIERARCHY
    page = next(p for p in MODULE_HIERARCHY["compliance"]["pages"] if p["flag"] == "can_view_trademark_document")
    assert page["label"] == "Trademark Document" and page["actions"] == ["view", "edit", "export", "print"]
    assert page["included"] and page["default_off"]                    # comes with the licence; each user is ticked by their admin
    assert "can_view_trademark_document" in INCLUDED_PAGE_FLAGS["compliance"]
    from backend.modules.people_matrix.models_users import UserPermissions
    assert UserPermissions().can_view_trademark_document is False
    assert tm.DOC_FLAG == page["flag"]


def test_the_page_and_the_tab_are_two_ticks(api):
    # Trademark Sphere without the Trademark Document tick: the tab stays closed, with a plain message
    nodoc = _staff(document=False)
    for call in (lambda: run(api.config(nodoc)), lambda: run(api.preview(body(), nodoc))):
        with pytest.raises(HTTPException) as e:
            call()
        assert e.value.status_code == 403 and "Trademark Document" in e.value.detail and "Permission Matrix" in e.value.detail
    assert run(api.config(_staff()))["agents"]                          # both ticks: open
    assert run(api.config(USER))["agents"]                              # an admin always has it


def test_the_permission_matrix_actions_are_honoured(api):
    pages = [api.PageIn(key="affidavit-29", html="<p>AFFIDAVIT of <b>Sunrise</b></p>")]
    agent = api.AgentIn(name="Mr. Ravi Shah", residence="1 A Road, Surat", office="2 B Road, Surat")
    # ticked with no custom matrix: everything, as on every other Trademark Sphere tab
    plain = _staff()
    assert run(api.config(plain))["agents"] and run(api.save_agent("31000", agent, plain))["complete"]
    assert run(api.generate(api.GenerateIn(pages=pages), "docx", plain)).status_code == 200
    # "view" only: the tab and the preview open, nothing is downloaded and agent details are not changed
    view_only = _staff(["view"])
    assert run(api.config(view_only))["agents"] and run(api.preview(body(), view_only))["documents"]
    with pytest.raises(HTTPException) as e:
        run(api.generate(api.GenerateIn(pages=pages), "docx", view_only))
    assert e.value.status_code == 403 and "download the documents" in e.value.detail and "Permission Matrix" in e.value.detail
    with pytest.raises(HTTPException) as e:
        run(api.save_agent("31000", agent, view_only))
    assert e.value.status_code == 403 and "agent details" in e.value.detail
    # each action is its own tick
    assert run(api.generate(api.GenerateIn(pages=pages), "pdf", _staff(["view", "export"]))).status_code == 200
    assert run(api.save_agent("31000", agent, _staff(["view", "edit"])))["complete"]
    with pytest.raises(HTTPException):
        run(api.generate(api.GenerateIn(pages=pages), "docx", _staff(["view", "edit"])))


def test_the_licence_guard_treats_the_document_routes_as_their_own_page():
    import backend.commercial_module_guard as g
    base = "/api/trademark-sphere/documents"
    # the guard turns the request into a Permission Matrix action: reading and the live preview are "view",
    # the Word / PDF download is "export" and saving the agent details is "edit" — the same ones the routes check
    assert g._required_action("GET", f"{base}/config") == "view"
    assert g._required_action("POST", f"{base}/preview") == "view"
    assert g._required_action("POST", f"{base}/download") == "export"
    assert g._required_action("PUT", f"{base}/agents/25092") == "edit"
    # the documents belong to the "Trademark Document" page (more specific than Trademark Sphere), the rest of the sphere does not
    for path in ("config", "preview", "download", "agents/25092"):
        assert g.feature_for_path(f"{base}/{path}") == ("compliance", "can_view_trademark_document")
    assert g.feature_for_path("/api/trademark-sphere/drafting/grounds") == ("compliance", "can_view_trademark_sphere")
    assert g._matches("/trademark-sphere/documents/config", g.MODULE_PREFIXES["compliance"])


def test_a_firm_saves_its_agent_details_once(api):
    saved = run(api.save_agent("31000", api.AgentIn(name="Mr. Ravi Shah", residence="1 A Road, Surat", office="2 B Road, Surat"), USER))
    assert saved["complete"] is True
    again = {a["code"]: a for a in run(api.config(USER))["agents"]}
    assert again["31000"]["office"] == "2 B Road, Surat"
    assert run(api.db.tm_doc_settings.count_documents({})) == 1                         # one small document per firm
    with pytest.raises(HTTPException) as e:
        run(api.save_agent("bad code!", api.AgentIn(), USER))
    assert e.value.status_code == 400


def test_preview_returns_the_editable_pages_and_what_is_missing(api):
    out = run(api.preview(body(mark=""), USER))
    assert [d["key"] for d in out["documents"]] == ["affidavit-24", "affidavit-25", "poa"]
    assert out["documents"][0]["title"] == "Affidavit · Class 24" and "<p" in out["documents"][0]["html"]
    assert any("trademark" in m for m in out["missing"])


def test_generate_writes_word_and_pdf_from_the_edited_pages(api):
    pages = [api.PageIn(key="affidavit-24", html='<p style="font-family:Arial">Edited by hand</p>')]
    word = run(api.generate(api.GenerateIn(pages=pages, mark="Lehriya/Crafts?"), "docx", USER))
    assert word.headers["content-disposition"] == 'attachment; filename="TM Documents - LehriyaCrafts.docx"'
    data = run(_drain(word))
    assert docx_lines(data) == ["Edited by hand"]
    pdf = run(api.generate(api.GenerateIn(pages=pages), "pdf", USER))
    assert pdf.media_type == "application/pdf" and run(_drain(pdf)).startswith(b"%PDF")


def test_generate_refuses_an_empty_page_or_an_oversized_one(api):
    for pages in ([], [api.PageIn(html="<p> <br> </p>")]):
        with pytest.raises(HTTPException) as e:
            run(api.generate(api.GenerateIn(pages=pages), "docx", USER))
        assert e.value.status_code == 422
    with pytest.raises(HTTPException) as e:
        run(api.generate(api.GenerateIn(pages=[api.PageIn(html="<p>" + "a" * (R.MAX_PAGE_HTML + 1) + "</p>")]), "docx", USER))
    assert e.value.status_code == 422


async def _drain(resp):
    chunks = []
    async for c in resp.body_iterator:
        chunks.append(c)
    return b"".join(chunks)


def test_download_all_is_a_zip_with_each_document_as_word_and_pdf(api):
    import io
    import zipfile

    async def content(response):
        return b"".join([part async for part in response.body_iterator])

    pages = [api.PageIn(key="affidavit-24", title="Affidavit · Class 24", html="<p>Affidavit</p>"),
             api.PageIn(key="poa", title="Power of Attorney", html="<p>Power</p>"),
             api.PageIn(key="again", title="Power of Attorney", html="<p>Power again</p>"),      # two of one name are both kept
             api.PageIn(key="blank", title="Blank", html="<p> </p>")]
    out = run(api.generate(api.GenerateIn(pages=pages, mark="SAMPLEMARK"), "zip", USER))
    assert out.media_type == "application/zip" and 'TM Documents - SAMPLEMARK.zip' in out.headers["content-disposition"]
    names = zipfile.ZipFile(io.BytesIO(run(content(out)))).namelist()
    assert names == ["Affidavit Class 24.docx", "Affidavit Class 24.pdf", "Power of Attorney.docx", "Power of Attorney.pdf",
                     "Power of Attorney 2.docx", "Power of Attorney 2.pdf"]
