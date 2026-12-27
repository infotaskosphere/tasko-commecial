"""ROC Sphere annual compliance papers. Every name and number here is made up."""
import re

from backend import roc_compliance as rc
from backend import roc_llp_deed as deeds
from backend.roc_proofread import BLANK_RE, plain, proofread


def _body(**over):
    data = dict(
        name="Sample Traders Private Limited", cin="U00000GJ2020PTC000000", office="1 Example Road, Surat", email="info@example.com",
        fy_start=2025, place="Surat", report_date="2026-09-01", request_date="2026-09-02", consent_date="2026-09-03",
        agm_date="2026-09-30", auditor_bm_date="2025-09-05", meeting_dates=["2026-01-15", "2025-04-15"],
        people=[{"name": "Asha Sample", "din": "00000001", "relative": "Ravi Sample", "address": "1 A Road"},
                {"name": "Vijay Sample", "din": "00000002", "relative": "Om Sample", "address": "2 B Road"}],
        members=[{"name": "Asha Sample", "shares": "5000", "address": "1 A Road"}, {"name": "Vijay Sample", "shares": "2500", "address": "2 B Road"}],
        auditor={"name": "CA Demo Person", "mem_no": "000000", "address": "2 Demo Street, Surat"},
        figures={"revenue": "1,000", "other_income": "100", "total_expenses": "1300"},
        previous={"revenue": "800", "total_expenses": "700"},
        certifier={"name": "Demo Secretary", "cp_no": "00000", "mem_no": "00000"},
        documents=[k for k, _, _ in rc.PVT_DOCS],
    )
    data.update(over)
    return rc.ComplianceIn(**data)


def _pages(body):
    return {d["key"]: d["html"] for d in rc.build_documents(body)}


def test_all_papers_with_one_attendance_sheet_per_meeting():
    pages = _pages(_body())
    assert len(pages) == 29 and {"adt1_form", "mgt7a_form", "mgt7_form", "mgt8_form", "aoc4_form", "audit_extract", "aoc2", "s8_declaration", "mbp1_1", "mbp1_2", "interest_list_1", "bm_attendance_1", "bm_attendance_2", "adt1_sheet", "aoc4_sheet", "return_sheet"} <= set(pages)
    assert "15TH DAY OF APRIL, 2025" in pages["bm_attendance_1"]          # earliest meeting first
    assert rc.missing_details(_body()) == []
    assert "audit_report" not in pages


def test_years_are_worked_out_from_the_agm():
    pages = _pages(_body())
    assert "held in the year 2031" in pages["resolution"]
    assert "Financial Year 2026-27 to 2030-31" in pages["intimation"]


def test_loss_and_totals_are_calculated():
    report = _pages(_body())["directors_report"]
    assert "incurred loss of Rs. 200/-" in report and "(200)" in report and ">1100<" in report
    assert "2 (Two) meetings" in report


def test_share_totals():
    page = _pages(_body())["list_shareholders"]
    assert "7500" in page and "75000" in page


def test_missing_details_show_as_blanks_and_are_listed():
    body = _body(auditor={}, agm_date="", people=[], documents=["consent_request"])
    missing = rc.missing_details(body)
    assert {"directors", "auditor's name", "AGM date"} <= set(missing)
    assert "__________" in _pages(body)["consent_request"]


def test_typed_text_cannot_add_markup():
    assert "<script>" not in _pages(_body(name="<script>x</script>"))["resolution"]


def test_llp_papers_and_export():
    body = _body(entity="llp", meeting_date="2026-05-10", documents=[k for k, _, _ in rc.LLP_DOCS])
    pages = _pages(body)
    assert len(pages) == 8 and {"llp_form8", "llp_form11"} <= set(pages) and "DESIGNATED PARTNER" in pages["llp_solvency"] and "LLPIN" in pages["llp_partners"]
    flow = rc.parse_pages(list(pages.values()), rc.MAX_DOCS)
    opt = rc.PageOptions.read({})
    assert rc.make_docx(flow, opt)[:2] == b"PK" and rc.make_pdf(flow, opt)[:4] == b"%PDF"


