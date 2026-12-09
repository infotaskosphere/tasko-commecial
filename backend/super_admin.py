"""Super admin: the administrator a commercial licence was issued to (identity_type "licensee_admin").

Every other admin of the licensee has the same powers, except over the super admin's own account: only the
super admin can delete, deactivate, reject or offboard it, change its role (demote), permissions, password or
login email. The platform owner (the software seller) keeps full control. Profile details such as phone,
departments or shift times can still be edited by any admin.
"""
from __future__ import annotations

from typing import Any, Dict, Iterable, List, Optional

from fastapi import HTTPException

# fields of a user update that only the super admin may change on their own account
PROTECTED_FIELDS = {
    "role": "role", "role_key": "role", "status": "status", "is_active": "status", "permissions": "permissions",
    "password": "password", "email": "login email",
}


def _get(doc: Any, key: str) -> Any:
    if isinstance(doc, dict):
        return doc.get(key)
    return getattr(doc, key, None)


def is_super_admin(doc: Any) -> bool:
    if not doc:
        return False
    role = _get(doc, "role")
    role = getattr(role, "value", role)
    return str(_get(doc, "identity_type") or "").strip().lower() == "licensee_admin" and str(role or "").strip().lower() == "admin"


def _exempt(current_user: Any, target: Any) -> bool:
    if str(_get(target, "id") or "") and str(_get(target, "id")) == str(_get(current_user, "id") or ""):
        return True                                   # the super admin themself
    try:
        from backend.platform_owner import is_platform_owner

        return bool(is_platform_owner(current_user))  # the software seller
    except Exception:
        return False


def guard(current_user: Any, target: Optional[dict], action: str) -> None:
    """Refuse *action* ("delete", "deactivate" …) on the super admin's account by anyone else."""
    if target and is_super_admin(target) and not _exempt(current_user, target):
        raise HTTPException(status_code=403, detail=f"Only the super admin can {action} the super admin account.")


def _changed(field: str, new: Any, old: Any) -> bool:
    if field == "password":
        return bool(str(new or "").strip())
    if field == "is_active":
        return bool(new) != bool(True if old is None else old)
    if field == "email":
        return str(new or "").strip().lower() != str(old or "").strip().lower()
    if field == "role":
        new, old = getattr(new, "value", new), getattr(old, "value", old)
        return str(new or "").strip().lower() != str(old or "").strip().lower()
    if field == "permissions":
        return isinstance(new, dict) and {k: v for k, v in new.items()} != dict(old or {})
    if field == "status":
        return str(new or "").strip().lower() != str(old or "active").strip().lower()
    return new not in (None, "") and str(new) != str(old or "")


def changed_protected(target: dict, payload: Dict[str, Any], fields: Optional[Iterable[str]] = None) -> List[str]:
    labels: List[str] = []
    for field in (fields or PROTECTED_FIELDS):
        if field in payload and _changed(field, payload[field], target.get(field)):
            label = PROTECTED_FIELDS.get(field, field)
            if label not in labels:
                labels.append(label)
    return labels


def guard_update(current_user: Any, target: Optional[dict], payload: Dict[str, Any]) -> None:
    """Refuse a user update that changes the super admin's role, status, permissions, password or email."""
    if not target or not is_super_admin(target) or _exempt(current_user, target):
        return
    labels = changed_protected(target, payload or {})
    if labels:
        raise HTTPException(status_code=403, detail=f"Only the super admin can change the {', '.join(labels)} of the super admin account.")


def can_delete_all_tasks(user: Any) -> bool:
    """Only the super admin (licence owner) or the platform owner may wipe every task in one go."""
    if is_super_admin(user):
        return True
    try:
        from backend.platform_owner import is_platform_owner

        return bool(is_platform_owner(user))
    except Exception:
        return False
