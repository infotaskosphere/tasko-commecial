"""
Roles Admin — the engine behind "Admin › Roles".

What this adds on top of the old generic Roles CRUD stub
(backend/governed_modules.py → roles_router, which only stored
title/details rows):

1. Role definitions with real permissions
   - The four standard roles are Super Admin, Admin, Manager and Staff. Super Admin is the person
     the licence was issued to: it is listed like the others but cannot be edited, given or removed.
     The other three (admin / manager / staff) come from
     DEFAULT_ROLE_PERMISSIONS in backend/models.py. An admin can now EDIT
     their default permission template from the UI; the edit is stored as an
     override document of the firm (backend/role_settings.py) so the code
     defaults stay intact and untouched files keep working.
   - Custom roles (e.g. "Senior Manager", "Audit Reviewer") can be created.
     Every custom role declares a `base_role` (admin/manager/staff) which is
     what actually gets written to `user.role`, so every existing
     role == "admin"/"manager"/"staff" check in the codebase keeps working
     unchanged. The custom role key is stored separately on `user.role_key`.

2. Users + role assignment in one place
   - List every user with their role, change a user's role, optionally
     re-applying that role's default permissions, and create a brand new
     employee directly from the Roles page.

3. Permission governance per role
   - The editable surface is exactly MODULE_HIERARCHY (module master flags +
     their page flags) plus the Accounts-module governed flags, so what an
     admin toggles here is the same vocabulary the rest of the app enforces.
   - Module hierarchy is enforced on save: a page flag can never be True
     while its parent module flag is False.

Mounted in backend/server.py as `api_router.include_router(roles_admin_router)`.
"""

import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException
from passlib.context import CryptContext
from pydantic import BaseModel, ConfigDict, Field

from backend.dependencies import db, get_current_user, create_audit_log
from backend import admin_role, role_settings
from backend.models import User, DEFAULT_ROLE_PERMISSIONS
from backend.modules.people_matrix.permissions.catalog import MODULE_HIERARCHY, follow_parents

router = APIRouter(prefix="/role-admin", tags=["Roles Admin"])

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")

BUILTIN_ROLES: Dict[str, Dict[str, str]] = {
    "admin": {
        "label": "Admin",
        "description": "Full control of the organisation — every module, every page, every action.",
    },
    "manager": {
        "label": "Manager",
        "description": "Team leadership — own + team visibility, task/client management and reporting.",
    },
    "staff": {
        "label": "Staff",
        "description": "Individual contributor — own work only.",
    },
}


# The permission flags an admin may govern from this page: every module
# master flag and every page flag declared in MODULE_HIERARCHY.
_MODULE_TO_PAGES: Dict[str, List[str]] = {
    m["flag"]: [p["flag"] for p in m["pages"]] for m in MODULE_HIERARCHY.values()
}
GOVERNABLE_FLAGS: List[str] = [
    f for module_flag, pages in _MODULE_TO_PAGES.items() for f in [module_flag, *pages]
]


SUPER_ADMIN = "super_admin"
SUPER_ADMIN_META = {
    "label": "Super Admin",
    "description": "Licence owner: the person whose name and email the licence was issued to. Full access to everything the licence includes.",
}
STANDARD_ROLES = (SUPER_ADMIN, *BUILTIN_ROLES)
_FULL_REACH = {"view": "office", "create": "office", "edit": "office", "delete": "office"}


def _refuse_super_admin(key: str, action: str) -> None:
    if key == SUPER_ADMIN:
        raise HTTPException(status_code=400, detail=f"Super Admin is a standard role held by the licence owner and cannot be {action}.")


def admin_flags(doc: Optional[dict]) -> Dict[str, bool]:
    """The switches of an Admin-type role: everything on, less what the Super Admin switched off. Settings saved
    before Admin could be limited never had an effect, so they are not read. Backup & Restore is not an Admin page."""
    saved = (doc or {}).get("permissions") if (doc or {}).get(admin_role.MARK) else None
    flags = {f: bool((saved or {}).get(f, True)) for f in GOVERNABLE_FLAGS}
    if "can_view_backup_restore" in flags:
        flags["can_view_backup_restore"] = False
    return _enforce_hierarchy(flags)


def _require_admin(user: User):
    if getattr(user, "role", None) != "admin":
        raise HTTPException(status_code=403, detail="Only an admin can manage roles.")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _enforce_hierarchy(perms: Dict[str, bool]) -> Dict[str, bool]:
    """A page flag can never stay on while its parent module flag is off."""
    out = dict(perms)
    for module_flag, page_flags in _MODULE_TO_PAGES.items():
        if not bool(out.get(module_flag, False)):
            for pf in page_flags:
                out[pf] = False
    return out


