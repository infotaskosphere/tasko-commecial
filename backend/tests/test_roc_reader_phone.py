"""Statements photographed with a phone: shadowed paper, a slant, and readings that each slip somewhere. All names and
figures are made up."""
import io
import shutil

import pytest

from backend import roc_reader_learn as learn
from backend import roc_reader_parse as parse
from backend import roc_reader_solve as solve
from backend import roc_reader_table as table

# label, this year, last year
BALANCE = [("EQUITY AND LIABILITIES", None, None), ("(a) Share capital", "2,00,000", "2,00,000"),
           ("(b) Reserves and surplus", "(3,41,260)", "(5,18,905)"), ("", "(1,41,260)", "(3,18,905)"),
           ("(a) Long Term Borrowings", "9,83,417", "8,76,540"), ("(a) Deferred Tax Liabilities (Net)", "12,845", "7,310"),
           ("A) Total outstanding dues of micro and small enterprises", "27,500", "18,000"),
           ("B) Total outstanding dues (Others)", "-", "-"), ("(b) Other current liabilities", "4,15,000", "3,92,000"),
           ("TOTAL", "12,97,502", "9,74,945"), ("ASSETS", None, None),
           ("(i) Property, Plant and Equipment", "7,58,214", "6,41,337"), ("(c) Cash and Bank Balances", "1,86,449", "42,871"),
           ("(e) Other Current Assets", "3,52,839", "2,90,737"), ("TOTAL", "12,97,502", "9,74,945")]
PROFIT = [("Revenue from operations (net)", "24,61,380", "8,13,900"), ("Other Income", "815", "-"),
          ("Total revenue", "24,62,195", "8,13,900"), ("Operational Expenses", "21,07,462", "6,88,214"),
          ("Total Expenses", "22,24,550", "8,59,742"), ("Profit before exceptional items and tax", "2,37,645", "(45,842)"),
          ("Exceptional Items Expense (Income)", "-", "-"),
          ("Profit / (Loss) after exceptional items & before tax", "2,37,645", "(45,842)"),
          ("(a) Current tax expense", "-", "-"), ("(c) Deferred Tax Charges/ (Credit)", "5,535", "3,118"),
          ("Profit/Loss after Taxation for the year", "2,32,110", "(48,960)")]
EXPECTED = {"share_capital": (200000, 200000), "reserves": (-341260, -518905), "long_term_borrowings": (983417, 876540),
            "deferred_tax_liability": (12845, 7310), "payables_msme": (27500, 18000),
            "other_current_liabilities": (415000, 392000), "ppe": (758214, 641337), "cash": (186449, 42871),
            "other_current_assets": (352839, 290737), "revenue": (2461380, 813900), "total_income": (2462195, 813900),
            "total_expenses": (2224550, 859742), "profit_before_tax": (237645, -45842), "deferred_tax": (5535, 3118),
            "profit_after_tax": (232110, -48960)}


def _photograph() -> bytes:
    """The two statements printed with ruled columns, then shadowed and turned as a hand-held photo is."""
    import numpy as np
    from pdf2image import convert_from_bytes
    from PIL import Image
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    buffer = io.BytesIO()
    sheet = canvas.Canvas(buffer, pagesize=A4)
    for title, rows in (("Balance Sheet as at 31st March, 2026", BALANCE),
                        ("Statement of Profit and Loss for the year ended 31st March 2026", PROFIT)):
        sheet.setFont("Helvetica-Bold", 11)
        sheet.drawString(50, 790, "IMAGINARY WIDGETS PRIVATE LIMITED")
        sheet.drawString(50, 772, title)
        sheet.setFont("Helvetica", 9.5)
        sheet.drawString(60, 745, "Particulars")
        sheet.drawRightString(455, 745, "31st March, 2026")
        sheet.drawRightString(545, 745, "31st March, 2025")
        y = 720
        for label, now, before in rows:
            sheet.drawString(60, y, label)
            if now is not None:
                sheet.drawRightString(455, y - 2, now)
                sheet.drawRightString(545, y - 3, before)
            y -= 22
        for x in (45, 375, 465, 555):
            sheet.line(x, 760, x, y + 10)
        for level in (760, 737, y + 10):
            sheet.line(45, level, 555, level)
        sheet.showPage()
    sheet.save()

    pages = []
    for index, image in enumerate(convert_from_bytes(buffer.getvalue(), dpi=200, grayscale=True)):
        ink = np.asarray(image, dtype=np.float32) / 255
        down, across = np.mgrid[0:ink.shape[0], 0:ink.shape[1]]
        light = 215 - 80 * (across / ink.shape[1]) - 25 * (down / ink.shape[0])       # grey, darker to one side
        shot = Image.fromarray(np.clip(ink * light + 12, 0, 255).astype(np.uint8))
        pages.append(shot.rotate(1.1 if index else -0.9, resample=Image.BICUBIC, expand=True, fillcolor=120))
    out = io.BytesIO()
    pages[0].save(out, "PDF", resolution=200, save_all=True, append_images=pages[1:])
    return out.getvalue()


