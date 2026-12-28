"""
Full-fidelity invoice Excel export / import ("round-trip" workbook).

Export  →  POST /invoices/export-full
    Builds one .xlsx with three linked sheets plus an info sheet:
      • Invoices  – one row per invoice: issuing company (name / GSTIN / id),
                    invoice no, type, dates, status, every client field
                    (GSTIN, address, state, PIN …), place of supply,
                    charges, terms, notes, totals, template / theme / colour …
      • Items     – one row per line item: description, details, HSN/SAC,
                    qty, unit, price, discount, GST rate + CGST/SGST/IGST split
      • Payments  – one row per receipt recorded against the invoice
      • Info      – format marker + instructions
    Rows are linked by the "Ref #" column (falls back to Company + Invoice No).

Import  →  POST /invoices/import-full/preview   (multipart .xlsx → JSON)
           POST /invoices/import-full           (JSON chunks → DB)
    Rebuilds each invoice through the SAME pipeline as POST /invoices
    (totals engine, ledger journal sync, payments + journal sync, AR
    recalculation), so the imported invoice is identical in the list, in the
    PDF/print design (template / theme / colour are carried) and in the
    accounting reports.

The format is shared with the Final-Taskosphere-3 app: a workbook exported from
either app imports into the other (same sheets, headers and format marker).
"""
from __future__ import annotations

import json
import logging
import re
import uuid
from datetime import date, datetime, timedelta, timezone
from io import BytesIO
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from backend.dependencies import check_module_permission, db
from backend.models import User
from backend.upload_limits import read_upload
from backend.request_speed import aside

logger = logging.getLogger(__name__)
router = APIRouter(tags=["Invoicing"])

FORMAT_MARKER = "TASKOSPHERE_FULL_INVOICE_EXPORT"
FORMAT_VERSION = 1
IMPORT_SOURCE = "full_excel"

TYPE_LABELS = {
    "tax_invoice": "Tax Invoice",
    "proforma": "Proforma Invoice",
    "estimate": "Estimate",
    "credit_note": "Credit Note",
    "debit_note": "Debit Note",
}
STATUS_LABELS = {
    "draft": "Invoiced",
    "sent": "Sent",
    "partially_paid": "Partial",
    "paid": "Paid",
    "overdue": "Overdue",
    "cancelled": "Cancelled",
    "credit_note": "Credit Note",
}

# ─────────────────────────────────────────────────────────────────────────────
# Column definitions: (key, header, kind)
#   kind: text | num | date | bool | int
# ─────────────────────────────────────────────────────────────────────────────
INVOICE_COLS = [
    ("ref", "Ref #", "int"),
    ("company_name", "Company Name", "text"),
    ("company_gstin", "Company GSTIN", "text"),
    ("company_id", "Company ID", "text"),
    ("invoice_no", "Invoice No", "text"),
    ("invoice_type", "Invoice Type", "text"),
    ("invoice_date", "Invoice Date", "date"),
    ("due_date", "Due Date", "date"),
    ("status", "Status", "text"),
    ("client_name", "Client Name", "text"),
    ("client_gstin", "Client GSTIN", "text"),
    ("client_email", "Client Email", "text"),
    ("client_phone", "Client Phone", "text"),
    ("client_address", "Client Address", "text"),
    ("client_state", "Client State", "text"),
    ("client_state_code", "Client State Code", "text"),
    ("client_pincode", "Client PIN", "text"),
    ("referred_by", "Referred By", "text"),
    ("supply_state", "Supply State", "text"),
    ("supply_state_code", "Supply State Code", "text"),
    ("supply_pincode", "Supply PIN", "text"),
    ("is_interstate", "Inter-State (IGST)", "bool"),
    ("gst_rate", "Default GST %", "num"),
    ("reference_no", "Reference / PO No", "text"),
    ("payment_terms", "Payment Terms", "text"),
    ("discount_amount", "Extra Discount", "num"),
    ("shipping_charges", "Shipping Charges", "num"),
    ("other_charges", "Other Charges", "num"),
    ("advance_received", "Advance Received", "num"),
    ("subtotal", "Subtotal", "num"),
    ("total_discount", "Total Discount", "num"),
    ("total_taxable", "Taxable Value", "num"),
    ("total_cgst", "CGST", "num"),
    ("total_sgst", "SGST", "num"),
    ("total_igst", "IGST", "num"),
    ("total_gst", "Total GST", "num"),
    ("grand_total", "Grand Total", "num"),
    ("amount_paid", "Amount Paid", "num"),
    ("amount_due", "Balance Due", "num"),
    ("notes", "Notes", "text"),
    ("terms_conditions", "Terms & Conditions", "text"),
    ("original_invoice_no", "Against Invoice No", "text"),
    ("reason", "Reason (CN/DN)", "text"),
    ("is_recurring", "Recurring", "bool"),
    ("recurrence_pattern", "Recurrence Pattern", "text"),
    ("recurrence_end", "Recurrence End", "date"),
    ("next_invoice_date", "Next Invoice Date", "date"),
    ("invoice_template", "Invoice Template", "text"),
    ("invoice_theme", "Invoice Theme", "text"),
    ("invoice_custom_color", "Invoice Colour", "text"),
    ("lead_id", "Lead ID", "text"),
    ("quotation_id", "Quotation ID", "text"),
    ("client_id", "Client ID", "text"),
    ("source_invoice_id", "Source Invoice ID", "text"),
    ("extra_json", "Other Fields (JSON)", "text"),
]

