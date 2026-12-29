"""The related party table of a set of accounts, for Form AOC-2. Every name and figure here is made up."""
import io
import shutil

import pytest

from backend import roc_reader_parse as parse
from backend import roc_related as related

COLUMNS = [("Sr.|No.", 70), ("Name of Party", 300), ("Nature of|Transaction", 330), ("Nature of|Relation", 190),
           ("Current|Year|Amount|(Rs.)", 170), ("Current|Year|Closing|Balance", 170), ("Previous|Year|Amount|(Rs.)", 140),
           ("Previous|Year|Closing|Balance", 140)]
ROWS = [
    ("1", "Asha Sample", "Issue of Equity Share", "Director", "1400.000", "1400.000", "NA", "NA"),
    ("2", "Asha Sample", "Loan Taken", "Director", "20345.002", "20345.002", "NA", "NA"),
    ("3", "Orchid Traders", "Purchase of Goods", "Directors|Concern", "75600.000", "81234.000", "NA", "NA"),
    ("4", "Lotus Metal|Products Private|Limited", "Purchase of Goods", "Directors|Concern", "2650.000", "0.000", "NA", "NA"),
    ("5", "Lotus Metal|Products Private|Limited", "Advance Given for|Capital Assets", "Directors|Concern", "80045.000", "80045.000", "NA", "NA"),
]
EXPECTED = [("Asha Sample", "Issue of Equity Share", 1400.0, "shares or capital"),
            ("Asha Sample", "Loan Taken", 20345.002, "a loan or deposit"),
            ("Orchid Traders", "Purchase of Goods", 75600.0, ""),
            ("Lotus Metal Products Private Limited", "Purchase of Goods", 2650.0, ""),
            ("Lotus Metal Products Private Limited", "Advance Given for Capital Assets", 80045.0, "")]
BEFORE = ["15. Related Party Transaction", "i) List of Related Parties", "Management / Director", "a) Mrs. Asha Sample",
          "Concerns in which directors or relative of directors are interested", "a) Orchid Traders",
          "b) Lotus Metal Products Private Limited", "ii) Related Party Transactions"]


def scanned(turn=0.6):
    """The note as a scanner gives it: a slightly crooked picture with a ruled table."""
    from PIL import Image, ImageDraw, ImageFont
    font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 26)
    page = Image.new("L", (1750, 2300), 255)
    draw = ImageDraw.Draw(page)
    y = 120
    for line in BEFORE:
        draw.text((140, y), line, font=font, fill=0)
        y += 52
    draw.text((1350, y), "Amt (Rs. '000)", font=font, fill=0)
    y += 44
    left = 60
    widths = [w for _, w in COLUMNS]
    def row(cells, y):
        high = max(c.count("|") + 1 for c in cells) * 36 + 20
        x = left
        for text, width in zip(cells, widths):
            draw.rectangle([x, y, x + width, y + high], outline=0, width=2)
            for i, part in enumerate(text.split("|")):
                draw.text((x + 10, y + 10 + i * 36), part, font=font, fill=0)
            x += width
        return y + high
    y = row([head for head, _ in COLUMNS], y)
    for cells in ROWS:
        y = row(list(cells), y)
    out = io.BytesIO()
    page.rotate(turn, fillcolor=255, resample=Image.BICUBIC).save(out, "PDF", resolution=200)
    return out.getvalue()


def typed():
    """The same note from accounting software: the text is in the PDF."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Table
    out = io.BytesIO()
    style = getSampleStyleSheet()["Normal"]
    table = Table([[c.replace("|", "\n") for c in [h for h, _ in COLUMNS]]] + [[c.replace("|", "\n") for c in r] for r in ROWS],
                  style=[("GRID", (0, 0), (-1, -1), 0.6, colors.black), ("FONTSIZE", (0, 0), (-1, -1), 8)])
    SimpleDocTemplate(out, pagesize=landscape(A4)).build(
        [Paragraph(line, style) for line in BEFORE] + [Paragraph("Amt (Rs. '000)", style), table])
    return out.getvalue()


def rows_read(out):
    return [(r["party"], r["nature"], r["amount"], related.outside_188(r["nature"], r["relation"])) for r in out["rows"]]


@pytest.mark.parametrize("make", [typed, scanned])
def test_every_row_of_the_table_is_read(make):
    if make is scanned and not shutil.which("tesseract"):
        pytest.skip("Tesseract is not installed")
    raw = make()
    pages = parse.read_pdf(raw)
    out = related.read(raw, pages)
    assert rows_read(out) == EXPECTED
    assert out["unit"] == 1000                                      # "Amt (Rs. '000)": thousands of rupees
    assert [r["relation"] for r in out["rows"]][1:3] == ["Director", "Concern in which director is interested"]
    assert all(r["sure"] for r in out["rows"])


@pytest.mark.parametrize("nature, relation, why", [
    ("Purchase of Goods", "Director", ""),
    ("Sale of goods", "", ""),
    ("Rent paid", "Director", ""),
    ("Job work charges", "", ""),
    ("Advance given for capital assets", "", ""),
    ("Salary", "Relative of director", ""),
    ("Salary", "Director", "a director’s pay (section 197)"),
    ("Director Remuneration", "Director", "a director’s pay (section 197)"),
    ("Loan Taken", "Director", "a loan or deposit"),
    ("Unsecured loan repaid", "", "a loan or deposit"),
    ("Interest paid", "", "interest"),
    ("Issue of Equity Share", "Director", "shares or capital"),
    ("Reimbursement of expenses", "", "a reimbursement"),
    ("Something new", "", ""),                                     # not known: asked about
])
def test_only_section_188_dealings_go_into_aoc_2(nature, relation, why):
    assert related.outside_188(nature, relation) == why


@pytest.mark.parametrize("text, value", [
    ("86400.000", 86400.0), ("10126,001", 10126.001), ("1300,.000", 1300.0), ("1,01,26,001", 10126001.0),
    ("3,500", 3500.0), ("(250.50)", -250.5), ("NA", 0.0), ("-", 0.0), ("Purchase", None), ("", None)])
def test_figures_of_a_cell(text, value):
    assert related.money(text) == value


@pytest.mark.parametrize("text, unit", [("Amt (Rs. '000)", 1000), ("— Amt (Rs. 000)", 1000), ("(Rs. in Lakhs)", 100000),
                                        ("Amount in thousands", 1000), ("(₹ in Hundred)", 100), ("Rs. 5,000 was paid", 0),
                                        ("one lakh shares were issued", 0), ("Related Party Transactions", 0)])
def test_the_note_s_own_unit(text, unit):
    assert parse.unit_said(text) == unit
