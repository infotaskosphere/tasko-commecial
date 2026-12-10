"""Reach of an action: who's records a person may View / Create / Edit / Delete.

`permissions.data_scope` = {"view"|"create"|"edit"|"delete": "none"|"self"|"team"|"office"}.
Absent for an action = no explicit choice, so the legacy flags keep deciding (nothing changes for
existing people until an admin saves a scope). An explicit choice wins over the legacy flag:
  none   - not allowed at all
  self   - only records the person owns (created / assigned / sub-assigned / service-assigned)
  team   - own records plus the team: own-department users and the people picked under cross view
  office - every record of the company
Admins are never restricted.
"""
from __future__ import annotations

from typing import Any, Dict, Iterable, Optional

SCOPE_ACTIONS = ("view", "create", "edit", "delete")
SCOPE_LEVELS = ("none", "self", "team", "office")


def clean_data_scope(raw: Any) -> Dict[str, str]:
    out: Dict[str, str] = {}
    if not isinstance(raw, dict):
        return out
    for action in SCOPE_ACTIONS:
        level = raw.get(action)
        if level in SCOPE_LEVELS and not (action == "view" and level == "none"):
            out[action] = level
    return out


def explicit_scope(perms: Optional[Dict[str, Any]], action: str) -> Optional[str]:
    level = ((perms or {}).get("data_scope") or {}).get(action)
    return level if level in SCOPE_LEVELS else None


def clamp_scope(wanted: Dict[str, str], ceiling: Optional[Dict[str, Any]]) -> Dict[str, str]:
    """Nobody can hand out a wider reach than they hold themselves."""
    rank = {lvl: i for i, lvl in enumerate(SCOPE_LEVELS)}
    out = dict(wanted)
    for action, level in list(out.items()):
        held = explicit_scope({"data_scope": ceiling}, action) if ceiling is not None else None
        if held is not None and rank[level] > rank[held]:
            out[action] = held
    return out


def owner_ids_of(record: Dict[str, Any]) -> set:
    ids = {record.get(k) for k in ("created_by", "assigned_to", "user_id")}
    ids.update(record.get("sub_assignees") or [])
    ids.update((a or {}).get("user_id") for a in (record.get("assignments") or []))
    ids.discard(None)
    ids.discard("")
    return ids


async def scope_allows(user: Any, perms: Dict[str, Any], action: str, owner_ids: Iterable[str], team_ids_fn=None) -> Optional[bool]:
    """True/False when the person has an explicit scope for `action`; None = no explicit scope (use legacy rules)."""
    if str(getattr(user, "role", "")).lower() == "admin":
        return True
    level = explicit_scope(perms, action)
    if level is None:
        return None
    if level == "office":
        return True
    if level == "none":
        return False
    owners = {o for o in owner_ids if o}
    if user.id in owners:
        return True
    if level == "self":
        return False
    team = set(await team_ids_fn(user.id)) if team_ids_fn else set()
    return bool(owners & team)
