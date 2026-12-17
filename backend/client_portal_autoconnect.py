"""Client Portal > Smart Connect > Auto-connect all clients.

Reads the folder names directly inside the Drive folder that holds the client folders, matches each one to the client
with the same name, and (only when the person ticks and confirms) saves the link the same way the one-client
"link folder" action does.

  * Read-only until /apply is called. Nothing in Drive is ever moved, renamed or created.
  * /apply never overwrites a client that already has a folder, and never gives one folder to two clients.
  * Works from the client list, so it does not need any portal user to exist.
"""
import asyncio
import logging
import re
import uuid
from datetime import datetime, timezone
from difflib import SequenceMatcher
from typing import Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from backend.client_portal import (
    DRIVE_LIST_SEMAPHORE,
    _can_manage_portal,
    _client_portal_guard,
    _extract_folder_id,
    _resolve_settings_root_folder,
)
from backend.dependencies import db, get_current_user
from backend.models import User

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/client-portal/auto-connect", tags=["client-portal"])

FOLDER_MIME = "application/vnd.google-apps.folder"
MAX_FOLDERS = 5000
MAX_CLIENTS = 5000
FUZZY_MIN = 0.80          # below this a folder is not even offered as a possible match
OFFERS_PER_CLIENT = 3

# Words that say what kind of business it is, not which business it is. Dropped before comparing.
_NOISE = {"pvt", "private", "ltd", "limited", "llp", "llc", "inc", "co", "company", "opc", "the", "m/s", "ms"}


def norm_name(value) -> str:
    """Comparable form of a business name: lower case, '&' = 'and', no punctuation, no (brackets), no Pvt/Ltd/LLP."""
    s = str(value or "").lower().replace("&", " and ")
    s = re.sub(r"\([^)]*\)", " ", s)
    s = re.sub(r"[^a-z0-9\u0900-\u097f]+", " ", s)
    return " ".join(t for t in s.split() if t not in _NOISE)


def _tok_close(a: str, b: str) -> bool:
    """Two words that are the same word written short: 'engg' / 'engineering', 'ent' / 'enterprise'."""
    if a == b:
        return True
    s, l = (a, b) if len(a) <= len(b) else (b, a)
    if len(s) < 3 or s[0] != l[0]:
        return False
    if l.startswith(s):
        return True
    it = iter(l)
    return all(ch in it for ch in s)   # s is a subsequence of l: engg in engineering


def score(a: str, b: str) -> float:
    """0..1 closeness of two already-normalised names."""
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    r = SequenceMatcher(None, a, b).ratio()
    ta, tb = a.split(), b.split()
    if len(ta) == len(tb) and all(_tok_close(x, y) for x, y in zip(ta, tb)):
        r = max(r, 0.85)
    return round(r, 3)


def _keys(name: str):
    """Blocking keys so only names that share a word start are compared (keeps 5,000 x 5,000 fast)."""
    return {t[:3] for t in name.split()}


