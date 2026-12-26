"""Scans with oversized pages, notes-only reports, KYC cards and what corrections teach. All names and numbers made up."""
import types

from backend import roc_reader_kyc as kyc
from backend import roc_reader_learn as learn
from backend import roc_reader_parse as parse
from backend import roc_reader_review as review


def line(text, page=1, conf=95.0, top=0):
    words, x = [], 0
    for w in text.split(" "):
        words.append(parse.Word(w, conf, (x, top, x + len(w) * 10, top + 20)))
        x += len(w) * 10 + 10
    return parse.Line(page, words)


def page(*texts, number=1):
    return parse.Page(number, [line(t, number, top=i * 30) for i, t in enumerate(texts)], scanned=False)


def placed(*words, top=0, conf=95.0):
    """Words at chosen x positions, for blocks that stand side by side."""
    return parse.Line(1, [parse.Word(t, conf, (x, top, x + len(t) * 10, top + 20)) for t, x in words])


def test_a_page_metres_wide_is_drawn_at_paper_size():
    sheet = lambda w, h: types.SimpleNamespace(width=w, height=h)
    assert parse.picture_size(sheet(1700, 2500)) == parse.A4_PIXELS
    assert parse.picture_size(sheet(595, 842)) == 0 and parse.picture_size(sheet(842, 1191)) == 0


def statements():
    return [page("SAMPLE CARE FOUNDATION", "CIN : U00000GJ2022NPL000000", "Balance Sheet As At 31/03/2026", "In Hundreds",
                 "Particulars Note No. as at 31/03/2026 as at 31/03/2025", "Share capital 3 1000.00 1000.00",
                 "Reserves and surplus 4 9000.00 4000.00", "Long-term borrowings 7 7", "Other current liabilities 6 500.00 250.00",
                 "TOTAL 10500.00 5250.00", "Property, Plant and Equipment 7 700.00 700.00", "Other non-current assets 8 300,00 300.00",
                 "Cash and cash equivalents 9 9500.00 4250.00", "Other current assets - 5", "TOTAL 10500.00 5250.00", number=1),
            page("SAMPLE CARE FOUNDATION", "Statement of Profit and Loss for the year ended 31/03/2026", "In Hundreds",
                 "Particulars 31/03/2026 31/03/2025", "Revenue from operations 10 30000.00 18000.00",
                 "Other income 11 10.00 90.00", "Total Income 30010,00 18090.00", "Employee benefits expense 12 2000.00 600.00",
                 "Total expenses 25010.00 16090.00", "Profit before tax 5000.00 2000.00", "Current tax = -",
                 "Profit for the period 5000.00 2000.00", number=2)]


def test_both_years_dashes_and_commas_read_as_points():
    fin = parse.parse_financials(statements())
    rows = {k: (r["current"].value, r["previous"].value if r["previous"] else None) for k, r in fin["rows"].items()}
    assert fin["unit"] == 100 and fin["columns"] == 2
    assert rows["total_income"] == (30010, 18090) and rows["other_non_current_assets"] == (300, 300)
    assert rows["current_tax"] == (0, 0) and rows["other_current_assets"] == (0, 0)
    assert "long_term_borrowings" not in rows or rows["long_term_borrowings"] == (0, 0)       # dashes read as "7"
    assert parse.check_financials(fin) == [] and parse.check_financials(fin, "previous") == []


def test_a_slip_in_last_years_column_is_reported():
    sheets = statements()
    sheets[1].lines[5] = line("Other income 11 10.00 900.00", 2)
    problems = parse.check_financials(parse.parse_financials(sheets), "previous")
    assert [p["key"] for p in problems] == ["total_income"]


def test_notes_that_call_hundreds_rupees_are_pointed_out():
    notes = page("All amounts are reported in absolute figures of Indian", "Rupees", number=3)
    result = review.build_review({"audit": {"raw": b"", "pages": statements() + [notes]}}, {}, [])
    titles = [c["title"] for c in result["checks"]]
    assert result["unit"] == 100 and "The notes and the statements give different units." in titles
    assert result["fields"]["company_name"]["value"] == "SAMPLE CARE FOUNDATION"


