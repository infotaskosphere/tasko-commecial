import logging
from typing import Dict, Any, List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel
from backend.dependencies import get_current_user

# Import our new modules
from backend.platform.tenant_manager import TenantManager
from backend.platform.feature_manager import FeatureManager
from backend.copilot.action_engine import ActionEngine
from backend.search.enterprise_search import EnterpriseSearch
from backend.exports.json_export import JSONExport
from backend.exports.xml_export import XMLExport
from backend.exports.pdf_export import PDFExport
from backend.licensing.activation_engine import ActivationEngine

logger = logging.getLogger("api_v2")
router = APIRouter(prefix="/v2", tags=["enterprise_api_v2"])

# --- Request Schemas ---

class CreateTenantRequest(BaseModel):
    id: str
    name: str
    schema_type: Optional[str] = "isolated"
    settings: Optional[Dict[str, Any]] = None

class CopilotActionRequest(BaseModel):
    action_type: str
    details: Dict[str, Any]

class ActivateLicenseRequest(BaseModel):
    license_key: str


# --- PLATFORM ROUTES ---

@router.post("/platform/tenant")
async def api_create_tenant(body: CreateTenantRequest, user=Depends(get_current_user)):
    """SaaS Admin: Creates or overrides a tenant's deployment details."""
    role = getattr(user, "role", "staff")
    if role != "admin":
        raise HTTPException(status_code=403, detail="SaaS Administrative rights are required.")
    tenant = await TenantManager.create_tenant(body.id, body.name, body.schema_type, body.settings)
    return {"status": "SUCCESS", "tenant": tenant}


# --- COPILOT ROUTES ---

@router.post("/copilot/action")
async def api_copilot_action(body: CopilotActionRequest, user=Depends(get_current_user)):
    """User approval confirmation to run ledger/invoice changes."""
    user_id = getattr(user, "id", "system")
    company_id = getattr(user, "company_id", "default_comp")
    result = await ActionEngine.confirm_and_execute_action(user_id, company_id, body.action_type, body.details)
    return result


# --- ENTERPRISE SEARCH ---

@router.get("/search")
async def api_enterprise_search(
    query: str = Query(..., min_length=1),
    category: Optional[str] = Query("all"),
    company_id: Optional[str] = Query(None),
    user=Depends(get_current_user)
):
    """Universal search across clients (companies), directors/individuals,
    tasks, compliance assignments, uploaded documents and ledger entries.

    NOTE: this used to force a `company_id` of "default_comp" (an attribute
    real users don't have) and only searched OCR text + the legacy `journals`
    collection, so searching a company or a person's name always returned
    "No records found". Entity groups are not tenant-scoped in this codebase;
    only the document/ledger groups accept an optional company_id.
    """
    resolved_company = company_id or getattr(user, "company_id", None)
    results = await EnterpriseSearch.global_enterprise_search(
        resolved_company, query, category or "all"
    )
    return results


@router.get("/search/client/{client_id}")
async def api_search_client_profile(client_id: str, user=Depends(get_current_user)):
    """360-degree profile behind a clicked search result: the company, who it
    is assigned to, its directors, its compliances and its tasks."""
    profile = await EnterpriseSearch.client_360(client_id)
    if not profile:
        raise HTTPException(status_code=404, detail="Client not found")
    return profile


# --- DYNAMIC EXPORTS ---

@router.get("/exports/ledger")
async def api_export_ledger(
    format: str = Query("json"),
    company_id: str = Query(""),
    date_from: Optional[str] = Query(None),
    date_to: Optional[str] = Query(None),
    user=Depends(get_current_user)
):
    """Exports corporate journals in Excel, XML, JSON or PDF formats.

    NOTE: this used to ignore the company_id/date_from/date_to query params
    the frontend actually sends, fall back to a non-existent user.company_id
    attribute, and read from `db.journals` — a collection nothing in the live
    app writes to except a rarely-used Copilot action logger — so every
    export came back empty regardless of company or period. It now reads the
    real `journal_entries` + `journal_lines` collections (the same source the
    General Ledger drill-down and Trial Balance already use correctly),
    scoped to the requested company and date range.
    """
    from backend.dependencies import db
    from backend.accounting_core import _reconcile_one_book, _reconcile_all_books, _all_book_ids

    if company_id:
        await _reconcile_one_book(company_id)
    else:
        await _reconcile_all_books(await _all_book_ids())

    entry_q: dict = {}
    if company_id:
        entry_q["company_id"] = company_id
    if date_from or date_to:
        entry_q["entry_date"] = {}
        if date_from:
            entry_q["entry_date"]["$gte"] = date_from
        if date_to:
            entry_q["entry_date"]["$lte"] = date_to

    entries = await db.journal_entries.find(entry_q, {"_id": 0}).sort("entry_date", 1).to_list(20000)
    entry_ids = [e["id"] for e in entries]
    lines = await db.journal_lines.find({"entry_id": {"$in": entry_ids}}, {"_id": 0}).to_list(100000)
    lines_by_entry: Dict[str, List[dict]] = {}
    for l in lines:
        lines_by_entry.setdefault(l["entry_id"], []).append(l)

    journals = []
    for e in entries:
        for l in lines_by_entry.get(e["id"], []):
            journals.append({
                "id": l.get("id"), "entry_id": e["id"], "company_id": e.get("company_id"),
                "date": e.get("entry_date"), "narrative": e.get("narration"),
                "source": e.get("source"), "source_id": e.get("source_id"),
                "account_id": l.get("account_id"), "account_name": l.get("account_name"),
                "debit": l.get("debit", 0.0), "credit": l.get("credit", 0.0),
                "amount": l.get("debit") or l.get("credit") or 0.0,
                "memo": l.get("memo"), "created_at": e.get("created_at"),
            })

    if format.lower() == "xml":
        xml_data = XMLExport.export_to_tally_xml(journals)
        return Response(content=xml_data, media_type="application/xml")
    elif format.lower() == "pdf":
        pdf_bytes = PDFExport.render_pdf_report("Taskosphere Ledger Audit", journals)
        return Response(content=pdf_bytes, media_type="application/pdf")
    else:
        json_data = JSONExport.export_to_json(journals)
        return Response(content=json_data, media_type="application/json")


# --- LICENSING ROUTES ---

@router.post("/licensing/activate")
async def api_activate_license(body: ActivateLicenseRequest, user=Depends(get_current_user)):
    """Activates commercial licenses using activation codes."""
    company_id = getattr(user, "company_id", "default_comp")
    success = await ActivationEngine.activate_license_key(company_id, body.license_key)
    if not success:
        raise HTTPException(status_code=400, detail="Failed to activate license. Code invalid.")
    return {"status": "SUCCESS", "message": "SaaS License activated successfully."}