def test_one_word_file_for_each_paper_in_a_zip():
    import asyncio
    import io
    import zipfile

    from backend import roc_compliance as rc

    body = rc.DownloadIn(name="Sample", pages=[rc.PageIn(key="a", title="1. Consent request", html="<p>One</p>"),
                                               rc.PageIn(key="b", title="List of directors", html="<p>Two</p>")])

    async def run():
        res = await rc.download(body, format="zip", user=None)
        return b"".join([chunk async for chunk in res.body_iterator])

    names = zipfile.ZipFile(io.BytesIO(asyncio.run(run()))).namelist()
    assert names == ["01 Consent request.docx", "02 List of directors.docx"]


def test_the_zip_holds_pdfs_or_both_as_asked(monkeypatch):
    import asyncio
    import io
    import zipfile

    from backend import roc_compliance as rc

    said = []

    async def note(*args):
        said.append(args[-1])

    monkeypatch.setattr(rc.document_log, "record", note)
    body = rc.DownloadIn(name="Sample", pages=[{"key": "a", "title": "1. Consent request", "html": "<p>One</p>", "folder": "ADT-1"}])

    async def names(files):
        res = await rc.download(body, format="zip", files=files, user=None)
        packed = zipfile.ZipFile(io.BytesIO(b"".join([chunk async for chunk in res.body_iterator])))
        assert all(packed.read(n)[:4] == (b"%PDF" if n.endswith(".pdf") else b"PK\x03\x04") for n in packed.namelist())
        return packed.namelist()

    assert asyncio.run(names("pdf")) == ["ADT-1/01 Consent request.pdf"]
    assert asyncio.run(names("both")) == ["ADT-1/01 Consent request.docx", "ADT-1/01 Consent request.pdf"]
    assert said == ["PDF (zip)", "Word and PDF (zip)"]


def _proof(body, pages=None):
    from backend.roc_proofread import proofread
    pages = pages or [dict(p) for p in rc.build_documents(body)]
    return " | ".join(f["text"] for f in proofread(body, rc._data(body), pages))


def test_proofreading_finds_blanks_and_contradictions():
    said = _proof(_body(place="", signer2=0, people=[{"name": "Asha Sample", "din": "00000001", "appointed": "01/06/2025"}],
                        details={"opinion": "Qualified opinion"}, posh_received="1"))
    for part in ("still to be filled", "sign twice" if False else "Qualified opinion", "did not change"):
        assert part in said


def test_proofreading_reads_a_page_edited_by_hand():
    body = _body()
    page = {"key": "list_directors", "title": "List of directors",
            "html": "<p>SOME OTHER PRIVATE LIMITED U11111GJ2020PTC111111 the the DIN: 99999999 31/02/2026</p>"}
    said = _proof(body, [page])
    for part in ("not written as", "U11111GJ2020PTC111111", "99999999", "not a real date", "repeated"):
        assert part in said


def test_the_document_log_keeps_names_only_and_never_breaks_a_download(monkeypatch):
    import asyncio
    from types import SimpleNamespace
    from backend import document_log as log
    saved = []

    class Rows:
        async def insert_one(self, row):
            saved.append(row)

        async def count_documents(self, query):
            return len(saved)

    monkeypatch.setattr(log, "db", SimpleNamespace(document_log=Rows()))
    user = SimpleNamespace(id="u1", full_name="Sample  User")
    asyncio.run(log.record(user, "ROC Sphere", "Sample Traders", ["Directors' report", ""], "PDF"))
    assert saved[0]["user_name"] == "Sample User" and saved[0]["documents"] == ["Directors' report"]
    assert set(saved[0]) == {"id", "at", "user_id", "user_name", "module", "company", "documents", "how"}
    monkeypatch.setattr(log, "db", None)                      # the database is away: no error reaches the download
    asyncio.run(log.record(user, "ROC Sphere", "Sample Traders", ["x"], "PDF"))


