import io

import pytest

from backend.gst_annual import parsers as P
from backend.gst_annual.exports import unit_mismatch_warnings
from backend.gst_annual.router import unit_from_choice

reportlab = pytest.importorskip("reportlab")
from reportlab.lib.pagesizes import A4  # noqa: E402
from reportlab.pdfgen import canvas  # noqa: E402


def _inr(v):
    s = f"{v:.2f}"
    whole, dec = s.split(".")
    head, tail = whole[:-3], whole[-3:]
    parts = []
    while len(head) > 2:
        parts.insert(0, head[-2:])
        head = head[:-2]
    if head:
        parts.insert(0, head)
    return ",".join(parts + [tail]) + "." + dec


def _pdf(rows, heading="Trial Balance", unit_line=None, total=None):
    """rows: (indent_level, name, debit, credit). Groups at the left margin, ledgers indented, Debit / Credit columns."""
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    y = 800
    c.setFont("Helvetica-Bold", 11)
    c.drawString(180, y, "SPECTEVO HEALTH CARE PRIVATE LIMITED"); y -= 16
    c.drawString(260, y, heading); y -= 14
    if unit_line:
        c.setFont("Helvetica", 9); c.drawString(240, y, unit_line); y -= 14
    c.setFont("Helvetica-Bold", 9)
    c.drawString(440, y, "Closing Balance"); y -= 11
    c.drawString(420, y, "Debit"); c.drawString(510, y, "Credit"); y -= 16
    c.setFont("Helvetica", 9)
    for lvl, name, dr, cr in rows:
        c.drawString(39 + lvl * 19, y, name)
        if dr:
            c.drawRightString(470, y, _inr(dr))
        if cr:
            c.drawRightString(565, y, _inr(cr))
        y -= 13
    tdr = total[0] if total else sum(r[2] for r in rows if r[0] == 0)
    tcr = total[1] if total else sum(r[3] for r in rows if r[0] == 0)
    c.setFont("Helvetica-Bold", 9)
    c.drawString(39, y - 6, "G r a n d T o t a l")
    c.drawRightString(470, y - 6, _inr(tdr)); c.drawRightString(565, y - 6, _inr(tcr))
    c.save()
    return buf.getvalue()


ROWS = [
    (0, "Capital Account", 0, 100000.0), (1, "Reserves & Surplus", 0, 60000.0), (1, "Partner A", 0, 40000.0),
    (0, "Current Assets", 1000.0, 0), (1, "Sundry Debtors", 1000.0, 0),
    (0, "Sales Accounts", 0, 85688137.19), (1, "Sales", 0, 85688137.19),
    (0, "Purchase Accounts", 85788137.19 - 1000.0, 0), (1, "Purchase", 85788137.19 - 1000.0, 0),
]


def test_pdf_trial_balance_keeps_ledgers_not_group_totals():
    doc = P.parse_file("TrialBal.pdf", _pdf(ROWS))[0]
    assert doc["doc_type"] == "TRIAL_BALANCE" and not doc["warnings"]
    names = [r["ledger"] for r in doc["meta"]["ledgers"]]
    assert "Sales Accounts" not in names and "Sales" in names and "Capital Account" not in names   # no double counting
    assert doc["meta"]["sales"] == 85688137.19                                                       # not twice that
    assert doc["meta"]["unit_source"].startswith("no unit line")


def test_pdf_trial_balance_unit_heading_and_user_choice():
    heading = P.parse_file("tb.pdf", _pdf(ROWS, unit_line="In ` Hundreds"))[0]
    assert heading["meta"]["unit"] == 100.0 and heading["meta"]["sales"] == 8568813719.0
    chosen = P.parse_file("tb.pdf", _pdf(ROWS), unit=1000.0)[0]
    assert chosen["meta"]["unit_source"] == "chosen by you" and chosen["meta"]["sales"] == 85688137190.0


def test_pdf_trial_balance_that_does_not_tally_is_flagged():
    doc = P.parse_file("tb.pdf", _pdf(ROWS, total=(1.0, 1.0)))[0]
    assert any("Grand Total" in w for w in doc["warnings"])


def test_unit_choice_from_the_upload_screen():
    assert unit_from_choice("") is None and unit_from_choice("auto") is None
    assert unit_from_choice("Hundreds") == 100.0 and unit_from_choice("crores") == 1e7
    with pytest.raises(Exception):
        unit_from_choice("tens")


class _G9:
    def f(self, *_):
        return 0


def test_trial_balance_and_audited_statements_must_agree():
    tb = [{"ledger": "Sales", "group": "Sales Accounts", "debit": 0, "credit": 85688137.19, "net": -85688137.19}]
    ds = {"tb": tb, "fs": {"revenue_from_operations": 856881.37}}
    msg = " ".join(w["msg"] for w in unit_mismatch_warnings(ds, _G9()))
    assert "exactly 100 times" in msg and "Choose the unit" in msg
    ds = {"tb": tb, "fs": {"revenue_from_operations": 85688137.0}}
    assert unit_mismatch_warnings(ds, _G9()) == []
    ds = {"tb": tb, "fs": {"revenue_from_operations": 60000000.0}}
    assert "do not agree" in unit_mismatch_warnings(ds, _G9())[0]["msg"]