def test_a_report_without_the_auditors_opinion_still_gives_names_and_signers():
    lines = [placed(("For", 0), ("ABC", 40), ("&", 80), ("CO", 100), ("For", 900), ("SAMPLE", 940), ("CARE", 1010), top=0),
             placed(("RAVI", 0), ("MEHTA", 50), ("ASHA", 900), ("RAVIKUMAR", 950), ("MEENA", 1500), ("MOHANBHAI", 1560), top=60),
             placed(("SAMPLE", 900), ("SHAH", 1500), top=90),
             placed(("(PROPRIETOR)", 0), ("(DIRECTOR)", 930), ("(DIRECTOR)", 1530), top=120),
             placed(("(DIN", 900), (":", 950), ("00000001)", 970), ("(DIN", 1500), (":", 1550), ("00000002)", 1570), top=150)]
    notes = page("Sample Care Foundation (\u201cthe Company\u201d) was incorporated on 25/01/2022 under Section 8", number=2)
    found = parse.parse_audit_report([parse.Page(1, lines, scanned=False), notes])
    assert {d["din"].value: d["name"] for d in found["directors"]} == {
        "00000001": "ASHA RAVIKUMAR SAMPLE", "00000002": "MEENA MOHANBHAI SHAH"}
    assert found["company_name"].value == "SAMPLE CARE FOUNDATION"
    assert found["date_of_incorporation"].value == "25/01/2022"


def test_a_stamp_misread_does_not_override_the_printed_numbers():
    found = parse.parse_audit_report([
        page("FRN : 0111222W", "M.No.: 111222", "UDIN : 26111222ABCDEF1234"),
        page("FRN : 111222W", "FRN : 0111222W", number=2),
        parse.Page(3, [line("M.No.: 111229", 3, conf=40)], scanned=True)])
    assert found["frn"].value.lstrip("0") == "111222W" and not found["frn"].note
    assert found["membership_no"].value == "111222" and not found["membership_no"].note


def test_a_loan_from_a_director_listed_in_the_note():
    note = page("18. Related Party Disclosures :", "ii) Key Management Personnel :", "e ASHA SAMPLE", "e MEENA SHAH",
                "iii) Relatives of key management personnel", "e NIL", "d. Disclosure of significant transactions with related parties :",
                "Type of Type of Name of the entity Year ended Year ended", "Loan Taken ___=-KMP = _AshaSample 125.50 t Nt",
                "Loan Repaid KMP Meena Shah NIL 20.00")
    rows = parse.parse_related_parties([note])
    assert [(r["party"], r["nature"], r["amount"]) for r in rows] == [("ASHA SAMPLE", "Loan Taken", 125.50)]


def test_the_father_is_read_from_the_strip_and_shortened_names_match():
    director = ["ASHA", "RAVIKUMAR", "SAMPLE"]
    assert kyc.father_from_strip("RAVIKUMAR MOHANLAL SAMPL) 2h", director) == "Ravikumar Mohanlal Sample"
    assert kyc.father_from_strip("RAVIKUMAR MOHANLAL IRSA", director) == ""       # no surname: could be noise
    assert kyc.relative_from_name_line("RAVI MOHANLAL SAMPLE", director) == "Ravi Mohanlal Sample"
    assert kyc.relative_from_name_line("D/O: Ravi Sample, 12, Sample Heights,", ["ASHA", "SAMPLE"]) == ""      # an address
    assert kyc.family_care_of("Address: C/O Ravikumar Sample, 7 Example Road", director) == "Ravikumar Sample"
    assert kyc.family_care_of("Address: C/O Demo Stores, 7 Example Road", director) == ""


