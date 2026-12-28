"""ROC Sphere — Annual Filing assistant: reads the financial statements (Excel), board report and auditor's report (Word),
pulls the key figures, runs Schedule III / Section 134 / audit-report checks, compares the prior-year column with the last
filed AOC-4, and builds an AOC-4 / MGT-7 data sheet to type into the MCA portal.

It is a drafting aid: checks are rules (not legal advice), nothing is sent to MCA, and every flag needs a professional's review.
"""
from __future__ import annotations

import io
import logging
import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import HTMLResponse, StreamingResponse
from pydantic import BaseModel, Field

from backend.live_collection import LiveCollection
from backend.dependencies import check_module_permission, db
from backend.docx_preview import to_html
from backend.page_export import PageIn, has_words, page_file
from backend.models import User
from backend.upload_limits import read_upload
from backend.request_speed import aside

logger = logging.getLogger("roc_annual")
router = APIRouter(prefix="/roc-sphere", tags=["roc-sphere"])
VIEW = check_module_permission("roc_sphere", "view")
EDIT = check_module_permission("roc_sphere", "edit")
COMPANIES = LiveCollection("roc_companies")
MAX_FILE = 15 * 1024 * 1024

# label patterns → key, first match wins (more specific first). Values are taken from the first two numeric cells of the row:
# current year, then previous year.
LINES: List[Tuple[str, str, str]] = [
    ("total_equity_liabilities", r"total\s+equity\s+(and|&)\s+liabilities", "Total equity and liabilities"),
    ("total_assets", r"^total\s+assets", "Total assets"),
    ("revenue", r"revenue\s+from\s+operations|net\s+sales|sale\s+of\s+(products|services)|^turnover", "Revenue from operations"),
    ("other_income", r"^other\s+income", "Other income"),
    ("total_income", r"^total\s+(income|revenue)", "Total income"),
    ("total_expenses", r"^total\s+expenses", "Total expenses"),
    ("pbt", r"profit\s*(/?\s*\(?loss\)?)?\s*before\s+(exceptional|tax)", "Profit before tax"),
    ("tax", r"^total\s+tax\s+expense|^tax\s+expense|^current\s+tax", "Tax expense"),
    ("pat", r"profit\s*(/?\s*\(?loss\)?)?\s*for\s+the\s+(year|period)|profit\s+after\s+tax|net\s+profit", "Profit for the year"),
    ("share_capital", r"^(equity\s+)?share\s+capital", "Share capital"),
    ("reserves", r"reserves\s+(and|&)\s+surplus|^other\s+equity", "Reserves and surplus / other equity"),
    ("borrowings", r"borrowings", "Borrowings"),
    ("trade_payables", r"trade\s+payables", "Trade payables"),
    ("trade_receivables", r"trade\s+receivables", "Trade receivables"),
    ("cash", r"cash\s+(and|&)\s+(cash\s+)?(equivalents|bank)", "Cash and cash equivalents"),
    ("inventories", r"^inventories", "Inventories"),
    ("ppe", r"property,?\s+plant\s+(and|&)\s+equipment|tangible\s+assets", "Property, plant and equipment"),
]
# Schedule III heads that a balance sheet / P&L is expected to show (absence is flagged, not assumed an error)
BS_HEADS = [("share_capital", "Share capital"), ("reserves", "Reserves and surplus / other equity"), ("trade_payables", "Trade payables"),
            ("total_assets", "Total assets"), ("total_equity_liabilities", "Total equity and liabilities")]
PL_HEADS = [("revenue", "Revenue from operations"), ("total_income", "Total income"), ("total_expenses", "Total expenses"), ("pbt", "Profit before tax")]

