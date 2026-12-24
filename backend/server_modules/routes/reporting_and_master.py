"""Phase 2 extracted subsystem: reporting_and_master.

This is a normal module. It used to be stored as a string (SOURCE) and run
with exec() inside backend.server's namespace. Every name it borrowed from
that shared namespace is now imported explicitly below, from the same
object the shared namespace held. It is loaded (in the original order) by
backend/server_modules/reporting_and_master.py via backend.server_modules.routes.load_into().
"""
from backend.dependencies import check_module_permission
from backend.dependencies import db
from backend.dependencies import get_current_user
from backend.dependencies import get_user_permissions
from backend.models import PerformanceMetric
from backend.models import User
from backend.server_modules.helpers import create_audit_log
from datetime import datetime
from datetime import timedelta
from datetime import timezone
from fastapi import Depends
from fastapi import File
from fastapi import HTTPException
from fastapi import Query
from fastapi import UploadFile
from fastapi.responses import StreamingResponse
from backend.lazy_modules import fpdf as _fpdf  # loads fpdf2 (and numpy) on first PDF
from io import BytesIO
from io import StringIO
from typing import List
from typing import Optional
import csv
from backend.lazy_modules import pd  # loads pandas on first use
import uuid
from backend.server import IST, api_router, logger  # created in backend/server.py before route modules load
from backend.server_modules.routes.users_todos_admin import _scope_users_query_by_company
from backend.upload_limits import read_upload
from backend import score_card
rankings_cache = {}
rankings_cache_time = {}  # per-process cache for staff rankings

@api_router.get("/leads/meta/services")
async def get_leads_services_meta(current_user: User = Depends(get_current_user)):
    if current_user.role != "admin":
        perms = get_user_permissions(current_user)
        if not perms.get("can_view_all_leads", False):
            raise HTTPException(status_code=403, detail="Leads access not permitted")
    services = await db.clients.distinct("services")
    services = [s for s in services if s and isinstance(s, str)]
    return {"services": list(set(services))}


# REPORTS ROUTES
@api_router.get("/reports/efficiency")
async def get_efficiency_report(
    user_id: Optional[str] = None,
    current_user: User = Depends(check_module_permission("reports", "view")),
):
    target_user_id = user_id or current_user.id
    if target_user_id != current_user.id:
        perms = get_user_permissions(current_user)
        if current_user.role != "admin" and not perms.get("can_view_reports", False):
            raise HTTPException(
                status_code=403, detail="You do not have permission to view reports"
            )
    if target_user_id != current_user.id:
        if current_user.role != "admin":
            permissions = get_user_permissions(current_user)
            allowed_users = permissions.get("view_other_reports", []) or []
            # All non-admin roles (including manager) can only see own + explicitly granted users.
            # Manager does NOT get automatic team access to reports — must be granted via view_other_reports.
            if target_user_id not in allowed_users:
                raise HTTPException(
                    status_code=403,
                    detail="Not authorized to view other users' reports",
                )
    logs = (
        await db.activity_logs.find({"user_id": target_user_id}, {"_id": 0})
        .sort("date", -1)
        .limit(30)
        .to_list(100)
    )
    total_screen_time = sum(l.get("screen_time_minutes", 0) for l in logs)
    total_tasks_completed = sum(l.get("tasks_completed", 0) for l in logs)
    target_user_doc = await db.users.find_one(
        {"id": target_user_id}, {"_id": 0, "password": 0, "password_hash": 0, "password_salt": 0}
    )
    user_info = {
        "id": target_user_id,
        "full_name": target_user_doc.get("full_name", "Unknown")
        if target_user_doc
        else "Unknown",
    }
    return {
        "user_id": target_user_id,
        "user": user_info,
        "total_screen_time": total_screen_time,
        "total_tasks_completed": total_tasks_completed,
        "days_logged": len(logs),
    }


