import asyncio
import uuid
from datetime import date

from backend import accounting_core as ac
from backend import invoicing as inv
from backend.accounting_ai import cashflow_v2 as cf
from backend.accounting_ai import finix_metrics as fm
from backend.dependencies import db

TODAY = date(2026, 12, 11)


async def _post(co, entry_date, narr, lines, src, sid):
    return await ac.post_journal_entry(co, entry_date, narr, lines, src, sid, "u")


def test_weekly_forecast_uses_customer_behaviour_recurring_costs_and_statutory_dues():
    co = f"co-{uuid.uuid4().hex[:6]}"

    async def run():
        await ac.ensure_default_chart_of_accounts(co, "system")
        bank = await ac.get_default_account_id(co, "1010")
        cap = await ac.get_default_account_id(co, "3000")
        rent = await ac.get_default_account_id(co, "5200")
        gst_pay = await ac.get_default_account_id(co, "2100")
        # opening cash 100,000 from capital
        await _post(co, "2026-04-01", "Capital", [{"account_id": bank, "debit": 100000, "credit": 0}, {"account_id": cap, "debit": 0, "credit": 100000}], "manual", f"cap-{co}")
        # rent 20,000 paid on the 5th every month, June-Nov (so recurring); December's is not yet booked
        for m in range(6, 12):
            await _post(co, f"2026-{m:02d}-05", "Rent", [{"account_id": rent, "debit": 20000, "credit": 0}, {"account_id": bank, "debit": 0, "credit": 20000}], "manual", f"r{m}-{co}")
        # GST payable of 12,000 from last month
        await _post(co, "2026-11-20", "GST on sales", [{"account_id": bank, "debit": 12000, "credit": 0}, {"account_id": gst_pay, "debit": 0, "credit": 12000}], "manual", f"g-{co}")
        # a customer who has twice paid 20 days after due, and has a new open invoice due 14 Dec
        for k, (idate, pdate) in enumerate([("2026-08-01", "2026-09-20"), ("2026-09-01", "2026-10-21")]):
            await db.invoices.insert_one({"id": f"old{k}-{co}", "company_id": co, "invoice_no": f"O{k}", "client_name": "Slow Payer", "invoice_type": "tax_invoice",
                                          "status": "paid", "invoice_date": idate, "due_date": idate[:8] + "30" if k == 0 else "2026-10-01", "grand_total": 1000, "amount_due": 0})
            await db.payments.insert_one({"id": f"pay{k}-{co}", "company_id": co, "invoice_id": f"old{k}-{co}", "payment_date": pdate, "amount": 1000})
        await db.invoices.insert_one({"id": f"new-{co}", "company_id": co, "invoice_no": "N1", "client_name": "Slow Payer", "invoice_type": "tax_invoice", "status": "sent",
                                      "invoice_date": "2026-11-14", "due_date": "2026-12-14", "grand_total": 50000, "total_gst": 0, "amount_due": 50000})
        # a bill of 30,000 due 20 Dec
        await db.purchase_invoices.insert_one({"id": f"b-{co}", "company_id": co, "invoice_no": "B1", "supplier_name": "Vendor", "status": "approved", "payment_status": "unpaid",
                                               "invoice_date": "2026-11-20", "due_date": "2026-12-20", "grand_total": 30000, "amount_due": 30000})
        out = await cf.weekly_forecast(co, TODAY)
        weeks = out["weeks"]
        assert len(weeks) == 13 and out["starting_cash"] == 100000.0 - 120000.0 + 12000.0
        # rent is recognised as recurring on the 5th, and December's (not yet booked, date passed) is NOT double-booked
        assert [r["head"] for r in out["recurring"]] == ["Rent Expense"] and out["recurring"][0]["day"] == 5
        assert out["recurring"][0]["monthly_amount"] == 20000.0
        rent_weeks = [w for w in weeks if w["outflow"]["recurring"] == 20000.0]
        assert rent_weeks and rent_weeks[0]["start"] > "2026-12-11"
        # the customer pays ~20 days after due (14 Dec + 20 = 3 Jan, week 4), not on the due date
        recv = [(w["start"], w["inflow"]["existing_invoices"]) for w in weeks if w["inflow"]["existing_invoices"]]
        assert recv and recv[0][0] >= "2026-12-31" and abs(recv[0][1] - 45000.0) < 0.01          # 90% of 50,000
        # the bill falls in the week of 20 Dec
        bill_week = next(w for w in weeks if w["outflow"]["bills"])
        assert bill_week["start"] <= "2026-12-20" <= bill_week["end"] and bill_week["outflow"]["bills"] == 30000.0
        # GST of 12,000 was due 20 Dec (earlier month's liability)
        assert out["statutory"] and out["statutory"][0]["name"].startswith("GST") and out["statutory"][0]["due_date"] == "2026-12-20"
        # low case is never above expected, high never below
        assert all(w["closing_low"] <= w["closing"] <= w["closing_high"] + 0.01 for w in weeks)
        # cash is already negative here, so the shortfall is flagged
        assert out["shortfall"]["expected"] and out["lowest_point"]["cash"] <= min(w["closing"] for w in weeks) + 0.01
        assert any("due date" in a for a in out["assumptions"])
    asyncio.run(run())


def test_cashflow_forecast_keeps_the_old_keys_and_adds_the_weekly_view():
    co = f"co-{uuid.uuid4().hex[:6]}"

    async def run():
        await ac.ensure_default_chart_of_accounts(co, "system")
        out = await fm.cashflow_forecast(co, TODAY)
        for k in ("current_cash", "forecast_30d", "forecast_60d", "forecast_90d", "runway_months", "chart", "assumptions"):
            assert k in out
        assert len(out["weekly"]) == 13 and out["forecast_90d"] == out["weekly"][12]["closing"]
        assert len(out["chart"]) == 14
    asyncio.run(run())