ITEM_COLS = [
    ("ref", "Ref #", "int"),
    ("invoice_no", "Invoice No", "text"),
    ("company_name", "Company Name", "text"),
    ("line", "Line #", "int"),
    ("description", "Description", "text"),
    ("item_details", "Item Details", "text"),
    ("hsn_sac", "HSN/SAC", "text"),
    ("quantity", "Quantity", "num"),
    ("unit", "Unit", "text"),
    ("unit_price", "Unit Price", "num"),
    ("discount_pct", "Discount %", "num"),
    ("taxable_value", "Taxable Value", "num"),
    ("gst_rate", "GST %", "num"),
    ("cgst_rate", "CGST %", "num"),
    ("cgst_amount", "CGST Amount", "num"),
    ("sgst_rate", "SGST %", "num"),
    ("sgst_amount", "SGST Amount", "num"),
    ("igst_rate", "IGST %", "num"),
    ("igst_amount", "IGST Amount", "num"),
    ("total_amount", "Line Total", "num"),
    ("product_id", "Product ID", "text"),
]

PAYMENT_COLS = [
    ("ref", "Ref #", "int"),
    ("invoice_no", "Invoice No", "text"),
    ("company_name", "Company Name", "text"),
    ("payment_date", "Payment Date", "date"),
    ("amount", "Amount", "num"),
    ("payment_mode", "Payment Mode", "text"),
    ("payment_type", "Payment Type", "text"),
    ("reference_no", "Reference No", "text"),
    ("notes", "Notes", "text"),
]

# Invoice-document keys that are covered by a dedicated column, computed by the
# app, or internal bookkeeping — everything else goes to "Other Fields (JSON)".
_KNOWN_INVOICE_KEYS = {k for k, _, _ in INVOICE_COLS} | {
    "_id", "id", "items", "created_by", "created_at", "updated_at",
    "pdf_drive_link", "imported_from", "original_invoice_id",
}
# Never let the JSON column overwrite identity / ownership on import.
_PROTECTED_KEYS = {
    "_id", "id", "company_id", "client_id", "invoice_no", "items", "created_by",
    "created_at", "updated_at", "original_invoice_id", "amount_paid", "amount_due",
    "status", "imported_from", "pdf_drive_link",
}
# Tenant, licence and ledger bookkeeping belongs to the system the invoice was
# exported from: it is neither exported nor accepted from a file.
_SYSTEM_KEY_PARTS = ("tenant", "license", "licence", "commercial_customer", "journal", "posting",
                     "ledger_", "accounting_", "voucher_id", "_hash", "sync_")


def _is_system_key(k: str) -> bool:
    k = str(k or "").lower()
    return (k in _PROTECTED_KEYS or k.endswith("company_id") or k.endswith("_customer_id")
            or any(part in k for part in _SYSTEM_KEY_PARTS))


# ─────────────────────────────────────────────────────────────────────────────
# Value helpers
# ─────────────────────────────────────────────────────────────────────────────
def _norm_header(h: Any) -> str:
    return re.sub(r"[^a-z0-9]", "", str(h or "").lower())


def _to_text(v: Any) -> str:
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    if isinstance(v, datetime):
        return v.date().isoformat()
    if isinstance(v, date):
        return v.isoformat()
    return str(v).strip()


def _to_num(v: Any, default: float = 0.0) -> float:
    if v is None or v == "":
        return default
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v).replace(",", "").replace("₹", "").replace("%", "").strip()
    try:
        return float(s)
    except ValueError:
        return default


def _to_bool(v: Any) -> bool:
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        return v != 0
    return str(v or "").strip().lower() in {"yes", "y", "true", "1", "igst"}


def _to_date(v: Any) -> str:
    """Return ISO yyyy-mm-dd ('' when blank). Accepts Excel dates/serials,
    ISO strings and Indian dd/mm/yyyy, dd-mm-yyyy, dd.mm.yyyy."""
    if v is None or v == "":
        return ""
    if isinstance(v, datetime):
        return v.date().isoformat()
    if isinstance(v, date):
        return v.isoformat()
    if isinstance(v, (int, float)):
        # Excel serial date (1900 system)
        return (date(1899, 12, 30) + timedelta(days=int(v))).isoformat()
    s = str(v).strip()
    m = re.match(r"^(\d{4})-(\d{1,2})-(\d{1,2})", s)
    if m:
        return f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"
    m = re.match(r"^(\d{1,2})[/\-.](\d{1,2})[/\-.](\d{2,4})$", s)
    if m:
        y = m.group(3)
        y = ("20" + y) if len(y) == 2 else y
        return f"{y}-{int(m.group(2)):02d}-{int(m.group(1)):02d}"
    for fmt in ("%d-%b-%Y", "%d %b %Y", "%d-%B-%Y", "%d %B %Y"):
        try:
            return datetime.strptime(s, fmt).date().isoformat()
        except ValueError:
            pass
    return s


