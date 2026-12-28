"""Edited pages of the meeting minutes and the board report draft: kept clean, downloaded as Word or PDF."""
import asyncio
import io

import pytest
from docx import Document
from fastapi import HTTPException
from pypdf import PdfReader

from backend import page_export as pe
from backend import roc_annual
from backend.meetrix import router as mx

PAGE = "<h2>Sample meeting</h2><p>Typed in the editor</p><table><tr><td>Point one</td></tr></table>"


def test_the_page_becomes_word_or_pdf():
    word = pe.page_file(PAGE, {}, "docx", "Minutes - Sample/meeting")
    assert Document(io.BytesIO(word.body)).tables[0].cell(0, 0).text == "Point one"
    assert 'filename="Minutes - Samplemeeting.docx"' in word.headers["content-disposition"]
    pdf = pe.page_file(PAGE, {}, "pdf", "x")
    assert "Typed in the editor" in PdfReader(io.BytesIO(pdf.body)).pages[0].extract_text()


def test_a_kept_minutes_page_is_cleaned_and_left_out_of_the_list():
    patch = mx.SessionPatch(minutes_page=PAGE + "<script>x()</script><img src=x onerror=y()>")
    assert pe.clean_html(patch.minutes_page) == PAGE
    with pytest.raises(Exception):
        mx.SessionPatch(minutes_page="x" * 200_001)


def test_the_board_report_opens_in_the_editor_and_comes_back(monkeypatch):
    async def company(_):
        return {"company_name": "Sample Traders Private Limited", "cin": "U00000XX2020PTC000000", "directors": []}

    monkeypatch.setattr(roc_annual, "_company", company)
    shown = asyncio.run(roc_annual.board_report_draft("c1", True, None)).body.decode()
    assert "Sample Traders Private Limited" in shown and "Directors&#x27; Responsibility Statement" in shown
    assert "font-size:14pt" in shown                                            # headings keep their size
    res = asyncio.run(roc_annual.board_report_file("c1", pe.PageIn(html=shown + "<p>Added by hand</p>"), "docx", None))
    words = [p.text for p in Document(io.BytesIO(res.body)).paragraphs]
    assert "Added by hand" in words and any(w.startswith("Board's Report") for w in words)
    with pytest.raises(HTTPException):
        asyncio.run(roc_annual.board_report_file("c1", pe.PageIn(html="<p> </p>"), "docx", None))
