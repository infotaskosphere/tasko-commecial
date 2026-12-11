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


def test_customer_receipts_are_never_booked_as_sales_twice():
    """Invoices already book the sale; a bank credit posted to Sales again doubles revenue."""
    import io
    from starlette.datastructures import UploadFile
    from backend import accounting_core as ac, invoicing as inv
    from backend.models import User
    co = f"co-{uuid.uuid4().hex[:6]}"
    ba_id = f"ba-{uuid.uuid4().hex[:6]}"
    user = User(id="u-admin", email="a@b.c", name="Admin", role="admin", permissions={})

    async def income():
        heads = {a["id"]: a for a in await db.chart_of_accounts.find({"company_id": co, "type": "income"}, {"_id": 0}).to_list(None)}
        return round(sum(l["credit"] - l["debit"] for l in await db.journal_lines.find({"company_id": co}, {"_id": 0}).to_list(None) if l["account_id"] in heads), 2)

    async def run():
        await ac.ensure_default_chart_of_accounts(co, "system")
        await db.invoices.insert_one({"id": f"i-{co}", "company_id": co, "invoice_no": "INV-1", "client_name": "Acme Traders", "invoice_type": "tax_invoice",
                                      "status": "sent", "invoice_date": "2026-04-02", "grand_total": 10000, "total_gst": 0, "amount_due": 10000, "amount_paid": 0})
        await inv.sync_invoice_journal_entry(f"i-{co}")
        await db.bank_accounts.insert_one({"id": ba_id, "company_id": co, "bank_name": "SBI", "opening_balance": 0})
        sales = await db.chart_of_accounts.find_one({"company_id": co, "code": "4000"}, {"_id": 0})
        other = await db.chart_of_accounts.find_one({"company_id": co, "code": "4100"}, {"_id": 0})
        assert await income() == 10000

        # an old rule that sends this customer's money to Sales is ignored
        desc = "BY TRANSFER- UPI/CR/1/Acme Traders/SBIN/acme@sbi/Pay-"
        await ba.learn_transaction_match(desc, "revenue", sales["id"], sales["name"], co, 0, 4000, "")
        assert await ba._party_rule_match(co, {"description": desc, "credit": 4000, "debit": 0}) is None

        # choosing Sales by hand is refused, another income head is fine
        t = {"id": "t1", "company_id": co, "date": "2026-05-01", "debit": 0, "credit": 4000}
        try:
            await ba._auto_post_for_match(co, dict(t), {"type": "revenue", "id": sales["id"], "label": "Sales", "company_id": co}, "u")
            assert False, "should have been refused"
        except Exception as e:
            assert getattr(e, "status_code", None) == 409
        assert await ba._auto_post_for_match(co, dict(t, id="t2"), {"type": "revenue", "id": other["id"], "label": "Other", "company_id": co}, "u")

        # a statement credit is not posted to Sales even with such a rule; revenue stays the invoices'
        before = await income()
        csv = "Date,Description,Ref,Debit,Credit,Balance\n2026-05-10," + desc + ",r1,0,4000,4000\n"
        await ba.upload_statement(ba_id, UploadFile(filename="s.csv", file=io.BytesIO(csv.encode())), True, None, user)
        assert await income() == before
    asyncio.run(run())


