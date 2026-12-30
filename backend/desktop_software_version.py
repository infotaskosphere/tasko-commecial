"""Punching in waits for the newest OneNexa software.

The newest version is read from the latest published release (latest.yml, the same file the software's own updater
reads), so every release is required as soon as its installer can be downloaded, with nothing to change here.

Held back: a Windows computer or a Mac whose OneNexa software is older than that release.
  - Inside the software: its window says which version it is ("OneNexa/1.5.20 ... Electron/...").
  - In a browser on such a computer: the version the person's software there last reported; on Windows also the older
    desktop agent that is running on their computer.
A Mac is held back only when the latest release really has a Mac installer (it is built after the Windows one, and
GitHub sometimes has no Mac machine to build it).

Never held back: phones and Linux (there is no update to give them), people exempted in Settings > Desktop Agent, the
platform owner, the attendance machine, punching out, and anyone at all when the check itself fails.
"""
from __future__ import annotations

import logging
import re
import time
from datetime import datetime, timedelta
from typing import Any, Dict, Optional
from zoneinfo import ZoneInfo

import httpx
from fastapi import Depends, Request

from backend.dependencies import get_current_user
from backend.desktop_agent import router
from backend import desktop_agent_pairing as pairing
from backend.desktop_agent_setup import DOWNLOAD_URL, _numbers, _outdated, _settings
from backend.models import User
from backend.platform_owner import is_platform_owner

logger = logging.getLogger(__name__)

LATEST_YML = DOWNLOAD_URL.rsplit("/", 1)[0] + "/latest.yml"
MAC_DOWNLOAD_URL = DOWNLOAD_URL.rsplit("/", 1)[0] + "/OneNexa-mac.dmg"
# The first software release carrying LATEST_AGENT. An older agent only holds someone back once that release is out,
# so a web deploy that goes ahead of its release never asks for an update that cannot be downloaded yet.
AGENT_SHIPPED_IN = "1.5.19"
SEEN = "desktop_software_seen"          # small: one per person and system {user_id, platform, version, seen_at}
BELIEVED_FOR = timedelta(days=7)        # how long a reported version speaks for that person's computer
KEEP_SECONDS, RETRY_SECONDS = 300, 60

_release: Dict[str, Any] = {"version": None, "until": 0.0, "mac": None}     # mac: the version with a Mac installer


async def _download_latest_yml() -> str:
    async with httpx.AsyncClient(timeout=5, follow_redirects=True) as client:
        reply = await client.get(LATEST_YML)
        reply.raise_for_status()
        return reply.text


async def _mac_installer_exists() -> bool:
    async with httpx.AsyncClient(timeout=5, follow_redirects=True) as client:
        # the first byte is enough to know the file is there
        async with client.stream("GET", MAC_DOWNLOAD_URL, headers={"Range": "bytes=0-0"}) as reply:
            if reply.status_code == 404:
                return False
            reply.raise_for_status()
            return True


async def newest_release(platform: str = "windows") -> Optional[str]:
    """The version that can be downloaded now for this system, or the last one known; None if there is none to give."""
    wanted = "mac" if platform == "mac" else "version"
    now = time.monotonic()
    if now < _release["until"]:
        return _release[wanted]
    _release["until"] = now + RETRY_SECONDS          # one request at a time goes to GitHub
    try:
        found = re.search(r"^version:\s*['\"]?(\d+\.\d+\.\d+)", await _download_latest_yml(), re.M)
        if found:
            version = found.group(1)
            has_mac = await _mac_installer_exists()
            _release.update(version=version, mac=version if has_mac else None, until=now + KEEP_SECONDS)
    except Exception:
        logger.warning("software version: could not read the latest release", exc_info=True)
    return _release[wanted]


def computer_kind(user_agent: str) -> Optional[str]:
    """'windows' or 'mac' for a computer that has OneNexa software; None for phones, tablets and anything else."""
    if re.search(r"Mobile|Android|iPhone|iPad|Windows Phone", user_agent, re.I):
        return None
    if "Windows NT" in user_agent:
        return "windows"
    return "mac" if "Macintosh" in user_agent else None


def version_in(user_agent: str) -> Optional[str]:
    """The OneNexa software's version, when the request comes from inside it."""
    if "Electron/" not in user_agent:
        return None
    found = re.search(r"\bOneNexa/(\d+\.\d+\.\d+)\b", user_agent)
    return found.group(1) if found else None


async def _reported(user_id: str, platform: str, version: Optional[str]) -> Optional[str]:
    """Note the version the software says it is; otherwise the one it said within the last week."""
    from backend.dependencies import db
    now = pairing._now()
    mine = {"user_id": user_id, "platform": platform}
    row = await db[SEEN].find_one(mine, {"_id": 0}) or {}
    if version is None:
        fresh = str(row.get("seen_at") or "") >= (now - BELIEVED_FOR).isoformat()
        return row.get("version") if fresh else None
    if row.get("version") != version or str(row.get("seen_at") or "") < (now - timedelta(hours=1)).isoformat():
        await db[SEEN].update_one(mine,
                                  {"$set": {"version": version, "seen_at": now.isoformat()}}, upsert=True)
    return version


async def software_state(request: Optional[Request], user: Any) -> Dict[str, Any]:
    """Is this request from a computer that must update first?"""
    state = {"blocked": False, "required_version": None, "current_version": None,
             "machine_name": None, "download_url": DOWNLOAD_URL}
    try:
        user_agent = (request.headers.get("user-agent") or "") if request is not None else ""
        platform = computer_kind(user_agent)
        if not platform:
            return state
        if platform == "mac":
            state["download_url"] = MAC_DOWNLOAD_URL
        inside = version_in(user_agent)
        reported = await _reported(str(user.id), platform, inside)
        if is_platform_owner(user):
            return state
        settings = await _settings(str(getattr(user, "company_id", "") or ""))
        if str(user.id) in settings["exempt_user_ids"]:
            return state
        required = await newest_release(platform)
        if not required:
            return state
        state.update(required_version=required, current_version=reported)
        if reported:
            state["blocked"] = _numbers(reported) < _numbers(required)
        elif platform == "windows" and _numbers(required) >= _numbers(AGENT_SHIPPED_IN):
            old = await _outdated(str(user.id))
            if old:
                state.update(blocked=True, machine_name=old["machine_name"])
    except Exception:
        logger.warning("software version: check failed, nobody is held back", exc_info=True)
        state["blocked"] = False
    return state


def refusal_text(state: Dict[str, Any]) -> str:
    return f"Update the OneNexa software to version {state['required_version']}, then punch in."


async def _punched_in_today(user_id: str) -> bool:
    from backend.dependencies import db
    today = datetime.now(ZoneInfo("Asia/Kolkata")).date().isoformat()
    row = await db.attendance.find_one({"user_id": user_id, "date": today}, {"_id": 0, "punch_in": 1})
    return bool(row and row.get("punch_in"))


@router.get("/software")
async def software(request: Request, current_user: User = Depends(get_current_user)):
    pairing._reject_device_token(request)
    state = await software_state(request, current_user)
    # Someone already punched in is not stopped in the middle of the day: they may update later.
    state["punched_in_today"] = state["blocked"] and await _punched_in_today(str(current_user.id))
    return state
