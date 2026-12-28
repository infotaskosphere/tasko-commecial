"""A page from the Word editor made into a file, and cleaned before it is kept.

Shared by the screens that open the editor: trademark drafting, meeting minutes and the board report draft.
"""
from __future__ import annotations

import re
from typing import Any, Dict
from urllib.parse import quote

from bs4 import BeautifulSoup, CData, Comment, Declaration, Doctype, ProcessingInstruction
from fastapi import HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field

from backend.tm_doc_render import PageOptions, make_docx, make_pdf, parse_pages

DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"

# what the Word editor writes; anything else is dropped before a page is kept and shown to someone else
_TAGS = {"p", "div", "span", "br", "hr", "b", "strong", "i", "em", "u", "s", "strike", "sub", "sup", "font", "mark",
         "ul", "ol", "li", "table", "thead", "tbody", "tfoot", "tr", "td", "th", "colgroup", "col", "blockquote",
         "h1", "h2", "h3", "h4", "h5", "h6", "pre"}
_ATTRS = {"style", "class", "colspan", "rowspan", "align", "valign", "width", "face", "size", "color", "start", "type"}
_DROPPED = ["script", "style", "iframe", "frame", "object", "embed", "svg", "math", "template", "noscript", "form",
            "input", "button", "select", "textarea", "link", "meta", "base", "video", "audio"]


class PageIn(BaseModel):
    html: str = Field("", max_length=300_000)            # the page as it stands in the editor
    options: Dict[str, Any] = Field(default_factory=dict)


def has_words(html: str) -> bool:
    return bool(re.sub(r"<[^>]*>|&nbsp;|\s", "", html or ""))


def clean_html(html: str) -> str:
    """The page with its layout only: no scripts, links, pictures or anything that runs or loads."""
    if not (html or "").strip():
        return ""
    soup = BeautifulSoup(html, "html.parser")
    for node in soup.find_all(string=lambda t: isinstance(t, (Comment, Declaration, Doctype, ProcessingInstruction, CData))):
        node.extract()
    for tag in soup.find_all(_DROPPED):
        tag.extract()
    for tag in soup.find_all(True):
        if tag.name not in _TAGS:
            tag.unwrap()
            continue
        for attr in list(tag.attrs):
            if not (attr in _ATTRS or attr.startswith("data-")):
                del tag[attr]
        if re.search(r"url\s*\(|expression|@import|\\", tag.get("style") or "", re.I):
            del tag["style"]
    return str(soup)


def page_file(html: str, options: Dict[str, Any], fmt: str, name: str) -> Response:
    """The page as a Word or PDF download. Blocking: call it off the event loop."""
    page = PageOptions.read(options)
    safe = re.sub(r"[^A-Za-z0-9 ._-]+", "", name or "").strip()[:110] or "Document"
    try:
        flow = parse_pages([clean_html(html)])
        content = make_pdf(flow, page, safe) if fmt == "pdf" else make_docx(flow, page)
    except ValueError as e:
        raise HTTPException(422, str(e))
    return Response(content=content, media_type="application/pdf" if fmt == "pdf" else DOCX,
                    headers={"Content-Disposition": f"attachment; filename=\"{safe}.{fmt}\"; filename*=UTF-8''{quote(safe)}.{fmt}",
                             "Access-Control-Expose-Headers": "Content-Disposition"})