def _convert(v: Any, kind: str) -> Any:
    if kind == "num":
        return _to_num(v)
    if kind == "int":
        n = _to_num(v, default=0)
        return int(n) if n else None
    if kind == "bool":
        return _to_bool(v)
    if kind == "date":
        return _to_date(v)
    return _to_text(v)


def _type_from_label(v: str) -> str:
    s = _norm_header(v)
    for key, label in TYPE_LABELS.items():
        if s in (_norm_header(key), _norm_header(label)):
            return key
    if s in ("proforma", "pi"):
        return "proforma"
    if s in ("invoice", "taxinvoice", ""):
        return "tax_invoice"
    return "tax_invoice"


def _status_from_label(v: str) -> str:
    s = _norm_header(v)
    for key, label in STATUS_LABELS.items():
        if s in (_norm_header(key), _norm_header(label)):
            return key
    if s in ("partiallypaid", "partialpaid"):
        return "partially_paid"
    return "draft"


async def _visible_invoice_query(user: User) -> dict:
    """Same visibility rule as GET /invoices."""
    from backend.invoicing import _all_visible_companies_filter
    q: dict = {}
    if user.role != "admin":
        if user.company_id:
            q["company_id"] = user.company_id
        else:
            q["created_by"] = user.id
    if "company_id" not in q:
        scope = await _all_visible_companies_filter(user)
        if scope:
            q["company_id"] = scope
    return q


# ─────────────────────────────────────────────────────────────────────────────
# EXPORT
# ─────────────────────────────────────────────────────────────────────────────
class ExportFullRequest(BaseModel):
    invoice_ids: List[str] = []   # empty → every invoice the user can see


def _build_workbook(invoices: List[dict], companies: Dict[str, dict],
                    clients: Dict[str, dict], payments_by_inv: Dict[str, List[dict]],
                    id_to_no: Dict[str, str]) -> BytesIO:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    HEAD_FILL = PatternFill("solid", fgColor="0D3B66")
    HEAD_FONT = Font(bold=True, color="FFFFFF", size=10)
    THIN = Side(style="thin", color="D0D7E2")
    BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
    ALT_FILL = PatternFill("solid", fgColor="F3F6FB")

    def write_sheet(ws, cols, rows, widths=None):
        ws.append([h for _, h, _ in cols])
        for ci in range(1, len(cols) + 1):
            c = ws.cell(row=1, column=ci)
            c.fill, c.font, c.border = HEAD_FILL, HEAD_FONT, BORDER
            c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        ws.row_dimensions[1].height = 30
        for ri, r in enumerate(rows, start=2):
            for ci, (key, _, kind) in enumerate(cols, start=1):
                val = r.get(key)
                if kind == "bool":
                    val = "Yes" if val else "No"
                elif kind == "num":
                    val = round(float(val or 0), 2)
                elif kind == "int":
                    val = int(val) if val not in (None, "") else None
                else:
                    val = "" if val is None else str(val)
                cell = ws.cell(row=ri, column=ci, value=val)
                cell.border = BORDER
                if kind == "num":
                    cell.number_format = "#,##0.00"
                elif kind in ("text", "date"):
                    # Keep GSTIN / HSN / phone / PIN / dates exactly as typed
                    cell.number_format = "@"
                if ri % 2 == 0:
                    cell.fill = ALT_FILL
        ws.freeze_panes = "B2" if cols[0][0] == "ref" else "A2"
        ws.auto_filter.ref = f"A1:{get_column_letter(len(cols))}{max(1, len(rows) + 1)}"
        for ci, (key, header, kind) in enumerate(cols, start=1):
            w = (widths or {}).get(key)
            if w is None:
                longest = max([len(header)] + [len(str(r.get(key) or "")) for r in rows[:500]])
                w = min(max(10, longest + 2), 45)
            ws.column_dimensions[get_column_letter(ci)].width = w

    inv_rows, item_rows, pay_rows = [], [], []
    for ref, inv in enumerate(invoices, start=1):
        comp = companies.get(inv.get("company_id") or "", {})
        cli = clients.get(inv.get("client_id") or "", {})
        extra = {k: v for k, v in inv.items()
                 if k not in _KNOWN_INVOICE_KEYS and not _is_system_key(k)
                 and not isinstance(v, (bytes, bytearray))}
        row = {
            **{k: inv.get(k) for k, _, _ in INVOICE_COLS},
            "ref": ref,
            "company_name": comp.get("name", ""),
            "company_gstin": comp.get("gstin", ""),
            "invoice_type": TYPE_LABELS.get(inv.get("invoice_type") or "tax_invoice", inv.get("invoice_type")),
            "status": STATUS_LABELS.get(inv.get("status") or "draft", inv.get("status")),
            "referred_by": cli.get("referred_by") or "",
            "original_invoice_no": id_to_no.get(inv.get("original_invoice_id") or "", ""),
            "source_invoice_id": inv.get("id", ""),
            "extra_json": json.dumps(extra, default=str, ensure_ascii=False) if extra else "",
        }
        inv_rows.append(row)
        for li, it in enumerate(inv.get("items") or [], start=1):
            item_rows.append({**it, "ref": ref, "line": li,
                              "invoice_no": inv.get("invoice_no", ""),
                              "company_name": comp.get("name", "")})
        for p in payments_by_inv.get(inv.get("id"), []):
            pay_rows.append({**p, "ref": ref,
                             "invoice_no": inv.get("invoice_no", ""),
                             "company_name": comp.get("name", "")})

    ws = wb.active
    ws.title = "Invoices"
    write_sheet(ws, INVOICE_COLS, inv_rows, {"extra_json": 30, "client_address": 40,
                                             "notes": 35, "terms_conditions": 35})
    write_sheet(wb.create_sheet("Items"), ITEM_COLS, item_rows,
                {"description": 40, "item_details": 35})
    write_sheet(wb.create_sheet("Payments"), PAYMENT_COLS, pay_rows)

    info = wb.create_sheet("Info")
    info_lines = [
        [FORMAT_MARKER, FORMAT_VERSION],
        ["Exported at", datetime.now(timezone.utc).isoformat()],
        ["Invoices", len(inv_rows)],
        ["Line items", len(item_rows)],
        ["Payments", len(pay_rows)],
        [],
        ["How to use"],
        ["1. This file can be imported back via Sales → Import → Excel / CSV. Invoices, items and payments are re-created exactly."],
        ["2. Rows in Items and Payments are linked to the Invoices sheet by 'Ref #' (or Company Name + Invoice No)."],
        ["3. You may edit values. If quantities / prices / GST % are changed, totals are recalculated automatically on import."],
        ["4. Invoices whose Company + Invoice No already exist are skipped on import (no duplicates)."],
        ["5. Do not rename the sheets or the header row."],
    ]
    for line in info_lines:
        info.append(line)
    info["A1"].font = Font(bold=True, color="0D3B66", size=12)
    info["A7"].font = Font(bold=True)
    info.column_dimensions["A"].width = 30
    info.column_dimensions["B"].width = 30

    buf = BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf


