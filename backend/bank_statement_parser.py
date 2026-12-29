"""Bank statement reader for Indian bank exports (CSV, XLS, XLSX, HTML-as-XLS, text, PDF tables).

Designed around how Indian banks actually export statements:
  * banner rows (name, address, account no., period) above the real header, sometimes 20+ rows;
  * headers worded differently by every bank ("Withdrawal Amt.", "Debit", "Dr", "Paid Out",
    "Deposit Amount (INR )", "Tran Date", "Value Dt", "Chq./Ref.No.", "Dr / Cr" ...);
  * either separate Debit/Credit columns, or one Amount column with a Dr/Cr column or suffix;
  * Indian digit grouping (1,23,456.78), "Cr"/"Dr" suffixes, trailing minus, brackets, ₹/Rs/INR;
  * narrations that wrap onto the next row(s) with no date;
  * opening/closing balance and total rows inside the table;
  * newest-first or oldest-first order; dates as text, Excel dates, Excel serial numbers;
  * .xls files that are really tab-separated text or an HTML table (SBI, BOI, Canara, PNB ...).

After reading, every row is checked against the statement's own running balance: a debit and
credit read the wrong way round is corrected, and any break (a missed or misread row) is
reported, so a statement is never imported silently wrong.
"""
from __future__ import annotations

import math
import re
from datetime import date, datetime, timedelta
from io import BytesIO
from typing import Any, Dict, List, Optional, Tuple
from backend import ocr_backup
from backend import pdf_text

# ── Header recognition ──────────────────────────────────────────────────────

