"""Capital issued after formation, the first AGM, first directors and the UDIN. Every name and number here is made up."""
import io
import shutil

import pytest

from backend import roc_compliance as rc
from backend import roc_reader_parse as parse
from backend import roc_reader_review as review
from backend.roc_proofread import proofread


def company(born="2020-04-01", **over):
    data = dict(
        name="Sample Traders Private Limited", cin="U00000GJ2020PTC000000", office="1 Example Road, Surat", email="info@example.com",
        fy_start=2025, place="Surat", report_date="2026-09-01", agm_date="2026-09-30", meeting_dates=["2025-04-15", "2026-01-15"],
        people=[{"name": "Asha Sample", "din": "00000001", "appointed": born}, {"name": "Vijay Sample", "din": "00000002", "appointed": born}],
        members=[{"name": "Asha Sample", "shares": "300000"}, {"name": "Vijay Sample", "shares": "200000"}],
        auditor={"name": "CA Demo Person", "mem_no": "111222"}, figures={"revenue": "1000", "total_expenses": "800"},
        details={"date_of_incorporation": born, "paid_up_capital": "100000"}, documents=["directors_report", "list_shareholders"],
    )
    details = over.pop("details", {})
    data.update(over)
    data["details"] = {**data["details"], **details}
    return rc.ComplianceIn(**data)


def said(body):
    return " | ".join(f["text"] for f in proofread(body, rc._data(body), [dict(p) for p in rc.build_documents(body)]))


def report(body):
    return next(d["html"] for d in rc.build_documents(body) if d["key"] == "directors_report")


# ── the first AGM ──────────────────────────────────────────────────────────

@pytest.mark.parametrize("born, first", [("2025-06-10", True), ("2025-02-10", True), ("2025-01-01", True),
                                         ("2024-12-31", False), ("2020-04-01", False), ("", False)])
def test_the_first_financial_year_counts_from_1_january(born, first):
    assert rc._data(company(born=born))["first_year"] is first


def test_a_first_agm_may_be_held_till_31_december():
    assert not [w for w in rc.warnings(company(born="2025-06-10", agm_date="2026-12-31")) if "AGM" in w]
    assert any("first AGM is after 31 December 2026" in w for w in rc.warnings(company(born="2025-06-10", agm_date="2027-01-01")))
    assert any("after 30 September 2026" in w for w in rc.warnings(company(agm_date="2026-10-01")))


@pytest.mark.parametrize("born, due", [("2025-06-10", "31/12/2026"), ("2020-04-01", "30/09/2026")])
def test_the_annual_return_gives_the_right_agm_due_date(born, due):
    body = company(born=born, agm_date="2026-09-15", documents=["mgt7a_form", "mgt7_form"])
    for doc in rc.build_documents(body):
        assert due in doc["html"], doc["key"]


# ── capital issued after formation ─────────────────────────────────────────

def test_the_report_says_that_the_capital_went_up():
    body = company(statements=[["Share capital", "5000000", "100000"]])
    assert "was increased from Rs. 100000/- to Rs. 5000000/- by the issue of further shares" in report(body)
    assert "there was no change in the share capital" not in report(body)
    words = said(body)
    assert "Shareholders hold" not in words and "Share capital differs" not in words
    assert "there was no change in the share capital" in report(company(statements=[["Share capital", "100000", "100000"]]))


def test_shareholders_are_compared_with_the_year_end_capital():
    body = company(statements=[["Share capital", "7000000", "7000000"]])
    assert "Shareholders hold Rs. 5,000,000, but the paid-up capital is Rs. 7,000,000." in said(body)


def test_a_first_year_report_names_the_first_directors_and_the_year_end_capital():
    body = company(born="2025-06-10", statements=[["Share capital", "5000000", ""]])
    html = report(body)
    assert "are its first directors" in html and "paid-up share capital of the Company as on" in html and "Rs. 5000000/-" in html
    assert "joined during the year" not in said(body)


def test_a_director_who_joined_after_incorporation_is_still_pointed_out():
    people = [{"name": "Asha Sample", "din": "00000001", "appointed": "2025-06-10"},
              {"name": "Vijay Sample", "din": "00000002", "appointed": "2025-11-01"}]
    assert "VIJAY SAMPLE joined during the year" in said(company(born="2025-06-10", people=people))


def page(*texts, scanned=False):
    lines = [parse.Line(1, [parse.Word(w, 95.0, (i * 120, n * 30, i * 120 + 100, n * 30 + 20)) for i, w in enumerate(t.split(" "))])
             for n, t in enumerate(texts)]
    return parse.Page(1, lines, scanned=scanned)