@router.post("/invoices/export-full")
async def export_invoices_full(
    data: ExportFullRequest,
    current_user: User = Depends(check_module_permission("invoicing", "view")),
):
    from backend.invoicing import _perm
    if not _perm(current_user):
        raise HTTPException(403, "Access denied")

    q = await _visible_invoice_query(current_user)
    if data.invoice_ids:
        q["id"] = {"$in": data.invoice_ids}
    invoices = await db.invoices.find(q, {"_id": 0}).to_list(100_000)
    if not invoices:
        raise HTTPException(404, "No invoices to export")

    # Keep the on-screen order when ids were supplied; else newest first.
    if data.invoice_ids:
        pos = {iid: i for i, iid in enumerate(data.invoice_ids)}
        invoices.sort(key=lambda d: pos.get(d.get("id"), 10**9))
    else:
        invoices.sort(key=lambda d: d.get("created_at") or "", reverse=True)

    comp_ids = list({i.get("company_id") for i in invoices if i.get("company_id")})
    companies = {c["id"]: c for c in await db.companies.find(
        {"id": {"$in": comp_ids}}, {"_id": 0, "id": 1, "name": 1, "gstin": 1}).to_list(10_000)}
    cli_ids = list({i.get("client_id") for i in invoices if i.get("client_id")})
    clients = {c["id"]: c for c in await db.clients.find(
        {"id": {"$in": cli_ids}}, {"_id": 0, "id": 1, "referred_by": 1}).to_list(100_000)}

    inv_ids = [i["id"] for i in invoices if i.get("id")]
    payments_by_inv: Dict[str, List[dict]] = {}
    for p in await db.payments.find({"invoice_id": {"$in": inv_ids}}, {"_id": 0}).sort(
            "payment_date", 1).to_list(500_000):
        payments_by_inv.setdefault(p.get("invoice_id"), []).append(p)

    # Resolve "Against Invoice No" for credit / debit notes, even if the
    # original invoice itself is outside the current filter.
    orig_ids = list({i.get("original_invoice_id") for i in invoices if i.get("original_invoice_id")})
    id_to_no = {i["id"]: i.get("invoice_no", "") for i in invoices if i.get("id")}
    missing = [o for o in orig_ids if o not in id_to_no]
    if missing:
        for d in await db.invoices.find({"id": {"$in": missing}}, {"_id": 0, "id": 1, "invoice_no": 1}).to_list(10_000):
            id_to_no[d["id"]] = d.get("invoice_no", "")

    buf = (await aside(_build_workbook, invoices, companies, clients, payments_by_inv, id_to_no))
    fname = f"Invoices_Full_Export_{date.today().strftime('%d-%b-%Y')}.xlsx"
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


