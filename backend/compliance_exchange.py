"""Compliance Tracker: "Referred By" / "Auditor" for each client, and the full tracker as one Excel workbook.

``GET  /compliance/export-full``  writes every compliance, client row, monthly status, comment and government fee.
``POST /compliance/import-full``  reads that workbook back, here or in another OneNexa / Taskosphere install.

Import rules: rows are matched by id, then by name; a record changed here after the file was made is kept as it is;
a client's Referred By / Auditor is filled only when blank; nothing is ever deleted.
"""
import io
import json
import uuid
from datetime import date, datetime
from typing import Optional

from fastapi import Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import StreamingResponse

from backend.compliance import STATUSES, _now, db, get_allowed_categories, router
from backend.dependencies import check_module_permission
from backend.models import User
from backend.request_speed import aside

PARTY = ("referred_by", "auditor")
STATUS_LABEL = {"not_started": "Not Started", "in_progress": "In Progress", "completed": "Completed",
                "filed": "Filed", "na": "N/A"}
STATUS_KEY = {v.lower(): k for k, v in STATUS_LABEL.items()}
MAX_BYTES = 15 * 1024 * 1024

# (workbook column, stored field). Every other stored field follows under its own name, so nothing is left behind.
SHEETS = {
    "Compliances": [("Compliance", "name"), ("Category", "category"), ("Frequency", "frequency"),
                    ("FY", "fy_year"), ("Period", "period_label"), ("Due Date", "due_date"),
                    ("Description", "description")],
    "Clients": [("Compliance", "compliance_name"), ("FY", "fy_year"), ("Client Name", "client_name"),
                ("Referred By", "referred_by"), ("Auditor", "auditor"), ("Status", "status"),
                ("Assigned To", "assigned_to_name"), ("Payment Date", "payment_date"),
                ("Govt Fee", "govt_fees_amount"), ("SRN", "govt_fees_srn"), ("Applicable", "applicability"),
                ("Reimbursed", "reimbursed"), ("Reimbursed Amount", "reimbursed_amount"), ("Notes", "notes"),
                ("Monthly Statuses", "monthly_statuses"), ("Monthly Notes", "monthly_notes")],
    "Comments": [("Compliance", "compliance_name"), ("Client Name", "client_name"), ("Author", "author_name"),
                 ("Comment", "text"), ("Date", "created_at")],
    "Govt Fee Payments": [("Client Name", "client_name"), ("Title", "title"), ("Category", "category"),
                          ("Period", "period_label"), ("FY", "fy_year"), ("Due Date", "due_date"),
                          ("Payment Date", "payment_date"), ("Amount", "amount"), ("SRN", "srn"),
                          ("Status", "status"), ("Notes", "notes")],
}
# Shown for people reading the file; not stored on the record itself.
DERIVED = {"Clients": ("compliance_name", "fy_year", "assigned_to_name", "monthly_assigned_names"),
           "Comments": ("compliance_name",), "Govt Fee Payments": ("client_name",), "Compliances": ()}


def _norm(value) -> str:
    return " ".join(str(value or "").split()).casefold()


async def parties_for(rows: list) -> dict:
    """{assignment id: {"referred_by", "auditor"}} from the client, else what an import left on the row."""
    ids = list({r.get("client_id") for r in rows if r.get("client_id")})
    clients = await db.clients.find({"id": {"$in": ids}}, {"_id": 0, "id": 1, "referred_by": 1, "auditor": 1}
                                    ).to_list(len(ids) or 1) if ids else []
    by_id = {c["id"]: c for c in clients}
    return {r["id"]: {f: str((by_id.get(r.get("client_id")) or {}).get(f) or r.get(f) or "").strip() for f in PARTY}
            for r in rows}


async def filter_by_party(compliance_id: str, query: dict, search: Optional[str], referred_by: Optional[str],
                          auditor: Optional[str]) -> dict:
    """Narrow ``query`` by search text (client, referrer or auditor) and the two filters; return their choices."""
    rows = await db.compliance_assignments.find(
        {"compliance_id": compliance_id},
        {"_id": 0, "id": 1, "client_id": 1, "client_name": 1, "referred_by": 1, "auditor": 1}).to_list(20000)
    parties = await parties_for(rows)
    options = {}
    for field in PARTY:
        names = {}
        for p in parties.values():
            if p[field]:
                names.setdefault(_norm(p[field]), p[field])
        options[field] = sorted(names.values(), key=str.casefold)
    text = _norm(search)
    if text or referred_by or auditor:
        query["id"] = {"$in": [
            r["id"] for r in rows
            if (not referred_by or _norm(parties[r["id"]]["referred_by"]) == _norm(referred_by))
            and (not auditor or _norm(parties[r["id"]]["auditor"]) == _norm(auditor))
            and (not text or any(text in _norm(v) for v in (r.get("client_name"), *parties[r["id"]].values())))
        ]}
    return options