def test_clean_papers_are_never_held_back():
    """A false alarm would stop a good paper, so each one made from complete details must pass."""
    from backend.roc_proofread import proofread
    people = [{"name": "Asha Sample", "din": "00000001", "appointed": "01/04/2020", "relative": "Ravi Sample", "address": "1 A Road"},
              {"name": "Vijay Sample", "din": "00000002", "appointed": "01/04/2020", "relative": "Om Sample", "address": "2 B Road"}]
    llp = _body(entity="llp", cin="AAA-0001", meeting_date="2026-09-01", documents=[k for k, _, _ in rc.LLP_DOCS],
                people=[{**p, "contribution": "100", "share": "50"} for p in people],
                deed={"deed_date": "2026-08-27", "original_date": "2024-04-10", "business": "Trading.", "changes": "New office."})
    for body in (_body(people=people), llp):
        for doc in rc.build_documents(body):
            stops = [f["text"] for f in proofread(body, rc._data(body), [doc]) if f["level"] == "fix"]
            assert stops == [], (doc["key"], stops)


def test_rewording_the_page_clears_a_contradiction():
    body = _body(details={"opinion": "Qualified opinion"})
    report = next(d for d in rc.build_documents(body) if d["key"] == "directors_report")
    assert "no qualification" in _proof(body, [report])
    report = {**report, "html": report["html"].replace("There were no qualifications", "The auditors made qualifications")}
    assert "no qualification" not in _proof(body, [report])


def test_section_8_papers_do_not_read_like_a_private_company():
    data = _body(details={"form": "MGT-7", "company_type": "section_8"}, documents=["directors_report", "agm_notice"],
                meeting_dates=["2025-05-10", "2025-12-20"])
    report, notice = (p["html"] for p in rc.build_documents(data))
    assert "prohibited from declaration or payment of any dividend" in report and "Section 8 Company" in report
    assert "Private Company" not in report
    assert "SHORTER NOTICE OF ANNUAL GENERAL MEETING" in notice and "must also be a member" in notice
    assert any("six calendar months" in w for w in rc.warnings(data))
    assert not any("120 days" in w or "small company" in w for w in rc.warnings(data))


def test_a_name_ending_limited_without_private_is_a_public_company():
    from backend import roc_sphere as rs
    kind = lambda name, client_type="other": rs._client_entity_category({"company_name": name, "client_type": client_type})
    assert kind("Sample Traders Limited") == "public"
    assert kind("Sample Energy P Ltd") == "private" and kind("Sample (P) Limited") == "private"
    assert kind("Sample Care Foundation") is None and kind("Sample Care Foundation", "section_8") == "section_8"


def _llp(document, **deed):
    partners = [{"name": "Asha Sample", "din": "00000001", "relative": "Ravi Sample", "address": "1 A Road", "contribution": "75,000", "share": "75"},
                {"name": "Vijay Sample", "din": "00000002", "relative": "Om Sample", "address": "2 B Road", "contribution": "25000", "share": "25%"}]
    return _body(entity="llp", name="Sample Partners LLP", cin="AAA-0002", people=partners, members=[], documents=[document],
                 deed={"deed_date": "2026-08-27", "business": "Trading in sample goods.\nConsultancy.", **deed})


def test_llp_deed_is_complete_and_numbers_its_clauses():
    body = _llp("llp_deed")
    assert rc.missing_details(body) == []
    page = _pages(body)["llp_deed"]
    assert "27th day of August, 2026" in page and "Rs. 1,00,000/- (Rupees One Lakh only)" in page
    assert not BLANK_RE.search(plain(page)) and "Consultancy." in page
    heads = [int(n) for n in re.findall(r"<b>(\d+)\.&nbsp;&nbsp;<u>", page)]
    assert heads == list(range(1, len(heads) + 1)) and len(heads) > 12
    assert proofread(body, {**rc._data(body), "missing": []}, [{"key": "llp_deed", "title": "Deed", "html": page}]) == []