BOARD_ITEMS = [  # Companies Act 2013, s.134(3) and related contents of the Board's Report
    ("State of the company's affairs", r"state\s+of\s+(the\s+)?company'?s?\s+affairs|review\s+of\s+operations|financial\s+(results|highlights|performance)"),
    ("Amount transferred to reserves", r"transfer(red)?\s+to\s+(the\s+)?reserves?"),
    ("Dividend", r"dividend"),
    ("Material changes after the balance sheet date", r"material\s+changes"),
    ("Conservation of energy, technology absorption, foreign exchange", r"conservation\s+of\s+energy|technology\s+absorption|foreign\s+exchange\s+earnings"),
    ("Directors' Responsibility Statement (s.134(5))", r"directors'?\s+responsibility\s+statement|134\s*\(5\)"),
    ("Number of Board meetings held", r"(number\s+of\s+)?(board\s+)?meetings?\s+of\s+the\s+board|board\s+meetings"),
    ("Auditors and their report", r"statutory\s+auditors?|auditor'?s?\s+report"),
    ("Subsidiaries, associates and joint ventures", r"subsidiar|associate|joint\s+venture"),
    ("Risk management", r"risk\s+management"),
    ("Related party transactions (AOC-2)", r"related\s+party|aoc[-\s]?2"),
    ("Annual return web-link (s.92(3))", r"annual\s+return|92\s*\(3\)"),
    ("Deposits", r"deposits?"),
    ("Loans, guarantees and investments (s.186)", r"section\s+186|loans?,?\s+guarantees?"),
    ("Internal financial controls", r"internal\s+financial\s+controls?"),
    ("Declaration by independent directors", r"independent\s+directors?"),
    ("Corporate social responsibility", r"corporate\s+social\s+responsibility|\bcsr\b"),
    ("Explanation on auditor's qualifications", r"qualification|reservation|adverse\s+remark|emphasis\s+of\s+matter"),
]
AUDIT_ITEMS = [
    ("Opinion paragraph", r"\bopinion\b"),
    ("Basis for opinion", r"basis\s+for\s+(qualified\s+)?opinion"),
    ("Key audit matters", r"key\s+audit\s+matters?"),
    ("Going concern", r"going\s+concern"),
    ("Report on other legal and regulatory requirements", r"other\s+legal\s+and\s+regulatory\s+requirements"),
    ("Companies (Auditor's Report) Order (CARO) annexure", r"caro|companies\s+\(auditor'?s\s+report\)\s+order"),
    ("Internal financial controls report (s.143(3)(i))", r"143\s*\(3\)\s*\(i\)|internal\s+financial\s+controls?\s+over\s+financial\s+reporting"),
    ("Audit trail / books of account software (Rule 11(g))", r"audit\s+trail|rule\s+11\s*\(g\)"),
    ("Section 197 managerial remuneration", r"section\s+197|managerial\s+remuneration"),
    ("Investor Education and Protection Fund transfers", r"investor\s+education|iepf"),
]
NUM = re.compile(r"^\(?-?[\d,]+(\.\d+)?\)?$")


def _num(v: Any) -> Optional[float]:
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return float(v)
    if isinstance(v, str):
        s = v.strip().replace("₹", "").replace(" ", "")
        if s and NUM.match(s):
            val = float(s.strip("()").replace(",", ""))
            return -abs(val) if s.startswith("(") and s.endswith(")") else val
    return None


def read_financials(data: bytes) -> Dict[str, Dict[str, Optional[float]]]:
    """key → {current, previous, label, sheet} from every sheet of the workbook."""
    from openpyxl import load_workbook
    wb = load_workbook(io.BytesIO(data), data_only=True, read_only=True)
    found: Dict[str, Dict[str, Any]] = {}
    for ws in wb.worksheets:
        for row in ws.iter_rows(values_only=True):
            label = next((str(c).strip() for c in row if isinstance(c, str) and c.strip() and _num(c) is None), "")
            if not label:
                continue
            low = re.sub(r"\s+", " ", label.lower()).strip(" :.-")
            low = re.sub(r"^[\divx.()]+\s+", "", low)           # "(a) Share capital", "1. Revenue ..." -> label proper
            nums = [n for n in (_num(c) for c in row) if n is not None]
            if len(nums) >= 3 and float(nums[0]).is_integer() and 0 < abs(nums[0]) < 100:
                nums = nums[1:]                                  # a "Note No." column sits before the amounts
            if not nums:
                continue
            for key, pat, nice in LINES:
                if key in found:
                    continue
                if re.search(pat, low):
                    found[key] = {"label": nice, "source": label[:80], "sheet": ws.title, "current": nums[0],
                                  "previous": nums[1] if len(nums) > 1 else None}
                    break
    return found


def read_docx_text(data: bytes) -> str:
    from docx import Document
    d = Document(io.BytesIO(data))
    parts = [p.text for p in d.paragraphs]
    for t in d.tables:
        for r in t.rows:
            parts.append(" ".join(c.text for c in r.cells))
    return "\n".join(parts)


