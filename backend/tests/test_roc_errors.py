from fastapi import APIRouter, FastAPI
from fastapi.testclient import TestClient

from backend.roc_errors import ExplainedRoute


def test_a_crash_while_preparing_papers_says_why():
    router = APIRouter(route_class=ExplainedRoute)

    @router.get("/data")
    async def data():
        float("Rupees in lakhs")

    @router.get("/server")
    async def server():
        raise RuntimeError("host secret-host refused")

    app = FastAPI()
    app.include_router(router)
    client = TestClient(app)
    said = client.get("/data")
    assert said.status_code == 500 and "Rupees in lakhs" in said.json()["detail"]
    said = client.get("/server").json()["detail"]
    assert "RuntimeError" in said and "secret-host" not in said


def test_aoc2_and_a_profit_that_disagrees_with_the_accounts():
    from backend import roc_compliance as rc
    from backend.roc_proofread import proofread

    body = rc.ComplianceIn(
        name="Sample Private Limited", documents=["directors_report", "aoc2"], fy_start=2025,
        people=[rc.Person(name="Asha Sample", din="00000001")],
        figures=rc.Figures(revenue="100000", total_expenses="90000"),
        statements=[["Profit after tax", "-5000", "0"]],
        related=[rc.Related(party="Asha Sample", relation="Director", nature="Rent paid", amount="960000")])
    pages = {p["key"]: p["html"] for p in rc.build_documents(body)}
    assert "FORM NO. AOC-2" in pages["aoc2"] and "960000/-" in pages["aoc2"] and "ASHA SAMPLE" in pages["aoc2"]
    assert "given in Form AOC-2" in pages["directors_report"]
    assert "date the Board approved the related party transactions" in rc.missing_details(body)
    said = proofread(body, {**rc._data(body), "missing": []},
                     [{"key": "directors_report", "title": "Directors' report", "html": pages["directors_report"]}])
    assert any("audited accounts show a loss" in f["text"] and f["level"] == "fix" for f in said)


def test_the_directors_report_shows_both_years():
    from backend import roc_compliance as rc
    from backend import roc_reader_review as review_of

    review = {"unit": 100000, "figures": [{"key": "revenue", "current": 2.5, "previous": 2.0},
                                          {"key": "total_expenses", "current": 1.5, "previous": 1.25}]}
    assert review_of.previous_inputs(review) == {"revenue": "200000", "total_expenses": "125000"}
    body = rc.ComplianceIn(name="Sample Private Limited", documents=["directors_report"], fy_start=2025,
                           figures=rc.Figures(revenue="250000", total_expenses="150000"),
                           previous=rc.Figures(**review_of.previous_inputs(review)))
    page = rc.build_documents(body)[0]["html"]
    assert "Year ended 31st March, 2025" in page and "200000" in page and "75000" in page


def test_the_parent_name_and_home_address_come_from_the_kyc_cards():
    from backend import roc_reader_kyc as kyc

    director = ["ASHA", "RAVI", "SAMPLE"]
    assert kyc.relative_from_name_line("~ RAVl DINESHBHAI SAMPLE 3", director) == ""
    assert kyc.relative_from_name_line("RAVI DINESHBHAI SAMPLE", director) == "Ravi Dineshbhai Sample"
    assert kyc.relative_from_name_line("RVI DINESHBHAI SAMPLE", director) == "Ravi Dineshbhai Sample"
    assert kyc.relative_from_name_line("SAMPLE ASHA R", director) == ""
    lines = [{"text": t} for t in ("Unique Identification Authority", "Address:", "S/O: Ravi Sample, 12, Sample Park,",
                                   "Adajan, Surat,", "Gujarat - 395009", "1234 5678 9012")]
    address, relative, _ = kyc.address_in(lines)
    assert (relative, address) == ("Ravi Sample", "12, Sample Park, Adajan, Surat, Gujarat - 395009")
    assert kyc.address_in([{"text": "Address: 1 Road 1234 5678 9012 Surat 395009"}])[0] == "1 Road Surat 395009"
    assert kyc.match(["ASHA RAVI SAMPLE", "MEENA SAMPLE"], [[{"text": "Asha Ravi Sample"}]]) == "ASHA RAVI SAMPLE"