@api_router.get("/reports/export")
async def export_reports(
    format: str = "csv",
    user_id: Optional[str] = None,
    current_user: User = Depends(check_module_permission("reports", "download")),
):
    perms = get_user_permissions(current_user)
    if current_user.role != "admin" and not perms.get("can_download_reports", False):
        raise HTTPException(
            status_code=403, detail="You do not have permission to download reports"
        )
    target_user_id = user_id or current_user.id
    if target_user_id != current_user.id:
        if current_user.role != "admin":
            permissions = get_user_permissions(current_user)
            allowed_users = permissions.get("view_other_reports", []) or []
            # All non-admin roles (including manager) can only export own + explicitly granted users.
            if target_user_id not in allowed_users:
                raise HTTPException(
                    status_code=403,
                    detail="Not authorized to access other users' reports",
                )
    logs = await db.activity_logs.find({"user_id": target_user_id}, {"_id": 0}).to_list(
        100
    )
    total_screen_time = sum(l.get("screen_time_minutes", 0) for l in logs)
    total_tasks_completed = sum(l.get("tasks_completed", 0) for l in logs)
    report = {
        "user_id": target_user_id,
        "total_screen_time": total_screen_time,
        "total_tasks_completed": total_tasks_completed,
        "days_logged": len(logs),
    }
    if format == "csv":
        output = StringIO()

        def sanitize_csv_value(val):
            val_str = str(val)
            # Strip newlines to prevent CSV row injection in addition to formula injection
            val_str = val_str.replace("\r", "").replace("\n", " ")
            if val_str and val_str[0] in ["=", "+", "-", "@"]:
                return f"'{val_str}"
            return val_str

        writer = csv.writer(output)
        writer.writerow(["User ID", "Screen Time", "Tasks Completed", "Days Logged"])
        writer.writerow(
            [
                sanitize_csv_value(report["user_id"]),
                sanitize_csv_value(report["total_screen_time"]),
                sanitize_csv_value(report["total_tasks_completed"]),
                sanitize_csv_value(report["days_logged"]),
            ]
        )
        output.seek(0)
        return StreamingResponse(
            iter([output.getvalue()]),
            media_type="text/csv",
            headers={
                "Content-Disposition": f"attachment; filename=efficiency_report_{target_user_id}.csv"
            },
        )
    elif format == "pdf":
        pdf = _fpdf.FPDF()
        pdf.add_page()
        pdf.set_font("Arial", size=12)
        pdf.cell(200, 10, txt="Efficiency Report", ln=1, align="C")
        pdf.ln(10)
        pdf.multi_cell(0, 8, f"User ID: {report['user_id']}")
        pdf.multi_cell(0, 8, f"Screen Time: {report['total_screen_time']} minutes")
        pdf.multi_cell(0, 8, f"Tasks Completed: {report['total_tasks_completed']}")
        pdf.multi_cell(0, 8, f"Days Logged: {report['days_logged']}")
        pdf_output = BytesIO()
        pdf_output.write(pdf.output(dest="S").encode("latin1"))
        pdf_output.seek(0)
        return StreamingResponse(
            pdf_output,
            media_type="application/pdf",
            headers={
                "Content-Disposition": f"attachment; filename=efficiency_report_{target_user_id}.pdf"
            },
        )
    else:
        raise HTTPException(status_code=400, detail="Invalid format")


# ====================== PERFORMANCE RANKINGS ======================
# The scoring itself lives in backend/score_card.py.
_RANK_USER_FIELDS = {"id": 1, "full_name": 1, "profile_picture": 1, "gender": 1, "role": 1, "identity_type": 1}


def _metric(user: dict, score: dict) -> PerformanceMetric:
    numbers = {key: value for key, value in score.items() if key != "evidence"}
    return PerformanceMetric(
        user_id=str(user["id"]),
        user_name=str(user.get("full_name", "Unknown")),
        profile_picture=user.get("profile_picture"),
        gender=user.get("gender"),
        identity_type=user.get("identity_type"),
        role=user.get("role"),
        final_score=score["overall_score"],
        **numbers,
    )


