"""Sales returns and purchase returns reach GSTR-9 / 9C: as their own uploads, or as return vouchers in the registers."""
import io

import pytest

openpyxl = pytest.importorskip("openpyxl")

from backend.gst_annual import engine as E  # noqa: E402
from backend.gst_annual import parsers as P  # noqa: E402

HEAD = ["Invoice No", "Invoice Date", "GSTIN of Recipient", "Customer Name", "Voucher Type", "Taxable Value", "IGST", "CGST", "SGST"]


def xlsx(title, rows, head=HEAD, sheet="Sheet1"):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = sheet
    if title:
        ws.append([title])
    ws.append(head)
    for r in rows:
        ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def docs_of(name, content, hint):
    return [{"doc_type": d["doc_type"], "records": d["records"], "meta": d["meta"]} for d in P.parse_file(name, content, hint)]


def test_a_sales_return_voucher_in_the_sales_register_is_a_credit_note():
    content = xlsx("Sales Register 2025-26", [
        ["S-1", "2025-05-10", "24ABCDE1234F1Z5", "Mehta Traders", "Sales", 100000, 0, 9000, 9000],
        ["SR-1", "2025-06-02", "24ABCDE1234F1Z5", "Mehta Traders", "Sales Return", -20000, 0, -1800, -1800],
    ])
    docs = docs_of("sales.xlsx", content, "SALES_REGISTER")
    assert docs[0]["doc_type"] == "SALES_REGISTER"
    by = {r["inv_no"]: r for r in docs[0]["records"]}
    assert by["S-1"]["doc"] == "INV" and by["SR-1"]["doc"] == "CN" and by["SR-1"]["txval"] == 20000


def test_returns_uploaded_separately_become_credit_notes_for_gstr9():
    sret = xlsx("Sales Return Register", [["CN-7", "2025-08-01", "24ABCDE1234F1Z5", "Mehta Traders", "", 5000, 0, 450, 450]])
    head = ["Invoice No", "Invoice Date", "GSTIN of Supplier", "Supplier Name", "Voucher Type", "Taxable Value", "IGST", "CGST", "SGST"]
    pret = xlsx("Purchase Returns", [["PR-3", "2025-09-01", "27PQRSX5678K1Z2", "Steel Co", "", 8000, 1440, 0, 0]], head)
    s = docs_of("sales_returns.xlsx", sret, "SALES_RETURN_REGISTER")
    p = docs_of("purchase_returns.xlsx", pret, "PURCHASE_RETURN_REGISTER")
    assert s[0]["doc_type"] == "SALES_RETURN_REGISTER" and p[0]["doc_type"] == "PURCHASE_RETURN_REGISTER"
    # a returns sheet dropped in the plain sales zone is still read as returns
    assert docs_of("sr.xlsx", sret, "SALES_REGISTER")[0]["doc_type"] == "SALES_RETURN_REGISTER"
    ds = E.build_dataset(s + p, "2025-26")
    assert [(r["doc"], r["txval"]) for r in ds["sales"]] == [("CN", 5000)]
    assert [(r["doc"], r["iamt"]) for r in ds["purchases"]] == [("CN", 1440)]


def test_a_register_named_for_the_gst_return_is_not_taken_as_returns():
    content = xlsx("Sales register for GST return filing", [["S-9", "2025-05-10", "", "Walk-in", "Sales", 1000, 0, 90, 90]])
    assert docs_of("s.xlsx", content, None)[0]["doc_type"] == "SALES_REGISTER"


def test_tally_excel_trial_balance_with_debit_credit_below_and_group_totals():
    rows = [["Spectevo Healthcare"], ["Trial Balance"], ["1-Apr-25 to 31-Mar-26"],
            ["Particulars", "Closing Balance", None], [None, "Debit", "Credit"],
            ["Capital Account", None, 1970000], ["Binita Patel", None, 40000], ["Dr Ashok Desai", None, 40000], ["Heta Desai", None, 1890000],
            ["Current Liabilities", None, 150000], ["Duties & Taxes", None, 100000], ["Output CGST", None, 50000], ["Output SGST", None, 50000],
            ["Trade Payables", None, 50000],
            ["Sales Accounts", None, 950000], ["Sales", None, 1000000], ["Sales Return", 50000, None],
            ["Grand Total", 0, 0]]
    led = P.parse_trial_balance(rows, 3, 1.0)
    names = [x["ledger"] for x in led]
    assert names == ["Binita Patel", "Dr Ashok Desai", "Heta Desai", "Output CGST", "Output SGST", "Trade Payables", "Sales", "Sales Return"]
    assert sum(x["credit"] for x in led) == 3120000                      # nothing counted twice
    assert next(x for x in led if x["ledger"] == "Output CGST")["group"] == "Duties & Taxes"
    assert P.tb_sales(led) == 950000                                    # sales less the sales return