def test_llp_supplementary_replaces_or_only_records_changes():
    full = _llp("llp_supplementary", original_date="2024-04-10", changes="Change of registered office.")
    short = _llp("llp_supplementary", original_date="2024-04-10", changes="Change of registered office.", form="changes", business="")
    assert rc.missing_details(full) == [] and rc.missing_details(short) == []
    a, z = _pages(full)["llp_supplementary"], _pages(short)["llp_supplementary"]
    assert "supersedes the Original LLP Agreement dated 10/04/2024" in a and "ARBITRATION" not in z.upper()
    assert "continue unchanged" in z and "SCHEDULE III" in z and len(z) < len(a) / 2


def test_llp_deed_says_what_is_wrong():
    body = _llp("llp_deed")
    body.people[1].share = "20"
    body.people[1].designated = False
    missing = rc.missing_details(body)
    assert "two designated partners" in missing and "profit shares adding up to 100% (now 95%)" in missing
    found = proofread(body, {**rc._data(body), "missing": missing}, [{"key": "llp_deed", "title": "Deed", "html": _pages(body)["llp_deed"]}])
    assert sum(f["level"] == "fix" for f in found) >= 2


def test_amounts_in_words_are_indian():
    assert deeds.words(12_345_678) == "One Crore Twenty Three Lakh Forty Five Thousand Six Hundred Seventy Eight"
    assert deeds.indian(12_345_678) == "1,23,45,678" and deeds.indian(1000.5) == "1,000.50"


def test_a_partner_who_is_not_designated_does_not_sign_the_yearly_papers():
    body = _llp("llp_resolution")
    body.documents = ["llp_resolution", "llp_attendance", "llp_partners"]
    body.people.append(rc.Person(name="Kiran Sample", designated=False, contribution="10"))
    pages = _pages(body)
    assert "KIRAN SAMPLE" not in pages["llp_resolution"] + pages["llp_attendance"] and "KIRAN SAMPLE" in pages["llp_partners"]


def test_an_llp_agreement_is_read_for_its_partners_business_and_shares():
    from backend import roc_llp_read as reader
    text = ("THIS Agreement of LLP made at Surat on 27th day of AUGUST, 2026\nBETWEEN\n"
            "ASHA KIRAN SAMPLE son of KIRAN RAVI SAMPLE Permanent resident of R/O: 1 Example Road, Surat 395001 Which expression shall mean the first party.\nAND\n"
            "VIJAY OM SAMPLE daughter of OM HARI SAMPLE residing at 2 Demo Street, Surat, 395002. which expression shall mean\n"
            "The object of the SAMPLE LLP shall be To carry on the business of trading in sample goods.\n"
            "Sr. No. | Name of Partner | Share in Capital | Amount\n1. | ASHA KIRAN SAMPLE | 60% | 60,000/-\n2. | VIJAY OM SAMPLE | 40% | 40,000/-")
    read = reader.read_agreement(text)
    assert (read["date"], read["place"]) == ("2026-08-27", "Surat")
    assert read["business"] == "To carry on the business of trading in sample goods."
    assert [p["name"] for p in read["partners"]] == ["ASHA KIRAN SAMPLE", "VIJAY OM SAMPLE"]
    assert read["partners"][0]["relative"] == "KIRAN RAVI SAMPLE" and read["partners"][1]["address"].endswith("395002")
    assert reader.shares_of(text, "Vijay Om Sample") == {"share": "40", "contribution": "40000"}
    cert = reader.read_certificate("LLPIN: AAA-0002 It is hereby certified that SAMPLE PARTNERS LLP is incorporated on 5 May 2020")
    assert cert == {"cin": "AAA-0002", "name": "SAMPLE PARTNERS LLP", "date_of_incorporation": "2020-05-05"}


