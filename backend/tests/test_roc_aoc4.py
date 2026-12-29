"""The AOC-4 drafts and what they read from the auditor's report. Every name and number here is made up."""
from backend import roc_aoc4_forms as forms
from backend import roc_aoc4_parse as aoc4
from backend import roc_compliance as rc
from backend import roc_reader_parse as parse
from backend.roc_reader_review import account_inputs
from backend.tests.test_roc_compliance import _body, _pages


def line(text, number=1, top=0, conf=100.0):
    x, words = 0, []
    for w in text.split(" "):
        words.append(parse.Word(w, conf, (x, top, x + len(w) * 10, top + 20)))
        x += len(w) * 10 + 10
    return parse.Line(number, words)


def page(*texts, number=1, scanned=False):
    return parse.Page(number, [line(t, number, top=i * 30) for i, t in enumerate(texts)], scanned=scanned)


REPORT = [
    "INDEPENDENT AUDITOR’S REPORT", "To the Members of SAMPLE TRADERS PRIVATE LIMITED", "1. Opinion",
    "We have audited the financial statements of the Company as at 31% March, 2026.", "Basis for Opinion",
    "We conducted our audit in accordance with the Standards on Auditing.",
    "Responsibilities of Management and Those Charged with Governance for the", "Financial Statements",
    "The Board of Directors is responsible for these statements.",
    "a Auditor’s Responsibilities for the Audit of the Financial Statements", "Our objectives are to obtain reasonable assurance.",
    "Report on Other Legal and Regulatory Requirements", "1. As required by section 143(3) we report that:",
    "h. With respect to the other matters to be included in the Auditor’s Report in accordance with Rule 11,",
    "i. The Company has no pending litigations.", "ii. No long term contracts had losses.", "For DEMO & CO", "Chartered Accountants",
]
CARO = [
    "ANNEXURE A TO THE AUDITOR’S REPORT", "Statement on the Companies (Auditor’s Report) Order, 2020",
    "(i) The Company has maintained records of its property.", "(a) They were verified.",
    "(ii) The Company has no inventory.", "(vii) Statutory dues were paid regularly.", "For DEMO & CO",
]


def test_the_report_is_read_section_by_section():
    out = aoc4.report_sections([page(*REPORT), page(*CARO, number=2)])
    text = out["text"]
    assert text["opinion"] == "We have audited the financial statements of the Company as at 31st March, 2026."
    assert out["unsure"]["opinion"] == ["31st"]                       # "31%" was mended, so it is shown in red
    assert text["management"] == "The Board of Directors is responsible for these statements."
    assert text["auditor_resp"].startswith("Our objectives")
    assert text["rule11"].startswith("With respect to the other matters") and "no pending litigations" in text["rule11"]
    assert "\nii. No long term" in text["rule11"]                        # numbered points stay on their own lines
    assert "DEMO" not in text["legal"]                                 # the signature ends the report
    assert text["caro_i"].splitlines() == ["The Company has maintained records of its property.", "(a) They were verified."]
    assert text["caro_ii"] == "The Company has no inventory." and text["caro_vii"].startswith("Statutory dues")


def test_faint_words_of_a_scan_are_listed():
    scan = parse.Page(1, [line("INDEPENDENT AUDITOR’S REPORT"), line("Opinion", top=30),
                          line("The statements give a true view.", top=60, conf=70)], scanned=True)
    out = aoc4.report_sections([scan])
    assert out["scanned"] and "statements" in out["unsure"]["opinion"]


def test_lines_only_aoc4_asks_for_become_whole_rupees():
    found = aoc4.account_lines([page("Employee benefit expense 12 3.50 2.00", "Finance costs 13 1.00 -",
                                     "Audit fees 0.25 0.25", "(a) Basic (7.63) 2.50")], 2, True)
    out = account_inputs({"accounts": found, "unit": 100000})
    assert out["employee"] == ["350000", "200000"] and out["audit_fee"] == ["25000", "25000"]
    assert out["eps_basic"] == ["-7.63", "2.50"]                        # a share is never in lakhs