# ── Export ───────────────────────────────────────────────────────────────────

def _cell(value):
    if isinstance(value, (dict, list)):
        return "json:" + json.dumps(value, default=str, ensure_ascii=False) if value else None
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return value


def build_workbook(data: dict) -> bytes:
    from openpyxl import Workbook
    from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
    from openpyxl.styles import Alignment, Font, PatternFill

    book = Workbook()
    book.remove(book.active)
    for title, columns in SHEETS.items():
        rows = data.get(title, [])
        known = {key for _, key in columns}
        extra = sorted({k for r in rows for k in r if k not in known and k != "_id"})
        all_columns = columns + [(k, k) for k in extra]
        sheet = book.create_sheet(title)
        sheet.append([label for label, _ in all_columns])
        for row in rows:
            values = []
            for _, key in all_columns:
                value = row.get(key)
                if key == "status" and title == "Clients":
                    value = STATUS_LABEL.get(value, value)
                value = _cell(value)
                values.append(ILLEGAL_CHARACTERS_RE.sub("", value) if isinstance(value, str) else value)
            sheet.append(values)
            for cell in sheet[sheet.max_row]:
                if isinstance(cell.value, str):
                    cell.data_type = "s"  # typed text, never a formula
        for index, cell in enumerate(sheet[1], 1):
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = PatternFill("solid", fgColor="0D3B66")
            cell.alignment = Alignment(vertical="center")
            letter = cell.column_letter
            sheet.column_dimensions[letter].width = 40 if all_columns[index - 1][1] in ("client_name", "text", "name") else 18
        sheet.freeze_panes = "A2"
        sheet.auto_filter.ref = sheet.dimensions
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


async def collect(compliance_id: Optional[str], allowed: Optional[list]) -> dict:
    query: dict = {}
    if compliance_id:
        query["id"] = compliance_id
    if allowed is not None:
        query["category"] = {"$in": allowed}
    masters = await db.compliance_masters.find(query, {"_id": 0}).sort("name", 1).to_list(5000)
    by_id = {m["id"]: m for m in masters}
    rows = await db.compliance_assignments.find({"compliance_id": {"$in": list(by_id)}}, {"_id": 0}
                                                ).sort("client_name", 1).to_list(100000)
    comments = await db.compliance_comments.find({"compliance_id": {"$in": list(by_id)}}, {"_id": 0}
                                                 ).sort("created_at", 1).to_list(100000)
    users = await db.users.find({}, {"_id": 0, "id": 1, "full_name": 1}).to_list(5000)
    names = {u["id"]: u.get("full_name") or "" for u in users}
    parties = await parties_for(rows)
    for row in rows:
        master = by_id.get(row.get("compliance_id"), {})
        row.update({f: v for f, v in parties[row["id"]].items() if v})
        row["compliance_name"] = master.get("name")
        row["fy_year"] = master.get("fy_year")
        row["assigned_to_name"] = names.get(row.get("assigned_to"), "")
        if row.get("monthly_assigned"):
            row["monthly_assigned_names"] = {m: names.get(u, "") for m, u in row["monthly_assigned"].items()}
    for comment in comments:
        comment["compliance_name"] = by_id.get(comment.get("compliance_id"), {}).get("name")
        comment["author_name"] = names.get(comment.get("author_id")) or comment.get("author_name")

    fees = []
    if not compliance_id:  # one-off government fees belong to the tracker as a whole
        fee_query = {} if allowed is None else {"category": {"$in": allowed}}
        fees = await db.standalone_govt_fees.find(fee_query, {"_id": 0}).sort("created_at", 1).to_list(100000)
        ids = list({f.get("client_id") for f in fees if f.get("client_id")})
        clients = await db.clients.find({"id": {"$in": ids}}, {"_id": 0, "id": 1, "company_name": 1}
                                        ).to_list(len(ids) or 1) if ids else []
        client_names = {c["id"]: c.get("company_name") for c in clients}
        for fee in fees:
            fee["client_name"] = client_names.get(fee.get("client_id")) or fee.get("client_name")
    return {"Compliances": masters, "Clients": rows, "Comments": comments, "Govt Fee Payments": fees}


