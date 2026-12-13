"""Annual filing assistant: figures, Schedule III / board / audit checks, prior-year differences, data sheet."""
import asyncio
import io
import sys
import types
import warnings

import pytest

pytest.importorskip("mongomock_motor")
from mongomock_motor import AsyncMongoMockClient  # noqa: E402

import backend.roc_annual as ra  # noqa: E402

warnings.filterwarnings("ignore")


def run(c):
    return asyncio.run(c)


def workbook(rows):
    from openpyxl import Workbook
    wb = Workbook()
    ws = wb.active
    for r in rows:
        ws.append(r)
    b = io.BytesIO()
    wb.save(b)
    return b.getvalue()


GOOD = [["Particulars", "Note", "31-Mar-26", "31-Mar-25"],
        ["Equity share capital", 2, 1000000, 1000000], ["Reserves and surplus", 3, 4000000, 3500000], ["Trade payables", 5, 800000, 700000],
        ["Total equity and liabilities", "", 5800000, 5200000], ["Total assets", "", 5800000, 5200000],
        ["Revenue from operations", 12, 9000000, 8000000], ["Other income", 13, 100000, 50000], ["Total income", "", 9100000, 8050000],
        ["Total expenses", "", 8600000, 7600000], ["Profit before tax", "", 500000, 450000], ["Tax expense", "", 125000, 112500],
        ["Profit for the year", "", 375000, 337500]]


def test_numbers_and_note_column():
    assert ra._num("1,23,456.50") == 123456.5 and ra._num("(500)") == -500 and ra._num("Total") is None and ra._num(True) is None
    f = ra.read_financials(workbook(GOOD))
    assert f["share_capital"]["current"] == 1000000 and f["share_capital"]["previous"] == 1000000   # the Note column is skipped
    assert f["revenue"]["current"] == 9000000 and f["pat"]["previous"] == 337500 and f["total_assets"]["current"] == 5800000


def test_clean_statements_raise_no_financial_flags():
    assert ra.financial_checks(ra.read_financials(workbook(GOOD))) == []


def test_unbalanced_and_missing_heads_are_flagged():
    bad = [r[:] for r in GOOD]
    bad[5][2] = 5700000                                           # assets no longer equal equity and liabilities
    bad = [r for r in bad if r[0] != "Trade payables"]
    msgs = " | ".join(c["message"] for c in ra.financial_checks(ra.read_financials(workbook(bad))))
    assert "differ by 100,000 this year" in msgs and "Trade payables" in msgs and "Balance sheet" in {c["area"] for c in ra.financial_checks(ra.read_financials(workbook(bad)))}


def test_profit_arithmetic_flag():
    bad = [r[:] for r in GOOD]
    bad[10][2] = 450000                                           # PBT wrong vs income - expenses
    assert any("Total income less total expenses" in c["message"] for c in ra.financial_checks(ra.read_financials(workbook(bad))))


def test_text_checklists():
    board = "State of the Company's affairs. Dividend. Directors' Responsibility Statement. Risk management. CSR."
    res = {r["item"]: r["found"] for r in ra.checklist(board, ra.BOARD_ITEMS)}
    assert res["Dividend"] and res["Risk management"] and not res["Deposits"] and not res["Related party transactions (AOC-2)"]
    aud = {r["item"]: r["found"] for r in ra.checklist("Opinion. Basis for Opinion. Key Audit Matters. CARO 2020 annexure.", ra.AUDIT_ITEMS)}
    assert aud["Key audit matters"] and aud["Companies (Auditor's Report) Order (CARO) annexure"] and not aud["Going concern"]


def test_prior_year_differences_need_a_reason():
    f = ra.read_financials(workbook(GOOD))
    d = ra.prior_year_diffs(f, {"turnover": 8000000, "profit_after_tax": 300000, "share_capital": 1000000})
    assert [x["key"] for x in d] == ["pat"] and d[0]["difference"] == 37500


@pytest.fixture
def co(monkeypatch):
    import backend.dependencies as dep
    new = AsyncMongoMockClient()["roc_ann_test"]
    old = dep.db
    for name, mod in list(sys.modules.items()):
        cur = getattr(mod, "db", None)
        if name.startswith("backend") and (cur is old or isinstance(cur, type(new))):
            monkeypatch.setattr(mod, "db", new, raising=False)
    monkeypatch.setattr(ra, "COMPANIES", new.roc_companies)
    run(new.roc_companies.insert_one({"id": "c1", "company_name": "Acme Pvt Ltd", "cin": "U1", "financial_data": {"profit_after_tax": 300000},
                                      "directors": [{"name": "A", "din": "01", "designation": "Director"}]}))
    return new


class Up:
    def __init__(self, name, data):
        self.filename, self._d = name, data

    async def read(self):
        return self._d


def test_analyze_save_reasons_and_datasheet(co):
    from docx import Document
    d = Document()
    d.add_paragraph("Dividend and Directors' Responsibility Statement")
    b = io.BytesIO()
    d.save(b)
    u = types.SimpleNamespace(id="u")
    out = run(ra.analyze("c1", Up("fs.xlsx", workbook(GOOD)), Up("br.docx", b.getvalue()), None, u))
    assert out["figures"]["pat"]["current"] == 375000 and out["prior_year_diffs"][0]["key"] == "pat"
    assert any(c["area"] == "Board report" for c in out["checks"])
    run(ra.save_reasons("c1", ra.ReasonsIn(reasons={"pat": "Restated for prior-period item"}), u))
    from openpyxl import load_workbook
    ws = load_workbook(io.BytesIO(ra.datasheet_xlsx(run(co.roc_companies.find_one({"id": "c1"}))))).worksheets
    assert [w.title for w in ws] == ["Company", "AOC-4 financials", "Directors (MGT-7)", "Review flags"]
    rows = {r[0].value: r[3].value for r in ws[1].iter_rows(min_row=2)}
    assert rows["Profit for the year"] == "Restated for prior-period item"
    with pytest.raises(Exception):
        run(ra.analyze("c1", Up("x.pdf", b"x"), None, None, u))
    with pytest.raises(Exception):
        run(ra.analyze("c1", None, None, None, u))


def test_ratios_and_schedule3_sense_checks():
    f = ra.read_financials(workbook(GOOD))
    r = ra.ratios(f)
    assert r[0]["net_worth"] == 5000000 and r[0]["net_profit_margin_pct"] == round(375000 / 9000000 * 100, 2)
    bad = {"share_capital": {"current": 100, "previous": 100}, "reserves": {"current": -500, "previous": 100},
           "revenue": {"current": 1000, "previous": 1000}, "trade_receivables": {"current": 2000, "previous": 1}}
    msgs = " | ".join(c["message"] for c in ra.schedule3_checks(bad))
    assert "Net worth is negative" in msgs and "receivables exceed" in msgs
    assert ra.schedule3_checks(f) == []


def test_board_report_draft_has_figures_and_sections():
    from docx import Document
    f = ra.read_financials(workbook(GOOD))
    raw = ra.board_report_docx({"company_name": "Acme", "cin": "U1", "directors": [{"name": "Asha"}]}, {"figures": f})
    d = Document(io.BytesIO(raw))
    txt = "\n".join(p.text for p in d.paragraphs)
    assert "Board's Report — Acme" in d.paragraphs[0].text and "Asha" in txt and "Directors' Responsibility Statement" in txt
    assert any("9,000,000" in c.text for t in d.tables for r_ in t.rows for c in r_.cells)
    # the draft covers every board-report item the checker looks for
    assert all(x["found"] for x in ra.checklist(txt, ra.BOARD_ITEMS))
