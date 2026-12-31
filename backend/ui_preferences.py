"""Per-user UI preferences: the order and visibility of the module tabs in the top bar, and the
order of the left-menu items inside each module, and which parts of the windows guide they have seen. Stored on the user record so the layout
follows the user across devices."""
from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Dict, List, Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field, field_validator

from backend.dependencies import db, get_current_user
from backend.models import User

_ID = re.compile(r"^[a-z0-9][a-z0-9_-]{0,39}$")
_PATH = re.compile(r"^/[A-Za-z0-9/_:.-]{0,119}$")


def _clean_ids(values: Optional[List[str]]) -> Optional[List[str]]:
    if values is None:
        return None
    out: List[str] = []
    for v in values[:40]:
        s = str(v or "").strip().lower()
        if _ID.match(s) and s not in out:
            out.append(s)
    return out


def _clean_sidebar_order(value) -> Optional[Dict[str, List[str]]]:
    """{module id: [menu paths in the user's order]}; anything malformed is dropped."""
    if value is None:
        return None
    if not isinstance(value, dict):
        return {}
    out: Dict[str, List[str]] = {}
    for key, paths in list(value.items())[:40]:
        k = str(key or "").strip().lower()
        if not _ID.match(k) or not isinstance(paths, list):
            continue
        clean: List[str] = []
        for p in paths[:80]:
            sp = str(p or "").strip()
            if _PATH.match(sp) and sp not in clean:
                clean.append(sp)
        if clean:
            out[k] = clean
    return out


class UiPreferencesIn(BaseModel):
    model_config = ConfigDict(extra="ignore")
    module_tab_order: Optional[List[str]] = Field(None, max_length=40)
    module_tab_hidden: Optional[List[str]] = Field(None, max_length=40)
    sidebar_order: Optional[Dict[str, List[str]]] = None
    windows_guide: Optional[List[str]] = Field(None, max_length=10)      # parts of the windows guide already seen

    @field_validator("module_tab_order", "module_tab_hidden", "windows_guide")
    @classmethod
    def _ids(cls, v):
        return _clean_ids(v)

    @field_validator("sidebar_order")
    @classmethod
    def _sidebar(cls, v):
        return _clean_sidebar_order(v)


router = APIRouter(prefix="/api/ui-preferences", tags=["UI preferences"])


async def _read(user: User) -> dict:
    doc = await db.users.find_one({"id": user.id}, {"_id": 0, "ui_preferences": 1}) or {}
    prefs = doc.get("ui_preferences") or {}
    return {
        "module_tab_order": _clean_ids(prefs.get("module_tab_order")) or [],
        "module_tab_hidden": _clean_ids(prefs.get("module_tab_hidden")) or [],
        "sidebar_order": _clean_sidebar_order(prefs.get("sidebar_order")) or {},
        "windows_guide": _clean_ids(prefs.get("windows_guide")) or [],
    }


@router.get("")
async def get_ui_preferences(current_user: User = Depends(get_current_user)):
    return await _read(current_user)


@router.put("")
async def save_ui_preferences(payload: UiPreferencesIn, current_user: User = Depends(get_current_user)):
    updates = {f"ui_preferences.{k}": v for k, v in payload.model_dump(exclude_unset=True).items() if v is not None}
    if updates:
        updates["ui_preferences.updated_at"] = datetime.now(timezone.utc).isoformat()
        await db.users.update_one({"id": current_user.id}, {"$set": updates})
    return await _read(current_user)