def match_clients_to_folders(clients: List[dict], folders: List[dict]) -> dict:
    """Pure matching. `clients` need id + display name (only those without a folder); `folders` need id + name.

    Returns ready (same name, unique on both sides), check (close but not the same, or ambiguous), no_folder
    (clients with nothing close) and not_in_clients (folders nobody matched)."""
    f_by_key: Dict[str, List[dict]] = {}
    for f in folders:
        f_by_key.setdefault(norm_name(f["name"]), []).append(f)
    c_by_key: Dict[str, List[dict]] = {}
    for c in clients:
        c_by_key.setdefault(norm_name(c["name"]), []).append(c)

    ready, check = [], []
    used_f: set = set()
    done_c: set = set()

    for key, cs in c_by_key.items():
        if not key:
            continue
        fs = f_by_key.get(key, [])
        if len(cs) == 1 and len(fs) == 1:
            c, f = cs[0], fs[0]
            ready.append({"client_id": c["id"], "client_name": c["name"], "folder_id": f["id"], "folder_name": f["name"]})
            used_f.add(f["id"]); done_c.add(c["id"])
        elif fs:
            # several folders with the same name, or several clients with the same name: a person must choose
            reason = "Two similar folders" if len(fs) >= 2 else "Same name as another client"
            for c in cs:
                check.append({"client_id": c["id"], "client_name": c["name"], "reason": reason,
                              "options": [{"folder_id": f["id"], "folder_name": f["name"], "score": 1.0} for f in fs[:OFFERS_PER_CLIENT]]})
                done_c.add(c["id"])
            used_f.update(f["id"] for f in fs)

    # close-but-not-equal, for clients still without a folder, from folders nobody took
    index: Dict[str, List[dict]] = {}
    free = [f for f in folders if f["id"] not in used_f]
    for f in free:
        for k in _keys(norm_name(f["name"])):
            index.setdefault(k, []).append(f)
    for c in clients:
        if c["id"] in done_c:
            continue
        ck = norm_name(c["name"])
        if not ck:
            continue
        seen, cands = set(), []
        for k in _keys(ck):
            for f in index.get(k, []):
                if f["id"] in seen:
                    continue
                seen.add(f["id"])
                s = score(ck, norm_name(f["name"]))
                if s >= FUZZY_MIN:
                    cands.append((s, f))
        if not cands:
            continue
        cands.sort(key=lambda t: (-t[0], t[1]["name"].lower()))
        top = cands[:OFFERS_PER_CLIENT]
        if len(top) >= 3:
            reason = "Several similar folders"
        elif len(top) == 2:
            reason = "Two similar folders"
        else:
            fk = norm_name(top[0][1]["name"])
            reason = "Short name" if min(len(fk), len(ck)) / max(len(fk), len(ck)) < 0.85 else "Spelled differently"
        check.append({"client_id": c["id"], "client_name": c["name"], "reason": reason,
                      "options": [{"folder_id": f["id"], "folder_name": f["name"], "score": s} for s, f in top]})
        done_c.add(c["id"])

    offered = {o["folder_id"] for r in check for o in r["options"]}
    no_folder = [{"client_id": c["id"], "client_name": c["name"]} for c in clients if c["id"] not in done_c]
    not_in_clients = [{"folder_id": f["id"], "folder_name": f["name"]} for f in folders
                      if f["id"] not in used_f and f["id"] not in offered]
    ready.sort(key=lambda r: r["client_name"].lower())
    check.sort(key=lambda r: r["client_name"].lower())
    no_folder.sort(key=lambda r: r["client_name"].lower())
    not_in_clients.sort(key=lambda r: r["folder_name"].lower())
    return {"ready": ready, "check": check, "no_folder": no_folder, "not_in_clients": not_in_clients}


# ── Drive (patched in tests) ────────────────────────────────────────────────

def _list_child_folders_sync(root_id: str) -> List[dict]:
    """Folders directly inside `root_id` only, every page. Read-only."""
    from backend.google_drive_service import _drive_configured, get_drive_service_for_folder

    if not _drive_configured():
        raise HTTPException(503, "Google Drive is not configured.")
    service = get_drive_service_for_folder(root_id)
    out: List[dict] = []
    token = None
    while True:
        resp = service.files().list(
            q=f"'{root_id}' in parents and mimeType = '{FOLDER_MIME}' and trashed = false",
            fields="nextPageToken, files(id,name)", pageSize=1000, orderBy="name",
            supportsAllDrives=True, includeItemsFromAllDrives=True,
            **({"pageToken": token} if token else {}),
        ).execute()
        out.extend({"id": f["id"], "name": f.get("name") or ""} for f in resp.get("files", []))
        token = resp.get("nextPageToken")
        if not token or len(out) >= MAX_FOLDERS:
            break
    return out[:MAX_FOLDERS]


def _folder_name_sync(folder_id: str) -> str:
    try:
        from backend.google_drive_service import get_drive_service_for_folder

        r = get_drive_service_for_folder(folder_id).files().get(fileId=folder_id, fields="id,name", supportsAllDrives=True).execute()
        return r.get("name") or folder_id
    except Exception:
        return folder_id


async def _read_root(root_folder: Optional[str]):
    root_id = _extract_folder_id(root_folder) if root_folder else None
    if not root_id:
        root_id = await _resolve_settings_root_folder()
    if not root_id:
        raise HTTPException(400, "Choose the Drive folder that holds your client folders (Client Portal Setting), or paste its link here.")
    try:
        async with DRIVE_LIST_SEMAPHORE:
            folders = await asyncio.to_thread(_list_child_folders_sync, root_id)
            root_name = await asyncio.to_thread(_folder_name_sync, root_id)
    except HTTPException:
        raise
    except Exception as exc:
        logger.warning("auto-connect: could not read Drive folder %s: %s", root_id, exc)
        raise HTTPException(503, "Could not read that Drive folder. Check the link and that the Drive connection can open it.")
    return root_id, root_name, folders


def _client_label(c: dict) -> str:
    return (c.get("company_name") or c.get("name") or "").strip()


# ── API ─────────────────────────────────────────────────────────────────────

