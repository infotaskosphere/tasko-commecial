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


def test_classify_by_party_groups_posts_and_teaches():
    from backend.models import User
    co = f"co-{uuid.uuid4().hex[:6]}"
    acct_id = f"ba-{uuid.uuid4().hex[:6]}"
    user = User(id="u-admin", email="a@b.c", name="Admin", role="admin", permissions={})

    async def run():
        await db.bank_accounts.insert_one({"id": acct_id, "company_id": co, "bank_name": "SBI", "opening_balance": 0})
        head = {"id": f"acc-{uuid.uuid4().hex[:6]}", "company_id": co, "name": "Insurance", "type": "expense", "code": "5600"}
        await db.chart_of_accounts.insert_one(dict(head))
        def row(i, desc, amt, d):
            return {"id": f"t-{acct_id}-{i}", "bank_account_id": acct_id, "company_id": co, "date": f"2026-0{4+i}-05", "description": desc,
                    "reference": "", "debit": amt, "credit": 0, "matched_type": None, "ignored": False}
        rows = [row(0, "DEBIT-ACH D- HDFC LIFE-HDFC0000001", 4500, 1), row(1, "DEBIT-ACH D- HDFC LIFE-HDFC0000002", 4500, 1),
                row(2, "TO TRANSFER- UPI/DR/1/Ramesh/SBIN/rameshtr@sbi/Paid-", 900, 1)]
        for r in rows:
            await db.bank_transactions.insert_one(dict(r))
        data = await ba.party_groups(acct_id, user)
        assert data["lines"] == 3 and len(data["groups"]) == 2
        top = data["groups"][0]
        assert top["count"] == 2 and top["total"] == 9000 and top["hint"] is None
        assert [l["amount"] for l in top["lines"]] == [4500, 4500] and top["lines"][0]["description"].startswith("DEBIT-ACH")
        res = await ba.classify_parties(acct_id, ba.ClassifyPartiesInput(items=[ba.ClassifyPartyItem(txn_ids=top["txn_ids"], coa_account_id=head["id"])]), user)
        assert res["classified"] == 2 and res["failed"] == 0 and res["taught"] == 1
        if True:
            done = await db.bank_transactions.find_one({"id": top["txn_ids"][0]}, {"_id": 0})
            assert done["matched_type"] == "expense" and done["matched_id"] == head["id"]
            again = await ba.party_groups(acct_id, user)
            assert again["lines"] == 1
            nxt = await ba._party_rule_match(co, dict(rows[0], id="new", description="DEBIT-ACH D- HDFC LIFE-HDFC0000009"))
            assert nxt and nxt["id"] == head["id"] and nxt.get("learned") is True
    asyncio.run(run())


def test_equity_head_can_be_chosen_for_a_party():
    from backend.models import User
    co = f"co-{uuid.uuid4().hex[:6]}"
    acct_id = f"ba-{uuid.uuid4().hex[:6]}"
    user = User(id="u-admin", email="a@b.c", name="Admin", role="admin", permissions={})

    async def run():
        await db.bank_accounts.insert_one({"id": acct_id, "company_id": co, "bank_name": "SBI", "opening_balance": 0})
        head = {"id": f"acc-{uuid.uuid4().hex[:6]}", "company_id": co, "name": "Owner's Drawings", "type": "equity", "code": "3200"}
        await db.chart_of_accounts.insert_one(dict(head))
        await db.bank_transactions.insert_one({"id": f"t-{acct_id}", "bank_account_id": acct_id, "company_id": co, "date": "2026-05-05",
                                               "description": "TO TRANSFER- UPI/DR/1/Mehul/SBIN/mehul@sbi/Paid-", "reference": "", "debit": 5000, "credit": 0,
                                               "matched_type": None, "ignored": False})
        g = (await ba.party_groups(acct_id, user))["groups"][0]
        res = await ba.classify_parties(acct_id, ba.ClassifyPartiesInput(items=[ba.ClassifyPartyItem(txn_ids=g["txn_ids"], coa_account_id=head["id"])]), user)
        assert res["classified"] == 1
        done = await db.bank_transactions.find_one({"id": f"t-{acct_id}"}, {"_id": 0})
        assert done["matched_type"] == "equity" and done["matched_label"] == "Owner's Drawings"
        again = await ba.party_groups(acct_id, user)
        assert again["lines"] == 0
    asyncio.run(run())