def _norm_header(value) -> str:
    s = str(value or "").replace("\n", " ").strip().lower()
    s = s.replace("₹", " ").replace("(inr)", " ").replace("( inr )", " ").replace("(rs.)", " ").replace("(rs)", " ")
    s = re.sub(r"[^a-z0-9/]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def _words(h: str) -> set:
    return set(re.split(r"[ /]+", h)) - {""}


def _is_dr_cr_indicator(h: str) -> bool:
    w = _words(h)
    return h in ("dr/cr", "cr/dr", "dr cr", "cr dr", "d/c", "c/d", "type", "txn type", "transaction type",
                 "debit/credit", "credit/debit", "dr / cr", "cr / dr", "drcr", "crdr", "indicator") or \
        ({"dr", "cr"} <= w) or ({"debit", "credit"} <= w and "amount" not in w)


def classify_header(raw) -> Optional[str]:
    """Return the role of a column header, or None."""
    h = _norm_header(raw)
    if not h:
        return None
    w = _words(h)
    if _is_dr_cr_indicator(h):
        return "type"
    if "balance" in w or "bal" in w or h in ("closing balance", "running balance", "available balance"):
        return "balance"
    if w & {"withdrawal", "withdrawals", "debit", "debits", "dr"} or "paid out" in h or "withdrawal" in h:
        return "debit"
    if w & {"deposit", "deposits", "credit", "credits", "cr"} or "paid in" in h or "deposit" in h:
        return "credit"
    if "date" in w or "dt" in w or h in ("tran date", "txn date", "posting date", "post date", "value date"):
        if "value" in w:
            return "value_date"
        return "date"
    if w & {"narration", "description", "particulars", "details", "remarks", "remark"} or "transaction details" in h:
        return "description"
    if w & {"chq", "cheque", "ref", "reference", "utr", "instrument", "refno", "chqno"} or "ref no" in h:
        return "reference"
    if w & {"amount", "amt"}:
        return "amount"
    if w & {"sl", "sr", "no", "sno", "srno", "serial", "branch", "init"}:
        return "other"
    return None


def _header_score(cells: List[Any]) -> Tuple[int, Dict[str, int]]:
    roles: Dict[str, int] = {}
    for i, c in enumerate(cells):
        role = classify_header(c)
        if role and role not in roles and role != "other":
            roles[role] = i
    score = 0
    if "date" in roles or "value_date" in roles:
        score += 3
    if "debit" in roles or "credit" in roles or "amount" in roles:
        score += 3
    score += sum(1 for r in ("description", "balance", "reference", "type") if r in roles)
    return score, roles


# ── Values ──────────────────────────────────────────────────────────────────

_MONTHS = "jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec"
_DATE_FORMATS = (
    "%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y", "%d/%m/%y", "%d-%m-%y", "%d.%m.%y",
    "%Y-%m-%d", "%Y/%m/%d", "%Y.%m.%d",
    "%d %b %Y", "%d %B %Y", "%d-%b-%Y", "%d-%B-%Y", "%d/%b/%Y", "%d %b %y", "%d-%b-%y", "%d/%b/%y",
    "%b %d %Y", "%B %d %Y", "%b %d, %Y", "%B %d, %Y", "%d%b%Y", "%d%m%Y",
)


def parse_date(val) -> str:
    """ISO date, or "" when the cell is not a date (footer, banner, continuation row)."""
    if val is None:
        return ""
    if isinstance(val, datetime):
        return val.date().isoformat()
    if isinstance(val, date):
        return val.isoformat()
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        if math.isfinite(val) and 20000 < val < 80000:  # Excel serial day number (1954..2119)
            return (date(1899, 12, 30) + timedelta(days=int(val))).isoformat()
        return ""
    s = str(val).strip()
    if not s or len(s) > 40:
        return ""
    if re.fullmatch(r"\d{5}(\.0+)?", s):
        return parse_date(float(s))
    s = re.sub(r"\s+", " ", s.replace(",", ", ")).replace(" ,", ",").strip()
    s = re.sub(r"(\d)(st|nd|rd|th)\b", r"\1", s, flags=re.I)
    # Drop a time part: "01/04/2026 10:22:11", "2026-04-01 00:00:00", "01-04-2026 10:22 AM"
    s = re.sub(r"[ T]\d{1,2}:\d{2}(:\d{2}(\.\d+)?)?( ?[ap]m)?$", "", s, flags=re.I).strip()
    s = s.replace(", ", " ").replace(",", " ") if not re.search(rf"({_MONTHS}) \d{{1,2}},", s, re.I) else s
    for fmt in _DATE_FORMATS:
        try:
            d = datetime.strptime(s, fmt).date()
        except ValueError:
            continue
        if 1990 <= d.year <= 2100:
            return d.isoformat()
    return ""


_NUM_RE = re.compile(r"\d[\d,]*(\.\d+)?|\.\d+")


def parse_amount(val) -> Optional[float]:
    """Signed amount from a statement cell, or None when the cell holds no number.

    Handles 1,23,456.78 / 1.234,00 is NOT assumed (Indian exports use dot decimals) /
    "1,000.00 Cr" / "1,000.00 Dr" / "-1,000" / "1,000-" / "(1,000)" / "₹ 1,000" / "INR 1,000".
    Dr and minus mean negative."""
    if val is None:
        return None
    if isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        return float(val) if math.isfinite(val) else None
    s = str(val).strip().replace("−", "-").replace("–", "-")
    if not s or s.lower() in ("nan", "none", "null", "-", "--", "nil", "n/a", "na", "0.00-"):
        return None
    m = _NUM_RE.search(re.sub(r"(?i)^\(?\s*(rs\.?|inr|₹)", "", s.replace(" ", "")))
    if not m:
        return None
    num = float(m.group(0).replace(",", ""))
    low = s.lower()
    neg = bool(re.search(r"\bdr\b|dr\.?$|\(dr\)", low)) or s.startswith("-") or s.rstrip().endswith("-") \
        or (s.startswith("(") and s.endswith(")")) or re.match(r"^(rs\.?|inr|₹)\s*-", low) is not None
    if re.search(r"\bcr\b|cr\.?$|\(cr\)", low):
        neg = False
    return -num if neg else num


def _type_says_debit(val) -> Optional[bool]:
    s = str(val or "").strip().lower().rstrip(".")
    if not s:
        return None
    if s in ("dr", "d", "debit", "w", "wdl", "withdrawal", "db", "-"):
        return True
    if s in ("cr", "c", "credit", "dep", "deposit", "+"):
        return False
    if "dr" in s or "debit" in s:
        return True
    if "cr" in s or "credit" in s:
        return False
    return None


def _cell_text(val) -> str:
    if val is None:
        return ""
    if isinstance(val, float) and not math.isfinite(val):
        return ""
    s = re.sub(r"\s+", " ", str(val)).strip()
    return "" if s.lower() in ("nan", "none", "nat") else s


# ── Reading files into rows of cells ────────────────────────────────────────

def _best_grid(grids: List[List[List[Any]]]) -> List[List[Any]]:
    """The sheet / table that holds the transactions: a real header and the most dated rows."""
    if not grids:
        return []
    def score(g):
        has_header = _header_score_best(g) >= 6
        dated = sum(1 for r in g if any(parse_date(c) for c in r[:4]))
        return (has_header, dated, len(g))
    return max(grids, key=score)


def _header_score_best(grid) -> int:
    return max((_header_score(r)[0] for r in grid[:80]), default=0)


def _looks_like_real_excel(contents: bytes) -> bool:
    return contents[:4] == b"PK\x03\x04" or contents[:8] == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"


def _decode(contents: bytes) -> str:
    for enc in ("utf-8-sig", "utf-16", "cp1252", "latin-1"):
        try:
            text = contents.decode(enc)
            if enc == "utf-16" and "\x00" in text:
                continue
            return text
        except UnicodeDecodeError:
            continue
    return contents.decode("utf-8", errors="replace")


def read_grid(contents: bytes, filename: str) -> List[List[Any]]:
    """Every row of the file as a list of cells (no header assumed)."""
    import pandas as pd

    name = (filename or "").lower()
    head = contents[:2048].lstrip().lower()
    grids: List[List[List[Any]]] = []
    if _looks_like_real_excel(contents):
        engine = None if contents[:4] == b"PK\x03\x04" else "xlrd"
        sheets = pd.read_excel(BytesIO(contents), header=None, sheet_name=None, engine=engine)
        for df in sheets.values():
            grids.append(df.astype(object).where(df.notna(), None).values.tolist())
        return _best_grid(grids)
    if head.startswith(b"<") and b"urn:schemas-microsoft-com:office:spreadsheet" in contents[:5000]:
        return _spreadsheet_ml(contents)
    if head.startswith(b"<") and (b"<table" in contents[:200000].lower() or b"<html" in head):
        tables = pd.read_html(BytesIO(contents), header=None)
        for t in tables:
            rows = t.astype(object).where(t.notna(), None).values.tolist()
            if not all(isinstance(c, int) for c in t.columns):  # <th> row became the column names
                cols = [" ".join(map(str, c)) if isinstance(c, tuple) else str(c) for c in t.columns]
                rows = [cols] + rows
            grids.append(rows)
        return _best_grid(grids)
    text = _decode(contents)
    lines = [l for l in text.splitlines() if l.strip()]
    sample = "\n".join(lines[:60])
    if sample.count("\t") >= 3:
        sep = "\t"
    elif sample.count(";") > sample.count(","):
        sep = ";"
    elif sample.count("|") > sample.count(","):
        sep = "|"
    else:
        sep = ","
    import csv
    if sep == "," or sep == ";":
        return [row for row in csv.reader(lines, delimiter=sep)]
    return [[c.strip() for c in l.split(sep)] for l in lines]


def _spreadsheet_ml(contents: bytes) -> List[List[Any]]:
    """Excel 2003 XML ("SpreadsheetML") saved as .xls by some bank portals."""
    import defusedxml.ElementTree as DET  # safe parser for uploaded XML (no entity expansion)
    root = DET.fromstring(contents)
    ns = {"ss": "urn:schemas-microsoft-com:office:spreadsheet"}
    best: List[List[Any]] = []
    for table in root.iter("{urn:schemas-microsoft-com:office:spreadsheet}Table"):
        rows = []
        for r in table.findall("ss:Row", ns):
            cells: List[Any] = []
            for c in r.findall("ss:Cell", ns):
                idx = c.get("{urn:schemas-microsoft-com:office:spreadsheet}Index")
                if idx:
                    while len(cells) < int(idx) - 1:
                        cells.append(None)
                d = c.find("ss:Data", ns)
                cells.append("".join(d.itertext()) if d is not None else None)
            rows.append(cells)
        if len(rows) > len(best):
            best = rows
    return best


# ── Turning a grid into transactions ────────────────────────────────────────

_OPENING = re.compile(r"opening\s*bal|balance\s*b/?f|brought\s*forward|b/f\b", re.I)
_CLOSING = re.compile(r"closing\s*bal|balance\s*c/?f|carried\s*forward|c/f\b", re.I)
_SUMMARY = re.compile(r"statement\s*summary|account\s*summary|summary\s*of\s*(the\s*)?(account|statement)|\*+\s*end of statement", re.I)
_TOTALS = re.compile(r"^\s*(grand\s*)?totals?\b|transaction\s*total|page\s*total|^total\s", re.I)


def _merge_rows(a: List[Any], b: List[Any]) -> List[str]:
    n = max(len(a), len(b))
    a, b = list(a) + [None] * (n - len(a)), list(b) + [None] * (n - len(b))
    return [f"{_cell_text(x)} {_cell_text(y)}".strip() for x, y in zip(a, b)]


def _find_header(grid: List[List[Any]]) -> Tuple[Optional[int], Dict[str, int]]:
    """Index of the LAST header row and the column roles. Two-row headers
    ("Withdrawal" over "Amount", "Transaction" over "Date") are merged."""
    best = (0, None, {})
    for i, row in enumerate(grid[:80]):
        if any(parse_date(c) for c in row[:4]):
            continue  # a data row is never the header
        score, roles = _header_score(row)
        if score > best[0]:
            best = (score, i, roles)
        if i > 0 and not any(parse_date(c) for c in grid[i - 1][:4]):
            score2, roles2 = _header_score(_merge_rows(grid[i - 1], row))
            if score2 > best[0] and score2 > score:
                best = (score2, i, roles2)
    if best[0] < 6:
        return None, {}
    return best[1], best[2]


def grid_to_transactions(grid: List[List[Any]]) -> Dict[str, Any]:
    raw = _rows_from_grid(grid)
    return finalize(raw["txns"], stated_opening=raw["opening"], stated_closing=raw["closing"], skipped=raw["skipped"])


def _rows_from_grid(grid: List[List[Any]], header: Optional[Tuple[int, Dict[str, int]]] = None) -> Dict[str, Any]:
    h, roles = header if header else _find_header(grid)
    if h is None:
        raise ValueError("Could not find the transaction table (a header row with Date and Debit/Credit or Amount columns).")
    date_i = roles.get("date", roles.get("value_date"))
    desc_i, ref_i = roles.get("description"), roles.get("reference")
    dr_i, cr_i, amt_i, typ_i, bal_i = roles.get("debit"), roles.get("credit"), roles.get("amount"), roles.get("type"), roles.get("balance")
    if dr_i is None and cr_i is None and amt_i is None:
        raise ValueError("Found the header row but no Debit / Credit / Amount column.")

    def cell(row, i):
        return row[i] if i is not None and i < len(row) else None

    txns: List[Dict[str, Any]] = []
    stated_opening = stated_closing = None
    skipped = 0
    for row in grid[h + 1:]:
        if not any(_cell_text(c) for c in row):
            continue
        texts = " ".join(_cell_text(c) for c in row)
        d = parse_date(cell(row, date_i))
        if not d and roles.get("value_date") is not None and roles.get("value_date") != date_i:
            d = parse_date(cell(row, roles["value_date"]))
        if _SUMMARY.search(texts) and not d:
            break  # the statement summary block after the table
        has_amount = any(parse_amount(cell(row, i)) for i in (dr_i, cr_i, amt_i) if i is not None)
        if not d and has_amount and txns and not _cell_text(cell(row, date_i)) \
                and not (_OPENING.search(texts) or _CLOSING.search(texts) or _TOTALS.search(texts)):
            d = txns[-1]["date"]  # some banks print the date only on the first row of each day
        if not d:
            if _OPENING.search(texts):
                v = parse_amount(cell(row, bal_i)) if bal_i is not None else None
                stated_opening = v if v is not None else _last_number(row)
                continue
            if _CLOSING.search(texts):
                v = parse_amount(cell(row, bal_i)) if bal_i is not None else None
                stated_closing = v if v is not None else _last_number(row)
                continue
            if _TOTALS.search(texts):
                continue
            # A wrapped narration: no date and no amounts -> belongs to the row above.
            extra = _cell_text(cell(row, desc_i)) if desc_i is not None else texts
            if txns and not has_amount and extra and not _header_score(row)[0] >= 6:
                txns[-1]["description"] = f"{txns[-1]['description']} {extra}".strip()
                if ref_i is not None and _cell_text(cell(row, ref_i)) and not txns[-1]["reference"]:
                    txns[-1]["reference"] = _cell_text(cell(row, ref_i))
            else:
                skipped += 1 if has_amount else 0
            continue
        desc = _cell_text(cell(row, desc_i))
        if _OPENING.search(desc) and not any(parse_amount(cell(row, i)) for i in (dr_i, cr_i, amt_i) if i is not None):
            stated_opening = parse_amount(cell(row, bal_i))
            continue
        debit = credit = 0.0
        if dr_i is not None or cr_i is not None:
            dv = parse_amount(cell(row, dr_i)) if dr_i is not None else None
            cv = parse_amount(cell(row, cr_i)) if cr_i is not None else None
            debit, credit = abs(dv or 0.0), abs(cv or 0.0)
            if dr_i is not None and dr_i == cr_i:
                debit, credit = (abs(dv), 0.0) if (dv or 0) < 0 else (0.0, abs(dv or 0))
        if not debit and not credit and amt_i is not None:
            v = parse_amount(cell(row, amt_i))
            if v:
                is_dr = _type_says_debit(cell(row, typ_i)) if typ_i is not None else None
                if is_dr is None:
                    is_dr = v < 0
                debit, credit = (abs(v), 0.0) if is_dr else (0.0, abs(v))
        if not debit and not credit:
            continue
        bal = parse_amount(cell(row, bal_i)) if bal_i is not None else None
        txns.append({
            "date": d, "description": desc, "reference": _cell_text(cell(row, ref_i)),
            "debit": round(debit, 2), "credit": round(credit, 2), "balance_after": bal,
        })
    return {"txns": txns, "opening": stated_opening, "closing": stated_closing, "skipped": skipped, "roles": roles}


def _last_number(row) -> Optional[float]:
    for c in reversed(row):
        v = parse_amount(c)
        if v is not None:
            return v
    return None


# ── Order, running balance and summary ─────────────────────────────────────

def _continuity(txns: List[dict]) -> int:
    breaks = 0
    for prev, cur in zip(txns, txns[1:]):
        if prev.get("balance_after") is None or cur.get("balance_after") is None:
            continue
        if abs(prev["balance_after"] + cur["credit"] - cur["debit"] - cur["balance_after"]) > 0.011:
            breaks += 1
    return breaks


def finalize(txns: List[dict], *, stated_opening=None, stated_closing=None, skipped: int = 0) -> Dict[str, Any]:
    """Put rows in date order, check them against the running balance, fix debit/credit read the
    wrong way round, and work out opening and closing balances."""
    if not txns:
        return {"transactions": [], "opening_balance": stated_opening, "closing_balance": stated_closing,
                "check": {"rows": 0, "with_balance": 0, "breaks": 0, "swapped": 0, "skipped": skipped, "ok": False}}
    dates = [t["date"] for t in txns]
    newest_first = dates[0] > dates[-1] or (dates[0] == dates[-1] and len(txns) > 1 and _continuity(txns[::-1]) < _continuity(txns))
    if newest_first:
        txns = txns[::-1]
    elif sorted(dates) != dates:
        # Mixed order (rare): keep the statement's order within a day.
        txns = sorted(enumerate(txns), key=lambda p: (p[1]["date"], p[0]))
        txns = [t for _, t in txns]

    # Debit/credit read the wrong way round: the running balance says which it is.
    swapped = 0
    for prev, cur in zip(txns, txns[1:]):
        pb, cb = prev.get("balance_after"), cur.get("balance_after")
        if pb is None or cb is None:
            continue
        if abs(pb + cur["credit"] - cur["debit"] - cb) > 0.011 and abs(pb - cur["credit"] + cur["debit"] - cb) <= 0.011:
            cur["debit"], cur["credit"] = cur["credit"], cur["debit"]
            swapped += 1
    first = txns[0]
    if first.get("balance_after") is not None and stated_opening is not None:
        if abs(stated_opening + first["credit"] - first["debit"] - first["balance_after"]) > 0.011 and \
                abs(stated_opening - first["credit"] + first["debit"] - first["balance_after"]) <= 0.011:
            first["debit"], first["credit"] = first["credit"], first["debit"]
            swapped += 1

    with_bal = [t for t in txns if t.get("balance_after") is not None]
    breaks = _continuity(txns)
    opening = stated_opening
    if opening is None and first.get("balance_after") is not None:
        opening = round(first["balance_after"] - first["credit"] + first["debit"], 2)
    closing = txns[-1]["balance_after"] if txns[-1].get("balance_after") is not None else None
    if closing is None and opening is not None:
        closing = round(opening + sum(t["credit"] - t["debit"] for t in txns), 2)
    closing_matches = None
    if stated_closing is not None and closing is not None:
        closing_matches = abs(stated_closing - closing) <= 0.011
    for i, t in enumerate(txns):
        t["seq"] = i
    return {
        "transactions": txns, "opening_balance": opening, "closing_balance": closing,
        "stated_closing_balance": stated_closing, "period_from": txns[0]["date"], "period_to": txns[-1]["date"],
        "total_debit": round(sum(t["debit"] for t in txns), 2), "total_credit": round(sum(t["credit"] for t in txns), 2),
        "check": {"rows": len(txns), "with_balance": len(with_bal), "breaks": breaks, "swapped": swapped,
                  "skipped": skipped, "closing_matches": closing_matches,
                  "ok": bool(with_bal) and breaks == 0 and closing_matches is not False},
    }


# ── PDF ─────────────────────────────────────────────────────────────────────

class PasswordRequired(ValueError):
    pass


def _is_password_error(exc: BaseException) -> bool:
    seen = 0
    while exc is not None and seen < 6:
        name = type(exc).__name__.lower()
        if "password" in name or "password" in str(exc).lower() or "encrypt" in str(exc).lower():
            return True
        exc = exc.__cause__ or exc.__context__ or (exc.args[0] if exc.args and isinstance(exc.args[0], BaseException) else None)
        seen += 1
    return False


def pdf_grid(contents: bytes, password: Optional[str] = None, max_pages: int = 300) -> Tuple[List[List[List[Any]]], List[str]]:
    """Table cells of each page of a text PDF (no AI), plus each page's text for the AI fallback."""
    import pdfplumber

    pages: List[List[List[Any]]] = []
    texts: List[str] = []
    try:
        with pdfplumber.open(BytesIO(contents), password=password or "") as pdf:
            for page in pdf.pages[:max_pages]:
                texts.append(page.extract_text() or "")
                tables = page.extract_tables() or []
                if not tables:
                    tables = page.extract_tables({"vertical_strategy": "text", "horizontal_strategy": "text"}) or []
                grid: List[List[Any]] = []
                for table in tables:
                    grid.extend([[c for c in row] for row in table if row])
                pages.append(grid)
        texts = pdf_text.repaired(contents, texts, password=password)
    except Exception as e:
        if _is_password_error(e):
            raise PasswordRequired(
                "The PDF password is not correct." if password else
                "This PDF is password-protected. Enter the statement password (often your customer ID, "
                "or name + date of birth as the bank's email says) and upload again.") from None
        raise
    return pages, texts


def parse_pdf_tables(contents: bytes, password: Optional[str] = None) -> Tuple[Optional[Dict[str, Any]], List[str]]:
    """Read a text PDF's tables without AI, page by page (each page may lay its columns out
    differently; a page without a header row continues the previous page's columns)."""
    pages, texts = pdf_grid(contents, password)
    txns: List[dict] = []
    opening = closing = None
    skipped = 0
    prev_header: Optional[List[Any]] = None
    for grid in pages:
        if not grid:
            continue
        h, roles = _find_header(grid)
        if h is None:
            if prev_header is None or len(prev_header) != max(len(r) for r in grid):
                continue
            grid = [prev_header] + grid
            h, roles = _find_header(grid)
            if h is None:
                continue
        else:
            prev_header = grid[h]
        try:
            part = _rows_from_grid(grid, (h, roles))
        except ValueError:
            continue
        txns.extend(part["txns"])
        opening = part["opening"] if opening is None else opening
        closing = part["closing"] if part["closing"] is not None else closing
        skipped += part["skipped"]
    if not txns:
        return None, texts
    return finalize(txns, stated_opening=opening, stated_closing=closing, skipped=skipped), texts



# ── Text-only PDFs (no table grid) ──────────────────────────────────────────

_DATE_START = re.compile(
    rf"^\s*(\d{{1,2}}[/.-]\d{{1,2}}[/.-]\d{{2,4}}|\d{{4}}-\d{{2}}-\d{{2}}|\d{{1,2}}[ -]({_MONTHS})[a-z]*[ -,]*\d{{2,4}})\b", re.I)
_AMT_TOKEN = re.compile(r"(?<![\w.])(\(?-?(?:\d{1,3}(?:,\d{2,3})+|\d+)\.\d{2}\)?-?)(?:\s?(Cr|Dr|CR|DR|C|D)\b)?", re.I)
_SKIP_LINE = re.compile(
    r"^\s*(page\b|statement\b|account (no|number|name|type|statement)|customer\b|branch\b|ifsc|micr|cust id|address|"
    r"date\s+(narration|particulars|description)|txn date|tran date|"
    r"this is a computer|registered office|www\.|contact|toll|closing balance|total\b|grand total|"
    r"opening balance|brought forward|b/f|c/f|carried forward)", re.I)
_OPENING = re.compile(r"(opening balance|brought forward|b/f|balance b/?f)[^\d-]*(-?[\d,]+\.\d{2})\s*(cr|dr)?", re.I)
_CLOSING = re.compile(r"(closing balance|balance c/?f|carried forward)[^\d-]*(-?[\d,]+\.\d{2})\s*(cr|dr)?", re.I)


def _signed(token: str, suffix: Optional[str]) -> Optional[float]:
    v = parse_amount(token + (f" {suffix}" if suffix else ""))
    return v


def parse_pdf_text(texts: List[str]) -> Tuple[Optional[Dict[str, Any]], List[str]]:
    """Read a text PDF whose rows are plain lines ("01/04/2026 NEFT-ABC 1,000.00 51,000.00") without a
    table grid. The last amount on a line is the running balance, the one before it the transaction
    amount; the balance movement from the previous row says whether it was a debit or a credit, so no
    column positions are needed. A line without a date continues the narration of the row above."""
    txns: List[dict] = []
    opening = closing = None
    skipped = 0
    prev_bal: Optional[float] = None
    for page in texts:
        for raw in (page or "").splitlines():
            line = raw.strip()
            if not line:
                continue
            m_open = _OPENING.search(line)
            if m_open and not _DATE_START.match(line):
                opening = parse_amount(m_open.group(2) + (" " + m_open.group(3) if m_open.group(3) else ""))
                prev_bal = opening if prev_bal is None else prev_bal
                continue
            m_close = _CLOSING.search(line)
            if m_close and not _DATE_START.match(line):
                closing = parse_amount(m_close.group(2) + (" " + m_close.group(3) if m_close.group(3) else ""))
                continue
            dm = _DATE_START.match(line)
            if not dm:
                if txns and not _SKIP_LINE.match(line) and not _AMT_TOKEN.search(line) and len(line) < 160:
                    txns[-1]["description"] = (txns[-1]["description"] + " " + line).strip()
                continue
            d = parse_date(dm.group(1))
            if not d:
                continue
            rest = line[dm.end():].strip()
            # optional value date right after the transaction date
            vd = _DATE_START.match(rest)
            if vd and parse_date(vd.group(1)):
                rest = rest[vd.end():].strip()
            amts = list(_AMT_TOKEN.finditer(rest))
            if not amts:
                skipped += 1
                continue
            bal_m = amts[-1] if len(amts) >= 2 else None
            amt_m = amts[-2] if len(amts) >= 2 else amts[-1]
            amount = _signed(amt_m.group(1), None)
            balance = _signed(bal_m.group(1), bal_m.group(2)) if bal_m else None
            if amount is None:
                skipped += 1
                continue
            amount = abs(amount)
            narration = rest[:amt_m.start()].strip(" -|")
            ref = ""
            mref = re.search(r"\b(\d{6,})\b", narration)
            if mref:
                ref = mref.group(1)
            debit = credit = 0.0
            suffix = (amt_m.group(2) or "").lower()
            if suffix in ("dr", "d"):
                debit = amount
            elif suffix in ("cr", "c"):
                credit = amount
            elif balance is not None and prev_bal is not None:
                if abs(prev_bal + amount - balance) <= 0.011:
                    credit = amount
                elif abs(prev_bal - amount - balance) <= 0.011:
                    debit = amount
                else:
                    debit = amount
            else:
                debit = amount           # finalize() flips it once the next balance shows the direction
            txns.append({"date": d, "description": narration, "reference": ref,
                         "debit": round(debit, 2), "credit": round(credit, 2), "balance_after": balance})
            if balance is not None:
                prev_bal = balance
    if len(txns) < 1:
        return None, texts
    return finalize(txns, stated_opening=opening, stated_closing=closing, skipped=skipped), texts


_WORD_DATE = re.compile(r"^\d{1,2}-$")
_WORD_AMT = re.compile(r"^\(?-?(?:\d{1,3}(?:,\d{2,3})+|\d+)\.\d{2}\)?$")


def parse_pdf_words(contents: bytes, password: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """Browser-printed statements (SBI YONO Business and similar) whose date is split over several
    lines ("04-" / "Oct-" / "2025") and whose amounts wrap, so neither a table grid nor line text
    reads them. Rows are anchored on the date column by word position; the amounts to the right are
    the transaction amount and (rightmost) the running balance, and the balance movement gives the
    direction. Returns None when the layout is not recognised."""
    try:
        import pdfplumber
        from io import BytesIO
        pdf = pdfplumber.open(BytesIO(contents), password=password or "")
    except Exception:
        return None
    txns: List[dict] = []
    prev_bal: Optional[float] = None
    skipped = 0
    try:
        for page in pdf.pages[:300]:
            words = page.extract_words(keep_blank_chars=False, use_text_flow=False)
            hdr = [w for w in words if w["text"] == "Date" and w["x0"] < 80]
            if not hdr:
                continue
            top0 = hdr[0]["bottom"]
            credit_x0 = next((w["x0"] for w in words if w["text"] == "Credit" and abs(w["top"] - hdr[0]["top"]) < 4), None)
            bal_x0 = next((w["x0"] for w in words if w["text"] == "Available" and abs(w["top"] - hdr[0]["top"]) < 4), None)
            narr_x1 = next((w["x0"] for w in words if w["text"] == "Ref" and abs(w["top"] - hdr[0]["top"]) < 4), 326) - 34
            body = [w for w in words if w["top"] > top0 and w["top"] < page.height - 40]
            starts = sorted(w["top"] for w in body if w["x0"] < 60 and _WORD_DATE.match(w["text"])
                            and not w["text"].startswith("("))
            # the date column also holds value-date words "(04-" - only the first "dd-" of each block starts a row
            anchors = []
            for t in starts:
                if not anchors or t - anchors[-1] > 25:
                    anchors.append(t)
            for i, top in enumerate(anchors):
                end = anchors[i + 1] - 1 if i + 1 < len(anchors) else page.height
                blk = [w for w in body if top - 1 <= w["top"] < end]
                dwords = sorted([w for w in blk if w["x0"] < 60 and not w["text"].startswith("(")], key=lambda w: w["top"])[:3]
                d = parse_date("".join(w["text"] for w in dwords))
                if not d:
                    skipped += 1
                    continue
                amts = [w for w in blk if w["x0"] > 400 and _WORD_AMT.match(w["text"])]
                if len(amts) < 1:
                    skipped += 1
                    continue
                bal_w = max(amts, key=lambda w: w["x1"])
                others = [w for w in amts if w is not bal_w]
                if not others:
                    skipped += 1
                    continue
                amt_w = others[0]
                amount = abs(parse_amount(amt_w["text"]) or 0.0)
                balance = parse_amount(bal_w["text"])
                narr = " ".join(w["text"] for w in sorted([w for w in blk if 70 <= w["x0"] < narr_x1], key=lambda w: (round(w["top"] / 3), w["x0"])))
                ref = " ".join(w["text"] for w in sorted([w for w in blk if narr_x1 <= w["x0"] < 392], key=lambda w: (round(w["top"] / 3), w["x0"])))
                debit = credit = 0.0
                if prev_bal is not None and balance is not None:
                    if abs(prev_bal + amount - balance) <= 0.011:
                        credit = amount
                    elif abs(prev_bal - amount - balance) <= 0.011:
                        debit = amount
                    else:
                        debit = amount
                elif credit_x0 is not None:
                    if amt_w["x1"] > credit_x0 + 8:
                        credit = amount
                    else:
                        debit = amount
                else:
                    debit = amount
                txns.append({"date": d, "description": narr.strip(), "reference": ref.strip(),
                             "debit": round(debit, 2), "credit": round(credit, 2), "balance_after": balance})
                if balance is not None:
                    prev_bal = balance
    except Exception:
        return None
    finally:
        try:
            pdf.close()
        except Exception:
            pass
    if not txns:
        return None
    return finalize(txns, skipped=skipped)


_OCR_ROW = re.compile(r"^\s*(\d{1,4}\s+)?(\d{1,2})-([A-Za-z]{3})-?\s*(\d{4})?")
_OCR_AMT = re.compile(r"(?<![\d.])(\d{1,3}(?:,\d{2,3})+\.\d{2}|\d+\.\d{2})(?![\d])(?!\.\d)")


def ocr_available() -> bool:
    import shutil
    return bool(shutil.which("tesseract"))


def parse_scanned_ocr(contents: bytes, password: Optional[str] = None, max_pages: int = 60) -> Optional[Dict[str, Any]]:
    """Photographed / scanned statements with a Debit, Credit, Balance column layout (ICICI detailed
    statement and similar). Needs the tesseract binary; returns None when it is missing. The last
    amount on a row is the balance and is trusted over the other figure: the movement from the previous
    balance gives the true amount and direction, so a misread digit or a pen mark is corrected, and any
    row that still cannot be reconciled is reported by finalize() as a break."""
    if not ocr_available():
        return None
    import subprocess, tempfile, os
    try:
        import pdfplumber
        from io import BytesIO
        pdf = pdfplumber.open(BytesIO(contents), password=password or "")
    except Exception:
        return None
    rows: List[dict] = []
    try:
        for page in pdf.pages[:max_pages]:
            with tempfile.TemporaryDirectory() as td:
                img = os.path.join(td, "p.png")
                page.to_image(resolution=300).original.save(img)
                out = subprocess.run(["tesseract", img, "-", "--psm", "6"], capture_output=True, text=True, timeout=180).stdout
                out = ocr_backup.one(img, out)
            cur = None
            for line in out.splitlines():
                m = _OCR_ROW.match(line)
                if m and m.group(3).lower() in _MONTHS.split("|"):
                    sr = int(m.group(1)) if m.group(1) else None
                    cur = {"sr": sr, "day": m.group(2), "mon": m.group(3), "year": m.group(4), "lines": [line]}
                    rows.append(cur)
                elif cur is not None:
                    if cur["year"] is None:
                        ym = re.match(r"^\s*(?:[\w-]{3,10}\s+)?(20\d{2})\b", line)
                        if ym:
                            cur["year"] = ym.group(1)
                    cur["lines"].append(line)
    except Exception:
        return None
    finally:
        try:
            pdf.close()
        except Exception:
            pass
    txns: List[dict] = []
    prev_bal: Optional[float] = None
    skipped = 0
    mismatch = 0
    srs = [r["sr"] for r in rows if r["sr"] is not None]
    gaps = 0
    for a, b in zip(srs, srs[1:]):
        if b > a + 1:
            gaps += b - a - 1
    for r in rows:
        first = next((l for l in r["lines"] if _OCR_AMT.search(l)), r["lines"][0])
        toks = list(_OCR_AMT.finditer(first))
        d = parse_date(f"{r['day']}-{r['mon']}-{r['year']}") if r["year"] else ""
        if not d or not toks:
            skipped += 1
            continue
        balance = parse_amount(toks[-1].group(1))
        stated = parse_amount(toks[-2].group(1)) if len(toks) >= 2 else None
        debit = credit = 0.0
        if prev_bal is not None and balance is not None:
            delta = round(balance - prev_bal, 2)
            if stated is not None and abs(abs(delta) - stated) > 0.011:
                mismatch += 1
            if abs(delta) < 0.005:
                skipped += 1
                prev_bal = balance
                continue
            if delta > 0:
                credit = delta
            else:
                debit = -delta
        elif stated is not None:
            before = first[:toks[-2].start()]
            if re.search(r"\bNA\b", before):
                credit = stated        # "NA" sits in the debit column, so the figure is the credit
            else:
                debit = stated
        else:
            skipped += 1
            continue
        narr = " ".join(l.strip() for l in r["lines"][1:] if l.strip() and not _OCR_AMT.search(l))[:200]
        txns.append({"date": d, "description": narr, "reference": "", "debit": round(debit, 2),
                     "credit": round(credit, 2), "balance_after": balance})
        prev_bal = balance
    if not txns:
        return None
    result = finalize(txns, skipped=skipped)
    # Rows the OCR could not see (numbering gaps), rows without a readable balance, or amounts that
    # disagree with the balance movement make this read unreliable: flag it so the AI reader is used.
    result["check"]["ocr_gaps"] = gaps
    result["check"]["ocr_mismatch"] = mismatch
    if gaps or skipped or mismatch > max(2, len(txns) // 10):
        result["check"]["ok"] = False
    return result


def parse_file(contents: bytes, filename: str) -> Dict[str, Any]:
    """CSV / XLS / XLSX / HTML / text statement -> result dict (see finalize)."""
    return grid_to_transactions(read_grid(contents, filename))