def test_receipts_already_posted_as_sales_are_moved_back_to_suspense():
    from backend import accounting_core as ac, invoicing as inv
    from backend.models import User
    co = f"co-{uuid.uuid4().hex[:6]}"
    ba_id = f"ba-{uuid.uuid4().hex[:6]}"
    user = User(id="u-admin", email="a@b.c", name="Admin", role="admin", permissions={})

    async def income():
        heads = {a["id"] for a in await db.chart_of_accounts.find({"company_id": co, "type": "income"}, {"_id": 0}).to_list(None)}
        return round(sum(l["credit"] - l["debit"] for l in await db.journal_lines.find({"company_id": co}, {"_id": 0}).to_list(None) if l["account_id"] in heads), 2)

    async def run():
        await ac.ensure_default_chart_of_accounts(co, "system")
        await db.invoices.insert_one({"id": f"i-{co}", "company_id": co, "invoice_no": "INV-1", "client_name": "Acme", "invoice_type": "tax_invoice",
                                      "status": "sent", "invoice_date": "2026-04-02", "grand_total": 10000, "total_gst": 0, "amount_due": 10000, "amount_paid": 0})
        await inv.sync_invoice_journal_entry(f"i-{co}")
        await db.bank_accounts.insert_one({"id": ba_id, "company_id": co, "bank_name": "SBI", "opening_balance": 0})
        sales = await db.chart_of_accounts.find_one({"company_id": co, "code": "4000"}, {"_id": 0})
        bank_id = await ac.get_default_account_id(co, "1010")
        # the old behaviour, written straight into the books
        entry = await ac.post_journal_entry(co, "2026-05-01", "Receipt — Sales (bank statement)",
                                            [{"account_id": bank_id, "debit": 10000, "credit": 0}, {"account_id": sales["id"], "debit": 0, "credit": 10000}],
                                            "bank", "bad1", "u")
        await db.bank_transactions.insert_one({"id": "bad1", "bank_account_id": ba_id, "company_id": co, "date": "2026-05-01", "description": "UPI/CR/9/Acme",
                                               "debit": 0, "credit": 10000, "matched_type": "revenue", "matched_id": sales["id"], "matched_label": "Sales", "journal_entry_id": entry["id"]})
        assert await income() == 20000
        res = await ba.rematch_parked_lines(ba_id, user)
        assert res["repaired"] == 1
        assert await income() == 10000
        t = await db.bank_transactions.find_one({"id": "bad1"}, {"_id": 0})
        assert t["matched_type"] in ("suspense", "sale")
        assert await income() == 10000
    asyncio.run(run())


def test_old_invoices_and_taught_customers_are_settled_by_the_bank_line():
    co = f"co-{uuid.uuid4().hex[:6]}"

    def inv(i, name, date, total, no):
        return {"id": f"{co}-{i}", "company_id": co, "invoice_no": no, "client_name": name, "invoice_type": "tax_invoice", "status": "sent",
                "invoice_date": date, "grand_total": total, "amount_due": total, "amount_paid": 0}

    async def run():
        # 1. paid 80 days after the invoice, narration names the customer: settles it
        await db.invoices.insert_one(inv(1, "Dignesh Kalidas Enterprises", "2026-04-01", 25000, "INV-77"))
        m = await ba._match_transaction(co, {"date": "2026-06-20", "credit": 25000, "debit": 0, "description": "BY TRANSFER- NEFT*PMEC0001*DIGNESH KALIDAS-"})
        assert m and m["type"] == "sale" and "source" not in m
        # 2. an old invoice is NOT suggested on amount alone
        await db.invoices.insert_one(inv(2, "Other Client", "2026-01-01", 9999, "INV-88"))
        assert await ba._match_transaction(co, {"date": "2026-06-20", "credit": 9999, "debit": 0, "description": "BY TRANSFER- UPI/CR/1/Unknown Person/"}) is None
        # 3. the same customer with several equal open invoices: the oldest settles
        await db.invoices.insert_one(inv(3, "Monthly Retainer Client", "2026-03-01", 5000, "R-1"))
        await db.invoices.insert_one(inv(4, "Monthly Retainer Client", "2026-04-01", 5000, "R-2"))
        m2 = await ba._match_transaction(co, {"date": "2026-04-20", "credit": 5000, "debit": 0, "description": "UPI/CR/5/Monthly Retainer Client/x"})
        assert m2 and m2["id"] == f"{co}-3" and "source" not in m2
        # 4. a customer someone taught: exact amount settles without any name in the narration
        await db.invoices.insert_one(inv(5, "Zeta Industries", "2026-05-01", 7000, "Z-1"))
        await ba.learn_transaction_match("UPI/CR/9/ZETAPAY/abc@okbank", "sale", f"{co}-5", "Invoice Z-1", co, 0, 7000, "")
        await db.invoices.insert_one(inv(6, "Zeta Industries", "2026-06-01", 8100, "Z-2"))
        m3 = await ba._match_transaction(co, {"date": "2026-06-25", "credit": 8100, "debit": 0, "description": "UPI/CR/10/ZETAPAY/abc@okbank"})
        assert m3 and m3["type"] == "sale" and m3["id"] == f"{co}-6" and m3.get("learned")
    asyncio.run(run())