# ─────────────────────────────────────────────────────────────────────────────
# IMPORT — parse workbook into invoice JSON (used for preview + import)
# ─────────────────────────────────────────────────────────────────────────────
def _read_sheet(ws, cols) -> List[dict]:
    rows = list(ws.iter_rows(values_only=True))
    if not rows:
        return []
    alias = {_norm_header(h): (k, kind) for k, h, kind in cols}
    alias.update({_norm_header(k): (k, kind) for k, _, kind in cols})
    mapping = {}
    for idx, h in enumerate(rows[0]):
        key = alias.get(_norm_header(h))
        if key:
            mapping[idx] = key
    out = []
    for r in rows[1:]:
        if r is None or all(v in (None, "") for v in r):
            continue
        d = {}
        for idx, (k, kind) in mapping.items():
            d[k] = _convert(r[idx] if idx < len(r) else None, kind)
        out.append(d)
    return out


def parse_full_workbook(content: bytes) -> dict:
    """Parse a workbook produced by export-full. Raises ValueError if the
    file is not in that format."""
    from openpyxl import load_workbook

    try:
        wb = load_workbook(BytesIO(content), data_only=True, read_only=True)
    except Exception as e:  # noqa: BLE001
        raise ValueError(f"Could not open Excel file: {e}")
    names = {n.lower(): n for n in wb.sheetnames}
    if "invoices" not in names or "items" not in names:
        raise ValueError("Not a full invoice export (sheets 'Invoices' and 'Items' are required).")

    inv_rows = _read_sheet(wb[names["invoices"]], INVOICE_COLS)
    item_rows = _read_sheet(wb[names["items"]], ITEM_COLS)
    pay_rows = _read_sheet(wb[names["payments"]], PAYMENT_COLS) if "payments" in names else []

    warnings: List[str] = []
    invoices: List[dict] = []
    by_ref: Dict[int, dict] = {}
    by_key: Dict[tuple, dict] = {}

    for i, r in enumerate(inv_rows, start=1):
        if not (r.get("invoice_no") or r.get("client_name")):
            continue
        ref = r.get("ref") or i
        inv = dict(r)
        inv["ref"] = ref
        # The file's Company ID belongs to the system it was exported from (maybe another
        # app); keep it only as a matching hint so it is never sent back as this
        # workspace's company_id.
        inv["exported_company_ref"] = str(inv.pop("company_id", "") or "")
        inv["invoice_type"] = _type_from_label(r.get("invoice_type", ""))
        inv["status"] = _status_from_label(r.get("status", ""))
        rp = (r.get("recurrence_pattern") or "").lower()
        inv["recurrence_pattern"] = rp if rp in ("monthly", "quarterly", "yearly") else ("monthly" if rp else "")
        inv["items"], inv["payments"] = [], []
        if r.get("extra_json"):
            try:
                extra = json.loads(r["extra_json"])
                inv["extra"] = ({k: v for k, v in extra.items() if not _is_system_key(k)}
                                if isinstance(extra, dict) else {})
            except Exception:  # noqa: BLE001
                warnings.append(f"Row {i}: 'Other Fields (JSON)' is not valid JSON — ignored.")
        inv.pop("extra_json", None)
        invoices.append(inv)
        by_ref[ref] = inv
        by_key[(_norm_header(inv.get("company_name")), str(inv.get("invoice_no") or "").strip())] = inv

    def _owner(row: dict) -> Optional[dict]:
        if row.get("ref") and row["ref"] in by_ref:
            return by_ref[row["ref"]]
        return by_key.get((_norm_header(row.get("company_name")), str(row.get("invoice_no") or "").strip()))

    for n, it in enumerate(item_rows, start=1):
        owner = _owner(it)
        if not owner:
            warnings.append(f"Items row {n + 1}: no matching invoice (Ref # / Invoice No) — skipped.")
            continue
        if not (it.get("description") or it.get("unit_price")):
            continue
        owner["items"].append({
            "line": it.get("line") or len(owner["items"]) + 1,
            "product_id": it.get("product_id") or None,
            "description": it.get("description") or "Item",
            "item_details": it.get("item_details") or "",
            "hsn_sac": it.get("hsn_sac") or None,
            "quantity": it.get("quantity") if it.get("quantity") not in (None, 0.0) else 1.0,
            "unit": it.get("unit") or "service",
            "unit_price": it.get("unit_price") or 0.0,
            "discount_pct": it.get("discount_pct") or 0.0,
            "taxable_value": it.get("taxable_value") or 0.0,
            "gst_rate": it.get("gst_rate") or 0.0,
            "cgst_rate": it.get("cgst_rate") or 0.0,
            "sgst_rate": it.get("sgst_rate") or 0.0,
            "igst_rate": it.get("igst_rate") or 0.0,
            "cgst_amount": it.get("cgst_amount") or 0.0,
            "sgst_amount": it.get("sgst_amount") or 0.0,
            "igst_amount": it.get("igst_amount") or 0.0,
            "total_amount": it.get("total_amount") or 0.0,
        })

    for n, p in enumerate(pay_rows, start=1):
        owner = _owner(p)
        if not owner:
            warnings.append(f"Payments row {n + 1}: no matching invoice — skipped.")
            continue
        if (p.get("amount") or 0) <= 0:
            continue
        owner["payments"].append({
            "payment_date": p.get("payment_date") or owner.get("invoice_date") or "",
            "amount": p["amount"],
            "payment_mode": p.get("payment_mode") or "other",
            "payment_type": (p.get("payment_type") or "").lower() or None,
            "reference_no": p.get("reference_no") or "",
            "notes": p.get("notes") or "",
        })

    for inv in invoices:
        inv["items"].sort(key=lambda x: x.get("line") or 0)
        for it in inv["items"]:
            it.pop("line", None)
        if not inv["items"]:
            warnings.append(f"Invoice {inv.get('invoice_no') or inv['ref']}: has no line items.")

    return {
        "mode": "full",
        "source": IMPORT_SOURCE,
        "source_label": "Taskosphere Full Export (invoices + items + payments)",
        "invoices": invoices,
        "firms": [], "clients": [], "items": [],
        "stats": {
            "firms": len({_norm_header(i.get("company_name")) for i in invoices}),
            "clients": len({_norm_header(i.get("client_name")) for i in invoices}),
            "items": sum(len(i["items"]) for i in invoices),
            "invoices": len(invoices),
            "payments": sum(len(i["payments"]) for i in invoices),
        },
        "warnings": warnings[:100],
    }