def test_an_address_is_taken_from_the_english_column_and_from_a_letter_without_the_word():
    two = [{"text": "xyzq pqr Address: D/O: Ravikumar, 7,", "part": 1, "box": (0, 0, 900, 30),
            "words": [("xyzq", 0, 60, 0), ("pqr", 70, 120, 0), ("Address:", 400, 500, 0), ("D/O:", 510, 560, 0),
                      ("Ravikumar,", 570, 700, 0), ("7,", 710, 750, 0)]},
           {"text": "zzz Sample Road, Surat, Gujarat, 395000", "part": 1, "box": (0, 40, 900, 70),
            "words": [("zzz", 0, 60, 40), ("Sample", 400, 470, 40), ("Road,", 480, 540, 40), ("Surat,", 550, 620, 40),
                      ("Gujarat,", 630, 720, 40), ("395000", 730, 800, 40)]}]
    assert kyc.address_in(two)[:2] == ("7, Sample Road, Surat, Gujarat, 395000", "Ravikumar")
    letter = [{"text": "1 2 S/O Ravikumar"}, {"text": "D-11 sample heights"}, {"text": "Surat Gujarat - 395000 999"}]
    assert kyc.address_in(letter)[:2] == ("D-11 sample heights, Surat Gujarat - 395000", "Ravikumar")


def test_both_sides_of_a_card_are_put_together_and_the_back_of_a_pan_is_left_out(monkeypatch):
    pages = {
        "front.jpg": [[{"text": "Asha Sample"}, {"text": "1234 5678 9012"}]],
        "back.jpg": [[{"text": "Address: C/O Somebody, 7 Example Road, Surat 395000"}, {"text": "1234 5678 9012"}]],
        "pan_back.jpg": [[{"text": "In case this card is lost / found, kindly inform"}]],
    }
    monkeypatch.setattr(kyc, "card_sources", lambda name, raw: pages[name])
    got = kyc.read_cards([(n, b"") for n in pages], ["ASHA RAVIKUMAR SAMPLE"])
    assert got["unmatched"] == [] and got["people"][0]["address"] == "7 Example Road, Surat 395000"
    assert "9012" not in str(got)


def test_a_shareholder_who_is_a_director_gets_the_kyc_address():
    result = {"shareholders": [{"name": "ASHA SAMPLE"}, {"name": "OTHER PERSON"}]}
    review.add_cards(result, {"people": [{"director": "SAMPLE ASHA RAVIKUMAR", "address": "7 Example Road, Anmedabad 380000"}]})
    assert result["shareholders"][0]["address"] == "7 Example Road, Ahmedabad 380000"
    assert not result["shareholders"][1].get("address")


def test_corrections_are_learnt_and_used_on_the_next_papers():
    lines = [{"statement": "pl", "label": "Donation received", "current": 500.0},
             {"statement": "pl", "label": "Other expenses", "current": 200.0}]
    labels = learn.learn_labels(lines, {"revenue": 500.0}, {}, {})
    assert labels == {"donation received": "revenue"}
    fin = parse.parse_financials([page("Statement of Profit and Loss", "Donation received 900.00 400.00",
                                       "Total expenses 100.00 90.00", "Profit before tax 800.00 310.00")], labels)
    assert fin["rows"]["revenue"]["current"].value == 900
    words = learn.learn_words("D-11, sample heights, Zampleville, Surat", "D-11, sample heights, Sampleville, Surat", {})
    assert learn.mend_words("9 Zampleville road", words) == "9 Sampleville road"
    auditors = learn.learn_auditor({"frn": "0111222W", "firm_name": "ABC & CO", "auditor_name": "RAVI MEHTA",
                                    "membership_no": "111222"}, {})
    assert learn.recall_auditor({"frn": "111222W", "auditor_name": "RAVl MEHTA"}, auditors)["auditor_name"] == "RAVI MEHTA"
    other = learn.recall_auditor({"frn": "111222W", "auditor_name": "KIRAN SHAH", "membership_no": "333444",
                                  "firm_name": "ABC & CO"}, auditors)
    assert "auditor_name" not in other and "membership_no" not in other          # another partner signed


def test_what_is_learnt_has_an_upper_size():
    lines = [{"statement": "pl", "label": "Sale of goods", "current": 5.0}]
    full = {f"line {chr(97 + i % 26)} {chr(97 + i // 26)}": "revenue" for i in range(learn.MAX_LABELS)}
    assert len(learn.learn_labels(lines, {"revenue": 5.0}, {}, full)) == learn.MAX_LABELS