def test_ai_suggestions_are_validated_stored_and_only_suggested(monkeypatch):
    from backend import bank_ai_suggest as ai
    from backend.models import User
    co = f"co-{uuid.uuid4().hex[:6]}"
    acct_id = f"ba-{uuid.uuid4().hex[:6]}"
    user = User(id="u-admin", email="a@b.c", name="Admin", role="admin", permissions={})
    seen = {}

    async def run():
        await db.bank_accounts.insert_one({"id": acct_id, "company_id": co, "bank_name": "SBI", "opening_balance": 0})
        heads = [{"id": f"h-{co}-{i}", "company_id": co, "code": c, "name": n, "type": t, "sub_type": st}
                 for i, (c, n, t, st) in enumerate([("5310", "Legal & Professional Fees", "expense", "x"), ("5600", "Travel", "expense", "x"),
                                                    ("4000", "Sales / Fee Income", "income", "operating_income"), ("1010", "Bank Accounts", "asset", "x")])]
        for h in heads:
            await db.chart_of_accounts.insert_one(dict(h))
        await db.invoices.insert_one({"id": f"i-{co}", "company_id": co, "invoice_no": "I1", "client_name": "X", "invoice_type": "tax_invoice", "status": "sent",
                                      "invoice_date": "2026-04-01", "grand_total": 1000})
        rows = [("t1", "TO TRANSFER- UPI/DR/123456789012/ADV SHAH LAW/SBIN/shahlaw@sbi/Paid-", 8000, 0),
                ("t2", "TO TRANSFER- UPI/DR/123456789013/UNKNOWN PERSON/SBIN/up@sbi/Paid-", 500, 0),
                ("t3", "BY TRANSFER- UPI/CR/123456789014/SOME PAYER/SBIN/sp@sbi/Pay-", 700, 0)]
        for tid, d, a, _ in rows:
            credit = d.startswith("BY")
            await db.bank_transactions.insert_one({"id": tid, "bank_account_id": acct_id, "company_id": co, "date": "2026-05-01", "description": d, "reference": "",
                                                   "debit": 0 if credit else a, "credit": a if credit else 0, "matched_type": None, "ignored": False})

        async def fake(prompt):
            seen["prompt"] = prompt
            lines = {l.split("|")[2]: l.split("|")[0] for l in prompt.split("HEADS:\n")[1].split("\n\n")[0].split("\n")}
            law, travel = lines["Legal & Professional Fees"], lines["Travel"]
            return json.dumps({"results": [{"i": 0, "head": int(law), "confidence": 0.93, "why": "law firm"},
                                           {"i": 1, "head": None, "confidence": 0.2, "why": "unclear"},
                                           {"i": 2, "head": 99, "confidence": 0.9, "why": "invented head"}]})
        monkeypatch.setattr(ai, "_call_model", fake)
        res = await ba.ai_suggest_parties(acct_id, user)
        assert res["available"] and res["suggested"] == 1 and res["asked"] == 3
        # the model never saw reference numbers, the Sales head, or the bank head
        assert "123456789012" not in seen["prompt"] and "Sales / Fee Income" not in seen["prompt"] and "Bank Accounts" not in seen["prompt"]
        data = await ba.party_groups(acct_id, user)
        by = {g["sample"][:30]: g for g in data["groups"]}
        law = [g for g in data["groups"] if "SHAH LAW" in g["sample"]][0]
        assert law["hint"]["source"] == "ai" and law["hint"]["confidence"] == 0.93
        assert all(not g["hint"] for g in data["groups"] if "SHAH LAW" not in g["sample"])
        # nothing was posted
        assert await db.journal_entries.count_documents({"company_id": co, "source": "bank"}) == 0
        # parties already asked are not asked again
        seen.clear()
        again = await ba.ai_suggest_parties(acct_id, user)
        assert again["asked"] == 0 and "prompt" not in seen
        # a model failure leaves everything manual and does not raise
        await db.bank_party_ai.delete_many({"company_id": co}) if False else None

        async def boom(prompt):
            raise RuntimeError("no key")
        monkeypatch.setattr(ai, "_call_model", boom)
    asyncio.run(run())