@router.post("/invoices/import-full/preview")
async def preview_full_import(
    file: UploadFile = File(...),
    current_user: User = Depends(check_module_permission("invoicing", "create")),
):
    from backend.invoicing import _perm
    if not _perm(current_user):
        raise HTTPException(403, "Access denied")
    content = await read_upload(file, refuse=True)
    try:
        return (await aside(parse_full_workbook, content))
    except ValueError as e:
        raise HTTPException(400, str(e))


# ─────────────────────────────────────────────────────────────────────────────
# IMPORT — create invoices (same pipeline as POST /invoices)
# ─────────────────────────────────────────────────────────────────────────────
class ImportFullRequest(BaseModel):
    invoices: List[dict] = []
    company_id: str = ""          # optional override: put every invoice into this company
    # Company Name in the file → company id here (chosen on the preview screen).
    company_map: Dict[str, str] = {}
    skip_duplicates: bool = True


class ImportFullResult(BaseModel):
    invoices_imported: int = 0
    invoices_skipped: int = 0
    clients_imported: int = 0
    clients_updated: int = 0
    payments_imported: int = 0
    errors: List[str] = []
    warnings: List[str] = []


_TOTAL_KEYS = ("subtotal", "total_discount", "total_taxable", "total_cgst",
               "total_sgst", "total_igst", "total_gst", "grand_total")


async def _resolve_company(inv: dict, override: str, cache: dict, company_map: Optional[Dict[str, str]] = None) -> Optional[dict]:
    if not cache:
        for c in await db.companies.find({}, {"_id": 0, "id": 1, "name": 1, "gstin": 1}).to_list(10_000):
            cache.setdefault("by_id", {})[c["id"]] = c
            cache.setdefault("by_name", {})[_norm_header(c.get("name"))] = c
            if c.get("gstin"):
                cache.setdefault("by_gstin", {})[str(c["gstin"]).strip().upper()] = c
    by_id, by_name, by_gstin = cache.get("by_id", {}), cache.get("by_name", {}), cache.get("by_gstin", {})
    if override:
        return by_id.get(override)
    mapped = (company_map or {}).get(str(inv.get("company_name") or "").strip())
    if mapped:
        return by_id.get(mapped)
    return (by_id.get(inv.get("exported_company_ref") or inv.get("company_id") or "")
            or by_gstin.get(str(inv.get("company_gstin") or "").strip().upper())
            or by_name.get(_norm_header(inv.get("company_name"))))


