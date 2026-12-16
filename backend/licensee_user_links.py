"""Keep every user of a licensee visible to that licensee.

Every licensee-side read of the ``users`` master is scoped (commercial_tenant_scope)
to rows whose ``commercial_customer_id`` is the licensee's own customer id. A user that
the Master Console added to the licensee, but which carries no customer stamp or a stamp
that points at the licensee's *company* or *licence* id instead of its customer id, is
therefore listed in the Master Console but is invisible on the licensee's Users page, in
the Attendance "choose employee" list and in every assignee picker.

This repairs exactly those rows, and nothing else, for the authenticated licensee admin:

* the user belongs to this licensee (it sits in one of the licensee's own legal companies,
  or carries the licensee's own licence id); and
* its customer stamp is missing, or is one of the licensee's own company / licence ids, or
  the customer id the licence / its companies were issued under.

A user stamped with some *other* customer id is never touched, nor are Platform Owner
or internal commercial-admin identities.

A user who already carries the licensee's customer id but whose ``company_id`` is missing or
is not one of the licensee's own legal companies is just as hidden (the company scope only
admits the licensee's companies), so such a user is moved to the licensee's login company
unless that company id belongs to a different customer.

Attendance written before company stamping existed has no ``company_id`` and is hidden by
the company scope even once its employee is visible, so the licensee's users' attendance
rows that lack a company get their employee's company (else the login company).
"""
from __future__ import annotations

import logging
import time
from typing import Any

from backend import dependencies as _dependencies
from backend.commercial_tenant_scope import authenticated_customer_id, current_license_id
from backend.platform_owner import is_platform_owner, platform_owner_emails
from backend.tenant_runtime import authenticated_company_id, authenticated_tenant_database_name, tenant_company_ids

logger = logging.getLogger("licensee_user_links")

_MIN_INTERVAL_SECONDS = 120.0
_LAST_RUN: dict[str, float] = {}


def _role_of(user: Any) -> str:
    raw = getattr(user, "role", "")
    return str(getattr(raw, "value", raw) or "").strip().lower()


def _fallback_company(company_ids: set[str], login_company: str) -> str:
    return login_company if login_company in company_ids else (sorted(company_ids)[0] if company_ids else "")


async def _fix_user_companies(raw_db: Any, customer_id: str, company_ids: set[str], fallback: str) -> tuple[int, int]:
    """Move customer-stamped users with a missing / unknown company into the licensee's login company.

    Returns (moved, held_back_foreign_company).
    """
    if not fallback:
        return 0, 0
    rows = await raw_db.users.find(
        {"commercial_customer_id": customer_id, "is_internal_commercial_admin": {"$ne": True},
         "role": {"$ne": "superadmin"}, "email": {"$nin": sorted(platform_owner_emails())},
         "company_id": {"$nin": sorted(company_ids)}},
        {"_id": 0, "id": 1, "company_id": 1},
    ).to_list(10000)
    if not rows:
        return 0, 0
    stale = sorted({str(r.get("company_id") or "").strip() for r in rows} - {""})
    foreign: set[str] = set()
    if stale:
        foreign = {
            str(c.get("id") or "")
            for c in await raw_db.companies.find(
                {"id": {"$in": stale}, "commercial_customer_id": {"$nin": [None, "", customer_id]}},
                {"_id": 0, "id": 1},
            ).to_list(1000)
        }
    movable = [str(r["id"]) for r in rows if r.get("id") and str(r.get("company_id") or "").strip() not in foreign]
    held = len(rows) - len(movable)
    moved = 0
    for start in range(0, len(movable), 500):
        result = await raw_db.users.update_many(
            {"id": {"$in": movable[start:start + 500]}, "commercial_customer_id": customer_id},
            {"$set": {"company_id": fallback}},
        )
        moved += int(getattr(result, "modified_count", 0) or 0)
    return moved, held


async def _stamp_attendance(raw_db: Any, attendance_db: Any, customer_id: str, company_ids: set[str], fallback: str) -> int:
    """Give attendance rows that have no company the company of their (licensee) employee."""
    users = await raw_db.users.find(
        {"commercial_customer_id": customer_id, "is_internal_commercial_admin": {"$ne": True},
         "role": {"$ne": "superadmin"}},
        {"_id": 0, "id": 1, "company_id": 1},
    ).to_list(10000)
    by_company: dict[str, list[str]] = {}
    for row in users:
        uid = str(row.get("id") or "").strip()
        if not uid:
            continue
        company = str(row.get("company_id") or "").strip()
        company = company if company in company_ids else fallback
        if company:
            by_company.setdefault(company, []).append(uid)
    stamped = 0
    for company, uids in by_company.items():
        for start in range(0, len(uids), 500):
            result = await attendance_db.attendance.update_many(
                {"user_id": {"$in": uids[start:start + 500]}, "company_id": {"$in": [None, ""]}},
                {"$set": {"company_id": company}},
            )
            stamped += int(getattr(result, "modified_count", 0) or 0)
    return stamped


