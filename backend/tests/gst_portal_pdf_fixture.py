"""Synthetic GST-portal files for the PDF / Excel / archive readers: GSTR-1 and GSTR-3B PDFs in the portal's ruled
layout (with the "FILED" watermark) and in a plain text layout, and a GSTR-2B Excel workbook with the portal's
two-row headers. All figures are made up."""
from __future__ import annotations

import json
from typing import Dict, List, Optional, Sequence

GSTIN = "24AAACX1234B1Z2"
NAME = "ALPHA TEXTILES PRIVATE LIMITED"
MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"]


def inr(v: Optional[float]) -> str:
    """Indian grouping: 6051664.91 -> 60,51,664.91 ; None -> ''."""
    if v is None:
        return ""
    neg = v < 0
    whole, frac = f"{abs(v):.2f}".split(".")
    if len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        whole = ",".join(groups + [tail])
    return f"{'-' if neg else ''}{whole}.{frac}"


def plain(v: Optional[float]) -> str:
    return "-" if v is None else f"{v:.2f}"


# ── drawing helpers ──────────────────────────────────────────────────────────


def _doc(path: str, story: list, watermark: bool) -> None:
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.platypus import SimpleDocTemplate

    def mark(canvas, _doc):
        if not watermark:
            return
        canvas.saveState()
        canvas.setFont("Helvetica-Bold", 130)
        canvas.setFillGray(0.85)
        for i, ch in enumerate("FILED"):
            canvas.drawString(70 + i * 140, 220, ch)
        canvas.restoreState()

    SimpleDocTemplate(path, pagesize=landscape(A4), leftMargin=24, rightMargin=24, topMargin=24, bottomMargin=24).build(
        story, onFirstPage=mark, onLaterPages=mark)


def _table(rows: List[List[str]], widths: Sequence[float], spans: Sequence[int] = ()):
    from reportlab.lib import colors
    from reportlab.platypus import Table, TableStyle

    t = Table(rows, colWidths=list(widths), repeatRows=0)
    style = [("GRID", (0, 0), (-1, -1), 0.5, colors.black), ("FONT", (0, 0), (-1, -1), "Helvetica", 7),
             ("VALIGN", (0, 0), (-1, -1), "MIDDLE")]
    for r in spans:
        style.append(("SPAN", (0, r), (-1, r)))
    t.setStyle(TableStyle(style))
    return t


def _para(text: str, size: int = 9):
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.platypus import Paragraph

    return Paragraph(text, ParagraphStyle("p", fontName="Helvetica", fontSize=size, leading=size + 3))


def _text_pdf(path: str, lines: List[str], watermark: bool) -> None:
    """A text-only layout (no ruled tables), like a portal page printed to PDF from a browser."""
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.pdfgen import canvas

    c = canvas.Canvas(path, pagesize=landscape(A4))
    w, h = landscape(A4)
    y = h - 30
    for line in lines:
        if y < 30:
            c.showPage()
            y = h - 30
        c.setFont("Helvetica", 8)
        c.drawString(24, y, line)
        y -= 12
    if watermark:
        c.setFont("Helvetica-Bold", 130)
        c.setFillGray(0.85)
        for i, ch in enumerate("FILED"):
            c.drawString(70 + i * 140, 220, ch)
    c.save()


# ── GSTR-1 ───────────────────────────────────────────────────────────────────

G1_HEAD = ["Description", "No. of records", "Document Type", "Value (Rs.)", "Integrated Tax (Rs.)", "Central Tax (Rs.)",
           "State/UT Tax (Rs.)", "Cess (Rs.)"]