@router.post("/invoices/import-full", response_model=ImportFullResult)
async def import_invoices_full(
    data: ImportFullRequest,
    current_user: User = Depends(check_module_permission("invoicing", "create")),
):
    from backend.invoicing import (
        _company_has_gst, _compute_invoice_totals, _mark_government_fee_items_billed,
        _perm, recalculate_invoice_accounting, sync_invoice_journal_entry,
        sync_payment_journal_entry,
    )
    if not _perm(current_user):
        raise HTTPException(403, "Access denied")

    res = ImportFullResult()
    now = datetime.now(timezone.utc).isoformat()
    comp_cache: dict = {}
    gst_cache: Dict[str, bool] = {}

    # Client lookup maps (one round-trip per chunk)
    all_clients = await db.clients.find(
        {}, {"_id": 0, "id": 1, "company_name": 1, "gstin": 1, "client_gstin": 1}).to_list(200_000)
    cli_by_id = {c["id"]: c for c in all_clients if c.get("id")}
    cli_by_gstin = {}
    for c in all_clients:
        g = str(c.get("gstin") or c.get("client_gstin") or "").strip().upper()
        if g:
            cli_by_gstin.setdefault(g, c)
    cli_by_name = {_norm_header(c.get("company_name")): c for c in all_clients if c.get("company_name")}

    # Originals first so credit/debit notes in the same chunk can link to them
    ordered = sorted(data.invoices, key=lambda i: 1 if i.get("invoice_type") in ("credit_note", "debit_note") else 0)

    for inv in ordered:
        label = inv.get("invoice_no") or f"Ref {inv.get('ref')}"
        try:
            company = await _resolve_company(inv, data.company_id, comp_cache, data.company_map)
            if not company:
                res.errors.append(f"{label}: company '{inv.get('company_name') or inv.get('company_id')}' "
                                  f"not found — choose a target company and import again.")
                continue
            company_id = company["id"]
            inv_no = str(inv.get("invoice_no") or "").strip()
            if inv_no and await db.invoices.find_one({"company_id": company_id, "invoice_no": inv_no}, {"_id": 1}):
                if data.skip_duplicates:
                    res.invoices_skipped += 1
                    continue
                res.errors.append(f"{label}: invoice number already exists in {company.get('name')}.")
                continue
            if not inv_no:
                from backend.invoicing import _next_invoice_no
                prefix = {"proforma": "PRO", "estimate": "EST", "credit_note": "CN",
                          "debit_note": "DN"}.get(inv.get("invoice_type"), "INV")
                inv_no = await _next_invoice_no(prefix=prefix, company_id=company_id, separator="/",
                                                include_fy=True, fy_format="short", include_month=False,
                                                number_padding=3, invoice_type=inv.get("invoice_type"))

            # ── Client: keep link if it exists, else match by GSTIN / name, else create
            client_name = str(inv.get("client_name") or "").strip() or "Unknown"
            gstin = str(inv.get("client_gstin") or "").strip().upper()
            # A row from our own export with a blank Client ID was not linked to a
            # client record originally (e.g. credit notes) — keep it unlinked.
            link_client = bool(inv.get("client_id")) or not inv.get("source_invoice_id")
            client = None
            if link_client:
                client = (cli_by_id.get(inv.get("client_id") or "")
                          or (cli_by_gstin.get(gstin) if gstin else None)
                          or cli_by_name.get(_norm_header(client_name)))
            if link_client and not client:
                client = {
                    "id": str(uuid.uuid4()), "company_name": client_name,
                    "email": inv.get("client_email") or "", "phone": inv.get("client_phone") or "",
                    "address": inv.get("client_address") or "", "state": inv.get("client_state") or "",
                    "pincode": inv.get("client_pincode") or "",
                    "gstin": gstin, "client_gstin": gstin,
                    "referred_by": inv.get("referred_by") or None,
                    "client_type": "other", "status": "active",
                    "imported_from": IMPORT_SOURCE, "created_by": current_user.id,
                    "created_at": now, "updated_at": now,
                }
                await db.clients.insert_one({**client})
                client.pop("_id", None)
                cli_by_id[client["id"]] = client
                cli_by_name[_norm_header(client_name)] = client
                if gstin:
                    cli_by_gstin[gstin] = client
                res.clients_imported += 1

            # ── Credit / debit note → link to its original invoice
            original_invoice_id = None
            if inv.get("original_invoice_no"):
                orig = await db.invoices.find_one(
                    {"company_id": company_id, "invoice_no": str(inv["original_invoice_no"]).strip()},
                    {"_id": 0, "id": 1})
                if orig:
                    original_invoice_id = orig["id"]
                else:
                    res.warnings.append(f"{label}: original invoice '{inv['original_invoice_no']}' not found.")

            inv_type = inv.get("invoice_type") or "tax_invoice"
            inv_date = inv.get("invoice_date") or date.today().isoformat()
            doc: Dict[str, Any] = {}
            # Extra (non-standard) fields first, so dedicated columns win
            for k, v in (inv.get("extra") or {}).items():
                if not _is_system_key(k):
                    doc[k] = v
            doc.update({
                "id": str(uuid.uuid4()),
                "invoice_no": inv_no,
                "invoice_type": inv_type,
                "company_id": company_id,
                "client_id": client["id"] if client else None,
                "lead_id": inv.get("lead_id") or None,
                "quotation_id": inv.get("quotation_id") or None,
                "client_name": client_name,
                "client_address": inv.get("client_address") or "",
                "client_email": inv.get("client_email") or "",
                "client_phone": inv.get("client_phone") or "",
                "client_gstin": inv.get("client_gstin") or "",
                "client_state": inv.get("client_state") or "",
                "client_state_code": inv.get("client_state_code") or "",
                "client_pincode": inv.get("client_pincode") or "",
                "invoice_date": inv_date,
                "due_date": inv.get("due_date") or "",
                "supply_state": inv.get("supply_state") or "",
                "supply_state_code": inv.get("supply_state_code") or "",
                "supply_pincode": inv.get("supply_pincode") or "",
                "is_interstate": bool(inv.get("is_interstate")),
                "items": inv.get("items") or [],
                "gst_rate": float(inv["gst_rate"]) if inv.get("gst_rate") not in (None, "") else 18.0,
                "discount_amount": float(inv.get("discount_amount") or 0),
                "shipping_charges": float(inv.get("shipping_charges") or 0),
                "other_charges": float(inv.get("other_charges") or 0),
                "advance_received": float(inv.get("advance_received") or 0),
                "payment_terms": inv.get("payment_terms") or "",
                "notes": inv.get("notes") or "",
                "terms_conditions": inv.get("terms_conditions") or "",
                "reference_no": inv.get("reference_no") or "",
                "is_recurring": bool(inv.get("is_recurring")),
                "recurrence_pattern": inv.get("recurrence_pattern") or "monthly",  # model default
                "recurrence_end": inv.get("recurrence_end") or None,
                "next_invoice_date": inv.get("next_invoice_date") or None,
                "status": inv.get("status") or "draft",
                # Blank = "use the company's Invoice Settings design", same as the original
                "invoice_template": inv.get("invoice_template") or "",
                "invoice_theme": inv.get("invoice_theme") or "",
                "invoice_custom_color": inv.get("invoice_custom_color") or "",
                "amount_paid": 0.0, "amount_due": 0.0, "pdf_drive_link": "",
                "imported_from": IMPORT_SOURCE,
                "created_by": current_user.id, "created_at": now, "updated_at": now,
            })
            if original_invoice_id:
                doc["original_invoice_id"] = original_invoice_id
            if inv.get("reason"):
                doc["reason"] = inv["reason"]
            if not doc["items"]:
                doc["items"] = [{"description": f"Imported – {inv_no}", "quantity": 1,
                                 "unit_price": float(inv.get("total_taxable") or inv.get("grand_total") or 0),
                                 "gst_rate": 0.0}]

            # ── Totals: same engine as POST /invoices. If the result matches the
            #    exported Grand Total, keep the exported figures verbatim (exact
            #    same invoice); if the file was edited, the recomputed figures win.
            exported_items = [dict(i) for i in doc["items"]]
            company_gst = gst_cache.get(company_id)
            if company_gst is None:
                company_gst = gst_cache[company_id] = await _company_has_gst(company_id)
            doc = _compute_invoice_totals(doc, company_gst)
            exported_grand = inv.get("grand_total")
            if exported_grand not in (None, "") and abs(float(exported_grand) - doc["grand_total"]) <= 0.05:
                merged = []
                for computed, orig in zip(doc["items"], exported_items):
                    m = dict(computed)
                    for k in ("taxable_value", "cgst_rate", "sgst_rate", "igst_rate",
                              "cgst_amount", "sgst_amount", "igst_amount", "total_amount"):
                        if orig.get(k) not in (None, ""):
                            m[k] = float(orig[k])
                    merged.append(m)
                doc["items"] = merged
                for k in _TOTAL_KEYS:
                    if inv.get(k) not in (None, ""):
                        doc[k] = round(float(inv[k]), 2)
            elif exported_grand not in (None, "", 0, 0.0):
                res.warnings.append(
                    f"{label}: totals recalculated from items ({doc['grand_total']:.2f} vs file {float(exported_grand):.2f}).")

            await db.invoices.insert_one({**doc})
            await _mark_government_fee_items_billed(doc)
            await sync_invoice_journal_entry(doc["id"])

            # ── Payments (each gets its own ledger entry, like POST /payments)
            payments = list(inv.get("payments") or [])
            exported_paid = float(inv.get("amount_paid") or 0)
            if not payments and exported_paid > 0 and inv_type == "tax_invoice" and doc["status"] != "cancelled":
                payments = [{"payment_date": inv_date, "amount": exported_paid, "payment_mode": "other",
                             "payment_type": "payment", "reference_no": "",
                             "notes": "Opening receipt carried over from Excel import"}]
            for p in payments:
                ptype = str(p.get("payment_type") or "").lower() or None
                if ptype is not None and ptype not in ("advance", "partial", "payment"):
                    ptype = "payment"
                pay = {
                    "id": str(uuid.uuid4()), "invoice_id": doc["id"], "company_id": company_id,
                    "client_name": client_name, "amount": round(float(p.get("amount") or 0), 2),
                    "payment_date": p.get("payment_date") or inv_date,
                    "payment_mode": p.get("payment_mode") or "other", "payment_type": ptype,
                    "reference_no": p.get("reference_no") or "", "notes": p.get("notes") or "",
                    "imported_from": IMPORT_SOURCE,
                    "created_by": current_user.id, "created_at": now,
                }
                if pay["amount"] <= 0:
                    continue
                await db.payments.insert_one({**pay})
                await sync_payment_journal_entry(pay["id"])
                res.payments_imported += 1

            # ── Paid / Due / auto-status from the canonical AR engine
            recalced = await recalculate_invoice_accounting(doc["id"])
            if recalced is None and inv_type != "tax_invoice":
                paid = round(sum(float(p.get("amount") or 0) for p in payments), 2) or exported_paid
                due = (float(inv["amount_due"]) if inv.get("amount_due") not in (None, "")
                       else round(max(doc["grand_total"] - paid, 0.0), 2))
                await db.invoices.update_one({"id": doc["id"]},
                                             {"$set": {"amount_paid": paid, "amount_due": due}})
            if original_invoice_id:
                await recalculate_invoice_accounting(original_invoice_id)
            res.invoices_imported += 1
        except Exception as e:  # noqa: BLE001
            logger.exception("Full import failed for %s", label)
            res.errors.append(f"{label}: {e}")

    res.errors = res.errors[:100]
    res.warnings = res.warnings[:100]
    logger.info("Full Excel import: %s imported, %s skipped, %s errors",
                res.invoices_imported, res.invoices_skipped, len(res.errors))
    return res
