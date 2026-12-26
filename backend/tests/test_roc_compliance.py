"""ROC Sphere annual compliance papers. Every name and number here is made up."""
from backend import roc_compliance as rc


def _body(**over):
    data = dict(
        name="Sample Traders Private Limited", cin="U00000GJ2020PTC000000", office="1 Example Road, Surat", email="info@example.com",
        fy_start=2025, place="Surat", report_date="2026-09-01", request_date="2026-09-02", consent_date="2026-09-03",
        agm_date="2026-09-30", auditor_bm_date="2025-09-05", meeting_dates=["2026-01-15", "2025-04-15"],
        people=[{"name": "Asha Sample", "din": "00000001"}, {"name": "Vijay Sample", "din": "00000002"}],
        members=[{"name": "Asha Sample", "shares": "5000"}, {"name": "Vijay Sample", "shares": "2500"}],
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
    assert len(pages) == 14 and {"bm_attendance_1", "bm_attendance_2", "adt1_sheet", "aoc4_sheet", "return_sheet"} <= set(pages)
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
