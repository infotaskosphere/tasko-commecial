"""Downloaded documents come out on A4 and need no adjusting by hand. Every name and number here is made up."""
import io

from docx import Document
from docx.oxml.ns import qn
from pypdf import PdfReader

from backend import roc_compliance as rc
from backend import roc_sphere as rs
from backend.tm_doc_render import PageBreak, Para, RunningHead, Table, parse_html, parse_pages
from backend.tests.test_roc_compliance import _body

A4_POINTS = (595, 842)
NAME = "SAMPLE TRADERS PRIVATE LIMITED"


def _download(*keys, **over):
    pages = [d["html"] for d in rc.build_documents(_body(**over)) if d["key"] in keys]
    flow = parse_pages(pages, rc.MAX_DOCS)
    opt = rc.PageOptions.read({})
    return flow, Document(io.BytesIO(rc.make_docx(flow, opt))), PdfReader(io.BytesIO(rc.make_pdf(flow, opt)))


def _size(section):
    return round(section.page_width.cm, 1), round(section.page_height.cm, 1)


def _grid(table):
    return [int(c.get(qn("w:w"))) for c in table._tbl.tblGrid.findall(qn("w:gridCol"))]


def test_word_and_pdf_are_a4_with_the_columns_as_designed():
    _flow, word, pdf = _download("list_shareholders")
    assert _size(word.sections[0]) == (21.0, 29.7)
    assert (round(float(pdf.pages[0].mediabox.width)), round(float(pdf.pages[0].mediabox.height))) == A4_POINTS
    widths = _grid(word.tables[0])
    assert widths[1] > 3 * widths[0]                       # the name column is wide, the serial number narrow
    assert abs(sum(widths) - 15.92 * 567) < 30             # exactly the text width of an A4 page
    rows = word.tables[0].rows
    assert rows[0]._tr.get_or_add_trPr().find(qn("w:tblHeader")) is not None      # the headings repeat
    assert all(r._tr.get_or_add_trPr().find(qn("w:cantSplit")) is not None for r in rows)


def test_the_letterhead_is_on_every_page_and_each_paper_has_its_own():
    _flow, word, pdf = _download("directors_report", "mbp1_1", "list_shareholders")
    assert all(_size(s) == (21.0, 29.7) for s in word.sections) and len(word.sections) == 3
    heads = [" ".join(p.text for p in s.header.paragraphs) for s in word.sections]
    assert NAME in heads[0]
    assert any(h.strip() == "" for h in heads)             # MBP-1 is a director's own letter: no company letterhead
    pages = [p.extract_text() for p in pdf.pages]
    assert "CIN: U00000GJ2020PTC000000" in pages[0] and "CIN: U00000GJ2020PTC000000" in pages[1]
    assert "CIN:" not in next(t for t in pages if "FORM MBP" in t)


def test_a_nil_aoc2_fits_one_page():
    _flow, _word, pdf = _download("aoc2")
    assert len(pdf.pages) == 1
    assert "DIN: 00000002" in pdf.pages[0].extract_text()


def test_headings_and_signatures_are_not_left_behind():
    flow, _word, _pdf = _download("directors_report")
    assert flow and isinstance(flow[0], RunningHead) and not any(isinstance(x, PageBreak) for x in flow)
    text = lambda p: "".join(r.text for r in p.runs)
    heading = next(x for x in flow if isinstance(x, Para) and "Risk Management Policy" in text(x))
    assert heading.keep_next
    closing = next(x for x in flow if isinstance(x, Para) and "For and on behalf of the Board" in text(x))
    assert closing.keep_next


def test_a_letterhead_typed_further_down_stays_in_the_text():
    flow = parse_html('<p>Before</p><div data-running-head="1"><p>Name</p><hr></div><p>After</p>')
    assert not any(isinstance(x, RunningHead) for x in flow)
    assert any(isinstance(x, Table) for x in parse_html("<p>Partners:</p><table><tr><td>A</td></tr></table>"))


COMPANY = {"company_name": "Sample Traders Private Limited", "cin": "U00000GJ2020PTC000000", "registered_office_address": "1 Example Road, Surat",
           "shareholders": [{"name": "Asha Sample", "shares_held": 5000}], "share_transfers": [{"transferor_name": "Asha Sample", "number_of_shares": 10}]}


def test_registers_and_certificates_are_a4_and_fill_the_page():
    members = Document(io.BytesIO(rs.build_shareholders_doc(COMPANY, "Demo User")))
    assert _size(members.sections[0]) == (21.0, 29.7)
    assert abs(sum(_grid(members.tables[0])) - 15.92 * 567) < 30
    transfers = Document(io.BytesIO(rs.build_share_transfer_register_doc(COMPANY, "Demo User")))
    assert _size(transfers.sections[0]) == (29.7, 21.0)    # nine columns go across the page
    checklist = Document(io.BytesIO(rs.build_checklist_doc(COMPANY, [], "Demo User")))
    assert _size(checklist.sections[0]) == (21.0, 29.7)