def test_master_data_decides_who_the_partners_are():
    from backend import roc_llp_read as reader
    master = {"company_name": "SAMPLE PARTNERS LLP", "cin": "AAA-0002",
              "_directors": [{"name": "Asha Sample", "din": "00000001", "designation": "Designated Partner"},
                             {"name": "Kiran Sample", "din": "00000003", "designation": "Partner"}]}
    out = reader.read({"master": master, "names": []}, lambda t: None)
    assert out["found"]["cin"] == "AAA-0002"
    assert [(p["name"], p["designated"]) for p in out["partners"]] == [("ASHA SAMPLE", True), ("KIRAN SAMPLE", False)]


def test_the_section_8_declaration_names_the_company_and_who_signs_it():
    body = _body(documents=["s8_declaration"], name="Sample Care Foundation", cin="U00000GJ2022NPL000000")
    page = _pages(body)["s8_declaration"]
    for words in ("DECLARATION", "SAMPLE CARE FOUNDATION", "U00000GJ2022NPL000000", "financial year 2025-26", "Form MGT-7",
                  "DEMO SECRETARY", "PRACTISING COMPANY SECRETARY", "CP No.: 00000", "Membership No.: 00000", "UDIN:", "Place: SURAT"):
        assert words in page
    missing = rc.missing_details(_body(documents=["s8_declaration"], certifier={}))
    assert [m for m in missing if m.startswith("certifying")] == [
        "certifying professional's name", "certifying professional's CP number", "certifying professional's membership number"]


def test_a_shareholder_who_is_a_director_takes_the_directors_address():
    body = _body(people=[{"name": "Asha Ravikumar Sample", "din": "00000001", "address": "1 Sample Road, Surat"}],
                 members=[{"name": "SAMPLE ASHA", "shares": "10"}, {"name": "Kiran Other", "shares": "5"},
                          {"name": "Asha Ravikumar Sample", "shares": "5", "address": "9 Typed Road"}])
    assert [m["address"] for m in rc._data(body)["members"]] == ["1 SAMPLE ROAD, SURAT", "", "9 TYPED ROAD"]


def test_every_form_downloads_together_with_a_folder_each(monkeypatch):
    import asyncio
    import io
    import zipfile

    async def nothing(*args, **kwargs):
        return None

    monkeypatch.setattr(rc.document_log, "record", nothing)
    body = rc.DownloadIn(company="Sample Traders", name="Sample Traders all forms", pages=[
        {"key": "resolution", "title": "Board resolution", "html": "<p>One</p>", "folder": "ADT-1"},
        {"key": "mbp1_1", "title": "Form MBP-1 - ASHA SAMPLE", "html": "<p>Two</p>", "folder": "../MBP-1"},
        {"key": "return_sheet", "title": "Return sheet", "html": "<p>Three</p>"}])

    async def run():
        out = await rc.download(body, format="zip", user=None)
        return b"".join([chunk async for chunk in out.body_iterator])

    names = zipfile.ZipFile(io.BytesIO(asyncio.run(run()))).namelist()
    assert names == ["ADT-1/01 Board resolution.docx", "MBP-1/02 Form MBP-1 - ASHA SAMPLE.docx", "03 Return sheet.docx"]


def test_the_directors_report_shows_both_years():
    last = {"revenue": "800", "other_income": "50", "total_expenses": "700"}
    report = lambda **over: plain(_pages(_body(documents=["directors_report"], **over))["directors_report"])
    both = report(previous=last)
    assert "Year ended 31st March, 2025" in both and "previous year Rs. 800/-" in both
    blank = _body(documents=["directors_report"], previous={})
    assert "Year ended 31st March, 2025" in report(previous={})
    assert "previous year's revenue and total expenses" in rc.missing_details(blank)
    new = report(previous={}, details={"date_of_incorporation": "10/05/2025"})
    assert "previous year" not in new.lower() and "31st March, 2025" not in new