def test_the_balance_sheet_capital_is_taken_over_the_older_master_data():
    sheet = page("Balance Sheet As At 31 March 2026", "Share Capital 5,000,000.00 100,000.00",
                 "Reserves and Surplus 1,000.00 0.00", "Total 5,001,000.00 100,000.00")
    out = review.build_review({"audit": {"raw": b"", "pages": [sheet]}}, {"paid_up_capital": 100000}, [])
    assert float(out["fields"]["paid_up_capital"]["value"]) == 5000000
    assert any(c["title"] == "Paid-up capital went up." and "PAS-3" in c["text"] for c in out["checks"])
    assert "paid_up_capital" not in [d["key"] for d in out["doubts"]]


# ── the UDIN ───────────────────────────────────────────────────────────────

def test_a_udin_that_does_not_carry_the_membership_number_is_still_pointed_out():
    good = company(details={"udin": "26111222ABCDEF1234", "signed_on": "2026-09-01"})
    assert "UDIN" not in said(good)
    assert "it carries 111333, not 111222" in said(company(details={"udin": "26111333ABCDEF1234"}))
    assert "it has 17 characters, not 18" in said(company(details={"udin": "26111222ABCDEF123"}))
    assert "starts with 24" in said(company(details={"udin": "24111222ABCDEF1234", "signed_on": "2026-09-01"}))


@pytest.mark.parametrize("line, udin", [
    ("UDIN: 26111222ABCDEF1234", "26111222ABCDEF1234"),
    ("UDIN No. : 26 111222 ABCDEF 1234 Place: SURAT", "26111222ABCDEF1234"),
    ("UD1N - 2611l222ABCDEF1234", "26111222ABCDEF1234"),            # an l where only a digit can stand
    ("UDIN: 26111222ABCDEF", ""), ("UDIN:", ""), ("Membership No. 111222", ""),
])
def test_the_eighteen_characters_after_the_label(line, udin):
    assert parse._udin_after_label(line) == udin


def scan(udin_line):
    from PIL import Image, ImageDraw, ImageFont
    picture = Image.new("L", (1654, 2339), 255)
    draw, font = ImageDraw.Draw(picture), ImageFont.load_default(size=34)
    for n, text in enumerate(["INDEPENDENT AUDITOR'S REPORT", "To the Members of SAMPLE TRADERS PRIVATE LIMITED",
                              "For SAMPLE & CO", "Chartered Accountants", "Membership No. 111222", udin_line, "Place: SURAT"]):
        draw.text((160, 200 + n * 90), text, font=font, fill=15)
    out = io.BytesIO()
    picture.save(out, "PDF", resolution=200)
    return out.getvalue()


ocr = pytest.mark.skipif(not (shutil.which("tesseract") and shutil.which("pdftoppm")), reason="tesseract or poppler is not installed")


@ocr
def test_a_scanned_udin_is_read_again_and_shown_once_to_the_person():
    raw = scan("UDIN: 26111222ABCDEF4747")
    pages = parse.read_pdf(raw)
    closer = parse.read_udin_closely(raw, pages, parse.parse_audit_report(pages).get("udin"))
    assert closer.value == "26111222ABCDEF4747"
    out = review.build_review({"audit": {"raw": raw, "pages": pages}}, {}, [])
    asked = [d for d in out["doubts"] if d["key"] == "udin"]
    assert len(asked) == 1 and asked[0]["crop"] and asked[0]["options"][0]["value"] == "26111222ABCDEF4747"
    assert out["fields"]["udin"]["sure"] is False


@ocr
def test_a_udin_that_cannot_be_read_is_asked_for():
    raw = scan("UDIN:  ~ ~ ~")
    out = review.build_review({"audit": {"raw": raw, "pages": parse.read_pdf(raw)}}, {}, [])
    asked = [d for d in out["doubts"] if d["key"] == "udin"]
    assert len(asked) == 1 and "could not be read" in asked[0]["reason"] and asked[0]["options"] == []


def test_a_typed_report_gives_its_udin_without_a_question():
    typed = page("INDEPENDENT AUDITOR'S REPORT", "Membership No. 111222", "UDIN: 26111222ABCDEF4747")
    out = review.build_review({"audit": {"raw": b"", "pages": [typed]}}, {}, [])
    assert out["fields"]["udin"]["value"] == "26111222ABCDEF4747" and "udin" not in [d["key"] for d in out["doubts"]]