async def repair_licensee_user_links(current_user: Any, *, force: bool = False) -> int:
    """Re-stamp the licensee's own unstamped / mis-stamped users. Returns how many were fixed.

    Never raises: a failure here must not break the page that called it.
    """
    try:
        if is_platform_owner(current_user) or _role_of(current_user) != "admin":
            return 0
        customer_id = str(authenticated_customer_id() or "").strip()
        if not customer_id or customer_id == "platform-owner":
            logger.info("licensee user links skipped: request carries no licensee customer id (user=%s)",
                        getattr(current_user, "id", None))
            return 0
        license_id = str(current_license_id() or getattr(current_user, "license_id", "") or "").strip()
        if license_id == "platform-owner-license":
            license_id = ""

        now = time.monotonic()
        if not force and now - _LAST_RUN.get(customer_id, float("-inf")) < _MIN_INTERVAL_SECONDS:
            return 0
        _LAST_RUN[customer_id] = now

        raw_db = getattr(_dependencies, "_raw_db", _dependencies.db)
        company_scope: list[dict[str, Any]] = [{"commercial_customer_id": customer_id}]
        if license_id:
            company_scope.append({"license_id": license_id})
        company_ids = {str(c).strip() for c in tenant_company_ids() if c}
        login_company = str(authenticated_company_id() or "").strip()
        if login_company:
            company_ids.add(login_company)
        # Customer ids this licensee was issued under (the Master Console stamps new users
        # with the licence's / company's customer id).
        issued_under: set[str] = set()
        companies = await raw_db.companies.find(
            {"$or": company_scope, "is_platform_owner_workspace": {"$ne": True}},
            {"_id": 0, "id": 1, "commercial_customer_id": 1},
        ).to_list(1000)
        for row in companies:
            company_ids.add(str(row.get("id") or "").strip())
            issued_under.add(str(row.get("commercial_customer_id") or "").strip())
        if license_id:
            licence = await raw_db.commercial_licenses.find_one({"id": license_id}, {"_id": 0, "customer_id": 1})
            issued_under.add(str((licence or {}).get("customer_id") or "").strip())
        company_ids.discard("")
        issued_under -= {"", "platform-owner"}
        if not company_ids and not license_id:
            return 0

        mine: list[dict[str, Any]] = []
        if company_ids:
            mine.append({"company_id": {"$in": sorted(company_ids)}})
        if license_id:
            mine.append({"license_id": license_id})
        own_ids = sorted(company_ids | issued_under | ({license_id} if license_id else set()))

        not_other_identity = [
            {"commercial_customer_id": {"$ne": customer_id}},
            {"license_id": {"$ne": "platform-owner-license"}},
            {"is_internal_commercial_admin": {"$ne": True}},
            {"role": {"$ne": "superadmin"}},
            {"email": {"$nin": sorted(platform_owner_emails())}},
        ]
        query = {
            "$and": [
                {"$or": mine},
                {"$or": [
                    {"commercial_customer_id": {"$in": [None, ""]}},
                    {"commercial_customer_id": {"$in": own_ids}},
                ]},
                *not_other_identity,
            ]
        }
        result = await raw_db.users.update_many(query, {"$set": {"commercial_customer_id": customer_id}})
        fixed = int(getattr(result, "modified_count", 0) or 0)

        still_other = await raw_db.users.count_documents(
            {"$and": [{"$or": mine}, {"commercial_customer_id": {"$nin": [None, "", customer_id, *own_ids]}},
                      *not_other_identity[1:]]}
        )
        fallback = _fallback_company(company_ids, login_company)
        company_moved, held_foreign = await _fix_user_companies(raw_db, customer_id, company_ids, fallback)

        # Attendance is a tenant business collection: it lives in the licensee's own database
        # once that is provisioned, otherwise in the shared one.
        tenant_db = authenticated_tenant_database_name()
        mongo_client = getattr(_dependencies, "client", None)
        attendance_db = mongo_client[tenant_db] if (tenant_db and mongo_client is not None) else raw_db
        attendance_fixed = await _stamp_attendance(raw_db, attendance_db, customer_id, company_ids, fallback)

        visible = await raw_db.users.count_documents({
            "commercial_customer_id": customer_id, "company_id": {"$in": sorted(company_ids)},
            "status": {"$ne": "deleted"}, "is_internal_commercial_admin": {"$ne": True},
            "role": {"$ne": "superadmin"}, "email": {"$nin": sorted(platform_owner_emails())},
        })
        linked = await raw_db.users.count_documents({"$or": [*mine, {"commercial_customer_id": customer_id}]})
        # One summary line per run (counts only, no personal data) so a "users still missing"
        # report can be answered from the service logs.
        logger.info(
            "licensee user links customer=%s license=%s companies=%d linked=%d visible=%d restamped=%d "
            "company_moved=%d attendance_stamped=%d held_other_customer=%d held_foreign_company=%d tenant_db=%s",
            customer_id, license_id or "-", len(company_ids), linked, visible, fixed, company_moved,
            attendance_fixed, still_other, held_foreign, bool(tenant_db),
        )
        if fixed or company_moved or attendance_fixed:
            try:
                await _dependencies.create_audit_log(
                    current_user, "REPAIR_LICENSEE_USER_LINKS", "company_master_users", customer_id,
                    new_data={"restamped_users": fixed, "users_moved_to_company": company_moved,
                              "attendance_records_stamped": attendance_fixed,
                              "commercial_customer_id": customer_id},
                )
            except Exception:  # the repair already happened; the audit row is best-effort
                logger.warning("licensee user link repair could not be audited", exc_info=True)
        return fixed
    except Exception:
        logger.warning("licensee user link repair skipped", exc_info=True)
        return 0
