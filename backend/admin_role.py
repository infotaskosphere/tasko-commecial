"""An Admin role the Super Admin can limit.

Super Admin and Admin have the same access. The Super Admin's can never be edited; the Admin role (and custom roles
that behave like Admin) can be limited by the Super Admin on Permission Matrix > Roles. The limits are live: they
are read on every request, so nothing has to be applied to each Admin and old ticks on an Admin's record mean nothing.

Until the Super Admin saves such a role it gives full access. `admin_limits` on the saved role marks that.
A limited Admin passes commercial_module_guard with the same page and action checks as a Manager. Admins always see
the whole office's records; data reach is not limited here.
"""
from __future__ import annotations

from typing import Any, Dict, Optional

from fastapi import HTTPException

MARK = "admin_limits"
NO_ADMIN_RIGHTS = "Your Admin access is limited, so you cannot give or change Admin rights. Ask the Super Admin."
SUPER_ONLY = "Only the Super Admin can change, add or remove Admin-type roles."


def _get(user: Any, key: str) -> Any:
    return user.get(key) if isinstance(user, dict) else getattr(user, key, None)


def _role(user: Any) -> str:
    role = _get(user, "role")
    return str(getattr(role, "value", role) or "").strip().lower()


async def licence_owner_email(customer_id: Any) -> str:
    """The email a licence was issued to."""
    cid = str(customer_id or "").strip()
    if not cid or cid == "platform-owner":
        return ""
    from backend import auth_cache, dependencies

    raw = getattr(dependencies, "_raw_db", dependencies.db)
    doc = await auth_cache.cached(
        ("licence_owner_email", cid), 30.0,
        lambda: raw.commercial_license_customers.find_one({"id": cid}, {"_id": 0, "email": 1}))
    return str((doc or {}).get("email") or "").strip().lower()


async def is_licence_owner(user: Any) -> bool:
    from backend.super_admin import is_super_admin

    if is_super_admin(user):
        return True
    if _role(user) != "admin":
        return False
    email = str(_get(user, "email") or "").strip().lower()
    return bool(email) and email == await licence_owner_email(_get(user, "commercial_customer_id"))


def takes_away(doc: Dict[str, Any]) -> bool:
    """False for an Admin-type role saved with everything on: that is simply full access."""
    from backend.roles_admin import _PAGE_ACTIONS, _PAGE_FLAG_BY_KEY, admin_flags

    flags = admin_flags(doc)
    if any(not on for flag, on in flags.items() if flag != "can_view_backup_restore"):
        return True
    rows = doc.get("governance_matrix") or {}
    return any(set(rows.get(key, actions)) != set(actions) for key, actions in _PAGE_ACTIONS.items()
               if flags.get(_PAGE_FLAG_BY_KEY[key]))


async def limits_for(user: Any) -> Optional[Dict[str, Any]]:
    """The saved Admin-type role this person is held to, or None for full access."""
    from backend import role_settings
    from backend.platform_owner import is_platform_owner

    if _role(user) != "admin" or is_platform_owner(user):
        return None
    docs = await role_settings.all_docs(remembered=True)
    own = docs.get(_get(user, "role_key") or "") or {}
    doc = own if own.get("base_role") == "admin" else docs.get("admin") or {}
    if not doc.get(MARK) or not takes_away(doc) or await is_licence_owner(user):
        return None
    return doc


async def with_limits(user: Any) -> Any:
    """The signed-in Admin with what their role leaves on. Everyone else comes back unchanged."""
    doc = await limits_for(user)
    if not doc:
        if getattr(user, "admin_limited", False):
            user = user.model_copy(update={"admin_limited": False})
        return user
    from backend.roles_admin import GOVERNABLE_FLAGS, admin_flags, role_grant

    flags = admin_flags(doc)
    grant = role_grant({"permissions": flags, "governance_matrix": doc.get("governance_matrix")})
    data = user.model_dump()
    perms = dict(data.get("permissions") or {})
    for flag in GOVERNABLE_FLAGS:
        # only ever takes away: what the licence leaves out stays out. The Admin menu is not part of a licence.
        perms[flag] = flags[flag] and (bool(perms.get(flag)) or flag in _admin_menu())
    perms["governance_matrix"] = {k: v for k, v in grant["governance_matrix"].items() if perms.get(k.split(".", 1)[1])}
    data["permissions"] = perms
    data["admin_limited"] = True
    return type(user).model_validate(data)


def _admin_menu() -> set:
    from backend.modules.people_matrix.permissions.catalog import MODULE_HIERARCHY

    admin = MODULE_HIERARCHY["admin"]
    return {admin["flag"], *(p["flag"] for p in admin["pages"])}


async def require_super_admin(user: Any) -> None:
    if not await is_licence_owner(user):
        raise HTTPException(status_code=403, detail=SUPER_ONLY)


def is_limited(user: Any) -> bool:
    return getattr(user, "admin_limited", False) is True