@api_router.get("/reports/performance-rankings", response_model=List[PerformanceMetric])
async def get_performance_rankings(
    period: str = Query("monthly", enum=["weekly", "monthly", "all_time"]),
    # FIX: was check_module_permission("reports","view") → can_view_reports.
    # Called as a secondary/widget call by Attendance page. All roles may see rankings.
    current_user: User = Depends(get_current_user),
):
    global rankings_cache, rankings_cache_time
    # Ranking results are tenant-scoped. A single global cache key can
    # otherwise return Licensee A's users to Licensee B or to the Platform Owner.
    from backend.platform_owner import is_platform_owner
    if is_platform_owner(current_user):
        ranking_scope = "platform-owner"
    else:
        ranking_scope = (
            str(getattr(current_user, "commercial_customer_id", "") or "").strip()
            or str(getattr(current_user, "company_id", "") or "").strip()
            or "unscoped"
        )
    cache_key = f"rankings_{ranking_scope}_{period}"
    if (
        cache_key in rankings_cache
        and cache_key in rankings_cache_time
        and
        # Use timezone-aware UTC datetime for cache comparison to avoid TypeError
        (datetime.now(timezone.utc) - rankings_cache_time[cache_key]).total_seconds()
        < 300
    ):
        return rankings_cache[cache_key]

    async with score_card.licensee_scope(current_user) as companies:
        ranking_user_query = await _scope_users_query_by_company(
            current_user,
            {"role": {"$ne": "admin"}},
        )
        users = await db.users.find(ranking_user_query, _RANK_USER_FIELDS).to_list(length=None)
        scores = await score_card.score_users([u["id"] for u in users], period, companies)

    rankings = [_metric(user, scores[user["id"]]) for user in users]
    rankings.sort(key=lambda x: x.overall_score, reverse=True)
    for i, r in enumerate(rankings):
        r.rank = i + 1

    rankings_cache[cache_key] = rankings
    # Store as timezone-aware UTC datetime so comparison never throws TypeError
    rankings_cache_time[cache_key] = datetime.now(timezone.utc)
    return rankings


@api_router.get("/reports/score-card")
async def get_score_card(
    user_id: Optional[str] = Query(None),
    period: str = Query("monthly", enum=["weekly", "monthly", "all_time"]),
    current_user: User = Depends(get_current_user),
):
    """How one person's points were earned.

    Everyone may see the points of each part; the day-by-day and task-by-task
    records are only for the person themselves and admins. Admins are not
    ranked, but they still see their own points.
    """
    target_id = str(user_id or current_user.id)
    rankings = await get_performance_rankings(period=period, current_user=current_user)
    ranked = next((r for r in rankings if r.user_id == target_id), None)
    async with score_card.licensee_scope(current_user) as companies:
        query = await _scope_users_query_by_company(current_user, {"id": target_id})
        user = await db.users.find_one(query, _RANK_USER_FIELDS)
        if not user:
            raise HTTPException(status_code=404, detail="User not found")
        score = (await score_card.score_users([target_id], period, companies))[target_id]

    evidence = score["evidence"]
    role = str(getattr(current_user.role, "value", current_user.role) or "").lower()
    detailed = target_id == str(current_user.id) or role == "admin"
    if not detailed:
        evidence = {key: value for key, value in evidence.items() if key not in ("days", "work", "absent_days")}
    metric = _metric(user, score)
    metric.rank = ranked.rank if ranked else 0
    return {
        "metric": metric,
        "rank": ranked.rank if ranked else None,
        "total_ranked": len(rankings),
        "detailed": detailed,
        "evidence": evidence,
    }