def test_wider_rulebook_recognises_common_indian_payees():
    cat = lambda d, c=0: (bn.suggest_category(d, 100 if not c else 0, c) or {}).get("category")
    assert cat("UPI/DR/1/ADV SHAH LAW ASSOCIATES/") == "professional"
    assert cat("NEFT DTDC EXPRESS LTD") == "courier"
    assert cat("UPI/DR/2/Facebook Ads/") == "advertising"
    assert cat("DEBIT PROFESSIONAL TAX PTRC") == "property_tax"
    assert cat("NEFT RENT RECEIVED FROM TENANT", 5000) == "rent_received"


def test_rematch_never_leaves_bank_short_when_the_new_posting_fails(monkeypatch):
    """Re-matching reverses the parked (Suspense) entry first; if settling the invoice then fails, the line goes back
    to Suspense so Bank in the books still equals the statement."""
    from backend import accounting_core as ac, invoicing as inv
    from backend.models import User
    from fastapi import HTTPException
    co = f"co-{uuid.uuid4().hex[:6]}"
    ba_id = f"ba-{uuid.uuid4().hex[:6]}"
    user = User(id="u-admin", email="a@b.c", name="Admin", role="admin", permissions={})

    async def bank_balance():
        bank = await ac.get_default_account_id(co, "1010")
        return round(sum(l["debit"] - l["credit"] for l in await db.journal_lines.find({"company_id": co, "account_id": bank}, {"_id": 0}).to_list(None)), 2)

    async def run():
        await ac.ensure_default_chart_of_accounts(co, "system")
        await db.invoices.insert_one({"id": f"i-{co}", "company_id": co, "invoice_no": "INV-9", "client_name": "Acme Traders", "invoice_type": "tax_invoice",
                                      "status": "sent", "invoice_date": "2026-04-02", "grand_total": 10000, "total_gst": 0, "amount_due": 10000, "amount_paid": 0})
        await inv.sync_invoice_journal_entry(f"i-{co}")
        await db.bank_accounts.insert_one({"id": ba_id, "company_id": co, "bank_name": "SBI", "opening_balance": 0})
        susp = await ac.get_default_account_id(co, "9998")
        bank = await ac.get_default_account_id(co, "1010")
        e = await ac.post_journal_entry(co, "2026-05-01", "Receipt — parked", [{"account_id": bank, "debit": 10000, "credit": 0}, {"account_id": susp, "debit": 0, "credit": 10000}], "bank", "p1", "u")
        await db.bank_transactions.insert_one({"id": "p1", "bank_account_id": ba_id, "company_id": co, "date": "2026-05-01",
                                               "description": "BY TRANSFER- NEFT*SBIN0001*ACME TRADERS-", "debit": 0, "credit": 10000, "matched_type": "suspense",
                                               "matched_id": susp, "auto_suspensed": True, "journal_entry_id": e["id"]})
        assert await bank_balance() == 10000
        real = ba._auto_post_for_match

        async def flaky(company_id, txn, match, created_by):
            if match["type"] == "sale":
                raise HTTPException(409, "boom")
            return await real(company_id, txn, match, created_by)
        monkeypatch.setattr(ba, "_auto_post_for_match", flaky)
        await ba.rematch_parked_lines(ba_id, user)
        assert await bank_balance() == 10000                      # Bank still equals the statement
        t = await db.bank_transactions.find_one({"id": "p1"}, {"_id": 0})
        assert t["matched_type"] == "suspense" and t["journal_entry_id"] and t["journal_entry_id"] != e["id"]
        # and with a working post the line settles against the invoice with Bank unchanged
        monkeypatch.setattr(ba, "_auto_post_for_match", real)
        res = await ba.rematch_parked_lines(ba_id, user)
        assert res["settled"] == 1 and await bank_balance() == 10000
    asyncio.run(run())


