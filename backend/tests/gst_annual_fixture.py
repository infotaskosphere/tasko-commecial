"""Realistic FY 2025-26 GSTR-9/9C test data with planted differences (used by test_gst_annual_e2e).
Call generate(folder) to write the files; it returns the planted expectations."""
import json
import random
from datetime import date, timedelta
from openpyxl import Workbook


GSTIN = "24AAACX1234B1Z2"
CUSTOMERS = [f"24AA{c}{c}C{i:04d}K1Z{i % 9}" for i, c in enumerate("CDEFGHJKLMNP")] + [f"27AA{c}{c}C{i:04d}L1Z{i % 9}" for i, c in enumerate("QRSTUV")]
SUPPLIERS = [f"24AA{c}{c}S{i:04d}M1Z{i % 9}" for i, c in enumerate("ABCDEFGHJK")] + [f"29AA{c}{c}T{i:04d}N1Z{i % 9}" for i, c in enumerate("WXYZ")]

def generate(out):
    """Write the files into *out* and return the planted expectations."""
    OUT = str(out)
    random.seed(26)
    FY_START, FY_END = date(2025, 4, 1), date(2026, 3, 31)


    def fp(d):
        return f"{d.month:02d}{d.year}"


    def rand_day(start=FY_START, end=FY_END):
        return start + timedelta(days=random.randint(0, (end - start).days))


    def tax(txval, rate, inter):
        t = round(txval * rate / 100, 2)
        return (t, 0.0, 0.0) if inter else (0.0, round(t / 2, 2), round(t / 2, 2))


    E = {"planted": {}}
    # ── SALES ────────────────────────────────────────────────────────────────────
    sales = []
    n = 0
    for _ in range(300):
        n += 1
        d = rand_day()
        cust = random.choice(CUSTOMERS)
        inter = not cust.startswith("24")
        rate = random.choice([5, 12, 18, 18, 18, 28])
        tx = round(random.uniform(10000, 400000), 2)
        i, c, s = tax(tx, rate, inter)
        sales.append(dict(no=f"INV/25-26/{n:04d}", date=d, gstin=cust, cat="B2B", tx=tx, rate=rate, i=i, c=c, s=s, hsn="52081190", doc="INV"))
    for _ in range(40):
        n += 1
        d = rand_day()
        rate = 18
        tx = round(random.uniform(2000, 40000), 2)
        i, c, s = tax(tx, rate, False)
        sales.append(dict(no=f"INV/25-26/{n:04d}", date=d, gstin="", cat="B2C", tx=tx, rate=rate, i=i, c=c, s=s, hsn="52081190", doc="INV"))
    for k in range(10):
        n += 1
        d = rand_day()
        tx = round(random.uniform(200000, 900000), 2)
        sales.append(dict(no=f"EXP/25-26/{k + 1:03d}", date=d, gstin="", cat="EXPWOP", tx=tx, rate=0, i=0, c=0, s=0, hsn="52081190", doc="INV"))
    for k in range(5):
        d = rand_day()
        tx = round(random.uniform(100000, 300000), 2)
        i, c, s = tax(tx, 18, True)
        sales.append(dict(no=f"SEZ/25-26/{k + 1:03d}", date=d, gstin="24AAKSZ5555Q1Z9", cat="SEZWP", tx=tx, rate=18, i=i, c=c, s=s, hsn="52081190", doc="INV"))
    for k in range(4):
        d = rand_day()
        tx = round(random.uniform(50000, 150000), 2)
        sales.append(dict(no=f"NIL/{k + 1}", date=d, gstin="", cat="EXEMPT", tx=tx, rate=0, i=0, c=0, s=0, hsn="99712", doc="INV"))
    for k in range(8):
        base = random.choice([x for x in sales if x["cat"] == "B2B"])
        tx = round(base["tx"] * 0.1, 2)
        i, c, s = tax(tx, base["rate"], not base["gstin"].startswith("24"))
        sales.append(dict(no=f"CN/25-26/{k + 1:03d}", date=base["date"] + timedelta(days=5) if base["date"] + timedelta(days=5) <= FY_END else base["date"],
                          gstin=base["gstin"], cat="B2B", tx=tx, rate=base["rate"], i=i, c=c, s=s, hsn="52081190", doc="CN"))

    b2b = [x for x in sales if x["cat"] == "B2B" and x["doc"] == "INV"]
    books_only = b2b[0:3]               # in books, never reported in GSTR-1
    mismatch = b2b[3:5]                 # GSTR-1 shows a different value
    fuzzy = b2b[5:25]                   # GSTR-1 number written as "42" instead of "INV/25-26/0042"
    spill = [x for x in b2b if x["date"] >= date(2026, 3, 1)][:2]  # reported in GSTR-1 of April 2026
    cn_spill = [x for x in sales if x["doc"] == "CN"][0]
    portal_only = []
    for k in range(2):
        d = rand_day()
        tx = round(random.uniform(20000, 60000), 2)
        i, c, s = tax(tx, 18, False)
        portal_only.append(dict(no=f"INV/25-26/9{k}01", date=d, gstin=CUSTOMERS[0], cat="B2B", tx=tx, rate=18, i=i, c=c, s=s, hsn="52081190", doc="INV"))

    g1 = {}  # period -> body


    def g1_body(p):
        return g1.setdefault(p, {"gstin": GSTIN, "fp": p, "b2b": [], "b2cs": [], "exp": [], "cdnr": [], "nil": {"inv": []}, "hsn": {"data": []}})


    def add_b2b(body, x, number, txval=None, typ="R"):
        tx = x["tx"] if txval is None else txval
        i, c, s = tax(tx, x["rate"], not x["gstin"].startswith("24")) if typ != "SEWP" else tax(tx, x["rate"], True)
        party = next((p for p in body["b2b"] if p["ctin"] == x["gstin"]), None)
        if not party:
            party = {"ctin": x["gstin"], "inv": []}
            body["b2b"].append(party)
        party["inv"].append({"inum": number, "idt": x["date"].strftime("%d-%m-%Y"), "val": round(tx + i + c + s, 2), "pos": x["gstin"][:2],
                             "rchrg": "N", "inv_typ": typ, "itms": [{"num": 1, "itm_det": {"txval": tx, "rt": x["rate"], "iamt": i, "camt": c, "samt": s, "csamt": 0}}]})


    reported_tax = 0
    for x in sales:
        p = fp(x["date"])
        if x in books_only:
            continue
        if x in spill:
            p = "042026"
        if x is cn_spill:
            p = "052026"
        body = g1_body(p)
        if x["cat"] == "B2B" and x["doc"] == "INV":
            number = x["no"].split("/")[-1].lstrip("0") if x in fuzzy else x["no"]
            txv = round(x["tx"] + 5000, 2) if x in mismatch else None
            add_b2b(body, x, number, txv)
        elif x["cat"] == "SEZWP":
            add_b2b(body, x, x["no"], typ="SEWP")
        elif x["cat"] == "B2C":
            body["b2cs"].append({"sply_ty": "INTRA", "pos": "24", "typ": "OE", "txval": x["tx"], "rt": 18, "iamt": 0, "camt": x["c"], "samt": x["s"], "csamt": 0})
        elif x["cat"] == "EXPWOP":
            grp = next((g for g in body["exp"] if g["exp_typ"] == "WOPAY"), None)
            if not grp:
                grp = {"exp_typ": "WOPAY", "inv": []}
                body["exp"].append(grp)
            grp["inv"].append({"inum": x["no"], "idt": x["date"].strftime("%d-%m-%Y"), "val": x["tx"], "itms": [{"txval": x["tx"], "rt": 0, "iamt": 0, "csamt": 0}]})
        elif x["cat"] == "EXEMPT":
            body["nil"]["inv"].append({"sply_ty": "INTRAB2C", "expt_amt": x["tx"], "nil_amt": 0, "ngsup_amt": 0})
        elif x["doc"] == "CN":
            party = next((q for q in body["cdnr"] if q["ctin"] == x["gstin"]), None)
            if not party:
                party = {"ctin": x["gstin"], "nt": []}
                body["cdnr"].append(party)
            party["nt"].append({"ntty": "C", "nt_num": x["no"], "nt_dt": x["date"].strftime("%d-%m-%Y"), "val": x["tx"] + x["i"] + x["c"] + x["s"],
                                "pos": x["gstin"][:2], "rchrg": "N", "inv_typ": "R",
                                "itms": [{"num": 1, "itm_det": {"txval": x["tx"], "rt": x["rate"], "iamt": x["i"], "camt": x["c"], "samt": x["s"], "csamt": 0}}]})
    for x in portal_only:
        add_b2b(g1_body(fp(x["date"])), x, x["no"])
    # HSN summary per period (from what was reported)
    for p, body in g1.items():
        tx = sum(i["itms"][0]["itm_det"]["txval"] for party in body["b2b"] for i in party["inv"]) + sum(r["txval"] for r in body["b2cs"]) \
            + sum(i["val"] for g in body["exp"] for i in g["inv"])
        if tx:
            body["hsn"]["data"].append({"num": 1, "hsn_sc": "52081190", "desc": "Cotton fabric", "uqc": "MTR", "qty": round(tx / 120, 2), "txval": round(tx, 2), "rt": 18,
                                        "iamt": 0, "camt": 0, "samt": 0, "csamt": 0})
    for p, body in g1.items():
        json.dump(body, open(f"{OUT}/GSTR1_{p}.json", "w"))

    # ── PURCHASES ────────────────────────────────────────────────────────────────
    LEDGERS = [("Purchase of raw material", "52051200", "Cotton yarn", 12, 0.55), ("Rent", "997212", "Office rent", 18, 0.08),
               ("Professional fees", "998221", "Audit and consultancy", 18, 0.06), ("Freight inward", "996511", "Transport of goods", 5, 0.06),
               ("Computer purchase", "84713010", "Laptop", 18, 0.04), ("Staff welfare - food", "996331", "Lunch and refreshments", 5, 0.03),
               ("Car insurance", "997134", "Motor car insurance", 18, 0.02), ("Repairs and maintenance", "998719", "Machine repair", 18, 0.06),
               ("Stores and spares", "84849000", "Spare parts", 18, 0.1)]
    purch = []
    for k in range(250):
        led = random.choices(LEDGERS, weights=[l[4] for l in LEDGERS])[0]
        sup = random.choice(SUPPLIERS)
        d = rand_day(FY_START, date(2026, 2, 28))
        tx = round(random.uniform(5000, 250000), 2)
        i, c, s = tax(tx, led[3], not sup.startswith("24"))
        pay = d + timedelta(days=random.randint(10, 90))
        purch.append(dict(no=f"S{random.randint(1, 9)}/{k + 1:05d}", date=d, gstin=sup, ledger=led[0], hsn=led[1], desc=led[2], rate=led[3], tx=tx, i=i, c=c, s=s,
                          rcm=False, pay=pay, period=fp(d), doc="INV"))
    # RCM: advocate (unregistered) and GTA (registered)
    for k in range(3):
        d = rand_day()
        tx = 50000.0
        i, c, s = tax(tx, 18, False)
        purch.append(dict(no=f"ADV/{k + 1}", date=d, gstin="", ledger="Legal fees (advocate)", hsn="998212", desc="Legal services", rate=18, tx=tx, i=i, c=c, s=s,
                          rcm=True, pay=d + timedelta(days=15), period=fp(d), doc="INV"))
    for k in range(2):
        d = rand_day()
        tx = 80000.0
        i, c, s = tax(tx, 5, False)
        purch.append(dict(no=f"GTA/{k + 1}", date=d, gstin="24AAGTA1111R1Z5", ledger="Freight outward (GTA)", hsn="996511", desc="Goods transport agency", rate=5,
                          tx=tx, i=i, c=c, s=s, rcm=True, pay=d + timedelta(days=15), period=fp(d), doc="INV"))
    dom = [x for x in purch if not x["rcm"]]
    r37 = dom[10:13]
    for x in r37:                                # paid after 200+ days / never paid
        x["date"] = date(2025, 6, 10)
        x["period"] = "062025"
        x["pay"] = None
        x["outstanding"] = round(x["tx"] + x["i"] + x["c"] + x["s"], 2)
    p_books_only = dom[20:24]                    # supplier never uploaded
    p_mismatch = dom[30:32]                      # supplier uploaded a different value
    next_fy = dom[40:43]                         # dated Feb 2026, uploaded in Apr/May 2026 2B, claimed in April 2026 3B
    for x in next_fy:
        x["date"] = date(2026, 2, 20)
        x["period"] = "042026"
    prior = dict(no="OLD/2425/77", date=date(2025, 3, 25), gstin=SUPPLIERS[1], ledger="Purchase of raw material", hsn="52051200", desc="Cotton yarn",
                 rate=12, tx=100000.0, i=0.0, c=6000.0, s=6000.0, rcm=False, pay=date(2025, 4, 20), period="042025", doc="INV")
    purch.append(prior)
    assets = [x for x in dom if x["ledger"] == "Computer purchase"]

    g2 = {}


    def g2_body(p):
        return g2.setdefault(p, {"data": {"gstin": GSTIN, "rtnprd": p, "docdata": {"b2b": [], "cdnr": [], "impg": []}}})


    for x in purch:
        if x["rcm"] or x in p_books_only:
            continue
        p = fp(x["date"]) if x not in next_fy else random.choice(["042026", "052026"])
        if x is prior:
            p = "042025"
        body = g2_body(p)["data"]["docdata"]
        party = next((q for q in body["b2b"] if q["ctin"] == x["gstin"]), None)
        if not party:
            party = {"ctin": x["gstin"], "trdnm": f"Supplier {x['gstin'][5:9]}", "inv": []}
            body["b2b"].append(party)
        tx = x["tx"] + 2000 if x in p_mismatch else x["tx"]
        i, c, s = tax(tx, x["rate"], not x["gstin"].startswith("24"))
        party["inv"].append({"inum": x["no"], "dt": x["date"].strftime("%d-%m-%Y"), "val": round(tx + i + c + s, 2), "pos": "24", "rev": "N", "itcavl": "Y",
                             "items": [{"num": 1, "rt": x["rate"], "txval": tx, "igst": i, "cgst": c, "sgst": s, "cess": 0}]})
    not_in_books = []
    for k in range(3):
        d = rand_day(FY_START, date(2026, 2, 28))
        tx = 30000.0
        i, c, s = tax(tx, 18, False)
        rec = dict(no=f"MISS/{k + 1}", date=d, gstin=SUPPLIERS[2], tx=tx, i=i, c=c, s=s)
        not_in_books.append(rec)
        body = g2_body(fp(d))["data"]["docdata"]
        party = next((q for q in body["b2b"] if q["ctin"] == SUPPLIERS[2]), None) or {"ctin": SUPPLIERS[2], "trdnm": "Supplier", "inv": []}
        if party not in body["b2b"]:
            body["b2b"].append(party)
        party["inv"].append({"inum": rec["no"], "dt": d.strftime("%d-%m-%Y"), "val": tx + c + s, "pos": "24", "rev": "N", "itcavl": "Y",
                             "items": [{"num": 1, "rt": 18, "txval": tx, "igst": 0, "cgst": c, "sgst": s, "cess": 0}]})
    for p, body in g2.items():
        json.dump(body, open(f"{OUT}/GSTR2B_{p}.json", "w"))

    # ── GSTR-3B (with payment details) ───────────────────────────────────────────
    months = []
    dd = FY_START
    while dd <= FY_END:
        months.append(fp(dd))
        dd = date(dd.year + (dd.month == 12), dd.month % 12 + 1, 1)
    short_month = "092025"
    for p in months:
        body = g1.get(p, {})
        out = {"txval": 0.0, "iamt": 0.0, "camt": 0.0, "samt": 0.0, "csamt": 0.0}
        for party in body.get("b2b", []):
            for inv in party["inv"]:
                d_ = inv["itms"][0]["itm_det"]
                for k_ in ("txval", "iamt", "camt", "samt"):
                    out[k_] += d_[k_]
        for r in body.get("b2cs", []):
            for k_ in ("txval", "iamt", "camt", "samt"):
                out[k_] += r[k_]
        for party in body.get("cdnr", []):
            for nt in party["nt"]:
                d_ = nt["itms"][0]["itm_det"]
                for k_ in ("txval", "iamt", "camt", "samt"):
                    out[k_] -= d_[k_]
        if p == short_month:
            out["camt"] -= 12500
            out["samt"] -= 12500
        zero = {"txval": sum(i["val"] for g in body.get("exp", []) for i in g["inv"]), "iamt": 0, "camt": 0, "samt": 0, "csamt": 0}
        rcm = [x for x in purch if x["rcm"] and fp(x["date"]) == p]
        rev = {"txval": sum(x["tx"] for x in rcm), "iamt": sum(x["i"] for x in rcm), "camt": sum(x["c"] for x in rcm), "samt": sum(x["s"] for x in rcm), "csamt": 0}
        claimed = [x for x in purch if not x["rcm"] and x["period"] == p]
        oth = {"iamt": sum(x["i"] for x in claimed), "camt": sum(x["c"] for x in claimed), "samt": sum(x["s"] for x in claimed), "csamt": 0}
        isrc = {"iamt": rev["iamt"], "camt": rev["camt"], "samt": rev["samt"], "csamt": 0}
        liab = {k_: out[k_] + rev[k_] for k_ in ("iamt", "camt", "samt")}
        itc_total = {k_: oth[k_] + isrc[k_] for k_ in ("iamt", "camt", "samt")}
        # pay with ITC up to available, rest cash (simplified same-head)
        pditc = {"i_pdi": min(liab["iamt"], itc_total["iamt"]), "c_pdc": min(liab["camt"], itc_total["camt"]), "s_pds": min(liab["samt"], itc_total["samt"]),
                 "i_pdc": 0, "i_pds": 0, "c_pdi": 0, "s_pdi": 0, "cs_pdcs": 0}
        cash = {"ipd": round(liab["iamt"] - pditc["i_pdi"], 2), "cpd": round(liab["camt"] - pditc["c_pdc"], 2), "spd": round(liab["samt"] - pditc["s_pds"], 2), "cspd": 0}
        json.dump({"gstin": GSTIN, "ret_period": p,
                   "sup_details": {"osup_det": {k_: round(v, 2) for k_, v in out.items()}, "osup_zero": zero,
                                   "osup_nil_exmp": {"txval": sum(r["expt_amt"] for r in body.get("nil", {}).get("inv", []))}, "isup_rev": rev, "osup_nongst": {"txval": 0}},
                   "itc_elg": {"itc_avl": [{"ty": "IMPG", "iamt": 0, "csamt": 0}, {"ty": "IMPS", "iamt": 0, "csamt": 0}, {"ty": "ISRC", **isrc},
                                           {"ty": "ISD", "iamt": 0, "camt": 0, "samt": 0, "csamt": 0}, {"ty": "OTH", **oth}],
                               "itc_rev": [{"ty": "RUL", "iamt": 0, "camt": 0, "samt": 0, "csamt": 0}, {"ty": "OTH", "iamt": 0, "camt": 0, "samt": 0, "csamt": 0}],
                               "itc_net": {}, "itc_inelg": []},
                   "tx_pmt": {"pdcash": [{**cash}], "pditc": pditc}},
                  open(f"{OUT}/GSTR3B_{p}.json", "w"))

    # ── registers ────────────────────────────────────────────────────────────────
    wb = Workbook(); ws = wb.active; ws.title = "Sales Register"
    ws.append(["Sales Register — FY 2025-26"]); ws.append([])
    ws.append(["Date", "Voucher Type", "Invoice No", "Party Name", "GSTIN/UIN of Recipient", "HSN/SAC", "Rate", "Taxable Value", "IGST", "CGST", "SGST", "Cess", "Invoice Value", "Type"])
    for x in sales:
        typ = {"B2B": "Taxable", "B2C": "Taxable", "EXPWOP": "Export without payment (LUT)", "SEZWP": "SEZ with payment", "EXEMPT": "Exempt"}[x["cat"]]
        ws.append([x["date"].strftime("%d-%b-%Y"), "Credit Note" if x["doc"] == "CN" else "Sales", x["no"], f"Customer {x['gstin'][5:9] or 'Retail'}", x["gstin"],
                   x["hsn"], x["rate"], -x["tx"] if x["doc"] == "CN" else x["tx"], x["i"], x["c"], x["s"], 0, round(x["tx"] + x["i"] + x["c"] + x["s"], 2), typ])
    wb.save(f"{OUT}/Sales_Register_FY2025-26.xlsx")
    wb = Workbook(); ws = wb.active; ws.title = "Purchase Register"
    ws.append(["Date", "Supplier Invoice No", "Supplier Name", "GSTIN of Supplier", "Ledger", "Description", "HSN/SAC", "Rate", "Taxable Value", "IGST", "CGST", "SGST", "Cess",
               "Reverse Charge", "Return Period", "Payment Date", "Outstanding Amount"])
    for x in purch:
        ws.append([x["date"].strftime("%d/%m/%Y"), x["no"], f"Supplier {x['gstin'][5:9] or 'Advocate'}", x["gstin"], x["ledger"], x["desc"], x["hsn"], x["rate"], x["tx"],
                   x["i"], x["c"], x["s"], 0, "Yes" if x["rcm"] else "No", f"{x['period'][:2]}-{x['period'][2:]}",
                   x["pay"].strftime("%d/%m/%Y") if x.get("pay") else "", x.get("outstanding", 0)])
    wb.save(f"{OUT}/Purchase_Register_FY2025-26.xlsx")
    wb = Workbook(); ws = wb.active; ws.title = "Fixed Assets"
    ws.append(["Asset Description", "Supplier", "Invoice No", "Date of Purchase", "Cost", "Depreciation"])
    for x in assets:
        ws.append([x["desc"], x["gstin"], x["no"], x["date"].strftime("%d-%m-%Y"), x["tx"], round(x["tx"] * 0.4, 2)])
    wb.save(f"{OUT}/Fixed_Asset_Register.xlsx")

    sales_net = sum((-1 if x["doc"] == "CN" else 1) * x["tx"] for x in sales)
    unbilled_close, adv_close, fx_gain = 450000.0, 275000.0, 38000.0
    wb = Workbook(); ws = wb.active; ws.title = "Trial Balance"
    ws.append(["Trial Balance as at 31-Mar-2026"]); ws.append(["Particulars", "Group", "Debit", "Credit"])
    ws.append(["Sales - Domestic", "Sales Accounts", 0, round(sales_net - sum(x["tx"] for x in sales if x["cat"] == "EXPWOP"), 2)])
    ws.append(["Sales - Export", "Sales Accounts", 0, round(sum(x["tx"] for x in sales if x["cat"] == "EXPWOP"), 2)])
    ws.append(["Unbilled revenue", "Current Assets", unbilled_close, 0])
    ws.append(["Advance from customers", "Current Liabilities", 0, adv_close])
    ws.append(["Foreign exchange gain", "Indirect Incomes", 0, fx_gain])
    ws.append(["Purchase of raw material", "Purchase Accounts", round(sum(x["tx"] for x in purch if x["ledger"] == "Purchase of raw material"), 2), 0])
    wb.save(f"{OUT}/Trial_Balance_31Mar2026.xlsx")

    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas
    rev_ops = sales_net + unbilled_close
    cv = canvas.Canvas(f"{OUT}/Audited_Financial_Statements_FY2025-26.pdf", pagesize=A4)
    lines = ["ALPHA TEXTILES PRIVATE LIMITED", "Statement of Profit and Loss for the year ended 31 March 2026", "(All amounts in Rs. lakhs)",
             "", "Particulars                                   Note   2025-26     2024-25",
             f"Revenue from operations                         18    {rev_ops / 1e5:,.2f}    1,950.40",
             f"Other income                                    19    {fx_gain / 1e5:,.2f}       2.15", f"Total income                                        {(rev_ops + fx_gain) / 1e5:,.2f}    1,952.55",
             "", "Independent Auditor's Report attached."]
    y = 800
    for ln in lines:
        cv.drawString(40, y, ln); y -= 18
    cv.save()

    E.update({
        "gstin": GSTIN, "fy": "2025-26",
        "books_only_out": [x["no"] for x in books_only], "portal_only_out": [x["no"] for x in portal_only],
        "mismatch_out": [x["no"] for x in mismatch], "spill_out": [x["no"] for x in spill], "cn_spill": cn_spill["no"],
        "fuzzy_count": len(fuzzy), "short_month": short_month, "short_tax": 25000.0,
        "books_only_in": [x["no"] for x in p_books_only], "mismatch_in": [x["no"] for x in p_mismatch], "not_in_books": [x["no"] for x in not_in_books],
        "next_fy": [x["no"] for x in next_fy], "prior": prior["no"], "prior_itc": 12000.0, "r37": [x["no"] for x in r37],
        "r37_tax": round(sum(x["i"] + x["c"] + x["s"] for x in r37), 2),
        "blocked_tax": round(sum(x["i"] + x["c"] + x["s"] for x in purch if x["ledger"] in ("Staff welfare - food", "Car insurance")), 2),
        "rcm_tax": round(sum(x["i"] + x["c"] + x["s"] for x in purch if x["rcm"]), 2),
        "capital_tax": round(sum(x["i"] + x["c"] + x["s"] for x in purch if x["ledger"] == "Computer purchase" and x["date"] >= FY_START), 2),
        "rev_ops": round(rev_ops, 2), "unbilled_close": unbilled_close, "adv_close": adv_close, "fx_gain": fx_gain,
        "exempt": round(sum(x["tx"] for x in sales if x["cat"] == "EXEMPT"), 2),
        "export_wop": round(sum(x["tx"] for x in sales if x["cat"] == "EXPWOP"), 2),
        "g1_b2b_fy_tx": round(sum(i["itms"][0]["itm_det"]["txval"] for p, b in g1.items() if p in months for party in b["b2b"] for i in party["inv"] if i["inv_typ"] == "R"), 2),
        "itc_3b_total": None,
    })
    return json.loads(json.dumps(E, default=str))