@router.get("/export-full")
async def export_full(
    compliance_id: Optional[str] = Query(None),
    current_user: User = Depends(check_module_permission("compliance", "view")),
):
    perms = current_user.permissions if isinstance(current_user.permissions, dict) else (
        current_user.permissions.model_dump() if current_user.permissions else {})
    if current_user.role != "admin" and not perms.get("can_view_compliance", False):
        raise HTTPException(403, "You do not have permission to export the Compliance Tracker")
    content = (await aside(build_workbook, await collect(compliance_id, get_allowed_categories(current_user))))
    name = f"compliance-tracker-{date.today().isoformat()}.xlsx"
    return StreamingResponse(
        io.BytesIO(content),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{name}"'})


# ── Import ───────────────────────────────────────────────────────────────────

def read_workbook(content: bytes) -> dict:
    from openpyxl import load_workbook
    try:
        book = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    except Exception as exc:
        raise HTTPException(400, f"Could not read the Excel file: {exc}")
    if "Compliances" not in book.sheetnames or "Clients" not in book.sheetnames:
        raise HTTPException(400, "This is not a full tracker export. Use the file made by \"Export full tracker\".")
    data = {}
    for title, columns in SHEETS.items():
        data[title] = []
        if title not in book.sheetnames:
            continue
        labels = dict(columns)
        rows = book[title].iter_rows(values_only=True)
        keys = [labels.get(h, h) for h in next(rows, [])]
        for values in rows:
            row = {}
            for key, value in zip(keys, values):
                if not key or value is None or value == "":
                    continue
                if isinstance(value, str) and value.startswith("json:"):
                    try:
                        value = json.loads(value[5:])
                    except ValueError:
                        pass
                if isinstance(value, (datetime, date)):
                    value = value.isoformat()[:10]
                if key == "status" and title == "Clients":
                    value = STATUS_KEY.get(str(value).strip().lower(), str(value).strip().lower())
                row[key] = value
            if row:
                data[title].append(row)
    return data


def _newer_here(existing: dict, incoming: dict) -> bool:
    return str(existing.get("updated_at") or "") > str(incoming.get("updated_at") or "")


def _stored(sheet: str, row: dict) -> dict:
    return {k: v for k, v in row.items() if k not in DERIVED[sheet] and k not in ("_id", "id")}


async def _save(collection, existing: Optional[dict], doc: dict, counts: dict, label: str):
    if existing is None:
        await collection.insert_one({**doc, "_id": doc["id"]})
        counts[f"{label}_added"] += 1
    elif _newer_here(existing, doc):
        counts[f"{label}_kept"] += 1
    else:
        changes = {k: v for k, v in doc.items() if k != "id" and existing.get(k) != v}
        if changes:
            await collection.update_one({"id": existing["id"]}, {"$set": changes})
            counts[f"{label}_updated"] += 1


async def load(data: dict, user_id: str, allowed: Optional[list]) -> dict:
    counts = {f"{a}_{b}": 0 for a in ("compliances", "clients", "comments", "fees")
              for b in ("added", "updated", "kept")}
    counts["clients_filled"] = 0
    unmatched = set()

    users = await db.users.find({}, {"_id": 0, "id": 1, "full_name": 1}).to_list(5000)
    user_ids = {u["id"] for u in users}
    user_by_name = {_norm(u.get("full_name")): u["id"] for u in users if u.get("full_name")}

    def user_for(uid, name):
        return uid if uid in user_ids else user_by_name.get(_norm(name))

    clients = await db.clients.find({}, {"_id": 0, "id": 1, "company_name": 1, "referred_by": 1, "auditor": 1}
                                    ).to_list(100000)
    client_by_id = {c["id"]: c for c in clients}
    client_by_name = {_norm(c.get("company_name")): c for c in clients if c.get("company_name")}

    def client_for(row):
        return client_by_id.get(row.get("client_id")) or client_by_name.get(_norm(row.get("client_name")))

    # Compliances
    masters = await db.compliance_masters.find({}, {"_id": 0}).to_list(5000)
    master_by_id = {m["id"]: m for m in masters}

    def master_key(m):
        return tuple(_norm(m.get(f)) for f in ("name", "category", "fy_year", "period_label"))

    master_by_key = {master_key(m): m for m in masters}
    master_ids = {}
    for row in data["Compliances"]:
        if not row.get("name"):
            continue
        category = str(row.get("category") or "OTHER")
        if allowed is not None and category not in allowed:
            continue
        existing = master_by_id.get(row.get("id")) or master_by_key.get(master_key(row))
        new_id = existing["id"] if existing else str(row.get("id") or uuid.uuid4())
        doc = {**_stored("Compliances", row), "id": new_id, "category": category}
        if not existing:
            doc.setdefault("created_at", _now())
            doc["created_by"] = user_for(doc.get("created_by"), None) or user_id
        else:
            doc.pop("created_by", None)
        await _save(db.compliance_masters, existing, doc, counts, "compliances")
        master_ids[row.get("id")] = new_id

    # Client rows
    existing_rows = await db.compliance_assignments.find(
        {"compliance_id": {"$in": list(master_ids.values())}}, {"_id": 0}).to_list(100000)
    by_client = {(a["compliance_id"], a.get("client_id")): a for a in existing_rows}
    by_name = {(a["compliance_id"], _norm(a.get("client_name"))): a for a in existing_rows}
    used_ids = {a["id"] for a in await db.compliance_assignments.find({}, {"_id": 0, "id": 1}).to_list(200000)}
    row_ids, client_ids = {}, {}
    for row in data["Clients"]:
        cid = master_ids.get(row.get("compliance_id"))
        name = str(row.get("client_name") or "").strip()
        if not cid or not name:
            continue
        client = client_for(row)
        client_id = client["id"] if client else f"name:{_norm(name)}"
        if client:
            fill = {f: row[f] for f in PARTY if row.get(f) and not str(client.get(f) or "").strip()}
            if fill:
                await db.clients.update_one({"id": client["id"]}, {"$set": fill})
                client.update(fill)
                counts["clients_filled"] += 1
        else:
            unmatched.add(name)
        existing = by_client.get((cid, client_id)) or by_name.get((cid, _norm(name)))
        new_id = existing["id"] if existing else str(row.get("id") or uuid.uuid4())
        if not existing and new_id in used_ids:
            new_id = str(uuid.uuid4())
        status = row.get("status") if row.get("status") in STATUSES else "not_started"
        doc = {**_stored("Clients", row), "id": new_id, "compliance_id": cid, "client_name": name, "status": status,
               "client_id": existing.get("client_id") or client_id if existing else client_id,
               "assigned_to": user_for(row.get("assigned_to"), row.get("assigned_to_name"))}
        if client:
            for f in PARTY:  # the client record holds these
                doc.pop(f, None)
        if row.get("monthly_assigned"):
            assigned_names = row.get("monthly_assigned_names") or {}
            doc["monthly_assigned"] = {m: u for m, u in (
                (m, user_for(u, assigned_names.get(m))) for m, u in row["monthly_assigned"].items()) if u}
        doc.pop("updated_by", None)
        if doc["assigned_to"] is None:
            doc.pop("assigned_to")
        await _save(db.compliance_assignments, existing, doc, counts, "clients")
        used_ids.add(new_id)
        by_client[(cid, client_id)] = by_name[(cid, _norm(name))] = existing or doc
        row_ids[row.get("id")] = new_id
        client_ids[row.get("client_id")] = doc["client_id"]

    # Comments
    seen = {c["id"]: c for c in await db.compliance_comments.find({}, {"_id": 0}).to_list(100000)}
    for row in data["Comments"]:
        cid = master_ids.get(row.get("compliance_id"))
        if not cid or not row.get("text"):
            continue
        client = client_for(row)
        doc = {**_stored("Comments", row), "id": str(row.get("id") or uuid.uuid4()), "compliance_id": cid,
               "client_id": client_ids.get(row.get("client_id")) or (client or {}).get("id") or row.get("client_id"),
               "assignment_id": row_ids.get(row.get("assignment_id"), row.get("assignment_id")),
               "author_id": user_for(row.get("author_id"), row.get("author_name")) or row.get("author_id")}
        await _save(db.compliance_comments, seen.get(doc["id"]), doc, counts, "comments")

    # One-off government fees
    seen = {f["id"]: f for f in await db.standalone_govt_fees.find({}, {"_id": 0}).to_list(100000)}
    for row in data["Govt Fee Payments"]:
        client = client_for(row)
        if not row.get("title") or (allowed is not None and row.get("category") not in allowed):
            continue
        if not client:
            unmatched.add(str(row.get("client_name") or row.get("title")))
        doc = {**_stored("Govt Fee Payments", row), "id": str(row.get("id") or uuid.uuid4()),
               "client_id": client["id"] if client else row.get("client_id"), "is_standalone": True}
        doc["created_by"] = user_for(doc.get("created_by"), None) or user_id
        await _save(db.standalone_govt_fees, seen.get(doc["id"]), doc, counts, "fees")

    return {**counts, "clients_not_in_db": sorted(unmatched)[:50], "clients_not_in_db_count": len(unmatched)}


@router.post("/import-full")
async def import_full(
    file: UploadFile = File(...),
    current_user: User = Depends(check_module_permission("compliance", "create")),
):
    perms = current_user.permissions if isinstance(current_user.permissions, dict) else (
        current_user.permissions.model_dump() if current_user.permissions else {})
    if current_user.role != "admin" and not perms.get("can_manage_compliance", False):
        raise HTTPException(403, "You do not have permission to import the Compliance Tracker")
    content = await file.read(MAX_BYTES + 1)
    if len(content) > MAX_BYTES:
        raise HTTPException(413, "The file is larger than 15 MB")
    return await load((await aside(read_workbook, content)), current_user.id, get_allowed_categories(current_user, write=True))