def checklist(text: str, items: List[Tuple[str, str]]) -> List[Dict[str, Any]]:
    low = (text or "").lower()
    return [{"item": name, "found": bool(re.search(pat, low))} for name, pat in items]


def financial_checks(f: Dict[str, Dict[str, Any]]) -> List[Dict[str, str]]:
    out: List[Dict[str, str]] = []
    g = lambda k, p="current": (f.get(k) or {}).get(p)  # noqa: E731
    for period in ("current", "previous"):
        ta, tel = g("total_assets", period), g("total_equity_liabilities", period)
        yr = "this year" if period == "current" else "last year"
        if ta is not None and tel is not None and abs(ta - tel) > 1:
            out.append({"area": "Balance sheet", "severity": "error", "message": f"Total assets ({ta:,.0f}) and total equity and liabilities ({tel:,.0f}) differ by {abs(ta - tel):,.0f} {yr}."})
        ti, te, pbt = g("total_income", period), g("total_expenses", period), g("pbt", period)
        if None not in (ti, te, pbt) and abs((ti - te) - pbt) > 1:
            out.append({"area": "Profit and loss", "severity": "warning", "message": f"Total income less total expenses ({ti - te:,.0f}) does not equal profit before tax ({pbt:,.0f}) {yr}; exceptional items may explain it."})
        tx, pat = g("tax", period), g("pat", period)
        if None not in (pbt, tx, pat) and abs((pbt - tx) - pat) > 1:
            out.append({"area": "Profit and loss", "severity": "warning", "message": f"Profit before tax less tax ({pbt - tx:,.0f}) does not equal profit for the year ({pat:,.0f}) {yr}."})
        rv, oi = g("revenue", period), g("other_income", period)
        if None not in (rv, oi, ti) and abs((rv + oi) - ti) > 1:
            out.append({"area": "Profit and loss", "severity": "warning", "message": f"Revenue plus other income ({rv + oi:,.0f}) does not equal total income ({ti:,.0f}) {yr}."})
    for k, nice in BS_HEADS:
        if k not in f:
            out.append({"area": "Schedule III", "severity": "warning", "message": f"Balance sheet head not found in the workbook: {nice}."})
    for k, nice in PL_HEADS:
        if k not in f:
            out.append({"area": "Schedule III", "severity": "warning", "message": f"Profit and loss head not found in the workbook: {nice}."})
    if g("previous", "current") is None and "total_assets" in f and f["total_assets"].get("previous") is None:
        out.append({"area": "Schedule III", "severity": "warning", "message": "No previous-year column found: Schedule III needs comparative figures."})
    return out


PRIOR_MAP = {"revenue": "turnover", "total_income": "total_income", "total_expenses": "total_expenses", "pbt": "profit_before_tax",
             "pat": "profit_after_tax", "share_capital": "share_capital", "reserves": "reserves_and_surplus", "total_assets": "balance_sheet_total"}


def prior_year_diffs(f: Dict[str, Dict[str, Any]], filed: Dict[str, Any]) -> List[Dict[str, Any]]:
    """The previous-year column against what was filed last year; a difference needs a stated reason."""
    out = []
    for k, filed_key in PRIOR_MAP.items():
        prev, was = (f.get(k) or {}).get("previous"), _num(filed.get(filed_key))
        if prev is None or was is None:
            continue
        if abs(prev - was) > 1:
            out.append({"key": k, "label": f[k]["label"], "previous_in_statements": prev, "last_filed": was, "difference": prev - was})
    return out


async def _company(company_id: str) -> Dict[str, Any]:
    c = await COMPANIES.find_one({"id": company_id})
    if not c:
        raise HTTPException(404, "Company not found")
    return c


async def _read_upload(f: Optional[UploadFile], exts: Tuple[str, ...]) -> Optional[bytes]:
    if not f or not f.filename:
        return None
    if not f.filename.lower().endswith(exts):
        raise HTTPException(400, f"{f.filename}: use {' or '.join(exts)}")
    raw = await read_upload(f, MAX_FILE)
    if len(raw) > MAX_FILE:
        raise HTTPException(400, f"{f.filename}: larger than 15 MB")
    return raw


