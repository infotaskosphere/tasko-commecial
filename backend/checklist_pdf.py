"""A LeadSense Document Checklist as a PDF, drawn on the server so ChatPilot can attach it to a WhatsApp reply.

`checklist` is the shape LeadSense > Document Checklist uses: {name, short, sections: [{title, items: [{text, note,
optional, options, pick}]}], notes, note}. `company` is a company record from Master Data (all fields optional).
"""
from __future__ import annotations

import base64
import io
import re
from datetime import date

from fpdf import FPDF
from fpdf.fonts import FontFace

DEFAULT_NOTE = ("Kindly share clear scans or photos of the documents listed above. "
                "Items marked Optional are needed only if they apply to you.")
_SWAP = {"\u2019": "'", "\u2018": "'", "\u201c": '"', "\u201d": '"', "\u2013": "-", "\u2014": "-", "\u2022": "-",
         "\u2026": "...", "\u20b9": "Rs. "}


def _t(value) -> str:
    """Text the built-in PDF fonts can draw."""
    s = " ".join(str(value or "").split())
    for a, b in _SWAP.items():
        s = s.replace(a, b)
    return s.encode("latin-1", "replace").decode("latin-1")


def _rgb(hex_color, fallback=(13, 71, 161)):
    m = re.fullmatch(r"#?([0-9a-fA-F]{6})", str(hex_color or "").strip())
    return tuple(int(m.group(1)[i:i + 2], 16) for i in (0, 2, 4)) if m else fallback


def file_name(checklist: dict) -> str:
    base = re.sub(r"[^A-Za-z0-9 .\-]+", " ", str(checklist.get("short") or checklist.get("name") or "Checklist"))
    return f"{' '.join(base.split()) or 'Checklist'} - Document Checklist.pdf"


def count(checklist: dict) -> int:
    return sum(len(s.get("items") or []) for s in checklist.get("sections") or [])


def build(checklist: dict, company: dict | None = None, client_name: str = "", client_phone: str = "",
          on: date | None = None) -> bytes:
    company = company or {}
    brand = _rgb(company.get("invoice_custom_color") or company.get("brand_color"))
    lite = tuple(int(c + (255 - c) * 0.92) for c in brand)
    name = _t(company.get("name"))

    class Sheet(FPDF):
        def footer(self):
            self.set_y(-11)
            self.set_font("Helvetica", "", 7.5)
            self.set_text_color(120, 130, 140)
            self.cell(0, 5, f"{name + '  |  ' if name else ''}Page {self.page_no()} of {{nb}}", align="C")

    pdf = Sheet(format="A4")
    pdf.set_margins(12, 12, 12)
    pdf.set_auto_page_break(True, margin=16)
    pdf.add_page()
    width = pdf.epw

    # company
    top = pdf.get_y()
    left = 12
    logo = str(company.get("logo_base64") or "")
    if logo:
        try:
            raw = base64.b64decode(re.sub(r"^data:image/[^;]+;base64,", "", logo))
            pdf.image(io.BytesIO(raw), x=12, y=top, h=16)
            left = 46
        except Exception:
            left = 12
    pdf.set_xy(left, top)
    pdf.set_font("Helvetica", "B", 14)
    pdf.set_text_color(*brand)
    pdf.cell(0, 7, name, new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "", 8)
    pdf.set_text_color(90, 100, 110)
    contact = "  |  ".join(x for x in (_t(company.get("phone")), _t(company.get("email")), _t(company.get("website"))) if x)
    for line in (_t(company.get("address")), contact):
        if line:
            pdf.set_x(left)
            pdf.multi_cell(pdf.w - 12 - left, 4, line, new_x="LMARGIN", new_y="NEXT")
    pdf.set_y(max(pdf.get_y(), top + 17) + 2)

    # title band
    pdf.set_fill_color(*brand)
    pdf.set_text_color(255, 255, 255)
    pdf.set_font("Helvetica", "B", 12)
    pdf.cell(width, 9, "DOCUMENT CHECKLIST", align="C", fill=True, new_x="LMARGIN", new_y="NEXT")

    # prepared for / details
    y, half = pdf.get_y() + 2, width / 2
    pdf.set_draw_color(205, 212, 220)
    pdf.rect(12, y, width, 17)
    pdf.line(12 + half, y, 12 + half, y + 17)
    for x, head, first, second in (
            (12, "PREPARED FOR", _t(client_name) or "-", _t(client_phone)),
            (12 + half, "CHECKLIST DETAILS", f"Service: {_t(checklist.get('short') or checklist.get('name'))}",
             f"Date: {(on or date.today()).strftime('%d %b %Y')}   |   Documents: {count(checklist)}")):
        pdf.set_xy(x + 3, y + 2)
        pdf.set_font("Helvetica", "B", 7)
        pdf.set_text_color(*brand)
        pdf.cell(half - 6, 4, head)
        pdf.set_xy(x + 3, y + 6.5)
        pdf.set_font("Helvetica", "B", 9.5)
        pdf.set_text_color(30, 35, 45)
        pdf.cell(half - 6, 4.5, first[:58])
        pdf.set_xy(x + 3, y + 11.5)
        pdf.set_font("Helvetica", "", 8.5)
        pdf.set_text_color(80, 90, 100)
        pdf.cell(half - 6, 4, second)
    pdf.set_y(y + 20)

    # documents
    pdf.set_draw_color(215, 221, 227)
    pdf.set_font("Helvetica", "", 8.8)
    pdf.set_text_color(35, 40, 50)
    head = FontFace(emphasis="BOLD", color=(255, 255, 255), fill_color=brand, size_pt=8.5)
    group = FontFace(emphasis="BOLD", color=brand, fill_color=lite, size_pt=8)
    n, first = 0, True
    for section in checklist.get("sections") or []:
        # a group heading is never left alone at the foot of a page
        if not first and pdf.get_y() > pdf.h - 16 - 32:
            pdf.add_page()
            first = True
        pdf.set_fill_color(255, 255, 255)
        pdf.set_text_color(35, 40, 50)
        with pdf.table(width=width, col_widths=(9, 58, 45, 16), headings_style=head, line_height=4.6, padding=1.4,
                       text_align=("CENTER", "LEFT", "LEFT", "CENTER"), v_align="TOP",
                       first_row_as_headings=first) as table:
            if first:
                table.row(["Sr", "Document", "Details", "Received"])
            if section.get("title"):
                table.row().cell(_t(section["title"]).upper(), colspan=4, style=group, align="LEFT")
            for item in section.get("items") or []:
                n += 1
                text = _t(item.get("text"))
                if item.get("optional"):
                    text += "  (Optional)"
                options = [_t(o) for o in item.get("options") or [] if _t(o)]
                if options:
                    if item.get("pick"):
                        text += f"  - {_t(item['pick'])}"
                    text += "".join(f"\n   - {o}" for o in options)
                table.row([str(n), text, _t(item.get("note")), "[   ]"])
        first = False

    pdf.ln(4)
    pdf.set_font("Helvetica", "B", 8.5)
    pdf.set_text_color(*brand)
    pdf.cell(0, 5, "Notes", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "", 8.5)
    pdf.set_text_color(60, 70, 80)
    for line in [*(checklist.get("notes") or []), checklist.get("note") or DEFAULT_NOTE]:
        if _t(line):
            pdf.multi_cell(width, 4.4, _t(line), new_x="LMARGIN", new_y="NEXT")
    return bytes(pdf.output())