def gstr1_rows(d: Dict[str, Sequence[float]]) -> List[List[str]]:
    """Portal GSTR-1 summary rows. *d* maps a table to [value, igst, cgst, sgst, cess] (missing tables are nil)."""
    z5 = [0.0] * 5

    def five(key, n=0, typ="Invoice", label="Total"):
        v = d.get(key, z5)
        return [label, str(n), typ, inr(v[0]), inr(v[1]), inr(v[2]), inr(v[3]), inr(v[4])]

    def three(key, n=0, typ="Invoice", label="Total"):
        v = d.get(key, z5)
        return [label, str(n), typ, inr(v[0]), inr(v[1]), "", "", inr(v[4])]

    def one(key, n=0, typ="Invoice", label="Total"):
        v = d.get(key, z5)
        return [label, str(n), typ, inr(v[0]), "", "", "", ""]

    rows = [
        G1_HEAD,
        ["4A - Taxable outward supplies made to registered persons (other than reverse charge supplies) - B2B Regular"] + [""] * 7,
        five("4A", 3),
        ["4B - Taxable outward supplies made to registered persons attracting tax on reverse charge - B2B Reverse charge"] + [""] * 7,
        five("4B"),
        ["5 - Taxable outward inter-state supplies made to unregistered persons (where invoice value is more than Rs. 1 lakh) - B2CL (Large)"] + [""] * 7,
        three("5"),
        ["6A - Exports (with/without payment)"] + [""] * 7,
        three("6A-total"),
        three("EXPWP", label="- EXPWP"),
        one("EXPWOP", label="- EXPWOP"),
        ["6B - Supplies made to SEZ unit or SEZ developer - SEZWP/SEZWOP"] + [""] * 7,
        three("6B-total"),
        three("SEZWP", label="- SEZWP"),
        one("SEZWOP", label="- SEZWOP"),
        ["6C - Deemed Exports - DE"] + [""] * 7,
        five("6C"),
        ["7- Taxable supplies (Net of debit and credit notes) to unregistered persons - B2CS (Others)"] + [""] * 7,
        five("7", 2, "Net Value"),
        ["8 - Nil rated, exempted and non GST outward supplies"] + [""] * 7,
        ["Total", "", "", inr(sum(d.get(k, z5)[0] for k in ("NIL", "EXEMPT", "NONGST"))), "", "", "", ""],
        ["- Nil", "", "", inr(d.get("NIL", z5)[0]), "", "", "", ""],
        ["- Exempted", "", "", inr(d.get("EXEMPT", z5)[0]), "", "", "", ""],
        ["- Non-GST", "", "", inr(d.get("NONGST", z5)[0]), "", "", "", ""],
        ["9A - Amendment to taxable outward supplies made to registered person in returns of earlier tax periods in table 4 - B2B Regular"] + [""] * 7,
        five("9A-amended", 1, label="Amended amount - Total"),
        ["Net differential amount (Amended - Original)", "", "", *[inr(x) for x in d.get("9A", z5)]],
        ["9B - Credit/Debit Notes (Registered) - CDNR"] + [""] * 7,
        five("9B", 2, "Note", label="Total - Net off debit/credit notes (Debit notes - Credit notes)"),
        ["Credit / Debit notes issued to registered person for taxable outward supplies in table 4 other than table 6 - B2B Regular"] + [""] * 7,
        five("9B", 2, "Note", label="Net Total (Debit notes - Credit notes)"),
        ["Credit / Debit notes issued to registered person for taxable outward supplies in table 4 other than table 6 - B2B Reverse charge"] + [""] * 7,
        five("9B-RCM", 0, "Note", label="Net Total (Debit notes - Credit notes)"),
        ["9B - Credit/Debit Notes (Unregistered) - CDNUR"] + [""] * 7,
        three("9B-UR", 0, "Note", label="Total - Net off debit/credit notes (Debit notes - Credit notes)"),
        three("9B-UR", 0, "Note", label="- B2CL"),
        ["11A(1), 11A(2) - Advances received for which invoice has not been issued"] + [""] * 7,
        five("11A", 0, "Net Value"),
        ["11B(1), 11B(2) - Advance amount received in earlier tax period and adjusted against the supplies"] + [""] * 7,
        five("11B", 0, "Net Value"),
        ["12 - HSN-wise summary of outward supplies"] + [""] * 7,
        five("12", 4, "NA"),
        ["14 - Supplies made through E-Commerce Operators"] + [""] * 7,
        five("14", 0, "Net Value"),
        five("14a", 0, "Net Value", label="(a) Liable to collect tax u/s 52"),
        five("14b", 0, "Net Value", label="(b) Liable to pay tax u/s 9(5)"),
    ]
    liab = [0.0] * 5
    for k, sgn in (("4A", 1), ("5", 1), ("EXPWP", 1), ("SEZWP", 1), ("6C", 1), ("7", 1), ("9A", 1), ("9B", 1), ("9B-UR", 1), ("11A", 1), ("11B", -1)):
        for i, x in enumerate(d.get(k, z5)):
            liab[i] += sgn * x
    rows.append(["Total Liability (Outward supplies other than Reverse charge)", "", "", *[inr(round(x, 2)) for x in liab]])
    return rows