def test_similar_party_names_are_suggested_never_auto_posted():
    assert bn.similar_keys("upi:swiggy", "upi:swiggyi")
    assert bn.similar_keys("card:ntrppfm", "card:ntrppfmscgamofsbiepay")
    assert not bn.similar_keys("upi:ram", "upi:rama")                      # too short to trust
    assert not bn.similar_keys("upi:swiggy", "neft:swiggy")                # different kind of payment
    assert not bn.similar_keys("upi:rameshtraders", "upi:rajeshtraders")   # different people

    co = f"co-{uuid.uuid4().hex[:6]}"

    async def run():
        head = {"id": f"acc-{uuid.uuid4().hex[:6]}", "company_id": co, "name": "Staff Welfare", "type": "expense"}
        await db.chart_of_accounts.insert_one(dict(head))
        taught = "TO TRANSFER- UPI/DR/1/SWIGGY/ICIC/swiggy@icici/Paid-"
        await ba.learn_transaction_match(taught, "expense", head["id"], head["name"], co, 300, 0, "")
        other = {"description": "TO TRANSFER- UPI/DR/2/SWIGGY I/ICIC/swiggyi@icici/Paid-", "reference": "", "debit": 410, "credit": 0}
        m = await ba._party_rule_match(co, other)
        assert m and m["id"] == head["id"] and m.get("source") == "ml_party_similar" and not m.get("learned")
        # another company never sees it
        assert await ba._party_rule_match("someone-else", other) is None
    asyncio.run(run())


def test_split_a_merged_party_note_and_learn_the_split_payee():
    from backend.models import User
    co = f"co-{uuid.uuid4().hex[:6]}"
    acct_id = f"ba-{uuid.uuid4().hex[:6]}"
    user = User(id="u-admin", email="a@b.c", name="Admin", role="admin", permissions={})
    rajat = "BY TRANSFER- NEFT*IDFB0021271 *IDFB6190M946475 7*Mr. Rajat .*BAT-"
    venus = "BY TRANSFER- NEFT*BARB0SAGR AM*BARBV2623352 0904*VENUS DECORE*BAT-"

    async def run():
        await db.bank_accounts.insert_one({"id": acct_id, "company_id": co, "bank_name": "SBI", "opening_balance": 0})
        head = {"id": f"acc-{uuid.uuid4().hex[:6]}", "company_id": co, "name": "Sales / Fee Income", "type": "income", "code": "4000"}
        await db.chart_of_accounts.insert_one(dict(head))
        for i, (d, amt) in enumerate([(rajat, 13000), (venus, 5900)]):
            await db.bank_transactions.insert_one({"id": f"t-{acct_id}-{i}", "bank_account_id": acct_id, "company_id": co, "date": f"2026-0{7+i}-05",
                                                   "description": d, "reference": "", "debit": 0, "credit": amt, "matched_type": None, "ignored": False})
        groups = (await ba.party_groups(acct_id, user))["groups"]
        assert len(groups) == 1 and groups[0]["count"] == 2                     # merged under "BAT"
        r = await ba.set_transaction_note(f"t-{acct_id}-0", ba.NoteInput(note="Advance for stamp duty"), user)
        assert r["note"] == "Advance for stamp duty"
        assert (await ba.split_party(acct_id, ba.SplitPartyInput(txn_ids=[f"t-{acct_id}-0"]), user))["split"] == 1
        groups = (await ba.party_groups(acct_id, user))["groups"]
        names = sorted(g["party"] for g in groups)
        assert names == ["BAT", "Mr. Rajat"] and sum(g.get("notes", 0) for g in groups) == 1
        rg = next(g for g in groups if g["party"] == "Mr. Rajat")
        assert rg["lines"][0]["note"] == "Advance for stamp duty" and rg["lines"][0]["split"] is True
        res = await ba.classify_parties(acct_id, ba.ClassifyPartiesInput(items=[ba.ClassifyPartyItem(txn_ids=rg["txn_ids"], coa_account_id=head["id"])]), user)
        assert res["classified"] == 1 and res["taught"] == 1
        # the rule belongs to the split payee, not to "BAT": a new line from Mr. Rajat is recognised, Venus Decore is not
        new_rajat = {"description": rajat.replace("IDFB6190M946475 7", "IDFB9999999999 1"), "reference": "", "debit": 0, "credit": 7000}
        m = await ba._party_rule_match(co, new_rajat)
        assert m and m["id"] == head["id"] and m.get("learned") is True
        assert await ba._party_rule_match(co, {"description": venus, "reference": "", "debit": 0, "credit": 100}) is None
    asyncio.run(run())
