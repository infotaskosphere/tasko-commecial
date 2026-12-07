"""Trademark Sphere ↔ TradeMarx API.

    GET /api/trademark-sphere/trademarx/health                 admin: calls all three endpoints once
    GET /api/trademark-sphere/trademarx/search?name=&nice_class=
    GET /api/trademark-sphere/trademarx/journal?journal_no=
    GET /api/trademark-sphere/trademarx/status/{application_no}
"""
from __future__ import annotations

import asyncio
import json
import logging
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query

from backend.dependencies import get_current_user
from backend.models import User
from backend.services import trademarx_client as tmx

logger = logging.getLogger("trademarx")
router = APIRouter(prefix="/api/trademark-sphere/trademarx", tags=["TradeMarx"])


def _fail(exc: Exception):
    if isinstance(exc, tmx.TradeMarxError):
        code = 503 if exc.status is None else (404 if exc.status == 404 else 502)
        raise HTTPException(code, str(exc))
    logger.exception("TradeMarx call failed")
    raise HTTPException(502, f"TradeMarx did not answer: {type(exc).__name__}")


@router.get("/health")
async def health(
    name: str = Query("PRODIGIST", max_length=80),
    nice_class: str = Query("35", max_length=3),
    application_no: Optional[str] = Query(None, max_length=12),
    journal_no: Optional[str] = Query(None, max_length=8),
    user: User = Depends(get_current_user),
):
    if user.role != "admin":
        raise HTTPException(403, "Only admins can run the TradeMarx check.")
    return await tmx.self_test(name, nice_class, application_no, journal_no)


@router.get("/search")
async def search(name: str = Query(..., min_length=1, max_length=80),
                 nice_class: Optional[str] = Query(None, max_length=3),
                 user: User = Depends(get_current_user)):
    try:
        return await tmx.search(name, nice_class)
    except Exception as exc:
        _fail(exc)


@router.get("/journal")
async def journal(journal_no: str = Query(..., min_length=1, max_length=8),
                  user: User = Depends(get_current_user)):
    try:
        return await tmx.journal(journal_no)
    except Exception as exc:
        _fail(exc)


@router.get("/status/{application_no}")
async def status(application_no: str, user: User = Depends(get_current_user)):
    try:
        return await tmx.status(application_no)
    except Exception as exc:
        _fail(exc)


async def startup_self_test(delay: float = 20.0):
    """Once per boot, when the key is set: log whether the three endpoints answer (shapes only, no records)."""
    if not tmx.configured():
        return
    await asyncio.sleep(delay)
    try:
        report = await tmx.self_test()
        logger.warning("TradeMarx self-test: %s", json.dumps(report, default=str))
    except Exception as exc:  # never let this touch startup
        logger.warning("TradeMarx self-test failed: %s: %s", type(exc).__name__, exc)