def make_gstr1_pdf(path: str, month: int, year: int, d: Dict[str, Sequence[float]], layout: str = "ruled",
                   watermark: bool = True, gstin: str = GSTIN) -> None:
    fy = f"{year if month >= 4 else year - 1}-{str((year if month >= 4 else year - 1) + 1)[2:]}"
    head = ["FORM GSTR-1", "[See rule 59(1)]", "Details of outward supplies of goods or services"]
    meta = [["Financial year", fy], ["Tax period", MONTHS[month - 1]]]
    ident = [["1", "GSTIN", "", gstin], ["2", "(a)", "Legal name of the registered person", NAME], ["", "(c)", "ARN", "AA2404257744641"],
             ["", "(d)", "ARN date", f"10/{month % 12 + 1:02d}/{year}"]]
    rows = gstr1_rows(d)
    if layout == "ruled":
        from reportlab.platypus import Spacer

        spans = [i for i, r in enumerate(rows) if r[0] and all(c == "" for c in r[1:]) and r[0][:2].strip()[:1].isdigit()]
        story = [_para(f"<b>{h}</b>") for h in head] + [_table(meta, [120, 120]), Spacer(1, 6), _table(ident, [20, 30, 200, 260]),
                                                         Spacer(1, 6), _table(rows, [300, 50, 55, 75, 75, 75, 75, 60], spans)]
        _doc(path, story, watermark)
    else:
        lines = head + [f"{a} {b}" for a, b in meta] + [" ".join(x for x in r if x) for r in ident] + [" ".join(G1_HEAD)]
        for r in rows[1:]:
            lines.append(" ".join(x for x in r if x != ""))
        _text_pdf(path, lines, watermark)


# ── GSTR-3B ──────────────────────────────────────────────────────────────────