@router.post("/companies/{company_id}/annual/analyze")
async def analyze(company_id: str, financials: Optional[UploadFile] = File(None), board_report: Optional[UploadFile] = File(None),
                  auditor_report: Optional[UploadFile] = File(None), current_user: User = Depends(EDIT)):
    company = await _company(company_id)
    fin_raw = await _read_upload(financials, (".xlsx", ".xlsm"))
    board_raw = await _read_upload(board_report, (".docx",))
    aud_raw = await _read_upload(auditor_report, (".docx",))
    if not (fin_raw or board_raw or aud_raw):
        raise HTTPException(400, "Upload at least one file: the financial statements (Excel), the board report or the auditor's report (Word).")
    try:
        figures = (await aside(read_financials, fin_raw)) if fin_raw else {}
        board_txt = (await aside(read_docx_text, board_raw)) if board_raw else ""
        aud_txt = (await aside(read_docx_text, aud_raw)) if aud_raw else ""
    except Exception:
        logger.warning("annual analysis read failed", exc_info=True)
        raise HTTPException(400, "One of the files could not be read. Save it again as .xlsx or .docx and retry.")
    checks = (financial_checks(figures) + schedule3_checks(figures)) if fin_raw else []
    board = checklist(board_txt, BOARD_ITEMS) if board_raw else []
    audit = checklist(aud_txt, AUDIT_ITEMS) if aud_raw else []
    for b in board:
        if not b["found"]:
            checks.append({"area": "Board report", "severity": "warning", "message": f"Not found in the board report: {b['item']}."})
    for a in audit:
        if not a["found"]:
            checks.append({"area": "Auditor's report", "severity": "warning", "message": f"Not found in the auditor's report: {a['item']}."})
    diffs = prior_year_diffs(figures, company.get("financial_data") or {}) if figures else []
    result = {"analyzed_at": datetime.now(timezone.utc).isoformat(), "figures": figures, "ratios": ratios(figures) if figures else [], "checks": checks, "board": board, "audit": audit,
              "prior_year_diffs": diffs, "reasons": (company.get("annual_analysis") or {}).get("reasons", {}),
              "files": {"financials": financials.filename if fin_raw else None, "board_report": board_report.filename if board_raw else None,
                        "auditor_report": auditor_report.filename if aud_raw else None},
              "note": "Rule-based checks to help you review. They are not an audit opinion; verify every flag against the documents."}
    await COMPANIES.update_one({"id": company_id}, {"$set": {"annual_analysis": result}})
    return result


@router.get("/companies/{company_id}/annual")
async def get_analysis(company_id: str, current_user: User = Depends(VIEW)):
    company = await _company(company_id)
    return {"analysis": company.get("annual_analysis")}


class ReasonsIn(BaseModel):
    reasons: Dict[str, str] = Field(default_factory=dict)


@router.put("/companies/{company_id}/annual/reasons")
async def save_reasons(company_id: str, body: ReasonsIn, current_user: User = Depends(EDIT)):
    company = await _company(company_id)
    if not company.get("annual_analysis"):
        raise HTTPException(400, "Run the analysis first.")
    clean = {k[:40]: v.strip()[:300] for k, v in body.reasons.items() if v.strip()}
    await COMPANIES.update_one({"id": company_id}, {"$set": {"annual_analysis.reasons": clean}})
    return {"ok": True, "reasons": clean}


def datasheet_xlsx(company: Dict[str, Any]) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    a = company.get("annual_analysis") or {}
    fig = a.get("figures") or {}
    wb = Workbook()
    head = PatternFill("solid", fgColor="0D3B66")

    def sheet(name, header, rows, first=False):
        ws = wb.active if first else wb.create_sheet()
        ws.title = name
        ws.append(header)
        for c in ws[1]:
            c.font, c.fill = Font(bold=True, color="FFFFFF"), head
        for r in rows:
            ws.append(r)
        for col in ws.columns:
            ws.column_dimensions[col[0].column_letter].width = min(60, max(12, max(len(str(c.value or "")) for c in col[:60]) + 2))
    dirs = company.get("directors") or []
    sheet("Company", ["Field", "Value"], [["Company name", company.get("company_name")], ["CIN", company.get("cin")], ["Registered office", company.get("registered_office_address")],
                                          ["Paid-up capital", company.get("paid_up_capital")], ["Email", company.get("email")]], first=True)
    sheet("AOC-4 financials", ["Item", "Current year", "Previous year", "Reason for change from last filing"],
          [[v["label"], v.get("current"), v.get("previous"), (a.get("reasons") or {}).get(k, "")] for k, v in fig.items()])
    sheet("Directors (MGT-7)", ["Name", "DIN", "Designation"], [[d.get("name"), d.get("din"), d.get("designation")] for d in dirs])
    sheet("Review flags", ["Area", "Severity", "Message"], [[c["area"], c["severity"], c["message"]] for c in a.get("checks") or []])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