def _clean_permissions(raw: Optional[Dict[str, Any]]) -> Dict[str, bool]:
    """Keep only known, boolean, governable flags — never trust the client."""
    raw = follow_parents(raw)
    return _enforce_hierarchy({f: bool(raw.get(f, False)) for f in GOVERNABLE_FLAGS})


def _base_template(base_role: str) -> Dict[str, bool]:
    tpl = DEFAULT_ROLE_PERMISSIONS.get(base_role, {})
    return _clean_permissions({f: tpl[f] for f in GOVERNABLE_FLAGS if f in tpl})


async def _role_docs() -> Dict[str, dict]:
    return await role_settings.all_docs()


# "<module>.<page_flag>" -> the actions that page declares in the catalogue.
_PAGE_ACTIONS: Dict[str, List[str]] = {
    f"{mod_key}.{p['flag']}": list(p.get("actions", ["view"]))
    for mod_key, m in MODULE_HIERARCHY.items()
    for p in m["pages"]
}
_PAGE_FLAG_BY_KEY: Dict[str, str] = {
    f"{mod_key}.{p['flag']}": p["flag"] for mod_key, m in MODULE_HIERARCHY.items() for p in m["pages"]
}


def _clean_matrix(raw: Optional[Dict[str, Any]], perms: Dict[str, bool]) -> Dict[str, List[str]]:
    """Per-page action grants for a role. Only known pages, only actions the page declares,
    and nothing for a page whose switch (or module) is off."""
    out: Dict[str, List[str]] = {}
    for key, actions in (raw or {}).items():
        allowed = _PAGE_ACTIONS.get(key)
        if allowed is None or not isinstance(actions, (list, tuple)):
            continue
        if not perms.get(_PAGE_FLAG_BY_KEY[key], False):
            continue
        out[key] = [a for a in allowed if a in set(actions)]
    return out


async def _user_counts() -> Dict[str, int]:
    from backend.super_admin import is_super_admin

    counts: Dict[str, int] = {}
    users = await db.users.find({}, {"_id": 0, "role": 1, "role_key": 1, "identity_type": 1}).to_list(5000)
    for u in users:
        key = SUPER_ADMIN if is_super_admin(u) else u.get("role_key") or u.get("role") or "staff"
        counts[key] = counts.get(key, 0) + 1
    return counts


def _compose(key: str, doc: Optional[dict], builtin: bool, base_role: str) -> dict:
    meta = BUILTIN_ROLES.get(key, {})
    limited = bool(doc and doc.get(admin_role.MARK))
    if base_role == "admin":
        permissions, doc_rows = admin_flags(doc), (doc or {}).get("governance_matrix") if limited else None
    else:
        permissions, doc_rows = _base_template(base_role), (doc or {}).get("governance_matrix")
    if base_role != "admin" and doc and doc.get("permissions"):
        permissions.update(_clean_permissions({**permissions, **follow_parents(doc["permissions"])}))
        permissions = _enforce_hierarchy(permissions)
    return {
        "key": key,
        "label": (doc or {}).get("label") or meta.get("label") or key.replace("_", " ").title(),
        "description": (doc or {}).get("description") or meta.get("description") or "",
        "base_role": base_role,
        "is_builtin": builtin,
        "is_customized": limited if base_role == "admin" else bool(doc and (doc.get("permissions") or doc.get("governance_matrix") or doc.get("data_scope"))),
        "permissions": permissions,
        "governance_matrix": _clean_matrix(doc_rows, permissions),
        "data_scope": dict(_FULL_REACH) if base_role == "admin" else clean_data_scope((doc or {}).get("data_scope")),
        "updated_at": (doc or {}).get("updated_at"),
    }


async def _all_roles() -> List[dict]:
    docs = await _role_docs()
    counts = await _user_counts()
    roles: List[dict] = [{
        "key": SUPER_ADMIN, **SUPER_ADMIN_META, "base_role": "admin", "is_builtin": True, "is_customized": False,
        "permissions": {f: True for f in GOVERNABLE_FLAGS}, "governance_matrix": {}, "data_scope": dict(_FULL_REACH), "updated_at": None,
    }]
    for key in BUILTIN_ROLES:
        roles.append(_compose(key, docs.get(key), True, key))
    for key, doc in docs.items():
        if key in STANDARD_ROLES:
            continue
        roles.append(_compose(key, doc, False, doc.get("base_role", "staff")))
    for r in roles:
        r["user_count"] = counts.get(r["key"], 0)
    return roles