def make_gstr3b_pdf(path: str, month: int, year: int, d: Dict[str, Sequence[Optional[float]]], layout: str = "ruled",
                    pay_format: str = "new", watermark: bool = True, gstin: str = GSTIN) -> None:
    """*d* keys: 3.1a..3.1e ([value, igst, cgst, sgst, cess]), itc1..itc5, rev1, rev2, inelg1, inelg2 ([igst, cgst, sgst, cess]),
    pay_IGST/CGST/SGST/Cess ([payable, itc_igst, itc_cgst, itc_sgst, itc_cess, cash, interest, late_fee]) and rcm_* ([payable])."""
    fy = f"{year if month >= 4 else year - 1}-{str((year if month >= 4 else year - 1) + 1)[2:]}"
    z5, z4 = [0.0] * 5, [0.0] * 4
    p5 = lambda k: [plain(x) for x in d.get(k, z5)]  # noqa: E731
    p4 = lambda k: [plain(x) for x in d.get(k, z4)]  # noqa: E731
    t31 = [["Nature of Supplies", "Total Taxable Value", "Integrated Tax", "Central Tax", "State/UT Tax", "Cess"],
           ["(a) Outward taxable supplies (other than zero rated, nil rated and exempted)", *p5("3.1a")],
           ["(b) Outward taxable supplies (zero rated)", *p5("3.1b")[:2], "-", "-", p5("3.1b")[4]],
           ["(c ) Other outward supplies (nil rated, exempted)", p5("3.1c")[0], "-", "-", "-", "-"],
           ["(d) Inward supplies (liable to reverse charge)", *p5("3.1d")],
           ["(e) Non-GST outward supplies", p5("3.1e")[0], "-", "-", "-", "-"]]
    t4 = [["Details", "Integrated Tax", "Central Tax", "State/UT Tax", "Cess"],
          ["A. ITC Available (whether in full or part)", "", "", "", ""],
          ["(1) Import of goods", *p4("itc1")], ["(2) Import of services", *p4("itc2")],
          ["(3) Inward supplies liable to reverse charge (other than 1 & 2 above)", *p4("itc3")],
          ["(4) Inward supplies from ISD", *p4("itc4")], ["(5) All other ITC", *p4("itc5")],
          ["B. ITC Reversed", "", "", "", ""],
          ["(1) As per rules 38, 42 & 43 of CGST Rules and section 17(5)", *p4("rev1")], ["(2) Others", *p4("rev2")]]
    net = [sum((d.get(f"itc{i}", z4)[j] or 0) for i in range(1, 6)) - (d.get("rev1", z4)[j] or 0) - (d.get("rev2", z4)[j] or 0) for j in range(4)]
    t4 += [["C. Net ITC available (A-B)", *[plain(x) for x in net]], ["D. Other Details", *p4("inelg_total")],
           ["(1) ITC reclaimed which was reversed under Table 4(B)(2) in earlier tax period", *p4("inelg1")],
           ["(2) Ineligible ITC under section 16(4) & ITC restricted due to PoS rules", *p4("inelg2")]]
    t5 = [["Nature of Supplies", "Inter- State supplies", "Intra- State supplies"],
          ["From a supplier under composition scheme, Exempt, Nil rated supply", "0.00", "0.00"], ["Non GST supply", "0.00", "0.00"]]
    t51 = [["Details", "Integrated Tax", "Central Tax", "State/UT Tax", "Cess"], ["System computed Interest", "-", "-", "-", "-"],
           ["Interest Paid", "0.00", "0.00", "0.00", "0.00"], ["Late fee", "-", "0.00", "0.00", "-"]]

    def pay_row(head, v, rcm=False):
        if rcm:
            pay, cash = v[0], v[0]
            return [head, plain(pay), "0.00", plain(pay), "-", "-", "-", "-", plain(cash), "-", "-"] if pay_format == "new" else \
                [head, plain(pay), "-", "-", "-", "-", plain(cash), "-", "-"]
        payable, pi, pc, ps, pcs, cash, intr, lf = v
        if pay_format == "new":
            return [head, plain(payable), "0.00", plain(payable), plain(pi), plain(pc), plain(ps), plain(pcs), plain(cash), plain(intr), plain(lf)]
        return [head, plain(payable), plain(pi), plain(pc), plain(ps), plain(pcs), plain(cash), plain(intr), plain(lf)]

    ncols = 11 if pay_format == "new" else 9
    t61 = [["Description", "Tax Payable", *(["Adjustment of negative liability", "Net Tax Payable"] if pay_format == "new" else []),
            "Integrated Tax", "Central Tax", "State/UT Tax", "Cess", "Tax paid in cash", "Interest paid in cash", "Late fee paid in cash"],
           ["(A) Other than reverse charge"] + [""] * (ncols - 1)]
    zero8 = [0.0, None, None, None, None, 0.0, 0.0, None]
    for head in ("Integrated Tax", "Central Tax", "State/UT Tax", "Cess"):
        t61.append(pay_row(head, d.get(f"pay_{head.split()[0].split('/')[0]}", zero8)))
    t61.append(["(B) Reverse charge and supplies made u/s 9(5)"] + [""] * (ncols - 1))
    for head in ("Integrated Tax", "Central Tax", "State/UT Tax", "Cess"):
        t61.append(pay_row(head, d.get(f"rcm_{head.split()[0].split('/')[0]}", [0.0]), rcm=True))
    head_lines = ["Form GSTR-3B", "[See rule 61(5)]"]
    meta = [["Year", fy], ["Period", MONTHS[month - 1]]]
    ident = [["1. GSTIN", gstin], ["2(a). Legal name of the registered person", NAME], ["2(c). ARN", "AB2404252146759"],
             ["2(d). Date of ARN", f"16-{month % 12 + 1:02d}-{year}"]]
    if layout == "ruled":
        from reportlab.platypus import Spacer

        story = [_para(f"<b>{h}</b>") for h in head_lines] + [
            _table(meta, [80, 80]), Spacer(1, 4), _table(ident, [220, 260]), Spacer(1, 4),
            _para("3.1 Details of Outward supplies and inward supplies liable to reverse charge"), _table(t31, [330, 80, 70, 70, 70, 60]),
            Spacer(1, 4), _para("4. Eligible ITC"), _table(t4, [380, 80, 80, 80, 60]), Spacer(1, 4),
            _para("5 Values of exempt, nil-rated and non-GST inward supplies"), _table(t5, [380, 120, 120]), Spacer(1, 4),
            _para("5.1 Interest and Late fee for previous tax period"), _table(t51, [200, 80, 80, 80, 60]), Spacer(1, 4),
            _para("6.1 Payment of tax"), _table(t61, [130] + [62] * (ncols - 1))]
        _doc(path, story, watermark)
    else:
        lines = head_lines + [f"{a} {b}" for a, b in meta] + [f"{a} {b}" for a, b in ident]
        for title, tb in (("3.1 Details of Outward supplies", t31), ("4. Eligible ITC", t4), ("5 Values of exempt", t5),
                          ("5.1 Interest and Late fee", t51), ("6.1 Payment of tax", t61)):
            lines.append(title)
            lines.extend(" ".join(x for x in r if x != "") for r in tb)
        _text_pdf(path, lines, watermark)


