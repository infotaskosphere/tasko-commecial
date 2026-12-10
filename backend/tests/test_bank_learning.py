import asyncio
import json
import uuid

from backend import bank_accounts as ba
from backend import bank_narration as bn
from backend.dependencies import db


def key(desc, ref=""):
    return bn.parse_narration(desc, ref)["key"]


def test_party_key_survives_wrapping_and_new_reference_numbers():
    a = "TO TRANSFER- UPI/DR/6708228178 69/M/S.SHRE/ICIC/s hreenathk/Paid-"
    b = "TO TRANSFER- UPI/DR/1109999999 11/M/S.SHRE/ICIC/shreenath k/Paid-"
    assert key(a) == key(b) == "upi:shreenathk"
    assert key("by debit card- OTHPG 633232209448NTRP PFMSCGAMOFSBI ePay Guwahati-") == key("by debit card- OTHPG 111111111111NTRP PFMSCGAMOFSBI ePay Guwahati-")
    assert key("BY TRANSFER- NEFT*PMEC000000 1*PMECH26110003 828*DIGNESH KALIDAS-") == "neft:dignesh kalidas"
    assert key("DEBIT-CMP MANDATE DEBIT Bajaj Finance Ltd - SI-") == "mandate:bajaj finance ltd"


def test_categories():
    assert bn.suggest_category("TO TRANSFER- UPI/DR/1/Spotify /ICIC/spotify.bd/Ma nda-", 119, 0)["category"] == "software"
    assert bn.suggest_category("DEBIT-CMP MANDATE DEBIT Bajaj Finance Ltd - SI-", 208, 0)["category"] == "loan_emi"
    assert bn.suggest_category("BY TRANSFER- UPI/CR/1/Spotify", 0, 5) is None


def test_taught_party_is_matched_next_time_and_stays_in_its_company():
    async def run():
        co, other = f"co-{uuid.uuid4().hex[:6]}", f"co-{uuid.uuid4().hex[:6]}"
        head = {"id": f"acc-{uuid.uuid4().hex[:6]}", "company_id": co, "name": "Telephone Expenses", "type": "expense"}
        await db.chart_of_accounts.insert_one(dict(head))
        first = {"description": "TO TRANSFER- UPI/DR/6595332156 40/VODAFONE/HS BC/viposvf@hs/UPI -", "reference": "x", "debit": 1799.5, "credit": 0, "date": "2026-06-02"}
        again = {"description": "TO TRANSFER- UPI/DR/1111111111 11/VODAFONE/HS BC/viposvf@hs/UPI -", "reference": "y", "debit": 1799.5, "credit": 0, "date": "2026-07-02"}
        assert await ba._party_rule_match(co, again) is None
        await ba.learn_transaction_match(first["description"], "expense", head["id"], head["name"], co, 1799.5, 0, "x")
        m = await ba._party_rule_match(co, again)
        assert m and m["id"] == head["id"] and m.get("learned") and "source" not in m
        assert await ba._party_rule_match(other, again) is None          # never across companies
        credit = dict(again, debit=0, credit=1799.5)
        assert await ba._party_rule_match(co, credit) is None            # direction matters
        # a different choice later is only suggested until confirmed again
        head2 = {"id": f"acc-{uuid.uuid4().hex[:6]}", "company_id": co, "name": "Internet", "type": "expense"}
        await db.chart_of_accounts.insert_one(dict(head2))
        await ba.learn_transaction_match(first["description"], "expense", head2["id"], head2["name"], co, 1799.5, 0, "x")
        m2 = await ba._party_rule_match(co, again)
        assert m2["id"] == head2["id"] and m2.get("source") == "ml_party"
    asyncio.run(run())