SSML = b"""<?xml version="1.0"?>
<Workbook xmlns="urn:schemas-microsoft-com:office:spreadsheet" xmlns:ss="urn:schemas-microsoft-com:office:spreadsheet">
 <Worksheet ss:Name="Sales Register"><Table>
  <Row><Cell ss:MergeAcross="3"><Data ss:Type="String">Sales Register 1-Apr-25 to 31-Mar-26</Data></Cell></Row>
  <Row><Cell><Data ss:Type="String">Invoice No</Data></Cell><Cell><Data ss:Type="String">Invoice Date</Data></Cell>
   <Cell><Data ss:Type="String">GSTIN of Recipient</Data></Cell><Cell><Data ss:Type="String">Customer Name</Data></Cell>
   <Cell><Data ss:Type="String">Taxable Value</Data></Cell><Cell><Data ss:Type="String">CGST</Data></Cell><Cell><Data ss:Type="String">SGST</Data></Cell></Row>
  <Row><Cell><Data ss:Type="String">S-1</Data></Cell><Cell><Data ss:Type="String">2025-05-10</Data></Cell>
   <Cell><Data ss:Type="String">24ABCDE1234F1Z5</Data></Cell><Cell><Data ss:Type="String">Mehta Traders</Data></Cell>
   <Cell><Data ss:Type="Number">100000</Data></Cell><Cell><Data ss:Type="Number">9000</Data></Cell><Cell ss:Index="7"><Data ss:Type="Number">9000</Data></Cell></Row>
 </Table></Worksheet></Workbook>"""


def test_a_register_saved_as_excel_xml_is_read():
    docs = docs_of("Sales Register.xml", SSML, "SALES_REGISTER")
    assert docs[0]["doc_type"] == "SALES_REGISTER"
    (r,) = docs[0]["records"]
    assert (r["inv_no"], r["txval"], r["camt"], r["samt"]) == ("S-1", 100000, 9000, 9000)


def test_a_register_saved_as_tally_report_xml_is_read():
    xml = (b"<ENVELOPE>"
           b"<DSPVCHDATE>10-May-25</DSPVCHDATE><DSPVCHLEDACCOUNT>Mehta Traders</DSPVCHLEDACCOUNT><DSPVCHTYPE>Sales</DSPVCHTYPE>"
           b"<DSPVCHNUMBER>S-1</DSPVCHNUMBER><DSPVCHGSTIN>24ABCDE1234F1Z5</DSPVCHGSTIN><TAXABLEVALUE>100000</TAXABLEVALUE>"
           b"<CGST>9000</CGST><SGST>9000</SGST>"
           b"<DSPVCHDATE>02-Jun-25</DSPVCHDATE><DSPVCHLEDACCOUNT>Mehta Traders</DSPVCHLEDACCOUNT><DSPVCHTYPE>Sales Return</DSPVCHTYPE>"
           b"<DSPVCHNUMBER>SR-1</DSPVCHNUMBER><DSPVCHGSTIN>24ABCDE1234F1Z5</DSPVCHGSTIN><TAXABLEVALUE>20000</TAXABLEVALUE>"
           b"<CGST>1800</CGST><SGST>1800</SGST></ENVELOPE>")
    sheets = P._xml_sheets(xml)
    assert sheets[0][1][0][:4] == ["Date", "Particulars", "Voucher Type", "Voucher No."] and len(sheets[0][1]) == 3


def test_a_register_printed_to_pdf_is_read():
    pytest.importorskip("reportlab")
    pytest.importorskip("pdfplumber")
    from reportlab.lib.pagesizes import A4
    from reportlab.platypus import SimpleDocTemplate, Table, TableStyle
    buf = io.BytesIO()
    data = [["Invoice No", "Invoice Date", "GSTIN of Recipient", "Customer Name", "Taxable Value", "CGST", "SGST"],
            ["S-1", "2025-05-10", "24ABCDE1234F1Z5", "Mehta Traders", "100000", "9000", "9000"],
            ["S-2", "2025-06-11", "", "Walk-in", "5000", "450", "450"]]
    t = Table(data)
    t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.5, (0, 0, 0))]))
    SimpleDocTemplate(buf, pagesize=A4).build([t])
    docs = docs_of("Sales Register.pdf", buf.getvalue(), "SALES_REGISTER")
    assert docs[0]["doc_type"] == "SALES_REGISTER", docs[0]["warnings"]
    assert [r["inv_no"] for r in docs[0]["records"]] == ["S-1", "S-2"] and docs[0]["records"][0]["txval"] == 100000