# ── GSTR-2B Excel / JSON ─────────────────────────────────────────────────────


def make_gstr2b_excel(path: str, month: int, year: int, b2b: List[dict], b2ba: List[dict] = (), cdnr: List[dict] = (),
                      gstin: str = GSTIN) -> None:
    """Portal layout: title rows, a two-row header (merged groups) and one row per document."""
    from openpyxl import Workbook

    fy = f"{year if month >= 4 else year - 1}-{str((year if month >= 4 else year - 1) + 1)[2:]}"
    wb = Workbook()
    rm = wb.active
    rm.title = "Read me"
    for r in (["Goods and Services Tax  - GSTR-2B"], [], [], ["Financial Year", fy], ["Tax Period", MONTHS[month - 1]],
              ["GSTIN", gstin], ["Legal Name", NAME]):
        rm.append(r)
    ws = wb.create_sheet("ITC Available")
    ws.append(["FORM GSTR-2B"])
    ws = wb.create_sheet("B2B")
    for r in (["Goods and Services Tax  - GSTR-2B"], [], [], ["Taxable inward supplies received from registered persons"]):
        ws.append(r)
    ws.append(["GSTIN of supplier", "Trade/Legal name", "Invoice Details", None, None, None, "Place of supply",
               "Supply Attract Reverse Charge", "Taxable Value (₹)", "Tax Amount", None, None, None, "GSTR-1/IFF/GSTR-5 Period",
               "GSTR-1/IFF/GSTR-5 Filing Date", "ITC Availability", "Reason", "Applicable % of Tax Rate"])
    ws.append([None, None, "Invoice number", "Invoice type", "Invoice Date", "Invoice Value(₹)", None, None, None,
               "Integrated Tax(₹)", "Central Tax(₹)", "State/UT Tax(₹)", "Cess(₹)"])
    for i in b2b:
        tax = i["iamt"] + i["camt"] + i["samt"]
        ws.append([i["gstin"], i["name"], i["inv"], "Regular", i["date"], i["txval"] + tax, "Gujarat", i.get("rcm", "No"), i["txval"],
                   i["iamt"], i["camt"], i["samt"], 0, f"{MONTHS[month - 1][:3]}'{str(year)[2:]}", "11/05/2025", i.get("itc", "Yes"), "", "100%"])
    ws = wb.create_sheet("B2BA")
    for r in (["Goods and Services Tax  - GSTR-2B"], [], [], ["Amendments to previously filed invoices by supplier"],
              ["Original Details", None, "Revised Details"]):
        ws.append(r)
    ws.append(["Invoice number", "Invoice Date", "GSTIN of supplier", "Trade/Legal name", "Invoice Details", None, None, None,
               "Place of supply", "Supply Attract Reverse Charge", "Taxable Value (₹)", "Tax Amount", None, None, None,
               "GSTR-1/IFF/GSTR-5 Period", "GSTR-1/IFF/GSTR-5 Filing Date", "ITC Availability", "Reason", "Applicable % of Tax Rate"])
    ws.append([None, None, None, None, "Invoice number", "Invoice type", "Invoice Date", "Invoice Value(₹)", None, None, None,
               "Integrated Tax(₹)", "Central Tax(₹)", "State/UT Tax(₹)", "Cess(₹)"])
    for i in b2ba:
        tax = i["iamt"] + i["camt"] + i["samt"]
        ws.append([i["orig_inv"], i["date"], i["gstin"], i["name"], i["inv"], "Regular", i["date"], i["txval"] + tax, "Gujarat", "No",
                   i["txval"], i["iamt"], i["camt"], i["samt"], 0, f"{MONTHS[month - 1][:3]}'{str(year)[2:]}", "11/06/2025", "Yes", "", "100%"])
    ws = wb.create_sheet("B2B-CDNR")
    for r in (["Goods and Services Tax  - GSTR-2B"], [], [], ["Debit/Credit notes (Original)"]):
        ws.append(r)
    ws.append(["GSTIN of supplier", "Trade/Legal name", "Credit note/Debit note details", None, None, None, None, "Place of supply",
               "Supply Attract Reverse Charge", "Taxable Value (₹)", "Tax Amount", None, None, None,
               "Whether ITC to be reduced (Taxpayer's Input)", "Amount declared by taxpayer for ITC reduction", None, None, None,
               "Remarks", "GSTR-1/IFF/GSTR-5 Period", "GSTR-1/IFF/GSTR-5 Filing Date", "ITC Availability"])
    ws.append([None, None, "Note number", "Note type", "Note Supply type", "Note date", "Note Value (₹)", None, None, None,
               "Integrated Tax(₹)", "Central Tax(₹)", "State/UT Tax(₹)", "Cess(₹)", None,
               "Integrated Tax(₹)", "Central Tax(₹)", "State/UT Tax(₹)", "Cess(₹)"])
    for n in cdnr:
        ws.append([n["gstin"], n["name"], n["inv"], "Credit Note", "Regular", n["date"], n["txval"] * 1.18, "Gujarat", "No", n["txval"],
                   n["iamt"], n["camt"], n["samt"], 0, "NA", 999, 999, 999, 999, "No remarks", "May'25", "10/06/2025", "Yes"])
    for name in ("ISD", "IMPG"):
        s = wb.create_sheet(name)
        s.append(["Goods and Services Tax  - GSTR-2B"])
    wb.save(path)