# ==============================================================
# INTEGRATED MASTER DATA SYSTEM & CLIENT ROUTES
# ==============================================================
@api_router.post("/master/import-master-preview")
async def import_master_data_preview(
    file: UploadFile = File(...), current_user: User = Depends(get_current_user)
):
    if current_user.role.lower() != "admin":
        raise HTTPException(
            status_code=403,
            detail="Administrative clearance required for Master Data access.",
        )
    filename = file.filename.lower()
    if not filename.endswith((".xlsx", ".xls")):
        raise HTTPException(
            status_code=400,
            detail="Deployment failed: Only Excel formats (.xlsx, .xls) supported.",
        )
    try:
        content = await read_upload(file, refuse=True)
        excel = pd.ExcelFile(BytesIO(content))
        parsed_blueprint = {}
        total_vectors = 0
        for sheet_name in excel.sheet_names:
            df = pd.read_excel(excel, sheet_name=sheet_name)
            df = df.fillna("")
            records = df.to_dict(orient="records")
            parsed_blueprint[sheet_name] = records
            total_vectors += len(records)
        return {
            "status": "Ready for Audit",
            "message": f"Detected {len(excel.sheet_names)} operational layers with {total_vectors} vectors.",
            "sheets_found": excel.sheet_names,
            "data": parsed_blueprint,
        }
    except Exception as e:
        logger.error(f"Blueprint Error: {str(e)}")
        raise HTTPException(status_code=400, detail=f"Excel parse failure: {str(e)}")


@api_router.post("/master/sync-sheets")
async def sync_master_sheets(
    file: UploadFile = File(...), current_user: User = Depends(get_current_user)
):
    if current_user.role.lower() != "admin":
        raise HTTPException(
            status_code=403, detail="Master Data clearance level 5 required."
        )
    try:
        content = await read_upload(file, refuse=True)
        excel = pd.ExcelFile(BytesIO(content))
        sync_results = {"clients": 0, "compliance": 0, "staff": 0}
        now_iso = datetime.now(timezone.utc).isoformat()
        for sheet in excel.sheet_names:
            df = pd.read_excel(excel, sheet_name=sheet).fillna("")
            records = df.to_dict(orient="records")
            sheet_type = sheet.lower()
            if "client" in sheet_type:
                for rec in records:
                    await db.clients.update_one(
                        {"company_name": str(rec.get("company_name", "")).strip()},
                        {
                            "$set": {
                                **rec,
                                "id": str(uuid.uuid4())
                                if "id" not in rec
                                else rec["id"],
                                "created_by": current_user.id,
                                "updated_at": now_iso,
                            }
                        },
                        upsert=True,
                    )
                    sync_results["clients"] += 1
            elif "due" in sheet_type or "compliance" in sheet_type:
                for rec in records:
                    await db.due_dates.insert_one(
                        {
                            **rec,
                            "id": str(uuid.uuid4()),
                            "created_by": current_user.id,
                            "created_at": now_iso,
                            "status": "pending",
                        }
                    )
                    sync_results["compliance"] += 1
            elif "staff" in sheet_type or "user" in sheet_type:
                for rec in records:
                    await db.users.update_one(
                        {"email": rec.get("email")},
                        {"$set": {**rec, "id": str(uuid.uuid4()), "is_active": True}},
                        upsert=True,
                    )
                    sync_results["staff"] += 1
            await create_audit_log(
                current_user=current_user,
                action="GLOBAL_MASTER_SYNC",
                module="master_data",
                record_id="multi_sheet_payload",
                new_data=sync_results,
            )
        return {
            "message": "Global Master Sync Successfully Executed",
            "telemetry": sync_results,
        }
    except Exception as e:
        logger.error(f"Sync Failure: {str(e)}")
        raise HTTPException(
            status_code=400, detail=f"Database synchronization failed: {str(e)}"
        )


# ==============================================================
# GST CERTIFICATE PDF PARSER  (pure pdfplumber — no 3rd-party AI)
# ==============================================================

# ─────────────────────────────────────────────────────────────────────────────
# Legacy company-list compatibility route
# Attendance still requests GET /api/companies/list. Keep this read-only route
# available after the Phase 2 extraction without changing the Attendance UI or
# company-master data model. The tenant-aware db.companies collection applies
# the existing company visibility scope for the authenticated user.
# ─────────────────────────────────────────────────────────────────────────────
@api_router.get("/companies/list")
async def list_companies_for_attendance(current_user: User = Depends(get_current_user)):
    companies = await db.companies.find(
        {},
        {
            "_id": 0,
            "id": 1,
            "name": 1,
            "company_name": 1,
            "commercial_customer_id": 1,
            "status": 1,
            "gstin": 1,
            "pan": 1,
        },
    ).sort("name", 1).to_list(5000)
    return companies


