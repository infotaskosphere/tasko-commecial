"""ROC Sphere's three annual compliance parts in the Permission Matrix.

Each follows ROC Sphere until an admin unticks it, so nobody loses a part when it appears. The row's actions are
honoured the way Trademark Document's are: view (open it), edit (read papers and save details), export, print.
"""
from fastapi import HTTPException

from backend.governance_core import get_user_permissions

PARTS = {
    "pvt": ("can_view_roc_pvt", "Pvt | Public Ltd Annual Compliance"),
    "s8": ("can_view_roc_s8", "Section 8 Annual Compliance"),
    "llp": ("can_view_roc_llp", "LLP Compliance"),
}
FLAGS = tuple(flag for flag, _ in PARTS.values())
_WORDS = {"view": "open it", "edit": "read papers or save details in it", "export": "download its documents"}


def part_of(category: str) -> str:
    return {"section_8": "s8", "llp": "llp"}.get(str(category or "").lower(), "pvt")


def need_part(user, part: str, action: str = "view") -> None:
    if user is None or str(getattr(user, "role", "") or "").lower() == "admin":
        return
    flag, label = PARTS[part]
    perms = get_user_permissions(user)
    if perms.get(flag) is False:                        # never set means: as ROC Sphere
        raise HTTPException(403, f"You don't have access to {label}. Ask your admin to tick it in the Permission Matrix.")
    actions = (perms.get("governance_matrix") or {}).get(f"compliance.{flag}")
    if isinstance(actions, list) and action not in actions:
        raise HTTPException(403, f"You may not {_WORDS.get(action, action)} ({label}). "
                                 f"Ask your admin to tick \"{action.title()}\" for it in the Permission Matrix.")