def gstr2b_json(month: int, year: int, b2b: List[dict], b2ba: List[dict] = (), cdnr: List[dict] = (), gstin: str = GSTIN) -> bytes:
    def inv(i, amended=False):
        out = {"inum": i["inv"], "dt": i["date"].replace("/", "-"), "val": i["txval"] + i["iamt"] + i["camt"] + i["samt"],
               "pos": "24", "rev": "Y" if i.get("rcm") == "Yes" else "N", "itcavl": "N" if i.get("itc") == "No" else "Y",
               "txval": i["txval"], "igst": i["iamt"], "cgst": i["camt"], "sgst": i["samt"], "cess": 0}
        if amended:
            out["oinum"] = i["orig_inv"]
        return out

    def by_party(items, amended=False):
        parties: Dict[str, dict] = {}
        for i in items:
            parties.setdefault(i["gstin"], {"ctin": i["gstin"], "trdnm": i["name"], "inv": []})["inv"].append(inv(i, amended))
        return list(parties.values())

    notes: Dict[str, dict] = {}
    for n in cdnr:
        notes.setdefault(n["gstin"], {"ctin": n["gstin"], "trdnm": n["name"], "nt": []})["nt"].append(
            {"ntnum": n["inv"], "typ": "C", "dt": n["date"].replace("/", "-"), "txval": n["txval"], "igst": n["iamt"], "cgst": n["camt"],
             "sgst": n["samt"], "cess": 0, "itcavl": "Y", "rev": "N"})
    return json.dumps({"data": {"gstin": gstin, "rtnprd": f"{month:02d}{year}", "docdata": {
        "b2b": by_party(b2b), "b2ba": by_party(b2ba, True), "cdnr": list(notes.values())}}}).encode()
