"""One check for everything an office computer waits for (the computer side is `dsc-agent/modules/inbox.js`).

The computer used to make a request each for commands, file requests, WhatsApp chat asks, History asks and DocMatic
work, every few seconds. It now names what it wants in one request. Each part is answered by the same function as its
own route, so who may see what is decided exactly as before, and one part failing does not fail the others. The old
routes stay for computers that have not updated yet.
"""
from __future__ import annotations

import logging
from typing import Any, Dict

from fastapi import Depends, HTTPException, Query, Request

from backend import desktop_agent_control, desktop_doc_history, desktop_docmatic, desktop_wa_archive
from backend import documents_depot_local
from backend.dependencies import db, get_current_user, get_db
from backend.desktop_agent import router as desktop_router
from backend.models import User

logger = logging.getLogger("desktop_inbox")

PARTS = ("commands", "depot", "wa", "history", "docmatic")
# A non-empty one of these means someone is waiting: the computer keeps checking often.
_WORK = ("commands", "fetches", "media_out", "media_in", "asks", "forget", "jobs", "want_index")


@desktop_router.get("/inbox")
async def inbox(request: Request, agent_id: str = Query(...), want: str = Query(...), sharing: int = Query(0),
                current_user: User = Depends(get_current_user), database=Depends(get_db)):
    asked = [p for p in dict.fromkeys(want.split(",")) if p in PARTS]
    answers = {
        "commands": lambda: desktop_agent_control.pull_commands(agent_id=agent_id, current_user=current_user, db=database),
        "depot": lambda: documents_depot_local.agent_poll(request, agent_id=agent_id, sharing=sharing, current_user=current_user),
        "wa": lambda: desktop_wa_archive.archive_work(request, agent_id=agent_id, current_user=current_user),
        "history": lambda: desktop_doc_history.history_asks(request, agent_id=agent_id, current_user=current_user),
        "docmatic": lambda: desktop_docmatic.work(request, agent_id=agent_id, current_user=current_user),
    }
    parts: Dict[str, Any] = {}
    for name in asked:
        try:
            parts[name] = await answers[name]()
        except HTTPException as e:
            parts[name] = {"error": {"status": e.status_code, "detail": e.detail}}
        except Exception:
            logger.warning("The %s check failed", name, exc_info=True)
            parts[name] = {"error": {"status": 500, "detail": "Could not check just now."}}
    busy = any(part.get(key) for part in parts.values() if isinstance(part, dict) for key in _WORK)
    return {"success": True, "parts": parts, "busy": busy}