# ── What a role puts on a person ───────────────────────────────────────────
# The one rule used by "Apply to users", a role change, a new employee and the role choice on Permission
# Governance and Users, so every screen ends up showing what Admin > Roles shows.
def _reach_flags(scope: Dict[str, str]) -> Dict[str, bool]:
    """The older on/off flags that go with a data reach (same as the reach table on screen)."""
    out: Dict[str, bool] = {}
    if "view" in scope:
        for flag in ("can_view_all_tasks", "can_view_all_clients", "can_view_all_leads"):
            out[flag] = scope["view"] == "office"
    if "create" in scope:
        out["can_assign_tasks"] = scope["create"] in ("team", "office")
    if "edit" in scope:
        out["can_edit_tasks"] = out["can_edit_clients"] = scope["edit"] == "office"
    if "delete" in scope:
        out["can_delete_tasks"] = out["can_delete_data"] = scope["delete"] == "office"
    return out


def role_grant(role: Dict[str, Any]) -> Dict[str, Any]:
    """Every page switch of the role, the ticks of each page that is on (all of them where the role
    never narrowed them, as the Roles table shows) and the data reach the role has chosen."""
    flags = dict(role.get("permissions") or {})
    saved = role.get("governance_matrix") or {}
    rows = {
        key: list(saved.get(key, actions))
        for key, actions in _PAGE_ACTIONS.items()
        if flags.get(_PAGE_FLAG_BY_KEY[key])
    }
    scope = clean_data_scope(role.get("data_scope"))
    return {"permissions": {**flags, **_reach_flags(scope)}, "governance_matrix": rows, "data_scope": scope}


def with_role(current: Optional[Dict[str, Any]], grant: Dict[str, Any]) -> Dict[str, Any]:
    """A person's permissions after taking a role. What the Roles page does not show (the people and
    clients picked for them, password departments, other options) stays as it was."""
    out = dict(current or {})
    out.update(grant["permissions"])
    # the platform owner's console rows are not part of any role
    rows = {k: v for k, v in (out.get("governance_matrix") or {}).items() if str(k).startswith("platform_console.")}
    rows.update(grant["governance_matrix"])
    out["governance_matrix"] = rows
    if grant["data_scope"]:
        out["data_scope"] = {**(out.get("data_scope") or {}), **grant["data_scope"]}
    return out


def _plain_permissions(user: Dict[str, Any]) -> Dict[str, Any]:
    perms = user.get("permissions") or {}
    if hasattr(perms, "model_dump"):
        perms = perms.model_dump()
    return dict(perms) if isinstance(perms, dict) else {}


async def _role_permissions_for(user: Dict[str, Any], grant: Dict[str, Any], actor: User) -> Dict[str, Any]:
    """The same ceilings a save from Permission Governance has (module switches and the licence)."""
    from backend.permission_governance import _cap_permissions_to_license, _enforce_module_hierarchy

    merged = with_role(_plain_permissions(user), grant)
    return await _cap_permissions_to_license(_enforce_module_hierarchy(merged), actor)


# ── Super Admin and Admin always have everything the licence includes ─────

