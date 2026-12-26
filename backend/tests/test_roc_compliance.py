"""ROC Sphere annual compliance papers. Every name and number here is made up."""
from backend import roc_compliance as rc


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
        documents=[k for k, _, _ in rc.PVT_DOCS],
    )
    data.update(over)
    return rc.ComplianceIn(**data)


def _pages(body):
    return {d["key"]: d["html"] for d in rc.build_documents(body)}


def test_all_papers_with_one_attendance_sheet_per_meeting():
    pages = _pages(_body())
    assert len(pages) == 19 and {"aoc2", "mbp1_1", "mbp1_2", "interest_list_1", "bm_attendance_1", "bm_attendance_2", "adt1_sheet", "aoc4_sheet", "return_sheet"} <= set(pages)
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
    assert len(pages) == 4 and "DESIGNATED PARTNER" in pages["llp_solvency"] and "LLPIN" in pages["llp_partners"]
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
                people=[{**p, "contribution": "100"} for p in people])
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