@router.get("/companies/{company_id}/annual/datasheet")
async def datasheet(company_id: str, current_user: User = Depends(VIEW)):
    company = await _company(company_id)
    if not company.get("annual_analysis"):
        raise HTTPException(400, "Run the analysis first.")
    return StreamingResponse(io.BytesIO((await aside(datasheet_xlsx, company))), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                             headers={"Content-Disposition": 'attachment; filename="AOC-4-MGT-7-data-sheet.xlsx"'})


def ratios(f: Dict[str, Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Key ratios Schedule III asks a company to disclose, from whatever heads the workbook had. Missing inputs are skipped."""
    def v(k, p):
        return (f.get(k) or {}).get(p)
    out = []
    for period, label in (("current", "This year"), ("previous", "Last year")):
        sc, rs = v("share_capital", period), v("reserves", period)
        nw = sc + rs if sc is not None and rs is not None else None
        rev, pat, ta, br = v("revenue", period), v("pat", period), v("total_assets", period), v("borrowings", period)
        row: Dict[str, Any] = {"period": label, "net_worth": nw}
        if nw:
            row["debt_equity"] = round(br / nw, 2) if br is not None else None
            row["return_on_equity_pct"] = round(pat / nw * 100, 2) if pat is not None else None
        if rev:
            row["net_profit_margin_pct"] = round(pat / rev * 100, 2) if pat is not None else None
            row["receivables_turnover"] = round(rev / v("trade_receivables", period), 2) if v("trade_receivables", period) else None
        if ta and pat is not None:
            row["return_on_assets_pct"] = round(pat / ta * 100, 2)
        out.append({k: x for k, x in row.items() if x is not None})
    return out


def schedule3_checks(f: Dict[str, Dict[str, Any]]) -> List[Dict[str, str]]:
    """Sense checks beyond the arithmetic. Each is a prompt to look, not a finding of error."""
    out: List[Dict[str, str]] = []
    r = ratios(f)
    cur = r[0] if r else {}
    if cur.get("net_worth") is not None and cur["net_worth"] < 0:
        out.append({"area": "Schedule III", "severity": "warning", "message": "Net worth is negative: check going-concern disclosure and Section 174 / 3(1)(ii) implications."})
    if cur.get("debt_equity") is not None and cur["debt_equity"] > 2:
        out.append({"area": "Schedule III", "severity": "warning", "message": f"Debt-equity ratio is {cur['debt_equity']}: disclose the ratio and explain a change of more than 25% from last year."})
    ra, rb = (r[0] if r else {}), (r[1] if len(r) > 1 else {})
    for key, nice in (("debt_equity", "Debt-equity ratio"), ("net_profit_margin_pct", "Net profit margin"), ("return_on_equity_pct", "Return on equity")):
        a, b = ra.get(key), rb.get(key)
        if a is not None and b not in (None, 0) and abs(a - b) / abs(b) > 0.25:
            out.append({"area": "Schedule III", "severity": "warning", "message": f"{nice} moved from {b} to {a} (over 25%): Schedule III needs the reason for a change above 25%."})
    rev, rec = (f.get("revenue") or {}).get("current"), (f.get("trade_receivables") or {}).get("current")
    if rev and rec and rec > rev:
        out.append({"area": "Schedule III", "severity": "warning", "message": "Trade receivables exceed annual revenue: check ageing and provisioning."})
    return out


def board_report_docx(company: Dict[str, Any], a: Dict[str, Any]) -> bytes:
    """A draft Board's Report skeleton following s.134(3). Figures come from the analysis; [bracketed] items must be completed."""
    from docx import Document
    from backend.docx_layout import a4, rows_whole, set_widths
    fig = a.get("figures") or {}
    d = Document()
    width = a4(d.sections[0])
    d.add_heading(f"Board's Report — {company.get('company_name', '')}", 1)
    d.add_paragraph("To the Members,")
    d.add_paragraph(f"Your Directors present the report on the business and operations of the Company together with the audited financial statements for the year ended [31 March 20XX]. CIN: {company.get('cin') or '[CIN]'}.")
    d.add_heading("1. Financial highlights and state of the Company's affairs", 2)
    if fig:
        t = d.add_table(rows=1, cols=3)
        t.style = "Table Grid"
        for i, h in enumerate(("Particulars", "Current year", "Previous year")):
            t.rows[0].cells[i].text = h
        for v in fig.values():
            row = t.add_row().cells
            row[0].text, row[1].text, row[2].text = v["label"], f"{v.get('current'):,.0f}" if v.get("current") is not None else "-", f"{v.get('previous'):,.0f}" if v.get("previous") is not None else "-"
        set_widths(t, [width * 0.5, width * 0.25, width * 0.25])
        rows_whole(t, 1)
    else:
        d.add_paragraph("[Insert financial highlights]")
    d.add_paragraph("[Describe the operations, the state of affairs and the outlook.]")
    sections = [
        ("2. Amount transferred to reserves", "[Amount, if any, proposed to be carried to reserves.]"),
        ("3. Dividend", "[Dividend recommended, or reasons for not recommending one.]"),
        ("4. Material changes and commitments after the balance sheet date", "[None / details.]"),
        ("5. Conservation of energy, technology absorption, foreign exchange", "[Particulars under Rule 8(3) of the Companies (Accounts) Rules, 2014.]"),
        ("6. Directors and Key Managerial Personnel", "[Appointments, resignations, retirement by rotation.] Directors on record: " + (", ".join(x.get("name", "") for x in company.get("directors") or []) or "[names]")),
        ("7. Number of Board meetings", "[Number and dates of Board meetings held during the year.]"),
        ("8. Declaration by independent directors", "[Declaration of independence received under s.149(6), if applicable.]"),
        ("9. Directors' Responsibility Statement (s.134(5))", "(a) applicable accounting standards followed; (b) accounting policies applied consistently and judgments made are reasonable; (c) proper care taken for adequate accounting records; (d) annual accounts prepared on a going concern basis; (e) internal financial controls laid down and operating (listed companies); (f) proper systems to ensure compliance with applicable laws."),
        ("10. Auditors and auditor's report", "[Statutory auditor, tenure, and the Board's explanation of any qualification, reservation or adverse remark.]"),
        ("11. Subsidiaries, associates and joint ventures", "[Details, or 'The Company has none'.] Attach AOC-1 if applicable."),
        ("12. Related party transactions", "[Particulars in Form AOC-2, or 'No contract or arrangement with related parties was entered into.']"),
        ("13. Loans, guarantees and investments (s.186)", "[Particulars.]"),
        ("14. Deposits", "[The Company has not accepted deposits / details.]"),
        ("15. Risk management and internal financial controls", "[Policy, and adequacy of internal financial controls.]"),
        ("16. Corporate social responsibility", "[Applicable under s.135? If so, CSR report annexure.]"),
        ("17. Annual return", "The annual return is available at [web-link] as required by s.92(3)."),
    ]
    for h, body in sections:
        d.add_heading(h, 2)
        d.add_paragraph(body)
    closing = d.add_paragraph("\nFor and on behalf of the Board of Directors\n\n[Name], Director (DIN [ ])\nPlace: [ ]   Date: [ ]")
    closing.paragraph_format.keep_together = True
    d.paragraphs[-2].paragraph_format.keep_with_next = True
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


@router.get("/companies/{company_id}/annual/board-report")
async def board_report_draft(company_id: str, preview: bool = False, current_user: User = Depends(VIEW)):
    company = await _company(company_id)
    if preview:                                             # the page the Word editor opens
        content = await aside(board_report_docx, company, company.get("annual_analysis") or {})
        return HTMLResponse(to_html(content), headers={"Cache-Control": "no-store"})
    return StreamingResponse(io.BytesIO((await aside(board_report_docx, company, company.get("annual_analysis") or {}))),
                             media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                             headers={"Content-Disposition": 'attachment; filename="Board-Report-draft.docx"'})


@router.post("/companies/{company_id}/annual/board-report")
async def board_report_file(company_id: str, body: PageIn, format: str = Query("docx", pattern="^(docx|pdf)$"),
                            current_user: User = Depends(VIEW)):
    """The draft as it stands in the Word editor, as Word or PDF."""
    company = await _company(company_id)
    if not has_words(body.html):
        raise HTTPException(422, "There is nothing on the page to download.")
    return await aside(page_file, body.html, body.options, format, f"Board report draft - {company.get('company_name', '')}")