@router.get("/scan", dependencies=[Depends(_client_portal_guard)])
async def scan(root_folder: Optional[str] = Query(None, description="Folder link or ID; leave empty to use Client Portal Setting"),
               current_user: User = Depends(get_current_user)):
    """Read the folders and say which client each belongs to. Changes nothing."""
    if not _can_manage_portal(current_user):
        raise HTTPException(403, "Insufficient permissions")
    root_id, root_name, folders = await _read_root(root_folder)

    clients = await db.clients.find({}, {"_id": 0, "id": 1, "company_name": 1, "name": 1, "drive_folder_id": 1,
                                         "is_archived": 1, "status": 1}).to_list(MAX_CLIENTS)
    linked_ids = {c["drive_folder_id"] for c in clients if c.get("drive_folder_id")}
    open_clients = [{"id": c["id"], "name": _client_label(c)} for c in clients
                    if c.get("id") and _client_label(c) and not c.get("drive_folder_id")]
    free_folders = [f for f in folders if f["id"] not in linked_ids]

    res = match_clients_to_folders(open_clients, free_folders)
    return {
        "root": {"id": root_id, "name": root_name},
        "folder_count": len(folders),
        "client_count": len(clients),
        "already_connected": sum(1 for c in clients if c.get("drive_folder_id")),
        "capped": len(folders) >= MAX_FOLDERS,
        **res,
    }


class PickIn(BaseModel):
    client_id: str
    folder_id: str


class ApplyIn(BaseModel):
    root_folder: Optional[str] = None
    items: List[PickIn] = Field(default_factory=list, max_length=MAX_CLIENTS)


@router.post("/apply", dependencies=[Depends(_client_portal_guard)])
async def apply(body: ApplyIn, current_user: User = Depends(get_current_user)):
    """Save the ticked links. Skips (and says why) anything that is no longer safe: client already linked, folder not
    directly inside the chosen Drive folder, folder already used by another client, or the same folder chosen twice."""
    if not _can_manage_portal(current_user):
        raise HTTPException(403, "Insufficient permissions")
    if not body.items:
        raise HTTPException(400, "Nothing ticked.")
    # re-read Drive now: only folders really inside the root can be linked, and the name comes from Drive, not from the browser
    _root_id, _root_name, folders = await _read_root(body.root_folder)
    by_id = {f["id"]: f for f in folders}

    clients = await db.clients.find({}, {"_id": 0, "id": 1, "company_name": 1, "name": 1, "drive_folder_id": 1}).to_list(MAX_CLIENTS)
    c_by_id = {c["id"]: c for c in clients if c.get("id")}
    in_use = {c["drive_folder_id"]: c["id"] for c in clients if c.get("drive_folder_id")}

    done, skipped = [], []
    taken_now: set = set()
    seen_clients: set = set()
    for it in body.items:
        c = c_by_id.get(it.client_id)
        fid = _extract_folder_id(it.folder_id)
        why = None
        if not c:
            why = "client_missing"
        elif it.client_id in seen_clients:
            why = "client_twice"
        elif c.get("drive_folder_id"):
            why = "already_connected"
        elif fid not in by_id:
            why = "folder_not_in_root"
        elif fid in in_use or fid in taken_now:
            why = "folder_in_use"
        if why:
            skipped.append({"client_id": it.client_id, "folder_id": it.folder_id, "reason": why,
                            "client_name": _client_label(c) if c else ""})
            continue
        seen_clients.add(it.client_id)
        taken_now.add(fid)
        name = by_id[fid]["name"] or _client_label(c) or "My Documents"
        link = f"https://drive.google.com/drive/folders/{fid}"
        # same fields the one-client "link folder" action writes; the filter makes it impossible to overwrite a link
        r = await db.clients.update_one({"id": it.client_id, "$or": [{"drive_folder_id": {"$exists": False}}, {"drive_folder_id": None}, {"drive_folder_id": ""}]},
                                        {"$set": {"drive_folder_id": fid, "drive_folder_name": name, "drive_folder_link": link}})
        if not getattr(r, "modified_count", 0):
            skipped.append({"client_id": it.client_id, "folder_id": fid, "reason": "already_connected", "client_name": _client_label(c)})
            seen_clients.discard(it.client_id); taken_now.discard(fid)
            continue
        await db.client_portal_users.update_many({"client_id": it.client_id},
                                                 {"$set": {"google_drive_folder_id": fid, "google_drive_folder_name": name}})
        done.append({"client_id": it.client_id, "client_name": _client_label(c), "folder_id": fid, "folder_name": name})

    if done:
        try:
            await db.client_portal_activity.insert_one({
                "id": str(uuid.uuid4()), "type": "auto_connect_folders", "by_user_id": getattr(current_user, "id", None),
                "by_name": getattr(current_user, "full_name", None) or getattr(current_user, "email", None),
                "count": len(done), "client_ids": [d["client_id"] for d in done],
                "created_at": datetime.now(timezone.utc).isoformat(),
            })
        except Exception:
            logger.warning("auto-connect: could not write activity row", exc_info=True)
    return {"connected": len(done), "skipped": len(skipped), "done": done, "skipped_items": skipped}