@pytest.mark.skipif(not (shutil.which("tesseract") and shutil.which("pdftoppm")), reason="needs the scan reading tools")
def test_a_shadowed_slanted_photo_reads_every_figure_of_both_years():
    pages = parse.read_pdf(_photograph(), statements=True)
    assert [p.scanned for p in pages] == [True, True] and all(p.alts for p in pages)
    fin = parse.parse_financials(pages)
    rows = {k: (r["current"].value, r["previous"].value if r["previous"] else None) for k, r in fin["rows"].items()}
    assert {k: rows.get(k) for k in EXPECTED} == EXPECTED
    assert parse.check_financials(fin) == [] and parse.check_financials(fin, "previous") == []


def found(value, conf=90.0, page=1):
    return parse.Found(value, conf, page, (0, 0, 10, 10))


def options(readings, seen=None, typical=500_000.0, key="revenue"):
    """`readings`: [(value, reading number)]."""
    return solve.choices([(found(v), r) for v, r in readings], seen or {}, typical, key)


def test_the_reading_that_adds_up_beats_the_commoner_one():
    sheet = {"share_capital": options([(400000, 0), (400000, 1), (100000, 2)], key="share_capital"),
             "reserves": options([(-60000, 0)], key="reserves"), "cash": options([(40000, 0)], key="cash")}
    picked, total, sides = solve.balance(sheet, options([(40000, 0)]), [parse.LIABILITIES, parse.ASSETS], {}, set(), {})
    assert picked["share_capital"].value == 100000 and total.value == 40000 and len(sides) == 2


def test_a_missed_figure_is_worked_out_only_when_the_document_prints_it():
    def run(seen):
        sheet = {"share_capital": options([(100000, 0)], key="share_capital"), "cash": options([(130000, 0)], key="cash")}
        return solve.balance(sheet, options([(130000, 0)]), [parse.LIABILITIES, parse.ASSETS], seen,
                             {"long_term_borrowings"}, {"long_term_borrowings": found(0.0)})[0]

    assert run({30000.0: {4}})["long_term_borrowings"].value == 30000
    assert "long_term_borrowings" not in run({})


def test_a_dash_read_as_a_digit_is_taken_as_nil():
    account = {key: options(rows, key=key) for key, rows in {
        "revenue": [(900000, 0)], "total_income": [(900000, 0)], "total_expenses": [(600000, 0)],
        "exceptional": [(7, 0)], "profit_before_tax": [(300000, 0)]}.items()}
    picked, agreed = solve.profit(account, {}, set(), {})
    assert picked["exceptional"].value == 0 and {"profit_before_tax", "total_expenses", "other_income"} <= agreed


def words(*placed):
    """[(text, left, top)] on one page."""
    return [parse.Line(1, [parse.Word(t, 90.0, (x, y, x + 12 * len(t), y + 20))]) for t, x, y in placed]


def test_a_slant_keeps_each_figure_with_its_name_and_year():
    rows = []
    for i, (name, now, before) in enumerate([("Share capital", "1,00,000", "1,00,000"), ("Trade receivables", "55,120", "-"),
                                             ("Cash and bank", "9,310", "8,775"), ("Inventories", "-", "4,020")]):
        y = 100 + 45 * i
        # the figures stand lower the further right they are, as on a page photographed askew
        rows += [(name, 50, y), (now, 900 - 12 * len(now), y + 14), (before, 1100 - 12 * len(before), y + 18)]
    read = {label: {k: v and v[0] for k, v in cells.items()}
            for reading in table.statement_readings(words(*rows), 2) for label, cells, _ in reading if label}
    assert read["Share capital"] == {"current": 100000, "previous": 100000}
    assert read["Trade receivables"] == {"current": 55120, "previous": 0}
    assert read["Inventories"] == {"current": 0, "previous": 4020}


def test_a_firm_without_and_co_is_still_named():
    lines = [parse.Line(1, [parse.Word(t, 95.0, (i * 120, top, i * 120 + 100, top + 20)) for i, t in enumerate(text.split())])
             for top, text in ((0, "For Rao & Mehta"), (30, "Chartered Accountants"))]
    assert parse.parse_audit_report([parse.Page(1, lines, False)])["firm_name"].value == "RAO & MEHTA"


def test_a_line_learnt_from_a_correction_ignores_the_unnamed_total_beside_it():
    lines = [{"statement": "pl", "label": "Turnover of services", "current": 5000.0},
             {"statement": "pl", "label": "", "current": 5000.0}]
    assert learn.learn_labels(lines, {"revenue": 5000.0}, {}, {}) == {"turnover of services": "revenue"}