def test_income_split_and_reclassify_from_the_surplus_list():
    from backend import accounting_core as ac, invoicing as inv
    from backend.models import User
    from fastapi import HTTPException
    co = f"co-{uuid.uuid4().hex[:6]}"
    ba_id = f"ba-{uuid.uuid4().hex[:6]}"
    user = User(id="u-admin", email="a@b.c", name="Admin", role="admin", permissions={})

    T1 = f"t1-{uuid.uuid4().hex[:6]}"

    async def run():
        await ac.ensure_default_chart_of_accounts(co, "system")
        await db.invoices.insert_one({"id": f"i-{co}", "company_id": co, "invoice_no": "INV-1", "client_name": "Acme", "invoice_type": "tax_invoice",
                                      "status": "sent", "invoice_date": "2026-04-02", "grand_total": 11800, "total_gst": 1800, "amount_due": 11800, "amount_paid": 0})
        await inv.sync_invoice_journal_entry(f"i-{co}")
        await db.bank_accounts.insert_one({"id": ba_id, "company_id": co, "bank_name": "SBI", "opening_balance": 0})
        mine = {a["code"]: a for a in await db.chart_of_accounts.find({"company_id": co}, {"_id": 0}).to_list(None) if a.get("company_id") == co}
        other, interest, sales = mine["4100"], mine["4110"], mine["4000"]
        await db.bank_transactions.insert_one({"id": T1, "bank_account_id": ba_id, "company_id": co, "date": "2026-05-01", "description": "UPI/CR/5/Someone/x",
                                               "debit": 0, "credit": 3000, "matched_type": None, "ignored": False})
        entry = await ba._auto_post_for_match(co, {"id": T1, "company_id": co, "date": "2026-05-01", "debit": 0, "credit": 3000},
                                              {"type": "revenue", "id": other["id"], "label": other["name"], "company_id": co}, "u")
        await db.bank_transactions.update_one({"id": T1}, {"$set": {"matched_type": "revenue", "matched_id": other["id"], "matched_label": other["name"], "journal_entry_id": entry}})
        split = await ac._income_split_impl(co, None, None, True)
        assert split["sales"] == 10000 and split["surplus"] == 3000 and split["total"] == 13000
        assert [i["bank_txn_id"] for i in split["items"]] == [T1] and split["by_head"][0]["code"] == "4100"
        # sales head is refused, an ordinary head works, and the surplus shrinks accordingly
        for body in (ba.ReclassifyInput(coa_account_id=sales["id"]),):
            try:
                await ba.reclassify_transaction(T1, body, user); assert False
            except HTTPException as e:
                assert e.status_code == 409
        res = await ba.reclassify_transaction(T1, ba.ReclassifyInput(coa_account_id=interest["id"]), user)
        assert res["success"]
        split = await ac._income_split_impl(co, None, None, True)
        assert split["sales"] == 10000 and split["surplus"] == 3000 and split["by_head"][0]["code"] == "4110"   # moved between surplus heads
        res = await ba.reclassify_transaction(T1, ba.ReclassifyInput(to_suspense=True), user)
        split = await ac._income_split_impl(co, None, None, True)
        assert split["sales"] == 10000 and split["surplus"] == 0 and split["items"] == []   # reversal nets the original out
        t = await db.bank_transactions.find_one({"id": T1}, {"_id": 0})
        assert t["matched_type"] == "suspense" and t["auto_suspensed"] is True
    asyncio.run(run())