def _forms(**over):
    data = dict(
        report={"opinion": "Sample opinion of 31st March.", "legal": "As required we report.", "caro_applies": "no"},
        report_unsure={"opinion": ["31st"]},
        statements=[["Share capital", "75000", "75000"], ["Reserves", "25000", "30000"], ["Cash", "100000", "105000"]],
        details={"firm_name": "DEMO & CO", "frn": "000000W", "signed_on": "2026-09-01"},
        related=[{"party": "Sample Related Limited", "nature": "Services", "amount": "500", "cin": "U00000GJ2010PTC000001"}],
        documents=list(forms.FORMS))
    data.update(over)
    return _pages(_body(**data))


def red(value):
    return f'<span style="background-color:#ffff00">{value}</span>'


def test_the_four_drafts_are_made_and_marked():
    pages = _forms()
    assert list(pages) == ["aoc4_form", "aoc2_form", "audit_extract", "board_extract"]
    assert all("SAMPLE TRADERS PRIVATE LIMITED" in html for html in pages.values())
    # every draft says it is one, on each sheet
    built = {d["key"]: d for d in rc.build_documents(_body(documents=list(forms.FORMS)))}
    for key in forms.FORMS:
        options = built[key]["options"]
        assert "DRAFT (not filed)" in options["stamp"] and "SAMPLE TRADERS PRIVATE LIMITED" in options["stamp"]
        assert options["paper"] == "Letter" and options["frame"] is True
    assert red("000000W") in pages["aoc4_form"]                        # firm number: confirm before filing
    assert red("500") in pages["aoc4_form"]                            # AS-18 value is added up, so red
    assert red("31st") in pages["audit_extract"] and "Sample opinion" in pages["audit_extract"]
    assert "SAMPLE RELATED LIMITED" in pages["aoc2_form"] and "U00000GJ2010PTC000001" in pages["aoc2_form"]
    assert "During the year under review, the revenue from operations" in pages["board_extract"]


def test_an_ind_as_company_shows_no_as18_value():
    pages = _forms(report={"opinion": "Prepared under the Indian Accounting Standards."})
    assert red("500") not in pages["aoc4_form"]


def test_typed_boxes_are_black_and_empty_ones_blank():
    html = _forms(aoc={"adt1_srn": "A00000000", "product_code": "0000"})["aoc4_form"]
    assert "A00000000" in html and red("A00000000") not in html and "__________" in html


def test_caro_never_applies_to_a_section_8_company():
    pages = _forms(report={"opinion": "Sample opinion.", "scanned": "yes"},
                   details={"company_type": "section_8", "firm_name": "DEMO & CO"}, documents=["audit_extract"])
    after = pages["audit_extract"].split("is applicable on company")[1]
    assert "◉ No" in after[:600] and "○ Yes" in after[:600] and red("◉ No") not in after[:600]


def test_without_an_audit_report_the_extract_says_so():
    assert "has not been read" in _forms(report={}, report_unsure={})["audit_extract"]


def test_capital_is_read_from_the_mca_export_labels():
    from backend.roc_sphere import extract_mca_master_data
    out = extract_mca_master_data("master.csv", b"CIN,U51909GJ2021PTC000001\nAuthorised Capital(Rs),1500000\nPaid up Capital(Rs.),1000000\n")
    assert out["authorized_capital"] == 1500000 and out["paid_up_capital"] == 1000000


def test_drafts_download_as_word_and_pdf():
    body = _body(documents=list(forms.FORMS))
    flow = rc.parse_pages([d["html"] for d in rc.build_documents(body)])
    assert rc.make_pdf(flow, rc.PageOptions.read({}), "x").startswith(b"%PDF")
    assert rc.make_docx(flow, rc.PageOptions.read({})).startswith(b"PK")