def _allowed(user: Any, page: str, action: str) -> bool:
    perms = user.permissions.model_dump() if hasattr(user.permissions, "model_dump") else dict(user.permissions or {})
    if perms.get(page) is not True:
        return False
    from backend.roles_admin import _PAGE_ACTIONS, _PAGE_FLAG_BY_KEY

    key = next((k for k, flag in _PAGE_FLAG_BY_KEY.items() if flag == page), "")
    offered = _PAGE_ACTIONS.get(key, [])
    if action not in offered:                         # a page without that tick is opened by its switch alone
        return True
    return action in ((perms.get("governance_matrix") or {}).get(key) or [])


# Admin-menu work and the page that covers it. (prefix, page for reading, page for changing); None = no limit.
_ADMIN_WORK = (
    ("/audit-logs", "can_view_audit_logs", "can_view_audit_logs"),
    ("/task-audit", "can_view_audit_logs", "can_view_audit_logs"),
    ("/activity", "can_view_staff_activity", None),
    ("/staff-activity", "can_view_staff_activity", None),
    ("/reports/efficiency", "can_view_reports", "can_view_reports"),
    ("/reports/performance-rankings", "can_view_reports", "can_view_reports"),
    ("/reports/export", "can_download_reports", "can_download_reports"),
    ("/settings", None, "can_manage_settings"),
    ("/companies", None, "can_manage_master_data"),
    ("/master", None, "can_manage_master_data"),
    ("/master-data", None, "can_manage_master_data"),
    ("/departments", None, "can_view_departments"),
    ("/business-partners", None, "can_view_business_partners"),
    ("/users", None, "can_view_user_page"),
    ("/commercial-master-data/users", None, "can_view_user_page"),
    ("/auth/register", None, "can_view_user_page"),
    ("/role-admin/users", None, "can_view_user_page"),
    ("/role-admin/apply-roles", None, "can_manage_permissions"),
    ("/role-admin/roles", None, "can_manage_roles"),
)
_ACCOUNTS = ("/users", "/commercial-master-data/users", "/role-admin/users")


def _under(path: str, prefix: str) -> bool:
    return path == prefix or path.startswith(prefix + "/")


def work_page(method: str, path: str) -> Optional[tuple]:
    """(page, action) that covers an Admin-menu request, or None when it is not Admin-menu work."""
    if path.endswith("/permissions") or path.endswith("/apply-to-users") or (_under(path, "/role-admin/users") and path.endswith("/role")):
        return None if method == "GET" else ("can_manage_permissions", "edit")
    best = max((row for row in _ADMIN_WORK if _under(path, row[0])), key=lambda row: len(row[0]), default=None)
    if not best:
        return None
    if method == "GET":
        return (best[1], "view") if best[1] else None
    if not best[2]:
        return None
    if best[0] == "/settings":
        return best[2], "edit"
    if path.endswith("/export"):
        return best[2], "view"
    last = path.rsplit("/", 1)[-1]
    if last in ("approve", "reject", "deactivate", "restore", "reset", "merge"):
        return best[2], "edit"
    if last == "offboard" or method == "DELETE":
        return best[2], "delete"
    return best[2], "create" if method == "POST" else "edit"


async def gate(request: Any, user: Any, path: str) -> None:
    """Admin-menu work of a limited Admin. Anything else is decided by the page checks of the module guard."""
    if not is_limited(user):
        return
    method = str(request.method or "GET").upper()
    if method in ("HEAD", "OPTIONS"):
        method = "GET"
    account = next((p for p in _ACCOUNTS if _under(path, p)), None)
    rest = path[len(account):].strip("/").split("/") if account else [""]
    own = bool(account and rest[0] and rest[0] == str(user.id))
    needed = work_page(method, path)
    if needed and not (own and len(rest) == 1 and method in ("PUT", "PATCH")):       # own profile stays open
        if not _allowed(user, *needed):
            raise HTTPException(status_code=403, detail="Your Admin role does not include this. Ask the Super Admin.")
    if method == "GET" or not (account or path == "/auth/register"):
        return
    # Admin rights are handed out by somebody who has all of them.
    if path == "/users/import":
        raise HTTPException(status_code=403, detail=NO_ADMIN_RIGHTS)
    if rest[0] and not own and rest[0] not in ("export", "import"):
        from backend import dependencies

        target = await dependencies.db.users.find_one({"id": rest[0]}, {"_id": 0, "role": 1})
        if target and _role(target) == "admin":
            raise HTTPException(status_code=403, detail=NO_ADMIN_RIGHTS)
    if "json" in str(request.headers.get("content-type") or "").lower():
        try:
            body = await request.json()
        except Exception:
            body = None
        if isinstance(body, dict) and str(body.get("role") or "").strip().lower() not in ("", "staff", "manager") and not own:
            raise HTTPException(status_code=403, detail=NO_ADMIN_RIGHTS)


def refuse_limited(user: Any) -> None:
    if is_limited(user):
        raise HTTPException(status_code=403, detail=NO_ADMIN_RIGHTS)