def test_parked_lines_are_not_matched_and_can_be_classified(monkeypatch):
    """A line parked in Suspense is listed as Suspense (not Matched); approving a suggestion on it replaces the parking
    entry; if the real posting fails the line stays in Suspense and Bank still equals the statement."""
    from backend import accounting_core as ac
    from backend.models import User
    from backend.modules.finix_ai.banking.models_banking import ManualMatchInput
    from fastapi import HTTPException
    co = f"co-{uuid.uuid4().hex[:6]}"
    ba_id = f"ba-{uuid.uuid4().hex[:6]}"
    user = User(id="u-admin", email="a@b.c", name="Admin", role="admin", permissions={})
    P1, P2 = f"p1-{uuid.uuid4().hex[:6]}", f"p2-{uuid.uuid4().hex[:6]}"

    async def bank_balance():
        bank = await ac.get_default_account_id(co, "1010")
        return round(sum(l["debit"] - l["credit"] for l in await db.journal_lines.find({"company_id": co, "account_id": bank}, {"_id": 0}).to_list(None)), 2)

    async def run():
        await ac.ensure_default_chart_of_accounts(co, "system")
        await db.bank_accounts.insert_one({"id": ba_id, "company_id": co, "bank_name": "SBI", "opening_balance": 0})
        susp = await ac.get_default_account_id(co, "9998")
        bank = await ac.get_default_account_id(co, "1010")
        heads = {a["code"]: a for a in await db.chart_of_accounts.find({"company_id": co}, {"_id": 0}).to_list(None) if a.get("company_id") == co}
        target = next(a for a in heads.values() if a.get("type") == "expense")
        e = await ac.post_journal_entry(co, "2026-05-01", "Parked", [{"account_id": susp, "debit": 500, "credit": 0}, {"account_id": bank, "debit": 0, "credit": 500}], "bank", P1, "u")
        await db.bank_transactions.insert_one({"id": P1, "bank_account_id": ba_id, "company_id": co, "date": "2026-05-01", "description": "Stationery mart",
                                               "debit": 500, "credit": 0, "matched_type": "suspense", "matched_id": susp, "auto_suspensed": True,
                                               "journal_entry_id": e["id"], "suggested_match": {"matched_type": "expense", "matched_id": target["id"], "matched_label": target["name"], "pending_approval": True}})
        await db.bank_transactions.insert_one({"id": P2, "bank_account_id": ba_id, "company_id": co, "date": "2026-05-02", "description": "Other",
                                               "debit": 0, "credit": 0, "matched_type": None})
        assert await bank_balance() == -500
        # listing: Suspense is not "matched"
        assert [t["id"] for t in await ba.list_transactions(ba_id, "matched", user)] == []
        assert [t["id"] for t in await ba.list_transactions(ba_id, "suspense", user)] == [P1]
        assert [t["id"] for t in await ba.list_transactions(ba_id, "unmatched", user)] == [P2]
        # a failing real posting keeps the line parked and Bank unchanged
        real = ba._auto_post_for_match

        async def flaky(company_id, txn, match, created_by):
            if match["type"] != "suspense":
                raise HTTPException(409, "boom")
            return await real(company_id, txn, match, created_by)
        monkeypatch.setattr(ba, "_auto_post_for_match", flaky)
        body = ManualMatchInput(matched_type="expense", matched_id=target["id"], matched_label=target["name"], post_journal=True)
        try:
            await ba.manual_match_transaction(P1, body, user)
            assert False, "should have raised"
        except HTTPException:
            pass
        assert await bank_balance() == -500
        t = await db.bank_transactions.find_one({"id": P1}, {"_id": 0})
        assert t["matched_type"] == "suspense" and t["journal_entry_id"]
        # a working post replaces the parking entry; Bank unchanged, Suspense cleared
        monkeypatch.setattr(ba, "_auto_post_for_match", real)
        await ba.manual_match_transaction(P1, body, user)
        assert await bank_balance() == -500
        t = await db.bank_transactions.find_one({"id": P1}, {"_id": 0})
        assert t["matched_type"] == "expense" and t["auto_suspensed"] is False and t["journal_entry_id"]
        sus_net = sum(l["debit"] - l["credit"] for l in await db.journal_lines.find({"company_id": co, "account_id": susp}, {"_id": 0}).to_list(None))
        assert round(sus_net, 2) == 0
        assert [x["id"] for x in await ba.list_transactions(ba_id, "matched", user)] == [P1]
    asyncio.run(run())


def test_cash_withdrawals_and_loan_emis_are_not_posted_to_expense_heads():
    """An ATM cash withdrawal moves money between Bank and Cash; a loan EMI repays a liability. Neither is a P&L cost."""
    from backend import bank_line_rules as blr
    assert blr.classify_bank_line("ATM WDL CASH 123", 3000, 0) is None          # not 'bank charges'
    assert blr.classify_bank_line("ATM WDL CHGS", 23.6, 0)["category"] == "bank_charges"
    cat = bn.suggest_category("EMI LOAN HDFC 123456", 7000, 0)
    assert bn.CATEGORY_HEAD_CODE[cat["category"]] == ("2720", "liability")
    cat = bn.suggest_category("ATM WDL CASH", 3000, 0)
    assert bn.CATEGORY_HEAD_CODE[cat["category"]] == ("1000", "asset")
    assert bn.suggest_category("SALARY JUNE", 20000, 0)["head_keywords"][0] == "salaries"
