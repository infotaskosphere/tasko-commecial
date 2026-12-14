import asyncio
import pytest
from fastapi import HTTPException
from mongomock_motor import AsyncMongoMockClient

import backend.roc_mca as m

SAMPLE = {"cin": "U74999HR2015FTC056386", "company": "CARS24 SERVICES PRIVATE LIMITED", "masterData": {
    "companyData": {"company": "CARS24 SERVICES PRIVATE LIMITED", "llpStatus": "Active", "dateOfIncorporation": "12/08/2015",
                    "classOfCompany": "Private", "authorisedCapital": "200000000", "paidUpCapital": "185267200",
                    "whetherListedOrNot": "Unlisted", "rocName": "ROC Delhi", "dateOfLastAGM": "09/30/2024",
                    "MCAMDSCompanyAddress": [{"addressType": "Registered", "streetAddress": "Plot 1", "city": "Gurugram", "state": "Haryana", "postalCode": "122001"}]},
    "directorData": [
        {"DIN": "08225313", "FirstName": "GAJENDRA", "LastName": "KUMAR JANGID", "dateOfAppointment": "09/12/2022",
         "MCAUserRole": [{"cin": "U74999HR2015FTC056386", "designation": "Director", "currentDesignationDate": "09/12/2022", "cessationDate": None}]},
        {"DIN": "01111111", "FirstName": "OLD", "LastName": "DIRECTOR",
         "MCAUserRole": [{"cin": "U74999HR2015FTC056386", "designation": "Director", "cessationDate": "01/01/2020"}]}]}}


def test_mapping_uses_mca_dates_and_filters_ex_directors():
    f = m.map_master(SAMPLE)
    assert f["cin"] == "U74999HR2015FTC056386" and f["category"] == "private" and f["listed"] is False
    assert f["date_of_incorporation"] == "2015-12-08" and f["last_agm_date"] == "2024-09-30"      # MM/DD/YYYY from MCA
    assert f["authorized_capital"] == 200000000.0 and f["roc_office"] == "ROC Delhi"
    assert f["registered_office_address"] == "Plot 1, Gurugram, Haryana, 122001"
    assert [d["name"] for d in f["directors"]] == ["GAJENDRA KUMAR JANGID"]


def test_category_from_cin():
    assert m.category_of("L17110MH1973PLC019786", "Public", "X") == "public"
    assert m.category_of("U85300GJ2015NPL083456", "", "X") == "section_8"
    assert m.category_of("AAB-8737", "", "X LLP") == "llp"


def test_no_key_is_a_plain_message(monkeypatch):
    monkeypatch.delenv("FILESURE_API_KEY", raising=False)
    with pytest.raises(HTTPException) as e:
        m._key()
    assert e.value.status_code == 503 and "FILESURE_API_KEY" in e.value.detail


def test_apply_fills_blanks_keeps_existing_and_updates_client(monkeypatch):
    db = AsyncMongoMockClient()["t"]
    monkeypatch.setattr(m, "COMPANIES", db.roc_companies)
    monkeypatch.setattr(m, "CLIENTS", db.clients)

    async def fake_get(path, params=None):
        assert "U74999HR2015FTC056386" in path
        return {"data": SAMPLE}
    monkeypatch.setattr(m, "_get", fake_get)

    async def go():
        await db.clients.insert_one({"id": "cl1", "company_name": "Cars24", "cin": ""})
        await db.roc_companies.insert_one({"id": "c1", "client_id": "cl1", "company_name": "CARS24 SERVICES PRIVATE LIMITED",
                                           "category": "private", "registered_office_address": "My own address", "directors": []})
        out = await m.apply("c1", m.ApplyIn(cin="u74999hr2015ftc056386"), None)
        assert out["ok"] and "cin" in out["filled"] and "registered_office_address" in out["kept_existing"]
        row = await db.roc_companies.find_one({"id": "c1"})
        assert row["cin"] == "U74999HR2015FTC056386" and row["registered_office_address"] == "My own address"
        assert row["directors"][0]["din"] == "08225313" and row["master_data"]["mca"]["status"] == "Active"
        assert (await db.clients.find_one({"id": "cl1"}))["cin"] == "U74999HR2015FTC056386"
        with pytest.raises(HTTPException):
            await m.apply("c1", m.ApplyIn(cin="12345678"), None)
    asyncio.run(go())