async def _full_access_grant(actor: User, role: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """What an administrator really has: every page the licence includes and the whole Admin menu, with full
    office reach, less what the Super Admin switched off in their role. Ticks saved on an administrator's own
    record are never used, so they are not compared either. Backup & Restore belongs to the super admin alone."""
    from backend.commercial_licensee_admin import get_all_admin_permissions
    from backend.permission_governance import _cap_permissions_to_license, _has_commercial_markers, _resolve_actor_license

    flags = {f: True for f in GOVERNABLE_FLAGS}
    if _has_commercial_markers(actor):
        license_doc = await _resolve_actor_license(actor)
        if license_doc:
            licensed = get_all_admin_permissions(license_doc)
            admin_flags = {MODULE_HIERARCHY["admin"]["flag"], *(p["flag"] for p in MODULE_HIERARCHY["admin"]["pages"])}
            flags = {f: f in admin_flags or bool(licensed.get(f)) for f in GOVERNABLE_FLAGS}
    else:
        capped = await _cap_permissions_to_license(dict(flags), actor)
        flags = {f: bool(capped.get(f)) for f in GOVERNABLE_FLAGS}
    rows = None
    if role is not None:
        flags = {f: on and bool(role["permissions"].get(f)) for f, on in flags.items()}
        rows = role.get("governance_matrix")
    return role_grant({"permissions": flags, "governance_matrix": rows, "data_scope": _FULL_REACH})


async def _licensed_grant(role: Dict[str, Any], actor: User) -> Dict[str, Any]:
    """The role as it lands on a person: a page the licence does not include is never given, so it must not
    show as a difference either."""
    from backend.permission_governance import _cap_permissions_to_license, _enforce_module_hierarchy

    grant = role_grant(role)
    try:
        capped = await _cap_permissions_to_license(_enforce_module_hierarchy(
            {**grant["permissions"], "governance_matrix": grant["governance_matrix"], "data_scope": grant["data_scope"]}), actor)
    except HTTPException:
        return grant                                   # licence not readable: nothing can be saved then anyway
    return {
        "permissions": {f: bool(capped.get(f)) for f in grant["permissions"]},
        "governance_matrix": {k: v for k, v in (capped.get("governance_matrix") or {}).items() if k in grant["governance_matrix"]},
        "data_scope": grant["data_scope"],
    }


async def _role_grants(actor: User) -> List[Dict[str, Any]]:
    """The benchmark for every permission screen, Super Admin first."""
    out: List[Dict[str, Any]] = []
    for r in await _all_roles():
        if r["base_role"] == "admin":
            grant = await _full_access_grant(actor, None if r["key"] == SUPER_ADMIN else r)
        else:
            grant = await _licensed_grant(r, actor)
        out.append({"key": r["key"], "label": r["label"], "base_role": r["base_role"], **grant})
    return out


async def _licence_owner_email(actor: User) -> str:
    return await admin_role.licence_owner_email(getattr(actor, "commercial_customer_id", None))


def _role_key_of(user: Dict[str, Any], roles: Dict[str, dict], owner_email: str = "") -> str:
    """The role a person is compared with. The licence owner is the Super Admin; a custom role counts only while
    it still belongs to the person's plain role (that one can be changed on Users)."""
    from backend.super_admin import is_super_admin

    plain = str(user.get("role") or "staff")
    email = str(user.get("email") or "").strip().lower()
    if plain == "admin" and (is_super_admin(user) or (owner_email and email == owner_email)):
        return SUPER_ADMIN
    chosen = user.get("role_key")
    if chosen != SUPER_ADMIN and chosen in roles and roles[chosen].get("base_role") == plain:
        return chosen
    return plain


async def role_default_permissions(role_key: str, fallback: Dict[str, Any]) -> Dict[str, Any]:
    """Starting permissions for a new user of this role: the code defaults, overlaid with whatever
    an admin saved for the role on Admin > Roles (flags and per-page actions)."""
    try:
        doc = await role_settings.get(role_key)
    except Exception:
        return dict(fallback or {})
    merged = dict(fallback or {})
    if not doc:
        return merged
    saved = follow_parents({k: bool(v) for k, v in (doc.get("permissions") or {}).items() if k in GOVERNABLE_FLAGS})
    start = follow_parents(merged)
    flags = _enforce_hierarchy({**{f: bool(start.get(f, False)) for f in GOVERNABLE_FLAGS}, **saved})
    return with_role(merged, role_grant({**doc, "permissions": flags}))


# ── Catalog ────────────────────────────────────────────────────────────────
@router.get("/permission-surface")
async def permission_surface(current_user: User = Depends(get_current_user)):
    """The Module → Page tree an admin can govern for a role."""
    return [
        {
            "module": key,
            "flag": m["flag"],
            "label": m["label"],
            "description": m.get("description", ""),
            "pages": [
                {"flag": p["flag"], "label": p["label"], "actions": p.get("actions", ["view"]),
                 **({"parent": p["parent"]} if p.get("parent") else {}),
                 **({"off_actions": p["off_actions"]} if p.get("off_actions") else {}),
                 **({"admin_only": True} if p.get("admin_only") else {})}
                for p in m["pages"]
            ],
        }
        for key, m in MODULE_HIERARCHY.items()
    ]


@router.get("/role-grants")
async def list_role_grants(current_user: User = Depends(get_current_user)):
    """What each role puts on a person, for Permission Governance and the permission window on Users."""
    own = _plain_permissions({"permissions": getattr(current_user, "permissions", None)})
    if current_user.role != "admin" and not (current_user.role == "manager" and own.get("can_manage_users")):
        raise HTTPException(status_code=403, detail="Not allowed")
    return await _role_grants(current_user)


@router.get("/roles")
async def list_roles(current_user: User = Depends(get_current_user)):
    _require_admin(current_user)
    owner = await admin_role.is_licence_owner(current_user)
    # Super Admin is never edited; Admin-type roles are edited by the Super Admin only
    return [{**r, "editable": r["key"] != SUPER_ADMIN and (r["base_role"] != "admin" or owner)} for r in await _all_roles()]


from backend.data_scope import clean_data_scope


class RoleIn(BaseModel):
    model_config = ConfigDict(extra="ignore")
    key: Optional[str] = None
    label: str
    description: Optional[str] = ""
    base_role: str = "staff"
    permissions: Dict[str, Any] = Field(default_factory=dict)
    governance_matrix: Optional[Dict[str, Any]] = None
    data_scope: Optional[Dict[str, Any]] = None
    clone_from: Optional[str] = None


class RoleUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    label: Optional[str] = None
    description: Optional[str] = None
    permissions: Optional[Dict[str, Any]] = None
    governance_matrix: Optional[Dict[str, Any]] = None
    data_scope: Optional[Dict[str, Any]] = None


def _slug(text: str) -> str:
    out = "".join(c.lower() if c.isalnum() else "_" for c in (text or "").strip())
    while "__" in out:
        out = out.replace("__", "_")
    return out.strip("_") or f"role_{uuid.uuid4().hex[:6]}"


@router.post("/roles")
async def create_role(payload: RoleIn, current_user: User = Depends(get_current_user)):
    _require_admin(current_user)
    if payload.base_role not in BUILTIN_ROLES:
        raise HTTPException(status_code=400, detail="base_role must be admin, manager or staff.")
    key = _slug(payload.key or payload.label)
    if key in STANDARD_ROLES:
        raise HTTPException(status_code=400, detail="That role name is reserved.")
    if payload.base_role == "admin":
        await admin_role.require_super_admin(current_user)
    if await role_settings.get(key):
        raise HTTPException(status_code=400, detail="A role with that name already exists.")

    if payload.clone_from:
        _refuse_super_admin(payload.clone_from, "copied")
        source = next((r for r in await _all_roles() if r["key"] == payload.clone_from), None)
        if not source:
            raise HTTPException(status_code=404, detail="Role to clone from was not found.")
        permissions = dict(source["permissions"])
        permissions.update({k: bool(v) for k, v in (payload.permissions or {}).items() if k in GOVERNABLE_FLAGS})
        permissions = _enforce_hierarchy(permissions)
        matrix_in = payload.governance_matrix if payload.governance_matrix is not None else source.get("governance_matrix")
        scope_in = payload.data_scope if payload.data_scope is not None else source.get("data_scope")
    else:
        permissions = _clean_permissions(payload.permissions)
        matrix_in = payload.governance_matrix
        scope_in = payload.data_scope

    doc = {
        "key": key,
        "label": payload.label.strip(),
        "description": (payload.description or "").strip(),
        "base_role": payload.base_role,
        "permissions": permissions,
        "governance_matrix": _clean_matrix(matrix_in, permissions),
        "data_scope": clean_data_scope(scope_in),
        "created_by": current_user.id,
        "created_at": _now(),
        "updated_at": _now(),
    }
    if payload.base_role == "admin":
        doc[admin_role.MARK] = True
    await role_settings.add(doc)
    await create_audit_log(current_user, "CREATE", "roles", record_id=key, new_data=doc)
    doc.pop("_id", None)
    return _compose(key, doc, False, payload.base_role)


@router.put("/roles/{key}")
async def update_role(key: str, payload: RoleUpdate, current_user: User = Depends(get_current_user)):
    _require_admin(current_user)
    _refuse_super_admin(key, "changed")
    existing = await role_settings.get(key)
    is_builtin = key in BUILTIN_ROLES
    if not existing and not is_builtin:
        raise HTTPException(status_code=404, detail="Role not found.")
    base_role = (existing or {}).get("base_role", key if is_builtin else "staff")
    if base_role == "admin":
        await admin_role.require_super_admin(current_user)
    updates: Dict[str, Any] = {"updated_at": _now(), "base_role": base_role, "key": key}
    if payload.label is not None:
        updates["label"] = payload.label.strip()
    if payload.description is not None:
        updates["description"] = payload.description.strip()
    if payload.permissions is not None:
        merged = {f: True for f in GOVERNABLE_FLAGS} if base_role == "admin" else _base_template(base_role)
        merged.update(follow_parents({k: bool(v) for k, v in payload.permissions.items() if k in GOVERNABLE_FLAGS}))
        updates["permissions"] = _enforce_hierarchy(merged)
        if base_role == "admin":
            updates[admin_role.MARK] = True
    if payload.permissions is not None or payload.governance_matrix is not None:
        final_perms = updates.get("permissions") or _compose(key, existing, is_builtin, base_role)["permissions"]
        matrix_src = payload.governance_matrix if payload.governance_matrix is not None else (existing or {}).get("governance_matrix")
        updates["governance_matrix"] = _clean_matrix(matrix_src, final_perms)
    if payload.data_scope is not None:
        updates["data_scope"] = clean_data_scope(payload.data_scope)

    await role_settings.change(key, updates)
    await create_audit_log(current_user, "UPDATE", "roles", record_id=key, old_data=existing, new_data=updates)
    doc = await role_settings.get(key)
    role = _compose(key, doc, is_builtin, base_role)
    role["user_count"] = (await _user_counts()).get(key, 0)
    return role


@router.delete("/roles/{key}")
async def delete_role(key: str, current_user: User = Depends(get_current_user)):
    _require_admin(current_user)
    if key in STANDARD_ROLES:
        raise HTTPException(status_code=400, detail="Standard roles cannot be deleted.")
    in_use = await db.users.count_documents({"role_key": key})
    if in_use:
        raise HTTPException(
            status_code=400,
            detail=f"{in_use} user(s) still use this role. Move them to another role first.",
        )
    existing = await role_settings.get(key)
    if not existing:
        raise HTTPException(status_code=404, detail="Role not found.")
    if existing.get("base_role") == "admin":
        await admin_role.require_super_admin(current_user)
    await role_settings.remove(key)
    await create_audit_log(current_user, "DELETE", "roles", record_id=key, old_data=existing)
    return {"message": "Role deleted"}


@router.post("/roles/{key}/reset")
async def reset_role(key: str, current_user: User = Depends(get_current_user)):
    """Drop the override and go back to the code defaults for a built-in role."""
    _require_admin(current_user)
    if key not in BUILTIN_ROLES:
        raise HTTPException(status_code=400, detail="Only the Admin, Manager and Staff roles can be reset.")
    if key == "admin":
        await admin_role.require_super_admin(current_user)
    await role_settings.remove(key)
    await create_audit_log(current_user, "UPDATE", "roles", record_id=key, new_data={"reset": True})
    role = _compose(key, None, True, key)
    role["user_count"] = (await _user_counts()).get(key, 0)
    return role


async def _apply_roles(current_user: User, only_key: Optional[str] = None) -> int:
    """Put each person's own role on them. Administrators are left out: they always have full access."""
    roles = {r["key"]: r for r in await _all_roles()}
    owner_email = await _licence_owner_email(current_user)
    users = await db.users.find(
        await _tenant_users_query(current_user),
        {"_id": 0, "id": 1, "email": 1, "role": 1, "role_key": 1, "identity_type": 1, "permissions": 1},
    ).to_list(5000)
    count = 0
    for u in users:
        key = _role_key_of(u, roles, owner_email)
        role = roles.get(key)
        if not role or role["base_role"] == "admin" or (only_key and key != only_key):
            continue
        permissions = await _role_permissions_for(u, role_grant(role), current_user)
        await db.users.update_one({"id": u["id"]}, {"$set": {
            "permissions": permissions, "permissions_inherited_from_licensee_admin": False}})
        await create_audit_log(current_user, "UPDATE_PERMISSIONS", "user", record_id=u["id"],
                               old_data=_plain_permissions(u), new_data=permissions)
        count += 1
    return count


@router.post("/apply-roles")
async def apply_all_roles(current_user: User = Depends(get_current_user)):
    """Bring every Manager, Staff and custom-role person of this firm in line with their role."""
    _require_admin(current_user)
    count = await _apply_roles(current_user)
    await create_audit_log(current_user, "UPDATE", "roles", record_id="all", new_data={"applied_to": count})
    return {"message": f"{count} user(s) now match their role.", "count": count}


@router.post("/roles/{key}/apply-to-users")
async def apply_role_to_users(key: str, current_user: User = Depends(get_current_user)):
    """Push this role's default permissions onto every user holding it."""
    _require_admin(current_user)
    if not any(r["key"] == key for r in await _all_roles()):
        raise HTTPException(status_code=404, detail="Role not found.")
    count = await _apply_roles(current_user, key)
    await create_audit_log(current_user, "UPDATE", "roles", record_id=key, new_data={"applied_to": count})
    return {"message": f"Applied to {count} user(s).", "count": count}


# ── Users ──────────────────────────────────────────────────────────────────
def _slim_permissions(user: Dict[str, Any]) -> Dict[str, Any]:
    """What Permission Matrix compares with a role: the on/off switches, the ticks of each page and the data
    reach, as the person's own editor loads them. Long lists (assigned clients, people picked for team view)
    are left out so a table of everyone stays small."""
    from backend.dependencies import _normalize_permissions

    perms = _normalize_permissions(dict(user)).get("permissions") or {}
    if hasattr(perms, "model_dump"):
        perms = perms.model_dump()
    return {k: v for k, v in dict(perms).items() if isinstance(v, (bool, dict))}


async def _tenant_users_query(current_user: User) -> Dict[str, Any]:
    """The people of the signed-in administrator's own firm."""
    # Scope users by company / tenant
    raw_lic_comps = await db.companies.find(
        {"$or": [
            {"source": {"$in": ["commercial-license", "commercial", "license"]}},
            {"commercial_customer_id": {"$nin": [None, "", "platform-owner"]}},
            {"license_id": {"$nin": [None, "", "platform-owner-license"]}},
        ]},
        {"_id": 0, "id": 1},
    ).to_list(5000)
    licensee_comp_ids = {str(c["id"]) for c in raw_lic_comps if c.get("id")}

    user_customer_id = getattr(current_user, "commercial_customer_id", None)
    user_license_id = getattr(current_user, "license_id", None)
    user_comp_id = getattr(current_user, "company_id", None)

    is_licensee_user = bool(
        (user_customer_id and str(user_customer_id).strip() != "platform-owner") or
        (user_license_id and str(user_license_id).strip() != "platform-owner-license") or
        (user_comp_id and str(user_comp_id) in licensee_comp_ids)
    )

    if is_licensee_user:
        clauses = []
        if user_customer_id and str(user_customer_id).strip() != "platform-owner":
            clauses.append({"commercial_customer_id": str(user_customer_id)})
        if user_license_id and str(user_license_id).strip() != "platform-owner-license":
            clauses.append({"license_id": str(user_license_id)})
        if user_comp_id:
            clauses.append({"company_id": str(user_comp_id)})
        user_query = {"$or": clauses} if clauses else {}
    else:
        user_query = {
            "commercial_customer_id": {"$in": [None, "", "platform-owner"]},
            "license_id": {"$in": [None, "", "platform-owner-license"]},
        }
        if licensee_comp_ids:
            user_query["company_id"] = {"$nin": list(licensee_comp_ids)}
    return user_query


@router.get("/users")
async def list_users(with_permissions: bool = False, current_user: User = Depends(get_current_user)):
    _require_admin(current_user)
    user_query = await _tenant_users_query(current_user)
    users = await db.users.find(user_query, {"_id": 0, "password": 0, "password_hash": 0, "password_salt": 0}).to_list(5000)
    roles = {r["key"]: r for r in await _all_roles()}
    owner_email = await _licence_owner_email(current_user)
    full = {g["key"]: {**g["permissions"], "governance_matrix": g["governance_matrix"], "data_scope": g["data_scope"]}
            for g in (await _role_grants(current_user) if with_permissions else []) if g["base_role"] == "admin"}
    out = []
    for u in users:
        key = _role_key_of(u, roles, owner_email)
        is_super = key == SUPER_ADMIN
        admin_access = full.get(key)
        out.append({
            "id": u.get("id"),
            "full_name": u.get("full_name") or u.get("email"),
            "email": u.get("email"),
            "role": u.get("role", "staff"),
            "role_key": key,
            "role_label": SUPER_ADMIN_META["label"] if is_super else roles.get(key, {}).get("label", key),
            "is_super_admin": is_super,
            "departments": u.get("departments", []),
            "status": u.get("status", "active"),
            "is_active": bool(u.get("is_active", True)),
            "profile_picture": u.get("profile_picture"),
            "created_at": u.get("created_at"),
            **({"permissions": admin_access or _slim_permissions(u)} if with_permissions else {}),
        })
    out.sort(key=lambda x: (not x["is_super_admin"], x["role"] != "admin", (x["full_name"] or "").lower()))
    return out


class AssignRoleIn(BaseModel):
    model_config = ConfigDict(extra="ignore")
    role_key: str
    apply_defaults: bool = True


@router.put("/users/{user_id}/role")
async def assign_role(user_id: str, payload: AssignRoleIn, current_user: User = Depends(get_current_user)):
    _require_admin(current_user)
    _refuse_super_admin(payload.role_key, "given to anyone")
    user = await db.users.find_one({"id": user_id}, {"_id": 0, "password": 0, "password_hash": 0, "password_salt": 0})
    if not user:
        raise HTTPException(status_code=404, detail="User not found.")
    role = next((r for r in await _all_roles() if r["key"] == payload.role_key), None)
    if not role:
        raise HTTPException(status_code=404, detail="Role not found.")
    from backend.super_admin import guard as _guard_super_admin

    _guard_super_admin(current_user, user, "change the role of")
    if role["base_role"] == "admin":
        admin_role.refuse_limited(current_user)
        if user.get("role") == "admin" and payload.role_key != user.get("role_key"):
            await admin_role.require_super_admin(current_user)      # moving an Admin between Admin-type roles
    if user_id == current_user.id and role["base_role"] != "admin":
        raise HTTPException(
            status_code=400,
            detail="You cannot remove your own admin access — ask another admin to do it.",
        )

    updates: Dict[str, Any] = {"role": role["base_role"], "role_key": role["key"]}
    if payload.apply_defaults:
        updates["permissions"] = await _role_permissions_for(user, role_grant(role), current_user)
    await db.users.update_one({"id": user_id}, {"$set": updates})
    await create_audit_log(
        current_user, "UPDATE", "users", record_id=user_id,
        old_data={"role": user.get("role"), "role_key": user.get("role_key")},
        new_data={"role": role["base_role"], "role_key": role["key"]},
    )
    return {"message": f"{user.get('full_name') or user.get('email')} is now {role['label']}."}


class EmployeeIn(BaseModel):
    model_config = ConfigDict(extra="ignore")
    full_name: str
    email: str
    password: str
    role_key: str = "staff"
    departments: List[str] = Field(default_factory=list)
    phone: Optional[str] = None
    is_active: bool = True


@router.post("/users")
async def create_employee(payload: EmployeeIn, current_user: User = Depends(get_current_user)):
    """Add a new employee straight from the Roles page, already carrying the
    chosen role's default permissions."""
    _require_admin(current_user)
    _refuse_super_admin(payload.role_key, "given to anyone")
    email = payload.email.strip().lower()
    if not email or "@" not in email:
        raise HTTPException(status_code=400, detail="A valid email is required.")
    if len(payload.password or "") < 6:
        raise HTTPException(status_code=400, detail="Password must be at least 6 characters.")
    from backend.login_accounts import assert_login_email_allowed

    assert_login_email_allowed(email)
    role = next((r for r in await _all_roles() if r["key"] == payload.role_key), None)
    if not role:
        raise HTTPException(status_code=404, detail="Role not found.")
    if role["base_role"] == "admin":
        admin_role.refuse_limited(current_user)

    base_template = with_role(DEFAULT_ROLE_PERMISSIONS.get(role["base_role"], {}), role_grant(role))

    doc = {
        "id": str(uuid.uuid4()),
        "email": email,
        "full_name": payload.full_name.strip(),
        "role": role["base_role"],
        "role_key": role["key"],
        "password": pwd_context.hash(payload.password),
        "departments": payload.departments or [],
        "phone": payload.phone,
        "permissions": base_template,
        "is_active": bool(payload.is_active),
        "status": "active" if payload.is_active else "pending_approval",
        "approved_by": current_user.id,
        "approved_at": _now(),
        "created_at": _now(),
        "punch_in_time": "10:30",
        "grace_time": "00:10",
        "punch_out_time": "19:00",
    }
    # A licensee's employee belongs to the creating admin's company and
    # licence. Without these the seat-limit/company guard rejects every
    # licensee admin ("must belong to a legal company"), and the user would
    # sit outside the tenant. Platform/legacy installs have none of these set.
    for tenant_field in ("company_id", "commercial_customer_id", "license_id", "licensee_uid", "identity_org_uid"):
        tenant_value = getattr(current_user, tenant_field, None)
        if tenant_value:
            doc[tenant_field] = tenant_value
    await db.users.insert_one(dict(doc))
    await create_audit_log(current_user, "CREATE", "users", record_id=doc["id"], new_data={
        "email": email, "role": role["base_role"], "role_key": role["key"]})
    return {
        "id": doc["id"],
        "full_name": doc["full_name"],
        "email": email,
        "role": doc["role"],
        "role_key": doc["role_key"],
        "role_label": role["label"],
        "departments": doc["departments"],
        "status": doc["status"],
        "is_active": doc["is_active"],
    }
