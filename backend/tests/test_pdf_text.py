"""Text layers that cut words apart are read again, and an earlier trademark application fills Trademark Document.
All names, addresses and numbers here are made up."""
from backend import pdf_text, trademark_papers

CUT = ("Applicatiiosnh erebym ade forR egistratiionno ft hea ccompanyingT rade Mark in Class 35 Name oft heA pplicant "
       "TradingA s Address Who claim to be the proprietotrh ereofa nd by whom the said mark has continuousulsye d "
       "Allc ommunicationsr elatintgo thisa pplicatimoany be sentt o the followinagd dressi n India")
WHOLE = ("Application is hereby made for Registration in of the accompanying Trade Mark in Class 35 Name of the "
         "Applicant Trading As Address Who claim to be the proprietor thereof and by whom the said mark has "
         "continuously used All communications relating to this application may be sent to the following address in India")

FORM = """FORM TM-1
THE TRADE MARKS ACT, 1999
  Class                 :   35
  Mark                  ;   K. R. EXAMPLE
  In Respect of         :   RETAIL OF TOYS
  Name of the Applicant :   ASHA RAMAN EXAMPLE (PROPRIETOR)
  Nationality           :   Indian.
  Trading As            :   K. R. EXAMPLE
  Address               :   12, SAMPLE STREET, OPP. TOWER, PUNE-
                            411001, MAHARASHTRA, INDIA
  Who claim to be the proprietor thereof and by whom the said mark has continuously used
  since 06-05-1996.
All communications relating to this application may be sent to the following address in India:-
  Mr. Some Agent
  Address : 1 Agent Lane, Mumbai 400001
Dated this: 30/01/2017.
"""


def test_cut_words_are_noticed_and_whole_ones_are_left_alone():
    assert pdf_text.broken(CUT, WHOLE)
    assert not pdf_text.broken(WHOLE, WHOLE)
    assert not pdf_text.broken(WHOLE, CUT[:80])          # a second reading with less to say never wins
    assert not pdf_text.broken("Too short to judge", WHOLE)


def test_only_the_broken_page_takes_the_second_reading(monkeypatch):
    monkeypatch.setattr(pdf_text, "_poppler", lambda raw, args, password: f"{WHOLE}\f{WHOLE}\f")
    assert pdf_text.repaired(b"x", [CUT, WHOLE + " as it was"]) == [WHOLE, WHOLE + " as it was"]


def test_without_a_second_reading_nothing_changes(monkeypatch):
    monkeypatch.setattr(pdf_text, "_poppler", lambda raw, args, password: "")
    assert pdf_text.repaired(b"x", [CUT]) == [CUT]


def test_an_earlier_trademark_application_is_read():
    one = trademark_papers.read_one("TM - 1.pdf", FORM, b"")
    assert one["kind"] == "tm_form" and one["dated"] == "2017-01-30"
    assert one["values"] == {
        "mark": "K. R. EXAMPLE", "class_no": "35", "used_since": "1996-05-06", "applicant_type": "proprietor",
        "applicant_name": "K. R. EXAMPLE", "signatory_name": "Asha Raman Example",
        "registered_office": "12, SAMPLE STREET, OPP. TOWER, PUNE- 411001, MAHARASHTRA, INDIA"}


def test_a_company_application_with_two_classes():
    text = FORM.replace("Class                 :   35", "Class : 9, 42").replace(
        "ASHA RAMAN EXAMPLE (PROPRIETOR)", "EXAMPLE TOYS PRIVATE LIMITED")
    values = trademark_papers.read_one("tm.pdf", text, b"")["values"]
    assert values["class_no"] == "9, 42" and values["applicant_type"] == "company"
    assert values["applicant_name"] == "EXAMPLE TOYS PRIVATE LIMITED" and "signatory_name" not in values
